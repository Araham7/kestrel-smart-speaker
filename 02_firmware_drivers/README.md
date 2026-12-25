# 02_firmware_drivers — Firmware & Drivers Layer

ESP32 ke I2S controllers ka **register-level driver**: INMP441 mic se audio padhna (I2S0, RX) aur MAX98357A amplifier se speaker chalana (I2S1, TX).

**Board:** ESP32 DevKit V1 (ESP-WROOM-32)
**Reference:** ESP32 Technical Reference Manual (TRM) **v5.9**. Neeche jahan "TRM p.XXX" likha hai, woh isi version ke page numbers hain.

> **Dhyaan:** Ye saara code gcc `-Wall -Wextra` pe bina warning ke compile hota hai, lekin **abhi tak hardware pe test nahi hua hai.** Jahan koi baat TRM se verify nahi hui, wahan **[UNVERIFIED]** likha hai.

---

## Status

| Part | Status |
| --- | --- |
| I2S0 RX (INMP441 mic): registers, 16 kHz clock, RX config, GPIO routing, FIFO read | Code done, `polling/` ESP-IDF v5.2.2 se build pass (0 warnings), hardware pe test nahi hua |
| I2S1 TX (MAX98357A amp): clock, TX config, GPIO routing, FIFO write, beep | Code done, hardware pe test nahi hua |
| APLL clock (16 / 22.05 / 32 / 44.1 / 48 kHz, jitter-free) | Code done (`esp32_apll.h`): ROM ke analog-I2C routine se. Bare-metal mein Xtensa gcc se build hota hai. Hardware pe test nahi hua, values **[UNVERIFIED]** |
| DMA (I2S0 RX + I2S1 TX): descriptor ring, LC_CONF, IN/OUT_LINK, EOF handling | Code done (Stage 5), ESP-IDF v5.2.2 se build pass (0 warnings), hardware pe test nahi hua |
| Interrupts (DMA + ISR, interrupt matrix mapping, FreeRTOS queues) | Code done (Stage 6), ESP-IDF v5.2.2 se build pass (0 warnings), hardware pe test nahi hua |
| Bare-metal (ESP-IDF/FreeRTOS ke bina: apna startup, vector table, ISR, watchdog, PLL, UART) | Code done (Stage 7). `xtensa-esp32-elf-gcc 13.2` se **0 warnings ke saath build hota hai**, `esptool` image valid. Hardware pe test nahi hua |
| Layer-3 DSP (AEC, noise suppression, VAD, AGC) mic path mein (`network/components/audio_dsp`) | Code done, ESP-IDF v5.2.2 se build pass (0 warnings). Boot chirp se echo delay calibration. Details: `03_audio_dsp/README.md`. Hardware pe test nahi hua |
| Wi-Fi + TCP audio link + device management + OTA + boot (`network/`) | Code done (Stage 8). **ESP-IDF v5.2.2 se build pass, 0 warnings** (firmware 916 KB, OTA slot 1.875 MB ka 48%). NUC server + fake device ke saath protocol **test ho gaya**. Hardware pe test nahi hua |

## Wiring

| Device | Pin | ESP32 DevKit V1 |
| --- | --- | --- |
| INMP441 | SCK / WS / SD | D18 / D19 / D23 |
| INMP441 | VDD / GND / L/R | 3V3 / GND / GND |
| MAX98357A | BCLK / LRC / DIN | D21 / D22 / TX2 (GPIO17) |
| MAX98357A | VIN / GND | VIN (5V) / GND |
| MAX98357A | GAIN / SD | khula (open) |
| Speaker | + / − | amplifier ke + / − (kabhi GND se mat jodna) |

## Folder structure

Polling aur DMA code **do alag folders** mein hain. Har folder apne aap mein poora hai: usme wo saari files hain jo us version ko chahiye, aur ek `CMakeLists.txt`. Kisi bhi ek folder ko seedha ESP-IDF project ka `main/` folder bana sakte ho.

```
02_firmware_drivers/
├── README.md
├── polling/            <- Stage 1-4: CPU khud FIFO padhta/likhta hai (bring-up / pehla test)
│   ├── CMakeLists.txt
│   ├── main.c
│   ├── i2s_rx_read.h       (polling-only)
│   ├── max98357a.h         (polling-only)
│   └── + common files
├── dma/                <- Stage 5: DMA ring buffers, CPU flag ko poll karta hai
│   ├── CMakeLists.txt
│   ├── main.c
│   ├── i2s_dma.h           (dma-only)
│   ├── i2s_rx_dma.h        (dma-only)
│   ├── max98357a_dma.h     (dma-only)
│   └── + common files
├── interrupt/          <- Stage 6: DMA + interrupts (ISR) on ESP-IDF + FreeRTOS
│   ├── CMakeLists.txt
│   ├── main.c
│   ├── esp32_intr_matrix.h (interrupt-only)
│   ├── i2s_audio_isr.h     (interrupt-only)
│   ├── i2s_dma.h, i2s_rx_dma.h, max98357a_dma.h  (dma/ jaisi same copy)
│   └── + common files
└── baremetal/          <- Stage 7: wahi audio path, ESP-IDF aur FreeRTOS BILKUL NAHI
    ├── Makefile            (sirf gcc + esptool)
    ├── esp32_baremetal.ld  (apna linker script)
    ├── vectors.S           (apna vector table + Level-1 ISR entry, assembly)
    ├── main.c              (call_start_cpu0 entry, memset/memcpy, main loop)
    ├── soc_init.h          (watchdogs off, BBPLL 320 MHz, delay)
    ├── uart_print.h        (UART0 pe text, printf ke bina)
    ├── xtensa_cpu.h        (VECBASE, INTENABLE, WAITI, CCOUNT ... inline asm)
    ├── audio_irq.h         (ISR + lock-free ring buffers)
    ├── esp32_apll.h        (APLL: 44.1/48 kHz speaker clock)
    └── + i2s/dma/intr-matrix headers (interrupt/ jaisi same copy)
├── network/            <- Stage 8: poora ESP-IDF project: Wi-Fi + NUC link + device mgmt + OTA
│   ├── CMakeLists.txt, partitions.csv, sdkconfig.defaults
│   ├── components/audio_dsp/  (Layer-3 DSP library, 03_audio_dsp/src ki copy)
│   └── main/
│       ├── main.c          (boot order)
│       ├── audio.c/.h      (Stage 6 driver -> stream buffers, volume, beep, rate change)
│       ├── wifi.c/.h       (station mode, auto-reconnect)
│       ├── link.c/.h       (TCP client, framing, rx/tx tasks)
│       ├── proto.h         (wire protocol: 12-byte header + payload)
│       ├── device.c/.h     (NVS settings, hello/heartbeat JSON, commands)
│       ├── ota_update.c/.h (HTTP OTA, rollback)
│       ├── app_config.h    (pehli boot ki default settings)
│       └── + Stage 6 driver headers + esp32_apll.h
└── tools/              <- PC/NUC side
    ├── speaker_server.py   (NUC server: commands, mic recording, WAV play, OTA file server)
    ├── fake_device.py      (bina hardware ke ESP32 ki nakal, server test karne ke liye)
    └── apll_calc.py        (APLL settings calculator)
```

**Common files** (dono folders mein **bilkul same copy**, ek mein badlo toh doosre mein bhi badalna):

| File | Kya karti hai |
| --- | --- |
| `i2s_registers.h` | I2S register offsets + saare bits/masks (TRM Ch.22), DMA wale registers bhi |
| `esp32_gpio_matrix.h` | GPIO matrix, IO_MUX, DPORT clock gating, pin-route helper functions |
| `i2s_clock_16k.h` | 16 kHz clock (PLL_F160M): N=19, b=17, a=32, M=8; RX clock set function |
| `i2s_apll_16k.h` | 16 kHz via APLL, sirf values (register address TODO) |
| `i2s_rx_config.h` | RX: master, Philips, 32-bit single channel |
| `i2s_tx_config.h` | TX: clock + master, Philips, 32-bit dual channel |

**Sirf `polling/` mein:**

| File | Kya karti hai |
| --- | --- |
| `i2s_rx_read.h` | I2S0 mic init + FIFO se polling read |
| `max98357a.h` | I2S1 amp init + FIFO mein polling write + 1 kHz beep |
| `main.c` | Test app: beep + mic level, optional loopback |

**Sirf `dma/` mein:**

| File | Kya karti hai |
| --- | --- |
| `i2s_dma.h` | DMA descriptor struct, ring banana, DMA reset/enable |
| `i2s_rx_dma.h` | I2S0 mic DMA init + "agla bhara buffer do" function |
| `max98357a_dma.h` | I2S1 amp DMA init + "khaali buffer do / bharo" functions |
| `main.c` | Test app: beep + mic level, optional loopback (DMA se) |

**Sirf `interrupt/` mein:**

| File | Kya karti hai |
| --- | --- |
| `esp32_intr_matrix.h` | DPORT interrupt matrix: source → CPU interrupt map karna, free CPU interrupt dhoondhna |
| `i2s_audio_isr.h` | ISR, FreeRTOS queues, poora setup; `audio_mic_get()` / `audio_amp_get_free()` |
| `main.c` | Test app: beep + mic level + drops/errors, optional loopback (busy-wait bilkul nahi) |

**Kaunsa pehle chalana hai?** `polling/` → `dma/` → `interrupt/` → `network/`. `baremetal/` alag raasta hai (ESP-IDF ke bina, Wi-Fi nahi), uska build alag hai (Section 12C). Smart speaker ka asli firmware `network/` hai. Pehla simple hai (wiring aur I2S config check), aakhri wala final version hai jo aage use hoga.


---

## Table of Contents

