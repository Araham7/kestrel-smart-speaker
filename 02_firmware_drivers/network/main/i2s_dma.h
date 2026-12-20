/* Stage 5: ESP32 I2S DMA - linked-list descriptors (register level)
 *
 * TRM v5.9 Sec 2.3.2 (Figure 2.3-2) - one descriptor = 3 words:
 *   DW0: [31] owner (1 = DMA, 0 = CPU)
 *        [30] eof
 *        [29:24] reserved (write 0)
 *        [23:12] length = valid bytes in buffer
 *        [11:0]  size   = buffer size in bytes (word aligned, max 4095)
 *   DW1: buffer address (word aligned, internal RAM)
 *   DW2: next descriptor address (0 = end of list)
 * TRM Sec 2.6: I2S DMA moves one word (4 bytes) per transfer;
 *   I2S_RXEOF_NUM_REG = words per receive "packet"; *LINK_START bits
 *   are self-cleared; DSCR_EN in FIFO_CONF enables DMA mode.
 *
 * We build each list as a RING (last -> first). CHECK_OWNER stays 0, so the
 * hardware does not stop on owner bits and keeps looping forever.
 */
#ifndef I2S_DMA_H
#define I2S_DMA_H
#include <stdint.h>
#include "i2s_registers.h"

typedef struct i2s_dma_desc {
    volatile uint32_t dw0;                  /* owner | eof | length | size */
    volatile uint32_t buf;                  /* buffer address              */
    volatile uint32_t next;                 /* next descriptor address     */
} i2s_dma_desc_t;

#define DESC_OWNER_DMA      (1u << 31)
#define DESC_EOF            (1u << 30)
#define DESC_LENGTH_S       12
#define DESC_LENGTH_M       (0xFFFu << 12)
#define DESC_SIZE_M         0xFFFu
#define DESC_MAX_BYTES      4092u           /* 12-bit field, word aligned */

/* Build a ring of n descriptors over n buffers of 'bytes' each.
 * set_eof: 1 for TX (each buffer raises OUT_EOF), 0 for RX (hardware sets it). */
static inline void i2s_dma_ring_init(i2s_dma_desc_t *d, uint32_t *bufs[],
                                     uint32_t n, uint32_t bytes, int set_eof)
{
    for (uint32_t i = 0; i < n; i++) {
        d[i].dw0  = DESC_OWNER_DMA
                  | (set_eof ? DESC_EOF : 0u)
                  | ((bytes << DESC_LENGTH_S) & DESC_LENGTH_M)
                  | (bytes & DESC_SIZE_M);
        d[i].buf  = (uint32_t)(uintptr_t)bufs[i];
        d[i].next = (uint32_t)(uintptr_t)&d[(i + 1) % n];   /* ring */
    }
}

/* Reset DMA state machines + AHB interface (TRM 2.6 step 2) */
static inline void i2s_dma_reset(uint32_t base, uint32_t which /* IN_RST and/or OUT_RST */)
{
    uint32_t bits = which | I2S_LC_AHBM_RST | I2S_LC_AHBM_FIFO_RST;
    I2S_REG(base, I2S_LC_CONF_OFF) |=  bits;
    I2S_REG(base, I2S_LC_CONF_OFF) &= ~bits;
}

/* Turn on DMA mode (DSCR_EN) in FIFO_CONF */
static inline void i2s_dma_enable(uint32_t base)
{
    I2S_REG(base, I2S_FIFO_CONF_OFF) |= I2S_DSCR_EN;
}
#endif
