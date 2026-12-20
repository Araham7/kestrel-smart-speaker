#include <math.h>
#include "dsp_agc.h"

void dsp_agc_init(dsp_agc_t *g, float target, float max_gain, int enabled)
{
    g->target_dbfs = target;
    g->max_gain_db = max_gain;
    g->min_gain_db = -10.0f;
    g->attack_db   = 3.0f;      /* 3 dB per 16 ms   */
    g->release_db  = 0.25f;     /* 0.25 dB per 16 ms (~16 dB/s) */
    g->gain_db     = 0.0f;
    g->speech_dbfs = target;
    g->enabled     = enabled;
}

static inline float soft_limit(float x)
{
    const float knee = 0.9f;                       /* -0.9 dBFS */
    float a = fabsf(x);
    if (a <= knee) return x;
    float y = knee + (1.0f - knee) * tanhf((a - knee) / (1.0f - knee));
    return x < 0 ? -y : y;
}

void dsp_agc_run(dsp_agc_t *g, float *buf, int n, int speech)
{
    float start_db = g->gain_db;
    if (g->enabled && speech) {
        float e = 0.0f;
        for (int i = 0; i < n; i++) e += buf[i] * buf[i];
        float lvl = 10.0f * log10f(e / (float)n + 1e-12f);
        g->speech_dbfs = 0.8f * g->speech_dbfs + 0.2f * lvl;      /* ~80 ms smoothing */
        float want = g->target_dbfs - g->speech_dbfs;
        if (want > g->max_gain_db) want = g->max_gain_db;
        if (want < g->min_gain_db) want = g->min_gain_db;
        float d = want - g->gain_db;
        if (d >  g->release_db) d =  g->release_db;
        if (d < -g->attack_db)  d = -g->attack_db;
        g->gain_db += d;
    }   /* no speech: hold the gain (don't amplify noise) */

    /* ramp linearly inside the frame -> no "zipper" clicks */
    float g0 = powf(10.0f, start_db / 20.0f), g1 = powf(10.0f, g->gain_db / 20.0f);
    if (!g->enabled) g0 = g1 = 1.0f;
    for (int i = 0; i < n; i++) {
        float gi = g0 + (g1 - g0) * (float)(i + 1) / (float)n;
        buf[i] = soft_limit(buf[i] * gi);
    }
}
