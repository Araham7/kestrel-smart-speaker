/* Stage 3: RX = master, Philips I2S, 32-bit slot, single channel (INMP441)
 * All bits from TRM v5.9 Ch.22 (Sec 22.4.1.1, 22.4.5, Tables 22.4-3/22.4-4).
 *
 * INMP441 with L/R pin -> GND sends on the LEFT channel.
 * TRM Table 22.4-4: RX_MSB_RIGHT=0 + RX_CHAN_MOD=1 -> "left + left" in
 * single-channel FIFO modes. If you read only zeros on hardware, first try
 * RX_MSB_RIGHT=1 (channel ordering is the usual suspect).
 */
#ifndef I2S_RX_CONFIG_H
#define I2S_RX_CONFIG_H
#include "i2s_registers.h"

static inline void i2s_rx_config(uint32_t base)
{
    /* 1. Reset RX unit and RX FIFO (pulse) */
    I2S_REG(base, I2S_CONF_OFF) |=  (I2S_RX_RESET | I2S_RX_FIFO_RESET);
    I2S_REG(base, I2S_CONF_OFF) &= ~(I2S_RX_RESET | I2S_RX_FIFO_RESET);

    /* 2. CONF: master, Philips (MSB_SHIFT=1), no short sync, not mono */
    uint32_t conf = I2S_REG(base, I2S_CONF_OFF);
    conf &= ~(I2S_RX_SLAVE_MOD | I2S_RX_SHORT_SYNC | I2S_RX_MONO |
              I2S_RX_MSB_RIGHT | I2S_RX_RIGHT_FIRST | I2S_RX_START);
    conf |=  I2S_RX_MSB_SHIFT;
    I2S_REG(base, I2S_CONF_OFF) = conf;

    /* 3. FIFO: 32-bit single channel, FORCE_EN=1, CPU mode (DSCR_EN=0) */
    uint32_t fifo = I2S_REG(base, I2S_FIFO_CONF_OFF);
    fifo &= ~(I2S_RX_FIFO_MOD_M | I2S_DSCR_EN);
    fifo |= (I2S_FIFO_32BIT_SINGLE << I2S_RX_FIFO_MOD_S)
          | I2S_RX_FIFO_MOD_FORCE_EN | I2S_TX_FIFO_MOD_FORCE_EN;
    I2S_REG(base, I2S_FIFO_CONF_OFF) = fifo;

    /* 4. Channel mode: left channel */
    uint32_t chan = I2S_REG(base, I2S_CONF_CHAN_OFF);
    chan &= ~I2S_RX_CHAN_MOD_M;
    chan |= (1u << I2S_RX_CHAN_MOD_S);
    I2S_REG(base, I2S_CONF_CHAN_OFF) = chan;
}

static inline void i2s_rx_start(uint32_t base)
{
    I2S_REG(base, I2S_CONF_OFF) |= I2S_RX_START;
}
#endif
