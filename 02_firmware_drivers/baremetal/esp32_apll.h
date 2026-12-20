/* ESP32 Audio PLL (APLL) driver + I2S clock from APLL
 *
 * Why: PLL_F160M (160 MHz) cannot be divided exactly to 44.1 / 48 kHz audio
 * clocks, and fractional division adds jitter (TRM Sec 22.3 notice).
 * APLL can be tuned to an exact audio frequency.
 *
 * What the TRM gives (v5.9):
 *   - Formula + ranges (Ch.7, p.170):
 *       f_out = f_xtal * (sdm2 + sdm1/2^8 + sdm0/2^16 + 4) / (2 * (odiv + 2))
 *       350 MHz < f_xtal * (sdm2 + sdm1/2^8 + sdm0/2^16 + 4) < 500 MHz
 *       sdm0, sdm1 not available on chip revision 0
 *   - Power: RTC_CNTL_ANA_CONF_REG (0x3FF48030) bit 24 PLLA_FORCE_PU,
 *            bit 23 PLLA_FORCE_PD (reset = 1, i.e. APLL off)  (Reg 9.11, p.201)
 *   - I2S side: I2S_CLKM_CONF_REG bit 21 I2S_CLKA_ENA = 1 -> APLL (p.446)
 *
 * What the TRM does NOT give: where sdm0/1/2 and odiv are written.
 * They live on the chip's internal analog I2C bus (block 0x6D, host 3).
 * Only the mask-ROM routines can write that bus. ROM addresses, register
 * numbers and the calibration/"SDM stop" sequence are taken as REFERENCE DATA
 * from ESP-IDF v5.2.2 (esp32.rom.ld, regi2c_apll.h, clk_tree_ll.h, rtc_clk.c).
 * No ESP-IDF code is linked.                         [UNVERIFIED on hardware]
 *
 * Works in both bare-metal and ESP-IDF builds. In ESP-IDF builds with Wi-Fi,
 * define APLL_USE_IDF_REGI2C_LOCK so our ROM calls take IDF's regi2c lock
 * (the Wi-Fi PHY uses the same analog bus).
 */
#ifndef ESP32_APLL_H
#define ESP32_APLL_H
#include <stdint.h>
#include "i2s_registers.h"

#ifdef APLL_USE_IDF_REGI2C_LOCK
#include "esp_private/regi2c_ctrl.h"
#define APLL_LOCK()    regi2c_enter_critical()
#define APLL_UNLOCK()  regi2c_exit_critical()
#else
#define APLL_LOCK()    do { } while (0)
#define APLL_UNLOCK()  do { } while (0)
#endif

#define APLL_REG32(a)  (*(volatile uint32_t *)(uintptr_t)(a))

/* ---- power (TRM) ---- */
#define RTC_CNTL_ANA_CONF_REG     0x3FF48030u
#define RTC_PLLA_FORCE_PD         (1u << 23)
#define RTC_PLLA_FORCE_PU         (1u << 24)

/* ---- chip revision: EFUSE_BLK0_RDATA3_REG bit 15 = CHIP_VER_REV1 [UNVERIFIED] ---- */
#define EFUSE_BLK0_RDATA3_REG     0x3FF5A00Cu
#define EFUSE_CHIP_VER_REV1       (1u << 15)

/* ---- mask-ROM analog-I2C routines (fixed addresses inside the chip) ---- */
typedef void    (*rom_i2c_wmask_fn)(uint8_t block, uint8_t host, uint8_t reg,
                                    uint8_t msb, uint8_t lsb, uint8_t data);
typedef uint8_t (*rom_i2c_rmask_fn)(uint8_t block, uint8_t host, uint8_t reg,
                                    uint8_t msb, uint8_t lsb);
typedef uint8_t (*rom_i2c_w_fn)(uint8_t block, uint8_t host, uint8_t reg, uint8_t data);
#ifndef ROM_I2C_WRITE_REG
#define ROM_I2C_WRITE_REG       ((rom_i2c_w_fn)    0x400041A4u)
#endif
#define ROM_I2C_WRITE_REG_MASK  ((rom_i2c_wmask_fn)0x400041FCu)
#define ROM_I2C_READ_REG_MASK   ((rom_i2c_rmask_fn)0x400041C0u)

/* ---- APLL analog registers (block, host, reg, msb, lsb) ---- */
#define I2C_APLL               0x6D
#define I2C_APLL_HOSTID        3
#define APLL_IR_CAL_DELAY      0          /* full byte */
#define APLL_OR_CAL_END        3, 7, 7
#define APLL_OR_OUTPUT_DIV     4, 4, 0
#define APLL_SDM_STOP          5          /* full byte */
#define APLL_DSDM2             7, 5, 0
#define APLL_DSDM1             8, 7, 0
#define APLL_DSDM0             9, 7, 0

#define APLL_W(reg_msb_lsb, v)  ROM_I2C_WRITE_REG_MASK(I2C_APLL, I2C_APLL_HOSTID, reg_msb_lsb, (uint8_t)(v))
#define APLL_R(reg_msb_lsb)     ROM_I2C_READ_REG_MASK (I2C_APLL, I2C_APLL_HOSTID, reg_msb_lsb)
#define APLL_WB(reg, v)         ROM_I2C_WRITE_REG     (I2C_APLL, I2C_APLL_HOSTID, reg, (uint8_t)(v))

/* ---- precomputed settings, xtal 40 MHz, for I2S N=2 (b=0,a=1), M=8, 32-bit stereo
 *      f_apll = fs * 32 bits * 2 ch * M(8) * N(2) = fs * 1024
 *      (values from tools/apll_calc.py, error < 0.31 ppm)                    */
