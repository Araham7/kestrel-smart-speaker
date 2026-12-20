# 03_audio_dsp: Audio DSP Layer

Smart speaker ka **Layer 3**. Mic ki "gandi" awaaz ko saaf karke Layer 4 (wake word / ASR) ko dena.

```mermaid
flowchart LR
    MIC["mic"] --> H1["HPF"] --> AEC["AEC"] --> NS["Noise Suppression +<br/>Residual-Echo Suppression"] --> AGC["AGC"] --> OUT(["saaf audio"])
    REF["ref (jo speaker ne bajaya)"] --> H2["HPF"] --> AEC
    NS --> VAD["VAD: koi bol raha hai? (har 16 ms)"]
```

Saara code **apna, plain C** hai: koi library nahi (na CMSIS, na esp-dsp, na FFTW), koi `malloc` nahi. Same code PC/NUC pe bhi chalta hai aur ESP32 pe bhi.

---

## Status (seedhi baat)

| Kya | Status |
| --- | --- |
| C library: FFT, HPF, AEC, NS, VAD, AGC, pipeline | ✅ Code done, `gcc -Wall -Wextra` 0 warnings |
| PC pe test (synthetic audio, sab numbers neeche) | ✅ Chalaya aur measure kiya |
| ESP32 firmware (`02_firmware_drivers/network/`) mein joda | ✅ ESP-IDF v5.2.2 se build pass, 0 warnings |
| **Asli mic/speaker ke saath test** | ❌ **Abhi nahi hua.** Synthetic test asli kamre jaisa nahi hota |
| ESP32 pe CPU time | ❓ Sirf andaza (Section 12). Firmware heartbeat mein `dsp_us` asli number dega |

---

## Table of Contents

