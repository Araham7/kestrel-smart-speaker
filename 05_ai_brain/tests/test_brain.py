#!/usr/bin/env python3
"""Layer-5 tests, no hardware and no internet:
  1. NLU on 40+ Hinglish / Hindi / English sentences
  2. devices -> a FAKE MQTT broker (checks the real MQTT bytes)
  3. timer fires and is spoken; alarm/reminder saved and survive a restart
  4. memory: name, facts, recall
  5. weather with a canned Open-Meteo answer
  6. music: real files decoded by ffmpeg, pause/resume around a turn, stop
  7. LLM: a FAKE OpenAI-compatible server that asks for a tool call -> tool runs -> final answer
  8. device feedback: state topics (confirmed / already on / no answer / "light on hai kya?")
  9. multi-room: "kitchen wale speaker par gaana chalao", "sab jagah bolo ki ...", ducking io
 10. LLM streaming (SSE): first sentence arrives before the answer is finished
"""
import asyncio, datetime as dt, http.server, json, os, shutil, struct, subprocess, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from brain import Brain, load_config               # noqa: E402
from brain.nlu import parse                        # noqa: E402
from brain.core import DEFAULT_DEVICES             # noqa: E402
from brain import mqtt as M                        # noqa: E402

PASS = []
def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (f"   [{info}]" if info and not cond else ""))
    PASS.append(bool(cond))

# ------------------------------------------------------------------ 1. NLU
NOW = dt.datetime(2026, 12, 20, 9, 10)
CASES = [
    ("light on karo", "device", {"state": "on"}), ("बत्ती जला दो", "device", {"state": "on"}),
    ("लाइट बंद करो", "device", {"state": "off"}), ("pankha chalao", "device", {"state": "on"}),
    ("fan off", "device", {"state": "off"}), ("sab band kar do", "device", {"state": "off"}),
    ("5 minute ka timer laga do", "timer_set", {"seconds": 300}), ("पांच मिनट का टाइमर लगाओ", "timer_set", {"seconds": 300}),
    ("set a timer for 30 seconds", "timer_set", {"seconds": 30}), ("dedh ghante ka timer", "timer_set", {"seconds": 5400}),
    ("timer kitna bacha hai", "timer_query", {}), ("timer cancel karo", "timer_cancel", {}),
    ("subah 6 baje ka alarm lagao", "alarm_set", {"hour": 6}), ("कल सुबह साढ़े छह बजे अलार्म लगाओ", "alarm_set", {"hour": 6, "minute": 30}),
    ("roz subah 7 baje alarm", "alarm_set", {"daily": True}), ("alarm hatao", "alarm_cancel", {}),
    ("kaun kaun se alarm lage hain", "alarm_list", {}),
    ("10 minute baad yaad dilana ki doodh lena hai", "reminder_set", {"text": "doodh lena hai"}),
    ("shaam 7 baje yaad dilana ki mummy ko call karna hai", "reminder_set", {"hour": 19}),
    ("remind me in 2 minutes to check the oven", "reminder_set", {"text": "check the oven"}),
    ("yaad rakhna ki chabi drawer mein hai", "remember", {}), ("mera naam Araham hai", "name_set", {"name": "Araham"}),
    ("mera naam kya hai", "name_query", {}), ("sab bhool jao", "forget", {}),
    ("kya time hua hai", "time", {}), ("अभी कितने बजे हैं", "time", {}), ("aaj kya date hai", "date", {}),
    ("aaj mausam kaisa hai", "weather", {"day": 0}), ("kal barish hogi kya", "weather", {"day": 1}),
    ("Delhi ka mausam batao", "weather", {"city": "delhi"}),
    ("koi gaana chalao", "music_play", {}), ("arijit singh ka gaana bajao", "music_play", {"query": "arijit singh"}),
    ("play kesariya", "music_play", {"query": "kesariya"}), ("gaana band karo", "music_stop", {}),
    ("awaaz badhao", "volume", {"change": 15}), ("volume 40", "volume", {"level": 40}), ("आवाज़ कम करो", "volume", {"change": -15}),
    ("ruko", "stop", {}), ("bas", "stop", {}), ("tum kya kar sakte ho", "help", {}), ("namaste", "hello", {}),
    ("shukriya", "thanks", {}), ("what is quantum computing", None, {}), ("ek joke sunao", None, {}),
]
ok = 0
for text, name, want in CASES:
    it = parse(text, DEFAULT_DEVICES, NOW, {})
    good = (it is None and name is None) or (it is not None and it.name == name)
    if good and it:
        for k, v in want.items():
            if k in ("hour", "minute"): good &= getattr(it.slots.get("when"), k, None) == v
            else: good &= it.slots.get(k) == v or (isinstance(v, (int, float)) and it.slots.get(k) == float(v))
    if not good: print("   NLU miss:", text, "->", it)
    ok += good
