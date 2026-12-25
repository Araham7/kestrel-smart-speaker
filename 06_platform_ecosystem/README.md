# 06_platform_ecosystem: Phone app, Wi-Fi setup, multi-room sync

Kestrel ka **Layer 6**. Ab tak sab kuch NUC ke terminal se chalta tha. Is layer ke baad:

1. **Naya speaker phone se setup hota hai**: koi app ya USB cable nahi chahiye.
2. **Phone app (PWA)** se saare speakers, alarms, smart-home devices, gaane aur memory control hote hain.
3. **Multi-room sync**: "sab speakers par gaana chalao" bolo, to har kamre mein same gaana same pal mein bajta hai.

```mermaid
flowchart LR
    PHONE["Phone: Kestrel app (PWA)"] -->|"HTTP + token"| DASH["dashboard.py<br/>REST API + live events (SSE)"]
    subgraph NUC["NUC: speaker_server.py"]
        DASH --> AS["04 assistant + mixers"]
        DASH --> BR["05 brain: timers, MQTT, music, memory"]
        AS --> LINK["TCP 5050 link + clock sync"]
    end
    LINK <-->|"audio + SPK_SYNC + TIME"| E1["ESP32 kitchen"]
    LINK <-->|"audio + SPK_SYNC + TIME"| E2["ESP32 bedroom"]
    PHONE -.->|"first time only: Wi-Fi Kestrel-Setup-XXXX"| E3["new ESP32 (setup portal)"]
```

---

## 0. Seedhi baat: kya bana, kya test hua

| Cheez | Status | Kaise check kiya |
|---|---|---|
| Wi-Fi setup portal (ESP32 par) | ✅ Build | ESP-IDF v5.2.2, 0 warnings. **Asli phone + board par test nahi hua** |
| Multi-room sync (firmware + server) | ✅ Simulated | 2 nakli ESP32 (alag clock, ±40 ppm crystal, ek kamra 70 ms door): **max farq 1.5 ms**. Bina sync: **83 ms** |
| Phone app + REST API | ✅ Tested | Asli Chrome (phone size) se har tab chala ke: **27/27 checks pass** |
| Native Android/iOS app | ❌ Nahi banaya | PWA banaya hai: "Add to Home screen" karke app jaisa khulta hai. Wajah section 3.4 mein |
| Asli hardware par | ⏳ Baaki | Sab nakli devices par chala hai |

```bash
python3 06_platform_ecosystem/tests/test_dashboard.py     # 27 checks, real headless Chrome
python3 04_speech_engines/tests/e2e_sync_test.py          # multi-room sync, with vs without
```

---

## 1. Folder

```
06_platform_ecosystem/
├── dashboard.py          ← speaker_server ka plugin: HTTP server, REST API, SSE, token auth
├── web/
│   ├── index.html        ← poora app (HTML + CSS + JS, bina framework, bina build step)
│   ├── manifest.webmanifest, sw.js, icon.svg   ← PWA: install + offline shell
├── kestrel.service       ← systemd: NUC boot hote hi sab chalu
├── tests/test_dashboard.py
└── docs/*.png            ← test ke screenshots
```
Firmware ka hissa `02_firmware_drivers/network/main/prov.c` (setup portal) aur `link.c` (sync) mein hai. Server ka hissa `speaker_server.py` (clock sync) aur `04_speech_engines/engines/mixer.py` (shared timeline) mein.

---

## 2. Chalana

```bash
cd 02_firmware_drivers/tools
python3 speaker_server.py \
  --plugin ../../04_speech_engines/assistant.py --plugin-args "--wake hey_jarvis --asr whisper:small --tts espeak --brain ai --brain-config ~/.smart_speaker.json" \
  --plugin ../../06_platform_ecosystem/dashboard.py --plugin-args "--port 8080"
# console mein:  [dashboard] http://192.168.1.50:8080/?token=Xy3...
```
- Phone par wo link kholo, phir Chrome menu → **Add to Home screen**. Ab "Kestrel" ek app jaisa icon hai.
- Token ek baar link se aata hai; app use phone mein save kar leta hai aur address bar se hata deta hai.
- Hamesha ke liye: `kestrel.service` (systemd). `--no-cli` se server bina terminal ke chalta hai. Token `KESTREL_TOKEN` env se fixed rakho, warna har restart par naya banega.
- `--plugin` ab kai baar de sakte ho. Har plugin ke saath uska apna `--plugin-args`.

---

## 3. Phone app

