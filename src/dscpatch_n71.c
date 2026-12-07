
#define _POSIX_C_SOURCE 200809L
#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#else
#include <openssl/sha.h>
#define CC_SHA256(data, len, md) SHA256((const unsigned char *)(data), (size_t)(len), (unsigned char *)(md))
typedef unsigned int CC_LONG;
#endif
#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define N(a) (sizeof(a) / sizeof((a)[0]))

typedef struct {
    uint32_t v, m;
} Word;

typedef struct {
    uint64_t va, size, off;
    uint32_t prot;
} Mapping;

typedef struct {
    size_t header, header_end;
    uint64_t va, text_end;
    size_t code, code_size;
} Image;

typedef struct {
    size_t at;
    uint32_t word;
} Edit;

typedef struct {
    size_t cd, hash;
    uint32_t slots, limit, page;
} Directory;

static unsigned char *b;
static size_t length;
static Mapping maps[64];
static size_t nm;
static Edit edits[64];
static size_t ne;
static Directory dirs[8];
static size_t nd;

static void die(const char *s) {
    fprintf(stderr, "dscpatch_n71: %s\n", s);
    exit(1);
}

static int fits(uint64_t o, uint64_t n) {
    return o <= length && n <= length - o;
}

static uint32_t u32(size_t p) {
    if (!fits(p, 4)) die("truncated field");
    return (uint32_t)b[p] | ((uint32_t)b[p + 1] << 8) | ((uint32_t)b[p + 2] << 16) | ((uint32_t)b[p + 3] << 24);
}

static uint64_t u64(size_t p) {
    return u32(p) | ((uint64_t)u32(p + 4) << 32);
}

static uint32_t be32(size_t p) {
    uint32_t w = u32(p);
    return (w >> 24) | ((w >> 8) & 0xff00u) | ((w << 8) & 0xff0000u) | (w << 24);
}

static void put32(size_t p, uint32_t w) {
    if (!fits(p, 4)) die("patch outside input");
    for (unsigned i = 0; i < 4; i++) b[p + i] = (unsigned char)(w >> (i * 8));
}

static uint64_t va_of(size_t o) {
    for (size_t i = 0; i < nm; i++) {
        if (o >= maps[i].off && o - maps[i].off < maps[i].size) return maps[i].va + o - maps[i].off;
    }
    die("unmapped file offset");
    return 0;
}

static size_t offset_of(uint64_t a, size_t n) {
    for (size_t i = 0; i < nm; i++) {
        if (a >= maps[i].va && a - maps[i].va <= maps[i].size && n <= maps[i].size - (a - maps[i].va)) {
            return (size_t)(maps[i].off + a - maps[i].va);
        }
    }
    die("VM target not in input subcache");
    return 0;
}

static int mapped_exec(size_t o, size_t n) {
    for (size_t i = 0; i < nm; i++) {
        if ((maps[i].prot & 4) && o >= maps[i].off && o - maps[i].off <= maps[i].size && n <= maps[i].size - (o - maps[i].off)) {
            return 1;
        }
    }
    return 0;
}

static int image_at(size_t h, const char *want, Image *out) {
    if (!fits(h, 32) || u32(h) != 0xfeedfacf || u32(h + 4) != 0x0100000c || u32(h + 12) != 6) return 0;
    uint32_t count = u32(h + 16), bytes = u32(h + 20);
    if (count > 256 || !fits(h + 32, bytes) || !mapped_exec(h, 32 + bytes)) return 0;
    size_t p = h + 32, end = p + bytes;
    int id = 0;
    Image im = {h, end, va_of(h), 0, 0, 0};
    for (uint32_t i = 0; i < count; i++) {
        if (p > end || end - p < 8) return 0;
        uint32_t cmd = u32(p), sz = u32(p + 4);
        if (sz < 8 || (sz & 7) || sz > end - p) return 0;
        if (cmd == 0xd) {
            if (sz < 24) return 0;
            uint32_t s = u32(p + 8);
            if (s < 24 || s >= sz || !memchr(b + p + s, 0, sz - s)) return 0;
            if (!strcmp((char *)b + p + s, want)) id++;
        }
        if (cmd == 25) {
            if (sz < 72 || u32(p + 64) > (sz - 72) / 80) return 0;
            if (!strncmp((char *)b + p + 8, "__TEXT", 16)) {
                uint64_t v = u64(p + 24), sz_seg = u64(p + 48);
                if (v != im.va || sz_seg > UINT64_MAX - v) return 0;
                im.text_end = v + sz_seg;
                for (uint32_t j = 0; j < u32(p + 64); j++) {
                    size_t q = p + 72 + (size_t)j * 80;
                    uint64_t a = u64(q + 32), n = u64(q + 40);
                    if (a < v || a - v > sz_seg || n > sz_seg - (a - v)) return 0;
                    if (!strncmp((char *)b + q, "__text", 16)) {
                        if (im.code_size) return 0;
                        im.code = offset_of(a, (size_t)n);
                        im.code_size = (size_t)n;
                    }
                }
            }
        }
        p += sz;
    }
    if (p != end || id != 1 || !im.code_size || !mapped_exec(im.code, im.code_size)) return 0;
    *out = im;
    return 1;
}

