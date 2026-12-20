#include "wake.h"
#include <stdio.h>
#include <string.h>
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "ww_detect.h"
#include "proto.h"
#include "link.h"

static const char *TAG = "wake";

StreamBufferHandle_t g_ww_sb;
volatile int g_wake_on = 1;
volatile uint32_t g_wake_count;
static volatile float s_new_thr = -1;
static volatile int   s_reset;
static volatile float s_peak;                  /* max score since last heartbeat */

/* gate state (times in ms, from esp_timer) */
static volatile int64_t s_gate_until, s_gate_hard;

static int64_t now_ms(void) { return esp_timer_get_time() / 1000; }

void wake_gate_set(int open)
{
    int64_t t = now_ms();
    if (open) { s_gate_until = t + WAKE_GATE_MS; s_gate_hard = t + WAKE_GATE_MAX_MS; }
    else      { s_gate_until = s_gate_hard = 0; }
}

int wake_gate_open(int vad_now)
{
    int64_t t = now_ms();
    if (t >= s_gate_until || t >= s_gate_hard) return 0;
    if (vad_now) {                             /* still talking: extend, up to the hard limit */
        int64_t u = t + WAKE_GATE_HOLD_MS;
        if (u > s_gate_until) s_gate_until = u;
    }
    return 1;
}

void wake_set(int on, float threshold)
{
    if (on >= 0) { g_wake_on = on; s_reset = 1; }
    if (threshold > 0) s_new_thr = threshold;
}

int wake_json(char *buf, int n)
{
    float p = s_peak; s_peak = 0;
    return snprintf(buf, n, "{\"on\":%d,\"phrase\":\"%s\",\"thr\":%.3f,\"peak\":%.3f,\"count\":%lu}",
                    g_wake_on, ww_phrase(), (double)ww_threshold(), (double)p,
                    (unsigned long)g_wake_count);
}

static void wake_task(void *arg)
{
    (void)arg;
    static int16_t buf[256];
    ww_init(NULL);
    ESP_LOGI(TAG, "on-device wake word \"%s\", threshold %.3f", ww_phrase(), (double)ww_threshold());
    for (;;) {
        size_t n = xStreamBufferReceive(g_ww_sb, buf, sizeof buf, portMAX_DELAY) / sizeof(int16_t);
        if (s_new_thr > 0) { ww_set_threshold(s_new_thr); s_new_thr = -1; }
        if (s_reset) { ww_reset(); s_reset = 0; }
        if (!g_wake_on || !n) continue;
        int64_t t0 = esp_timer_get_time();
        int fired = ww_process(buf, (int)n);
        float sc = ww_peak_score();
        if (sc > s_peak) s_peak = sc;
        if (fired) {
            g_wake_count++;
            wake_gate_set(1);                  /* privacy mode: start streaming now */
            char js[128];
            int len = snprintf(js, sizeof js, "{\"score\":%.3f,\"phrase\":\"%s\",\"us\":%lld}",
                               (double)ww_last_score(), ww_phrase(), (long long)(esp_timer_get_time() - t0));
            link_send(MSG_WAKE, js, (size_t)len);
            ESP_LOGI(TAG, "WAKE %s", js);
        }
    }
}

int wake_start(void)
{
    g_ww_sb = xStreamBufferCreate(4096, 2);    /* 128 ms of audio slack */
    if (!g_ww_sb) return -1;
    /* core 0, below Wi-Fi/lwIP and the speaker task: the detector may lag a few frames,
     * it never steals time from the DSP on core 1 */
    return xTaskCreatePinnedToCore(wake_task, "wake", 4096, NULL, 4, NULL, 0) == pdPASS ? 0 : -2;
}
