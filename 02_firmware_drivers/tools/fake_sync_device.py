#!/usr/bin/env python3
"""A simulated ESP32 speaker that behaves like network/ firmware for multi-room tests.

What is simulated (on purpose, the hard parts of the real thing):
  * its own clock: device_us = (true_time + offset) * (1 + drift_ppm/1e6)   (crystal error)
  * a speaker that plays at its own crystal rate, 250 ms of DMA in front of it
  * Wi-Fi delay + jitter on the clock-sync pings (up and down differ -> offset error)
  * the firmware's SPK_SYNC algorithm (link.c sync_chunk): hard insert/drop > 20 ms,
    soft 1-sample-per-400 correction above 1 ms
Every sample it "plays" is logged with the TRUE time it would leave the speaker, so a test
can compare two devices against the real clock.

  python3 fake_sync_device.py --name kitchen --offset 12.3 --drift 35
"""
import argparse, asyncio, json, random, struct, time
import numpy as np

MAGIC = 0x314B5053
HDR = struct.Struct("<IBBHI")
HELLO, HEARTBEAT, MIC_PCM, SPK_PCM, CMD, ACK, LOG, WAKE, TIME, SPK_SYNC = range(1, 11)
SYNC_HARD_US, SYNC_SOFT_US = 20000, 1000


