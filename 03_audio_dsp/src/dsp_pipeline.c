#include <math.h>
#include <string.h>
#include "dsp_pipeline.h"

void dsp_default_cfg(dsp_cfg_t *c)
{
    c->hpf_hz = 100.0f;
    c->aec_enable = 1; c->aec_taps = 512; c->aec_delay = 0; c->aec_mu = 0.5f; c->res_overest = 8.0f;
    c->ns_enable = 1;  c->ns_floor_db = -18.0f;
    c->agc_enable = 1; c->agc_target_dbfs = -20.0f; c->agc_max_gain_db = 24.0f;
}

void dsp_init(dsp_t *d, const dsp_cfg_t *c)
{
    memset(d, 0, sizeof *d);
    d->cfg = *c;
    dsp_hpf_init(&d->hpf_mic, c->hpf_hz, DSP_FS);
    dsp_hpf_init(&d->hpf_ref, c->hpf_hz, DSP_FS);
    dsp_aec_init(&d->aec, c->aec_taps, c->aec_delay, c->aec_mu);
    dsp_ns_init(&d->ns, c->ns_floor_db, c->ns_enable);
    dsp_vad_init(&d->vad);
    dsp_agc_init(&d->agc, c->agc_target_dbfs, c->agc_max_gain_db, c->agc_enable);
}

static float level_dbfs(const float *x, int n)
{
    float e = 0.0f;
    for (int i = 0; i < n; i++) e += x[i] * x[i];
    return 10.0f * log10f(e / (float)n + 1e-12f);
}

void dsp_process(dsp_t *d, const int16_t *mic, const int16_t *ref, int16_t *out, dsp_info_t *info)
{
    const int H = DSP_FRAME;
    const float k = 1.0f / 32768.0f;
    for (int i = 0; i < H; i++) d->m[i] = (float)mic[i] * k;
    dsp_hpf_run(&d->hpf_mic, d->m, H);

    if (d->cfg.aec_enable) {
        if (ref) for (int i = 0; i < H; i++) d->r[i] = (float)ref[i] * k;
        else     memset(d->r, 0, sizeof d->r);              /* speaker silent */
        dsp_hpf_run(&d->hpf_ref, d->r, H);
        dsp_aec_run(&d->aec, d->m, d->r, H);
        /* residual echo left after AEC ~ echo estimate / ERLE. NLMS leaves an uneven,
           partly non-linear residual, so over-estimate it (res_overest) and never
           assume better than -17 dB. */
        float erle = powf(10.0f, d->aec.erle_db / 10.0f);
        float leak = d->cfg.res_overest / (erle > 1.0f ? erle : 1.0f);
        d->ns.echo_leak = leak < 0.02f ? 0.02f : (leak > 1.0f ? 1.0f : leak);
    }
    float in_db = level_dbfs(d->m, H);

    dsp_ns_run(&d->ns, d->m, d->cfg.aec_enable ? d->aec.yf : NULL, d->o, d->vad.speech);
    int far = d->cfg.aec_enable && d->aec.far_active;
    int speech = dsp_vad_update(&d->vad, d->ns.llr_mean, in_db, far);
    /* AGC learns only from clean near-end speech: while the speaker plays, hold the gain
       (otherwise it would turn up the residual echo) */
    dsp_agc_run(&d->agc, d->o, H, speech && !far);

    for (int i = 0; i < H; i++) {
        float v = d->o[i] * 32767.0f;
        if (v > 32767.0f) v = 32767.0f;
        if (v < -32768.0f) v = -32768.0f;
        out[i] = (int16_t)lrintf(v);
    }
    if (info) {
        info->vad = speech;
        info->vad_llr = d->ns.llr_mean;
        info->in_dbfs = in_db;
        info->out_dbfs = level_dbfs(d->o, H);
        info->noise_dbfs = d->ns.noise_dbfs;
        info->agc_gain_db = d->agc.gain_db;
        info->aec_erle_db = d->cfg.aec_enable ? d->aec.erle_db : 0.0f;
        info->aec_double_talk = d->aec.double_talk;
        info->far_active = far;
    }
}
