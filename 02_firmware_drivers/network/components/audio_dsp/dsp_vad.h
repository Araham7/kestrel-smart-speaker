/* Voice Activity Detector: statistical likelihood-ratio test (Sohn, Kim & Sung, 1999)
 * using the per-bin SNRs that the noise suppressor already computes, plus an energy
 * gate and hangover. One decision per 16 ms frame. */
#ifndef DSP_VAD_H
#define DSP_VAD_H

typedef struct {
    float threshold;       /* mean LLR above this -> speech-like frame        */
    float threshold_far;   /* stricter threshold while the speaker is playing:
                              residual echo after AEC still looks a bit like speech */
    int   onset_frames;    /* consecutive speech-like frames needed to start  */
    int   hang_frames;     /* frames to stay "speech" after it stops          */
    float min_dbfs;        /* frames quieter than this are never speech       */
    int   run, hang, speech;
    float llr;             /* smoothed mean LLR (for logging)                 */
} dsp_vad_t;

void dsp_vad_init(dsp_vad_t *v);
/* llr_mean: from dsp_ns, frame_dbfs: input level, far_active: speaker playing.
 * Returns 1 = speech. */
int  dsp_vad_update(dsp_vad_t *v, float llr_mean, float frame_dbfs, int far_active);
#endif
