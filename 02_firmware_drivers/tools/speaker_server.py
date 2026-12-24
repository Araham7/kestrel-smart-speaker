#!/usr/bin/env python3
"""
NUC-side server for the ESP32 smart speaker (Stage 8).

  * TCP 5050 : device link (framed protocol, same as network/main/proto.h)
  * HTTP 8000: serves ./firmware/ so devices can OTA-update from it

Features
  - shows HELLO / heartbeat / logs / command ACKs
  - records each device's mic stream to recordings/<name>_<time>.wav (16 kHz mono)
  - sends commands, plays WAV files on the speaker, triggers OTA
  - optional echo: mic audio straight back to the speaker (latency test)

Only the Python standard library is needed. Python 3.8+.

Run:   python3 speaker_server.py            then type `help`
"""
import argparse, asyncio, datetime, functools, http.server, json, os, socket
import struct, sys, threading, time, wave

MAGIC = 0x314B5053                      # "SPK1"
HDR = struct.Struct("<IBBHI")           # magic, type, flags, seq, len  (12 bytes)
(MSG_HELLO, MSG_HEARTBEAT, MSG_MIC_PCM, MSG_SPK_PCM, MSG_CMD, MSG_ACK, MSG_LOG, MSG_WAKE,
 MSG_TIME, MSG_SPK_SYNC) = range(1, 11)
MAX_PAYLOAD = 65536
MIC_RATE = 16000
SPK_RATES = (16000, 22050, 32000, 44100, 48000)
SPK_CHUNK = 4096                        # bytes per SPK_PCM frame


def now():
    return datetime.datetime.now().strftime("%H:%M:%S")


