/* 10.INIX-710: mtlhost, the Linux side of softmtl's GPU bridge. It runs the Metal work that a Darwin process under dxrun submits to softmtl
 * on the 4.INIX-598 runtime (scripts/metal-linux/runtime/inixmtl.c): metallibs are translated AIR -> SPIR-V by air2spv.py and run on Vulkan
 * (RADV, lavapipe, whatever VK_DRIVER_FILES and INIX_MTL_DEVICE pick). Wire: mtlwire.h.
 *
 *   mtlhost DIR        makes the FIFOs DIR/req and DIR/resp and serves one client after another until killed
 *   mtlhost DIR -1     serves one client, then exits
 *   mtlhost --translate FILE.metallib...   (mo-4zvmmv) translates libraries into INIX_AIR_CACHE, so that the clients of this machine find them there, then exits
 * Build: sh scripts/darwinuser/softmtl/hostbuild.sh OUT. INIX_MTLHOST_TRACE=1 logs each request on stderr. */
#define _GNU_SOURCE
#include "inixmtl.h"
#include "mtlwire.h"
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

_Static_assert((int)MW_ARGBUF_V2_ENTRIES == (int)IM_ARGBUF_ENTRIES, "argument buffer reflection capacities must match");

_Static_assert((int)MW_VISIBLE_MAX_ITEMS == (int)IM_VISIBLE_MAX_ITEMS, "visible table capacities must match");

static IMDevice *dev;
static int rfd = -1, wfd = -1, tracing;

/* id -> object tables, grown on demand */
typedef struct { void **v; size_t n; } Tab;
static Tab libs, fns, cpipes, tilepipes, rpipes, bufs, texs, samps;
static void *tget(Tab *t, uint32_t id) { return id < t->n ? t->v[id] : NULL; }
static void tset(Tab *t, uint32_t id, void *p)
{
    if (id >= t->n) { size_t n = t->n ? t->n : 64; while (n <= id) n *= 2; t->v = realloc(t->v, n * sizeof *t->v); memset(t->v + t->n, 0, (n - t->n) * sizeof *t->v); t->n = n; }
    t->v[id] = p;
}
typedef struct { IMTexture *t; struct mw_tex d; int bpp; } Tex;
typedef struct { IMRender *r; } RPipe;
static char lasterr[1024];

static int rd(void *p, size_t n) { char *c = p; while (n) { ssize_t k = read(rfd, c, n); if (k <= 0) { if (k < 0 && errno == EINTR) continue; return -1; } c += k; n -= (size_t)k; } return 0; }
static int wr(const void *p, size_t n) { const char *c = p; while (n) { ssize_t k = write(wfd, c, n); if (k <= 0) { if (k < 0 && errno == EINTR) continue; return -1; } c += k; n -= (size_t)k; } return 0; }

/* reply buffer */
static char *out; static size_t outn, outcap;
static void put(const void *p, size_t n) { if (outn + n > outcap) { outcap = (outn + n) * 2 + 4096; out = realloc(out, outcap); } memcpy(out + outn, p, n); outn += n; }
static int reply(int status)
{
    struct mw_rep r = { status, 0, outn };
    int e = wr(&r, sizeof r) || (outn && wr(out, outn)); outn = 0; return e ? -1 : 0;
}
static int fail(const char *fmt, ...)
{
    va_list ap; va_start(ap, fmt); vsnprintf(lasterr, sizeof lasterr, fmt, ap); va_end(ap);
    outn = 0; put(lasterr, strlen(lasterr));
    if (tracing) fprintf(stderr, "mtlhost: error: %s\n", lasterr);
    return reply(-1);
}

static int fmt_bpp(int f)
{
    switch (f) { case 1: case 10: case 13: case 14: case 253: return 1; case 20: case 23: case 25: case 30: case 250: return 2; case 53: case 54: case 55: case 65: case 70: case 71: case 73: case 74: case 80: case 81: case 252: return 4;
    case 105: case 110: case 113: case 114: case 115: case 260: case 552: case 553: return 8; case 123: case 124: case 125: return 16; default: return 0; }
}

static int library_report(IMLibrary *l, uint32_t id)
{
    int c = im_library_count(l), ok = 0; for (int i = 0; i < c; i++) ok += !im_library_refusal(l, i);
    fprintf(stderr, "mtlhost: library %u: %d functions, %d translated, %d refused\n", id, c, ok, c - ok);
    for (int i = 0; i < c; i++) if (im_library_refusal(l, i)) fprintf(stderr, "mtlhost: library %u refused %s: %s\n", id, im_library_name(l, i), im_library_refusal(l, i));
    return c;
}

/* The translation is keyed by the library, the translator and the settings the Vulkan device asks for, so it is made here with the same device and calls as op_lib. */
static int translate_files(char **files)
{
    int bad = 0;
    for (uint32_t id = 1; files[id - 1]; id++) {
        const char *f = files[id - 1]; char err[1024] = "";
        FILE *h = fopen(f, "rb"); struct stat st; char *data = NULL; IMLibrary *l = NULL;
        if (!h || fstat(fileno(h), &st) || !S_ISREG(st.st_mode) || !(data = malloc((size_t)st.st_size + 1)) || fread(data, 1, (size_t)st.st_size, h) != (size_t)st.st_size) snprintf(err, sizeof err, "cannot be read");
        else l = im_library_create_stitch_source(dev, data, (size_t)st.st_size, err, sizeof err);
        if (h) fclose(h);
        if (l) { fprintf(stderr, "mtlhost: library %u is %s\n", id, f); library_report(l, id); im_library_discard_stitch_data(l); }
        else { fprintf(stderr, "mtlhost: %s: %s\n", f, err); bad = 1; }
        free(data);
    }
    return bad;
}

static int op_lib(const char *p, size_t n)
{
    if (n < 4) return fail("short MW_LIB");
    uint32_t id; memcpy(&id, p, 4);
    char err[1024] = "";
    IMLibrary *l = im_library_create_stitch_source(dev, p + 4, n - 4, err, sizeof err);
    if (!l) return fail("library: %s", err);
    tset(&libs, id, l);
    int32_t c = library_report(l, id); put(&c, 4);
    return reply(0);
}

static int reserve_stitch_id(Tab *t, uint32_t id)
{
    /* These ids use the bridge's sequential object counters. Bound a sparse request's allocation. */
    if (!id || id >= (1u << 20) || tget(t, id)) return -1;
    if (id < t->n) return 0;
    size_t n = t->n ? t->n : 64;
    while (n <= id) n *= 2;
    void **v = realloc(t->v, n * sizeof *v);
    if (!v) return -1;
    memset(v + t->n, 0, (n - t->n) * sizeof *v);
    t->v = v;
    t->n = n;
    return 0;
}

static uint32_t stitch_functions(IMFunction **functions, const char *p, uint32_t count)
{
    for (uint32_t i = 0; i < count; i++) {
        uint32_t id;
        memcpy(&id, p + i * sizeof id, sizeof id);
        functions[i] = tget(&fns, id);
        if (!id || !functions[i]) return i;
    }
    return count;
}

