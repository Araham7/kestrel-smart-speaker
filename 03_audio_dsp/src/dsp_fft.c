#include <math.h>
#include "dsp_fft.h"

void dsp_fft_init(dsp_fft_t *f)
{
    const int N = DSP_FFT_N;
    int bits = 0;
    while ((1 << bits) < N) bits++;
    for (int i = 0; i < N; i++) {                 /* bit reversal: i = b8..b0 -> b0..b8 */
        int r = 0;
        for (int b = 0; b < bits; b++) if (i & (1 << b)) r |= 1 << (bits - 1 - b);
        f->rev[i] = (unsigned short)r;
    }
    for (int k = 0; k < N / 2; k++) {
        float a = -2.0f * DSP_PI * (float)k / (float)N;
        f->tw[k].re = cosf(a);
        f->tw[k].im = sinf(a);
    }
}

static void fft_core(const dsp_fft_t *f, cpx_t *x, int inverse)
{
    const int N = DSP_FFT_N;
    for (int i = 0; i < N; i++) {                 /* 1. reorder */
        int j = f->rev[i];
        if (j > i) { cpx_t t = x[i]; x[i] = x[j]; x[j] = t; }
    }
    for (int len = 2; len <= N; len <<= 1) {      /* 2. log2(N) butterfly stages */
        int half = len >> 1, step = N / len;
        for (int s = 0; s < N; s += len) {
            for (int k = 0; k < half; k++) {
                cpx_t w = f->tw[k * step];
                if (inverse) w.im = -w.im;        /* conjugate twiddle for IFFT */
                cpx_t a = x[s + k], b = x[s + k + half];
                cpx_t t = { b.re * w.re - b.im * w.im, b.re * w.im + b.im * w.re };
                x[s + k]        = (cpx_t){ a.re + t.re, a.im + t.im };
                x[s + k + half] = (cpx_t){ a.re - t.re, a.im - t.im };
            }
        }
    }
    if (inverse) {
        float s = 1.0f / (float)N;
        for (int i = 0; i < N; i++) { x[i].re *= s; x[i].im *= s; }
    }
}

void dsp_fft (const dsp_fft_t *f, cpx_t *x) { fft_core(f, x, 0); }
void dsp_ifft(const dsp_fft_t *f, cpx_t *x) { fft_core(f, x, 1); }
