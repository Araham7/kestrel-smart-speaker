# 05_ai_brain: Smart Speaker ka dimaag (Layer 5)

Layer 4 ne aawaz ko text banaya ("light on karo"). Ye layer decide karti hai ki **kya karna hai** aur **kya bolna hai**.

```mermaid
flowchart TD
    T["text"] --> N{"nlu.parse<br/>(rules, ~1 ms, bina internet)"}
    N -->|match| A["action"] --> R(["reply (Hinglish / हिंदी)"])
    N -->|"match nahi hua"| L{"LLM + tools<br/>(llama.cpp / Ollama / cloud)"}
    L -->|ok| A2["wahi actions"] --> R
    L -->|"LLM band / down"| F(["Maaf kijiye, samajh nahi aaya"])
```

**Design ki main baat:** roz ke 90% commands (light, timer, alarm, time, mausam, gaana) rules se turant ho jaate hain. LLM sirf tab, jab rules na samjhein (general sawaal, ajeeb phrasing). Isliye speaker fast hai aur LLM band ho tab bhi kaam karta hai.

---

## 0. Kya bana, kya test hua (seedhi baat)

| Feature | Status |
|---|---|
| Hinglish + Devanagari + English NLU | ✅ 44/44 test sentences |
| Light/fan/TV control **apne MQTT client** se | ✅ fake broker par asli MQTT bytes check kiye |
| Timer (bolta hai + ring), alarm (roz bhi), reminder | ✅ timer chal ke bola; restart ke baad alarm/reminder wapas load |
| Time, date (Hindi weekday/month) | ✅ |
| Mausam (Open-Meteo, free, no key) | ✅ canned response se test. **Asli internet yahan blocked hai**, NUC par chalega |
| Local gaane (ffmpeg), pause-on-wake, resume, next, stop | ✅ asli audio files decode karke test |
| Volume | ✅ |
| Memory: naam, "yaad rakhna ki…", recall, bhool jao | ✅ |
| LLM tool-calling (OpenAI-compatible) | ✅ **fake** LLM server se loop test hua. **Asli model (Qwen/Llama) yahan nahi chala**, model download blocked hai |
| Poora system: fake ESP32 → server → Layer 4 → Layer 5, barge-in, timer | ✅ `04_speech_engines/tests/e2e_ai_test.py` PASS |
| **Device state feedback** ("pehle se on hai", confirm, "light on hai kya?") | ✅ fake broker jo asli smart plug jaisa state wapas bhejta hai |
| **Music ducking** (gaana dheema, upar se jawab) | ✅ `e2e_mix_test.py`: kitchen ko mila audio naapa: full 0.48 → listening −30 dB → reply −18 dB → full |
| **LLM streaming** (pehla sentence turant bolna) | ✅ fake SSE server: pehla sentence 0.4 s par, poora jawab 2.4 s par |
| **Multi-room** ("kitchen wale speaker par…", "sab jagah bolo ki…") | ✅ do fake speakers: bedroom ko gaana mila, announcement doosre kamre mein |

```bash
python3 tests/test_brain.py      # 36/36 passed
sh tests/run_all.sh              # + full-stack test
```

---

## 1. Folder

```
05_ai_brain/
├── brain/
│   ├── core.py        ← Brain: handle(text) → Reply; actions; LLM tools; timers ka bolna/ring
│   ├── nlu.py         ← rule-based intent parser (Hinglish/हिंदी/English)
│   ├── text.py        ← normalisation, Hindi number words (ek…saath, एक…साठ, dedh, dhai)
│   ├── timeparse.py   ← "dedh ghanta", "saade 6 baje", "kal shaam 7 baje", "paune 9"
│   ├── replies.py     ← har jawab do script mein (Roman / Devanagari)
│   ├── scheduler.py   ← timers/alarms/reminders, JSON mein save (restart-safe)
│   ├── memory.py      ← short-term (last 8 turns) + long-term facts
│   ├── mqtt.py        ← APNA MQTT 3.1.1 client (paho nahi)
│   ├── weather.py     ← Open-Meteo
│   ├── music.py       ← Library (search) + Player (ffmpeg stream, pause/resume)
│   └── llm.py         ← OpenAI-compatible client + tool loop (urllib, SDK nahi)
├── config.example.json
└── tests/test_brain.py, run_all.sh
```

