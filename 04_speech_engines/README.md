# 04_speech_engines: Wake Word + ASR (Whisper) + TTS (Piper)

Smart speaker ka **Layer 4**. ESP32 sirf saaf audio bhejta hai: Layer 2 firmware + Layer 3 DSP (AEC/NS/AGC/VAD). **Sunna, samajhna aur bolna** sab NUC par hota hai, aur wahi is folder ka kaam hai.

```mermaid
flowchart LR
    subgraph ESP["ESP32 (INMP441 → DSP)"]
        M["mic"]
        A["MAX98357A"]
    end
    subgraph NUC["NUC: speaker_server.py + assistant.py"]
        W["wake word"] --> L["LISTEN"] --> ASR["Whisper"] --> B["brain"] --> T["TTS"]
    end
    M -->|"MIC_PCM 20 ms + VAD flag (TCP 5050)"| W
    T -->|"SPK_PCM 16 kHz"| A
```

**Raasta A** jo tumne choose kiya tha: achhe open-source models use karo aur saath mein apna trainable wake word bhi rakho.

| Kaam | Default (kaam karta hai) | Apna / alternative |
|---|---|---|
| Wake word | openWakeWord pre-trained `hey_jarvis` | Apna model, `wakeword/train.py` se (MFCC ya embedding + MLP) |
| ASR | faster-whisper `small`, int8, CPU | `base` (fast), `medium` (accurate), `mock:` (testing) |
| TTS | espeak-ng (robotic, turant chalta hai) | Piper (natural, Hindi voices: pratham / priyamvada / rohan) |
| Brain | `engines/brain.py`: kuch rules (light/fan/time/hello) | Layer 5 isko replace karega (LLM / NLU) |

---

## 0. Seedhi baat: kya test hua, kya nahi

| Cheez | Status | Number |
|---|---|---|
| Pre-trained `hey_jarvis` | ✅ Tested | Unseen espeak voices: **22/24 detect**. **0 false alarm**, 16.6 min negative speech mein |
| Apna wake word (espeak data par train) | ⚠️ Kamzor | ~79% detection, ~46 false alarm/hour. Synthetic voices kaafi nahi hain, **asli recordings chahiye** (section 6) |
| Poora loop (fake ESP32 → server → wake → ASR → brain → TTS → speaker) | ✅ Tested | 2/2 turns, reply audio device tak pahuncha, ~2.8 s per turn (mock ASR ke saath) |
| Whisper | ⚠️ Code ready, model test nahi hua | Sandbox mein HuggingFace blocked hai (403), isliye model download nahi hua. NUC par chalega |
| Piper | ⚠️ Code ready, voice test nahi hui | Same reason. espeak backend tested hai |
| Brain rules | ✅ Tested | Hinglish + Devanagari dono: "बत्ती जला दो" → light_on |
| **Barge-in** (speaker bol raha ho tab "Hey Jarvis") | ✅ Tested | `e2e_ai_test.py`: reply beech mein kata, `spk_flush` gaya, naya command suna |
| **ESP32 par wake word** (C) | ✅ Build + match | C aur python scores ka max farq **0.0014** (1374 decisions). Model abhi espeak-trained hai, kamzor (5/24); asli recordings chahiye |
| Layer 5 brain ke saath poora system | ✅ Tested | wake → "help" → barge-in → "3 second timer" → timer khud bola |
| Mixer / ducking, multi-room, LLM streaming | ✅ Tested | `e2e_mix_test.py` PASS (section 14) |

Interview mein yahi table dikhana. Jo test nahi hua, use chhupana mat; batana ki kyun nahi hua aur kaise karoge.

---

## 1. Folder

```
04_speech_engines/
├── assistant.py            ← speaker_server ka plugin: state machine, CLI commands
├── engines/
│   ├── audio_utils.py      ← PCM↔float, resample, WAV read/write, chime
│   ├── asr.py              ← WhisperASR, MockASR, make_asr("whisper:small:hi")
│   ├── tts.py              ← PiperTTS, EspeakTTS, make_tts("piper:a.onnx,b.onnx")
│   ├── mixer.py            ← har speaker ka mixer: music + voice, ducking, self-pacing
│   └── brain.py            ← placeholder intents (Layer 5 tak)
├── wakeword/
│   ├── pretrained.py       ← openWakeWord pre-trained models (hey_jarvis, alexa, ...)
│   ├── features.py         ← APNA MFCC (numpy se, bina library)
│   ├── oww_features.py     ← openWakeWord embeddings (96-dim, Google speech embedding)
│   ├── model.py            ← APNA neural net (numpy MLP, Adam, backprop haath se)
│   ├── train.py            ← dataset → model.npz (augmentation, hard negatives, threshold)
│   ├── detector.py         ← streaming detector (smoothing, refractory)
│   └── export_c.py         ← model.npz → ww_model.h (ESP32 ke liye)
├── ondevice_test/          ← firmware ka C wake word PC par: ww_host.c + compare.py
└── tests/
    ├── make_espeak_dataset.py   ← synthetic dataset (espeak voices)
    ├── eval_wakeword.py         ← detection rate + false alarms/hour
    ├── e2e_test.py              ← poora system bina hardware ke
    ├── e2e_ai_test.py           ← + Layer 5 brain, barge-in, timer
    ├── e2e_mix_test.py          ← 2 speakers: ducking levels, multi-room, LLM streaming
    ├── wakeword_mfcc.npz        ← MFCC model (ESP32 export ke liye)
    └── e2e_report.json
```

