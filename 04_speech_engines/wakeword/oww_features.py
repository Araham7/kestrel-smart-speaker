"""Pre-trained speech embeddings (openWakeWord's melspectrogram.onnx + embedding_model.onnx).

Why: a tiny model trained from scratch on 100 clips learns the *voices* in the
data, not the *phrase* (we measured it: Section 3 of the README). Google's speech
embedding model was trained on huge amounts of speech, so it already turns any
80 ms of audio into 96 numbers that describe "what sound is this". Our own small
MLP on top only has to learn "is this sequence my phrase?".

Each embedding frame = 80 ms hop. The detector looks at the last 16 frames
(~1.3 s of context + ~0.7 s receptive field) -> window of 2 s audio.
"""
import numpy as np

N_FRAMES, EMB = 16, 96
WINDOW_S = 2.0
CHUNK = 1280                       # 80 ms @ 16 kHz

_feat = None


def _af():
    global _feat
    if _feat is None:
        from openwakeword.utils import AudioFeatures
        _feat = AudioFeatures()
    return _feat


def clips_to_features(windows: np.ndarray, batch=64) -> np.ndarray:
    """windows: (N, 32000) float32 -> (N, 16*96)"""
    x = np.clip(windows * 32767, -32768, 32767).astype(np.int16)
    e = _af().embed_clips(x, batch_size=batch)          # (N, frames, 96)
    return e[:, -N_FRAMES:, :].reshape(len(x), -1).astype(np.float32)


class StreamingEmbedder:
    """Feed audio in any chunk size; every 80 ms a new embedding frame appears."""
    def __init__(self):
        from openwakeword.utils import AudioFeatures
        self.af = AudioFeatures()
        self.pending = np.zeros(0, np.int16)

    def reset(self):
        self.__init__()

    def push(self, x: np.ndarray):
        """returns list of feature vectors (one per completed 80 ms step)"""
        self.pending = np.concatenate([self.pending, np.clip(x * 32767, -32768, 32767).astype(np.int16)])
        out = []
        while len(self.pending) >= CHUNK:
            self.af(self.pending[:CHUNK]); self.pending = self.pending[CHUNK:]
            f = self.af.get_features(N_FRAMES)                # (1, 16, 96)
            if f.shape[1] == N_FRAMES:
                out.append(f.reshape(-1))
        return out
