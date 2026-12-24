/* Audio glue: Stage 6 driver (DMA + ISR) + Layer-3 DSP -> stream buffers.
 *
 *   spk_task (core 0): free amp DMA buffer <- g_spk_sb * volume (or beep / chirp)
 *                      every sample it plays at 16 kHz is also written to ref_ring
 *   mic_task (core 1): mic DMA buffer (256 x 24-bit) -> s16 -> dsp_process(mic, ref)
 *                      -> g_mic_sb (+ VAD flag)
 *
 * Echo reference alignment: ref_ring is indexed by "speaker sample number".
 * mic_task reads it with a lag behind the writer (REF_LAG at first). The boot
 * chirp measures how much later the echo shows up in the mic, and mic_task then
 * reads the ring that much further back. So ref_ring itself is the AEC's bulk
 * delay line (int16, 16 KB) and the DSP needs none of its own (saves RAM).
 * Mic (PLL_F160M) and speaker (APLL) both come from the same 40 MHz crystal,
 * so the two sample counters never drift apart.
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "audio.h"
#include "wake.h"
#include "app_config.h"
#include "i2s_audio_isr.h"
#include "esp32_apll.h"
#include "dsp_pipeline.h"

#define DSP_AEC_TAPS_FW 512                    /* 32 ms echo tail */

static const char *TAG = "audio";

StreamBufferHandle_t g_mic_sb, g_spk_sb;
volatile int      g_mic_on = 1;
volatile int      g_mic_mode = MIC_MODE_ALL;
volatile int      g_volume = DEFAULT_VOLUME;
volatile uint32_t g_spk_rate = DEFAULT_SPK_RATE_HZ;
volatile uint32_t g_spk_underruns;
audio_dsp_status_t g_dsp_status = { .aec_delay = -1, .aec_on = 1, .ns_on = 1, .agc_on = 1 };

static volatile int beep_blocks;
static volatile int chirp_pos = -1;           /* >= 0 while the calibration chirp plays */
static volatile int calib_request;

#define REF_RING   8192u                      /* power of two */
#define REF_LAG    2000u                      /* read this far behind the writer */
#define CHIRP_LEN  (DSP_FS / 4)               /* 250 ms sweep */
static int16_t ref_ring[REF_RING];
static volatile uint32_t ref_w;               /* total speaker samples written (16 kHz only) */

static dsp_t s_dsp;                           /* ~36 KB, static */
static volatile int dsp_reinit = 1;
static volatile int ref_shift;                /* calibration result: read this much further back */

uint32_t audio_mic_drops(void)  { return mic_drops; }
uint32_t audio_dma_errors(void) { return dma_errors; }

/* ---------------- speaker side ---------------- */
static int16_t chirp_sample(int n)
{
    /* linear sweep 300 Hz -> 4 kHz: broadband, so cross-correlation has ONE sharp peak
       (a pure beep is periodic and would give many equal peaks) */
    float t = (float)n / DSP_FS, T = (float)CHIRP_LEN / DSP_FS;
    float f0 = 300.0f, f1 = 4000.0f;
    float ph = 2.0f * DSP_PI * (f0 * t + 0.5f * (f1 - f0) / T * t * t);
    float env = sinf(DSP_PI * t / T);                     /* no clicks */
    return (int16_t)(9000.0f * env * sinf(ph));
}

