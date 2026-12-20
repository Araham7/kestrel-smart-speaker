/* ESP32 (Xtensa LX6) vector table + Level-1 interrupt entry, bare metal.
 *
 * VECBASE points here (set in main.c). Offsets are fixed by the Xtensa
 * "relocatable vectors" layout used on ESP32:
 *   0x000 WindowOverflow4    0x040 WindowUnderflow4
 *   0x080 WindowOverflow8    0x0C0 WindowUnderflow8
 *   0x100 WindowOverflow12   0x140 WindowUnderflow12
 *   0x180 Level2  0x1C0 Level3  0x200 Level4  0x240 Level5
 *   0x280 Debug   0x2C0 NMI
 *   0x300 KernelException    0x340 UserException    0x3C0 DoubleException
 *
 * Level-1 interrupts arrive as an *exception* with EXCCAUSE = 4
 * (Kernel vector if PS.UM = 0, User vector if PS.UM = 1).
 *
 * Window handlers: the standard Xtensa windowed-ABI spill/fill code.
 * C code uses the windowed ABI (call4/8/12 + entry/retw), so these MUST exist
 * once we move VECBASE away from the ROM's table.
 */

#define EXCCAUSE_LEVEL1_INT   4
#define PS_C_CONTEXT          0x00040021   /* WOE=1, UM=1, EXCM=0, INTLEVEL=1 */

/* Exception frame layout (bytes from a1 after allocation) */
#define F_A0      0
#define F_A1      4
#define F_A2      8
#define F_A3     12
#define F_A4     16
#define F_A5     20
#define F_A6     24
#define F_A7     28
#define F_A8     32
#define F_A9     36
#define F_A10    40
#define F_A11    44
#define F_A12    48
#define F_A13    52
#define F_A14    56
#define F_A15    60
#define F_PS     64
#define F_EPC1   68
#define F_SAR    72
#define F_LBEG   76
#define F_LEND   80
#define F_LCOUNT 84
#define F_SIZE   112   /* 88 used + gap, multiple of 16 */

    .section .vectors, "ax"
    .global _vector_table
    .align 1024
_vector_table:

    .org 0x000
_WindowOverflow4:
    s32e    a0, a5, -16
    s32e    a1, a5, -12
    s32e    a2, a5, -8
    s32e    a3, a5, -4
    rfwo

    .org 0x040
_WindowUnderflow4:
    l32e    a0, a5, -16
    l32e    a1, a5, -12
    l32e    a2, a5, -8
    l32e    a3, a5, -4
    rfwu

    .org 0x080
_WindowOverflow8:
    s32e    a0, a9, -16
    l32e    a0, a1, -12
    s32e    a2, a9, -8
    s32e    a1, a9, -12
    s32e    a3, a9, -4
    s32e    a4, a0, -32
    s32e    a5, a0, -28
    s32e    a6, a0, -24
    s32e    a7, a0, -20
    rfwo

    .org 0x0C0
_WindowUnderflow8:
    l32e    a1, a9, -12
    l32e    a0, a9, -16
    l32e    a7, a1, -12
    l32e    a2, a9, -8
    l32e    a4, a7, -32
    l32e    a3, a9, -4
    l32e    a5, a7, -28
    l32e    a6, a7, -24
    l32e    a7, a7, -20
    rfwu

    .org 0x100
_WindowOverflow12:
    s32e    a0, a13, -16
    l32e    a0, a1, -12
    s32e    a1, a13, -12
    s32e    a2, a13, -8
    s32e    a3, a13, -4
    s32e    a4, a0, -48
    s32e    a5, a0, -44
    s32e    a6, a0, -40
    s32e    a7, a0, -36
    s32e    a8, a0, -32
    s32e    a9, a0, -28
    s32e    a10, a0, -24
    s32e    a11, a0, -20
    rfwo

    .org 0x140
_WindowUnderflow12:
    l32e    a1, a13, -12
    l32e    a0, a13, -16
    l32e    a11, a1, -12
    l32e    a2, a13, -8
    l32e    a4, a11, -48
    l32e    a8, a11, -32
    l32e    a3, a13, -4
    l32e    a5, a11, -44
    l32e    a6, a11, -40
    l32e    a7, a11, -36
    l32e    a9, a11, -28
    l32e    a10, a11, -24
    l32e    a11, a11, -20
    rfwu

    /* Higher-level interrupts are never enabled by this firmware.
       If one fires anyway, stop here (visible with a debugger). */
    .org 0x180
_Level2Vector:   j _Level2Vector
    .org 0x1C0