static int op_stitch_lib(const char *p, size_t n)
{
    struct mw_stitch_lib h;
    if (n < sizeof h) return fail("short MW_STITCH_LIB");
    memcpy(&h, p, sizeof h);
    p += sizeof h;
    n -= sizeof h;
    if (!h.nfn || h.nfn > MW_STITCH_MAX_ITEMS || !h.ngraph || h.ngraph > MW_STITCH_MAX_ITEMS ||
        n <= h.nfn * sizeof(uint32_t)) return fail("invalid stitched library table length");

    IMFunction *functions[MW_STITCH_MAX_ITEMS];
    uint32_t missing = stitch_functions(functions, p, h.nfn);
    if (missing != h.nfn) return fail("stitched library: missing function at index %u", missing);
    if (reserve_stitch_id(&libs, h.id)) return fail("invalid or occupied stitched library id");
    size_t ids = h.nfn * sizeof(uint32_t);
    char err[1024] = "";
    IMLibrary *library = im_stitched_library_create(dev, functions, h.nfn, p + ids, n - ids, h.ngraph, err, sizeof err);
    if (!library) return fail("stitched library: %s", err);
    tset(&libs, h.id, library);
    return reply(0);
}

static int op_link_stage(const char *p, size_t n, int visible)
{
    struct mw_stitch_fn h;
    const char *kind = visible ? "visible function table" : "stitched pipeline";
    if (n < sizeof h) return fail(visible ? "short MW_VISIBLE_FN" : "short MW_STITCH_FN");
    memcpy(&h, p, sizeof h);
    if (!h.nfn || h.nfn > (visible ? MW_VISIBLE_MAX_ITEMS : MW_STITCH_MAX_ITEMS) ||
        n != sizeof h + h.nfn * sizeof(uint32_t))
        return fail(visible ? "invalid visible function table length" : "invalid stitched function table length");

    IMFunction *stage = tget(&fns, h.stage);
    if (!h.stage || !stage) return fail("%s: missing stage function", kind);
    IMFunction *functions[MW_STITCH_MAX_ITEMS];
    uint32_t missing = stitch_functions(functions, p + sizeof h, h.nfn);
    if (missing != h.nfn) return fail("%s: missing linked function at index %u", kind, missing);
    if (reserve_stitch_id(&fns, h.id)) return fail(visible ? "invalid or occupied visible stage id" : "invalid or occupied stitched function id");
    char err[1024] = "";
    IMFunction *f = visible ? im_link_visible_stage(stage, functions, h.nfn, err, sizeof err)
                            : im_stitch_stage(stage, functions, h.nfn, err, sizeof err);
    if (!f) return fail("%s: %s", kind, err);
    tset(&fns, h.id, f);
    return reply(0);
}

static int op_fn(const char *p, size_t n, int v2)
{
    struct mw_fn h; if (n < sizeof h) return fail("short MW_FN");
    memcpy(&h, p, sizeof h);
    if (n < sizeof h + h.nconst * sizeof(struct mw_const)) return fail("short MW_FN constants");
    IMLibrary *l = tget(&libs, h.lib); if (!l) return fail("function: no library %u", h.lib);
    const struct mw_const *mc = (const void *)(p + sizeof h);
    const char *names = p + sizeof h + h.nconst * sizeof *mc;
    size_t names_len = n - (size_t)(names - p);
    if (h.alias_len > MW_STITCH_MAX_NAME || h.alias_len >= names_len ||
        (h.alias_len && memchr(names, 0, names_len)))
        return fail("invalid function link name");
    size_t nl = names_len - h.alias_len;
    char name[512], alias[MW_STITCH_MAX_NAME + 1];
    if (nl >= sizeof name) return fail("function name too long");
    memcpy(name, names, nl); name[nl] = 0;
    if (h.alias_len) { memcpy(alias, names + nl, h.alias_len); alias[h.alias_len] = 0; }
    int fi = -1; for (int i = 0; i < im_library_count(l); i++) if (!strcmp(im_library_name(l, i), name)) { fi = i; break; }
    if (fi < 0) return fail("no function %s", name);
    IMConstant *vals = h.nconst ? calloc(h.nconst, sizeof *vals) : NULL;
    if (h.nconst && !vals) return fail("out of memory for %u function constants", h.nconst);
    int nv = 0;
    for (uint32_t k = 0; k < h.nconst; k++) {
        uint32_t idx = (uint32_t)mc[k].index;
        if (mc[k].index < 0 &&
            !im_library_constant_index(l, fi, mc[k].name, sizeof mc[k].name, &idx)) continue;
        vals[nv++] = (IMConstant){ idx, mc[k].bits, mc[k].more[0], mc[k].more[1], mc[k].more[2] };
    }
    char err[1024] = "";
    IMFunction *f = im_function_create(l, name, vals, nv, err, sizeof err);
    free(vals);
    if (!f) return fail("function %s: %s", name, err);
    if (h.alias_len) im_function_set_link_name(f, alias);
    im_function_release(tget(&fns, h.id));
    tset(&fns, h.id, f);
    struct mw_fninfo info = { im_function_type(f), 0 };
    put(&info, sizeof info);
    int capacity = v2 ? MW_ARGBUF_V2_ENTRIES : MW_ARGBUF_ENTRIES;
    for (int s = 0; s < 31; s++) {
        int len = im_function_argbuf_length(f, s);
        if (len < 0) continue;
        struct mw_argbuf_v2 a = { .slot = s, .length = len };
        int count = im_function_argbuf_entry_count(f, s);
        for (int i = 0; i < count && a.nid < capacity; i++) {
            int id, kind;
            int off = im_function_argbuf_entry(f, s, i, &id, &kind);
            if (off < 0) continue;
            a.ids[a.nid] = id;
            a.offs[a.nid] = off;
            a.kinds[a.nid++] = kind;
        }
        if (v2) {
            put(&a, sizeof a);
        } else {
            struct mw_argbuf legacy = { .slot = s, .length = len, .nid = a.nid };
            memcpy(legacy.ids, a.ids, sizeof legacy.ids);
            memcpy(legacy.offs, a.offs, sizeof legacy.offs);
            memcpy(legacy.kinds, a.kinds, sizeof legacy.kinds);
            put(&legacy, sizeof legacy);
        }
        info.nargbuf++;
    }
    memcpy(out, &info, sizeof info);
    int32_t na = im_function_arg_count(f); put(&na, 4);
    for (int i = 0; i < na; i++) {
        struct mw_fnarg a; memset(&a, 0, sizeof a); const char *acc = "", *ty = "", *nm = "";
        im_function_arg(f, i, &a.kind, &a.slot, &a.size, &acc, &ty, &nm);
        snprintf(a.access, sizeof a.access, "%s", acc); snprintf(a.type, sizeof a.type, "%s", ty); snprintf(a.name, sizeof a.name, "%s", nm);
        put(&a, sizeof a);
    }
    int32_t nm = im_function_member_count(f); put(&nm, 4);
    for (int i = 0; i < nm; i++) {
        struct mw_fnmember b; memset(&b, 0, sizeof b); const char *ty = "", *nmn = "";
        im_function_member(f, i, &b.slot, &b.depth, &b.offset, &b.size, &b.count, &ty, &nmn);
        snprintf(b.type, sizeof b.type, "%s", ty); snprintf(b.name, sizeof b.name, "%s", nmn);
        put(&b, sizeof b);
    }
    return reply(0);
}

