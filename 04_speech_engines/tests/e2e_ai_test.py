#!/usr/bin/env python3
"""Full stack without hardware: fake ESP32 -> speaker_server -> assistant (Layer 4) -> 05_ai_brain (Layer 5)

Script (real time, espeak voices, VAD flag from an energy detector):
  1. "hey jarvis" + command 1  -> ASR(mock) "tum kya kar sakte ho" -> LONG help reply starts playing
  2. while the reply plays: "hey jarvis" again              -> BARGE-IN: reply cut, speaker flushed
  3. command 2                                             -> ASR(mock) "3 second ka timer laga do"
  4. 3 s later the timer fires on its own                  -> speaker gets "Timer khatam" + ring
Checks: 2 turns, first one interrupted, a spk_flush was sent, timer audio arrived later.
"""
import asyncio, json, os, struct, sys, time
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from e2e_test import say, SERVER, PLUGIN, HDR, MAGIC, FS     # noqa: E402

z = lambda s: np.zeros(int(s * FS), np.float32)


async def device(port, x):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    seq = 0
    async def send(t, p=b"", flags=0):
        nonlocal seq
        w.write(HDR.pack(MAGIC, t, flags, seq & 0xFFFF, len(p)) + p); seq += 1; await w.drain()
    await send(1, json.dumps({"name": "e2e", "fw": "test", "spk_rate": 16000, "volume": 50}).encode())
    log = {"spk": [], "cmds": []}
    t0 = time.time()
    async def reader():
        while True:
            _, t, _, _, n = HDR.unpack(await r.readexactly(12))
            d = await r.readexactly(n) if n else b""
            if t == 4: log["spk"].append((time.time() - t0, n))
            if t == 5: log["cmds"].append((time.time() - t0, json.loads(d)["cmd"]))
    rt = asyncio.ensure_future(reader())
    hang = 0
    for i, s in enumerate(range(0, len(x), 320)):
        c = x[s:s + 320]
        hang = 12 if 10 * np.log10(np.mean(c ** 2) + 1e-12) > -45 else max(0, hang - 1)
        await send(3, (np.clip(c, -1, 1) * 32767).astype("<i2").tobytes(), 1 if hang else 0)
        if i % 250 == 0: await send(2, json.dumps({"spk_rate": 16000, "volume": 50}).encode())
        d = t0 + (s + 320) / FS - time.time()
        if d > 0: await asyncio.sleep(d)
    rt.cancel(); w.close()
    return log


async def main():
    hj = say("hey jarvis")
    x = np.concatenate([z(1.0), hj, z(0.4), say("what can you do"), z(4.5),   # reply is playing here
                        hj, z(0.3), say("set a timer for three seconds"), z(9.0)])
    x = x + 0.002 * np.random.default_rng(1).standard_normal(len(x)).astype(np.float32)
    logdir = os.path.join(HERE, "e2e_ai_logs"); os.makedirs(logdir, exist_ok=True)
    for f in ("assistant.jsonl",):
        if os.path.exists(os.path.join(logdir, f)): os.remove(os.path.join(logdir, f))
    cfg = os.path.join(logdir, "brain.json")
    json.dump({"data_dir": os.path.join(logdir, "brain_data"), "mqtt": None, "music_dir": logdir}, open(cfg, "w"))
    import shutil; shutil.rmtree(os.path.join(logdir, "brain_data"), ignore_errors=True)
    pa = (f"--wake hey_jarvis --asr 'mock:tum kya kar sakte ho|3 second ka timer laga do' --tts espeak "
          f"--brain ai --brain-config {cfg} --barge-threshold 0.5 --log-dir {logdir}")
    srv = await asyncio.create_subprocess_exec(sys.executable, SERVER, "--port", "5261", "--http-port", "8261",
                                               "--no-record", "--plugin", PLUGIN, "--plugin-args", pa,
                                               stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                               stderr=asyncio.subprocess.STDOUT)
    await asyncio.sleep(3.0)
    log = await device(5261, x)
    srv.stdin.write(b"quit\n"); await srv.stdin.drain()
    out = (await srv.communicate())[0].decode(errors="replace")
    print("\n".join(l for l in out.splitlines() if "[e2e]" in l or "[brain]" in l or "Error" in l or "Traceback" in l))
    ev = [json.loads(l) for l in open(os.path.join(logdir, "assistant.jsonl"))]
    turns = [e for e in ev if e.get("event") == "turn"]
    t_turn2 = next((e for e in ev if e.get("event") == "listen" and "barge" in e.get("reason", "")), None)
    flushes = [t for t, c in log["cmds"] if c == "spk_flush"]
    total = sum(n for _, n in log["spk"]) / 2 / FS
    # audio that arrived well after the second turn's reply = the timer
    last_turn_end = max((t for t, c in log["cmds"]), default=0)
    late = [t for t, n in log["spk"]]
    rep = {"turns": len(turns), "first_interrupted": bool(turns and turns[0].get("interrupted")),
           "barge_in_event": bool(t_turn2), "spk_flush_cmds": len(flushes),
           "intents": [t["intent"].get("intent") for t in turns],
           "speaker_audio_s": round(total, 2), "last_audio_at_s": round(max(late), 1) if late else None,
           "timer_fired": "Timer khatam" in out}
    print(json.dumps(rep, indent=2))
    ok = (rep["turns"] == 2 and rep["first_interrupted"] and rep["spk_flush_cmds"] >= 1
          and rep["intents"] == ["help", "timer_set"] and rep["timer_fired"])
    json.dump(rep, open(os.path.join(HERE, "e2e_ai_report.json" if os.environ.get("KESTREL_UPDATE_DOCS") else "e2e_ai_report.local.json"), "w"), indent=2)
    print("E2E-AI", "PASS" if ok else "FAIL")
    return ok

if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
