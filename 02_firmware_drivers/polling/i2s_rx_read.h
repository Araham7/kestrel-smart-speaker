/* Stage 4: I2S0 RX bring-up on ESP32 DevKit + INMP441, CPU (polling) mode
 *
 * Wiring (DevKit -> INMP441):
 *   GPIO18 -> SCK   (I2S0I_BCK_out, signal 27)
 *   GPIO19 -> WS    (I2S0I_WS_out,  signal 28)
 *   GPIO23 <- SD    (I2S0I_DATA_in15, signal 155)
 *   3V3 -> VDD, GND -> GND, GND -> L/R (left channel)
 * Pins chosen: not strapping, not flash, not RTC/analog pins.
 *
 * Only I2S0 is used here (mic). I2S1 is kept free for speaker (TX) later.
 *
 * WARNING (TRM v5.9 Ch.3 notice): CPU reads of peripheral FIFOs have known
 * silicon issues (DPORT speculative reads / AHB FIFO errors). See
 * "ESP32 ECO and Workarounds for Bugs" sec 3.3, 3.10, 3.16, 3.17.
 * This polling reader is for a first "is the mic alive" test only.
 * Continuous audio must use DMA (Stage 5).
 */
#ifndef I2S_RX_READ_H
#define I2S_RX_READ_H
#include "esp32_gpio_matrix.h"
#include "i2s_registers.h"
#include "i2s_clock_16k.h"
#include "i2s_rx_config.h"

#define MIC_BCK_GPIO  18u
#define MIC_WS_GPIO   19u
#define MIC_SD_GPIO   23u

static inline void i2s0_mic_init(void)
{
    /* 1. Clock-gate on + reset pulse for I2S0 (DPORT) */
    REG32(DPORT_PERIP_CLK_EN_REG) |=  DPORT_I2S0_BIT;
    REG32(DPORT_PERIP_RST_EN_REG) |=  DPORT_I2S0_BIT;
    REG32(DPORT_PERIP_RST_EN_REG) &= ~DPORT_I2S0_BIT;

    /* 2. Pins through GPIO matrix */
    gpio_matrix_out(MIC_BCK_GPIO, I2S0I_BCK_OUT_IDX,   IO_MUX_GPIO18_REG);
    gpio_matrix_out(MIC_WS_GPIO,  I2S0I_WS_OUT_IDX,    IO_MUX_GPIO19_REG);
    gpio_matrix_in (MIC_SD_GPIO,  I2S0I_DATA_IN15_IDX, IO_MUX_GPIO23_REG);

    /* 3. Stage 2 + Stage 3 */
    i2s_set_clock_16k(I2S0_BASE);
    i2s_rx_config(I2S0_BASE);

    /* 4. Clear any stale interrupt flags, start RX */
    I2S_REG(I2S0_BASE, I2S_INT_CLR_OFF) = 0x1FFFFu;
    i2s_rx_start(I2S0_BASE);
}

/* Blocking read of n samples. INMP441 gives 24-bit data left-aligned in a
 * 32-bit slot -> arithmetic shift right by 8 gives signed 24-bit sample.
 * Returns number of samples read; sets *overflow if RX FIFO filled up. */
static inline uint32_t i2s0_mic_read(int32_t *buf, uint32_t n, int *overflow)
{
    uint32_t got = 0;
    *overflow = 0;
    while (got < n) {
        uint32_t raw = I2S_REG(I2S0_BASE, I2S_INT_RAW_OFF);
        if (raw & I2S_RX_WFULL_INT) *overflow = 1;
        if (!(raw & I2S_RX_TAKE_DATA_INT)) continue;      /* not enough data yet */

        uint32_t chunk = (I2S_REG(I2S0_BASE, I2S_FIFO_CONF_OFF) & I2S_RX_DATA_NUM_M)
                         >> I2S_RX_DATA_NUM_S;            /* default 32 words */
        for (uint32_t i = 0; i < chunk && got < n; i++) {
            uint32_t w = I2S_REG(I2S0_BASE, I2S_FIFO_RD_OFF);
            buf[got++] = ((int32_t)w) >> 8;
        }
        I2S_REG(I2S0_BASE, I2S_INT_CLR_OFF) = I2S_RX_TAKE_DATA_INT | I2S_RX_WFULL_INT;
    }
    return got;
}
#endif
