/* MAX98357A amplifier on I2S1 (TX), register level, CPU (polling) mode
 *
 * Wiring (DevKit -> MAX98357A):
 *   GPIO21 -> BCLK  (I2S1O_BCK_out,    signal 24)
 *   GPIO22 -> LRC   (I2S1O_WS_out,     signal 26)
 *   GPIO17 -> DIN   (I2S1O_DATA_out23, signal 189)
 *   5V(VIN) -> VIN, GND -> GND, GAIN open (9 dB), SD open
 *   Speaker -> + / -  (never connect a speaker terminal to GND)
 * GPIO17: free on ESP32-WROOM DevKits. On WROVER boards GPIO16/17 are used
 * by PSRAM -> change MAX_DIN_GPIO + its IO_MUX register then.
 *
 * MAX98357A has no MCLK pin, and (by default) plays (L+R)/2 -> we write the
 * same sample to L and R.
 *
 * Same CPU-FIFO warning as RX (TRM Ch.3 notice / ESP32 errata 3.3, 3.10,
 * 3.16, 3.17): polling is for bring-up; real playback -> DMA (Stage 5).
 */
#ifndef MAX98357A_H
#define MAX98357A_H
#include "esp32_gpio_matrix.h"
#include "i2s_tx_config.h"

#define AMP_BASE       I2S1_BASE
#define MAX_BCLK_GPIO  21u
#define MAX_LRC_GPIO   22u
#define MAX_DIN_GPIO   17u

static inline void max98357a_init(void)
{
    /* 1. I2S1 clock-gate on + reset pulse */
    REG32(DPORT_PERIP_CLK_EN_REG) |=  DPORT_I2S1_BIT;
    REG32(DPORT_PERIP_RST_EN_REG) |=  DPORT_I2S1_BIT;
    REG32(DPORT_PERIP_RST_EN_REG) &= ~DPORT_I2S1_BIT;

    /* 2. Pins (all outputs from ESP32) */
    gpio_matrix_out(MAX_BCLK_GPIO, I2S1O_BCK_OUT_IDX,    IO_MUX_GPIO21_REG);
    gpio_matrix_out(MAX_LRC_GPIO,  I2S1O_WS_OUT_IDX,     IO_MUX_GPIO22_REG);
    gpio_matrix_out(MAX_DIN_GPIO,  I2S1O_DATA_OUT23_IDX, IO_MUX_GPIO17_REG);

    /* 3. Clock + format */
    i2s_set_tx_clock_16k(AMP_BASE);
    i2s_tx_config(AMP_BASE);

    /* 4. Pre-fill FIFO with silence so the first frames are clean, start */
    for (int i = 0; i < 64; i++) I2S_REG(AMP_BASE, I2S_FIFO_WR_OFF) = 0;
    I2S_REG(AMP_BASE, I2S_INT_CLR_OFF) = 0x1FFFFu;
    i2s_tx_start(AMP_BASE);
}

/* Blocking write of n mono 16-bit samples (sent as 32-bit L+R slots). */
static inline void max98357a_write(const int16_t *pcm, uint32_t n)
{
    uint32_t i = 0;
    while (i < n) {
        if (!(I2S_REG(AMP_BASE, I2S_INT_RAW_OFF) & I2S_TX_PUT_DATA_INT))
            continue;                                   /* FIFO not low yet */
        uint32_t room = (I2S_REG(AMP_BASE, I2S_FIFO_CONF_OFF) & I2S_TX_DATA_NUM_M)
                        >> I2S_TX_DATA_NUM_S;           /* default 32 words */
        for (uint32_t k = 0; k + 1 < room && i < n; k += 2, i++) {
            uint32_t w = ((uint32_t)(uint16_t)pcm[i]) << 16;  /* MSB-aligned */
            I2S_REG(AMP_BASE, I2S_FIFO_WR_OFF) = w;   /* left  */
            I2S_REG(AMP_BASE, I2S_FIFO_WR_OFF) = w;   /* right */
        }
        I2S_REG(AMP_BASE, I2S_INT_CLR_OFF) = I2S_TX_PUT_DATA_INT;
    }
}

/* 1 kHz test beep at 16 kHz (16 samples per cycle), amplitude ~ -12 dBFS */
static inline void max98357a_beep(uint32_t ms)
{
    static const int16_t sine16[16] = {
            0,  3135,  5793,  7568,  8192,  7568,  5793,  3135,
            0, -3135, -5793, -7568, -8192, -7568, -5793, -3135 };
    uint32_t cycles = ms;                 /* 1 kHz -> 1 cycle per ms */
    for (uint32_t c = 0; c < cycles; c++) max98357a_write(sine16, 16);
}
#endif