static void spk_task(void *arg)
{
    (void)arg;
    static const int16_t sine16[16] = {
            0,  3135,  5793,  7568,  8192,  7568,  5793,  3135,
            0, -3135, -5793, -7568, -8192, -7568, -5793, -3135 };
    int16_t pcm[AMP_DMA_FRAMES];
    for (;;) {
        uint32_t *dst = audio_amp_get_free(portMAX_DELAY);
        if (!dst) continue;
        int vol = g_volume;
        if (chirp_pos >= 0) {                                /* calibration: fixed level */
            for (uint32_t i = 0; i < AMP_DMA_FRAMES; i++) {
                int p = chirp_pos + (int)i;
                pcm[i] = (p < CHIRP_LEN) ? chirp_sample(p) : 0;
            }
            chirp_pos += AMP_DMA_FRAMES;
            if (chirp_pos >= CHIRP_LEN + DSP_FS) chirp_pos = -1;   /* + 1 s of silence */
            vol = 100;
        } else if (beep_blocks > 0) {
            beep_blocks--;
            for (uint32_t i = 0; i < AMP_DMA_FRAMES; i++) pcm[i] = sine16[i % 16];
        } else {
            size_t got = xStreamBufferReceive(g_spk_sb, pcm, sizeof(pcm), 0) / sizeof(int16_t);
            if (got < AMP_DMA_FRAMES) {
                if (got) g_spk_underruns++;
                memset(&pcm[got], 0, (AMP_DMA_FRAMES - got) * sizeof(int16_t));
            }
        }
        for (uint32_t i = 0; i < AMP_DMA_FRAMES; i++)
            pcm[i] = (int16_t)(((int32_t)pcm[i] * vol) / 100);
        if (g_spk_rate == DSP_FS) {                          /* echo reference for the AEC */
            uint32_t w = ref_w;
            for (uint32_t i = 0; i < AMP_DMA_FRAMES; i++) ref_ring[(w + i) & (REF_RING - 1)] = pcm[i];
            ref_w = w + AMP_DMA_FRAMES;
        }
        max98357a_dma_fill(dst, pcm);
    }
}

/* ---------------- calibration (runs inside mic_task) ---------------- */
#define CAL_SKIP   6                          /* frames to wait: chirp reaches the read side of the ring */
#define CAL_N      9600                       /* 0.6 s capture (chirp + its echo) */
#define CAL_MAXLAG 3500                       /* search range (samples) */
static int16_t *cal_mic, *cal_ref;
static int cal_fill = -1;                     /* -1 idle, < 0 counting skip frames, else samples */
static int cal_skip;

/* Normalised cross-correlation on int16 without float copies (RAM!), O(N * maxlag).
 * Energy of the shifted ref window is updated incrementally. */
static int corr_delay_i16(const int16_t *m, const int16_t *r, int n, int maxlag)
{
    float em = 0.0f, er = 0.0f;
    for (int i = 0; i < n; i++) { em += (float)m[i] * m[i]; er += (float)r[i] * r[i]; }
    int best = 0; float bestv = -1.0f;
    for (int lag = 0; lag <= maxlag && lag < n; lag++) {
        if (lag > 0) er -= (float)r[n - lag] * r[n - lag];      /* window r[0 .. n-lag-1] */
        float acc = 0.0f;
        for (int i = lag; i < n; i++) acc += (float)m[i] * r[i - lag];
        float den = em * er;
        float v = den > 0.0f ? fabsf(acc) / sqrtf(den) : 0.0f;
        if (v > bestv) { bestv = v; best = lag; }
    }
    return best;
}

static void calibrate_finish(void)
{
    int64_t t0 = esp_timer_get_time();
    int lag = corr_delay_i16(cal_mic, cal_ref, CAL_N, CAL_MAXLAG);
    int margin = DSP_AEC_TAPS_FW / 4;                      /* filter starts a bit before the peak */
    ref_shift = lag > margin ? lag - margin : 0;
    g_dsp_status.aec_delay = lag;
    ESP_LOGI(TAG, "echo delay %d samples (%.1f ms) -> read ref %d samples further back  [%lld ms]",
             lag, lag * 1000.0f / DSP_FS, ref_shift, (long long)((esp_timer_get_time() - t0) / 1000));
    free(cal_mic); free(cal_ref); cal_mic = cal_ref = NULL;
    cal_fill = -1;
}

