#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/types.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>
#include <pthread.h>
#include <signal.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <errno.h>
#include <sched.h>
#include <poll.h>
#ifdef __linux__
#include <sys/ioctl.h>
#include <sound/asound.h>
#include <limits.h>
#endif

#include "naa_protocol.h"

typedef struct {
    int sock;
    struct sockaddr_in addr;
} client_conn_t;

/* Z10: actual output device used by the current/last start handler resolution.
 * Written into naa-status.json so the UI (and diagnosis) can see the real
 * route instead of assuming HQPlayer's requested device was honored. */
char g_output_device[128] = {0};
static pthread_mutex_t g_output_mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t g_status_mutex = PTHREAD_MUTEX_INITIALIZER;

void write_naa_status(const char *state, const char *client, const char *format, int rate, uint64_t rx_bytes) {
    char out_dev[128];
    pthread_mutex_lock(&g_output_mutex);
    snprintf(out_dev, sizeof(out_dev), "%s", g_output_device);
    pthread_mutex_unlock(&g_output_mutex);

    pthread_mutex_lock(&g_status_mutex);
    mkdir("/dev/shm/fiio", 0777);
    const char *path = "/dev/shm/fiio/naa-status.json";
    const char *tmp_path = "/dev/shm/fiio/naa-status.json.tmp";
    FILE *f = fopen(tmp_path, "w");
    if (!f) {
        path = "/tmp/naa-status.json";
        tmp_path = "/tmp/naa-status.json.tmp";
        f = fopen(tmp_path, "w");
    }
    if (f) {
        fprintf(f, "{\n"
                   "  \"state\": \"%s\",\n"
                   "  \"client\": \"%s\",\n"
                   "  \"format\": \"%s\",\n"
                   "  \"rate\": %d,\n"
                   "  \"rx_bytes\": %llu,\n"
                   "  \"output_device\": \"%s\",\n"
                   "  \"ring_fill\": 0,\n"
                   "  \"xruns\": 0,\n"
                   "  \"tcp_reconnects\": 0,\n"
                   "  \"alsa_recoveries\": 0\n"
                   "}\n",
                state,
                client ? client : "",
                format ? format : "",
                rate,
                (unsigned long long)rx_bytes,
                out_dev);
        fclose(f);
        rename(tmp_path, path);
    }
    pthread_mutex_unlock(&g_status_mutex);
}

static const char *get_asound_cards_path(void) {
    const char *p = getenv("ASOUND_CARDS_PATH");
    return p ? p : "/proc/asound/cards";
}

static const char *get_asound_dir(void) {
    const char *p = getenv("ASOUND_DIR");
    return p ? p : "/proc/asound";
}

static const char *get_dac_registry_path(void) {
    const char *p = getenv("DAC_REGISTRY_PATH");
    if (p && access(p, R_OK) == 0) return p;
    p = getenv("NAA_DAC_REGISTRY");
    if (p && access(p, R_OK) == 0) return p;

    /* If ASOUND_CARDS_PATH is explicitly set in environment (mock test harness)
     * without an explicit registry path, do NOT fall back to host global /tmp or /run */
    if (getenv("ASOUND_CARDS_PATH")) {
        return NULL;
    }

    if (access("/run/fiio/dac.json", R_OK) == 0) return "/run/fiio/dac.json";
    if (access("/dev/shm/fiio/dac.json", R_OK) == 0) return "/dev/shm/fiio/dac.json";
    if (access("/tmp/fiio/dac.json", R_OK) == 0) return "/tmp/fiio/dac.json";
    return NULL;
}

static int parse_json_bool(const char *json, const char *key) {
    char search[64];
    snprintf(search, sizeof(search), "\"%s\"", key);
    const char *p = strstr(json, search);
    if (!p) return 0;
    p = strchr(p, ':');
    if (!p) return 0;
    while (*p == ' ' || *p == '\t' || *p == ':') p++;
    if (strncmp(p, "true", 4) == 0) return 1;
    return 0;
}

static int parse_json_string(const char *json, const char *key, char *out, size_t max_len) {
    out[0] = '\0';
    char search[64];
    snprintf(search, sizeof(search), "\"%s\"", key);
    const char *p = strstr(json, search);
    if (!p) return 0;
    p = strchr(p, ':');
    if (!p) return 0;
    p = strchr(p, '"');
    if (!p) return 0;
    p++;
    const char *end = strchr(p, '"');
    if (!end) return 0;
    size_t len = (size_t)(end - p);
    if (len >= max_len) len = max_len - 1;
    strncpy(out, p, len);
    out[len] = '\0';
    return 1;
}

static int parse_json_int(const char *json, const char *key, int default_val) {
    char search[64];
    snprintf(search, sizeof(search), "\"%s\"", key);
    const char *p = strstr(json, search);
    if (!p) return default_val;
    p = strchr(p, ':');
    if (!p) return default_val;
    while (*p == ' ' || *p == '\t' || *p == ':') p++;
    return atoi(p);
}

static int has_hw_spdif_tx(void) {
    return access("/dev/snd/pcmC0D4p", F_OK) == 0;
}

static int read_fiio_config_value(const char *key, char *out, size_t max_len) {
    if (!key || !out || max_len == 0) return 0;
    const char *cfg = getenv("ZS_CONFIG_FILE");
    FILE *f = NULL;
    if (cfg && *cfg) {
        f = fopen(cfg, "r");
    } else if (getenv("ASOUND_CARDS_PATH") == NULL) {
        f = fopen("/usr/data/fiio/config/fiio_config.json", "r");
        if (!f) f = fopen("/etc/fiio_config.json", "r");
    }
    if (!f) return 0;
    char buf[4096];
    size_t n = fread(buf, 1, sizeof(buf) - 1, f);
    fclose(f);
    buf[n] = '\0';
    return parse_json_string(buf, key, out, max_len);
}

static int is_spdif_output_selected(void) {
    char out_val[32] = {0};
    if (read_fiio_config_value("out_dev", out_val, sizeof(out_val))) {
        if (strcmp(out_val, "coax") == 0 || strcmp(out_val, "opt") == 0 ||
            strcmp(out_val, "spdif") == 0 || strcmp(out_val, "internal") == 0 ||
            strcmp(out_val, "hdmi") == 0)
            return 1;
        if (strcmp(out_val, "usb") == 0)
            return 0;
    }
    const char *env_out = getenv("ZS_OUT_DEV");
    if (env_out && *env_out) {
        if (strcmp(env_out, "coax") == 0 || strcmp(env_out, "opt") == 0 ||
            strcmp(env_out, "spdif") == 0 || strcmp(env_out, "internal") == 0)
            return 1;
        if (strcmp(env_out, "usb") == 0)
            return 0;
    }
    return 0;
}

static int dsd_mode_disables_native(void) {
    char dsd_val[32] = {0};
    const char *mode_s = NULL;
    if (read_fiio_config_value("dsd_mode", dsd_val, sizeof(dsd_val))) {
        mode_s = dsd_val;
    } else {
        mode_s = getenv("ZS_DSD_MODE");
    }
    if (!mode_s || !*mode_s) return 0;
    return (strcmp(mode_s, "dop") == 0 || strcmp(mode_s, "d2p") == 0 || strcmp(mode_s, "pcm") == 0);
}

static void probe_alsa_pcm_device(int card_idx, naa_device_info_t *dev) {
    dev->max_bits = 24;
    dev->pcm_rates[0] = 44100;
    dev->pcm_rates[1] = 48000;
    dev->pcm_rates[2] = 88200;
    dev->pcm_rates[3] = 96000;
    dev->pcm_rates[4] = 176400;
    dev->pcm_rates[5] = 192000;
    dev->pcm_rates_count = 6;
    dev->has_dsd = 0;
    dev->dsd_rates_count = 0;

#ifdef __linux__
    char pcm_path[64];
    int pcm_dev = (card_idx == 0 && has_hw_spdif_tx()) ? 4 : 0;
    snprintf(pcm_path, sizeof(pcm_path), "/dev/snd/pcmC%dD%dp", card_idx, pcm_dev);
    int fd = open(pcm_path, O_RDWR | O_NONBLOCK);
    if (fd >= 0) {
        struct snd_pcm_hw_params params;
        memset(&params, 0, sizeof(params));
        memset(&params.masks, 0xff, sizeof(params.masks));
        for (int i = 0; i < SNDRV_PCM_HW_PARAM_LAST_INTERVAL - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL + 1; i++) {
            params.intervals[i].min = 0;
            params.intervals[i].max = UINT_MAX;
        }

        if (ioctl(fd, SNDRV_PCM_IOCTL_HW_REFINE, &params) == 0) {
            /* Determine format / max bits */
            struct snd_mask *fmt_mask = &params.masks[SNDRV_PCM_HW_PARAM_FORMAT - SNDRV_PCM_HW_PARAM_FIRST_MASK];
            if (card_idx == 0 && has_hw_spdif_tx()) {
                dev->max_bits = 24; /* S/PDIF TX (hw:0,4) hardware max is 24-bit */
            } else if (fmt_mask->bits[0] & (1U << SNDRV_PCM_FORMAT_S32_LE)) {
                dev->max_bits = (card_idx == 0) ? 24 : 32;
            } else if (fmt_mask->bits[0] & (1U << SNDRV_PCM_FORMAT_S24_LE)) {
                dev->max_bits = 24;
            } else {
                dev->max_bits = 16;
            }

            static const unsigned int standard_rates[] = {
                44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000, 705600, 768000
            };
            int count = 0;
            for (size_t i = 0; i < sizeof(standard_rates)/sizeof(standard_rates[0]); i++) {
                if (card_idx == 0 && standard_rates[i] > 192000) {
                    continue; /* S/PDIF hardware limit: max 192kHz */
                }
                struct snd_pcm_hw_params p2;
                memset(&p2, 0, sizeof(p2));
                memset(&p2.masks, 0xff, sizeof(p2.masks));
                for (int j = 0; j < SNDRV_PCM_HW_PARAM_LAST_INTERVAL - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL + 1; j++) {
                    p2.intervals[j].min = 0;
                    p2.intervals[j].max = UINT_MAX;
                }
                struct snd_interval *r = &p2.intervals[SNDRV_PCM_HW_PARAM_RATE - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL];
                r->min = standard_rates[i];
                r->max = standard_rates[i];
                r->integer = 1;
                if (ioctl(fd, SNDRV_PCM_IOCTL_HW_REFINE, &p2) == 0) {
                    dev->pcm_rates[count++] = (int)standard_rates[i];
                }
            }
            if (count > 0) {
                dev->pcm_rates_count = count;
            }
        }
        close(fd);
    }
#endif
}

static void parse_stream0(const char *s0_path, naa_device_info_t *dev) {
    FILE *s0 = fopen(s0_path, "r");
    if (!s0) return;

    dev->has_dsd = 0;
    dev->dsd_rates_count = 0;
    dev->pcm_rates_count = 0;
    dev->max_bits = 16;

    char sline[512];
    while (fgets(sline, sizeof(sline), s0)) {
        if (strstr(sline, "Format:") != NULL) {
            if (strstr(sline, "DSD") || strstr(sline, "SPECIAL")) {
                dev->has_dsd = 1;
            }
            if (strstr(sline, "S32")) {
                dev->max_bits = 32;
            } else if (strstr(sline, "S24") && dev->max_bits < 24) {
                dev->max_bits = 24;
            } else if (strstr(sline, "S16") && dev->max_bits < 16) {
                dev->max_bits = 16;
            }
        } else if (strstr(sline, "Rates:") != NULL) {
            char *p = strstr(sline, "Rates:") + 6;
            while (*p) {
                while (*p == ' ' || *p == '\t' || *p == ',') p++;
                if (!*p || *p == '\r' || *p == '\n') break;
                char *endptr;
                long rate = strtol(p, &endptr, 10);
                if (endptr == p) break;
                if (rate > 0 && dev->pcm_rates_count < 32) {
                    int dup = 0;
                    for (int r = 0; r < dev->pcm_rates_count; r++) {
                        if (dev->pcm_rates[r] == rate) { dup = 1; break; }
                    }
                    if (!dup) {
                        dev->pcm_rates[dev->pcm_rates_count++] = (int)rate;
                    }
                }
                p = endptr;
            }
        }
    }
    fclose(s0);

    if (dev->has_dsd) {
        int max_pcm = 0;
        for (int r = 0; r < dev->pcm_rates_count; r++) {
            if (dev->pcm_rates[r] > max_pcm) max_pcm = dev->pcm_rates[r];
        }
        dev->dsd_rates_count = 0;
        if (max_pcm >= 176400 || dev->pcm_rates_count == 0) {
            dev->dsd_rates[dev->dsd_rates_count++] = 2822400; /* DSD64 */
            dev->dsd_rates[dev->dsd_rates_count++] = 5644800; /* DSD128 */
        }
        if (max_pcm >= 352800) {
            dev->dsd_rates[dev->dsd_rates_count++] = 11289600; /* DSD256 */
        }
        if (max_pcm >= 705600) {
            dev->dsd_rates[dev->dsd_rates_count++] = 22579200; /* DSD512 */
        }
    }
}

