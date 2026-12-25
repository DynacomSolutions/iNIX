/* 4.INIX-613: answers with known values, through the shipping translator (no loop limit), for the code paths the corpus run only proves accepted.
 *   check613 BINARY.metallib GPUIMAGE_BRIGHTNESS.metallib GPUIMAGE_PASSTHROUGH.metallib
 * 1. mlx ss_NaNEqualcomplex64: the short-circuit CFG that needed the flag block, against the MSL source's truth table, and the reflection of its arguments.
 * 2. GPUImage3 oneInputVertex + brightnessFragment: a constexpr sampler (default state) reads a real texture; each pixel must be texel + brightness.
 * A fence timeout bounds every submit. Exit 0 only when every check passes. */
#include "inixmtl.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static IMDevice *dev; static int bad;
static void *slurpn(const char *p, size_t *n) {
    FILE *f = fopen(p, "rb"); if (!f) { printf("cannot read %s\n", p); exit(2); }
    fseek(f, 0, SEEK_END); *n = (size_t)ftell(f); fseek(f, 0, SEEK_SET);
    void *b = malloc(*n); if (fread(b, 1, *n, f) != *n) exit(2); fclose(f); return b;
}
static IMLibrary *lib(const char *p) {
    char err[2048]; size_t n; void *d = slurpn(p, &n); IMLibrary *l = im_library_create(dev, d, n, err, sizeof err);
    if (!l) { printf("library %s: %s\n", p, err); exit(2); }
    return l;
}
static void check(int ok, const char *what) { printf("%s %s\n", ok ? "PASS" : "FAIL", what); bad += !ok; }

static void nanequal(const char *path) {
    char err[2048]; IMLibrary *l = lib(path);
    check(im_library_count(l) > 256, "the library keeps more than 256 functions");
    printf("functions %d\n", im_library_count(l));
    IMFunction *f = im_function_create(l, "ss_NaNEqualcomplex64", NULL, 0, err, sizeof err); if (!f) { printf("%s\n", err); exit(2); }
    IMCompute *p = im_compute_create(dev, f, err, sizeof err); if (!p) { printf("%s\n", err); exit(2); }
    int slots = 0;
    for (int i = 0; i < im_function_arg_count(f); i++) {
        int kind, slot, size; const char *name;
        im_function_arg(f, i, &kind, &slot, &size, NULL, NULL, &name); printf("arg kind=%d slot=%d size=%d name=%s\n", kind, slot, size, name);
        if (kind == IM_ARG_BUFFER) slots |= 1 << slot;
    }
    check(slots == 7, "reflection lists buffers 0, 1 and 2");
    float N = nanf("");
    struct { float a[2], b[2]; int want; } t[] = {
        {{1, 2}, {1, 2}, 1}, {{1, 2}, {1, 3}, 0}, {{1, 2}, {5, 2}, 0}, {{N, 2}, {N, 2}, 1}, {{N, 2}, {1, 2}, 0}, {{1, N}, {1, N}, 1}, {{1, N}, {2, N}, 0}, {{N, N}, {N, N}, 1},
        {{N, 1}, {N, 2}, 0}, {{1, N}, {1, 2}, 0}, {{N, N}, {1, N}, 0}, {{N, N}, {N, 1}, 0},
    };
    int fails = 0, n = sizeof t / sizeof t[0];
    for (int i = 0; i < n; i++) {
        IMBuffer *a = im_buffer_create(dev, 8, t[i].a), *b = im_buffer_create(dev, 8, t[i].b), *c = im_buffer_create(dev, 16, NULL);
        memset(im_buffer_contents(c), 0xAA, 16);
        IMCmd *cmd = im_cmd_create(dev); im_cmd_set_compute(cmd, p);
        im_cmd_set_buffer(cmd, IM_STAGE_KERNEL, 0, im_buffer_address(a)); im_cmd_set_buffer(cmd, IM_STAGE_KERNEL, 1, im_buffer_address(b)); im_cmd_set_buffer(cmd, IM_STAGE_KERNEL, 2, im_buffer_address(c));
        if (im_cmd_dispatch(cmd, 1, 1, 1, 1, 1, 1, 0) || im_cmd_commit(cmd)) { printf("dispatch: %s\n", im_cmd_error(cmd)); exit(2); }
        int got = *(unsigned char *)im_buffer_contents(c);
        if (got != t[i].want) { fails++; printf("case %d: want %d got %d\n", i, t[i].want, got); }
        im_cmd_release(cmd);
    }
    printf("nanequal cases %d failed %d\n", n, fails);
    check(!fails, "ss_NaNEqualcomplex64 truth table");
}

