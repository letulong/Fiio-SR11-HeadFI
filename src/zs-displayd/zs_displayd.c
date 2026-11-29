/* =============================================================================
 * FiiO SR11 ZenStream — Smart Display Daemon (zs_displayd)
 * =============================================================================
 * Keeps the front-panel 7-char alphanumeric line meaningful for the CUSTOM
 * audio modes while leaving vendor modes and the knob-menu UX untouched:
 *
 *   audio_mode=naa         streaming  ->  vendor screen (rate + volume);
 *                                         real negotiated rate only with
 *                                         lcd_rate=true (opt-in)
 *                          idle       ->  SILENT: vendor stock screen
 *                                         (bit rate + volume) shows through
 *   audio_mode=squeezelite             ->  "  LMS  "
 *   anything else (vendor modes)       ->  daemon stays silent
 *
 * Draw policy (coexists with mq_ui, which owns knob menus & vendor screens):
 *   - re-assert immediately on state change
 *   - heartbeat re-assert every HEARTBEAT_S (mq_ui event redraws are transient)
 *   - all drawing goes through the vendor aip_ioctl protocol (font extracted
 *     from stock mq_ui — same as tools/lcd_label.c)
 *
 * Build (cross):  zig cc -target mipsel-linux-musl -mcpu=mips32r2 -Os -static -s -o zs_displayd zs_displayd.c
 * Test on host:   ./zs_displayd --once   (prints the chosen label, no ioctl)
 * =============================================================================
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <signal.h>
#include <time.h>
#include <sys/ioctl.h>
#include <sys/stat.h>

#define AIP_DEV_DFT     "/dev/aip_ioctl"
#define NAA_STATUS_DFT  "/dev/shm/fiio/naa-status.json"
#define NAA_STATUS_ALT  "/tmp/naa-status.json"
#define AMODE_DFT       "/usr/data/fiio/audio_mode"
#define PIN_FILE_DFT    "/dev/shm/fiio_pairing_pin"
#define HEARTBEAT_S     5

/* env-overridable paths (test harness friendly, same pattern as naa-sr11d) */
static const char *AIP_DEV = AIP_DEV_DFT;
static const char *NAA_STATUS = NAA_STATUS_DFT;
static const char *AUDIO_MODE_FILE = AMODE_DFT;
static const char *CONFIG_FILE = "/usr/data/fiio/config/fiio_config.json";
static const char *PIN_FILE = PIN_FILE_DFT;

/* ---- LCD font (extracted from mq_ui jump table 0x4846B0, same as lcd_label) ---- */
typedef struct { unsigned char off, mask; } seg_t;
static const struct { char ch; int n; seg_t s[8]; } FONT[] = {
    {'-', 2, {{1,2},{5,1}}},
    {'/', 1, {{3,4}}},
    {'0', 5, {{0,3},{1,1},{3,3},{5,2},{6,1}}},
    {'1', 2, {{1,1},{6,1}}},
    {'2', 5, {{0,1},{1,3},{3,2},{5,3},{6,1}}},
    {'3', 5, {{0,1},{1,3},{3,2},{5,1},{6,1}}},
    {'4', 4, {{0,2},{1,1},{5,2},{6,3}}},
    {'5', 4, {{0,1},{1,2},{3,1},{5,3}}},
    {'6', 4, {{0,1},{1,2},{3,3},{5,1}}},
    {'7', 3, {{0,1},{1,3},{6,1}}},
    {'8', 5, {{0,3},{1,3},{3,3},{5,3},{6,1}}},
    {'9', 5, {{0,3},{1,1},{3,3},{5,2},{6,1}}},
    {'A', 5, {{0,3},{1,3},{5,1},{6,3}}},
    {'B', 5, {{0,3},{1,3},{3,3},{5,2},{6,3}}},
    {'C', 3, {{0,3},{3,3},{5,2}}},
    {'D', 5, {{0,3},{1,2},{3,3},{5,1},{6,3}}},
    {'E', 5, {{0,3},{1,2},{3,3},{5,3}}},
    {'F', 4, {{0,3},{1,2},{3,3},{5,1}}},
    {'G', 6, {{0,3},{1,2},{5,1},{3,1},{6,3},{6,2}}},
    {'H', 4, {{0,3},{1,1},{5,2},{6,3}}},
    {'I', 2, {{3,1},{4,2}}},
    {'J', 2, {{1,1},{6,1}}},
    {'K', 3, {{0,3},{5,2},{6,3}}},
    {'L', 2, {{0,3},{3,2}}},
    {'M', 5, {{0,3},{2,1},{4,1},{6,3},{5,1}}},
    {'N', 4, {{0,3},{2,1},{5,2},{6,3}}},
    {'O', 5, {{0,3},{1,1},{3,3},{5,2},{6,1}}},
    {'P', 4, {{0,3},{1,3},{5,1},{6,1}}},
    {'Q', 4, {{0,3},{1,1},{3,3},{5,2}}},
    {'R', 5, {{0,3},{1,3},{5,1},{6,3},{3,2}}},
    {'S', 5, {{0,1},{1,3},{3,2},{5,1},{6,2}}},
    {'T', 3, {{3,1},{4,2},{1,2}}},
    {'U', 4, {{0,3},{3,3},{4,1},{1,2}}},
    {'V', 3, {{0,3},{3,3},{4,1}}},
    {'W', 5, {{0,3},{1,3},{3,3},{5,1},{6,2}}},
    {'X', 3, {{2,3},{4,1},{5,2}}},
    {'Y', 3, {{2,1},{4,2},{5,3}}},
    {'Z', 4, {{0,1},{1,3},{5,1},{6,2}}},
};
#define NFONT (int)(sizeof(FONT)/sizeof(FONT[0]))

