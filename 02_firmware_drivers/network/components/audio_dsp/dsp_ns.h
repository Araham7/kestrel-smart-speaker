/* Noise Suppressor + Residual Echo Suppressor
 *   STFT: 512-pt FFT, hop 256 (50 % overlap), sqrt-Hann analysis & synthesis
 *   noise PSD: learnt at start, updated only in confident noise frames, fast drop to minima
 *   residual echo: AEC's echo estimate spectrum |Y|^2 x leak is added to the "noise"
 *   gain: decision-directed Wiener (Ephraim & Malah 1984), floor e.g. -18 dB
 *   VAD feature: Sohn log-likelihood ratio, averaged over 312..4000 Hz
 * Adds one frame (256 samples = 16 ms) of latency. */
#ifndef DSP_NS_H
#define DSP_NS_H
#include "dsp_config.h"
#include "dsp_fft.h"

typedef struct {
    float inbuf[DSP_FFT_N];        /* last 512 input samples              */
    float olap[DSP_FRAME];         /* overlap-add tail                    */
} dsp_stft_t;

typedef struct {
    dsp_fft_t  fft;
    float      win[DSP_FFT_N];
    dsp_stft_t st;                 /* main signal                          */
    dsp_stft_t est;                /* echo estimate (analysis only)        */
    float S[DSP_BINS];             /* smoothed power                       */
    float N[DSP_BINS];             /* noise power estimate                 */
    float G[DSP_BINS];             /* current gain (exported for shadow processing) */
    float P_prev[DSP_BINS];
    float gmin, alpha_dd;
    float echo_leak;               /* residual echo = leak * |Y|^2          */
    int   frames, enabled;
    float llr_mean, noise_dbfs;
    cpx_t X[DSP_FFT_N], Y[DSP_FFT_N];
} dsp_ns_t;

void dsp_ns_init(dsp_ns_t *s, float floor_db, int enabled);
/* in/out: DSP_FRAME samples. echo: AEC echo estimate for the same frame, or NULL.
 * speech_prev: last VAD decision. */
void dsp_ns_run(dsp_ns_t *s, const float *in, const float *echo, float *out, int speech_prev);

/* Test helper ("shadow" processing): apply gains G of another NS instance to a
 * different signal through its own STFT state -> lets us measure speech and
 * noise separately. */
void dsp_stft_apply(const dsp_ns_t *ref_ns, dsp_stft_t *st, const float *in, float *out);
#endif
