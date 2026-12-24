#!/usr/bin/env python3
"""Layer 6: Kestrel control panel - a web app (installable on the phone as a PWA) for all speakers.

Runs inside speaker_server.py as a plugin, next to the Layer-4 assistant:

  python3 speaker_server.py \
      --plugin ../../04_speech_engines/assistant.py --plugin-args "--brain ai ..." \
      --plugin ../../06_platform_ecosystem/dashboard.py --plugin-args "--port 8080"

Then open  http://<NUC-IP>:8080/?token=<printed token>  on the phone, "Add to Home screen".

Only the Python standard library: a small asyncio HTTP/1.1 server, JSON REST API and
Server-Sent Events (SSE) for live updates. Every /api call needs the token (Bearer header
or ?token=), because this page can reboot and re-flash speakers. Keep it on your LAN.
"""
import argparse
import asyncio
import collections
import datetime as dt
import json
import os
import secrets
import shlex
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")
CTYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
          ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".json": "application/json",
          ".webmanifest": "application/manifest+json", ".png": "image/png"}
# commands the panel may send to a speaker (passed through to device.c)
ALLOWED_CMDS = {"volume", "beep", "spk_flush", "mic", "mic_mode", "wake", "mic_gate", "name", "rate",
                "reboot", "calibrate", "dsp", "status", "wifi", "server"}


class LogTee:
    """copy everything the server prints into a ring buffer + live clients"""
    def __init__(self, stream, sink):
        self.stream, self.sink, self.buf = stream, sink, ""

    def write(self, s):
        self.stream.write(s)
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip(): self.sink(line)
        return len(s)

    def flush(self):
        self.stream.flush()

    def __getattr__(self, a):
        return getattr(self.stream, a)


class HTTPError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg); self.code, self.msg = code, msg


