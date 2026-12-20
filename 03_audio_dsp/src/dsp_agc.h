/* Automatic Gain Control: brings speech to a target level, only adapts while the
 * VAD says "speech" (so background noise is not pumped up), smooth gain ramps,
 * soft limiter against clipping. */
#ifndef DSP_AGC_H
#define DSP_AGC_H

typedef struct {
    float target_dbfs;     /* desired speech RMS level, e.g. -20 dBFS */
    float max_gain_db;     /* never amplify more than this (+30 dB)   */
    float min_gain_db;     /* never attenuate more than this (-10 dB) */
    float attack_db;       /* max gain decrease per frame (loud -> fast)  */
    float release_db;      /* max gain increase per frame (quiet -> slow) */
    float gain_db;         /* current gain */
    float speech_dbfs;     /* smoothed speech level */
    int   enabled;
} dsp_agc_t;

void dsp_agc_init(dsp_agc_t *g, float target_dbfs, float max_gain_db, int enabled);
void dsp_agc_run(dsp_agc_t *g, float *buf, int n, int speech);
#endif
