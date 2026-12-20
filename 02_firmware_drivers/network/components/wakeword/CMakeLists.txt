idf_component_register(SRCS "ww_detect.c" INCLUDE_DIRS "." REQUIRES audio_dsp)
target_compile_options(${COMPONENT_LIB} PRIVATE -O2)
