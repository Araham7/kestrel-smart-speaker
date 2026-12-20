"""Timers, alarms and reminders that survive a restart (saved to JSON).

One asyncio loop checks every 0.25 s what is due and calls `on_fire(item)`.
item = {"id", "kind": timer|alarm|reminder, "due": epoch s, "device", "label"/"text", "daily"}
After a restart: anything that became due while the server was off is fired if it is at
most `grace_s` late (default 10 min), otherwise dropped (and daily alarms move to the
next day).
"""
import asyncio
import itertools
import json
import os
import time


class Scheduler:
    def __init__(self, path, on_fire, grace_s=600, clock=time.time):
        self.path, self.on_fire, self.grace, self.clock = path, on_fire, grace_s, clock
        self.items = []
        self._ids = itertools.count(1)
        self._task = None
        self._load()

    # ---------- persistence ----------
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                self.items = json.load(f)
        except (OSError, ValueError):
            self.items = []
        self._ids = itertools.count(max([i["id"] for i in self.items] + [0]) + 1)
        now = self.clock()
        for it in list(self.items):
            if it["due"] < now - self.grace:
                if it.get("daily"):
                    while it["due"] < now: it["due"] += 86400
                else:
                    self.items.remove(it)
        self._save()

    def _save(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.items, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)                    # atomic: never a half-written file

    # ---------- API ----------
    def add(self, kind, due, device=None, **kw):
        it = {"id": next(self._ids), "kind": kind, "due": float(due), "device": device,
              "created": self.clock(), **kw}
        self.items.append(it)
        self._save()
        return it

    def list(self, kind=None):
        return sorted((i for i in self.items if kind is None or i["kind"] == kind), key=lambda i: i["due"])

    def cancel(self, kind=None, ident=None):
        keep = [i for i in self.items if not ((kind is None or i["kind"] == kind) and (ident is None or i["id"] == ident))]
        n = len(self.items) - len(keep)
        self.items = keep
        self._save()
        return n

    def start(self):
        if not self._task:
            self._task = asyncio.ensure_future(self._run())

    def stop(self):
        if self._task: self._task.cancel(); self._task = None

    async def _run(self):
        while True:
            now = self.clock()
            due = [i for i in self.items if i["due"] <= now]
            for it in due:
                if it.get("daily"):
                    it["due"] += 86400 * max(1, int((now - it["due"]) // 86400) + 1)
                else:
                    self.items.remove(it)
            if due:
                self._save()
                for it in due:
                    try:
                        await self.on_fire(it)
                    except Exception as e:                  # one bad callback must not stop the loop
                        print("[scheduler] on_fire error:", repr(e))
            await asyncio.sleep(0.25)