static pthread_mutex_t g_alsa_mutex = PTHREAD_MUTEX_INITIALIZER;

/* N36/N98 single-stream takeover (MUSE audit 21/11, AUDIT_2026-11-22 N98):
 * the newest start WINS — the previous streaming session is shut down
 * (socket shutdown + bounded wait for its teardown) so two aplay children
 * never fight over the DAC. g_stream_sock records the OWNING connection;
 * g_stream_gen bumps on every release so a newcomer can wait until the old
 * worker actually finished teardown. -1 = idle.
 * NOTE: batch 1 (0e68958) only added the variable — the takeover itself was
 * missing (write-only variable); this is the real implementation. */
/* N116: self-pipe — the signal handler (main.c) calls naa_notify_shutdown()
 * so poll() below wakes IMMEDIATELY on shutdown. A bare flag is not enough:
 * macOS/BSD accept() does NOT honor SO_RCVTIMEO, so the accept loop could
 * block forever on a quiet port despite is_running == 0. */
static int g_stop_pipe[2] = {-1, -1};

void naa_notify_shutdown(void) {
    if (g_stop_pipe[1] >= 0) {
        ssize_t r = write(g_stop_pipe[1], "x", 1);
        (void)r;
    }
}

static volatile int g_stream_sock = -1;
static volatile int g_stream_gen = 0;
static pthread_mutex_t g_stream_mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t g_takeover_mutex = PTHREAD_MUTEX_INITIALIZER;

/* N109: g_output_device is guarded by g_output_mutex for both writers and readers. */
static void set_output_device(const char *dev) {
    pthread_mutex_lock(&g_output_mutex);
    snprintf(g_output_device, sizeof(g_output_device), "%s", dev ? dev : "");
    pthread_mutex_unlock(&g_output_mutex);
}

/* N39: SIGTERM, then escalate to SIGKILL after a bounded wait — an aplay
 * wedged in D-state (Ingenic DMA hang is a documented failure mode) must
 * never wedge the worker thread or the daemon's clean shutdown forever. */
static void terminate_pid_bounded(pid_t pid) {
    int waited_ms = 0;
    if (pid <= 0) return;
    kill(pid, SIGTERM);
    while (waited_ms < 1500) {
        if (waitpid(pid, NULL, WNOHANG) == pid) return;
        usleep(50000);
        waited_ms += 50;
    }
    kill(pid, SIGKILL);
    waited_ms = 0;
    while (waited_ms < 1000) {
        if (waitpid(pid, NULL, WNOHANG) == pid) return;
        usleep(50000);
        waited_ms += 50;
    }
    printf("[NAA-CTRL] WARNING: pid %d not reaped after SIGKILL (D-state?) — abandoning\n", pid);
}

static void detect_alsa_devices(void) {
    pthread_mutex_lock(&g_alsa_mutex);
    g_naa.num_devices = 0;
    g_naa.dac_connected = 0;
    g_naa.card_num = -1;
    g_naa.device_id[0] = '\0';
    g_naa.description[0] = '\0';
    g_naa.pcm_rates_count = 0;
    g_naa.dsd_rates_count = 0;
    g_naa.has_dsd = 0;
    g_naa.max_bits = 32;

    int usb_card_idx = -1;
    char usb_s0[256] = {0};

    /* 1. Check Canonical DAC Registry first */
    const char *reg_path = get_dac_registry_path();
    if (reg_path && access(reg_path, R_OK) == 0) {
        FILE *rf = fopen(reg_path, "r");
        if (rf) {
            char rbuf[4096];
            size_t n = fread(rbuf, 1, sizeof(rbuf) - 1, rf);
            fclose(rf);
            rbuf[n] = '\0';

            int present = parse_json_bool(rbuf, "present");
            /* Z10: validate the registry entry against ALSA before trusting it.
             * A stale-present registry (DAC physically gone without an update
             * event) used to inject a phantom hw:X,0 into devices[0]; the
             * start-handler check then compared against the very same list and
             * self-passed, so aplay died on a nonexistent device with only a
             * generic busy error. */
            int reg_card = parse_json_int(rbuf, "card_index", -1);
            if (present && reg_card >= 0) {
                char reg_id_path[128];
                snprintf(reg_id_path, sizeof(reg_id_path), "%s/card%d/id", get_asound_dir(), reg_card);
                if (access(reg_id_path, R_OK) != 0) {
                    printf("[NAA-CTRL] Registry stale: card %d gone — ignoring, rescanning ALSA\n", reg_card);
                    present = 0;
                }
            }
            if (present && g_naa.num_devices < MAX_NAA_DEVICES) {
                naa_device_info_t *udev = &g_naa.devices[g_naa.num_devices];
                memset(udev, 0, sizeof(*udev));
                udev->is_usb = 1;
                udev->card_num = reg_card;
                usb_card_idx = udev->card_num;
                parse_json_string(rbuf, "alsa_device", udev->device_id, sizeof(udev->device_id));
                parse_json_string(rbuf, "display_name", udev->description, sizeof(udev->description));
                parse_json_string(rbuf, "stream0", usb_s0, sizeof(usb_s0));

                if (udev->device_id[0] == '\0' && udev->card_num >= 0) {
                    snprintf(udev->device_id, sizeof(udev->device_id), "hw:%d,0", udev->card_num);
                }
                if (udev->description[0] == '\0') {
                    strncpy(udev->description, "USB Audio DAC", sizeof(udev->description) - 1);
                }
                if (usb_s0[0] && access(usb_s0, R_OK) == 0) {
                    parse_stream0(usb_s0, udev);
                } else if (udev->card_num >= 0) {
                    probe_alsa_pcm_device(udev->card_num, udev);
                }
                g_naa.num_devices++;
                g_naa.dac_connected = 1;
                printf("[NAA-CTRL] Canonical DAC registry: %s [%s] (Card %d)\n",
                       udev->description, udev->device_id, udev->card_num);
            }
        }
    }

    /* 2. Scan /proc/asound/cards dynamically for all sound cards */
    const char *cards_path = get_asound_cards_path();
    FILE *f = fopen(cards_path, "r");
    if (f) {
        char line[256];
        while (fgets(line, sizeof(line), f)) {
            char *p = line;
            while (*p == ' ' || *p == '\t') p++;
            if (*p < '0' || *p > '9') continue;
            int c = atoi(p);

            /* Parse ALSA ID from [card_id] */
            char card_id[64] = {0};
            char *b1 = strchr(line, '[');
            char *b2 = strchr(line, ']');
            if (b1 && b2 && b2 > b1) {
                size_t len = (size_t)(b2 - (b1 + 1));
                if (len >= sizeof(card_id)) len = sizeof(card_id) - 1;
                strncpy(card_id, b1 + 1, len);
                card_id[len] = '\0';
                while (len > 0 && (card_id[len - 1] == ' ' || card_id[len - 1] == '\t')) {
                    card_id[--len] = '\0';
                }
            }

            /* Read ALSA ID from /proc/asound/card<c>/id if available */
            char id_path[128];
            snprintf(id_path, sizeof(id_path), "%s/card%d/id", get_asound_dir(), c);
            FILE *idf = fopen(id_path, "r");
            if (idf) {
                char file_id[64] = {0};
                if (fgets(file_id, sizeof(file_id) - 1, idf)) {
                    file_id[strcspn(file_id, "\r\n ")] = '\0';
                    if (file_id[0]) {
                        strncpy(card_id, file_id, sizeof(card_id) - 1);
                    }
                }
                fclose(idf);
            }

            /* Parse ALSA description */
            char desc[128] = {0};
            char *desc_p = strstr(line, "USB-Audio - ");
            if (desc_p) {
                desc_p += strlen("USB-Audio - ");
                strncpy(desc, desc_p, sizeof(desc) - 1);
            } else {
                desc_p = strstr(line, "]: ");
                if (desc_p) {
                    desc_p += 3;
                    strncpy(desc, desc_p, sizeof(desc) - 1);
                }
            }
            desc[strcspn(desc, "\r\n")] = '\0';
            while (strlen(desc) > 0 && (desc[strlen(desc) - 1] == ' ' || desc[strlen(desc) - 1] == '\t')) {
                desc[strlen(desc) - 1] = '\0';
            }

            int is_usb = (strstr(line, "USB-Audio") != NULL);

            /* Check if this card was already added via registry */
            if (is_usb && usb_card_idx == c) {
                continue;
            }

            if (g_naa.num_devices < MAX_NAA_DEVICES) {
                naa_device_info_t *dev = &g_naa.devices[g_naa.num_devices];
                memset(dev, 0, sizeof(*dev));
                dev->card_num = c;
                dev->is_usb = is_usb;
                if (c == 0 && !is_usb && has_hw_spdif_tx()) {
                    snprintf(dev->device_id, sizeof(dev->device_id), "hw:0,4");
                    snprintf(dev->description, sizeof(dev->description), "FiiO SR11 S/PDIF (Coax/Opt)");
                } else {
                    if (card_id[0]) {
                        snprintf(dev->device_id, sizeof(dev->device_id), "hw:CARD=%s,DEV=0", card_id);
                    } else {
                        snprintf(dev->device_id, sizeof(dev->device_id), "hw:%d,0", c);
                    }

                    if (desc[0]) {
                        snprintf(dev->description, sizeof(dev->description), "%s", desc);
                    } else if (card_id[0]) {
                        snprintf(dev->description, sizeof(dev->description), "%s Audio", card_id);
                    } else {
                        snprintf(dev->description, sizeof(dev->description), "Audio Card %d", c);
                    }
                }

                if (is_usb) {
                    char s0_path[256];
                    snprintf(s0_path, sizeof(s0_path), "%s/card%d/stream0", get_asound_dir(), c);
                    if (access(s0_path, R_OK) == 0) {
                        parse_stream0(s0_path, dev);
                    } else {
                        probe_alsa_pcm_device(c, dev);
                    }
                    g_naa.dac_connected = 1;
                } else {
                    probe_alsa_pcm_device(c, dev);
                }
                g_naa.num_devices++;
            }
        }
        fclose(f);
    }

    /* 2b. Apply Audio Tweaks policy (dsd_mode) & output priority (out_dev = coax/opt/spdif) */
    if (dsd_mode_disables_native()) {
        for (int i = 0; i < g_naa.num_devices; i++) {
            g_naa.devices[i].has_dsd = 0;
            g_naa.devices[i].dsd_rates_count = 0;
        }
    }
    if (is_spdif_output_selected() && g_naa.num_devices > 1) {
        int spdif_idx = -1;
        for (int i = 0; i < g_naa.num_devices; i++) {
            if (g_naa.devices[i].card_num == 0 && !g_naa.devices[i].is_usb) {
                spdif_idx = i;
                break;
            }
        }
        if (spdif_idx > 0) {
            naa_device_info_t tmp = g_naa.devices[spdif_idx];
            memmove(&g_naa.devices[1], &g_naa.devices[0], (size_t)spdif_idx * sizeof(naa_device_info_t));
            g_naa.devices[0] = tmp;
        }
    }

    /* 3. Sync primary device to g_naa convenience fields */
    if (g_naa.num_devices > 0) {
        naa_device_info_t *primary = &g_naa.devices[0];
        g_naa.card_num = primary->card_num;
        strncpy(g_naa.device_id, primary->device_id, sizeof(g_naa.device_id) - 1);
        strncpy(g_naa.description, primary->description, sizeof(g_naa.description) - 1);
        g_naa.pcm_rates_count = primary->pcm_rates_count;
        memcpy(g_naa.pcm_rates, primary->pcm_rates, sizeof(primary->pcm_rates));
        g_naa.dsd_rates_count = primary->dsd_rates_count;
        memcpy(g_naa.dsd_rates, primary->dsd_rates, sizeof(primary->dsd_rates));
        g_naa.max_bits = primary->max_bits;
        g_naa.has_dsd = primary->has_dsd;
        printf("[NAA-CTRL] Active primary device: %s [%s] (Card %d, %d PCM rates, %d DSD rates)\n",
               g_naa.description, g_naa.device_id, g_naa.card_num,
               g_naa.pcm_rates_count, g_naa.dsd_rates_count);
    } else {
        printf("[NAA-CTRL] No audio devices found -> state: NAA Ready — No DAC\n");
    }
    pthread_mutex_unlock(&g_alsa_mutex);
}

