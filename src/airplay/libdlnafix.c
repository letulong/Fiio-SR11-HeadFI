/*
 * FiiO SR11 ZenStream — DLNA UPnP Loopback Shim (libdlnafix.so)
 *
 * Redirects mq_player's UPnP AVTransport HTTP server bind() from LAN port
 * 49494..49520 to 127.0.0.1:(port+100) while reporting the original LAN
 * address/port back via getsockname(), so SSDP announcements and description.xml
 * continue advertising http://<LAN_IP>:49494/ while dlna_proxy owns external
 * :49494 and prevents BubbleUPnP SetNextAVTransportURI / Paused-SetURI freezes.
 *
 * Build (macOS / Linux with Zig 0.13.0):
 *   zig cc -target mipsel-linux-gnueabihf -mcpu=mips32r2 -mfp64 -mnan=2008 \
 *       -shared -nostdlib -fPIC -O2 -s -o libdlnafix.so libdlnafix.c
 *   (Plus patch ELF e_flags/PT_MIPS_ABIFLAGS to FP64A+NAN2008 matching mq_player)
 */

#include <stdint.h>

#define NR_CLOSE        4006L
#define NR_BIND         4169L
#define NR_GETSOCKNAME  4172L

#define MAX_TRACKED_FDS 1024
#define DLNA_PORT_MIN   49494
#define DLNA_PORT_MAX   49520
#define PORT_SHIFT      100

extern int *__errno_location(void);

struct tracked_sock {
    uint8_t active;
    uint8_t orig_addr[8]; /* sa_family (2) + sin_port (2) + sin_addr (4) */
};

static struct tracked_sock g_socks[MAX_TRACKED_FDS];

static inline long mips_sys3(long nr, long a0, long a1, long a2, long *err_flag) {
    register long r_v0 __asm__("$2") = nr;
    register long r_a0 __asm__("$4") = a0;
    register long r_a1 __asm__("$5") = a1;
    register long r_a2 __asm__("$6") = a2;
    register long r_a3 __asm__("$7");
    __asm__ volatile(
        "syscall\n"
        : "+r"(r_v0), "=r"(r_a3)
        : "r"(r_a0), "r"(r_a1), "r"(r_a2)
        : "$1", "$3", "$8", "$9", "$10", "$11", "$12", "$13", "$14", "$15", "$24", "$25", "memory"
    );
    *err_flag = r_a3;
    return r_v0;
}

static inline int set_errno_ret(long ret, long err_flag) {
    if (err_flag) {
        int *ep = __errno_location();
        if (ep) *ep = (int)ret;
        return -1;
    }
    return (int)ret;
}

int bind(int sockfd, const void *addr, uint32_t addrlen) {
    const uint8_t *b = (const uint8_t *)addr;
    long err = 0;

    if (b && addrlen >= 16) {
        uint16_t family = (uint16_t)b[0] | ((uint16_t)b[1] << 8); /* little-endian mipsel */
        if (family == 2) {
            uint16_t port = ((uint16_t)b[2] << 8) | (uint16_t)b[3];
            int is_loopback = (b[4] == 127 && b[5] == 0 && b[6] == 0 && b[7] == 1);
            if (!is_loopback && port >= DLNA_PORT_MIN && port <= DLNA_PORT_MAX) {
                uint8_t local_sa[16];
                for (uint32_t i = 0; i < 16; i++) local_sa[i] = b[i];
                uint16_t mapped_port = (uint16_t)(port + PORT_SHIFT);
                local_sa[2] = (uint8_t)(mapped_port >> 8);
                local_sa[3] = (uint8_t)(mapped_port & 0xff);
                local_sa[4] = 127;
                local_sa[5] = 0;
                local_sa[6] = 0;
                local_sa[7] = 1;

                long r = mips_sys3(NR_BIND, (long)sockfd, (long)local_sa, (long)addrlen, &err);
                if (!err && r == 0 && sockfd >= 0 && sockfd < MAX_TRACKED_FDS) {
                    for (int i = 0; i < 8; i++) g_socks[sockfd].orig_addr[i] = b[i];
                    __atomic_store_n(&g_socks[sockfd].active, 1, __ATOMIC_RELEASE);
                }
                return set_errno_ret(r, err);
            }
        }
    }

    long r = mips_sys3(NR_BIND, (long)sockfd, (long)addr, (long)addrlen, &err);
    return set_errno_ret(r, err);
}

int getsockname(int sockfd, void *addr, uint32_t *addrlen) {
    long err = 0;
    long r = mips_sys3(NR_GETSOCKNAME, (long)sockfd, (long)addr, (long)addrlen, &err);
    if (!err && r == 0 && sockfd >= 0 && sockfd < MAX_TRACKED_FDS && addr && addrlen && *addrlen >= 8) {
        if (__atomic_load_n(&g_socks[sockfd].active, __ATOMIC_ACQUIRE)) {
            uint8_t *out = (uint8_t *)addr;
            out[2] = g_socks[sockfd].orig_addr[2];
            out[3] = g_socks[sockfd].orig_addr[3];
            /* Restore original LAN IP if bind() specified a non-zero IP */
            if (g_socks[sockfd].orig_addr[4] | g_socks[sockfd].orig_addr[5] |
                g_socks[sockfd].orig_addr[6] | g_socks[sockfd].orig_addr[7]) {
                out[4] = g_socks[sockfd].orig_addr[4];
                out[5] = g_socks[sockfd].orig_addr[5];
                out[6] = g_socks[sockfd].orig_addr[6];
                out[7] = g_socks[sockfd].orig_addr[7];
            }
        }
    }
    return set_errno_ret(r, err);
}

int close(int fd) {
    long err = 0;
    if (fd >= 0 && fd < MAX_TRACKED_FDS) {
        __atomic_store_n(&g_socks[fd].active, 0, __ATOMIC_RELEASE);
    }
    long r = mips_sys3(NR_CLOSE, (long)fd, 0, 0, &err);
    return set_errno_ret(r, err);
}
