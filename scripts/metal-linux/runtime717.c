/* 10.INIX-717: direct, indirect and indexed-indirect draws give the same image; barycentrics sum to 1; a 4x multisample pass resolves to partial coverage on the
   diagonal; an indirect dispatch runs the threadgroups its buffer holds; a pipeline that links the visible function a kernel calls is refused.
     python3 -I scripts/metal-linux/runtime717.py t.metallib; cc -Iscripts/metal-linux/runtime -o t scripts/metal-linux/runtime717.c -LOUT -linixmtl; ./t t.metallib */
#include "inixmtl.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CK(x) do { if (!(x)) { printf("FAIL %d %s (%s)\n", __LINE__, #x, err); return 1; } } while (0)
static char err[600];
static unsigned char *slurp(const char *p, size_t *n) { FILE *f = fopen(p, "rb"); fseek(f, 0, 2); *n = ftell(f); rewind(f); unsigned char *b = malloc(*n); fread(b, 1, *n, f); fclose(f); return b; }
static int frame(IMDevice *d, IMRender *r, int mode, IMTexture *t, IMTexture *res, unsigned char *out) {
    IMCmd *c = im_cmd_create(d); double clr[4] = {0, 0, 0, 0};
    uint32_t a[4] = {3, 1, 0, 0}, ia[5] = {3, 1, 0, 0, 0}; uint16_t idx[3] = {0, 1, 2};
    IMBuffer *ab = im_buffer_create(d, 32, mode == 2 ? (void *)ia : (void *)a), *ib = im_buffer_create(d, 8, idx);
    if (res) im_cmd_render_set_resolve(c, 0, res);
    if (im_cmd_render_begin(c, t, 2, 1, clr)) return -1;
    im_cmd_set_render(c, r);
    int rc = mode == 0 ? im_cmd_draw(c, 3, 0, 3, 1, 0) : mode == 1 ? im_cmd_draw_indirect(c, 3, ab, 0) : im_cmd_draw_indexed_indirect(c, 3, 0, ib, 0, ab, 0);
    if (rc) { printf("draw: %s\n", im_cmd_error(c)); return -1; }
    im_cmd_render_end(c);
    if (im_cmd_commit(c)) { printf("commit: %s\n", im_cmd_error(c)); return -1; }
    im_cmd_release(c);
    return im_texture_get(res ? res : t, 0, 0, 8, 8, out, 32);
}
static int check_mrt(IMDevice *d, IMFunction *v, IMLibrary *l) {
    IMFunction *f = im_function_create(l, "mrt", NULL, 0, err, sizeof err);
    CK(f);
    IMRender *r = im_render_create(d, v, f, NULL, NULL, 70, 1, err, sizeof err);
    CK(r);
    IMBlend add_red = {.set = 1, .enabled = 1, .src_rgb = 1, .dst_rgb = 1, .src_alpha = 1, .dst_alpha = 1, .mask = 1};
    im_render_set_attachment_blend(r, 1, &add_red);
    IMTexture *color = im_texture_create(d, 70, 8, 8, 5, err, sizeof err);
    IMTexture *rg = im_texture_create(d, 65, 8, 8, 5, err, sizeof err);
    CK(color && rg);
    const double black[4] = {0, 0, 0, 0}, clear_rg[4] = {0.125, 0.625, 0, 0};
    IMCmd *c = im_cmd_create(d);
    im_cmd_render_set_color(c, 1, rg, 2, 1, clear_rg);
    CK(!im_cmd_render_begin(c, color, 2, 1, black));
    im_cmd_set_render(c, r);
    int rc = im_cmd_draw(c, 3, 0, 3, 1, 0);
    if (rc) snprintf(err, sizeof err, "%s", im_cmd_error(c));
    CK(!rc);
    im_cmd_render_end(c);
    CK(!im_cmd_commit(c));
    unsigned char rgba[64][4];
    uint16_t half[64][2];
    CK(!im_texture_get(color, 0, 0, 8, 8, rgba, 32));
    CK(!im_texture_get(rg, 0, 0, 8, 8, half, 32));
    int drawn = 0;
    for (int i = 0; i < 64; i++) {
        int covered = rgba[i][0] == 255;
        CK(rgba[i][0] == (covered ? 255 : 0));
        CK(rgba[i][1] == 0 && rgba[i][2] == 0 && rgba[i][3] == rgba[i][0]);
        CK(half[i][0] == (covered ? 0x3600 : 0x3000));  /* 0.375 or 0.125 */
        CK(half[i][1] == 0x3900);                       /* 0.625 */
        drawn += covered;
    }
    CK(drawn > 0 && drawn < 64);
    im_cmd_release(c);
    im_texture_release(rg);
    im_texture_release(color);
    im_render_release(r);
    im_function_release(f);
    puts("attachment 1 blends red and preserves green in RG16Float");
    return 0;
}
static int check_rgba8_resolve(IMDevice *d, IMLibrary *l) {
    enum { W = 13, H = 9 };
    IMFunction *v = im_function_create(l, "v_resolve", NULL, 0, err, sizeof err);
    IMFunction *f = im_function_create(l, "f_resolve", NULL, 0, err, sizeof err);
    CK(v && f);
    IMRender *r = im_render_create(d, v, f, NULL, NULL, 70, 1, err, sizeof err);
    CK(r);
    IMTexture *ms = im_texture_create_mip(d, 70, 4, W, H, 1, 1, 1, 4, 5, err, sizeof err);
    IMTexture *first = im_texture_create(d, 70, W, H, 5, err, sizeof err);
    IMTexture *second = im_texture_create(d, 70, W, H, 5, err, sizeof err);
    IMTexture *small = im_texture_create(d, 70, W - 1, H, 5, err, sizeof err);
    CK(ms && first && second && small);

    const double clear[4] = {0, 0, 0, 0};
    IMCmd *c = im_cmd_create(d);
    CK(c);
    im_cmd_render_set_resolve(c, 0, small);
    CK(im_cmd_render_begin(c, ms, 2, 2, clear) == -1);
    CK(im_cmd_commit(c) == -1);
    CK(strstr(im_cmd_error(c), "invalid colour resolve attachment 0"));
    im_cmd_release(c);

    c = im_cmd_create(d);
    CK(c);
    im_cmd_render_set_resolve(c, 0, first);
    CK(!im_cmd_render_begin(c, ms, 2, 3, clear));
    im_cmd_set_render(c, r);
    CK(!im_cmd_draw(c, 3, 0, 3, 1, 0));
    im_cmd_render_end(c);

    /* Load the stored samples at attachment 1 and resolve again without a draw. */
    im_cmd_render_set_color(c, 1, ms, 1, 2, clear);
    im_cmd_render_set_resolve(c, 1, second);
    CK(!im_cmd_render_begin(c, NULL, 0, 0, clear));
    if (im_cmd_commit(c)) {
        snprintf(err, sizeof err, "%s", im_cmd_error(c));
        CK(0);
    }
    im_cmd_release(c);

    const unsigned char expected[4] = {103, 1, 254, 7};
    IMTexture *outputs[] = {first, second};
    for (size_t i = 0; i < sizeof outputs / sizeof outputs[0]; i++) {
        unsigned char pixels[H][W][4];
        CK(!im_texture_get(outputs[i], 0, 0, W, H, pixels, W * 4));
        for (int y = 0; y < H; y++) {
            for (int x = 0; x < W; x++) {
                const unsigned char *p = pixels[y][x];
                if (memcmp(p, expected, sizeof expected)) {
                    snprintf(err, sizeof err, "resolve %zu at (%d,%d) was {%u,%u,%u,%u}",
                             i, x, y, p[0], p[1], p[2], p[3]);
                    CK(0);
                }
            }
        }
        im_texture_release(outputs[i]);
    }
    im_texture_release(small);
    im_texture_release(ms);
    im_render_release(r);
    im_function_release(f);
    im_function_release(v);
    printf("4x RGBA8 resolve on %s gives exact half-up bytes in both passes\n", im_device_name(d));
    return 0;
}

