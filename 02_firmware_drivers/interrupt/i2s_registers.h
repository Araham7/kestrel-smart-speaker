/* ESP32 I2S register map - verified against ESP32 TRM Chapter 22
 * (CONF bits: p.433, offsets: p.430, CLKM/SAMPLE_RATE: p.446-447) */
#ifndef I2S_REGISTERS_H
#define I2S_REGISTERS_H
#include <stdint.h>

#define I2S0_BASE  0x3FF4F000u
#define I2S1_BASE  0x3FF6D000u

#define I2S_REG(base, off)  (*(volatile uint32_t *)(uintptr_t)((base) + (off)))

/* Register offsets */
#define I2S_FIFO_WR_OFF           0x00   /* WO, TRM p.432 */
#define I2S_FIFO_RD_OFF           0x04   /* RO, TRM p.432 */
#define I2S_INT_RAW_OFF           0x0C
#define I2S_INT_ST_OFF            0x10
#define I2S_INT_ENA_OFF           0x14
#define I2S_INT_CLR_OFF           0x18
#define I2S_CONF_OFF              0x08
#define I2S_TIMING_OFF            0x1C
#define I2S_FIFO_CONF_OFF         0x20
#define I2S_RXEOF_NUM_OFF         0x24
#define I2S_CONF_CHAN_OFF         0x2C
#define I2S_LC_CONF_OFF           0x60
#define I2S_OUT_LINK_OFF          0x30
#define I2S_IN_LINK_OFF           0x34
#define I2S_OUT_EOF_DES_ADDR_OFF  0x38   /* RO: outlink descriptor that made EOF */
#define I2S_IN_EOF_DES_ADDR_OFF   0x3C   /* RO: inlink descriptor that made EOF  */
#define I2S_OUT_EOF_BFR_DES_ADDR_OFF 0x40
#define I2S_LC_STATE0_OFF         0x6C
#define I2S_LC_STATE1_OFF         0x70
#define I2S_CONF1_OFF             0xA0
#define I2S_CONF2_OFF             0xA8
#define I2S_CLKM_CONF_OFF         0xAC
#define I2S_SAMPLE_RATE_CONF_OFF  0xB0

/* I2S_CONF_REG bits (reset value: bits 12-15 = 1) */
#define I2S_TX_RESET        (1u << 0)
#define I2S_RX_RESET        (1u << 1)
#define I2S_TX_FIFO_RESET   (1u << 2)
#define I2S_RX_FIFO_RESET   (1u << 3)
#define I2S_TX_START        (1u << 4)
#define I2S_RX_START        (1u << 5)
#define I2S_TX_SLAVE_MOD    (1u << 6)
#define I2S_RX_SLAVE_MOD    (1u << 7)
#define I2S_TX_RIGHT_FIRST  (1u << 8)
#define I2S_RX_RIGHT_FIRST  (1u << 9)
#define I2S_TX_MSB_SHIFT    (1u << 10)
#define I2S_RX_MSB_SHIFT    (1u << 11)
#define I2S_TX_SHORT_SYNC   (1u << 12)
#define I2S_RX_SHORT_SYNC   (1u << 13)
#define I2S_TX_MONO         (1u << 14)
#define I2S_RX_MONO         (1u << 15)
#define I2S_TX_MSB_RIGHT    (1u << 16)
#define I2S_RX_MSB_RIGHT    (1u << 17)
#define I2S_SIG_LOOPBACK    (1u << 18)

/* I2S_INT_RAW/ST/ENA/CLR bits - TRM p.434 */
#define I2S_RX_TAKE_DATA_INT   (1u << 0)   /* RX FIFO almost full (> RX_DATA_NUM) */
#define I2S_TX_PUT_DATA_INT    (1u << 1)
#define I2S_RX_WFULL_INT       (1u << 2)   /* RX FIFO full -> overflow risk */
#define I2S_RX_REMPTY_INT      (1u << 3)
#define I2S_TX_WFULL_INT       (1u << 4)
#define I2S_TX_REMPTY_INT      (1u << 5)
#define I2S_RX_HUNG_INT        (1u << 6)
#define I2S_TX_HUNG_INT        (1u << 7)
#define I2S_IN_DONE_INT        (1u << 8)
#define I2S_IN_SUC_EOF_INT     (1u << 9)
#define I2S_OUT_DONE_INT       (1u << 11)
#define I2S_OUT_EOF_INT        (1u << 12)
#define I2S_IN_DSCR_ERR_INT    (1u << 13)
#define I2S_OUT_DSCR_ERR_INT   (1u << 14)
#define I2S_IN_DSCR_EMPTY_INT  (1u << 15)
#define I2S_OUT_TOTAL_EOF_INT  (1u << 16)

