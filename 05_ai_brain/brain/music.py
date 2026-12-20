"""Local music player: your own files (mp3/wav/flac/ogg/m4a/opus) from a folder.

ffmpeg decodes any format to s16le mono at the speaker's rate and the PCM is streamed in
100 ms chunks through `io.send_pcm` (TCP backpressure = real-time pacing). The player
remembers how far it got, so the assistant can pause it while it listens / talks and
resume it afterwards (ffmpeg -ss).
"""
import asyncio
import os
import random
import shutil
from .text import tokens

EXT = (".mp3", ".wav", ".flac", ".ogg", ".m4a", ".opus", ".aac")


class Library:
    def __init__(self, folder):
        self.folder = os.path.expanduser(folder or "~/Music")
        self.files = []
        self.rescan()

    def rescan(self):
        self.files = []
        if os.path.isdir(self.folder):
            for root, _, names in os.walk(self.folder):
                self.files += [os.path.join(root, n) for n in sorted(names) if n.lower().endswith(EXT)]

    @staticmethod
    def title(path):
        return os.path.splitext(os.path.basename(path))[0].replace("_", " ")

    def search(self, query):
        """-> (list of files, best first; exact) - shuffled library if nothing matches"""
        q = set(tokens(query or ""))
        if q:
            scored = []
            for f in self.files:
                words = set(tokens(os.path.relpath(f, self.folder).replace("/", " ").replace("_", " ").replace("-", " ")))
                s = len(q & words)
                if s: scored.append((s, f))
            if scored:
                scored.sort(key=lambda x: -x[0])
                first = [f for _, f in scored]
                rest = [f for f in self.files if f not in first]; random.shuffle(rest)
                return first + rest, True
        files = self.files[:]; random.shuffle(files)
        return files, False


class Player:
    """one player per speaker"""
    def __init__(self, io, device, rate_fn):
        self.io, self.device, self.rate_fn = io, device, rate_fn
        self.queue, self.current, self.pos_s = [], None, 0.0
        self.task, self.paused = None, False

    @property
    def playing(self):
        return self.task is not None and not self.task.done()

    def play(self, files):
        self.stop_now()
        self.queue = list(files)
        self._next()

    def _next(self, offset=0.0):
        if not self.queue: self.current = None; return
        self.current = self.queue[0]
        self.pos_s = offset
        self.task = asyncio.ensure_future(self._stream(self.current, offset))

    async def _stream(self, path, offset):
        rate = self.rate_fn()
        ff = shutil.which("ffmpeg")
        if not ff:
            print("[music] ffmpeg not found (sudo apt install ffmpeg)"); return
        p = await asyncio.create_subprocess_exec(
            ff, "-nostdin", "-loglevel", "error", "-ss", f"{offset:.2f}", "-i", path,
            "-f", "s16le", "-ac", "1", "-ar", str(rate), "-", stdout=asyncio.subprocess.PIPE)
        chunk = rate // 10 * 2                                    # 100 ms
        finished = False
        try:
            while True:
                data = await p.stdout.read(chunk)
                if not data: finished = True; break
                await self.io.send_pcm(self.device, data)
                self.pos_s += len(data) / 2 / rate
        finally:
            if p.returncode is None:
                p.kill()
            await p.wait()
        if finished and not self.paused:
            self.queue.pop(0)
            self._next()

    def next(self):
        if self.queue: self.queue.pop(0)
        self.stop_now(keep_queue=True)
        self._next()
        return self.current

    def pause(self):
        """stop sending, remember position (minus what is still in the speaker buffer)"""
        if self.playing:
            self.paused = True
            self.task.cancel()
            self.pos_s = max(0.0, self.pos_s - 0.5)
            return True
        return False

    def resume(self):
        if self.paused and self.current:
            self.paused = False
            self._next(self.pos_s)

    def stop_now(self, keep_queue=False):
        self.paused = False
        if self.task and not self.task.done(): self.task.cancel()
        self.task = None
        if not keep_queue: self.queue, self.current = [], None