Server ka file `02_firmware_drivers/tools/speaker_server.py` hai. Usme ab `--plugin` option add hua hai (section 3.3).

---

## 2. NUC par setup (step by step)

```bash
# 1) Python packages
sudo apt install espeak-ng python3-venv
python3 -m venv ~/spk && source ~/spk/bin/activate
pip install numpy scipy faster-whisper openwakeword piper-tts onnxruntime

# 2) openWakeWord ke models (melspectrogram, embedding, hey_jarvis...)
python3 -c "import openwakeword.utils as u; u.download_models()"
#   (agar version 0.4 hai aur download_models nahi hai: pip install -U openwakeword)

# 3) Whisper model: pehli baar chalane par khud download hota hai (~460 MB "small")
python3 -c "from faster_whisper import WhisperModel; WhisperModel('small', compute_type='int8')"

# 4) Piper voices (har voice = .onnx + .onnx.json, dono chahiye)
mkdir -p ~/voices && cd ~/voices
B=https://huggingface.co/rhasspy/piper-voices/resolve/main
wget $B/hi/hi_IN/pratham/medium/hi_IN-pratham-medium.onnx{,.json}
wget $B/en/en_US/lessac/medium/en_US-lessac-medium.onnx{,.json}
echo "namaste, main aapka speaker hoon" | piper --model hi_IN-pratham-medium.onnx --output_file t.wav
```

### Chalana

```bash
cd 02_firmware_drivers/tools
python3 speaker_server.py --plugin ../../04_speech_engines/assistant.py \
   --plugin-args "--wake hey_jarvis --asr whisper:small --tts piper:$HOME/voices/hi_IN-pratham-medium.onnx,$HOME/voices/en_US-lessac-medium.onnx"
```

ESP32 connect hoga. Tab bolo **"Hey Jarvis"**, *ding* sunai dega, phir bolo **"light on karo"**. Speaker jawab dega: "Theek hai, light on kar di."

### Plugin options

| Option | Default | Matlab |
|---|---|---|
| `--wake` | `hey_jarvis` | `alexa`, `hey_mycroft`, `hey_marvin`, apna `model.npz`, ya `none` (sirf `talk` command) |
| `--wake-threshold` | 0.5 (pretrained) | Badhao to false alarm kam honge, lekin miss zyada |
| `--asr` | `whisper:small` | `whisper:base`, `whisper:small:hi` (language fix), `mock:light on karo` |
| `--tts` | `espeak` | `piper:hindi.onnx,english.onnx` |
| `--end-silence` | 0.7 s | Itni der chup raho to command khatam mana jayega |
| `--max-utterance` | 8 s | Command ki max length |
| `--no-speech-timeout` | 4 s | Wake ke baad kuch na bolo to wapas IDLE |
| `--save-utterances` | off | Har command WAV mein save (debug / dataset ke liye) |
| `--log-dir` | `assistant_logs` | `assistant.jsonl`: har turn ka text, intent, latency |
| `--brain` | `rules` | `ai` = 05_ai_brain (section 13) |
| `--brain-config` | none | 05_ai_brain ka JSON config |
| `--barge-threshold` | 0.7 | Speaker bolte waqt wake ka threshold |
| `--no-barge-in` | off | Bolte waqt wake word mat suno |
| `--duck-db` | −18 | Reply ke neeche music level |
| `--listen-duck-db` | −30 | Sunte waqt music level |

### Naye CLI commands (server ke prompt par)