/* I2S_FIFO_CONF_REG (0x20) - TRM p.439, reset: DSCR_EN=1, DATA_NUM=32/32 */
#define I2S_RX_DATA_NUM_S          0
#define I2S_RX_DATA_NUM_M          (0x3Fu << 0)
#define I2S_TX_DATA_NUM_S          6
#define I2S_TX_DATA_NUM_M          (0x3Fu << 6)
#define I2S_DSCR_EN                (1u << 12)
#define I2S_TX_FIFO_MOD_S          13
#define I2S_TX_FIFO_MOD_M          (0x7u << 13)
#define I2S_RX_FIFO_MOD_S          16
#define I2S_RX_FIFO_MOD_M          (0x7u << 16)
#define I2S_TX_FIFO_MOD_FORCE_EN   (1u << 19)   /* TRM: always set to 1 */
#define I2S_RX_FIFO_MOD_FORCE_EN   (1u << 20)   /* TRM: always set to 1 */

/* RX_FIFO_MOD values - TRM Table 22.4-3 */
#define I2S_FIFO_16BIT_DUAL    0u
#define I2S_FIFO_16BIT_SINGLE  1u
#define I2S_FIFO_32BIT_DUAL    2u
#define I2S_FIFO_32BIT_SINGLE  3u

/* I2S_CONF_CHAN_REG (0x2C) - TRM p.440 */
#define I2S_TX_CHAN_MOD_S      0
#define I2S_TX_CHAN_MOD_M      (0x7u << 0)
#define I2S_RX_CHAN_MOD_S      3
#define I2S_RX_CHAN_MOD_M      (0x3u << 3)

/* I2S_OUT_LINK_REG / I2S_IN_LINK_REG (0x30 / 0x34) - TRM p.440 */
#define I2S_LINK_ADDR_M        0xFFFFFu       /* bits 19:0 = low 20 bits of 1st descriptor */
#define I2S_LINK_STOP          (1u << 28)
#define I2S_LINK_START         (1u << 29)     /* self-cleared by hardware (TRM 2.6) */
#define I2S_LINK_RESTART       (1u << 30)

/* I2S_LC_CONF_REG (0x60) - TRM p.443, reset value: OUT_EOF_MODE = 1 */
#define I2S_LC_IN_RST              (1u << 0)
#define I2S_LC_OUT_RST             (1u << 1)
#define I2S_LC_AHBM_FIFO_RST       (1u << 2)
#define I2S_LC_AHBM_RST            (1u << 3)
#define I2S_LC_IN_LOOP_TEST        (1u << 4)
#define I2S_LC_OUT_LOOP_TEST       (1u << 5)
#define I2S_LC_OUT_AUTO_WRBACK     (1u << 6)
#define I2S_LC_OUT_EOF_MODE        (1u << 8)  /* 1: EOF when DMA popped all data from FIFO */
#define I2S_LC_OUTDSCR_BURST_EN    (1u << 9)
#define I2S_LC_INDSCR_BURST_EN     (1u << 10)
#define I2S_LC_OUT_DATA_BURST_EN   (1u << 11)
#define I2S_LC_CHECK_OWNER         (1u << 12)

/* I2S_CLKM_CONF_REG */
#define I2S_CLKM_DIV_NUM_S      0
#define I2S_CLKM_DIV_NUM_M      (0xFFu << 0)
#define I2S_CLKM_DIV_B_S        8
#define I2S_CLKM_DIV_B_M        (0x3Fu << 8)
#define I2S_CLKM_DIV_A_S        14
#define I2S_CLKM_DIV_A_M        (0x3Fu << 14)
#define I2S_CLKA_ENA            (1u << 21)

/* I2S_SAMPLE_RATE_CONF_REG */
#define I2S_TX_BCK_DIV_NUM_S    0
#define I2S_TX_BCK_DIV_NUM_M    (0x3Fu << 0)
#define I2S_RX_BCK_DIV_NUM_S    6
#define I2S_RX_BCK_DIV_NUM_M    (0x3Fu << 6)
#define I2S_TX_BITS_MOD_S       12
#define I2S_TX_BITS_MOD_M       (0x3Fu << 12)
#define I2S_RX_BITS_MOD_S       18
#define I2S_RX_BITS_MOD_M       (0x3Fu << 18)

#endif
