/* Device <-> NUC wire protocol over one TCP connection.
 * Every message = 12-byte header + payload. Little-endian.
 * Same definition is in tools/speaker_server.py (keep them in sync).
 */
#ifndef PROTO_H
#define PROTO_H
#include <stdint.h>

#define PROTO_MAGIC        0x314B5053u   /* "SPK1" */
#define PROTO_MAX_PAYLOAD  65536u
#define PROTO_FLAG_SPEECH  0x01u

enum {
    MSG_HELLO     = 1,   /* dev -> srv  JSON: who am I            */
    MSG_HEARTBEAT = 2,   /* dev -> srv  JSON: health every 5 s     */
    MSG_MIC_PCM   = 3,   /* dev -> srv  s16le mono 16 kHz          */
    MSG_SPK_PCM   = 4,   /* srv -> dev  s16le mono @ current spk rate */
    MSG_CMD       = 5,   /* srv -> dev  JSON {"id":n,"cmd":"..",..} */
    MSG_ACK       = 6,   /* dev -> srv  JSON {"id":n,"ok":..,..}    */
    MSG_LOG       = 7,   /* dev -> srv  text                        */
    MSG_WAKE      = 8,   /* dev -> srv  JSON: on-device wake word fired */
    MSG_TIME      = 9,   /* srv -> dev  int64 t_srv_us;  dev -> srv  int64 t_srv_us + int64 t_dev_us */
    MSG_SPK_SYNC  = 10,  /* srv -> dev  int64 play_at_dev_us + s16le PCM (multi-room synced audio) */
};

typedef struct __attribute__((packed)) {
    uint32_t magic;
    uint8_t  type;
    uint8_t  flags;      /* MIC_PCM: bit0 = VAD says speech (PROTO_FLAG_SPEECH) */
    uint16_t seq;        /* per-direction counter, wraps */
    uint32_t len;        /* payload bytes */
} proto_hdr_t;

_Static_assert(sizeof(proto_hdr_t) == 12, "header must be 12 bytes");
#endif
