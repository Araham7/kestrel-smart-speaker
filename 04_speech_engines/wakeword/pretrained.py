"""Ready-made wake words (openWakeWord pre-trained models, bundled with the pip package):
"hey_jarvis", "alexa", "hey_mycroft", "hey_marvin". Work out of the box, no training.
Same interface as WakeWordDetector: process(chunk) -> True on detection."""
import glob
import os
import numpy as np


def available():
    import openwakeword
    d = os.path.join(os.path.dirname(openwakeword.__file__), "resources", "models")
    names = {}
    for p in glob.glob(os.path.join(d, "*_v*.onnx")) + glob.glob(os.path.join(d, "*_v*.tflite")):
        n = os.path.basename(p).split("_v")[0]
        if n not in ("timer", "weather", "silero"):
            names.setdefault(n, p)
    return names


class PretrainedWakeWord:
    def __init__(self, name="hey_jarvis", threshold=0.5, refractory_s=1.5):
        from openwakeword.model import Model
        paths = available()
        if name not in paths:
            raise ValueError(f"unknown wake word {name}, have: {sorted(paths)}")
        self.model = Model(wakeword_model_paths=[paths[name]])
        self.key = list(self.model.models.keys())[0]
        self.phrase = name.replace("_", " ")
        self.threshold = threshold
        self.refractory = int(refractory_s * 16000)
        pp = self.model.preprocessor                       # remember the "blank" feature state
        self._blank = (pp.melspectrogram_buffer.copy(), pp.feature_buffer.copy())
        self.reset()

    def reset(self):
        """forget everything heard so far. openWakeWord's Model.reset() only clears the score
        history; its feature buffers would still hold the last "hey jarvis" and fire again
        (seen as a false barge-in at score 0.99), so they are reset here too."""
        self.pending = np.zeros(0, np.int16); self.quiet = 0; self.last_score = 0.0
        self.model.reset()
        pp = self.model.preprocessor
        pp.raw_data_buffer.clear()
        pp.melspectrogram_buffer = self._blank[0].copy()
        pp.feature_buffer = self._blank[1].copy()
        pp.accumulated_samples = 0
        if hasattr(pp, "raw_data_remainder"): pp.raw_data_remainder = np.empty(0)

    def process(self, x: np.ndarray) -> bool:
        self.pending = np.concatenate([self.pending, np.clip(x * 32767, -32768, 32767).astype(np.int16)])
        fired = False
        while len(self.pending) >= 1280:
            s = float(self.model.predict(self.pending[:1280])[self.key])
            self.pending = self.pending[1280:]
            self.last_score = s
            if self.quiet > 0: self.quiet -= 1280
            elif s >= self.threshold:
                fired = True; self.quiet = self.refractory
        return fired
