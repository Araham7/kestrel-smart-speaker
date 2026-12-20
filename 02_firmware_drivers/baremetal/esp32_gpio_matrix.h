/* ESP32 GPIO matrix + IO_MUX + DPORT clock gating
 * Verified against ESP32 TRM v5.9:
 *   Ch.6  (GPIO matrix procedure p.117-119, GPIO_FUNC regs p.146-147,
 *          IO_MUX_x_REG p.149, register summary)
 *   Ch.12 (DPORT_PERIP_CLK_EN_REG / DPORT_PERIP_RST_EN_REG p.255-256)
 *   Ch.4/6 signal table (I2S0 signal indices)
 */
#ifndef ESP32_GPIO_MATRIX_H
#define ESP32_GPIO_MATRIX_H
#include <stdint.h>

#define REG32(addr)  (*(volatile uint32_t *)(uintptr_t)(addr))

/* ---------- DPORT clock gate / reset ---------- */
#define DPORT_PERIP_CLK_EN_REG   0x3FF000C0u
#define DPORT_PERIP_RST_EN_REG   0x3FF000C4u
#define DPORT_I2S0_BIT           (1u << 4)
#define DPORT_I2S1_BIT           (1u << 21)

/* ---------- GPIO matrix ---------- */
#define GPIO_ENABLE_REG          0x3FF44020u
#define GPIO_ENABLE_W1TS_REG     0x3FF44024u
#define GPIO_ENABLE_W1TC_REG     0x3FF44028u
#define GPIO_FUNC_IN_SEL_CFG(y)  (0x3FF44130u + 4u * (y))   /* y = signal index */
#define GPIO_FUNC_OUT_SEL_CFG(n) (0x3FF44530u + 4u * (n))   /* n = GPIO number  */

/* GPIO_FUNCy_IN_SEL_CFG_REG fields */
#define GPIO_FUNC_IN_SEL_M       0x3Fu          /* bits 5:0 = GPIO number */
#define GPIO_FUNC_IN_INV_SEL     (1u << 6)
#define GPIO_SIG_IN_SEL          (1u << 7)      /* 1 = route through matrix */

/* GPIO_FUNCn_OUT_SEL_CFG_REG fields */
#define GPIO_FUNC_OUT_SEL_M      0x1FFu         /* bits 8:0 = signal index */
#define GPIO_FUNC_OUT_INV_SEL    (1u << 9)
#define GPIO_FUNC_OEN_SEL        (1u << 10)     /* 1 = OE from GPIO_ENABLE_REG */
#define GPIO_FUNC_OEN_INV_SEL    (1u << 11)

/* ---------- IO_MUX_x_REG fields ---------- */
#define IO_MUX_MCU_SEL_S         12             /* bits 14:12 */
#define IO_MUX_MCU_SEL_M         (0x7u << 12)
#define IO_MUX_FUN_DRV_S         10             /* bits 11:10 */
#define IO_MUX_FUN_DRV_M         (0x3u << 10)
#define IO_MUX_FUN_IE            (1u << 9)
#define IO_MUX_FUN_WPU           (1u << 8)
#define IO_MUX_FUN_WPD           (1u << 7)
#define IO_MUX_FUNC_GPIO         2u             /* Function 2 = GPIO, all pins */

/* IO_MUX register addresses for the pins we use (TRM Table 6.12-2) */
#define IO_MUX_GPIO18_REG        0x3FF49070u
#define IO_MUX_GPIO19_REG        0x3FF49074u
#define IO_MUX_GPIO23_REG        0x3FF4908Cu
#define IO_MUX_GPIO17_REG        0x3FF49050u
#define IO_MUX_GPIO21_REG        0x3FF4907Cu
#define IO_MUX_GPIO22_REG        0x3FF49080u

/* ---------- I2S0 signal indices in GPIO matrix ---------- */
#define I2S0I_BCK_OUT_IDX        27u   /* RX master: BCK goes OUT */
#define I2S0I_WS_OUT_IDX         28u   /* RX master: WS goes OUT  */
#define I2S0I_DATA_IN15_IDX      155u  /* I2S mode serial data in = Data_in[15] */

/* ---------- I2S1 signal indices (TX to amplifier) ---------- */
#define I2S1O_BCK_OUT_IDX        24u   /* TX master: BCK out */
#define I2S1O_WS_OUT_IDX         26u   /* TX master: WS out  */
#define I2S1O_DATA_OUT23_IDX     189u  /* I2S mode serial data out = Data_out[23] */

/* Peripheral output -> GPIO pin (TRM 6.3.2) */
static inline void gpio_matrix_out(uint32_t gpio, uint32_t sig_idx, uint32_t iomux_reg)
{
    REG32(GPIO_FUNC_OUT_SEL_CFG(gpio)) = (sig_idx & GPIO_FUNC_OUT_SEL_M) | GPIO_FUNC_OEN_SEL;
    REG32(GPIO_ENABLE_W1TS_REG) = (1u << gpio);               /* GPIO 0-31 only */
    uint32_t v = REG32(iomux_reg);
    v &= ~(IO_MUX_MCU_SEL_M | IO_MUX_FUN_WPU | IO_MUX_FUN_WPD);
    v |= (IO_MUX_FUNC_GPIO << IO_MUX_MCU_SEL_S);
    REG32(iomux_reg) = v;
}

/* GPIO pin -> peripheral input (TRM 6.2.2) */
static inline void gpio_matrix_in(uint32_t gpio, uint32_t sig_idx, uint32_t iomux_reg)
{
    REG32(GPIO_FUNC_IN_SEL_CFG(sig_idx)) = (gpio & GPIO_FUNC_IN_SEL_M) | GPIO_SIG_IN_SEL;
    REG32(GPIO_FUNC_OUT_SEL_CFG(gpio)) = 256u | GPIO_FUNC_OEN_SEL; /* 256 = plain GPIO */
    REG32(GPIO_ENABLE_W1TC_REG) = (1u << gpio);               /* output driver off */
    uint32_t v = REG32(iomux_reg);
    v &= ~(IO_MUX_MCU_SEL_M | IO_MUX_FUN_WPU | IO_MUX_FUN_WPD);
    v |= (IO_MUX_FUNC_GPIO << IO_MUX_MCU_SEL_S) | IO_MUX_FUN_IE;
    REG32(iomux_reg) = v;
}
#endif