| Tab | Kya hai |
|---|---|
| **Speakers** | har ESP32: online, Wi-Fi signal, heap, DSP (ERLE), wake peak, sync error, clock RTT. Volume slider, mic mode (privacy: sirf wake ke baad), beep, "say", rename, Wi-Fi badlo, **firmware update (OTA upload)**, reboot |
| **Home** | MQTT devices ke switch. State asli device ka "reported" hai ya sirf "last sent", ye dikhata hai |
| **Alarms** | timer / alarm (daily) / reminder add karo, kis speaker par bajega chuno, delete |
| **Music** | library, search, kis speaker par chalana hai, ya **All rooms (synced)** |
| **Memory** | naam, yaad rakhi baatein, ek-ek delete, "sab bhool jao" |
| **Logs** | wake / ask / ack events + server ka live log |
| Upar ka box | typed command → wahi brain jo bolne par chalta hai ("light on karo") → jawab speaker par bhi bolta hai |

| Speakers | Alarms | Home | Music |
|---|---|---|---|
| ![](docs/speakers.png) | ![](docs/alarms.png) | ![](docs/home.png) | ![](docs/music.png) |

*(Ye screenshots test ne nakli ESP32s ke saath liye hain, isliye fw "fake-sync" aur uptime 0 dikh raha hai.)*

### 3.1 Live updates kaise aate hain
```mermaid
flowchart LR
    HB["ESP32 heartbeat / wake / ack"] --> SRV["speaker_server emit()"] --> D["dashboard plugin"]
    LOG["print() har line"] -->|"stdout tee"| D
    D -->|"SSE: event state / log / event<br/>(max har 0.5 s)"| APP["phone app EventSource"]
    APP -->|"fetch /api/... + Bearer token"| D
```
- **SSE (Server-Sent Events)**: ek lambi HTTP response jisme server `event: state\ndata: {...}` likhta rehta hai. WebSocket se simple hai, aur browser khud reconnect karta hai.
- 15 s par `: ping` comment bhejta hai, taaki phone ya router connection band na kare.
- Heartbeats burst mein aate hain, isliye state push max har 0.5 s.

### 3.2 REST API
Har `/api/*` call ko token chahiye: `Authorization: Bearer <token>` ya `?token=`.

| Method + path | Kaam |
|---|---|
| `GET /api/state` | speakers + assistant state + last events |
| `GET /api/events` | SSE stream |
| `POST /api/devices/<name>/cmd` `{cmd, ...}` | whitelist: volume, beep, spk_flush, mic, mic_mode, wake, mic_gate, name, rate, reboot, calibrate, dsp, status, wifi, server |
| `POST /api/devices/<name>/say` `{text}` | TTS speaker par |
| `POST /api/devices/<name>/ota` (body = `.bin`, header `X-Filename`) | file `firmware/` mein save + device ko OTA command |
| `POST /api/ask` `{text, device}` | brain se poochho |
| `GET /api/brain` | schedule, memory, MQTT devices, music library, kya baj raha hai |
| `POST /api/schedule` `{kind, seconds / time, daily, text, device}` · `DELETE /api/schedule/<id>` | timer / alarm / reminder |
| `POST /api/home` `{device, state}` | MQTT device |
| `POST /api/memory` `{name, fact}` · `DELETE /api/memory[/<i>]` | memory |
| `POST /api/music` `{query, speakers: [..] or "*"}` · `POST /api/music/stop` | gaane |

### 3.3 Security (kyunki ye page speaker ko reboot aur flash kar sakta hai)
- **Token zaroori**: random 12-byte (`secrets.token_urlsafe`), `compare_digest` se match (timing attack nahi).
- **Command whitelist**: API se `ota` URL seedha nahi bhej sakte. OTA sirf upload se, aur file ka pehla byte `0xE9` (ESP32 image magic) hona chahiye.
- **Path traversal**: static files sirf `web/` ke andar se (`/../../etc/passwd` → 404, test hai).
- **XSS**: app har device/song/fact ka text `esc()` se HTML-escape karta hai. Wi-Fi naam ya gaane ka naam bhi user input hai.
- Headers: `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.
- **LAN only rakho.** Router par port forward mat karna. Bahar se chahiye to VPN (WireGuard/Tailscale) use karo. HTTPS nahi hai (LAN par self-signed cert ka jhanjhat), ye ek known limit hai.

### 3.4 Native app kyun nahi, PWA kyun
- PWA = website jo "install" hoti hai: home screen icon, full screen, offline shell (`sw.js`).
- Ek hi code Android, iPhone aur laptop par chalta hai. Play Store / Xcode / signing ki zaroorat nahi.
- Kami: background push notifications aur Bluetooth setup nahi hote. Wi-Fi setup isliye ESP32 ke apne portal se kiya (section 4).

---

## 4. Wi-Fi setup portal (firmware: `prov.c`)

```mermaid
flowchart TD
    B(["ESP32 boot"]) --> Q{"Wi-Fi saved?<br/>(SSID khaali ya 'your-wifi')"}
    Q -->|nahi| P["Setup portal"]
    Q -->|haan| K{"BOOT button 3 s daba hai?"}
    K -->|haan| P
    K -->|nahi| C{"60 s mein Wi-Fi mila?"}
    C -->|haan| N(["normal speaker: link_start()"])
    C -->|"nahi: portal NAHI, wahi Wi-Fi try karta rehta hai"| C
    P --> AP["AP: Kestrel-Setup-XXXX (open)<br/>DNS: har naam → 192.168.4.1<br/>HTTP :80"]
    AP --> PH["phone join karta hai → 'sign in to network' page khud khulta hai"]
    PH --> F["form: Wi-Fi list (scan), password, NUC address, port, naam"]
    F -->|Save| S["NVS mein save → 1.5 s baad restart"] --> N
