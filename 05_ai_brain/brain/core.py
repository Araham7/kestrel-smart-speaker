"""Layer 5 brain: text in -> action + spoken reply out.

    text ──► nlu.parse (rules, ~1 ms) ──► action ──► reply
              │ no match
              └──► LLM with tools (if configured) ──► same actions ──► reply
                    │ off / unreachable
                    └──► "samajh nahi aaya"

The brain never touches sockets or audio directly. The assistant (Layer 4) gives it an
`io` object:
    await io.say(device, text)          TTS + play (voice channel, music ducked under it)
    await io.send_pcm(device, pcm)      music channel: s16le at io.spk_rate(device), backpressured
    await io.flush(device)              stop the music audio now
    await io.set_volume(device, 0..100); io.get_volume(device); io.spk_rate(device)
  optional (Layer-4 mixer):
    await io.play_voice(device, pcm)    tones / alarm on the voice channel
    io.duck(device, on)                 music down / up
    io.devices()                        connected speakers (multi-room)
"""
import asyncio
import datetime as dt
import json
import math
import os
import time
from dataclasses import dataclass, field

from . import nlu
from .llm import LLM, LLMError, SentenceSplitter
from .memory import Memory
from .mqtt import MQTTClient
from .music import Library, Player
from .replies import say, is_dev, WEEKDAYS, MONTHS
from .scheduler import Scheduler
from .timeparse import say_duration, say_clock
from .weather import Weather, describe

DEFAULT_DEVICES = {
    "light": {"names": ["light", "lite", "lait", "batti", "बत्ती", "लाइट"], "say": "light", "say_hi": "लाइट",
              "topic": "home/light/set", "on": "ON", "off": "OFF"},
    "fan": {"names": ["fan", "pankha", "पंखा", "फैन"], "say": "pankha", "say_hi": "पंखा",
            "topic": "home/fan/set", "on": "ON", "off": "OFF"},
}


@dataclass
class Reply:
    text: str
    intent: str = ""
    data: dict = field(default_factory=dict)
    keep_music_paused: bool = False     # music was stopped / replaced by this turn
    stream: object = None               # async iterator of sentences (streamed LLM answer)


def load_config(path):
    cfg = {"assistant_name": "Jarvis", "script": "auto", "city": "Durgapur", "data_dir": "~/.smart_speaker",
           "music_dir": "~/Music", "mqtt": None, "devices": DEFAULT_DEVICES, "llm": {"enabled": False}}
    if path:
        with open(os.path.expanduser(path), encoding="utf-8") as f:
            cfg.update(json.load(f))
    cfg["data_dir"] = os.path.expanduser(cfg["data_dir"])
    return cfg


