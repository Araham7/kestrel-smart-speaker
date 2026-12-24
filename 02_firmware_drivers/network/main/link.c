/* TCP link to the NUC: one socket, framed messages (proto.h).
 *   link_task (core 1): connect -> HELLO -> loop { mic chunks, heartbeat }
 *   rx_task   (core 1): read frames -> SPK_PCM into speaker buffer, CMD -> device
 * Reconnects forever. TCP flow control paces the server's speaker audio:
 * when the speaker buffer is full, rx_task blocks, the TCP window closes,
 * and the server's send() waits.
 */
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "esp_log.h"
#include "lwip/sockets.h"
#include "lwip/netdb.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "link.h"
#include "esp_timer.h"
#include "proto.h"
#include "device.h"
#include "audio.h"
#include "wifi.h"
#include "ota_update.h"
#include "app_config.h"

static const char *TAG = "link";
static volatile int s_sock = -1;
static volatile int s_broken;
static SemaphoreHandle_t s_tx_lock;
static uint16_t s_tx_seq;

int link_is_up(void) { return s_sock >= 0 && !s_broken; }

static int send_all(int s, const void *p, size_t n)
{
    const uint8_t *b = p;
    while (n) {
        int w = send(s, b, n, 0);
        if (w <= 0) return -1;
        b += w; n -= (size_t)w;
    }
    return 0;
}

static int recv_all(int s, void *p, size_t n)
{
    uint8_t *b = p;
    while (n) {
        int r = recv(s, b, n, 0);
        if (r <= 0) return -1;
        b += r; n -= (size_t)r;
    }
    return 0;
}

static int link_send_flags(uint8_t type, uint8_t flags, const void *data, size_t len);
int link_send(uint8_t type, const void *data, size_t len) { return link_send_flags(type, 0, data, len); }

static int link_send_flags(uint8_t type, uint8_t flags, const void *data, size_t len)
{
    int s = s_sock;
    if (s < 0 || s_broken) return -1;
    proto_hdr_t h = { .magic = PROTO_MAGIC, .type = type, .flags = flags, .len = (uint32_t)len };
    int rc = 0;
    xSemaphoreTake(s_tx_lock, portMAX_DELAY);
    h.seq = s_tx_seq++;
    if (send_all(s, &h, sizeof h) || (len && send_all(s, data, len))) rc = -1;
    xSemaphoreGive(s_tx_lock);
    if (rc) s_broken = 1;
    return rc;
}

void link_log(const char *fmt, ...)
{
    char msg[200];
    va_list ap; va_start(ap, fmt);
    int n = vsnprintf(msg, sizeof msg, fmt, ap);
    va_end(ap);
    if (n < 0) return;
    if (n >= (int)sizeof msg) n = sizeof msg - 1;
    ESP_LOGI(TAG, "%s", msg);
    link_send(MSG_LOG, msg, (size_t)n);
}

static int connect_server(void)
{
    char port[8];
    snprintf(port, sizeof port, "%u", g_cfg.server_port);
    struct addrinfo hints = { .ai_family = AF_INET, .ai_socktype = SOCK_STREAM }, *res = NULL;
    if (getaddrinfo(g_cfg.server_host, port, &hints, &res) != 0 || !res) return -1;
    int s = socket(res->ai_family, res->ai_socktype, 0);
    if (s < 0) { freeaddrinfo(res); return -1; }
    if (connect(s, res->ai_addr, res->ai_addrlen) != 0) { close(s); freeaddrinfo(res); return -1; }
    freeaddrinfo(res);
    int one = 1;
    setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);       /* small frames go now */
    setsockopt(s, SOL_SOCKET, SO_KEEPALIVE, &one, sizeof one);
    return s;
}

/* ---------------- multi-room sync ----------------
 * SPK_SYNC says "the first sample of this chunk must play at device time T".
 * We know when a sample appended now would play (audio_spk_next_play_us), so
 *   err = T - would_play
 *   err >  +SYNC_HARD_US : we are early  -> insert err of silence first
 *   err <  -SYNC_HARD_US : we are late   -> drop the first |err| of the chunk
 *   small |err| > SYNC_SOFT_US : clock drift -> drop / repeat 1 sample every 400 samples
 *                                 (0.25 % speed change, not audible)
 */
#define SYNC_HARD_US  20000
#define SYNC_SOFT_US   1000
volatile int32_t  g_sync_err_us;                   /* last measured error (heartbeat) */
volatile uint32_t g_sync_chunks, g_sync_hard, g_sync_soft;

static void spk_put(const uint8_t *p, size_t n)
{
    size_t off = 0;                                  /* blocks when full -> TCP backpressure */
    while (off < n) off += xStreamBufferSend(g_spk_sb, p + off, n - off, pdMS_TO_TICKS(2000));
}

