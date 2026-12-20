#!/usr/bin/env python3
"""Streaming test of a wake-word model on UNSEEN voices (tests/data/test).

Stream A: test positives placed between negatives over room noise -> detection rate.
Stream B: only negatives + noise for a long time -> false alarms per hour.
The detector is fed 20 ms chunks, exactly like packets from the ESP32.
"""
import glob, json, os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from engines.audio_utils import read_wav, FS               # noqa: E402
from wakeword.detector import WakeWordDetector             # noqa: E402


def run(det, x):
    det.reset(); hits = []
    for s in range(0, len(x), 320):
        if det.process(x[s:s + 320]): hits.append((s + 320) / FS)
    return hits


def main(model=os.path.join(HERE, "wakeword_test.npz"), data=os.path.join(HERE, "data", "test")):
    rng = np.random.default_rng(3)
    pos = [read_wav(p)[0] for p in sorted(glob.glob(os.path.join(data, "pos", "*.wav")))]
    neg = [read_wav(p)[0] for p in sorted(glob.glob(os.path.join(data, "neg", "n*.wav")))]
    det = WakeWordDetector(model)

    # A: detection
    parts, marks, t = [], [], 0
    for p in pos:
        g = [neg[rng.integers(len(neg))], np.zeros(int(rng.uniform(0.5, 1.5) * FS), np.float32)]
        for seg in g: parts.append(seg); t += len(seg)
        gain = 10 ** (rng.uniform(-6, 3) / 20)
        parts.append(p * gain); marks.append((t / FS, (t + len(p)) / FS)); t += len(p)
        parts.append(np.zeros(int(0.8 * FS), np.float32)); t += int(0.8 * FS)
    a = np.concatenate(parts)
    a = a + 0.004 * rng.standard_normal(len(a)).astype(np.float32)
    hits = run(det, a)
    found = sum(any(s - 0.2 <= h <= e + 1.0 for h in hits) for s, e in marks)
    false_a = sum(not any(s - 0.2 <= h <= e + 1.0 for s, e in marks) for h in hits)

    # B: false alarms on 30 min of negatives
    parts = []
    total = 0
    while total < 30 * 60 * FS:
        seg = neg[rng.integers(len(neg))] * 10 ** (rng.uniform(-8, 4) / 20)
        parts += [seg, np.zeros(int(rng.uniform(0.2, 2.0) * FS), np.float32)]
        total += len(seg) + len(parts[-1])
    b = np.concatenate(parts); b = b + 0.004 * rng.standard_normal(len(b)).astype(np.float32)
    fb = run(det, b)
    hours = len(b) / FS / 3600
    rep = {"phrase": det.phrase, "threshold": det.threshold,
           "test_positives": len(marks), "detected": found, "detection_pct": 100 * found / len(marks),
           "false_alarms_in_stream_A": false_a,
           "negative_stream_hours": round(hours, 2), "false_alarms_B": len(fb),
           "false_alarms_per_hour": len(fb) / hours}
    print(json.dumps(rep, indent=2))
    return rep


if __name__ == "__main__":
    main(*sys.argv[1:])