/* ---------------- mic side ---------------- */
static void mic_task(void *arg)
{
    (void)arg;
    int16_t in[MIC_DMA_WORDS], out[MIC_DMA_WORDS], ref[MIC_DMA_WORDS];
    uint32_t ref_r = 0;
    int ref_ok = 0;
    for (;;) {
        const uint32_t *raw = audio_mic_get(portMAX_DELAY);
        if (!raw) continue;
        for (uint32_t i = 0; i < MIC_DMA_WORDS; i++)
            in[i] = (int16_t)(((int32_t)raw[i]) >> 16);       /* 24-bit in 32 -> top 16 */

        /* echo reference: same number of speaker samples, fixed lag behind writer */
        int have_ref = 0;
        if (g_spk_rate == DSP_FS) {
            uint32_t w = ref_w;
            if (!ref_ok || (uint32_t)(w - ref_r) > REF_RING - MIC_DMA_WORDS || (int32_t)(w - ref_r) < (int32_t)MIC_DMA_WORDS) {
                ref_r = w - REF_LAG;                           /* (re)anchor -> needs recalibration */
                if (ref_ok) { ESP_LOGW(TAG, "echo ref re-anchored, recalibrate"); g_dsp_status.aec_delay = -1; }
                ref_ok = 1;
            }
            for (uint32_t i = 0; i < MIC_DMA_WORDS; i++) ref[i] = ref_ring[(ref_r + i) & (REF_RING - 1)];
            ref_r += MIC_DMA_WORDS;
            have_ref = 1;
        } else ref_ok = 0;

        /* apply a finished calibration: shift the ref read pointer back */
        if (ref_shift) { ref_r -= (uint32_t)ref_shift; ref_shift = 0; dsp_reinit = 1; }

        /* calibration capture */
        if (calib_request && cal_fill == -1 && have_ref) {
            calib_request = 0;
            cal_mic = malloc(CAL_N * sizeof(int16_t)); cal_ref = malloc(CAL_N * sizeof(int16_t));
            if (cal_mic && cal_ref) {
                ref_r = ref_w - REF_LAG;                 /* fresh anchor, then measure */
                g_dsp_status.aec_delay = -1; dsp_reinit = 1;
                cal_fill = -2; cal_skip = CAL_SKIP; chirp_pos = 0;
            } else { free(cal_mic); free(cal_ref); cal_mic = cal_ref = NULL; ESP_LOGE(TAG, "calibration: no RAM"); }
        }
        if (cal_fill == -2 && --cal_skip <= 0) cal_fill = 0;
        if (cal_fill >= 0) {
            int n = CAL_N - cal_fill; if (n > (int)MIC_DMA_WORDS) n = MIC_DMA_WORDS;
            memcpy(cal_mic + cal_fill, in, n * sizeof(int16_t));
            memcpy(cal_ref + cal_fill, ref, n * sizeof(int16_t));
            cal_fill += n;
            if (cal_fill >= CAL_N) calibrate_finish();
        }

        if (dsp_reinit) {
            dsp_cfg_t c; dsp_default_cfg(&c);
            c.aec_taps = DSP_AEC_TAPS_FW;
            c.aec_delay = 0;                             /* bulk delay is done by ref_ring */
            c.aec_enable = g_dsp_status.aec_on && g_dsp_status.aec_delay >= 0;
            c.ns_enable = g_dsp_status.ns_on;
            c.agc_enable = g_dsp_status.agc_on;
            dsp_init(&s_dsp, &c);
            dsp_reinit = 0;
        }

        int64_t t0 = esp_timer_get_time();
        dsp_info_t info;
        dsp_process(&s_dsp, in, have_ref ? ref : NULL, out, &info);
        g_dsp_status.dsp_us = (uint32_t)(esp_timer_get_time() - t0);
        g_dsp_status.vad = info.vad;
        g_dsp_status.erle_db = info.aec_erle_db;
        g_dsp_status.agc_gain_db = info.agc_gain_db;
        g_dsp_status.noise_dbfs = info.noise_dbfs;
        g_dsp_status.out_dbfs = info.out_dbfs;
        g_dsp_status.far_active = info.far_active;

        if (g_ww_sb && g_wake_on)                        /* copy for the on-device wake word */
            xStreamBufferSend(g_ww_sb, out, sizeof(out), 0);
        int send = g_mic_mode == MIC_MODE_ALL ? 1
                 : g_mic_mode == MIC_MODE_VAD ? info.vad
                 : wake_gate_open(info.vad);
        if (g_mic_on && send)
            xStreamBufferSend(g_mic_sb, out, sizeof(out), 0); /* full -> drop (net slow) */
    }
}