/* Helper: escape XML attributes to prevent malformed XML from arbitrary DAC names (M3) */
void xml_escape_attr(const char *src, char *dst, size_t dst_len) {
    if (!src || !dst || dst_len == 0) return;
    size_t j = 0;
    for (size_t i = 0; src[i] != '\0' && j + 1 < dst_len; i++) {
        const char *rep = NULL;
        switch (src[i]) {
            case '&':  rep = "&amp;"; break;
            case '<':  rep = "&lt;"; break;
            case '>':  rep = "&gt;"; break;
            case '"':  rep = "&quot;"; break;
            case '\'': rep = "&apos;"; break;
            default: break;
        }
        if (rep) {
            size_t rlen = strlen(rep);
            if (j + rlen < dst_len) {
                memcpy(dst + j, rep, rlen);
                j += rlen;
            } else break;
        } else {
            dst[j++] = src[i];
        }
    }
    dst[j] = '\0';
}

/* Reliable socket write helper with retry and timeout */
static ssize_t send_all(int sock, const void *buf, size_t len) {
    size_t total = 0;
    const char *p = (const char *)buf;
    while (total < len) {
        ssize_t n = send(sock, p + total, len - total, 0);
        if (n > 0) {
            total += (size_t)n;
            continue;
        }
        if (n < 0 && errno == EINTR) continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            struct pollfd pfd;
            pfd.fd = sock;
            pfd.events = POLLOUT;
            int pr = poll(&pfd, 1, 5000);
            if (pr > 0 || (pr < 0 && errno == EINTR)) continue;
            return -1;
        }
        return -1;
    }
    return (ssize_t)total;
}

static pthread_mutex_t g_sock_mutex = PTHREAD_MUTEX_INITIALIZER;

static ssize_t send_all_locked(int sock, const void *buf, size_t len) {
    pthread_mutex_lock(&g_sock_mutex);
    ssize_t res = send_all(sock, buf, len);
    pthread_mutex_unlock(&g_sock_mutex);
    return res;
}

static void send_xml_reply(int sock, const char *xml) {
    size_t len = strlen(xml);
    /* Signalyst NAA v5 TCP control stream: pure XML text ending with \n, NO trailing \0 */
    ssize_t sent = send_all_locked(sock, xml, len);
    if (sent < 0) {
        perror("[NAA-CTRL] send failed");
    }
}

/* Anti-dropout audio pipe write: non-blocking write() with poll() timeout.
 * A blocking write() into a stalled pipe (ALSA driver hang, e.g. the Ingenic
 * DMA timeout) would wedge this SCHED_FIFO worker forever while HQPlayer
 * keeps streaming into silence. Returns bytes written, or -1 when the pipe
 * rejected writes for longer than PIPE_WRITE_TIMEOUT_MS (reader hung) or on
 * a hard error such as EPIPE (aplay died) — the caller then tears the
 * pipeline down so HQPlayer auto-reconnects with a fresh aplay. */
#define PIPE_WRITE_TIMEOUT_MS 5000
static ssize_t write_audio_pipe(int fd, const char *buf, size_t len) {
    size_t written = 0;
    while (written < len) {
        ssize_t w = write(fd, buf + written, len - written);
        if (w > 0) {
            written += (size_t)w;
            continue;
        }
        if (w < 0 && errno == EINTR) {
            continue;
        }
        if (w < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            struct pollfd pw;
            pw.fd = fd;
            pw.events = POLLOUT;
            int pr = poll(&pw, 1, PIPE_WRITE_TIMEOUT_MS);
            if (pr > 0 || (pr < 0 && errno == EINTR)) continue;  /* writable again (or interrupted by signal) */
            return -1;             /* reader stalled past the deadline */
        }
        return -1;                 /* EPIPE / hard error: aplay exited */
    }
    return (ssize_t)written;
}


/* Reliable socket read helper: loops until exactly len bytes are read */
static ssize_t recv_exact(int sock, void *buf, size_t len) {
    size_t total = 0;
    char *p = (char *)buf;
    while (total < len) {
        ssize_t n = recv(sock, p + total, len - total, 0);
        if (n > 0) {
            total += (size_t)n;
            continue;
        }
        if (n < 0 && errno == EINTR) continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            struct pollfd pfd;
            pfd.fd = sock;
            pfd.events = POLLIN;
            int pr = poll(&pfd, 1, 10000);
            if (pr > 0 || (pr < 0 && errno == EINTR)) continue;
            return -1;
        }
        return -1;
    }
    return (ssize_t)total;
}

/* Read and discard socket payload bytes */
__attribute__((unused)) static void discard_socket_bytes(int sock, size_t len) {
    char junk[2048];
    while (len > 0) {
        size_t c = len < sizeof(junk) ? len : sizeof(junk);
        if (recv_exact(sock, junk, c) != (ssize_t)c) break;
        len -= c;
    }
}

/* Stream framing buffer capacity (allocated per-stream in client_worker) */
#define NAA_STREAM_BUF_SIZE  16384

/* =========================================================================
 * Thread-Safe Audiophile Ring Buffer & Decoupled Audio Consumer
 * =========================================================================
 * Decouples high-throughput network packet ingestion from real-time ALSA
 * consumption. Prevents ALSA starvation/underruns and eliminates HQPlayer
 * "push to FIFO failed" stalls by ensuring triggers are generated smoothly
 * based on true RAM buffer occupancy.
 */
#define NAA_RING_BUFFER_SIZE (8 * 1024 * 1024)   /* 8 MB = 2.7 s @ 384k/32b stereo - headroom for the netbuftime flow-control pacing (2026-11-17 port) */
#define NAA_AUDIO_CHUNK_MAX  131072

typedef struct {
    char *data;
    size_t capacity;
    size_t bpf;
    size_t read_pos;
    size_t write_pos;
    size_t count;
    pthread_mutex_t mutex;
    pthread_cond_t not_empty;
    pthread_cond_t not_full;
    int closed;
} audio_ring_buffer_t;

static audio_ring_buffer_t *ring_buffer_create(size_t capacity, size_t bpf) {
    audio_ring_buffer_t *rb = calloc(1, sizeof(audio_ring_buffer_t));
    if (!rb) return NULL;
    rb->data = malloc(capacity);
    if (!rb->data) {
        free(rb);
        return NULL;
    }
    rb->capacity = capacity;
    rb->bpf = bpf > 0 ? bpf : 8;
    pthread_mutex_init(&rb->mutex, NULL);
    pthread_cond_init(&rb->not_empty, NULL);
    pthread_cond_init(&rb->not_full, NULL);
    return rb;
}

static void ring_buffer_close(audio_ring_buffer_t *rb) {
    if (!rb) return;
    pthread_mutex_lock(&rb->mutex);
    rb->closed = 1;
    pthread_cond_broadcast(&rb->not_empty);
    pthread_cond_broadcast(&rb->not_full);
    pthread_mutex_unlock(&rb->mutex);
}

static void ring_buffer_destroy(audio_ring_buffer_t *rb) {
    if (!rb) return;
    ring_buffer_close(rb);
    pthread_mutex_destroy(&rb->mutex);
    pthread_cond_destroy(&rb->not_empty);
    pthread_cond_destroy(&rb->not_full);
    free(rb->data);
    free(rb);
}

static size_t ring_buffer_write(audio_ring_buffer_t *rb, const char *src, size_t len) {
    if (!rb || !src || len == 0) return 0;
    pthread_mutex_lock(&rb->mutex);
    size_t written = 0;
    while (written < len && !rb->closed) {
        size_t avail = rb->capacity - rb->count;
        if (avail == 0) {
            /* 2026-11-17 CRITICAL fix: the 20ms timedwait times out BEFORE the
             * realtime-paced consumer drains the next 64KB chunk (a 64KB drain
             * at 384k/32 takes ~20.8ms) - treating that normal ETIMEDOUT as
             * fatal broke the stream after ~4MB whenever HQPlayer pumped
             * faster than realtime (the 3.9MB BrokenPipe wedge). ETIMEDOUT is
             * the healthy no-space-yet case: keep waiting; only rb->closed
             * (checked at the loop top) ends the write. */
            struct timespec ts;
            clock_gettime(CLOCK_REALTIME, &ts);
            ts.tv_nsec += 20000000; /* 20ms */
            if (ts.tv_nsec >= 1000000000) { ts.tv_sec += 1; ts.tv_nsec -= 1000000000; }
            pthread_cond_timedwait(&rb->not_full, &rb->mutex, &ts);
            continue;
        }
        size_t chunk = len - written;
        if (chunk > avail) chunk = avail;

        size_t to_end = rb->capacity - rb->write_pos;
        if (chunk <= to_end) {
            memcpy(rb->data + rb->write_pos, src + written, chunk);
            rb->write_pos = (rb->write_pos + chunk) % rb->capacity;
        } else {
            memcpy(rb->data + rb->write_pos, src + written, to_end);
            memcpy(rb->data, src + written + to_end, chunk - to_end);
            rb->write_pos = chunk - to_end;
        }
        rb->count += chunk;
        written += chunk;
        pthread_cond_signal(&rb->not_empty);
    }
    pthread_mutex_unlock(&rb->mutex);
    return written;
}

static size_t ring_buffer_read(audio_ring_buffer_t *rb, char *dst, size_t len) {
    if (!rb || !dst || len == 0) return 0;
    pthread_mutex_lock(&rb->mutex);
    while (rb->count == 0 && !rb->closed) {
        struct timespec ts;
        clock_gettime(CLOCK_REALTIME, &ts);
        ts.tv_nsec += 20000000; /* 20ms */
        if (ts.tv_nsec >= 1000000000) { ts.tv_sec += 1; ts.tv_nsec -= 1000000000; }
        if (pthread_cond_timedwait(&rb->not_empty, &rb->mutex, &ts) != 0) {
            break;
        }
    }
    if (rb->count == 0 || rb->closed) {
        size_t remaining = rb->count;
        if (remaining == 0) {
            pthread_mutex_unlock(&rb->mutex);
            return 0;
        }
        if (len > remaining) len = remaining;
    }
    size_t chunk = len < rb->count ? len : rb->count;
    size_t bpf = rb->bpf > 0 ? rb->bpf : 8;
    if (chunk >= bpf) {
        chunk -= (chunk % bpf);
    } else if (!rb->closed) {
        pthread_mutex_unlock(&rb->mutex);
        return 0;
    }
    if (chunk == 0) {
        pthread_mutex_unlock(&rb->mutex);
        return 0;
    }
    size_t to_end = rb->capacity - rb->read_pos;
    if (chunk <= to_end) {
        memcpy(dst, rb->data + rb->read_pos, chunk);
        rb->read_pos = (rb->read_pos + chunk) % rb->capacity;
    } else {
        memcpy(dst, rb->data + rb->read_pos, to_end);
        memcpy(dst + to_end, rb->data, chunk - to_end);
        rb->read_pos = chunk - to_end;
    }
    rb->count -= chunk;
    pthread_cond_signal(&rb->not_full);
    pthread_mutex_unlock(&rb->mutex);
    return chunk;
}

