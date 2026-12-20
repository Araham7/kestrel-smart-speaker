#ifndef WIFI_H
#define WIFI_H
#include <stdint.h>
void wifi_start(const char *ssid, const char *pass);
int  wifi_wait_connected(uint32_t timeout_ms);   /* 1 = got IP */
#endif
