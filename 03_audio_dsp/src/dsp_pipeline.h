/* Layer 3 pipeline: one call per 16 ms frame.
 *
 *   mic ─► HPF ─► AEC(ref) ─► NS + residual-echo suppression ─► AGC ─► out   (+ VAD)
 *   ref ─► HPF ─┘      └── echo estimate ──┘
 *   (ref = exactly what the speaker played, same 16 kHz clock)
 */
#ifndef DSP_PIPELINE_H
#define DSP_PIPELINE_H
#include <stdint.h>
#include "dsp_config.h"
#include "dsp_hpf.h"
#include "dsp_aec.h"
#include "dsp_ns.h"
#include "dsp_vad.h"
#include "dsp_agc.h"

typedef struct {
    float hpf_hz;            /* 100  */
    int   aec_enable;        /* 1    */
    int   aec_taps;          /* 512 (32 ms tail); ESP32: 256..512, NUC: 1024 */
    int   aec_delay;         /* bulk delay speaker->mic in samples (measure it!) */
    float aec_mu;            /* 0.5  */
    float res_overest;       /* residual-echo over-estimation factor (8)  */
    int   ns_enable;         /* 1    */
    float ns_floor_db;       /* -18  */
    int   agc_enable;        /* 1    */
    float agc_target_dbfs;   /* -20  */
    float agc_max_gain_db;   /* +24  */
} dsp_cfg_t;

typedef struct {
    int   vad;               /* 1 = speech in this frame */
    float vad_llr;
    float in_dbfs, out_dbfs;
    float noise_dbfs;
    float agc_gain_db;
    float aec_erle_db;
    int   aec_double_talk;
    int   far_active;        /* speaker was playing during this frame */
} dsp_info_t;

typedef struct {
    dsp_cfg_t  cfg;
    dsp_hpf_t  hpf_mic, hpf_ref;
    dsp_aec_t  aec;
    dsp_ns_t   ns;
    dsp_vad_t  vad;
    dsp_agc_t  agc;
    float      m[DSP_FRAME], r[DSP_FRAME], o[DSP_FRAME];
} dsp_t;                     /* ~25 KB with 1024 AEC taps: allocate statically */

void dsp_default_cfg(dsp_cfg_t *c);
void dsp_init(dsp_t *d, const dsp_cfg_t *c);
/* mic, out: DSP_FRAME samples. ref may be NULL (no echo cancellation that frame). */
void dsp_process(dsp_t *d, const int16_t *mic, const int16_t *ref, int16_t *out, dsp_info_t *info);
#endif
