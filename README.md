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
    MIX -->|"Wi-Fi TCP: SPK_PCM"| SPKQ
```

| Layer | Folder | What is in it |
|---|---|---|
| 1 Hardware | `01_hardware` | parts and wiring (schematic/PCB: to do) |
| 2 Firmware & drivers | `02_firmware_drivers` | register-level I2S (polling, DMA, interrupt), bare-metal build without ESP-IDF, APLL clocks, Wi-Fi + TCP audio protocol, OTA with rollback, on-device wake word, NUC server |
| 3 Audio DSP | `03_audio_dsp` | own C library: FFT, high-pass, two-path NLMS echo canceller, Wiener noise suppression, VAD, AGC + test harness |
| 4 Speech engines | `04_speech_engines` | wake word (pre-trained + own trainable MLP, C export for the ESP32), faster-whisper, Piper TTS, assistant state machine, barge-in, music/voice mixer |
| 5 AI brain | `05_ai_brain` | Hinglish NLU, timers/alarms/reminders, own MQTT client with device state feedback, weather, local music, memory, multi-room, streaming LLM with tool calling |
| 6 Platform | `06_platform_ecosystem` | app / dashboard (to do) |

Every folder has a detailed README (written in Hinglish) explaining the design, the
numbers and the trade-offs.

## Status (honest)

| | |
|---|---|
| ESP-IDF firmware | builds with 0 warnings (ESP-IDF v5.2.2); bare-metal build with xtensa-gcc |
| DSP (on host) | noise suppression SNR 4.4 → 15.2 dB, echo cancellation ERLE 21.8 dB (27.9 dB with residual suppression), 179 µs/frame on a PC |
| Wake word | pre-trained `hey_jarvis`: 22/24 unseen voices, 0 false alarms in 16.6 min; on-chip C version matches Python (max score diff 0.0014). Own model needs real recordings |
| Full system | end-to-end tests with simulated ESP32 devices pass (wake → ASR → brain → TTS, barge-in, ducking, multi-room, LLM streaming) |
| **Not yet done** | **testing on the real hardware**, real Whisper/Piper/LLM latency on the NUC, hardware design, the app |

## Quick start (NUC)

```bash
sudo apt install espeak-ng ffmpeg
pip install numpy scipy faster-whisper openwakeword piper-tts onnxruntime
cd 02_firmware_drivers/tools
python3 speaker_server.py --plugin ../../04_speech_engines/assistant.py \
  --plugin-args "--wake hey_jarvis --asr whisper:small --tts espeak --brain ai \
                 --brain-config ../../05_ai_brain/config.example.json"
```
Firmware: `02_firmware_drivers/network` (`idf.py build flash`). Wi-Fi and server address are
set over the protocol or in `main/app_config.h`.

## Tests (no hardware needed)

```bash
python3 05_ai_brain/tests/test_brain.py          # 36 checks: NLU, MQTT, timers, memory, music, LLM
python3 04_speech_engines/tests/e2e_ai_test.py    # fake ESP32: wake, barge-in, timer
python3 04_speech_engines/tests/e2e_mix_test.py   # 2 fake speakers: ducking, multi-room, LLM streaming
python3 04_speech_engines/ondevice_test/compare.py # ESP32 wake-word C code vs Python
sh 03_audio_dsp/tests/run_tests.sh                # DSP metrics
```

## Models and licences

Models are **not** in this repository. Download them yourself:
- openWakeWord pre-trained models (their licence is non-commercial, CC BY-NC-SA 4.0)
- faster-whisper / Whisper weights (MIT)
- Piper voices (licence differs per voice, check each voice's model card)

The code in this repository is MIT licensed.