static void brightness(const char *fragp, const char *vertp) {
    char err[2048]; IMLibrary *lf = lib(fragp), *lv = lib(vertp);
    IMFunction *vf = im_function_create(lv, "oneInputVertex", NULL, 0, err, sizeof err), *ff = im_function_create(lf, "brightnessFragment", NULL, 0, err, sizeof err);
    if (!vf || !ff) { printf("%s\n", err); exit(2); }
    IMRender *r = im_render_create(dev, vf, ff, NULL, NULL, 70, 1, err, sizeof err); if (!r) { printf("render: %s\n", err); exit(2); }
    /* a full-screen triangle; each pixel samples a quarter of a texel off its texel's centre, so nearest gives that texel and linear would blend */
    float pos[] = {-1, -1, 3, -1, -1, 3}, uv[] = {0.03125f, 1.03125f, 2.03125f, 1.03125f, 0.03125f, -0.96875f}, bright = 0.25f;
    IMBuffer *bp = im_buffer_create(dev, sizeof pos, pos), *bu = im_buffer_create(dev, sizeof uv, uv), *bb = im_buffer_create(dev, 16, &bright);
    unsigned char px[8 * 8 * 4]; for (int y = 0; y < 8; y++) for (int x = 0; x < 8; x++) { unsigned char *q = px + 4 * (y * 8 + x); q[0] = 20 * x; q[1] = 20 * y; q[2] = 100; q[3] = 255; }
    IMTexture *src = im_texture_create(dev, 70, 8, 8, 1 | 2, err, sizeof err), *rt = im_texture_create(dev, 70, 8, 8, 1 | 4, err, sizeof err);
    if (!src || !rt) { printf("%s\n", err); exit(2); }
    im_texture_replace(src, 0, 0, 8, 8, px, 8 * 4);
    IMSampler *unused = im_sampler_create(dev, 1, 1, 0, 2, 2, 2, 1); (void)unused;    /* takes bindless index 0, so a constexpr index left at 0 would read the wrong sampler state */
    IMCmd *c = im_cmd_create(dev); double clear[4] = {0, 0, 0, 0};
    if (im_cmd_render_begin(c, rt, 2, 1, clear)) { printf("begin\n"); exit(2); }
    im_cmd_set_render(c, r);
    im_cmd_set_buffer(c, IM_STAGE_VERTEX, 0, im_buffer_address(bp)); im_cmd_set_buffer(c, IM_STAGE_VERTEX, 1, im_buffer_address(bu));
    im_cmd_set_texture(c, IM_STAGE_FRAGMENT, 0, im_texture_index(src)); im_cmd_set_buffer(c, IM_STAGE_FRAGMENT, 1, im_buffer_address(bb));
    if (im_cmd_draw(c, 3, 0, 3, 1, 0)) { printf("draw: %s\n", im_cmd_error(c)); exit(2); }
    im_cmd_render_end(c);
    if (im_cmd_commit(c)) { printf("commit: %s\n", im_cmd_error(c)); exit(2); }
    unsigned char out[8 * 8 * 4]; im_texture_get(rt, 0, 0, 8, 8, out, 8 * 4);
    int fails = 0;
    for (int y = 0; y < 8; y++) for (int x = 0; x < 8; x++) {
        unsigned char *q = out + 4 * (y * 8 + x), *s = px + 4 * (y * 8 + x);
        for (int k = 0; k < 3; k++) { int want = (int)(s[k] / 255.0 * 255 + 0.25 * 255 + 0.5); want = want > 255 ? 255 : want; if (abs(q[k] - want) > 1) { if (!fails) printf("pixel %d,%d[%d]: want %d got %d\n", x, y, k, want, q[k]); fails++; } }
        if (q[3] != 255) fails++;
    }
    printf("brightness pixels failed %d of 64 first=%d,%d,%d,%d\n", fails, out[0], out[1], out[2], out[3]);
    check(!fails, "brightnessFragment: constexpr sampler reads the bound texture, nearest");
}

int main(int argc, char **argv) {
    if (argc < 4) return 3;
    setvbuf(stdout, NULL, _IOLBF, 0);   /* the runtime forks to translate; a full buffer would print twice */
    char err[2048]; dev = im_device_create(err, sizeof err); if (!dev) { printf("no device %s\n", err); return 3; }
    printf("DEVICE %s\n", im_device_name(dev));
    nanequal(argv[1]); brightness(argv[2], argv[3]);
    printf("check613: %s\n", bad ? "FAIL" : "PASS");
    return bad ? 1 : 0;
}
