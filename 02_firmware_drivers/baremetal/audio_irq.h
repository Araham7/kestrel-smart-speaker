/* Bare-metal audio interrupts (no FreeRTOS, no ESP-IDF)
 *
 *  I2S0 IN_SUC_EOF ─┐
 *                   ├─ Interrupt Matrix (DPORT) ─► CPU int N ─► Level-1 exception
 *  I2S1 OUT_EOF   ──┘      ─► vectors.S _level1_entry ─► isr_dispatch() ─► audio_isr()
 *
 * ISR -> main: two small lock-free ring buffers of buffer pointers
 * (single producer = ISR, single consumer = main loop).
 */
#ifndef AUDIO_IRQ_H
#define AUDIO_IRQ_H
#include <stdint.h>
#include "xtensa_cpu.h"
#include "esp32_intr_matrix.h"
#include "i2s_rx_dma.h"
#include "max98357a_dma.h"

#define RING_N 8u                                 /* power of two, > DMA bufs */

typedef struct {
    void *volatile slot[RING_N];
    volatile uint32_t head;                       /* written by ISR  */
    volatile uint32_t tail;                       /* written by main */
} ptr_ring_t;

static ptr_ring_t mic_ring, amp_ring;
static volatile uint32_t mic_drops, dma_errors, isr_count;
static int audio_cpu_int = -1;

static inline int ring_push(ptr_ring_t *r, void *p)          /* ISR side */
{
    uint32_t h = r->head;
    if (h - r->tail >= RING_N) return 0;                     /* full */
    r->slot[h & (RING_N - 1u)] = p;
    r->head = h + 1u;
    return 1;
}

static inline void *ring_pop(ptr_ring_t *r)                  /* main side */
{
    uint32_t t = r->tail;
    if (t == r->head) return 0;                              /* empty */
    void *p = r->slot[t & (RING_N - 1u)];
    r->tail = t + 1u;
    return p;
}

/* Called from isr_dispatch() in Level-1 interrupt context */
static inline void audio_isr(void)
{
    isr_count++;

    uint32_t st0 = I2S_REG(I2S0_BASE, I2S_INT_ST_OFF);
    if (st0) {
        I2S_REG(I2S0_BASE, I2S_INT_CLR_OFF) = st0;           /* level-triggered: clear first */
        if (st0 & I2S_IN_SUC_EOF_INT) {
            const i2s_dma_desc_t *d = (const i2s_dma_desc_t *)(uintptr_t)
                                      I2S_REG(I2S0_BASE, I2S_IN_EOF_DES_ADDR_OFF);
            if (!ring_push(&mic_ring, (void *)(uintptr_t)d->buf)) mic_drops++;
        }
        if (st0 & I2S_IN_DSCR_ERR_INT) dma_errors++;
    }

    uint32_t st1 = I2S_REG(AMP_BASE, I2S_INT_ST_OFF);
    if (st1) {
        I2S_REG(AMP_BASE, I2S_INT_CLR_OFF) = st1;
        if (st1 & I2S_OUT_EOF_INT) {
            i2s_dma_desc_t *d = (i2s_dma_desc_t *)(uintptr_t)
                                I2S_REG(AMP_BASE, I2S_OUT_EOF_DES_ADDR_OFF);
            uint32_t *buf = (uint32_t *)(uintptr_t)d->buf;
            for (uint32_t k = 0; k < AMP_DMA_WORDS; k++) buf[k] = 0;   /* default silence */
            if (!ring_push(&amp_ring, buf)) {                /* full: drop oldest */
                (void)ring_pop(&amp_ring);
                (void)ring_push(&amp_ring, buf);
            }
        }
        if (st1 & I2S_OUT_DSCR_ERR_INT) dma_errors++;
    }
}

/* Returns 0 on success, -1 if no free CPU interrupt */
static inline int audio_irq_init(void)
{
    max98357a_dma_init();
    i2s0_mic_dma_init();

    audio_cpu_int = intr_matrix_find_free_level1();
    if (audio_cpu_int < 0) return -1;

    I2S_REG(I2S0_BASE, I2S_INT_CLR_OFF) = 0x1FFFFu;
    I2S_REG(AMP_BASE,  I2S_INT_CLR_OFF) = 0x1FFFFu;
    I2S_REG(I2S0_BASE, I2S_INT_ENA_OFF) = I2S_IN_SUC_EOF_INT | I2S_IN_DSCR_ERR_INT;
    I2S_REG(AMP_BASE,  I2S_INT_ENA_OFF) = I2S_OUT_EOF_INT    | I2S_OUT_DSCR_ERR_INT;

    intr_matrix_map(INT_SRC_I2S0, (uint32_t)audio_cpu_int);
    intr_matrix_map(INT_SRC_I2S1, (uint32_t)audio_cpu_int);

    cpu_set_intenable(cpu_get_intenable() | (1u << audio_cpu_int));
    return 0;
}

/* Sleep (waiti) until the ring has something. Race-free: check with
 * level-1 masked, then waiti atomically unmasks and sleeps. */
static inline void *ring_wait(ptr_ring_t *r)
{
    void *p;
    (void)cpu_set_intlevel(1);
    while ((p = ring_pop(r)) == 0) {
        cpu_waiti();                   /* PS.INTLEVEL=0, sleep, ISR runs, returns here */
        (void)cpu_set_intlevel(1);
    }
    (void)cpu_set_intlevel(0);
    return p;
}

static inline const uint32_t *audio_mic_wait(void) { return (const uint32_t *)ring_wait(&mic_ring); }
static inline uint32_t *audio_amp_wait_free(void)  { return (uint32_t *)ring_wait(&amp_ring); }
#endif
