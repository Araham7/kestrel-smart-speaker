/* Layer 3 Audio DSP - fixed sizes (no malloc anywhere in this library)
 * One "frame" = 256 samples @ 16 kHz = 16 ms = exactly one mic DMA buffer
 * of the Layer-2 driver, so the firmware can hand each DMA buffer straight in.
 */
#ifndef DSP_CONFIG_H
#define DSP_CONFIG_H

#define DSP_FS            16000          /* sample rate (Hz)                    */
#define DSP_FRAME         256            /* samples per frame (hop)             */
#define DSP_FFT_N         512            /* FFT size = 2 x hop (50 % overlap)   */
#define DSP_BINS          (DSP_FFT_N / 2 + 1)   /* 257 frequency bins, 31.25 Hz each */

#ifndef DSP_AEC_MAX_TAPS
#define DSP_AEC_MAX_TAPS  1024           /* longest echo tail the AEC can model (64 ms) */
#endif
#ifndef DSP_AEC_MAX_DELAY
#define DSP_AEC_MAX_DELAY 4096           /* max bulk delay speaker->mic (256 ms) */
#endif

#ifndef DSP_PI
#define DSP_PI 3.14159265358979323846f
#endif
#endif
