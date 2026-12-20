/* Stage 5: I2S1 -> MAX98357A with DMA ring buffer
 *
 * 4 buffers x 512 words. Mode: 32-bit dual channel -> 2 words (L,R) per frame.
 * 256 frames @ 16 kHz = 16 ms per buffer, ring = 64 ms of audio.
 * Every descriptor has eof=1 -> OUT_EOF fires each time one buffer has been
 * played (OUT_EOF_MODE=1: after DMA popped it from FIFO). OUT_EOF_DES_ADDR
 * says which buffer is now free -> we refill exactly that one.
 *
 * Writer rule: refill within ~48 ms, else old audio repeats (ring loops).
 */
#ifndef MAX98357A_DMA_H
#define MAX98357A_DMA_H
#include "esp32_gpio_matrix.h"
#include "i2s_dma.h"
#include "i2s_tx_config.h"

#define AMP_BASE        I2S1_BASE
#define MAX_BCLK_GPIO   21u
#define MAX_LRC_GPIO    22u
#define MAX_DIN_GPIO    17u

#ifndef AMP_DMA_BUFS
#define AMP_DMA_BUFS    4u
#endif
#ifndef AMP_DMA_WORDS
#define AMP_DMA_WORDS   512u
#endif
#define AMP_DMA_FRAMES  (AMP_DMA_WORDS / 2u)    /* 256 mono samples */
#define AMP_DMA_BYTES   (AMP_DMA_WORDS * 4u)    /* 2048 <= 4092 */

static uint32_t amp_dma_mem[AMP_DMA_BUFS][AMP_DMA_WORDS] __attribute__((aligned(4)));
static i2s_dma_desc_t amp_desc[AMP_DMA_BUFS] __attribute__((aligned(4)));

static inline void max98357a_dma_init(void)
{
    REG32(DPORT_PERIP_CLK_EN_REG) |=  DPORT_I2S1_BIT;
    REG32(DPORT_PERIP_RST_EN_REG) |=  DPORT_I2S1_BIT;
    REG32(DPORT_PERIP_RST_EN_REG) &= ~DPORT_I2S1_BIT;

    gpio_matrix_out(MAX_BCLK_GPIO, I2S1O_BCK_OUT_IDX,    IO_MUX_GPIO21_REG);
    gpio_matrix_out(MAX_LRC_GPIO,  I2S1O_WS_OUT_IDX,     IO_MUX_GPIO22_REG);
    gpio_matrix_out(MAX_DIN_GPIO,  I2S1O_DATA_OUT23_IDX, IO_MUX_GPIO17_REG);

    i2s_set_tx_clock_16k(AMP_BASE);
    i2s_tx_config(AMP_BASE);

    i2s_dma_reset(AMP_BASE, I2S_LC_OUT_RST);
    I2S_REG(AMP_BASE, I2S_LC_CONF_OFF) |= I2S_LC_OUT_EOF_MODE;   /* reset default, made explicit */

    /* Start with silence in every buffer */
    uint32_t *bufs[AMP_DMA_BUFS];
    for (uint32_t i = 0; i < AMP_DMA_BUFS; i++) {
        for (uint32_t k = 0; k < AMP_DMA_WORDS; k++) amp_dma_mem[i][k] = 0;
        bufs[i] = amp_dma_mem[i];
    }
    i2s_dma_ring_init(amp_desc, bufs, AMP_DMA_BUFS, AMP_DMA_BYTES, 1);

    i2s_dma_enable(AMP_BASE);
    I2S_REG(AMP_BASE, I2S_INT_CLR_OFF) = 0x1FFFFu;

    uint32_t link = I2S_REG(AMP_BASE, I2S_OUT_LINK_OFF);
    link &= ~I2S_LINK_ADDR_M;
    link |= ((uint32_t)(uintptr_t)&amp_desc[0]) & I2S_LINK_ADDR_M;
    I2S_REG(AMP_BASE, I2S_OUT_LINK_OFF) = link;
    I2S_REG(AMP_BASE, I2S_OUT_LINK_OFF) |= I2S_LINK_START;

    i2s_tx_start(AMP_BASE);
}

/* Wait until one buffer has been played; return it so caller can refill. */
static inline uint32_t *max98357a_dma_wait_free(void)
{
    while (!(I2S_REG(AMP_BASE, I2S_INT_RAW_OFF) & I2S_OUT_EOF_INT)) { }
    uint32_t daddr = I2S_REG(AMP_BASE, I2S_OUT_EOF_DES_ADDR_OFF);
    I2S_REG(AMP_BASE, I2S_INT_CLR_OFF) = I2S_OUT_EOF_INT;
    i2s_dma_desc_t *d = (i2s_dma_desc_t *)(uintptr_t)daddr;
    return (uint32_t *)(uintptr_t)d->buf;
}

/* Fill one DMA buffer from AMP_DMA_FRAMES mono 16-bit samples (L = R). */
static inline void max98357a_dma_fill(uint32_t *dst, const int16_t *pcm)
{
    for (uint32_t i = 0; i < AMP_DMA_FRAMES; i++) {
        uint32_t w = ((uint32_t)(uint16_t)pcm[i]) << 16;   /* MSB-aligned */
        dst[2 * i]     = w;   /* left  */
        dst[2 * i + 1] = w;   /* right */
    }
}

/* Convenience: block until a buffer is free, then queue 256 samples. */
static inline void max98357a_dma_play(const int16_t *pcm)
{
    max98357a_dma_fill(max98357a_dma_wait_free(), pcm);
}
#endif
