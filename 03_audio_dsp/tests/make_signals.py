#!/usr/bin/env python3
"""Synthetic test audio for the Layer-3 DSP (16 kHz, 16-bit mono WAVs).

Real speech recordings would be better (and you should use your own from
tools/speaker_server.py later), but synthetic signals have one big advantage:
we KNOW every component (clean speech, noise, echo, where speech is), so we can
measure exactly what each block did.

"Speech-like" signal = syllables: voiced part (harmonics of a varying pitch,
shaped by 3 formant resonators) + short unvoiced "s/sh" noise bursts, grouped
into words and sentences with pauses. Not intelligible, but has speech's
spectrum, rhythm and on/off structure.

Writes into ./signals/:
  noise_mic.wav, noise_clean.wav, noise_noise.wav, noise_truth.npy
  echo_mic.wav, echo_ref.wav, echo_near.wav, echo_echo.wav, echo_regions.json
  level_mic.wav, level_truth.npy
"""
import json, os
import numpy as np
from scipy.signal import lfilter

FS = 16000
FRAME = 256
rng = np.random.default_rng(1234)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "signals")


def resonator(x, f, bw):
    r = np.exp(-np.pi * bw / FS)
    th = 2 * np.pi * f / FS
    return lfilter([1 - r], [1, -2 * r * np.cos(th), r * r], x)


def syllable(f0, dur, formants, fricative):
    n = int(dur * FS)
    t = np.arange(n) / FS
    pitch = f0 * (1 + 0.08 * np.sin(2 * np.pi * rng.uniform(2, 5) * t))      # intonation
    phase = 2 * np.pi * np.cumsum(pitch) / FS
    src = sum(np.sin(h * phase) / h for h in range(1, 25) if h * f0 < 7000)
    v = sum(resonator(src, f, bw) * g for (f, bw, g) in formants)
    env = np.sin(np.pi * np.linspace(0, 1, n)) ** 0.6
    v = v * env
    if fricative:                                              # "s"/"sh" at onset
        m = int(0.06 * FS)
        nz = rng.standard_normal(m)
        nz = resonator(nz, rng.uniform(3500, 6000), 1500)
        v[:m] += nz * np.hanning(m) * 0.5
    return v


def speech(seconds, f0_base, start_silence=0.6, pause=(0.25, 0.7)):
    """Returns (signal, truth_mask per sample)."""
    x = np.zeros(int(seconds * FS)); truth = np.zeros_like(x, dtype=bool)
    pos = int(start_silence * FS)
    vowels = [[(700, 110, 1), (1220, 120, .5), (2600, 160, .3)],     # a
              [(300, 60, 1), (2300, 120, .4), (3000, 200, .3)],      # i
              [(450, 80, 1), (1000, 100, .5), (2400, 160, .2)],      # o
              [(400, 70, 1), (1900, 120, .5), (2500, 160, .3)]]      # e
    while pos < len(x) - FS // 2:
        for _ in range(rng.integers(2, 5)):                    # a word = 2-4 syllables
            if pos >= len(x) - FS // 4:
                break
            d = rng.uniform(0.12, 0.28)
            s = syllable(f0_base * rng.uniform(0.85, 1.2), d, vowels[rng.integers(4)], rng.random() < 0.4)
            end = min(pos + len(s), len(x))
            x[pos:end] += s[:end - pos]; truth[pos:end] = True
            pos = end + int(rng.uniform(0.0, 0.04) * FS)
        pos += int(rng.uniform(*pause) * FS)                   # gap between words
    x /= np.max(np.abs(x)) + 1e-9
    return x, truth


def pink_noise(n):
    w = rng.standard_normal(n)
    b = [0.049922035, -0.095993537, 0.050612699, -0.004408786]   # Paul Kellet's pink filter
    a = [1, -2.494956002, 2.017265875, -0.522189400]
    p = lfilter(b, a, w)
    return p / np.std(p)


def rms_db(x):
    return 10 * np.log10(np.mean(x ** 2) + 1e-20)


def set_db(x, db, mask=None):
    ref = x[mask] if mask is not None else x
    return x * 10 ** ((db - rms_db(ref)) / 20)


def save(name, x):
    import wave
    y = np.clip(np.round(x * 32767), -32768, 32767).astype("<i2")
    with wave.open(os.path.join(OUT, name), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(FS); w.writeframes(y.tobytes())


def frame_truth(mask):
    nf = len(mask) // FRAME
    return mask[:nf * FRAME].reshape(nf, FRAME).mean(1) > 0.3


def main():
    os.makedirs(OUT, exist_ok=True)
    dur = 12.0
    n = int(dur * FS)
    t = np.arange(n) / FS

    # 1) speech + fan/hum/DC noise at ~5 dB SNR
    s, m = speech(dur, 140)
    s = set_db(s, -26, m)
    noise = set_db(pink_noise(n), -31) + 10 ** (-40 / 20) * np.sin(2 * np.pi * 50 * t) + 0.01   # fan + hum + DC
    save("noise_clean.wav", s); save("noise_noise.wav", noise); save("noise_mic.wav", s + noise)
    np.save(os.path.join(OUT, "noise_truth.npy"), frame_truth(m))

    # 2) echo: far-end voice through a room, then double talk, then near only
    far, fm = speech(dur, 210, start_silence=0.3, pause=(0.1, 0.3))
    far = set_db(far, -16, fm)
    far[int(9 * FS):] = 0                                        # far-end stops at 9 s
    D = int(0.040 * FS)                                          # 40 ms acoustic+buffer delay
    L = int(0.025 * FS)                                          # 25 ms room tail
    h = rng.standard_normal(L) * np.exp(-np.arange(L) / (0.006 * FS))
    h[0] += 3.0
    h = h / np.sqrt(np.sum(h ** 2)) * 10 ** (-6 / 20)            # echo 6 dB below speaker level
    echo = np.zeros(n); echo[D:] = lfilter(h, [1], far)[:n - D]
    near, nm = speech(dur, 120, start_silence=6.0)               # near-end talker starts at 6 s
    near = set_db(near, -24, nm)
    bg = set_db(pink_noise(n), -60)
    save("echo_ref.wav", far); save("echo_near.wav", near); save("echo_echo.wav", echo)
    save("echo_mic.wav", near + echo + bg)
    json.dump({"far_only": [0.5, 6.0], "double_talk": [6.0, 9.0], "near_only": [9.0, 12.0],
               "true_delay_samples": D}, open(os.path.join(OUT, "echo_regions.json"), "w"))
    np.save(os.path.join(OUT, "echo_near_truth.npy"), frame_truth(nm))

    # 3) level: very quiet talker (0-6 s), then loud talker (6-12 s)
    q, qm = speech(6.0, 150); l, lm = speech(6.0, 150)
    q = set_db(q, -44, qm); l = set_db(l, -12, lm)
    lv = np.concatenate([q, l]) + set_db(pink_noise(n), -65)
    save("level_mic.wav", lv)
    np.save(os.path.join(OUT, "level_truth.npy"), frame_truth(np.concatenate([qm, lm])))
    print("signals written to", OUT)


if __name__ == "__main__":
    main()
