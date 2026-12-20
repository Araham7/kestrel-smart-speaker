"""Tiny neural network for wake-word detection, written in numpy (no PyTorch/TensorFlow).

  input 312 (MFCC window) -> Dense 32 + ReLU -> Dense 16 + ReLU -> Dense 1 -> sigmoid
  ~10.5k parameters, ~10.5k multiply-adds per decision (tiny: could even run on the ESP32 later).

Training: binary cross-entropy, Adam optimiser, L2 weight decay, mini-batches.
"""
import json
import numpy as np


class MLP:
    def __init__(self, n_in, hidden=(32, 16), seed=0):
        rng = np.random.default_rng(seed)
        sizes = [n_in, *hidden, 1]
        self.W = [rng.standard_normal((a, b)).astype(np.float32) * np.sqrt(2.0 / a) for a, b in zip(sizes[:-1], sizes[1:])]
        self.b = [np.zeros(b, np.float32) for b in sizes[1:]]
        self.mu = np.zeros(n_in, np.float32); self.sd = np.ones(n_in, np.float32)

    # ---------- inference ----------
    def forward(self, X, keep=False):
        X = (X - self.mu) / self.sd
        acts = [X]
        h = X
        for i, (W, b) in enumerate(zip(self.W, self.b)):
            z = h @ W + b
            h = np.maximum(z, 0) if i < len(self.W) - 1 else z      # ReLU, last layer linear
            acts.append(h)
        logit = h[:, 0]
        return (logit, acts) if keep else logit

    def predict(self, X):
        return 1.0 / (1.0 + np.exp(-np.clip(self.forward(np.atleast_2d(X)), -30, 30)))

    # ---------- training ----------
    def fit(self, X, y, Xv=None, yv=None, epochs=40, batch=64, lr=1e-3, l2=1e-4, pos_weight=1.0, seed=0, log=print):
        rng = np.random.default_rng(seed)
        self.mu = X.mean(0); self.sd = X.std(0) + 1e-6
        params = self.W + self.b
        m = [np.zeros_like(p) for p in params]; v = [np.zeros_like(p) for p in params]
        b1, b2, step = 0.9, 0.999, 0
        for ep in range(epochs):
            order = rng.permutation(len(X)); tot = 0.0
            for s in range(0, len(X), batch):
                idx = order[s:s + batch]; xb, yb = X[idx], y[idx]
                logit, acts = self.forward(xb, keep=True)
                p = 1 / (1 + np.exp(-np.clip(logit, -30, 30)))
                w = np.where(yb > 0.5, pos_weight, 1.0)
                tot += float(np.sum(w * -(yb * np.log(p + 1e-7) + (1 - yb) * np.log(1 - p + 1e-7))))
                # backprop: dL/dlogit = w * (p - y) / n
                g = (w * (p - yb) / len(idx))[:, None].astype(np.float32)
                gW, gb = [None] * len(self.W), [None] * len(self.b)
                for i in reversed(range(len(self.W))):
                    gW[i] = acts[i].T @ g + l2 * self.W[i]
                    gb[i] = g.sum(0)
                    if i > 0:
                        g = (g @ self.W[i].T) * (acts[i] > 0)
                step += 1
                for j, (p_, g_) in enumerate(zip(params, gW + gb)):   # Adam
                    m[j] = b1 * m[j] + (1 - b1) * g_
                    v[j] = b2 * v[j] + (1 - b2) * g_ * g_
                    mh = m[j] / (1 - b1 ** step); vh = v[j] / (1 - b2 ** step)
                    p_ -= lr * mh / (np.sqrt(vh) + 1e-8)
            if log and (ep % 5 == 4 or ep == epochs - 1):
                msg = f"epoch {ep + 1:3d}  loss {tot / len(X):.4f}"
                if Xv is not None:
                    pv = self.predict(Xv)
                    msg += f"  val acc {np.mean((pv > 0.5) == (yv > 0.5)) * 100:.1f}%"
                log(msg)
        return self

    def save(self, path, meta):
        arrs = {f"W{i}": W for i, W in enumerate(self.W)}
        arrs.update({f"b{i}": b for i, b in enumerate(self.b)})
        np.savez(path, mu=self.mu, sd=self.sd, n_layers=len(self.W), meta=np.array(json.dumps(meta)), **arrs)

    @classmethod
    def load(cls, path):
        d = np.load(path, allow_pickle=False)
        n = int(d["n_layers"])
        obj = cls.__new__(cls)
        obj.W = [d[f"W{i}"] for i in range(n)]; obj.b = [d[f"b{i}"] for i in range(n)]
        obj.mu, obj.sd = d["mu"], d["sd"]
        obj.meta = json.loads(str(d["meta"]))
        return obj