1. [Ye layer kya karti hai](#1-ye-layer-kya-karti-hai)
2. [Folder structure](#2-folder-structure)
3. [Quick start](#3-quick-start)
4. [Basics jo pehle samajhne zaroori hain](#4-basics-jo-pehle-samajhne-zaroori-hain)
5. [Pipeline ka order aur kyun](#5-pipeline-ka-order-aur-kyun)
6. [HPF: High-Pass Filter](#6-hpf-high-pass-filter)
7. [AEC: Acoustic Echo Cancellation](#7-aec-acoustic-echo-cancellation)
8. [NS: Noise Suppression (+ Residual Echo Suppression)](#8-ns-noise-suppression--residual-echo-suppression)
9. [VAD: Voice Activity Detection](#9-vad-voice-activity-detection)
10. [AGC: Automatic Gain Control](#10-agc-automatic-gain-control)
11. [Testing: kaise test kiya aur results](#11-testing-kaise-test-kiya-aur-results)
12. [Speed aur memory](#12-speed-aur-memory)
13. [ESP32 firmware mein integration](#13-esp32-firmware-mein-integration)
14. [Tuning guide (parameters)](#14-tuning-guide-parameters)
15. [Testing ke dauraan mile bugs (seekhne layak)](#15-testing-ke-dauraan-mile-bugs-seekhne-layak)
16. [Limitations aur aage kya](#16-limitations-aur-aage-kya)
17. [Interview Q&A](#17-interview-qa)
18. [Glossary](#18-glossary)

---

## 1. Ye layer kya karti hai

Mic jo sunta hai, woh sirf aapki awaaz nahi hoti:

| Problem | Example | Kaunsa block theek karta hai |
| --- | --- | --- |
| DC offset, bahut neeche ki gunjan | mic ka offset, 50 Hz bijli ki hum, table ki vibration | **HPF** |
| Speaker ki apni awaaz wapas mic mein | gaana baj raha hai aur aap "Hey ___" bolte ho | **AEC** |
| Lagataar background shor | pankha, AC, fridge, traffic | **NS** |
| Koi bol raha hai ya nahi | ASR ko sirf bolne wale hisse bhejna | **VAD** |
| Awaaz kabhi bahut dheemi, kabhi bahut tez | door se bolna vs paas se chillana | **AGC** |

Agar ye nahi kiya, toh Layer 4 ka ASR shor ko bhi words samajhne ki koshish karega, speaker ki awaaz ko user ka command samjhega, aur dheemi awaaz miss karega.

**Kahan chalti hai:** Do jagah chal sakti hai:
- **ESP32 pe** (default, `network/` firmware mein): audio NUC ko jaane se pehle hi saaf ho jaata hai, aur VAD se sirf bolne wala hissa bhejna possible hai (bandwidth bachti hai). AEC ke liye ye zaroori bhi hai, kyunki speaker ka exact signal (`ref`) ESP32 ke paas hi hai.
- **NUC pe**: `tools/dsp_wav` se recorded WAV files process kar sakte ho. Ye testing aur tuning ke liye hai.

---

## 2. Folder structure

```
03_audio_dsp/
├── README.md
├── src/                     <- library (ESP32 aur PC dono ke liye same)
│   ├── dsp_config.h         sizes: 16 kHz, frame 256, FFT 512, AEC max taps/delay
│   ├── dsp_fft.c/.h         apna radix-2 FFT (512 point)
│   ├── dsp_hpf.c/.h         2nd-order Butterworth high-pass (biquad)
│   ├── dsp_aec.c/.h         echo canceller: two-path NLMS + Geigel + delay estimator
│   ├── dsp_ns.c/.h          noise suppressor: STFT + Wiener + residual echo + VAD feature
│   ├── dsp_vad.c/.h         VAD decision: smoothing, onset, hangover, echo-aware
│   ├── dsp_agc.c/.h         AGC: target level, attack/release, soft limiter
│   └── dsp_pipeline.c/.h    sab ko jodta hai: dsp_init() + dsp_process()
├── tools/
│   ├── dsp_wav.c            PC tool: WAV in -> pipeline -> WAV out (+ per-frame CSV)
│   ├── wav_io.h             chhota WAV reader/writer
│   └── Makefile
├── tests/
│   ├── make_signals.py      synthetic test audio banata hai (speech-like, noise, echo)
│   ├── evaluate.py          C tool chala ke sab numbers measure karta hai
│   ├── make_plots.py        README ki pictures
│   ├── run_tests.sh         upar ke sab ek saath
│   └── results/report.json  last run ke numbers
└── docs/                    ns_vad.png, aec.png, agc.png
```

ESP32 wali copy: `02_firmware_drivers/network/components/audio_dsp/` (same `src/` files + ESP-IDF `CMakeLists.txt`).

---

## 3. Quick start

**PC / NUC pe test (Linux, gcc, Python 3 + numpy + scipy + matplotlib):**
```bash
cd 03_audio_dsp/tests
./run_tests.sh                   # build + signals + evaluate + plots
```

**Apni recording pe chalana** (jaise `speaker_server.py` ki banayi WAV):
```bash
cd 03_audio_dsp/tools && make
./dsp_wav mic.wav clean.wav --csv log.csv                 # bina echo cancel ke
./dsp_wav mic.wav clean.wav ref.wav --auto-delay           # speaker ka signal bhi ho toh
./dsp_wav mic.wav clean.wav --no-agc --floor -12           # options, Section 14
```
Input: **16 kHz, 16-bit, mono** WAV.

**Code mein use karna:**
```c
#include "dsp_pipeline.h"
static dsp_t dsp;                       // static: ~36-60 KB, malloc nahi
dsp_cfg_t cfg; dsp_default_cfg(&cfg);
cfg.aec_delay = 557;                    // speaker->mic delay (calibrate karke)
dsp_init(&dsp, &cfg);
for (;;) {                              // har 16 ms
    int16_t mic[256], ref[256], out[256]; dsp_info_t info;
    /* mic aur ref bharo */
    dsp_process(&dsp, mic, ref, out, &info);     // ref = NULL bhi chalega
    if (info.vad) { /* koi bol raha hai */ }
}
```

---

## 4. Basics jo pehle samajhne zaroori hain

### Sample, frame, 16 ms

- 16 kHz = har second 16000 samples (Layer 2 README mein samjhaya: speech 8 kHz tak, Nyquist).
- **Frame = 256 samples = 16 ms.** Saari processing frame by frame hoti hai.
- 256 isliye kyunki Layer 2 ka mic DMA buffer bhi exactly 256 samples ka hai. Har DMA buffer seedha `dsp_process()` mein chala jaata hai, koi extra buffering nahi.

### dBFS

- **dBFS = decibels relative to Full Scale.** 0 dBFS = sabse tez possible signal (int16 ka 32767). Sab kuch iske neeche negative hota hai.
- −20 dBFS = full scale ka 1/10 amplitude. −60 dBFS = 1/1000.
- Har 6 dB = amplitude double/half. Har 10 dB = power 10 guna.

### FFT (Fast Fourier Transform)

Time-domain signal (samples) ko **frequencies** mein todta hai: "is 32 ms ke tukde mein 200 Hz kitna hai, 1000 Hz kitna hai...".
- 512-point FFT → 257 useful **bins**, har bin 16000 / 512 = **31.25 Hz** chauda.
- Bin k ki frequency = k × 31.25 Hz (bin 10 = 312 Hz, bin 128 = 4000 Hz).
- `dsp_fft.c` mein apna **radix-2 Cooley-Tukey** FFT hai:
  1. **Bit-reversal reorder**: index 1 (000000001) ↔ 256 (100000000), wagairah. Ye table init pe ek baar banti hai.
  2. **log2(512) = 9 stages** of butterflies: har stage mein `a + w·b` aur `a − w·b`.
  3. **Twiddle factors** `w = e^(−j2πk/N)` init pe ek baar `cosf/sinf` se.
  4. Inverse FFT = wahi code, twiddle ka conjugate, aur end mein 1/N.
- Cost: N/2 × log2 N = 256 × 9 = 2304 butterflies per FFT. Seedha DFT N² = 262144 operations hota, FFT ~100x tez.

### STFT aur overlap-add (NS isi pe chalta hai)

Ek FFT pura signal ek saath nahi, chhote tukde (window) leta hai. Problem: tukde ke kinaare pe signal achanak katta hai, aur processing ke baad joints pe "click" aate hain. Hal:

1. **512 samples ki window, har 256 samples aage khiskao** (50% overlap). Har sample do windows mein aata hai.
2. Har window ko **sqrt-Hann** curve se multiply karo (beech mein 1, kinaaron pe 0).
3. FFT → har bin ka gain → IFFT.
4. Phir se **sqrt-Hann** se multiply (synthesis window).
5. **Overlap-add:** pichli window ka second half + is window ka first half jodo = 256 output samples.

**sqrt-Hann hi kyun:** analysis × synthesis = sqrt-Hann² = **Hann**. 50% overlap pe Hann windows ka jod hamesha exactly **1** hota hai. Matlab agar gain = 1 ho, toh output = input (perfect reconstruction). Ye maine `--no-aec --no-ns --no-agc` mode mein check kiya: output = HPF(input) ka 256-sample delayed copy, max farak 0.00002 (sirf int16 rounding).

**Latency:** overlap-add ki wajah se **1 frame (16 ms)** ka delay aata hai. Voice assistant ke liye ye kuch nahi.

---

## 5. Pipeline ka order aur kyun

```mermaid
flowchart LR
    A["mic"] --> B["HPF"] --> C["AEC"] --> D["NS (+RES)"] --> E["VAD"] --> F["AGC"] --> G(["out"])
```

| Order | Kyun |
| --- | --- |
| **HPF sabse pehle** | DC offset AEC ke filter aur NS ke noise estimate dono ko bigaadta hai. Pehle hatao. Ref pe bhi same HPF lagta hai, taaki mic aur ref ek jaisa "dikhein" |
| **AEC, NS se pehle** | AEC ek **linear** filter hai, woh mic = near + (ref ka filtered version) maan ke chalta hai. NS non-linear gain lagata hai jo ye rishta tod deta. Isliye AEC ko "kaccha" mic chahiye |
| **NS, AEC ke baad** | AEC ke baad bachi hui echo (residual) ko bhi NS suppress karta hai (RES), AEC ke echo estimate ki madad se |
| **VAD, NS ke andar ke numbers se** | NS har bin ka SNR already nikaal raha hai. Wahi VAD ka feature hai, extra FFT nahi |
| **AGC sabse aakhir** | Agar AGC pehle hota, toh shor bhi badha deta aur AEC/NS ke liye levels badalte rehte. Aakhir mein sirf saaf speech ka level set hota hai |

Ek aur design point: **NS hamesha chalta hai**, chahe `ns_enable = 0` ho (tab gain = 1). Kyunki VAD ko uske numbers chahiye. Isliye output hamesha 1 frame delayed hota hai.

---

## 6. HPF: High-Pass Filter

**Kaam:** 100 Hz se neeche ki cheezein hatao: DC offset, 50 Hz bijli ki hum ka bada hissa, table/haath ki vibration. Insaan ki awaaz ka fundamental ~85 Hz se shuru hota hai, lekin intelligibility 300 Hz+ mein hoti hai. 100 Hz cut se speech pe asar nahi padta.

**Filter:** 2nd-order **Butterworth** high-pass, **biquad** (2 zeros + 2 poles) form mein:

```
y[n] = b0·x[n] + b1·x[n−1] + b2·x[n−2] − a1·y[n−1] − a2·y[n−2]
```

Coefficients (`dsp_hpf_init`, bilinear transform, "Audio EQ Cookbook" formulas):
```
w0 = 2π·fc/fs,  α = sin(w0)/(2Q),  Q = 1/√2 (Butterworth = sabse flat passband)
b0 = (1+cos w0)/2,  b1 = −(1+cos w0),  b2 = (1+cos w0)/2
a0 = 1+α,  a1 = −2cos w0,  a2 = 1−α      (sab ko a0 se divide)
```

- **Butterworth kyun:** passband mein koi ripple nahi, toh speech ka tone nahi badalta.
- **2nd order:** −12 dB/octave. 50 Hz (100 Hz se 1 octave neeche) pe ~−12 dB, DC pe −∞.
- **IIR kyun, FIR kyun nahi:** itna neeche (100 Hz) ka cut FIR se karne mein hazaaron taps lagte. Biquad sirf 5 multiply per sample.

**Result (test):**

| | Input | Output |
| --- | --- | --- |
| DC offset | 0.00976 (≈ −40 dBFS) | 0.0000002 (practically 0) |
| 50 Hz hum | −43.5 dB | −55.8 dB (**−12.3 dB**, theory se match) |

**Anti-denormal:** `if (fabsf(y) < 1e-20f) y = 0;`. Iski kahani Section 15 mein hai (isne code 20x tez kiya).

---

## 7. AEC: Acoustic Echo Cancellation

### Problem

Speaker gaana bajata hai → awaaz kamre ki deewaron se takra ke mic tak aati hai → mic mein **aapki awaaz + speaker ki echo**. Agar ye ASR ko gaya, toh speaker apni hi awaaz ko command samjhega. Aur gaane ke beech "Hey ___" (**barge-in**) kabhi pakda nahi jaayega.

**Fayda:** humein exactly pata hai speaker ne kya bajaya (`ref`). Echo bas us `ref` ka "kamre se guzra hua" version hai:

```
echo[n] = Σ h[k] · ref[n − D − k]      (h = room impulse response, D = delay)
mic[n]  = near[n] + echo[n] + noise[n]
```

Agar hum `h` ko seekh lein, toh `echo` ka estimate `y` bana ke ghata sakte hain: **e = mic − y**.

### Adaptive filter: NLMS

`h` pehle se pata nahi, aur kamre mein koi chale toh badal bhi jaata hai. Isliye filter `w` khud seekhta hai (**adaptive FIR**):

```
y[n] = Σ_{k=0}^{L−1} w[k] · x[n−k]              (echo estimate)
e[n] = d[n] − y[n]                              (d = mic)
w[k] ← w[k] + μ · e[n] · x[n−k] / (‖x‖² + ε)    (NLMS update)
```

- **LMS** ka idea: error ko chhota karne ki disha mein `w` ko thoda khiskao (gradient descent on e²).
- **N = Normalized:** `‖x‖²` (window ki energy) se divide. Isse step size ref ki loudness pe depend nahi karta. Zor se gaana ho ya dheema, convergence same.
- **μ (mu) = step size:** 0 < μ < 2 stable. Bada μ = tez seekhna lekin zyada shor. Default **0.5**.
- **L (taps) = 512** = 32 ms ka echo tail. Chhote kamre/box ke liye kaafi. Har tap = ek delay pe echo ki strength.
- **ε (regularisation):** `REG_POWER × L`, ~(−40 dBFS)² per tap. Iski zaroorat ki kahani Section 15 mein (ye na hone pe filter phat gaya tha).

**Doubled ring buffer trick:** `x[]` ko size 2L ka rakha, aur har naya sample **do jagah** likha: `x[pos]` aur `x[pos+L]`. Isse `x[pos … pos+L−1]` hamesha ek continuous array hai (newest first), aur dot product loop mein `% L` (modulo) nahi lagta. Tez aur simple.

**Running energy:** `‖x‖²` har sample pe dobara nahi jodte. `+ naya² − purana²` karte hain. Float mein dheere-dheere galti jamti hai, isliye har 64 frames pe ek baar poora dobara jod lete hain.

### Bulk delay (D)

Speaker se mic tak echo aane mein **delay** hota hai: DMA buffers + hawa mein safar (1 m ≈ 3 ms) + mic buffer. Ye 30–250 ms ho sakta hai. 512 taps sirf 32 ms cover karte hain. Isliye pehle ref ko **D samples delay** karo (`dline` ring), phir filter.

**D kaise pata karein:** `dsp_aec_estimate_delay()`: mic aur ref ka **normalised cross-correlation**. Har lag pe `Σ mic[i]·ref[i−lag] / √(Σmic²·Σref²)`, jahan sabse bada ho wahi delay. Phir `D = lag − taps/4`: filter ko peak se thoda **pehle** shuru karte hain, taaki peak window ke andar aaye (galat estimate pe bhi).

Test: asli delay **640** samples, estimate **685** (room response ka "centre" peak se thoda baad hota hai). Margin 128 ki wajah se 557 se window shuru hui aur 640 andar aaya.

### Double talk aur two-path filter

**Double talk** = speaker bhi baj raha hai **aur** user bhi bol raha hai. Problem: NLMS ko nahi pata ki `e` mein user ki awaaz hai, woh use bhi "echo ki galti" samajh ke `w` ko bigaad deta hai (**divergence**). Phir echo cancel hona band, ya ulta user ki awaaz kharab.

Do layers of protection:

**1. Geigel detector** (classic, telephone wala): agar `|mic| > 0.5 × (ref ka recent peak)`, toh near-end bol raha hai → 30 ms tak background ka step 1/4 kar do. Simple, lekin threshold maanta hai ki echo ref se 6 dB neeche hai, jo har kamre mein sach nahi.

**2. Two-path (foreground/background)**, asli protection:
- **Background filter `wb`:** hamesha seekhta hai (tez, double talk mein bigad bhi sakta hai).
- **Foreground filter `wf`:** **output isi se banta hai**, aur ye khud nahi seekhta.
- Har frame ke end pe compare karo:
  - `Eb < 0.7 × Ef` aur `Eb < Ed` (background clearly behtar) → **copy wb → wf**
  - `Eb > 2 × Ed` (background ne halat badtar kar di = diverged) → **wb = wf** (wapas achhe pe)
  - `Ef > 4 × Ed` (foreground hi bigad gaya, safety) → **dono reset**

Double talk mein background bigadta hai, lekin uska error badhta hai, toh copy nahi hota. Foreground apna last achha model rakhta hai. Ye wahi idea hai jo bade AEC (jaise Speex) mein use hota hai.

Cost: 2 dot products + 1 update = **3L multiply-add per sample**.

### ERLE (Echo Return Loss Enhancement)

AEC kitni echo hata raha hai: `ERLE = 10·log10(mic power / output power)` jab sirf speaker baj raha ho. 20 dB = echo 100 guna kam. Code mein smoothed estimate (`pd/pe`) hai, jo RES aur logs mein jaata hai.

### Results (synthetic room: 40 ms delay, 25 ms tail, echo −6 dB)

| Metric | Value | Matlab |
| --- | --- | --- |
| Delay estimate | 685 (asli 640) | margin ke saath sahi window |
| **ERLE, sirf AEC** | **21.8 dB** | echo ~150 guna kam |
| **ERLE, AEC + residual echo suppression** | **27.9 dB** | |
| 20 dB tak pahunchne ka time | 2.5 s | NLMS speech pe dheere seekhta hai (neeche) |
| Double talk: near-end SNR (near vs echo) | −5.9 dB → **+2.0 dB** | echo kam, user ki awaaz upar |
| Double talk: near-end level change | **−0.2 dB** | user ki awaaz kharab nahi hui |

![AEC](docs/aec.png)

Graph mein dikhta hai: 0–6 s echo dabti gayi. 6 s pe double talk aaya, ERLE estimate gira (estimator user ki awaaz ko "bachi echo" samajh leta hai), lekin output (beech wala plot) mein user ki awaaz saaf hai.

**Limitation:** NLMS rangeen (coloured) signals pe dheere converge karta hai, aur speech bahut rangeen hai (formants). Isliye 2.5 s laga. Behtar algorithms (frequency-domain MDF, affine projection) tez hote hain, lekin complex. Ye aage ka improvement hai.

---

## 8. NS: Noise Suppression (+ Residual Echo Suppression)

### Idea

Har frequency bin mein dekho: "isme kitna signal hai aur kitna shor?" Jahan shor zyada, wahan us bin ko dabao; jahan speech zyada, chhod do. Isliye pankhe jaisa lagataar shor (har frequency mein thoda) dab jaata hai, aur speech (kuch frequencies mein tez) bach jaati hai.

### Steps (`dsp_ns_run`)

1. **STFT** (Section 4): 512-window, FFT, har bin ki power `P[k] = |X[k]|²`.
2. **Smoothed power** `S[k] = 0.7·S + 0.3·P` (ek frame ka random jhatka na pakde).
3. **Noise estimate `N[k]`:**
   - Pehle **12 frames (~190 ms)**: maan lo sirf shor hai, average karo. (Device boot pe chup rehta hai, theek assumption.)
   - Baad mein **sirf pakke noise frames** mein update: VAD ne pichhle frame ko speech nahi kaha **aur** LLR < 0.2. `N = 0.95N + 0.05S`.
   - Speech ke dauraan `N` sirf dheere badh sakta hai (×1.003 per frame), taaki shor badal jaaye toh bhi pakda jaaye.
   - Agar kabhi `S < N` → turant `N = S` (minimum tracking: shor kam hua toh fauran maano).
4. **SNR:** `γ = P / N` (a-posteriori SNR, "abhi kitna upar hai").
5. **A-priori SNR (decision-directed, Ephraim & Malah 1984):**
   ```
   ξ = 0.98 · G_prev² · P_prev / N  +  0.02 · max(γ − 1, 0)
   ```
   Pichhle frame ke saaf signal ka andaza (98%) + abhi ka naya andaza (2%). Ye **smoothing** NS ki sabse badi problem **"musical noise"** ko rokti hai (random bins ka on-off hona, jo "tirr-tirr" seeti jaisa sunai deta hai).
6. **Wiener gain:** `G = ξ / (1 + ξ)`. ξ bada (speech) → G ≈ 1; ξ chhota (shor) → G ≈ 0.
7. **Gain floor:** `G ≥ −18 dB` (0.126). Shor ko poora zero nahi karte. Bilkul sannata aur beech mein speech zyada ajeeb (aur musical) lagta hai, aur ASR ke liye thoda natural background behtar hai.
8. Gain lagao (positive aur mirror negative frequencies dono pe), **IFFT**, synthesis window, overlap-add.

**Spectral subtraction vs Wiener:** spectral subtraction `|X|² − N` karta hai, jo negative aata hai toh clip karna padta hai (musical noise ka bada source). Wiener gain ek smooth ratio hai, hamesha 0 aur 1 ke beech.

### Residual Echo Suppression (RES)

AEC ke baad bhi thodi echo bachti hai (Section 7: ~22 dB hi gayi). NS isko bhi "shor" maan ke dabata hai:
```
N_effective[k] = N[k] + leak · |Y[k]|²        (Y = AEC ka echo estimate, uska FFT)
leak = res_overest / ERLE   (default 8 / ERLE, kam se kam 0.02, zyada se zyada 1)
```
Matlab: "jitni echo AEC ne predict ki, uska ERLE-wala hissa bacha hoga. Use 8 guna over-estimate karo, kyunki NLMS ka residual har frequency pe barabar nahi hota." Isse ERLE 21.8 → **27.9 dB** hua.

### Results (speech + pink "fan" noise + 50 Hz hum + DC, SNR ~4 dB)

| Metric | Value |
| --- | --- |
| SNR input (speech frames) | 4.4 dB |
| **SNR output** | **15.2 dB (+10.8 dB)** |
| Pauses mein shor kitna kam hua | **17.9 dB** |
| Speech kitni kam hui (side-effect) | **0.9 dB** (bahut kam) |

![NS + VAD](docs/ns_vad.png)

Upar ke do spectrograms mein dikhta hai: pura background (laal-gulabi) gehra baingani ho gaya, aur speech ki horizontal lines (harmonics) bachi rahi.

**SNR kaise measure kiya ("shadow processing"):** NS non-linear hai, toh output mein speech aur shor alag nahi kar sakte. Isliye test tool (`--shadow`) **saaf speech** aur **sirf shor** ko alag-alag **usi frame ke usi gain** se guzaarta hai jo noisy mic pe laga. Phir dono ki power ka ratio = exact output SNR. Ye standard research tareeka hai.

---

## 9. VAD: Voice Activity Detection

**Kaam:** har 16 ms bolna: "speech hai ya nahi". Iska use:
- NS ka noise estimate sirf non-speech pe update (Section 8).
- AGC sirf speech pe seekhe (Section 10).
- Firmware sirf speech wale hisse NUC ko bhej sake (`micmode vad`), aur har mic packet pe speech flag (`flags bit0`).
- Aage: ASR ko utterance ka start/end batana.

### Feature: Sohn ka Likelihood Ratio (1999)

Har bin pe statistically poochte hain: "ye power **shor + speech** se zyada match karti hai ya **sirf shor** se?" Gaussian model se nikla formula:
```
Λ_k = γ_k · ξ_k / (1 + ξ_k) − ln(1 + ξ_k)
LLR = mean of Λ_k over 312–4000 Hz bins   (speech ki main band)
```
γ aur ξ NS pehle hi nikaal raha hai, toh VAD lagbhag free hai. Ye simple "energy > threshold" se kaafi behtar hai, kyunki ye har bin ko uske apne noise level ke against dekhta hai.

### Decision logic (`dsp_vad_update`)

1. **Smoothing:** `llr_s = 0.5·llr_s + 0.5·LLR`. 16 ms ka akela jhatka (click) speech nahi banta.
2. **Threshold:** `llr_s > 0.5` → "speech-like frame".
3. **Onset:** lagataar **2 frames** (32 ms) speech-like ho, tabhi speech shuru.
4. **Hangover:** speech band hone ke baad **15 frames (240 ms)** tak "speech" hi bolo. Words ke beech ke chhote pause aur words ke end (jo dheemi hoti hain) na katein.
5. **Energy gate:** −65 dBFS se neeche kabhi speech nahi.
6. **Echo-aware threshold:** jab speaker baj raha hai (`far_active`), threshold **40** (bahut sakht). Kyunki AEC ke baad bachi echo bhi thodi speech jaisi dikhti hai. Test mein ye trade-off nikla:

| Far-end threshold | Echo pe galat "speech" | Double talk mein user detect |
| --- | --- | --- |
| 0.5 (normal) | 100% | 100% |
| 20 | 36% | 98% |
| **40 (chuna)** | **23%** (hangover ke saath full run mein 14%) | **87%** |
| 80 | 7% | 78% |

### Results

| Test | Speech pakdi | Galat alarm |
| --- | --- | --- |
| Noisy speech (SNR 4 dB) | **93%** | **19%** (2 frame pehle / 15 frame baad ki chhoot ke saath) |
| Sirf speaker ki echo, bina AEC | — | 100% |
| Sirf speaker ki echo, AEC ke saath | — | **14%** |

Honest baat: 19% false alarm 4 dB SNR pe theek hai lekin perfect nahi. Asli wake word engine (Layer 4) apna decision lega. Ye VAD uske liye "gate" hai, final judge nahi.

---

## 10. AGC: Automatic Gain Control

**Kaam:** user door se dheere bole ya paas se zor se, ASR ko lagbhag ek jaisa level mile (target **−20 dBFS**).

### Logic (`dsp_agc_run`)

1. **Sirf speech pe seekho** (VAD = 1) **aur speaker band ho**. Shor pe seekhega toh pankhe ko bhi +24 dB kar dega; speaker bajte waqt seekhega toh bachi echo badha dega.
2. Speech level smoothed: `level = 0.8·level + 0.2·frame_level` (~80 ms).
3. Chahiye gain: `want = target − level`, limits **−10 dB … +24 dB**.
4. **Attack/release** (kitni tez badle):
   - Gain **kam** karna: **3 dB per frame** (tez), achanak zor ki awaaz turant dabe.
   - Gain **badhana**: **0.25 dB per frame** (~16 dB/s, dheere), taaki chhote pause pe gain upar-neeche na kudhe ("pumping").
5. **Ramp:** frame ke andar gain purane se naye tak **linearly** badhta hai. Ek jhatke mein badla toh "zipper" (chhoti clicks) sunai deti hai.
6. **Soft limiter:** −0.9 dBFS se upar `tanh` curve se dheere-dheere ruko. Hard clip ki tarah "kadak" distortion nahi.
7. Speech nahi hai → **gain hold** (na badhao, na ghatao).

### Results (dheema talker −45 dBFS, phir tez talker −14 dBFS)

| | Input | Output |
| --- | --- | --- |
| Dheema talker | −44.7 dBFS | **−21.1 dBFS** |
| Tez talker | −13.6 dBFS | **−16.0 dBFS** |
| **Farak** | **31.1 dB** | **5.1 dB** |
| Peak | | 0.99997 (clip nahi hua, limiter ne pakda) |

![AGC](docs/agc.png)

5 dB ka bacha farak isliye hai ki tez talker pe gain −10 dB limit tak hi gir sakta hai, aur 6 s ke baad gain ko neeche aane mein kuch frames lagte hain (graph mein gain ka drop dikhta hai).

---

## 11. Testing: kaise test kiya aur results

### Synthetic signals kyun

Asli recording mein pata hi nahi hota ki "saaf speech" kya thi, ya shor exactly kitna tha. Synthetic mein **har hissa alag pata hai**, toh har block ka asar exactly naap sakte hain. `make_signals.py`:

- **Speech-like signal:** syllables: badalte pitch ke harmonics (intonation), 3 formant resonators (vowels a/i/o/e jaise), aur kabhi-kabhi "s/sh" jaisa noise burst. Words mein 2–4 syllables, words ke beech pause. Sunne mein bakwaas hai, lekin spectrum, rhythm aur on/off speech jaisa hai.
- **Fan noise:** pink noise (Paul Kellet filter) + 50 Hz hum + DC offset.
- **Room echo:** far-end voice (alag pitch) × room impulse response (40 ms delay, 25 ms exponential tail, −6 dB) + halka background shor.

| Test | Kya hai | Kya measure kiya |
| --- | --- | --- |
| `noise_*` | speech + fan + hum + DC, 12 s, SNR ~4 dB | HPF (DC/hum), NS (SNR, shor kami, speech nuksaan), VAD |
| `echo_*` | 0–6 s sirf echo, 6–9 s double talk, 9–12 s sirf user | delay estimate, ERLE, convergence, double talk, VAD on echo |
| `level_*` | 0–6 s −44 dBFS talker, 6–12 s −12 dBFS talker | AGC output levels |

### Sab results ek jagah (`tests/results/report.json`)

| Block | Metric | Result |
| --- | --- | --- |
| HPF | DC | 0.0098 → 0.0000002 |
| HPF | 50 Hz hum | −12.3 dB |
| NS | SNR (speech frames) | 4.4 → **15.2 dB** (+10.8) |
| NS | Pauses mein shor kami | **17.9 dB** |
| NS | Speech nuksaan | 0.9 dB |
| VAD | Speech pakdi / false alarm (noisy) | **93% / 19%** |
| AEC | ERLE (AEC / + RES) | **21.8 / 27.9 dB** |
| AEC | 20 dB tak time | 2.5 s |
| AEC | Double talk: near SNR / near level | −5.9 → +2.0 dB / −0.2 dB |
| VAD | Echo pe false alarm (bina / saath AEC) | 100% → **14%** |
| AGC | Level farak (input → output) | 31.1 → **5.1 dB** |
| Speed (PC, `-O2`) | Full pipeline, 512 taps | 179 µs per 16 ms frame (**90x real time**) |

**Yaad rakhna:** ye synthetic audio ke numbers hain. Asli kamre mein: echo path non-linear hota hai (sasta speaker distort karta hai), shor badalta rehta hai, aur asli speech alag hai. Numbers neeche ya upar jaa sakte hain. Asli test ke liye `speaker_server.py` se apni recording lo aur `dsp_wav` pe chalao.

---

## 12. Speed aur memory

### Speed

| Setup | Time per 16 ms frame |
| --- | --- |
| PC `-O2`, sirf HPF+NS+VAD+AGC | ~19 µs |
| PC `-O2`, + AEC 512 taps | ~179 µs |
| PC `-O3 -ffast-math -march=native` | ~60 µs |

AEC sabse mehenga hai: **3 × 512 = 1536 multiply-add per sample** × 256 = ~393k per frame.

**ESP32 andaza (measure nahi kiya):** ESP32 ka FPU single-precision multiply-add karta hai, 240 MHz pe. Loads ke saath ~3–4 cycles per MAC maano → ~1.2–1.6M cycles = **~5–7 ms per 16 ms frame** = core 1 ka ~30–45%. Isliye firmware mein:
- DSP **core 1** pe chalta hai (Wi-Fi core 0 pe).
- CPU **240 MHz** (`sdkconfig.defaults`).
- Heartbeat mein `dsp_us` = har frame ka asli time. Board pe yahi dekhna. Zyada aaye (>12 ms), toh `DSP_AEC_TAPS_FW` 256 kar do (aadha cost).

### Memory (`sizeof`, koi malloc nahi)

| Config | `dsp_t` | Kahan |
| --- | --- | --- |
| PC default (1024 taps, 4096 bulk delay) | 60.7 KB | AEC 33.9 KB + NS 23.6 KB |
| ESP32 firmware (512 taps, bulk delay ring_buffer mein) | **36.1 KB** | AEC 9.3 KB + NS 23.6 KB |

NS ka bada hissa: FFT twiddles (2 KB) + window (2 KB) + 2 complex work buffers (8 KB) + 4 spectrum arrays (4 KB) + STFT buffers.

---

## 13. ESP32 firmware mein integration

File: `02_firmware_drivers/network/main/audio.c`. Library ki copy: `network/components/audio_dsp/`.

### Data flow

```mermaid
flowchart LR
    subgraph C0["spk_task (core 0)"]
        N["network / beep / chirp"] --> V["volume"] --> DB["DMA buffer"]
        V --> RR["ref_ring[8192] (int16, har bajaya sample)"]
    end
    subgraph C1["mic_task (core 1)"]
        MB["mic DMA buffer (256)"] --> CV["24 → 16 bit"] --> DSP["dsp_process()"]
    end
    RR -->|"256 samples"| DSP
    DSP --> OUT["g_mic_sb → NUC"]
    DSP --> ST["g_dsp_status (VAD, ERLE, ...)"]
```

### Echo reference ko align karna (sabse tricky hissa)

AEC ko chahiye ki `ref` ka sample n aur mic ka sample n ka rishta **hamesha same** rahe. Problem: speaker task DMA buffers ko pehle se bhar deta hai (8 buffers aage), aur kab kitne aage hai, ye badalta rehta hai.

**Hal: samples ginno, time nahi.** `ref_ring` "speaker sample number" se index hota hai (`ref_w` = ab tak bajaye samples). Mic task apna counter (`ref_r`) har frame 256 badhata hai. Mic (I2S0, PLL_F160M) aur speaker (I2S1, APLL) dono **same 40 MHz crystal** se chalte hain, toh dono counter exactly same speed se badhte hain. Ek baar jo farak set hua, woh hamesha same rehta hai.

1. Start pe: `ref_r = ref_w − 2000` (writer se 2000 samples peeche padho, taaki jo padh rahe ho woh likha ja chuka ho).
2. **Boot chirp calibration:** 250 ms ka **chirp** (300 Hz → 4 kHz sweep) bajao, 0.6 s mic + ref record karo, cross-correlate karo → echo ka delay.
3. `ref_r` ko utna aur peeche khiskao (minus margin). Ab **`ref_ring` hi bulk delay line hai** (int16, 16 KB), aur DSP ki apni float delay line ki zaroorat nahi (16 KB bache).

**Beep ki jagah chirp kyun:** 1 kHz ka beep har 16 samples pe khud ko repeat karta hai, toh cross-correlation mein har 16 samples pe ek jaisa peak aata. Chirp ki frequency lagataar badalti hai, toh **ek hi sharp peak** aata hai. Bonus: chirp "main zinda hoon" wali boot awaaz bhi hai.

**Correlation RAM bachake:** int16 arrays pe seedha (float copy nahi, 76 KB bache), aur shifted window ki energy incrementally update hoti hai (har lag pe dobara nahi jodte). ~34M multiply-add, boot pe ek baar.

**Kab AEC band rehta hai:**
- Calibration se pehle (`aec_delay = -1`).
- Speaker rate 16 kHz nahi hai (44.1/48 kHz music): mic 16 kHz pe hai, sample-by-sample match nahi. Tab `ref = NULL` (resampler aage ka kaam hai).
- Ref ring ka rishta toota (re-anchor) → `aec_delay = -1` aur log mein "recalibrate".

### Naye commands (`speaker_server.py`)

| Command | Kaam |
| --- | --- |
| `dsp aec off` / `dsp ns on` / `dsp agc off` | ek block on/off (A/B sun ke compare) |
| `calibrate` | chirp bajao + delay dobara naapo (speaker ki jagah badli ho toh) |
| `micmode vad` | sirf speech frames NUC ko bhejo (bandwidth bachao) |
| `micmode all` | sab bhejo (default) |
| `vad on` | server pe ">>> speech / ... silence" print |

Heartbeat mein naya `"dsp"` object: `vad, aec, ns, agc, aec_delay, erle_db, agc_db, noise_dbfs, far_active, dsp_us, vad_only`. Mic packet ke header ka `flags` bit0 = VAD speech.

Build: ESP-IDF v5.2.2, 0 warnings, firmware 933 KB, static DRAM 133 KB (73%).

---

## 14. Tuning guide (parameters)

`dsp_cfg_t` (`dsp_default_cfg()` ke defaults):

| Parameter | Default | Badhane pe | Ghatane pe |
| --- | --- | --- | --- |
| `hpf_hz` | 100 | zyada rumble kate, awaaz patli | zyada bass/hum aaye |
| `aec_taps` | 512 | lamba echo (bada kamra) pakde, CPU zyada | CPU kam, chhota kamra hi |
| `aec_delay` | 0 | — | — (calibrate se aata hai) |
| `aec_mu` | 0.5 | tez seekhe, shor zyada | dheere seekhe, smooth |
| `res_overest` | 8 | echo aur dabe, double talk mein user bhi thoda | echo zyada bache |
| `ns_floor_db` | −18 | (jaise −12) kam suppression, natural | (jaise −25) zyada suppression, musical noise ka risk |
| `agc_target_dbfs` | −20 | tez output | dheema output |
| `agc_max_gain_db` | 24 | bahut door ka talker bhi | shor kam badhe |

VAD (`dsp_vad_init`): `threshold` 0.5, `threshold_far` 40, `onset_frames` 2, `hang_frames` 15, `min_dbfs` −65.

`dsp_wav` options: `--delay N`, `--auto-delay`, `--taps N`, `--no-aec`, `--no-ns`, `--no-agc`, `--floor DB`, `--res X`, `--csv FILE`, `--bench`, `--shadow CLEAN NOISE`.

**CSV columns:** `frame, t, vad, llr, in_dbfs, out_dbfs, noise_dbfs, agc_db, erle_db, dt`. Excel/Python mein plot karke tuning karo.

---

## 15. Testing ke dauraan mile bugs (seekhne layak)

Ye galtiyan test ne pakdi. Interview mein bataane layak hain, kyunki ye asli DSP engineering ke problems hain.

**1. AEC filter "phat gaya" (regularisation).** Two-path ka pehla version: double talk mein output (−5.9 dBFS) mic (−22.8 dBFS) se **~17 dB zyada tez** ho gaya. Wajah: far-end ke chhote pause mein `‖x‖²` bahut chhota tha, lekin near-end bol raha tha → `μ·e/‖x‖²` = **bahut bada step** → coefficients phat gaye. Hal: `ε = (−40 dBFS)² × L` jod diya, aur "far end active" ka threshold −60 dBFS. **Lesson:** NLMS mein ε sirf "divide by zero" se bachne ke liye nahi, chhote input pe step size control karne ke liye hai.

**2. Sirf Geigel pe bharosa nahi kar sakte.** Geigel threshold (0.5) maanta hai ki echo ref se kam se kam 6 dB neeche hai. Hamare test room mein echo exactly −6 dB tha, toh detector boundary pe tha aur double talk miss ho sakta tha. Hal: **two-path** filter (Section 7), jo kisi threshold pe depend nahi karta. Final result: double talk mein user ki awaaz sirf **−0.2 dB** badli.

**3. Delay estimate filter window se bahar.** Estimate 685, asli 640. Pehle margin sirf 32 tha → window 653 se shuru → asli peak 640 bahar. Final code pe dono chala ke dekha: bulk delay 653 → ERLE **10.7 dB**, 557 (margin `taps/4` = 128) → **21.8 dB**. Sirf margin se 11 dB ka farak.

**4. Denormal floats: code 20x slow.** `-O2` pe 3.8 ms per frame, `-ffast-math` pe 60 µs. Itna farak ajeeb tha. Wajah: far-end 9 s pe band hua → ref zero → HPF ka IIR state exponentially ghatte-ghatte **1e-38 se neeche** ("subnormal" floats) → CPU inhe microcode mein slow path se handle karta hai. Hal: `|y| < 1e-20 → 0`. 3.8 ms → **0.18 ms**. **Lesson:** IIR filters + silence = denormals, har audio DSP engineer ka classic bug.

**5. Measurement bugs bhi hote hain.** AEC test mein output 256 samples (1 frame) delayed tha (NS hamesha chalta hai), aur comparison mein HPF ka phase shift ignore tha. Dono theek karne ke baad near-end ka asli number dikha. **Lesson:** metric pe bharosa karne se pehle use verify karo.

**6. VAD speaker ki echo pe 100% trigger.** Residual echo speech jaisi dikhti hai. Hal: echo-aware threshold + residual echo suppression (14%).

---

## 16. Limitations aur aage kya

**Abhi ki limitations:**
- Asli hardware pe test nahi hua (sabse bada).
- Sirf synthetic signals pe tuning hui.
- AEC 16 kHz speaker pe hi. 44.1/48 kHz music ke liye ref ko 16 kHz pe resample karna padega.
- NLMS dheere converge karta hai (2.5 s). Frequency-domain AEC (MDF/PBFDAF) tez hoga.
- Sasta speaker distort karta hai (non-linear echo). Linear AEC woh hissa nahi hata sakta. Isliye RES ko aur strong karna pad sakta hai.
- Ek mic hai, toh **beamforming nahi** (doosra INMP441 laga ke possible: same I2S0, L/R pin ek GND pe, doosra 3V3 pe).
- VAD ka false alarm 19% (4 dB SNR pe). ML-based VAD (jaise Silero) NUC pe behtar hoga.

**Aage (Layer 4):** saaf 16 kHz audio + VAD flag ab NUC pe aa rahe hain. Next: wake word, phir Whisper se ASR (VAD ke start/end se utterance kaat ke).

---

## 17. Interview Q&A

**Q: Audio DSP pipeline mein kaunse blocks aur kis order mein?**
A: HPF → AEC → NS (+residual echo suppression) → VAD → AGC. HPF DC hatata hai jo baaki sab ko bigaadta. AEC linear hai, isliye non-linear NS se pehle. AGC aakhir mein, taaki shor ya echo ko amplify na kare.

**Q: Echo cancellation kaise kaam karta hai?**
A: Speaker ka signal pata hai. Echo = uska room impulse response ke saath convolution. Adaptive FIR (NLMS) us response ko seekhta hai, echo ka estimate banata hai, aur mic se ghata deta hai.

**Q: LMS aur NLMS mein farak?**
A: LMS ka step size input power pe depend karta hai (zor ka signal = bada step, instability). NLMS step ko input energy se normalize karta hai, toh convergence loudness se independent hai. 0 < μ < 2 stable.

**Q: NLMS mein ε (regularisation) kyun?**
A: Input energy chhoti ho toh division se bahut bada step banta hai. Mere test mein isi se filter diverge hua tha. ε ek minimum energy maan leta hai.

**Q: Double talk kya hai aur kaise handle kiya?**
A: Speaker aur user dono ek saath. Adaptive filter user ki awaaz se bhi seekh ke bigad jaata hai. Maine two-path filter use kiya: background hamesha seekhta hai, foreground (output) ko copy tabhi milti hai jab background frame bhar behtar saabit ho. Saath mein Geigel detector.

**Q: ERLE kya hai?**
A: Echo Return Loss Enhancement: mic power / output power, jab sirf echo ho. AEC kitni echo hatata hai. Mera test: 21.8 dB AEC se, 27.9 dB residual suppression ke saath.

**Q: Bulk delay kyun aur kaise nikaala?**
A: Speaker se mic tak 30–250 ms ka delay (buffers + hawa). Filter taps ko us delay pe barbaad nahi karte. Cross-correlation se delay nikaala, boot pe chirp bajake. Chirp isliye kyunki pure tone periodic hai aur correlation mein kai peaks deta.

**Q: Noise suppression ka algorithm?**
A: STFT (512 FFT, 50% overlap, sqrt-Hann), har bin ka noise estimate (non-speech frames mein update + minimum tracking), decision-directed a-priori SNR (Ephraim-Malah), Wiener gain ξ/(1+ξ), −18 dB floor, overlap-add.

**Q: Musical noise kya hai aur kaise roka?**
A: Random bins ka on-off hona, jo seeti jaisa sunai deta hai. Decision-directed SNR (98% pichhle frame se smoothing) aur gain floor se roka.

**Q: sqrt-Hann window hi kyun?**
A: Analysis aur synthesis dono pe lagti hai, toh total Hann ho jaata hai. 50% overlap pe Hann ka jod exactly 1 hai, isliye gain 1 pe perfect reconstruction.

**Q: VAD kaise banaya?**
A: Sohn ka statistical likelihood ratio, per bin, NS ke SNRs se, 312–4000 Hz pe average. Phir smoothing, 2-frame onset, 240 ms hangover, energy gate, aur speaker bajte waqt sakht threshold.

**Q: Hangover kyun?**
A: Words ke end dheeme hote hain aur words ke beech chhote pause hote hain. Bina hangover ke VAD speech ke tukde kar deta.

**Q: AGC mein attack aur release alag kyun?**
A: Achanak tez awaaz turant dabni chahiye (tez attack, 3 dB/frame). Gain badhana dheere (0.25 dB/frame), warna chhote pause pe gain kudta hai ("pumping").

**Q: AGC shor pe kyun nahi seekhta?**
A: Seekhega toh chup rehne pe pankhe ko +24 dB kar dega. Sirf VAD speech pe aur speaker band hone pe seekhta hai, baaki time gain hold.

**Q: Denormal numbers kya hain?**
A: Float ke 1e-38 se chhote numbers. Kai CPUs inhe slow microcode se handle karte hain. IIR filter silence pe exponentially ghat ke inme pahunch jaata hai. Mere code ko isne 20x slow kiya. Hal: chhote values ko 0 kar do (ya flush-to-zero mode).

**Q: Non-linear algorithm ka SNR kaise measure kiya?**
A: Shadow processing: saaf speech aur shor ko alag-alag same time-varying gains se process kiya jo noisy signal pe lage the. Phir dono ki power ka ratio.

**Q: ESP32 pe AEC ka ref signal mic ke saath kaise align kiya?**
A: Samples gine, time nahi. Speaker ke bajaye samples ek ring buffer mein jaate hain, sample number se index. Mic aur speaker same crystal se chalte hain toh counters drift nahi karte. Boot chirp se delay naapa aur read pointer utna peeche kiya. Ring hi bulk delay line ban gayi.

**Q: Memory kaise manage ki?**
A: Library mein koi malloc nahi, sab fixed-size arrays ek struct mein (ESP32 config 36 KB). Calibration ke temporary buffers boot pe malloc, kaam ke baad free.

**Q: FFT khud kyun likha?**
A: Dependency nahi chahiye thi, aur interview/samajh ke liye. Radix-2 in-place: bit-reversal, 9 butterfly stages, twiddles init pe precompute.

**Q: Kya limitations hain?**
A: Hardware pe test nahi, sirf synthetic pe tuning. AEC sirf 16 kHz playback pe. NLMS slow converge. Non-linear speaker echo. Ek mic, beamforming nahi.

---

## 18. Glossary

| Term | Matlab |
| --- | --- |
| AEC | Acoustic Echo Cancellation: speaker ki echo hatana |
| AGC | Automatic Gain Control: level apne aap set karna |
| Biquad | 2 poles + 2 zeros wala IIR filter section |
| Bin | FFT ka ek frequency hissa (yahan 31.25 Hz chauda) |
| Bulk delay | Speaker→mic ka fixed delay, filter se pehle |
| Barge-in | Speaker bolte waqt user ka beech mein bolna |
| dBFS | Full scale ke relative decibels (0 = max) |
| Decision-directed | A-priori SNR ka smooth estimate (pichhla frame + naya) |
| Denormal / subnormal | Bahut chhote floats, slow |
| Double talk | Speaker aur user ek saath |
| ERLE | Echo kitni kam hui (dB) |
| Far-end / near-end | Speaker ka signal / kamre mein user |
| FFT / IFFT | Time → frequency / wapas |
| Frame / hop | 256 samples / har baar kitna aage |
| Geigel | Simple double-talk detector (|mic| vs ref peak) |
| Hangover | Speech khatam hone ke baad kuch der "speech" bolna |
| HPF | High-pass filter |
| LLR | Log-likelihood ratio (VAD feature) |
| Musical noise | NS ka side-effect, seeti jaisi random tones |
| NLMS | Normalized Least Mean Squares adaptive filter |
| NS | Noise Suppression |
| Overlap-add | STFT ke tukdon ko jod ke output banana |
| Ref | Reference: jo speaker ne bajaya |
| RES | Residual Echo Suppression |
| SNR | Signal-to-Noise Ratio |
| STFT | Short-Time Fourier Transform |
| Taps | FIR filter ke coefficients ki ginti |
| Two-path | Foreground/background AEC filters |
| VAD | Voice Activity Detection |
| Wiener gain | ξ/(1+ξ): SNR se gain |
| Window (Hann) | Tukde ke kinaare smooth karne wali curve |