static int check_rgba16f_resolve(IMDevice *d, IMLibrary *l, int samples) {
    enum { W = 13, H = 9, FORMAT = 115 };
    IMTexture *ms = im_texture_create_mip(d, FORMAT, 4, W, H, 1, 1, 1, samples, 5, err, sizeof err);
    if (!ms && samples == 8 && strstr(err, "sample count 8 is not supported")) {
        printf("SKIP: %s\n", err);
        return 0;
    }
    CK(ms);
    IMFunction *v = im_function_create(l, "v_resolve", NULL, 0, err, sizeof err);
    IMFunction *f = im_function_create(l, "f_resolve_half", NULL, 0, err, sizeof err);
    CK(v && f);
    IMRender *r = im_render_create(d, v, f, NULL, NULL, FORMAT, 1, err, sizeof err);
    CK(r);

    IMTexture *first = im_texture_create(d, FORMAT, W, H, 5, err, sizeof err);
    IMTexture *array = im_texture_create_mip(d, FORMAT, 3, 2 * W, 2 * H, 1, 2, 2, 1, 5, err, sizeof err);
    IMTexture *small = im_texture_create(d, FORMAT, W, H - 1, 5, err, sizeof err);
    CK(first && array && small);
    IMTexture *second = im_texture_view(array, FORMAT, 2, 1, 1, 1, 1, err, sizeof err);
    CK(second);

    const double clear[4] = {0, 0, 0, 0};
    IMCmd *c = im_cmd_create(d);
    CK(c);
    im_cmd_render_set_resolve(c, 0, small);
    CK(im_cmd_render_begin(c, ms, 2, 2, clear) == -1);
    CK(im_cmd_commit(c) == -1);
    CK(strstr(im_cmd_error(c), "invalid colour resolve attachment 0"));
    im_cmd_release(c);

    c = im_cmd_create(d);
    CK(c);
    im_cmd_render_set_resolve(c, 0, first);
    CK(!im_cmd_render_begin(c, ms, 2, 3, clear));
    im_cmd_set_render(c, r);
    CK(!im_cmd_draw(c, 3, 0, 3, 1, 0));
    im_cmd_render_end(c);

    /* Resolve the samples kept by the first pass into mip 1, slice 1. */
    im_cmd_render_set_color(c, 1, ms, 1, 2, clear);
    im_cmd_render_set_resolve(c, 1, second);
    CK(!im_cmd_render_begin(c, NULL, 0, 0, clear));
    if (im_cmd_commit(c)) {
        snprintf(err, sizeof err, "%s", im_cmd_error(c));
        CK(0);
    }
    im_cmd_release(c);

    /* fx_msaa4_h pixels in order of coverage, followed by ties and near-ties. */
    const uint16_t expected[][4] = {
        {0x2e66, 0x34cd, 0x399a, 0x3c00},
        {0x3000, 0x3600, 0x3a00, 0x3a9a},
        {0x30cd, 0x3733, 0x3a67, 0x3933},
        {0x3199, 0x3833, 0x3acd, 0x3799},
        {0x3266, 0x38cc, 0x3b33, 0x34cc},
        {0x3c01, 0xbc01, 0x0001, 0x7bff},
        {0x3800, 0x3801, 0x8000, 0xb800},
    };
    IMTexture *outputs[] = {first, array};
    for (int pass = 0; pass < 2; pass++) {
        uint16_t pixels[H][W][4];
        CK(!im_texture_get_level(outputs[pass], pass, pass, 0, 0, 0, W, H, 1, pixels, W * 8, 0));
        for (int y = 0; y < H; y++) {
            for (int x = 0; x < W; x++) {
                const uint16_t *p = pixels[y][x];
                if (memcmp(p, expected[x % (sizeof expected / sizeof expected[0])], sizeof expected[0])) {
                    snprintf(err, sizeof err, "%dx resolve %d at (%d,%d) was {%04x,%04x,%04x,%04x}",
                             samples, pass, x, y, p[0], p[1], p[2], p[3]);
                    CK(0);
                }
            }
        }
    }
    const uint16_t zero[4] = {0};
    uint16_t pixel[4];
    CK(!im_texture_get_level(array, 0, 1, 0, 0, 0, 1, 1, 1, pixel, 8, 0));
    CK(!memcmp(pixel, zero, sizeof zero));
    CK(!im_texture_get_level(array, 1, 0, 0, 0, 0, 1, 1, 1, pixel, 8, 0));
    CK(!memcmp(pixel, zero, sizeof zero));
    im_texture_release(second);
    im_texture_release(array);
    im_texture_release(first);
    im_texture_release(small);
    im_texture_release(ms);
    im_render_release(r);
    im_function_release(f);
    im_function_release(v);
    printf("%dx RGBA16Float resolve on %s matches the exact half values in both passes\n",
           samples, im_device_name(d));
    return 0;
}

