/* Linker script: whole program in internal RAM, loaded by the chip ROM.
 * IRAM (SRAM0, non-cache part): 0x40080000, 128 KB
 * DRAM (SRAM2):                 0x3FFB0000 .. 0x3FFDFFFF (DMA-capable)
 * 0x3FFE0000+ is left alone: the ROM uses it for its own stack/data.
 */
ENTRY(call_start_cpu0)

MEMORY
{
    iram (rx)  : ORIGIN = 0x40080000, LENGTH = 0x20000
    dram (rw)  : ORIGIN = 0x3FFB0000, LENGTH = 0x30000
}

SECTIONS
{
    .vectors : {
        KEEP(*(.vectors))              /* must be first: VECBASE = 0x40080000 */
    } > iram

    .iram.text : {
        . = ALIGN(4);
        *(.literal .literal.*)         /* L32R literals must sit BEFORE the code */
        *(.text .text.*)
    } > iram

    .dram.data : {
        . = ALIGN(4);
        *(.rodata .rodata.* .data .data.* .sdata .sdata.*)
        . = ALIGN(4);
    } > dram

    .bss (NOLOAD) : {
        . = ALIGN(4);
        _bss_start = .;
        *(.bss .bss.* .sbss .sbss.* COMMON)
        . = ALIGN(4);
        _bss_end = .;
    } > dram

    /DISCARD/ : { *(.comment) *(.xtensa.info) *(.xt.prop*) *(.xt.lit*) }
}
