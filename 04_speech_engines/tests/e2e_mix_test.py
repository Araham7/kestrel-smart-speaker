#!/usr/bin/env python3
"""Full stack, TWO fake speakers ("kitchen" talks, "bedroom" only listens), real mixer:

  t~1   kitchen: "hey jarvis" + "play some music"        -> 440 Hz test song starts on KITCHEN
  t~11  kitchen: "hey jarvis" (music must go to -30 dB)  + "play music in the bedroom"
                                                        -> song starts on BEDROOM; reply ducks kitchen to -18 dB
  t~21  kitchen: "hey jarvis" + a question               -> fake LLM streams the answer sentence by sentence
Checks (on the PCM the fake kitchen device received):
  * music at full level, at the reply-duck level and at the listen-duck level all occur
  * bedroom received the song;  LLM: first audio before the LLM finished writing
"""
import asyncio, json, os, shutil, subprocess, sys, time
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..")); sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "05_ai_brain", "tests"))
from e2e_test import say, SERVER, PLUGIN, HDR, MAGIC, FS     # noqa: E402
import fake_llm                                               # noqa: E402

z = lambda s: np.zeros(int(s * FS), np.float32)


async def device(port, name, x, seconds):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    seq = 0
    async def send(t, p=b"", flags=0):
        nonlocal seq
        w.write(HDR.pack(MAGIC, t, flags, seq & 0xFFFF, len(p)) + p); seq += 1; await w.drain()
    await send(1, json.dumps({"name": name, "fw": "test", "spk_rate": 16000, "volume": 50}).encode())
    got = bytearray()
    async def reader():
        while True:
            _, t, _, _, n = HDR.unpack(await r.readexactly(12))
            d = await r.readexactly(n) if n else b""
            if t == 4: got.extend(d)
    rt = asyncio.ensure_future(reader())
    t0 = time.time(); hang = 0
    n_total = int(seconds * FS)
    for i, s in enumerate(range(0, n_total, 320)):
        c = x[s:s + 320] if s < len(x) else np.zeros(320, np.float32)
        if len(c) < 320: c = np.pad(c, (0, 320 - len(c)))
        hang = 12 if 10 * np.log10(np.mean(c ** 2) + 1e-12) > -45 else max(0, hang - 1)
        await send(3, (np.clip(c, -1, 1) * 32767).astype("<i2").tobytes(), 1 if hang else 0)
        if i % 250 == 0: await send(2, json.dumps({"spk_rate": 16000, "volume": 50}).encode())
        d = t0 + (s + 320) / FS - time.time()
        if d > 0: await asyncio.sleep(d)
    rt.cancel(); w.close()
    return np.frombuffer(bytes(got), "<i2").astype(np.float32) / 32768.0


def tone_level(x, f=440.0, win=800):
    n = np.arange(win); e = np.exp(-2j * np.pi * f * n / FS)
    return np.array([2 * abs(np.dot(x[i:i + win], e)) / win for i in range(0, len(x) - win, win)])


async def main():
    logdir = os.path.join(HERE, "e2e_mix_logs"); shutil.rmtree(logdir, ignore_errors=True); os.makedirs(logdir)
    music = os.path.join(logdir, "music"); os.makedirs(music)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "aevalsrc=0.5*sin(2*PI*440*t):d=120",
                    "-ar", "44100", os.path.join(music, "Test_Tone.mp3")], check=True)
    llm = fake_llm.serve()
    cfg = os.path.join(logdir, "brain.json")
    json.dump({"data_dir": os.path.join(logdir, "data"), "mqtt": None, "music_dir": music,
               "llm": {"enabled": True, "stream": True, "base_url": f"http://127.0.0.1:{llm.server_address[1]}/v1"}},
              open(cfg, "w"))
    hj = say("hey jarvis")
    x = np.concatenate([z(1.0), hj, z(0.4), say("play some music"), z(9.0 - 0),
                        hj, z(1.2), say("play music in the bedroom"), z(8.0),
                        hj, z(0.4), say("tell me a fun fact"), z(12.0)])
    x = x + 0.002 * np.random.default_rng(2).standard_normal(len(x)).astype(np.float32)
    secs = len(x) / FS
    asr = "mock:gaana chalao|bedroom wale speaker par gaana chalao|koi mazedaar baat batao"
    pa = f"--wake hey_jarvis --asr '{asr}' --tts espeak --brain ai --brain-config {cfg} --log-dir {logdir}"
    srv = await asyncio.create_subprocess_exec(sys.executable, SERVER, "--port", "5262", "--http-port", "8262",
                                               "--no-record", "--plugin", PLUGIN, "--plugin-args", pa,
                                               stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                               stderr=asyncio.subprocess.STDOUT)
    await asyncio.sleep(3.0)
    kitchen, bedroom = await asyncio.gather(device(5262, "kitchen", x, secs),
                                            device(5262, "bedroom", np.zeros(1, np.float32), secs))
    srv.stdin.write(b"quit\n"); await srv.stdin.drain()
    out = (await srv.communicate())[0].decode(errors="replace")
    llm.shutdown()
    print("\n".join(l for l in out.splitlines() if "[kitchen]" in l or "[brain]" in l or "Traceback" in l or "Error" in l))
    ev = [json.loads(l) for l in open(os.path.join(logdir, "assistant.jsonl"))]
    turns = [e for e in ev if e.get("event") == "turn"]

    lv = tone_level(kitchen)
    print("level/s:", " ".join(f"{v:.2f}" for v in lv.reshape(-1)[: len(lv) // 20 * 20].reshape(-1, 20).max(1)))
    full = float(np.percentile(lv, 95))
    duck = int(np.sum((lv > full * 0.08) & (lv < full * 0.2)))      # around -18 dB (0.126)
    listen = int(np.sum((lv > full * 0.018) & (lv < full * 0.05)))   # around -30 dB (0.032)
    rep = {"turns": len(turns), "intents": [t["intent"].get("intent") for t in turns],
           "kitchen_audio_s": round(len(kitchen) / FS, 1), "bedroom_audio_s": round(len(bedroom) / FS, 1),
           "music_full_level": round(full, 3),
           "windows_at_reply_duck(-18dB)": duck, "windows_at_listen_duck(-30dB)": listen,
           "llm_first_audio_s": turns[-1].get("first_audio_s") if turns else None,
           "llm_turn_total_s": turns[-1].get("total_s") if turns else None,
           "llm_reply": turns[-1].get("reply") if turns else None}
    print(json.dumps(rep, indent=2, ensure_ascii=False))
    ok = (len(turns) == 3 and rep["intents"] == ["music_play", "music_play", "llm"] and full > 0.3
          and duck >= 10 and listen >= 10 and rep["bedroom_audio_s"] > 3
          and rep["llm_first_audio_s"] is not None and rep["llm_first_audio_s"] < rep["llm_turn_total_s"] - 1.0)
    json.dump(rep, open(os.path.join(HERE, "e2e_mix_report.json" if os.environ.get("KESTREL_UPDATE_DOCS") else "e2e_mix_report.local.json"), "w"), indent=2, ensure_ascii=False)
    shutil.rmtree(music, ignore_errors=True)
    print("E2E-MIX", "PASS" if ok else "FAIL")
    return ok

if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
