/*
 * FiiO SR11 ZenStream — BubbleUPnP / DLNA Anti-Freeze Guard Proxy (dlna_proxy)
 *
 * Listens on 0.0.0.0:49494 and proxies UPnP HTTP/SOAP traffic to mq_player's
 * shifted loopback listener (127.0.0.1:49594, managed by libdlnafix.so).
 *
 * Fixes stock mq_player (dlna_player.c + gmrender-resurrect + libupnp 1.8.8) bugs:
 *  1. Strip SetNextAVTransportURI from /upnp/rendertransportSCPD.xml and return
 *     UPnP Fault 401 (Invalid Action) if invoked anyway — SetNextAVTransportURI
 *     permanently deadlocks mq_player's UPnP transport thread on album switch/stop.
 *  2. Serialize transport state-changing SOAP calls and send synthetic Stop before
 *     SetAVTransportURI — mq_player hangs 6s+ when SetAVTransportURI is called
 *     while PAUSED_PLAYBACK or mid-transition without Stop.
 *  3. Timeout + emergency recovery: if mq_player wedges (>3.5s on Stop/SetURI) in
 *     DLNA mode, restart mq_player cleanly (mq_ui respawns it in ~3-4s) and retry
 *     the user's pending SetAVTransportURI so BubbleUPnP never stays frozen.
 *
 * Build (macOS / Linux with Zig 0.13.0):
 *   zig cc -target mipsel-linux-musl -mcpu=mips32r2 -static -Os -s \
 *       -o dlna_proxy dlna_proxy.c
 */

#define _GNU_SOURCE
#include <arpa/inet.h>
#include <ctype.h>
#include <errno.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define PROXY_PORT          49494
#define BACKEND_PORT_MIN    49594
#define BACKEND_PORT_MAX    49620
#define MAX_HDR_BYTES       16384
#define MAX_BODY_BYTES      524288
#define CTRL_TIMEOUT_MS     3500
#define FAST_TIMEOUT_MS     2500
#define RECOVER_COOLDOWN_S  6

static pthread_mutex_t g_ctrl_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t g_recover_lock = PTHREAD_MUTEX_INITIALIZER;
static time_t g_last_recover = 0;

typedef struct {
    char *buf;
    size_t len;
    size_t cap;
} dynbuf_t;

static int buf_append(dynbuf_t *b, const char *data, size_t n) {
    if (b->len + n + 1 > b->cap) {
        size_t new_cap = b->cap ? b->cap * 2 : 4096;
        while (new_cap < b->len + n + 1) new_cap *= 2;
        if (new_cap > MAX_HDR_BYTES + MAX_BODY_BYTES) return -1;
        char *nb = (char *)realloc(b->buf, new_cap);
        if (!nb) return -1;
        b->buf = nb;
        b->cap = new_cap;
    }
    memcpy(b->buf + b->len, data, n);
    b->len += n;
    b->buf[b->len] = '\0';
    return 0;
}

static void set_sock_timeout(int fd, int ms) {
    struct timeval tv;
    tv.tv_sec = ms / 1000;
    tv.tv_usec = (ms % 1000) * 1000;
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
}

