/* Host CLI: run the Layer-3 pipeline over WAV files, exactly like the ESP32 does
 * frame by frame.
 *
 *   dsp_wav mic.wav out.wav [ref.wav] [options]
 *     --delay N      bulk delay speaker->mic (samples)
 *     --auto-delay   estimate delay from the first 2 s (needs ref)
 *     --taps N       AEC filter length (default 512)
 *     --no-aec --no-ns --no-agc
 *     --floor DB     NS gain floor (default -18)
 *     --csv FILE     per-frame log: frame,t,vad,llr,in_dbfs,out_dbfs,noise_dbfs,agc_db,erle_db,dt
 *     --bench        print processing speed
 *     --shadow C N   (tests) also run clean speech C and noise N through the SAME
 *                    HPF + NS gains -> writes C_out.wav / N_out.wav (use --no-aec --no-agc)
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "wav_io.h"
#include "../src/dsp_pipeline.h"

static dsp_t g_dsp;   /* ~25 KB, static like on the MCU */

int main(int argc, char **argv)
{
    if (argc < 3) { fprintf(stderr, "usage: %s mic.wav out.wav [ref.wav] [options]\n", argv[0]); return 1; }
    const char *mic_p = argv[1], *out_p = argv[2], *ref_p = NULL, *csv_p = NULL;
    const char *sh_c = NULL, *sh_n = NULL;
    dsp_cfg_t cfg; dsp_default_cfg(&cfg);
    int auto_delay = 0, bench = 0;
    for (int i = 3; i < argc; i++) {
        if (!strcmp(argv[i], "--delay") && i + 1 < argc) cfg.aec_delay = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--auto-delay")) auto_delay = 1;
        else if (!strcmp(argv[i], "--taps") && i + 1 < argc) cfg.aec_taps = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--no-aec")) cfg.aec_enable = 0;
        else if (!strcmp(argv[i], "--no-ns"))  cfg.ns_enable = 0;
        else if (!strcmp(argv[i], "--no-agc")) cfg.agc_enable = 0;
        else if (!strcmp(argv[i], "--floor") && i + 1 < argc) cfg.ns_floor_db = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--res") && i + 1 < argc) cfg.res_overest = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--csv") && i + 1 < argc) csv_p = argv[++i];
        else if (!strcmp(argv[i], "--bench")) bench = 1;
        else if (!strcmp(argv[i], "--shadow") && i + 2 < argc) { sh_c = argv[++i]; sh_n = argv[++i]; }
        else if (argv[i][0] != '-') ref_p = argv[i];
        else { fprintf(stderr, "unknown option %s\n", argv[i]); return 1; }
    }

    int n, fs, nr = 0, fsr = 0;
    int16_t *mic = wav_read(mic_p, &n, &fs);
    if (!mic) return 1;
    if (fs != DSP_FS) { fprintf(stderr, "mic must be %d Hz (got %d)\n", DSP_FS, fs); return 1; }
    int16_t *ref = NULL;
    if (ref_p) {
        ref = wav_read(ref_p, &nr, &fsr);
        if (!ref || fsr != DSP_FS) { fprintf(stderr, "ref must be %d Hz mono 16-bit\n", DSP_FS); return 1; }
    } else cfg.aec_enable = 0;

    if (auto_delay && ref) {
        int m = n < nr ? n : nr; if (m > 2 * DSP_FS) m = 2 * DSP_FS;
        float *a = malloc(sizeof(float) * m), *b = malloc(sizeof(float) * m);
        for (int i = 0; i < m; i++) { a[i] = mic[i] / 32768.0f; b[i] = ref[i] / 32768.0f; }
        int lag = dsp_aec_estimate_delay(a, b, m, DSP_AEC_MAX_DELAY - 1);
        int margin = cfg.aec_taps / 4;                 /* the filter starts a bit BEFORE the peak */
        cfg.aec_delay = lag > margin ? lag - margin : 0;
        fprintf(stderr, "estimated echo delay: %d samples (%.1f ms) -> bulk delay %d\n",
                lag, lag * 1000.0 / DSP_FS, cfg.aec_delay);
        free(a); free(b);
    }

    dsp_init(&g_dsp, &cfg);
    int frames = n / DSP_FRAME;
    int16_t *out = calloc((size_t)frames * DSP_FRAME, 2);
    FILE *csv = csv_p ? fopen(csv_p, "w") : NULL;
    if (csv) fprintf(csv, "frame,t,vad,llr,in_dbfs,out_dbfs,noise_dbfs,agc_db,erle_db,dt\n");

    /* optional shadow streams (same gains, separate STFT state) */
    int nc = 0, nn = 0, fs2;
    int16_t *sc = sh_c ? wav_read(sh_c, &nc, &fs2) : NULL, *sn = sh_n ? wav_read(sh_n, &nn, &fs2) : NULL;
    static dsp_stft_t st_c, st_n;
    static dsp_hpf_t hp_c, hp_n;
    dsp_hpf_init(&hp_c, cfg.hpf_hz, DSP_FS); dsp_hpf_init(&hp_n, cfg.hpf_hz, DSP_FS);
    int16_t *oc = sc ? calloc((size_t)frames * DSP_FRAME, 2) : NULL;
    int16_t *on = sn ? calloc((size_t)frames * DSP_FRAME, 2) : NULL;

    clock_t t0 = clock();
    for (int f = 0; f < frames; f++) {
        dsp_info_t info;
        const int16_t *r = (ref && (f + 1) * DSP_FRAME <= nr) ? ref + f * DSP_FRAME : NULL;
        dsp_process(&g_dsp, mic + f * DSP_FRAME, r, out + f * DSP_FRAME, &info);
        for (int s2 = 0; s2 < 2; s2++) {
            int16_t *src = s2 ? sn : sc, *dst = s2 ? on : oc;
            int len = s2 ? nn : nc;
            if (!src || (f + 1) * DSP_FRAME > len) continue;
            float a[DSP_FRAME], b[DSP_FRAME];
            for (int i = 0; i < DSP_FRAME; i++) a[i] = src[f * DSP_FRAME + i] / 32768.0f;
            dsp_hpf_run(s2 ? &hp_n : &hp_c, a, DSP_FRAME);
            dsp_stft_apply(&g_dsp.ns, s2 ? &st_n : &st_c, a, b);
            for (int i = 0; i < DSP_FRAME; i++) {
                float v = b[i] * 32767.0f; v = v > 32767 ? 32767 : v < -32768 ? -32768 : v;
                dst[f * DSP_FRAME + i] = (int16_t)v;
            }
        }
        if (csv) fprintf(csv, "%d,%.3f,%d,%.3f,%.1f,%.1f,%.1f,%.1f,%.1f,%d\n", f,
                         f * (double)DSP_FRAME / DSP_FS, info.vad, info.vad_llr, info.in_dbfs,
                         info.out_dbfs, info.noise_dbfs, info.agc_gain_db, info.aec_erle_db,
                         info.aec_double_talk);
    }
    double secs = (double)(clock() - t0) / CLOCKS_PER_SEC;
    if (csv) fclose(csv);
    wav_write(out_p, out, frames * DSP_FRAME, DSP_FS);
    char path[1024];
    if (oc) { snprintf(path, sizeof path, "%s.clean_out.wav", out_p); wav_write(path, oc, frames * DSP_FRAME, DSP_FS); }
    if (on) { snprintf(path, sizeof path, "%s.noise_out.wav", out_p); wav_write(path, on, frames * DSP_FRAME, DSP_FS); }
    if (bench) {
        double audio = (double)frames * DSP_FRAME / DSP_FS;
        fprintf(stderr, "processed %.1f s audio in %.3f s (%.0fx real time), %.1f us/frame, aec=%d taps=%d\n",
                audio, secs, audio / (secs > 0 ? secs : 1e-9), secs * 1e6 / frames,
                cfg.aec_enable, cfg.aec_taps);
    }
    free(mic); free(ref); free(out);
    return 0;
}
