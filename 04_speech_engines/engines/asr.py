"""ASR = speech -> text.

Backends
  WhisperASR : faster-whisper (OpenAI Whisper re-implemented on CTranslate2, int8 on CPU)
               offline, Hindi + English (+ ~97 more languages). Model downloads once on first use.
  MockASR    : returns fixed text (tests without the model)
"""
import time
import numpy as np


class ASRResult:
    def __init__(self, text, language="", prob=0.0, seconds=0.0):
        self.text, self.language, self.prob, self.seconds = text, language, prob, seconds

    def __repr__(self):
        return f"ASRResult({self.text!r}, lang={self.language}, p={self.prob:.2f}, {self.seconds:.2f}s)"


class WhisperASR:
    """size: tiny | base | small | medium | large-v3  (small = good Hindi/speed balance on a NUC)
    language: None = auto-detect, or "hi" / "en"."""
    def __init__(self, size="small", language=None, compute_type="int8", threads=4, initial_prompt=None):
        from faster_whisper import WhisperModel           # pip install faster-whisper
        t0 = time.time()
        self.model = WhisperModel(size, device="cpu", compute_type=compute_type, cpu_threads=threads)
        self.language = language
        # a prompt in the expected style nudges Whisper towards Hinglish vocabulary
        self.prompt = initial_prompt or "Light on karo. Pankha band karo. Batti jala do. Kitne baje hain?"
        print(f"[asr] whisper-{size} loaded in {time.time() - t0:.1f}s")

    def transcribe(self, audio: np.ndarray) -> ASRResult:
        """audio: float32, 16 kHz, mono"""
        t0 = time.time()
        segs, info = self.model.transcribe(audio, language=self.language, beam_size=1,
                                           vad_filter=False, initial_prompt=self.prompt,
                                           condition_on_previous_text=False)
        # drop segments Whisper itself thinks are not speech (hallucination guard)
        text = " ".join(s.text.strip() for s in segs if s.no_speech_prob < 0.6).strip()
        return ASRResult(text, info.language, info.language_probability, time.time() - t0)


class MockASR:
    """for tests: "mock:a|b|c" returns a, then b, then c, then c again ..."""
    def __init__(self, text="light on karo", language="hi"):
        self.texts, self.language, self.i = text.split("|"), language, 0

    def transcribe(self, audio):
        t = self.texts[min(self.i, len(self.texts) - 1)]
        self.i += 1
        return ASRResult(t, self.language, 1.0, 0.0)


def make_asr(spec: str):
    """'whisper:small', 'whisper:medium:hi', 'mock:some text'"""
    kind, _, rest = spec.partition(":")
    if kind == "whisper":
        size, _, lang = rest.partition(":")
        return WhisperASR(size or "small", lang or None)
    if kind == "mock":
        return MockASR(rest or "light on karo")
    raise ValueError(f"unknown ASR {spec}")
