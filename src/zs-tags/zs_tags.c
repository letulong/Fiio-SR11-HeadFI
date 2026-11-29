/* =============================================================================
 * zs_tags — native audio tag reader for FiiO SR11 (Ingenic X2000, MIPS32r2)
 * =============================================================================
 * The device firmware ships no python, so mutagen-style tag indexing was
 * impossible. This tool reads real metadata straight from the files:
 *
 *   FLAC  : VORBIS_COMMENT block (ARTIST / ALBUM / TITLE / TRACKNUMBER)
 *   MP3   : ID3v2.3 / v2.4 text frames (TPE1 / TALB / TIT2 / TRCK)
 *   DSF   : trailing ID3v2 chunk (same frame parser)
 *
 * Output (single line, '|' separated — '|' inside tags becomes '/'):
 *   TITLE|ALBUM|ARTIST|TRACK|RATE|BITS|DUR
 * Missing fields are empty (0 for numeric fields). Exit 0 always (missing tags are not an error).
 *
 * Build (cross): zig cc -target mipsel-linux-musl -mcpu=mips32r2 -Os -static -s -o zs_tags zs_tags.c
 * Build (host) : cc -O2 -o zs_tags zs_tags.c
 * ============================================================================= */
#define _FILE_OFFSET_BITS 64
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <strings.h>

#define MAX_FIELD 512
#define MAX_TAG_ALLOC (8U * 1024U * 1024U) /* Cap heap tag allocation for 64 MB RAM target */

static char g_title[MAX_FIELD], g_album[MAX_FIELD], g_artist[MAX_FIELD], g_track[16];
static long long g_rate, g_bits, g_dur; /* real STREAMINFO / fmt / frame values */
static long long g_after_id3;           /* file offset after a leading ID3v2 tag */

static void set_field(char *dst, size_t dst_size, const char *src, size_t n) {
    size_t i, o = 0;
    if (!dst || dst_size == 0) return;
    size_t max_out = dst_size - 1;
    for (i = 0; i < n && o < max_out; i++) {
        unsigned char c = (unsigned char)src[i];
        if (c == '|') c = '/';           /* keep the output line parseable */
        if (c < 0x20 && c != '\t') continue; /* strip control chars */
        dst[o++] = (char)c;
    }
    /* Avoid splitting a multi-byte UTF-8 sequence when truncated at dst_size - 1 */
    if (i < n && o > 0 && o == max_out && (((unsigned char)dst[o - 1] & 0xC0U) == 0x80U || ((unsigned char)dst[o - 1] >= 0xC0U))) {
        size_t back = o;
        while (back > 0 && ((unsigned char)dst[back - 1] & 0xC0U) == 0x80U) back--;
        if (back > 0 && ((unsigned char)dst[back - 1] >= 0xC0U)) o = back - 1;
    }
    dst[o] = 0;
}

/* ------------------------- ID3v2 text frame decoding ---------------------- */