/* mo-4zvmmv: a stencil8 texture beside a depth32Float one, as RealityKit has them, and face culling. "v" is a triangle over half of the target that is counter-clockwise on the
 * screen, "v_resolve" covers all of it. */
typedef struct { IMTexture *t, *res, *z, *zres, *s; int s_load; const IMStencil *front, *back; uint32_t ref[2]; int cull, winding; } StencilPass;
static int stencil_pass(IMDevice *d, IMRender *r, StencilPass p, unsigned char *out) {
    const double black[4] = {0, 0, 0, 0};
    IMCmd *c = im_cmd_create(d);
    if (p.res) im_cmd_render_set_resolve(c, 0, p.res);
    if (p.zres) CK(!im_cmd_render_set_depth_resolve(c, p.zres, 0));
    if (p.s) im_cmd_render_set_stencil(c, p.s, p.s_load, 1, 0x10);
    int rc = im_cmd_render_begin_depth(c, p.t, 2, p.res ? 3 : 1, black, p.z, 2, 1, 1.0);
    if (!rc) {
        im_cmd_set_render(c, r);
        if (p.z) im_cmd_set_depth_state(c, 7, 1);
        im_cmd_set_stencil_state(c, p.front, p.back); im_cmd_set_stencil_reference(c, p.ref[0], p.ref[1]); im_cmd_set_cull(c, p.cull, p.winding);
        rc = im_cmd_draw(c, 3, 0, 3, 1, 0);
        im_cmd_render_end(c);
    }
    if (rc || im_cmd_commit(c)) { snprintf(err, sizeof err, "%s", im_cmd_error(c) ? im_cmd_error(c) : "?"); im_cmd_release(c); return -1; }
    im_cmd_release(c);
    return im_texture_get(p.res ? p.res : p.t, 0, 0, 8, 8, out, 32);
}
static int check_stencil(IMDevice *d, IMLibrary *l, int samples) {
    IMFunction *v = im_function_create(l, "v", NULL, 0, err, sizeof err), *w = im_function_create(l, "v_resolve", NULL, 0, err, sizeof err);
    IMFunction *f = im_function_create(l, "f_resolve", NULL, 0, err, sizeof err); CK(v && w && f);
    IMRender *half = im_render_create(d, v, f, NULL, NULL, 70, 1, err, sizeof err), *all = im_render_create(d, w, f, NULL, NULL, 70, 1, err, sizeof err);
    IMRender *nodepth = im_render_create(d, w, f, NULL, NULL, 70, 1, err, sizeof err); CK(half && all && nodepth);
    CK(!im_render_set_depth_format(half, 252) && !im_render_set_depth_format(all, 252));
    int type = samples > 1 ? 4 : 2;
    IMTexture *res = samples > 1 ? im_texture_create(d, 70, 8, 8, 5, err, sizeof err) : NULL, *zres = samples > 1 ? im_texture_create(d, 252, 8, 8, 5, err, sizeof err) : NULL;
    IMTexture *t = im_texture_create_mip(d, 70, type, 8, 8, 1, 1, 1, samples, 5, err, sizeof err), *s = im_texture_create_mip(d, 253, type, 8, 8, 1, 1, 1, samples, 5, err, sizeof err);
    IMTexture *z = im_texture_create_mip(d, 252, type, 8, 8, 1, 1, 1, samples, 5, err, sizeof err), *z2 = im_texture_create_mip(d, 252, type, 8, 8, 1, 1, 1, samples, 5, err, sizeof err);
    CK(t && s && z && z2 && (samples == 1 || (res && zres)));
    const IMStencil write = {7, 0, 0, 2, 0xFF, 0xFF}, low = {7, 0, 0, 2, 0xFF, 0x0F}, equal = {2, 0, 0, 0, 0xFF, 0xFF}, differs = {5, 0, 0, 0, 0xFF, 0xFF}, high = {2, 0, 0, 0, 0xF0, 0xFF}, never = {0};
    unsigned char tri[256], all_px[256], got[256], none[256] = {0};
    StencilPass p = {t, res, z, zres, s, 2, &write, &write, {0x5A, 0x5A}, 0, 0};
    CK(!stencil_pass(d, half, p, tri));                                   /* clears the stencil to 0x10 and writes 0x5A in the triangle */
    CK(!stencil_pass(d, all, (StencilPass){.t = t, .res = res, .z = z}, all_px));
    int drawn = 0;
    for (int i = 0; i < 64; i++) drawn += tri[i * 4 + 2] != 0;
    CK(drawn > 20 && drawn < 45);
    if (zres) {
        float depth[64];
        CK(!im_texture_get(zres, 0, 0, 8, 8, depth, 32));
        int near = 0;
        for (int i = 0; i < 64; i++) { CK(depth[i] == 0.0f || depth[i] == 1.0f); near += depth[i] == 0.0f; }
        CK(near > 20 && near < 45);
    }
    p = (StencilPass){t, res, z2, zres, s, 1, &equal, &equal, {0x5A, 0x5A}, 0, 0};
    CK(!stencil_pass(d, all, p, got)); CK(!memcmp(got, tri, 256));        /* another depth texture: the stencil came from its own texture */
    p.z = p.zres = NULL; p.front = p.back = &differs;
    CK(!stencil_pass(d, nodepth, p, got));                                /* no depth texture; the rest of the target */
    for (int i = 0; i < 256; i++) { int sum = got[i] + tri[i]; CK(sum >= all_px[i] - 1 && sum <= all_px[i] + 1); }
    unsigned char rest[256]; memcpy(rest, got, 256);
    p.front = p.back = &high; p.ref[0] = p.ref[1] = 0x1F;
    CK(!stencil_pass(d, nodepth, p, got)); CK(!memcmp(got, rest, 256));   /* read mask: 0x10 equals 0x1F in the high four bits */
    p.front = p.back = &low; p.ref[0] = p.ref[1] = 0xFF;
    CK(!stencil_pass(d, nodepth, p, got)); CK(!memcmp(got, all_px, 256)); /* write mask: now 0x5F and 0x1F */
    p.front = p.back = &equal; p.ref[0] = p.ref[1] = 0x5F;
    CK(!stencil_pass(d, nodepth, p, got)); CK(!memcmp(got, tri, 256));
    for (int ccw = 0; ccw < 2; ccw++) {                                   /* the triangle's front is its counter-clockwise side only with that winding */
        p = (StencilPass){t, res, z, NULL, s, 2, &write, &never, {1, 2}, 0, ccw};
        CK(!stencil_pass(d, half, p, got)); CK(!memcmp(got, ccw ? tri : none, 256));
        p.front = p.back = &write;
        CK(!stencil_pass(d, half, p, got));
        StencilPass q = {t, res, NULL, NULL, s, 1, &equal, &equal, {ccw ? 1 : 2, ccw ? 1 : 2}, 0, 0};
        CK(!stencil_pass(d, nodepth, q, got)); CK(!memcmp(got, tri, 256)); /* each face has its reference value */
        for (int cull = 1; cull < 3; cull++) {
            CK(!stencil_pass(d, half, (StencilPass){.t = t, .res = res, .z = z, .cull = cull, .winding = ccw}, got));
            CK(!memcmp(got, (cull == 1) == (ccw == 1) ? none : tri, 256));
        }
    }
    IMTexture *z16 = im_texture_create_mip(d, 250, type, 8, 8, 1, 1, 1, samples, 5, err, sizeof err); CK(z16);
    p = (StencilPass){.t = t, .res = res, .z = z16, .s = s, .s_load = 1};
    CK(stencil_pass(d, all, p, got) == -1); CK(strstr(err, "stencil attachment"));   /* two images of two formats: refused, not drawn without the stencil */
    p.z = z; p.s = t;
    CK(stencil_pass(d, all, p, got) == -1); CK(strstr(err, "stencil attachment in pixel format 70"));
    err[0] = 0;
    for (int fmt = 250; fmt <= 253; fmt += fmt == 250 ? 2 : 1) {   /* no shader writes a depth or stencil texture; a texture that asks for it is one to draw to all the same */
        IMTexture *q = im_texture_create_mip(d, fmt, type, 8, 8, 1, 1, 1, samples, 7, err, sizeof err); CK(q); im_texture_release(q);
    }
    im_texture_release(z16); im_texture_release(z2); im_texture_release(z); im_texture_release(s); im_texture_release(t);
    if (res) im_texture_release(res);
    if (zres) im_texture_release(zres);
    im_render_release(nodepth); im_render_release(all); im_render_release(half); im_function_release(f); im_function_release(w); im_function_release(v);
    printf("%d sample%s: a stencil8 texture keeps its values for passes with another depth texture and with none; masks, faces and culling as Metal's\n", samples, samples > 1 ? "s" : "");
    return 0;
}