```
talk                     push-to-talk: abhi sunna shuru (wake word ke bina)
say <text>               speaker se bulwao
                         (brain ai ho to `ask` Layer 5 se jaata hai: timer/alarm/MQTT sab)
ask <text>               brain ko typed text do, jawab speaker par
wake                     wake-word state + last score
collect pos 50           apne wake word ke 50 clips record karo (beep ke baad bolo)
collect neg 30           30 negative clips (kuch aur bolo / TV / chup)
transcribe file.wav      kisi file par Whisper
```

---

## 3. assistant.py: state machine

```mermaid
flowchart LR
    IDLE(["IDLE"]) -->|"wake word (ding)"| LISTEN["LISTEN<br/>buffer audio"]
    LISTEN -->|"VAD: 0.7 s silence / 8 s max"| THINK["THINK<br/>ASR in thread"]
    LISTEN -->|"no speech 4 s"| IDLE
    THINK --> SPEAK["SPEAK<br/>brain + TTS"]
    SPEAK -->|"audio khatam + 0.3 s"| IDLE
    SPEAK -->|"barge-in: wake word"| LISTEN
```

### 3.1 Har state ka kaam

- **IDLE**: har 20 ms packet wake word detector ko jaata hai. Kuch save nahi hota (privacy).
- **LISTEN**: pehle *ding* bajta hai. Ding ke time (`ignore_until`) ka audio VAD ke liye count nahi hota, warna speaker ki apni awaaz se "speech" detect ho jaati. Uske baad device ka **VAD flag** (Layer 3, `MIC_PCM flags bit0`) use hota hai: speech ke baad 0.7 s chup hone par khatam.
  - **Kyun device ka VAD?** Woh AEC ke *baad* ka VAD hai, echo-aware hai, aur NUC par dobara compute nahi karna padta.
- **THINK**: `run_in_executor` mein Whisper chalta hai (1–3 s CPU). Asyncio loop block nahi hota, isliye doosre devices aur heartbeat chalte rehte hain.
- **SPEAK**: TTS audio `play_pcm` se jaata hai. `play_pcm` tab return hota hai jab ESP32 ne data *le liya*, bajaya nahi. Isliye `sleep(duration − elapsed + 0.3)` karte hain. Is beech mic ignore hota hai, warna speaker khud ko "Hey Jarvis" sun sakta hai. AEC bhi hai, lekin double safety.
- **COLLECT**: training data recording ke liye.

### 3.2 Multi-device
Har device ka alag `Session` hota hai (apna detector, buffer, state). Isliye do speaker ek saath kaam karte hain.

### 3.3 Plugin hook (speaker_server.py mein naya)
`--plugin file.py` us file ka `create(server, argstring)` call karta hai. Server ye methods call karta hai (jo methods hon):

| Hook | Kab |
|---|---|
| `on_hello(dev)` | Device connect hua |
| `on_mic(dev, pcm_bytes, speech_flag)` | Har MIC_PCM packet (20 ms) |
| `on_disconnect(dev)` | Device gaya |
| `command(line, dev)` | CLI line. `True` return kare to server use skip karta hai |
| `help()` | `help` mein extra text |

Server ka koi purana feature nahi badla. Plugin na do to sab pehle jaisa chalta hai.

**Interview point:** server = transport + device management, plugin = application. Clean separation. Layer 5 bhi aise hi plug hoga.

---

## 4. Wake word: theory

### 4.1 Problem
24×7 sunna hai, CPU kam lagna chahiye, aur galti se trigger nahi hona chahiye. Do galtiyan hoti hain:
- **Miss** (False Reject): tumne bola, usne nahi suna. Irritating.
- **False Alarm (FA)**: TV ki awaaz par jag gaya. Bahut irritating, privacy issue bhi.

Metric: **detection rate** aur **FA per hour**. Alexa type products ka target hota hai < 1 FA per 10 hours.

### 4.2 Pipeline (dono models ka)
```mermaid
flowchart LR
    A["audio 16 kHz"] --> F["frames 25 ms / hop 10 ms"] --> X["features"] --> W["window (~1–1.3 s)"]
    W --> C["classifier"] --> S["score 0..1"] --> D{"smoothing + threshold<br/>+ refractory"}
    D -->|fire| WAKE(["wake!"])
```
- **Smoothing (`smooth=2`)**: score lagatar 2 hops tak threshold se upar ho, tabhi trigger. Ek-do noisy spike ignore ho jaate hain.
- **Refractory (1.5 s)**: trigger ke baad 1.5 s tak dobara trigger nahi. Ek "hey jarvis" se 5 trigger nahi honge.

