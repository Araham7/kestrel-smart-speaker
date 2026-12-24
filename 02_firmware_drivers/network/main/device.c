#include <stdio.h>
#include <string.h>
#include "esp_log.h"
#include "esp_system.h"
#include "esp_mac.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "esp_app_desc.h"
#include "esp_idf_version.h"
#include "esp_ota_ops.h"
#include "nvs_flash.h"
#include "nvs.h"
#include "cJSON.h"
#include "device.h"
#include "audio.h"
#include "wake.h"
extern volatile int32_t g_sync_err_us;
extern volatile uint32_t g_sync_chunks, g_sync_hard, g_sync_soft;
#include "ww_detect.h"
#include "app_config.h"
#include "ota_update.h"

static const char *TAG = "device";
dev_cfg_t g_cfg;

/* ---------------- NVS ---------------- */
static void load_str(nvs_handle_t h, const char *k, char *dst, size_t n, const char *def)
{
    size_t len = n;
    if (nvs_get_str(h, k, dst, &len) != ESP_OK) { strncpy(dst, def, n - 1); dst[n - 1] = 0; }
}

void device_init(void)
{
    esp_err_t e = nvs_flash_init();
    if (e == ESP_ERR_NVS_NO_FREE_PAGES || e == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());           /* layout changed: start fresh */
        e = nvs_flash_init();
    }
    ESP_ERROR_CHECK(e);

    nvs_handle_t h;
    ESP_ERROR_CHECK(nvs_open("cfg", NVS_READWRITE, &h));
    load_str(h, "ssid", g_cfg.wifi_ssid,   sizeof g_cfg.wifi_ssid,   DEFAULT_WIFI_SSID);
    load_str(h, "pass", g_cfg.wifi_pass,   sizeof g_cfg.wifi_pass,   DEFAULT_WIFI_PASS);
    load_str(h, "host", g_cfg.server_host, sizeof g_cfg.server_host, DEFAULT_SERVER_HOST);
    load_str(h, "name", g_cfg.name,        sizeof g_cfg.name,        DEFAULT_DEVICE_NAME);
    if (nvs_get_u16(h, "port", &g_cfg.server_port) != ESP_OK) g_cfg.server_port = DEFAULT_SERVER_PORT;
    if (nvs_get_u8 (h, "vol",  &g_cfg.volume)      != ESP_OK) g_cfg.volume      = DEFAULT_VOLUME;
    if (nvs_get_u32(h, "rate", &g_cfg.spk_rate)    != ESP_OK) g_cfg.spk_rate    = DEFAULT_SPK_RATE_HZ;
    if (nvs_get_u32(h, "boots",&g_cfg.boot_count)  != ESP_OK) g_cfg.boot_count  = 0;
    g_cfg.boot_count++;
    nvs_set_u32(h, "boots", g_cfg.boot_count);
    nvs_commit(h);
    nvs_close(h);
    ESP_LOGI(TAG, "boot #%lu, name=%s, server=%s:%u", (unsigned long)g_cfg.boot_count,
             g_cfg.name, g_cfg.server_host, g_cfg.server_port);
}

void device_save(void)
{
    nvs_handle_t h;
    if (nvs_open("cfg", NVS_READWRITE, &h) != ESP_OK) return;
    nvs_set_str(h, "ssid", g_cfg.wifi_ssid);
    nvs_set_str(h, "pass", g_cfg.wifi_pass);
    nvs_set_str(h, "host", g_cfg.server_host);
    nvs_set_str(h, "name", g_cfg.name);
    nvs_set_u16(h, "port", g_cfg.server_port);
    nvs_set_u8 (h, "vol",  g_cfg.volume);
    nvs_set_u32(h, "rate", g_cfg.spk_rate);
    nvs_commit(h);
    nvs_close(h);
}