static int find_image(const char *name, Image *out) {
    size_t hits = 0;
    for (size_t i = 0; i < nm; i++) {
        if (maps[i].prot & 4) {
            size_t begin = (size_t)maps[i].off, end = begin + (size_t)maps[i].size;
            for (size_t p = (begin + 3) & ~(size_t)3; p + 32 <= end; p += 4) {
                if (u32(p) == 0xfeedfacf) {
                    Image im;
                    if (image_at(p, name, &im)) {
                        *out = im;
                        hits++;
                    }
                }
            }
        }
    }
    if (hits > 1) die("ambiguous target image");
    return hits == 1;
}

static size_t match_sig(Image im, const Word *sig, size_t count, const char *name) {
    size_t hits = 0, found = 0;
    if (count > im.code_size / 4) die("code section too small");
    for (size_t p = im.code; p <= im.code + im.code_size - count * 4; p += 4) {
        size_t i = 0;
        for (; i < count; i++) {
            if ((u32(p + i * 4) & sig[i].m) != sig[i].v) break;
        }
        if (i == count) {
            hits++;
            found = p;
        }
    }
    if (hits != 1) {
        fprintf(stderr, "dscpatch_n71: %s: expected 1 signature, found %zu\n", name, hits);
        exit(1);
    }
    return found;
}

static uint64_t page_of(uint32_t w, uint64_t pc) {
    int64_t v = (((w >> 5) & 0x7ffff) << 2) | ((w >> 29) & 3);
    if (v & (1 << 20)) v -= 1 << 21;
    return (pc & ~UINT64_C(4095)) + (uint64_t)(v * 4096);
}

static uint64_t target_of(uint32_t w, uint64_t pc) {
    int64_t v = w & 0x3ffffff;
    if (v & (1 << 25)) v -= 1 << 26;
    return pc + (uint64_t)(v * 4);
}

static uint32_t branch_ins(uint64_t from, uint64_t to, int cond) {
    int64_t d = (int64_t)to - (int64_t)from;
    unsigned bits = cond < 0 ? 26 : 19;
    if (d % 4 || d / 4 < -(INT64_C(1) << (bits - 1)) || d / 4 >= (INT64_C(1) << (bits - 1))) die("branch out of range");
    uint32_t v = (uint32_t)(d / 4) & ((1u << bits) - 1);
    return cond < 0 ? (0x14000000u | v) : (0x54000000u | (v << 5) | (unsigned)cond);
}

static void add_edit(size_t at, uint32_t word) {
    if (ne == N(edits) || !mapped_exec(at, 4)) die("invalid code edit");
    for (size_t i = 0; i < ne; i++) {
        if (edits[i].at == at) die("overlapping edit");
    }
    edits[ne++] = (Edit){at, word};
}

static const Word radio_sig[] = {
    {0xf94001cbu, 0xffffffffu}, {0xf85983acu, 0xffffffffu}, {0xeb0c017fu, 0xffffffffu}, {0x54000001u, 0xff00001fu},
    {0x7100153fu, 0xffffffffu}, {0x54000000u, 0xff00001fu}, {0x7100155fu, 0xffffffffu}, {0x54000000u, 0xff00001fu},
    {0x6b09015fu, 0xffffffffu}, {0x54000000u, 0xff00001fu}, {0x3400000au, 0xff00001fu}, {0x34000009u, 0xff00001fu},
    {0x90000009u, 0x9f00001fu}, {0xb900013fu, 0xffc003ffu},
    {0x90000009u, 0x9f00001fu}, {0xb900013fu, 0xffc003ffu},
    {0x90000009u, 0x9f00001fu}, {0xb900013fu, 0xffc003ffu},
    {0xb900011fu, 0xffc003ffu}, {0x14000000u, 0xfc000000u},
};

static const Word j128_sig[] = {
    {0x90000008u, 0x9f00001fu}, {0x528004c9u, 0xffffffffu}, {0xb9000109u, 0xffc003ffu},
    {0x90000008u, 0x9f00001fu}, {0x52800049u, 0xffffffffu}, {0x14000000u, 0xfc000000u},
};