### 4.3 MFCC (apna, `features.py`)
Insaan ka kaan frequency ko log scale par sunta hai (100→200 Hz ka farq bada lagta hai, 5000→5100 Hz ka nahi). MFCC isi ki nakal hai:
1. **Pre-emphasis / window**: 400 samples (25 ms), Hann window, 512-point FFT.
2. **Power spectrum** |X|².
3. **Mel filterbank**: 40 triangular filters, 60–7600 Hz, mel scale `m = 2595·log10(1 + f/700)`.
4. **log**: loudness ko bhi kaan jaisa (dB) banata hai.
5. **DCT** → pehle 13 coefficients. Ye filters ka correlation hata deta hai aur "spectral envelope" (yaani *kya bola*) rakhta hai. Pitch (kaun bola) zyada tar hat jaati hai.
6. **CMN** (mean subtract): mic / room ka constant effect hatata hai.
7. Pooling: 4 frames ka average → 312-dim vector per window.

### 4.4 Embeddings (openWakeWord, `oww_features.py`)
Google ka pre-trained speech embedding model hai. Har ~80 ms par ek **96-number vector** deta hai, jo hazaaron ghante ki speech par train hua hai. Isme "kya bola" achhe se hota hai, aur voice/mic ka farq kam. Last 16 vectors (1.28 s) → 1536 numbers → chhota classifier.

**Ye transfer learning hai.** Bhaari kaam (speech samajhna) pehle se seekha hua model karta hai, hum bas upar ek chhoti layer train karte hain. Isliye kam data mein bhi chalta hai.

### 4.5 Classifier (apna, `model.py`)
Numpy se banaya Multi-Layer Perceptron, koi PyTorch nahi:
- `input → 32 (ReLU) → 16 (ReLU) → 1 (sigmoid)`
- Loss: **binary cross-entropy** with `pos_weight` (positive kam hote hain, isliye unka weight zyada).
- **Backprop haath se likha hai**, aur **Adam optimizer** bhi (m, v moments, bias correction).
- L2 regularisation (overfit kam karne ke liye).
- Model save hota hai `.npz` mein (weights + json meta: features type, threshold, phrase).

### 4.6 Training tricks (`train.py`)
- **Augmentation**: random gain, noise (SNR 5–30 dB), time shift, speed. Ek recording se kai examples ban jaate hain.
- **Hard negatives**: phrase ka aadha hissa ("hey" akela, "jarvis" akela) aur milte-julte words (`CONFUSABLE`). Inke bina model kisi bhi "hey" par jag jaata hai.
- **Centred negatives**: chhote words window ke beech mein, taaki model "short sound = wake word" na seekh le.
- **Stream negatives**: lambi baatcheet se random windows.
- **Threshold**: validation negatives par target FA ke hisaab se automatic (max 0.97).

### 4.7 Humne kya seekha (honest result)
| Try | Result | Kyun |
|---|---|---|
| MFCC + MLP, espeak data | Training voices par perfect, naye voices par fail | Overfit. MFCC mein speaker ki aawaz bhi hoti hai, aur espeak voices bahut kam hain |
| + hard / centred / stream negatives | FA kam hue, lekin detection 4% tak gir gaya | Synthetic data mein variety nahi |
| Embedding + MLP | ~79% det, ~46 FA/h | Better, lekin abhi bhi production layak nahi |
| **Pre-trained hey_jarvis** | **22/24, 0 FA** | Hazaaron synthetic + real clips par train hua |

**Conclusion:** default = pre-trained. Apna "Hey Araham" wala model tab achha banega jab **asli recordings** honge: 200+ positive (alag log, alag doori, kamre) aur 1+ ghanta negative (ghar ka TV, baatcheet). Code ready hai, data tumhe dena hai.

---

## 5. ASR: Whisper

### 5.1 Whisper kya hai
OpenAI ka speech-to-text model, 680,000 ghante ke multilingual audio par train. **Encoder–decoder Transformer**:
1. Audio → **80-mel log spectrogram** (30 s window, chhota audio pad hota hai).
2. **Encoder** (Transformer) spectrogram ko "samajh" ke vectors banata hai.
3. **Decoder** ek-ek token (word piece) likhta hai, jaise translator. Pehle special tokens aate hain: `<|hi|>` (language), `<|transcribe|>`.

Isliye Whisper khud language detect karta hai aur Hinglish bhi kuch had tak handle karta hai.

### 5.2 faster-whisper kyun
Ye wahi Whisper model hai, **CTranslate2** engine par chalta hai. Original se ~4x fast hai, aur **int8 quantization** (weights 8-bit) se RAM aadhi aur CPU par aur fast. NUC jaise CPU par yahi sahi hai.

