#!/usr/bin/env python3
"""Does the ESP32 C wake word compute the same thing as python?

Builds the eval stream (unseen test voices between negatives), runs
  (1) wakeword.detector.WakeWordDetector (numpy)  and
  (2) ondevice_test/ww_host (the exact C file that goes into the firmware, built for the PC)
and compares every score + the detections.
"""
import json, os, subprocess, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "tests"))
from wakeword.detector import WakeWordDetector   # noqa: E402
import eval_wakeword as ev                        # noqa: E402
import glob                                       # noqa: E402
from engines.audio_utils import read_wav, FS       # noqa: E402

model = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "tests", "wakeword_mfcc.npz")
rng = np.random.default_rng(5)
data = os.path.join(HERE, "..", "tests", "data", "test")
pos = [read_wav(p)[0] for p in sorted(glob.glob(os.path.join(data, "pos", "*.wav")))]
neg = [read_wav(p)[0] for p in sorted(glob.glob(os.path.join(data, "neg", "n*.wav")))]
if not pos or not neg:
    sys.exit("no test clips: run  python3 tests/make_espeak_dataset.py --phrase 'hey speaker'  first")
parts, marks, t = [np.zeros(FS, np.float32)], [], FS
for p in pos:
    for seg in (neg[rng.integers(len(neg))], np.zeros(int(rng.uniform(0.5, 1.5) * FS), np.float32)):
        parts.append(seg); t += len(seg)
    parts.append(p); marks.append((t / FS, (t + len(p)) / FS)); t += len(p)
    parts.append(np.zeros(int(0.8 * FS), np.float32)); t += int(0.8 * FS)
x = np.concatenate(parts) + 0.004 * rng.standard_normal(t).astype(np.float32)
pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
xq = pcm.astype(np.float32) / 32768.0                      # both sides see the same int16 audio

det = WakeWordDetector(model)
py, py_hits = {}, []
for s in range(0, len(xq), 320):
    n0 = len(det.scores) and det.last_score
    fired = det.process(xq[s:s + 320])
    tt = s + 320                                           # chunk end; hop 1280 divides 320*4
    if tt % 1280 == 0: py[tt] = det.last_score
    if fired: py_hits.append(tt / FS)

out = subprocess.run([os.path.join(HERE, "ww_host")], input=pcm.tobytes(), capture_output=True, check=True).stdout.decode()
c, c_hits = {}, []
for line in out.split("\n"):
    if not line: continue
    tc, sc, f = line.split(); tc = int(tc) + 80                # C decides 80 samples earlier, same window
    c[tc] = float(sc)
    if f == "1": c_hits.append(tc / FS)

common = sorted(set(py) & set(c) - set(range(0, FS + 1)))
d = np.array([abs(py[k] - c[k]) for k in common])
found = lambda hits: sum(any(s - 0.2 <= h <= e + 1.0 for h in hits) for s, e in marks)
rep = {"decisions_compared": len(common), "max_abs_score_diff": float(d.max()), "mean_abs_diff": float(d.mean()),
       "python_detected": found(py_hits), "c_detected": found(c_hits), "positives": len(marks),
       "python_detections": len(py_hits), "c_detections": len(c_hits)}
print(json.dumps(rep, indent=2))
json.dump(rep, open(os.path.join(HERE, "compare_report.json"), "w"), indent=2)
