/* TX side: master, Philips I2S, 32-bit slots, dual channel, 16 kHz
 * TRM v5.9 Ch.22: Sec 22.4.4, Table 22.4-1 (TX_FIFO_MOD), Table 22.4-2 (TX_CHAN_MOD)
 * Clock: same math as RX -> N=19, b=17, a=32 (PLL_F160M), M=8, 32 bits
 *        f_BCK = 1.024 MHz = 16000 * 32 * 2
 * Each I2S controller has its OWN CLKM / SAMPLE_RATE registers, so
 * I2S1 (TX) clock is fully independent of I2S0 (RX).
 */
#ifndef I2S_TX_CONFIG_H
#define I2S_TX_CONFIG_H
#include "i2s_registers.h"
#include "i2s_clock_16k.h"

static inline void i2s_set_tx_clock_16k(uint32_t base)
{
    uint32_t clkm = I2S_REG(base, I2S_CLKM_CONF_OFF);
    clkm &= ~(I2S_CLKM_DIV_NUM_M | I2S_CLKM_DIV_B_M | I2S_CLKM_DIV_A_M | I2S_CLKA_ENA);
    clkm |= (I2S16K_N << I2S_CLKM_DIV_NUM_S)
          | (I2S16K_B << I2S_CLKM_DIV_B_S)
          | (I2S16K_A << I2S_CLKM_DIV_A_S);
    I2S_REG(base, I2S_CLKM_CONF_OFF) = clkm;

    uint32_t sr = I2S_REG(base, I2S_SAMPLE_RATE_CONF_OFF);
    sr &= ~(I2S_TX_BCK_DIV_NUM_M | I2S_TX_BITS_MOD_M);
    sr |= (I2S16K_M    << I2S_TX_BCK_DIV_NUM_S)
        | (I2S16K_BITS << I2S_TX_BITS_MOD_S);
    I2S_REG(base, I2S_SAMPLE_RATE_CONF_OFF) = sr;
}

static inline void i2s_tx_config(uint32_t base)
{
    /* 1. Reset TX unit and TX FIFO */
    I2S_REG(base, I2S_CONF_OFF) |=  (I2S_TX_RESET | I2S_TX_FIFO_RESET);
    I2S_REG(base, I2S_CONF_OFF) &= ~(I2S_TX_RESET | I2S_TX_FIFO_RESET);

    /* 2. CONF: master, Philips (MSB_SHIFT=1), left first, no mono/short sync */
    uint32_t conf = I2S_REG(base, I2S_CONF_OFF);
    conf &= ~(I2S_TX_SLAVE_MOD | I2S_TX_SHORT_SYNC | I2S_TX_MONO |
              I2S_TX_MSB_RIGHT | I2S_TX_RIGHT_FIRST | I2S_TX_START);
    conf |=  I2S_TX_MSB_SHIFT;
    I2S_REG(base, I2S_CONF_OFF) = conf;

    /* 3. FIFO: 32-bit dual channel (mode 2), FORCE_EN=1, CPU mode */
    uint32_t fifo = I2S_REG(base, I2S_FIFO_CONF_OFF);
    fifo &= ~(I2S_TX_FIFO_MOD_M | I2S_DSCR_EN);
    fifo |= (I2S_FIFO_32BIT_DUAL << I2S_TX_FIFO_MOD_S)
          | I2S_RX_FIFO_MOD_FORCE_EN | I2S_TX_FIFO_MOD_FORCE_EN;
    I2S_REG(base, I2S_FIFO_CONF_OFF) = fifo;

    /* 4. TX_CHAN_MOD = 0: dual channel (we write L and R words ourselves) */
    I2S_REG(base, I2S_CONF_CHAN_OFF) &= ~I2S_TX_CHAN_MOD_M;
}

static inline void i2s_tx_start(uint32_t base)
{
    I2S_REG(base, I2S_CONF_OFF) |= I2S_TX_START;
}
#endif
