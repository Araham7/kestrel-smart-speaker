/* Radix-2 complex FFT, in place, fixed size DSP_FFT_N (512).
 * Own implementation: no CMSIS / esp-dsp / FFTW dependency. */
#ifndef DSP_FFT_H
#define DSP_FFT_H
#include "dsp_config.h"

typedef struct { float re, im; } cpx_t;

typedef struct {
    cpx_t    tw[DSP_FFT_N / 2];      /* twiddles e^(-j 2 pi k / N)  */
    unsigned short rev[DSP_FFT_N];   /* bit-reversal permutation    */
} dsp_fft_t;

void dsp_fft_init(dsp_fft_t *f);
void dsp_fft(const dsp_fft_t *f, cpx_t *x);    /* forward  */
void dsp_ifft(const dsp_fft_t *f, cpx_t *x);   /* inverse, includes 1/N */
#endif