static int op_fnmeta(const char *p, size_t n)   /* 10.INIX-715 */
{
    uint32_t lib; if (n < 4) return fail("short MW_FNMETA");
    memcpy(&lib, p, 4);
    IMLibrary *l = tget(&libs, lib); if (!l) return fail("function meta: no library %u", lib);
    char name[512]; size_t nl = n - 4; if (nl >= sizeof name) nl = sizeof name - 1; memcpy(name, p + 4, nl); name[nl] = 0;
    for (int i = 0; i < im_library_count(l); i++) if (!strcmp(im_library_name(l, i), name)) {
        for (int k = 0; k < im_library_meta_count(l, i); k++) { const char *x = im_library_meta(l, i, k); put(x, strlen(x)); put("\n", 1); }
        return reply(0);
    }
    return fail("no function %s", name);
}

static void release_stitch_stage(uint32_t id)
{
    IMFunction *f = tget(&fns, id);
    if (!im_function_owns_library(f)) return;
    tset(&fns, id, NULL);
    im_function_release(f);
}

static int op_cpipe(const char *p, size_t n)
{
    uint32_t id, fn; if (n < 8) return fail("short MW_CPIPE");
    memcpy(&id, p, 4); memcpy(&fn, p + 4, 4);
    IMFunction *f = tget(&fns, fn); if (!f) return fail("compute pipeline: no function %u", fn);
    char err[1024] = "";
    IMCompute *c = im_compute_create(dev, f, err, sizeof err);
    if (!c) {
        int e = fail("compute pipeline %s: %s", im_function_name(f), err);
        release_stitch_stage(fn);
        return e;
    }
    im_compute_release(tget(&cpipes, id));
    tset(&cpipes, id, c);
    uint32_t m = im_compute_max_threads(c); put(&m, 4);
    return reply(0);
}

static int op_tilepipe(const char *p, size_t n)
{
    struct mw_tilepipe w;
    if (n != sizeof w) return fail("invalid MW_TILEPIPE length");
    memcpy(&w, p, sizeof w);
    IMFunction *f = tget(&fns, w.fn);
    if (!w.id || !f || w.matches_size > 1) return fail("invalid tile pipeline descriptor");
    char err[1024] = "";
    IMCompute *tile = im_tile_create(dev, f, w.format, w.samples, (int)w.matches_size, err, sizeof err);
    if (!tile) return fail("tile pipeline %s: %s", im_function_name(f), err);
    im_compute_release(tget(&tilepipes, w.id));
    tset(&tilepipes, w.id, tile);
    return reply(0);
}

static int op_rpipe(const char *p, size_t n, int secondary_blend)
{
    struct mw_rpipe h; if (n < sizeof h) return fail("short MW_RPIPE");
    memcpy(&h, p, sizeof h);
    size_t tables = sizeof h + h.nattr * sizeof(struct mw_attr) + h.nlayout * sizeof(struct mw_layout);
    size_t blend_bytes = secondary_blend ? MW_SECONDARY_COLORS * sizeof(struct mw_blend) : 0;
    IMFunction *v = h.vfn ? tget(&fns, h.vfn) : NULL, *f = h.ffn ? tget(&fns, h.ffn) : NULL;
    int e;
    if (n != tables + blend_bytes) {
        e = fail("invalid render pipeline table length");
        goto failed;
    }
    if ((h.vfn && !v) || (h.ffn && !f)) {
        e = fail("render pipeline: a function is missing on the host");
        goto failed;
    }
    char err[1024] = "";
    IMRender *r = im_render_create(dev, v, f, NULL, NULL, h.color, h.rasterize, err, sizeof err);
    if (!r) {
        e = fail("render pipeline %s+%s: %s", v ? im_function_name(v) : "-", f ? im_function_name(f) : "-", err);
        goto failed;
    }
    IMBlend b; memcpy(&b, &h.blend, sizeof b); im_render_set_blend(r, &b);
    if (tracing > 1) fprintf(stderr, "mtlhost:   render pipeline %u: %s+%s colour %d depth %d rasterize %d blend %d (ops %d %d, factors %d %d %d %d, mask %d), %u attributes\n", h.id,
                             v ? im_function_name(v) : "-", f ? im_function_name(f) : "-", h.color, h.depth, h.rasterize, b.enabled, b.rgb_op, b.alpha_op, b.src_rgb, b.dst_rgb, b.src_alpha, b.dst_alpha, b.mask, h.nattr);
    const struct mw_attr *a = (const void *)(p + sizeof h);
    for (uint32_t i = 0; i < h.nattr; i++) im_render_set_vertex_attribute(r, a[i].loc, a[i].vkfmt, a[i].off, a[i].buf);
    const struct mw_layout *lo = (const void *)(a + h.nattr);
    for (uint32_t i = 0; i < h.nlayout; i++) im_render_set_vertex_layout(r, lo[i].buf, lo[i].stride, lo[i].per_instance);
    if (secondary_blend) {
        for (int i = 1; i <= MW_SECONDARY_COLORS; i++) {
            memcpy(&b, p + tables + (i - 1) * sizeof(struct mw_blend), sizeof b);
            im_render_set_attachment_blend(r, i, &b);
        }
    }
    if (im_render_set_depth_format(r, h.depth)) {
        im_render_release(r);
        e = fail("render pipeline: depth format %d is not supported", h.depth);
        goto failed;
    }
    RPipe *old = tget(&rpipes, h.id);
    if (old) { im_render_release(old->r); free(old); }
    RPipe *rp = calloc(1, sizeof *rp); rp->r = r; tset(&rpipes, h.id, rp);
    return reply(0);
failed:
    release_stitch_stage(h.vfn);
    release_stitch_stage(h.ffn);
    return e;
}

static int op_newbuf(const char *p, size_t n)
{
    uint32_t id; uint64_t len; if (n < 16) return fail("short MW_NEWBUF");
    memcpy(&id, p, 4); memcpy(&len, p + 8, 8);
    IMBuffer *b = im_buffer_create(dev, len, NULL); if (!b) return fail("buffer of %llu bytes: no memory", (unsigned long long)len);
    tset(&bufs, id, b);
    uint64_t a = im_buffer_address(b); put(&a, 8);
    return reply(0);
}

