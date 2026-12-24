"""What the speaker remembers.

  short-term: last N turns per device (for the LLM, so "aur kal ka?" makes sense)
  long-term:  facts the user asked to remember + their name, saved in JSON

Recall without an LLM: the question is matched to facts by shared words
("chabi kahan hai?" -> "chabi drawer mein hai").
"""
import collections
import json
import os
import time
from .text import tokens

STOP = set(tokens("kya kahan kaha hai hain tha the ki ka ke ko mein me mera meri mere where is my the a what "
                  "क्या कहाँ कहां है हैं था की का के को में मेरा मेरी मेरे batao bataiye बताओ"))


class Memory:
    def __init__(self, path, history_turns=8):
        self.path = path
        self.history = collections.defaultdict(lambda: collections.deque(maxlen=history_turns * 2))
        self.data = {"name": None, "facts": []}
        try:
            with open(path, encoding="utf-8") as f:
                self.data.update(json.load(f))
        except (OSError, ValueError):
            pass

    def _save(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    # short-term
    def add_turn(self, device, user, assistant):
        h = self.history[device or "-"]
        h.append({"role": "user", "content": user})
        h.append({"role": "assistant", "content": assistant})

    def turns(self, device):
        return list(self.history[device or "-"])

    # long-term
    @property
    def name(self): return self.data.get("name")

    def set_name(self, name):
        self.data["name"] = name; self._save()

    def remember(self, fact):
        fact = fact.strip()
        if fact:
            self.data["facts"].append({"text": fact, "t": int(time.time())})
            self.data["facts"] = self.data["facts"][-200:]
            self._save()

    def forget(self, everything=True):
        if everything:
            self.data = {"name": None, "facts": []}
        elif self.data["facts"]:
            self.data["facts"].pop()
        self._save()

    def delete(self, index):
        """remove one fact (dashboard)"""
        if 0 <= index < len(self.data["facts"]):
            self.data["facts"].pop(index); self._save(); return True
        return False

    def facts(self):
        return [f["text"] for f in self.data["facts"]]

    def recall(self, question):
        q = set(tokens(question)) - STOP
        best, score = None, 0
        for f in reversed(self.data["facts"]):            # newest wins a tie
            s = len(q & (set(tokens(f["text"])) - STOP))
            if s > score: best, score = f["text"], s
        return best
