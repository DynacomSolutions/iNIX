/* 10.INIX-721 (review of #1086): shared sampler slots, a depth32+stencil8 texture (Metal format 260), the zero buffer an unbound read-only argument gets and the refusal of an
   unbound argument the shader may write, and the refusal of a buffer address whose bits 62 and 63 are a tag of the translator's pointers in the function.
     python3 -I scripts/metal-linux/runtime721.py t.metallib; cc -Iscripts/metal-linux/runtime -o t scripts/metal-linux/runtime721.c -LOUT -linixmtl; ./t t.metallib
   Mac runs: none cover these (they are runtime rules of this Vulkan path, not Metal behaviour a Mac run measured). */
#include "inixmtl.h"
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CK(x) do { if (!(x)) { printf("FAIL %d %s (%s)\n", __LINE__, #x, err); return 1; } } while (0)
static char err[600];
static unsigned char *slurp(const char *p, size_t *n) { FILE *f = fopen(p, "rb"); if (!f) return NULL; fseek(f, 0, 2); *n = (size_t)ftell(f); rewind(f); unsigned char *b = malloc(*n); if (fread(b, 1, *n, f) != *n) { fclose(f); free(b); return NULL; } fclose(f); return b; }
static int check_argbuf_reflection(IMLibrary *l) {
    /* Match the 43 entries at slot 16 in fsRealityPbr. */
    IMFunction *f = im_function_create(l, "argbuf43", NULL, 0, err, sizeof err);
    CK(f);
    CK(im_function_argbuf_length(f, 16) == 43 * 8);
    for (int id = 0; id < 43; id++) {
        int kind = -1;
        CK(im_function_argbuf_offset(f, 16, id, &kind) == id * 8 && kind == id % 3);
    }
    CK(im_function_argbuf_offset(f, 16, 43, NULL) == -1);
    im_function_release(f);
    puts("argument buffer reflection: all 43 entries read from slot 16");
    return 0;
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IOLBF, 0);   /* the translator is a child process: no unflushed output to copy into it */
    IMDevice *d = im_device_create(err, sizeof err); CK(d);
    /* shared sampler slots: one slot for one state, counted by references */
    IMSampler *a = im_sampler_create(d, 1, 1, 0, 0, 0, 0, 1), *b = im_sampler_create(d, 1, 1, 0, 0, 0, 0, 1), *n = im_sampler_create(d, 0, 0, 0, 0, 0, 0, 1);
    CK(a && b && n);
    CK(a == b && im_sampler_index(a) == im_sampler_index(b));
    CK(im_sampler_index(n) != im_sampler_index(a));
    uint32_t ia = im_sampler_index(a);
    im_sampler_release(b);                                   /* one reference left: the slot stays */
    IMSampler *c = im_sampler_create(d, 1, 1, 0, 0, 0, 0, 1); CK(c == a && im_sampler_index(c) == ia);
    im_sampler_release(c); im_sampler_release(a);            /* the last reference: the slot is free again */
    IMSampler *e = im_sampler_create(d, 1, 0, 0, 0, 0, 0, 1); CK(e && im_sampler_index(e) != im_sampler_index(n));
    printf("samplers of one state share slot %u, a release keeps it while a reference is left\n", (unsigned)ia);
    im_sampler_release(e); im_sampler_release(n);
    /* depth32+stencil8: created, written and read back through the depth aspect; 8 bytes a texel, depth in the first 4, the other 4 read as 0 */
    IMTexture *t = im_texture_create(d, 260, 4, 4, 5, err, sizeof err); CK(t);
    unsigned char in[4 * 4 * 8], out[4 * 4 * 8]; float z[16];
    for (int i = 0; i < 16; i++) { z[i] = (float)i / 16.0f; memcpy(in + i * 8, &z[i], 4); memset(in + i * 8 + 4, 0xAA, 4); }
    CK(!im_texture_replace(t, 0, 0, 4, 4, in, 32)); memset(out, 0x55, sizeof out); CK(!im_texture_get(t, 0, 0, 4, 4, out, 32));
    int same = 1, zero = 1;
    for (int i = 0; i < 16; i++) { same &= !memcmp(out + i * 8, &z[i], 4); for (int k = 4; k < 8; k++) zero &= out[i * 8 + k] == 0; }
    printf("depth32+stencil8 (260): depth words %s, stencil half reads %s\n", same ? "round-trip" : "WRONG", zero ? "0" : "WRONG");
    CK(same && zero);
    im_texture_release(t);
    /* mo-4zvmmv: r8Uint, r8Sint, r16Unorm and depth16Unorm keep the bytes of their texels */
    const struct { int format, bytes; } narrow[] = {{13, 1}, {14, 1}, {20, 2}, {250, 2}};
    for (int i = 0; i < 4; i++) {
        IMTexture *n = im_texture_create(d, narrow[i].format, 4, 4, 5, err, sizeof err); CK(n);
        unsigned char from[32], to[32]; size_t size = 16 * (size_t)narrow[i].bytes, row = 4 * (size_t)narrow[i].bytes;
        for (size_t k = 0; k < size; k++) from[k] = (unsigned char)(k * 37 + 129);
        memset(to, 0, sizeof to);
        CK(!im_texture_replace(n, 0, 0, 4, 4, from, row)); CK(!im_texture_get(n, 0, 0, 4, 4, to, row)); CK(!memcmp(from, to, size));
        printf("pixel format %d: %d byte texels round-trip\n", narrow[i].format, narrow[i].bytes);
        im_texture_release(n);
    }
    /* bgra10_XR and bgra10_XR_sRGB: every code comes back in every colour, alpha within 0...1 (codes 384 to 894), and the 6 lower bits read as 0 */
    for (int f = 552; f <= 553; f++) {
        static unsigned short from[1024][4], to[1024][4];
        IMTexture *n = im_texture_create(d, f, 64, 16, 5, err, sizeof err); CK(n);
        for (int k = 0; k < 1024; k++) for (int j = 0; j < 4; j++)
            from[k][j] = (unsigned short)((j == 0 ? k : j == 1 ? 1023 - k : j == 2 ? k * 389 % 1024 : k) << 6 | (k & 63));
        CK(!im_texture_replace(n, 0, 0, 64, 16, from, 512)); CK(!im_texture_get(n, 0, 0, 64, 16, to, 512));
        for (int k = 0; k < 1024; k++) {
            for (int j = 0; j < 3; j++) CK(to[k][j] == (from[k][j] & 0xffc0));
            CK(to[k][3] == (k < 384 ? 384 : k > 894 ? 894 : k) << 6);
        }
        CK(!im_texture_view(n, 115, 2, 0, 1, 0, 1, err, sizeof err) && strstr(err, "view in pixel format 115"));
        CK(!im_texture_view(n, 1105 - f, 2, 0, 1, 0, 1, err, sizeof err));
        IMTexture *same_format = im_texture_view(n, f, 2, 0, 1, 0, 1, err, sizeof err); CK(same_format);
        printf("pixel format %d: 1024 codes round-trip, no view in another format\n", f);
        im_texture_release(same_format); im_texture_release(n);
    }
    /* buffer arguments */
    size_t len; unsigned char *lib = slurp(argv[1], &len); CK(lib);
    IMLibrary *l = im_library_create(d, lib, len, err, sizeof err); CK(l);
    if (check_argbuf_reflection(l)) return 1;
    IMFunction *rd = im_function_create(l, "rd", NULL, 0, err, sizeof err), *wr = im_function_create(l, "wr", NULL, 0, err, sizeof err), *ok = im_function_create(l, "ok", NULL, 0, err, sizeof err);
    CK(rd && wr && ok);
    IMCompute *prd = im_compute_create(d, rd, err, sizeof err), *pwr = im_compute_create(d, wr, err, sizeof err), *pok = im_compute_create(d, ok, err, sizeof err); CK(prd && pwr && pok);
    IMBuffer *o = im_buffer_create(d, 64, NULL); CK(o);
    IMCmd *cm = im_cmd_create(d); im_cmd_set_compute(cm, prd); im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 0, im_buffer_address(o));
    CK(!im_cmd_dispatch(cm, 1, 1, 1, 4, 1, 1, 0)); CK(!im_cmd_commit(cm)); im_cmd_release(cm);   /* `in` is unbound and read only: it reads zeros */
    uint32_t *ov = im_buffer_contents(o); CK(ov[0] == 5 && ov[3] == 5);
    printf("unbound read-only buffer reads zeros: o[0] = %u\n", ov[0]);
    cm = im_cmd_create(d); im_cmd_set_compute(cm, pwr); im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 0, im_buffer_address(o));
    int rc = im_cmd_dispatch(cm, 1, 1, 1, 4, 1, 1, 0);       /* `u` is unbound and the kernel writes it: refused, the shared zero buffer stays zero */
    printf("unbound writable buffer: rc %d, %s\n", rc, im_cmd_error(cm) ? im_cmd_error(cm) : "no error");
    CK(rc != 0 && im_cmd_error(cm) && strstr(im_cmd_error(cm), "may write it")); im_cmd_release(cm);
    cm = im_cmd_create(d); im_cmd_set_compute(cm, prd); im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 0, im_buffer_address(o));
    CK(!im_cmd_dispatch(cm, 1, 1, 1, 4, 1, 1, 0)); CK(!im_cmd_commit(cm)); im_cmd_release(cm);
    CK(((uint32_t *)im_buffer_contents(o))[0] == 5);          /* still zero plus 5: nothing wrote the zero buffer */
    /* a buffer address whose bits 62 and 63 XOR-ed with the device's shared top bits match a tag of the function's pointers:
       `gt` uses tag 2 (private), `tg` uses tag 3 (threadgroup); the device's own addresses (RADV: top 3, lavapipe: top 0) yield tag 0 and succeed for both. */
    uint64_t top = im_buffer_address(o) >> 62;
    IMFunction *gtf = im_function_create(l, "gt", NULL, 0, err, sizeof err); CK(gtf);
    IMCompute *pgt = im_compute_create(d, gtf, err, sizeof err); CK(pgt);
    cm = im_cmd_create(d); im_cmd_set_compute(cm, pgt); im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 0, (((uint64_t)2 ^ top) << 62) | 4);
    rc = im_cmd_dispatch(cm, 1, 1, 1, 4, 1, 1, 0);
    printf("gt with colliding tag address: rc %d, %s\n", rc, im_cmd_error(cm) ? im_cmd_error(cm) : "no error");
    CK(rc != 0 && im_cmd_error(cm) && strstr(im_cmd_error(cm), "tag")); im_cmd_release(cm);
    cm = im_cmd_create(d); im_cmd_set_compute(cm, pgt); im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 0, im_buffer_address(o));
    rc = im_cmd_dispatch(cm, 1, 1, 1, 4, 1, 1, 0);
    CK(!rc); CK(!im_cmd_commit(cm)); CK(((uint32_t *)im_buffer_contents(o))[3] == 3);
    printf("gt with the device's own buffer address %#llx (top %llu): o[3] = %u\n", (unsigned long long)im_buffer_address(o), (unsigned long long)top, ((uint32_t *)im_buffer_contents(o))[3]);
    im_cmd_release(cm);
    /* 11.INIX-950: threadgroup gen pointer (tag 3) with device buffer addresses (even on high-half drivers where top == 3) */
    IMFunction *tgf = im_function_create(l, "tg", NULL, 0, err, sizeof err); CK(tgf);
    IMCompute *ptg = im_compute_create(d, tgf, err, sizeof err); CK(ptg);
    uint32_t init_in[4] = {100, 101, 102, 103};
    IMBuffer *inb = im_buffer_create(d, sizeof init_in, init_in); CK(inb);
    cm = im_cmd_create(d); im_cmd_set_compute(cm, ptg);
    im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 0, im_buffer_address(o));
    im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 1, (((uint64_t)3 ^ top) << 62) | 4);
    rc = im_cmd_dispatch(cm, 1, 1, 1, 4, 1, 1, 0);
    printf("tg with colliding tag address: rc %d, %s\n", rc, im_cmd_error(cm) ? im_cmd_error(cm) : "no error");
    CK(rc != 0 && im_cmd_error(cm) && strstr(im_cmd_error(cm), "tag")); im_cmd_release(cm);
    cm = im_cmd_create(d); im_cmd_set_compute(cm, ptg);
    im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 0, im_buffer_address(o));
    im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 1, im_buffer_address(inb));
    rc = im_cmd_dispatch(cm, 1, 1, 1, 4, 1, 1, 0);
    CK(!rc); CK(!im_cmd_commit(cm));
    ov = im_buffer_contents(o);
    CK(ov[0] == 10 && ov[1] == 101 && ov[2] == 12 && ov[3] == 103);
    printf("tg with the device's own buffer address %#llx (top %llu): o = [%u, %u, %u, %u]\n",
           (unsigned long long)im_buffer_address(o), (unsigned long long)top, ov[0], ov[1], ov[2], ov[3]);
    im_cmd_release(cm); im_buffer_release(inb);
    /* The MPS probe uses 8x8 textures. The private format fails and the public formats remain available. */
    CK(!im_texture_create(d, 500, 8, 8, 3, err, sizeof err));
    CK(strstr(err, "pixel format 500"));
    err[0] = 0;
    IMTexture *r32 = im_texture_create(d, 55, 8, 8, 3, err, sizeof err); CK(r32);
    im_texture_release(r32);

    IMFunction *sf = im_function_create(l, "srgb", NULL, 0, err, sizeof err); CK(sf);
    IMCompute *sp = im_compute_create(d, sf, err, sizeof err); CK(sp);
    int kind = -1;
    CK(im_function_argbuf_offset(sf, 1, 0, &kind) == 0 && kind == 1);
    const float linear[] = {0.00303527f, 0.21586050f, 1.0f, 64.0f / 255.0f};
    const int formats[] = {71, 81};
    for (int i = 0; i < 2; i++) {
        IMTexture *srgb = im_texture_create(d, formats[i], 8, 8, 3, err, sizeof err); CK(srgb);
        const unsigned char input[] = {i ? 255 : 10, 128, i ? 10 : 255, 64};
        const unsigned char encoded[] = {i ? 225 : 137, 188, i ? 137 : 225, 64};
        CK(!im_texture_replace(srgb, 0, 0, 1, 1, input, sizeof input));
        uint64_t handle = im_texture_handle(srgb);
        CK(handle == ((UINT64_C(1) << 33) | im_texture_index(srgb)));
        IMBuffer *args = im_buffer_create(d, sizeof handle, &handle); CK(args);
        cm = im_cmd_create(d); im_cmd_set_compute(cm, sp);
        im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 0, im_buffer_address(o));
        im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 1, im_buffer_address(args));
        CK(!im_cmd_dispatch(cm, 1, 1, 1, 1, 1, 1, 0)); CK(!im_cmd_commit(cm));
        const float *values = im_buffer_contents(o);
        for (int channel = 0; channel < 4; channel++)
            CK(fabsf(values[channel] - linear[channel]) < 0.00001f);
        unsigned char bytes[4];
        CK(!im_texture_get(srgb, 0, 0, 1, 1, bytes, sizeof bytes));
        CK(!memcmp(bytes, encoded, sizeof bytes));
        printf("sRGB format %d: argument buffer decodes reads and encodes writes\n", formats[i]);
        im_cmd_release(cm); im_buffer_release(args); im_texture_release(srgb);
    }
    /* mo-4zvmmv: the values that a shader reads and writes in bgra10_XR and bgra10_XR_sRGB. Apple documents the values of the codes 0 and 1022 as the limits */
    const float xr_read[2][4] = {{-0.752941f, 0.5f, 1.25098f, 128.0f / 510.0f}, {-0.5271f, 0.214041f, 1.66894f, 128.0f / 510.0f}};
    const unsigned short xr_written[2][4] = {{767, 639, 512, 0}, {833, 759, 658, 0}};   /* 0.75, 0.5 and 0.25 */
    for (int i = 0; i < 2; i++) {
        IMTexture *xr = im_texture_create(d, 552 + i, 8, 8, 3, err, sizeof err); CK(xr);
        const unsigned short input[] = {1022 << 6, 639 << 6, 0, 512 << 6};
        CK(!im_texture_replace(xr, 0, 0, 1, 1, input, sizeof input));
        uint64_t handle = im_texture_handle(xr);
        IMBuffer *args = im_buffer_create(d, sizeof handle, &handle); CK(args);
        cm = im_cmd_create(d); im_cmd_set_compute(cm, sp);
        im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 0, im_buffer_address(o));
        im_cmd_set_buffer(cm, IM_STAGE_KERNEL, 1, im_buffer_address(args));
        CK(!im_cmd_dispatch(cm, 1, 1, 1, 1, 1, 1, 0)); CK(!im_cmd_commit(cm));
        const float *values = im_buffer_contents(o);
        for (int channel = 0; channel < 4; channel++) CK(fabsf(values[channel] - xr_read[i][channel]) < 0.0006f);
        unsigned short codes[4];
        CK(!im_texture_get(xr, 0, 0, 1, 1, codes, sizeof codes));
        for (int channel = 0; channel < 3; channel++) CK(codes[channel] == xr_written[i][channel] << 6);
        im_cmd_release(cm); im_buffer_release(args); im_texture_release(xr);
        /* a render pass: colours stop at the codes 0 and 1023, alpha at 1 */
        xr = im_texture_create(d, 552 + i, 8, 8, 5, err, sizeof err); CK(xr);
        cm = im_cmd_create(d);
        const double outside[] = {-1, 0.5, 2, 2};
        CK(!im_cmd_render_begin(cm, xr, 2, 1, outside)); im_cmd_render_end(cm); CK(!im_cmd_commit(cm));
        CK(!im_texture_get(xr, 7, 7, 1, 1, codes, sizeof codes));
        CK(codes[0] == 1023 << 6 && codes[1] == (i ? 759 : 639) << 6 && codes[2] == 0 && codes[3] == 894 << 6);
        printf("pixel format %d: a shader reads and writes linear values, a render pass clamps them\n", 552 + i);
        im_cmd_release(cm); im_texture_release(xr);
    }
    printf("ok\n"); return 0;
}
