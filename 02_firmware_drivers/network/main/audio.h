#ifndef AUDIO_H
#define AUDIO_H
#include <stdint.h>
#include <stddef.h>
#include "freertos/FreeRTOS.h"
#include "freertos/stream_buffer.h"

extern StreamBufferHandle_t g_mic_sb;    /* s16 mono 16 kHz, audio -> network (after DSP) */
extern StreamBufferHandle_t g_spk_sb;    /* s16 mono, network -> speaker      */
extern volatile int      g_mic_on;       /* stream mic to server?             */
enum { MIC_MODE_ALL = 0, MIC_MODE_VAD = 1, MIC_MODE_WAKE = 2 };
extern volatile int      g_mic_mode;     /* all frames | only speech | only after on-device wake */
extern volatile int      g_volume;       /* 0..100                            */
extern volatile uint32_t g_spk_rate;
extern volatile uint32_t g_spk_underruns;

/* Layer-3 DSP status (updated every 16 ms frame) */
typedef struct {
    volatile int   vad;
    volatile float erle_db, agc_gain_db, noise_dbfs, out_dbfs;
    volatile int   aec_on, ns_on, agc_on;
    volatile int   aec_delay;            /* samples, from calibration (-1 = not calibrated) */
    volatile int   far_active;
    volatile uint32_t dsp_us;            /* last frame processing time */
} audio_dsp_status_t;
extern audio_dsp_status_t g_dsp_status;

int  audio_start(int volume, uint32_t spk_rate);   /* call on core 0 */
int  audio_set_spk_rate(uint32_t fs);              /* 0 ok, <0 error */
void audio_spk_flush(void);
void audio_beep(void);
void audio_calibrate(void);                        /* chirp -> measure echo delay */
void audio_dsp_enable(int aec, int ns, int agc);   /* -1 = leave unchanged */
uint32_t audio_mic_drops(void);
uint32_t audio_dma_errors(void);
/* multi-room sync: time (esp_timer us) at which a sample appended now would play */
int64_t audio_spk_next_play_us(void);
#endif