/* ---------------- control ---------------- */
/* When would a sample appended to g_spk_sb NOW reach the speaker (esp_timer us)?
 *   queued in g_spk_sb  +  what is still in the DMA ring.
 * The ring is always full (spk_task refills each buffer right after its OUT_EOF, with
 * silence if there is nothing to play), so at the last EOF exactly AMP_DMA_BUFS buffers
 * were waiting; since then (now - eof) worth of samples has been played out. */
int64_t audio_spk_next_play_us(void)
{
    int64_t now = esp_timer_get_time();
    uint32_t fs = g_spk_rate;
    int64_t queued = (int64_t)(xStreamBufferBytesAvailable(g_spk_sb) / sizeof(int16_t));
    int64_t ahead = (int64_t)AMP_DMA_BUFS * AMP_DMA_FRAMES - (now - amp_eof_us) * (int64_t)fs / 1000000;
    if (ahead < (int64_t)(AMP_DMA_BUFS - 1) * AMP_DMA_FRAMES) ahead = (int64_t)(AMP_DMA_BUFS - 1) * AMP_DMA_FRAMES;
    return now + (queued + ahead) * 1000000 / fs;
}

int audio_set_spk_rate(uint32_t fs)
{
    int r = i2s_tx_change_rate(AMP_BASE, fs);
    if (r == 0) { g_spk_rate = fs; audio_spk_flush(); }
    ESP_LOGI(TAG, "speaker rate %lu -> %s", (unsigned long)fs, r == 0 ? "ok" : "FAILED");
    return r;
}

void audio_spk_flush(void) { xStreamBufferReset(g_spk_sb); }
void audio_beep(void)      { beep_blocks = (int)(g_spk_rate / 1000u); }   /* ~0.5 s */
void audio_calibrate(void) { calib_request = 1; }

void audio_dsp_enable(int aec, int ns, int agc)
{
    if (aec >= 0) g_dsp_status.aec_on = aec;
    if (ns  >= 0) g_dsp_status.ns_on  = ns;
    if (agc >= 0) g_dsp_status.agc_on = agc;
    dsp_reinit = 1;
}

int audio_start(int volume, uint32_t spk_rate)
{
    g_volume = volume;
    g_mic_sb = xStreamBufferCreate(MIC_STREAM_BYTES, MIC_CHUNK_BYTES);
    g_spk_sb = xStreamBufferCreate(SPK_STREAM_BYTES, 1);
    if (!g_mic_sb || !g_spk_sb) return -1;

    if (i2s_audio_isr_init() != ESP_OK) return -2;   /* Stage 6, maps IRQ on core 0 */
    ESP_LOGI(TAG, "I2S DMA+IRQ up, CPU int %d", audio_cpu_int);

    if (audio_set_spk_rate(spk_rate) != 0) audio_set_spk_rate(16000);

    xTaskCreatePinnedToCore(spk_task, "spk", 4096, NULL, 12, NULL, 0);
    xTaskCreatePinnedToCore(mic_task, "mic", 6144, NULL, 11, NULL, 1);   /* DSP on core 1 */
    if (g_spk_rate == DSP_FS) audio_calibrate();     /* boot chirp = "I'm alive" + delay measurement */
    else audio_beep();
    return 0;
}
