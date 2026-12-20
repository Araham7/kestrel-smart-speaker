/* Default settings (first boot). All of these can be changed at runtime from
 * the server and are then stored in NVS, so you normally edit this only once. */
#ifndef APP_CONFIG_H
#define APP_CONFIG_H

#define DEFAULT_WIFI_SSID     "your-wifi"
#define DEFAULT_WIFI_PASS     "your-password"
#define DEFAULT_SERVER_HOST   "192.168.1.50"   /* NUC IP */
#define DEFAULT_SERVER_PORT   5050
#define DEFAULT_DEVICE_NAME   "speaker-1"
#define DEFAULT_VOLUME        60               /* 0..100 */

#define MIC_RATE_HZ           16000            /* fixed, I2S0 on PLL_F160M */
#define DEFAULT_SPK_RATE_HZ   16000            /* I2S1 on APLL */

#define HEARTBEAT_MS          5000
#define MIC_CHUNK_BYTES       640              /* 20 ms of 16 kHz s16 mono */
#define SPK_STREAM_BYTES      (32 * 1024)      /* speaker jitter buffer (1 s @16k, 0.33 s @48k) */
#define MIC_STREAM_BYTES      (16 * 1024)      /* ~0.5 s mic backlog */
#endif
