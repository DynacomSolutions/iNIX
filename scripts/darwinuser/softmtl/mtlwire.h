/* 10.INIX-710: the wire between softmtl (a Darwin process under dxrun) and mtlhost (a Linux process on the 4.INIX-598 Vulkan runtime).
 *
 * Transport: two FIFOs in one host directory, DIR/req (softmtl writes) and DIR/resp (mtlhost writes). Both ends are little-endian 64-bit, so
 * the structures below are sent as they are. A request is struct mw_hdr and LEN payload bytes; a reply is struct mw_rep and LEN payload bytes.
 * One request is answered before the next is sent (softmtl holds a lock across the pair).
 *
 * Objects are named by ids that softmtl hands out (one counter per kind, from 1). Buffers, textures and samplers are made on the host when
 * softmtl makes them, so a buffer's gpuAddress is its Vulkan device address and a texture's gpuResourceID is its bindless handle: argument
 * buffers written on the Darwin side then hold values the translated shaders read (the 4.INIX-598 memory model).
 *
 * Buffer and texture contents live on the Darwin side. MW_RUN carries the contents of every resource a run reads or writes (MR_BUF, MR_TEX
 * records), then the commands; the reply carries the same records with the contents after the run. */
#ifndef MTLWIRE_H
#define MTLWIRE_H
#include <stdint.h>

struct mw_hdr { uint32_t op, pad; uint64_t len; };
struct mw_rep { int32_t status, pad; uint64_t len; };   /* status 0 ok; else the payload is an error text */

enum {
    MW_HELLO = 1,   /* -> device name */
    MW_LIB,         /* u32 id, metallib bytes -> function count; error text when the library cannot be read */
    MW_FN,          /* struct mw_fn, mw_const[n], name -> struct mw_fninfo, mw_argbuf[n], i32 narg, mw_fnarg[narg], i32 nmem, mw_fnmember[nmem] (10.INIX-715) */
    MW_CPIPE,       /* u32 id, u32 fn -> u32 max threads */
    MW_RPIPE,       /* struct mw_rpipe, mw_attr[nattr], mw_layout[nlayout] */
    MW_NEWBUF,      /* u32 id, u32 pad, u64 length -> u64 device address */
    MW_NEWTEX,      /* struct mw_tex -> struct mw_tex_reply */
    MW_NEWSAMP,     /* struct mw_samp -> u32 bindless index */
    MW_FREE,        /* u32 kind, u32 id, repeated */
    MW_RUN,         /* records (struct mw_rec, data), in order -> MR_BUF and MR_TEX records with the contents after the run */
    MW_FNMETA,      /* u32 lib, name -> text: the function's "fconst INDEX TYPE NAME", "vattr LOCATION TYPE NAME", "marg KIND SLOT SIZE ACCESS TYPE NAME" and
                       "mmember SLOT DEPTH OFFSET SIZE COUNT TYPE NAME" lines (air2spv.py meta_lines), also for a refused one (10.INIX-715) */
    MW_RPIPE_BLEND,  /* MW_RPIPE payload followed by mw_blend[7] for attachments 1-7 */
    MW_FN_V2,       /* MW_FN with mw_argbuf_v2 records in the reply */
    MW_STITCH_LIB,  /* struct mw_stitch_lib, u32 function ids[nfn], graph records[ngraph] -> empty */
    MW_STITCH_FN,   /* struct mw_stitch_fn, u32 stitched function ids[nfn] -> empty */
    MW_TILEPIPE = 16, /* struct mw_tilepipe -> empty */
    MW_VISIBLE_FN = 17, /* struct mw_stitch_fn, u32 linked visible function ids[nfn] -> empty */
    MW_VISIBLE_CAPS = 18, /* -> u32 capabilities (bit 0 vertex, 1 fragment, 2 kernel) */
    MW_NEWTEX_SWIZZLE, /* struct mw_tex_swizzle -> struct mw_tex_reply */
    MW_COMPOSITOR_CAPS = 20, /* -> u32 capabilities */
};

