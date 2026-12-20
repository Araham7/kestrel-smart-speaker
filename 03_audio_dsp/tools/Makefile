# Host build of the DSP test tool (Linux/macOS/NUC)
CC ?= gcc
CFLAGS ?= -O2 -Wall -Wextra -std=c11
SRC := ../src/dsp_fft.c ../src/dsp_hpf.c ../src/dsp_aec.c ../src/dsp_ns.c \
       ../src/dsp_vad.c ../src/dsp_agc.c ../src/dsp_pipeline.c
dsp_wav: dsp_wav.c wav_io.h $(SRC) ../src/*.h
	$(CC) $(CFLAGS) -o $@ dsp_wav.c $(SRC) -lm
clean:
	rm -f dsp_wav
.PHONY: clean
