/* On-device wake word task (components/wakeword) + the "wake gate" privacy mode.
 *
 *   mic_task (core 1) --g_ww_sb--> wake_task (core 0, low prio) --MSG_WAKE--> server
 *
 * mic_mode "wake": NOTHING is streamed to the server until the wake word fires on the chip.
 * Then the gate opens for WAKE_GATE_MS (kept open while the VAD hears speech, max
 * WAKE_GATE_MAX_MS). The server can close it early ("mic_gate": false) or open it for
 * push-to-talk ("mic_gate": true).
 */
#ifndef WAKE_H
#define WAKE_H
#include <stdint.h>
#include "freertos/FreeRTOS.h"
#include "freertos/stream_buffer.h"

#define WAKE_GATE_MS      4000   /* open time after wake when nobody speaks */
#define WAKE_GATE_HOLD_MS 1000   /* stay open this long after the last speech frame */
#define WAKE_GATE_MAX_MS  10000  /* hard limit for one command */

extern StreamBufferHandle_t g_ww_sb;     /* DSP output copy for the detector (NULL = off) */
extern volatile int g_wake_on;           /* detector running? */
extern volatile uint32_t g_wake_count;   /* detections since boot */

int  wake_start(void);                   /* create buffer + task; call after audio_start */
void wake_set(int on, float threshold);  /* on: -1 = unchanged; threshold <= 0 = unchanged */
int  wake_json(char *buf, int n);        /* {"on":..,"phrase":..,"thr":..,"peak":..,"count":..} */

/* gate used by mic_task in mic_mode "wake" */
int  wake_gate_open(int vad_now);        /* 1 = stream this frame */
void wake_gate_set(int open);            /* server / push-to-talk */
#endif
