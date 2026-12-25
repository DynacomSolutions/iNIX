/* 4.INIX-644: the cooperative-matrix lowering of simdgroup_matrix (air2spv.py, INIX_AIR_MMA=coopmat) against the scalar chain, on one device and the same inputs.
 *   INIX_MTL_COOPMAT=1 bench644 FX617.metallib MAC.log FX644.metallib OUTDIR        (scripts/metal-linux/run_bench644.sh builds and runs it)
 * Each library is translated twice, once per lowering (INIX_AIR_MMA=chain, the default, and coopmat). Lines:
 *   APPLE   fx_mma_hh of fx617.metallib on the plan's inputs (the fill of metalcorpus611.swift), each lowering against the Mac's bytes in MAC.log;
 *   ROUND   fx644_round_hf and fx644_round_hh on 65536 random tiles: each lowering against Apple's chain computed on the CPU (acc = c, then fmaf per product, in
 *           float), and against the exactly rounded sum (the products and c summed exactly, rounded once); raw inputs and outputs go to OUTDIR;
 *   BENCH   fx644_bench: GPU time of the multiply-accumulates (time at n = 4096 rounds less the time at n = 256, best of 5) per lowering, and the speed-up. */
#define _GNU_SOURCE
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "inixmtl.h"

static IMDevice *dev;
static char err[1024];
static const char *outdir;

static void die(const char *what) { printf("ERROR %s: %s\n", what, err); exit(2); }

static void *slurp(const char *p, size_t *n) {
    FILE *f = fopen(p, "rb"); if (!f) { snprintf(err, sizeof err, "cannot read %s", p); die("open"); }
    fseek(f, 0, SEEK_END); *n = (size_t)ftell(f); fseek(f, 0, SEEK_SET);
    void *b = malloc(*n + 1); if (fread(b, 1, *n, f) != *n) die("read"); fclose(f); ((char *)b)[*n] = 0; return b;
}
static void save(const char *name, const void *p, size_t n) {
    char path[1024]; snprintf(path, sizeof path, "%s/%s", outdir, name);
    FILE *f = fopen(path, "wb"); if (f) { fwrite(p, 1, n, f); fclose(f); }
}

static IMLibrary *library(const char *path, const char *mode) {
    size_t n; void *b = slurp(path, &n);
    setenv("INIX_AIR_MMA", mode, 1);
    IMLibrary *l = im_library_create(dev, b, n, err, sizeof err); free(b);
    if (!l) die("library");
    return l;
}
static IMCompute *pipeline(IMLibrary *l, const char *name) {
    IMFunction *f = im_function_create(l, name, NULL, 0, err, sizeof err); if (!f) die(name);
    IMCompute *c = im_compute_create(dev, f, err, sizeof err); if (!c) die(name);
    return c;
}
static double now_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1e3 + t.tv_nsec / 1e6; }
/* threadgroups of tg threads; bytes, if any, at the slot after the buffers */
static double run(IMCompute *p, IMBuffer **bufs, int nb, uint32_t groups, uint32_t tg, const uint32_t *bytes) {
    IMCmd *c = im_cmd_create(dev);
    im_cmd_set_compute(c, p);
    for (int k = 0; k < nb; k++) im_cmd_set_buffer(c, IM_STAGE_KERNEL, k, im_buffer_address(bufs[k]));
    if (bytes) im_cmd_set_bytes(c, IM_STAGE_KERNEL, nb, bytes, 4);
    im_cmd_dispatch(c, groups, 1, 1, tg, 1, 1, 0);
    double t0 = now_ms();
    int rc = im_cmd_commit(c);
    double dt = now_ms() - t0;
    if (rc) { snprintf(err, sizeof err, "%s", im_cmd_error(c) ? im_cmd_error(c) : "commit failed"); die("dispatch"); }
    im_cmd_release(c);
    return dt;
}