/* Convert an ID3 text payload (after the 1-byte encoding id) to UTF-8 in place */
static void id3_text_to_utf8(const char *src, size_t n, char *out, size_t outn) {
    size_t o = 0;
    if (outn == 0) return;
    if (n == 0) { out[0] = 0; return; }
    unsigned char enc = (unsigned char)src[0];
    const unsigned char *p = (const unsigned char *)src + 1;
    size_t len = n - 1;

    if (enc == 3) {                       /* UTF-8 */
        size_t cp = len < outn - 1 ? len : outn - 1;
        memcpy(out, p, cp); out[cp] = 0; return;
    }
    if (enc == 0) {                       /* Latin-1 -> UTF-8 */
        for (size_t i = 0; i < len && o + 2 < outn; i++) {
            unsigned char c = p[i];
            if (c < 0x80) out[o++] = (char)c;
            else { out[o++] = (char)(0xC2 + (c >= 0xC0)); out[o++] = (char)((c & 0x3F) | 0x80); }
        }
        out[o] = 0; return;
    }
    if (enc == 1 || enc == 2) {           /* UTF-16 with BOM (1) / BE (2) */
        int be = (enc == 2);
        size_t i = 0;
        if (len >= 2 && p[0] == 0xFF && p[1] == 0xFE) { be = 0; i = 2; }
        else if (len >= 2 && p[0] == 0xFE && p[1] == 0xFF) { be = 1; i = 2; }
        for (; i + 1 < len && o + 4 < outn; i += 2) {
            unsigned int u = be ? (((unsigned int)p[i] << 8) | p[i + 1])
                                : (((unsigned int)p[i + 1] << 8) | p[i]);
            if (u >= 0xD800 && u <= 0xDBFF) {  /* high surrogate */
                if (i + 3 < len) {
                    unsigned int lo = be ? (((unsigned int)p[i + 2] << 8) | p[i + 3])
                                         : (((unsigned int)p[i + 3] << 8) | p[i + 2]);
                    if (lo >= 0xDC00 && lo <= 0xDFFF) {
                        unsigned int cp2 = 0x10000U + ((u - 0xD800U) << 10) + (lo - 0xDC00U);
                        if (cp2 <= 0x10FFFFU && o + 4 < outn) {
                            out[o++] = (char)(0xF0U | (cp2 >> 18));
                            out[o++] = (char)(0x80U | ((cp2 >> 12) & 0x3FU));
                            out[o++] = (char)(0x80U | ((cp2 >> 6) & 0x3FU));
                            out[o++] = (char)(0x80U | (cp2 & 0x3FU));
                        }
                        i += 2; continue;
                    }
                }
                u = 0xFFFD; /* unpaired surrogate -> replacement char */
            } else if (u >= 0xDC00 && u <= 0xDFFF) {
                u = 0xFFFD;
            }
            if (u < 0x80) out[o++] = (char)u;
            else if (u < 0x800) { out[o++] = (char)(0xC0U | (u >> 6)); out[o++] = (char)(0x80U | (u & 0x3FU)); }
            else { out[o++] = (char)(0xE0U | (u >> 12)); out[o++] = (char)(0x80U | ((u >> 6) & 0x3FU)); out[o++] = (char)(0x80U | (u & 0x3FU)); }
        }
        out[o] = 0; return;
    }
    out[0] = 0;
}

static void apply_frame(const char *id, const char *payload, size_t n) {
    char buf[MAX_FIELD * 2];
    if (n < 1) return;
    id3_text_to_utf8(payload, n, buf, sizeof buf);
    /* N11: ID3v2.2 uses 3-char frame ids (TT2/TP1/TAL/TRK) — map them onto
     * the 4-char names so v2.2 files produce title/artist/album/track too. */
    if (!strcmp(id, "TT2")) id = "TIT2";
    else if (!strcmp(id, "TP1")) id = "TPE1";
    else if (!strcmp(id, "TAL")) id = "TALB";
    else if (!strcmp(id, "TRK")) id = "TRCK";
    if (!strcmp(id, "TIT2")) set_field(g_title, sizeof(g_title), buf, strlen(buf));
    else if (!strcmp(id, "TALB")) set_field(g_album, sizeof(g_album), buf, strlen(buf));
    else if (!strcmp(id, "TPE1")) set_field(g_artist, sizeof(g_artist), buf, strlen(buf));
    else if (!strcmp(id, "TRCK")) {
        /* N10: parse from the DECODED text — the old code scanned the raw
         * payload INCLUDING the encoding byte, so "5/12" never parsed.
         * N115: every index bounded (the old leading-skip loop was not).
         * Stops naturally at '/' (disc number separator). */
        size_t i = 0, blen = strlen(buf);
        char tmp[8]; size_t t = 0;
        while (i < blen && !(buf[i] >= '0' && buf[i] <= '9')) i++;
        for (; i < blen && buf[i] >= '0' && buf[i] <= '9' && t < 4; i++) tmp[t++] = buf[i];
        tmp[t] = 0; set_field(g_track, sizeof(g_track), tmp, t);
    }
}

