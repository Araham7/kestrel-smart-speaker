/* Coefficients from the bilinear transform of H(s) = s^2 / (s^2 + s*wc/Q + wc^2),
 * Q = 1/sqrt(2) (Butterworth). Same formulas as the classic "Audio EQ Cookbook". */
#include <math.h>
#include "dsp_hpf.h"
#include "dsp_config.h"

void dsp_hpf_init(dsp_hpf_t *h, float fc, float fs)
{
    float w0 = 2.0f * DSP_PI * fc / fs;
    float c = cosf(w0), s = sinf(w0);
    float Q = 0.70710678f;
    float alpha = s / (2.0f * Q);
    float a0 = 1.0f + alpha;
    h->b0 =  (1.0f + c) / 2.0f / a0;
    h->b1 = -(1.0f + c)        / a0;
    h->b2 =  (1.0f + c) / 2.0f / a0;
    h->a1 = (-2.0f * c)        / a0;
    h->a2 = (1.0f - alpha)     / a0;
    h->x1 = h->x2 = h->y1 = h->y2 = 0.0f;
}

void dsp_hpf_run(dsp_hpf_t *h, float *buf, int n)
{
    for (int i = 0; i < n; i++) {
        float x = buf[i];
        float y = h->b0 * x + h->b1 * h->x1 + h->b2 * h->x2 - h->a1 * h->y1 - h->a2 * h->y2;
        /* anti-denormal: on silent input the IIR state decays towards 1e-38 and below;
           such "subnormal" floats are 10-100x slower on many FPUs. Snap them to 0. */
        if (fabsf(y) < 1e-20f) y = 0.0f;
        h->x2 = h->x1; h->x1 = x;
        h->y2 = h->y1; h->y1 = y;
        buf[i] = y;
    }
}
