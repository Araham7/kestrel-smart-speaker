/* Bare-metal SoC bring-up for ESP32 (no ESP-IDF):
 *   1. Watchdogs off   (TRM Ch.11, Sec 11.3.4 Flash Boot Protection)
 *   2. BBPLL on, 320 MHz so that PLL_F160M_CLK (I2S clock source) runs
 *   3. busy-wait delay using the CPU cycle counter
 *
 * CPU itself stays on XTAL (40 MHz on ESP32 DevKit V1), exactly as the ROM
 * bootloader left it. So APB = 40 MHz and the ROM's UART0 setup (115200 baud)
 * stays valid. 40 MHz CPU is plenty for 16 kHz audio bookkeeping.
 */
#ifndef SOC_INIT_H
#define SOC_INIT_H
#include <stdint.h>
#include "esp32_gpio_matrix.h"   /* REG32 */
#include "xtensa_cpu.h"

#define CPU_MHZ                    40u          /* XTAL, ROM default */

/* ---------- Watchdogs (TRM Ch.9 Reg 9.30, Ch.10 Reg 10.10, Ch.11) ---------- */
#define WDT_WKEY                   0x50D83AA1u  /* write-protect key */

#define RTC_CNTL_WDTCONFIG0_REG    0x3FF4808Cu
#define RTC_CNTL_WDTWPROTECT_REG   0x3FF480A4u
#define RTC_WDT_EN                 (1u << 31)
#define RTC_WDT_FLASHBOOT_MOD_EN   (1u << 10)

#define TIMG0_WDTCONFIG0_REG       0x3FF5F048u
#define TIMG0_WDTWPROTECT_REG      0x3FF5F064u
#define TIMG1_WDTCONFIG0_REG       0x3FF60048u
#define TIMG1_WDTWPROTECT_REG      0x3FF60064u
#define TIMG_WDT_EN                (1u << 31)
#define TIMG_WDT_FLASHBOOT_MOD_EN  (1u << 14)

static inline void wdt_disable_all(void)
{
    /* RTC watchdog (RWDT) */
    REG32(RTC_CNTL_WDTWPROTECT_REG) = WDT_WKEY;                   /* unlock */
    REG32(RTC_CNTL_WDTCONFIG0_REG) &= ~(RTC_WDT_EN | RTC_WDT_FLASHBOOT_MOD_EN);
    REG32(RTC_CNTL_WDTWPROTECT_REG) = 0;                          /* lock   */

    /* Main system watchdogs (MWDT) in timer group 0 and 1 */
    REG32(TIMG0_WDTWPROTECT_REG) = WDT_WKEY;
    REG32(TIMG0_WDTCONFIG0_REG) &= ~(TIMG_WDT_EN | TIMG_WDT_FLASHBOOT_MOD_EN);
    REG32(TIMG0_WDTWPROTECT_REG) = 0;

    REG32(TIMG1_WDTWPROTECT_REG) = WDT_WKEY;
    REG32(TIMG1_WDTCONFIG0_REG) &= ~(TIMG_WDT_EN | TIMG_WDT_FLASHBOOT_MOD_EN);
    REG32(TIMG1_WDTWPROTECT_REG) = 0;
}

/* ---------- Delay ---------- */
static inline void delay_us(uint32_t us)
{
    uint32_t start = cpu_ccount();
    uint32_t ticks = us * CPU_MHZ;
    while ((uint32_t)(cpu_ccount() - start) < ticks) { }
}

/* ---------- BBPLL (PLL_CLK) ----------
 * Power bits: TRM Register 9.1 RTC_CNTL_OPTIONS0_REG (0x3FF48000), p.196.
 * PLL frequency itself is set through the chip's INTERNAL analog I2C bus
 * ("regi2c"). That bus is NOT documented in the TRM; the only way to write it
 * is the routine baked into the chip's mask ROM (rom_i2c_writeReg). Its ROM
 * address and the BBPLL values below are taken from Espressif's open-source
 * ESP-IDF v5.2.2 (esp32.rom.ld, clk_tree_ll.h, regi2c_bbpll.h) as REFERENCE
 * DATA only - no IDF code is linked.  [UNVERIFIED on hardware]
 */
#define RTC_CNTL_OPTIONS0_REG          0x3FF48000u
#define RTC_OPT_BB_I2C_FORCE_PD        (1u << 6)
#define RTC_OPT_BBPLL_I2C_FORCE_PD     (1u << 8)
#define RTC_OPT_BBPLL_FORCE_PD         (1u << 10)
#define RTC_OPT_BIAS_I2C_FORCE_PD      (1u << 18)

typedef uint8_t (*rom_i2c_write_fn)(uint8_t block, uint8_t host_id,
                                    uint8_t reg_add, uint8_t data);
#ifndef ROM_I2C_WRITE_REG
#define ROM_I2C_WRITE_REG   ((rom_i2c_write_fn)0x400041A4u)   /* chip mask ROM */
#endif

#define I2C_BBPLL            0x66
#define I2C_BBPLL_HOSTID     4
#define BBPLL_IR_CAL_DELAY   0
#define BBPLL_IR_CAL_EXT_CAP 1
#define BBPLL_OC_LREF        2
#define BBPLL_OC_DIV_7_0     3
#define BBPLL_OC_ENB_FCAL    4
#define BBPLL_OC_DCUR        5
#define BBPLL_BBADC_DSMP     9
#define BBPLL_OC_ENB_VCON    10
#define BBPLL_ENDIV5         11
#define BBPLL_BBADC_CAL_7_0  12

static inline void bbpll_write(uint8_t reg, uint8_t val)
{
    ROM_I2C_WRITE_REG(I2C_BBPLL, I2C_BBPLL_HOSTID, reg, val);
}

/* Power up + configure BBPLL to 320 MHz for a 40 MHz crystal.
 * PLL_F160M_CLK = PLL_CLK / 2 (TRM 7.2.4.5) -> I2S clock source works. */
static inline void bbpll_enable_320m(void)
{
    /* 1. Power up internal I2C bias, then BBPLL and its I2C */
    REG32(RTC_CNTL_OPTIONS0_REG) &= ~RTC_OPT_BIAS_I2C_FORCE_PD;
    REG32(RTC_CNTL_OPTIONS0_REG) &= ~(RTC_OPT_BB_I2C_FORCE_PD |
                                      RTC_OPT_BBPLL_FORCE_PD  |
                                      RTC_OPT_BBPLL_I2C_FORCE_PD);
    /* 2. Reset-state calibration values */
    bbpll_write(BBPLL_IR_CAL_DELAY,   0x18);
    bbpll_write(BBPLL_IR_CAL_EXT_CAP, 0x20);
    bbpll_write(BBPLL_OC_ENB_FCAL,    0x9A);
    bbpll_write(BBPLL_OC_ENB_VCON,    0x00);
    bbpll_write(BBPLL_BBADC_CAL_7_0,  0x00);
    /* 3. 320 MHz from 40 MHz XTAL: div_ref=0, div7_0=32, div10_8=0, lref=0,
          dcur=6, bw=3 */
    bbpll_write(BBPLL_ENDIV5,     0x43);
    bbpll_write(BBPLL_BBADC_DSMP, 0x84);
    bbpll_write(BBPLL_OC_LREF,    (0u << 7) | (0u << 4) | 0u);
    bbpll_write(BBPLL_OC_DIV_7_0, 32);
    bbpll_write(BBPLL_OC_DCUR,    (3u << 6) | 6u);
    /* 4. Lock time (IDF uses 80 us with 150 kHz RTC clock; we wait 2x) */
    delay_us(160);
}
#endif
