# Kestrel: a smart speaker built from scratch

A DIY voice assistant where every layer is written by hand, from ESP32 registers up to an
LLM that controls the house. It understands Hinglish, Hindi (Devanagari) and English.

```mermaid
flowchart TD
    subgraph ESP["ESP32 DevKit V1"]
        MIC["INMP441 mic"] -->|"I2S0 + DMA"| DSP["DSP: HPF · AEC · NS · VAD · AGC"]
        DSP --> WW["on-chip wake word"]
        SPKQ["speaker stream"] -->|"DMA + I2S1"| AMP["MAX98357A + speaker"]
    end
    subgraph NUC["NUC (Python)"]
        WAKE["wake word"] --> ASR["Whisper ASR"] --> BRAIN["brain: rules + LLM tools"]
        BRAIN --> ACT["timers · alarms · MQTT devices · weather · music"]
        BRAIN --> TTS["Piper / espeak TTS"] --> MIX["mixer (music ducking)"]
    end
    DSP -->|"Wi-Fi TCP: MIC_PCM + VAD"| WAKE
    WW -->|"MSG_WAKE"| WAKE
    MIX -->|"Wi-Fi TCP: SPK_PCM / SPK_SYNC"| SPKQ
    PHONE["Phone app (PWA)"] -->|"REST + live events"| BRAIN
```

| Layer | Folder | What is in it |
|---|---|---|
| 1 Hardware | `01_hardware` | parts and wiring (schematic/PCB: to do) |
| 2 Firmware & drivers | `02_firmware_drivers` | register-level I2S (polling, DMA, interrupt), bare-metal build without ESP-IDF, APLL clocks, Wi-Fi + TCP audio protocol, OTA with rollback, on-device wake word, NUC server |
| 3 Audio DSP | `03_audio_dsp` | own C library: FFT, high-pass, two-path NLMS echo canceller, Wiener noise suppression, VAD, AGC + test harness |
| 4 Speech engines | `04_speech_engines` | wake word (pre-trained + own trainable MLP, C export for the ESP32), faster-whisper, Piper TTS, assistant state machine, barge-in, music/voice mixer |
| 5 AI brain | `05_ai_brain` | Hinglish NLU, timers/alarms/reminders, own MQTT client with device state feedback, weather, local music, memory, multi-room, streaming LLM with tool calling |
| 6 Platform | `06_platform_ecosystem` | phone app (installable PWA) + REST/SSE dashboard, Wi-Fi setup portal on the ESP32, synchronised multi-room playback |

Every folder has a detailed README (written in Hinglish) explaining the design, the
numbers and the trade-offs.

## Status (honest)

| | |
|---|---|
| ESP-IDF firmware | builds with 0 warnings (ESP-IDF v5.2.2); bare-metal build with xtensa-gcc |
| DSP (on host) | noise suppression SNR 4.4 → 15.2 dB, echo cancellation ERLE 21.8 dB (27.9 dB with residual suppression), 179 µs/frame on a PC |
| Wake word | pre-trained `hey_jarvis`: 22/24 unseen voices, 0 false alarms in 16.6 min; on-chip C version matches Python (max score diff 0.0014). Own model needs real recordings |
| Full system | end-to-end tests with simulated ESP32 devices pass (wake → ASR → brain → TTS, barge-in, ducking, multi-room, LLM streaming) |
| Multi-room sync | two simulated ESP32s (clocks 80 s apart, ±40 ppm crystals, one room 70 ms further on Wi-Fi): max 1.5 ms apart; without sync 83 ms |
| Phone app | 27/27 checks in a real headless Chrome (phone size), against simulated speakers |
| Security limits | LAN only. Dashboard: token, no HTTPS. ESP32 ↔ NUC TCP link has no login, OTA is plain HTTP: build with `sdkconfig.signed` so the ESP32 only accepts firmware signed with your key. The setup Wi-Fi is open, but only at first setup or with the BOOT button held |
| **Not yet done** | **testing on the real hardware** (incl. the Wi-Fi setup portal), real Whisper/Piper/LLM latency on the NUC, hardware design (schematic/PCB), a native app (the PWA covers it for now) |

## Quick start (NUC)

```bash
sudo apt install espeak-ng ffmpeg
pip install numpy scipy faster-whisper openwakeword piper-tts onnxruntime
cd 02_firmware_drivers/tools
python3 speaker_server.py \
  --plugin ../../04_speech_engines/assistant.py \
  --plugin-args "--wake hey_jarvis --asr whisper:small --tts espeak --brain ai \
                 --brain-config ../../05_ai_brain/config.example.json" \
  --plugin ../../06_platform_ecosystem/dashboard.py --plugin-args "--port 8080"
# open the printed http://<NUC-IP>:8080/?token=... on the phone, then "Add to Home screen"
```
Firmware: `02_firmware_drivers/network` (`idf.py build flash`). A new speaker opens the Wi-Fi
**Kestrel-Setup-XXXX**: join it with the phone and fill in Wi-Fi + NUC address. To run on
boot, see `06_platform_ecosystem/kestrel.service`.

## Tests (no hardware needed)

Needs `espeak-ng` plus `pip install numpy scipy matplotlib openwakeword faster-whisper playwright`.
Normal runs write their reports/screenshots to gitignored files (`*.local.json`,
`tests/screenshots/`, `results/plots/`). To refresh the committed ones used in the READMEs:
`KESTREL_UPDATE_DOCS=1 python3 ...`.

```bash
python3 05_ai_brain/tests/test_brain.py          # 36 checks: NLU, MQTT, timers, memory, music, LLM
python3 04_speech_engines/tests/e2e_ai_test.py    # fake ESP32: wake, barge-in, timer
python3 04_speech_engines/tests/e2e_mix_test.py   # 2 fake speakers: ducking, multi-room, LLM streaming
python3 04_speech_engines/tests/e2e_sync_test.py  # multi-room sync, with vs without
python3 06_platform_ecosystem/tests/test_dashboard.py  # phone app in headless Chrome + REST API
python3 04_speech_engines/ondevice_test/compare.py # ESP32 wake-word C code vs Python (needs tests/make_espeak_dataset.py first)
sh 03_audio_dsp/tests/run_tests.sh                # DSP metrics
```

## Models and licences

Models are **not** in this repository. Download them yourself:
- openWakeWord pre-trained models (their licence is non-commercial, CC BY-NC-SA 4.0)
- faster-whisper / Whisper weights (MIT)
- Piper voices (licence differs per voice, check each voice's model card)

The code in this repository is MIT licensed.
