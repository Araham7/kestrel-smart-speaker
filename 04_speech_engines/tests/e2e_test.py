#!/usr/bin/env python3
"""End-to-end test of the whole Layer-4 loop WITHOUT hardware:

  fake ESP32 (this script) --TCP--> speaker_server.py + assistant.py plugin
     mic stream: silence, "hey jarvis", "light on karo", silence, "hey jarvis", "what time is it"
     (espeak voices, real-time paced, VAD flag from a simple energy detector)

ASR is MOCKED here (Whisper models can't be downloaded in the test sandbox) unless you pass
--asr whisper:small on a machine that has the model. Wake word and TTS are REAL.
"""
import argparse, asyncio, json, os, struct, subprocess, sys, time
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from engines.audio_utils import read_wav, resample, FS   # noqa: E402

SERVER = os.path.join(HERE, "..", "..", "02_firmware_drivers", "tools", "speaker_server.py")
PLUGIN = os.path.join(HERE, "..", "assistant.py")
MAGIC = 0x314B5053
HDR = struct.Struct("<IBBHI")


def say(text, voice="en-us", speed=150):
    wav = subprocess.run(["espeak-ng", "-v", voice, "-s", str(speed), "--stdout", text],
                         capture_output=True, check=True).stdout
    x, r = read_wav(wav)
    return resample(x, r, FS) * 0.6


def build_stream():
    z = lambda s: np.zeros(int(s * FS), np.float32)
    parts = [z(1.0), say("hey jarvis"), z(0.4), say("light on karo"), z(5.0),
             say("hey jarvis", "en-gb"), z(0.4), say("what time is it", "en-gb"), z(5.0)]
    x = np.concatenate(parts)
    return x + 0.002 * np.random.default_rng(0).standard_normal(len(x)).astype(np.float32)


async def device(port, seconds_extra=1.0):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    seq = 0
    async def send(t, p=b"", flags=0):
        nonlocal seq
        w.write(HDR.pack(MAGIC, t, flags, seq & 0xFFFF, len(p)) + p); seq += 1
        await w.drain()
    await send(1, json.dumps({"name": "e2e", "fw": "test", "spk_rate": 16000, "mic_rate": 16000}).encode())
    got = {"spk_bytes": 0}

    async def reader():
        while True:
            h = await r.readexactly(12)
            _, t, _, _, n = HDR.unpack(h)
            d = await r.readexactly(n) if n else b""
            if t == 4: got["spk_bytes"] += n
    rt = asyncio.ensure_future(reader())

    x = build_stream()
    hang, t0 = 0, time.time()
    for i, s in enumerate(range(0, len(x), 320)):
        c = x[s:s + 320]
        e = 10 * np.log10(np.mean(c ** 2) + 1e-12)
        hang = 12 if e > -45 else max(0, hang - 1)               # toy VAD: energy + 240 ms hangover
        await send(3, (np.clip(c, -1, 1) * 32767).astype("<i2").tobytes(), 1 if hang else 0)
        if i % 250 == 0:
            await send(2, json.dumps({"spk_rate": 16000}).encode())
        delay = t0 + (s + 320) / FS - time.time()                # real-time pacing
        if delay > 0: await asyncio.sleep(delay)
    await asyncio.sleep(seconds_extra)
    rt.cancel(); w.close()
    return got, len(x) / FS


async def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--asr", default="mock:light on karo")
    a = ap.parse_args()
    port = 5260
    logdir = os.path.join(HERE, "e2e_logs")
    if os.path.exists(os.path.join(logdir, "assistant.jsonl")): os.remove(os.path.join(logdir, "assistant.jsonl"))
    plugin_args = f"--wake hey_jarvis --asr '{a.asr}' --tts espeak --log-dir {logdir}"
    srv = await asyncio.create_subprocess_exec(
        sys.executable, SERVER, "--port", str(port), "--http-port", "8260", "--no-record",
        "--plugin", PLUGIN, "--plugin-args", plugin_args,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    await asyncio.sleep(3.0)                                      # model loading
    got, dur = await device(port)
    srv.stdin.write(b"quit\n"); await srv.stdin.drain()
    out = (await srv.communicate())[0].decode(errors="replace")
    events = [json.loads(l) for l in open(os.path.join(logdir, "assistant.jsonl"))]
    turns = [e for e in events if e.get("event") == "turn"]
    wakes = [e for e in events if e.get("event") == "listen"]
    print("\n".join(l for l in out.splitlines() if "[e2e]" in l or "assistant" in l or "plugin" in l))
    rep = {"stream_seconds": round(dur, 1), "wake_detections": len(wakes), "turns": len(turns),
           "intents": [t["intent"]["intent"] for t in turns],
           "speaker_audio_received_s": round(got["spk_bytes"] / 2 / FS, 2),
           "turn_latency_s": [t["total_s"] for t in turns]}
    print(json.dumps(rep, indent=2))
    ok = len(wakes) >= 2 and len(turns) >= 2 and got["spk_bytes"] > FS * 2
    print("E2E", "PASS" if ok else "FAIL")
    json.dump(rep, open(os.path.join(HERE, "e2e_report.json"), "w"), indent=2)
    return ok


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
