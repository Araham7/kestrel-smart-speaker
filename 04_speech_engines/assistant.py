#!/usr/bin/env python3
"""Layer 4: voice assistant plugin for 02_firmware_drivers/tools/speaker_server.py

  python3 speaker_server.py --plugin ../../04_speech_engines/assistant.py \
          --plugin-args "--wake hey_jarvis --asr whisper:small --tts espeak"

Per device (state machine):

  IDLE ──wake word──► LISTEN ──speech ended / 8 s──► THINK ──► SPEAK ──► IDLE
   ▲                    │ no speech in 4 s                (ASR → brain → TTS)
   └────────────────────┘

Audio in  = the device's mic stream AFTER its Layer-3 DSP (AEC/NS/AGC), with the
            device VAD flag on every 20 ms packet.
Audio out = one stream per speaker from engines/mixer.py: voice (TTS, chime, alarm) mixed
            over music, music ducked while we talk or listen; sent as SPK_PCM.
"""
import argparse
import asyncio
import datetime
import json
import os
import shlex
import time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
import sys                                                           # noqa: E402
sys.path.insert(0, HERE)
from engines.audio_utils import pcm16_to_float, float_to_pcm16, chime, resample, write_wav, FS  # noqa: E402
from engines.asr import make_asr                                     # noqa: E402
from engines.tts import make_tts                                     # noqa: E402
from engines import brain                                            # noqa: E402
from engines.mixer import Mixer                                      # noqa: E402

IDLE, LISTEN, THINK, SPEAK, COLLECT = "idle", "listen", "think", "speak", "collect"


class SpeakerIO:
    """what Layer 5 (05_ai_brain) is allowed to do with a speaker; speakers by name"""
    def __init__(self, a):
        self.a = a

    def _s(self, name):
        for s in self.a.sessions.values():
            if s.dev.name == name: return s
        return None

    def devices(self):
        return [s.dev.name for s in self.a.sessions.values()]

    def spk_rate(self, name):
        s = self._s(name)
        return self.a.spk_rate(s.dev) if s else FS

    def get_volume(self, name):
        s = self._s(name)
        return int(s.dev.last_hb.get("volume", s.dev.hello.get("volume", 50))) if s else 50

    async def set_volume(self, name, v):
        s = self._s(name)
        if s:
            await s.dev.cmd("volume", value=int(v)); s.dev.last_hb["volume"] = int(v)

    async def flush(self, name):
        """stop the music audio now (queued + in the device buffer)"""
        s = self._s(name)
        if s:
            s.mixer.clear_music()
            await s.dev.cmd("spk_flush"); s.mixer.flushed()

    async def send_pcm(self, name, pcm):
        """music channel (ducked under voice)"""
        s = self._s(name)
        if s is None: raise ConnectionError(f"speaker {name} not connected")
        await s.mixer.feed_music(pcm)

    async def play_voice(self, name, pcm):
        """voice channel (tones, alarm ring): s16le at the device rate; returns when heard"""
        s = self._s(name)
        if s is None: return False
        return await s.mixer.play_voice(np.frombuffer(pcm, "<i2").astype(np.float32) / 32768.0)

    async def sync_group(self, names, lead_s=0.9):
        """multi-room: put these speakers on ONE timeline starting lead_s from now.
        Returns the speakers that can sync (clock sync done + firmware "sync" capability)."""
        t0 = time.time() + lead_s
        ok = []
        for n in names:
            s = self._s(n)
            if not s: continue
            if not (getattr(s.dev, "can_sync", False) and s.dev.clock_offset_us is not None):
                print(f"[multiroom] {n}: no clock sync (old firmware?) -> plays unsynced")
                continue
            s.mixer.clear_music()
            await s.dev.cmd("spk_flush")
            s.mixer.anchor(t0)
            ok.append(n)
        return ok

    def unsync(self, names):
        for n in names:
            s = self._s(n)
            if s: s.mixer.unanchor()

    def duck(self, name, on):
        s = self._s(name)
        if s: s.mixer.set_listening(on)

    async def say(self, name, text):
        s = self._s(name)
        if s is None or not text: return False
        y = await asyncio.get_running_loop().run_in_executor(None, self.a.tts.synth, text)
        return await self.a.speak(s, y)