_Level3Vector:   j _Level3Vector
    .org 0x200
_Level4Vector:   j _Level4Vector
    .org 0x240
_Level5Vector:   j _Level5Vector
    .org 0x280
_DebugVector:    j _DebugVector
    .org 0x2C0
_NMIVector:      j _NMIVector

    .org 0x300
_KernelExceptionVector:
    wsr     a0, excsave1
    j       _exc_common

    .org 0x340
_UserExceptionVector:
    wsr     a0, excsave1
    j       _exc_common

    .org 0x3C0
_DoubleExceptionVector:
    j       _DoubleExceptionVector

    .org 0x400


/* ------------------------------------------------------------------------ */
    .text
    .literal_position
    .align 4
_exc_common:
    rsr     a0, exccause
    beqi    a0, EXCCAUSE_LEVEL1_INT, _level1_entry
    j       _fatal_entry

/* Level-1 interrupt: save full context, call C, restore, rfe */
    .align 4
_level1_entry:
    addi    a1, a1, -F_SIZE            /* frame below interrupted sp */
    s32i    a2,  a1, F_A2
    s32i    a3,  a1, F_A3
    s32i    a4,  a1, F_A4
    s32i    a5,  a1, F_A5
    s32i    a6,  a1, F_A6
    s32i    a7,  a1, F_A7
    s32i    a8,  a1, F_A8
    s32i    a9,  a1, F_A9
    s32i    a10, a1, F_A10
    s32i    a11, a1, F_A11
    s32i    a12, a1, F_A12
    s32i    a13, a1, F_A13
    s32i    a14, a1, F_A14
    s32i    a15, a1, F_A15
    rsr     a2, excsave1               /* original a0 */
    s32i    a2, a1, F_A0
    addi    a2, a1, F_SIZE             /* original a1 (sp) */
    s32i    a2, a1, F_A1
    rsr     a2, ps
    s32i    a2, a1, F_PS
    rsr     a2, epc1
    s32i    a2, a1, F_EPC1
    rsr     a2, sar
    s32i    a2, a1, F_SAR
    rsr     a2, lbeg
    s32i    a2, a1, F_LBEG
    rsr     a2, lend
    s32i    a2, a1, F_LEND
    rsr     a2, lcount
    s32i    a2, a1, F_LCOUNT
    movi    a2, 0
    wsr     a2, lcount                 /* no zero-overhead loop inside handler */

    /* Leave exception mode so C code may take window over/underflows.
       INTLEVEL=1 keeps further level-1 interrupts masked (no nesting). */
    movi    a2, PS_C_CONTEXT
    wsr     a2, ps
    rsync

    call4   isr_dispatch               /* C: void isr_dispatch(void) */

    /* Back to exception mode with the original PS, then restore everything */
    l32i    a2, a1, F_PS
    wsr     a2, ps
    rsync
    l32i    a2, a1, F_EPC1
    wsr     a2, epc1
    l32i    a2, a1, F_SAR
    wsr     a2, sar
    l32i    a2, a1, F_LBEG
    wsr     a2, lbeg
    l32i    a2, a1, F_LEND
    wsr     a2, lend
    l32i    a2, a1, F_LCOUNT
    wsr     a2, lcount
    l32i    a0,  a1, F_A0
    l32i    a2,  a1, F_A2
    l32i    a3,  a1, F_A3
    l32i    a4,  a1, F_A4
    l32i    a5,  a1, F_A5
    l32i    a6,  a1, F_A6
    l32i    a7,  a1, F_A7
    l32i    a8,  a1, F_A8
    l32i    a9,  a1, F_A9
    l32i    a10, a1, F_A10
    l32i    a11, a1, F_A11
    l32i    a12, a1, F_A12
    l32i    a13, a1, F_A13
    l32i    a14, a1, F_A14
    l32i    a15, a1, F_A15
    l32i    a1,  a1, F_A1              /* sp last */
    rfe                                /* return to EPC1, PS.EXCM cleared */

/* Any other exception (illegal instruction, bad load/store, ...):
   report EXCCAUSE / EPC1 / EXCVADDR over UART and halt. */
    .align 4
_fatal_entry:
    addi    a1, a1, -F_SIZE
    rsr     a6, exccause               /* call4: callee a2..a4 = our a6..a8 */
    rsr     a7, epc1
    rsr     a8, excvaddr
    movi    a2, PS_C_CONTEXT
    wsr     a2, ps
    rsync
    call4   fatal_exception            /* never returns */
1:  j       1b
