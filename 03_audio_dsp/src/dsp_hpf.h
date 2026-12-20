/* 2nd-order Butterworth high-pass (biquad), removes DC offset + mains hum
 * region below the cutoff (default 100 Hz). Direct Form I. */
#ifndef DSP_HPF_H
#define DSP_HPF_H

typedef struct {
    float b0, b1, b2, a1, a2;     /* normalised so a0 = 1 */
    float x1, x2, y1, y2;         /* state                */
} dsp_hpf_t;

void  dsp_hpf_init(dsp_hpf_t *h, float fc_hz, float fs_hz);
void  dsp_hpf_run(dsp_hpf_t *h, float *buf, int n);   /* in place */
#endif