def load_ai_brain(path, config, io):
    sys.path.insert(0, os.path.abspath(path))
    import brain as ai                                              # 05_ai_brain/brain
    return ai.Brain(ai.load_config(config), io)


def make_wake(spec, threshold):
    """'hey_jarvis' (pre-trained) | path/to/model.npz (own) | 'none' (push-to-talk only)"""
    if spec in ("none", ""):
        return None
    if spec.endswith(".npz"):
        from wakeword.detector import WakeWordDetector
        return lambda: WakeWordDetector(spec, threshold=threshold)
    from wakeword.pretrained import PretrainedWakeWord
    return lambda: PretrainedWakeWord(spec, threshold=threshold if threshold is not None else 0.5)


class Session:
    """state of one connected speaker"""
    def __init__(self, dev, wake_factory):
        self.dev = dev
        self.wake = wake_factory() if wake_factory else None
        self.state = IDLE
        self.t = 0.0                 # audio clock: seconds of mic audio received
        self.buf = []
        self.t_start = self.last_speech = 0.0
        self.heard = False
        self.ignore_until = 0.0
        self.collect = None          # (kind, remaining, seconds, path)
        self.mixer = None            # engines/mixer.Mixer, made in Assistant.session()


class Assistant:
    def __init__(self, server, a):
        self.server, self.a = server, a
        os.makedirs(a.log_dir, exist_ok=True)
        self.log_path = os.path.join(a.log_dir, "assistant.jsonl")
        self.wake_factory = make_wake(a.wake, a.wake_threshold)
        print(f"[assistant] wake={a.wake} asr={a.asr} tts={a.tts}")
        self.asr = make_asr(a.asr)
        self.tts = make_tts(a.tts)
        self.sessions = {}
        self.chime = chime()
        self.ai = None
        self._ai_started = False
        self.io = SpeakerIO(self)                       # also used by the Layer-6 dashboard
        if a.brain == "ai":
            self.ai = load_ai_brain(a.brain_path, a.brain_config, self.io)
            print(f"[assistant] Layer-5 brain from {a.brain_path} (LLM: {'on' if self.ai.llm else 'off'})")
        self.events = []             # for tests

    # ---------------- helpers ----------------
    def log(self, **kw):
        kw["time"] = datetime.datetime.now().isoformat(timespec="seconds")
        self.events.append(kw)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(kw, ensure_ascii=False) + "\n")

    def session(self, dev):
        s = self.sessions.get(id(dev))
        if s is None:
            s = self.sessions[id(dev)] = Session(dev, self.wake_factory)
            s.mixer = Mixer(dev.play_pcm, lambda d=dev: self.spk_rate(d),
                            duck_db=self.a.duck_db, listen_duck_db=self.a.listen_duck_db,
                            send_sync=getattr(dev, "play_sync", None))
        return s

    def spk_rate(self, dev):
        return int(dev.last_hb.get("spk_rate", dev.hello.get("spk_rate", FS)))

    def to_dev(self, dev, x):
        rate = self.spk_rate(dev)
        return resample(x, FS, rate) if rate != FS else x

    async def play(self, dev, x):
        """voice channel: float32 16 kHz -> mixer; returns duration (s) once heard"""
        await self.session(dev).mixer.play_voice(self.to_dev(dev, x))
        return len(x) / FS

    def start_listen(self, s, reason):
        barge = s.state == SPEAK or s.mixer.voice_busy()
        if barge:
            s.mixer.clear_voice()                                # stop talking: user wants to speak
        s.mixer.set_listening(True)                              # music down (stays down for the turn)
        asyncio.ensure_future(self._begin_listen(s, barge))
        if s.dev.hello.get("caps") and "mic_gate" in s.dev.hello["caps"]:
            asyncio.ensure_future(s.dev.cmd("mic_gate", value=True))  # chip in mic_mode wake: stream now
        s.state, s.buf, s.heard = LISTEN, [], False
        s.t_start = s.last_speech = s.t
        s.ignore_until = s.t + len(self.chime) / FS + 0.15       # don't count our own chime
        print(f"[{s.dev.name}] {reason} -> listening")
        self.log(device=s.dev.name, event="listen", reason=reason)

    async def _begin_listen(self, s, flush):
        """order matters: alarm off / music ducked, drop the half-spoken reply, THEN the chime"""
        if self.ai: await self.ai.pause_audio(s.dev.name)
        if flush:
            await s.dev.cmd("spk_flush"); s.mixer.flushed()
        await self.play(s.dev, self.chime)

    def end_turn(self, s):
        s.mixer.set_listening(False)                             # music back up

    async def speak(self, s, y):
        """play a reply over (ducked) music. True = heard completely, False = cut (barge-in)."""
        return await s.mixer.play_voice(self.to_dev(s.dev, y))

    async def on_wake(self, dev, info):
        """the ESP32's own wake word fired (MSG_WAKE)"""
        s = self.session(dev)
        if s.state in (IDLE, SPEAK):
            self.start_listen(s, f"chip wake ({info.get('score', 0):.2f})")

    # ---------------- server hooks ----------------
    async def on_hello(self, dev):
        if self.ai and not self._ai_started:                 # needs the running loop -> first device
            self._ai_started = True
            await self.ai.start()
        self.session(dev)

    def on_disconnect(self, dev):
        s = self.sessions.pop(id(dev), None)
        if s and s.mixer: s.mixer.close()

    async def on_mic(self, dev, pcm, speech):
        s = self.session(dev)
        x = pcm16_to_float(pcm)
        s.t += len(x) / FS

        if s.state == COLLECT:
            self._collect_feed(s, x)
            return
        if s.state == IDLE:
            if s.wake and s.wake.process(x):
                self.start_listen(s, f"wake word ({s.wake.last_score:.2f})")
            return
        if s.state == SPEAK and self.a.barge_in and s.wake:
            # the device's AEC removes most of our own voice; a stricter threshold guards the rest
            if s.wake.process(x) and s.wake.last_score >= self.a.barge_threshold:
                self.start_listen(s, f"barge-in ({s.wake.last_score:.2f})")
            return
        if s.state != LISTEN:
            return                                               # THINK: ignore mic

        s.buf.append(x)
        if s.t < s.ignore_until:
            return
        if speech:
            s.heard, s.last_speech = True, s.t
        dur = s.t - s.t_start
        if s.heard and s.t - s.last_speech >= self.a.end_silence:
            await self._finish(s, "end of speech")
        elif dur >= self.a.max_utterance:
            await self._finish(s, "max length")
        elif not s.heard and dur >= self.a.no_speech_timeout:
            print(f"[{dev.name}] nothing heard, back to idle")
            self.log(device=dev.name, event="timeout")
            s.state = IDLE
            self.end_turn(s)
            if s.wake: s.wake.reset()

    async def _finish(self, s, why):
        s.state = THINK
        if s.dev.hello.get("caps") and "mic_gate" in s.dev.hello["caps"]:
            asyncio.ensure_future(s.dev.cmd("mic_gate", value=False))  # stop streaming (privacy)
        audio = np.concatenate(s.buf) if s.buf else np.zeros(1, np.float32)
        lead = int((s.ignore_until - s.t_start) * FS)
        audio = audio[max(0, lead - int(0.1 * FS)):]           # drop the chime part
        asyncio.ensure_future(self._think_and_speak(s, audio, why))

    async def _think_and_speak(self, s, audio, why):
        loop = asyncio.get_running_loop()
        dev = s.dev
        try:
            if self.a.save_utterances:
                p = os.path.join(self.a.log_dir, f"utt_{datetime.datetime.now():%Y%m%d_%H%M%S}.wav")
                write_wav(p, audio)
            t0 = time.time()
            r = await loop.run_in_executor(None, self.asr.transcribe, audio)
            areply = None
            if self.ai:
                areply = await self.ai.handle(r.text, dev.name, r.language) if r.text else None
                reply = areply.text if areply else ""
                intent = {"intent": areply.intent if areply else "empty", **(areply.data if areply else {})}
            else:
                reply, intent = brain.reply(r.text)
            print(f"[{dev.name}] heard ({why}, {len(audio)/FS:.1f}s audio, ASR {r.seconds:.2f}s, {r.language}): {r.text!r}")
            spoken, interrupted, t_first = 0.0, False, None
            stream = getattr(areply, "stream", None)
            if reply or stream:
                s.state = SPEAK
                if s.wake: s.wake.reset()
                if stream:
                    # LLM streaming: speak each sentence as soon as it arrives (TTS of the next
                    # sentence runs while the previous one plays)
                    parts, last = [], None
                    async for sentence in stream:
                        if s.state != SPEAK: break                   # barge-in
                        y = await loop.run_in_executor(None, self.tts.synth, sentence)
                        if s.state != SPEAK: break
                        if t_first is None: t_first = time.time() - t0
                        parts.append(sentence); spoken += len(y) / FS
                        last = s.mixer.play_voice(self.to_dev(dev, y))
                    heard = (await last) if last else True
                    reply = " ".join(parts)
                else:
                    y = await loop.run_in_executor(None, self.tts.synth, reply)
                    spoken = len(y) / FS
                    t_first = time.time() - t0
                    heard = await self.speak(s, y)
                interrupted = s.state == LISTEN or not heard      # barge-in happened
            print(f"[{dev.name}] intent {intent} -> reply {reply!r}")
            if not interrupted:
                self.end_turn(s)
                if self.ai: await self.ai.resume_audio(dev.name, areply)
            self.log(device=dev.name, event="turn", why=why, audio_s=round(len(audio) / FS, 2),
                     text=r.text, lang=r.language, asr_s=round(r.seconds, 2), intent=intent,
                     reply=reply, reply_s=round(spoken, 2), total_s=round(time.time() - t0, 2),
                     first_audio_s=round(t_first, 2) if t_first else None, interrupted=interrupted)
            if interrupted:
                return                                           # new LISTEN already running
        except Exception as e:                                   # never kill the server
            print(f"[{dev.name}] assistant error: {e!r}")
            self.log(device=dev.name, event="error", error=repr(e))
        finally:
            if s.state != LISTEN:
                s.state = IDLE
                self.end_turn(s)
                if s.wake: s.wake.reset()

    # ---------------- wake-word data collection ----------------
    def _collect_feed(self, s, x):
        kind, left, secs, path = s.collect
        s.buf.append(x)
        if s.t - s.t_start >= secs:
            os.makedirs(path, exist_ok=True)
            clip = np.concatenate(s.buf)[int(len(self.chime) / FS * FS):]
            fn = os.path.join(path, f"{kind}_{datetime.datetime.now():%Y%m%d_%H%M%S_%f}.wav")
            write_wav(fn, clip)
            left -= 1
            print(f"  saved {fn}  ({left} left)")
            if left <= 0:
                s.state, s.collect = IDLE, None
                print("collection done")
                return
            s.collect = (kind, left, secs, path)
            self._collect_prompt(s)

    def _collect_prompt(self, s):
        kind = s.collect[0]
        print(f"  >>> {'BOLO: ' + self.a.phrase if kind == 'pos' else 'kuch bhi aur bolo / chup raho'}  (beep ke baad)")
        s.buf, s.t_start = [], s.t
        asyncio.ensure_future(self.play(s.dev, self.chime))

    # ---------------- CLI ----------------
    def help(self):
        return """assistant (Layer 4):
  talk                      start listening now (push-to-talk, no wake word)
  say <text>                speak text on the device (TTS)
  ask <text>                run the brain on typed text and speak the reply
  wake                      show wake-word status / last score
  collect pos|neg <N>       record N clips for training your own wake word
  transcribe <file.wav>     run ASR on a file"""

    async def command(self, line, dev):
        parts = shlex.split(line) if line else []
        if not parts:
            return False
        c, args = parts[0].lower(), parts[1:]
        if c not in ("talk", "say", "ask", "wake", "collect", "transcribe"):
            return False
        if c == "transcribe":
            from engines.audio_utils import read_wav
            x, r = read_wav(args[0]); x = resample(x, r, FS)
            print(self.asr.transcribe(x))
            return True
        if dev is None:
            print("no device selected"); return True
        s = self.session(dev)
        if c == "talk":
            self.start_listen(s, "push-to-talk")
        elif c == "say":
            y = await asyncio.get_running_loop().run_in_executor(None, self.tts.synth, " ".join(args))
            await self.play(dev, y)
        elif c == "ask" and self.ai:
            s.mixer.set_listening(True); await self.ai.pause_audio(dev.name)
            r = await self.ai.handle(" ".join(args), dev.name)
            text = r.text
            if getattr(r, "stream", None):
                text = " ".join([x async for x in r.stream])
            print("intent", r.intent, r.data, "->", text)
            if text: await SpeakerIO(self).say(dev.name, text)
            self.end_turn(s)
            await self.ai.resume_audio(dev.name, r)
        elif c == "ask":
            reply, intent = brain.reply(" ".join(args))
            print("intent", intent, "->", reply)
            if reply:
                y = await asyncio.get_running_loop().run_in_executor(None, self.tts.synth, reply)
                await self.play(dev, y)
        elif c == "wake":
            w = s.wake
            print(f"state {s.state}; wake: {getattr(w, 'phrase', 'none')} thr {getattr(w, 'threshold', '-')} "
                  f"last score {getattr(w, 'last_score', 0):.3f}")
        elif c == "collect":
            kind = args[0] if args else "pos"
            n = int(args[1]) if len(args) > 1 else 20
            secs = 2.0 if kind == "pos" else 5.0
            s.state, s.collect = COLLECT, (kind, n, secs, os.path.join(self.a.dataset, kind))
            print(f"recording {n} {kind} clips of {secs:.0f} s into {self.a.dataset}/{kind}/")
            self._collect_prompt(s)
        return True