class Brain:
    def __init__(self, cfg, io, clock=time.time, weather_fetch=None):
        self.cfg, self.io, self.clock = cfg, io, clock
        os.makedirs(cfg["data_dir"], exist_ok=True)
        self.devices = cfg.get("devices") or {}
        self.memory = Memory(os.path.join(cfg["data_dir"], "memory.json"))
        self.sched = Scheduler(os.path.join(cfg["data_dir"], "schedule.json"), self._fire, clock=clock)
        self.weather = Weather(cfg.get("city", "Durgapur"), **({"fetch": weather_fetch} if weather_fetch else {}))
        self.library = Library(cfg.get("music_dir"))
        self.players = {}
        self.group = None                          # multi-room group: {"devices": [...], "player": Player}
        self.ringing = {}                          # device -> asyncio.Task of the alarm tone
        self.dev_state = {}                        # key -> {"state": on|off, "src": sent|device, "t": time}
        self._state_evt = {}                       # key -> asyncio.Event, set when the device reports
        m = cfg.get("mqtt")
        self.mqtt = MQTTClient(m.get("host", "127.0.0.1"), m.get("port", 1883), m.get("client_id", "smart-speaker"),
                               m.get("user"), m.get("password")) if m and m.get("host") else None
        l = cfg.get("llm") or {}
        self.llm = LLM(l["base_url"], l.get("model", "local"), l.get("api_key_env"),
                       max_tokens=l.get("max_tokens", 180)) if l.get("enabled") and l.get("base_url") else None
        self.last_device = None

    async def start(self):
        self.sched.start()
        if self.mqtt:
            self.mqtt.start()
            for k, d in self.devices.items():                  # device feedback: subscribe state topics
                if d.get("state_topic"):
                    self._state_evt[k] = asyncio.Event()
                    await self.mqtt.subscribe(d["state_topic"], lambda t, p, k=k: self._on_state(k, p))

    def _on_state(self, key, payload):
        """state message from a device (e.g. Tasmota stat/x/POWER "ON", or JSON {"state":"ON"})"""
        d = self.devices[key]
        try:
            v = payload.decode(errors="replace").strip()
            if d.get("state_json_key"):
                v = str(json.loads(v).get(d["state_json_key"], ""))
        except ValueError:
            return
        on_v = str(d.get("state_on", d.get("on", "ON"))).lower()
        off_v = str(d.get("state_off", d.get("off", "OFF"))).lower()
        lv = v.lower()
        st = "on" if lv in (on_v, "on", "1", "true") else "off" if lv in (off_v, "off", "0", "false") else None
        if st:
            self.dev_state[key] = {"state": st, "src": "device", "t": time.time()}
            if key in self._state_evt: self._state_evt[key].set()

    async def stop(self):
        self.sched.stop()
        if self.mqtt: await self.mqtt.stop()

    def now(self):
        return dt.datetime.fromtimestamp(self.clock())

    # ------------------------------------------------------------ audio around a turn
    def player(self, device):
        if device not in self.players:
            self.players[device] = Player(self.io, device, lambda d=device: self.io.spk_rate(d))
        return self.players[device]

    def music_playing(self, device):
        p = self.players.get(device)
        g = self.group
        return bool(p and (p.playing or p.paused)) or bool(g and device in g["devices"] and g["player"].playing)

    # ------------------------------------------------------------ multi-room (synced) music
    async def _music_group(self, query, speakers, dev):
        """same song, same moment, on every speaker: ONE player feeds all mixers, and the
        mixers share one timeline (Layer 4 mixer.anchor + firmware SPK_SYNC)"""
        self.library.rescan()
        if not self.library.files:
            return Reply(say("music_none", dev), "music_play")
        await self._stop_group()
        for d in speakers:                                     # single-room music there stops
            p = self.players.get(d)
            if p: p.stop_now()
        files, exact = self.library.search(query)
        synced = await self.io.sync_group(speakers) if hasattr(self.io, "sync_group") else []
        io = self.io
        class GroupIO:                                         # one PCM stream -> every speaker
            async def send_pcm(self_, _dev, pcm):
                await asyncio.gather(*(io.send_pcm(d, pcm) for d in speakers), return_exceptions=True)
        player = Player(GroupIO(), "group", lambda: self.io.spk_rate(speakers[0]))
        player.play(files)
        self.group = {"devices": list(speakers), "player": player, "synced": synced}
        rates = {self.io.spk_rate(d) for d in speakers}
        if len(rates) > 1:
            print(f"[brain] multi-room: speakers have different rates {rates}; set them equal (rate cmd)")
        title = Library.title(files[0])
        key = "music_notfound" if query and not exact else "music_play"
        return Reply(say(key, dev, title=title, q=query), "music_play",
                     {"file": files[0], "speakers": speakers, "synced": synced})

    async def _stop_group(self, device=None):
        g = self.group
        if not g or (device is not None and device not in g["devices"]):
            return False
        g["player"].stop_now()
        self.group = None
        if hasattr(self.io, "unsync"): self.io.unsync(g["devices"])
        for d in g["devices"]:
            await self.io.flush(d)
        return True

    async def pause_audio(self, device):
        """wake word heard / announcement: alarm off; music DUCKED (Layer-4 mixer) or paused"""
        self.stop_ring(device)
        if hasattr(self.io, "duck"):
            self.io.duck(device, True)
            return
        p = self.players.get(device)
        if p and p.pause():
            await self.io.flush(device)

    async def resume_audio(self, device, reply=None):
        if hasattr(self.io, "duck"):
            self.io.duck(device, False)
        if reply is not None and reply.keep_music_paused:
            return
        p = self.players.get(device)
        if p and p.paused: p.resume()

    # ------------------------------------------------------------ main entry
    # actions that happen ON a speaker (so "kitchen wale speaker par ..." can redirect them)
    PER_SPEAKER = {"music_play", "music_next", "music_stop", "stop", "volume", "timer_set", "timer_query",
                   "timer_cancel", "alarm_set", "reminder_set", "announce"}

    def speakers(self):
        """{key: [names]} from config "speakers" + every connected speaker's own name"""
        sp = {k: list(v.get("names", [k])) + [k] for k, v in (self.cfg.get("speakers") or {}).items()}
        for n in (self.io.devices() if hasattr(self.io, "devices") else []):
            sp.setdefault(n, [n, n.split("@")[0].replace("-", " ").replace("_", " ")])
        return sp

    def _resolve(self, key):
        """config key -> connected speaker name ("device" field, else the key itself)"""
        return (self.cfg.get("speakers") or {}).get(key, {}).get("device", key)

    async def handle(self, text, device=None, lang=None):
        self.last_device = device = device or self.last_device
        dev = self._script(text, lang)
        target, text2 = nlu.extract_target(text, self.speakers())
        connected = self.io.devices() if hasattr(self.io, "devices") else [device]
        targets = [d for d in connected if d != device] if target == "*" else \
                  [self._resolve(target)] if target else [device]
        state = {"music": self.music_playing(targets[0] if target and target != "*" else device),
                 "facts": self.memory.facts()}
        intent = nlu.parse(text2, self.devices, self.now(), state)
        if intent and intent.name == "announce":
            r = await self._announce_to(intent.slots["text"], [t for t in targets if t != device] if target else
                                        [d for d in connected if d != device], target == "*" or not target, dev)
        elif intent and target == "*" and intent.name == "music_play" and len(connected) > 1:
            r = await self._music_group(intent.slots.get("query", ""), connected, dev)
            r.text = say("all_rooms", dev) + ": " + r.text
        elif intent and target and intent.name in self.PER_SPEAKER:
            if target == "*": targets = connected                 # music/stop on ALL speakers incl. this one
            rs = [await self.act(intent, t, dev) for t in targets]
            r = rs[0]
            room = say("all_rooms", dev) + ": " if target == "*" else say("room_prefix", dev, room=target.title())
            if r.text and targets != [device]: r.text = room.rstrip() + " " + r.text
            r.keep_music_paused = r.keep_music_paused and device in targets
            r.data = dict(r.data, speakers=targets)
        elif intent:
            r = await self.act(intent, device, dev)
        elif self.llm:
            r = await self._ask_llm(text, device, dev)
        else:
            r = Reply(say("didnt_get", dev), "unknown")
        if r.text and not r.stream:
            self.memory.add_turn(device, text, r.text)
        return r

    async def _announce_to(self, text, speakers, everywhere, dev):
        speakers = [s for s in speakers if s]
        if not speakers:
            return Reply(say("announce_none", dev), "announce")
        msg = say("announce_text", dev, text=text)
        async def one(s):
            await self.pause_audio(s)
            await self._play_tone(s, 0.6)
            await self.io.say(s, msg)
            await self.resume_audio(s)
        for s in speakers:
            asyncio.ensure_future(one(s))                    # all rooms at once, don't wait
        where = say("all_rooms", dev) if everywhere else ", ".join(x.title() for x in speakers) + \
            (" में" if dev else " mein")
        return Reply(say("announce_done", dev, where=where), "announce", {"speakers": speakers})

    def _script(self, text, lang):
        s = self.cfg.get("script", "auto")
        return s == "devanagari" or (s == "auto" and (is_dev(text) or lang == "hi" and is_dev(text)))

    # ------------------------------------------------------------ actions
    async def act(self, intent, device, dev):
        n, s = intent.name, intent.slots
        now = self.now()
        if n == "device":
            return await self._devices(s["devices"], s["state"], dev)
        if n == "device_query":
            return self._device_query(s["devices"], dev)
        if n == "announce":
            return await self._announce_to(s["text"], [d for d in (self.io.devices() if hasattr(self.io, "devices")
                                                                   else []) if d != device], True, dev)
        if n == "timer_set":
            if not s.get("seconds"): return Reply(say("timer_need_dur", dev), n)
            self.sched.add("timer", self.clock() + s["seconds"], device, label=s.get("label", ""), seconds=s["seconds"])
            return Reply(say("timer_set", dev, dur=say_duration(s["seconds"], dev)), n, s)
        if n == "timer_query":
            t = self.sched.list("timer")
            if not t: return Reply(say("timer_none", dev), n)
            return Reply(say("timer_left", dev, dur=say_duration(t[0]["due"] - self.clock(), dev)), n)
        if n == "timer_cancel":
            k = self.sched.cancel("timer")
            return Reply(say("timer_cancel", dev, n=k) if k else say("timer_none", dev), n)
        if n == "alarm_set":
            if not s.get("when"): return Reply(say("alarm_need_time", dev), n)
            self.sched.add("alarm", s["when"].timestamp(), device, daily=bool(s.get("daily")))
            key = "alarm_daily" if s.get("daily") else "alarm_set"
            return Reply(say(key, dev, when=say_clock(s["when"], now, dev)), n, {"when": s["when"].isoformat()})
        if n == "alarm_list":
            a = self.sched.list("alarm")
            if not a: return Reply(say("alarm_none", dev), n)
            items = ", ".join(say_clock(dt.datetime.fromtimestamp(i["due"]), now, dev) for i in a[:5])
            return Reply(say("alarm_list", dev, items=items), n)
        if n == "alarm_cancel":
            k = self.sched.cancel("alarm")
            return Reply(say("alarm_cancel", dev, n=k) if k else say("alarm_none", dev), n)
        if n == "reminder_set":
            if not s.get("when"): return Reply(say("rem_need", dev), n)
            text = s.get("text") or ("कुछ" if dev else "kuch")
            self.sched.add("reminder", s["when"].timestamp(), device, text=text)
            return Reply(say("rem_set", dev, when=self._when(s["when"], now, dev), text=text), n)
        if n == "time":
            return Reply(say("time", dev, t=say_clock(now, now, dev)), n)
        if n == "date":
            w, m = WEEKDAYS[dev][now.weekday()], MONTHS[dev][now.month - 1]
            return Reply(say("date", dev, d=f"{w}, {now.day} {m}"), n)
        if n == "weather":
            return await self._weather(s.get("city"), s.get("day", 0), dev)
        if n == "music_play":
            return await self._music(s.get("query", ""), device, dev)
        if n == "music_next":
            p = self.player(device)
            await self.io.flush(device)
            cur = p.next()
            return Reply(say("music_next", dev, title=Library.title(cur)) if cur else say("music_none", dev), n,
                         keep_music_paused=False)
        if n in ("music_stop", "stop"):
            self.stop_ring(device)
            await self._stop_group(device)                     # "gaana band karo" stops the group too
            p = self.players.get(device)
            if p: p.stop_now()
            await self.io.flush(device)
            return Reply("", n, keep_music_paused=True)
        if n == "volume":
            v = s["level"] if "level" in s else self.io.get_volume(device) + s["change"]
            v = max(0, min(100, int(v)))
            await self.io.set_volume(device, v)
            return Reply(say("volume", dev, v=v), n)
        if n == "remember":
            self.memory.remember(s["fact"]); return Reply(say("remembered", dev), n)
        if n == "name_set":
            self.memory.set_name(s["name"]); return Reply(say("name_saved", dev, name=s["name"]), n)
        if n == "name_query":
            nm = self.memory.name
            return Reply(say("name_is", dev, name=nm) if nm else say("name_unknown", dev), n)
        if n == "recall":
            f = self.memory.recall(s["query"])
            if f: return Reply(say("recall", dev, fact=f), n)
            if self.llm: return await self._ask_llm(s["query"], device, dev)
            return Reply(say("recall_none", dev), n)
        if n == "forget":
            self.memory.forget(s.get("all", True)); return Reply(say("forgot", dev), n)
        if n == "hello":
            nm = self.memory.name
            return Reply(say("hello", dev, name=f" {nm}" if nm else ""), n)
        if n == "thanks":
            return Reply(say("thanks", dev), n)
        if n == "help":
            return Reply(say("help", dev), n)
        return Reply(say("didnt_get", dev), n)

    def _when(self, when, now, dev):
        d = (when - now).total_seconds()
        if d < 3600 * 3:
            return (say_duration(d, dev) + (" बाद" if dev else " baad"))
        return say_clock(when, now, dev)

    async def _devices(self, keys, state, dev):
        """publish on/off; with a state_topic: skip if already in that state, wait for confirmation"""
        if not keys: return Reply(say("no_device", dev), "device")
        already, failed, unconfirmed, done = [], [], [], []
        waits = []
        for k in keys:
            d = self.devices[k]
            known = self.dev_state.get(k, {})
            st = state if state != "toggle" else ("off" if known.get("state") == "on" else "on")
            if known.get("src") == "device" and known.get("state") == st and len(keys) == 1:
                already.append((k, st)); continue
            if self.mqtt and d.get("topic"):
                if k in self._state_evt: self._state_evt[k].clear()
                if not await self.mqtt.publish(d["topic"], d.get(st, st.upper()), retain=d.get("retain", False)):
                    failed.append(k); continue
                if d.get("state_topic"):
                    waits.append((k, st))
                else:
                    self.dev_state[k] = {"state": st, "src": "sent", "t": time.time()}; done.append((k, st))
            else:
                print(f"[brain] (no MQTT) would set {k} -> {st}")
                self.dev_state[k] = {"state": st, "src": "sent", "t": time.time()}; done.append((k, st))
        if waits:                                               # all devices answer in parallel
            to = float(self.cfg.get("confirm_s", 1.5))
            async def wait(k, st):
                try:
                    await asyncio.wait_for(self._state_evt[k].wait(), to)
                    return k, st, self.dev_state.get(k, {}).get("state") == st
                except asyncio.TimeoutError:
                    return k, st, False
            for k, st, ok in await asyncio.gather(*(wait(k, st) for k, st in waits)):
                (done if ok else unconfirmed).append((k, st))
                if not ok: self.dev_state[k] = {"state": st, "src": "sent", "t": time.time()}
        data = {"devices": keys, "state": state, "already": [k for k, _ in already],
                "unconfirmed": [k for k, _ in unconfirmed], "failed": failed}
        if failed:
            return Reply(say("device_fail", dev, name=self._dname(failed[0], dev)), "device", data)
        if already and not done and not unconfirmed:
            k, st = already[0]
            return Reply(say("device_already_on" if st == "on" else "device_already_off", dev, name=self._dname(k, dev)),
                         "device", data)
        if unconfirmed and not done:
            return Reply(say("device_unconfirmed", dev, name=self._dname(unconfirmed[0][0], dev)), "device", data)
        if len(keys) > 1 and state == "off":
            return Reply(say("all_off", dev), "device", data)
        k, st = (done or unconfirmed)[-1]
        names = (" और " if dev else " aur ").join(self._dname(x, dev) for x, _ in done + unconfirmed)
        return Reply(say("device_on" if st == "on" else "device_off", dev, name=names), "device", data)

    def _device_query(self, keys, dev):
        k = keys[0]; name = self._dname(k, dev); st = self.dev_state.get(k)
        if st and st["src"] == "device":
            return Reply(say("device_is_on" if st["state"] == "on" else "device_is_off", dev, name=name),
                         "device_query", {"device": k, "state": st["state"]})
        if st:
            word = ("चालू" if st["state"] == "on" else "बंद") if dev else st["state"]
            return Reply(say("device_last", dev, name=name, state=word), "device_query", {"device": k, "state": st["state"]})
        return Reply(say("device_unknown", dev, name=name), "device_query", {"device": k})

    def _dname(self, key, dev):
        d = self.devices.get(key, {})
        return d.get("say_hi" if dev else "say", key) if dev else d.get("say", key)

    async def _weather(self, city, day, dev):
        try:
            w = await self.weather.areport(city, day)
        except Exception as e:
            print("[brain] weather:", repr(e))
            return Reply(say("weather_fail", dev), "weather")
        desc = describe(w["code"], dev)
        if day == 0 and "temp" in w:
            return Reply(say("weather_now", dev, desc=desc, **w), "weather", w)
        return Reply(say("weather_day", dev, desc=desc, day="कल" if dev else "kal", **w), "weather", w)

    async def _music(self, query, device, dev):
        self.library.rescan()
        if not self.library.files:
            return Reply(say("music_none", dev), "music_play")
        files, exact = self.library.search(query)
        await self.io.flush(device)
        self.player(device).play(files)
        if not hasattr(self.io, "duck"):
            # no mixer: one stream only, so hold the music until the reply has been spoken
            self.player(device).pause()
            self.player(device).pos_s = 0.0
        title = Library.title(files[0])
        key = "music_notfound" if query and not exact else "music_play"
        return Reply(say(key, dev, title=title, q=query), "music_play", {"file": files[0]})

    # ------------------------------------------------------------ scheduled things
    async def _fire(self, it):
        device = it.get("device") or self.last_device
        now = self.now()
        dev = self.cfg.get("script") == "devanagari"
        if it["kind"] == "timer":
            await self._announce(device, say("timer_done", dev, label=it.get("label", "")), ring_s=8)
        elif it["kind"] == "alarm":
            await self._announce(device, say("alarm_ring", dev, when=say_clock(now, now, dev)), ring_s=60)
        elif it["kind"] == "reminder":
            await self._announce(device, say("rem_fire", dev, text=it.get("text", "")), ring_s=0, chime=True)

    async def _announce(self, device, text, ring_s=0, chime=False):
        print(f"[brain] -> {device}: {text}")
        await self.pause_audio(device)
        if chime or ring_s:
            await self._play_tone(device, 0.6)
        await self.io.say(device, text)
        if ring_s:
            self.ringing[device] = asyncio.ensure_future(self._ring(device, ring_s))
        else:
            await self.resume_audio(device)

    async def _ring(self, device, seconds):
        try:
            end = time.time() + seconds
            while time.time() < end:
                await self._play_tone(device, 1.0)
                await asyncio.sleep(1.0)
        except asyncio.CancelledError:
            pass
        finally:
            self.ringing.pop(device, None)
        await self.resume_audio(device)

    def stop_ring(self, device):
        t = self.ringing.pop(device, None)
        if t: t.cancel()

    async def _play_tone(self, device, seconds):
        rate = self.io.spk_rate(device)
        n = int(seconds * rate)
        out = bytearray()
        for i in range(n):                                    # beep-beep pattern, 880/1175 Hz
            t = i / rate
            on = (t % 0.25) < 0.15
            f = 880.0 if (t % 0.5) < 0.25 else 1175.0
            out += int(9000 * on * math.sin(2 * math.pi * f * t)).to_bytes(2, "little", signed=True)
        if hasattr(self.io, "play_voice"):
            await self.io.play_voice(device, bytes(out))         # voice channel: music ducks
        else:
            await self.io.send_pcm(device, bytes(out))

    # ------------------------------------------------------------ LLM
    def _system_prompt(self, dev):
        now = self.now()
        facts = self.memory.facts()[-15:]
        nm = self.memory.name
        names = ", ".join(self.devices)
        return (f"You are {self.cfg.get('assistant_name', 'Jarvis')}, a voice assistant in a smart speaker in an "
                f"Indian home (city: {self.cfg.get('city')}). Now: {now:%A %d %B %Y, %H:%M}. "
                f"{'The user is ' + nm + '. ' if nm else ''}"
                "Your answer is SPOKEN by a text-to-speech voice: 1-2 short sentences, no lists, no markdown, "
                "no emojis, no URLs. "
                + ("Answer in Hindi written in Devanagari. " if dev else
                   "Answer in the language of the user; for Hindi/Hinglish write Roman Hinglish. ")
                + f"Smart-home devices you can control: {names}. Use the tools for actions (devices, timers, alarms, "
                  "reminders, weather, music, volume, remembering facts); never pretend an action was done without "
                  "calling the tool. If you don't know something, say so briefly."
                + (" Facts the user asked you to remember: " + "; ".join(facts) + "." if facts else ""))

    def tools(self):
        dev_enum = list(self.devices) or ["light"]
        def f(name, desc, props, req=()):
            return {"type": "function", "function": {"name": name, "description": desc,
                    "parameters": {"type": "object", "properties": props, "required": list(req)}}}
        return [
            f("control_device", "Switch a smart-home device on or off",
              {"device": {"type": "string", "enum": dev_enum}, "state": {"type": "string", "enum": ["on", "off"]}},
              ("device", "state")),
            f("set_timer", "Start a countdown timer", {"seconds": {"type": "number"}, "label": {"type": "string"}},
              ("seconds",)),
            f("set_alarm", "Set an alarm at a clock time", {"time": {"type": "string", "description": "HH:MM 24h"},
              "day": {"type": "string", "enum": ["today", "tomorrow"]}, "daily": {"type": "boolean"}}, ("time",)),
            f("set_reminder", "Remind the user later", {"text": {"type": "string"},
              "in_seconds": {"type": "number"}, "time": {"type": "string", "description": "HH:MM 24h"}}, ("text",)),
            f("cancel", "Cancel timers or alarms", {"what": {"type": "string", "enum": ["timer", "alarm", "reminder"]}},
              ("what",)),
            f("get_weather", "Weather today or tomorrow", {"city": {"type": "string"},
              "day": {"type": "string", "enum": ["today", "tomorrow"]}}),
            f("play_music", "Play songs from the local library", {"query": {"type": "string"}}),
            f("stop_music", "Stop the music", {}),
            f("set_volume", "Speaker volume 0-100", {"level": {"type": "integer"}}, ("level",)),
            f("remember", "Save a fact the user wants remembered", {"fact": {"type": "string"}}, ("fact",)),
        ]

    async def _tool(self, name, a, device, dev, collect):
        now = self.now()
        I = nlu.Intent
        def at(hhmm, day=0):
            h, m = (int(x) for x in str(hhmm).split(":")[:2])
            w = now.replace(hour=h, minute=m, second=0, microsecond=0) + dt.timedelta(days=day)
            return w if w > now else w + dt.timedelta(days=1)
        if name == "control_device":
            r = await self._devices([a["device"]] if a.get("device") in self.devices else [], a.get("state", "on"), False)
        elif name == "set_timer":
            r = await self.act(I("timer_set", {"seconds": float(a.get("seconds", 0)), "label": a.get("label", "")}), device, False)
        elif name == "set_alarm":
            r = await self.act(I("alarm_set", {"when": at(a["time"], 1 if a.get("day") == "tomorrow" else 0),
                                               "daily": bool(a.get("daily"))}), device, False)
        elif name == "set_reminder":
            when = now + dt.timedelta(seconds=float(a["in_seconds"])) if a.get("in_seconds") else \
                   at(a["time"]) if a.get("time") else None
            r = await self.act(I("reminder_set", {"when": when, "text": a.get("text", "")}), device, False)
        elif name == "cancel":
            r = await self.act(I(a.get("what", "timer") + "_cancel"), device, False) if a.get("what") != "reminder" \
                else Reply(f"{self.sched.cancel('reminder')} reminders cancelled")
        elif name == "get_weather":
            r = await self._weather(a.get("city"), 1 if a.get("day") == "tomorrow" else 0, False)
        elif name == "play_music":
            r = await self._music(a.get("query", ""), device, False)
        elif name == "stop_music":
            r = await self.act(I("music_stop"), device, False)
        elif name == "set_volume":
            r = await self.act(I("volume", {"level": int(a.get("level", 50))}), device, False)
        elif name == "remember":
            r = await self.act(I("remember", {"fact": a.get("fact", "")}), device, False)
        else:
            return f"unknown tool {name}"
        collect.append(r)
        return r.text or "done"

    async def _ask_llm(self, text, device, dev):
        msgs = [{"role": "system", "content": self._system_prompt(dev)}] + self.memory.turns(device) + \
               [{"role": "user", "content": text}]
        done = []
        execute = lambda n, a: self._tool(n, a, device, dev, done)
        if (self.cfg.get("llm") or {}).get("stream", True):
            return self._ask_llm_stream(msgs, text, device, dev, done, execute)
        try:
            t0 = time.time()
            answer = await self.llm.run(msgs, self.tools(), execute)
            print(f"[brain] LLM {time.time() - t0:.1f}s, tools {[r.intent for r in done]}")
        except LLMError as e:
            print("[brain] LLM error:", e)
            return Reply(say("llm_fail", dev), "llm_error")
        answer = answer.replace("*", "").replace("#", "").strip()
        keep = any(r.keep_music_paused for r in done)
        return Reply(answer or (done[-1].text if done else say("didnt_get", dev)), "llm",
                     {"tools": [r.intent for r in done]}, keep_music_paused=keep)

    def _ask_llm_stream(self, msgs, text, device, dev, done, execute):
        """returns at once; sentences arrive on reply.stream while the LLM is still writing"""
        q = asyncio.Queue()
        reply = Reply("", "llm", {"tools": []})
        split = SentenceSplitter()

        def on_text(piece):
            for sent in split.feed(piece): q.put_nowait(sent)

        async def worker():
            t0 = time.time()
            try:
                answer = await self.llm.run_stream(msgs, self.tools(), execute, on_text)
                for sent in split.flush(): q.put_nowait(sent)
                if not answer.strip():                          # model said nothing: speak the tool result
                    q.put_nowait(done[-1].text if done and done[-1].text else say("didnt_get", dev))
                reply.text = SentenceSplitter.clean(answer)
                print(f"[brain] LLM stream {time.time() - t0:.1f}s, tools {[r.intent for r in done]}")
            except LLMError as e:
                print("[brain] LLM error:", e)
                reply.intent = "llm_error"
                q.put_nowait(say("llm_fail", dev))
            finally:
                reply.data["tools"] = [r.intent for r in done]
                reply.keep_music_paused = any(r.keep_music_paused for r in done)
                if reply.text: self.memory.add_turn(device, text, reply.text)
                q.put_nowait(None)

        task = asyncio.ensure_future(worker())

        async def sentences():
            try:
                while True:
                    sent = await q.get()
                    if sent is None: return
                    yield sent
            finally:
                if not task.done(): task.cancel()                # barge-in: stop generating
        reply.stream = sentences()
        return reply
