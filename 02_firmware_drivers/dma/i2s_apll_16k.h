/* Optional: jitter-free 16 kHz using APLL (TRM Ch.7, Audio PLL formula)
 *
 *   f_out = f_xtal * (sdm2 + sdm1/2^8 + sdm0/2^16 + 4) / (2 * (odiv + 2))
 *   constraint: 350 MHz < f_xtal * (sdm2 + sdm1/2^8 + sdm0/2^16 + 4) < 500 MHz
 *
 *   Target f_out = 16.384 MHz (f_xtal = 40 MHz):
 *     odiv=9, sdm2=5, sdm1=2, sdm0=222 -> 16 383 999.91 Hz (err 0.09 Hz)
 *     numerator = 360.448 MHz (in range)
 *   Then I2S: CLKA_ENA=1, N=2, b=0, a=1 -> f_i2s = 8.192 MHz
 *             M=8                       -> f_BCK = 1.024 MHz -> fs = 16 kHz
 *
 * NOTE: sdm0/sdm1 not available on ESP32 revision 0 (TRM).
 * NOTE: the TRM gives the formula and RTC_CNTL_PLLA_FORCE_PU/PD, but NOT the
 *       register where sdm0/1/2 and odiv are written (internal analog regs).
 *       That part is still TODO - do not guess it.
 */
#ifndef I2S_APLL_16K_H
#define I2S_APLL_16K_H
#define APLL16K_ODIV  9u
#define APLL16K_SDM2  5u
#define APLL16K_SDM1  2u
#define APLL16K_SDM0  222u
#define APLL16K_I2S_N 2u
#define APLL16K_I2S_B 0u
#define APLL16K_I2S_A 1u
#define APLL16K_I2S_M 8u
#endif