static void patch_radio_n71(Image im) {
    size_t ctx = match_sig(im, radio_sig, N(radio_sig), "telephony unsupported model");
    size_t prof = match_sig(im, j128_sig, N(j128_sig), "J128AP Mav13 PCIe profile");
    size_t site = ctx + 48;

    uint64_t shared_rv = target_of(u32(prof + 20), va_of(prof + 20));
    size_t shared_fo = offset_of(shared_rv, 12);
    if ((u32(shared_fo) & 0xffc003ffu) != 0xb9000109u || u32(shared_fo + 8) != 0x52800029u) {
        die("J128AP shared radio/vendor tail mismatch");
    }

    uint64_t globals = page_of(u32(site), va_of(site));
    size_t refs[] = {site + 8, site + 16, prof, prof + 12, shared_fo + 4};
    for (size_t i = 0; i < N(refs); i++) {
        if (page_of(u32(refs[i]), va_of(refs[i])) != globals) die("radio profile globals mismatch");
    }

    size_t cave = 0, first = im.code;
    size_t p = im.header + 32;
    for (uint32_t i = 0; i < u32(im.header + 16); i++) {
        uint32_t cmd = u32(p), sz = u32(p + 4);
        if (cmd == 25 && !strncmp((char *)b + p + 8, "__TEXT", 16)) {
            for (uint32_t j = 0; j < u32(p + 64); j++) {
                size_t q = p + 72 + (size_t)j * 80;
                uint64_t a = u64(q + 32), n = u64(q + 40);
                if (n) {
                    size_t f = offset_of(a, (size_t)n);
                    if (f < first) first = f;
                }
            }
        }
        p += sz;
    }
    for (size_t q = (im.header_end + 3) & ~(size_t)3; q + 48 <= first; q += 4) {
        size_t j = 0;
        for (; j < 48; j++) {
            if (b[q + j]) break;
        }
        if (j == 48) {
            cave = q;
            break;
        }
    }
    if (!cave) die("no zero telephony executable header padding");

    uint64_t cv = va_of(cave), sv = va_of(site), pv = va_of(prof);
    int64_t d = ((int64_t)globals - (int64_t)((cv + 40) & ~UINT64_C(4095))) / 4096;
    if (d < -(1 << 20) || d >= (1 << 20)) die("radio ADRP range");
    uint32_t v = (uint32_t)d & 0x1fffff;

    uint32_t stub[] = {
        0xb94009c9u, 0x7100093fu, 0,
        0xd28008e9u, 0xf2c009c9u, 0xeb09017fu, 0,
        0xf2cda9c9u, 0xeb09017fu, 0,
        0, 0
    };
    stub[2] = branch_ins(cv + 8, cv + 40, 1);
    stub[6] = branch_ins(cv + 24, pv, 0);
    stub[9] = branch_ins(cv + 36, pv, 0);
    stub[10] = 0x90000009u | ((v & 3) << 29) | ((v >> 2) << 5);
    stub[11] = branch_ins(cv + 44, sv + 4, -1);
    for (size_t i = 0; i < N(stub); i++) add_edit(cave + i * 4, stub[i]);
    add_edit(site, branch_ins(sv, cv, -1));
    printf("[+] DSC Telephony: N71AP/N71mAP -> J128AP (product=38, radio=2/Mav13, vendor=1); site=+0x%zx, stub=+0x%zx, j128=+0x%zx\n",
           site, cave, prof);
}

static void patch_radio_n66(Image im) {
    size_t ctx = match_sig(im, radio_sig, N(radio_sig), "telephony unsupported model");
    size_t prof = match_sig(im, j128_sig, N(j128_sig), "J128AP Mav13 PCIe profile");
    size_t site = ctx + 48;
    if ((u32(site) & 0x9f00001fu) != 0x90000009u) die("N66 fallback site changed");
    add_edit(site, branch_ins(va_of(site), va_of(prof), -1));
    printf("[+] DSC Telephony: N66AP fallback -> J128AP Mav13 PCIe profile; site=+0x%zx, j128=+0x%zx\n",
           site, prof);
}

