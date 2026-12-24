"""Per-speaker output mixer: music + voice on ONE stream, with ducking.

The ESP32 plays exactly one PCM stream. Before this mixer, a reply had to PAUSE the
music. Now the NUC mixes them:

    music (Player, ffmpeg) ──► music queue ──┐
                                            ├──► gain ramp (duck) ──► + voice ──► clip ──► SPK_PCM
    voice (TTS, chime, ring) ─► voice queue ─┘

  * Ducking: while a voice clip plays (or while the assistant is listening) the music gain
    ramps down (default -18 dB, -30 dB while listening) in 60 ms, and back up after.
  * Self-paced: never more than `lookahead` (250 ms) ahead of real time, so a duck or a
    barge-in takes effect within ~0.25 s instead of after the whole device buffer.
  * play_voice() returns a future that resolves True when the clip has been HEARD (sent +
    played out), False if it was cut (clear_voice / barge-in).
"""
import asyncio
import collections
import time
import numpy as np


def db(x):
    return float(10 ** (x / 20.0))


class Mixer:
    def __init__(self, send, rate_fn, lookahead=0.25, chunk_s=0.05, duck_db=-18.0, listen_duck_db=-30.0,
                 ramp_ms=60.0, music_buffer_s=0.5, send_sync=None, sync_lookahead=0.6):
        self.send, self.rate_fn = send, rate_fn        # send(bytes) awaitable; rate_fn() -> device Hz
        self.send_sync = send_sync                     # send_sync(bytes, play_at_s): timestamped (multi-room)
        self.anchored = False                          # True: keep a fixed timeline shared with other rooms
        # anchored chunks must reach the speaker BEFORE their time: Wi-Fi delay + the ESP32's
        # 250 ms DMA ring + margin -> send further ahead than in normal mode
        self.sync_lookahead = sync_lookahead
        self.lookahead, self.chunk_s = lookahead, chunk_s
        self.duck_gain, self.listen_gain = db(duck_db), db(listen_duck_db)
        self.ramp_ms, self.music_buffer_s = ramp_ms, music_buffer_s
        self.music = collections.deque()               # float32 arrays at device rate
        self.music_n = 0
        self.voice = collections.deque()               # [array, pos, future]
        self._pending = set()                          # voice futures not resolved yet
        self.gain = 1.0
        self.listening = False                         # external duck (assistant is listening)
        self.sent_until = 0.0                          # wall clock when the device runs dry
        self._kick = asyncio.Event()
        self._space = asyncio.Event(); self._space.set()
        self._task = asyncio.ensure_future(self._run())

    # ---------------- inputs ----------------
    async def feed_music(self, pcm: bytes):
        """music PCM (s16le mono at the device rate); waits while the music buffer is full"""
        x = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768.0
        while self.music_n > self.music_buffer_s * self.rate_fn():
            self._space.clear()
            await self._space.wait()
        self.music.append(x); self.music_n += len(x)
        self._kick.set()

    def play_voice(self, x: np.ndarray) -> asyncio.Future:
        """x: float32 at the DEVICE rate"""
        fut = asyncio.get_running_loop().create_future()
        if self.music_n and not self.voice and self.gain > self.duck_gain + 1e-3:
            # let the music duck first, then the voice starts
            x = np.concatenate([np.zeros(int(self.ramp_ms / 1000 * self.rate_fn()), np.float32), x])
        self.voice.append([np.asarray(x, np.float32), 0, fut])
        self._pending.add(fut); fut.add_done_callback(self._pending.discard)
        self._kick.set()
        return fut

    def voice_busy(self):
        """a voice clip is queued or still playing on the device"""
        return bool(self._pending)

    def clear_voice(self):
        for f in list(self._pending):
            if not f.done(): f.set_result(False)
        self.voice.clear()

    def clear_music(self):
        self.music.clear(); self.music_n = 0
        self._space.set()

    def flushed(self):
        """the device buffer was emptied (spk_flush): restart the pacing clock"""
        if not self.anchored:
            self.sent_until = time.time()

    def anchor(self, t0):
        """multi-room: from now on chunk k plays at server time t0 + k*chunk, on EVERY speaker
        anchored to the same t0. Chunks are sent timestamped (SPK_SYNC); a speaker that falls
        behind drops samples to catch up instead of shifting the timeline."""
        if not self.send_sync: return False
        self.anchored, self.sent_until = True, t0
        self._kick.set()
        return True

    def unanchor(self):
        self.anchored = False

    def set_listening(self, on: bool):
        self.listening = on
        self._kick.set()

    def close(self):
        self._task.cancel()
        self.clear_voice()

    # ---------------- loop ----------------
    def _take_music(self, n):
        out = np.zeros(n, np.float32); i = 0
        while i < n and self.music:
            m = self.music[0]
            k = min(n - i, len(m))
            out[i:i + k] = m[:k]
            if k == len(m): self.music.popleft()
            else: self.music[0] = m[k:]
            i += k
        self.music_n -= i
        if self.music_n <= self.music_buffer_s * self.rate_fn(): self._space.set()
        return out, i

    def _take_voice(self, n):
        out = np.zeros(n, np.float32); i = 0; done = []
        while i < n and self.voice:
            v = self.voice[0]
            x, pos = v[0], v[1]
            k = min(n - i, len(x) - pos)
            out[i:i + k] = x[pos:pos + k]
            v[1] += k; i += k
            if v[1] >= len(x):
                self.voice.popleft(); done.append(v[2])
        return out, i, done

    async def _run(self):
        loop = asyncio.get_running_loop()
        while True:
            if not self.music and not self.voice:
                if self.anchored and time.time() > self.sent_until + 1.0:
                    self.anchored = False                     # group music ended: back to normal
                self._kick.clear()
                try:
                    await asyncio.wait_for(self._kick.wait(), 1.0 if self.anchored else None)
                except asyncio.TimeoutError:
                    pass
                continue
            ahead = self.sent_until - time.time()
            la = self.sync_lookahead if self.anchored else self.lookahead
            if ahead > la:
                await asyncio.sleep(ahead - la)
                continue
            rate = self.rate_fn()
            n = int(self.chunk_s * rate)
            had_voice = bool(self.voice)
            v, nv, done = self._take_voice(n)
            m, nm = self._take_music(n)
            length = max(nv, nm)
            if length == 0:
                continue
            target = self.listen_gain if self.listening else self.duck_gain if (had_voice or self.voice) else 1.0
            if self.listening and (had_voice or self.voice): target = min(target, self.duck_gain)
            step = 1.0 / max(1.0, self.ramp_ms / 1000 * rate)
            g = np.empty(length, np.float32)
            cur = self.gain
            for_ramp = np.arange(1, length + 1, dtype=np.float32) * step
            g[:] = np.clip(cur - for_ramp, target, None) if target < cur else np.clip(cur + for_ramp, None, target)
            self.gain = float(g[-1])
            out = np.clip(m[:length] * g + v[:length], -1.0, 1.0)
            pcm = (out * 32767).astype("<i2").tobytes()
            try:
                if self.anchored:
                    await self.send_sync(pcm, self.sent_until)    # this chunk's slot on the shared timeline
                else:
                    await self.send(pcm)
            except Exception as e:                                # device gone: drop everything
                print("[mixer] send failed:", repr(e))
                self.clear_voice(); self.clear_music()
                continue
            now = time.time()
            self.sent_until = (self.sent_until if self.anchored else max(self.sent_until, now)) + length / rate
            for fut in done:                                     # resolves when it has been heard
                loop.call_at(loop.time() + (self.sent_until - now), lambda f=fut: f.done() or f.set_result(True))
