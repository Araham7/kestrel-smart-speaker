/* Stage 5: I2S0 mic (INMP441) with DMA ring buffer
 *
 * 4 buffers x 256 words. Mode: 32-bit single channel -> 1 word = 1 sample.
 * 256 samples @ 16 kHz = 16 ms per buffer, ring holds 64 ms.
 * RXEOF_NUM = 256 -> IN_SUC_EOF fires after every full buffer, and
 * IN_EOF_DES_ADDR tells WHICH descriptor (so which buffer) just filled.
 *
 * Reader rule: process a buffer within ~48 ms (3 buffers) or DMA overwrites it.
 * Polling here; ISR version comes in the "interrupts" stage.
 */
#ifndef I2S_RX_DMA_H
#define I2S_RX_DMA_H
#include "esp32_gpio_matrix.h"
#include "i2s_dma.h"
#include "i2s_clock_16k.h"
#include "i2s_rx_config.h"

#define MIC_BCK_GPIO   18u
#define MIC_WS_GPIO    19u
#define MIC_SD_GPIO    23u

#define MIC_DMA_BUFS   4u
#define MIC_DMA_WORDS  256u
#define MIC_DMA_BYTES  (MIC_DMA_WORDS * 4u)     /* 1024 <= 4092 */

static uint32_t mic_dma_mem[MIC_DMA_BUFS][MIC_DMA_WORDS] __attribute__((aligned(4)));
static i2s_dma_desc_t mic_desc[MIC_DMA_BUFS] __attribute__((aligned(4)));

static inline void i2s0_mic_dma_init(void)
{
    /* 1. Clock gate + reset I2S0 */
    REG32(DPORT_PERIP_CLK_EN_REG) |=  DPORT_I2S0_BIT;
    REG32(DPORT_PERIP_RST_EN_REG) |=  DPORT_I2S0_BIT;
    REG32(DPORT_PERIP_RST_EN_REG) &= ~DPORT_I2S0_BIT;

    /* 2. Pins */
    gpio_matrix_out(MIC_BCK_GPIO, I2S0I_BCK_OUT_IDX,   IO_MUX_GPIO18_REG);
    gpio_matrix_out(MIC_WS_GPIO,  I2S0I_WS_OUT_IDX,    IO_MUX_GPIO19_REG);
    gpio_matrix_in (MIC_SD_GPIO,  I2S0I_DATA_IN15_IDX, IO_MUX_GPIO23_REG);

    /* 3. I2S config (TRM 2.6 step 1) */
    i2s_set_clock_16k(I2S0_BASE);
    i2s_rx_config(I2S0_BASE);

    /* 4. DMA reset (step 2) */
    i2s_dma_reset(I2S0_BASE, I2S_LC_IN_RST);

    /* 5. Descriptor ring + DMA registers (step 3) */
    uint32_t *bufs[MIC_DMA_BUFS];
    for (uint32_t i = 0; i < MIC_DMA_BUFS; i++) bufs[i] = mic_dma_mem[i];
    i2s_dma_ring_init(mic_desc, bufs, MIC_DMA_BUFS, MIC_DMA_BYTES, 0);

    I2S_REG(I2S0_BASE, I2S_RXEOF_NUM_OFF) = MIC_DMA_WORDS;   /* words per packet */
    i2s_dma_enable(I2S0_BASE);
    I2S_REG(I2S0_BASE, I2S_INT_CLR_OFF) = 0x1FFFFu;

    uint32_t link = I2S_REG(I2S0_BASE, I2S_IN_LINK_OFF);
    link &= ~I2S_LINK_ADDR_M;
    link |= ((uint32_t)(uintptr_t)&mic_desc[0]) & I2S_LINK_ADDR_M;
    I2S_REG(I2S0_BASE, I2S_IN_LINK_OFF) = link;
    I2S_REG(I2S0_BASE, I2S_IN_LINK_OFF) |= I2S_LINK_START;

    /* 6. Start I2S RX (step 4, master mode) */
    i2s_rx_start(I2S0_BASE);
}

/* Wait for the next full buffer. Returns pointer to MIC_DMA_WORDS raw words.
 * Raw word = 24-bit sample left-aligned -> sample = (int32_t)w >> 8. */
static inline const uint32_t *i2s0_mic_dma_wait(void)
{
    while (!(I2S_REG(I2S0_BASE, I2S_INT_RAW_OFF) & I2S_IN_SUC_EOF_INT)) { }
    uint32_t daddr = I2S_REG(I2S0_BASE, I2S_IN_EOF_DES_ADDR_OFF);
    I2S_REG(I2S0_BASE, I2S_INT_CLR_OFF) = I2S_IN_SUC_EOF_INT;
    const i2s_dma_desc_t *d = (const i2s_dma_desc_t *)(uintptr_t)daddr;
    return (const uint32_t *)(uintptr_t)d->buf;
}
#endif
