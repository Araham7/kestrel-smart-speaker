/* Bare-metal smart-speaker audio test - NO ESP-IDF, NO FreeRTOS, NO libc.
 *
 * Boot chain: chip mask ROM loads this image from flash offset 0x1000 into
 * IRAM/DRAM and jumps to call_start_cpu0() (ELF entry point).
 *
 *   I2S0 RX DMA <- INMP441   : GPIO18 SCK, GPIO19 WS, GPIO23 SD
 *   I2S1 TX DMA -> MAX98357A : GPIO21 BCLK, GPIO22 LRC, GPIO17 DIN
 *   UART0 (USB serial) 115200 : status prints
 */
#include <stdint.h>
#include "xtensa_cpu.h"
#include "soc_init.h"
#include "uart_print.h"
#include "audio_irq.h"
#include "esp32_apll.h"

#define MIC_LOOPBACK 0
#define APLL_DEMO    1   /* after the 16 kHz beep: switch speaker to APLL 48 kHz */

extern uint32_t _bss_start, _bss_end;      /* from linker script */
extern char _vector_table;                 /* from vectors.S     */

static int16_t pcm[AMP_DMA_FRAMES];

/* ---- called from vectors.S (windowed call4) ---- */
void isr_dispatch(void)
{
    uint32_t pending = cpu_get_interrupt() & cpu_get_intenable();
    if (audio_cpu_int >= 0 && (pending & (1u << audio_cpu_int))) {
        audio_isr();
        pending &= ~(1u << audio_cpu_int);
    }
    if (pending) {                          /* unexpected: mask it so we don't loop */
        cpu_set_intenable(cpu_get_intenable() & ~pending);
        cpu_clear_interrupt(pending);
    }
}

void fatal_exception(uint32_t cause, uint32_t epc, uint32_t vaddr)
{
    uart_puts("\n*** FATAL EXCEPTION cause=");
    uart_put_dec((int32_t)cause);
    uart_puts(" epc1=");     uart_put_hex(epc);
    uart_puts(" excvaddr="); uart_put_hex(vaddr);
    uart_puts(" ***\n");
    for (;;) { }
}

/* No libc: the compiler may still emit calls to these for struct copies or
   big zero-fills, so provide tiny versions. */
void *memset(void *d, int c, unsigned int n)
{ unsigned char *p = d; while (n--) *p++ = (unsigned char)c; return d; }
void *memcpy(void *d, const void *s, unsigned int n)
{ unsigned char *a = d; const unsigned char *b = s; while (n--) *a++ = *b++; return d; }

static void zero_bss(void)
{
    for (uint32_t *p = &_bss_start; p < &_bss_end; p++) *p = 0;
}

void call_start_cpu0(void)
{
    (void)cpu_set_intlevel(5);             /* mask everything during setup */
    cpu_set_intenable(0);

    wdt_disable_all();                     /* 1. watchdogs off (first!)   */
    zero_bss();                            /* 2. C globals = 0            */
    cpu_set_vecbase((uint32_t)(uintptr_t)&_vector_table);   /* 3. our vectors */

    uart_puts("\nbare-metal audio: boot ok\n");

    bbpll_enable_320m();                   /* 4. PLL for PLL_F160M (I2S) */
    uart_puts("bbpll 320 MHz requested\n");

    if (audio_irq_init() != 0) {           /* 5. DMA + interrupt matrix  */
        uart_puts("no free CPU interrupt!\n");
        for (;;) { }
    }
    uart_puts("audio irq on CPU int ");
    uart_put_dec(audio_cpu_int);
    uart_puts("\n");

    (void)cpu_set_intlevel(0);             /* 6. interrupts live          */

    /* 0.5 s beep: 256 samples = 16 full 1 kHz cycles per block */
    static const int16_t sine16[16] = {
            0,  3135,  5793,  7568,  8192,  7568,  5793,  3135,
            0, -3135, -5793, -7568, -8192, -7568, -5793, -3135 };
    for (uint32_t i = 0; i < AMP_DMA_FRAMES; i++) pcm[i] = sine16[i % 16];
    for (int b = 0; b < 32; b++) max98357a_dma_fill(audio_amp_wait_free(), pcm);
    uart_puts("beep queued\n");

#if APLL_DEMO
    /* Same 16-sample sine table at 48 kHz = 3 kHz tone, 0.5 s via APLL clock.
       (MIC_LOOPBACK needs both at 16 kHz, so don't combine the two.) */
    for (int b = 0; b < 8; b++) (void)audio_amp_wait_free();   /* let the beep finish */
    int r = i2s_tx_change_rate(AMP_BASE, 48000);
    uart_puts("APLL 48 kHz: "); uart_puts(r == 0 ? "ok\n" : "FAILED\n");
    if (r == 0) {
        for (int b = 0; b < 94; b++) max98357a_dma_fill(audio_amp_wait_free(), pcm); /* 94 x 5.33 ms */
        uart_puts("3 kHz tone @48k queued\n");
    }
#endif

    int32_t peak = 0; int32_t sum_div = 0; uint32_t blocks = 0;
    for (;;) {
        const uint32_t *raw = audio_mic_wait();          /* CPU sleeps in waiti */
        int64_t sum = 0;
        for (uint32_t i = 0; i < MIC_DMA_WORDS; i++) {
            int32_t s = ((int32_t)raw[i]) >> 8;          /* 24-bit signed */
            int32_t a = (s < 0) ? -s : s;
            if (a > peak) peak = a;
            sum += s;
#if MIC_LOOPBACK
            pcm[i] = (int16_t)(s >> 8);
#endif
        }
        sum_div = (int32_t)(sum / (int64_t)MIC_DMA_WORDS);
#if MIC_LOOPBACK
        max98357a_dma_fill(audio_amp_wait_free(), pcm);
#endif
        if (++blocks == 31) {                            /* ~0.5 s */
            uart_puts("peak=");      uart_put_dec(peak);
            uart_puts(" mean=");     uart_put_dec(sum_div);
            uart_puts(" drops=");    uart_put_dec((int32_t)mic_drops);
            uart_puts(" dma_err=");  uart_put_dec((int32_t)dma_errors);
            uart_puts(" irqs=");     uart_put_dec((int32_t)isr_count);
            uart_puts("\n");
            peak = 0; blocks = 0;
        }
    }
}