static int op_newtex(const char *p, size_t n, int swizzled)
{
    struct mw_tex d;
    if (n < (swizzled ? sizeof(struct mw_tex_swizzle) : sizeof d)) return fail("short texture request");
    memcpy(&d, p, sizeof d);
    int bpp = fmt_bpp(d.fmt); if (!bpp) return fail("texture pixel format %d is not supported", d.fmt);
    /* Multisample textures and their attachment views live on the host. */
    int multisample = d.type == 4 || d.type == 8;
    if ((d.samples > 1) != multisample || (multisample && d.levels > 1))
        return fail("multisample texture (type %d, %d samples)", d.type, d.samples);
    if (d.type < 0 || d.type > 8) return fail("texture type %d is not supported", d.type);
    if (d.levels < 1) d.levels = 1;
    char err[512] = "";
    IMTexture *t;
    if (d.parent) {
        Tex *pt = tget(&texs, d.parent); if (!pt || pt->d.parent) return fail("texture view of %u, which is not a root texture on the host", d.parent);
        if (d.samples != pt->d.samples) return fail("texture view sample count differs from its parent");
        t = im_texture_view(pt->t, d.fmt, d.type, d.level0, d.levels, d.slice0, d.nslices, err, sizeof err);
    } else t = im_texture_create_mip(dev, d.fmt, d.type, d.w, d.h, d.d, d.layers, d.levels, multisample ? d.samples : 1, d.usage, err, sizeof err);
    if (!t) return fail("texture: %s", err);
    if (swizzled) {
        const uint8_t *channels = (const uint8_t *)p + sizeof d;
        if (im_texture_set_swizzle(t, channels, err, sizeof err)) {
            im_texture_release(t);
            return fail("texture: %s", err);
        }
        if (tracing > 1)
            fprintf(stderr, "mtlhost: texture %u format %d swizzle %u %u %u %u\n",
                    d.id, d.fmt, channels[0], channels[1], channels[2], channels[3]);
    }
    Tex *x = calloc(1, sizeof *x); x->t = t; x->d = d; x->bpp = bpp; tset(&texs, d.id, x);
    struct mw_tex_reply result = { im_texture_handle(t) };
    put(&result, sizeof result);
    return reply(0);
}

static int op_newsamp(const char *p, size_t n)
{
    struct mw_samp s; if (n < sizeof s) return fail("short MW_NEWSAMP");
    memcpy(&s, p, sizeof s);
    IMSampler *sm = im_sampler_create(dev, s.minf, s.magf, s.mipf, s.s, s.t, s.r, s.normalized); if (!sm) return fail("sampler");
    tset(&samps, s.id, sm);
    uint32_t i = im_sampler_index(sm); put(&i, 4);
    return reply(0);
}

static void free_ids(const char *p, size_t n)
{
    for (size_t o = 0; o + 8 <= n; o += 8) {
        uint32_t k, id; memcpy(&k, p + o, 4); memcpy(&id, p + o + 4, 4);
        if (k == 0 && tget(&bufs, id)) { im_buffer_release(tget(&bufs, id)); tset(&bufs, id, NULL); }
        if (k == 1 && tget(&texs, id)) { Tex *x = tget(&texs, id); im_texture_release(x->t); free(x); tset(&texs, id, NULL); }
        if (k == 2 && tget(&samps, id)) { im_sampler_release(tget(&samps, id)); tset(&samps, id, NULL); }
        if (k == MW_FREE_STITCH_STAGE) release_stitch_stage(id);
        if (k == MW_FREE_COMPUTE_PIPELINE && tget(&cpipes, id)) {
            im_compute_release(tget(&cpipes, id));
            tset(&cpipes, id, NULL);
        }
        if (k == MW_FREE_RENDER_PIPELINE && tget(&rpipes, id)) {
            RPipe *rp = tget(&rpipes, id);
            im_render_release(rp->r);
            free(rp);
            tset(&rpipes, id, NULL);
        }
        if (k == MW_FREE_TILE_PIPELINE && tget(&tilepipes, id)) {
            im_compute_release(tget(&tilepipes, id));
            tset(&tilepipes, id, NULL);
        }
    }
}

/* the planes of a root texture in MR_TEX order: slice-major, then level; each level W x H x D at that level, rows packed */
static int tex_slices(Tex *x) { int t = x->d.type, l = x->d.layers < 1 ? 1 : x->d.layers; return t == 5 ? 6 : t == 6 ? 6 * l : (t == 1 || t == 3) ? l : 1; }
static int lvdim(int v, int l) { v >>= l; return v ? v : 1; }
static size_t tex_plane(Tex *x, int l) { return (size_t)lvdim(x->d.w, l) * x->bpp * lvdim(x->d.type == 0 || x->d.type == 1 ? 1 : x->d.h, l) * lvdim(x->d.type == 7 ? x->d.d : 1, l); }
static size_t tex_bytes(Tex *x) { size_t n = 0; for (int l = 0; l < x->d.levels; l++) n += tex_plane(x, l); return n * tex_slices(x); }
static int tex_xfer(Tex *x, char *bytes, int upload)
{
    size_t at = 0;
    for (int s = 0; s < tex_slices(x); s++)
        for (int l = 0; l < x->d.levels; l++) {
            int w = lvdim(x->d.w, l), h = lvdim(x->d.type == 0 || x->d.type == 1 ? 1 : x->d.h, l), dd = lvdim(x->d.type == 7 ? x->d.d : 1, l);
            size_t bpr = (size_t)w * x->bpp, bpi = bpr * h;
            int result = upload
                ? im_texture_replace_level(x->t, l, s, 0, 0, 0, w, h, dd, bytes + at, bpr, bpi)
                : im_texture_get_level(x->t, l, s, 0, 0, 0, w, h, dd, bytes + at, bpr, bpi);
            if (result) return result;
            at += tex_plane(x, l);
        }
    return 0;
}