check(f"NLU {ok}/{len(CASES)}", ok == len(CASES))


# ------------------------------------------------------------------ fakes
class FakeIO:
    def __init__(self): self.said, self.pcm, self.flushes, self.vol = [], 0, 0, 50
    async def say(self, d, t): self.said.append(t)
    async def send_pcm(self, d, p): self.pcm += len(p); await asyncio.sleep(len(p) / 2 / 16000 / 20)  # 20x real time
    async def flush(self, d): self.flushes += 1
    async def set_volume(self, d, v): self.vol = v
    def get_volume(self, d): return self.vol
    def spk_rate(self, d): return 16000


class MixerIO(FakeIO):
    """like the Layer-4 assistant with its mixer: ducking, voice channel, several speakers"""
    def __init__(self, names):
        super().__init__(); self.names = names; self.ducked = {}; self.voice = []; self.music_to = {}
        self.said_on = []
    def devices(self): return list(self.names)
    def duck(self, d, on): self.ducked[d] = on
    async def play_voice(self, d, p): self.voice.append(d); return True
    async def say(self, d, t): self.said_on.append((d, t))
    async def send_pcm(self, d, p): self.music_to[d] = self.music_to.get(d, 0) + len(p); await asyncio.sleep(0.003)


class FakeBroker:
    """accepts MQTT clients, answers CONNACK/SUBACK/PINGRESP, records PUBLISH.
    Devices in `echo` behave like real smart plugs: a command on <x>/set is answered on <x>/state."""
    def __init__(self, echo=()):
        self.published, self.connect_body, self.echo, self.subs = [], None, set(echo), []
    async def start(self):
        self.srv = await asyncio.start_server(self._client, "127.0.0.1", 0)
        return self.srv.sockets[0].getsockname()[1]
    async def _client(self, r, w):
        try:
            while True:
                t, flags, body = await M.read_packet(r)
                if t == M.CONNECT: self.connect_body = body; w.write(bytes([0x20, 2, 0, 0]))
                elif t == M.PUBLISH:
                    n = struct.unpack("!H", body[:2])[0]
                    topic, payload = body[2:2 + n].decode(), body[2 + n:]
                    self.published.append((topic, payload.decode(), bool(flags & 1)))
                    st = topic.replace("/set", "/state")
                    if topic in self.echo and st in self.subs:
                        await asyncio.sleep(0.1)                        # the plug switches, then reports
                        w.write(M.publish_packet(st, payload))
                elif t == M.SUBSCRIBE:
                    pid = body[:2]; n = struct.unpack("!H", body[2:4])[0]
                    self.subs.append(body[4:4 + n].decode())
                    w.write(bytes([0x90, 3]) + pid + b"\x00")
                elif t == M.PINGREQ: w.write(bytes([0xD0, 0]))
                await w.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass


WEATHER = {"current": {"temperature_2m": 18.4, "weather_code": 2},
           "daily": {"temperature_2m_min": [12.2, 11.0], "temperature_2m_max": [26.6, 25.1],
                     "precipitation_probability_max": [5, 40], "weather_code": [2, 61]}}
def fake_fetch(url):
    if "geocoding" in url: return {"results": [{"latitude": 23.5, "longitude": 87.3, "name": "Durgapur"}]}
    return WEATHER


