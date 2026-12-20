#ifndef LINK_H
#define LINK_H
#include <stdint.h>
#include <stddef.h>
void link_start(void);                                   /* creates link tasks */
int  link_send(uint8_t type, const void *data, size_t len); /* thread-safe, 0 ok */
void link_log(const char *fmt, ...);                     /* MSG_LOG to server + console */
int  link_is_up(void);
#endif
