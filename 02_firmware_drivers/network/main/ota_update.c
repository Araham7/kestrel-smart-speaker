/* OTA over plain HTTP from the NUC + rollback protection.
 *
 * Flash layout (partitions.csv): ota_0 and ota_1 slots, otadata says which
 * one boots. Update always goes into the slot we are NOT running from:
 *   download -> esp_ota_write() -> esp_ota_end() (image checks)
 *   -> esp_ota_set_boot_partition() -> reboot
 * New image boots as PENDING_VERIFY. If it reaches the server it marks itself
 * VALID; if it crashes/resets before that, the bootloader rolls back
 * (CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE).
 */
#include <string.h>
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_http_client.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "ota_update.h"
#include "link.h"

static const char *TAG = "ota";
static volatile int s_running;
static char s_url[256];

static void ota_task(void *arg)
{
    (void)arg;
    const esp_partition_t *dst = esp_ota_get_next_update_partition(NULL);
    esp_http_client_config_t hc = { .url = s_url, .timeout_ms = 15000 };
    esp_http_client_handle_t cl = esp_http_client_init(&hc);
    esp_ota_handle_t oh = 0;
    static char buf[4096];
    int total = 0, len, last_pct = -1, ok = 0;

    link_log("ota: downloading %s -> %s", s_url, dst ? dst->label : "?");
    if (!dst || !cl) goto out;
    if (esp_http_client_open(cl, 0) != ESP_OK) { link_log("ota: http open failed"); goto out; }
    int clen = esp_http_client_fetch_headers(cl);
    int status = esp_http_client_get_status_code(cl);
    if (status != 200) { link_log("ota: http status %d", status); goto out; }
    if (esp_ota_begin(dst, OTA_SIZE_UNKNOWN, &oh) != ESP_OK) { link_log("ota: begin failed"); goto out; }

    while ((len = esp_http_client_read(cl, buf, sizeof buf)) > 0) {
        if (esp_ota_write(oh, buf, len) != ESP_OK) { link_log("ota: flash write failed"); goto out; }
        total += len;
        if (clen > 0) {
            int pct = (int)((int64_t)total * 100 / clen);
            if (pct / 10 != last_pct / 10) { last_pct = pct; link_log("ota: %d%% (%d bytes)", pct, total); }
        }
    }
    if (len < 0) { link_log("ota: read error"); goto out; }
    if (esp_ota_end(oh) != ESP_OK) { oh = 0; link_log("ota: image invalid"); goto out; }
    oh = 0;
    if (esp_ota_set_boot_partition(dst) != ESP_OK) { link_log("ota: set boot failed"); goto out; }
    ok = 1;
    link_log("ota: done, %d bytes, rebooting into %s", total, dst->label);

out:
    if (oh) esp_ota_abort(oh);
    if (cl) { esp_http_client_close(cl); esp_http_client_cleanup(cl); }
    if (ok) { vTaskDelay(pdMS_TO_TICKS(500)); esp_restart(); }
    s_running = 0;
    vTaskDelete(NULL);
}

int ota_start(const char *url)
{
    if (s_running || !url || !*url) return -1;
    strncpy(s_url, url, sizeof s_url - 1);
    s_running = 1;
    if (xTaskCreatePinnedToCore(ota_task, "ota", 8192, NULL, 5, NULL, 1) != pdPASS) {
        s_running = 0; return -1;
    }
    return 0;
}

void ota_mark_good_if_pending(void)
{
    esp_ota_img_states_t st;
    if (esp_ota_get_state_partition(esp_ota_get_running_partition(), &st) == ESP_OK &&
        st == ESP_OTA_IMG_PENDING_VERIFY) {
        esp_ota_mark_app_valid_cancel_rollback();
        ESP_LOGI(TAG, "new firmware confirmed (rollback cancelled)");
        link_log("ota: new firmware confirmed valid");
    }
}

static void reboot_task(void *arg)
{
    vTaskDelay(pdMS_TO_TICKS((uint32_t)(uintptr_t)arg));
    esp_restart();
}

void ota_schedule_reboot(uint32_t ms)
{
    xTaskCreate(reboot_task, "reboot", 2048, (void *)(uintptr_t)ms, 5, NULL);
}
