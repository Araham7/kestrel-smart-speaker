#include <math.h>
#include <string.h>
#include "dsp_ns.h"

#define INIT_FRAMES   12        /* first ~190 ms assumed to be background noise */
#define K_LO          10        /* VAD band: 312 Hz ...                          */
#define K_HI          128       /*           ... 4000 Hz                         */
#define NOISE_RISE    1.003f    /* outside noise frames noise may creep up       */
#define LLR_NOISE     0.2f      /* previous frame LLR below this = confident noise */

void dsp_ns_init(dsp_ns_t *s, float floor_db, int enabled)
{
    memset(s, 0, sizeof *s);
    dsp_fft_init(&s->fft);
    for (int n = 0; n < DSP_FFT_N; n++)                       /* periodic Hann, then sqrt */
        s->win[n] = sqrtf(0.5f - 0.5f * cosf(2.0f * DSP_PI * (float)n / (float)DSP_FFT_N));
    for (int k = 0; k < DSP_BINS; k++) { s->G[k] = 1.0f; s->N[k] = 1e-9f; }
    s->gmin = powf(10.0f, floor_db / 20.0f);
    s->alpha_dd = 0.98f;
    s->echo_leak = 1.0f;
    s->enabled = enabled;
}

/* window the last 512 samples into X and FFT */
static void analyse(const dsp_ns_t *s, dsp_stft_t *st, const float *in, cpx_t *X)
{
    const int H = DSP_FRAME, NF = DSP_FFT_N;
    memmove(st->inbuf, st->inbuf + H, H * sizeof(float));
    memcpy(st->inbuf + H, in, H * sizeof(float));
    for (int n = 0; n < NF; n++) { X[n].re = st->inbuf[n] * s->win[n]; X[n].im = 0.0f; }
    dsp_fft(&s->fft, X);
}

/* apply G (mirrored), IFFT, synthesis window, overlap-add */
static void synthesise(const dsp_ns_t *s, dsp_stft_t *st, cpx_t *X, const float *G, float *out)
{
    const int H = DSP_FRAME, NF = DSP_FFT_N;
    if (G) {
        for (int k = 0; k < DSP_BINS; k++) {
            X[k].re *= G[k]; X[k].im *= G[k];
            if (k > 0 && k < NF / 2) { X[NF - k].re *= G[k]; X[NF - k].im *= G[k]; }
        }
    }
    dsp_ifft(&s->fft, X);
    for (int n = 0; n < H; n++) out[n] = st->olap[n] + X[n].re * s->win[n];
    for (int n = 0; n < H; n++) st->olap[n] = X[n + H].re * s->win[n + H];
}

void dsp_ns_run(dsp_ns_t *s, const float *in, const float *echo, float *out, int speech_prev)
{
    const int NF = DSP_FFT_N;
    analyse(s, &s->st, in, s->X);
    if (echo) analyse(s, &s->est, echo, s->Y);

    int noise_frame = (s->frames < INIT_FRAMES) || (!speech_prev && s->llr_mean < LLR_NOISE);
    float llr_sum = 0.0f, nsum = 0.0f;
    for (int k = 0; k < DSP_BINS; k++) {
        float P = s->X[k].re * s->X[k].re + s->X[k].im * s->X[k].im;
        s->S[k] = (s->frames == 0) ? P : 0.7f * s->S[k] + 0.3f * P;

        if (s->frames < INIT_FRAMES)
            s->N[k] = (s->frames == 0) ? s->S[k] : 0.8f * s->N[k] + 0.2f * s->S[k];
        else if (noise_frame)
            s->N[k] = 0.95f * s->N[k] + 0.05f * s->S[k];
        else {
            float up = s->N[k] * NOISE_RISE;
            if (up < s->S[k]) s->N[k] = up;
        }
        if (s->S[k] < s->N[k]) s->N[k] = s->S[k];
        if (s->N[k] < 1e-12f) s->N[k] = 1e-12f;

        float Nk = s->N[k];                                   /* noise + residual echo */
        if (echo) Nk += s->echo_leak * (s->Y[k].re * s->Y[k].re + s->Y[k].im * s->Y[k].im);

        float gamma = P / Nk;
        float ml = gamma - 1.0f; if (ml < 0.0f) ml = 0.0f;
        float xi = s->alpha_dd * s->G[k] * s->G[k] * s->P_prev[k] / Nk + (1.0f - s->alpha_dd) * ml;
        if (xi < 1e-3f) xi = 1e-3f;
        float g = xi / (1.0f + xi);
        if (g < s->gmin) g = s->gmin;
        s->G[k] = g;
        s->P_prev[k] = P;

        if (k >= K_LO && k <= K_HI) llr_sum += gamma * xi / (1.0f + xi) - logf(1.0f + xi);
        nsum += s->N[k];
    }
    s->llr_mean = llr_sum / (float)(K_HI - K_LO + 1);
    s->noise_dbfs = 10.0f * log10f(2.0f * nsum / ((float)NF * (float)NF * 0.5f) + 1e-12f);

    synthesise(s, &s->st, s->X, s->enabled ? s->G : NULL, out);
    s->frames++;
}

void dsp_stft_apply(const dsp_ns_t *ref_ns, dsp_stft_t *st, const float *in, float *out)
{
    cpx_t X[DSP_FFT_N];
    analyse(ref_ns, st, in, X);
    synthesise(ref_ns, st, X, ref_ns->enabled ? ref_ns->G : NULL, out);
}