/* ---------------- identity / health ---------------- */
static const char *reset_reason_str(void)
{
    switch (esp_reset_reason()) {
    case ESP_RST_POWERON:  return "power_on";
    case ESP_RST_EXT:      return "external_pin";
    case ESP_RST_SW:       return "software";
    case ESP_RST_PANIC:    return "panic";
    case ESP_RST_INT_WDT:  return "interrupt_watchdog";
    case ESP_RST_TASK_WDT: return "task_watchdog";
    case ESP_RST_WDT:      return "other_watchdog";
    case ESP_RST_DEEPSLEEP:return "deep_sleep";
    case ESP_RST_BROWNOUT: return "brownout";
    default:               return "unknown";
    }
}

static const char *ota_state_str(void)
{
    esp_ota_img_states_t st;
    if (esp_ota_get_state_partition(esp_ota_get_running_partition(), &st) != ESP_OK) return "factory";
    switch (st) {
    case ESP_OTA_IMG_NEW:            return "new";
    case ESP_OTA_IMG_PENDING_VERIFY: return "pending_verify";
    case ESP_OTA_IMG_VALID:          return "valid";
    case ESP_OTA_IMG_INVALID:        return "invalid";
    case ESP_OTA_IMG_ABORTED:        return "aborted";
    default:                         return "undefined";
    }
}

int device_hello_json(char *buf, size_t n)
{
    uint8_t mac[6];
    esp_read_mac(mac, ESP_MAC_WIFI_STA);
    const esp_app_desc_t *app = esp_app_get_description();
    return snprintf(buf, n,
        "{\"name\":\"%s\",\"mac\":\"%02X:%02X:%02X:%02X:%02X:%02X\","
        "\"fw\":\"%s\",\"project\":\"%s\",\"built\":\"%s %s\",\"idf\":\"%s\","
        "\"reset_reason\":\"%s\",\"boot_count\":%lu,"
        "\"partition\":\"%s\",\"ota_state\":\"%s\","
        "\"mic_rate\":%d,\"spk_rate\":%lu,\"volume\":%d,"
        "\"wake\":{\"phrase\":\"%s\",\"thr\":%.3f},\"caps\":[\"wake\",\"mic_gate\",\"sync\",\"setup_portal\"]}",
        g_cfg.name, mac[0], mac[1], mac[2], mac[3], mac[4], mac[5],
        app->version, app->project_name, app->date, app->time, esp_get_idf_version(),
        reset_reason_str(), (unsigned long)g_cfg.boot_count,
        esp_ota_get_running_partition()->label, ota_state_str(),
        MIC_RATE_HZ, (unsigned long)g_spk_rate, g_volume, ww_phrase(), (double)ww_threshold());
}

static const char *mic_mode_str(void)
{
    return g_mic_mode == MIC_MODE_VAD ? "vad" : g_mic_mode == MIC_MODE_WAKE ? "wake" : "all";
}

int device_heartbeat_json(char *buf, size_t n)
{
    char wk[160];
    wake_json(wk, sizeof wk);
    wifi_ap_record_t ap = {0};
    int rssi = (esp_wifi_sta_get_ap_info(&ap) == ESP_OK) ? ap.rssi : 0;
    return snprintf(buf, n,
        "{\"uptime_s\":%llu,\"rssi\":%d,\"heap\":%lu,\"heap_min\":%lu,"
        "\"mic_on\":%d,\"mic_drops\":%lu,\"dma_err\":%lu,"
        "\"spk_rate\":%lu,\"spk_buffered\":%u,\"spk_underruns\":%lu,\"volume\":%d,"
        "\"dsp\":{\"vad\":%d,\"aec\":%d,\"ns\":%d,\"agc\":%d,\"aec_delay\":%d,\"erle_db\":%.1f,"
        "\"agc_db\":%.1f,\"noise_dbfs\":%.1f,\"far_active\":%d,\"dsp_us\":%lu},\"mic_mode\":\"%s\",\"wake\":%s,"
        "\"sync\":{\"err_us\":%ld,\"chunks\":%lu,\"hard\":%lu,\"soft\":%lu}}",
        (unsigned long long)(esp_timer_get_time() / 1000000ULL), rssi,
        (unsigned long)esp_get_free_heap_size(), (unsigned long)esp_get_minimum_free_heap_size(),
        g_mic_on, (unsigned long)audio_mic_drops(), (unsigned long)audio_dma_errors(),
        (unsigned long)g_spk_rate, (unsigned)xStreamBufferBytesAvailable(g_spk_sb),
        (unsigned long)g_spk_underruns, g_volume,
        g_dsp_status.vad, g_dsp_status.aec_on, g_dsp_status.ns_on, g_dsp_status.agc_on,
        g_dsp_status.aec_delay, (double)g_dsp_status.erle_db, (double)g_dsp_status.agc_gain_db,
        (double)g_dsp_status.noise_dbfs, g_dsp_status.far_active,
        (unsigned long)g_dsp_status.dsp_us, mic_mode_str(), wk,
        (long)g_sync_err_us, (unsigned long)g_sync_chunks, (unsigned long)g_sync_hard, (unsigned long)g_sync_soft);
}