static int lcd_draw(const char *text) {
    unsigned char frame[55];
    memset(frame, 0, sizeof(frame));
    for (int pos = 0; pos < 7 && text[pos]; pos++) {
        for (int i = 0; i < NFONT; i++) {
            if (FONT[i].ch == text[pos]) {
                for (int k = 0; k < FONT[i].n; k++)
                    frame[pos * 7 + FONT[i].s[k].off] |= FONT[i].s[k].mask;
                break;
            }
        }
    }
    int fd = open(AIP_DEV, O_RDWR);
    if (fd < 0) return -1;
    int rc = 0;
    if (ioctl(fd, 0x8004EF04, 176) < 0 ||
        ioctl(fd, 0x8004EF04, 16) < 0 ||
        ioctl(fd, 0x8004EF04, 0) < 0) {
        rc = -1;
    }
    for (int i = 0; i < 55 && rc == 0; i++) {
        if (ioctl(fd, 0x8004EF05, frame[i]) < 0) rc = -1;
    }
    close(fd);
    return rc;
}

/* ---- tiny JSON field readers (device has no python) ---- */
static int json_str(const char *buf, const char *key, char *out, size_t outn) {
    char pat[64];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(buf, pat);
    if (!p) return 0;
    p = strchr(p + strlen(pat), ':');
    if (!p) return 0;
    p++;
    while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
    if (*p == '"') {
        p++;
        const char *e = strchr(p, '"');
        if (!e) return 0;
        size_t n = (size_t)(e - p) < outn - 1 ? (size_t)(e - p) : outn - 1;
        memcpy(out, p, n); out[n] = 0;
        return 1;
    }
    char *endptr = NULL;
    long v = strtol(p, &endptr, 10);
    if (endptr == p) return 0;
    snprintf(out, outn, "%ld", v);
    return 1;
}

static int json_bool(const char *buf, const char *key) {
    char pat[64];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(buf, pat);
    if (!p) return 0;
    p += strlen(pat);
    while (*p == ' ' || *p == '\t') p++;
    if (*p != ':') return 0;
    p++;
    while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
    return (strncmp(p, "true", 4) == 0 &&
            (p[4] == '\0' || p[4] == ',' || p[4] == '}' || p[4] == ' ' || p[4] == '\t' || p[4] == '\r' || p[4] == '\n'));
}

static int read_file(const char *path, char *buf, size_t n) {
    int fd = open(path, O_RDONLY);
    if (fd < 0) return 0;
    ssize_t r = read(fd, buf, n - 1);
    close(fd);
    if (r <= 0) return 0;
    buf[r] = 0;
    return 1;
}

/* Format PCM/DSD rate into the 7-char field, FiiO style: 44K1/96K/176K4/384K/DSD256 */
static void fmt_pcm(long rate, char *out /* 9 bytes */) {
    if (rate <= 0 || rate > 99999999L) { out[0] = 0; return; }
    if (rate == 2822400L) { snprintf(out, 9, " DSD64 "); return; }
    if (rate == 5644800L) { snprintf(out, 9, "DSD128 "); return; }
    if (rate == 11289600L) { snprintf(out, 9, "DSD256 "); return; }
    if (rate == 22579200L) { snprintf(out, 9, "DSD512 "); return; }
    if (rate % 1000L == 0) snprintf(out, 8, "%ldK", rate / 1000L);
    else snprintf(out, 8, "%ldK%ld", rate / 1000L, (rate % 1000L) / 100L);
}

