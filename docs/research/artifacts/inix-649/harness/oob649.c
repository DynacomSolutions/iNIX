/* 4.INIX-649: run the oob kernel of oob649.py at offsets inside the buffer, past it inside the arena, far outside every allocation, and onto address 0.
 * Run only with INIX_MTL_BOUNDS=2: without the clamp the far offsets page-fault the GPU (a ring reset on RADV, see inix-613).
 *   oob649 oob.metallib  -> one line per offset: the value read back, the escape flag, the device status, and whether a neighbour buffer was touched */
#include "inixmtl.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(int argc, char **argv) {
    char err[1024] = "";
    if (argc < 2 || !getenv("INIX_MTL_BOUNDS") || atoi(getenv("INIX_MTL_BOUNDS")) != 2) { fprintf(stderr, "usage: INIX_MTL_BOUNDS=2 oob649 oob.metallib\n"); return 2; }
    IMDevice *d = im_device_create(err, sizeof err); if (!d) { fprintf(stderr, "device: %s\n", err); return 1; }
    FILE *f = fopen(argv[1], "rb"); fseek(f, 0, SEEK_END); long n = ftell(f); rewind(f); char *bytes = malloc((size_t)n); if (fread(bytes, 1, (size_t)n, f) != (size_t)n) return 1; fclose(f);
    IMLibrary *l = im_library_create(d, bytes, (size_t)n, err, sizeof err); if (!l) { fprintf(stderr, "library: %s\n", err); return 1; }
    IMFunction *fn = im_function_create(l, "oob", NULL, 0, err, sizeof err); IMCompute *p = fn ? im_compute_create(d, fn, err, sizeof err) : NULL; if (!p) { fprintf(stderr, "pipeline: %s\n", err); return 1; }
    IMBuffer *a = im_buffer_create(d, 4096, NULL), *nb = im_buffer_create(d, 4096, NULL), *out = im_buffer_create(d, 16, NULL), *flag = im_buffer_create(d, 16, NULL);
    uint64_t base = im_buffer_address(a), arena = im_device_bounds(d);
    printf("arena %llu MiB, a at %#llx, neighbour at %#llx\n", (unsigned long long)(arena >> 20), (unsigned long long)base, (unsigned long long)im_buffer_address(nb));
    struct { const char *what; uint64_t off; } cases[] = {
        {"inside", 64}, {"neighbour", im_buffer_address(nb) - base + 128}, {"past-arena-1TiB", 1ull << 40}, {"address-0", (uint64_t)0 - base}, {"inside-again", 128},
    };
    int bad = 0;
    for (size_t i = 0; i < sizeof cases / sizeof *cases; i++) {
        memset(im_buffer_contents(nb), 0, 4096); memset(im_buffer_contents(out), 0, 16); memset(im_buffer_contents(flag), 0, 16);
        IMCmd *c = im_cmd_create(d); im_cmd_set_compute(c, p); im_cmd_set_safety(c, im_buffer_address(flag), 0);
        im_cmd_set_buffer(c, IM_STAGE_KERNEL, 0, base); im_cmd_set_bytes(c, IM_STAGE_KERNEL, 1, &cases[i].off, 8); im_cmd_set_buffer(c, IM_STAGE_KERNEL, 2, im_buffer_address(out));
        int r = im_cmd_dispatch(c, 1, 1, 1, 1, 1, 1, 0); if (!r) r = im_cmd_commit(c);
        const char *ce = im_cmd_error(c);
        uint32_t v = *(uint32_t *)im_buffer_contents(out); uint32_t *fl = im_buffer_contents(flag);   /* two 32-bit words: 0 the loop watchdog, 1 a clamped access */
        int touched = 0; for (int k = 0; k < 1024; k++) if (((uint32_t *)im_buffer_contents(nb))[k]) touched = 1;
        int st = im_device_status(d);
        printf("%-16s off=%#llx rc=%d read=%#x escape=%llu neighbour=%s status=%d %s\n", cases[i].what, (unsigned long long)cases[i].off, r, v, (unsigned long long)fl[1], touched ? "written" : "clean", st, ce ? ce : "");
        if (r || st != IM_DEVICE_OK || v != 0xC0FFEE || (fl[1] != 0) != (i == 2 || i == 3)) bad = 1;   /* only the two far offsets are clamped */
        im_cmd_release(c);
    }
    printf("RESULT %s\n", bad ? "FAIL" : "ok");
    return bad;
}
