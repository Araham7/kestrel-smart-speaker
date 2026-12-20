#!/usr/bin/env python3
"""Train your own wake word.

  dataset/
    pos/*.wav   recordings of the wake phrase (16 kHz mono; 50-200 clips, many voices)
    neg/*.wav   anything else: other talk, TV, music, silence, room noise (any length)

  python3 -m wakeword.train dataset/ --phrase "hey speaker" -o wakeword.npz

Every positive clip is cut to the 1 s window around its loudest part, then
"augmented" (shifted, louder/softer, faster/slower, mixed with noise) so the
model sees many variations. Negatives are cut into overlapping 1 s windows.
Hard negatives: only the first/second half of a positive ("hey" alone) = NOT the wake word.
"""
import argparse, glob, os, sys
import numpy as np
from .features import window_features as mfcc_features, FS
from .model import MLP

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from engines.audio_utils import read_wav, resample   # noqa: E402

WIN = FS          # 1 s (mfcc); set to 2 s for embedding features in main()
FEAT = None       # function: list of windows -> feature matrix


def load(path):
    x, r = read_wav(path)
    return resample(x, r, FS) if r != FS else x


def centre_window(x, n=None):
    """window centred on the energy centre of the clip (mfcc) or ending just after
    the phrase (embeddings: the detector always looks at the LATEST frames)."""
    n = n or WIN
    if len(x) <= n:
        return np.pad(x, (0, n - len(x)))
    e = np.convolve(x ** 2, np.ones(1600) / 1600, mode="same")
    c = int(np.sum(np.arange(len(e)) * e) / (np.sum(e) + 1e-12))
    s = int(np.clip(c - n // 2, 0, len(x) - n))
    return x[s:s + n]


def end_window(x, rng=None, n=None):
    """phrase placed so that it ends 0.1-0.35 s before the window end"""
    n = n or WIN
    e = np.convolve(x ** 2, np.ones(800) / 800, mode="same")
    idx = np.where(e > 0.05 * e.max())[0] if e.max() > 0 else np.array([len(x) - 1])
    end = idx[-1] if len(idx) else len(x) - 1
    tail = int((rng.uniform(0.1, 0.35) if rng is not None else 0.2) * FS)
    start = end + tail - n
    if start < 0:
        x = np.pad(x, (-start, 0)); start = 0
    seg = x[start:start + n]
    return np.pad(seg, (0, n - len(seg)))


def place(x, rng):
    return end_window(x, rng) if WIN > FS else centre_window(x)


def augment(x, rng, noises):
    y = x.copy()
    if rng.random() < 0.7:                                        # speed +-10 %
        f = rng.uniform(0.9, 1.1)
        y = resample(y, int(FS * f), FS)
    y = place(y, rng)
    sh = int(rng.uniform(-0.08, 0.08) * FS)                       # time shift
    y = np.roll(y, sh)
    if sh > 0: y[:sh] = 0
    elif sh < 0: y[sh:] = 0
    y *= 10 ** (rng.uniform(-12, 6) / 20)                         # level
    if noises and rng.random() < 0.8:                             # background noise
        nz = noises[rng.integers(len(noises))]
        if len(nz) > WIN:
            s = rng.integers(len(nz) - WIN); nz = nz[s:s + WIN]
        else:
            nz = np.resize(nz, WIN)
        snr = rng.uniform(3, 30)
        ps, pn = np.mean(y ** 2) + 1e-12, np.mean(nz ** 2) + 1e-12
        y = y + nz * np.sqrt(ps / pn / 10 ** (snr / 10))
    return np.clip(y, -1, 1)


def trim(x, rel=0.05):
    """cut leading/trailing silence of a clip"""
    e = np.convolve(x ** 2, np.ones(400) / 400, mode="same")
    idx = np.where(e > rel * (e.max() + 1e-12))[0]
    return x[idx[0]:idx[-1] + 1] if len(idx) else x


def build(pos, neg, rng, n_aug=8, n_stream=40):
    """returns (features, labels). All windows are WIN samples long."""
    W, Y = [], []
    noises = [n for n in neg if len(n) >= WIN // 2]
    for x in pos:
        W.append(place(x, rng)); Y.append(1)
        for _ in range(n_aug):
            W.append(augment(x, rng, noises)); Y.append(1)
        ph = trim(x)                                              # hard negatives: half phrases
        for half in (ph[:len(ph) // 2], ph[len(ph) // 2:]):        # ("hey" alone, "speaker" alone)
            W.append(place(np.pad(half, (FS // 10, FS // 10)), rng)); Y.append(0)
    for x in neg:
        # IMPORTANT: negatives must also appear in the same position as the positives.
        # Otherwise the model learns "a short sound at that spot = wake word", and ANY
        # short phrase triggers it once the sliding window lines up with it.
        W.append(place(x, rng)); Y.append(0)
        for _ in range(max(1, n_aug // 2)):
            W.append(augment(x, rng, noises)); Y.append(0)
        if len(x) < WIN: x = np.pad(x, (0, WIN - len(x)))
        for s in range(0, len(x) - WIN + 1, WIN // 4):            # 75 % overlap
            seg = x[s:s + WIN] * 10 ** (rng.uniform(-10, 6) / 20)
            if noises and rng.random() < 0.5:
                seg = seg + np.resize(noises[rng.integers(len(noises))], WIN) * rng.uniform(0.0, 0.5)
            W.append(seg); Y.append(0)
    # "stream" negatives: negatives glued together with random gaps and cut every 125 ms,
    # exactly how the detector sees audio live (phrase ends + next phrase starts in one window)
    clips = [n for n in neg if len(n) < 4 * FS] or neg
    for _ in range(n_stream):
        parts = []
        for _ in range(6):
            c = clips[rng.integers(len(clips))] * 10 ** (rng.uniform(-8, 4) / 20)
            parts += [c, np.zeros(int(rng.uniform(0.0, 0.8) * FS), np.float32)]
        st = np.concatenate(parts)
        st = st + rng.uniform(0, 0.004) * rng.standard_normal(len(st)).astype(np.float32)
        for s in range(0, len(st) - WIN, FS // 8):
            W.append(st[s:s + WIN]); Y.append(0)
    W.append(np.zeros(WIN, np.float32)); Y.append(0)              # silence
    return FEAT(W), np.array(Y, np.float32)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dataset"); ap.add_argument("--phrase", default="hey speaker")
    ap.add_argument("-o", "--out", default="wakeword.npz")
    ap.add_argument("--epochs", type=int, default=25); ap.add_argument("--aug", type=int, default=8)
    ap.add_argument("--features", choices=["embed", "mfcc"], default="embed",
                    help="embed = pre-trained speech embeddings (recommended), mfcc = own MFCC only")
    ap.add_argument("--target-far", type=float, default=0.002,
                    help="fraction of negative windows allowed above threshold on validation")
    a = ap.parse_args()
    global WIN, FEAT
    if a.features == "embed":
        from .oww_features import clips_to_features, WINDOW_S
        WIN = int(WINDOW_S * FS)
        FEAT = lambda ws: clips_to_features(np.stack(ws).astype(np.float32))
    else:
        WIN = FS
        FEAT = lambda ws: np.array([mfcc_features(w) for w in ws], np.float32)
    rng = np.random.default_rng(0)
    pf = sorted(glob.glob(os.path.join(a.dataset, "pos", "*.wav")))
    nf = sorted(glob.glob(os.path.join(a.dataset, "neg", "*.wav")))
    if len(pf) < 10 or not nf:
        sys.exit("need at least 10 pos/*.wav and some neg/*.wav")
    pos, neg = [load(p) for p in pf], [load(p) for p in nf]
    ip, ineg = rng.permutation(len(pos)), rng.permutation(len(neg))   # split by FILE (no leakage)
    vp, vn = max(2, len(pos) // 5), max(1, len(neg) // 5)
    Xt, Yt = build([pos[i] for i in ip[vp:]], [neg[i] for i in ineg[vn:]], rng, a.aug)
    Xv, Yv = build([pos[i] for i in ip[:vp]], [neg[i] for i in ineg[:vn]], rng, 2, 10)
    print(f"train {len(Xt)} windows ({int(Yt.sum())} pos), val {len(Xv)} ({int(Yv.sum())} pos)")
    pw = (len(Yt) - Yt.sum()) / max(Yt.sum(), 1)                    # balance classes
    m = MLP(Xt.shape[1]).fit(Xt, Yt, Xv, Yv, epochs=a.epochs, pos_weight=float(pw), l2=1e-3)
    pv = m.predict(Xv)
    negs = np.sort(pv[Yv < 0.5])
    thr = float(max(0.5, negs[int((1 - a.target_far) * (len(negs) - 1))])) if len(negs) else 0.8
    thr = min(thr, 0.97)
    det = float(np.mean(pv[Yv > 0.5] >= thr) * 100)
    far = float(np.mean(pv[Yv < 0.5] >= thr) * 100)
    print(f"threshold {thr:.3f}: val detection {det:.1f}%  val false-accept {far:.2f}% of windows")
    m.save(a.out, {"phrase": a.phrase, "features": a.features, "window_s": WIN / FS, "threshold": thr,
                   "val_detection_pct": det, "val_false_accept_pct": far,
                   "n_pos_files": len(pf), "n_neg_files": len(nf)})
    print("saved", a.out)


if __name__ == "__main__":
    main()