class Device:
    def __init__(self, server, reader, writer):
        self.server, self.reader, self.writer = server, reader, writer
        self.peer = writer.get_extra_info("peername")
        self.name = f"{self.peer[0]}:{self.peer[1]}"
        self.hello, self.last_hb = {}, {}
        self.seq = 0
        self.cmd_id = 0
        self.wav = None
        self.mic_bytes = 0
        self.echo = False
        self.send_lock = asyncio.Lock()
        self.connected_at = time.time()
        # clock sync (multi-room): device_us = server_us + offset_us, from the lowest-RTT pings
        self.clock_offset_us, self.clock_rtt_us, self._clock = None, None, []
        self._sync_task = None

    @property
    def can_sync(self):
        return "sync" in (self.hello.get("caps") or [])

    async def time_ping(self):
        await self.send(MSG_TIME, struct.pack("<q", int(time.time() * 1e6)))

    def _on_time(self, data):
        """reply = (t_srv we sent, t_dev when it arrived). Cristian's algorithm:
        assume the reply took half the round trip, keep the samples with the smallest RTT"""
        t1 = int(time.time() * 1e6)
        t0, tdev = struct.unpack("<qq", data[:16])
        rtt = t1 - t0
        self._clock = (self._clock + [(rtt, tdev - (t0 + rtt // 2))])[-24:]
        best = sorted(self._clock)[:4]                     # 4 fastest of the last 24
        self.clock_rtt_us = best[0][0]
        self.clock_offset_us = sorted(o for _, o in best)[len(best) // 2]

    async def _sync_loop(self):
        try:
            for i in range(8):                              # quick start: 8 pings
                await self.time_ping(); await asyncio.sleep(0.05)
            while True:                                     # then keep tracking crystal drift
                await asyncio.sleep(2.0)
                await self.time_ping()
        except (ConnectionError, asyncio.CancelledError):
            pass

    async def play_sync(self, pcm: bytes, play_at_s: float):
        """multi-room: play `pcm` so its first sample sounds at server time play_at_s"""
        if self.clock_offset_us is None or not self.can_sync:
            return await self.play_pcm(pcm)
        await self.send(MSG_SPK_SYNC, struct.pack("<q", int(play_at_s * 1e6) + self.clock_offset_us) + pcm)

    # ---------- sending ----------
    async def send(self, mtype, payload=b""):
        async with self.send_lock:
            self.writer.write(HDR.pack(MAGIC, mtype, 0, self.seq & 0xFFFF, len(payload)) + payload)
            self.seq += 1
            await self.writer.drain()          # TCP backpressure from the device

    async def cmd(self, cmd, **kw):
        self.cmd_id += 1
        msg = {"id": self.cmd_id, "cmd": cmd, **kw}
        await self.send(MSG_CMD, json.dumps(msg).encode())
        return self.cmd_id

    async def play_pcm(self, pcm: bytes):
        for i in range(0, len(pcm), SPK_CHUNK):
            await self.send(MSG_SPK_PCM, pcm[i:i + SPK_CHUNK])

    # ---------- receiving ----------
    def open_wav(self):
        os.makedirs(self.server.rec_dir, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in self.name)
        path = os.path.join(self.server.rec_dir,
                            f"{safe}_{datetime.datetime.now():%Y%m%d_%H%M%S}.wav")
        w = wave.open(path, "wb")
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(MIC_RATE)
        self.wav, self.wav_path = w, path

    async def run(self):
        print(f"[{now()}] + connection from {self.name}")
        try:
            while True:
                hdr = await self.reader.readexactly(HDR.size)
                magic, mtype, flags, _seq, length = HDR.unpack(hdr)
                if magic != MAGIC or length > MAX_PAYLOAD:
                    print(f"[{now()}] ! {self.name}: bad frame, closing"); break
                data = await self.reader.readexactly(length) if length else b""
                await self.handle(mtype, data, flags)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            if self._sync_task: self._sync_task.cancel()
            for pl in self.server.plugins:
                if hasattr(pl, "on_disconnect"):
                    try: pl.on_disconnect(self)
                    except Exception as e: print("plugin on_disconnect:", e)
            if self.wav:
                self.wav.close()
                print(f"[{now()}]   saved {self.mic_bytes // 2 / MIC_RATE:.1f} s of mic audio -> {self.wav_path}")
            self.server.devices.pop(self.name, None)
            if self.server.current is self: self.server.current = None
            self.writer.close()
            print(f"[{now()}] - {self.name} disconnected")

    async def handle(self, mtype, data, flags=0):
        if mtype == MSG_HELLO:
            self.hello = json.loads(data)
            old = self.name
            self.name = self.hello.get("name", old)
            if self.name in self.server.devices and self.server.devices[self.name] is not self:
                self.name = f"{self.name}@{self.peer[0]}"
            self.server.devices.pop(old, None)
            self.server.devices[self.name] = self
            if self.server.current is None: self.server.current = self
            h = self.hello
            print(f"[{now()}] HELLO {self.name}: fw {h.get('fw')} ({h.get('partition')}, {h.get('ota_state')}), "
                  f"boot #{h.get('boot_count')}, reset={h.get('reset_reason')}, mac {h.get('mac')}")
            if self.server.record: self.open_wav()
            if self.can_sync and not self._sync_task:
                self._sync_task = asyncio.ensure_future(self._sync_loop())
            await self.server.emit("on_hello", self)
        elif mtype == MSG_TIME and len(data) >= 16:
            self._on_time(data)
        elif mtype == MSG_HEARTBEAT:
            self.last_hb = json.loads(data)
            await self.server.emit("on_heartbeat", self)
            if self.server.verbose:
                hb = self.last_hb
                d = hb.get("dsp", {})
                print(f"[{now()}] hb {self.name}: up {hb.get('uptime_s')}s rssi {hb.get('rssi')} "
                      f"heap {hb.get('heap')} drops {hb.get('mic_drops')} spk_buf {hb.get('spk_buffered')} | "
                      f"dsp vad {d.get('vad')} erle {d.get('erle_db')} agc {d.get('agc_db')} "
                      f"noise {d.get('noise_dbfs')} delay {d.get('aec_delay')} {d.get('dsp_us')}us")
        elif mtype == MSG_MIC_PCM:
            self.mic_bytes += len(data)
            speech = bool(flags & 1)                      # VAD from the device DSP
            if speech != getattr(self, "speaking", False):
                self.speaking = speech
                if self.server.verbose or self.server.show_vad:
                    print(f"[{now()}] {self.name}: {'>>> speech' if speech else '... silence'}")
            if self.wav: self.wav.writeframes(data)
            if self.echo and self.last_hb.get("spk_rate", self.hello.get("spk_rate")) == MIC_RATE:
                await self.send(MSG_SPK_PCM, data)
            await self.server.emit("on_mic", self, data, speech)
        elif mtype == MSG_ACK:
            print(f"[{now()}] ack {self.name}: {data.decode(errors='replace')}")
            await self.server.emit("on_ack", self, data.decode(errors="replace"))
        elif mtype == MSG_WAKE:                         # on-device wake word fired
            try: info = json.loads(data.decode())
            except ValueError: info = {}
            print(f"[{self.name}] WAKE (on device) {info}")
            await self.server.emit("on_wake", self, info)
        elif mtype == MSG_LOG:
            print(f"[{now()}] log {self.name}: {data.decode(errors='replace')}")
        else:
            print(f"[{now()}] ? {self.name}: unknown type {mtype}, {len(data)} bytes")


def load_wav_s16_mono(path):
    """Read a WAV as (rate, mono s16le bytes). Stereo is averaged."""
    with wave.open(path, "rb") as w:
        ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw != 2:
        raise ValueError("only 16-bit WAV supported")
    if ch == 2:
        s = struct.unpack(f"<{len(raw)//2}h", raw)
        raw = struct.pack(f"<{len(s)//2}h", *((s[i] + s[i + 1]) // 2 for i in range(0, len(s), 2)))
    elif ch != 1:
        raise ValueError("only mono/stereo supported")
    return rate, raw


def resample_linear(pcm, src, dst):
    """Simple linear-interpolation resampler (good enough for speech tests)."""
    if src == dst: return pcm
    s = struct.unpack(f"<{len(pcm)//2}h", pcm)
    n_out = int(len(s) * dst / src)
    out = []
    for i in range(n_out):
        x = i * src / dst
        j = int(x); f = x - j
        a = s[j]; b = s[j + 1] if j + 1 < len(s) else a
        out.append(int(a + (b - a) * f))
    return struct.pack(f"<{len(out)}h", *out)


HELP = """commands (act on the selected device, see `use`):
  list                      show connected devices        use <name>      select device
  clock                     multi-room clock sync (offset, rtt, device sync stats)
  status                    ask device for status         info            last hello + heartbeat
  vol <0-100>               speaker volume                mic on|off      mic streaming
  rate <hz>                 speaker rate: 16000 22050 32000 44100 48000
  beep                      0.5 s test tone               flush           clear speaker buffer
  play <file.wav>           play a WAV (16-bit; resampled to the device rate if needed)
  echo on|off               mic -> speaker loop (speaker must be at 16000)
  name <new>                rename device (saved in NVS)
  wifi <ssid> <pass>        save Wi-Fi (reboot to apply)  server <host> <port>  save server
  ota <file|url>            update firmware (file from ./firmware served on :8000)
  dsp aec|ns|agc on|off     switch a DSP block            calibrate       chirp -> measure echo delay
  micmode all|vad|wake      all / only speech / only after chip wake word
  wakecfg on|off [thr]      on-device wake word on/off, threshold          vad on|off  print speech/silence
  gate open|close           open/close the mic gate (micmode wake)
  reboot                    restart the device            json <{...}>    raw command
  verbose on|off            print every heartbeat         quit
"""


class Server:
    def __init__(self, args):
        self.args = args
        self.devices, self.current = {}, None
        self.rec_dir, self.record, self.verbose = args.rec_dir, not args.no_record, args.verbose
        self.http_port = args.http_port
        self.show_vad = True
        # plugins: --plugin a.py --plugin-args "..." --plugin b.py --plugin-args "..."
        # (e.g. 04 assistant + 06 dashboard). Hooks are called in this order.
        self.plugins = []
        pargs = list(args.plugin_args or [])
        for i, path in enumerate(args.plugin or []):
            import importlib.util
            spec = importlib.util.spec_from_file_location(f"speaker_plugin_{i}", path)
            mod = importlib.util.module_from_spec(spec)
            sys.path.insert(0, os.path.dirname(os.path.abspath(path)))
            spec.loader.exec_module(mod)
            self.plugins.append(mod.create(self, pargs[i] if i < len(pargs) else ""))
            print(f"plugin loaded: {path}")

    @property
    def plugin(self):                                      # first plugin (older code)
        return self.plugins[0] if self.plugins else None

    def find_plugin(self, attr):
        """first plugin that has `attr` (e.g. the dashboard looks for the assistant)"""
        return next((p for p in self.plugins if hasattr(p, attr)), None)

    async def emit(self, hook, *a):
        for pl in self.plugins:
            fn = getattr(pl, hook, None)
            if fn is None: continue
            try:
                await fn(*a)
            except Exception as e:                         # one plugin must not kill the link
                print(f"plugin {hook} error: {e!r}")

    def local_ip(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80)); ip = s.getsockname()[0]; s.close(); return ip
        except OSError:
            return "127.0.0.1"

    async def on_client(self, reader, writer):
        await Device(self, reader, writer).run()

    def start_http(self):
        os.makedirs(self.args.fw_dir, exist_ok=True)
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=self.args.fw_dir)
        handler.log_message = lambda *a, **k: None
        httpd = http.server.ThreadingHTTPServer(("0.0.0.0", self.http_port), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        print(f"OTA files: ./{self.args.fw_dir}/ at http://{self.local_ip()}:{self.http_port}/")

    async def command(self, line):
        parts = line.strip().split()
        if not parts: return True
        c, a = parts[0].lower(), parts[1:]
        if c in ("quit", "exit"): return False
        if c == "help":
            print(HELP)
            for pl in self.plugins:
                if hasattr(pl, "help"): print(pl.help())
            return True
        for pl in self.plugins:
            if hasattr(pl, "command"):
                try:
                    if await pl.command(line.strip(), self.current): return True
                except Exception as e:
                    print("plugin error:", e); return True
        if c == "clock":                                 # multi-room clock sync status
            for n, d in self.devices.items():
                print(f"  {n}: offset {d.clock_offset_us} us  rtt {d.clock_rtt_us} us  "
                      f"sync {d.last_hb.get('sync')}")
            return True
        if c == "list":
            if not self.devices: print("no devices"); return True
            for n, d in self.devices.items():
                print(("* " if d is self.current else "  ") + f"{n}  fw {d.hello.get('fw')}  {d.peer[0]}")
            return True
        if c == "use":
            if a and a[0] in self.devices: self.current = self.devices[a[0]]; print("using", a[0])
            else: print("unknown device")
            return True
        if c == "verbose": self.verbose = (a[:1] == ["on"]); return True
        if c == "vad": self.show_vad = (a[:1] == ["on"]); return True
        d = self.current
        if d is None: print("no device selected"); return True
        try:
            if c == "status": await d.cmd("status")
            elif c == "info": print(json.dumps({"hello": d.hello, "heartbeat": d.last_hb}, indent=2))
            elif c == "vol": await d.cmd("volume", value=int(a[0]))
            elif c == "mic": await d.cmd("mic", value=(a[0] == "on"))
            elif c == "rate": await d.cmd("rate", value=int(a[0]))
            elif c == "beep": await d.cmd("beep")
            elif c == "flush": await d.cmd("spk_flush")
            elif c == "echo": d.echo = (a[:1] == ["on"]); print("echo", "on" if d.echo else "off")
            elif c == "name": await d.cmd("name", value=a[0])
            elif c == "wifi": await d.cmd("wifi", **{"ssid": a[0], "pass": a[1] if len(a) > 1 else ""})
            elif c == "server": await d.cmd("server", host=a[0], port=int(a[1]))
            elif c == "reboot": await d.cmd("reboot")
            elif c == "dsp": await d.cmd("dsp", **{a[0]: a[1] == "on"})
            elif c == "calibrate": await d.cmd("calibrate")
            elif c == "micmode": await d.cmd("mic_mode", value=a[0])
            elif c == "wakecfg":                        # wakecfg on|off [threshold]
                kw = {"on": a[0] == "on"} if a and a[0] in ("on", "off") else {}
                if len(a) > 1: kw["threshold"] = float(a[1])
                await d.cmd("wake", **kw)
            elif c == "gate": await d.cmd("mic_gate", value=a[0] == "open")
            elif c == "json": await d.send(MSG_CMD, " ".join(a).encode())
            elif c == "ota":
                target = a[0]
                url = target if "://" in target else f"http://{self.local_ip()}:{self.http_port}/{os.path.basename(target)}"
                if "://" not in target and not os.path.exists(os.path.join(self.args.fw_dir, os.path.basename(target))):
                    print(f"put the .bin into ./{self.args.fw_dir}/ first"); return True
                await d.cmd("ota", url=url); print("OTA url:", url)
            elif c == "play":
                rate, pcm = load_wav_s16_mono(a[0])
                dev_rate = d.last_hb.get("spk_rate", d.hello.get("spk_rate", 16000))
                if rate != dev_rate:
                    if rate in SPK_RATES:
                        await d.cmd("rate", value=rate); dev_rate = rate
                        await asyncio.sleep(0.2)
                    else:
                        pcm = resample_linear(pcm, rate, dev_rate)
                secs = len(pcm) / 2 / dev_rate
                print(f"playing {a[0]}: {secs:.1f} s @ {dev_rate} Hz")
                asyncio.ensure_future(d.play_pcm(pcm))   # paced by TCP backpressure
            else:
                print("unknown command, type help")
        except (IndexError, ValueError) as e:
            print("bad arguments:", e)
        except (OSError, wave.Error) as e:
            print("error:", e)
        return True

    async def cli(self):
        loop = asyncio.get_running_loop()
        if self.args.no_cli:                               # service mode (systemd): no stdin
            await asyncio.Event().wait()
        while True:
            line = await loop.run_in_executor(None, sys.stdin.readline)
            if not line: break                              # EOF
            if not await self.command(line): break

    async def main(self):
        srv = await asyncio.start_server(self.on_client, "0.0.0.0", self.args.port)
        self.start_http()
        print(f"device link: tcp {self.local_ip()}:{self.args.port}   (type `help`)")
        async with srv:
            await self.cli()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=5050)
    p.add_argument("--http-port", type=int, default=8000)
    p.add_argument("--fw-dir", default="firmware")
    p.add_argument("--rec-dir", default="recordings")
    p.add_argument("--no-record", action="store_true")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--plugin", action="append", help="python file with create(server, args); repeat for more "
                   "(e.g. 04 assistant.py, then 06 dashboard.py)")
    p.add_argument("--plugin-args", action="append", help="argument string for the plugin at the same position")
    p.add_argument("--no-cli", action="store_true", help="no stdin commands (run as a service)")
    try:
        asyncio.run(Server(p.parse_args()).main())
    except KeyboardInterrupt:
        pass
