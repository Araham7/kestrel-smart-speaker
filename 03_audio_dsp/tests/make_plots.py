#!/usr/bin/env python3
"""Pictures for the README (run after evaluate.py). Writes ../docs/*.png"""
import csv, os, wave
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
SIG, RES = os.path.join(HERE, "signals"), os.path.join(HERE, "results")
DOC = os.path.join(HERE, "..", "docs") if os.environ.get("KESTREL_UPDATE_DOCS") else os.path.join(RES, "plots")
FS, FRAME = 16000, 256


def rd(p):
    with wave.open(p) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768.0


def spec(ax, x, title):
    ax.specgram(x + 1e-9, NFFT=512, Fs=FS, noverlap=256, cmap="magma", vmin=-130, vmax=-40)
    ax.set_title(title, fontsize=10); ax.set_ylabel("Hz"); ax.set_ylim(0, 8000)


def main():
    os.makedirs(DOC, exist_ok=True)
    # 1. noise suppression + VAD
    mic = rd(os.path.join(SIG, "noise_mic.wav")); out = rd(os.path.join(RES, "noise_out_ns.wav"))[FRAME:]
    rows = list(csv.DictReader(open(os.path.join(RES, "noise.csv"))))
    vad = np.array([int(r["vad"]) for r in rows]); truth = np.load(os.path.join(SIG, "noise_truth.npy"))
    fig, ax = plt.subplots(3, 1, figsize=(10, 7), sharex=True)
    spec(ax[0], mic, "Mic input: speech + fan noise + 50 Hz hum + DC (SNR ~4 dB)")
    spec(ax[1], out, "After HPF + noise suppression (SNR ~15 dB)")
    t = np.arange(len(vad)) * FRAME / FS
    ax[2].fill_between(np.arange(len(truth)) * FRAME / FS, 0, truth * 1.0, step="post", alpha=.3, label="true speech")
    ax[2].step(t, vad * 0.8, where="post", color="C3", label="VAD decision")
    ax[2].set_ylim(-0.1, 1.1); ax[2].set_xlabel("time (s)"); ax[2].legend(loc="upper right", fontsize=8)
    ax[2].set_title("VAD vs ground truth", fontsize=10)
    fig.tight_layout(); fig.savefig(os.path.join(DOC, "ns_vad.png"), dpi=90); plt.close(fig)

    # 2. AEC
    em = rd(os.path.join(SIG, "echo_mic.wav")); eo = rd(os.path.join(RES, "echo_out_aec.wav"))[FRAME:]
    near = rd(os.path.join(SIG, "echo_near.wav"))
    rows = list(csv.DictReader(open(os.path.join(RES, "echo.csv"))))
    erle = np.array([float(r["erle_db"]) for r in rows]); t = np.arange(len(erle)) * FRAME / FS
    fig, ax = plt.subplots(3, 1, figsize=(10, 7), sharex=True)
    tt = np.arange(len(em)) / FS
    ax[0].plot(tt, em, lw=.4, label="mic (echo + near)"); ax[0].plot(tt[:len(near)], near, lw=.4, alpha=.7, label="near-end only")
    ax[0].set_title("Mic: far-end echo only (0-6 s), double talk (6-9 s), near only (9-12 s)", fontsize=10)
    ax[0].legend(loc="upper left", fontsize=8)
    ax[1].plot(tt[:len(eo)], eo, lw=.4, color="C2"); ax[1].set_ylim(ax[0].get_ylim())
    ax[1].set_title("After AEC (echo removed, near-end kept)", fontsize=10)
    ax[2].plot(t, erle, color="C3"); ax[2].set_ylabel("dB"); ax[2].set_xlabel("time (s)")
    ax[2].set_title("AEC internal ERLE estimate (how much echo is removed)", fontsize=10); ax[2].grid(alpha=.3)
    fig.tight_layout(); fig.savefig(os.path.join(DOC, "aec.png"), dpi=90); plt.close(fig)

    # 3. AGC
    li = rd(os.path.join(SIG, "level_mic.wav")); lo = rd(os.path.join(RES, "level_out.wav"))[FRAME:]
    rows = list(csv.DictReader(open(os.path.join(RES, "level.csv"))))
    g = np.array([float(r["agc_db"]) for r in rows])
    fig, ax = plt.subplots(3, 1, figsize=(10, 6), sharex=True)
    tt = np.arange(len(li)) / FS
    ax[0].plot(tt, li, lw=.4); ax[0].set_ylim(-1, 1); ax[0].set_title("Input: very quiet talker, then loud talker", fontsize=10)
    ax[1].plot(tt[:len(lo)], lo, lw=.4, color="C2"); ax[1].set_ylim(-1, 1); ax[1].set_title("After AGC: similar level", fontsize=10)
    ax[2].plot(np.arange(len(g)) * FRAME / FS, g, color="C3"); ax[2].set_title("AGC gain (dB)", fontsize=10)
    ax[2].set_xlabel("time (s)"); ax[2].grid(alpha=.3)
    fig.tight_layout(); fig.savefig(os.path.join(DOC, "agc.png"), dpi=90); plt.close(fig)
    print("plots in", os.path.abspath(DOC))


if __name__ == "__main__":
    main()