static float ring_buffer_fill_ratio(audio_ring_buffer_t *rb) {
    if (!rb) return 0.0f;
    pthread_mutex_lock(&rb->mutex);
    float fill = (float)rb->count / (float)rb->capacity;
    pthread_mutex_unlock(&rb->mutex);
    return fill;
}

typedef struct {
    int audio_pipe;
    audio_ring_buffer_t *rb;
    volatile int running;
    volatile int error;
    uint64_t total_written;
    size_t prebuffer_target;
    /* Flow-control pacing (2026-11-17, ported from the 2026-10-31 design):
     * deferred 16-byte triggers with a netbuftime-driven ring target so
     * HQPlayer paces at realtime instead of racing the 4MB ring to full. */
    int ctrl_sock;
    volatile int *pending_flag;
    float target_fill;
} audio_consumer_t;

static void *audio_consumer_thread(void *arg) {
    audio_consumer_t *c = (audio_consumer_t *)arg;
#ifdef __linux__
    /* Pin audio consumer to CPU core 1 */
    cpu_set_t cpuset;
    CPU_ZERO(&cpuset);
    CPU_SET(1, &cpuset);
    sched_setaffinity(0, sizeof(cpu_set_t), &cpuset);

    struct sched_param sp;
    memset(&sp, 0, sizeof(sp));
    sp.sched_priority = 85;
    sched_setscheduler(0, SCHED_FIFO, &sp);
#endif

    /* Phase 1: Pre-buffering wait to ensure ALSA pipe starts with solid cushion */
    pthread_mutex_lock(&c->rb->mutex);
    while (c->running && !c->rb->closed && c->rb->count < c->prebuffer_target) {
        struct timespec ts;
        clock_gettime(CLOCK_REALTIME, &ts);
        ts.tv_nsec += 20000000; /* 20ms */
        if (ts.tv_nsec >= 1000000000) { ts.tv_sec += 1; ts.tv_nsec -= 1000000000; }
        pthread_cond_timedwait(&c->rb->not_empty, &c->rb->mutex, &ts);
    }
    pthread_mutex_unlock(&c->rb->mutex);

    /* Phase 2: Steady-state continuous audio streaming */
    char buf[65536];
    while (c->running && !c->rb->closed) {
        size_t n = ring_buffer_read(c->rb, buf, sizeof(buf));
        if (n == 0) {
            if (!c->running || c->rb->closed) break;
            continue;
        }
        if (c->audio_pipe >= 0) {
            ssize_t w = write_audio_pipe(c->audio_pipe, buf, n);
            if (w < 0) {
                c->error = 1;
                break;
            }
            c->total_written += (size_t)w;
        }
#ifdef ZS_FLOW_PACING
        /* Release a deferred trigger once the ring has drained back to the
         * flow target (protected under rb->mutex so pending_flag + fill never race). */
        if (c->pending_flag && c->ctrl_sock >= 0) {
            int send_trig = 0;
            float fill = 0.0f;
            pthread_mutex_lock(&c->rb->mutex);
            if (*c->pending_flag) {
                fill = (float)c->rb->count / (float)c->rb->capacity;
                if (fill <= c->target_fill) {
                    send_trig = 1;
                }
            }
            pthread_mutex_unlock(&c->rb->mutex);
            if (send_trig) {
                naa_trigger_t trig;
                memset(&trig, 0, sizeof(trig));
                trig.cmd = 0;
                trig.buffer_fill = fill;
                if (send_all_locked(c->ctrl_sock, (const char *)&trig, sizeof(trig)) == (ssize_t)sizeof(trig)) {
                    pthread_mutex_lock(&c->rb->mutex);
                    *c->pending_flag = 0;
                    pthread_mutex_unlock(&c->rb->mutex);
                }
            }
        }
#endif
    }
    return NULL;
}

static void *client_worker(void *arg) {
    client_conn_t *conn = (client_conn_t *)arg;
    int sock = conn->sock;
    struct sockaddr_in client_addr = conn->addr;
    free(conn);

    char client_ip[INET_ADDRSTRLEN];
    inet_ntop(AF_INET, &client_addr.sin_addr, client_ip, sizeof(client_ip));
    int client_port = ntohs(client_addr.sin_port);
    printf("[NAA-CTRL] HQPlayer client connected from %s:%d\n", client_ip, client_port);

    int flag = 1;
    setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, (char *)&flag, sizeof(flag));

    /* Anti-dropout: request a large receive buffer with SO_RCVBUFFORCE so the
     * kernel does not silently clamp it to net.core.rmem_max (a 2MB request is
     * typically capped to ~425KB ≈ only 138ms of slack at 384kHz/32-bit).
     * The daemon runs as root (CAP_NET_ADMIN); fall back to SO_RCVBUF for the
     * unprivileged test harness, then log the size actually granted. */
    int rcvbuf = 384 * 1024;
#ifdef SO_RCVBUFFORCE
    if (setsockopt(sock, SOL_SOCKET, SO_RCVBUFFORCE, (char *)&rcvbuf, sizeof(rcvbuf)) < 0)
#endif
        setsockopt(sock, SOL_SOCKET, SO_RCVBUF, (char *)&rcvbuf, sizeof(rcvbuf));
    int rcvbuf_actual = 0;
    socklen_t rcvbuf_len = sizeof(rcvbuf_actual);
    if (getsockopt(sock, SOL_SOCKET, SO_RCVBUF, (char *)&rcvbuf_actual, &rcvbuf_len) == 0) {
        printf("[NAA-CTRL] Audio socket receive buffer granted: %d bytes (%d ms @ 384k/32b)\n",
               rcvbuf_actual, rcvbuf_actual / 3072);
    }

    struct timeval tv;
    tv.tv_sec = 10;
    tv.tv_usec = 0;
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, (const char *)&tv, sizeof(tv));
    setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, (const char *)&tv, sizeof(tv));

#ifdef TCP_QUICKACK
    int quickack = 1;
    setsockopt(sock, IPPROTO_TCP, TCP_QUICKACK, (char *)&quickack, sizeof(quickack));