static void compose_label(char *out /* 9 bytes */) {
    static int env_done = 0;
    if (!env_done) {
        env_done = 1;
        const char *e;
        if ((e = getenv("ZS_AIP_DEV"))) AIP_DEV = e;
        if ((e = getenv("ZS_NAA_STATUS"))) NAA_STATUS = e;
        if ((e = getenv("ZS_AUDIO_MODE"))) AUDIO_MODE_FILE = e;
        if ((e = getenv("ZS_CONFIG_FILE"))) CONFIG_FILE = e;
        if ((e = getenv("ZS_PIN_FILE"))) PIN_FILE = e;
    }
    /* Pending web-auth pairing PIN overrides everything (C5): "P450285" */
    char pinbuf[64];
    if (read_file(PIN_FILE, pinbuf, sizeof(pinbuf))) {
        char digits[8];
        int di = 0;
        const char *q = strchr(pinbuf, '|');
        if (q) {
            for (const char *p = pinbuf; p < q && di < 6; p++) {
                if (*p >= '0' && *p <= '9') digits[di++] = *p;
            }
            if (di == 6) {
                long exp = strtol(q + 1, NULL, 10);
                if (exp > 0 && time(NULL) <= exp) {
                    digits[di] = 0;
                    snprintf(out, 9, "P%s", digits);
                    return;
                }
            }
        }
    }
    char mode[32] = {0}, st[1024] = {0}, val[64] = {0};
    read_file(AUDIO_MODE_FILE, mode, sizeof(mode));
    /* trim whitespace */
    size_t mlen = strlen(mode);
    while (mlen > 0 && (mode[mlen - 1] == '\n' || mode[mlen - 1] == '\r' || mode[mlen - 1] == ' ' || mode[mlen - 1] == '\t')) {
        mode[--mlen] = 0;
    }

    if (strcmp(mode, "naa") == 0) {
        char cfg[8192];
        if (!read_file(NAA_STATUS, st, sizeof(st)))
            read_file(NAA_STATUS_ALT, st, sizeof(st));
        if (json_str(st, "state", val, sizeof(val)) && strcmp(val, "PLAYING") == 0) {
            /* While music plays, the vendor mq_ui owns the 7-seg line and
             * shows its own rate text; our heartbeat overlay interleaved
             * frames with it and rendered garbled characters. Back off
             * during playback unless the owner opts in via lcd_rate. */
            if (read_file(CONFIG_FILE, cfg, sizeof(cfg)) && json_bool(cfg, "lcd_rate") &&
                json_str(st, "rate", val, sizeof(val))) {
                long r = strtol(val, NULL, 10);
                fmt_pcm(r, out);
                return;
            }
            out[0] = 0; /* silent: vendor screen takes over while playing */
            return;
        }
        out[0] = 0;
        return;
    }
    if (strcmp(mode, "squeezelite") == 0) {
        snprintf(out, 9, "  LMS  ");
        return;
    }
    out[0] = 0; /* vendor mode: stay silent */
}

static volatile sig_atomic_t g_stop = 0;
static void on_sig(int sig) { (void)sig; g_stop = 1; }

int main(int argc, char **argv) {
    int once = (argc > 1 && strcmp(argv[1], "--once") == 0);
    char label[9] = {0}, drawn[9] = {0};
    time_t last_draw = 0;
    int ever_drawn = 0;

    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);

    while (!g_stop) {
        compose_label(label);

        if (label[0] &&
            (!ever_drawn || strcmp(label, drawn) != 0 ||
             time(NULL) - last_draw >= HEARTBEAT_S)) {
            if (once) {
                printf("zs_displayd label: [%s]\n", label);
                return 0; /* --once: print-only per header comment (no ioctl) */
            }
            if (lcd_draw(label) == 0) {
                snprintf(drawn, sizeof(drawn), "%s", label);
                last_draw = time(NULL);
                ever_drawn = 1;
            }
        }
        if (once) { printf("zs_displayd: silent\n"); return 0; }
        sleep(1);
    }
    return 0;
}
