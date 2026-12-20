/* Smart speaker bring-up test (ESP-IDF project, main/main.c)
 *   I2S0 (RX) <- INMP441 mic      : GPIO18 SCK, GPIO19 WS, GPIO23 SD
 *   I2S1 (TX) -> MAX98357A amp    : GPIO21 BCLK, GPIO22 LRC, GPIO17 DIN
 *
 * Boot: 0.5 s 1 kHz beep on the speaker -> proves TX path.
 * Then: prints mic peak/mean every 0.5 s -> proves RX path.
 * MIC_LOOPBACK 1: mic -> speaker live (keep mic away from speaker,
 * otherwise feedback howl). Off by default.
 *
 * Mic: all zeros -> wiring, or try I2S_RX_MSB_RIGHT=1.
 * Speaker silent -> check 5V on VIN, SD pin not pulled low, DIN wiring.
 */
#include <stdio.h>
#include <stdlib.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "i2s_rx_read.h"
#include "max98357a.h"

#define MIC_LOOPBACK 0

#define N 8000   /* 0.5 s at 16 kHz */
static int32_t buf[N];

void app_main(void)
{
    max98357a_init();
    i2s0_mic_init();
    printf("I2S0 mic + I2S1 amp started @ 16 kHz\n");

    max98357a_beep(500);
    printf("beep done\n");

#if MIC_LOOPBACK
    int16_t out[32];
    for (;;) {
        int ovf;
        i2s0_mic_read(buf, 32, &ovf);
        for (int i = 0; i < 32; i++) out[i] = (int16_t)(buf[i] >> 8); /* 24->16 bit */
        max98357a_write(out, 32);
    }
#else
    for (;;) {
        int ovf;
        i2s0_mic_read(buf, N, &ovf);
        int64_t sum = 0; int32_t peak = 0;
        for (int i = 0; i < N; i++) {
            sum += buf[i];
            int32_t a = abs(buf[i]);
            if (a > peak) peak = a;
        }
        printf("peak=%8ld  mean=%8ld  first=%08lx%s\n",
               (long)peak, (long)(sum / N), (unsigned long)(uint32_t)buf[0],
               ovf ? "  [FIFO overflow]" : "");
        vTaskDelay(1);   /* let IDLE task run, avoids task-watchdog warning */
    }
#endif
}