static int op_run(const char *p, size_t n)
{
    IMCmd *c = im_cmd_create(dev);
    if (!c) return fail("command buffer");
    /* the resources of the run, in record order, for the reply */
    uint32_t *rb = NULL, *rt = NULL; size_t nrb = 0, nrt = 0;
    int ok = 1; char why[1200] = "";
    unsigned draws = 0;
    for (size_t o = 0; o + sizeof(struct mw_rec) <= n; ) {
        struct mw_rec r; memcpy(&r, p + o, sizeof r); o += sizeof r;
        const char *d = p + o; if (r.len > n - o) { snprintf(why, sizeof why, "record runs past the run"); ok = 0; break; }
        o += r.len;
        if (!ok) continue;
        int32_t i0 = 0, i1 = 0; uint32_t u0 = 0;
        if (r.len >= 4) memcpy(&i0, d, 4);
        if (r.len >= 8) memcpy(&i1, d + 4, 4);
        if (r.len >= 12) memcpy(&u0, d + 8, 4);
        if (tracing > 1) fprintf(stderr, "mtlhost:   record %u len %u: %d %d %u\n", r.kind, (unsigned)r.len, i0, i1, u0);   /* 10.INIX-715: INIX_MTLHOST_TRACE=2 */
        switch (r.kind) {
        case MR_BUF: {
            if (r.len < 8) { snprintf(why, sizeof why, "short MR_BUF"); ok = 0; break; }
            IMBuffer *b = tget(&bufs, (uint32_t)i0); size_t len = r.len - 8;
            if (!b) { snprintf(why, sizeof why, "buffer %d is not on the host", i0); ok = 0; break; }
            if (len > im_buffer_length(b)) len = im_buffer_length(b);
            memcpy(im_buffer_contents(b), d + 8, len);
            rb = realloc(rb, (nrb + 1) * 4); rb[nrb++] = (uint32_t)i0; break;
        }
        case MR_TEX: {
            if (r.len < 8) { snprintf(why, sizeof why, "short MR_TEX"); ok = 0; break; }
            Tex *x = tget(&texs, (uint32_t)i0);
            if (!x || x->d.parent) { snprintf(why, sizeof why, "texture %d is not a root texture on the host", i0); ok = 0; break; }
            if (x->d.samples > 1) { snprintf(why, sizeof why, "texture %d is a multisample texture, whose contents stay on the host", i0); ok = 0; break; }
            size_t need = tex_bytes(x); if (r.len - 8 < need) { snprintf(why, sizeof why, "texture %d: %zu bytes, %zu needed", i0, (size_t)(r.len - 8), need); ok = 0; break; }
            if (tex_xfer(x, (char *)d + 8, 1)) {
                snprintf(why, sizeof why, "texture %d upload failed", i0); ok = 0; break;
            }
            rt = realloc(rt, (nrt + 1) * 4); rt[nrt++] = (uint32_t)i0; break;
        }
        case MR_CPIPE: {
            if (r.len < 4) { snprintf(why, sizeof why, "short MR_CPIPE"); ok = 0; break; }
            IMCompute *cp = tget(&cpipes, (uint32_t)i0); if (!cp) { snprintf(why, sizeof why, "compute pipeline %d is not on the host", i0); ok = 0; break; } im_cmd_set_compute(c, cp); break;
        }
        case MR_RPIPE: {
            if (r.len < 4) { snprintf(why, sizeof why, "short MR_RPIPE"); ok = 0; break; }
            RPipe *rp = tget(&rpipes, (uint32_t)i0); if (!rp) { snprintf(why, sizeof why, "render pipeline %d is not on the host", i0); ok = 0; break; } im_cmd_set_render(c, rp->r); break;
        }
        case MR_SETBUF: {
            if (r.len < 24) { snprintf(why, sizeof why, "short MR_SETBUF"); ok = 0; break; }
            uint64_t off; memcpy(&off, d + 16, 8);
            IMBuffer *b = u0 ? tget(&bufs, u0) : NULL;
            if (tracing > 1 && b) { fprintf(stderr, "mtlhost:   stage %d buffer %d: %u + %llu:", i0, i1, u0, (unsigned long long)off);
                for (int k = 0; k < 16 && off + 4 * k + 4 <= im_buffer_length(b); k++) { float x; memcpy(&x, (char *)im_buffer_contents(b) + off + 4 * k, 4); fprintf(stderr, " %g", x); }
                fputc('\n', stderr); }
            im_cmd_set_buffer(c, i0, i1, b ? im_buffer_address(b) + off : 0);
            break;
        }
        case MR_VBUF: {
            if (r.len < 16) { snprintf(why, sizeof why, "short MR_VBUF"); ok = 0; break; }
            uint32_t id; uint64_t off; memcpy(&id, d + 4, 4); memcpy(&off, d + 8, 8); if (tracing > 1) { IMBuffer *tb = id ? tget(&bufs, id) : NULL; fprintf(stderr, "mtlhost:   vertex buffer %d: %u + %llu:", i0, id, (unsigned long long)off);
            for (int k = 0; tb && k < (tracing > 2 ? 256 : 16) && off + 4 * k + 4 <= im_buffer_length(tb); k++) { float x; memcpy(&x, (char *)im_buffer_contents(tb) + off + 4 * k, 4); fprintf(stderr, " %g", x); }
            fputc('\n', stderr); } IMBuffer *b = id ? tget(&bufs, id) : NULL;
            im_cmd_set_vertex_buffer(c, i0, b, off); im_cmd_set_buffer(c, IM_STAGE_VERTEX, i0, b ? im_buffer_address(b) + off : 0); break;
        }
        case MR_BYTES:
            if (r.len < 8) { snprintf(why, sizeof why, "short MR_BYTES"); ok = 0; break; }
            im_cmd_set_bytes(c, i0, i1, d + 8, r.len - 8); break;
        case MR_SETTEX: {
            if (r.len < 12) { snprintf(why, sizeof why, "short MR_SETTEX"); ok = 0; break; }
            Tex *x = tget(&texs, u0); im_cmd_set_texture(c, i0, i1, x ? im_texture_index(x->t) : 0); break;
        }
        case MR_SETSAMP: {
            if (r.len < 12) { snprintf(why, sizeof why, "short MR_SETSAMP"); ok = 0; break; }
            IMSampler *s = tget(&samps, u0); im_cmd_set_sampler(c, i0, i1, s ? im_sampler_index(s) : 0); break;
        }
        case MR_TGMEM:
            if (r.len < 8) { snprintf(why, sizeof why, "short MR_TGMEM"); ok = 0; break; }
            im_cmd_set_tgmem(c, i0, (uint32_t)i1); break;
        case MR_VISIBLE_TABLE: {
            struct mr_visible_table table;
            if (r.len < sizeof table) {
                snprintf(why, sizeof why, "short MR_VISIBLE_TABLE");
                ok = 0;
                break;
            }
            memcpy(&table, d, sizeof table);
            IMFunction *owner = tget(&fns, table.owner);
            if (table.stage > IM_STAGE_KERNEL || table.slot >= 31 || table.count > MW_VISIBLE_MAX_ITEMS ||
                r.len != sizeof table + table.count * sizeof(uint32_t) ||
                (table.count ? (!table.owner || !owner) : table.owner != 0)) {
                snprintf(why, sizeof why, "invalid visible function table record");
                ok = 0;
                break;
            }
            uint32_t ordinals[MW_VISIBLE_MAX_ITEMS];
            memcpy(ordinals, d + sizeof table, table.count * sizeof(uint32_t));
            im_cmd_set_visible_table(c, (int)table.stage, (int)table.slot, owner, ordinals, table.count);
            break;
        }
        case MR_IMAGEBLOCK_SIZE: {
            struct mr_imageblock_size size;
            if (r.len != sizeof size) { snprintf(why, sizeof why, "invalid MR_IMAGEBLOCK_SIZE length"); ok = 0; break; }
            memcpy(&size, d, sizeof size);
            im_cmd_set_imageblock_size(c, size.width, size.height);
            break;
        }
        case MR_TILE_SIZE: {
            struct mr_tile_size size;
            if (r.len != sizeof size) { snprintf(why, sizeof why, "invalid MR_TILE_SIZE length"); ok = 0; break; }
            memcpy(&size, d, sizeof size);
            im_cmd_render_set_tile_size(c, size.width, size.height, size.render_width, size.render_height);
            break;
        }
        case MR_TILE_TGMEM_LEN: {
            uint32_t len;
            if (r.len != sizeof len) { snprintf(why, sizeof why, "invalid MR_TILE_TGMEM_LEN length"); ok = 0; break; }
            memcpy(&len, d, sizeof len);
            im_cmd_render_set_tile_tgmem_length(c, len);
            break;
        }
        case MR_TILE_TGMEM: {
            struct mr_tile_tgmem tg;
            if (r.len != sizeof tg) { snprintf(why, sizeof why, "invalid MR_TILE_TGMEM length"); ok = 0; break; }
            memcpy(&tg, d, sizeof tg);
            im_cmd_set_tile_tgmem(c, tg.slot, tg.length, tg.offset);
            break;
        }
        case MR_TILEPIPE: {
            if (r.len != sizeof(uint32_t)) { snprintf(why, sizeof why, "invalid MR_TILEPIPE length"); ok = 0; break; }
            IMCompute *tile = tget(&tilepipes, (uint32_t)i0);
            if (!tile) { snprintf(why, sizeof why, "tile pipeline %u is not on the host", (uint32_t)i0); ok = 0; break; }
            im_cmd_set_tile(c, tile);
            break;
        }
        case MR_DISPATCH_TILE: {
            struct mr_dispatch_tile threads;
            if (r.len != sizeof threads) { snprintf(why, sizeof why, "invalid MR_DISPATCH_TILE length"); ok = 0; break; }
            memcpy(&threads, d, sizeof threads);
            im_cmd_dispatch_tile(c, threads.x, threads.y, threads.z);
            break;
        }
        case MR_DISPATCH: {
            if (r.len < 28) { snprintf(why, sizeof why, "short MR_DISPATCH"); ok = 0; break; }
            uint32_t g[6]; int32_t th; memcpy(g, d, 24); memcpy(&th, d + 24, 4); im_cmd_dispatch(c, g[0], g[1], g[2], g[3], g[4], g[5], th); break;
        }
        case MR_RATE_MAP:
        case MR_RATE_MAP_LAYERS: {
            uint32_t layers;
            if (r.len <= sizeof layers) {
                snprintf(why, sizeof why, "invalid MR_RATE_MAP length");
                ok = 0;
                break;
            }
            memcpy(&layers, d, sizeof layers);
            if (r.kind == MR_RATE_MAP_LAYERS)
                im_cmd_render_set_rate_map_layers_data(c, d + sizeof layers, r.len - sizeof layers, layers);
            else
                im_cmd_render_set_rate_map_data(c, d + sizeof layers, r.len - sizeof layers, layers);
            break;
        }
        case MR_RENDER_LAYERS: {
            uint32_t layers;
            if (r.len != sizeof layers) { snprintf(why, sizeof why, "invalid MR_RENDER_LAYERS length"); ok = 0; break; }
            memcpy(&layers, d, sizeof layers);
            im_cmd_render_set_layers(c, layers);
            break;
        }
        case MR_RBEGIN: {
            struct mr_rbegin b;
            if (r.len < sizeof b) { snprintf(why, sizeof why, "short MR_RBEGIN"); ok = 0; break; }
            memcpy(&b, d, sizeof b);
            if (tracing > 1) fprintf(stderr, "mtlhost:   render pass: colour %u load %d store %d clear %g %g %g %g, depth %u load %d store %d clear %g\n", b.tex, b.load, b.store,
                                     b.clear[0], b.clear[1], b.clear[2], b.clear[3], b.dtex, b.dload, b.dstore, b.clear_depth);
            Tex *x = b.tex ? tget(&texs, b.tex) : NULL, *z = b.dtex ? tget(&texs, b.dtex) : NULL;
            if (b.tex && !x) { snprintf(why, sizeof why, "render pass: colour target %u is not on the host", b.tex); ok = 0; break; }
            if (im_cmd_render_begin_depth(c, x ? x->t : NULL, b.load, b.store, b.clear, z ? z->t : NULL, b.dload, b.dstore, b.clear_depth)) {
                snprintf(why, sizeof why, "render pass: %s", im_cmd_error(c) ? im_cmd_error(c) : "failed"); ok = 0; }
            break;
        }
        case MR_RCOLOR: {
            struct mr_rcolor k; if (r.len < sizeof k) { snprintf(why, sizeof why, "short MR_RCOLOR"); ok = 0; break; }
            memcpy(&k, d, sizeof k); Tex *x = tget(&texs, k.tex);
            if (!x) { snprintf(why, sizeof why, "render pass: colour attachment %d (texture %u) is not on the host", k.index, k.tex); ok = 0; break; }
            im_cmd_render_set_color(c, k.index, x->t, k.load, k.store, k.clear);
            break;
        }
        case MR_DEPTH:
            if (r.len < 8) { snprintf(why, sizeof why, "short MR_DEPTH"); ok = 0; break; }
            im_cmd_set_depth_state(c, i0, i1); break;
        case MR_STENCIL_ATT: {   /* mo-4zvmmv */
            struct mr_stencil_att k; if (r.len != sizeof k) { snprintf(why, sizeof why, "invalid MR_STENCIL_ATT length"); ok = 0; break; }
            memcpy(&k, d, sizeof k); Tex *x = tget(&texs, k.tex);
            if (!x) { snprintf(why, sizeof why, "render pass: stencil texture %u is not on the host", k.tex); ok = 0; break; }
            im_cmd_render_set_stencil(c, x->t, k.load, k.store, k.clear); break;
        }
        case MR_STENCIL: {
            struct mr_stencil k; if (r.len != sizeof k) { snprintf(why, sizeof why, "invalid MR_STENCIL length"); ok = 0; break; }
            memcpy(&k, d, sizeof k); IMStencil face[2];
            for (int i = 0; i < 2; i++) {
                if ((k.face[i].compare | k.face[i].fail | k.face[i].depth_fail | k.face[i].pass) & ~7) { snprintf(why, sizeof why, "invalid MR_STENCIL state"); ok = 0; break; }
                face[i] = (IMStencil){ k.face[i].compare, k.face[i].fail, k.face[i].depth_fail, k.face[i].pass, k.face[i].read_mask, k.face[i].write_mask };
            }
            if (ok) im_cmd_set_stencil_state(c, k.on ? &face[0] : NULL, k.on ? &face[1] : NULL);
            break;
        }
        case MR_STENCIL_REF:
            if (r.len != 8) { snprintf(why, sizeof why, "invalid MR_STENCIL_REF length"); ok = 0; break; }
            im_cmd_set_stencil_reference(c, (uint32_t)i0, (uint32_t)i1); break;
        case MR_CULL:
            if (r.len != 8) { snprintf(why, sizeof why, "invalid MR_CULL length"); ok = 0; break; }
            im_cmd_set_cull(c, i0, i1); break;
        case MR_VISIBILITY_BUF: {   /* mo-4zvmmv */
            IMBuffer *b = r.len == 4 ? tget(&bufs, (uint32_t)i0) : NULL;
            if (!b) { snprintf(why, sizeof why, "render pass: the visibility result buffer is not on the host"); ok = 0; break; }
            im_cmd_render_set_visibility(c, b); break;
        }
        case MR_VISIBILITY: {
            struct mr_visibility k; if (r.len != sizeof k) { snprintf(why, sizeof why, "invalid MR_VISIBILITY length"); ok = 0; break; }
            memcpy(&k, d, sizeof k);
            if (k.mode > 2) { snprintf(why, sizeof why, "invalid MR_VISIBILITY mode"); ok = 0; break; }
            im_cmd_set_visibility(c, (int)k.mode, k.offset); break;
        }
        case MR_VIEWPORT: {
            struct mr_viewport viewport;
            if (r.len != sizeof viewport) {
                snprintf(why, sizeof why, "invalid MR_VIEWPORT length");
                ok = 0;
                break;
            }
            memcpy(&viewport, d, sizeof viewport);
            im_cmd_set_viewport(c, viewport.x, viewport.y, viewport.width, viewport.height, viewport.near, viewport.far);
            break;
        }
        case MR_SCISSOR: {
            struct mr_scissor scissor;
            if (r.len != sizeof scissor) {
                snprintf(why, sizeof why, "invalid MR_SCISSOR length");
                ok = 0;
                break;
            }
            memcpy(&scissor, d, sizeof scissor);
            im_cmd_set_scissor(c, scissor.x, scissor.y, scissor.width, scissor.height);
            break;
        }
        case MR_DRAW: {
            if (r.len < 20) { snprintf(why, sizeof why, "short MR_DRAW"); ok = 0; break; }
            uint32_t v[4]; memcpy(v, d + 4, 16); im_cmd_draw(c, i0, v[0], v[1], v[2], v[3]); draws++; break;
        }
        case MR_DRAWIDX: {
            struct mr_drawidx x;
            if (r.len < sizeof x) { snprintf(why, sizeof why, "short MR_DRAWIDX"); ok = 0; break; }
            memcpy(&x, d, sizeof x); IMBuffer *ib = tget(&bufs, x.ibuf);
            im_cmd_draw_indexed(c, x.prim, x.count, x.type32, ib, x.off, x.instances, x.base_vertex, x.base_instance); draws++; break;
        }
        case MR_REND: im_cmd_render_end(c); break;
        case MR_RESOLVE: {   /* 10.INIX-719 */
            struct mr_resolve k; if (r.len < sizeof k) { snprintf(why, sizeof why, "short MR_RESOLVE"); ok = 0; break; }
            memcpy(&k, d, sizeof k); Tex *x = tget(&texs, k.tex);
            if (!x) { snprintf(why, sizeof why, "render pass: resolve texture %u is not on the host", k.tex); ok = 0; break; }
            if (k.index < 0) { if (im_cmd_render_set_depth_resolve(c, x->t, k.filter)) { snprintf(why, sizeof why, "%s", im_cmd_error(c) ? im_cmd_error(c) : "depth resolve"); ok = 0; } }
            else im_cmd_render_set_resolve(c, k.index, x->t);
            break;
        }
        case MR_DISPATCHIND: {
            struct mr_dispatchind k;
            if (r.len < sizeof k) { snprintf(why, sizeof why, "short MR_DISPATCHIND"); ok = 0; break; }
            memcpy(&k, d, sizeof k); IMBuffer *b = tget(&bufs, k.buf);
            if (!b) { snprintf(why, sizeof why, "indirect dispatch: buffer %u is not on the host", k.buf); ok = 0; break; }
            im_cmd_dispatch_indirect(c, b, k.off, k.t[0], k.t[1], k.t[2]); break;
        }
        case MR_DRAWIND: {
            struct mr_drawind k;
            if (r.len < sizeof k) { snprintf(why, sizeof why, "short MR_DRAWIND"); ok = 0; break; }
            memcpy(&k, d, sizeof k); IMBuffer *b = tget(&bufs, k.buf);
            if (!b) { snprintf(why, sizeof why, "indirect draw: buffer %u is not on the host", k.buf); ok = 0; break; }
            im_cmd_draw_indirect(c, k.prim, b, k.off); draws++; break;
        }
        case MR_DRAWIDXIND: {
            struct mr_drawidxind k;
            if (r.len < sizeof k) { snprintf(why, sizeof why, "short MR_DRAWIDXIND"); ok = 0; break; }
            memcpy(&k, d, sizeof k); IMBuffer *ib = tget(&bufs, k.ibuf), *ab = tget(&bufs, k.abuf);
            if (!ib || !ab) { snprintf(why, sizeof why, "indexed indirect draw: buffer %u or %u is not on the host", k.ibuf, k.abuf); ok = 0; break; }
            im_cmd_draw_indexed_indirect(c, k.prim, k.type32, ib, k.ioff, ab, k.aoff); draws++; break;
        }
        case MR_BLENDC: {
            if (r.len < 16) { snprintf(why, sizeof why, "short MR_BLENDC"); ok = 0; break; }
            float k[4]; memcpy(k, d, 16); im_cmd_set_blend_color(c, k[0], k[1], k[2], k[3]); break;
        }
        default: snprintf(why, sizeof why, "unknown record %u", r.kind); ok = 0;
        }
        if (ok && im_cmd_error(c)) { snprintf(why, sizeof why, "%s", im_cmd_error(c)); ok = 0; }
    }
    if (ok && im_cmd_commit(c)) { snprintf(why, sizeof why, "commit: %s", im_cmd_error(c) ? im_cmd_error(c) : "failed"); ok = 0; }
    im_cmd_release(c);
    if (!ok) { free(rb); free(rt); return fail("%s", why); }
    for (size_t i = 0; i < nrb; i++) {
        IMBuffer *b = tget(&bufs, rb[i]); size_t len = im_buffer_length(b);
        struct mw_rec r = { MR_BUF, 0, 8 + len }; uint32_t hd[2] = { rb[i], 0 };
        put(&r, sizeof r); put(hd, 8); put(im_buffer_contents(b), len);
    }
    for (size_t i = 0; i < nrt; i++) {
        Tex *x = tget(&texs, rt[i]); size_t len = tex_bytes(x);
        struct mw_rec r = { MR_TEX, 0, 8 + len }; uint32_t hd[2] = { rt[i], 0 };
        put(&r, sizeof r); put(hd, 8);
        size_t at = outn;
        if (outn + len > outcap) { outcap = (outn + len) * 2 + 4096; out = realloc(out, outcap); }
        if (tex_xfer(x, out + at, 0)) {
            uint32_t id = rt[i];
            free(rb); free(rt); outn = 0;
            return fail("texture %u readback failed", id);
        }
        outn = at + len;
    }
    free(rb); free(rt);
    if (tracing && draws) fprintf(stderr, "mtlhost: completed %u draws\n", draws);
    return reply(0);
}