/* mo-4zvmmv: "options" has a red float4, a uint4 and a green float2 output for attachment 0 and a blue float4 output for attachment 1, each under a bool function constant */
static int options_pass(IMDevice *d, IMFunction *v, IMFunction *f, int format, unsigned char *zero, unsigned char *one) {
    IMRender *r = im_render_create(d, v, f, NULL, NULL, format, 1, err, sizeof err);
    if (!r) return -1;
    IMTexture *t = im_texture_create(d, format, 8, 8, 5, err, sizeof err), *u = im_texture_create(d, 70, 8, 8, 5, err, sizeof err); CK(t && u);
    const double clear[4] = {1, 1, 1, 1}, grey[4] = {0.2, 0.2, 0.2, 0.2};
    IMCmd *c = im_cmd_create(d);
    im_cmd_render_set_color(c, 1, u, 2, 1, grey);
    CK(!im_cmd_render_begin(c, t, 2, 1, clear));
    im_cmd_set_render(c, r);
    int rc = im_cmd_draw(c, 3, 0, 3, 1, 0);
    if (rc) snprintf(err, sizeof err, "%s", im_cmd_error(c));
    CK(!rc);
    im_cmd_render_end(c);
    CK(!im_cmd_commit(c));
    CK(!im_texture_get(t, 0, 0, 8, 8, zero, 32)); CK(!im_texture_get(u, 0, 0, 8, 8, one, 32));
    im_cmd_release(c); im_texture_release(u); im_texture_release(t); im_render_release(r);
    return 0;
}
static int all_texels(const unsigned char *p, const unsigned char *want) { for (int i = 0; i < 64; i++) if (memcmp(p + i * 4, want, 4)) return 0; return 1; }
static int check_options(IMDevice *d, IMLibrary *l) {
    static const struct { uint32_t on; int format; unsigned char zero[4]; } want[] = {
        {1, 70, {255, 0, 0, 255}},        /* the float4 output */
        {2 | 8, 73, {10, 20, 30, 40}},    /* the uint4 output */
        {8, 70, {255, 255, 255, 255}},    /* none: the clear colour stays */
        {0, 70, {255, 255, 255, 255}},
    };
    static const unsigned char blue[4] = {0, 0, 255, 255};
    IMFunction *v = im_function_create(l, "v_resolve", NULL, 0, err, sizeof err); CK(v);
    unsigned char zero[256], one[256];
    for (size_t i = 0; i <= sizeof want / sizeof *want; i++) {
        int both = i == sizeof want / sizeof *want; uint32_t on = both ? 1 | 4 : want[i].on;
        IMConstant k[4]; for (uint32_t j = 0; j < 4; j++) k[j] = (IMConstant){.index = j, .bits = on >> j & 1};
        IMFunction *f = im_function_create(l, "options", k, 4, err, sizeof err); CK(f);
        int rc = options_pass(d, v, f, both ? 70 : want[i].format, zero, one);
        im_function_release(f);
        if (both) { CK(rc == -1 && strstr(err, "two outputs for colour attachment 0")); err[0] = 0; break; }
        CK(!rc); CK(all_texels(zero, want[i].zero)); CK(!(on & 8) || all_texels(one, blue));
    }
    im_function_release(v);
    puts("function constants choose the output of a colour attachment and its type; an attachment without one keeps its contents");
    return 0;
}

