"""Minimal MQTT 3.1.1 client on asyncio - own implementation, no paho.

Enough for a smart speaker: CONNECT (optional user/pass), PUBLISH QoS 0 (+retain),
SUBSCRIBE QoS 0 with a callback, PINGREQ keep-alive, auto-reconnect.

Packet = fixed header (type<<4 | flags, remaining length as 7-bit varint) + body.
Strings are 2-byte big-endian length + UTF-8.
"""
import asyncio
import struct

CONNECT, CONNACK, PUBLISH, SUBSCRIBE, SUBACK, PINGREQ, PINGRESP, DISCONNECT = 1, 2, 3, 8, 9, 12, 13, 14


def _varint(n):
    out = bytearray()
    while True:
        b = n % 128; n //= 128
        out.append(b | (0x80 if n else 0))
        if not n: return bytes(out)


def _str(s):
    b = s.encode() if isinstance(s, str) else s
    return struct.pack("!H", len(b)) + b


def packet(ptype, flags, body):
    return bytes([(ptype << 4) | flags]) + _varint(len(body)) + body


def connect_packet(client_id, keepalive=30, user=None, password=None):
    flags = 0x02                                           # clean session
    payload = _str(client_id)
    if user: flags |= 0x80; payload += _str(user)
    if password: flags |= 0x40; payload += _str(password)
    body = _str("MQTT") + bytes([4, flags]) + struct.pack("!H", keepalive) + payload
    return packet(CONNECT, 0, body)


def publish_packet(topic, payload, retain=False):
    p = payload.encode() if isinstance(payload, str) else payload
    return packet(PUBLISH, 0x01 if retain else 0, _str(topic) + p)


async def read_packet(reader):
    h = (await reader.readexactly(1))[0]
    mult, n = 1, 0
    while True:
        b = (await reader.readexactly(1))[0]
        n += (b & 0x7F) * mult; mult *= 128
        if not b & 0x80: break
    return h >> 4, h & 0x0F, await reader.readexactly(n) if n else b""


class MQTTClient:
    def __init__(self, host="127.0.0.1", port=1883, client_id="smart-speaker", user=None, password=None, keepalive=30):
        self.host, self.port, self.cid, self.user, self.pw, self.ka = host, port, client_id, user, password, keepalive
        self.w = None
        self.connected = asyncio.Event()
        self.subs = {}
        self._task = None
        self._pid = 0

    def start(self):
        if not self._task: self._task = asyncio.ensure_future(self._run())

    async def stop(self):
        if self._task: self._task.cancel(); self._task = None
        if self.w:
            try: self.w.write(packet(DISCONNECT, 0, b"")); await self.w.drain()
            except Exception: pass
            self.w.close()

    async def _run(self):
        delay = 1
        while True:
            try:
                r, w = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), 5)
                w.write(connect_packet(self.cid, self.ka, self.user, self.pw)); await w.drain()
                t, _, body = await asyncio.wait_for(read_packet(r), 5)
                if t != CONNACK or len(body) < 2 or body[1] != 0:
                    raise ConnectionError(f"CONNACK refused (code {body[1] if len(body) > 1 else '?'})")
                self.w = w; self.connected.set(); delay = 1
                print(f"[mqtt] connected to {self.host}:{self.port}")
                for topic in self.subs: await self._subscribe(topic)
                ping = asyncio.ensure_future(self._pinger())
                try:
                    while True:
                        t, flags, body = await read_packet(r)
                        if t == PUBLISH:
                            n = struct.unpack("!H", body[:2])[0]
                            topic = body[2:2 + n].decode(errors="replace")
                            off = 2 + n + (2 if (flags >> 1) & 3 else 0)
                            for pat, cb in self.subs.items():
                                if _match(pat, topic): cb(topic, body[off:])
                finally:
                    ping.cancel()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                print(f"[mqtt] {self.host}:{self.port} {e!r}; retry in {delay}s")
            self.connected.clear(); self.w = None
            await asyncio.sleep(delay); delay = min(delay * 2, 30)

    async def _pinger(self):
        while True:
            await asyncio.sleep(self.ka * 0.7)
            self.w.write(packet(PINGREQ, 0, b"")); await self.w.drain()

    async def _subscribe(self, topic):
        self._pid = self._pid % 65535 + 1
        self.w.write(packet(SUBSCRIBE, 0x02, struct.pack("!H", self._pid) + _str(topic) + b"\x00"))
        await self.w.drain()

    async def subscribe(self, topic, cb):
        self.subs[topic] = cb
        if self.w: await self._subscribe(topic)

    async def publish(self, topic, payload, retain=False, wait=2.0):
        """True if handed to the broker connection (QoS 0: no delivery receipt)"""
        if not self.connected.is_set():
            try: await asyncio.wait_for(self.connected.wait(), wait)
            except asyncio.TimeoutError: return False
        try:
            self.w.write(publish_packet(topic, payload, retain)); await self.w.drain()
            return True
        except Exception:
            return False


def _match(pattern, topic):
    p, t = pattern.split("/"), topic.split("/")
    for i, x in enumerate(p):
        if x == "#": return True
        if i >= len(t) or (x != "+" and x != t[i]): return False
    return len(p) == len(t)