1. [Big Picture](#1-big-picture)
2. [I2S Basics](#2-i2s-basics)
3. [ESP32 ke I2S Controllers](#3-esp32-ke-i2s-controllers-i2s0--i2s1)
4. [Register-Level C Basics](#4-register-level-c-basics)
5. [DPORT Clock Gating + Reset](#5-dport-clock-gating--reset)
6. [GPIO Matrix + IO_MUX](#6-gpio-matrix--io_mux)
7. [Clock Math](#7-clock-math-step-by-step)
8. [Har Register ka Detail](#8-har-register-ka-detail)
9. [RX Path (Mic) Walkthrough](#9-rx-path-mic-walkthrough)
10. [TX Path (Speaker) Walkthrough](#10-tx-path-speaker-walkthrough)
11. [main.c Walkthrough](#11-mainc-walkthrough)
12. [Known Limitations](#12-known-limitations)
12A. [Stage 5: DMA](#12a-stage-5-dma)
12B. [Stage 6: Interrupts](#12b-stage-6-interrupts)
12C. [Stage 7: Bare-metal (bina ESP-IDF)](#12c-stage-7-bare-metal-bina-esp-idf)
12D. [APLL: 44.1 / 48 kHz](#12d-apll-441--48-khz)
12E. [Stage 8: Wi-Fi, NUC link, device management, boot, OTA](#12e-stage-8-wi-fi-nuc-link-device-management-boot-ota)
12F. [Layer-3 DSP firmware mein](#12f-layer-3-dsp-firmware-mein)
13. [Build / Flash (ESP-IDF)](#13-build--flash-esp-idf)
14. [Troubleshooting](#14-troubleshooting)
15. [Pending Work](#15-pending-work)
16. [Interview Q&A](#16-interview-qa)
17. [Glossary](#17-glossary)

---

## 1. Big Picture

### Smart speaker ke 6 layers

| # | Folder | Kaam |
| --- | --- | --- |
| 1 | `01_hardware` | Board, mic, amplifier, speaker, power, PCB |
| 2 | **`02_firmware_drivers`** | **Hardware se baat karne wala low-level C code (yahi folder)** |
| 3 | `03_audio_dsp` | Noise hataana, echo cancel, beamforming, VAD |
| 4 | `04_speech_engines` | Wake word, ASR (speech → text), TTS (text → speech) |
| 5 | `05_ai_brain` | Command ka matlab samajhna (NLU), jawab decide karna |
| 6 | `06_platform_ecosystem` | Smart home control, OTA, device-to-device protocol |

Layer 2 sabse neeche ka software hai. Upar ki saari layers isi pe tiki hain: agar mic se sahi samples nahi aaye, toh wake word, ASR, kuch bhi kaam nahi karega.

### Data flow

```mermaid
flowchart LR
    V(("Awaaz")) --> MIC["INMP441 mic"]
    MIC -->|"I2S: SCK, WS, SD"| RX["ESP32 I2S0 (RX)"]
    RX -->|FIFO| CPU["CPU / RAM"]
    CPU -->|"Layer 3-5: DSP, ASR, AI, TTS"| TX["ESP32 I2S1 (TX)"]
    TX -->|"I2S: BCLK, LRC, DIN"| AMP["MAX98357A amp"]
    AMP --> SPK["Speaker"]
```

- **INMP441** khud ADC hai: andar hi awaaz ko 24-bit digital mein badal ke I2S pe bhejta hai.
- **MAX98357A** khud DAC + Class-D amplifier hai: I2S digital data leke seedha speaker chala deta hai.
- ESP32 ka kaam: dono taraf **clock dena (master)**, aur data FIFO se padhna/likhna.

---

## 2. I2S Basics

**I2S (Inter-IC Sound)** ek serial bus hai jo do chips ke beech digital audio bhejne ke liye bana hai. Isme 3 main lines hoti hain:

| Line | Dusre naam | Kaam |
| --- | --- | --- |
| **BCK** | SCK, BCLK, bit clock | Har bit ke liye ek clock pulse |
| **WS** | LRCLK, LRC, word select | Batata hai abhi Left channel chal raha hai ya Right. Iski frequency = sample rate (fs) |
| **SD** | DIN, DOUT, serial data | Asli audio bits |

### Frame aur slot

- **Slot:** ek channel (L ya R) ka ek sample, jaise 32 bits.
- **Frame:** ek poora WS cycle = Left slot + Right slot.
- Isliye: **f_BCK = fs × bits_per_slot × 2**.
  - Hamara case: 16000 × 32 × 2 = **1.024 MHz**.

### Philips standard (TRM Sec 22.4.1.1, p.419)

- WS badalne ke **1 BCK baad** data ka pehla bit aata hai (1-BCK delay).
- Data **MSB first** jaata hai (sabse bada bit pehle).
- WS = 0 → Left channel, WS = 1 → Right channel.
- ESP32 mein Philips mode ke liye `I2S_RX_MSB_SHIFT` / `I2S_TX_MSB_SHIFT` = 1 karna padta hai (TRM p.419).

### Master vs Slave

- **Master:** BCK aur WS khud banata hai (output karta hai).
- **Slave:** BCK aur WS bahar se leta hai.
- Hamare setup mein **ESP32 dono taraf master hai**. INMP441 aur MAX98357A dono slave hain: woh sirf ESP32 ke diye clock pe chalte hain.

### INMP441 ke liye 32-bit slot kyun?

- INMP441 **24-bit** data deta hai, lekin har channel ke liye **64 SCK cycles per WS** (yaani 32-bit slot) expect karta hai. 24 bits ke baad baaki 8 bits zero hote hain. [Ye "64 cycles" wali baat INMP441 datasheet ki hai, TRM ki nahi.]
- INMP441 datasheet: SCK 0.5–3.2 MHz, WS (fs) 7.8–50 kHz. Hamara 1.024 MHz / 16 kHz dono range mein hai.
- Isliye `BITS_MOD = 32` rakha hai.

---

## 3. ESP32 ke I2S Controllers (I2S0 / I2S1)

TRM Ch.22 kehta hai: ESP32 mein **2 I2S controllers** hain, I2S0 aur I2S1. Dhyaan do: ye 2 "registers" nahi, 2 alag **modules** hain. Har module ke andar dozens of registers hain.

| | I2S0 | I2S1 |
| --- | --- | --- |
| Base address | `0x3FF4_F000` | `0x3FF6_D000` |
| On-chip DAC/ADC mode | Haan | Nahi |
| PDM | Haan | Nahi |
| FIFO | TX aur RX dono 32-bit wide × 64 depth | Same |
| Clock (CLKM, SAMPLE_RATE) | Apna | Apna |
| DMA channel | Apna | Apna |

Source: base addresses TRM memory map (Ch.3) aur I2S register summary (p.430); DAC/ADC/PDM aur FIFO size TRM Ch.22 overview.

**Dono ka register layout same hai**, sirf base alag hai. Isliye code mein har function `base` parameter leta hai: `i2s_rx_config(I2S0_BASE)`.

### Mic I2S0 pe, amp I2S1 pe kyun?

1. **Dono ek saath chalein:** mic sunta rahe aur speaker bolta rahe (barge-in, echo cancellation ke liye zaroori).
2. **Alag clock:** mic 16 kHz pe aur music 44.1/48 kHz pe ek hi waqt chal sakta hai, kyunki dono controller ka clock alag hai.
3. I2S0 special modes (DAC/ADC/PDM) wala hai; future mein agar unki zaroorat padi toh flexibility rahegi. Abhi ke liye simple choice: I2S0 = input, I2S1 = output.

---

## 4. Register-Level C Basics

### `volatile` kyun?

```c
#define I2S_REG(base, off)  (*(volatile uint32_t *)(uintptr_t)((base) + (off)))
```

- Hardware register memory jaisa dikhta hai, lekin uski value **hardware khud badal sakta hai** (jaise FIFO ka data, interrupt flags).
- `volatile` compiler ko bolta hai: "is address ko har baar asli memory se padho/likho, cache mat karo, optimize karke hata mat do."
- Bina `volatile` ke `while (!(flag))` jaise loop compiler hamesha ke liye infinite bana sakta hai.

### base + offset macro

- `base` = controller ka start address (`0x3FF4F000`).
- `off` = register ka offset (jaise `CONF` = `0x08`).
- `base + off` = asli address → pointer bana ke dereference.
- Example: `I2S_REG(I2S0_BASE, I2S_CONF_OFF)` = address `0x3FF4F008` ka register.

### `uintptr_t` cast kyun?

- Integer ko pointer mein badalne ka safe tarika `uintptr_t` hai (ye pointer jitna bada integer type hai).
- ESP32 pe pointer 32-bit hai, lekin PC (64-bit) pe compile check karte waqt bina cast ke warning aati thi. `uintptr_t` se dono jagah clean.

### Read-Modify-Write (RMW)

Register mein bahut saare alag fields hote hain. Ek field badalna ho toh baaki ko chhedna nahi chahiye:

```c
uint32_t v = I2S_REG(base, I2S_CONF_OFF);   // 1. Read
v &= ~(I2S_RX_SLAVE_MOD | I2S_RX_MONO);      // 2. Modify: bits clear
v |=  I2S_RX_MSB_SHIFT;                      //    Modify: bits set
I2S_REG(base, I2S_CONF_OFF) = v;             // 3. Write
```

**Poora register overwrite kyun nahi?** Kyunki usme TX ke bits bhi hain, reserved bits bhi hain. Agar `= I2S_RX_MSB_SHIFT` likh diya toh baaki sab bits 0 ho jaayenge, aur TX side ya reset defaults (jaise `FIFO_CONF` ka `DSCR_EN=1`, `DATA_NUM=32`) bigad jaayenge.

### `_S` (shift) aur `_M` (mask) pattern

Multi-bit field ke liye do define hote hain:

```c
#define I2S_CLKM_DIV_NUM_S   0              // field kis bit se shuru hota hai
#define I2S_CLKM_DIV_NUM_M   (0xFFu << 0)   // field ke saare bits = 1
```

Field set karna:

```c
v &= ~I2S_CLKM_DIV_NUM_M;            // purani value mitao
v |= (19u << I2S_CLKM_DIV_NUM_S);    // nayi value sahi jagah daalo
```

Field padhna:

```c
n = (v & I2S_RX_DATA_NUM_M) >> I2S_RX_DATA_NUM_S;
```

Single-bit field ke liye sirf ek define: `#define I2S_RX_START (1u << 5)`.

### W1TS / W1TC registers

- **W1TS = Write 1 To Set**, **W1TC = Write 1 To Clear**.
- `GPIO_ENABLE_W1TS_REG = (1 << 18)` sirf GPIO18 ka output enable ON karta hai, baaki pins ko chhede bina.
- Fayda: RMW ki zaroorat nahi, aur **atomic** hai (beech mein koi interrupt aake doosra bit badal de, woh problem nahi).
- Addresses (TRM Ch.6 register summary): `GPIO_ENABLE_REG` 0x3FF44020, `W1TS` 0x3FF44024, `W1TC` 0x3FF44028. Ye sirf GPIO 0–31 ke liye hain; 32–39 ke liye `GPIO_ENABLE1_*` alag hai. Hamare saare pins 31 se neeche hain.

---

## 5. DPORT Clock Gating + Reset

Power bachane ke liye ESP32 by default bahut saare peripherals ka **clock band** rakhta hai. Kisi peripheral ke register chalane se pehle uska clock ON karna padta hai.

| Register | Address | Kaam |
| --- | --- | --- |
| `DPORT_PERIP_CLK_EN_REG` | `0x3FF000C0` | Bit = 1 → us module ka clock ON |
| `DPORT_PERIP_RST_EN_REG` | `0x3FF000C4` | Bit = 1 → module reset mein; 0 → reset se bahar |

Bits (TRM Register 12.19 / 12.20, p.255–256):

- **Bit 4 = I2S0**
- **Bit 21 = I2S1**

Code:

```c
REG32(DPORT_PERIP_CLK_EN_REG) |=  DPORT_I2S0_BIT;   // clock ON
REG32(DPORT_PERIP_RST_EN_REG) |=  DPORT_I2S0_BIT;   // reset assert
REG32(DPORT_PERIP_RST_EN_REG) &= ~DPORT_I2S0_BIT;   // reset release
```

**Reset pulse kyun?** Taaki module ek known clean state (reset values) se shuru ho, chahe pehle bootloader ya kisi aur code ne kuch bhi set kiya ho.

---

## 6. GPIO Matrix + IO_MUX

### Ye kyun chahiye?

ESP32 mein I2S ke liye koi "fixed" pin nahi hai. Peripheral ke signals (jaise I2S0 ka BCK) andar ek **switchboard** se kisi bhi GPIO pe bheje ja sakte hain. Ye switchboard hai **GPIO matrix**. Uske baad pin pe ek aur selector hai, **IO_MUX**, jo decide karta hai ki pin GPIO matrix se juda hai ya kisi dedicated function se.

TRM Sec 6.2 (input, p.117) aur 6.3 (output, p.118–119).

```mermaid
flowchart LR
    S["Peripheral signal"] --> G["GPIO matrix"] --> M["IO_MUX (MCU_SEL = 2)"] --> P["Pin"]
```

### Signal indices (TRM Ch.6 signal table)

| Signal | Index | Direction | Use |
| --- | --- | --- | --- |
| `I2S0I_BCK_out` | 27 | Output | Mic SCK (RX master BCK) |
| `I2S0I_WS_out` | 28 | Output | Mic WS |
| `I2S0I_DATA_in15` | 155 | Input | Mic SD |
| `I2S1O_BCK_out` | 24 | Output | Amp BCLK |
| `I2S1O_WS_out` | 26 | Output | Amp LRC |
| `I2S1O_DATA_out23` | 189 | Output | Amp DIN |

**Naming samjho:** `I2S0I_BCK_out` = I2S0 ka, **I**nput (receive) unit ka, BCK, jo module se **out** jaata hai. RX master mode mein bhi BCK output hota hai, kyunki clock ESP32 deta hai.

### Data_in[15] / Data_out[23] rule

TRM Table 22.1-1: I2S mode mein **serial data input `I2SnI_Data_in[15]` pe** aata hai, aur **serial data output `I2SnO_Data_out[23]` pe** jaata hai. Baaki data lines (in0–in14, out0–out22) LCD/camera parallel mode ke liye hain. Isliye index 155 (in15) aur 189 (out23) use kiye.

### Output route karna: `gpio_matrix_out()`

TRM Sec 6.3.2 ke steps:

1. `GPIO_FUNCn_OUT_SEL_CFG_REG` (address `0x3FF44530 + 4×n`, n = GPIO number):
   - `OUT_SEL` (bits 8:0) = signal index (jaise 27).
   - `OEN_SEL` (bit 10) = 1 → output enable `GPIO_ENABLE_REG` se lo (peripheral se nahi).
2. `GPIO_ENABLE_W1TS_REG` mein pin ka bit set → output driver ON.
3. `IO_MUX_x_REG` mein `MCU_SEL` (bits 14:12) = **2** → pin GPIO matrix se jud gaya. Function 2 har pin ke liye GPIO hai (TRM p.119). Pull-up/pull-down off.

### Input route karna: `gpio_matrix_in()`

TRM Sec 6.2.2 ke steps:

1. `GPIO_FUNCy_IN_SEL_CFG_REG` (address `0x3FF44130 + 4×y`, **y = signal index**, pin number nahi):
   - `IN_SEL` (bits 5:0) = GPIO number (jaise 23).
   - `SIG_IN_SEL` (bit 7) = 1 → signal GPIO matrix se aaye.
2. Pin ka output band karo: `OUT_SEL = 256` + `OEN_SEL = 1`, aur `GPIO_ENABLE_W1TC` se output driver OFF.
   - **256 ka matlab:** TRM Register 6.32 ke hisaab se 256 "koi peripheral nahi, plain GPIO_OUT bit" select karta hai. Isse koi peripheral galti se is pin pe drive nahi karega.
3. `IO_MUX_x_REG`: `MCU_SEL = 2` aur **`FUN_IE` (bit 9) = 1** → input enable. Iske bina pin ka signal andar aayega hi nahi.

Dhyaan do: input mein register **signal** ke number se chunte hain (`FUNC155_IN_SEL`), output mein **pin** ke number se (`FUNC18_OUT_SEL`).

### IO_MUX_x_REG bits (TRM Register 6.34, p.149)

| Bits | Field | Matlab |
| --- | --- | --- |
| 14:12 | MCU_SEL | Function select (2 = GPIO) |
| 11:10 | FUN_DRV | Drive strength |
| 9 | FUN_IE | Input enable |
| 8 | FUN_WPU | Pull-up |
| 7 | FUN_WPD | Pull-down |
| 6:0 | MCU_* / SLP_SEL | Sleep mode settings (hum use nahi karte) |

IO_MUX addresses (TRM Table 6.12-2): GPIO17 `0x3FF49050`, GPIO18 `0x3FF49070`, GPIO19 `0x3FF49074`, GPIO21 `0x3FF4907C`, GPIO22 `0x3FF49080`, GPIO23 `0x3FF4908C`. Dhyaan do: ye addresses GPIO number ke order mein **nahi** hain, isliye table se hi lene padte hain.

### Ye pins hi kyun chune?

| Avoid kiya | Kyun |
| --- | --- |
| GPIO 0, 2, 5, 12, 15 | **Strapping pins**: boot ke waqt inki level se boot mode tay hota hai; mic/amp jode toh boot gadbad ho sakta hai |
| GPIO 6–11 | Internal **SPI flash** se jude hain, chhoona hi nahi |
| GPIO 25–27, 32–39 jaise | **RTC/analog** pins: inme RTC IO mux ki extra setting ho sakti hai; simple rakhne ke liye bache |
| GPIO 34–39 | Sirf input, output nahi kar sakte |

Chune hue: **18, 19, 23** (mic), **21, 22, 17** (amp). Ye sab normal digital pins hain.

**GPIO17 note:** DevKit V1 pe **ESP-WROOM-32** module hota hai, jisme GPIO17 free hai (board pe "TX2" likha hota hai). **WROVER** module mein GPIO16/17 PSRAM ke liye use hote hain; wahan DIN ka pin aur uska IO_MUX register badalna padega.

---

## 7. Clock Math Step by Step

### Formulas (TRM Sec 22.3, Figure 22.3-1)

```
f_i2s = f_pll / (N + b/a)        N = CLKM_DIV_NUM (≥ 2), b = CLKM_DIV_B, a = CLKM_DIV_A
f_BCK = f_i2s / M                M = TX/RX_BCK_DIV_NUM (≥ 2)
fs    = f_BCK / (bits × 2)       [ye standard I2S rule hai, TRM ke clock section mein nahi likha]
```

- `f_pll` = by default **PLL_F160M (160 MHz)**; `CLKA_ENA = 1` karne pe APLL.

### Worked example: 16 kHz, 32-bit slot

1. Chahiye: fs = 16 000 Hz, bits = 32, 2 channels
   → f_BCK = 16 000 × 32 × 2 = **1 024 000 Hz**
2. M = **8** choose kiya
   → f_i2s = 1.024 MHz × 8 = **8.192 MHz**
3. N + b/a = 160 MHz / 8.192 MHz = **19.53125**
   → 19.53125 = 19 + 0.53125 = 19 + **17/32**
   → **N = 19, b = 17, a = 32**
4. Check (code se calculate kiya): f_i2s = 160e6 / 19.53125 = 8 192 000 Hz, f_BCK = 1 024 000 Hz, **fs = 16 000.000 Hz exact**.

Limits check: N=19 ≥ 2 ✔, M=8 ≥ 2 ✔, a=32 aur b=17 dono 6-bit field (max 63) mein ✔, bits=32 bhi 6-bit `BITS_MOD` field mein ✔.

### Fractional divider ka jitter

- 160 MHz ko 19.53125 se divide karna asal mein "kabhi 19, kabhi 20 se divide" karke average nikalna hai. Average sahi hota hai, lekin har clock edge thoda aage-peeche hota hai = **jitter**.
- TRM Sec 22.3 ka notice: PLL_F160M ko fraction se divide karna recommended nahi; **high-quality audio ke liye APLL use karo**.
- Speech recognition ke liye ye jitter chalta hai. Hi-fi music ke liye APLL better hai.

### APLL (Audio PLL), TRM Ch.7, p.170

```
f_out = f_xtal × (sdm2 + sdm1/2^8 + sdm0/2^16 + 4) / (2 × (odiv + 2))

Constraint: 350 MHz < f_xtal × (sdm2 + sdm1/2^8 + sdm0/2^16 + 4) < 500 MHz
Ranges: sdm0 0–255, sdm1 0–255, sdm2 0–63, odiv 0–31, f_xtal usually 40 MHz
```

Target: **f_out = 16.384 MHz**, phir I2S mein N=2, b=0, a=1 → f_i2s = 8.192 MHz, M=8 → f_BCK 1.024 MHz → fs 16 kHz.

Har valid odiv try kiya (script se):

| odiv | sdm2 | sdm1 | sdm0 | f_out error |
| --- | --- | --- | --- | --- |
| **9** | **5** | **2** | **222** | **0.09 Hz** |
| 10 | 5 | 212 | 149 | 2.4 Hz |
| 11 | 6 | 166 | 76 | 4.4 Hz |

odiv = 9 sabse accurate: numerator = 16.384 MHz × 2 × 11 = **360.448 MHz** (350–500 range mein ✔).

**Limitations:**
- TRM: sdm0/sdm1 **ESP32 revision 0** pe available nahi.
- TRM sirf formula aur `RTC_CNTL_PLLA_FORCE_PU/PD` deta hai. **sdm0/1/2 aur odiv kis register mein likhne hain, ye TRM mein nahi hai** (ye internal analog registers hain). Isliye ye part **TODO** hai; guess nahi kiya.

### 16 kHz hi kyun?

- **Nyquist:** fs pe sirf fs/2 tak ki frequency record hoti hai → 16 kHz = 8 kHz tak.
- **Speech band:** pitch ~85–255 Hz, vowels ke formants ~300 Hz–3.5 kHz, "s/sh/f" jaise consonants 4–8 kHz tak. Sab 8 kHz ke andar.
- **8 kHz (telephone) kam hai:** sirf 4 kHz tak → "s" aur "f" mein farak mushkil.
- **44.1/48 kHz zyada hai:** 3 guna data, speech accuracy mein khaas fayda nahi.
- **Models:** bade speech datasets aur models (jaise Whisper) 16 kHz audio pe chalte hain.
- **Hindi:** ट/ड (retroflex), ख/घ (aspirated), श/स sab ki zaroori energy 8 kHz ke andar hai. Hindi support ASR model se aata hai, sample rate se nahi.
- **INMP441:** frequency response 60 Hz–15 kHz, aur max fs ~50 kHz; toh ~32 kHz se upar ka koi fayda hi nahi.

---

## 8. Har Register ka Detail

Saare offsets I2S base se (TRM register summary p.430).

### `I2S_CONF_REG` (0x08), TRM p.433

| Bit | Field | Hum kya set karte hain |
| --- | --- | --- |
| 0 / 1 | TX_RESET / RX_RESET | Pulse (1 phir 0) |
| 2 / 3 | TX_FIFO_RESET / RX_FIFO_RESET | Pulse |
| 4 / 5 | TX_START / RX_START | Last mein 1 = shuru |
| 6 / 7 | TX_SLAVE_MOD / RX_SLAVE_MOD | 0 = master |
| 8 / 9 | TX_RIGHT_FIRST / RX_RIGHT_FIRST | 0 = left pehle |
| 10 / 11 | TX_MSB_SHIFT / RX_MSB_SHIFT | **1 = Philips** |
| 12 / 13 | TX_SHORT_SYNC / RX_SHORT_SYNC | 0 (reset pe 1 hota hai) |
| 14 / 15 | TX_MONO / RX_MONO | 0 (reset pe 1 hota hai) |
| 16 / 17 | TX_MSB_RIGHT / RX_MSB_RIGHT | 0 |
| 18 | SIG_LOOPBACK | Untouched |

Reset value mein sirf bits 12–15 = 1 hain. Isliye SHORT_SYNC aur MONO ko explicitly clear karna zaroori hai.

### `I2S_FIFO_CONF_REG` (0x20), TRM p.439

| Bits | Field | Value |
| --- | --- | --- |
| 5:0 | RX_DATA_NUM | Default 32 = "almost full" threshold |
| 11:6 | TX_DATA_NUM | Default 32 = "almost empty" threshold |
| 12 | DSCR_EN | **0 = CPU mode** (1 = DMA mode; reset pe 1 hota hai) |
| 15:13 | TX_FIFO_MOD | 2 (32-bit dual) |
| 18:16 | RX_FIFO_MOD | 3 (32-bit single) |
| 19 / 20 | TX/RX_FIFO_MOD_FORCE_EN | **Hamesha 1** (TRM aisa hi bolta hai) |

**RX FIFO modes, TRM Table 22.4-3:** 0 = 16-bit dual, 1 = 16-bit single, 2 = 32-bit dual, **3 = 32-bit single**.
**TX FIFO modes, TRM Table 22.4-1:** 0 = 16-bit dual, 1 = 16-bit single, **2 = 32-bit dual**, 3 = 32-bit single.

### `I2S_CONF_CHAN_REG` (0x2C), TRM p.440

| Bits | Field | Value |
| --- | --- | --- |
| 2:0 | TX_CHAN_MOD | 0 = dual channel (TRM Table 22.4-2) |
| 4:3 | RX_CHAN_MOD | 1 |

**TRM Table 22.4-4:** `RX_MSB_RIGHT = 0` + `RX_CHAN_MOD = 1` → single-channel FIFO modes mein "left channel + left channel", yaani sirf left channel ka data FIFO mein. INMP441 ka L/R GND pe hai → woh left channel pe bolta hai. Isliye ye combination.

**[UNVERIFIED on hardware]** Channel order ESP32 pe aksar ulta nikalta hai. Agar sirf zeros aayein, toh `RX_MSB_RIGHT = 1` try karo.

### `I2S_CLKM_CONF_REG` (0xAC), TRM p.446

| Bits | Field | Reset | Hamara value |
| --- | --- | --- | --- |
| 7:0 | CLKM_DIV_NUM (N) | 4 | 19 |
| 13:8 | CLKM_DIV_B (b) | 0 | 17 |
| 19:14 | CLKM_DIV_A (a) | 0 | 32 |
| 21 | CLKA_ENA | 0 | 0 (PLL_F160M) |

### `I2S_SAMPLE_RATE_CONF_REG` (0xB0), TRM p.447

| Bits | Field | Reset | Hamara value |
| --- | --- | --- | --- |
| 5:0 | TX_BCK_DIV_NUM (M) | 6 | 8 |
| 11:6 | RX_BCK_DIV_NUM (M) | 6 | 8 |
| 17:12 | TX_BITS_MOD | 16 | 32 |
| 23:18 | RX_BITS_MOD | 16 | 32 |

Dhyaan do: CLKM ek hi hai (TX/RX share karte hain ek controller ke andar), lekin BCK divider aur bit length TX aur RX ke alag hain. Hum ek controller pe sirf ek direction use kar rahe hain, toh koi takraav nahi.

### `I2S_FIFO_WR_REG` (0x00) / `I2S_FIFO_RD_REG` (0x04), TRM p.432

- `FIFO_WR` (write-only): yahan likha word TX FIFO mein chala jaata hai.
- `FIFO_RD` (read-only): yahan se padhne pe RX FIFO ka agla word milta hai.

### `I2S_INT_RAW_REG` (0x0C) / `I2S_INT_CLR_REG` (0x18), TRM p.434

| Bit | Flag | Matlab (TRM Sec 22.6.1) |
| --- | --- | --- |
| 0 | RX_TAKE_DATA | RX FIFO almost full → padhne ka time |
| 1 | TX_PUT_DATA | TX FIFO almost empty → likhne ka time |
| 2 | RX_WFULL | RX FIFO full → overflow ka khatra |
| 3 | RX_REMPTY | RX FIFO empty |
| 4 | TX_WFULL | TX FIFO full |
| 5 | TX_REMPTY | TX FIFO empty |
| 6 / 7 | RX_HUNG / TX_HUNG | Timeout |
| 8–16 | DMA related (IN_DONE, IN_SUC_EOF, OUT_EOF, ...) | DMA stage mein kaam aayenge; bit 10 reserved |

- **RAW** = flag set hua ya nahi (interrupt enable ho ya na ho).
- **CLR** = us bit pe 1 likho toh flag saaf.
- Hum interrupt enable nahi karte; sirf RAW ko poll karte hain.

---

## 9. RX Path (Mic) Walkthrough

### `i2s0_mic_init()` (`i2s_rx_read.h`)

1. **Clock ON + reset pulse** for I2S0 (DPORT bit 4).
2. **Pins route:**
   - GPIO18 ← BCK out (27)
   - GPIO19 ← WS out (28)
   - GPIO23 → Data_in15 (155)
3. `i2s_set_clock_16k(I2S0_BASE)`: N/b/a aur RX M/bits set.
4. `i2s_rx_config(I2S0_BASE)`: format set.
5. `INT_CLR = 0x1FFFF`: saare purane flags saaf (bits 0–16).
6. `i2s_rx_start()`: `RX_START = 1`. Ab BCK aur WS pins pe clock chalne lagta hai, aur INMP441 data bhejna shuru kar deta hai.

### `i2s_rx_config()` (`i2s_rx_config.h`)

1. `RX_RESET` + `RX_FIFO_RESET` pulse.
2. CONF: slave off (master), short sync off, mono off, MSB_RIGHT 0, right-first 0, start 0; **MSB_SHIFT = 1 (Philips)**.
3. FIFO_CONF: `RX_FIFO_MOD = 3` (32-bit single), `DSCR_EN = 0` (CPU mode), dono FORCE_EN = 1.
4. CONF_CHAN: `RX_CHAN_MOD = 1` (left channel).

### `i2s0_mic_read(buf, n, &overflow)`

```mermaid
flowchart TD
    A{"n samples mil gaye?"} -->|haan| Z(["return"])
    A -->|nahi| B["raw = INT_RAW"]
    B --> C{"RX_WFULL set?"}
    C -->|haan| D["overflow = 1"] --> E
    C -->|nahi| E{"RX_TAKE_DATA set?"}
    E -->|"nahi: data abhi kam"| A
    E -->|haan| F["chunk = RX_DATA_NUM (default 32)"]
    F --> G["chunk baar: w = FIFO_RD<br/>buf[i] = (int32_t)w >> 8"]
    G --> H["INT_CLR = TAKE_DATA | WFULL"] --> A
```

- **TAKE_DATA** tab set hota hai jab FIFO "almost full" ho, yaani threshold (`RX_DATA_NUM` = 32 words) cross ho gaya. Tab ek saath 32 words padh lete hain.
- **WFULL** ka matlab FIFO poora bhar gaya; CPU time pe nahi padh paaya, toh naye samples gir gaye (overflow).

### INMP441 data format aur `>> 8`

- INMP441 **24-bit two's complement** data **MSB first** bhejta hai, 32-bit slot ke upar wale 24 bits mein. Neeche ke 8 bits 0.
- FIFO se aaya 32-bit word:

```
bit: 31 ............ 8 | 7 ... 0
     [ 24-bit sample  ] | 00000000
```

- `(int32_t)w >> 8`:
  - Pehle `int32_t` banaya, taaki **arithmetic shift** ho: sign bit (bit 31) neeche copy hota hai.
  - 8 se right shift → asli 24-bit signed value.

**Example:**
- Word = `0xFFFFF000` → int32 = −4096 → `>> 8` = **−16** ✔ (negative bana raha)
- Word = `0x00001000` → 4096 → `>> 8` = **16** ✔
- Agar `uint32_t` pe shift karte: `0xFFFFF000 >> 8 = 0x00FFFFF0` = 16 777 200 ✘ (galat, bada positive)

Note: signed number ka right shift C standard mein "implementation-defined" hai; GCC (aur ESP-IDF ka toolchain) isme arithmetic shift karta hai.

---

## 10. TX Path (Speaker) Walkthrough

### MAX98357A ke baare mein

- I2S input leta hai, andar DAC + Class-D amplifier, seedha speaker chalata hai.
- **Mono hai:** by default L aur R ko mix karke (L+R)/2 bajata hai. Isliye hum L aur R dono mein same sample likhte hain.
- **MCLK nahi chahiye:** BCLK se khud clock bana leta hai. Isliye ESP32 se sirf 3 lines.
- [Datasheet based, TRM se nahi] Supply 2.7–5.5 V; 4 Ω speaker pe 5 V se ~3.2 W; GAIN pin open = 9 dB.

### `max98357a_init()` (`max98357a.h`)

1. I2S1 clock ON + reset pulse (DPORT **bit 21**).
2. Pins (sab output):
   - GPIO21 ← BCK out (24)
   - GPIO22 ← WS out (26)
   - GPIO17 ← Data_out23 (189)
3. `i2s_set_tx_clock_16k(I2S1_BASE)`: same N/b/a, TX M = 8, TX bits = 32.
4. `i2s_tx_config(I2S1_BASE)`: format set.
5. FIFO mein **64 words zero** (silence) pehle se bhar diye, taaki start pe kachra na baje.
6. Flags clear, `TX_START = 1`.

### `i2s_tx_config()` (`i2s_tx_config.h`)

1. `TX_RESET` + `TX_FIFO_RESET` pulse.
2. CONF: master, Philips (`TX_MSB_SHIFT = 1`), left first, mono/short-sync off.
3. FIFO_CONF: `TX_FIFO_MOD = 2` (32-bit dual), CPU mode, FORCE_EN = 1.
4. CONF_CHAN: `TX_CHAN_MOD = 0` (dual channel; TRM Table 22.4-2). Hum khud L aur R dono words likhte hain.

### `max98357a_write(pcm, n)`

```mermaid
flowchart TD
    A{"n samples bhej diye?"} -->|haan| Z(["return"])
    A -->|nahi| B{"TX_PUT_DATA set?"}
    B -->|"nahi: FIFO abhi bhara"| A
    B -->|haan| C["room = TX_DATA_NUM (default 32 words)"]
    C --> D["har sample: w = (uint16_t)pcm[i] << 16<br/>FIFO_WR = w (Left)<br/>FIFO_WR = w (Right)"]
    D --> E["INT_CLR = TX_PUT_DATA"] --> A
```

- **PUT_DATA** tab set hota hai jab TX FIFO "almost empty" ho, yaani nayi jagah ban gayi.
- Ek baar mein 32 words = 16 stereo frames likhte hain (har sample = 2 words).
- **`<< 16` (MSB alignment):** 16-bit sample ko 32-bit slot ke **upar** ke 16 bits mein rakhna. I2S MSB first bhejta hai, toh sample ka MSB slot ka pehla bit banta hai; neeche ke 16 bits 0. Agar neeche rakhte toh awaaz bahut dheemi/galat aati.
- `(uint16_t)` cast pehle isliye, taaki negative sample ka sign-extension upar ke bits mein na phaile; shift ke baad bit pattern sahi two's complement 32-bit value ban jaata hai.

### `max98357a_beep(ms)`: 1 kHz sine

- fs = 16 000, tone = 1 000 Hz → **16 samples per cycle**.
- Table: `round(8192 × sin(2π·i/16))`, i = 0..15 → `0, 3135, 5793, 7568, 8192, ...`
- Amplitude 8192 = 32768 ka 1/4 → **−12 dBFS** (full scale se 12 dB neeche, kaan ke liye safe).
- 1 kHz pe har ms mein 1 cycle → `ms` baar table bhejo = utne ms ka beep.

---

## 11. main.c Walkthrough

```mermaid
flowchart TD
    A["max98357a_init(): I2S1 amp ready"] --> B["i2s0_mic_init(): I2S0 mic ready"]
    B --> C["max98357a_beep(500): 0.5 s beep = TX path proof"]
    C --> D["8000 samples (0.5 s) mic se padho"]
    D --> E["peak (sabse bada |sample|) aur mean nikalo"]
    E --> F["print; vTaskDelay(1)"] --> D
```

### Expected output (board pe test ke baad confirm karna hai)

```
I2S0 mic + I2S1 amp started @ 16 kHz
beep done
peak=     xxx  mean=     yyy  first=........  [FIFO overflow]
```

- Shaant kamre mein `peak` chhota; taali/bolne pe bahut bada. 24-bit full scale ±8 388 607 hai.
- `mean` ~0 ke paas hona chahiye (thoda DC offset normal).
- Har line pe `[FIFO overflow]` **expected** hai: print karte waqt koi FIFO nahi padh raha, toh woh bhar jaata hai.

### `MIC_LOOPBACK 1`

- Mic ke 32 samples padho → `>> 8` karke 24-bit se 16-bit → speaker pe likho. Live mic → speaker.
- Mic ko speaker se **door** rakho, warna feedback seeti (howl).
- Ye mode busy loop hai (vTaskDelay nahi), toh watchdog warning aa sakti hai.

### `vTaskDelay(1)` kyun?

- ESP-IDF mein FreeRTOS chalta hai. `app_main` ek task hai. Agar woh kabhi CPU na chhode, toh **IDLE task** nahi chal paata.
- **Task Watchdog (TWDT)** dekhta hai ki IDLE task chal raha hai ya nahi; nahi chala toh warning (config ke hisaab se reset bhi) deta hai.
- `vTaskDelay(1)` ek tick ke liye CPU chhod deta hai → IDLE chal jaata hai → watchdog khush.

---

## 12. Known Limitations

> Note: Neeche wali limitations 1–4 **polling version** (`main.c`) ki hain. **DMA version** (`dma/main.c`, Section 12A) mein CPU FIFO ko chhoota hi nahi, toh 1, 3 aur 4 khatam ho jaati hain.

1. **CPU se FIFO access ka silicon bug.** TRM Ch.3 (p.73) ka notice: peripherals ko DPORT address (`0x3FF4_xxxx`) se padhna "speculative reads" karta hai, jo har read valid hone ki guarantee nahi deta; aur AHB address (`0x6000_xxxx`) se FIFO padhna "unpredictable errors" deta hai. TRM "ESP32 ECO and Workarounds for Bugs" document ke **sections 3.3, 3.10, 3.16, 3.17** follow karne ko kehta hai. **Isliye polling code sirf bring-up (mic/speaker zinda hai ya nahi) ke liye hai.** Asli continuous audio ke liye **DMA** chahiye.
2. **Polling:** CPU 100% busy-wait karta hai. Real system mein DMA + interrupts.
3. **Overflow during printf:** print ke time FIFO nahi padha jaata → samples girte hain.
4. **Loopback mein timing:** mic read aur speaker write ek hi loop mein; dono ka FIFO chhota (64 words = ~2 ms) hai, toh glitches ho sakte hain.
5. **Hardware pe test nahi hua.** Channel order, signal indices, sab theory/TRM se hain.
6. **APLL register location unknown** (TRM mein nahi).
7. **Fractional divider jitter** PLL_F160M pe.

---

## 12A. Stage 5: DMA

### DMA kya hai, aur kyun chahiye?

**DMA (Direct Memory Access)** ek alag hardware engine hai jo **CPU ke bina** data ko peripheral (I2S FIFO) aur RAM ke beech copy karta hai.

Polling version mein CPU khud FIFO se ek-ek word padhta tha. Isme teen problems thi:
1. **Silicon bug:** TRM Ch.3 (p.73) bolta hai ki CPU se peripheral FIFO padhna/likhna problematic hai (errata 3.3, 3.10, 3.16, 3.17). DMA mein CPU FIFO ko chhoota hi nahi.
2. **FIFO chhota hai:** sirf 64 words, yaani 16 kHz pe ~4 ms (mono) ka audio. CPU 4 ms ke liye bhi kahin aur busy hua (printf, Wi-Fi), toh samples gir jaate hain (overflow).
3. **CPU 100% busy:** polling mein CPU sirf intezaar karta rehta hai.

DMA ke saath: hardware khud audio ko RAM ke **bade buffers** mein bharta rehta hai (yahan 64 ms tak), aur CPU ko sirf itna batata hai ki "ek buffer bhar gaya". CPU free rehta hai DSP, Wi-Fi jaise kaamon ke liye.

**Interview line:** *"DMA offloads data movement from the CPU. The CPU only handles complete buffers, so it is free for processing and is tolerant to latency."*

### DMA descriptor (linked list) ka format

TRM Sec 2.3.2 (p.57, Figure 2.3-2). DMA ko batane ke liye ki "data kahan rakhna hai", hum RAM mein **descriptors** banate hain. Har descriptor **3 words (12 bytes)** ka hota hai:

| Word | Bits | Field | Matlab |
| --- | --- | --- | --- |
| DW0 | 31 | `owner` | 1 = buffer DMA ka hai, 0 = CPU ka |
| DW0 | 30 | `eof` | 1 = ye "packet" ka aakhri hissa hai (End Of File) |
| DW0 | 29:24 | reserved | hamesha 0 likhna (TRM) |
| DW0 | 23:12 | `length` | buffer mein kitne **valid bytes** hain |
| DW0 | 11:0 | `size` | buffer ka total size (bytes), **word-aligned** hona chahiye |
| DW1 | 31:0 | buffer address | data buffer ka address, **word-aligned** |
| DW2 | 31:0 | next | agle descriptor ka address (0 = list khatam) |

Code mein (`i2s_dma.h`):
```c
typedef struct i2s_dma_desc {
    volatile uint32_t dw0;   // owner | eof | length | size
    volatile uint32_t buf;   // buffer address
    volatile uint32_t next;  // next descriptor
} i2s_dma_desc_t;
```

- `size` aur `length` dono **12-bit** fields hain → ek buffer max 4095 bytes. Word-aligned rakhne ke liye humne max **4092** maana hai (`DESC_MAX_BYTES`).
- Humne bitfield struct (`uint32_t owner:1 ...`) use nahi kiya, kyunki bitfield ka bit order compiler pe depend karta hai. Explicit shift/mask zyada safe aur portable hai, aur interview mein bhi ye accha point hai.
- `volatile` isliye kyunki DMA hardware bhi ye memory badal sakta hai (jaise RX mein `eof`/`length`).

### Ring buffer (circular linked list)

Humne descriptors ko **ring** mein joda hai: aakhri descriptor ka `next` pehle descriptor ko point karta hai.

```mermaid
flowchart LR
    D0["desc[0]"] --> D1["desc[1]"] --> D2["desc[2]"] --> D3["desc[3]"] --> D0
    D0 -.-> B0[("buf[0]")]
    D1 -.-> B1[("buf[1]")]
    D2 -.-> B2[("buf[2]")]
    D3 -.-> B3[("buf[3]")]
```

```c
d[i].next = (uint32_t)(uintptr_t)&d[(i + 1) % n];   // ring
```

`% n` ki wajah se aakhri descriptor ka next = `&d[0]`. Isse DMA **kabhi rukta nahi**, ghoomta rehta hai.

**Owner bit ka trick:** `I2S_LC_CONF_REG` ka `CHECK_OWNER` bit (bit 12) humne **0** rakha hai. Matlab hardware owner bit check hi nahi karta, isliye har baar owner wapas 1 set karne ki zaroorat nahi padti. Ring hamesha chalti rehti hai. Bas software ko samay pe buffer process karna hai, warna DMA usko overwrite kar dega (neeche "rules" dekho).

### `I2S_LC_CONF_REG` (offset 0x60), TRM p.443

| Bit | Field | Humne kya kiya |
| --- | --- | --- |
| 0 | `IN_RST` | RX DMA state machine reset (pulse: 1 phir 0) |
| 1 | `OUT_RST` | TX DMA state machine reset (pulse) |
| 2 | `AHBM_FIFO_RST` | DMA ke AHB cmdFIFO ka reset (pulse) |
| 3 | `AHBM_RST` | DMA ke AHB interface ka reset (pulse) |
| 4 | `IN_LOOP_TEST` | use nahi kiya |
| 5 | `OUT_LOOP_TEST` | use nahi kiya |
| 6 | `OUT_AUTO_WRBACK` | use nahi kiya (0) |
| 8 | `OUT_EOF_MODE` | **1** (reset value bhi 1): OUT_EOF tab aata hai jab DMA ne FIFO se saara data **nikaal diya** |
| 9 | `OUTDSCR_BURST_EN` | 0 (default) |
| 10 | `INDSCR_BURST_EN` | 0 (default) |
| 11 | `OUT_DATA_BURST_EN` | 0 (default) |
| 12 | `CHECK_OWNER` | **0**: hardware owner bit check nahi karega (ring ke liye) |

Burst bits 0 hain, yaani DMA AHB pe "byte mode" mein descriptor/data laata hai. Ye thoda dheema hai par 16 kHz audio ke liye bahut kaafi hai. Optimization ke liye baad mein burst on kar sakte ho.

Reset ka code (`i2s_dma_reset()`):
```c
uint32_t bits = which | I2S_LC_AHBM_RST | I2S_LC_AHBM_FIFO_RST;
I2S_REG(base, I2S_LC_CONF_OFF) |=  bits;   // set
I2S_REG(base, I2S_LC_CONF_OFF) &= ~bits;   // clear -> reset pulse
```

### `I2S_IN_LINK_REG` (0x34) / `I2S_OUT_LINK_REG` (0x30), TRM p.440

| Bits | Field | Matlab |
| --- | --- | --- |
| 19:0 | `INLINK_ADDR` / `OUTLINK_ADDR` | pehle descriptor ke address ke **neeche ke 20 bits** |
| 28 | `..._STOP` | DMA rokna |
| 29 | `..._START` | DMA shuru karna (hardware khud clear karta hai, TRM 2.6) |
| 30 | `..._RESTART` | DMA restart |

**Sirf 20 bits kyun?** ESP32 ka internal data RAM `0x3FFx_xxxx` range mein hai. Upar ke bits sab descriptors ke liye same hote hain, isliye hardware sirf neeche ke 20 bits leta hai. Isliye descriptors aur buffers **internal RAM** mein hi hone chahiye (PSRAM/flash mein nahi). Hamare `static` arrays default se internal DRAM (`.bss`) mein jaate hain.

### `I2S_RXEOF_NUM_REG` (0x24), TRM p.439 + Sec 2.6

RX side pe ye batata hai ki **kitne words** aane ke baad DMA "ek packet poora hua" maane aur `IN_SUC_EOF` interrupt flag set kare. TRM 2.6: I2S DMA **ek word (4 bytes)** ke hisaab se kaam karta hai, aur ye register **words** mein hota hai.

Humne `RXEOF_NUM = 256` rakha = ek buffer ke words. Matlab **har buffer bharne pe ek EOF**.

### Kaun sa buffer bhara / khaali hua? (EOF_DES_ADDR registers)

| Register | Offset | Matlab (TRM p.441) |
| --- | --- | --- |
| `I2S_IN_EOF_DES_ADDR_REG` | 0x3C | jis **inlink descriptor** ne EOF diya uska address |
| `I2S_OUT_EOF_DES_ADDR_REG` | 0x38 | jis **outlink descriptor** ne EOF diya uska address |

Ye bahut kaam ka hai: humein khud count nahi rakhna padta ki "ab kaunsa buffer". Hardware seedha descriptor ka address de deta hai, aur descriptor ke DW1 mein buffer ka address hai.

```c
uint32_t daddr = I2S_REG(I2S0_BASE, I2S_IN_EOF_DES_ADDR_OFF);
const i2s_dma_desc_t *d = (const i2s_dma_desc_t *)(uintptr_t)daddr;
return (const uint32_t *)(uintptr_t)d->buf;   // yahi buffer abhi bhara hai
```

### Interrupt flags jo use kiye (TRM p.434, Sec 22.6)

| Bit | Flag | Kab aata hai |
| --- | --- | --- |
| 9 | `IN_SUC_EOF` | RX: RXEOF_NUM words receive ho gaye (ek buffer bhar gaya) |
| 12 | `OUT_EOF` | TX: ek `eof=1` wala descriptor ka data bhej diya |

Abhi bhi hum inhe `INT_RAW` se **poll** kar rahe hain (interrupt enable nahi kiya). Farak ye hai ki ab ek flag = **16 ms ka poora buffer**, pehle ek flag = 32 words. Interrupts (ISR) agla stage hai.

### TRM ke hisaab se DMA setup ka order (Sec 2.6, p.60–61)

1. I2S controller ke registers configure karo (clock, CONF, FIFO mode, channel mode)
2. DMA state machine aur FIFO reset karo
3. DMA registers configure karo (descriptors, LINK address, START)
4. Master mode mein `RX_START` / `TX_START` set karo

Hamara code exactly isi order mein chalta hai.

### RX DMA walkthrough: `i2s0_mic_dma_init()` (`i2s_rx_dma.h`)

**Buffer plan:** 4 buffers × 256 words.
- FIFO mode 3 (32-bit single channel) → **1 word = 1 sample**.
- 256 samples ÷ 16000 = **16 ms** per buffer. Poori ring = **64 ms**.
- 256 words × 4 = 1024 bytes ≤ 4092, toh descriptor ke 12-bit size mein fit.

Steps:
1. DPORT se I2S0 ka clock on + reset pulse (Section 5 jaisa).
2. GPIO matrix: BCK → GPIO18, WS → GPIO19, SD ← GPIO23 (Section 6 jaisa).
3. `i2s_set_clock_16k()` + `i2s_rx_config()`: same as polling.
4. `i2s_dma_reset(I2S0_BASE, I2S_LC_IN_RST)`: RX DMA reset.
5. `i2s_dma_ring_init(..., set_eof = 0)`: RX mein `eof` hum set nahi karte, wo hardware ka kaam hai.
6. `RXEOF_NUM = 256`.
7. `i2s_dma_enable()`: `FIFO_CONF` mein `DSCR_EN = 1` (bit 12). Ye bit **CPU mode ↔ DMA mode** switch karta hai.
8. `INT_CLR` se purane flags saaf.
9. `IN_LINK` mein `desc[0]` ka address (20 bits), phir `INLINK_START`.
10. `i2s_rx_start()`: ab BCK/WS chalne lagte hain, mic data bhejta hai, DMA RAM mein bharta hai.

**Data padhna:** `i2s0_mic_dma_wait()`
```c
while (!(INT_RAW & IN_SUC_EOF)) { }   // buffer bharne ka intezaar
daddr = IN_EOF_DES_ADDR;               // kaunsa descriptor
INT_CLR = IN_SUC_EOF;                  // flag saaf
return desc->buf;                      // 256 raw words
```
Har word se sample: `(int32_t)w >> 8` (24-bit signed, Section 9 jaisa).

### TX DMA walkthrough: `max98357a_dma_init()` (`max98357a_dma.h`)

**Buffer plan:** 4 buffers × 512 words.
- FIFO mode 2 (32-bit dual channel) → **2 words (L, R) = 1 frame**.
- 512 words = 256 frames = **16 ms** per buffer. 2048 bytes ≤ 4092.

Steps:
1. DPORT se I2S1 ka clock on + reset.
2. GPIO matrix: BCLK → GPIO21, LRC → GPIO22, DIN → GPIO17.
3. `i2s_set_tx_clock_16k()` + `i2s_tx_config()`.
4. `i2s_dma_reset(AMP_BASE, I2S_LC_OUT_RST)` + `OUT_EOF_MODE = 1`.
5. Saare buffers **0 (silence)** se bharo: start pe speaker se kachra nahi bajega.
6. `i2s_dma_ring_init(..., set_eof = 1)`: TX mein **har descriptor pe eof = 1**, taaki har buffer bajne ke baad `OUT_EOF` aaye.
7. `DSCR_EN = 1`, flags clear, `OUT_LINK` address + `OUTLINK_START`.
8. `i2s_tx_start()`.

**Audio bhejna:**
- `max98357a_dma_wait_free()`: `OUT_EOF` ka intezaar → `OUT_EOF_DES_ADDR` se pata chalta hai **kaunsa buffer abhi baj chuka hai** → wahi buffer return.
- `max98357a_dma_fill()`: 256 mono 16-bit samples ko `<< 16` karke L aur R dono mein likhna (Section 10 jaisa).
- `max98357a_dma_play()` = dono ek saath.

### Timing rules (bahut zaroori)

Ring mein 4 buffers hain, har ek 16 ms ka.

- **RX:** Buffer bharne ke baad DMA 3 aur buffers bharega aur phir usi buffer pe wapas aayega. Toh tumhare paas **~48 ms** hain us buffer ko process karne ke liye. Usse zyada der ki toh data overwrite ho jaayega.
- **TX:** Buffer bajne ke baad DMA 3 aur buffers bajayega, phir wapas wahi buffer bajayega. Agar tumne **~48 ms** mein naya data nahi bhara, toh **purana audio dobara bajega** (ring ghoom rahi hai).
- Ek limitation: hum ek hi flag dekh rahe hain. Agar CPU itna late ho ki do EOF aa jaayein, toh ek ka pata nahi chalega. Interrupt + counter wale stage mein ye theek hoga.

Buffer bade karne se time margin badhta hai lekin **latency** (delay) bhi badhti hai. Voice assistant ke liye 16 ms × 4 accha balance hai.

### `dma/main.c` walkthrough

1. `max98357a_dma_init()` + `i2s0_mic_dma_init()`.
2. **Beep:** 256 samples = 1 kHz ke **exactly 16 cycles** (16 samples per cycle × 16). Isliye ek block ka end agle block ke start se bilkul judta hai, koi "click" nahi. 32 blocks × 16 ms ≈ 0.5 s.
3. Phir 4 blocks silence, taaki ring mein purana beep na ghoomta rahe.
4. **Main loop:** har 16 ms ka mic buffer aata hai → peak/mean nikalta hai → har 31 blocks (~0.5 s) pe print.
5. `MIC_LOOPBACK 1`: mic ka har 16 ms buffer 24→16 bit karke seedha speaker ke khaali buffer mein. Mic aur speaker dono same clock divider (same 16 kHz) pe hain, toh rate match karta hai.

**Polling version se farak jo dikhna chahiye:** ab `[FIFO overflow]` nahi aana chahiye, kyunki printf ke time bhi DMA RAM mein data bharta rehta hai.

`vTaskDelay(1)` har ~0.5 s pe ek baar: FreeRTOS ke IDLE task ko chalne deta hai, taaki task watchdog warning na aaye. Ye ~10 ms ka delay 48 ms ke margin ke andar hai.

Build karne ke liye: `dma/` folder ki saari files ko project ke `main/` folder mein daalo (Section 13). **`polling/` aur `dma/` ki files ek saath ek hi `main/` mein mat milana**, dono mein apna `main.c` (`app_main`) hai.

### DMA troubleshooting

| Problem | Possible wajah | Kya karo |
| --- | --- | --- |
| `i2s0_mic_dma_wait()` kabhi return nahi karta | DMA start nahi hua / `DSCR_EN` 0 / RX_START nahi | `INT_RAW` print karo; `IN_DSCR_ERR` (bit 13) set hai toh descriptor galat |
| `IN_DSCR_ERR` / `OUT_DSCR_ERR` set | Descriptor/buffer address galat ya unaligned, ya PSRAM mein | Static arrays internal RAM mein rakho, `aligned(4)` |
| Speaker pe beep ki jagah awaaz atak-atak ke | CPU 48 ms se late | Print kam karo, buffer bade karo |
| Speaker pe purana audio repeat | Naya data samay pe nahi bhara | Wahi: refill jaldi karo |
| Mic data shifted/zero | Same as polling | Section 14 dekho |

### DMA ke Interview Q&A

**Q: DMA descriptor mein kya hota hai?**
A: 3 words: DW0 mein owner, eof, length, size; DW1 mein buffer address; DW2 mein next descriptor ka address. Ye linked list banata hai.

**Q: Circular (ring) descriptor kyun?**
A: Audio continuous stream hai. Ring se DMA kabhi rukta nahi aur CPU ko har baar DMA restart nahi karna padta. CHECK_OWNER = 0 rakha taaki hardware owner bit pe na ruke.

**Q: CPU ko kaise pata chalta hai kaunsa buffer ready hai?**
A: RX mein `IN_SUC_EOF` flag aur `IN_EOF_DES_ADDR` register, TX mein `OUT_EOF` flag aur `OUT_EOF_DES_ADDR`. EOF_DES_ADDR seedha descriptor ka address deta hai, usse buffer milta hai.

**Q: RXEOF_NUM kya karta hai?**
A: Kitne words ke baad RX "packet complete" (IN_SUC_EOF) maane. Humne ise buffer size (256 words) ke barabar rakha, taaki har buffer pe ek event aaye.

**Q: TX descriptors pe eof=1 kyun, RX pe kyun nahi?**
A: TX mein eof=1 se har buffer ke baad OUT_EOF milta hai, jisse pata chalta hai kaunsa buffer refill karna hai. RX mein packet boundary RXEOF_NUM se tay hoti hai aur eof hardware set karta hai.

**Q: LINK register mein sirf 20 bits kyun?**
A: Descriptors internal RAM mein hote hain jiske upar ke address bits fixed hain; hardware sirf neeche ke 20 bits leta hai. Isliye descriptors aur buffers internal RAM mein hi hone chahiye.

**Q: Buffer size kaise choose kiya?**
A: Latency vs safety. 256 samples = 16 ms per buffer, 4 buffers = 64 ms ring, aur CPU ke paas ~48 ms ka margin. Descriptor ka size field 12-bit hai, toh ek buffer 4092 bytes se zyada nahi ho sakta.

**Q: Polling version aur DMA version mein kya farak hai?**
A: Polling mein CPU har word FIFO se khud padhta hai (64-word FIFO, ~4 ms margin, silicon errata ka risk, CPU busy). DMA mein hardware RAM mein bade buffers bharta hai, CPU sirf poore buffers handle karta hai.

---

## 12B. Stage 6: Interrupts

### Polling vs Interrupt: farak kya hai?

DMA version (`dma/`) mein bhi CPU ek loop mein baar-baar `INT_RAW` register padh raha tha: "buffer bhar gaya kya? ... ab? ... ab?" Isko **polling (busy-wait)** kehte hain. CPU 100% busy rehta hai, kuch aur kaam nahi kar sakta, aur FreeRTOS ke IDLE task ko bhi chalne nahi deta (isliye `vTaskDelay(1)` ka jugaad lagana pada tha).

**Interrupt** mein ulta hota hai: CPU apna kaam karta rehta hai (ya so jaata hai), aur jab hardware ka event hota hai (buffer bhar gaya), **hardware khud CPU ko rokta hai** aur ek chhota function chalata hai, jise **ISR (Interrupt Service Routine)** kehte hain.

Example: Polling = har 1 minute mein darwaza khol ke dekhna ki koi aaya kya. Interrupt = doorbell, jab koi aaye tabhi uthna.

**Interview line:** *"With interrupts the CPU is event-driven: it sleeps or does other work and the hardware signals it only when a DMA buffer completes. This removes busy-waiting and lets the RTOS schedule other tasks."*

### Poora chain: event se ISR tak

```mermaid
flowchart LR
    A["I2S0 mic: IN_SUC_EOF"] --> AR["INT_RAW"] -->|"AND INT_ENA"| AS["INT_ST"] --> S32["source 32"]
    B["I2S1 amp: OUT_EOF"] --> BR["INT_RAW"] -->|"AND INT_ENA"| BS["INT_ST"] --> S33["source 33"]
    S32 --> M["Interrupt Matrix (DPORT MAP regs)"]
    S33 --> M
    M --> C["PRO CPU int N"] --> ISR["i2s_audio_isr()"]
```

Teen level hain, aur **teeno pe "haan" hona chahiye** tabhi ISR chalega:

1. **Peripheral level (I2S):** `I2S_INT_ENA_REG` mein bit set ho.
2. **Interrupt Matrix level (DPORT):** I2S ka source kisi CPU interrupt number pe map ho.
3. **CPU level (Xtensa):** woh CPU interrupt number unmasked (enabled) ho aur uska handler installed ho.

### Level 1: I2S ke interrupt registers (TRM p.434–437)

| Register | Offset | Kaam |
| --- | --- | --- |
| `I2S_INT_RAW_REG` | 0x0C | Event hua ya nahi (enable ho ya na ho). Polling isi ko padhta tha |
| `I2S_INT_ST_REG` | 0x10 | **RAW AND ENA**: sirf wahi events jo enable hain. ISR isi ko padhta hai |
| `I2S_INT_ENA_REG` | 0x14 | Kaunse events interrupt banenge (1 = haan) |
| `I2S_INT_CLR_REG` | 0x18 | 1 likho toh wo flag saaf (write-only) |

Humne enable kiye:
- I2S0: `IN_SUC_EOF` (bit 9, mic buffer bhar gaya) + `IN_DSCR_ERR` (bit 13, descriptor galti)
- I2S1: `OUT_EOF` (bit 12, speaker buffer baj gaya) + `OUT_DSCR_ERR` (bit 14)

### Level 2: Interrupt Matrix (TRM Ch.8, Sec 8.3)

ESP32 mein **69 peripheral interrupt sources** hain (UART, SPI, I2S, timers...), lekin har CPU ke paas sirf **32 interrupt lines** hain. Beech mein ek **Interrupt Matrix** hai jo decide karta hai ki kaunsa source kaunsi CPU line pe jaaye.

- Har source ka ek **MAP register** hai (PRO CPU ke liye `0x3FF00104 + 4 × source`).
- I2S0 = **source 32** → `DPORT_PRO_I2S0_INT_MAP_REG` = **0x3FF00184**
- I2S1 = **source 33** → `DPORT_PRO_I2S1_INT_MAP_REG` = **0x3FF00188**
- Field: bits **4:0** = CPU interrupt number (0–31). Reset value = **16**.

**16 hi reset kyun?** 16 ek **internal** CPU interrupt (Timer.2) hai. TRM 8.3.3 kehta hai: internal number pe map karo toh source kisi CPU se juda hi nahi. Yaani reset pe sab interrupts "disconnected" hote hain. Humara `intr_matrix_unmap()` bhi yahi 16 likhta hai.

**Sharing:** TRM 8.3.3 ke hisaab se kai sources ko **ek hi** CPU interrupt pe map kar sakte ho (OR ho jaate hain). Humne I2S0 aur I2S1 dono ko **same** CPU interrupt pe map kiya, aur ek hi ISR dono ka `INT_ST` check karta hai.

```c
intr_matrix_map(INT_SRC_I2S0, audio_cpu_int);   // REG32(0x3FF00184) = N
intr_matrix_map(INT_SRC_I2S1, audio_cpu_int);   // REG32(0x3FF00188) = N
```

### CPU interrupt number kaise chuna?

TRM Table 8.3-2 mein 32 CPU interrupts ki list hai. Humein chahiye:
- **Peripheral** type (internal wale jaise 6, 7, 11, 15, 16, 29 peripheral se jud hi nahi sakte)
- **Level-triggered** (edge wale nahi)
- **Priority 1** (sabse kam. C mein ISR likhne ke liye yahi sahi hai; high-priority interrupts ko assembly chahiye hoti hai)

Aise numbers: **0, 1, 2, 3, 4, 5, 8, 9, 12, 13, 17, 18**.

Inme se kuch pehle se ESP-IDF (Wi-Fi, timers, UART) use karta hai. Isliye `intr_matrix_find_free_level1()` **saare 69 MAP registers padhta hai** aur dekhta hai ki kaunsa number abhi kisi source ne nahi liya. List ke end (18, 17, ...) se shuru karta hai, kyunki chhote numbers aksar framework le leta hai.

Phir `esp_intr_reserve(N, 0)` se ESP-IDF ko bata dete hain ki "core 0 pe ye number mera hai", taaki baad mein Wi-Fi start ho toh IDF ye number kisi aur ko na de.

### Level 3: CPU side (Xtensa), yahan TRM khatam

TRM ESP32 ke **peripherals** describe karta hai, lekin CPU core (Xtensa LX6) ke andar interrupt kaise handle hota hai (vector table, `INTENABLE` special register), woh TRM mein nahi hai. Ise pure register-level karna matlab **assembly** mein vector likhna, jo ESP-IDF pehle se karta hai. Isliye yahan humne IDF ke **chhote CPU-level functions** use kiye (`esp_intr_alloc` jaisa bada allocator nahi, jo matrix mapping khud chhupa leta):

| Kaam | ESP-IDF v5.x | ESP-IDF v4.x |
| --- | --- | --- |
| Handler install | `esp_cpu_intr_set_handler(N, isr, arg)` | `xt_set_interrupt_handler(N, isr, arg)` |
| CPU pe unmask | `esp_cpu_intr_enable(1 << N)` | `xt_ints_on(1 << N)` |

Code `ESP_IDF_VERSION_MAJOR` dekh ke sahi wala chunta hai. **[UNVERIFIED on hardware]** In functions ke naam/signature ESP-IDF ke version ke saath badalte rehte hain. Compile error aaye toh apne IDF version ke `esp_cpu.h` / `xtensa_api.h` mein naam check karna.

**Core 0 hi kyun?** Humne sirf **PRO CPU** (core 0) ke MAP registers likhe hain. Isliye setup function core 0 pe chalna chahiye, aur `app_main` default se core 0 pe hi chalta hai.

### Setup ka order (`i2s_audio_isr_init()`)

1. FreeRTOS queues banao (mic: full buffers, amp: free buffers), har ek 4 entries ka.
2. DMA start karo (Stage 5 wale `max98357a_dma_init()` + `i2s0_mic_dma_init()`).
3. Free CPU interrupt dhoondho + `esp_intr_reserve`.
4. Handler install karo.
5. I2S: purane flags `INT_CLR`, phir `INT_ENA` set.
6. Interrupt matrix: I2S0 aur I2S1 → CPU int N.
7. CPU pe unmask.

**Order kyun important hai:** Handler pehle install hona chahiye aur unmask **sabse aakhir mein**. Agar ulta kiya, toh interrupt aa sakta hai jab handler hi nahi hai, aur system crash ho jaayega.

### ISR ke andar kya hota hai (`i2s_audio_isr()`)

```c
st0 = I2S0 INT_ST;                 // kaunse event hue
I2S0 INT_CLR = st0;                // SABSE PEHLE clear
if (st0 & IN_SUC_EOF) {
    buf = desc(IN_EOF_DES_ADDR)->buf;   // kaunsa buffer bhara
    xQueueSendFromISR(mic_q, &buf);     // task ko de do
}
// same I2S1 ke liye: OUT_EOF -> free buffer ko silence se bharo -> amp_q mein
if (woken) portYIELD_FROM_ISR();   // task ko turant jagao
```

ISR ke zaroori rules (interview mein zaroor poochte hain):

1. **Flag clear karna zaroori hai.** Ye **level-triggered** interrupt hai: jab tak flag set hai, line high rehti hai. Clear nahi kiya toh ISR khatam hote hi wapas chalega, hamesha ke liye, aur system atak jaayega.
2. **Chhota aur tez rakho.** ISR mein `printf`, `malloc`, lambi processing nahi. Bas pointer queue mein daalo, processing task karega.
3. **`IRAM_ATTR`:** ISR ka code **IRAM** (internal RAM) mein rakhna. Flash se code cache ke through aata hai, aur flash write ke time cache band hota hai. Agar tab interrupt aaya aur ISR flash mein hai, toh crash.
4. **`FromISR` functions:** ISR ke andar sirf `xQueueSendFromISR` jaise special functions, normal `xQueueSend` nahi, kyunki ISR block (wait) nahi kar sakta.
5. **`portYIELD_FROM_ISR`:** agar queue mein data aane se koi zyada priority wala task jaag gaya, toh ISR ke turant baad usi pe switch karo.
6. **`volatile`** counters (`mic_drops`, `dma_errors`): ISR aur task dono inhe padhte/likhte hain.

### Queue kyun? (ISR → task)

Stage 5 mein ek problem thi: agar CPU late ho aur do EOF aa jaayein, toh ek ka pata nahi chalta tha (sirf ek flag tha). Ab **har** EOF pe ISR chalta hai aur buffer pointer **queue** mein jaata hai, toh koi buffer miss nahi hota (jab tak queue full na ho).

- **Mic queue full** (task bahut late): naya buffer drop, `mic_drops++`. Print mein dikhega.
- **Amp queue full** (task audio nahi de raha): sabse purana entry hata ke naya daalo.
- **Amp silence:** ISR har baje hue buffer ko pehle **0 (silence)** se bhar deta hai. Agar task ke paas bajane ko kuch nahi, toh speaker chup rahega, purana audio repeat nahi hoga (Stage 5 ki ek aur problem solve).

Task side:
```c
const uint32_t *raw = audio_mic_get(pdMS_TO_TICKS(100));  // so jao jab tak buffer na aaye
uint32_t *dst = audio_amp_get_free(portMAX_DELAY);        // so jao jab tak khaali buffer na mile
```
`xQueueReceive` pe task **block** hota hai (so jaata hai, CPU use nahi karta). Isliye ab `vTaskDelay(1)` ka jugaad nahi chahiye, IDLE task khud chalta hai.

### `interrupt/main.c` walkthrough

1. `i2s_audio_isr_init()`: fail hua (free CPU interrupt nahi mila / memory nahi) toh message print karke ruk jaata hai.
2. Konsa CPU interrupt mila, woh print hota hai.
3. **Beep:** 32 baar khaali buffer lo → 1 kHz sine se bharo (0.5 s). Iske baad kuch nahi bharte, toh ISR ki silence apne aap aa jaati hai.
4. **Loop:** mic buffer ka intezaar (100 ms timeout). Timeout = kuch gadbad (DMA nahi chal raha). Har ~0.5 s pe `peak`, `mean`, `drops`, `dma_err` print.
5. `MIC_LOOPBACK 1`: mic ka buffer seedha speaker ke khaali buffer mein.

**Sahi output:** `drops=0 dma_err=0` hona chahiye, aur taali pe `peak` upar.

### Interrupt troubleshooting

| Problem | Possible wajah | Kya karo |
| --- | --- | --- |
| "audio init failed" | Koi free level-1 CPU interrupt nahi | `cpu_int_level1` list check karo; Wi-Fi init ke pehle audio init karo |
| Har baar "mic timeout!" | ISR chal hi nahi raha | `INT_RAW` print karo (DMA chal raha?), MAP register (0x3FF00184) padho = N?, `INT_ENA` set? |
| Board hang / watchdog reset | ISR flag clear nahi kar raha (interrupt storm) | `INT_CLR` line check karo |
| "Cache disabled but cached memory region accessed" crash | ISR flash mein hai | `IRAM_ATTR` laga hai check karo |
| Compile error: `esp_cpu_intr_set_handler` nahi mila | IDF version alag | Apne IDF ke headers mein naam dekho (table upar) |
| `drops` badh raha | Task slow / printf zyada | Print kam karo, task ki priority badhao |
| `dma_err` badh raha | Descriptor/buffer galat jagah | Buffers internal RAM mein, `aligned(4)` |

### Interrupts ke Interview Q&A

**Q: Polling aur interrupt mein kya farak hai?**
A: Polling mein CPU baar-baar status check karta hai (busy-wait, CPU waste). Interrupt mein hardware event pe CPU ko signal karta hai, aur CPU baaki time doosre kaam kar sakta hai ya so sakta hai.

**Q: ESP32 ka Interrupt Matrix kya hai?**
A: 69 peripheral interrupt sources ko har CPU ki 32 interrupt lines pe route karne wala hardware. Har source ka ek DPORT MAP register hai jisme CPU interrupt number likhte hain. Kai sources ek line share kar sakte hain.

**Q: INT_RAW aur INT_ST mein kya farak hai?**
A: RAW batata hai event hua ya nahi, chahe enable ho ya na ho. ST = RAW AND ENA, sirf enabled events. ISR mein ST padhte hain.

**Q: ISR mein flag clear na karo toh kya hoga?**
A: Level-triggered interrupt hai, toh line high hi rahegi aur ISR baar-baar chalega (interrupt storm). System hang ya watchdog reset.

**Q: ISR ko IRAM mein kyun rakhte hain?**
A: Flash ka code cache se aata hai. Flash write/erase ke time cache disable hota hai. Tab interrupt aaya aur ISR flash mein hai toh crash. IRAM hamesha accessible hai.

**Q: ISR mein printf kyun nahi?**
A: printf slow hai, lock leta hai, block kar sakta hai. ISR chhota hona chahiye. Kaam task ko do (queue/notification se).

**Q: ISR se task tak data kaise bheja?**
A: FreeRTOS queue se, `xQueueSendFromISR` use karke. Task `xQueueReceive` pe block karta hai. `portYIELD_FROM_ISR` se jaaga hua task turant chalta hai.

**Q: Priority 1 interrupt hi kyun?**
A: ESP32 (Xtensa) pe level 1–3 ke handlers C mein likh sakte ho; high-level (4, 5, NMI) ke liye assembly chahiye. Audio buffer events 16 ms mein ek baar aate hain, low priority kaafi hai.

**Q: Ek hi CPU interrupt pe I2S0 aur I2S1 dono kyun?**
A: CPU interrupt lines limited hain. TRM sharing allow karta hai (OR). ISR dono ka INT_ST padh ke dekhta hai kis ne trigger kiya.

**Q: Kya ye poora register-level hai?**
A: Peripheral side (I2S INT registers, DMA, DPORT interrupt matrix, free interrupt scan) poora register-level hai, TRM se. CPU core ka vector/INTENABLE TRM mein nahi hai, wahan IDF ke chhote CPU functions use kiye, kyunki warna assembly mein vector likhna padta.

---

## 12C. Stage 7: Bare-metal (bina ESP-IDF)

> **Status:** Ye folder Espressif ke `xtensa-esp32-elf-gcc` (crosstool-NG esp-13.2.0_20240530) se **bina kisi error/warning ke build hota hai** (size: ~4.2 KB code, 0.3 KB data, 13 KB bss). `esptool image_info` ke hisaab se image valid hai: DRAM segment `0x3FFB0000`, IRAM segment `0x40080000`, checksum aur hash sahi. Disassembly mein check kiya: vectors sahi offsets pe hain, `L32R` literals code se pehle hain. **Lekin hardware pe test nahi hua hai.** PLL ki values **[UNVERIFIED]** hain. Neeche har jagah bataya hai ki kaunsi cheez TRM se pakki hai aur kaunsi nahi.

### "Independent" ka matlab kya hai yahan?

`interrupt/` version ESP-IDF aur FreeRTOS ke upar chalta tha: unka bootloader, startup code, FreeRTOS queues, printf, aur CPU interrupt ke 2 functions. `baremetal/` mein inme se **kuch bhi nahi** hai:

| Cheez | `interrupt/` (IDF) | `baremetal/` |
| --- | --- | --- |
| 2nd-stage bootloader | IDF ka | **nahi** (chip ka ROM seedha humara program load karta hai) |
| Startup code | IDF ka | **apna** `call_start_cpu0()` |
| Linker script | IDF ka | **apna** `esp32_baremetal.ld` |
| Vector table / ISR entry | IDF + FreeRTOS | **apna** `vectors.S` (assembly) |
| Handler install / unmask | `esp_cpu_intr_*` | **apna**: `wsr vecbase`, `wsr intenable` |
| Watchdog | IDF band karta | **apna** `wdt_disable_all()` |
| PLL (I2S clock) | IDF on karta | **apna** `bbpll_enable_320m()` |
| ISR → main data | FreeRTOS queue | **apna** lock-free ring buffer |
| Wait / sleep | `xQueueReceive` | **apna** `waiti 0` (CPU instruction) |
| Print | `printf` | **apna** `uart_puts()` (UART registers) |
| libc | newlib | **nahi** (apna `memset`/`memcpy`) |

**Phir bhi kis pe depend hai? (ye hataya nahi ja sakta):**
1. **Chip ka mask ROM**: power-on pe ROM hi flash se program padh ke RAM mein daalta hai. Ye chip ke andar hardcoded hai, koi library nahi.
2. **`rom_i2c_writeReg` (ROM function)**: PLL ki frequency chip ki **internal analog I2C** bus se set hoti hai, jiske registers TRM mein **documented hi nahi** hain. Chip ke ROM mein iska routine hai (address `0x400041A4`), wahi call kiya. Iska address aur PLL ki values Espressif ke open-source ESP-IDF v5.2.2 se **reference ke liye padh ke** li hain (koi IDF code link nahi hota). **[UNVERIFIED]**
3. **Compiler aur flasher**: `xtensa-esp32-elf-gcc` aur `esptool`. Ye tools hain, firmware ka hissa nahi.

### Boot kaise hota hai (bina bootloader ke)

1. Reset → CPU ROM code chalata hai (`0x40000400`).
2. ROM flash ke offset **0x1000** pe image dhoondhta hai. Normally wahan IDF ka bootloader hota hai; hum **apna poora program** wahin rakhte hain.
3. ROM image ke segments ko RAM mein copy karta hai: code → IRAM `0x40080000`, data → DRAM `0x3FFB0000`.
4. ROM ELF ke **entry point** (`call_start_cpu0`) pe jump karta hai. CPU abhi **XTAL 40 MHz** pe hai, UART0 115200 baud pe set hai, aur ROM ka stack chal raha hai.

Isliye humara program **poora RAM mein** chalta hai. Flash cache/MMU ki zaroorat hi nahi. Limit: IRAM 128 KB aur DRAM 192 KB, jo is test ke liye bahut hai.

### `call_start_cpu0()`: startup ka order aur kyun

| Step | Code | Kyun |
| --- | --- | --- |
| 1 | `cpu_set_intlevel(5)`, `INTENABLE = 0` | Setup ke beech koi interrupt na aaye |
| 2 | `wdt_disable_all()` | Flash boot mein RWDT aur TIMG0 MWDT **apne aap on** hote hain (TRM 11.3.4). Band nahi kiya toh kuch second mein chip reset |
| 3 | `zero_bss()` | C ka rule: global variables 0 se shuru. ROM `.bss` copy nahi karta (usme data hota hi nahi), toh khud 0 karna |
| 4 | `wsr vecbase` | CPU ko batao ki ab exceptions/interrupts humare `vectors.S` pe aayenge |
| 5 | `bbpll_enable_320m()` | I2S ka clock (PLL_F160M) PLL se aata hai |
| 6 | `audio_irq_init()` | DMA + I2S interrupts + interrupt matrix + INTENABLE |
| 7 | `cpu_set_intlevel(0)` | Ab interrupts chalu |

### Watchdogs band karna (TRM se, pakka)

TRM 11.3.4: flash boot mein **TIMG0 ka MWDT** aur **RTC ka RWDT** khud on hote hain. Har WDT register **write-protected** hai: pehle `WDTWPROTECT` mein key **`0x50D83AA1`** likho (unlock), phir config badlo, phir koi aur value likho (lock).

| Register | Address | Bits jo clear kiye |
| --- | --- | --- |
| `RTC_CNTL_WDTCONFIG0_REG` | `0x3FF4808C` | bit 31 `WDT_EN`, bit 10 `FLASHBOOT_MOD_EN` (TRM Reg 9.30) |
| `RTC_CNTL_WDTWPROTECT_REG` | `0x3FF480A4` | key |
| `TIMG0_WDTCONFIG0_REG` | `0x3FF5F048` | bit 31 `WDT_EN`, bit 14 `FLASHBOOT_MOD_EN` (TRM Reg 10.10) |
| `TIMG0_WDTWPROTECT_REG` | `0x3FF5F064` | key |
| `TIMG1_*` | `0x3FF60048` / `0x3FF60064` | same (safety ke liye) |

### PLL on karna

- Power bits TRM se pakke hain: `RTC_CNTL_OPTIONS0_REG` (`0x3FF48000`, TRM Reg 9.1): bit 18 `BIAS_I2C_FORCE_PD`, bit 10 `BBPLL_FORCE_PD`, bit 8 `BBPLL_I2C_FORCE_PD`, bit 6 `BB_I2C_FORCE_PD`. Inhe **0** karte hain (force power-down hatao).
- Frequency (320 MHz): internal I2C se 10 writes, ROM routine se. Values ESP-IDF ke `clk_tree_ll.h` (40 MHz crystal ke liye) se: `ENDIV5=0x43`, `BBADC_DSMP=0x84`, `OC_LREF=0`, `OC_DIV_7_0=32`, `OC_DCUR=0xC6`. **[UNVERIFIED]**
- Phir 160 µs wait (PLL lock).
- TRM 7.2.4.5: `PLL_F160M_CLK` PLL_CLK se apne aap banta hai, hamesha 160 MHz. Wahi I2S ka clock source hai.
- **CPU ko PLL pe switch nahi kiya.** CPU XTAL 40 MHz pe hi hai, isliye APB bhi 40 MHz hai aur ROM ka UART setup (115200) waisa hi kaam karta hai. 16 kHz audio ke liye 40 MHz CPU kaafi hai.

### Vector table (`vectors.S`)

Xtensa CPU mein har exception/interrupt type ka ek fixed **offset** hai, `VECBASE` register se. Humne `VECBASE = 0x40080000` rakha (linker ne `.vectors` section sabse pehle wahin rakha, 1 KB aligned).

| Offset | Vector | Humara code |
| --- | --- | --- |
| 0x000–0x140 | Window Overflow/Underflow 4/8/12 | Standard Xtensa spill/fill code |
| 0x180–0x2C0 | Level 2–5, Debug, NMI | Kabhi enable nahi kiye; aaye toh wahin ruk jaao |
| 0x300 | Kernel Exception | `excsave1` mein a0 bachao → `_exc_common` |
| 0x340 | User Exception | same |
| 0x3C0 | Double Exception | ruk jaao |

**Window handlers kya hain? (interview favourite)**
Xtensa mein 64 physical registers hain, lekin ek function ko sirf 16 dikhte hain (a0–a15), ek "window". Function call (`call4/8/12`) pe window 4/8/12 registers aage khisak jaata hai, isliye har call pe registers stack pe save nahi karne padte (fast). Jab registers khatam ho jaate hain, CPU **Window Overflow** exception deta hai: purane function ke registers stack pe "spill" karo. Return pe agar woh registers wapas chahiye, toh **Window Underflow**: stack se "fill" karo. C compiler windowed code banata hai, isliye ye 6 handlers **zaroori** hain. ROM ke vectors chhodne ke baad ye humein khud dene padte hain. Ye Xtensa ka standard code hai, har Xtensa OS mein same.

### Level-1 interrupt ka raasta

ESP32 pe **level-1 interrupt ek exception ki tarah** aata hai: CPU **User/Kernel Exception vector** pe jaata hai aur `EXCCAUSE = 4` set karta hai.

```
Kernel/User vector:  wsr a0, excsave1 ; j _exc_common
_exc_common:         EXCCAUSE == 4 ? -> _level1_entry : -> _fatal_entry
_level1_entry:
   1. a1 (sp) se 112 bytes neeche frame banao
   2. a0..a15, PS, EPC1, SAR, LBEG, LEND, LCOUNT frame mein save
   3. LCOUNT = 0
   4. PS = WOE=1, UM=1, EXCM=0, INTLEVEL=1   (C ke liye)
   5. call4 isr_dispatch      (C)
   6. PS, EPC1, SAR, loop regs, a0..a15 wapas, a1 sabse aakhir mein
   7. rfe                     (EPC1 pe wapas, interrupted code chalu)
```

Har step kyun:
- **Frame sp ke neeche:** interrupted function ka data sp ke upar hai, use nahi chhoona.
- **EPC1 save:** wapas kahan jaana hai. C code mein window exception aaye toh woh bhi EPC1 overwrite karta hai, isliye pehle save.
- **LBEG/LEND/LCOUNT:** Xtensa ka "zero-overhead loop" hardware. Interrupted code loop ke beech ho sakta hai, toh ye bachana padta hai, aur handler mein `LCOUNT=0` taaki galti se loop trigger na ho.
- **PS badalna:** exception mein `EXCM=1` hota hai, jisme window exceptions allowed nahi. C code ko window chahiye, isliye `EXCM=0, WOE=1`. `INTLEVEL=1` se doosra level-1 interrupt beech mein nahi aayega (nesting nahi).
- **call4:** windowed call. C function apna `entry` khud karta hai aur stack apne aap neeche khiskata hai.
- **rfe:** "Return From Exception": EPC1 pe jump karta hai aur `EXCM` clear karta hai.

`isr_dispatch()` (C): `INTERRUPT & INTENABLE` padhta hai. Humara bit set hai toh `audio_isr()`. Koi anjaan interrupt hai toh use mask kar deta hai, taaki system usi mein na atke.

Koi aur exception (galat instruction, galat address) → `fatal_exception()` UART pe `cause`, `epc1`, `excvaddr` print karke ruk jaata hai. Debugging mein bahut kaam ka hai.

### CPU registers (Xtensa special registers, `xtensa_cpu.h`)

Ye CPU core ke registers hain, TRM mein **nahi** (TRM sirf peripherals ka hai). Ye Xtensa ISA ke standard names hain:

| Register | Kaam |
| --- | --- |
| `VECBASE` | Vector table ka base address |
| `INTENABLE` | Har CPU interrupt ka mask bit (1 = on) |
| `INTERRUPT` | Abhi kaunse interrupts pending hain |
| `INTCLEAR` | Edge/software interrupts clear karna |
| `PS` | Processor state: INTLEVEL, EXCM, UM, WOE, CALLINC |
| `EPC1` | Level-1 exception ke baad wapas jaane ka address |
| `EXCSAVE1` | Scratch register: vector mein a0 bachane ke liye |
| `EXCCAUSE` | Exception kyun aaya (4 = level-1 interrupt) |
| `CCOUNT` | CPU cycle counter (delay ke liye) |

Instructions: `rsr`/`wsr` (special register padho/likho), `rsil` (interrupt level set karo + purana PS lo), `waiti 0` (interrupts on karke so jao), `rfe`, `rfwo`/`rfwu`, `s32e`/`l32e` (window handlers ke special load/store).

### ISR → main: lock-free ring buffer

FreeRTOS nahi hai, toh queue bhi nahi. Uski jagah ek simple ring:
- **ISR sirf `head` badhata hai, main sirf `tail` badhata hai.** Ek likhne wala, ek padhne wala, toh lock ki zaroorat nahi (`volatile` kaafi hai, single core).
- Size 8 (2 ki power), isliye index `& (N-1)` se ghoomta hai.
- `head - tail` = kitne items. `>= N` = full.

**So jaana (`ring_wait()`):**
```c
cpu_set_intlevel(1);            // interrupts roko
while (ring khaali) {
    cpu_waiti();                 // ek hi instruction mein: interrupts kholo + so jao
    cpu_set_intlevel(1);         // jaage, phir roko aur check karo
}
cpu_set_intlevel(0);
```
**Race kyun nahi:** agar check ke baad aur so jaane se pehle interrupt aa jaata, toh CPU agle interrupt (16 ms baad) tak sota rehta. `waiti` interrupt kholna aur sona **ek saath (atomic)** karta hai, isliye ye gap hi nahi banta. CPU sach mein **so** jaata hai, power bhi bachti hai.

### Linker script (`esp32_baremetal.ld`)

```
IRAM 0x40080000 (128 KB): .vectors (pehle, VECBASE) → .literal → .text
DRAM 0x3FFB0000 (192 KB): .rodata + .data → .bss (NOLOAD)
```
- **`.literal` code se pehle kyun:** Xtensa ki `L32R` instruction constant ko apne se **pehle** (neeche ke address) wali memory se hi padh sakti hai.
- **0x3FFE0000 se upar nahi:** ROM wahan apna stack/data rakhta hai.
- DRAM `0x3FFB0000` DMA-capable internal RAM hai, isliye DMA buffers yahin theek hain.
- **Stack:** humne apna stack nahi banaya, ROM wala hi use ho raha hai (ROM ne `call_start_cpu0` usi pe chalaya). Windowed code mein chalte-chalte stack badalna risky hota hai, isliye ise simple rakha.

### Build aur flash

```bash
# 1. Toolchain (sirf ek baar): Espressif crosstool-NG release se xtensa-esp32-elf-gcc
#    download karke PATH mein daalo. esptool: pip install esptool pyserial
cd baremetal
make            # fw.elf -> fw.bin
# Tested build: xtensa-esp32-elf-gcc 13.2.0 (esp-13.2.0_20240530), esptool v5.7.0
# Expected size: text ~4165, data ~272, bss ~12988 bytes
make flash PORT=/dev/ttyUSB0      # 0x1000 pe likhta hai
make monitor PORT=/dev/ttyUSB0    # 115200 baud
```

**Dhyaan:** `0x1000` pe flash karne se board ka IDF bootloader overwrite ho jaata hai. Wapas IDF projects chalane ho toh normal `idf.py flash` kar do, wo bootloader wapas likh dega.

**Sahi output aisa hona chahiye:**
```
bare-metal audio: boot ok
bbpll 320 MHz requested
audio irq on CPU int 18
beep queued
peak=  12345 mean=  -200 drops=0 dma_err=0 irqs=62
```
`irqs` har line pe ~62 badhna chahiye (0.5 s mein 31 mic + 31 amp).

### Bare-metal troubleshooting

| Problem | Possible wajah | Kya karo |
| --- | --- | --- |
| Kuch print nahi, ROM ka log hi aata hai | Image galat / 0x1000 pe nahi | `esptool image_info fw.bin`, flash offset check |
| Har kuch second mein reset | Watchdog band nahi hua | `wdt_disable_all()` sabse pehle chal raha hai? |
| "boot ok" aaya, phir hang | PLL lock nahi / I2S clock nahi | `bbpll_enable_320m()` ke values; `irqs=0` rehta hai toh DMA nahi chal raha |
| `FATAL EXCEPTION cause=0` | Illegal instruction | `epc1` address `fw.map` mein dhoondo |
| `cause=3/28/29` | Galat memory access | `excvaddr` dekho; buffer/descriptor address |
| Print ke beech garbage | Baud mismatch | CPU/APB 40 MHz pe hi hai? `CPU_MHZ` |
| Link error: undefined `memset`/`__divdi3` | libgcc/flags | `-lgcc` aur `-fno-tree-loop-distribute-patterns` Makefile mein hain? |

### Bare-metal ke Interview Q&A

**Q: Bare-metal ka matlab kya hai?**
A: Koi OS ya vendor framework nahi. Startup, linker script, interrupt vectors, clocks, watchdog sab khud. Code seedha hardware registers se baat karta hai.

**Q: ESP32 boot pe bina bootloader ke program kaise chala?**
A: Chip ka mask ROM flash ke 0x1000 se image padh ke uske segments IRAM/DRAM mein copy karta hai aur ELF entry point pe jump karta hai. Humne apna poora program wahi image bana diya.

**Q: Watchdog kyun band karna pada?**
A: Flash boot mein RWDT aur TIMG0 MWDT khud on hote hain (boot hang se bachane ke liye). Band ya feed nahi kiya toh reset. Write-protect key 0x50D83AA1 se unlock karke `EN` aur `FLASHBOOT_MOD_EN` clear kiye.

**Q: Xtensa register windows kya hain?**
A: 64 physical registers, function ko 16 dikhte hain. Call pe window rotate hoti hai, toh registers save/restore kam. Registers khatam hone pe Window Overflow exception stack pe spill karta hai, return pe Underflow fill karta hai.

**Q: ESP32 pe level-1 interrupt kaise aata hai?**
A: Exception ki tarah, User/Kernel exception vector pe, `EXCCAUSE=4` ke saath. Handler context save karta hai, PS mein EXCM=0 karke C call karta hai, phir sab restore karke `rfe`.

**Q: ISR mein PS.EXCM=0 kyun kiya?**
A: EXCM=1 mein window overflow/underflow exceptions nahi ho sakte, aur C code windowed hai. INTLEVEL=1 rakha taaki nesting na ho.

**Q: FreeRTOS ke bina ISR se main loop tak data kaise?**
A: Single-producer/single-consumer lock-free ring buffer. ISR sirf head, main sirf tail likhta hai. Main `waiti 0` se so jaata hai, race-free.

**Q: Kya ye 100% independent hai?**
A: Software framework se haan: ESP-IDF, FreeRTOS, libc kuch nahi. Sirf chip ke ROM pe depend hai: boot ke liye, aur PLL frequency ke liye `rom_i2c_writeReg` (kyunki internal analog I2C undocumented hai).

---

## 12D. APLL: 44.1 / 48 kHz

### Problem kya tha

I2S ka clock do jagah se aa sakta hai (TRM Sec 22.3): **PLL_F160M** (hamesha 160 MHz) ya **APLL** (Audio PLL, tune ho sakta hai). 16 kHz ke liye 160 MHz kaam chala gaya (fractional divider ke saath, thoda jitter). Lekin music ke rates:

- 48 kHz × 64 (32-bit stereo) = 3.072 MHz BCK. 160 / 3.072 = 52.083… → exact nahi.
- 44.1 kHz × 64 = 2.8224 MHz. 160 / 2.8224 = 56.689… → exact nahi.

Fractional divider se ye "average" mein sahi aate hain, lekin har cycle ki length thodi aage-peeche hoti hai (**jitter**), jo music mein awaaz kharab karta hai. TRM khud kehta hai: high-quality audio ke liye **APLL** use karo.

### APLL ka formula (TRM Ch.7, p.170)

```
f_out = f_xtal × (sdm2 + sdm1/256 + sdm0/65536 + 4) / (2 × (odiv + 2))
shart: 350 MHz < f_xtal × (sdm2 + sdm1/256 + sdm0/65536 + 4) < 500 MHz
```
- `sdm2` 0–63, `sdm1` 0–255, `sdm0` 0–255, `odiv` 0–31, `f_xtal` = 40 MHz
- `sdm1`, `sdm0` **revision 0** chip pe nahi hote (TRM). DevKit V1 pe rev 1 ya usse naya chip hota hai.

`sdm0/65536` wala hissa isliye hai ki multiplier **fractional** ho sake. Isse APLL lagbhag kisi bhi frequency pe set ho jaata hai, aur output ek "asli" clock hai (divider wala jitter nahi).

### I2S ke saath plan

Sab rates ke liye ek hi pattern: **N = 2** (b = 0, a = 1, koi fraction nahi), **M = 8**, 32-bit stereo:
```
f_apll = fs × 32 × 2 × M × N = fs × 1024
```

`tools/apll_calc.py` ne har valid `odiv` try karke sabse kam error wali setting nikaali:

| fs | f_apll | odiv | sdm2 | sdm1 | sdm0 | numerator | error |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 16000 | 16.384 MHz | 9 | 5 | 2 | 222 | 360.448 MHz | −0.005 ppm |
| 22050 | 22.5792 MHz | 6 | 5 | 8 | 28 | 361.267 MHz | −0.31 ppm |
| 32000 | 32.768 MHz | 4 | 5 | 212 | 149 | 393.216 MHz | −0.15 ppm |
| 44100 | 45.1584 MHz | 2 | 5 | 8 | 28 | 361.267 MHz | −0.31 ppm |
| 48000 | 49.152 MHz | 2 | 5 | 212 | 149 | 393.216 MHz | −0.15 ppm |

0.3 ppm matlab 1 ghante mein ~1 ms ka farak. Insaan ke kaan ke liye zero.

### "Register TRM mein nahi hai": iska hal

TRM formula aur power bits deta hai, lekin `sdm0/1/2` aur `odiv` **kis register mein likhne hain, ye nahi**. Wajah: ye registers chip ki **internal analog I2C bus** pe hain (BBPLL ki tarah, Section 12C), memory-mapped nahi. Us bus pe sirf chip ke **mask ROM** ke routines likh sakte hain:

| ROM routine | Address | Kaam |
| --- | --- | --- |
| `rom_i2c_writeReg` | `0x400041A4` | poora byte likho |
| `rom_i2c_writeReg_Mask` | `0x400041FC` | byte ke kuch bits (msb..lsb) likho |
| `rom_i2c_readReg_Mask` | `0x400041C0` | kuch bits padho |

APLL block = `0x6D`, host = 3. Register map (ESP-IDF v5.2.2 `regi2c_apll.h` se, reference ke liye):

| Analog reg | Bits | Field |
| --- | --- | --- |
| 0 | 7:0 | `IR_CAL_DELAY` (calibration start) |
| 3 | 7 | `OR_CAL_END` (calibration done flag) |
| 4 | 4:0 | `OR_OUTPUT_DIV` = **odiv** |
| 5 | 7:0 | `SDM_STOP` (sigma-delta restart) |
| 7 | 5:0 | `DSDM2` = **sdm2** |
| 8 | 7:0 | `DSDM1` = **sdm1** |
| 9 | 7:0 | `DSDM0` = **sdm0** |

**[UNVERIFIED]**: ye addresses/values TRM se nahi, Espressif ke open-source code se hain. Hardware pe check karna hai.

### `apll_set()` ka sequence

1. **Power on** (TRM se pakka): `RTC_CNTL_ANA_CONF_REG` (`0x3FF48030`): bit 23 `PLLA_FORCE_PD` = 0, bit 24 `PLLA_FORCE_PU` = 1. Reset pe bit 23 = 1 hota hai, yaani APLL by default **band** hai.
2. `sdm2`, `sdm0`, `sdm1` likho.
3. `SDM_STOP` = 0x09, phir 0x49 (rev 0 pe 0x69): sigma-delta modulator ko naye number ke saath restart karna.
4. `odiv` likho.
5. **Calibration**: `IR_CAL_DELAY` = 0x0F, 0x3F, 0x1F.
6. `OR_CAL_END` = 1 hone tak wait (timeout ke saath, taaki atke nahi).

Chip revision `EFUSE_BLK0_RDATA3_REG` (`0x3FF5A00C`) ke bit 15 se padha **[UNVERIFIED]**. Rev 0 pe `sdm0/sdm1` zero kar dete hain.

### I2S ko APLL pe daalna (`i2s_set_clock_apll()`)

`I2S_CLKM_CONF_REG`: `CLKA_ENA` (bit 21) = 1 → APLL source. `DIV_NUM` = 2, `DIV_B` = 0, `DIV_A` = 1.
`I2S_SAMPLE_RATE_CONF_REG`: `TX_BCK_DIV_NUM` = 8, `TX_BITS_MOD` = 32.

`i2s_tx_change_rate()`: `TX_START` band → clock badlo → `TX_START` wapas. Isse speaker chalte-chalte rate badal sakta hai.

### Ek APLL, do I2S: design decision

ESP32 mein **APLL ek hi hai**. Agar I2S0 aur I2S1 dono APLL pe hon, toh dono ka rate same hona padega. Isliye:
- **Mic (I2S0)**: hamesha **PLL_F160M** pe, 16 kHz. Speech ke liye kaafi, aur APLL se azaad.
- **Speaker (I2S1)**: **APLL** pe, koi bhi rate (16k TTS, 44.1k/48k music).

Ab dono alag rate pe ek saath chal sakte hain.

### Kahan use hua

- `baremetal/main.c`: `APLL_DEMO 1`. 16 kHz beep ke baad speaker 48 kHz pe switch hota hai aur 3 kHz ka tone bajta hai (wahi 16-sample sine table, 48 kHz pe 3 kHz ban jaata hai). UART pe `APLL 48 kHz: ok` aana chahiye. Xtensa gcc se build hota hai.
- `network/`: server `rate 44100` command bhejta hai, ya `play song.wav` khud file ka rate set kar deta hai.

**Wi-Fi ke saath dhyaan:** Wi-Fi ka radio (PHY) bhi isi analog I2C bus ko use karta hai. `network/` mein `APLL_USE_IDF_REGI2C_LOCK` on hai, jisse humare ROM calls ESP-IDF ka `regi2c_enter_critical()` lock lete hain, taaki dono ek saath bus pe na likhein.

### APLL Interview Q&A

**Q: 48 kHz ke liye PLL_F160M kyun nahi?**
A: 160 MHz ko 3.072 MHz BCK mein exactly divide nahi kar sakte. Fractional divider average sahi deta hai, lekin jitter aata hai. APLL ko exact frequency (49.152 MHz) pe set kar sakte hain.

**Q: APLL ka sdm0/sdm1/sdm2 kya hai?**
A: Multiplier ka integer (sdm2) aur fraction (sdm1/256 + sdm0/65536). Isse output frequency bahut barik tune hoti hai, ~0.3 ppm accuracy.

**Q: APLL ke registers kahan hain?**
A: Memory-mapped nahi, chip ki internal analog I2C bus pe. TRM mein documented nahi. Chip ROM ke `rom_i2c_writeReg_Mask` se likhe.

**Q: Mic aur speaker alag rate pe kaise?**
A: APLL ek hi hai. Mic ko PLL_F160M (16 kHz) pe rakha aur speaker ko APLL diya. Har I2S ka clock source alag choose hota hai (`CLKA_ENA`).

---

## 12E. Stage 8: Wi-Fi, NUC link, device management, boot, OTA

> **Status:** `network/` ek poora ESP-IDF v5.x project hai. **ESP-IDF v5.2.2 + `xtensa-esp32-elf-gcc` esp-13.2.0_20230928 se build pass hota hai, humare code mein 0 warnings.** Output `build/smart_speaker_fw.bin` = 916 KB (OTA slot 1.875 MB ka ~48%, toh aage features ke liye jagah hai). Build ne do asli galtiyan pakdi jo theek kar di: (1) `partitions.csv` mein comments galat column mein the (flags column samjha gaya), (2) `audio.c` mein `FreeRTOS.h` se pehle `task.h` include tha. NUC wala server (`tools/speaker_server.py`) ek nakli device (`tools/fake_device.py`) ke saath **chala ke test kiya**: hello, commands, ack, mic recording (WAV), speaker playback (44.1 kHz stereo WAV aur 8 kHz WAV resample), OTA file serving (HTTP 200), sab chala. **Board pe abhi test nahi hua.**

### "Independent" kyun nahi?

Wi-Fi ke liye ESP-IDF zaroori hai. ESP32 ka Wi-Fi/radio driver **closed-source binary** hai jo sirf ESP-IDF ke saath aata hai, aur uske registers publicly documented nahi hain. Isliye `network/` IDF pe bana hai. Lekin audio path (I2S, DMA, interrupt matrix, APLL) wahi humara apna register-level code hai.

### Bada picture

```mermaid
flowchart LR
    subgraph ESP["ESP32 (network/)"]
        MIC["I2S0 mic → DMA → ISR → mic_task"] --> MSB["g_mic_sb (16 kHz s16)"] --> LINK["link"]
        RXT["rx"] --> SSB["g_spk_sb"] --> AMP["spk_task → ISR → DMA → I2S1 amp"]
        DEV["device: NVS, cmds, health"]
        OTA["ota: HTTP download"]
    end
    subgraph NUC["NUC (tools/speaker_server.py)"]
        REC["MIC_PCM → recordings/*.wav (aage: ASR)"]
        PLAY["play file.wav (aage: TTS)"]
        CMD["vol / rate / mic / ota ..."]
        FW["HTTP :8000 → ./firmware/*.bin"]
    end
    LINK -->|"TCP :5050 MIC_PCM"| REC
    PLAY -->|"SPK_PCM"| RXT
    CMD <-->|"CMD / ACK"| DEV
    FW -->|HTTP| OTA
```

### Boot flow (poora, power on se `app_main` tak)

```mermaid
flowchart TD
    R["1. ROM (chip ke andar)<br/>flash 0x1000 se 2nd-stage bootloader RAM mein"]
    R --> B["2. Bootloader (0x1000)<br/>partition table padhta hai (0x8000)"]
    B --> P["3. Partition table<br/>nvs, otadata, phy_init, ota_0, ota_1"]
    P --> O["4. otadata (0xD000)<br/>ota_0 ya ota_1? + image ki state"]
    O --> C["5. Bootloader: image check (checksum/hash), MMU set, app jump"]
    C --> A["6. app_main(): device_init → audio_start → wifi_start → link_start"]
```

**`app_main` mein order kyun:**
1. `device_init()`: NVS kholo, settings padho, **boot counter** badhao. Baaki sab ko settings chahiye.
2. `audio_start()`: **Wi-Fi se pehle**. Do wajah: (a) free CPU interrupt humein pehle mil jaaye, Wi-Fi baad mein `esp_intr_alloc` se apna le; (b) APLL ka analog-bus kaam Wi-Fi PHY ke shuru hone se pehle ho jaaye.
3. Boot **chirp** (pehle beep tha, ab Section 12F): "main zinda hoon" wali awaaz + echo delay calibration. Network na bhi ho toh pata chalta hai board boot hua.
4. `wifi_start()` → `link_start()`.

**Reset reason:** `esp_reset_reason()` HELLO mein jaata hai: `power_on`, `software`, `panic`, `task_watchdog`, `brownout` (supply kam padi, jaise speaker full volume pe). Field mein debugging ke liye bahut kaam ka.

### Partition table (`partitions.csv`, 4 MB flash)

| Name | Offset | Size | Kaam |
| --- | --- | --- | --- |
| `nvs` | 0x9000 | 16 KB | Settings: Wi-Fi, server, volume, name, rate, boot count |
| `otadata` | 0xD000 | 8 KB | Kaunsa slot boot hoga + uski state |
| `phy_init` | 0xF000 | 4 KB | Wi-Fi RF calibration |
| `ota_0` | 0x10000 | 1.875 MB | Firmware slot A |
| `ota_1` | 0x1F0000 | 1.875 MB | Firmware slot B |

`0x1F0000 + 0x1E0000 = 0x3D0000`, jo 4 MB (`0x400000`) ke andar hai.

### Wi-Fi (`wifi.c`)

- **Station mode**: ghar ke router se judna.
- Event-driven: `WIFI_EVENT_STA_START` → `esp_wifi_connect()`; `STA_DISCONNECTED` → dobara connect (hamesha ke liye); `IP_EVENT_STA_GOT_IP` → event group ka bit set.
- `link_task` `wifi_wait_connected()` pe wait karta hai jab tak IP na mile.
- `esp_wifi_set_ps(WIFI_PS_NONE)`: modem sleep band. Sleep mein radio beech-beech mein so jaata hai, jisse audio packets mein 100+ ms ka delay aa sakta hai.

### Wire protocol (`proto.h`, server mein same)

Har message = **12-byte header + payload**, little-endian:

| Field | Size | Matlab |
| --- | --- | --- |
| `magic` | 4 | `0x314B5053` = "SPK1". Galat stream pakadne ke liye |
| `type` | 1 | message type (neeche) |
| `flags` | 1 | abhi 0 (future use) |
| `seq` | 2 | counter, debugging ke liye |
| `len` | 4 | payload bytes (max 64 KB) |

| Type | Direction | Payload |
| --- | --- | --- |
| 1 HELLO | dev → srv | JSON: name, MAC, firmware version, IDF version, reset reason, boot count, partition, OTA state, rates, volume |
| 2 HEARTBEAT | dev → srv | JSON har 5 s: uptime, RSSI, free heap, mic drops, DMA errors, speaker buffer, underruns |
| 3 MIC_PCM | dev → srv | s16le mono 16 kHz, 640 bytes = 20 ms |
| 4 SPK_PCM | srv → dev | s16le mono, device ke current speaker rate pe |
| 5 CMD | srv → dev | JSON `{"id":n,"cmd":"...",...}` |
| 6 ACK | dev → srv | JSON `{"id":n,"ok":true/false,"msg":"..."}` |
| 7 LOG | dev → srv | text (OTA progress wagairah) |

**Ek hi TCP connection kyun:** commands, audio, logs sab ek socket pe; `type` se alag hote hain. Ek connection = ek reconnect logic, ek firewall port.

**TCP kyun, UDP kyun nahi:** ASR ko poora utterance chahiye, beech ke packets gire toh words kat jaate hain. TCP order aur delivery guarantee karta hai. Local Wi-Fi pe TCP ki latency (kuch ms) chal jaati hai. Aur TCP ka **flow control** speaker ke liye free pacing deta hai (neeche).

**`TCP_NODELAY`:** Nagle algorithm band. Warna chhote packets (ACK, 640-byte mic chunks) jodne ke liye TCP ~40–200 ms ruk sakta hai.

### Link tasks (`link.c`)

- **`link_task`** (core 1): Wi-Fi ka intezaar → `connect()` → **HELLO** → `ota_mark_good_if_pending()` → loop: `g_mic_sb` se 20 ms chunk → MIC_PCM; har 5 s HEARTBEAT. Connection toota → socket band → 1 s baad dobara.
- **`rx_task`** (core 1): header padho → magic/size check → type ke hisaab se: SPK_PCM seedha `g_spk_sb` mein; CMD → `device_handle_cmd()` → ACK.
- **`link_send()`** mutex ke saath. Do tasks (link + rx ka ACK) ek hi socket pe likhte hain, aur ek message ke bytes beech mein mix nahi hone chahiye.

**Speaker pacing (backpressure):** Server poori WAV file ek saath bhej deta hai. Device pe `g_spk_sb` (48 KB) bhar jaata hai → `rx_task` `xStreamBufferSend` pe ruk jaata hai → woh socket se padhna band kar deta hai → TCP receive window band → server ka `drain()` ruk jaata hai. Matlab server apne aap **utni hi speed** se bhejta hai jitni speed se speaker bajata hai, bina kisi timer ke.

### Audio glue (`audio.c`)

- **`mic_task`**: ISR se mic DMA buffer (256 samples) → 24-bit se 16-bit (`>> 16`) → `g_mic_sb`. Buffer full ho (network slow) toh drop. Real-time audio mein purana data rok ke rakhna bekaar hai.
- **`spk_task`**: khaali amp buffer → `g_spk_sb` se 500 samples → **volume** (`sample × vol / 100`) → DMA buffer. Data kam pada toh baaki silence aur `spk_underruns++`.
- Speaker DMA: `network/` mein **8 buffers × 1000 words** (500 frames). 48 kHz pe ek buffer 10.4 ms, ring 83 ms. 16 kHz wale 4 × 256 frames 48 kHz pe sirf 21 ms dete, jo Wi-Fi ke saath kam hai. Ye `main/CMakeLists.txt` mein `AMP_DMA_BUFS=8u AMP_DMA_WORDS=1000u` se set hai (1000 words × 4 = 4000 bytes, descriptor ki 4092 limit ke andar).

### Device management (`device.c`)

**NVS (Non-Volatile Storage):** flash ka key-value store, power jaane pe bhi data rehta hai. Namespace `"cfg"`:

| Key | Type | Matlab |
| --- | --- | --- |
| `ssid`, `pass` | str | Wi-Fi |
| `host`, `port` | str, u16 | NUC server |
| `name` | str | device ka naam |
| `vol` | u8 | volume |
| `rate` | u32 | speaker rate |
| `boots` | u32 | boot counter |

Pehli boot pe NVS khaali → `app_config.h` ke defaults. Server se badli hui setting NVS mein save hoti hai.

**Commands** (server CLI → device):

| Command | JSON | Asar |
| --- | --- | --- |
| `status` | `{"cmd":"status"}` | ACK mein heartbeat jaisa status |
| `vol 40` | `{"cmd":"volume","value":40}` | turant + NVS |
| `mic off` | `{"cmd":"mic","value":false}` | mic streaming band (privacy) |
| `rate 44100` | `{"cmd":"rate","value":44100}` | APLL re-tune + NVS |
| `beep` | `{"cmd":"beep"}` | 0.5 s test tone |
| `flush` | `{"cmd":"spk_flush"}` | speaker buffer khaali (stop) |
| `name kitchen` | `{"cmd":"name","value":"kitchen"}` | NVS |
| `wifi S P` | `{"cmd":"wifi","ssid":..,"pass":..}` | NVS, reboot pe lagu |
| `server H P` | `{"cmd":"server","host":..,"port":..}` | NVS, reboot pe lagu |
| `ota f.bin` | `{"cmd":"ota","url":"http://..."}` | firmware update |
| `reboot` | `{"cmd":"reboot"}` | 0.5 s baad restart |

### OTA + rollback (`ota_update.c`)

```mermaid
flowchart TD
    S["server: ota fw_v2.bin"] --> C["device ko: {cmd: ota, url: http://NUC:8000/fw_v2.bin}"]
    C --> T["ota_task (core 1, background)"]
    T --> N["next slot = jisme abhi NAHI chal rahe<br/>(ota_0 chal raha hai to ota_1)"]
    N --> G["HTTP GET → esp_ota_write() 4 KB chunks<br/>progress LOG har 10%"]
    G --> E["esp_ota_end(): checksum/hash check"]
    E --> SB["esp_ota_set_boot_partition(ota_1): otadata update"]
    SB --> RB["reboot"]
    RB --> BL["bootloader: ota_1 boot, state = PENDING_VERIFY"]
    BL --> H{"naya firmware server se juda,<br/>HELLO bheja?"}
    H -->|haan| V["esp_ota_mark_app_valid_cancel_rollback()<br/>state = VALID"]
    H -->|"nahi (crash / reboot)"| RO["bootloader rollback → purana ota_0"]
```

**Rollback kyun zaroori:** maan lo naye firmware mein bug hai aur woh boot pe crash karta hai. Bina rollback ke device "brick" ho jaata (har baar crash). `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE` ke saath: naya image `PENDING_VERIFY` mein boot hota hai. Agar woh khud ko VALID mark karne se pehle reset ho gaya, toh bootloader agli baar **purane slot** pe wapas chala jaata hai.

**"Valid" ka test humne kya rakha:** firmware **server tak pahunch gaya** (Wi-Fi + TCP + HELLO). Ye accha test hai kyunki OTA bhi isi raaste se aata hai. Agar naya firmware server tak nahi pahunch sakta, toh woh dobara update bhi nahi le paayega.

**Signed OTA (opt-in, `sdkconfig.signed`):** `esp_ota_end()` sirf image ka hash check karta hai, ye nahi ki image *tumhari* hai. OTA plain HTTP par hai aur link par login nahi hai, to LAN par NUC ki jagah koi aur bhi `ota` bhej sakta hai. `sdkconfig.signed` ke saath har naya image tumhari ECDSA key se signed hona chahiye, warna `esp_ota_end()` use reject kar deta hai. Secure boot / eFuse nahi jalta, USB se hamesha wapas aa sakte ho. Steps us file ke upar likhe hain.

**Dono slot kyun:** jo firmware chal raha hai, use update ke dauraan overwrite nahi kar sakte. Isliye doosre slot mein likhte hain. Download beech mein toot jaaye toh purana firmware safe rehta hai.

### NUC server (`tools/speaker_server.py`)

Sirf Python standard library chahiye (3.8+).

```bash
cd tools
python3 speaker_server.py          # TCP 5050 (device), HTTP 8000 (OTA files)
```
- Device judte hi HELLO dikhta hai, aur mic audio `recordings/<name>_<time>.wav` mein record hota hai. Ye wahi file hai jo aage ASR (Whisper) ko denge.
- `help` likho, saare commands dikh jaayenge (upar ki table).
- `play song.wav`: 16-bit WAV. Stereo ho toh mono kar deta hai. Rate supported ho (16k/22.05k/32k/44.1k/48k) toh device ka rate badal deta hai, warna linear resample.
- `echo on`: mic seedha speaker pe (speaker 16 kHz pe ho). Latency test ke liye.
- `ota fw.bin`: pehle `.bin` (build ka `build/smart_speaker_fw.bin`) `tools/firmware/` mein rakho.

**Bina hardware ke test:**
```bash
python3 speaker_server.py --port 5050      # terminal 1
python3 fake_device.py --seconds 30        # terminal 2 (nakli ESP32: 440 Hz mic tone)
```
Humne isi tarah test kiya: status, vol, mic on/off, rate (galat rate pe `ok:false`), 1 s 44.1 kHz stereo WAV + 1 s 8 kHz WAV play (fake device ne 2.00 s audio receive kiya), OTA command + HTTP download (200), aur mic recording 16 kHz mono WAV ban gayi.

### Build / flash (`network/`)

```bash
cd network
# app_config.h mein Wi-Fi + NUC ka IP daalo (sirf pehli baar)
idf.py set-target esp32
idf.py build
idf.py -p /dev/ttyUSB0 flash monitor
```
`sdkconfig.defaults` partition table, rollback, 1 ms tick, aur version "1.0.0" set karta hai. OTA test: `CONFIG_APP_PROJECT_VER` ko "1.0.1" karo → `idf.py build` → `build/smart_speaker_fw.bin` ko `tools/firmware/` mein copy → server mein `ota smart_speaker_fw.bin` → HELLO mein `fw 1.0.1 (ota_1, valid)` aana chahiye.

### Network troubleshooting

| Problem | Possible wajah | Kya karo |
| --- | --- | --- |
| Chirp baja, HELLO nahi aaya | Wi-Fi/IP galat | Serial log mein `got IP` aaya? `app_config.h` ka SSID/IP; NUC firewall port 5050 |
| `connect failed` baar-baar | Server band / galat IP | `python3 speaker_server.py` chal raha hai? NUC ka IP badla? |
| Audio atak-atak ke | Wi-Fi kamzor | heartbeat ka `rssi` (−70 se neeche bura), `spk_underruns` |
| `mic_drops` badh raha | Network slow | RSSI dekho, ya kam log/prints |
| `brownout` reset | Speaker zyada current kheench raha | volume kam, VIN pe capacitor, achhi USB supply |
| OTA "http status 404" | File `firmware/` mein nahi | path / naam check |
| OTA ke baad purana firmware wapas | Naya firmware server tak nahi pahuncha → rollback | Naye firmware ka Wi-Fi/server config check karo |
| Build error: `esp_private/regi2c_ctrl.h` | IDF version alag | `APLL_USE_IDF_REGI2C_LOCK` hata ke dekho (Wi-Fi ke saath rate change risky) |

### Network/OTA Interview Q&A

**Q: Audio ke liye TCP kyun, UDP kyun nahi?**
A: Speech recognition ke liye har sample chahiye, aur order sahi chahiye. TCP ye deta hai. Local Wi-Fi pe latency kam hai. TCP ka flow control speaker playback ko apne aap pace karta hai.

**Q: Backpressure kya hai, tumne kaise use kiya?**
A: Jab receiver slow ho toh sender ko rokna. Device ka speaker buffer bhara toh rx task socket padhna band karta hai, TCP window band hoti hai, aur server ka send ruk jaata hai. Koi alag pacing logic nahi chahiye.

**Q: OTA mein do partitions kyun?**
A: Chalte hue firmware ko overwrite nahi kar sakte, aur download fail ho toh device chalna chahiye. Doosre slot mein likhte hain, verify karte hain, phir boot pointer (otadata) badalte hain.

**Q: Rollback kaise kaam karta hai?**
A: Naya image PENDING_VERIFY state mein boot hota hai. App apna health check pass karke `esp_ota_mark_app_valid_cancel_rollback()` bulata hai. Usse pehle reset ho gaya toh bootloader purane slot pe wapas jaata hai.

**Q: NVS kya hai?**
A: Flash pe key-value storage, wear-levelling ke saath. Settings reboot/power-off ke baad bhi rehti hain.

**Q: Device management mein kya-kya rakha?**
A: Identity (name, MAC, firmware version, partition), health (uptime, RSSI, heap, drops, underruns, reset reason, boot count), remote config (volume, rate, Wi-Fi, server), aur remote actions (beep, reboot, OTA).

**Q: Modem sleep kyun band kiya?**
A: Power save mein radio beech-beech mein soti hai, jisse packets 100 ms+ late aa sakte hain. Voice assistant ke liye latency zyada important hai. Mains-powered speaker hai, toh power ki chinta kam.

**Q: Audio Wi-Fi se pehle kyun init kiya?**
A: Free CPU interrupt pehle humein mile, aur APLL ka analog-bus kaam Wi-Fi PHY ke shuru hone se pehle ho. Plus beep se pata chal jaata hai board zinda hai, chahe network na ho.

---

## 12F. Layer-3 DSP firmware mein

Poori theory, test results aur interview Q&A **`03_audio_dsp/README.md`** mein hain. Yahan sirf firmware ka hissa.

**Kya badla `network/` mein:**
- `components/audio_dsp/`: DSP library (plain C, koi IDF API nahi). `DSP_AEC_MAX_TAPS=512`, `DSP_AEC_MAX_DELAY=1` (bulk delay firmware ka ring buffer karta hai).
- `main/audio.c`:
  - `spk_task` (core 0): har bajaya sample (jab speaker 16 kHz pe ho) `ref_ring[8192]` (int16) mein bhi jaata hai.
  - `mic_task` (**core 1**, Wi-Fi core 0 pe): mic frame + utne hi ref samples → `dsp_process()` → saaf audio `g_mic_sb` mein.
  - **Boot chirp** (300 Hz → 4 kHz, 250 ms) purane beep ki jagah bajta hai. Isi se echo delay naapa jaata hai (0.6 s ka cross-correlation, int16 pe), aur `ref_ring` ka read pointer utna peeche khiskaya jaata hai.
- `sdkconfig.defaults`: CPU **240 MHz** (AEC ko CPU chahiye).
- `app_config.h`: speaker stream buffer 48 → 32 KB (RAM bachane ke liye).
- `proto.h`: MIC_PCM header ka `flags` bit0 = **VAD speech** (`PROTO_FLAG_SPEECH`).
- `device.c`: heartbeat mein `"dsp":{vad, aec, ns, agc, aec_delay, erle_db, agc_db, noise_dbfs, far_active, dsp_us, vad_only}`. Naye commands `dsp`, `calibrate`, `mic_mode`.

**Server commands (naye):**

| Command | Kaam |
| --- | --- |
| `dsp aec off` (ya `ns` / `agc`, `on` / `off`) | ek block on/off |
| `calibrate` | chirp bajao, echo delay dobara naapo |
| `micmode vad` / `micmode all` | sirf speech bhejo / sab bhejo |
| `vad on` / `vad off` | server pe speech/silence print |

**Board pe kya dekhna:** `verbose on` karke heartbeat mein:
- `delay`: calibration ke baad −1 nahi hona chahiye (log mein "echo delay ... samples").
- `dsp_us`: ek frame ka time. 16000 µs (16 ms) se kaafi kam hona chahiye; 12000 se upar ho toh `audio.c` mein `DSP_AEC_TAPS_FW` 256 kar do.
- `erle`: speaker bajate waqt 15–25 dB aaye toh AEC kaam kar raha hai.

**Build:** ESP-IDF v5.2.2, 0 warnings. Firmware 933 KB (OTA slot ka ~49%), static DRAM 133 KB (73%), `s_dsp` 36 KB.

**Limitations:** AEC sirf jab speaker **16 kHz** pe ho (44.1/48 kHz music ke liye ref ka resampler chahiye). Hardware pe abhi test nahi hua.

---

## 12G. On-device wake word + privacy gate (Layer 4 ka hissa chip par)

Naye files: `network/components/wakeword/` (`ww_detect.c/.h`, generated `ww_model.h`) aur `network/main/wake.c/.h`.

```mermaid
flowchart LR
    MT["mic_task (core 1)"] --> DP["dsp_process"] --> O["out[256]"]
    O --> MSB["g_mic_sb"] --> L["link (agar gate / mode allow kare)"]
    O --> WSB["g_ww_sb (4 KB)"] --> WT["wake_task (core 0, prio 4)<br/>ww_process(): MFCC + MLP"]
    WT -->|fire| W["MSG_WAKE + gate open"]
```

**C detector (`ww_detect.c`)**, `04_speech_engines/wakeword` ka exact C version:
- Pre-emphasis 0.97 → 400-sample Hamming → 512 FFT (Layer 3 ka apna `dsp_fft`) → 40 mel (bin edges model file se) → log → DCT → 13 MFCC. Har 160 samples par ek frame.
- Har 1280 samples (80 ms): 98 frames → CMN → 4-frame pool → 312 → `(x-mu)/sd` → Dense 32 ReLU → 16 ReLU → 1 sigmoid.
- Smoothing 2, refractory 1.5 s.
- Python se compare: max score farq 0.0014 (`04_speech_engines/ondevice_test`).

**Protocol:** `MSG_WAKE = 8` (dev → srv) JSON `{"score","phrase","us"}`. HELLO mein `"wake":{"phrase","thr"}` aur `"caps":["wake","mic_gate"]`, heartbeat mein `"mic_mode"` aur `"wake":{on,phrase,thr,peak,count}`.

**Commands:**
| JSON | Kaam |
|---|---|
| `{"cmd":"mic_mode","value":"wake"}` | mic sirf chip-wake ke baad (privacy) |
| `{"cmd":"wake","on":true,"threshold":0.9}` | detector on/off, threshold |
| `{"cmd":"mic_gate","value":true}` | gate khol/band (push-to-talk / command khatam) |

Server CLI: `micmode wake`, `wakecfg on 0.9`, `gate open|close`.

**Gate:** wake ke baad 4 s (`WAKE_GATE_MS`), VAD speech par +1 s, max 10 s. Times `esp_timer` (ms) mein, volatile int64. Ek hi writer per field, isliye mutex ki zaroorat nahi.

**Build:** ESP-IDF v5.2.2, 0 warnings. Image 982 KB (OTA slot ka 50%). **DRAM 152 KB / 84%** (pehle 73%). Wake ka static RAM ~19.6 KB. Weights 44 KB flash mein (`const`). Board par `heap_min` check karna zaroori hai: Wi-Fi ko runtime heap chahiye.

**Kyun core 0 low priority?** DSP ko 16 ms mein khatam hona hi chahiye (core 1). Wake detector thoda late ho jaye to farq nahi padta (stream buffer 128 ms slack deta hai).

## 12H. Wi-Fi setup portal + multi-room sync (Layer 6 ke firmware hisse)

**Setup portal (`main/prov.c`)**: Wi-Fi saved nahi hai, ya BOOT button 3 s daba hai → ESP32 khud Wi-Fi **Kestrel-Setup-XXXX** banata hai (APSTA), chhota DNS server (har naam → 192.168.4.1) aur HTTP page (Wi-Fi scan list, password, NUC address, naam). Save → NVS → restart. Saved Wi-Fi 60 s tak na mile to portal **apne aap nahi** khulta: ESP32 usi Wi-Fi ko try karta rehta hai (router ke wapas aate hi jud jaata hai). Wajah: router outage ke waqt khula setup Wi-Fi paas ka koi bhi banda join karke speaker ko apne "NUC" par point kar sakta tha, aur phir OTA se apna firmware daal sakta tha. Wi-Fi/password badla hai → power-on par BOOT 3 s dabao. Purana behaviour chahiye to `PROV_FALLBACK_PORTAL 1` (`prov.h`). Poora flow: `06_platform_ecosystem/README.md` section 4.

```mermaid
flowchart LR
    A["app_main"] --> B{"prov_needed_at_boot()?"}
    B -->|nahi| C{"wifi_wait_connected(60 s)"}
    C -->|haan| D(["link_start()"])
    C -->|"nahi: log, phir se wait"| C
    B -->|haan| F["prov_start(0)"]
```

**Naye messages (`proto.h`)**:

| Type | Direction | Payload |
|---|---|---|
| `MSG_TIME = 9` | srv → dev | `int64 t_srv_us` |
| `MSG_TIME = 9` | dev → srv | `int64 t_srv_us, int64 t_dev_us` (rx_task turant jawab deta hai) |
| `MSG_SPK_SYNC = 10` | srv → dev | `int64 play_at_dev_us` + s16le PCM |

**Kab bajega (`audio_spk_next_play_us`)**: ISR har amp `OUT_EOF` par `amp_eof_us = esp_timer_get_time()` likhta hai. DMA ring hamesha bhari rehti hai, to `next = now + (stream buffer + BUFS×FRAMES − (now − eof)×rate) / rate`.

**`sync_chunk` (`link.c`)**: `err = play_at − next`. +20 ms se zyada → silence, −20 ms se kam → shuru ke samples phenko, 1–20 ms → har 400 samples mein 1 drop/repeat. Heartbeat mein `"sync":{"err_us","chunks","hard","soft"}`. HELLO caps: `"sync","setup_portal"`.

**Server**: `speaker_server.py` har sync-capable device se har 2 s TIME ping karta hai (min-RTT filter), `Device.play_sync(pcm, t)` timestamp jodta hai. CLI `clock` offset/RTT dikhata hai. `--plugin` ab kai baar de sakte ho, `--no-cli` service ke liye.

**Build:** 0 warnings. Image 1017 KB, **DRAM 154.5 KB / 85.5%** (portal ke buffers heap se, static nahi). `tools/fake_sync_device.py` isi algorithm ka Python simulator hai (tests ke liye).

## 13. Build / Flash (ESP-IDF)

Generic steps (apne ESP-IDF version ke hisaab se adjust karna):

```bash
# 1. ESP-IDF environment load karo (install ke baad)
. $HOME/esp/esp-idf/export.sh

# 2. Naya project (ya kisi example ko copy karo)
idf.py create-project smart_speaker_fw
cd smart_speaker_fw
idf.py set-target esp32

# 3. main/ folder ka saara purana content hatao, aur
#    polling/ YA dma/ folder ki SAARI files (CMakeLists.txt samet) main/ mein copy karo
rm -rf main/*
cp /path/to/02_firmware_drivers/polling/* main/     # pehla test
# phir:       rm -rf main/* && cp /path/to/02_firmware_drivers/dma/* main/
# aakhir mein: rm -rf main/* && cp /path/to/02_firmware_drivers/interrupt/* main/

# 4. main/CMakeLists.txt already diya hua hai:
#    idf_component_register(SRCS "main.c" INCLUDE_DIRS ".")

# 5. Build + flash + serial monitor
idf.py build
idf.py -p /dev/ttyUSB0 flash monitor     # Windows pe COM3 jaisa port
```

- Monitor se bahar: `Ctrl + ]`.
- Agar flash nahi ho raha, toh board ka **BOOT** button daba ke rakho jab "Connecting..." aaye.

---

## 14. Troubleshooting

| Problem | Possible wajah | Kya karo |
| --- | --- | --- |
| Mic: sab samples 0 | Galat channel / wiring | `RX_MSB_RIGHT = 1` try karo; SD → GPIO23 check; L/R → GND check |
| Mic: sab `-1` / `FFFFFF..` | SD floating ya galat pin | SD wiring, INMP441 ko 3V3 mil raha hai check |
| Mic: values badal rahi lekin awaaz pe react nahi | Clock/format galat | BCK pin pe ~1.024 MHz, WS pe 16 kHz (scope/logic analyser) |
| Mic: peak hamesha max | Bit alignment galat | Philips mode (`MSB_SHIFT`), `BITS_MOD = 32` check |
| Speaker: chup | Power / SD pin / DIN | VIN pe 5 V, SD pin LOW nahi hona chahiye, DIN → GPIO17 |
| Speaker: bahut tez/crackle | Gain / supply droop | GAIN pin settings, VIN–GND pe 470–1000 µF cap |
| Board full volume pe reset | USB current kam | Volume kam, cap lagao, alag 5 V supply (GND common) |
| WROVER board pe kuch nahi | GPIO17 PSRAM ka hai | DIN aur `IO_MUX_GPIO17_REG` ko free pin pe badlo |
| Watchdog warning | Busy loop | `vTaskDelay(1)` beech mein |
| Loopback pe seeti | Acoustic feedback | Mic speaker se door, volume kam |

---

## 15. Pending Work

1. **Hardware test:** beep + mic level DevKit V1 pe. Pehla kaam.
2. ~~Stage 5: DMA~~ → code ban gaya (Section 12A). Ab hardware pe test karna hai.
3. ~~Interrupts~~ → code ban gaya (Section 12B). Hardware pe test karna hai.
4. ~~APLL registers~~ → code ban gaya (Section 12D). Hardware pe 48 kHz tone sun ke check karna hai.
5. **`baremetal/` ko hardware pe test karna** (build ho chuka hai, board pe nahi chala).
6. ~~Boot, Wi-Fi/network, device management, OTA~~ → `network/` ban gaya aur ESP-IDF v5.2.2 se build pass (Section 12E). **Board pe chalana baaki hai.**
7. ~~Layer 3 (DSP)~~ → `03_audio_dsp/` ban gaya aur firmware mein jud gaya (Section 12F). Agla: Layer 4 (wake word, ASR, TTS).

---

## 16. Interview Q&A

**Q1. I2S kya hai aur isme kitni lines hoti hain?**
Do chips ke beech digital audio ka serial bus. 3 main lines: BCK (bit clock), WS (left/right select, frequency = fs), SD (data).

**Q2. Philips I2S standard ki khaas baat?**
WS badalne ke 1 BCK baad data ka MSB aata hai; data MSB first. ESP32 mein `MSB_SHIFT = 1` se enable.

**Q3. BCK frequency kaise nikalte ho?**
f_BCK = fs × bits per slot × 2 channels. 16 kHz, 32-bit → 1.024 MHz.

**Q4. ESP32 mein kitne I2S controller hain aur farak kya hai?**
Do: I2S0 (`0x3FF4F000`) aur I2S1 (`0x3FF6D000`). Layout same, clock/DMA/FIFO alag. On-chip DAC/ADC aur PDM sirf I2S0 mein.

**Q5. Mic aur speaker alag controller pe kyun?**
Simultaneous RX + TX, independent sample rates, aur ek ke kaam se doosra block nahi hota.

**Q6. Register access mein `volatile` kyun?**
Hardware value khud badalta hai; compiler ko optimize/cache karne se rokna hai.

**Q7. Read-modify-write kyun, seedha likh kyun nahi dete?**
Ek register mein bahut saare fields hote hain (TX + RX + reserved). Seedha likhne se baaki fields bigad jaate hain.

**Q8. W1TS / W1TC ka fayda?**
Sirf jo bit 1 likha woh set/clear; baaki bits safe; atomic, RMW ki zaroorat nahi.

**Q9. Peripheral use karne se pehle DPORT mein kya karte ho?**
`PERIP_CLK_EN` mein clock ON (I2S0 bit 4, I2S1 bit 21), phir `PERIP_RST_EN` mein reset pulse taaki clean state.

**Q10. GPIO matrix kya hai?**
Andar ka switchboard jo kisi bhi peripheral signal ko (almost) kisi bhi GPIO pe route karta hai. Output: `FUNCn_OUT_SEL = signal`; input: `FUNCy_IN_SEL = pin`, `SIG_IN_SEL = 1`; IO_MUX mein `MCU_SEL = 2`, input ke liye `FUN_IE = 1`.

**Q11. I2S serial data ke liye Data_in15 aur Data_out23 kyun?**
TRM Table 22.1-1: I2S mode mein serial data in[15] aur out[23] pe hota hai; baaki lines LCD/camera parallel mode ke liye.

**Q12. 16 kHz ke liye clock values kaise nikali?**
f_BCK 1.024 MHz, M=8 → f_i2s 8.192 MHz; 160/8.192 = 19.53125 = 19 + 17/32 → N=19, b=17, a=32. Exact 16 000 Hz.

**Q13. Fractional divider ka nuksaan?**
Jitter. TRM high-quality audio ke liye APLL recommend karta hai.

**Q14. APLL values kaise choose ki?**
Formula f_out = 40M·(sdm2+sdm1/256+sdm0/65536+4)/(2(odiv+2)), numerator 350–500 MHz. Har odiv try karke sabse kam error: odiv 9, sdm2 5, sdm1 2, sdm0 222 → 16.384 MHz, error 0.09 Hz.

**Q15. Speech ke liye 16 kHz kyun?**
Nyquist se 8 kHz tak capture; speech ki zaroori info (formants, consonants) 8 kHz ke andar; models 16 kHz pe trained; kam data.

**Q16. INMP441 ke sample ko `>> 8` kyun aur `int32_t` kyun?**
24-bit data 32-bit slot ke upar hai; 8 shift se asli value. Signed cast se arithmetic shift, taaki negative value sahi rahe.

**Q17. TX mein sample ko `<< 16` kyun?**
16-bit sample ko 32-bit slot ke MSB side align karna, kyunki I2S MSB first bhejta hai.

**Q18. TAKE_DATA aur PUT_DATA flags kya hain?**
TAKE_DATA: RX FIFO almost full (threshold `RX_DATA_NUM`) → padho. PUT_DATA: TX FIFO almost empty → likho. WFULL: RX overflow warning.

**Q19. Abhi polling kyun aur production mein kya karoge?**
Polling sirf bring-up ke liye. ESP32 pe CPU FIFO access ka silicon issue hai (TRM Ch.3, errata 3.3/3.10/3.16/3.17), aur CPU busy rehta hai. Production mein DMA + interrupts.

**Q20. MAX98357A ko MCLK kyun nahi diya?**
Ise MCLK nahi chahiye; BCLK se andar clock bana leta hai. Mono hai, (L+R)/2 bajata hai, isliye L aur R mein same sample.

**Q21. Pins kaise choose kiye?**
Strapping (0, 2, 5, 12, 15), flash (6–11), input-only (34–39) aur RTC/analog pins avoid kiye. GPIO17 WROOM pe free, WROVER pe PSRAM.

---

## 17. Glossary

| Term | Matlab |
| --- | --- |
| **I2S** | Inter-IC Sound, digital audio serial bus |
| **BCK / BCLK / SCK** | Bit clock |
| **WS / LRCK / LRC** | Word select (left/right), frequency = fs |
| **SD / DIN / DOUT** | Serial data |
| **fs** | Sample rate (samples per second per channel) |
| **Slot** | Ek channel ka ek sample (jaise 32 bits) |
| **Frame** | Left slot + Right slot |
| **Philips standard** | I2S format: 1-BCK delay, MSB first |
| **MSB / LSB** | Most / Least significant bit |
| **Master / Slave** | Clock dene wala / lene wala |
| **TRM** | Technical Reference Manual (ESP32 ka register-level manual) |
| **Register** | Hardware ke andar ka 32-bit control/status location |
| **Offset** | Base address se doori |
| **Mask / Shift** | Field ke bits chunne / sahi jagah khiskane ke liye |
| **RMW** | Read-Modify-Write |
| **W1TS / W1TC** | Write-1-to-Set / Write-1-to-Clear registers |
| **DPORT** | ESP32 ka system register block (clock, reset, interrupt map) |
| **Clock gating** | Peripheral ka clock band/chalu karna |
| **GPIO matrix** | Peripheral signals ko pins pe route karne wala switchboard |
| **IO_MUX** | Har pin ka function selector |
| **Strapping pin** | Boot ke waqt jiski level se boot mode tay hota hai |
| **PLL_F160M** | ESP32 ka 160 MHz PLL clock |
| **APLL** | Audio PLL, fine-tune hone wala precise clock |
| **Fractional divider** | N + b/a jaisa non-integer divide |
| **Jitter** | Clock edges ka thoda aage-peeche hona |
| **Nyquist** | fs pe max fs/2 tak ki frequency record hoti hai |
| **FIFO** | First-In-First-Out buffer (yahan 32-bit × 64) |
| **Overflow** | FIFO bhar gaya, naya data gira |
| **Polling** | Loop mein baar-baar flag check karna |
| **ISR / Interrupt** | Hardware event pe apne aap chalne wala function |
| **DMA** | Direct Memory Access: CPU ke bina memory ↔ peripheral data transfer |
| **Two's complement** | Signed integer ka binary format |
| **Arithmetic shift** | Right shift jisme sign bit copy hota hai |
| **dBFS** | Full scale ke relative level (0 dBFS = max) |
| **INMP441** | I2S MEMS microphone (24-bit) |
| **MAX98357A** | I2S DAC + Class-D mono amplifier |
| **ASR** | Automatic Speech Recognition (speech → text) |
| **TTS** | Text-to-Speech |
| **VAD** | Voice Activity Detection |
| **TWDT** | Task Watchdog Timer (FreeRTOS/ESP-IDF) |
| **WROOM / WROVER** | ESP32 modules; WROVER mein PSRAM (GPIO16/17 use) |
