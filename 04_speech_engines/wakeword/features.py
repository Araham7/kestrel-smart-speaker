"""Own MFCC front-end (numpy only), the same idea every speech system uses.

  audio (16 kHz) -> frames 25 ms / hop 10 ms -> Hamming -> |FFT|^2 (512)
  -> 40 triangular mel filters -> log -> DCT -> 13 MFCCs per frame
  -> per-window mean subtraction (CMN, removes mic/room colouring)

1 second -> 98 frames x 13 = 1274 numbers; we average every 4 frames -> 24 x 13 = 312.
"""
import numpy as np

FS = 16000
WIN, HOP, NFFT = 400, 160, 512
N_MELS, N_MFCC = 40, 13
POOL = 4


def hz_to_mel(f):
    return 2595.0 * np.log10(1.0 + f / 700.0)


def mel_to_hz(m):
    return 700.0 * (10 ** (m / 2595.0) - 1.0)


def mel_filterbank(n_mels=N_MELS, nfft=NFFT, fs=FS, fmin=60.0, fmax=7600.0):
    """Triangles equally spaced on the mel scale (ear-like: fine at low, coarse at high Hz)."""
    mels = np.linspace(hz_to_mel(fmin), hz_to_mel(fmax), n_mels + 2)
    bins = np.floor((nfft + 1) * mel_to_hz(mels) / fs).astype(int)
    fb = np.zeros((n_mels, nfft // 2 + 1), np.float32)
    for m in range(1, n_mels + 1):
        l, c, r = bins[m - 1], bins[m], bins[m + 1]
        for k in range(l, c): fb[m - 1, k] = (k - l) / max(c - l, 1)
        for k in range(c, r): fb[m - 1, k] = (r - k) / max(r - c, 1)
    return fb


def dct_matrix(n_out=N_MFCC, n_in=N_MELS):
    """DCT-II (orthonormal): decorrelates the log-mel bands -> compact 'shape of the spectrum'."""
    k = np.arange(n_out)[:, None]; n = np.arange(n_in)[None, :]
    d = np.cos(np.pi * k * (2 * n + 1) / (2 * n_in)) * np.sqrt(2.0 / n_in)
    d[0] /= np.sqrt(2.0)
    return d.astype(np.float32)


_FB, _DCT, _WIN = mel_filterbank(), dct_matrix(), np.hamming(WIN).astype(np.float32)


def mfcc(x: np.ndarray) -> np.ndarray:
    """x: float32 audio -> (frames, 13)"""
    if len(x) < WIN:
        x = np.pad(x, (0, WIN - len(x)))
    x = np.append(x[0], x[1:] - 0.97 * x[:-1])                   # pre-emphasis (lift highs)
    n = 1 + (len(x) - WIN) // HOP
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx] * _WIN
    p = np.abs(np.fft.rfft(frames, NFFT)) ** 2
    mel = np.log(p @ _FB.T + 1e-8)
    return mel @ _DCT.T


def window_features(x: np.ndarray, seconds=1.0) -> np.ndarray:
    """Fixed-size feature vector for exactly `seconds` of audio (pads / cuts)."""
    n = int(seconds * FS)
    x = x[:n] if len(x) >= n else np.pad(x, (0, n - len(x)))
    m = mfcc(x)
    m = m - m.mean(0, keepdims=True)                             # CMN
    t = (m.shape[0] // POOL) * POOL
    m = m[:t].reshape(-1, POOL, N_MFCC).mean(1)
    return m.reshape(-1).astype(np.float32)
