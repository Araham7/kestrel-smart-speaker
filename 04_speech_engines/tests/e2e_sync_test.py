#!/usr/bin/env python3
"""Multi-room sync test: are two speakers playing the SAME sample at the SAME moment?

Two simulated ESP32s (02_firmware_drivers/tools/fake_sync_device.py) with
  * clocks 80 s apart and crystals +40 / -35 ppm off (2x worse than a real ESP32 crystal)
  * random Wi-Fi delay 0.5-6 ms each way on the clock pings, and the bedroom is a "far room":
    its audio arrives 70 ms later than the kitchen's (weak Wi-Fi)
"kitchen" hears "hey jarvis, play music everywhere" (mock ASR -> "sab speakers par gaana chalao").
The song is a click every 0.5 s. Each fake speaker logs the TRUE time every sample leaves it,
so we can compare the clicks of both rooms against the real clock.

Run twice: with the sync firmware (SPK_SYNC) and with old firmware (no "sync" capability).
"""
import asyncio, json, os, shutil, subprocess, sys, tempfile, time
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..")); sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "02_firmware_drivers", "tools"))
from e2e_test import say, SERVER, PLUGIN, FS     # noqa: E402
from fake_sync_device import FakeSyncDevice      # noqa: E402

SECONDS = 32


def clicks(dev):
    x, t0 = dev.played_audio()
    # a click is ONE loud sample with quiet neighbours (speech under it is smooth at 16 kHz)
    a = np.abs(x)
    nb = np.maximum(np.r_[0, a[:-1]], np.r_[a[1:], 0])
    idx = np.flatnonzero((a > 0.05) & (nb < 0.3 * a))
    out, last = [], -10**9
    for i in idx:
        if i - last > dev.rate * 0.05: out.append(t0 + i / dev.true_rate)
        last = i
    out = np.array(out)
    if len(out) < 2: return out
    # the kitchen also speaks the reply ("Sab speakers par: ...") over the music, and espeak has
    # a few spiky samples: keep only hits that sit on this room's own 0.5 s click grid
    ph = (out - out[0]) % 0.5                          # the most common phase = the real clicks
    hist, edges = np.histogram(ph, bins=100, range=(0, 0.5))
    p0 = edges[np.argmax(hist)] + 0.0025
    dev_ = (ph - p0 + 0.25) % 0.5 - 0.25
    return out[np.abs(dev_) < 0.03]


async def scenario(sync, port, tmp):
    music = os.path.join(tmp, "music"); os.makedirs(music, exist_ok=True)
    song = np.zeros(FS * 60, np.float32); song[::FS // 2] = 0.9            # click every 0.5 s
    import wave
    with wave.open(os.path.join(music, "Click_Track.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(FS); w.writeframes((song * 32767).astype("<i2").tobytes())
    cfg = os.path.join(tmp, f"brain_{sync}.json")
    json.dump({"data_dir": os.path.join(tmp, f"data_{sync}"), "mqtt": None, "music_dir": music}, open(cfg, "w"))
    pa = (f"--wake hey_jarvis --asr 'mock:sab speakers par gaana chalao' --tts espeak --brain ai "
          f"--brain-config {cfg} --log-dir {os.path.join(tmp, 'logs')}")
    srv = await asyncio.create_subprocess_exec(sys.executable, SERVER, "--port", str(port), "--http-port", str(port + 1000),
                                               "--no-record", "--plugin", PLUGIN, "--plugin-args", pa,
                                               stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                               stderr=asyncio.subprocess.STDOUT)
    await asyncio.sleep(3.0)
    mic = np.concatenate([np.zeros(FS, np.float32), say("hey jarvis"), np.zeros(int(0.4 * FS), np.float32),
                          say("play music everywhere")])
    a = FakeSyncDevice("kitchen", offset_s=+50.0, drift_ppm=+40, sync=sync, seed=1, net_delay_ms=5)
    b = FakeSyncDevice("bedroom", offset_s=-30.0, drift_ppm=-35, sync=sync, seed=2, net_delay_ms=70)
    await asyncio.gather(a.run("127.0.0.1", port, mic, SECONDS), b.run("127.0.0.1", port, None, SECONDS))
    srv.stdin.write(b"quit\n"); await srv.stdin.drain()
    out = (await srv.communicate())[0].decode(errors="replace")
    ca, cb = clicks(a), clicks(b)
    diffs = []
    if len(ca) and len(cb):
        start = max(ca[0], cb[0]) + 3.0                        # let the clock filter settle
        for t in ca[ca > start]:
            j = np.argmin(abs(cb - t))
            if abs(cb[j] - t) < 0.25: diffs.append((cb[j] - t) * 1000)
    d = np.abs(np.array(diffs)) if diffs else np.array([np.nan])
    return {"sync_firmware": sync, "clicks_compared": len(diffs),
            "median_ms": round(float(np.median(d)), 2), "p95_ms": round(float(np.percentile(d, 95)), 2),
            "max_ms": round(float(np.max(d)), 2), "over_10ms": int(np.sum(d > 10)), "kitchen_sync": a.stats, "bedroom_sync": b.stats,
            "server_lines": [l for l in out.splitlines() if "multiroom" in l or "[brain]" in l or "Error" in l][:6]}


async def main():
    tmp = tempfile.mkdtemp()
    with_sync = await scenario(True, 5270, tmp)
    without = await scenario(False, 5272, tmp)
    shutil.rmtree(tmp, ignore_errors=True)
    rep = {"with_sync": with_sync, "without_sync": without}
    print(json.dumps(rep, indent=2))
    ok = (with_sync["clicks_compared"] >= 30 and with_sync["p95_ms"] < 5.0
          and without["clicks_compared"] >= 1)
    json.dump(rep, open(os.path.join(HERE, "e2e_sync_report.json" if os.environ.get("KESTREL_UPDATE_DOCS") else "e2e_sync_report.local.json"), "w"), indent=2)
    print("E2E-SYNC", "PASS" if ok else "FAIL")
    return ok

if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
