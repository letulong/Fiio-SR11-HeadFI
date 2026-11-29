#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>
#include <pthread.h>
#include <sys/stat.h>

#include "naa_protocol.h"

naa_config_t g_naa;

int naa_acquire_audio_ownership(void) {
    mkdir("/dev/shm/fiio", 0777);
    FILE *f = fopen(AUDIO_OWNER_FILE, "w");
    if (f) {
        fprintf(f, "naa\n");
        fclose(f);
        printf("[NAA-MAIN] Acquired audio ownership -> %s (naa)\n", AUDIO_OWNER_FILE);
        return 0;
    }
    return -1;
}

void naa_release_audio_ownership(void) {
    /* If we are the current owner, reset to idle */
    FILE *f = fopen(AUDIO_OWNER_FILE, "r");
    if (f) {
        char owner[32] = {0};
        if (fgets(owner, sizeof(owner), f)) {
            if (strstr(owner, "naa")) {
                fclose(f);
                f = fopen(AUDIO_OWNER_FILE, "w");
                if (f) {
                    fprintf(f, "idle\n");
                    fclose(f);
                }
                printf("[NAA-MAIN] Released audio ownership -> idle\n");
                return;
            }
        }
        fclose(f);
    }
}

/* N116: the handler only FLAGS shutdown (async-signal-safe). The previous
 * _exit(0) bypassed every worker teardown - aplay children were orphaned
 * holding the DAC and the ownership file went stale until the next start. */
static volatile sig_atomic_t g_shutdown_started = 0;
static void sig_handler(int sig) {
    (void)sig;
    g_shutdown_started++;
    g_naa.is_running = 0;
    naa_notify_shutdown(); /* N116: wake the accept loop (self-pipe) */
    const char msg[] = "[NAA-MAIN] Termination signal - unwinding for clean shutdown...\n";
    (void)write(STDERR_FILENO, msg, sizeof(msg) - 1);
    /* Second signal = operator insists: force exit (the first one already
     * asked the loops to unwind; if teardown is wedged, honor the request). */
    if (g_shutdown_started >= 2) {
        const char msg2[] = "[NAA-MAIN] Second signal - forcing exit.\n";
        (void)write(STDERR_FILENO, msg2, sizeof(msg2) - 1);
        _exit(0);
    }
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);
    memset(&g_naa, 0, sizeof(g_naa));
    g_naa.is_running = 1;
    strncpy(g_naa.name, NAA_DEFAULT_NAME, sizeof(g_naa.name) - 1);
    g_naa.name[sizeof(g_naa.name) - 1] = '\0';

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--name") == 0 && i + 1 < argc) {
            strncpy(g_naa.name, argv[++i], sizeof(g_naa.name) - 1);
            g_naa.name[sizeof(g_naa.name) - 1] = '\0'; /* N117: strncpy does not NUL on truncation */
        } else if (strcmp(argv[i], "--daemon") == 0) {
#if defined(__APPLE__)
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
#endif
            if (daemon(0, 0) != 0) {
                perror("[NAA-MAIN] daemon failed");
            }
#if defined(__APPLE__)
#pragma clang diagnostic pop
#endif
        }
    }

    signal(SIGINT, sig_handler);
    signal(SIGTERM, sig_handler);
    signal(SIGHUP, SIG_IGN);
    signal(SIGPIPE, SIG_IGN);

    printf("====================================================\n");
    printf(" FiiO SR11 NAA Daemon (naa-sr11d) v" NAA_VERSION "\n");
    printf(" High-Fidelity Signalyst HQPlayer 5 Network Adapter\n");
    printf(" Adapter Name: %s | Protocol Version: " NAA_PROTOCOL_VERSION "\n", g_naa.name);
    printf("====================================================\n");

    pthread_t disc_th;
    pthread_attr_t disc_attr;
    pthread_attr_init(&disc_attr);
    pthread_attr_setstacksize(&disc_attr, 256 * 1024);
    if (pthread_create(&disc_th, &disc_attr, naa_discovery_thread, NULL) != 0) {
        perror("[NAA-MAIN] pthread_create for discovery failed");
        pthread_attr_destroy(&disc_attr);
        return 1;
    }
    pthread_attr_destroy(&disc_attr);
    pthread_detach(disc_th);

    /* Run control server loop */
    naa_control_server_start();

    naa_release_audio_ownership();
    unlink("/dev/shm/fiio/naa-status.json");
    unlink("/tmp/naa-status.json");
    return 0;
}
