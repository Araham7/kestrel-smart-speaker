#!/usr/bin/env python3
"""Layer-6 test: real server + assistant + brain + dashboard, two simulated ESP32s, a real browser.

  1. REST API: auth (401 without token), path traversal blocked, state, commands, schedule,
     home devices, memory, music, ask
  2. Browser (headless Chrome, phone-sized): the app loads, shows both speakers, and the
     buttons really reach the speakers (volume command arrives at the fake ESP32, a timer
     appears in the brain, "All rooms (synced)" sends timestamped audio to both)
  3. screenshots -> docs/*.png (used in the README)
"""
import asyncio, json, os, shutil, sys, tempfile, time, urllib.request, urllib.error, wave
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "02_firmware_drivers", "tools"))
from fake_sync_device import FakeSyncDevice     # noqa: E402

SERVER = os.path.join(ROOT, "02_firmware_drivers", "tools", "speaker_server.py")
ASSIST = os.path.join(ROOT, "04_speech_engines", "assistant.py")
DASH = os.path.join(HERE, "..", "dashboard.py")
PORT, WEB, TOKEN = 5300, 8095, "test-token-123"
BASE = f"http://127.0.0.1:{WEB}"
# committed screenshots are only replaced with KESTREL_UPDATE_DOCS=1 (else: tests/screenshots/, gitignored)
DOCS = os.path.join(HERE, "..", "docs") if os.environ.get("KESTREL_UPDATE_DOCS") else os.path.join(HERE, "screenshots")
os.makedirs(DOCS, exist_ok=True)
RESULTS = []


def check(name, ok, info=""):
    RESULTS.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"   [{info}]"))


def http(method, path, body=None, token=TOKEN, raw=None):
    data = json.dumps(body).encode() if body is not None else raw
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if token: req.add_header("Authorization", "Bearer " + token)
    if body is not None: req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}") if "json" in r.headers.get("Content-Type", "") else r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