/* mo-4zvmmv: 16-bit integers from the vertex to the fragment stage, and a vertex stage that has them in a pipeline without a fragment stage, which writes the depth only.
 * Lavapipe's compiler ended the process there (air2spv.py: vary32). */
static int check_short_varyings(IMDevice *d, IMLibrary *l) {
    static const unsigned char want[2][4] = {{255, 255, 255, 255}, {0xA5, 0xC3, 0x80, 0xFE}};
    const double clear[4] = {1, 1, 1, 1};
    IMFunction *v = im_function_create(l, "v_short", NULL, 0, err, sizeof err), *f = im_function_create(l, "f_short", NULL, 0, err, sizeof err); CK(v && f);
    IMTexture *t = im_texture_create(d, 70, 8, 8, 5, err, sizeof err), *z = im_texture_create(d, 252, 8, 8, 5, err, sizeof err); CK(t && z);
    for (int colour = 0; colour < 2; colour++) {
        IMRender *r = im_render_create(d, v, colour ? f : NULL, NULL, NULL, 70, 1, err, sizeof err); CK(r);
        CK(!im_render_set_depth_format(r, 252));
        IMCmd *c = im_cmd_create(d);
        CK(!im_cmd_render_begin_depth(c, t, 2, 1, clear, z, 2, 1, 1.0));
        im_cmd_set_render(c, r); im_cmd_set_depth_state(c, 7, 1);
        int rc = im_cmd_draw(c, 3, 0, 3, 1, 0);
        if (rc) snprintf(err, sizeof err, "%s", im_cmd_error(c));
        CK(!rc);
        im_cmd_render_end(c);
        CK(!im_cmd_commit(c));
        im_cmd_release(c); im_render_release(r);
        float depth[64]; CK(!im_texture_get(z, 0, 0, 8, 8, depth, 32));
        for (int i = 0; i < 64; i++) CK(depth[i] == 0.0f);
        unsigned char got[256]; CK(!im_texture_get(t, 0, 0, 8, 8, got, 32)); CK(all_texels(got, want[colour]));
    }
    im_texture_release(z); im_texture_release(t); im_function_release(f); im_function_release(v);
    puts("ushort vertex outputs reach the fragment stage with all their bits, and draw without one");
    return 0;
}