static void signature(int update) {
    uint64_t start = u64(40), cap = u64(48);
    if (!fits(start, cap) || cap < 12 || be32((size_t)start) != 0xfade0cc0u) die("missing embedded signature");
    uint32_t bytes = be32((size_t)start + 4), count = be32((size_t)start + 8);
    if (bytes > cap || bytes < 12 || count > (bytes - 12) / 8) die("invalid signature superblob");
    if (!update) {
        for (uint32_t i = 0; i < count; i++) {
            size_t idx = (size_t)start + 12 + i * 8;
            uint32_t kind = be32(idx), rel = be32(idx + 4);
            if (rel > bytes || bytes - rel < 8) die("bad signature blob offset");
            size_t cd = (size_t)start + rel;
            uint32_t magic = be32(cd), sz = be32(cd + 4);
            if (sz < 8 || sz > bytes - rel) die("bad signature blob length");
            if (kind == 0x10000u) {
                if (magic != 0xfade0b01u || sz != 8) die("CMS-signed cache unsupported");
                continue;
            }
            if (magic != 0xfade0c02u) continue;
            if (nd == N(dirs) || sz < 88 || be32(cd + 8) != 0x20400u || !(be32(cd + 12) & 2u) ||
                b[cd + 36] != 32 || b[cd + 37] != 2 || b[cd + 39] > 20) {
                die("unsupported CodeDirectory (requires ad-hoc SHA256 v20400)");
            }
            uint32_t hash = be32(cd + 16), slots = be32(cd + 28), limit = be32(cd + 32), pg = 1u << b[cd + 39];
            if (be32(cd + 44) || u64(cd + 56) || hash > sz || (uint64_t)slots * 32 > sz - hash ||
                limit > start || slots != ((uint64_t)limit + pg - 1) / pg) {
                die("unsupported code-signing geometry");
            }
            dirs[nd++] = (Directory){cd, cd + hash, slots, limit, pg};
        }
        if (!nd) die("no SHA256 CodeDirectory");
    }
    for (size_t j = 0; j < nd; j++) {
        Directory *d = &dirs[j];
        for (uint32_t i = 0; i < d->slots; i++) {
            size_t p = (size_t)i * d->page, n = d->limit - p;
            if (n > d->page) n = d->page;
            unsigned char digest[32];
            CC_SHA256(b + p, (CC_LONG)n, digest);
            if (update) {
                memcpy(b + d->hash + (size_t)i * 32, digest, 32);
            } else if (memcmp(b + d->hash + (size_t)i * 32, digest, 32) != 0) {
                die("input code-page hash mismatch");
            }
        }
    }
}

int main(int argc, char **argv) {
    int n66 = argc == 4 && !strcmp(argv[3], "--n66");
    if (argc != 3 && !n66) {
        fprintf(stderr, "usage: %s <input DSC subcache> <output patched subcache> [--n66]\n", argv[0]);
        return 2;
    }
    FILE *f = fopen(argv[1], "rb");
    if (!f) {
        perror("dscpatch_n71: open input");
        return 1;
    }
    struct stat st;
    if (fstat(fileno(f), &st) || !S_ISREG(st.st_mode) || st.st_size < 512) die("invalid input");
    length = (size_t)st.st_size;
    b = malloc(length);
    if (!b) die("out of memory");
    if (fread(b, 1, length, f) != length) die("read failed");
    fclose(f);

    if (memcmp(b, "dyld_v1   arm64\0", 16) != 0) die("expected plain ARM64 dyld shared subcache");
    uint32_t mo = u32(16), count = u32(20);
    if (!count || count > N(maps) || !fits(mo, (uint64_t)count * 32)) die("invalid mapping table");
    nm = count;
    for (size_t i = 0; i < nm; i++) {
        size_t p = mo + i * 32;
        maps[i] = (Mapping){u64(p), u64(p + 8), u64(p + 16), u32(p + 28)};
        if (!fits(maps[i].off, maps[i].size) || maps[i].va > UINT64_MAX - maps[i].size) die("invalid mapping extent");
    }

    Image im;
    if (!find_image("/usr/lib/libTelephonyUtilDynamic.dylib", &im)) {
        free(b);
        return 10;
    }

    signature(0);
    if (n66) patch_radio_n66(im);
    else patch_radio_n71(im);
    for (size_t i = 0; i < ne; i++) {
        for (size_t j = 0; j < nd; j++) {
            if (edits[i].at > dirs[j].limit || 4 > dirs[j].limit - edits[i].at) die("patch outside signed code range");
        }
        put32(edits[i].at, edits[i].word);
    }
    signature(1);

    FILE *out = fopen(argv[2], "wb");
    if (!out) {
        perror("dscpatch_n71: open output");
        return 1;
    }
    if (fwrite(b, 1, length, out) != length || fclose(out) != 0) die("write failed");
    free(b);
    printf("[+] Wrote %s (%zu bytes, %zu instruction edits; SHA-256 CodeDirectory refreshed)\n",
           argv[2], length, ne);
    return 0;
}
