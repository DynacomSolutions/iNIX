/* 4.INIX-649: the GPU cost of INIX_MTL_BOUNDS on two kernels, run once with INIX_MTL_BOUNDS=0 and once with 1 (INIX_MTL_BOUNDS_MB large enough for the buffers).
 *   bench649 binary.metallib gather.metallib  -> per kernel the median of 15 command buffers of 10 dispatches, in ms per dispatch
 * vv_Addfloat32 (mlx binary.metal, one float add per thread over 3 x 64 MiB) is bound by memory bandwidth; gather (gather649.py, 256 loads from a 16 KiB buffer per thread) by
 * load issue, the worst case for two extra integer ops per access. */
#define _POSIX_C_SOURCE 200809L
#include "inixmtl.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }
static int cmpd(const void *a, const void *b) { double x = *(const double *)a, y = *(const double *)b; return (x > y) - (x < y); }
static IMCompute *pipe_of(IMDevice *d, const char *path, const char *name) {
    char err[1024]; FILE *f = fopen(path, "rb"); if (!f) return NULL; fseek(f, 0, SEEK_END); long n = ftell(f); rewind(f); char *b = malloc((size_t)n);
    if (fread(b, 1, (size_t)n, f) != (size_t)n) return NULL;
    fclose(f);
    IMLibrary *l = im_library_create(d, b, (size_t)n, err, sizeof err); if (!l) { fprintf(stderr, "%s: %s\n", path, err); return NULL; }
    IMFunction *fn = im_function_create(l, name, NULL, 0, err, sizeof err); IMCompute *p = fn ? im_compute_create(d, fn, err, sizeof err) : NULL;
    if (!p) fprintf(stderr, "%s: %s\n", name, err);
    return p;
}
int main(int argc, char **argv) {
    char err[1024]; if (argc < 3) { fprintf(stderr, "usage: bench649 binary.metallib gather.metallib\n"); return 2; }
    IMDevice *d = im_device_create(err, sizeof err); if (!d) { fprintf(stderr, "%s\n", err); return 1; }
    printf("device %s, bounds arena %llu MiB\n", im_device_name(d), (unsigned long long)(im_device_bounds(d) >> 20)); fflush(stdout);   /* the translator child inherits the stdio buffer */
    enum { N = 16 << 20, G = 4 << 20, REP = 10, ROUNDS = 15 };
    IMCompute *add = pipe_of(d, argv[1], "vv_Addfloat32"), *gat = pipe_of(d, argv[2], "gather"); if (!add || !gat) return 1;
    IMBuffer *a = im_buffer_create(d, (size_t)N * 4, NULL), *b = im_buffer_create(d, (size_t)N * 4, NULL), *c = im_buffer_create(d, (size_t)N * 4, NULL);
    IMBuffer *small = im_buffer_create(d, 4096 * 4, NULL), *out = im_buffer_create(d, (size_t)G * 4, NULL);
    if (!a || !b || !c || !small || !out) { fprintf(stderr, "buffers refused\n"); return 1; }
    float *fa = im_buffer_contents(a), *fb = im_buffer_contents(b), *fs = im_buffer_contents(small);
    for (int i = 0; i < N; i++) { fa[i] = (float)(i & 1023); fb[i] = 1.0f; }
    for (int i = 0; i < 4096; i++) fs[i] = (float)(i & 7);
    uint32_t n = N; int bad = 0;
    for (int k = 0; k < 2; k++) {
        double t[ROUNDS];
        for (int r = 0; r < ROUNDS; r++) {
            IMCmd *cmd = im_cmd_create(d); im_cmd_set_compute(cmd, k ? gat : add);
            if (!k) { im_cmd_set_buffer(cmd, IM_STAGE_KERNEL, 0, im_buffer_address(a)); im_cmd_set_buffer(cmd, IM_STAGE_KERNEL, 1, im_buffer_address(b)); im_cmd_set_buffer(cmd, IM_STAGE_KERNEL, 2, im_buffer_address(c)); im_cmd_set_bytes(cmd, IM_STAGE_KERNEL, 3, &n, 4); }
            else { im_cmd_set_buffer(cmd, IM_STAGE_KERNEL, 0, im_buffer_address(small)); im_cmd_set_buffer(cmd, IM_STAGE_KERNEL, 1, im_buffer_address(out)); }
            for (int i = 0; i < REP; i++) if (im_cmd_dispatch(cmd, k ? G : N, 1, 1, 256, 1, 1, 1)) bad = 1;
            double s = now(); if (im_cmd_commit(cmd) || im_cmd_error(cmd)) bad = 1; t[r] = (now() - s) * 1e3 / REP;
            im_cmd_release(cmd);
        }
        qsort(t, ROUNDS, sizeof *t, cmpd);
        printf("%-14s median %.3f ms  min %.3f ms  max %.3f ms per dispatch\n", k ? "gather" : "vv_Addfloat32", t[ROUNDS / 2], t[0], t[ROUNDS - 1]);
    }
    float *fc = im_buffer_contents(c), *fo = im_buffer_contents(out);
    double want = 0; for (int k = 0; k < 256; k++) want += (float)(((7u * 5 + 13u * k) & 4095) & 7);
    if (fc[0] != 1.0f || fc[N - 1] != (float)((N - 1) & 1023) + 1.0f || fo[5] != (float)want) bad = 1;
    printf("RESULT %s status %d\n", bad ? "FAIL" : "ok", im_device_status(d));
    return bad;
}