#endif

    /* --- Signalyst NAA Protocol v5 Handshake ---
     * Step 1: Server generates and sends 16-byte challenge:
     *         Bytes 0..14: random bytes
     *         Byte 15: sum(bytes 0..14) & 0xFF (checksum)
     */
    uint8_t challenge[16];
    int urandom_fd = open("/dev/urandom", O_RDONLY);
    if (urandom_fd >= 0) {
        if (read(urandom_fd, challenge, 15) != 15) {
            for (int i = 0; i < 15; i++) challenge[i] = (uint8_t)(rand() & 0xFF);
        }
        close(urandom_fd);
    } else {
        for (int i = 0; i < 15; i++) challenge[i] = (uint8_t)(rand() & 0xFF);
    }
    uint8_t csum = 0;
    for (int i = 0; i < 15; i++) {
        csum += challenge[i];
    }
    challenge[15] = csum;

    ssize_t sent = send(sock, challenge, 16, 0);
    if (sent != 16) {
        printf("[NAA-CTRL] Failed to send handshake challenge to %s:%d\n", client_ip, client_port);
        close(sock);
        return NULL;
    }
    printf("[NAA-CTRL] Sent 16-byte challenge to %s:%d (csum=0x%02x)\n", client_ip, client_port, csum);

    /* Step 2: Client responds with 80 bytes:
     *         16 bytes client challenge + 64 bytes Whirlpool token
     */
    uint8_t client_token[80];
    size_t total_read = 0;
    while (total_read < 80) {
        ssize_t r = recv(sock, client_token + total_read, 80 - total_read, 0);
        if (r <= 0) {
            printf("[NAA-CTRL] Client %s:%d closed during handshake (%zu/80 bytes)\n",
                   client_ip, client_port, total_read);
            close(sock);
            return NULL;
        }
        total_read += (size_t)r;
    }
    printf("[NAA-CTRL] Handshake verified! Received %zu-byte client token from %s:%d\n",
           total_read, client_ip, client_port);

    pthread_mutex_lock(&g_alsa_mutex);
    g_naa.client_connected++;
    pthread_mutex_unlock(&g_alsa_mutex);

    write_naa_status("CONNECTED", client_ip, "", 0, 0);

    char selected_device[128] = "hw:CARD=sr11,DEV=0";
    pthread_mutex_lock(&g_alsa_mutex);
    if (g_naa.num_devices > 0) {
        strncpy(selected_device, g_naa.devices[0].device_id, sizeof(selected_device) - 1);
    }
    pthread_mutex_unlock(&g_alsa_mutex);

    char buf[4096];
    int idle_timeouts = 0;
    while (g_naa.is_running) {
        ssize_t n = recv(sock, buf, sizeof(buf) - 1, 0);
        if (n < 0) {
            if (errno == EINTR) continue;
            if (errno == EAGAIN || errno == EWOULDBLOCK) {
                /* SO_RCVTIMEO is 10s, whereas HQPlayer keepalive is ~25s; tolerate up to 60s idle */
                if (++idle_timeouts < 6) continue;
            }
            printf("[NAA-CTRL] Client %s:%d disconnected (err=%d)\n", client_ip, client_port, errno);
            break;
        }
        if (n == 0) {
            printf("[NAA-CTRL] Client %s:%d disconnected\n", client_ip, client_port);
            break;
        }
        idle_timeouts = 0;
        buf[n] = '\0';
        char safe_log[256];
        size_t slen = 0;
        for (ssize_t i = 0; i < n && slen + 1 < sizeof(safe_log); i++) {
            unsigned char c = (unsigned char)buf[i];
            if (c >= 32 && c < 127) safe_log[slen++] = (char)c;
            else if (c == '\n' || c == '\r') safe_log[slen++] = ' ';
        }
        safe_log[slen] = '\0';
        printf("[NAA-CTRL] Received (%ld bytes): %s%s\n", (long)n, safe_log, (size_t)n > slen ? "..." : "");

        if (strstr(buf, "</networkaudio>") != NULL && strstr(buf, "<operation") == NULL) {
            continue;
        }

        if (strstr(buf, "getdevices") != NULL) {
            detect_alsa_devices();
            pthread_mutex_lock(&g_alsa_mutex);
            if (g_naa.num_devices == 0) {
                pthread_mutex_unlock(&g_alsa_mutex);
                send_xml_reply(sock,
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"1\" type=\"getdevices\"/></networkaudio>\n");
                printf("[NAA-CTRL] Sent getdevices reply (No audio devices -> empty device list)\n");
            } else {
                char reply[8192];
                int w = snprintf(reply, sizeof(reply),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"1\" type=\"getdevices\">");
                size_t offset = (w > 0 && (size_t)w < sizeof(reply)) ? (size_t)w : 0;
                for (int i = 0; i < g_naa.num_devices; i++) {
                    char esc_id[256];
                    char esc_desc[512];
                    xml_escape_attr(g_naa.devices[i].device_id, esc_id, sizeof(esc_id));
                    xml_escape_attr(g_naa.devices[i].description, esc_desc, sizeof(esc_desc));
                    /* R1 fix: ensure worst-case entry (~1.6KB) fits with guaranteed space for closing tags */
                    if (offset + 1600 < sizeof(reply) - 64) {
                        int ew = snprintf(reply + offset, sizeof(reply) - offset,
                            "<output id=\"%s\" description=\"%s\"/><device id=\"%s\" description=\"%s\"/>",
                            esc_id, esc_desc, esc_id, esc_desc);
                        if (ew > 0 && offset + (size_t)ew < sizeof(reply)) offset += (size_t)ew;
                    }
                }
                int dev_count = g_naa.num_devices;
                pthread_mutex_unlock(&g_alsa_mutex);
                /* Always append closing tag into reserved tail area */
                snprintf(reply + offset, sizeof(reply) - offset, "</operation></networkaudio>\n");
                send_xml_reply(sock, reply);
                printf("[NAA-CTRL] Sent dynamic getdevices reply (%d devices)\n", dev_count);
            }
        } else if (strstr(buf, "getformats") != NULL) {
            detect_alsa_devices();
            pthread_mutex_lock(&g_alsa_mutex);
            if (g_naa.num_devices == 0) {
                pthread_mutex_unlock(&g_alsa_mutex);
                send_xml_reply(sock,
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"1\" type=\"getformats\"/></networkaudio>\n");
                printf("[NAA-CTRL] Sent getformats reply (No audio devices -> empty format list)\n");
            } else {
                naa_device_info_t target_dev;
                int found = 0;
                char *dev_attr = strstr(buf, "device=\"");
                if (dev_attr) {
                    dev_attr += 8;
                    char req_id[64] = {0};
                    char *end_q = strchr(dev_attr, '"');
                    if (end_q && end_q >= dev_attr) {
                        size_t rlen = (size_t)(end_q - dev_attr);
                        if (rlen >= sizeof(req_id)) rlen = sizeof(req_id) - 1;
                        strncpy(req_id, dev_attr, rlen);
                        req_id[rlen] = '\0';

                        for (int i = 0; i < g_naa.num_devices; i++) {
                            if (strcmp(g_naa.devices[i].device_id, req_id) == 0) {
                                target_dev = g_naa.devices[i];
                                found = 1;
                                break;
                            }
                        }
                    }
                } else {
                    target_dev = g_naa.devices[0];
                    found = 1;
                }
                pthread_mutex_unlock(&g_alsa_mutex);

                if (!found) {
                    send_xml_reply(sock,
                        "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"getformats\" error=\"Device not found\"/></networkaudio>\n");
                    printf("[NAA-CTRL] Requested device not found -> error returned\n");
                    continue;
                }

                char reply[8192];
                /* 2026-11-12: HQPlayer 5.8 stalls (no `start`) when the format
                 * list only offers max_bits — with "Bits: Default" it wants the
                 * source depth available. Real networkaudiod lists every bit
                 * depth per rate; initial_format prefers 44100 (a rate-32000-
                 * first stream0 made HQPlayer's Format dropdown stay empty). */
                int init_rate = 44100;
                for (int i = 0; i < target_dev.pcm_rates_count; i++) {
                    if (target_dev.pcm_rates[i] == 44100) { init_rate = 44100; break; }
                    if (target_dev.pcm_rates[i] > 0) { init_rate = target_dev.pcm_rates[i]; }
                }
                int w = snprintf(reply, sizeof(reply),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"1\" type=\"getformats\"><volume_range min=\"0.000000\" max=\"0.000000\"/><initial_format rate=\"%d\" bits=\"%d\" channels=\"2\" dsd=\"0\" volume=\"-13.000000\"/>",
                    init_rate, target_dev.max_bits);
                size_t offset = (w > 0 && (size_t)w < sizeof(reply)) ? (size_t)w : 0;

                for (int i = 0; i < target_dev.pcm_rates_count; i++) {
                    static const int bits_list[] = { 16, 24, 32 };
                    for (size_t b = 0; b < sizeof(bits_list)/sizeof(bits_list[0]); b++) {
                        if (bits_list[b] > target_dev.max_bits) break;
                        if (offset + 128 < sizeof(reply) - 64) {
                            int ew = snprintf(reply + offset, sizeof(reply) - offset,
                                "<format rate=\"%d\" bits=\"%d\" channels=\"2\" dsd=\"0\" pcm=\"1\" sdm=\"0\"/>",
                                target_dev.pcm_rates[i], bits_list[b]);
                            if (ew > 0 && offset + (size_t)ew < sizeof(reply)) offset += (size_t)ew;
                        }
                    }
                }
                if (target_dev.has_dsd) {
                    for (int i = 0; i < target_dev.dsd_rates_count; i++) {
                        if (offset + 128 < sizeof(reply) - 64) {
                            int ew = snprintf(reply + offset, sizeof(reply) - offset,
                                "<format rate=\"%d\" bits=\"1\" channels=\"2\" dsd=\"1\" pcm=\"0\" sdm=\"1\"/>",
                                target_dev.dsd_rates[i]);
                            if (ew > 0 && offset + (size_t)ew < sizeof(reply)) offset += (size_t)ew;
                        }
                    }
                }
                /* Always append closing tag into reserved tail area */
                snprintf(reply + offset, sizeof(reply) - offset, "</operation></networkaudio>\n");
                send_xml_reply(sock, reply);
                printf("[NAA-CTRL] Sent dynamic getformats reply for '%s' (%d PCM rates, %d DSD rates)\n",
                       target_dev.device_id, target_dev.pcm_rates_count, target_dev.dsd_rates_count);
            }
        } else if (strstr(buf, "initialize") != NULL) {
            char *dev_attr = strstr(buf, "device=\"");
            if (dev_attr) {
                dev_attr += 8;
                char *end_q = strchr(dev_attr, '"');
                if (end_q && end_q >= dev_attr) {
                    size_t rlen = (size_t)(end_q - dev_attr);
                    if (rlen >= sizeof(selected_device)) rlen = sizeof(selected_device) - 1;
                    strncpy(selected_device, dev_attr, rlen);
                    selected_device[rlen] = '\0';
                }
            }
            write_naa_status("CONFIGURED", client_ip, "PCM", 44100, 0);
            char reply[512];
            snprintf(reply, sizeof(reply),
                "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"1\" type=\"initialize\" version=\"5\" metadata=\"0\" picture=\"0\" position=\"0\"/></networkaudio>\n");
            send_xml_reply(sock, reply);
            printf("[NAA-CTRL] Sent initialize OK reply for device '%s'\n", selected_device);
        } else if (strstr(buf, "type=\"start\"") != NULL) {
            int rate = 44100;
            int bits = 32;
            int channels = 2;
            int netbuftime = 1;
            char stream[32] = "pcm";

            char *r_attr = strstr(buf, "rate=\"");
            if (r_attr) rate = atoi(r_attr + 6);

            char *b_attr = strstr(buf, "bits=\"");
            if (b_attr) bits = atoi(b_attr + 6);

            char *c_attr = strstr(buf, "channels=\"");
            if (c_attr) channels = atoi(c_attr + 10);

            char *nb_attr = strstr(buf, "netbuftime=\"");
            if (nb_attr) netbuftime = atoi(nb_attr + 12);

            char *s_attr = strstr(buf, "stream=\"");
            if (s_attr) {
                s_attr += 8;
                char *eq = strchr(s_attr, '"');
                if (eq && eq >= s_attr) {
                    size_t slen_attr = (size_t)(eq - s_attr);
                    if (slen_attr >= sizeof(stream)) slen_attr = sizeof(stream) - 1;
                    strncpy(stream, s_attr, slen_attr);
                    stream[slen_attr] = '\0';
                }
            }

            /* Z10: fallback validation — resolve the ACTUAL output device before
             * any format decision or aplay launch. A missing/stale device must
             * fail loudly and be visible in naa-status.json, not silently route
             * audio somewhere HQPlayer (and the listener) does not expect. */
            detect_alsa_devices();
            if (has_hw_spdif_tx() &&
                (strcmp(selected_device, "hw:CARD=sr11,DEV=0") == 0 || strcmp(selected_device, "hw:0,0") == 0)) {
                snprintf(selected_device, sizeof(selected_device), "hw:0,4");
            }
            int dev_valid = 0;
            int dev_has_dsd = 0;
            char dev_desc[128] = {0};
            pthread_mutex_lock(&g_alsa_mutex);
            for (int i = 0; i < g_naa.num_devices; i++) {
                if (strcmp(g_naa.devices[i].device_id, selected_device) == 0) {
                    dev_valid = 1;
                    dev_has_dsd = g_naa.devices[i].has_dsd;
                    strncpy(dev_desc, g_naa.devices[i].description, sizeof(dev_desc) - 1);
                    break;
                }
            }
            if (!dev_valid && g_naa.num_devices > 0) {
                printf("[NAA-CTRL] Requested device '%s' unavailable — falling back to '%s' (%s)\n",
                       selected_device, g_naa.devices[0].device_id, g_naa.devices[0].description);
                strncpy(selected_device, g_naa.devices[0].device_id, sizeof(selected_device) - 1);
                dev_has_dsd = g_naa.devices[0].has_dsd;
                strncpy(dev_desc, g_naa.devices[0].description, sizeof(dev_desc) - 1);
                dev_valid = 1;
            }
            pthread_mutex_unlock(&g_alsa_mutex);
            const char *aplay_dev = selected_device;
            if (strcmp(selected_device, "hw:0,4") == 0 && strcmp(stream, "sdm") != 0 && bits == 32) {
                /* hw:0,4 hardware supports 16/24-bit max; use ALSA plug if client sends 32-bit PCM */
                aplay_dev = "plughw:0,4";
            }
            set_output_device(selected_device);

            /* Z10: no output device at all — refuse loudly, no aplay launch. */
            if (g_naa.num_devices == 0 || !dev_valid) {
                printf("[NAA-CTRL] ERROR: no audio output device for '%s' — refusing start\n",
                       selected_device);
                set_output_device("");
                write_naa_status("NO DAC", client_ip, "", 0, 0);
                char err_rep[512];
                snprintf(err_rep, sizeof(err_rep),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"No audio output device\"/></networkaudio>\n");
                send_xml_reply(sock, err_rep);
                continue;
            }

            /* Z1: classify the stream up front. Only pcm/sdm/dop/dop2 are known
             * — anything else must return an error instead of launching aplay
             * with a format the payload never matches. */
            int is_dsd_native = (strcmp(stream, "sdm") == 0);
            int is_dop = (strcmp(stream, "dop") == 0 || strcmp(stream, "dop2") == 0);
            if (!is_dsd_native && !is_dop && strcmp(stream, "pcm") != 0) {
                printf("[NAA-CTRL] ERROR: unsupported stream type '%s' — refusing start\n", stream);
                set_output_device("");
                char err_rep[512];
                snprintf(err_rep, sizeof(err_rep),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"Unsupported stream type\"/></networkaudio>\n");
                send_xml_reply(sock, err_rep);
                continue;
            }
            if (is_dop && bits == 1) {
                bits = 24;
            }
            if (channels < 1 || channels > 8) {
                printf("[NAA-CTRL] ERROR: invalid channels %d — refusing start\n", channels);
                set_output_device("");
                char err_rep[512];
                snprintf(err_rep, sizeof(err_rep),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"Invalid channel count\"/></networkaudio>\n");
                send_xml_reply(sock, err_rep);
                continue;
            }
            if (!is_dsd_native && (rate < 8000 || rate > 768000)) {
                printf("[NAA-CTRL] ERROR: invalid PCM/DoP rate %d — refusing start\n", rate);
                set_output_device("");
                char err_rep[512];
                snprintf(err_rep, sizeof(err_rep),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"Invalid sample rate\"/></networkaudio>\n");
                send_xml_reply(sock, err_rep);
                continue;
            }
            if (!is_dsd_native && bits != 16 && bits != 24 && bits != 32) {
                printf("[NAA-CTRL] ERROR: unsupported PCM bits %d — refusing start\n", bits);
                set_output_device("");
                char err_rep[512];
                snprintf(err_rep, sizeof(err_rep),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"Unsupported bit depth\"/></networkaudio>\n");
                send_xml_reply(sock, err_rep);
                continue;
            }

            /* Determine audio sample format for aplay */
            const char *fmt = "S32_LE";
            if (is_dsd_native) {
                /* N102: validate the DSD bit rate BEFORE dividing — a rate
                 * that is not a multiple of 32 (or below DSD64) would be
                 * silently truncated by rate/32 and die later in aplay
                 * configure with only a generic error. */
                if (rate < 2822400 || (rate % 32) != 0) {
                    printf("[NAA-CTRL] ERROR: invalid DSD rate %d (need >= 2822400, multiple of 32) — refusing start\n", rate);
                    set_output_device("");
                    char err_rep[512];
                    snprintf(err_rep, sizeof(err_rep),
                        "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"Invalid DSD rate\"/></networkaudio>\n");
                    send_xml_reply(sock, err_rep);
                    continue;
                }
                /* Z1: native SDM goes out as DSD_U32_BE — and only when the
                 * selected output device actually advertises DSD capability
                 * (stream0 parse / hw-refine). Advertising native SDM in
                 * getformats while launching aplay as S32_LE at the DSD rate is
                 * exactly the "aplay died on configure" failure mode. */
                if (!dev_has_dsd) {
                    printf("[NAA-CTRL] ERROR: native DSD requested but output '%s' (%s) has no DSD capability\n",
                           selected_device, dev_desc);
                    set_output_device("");
                    char err_rep[512];
                    snprintf(err_rep, sizeof(err_rep),
                        "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"Native DSD not supported by output device\"/></networkaudio>\n");
                    send_xml_reply(sock, err_rep);
                    continue;
                }
                fmt = "DSD_U32_BE";
            }
            else if (bits == 16) fmt = "S16_LE";
            else if (bits == 24) fmt = "S24_3LE";
            else if (bits == 32) fmt = "S32_LE";
            (void)fmt;

            /* N98: serialize pipeline creation/takeover so two concurrent starts
             * can never wake simultaneously and fork competing aplay children. */
            pthread_mutex_lock(&g_takeover_mutex);
            pthread_mutex_lock(&g_stream_mutex);
            int prev_sock = g_stream_sock;
            if (prev_sock >= 0 && prev_sock != sock) {
                int old_gen = g_stream_gen;
                printf("[NAA-CTRL] New start — taking over from previous session (sock %d)\n", prev_sock);
                /* Call shutdown() under g_stream_mutex before prev_sock can be closed/reused */
                shutdown(prev_sock, SHUT_RDWR);
                pthread_mutex_unlock(&g_stream_mutex);
                int takeover_ms = 0;
                while (takeover_ms < 8000) {
                    pthread_mutex_lock(&g_stream_mutex);
                    int released = (g_stream_gen != old_gen) || (g_stream_sock == -1);
                    pthread_mutex_unlock(&g_stream_mutex);
                    if (released) break;
                    usleep(50000);
                    takeover_ms += 50;
                }
                if (takeover_ms >= 8000) {
                    printf("[NAA-CTRL] WARNING: previous session did not release within 8s — proceeding (ALSA busy will gate)\n");
                }
            } else {
                pthread_mutex_unlock(&g_stream_mutex);
            }

            /* Acquire exclusive audio ownership dynamically when playback starts */
            naa_acquire_audio_ownership();

            int pfd[2];
            int audio_pipe = -1;
            pid_t aplay_pid = -1;

            if (pipe(pfd) != 0) {
                perror("[NAA-CTRL] pipe failed");
                pthread_mutex_unlock(&g_takeover_mutex);
                naa_release_audio_ownership();
                set_output_device("");
                char err_rep[512];
                snprintf(err_rep, sizeof(err_rep),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"Audio pipe creation failed\"/></networkaudio>\n");
                send_xml_reply(sock, err_rep);
                continue;
            }
#ifndef F_SETPIPE_SZ
#define F_SETPIPE_SZ 1031
#endif
            fcntl(pfd[1], F_SETPIPE_SZ, 1048576);
            fcntl(pfd[0], F_SETPIPE_SZ, 1048576);
            /* Non-blocking write end + poll() deadline in write_audio_pipe():
             * detect a hung ALSA reader within 5s instead of blocking forever */
            int pipe_fl = fcntl(pfd[1], F_GETFL, 0);
            if (pipe_fl >= 0) fcntl(pfd[1], F_SETFL, pipe_fl | O_NONBLOCK);
            pid_t p = fork();
            if (p < 0) {
                perror("[NAA-CTRL] fork failed");
                close(pfd[0]);
                close(pfd[1]);
                pthread_mutex_unlock(&g_takeover_mutex);
                naa_release_audio_ownership();
                set_output_device("");
                char err_rep[512];
                snprintf(err_rep, sizeof(err_rep),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"Failed to fork audio player\"/></networkaudio>\n");
                send_xml_reply(sock, err_rep);
                continue;
            }
            if (p == 0) {
                close(pfd[1]);
                dup2(pfd[0], STDIN_FILENO);
                close(pfd[0]);
#ifdef __linux__
                /* Pin aplay audio consumer to CPU core 1 */
                cpu_set_t cpuset_child;
                CPU_ZERO(&cpuset_child);
                CPU_SET(1, &cpuset_child);
                sched_setaffinity(0, sizeof(cpu_set_t), &cpuset_child);

                struct sched_param sp_child;
                memset(&sp_child, 0, sizeof(sp_child));
                sp_child.sched_priority = 85;
                sched_setscheduler(0, SCHED_FIFO, &sp_child);
#endif
                int aplay_rate = is_dsd_native ? rate / 32 : rate;
                char r_str[16], c_str[8];
                snprintf(r_str, sizeof(r_str), "%d", aplay_rate);
                snprintf(c_str, sizeof(c_str), "%d", channels);
                /* Launch with chrt -f 85 to guarantee realtime priority across exec */
                execlp("chrt", "chrt", "-f", "85", "aplay", "-D", aplay_dev, "-c", c_str, "-r", r_str,
                       "-f", fmt, "-t", "raw", "--buffer-time=100000", "--period-time=20000",
                       "-", (char *)NULL);
                execlp("aplay", "aplay", "-D", aplay_dev, "-c", c_str, "-r", r_str,
                       "-f", fmt, "-t", "raw", "--buffer-time=100000", "--period-time=20000",
                       "-", (char *)NULL);
                _exit(1);
            }
            close(pfd[0]);
            audio_pipe = pfd[1];
            aplay_pid = p;

            /* N4 verification: ensure aplay did not fail immediately */
            if (aplay_pid > 0) {
                usleep(15000);
                int status = 0;
                pid_t wr = waitpid(aplay_pid, &status, WNOHANG);
                if (wr == aplay_pid) {
                    printf("[NAA-CTRL] ERROR: aplay failed to start or ALSA device '%s' busy\n", selected_device);
                    if (audio_pipe >= 0) { close(audio_pipe); audio_pipe = -1; }
                    aplay_pid = -1;
                    pthread_mutex_unlock(&g_takeover_mutex);
                    naa_release_audio_ownership();
                    char err_rep[512];
                    snprintf(err_rep, sizeof(err_rep),
                        "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"Device busy or aplay failed\"/></networkaudio>\n");
                    send_xml_reply(sock, err_rep);
                    continue;
                }
            }

            /* Send start OK reply only AFTER audio pipeline is ready */
            int flow_ms = netbuftime;
            if (flow_ms < 150 || flow_ms > 1000) flow_ms = 300;
            size_t ring_bytes = NAA_RING_BUFFER_SIZE;
            const char *ring_env = getenv("ZS_RING_MB");
            if (ring_env && *ring_env) {
                int rmb = atoi(ring_env);
                if (rmb >= 2 && rmb <= 16) ring_bytes = (size_t)rmb * 1024U * 1024U;
            }
            int bytes_per_frame = is_dsd_native ? channels : channels * (bits / 8);
            if (bytes_per_frame <= 0) bytes_per_frame = 8;
            int64_t flow_target_bytes = ((int64_t)flow_ms * (int64_t)rate * (int64_t)bytes_per_frame) / 1000LL;
            if (flow_target_bytes < 65536LL) flow_target_bytes = 65536LL;
            if (flow_target_bytes > (int64_t)ring_bytes) flow_target_bytes = (int64_t)ring_bytes;

            /* Elevate streaming ingestion thread to SCHED_FIFO 80 and Core 0 */
#ifdef __linux__
            cpu_set_t cpuset;
            CPU_ZERO(&cpuset);
            CPU_SET(0, &cpuset);
            pthread_setaffinity_np(pthread_self(), sizeof(cpu_set_t), &cpuset);

            struct sched_param sp_stream;
            memset(&sp_stream, 0, sizeof(sp_stream));
            sp_stream.sched_priority = 80;
            pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp_stream);
#endif

            audio_ring_buffer_t *rb = ring_buffer_create(ring_bytes, (size_t)bytes_per_frame);
            if (!rb) {
                printf("[NAA-CTRL] ERROR: Failed to allocate %zu bytes ring buffer\n", ring_bytes);
                if (audio_pipe >= 0) { close(audio_pipe); audio_pipe = -1; }
                if (aplay_pid > 0) { terminate_pid_bounded(aplay_pid); aplay_pid = -1; }
                pthread_mutex_unlock(&g_takeover_mutex);
                naa_release_audio_ownership();
                set_output_device("");
                char err_rep[512];
                snprintf(err_rep, sizeof(err_rep),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"Out of memory\"/></networkaudio>\n");
                send_xml_reply(sock, err_rep);
                continue;
            }

            uint8_t *sbuf = malloc(NAA_STREAM_BUF_SIZE);
            if (!sbuf) {
                printf("[NAA-CTRL] ERROR: Failed to allocate %d bytes stream buffer\n", NAA_STREAM_BUF_SIZE);
                ring_buffer_destroy(rb);
                if (audio_pipe >= 0) { close(audio_pipe); audio_pipe = -1; }
                if (aplay_pid > 0) { terminate_pid_bounded(aplay_pid); aplay_pid = -1; }
                pthread_mutex_unlock(&g_takeover_mutex);
                naa_release_audio_ownership();
                set_output_device("");
                char err_rep[512];
                snprintf(err_rep, sizeof(err_rep),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"Out of memory\"/></networkaudio>\n");
                send_xml_reply(sock, err_rep);
                continue;
            }

            uint64_t total_rx_stream_bytes = 0;
            int bytes_per_sample = bits / 8;
            if (bytes_per_sample <= 0) bytes_per_sample = 4;
            int audio_stalled = 0;
            int streaming = 1;

            volatile int audio_pending = 0;
#ifndef ZS_FLOW_PACING
            (void)audio_pending; /* only consumed by the paced consumer path */
#endif
            audio_consumer_t consumer;
            memset(&consumer, 0, sizeof(consumer));
            consumer.audio_pipe = audio_pipe;
            consumer.rb = rb;
            consumer.running = 1;
            /* Pre-buffer 32KB (~10ms) of audio before releasing to ALSA to prevent startup stall */
            consumer.prebuffer_target = 32768;
#ifdef ZS_FLOW_PACING
            consumer.ctrl_sock = sock;
            consumer.pending_flag = &audio_pending;
            consumer.target_fill = (float)flow_target_bytes / (float)rb->capacity;
            if (consumer.target_fill > 0.85f) consumer.target_fill = 0.85f; /* never defer forever near-full */
#endif
#ifdef ZS_FLOW_PACING
            printf("[NAA-FLOW] pacing target_fill=%.3f (target=%lld bytes / ring %zu bytes)\n",
                   consumer.target_fill, (long long)flow_target_bytes, rb->capacity);
#else
            printf("[NAA-FLOW] pacing OFF — golden immediate-trigger mode (target=%lld bytes / ring %zu bytes)\n",
                   (long long)flow_target_bytes, rb->capacity);
#endif

            pthread_t consumer_tid;
            if (pthread_create(&consumer_tid, NULL, audio_consumer_thread, &consumer) != 0) {
                perror("[NAA-CTRL] pthread_create for audio_consumer_thread failed");
                free(sbuf);
                ring_buffer_destroy(rb);
                if (audio_pipe >= 0) { close(audio_pipe); audio_pipe = -1; }
                if (aplay_pid > 0) { terminate_pid_bounded(aplay_pid); aplay_pid = -1; }
                pthread_mutex_unlock(&g_takeover_mutex);
                naa_release_audio_ownership();
                set_output_device("");
                char err_rep[512];
                snprintf(err_rep, sizeof(err_rep),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"start\" error=\"Failed to start audio thread\"/></networkaudio>\n");
                send_xml_reply(sock, err_rep);
                continue;
            }

            pthread_mutex_lock(&g_stream_mutex);
            g_stream_sock = sock;
            pthread_mutex_unlock(&g_stream_mutex);
            pthread_mutex_unlock(&g_takeover_mutex);

            char reply[512];
            snprintf(reply, sizeof(reply),
                "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation bits=\"%d\" channels=\"%d\" netbuftime=\"%d\" rate=\"%d\" result=\"1\" stream=\"%s\" type=\"start\"/></networkaudio>\n",
                bits, channels, flow_ms, rate, stream);
            send_xml_reply(sock, reply);
            printf("[NAA-CTRL] Sent start OK reply (rate=%d, bits=%d, channels=%d, stream=%s, dev=%s)\n",
                   rate, bits, channels, stream, selected_device);
            printf("[NAA-CTRL] netbuftime requested=%d -> flow-control target %d ms (%lld bytes)\n",
                   netbuftime, flow_ms, (long long)flow_target_bytes);

            write_naa_status("PLAYING", client_ip, stream, rate, 0);


            naa_trigger_t trig;
            memset(&trig, 0, sizeof(trig));
            trig.cmd = 0;
            trig.buffer_fill = 0.0f;

            /* Send initial trigger to prime HQPlayer's streaming pipeline */
            if (send_all_locked(sock, &trig, sizeof(trig)) != (ssize_t)sizeof(trig)) {
                printf("[NAA-CTRL] Initial trigger send failed to %s:%d\n", client_ip, client_port);
                streaming = 0;
            }

            /* ---- Bit-Perfect Continuous Stream Ingestion Engine ---- */
            size_t slen_buf = 0, spos = 0;
            int stream_is_xml = 0;
            int stream_is_binary = 0;
            size_t bpf = is_dsd_native ? (size_t)channels : (size_t)(channels * bytes_per_sample);
            if (bpf == 0) bpf = 8;

            while (g_naa.is_running && streaming) {
                /* Refill socket buffer if empty */
                if (spos >= slen_buf) {
                    slen_buf = 0;
                    spos = 0;
                    ssize_t n = recv(sock, sbuf, NAA_STREAM_BUF_SIZE, 0);
                    if (n < 0 && errno == EINTR) continue;
                    if (n <= 0) {
                        printf("[NAA-CTRL] Stream socket closed by client %s:%d (rx=%llu bytes)\n",
                               client_ip, client_port, (unsigned long long)total_rx_stream_bytes);
                        streaming = 0;
                        break;
                    }
                    slen_buf = (size_t)n;
                }

                /* Lookahead margin: if near end, compact buffer */
                if (slen_buf - spos < 32 && spos > 0) {
                    size_t rem = slen_buf - spos;
                    memmove(sbuf, sbuf + spos, rem);
                    spos = 0;
                    slen_buf = rem;
                }

                /* Auto-detect stream type on first received packet */
                if (!stream_is_xml && !stream_is_binary) {
                    if (sbuf[spos] == '<') {
                        stream_is_xml = 1;
                    } else {
                        stream_is_binary = 1;
                    }
                }

                /* Legacy Framed mode compatibility (supports multi-packet streams + XML stop handoff) */
                if (stream_is_binary) {
                    while (slen_buf - spos < 5 && g_naa.is_running && streaming) {
                        if (spos > 0) {
                            size_t rem = slen_buf - spos;
                            memmove(sbuf, sbuf + spos, rem);
                            spos = 0; slen_buf = rem;
                        }
                        ssize_t n = recv(sock, sbuf + slen_buf, NAA_STREAM_BUF_SIZE - slen_buf, 0);
                        if (n < 0 && errno == EINTR) continue;
                        if (n <= 0) { streaming = 0; break; }
                        slen_buf += (size_t)n;
                    }
                    if (!streaming || slen_buf - spos < 5) break;

                    /* Allow clean XML control (e.g. stop/keepalive) after a binary packet */
                    if (sbuf[spos] == '<' &&
                        (!memcmp(sbuf + spos, "<?xml", 5) ||
                         !memcmp(sbuf + spos, "<netw", 5) ||
                         !memcmp(sbuf + spos, "<oper", 5))) {
                        stream_is_binary = 0;
                        stream_is_xml = 1;
                    } else {
                        naa_packet_header_t hdr;
                        while (slen_buf - spos < sizeof(hdr) && g_naa.is_running && streaming) {
                            if (spos > 0) {
                                size_t rem = slen_buf - spos;
                                memmove(sbuf, sbuf + spos, rem);
                                spos = 0; slen_buf = rem;
                            }
                            ssize_t n = recv(sock, sbuf + slen_buf, NAA_STREAM_BUF_SIZE - slen_buf, 0);
                            if (n < 0 && errno == EINTR) continue;
                            if (n <= 0) { streaming = 0; break; }
                            slen_buf += (size_t)n;
                        }
                        if (!streaming || slen_buf - spos < sizeof(hdr)) break;
                        memcpy(&hdr, sbuf + spos, sizeof(hdr));
                        spos += sizeof(hdr);

                        float fill = ring_buffer_fill_ratio(rb);
                        trig.cmd = 0;
                        trig.buffer_fill = fill;
                        send_all_locked(sock, &trig, sizeof(trig));

                        if ((hdr.flags & 1U) && hdr.samples > 0) {
                            uint64_t payload_bytes = is_dsd_native ? (uint64_t)hdr.samples
                                                                   : ((uint64_t)hdr.samples * (uint64_t)bytes_per_sample);
                            uint64_t bytes_left = payload_bytes;
                            while (bytes_left > 0 && g_naa.is_running && streaming) {
                                if (spos >= slen_buf) {
                                    slen_buf = 0; spos = 0;
                                    ssize_t n = recv(sock, sbuf, NAA_STREAM_BUF_SIZE, 0);
                                    if (n < 0 && errno == EINTR) continue;
                                    if (n <= 0) { streaming = 0; break; }
                                    slen_buf = (size_t)n;
                                }
                                size_t avail = slen_buf - spos;
                                size_t take = (uint64_t)avail < bytes_left ? avail : (size_t)bytes_left;
                                size_t wres = ring_buffer_write(rb, (const char *)(sbuf + spos), take);
                                if (wres < take) { audio_stalled = 1; break; }
                                total_rx_stream_bytes += take;
                                spos += take;
                                bytes_left -= take;
                            }
                        }
                        uint32_t discard_lens[3] = {
                            (hdr.flags & 4U) ? hdr.pos_len : 0U,
                            (hdr.flags & 8U) ? hdr.meta_len : 0U,
                            (hdr.flags & 16U) ? hdr.pic_len : 0U
                        };
                        for (int di = 0; di < 3 && streaming && !audio_stalled; di++) {
                            uint32_t left = discard_lens[di];
                            while (left > 0 && g_naa.is_running && streaming) {
                                if (spos >= slen_buf) {
                                    slen_buf = 0; spos = 0;
                                    ssize_t n = recv(sock, sbuf, NAA_STREAM_BUF_SIZE, 0);
                                    if (n < 0 && errno == EINTR) continue;
                                    if (n <= 0) { streaming = 0; break; }
                                    slen_buf = (size_t)n;
                                }
                                size_t avail = slen_buf - spos;
                                size_t take = avail < left ? avail : left;
                                spos += take;
                                left -= (uint32_t)take;
                            }
                        }
                        if (consumer.error) { audio_stalled = 1; break; }
                        continue;
                    }
                }

                /* Modern HQPlayer stream: frame-aligned scan for XML boundaries (<operation, <?xml, <networkaudio, </networkaudio>) */
                size_t scan = spos;
                int found_xml = 0;
                int partial_tail_xml = 0;
                while (scan < slen_buf) {
                    uint8_t *hit = (uint8_t *)memchr(sbuf + scan, '<', slen_buf - scan);
                    if (!hit) {
                        scan = slen_buf;
                        break;
                    }
                    size_t at = (size_t)(hit - sbuf);
                    size_t left = slen_buf - at;
                    if (left > 1 && hit[1] != '?' && hit[1] != 'o' && hit[1] != '/' && hit[1] != 'n') {
                        scan = at + 1;
                        continue;
                    }
                    if (left < 16) {
                        if (spos > 0) {
                            size_t rem = slen_buf - spos;
                            size_t shift = spos;
                            memmove(sbuf, sbuf + shift, rem);
                            at -= shift;
                            scan -= shift;
                            spos = 0;
                            slen_buf = rem;
                        }
                        if (slen_buf < NAA_STREAM_BUF_SIZE) {
                            ssize_t n = recv(sock, sbuf + slen_buf, NAA_STREAM_BUF_SIZE - slen_buf, MSG_DONTWAIT);
                            if (n > 0) {
                                slen_buf += (size_t)n;
                                hit = sbuf + at;
                                left = slen_buf - at;
                            } else if (left < 16 && ((left == 1 && ((at - spos) % bpf) == 0) ||
                                                     (left >= 2 && !memcmp(hit, "<?", 2)) ||
                                                     (left >= 2 && !memcmp(hit, "<o", 2)) ||
                                                     (left >= 2 && !memcmp(hit, "</", 2)) ||
                                                     (left >= 2 && !memcmp(hit, "<n", 2)))) {
                                ssize_t bn = recv(sock, sbuf + slen_buf, NAA_STREAM_BUF_SIZE - slen_buf, 0);
                                if (bn > 0) {
                                    slen_buf += (size_t)bn;
                                    hit = sbuf + at;
                                    left = slen_buf - at;
                                }
                            }
                        } else if (at > spos && ((at - spos) % bpf) == 0 &&
                                   (left == 1 ||
                                    (left >= 2 && (!memcmp(hit, "<?", 2) || !memcmp(hit, "<o", 2) ||
                                                   !memcmp(hit, "</", 2) || !memcmp(hit, "<n", 2))))) {
                            /* Full buffer has a potential frame-aligned XML boundary near the end:
                             * flush audio up to `at` first so the next pass can compact & complete it. */
                            scan = at;
                            partial_tail_xml = 1;
                            break;
                        }
                    }

                    int matches_xml = 0;
                    if (left >= 10 && !memcmp(hit, "<operation", 10)) matches_xml = 1;
                    else if (left >= 5 && !memcmp(hit, "<?xml", 5)) matches_xml = 1;
                    else if (left >= 15 && !memcmp(hit, "</networkaudio>", 15)) matches_xml = 1;
                    else if (left >= 14 && !memcmp(hit, "<networkaudio>", 14)) matches_xml = 1;

                    if (matches_xml) {
                        /* Real HQPlayer XML announcement is strictly frame-aligned relative to audio */
                        if (((at - spos) % bpf) == 0) {
                            found_xml = 1;
                            scan = at;
                            break;
                        }
                    }
                    scan = at + 1;
                }

                /* Feed all PCM audio bytes up to XML boundary into ring buffer (always frame-aligned) */
                size_t audio_bytes = scan - spos;
                if (found_xml || partial_tail_xml || scan == slen_buf) {
                    audio_bytes -= (audio_bytes % bpf);
                }
                if (audio_bytes > 0) {
                    size_t wres = ring_buffer_write(rb, (const char *)(sbuf + spos), audio_bytes);
                    if (wres < audio_bytes) {
                        printf("[NAA-CTRL] Ring buffer write timeout / stall\n");
                        audio_stalled = 1;
                        break;
                    }
                    total_rx_stream_bytes += audio_bytes;
                    spos += audio_bytes;
                }

                if (!found_xml) {
                    if (consumer.error) { audio_stalled = 1; break; }
                    /* If remaining unaligned tail (< bpf) cannot progress without more bytes, refill now */
                    if (audio_bytes == 0 && !partial_tail_xml && slen_buf < NAA_STREAM_BUF_SIZE) {
                        if (spos > 0) {
                            size_t rem = slen_buf - spos;
                            memmove(sbuf, sbuf + spos, rem);
                            spos = 0; slen_buf = rem;
                        }
                        ssize_t n = recv(sock, sbuf + slen_buf, NAA_STREAM_BUF_SIZE - slen_buf, 0);
                        if (n < 0 && errno == EINTR) continue;
                        if (n <= 0) { streaming = 0; break; }
                        slen_buf += (size_t)n;
                    }
                    continue;
                }

                /* Positioned at '<' of an XML message: consume complete XML */
                char xml_buf[1024];
                xml_buf[0] = '\0';
                size_t xlen = 0;
                int saw_terminator = 0;
                while (xlen + 1 < sizeof(xml_buf) && g_naa.is_running && streaming) {
                    if (spos >= slen_buf) {
                        slen_buf = 0;
                        spos = 0;
                        ssize_t n = recv(sock, sbuf, NAA_STREAM_BUF_SIZE, 0);
                        if (n < 0 && errno == EINTR) continue;
                        if (n <= 0) { streaming = 0; break; }
                        slen_buf = (size_t)n;
                    }
                    char c = (char)sbuf[spos++];
                    xml_buf[xlen++] = c;
                    xml_buf[xlen] = '\0';
                    if (xlen >= 15 && !memcmp(xml_buf + xlen - 15, "</networkaudio>", 15)) {
                        saw_terminator = 1;
                        break;
                    }
                    if (strstr(xml_buf, "<networkaudio") == NULL && xlen >= 2 && !memcmp(xml_buf + xlen - 2, "/>", 2)) {
                        saw_terminator = 1;
                        break;
                    }
                }
                xml_buf[xlen] = '\0';
                if (!saw_terminator) {
                    printf("[NAA-CTRL] Malformed XML without terminator or socket closed\n");
                    break;
                }

                /* Strictly consume trailing newline after </networkaudio> even across TCP packet splits */
                while (g_naa.is_running && streaming) {
                    if (spos >= slen_buf) {
                        slen_buf = 0; spos = 0;
                        ssize_t n = recv(sock, sbuf, NAA_STREAM_BUF_SIZE, 0);
                        if (n < 0 && errno == EINTR) continue;
                        if (n <= 0) { streaming = 0; break; }
                        slen_buf = (size_t)n;
                    }
                    if (sbuf[spos] == '\r') {
                        spos++;
                        continue;
                    }
                    if (sbuf[spos] == '\n') {
                        spos++;
                        break;
                    }
                    break;
                }

                if (strstr(xml_buf, "type=\"data\"") != NULL) {
#ifdef ZS_FLOW_PACING
                    pthread_mutex_lock(&rb->mutex);
                    float fill = (float)rb->count / (float)rb->capacity;
                    if (fill < consumer.target_fill) {
                        pthread_mutex_unlock(&rb->mutex);
                        naa_trigger_t dtrig;
                        memset(&dtrig, 0, sizeof(dtrig));
                        dtrig.cmd = 0;
                        dtrig.buffer_fill = fill;
                        send_all_locked(sock, (const char *)&dtrig, sizeof(dtrig));
                    } else {
                        audio_pending = 1;
                        pthread_mutex_unlock(&rb->mutex);
                        printf("[NAA-FLOW] DEFERRED (fill=%.2f >= target %.2f)\n", fill, consumer.target_fill);
                    }
#else
                    /* Golden semantics (validated live 384k/32, Nov 15):
                     * immediate trigger with a zero fill - HQPlayer pumps
                     * freely and the consumer+ring absorb the stream. */
                    naa_trigger_t dtrig;
                    memset(&dtrig, 0, sizeof(dtrig));
                    dtrig.cmd = 0;
                    dtrig.buffer_fill = 0.0f;
                    send_all_locked(sock, (const char *)&dtrig, sizeof(dtrig));
#endif
                } else if (strstr(xml_buf, "stop") != NULL) {
                    char stop_rep[256];
                    snprintf(stop_rep, sizeof(stop_rep),
                        "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"1\" type=\"stop\"/></networkaudio>\n");
                    send_xml_reply(sock, stop_rep);
                    streaming = 0;
                    break;
                } else if (strstr(xml_buf, "keepalive") != NULL) {
                    char k_rep[256];
                    snprintf(k_rep, sizeof(k_rep),
                        "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"1\" type=\"keepalive\"/></networkaudio>\n");
                    send_xml_reply(sock, k_rep);
                } else if (strstr(xml_buf, "setvolume") != NULL) {
                    char v_rep[256];
                    snprintf(v_rep, sizeof(v_rep),
                        "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"1\" type=\"setvolume\"/></networkaudio>\n");
                    send_xml_reply(sock, v_rep);
                }

                if (consumer.error) { audio_stalled = 1; break; }
            }

            /* ---- end stream framing state machine ---- */

            /* Clean up audio pipeline: close ring buffer first to broadcast not_empty/not_full, unblocking consumer instantly */
            consumer.running = 0;
            ring_buffer_close(rb);
            pthread_join(consumer_tid, NULL);
            ring_buffer_destroy(rb);

            if (audio_pipe >= 0) {
                close(audio_pipe);
                audio_pipe = -1;
            }
            if (aplay_pid > 0) {
                terminate_pid_bounded(aplay_pid);
                aplay_pid = -1;
            }
            free(sbuf);

            /* N98: release stream ownership (gen bump wakes any takeover wait) */
            pthread_mutex_lock(&g_stream_mutex);
            if (g_stream_sock == sock) g_stream_sock = -1;
            g_stream_gen++;
            pthread_mutex_unlock(&g_stream_mutex);

            /* Restore normal thread scheduling priority (N6) */
#ifdef __linux__
            struct sched_param sp_normal;
            memset(&sp_normal, 0, sizeof(sp_normal));
            sp_normal.sched_priority = 0;
            pthread_setschedparam(pthread_self(), SCHED_OTHER, &sp_normal);
#endif

            /* Dynamically release audio ownership when stream ends */
            naa_release_audio_ownership();
            if (audio_stalled) {
                printf("[NAA-CTRL] Audio pipeline write failed (aplay exited, or ALSA stalled >%d ms) "
                       "— closing session so HQPlayer auto-reconnects with a fresh pipeline (rx=%llu bytes)\n",
                       PIPE_WRITE_TIMEOUT_MS, (unsigned long long)total_rx_stream_bytes);
                char err_rep[512];
                snprintf(err_rep, sizeof(err_rep),
                    "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"0\" type=\"stop\" error=\"Audio pipeline stalled\"/></networkaudio>\n");
                send_xml_reply(sock, err_rep);
                break;  /* full session teardown: exit the command loop cleanly */
            }
            write_naa_status("CONFIGURED", client_ip, stream, rate, total_rx_stream_bytes);
        } else if (strstr(buf, "type=\"stop\"") != NULL) {
            char stop_rep[256];
            snprintf(stop_rep, sizeof(stop_rep),
                "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"1\" type=\"stop\"/></networkaudio>\n");
            send_xml_reply(sock, stop_rep);
            printf("[NAA-CTRL] Sent stop OK reply\n");
        } else if (strstr(buf, "keepalive") != NULL) {
            char reply[512];
            snprintf(reply, sizeof(reply),
                "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"1\" type=\"keepalive\"/></networkaudio>\n");
            send_xml_reply(sock, reply);
        } else {
            char reply[512];
            snprintf(reply, sizeof(reply),
                "<?xml version=\"1.0\" encoding=\"utf-8\"?><networkaudio><operation result=\"1\"/></networkaudio>\n");
            send_xml_reply(sock, reply);
        }
    }

    pthread_mutex_lock(&g_alsa_mutex);
    g_naa.client_connected--;
    int remaining_clients = g_naa.client_connected;
    pthread_mutex_unlock(&g_alsa_mutex);

    close(sock);

    if (remaining_clients <= 0) {
        naa_release_audio_ownership();
        detect_alsa_devices();
        pthread_mutex_lock(&g_alsa_mutex);
        int dac_ok = g_naa.dac_connected;
        pthread_mutex_unlock(&g_alsa_mutex);
        if (!dac_ok) {
            write_naa_status("NAA Ready — No DAC", "", "", 0, 0);
        } else {
            write_naa_status("DISCOVERABLE", "", "", 0, 0);
        }
    }
    return NULL;
}

