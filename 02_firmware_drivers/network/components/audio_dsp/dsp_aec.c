#include <math.h>
#include <string.h>
#include "dsp_aec.h"

#define GEIGEL_T      0.5f     /* near-end louder than half the far-end peak -> double talk */
#define DT_HANGOVER   480      /* 30 ms */
#define X_SILENCE     1e-6f    /* ref mean-square below this (-60 dBFS) -> far end silent */
#define REG_POWER     1e-4f    /* NLMS regularisation ~ (-40 dBFS)^2 per tap: stops huge steps
                                  when the far end is quiet but the near end talks */
#define COPY_RATIO    0.7f     /* bg error < 70 % of fg error over a frame -> copy bg->fg */
#define RESET_RATIO   2.0f     /* bg error > 2x mic power -> bg diverged, restart from fg */

void dsp_aec_reset_filter(dsp_aec_t *a)
{
    memset(a->wf, 0, sizeof a->wf);
    memset(a->wb, 0, sizeof a->wb);
}

void dsp_aec_init(dsp_aec_t *a, int taps, int delay, float mu)
{
    memset(a, 0, sizeof *a);
    if (taps < 16) taps = 16;
    if (taps > DSP_AEC_MAX_TAPS) taps = DSP_AEC_MAX_TAPS;
    if (delay < 0) delay = 0;
    if (delay > DSP_AEC_MAX_DELAY) delay = DSP_AEC_MAX_DELAY;
    a->taps = taps;
    a->delay = delay;
    a->mu = mu;
    a->xpeak_decay = expf(-1.0f / (float)taps);
}

static inline float bulk_delay(dsp_aec_t *a, float in)
{
    if (a->delay == 0) return in;
    float out = a->dline[a->dpos];
    a->dline[a->dpos] = in;
    if (++a->dpos >= a->delay) a->dpos = 0;
    return out;
}

void dsp_aec_run(dsp_aec_t *a, float *mic, const float *ref, int n)
{
    const int L = a->taps;
    float Ef = 0.0f, Eb = 0.0f, Ed = 0.0f;
    int dt_any = 0, far_active = 0;

    for (int i = 0; i < n; i++) {
        /* 1. new far-end sample into the doubled ring (newest at x[pos]) */
        float xn = bulk_delay(a, ref[i]);
        a->pos = (a->pos == 0) ? L - 1 : a->pos - 1;
        float old = a->x[a->pos];
        a->x[a->pos] = a->x[a->pos + L] = xn;
        a->xenergy += xn * xn - old * old;
        if (a->xenergy < 0.0f) a->xenergy = 0.0f;
        const float *xv = &a->x[a->pos];              /* xv[k] = x(n - k) */

        /* 2. both filters */
        float yf = 0.0f, yb = 0.0f;
        for (int k = 0; k < L; k++) { yf += a->wf[k] * xv[k]; yb += a->wb[k] * xv[k]; }
        float d = mic[i];
        float ef = d - yf, eb = d - yb;

        /* 3. Geigel (only reported + slows bg, the two-path logic is the real protection) */
        float ax = fabsf(xn);
        a->xpeak = (ax > a->xpeak) ? ax : a->xpeak * a->xpeak_decay;
        if (fabsf(d) > GEIGEL_T * a->xpeak && a->xpeak > 1e-4f) a->dt_hold = DT_HANGOVER;
        int dt = a->dt_hold > 0;
        if (a->dt_hold > 0) a->dt_hold--;
        dt_any |= dt;

        /* 4. background NLMS: adapts whenever the far end is talking */
        int active = a->xenergy > X_SILENCE * (float)L;
        far_active |= active;
        if (active) {
            float g = (dt ? 0.25f : 1.0f) * a->mu * eb / (a->xenergy + REG_POWER * (float)L);
            for (int k = 0; k < L; k++) a->wb[k] += g * xv[k];
        }

        Ef += ef * ef; Eb += eb * eb; Ed += d * d;
        a->yf[i] = yf;
        if (active && !dt) {
            a->pd = 0.999f * a->pd + 0.001f * d * d;
            a->pe = 0.999f * a->pe + 0.001f * ef * ef;
        }
        mic[i] = ef;
    }

    /* 5. two-path decision once per frame */
    if (far_active) {
        if (Eb < COPY_RATIO * Ef && Eb < Ed) {          /* bg clearly better: promote it */
            memcpy(a->wf, a->wb, (size_t)L * sizeof(float));
            a->copies++;
        } else if (Eb > RESET_RATIO * Ed + 1e-9f) {      /* bg diverged: restart from fg */
            memcpy(a->wb, a->wf, (size_t)L * sizeof(float));
            a->resets++;
        }
    }
    if (Ef > 4.0f * Ed + 1e-9f) {                       /* safety: fg made it WORSE -> start over */
        dsp_aec_reset_filter(a);
        a->resets++;
    }
    if (++a->recompute >= 64) {                         /* kill float drift of running sum */
        a->recompute = 0;
        float s = 0.0f;
        for (int k = 0; k < L; k++) s += a->x[a->pos + k] * a->x[a->pos + k];
        a->xenergy = s;
    }
    a->double_talk = dt_any;
    a->far_active = far_active;
    if (a->pe > 1e-12f && a->pd > 1e-12f) a->erle_db = 10.0f * log10f(a->pd / a->pe);
}

int dsp_aec_estimate_delay(const float *mic, const float *ref, int n, int max_lag)
{
    /* normalised cross-correlation, O(n * max_lag): fine offline / once at boot */
    int best = 0; float bestv = -1.0f;
    for (int lag = 0; lag <= max_lag && lag < n; lag++) {
        float s = 0.0f, em = 0.0f, er = 0.0f;
        for (int i = lag; i < n; i++) {
            s  += mic[i] * ref[i - lag];
            em += mic[i] * mic[i];
            er += ref[i - lag] * ref[i - lag];
        }
        float v = (em > 0.0f && er > 0.0f) ? fabsf(s) / sqrtf(em * er) : 0.0f;
        if (v > bestv) { bestv = v; best = lag; }
    }
    return best;
}