---

## 2. Chalana

```bash
cp config.example.json ~/.smart_speaker.json       # devices / MQTT topics / city apne hisaab se
sudo apt install ffmpeg mosquitto                  # gaane + MQTT broker (ya apna iot-studio broker)

cd 02_firmware_drivers/tools
python3 speaker_server.py --plugin ../../04_speech_engines/assistant.py --plugin-args \
  "--wake hey_jarvis --asr whisper:small --tts piper:$HOME/voices/hi_IN-pratham-medium.onnx,$HOME/voices/en_US-lessac-medium.onnx \
   --brain ai --brain-config $HOME/.smart_speaker.json"
```

Bina bole test karna ho to server prompt par `ask 5 minute ka timer laga do` likho. Reply speaker par bajega.

### Config
| Key | Matlab |
|---|---|
| `script` | `auto`: jis script mein sawaal, usi mein jawab (Whisper Hindi ko Devanagari mein likhta hai → Piper ki Hindi voice). `roman` / `devanagari`: hamesha wahi |
| `city` | mausam ka default shehar |
| `data_dir` | `memory.json`, `schedule.json` yahan |
| `music_dir` | gaane (mp3/wav/flac/ogg/m4a/opus), sub-folders bhi. Folder/file naam se search hota hai ("Arijit Singh/Kesariya.mp3") |
| `mqtt` | `null` = devices sirf print honge (bina broker test) |
| `devices.X.names` | jin shabdon se device pehchana jaye (dono scripts) |
| `devices.X.topic / on / off` | MQTT topic aur payload. Tumhare iot-studio / Tasmota / ESPHome ke format ke hisaab se |
| `llm` | section 6 |

---

## 3. NLU: rules kaise kaam karte hain

### 3.1 Normalisation (`text.py`)
Whisper ek hi baat alag-alag tarah likhta hai: "light on karo", "लाइट ऑन करो", "5 मिनट", "पांच मिनट", "५ मिनट". Isliye pehle:
1. Lowercase; Devanagari digits ५ → 5.
2. Punctuation hatao, **lekin matra (ि ी ं ्) rakho**. Python ka `\w` matra ko letter nahi maanta, isliye `unicodedata.category` (L/M/N) use kiya. Ye bug test mein pakda: "पांच" se "पच" ban raha tha.
3. Roman words mein repeated vowels squeeze: "jalaao" → "jalao", "paanch" → "panch". Spelling variants match ho jaate hain.
4. Message ke liye (reminder text, fact) **original spelling** rakhi jaati hai (`raw_tokens`), taaki "doodh" "dodh" na bane.

### 3.2 Intent order (specific pehle)
reminder → memory → timer → alarm → device → volume → music → stop → weather → time/date → help/hello → recall → (LLM)

**Kyun order?** "light **band** karo" mein "band" stop bhi hai. "10 minute baad **yaad dilana**" mein "10 minute" timer bhi lagta hai. Specific intent pehle check karne se galti nahi hoti.

### 3.3 Time parsing (`timeparse.py`)
| Bola | Samjha |
|---|---|
| dedh ghanta / dhai minute / aadha ghanta | 5400 s / 150 s / 1800 s |
| 1 ghanta 20 minute | 4800 s (units jod deta hai) |
| subah 6 baje / saade 6 / sawa 8 / paune 9 | 06:00 / x:30 / 8:15 / 8:45 |
| raat 10 baje, dopahar 2 baje, 7:30 pm | 22:00, 14:00, 19:30 |
| 6 baje (am/pm nahi bola) | agla 6 baje (abhi 9 AM hai to shaam 6) |
| kal 6 baje | kal subah 6 (5–11 → subah maana) |

---

## 4. Actions