class FakeLLM(http.server.BaseHTTPRequestHandler):
    """OpenAI-compatible: 1st call -> tool_call set_timer(120); 2nd call -> final text"""
    requests = []
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeLLM.requests.append(req)
        if req["messages"][-1]["role"] == "user":
            msg = {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function",
                   "function": {"name": "set_timer", "arguments": json.dumps({"seconds": 120, "label": "chai"})}}]}
        else:
            msg = {"role": "assistant", "content": "**Ho gaya**, chai ke liye 2 minute ka timer laga diya."}
        out = json.dumps({"choices": [{"message": msg}]}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    def log_message(self, *a): pass


class FakeLLMStream(FakeLLM):
    """same, but answers with Server-Sent Events like llama.cpp / OpenAI when stream=true"""
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeLLM.requests.append(req)
        assert req.get("stream") is True
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        def ev(delta):
            self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": delta}]}).encode() + b"\n\n"); self.wfile.flush()
        if req["messages"][-1]["role"] == "user":          # round 1: tool call, arguments in pieces
            ev({"tool_calls": [{"index": 0, "id": "c9", "function": {"name": "set_timer", "arguments": ""}}]})
            for piece in ('{"seconds"', ': 60, "label"', ': "anda"}'):
                ev({"tool_calls": [{"index": 0, "function": {"arguments": piece}}]})
        else:                                              # round 2: text, slowly
            for piece in ("Theek hai, anda ubalne ", "ke liye 1 minute ka timer laga diya. ", "Pani ", "mein namak ",
                          "daal dena, ", "chhilka asaani se utrega."):
                ev({"content": piece}); time.sleep(0.4)
        self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()


async def main():
    tmp = tempfile.mkdtemp()
    broker = FakeBroker(echo={"home/light/set"}); port = await broker.start()
    music = os.path.join(tmp, "music"); os.makedirs(os.path.join(music, "Arijit Singh"))
    for name in ("Arijit Singh/Kesariya.wav", "Lata/Lag_Jaa_Gale.wav"):
        os.makedirs(os.path.dirname(os.path.join(music, name)), exist_ok=True)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=440:d=60", "-ar", "22050",
                        os.path.join(music, name)], check=True)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeLLM)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    cfg = load_config(None)
    cfg.update(data_dir=os.path.join(tmp, "data"), music_dir=music,
               mqtt={"host": "127.0.0.1", "port": port, "client_id": "test-speaker"})
    for k in cfg["devices"]: cfg["devices"][k]["topic"] = f"home/{k}/set"
    io = FakeIO()
    b = Brain(cfg, io, weather_fetch=fake_fetch)
    await b.start()

    # 2. devices over MQTT
    r = await b.handle("light on karo", "kitchen")
    r2 = await b.handle("पंखा बंद करो", "kitchen")
    await asyncio.sleep(0.2)
    check("MQTT publish light ON + fan OFF", ("home/light/set", "ON", False) in broker.published and
          ("home/fan/set", "OFF", False) in broker.published, broker.published)
    check("MQTT CONNECT has client id", broker.connect_body and b"test-speaker" in broker.connect_body)
    check("device reply Hinglish / Hindi", "light on" in r.text and "पंखा बंद" in r2.text, (r.text, r2.text))

    # 3. timer fires and is spoken
    r = await b.handle("2 second ka timer laga do", "kitchen")
    check("timer reply", "2 second" in r.text, r.text)
    await asyncio.sleep(3.0)
    check("timer fired + spoken + rang", any("Timer khatam" in t for t in io.said) and io.pcm > 0, io.said)
    b.stop_ring("kitchen")
    r = await b.handle("kal subah 6 baje alarm lagao", "kitchen")
    r3 = await b.handle("shaam 7 baje yaad dilana ki dawai leni hai", "kitchen")
    b2 = Brain(cfg, FakeIO(), weather_fetch=fake_fetch)            # "restart"
    kinds = sorted(i["kind"] for i in b2.sched.list())
    check("alarm + reminder saved and loaded after restart", kinds == ["alarm", "reminder"], kinds)
    r = await b.handle("alarm hatao", "kitchen")
    check("alarm cancelled", "1 alarm" in r.text, r.text)

    # 4. memory
    await b.handle("mera naam Araham hai", "kitchen")
    await b.handle("yaad rakhna ki car ki chabi drawer mein hai", "kitchen")
    r = await b.handle("mera naam kya hai", "kitchen")
    r2 = await b.handle("car ki chabi kahan hai", "kitchen")
    check("name remembered", "Araham" in r.text, r.text)
    check("fact recalled", "drawer" in r2.text, r2.text)

    # 5. weather
    r = await b.handle("aaj mausam kaisa hai", "kitchen")
    r2 = await b.handle("kal barish hogi kya", "kitchen")
    check("weather today", "18 degree" in r.text and "Durgapur" in r.text, r.text)
    check("weather tomorrow", "40 percent" in r2.text and "halki baarish" in r2.text, r2.text)

    # 6. music
    r = await b.handle("kesariya gaana chalao", "kitchen")
    check("music found", "Kesariya" in r.text, r.text)
    await b.resume_audio("kitchen", r)                 # assistant does this after speaking the reply
    p0 = io.pcm; await asyncio.sleep(0.5)
    check("music streaming (ffmpeg -> pcm)", io.pcm > p0, io.pcm - p0)
    await b.pause_audio("kitchen")                     # wake word
    pos = b.players["kitchen"].pos_s; p1 = io.pcm; await asyncio.sleep(0.3)
    check("paused while listening", io.pcm == p1 and b.players["kitchen"].paused)
    await b.resume_audio("kitchen")
    await asyncio.sleep(0.3)
    check("resumed after the turn", io.pcm > p1 and b.players["kitchen"].pos_s >= pos)
    r = await b.handle("gaana band karo", "kitchen")
    check("music stopped", not b.music_playing("kitchen") and r.keep_music_paused)
    r = await b.handle("volume 30", "kitchen")
    check("volume", io.vol == 30, io.vol)

    # 7. LLM with tool call
    cfg2 = dict(cfg, llm={"enabled": True, "stream": False, "base_url": f"http://127.0.0.1:{httpd.server_address[1]}/v1", "model": "fake"},
                data_dir=os.path.join(tmp, "data2"), mqtt=None)
    bl = Brain(cfg2, FakeIO(), weather_fetch=fake_fetch); await bl.start()
    r = await bl.handle("chai bana raha hoon, do minute baad bata dena", "kitchen")
    t = bl.sched.list("timer")
    check("LLM tool call -> timer set", len(t) == 1 and t[0]["seconds"] == 120, t)
    check("LLM final answer cleaned (no markdown)", r.text.startswith("Ho gaya") and r.intent == "llm", r.text)
    req = FakeLLM.requests[0]
    check("LLM request has tools + system prompt", any(x["function"]["name"] == "control_device" for x in req["tools"])
          and req["messages"][0]["role"] == "system" and "Araham" not in req["messages"][0]["content"])
    bl.cfg["llm"]["base_url"] = "http://127.0.0.1:9/v1"; bl.llm.base = "http://127.0.0.1:9/v1"
    r = await bl.handle("ek joke sunao", "kitchen")
    check("LLM down -> polite fallback", r.intent == "llm_error", r.text)

    # 8. device feedback (light has a state topic and answers; fan has one but stays silent)
    cfg3 = dict(cfg, data_dir=os.path.join(tmp, "data3"), confirm_s=0.6,
                devices={k: dict(v, state_topic=f"home/{k}/state") for k, v in cfg["devices"].items()})
    bf = Brain(cfg3, FakeIO(), weather_fetch=fake_fetch); await bf.start()
    await asyncio.sleep(0.3)
    r = await bf.handle("light on karo", "kitchen")
    check("feedback: confirmed by the device", r.text.startswith("Theek hai, light on") and not r.data["unconfirmed"], r)
    r = await bf.handle("light on karo", "kitchen")
    check("feedback: 'pehle se on hai' (nothing sent)", "pehle se on" in r.text, r.text)
    r = await bf.handle("light on hai kya", "kitchen")
    check("feedback: query answered from device state", "abhi on hai" in r.text, r.text)
    r = await bf.handle("pankha chalao", "kitchen")
    check("feedback: no answer -> 'jawab nahi diya'", "jawab nahi diya" in r.text, r.text)
    r = await bf.handle("kya pankha chal raha hai", "kitchen")
    check("feedback: unconfirmed state is reported as such", "confirm nahi" in r.text, r.text)
    await bf.stop()

    # 9. multi-room + ducking io
    mio = MixerIO(["bedroom", "kitchen"])
    cfg4 = dict(cfg, data_dir=os.path.join(tmp, "data4"), mqtt=None,
                speakers={"kitchen": {"names": ["kitchen", "rasoi", "रसोई"]}, "bedroom": {"names": ["bedroom", "बेडरूम"]}})
    bm = Brain(cfg4, mio, weather_fetch=fake_fetch); await bm.start()
    r = await bm.handle("kitchen wale speaker par kesariya gaana chalao", "bedroom")
    await asyncio.sleep(0.3)
    check("multi-room: music goes to kitchen, asked in bedroom", mio.music_to.get("kitchen", 0) > 0 and
          not mio.music_to.get("bedroom") and r.text.startswith("Kitchen mein"), (r.text, mio.music_to))
    await bm.pause_audio("kitchen")
    check("ducking io: music keeps playing (ducked, not paused)", mio.ducked.get("kitchen") is True and
          bm.players["kitchen"].playing)
    await bm.resume_audio("kitchen")
    r = await bm.handle("रसोई वाले स्पीकर पर गाना बंद करो", "bedroom")
    check("multi-room: Hindi 'रसोई वाले स्पीकर' stops kitchen music", not bm.music_playing("kitchen"), r)
    r = await bm.handle("sab jagah bolo ki khana tayyar hai", "bedroom")
    await asyncio.sleep(0.2)
    check("announce: other rooms get chime + message", ("kitchen", "Announcement: khana tayyar hai.") in mio.said_on
          and "kitchen" in mio.voice and not any(d == "bedroom" for d, _ in mio.said_on), mio.said_on)
    r = await bm.handle("bedroom mein 1 minute ka timer lagao", "kitchen")
    check("multi-room: timer belongs to bedroom", bm.sched.list("timer")[0]["device"] == "bedroom", bm.sched.list())
    await bm.stop()

    # 10. LLM streaming
    httpd2 = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeLLMStream)
    threading.Thread(target=httpd2.serve_forever, daemon=True).start()
    cfg5 = dict(cfg, data_dir=os.path.join(tmp, "data5"), mqtt=None,
                llm={"enabled": True, "stream": True, "base_url": f"http://127.0.0.1:{httpd2.server_address[1]}/v1"})
    bs = Brain(cfg5, FakeIO(), weather_fetch=fake_fetch); await bs.start()
    t0 = time.time()
    r = await bs.handle("anda ubal raha hoon", "kitchen")
    t_ret = time.time() - t0
    sents, times = [], []
    async for x in r.stream:
        sents.append(x); times.append(time.time() - t0)
    t = bs.sched.list("timer")
    check("stream: tool call assembled from pieces -> 60 s timer", len(t) == 1 and t[0]["seconds"] == 60, t)
    check("stream: handle() returns at once", t_ret < 0.2, t_ret)
    check("stream: first sentence long before the end", len(sents) >= 2 and times[0] < times[-1] - 1.0,
          list(zip(sents, [round(x, 2) for x in times])))
    check("stream: whole answer kept in memory", "chhilka" in bs.memory.turns("kitchen")[-1]["content"])
    print("   first sentence at %.2fs, last at %.2fs: %s" % (times[0], times[-1], sents))
    await bs.stop(); httpd2.shutdown()

    await b.stop(); await bl.stop(); httpd.shutdown(); shutil.rmtree(tmp)
    print(f"\n{sum(PASS)}/{len(PASS)} passed")
    return all(PASS)

sys.exit(0 if asyncio.run(main()) else 1)