```

- **Captive portal** kaise: phone connect hote hi `connectivitycheck.gstatic.com` jaise URL check karta hai. Hamara chhota DNS server (UDP 53) har naam ka jawab `192.168.4.1` deta hai, aur HTTP server har anjaan URL ko `/` par redirect karta hai. Phone samajhta hai "login page hai" aur khud dikhata hai.
- **DNS reply** haath se banaya: query ka header + question wapas, flags `0x8180`, ek answer `C0 0C` (naam ka pointer), type A, TTL 60, IP 4 bytes.
- **APSTA mode**: AP chalta rehta hai aur saath mein STA se nearby networks scan hote hain (`/scan` JSON).
- **Router late boot / Wi-Fi outage**: bijli jaane ke baad router ESP32 se der se chalu hota hai. ESP32 saved Wi-Fi ko try karta rehta hai aur router aate hi jud jaata hai. Portal **apne aap nahi** khulta: pehle khulta tha, lekin tab outage ke waqt paas ka koi bhi banda khula setup Wi-Fi join karke speaker ko apne server par point kar sakta tha (aur OTA se apna firmware daal sakta tha). Wi-Fi ka naam/password badla → power-on par BOOT 3 s. Purana behaviour: `PROV_FALLBACK_PORTAL 1` in `prov.h`.
- RAM: portal ke saare buffers (page, scan list) `malloc` se aate hain, static nahi. Normal mode mein inki DRAM bachti hai (static wale version se 4.7 KB kam).
- Open AP kyun: ye sirf pehli setup ya BOOT button par khulta hai (physical access chahiye), 1-2 minute ke liye, aur fixed password bhi sabko pata hi hota. Wi-Fi password form se jaata hai, isliye setup apne ghar mein karo.

---

## 5. Multi-room sync

### 5.1 Problem
Do speaker "same" gaana bajayein lekin 30 ms se zyada aage-peeche hon, to echo jaisa lagta hai. 80+ ms par alag-alag gaane jaise. Farq ki wajah:
- **Network**: ek kamre ka Wi-Fi kamzor hai to audio der se pahunchta hai (test mein 70 ms).
- **Buffers**: har ESP32 ka apna buffer (DMA ring 250 ms + stream buffer).
- **Crystal drift**: har ESP32 ka 40 MHz crystal ±10–20 ppm alag hai. 20 ppm = 1.2 ms har minute, ghante mein 72 ms.

### 5.2 Hal: ek common clock + timestamp wala audio
```mermaid
flowchart TD
    subgraph CS["1. Clock sync (har 2 s, shuru mein 8 baar)"]
        P1["NUC: TIME bhejo (t0 = server us)"] --> P2["ESP32: turant TIME wapas (t0, t_dev)"]
        P2 --> P3["NUC: rtt = t1 - t0<br/>offset = t_dev - (t0 + rtt/2)"]
        P3 --> P4["last 24 mein se 4 sabse kam RTT wale ka median"]
    end
    subgraph PL["2. Audio"]
        A1["NUC mixer: chunk k ka time T = T0 + k × 50 ms"] --> A2["SPK_SYNC: play_at = T + offset, PCM"]
        A2 --> A3{"ESP32: err = play_at - jab ye sample bajta"}
        A3 -->|"> +20 ms"| A4["pehle silence daalo"]
        A3 -->|"< -20 ms"| A5["shuru ke samples phenko"]
        A3 -->|"1-20 ms (drift)"| A6["har 400 mein 1 sample kam / zyada"]
        A3 -->|"< 1 ms"| A7["seedha bajao"]
    end
    P4 --> A2
