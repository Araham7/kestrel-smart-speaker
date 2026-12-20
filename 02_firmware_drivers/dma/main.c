/* Stage 5 test app (ESP-IDF, main/main.c) - DMA version
 *   I2S0 RX DMA <- INMP441   : GPIO18 SCK, GPIO19 WS, GPIO23 SD
 *   I2S1 TX DMA -> MAX98357A : GPIO21 BCLK, GPIO22 LRC, GPIO17 DIN
 *
 * Boot: 0.5 s 1 kHz beep through DMA.
 * Then every 16 ms mic buffer -> level meter (printed every ~0.5 s).
 * MIC_LOOPBACK 1: mic buffer -> speaker buffer (16 ms blocks, no gaps).
 *
 * Unlike the polling version, there must be NO "[FIFO overflow]":
 * DMA keeps capturing while the CPU prints.
 */
#include <stdio.h>
#include <stdlib.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "i2s_rx_dma.h"
#include "max98357a_dma.h"

#define MIC_LOOPBACK 0

static int16_t pcm[AMP_DMA_FRAMES];

static void make_beep_block(void)
{
    static const int16_t sine16[16] = {
            0,  3135,  5793,  7568,  8192,  7568,  5793,  3135,
            0, -3135, -5793, -7568, -8192, -7568, -5793, -3135 };
    for (uint32_t i = 0; i < AMP_DMA_FRAMES; i++) pcm[i] = sine16[i % 16];
}

void app_main(void)
{
    max98357a_dma_init();
    i2s0_mic_dma_init();
    printf("DMA mode: I2S0 mic + I2S1 amp @ 16 kHz\n");

    /* 256 samples = 16 cycles of 1 kHz -> blocks join seamlessly */
    make_beep_block();
    for (int i = 0; i < 32; i++) max98357a_dma_play(pcm);      /* 32 x 16 ms ~ 0.5 s */
    for (uint32_t i = 0; i < AMP_DMA_FRAMES; i++) pcm[i] = 0;
    for (uint32_t i = 0; i < AMP_DMA_BUFS; i++) max98357a_dma_play(pcm); /* back to silence */
    printf("beep done\n");

    int32_t peak = 0; int64_t sum = 0; uint32_t count = 0, blocks = 0;
    for (;;) {
        const uint32_t *raw = i2s0_mic_dma_wait();             /* 256 samples, 16 ms */
        for (uint32_t i = 0; i < MIC_DMA_WORDS; i++) {
            int32_t s = ((int32_t)raw[i]) >> 8;                 /* 24-bit signed */
            int32_t a = abs(s);
            if (a > peak) peak = a;
            sum += s; count++;
#if MIC_LOOPBACK
            pcm[i] = (int16_t)(s >> 8);                         /* 24 -> 16 bit */
#endif
        }
#if MIC_LOOPBACK
        max98357a_dma_play(pcm);
#endif
        if (++blocks == 31) {                                   /* ~0.5 s */
            printf("peak=%8ld  mean=%8ld\n", (long)peak, (long)(sum / (int64_t)count));
            peak = 0; sum = 0; count = 0; blocks = 0;
            vTaskDelay(1);
        }
    }
}
