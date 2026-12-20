/* Stage 6 test app (ESP-IDF, main/main.c) - DMA + INTERRUPTS
 *   I2S0 RX DMA <- INMP441   : GPIO18 SCK, GPIO19 WS, GPIO23 SD
 *   I2S1 TX DMA -> MAX98357A : GPIO21 BCLK, GPIO22 LRC, GPIO17 DIN
 *
 * No busy-wait anywhere: the task sleeps in xQueueReceive() until the ISR
 * hands it a buffer. IDLE task runs freely -> no watchdog trick needed.
 */
#include <stdio.h>
#include <stdlib.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "i2s_audio_isr.h"

#define MIC_LOOPBACK 0

static int16_t pcm[AMP_DMA_FRAMES];

void app_main(void)
{
    if (i2s_audio_isr_init() != ESP_OK) {
        printf("audio init failed (no free CPU interrupt / no memory)\n");
        return;
    }
    printf("DMA + IRQ: mic I2S0 + amp I2S1 @ 16 kHz, CPU int %d\n", audio_cpu_int);

    /* 0.5 s beep: 256 samples = 16 full 1 kHz cycles per block */
    static const int16_t sine16[16] = {
            0,  3135,  5793,  7568,  8192,  7568,  5793,  3135,
            0, -3135, -5793, -7568, -8192, -7568, -5793, -3135 };
    for (uint32_t i = 0; i < AMP_DMA_FRAMES; i++) pcm[i] = sine16[i % 16];
    for (int b = 0; b < 32; b++) {
        uint32_t *dst = audio_amp_get_free(portMAX_DELAY);
        max98357a_dma_fill(dst, pcm);
    }
    printf("beep queued\n");

    int32_t peak = 0; int64_t sum = 0; uint32_t count = 0, blocks = 0;
    for (;;) {
        const uint32_t *raw = audio_mic_get(pdMS_TO_TICKS(100));
        if (!raw) { printf("mic timeout! dma_errors=%lu\n", (unsigned long)dma_errors); continue; }

        for (uint32_t i = 0; i < MIC_DMA_WORDS; i++) {
            int32_t s = ((int32_t)raw[i]) >> 8;
            int32_t a = abs(s);
            if (a > peak) peak = a;
            sum += s; count++;
#if MIC_LOOPBACK
            pcm[i] = (int16_t)(s >> 8);
#endif
        }
#if MIC_LOOPBACK
        uint32_t *dst = audio_amp_get_free(pdMS_TO_TICKS(50));
        if (dst) max98357a_dma_fill(dst, pcm);
#endif
        if (++blocks == 31) {   /* ~0.5 s */
            printf("peak=%8ld mean=%8ld drops=%lu dma_err=%lu\n",
                   (long)peak, (long)(sum / (int64_t)count),
                   (unsigned long)mic_drops, (unsigned long)dma_errors);
            peak = 0; sum = 0; count = 0; blocks = 0;
        }
    }
}