### 5.3 Model size (CPU par andaza, ~3 s command ke liye)
| Model | Size | Speed | Hindi |
|---|---|---|---|
| tiny | 75 MB | bahut fast | kamzor |
| base | 145 MB | ~0.5 s | theek-thaak |
| **small** | 460 MB | ~1–2 s | **achha (default)** |
| medium | 1.5 GB | ~4–6 s | best, lekin slow |

### 5.4 Settings jo `asr.py` mein hain
- `beam_size=1` (greedy): fast. Chhote commands ke liye beam search ka fayda kam hai.
- `vad_filter=False`: VAD to ESP32 already kar chuka hai.
- `language`: `whisper:small:hi` se fix karo agar galat language detect ho. Hinglish ke liye auto rakhna better hai.
- `initial_prompt`: "light, fan, pankha, batti" jaise words dene se Whisper unhe sahi spell karta hai.

### 5.5 Whisper ki kamzoriyan (interview ke liye)
- **Hallucination**: khaali / noise audio par "Thank you for watching" jaisa kuch likh deta hai. Bachaav: VAD ke bina Whisper ko audio mat do (hum yahi karte hain).
- Streaming nahi hai, poora utterance chahiye. Isliye LISTEN state hai.
- Hinglish kabhi Devanagari mein, kabhi Roman mein aata hai. Isliye `brain.py` dono scripts samajhta hai.

---

## 6. Apna wake word train karna (asli data se)

```bash
# server + plugin chalao, phir CLI par:
collect pos 100        # beep ke baad "hey araham" bolo, 2 s clip
collect neg 40         # 5 s clips: normal baat, TV, chup
# files: wakeword_dataset/pos/*.wav, wakeword_dataset/neg/*.wav

cd 04_speech_engines
python3 -m wakeword.train ../02_firmware_drivers/tools/wakeword_dataset \
        --phrase "hey araham" --features embed -o hey_araham.npz
python3 tests/eval_wakeword.py hey_araham.npz      # det % + FA/hour
# use karo:
--plugin-args "--wake /path/hey_araham.npz"
```

Tips:
- Alag doori (0.5 m, 2 m, 4 m), alag log (ghar walon se bhi bulwao), fan chalte hue.
- Negative mein woh awaazein zaroor daalo jo ghar mein roz hoti hain.
- `--features embed` lo. `mfcc` sirf seekhne / samjhane ke liye hai.

Synthetic test dataset (reference ke liye):
```bash
python3 tests/make_espeak_dataset.py --phrase "hey jarvis"      # tests/data/{train,test}
```

---

## 7. TTS: Piper

### 7.1 Piper kya hai
Rhasspy project ka offline neural TTS. Andar **VITS** model hai:
- Text → **phonemes** (espeak-ng ka phonemizer, isliye Hindi ke liye bhi chalta hai).
- Phonemes → **duration predictor** (kitni der har sound) → **flow + HiFi-GAN-type decoder** → seedha waveform.
- Ek hi network end-to-end. **ONNX** format mein, CPU par real-time se kai guna fast (~0.1 RTF medium voice).

### 7.2 Voices
| Voice | Language |
|---|---|
| `hi_IN-pratham-medium` | Hindi, male |
| `hi_IN-priyamvada-medium` | Hindi, female |
| `hi_IN-rohan-medium` | Hindi, male |
| `en_US-lessac-medium` | English |

`tts.py` text dekh ke voice chunta hai: **Devanagari text ho to Hindi voice, warna English voice**. Brain ke Roman-Hinglish replies ("Theek hai, light on kar di") English voice se thode ajeeb lagte hain. Behtar hai ki Layer 5 Hindi replies Devanagari mein de.

### 7.3 Sample rate
Piper voices 22050 Hz par output dete hain (rate `.onnx.json` se padha jaata hai). `tts.py` use **16 kHz par resample** karta hai (`resample_poly`), kyunki ESP32 speaker isi rate par chal raha hai. Agar device ka `spk_rate` alag hai (APLL se 22.05/44.1 kHz) to `assistant.py` usi rate par resample karke bhejta hai.

### 7.4 espeak-ng
Formant synthesis hai (rule-based, neural nahi). Robotic lagta hai, lekin 5 MB ka hai, turant chalta hai, aur fallback / testing ke liye perfect hai.

---

## 8. Brain (temporary)
`brain.reply(text)` → `(reply_text, {"intent": ...})`

- Har rule = (cheez ke words, action ke words). Dono mein se ek-ek word mile to match.
- **Regex `\b` kyun nahi?** Devanagari mein matra (ी, ा) regex ke liye "word character" nahi hai, isliye `\bबत्ती\b` fail hota hai. Isliye text ko words mein todke set matching hoti hai.
- Kuch match na ho: "Aapne kaha: …" (debug ke liye).
- Layer 5 mein: LLM / intent model, smart-home control (MQTT, tumhara iot-studio), memory, timers.

