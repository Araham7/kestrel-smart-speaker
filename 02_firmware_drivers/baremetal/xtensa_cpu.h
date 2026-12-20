/* Xtensa LX6 (ESP32 CPU core) special-register helpers, inline asm.
 * These registers are part of the CPU core (Cadence Xtensa ISA), NOT the
 * ESP32 peripherals, so they are not in the ESP32 TRM. Names below are the
 * standard Xtensa special-register names understood by xtensa-esp32-elf-as.
 */
#ifndef XTENSA_CPU_H
#define XTENSA_CPU_H
#include <stdint.h>

/* VECBASE: base address of our vector table (must be 1 KB aligned) */
static inline void cpu_set_vecbase(uint32_t addr)
{
    __asm__ volatile ("wsr %0, vecbase\n rsync" :: "r"(addr) : "memory");
}

/* INTENABLE: 1 bit per CPU interrupt (0..31). 1 = unmasked */
static inline uint32_t cpu_get_intenable(void)
{
    uint32_t v; __asm__ volatile ("rsr %0, intenable" : "=r"(v)); return v;
}
static inline void cpu_set_intenable(uint32_t v)
{
    __asm__ volatile ("wsr %0, intenable\n rsync" :: "r"(v) : "memory");
}

/* INTERRUPT: which CPU interrupts are pending right now */
static inline uint32_t cpu_get_interrupt(void)
{
    uint32_t v; __asm__ volatile ("rsr %0, interrupt" : "=r"(v)); return v;
}

/* INTCLEAR: clear pending EDGE/software interrupts (level ones clear at source) */
static inline void cpu_clear_interrupt(uint32_t mask)
{
    __asm__ volatile ("wsr %0, intclear\n rsync" :: "r"(mask) : "memory");
}

/* PS.INTLEVEL: rsil sets the level and returns the old PS */
#define cpu_set_intlevel(level) ({ uint32_t _ps; \
    __asm__ volatile ("rsil %0, " #level : "=r"(_ps) :: "memory"); _ps; })

/* Sleep the CPU until any enabled interrupt arrives (PS.INTLEVEL becomes 0) */
static inline void cpu_waiti(void)
{
    __asm__ volatile ("waiti 0" ::: "memory");
}

/* CCOUNT: free-running CPU cycle counter (increments every CPU clock) */
static inline uint32_t cpu_ccount(void)
{
    uint32_t v; __asm__ volatile ("rsr %0, ccount" : "=r"(v)); return v;
}
#endif
