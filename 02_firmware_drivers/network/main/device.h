/* Device management: persistent settings (NVS), identity, health, commands */
#ifndef DEVICE_H
#define DEVICE_H
#include <stdint.h>
#include <stddef.h>

typedef struct {
    char     wifi_ssid[33];
    char     wifi_pass[65];
    char     server_host[64];
    uint16_t server_port;
    char     name[32];
    uint8_t  volume;
    uint32_t spk_rate;
    uint32_t boot_count;
} dev_cfg_t;

extern dev_cfg_t g_cfg;

void device_init(void);                         /* NVS + load cfg + boot count  */
void device_save(void);                         /* write g_cfg to NVS           */
int  device_hello_json(char *buf, size_t n);    /* identity + boot info         */
int  device_heartbeat_json(char *buf, size_t n);/* health numbers               */
/* Handle one JSON command from the server; writes ACK JSON into ack. */
void device_handle_cmd(const char *json, size_t len, char *ack, size_t ackn);
#endif
