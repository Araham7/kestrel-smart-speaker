#include "prov.h"
#include <stdio.h>
#include <string.h>
#include <ctype.h>
#include <stdlib.h>
#include "esp_log.h"
#include "esp_wifi.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_system.h"
#include "esp_http_server.h"
#include "driver/gpio.h"
#include "lwip/sockets.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "device.h"
#include "app_config.h"
#include "wifi.h"

static const char *TAG = "prov";
static volatile int s_active;

int prov_active(void) { return s_active; }

int prov_needed_at_boot(void)
{
    if (!g_cfg.wifi_ssid[0] || !strcmp(g_cfg.wifi_ssid, DEFAULT_WIFI_SSID)) {
        ESP_LOGW(TAG, "no Wi-Fi configured -> setup portal");
        return 1;
    }
    gpio_config_t io = { .pin_bit_mask = 1ULL << PROV_BUTTON_GPIO, .mode = GPIO_MODE_INPUT,
                         .pull_up_en = GPIO_PULLUP_ENABLE };
    gpio_config(&io);
    int held = 0;
    while (gpio_get_level(PROV_BUTTON_GPIO) == 0 && held < PROV_HOLD_MS) {
        vTaskDelay(pdMS_TO_TICKS(50)); held += 50;
    }
    if (held >= PROV_HOLD_MS) { ESP_LOGW(TAG, "BOOT held 3 s -> setup portal"); return 1; }
    return 0;
}

/* ------------------------------------------------------------ captive DNS
 * Answers every A query with 192.168.4.1. A DNS message: 12-byte header, the question
 * (name + type + class) copied back, then one answer that points at the name (0xC00C). */
static void dns_task(void *arg)
{
    (void)arg;
    int s = socket(AF_INET, SOCK_DGRAM, 0);
    struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons(53), .sin_addr.s_addr = htonl(INADDR_ANY) };
    if (s < 0 || bind(s, (struct sockaddr *)&a, sizeof a) < 0) { ESP_LOGE(TAG, "dns bind"); vTaskDelete(NULL); }
    uint8_t b[512];
    for (;;) {
        struct sockaddr_in from; socklen_t fl = sizeof from;
        int n = recvfrom(s, b, sizeof b - 16, 0, (struct sockaddr *)&from, &fl);
        if (n < 12) continue;
        int q = 12;                                    /* skip the question name */
        while (q < n && b[q]) q += b[q] + 1;
        q += 5;                                        /* 0 byte + type(2) + class(2) */
        if (q > n) continue;
        b[2] = 0x81; b[3] = 0x80;                      /* response, recursion available, no error */
        b[6] = 0; b[7] = 1;                            /* 1 answer */
        b[8] = b[9] = b[10] = b[11] = 0;
        uint8_t ans[16] = { 0xC0, 0x0C, 0, 1, 0, 1, 0, 0, 0, 60, 0, 4, 192, 168, 4, 1 };
        memcpy(b + q, ans, sizeof ans);
        sendto(s, b, q + sizeof ans, 0, (struct sockaddr *)&from, fl);
    }
}

/* ------------------------------------------------------------ web page */
static const char PAGE[] =
"<!doctype html><html><head><meta name=viewport content='width=device-width,initial-scale=1'>"
"<title>Kestrel setup</title><style>body{font-family:sans-serif;max-width:420px;margin:24px auto;padding:0 16px}"
"label{display:block;margin-top:14px;font-weight:600}input,select{width:100%%;padding:10px;font-size:16px;"
"box-sizing:border-box}button{margin-top:20px;width:100%%;padding:12px;font-size:17px}small{color:#666}</style>"
"</head><body><h2>Kestrel speaker setup</h2><form method=post action=/save>"
"<label>Wi-Fi network</label><select name=ssid id=ssid><option>scanning...</option></select>"
"<small>not in the list? <a href='#' onclick=\"document.getElementById('ssid').outerHTML="
"'<input name=ssid>';return false\">type it</a></small>"
"<label>Wi-Fi password</label><input name=pass type=password>"
"<label>Server (NUC) address</label><input name=host value='%s'>"
"<label>Server port</label><input name=port value='%u' inputmode=numeric>"
"<label>Speaker name</label><input name=name value='%s'>"
"<button>Save and restart</button></form>"
"<script>fetch('/scan').then(r=>r.json()).then(l=>{let s=document.getElementById('ssid');if(!s||s.tagName!='SELECT')return;"
"s.innerHTML=l.map(a=>'<option>'+a.ssid.replace(/</g,'&lt;')+'</option>').join('')||'<option></option>'})</script>"
"</body></html>";