---

## 9. End-to-end test (bina hardware)

```bash
cd 04_speech_engines
python3 tests/e2e_test.py                         # mock ASR
python3 tests/e2e_test.py --asr whisper:base      # NUC par asli Whisper ke saath
```

Ye test:
1. `speaker_server.py` ko plugin ke saath subprocess mein start karta hai.
2. Ek **fake ESP32** banata hai: TCP protocol (SPK1 header), HELLO, heartbeats, aur **real-time paced** MIC_PCM bhejta hai. Stream: chup → "hey jarvis" → "light on karo" → chup → doosri voice mein "hey jarvis" → "what time is it".
3. VAD flag ek simple energy detector se (asli ESP32 par Layer 3 ka VAD hota hai).
4. Check karta hai: 2 wake, 2 turns, aur speaker audio wapas aaya.

Result (`tests/e2e_report.json`):
```
wake_detections 2, turns 2, speaker_audio_received_s 5.24, turn_latency_s [2.91, 2.76]   → PASS
```
Latency mein espeak TTS + reply bajne ka time shamil hai. Mock ASR ki wajah se dono turns ka text same hai; asli Whisper par text alag aayega.

### Latency budget (asli system ka andaza)
| Step | Time |
|---|---|
| Bolna khatam → VAD end-silence | 0.7 s |
| Whisper small (3 s audio, CPU int8) | ~1–2 s |
| Brain | ~0 |
| Piper TTS | ~0.2 s |
| **Bolna khatam → jawab shuru** | **~2–3 s** |

Kam karne ke tareeke: `whisper:base`, end-silence 0.5 s, streaming ASR (future), aur TTS ka pehla sentence turant bhejna.

---

## 10. Interview Q&A

**Q: Wake word NUC par ya ESP32 par?**
A: Dono hain. NUC (pre-trained `hey_jarvis`, embedding model) zyada accurate hai. ESP32 (apna MFCC + MLP, C mein) privacy deta hai: `micmode wake` mein audio sirf wake ke baad Wi-Fi par jaata hai. DevKit V1 mein PSRAM nahi hai, isliye bada model chip par nahi chal sakta (section 12).

**Q: Wake word mein False Accept aur False Reject ka trade-off kaise set karte ho?**
A: Threshold se. Negative stream par FA/hour aur positive par detection plot karo (DET curve). Product decide karta hai, jaise < 1 FA / 10 h. Phir smoothing aur refractory se aur filter.

**Q: MFCC vs learned embeddings?**
A: MFCC hand-crafted hai, aur speaker / mic ka effect bhi usme rehta hai, isliye kam data par overfit hota hai. Hamare test mein yahi dikha. Embeddings bade data par seekhe hue hain aur content par focus karte hain. Ye transfer learning hai.

**Q: Whisper hallucination se kaise bachoge?**
A: Sirf VAD-confirmed speech do, `no_speech_prob` check karo, chhote / khaali text ignore karo, aur `initial_prompt` mein domain words do.

**Q: Speaker khud ki awaaz par trigger kyun nahi hota?**
A: Teen layer: (1) ESP32 par AEC (ERLE ~22–28 dB), (2) VAD ka echo-aware threshold, (3) SPEAK state mein NUC mic ko ignore karta hai, reply ke duration + 0.3 s tak.

**Q: Asyncio mein Whisper jaisa heavy kaam kaise chalaya?**
A: `loop.run_in_executor` (thread pool). Whisper / CTranslate2 C++ mein hai aur GIL chhod deta hai, isliye network loop smooth chalta rehta hai.

**Q: Barge-in kaise kiya?**
A: SPEAK state mein bhi wake detector chalta hai (stricter threshold). Fire hone par reply task cancel hota hai, ESP32 ko `spk_flush` jaata hai, music/alarm pause, phir ding aur LISTEN. Section 11.

---

## 11. Barge-in (beech mein tokna)

Speaker lamba jawab de raha hai aur tum bolte ho "Hey Jarvis", to woh turant chup ho ke sunta hai.

