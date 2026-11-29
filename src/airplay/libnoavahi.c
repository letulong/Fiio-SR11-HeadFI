/*
 * libnoavahi.so — permanent vendor-AirPlay neutralizer for FiiO SR11.
 *
 * LD_PRELOADed into mq_player only (via /usr/data/fiio/bin/mq_player_wrap,
 * bind-mounted over /usr/bin/mq_player). It makes avahi_client_new() and
 * avahi_threaded_poll_new() return NULL, which is the exact failure path
 * mq_player's embedded shairport 1.1.2 mdns_avahi.c already handles:
 * registration aborts, the process continues, and the broken AirPlay 1
 * service ("FIIO SR11", silent renderer, out_dev=USB_HOST_NULL) is never
 * advertised again. The modern receiver (shairport-sync, port 5050) and
 * avahi-daemon are untouched — they never load this library.
 *
 * Freestanding: no libc, no FP — safe in any MIPS O32 process.
 *
 * Rebuild recipe (2026-11-29): vendor glibc ld.so rejects FP_SOFT legacy-NaN
 * objects (`cannot open shared object file: ignored`); build freestanding
 * with zig cc -target mipsel-linux-gnueabihf -mcpu=mips32r2 -mfp64 -mnan=2008
 * -shared -nostdlib -fPIC -s, then patch ELF e_flags |= EF_MIPS_NAN2008
 * (0x70001407) and PT_MIPS_ABIFLAGS cpr1=2 / fp_abi=6 (FP64A) to match
 * /usr/bin/mq_player and /lib/libc.so.6 (zero FP instructions in this stub).
 * avahi_simple_poll_new/avahi_entry_group_new are stubbed too so every
 * avahi-client entry path fails.
 */
typedef struct AvahiClient AvahiClient;
typedef struct AvahiThreadedPoll AvahiThreadedPoll;
typedef struct AvahiPoll AvahiPoll;
typedef struct AvahiEntryGroup AvahiEntryGroup;
typedef void (*AvahiClientCallback)(AvahiClient *, int, void *);

__attribute__((visibility("default")))
AvahiThreadedPoll *avahi_threaded_poll_new(void) { return (void *)0; }

__attribute__((visibility("default")))
AvahiClient *avahi_client_new(const AvahiPoll *poll_api, int flags,
                              AvahiClientCallback cb, void *userdata, int *error) {
    (void)poll_api; (void)flags; (void)cb; (void)userdata;
    if (error) *error = 9; /* AVAHI_ERR_NO_DAEMON */
    return (void *)0;
}

__attribute__((visibility("default")))
AvahiPoll *avahi_simple_poll_new(void) { return (void *)0; }

__attribute__((visibility("default")))
AvahiEntryGroup *avahi_entry_group_new(void *client, void *cb, void *userdata) {
    (void)client; (void)cb; (void)userdata;
    return (void *)0;
}