/* half <-> float */
static float h2f(uint16_t h) {
    uint32_t s = (uint32_t)(h >> 15) << 31, e = (h >> 10) & 31, m = h & 0x3FF, u;
    if (e == 0) { float v = ldexpf((float)m, -24); return s ? -v : v; }
    if (e == 31) u = s | 0x7F800000 | (m << 13); else u = s | ((e + 112) << 23) | (m << 13);
    float f; memcpy(&f, &u, 4); return f;
}
static uint16_t f2h(float f) {   /* round to nearest even; the values here are normal halves or zero */
    uint32_t u; memcpy(&u, &f, 4);
    uint32_t s = (u >> 16) & 0x8000; int e = (int)((u >> 23) & 255) - 112; uint32_t m = u & 0x7FFFFF;
    if (e <= 0) { float a = fabsf(f); uint16_t q = (uint16_t)lrintf(a * 16777216.0f); return (uint16_t)(s | q); }   /* subnormal half: a * 2^24, rounded */
    if (e >= 31) return (uint16_t)(s | 0x7C00);
    uint32_t r = (uint32_t)(e << 10) | (m >> 13), rest = m & 0x1FFF;
    if (rest > 0x1000 || (rest == 0x1000 && (r & 1))) r++;
    return (uint16_t)(s | r);
}
static int64_t key32(uint32_t b) { return (b & 0x80000000u) ? -(int64_t)(b & 0x7FFFFFFF) : (int64_t)b; }   /* ordered integer of a float's bits */
static int64_t key16(uint16_t b) { return (b & 0x8000) ? -(int64_t)(b & 0x7FFF) : (int64_t)b; }

/* the fill of metalcorpus611.swift: xorshift32 seeded by the FNV-1a of "<case> buf k <slot>", [0, 1) values, halves by truncation */
typedef struct { uint32_t s; } Rng;
static Rng rng_key(const char *k) { uint32_t h = 2166136261u; for (; *k; k++) h = (h ^ (uint8_t)*k) * 16777619u; Rng r = {h ? h : 1}; return r; }
static uint32_t rng_next(Rng *r) { r->s ^= r->s << 13; r->s ^= r->s >> 17; r->s ^= r->s << 5; return r->s; }
static float rng_unit(Rng *r) { return (float)(rng_next(r) >> 8) / 16777216.0f; }
static uint16_t half_trunc(float f) {
    if (f == 0) return 0;
    uint32_t b; memcpy(&b, &f, 4); int e = (int)((b >> 23) & 0xFF) - 127 + 15;
    if (e <= 0) return 0;
    return (uint16_t)((e << 10) | ((b >> 13) & 0x3FF));
}

static void apple(const char *fx617, const char *maclog) {
    const char *id = "fx@macosx:fx_mma_hh";
    uint16_t a[2048], b[2048]; float c[2048];
    char k[128];
    snprintf(k, sizeof k, "%s buf k 0", id); Rng r = rng_key(k); for (int i = 0; i < 2048; i++) a[i] = half_trunc(rng_unit(&r));
    snprintf(k, sizeof k, "%s buf k 1", id); r = rng_key(k); for (int i = 0; i < 2048; i++) b[i] = half_trunc(rng_unit(&r));
    snprintf(k, sizeof k, "%s buf k 2", id); r = rng_key(k); for (int i = 0; i < 2048; i++) c[i] = rng_unit(&r);
    size_t ln; char *log = slurp(maclog, &ln);
    uint32_t mac[2][2048];
    for (int o = 0; o < 2; o++) {
        char tag[128]; snprintf(tag, sizeof tag, "HEX %s.buf%d ", id, 3 + o);
        char *p = strstr(log, tag); if (!p) { snprintf(err, sizeof err, "%s not in %s", tag, maclog); die("maclog"); }
        p += strlen(tag);
        for (int i = 0; i < 2048; i++) { uint32_t v = 0; for (int j = 0; j < 4; j++) { unsigned x; sscanf(p + 8 * i + 2 * j, "%2x", &x); v |= x << (8 * j); } mac[o][i] = v; }
    }
    free(log);
    const char *modes[2] = {"chain", "coopmat"};
    for (int m = 0; m < 2; m++) {
        IMLibrary *l = library(fx617, modes[m]); IMCompute *p = pipeline(l, "fx_mma_hh");
        IMBuffer *bufs[5] = {im_buffer_create(dev, 4096, a), im_buffer_create(dev, 4096, b), im_buffer_create(dev, 8192, c), im_buffer_create(dev, 8192, NULL), im_buffer_create(dev, 8192, NULL)};
        memset(im_buffer_contents(bufs[3]), 0xFF, 8192); memset(im_buffer_contents(bufs[4]), 0xFF, 8192);
        run(p, bufs, 5, 32, 32, NULL);
        for (int o = 0; o < 2; o++) {
            const uint32_t *g = im_buffer_contents(bufs[3 + o]); int same = 0; int64_t worst = 0;
            for (int i = 0; i < 2048; i++) { if (g[i] == mac[o][i]) same++; else { int64_t d = llabs(key32(g[i]) - key32(mac[o][i])); if (d > worst) worst = d; } }
            printf("APPLE fx_mma_hh %s %s: same %d of 2048, largest difference %lld ULP\n", modes[m], o ? "e = a * b" : "d = a * b + c", same, (long long)worst);
        }
        for (int q = 0; q < 5; q++) im_buffer_release(bufs[q]);
        im_compute_release(p); im_library_release(l);
    }
}