static esp_err_t h_root(httpd_req_t *r)
{
    /* heap, not static: the portal is rare, normal mode needs every byte of DRAM */
    size_t n = sizeof PAGE + 160;
    char *page = malloc(n);
    if (!page) return httpd_resp_send_500(r);
    snprintf(page, n, PAGE, g_cfg.server_host, (unsigned)g_cfg.server_port, g_cfg.name);
    httpd_resp_set_type(r, "text/html");
    esp_err_t e = httpd_resp_send(r, page, HTTPD_RESP_USE_STRLEN);
    free(page);
    return e;
}

static esp_err_t h_scan(httpd_req_t *r)
{
    wifi_scan_config_t sc = { .show_hidden = false };
    uint16_t n = 20;
    wifi_ap_record_t *ap = calloc(20, sizeof *ap);
    const size_t jn = 20 * 80 + 4;
    char *js = malloc(jn);
    if (!ap || !js) { free(ap); free(js); return httpd_resp_send_500(r); }
    int o = 0;
    js[o++] = '[';
    if (esp_wifi_scan_start(&sc, true) == ESP_OK && esp_wifi_scan_get_ap_records(&n, ap) == ESP_OK) {
        for (int i = 0; i < n; i++) {
            char name[33]; int k = 0;                 /* JSON-safe copy of the SSID */
            for (const char *p = (const char *)ap[i].ssid; *p && k < 32; p++)
                if (*p != '"' && *p != '\\' && (unsigned char)*p >= 32) name[k++] = *p;
            name[k] = 0;
            if (!k) continue;
            o += snprintf(js + o, jn - o, "%s{\"ssid\":\"%s\",\"rssi\":%d}", o > 1 ? "," : "", name, ap[i].rssi);
        }
    }
    snprintf(js + o, jn - o, "]");
    httpd_resp_set_type(r, "application/json");
    esp_err_t e = httpd_resp_send(r, js, HTTPD_RESP_USE_STRLEN);
    free(ap); free(js);
    return e;
}

/* "a%20b+c" -> "a b c" */
static void url_decode(char *s)
{
    char *o = s;
    for (; *s; s++) {
        if (*s == '+') *o++ = ' ';
        else if (*s == '%' && isxdigit((unsigned char)s[1]) && isxdigit((unsigned char)s[2])) {
            char h[3] = { s[1], s[2], 0 }; *o++ = (char)strtol(h, NULL, 16); s += 2;
        } else *o++ = *s;
    }
    *o = 0;
}

static void field(const char *body, const char *key, char *out, size_t n)
{
    char tmp[160];
    if (httpd_query_key_value(body, key, tmp, sizeof tmp) == ESP_OK) {
        url_decode(tmp);
        strncpy(out, tmp, n - 1); out[n - 1] = 0;
    }
}

static void restart_task(void *arg) { (void)arg; vTaskDelay(pdMS_TO_TICKS(1500)); esp_restart(); }