/* ---------------- commands ---------------- */
static void ack(char *out, size_t n, int id, int ok, const char *msg)
{
    snprintf(out, n, "{\"id\":%d,\"ok\":%s,\"msg\":\"%s\"}", id, ok ? "true" : "false", msg);
}

static void copy_str(cJSON *o, const char *key, char *dst, size_t n)
{
    cJSON *v = cJSON_GetObjectItem(o, key);
    if (cJSON_IsString(v)) { strncpy(dst, v->valuestring, n - 1); dst[n - 1] = 0; }
}

void device_handle_cmd(const char *json, size_t len, char *out, size_t outn)
{
    cJSON *o = cJSON_ParseWithLength(json, len);
    if (!o) { ack(out, outn, -1, 0, "bad json"); return; }
    cJSON *jid = cJSON_GetObjectItem(o, "id");
    cJSON *jc  = cJSON_GetObjectItem(o, "cmd");
    int id = cJSON_IsNumber(jid) ? jid->valueint : -1;
    const char *cmd = cJSON_IsString(jc) ? jc->valuestring : "";
    cJSON *jv = cJSON_GetObjectItem(o, "value");
    ESP_LOGI(TAG, "cmd %d: %s", id, cmd);

    if (!strcmp(cmd, "status")) {
        static char hb[1024];
        device_heartbeat_json(hb, sizeof hb);
        snprintf(out, outn, "{\"id\":%d,\"ok\":true,\"status\":%s}", id, hb);
    } else if (!strcmp(cmd, "volume") && cJSON_IsNumber(jv)) {
        int v = jv->valueint; if (v < 0) v = 0; if (v > 100) v = 100;
        g_volume = v; g_cfg.volume = (uint8_t)v; device_save();
        ack(out, outn, id, 1, "volume set");
    } else if (!strcmp(cmd, "mic") && cJSON_IsBool(jv)) {
        g_mic_on = cJSON_IsTrue(jv);
        ack(out, outn, id, 1, g_mic_on ? "mic on" : "mic off");
    } else if (!strcmp(cmd, "rate") && cJSON_IsNumber(jv)) {
        int r = audio_set_spk_rate((uint32_t)jv->valueint);
        if (r == 0) { g_cfg.spk_rate = (uint32_t)jv->valueint; device_save(); }
        ack(out, outn, id, r == 0, r == 0 ? "rate set" : "unsupported rate (16000/22050/32000/44100/48000)");
    } else if (!strcmp(cmd, "dsp")) {                 /* {"cmd":"dsp","aec":true,"ns":false} */
        cJSON *a = cJSON_GetObjectItem(o, "aec"), *n = cJSON_GetObjectItem(o, "ns"), *g = cJSON_GetObjectItem(o, "agc");
        audio_dsp_enable(cJSON_IsBool(a) ? cJSON_IsTrue(a) : -1,
                         cJSON_IsBool(n) ? cJSON_IsTrue(n) : -1,
                         cJSON_IsBool(g) ? cJSON_IsTrue(g) : -1);
        ack(out, outn, id, 1, "dsp updated");
    } else if (!strcmp(cmd, "calibrate")) {
        if (g_spk_rate != 16000) ack(out, outn, id, 0, "set rate 16000 first (AEC works at 16 kHz)");
        else { audio_calibrate(); ack(out, outn, id, 1, "chirp + echo delay measurement started"); }
    } else if (!strcmp(cmd, "mic_mode") && cJSON_IsString(jv)) {   /* "all" | "vad" | "wake" */
        const char *m = jv->valuestring;
        if (!strcmp(m, "all"))       { g_mic_mode = MIC_MODE_ALL;  ack(out, outn, id, 1, "mic: all frames"); }
        else if (!strcmp(m, "vad"))  { g_mic_mode = MIC_MODE_VAD;  ack(out, outn, id, 1, "mic: only speech frames"); }
        else if (!strcmp(m, "wake")) { g_mic_mode = MIC_MODE_WAKE; wake_gate_set(0); g_wake_on = 1;
                                       ack(out, outn, id, 1, "mic: only after on-device wake word"); }
        else ack(out, outn, id, 0, "mic_mode: all | vad | wake");
    } else if (!strcmp(cmd, "wake")) {                /* {"cmd":"wake","on":true,"threshold":0.9} */
        cJSON *on = cJSON_GetObjectItem(o, "on"), *th = cJSON_GetObjectItem(o, "threshold");
        wake_set(cJSON_IsBool(on) ? cJSON_IsTrue(on) : -1, cJSON_IsNumber(th) ? (float)th->valuedouble : -1.0f);
        char js[160]; wake_json(js, sizeof js);
        snprintf(out, outn, "{\"id\":%d,\"ok\":true,\"wake\":%s}", id, js);
    } else if (!strcmp(cmd, "mic_gate") && cJSON_IsBool(jv)) {     /* open/close the wake gate */
        wake_gate_set(cJSON_IsTrue(jv));
        ack(out, outn, id, 1, cJSON_IsTrue(jv) ? "gate open" : "gate closed");
    } else if (!strcmp(cmd, "beep")) {
        audio_beep();
        ack(out, outn, id, 1, "beep");
    } else if (!strcmp(cmd, "spk_flush")) {
        audio_spk_flush();
        ack(out, outn, id, 1, "speaker buffer cleared");
    } else if (!strcmp(cmd, "name")) {
        copy_str(o, "value", g_cfg.name, sizeof g_cfg.name); device_save();
        ack(out, outn, id, 1, "name saved");
    } else if (!strcmp(cmd, "wifi")) {
        copy_str(o, "ssid", g_cfg.wifi_ssid, sizeof g_cfg.wifi_ssid);
        copy_str(o, "pass", g_cfg.wifi_pass, sizeof g_cfg.wifi_pass);
        device_save();
        ack(out, outn, id, 1, "wifi saved, reboot to apply");
    } else if (!strcmp(cmd, "server")) {
        copy_str(o, "host", g_cfg.server_host, sizeof g_cfg.server_host);
        cJSON *p = cJSON_GetObjectItem(o, "port");
        if (cJSON_IsNumber(p)) g_cfg.server_port = (uint16_t)p->valueint;
        device_save();
        ack(out, outn, id, 1, "server saved, reboot to apply");
    } else if (!strcmp(cmd, "ota")) {
        cJSON *u = cJSON_GetObjectItem(o, "url");
        if (cJSON_IsString(u) && ota_start(u->valuestring) == 0) ack(out, outn, id, 1, "ota started");
        else ack(out, outn, id, 0, "ota: need url / already running");
    } else if (!strcmp(cmd, "reboot")) {
        ack(out, outn, id, 1, "rebooting");
        cJSON_Delete(o);
        ota_schedule_reboot(500);
        return;
    } else {
        ack(out, outn, id, 0, "unknown command");
    }
    cJSON_Delete(o);
}