static uint64_t lcg = 644;
static uint64_t next64(void) { lcg = lcg * 6364136223846793005ull + 1442695040888963407ull; return lcg >> 11; }
/* random sign, exponent in [-6, 1], random mantissa: the products and sums cover several binades, so the order of the roundings shows */
static uint16_t rand_half(void) { uint64_t r = next64(); return (uint16_t)(((r & 1) << 15) | ((9 + (r >> 1) % 8) << 10) | ((r >> 4) & 0x3FF)); }
static float rand_float(void) { uint64_t r = next64(); uint32_t u = (uint32_t)(((r & 1) << 31) | ((121 + (r >> 1) % 8) << 23) | ((r >> 4) & 0x7FFFFF)); float f; memcpy(&f, &u, 4); return f; }

static void round_test(const char *fx644, IMLibrary **libs) {
    enum { TILES = 65536, N = TILES * 64 };
    uint16_t *a = malloc(N * 2), *b = malloc(N * 2), *ch = malloc(N * 2); float *cf = malloc(N * 4);
    for (int i = 0; i < N; i++) { a[i] = rand_half(); b[i] = rand_half(); ch[i] = rand_half(); cf[i] = rand_float(); }
    save("a.f16", a, N * 2); save("b.f16", b, N * 2); save("c.f16", ch, N * 2); save("c.f32", cf, N * 4);
    /* references per element: Apple's chain, and the exactly rounded sum (the eight half products are exact in double, and so is their sum with c at these exponents) */
    float *chain = malloc(N * 4), *exact = malloc(N * 4);
    for (int h = 0; h < 2; h++) {
        const char *fn = h ? "fx644_round_hh" : "fx644_round_hf"; int es = h ? 2 : 4;
        for (int t = 0; t < TILES; t++)
            for (int rr = 0; rr < 8; rr++)
                for (int cc = 0; cc < 8; cc++) {
                    int o = t * 64; float cv = h ? h2f(ch[o + rr * 8 + cc]) : cf[o + rr * 8 + cc];
                    float acc = cv; double sum = cv;
                    for (int kk = 0; kk < 8; kk++) { float x = h2f(a[o + rr * 8 + kk]), y = h2f(b[o + kk * 8 + cc]); acc = fmaf(x, y, acc); sum += (double)x * (double)y; }
                    chain[o + rr * 8 + cc] = acc; exact[o + rr * 8 + cc] = (float)sum;
                }
        IMBuffer *ba = im_buffer_create(dev, N * 2, a), *bb = im_buffer_create(dev, N * 2, b), *bc = h ? im_buffer_create(dev, N * 2, ch) : im_buffer_create(dev, N * 4, cf);
        const char *modes[2] = {"chain", "coopmat"};
        for (int m = 0; m < 2; m++) {
            IMCompute *p = pipeline(libs[m], fn);
            IMBuffer *bd = im_buffer_create(dev, (size_t)N * es, NULL); memset(im_buffer_contents(bd), 0xFF, (size_t)N * es);
            IMBuffer *bufs[4] = {ba, bb, bc, bd};
            run(p, bufs, 4, TILES / 4, 128, NULL);
            char name[128]; snprintf(name, sizeof name, "%s.%s", fn, modes[m]); save(name, im_buffer_contents(bd), (size_t)N * es);
            long same_chain = 0, same_exact = 0; int64_t worst = 0;
            for (int i = 0; i < N; i++) {
                int64_t g, wc, we;
                if (h) { uint16_t x = ((uint16_t *)im_buffer_contents(bd))[i]; g = key16(x); wc = key16(f2h(chain[i])); we = key16(f2h(exact[i])); }
                else { uint32_t x = ((uint32_t *)im_buffer_contents(bd))[i], y, z; memcpy(&y, &chain[i], 4); memcpy(&z, &exact[i], 4); g = key32(x); wc = key32(y); we = key32(z); }
                if (g == wc) same_chain++; else if (llabs(g - wc) > worst) worst = llabs(g - wc);
                if (g == we) same_exact++;
            }
            printf("ROUND %s %s: %d elements, equal to Apple's chain %ld (%.2f%%), largest difference %lld ULP; equal to the exactly rounded sum %ld (%.2f%%)\n",
                   fn, modes[m], N, same_chain, 100.0 * same_chain / N, (long long)worst, same_exact, 100.0 * same_exact / N);
            im_buffer_release(bd); im_compute_release(p);
        }
        long ce = 0; for (int i = 0; i < N; i++) ce += h ? f2h(chain[i]) == f2h(exact[i]) : chain[i] == exact[i];
        printf("ROUND %s reference: Apple's chain equals the exactly rounded sum on %ld (%.2f%%)\n", fn, ce, 100.0 * ce / N);
        im_buffer_release(ba); im_buffer_release(bb); im_buffer_release(bc);
    }
    free(a); free(b); free(ch); free(cf); free(chain); free(exact);
}