### 4.1 Devices + MQTT (`mqtt.py`, apna client)
MQTT = chhota publish/subscribe protocol (IoT ka standard). Packet format:
```
[type<<4 | flags] [remaining length: 7-bit varint] [body]
CONNECT  body = "MQTT" 4 flags keepalive client_id [user] [pass]
PUBLISH  body = topic(len+utf8) payload      (QoS 0: koi receipt nahi)
```
- Auto-reconnect (1 → 30 s backoff), PINGREQ keep-alive, SUBSCRIBE + wildcard `+`/`#` match.
- Test mein ek **fake broker** asli bytes padhta hai, isliye protocol sahi hai, yeh sabit hua.
- QoS 0 kyun? Light/fan ke liye "fire and forget" kaafi hai. Reliable chahiye to device se state topic subscribe karke confirm karo (next step).

### 4.2 Scheduler
- Har item: `{id, kind, due(epoch), device, label/text, daily}` → `schedule.json`. **Atomic save** (`.tmp` phir `os.replace`), taaki power cut par file aadhi na likhe.
- Loop har 0.25 s due check karta hai.
- Restart ke baad: 10 min tak late hua to fire, warna drop. Roz wale alarm agle din par.
- Fire: **timer** = bolna + 8 s ring, **alarm** = bolna + 60 s ring (user "stop"/wake word bole to band), **reminder** = chime + bolna.

### 4.3 Music + ducking
```mermaid
flowchart LR
    F["file"] --> FF["ffmpeg"] --> P["s16le mono @ speaker rate"] --> C["100 ms chunks"] --> IO["io.send_pcm"] --> M(["Layer-4 MIXER (music channel)"])
```
- ESP32 ek hi stream bajata hai, isliye **NUC par mixing** hoti hai (`04_speech_engines/engines/mixer.py`):
  - **Wake word aaya** → `pause_audio` → `io.duck(dev, True)`: music **−30 dB** (gaana chalta rehta hai, bas dheema; ASR ko tumhari aawaz saaf mile).
  - **Reply bolte waqt** → music **−18 dB**, aawaz upar se mix. 60 ms ka smooth ramp, taaki "click" na aaye.
  - Turn khatam → `resume_audio` → wapas full.
- Purana tareeka (mixer na ho, jaise FakeIO): pause + `ffmpeg -ss` se resume. Brain dekhta hai ki `io` mein `duck` hai ya nahi aur usi hisaab se chalta hai.
- "gaana band karo" / naya gaana → `keep_music_paused`.

### 4.4 Memory
- Short-term: har device ki last 8 baatein. LLM ko jaati hain, taaki "aur kal ka?" samajh aaye.
- Long-term: `memory.json` → naam + facts. Recall bina LLM: sawaal aur fact ke common words (stopwords hata ke). "car ki chabi kahan hai" → "car ki chabi drawer mein hai".

---

### 4.5 Device state feedback
Config mein `state_topic` do (jaise Tasmota `stat/plug1/POWER`, ESPHome `.../state`):
```json
"light": {"topic": "home/light/set", "on": "ON", "off": "OFF",
          "state_topic": "home/light/state", "state_on": "ON", "state_off": "OFF", "state_json_key": null}
```
- Brain start par state topics **subscribe** karta hai (apne MQTT client ka SUBSCRIBE + wildcard match).
- "light on karo":
  - device ne pehle hi **on report kiya** hai → "Light pehle se on hai." (kuch nahi bheja)
  - warna publish → `confirm_s` (1.5 s) tak state ka intezaar → "Theek hai, light on kar diya."
  - jawab nahi aaya → "Light ko command bhej di, lekin usne jawab nahi diya." (plug offline / Wi-Fi gaya)
- "light on hai kya?" / "kya pankha chal raha hai" / "light ka status" → `device_query`: device ka report kiya state, warna "maine pichhli baar on kiya tha, confirm nahi hai".
- JSON payload (`{"POWER":"ON"}`) ke liye `state_json_key: "POWER"`.
- `state_topic` nahi diya → purana behaviour (bhej diya, maan liya).