static uint64_t frame_limit(uint32_t op)
{
    switch (op) {
    case MW_HELLO: return 0;
    case MW_CPIPE: return 2 * sizeof(uint32_t);
    case MW_TILEPIPE: return sizeof(struct mw_tilepipe);
    case MW_NEWBUF: return 16;
    case MW_NEWTEX: return sizeof(struct mw_tex);
    case MW_NEWTEX_SWIZZLE: return sizeof(struct mw_tex_swizzle);
    case MW_NEWSAMP: return sizeof(struct mw_samp);
    case MW_STITCH_FN: return sizeof(struct mw_stitch_fn) + MW_STITCH_MAX_ITEMS * sizeof(uint32_t);
    case MW_VISIBLE_FN: return sizeof(struct mw_stitch_fn) + MW_VISIBLE_MAX_ITEMS * sizeof(uint32_t);
    case MW_VISIBLE_CAPS: case MW_COMPOSITOR_CAPS: return 0;
    case MW_STITCH_LIB: return MW_STITCH_LIB_MAX_BYTES;
    case MW_LIB: return 256u * 1024 * 1024;
    case MW_RUN: return UINT64_C(16) * 1024 * 1024 * 1024;
    case MW_FREE: return 16u * 1024 * 1024;
    case MW_FN: case MW_FN_V2: return 256u * 1024;
    default: return 64u * 1024;   /* render tables, metadata and unknown opcodes */
    }
}

