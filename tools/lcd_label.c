/* =============================================================================
 * FiiO SR11 ZenStream — Direct LCD Label Tool (7-char alphanumeric source line)
 * =============================================================================
 * Draws text directly on the front LCD using the vendor mq_ui protocol:
 *   open("/dev/aip_ioctl") -> ioctl(EF04, 176/16/0) -> 55 x ioctl(EF05, byte)
 * Font table extracted by emulating the per-character jump table at 0x4846B0
 * in stock mq_ui (39 glyphs: A-Z, 0-9, '-', '/', '.').
 *
 * Usage (on device):   lcd_label ' WEBUI ' /dev/aip_ioctl
 * Build (cross):       zig cc -target mipsel-linux-musl -mcpu=mips32r2 \
 *                        -Os -static -o lcd_label lcd_label.c
 * Prebuilt binary:     tools/lcd_label-mipsel (static, 44KB)
 *
 * api.cgi set_work_mode burst-draws the new mode label (~5s) so LAN/Web mode
 * changes are signaled on the physical display. mq_ui redraws its own screen
 * afterwards.
 * ============================================================================= */
/* Auto-generated from mq_ui font jump-table (0x4846B0) */
#include <stdio.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/ioctl.h>

typedef struct { unsigned char off, mask; } seg_t;
#define MAXSEG 8
static const struct { char ch; int n; seg_t s[MAXSEG]; } FONT[] = {
    {'-', 2, {{1,2}, {5,1}}},
    {'/', 2, {{2,2}, {4,1}}},
    {'0', 4, {{0,3}, {1,1}, {3,2}, {6,3}}},
    {'1', 2, {{3,1}, {4,2}}},
    {'2', 5, {{0,2}, {1,3}, {3,2}, {5,1}, {6,1}}},
    {'3', 4, {{1,3}, {3,2}, {5,1}, {6,3}}},
    {'4', 4, {{0,1}, {1,2}, {5,1}, {6,3}}},
    {'5', 5, {{0,1}, {1,3}, {3,2}, {5,1}, {6,2}}},
    {'6', 5, {{0,3}, {1,3}, {3,2}, {5,1}, {6,2}}},
    {'7', 2, {{1,1}, {6,3}}},
    {'8', 5, {{0,3}, {1,3}, {3,2}, {5,1}, {6,3}}},
    {'9', 5, {{0,1}, {1,3}, {3,2}, {5,1}, {6,3}}},
    {'A', 4, {{0,3}, {1,3}, {5,1}, {6,3}}},
    {'B', 5, {{0,3}, {1,2}, {3,2}, {5,1}, {6,2}}},
    {'C', 3, {{0,3}, {1,1}, {3,2}}},
    {'D', 4, {{1,1}, {3,3}, {4,2}, {6,3}}},
    {'E', 4, {{0,3}, {1,3}, {3,2}, {5,1}}},
    {'F', 3, {{0,3}, {1,3}, {5,1}}},
    {'G', 5, {{0,3}, {1,1}, {3,2}, {5,1}, {6,2}}},
    {'H', 4, {{0,3}, {1,2}, {5,1}, {6,3}}},
    {'I', 2, {{3,1}, {4,2}}},
    {'J', 2, {{3,2}, {6,3}}},
    {'K', 4, {{0,3}, {1,2}, {4,1}, {5,2}}},
    {'L', 2, {{0,3}, {3,2}}},
    {'M', 4, {{0,3}, {2,1}, {4,1}, {6,3}}},
    {'N', 4, {{0,3}, {2,1}, {5,2}, {6,3}}},
    {'O', 4, {{0,3}, {1,1}, {3,2}, {6,3}}},
    {'P', 4, {{0,3}, {1,3}, {5,1}, {6,1}}},
    {'Q', 5, {{0,3}, {1,1}, {3,2}, {5,2}, {6,3}}},
    {'R', 4, {{0,3}, {1,3}, {5,3}, {6,1}}},
    {'S', 5, {{0,1}, {1,3}, {3,2}, {5,1}, {6,2}}},
    {'T', 3, {{1,1}, {3,1}, {4,2}}},
    {'U', 3, {{0,3}, {3,2}, {6,3}}},
    {'V', 3, {{0,3}, {2,2}, {4,1}}},
    {'W', 4, {{0,3}, {2,2}, {5,2}, {6,3}}},
    {'X', 3, {{2,3}, {4,1}, {5,2}}},
    {'Y', 2, {{2,1}, {4,3}}},
    {'Z', 4, {{1,1}, {2,2}, {3,2}, {4,1}}},
    {'i', 1, {{6,3}}}
};
#define NFONT (int)(sizeof(FONT)/sizeof(FONT[0]))

int main(int argc, char **argv) {
    const char *text = argc > 1 ? argv[1] : "  NAA  ";
    const char *dev  = argc > 2 ? argv[2] : "/dev/mdio_ioctl";
    unsigned char frame[55];
    memset(frame, 0, sizeof(frame));
    for (int pos = 0; pos < 7 && text[pos]; pos++) {
        for (int i = 0; i < NFONT; i++) {
            if (FONT[i].ch == text[pos]) {
                for (int k = 0; k < FONT[i].n; k++)
                    frame[pos*7 + FONT[i].s[k].off] |= FONT[i].s[k].mask;
                break;
            }
        }
    }
    int fd = open(dev, O_RDWR);
    if (fd < 0) { perror(dev); return 1; }
    ioctl(fd, 0x8004EF04, 176);
    ioctl(fd, 0x8004EF04, 16);
    ioctl(fd, 0x8004EF04, 0);
    for (int i = 0; i < 55; i++)
        ioctl(fd, 0x8004EF05, frame[i]);
    close(fd);
    printf("LCD <- %s (via %s)\n", text, dev);
    return 0;
}