### 4.6 Multi-room
Har ESP32 ka apna naam hota hai (server CLI: `name kitchen`). Config mein aliases:
```json
"speakers": {"kitchen": {"names": ["kitchen", "rasoi", "रसोई", "किचन"]},
             "bedroom": {"names": ["bedroom", "बेडरूम"], "device": "bedroom-esp32"}}
```
| Bola (kisi bhi speaker par) | Hua |
|---|---|
| kitchen wale speaker par gaana chalao | gaana **kitchen** par, jawab yahin: "Kitchen mein: Chala raha hoon…" |
| रसोई वाले स्पीकर पर गाना बंद करो | kitchen ka gaana band |
| bedroom mein 5 minute ka timer lagao | timer bedroom mein bajega |
| sab jagah bolo ki khana tayyar hai | baaki sab speakers par chime + "Announcement: khana tayyar hai" |
| sab speakers par gaana chalao | har speaker par, **sync mein** (ek hi player, sab speakers ek timeline par) |

- Room word tabhi speaker maana jaata hai jab uske baad marker ho (`wale / par / mein / speaker / के / पर …`). Isliye "kitchen **ki** light" light command hi rehta hai.
- Room words text se hata ke baaki NLU chalta hai, taaki "kitchen" gaane ki search mein na ghuse.
- **Sync:** "sab speakers par gaana" ab ek hi `Player` chalata hai (`_music_group`). Wahi PCM har speaker ke mixer mein jaata hai, aur `io.sync_group()` sab mixers ko ek common start time par anchor karta hai. Firmware timestamp (`SPK_SYNC`) dekh ke bajata hai. Simulated test mein do kamron ka max farq 1.5 ms (bina sync 83 ms). Details: `06_platform_ecosystem/README.md` section 5.
- Group "gaana band karo" (kisi bhi kamre se) poora group band karta hai.
- Purane firmware wale speaker (bina `sync` capability) group mein bajte hain, lekin bina sync ke. Server log mein likha aata hai.

## 5. Brain ↔ Layer 4 interface
Brain kabhi socket ya audio directly nahi chhoota. Assistant ek `io` object deta hai:

| Method | Kaam |
|---|---|
| `await io.say(device, text)` | TTS + play (barge-in se cancel ho sakta hai) |
| `await io.send_pcm(device, pcm)` | raw audio (music, ring) |
| `await io.flush(device)` | speaker buffer khaali |
| `await io.set_volume / get_volume / spk_rate` | |
| `await io.play_voice(device, pcm)` *(optional)* | tones / alarm, voice channel par (music duck hota hai) |
| `io.duck(device, on)` *(optional)* | music dheema / wapas |
| `io.devices()` *(optional)* | connected speakers (multi-room) |

Assistant ke hooks: wake par `brain.pause_audio(dev)`, reply ke baad `brain.resume_audio(dev, reply)`.
**Interview point:** dependency injection. Brain ko fake IO deke test kiya (`FakeIO`), bina network ke.

---

## 6. LLM (optional, NUC par local)

### 6.1 Setup (koi bhi ek)
```bash
# A) llama.cpp (sabse halka). Model ~2 GB
./llama-server -m qwen2.5-3b-instruct-q4_k_m.gguf --jinja -c 4096 --port 8080
#    config: "base_url": "http://127.0.0.1:8080/v1", "model": "qwen2.5-3b-instruct"
# B) Ollama
ollama pull qwen2.5:3b      #  "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:3b"
# C) Cloud (OpenAI/Groq/...):  base_url + "api_key_env": "OPENAI_API_KEY"  (key env variable mein, file mein nahi)
```
`--jinja` zaroori hai: llama.cpp model ke chat template se tool-calls banata hai.

### 6.2 Tool calling kaise hota hai
1. Request: system prompt + history + sawaal + **tools ki JSON schema** (control_device, set_timer, set_alarm, set_reminder, cancel, get_weather, play_music, stop_music, set_volume, remember).
2. Model jawab mein text ki jagah `tool_calls` deta hai: `set_timer({"seconds":120,"label":"chai"})`.
3. Hum wahi action chalate hain jo rules chalate (code reuse), result string wapas `role:"tool"` message mein bhejte hain.
4. Model final chhota jawab likhta hai → markdown saaf → TTS.
5. Max 3 rounds. LLM down ho to "dimaag connect nahi ho raha".