typedef struct { uint32_t fs; uint8_t odiv, sdm2, sdm1, sdm0; } apll_preset_t;
static const apll_preset_t apll_presets[] = {
    { 16000, 9, 5,   2, 222 },   /* 16.384000 MHz, num 360.448 MHz */
    { 22050, 6, 5,   8,  28 },   /* 22.579200 MHz, num 361.267 MHz */
    { 32000, 4, 5, 212, 149 },   /* 32.768000 MHz, num 393.216 MHz */
    { 44100, 2, 5,   8,  28 },   /* 45.158400 MHz, num 361.267 MHz */
    { 48000, 2, 5, 212, 149 },   /* 49.152000 MHz, num 393.216 MHz */
};
#define APLL_I2S_N   2u
#define APLL_I2S_M   8u
#define APLL_I2S_BITS 32u

static inline int esp32_chip_is_rev0(void)
{
    return (APLL_REG32(EFUSE_BLK0_RDATA3_REG) & EFUSE_CHIP_VER_REV1) == 0;
}

/* Power up APLL and program it. Returns 0 ok, -1 calibration timeout. */
static inline int apll_set(uint8_t odiv, uint8_t sdm2, uint8_t sdm1, uint8_t sdm0)
{
    int rev0 = esp32_chip_is_rev0();
    if (rev0) { sdm0 = 0; sdm1 = 0; }                    /* TRM: not on rev0 */

    APLL_REG32(RTC_CNTL_ANA_CONF_REG) &= ~RTC_PLLA_FORCE_PD;
    APLL_REG32(RTC_CNTL_ANA_CONF_REG) |=  RTC_PLLA_FORCE_PU;

    APLL_LOCK();
    APLL_W(APLL_DSDM2, sdm2);
    APLL_W(APLL_DSDM0, sdm0);
    APLL_W(APLL_DSDM1, sdm1);
    APLL_WB(APLL_SDM_STOP, 0x09);                        /* restart sigma-delta */
    APLL_WB(APLL_SDM_STOP, rev0 ? 0x69 : 0x49);
    APLL_W(APLL_OR_OUTPUT_DIV, odiv);
    APLL_WB(APLL_IR_CAL_DELAY, 0x0F);                    /* calibration */
    APLL_WB(APLL_IR_CAL_DELAY, 0x3F);
    APLL_WB(APLL_IR_CAL_DELAY, 0x1F);
    uint32_t guard = 2000000u;
    while (!APLL_R(APLL_OR_CAL_END) && --guard) { }
    APLL_UNLOCK();
    return guard ? 0 : -1;
}

static inline void apll_off(void)
{
    APLL_REG32(RTC_CNTL_ANA_CONF_REG) &= ~RTC_PLLA_FORCE_PU;
    APLL_REG32(RTC_CNTL_ANA_CONF_REG) |=  RTC_PLLA_FORCE_PD;
}

static inline const apll_preset_t *apll_find(uint32_t fs)
{
    for (uint32_t i = 0; i < sizeof(apll_presets) / sizeof(apll_presets[0]); i++)
        if (apll_presets[i].fs == fs) return &apll_presets[i];
    return 0;
}

/* Point one I2S controller's TX (tx=1) or RX (tx=0) clock at the APLL.
 * NOTE: one APLL is shared by I2S0 and I2S1 -> both on APLL must use the
 * same rate. Our design keeps the mic (I2S0) on PLL_F160M at 16 kHz, so the
 * speaker (I2S1) can own the APLL. */
static inline int i2s_set_clock_apll(uint32_t base, uint32_t fs, int tx)
{
    const apll_preset_t *p = apll_find(fs);
    if (!p) return -1;
    if (apll_set(p->odiv, p->sdm2, p->sdm1, p->sdm0) != 0) return -2;

    uint32_t clkm = I2S_REG(base, I2S_CLKM_CONF_OFF);
    clkm &= ~(I2S_CLKM_DIV_NUM_M | I2S_CLKM_DIV_B_M | I2S_CLKM_DIV_A_M);
    clkm |= (APLL_I2S_N << I2S_CLKM_DIV_NUM_S) | (0u << I2S_CLKM_DIV_B_S)
          | (1u << I2S_CLKM_DIV_A_S) | I2S_CLKA_ENA;
    I2S_REG(base, I2S_CLKM_CONF_OFF) = clkm;

    uint32_t sr = I2S_REG(base, I2S_SAMPLE_RATE_CONF_OFF);
    if (tx) {
        sr &= ~(I2S_TX_BCK_DIV_NUM_M | I2S_TX_BITS_MOD_M);
        sr |= (APLL_I2S_M << I2S_TX_BCK_DIV_NUM_S) | (APLL_I2S_BITS << I2S_TX_BITS_MOD_S);
    } else {
        sr &= ~(I2S_RX_BCK_DIV_NUM_M | I2S_RX_BITS_MOD_M);
        sr |= (APLL_I2S_M << I2S_RX_BCK_DIV_NUM_S) | (APLL_I2S_BITS << I2S_RX_BITS_MOD_S);
    }
    I2S_REG(base, I2S_SAMPLE_RATE_CONF_OFF) = sr;
    return 0;
}

/* Change the speaker sample rate on the fly (stop TX, re-clock, start).
 * 16 kHz also works on PLL_F160M, but via APLL it has zero jitter. */
static inline int i2s_tx_change_rate(uint32_t base, uint32_t fs)
{
    I2S_REG(base, I2S_CONF_OFF) &= ~I2S_TX_START;
    int r = i2s_set_clock_apll(base, fs, 1);
    I2S_REG(base, I2S_CONF_OFF) |= I2S_TX_START;
    return r;
}
#endif
