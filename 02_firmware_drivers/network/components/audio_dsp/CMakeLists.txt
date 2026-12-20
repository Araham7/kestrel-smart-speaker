# Layer-3 DSP (copy of 03_audio_dsp/src). Plain C, no IDF APIs used inside.
idf_component_register(
    SRCS "dsp_fft.c" "dsp_hpf.c" "dsp_aec.c" "dsp_ns.c" "dsp_vad.c" "dsp_agc.c" "dsp_pipeline.c"
    INCLUDE_DIRS ".")
# 512 taps = 32 ms echo tail is enough for a small speaker box and keeps CPU/RAM low
# bulk delay is done by the firmware's int16 ref_ring, so the DSP needs no delay line
target_compile_definitions(${COMPONENT_LIB} PUBLIC DSP_AEC_MAX_TAPS=512 DSP_AEC_MAX_DELAY=1)
target_compile_options(${COMPONENT_LIB} PRIVATE -O2)