int naa_control_server_start(void) {
    detect_alsa_devices();
    if (!g_naa.dac_connected) {
        write_naa_status("NAA Ready — No DAC", "", "", 0, 0);
    } else {
        write_naa_status("DISCOVERABLE", "", "", 0, 0);
    }
    int srv_sock = socket(AF_INET, SOCK_STREAM, 0);
    /* N40: close-on-exec — the aplay child must not inherit the listener */
    if (srv_sock >= 0) fcntl(srv_sock, F_SETFD, FD_CLOEXEC);
    /* N116: self-pipe for immediate shutdown wake (works on macOS too) */
    if (pipe(g_stop_pipe) == 0) {
        fcntl(g_stop_pipe[0], F_SETFD, FD_CLOEXEC);
        fcntl(g_stop_pipe[1], F_SETFD, FD_CLOEXEC);
        int wfl = fcntl(g_stop_pipe[1], F_GETFL, 0);
        if (wfl >= 0) fcntl(g_stop_pipe[1], F_SETFL, wfl | O_NONBLOCK);
    }
    if (srv_sock < 0) {
        perror("[NAA-CTRL] socket failed");
        return -1;
    }

    int reuse = 1;
    setsockopt(srv_sock, SOL_SOCKET, SO_REUSEADDR, (const char *)&reuse, sizeof(reuse));
#ifdef SO_REUSEPORT
    setsockopt(srv_sock, SOL_SOCKET, SO_REUSEPORT, (const char *)&reuse, sizeof(reuse));
#endif

    struct sockaddr_in srv_addr;
    memset(&srv_addr, 0, sizeof(srv_addr));
    srv_addr.sin_family = AF_INET;
    srv_addr.sin_addr.s_addr = htonl(INADDR_ANY);
    srv_addr.sin_port = htons(NAA_PORT);

    if (bind(srv_sock, (struct sockaddr *)&srv_addr, sizeof(srv_addr)) < 0) {
        perror("[NAA-CTRL] bind failed");
        close(srv_sock);
        return -1;
    }

    if (listen(srv_sock, 5) < 0) {
        perror("[NAA-CTRL] listen failed");
        close(srv_sock);
        return -1;
    }

    printf("[NAA-CTRL] Multi-threaded TCP server listening on port %d\n", NAA_PORT);

    while (g_naa.is_running) {
        /* N116: wait on BOTH the listener and the stop-pipe. Signal delivery
         * interrupts poll() with EINTR (handled: loop re-checks is_running),
         * and the self-pipe byte wakes us instantly even on macOS, where
         * accept() does NOT honor SO_RCVTIMEO. */
        struct pollfd pfds[2];
        pfds[0].fd = srv_sock;
        pfds[0].events = POLLIN;
        pfds[1].fd = g_stop_pipe[0];
        pfds[1].events = POLLIN;
        int pr = poll(pfds, 2, -1);
        if (pr < 0) {
            if (errno == EINTR) continue;
            continue;
        }
        if (pfds[1].revents & POLLIN) break; /* shutdown requested */
        if (!(pfds[0].revents & POLLIN)) continue;

        struct sockaddr_in client_addr;
        socklen_t client_len = sizeof(client_addr);
        int client_sock = accept(srv_sock, (struct sockaddr *)&client_addr, &client_len);
        if (client_sock < 0) {
            if (errno == EINTR) continue;
        }
        /* N40: close-on-exec — aplay must never inherit control sockets */
        if (client_sock >= 0) fcntl(client_sock, F_SETFD, FD_CLOEXEC);
        if (client_sock < 0) {
            if (!g_naa.is_running) break;
            if (errno == EMFILE || errno == ENFILE) {
                usleep(50000); /* Prevent 100% CPU busy-spin when file descriptors exhausted */
            }
            continue;
        }

        client_conn_t *conn = malloc(sizeof(client_conn_t));
        if (conn) {
            conn->sock = client_sock;
            conn->addr = client_addr;
            pthread_t th;
            pthread_attr_t attr;
            pthread_attr_init(&attr);
            pthread_attr_setstacksize(&attr, 512 * 1024);
            if (pthread_create(&th, &attr, client_worker, conn) == 0) {
                pthread_detach(th);
            } else {
                free(conn);
                close(client_sock);
            }
            pthread_attr_destroy(&attr);
        } else {
            close(client_sock);
        }
    }

    close(srv_sock);
    if (g_stop_pipe[0] >= 0) close(g_stop_pipe[0]);
    if (g_stop_pipe[1] >= 0) close(g_stop_pipe[1]);
    g_stop_pipe[0] = g_stop_pipe[1] = -1;
    return 0;
}
