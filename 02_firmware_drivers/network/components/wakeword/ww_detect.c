#include "ww_detect.h"
#include <math.h>
#include <string.h>
#include "dsp_fft.h"        /* own radix-2 FFT from Layer 3 (components/audio_dsp) */
#include "ww_model.h"       /* generated: WW_* constants and weights */

#define WIN    400
#define HOP    160
#define NFFT   512
#define NBIN   (NFFT / 2 + 1)
#define NMEL   40
#define NMFCC  13
#define NFRM   WW_FRAMES          /* 98 frames in 1 s */
#define POOL   4

#if DSP_FFT_N != NFFT
#error "wake word needs the 512-point FFT"
#endif

static ww_cfg_t  s_cfg;
static dsp_fft_t s_fft;
static float     s_hamm[WIN];
static float     s_dct[NMFCC][NMEL];
static float     s_ring[WIN];          /* last 400 pre-emphasised samples */
static int       s_ring_pos;           /* where the next sample goes */
static int       s_new;                /* samples since last frame */
static int       s_have;               /* samples seen (until the ring is full) */
static float     s_prev;               /* previous raw sample, for pre-emphasis */
static float     s_mfcc[NFRM][NMFCC];  /* ring of the last 98 MFCC frames */
static int       s_mpos, s_mcount, s_since_score;
static float     s_scores[8];
static int       s_nscores, s_quiet;
static float     s_last, s_peak;
static uint32_t  s_decisions;

void ww_default_cfg(ww_cfg_t *c)
{
    c->threshold = WW_THRESHOLD;
    c->smooth = 2;
    c->refractory_ms = 1500;
}

const char *ww_phrase(void)    { return WW_PHRASE; }
float ww_threshold(void)       { return s_cfg.threshold; }
void  ww_set_threshold(float t){ s_cfg.threshold = t; }
float ww_last_score(void)      { return s_last; }
uint32_t ww_decisions(void)  { return s_decisions; }
float ww_peak_score(void)      { float p = s_peak; s_peak = 0; return p; }

void ww_reset(void)
{
    memset(s_ring, 0, sizeof s_ring);
    memset(s_mfcc, 0, sizeof s_mfcc);
    s_ring_pos = s_new = s_have = 0;
    s_prev = 0;
    s_mpos = s_mcount = s_since_score = 0;
    s_nscores = s_quiet = 0;
    s_last = s_peak = 0;
}

void ww_init(const ww_cfg_t *c)
{
    if (c) s_cfg = *c; else ww_default_cfg(&s_cfg);
    if (s_cfg.smooth < 1) s_cfg.smooth = 1;
    if (s_cfg.smooth > 8) s_cfg.smooth = 8;
    dsp_fft_init(&s_fft);
    for (int n = 0; n < WIN; n++)                       /* numpy.hamming */
        s_hamm[n] = 0.54f - 0.46f * cosf(2.0f * (float)M_PI * n / (WIN - 1));
    for (int k = 0; k < NMFCC; k++)                     /* orthonormal DCT-II */
        for (int n = 0; n < NMEL; n++) {
            float d = cosf((float)M_PI * k * (2 * n + 1) / (2.0f * NMEL)) * sqrtf(2.0f / NMEL);
            s_dct[k][n] = k == 0 ? d / sqrtf(2.0f) : d;
        }
    ww_reset();
}

/* one MFCC frame from the 400 samples in the ring */
static void compute_frame(float *out)
{
    static cpx_t X[NFFT];
    float logmel[NMEL];
    for (int n = 0; n < WIN; n++) {
        X[n].re = s_ring[(s_ring_pos + n) % WIN] * s_hamm[n];   /* oldest first */
        X[n].im = 0;
    }
    for (int n = WIN; n < NFFT; n++) X[n].re = X[n].im = 0;    /* zero pad to 512 */
    dsp_fft(&s_fft, X);

    /* triangular mel filters, from the exported bin edges (same as python) */
    for (int m = 1; m <= NMEL; m++) {
        int l = WW_MEL_BINS[m - 1], c = WW_MEL_BINS[m], r = WW_MEL_BINS[m + 1];
        float acc = 0;
        for (int k = l; k < c; k++) {
            float p = X[k].re * X[k].re + X[k].im * X[k].im;
            acc += p * (float)(k - l) / (float)(c - l > 0 ? c - l : 1);
        }
        for (int k = c; k < r; k++) {
            float p = X[k].re * X[k].re + X[k].im * X[k].im;
            acc += p * (float)(r - k) / (float)(r - c > 0 ? r - c : 1);
        }
        logmel[m - 1] = logf(acc + 1e-8f);
    }
    for (int k = 0; k < NMFCC; k++) {
        float a = 0;
        for (int n = 0; n < NMEL; n++) a += s_dct[k][n] * logmel[n];
        out[k] = a;
    }
}

