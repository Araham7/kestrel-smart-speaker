# Bare-metal build: only the Xtensa GCC toolchain + esptool (no ESP-IDF).
#   Toolchain: xtensa-esp32-elf-gcc (Espressif crosstool-NG release)
#   esptool:   pip install esptool
CROSS   ?= xtensa-esp32-elf-
CC      := $(CROSS)gcc
PORT    ?= /dev/ttyUSB0

CFLAGS  := -Os -std=gnu11 -Wall -Wextra -ffreestanding -fno-builtin \
           -mlongcalls -ffunction-sections -fdata-sections -nostdlib \
           -fno-tree-loop-distribute-patterns
LDFLAGS := -T esp32_baremetal.ld -nostdlib -Wl,--gc-sections -Wl,-Map=fw.map

all: fw.bin

fw.elf: main.c vectors.S *.h esp32_baremetal.ld
	$(CC) $(CFLAGS) -c vectors.S -o vectors.o
	$(CC) $(CFLAGS) -c main.c    -o main.o
	$(CC) $(CFLAGS) $(LDFLAGS) vectors.o main.o -lgcc -o $@
	$(CROSS)size $@

# The ROM boots whatever image sits at flash offset 0x1000.
fw.bin: fw.elf
	esptool.py --chip esp32 elf2image --flash_mode dio --flash_freq 40m \
	    --flash_size 4MB -o $@ $<

flash: fw.bin
	esptool.py --chip esp32 -p $(PORT) -b 460800 write_flash 0x1000 fw.bin

monitor:
	python -m serial.tools.miniterm $(PORT) 115200

clean:
	rm -f *.o fw.elf fw.bin fw.map

.PHONY: all flash monitor clean
