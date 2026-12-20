"""Streaming wake-word detector.

Feed it audio chunks of any size (e.g. 20 ms packets from the ESP32).
Every `hop` (80 ms) it scores the last 1 s of audio. A detection fires when the
average of the last `smooth` scores passes `threshold`; then it stays quiet for
`refractory` seconds (one "hey speaker" = one detection).
"""
import numpy as np
from .features import window_features, FS
from .model import MLP


class WakeWordDetector:
    def __init__(self, model_path, threshold=None, hop_s=0.08, smooth=2, refractory_s=1.5):
        self.model = MLP.load(model_path)
        meta = getattr(self.model, "meta", {})
        self.phrase = meta.get("phrase", "?")
        self.features = meta.get("features", "mfcc")
        self.win = int(meta.get("window_s", 1.0) * FS)
        self.threshold = threshold if threshold is not None else float(meta.get("threshold", 0.8))
        self.hop = int(hop_s * FS)
        self.smooth = smooth
        self.refractory = int(refractory_s * FS)
        self.reset()

    def reset(self):
        if self.features == "embed":
            from .oww_features import StreamingEmbedder
            self.emb = StreamingEmbedder()
        self.buf = np.zeros(self.win, np.float32)
        self.pending = 0
        self.scores = []
        self.quiet = 0
        self.last_score = 0.0

    def _decide(self, s):
        self.last_score = s
        self.scores = (self.scores + [s])[-self.smooth:]
        if self.quiet <= 0 and len(self.scores) == self.smooth and np.mean(self.scores) >= self.threshold:
            self.quiet = self.refractory
            self.scores = []
            return True
        return False

    def process(self, x: np.ndarray) -> bool:
        """x: float32 chunk. Returns True once when the wake word is detected."""
        fired = False
        if self.features == "embed":                       # 80 ms embedding frames
            if self.quiet > 0: self.quiet -= len(x)
            for f in self.emb.push(x):
                fired |= self._decide(float(self.model.predict(f)[0]))
            return fired
        while len(x):
            take = min(len(x), self.hop - self.pending)
            self.buf = np.roll(self.buf, -take); self.buf[-take:] = x[:take]
            x = x[take:]; self.pending += take
            if self.quiet > 0: self.quiet -= take
            if self.pending >= self.hop:
                self.pending = 0
                s = float(self.model.predict(window_features(self.buf, self.win / FS))[0])
                fired |= self._decide(s)
        return fired