```
1. **Clock sync (Cristian's algorithm)**: server apna time bhejta hai, ESP32 apna time jodke turant lautata hai. Round trip ka aadha one-way maan ke `offset` nikalta hai. Wi-Fi jitter ki wajah se sirf **sabse kam RTT wale** pings par bharosa (unme queueing sabse kam thi). Har 2 s naya ping, isliye crystal drift bhi track hota rehta hai.
2. **Shared timeline (mixer `anchor`)**: "sab speakers par gaana" par brain ek hi `Player` banata hai jo **same PCM** har speaker ke mixer ko deta hai. Har mixer ka timeline same `T0` (abhi + 0.9 s) se shuru hota hai. Chunk k hamesha `T0 + k × 50 ms` par bajega, har kamre mein.
3. **`SPK_SYNC` message** (type 10): `int64 play_at_device_us` + PCM. Mixer anchored mode mein 0.6 s aage bhejta hai (Wi-Fi + 250 ms DMA ring + margin).
4. **ESP32 par (`link.c` `sync_chunk`)**: firmware jaanta hai ki abhi jo sample buffer mein daala, wo kab bajega:
   - `would_play = now + (stream buffer + DMA ring) / rate`
   - DMA ka hissa exact: ISR har `OUT_EOF` par `esp_timer` time note karta hai (`amp_eof_us`). Ring hamesha bhari rehti hai (khaali ho to silence), isliye EOF ke waqt theek `BUFS × FRAMES` samples aage the, aur tab se `(now - eof) × rate` baj chuke.
   - `err = play_at - would_play` → bada farq: silence daalo / samples phenko. Chhota farq (drift): har 400 samples mein 1 sample kam ya zyada (0.25% speed, sunai nahi deta).
5. Kamra late ho jaye (Wi-Fi atka), to timeline **shift nahi** hota. Wo speaker samples phenk ke wapas line par aata hai, baaki kamre disturb nahi hote.

### 5.3 Numbers (`tests/e2e_sync_report.json`)
Do nakli ESP32: clock 80 s alag, crystal +40 / −35 ppm (asli se 2x bura), pings par 0.5–6 ms random delay, bedroom ka audio 70 ms der se. Gaana = har 0.5 s ek click; har speaker ka har sample **asli time** ke saath log hota hai.

| | Median farq | Max farq |
|---|---|---|
| **Sync ke saath** | **0.77 ms** | **1.54 ms** |
| Bina sync (purana firmware) | 83 ms | 84 ms |

- **Limit:** test simulator par hai. Asli Wi-Fi mein up/down delay barabar na ho to offset mein `(farq)/2` ki galti aati hai. Ye Cristian's algorithm ki basic limit hai. Isse aage badhna ho to PTP / hardware timestamps chahiye.
- Group mein sab speakers ka `spk_rate` same hona chahiye (default 16 kHz).
- Group chalte waqt ek kamre mein jawab bolna theek hai: aawaz usi timeline par mix hoti hai, sync nahi tootta.

---

## 6. Interview Q&A

**Q: Do speakers ka audio sync kaise kiya?**
A: Teen cheezein. (1) Clock sync: TIME ping-pong, min-RTT filter, har 2 s. (2) Server par shared timeline: ek player, sab mixers same T0 par anchored, har chunk ka absolute play time. (3) Device par playout control: DMA EOF timestamp se "ye sample kab bajega" nikal ke silence daalna, samples drop karna, ya drift ke liye 1-in-400 resampling.

**Q: NTP kyun nahi?**
A: NTP bhi isi principle par chalta hai, lekin ESP32 ka SNTP ms-level accuracy ke liye nahi bana, aur hume audio clock (DMA playout) chahiye, wall clock nahi. Apna ping usi TCP link par chalta hai jo audio le jaata hai.

**Q: Crystal drift kaise handle hua?**
A: Har 2 s naya offset, to drift dheere-dheere offset mein aa jaata hai. Device par chhote errors 1 sample per 400 se theek hote hain, jo kaan nahi pakad paata.

**Q: Captive portal kya hai?**
A: Setup Wi-Fi par DNS sab kuch apne IP par bhejta hai, aur HTTP har URL ko setup page par redirect karta hai. Phone ka connectivity check fail hota hai to wo khud login page dikhata hai.

**Q: PWA vs native app?**
A: Ek codebase, store nahi, turant update. Kami: background push aur Bluetooth nahi. Wi-Fi setup isliye device ke portal se kiya.

**Q: SSE vs WebSocket?**
A: Hume zyada data server → phone chahiye tha. Commands normal `fetch` se. SSE plain HTTP hai, browser khud reconnect karta hai, proxy-friendly hai.

---

## 7. Aage
- Asli hardware: 2 ESP32 par sync naapna (dono speakers ke paas ek mic rakh ke click ka farq).
- HTTPS (Tailscale / Caddy) agar ghar ke bahar se chahiye.
- Firmware update ek saath sab speakers par.
- Group mein alag-alag `spk_rate` ka resampling.