enum { CLIENT_GONE, DEVICE_LOST, BAD_FRAME };

static int serve(void)
{
    static char *buf; static size_t cap;
    for (;;) {
        struct mw_hdr h;
        if (rd(&h, sizeof h)) return CLIENT_GONE;
        if (h.len > frame_limit(h.op) || h.len > SIZE_MAX) {
            fail("request %u exceeds frame limit", h.op);
            return BAD_FRAME;
        }
        if (h.len > cap) {
            char *next = realloc(buf, h.len);
            if (!next) { fail("cannot allocate request %u", h.op); return BAD_FRAME; }
            buf = next;
            cap = h.len;
        }
        if (h.len && rd(buf, h.len)) return CLIENT_GONE;
        if (tracing) fprintf(stderr, "mtlhost: op %u, %llu bytes\n", h.op, (unsigned long long)h.len);
        int e;
        switch (h.op) {
        case MW_HELLO: put(im_device_name(dev), strlen(im_device_name(dev))); e = reply(0); break;
        case MW_LIB: e = op_lib(buf, h.len); break;
        case MW_STITCH_LIB: e = op_stitch_lib(buf, h.len); break;
        case MW_STITCH_FN: e = op_link_stage(buf, h.len, 0); break;
        case MW_VISIBLE_FN: e = op_link_stage(buf, h.len, 1); break;
        case MW_VISIBLE_CAPS: {
            uint32_t caps = im_device_visible_stages(dev) | MW_VISIBLE_CAP_LINK_NAMES | MW_CAP_RATE_MAP_PASS | MW_CAP_LAYERED_RATE_MAP;
            put(&caps, sizeof caps);
            e = reply(0);
            break;
        }
        case MW_COMPOSITOR_CAPS: {
            uint32_t caps = MW_COMPOSITOR_CAP_STENCIL | MW_COMPOSITOR_CAP_VISIBILITY;
            if (im_device_has_tile_shaders(dev)) caps |= MW_COMPOSITOR_CAP_TILE;
            if (im_device_has_simdgroup(dev)) caps |= MW_COMPOSITOR_CAP_SIMDGROUP;
            if (im_device_has_simd_shuffle(dev)) caps |= MW_COMPOSITOR_CAP_SHUFFLE;
            put(&caps, sizeof caps);
            e = reply(0);
            break;
        }
        case MW_FN: e = op_fn(buf, h.len, 0); break;
        case MW_FN_V2: e = op_fn(buf, h.len, 1); break;
        case MW_FNMETA: e = op_fnmeta(buf, h.len); break;
        case MW_CPIPE: e = op_cpipe(buf, h.len); break;
        case MW_TILEPIPE: e = op_tilepipe(buf, h.len); break;
        case MW_RPIPE: e = op_rpipe(buf, h.len, 0); break;
        case MW_RPIPE_BLEND: e = op_rpipe(buf, h.len, 1); break;
        case MW_NEWBUF: e = op_newbuf(buf, h.len); break;
        case MW_NEWTEX: case MW_NEWTEX_SWIZZLE: e = op_newtex(buf, h.len, h.op == MW_NEWTEX_SWIZZLE); break;
        case MW_NEWSAMP: e = op_newsamp(buf, h.len); break;
        case MW_FREE: free_ids(buf, h.len); e = reply(0); break;
        case MW_RUN: e = op_run(buf, h.len); break;
        default: e = fail("unknown request %u", h.op);
        }
        if (im_device_status(dev) != IM_DEVICE_OK) { fprintf(stderr, "mtlhost: the Vulkan device timed out or was lost; stopping\n"); return DEVICE_LOST; }
        if (e) return CLIENT_GONE;
    }
}