/* mo-4zvmmv: visibility results. "v" covers half of the target at depth 0, "v_resolve" all of it. */
static int check_visibility(IMDevice *d, IMLibrary *l, int samples) {
    const double black[4] = {0, 0, 0, 0};
    IMFunction *v = im_function_create(l, "v", NULL, 0, err, sizeof err), *w = im_function_create(l, "v_resolve", NULL, 0, err, sizeof err);
    IMFunction *f = im_function_create(l, "f_resolve", NULL, 0, err, sizeof err); CK(v && w && f);
    IMRender *half = im_render_create(d, v, f, NULL, NULL, 70, 1, err, sizeof err), *all = im_render_create(d, w, NULL, NULL, NULL, 70, 1, err, sizeof err); CK(half && all);
    CK(!im_render_set_depth_format(half, 252) && !im_render_set_depth_format(all, 252));
    int type = samples > 1 ? 4 : 2;
    IMTexture *t = im_texture_create_mip(d, 70, type, 8, 8, 1, 1, 1, samples, 5, err, sizeof err), *z = im_texture_create_mip(d, 252, type, 8, 8, 1, 1, 1, samples, 5, err, sizeof err); CK(t && z);
    enum { SLOTS = 80 };   /* more than one pool of the runtime */
    uint64_t start[SLOTS + 1]; for (int i = 0; i <= SLOTS; i++) start[i] = 7;
    IMBuffer *b = im_buffer_create(d, sizeof start, start), *copy = im_buffer_create(d, sizeof start, NULL); CK(b && copy);
    uint64_t *got = im_buffer_contents(b), *seen = im_buffer_contents(copy), tri = 0;
    for (int pass = 0; pass < 2; pass++) {
        IMCmd *c = im_cmd_create(d);
        im_cmd_render_set_visibility(c, b);
        CK(!im_cmd_render_begin_depth(c, t, 2, 1, black, z, 2, 1, 1.0));
        im_cmd_set_render(c, half); im_cmd_set_depth_state(c, 1, 1);             /* less: the first triangle is in front of the clear depth */
        im_cmd_set_visibility(c, 2, 0); CK(!im_cmd_draw(c, 3, 0, 3, 1, 0));
        im_cmd_set_visibility(c, 2, 8); CK(!im_cmd_draw(c, 3, 0, 3, 1, 0));      /* the same triangle again is not less */
        im_cmd_set_render(c, all);
        im_cmd_set_visibility(c, 1, 16); CK(!im_cmd_draw(c, 3, 0, 3, 1, 0));     /* a pipeline without a fragment stage, visible beside the triangle */
        im_cmd_set_visibility(c, 1, 24); CK(!im_cmd_draw(c, 3, 0, 3, 1, 0));     /* now hidden everywhere */
        im_cmd_set_depth_state(c, 7, 0);                                         /* always */
        im_cmd_set_visibility(c, 0, 0); CK(!im_cmd_draw(c, 3, 0, 3, 1, 0));      /* not counted */
        for (int i = 4; i < SLOTS; i++) { im_cmd_set_visibility(c, i & 1 ? 1 : 2, (uint64_t)i * 8); if (i % 3) CK(!im_cmd_draw(c, 3, 0, 3, i % 3, 0)); }
        im_cmd_render_end(c);
        CK(!im_cmd_copy_buffer(c, b, 0, copy, 0, sizeof start));                 /* work after the pass reads the results */
        CK(!im_cmd_commit(c)); im_cmd_release(c);
        tri = got[0];
        CK(tri > (uint64_t)20 * samples && tri < (uint64_t)45 * samples); CK(got[1] == 0 && got[2] == 1 && got[3] == 0);
        for (int i = 4; i < SLOTS; i++) CK(got[i] == (uint64_t)(i & 1 ? i % 3 != 0 : 64 * samples * (i % 3)));
        CK(got[SLOTS] == 7);                                                     /* an offset that no draw used keeps its value */
        CK(!memcmp(got, seen, sizeof start));
    }
    for (int bad = 0; bad < 3; bad++) {                                          /* no buffer, an offset past its end, an offset between two results */
        IMCmd *c = im_cmd_create(d);
        im_cmd_render_set_visibility(c, bad ? b : NULL);
        CK(!im_cmd_render_begin_depth(c, t, 2, 1, black, z, 2, 1, 1.0));
        im_cmd_set_visibility(c, 1, bad == 1 ? sizeof start : bad == 2 ? 4 : 0);
        CK(im_cmd_error(c) && strstr(im_cmd_error(c), "visibility result"));
        im_cmd_render_end(c); CK(im_cmd_commit(c) == -1); im_cmd_release(c);
    }
    im_buffer_release(copy); im_buffer_release(b); im_texture_release(z); im_texture_release(t); im_render_release(all); im_render_release(half);
    im_function_release(f); im_function_release(w); im_function_release(v);
    printf("%d sample%s: visibility results count the samples that pass the depth test (%llu for the triangle)\n", samples, samples > 1 ? "s" : "", (unsigned long long)tri);
    return 0;
}

