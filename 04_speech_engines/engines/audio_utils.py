"""Small audio helpers shared by all Layer-4 parts (numpy only, scipy optional)."""
import io
import wave
import numpy as np

FS = 16000


def pcm16_to_float(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, "<i2").astype(np.float32) / 32768.0


def float_to_pcm16(x: np.ndarray) -> bytes:
    return np.clip(np.round(x * 32767.0), -32768, 32767).astype("<i2").tobytes()


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    """Good quality polyphase resampling if scipy is there, else linear."""
    if src == dst or len(x) == 0:
        return x.astype(np.float32)
    try:
        from math import gcd
        from scipy.signal import resample_poly
        g = gcd(src, dst)
        return resample_poly(x, dst // g, src // g).astype(np.float32)
    except ImportError:
        t = np.arange(int(len(x) * dst / src)) * (src / dst)
        return np.interp(t, np.arange(len(x)), x).astype(np.float32)


def read_wav(path_or_bytes):
    """-> (float32 mono, rate). Accepts a path or WAV bytes; 16-bit only."""
    f = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, (bytes, bytearray)) else path_or_bytes
    with wave.open(f, "rb") as w:
        ch, sw, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(w.getnframes())
    if sw != 2:
        raise ValueError("need 16-bit WAV")
    x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(1)
    return x, rate


def write_wav(path, x: np.ndarray, rate: int = FS):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(float_to_pcm16(x))


def chime(rate: int = FS, freqs=(880.0, 1320.0), dur=0.09, level=0.25) -> np.ndarray:
    """Two short tones = "I'm listening" sound."""
    out = []
    for f in freqs:
        n = int(dur * rate); t = np.arange(n) / rate
        out.append(level * np.sin(2 * np.pi * f * t) * np.hanning(n))
    return np.concatenate(out).astype(np.float32)