System prompt mein: time, shehar, user ka naam, yaad rakhe facts, "1–2 sentence, spoken style, no markdown", aur Devanagari ya Roman ka instruction.

### 6.3 Streaming (default `"stream": true`)
```mermaid
flowchart LR
    L["LLM (likh hi raha hai)"] -->|"SSE data: {delta}"| S["SentenceSplitter"]
    S -->|"Theek hai, timer laga diya."| T["TTS"] --> M["mixer"] --> SP(["speaker"])
    S -.->|"agla sentence aate hi (pichhla abhi baj raha hai)"| T
```
- `stream: true` ke saath request; jawab **Server-Sent Events** mein aata hai, har line `data: {"choices":[{"delta":{...}}]}`, aakhir mein `data: [DONE]`.
- `delta.content` ke tukde `SentenceSplitter` mein: `. ! ? ।` ke baad space mile to sentence poora (aise "2." + "5 minute" galat nahi kat-ta), 160 chars se lamba ho to comma par kaat.
- Tool calls bhi stream mein tukdon mein aate hain (`arguments` ka JSON pieces mein); `index` se jod ke poora karte hain, phir tool chala ke agla round.
- Brain `handle()` turant `Reply(stream=…)` deta hai; Layer 4 har sentence ko TTS karke mixer queue mein daalta hai. **Barge-in** par stream generator band → LLM request bhi cancel.
- Server stream support na kare (JSON lauta de) to wahi normal tareeka.
- Test: pehla sentence **0.4 s** par, poora jawab **2.4 s** par. Yani bolna ~2 s pehle shuru.

### 6.4 Latency (andaza, NUC CPU par **naapa nahi**)
Qwen2.5-3B Q4 → ~8–15 tokens/s → 30 token jawab ≈ 2–4 s, prompt processing alag. Isliye rules pehle. Chhota model (1.5B) fast hai lekin Hindi kamzor. Cloud fast hai lekin internet aur privacy ka sawaal.

---

## 7. Interview Q&A

**Q: LLM hi sab kyun nahi karta?**
A: Latency (rules ~1 ms vs LLM 2–5 s), reliability (LLM galat time parse kar sakta hai), aur offline. Hybrid = rules for known intents, LLM for long tail. Alexa/Google bhi isi tarah ke hybrid NLU use karte hain.

**Q: LLM ko action karne dena safe hai?**
A: LLM sirf tools ki fixed list se maang sakta hai, aur arguments validate hote hain (device enum, numbers). Woh shell command ya kuch arbitrary nahi chala sakta. Prompt injection ka khatra kam hai kyunki input sirf user ki aawaz hai.

**Q: Hinglish NLU ka sabse mushkil hissa?**
A: Ek shabd ke kai matlab ("band" = off / stop), do scripts, spelling variants, Hindi time expressions (saade, paune, sawa). Hal: normalisation + intent order + dono scripts ke keyword sets.

**Q: Timer restart par kaise bachta hai?**
A: Absolute due time (epoch) JSON mein, atomic write. Restart par grace window (10 min). Daily alarm agle din shift.

**Q: Music aur reply ka takraav?**
A: Ek speaker = ek stream. Wake par pause + flush, position yaad, reply ke baad `ffmpeg -ss` se resume.

---

**Q: Streaming se kya fayda?**
A: Local LLM ~10 tokens/s par 40 token ka jawab 4 s leta hai. Pehla sentence ~1 s mein aa jaata hai, to bolna turant shuru ho jaata hai aur baaki jawab bolte-bolte banta rehta hai. User ko perceived latency first-sentence time hai, total nahi.

**Q: Device feedback ke bina kya problem thi?**
A: QoS 0 = "bhej diya, pata nahi pahuncha ya nahi". Plug offline ho to speaker jhooth bolta "on kar diya". State topic se asli halat pata chalti hai, aur "pehle se on hai" jaisa smart jawab bhi.

## 8. Aage
- Layer 6: app / dashboard (config, devices, alarms phone se).