static int parse_id3v2(FILE *f) {
    unsigned char hdr[10];
    if (fread(hdr, 1, 10, f) != 10) return 0;
    if (memcmp(hdr, "ID3", 3) != 0) return 0;
    int ver = hdr[3];
    if (ver < 2 || ver > 4) return 0;
    uint32_t size = ((uint32_t)(hdr[6] & 0x7FU) << 21) | ((uint32_t)(hdr[7] & 0x7FU) << 14) |
                    ((uint32_t)(hdr[8] & 0x7FU) << 7) | (uint32_t)(hdr[9] & 0x7FU); /* syncsafe */
    g_after_id3 = 10LL + (long long)size;
    if (size == 0 || size > MAX_TAG_ALLOC) return 0;
    unsigned char *data = malloc(size);
    if (!data) return 0;
    size_t got = fread(data, 1, size, f);
    if (got == 0) { free(data); return 0; }
    uint32_t valid_size = (uint32_t)got;
    uint32_t pos = 0;
    if (hdr[5] & 0x40) { /* extended header */
        if (ver == 4) {
            if (valid_size < 4) { free(data); return 1; }
            uint32_t eh = ((uint32_t)(data[0] & 0x7FU) << 21) | ((uint32_t)(data[1] & 0x7FU) << 14) |
                          ((uint32_t)(data[2] & 0x7FU) << 7) | (uint32_t)(data[3] & 0x7FU);
            if (eh > valid_size - 4U) { free(data); return 1; }
            pos = 4U + eh;
        } else {
            if (valid_size < 4) { free(data); return 1; }
            uint32_t eh = ((uint32_t)data[0] << 24) | ((uint32_t)data[1] << 16) |
                          ((uint32_t)data[2] << 8) | (uint32_t)data[3];
            if (eh > valid_size - 4U || (valid_size - 4U - eh) < 4U) { free(data); return 1; }
            pos = 4U + eh + 4U;
        }
    }
    uint32_t hdr_len = (ver == 2) ? 6U : 10U;
    while (pos <= valid_size && valid_size - pos >= hdr_len) {
        char id[5] = {0};
        if (ver == 2) { memcpy(id, data + pos, 3); id[3] = 0; }
        else { memcpy(id, data + pos, 4); id[4] = 0; }
        if (id[0] == 0) break;
        uint32_t flen;
        if (ver == 4) {
            flen = ((uint32_t)(data[pos + 4] & 0x7FU) << 21) | ((uint32_t)(data[pos + 5] & 0x7FU) << 14) |
                   ((uint32_t)(data[pos + 6] & 0x7FU) << 7) | (uint32_t)(data[pos + 7] & 0x7FU);
        } else if (ver == 3) {
            flen = ((uint32_t)data[pos + 4] << 24) | ((uint32_t)data[pos + 5] << 16) |
                   ((uint32_t)data[pos + 6] << 8) | (uint32_t)data[pos + 7];
        } else {
            flen = ((uint32_t)data[pos + 3] << 16) | ((uint32_t)data[pos + 4] << 8) | (uint32_t)data[pos + 5];
        }
        pos += hdr_len;
        if (flen == 0 || flen > valid_size - pos) break;
        if (id[0] == 'T') apply_frame(id, (const char *)data + pos, flen);
        pos += flen;
    }
    free(data);
    return 1;
}

/* ------------------------------- FLAC ------------------------------------- */