enum {
    MW_COMPOSITOR_CAP_TILE = 1u << 0,
    MW_COMPOSITOR_CAP_SIMDGROUP = 1u << 1,
    MW_COMPOSITOR_CAP_SHUFFLE = 1u << 2,
    MW_COMPOSITOR_CAP_STENCIL = 1u << 3,   /* mo-4zvmmv: MR_STENCIL_ATT to MR_CULL */
    MW_COMPOSITOR_CAP_VISIBILITY = 1u << 4,   /* MR_VISIBILITY_BUF and MR_VISIBILITY */
};

enum { MW_SECONDARY_COLORS = 7 };
enum { MW_FREE_STITCH_STAGE = 3, MW_FREE_TILE_PIPELINE = 4, MW_FREE_COMPUTE_PIPELINE = 5, MW_FREE_RENDER_PIPELINE = 6 };   /* kinds 0, 1, 2 are buffer, texture, sampler */

/* A graph record is mw_stitch_graph, name bytes (no terminator), then nnodes records.
 * Each node is mw_stitch_node followed by nargs u32 value references. A value is an
 * earlier node index, or an input index with MW_STITCH_INPUT set. Output is a node
 * index or MW_STITCH_VOID. Control dependencies are encoded by the node order. */
enum { MW_VISIBLE_CAP_LINK_NAMES = 1u << 3, MW_CAP_RATE_MAP_PASS = 1u << 4, MW_CAP_LAYERED_RATE_MAP = 1u << 5 };

enum { MW_STITCH_MAX_ITEMS = 1024, MW_STITCH_MAX_NAME = 255, MW_VISIBLE_MAX_ITEMS = 1024 };
#define MW_STITCH_LIB_MAX_BYTES (64u * 1024 * 1024)
#define MW_STITCH_INPUT UINT32_C(0x80000000)
#define MW_STITCH_VOID UINT32_MAX
struct mw_stitch_lib { uint32_t id, nfn, ngraph; };
struct mw_stitch_graph { uint32_t name_len, nnodes, output; };
struct mw_stitch_node { uint32_t fn, nargs; };   /* fn indexes the descriptor's functions */
struct mw_stitch_fn { uint32_t id, stage, nfn; };

struct mw_const { int32_t index; uint32_t bits; char name[64]; uint32_t more[3]; };   /* index -1: by name */
/* If alias_len is nonzero, the function name is followed by alias_len link-name bytes. */
struct mw_fn { uint32_t id, lib, nconst, alias_len; };
struct mw_fninfo { int32_t type, nargbuf; };                         /* type: MTLFunctionType raw value */
/* 10.INIX-715: after the mw_argbuf records, an i32 count and that many mw_fnarg: the function's [[buffer]], [[texture]], [[sampler]] and
 * [[threadgroup]] arguments as the translator reflects them (kind as inixmtl.h IM_ARG_*), for the pipeline reflection softmtl hands out */
struct mw_fnarg { int32_t kind, slot, size, unused; char access[16]; char type[64]; char name[64]; };
/* then an i32 count and that many mw_fnmember: the struct members of its buffer arguments, depth first */
struct mw_fnmember { int32_t slot, depth, offset, size, count, unused; char type[48]; char name[64]; };   /* size: of one element; count: array length, 0 for none */
enum { MW_ARGBUF_ENTRIES = 32, MW_ARGBUF_V2_ENTRIES = 64 };
struct mw_argbuf { int32_t slot, length, nid, pad; int32_t ids[MW_ARGBUF_ENTRIES], offs[MW_ARGBUF_ENTRIES], kinds[MW_ARGBUF_ENTRIES]; };
struct mw_argbuf_v2 { int32_t slot, length, nid, pad; int32_t ids[MW_ARGBUF_V2_ENTRIES], offs[MW_ARGBUF_V2_ENTRIES], kinds[MW_ARGBUF_V2_ENTRIES]; };