static int sync_chunk(int s, uint32_t left, uint8_t *payload, size_t cap)
{
    int64_t play_at;
    if (left < 8 || recv_all(s, &play_at, 8)) return -1;
    left -= 8;
    uint32_t fs = g_spk_rate;
    int64_t err = play_at - audio_spk_next_play_us();
    g_sync_err_us = (int32_t)(err > INT32_MAX ? INT32_MAX : err < INT32_MIN ? INT32_MIN : err);
    g_sync_chunks++;
    int64_t drop = 0, soft = 0;                      /* soft: +n repeat, -n drop, every 400 */
    if (err > SYNC_HARD_US) {                        /* early: silence first (max 1 s) */
        static const uint8_t zeros[512];
        int64_t z = (err > 1000000 ? 1000000 : err) * fs / 1000000 * 2;
        g_sync_hard++;
        while (z > 0) { size_t k = z > (int64_t)sizeof zeros ? sizeof zeros : (size_t)z; spk_put(zeros, k); z -= k; }
    } else if (err < -SYNC_HARD_US) {
        drop = (-err) * fs / 1000000 * 2;            /* bytes to throw away */
        g_sync_hard++;
    } else if (err > SYNC_SOFT_US || err < -SYNC_SOFT_US) {
        soft = err > 0 ? 1 : -1;
        g_sync_soft++;
    }
    while (left) {
        uint32_t n = left > cap ? (uint32_t)cap : left;
        n &= ~1u;
        if (!n) n = left;
        if (recv_all(s, payload, n)) return -1;
        left -= n;
        uint32_t o = 0;
        if (drop > 0) { o = drop >= n ? n : (uint32_t)drop; drop -= o; }
        if (o >= n) continue;
        if (soft) {                                  /* walk in 400-sample steps */
            const int16_t *x = (const int16_t *)(payload + o);
            uint32_t ns = (n - o) / 2;
            for (uint32_t i = 0; i < ns; i += 400) {
                uint32_t k = ns - i < 400 ? ns - i : 400;
                if (soft < 0) { spk_put((const uint8_t *)(x + i), (k - 1) * 2); }       /* drop last */
                else { spk_put((const uint8_t *)(x + i), k * 2); spk_put((const uint8_t *)(x + i + k - 1), 2); }
            }
        } else {
            spk_put(payload + o, n - o);
        }
    }
    return 0;
}

static void rx_task(void *arg)
{
    (void)arg;
    static uint8_t payload[4096];
    static char ack[1200];
    for (;;) {
        int s = s_sock;
        if (s < 0 || s_broken) { vTaskDelay(pdMS_TO_TICKS(50)); continue; }

        proto_hdr_t h;
        if (recv_all(s, &h, sizeof h) || h.magic != PROTO_MAGIC || h.len > PROTO_MAX_PAYLOAD) {
            s_broken = 1; continue;
        }
        uint32_t left = h.len;
        if (h.type == MSG_SPK_PCM) {                 /* stream straight into speaker buffer */
            while (left) {
                uint32_t n = left > sizeof payload ? sizeof payload : left;
                if (recv_all(s, payload, n)) { s_broken = 1; break; }
                left -= n;
                size_t off = 0;                      /* blocks when full -> TCP backpressure */
                while (off < n) off += xStreamBufferSend(g_spk_sb, payload + off, n - off,
                                                         pdMS_TO_TICKS(2000));
            }
        } else if (h.type == MSG_SPK_SYNC) {
            if (sync_chunk(s, left, payload, sizeof payload)) s_broken = 1;
        } else if (h.type == MSG_TIME && left == 8) {   /* clock sync ping: answer at once */
            int64_t t[2];
            if (recv_all(s, &t[0], 8)) { s_broken = 1; continue; }
            t[1] = esp_timer_get_time();
            link_send(MSG_TIME, t, sizeof t);
        } else if (h.type == MSG_CMD && left < sizeof payload) {
            if (recv_all(s, payload, left)) { s_broken = 1; continue; }
            device_handle_cmd((const char *)payload, left, ack, sizeof ack);
            link_send(MSG_ACK, ack, strlen(ack));
        } else {                                     /* unknown / too big: skip it */
            while (left) {
                uint32_t n = left > sizeof payload ? sizeof payload : left;
                if (recv_all(s, payload, n)) { s_broken = 1; break; }
                left -= n;
            }
        }
    }
}

static void link_task(void *arg)
{
    (void)arg;
    static uint8_t mic[MIC_CHUNK_BYTES];
    static char js[1024];
    for (;;) {
        while (!wifi_wait_connected(1000)) { }
        ESP_LOGI(TAG, "connecting to %s:%u", g_cfg.server_host, g_cfg.server_port);
        int s = connect_server();
        if (s < 0) { ESP_LOGW(TAG, "connect failed, retry in 2 s"); vTaskDelay(pdMS_TO_TICKS(2000)); continue; }

        xStreamBufferReset(g_mic_sb);                /* don't send stale audio */
        s_broken = 0;
        s_sock = s;
        device_hello_json(js, sizeof js);
        link_send(MSG_HELLO, js, strlen(js));
        ota_mark_good_if_pending();                  /* we reached the server: firmware OK */
        ESP_LOGI(TAG, "link up");

        TickType_t next_hb = xTaskGetTickCount() + pdMS_TO_TICKS(HEARTBEAT_MS);
        while (!s_broken) {
            size_t n = xStreamBufferReceive(g_mic_sb, mic, sizeof mic, pdMS_TO_TICKS(100));
            if (n) link_send_flags(MSG_MIC_PCM, g_dsp_status.vad ? PROTO_FLAG_SPEECH : 0, mic, n);
            if ((int32_t)(xTaskGetTickCount() - next_hb) >= 0) {
                next_hb += pdMS_TO_TICKS(HEARTBEAT_MS);
                device_heartbeat_json(js, sizeof js);
                link_send(MSG_HEARTBEAT, js, strlen(js));
            }
        }
        ESP_LOGW(TAG, "link down, reconnecting");
        s_sock = -1;
        shutdown(s, SHUT_RDWR);
        close(s);
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}

void link_start(void)
{
    s_tx_lock = xSemaphoreCreateMutex();
    xTaskCreatePinnedToCore(link_task, "link", 6144, NULL, 8, NULL, 1);
    xTaskCreatePinnedToCore(rx_task,   "link_rx", 6144, NULL, 9, NULL, 1);
}