static uint32_t rd_le32(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static int parse_flac(FILE *f) {
    unsigned char magic[4];
    if (fread(magic, 1, 4, f) != 4 || memcmp(magic, "fLaC", 4) != 0) return 0;
    for (;;) {
        unsigned char bh[4];
        if (fread(bh, 1, 4, f) != 4) break;
        int last = bh[0] & 0x80;
        int type = bh[0] & 0x7F;
        uint32_t blen = ((uint32_t)bh[1] << 16) | ((uint32_t)bh[2] << 8) | (uint32_t)bh[3];
        if (type == 0 && blen >= 18) { /* STREAMINFO: rate/bps/total */
            unsigned char si[18];
            if (fread(si, 1, 18, f) == 18) {
                uint64_t u = 0;
                for (int i = 10; i < 18; i++) u = (u << 8) | si[i];
                long long sr = (long long)((u >> 44) & 0xFFFFFULL);
                long long bps = (long long)((u >> 36) & 0x1FULL) + 1LL;
                uint64_t tot = u & 0xFFFFFFFFFULL;
                if (sr > 0) { g_rate = sr; g_bits = bps; if (tot > 0) g_dur = (long long)(tot / (uint64_t)sr); }
            }
            if (fseeko(f, (off_t)(blen - 18U), SEEK_CUR) != 0) break;
        } else if (type == 4) { /* VORBIS_COMMENT */
            if (blen < 8 || blen > MAX_TAG_ALLOC) {
                if (fseeko(f, (off_t)blen, SEEK_CUR) != 0) break;
                if (last) break;
                continue;
            }
            unsigned char *data = malloc(blen);
            if (!data) break;
            if (fread(data, 1, blen, f) != blen) { free(data); break; }
            uint32_t vlen0 = rd_le32(data);
            if (vlen0 <= blen - 8U) {
                uint32_t pos = 4U + vlen0;
                uint32_t count = rd_le32(data + pos); pos += 4U;
                for (uint32_t i = 0; i < count && pos <= blen && blen - pos >= 4U; i++) {
                    uint32_t l = rd_le32(data + pos); pos += 4U;
                    if (l > blen - pos) break; /* N5: wrap-safe */
                    char *kv = (char *)data + pos; pos += l;
                    char *eq = memchr(kv, '=', l);
                    if (!eq) continue;
                    size_t klen = (size_t)(eq - kv), vlen = l - klen - 1;
                    char key[16] = {0};
                    size_t kc = klen < 15 ? klen : 15;
                    memcpy(key, kv, kc);
                    if (!strcasecmp(key, "TITLE")) set_field(g_title, sizeof(g_title), eq + 1, vlen);
                    else if (!strcasecmp(key, "ALBUM")) set_field(g_album, sizeof(g_album), eq + 1, vlen);
                    else if (!strcasecmp(key, "ARTIST")) set_field(g_artist, sizeof(g_artist), eq + 1, vlen);
                    else if (!strcasecmp(key, "TRACKNUMBER")) {
                        size_t j = 0; char tmp[8]; size_t t = 0;
                        const char *v = eq + 1;
                        while (j < vlen && (v[j] == ' ' || v[j] == '0')) j++;
                        for (; j < vlen && v[j] >= '0' && v[j] <= '9' && t < 4; j++) tmp[t++] = v[j];
                        tmp[t] = 0; set_field(g_track, sizeof(g_track), tmp, t);
                    }
                }
            }
            free(data);
        } else {
            if (fseeko(f, (off_t)blen, SEEK_CUR) != 0) break;
        }
        if (last) break;
    }
    return 1;
}

/* -------------------------------- DSF ------------------------------------- */

static int parse_dsf(FILE *f) {
    unsigned char hdr[72];
    if (fread(hdr, 1, 72, f) != 72 || memcmp(hdr, "DSD ", 4) != 0 || memcmp(hdr + 28, "fmt ", 4) != 0) return 0;
    /* Layout proven from real files: fmt 4CC @28; samplingFreq LE u32 @56;
     * bitsPerSample LE u32 @60 (1 or 8 for DSD); sampleCount LE u64 @64. */
    uint32_t freq = (uint32_t)hdr[56] | ((uint32_t)hdr[57] << 8)
                  | ((uint32_t)hdr[58] << 16) | ((uint32_t)hdr[59] << 24);
    uint32_t bits = (uint32_t)hdr[60] | ((uint32_t)hdr[61] << 8)
                  | ((uint32_t)hdr[62] << 16) | ((uint32_t)hdr[63] << 24);
    g_bits = (long long)bits;
    uint64_t cnt = 0;
    for (int i = 71; i >= 64; i--) cnt = (cnt << 8) | hdr[i];
    if (freq > 0) { g_rate = (long long)freq; if (cnt > 0) g_dur = (long long)(cnt / freq); }
    uint64_t meta_off = 0;
    for (int i = 19; i >= 12; i--) meta_off = (meta_off << 8) | hdr[i]; /* ID3 ptr at 12..19 */
    if (meta_off == 0 || meta_off > (uint64_t)INT64_MAX) return 1; /* no ID3 chunk */
    if (fseeko(f, (off_t)meta_off, SEEK_SET) != 0) return 1;
    parse_id3v2(f);
    return 1;
}

static void mp3_scan(FILE *f) {
    if (fseeko(f, 0, SEEK_END) != 0) return;
    off_t fsz = ftello(f);
    if (fsz <= 0) return;
    off_t start = (g_after_id3 > 0 && (off_t)g_after_id3 < fsz) ? (off_t)g_after_id3 : 0;
    if (fseeko(f, start, SEEK_SET) != 0) return;

    static const int br_v1[16]={0,32,40,48,56,64,80,96,112,128,160,192,224,256,320,0};
    static const int br_v2[16]={0,8,16,24,32,40,48,56,64,80,96,112,128,144,160,0};
    static const long long sr_v1[4]={44100,48000,32000,0}, sr_v2[4]={22050,24000,16000,0}, sr_v25[4]={11025,12000,8000,0};

    unsigned char buf[4096];
    size_t carry = 0;
    off_t buf_off = start;
    for (;;) {
        size_t n = fread(buf + carry, 1, sizeof(buf) - carry, f);
        size_t total = carry + n;
        if (total < 4) break;
        for (size_t i = 0; i + 4 <= total; i++) {
            const unsigned char *b4 = buf + i;
            if (b4[0] == 0xFF && (b4[1] & 0xE0) == 0xE0) {
                int ver = (b4[1] >> 3) & 3, layer = (b4[1] >> 1) & 3;
                if (layer == 1) { /* Layer III */
                    int bri = (b4[2] >> 4) & 15, sri = (b4[2] >> 2) & 3;
                    int br_kbps = 0;
                    long long sr = 0;
                    if (ver == 3) { br_kbps = br_v1[bri]; sr = sr_v1[sri]; }
                    else if (ver == 2) { br_kbps = br_v2[bri]; sr = sr_v2[sri]; }
                    else if (ver == 0) { br_kbps = br_v2[bri]; sr = sr_v25[sri]; }
                    if (br_kbps > 0 && sr > 0) {
                        off_t pos = buf_off + (off_t)i;
                        g_rate = sr;
                        if (fsz > pos) {
                            uint64_t rem = (uint64_t)(fsz - pos);
                            g_dur = (long long)((rem * 8ULL) / ((uint64_t)br_kbps * 1000ULL));
                        }
                        return;
                    }
                }
            }
        }
        if (n == 0) break;
        carry = 3;
        memmove(buf, buf + total - 3, 3);
        buf_off += (off_t)(total - 3);
    }
}

int main(int argc, char **argv) {
    if (argc < 2) { printf("||||||\n"); return 0; }
    FILE *f = fopen(argv[1], "rb");
    if (!f) { printf("||||||\n"); return 0; }

    unsigned char head[12];
    size_t got = fread(head, 1, 12, f);
    rewind(f);
    if (got >= 4 && !memcmp(head, "fLaC", 4)) parse_flac(f);
    else if (got >= 4 && !memcmp(head, "DSD ", 4)) parse_dsf(f);
    else if (got >= 3 && !memcmp(head, "ID3", 3)) { parse_id3v2(f); mp3_scan(f); }
    else mp3_scan(f);
    fclose(f);
    printf("%s|%s|%s|%s|%lld|%lld|%lld\n", g_title, g_album, g_artist, g_track, g_rate, g_bits, g_dur);
    return 0;
}