static int write_all(int fd, const char *data, size_t len) {
    size_t off = 0;
    while (off < len) {
        ssize_t w = send(fd, data + off, len - off, MSG_NOSIGNAL);
        if (w < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        off += (size_t)w;
    }
    return 0;
}

static char *find_hdr_ci(const char *hdrs, size_t hdr_len, const char *key) {
    size_t klen = strlen(key);
    const char *p = hdrs;
    const char *end = hdrs + hdr_len;
    while (p < end) {
        const char *nl = memchr(p, '\n', (size_t)(end - p));
        size_t llen = nl ? (size_t)(nl - p) : (size_t)(end - p);
        if (llen > klen + 1 && strncasecmp(p, key, klen) == 0 && p[klen] == ':') {
            return (char *)(p + klen + 1);
        }
        if (!nl) break;
        p = nl + 1;
    }
    return NULL;
}

static long parse_content_length(const char *hdrs, size_t hdr_len) {
    const char *v = find_hdr_ci(hdrs, hdr_len, "Content-Length");
    if (!v) return -1;
    while (*v == ' ' || *v == '\t') v++;
    if (!isdigit((unsigned char)*v)) return -1;
    return strtol(v, NULL, 10);
}

static int read_http_message(int fd, dynbuf_t *out, int is_request, size_t *hdr_end_out) {
    out->buf = NULL;
    out->len = 0;
    out->cap = 0;

    char tmp[4096];
    char *sep = NULL;
    while (!sep) {
        ssize_t r = recv(fd, tmp, sizeof(tmp), 0);
        if (r <= 0) {
            if (r < 0 && errno == EINTR) continue;
            return -1;
        }
        if (buf_append(out, tmp, (size_t)r) < 0) return -1;
        sep = strstr(out->buf, "\r\n\r\n");
        if (!sep && out->len > MAX_HDR_BYTES) return -1;
    }

    size_t hdr_end = (size_t)(sep - out->buf) + 4;
    if (hdr_end_out) *hdr_end_out = hdr_end;

    if (is_request) {
        const char *exp_hdr = find_hdr_ci(out->buf, hdr_end, "Expect");
        if (exp_hdr) {
            const char *eol = strstr(exp_hdr, "\r\n");
            size_t elen = eol ? (size_t)(eol - exp_hdr) : 0;
            for (size_t i = 0; i + 12 <= elen; i++) {
                if (strncasecmp(exp_hdr + i, "100-continue", 12) == 0) {
                    write_all(fd, "HTTP/1.1 100 Continue\r\n\r\n", 25);
                    break;
                }
            }
        }
    }

    long cl = parse_content_length(out->buf, hdr_end);
    if (cl > MAX_BODY_BYTES) return -1;

    if (cl >= 0) {
        size_t need = hdr_end + (size_t)cl;
        while (out->len < need) {
            ssize_t r = recv(fd, tmp, sizeof(tmp), 0);
            if (r <= 0) {
                if (r < 0 && errno == EINTR) continue;
                return -1;
            }
            if (buf_append(out, tmp, (size_t)r) < 0) return -1;
        }
        return 0;
    }

    /* No Content-Length: for requests that's empty body; for responses read until EOF */
    if (!is_request) {
        const char *te = find_hdr_ci(out->buf, hdr_end, "Transfer-Encoding");
        int is_chunked = (te && strcasestr(te, "chunked"));
        (void)is_chunked;
        for (;;) {
            ssize_t r = recv(fd, tmp, sizeof(tmp), 0);
            if (r == 0) break;
            if (r < 0) {
                if (errno == EINTR) continue;
                if (is_chunked && out->len > hdr_end) break;
                return -1;
            }
            if (buf_append(out, tmp, (size_t)r) < 0) return -1;
            if (is_chunked &&
                ((out->len >= hdr_end + 5 &&
                  memcmp(out->buf + hdr_end, "0\r\n\r\n", 5) == 0) ||
                 (out->len >= hdr_end + 7 &&
                  strstr(out->buf + hdr_end, "\r\n0\r\n\r\n") != NULL))) {
                break;
            }
        }
    }
    return 0;
}

static int connect_backend(int timeout_ms) {
    for (int port = BACKEND_PORT_MIN; port <= BACKEND_PORT_MAX; port++) {
        int fd = socket(AF_INET, SOCK_STREAM, 0);
        if (fd < 0) return -1;
        set_sock_timeout(fd, timeout_ms);
        struct sockaddr_in sa;
        memset(&sa, 0, sizeof(sa));
        sa.sin_family = AF_INET;
        sa.sin_port = htons((uint16_t)port);
        sa.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        if (connect(fd, (struct sockaddr *)&sa, sizeof(sa)) == 0) {
            return fd;
        }
        close(fd);
    }
    return -1;
}

static int is_dlna_mode(void) {
    FILE *f = fopen("/usr/data/fiio/audio_mode", "r");
    if (!f) return 0;
    char mode[32] = {0};
    if (!fgets(mode, sizeof(mode), f)) {
        fclose(f);
        return 0;
    }
    fclose(f);
    return strncmp(mode, "dlna", 4) == 0;
}

static int recover_mq_player(void) {
    pthread_mutex_lock(&g_recover_lock);
    time_t now = time(NULL);
    if (now - g_last_recover >= RECOVER_COOLDOWN_S && is_dlna_mode()) {
        g_last_recover = now;
        unsetenv("LD_PRELOAD");
        system("killall -9 mq_player >/dev/null 2>&1 || true");
    }
    /* Wait up to 8s for mq_ui watchdog to respawn mq_player + bind 49594 */
    int ready = 0;
    for (int i = 0; i < 32; i++) {
        usleep(250000);
        int fd = connect_backend(500);
        if (fd >= 0) {
            close(fd);
            ready = 1;
            break;
        }
    }
    pthread_mutex_unlock(&g_recover_lock);
    return ready;
}

/* Forward HTTP request to backend enforcing Connection: close so backend never stalls */
static int forward_request_raw(const char *req_buf, size_t req_len, size_t req_hdr_end,
                               int timeout_ms, dynbuf_t *resp_out, size_t *resp_hdr_end) {
    int bfd = connect_backend(timeout_ms);
    if (bfd < 0) return -1;

    /* Rewrite Connection: keep-alive -> Connection: close in headers */
    dynbuf_t mod = {0};
    if (buf_append(&mod, req_buf, req_hdr_end - 2) < 0) { /* keep final \r\n to append hdr */
        close(bfd);
        return -1;
    }
    char *conn = find_hdr_ci(mod.buf, mod.len, "Connection");
    if (conn) {
        char *eol = strstr(conn, "\r\n");
        if (eol && (size_t)(eol - conn) >= 6) {
            memcpy(conn, " close", 6);
            for (char *q = conn + 6; q < eol; q++) *q = ' ';
        }
    } else {
        buf_append(&mod, "Connection: close\r\n", 19);
    }
    buf_append(&mod, "\r\n", 2);
    if (req_len > req_hdr_end) {
        if (buf_append(&mod, req_buf + req_hdr_end, req_len - req_hdr_end) < 0) {
            free(mod.buf);
            close(bfd);
            return -1;
        }
    }

    int rc = write_all(bfd, mod.buf, mod.len);
    free(mod.buf);
    if (rc < 0) {
        close(bfd);
        return -1;
    }

    rc = read_http_message(bfd, resp_out, 0, resp_hdr_end);
    close(bfd);
    if (rc < 0) {
        free(resp_out->buf);
        resp_out->buf = NULL;
        resp_out->len = 0;
        return -1;
    }
    return 0;
}

static int send_synthetic_soap(const char *host_hdr, const char *action, const char *inner, int timeout_ms) {
    char body[1024];
    int blen = snprintf(body, sizeof(body),
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>"
        "<s:Envelope xmlns:s=\"http://schemas.xmlsoap.org/soap/envelope/\" "
        "s:encodingStyle=\"http://schemas.xmlsoap.org/soap/encoding/\">"
        "<s:Body><u:%s xmlns:u=\"urn:schemas-upnp-org:service:AVTransport:1\">%s</u:%s>"
        "</s:Body></s:Envelope>",
        action, inner, action);
    char req[1536];
    int rlen = snprintf(req, sizeof(req),
        "POST /upnp/control/rendertransport1 HTTP/1.1\r\n"
        "Host: %s\r\n"
        "Content-Type: text/xml; charset=\"utf-8\"\r\n"
        "SOAPAction: \"urn:schemas-upnp-org:service:AVTransport:1#%s\"\r\n"
        "Content-Length: %d\r\n"
        "Connection: close\r\n\r\n%s",
        host_hdr, action, blen, body);

    dynbuf_t resp = {0};
    size_t hdr_end = 0;
    size_t body_off = (size_t)(strstr(req, "\r\n\r\n") - req) + 4;
    int rc = forward_request_raw(req, (size_t)rlen, body_off, timeout_ms, &resp, &hdr_end);
    int ok = (rc == 0 && resp.buf && strncmp(resp.buf, "HTTP/1.", 7) == 0 && strstr(resp.buf, " 200 "));
    free(resp.buf);
    return ok ? 0 : -1;
}

static void send_http_reply(int cfd, const char *status, const char *ctype, const char *body, size_t blen) {
    char hdr[512];
    int hlen = snprintf(hdr, sizeof(hdr),
        "HTTP/1.1 %s\r\n"
        "Content-Type: %s\r\n"
        "Content-Length: %zu\r\n"
        "Connection: close\r\n"
        "EXT:\r\n\r\n",
        status, ctype, blen);
    write_all(cfd, hdr, (size_t)hlen);
    if (blen > 0) write_all(cfd, body, blen);
}

static void send_soap_fault_401(int cfd) {
    static const char fault[] =
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>"
        "<s:Envelope xmlns:s=\"http://schemas.xmlsoap.org/soap/envelope/\" "
        "s:encodingStyle=\"http://schemas.xmlsoap.org/soap/encoding/\">"
        "<s:Body><s:Fault><faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring>"
        "<detail><UPnPError xmlns=\"urn:schemas-upnp-org:control-1-0\">"
        "<errorCode>401</errorCode><errorDescription>Invalid Action</errorDescription>"
        "</UPnPError></detail></s:Fault></s:Body></s:Envelope>";
    send_http_reply(cfd, "500 Internal Server Error", "text/xml; charset=\"utf-8\"", fault, sizeof(fault) - 1);
}

static void send_soap_ok(int cfd, const char *action) {
    char body[512];
    int blen = snprintf(body, sizeof(body),
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>"
        "<s:Envelope xmlns:s=\"http://schemas.xmlsoap.org/soap/envelope/\" "
        "s:encodingStyle=\"http://schemas.xmlsoap.org/soap/encoding/\">"
        "<s:Body><u:%sResponse xmlns:u=\"urn:schemas-upnp-org:service:AVTransport:1\"></u:%sResponse>"
        "</s:Body></s:Envelope>",
        action, action);
    send_http_reply(cfd, "200 OK", "text/xml; charset=\"utf-8\"", body, (size_t)blen);
}

/* Remove <action>...SetNextAVTransportURI...</action> from rendertransportSCPD.xml */
static void rewrite_and_send_scpd(int cfd, dynbuf_t *resp, size_t hdr_end) {
    const char *body = resp->buf + hdr_end;
    size_t blen = resp->len - hdr_end;
    const char *marker = strstr(body, "SetNextAVTransportURI");
    if (!marker) {
        write_all(cfd, resp->buf, resp->len);
        return;
    }
    const char *act_start = NULL;
    const char *scan = body;
    while ((scan = strstr(scan, "<action>")) != NULL && scan < marker) {
        act_start = scan;
        scan += 8;
    }
    const char *act_end = strstr(marker, "</action>");
    if (!act_start || !act_end) {
        write_all(cfd, resp->buf, resp->len);
        return;
    }
    act_end += 9;
    while (*act_end == '\r' || *act_end == '\n') act_end++;

    size_t prefix = (size_t)(act_start - body);
    size_t suffix = blen - (size_t)(act_end - body);
    size_t new_blen = prefix + suffix;
    char *new_body = (char *)malloc(new_blen + 1);
    if (!new_body) {
        write_all(cfd, resp->buf, resp->len);
        return;
    }
    memcpy(new_body, body, prefix);
    memcpy(new_body + prefix, act_end, suffix);
    new_body[new_blen] = '\0';

    send_http_reply(cfd, "200 OK", "text/xml; charset=\"utf-8\"", new_body, new_blen);
    free(new_body);
}

static void extract_host(const char *hdrs, size_t hdr_end, char *out, size_t outsz) {
    const char *h = find_hdr_ci(hdrs, hdr_end, "Host");
    if (!h) {
        snprintf(out, outsz, "127.0.0.1:49494");
        return;
    }
    while (*h == ' ' || *h == '\t') h++;
    size_t i = 0;
    while (h[i] && h[i] != '\r' && h[i] != '\n' && i + 1 < outsz) {
        out[i] = h[i];
        i++;
    }
    out[i] = '\0';
}

static void extract_soap_action(const char *hdrs, size_t hdr_end, const char *body, char *out, size_t outsz) {
    out[0] = '\0';
    const char *sa = find_hdr_ci(hdrs, hdr_end, "SOAPAction");
    if (sa) {
        const char *hash = memchr(sa, '#', (size_t)(hdrs + hdr_end - sa));
        const char *eol = strstr(sa, "\r\n");
        if (hash && (!eol || hash < eol)) {
            hash++;
            size_t i = 0;
            while (hash[i] && hash[i] != '"' && hash[i] != '\r' && hash[i] != '\n' && i + 1 < outsz) {
                out[i] = hash[i];
                i++;
            }
            out[i] = '\0';
            return;
        }
    }
    if (body) {
        const char *p = strstr(body, "<u:");
        if (p) {
            p += 3;
            size_t i = 0;
            while (p[i] && (isalnum((unsigned char)p[i]) || p[i] == '_') && i + 1 < outsz) {
                out[i] = p[i];
                i++;
            }
            out[i] = '\0';
        }
    }
}

static void *client_thread(void *arg) {
    int cfd = (int)(intptr_t)arg;
    set_sock_timeout(cfd, 5000);
    int nodelay = 1;
    setsockopt(cfd, IPPROTO_TCP, TCP_NODELAY, &nodelay, sizeof(nodelay));

    dynbuf_t req = {0};
    size_t hdr_end = 0;
    if (read_http_message(cfd, &req, 1, &hdr_end) < 0) {
        free(req.buf);
        close(cfd);
        return NULL;
    }

    /* Extract method and path from first line */
    char method[16] = {0}, path[256] = {0};
    sscanf(req.buf, "%15s %255s", method, path);
    const char *body = (req.len > hdr_end) ? (req.buf + hdr_end) : "";

    /* Force Connection: close on client response headers if we forward directly */
    if (strcmp(path, "/upnp/rendertransportSCPD.xml") == 0) {
        dynbuf_t resp = {0};
        size_t rhdr_end = 0;
        if (forward_request_raw(req.buf, req.len, hdr_end, FAST_TIMEOUT_MS, &resp, &rhdr_end) == 0) {
            rewrite_and_send_scpd(cfd, &resp, rhdr_end);
            free(resp.buf);
        } else {
            send_http_reply(cfd, "503 Service Unavailable", "text/plain", "DLNA unavailable\n", 17);
        }
        free(req.buf);
        close(cfd);
        return NULL;
    }

    if (strcmp(path, "/upnp/control/rendertransport1") == 0 && strcmp(method, "POST") == 0) {
        char soap_act[64];
        char host_hdr[96];
        extract_soap_action(req.buf, hdr_end, body, soap_act, sizeof(soap_act));
        extract_host(req.buf, hdr_end, host_hdr, sizeof(host_hdr));

        if (strcmp(soap_act, "SetNextAVTransportURI") == 0) {
            send_soap_fault_401(cfd);
            free(req.buf);
            close(cfd);
            return NULL;
        }

        if (strcmp(soap_act, "SetAVTransportURI") == 0) {
            pthread_mutex_lock(&g_ctrl_lock);
            int need_recover = 0;
            if (send_synthetic_soap(host_hdr, "Stop", "<InstanceID>0</InstanceID>", CTRL_TIMEOUT_MS) < 0) {
                need_recover = 1;
            }
            if (need_recover) {
                recover_mq_player();
            }

            dynbuf_t resp = {0};
            size_t rhdr_end = 0;
            int rc = forward_request_raw(req.buf, req.len, hdr_end, 5000, &resp, &rhdr_end);
            if (rc < 0) {
                if (recover_mq_player()) {
                    rc = forward_request_raw(req.buf, req.len, hdr_end, 5000, &resp, &rhdr_end);
                }
            }
            pthread_mutex_unlock(&g_ctrl_lock);

            if (rc == 0) {
                write_all(cfd, resp.buf, resp.len);
                free(resp.buf);
            } else {
                send_http_reply(cfd, "503 Service Unavailable", "text/plain", "Backend timeout\n", 16);
            }
            free(req.buf);
            close(cfd);
            return NULL;
        }

        if (strcmp(soap_act, "Play") == 0 || strcmp(soap_act, "Pause") == 0 ||
            strcmp(soap_act, "Stop") == 0 || strcmp(soap_act, "Seek") == 0) {
            pthread_mutex_lock(&g_ctrl_lock);
            dynbuf_t resp = {0};
            size_t rhdr_end = 0;
            int rc = forward_request_raw(req.buf, req.len, hdr_end, CTRL_TIMEOUT_MS, &resp, &rhdr_end);
            if (rc < 0 && strcmp(soap_act, "Stop") == 0) {
                recover_mq_player();
                pthread_mutex_unlock(&g_ctrl_lock);
                send_soap_ok(cfd, "Stop");
                free(req.buf);
                close(cfd);
                return NULL;
            }
            pthread_mutex_unlock(&g_ctrl_lock);

            if (rc == 0) {
                write_all(cfd, resp.buf, resp.len);
                free(resp.buf);
            } else {
                send_http_reply(cfd, "503 Service Unavailable", "text/plain", "Backend timeout\n", 16);
            }
            free(req.buf);
            close(cfd);
            return NULL;
        }
    }

    /* All read-only polling, RenderingControl, ConnectionManager, description.xml, GENA SUBSCRIBE */
    dynbuf_t resp = {0};
    size_t rhdr_end = 0;
    if (forward_request_raw(req.buf, req.len, hdr_end, FAST_TIMEOUT_MS, &resp, &rhdr_end) == 0) {
        write_all(cfd, resp.buf, resp.len);
        free(resp.buf);
    } else {
        send_http_reply(cfd, "503 Service Unavailable", "text/plain", "DLNA unavailable\n", 17);
    }
    free(req.buf);
    close(cfd);
    return NULL;
}

int main(void) {
    signal(SIGPIPE, SIG_IGN);
    setsid();
    for (int f = 3; f < 256; f++) close(f);

    int lfd = socket(AF_INET, SOCK_STREAM, 0);
    if (lfd < 0) return 1;
    int one = 1;
    setsockopt(lfd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));

    struct sockaddr_in sa;
    memset(&sa, 0, sizeof(sa));
    sa.sin_family = AF_INET;
    sa.sin_port = htons(PROXY_PORT);
    sa.sin_addr.s_addr = htonl(INADDR_ANY);

    int bound = 0;
    for (int i = 0; i < 20; i++) {
        if (bind(lfd, (struct sockaddr *)&sa, sizeof(sa)) == 0) {
            bound = 1;
            break;
        }
        usleep(200000);
    }
    if (!bound) {
        close(lfd);
        return 1;
    }
    if (listen(lfd, 64) < 0) {
        close(lfd);
        return 1;
    }

    for (;;) {
        int cfd = accept(lfd, NULL, NULL);
        if (cfd < 0) {
            if (errno == EINTR) continue;
            usleep(50000);
            continue;
        }
        pthread_t tid;
        pthread_attr_t attr;
        pthread_attr_init(&attr);
        pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
        pthread_attr_setstacksize(&attr, 128 * 1024);
        if (pthread_create(&tid, &attr, client_thread, (void *)(intptr_t)cfd) != 0) {
            close(cfd);
        }
        pthread_attr_destroy(&attr);
    }
    return 0;
}