def create(server, argstring):
    p = argparse.ArgumentParser(prog="assistant")
    p.add_argument("--wake", default="hey_jarvis", help="hey_jarvis | alexa | hey_mycroft | hey_marvin | model.npz | none")
    p.add_argument("--wake-threshold", type=float, default=None)
    p.add_argument("--phrase", default="hey jarvis", help="what to say during `collect pos`")
    p.add_argument("--asr", default="whisper:small", help="whisper:SIZE[:LANG] | mock:TEXT")
    p.add_argument("--tts", default="espeak", help="espeak | piper:hi_IN-...onnx,en_US-...onnx")
    p.add_argument("--end-silence", type=float, default=0.7, help="s of silence that ends a command")
    p.add_argument("--max-utterance", type=float, default=8.0)
    p.add_argument("--no-speech-timeout", type=float, default=4.0)
    p.add_argument("--log-dir", default="assistant_logs")
    p.add_argument("--dataset", default="wakeword_dataset")
    p.add_argument("--save-utterances", action="store_true", help="keep every command as WAV")
    p.add_argument("--brain", default="rules", choices=["rules", "ai"], help="rules = engines/brain.py, ai = 05_ai_brain")
    p.add_argument("--brain-path", default=os.path.join(HERE, "..", "05_ai_brain"))
    p.add_argument("--brain-config", default=None, help="05_ai_brain config JSON (see config.example.json)")
    p.add_argument("--no-barge-in", dest="barge_in", action="store_false", help="don't listen for the wake word while talking")
    p.add_argument("--barge-threshold", type=float, default=0.7, help="stricter wake threshold while the speaker talks")
    p.add_argument("--duck-db", type=float, default=-18.0, help="music level under a reply")
    p.add_argument("--listen-duck-db", type=float, default=-30.0, help="music level while listening")
    return Assistant(server, p.parse_args(shlex.split(argstring)))