async def main():
    tmp = tempfile.mkdtemp()
    music = os.path.join(tmp, "music", "Test Artist"); os.makedirs(music)
    for name, f in (("Morning Tone", 440), ("Evening Tone", 330)):
        t = np.arange(16000 * 20) / 16000
        with wave.open(os.path.join(music, name + ".wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
            w.writeframes((0.3 * np.sin(2 * np.pi * f * t) * 32767).astype("<i2").tobytes())
    cfg = os.path.join(tmp, "brain.json")
    json.dump({"data_dir": os.path.join(tmp, "data"), "mqtt": None, "music_dir": os.path.join(tmp, "music")}, open(cfg, "w"))
    srv = await asyncio.create_subprocess_exec(
        sys.executable, SERVER, "--port", str(PORT), "--http-port", str(PORT + 1), "--no-record", "--no-cli",
        "--fw-dir", os.path.join(tmp, "fw"),
        "--plugin", ASSIST, "--plugin-args", f"--wake none --asr 'mock:x' --tts espeak --brain ai --brain-config {cfg} "
                                              f"--log-dir {os.path.join(tmp, 'logs')}",
        "--plugin", DASH, "--plugin-args", f"--port {WEB} --token {TOKEN}",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    await asyncio.sleep(3.0)
    kitchen = FakeSyncDevice("kitchen", offset_s=12.0, drift_ppm=20, seed=3)
    bedroom = FakeSyncDevice("bedroom", offset_s=-7.0, drift_ppm=-15, seed=4)
    devs = asyncio.ensure_future(asyncio.gather(kitchen.run("127.0.0.1", PORT, None, 70),
                                                bedroom.run("127.0.0.1", PORT, None, 70)))
    await asyncio.sleep(2.5)
    loop = asyncio.get_running_loop()
    H = lambda *a, **k: loop.run_in_executor(None, lambda: http(*a, **k))

    # ---------------- 1. API
    code, _ = await H("GET", "/api/state", token=None)
    check("API without token -> 401", code == 401, code)
    code, _ = await H("GET", "/api/state", token="wrong")
    check("API with wrong token -> 401", code == 401, code)
    code, _ = await H("GET", "/../../../etc/passwd", token=None)
    check("path traversal blocked", code == 404, code)
    code, page = await H("GET", "/", token=None)
    check("app page served", code == 200 and b"Kestrel" in page, code)
    code, st = await H("GET", "/api/state")
    names = sorted(d["name"] for d in st.get("devices", []))
    check("state lists both speakers", names == ["bedroom", "kitchen"], names)
    check("clock sync shown", all(d["clock"]["offset_us"] is not None for d in st["devices"]), st["devices"][0]["clock"])
    code, _ = await H("POST", "/api/devices/kitchen/cmd", {"cmd": "volume", "value": 35})
    await asyncio.sleep(0.3)
    check("volume command reaches the ESP32", any(c.get("cmd") == "volume" and c.get("value") == 35 for c in kitchen.cmds),
          kitchen.cmds[-3:])
    code, j = await H("POST", "/api/devices/kitchen/cmd", {"cmd": "ota", "url": "http://evil/x.bin"})
    check("non-whitelisted command refused", code == 400, code)
    code, j = await H("POST", "/api/devices/kitchen/ota", raw=b"\0" * 5000)
    check("OTA upload needs a .bin name", code == 400, code)
    req = urllib.request.Request(BASE + "/api/devices/kitchen/ota", data=b"\xe9" + b"\0" * 5000, method="POST",
                                 headers={"Authorization": "Bearer " + TOKEN, "X-Filename": "fw_v2.bin",
                                          "Content-Type": "application/octet-stream"})
    r = await loop.run_in_executor(None, lambda: json.loads(urllib.request.urlopen(req).read()))
    await asyncio.sleep(0.3)
    check("OTA upload saved + ota command sent", r.get("ok") and any(c.get("cmd") == "ota" and c["url"].endswith("/fw_v2.bin")
                                                                    for c in kitchen.cmds), r)
    code, j = await H("POST", "/api/schedule", {"kind": "timer", "seconds": 600, "label": "chai", "device": "kitchen"})
    code, j2 = await H("POST", "/api/schedule", {"kind": "alarm", "time": "06:30", "daily": True, "device": "bedroom"})
    code, b = await H("GET", "/api/brain")
    kinds = sorted(i["kind"] for i in b["schedule"])
    check("timer + daily alarm added", kinds == ["alarm", "timer"] and any(i.get("daily") for i in b["schedule"]), kinds)
    code, j = await H("DELETE", f"/api/schedule/{j['item']['id']}")
    code, b = await H("GET", "/api/brain")
    check("timer deleted", [i["kind"] for i in b["schedule"]] == ["alarm"], b["schedule"])
    code, j = await H("POST", "/api/home", {"device": "light", "state": "on"})
    check("home device switched (no MQTT: remembered)", j.get("ok") and "light on" in j.get("reply", ""), j)
    code, j = await H("POST", "/api/memory", {"name": "Araham", "fact": "car ki chabi drawer mein hai"})
    code, b = await H("GET", "/api/brain")
    check("memory: name + fact", b["memory"]["name"] == "Araham" and b["memory"]["facts"] == ["car ki chabi drawer mein hai"], b["memory"])
    code, j = await H("POST", "/api/ask", {"text": "car ki chabi kahan hai", "device": "kitchen"})
    check("ask -> brain answers from memory", "drawer" in j.get("reply", ""), j)
    code, j = await H("POST", "/api/ask", {"text": "kya time hua hai", "device": "kitchen"})
    check("ask -> time", j.get("intent") == "time", j)

    # ---------------- 2. browser
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        br = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox", "--disable-background-networking", "--disable-sync",
                                                                                  "--no-first-run", "--disable-component-update"])
        page = await br.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{BASE}/?token={TOKEN}")
        await page.wait_for_selector(".card[data-dev=kitchen]", timeout=8000)
        await page.wait_for_selector("#live.on", timeout=8000)
        check("app shows both speaker cards", await page.locator(".card[data-dev]").count() == 2)
        check("token removed from the address bar", "token" not in page.url, page.url)
        await page.screenshot(path=os.path.join(DOCS, "speakers.png"))
        # volume slider -> device
        kitchen.cmds.clear()
        await page.locator(".card[data-dev=kitchen] input[type=range]").evaluate(
            "e => { e.value = 72; e.dispatchEvent(new Event('change', {bubbles: true})) }")
        await asyncio.sleep(0.6)
        check("UI volume slider -> ESP32 gets volume 72", any(c.get("cmd") == "volume" and c.get("value") == 72 for c in kitchen.cmds),
              kitchen.cmds)
        # alarms tab: add a 3 min timer
        await page.click("nav button[data-go=alarms]")
        await page.fill("#kMin", "3"); await page.fill("#kText", "pasta")
        await page.click("#kAdd"); await asyncio.sleep(0.8)
        code, b = await H("GET", "/api/brain")
        check("UI adds a timer in the brain", any(i["kind"] == "timer" and i.get("label") == "pasta" for i in b["schedule"]), b["schedule"])
        await page.wait_for_selector("#schedList li button[data-del]")
        await page.screenshot(path=os.path.join(DOCS, "alarms.png"))
        # home tab: toggle fan
        await page.click("nav button[data-go=home]")
        await page.wait_for_selector("[data-home=fan]")
        await page.click("[data-home=fan]"); await asyncio.sleep(0.8)
        code, b = await H("GET", "/api/brain")
        check("UI switch turns the fan on", next(d for d in b["devices"] if d["key"] == "fan")["state"] == "on", b["devices"])
        await page.screenshot(path=os.path.join(DOCS, "home.png"))
        # music tab: all rooms synced
        await page.click("nav button[data-go=music]")
        await page.wait_for_selector("#libList [data-song]")
        await page.select_option("#mDev", "*")
        await page.fill("#mQuery", "morning")
        c0k, c0b = kitchen.stats["chunks"], bedroom.stats["chunks"]
        await page.click("#mPlay"); await asyncio.sleep(3.0)
        check("UI 'All rooms (synced)': both ESP32s get timestamped audio",
              kitchen.stats["chunks"] > c0k + 10 and bedroom.stats["chunks"] > c0b + 10,
              (kitchen.stats, bedroom.stats))
        await page.wait_for_function("document.querySelector('#nowPlaying').textContent.includes('All rooms')", timeout=8000)
        await page.screenshot(path=os.path.join(DOCS, "music.png"))
        await page.click("#mStop"); await asyncio.sleep(1.0)
        code, b = await H("GET", "/api/brain")
        check("UI stop ends the group", b["music"]["group"] is None, b["music"]["group"])
        # memory + logs
        await page.click("nav button[data-go=memory]")
        await page.wait_for_selector("#factList [data-fact]")
        await page.screenshot(path=os.path.join(DOCS, "memory.png"))
        await page.click("nav button[data-go=logs]")
        await page.wait_for_function("document.querySelector('#logs').textContent.length > 50", timeout=8000)
        check("live server log streams into the app", "dashboard" in await page.text_content("#logs"))
        await page.screenshot(path=os.path.join(DOCS, "logs.png"))
        # ask box from the UI
        await page.fill("#askText", "kya time hua hai"); await page.click("#askBtn")
        await page.wait_for_function("document.querySelector('#toast').textContent.includes('hue hain')", timeout=8000)
        check("UI ask box gets the brain's reply", True)
        # login screen with a bad token
        p2 = await br.new_page(viewport={"width": 390, "height": 844})
        await p2.goto(f"{BASE}/?token=bad"); await p2.wait_for_selector("#login:not(.hide)", timeout=5000)
        check("bad token -> login screen", True)
        check("no JavaScript errors", not errors, errors)
        await br.close()

    devs.cancel()
    try: await devs
    except asyncio.CancelledError: pass
    srv.kill(); await srv.wait()
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed")
    return all(RESULTS)

if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
