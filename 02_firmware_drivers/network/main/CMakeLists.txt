idf_component_register(
    SRCS "main.c" "audio.c" "wifi.c" "link.c" "device.c" "ota_update.c" "wake.c" "prov.c"
    INCLUDE_DIRS "."
    REQUIRES nvs_flash esp_wifi esp_netif esp_event esp_http_client esp_http_server driver
             app_update json esp_timer esp_hw_support esp_system freertos lwip audio_dsp wakeword)
# Our APLL code takes IDF's analog-bus lock (Wi-Fi PHY shares that bus)
target_compile_definitions(${COMPONENT_LIB} PRIVATE APLL_USE_IDF_REGI2C_LOCK=1
                           AMP_DMA_BUFS=8u AMP_DMA_WORDS=1000u)
