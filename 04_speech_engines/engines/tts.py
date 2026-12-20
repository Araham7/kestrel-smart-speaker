"""TTS = text -> speech, always returned as float32 @ 16 kHz (the speaker rate the AEC needs).

Backends
  PiperTTS  : neural, natural voice, offline. Voices (rhasspy/piper-voices):
              hi_IN-pratham-medium, hi_IN-priyamvada-medium, hi_IN-rohan-medium,
              en_US-lessac-medium, ...  (pip install piper-tts; download the .onnx + .onnx.json)
  EspeakTTS : robotic but tiny and everywhere (apt install espeak-ng), Hindi + English
"""
import json
import os
import subprocess
import numpy as np
from .audio_utils import read_wav, resample, FS


def _is_devanagari(text):
    return any("\u0900" <= ch <= "\u097f" for ch in text)


class PiperTTS:
    """model_hi / model_en: paths to .onnx voices. Devanagari text -> Hindi voice, else English."""
    def __init__(self, model_hi=None, model_en=None, piper_bin="piper", length_scale=1.0):
        self.voices = {k: v for k, v in (("hi", model_hi), ("en", model_en)) if v}
        if not self.voices:
            raise ValueError("give at least one Piper voice (.onnx)")
        self.bin, self.length_scale = piper_bin, length_scale
        self.rates = {}
        for k, path in self.voices.items():
            cfg = json.load(open(path + ".json")) if os.path.exists(path + ".json") else {}
            self.rates[k] = int(cfg.get("audio", {}).get("sample_rate", 22050))

    def synth(self, text, lang=None):
        lang = lang or ("hi" if _is_devanagari(text) else "en")
        if lang not in self.voices:
            lang = next(iter(self.voices))
        raw = subprocess.run([self.bin, "--model", self.voices[lang], "--output_raw",
                              "--length_scale", str(self.length_scale)],
                             input=text.encode(), capture_output=True, check=True).stdout
        x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
        return resample(x, self.rates[lang], FS)


class EspeakTTS:
    def __init__(self, voice_hi="hi", voice_en="en-us", speed=150):
        self.v = {"hi": voice_hi, "en": voice_en}; self.speed = speed

    def synth(self, text, lang=None):
        lang = lang or ("hi" if _is_devanagari(text) else "en")
        wav = subprocess.run(["espeak-ng", "-v", self.v.get(lang, "en-us"), "-s", str(self.speed),
                              "--stdout", text], capture_output=True, check=True).stdout
        x, r = read_wav(wav)
        return resample(x, r, FS)


def make_tts(spec: str):
    """'espeak', 'piper:HI_MODEL.onnx[,EN_MODEL.onnx]'"""
    kind, _, rest = spec.partition(":")
    if kind == "espeak":
        return EspeakTTS()
    if kind == "piper":
        parts = [p for p in rest.split(",") if p]
        hi = next((p for p in parts if os.path.basename(p).startswith("hi_")), None)
        en = next((p for p in parts if not os.path.basename(p).startswith("hi_")), None)
        return PiperTTS(model_hi=hi, model_en=en)
    raise ValueError(f"unknown TTS {spec}")
