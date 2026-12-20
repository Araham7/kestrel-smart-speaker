/* ESP32 Interrupt Matrix (DPORT) - register level
 * TRM v5.9 Ch.8 (Interrupt Matrix), Table 8.3-1 / 8.3-2, Sec 8.3.3;
 * Ch.12 register summary (DPORT_PRO_*_MAP_REG at 0x3FF00104 ... 0x3FF00214).
 *
 * 69 peripheral interrupt SOURCES (0..68) -> each has one PRO_CPU map register.
 * Writing a CPU interrupt number (0..31) into that register connects the
 * source to that CPU interrupt. Field = bits 4:0, reset value 16 (an internal
 * interrupt number = "not connected", TRM 8.3.3).
 *
 * I2S0 = source 32, I2S1 = source 33.
 */
#ifndef ESP32_INTR_MATRIX_H
#define ESP32_INTR_MATRIX_H
#include <stdint.h>
#include "esp32_gpio_matrix.h"   /* REG32 */

#define DPORT_PRO_MAP_BASE           0x3FF00104u
#define DPORT_PRO_MAP_REG(src)       (DPORT_PRO_MAP_BASE + 4u * (src))
#define DPORT_INT_SOURCES            69u
#define DPORT_MAP_M                  0x1Fu          /* bits 4:0 */

#define INT_SRC_I2S0                 32u            /* DPORT_PRO_I2S0_INT_MAP_REG 0x3FF00184 */
#define INT_SRC_I2S1                 33u            /* DPORT_PRO_I2S1_INT_MAP_REG 0x3FF00188 */

#define CPU_INT_DISCONNECT           16u            /* internal (Timer.2) -> not routed */

/* Level-triggered, priority-1 PERIPHERAL CPU interrupts (TRM Table 8.3-2) */
static const uint8_t cpu_int_level1[] = { 0, 1, 2, 3, 4, 5, 8, 9, 12, 13, 17, 18 };

static inline void intr_matrix_map(uint32_t src, uint32_t cpu_int)
{
    REG32(DPORT_PRO_MAP_REG(src)) = cpu_int & DPORT_MAP_M;
}

static inline void intr_matrix_unmap(uint32_t src)
{
    REG32(DPORT_PRO_MAP_REG(src)) = CPU_INT_DISCONNECT;
}

/* Is any peripheral source already routed to this PRO CPU interrupt? */
static inline int intr_matrix_in_use(uint32_t cpu_int)
{
    for (uint32_t s = 0; s < DPORT_INT_SOURCES; s++)
        if ((REG32(DPORT_PRO_MAP_REG(s)) & DPORT_MAP_M) == cpu_int) return 1;
    return 0;
}

/* Pick a level-1 CPU interrupt that no source uses yet (scan from the end,
 * low numbers are commonly taken by the framework). -1 if none free. */
static inline int intr_matrix_find_free_level1(void)
{
    for (int i = (int)sizeof(cpu_int_level1) - 1; i >= 0; i--)
        if (!intr_matrix_in_use(cpu_int_level1[i])) return cpu_int_level1[i];
    return -1;
}
#endif
