#!/usr/bin/env python3
"""Make a TEST wake-word dataset with espeak-ng (robot voices), so the whole
pipeline can be checked without recording anyone. For the real speaker,
record real people with `collect` (see README) - espeak is NOT a substitute.

Writes data/train/{pos,neg} and data/test/{pos,neg}; test uses voices the
model never heard in training.
"""
import json, os, subprocess, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from engines.audio_utils import read_wav, resample, write_wav, FS   # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PHRASE = "hey speaker"
LANGS = ["en-us", "en-gb", "en-gb-scotland", "en-gb-x-rp", "en-us-nyc", "en-029", "en-gb-x-gbclan", "hi"]
VARIANTS = sorted(os.listdir("/usr/lib/x86_64-linux-gnu/espeak-ng-data/voices/!v")) \
    if os.path.isdir("/usr/lib/x86_64-linux-gnu/espeak-ng-data/voices/!v") else ["m1", "m2", "f1", "f2"]
_r = np.random.default_rng(11)
_v = list(_r.permutation(VARIANTS))
TEST_VARIANTS, TRAIN_VARIANTS = _v[:12], _v[12:]          # test voices are never seen in training
TRAIN_VOICES = [f"{_r.choice(LANGS)}+{v}" for v in TRAIN_VARIANTS]
TEST_VOICES = [f"{_r.choice(LANGS)}+{v}" for v in TEST_VARIANTS]
# words that SOUND like the wake phrase: the hardest negatives (reported separately)
CONFUSABLE = {"hey speak up", "the speaker is loud", "say speaker", "speaker", "hey spike", "hey sneaker",
              "a speaker", "hey seeker", "please speak slowly", "hey peter", "he speaks", "hey baker", "hey"}
NEG_TEXT = [
    "hey speak up", "the speaker is loud", "hey peter", "he speaks", "say speaker", "hey", "speaker",
    "hello friend", "what time is it", "turn on the light", "play some music", "how is the weather",
    "batti jala do", "pankha band karo", "aaj mausam kaisa hai", "mera naam araham hai", "chai bana do",
    "good morning everyone", "keep it down", "pass me the sugar", "hey spike", "hey sneaker", "a speaker",
    "please speak slowly", "they say kar", "hey baker", "hey seeker", "the weekend is here", "call my sister",
    "kal subah uthana", "khana tayyar hai", "darwaza band karo", "gaana bajao", "kya haal hai", "theek hai",
    "set an alarm for seven", "volume kam karo", "where are my keys", "this is a long sentence about nothing",
]


def tts(text, voice, speed, pitch):
    wav = subprocess.run(["espeak-ng", "-v", voice, "-s", str(speed), "-p", str(pitch), "--stdout", text],
                         capture_output=True, check=True).stdout
    x, r = read_wav(wav)
    return resample(x, r, FS)


def pink(n, rng):
    from scipy.signal import lfilter
    w = rng.standard_normal(n)
    p = lfilter([0.049922035, -0.095993537, 0.050612699, -0.004408786], [1, -2.494956002, 2.017265875, -0.522189400], w)
    return (p / np.std(p)).astype(np.float32)


def main():
    rng = np.random.default_rng(7)
    for split, voices, reps in (("train", TRAIN_VOICES, 2), ("test", TEST_VOICES, 2)):
        for kind in ("pos", "neg"):
            os.makedirs(os.path.join(HERE, "data", split, kind), exist_ok=True)
        k = 0
        for v in voices:
            for _ in range(reps):
                x = tts(PHRASE, v, int(rng.integers(125, 200)), int(rng.integers(25, 80)))
                x = np.pad(x, (int(0.2 * FS), int(0.2 * FS)))
                write_wav(os.path.join(HERE, "data", split, "pos", f"p{k:03d}.wav"), x * 0.7); k += 1
        k = 0; texts = {}
        for v in voices:
            for t in rng.choice(NEG_TEXT, size=6, replace=False):
                x = tts(str(t), v, int(rng.integers(125, 200)), int(rng.integers(25, 80)))
                write_wav(os.path.join(HERE, "data", split, "neg", f"n{k:03d}.wav"), x * 0.7)
                texts[f"n{k:03d}.wav"] = str(t); k += 1
        json.dump(texts, open(os.path.join(HERE, "data", split, "neg_texts.json"), "w"), indent=0)
        for j in range(6):                                         # room noise
            write_wav(os.path.join(HERE, "data", split, "neg", f"noise{j}.wav"), pink(5 * FS, rng) * 0.02 * (j + 1))
    print("dataset in", os.path.join(HERE, "data"))


if __name__ == "__main__":
    main()