```mermaid
flowchart LR
    M["SPEAK state: mic<br/>(ESP32 AEC ke baad)"] --> W["wake detector"] --> Q{"score ≥ barge_threshold (0.7)?"}
    Q -->|nahi| M
    Q -->|haan| C["reply task cancel"] --> F["spk_flush<br/>(ESP32 buffer khaali)"] --> P["music duck / alarm off"] --> D["ding"] --> L(["LISTEN"])
```
- **Problem:** speaker ki apni aawaz mic mein jaati hai. Khud ka jawab "Jarvis" bole to khud ko jaga sakta hai.
- **Bachaav:** (1) ESP32 ka AEC (Layer 3, ERLE ~22–28 dB), (2) SPEAK mein threshold zyada (`--barge-threshold 0.7`, normal 0.5), (3) wake detector reply shuru hote hi reset.
- **Order zaroori hai** (`_begin_listen`): pehle music/alarm band, phir flush, **phir** ding. Ulta karo to flush ding ko bhi mita deta hai. Ye bug code likhte waqt pakda.
- Band karna ho: `--no-barge-in`.

## 12. Wake word ESP32 par (on-device)

Pehle wake word NUC par tha, yaani **24×7 mic audio Wi-Fi par jaata tha**. Ab ESP32 khud sun sakta hai:

```mermaid
flowchart LR
    MT["mic_task (core 1, DSP)"] -->|copy| WT["wake_task (core 0, low prio)<br/>C MFCC + MLP"]
    WT -->|fire| MW["MSG_WAKE (type 8) server ko<br/>{score, phrase}"]
    WT -->|fire| G["mic gate khulta hai<br/>(mic_mode wake)"]
```

### 12.1 Model ESP32 par kaise jaata hai
```bash
python3 -m wakeword.train dataset/ --phrase "hey araham" --features mfcc -o hey_araham.npz
python3 -m wakeword.export_c hey_araham.npz -o ../02_firmware_drivers/network/components/wakeword/ww_model.h
# phir firmware build + flash (ya OTA)
```
- `export_c.py` → C header: mel bin edges, mu/sd, teen Dense layers, threshold. Sab `const`, to **flash mein** (44 KB), DRAM mein nahi.
- Sirf `--features mfcc` model chalta hai. Embedding model ko 2 ONNX networks + PSRAM chahiye, aur DevKit V1 (WROOM-32) mein PSRAM nahi hai. Isi wajah se Espressif ka ESP-SR WakeNet bhi is board par nahi chalta (woh PSRAM maangta hai).

### 12.2 C = Python? (`ondevice_test/`)
Firmware wala **wahi C file** PC par compile karke python detector se compare kiya:
```bash
python3 ondevice_test/compare.py        # → compare_report.json
```
| | |
|---|---|
| decisions compare hue | 1374 |
| max score farq | **0.0014** (mean 0.000008) |
| detections | python 6/24, C 5/24 (ek score threshold ke bilkul paas tha) |

Farq kyun hai: python har window ke shuru mein pre-emphasis naye sire se karta hai, C continuous stream par. Aur float order alag hai. Timing exact match ki: frame starts 160 ke multiple, decision har 1280 samples par, same 98 frames.

**Detection 5/24 kam hai.** Iski wajah model hai (espeak synthetic data, MFCC), C code nahi. Asli recordings (section 6) se train karke export karo.

### 12.3 Privacy mode
```
micmode wake        # server CLI: ESP32 ab kuch nahi bhejta jab tak chip ka wake word na aaye
wakecfg on 0.9      # chip detector on, threshold 0.9
gate open|close     # haath se gate (push-to-talk)
```
Gate wake ke baad 4 s khula rehta hai, VAD speech sune to 1 s aur badhta hai, max 10 s. Assistant command khatam hote hi `mic_gate false` bhejta hai.

### 12.4 Cost
- RAM: ~19.6 KB static (sample ring, 98×13 MFCC ring, FFT tables, scratch) + 4 KB stream buffer + 4 KB stack. Firmware DRAM 73% → 84%. **Heartbeat ka `heap_min` dekhte rehna.**
- CPU: har 10 ms ek 512-FFT + 40 mel + DCT, har 80 ms ek 10.5k MAC MLP. Andaza ~1–2% (board par **naapa nahi**). Core 0 par low priority, DSP (core 1) ko disturb nahi karta.

## 13. Layer 5 brain
`--brain ai --brain-config file.json` → `05_ai_brain` (timers, alarms, MQTT devices, mausam, gaane, memory, LLM). Default `rules` = purana `engines/brain.py`. Details `05_ai_brain/README.md` mein.

```bash
python3 tests/e2e_ai_test.py     # wake → help → BARGE-IN → timer → timer khud bola   (PASS)
```

## 14. Mixer: music + aawaz ek stream mein (`engines/mixer.py`)