class Dashboard:
    def __init__(self, server, a):
        self.server, self.a = server, a
        self.token = a.token or secrets.token_urlsafe(12)
        self.logs = collections.deque(maxlen=600)
        self.clients = set()                       # SSE queues
        self.events = collections.deque(maxlen=100)  # wake / turn / ack history
        self._push_pending = False
        sys.stdout = LogTee(sys.stdout, self._on_log)

    # ------------------------------------------------------------ plugin hooks
    async def on_hello(self, dev):
        self._event("hello", dev.name)
        self.push_state()

    def on_disconnect(self, dev):
        self._event("disconnect", dev.name)
        self.push_state()

    async def on_heartbeat(self, dev):
        self.push_state()

    async def on_wake(self, dev, info):
        self._event("wake", dev.name, info)

    async def on_ack(self, dev, text):
        self._event("ack", dev.name, text[:300])

    def help(self):
        return f"dashboard (Layer 6): http://<this-ip>:{self.a.port}/?token={self.token}"

    # ------------------------------------------------------------ live data
    def _on_log(self, line):
        item = {"t": dt.datetime.now().strftime("%H:%M:%S"), "line": line[:500]}
        self.logs.append(item)
        self._send_all("log", item)

    def _event(self, kind, device, data=None):
        e = {"t": dt.datetime.now().strftime("%H:%M:%S"), "kind": kind, "device": device, "data": data}
        self.events.append(e)
        self._send_all("event", e)

    def _send_all(self, name, data):
        msg = f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
        for q in list(self.clients):
            try: q.put_nowait(msg)
            except asyncio.QueueFull: pass        # slow phone: drop, the next state push catches up

    def push_state(self):
        """state changes come in bursts (heartbeats); send at most every 0.5 s"""
        if self._push_pending or not self.clients: return
        self._push_pending = True
        async def later():
            await asyncio.sleep(0.5)
            self._push_pending = False
            self._send_all("state", self.state())
        try: asyncio.get_running_loop().create_task(later())
        except RuntimeError: self._push_pending = False

    # ------------------------------------------------------------ helpers
    @property
    def assistant(self):
        return self.server.find_plugin("sessions")

    @property
    def brain(self):
        a = self.assistant
        return getattr(a, "ai", None) if a else None

    def dev(self, name):
        d = self.server.devices.get(name)
        if not d: raise HTTPError(404, f"speaker {name!r} not connected")
        return d

    def state(self):
        a = self.assistant
        out = []
        for name, d in list(self.server.devices.items()):
            hb, h = d.last_hb, d.hello
            sess = None
            if a:
                s = next((x for x in a.sessions.values() if x.dev is d), None)
                if s: sess = {"state": s.state, "music_ducked": bool(s.mixer and s.mixer.listening),
                              "voice": bool(s.mixer and s.mixer.voice_busy()),
                              "synced": bool(s.mixer and s.mixer.anchored)}
            out.append({
                "name": name, "ip": d.peer[0], "fw": h.get("fw"), "partition": h.get("partition"),
                "ota_state": h.get("ota_state"), "mac": h.get("mac"), "caps": h.get("caps", []),
                "uptime_s": hb.get("uptime_s"), "rssi": hb.get("rssi"), "heap": hb.get("heap"),
                "heap_min": hb.get("heap_min"), "volume": hb.get("volume", h.get("volume")),
                "spk_rate": hb.get("spk_rate", h.get("spk_rate")), "mic_mode": hb.get("mic_mode"),
                "wake": hb.get("wake") or h.get("wake"), "dsp": hb.get("dsp"), "sync": hb.get("sync"),
                "clock": {"offset_us": getattr(d, "clock_offset_us", None), "rtt_us": getattr(d, "clock_rtt_us", None)},
                "connected_s": int(time.time() - getattr(d, "connected_at", time.time())),
                "assistant": sess,
            })
        b = self.brain
        return {"devices": out, "assistant": bool(a), "brain": bool(b),
                "llm": bool(b and b.llm), "time": dt.datetime.now().isoformat(timespec="seconds"),
                "events": list(self.events)[-30:]}

    def brain_state(self):
        b = self.brain
        if not b: raise HTTPError(409, "Layer-5 brain not running (start the assistant with --brain ai)")
        sched = [dict(i, due_iso=dt.datetime.fromtimestamp(i["due"]).isoformat(timespec="seconds"),
                      left_s=int(i["due"] - time.time())) for i in b.sched.list()]
        devices = [{"key": k, "say": d.get("say", k), "state": b.dev_state.get(k, {}).get("state"),
                    "confirmed": b.dev_state.get(k, {}).get("src") == "device",
                    "feedback": bool(d.get("state_topic"))} for k, d in b.devices.items()]
        b.library.rescan()
        lib = [{"i": i, "title": b.library.title(f), "path": os.path.relpath(f, b.library.folder)}
               for i, f in enumerate(b.library.files[:500])]
        playing = {d: b.library.title(p.current) for d, p in b.players.items() if p.current and (p.playing or p.paused)}
        group = None
        if b.group:
            g = b.group
            group = {"devices": g["devices"], "synced": g.get("synced", []),
                     "title": b.library.title(g["player"].current) if g["player"].current else None}
        return {"schedule": sched, "memory": {"name": b.memory.name, "facts": b.memory.facts()},
                "devices": devices, "mqtt": bool(b.mqtt and b.mqtt.connected.is_set()),
                "music": {"folder": b.library.folder, "files": lib, "playing": playing, "group": group},
                "llm": bool(b.llm)}

    # ------------------------------------------------------------ HTTP server
    async def _client(self, r, w):
        try:
            while True:
                line = await asyncio.wait_for(r.readline(), 30)
                if not line: return
                method, target, _ = line.decode("latin-1").split(" ", 2)
                headers = {}
                while True:
                    h = (await r.readline()).decode("latin-1").strip()
                    if not h: break
                    k, _, v = h.partition(":")
                    headers[k.strip().lower()] = v.strip()
                n = int(headers.get("content-length", "0") or 0)
                if n > self.a.max_upload: raise HTTPError(413, "too big")
                body = await r.readexactly(n) if n else b""
                u = urllib.parse.urlsplit(target)
                q = dict(urllib.parse.parse_qsl(u.query))
                path = urllib.parse.unquote(u.path)
                if path == "/api/events":
                    self._auth(headers, q)
                    await self._sse(w)
                    return
                try:
                    code, ctype, data = await self._route(method, path, q, headers, body)
                except HTTPError as e:
                    code, ctype, data = e.code, "application/json", json.dumps({"error": e.msg}).encode()
                except (ValueError, KeyError, TypeError) as e:
                    code, ctype, data = 400, "application/json", json.dumps({"error": f"bad request: {e}"}).encode()
                hdr = (f"HTTP/1.1 {code} {'OK' if code < 400 else 'Error'}\r\nContent-Type: {ctype}\r\n"
                       f"Content-Length: {len(data)}\r\nCache-Control: no-store\r\n"
                       "X-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\n\r\n")
                w.write(hdr.encode() + data)
                await w.drain()
                if headers.get("connection", "").lower() == "close": return
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.TimeoutError, ValueError):
            pass
        finally:
            try: w.close()
            except Exception: pass

    def _auth(self, headers, q):
        tok = q.get("token") or headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not secrets.compare_digest(tok or "", self.token):
            raise HTTPError(401, "token missing or wrong (see the server console)")

    async def _sse(self, w):
        q = asyncio.Queue(maxsize=200)
        self.clients.add(q)
        try:
            w.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-store\r\n\r\n")
            w.write(f"event: state\ndata: {json.dumps(self.state(), default=str)}\n\n".encode())
            for item in list(self.logs)[-150:]:
                w.write(f"event: log\ndata: {json.dumps(item, ensure_ascii=False)}\n\n".encode())
            await w.drain()
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), 15)
                except asyncio.TimeoutError:
                    msg = ": ping\n\n"                     # keeps phones / proxies from closing it
                w.write(msg.encode()); await w.drain()
        finally:
            self.clients.discard(q)

    async def _route(self, method, path, q, headers, body):
        js = lambda o, code=200: (code, "application/json", json.dumps(o, ensure_ascii=False, default=str).encode())
        if not path.startswith("/api/"):
            return self._static(path)
        self._auth(headers, q)
        data = json.loads(body or b"{}") if body and headers.get("content-type", "").startswith("application/json") else {}
        parts = path.strip("/").split("/")[1:]           # after "api"

        if parts == ["state"] and method == "GET":
            return js(self.state())
        if parts == ["logs"] and method == "GET":
            return js(list(self.logs))
        if parts == ["brain"] and method == "GET":
            return js(self.brain_state())

        if len(parts) >= 3 and parts[0] == "devices":
            d = self.dev(parts[1]); action = parts[2]
            if action == "cmd" and method == "POST":
                cmd = data.pop("cmd", "")
                if cmd not in ALLOWED_CMDS: raise HTTPError(400, f"command {cmd!r} not allowed")
                cid = await d.cmd(cmd, **data)
                return js({"ok": True, "id": cid})
            if action == "say" and method == "POST":
                a = self.assistant
                if not a: raise HTTPError(409, "assistant not running")
                from_io = self._io()
                asyncio.ensure_future(from_io.say(d.name, str(data.get("text", ""))[:500]))
                return js({"ok": True})
            if action == "ota" and method == "POST":
                name = os.path.basename(headers.get("x-filename", ""))
                if not name.endswith(".bin") or len(body) < 1024:
                    raise HTTPError(400, "send the .bin file (application/octet-stream, X-Filename header)")
                if body[0] != 0xE9:                          # every ESP32 app image starts with 0xE9
                    raise HTTPError(400, "this is not an ESP32 firmware image (first byte must be 0xE9)")
                fw_dir = self.server.args.fw_dir
                os.makedirs(fw_dir, exist_ok=True)
                with open(os.path.join(fw_dir, name), "wb") as f: f.write(body)
                url = f"http://{self.server.local_ip()}:{self.server.http_port}/{name}"
                await d.cmd("ota", url=url)
                print(f"[dashboard] OTA {d.name} <- {name} ({len(body)} bytes)")
                return js({"ok": True, "url": url, "bytes": len(body)})

        if parts == ["ask"] and method == "POST":
            return js(await self._ask(str(data.get("text", ""))[:300], data.get("device")))

        b = self.brain
        if parts and parts[0] in ("schedule", "home", "memory", "music") and not b:
            raise HTTPError(409, "Layer-5 brain not running (start the assistant with --brain ai)")
        if parts == ["schedule"] and method == "POST":
            kind = data["kind"]
            dev = data.get("device") or next(iter(self.server.devices), None)
            now = time.time()
            if kind == "timer":
                sec = float(data["seconds"]); assert 0 < sec <= 86400
                it = b.sched.add("timer", now + sec, dev, label=str(data.get("label", ""))[:60], seconds=sec)
            elif kind in ("alarm", "reminder"):
                hh, mm = (int(x) for x in str(data["time"]).split(":")[:2])
                t = dt.datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
                if t.timestamp() <= now: t += dt.timedelta(days=1)
                extra = {"daily": bool(data.get("daily"))} if kind == "alarm" else {"text": str(data.get("text", ""))[:200]}
                it = b.sched.add(kind, t.timestamp(), dev, **extra)
            else:
                raise HTTPError(400, "kind must be timer | alarm | reminder")
            return js({"ok": True, "item": it})
        if len(parts) == 2 and parts[0] == "schedule" and method == "DELETE":
            return js({"ok": b.sched.cancel(ident=int(parts[1])) > 0})
        if parts == ["home"] and method == "POST":
            key = data["device"]
            if key not in b.devices: raise HTTPError(404, "unknown device")
            r = await b._devices([key], data.get("state", "toggle"), False)
            return js({"ok": True, "reply": r.text, "data": r.data})
        if parts == ["memory"] and method == "POST":
            if data.get("name"): b.memory.set_name(str(data["name"])[:40])
            if data.get("fact"): b.memory.remember(str(data["fact"])[:300])
            return js({"ok": True})
        if parts == ["memory"] and method == "DELETE":
            b.memory.forget(True); return js({"ok": True})
        if len(parts) == 2 and parts[0] == "memory" and method == "DELETE":
            return js({"ok": b.memory.delete(int(parts[1]))})
        if parts == ["music"] and method == "POST":
            speakers = data.get("speakers") or []
            if speakers == "*" or len(speakers) > 1:
                names = list(self.server.devices) if speakers == "*" else speakers
                r = await b._music_group(str(data.get("query", "")), names, False)
            else:
                name = speakers[0] if speakers else next(iter(self.server.devices))
                r = await b._music(str(data.get("query", "")), name, False)
                await b.resume_audio(name, r)               # no reply is spoken: start it now
            return js({"ok": True, "reply": r.text, "data": r.data})
        if parts == ["music", "stop"] and method == "POST":
            from brain.nlu import Intent                   # 05_ai_brain (on sys.path via the assistant)
            for name in (data.get("speakers") or list(self.server.devices)):
                await b.act(Intent("music_stop"), name, False)
            return js({"ok": True})
        raise HTTPError(404, f"no route {method} {path}")

    def _io(self):
        return self.assistant.io

    async def _ask(self, text, device):
        """typed command -> the same brain as a spoken one -> reply spoken on the speaker"""
        b = self.brain
        if not b: raise HTTPError(409, "Layer-5 brain not running")
        device = device or next(iter(self.server.devices), None)
        r = await b.handle(text, device)
        reply = r.text
        if r.stream:
            reply = " ".join([s async for s in r.stream])
        if device and reply and self.assistant:
            asyncio.ensure_future(self._io().say(device, reply))
        await b.resume_audio(device, r)
        self._event("ask", device, {"text": text, "reply": reply})
        return {"reply": reply, "intent": r.intent, "data": r.data}

    def _static(self, path):
        if path in ("/", ""): path = "/index.html"
        fp = os.path.normpath(os.path.join(WEB, path.lstrip("/")))
        if not fp.startswith(WEB + os.sep) or not os.path.isfile(fp):
            raise HTTPError(404, "not found")
        with open(fp, "rb") as f:
            return 200, CTYPES.get(os.path.splitext(fp)[1], "application/octet-stream"), f.read()


def create(server, argstring):
    p = argparse.ArgumentParser(prog="dashboard")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--token", default=os.environ.get("KESTREL_TOKEN"), help="API token (default: random, printed)")
    p.add_argument("--max-upload", type=int, default=4 * 1024 * 1024, help="largest OTA upload (bytes)")
    d = Dashboard(server, p.parse_args(shlex.split(argstring)))
    # start the web server as soon as the event loop runs, not only when a speaker connects
    orig = server.main
    async def main_with_dashboard():
        d._srv = await asyncio.start_server(d._client, d.a.host, d.a.port)
        print(f"[dashboard] http://{server.local_ip()}:{d.a.port}/?token={d.token}")
        await orig()
    server.main = main_with_dashboard
    return d