static esp_err_t h_save(httpd_req_t *r)
{
    char body[512];
    int len = r->content_len < (int)sizeof body - 1 ? r->content_len : (int)sizeof body - 1, got = 0;
    while (got < len) {
        int k = httpd_req_recv(r, body + got, len - got);
        if (k <= 0) return ESP_FAIL;
        got += k;
    }
    body[got] = 0;
    char port[8] = "";
    field(body, "ssid", g_cfg.wifi_ssid, sizeof g_cfg.wifi_ssid);
    field(body, "pass", g_cfg.wifi_pass, sizeof g_cfg.wifi_pass);
    field(body, "host", g_cfg.server_host, sizeof g_cfg.server_host);
    field(body, "name", g_cfg.name, sizeof g_cfg.name);
    field(body, "port", port, sizeof port);
    if (port[0]) g_cfg.server_port = (uint16_t)atoi(port);
    device_save();
    ESP_LOGI(TAG, "saved Wi-Fi \"%s\", server %s:%u, name %s -> restart",
             g_cfg.wifi_ssid, g_cfg.server_host, g_cfg.server_port, g_cfg.name);
    httpd_resp_set_type(r, "text/html");
    httpd_resp_sendstr(r, "<meta name=viewport content='width=device-width'><h2>Saved.</h2>"
                          "<p>The speaker restarts and joins your Wi-Fi. You can close this page.</p>");
    xTaskCreate(restart_task, "rst", 2048, NULL, 5, NULL);
    return ESP_OK;
}

/* any other URL (phones probe /generate_204, /hotspot-detect.html ...) -> setup page */
static esp_err_t h_any(httpd_req_t *r)
{
    httpd_resp_set_status(r, "302 Found");
    httpd_resp_set_hdr(r, "Location", "http://192.168.4.1/");
    return httpd_resp_send(r, NULL, 0);
}

static void retry_task(void *arg)
{
    (void)arg;
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(30000));
        wifi_sta_list_t l;
        if (esp_wifi_ap_get_sta_list(&l) == ESP_OK && l.num > 0) continue;   /* someone is setting up */
        ESP_LOGI(TAG, "trying saved Wi-Fi \"%s\" again", g_cfg.wifi_ssid);
        esp_wifi_connect();
        if (wifi_wait_connected(10000)) { ESP_LOGI(TAG, "saved Wi-Fi is back -> restart"); esp_restart(); }
        esp_wifi_disconnect();
    }
}

void prov_start(int retry_saved)
{
    s_active = 1;
    uint8_t mac[6];
    esp_read_mac(mac, ESP_MAC_WIFI_SOFTAP);
    wifi_config_t ap = { .ap = { .channel = 1, .max_connection = 2, .authmode = WIFI_AUTH_OPEN } };
    int l = snprintf((char *)ap.ap.ssid, sizeof ap.ap.ssid, "Kestrel-Setup-%02X%02X", mac[4], mac[5]);
    ap.ap.ssid_len = (uint8_t)l;
    esp_netif_create_default_wifi_ap();
    esp_wifi_disconnect();
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_APSTA));   /* STA part is needed for scanning */
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &ap));
    esp_wifi_start();
    ESP_LOGW(TAG, "setup portal: join Wi-Fi \"%s\" and open http://192.168.4.1", ap.ap.ssid);

    xTaskCreate(dns_task, "dns", 3072, NULL, 4, NULL);
    httpd_config_t c = HTTPD_DEFAULT_CONFIG();
    c.uri_match_fn = httpd_uri_match_wildcard;
    c.stack_size = 6144;
    httpd_handle_t h;
    if (httpd_start(&h, &c) != ESP_OK) { ESP_LOGE(TAG, "httpd"); return; }
    httpd_uri_t u[] = {
        { .uri = "/", .method = HTTP_GET, .handler = h_root },
        { .uri = "/scan", .method = HTTP_GET, .handler = h_scan },
        { .uri = "/save", .method = HTTP_POST, .handler = h_save },
        { .uri = "/*", .method = HTTP_GET, .handler = h_any },
    };
    for (size_t i = 0; i < sizeof u / sizeof u[0]; i++) httpd_register_uri_handler(h, &u[i]);
    if (retry_saved) xTaskCreate(retry_task, "prov_retry", 3072, NULL, 3, NULL);
}
