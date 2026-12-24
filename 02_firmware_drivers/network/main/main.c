/* Stage 8: smart speaker firmware (ESP-IDF v5.x)
 *   audio  : Stage 6 I2S DMA + interrupts (mic I2S0 16 kHz, speaker I2S1 via APLL)
 *   dsp    : Layer-3 pipeline on every mic frame (HPF, AEC, NS, VAD, AGC)
 *   network: Wi-Fi STA + one TCP link to the NUC (proto.h)
 *   device : NVS settings, identity, health, remote commands
 *   ota    : HTTP OTA into the other slot + rollback protection
 *
 * Boot chain: ROM -> 2nd-stage bootloader (0x1000) -> partition table (0x8000)
 *   -> otadata says ota_0 or ota_1 -> this app_main().
 */
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "device.h"
#include "audio.h"
#include "wake.h"
#include "prov.h"
#include "wifi.h"
#include "link.h"

static const char *TAG = "main";

void app_main(void)                  /* runs on core 0 -> audio IRQ mapped to core 0 */
{
    device_init();                   /* NVS, settings, boot counter */

    /* Audio BEFORE Wi-Fi: we grab a free CPU interrupt first and do the APLL
       setup before the Wi-Fi PHY starts using the analog bus. */
    int r = audio_start(g_cfg.volume, g_cfg.spk_rate);
    if (r != 0) ESP_LOGE(TAG, "audio_start failed (%d)", r);
    /* audio_start plays the boot chirp itself (also measures the echo delay) */

    if (r == 0 && wake_start() != 0) ESP_LOGE(TAG, "wake word task failed");
    int setup = prov_needed_at_boot();              /* no Wi-Fi yet / BOOT button held */
    wifi_start(g_cfg.wifi_ssid, g_cfg.wifi_pass);
    if (setup || !wifi_wait_connected(PROV_FALLBACK_S * 1000)) {
        prov_start(!setup);                          /* phone setup page; restarts after Save */
        return;
    }
    link_start();
    ESP_LOGI(TAG, "running");
}
