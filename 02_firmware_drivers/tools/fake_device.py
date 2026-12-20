#!/usr/bin/env python3
"""Simulated ESP32 speaker for testing speaker_server.py without hardware.
Speaks the same protocol: HELLO, heartbeats, 16 kHz mic PCM (a 440 Hz tone),
answers commands like the firmware, counts received speaker audio."""
import argparse, asyncio, json, math, struct, time

MAGIC = 0x314B5053
HDR = struct.Struct("<IBBHI")
MSG_HELLO, MSG_HEARTBEAT, MSG_MIC_PCM, MSG_SPK_PCM, MSG_CMD, MSG_ACK, MSG_LOG = range(1, 8)


class Fake:
    def __init__(self, host, port, name):
        self.host, self.port, self.name = host, port, name
        self.seq, self.vol, self.rate, self.mic_on = 0, 60, 16000, True
        self.spk_bytes, self.t0 = 0, time.time()

    async def send(self, t, p=b""):
        self.w.write(HDR.pack(MAGIC, t, 0, self.seq & 0xFFFF, len(p)) + p); self.seq += 1
        await self.w.drain()

    async def mic_loop(self):
        n, ph = 320, 0.0                       # 20 ms chunks
        while True:
            if self.mic_on:
                s = []
                for _ in range(n):
                    s.append(int(8000 * math.sin(ph))); ph += 2 * math.pi * 440 / 16000
                await self.send(MSG_MIC_PCM, struct.pack(f"<{n}h", *s))
            await asyncio.sleep(0.02)

    async def hb_loop(self):
        while True:
            await asyncio.sleep(1.0)
            hb = {"uptime_s": int(time.time() - self.t0), "rssi": -55, "heap": 150000, "heap_min": 140000,
                  "mic_on": int(self.mic_on), "mic_drops": 0, "dma_err": 0, "spk_rate": self.rate,
                  "spk_buffered": 0, "spk_underruns": 0, "volume": self.vol}
            await self.send(MSG_HEARTBEAT, json.dumps(hb).encode())

    async def handle_cmd(self, c):
        cmd, v, i = c.get("cmd"), c.get("value"), c.get("id", -1)
        ok, msg = True, cmd
        if cmd == "volume": self.vol = int(v)
        elif cmd == "mic": self.mic_on = bool(v)
        elif cmd == "rate":
            ok = int(v) in (16000, 22050, 32000, 44100, 48000)
            if ok: self.rate = int(v)
        elif cmd == "ota":
            await self.send(MSG_LOG, f"ota: would download {c.get('url')}".encode())
        elif cmd == "status":
            await self.send(MSG_ACK, json.dumps({"id": i, "ok": True, "status": {"volume": self.vol, "spk_rate": self.rate}}).encode())
            return
        await self.send(MSG_ACK, json.dumps({"id": i, "ok": ok, "msg": msg}).encode())

    async def run(self, seconds):
        self.r, self.w = await asyncio.open_connection(self.host, self.port)
        hello = {"name": self.name, "mac": "AA:BB:CC:DD:EE:FF", "fw": "1.0.0", "project": "smart_speaker_fw",
                 "idf": "fake", "reset_reason": "power_on", "boot_count": 1, "partition": "ota_0",
                 "ota_state": "valid", "mic_rate": 16000, "spk_rate": self.rate, "volume": self.vol}
        await self.send(MSG_HELLO, json.dumps(hello).encode())
        tasks = [asyncio.ensure_future(self.mic_loop()), asyncio.ensure_future(self.hb_loop())]
        try:
            end = time.time() + seconds
            while time.time() < end:
                try:
                    hdr = await asyncio.wait_for(self.r.readexactly(12), timeout=end - time.time())
                except asyncio.TimeoutError:
                    break
                m, t, _, _, n = HDR.unpack(hdr)
                assert m == MAGIC
                data = await self.r.readexactly(n) if n else b""
                if t == MSG_SPK_PCM:
                    self.spk_bytes += n
                    await asyncio.sleep(n / 2 / self.rate)   # play in real time -> backpressure
                elif t == MSG_CMD:
                    await self.handle_cmd(json.loads(data))
        finally:
            for t in tasks: t.cancel()
            self.w.close()
        print(f"[fake] got {self.spk_bytes} bytes of speaker audio "
              f"({self.spk_bytes / 2 / self.rate:.2f} s @ {self.rate} Hz), vol={self.vol}, mic_on={self.mic_on}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1"); p.add_argument("--port", type=int, default=5050)
    p.add_argument("--name", default="fake-1"); p.add_argument("--seconds", type=float, default=10)
    a = p.parse_args()
    asyncio.run(Fake(a.host, a.port, a.name).run(a.seconds))
