/* Tiny WAV reader/writer for 16-bit PCM mono (host tools only) */
#ifndef WAV_IO_H
#define WAV_IO_H
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int16_t *wav_read(const char *path, int *n_out, int *fs_out)
{
    FILE *f = fopen(path, "rb");
    if (!f) { fprintf(stderr, "cannot open %s\n", path); return NULL; }
    uint8_t h[12];
    if (fread(h, 1, 12, f) != 12 || memcmp(h, "RIFF", 4) || memcmp(h + 8, "WAVE", 4)) {
        fprintf(stderr, "%s: not a WAV\n", path); fclose(f); return NULL;
    }
    int ch = 0, bits = 0, fs = 0;
    for (;;) {
        uint8_t c[8];
        if (fread(c, 1, 8, f) != 8) { fprintf(stderr, "%s: no data chunk\n", path); fclose(f); return NULL; }
        uint32_t sz = c[4] | c[5] << 8 | c[6] << 16 | (uint32_t)c[7] << 24;
        if (!memcmp(c, "fmt ", 4)) {
            uint8_t fm[40] = {0};
            if (fread(fm, 1, sz < 40 ? sz : 40, f) == 0) break;
            if (sz > 40) fseek(f, sz - 40, SEEK_CUR);
            ch = fm[2] | fm[3] << 8;
            fs = fm[4] | fm[5] << 8 | fm[6] << 16 | fm[7] << 24;
            bits = fm[14] | fm[15] << 8;
        } else if (!memcmp(c, "data", 4)) {
            if (ch != 1 || bits != 16) { fprintf(stderr, "%s: need 16-bit mono\n", path); fclose(f); return NULL; }
            int n = (int)(sz / 2);
            int16_t *buf = malloc((size_t)n * 2);
            n = (int)fread(buf, 2, (size_t)n, f);
            fclose(f);
            *n_out = n; *fs_out = fs;
            return buf;
        } else {
            fseek(f, sz + (sz & 1), SEEK_CUR);
        }
    }
    fclose(f);
    return NULL;
}

static void put32(FILE *f, uint32_t v) { fputc(v & 255, f); fputc(v >> 8 & 255, f); fputc(v >> 16 & 255, f); fputc(v >> 24 & 255, f); }
static void put16(FILE *f, uint16_t v) { fputc(v & 255, f); fputc(v >> 8 & 255, f); }

static int wav_write(const char *path, const int16_t *x, int n, int fs)
{
    FILE *f = fopen(path, "wb");
    if (!f) return -1;
    fwrite("RIFF", 1, 4, f); put32(f, 36 + (uint32_t)n * 2); fwrite("WAVEfmt ", 1, 8, f);
    put32(f, 16); put16(f, 1); put16(f, 1); put32(f, (uint32_t)fs); put32(f, (uint32_t)fs * 2);
    put16(f, 2); put16(f, 16); fwrite("data", 1, 4, f); put32(f, (uint32_t)n * 2);
    fwrite(x, 2, (size_t)n, f);
    fclose(f);
    return 0;
}
#endif