/* mo-4zvmmv: a fragment function that reads its attachment (programmable blending) in level 1 of slice 1, where every other level and slice has another value */
static int check_attachment_read(IMDevice *d, IMLibrary *l) {
    IMFunction *w = im_function_create(l, "v_resolve", NULL, 0, err, sizeof err); CK(w);
    IMTexture *t = im_texture_create_mip(d, 70, 3, 16, 16, 1, 2, 2, 1, 5, err, sizeof err); CK(t);
    unsigned char other[16 * 16 * 4], got[8 * 8 * 4];
    memset(other, 200, sizeof other);
    uint32_t last[2];
    for (int k = 0; k < 2; k++) {   /* a function that reads attachment 0, then one that reads attachment 1 */
        IMFunction *f = im_function_create(l, k ? "f_read1" : "f_read0", NULL, 0, err, sizeof err); CK(f);
        IMRender *r = im_render_create(d, w, f, NULL, NULL, 70, 1, err, sizeof err); CK(r);
        for (int slice = 0; slice < 2; slice++) for (int level = 0; level < 2; level++) CK(!im_texture_replace_level(t, level, slice, 0, 0, 0, 16 >> level, 16 >> level, 1, other, 64 >> level, 0));
        for (int round = 0; round < 2; round++) {
            IMTexture *probe[4];   /* two views and their copies: the first round's copies are released with their views, so the next four textures get the same places */
            for (int i = 0; i < 4; i++) { probe[i] = im_texture_create(d, 70, 1, 1, 1, err, sizeof err); CK(probe[i]); }
            if (round) CK(im_texture_index(probe[3]) == last[k]); else last[k] = im_texture_index(probe[3]);
            for (int i = 0; i < 4; i++) im_texture_release(probe[i]);
            IMTexture *to = im_texture_view(t, 70, 2, 1, 1, 1, 1, err, sizeof err), *second = im_texture_view(t, 70, 2, 1, 1, 0, 1, err, sizeof err); CK(to && second);
            const double clear[2][4] = {{0.4, 0.8, 0, 1}, {0.2, 0.6, 1, 0.4}};
            IMCmd *c = im_cmd_create(d);
            if (k) im_cmd_render_set_color(c, 1, second, 2, 1, clear[1]);
            CK(!im_cmd_render_begin(c, to, 2, 1, clear[0]));
            im_cmd_set_render(c, r);
            for (int i = 0; i < 2 - k; i++) if (im_cmd_draw(c, 3, 0, 3, 1, 0)) { snprintf(err, sizeof err, "%s", im_cmd_error(c)); CK(!"draw"); }
            im_cmd_render_end(c); CK(!im_cmd_commit(c)); im_cmd_release(c);
            /* two draws from 102 204 0 255: 51 102 64 128, then 26 51 96 64. One from 51 153 255 102: 89 77 128 51 */
            const int want[2][4] = {{26, 51, 96, 64}, {89, 77, 128, 51}};
            CK(!im_texture_get_level(t, 1, 1, 0, 0, 0, 8, 8, 1, got, 32, 0));
            for (int i = 0; i < 8 * 8 * 4; i++) if (abs(got[i] - want[k][i & 3]) > 1) { printf("attachment %d: %d %d %d %d at %d\n", k, got[i & ~3], got[(i & ~3) + 1], got[(i & ~3) + 2], got[(i & ~3) + 3], i / 4); return 1; }
            CK(!im_texture_get_level(t, 0, 1, 0, 0, 0, 16, 16, 1, other, 64, 0));
            for (size_t i = 0; i < sizeof other; i++) CK(other[i] == 200);
            im_texture_release(second); im_texture_release(to);
        }
        im_render_release(r); im_function_release(f);
    }
    im_texture_release(t); im_function_release(w);
    puts("attachment reads in a view of level 1 and slice 1");
    return 0;
}
int main(int argc, char **argv) {
    CK(argc == 2 || (argc == 3 && !strcmp(argv[2], "--resolve-only")));
    IMDevice *d = im_device_create(err, sizeof err); CK(d);
    size_t n; unsigned char *lib = slurp(argv[1], &n);
    IMLibrary *l = im_library_create(d, lib, n, err, sizeof err); CK(l);
    free(lib);
    CK(!check_rgba8_resolve(d, l));
    CK(!check_rgba16f_resolve(d, l, 4));
    CK(!check_rgba16f_resolve(d, l, 8));
    if (argc == 3) return 0;
    CK(!check_stencil(d, l, 1));
    CK(!check_stencil(d, l, 4));
    CK(!check_options(d, l));
    CK(!check_short_varyings(d, l));
    CK(!check_visibility(d, l, 1));
    CK(!check_visibility(d, l, 4));
    CK(!check_attachment_read(d, l));
    IMFunction *v = im_function_create(l, "v", NULL, 0, err, sizeof err), *f = im_function_create(l, "f", NULL, 0, err, sizeof err), *k = im_function_create(l, "k", NULL, 0, err, sizeof err); CK(v && f && k);
    CK(!check_mrt(d, v, l));
    IMRender *r = im_render_create(d, v, f, NULL, NULL, 70, 1, err, sizeof err);
    /* lavapipe (a CPU device) cannot compile [[barycentric_coord]]: the runtime refuses the pipeline by name and this test reports that case as KNOWN, not as a pass */
    int known = !r && strstr(err, "barycentric") != NULL;
    if (known) printf("KNOWN: draws, barycentrics and MSAA not run on this device: %s\n", err);
    else CK(r);
    if (r) {
    IMTexture *t = im_texture_create(d, 70, 8, 8, 5, err, sizeof err); CK(t);
    unsigned char A[256], B[256], C[256], M[256];
    CK(!frame(d, r, 0, t, NULL, A)); CK(!frame(d, r, 1, t, NULL, B)); CK(!frame(d, r, 2, t, NULL, C));
    CK(!memcmp(A, B, 256)); CK(!memcmp(A, C, 256));
    int inside = 0, badsum = 0;
    for (int p = 0; p < 64; p++) if (A[p * 4 + 3]) { inside++; int s = A[p * 4] + A[p * 4 + 1] + A[p * 4 + 2]; if (s < 253 || s > 257) badsum++; }
    printf("direct = indirect = indexed indirect; %d pixels covered, %d with barycentric sum off 255\n", inside, badsum);
    CK(inside > 20 && inside < 44 && !badsum);
    IMTexture *ms = im_texture_create_mip(d, 70, 4, 8, 8, 1, 1, 1, 4, 5, err, sizeof err); CK(ms);
    CK(!frame(d, r, 0, ms, t, M));
    int part = 0, full = 0; for (int p = 0; p < 64; p++) { if (M[p * 4 + 3] == 255) full++; else if (M[p * 4 + 3]) part++; }
    printf("4x MSAA resolved: %d covered, %d partly covered (alpha", full, part);
    for (int p = 0; p < 64; p++) if (M[p * 4 + 3] && M[p * 4 + 3] != 255) printf(" %d", M[p * 4 + 3]); printf(")\n");
    CK(part > 0);
    }
    IMCompute *cp = im_compute_create(d, k, err, sizeof err); CK(cp);
    IMBuffer *o = im_buffer_create(d, 64, NULL); uint32_t g[3] = {3, 1, 1}; IMBuffer *ga = im_buffer_create(d, 12, g);
    IMCmd *c = im_cmd_create(d); im_cmd_set_compute(c, cp); im_cmd_set_buffer(c, IM_STAGE_KERNEL, 0, im_buffer_address(o));
    CK(!im_cmd_dispatch_indirect(c, ga, 0, 4, 1, 1)); CK(!im_cmd_commit(c));
    uint32_t *ov = im_buffer_contents(o); int okd = 1; for (int i = 0; i < 16; i++) okd &= ov[i] == (i < 12 ? 3u : 0u);
    printf("indirect dispatch 3 threadgroups of 4: %s\n", okd ? "12 threads saw threadgroups_per_grid 3" : "WRONG"); CK(okd);
    IMFunction *e = im_function_create(l, "e", NULL, 0, err, sizeof err); CK(e);
    CK(im_function_external_count(e) == 1 && !strcmp(im_function_external(e, 0), "lin") && im_function_external_count(k) == 0);
    const char *other[1] = {"other"}, *lin[2] = {"other", "lin"};
    IMCompute *ce = im_compute_create_linked(d, e, other, 1, err, sizeof err); CK(ce);   /* nothing it calls is linked: the call is dead in a pipeline Metal accepts */
    CK(!im_compute_create_linked(d, e, lin, 2, err, sizeof err)); printf("linked pipeline refused: %s\n", err);
    CK(strstr(err, "lin") != NULL);
    if (r) CK(im_render_create_linked(d, v, f, NULL, NULL, 70, 1, lin, 2, err, sizeof err) != NULL);   /* v and f call nothing linked */
    printf("ok\n"); return 0;
}
