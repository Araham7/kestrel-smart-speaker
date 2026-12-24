/* Stage 6: interrupts for the DMA audio path (I2S0 mic + I2S1 amp)
 *
 * Flow:
 *   I2S0 IN_SUC_EOF  (mic buffer full)   --\
 *                                           >-- Interrupt Matrix (DPORT) --> PRO CPU int N --> i2s_audio_isr()
 *   I2S1 OUT_EOF     (amp buffer played) --/
 *
 *   ISR: read INT_ST, clear INT_CLR, read *_EOF_DES_ADDR -> buffer pointer,
 *        push pointer into a FreeRTOS queue. Task blocks on the queue (CPU free).
 *
 * Register-level parts (from TRM): I2S INT_ENA/INT_ST/INT_CLR, EOF_DES_ADDR,
 *   DPORT_PRO_I2Sx_INT_MAP_REG, choice of CPU interrupt number.
 * NOT in TRM (Xtensa CPU side): installing the handler for CPU interrupt N and
 *   unmasking it. That is done with ESP-IDF's small CPU API
 *   (esp_cpu_intr_set_handler / esp_cpu_intr_enable on IDF 5.x,
 *    xt_set_interrupt_handler / xt_ints_on on IDF 4.x), plus esp_intr_reserve()
 *   so IDF's own allocator never hands the same number to Wi-Fi etc.
 *
 * Must be called from a task running on PRO_CPU (core 0) - app_main is.
 */
#ifndef I2S_AUDIO_ISR_H
#define I2S_AUDIO_ISR_H
#include <stdint.h>
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "esp_attr.h"
#include "esp_err.h"
#include "esp_intr_alloc.h"
#include "esp_idf_version.h"
#if ESP_IDF_VERSION_MAJOR >= 5
#include "esp_cpu.h"
#else
#include "xtensa/xtensa_api.h"
#endif

#include "esp_timer.h"
#include "esp32_intr_matrix.h"
#include "i2s_rx_dma.h"
#include "max98357a_dma.h"

static QueueHandle_t mic_q;          /* pointers to FULL mic buffers  */
static QueueHandle_t amp_q;          /* pointers to FREE amp buffers  */
static volatile uint32_t mic_drops;  /* mic buffers lost (queue full) */
static volatile uint32_t dma_errors; /* descriptor errors seen         */
static int audio_cpu_int = -1;
static volatile int64_t amp_eof_us;  /* esp_timer time of the last amp OUT_EOF (multi-room sync) */

/* ---------------- ISR (runs in IRAM, keep it short) ---------------- */
static void IRAM_ATTR i2s_audio_isr(void *arg)
{
    (void)arg;
    BaseType_t woken = pdFALSE;

    /* I2S0: mic */
    uint32_t st0 = I2S_REG(I2S0_BASE, I2S_INT_ST_OFF);
    if (st0) {
        I2S_REG(I2S0_BASE, I2S_INT_CLR_OFF) = st0;          /* clear first: level-triggered */
        if (st0 & I2S_IN_SUC_EOF_INT) {
            const i2s_dma_desc_t *d = (const i2s_dma_desc_t *)(uintptr_t)
                                      I2S_REG(I2S0_BASE, I2S_IN_EOF_DES_ADDR_OFF);
            const uint32_t *buf = (const uint32_t *)(uintptr_t)d->buf;
            if (xQueueSendFromISR(mic_q, &buf, &woken) != pdTRUE) mic_drops++;
        }
        if (st0 & I2S_IN_DSCR_ERR_INT) dma_errors++;
    }

    /* I2S1: amplifier */
    uint32_t st1 = I2S_REG(AMP_BASE, I2S_INT_ST_OFF);
    if (st1) {
        I2S_REG(AMP_BASE, I2S_INT_CLR_OFF) = st1;
        if (st1 & I2S_OUT_EOF_INT) {
            amp_eof_us = esp_timer_get_time();               /* IRAM-safe */
            i2s_dma_desc_t *d = (i2s_dma_desc_t *)(uintptr_t)
                                I2S_REG(AMP_BASE, I2S_OUT_EOF_DES_ADDR_OFF);
            uint32_t *buf = (uint32_t *)(uintptr_t)d->buf;
            /* Default: silence, so an empty ring never repeats old audio.
               The task overwrites it if it has real audio. */
            for (uint32_t k = 0; k < AMP_DMA_WORDS; k++) buf[k] = 0;
            if (xQueueSendFromISR(amp_q, &buf, &woken) != pdTRUE) {
                uint32_t *old;                               /* queue full: drop oldest */
                xQueueReceiveFromISR(amp_q, &old, &woken);
                xQueueSendFromISR(amp_q, &buf, &woken);
            }
        }
        if (st1 & I2S_OUT_DSCR_ERR_INT) dma_errors++;
    }

    if (woken) portYIELD_FROM_ISR();
}

