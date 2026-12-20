/* Host build of the ESP32 wake-word C code: reads s16le mono 16 kHz from stdin,
 * prints "t_seconds score fired" for every decision. Used to compare with python. */
#include <stdio.h>
#include "ww_detect.h"
int main(void)
{
    ww_init(NULL);
    int16_t buf[320]; size_t n; long t = 0;
    uint32_t last = 0;
    while ((n = fread(buf, 2, 320, stdin)) > 0) {
        for (size_t i = 0; i < n; i++) {              /* one sample at a time to catch every score */
            int f = ww_process(&buf[i], 1); t++;
            if (ww_decisions() != last) { last = ww_decisions(); printf("%ld %.6f %d\n", t, ww_last_score(), f); }
        }
    }
    return 0;
}