struct mw_tilepipe { uint32_t id, fn, format, samples, matches_size; };

struct mw_blend { int32_t set, enabled, rgb_op, alpha_op, src_rgb, dst_rgb, src_alpha, dst_alpha, mask; };   /* = IMBlend */
struct mw_rpipe { uint32_t id, vfn, ffn; int32_t color, depth, rasterize; struct mw_blend blend; uint32_t nattr, nlayout; };
struct mw_attr { uint32_t loc; int32_t vkfmt; uint32_t off, buf; };
struct mw_layout { uint32_t buf, stride; int32_t per_instance, pad; };

/* 10.INIX-714: LEVELS mip levels; PARENT non-zero makes the texture a view of that host texture (a root, never a view) over levels [level0, level0 + levels)
 * and slices [slice0, slice0 + nslices), in pixel format FMT and type TYPE (newTextureViewWithPixelFormat:textureType:levels:slices:) */
struct mw_tex { uint32_t id; int32_t fmt, type, w, h, d, layers, usage, levels, samples; uint32_t parent; int32_t level0, slice0, nslices; };
struct mw_tex_swizzle { struct mw_tex texture; uint8_t channels[4]; };
struct mw_tex_reply { uint64_t handle; };   /* low 32 bits are the bindless index */
struct mw_samp { uint32_t id; int32_t minf, magf, mipf, s, t, r, normalized; };

struct mw_rec { uint32_t kind, pad; uint64_t len; };
enum {
    MR_BUF = 1,     /* u32 id, u32 pad, contents */
    MR_TEX,         /* u32 id, u32 pad, every level of every slice, rows packed (w * bytes per pixel at that level), slice-major (10.INIX-714); root textures only */
    MR_CPIPE,       /* u32 pipeline */
    MR_SETBUF,      /* i32 stage, i32 slot, u32 buffer (0: none), u32 pad, u64 offset */
    MR_BYTES,       /* i32 stage, i32 slot, bytes */
    MR_SETTEX,      /* i32 stage, i32 slot, u32 texture */
    MR_SETSAMP,     /* i32 stage, i32 slot, u32 sampler */
    MR_TGMEM,       /* i32 slot, u32 length */
    MR_DISPATCH,    /* u32 g[3], t[3], i32 threads (1: g counts threads) */
    MR_RBEGIN,      /* struct mr_rbegin */
    MR_RPIPE,       /* u32 pipeline */
    MR_DEPTH,       /* i32 compare, i32 write */
    MR_DRAW,        /* i32 prim, u32 start, count, instances, base instance */
    MR_DRAWIDX,     /* struct mr_drawidx */
    MR_REND,        /* (nothing) */
    MR_VBUF,        /* i32 slot, u32 buffer, u64 offset */
    MR_BLENDC,      /* float rgba[4] */
    MR_RCOLOR,      /* struct mr_rcolor: colour attachment 1-7 of the next MR_RBEGIN (10.INIX-714) */
};
/* stages as inixmtl.h: 0 vertex 1 fragment 2 kernel */
struct mr_rbegin { uint32_t tex;   /* 0: no attachment 0 (then an MR_RCOLOR gave one) */ int32_t load, store, pad; double clear[4]; uint32_t dtex; int32_t dload, dstore, pad2; double clear_depth; };
struct mr_rcolor { int32_t index; uint32_t tex; int32_t load, store; double clear[4]; };
struct mr_drawidx { int32_t prim; uint32_t count; int32_t type32; uint32_t ibuf; uint64_t off; uint32_t instances; int32_t base_vertex; uint32_t base_instance, pad; };

