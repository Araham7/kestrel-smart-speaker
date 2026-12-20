# 01_hardware

Work in progress: schematic, power supply and enclosure.

Current prototype (breadboard):

| Part | Role |
|---|---|
| ESP32 DevKit V1 (ESP-WROOM-32, no PSRAM) | audio front-end, Wi-Fi |
| INMP441 | I2S MEMS microphone (I2S0, RX) |
| MAX98357A | I2S class-D amplifier (I2S1, TX) |
| 4–8 Ω speaker | output |
| Intel NUC | server: wake word, ASR, TTS, brain |

Pin mapping is in `02_firmware_drivers/README.md`.
