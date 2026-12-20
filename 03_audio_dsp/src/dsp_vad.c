#include "dsp_vad.h"

void dsp_vad_init(dsp_vad_t *v)
{
    v->threshold    = 0.5f;
    v->threshold_far = 40.0f;
    v->onset_frames = 2;      /* 32 ms: ignores single clicks          */
    v->hang_frames  = 15;     /* 240 ms: don't chop word endings/pauses */
    v->min_dbfs     = -65.0f;
    v->run = v->hang = v->speech = 0;
    v->llr = 0.0f;
}

int dsp_vad_update(dsp_vad_t *v, float llr, float dbfs, int far_active)
{
    /* light smoothing across frames: a 16 ms noise spike rarely survives it */
    v->llr = 0.5f * v->llr + 0.5f * llr;
    float thr = far_active ? v->threshold_far : v->threshold;
    int frame_speech = (v->llr > thr) && (dbfs > v->min_dbfs);
    if (frame_speech) {
        if (++v->run >= v->onset_frames) { v->speech = 1; v->hang = v->hang_frames; }
    } else {
        v->run = 0;
        if (v->hang > 0) v->hang--;
        else v->speech = 0;
    }
    return v->speech;
}