/* CMN + pooling + MLP on the last 98 frames -> probability */
static float score(void)
{
    float mean[NMFCC] = {0};
    for (int f = 0; f < NFRM; f++)
        for (int k = 0; k < NMFCC; k++) mean[k] += s_mfcc[f][k];
    for (int k = 0; k < NMFCC; k++) mean[k] /= NFRM;

    static float h0[WW_IN];
    int npool = NFRM / POOL;                            /* 24 (frames 96, 97 unused, like numpy) */
    for (int p = 0; p < npool; p++)
        for (int k = 0; k < NMFCC; k++) {
            float a = 0;
            for (int j = 0; j < POOL; j++) {
                int f = (s_mpos + p * POOL + j) % NFRM;   /* oldest frame first */
                a += s_mfcc[f][k];
            }
            int i = p * NMFCC + k;
            h0[i] = (a / POOL - mean[k] - WW_MU[i]) / WW_SD[i];
        }

    static float h1[WW_H1], h2[WW_H2];
    for (int j = 0; j < WW_H1; j++) {
        float z = WW_B0[j];
        for (int i = 0; i < WW_IN; i++) z += h0[i] * WW_W0[i * WW_H1 + j];
        h1[j] = z > 0 ? z : 0;
    }
    for (int j = 0; j < WW_H2; j++) {
        float z = WW_B1[j];
        for (int i = 0; i < WW_H1; i++) z += h1[i] * WW_W1[i * WW_H2 + j];
        h2[j] = z > 0 ? z : 0;
    }
    float z = WW_B2[0];
    for (int i = 0; i < WW_H2; i++) z += h2[i] * WW_W2[i];
    if (z > 30) z = 30;
    if (z < -30) z = -30;
    return 1.0f / (1.0f + expf(-z));
}

static int decide(float s)
{
    s_last = s;
    s_decisions++;
    if (s > s_peak) s_peak = s;
    if (s_nscores == s_cfg.smooth) {                    /* keep only the last `smooth` */
        memmove(s_scores, s_scores + 1, (s_cfg.smooth - 1) * sizeof(float));
        s_nscores--;
    }
    s_scores[s_nscores++] = s;
    if (s_quiet > 0 || s_nscores < s_cfg.smooth) return 0;
    float m = 0;
    for (int i = 0; i < s_nscores; i++) m += s_scores[i];
    if (m / s_nscores >= s_cfg.threshold) {
        s_quiet = s_cfg.refractory_ms * 16;             /* samples at 16 kHz */
        s_nscores = 0;
        return 1;
    }
    return 0;
}

int ww_process(const int16_t *x, int n)
{
    /* Timing (same as the python detector, so scores match):
     *   sample clock t = samples seen. A frame covers [t-400, t) and is taken when
     *   (t - 400) % 160 == 0, so frame starts are multiples of 160.
     *   A decision is made every 1280 samples (80 ms) on the frame ending at t = 1280k - 80,
     *   i.e. the window that python scores at 1280k: frame starts 1280k-16000 ... 1280k-480. */
    int fired = 0;
    for (int i = 0; i < n; i++) {
        float v = x[i] * (1.0f / 32768.0f);
        s_ring[s_ring_pos] = v - 0.97f * s_prev;        /* pre-emphasis */
        s_prev = v;
        s_ring_pos = (s_ring_pos + 1) % WIN;
        if (s_quiet > 0) s_quiet--;
        if (s_have < WIN) { if (++s_have < WIN) { s_since_score++; continue; } s_new = HOP; }
        s_since_score = (s_since_score + 1) % 1280;     /* = t mod 1280 */
        if (++s_new < HOP) continue;
        s_new = 0;
        compute_frame(s_mfcc[s_mpos]);
        s_mpos = (s_mpos + 1) % NFRM;
        if (s_mcount < NFRM) s_mcount++;
        if (s_since_score == 1280 - 80 && s_mcount == NFRM)
            fired |= decide(score());
    }
    return fired;
}
