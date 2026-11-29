#ifndef NAA_PROTOCOL_H
#define NAA_PROTOCOL_H

#include <stdint.h>
#include <stddef.h>
#include <signal.h>

#define NAA_PORT 43210
#define NAA_MCAST_GRP_1 "224.0.0.199"
#define NAA_MCAST_GRP_2 "239.192.0.199"

#define NAA_VERSION "5.1.5"
#define NAA_PROTOCOL_VERSION "5"
#define NAA_DEFAULT_NAME "FiiO SR11"

#define AUDIO_OWNER_FILE "/dev/shm/fiio/audio-owner"

/* Discovery response template (single wrapped XML ending in \0) */
#define NAA_XML_DISCOVER \
    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><discover name=\"%s\" result=\"OK\" version=\"Signalyst Network Audio Daemon 5.1.5\" protocol=\"5\" trigger=\"1\">network audio</discover></networkaudio>"


/* Devices query response template */
#define NAA_XML_GETDEVICES \
    "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n" \
    "<networkaudio>\n" \
    "  <operation result=\"1\" type=\"getdevices\">\n" \
    "    <device id=\"%s\" description=\"%s\"/>\n" \
    "  </operation>\n" \
    "</networkaudio>\0"

/* Generic OK response */
#define NAA_XML_OK \
    "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n" \
    "<networkaudio>\n" \
    "  <operation result=\"1\" type=\"%s\"/>\n" \
    "</networkaudio>\0"

/* Formats query response template */
#define NAA_XML_GETFORMATS_HEADER \
    "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n" \
    "<networkaudio>\n" \
    "  <operation result=\"1\" type=\"getformats\">\n" \
    "    <volume_range min=\"0.000000\" max=\"0.000000\"/>\n" \
    "    <initial_format rate=\"44100\" bits=\"32\" channels=\"2\" dsd=\"0\"/>\n"

#define NAA_XML_GETFORMATS_FOOTER \
    "  </operation>\n" \
    "</networkaudio>\0"

/* NAA Protocol v5 Streaming Header & Trigger Structures */
typedef struct __attribute__((packed)) {
    uint32_t cmd;             /* 0 = normal audio trigger request */
    float    buffer_fill;     /* 0.0f..1.0f: ALSA ring buffer fill ratio */
    uint32_t reserved1;       /* 0 */
    uint32_t reserved2;       /* 0 */
} naa_trigger_t;

typedef struct __attribute__((packed)) {
    uint32_t flags;           /* bit 0: audio, bit 1: volume, bit 2: pos, bit 3: meta, bit 4: pic */
    uint32_t samples;         /* Number of 32-bit samples (byte count = samples * 4) */
    uint32_t pos_len;         /* Length of position payload */
    uint32_t meta_len;        /* Length of metadata payload */
    uint32_t pic_len;         /* Length of picture payload */
    uint32_t reserved1;       /* 0 */
    uint32_t reserved2;       /* 0 */
    float    volume;          /* Volume float if (flags & 2) */
} naa_packet_header_t;

#define MAX_NAA_DEVICES 8

typedef struct {
    char device_id[64];
    char description[128];
    int card_num;
    int is_usb;
    int pcm_rates[32];
    int pcm_rates_count;
    int dsd_rates[16];
    int dsd_rates_count;
    int max_bits;
    int has_dsd;
} naa_device_info_t;

typedef struct {
    char name[64];
    char device_id[64];
    char description[128];
    int card_num;
    int dac_connected;   /* 1 if real USB DAC detected, 0 if no DAC plugged in */
    volatile sig_atomic_t is_running;
    int client_connected;
    int num_devices;
    naa_device_info_t devices[MAX_NAA_DEVICES];
    int pcm_rates[32];
    int pcm_rates_count;
    int dsd_rates[16];
    int dsd_rates_count;
    int max_bits;
    int has_dsd;
} naa_config_t;

extern naa_config_t g_naa;

/* Discovery thread */
void *naa_discovery_thread(void *arg);

/* Control & streaming server */
int naa_control_server_start(void);

/* Audio owner management */
int naa_acquire_audio_ownership(void);
void naa_notify_shutdown(void); /* N116: wake accept loop on shutdown */
void naa_release_audio_ownership(void);

/* Hardware screen sync */
void naa_set_display_mode(int mode);

/* XML attribute escaping */
void xml_escape_attr(const char *src, char *dst, size_t dst_len);

#endif /* NAA_PROTOCOL_H */
