/* Stage 2: clock values for 16 kHz RX (INMP441, 32-bit slots, stereo frame)
 *
 *   f_BCK = fs * bits * 2 = 16000 * 32 * 2 = 1.024 MHz
 *   M = 8              -> f_i2s = 8 * 1.024 MHz = 8.192 MHz
 *   N + b/a = 160 MHz / 8.192 MHz = 19.53125 = 19 + 17/32
 *   -> N = 19, b = 17, a = 32   (exact 16000 Hz, but fractional divider
 *      on PLL_F160M adds jitter; TRM recommends APLL for hi-fi audio.
 *      Fine for speech/wake-word.)
 */
#ifndef I2S_CLOCK_16K_H
#define I2S_CLOCK_16K_H
#include "i2s_registers.h"

#define I2S16K_N     19u
#define I2S16K_B     17u
#define I2S16K_A     32u
#define I2S16K_M      8u
#define I2S16K_BITS  32u

static inline void i2s_set_clock_16k(uint32_t base)
{
    uint32_t clkm = I2S_REG(base, I2S_CLKM_CONF_OFF);
    clkm &= ~(I2S_CLKM_DIV_NUM_M | I2S_CLKM_DIV_B_M | I2S_CLKM_DIV_A_M | I2S_CLKA_ENA);
    clkm |= (I2S16K_N << I2S_CLKM_DIV_NUM_S)
          | (I2S16K_B << I2S_CLKM_DIV_B_S)
          | (I2S16K_A << I2S_CLKM_DIV_A_S);          /* CLKA_ENA = 0 -> PLL_F160M */
    I2S_REG(base, I2S_CLKM_CONF_OFF) = clkm;

    uint32_t sr = I2S_REG(base, I2S_SAMPLE_RATE_CONF_OFF);
    sr &= ~(I2S_RX_BCK_DIV_NUM_M | I2S_RX_BITS_MOD_M);
    sr |= (I2S16K_M    << I2S_RX_BCK_DIV_NUM_S)
        | (I2S16K_BITS << I2S_RX_BITS_MOD_S);
    I2S_REG(base, I2S_SAMPLE_RATE_CONF_OFF) = sr;
}
#endif
