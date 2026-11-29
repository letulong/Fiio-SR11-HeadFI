#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/types.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <net/if.h>
#include <ifaddrs.h>
#include <time.h>
#include <errno.h>

#include "naa_protocol.h"

static void join_multicast_groups(int sock) {
    const char *groups[] = { NAA_MCAST_GRP_1, NAA_MCAST_GRP_2 };
    
    /* First join default */
    for (int i = 0; i < 2; i++) {
        struct ip_mreq mreq;
        memset(&mreq, 0, sizeof(mreq));
        mreq.imr_multiaddr.s_addr = inet_addr(groups[i]);
        mreq.imr_interface.s_addr = htonl(INADDR_ANY);
        setsockopt(sock, IPPROTO_IP, IP_ADD_MEMBERSHIP, (char *)&mreq, sizeof(mreq));
    }

    /* Then enumerate all interfaces */
    struct ifaddrs *ifaddr, *ifa;
    if (getifaddrs(&ifaddr) != -1) {
        for (ifa = ifaddr; ifa != NULL; ifa = ifa->ifa_next) {
            if (ifa->ifa_addr && ifa->ifa_addr->sa_family == AF_INET) {
                if (!(ifa->ifa_flags & IFF_LOOPBACK) && (ifa->ifa_flags & IFF_UP)) {
                    struct sockaddr_in *sa = (struct sockaddr_in *)ifa->ifa_addr;
                    for (int i = 0; i < 2; i++) {
                        struct ip_mreq mreq;
                        memset(&mreq, 0, sizeof(mreq));
                        mreq.imr_multiaddr.s_addr = inet_addr(groups[i]);
                        mreq.imr_interface = sa->sin_addr;
                        if (setsockopt(sock, IPPROTO_IP, IP_ADD_MEMBERSHIP, (char *)&mreq, sizeof(mreq)) == 0) {
                            printf("[NAA-DISC] Joined %s on %s (%s)\n",
                                   groups[i], ifa->ifa_name, inet_ntoa(sa->sin_addr));
                        }
                    }
                }
            }
        }
        freeifaddrs(ifaddr);
    }
}

void *naa_discovery_thread(void *arg) {
    (void)arg;
    int sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (sock < 0) {
        perror("[NAA-DISC] socket creation failed");
        return NULL;
    }
    /* N40: close-on-exec — child processes (aplay) must not inherit it */
    fcntl(sock, F_SETFD, FD_CLOEXEC);

    int reuse = 1;
    setsockopt(sock, SOL_SOCKET, SO_REUSEADDR, (const char *)&reuse, sizeof(reuse));
#ifdef SO_REUSEPORT
    setsockopt(sock, SOL_SOCKET, SO_REUSEPORT, (const char *)&reuse, sizeof(reuse));
#endif
    int broadcast = 1;
    setsockopt(sock, SOL_SOCKET, SO_BROADCAST, (const char *)&broadcast, sizeof(broadcast));

    unsigned char mcast_loop = 0;
    setsockopt(sock, IPPROTO_IP, IP_MULTICAST_LOOP, (char *)&mcast_loop, sizeof(mcast_loop));

    /* Set 1-second receive timeout so loop can periodically beacon */
    struct timeval tv;
    tv.tv_sec = 1;
    tv.tv_usec = 0;
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, (const char *)&tv, sizeof(tv));

    struct sockaddr_in bind_addr;
    memset(&bind_addr, 0, sizeof(bind_addr));
    bind_addr.sin_family = AF_INET;
    bind_addr.sin_addr.s_addr = htonl(INADDR_ANY);
    bind_addr.sin_port = htons(NAA_PORT);

    if (bind(sock, (struct sockaddr *)&bind_addr, sizeof(bind_addr)) < 0) {
        perror("[NAA-DISC] bind failed");
        close(sock);
        return NULL;
    }

    join_multicast_groups(sock);
    time_t last_mcast_refresh = time(NULL);

    printf("[NAA-DISC] Discovery service running on UDP port %d\n", NAA_PORT);

    char buf[2048];

    while (g_naa.is_running) {
        time_t now = time(NULL);
        if (now - last_mcast_refresh >= 5) {
            join_multicast_groups(sock);
            last_mcast_refresh = now;
        }

        struct sockaddr_in client_addr;
        socklen_t addr_len = sizeof(client_addr);
        ssize_t n = recvfrom(sock, buf, sizeof(buf) - 1, 0, (struct sockaddr *)&client_addr, &addr_len);
        if (n <= 0) {
            if (!g_naa.is_running) break;
            continue;
        }
        buf[n] = '\0';

        /* Ignore daemon's own responses / self-announcements to avoid echo storms */
        if (strstr(buf, "Network Audio Daemon") != NULL) {
            continue;
        }

        if (strstr(buf, "<discover") != NULL || strstr(buf, "<trigger") != NULL) {
            char client_ip[INET_ADDRSTRLEN];
            inet_ntop(AF_INET, &client_addr.sin_addr, client_ip, sizeof(client_ip));
            printf("[NAA-DISC] Query from %s:%d (len=%zd)\n", client_ip, ntohs(client_addr.sin_port), n);

            /* Exactly ONE single unicast XML reply ending with NULL terminator '\0' (Part 3 item 6) */
            char esc_name[384];
            xml_escape_attr(g_naa.name, esc_name, sizeof(esc_name));
            char reply[1024];
            int reply_len = snprintf(reply, sizeof(reply),
                NAA_XML_DISCOVER,
                esc_name);

            if (reply_len > 0) {
                size_t to_send = (size_t)reply_len;
                if (to_send >= sizeof(reply)) to_send = sizeof(reply) - 1;
                /* Include the trailing '\0' byte in sent packet as required by HQPlayer */
                ssize_t sent = sendto(sock, reply, to_send + 1, 0, (struct sockaddr *)&client_addr, addr_len);
                if (sent > 0) {
                    printf("[NAA-DISC] Sent single discovery XML reply (%zd bytes, NUL-terminated) to %s:%d\n",
                           sent, client_ip, ntohs(client_addr.sin_port));
                } else {
                    perror("[NAA-DISC] sendto failed");
                }
            }
        }
    }

    close(sock);
    return NULL;
}
