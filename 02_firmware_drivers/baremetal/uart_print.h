/* Minimal UART0 text output, register level (no printf, no libc).
 * TRM Ch.19: UART_FIFO_REG 0x3FF40000, UART_STATUS_REG 0x3FF4001C,
 * UART_TXFIFO_CNT = bits 23:16 (Register 19.8). TX FIFO = 128 bytes.
 * Baud rate: the ROM bootloader already set UART0 to 115200 with APB = 40 MHz,
 * and we never change APB, so we just push bytes.
 */
#ifndef UART_PRINT_H
#define UART_PRINT_H
#include <stdint.h>
#include "esp32_gpio_matrix.h"

#define UART0_FIFO_REG      0x3FF40000u
#define UART0_STATUS_REG    0x3FF4001Cu
#define UART_TXFIFO_CNT(s)  (((s) >> 16) & 0xFFu)

static inline void uart_putc(char c)
{
    while (UART_TXFIFO_CNT(REG32(UART0_STATUS_REG)) >= 126u) { }
    REG32(UART0_FIFO_REG) = (uint32_t)(uint8_t)c;
}

static inline void uart_puts(const char *s)
{
    while (*s) { if (*s == '\n') uart_putc('\r'); uart_putc(*s++); }
}

static inline void uart_put_dec(int32_t v)
{
    char buf[12]; int i = 0;
    uint32_t u = (v < 0) ? (uint32_t)(-(v + 1)) + 1u : (uint32_t)v;
    if (v < 0) uart_putc('-');
    do { buf[i++] = (char)('0' + (u % 10u)); u /= 10u; } while (u);
    while (i) uart_putc(buf[--i]);
}

static inline void uart_put_hex(uint32_t v)
{
    uart_puts("0x");
    for (int s = 28; s >= 0; s -= 4) uart_putc("0123456789ABCDEF"[(v >> s) & 0xFu]);
}
#endif