class FakeSyncDevice:
    def __init__(self, name, offset_s=0.0, drift_ppm=0.0, rate=16000, dma_ahead=4000, jitter_ms=(0.5, 6.0),
                 sync=True, seed=0, net_delay_ms=0.0):
        self.name, self.rate, self.dma_ahead = name, rate, dma_ahead
        self.offset, self.drift = offset_s, drift_ppm * 1e-6
        self.jitter, self.sync = jitter_ms, sync
        self.net_delay = net_delay_ms / 1000           # extra one-way Wi-Fi latency for audio (far room)
        self.rng = random.Random(seed)
        self.buf = bytearray()                       # g_spk_sb
        self.t_start = None                          # true time the speaker started
        self.played = 0                              # samples played so far
        self.out = []                                # arrays of played samples (true-time order)
        self.stats = {"chunks": 0, "hard": 0, "soft": 0, "err_us": 0}
        self.seq = 0
        self.cmds = []                               # every command the server sent (tests check these)

    # device clock (us)
    def dev_us(self, true_t=None):
        t = time.time() if true_t is None else true_t
        return int((t + self.offset) * (1 + self.drift) * 1e6)

    @property
    def true_rate(self):                             # the crystal is a bit fast or slow
        return self.rate * (1 + self.drift)

    def next_play_us(self):
        """firmware audio_spk_next_play_us(): now + (queued + DMA) / rate, in DEVICE time"""
        q = len(self.buf) // 2
        if self.t_start is not None:              # samples already due but not popped by the 5 ms loop
            q -= max(0, int((time.time() - self.t_start) * self.true_rate) - self.played)
        return self.dev_us() + int((max(q, 0) + self.dma_ahead) * 1e6 / self.rate)

    def put(self, b):
        self.buf += b

    def sync_chunk(self, play_at, pcm):
        err = play_at - self.next_play_us()
        self.stats["chunks"] += 1; self.stats["err_us"] = err
        if err > SYNC_HARD_US:
            self.stats["hard"] += 1
            self.put(bytes(int(min(err, 1e6) * self.rate / 1e6) * 2))
        elif err < -SYNC_HARD_US:
            self.stats["hard"] += 1
            pcm = pcm[min(len(pcm), int(-err * self.rate / 1e6) * 2):]
        elif abs(err) > SYNC_SOFT_US:
            self.stats["soft"] += 1
            x = np.frombuffer(pcm, "<i2")
            parts = []
            for i in range(0, len(x), 400):
                k = x[i:i + 400]
                parts.append(k[:-1] if err < 0 else np.concatenate([k, k[-1:]]))
            pcm = np.concatenate(parts).astype("<i2").tobytes() if parts else b""
        self.put(pcm)

    async def speaker(self):
        """plays self.buf at the crystal rate; the sample popped at true time t sounds at t + DMA"""
        self.t_start = time.time()
        while True:
            await asyncio.sleep(0.005)
            due = int((time.time() - self.t_start) * self.true_rate) - self.played
            if due <= 0: continue
            take = min(due * 2, len(self.buf))
            x = np.zeros(due, np.int16)
            if take:
                x[:take // 2] = np.frombuffer(bytes(self.buf[:take]), "<i2")
                del self.buf[:take]
            self.out.append(x); self.played += due

    def played_audio(self):
        """(samples float32, true time of sample 0 at the speaker)"""
        x = np.concatenate(self.out).astype(np.float32) / 32768 if self.out else np.zeros(0, np.float32)
        return x, self.t_start + self.dma_ahead / self.true_rate

    async def run(self, host, port, mic_audio=None, seconds=30.0):
        r, w = await asyncio.open_connection(host, port)
        lock = asyncio.Lock()
        async def send(t, p=b"", flags=0):
            async with lock:
                w.write(HDR.pack(MAGIC, t, flags, self.seq & 0xFFFF, len(p)) + p); self.seq += 1
                await w.drain()
        caps = ["wake", "mic_gate"] + (["sync"] if self.sync else [])
        await send(HELLO, json.dumps({"name": self.name, "fw": "fake-sync", "spk_rate": self.rate, "volume": 50,
                                      "caps": caps}).encode())
        spk = asyncio.ensure_future(self.speaker())

        inq = asyncio.Queue()
        async def reader():                          # socket -> delayed delivery (weak Wi-Fi)
            try:
                while True:
                    _, t, _, _, n = HDR.unpack(await r.readexactly(12))
                    d = await r.readexactly(n) if n else b""
                    await inq.put((time.time() + self.net_delay, t, d))
            except (asyncio.IncompleteReadError, ConnectionError):
                pass                                 # server went away
        async def handler():
            while True:
                due, t, d = await inq.get()
                if due > time.time(): await asyncio.sleep(due - time.time())
                if t == SPK_PCM: self.put(d)
                elif t == SPK_SYNC: self.sync_chunk(struct.unpack("<q", d[:8])[0], d[8:])
                elif t == TIME:
                    async def reply(d=d):
                        await asyncio.sleep(self.rng.uniform(*self.jitter) / 1000)    # downlink
                        stamp = self.dev_us()
                        # uplink: same weak-Wi-Fi delay as downlink (radio links are ~symmetric)
                        await asyncio.sleep(self.net_delay + self.rng.uniform(*self.jitter) / 1000)
                        await send(TIME, d[:8] + struct.pack("<q", stamp))
                    asyncio.ensure_future(reply())
                elif t == CMD:
                    c = json.loads(d)
                    self.cmds.append(c)
                    if c.get("cmd") == "spk_flush": self.buf.clear()
                    if c.get("cmd") == "volume": pass
                    await send(ACK, json.dumps({"id": c.get("id"), "ok": True}).encode())
        rt = asyncio.ensure_future(reader()); ht = asyncio.ensure_future(handler())
        t0 = time.time(); hang = 0
        x = mic_audio if mic_audio is not None else np.zeros(0, np.float32)
        for i, s in enumerate(range(0, int(seconds * 16000), 320)):
            c = x[s:s + 320] if s < len(x) else np.zeros(320, np.float32)
            if len(c) < 320: c = np.pad(c, (0, 320 - len(c)))
            hang = 12 if 10 * np.log10(np.mean(c ** 2) + 1e-12) > -45 else max(0, hang - 1)
            await send(MIC_PCM, (np.clip(c, -1, 1) * 32767).astype("<i2").tobytes(), 1 if hang else 0)
            if i % 250 == 0:
                await send(HEARTBEAT, json.dumps({"spk_rate": self.rate, "volume": 50, "heap": 40000, "rssi": -55,
                                                  "uptime_s": int(time.time() - t0), "sync": self.stats}).encode())
            dly = t0 + (s + 320) / 16000 - time.time()
            if dly > 0: await asyncio.sleep(dly)
        rt.cancel(); ht.cancel(); spk.cancel(); w.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1"); ap.add_argument("--port", type=int, default=5050)
    ap.add_argument("--name", default="fake"); ap.add_argument("--offset", type=float, default=100.0)
    ap.add_argument("--drift", type=float, default=20.0); ap.add_argument("--seconds", type=float, default=600)
    a = ap.parse_args()
    asyncio.run(FakeSyncDevice(a.name, a.offset, a.drift).run(a.host, a.port, seconds=a.seconds))
