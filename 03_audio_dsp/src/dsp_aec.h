/* Acoustic Echo Canceller: two-path NLMS (foreground/background filters)
 * + bulk delay + Geigel double-talk hint + ERLE estimate.
 *
 *  ref (what the speaker played) --[bulk delay D]--> x
 *  background filter wb: adapts ALWAYS with NLMS (fast, may be disturbed by near-end talk)
 *  foreground filter wf: produces the output; it only receives a COPY of wb when wb has
 *                        proven better over a whole frame. During double talk wb gets
 *                        disturbed, but wf keeps the last good echo model.
 *  e = d - wf.x  (output),   eb = d - wb.x  (used to adapt wb)
 *  wb += mu * eb * x / (|x|^2 + eps)
 */
#ifndef DSP_AEC_H
#define DSP_AEC_H
#include "dsp_config.h"

typedef struct {
    int   taps;                         /* L: echo tail modelled, <= DSP_AEC_MAX_TAPS */
    int   delay;                        /* D: bulk delay samples, <= DSP_AEC_MAX_DELAY */
    float mu;                           /* NLMS step size, 0 < mu < 2 (0.5 default) */

    float wf[DSP_AEC_MAX_TAPS];         /* foreground (output) filter */
    float wb[DSP_AEC_MAX_TAPS];         /* background (adapting) filter */
    float x[2 * DSP_AEC_MAX_TAPS];      /* doubled ring: x[pos..pos+L-1] newest first */
    int   pos;
    float xenergy;                      /* sum x^2 over the window (running) */
    unsigned recompute;

    float dline[DSP_AEC_MAX_DELAY];     /* bulk delay ring */
    int   dpos;

    float xpeak, xpeak_decay;           /* Geigel: decaying max |x| */
    int   dt_hold;                      /* double-talk hangover (samples left) */

    float yf[DSP_FRAME];                /* last frame's echo estimate (for the NS residual-echo stage) */
    float pd, pe;                       /* smoothed mic / output power while far-end active */
    float erle_db;
    int   double_talk;                  /* last frame: Geigel saw near-end speech */
    int   far_active;                   /* last frame: speaker was playing something */
    unsigned copies, resets;            /* statistics */
} dsp_aec_t;

void dsp_aec_init(dsp_aec_t *a, int taps, int delay, float mu);
void dsp_aec_reset_filter(dsp_aec_t *a);
/* mic: in/out (echo removed in place), ref: speaker signal, n must be DSP_FRAME */
void dsp_aec_run(dsp_aec_t *a, float *mic, const float *ref, int n);

/* Offline helper: find bulk delay (samples) by cross-correlating a recorded
 * mic signal with the played ref (e.g. the boot beep). Returns best lag. */
int dsp_aec_estimate_delay(const float *mic, const float *ref, int n, int max_lag);
#endif