/* ---------------- setup ---------------- */
static inline esp_err_t i2s_audio_isr_init(void)
{
    mic_q = xQueueCreate(MIC_DMA_BUFS, sizeof(uint32_t *));
    amp_q = xQueueCreate(AMP_DMA_BUFS, sizeof(uint32_t *));
    if (!mic_q || !amp_q) return ESP_ERR_NO_MEM;

    /* 1. Start DMA (Stage 5), interrupts still disabled at the I2S side */
    max98357a_dma_init();
    i2s0_mic_dma_init();

    /* 2. Choose a free level-1 CPU interrupt (scan DPORT map registers) */
    audio_cpu_int = intr_matrix_find_free_level1();
    if (audio_cpu_int < 0) return ESP_ERR_NOT_FOUND;
    esp_intr_reserve(audio_cpu_int, 0);          /* tell IDF: hands off, core 0 */

    /* 3. Install handler + unmask on the CPU (Xtensa side, IDF API) */
#if ESP_IDF_VERSION_MAJOR >= 5
    esp_cpu_intr_set_handler(audio_cpu_int, i2s_audio_isr, NULL);
#else
    xt_set_interrupt_handler(audio_cpu_int, i2s_audio_isr, NULL);
#endif

    /* 4. I2S side: clear stale flags, enable only what we handle */
    I2S_REG(I2S0_BASE, I2S_INT_CLR_OFF) = 0x1FFFFu;
    I2S_REG(AMP_BASE,  I2S_INT_CLR_OFF) = 0x1FFFFu;
    I2S_REG(I2S0_BASE, I2S_INT_ENA_OFF) = I2S_IN_SUC_EOF_INT | I2S_IN_DSCR_ERR_INT;
    I2S_REG(AMP_BASE,  I2S_INT_ENA_OFF) = I2S_OUT_EOF_INT    | I2S_OUT_DSCR_ERR_INT;

    /* 5. Interrupt matrix: BOTH sources -> same CPU interrupt (ORed, TRM 8.3.3) */
    intr_matrix_map(INT_SRC_I2S0, (uint32_t)audio_cpu_int);
    intr_matrix_map(INT_SRC_I2S1, (uint32_t)audio_cpu_int);

    /* 6. Unmask CPU interrupt */
#if ESP_IDF_VERSION_MAJOR >= 5
    esp_cpu_intr_enable(1u << audio_cpu_int);
#else
    xt_ints_on(1u << audio_cpu_int);
#endif
    return ESP_OK;
}

/* Block until next mic buffer (MIC_DMA_WORDS raw words). NULL on timeout. */
static inline const uint32_t *audio_mic_get(TickType_t timeout)
{
    const uint32_t *buf = NULL;
    return (xQueueReceive(mic_q, &buf, timeout) == pdTRUE) ? buf : NULL;
}

/* Block until a speaker buffer is free; caller fills AMP_DMA_FRAMES samples. */
static inline uint32_t *audio_amp_get_free(TickType_t timeout)
{
    uint32_t *buf = NULL;
    return (xQueueReceive(amp_q, &buf, timeout) == pdTRUE) ? buf : NULL;
}
#endif