/* 10.INIX-719: multisample resolves and indirect work, numbered apart from the records above */
enum {
    MR_RESOLVE = 40,   /* struct mr_resolve, before the MR_RBEGIN of its pass */
    MR_DISPATCHIND,    /* struct mr_dispatchind: MTLDispatchThreadgroupsIndirectArguments in a buffer */
    MR_DRAWIND,        /* struct mr_drawind: MTLDrawPrimitivesIndirectArguments in a buffer */
    MR_DRAWIDXIND,     /* struct mr_drawidxind: MTLDrawIndexedPrimitivesIndirectArguments in a buffer */
    MR_IMAGEBLOCK_SIZE = 44, /* struct mr_imageblock_size: dimensions for subsequent compute dispatches */
    MR_TILE_SIZE = 45,       /* struct mr_tile_size before MR_RBEGIN */
    MR_TILEPIPE = 46,        /* u32 tile pipeline */
    MR_DISPATCH_TILE = 47,   /* struct mr_dispatch_tile */
    MR_VISIBLE_TABLE = 48,   /* struct mr_visible_table, u32 ordinals[count] */
    MR_SCISSOR = 49,         /* struct mr_scissor inside a render pass */
    MR_RATE_MAP = 50,        /* u32 layer, then rate_map.h parameter bytes, before MR_RBEGIN */
    MR_VIEWPORT = 51,        /* struct mr_viewport inside a render pass */
    MR_RATE_MAP_LAYERS = 52, /* u32 layer count, then rate_map.h parameter bytes, before MR_RBEGIN */
    MR_RENDER_LAYERS = 53,   /* u32 layer count before MR_RBEGIN (non-rate-map layered pass) */
    MR_TILE_TGMEM_LEN = 54,  /* u32 length before MR_RBEGIN (persistent tile threadgroupMemoryLength) */
    MR_TILE_TGMEM = 55,      /* struct mr_tile_tgmem inside a render pass */
    MR_STENCIL_ATT = 56,     /* struct mr_stencil_att before MR_RBEGIN */
    MR_STENCIL = 57,         /* struct mr_stencil inside a render pass */
    MR_STENCIL_REF = 58,     /* u32 front, back inside a render pass */
    MR_CULL = 59,            /* i32 MTLCullMode, MTLWinding inside a render pass */
    MR_VISIBILITY_BUF = 60,  /* u32 buffer before MR_RBEGIN: the pass's visibilityResultBuffer */
    MR_VISIBILITY = 61,      /* struct mr_visibility inside a render pass */
};
struct mr_viewport { double x, y, width, height, near, far; };
struct mr_stencil_att { uint32_t tex; int32_t load, store; uint32_t clear; };
struct mr_stencil { int32_t on, pad; struct { int32_t compare, fail, depth_fail, pass; uint32_t read_mask, write_mask; } face[2]; };   /* front, back, with Metal's numbers */
struct mr_visibility { uint32_t mode, pad; uint64_t offset; };   /* MTLVisibilityResultMode */
struct mr_scissor { uint32_t x, y, width, height; };
struct mr_resolve { int32_t index; uint32_t tex; int32_t filter, pad; };   /* index 0-7: colour attachment; -1: depth, FILTER an MTLMultisampleDepthResolveFilter */
struct mr_dispatchind { uint32_t buf, pad; uint64_t off; uint32_t t[3], pad2; };
struct mr_drawind { int32_t prim; uint32_t buf; uint64_t off; };
struct mr_imageblock_size { uint32_t width, height; };
struct mr_tile_size { uint32_t width, height, render_width, render_height; };
/* The owner is the MW_VISIBLE_FN result. Ordinals are one-based in that request's function list.
 * Zero is an empty slot. An owner and count of zero clear the binding. */
struct mr_visible_table { uint32_t stage, slot, owner, count; };
struct mr_dispatch_tile { uint32_t x, y, z; };
struct mr_tile_tgmem { int32_t slot; uint32_t length, offset; };
struct mr_drawidxind { int32_t prim, type32; uint32_t ibuf, abuf; uint64_t ioff, aoff; };

#endif
