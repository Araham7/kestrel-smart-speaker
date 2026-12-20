#ifndef OTA_UPDATE_H
#define OTA_UPDATE_H
#include <stdint.h>
int  ota_start(const char *url);          /* 0 = started in background */
void ota_mark_good_if_pending(void);      /* call after server link works */
void ota_schedule_reboot(uint32_t ms);
#endif