ESP32 ek waqt mein ek hi PCM stream bajata hai. Pehle reply ke liye gaana **pause** karna padta tha. Ab NUC par har speaker ka ek mixer hai:

```mermaid
flowchart LR
    MU["music (05 brain Player)"] --> MQ["music queue (0.5 s)"] --> G["× gain (duck ramp)"] --> SUM(("+"))
    VO["voice (TTS, ding, alarm)"] --> VQ["voice queue"] --> SUM
    SUM --> CL["clip"] --> OUT(["SPK_PCM 50 ms chunks"])
```
| Haalat | Music gain |
|---|---|
| normal | 0 dB |
| reply / ding / alarm baj raha | **−18 dB** (`--duck-db`) |
| wake ke baad sun raha hai (poore turn tak) | **−30 dB** (`--listen-duck-db`) |

- **Ramp 60 ms** (per-sample linear): achanak gain badalne se "click" aata hai.
- Music chal raha ho to voice clip ke aage 60 ms silence lagta hai, taaki pehle gaana dheema ho, phir aawaz aaye.
- **Self-pacing:** mixer real time se max 250 ms aage bhejta hai (`lookahead`). Isliye duck/barge-in ~0.25 s mein asar karta hai, poore ESP32 buffer ke baad nahi.
- `play_voice()` ek future deta hai: `True` = poora suna gaya (bhejne ka time + playout), `False` = beech mein kata (barge-in → `clear_voice()`).
- Barge-in: `clear_voice()` + ESP32 `spk_flush` + `flushed()` (pacing clock reset). Music chalta rehta hai (ducked).

**Test** (`tests/e2e_mix_test.py`, do nakli speakers): kitchen ko jo audio mila uska 440 Hz test-gaana level, har second:
```
0.48 0.48 0.48 … (gaana)  0.02 0.02 (sun raha, −30 dB)  0.06 … (reply, −18 dB + aawaz)  0.48 0.48 (wapas full)
```
Saath mein: bedroom ko 23 s gaana mila ("bedroom wale speaker par gaana chalao"), aur LLM streaming: pehla sentence LLM ke likhna khatam karne se ~2 s pehle bajne laga.

**Bug jo isi test ne pakda:** openWakeWord ka `Model.reset()` sirf score history saaf karta hai, feature buffers nahi. Reply shuru hote hi purana "hey jarvis" buffer mein tha, aur barge-in 0.99 score par galti se fire hua. `pretrained.py` ab mel + embedding buffers bhi blank state par reset karta hai.

## 15. LLM streaming playback
Brain `Reply.stream` (sentences ka async iterator) deta hai. `_think_and_speak` har sentence ko TTS karke turant mixer mein daalta hai; jab tak pehla baj raha hai, agla synth ho raha hai. Log mein `first_audio_s` = turn shuru se pehli aawaz tak ka time.

## 16. Multi-room: shared timeline (mixer `anchor`)
"Sab speakers par gaana" par Layer 5 `io.sync_group(speakers)` bulata hai:
- har speaker ka mixer music saaf karta hai, ESP32 ko `spk_flush` jaata hai, aur `anchor(T0)` (T0 = abhi + 0.9 s).
- Anchored mixer har chunk `SPK_SYNC` (absolute play time ke saath) bhejta hai, aur 0.6 s aage (`sync_lookahead`). ESP32 ka DMA ring 250 ms ka hai, plus Wi-Fi delay.
- Anchored mode mein timeline **kabhi reset nahi** hota (`max(now)` nahi lagta). Late speaker samples phenk ke wapas aata hai, baaki kamron ka time nahi hilta.
- Group ka gaana khatam hone ke 1 s baad mixer khud normal mode mein aa jaata hai.

```mermaid
flowchart LR
    P["ek Player (ffmpeg)"] -->|"same PCM"| MK["mixer kitchen<br/>anchored T0"]
    P -->|"same PCM"| MB["mixer bedroom<br/>anchored T0"]
    MK -->|"SPK_SYNC: chunk k @ T0 + k×50 ms"| EK["ESP32 kitchen"]
    MB -->|"SPK_SYNC: chunk k @ T0 + k×50 ms"| EB["ESP32 bedroom"]
```

Test: `tests/e2e_sync_test.py` (do nakli ESP32, alag clocks/drift/Wi-Fi delay): sync ke saath **max 1.54 ms**, bina sync **83 ms**.

## 17. Aage kya
1. NUC par Whisper + Piper ke asli numbers (`e2e_test.py --asr whisper:small`).
2. Apni recordings se "Hey Araham" train → `export_c` → ESP32.
3. Board par: chip wake word ka CPU time aur `heap_min` naapna.