static void bench(IMLibrary **libs) {
    enum { GROUPS = 2048, SGS = GROUPS * 4 };
    uint16_t *a = malloc(SGS * 256), *b = malloc(SGS * 256);
    for (int i = 0; i < SGS * 128; i++) { a[i] = rand_half(); b[i] = rand_half(); }
    IMBuffer *ba = im_buffer_create(dev, SGS * 256, a), *bb = im_buffer_create(dev, SGS * 256, b), *bd = im_buffer_create(dev, SGS * 256, NULL);
    const char *modes[2] = {"chain", "coopmat"}; double t[2];
    for (int m = 0; m < 2; m++) {
        IMCompute *p = pipeline(libs[m], "fx644_bench"); IMBuffer *bufs[3] = {ba, bb, bd};
        uint32_t lo_n = 256, hi_n = 4096; run(p, bufs, 3, GROUPS, 128, &lo_n);
        double lo = 1e30, hi = 1e30;
        for (int r = 0; r < 5; r++) { double x = run(p, bufs, 3, GROUPS, 128, &lo_n), y = run(p, bufs, 3, GROUPS, 128, &hi_n); if (x < lo) lo = x; if (y < hi) hi = y; }
        double mmas = (double)SGS * 2 * (hi_n - lo_n);
        t[m] = hi - lo;
        printf("BENCH %s: %d simdgroups, n=256 %.3f ms, n=4096 %.3f ms, %.0f 8x8x8 multiply-accumulates, %.2f G/s\n", modes[m], SGS, lo, hi, mmas, mmas / (t[m] / 1e3) / 1e9);
        char name[64]; snprintf(name, sizeof name, "fx644_bench.%s", modes[m]); save(name, im_buffer_contents(bd), SGS * 256);
        im_compute_release(p);
    }
    printf("SPEEDUP coopmat over chain: %.2fx\n", t[0] / t[1]);
    free(a); free(b);
}

int main(int argc, char **argv) {
    setlinebuf(stdout);
    if (argc != 5) { printf("usage: bench644 FX617.metallib MAC.log FX644.metallib OUTDIR\n"); return 3; }
    outdir = argv[4];
    dev = im_device_create(err, sizeof err); if (!dev) die("device");
    printf("DEVICE %s coopmat=%d\n", im_device_name(dev), im_device_has_coopmat(dev));
    if (!im_device_has_coopmat(dev)) { printf("ERROR no cooperative-matrix lowering on this device (set INIX_MTL_COOPMAT=1; needs a 16x16x16 half x half + float tile and 32-wide subgroups)\n"); return 4; }
    apple(argv[1], argv[2]);
    IMLibrary *libs[2] = {library(argv[3], "chain"), library(argv[3], "coopmat")};
    round_test(argv[3], libs);
    bench(libs);
    return 0;
}