int main(int argc, char **argv)
{
    int translate = argc > 1 && !strcmp(argv[1], "--translate");
    if (argc < 2 + translate) { fprintf(stderr, "usage: mtlhost DIR [-1]\n       mtlhost --translate FILE.metallib...\n"); return 2; }
    signal(SIGPIPE, SIG_IGN);
    tracing = getenv("INIX_MTLHOST_TRACE") ? atoi(getenv("INIX_MTLHOST_TRACE")) : 0;
    char err[1024] = "";
    dev = im_device_create(err, sizeof err);
    if (!dev) { fprintf(stderr, "mtlhost: no Vulkan device: %s\n", err); return 1; }
    if (translate) return translate_files(argv + 2);
    char req[4096], resp[4096];
    snprintf(req, sizeof req, "%s/req", argv[1]); snprintf(resp, sizeof resp, "%s/resp", argv[1]);
    mkdir(argv[1], 0700);
    unlink(req); unlink(resp);
    if (mkfifo(req, 0600) || mkfifo(resp, 0600)) { perror("mtlhost: mkfifo"); return 1; }
    fprintf(stderr, "mtlhost: %s on %s\n", argv[1], im_device_name(dev));
    int once = argc > 2 && !strcmp(argv[2], "-1");
    do {
        rfd = open(req, O_RDONLY); wfd = open(resp, O_WRONLY);
        if (rfd < 0 || wfd < 0) { perror("mtlhost: open"); return 1; }
        if (tracing) fprintf(stderr, "mtlhost: client connected\n");
        int e = serve();
        close(rfd); close(wfd);
        if (e == DEVICE_LOST) return 1;
        /* The next client numbers its objects from 1 again. */
        for (size_t i = 0; i < bufs.n; i++) if (bufs.v[i]) { im_buffer_release(bufs.v[i]); bufs.v[i] = NULL; }
        for (size_t i = 0; i < texs.n; i++) if (texs.v[i]) { Tex *x = texs.v[i]; im_texture_release(x->t); free(x); texs.v[i] = NULL; }
        for (size_t i = 0; i < samps.n; i++) if (samps.v[i]) { im_sampler_release(samps.v[i]); samps.v[i] = NULL; }
        for (size_t i = 0; i < cpipes.n; i++) { im_compute_release(cpipes.v[i]); cpipes.v[i] = NULL; }
        for (size_t i = 0; i < tilepipes.n; i++) { im_compute_release(tilepipes.v[i]); tilepipes.v[i] = NULL; }
        for (size_t i = 0; i < rpipes.n; i++) if (rpipes.v[i]) {
            RPipe *p = rpipes.v[i]; im_render_release(p->r); free(p); rpipes.v[i] = NULL;
        }
        for (size_t i = 0; i < fns.n; i++) { im_function_release(fns.v[i]); fns.v[i] = NULL; }
        for (size_t i = 0; i < libs.n; i++) if (libs.v[i]) {
            im_library_discard_stitch_data(libs.v[i]); libs.v[i] = NULL;
        }
        if (tracing) fprintf(stderr, "mtlhost: client gone\n");
        /* A rejected frame can leave bytes in the old FIFO. */
        if (e == BAD_FRAME && !once) {
            unlink(req); unlink(resp);
            if (mkfifo(req, 0600) || mkfifo(resp, 0600)) { perror("mtlhost: mkfifo"); return 1; }
        }
    } while (!once);
    unlink(req); unlink(resp);
    return 0;
}
