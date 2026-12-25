/* 4.INIX-598: Metal runtime over Vulkan 1.3 (C core). See inixmtl.h and docs/research/inix-598-metal-on-linux.md.
 *
 * Model, shared with scripts/metal-linux/air2spv.py:
 *  - one global bindless descriptor set: binding 0 sampled images, 1 samplers, 2 storage images; handles hold an index and format flags;
 *  - every buffer has a 64-bit device address (bufferDeviceAddress); a draw or dispatch writes one table per stage (181 x u64: 31 buffers, 128 textures,
 *    16 samplers, two for the translator's safety modes, the address of the tables of Apple's float functions, then two for the bounds clamp and one for visible-call errors) into an upload buffer and passes its address in push constants (offset 0 vertex/kernel/object, 8 fragment, 16 mesh), plus the grid size;
 *  - pipelines are specialised when they are first used: threads per threadgroup, threadgroup memory and function constants are specialisation constants;
 *  - images stay in VK_IMAGE_LAYOUT_GENERAL; every command is followed by a full memory barrier (Metal's default hazard tracking, kept simple);
 *  - the viewport is flipped (negative height) so Metal's normalised device coordinates map to the same pixels;
 *  - 4.INIX-649, INIX_MTL_BOUNDS=1 (off by default): every buffer is placed in one arena of INIX_MTL_BOUNDS_MB MiB (default 256), and the translator clamps each device and constant
 *    access into it (air2spv.py: INIX_AIR_BOUNDS), so a bad address cannot page-fault the GPU. A buffer that does not fit is refused. INIX_MTL_BOUNDS=2 also reports clamped accesses.
 */
#define _GNU_SOURCE
#include "inixmtl.h"
#include "rate_map.h"
#include <vulkan/vulkan.h>
#include <errno.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <pthread.h>
#include <unistd.h>
#include <zlib.h>

#define SLOT_TEX 31
#define SLOT_SMP 159
#define SLOT_FLAGS 175
#define SLOT_WINDOW 176
#define SLOT_MATH 177   /* address of the tables of Apple's float functions (applef32.bin.z, 4.INIX-646), on double-capable devices */
#define SLOT_LO 178
#define SLOT_HI 179
#define SLOT_VISIBLE_ERROR 180
#define SLOT_TILE_TGMEM 181
#define SLOT_TILE_TGMEM_STRIDE 182
#define SLOT_TILE_TGMEM_OFF 183
#define TABLE_SLOTS 191
#define MATH_BYTES 0x1020000u
#define BOUNDS_GUARD 256u   /* SLOT_HI is the arena end minus this, more than the widest single access the translator emits; the first and last BOUNDS_GUARD bytes of the arena are never allocated */
#define SPEC_WG 0x40000000u
#define SPEC_TG_WORDS 0x40000010u
#define SPEC_TG_BASE 0x40000020u
#define SPEC_CSMP 0x40000040u
#define SPEC_FCVEC 0x40020000u   /* +4*index+k (k 1-3): word k of a uint4 function constant (air2spv.py: SPEC_FCVEC) */
#define SPEC_FCDEF 0x40010000u   /* +index: the pipeline has a value for function constant index (air2spv.py: SPEC_FCDEF) */
#define SPEC_A8_TARGETS 0x40000088u   /* bit i selects an alpha-only colour attachment */
#define SPEC_UNORM8 0x40000060u
#define SPEC_RTREAD 0x40000061u
#define SPEC_UNORM8X 0x40000080u   /* +i: SPEC_UNORM8 for colour attachment i (1-7) */
#define SLOT_BLENDK (SLOT_TEX + 125)   /* blend colour address, and the attachment as a storage image, for a pipeline that blends in the shader (air2spv.py: shader_blend) */
#define SLOT_BLENDIMG (SLOT_TEX + 126)
#define SPEC_SHBLEND 0x40000062u
#define SPEC_SAMPLES 0x40000063u   /* 10.INIX-717: samples per pixel of the pass (air2spv.py: get_num_samples) */
#define SLOT_TESSF (SLOT_TEX + 125)   /* vertex table, tessellation draws: factor buffer address, patchStart | instance stride << 32, baseInstance (air2spv.py: SLOT_TESS*) */
#define SLOT_TESSP (SLOT_TEX + 126)
#define SLOT_TESSB (SLOT_TEX + 127)
#define SPEC_TESS 0x40000070u          /* generated control shader: +0 partition, +1 max factor (float bits), +2 step function */
#define SPEC_RTREADALL 0x40000064u    /* 10.INIX-719: the fragment function reads colour attachments other than 0 (air2spv.py: render_target_input_any) */
#define SPEC_IMAGEBLOCK 0x40000066u   /* +0 width, +1 height (air2spv.py: imageblock_dims) */
#define SPEC_GEN_XOR 0x40000065u      /* 11.INIX-950: top two bits shared by device buffer addresses, XOR-ed with GEN_TAG (air2spv.py: gen_xor_spec) */
#define SLOT_RTREADALL (SLOT_TEX + 117)   /* +k: the copy of colour attachment k */
#define SLOT_RTREAD (SLOT_TEX + 127)   /* the copy of the attachment a programmable-blending fragment function reads (air2spv.py keeps the same slot) */
#define MAX_TEX 4096
#define MAX_LEVEL_VIEWS 16   /* Storage descriptor for mip L of texture I: I + L * MAX_TEX (air2spv.py: LEVEL_STRIDE). */
#define MAX_SMP 256
#define UPLOAD_CHUNK (1u << 20)

#ifndef VK_KHR_COMPUTE_SHADER_DERIVATIVES_EXTENSION_NAME
#define VK_KHR_COMPUTE_SHADER_DERIVATIVES_EXTENSION_NAME "VK_KHR_compute_shader_derivatives"
#endif

#ifndef INIX_MATH_TABLE
#define INIX_MATH_TABLE "scripts/metal-linux/runtime/applef32.bin.z"
#endif
#ifndef INIX_AIR2SPV
#define INIX_AIR2SPV "scripts/metal-linux/air2spv.py"
#endif

static void seterr(char *err, size_t n, const char *fmt, ...) {
    if (!err || !n) return;
    va_list ap; va_start(ap, fmt); vsnprintf(err, n, fmt, ap); va_end(ap);
}

struct IMDevice {
    VkInstance inst; VkPhysicalDevice phys; VkDevice dev; VkQueue queue; uint32_t qfam;
    VkPhysicalDeviceMemoryProperties mem;
    uint32_t max_compute_shared_memory;
    VkPhysicalDeviceLimits limits;
    VkDescriptorSetLayout tile_dsl;
    VkPipelineLayout tile_layout;
    VkCommandPool pool;
    VkDescriptorSetLayout dsl; VkDescriptorPool dpool; VkDescriptorSet set; VkPipelineLayout layout;
    char name[300]; uint32_t subgroup; int mesh; int cpu, float64; int tess;
    VkBool32 shader_int8;
    int aniso;                                  /* samplerAnisotropy (10.INIX-714) */
    int bary;                                   /* VK_KHR_fragment_shader_barycentric (10.INIX-717) */
    int stencil_export;                         /* VK_EXT_shader_stencil_export: [[stencil]] fragment outputs (10.INIX-719) */
    int depth_resolve;                          /* 10.INIX-719: supportedDepthResolveModes (VkResolveModeFlagBits) */
    int independent_blend;
    int sample_rate_shading;
    int visibility, visibility_count;           /* mo-4zvmmv: occlusion queries, and those that count samples */
    int shader_resolve;
    VkPipeline rgba8_resolve_pipeline, rgba16f_resolve_pipeline;
    VkPipeline tile_msaa_extract_pipeline;
    VkShaderModule tile_msaa_scatter_vs, tile_msaa_scatter_fs;
    struct { VkFormat fmt; uint32_t samples; VkPipeline p; } tile_msaa_scatter[16];
    int ntile_msaa_scatter;
    int compute_derivatives;
    int compute_derivatives_nv;
    VkBool32 resource_min_lod;
    VkBool32 denorm_preserve_16, denorm_preserve_64;
    int interlock;                              /* fragment shader pixel interlock: blending in the shader, in Apple's arithmetic (INIX_MTL_SHADER_BLEND=0 turns it off) */
    VkSubgroupFeatureFlags compute_subgroup_ops;
    int subgroup_float16_shuffle;
    int simd32;                                 /* compute subgroups can be made 32 wide, the width of a simdgroup on Apple's GPUs */
    int coopmat;                                /* 4.INIX-644: half simdgroup_matrix multiplies as 16x16x16 cooperative-matrix tiles (opt-in, INIX_MTL_COOPMAT=1; not Apple's rounding) */
    uint8_t tex_used[MAX_TEX]; uint8_t smp_used[MAX_SMP]; struct IMSampler *smp[MAX_SMP];
    uint8_t tex_unorm8[MAX_TEX]; uint8_t smp_linear[MAX_SMP];
    uint8_t tex_srgbw[MAX_TEX];
    uint8_t tex_a8[MAX_TEX];
    uint16_t tex_swizzle[MAX_TEX];  /* Bits 36–47 of the texture handle: four Metal selectors, XORed with identity. */
    uint8_t tex_f16u[MAX_TEX];    /* 11.INIX-722: bit 34 of a bound texture handle: RGBA16Float texture with an RGBA16Uint sampled view at index + MAX_TEX */
    struct IMBuffer *zero;        /* 10.INIX-715: ZERO_BUF zeroed bytes, the buffer an unbound buffer argument reads (see unbound) */   /* 10.INIX-715: bit 33 of a bound texture handle: an sRGB texture written through a unorm storage view (air2spv.py: srgb_storage) */   /* 4.INIX-647: bit 32 of a bound texture or sampler handle (air2spv.py: apple_linear) */
    PFN_vkCmdDrawMeshTasksEXT draw_mesh;
    uint64_t fence_ns; int status;              /* the longest a submit may run (INIX_MTL_FENCE_TIMEOUT_MS) and IM_DEVICE_* */
    int bounds;                                 /* INIX_MTL_BOUNDS: 0 off, 1 on, 2 on and reporting; then every buffer is in the arena below */
    VkBuffer arena_buf; VkDeviceMemory arena_mem; char *arena_map; uint64_t arena_addr, arena_size; uint32_t arena_type;
    pthread_mutex_t arena_lock; int nfree, capfree; struct { uint64_t off, len; } *freel;   /* free ranges of the arena, sorted by offset */
    VkBool32 vertex_atomics, fragment_atomics;
    struct IMBuffer *math;                      /* Apple's float-function tables, loaded with the first command buffer (SLOT_MATH) */
    uint32_t gen_xor;                           /* 11.INIX-950: top two bits shared by buffer addresses on this device (0 on low-half, 3 on RADV/ANV) */
};

struct IMBuffer { IMDevice *d; VkBuffer buf; VkDeviceMemory mem; void *map; size_t len; uint64_t addr; uint64_t aoff, alen; };   /* aoff, alen: its range of the arena (mem is NULL) */
struct IMTexture { IMDevice *d; VkImage img; VkDeviceMemory mem; VkImageView view; VkFormat fmt; int mtl_fmt, w, h, bpp, usage; uint32_t index; int type, depth, layers; VkImageAspectFlags aspect; struct IMTexture *shadow; int storage;
                   /* 10.INIX-714: mip levels, slices (layers, times 6 for cubes), samples; rtview: level 0 of slice 0 for render passes; parent: the texture a view shares (NULL for one that owns its image);
                      base_level and base_slice: where a view starts in its parent */
                   int levels, slices, samples; VkImageView rtview; struct IMTexture *parent; int base_level, base_slice;
                   VkImageView dsview; /* mo-4zvmmv: all slices with the depth and the stencil aspect, for layered passes (combined formats only) */
                   VkImageView aview; /* Swizzled sampled view of an alpha-only texture. */
                   VkImageView sview; /* 10.INIX-715: the storage view of an sRGB texture, in the unorm format of the same size (else VK_NULL_HANDLE: the storage view is view) */
                   VkImageView uview; /* 11.INIX-722: RGBA16Uint sampled view of an RGBA16Float texture (2D_ARRAY for cubes) at descriptor index + MAX_TEX */
                   VkImageView lv[MAX_LEVEL_VIEWS]; /* Storage views for mips above zero. The base binding uses view or sview. */ };
struct IMSampler { IMDevice *d; VkSampler s, ns; uint32_t index; int key[9]; int refs; };   /* 10.INIX-715: samplers of one state share a slot (key, refs); 11.INIX-722: ns is the nearest integer-border twin at index + MAX_SMP */

typedef struct { char name[128]; char type[16]; uint32_t index; } FConst;
typedef struct { int slot, length; int nid; int ids[IM_ARGBUF_ENTRIES], offs[IM_ARGBUF_ENTRIES], kinds[IM_ARGBUF_ENTRIES]; } ArgBuf;
typedef struct { char dir[4]; uint32_t word; char name[128]; } Varying;
typedef struct { int slot, depth, off, size, count; char type[48]; char name[64]; } FMember;   /* 10.INIX-715: a struct member of a buffer argument (count: array length, 0 for none) */
typedef struct { int kind, slot, size; char access[16]; char type[64]; char name[64]; int fc, wr; } FArg;   /* fc (10.INIX-715): need not be bound (under a [[function_constant]], or not read); wr (10.INIX-721): the shader may write it */   /* one [[buffer]], [[texture]], [[sampler]] or [[threadgroup]] argument */
typedef struct {
    uint32_t index, lane, shift, mask, start, count;
    struct { uint32_t *spv; size_t words; } shader[2][8];
} ColourVariants;
typedef struct { uint32_t word, loc, index, bit; } RtOption;   /* a fragment output that a bit of a function constant turns on: where its Location is, its attachment */

typedef struct {
    char name[256]; int type; int supported; char reason[600];
    uint32_t *spv; size_t nwords;
    int nconst, capconst; FConst *consts;
    int nvary; Varying vary[32];
    int barrier, mesh_maxv, mesh_maxp, payload, tgstatic;
    uint32_t tgarg_mask;
    char external[8][128]; int nexternal;       /* 10.INIX-717: [[visible]] functions it calls that a pipeline would link (air2spv.py: `external NAME`) */
    int gentag;                                 /* 10.INIX-721: bit n set: its "gen" pointers use tag n in bits 62 and 63 (air2spv.py: `gentag MASK`); a buffer address with that tag is refused */
    int gridsize;                               /* 10.INIX-717: it reads [[threads_per_grid]] (a push constant, which an indirect dispatch does not know) */
    int barycentric;                            /* 10.INIX-717: it reads [[barycentric_coord]] (air2spv.py: `barycentric`) */
    int conditional_depth;                      /* Uses fragment Z when the Metal depth output is absent. */
    int stencil;                                /* 10.INIX-719: it writes [[stencil]] (air2spv.py: `stencil`) */
    ColourVariants *colour_variants;
    int nrtoption; RtOption *rtoption;          /* mo-4zvmmv: select_outputs */
    int rtfc; uint32_t rtfc_default;            /* 10.INIX-719: 1 + the function constant that indexes its colour output, and the index without it (air2spv.py: `rtfc N D`); 0: none */
    uint32_t rtfc_lane, rtfc_shift, rtfc_mask;    /* rtfclane: extract a colour index from one uint4 word */
    int imageblock_fc, imageblock_bit;          /* 10.INIX-719: 1 + the function constant, and its bit, under which it uses an imageblock (air2spv.py: `imageblockfc N B`); 0: none */
    uint32_t imageblock_bytes;                  /* Workgroup bytes per explicit imageblock pixel. */
    enum { TILE_NONE, TILE_READ, TILE_WRITE } implicit_tile;
    int implicit_tile_subgroup32;
    uint32_t tile_collective_width, tile_scratch_bytes_per_thread;
    int imageblock_tgmem;                       /* Also emits the threadgroup word array (at least one word). */
    uint32_t matrix_scratch_bytes_per_simdgroup;
    int compute_derivatives;                    /* Requires complete 2x2 derivative groups. */
    uint32_t visible_slots, visible_conditional, visible_count;
    int visible_error, linked_visible;
    struct { uint32_t index, lane, mask, default_on; } visible_fc[SLOT_TEX];
    int nargbuf; ArgBuf argbuf[8];
    int narg; FArg *args;
    int rate_replay_unsafe;
    int patch_kind, patch_n;           /* a post-tessellation vertex function: MTLPatchType and control points */
    uint32_t *tvspv, *tcspv; size_t tvwords, tcwords; char tessreason[400];   /* the vertex and control shaders air2spv.py made for it */
    int ncsmp; uint32_t csmp[8];   /* bindless indices of the samplers made for the function's constexpr samplers (SPEC_CSMP + k) */
    int zero_noted;                /* 10.INIX-715: an unbound buffer argument was given the zero buffer (logged once) */
    int nmem; FMember *mem;        /* 10.INIX-715: the struct members of its buffer arguments (air2spv.py: bufmember) */
    int nmeta; char (*meta)[200];  /* 10.INIX-715: its fconst and vattr lines (air2spv.py meta_lines), also when it is refused */
    char *graph; size_t graph_len;
} LibFn;
struct IMLibrary { IMDevice *d; int n; LibFn *fns; void *source; size_t source_len; void *stitch_modules; size_t stitch_modules_len; };
struct IMFunction { IMLibrary *lib; LibFn *fn; unsigned refs; int owns_library, nval; char link_name[256]; IMConstant *vals; };

typedef struct { uint32_t tx, ty, tz, ib_width, ib_height; uint32_t tg[8]; VkPipeline p; } CompVariant;
struct IMCompute { IMDevice *d; IMFunction *f; VkShaderModule mod; int tile_matches_size, nvar; VkFormat tile_format; uint32_t tile_samples; CompVariant var[32]; };

typedef struct { int key[22]; VkPipeline p; } RendVariant;
struct IMRender {
    IMDevice *d; IMFunction *vf, *ff, *of, *mf; VkShaderModule vmod, fmod, omod, mmod; VkFormat color, depth; int rasterize, color_a8; IMBlend blend[8];
    int rtread;                                               /* bit 0: the fragment function reads colour attachment 0; bit 1: others (10.INIX-719, SPEC_RTREADALL) */
    int shblend, depth_out; VkShaderModule fmod_sb;           /* it can blend in the shader (SPEC_SHBLEND); it writes depth; its module with the interlock kept */
    uint32_t *fspv; size_t nfspv; uint32_t unwritten;         /* mo-4zvmmv: select_outputs: its words, and the attachments whose outputs are all off */
    int nattr, nbind; VkVertexInputAttributeDescription attr[16]; VkVertexInputBindingDescription bind[8];   /* MTLVertexDescriptor */
    int nvar; RendVariant var[16];
    int tess; VkShaderModule tvmod, tcmod; int partition, winding, step; float maxf;   /* a tessellation pipeline (4.INIX-645) */
};

typedef struct { IMBuffer *b; size_t used; } Chunk;
typedef struct TileImage {
    struct TileImage *next;
    uint32_t width, height, samples;
    VkFormat view_format;
    VkImage image, conversion, view_image;
    VkDeviceMemory memory, conversion_memory, view_memory;
    VkImageView view;
    VkDescriptorPool pool;
    VkDescriptorSet set;
} TileImage;
typedef struct TileTgmemBuf {
    struct TileTgmemBuf *next;
    IMBuffer *buf;
} TileTgmemBuf;
typedef struct VisibleBinding {
    struct VisibleBinding *next;
    const IMFunction *owner;
    IMBuffer *payload;
} VisibleBinding;

/* One affine piece, restricted to the physical pixels whose centres fall in it. */
typedef struct { uint32_t first, end; float scale, offset; } RateRegion;
typedef struct {
    RateRegion *regions;
    uint32_t count, screen, physical;
    int subpixel_boundary;
} RateAxis;

typedef struct RateView {
    IMTexture *texture;
    struct RateView *next;
} RateView;
typedef struct {
    RateAxis axis[2];
    IMTexture *color[8], *resolve[8], *depth, *depth_resolve;
} RateLayer;

enum { VIS_POOL = 64 };
struct IMCmd {
    IMDevice *d; VkCommandBuffer cb; char err[600];
    Chunk *chunks; int nchunks;
    VkPipeline *transient_compute; size_t ntransient_compute;
    uint64_t table[5][TABLE_SLOTS];
    VisibleBinding *visible[3][SLOT_TEX], *visible_allocations;
    IMBuffer *inactive_visible_table, *visible_error, *safety_flags;
    uint32_t tgmem[8], ib_width, ib_height;
    uint32_t tile_tgmem[8], tile_tgmem_off[8];
    uint32_t tile_pass_tgmem_len;
    IMBuffer *tile_pass_tgmem_buf;
    TileTgmemBuf *tile_tgmem_allocations;
    uint32_t tile_width, tile_height, tile_render_width, tile_render_height;
    uint32_t pass_layers;
    IMCompute *tile;
    TileImage *tile_images;
    IMCompute *comp; IMRender *rend; IMTexture *target; int in_pass; int depth_cmp, depth_write;
    IMTexture *pass_depth; int pass_store, pass_depth_store; float blend_k[4];     /* what a pass needs to resume after copying the attachment */
    VkExtent2D render_extent;
    VkRect2D scissor;
    VkViewport viewport;
    int scissor_set, viewport_set;
    RateLayer rate[IM_RATE_MAP_MAX_LAYERS];
    uint32_t rate_count, rate_layer;
    VkExtent2D rate_extent;
    RateView *rate_views;
    int sb_last;                                                                    /* the last write to the attachment since a barrier: 1 a shader blend, 0 the hardware, -1 none */
    VkBuffer vb[31]; VkDeviceSize vboff[31];
    IMTexture *mrt[8]; int mrt_load[8], mrt_store[8]; double mrt_clear[8][4];      /* 10.INIX-714: colour attachments 1-7 of the next or current pass */
    IMTexture *resolve[8];                                                           /* 10.INIX-717: resolve textures of multisample colour attachments 0-7 */
    IMTexture *dresolve; int dresolve_mode;                                          /* 10.INIX-719: the depth resolve texture of the next pass and its VkResolveModeFlagBits */
    IMTexture *stencil; int stencil_load, stencil_store; uint32_t stencil_clear;     /* mo-4zvmmv: the stencil attachment of the next or current pass */
    IMTexture *stencil_home;                                                         /* the pass's depth attachment, whose image holds the stencil during the pass */
    int stencil_test; IMStencil stencil_face[2]; uint32_t stencil_ref[2];            /* front, back */
    int cull, winding;                                                               /* MTLCullMode, MTLWinding */
    IMBuffer *vis; int vis_mode, vis_open; uint64_t vis_offset;                      /* mo-4zvmmv: the visibility result buffer of the next or current pass, MTLVisibilityResultMode */
    struct VisQuery { uint64_t offset; int mode; } *vis_query; uint32_t nvis;        /* query I is query I % VIS_POOL of pool I / VIS_POOL */
    VkQueryPool *vis_pool; uint32_t nvis_pool;
    uint64_t tf_addr; uint32_t tf_stride;                                           /* setTessellationFactorBuffer */                                       /* setVertexBuffer, for functions with a vertex descriptor */
};

/* ------------------------------------------------------------------------------------------------------------------------------------------------------------------ */
static int memtype(IMDevice *d, uint32_t bits, VkMemoryPropertyFlags want, VkMemoryPropertyFlags prefer) {
    for (uint32_t i = 0; i < d->mem.memoryTypeCount; i++)
        if ((bits & (1u << i)) && (d->mem.memoryTypes[i].propertyFlags & (want | prefer)) == (want | prefer)) return (int)i;
    for (uint32_t i = 0; i < d->mem.memoryTypeCount; i++)
        if ((bits & (1u << i)) && (d->mem.memoryTypes[i].propertyFlags & want) == want) return (int)i;
    return -1;
}

static VkCommandBuffer once_begin(IMDevice *d) {
    VkCommandBufferAllocateInfo ai = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, NULL, d->pool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1};
    VkCommandBuffer cb; vkAllocateCommandBuffers(d->dev, &ai, &cb);
    VkCommandBufferBeginInfo bi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, NULL, VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT, NULL};
    vkBeginCommandBuffer(cb, &bi);
    return cb;
}

static int once_end(IMDevice *d, VkCommandBuffer cb) {
    vkEndCommandBuffer(cb);
    VkFenceCreateInfo fi = {VK_STRUCTURE_TYPE_FENCE_CREATE_INFO, NULL, 0}; VkFence f; vkCreateFence(d->dev, &fi, NULL, &f);
    VkSubmitInfo si = {VK_STRUCTURE_TYPE_SUBMIT_INFO}; si.commandBufferCount = 1; si.pCommandBuffers = &cb;
    if (d->status) return -1;     /* a device that timed out or was lost runs nothing more */
    VkResult r = vkQueueSubmit(d->queue, 1, &si, f);
    if (r == VK_SUCCESS) r = vkWaitForFences(d->dev, 1, &f, VK_TRUE, d->fence_ns);
    if (r == VK_TIMEOUT) { d->status = IM_DEVICE_TIMED_OUT; return -1; }     /* the work is still on the GPU, so the fence and command buffer stay allocated */
    if (r == VK_ERROR_DEVICE_LOST) d->status = IM_DEVICE_LOST;
    vkDestroyFence(d->dev, f, NULL); vkFreeCommandBuffers(d->dev, d->pool, 1, &cb);
    return r == VK_SUCCESS ? 0 : -1;
}

static void full_barrier(VkCommandBuffer cb) {
    VkMemoryBarrier mb = {VK_STRUCTURE_TYPE_MEMORY_BARRIER, NULL, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT};
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 1, &mb, 0, NULL, 0, NULL);
}

/* ------------------------------------------------------------------------------------------------------------------------------------------------------------------ */
/* 10.INIX-721, 11.INIX-950: the translator tags the "gen" pointers it makes (a word array's byte offset) in bits 62 and 63 (air2spv.py GEN_TAG: global 1, private 2,
 * threadgroup 3), XOR-ed with SPEC_GEN_XOR (the top two bits shared by buffer addresses on this device, 0 on low-half drivers and 3 on high-half drivers like RADV and ANV).
 * A buffer address with those shared top bits then yields tag 0 after the XOR and never collides with tags 1..3. Any buffer whose address XOR-ed with gen_xor still matches a
 * used tag in `gentag MASK` is refused at dispatch or draw (see unbound). */

/* 4.INIX-649: the bounds arena. One allocation with one device address range; buffers are placed in it first-fit and bound at their offset, so every buffer address the program
 * can hold lies in [arena_addr, arena_addr + arena_size). A clamped address therefore always hits mapped memory. */
static int arena_create(IMDevice *d, char *err, size_t errlen) {
    const char *e = getenv("INIX_MTL_BOUNDS"), *m = getenv("INIX_MTL_BOUNDS_MB");
    d->bounds = e && *e ? atoi(e) : 0; if (d->bounds < 0 || d->bounds > 2) d->bounds = 1;
    if (!d->bounds) return 0;
    uint64_t mb = m && *m ? strtoull(m, NULL, 10) : 256; if (!mb) mb = 256;
    d->arena_size = mb << 20;
    VkBufferCreateInfo bi = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO}; bi.size = d->arena_size;
    bi.usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT
             | VK_BUFFER_USAGE_VERTEX_BUFFER_BIT | VK_BUFFER_USAGE_INDEX_BUFFER_BIT | VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT;   /* 10.INIX-710: softmtl binds any buffer as vertex or index data; 717: or indirect arguments */
    if (vkCreateBuffer(d->dev, &bi, NULL, &d->arena_buf) != VK_SUCCESS) { seterr(err, errlen, "INIX_MTL_BOUNDS: cannot create a %llu MiB arena", (unsigned long long)mb); return -1; }
    VkMemoryRequirements mr; vkGetBufferMemoryRequirements(d->dev, d->arena_buf, &mr);
    int t = memtype(d, mr.memoryTypeBits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, 0);
    VkMemoryAllocateFlagsInfo fl = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO, NULL, VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT, 0};
    VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, &fl, mr.size, (uint32_t)(t < 0 ? 0 : t)};
    if (t < 0 || vkAllocateMemory(d->dev, &ai, NULL, &d->arena_mem) != VK_SUCCESS) {
        seterr(err, errlen, "INIX_MTL_BOUNDS: cannot allocate a %llu MiB arena (INIX_MTL_BOUNDS_MB sets the size)", (unsigned long long)mb); return -1;
    }
    d->arena_type = (uint32_t)t;
    vkBindBufferMemory(d->dev, d->arena_buf, d->arena_mem, 0);
    void *map = NULL; vkMapMemory(d->dev, d->arena_mem, 0, VK_WHOLE_SIZE, 0, &map); d->arena_map = map;
    VkBufferDeviceAddressInfo da = {VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO, NULL, d->arena_buf};
    d->arena_addr = vkGetBufferDeviceAddress(d->dev, &da);
    pthread_mutex_init(&d->arena_lock, NULL);
    d->capfree = 64; d->freel = calloc((size_t)d->capfree, sizeof *d->freel); d->nfree = 1; d->freel[0].off = BOUNDS_GUARD; d->freel[0].len = d->arena_size - 2 * BOUNDS_GUARD;   /* both guards stay unallocated: a clamped access lands in one of them, never in a buffer */
    return 0;
}
/* first fit; returns the offset, or UINT64_MAX when nothing fits */
static uint64_t arena_alloc(IMDevice *d, uint64_t len, uint64_t align) {
    uint64_t r = UINT64_MAX;
    pthread_mutex_lock(&d->arena_lock);
    for (int i = 0; i < d->nfree; i++) {
        uint64_t o = d->freel[i].off, end = o + d->freel[i].len, a = (o + align - 1) & ~(align - 1);
        if (a + len > end) continue;
        r = a;
        if (a > o && a + len < end) {   /* split: [o, a) stays, [a + len, end) is new */
            if (d->nfree == d->capfree) { d->capfree *= 2; d->freel = realloc(d->freel, sizeof *d->freel * (size_t)d->capfree); }
            memmove(&d->freel[i + 2], &d->freel[i + 1], sizeof *d->freel * (size_t)(d->nfree - i - 1)); d->nfree++;
            d->freel[i].len = a - o; d->freel[i + 1].off = a + len; d->freel[i + 1].len = end - a - len;
        } else if (a > o) d->freel[i].len = a - o;
        else if (a + len < end) { d->freel[i].off = a + len; d->freel[i].len = end - a - len; }
        else { memmove(&d->freel[i], &d->freel[i + 1], sizeof *d->freel * (size_t)(d->nfree - i - 1)); d->nfree--; }
        break;
    }
    pthread_mutex_unlock(&d->arena_lock);
    return r;
}
static void arena_free(IMDevice *d, uint64_t off, uint64_t len) {
    pthread_mutex_lock(&d->arena_lock);
    int i = 0; while (i < d->nfree && d->freel[i].off < off) i++;
    int left = i > 0 && d->freel[i - 1].off + d->freel[i - 1].len == off, right = i < d->nfree && off + len == d->freel[i].off;
    if (left && right) { d->freel[i - 1].len += len + d->freel[i].len; memmove(&d->freel[i], &d->freel[i + 1], sizeof *d->freel * (size_t)(d->nfree - i - 1)); d->nfree--; }
    else if (left) d->freel[i - 1].len += len;
    else if (right) { d->freel[i].off = off; d->freel[i].len += len; }
    else {
        if (d->nfree == d->capfree) { d->capfree *= 2; d->freel = realloc(d->freel, sizeof *d->freel * (size_t)d->capfree); }
        memmove(&d->freel[i + 1], &d->freel[i], sizeof *d->freel * (size_t)(d->nfree - i)); d->nfree++; d->freel[i].off = off; d->freel[i].len = len;
    }
    pthread_mutex_unlock(&d->arena_lock);
}
uint64_t im_device_bounds(IMDevice *d) { return d->bounds ? d->arena_size : 0; }

int im_device_status(IMDevice *d) { return d->status; }

IMDevice *im_device_create(char *err, size_t errlen) {
    IMDevice *d = calloc(1, sizeof *d);
    const char *ft = getenv("INIX_MTL_FENCE_TIMEOUT_MS");
    d->fence_ns = ft && *ft ? strtoull(ft, NULL, 10) * 1000000ull : UINT64_MAX;
    VkApplicationInfo app = {VK_STRUCTURE_TYPE_APPLICATION_INFO, NULL, "inix-metal", 1, "inix-metal", 1, VK_API_VERSION_1_3};
    VkInstanceCreateInfo ici = {VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO}; ici.pApplicationInfo = &app;
    if (vkCreateInstance(&ici, NULL, &d->inst) != VK_SUCCESS) { seterr(err, errlen, "vkCreateInstance failed (no Vulkan driver?)"); free(d); return NULL; }
    uint32_t n = 0; vkEnumeratePhysicalDevices(d->inst, &n, NULL);
    if (!n) { seterr(err, errlen, "no Vulkan device"); free(d); return NULL; }
    VkPhysicalDevice devs[16]; if (n > 16) n = 16; vkEnumeratePhysicalDevices(d->inst, &n, devs);
    const char *want = getenv("INIX_MTL_DEVICE");
    int pick = -1;
    for (uint32_t i = 0; i < n; i++) {
        VkPhysicalDeviceProperties p; vkGetPhysicalDeviceProperties(devs[i], &p);
        if (p.apiVersion < VK_API_VERSION_1_3) continue;
        if (want && *want) { if (strcasestr(p.deviceName, want)) { pick = (int)i; break; } continue; }
        if (pick < 0 || p.deviceType == VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU || p.deviceType == VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU) {
            if (pick < 0) pick = (int)i;
            else { VkPhysicalDeviceProperties q; vkGetPhysicalDeviceProperties(devs[pick], &q); if (q.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU) pick = (int)i; }
        }
    }
    if (pick < 0) { seterr(err, errlen, "no Vulkan 1.3 device%s%s", want ? " matching " : "", want ? want : ""); free(d); return NULL; }
    { VkPhysicalDeviceProperties p; vkGetPhysicalDeviceProperties(devs[pick], &p); d->cpu = p.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU; }
    d->phys = devs[pick];
    VkPhysicalDeviceSubgroupProperties sg = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_PROPERTIES};
    VkPhysicalDeviceSubgroupSizeControlProperties sc = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_SIZE_CONTROL_PROPERTIES};
    VkPhysicalDeviceFloatControlsProperties fc = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FLOAT_CONTROLS_PROPERTIES};
    sc.pNext = &fc;
    sg.pNext = &sc;
    VkPhysicalDeviceProperties2 p2 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, &sg};
    vkGetPhysicalDeviceProperties2(d->phys, &p2);
    snprintf(d->name, sizeof d->name, "iNIX Metal on Vulkan (%s)", p2.properties.deviceName);
    d->subgroup = sg.subgroupSize;
    if (sg.supportedStages & VK_SHADER_STAGE_COMPUTE_BIT)
        d->compute_subgroup_ops = sg.supportedOperations;
    d->denorm_preserve_16 = fc.shaderDenormPreserveFloat16;
    d->denorm_preserve_64 = fc.shaderDenormPreserveFloat64;
    d->limits = p2.properties.limits;
    d->max_compute_shared_memory = d->limits.maxComputeSharedMemorySize;
    if (sc.minSubgroupSize <= 32 && sc.maxSubgroupSize >= 32 && (sc.requiredSubgroupSizeStages & VK_SHADER_STAGE_COMPUTE_BIT)) { d->simd32 = 1; d->subgroup = 32; }
    vkGetPhysicalDeviceMemoryProperties(d->phys, &d->mem);
    uint32_t qn = 0; vkGetPhysicalDeviceQueueFamilyProperties(d->phys, &qn, NULL);
    VkQueueFamilyProperties qf[16]; if (qn > 16) qn = 16; vkGetPhysicalDeviceQueueFamilyProperties(d->phys, &qn, qf);
    d->qfam = UINT32_MAX;
    for (uint32_t i = 0; i < qn; i++) if ((qf[i].queueFlags & (VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT)) == (VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT)) { d->qfam = i; break; }
    if (d->qfam == UINT32_MAX) { seterr(err, errlen, "no graphics+compute queue"); free(d); return NULL; }
    /* features */
    /* KHR uses the same feature structure and sType as NV. Use the NV name for older headers. */
    VkPhysicalDeviceComputeShaderDerivativesFeaturesNV cdq = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_COMPUTE_SHADER_DERIVATIVES_FEATURES_NV};
    VkPhysicalDeviceFragmentShaderBarycentricFeaturesKHR bcq = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FRAGMENT_SHADER_BARYCENTRIC_FEATURES_KHR, &cdq};
    VkPhysicalDeviceCooperativeMatrixFeaturesKHR cmq = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_COOPERATIVE_MATRIX_FEATURES_KHR, &bcq};
    VkPhysicalDeviceFragmentShaderInterlockFeaturesEXT ilq = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FRAGMENT_SHADER_INTERLOCK_FEATURES_EXT, &cmq};
    VkPhysicalDeviceMeshShaderFeaturesEXT msq = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MESH_SHADER_FEATURES_EXT, &ilq};
    VkPhysicalDeviceVulkan13Features q13 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES, &msq};
    VkPhysicalDeviceVulkan12Features q12 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES, &q13};
    VkPhysicalDeviceVulkan11Features q11 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_1_FEATURES, &q12};
    VkPhysicalDeviceFeatures2 qf2 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, &q11};
    vkGetPhysicalDeviceFeatures2(d->phys, &qf2);
    uint32_t en = 0; vkEnumerateDeviceExtensionProperties(d->phys, NULL, &en, NULL);
    VkExtensionProperties *ex = calloc(en, sizeof *ex); vkEnumerateDeviceExtensionProperties(d->phys, NULL, &en, ex);
    int has_mesh_ext = 0, has_il_ext = 0, has_cm_ext = 0, has_bc_ext = 0, has_cd_khr = 0, has_cd_nv = 0;
    for (uint32_t i = 0; i < en; i++) {
        if (!strcmp(ex[i].extensionName, VK_EXT_MESH_SHADER_EXTENSION_NAME)) has_mesh_ext = 1;
        if (!strcmp(ex[i].extensionName, VK_EXT_FRAGMENT_SHADER_INTERLOCK_EXTENSION_NAME)) has_il_ext = 1;
        if (!strcmp(ex[i].extensionName, VK_KHR_COOPERATIVE_MATRIX_EXTENSION_NAME)) has_cm_ext = 1;
        if (!strcmp(ex[i].extensionName, VK_KHR_FRAGMENT_SHADER_BARYCENTRIC_EXTENSION_NAME)) has_bc_ext = 1;
        if (!strcmp(ex[i].extensionName, VK_KHR_COMPUTE_SHADER_DERIVATIVES_EXTENSION_NAME)) has_cd_khr = 1;
        if (!strcmp(ex[i].extensionName, VK_NV_COMPUTE_SHADER_DERIVATIVES_EXTENSION_NAME)) has_cd_nv = 1;
        if (!strcmp(ex[i].extensionName, VK_EXT_SHADER_STENCIL_EXPORT_EXTENSION_NAME)) d->stencil_export = 1;
    }
    free(ex);
    if (!q12.bufferDeviceAddress || !q12.runtimeDescriptorArray || !q12.descriptorBindingPartiallyBound || !q13.dynamicRendering || !q13.maintenance4 || !qf2.features.shaderInt64) {
        seterr(err, errlen, "%s lacks bufferDeviceAddress, descriptor indexing, dynamicRendering, maintenance4 or shaderInt64", p2.properties.deviceName); free(d); return NULL;
    }
    VkPhysicalDeviceMeshShaderFeaturesEXT ms = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MESH_SHADER_FEATURES_EXT};
    d->mesh = has_mesh_ext && msq.meshShader && msq.taskShader;
    if (d->mesh) { ms.meshShader = VK_TRUE; ms.taskShader = VK_TRUE; }
    const char *sbenv = getenv("INIX_MTL_SHADER_BLEND");
    d->interlock = has_il_ext && ilq.fragmentShaderPixelInterlock && !(sbenv && !strcmp(sbenv, "0"));
    VkPhysicalDeviceFragmentShaderInterlockFeaturesEXT il = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FRAGMENT_SHADER_INTERLOCK_FEATURES_EXT, d->mesh ? &ms : NULL};
    il.fragmentShaderPixelInterlock = VK_TRUE;
    /* 4.INIX-644: cooperative matrices only on request, with 32-wide subgroups, the Vulkan memory model (SPIR-V needs it with them) and a 16x16x16 half x half + float tile */
    const char *cmenv = getenv("INIX_MTL_COOPMAT");
    if (cmenv && !strcmp(cmenv, "1") && has_cm_ext && cmq.cooperativeMatrix && d->simd32 && q13.subgroupSizeControl && q12.vulkanMemoryModel && q12.vulkanMemoryModelDeviceScope && q12.shaderFloat16) {
        PFN_vkGetPhysicalDeviceCooperativeMatrixPropertiesKHR gp = (PFN_vkGetPhysicalDeviceCooperativeMatrixPropertiesKHR)vkGetInstanceProcAddr(d->inst, "vkGetPhysicalDeviceCooperativeMatrixPropertiesKHR");
        uint32_t cn = 0; if (gp) gp(d->phys, &cn, NULL);
        VkCooperativeMatrixPropertiesKHR *cp = calloc(cn ? cn : 1, sizeof *cp);
        for (uint32_t i = 0; i < cn; i++) cp[i].sType = VK_STRUCTURE_TYPE_COOPERATIVE_MATRIX_PROPERTIES_KHR;
        if (gp && cn) gp(d->phys, &cn, cp);
        for (uint32_t i = 0; i < cn; i++)
            if (cp[i].MSize == 16 && cp[i].NSize == 16 && cp[i].KSize == 16 && cp[i].AType == VK_COMPONENT_TYPE_FLOAT16_KHR && cp[i].BType == VK_COMPONENT_TYPE_FLOAT16_KHR &&
                cp[i].CType == VK_COMPONENT_TYPE_FLOAT32_KHR && cp[i].ResultType == VK_COMPONENT_TYPE_FLOAT32_KHR && cp[i].scope == VK_SCOPE_SUBGROUP_KHR) d->coopmat = 1;
        free(cp);
    }
    VkPhysicalDeviceCooperativeMatrixFeaturesKHR cm = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_COOPERATIVE_MATRIX_FEATURES_KHR, d->interlock ? (void *)&il : d->mesh ? (void *)&ms : NULL};
    cm.cooperativeMatrix = VK_TRUE;
    VkPhysicalDeviceVulkan13Features f13 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES, d->coopmat ? (void *)&cm : d->interlock ? (void *)&il : d->mesh ? (void *)&ms : NULL};
    /* 10.INIX-717: [[barycentric_coord]] (air2spv.py: BaryCoordKHR) */
    VkPhysicalDeviceFragmentShaderBarycentricFeaturesKHR bc = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FRAGMENT_SHADER_BARYCENTRIC_FEATURES_KHR, f13.pNext};
    d->bary = has_bc_ext && bcq.fragmentShaderBarycentric;
    /* Mesa lavapipe (llvmpipe) lists the extension and the feature, but its NIR to LLVM step aborts on load_barycentric_coord_pixel ("Unsupported intrinsic") and then crashes in pipeline creation (CI run 46214083974).
       A CPU device is therefore treated as without barycentrics; INIX_CPU_BARY=1 (an llvmpipe that has the intrinsic) turns it back on. */
    if (d->cpu) { const char *cb = getenv("INIX_CPU_BARY"); if (!(cb && !strcmp(cb, "1"))) d->bary = 0; }
    bc.fragmentShaderBarycentric = VK_TRUE;
    if (d->bary) f13.pNext = &bc;
    f13.dynamicRendering = VK_TRUE; f13.maintenance4 = VK_TRUE; f13.shaderZeroInitializeWorkgroupMemory = q13.shaderZeroInitializeWorkgroupMemory; f13.synchronization2 = q13.synchronization2;
    f13.shaderDemoteToHelperInvocation = q13.shaderDemoteToHelperInvocation;
    f13.subgroupSizeControl = q13.subgroupSizeControl; if (!q13.subgroupSizeControl) { d->simd32 = 0; d->subgroup = sg.subgroupSize; }
    VkPhysicalDeviceComputeShaderDerivativesFeaturesNV cd = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_COMPUTE_SHADER_DERIVATIVES_FEATURES_NV, f13.pNext};
    d->compute_derivatives = (has_cd_khr || has_cd_nv) && cdq.computeDerivativeGroupQuads;
    d->compute_derivatives_nv = d->compute_derivatives && !has_cd_khr;
    if (d->compute_derivatives) { cd.computeDerivativeGroupQuads = VK_TRUE; f13.pNext = &cd; }
    VkPhysicalDeviceVulkan12Features f12 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES, &f13};
    f12.bufferDeviceAddress = VK_TRUE; f12.runtimeDescriptorArray = VK_TRUE; f12.descriptorBindingPartiallyBound = VK_TRUE;
    f12.descriptorBindingSampledImageUpdateAfterBind = q12.descriptorBindingSampledImageUpdateAfterBind; f12.descriptorBindingStorageImageUpdateAfterBind = q12.descriptorBindingStorageImageUpdateAfterBind;
    f12.descriptorBindingUpdateUnusedWhilePending = q12.descriptorBindingUpdateUnusedWhilePending;
    d->shader_resolve = q12.shaderSampledImageArrayNonUniformIndexing && q12.shaderStorageImageArrayNonUniformIndexing;
    f12.shaderSampledImageArrayNonUniformIndexing = q12.shaderSampledImageArrayNonUniformIndexing; f12.shaderStorageImageArrayNonUniformIndexing = q12.shaderStorageImageArrayNonUniformIndexing;
    d->shader_int8 = f12.shaderInt8 = q12.shaderInt8; f12.storageBuffer8BitAccess = q12.storageBuffer8BitAccess; f12.shaderFloat16 = q12.shaderFloat16;
    f12.shaderSubgroupExtendedTypes = q12.shaderSubgroupExtendedTypes; d->visibility = f12.hostQueryReset = q12.hostQueryReset;
    d->subgroup_float16_shuffle = f12.shaderSubgroupExtendedTypes && f12.shaderFloat16;
    if (d->coopmat) { f12.vulkanMemoryModel = VK_TRUE; f12.vulkanMemoryModelDeviceScope = VK_TRUE; }
    VkPhysicalDeviceVulkan11Features f11 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_1_FEATURES, &f12};
    f11.storageBuffer16BitAccess = q11.storageBuffer16BitAccess;
    f11.multiview = q11.multiview;   /* 10.INIX-714: ViewIndex for [[amplification_id]] (0 outside a multiview pass) */
    f12.shaderOutputViewportIndex = q12.shaderOutputViewportIndex; f12.shaderOutputLayer = q12.shaderOutputLayer;   /* [[viewport_array_index]], [[render_target_array_index]] */
    VkPhysicalDeviceFeatures2 f2 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, &f11};
    d->vertex_atomics = f2.features.vertexPipelineStoresAndAtomics = qf2.features.vertexPipelineStoresAndAtomics;
    d->fragment_atomics = f2.features.fragmentStoresAndAtomics = qf2.features.fragmentStoresAndAtomics;
    f2.features.shaderInt64 = VK_TRUE; f2.features.shaderInt16 = qf2.features.shaderInt16; f2.features.shaderFloat64 = qf2.features.shaderFloat64;
    d->float64 = qf2.features.shaderFloat64 == VK_TRUE;
    d->independent_blend = f2.features.independentBlend = qf2.features.independentBlend;
    d->tess = qf2.features.tessellationShader == VK_TRUE; f2.features.tessellationShader = qf2.features.tessellationShader;
    f2.features.shaderStorageImageExtendedFormats = qf2.features.shaderStorageImageExtendedFormats;
    f2.features.shaderStorageImageReadWithoutFormat = qf2.features.shaderStorageImageReadWithoutFormat; f2.features.shaderStorageImageWriteWithoutFormat = qf2.features.shaderStorageImageWriteWithoutFormat;
    d->sample_rate_shading = f2.features.sampleRateShading = qf2.features.sampleRateShading;
    d->visibility_count = f2.features.occlusionQueryPrecise = qf2.features.occlusionQueryPrecise;
    f2.features.multiViewport = qf2.features.multiViewport; f2.features.geometryShader = qf2.features.geometryShader;   /* ViewportIndex and Layer as fragment inputs */
    f2.features.shaderClipDistance = qf2.features.shaderClipDistance;
    f2.features.imageCubeArray = qf2.features.imageCubeArray; f2.features.shaderImageGatherExtended = qf2.features.shaderImageGatherExtended;
    d->resource_min_lod = f2.features.shaderResourceMinLod = qf2.features.shaderResourceMinLod;
    f2.features.samplerAnisotropy = qf2.features.samplerAnisotropy; d->aniso = qf2.features.samplerAnisotropy;
    float prio = 1.0f;
    VkDeviceQueueCreateInfo qci = {VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, NULL, 0, d->qfam, 1, &prio};
    const char *exts[6]; uint32_t next = 0;
    if (d->stencil_export) exts[next++] = VK_EXT_SHADER_STENCIL_EXPORT_EXTENSION_NAME;
    if (d->bary) exts[next++] = VK_KHR_FRAGMENT_SHADER_BARYCENTRIC_EXTENSION_NAME;
    if (d->mesh) exts[next++] = VK_EXT_MESH_SHADER_EXTENSION_NAME;
    if (d->interlock) exts[next++] = VK_EXT_FRAGMENT_SHADER_INTERLOCK_EXTENSION_NAME;
    if (d->coopmat) exts[next++] = VK_KHR_COOPERATIVE_MATRIX_EXTENSION_NAME;
    if (d->compute_derivatives) exts[next++] = d->compute_derivatives_nv ? VK_NV_COMPUTE_SHADER_DERIVATIVES_EXTENSION_NAME : VK_KHR_COMPUTE_SHADER_DERIVATIVES_EXTENSION_NAME;
    VkDeviceCreateInfo dci = {VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, &f2}; dci.queueCreateInfoCount = 1; dci.pQueueCreateInfos = &qci;
    dci.enabledExtensionCount = next; dci.ppEnabledExtensionNames = exts;
    VkResult vr = vkCreateDevice(d->phys, &dci, NULL, &d->dev);
    if (vr != VK_SUCCESS) { seterr(err, errlen, "vkCreateDevice failed (%d)", vr); free(d); return NULL; }
    vkGetDeviceQueue(d->dev, d->qfam, 0, &d->queue);
    { VkPhysicalDeviceDepthStencilResolveProperties dr = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DEPTH_STENCIL_RESOLVE_PROPERTIES};
      VkPhysicalDeviceProperties2 pr = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, &dr}; vkGetPhysicalDeviceProperties2(d->phys, &pr); d->depth_resolve = (int)dr.supportedDepthResolveModes; }
    if (d->mesh) d->draw_mesh = (PFN_vkCmdDrawMeshTasksEXT)vkGetDeviceProcAddr(d->dev, "vkCmdDrawMeshTasksEXT");
    VkCommandPoolCreateInfo pci = {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, NULL, VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, d->qfam};
    vkCreateCommandPool(d->dev, &pci, NULL, &d->pool);
    /* the bindless set */
    VkDescriptorSetLayoutBinding b[3] = {
        {0, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, MAX_TEX * 2, VK_SHADER_STAGE_ALL, NULL},
        {1, VK_DESCRIPTOR_TYPE_SAMPLER, MAX_SMP * 2, VK_SHADER_STAGE_ALL, NULL},
        {2, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, MAX_TEX * MAX_LEVEL_VIEWS, VK_SHADER_STAGE_ALL, NULL}};
    VkDescriptorBindingFlags bf = VK_DESCRIPTOR_BINDING_PARTIALLY_BOUND_BIT | (f12.descriptorBindingUpdateUnusedWhilePending ? VK_DESCRIPTOR_BINDING_UPDATE_UNUSED_WHILE_PENDING_BIT : 0);
    VkDescriptorBindingFlags bfs[3] = {bf, bf, bf};
    VkDescriptorSetLayoutBindingFlagsCreateInfo bfi = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_BINDING_FLAGS_CREATE_INFO, NULL, 3, bfs};
    VkDescriptorSetLayoutCreateInfo dli = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, &bfi, 0, 3, b};
    vkCreateDescriptorSetLayout(d->dev, &dli, NULL, &d->dsl);
    VkDescriptorPoolSize ps[3] = {{VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, MAX_TEX * 2}, {VK_DESCRIPTOR_TYPE_SAMPLER, MAX_SMP * 2}, {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, MAX_TEX * MAX_LEVEL_VIEWS}};
    VkDescriptorPoolCreateInfo dpi = {VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, NULL, 0, 1, 3, ps};
    vkCreateDescriptorPool(d->dev, &dpi, NULL, &d->dpool);
    VkDescriptorSetAllocateInfo dai = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, NULL, d->dpool, 1, &d->dsl};
    vkAllocateDescriptorSets(d->dev, &dai, &d->set);
    d->tex_used[0] = 1;   /* 10.INIX-714: bindless index 0 is the null texture (air2spv.py: get_null_texture, is_null_texture); an unbound slot reads as 0 */
    VkPushConstantRange pr = {VK_SHADER_STAGE_ALL, 0, 40};
    VkPipelineLayoutCreateInfo pli = {VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, NULL, 0, 1, &d->dsl, 1, &pr};
    vkCreatePipelineLayout(d->dev, &pli, NULL, &d->layout);
    VkFormatProperties tile_attachment;
    VkImageFormatProperties tile_storage;
    vkGetPhysicalDeviceFormatProperties(d->phys, VK_FORMAT_R16G16B16A16_SFLOAT, &tile_attachment);
    if (f2.features.shaderStorageImageExtendedFormats &&
        (tile_attachment.optimalTilingFeatures & VK_FORMAT_FEATURE_COLOR_ATTACHMENT_BIT) &&
        vkGetPhysicalDeviceImageFormatProperties(d->phys, VK_FORMAT_R16G16B16A16_UINT,
            VK_IMAGE_TYPE_2D, VK_IMAGE_TILING_OPTIMAL,
            VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT,
            0, &tile_storage) == VK_SUCCESS) {
        VkDescriptorSetLayoutBinding binding = {0, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1,
            VK_SHADER_STAGE_COMPUTE_BIT | VK_SHADER_STAGE_FRAGMENT_BIT, NULL};
        VkDescriptorSetLayoutCreateInfo info = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, NULL, 0, 1, &binding};
        if (vkCreateDescriptorSetLayout(d->dev, &info, NULL, &d->tile_dsl) == VK_SUCCESS) {
            VkDescriptorSetLayout sets[] = {d->dsl, d->tile_dsl};
            pli.setLayoutCount = 2;
            pli.pSetLayouts = sets;
            if (vkCreatePipelineLayout(d->dev, &pli, NULL, &d->tile_layout) != VK_SUCCESS) {
                vkDestroyDescriptorSetLayout(d->dev, d->tile_dsl, NULL);
                d->tile_layout = VK_NULL_HANDLE;
            }
        }
    }
    if (arena_create(d, err, errlen)) return NULL;
    if (d->bounds) d->gen_xor = (uint32_t)(d->arena_addr >> 62);
    else {
        IMBuffer *probe = im_buffer_create(d, 16, NULL);
        if (probe) { d->gen_xor = (uint32_t)(probe->addr >> 62); im_buffer_release(probe); }
    }
    return d;
}

const char *im_device_name(IMDevice *d) { return d->name; }
uint32_t im_device_subgroup_size(IMDevice *d) { return d->subgroup; }
int im_device_has_mesh(IMDevice *d) { return d->mesh; }
int im_device_has_coopmat(IMDevice *d) { return d->coopmat; }

/* ------------------------------------------------------------------------------------------------------------------------------------------------------------------ */
IMBuffer *im_buffer_create(IMDevice *d, size_t len, const void *init) {
    IMBuffer *b = calloc(1, sizeof *b); b->d = d; b->len = len;
    size_t alloc = len ? len : 16;
    VkBufferCreateInfo bi = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO}; bi.size = alloc;
    bi.usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT
             | VK_BUFFER_USAGE_VERTEX_BUFFER_BIT | VK_BUFFER_USAGE_INDEX_BUFFER_BIT | VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT;   /* 10.INIX-710: softmtl binds any buffer as vertex or index data; 717: or indirect arguments */
    if (vkCreateBuffer(d->dev, &bi, NULL, &b->buf) != VK_SUCCESS) { free(b); return NULL; }
    VkMemoryRequirements mr; vkGetBufferMemoryRequirements(d->dev, b->buf, &mr);
    if (d->bounds) {   /* 4.INIX-649: placed in the arena; a buffer that does not fit is refused, because outside the arena its accesses would be clamped into other buffers */
        uint64_t al = mr.alignment > 256 ? mr.alignment : 256;
        uint64_t off = (mr.memoryTypeBits & (1u << d->arena_type)) ? arena_alloc(d, mr.size, al) : UINT64_MAX;
        if (off == UINT64_MAX) {
            fprintf(stderr, "inixmtl: INIX_MTL_BOUNDS: no room for a %zu-byte buffer in the %llu MiB arena (INIX_MTL_BOUNDS_MB)\n", len, (unsigned long long)(d->arena_size >> 20));
            vkDestroyBuffer(d->dev, b->buf, NULL); free(b); return NULL;
        }
        vkBindBufferMemory(d->dev, b->buf, d->arena_mem, off);
        b->aoff = off; b->alen = mr.size; b->map = d->arena_map + off;
        if (init) memcpy(b->map, init, len); else memset(b->map, 0, alloc);
        VkBufferDeviceAddressInfo da = {VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO, NULL, b->buf};
        b->addr = vkGetBufferDeviceAddress(d->dev, &da);
        if (b->addr != d->arena_addr + off) {   /* the clamp in the shader assumes this; a driver that breaks it cannot run with INIX_MTL_BOUNDS */
            fprintf(stderr, "inixmtl: INIX_MTL_BOUNDS: buffer address %#llx is not the arena's %#llx + %llu\n", (unsigned long long)b->addr, (unsigned long long)d->arena_addr, (unsigned long long)off);
            vkDestroyBuffer(d->dev, b->buf, NULL); arena_free(d, off, mr.size); free(b); return NULL;
        }
        return b;
    }
    VkMemoryAllocateFlagsInfo fl = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO, NULL, VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT, 0};
    VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, &fl, mr.size, 0};
    int t = memtype(d, mr.memoryTypeBits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, 0);
    if (t < 0) { vkDestroyBuffer(d->dev, b->buf, NULL); free(b); return NULL; }
    ai.memoryTypeIndex = (uint32_t)t;
    if (vkAllocateMemory(d->dev, &ai, NULL, &b->mem) != VK_SUCCESS) { vkDestroyBuffer(d->dev, b->buf, NULL); free(b); return NULL; }
    vkBindBufferMemory(d->dev, b->buf, b->mem, 0);
    vkMapMemory(d->dev, b->mem, 0, VK_WHOLE_SIZE, 0, &b->map);
    if (init) memcpy(b->map, init, len); else memset(b->map, 0, alloc);
    VkBufferDeviceAddressInfo da = {VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO, NULL, b->buf};
    b->addr = vkGetBufferDeviceAddress(d->dev, &da);
    return b;
}
void *im_buffer_contents(IMBuffer *b) { return b->map; }
size_t im_buffer_length(IMBuffer *b) { return b->len; }

IMRateMap *im_rate_map_create(uint32_t width, uint32_t height, uint32_t layers,
                              const uint32_t *counts, const float *samples, size_t sample_count) {
    return rate_map_create(width, height, layers, counts, samples, sample_count);
}
void im_rate_map_release(IMRateMap *map) { rate_map_release(map); }
size_t im_rate_map_parameter_size(const IMRateMap *map) { return rate_map_parameter_size(map); }
size_t im_rate_map_parameter_alignment(void) { return rate_map_parameter_alignment(); }
int im_rate_map_copy_parameters(const IMRateMap *map, IMBuffer *buffer, size_t offset) {
    if (!buffer) return -1;
    return rate_map_copy(map, buffer->map, buffer->len, offset);
}
int im_rate_map_physical_size(const IMRateMap *map, uint32_t layer, uint32_t *width, uint32_t *height) {
    return rate_map_physical_size(map, layer, width, height);
}
int im_rate_map_coordinates(const IMRateMap *map, uint32_t layer, int inverse, float *x, float *y) {
    return rate_map_coordinates(map, layer, inverse, x, y);
}

uint64_t im_buffer_address(IMBuffer *b) { return b->addr; }
void im_buffer_release(IMBuffer *b) {
    if (!b) return;
    vkDeviceWaitIdle(b->d->dev);
    vkDestroyBuffer(b->d->dev, b->buf, NULL);
    if (b->mem) vkFreeMemory(b->d->dev, b->mem, NULL); else arena_free(b->d, b->aoff, b->alen);
    free(b);
}

/* ------------------------------------------------------------------------------------------------------------------------------------------------------------------ */
static VkFormat vkfmt(int mtl, int *bpp) {
    switch (mtl) {
    case 1: case 10: *bpp = 1; return VK_FORMAT_R8_UNORM;
    case 13: *bpp = 1; return VK_FORMAT_R8_UINT;
    case 14: *bpp = 1; return VK_FORMAT_R8_SINT;
    case 20: *bpp = 2; return VK_FORMAT_R16_UNORM;
    case 30: *bpp = 2; return VK_FORMAT_R8G8_UNORM;
    case 53: *bpp = 4; return VK_FORMAT_R32_UINT;
    case 54: *bpp = 4; return VK_FORMAT_R32_SINT;
    case 55: *bpp = 4; return VK_FORMAT_R32_SFLOAT;
    case 23: *bpp = 2; return VK_FORMAT_R16_UINT;
    case 25: *bpp = 2; return VK_FORMAT_R16_SFLOAT;
    case 65: *bpp = 4; return VK_FORMAT_R16G16_SFLOAT;
    case 70: *bpp = 4; return VK_FORMAT_R8G8B8A8_UNORM;
    case 250: *bpp = 2; return VK_FORMAT_D16_UNORM;
    /* mo-4zvmmv: Vulkan has one image for the depth and the stencil attachment of a pass, Metal can have a depth32Float (252) and a stencil8 (253) texture. Both are
     * images of the combined format here, each with one aspect in use, so that a pass can keep the stencil of the 253 texture in the depth texture's image (copy_stencil) */
    case 252: *bpp = 4; return VK_FORMAT_D32_SFLOAT_S8_UINT;
    case 253: *bpp = 1; return VK_FORMAT_D32_SFLOAT_S8_UINT;
    case 260: *bpp = 8; return VK_FORMAT_D32_SFLOAT_S8_UINT;   /* 10.INIX-715: 8 bytes a texel as Metal's, depth in the first 4; the stencil stays in the image and is not read back */
    case 73: *bpp = 4; return VK_FORMAT_R8G8B8A8_UINT;
    case 74: *bpp = 4; return VK_FORMAT_R8G8B8A8_SINT;
    case 71: *bpp = 4; return VK_FORMAT_R8G8B8A8_SRGB;
    case 80: *bpp = 4; return VK_FORMAT_B8G8R8A8_UNORM;
    case 81: *bpp = 4; return VK_FORMAT_B8G8R8A8_SRGB;
    case 105: *bpp = 8; return VK_FORMAT_R32G32_SFLOAT;
    case 115: *bpp = 8; return VK_FORMAT_R16G16B16A16_SFLOAT;
    case 110: *bpp = 8; return VK_FORMAT_R16G16B16A16_UNORM;
    case 113: *bpp = 8; return VK_FORMAT_R16G16B16A16_UINT;
    case 114: *bpp = 8; return VK_FORMAT_R16G16B16A16_SINT;
    case 123: *bpp = 16; return VK_FORMAT_R32G32B32A32_UINT;
    case 124: *bpp = 16; return VK_FORMAT_R32G32B32A32_SINT;
    case 125: *bpp = 16; return VK_FORMAT_R32G32B32A32_SFLOAT;
    /* mo-4zvmmv: BGRA10_XR and BGRA10_XR_sRGB, the formats of a visionOS app's layers. Vulkan has no such format: the image has the shader's linear values, and tex_copy_level
     * converts the contents. A value outside the format's range is therefore clamped at the end of the run, not by the draw. */
    case 552: case 553: *bpp = 8; return VK_FORMAT_R16G16B16A16_SFLOAT;
    default: *bpp = 0; return VK_FORMAT_UNDEFINED;
    }
}
static int xr10_fmt(int mtl) { return mtl == 552 || mtl == 553; }
static int depth_fmt(int mtl) { return mtl == 250 || mtl == 252 || mtl == 253 || mtl == 260; }   /* the depth and stencil formats of vkfmt */
/* the aspect that shaders and copies use, and all aspects of the image */
static VkImageAspectFlags fmt_aspect(int mtl) { return mtl == 253 ? VK_IMAGE_ASPECT_STENCIL_BIT : depth_fmt(mtl) ? VK_IMAGE_ASPECT_DEPTH_BIT : VK_IMAGE_ASPECT_COLOR_BIT; }
static VkImageAspectFlags image_aspects(int mtl) { return depth_fmt(mtl) && mtl != 250 ? VK_IMAGE_ASPECT_DEPTH_BIT | VK_IMAGE_ASPECT_STENCIL_BIT : fmt_aspect(mtl); }

IMTexture *im_texture_create(IMDevice *d, int format, int width, int height, int usage, char *err, size_t errlen) {
    return im_texture_create_ex(d, format, 2, width, height, 1, 1, usage, err, errlen);
}

IMTexture *im_texture_create_ex(IMDevice *d, int format, int type, int width, int height, int depth, int layers, int usage, char *err, size_t errlen) {
    return im_texture_create_mip(d, format, type, width, height, depth, layers, 1, 1, usage, err, errlen);
}

/* 10.INIX-714: the Vulkan view type of an MTLTextureType, and how many array layers a texture of it has */
static VkImageViewType view_type(int type) {
    switch (type) {
    case 0: return VK_IMAGE_VIEW_TYPE_1D; case 1: return VK_IMAGE_VIEW_TYPE_1D_ARRAY; case 3: case 8: return VK_IMAGE_VIEW_TYPE_2D_ARRAY;
    case 5: return VK_IMAGE_VIEW_TYPE_CUBE; case 6: return VK_IMAGE_VIEW_TYPE_CUBE_ARRAY; case 7: return VK_IMAGE_VIEW_TYPE_3D; default: return VK_IMAGE_VIEW_TYPE_2D;
    }
}
static int type_slices(int type, int layers) { return type == 5 ? 6 : type == 6 ? 6 * layers : (type == 1 || type == 3 || type == 8) ? layers : 1; }

static VkFormat srgb_storage_fmt(VkFormat f);
/* the bindless descriptors of a texture (sampled; storage too when it is one) */
static int tex_publish(IMDevice *d, IMTexture *t, char *err, size_t errlen) {
    uint32_t idx = 0; while (idx < MAX_TEX && d->tex_used[idx]) idx++;
    if (idx == MAX_TEX) { seterr(err, errlen, "too many textures"); return -1; }
    if (t->mtl_fmt == 1) {
        VkImageViewUsageCreateInfo usage = {VK_STRUCTURE_TYPE_IMAGE_VIEW_USAGE_CREATE_INFO, NULL, VK_IMAGE_USAGE_SAMPLED_BIT};
        VkImageViewCreateInfo view = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, &usage, 0, t->img, view_type(t->type), t->fmt,
            {VK_COMPONENT_SWIZZLE_ZERO, VK_COMPONENT_SWIZZLE_ZERO, VK_COMPONENT_SWIZZLE_ZERO, VK_COMPONENT_SWIZZLE_R},
            {t->aspect, (uint32_t)t->base_level, (uint32_t)t->levels, (uint32_t)t->base_slice, (uint32_t)t->slices}};
        if (vkCreateImageView(d->dev, &view, NULL, &t->aview) != VK_SUCCESS) {
            seterr(err, errlen, "cannot create the sampled A8Unorm view");
            return -1;
        }
    }
    /* Create all required views before publishing the slot. The caller releases them on error. */
    int mip_end = 1;
    if (t->storage && (t->type == 2 || t->type == 5 || t->type == 6)) {
        mip_end = t->levels < MAX_LEVEL_VIEWS ? t->levels : MAX_LEVEL_VIEWS;
        for (int l = 1; l < mip_end; l++) {
            VkImageViewUsageCreateInfo su = {VK_STRUCTURE_TYPE_IMAGE_VIEW_USAGE_CREATE_INFO, NULL, VK_IMAGE_USAGE_STORAGE_BIT};
            VkImageViewCreateInfo lvi = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, &su, 0, t->img, view_type(t->type), t->sview ? srgb_storage_fmt(t->fmt) : t->fmt, {0}, {t->aspect, (uint32_t)(t->base_level + l), 1, (uint32_t)t->base_slice, (uint32_t)t->slices}};
            VkImageView view;
            VkResult result = vkCreateImageView(d->dev, &lvi, NULL, &view);
            if (result != VK_SUCCESS) {
                seterr(err, errlen, "vkCreateImageView failed for storage mip level %d (%d)", l, result);
                return -1;
            }
            t->lv[l] = view;
        }
    }
    d->tex_used[idx] = 1; t->index = idx;
    int f = t->mtl_fmt;
    d->tex_unorm8[idx] = (t->type == 2 || t->type == 0) && t->levels == 1 && (f == 1 || f == 10 || f == 30 || f == 70 || f == 80);   /* 2D, one level, 8-bit unorm, not sRGB */
    d->tex_a8[idx] = f == 1;
    d->tex_srgbw[idx] = t->sview != VK_NULL_HANDLE;
    d->tex_f16u[idx] = 0;
    d->tex_swizzle[idx] = 0;
    VkDescriptorImageInfo di = {VK_NULL_HANDLE, t->aview ? t->aview : t->view, VK_IMAGE_LAYOUT_GENERAL}, ds = {VK_NULL_HANDLE, t->sview ? t->sview : t->view, VK_IMAGE_LAYOUT_GENERAL};
    VkWriteDescriptorSet w[2] = {{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, NULL, d->set, 0, idx, 1, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, &di, NULL, NULL},
                                 {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, NULL, d->set, 2, idx, 1, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, &ds, NULL, NULL}};
    vkUpdateDescriptorSets(d->dev, t->storage ? 2 : 1, w, 0, NULL);
    if (t->fmt == VK_FORMAT_R16G16B16A16_SFLOAT) {   /* 11.INIX-722: bit-exact half reads and gathers through an RGBA16Uint sampled view (2D_ARRAY for cubes) */
        VkImageViewUsageCreateInfo uu = {VK_STRUCTURE_TYPE_IMAGE_VIEW_USAGE_CREATE_INFO, NULL, VK_IMAGE_USAGE_SAMPLED_BIT};
        VkImageViewType uvt = (t->type == 5 || t->type == 6) ? VK_IMAGE_VIEW_TYPE_2D_ARRAY : view_type(t->type);
        VkImageViewCreateInfo uvi = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, &uu, 0, t->img, uvt, VK_FORMAT_R16G16B16A16_UINT, {0},
                                     {t->aspect, (uint32_t)t->base_level, (uint32_t)t->levels, (uint32_t)t->base_slice, (uint32_t)t->slices}};
        if (vkCreateImageView(d->dev, &uvi, NULL, &t->uview) == VK_SUCCESS) {
            d->tex_f16u[idx] = 1;
            VkDescriptorImageInfo udi = {VK_NULL_HANDLE, t->uview, VK_IMAGE_LAYOUT_GENERAL};
            VkWriteDescriptorSet uw = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, NULL, d->set, 0, idx + MAX_TEX, 1, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, &udi, NULL, NULL};
            vkUpdateDescriptorSets(d->dev, 1, &uw, 0, NULL);
        } else { t->uview = VK_NULL_HANDLE; }
    }
    for (int l = 1; l < mip_end; l++) {
        VkDescriptorImageInfo ldi = {VK_NULL_HANDLE, t->lv[l], VK_IMAGE_LAYOUT_GENERAL};
        VkWriteDescriptorSet lw = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, NULL, d->set, 2, idx + (uint32_t)l * MAX_TEX, 1, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, &ldi, NULL, NULL};
        vkUpdateDescriptorSets(d->dev, 1, &lw, 0, NULL);
    }
    return 0;
}

int im_texture_set_swizzle(IMTexture *t, const uint8_t channels[4], char *err, size_t errlen) {
    static const VkComponentSwizzle rgba[] = {
        VK_COMPONENT_SWIZZLE_ZERO, VK_COMPONENT_SWIZZLE_ONE, VK_COMPONENT_SWIZZLE_R,
        VK_COMPONENT_SWIZZLE_G, VK_COMPONENT_SWIZZLE_B, VK_COMPONENT_SWIZZLE_A
    };
    static const VkComponentSwizzle alpha[] = {
        VK_COMPONENT_SWIZZLE_ZERO, VK_COMPONENT_SWIZZLE_ONE, VK_COMPONENT_SWIZZLE_ZERO,
        VK_COMPONENT_SWIZZLE_ZERO, VK_COMPONENT_SWIZZLE_ZERO, VK_COMPONENT_SWIZZLE_R
    };
    for (int i = 0; i < 4; i++) if (channels[i] >= sizeof rgba / sizeof rgba[0]) {
        seterr(err, errlen, "invalid texture swizzle channel %u", channels[i]);
        return -1;
    }
    const VkComponentSwizzle *map = t->mtl_fmt == 1 ? alpha : rgba;
    VkImageViewUsageCreateInfo usage = {VK_STRUCTURE_TYPE_IMAGE_VIEW_USAGE_CREATE_INFO, NULL, VK_IMAGE_USAGE_SAMPLED_BIT};
    VkImageViewCreateInfo view = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, &usage, 0, t->img, view_type(t->type), t->fmt,
        {map[channels[0]], map[channels[1]], map[channels[2]], map[channels[3]]},
        {t->aspect, (uint32_t)t->base_level, (uint32_t)t->levels, (uint32_t)t->base_slice, (uint32_t)t->slices}};
    IMDevice *d = t->d;
    VkImageView sampled;
    if (vkCreateImageView(d->dev, &view, NULL, &sampled) != VK_SUCCESS) {
        seterr(err, errlen, "cannot create the swizzled sampled view");
        return -1;
    }
    VkDescriptorImageInfo image = {VK_NULL_HANDLE, sampled, VK_IMAGE_LAYOUT_GENERAL};
    VkWriteDescriptorSet write = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, NULL, d->set, 0, t->index, 1, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, &image, NULL, NULL};
    vkUpdateDescriptorSets(d->dev, 1, &write, 0, NULL);
    if (t->aview) vkDestroyImageView(d->dev, t->aview, NULL);
    t->aview = sampled;
    const unsigned identity = 2 | 3 << 3 | 4 << 6 | 5 << 9;
    d->tex_swizzle[t->index] = (channels[0] | channels[1] << 3 | channels[2] << 6 | channels[3] << 9) ^ identity;
    // The integer alias cannot represent a swizzle constant of half 1.
    d->tex_f16u[t->index] = 0;
    return 0;
}

/* 10.INIX-715: the unorm format of the same size as an sRGB format (Vulkan has no sRGB storage images), or VK_FORMAT_UNDEFINED */
static VkFormat srgb_storage_fmt(VkFormat f) {
    return f == VK_FORMAT_R8G8B8A8_SRGB ? VK_FORMAT_R8G8B8A8_UNORM : f == VK_FORMAT_B8G8R8A8_SRGB ? VK_FORMAT_B8G8R8A8_UNORM : VK_FORMAT_UNDEFINED;
}
/* the storage view of an sRGB texture: its subresources in the unorm format, storage usage only */
static VkImageView srgb_storage_view(IMDevice *d, VkImage img, VkImageViewType vt, VkFormat f, VkImageSubresourceRange r) {
    VkImageViewUsageCreateInfo su = {VK_STRUCTURE_TYPE_IMAGE_VIEW_USAGE_CREATE_INFO, NULL, VK_IMAGE_USAGE_STORAGE_BIT};
    VkImageViewCreateInfo si = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, &su, 0, img, vt, srgb_storage_fmt(f), {0}, r};
    VkImageView v = VK_NULL_HANDLE;
    return vkCreateImageView(d->dev, &si, NULL, &v) == VK_SUCCESS ? v : VK_NULL_HANDLE;
}

/* type: MTLTextureType raw (0 1D, 1 1D array, 2 2D, 3 2D array, 4 2D multisample, 5 cube, 6 cube array, 7 3D, 8 2D multisample array); layers: the array length (cubes: of cubes) */
static void attachment_slices(IMTexture *t) {
    VkImageViewCreateInfo vi = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, NULL, 0, t->img, VK_IMAGE_VIEW_TYPE_2D_ARRAY, t->fmt, {0},
                                {image_aspects(t->mtl_fmt), (uint32_t)t->base_level, 1, (uint32_t)t->base_slice, (uint32_t)t->slices}};
    if (vkCreateImageView(t->d->dev, &vi, NULL, &t->dsview) != VK_SUCCESS) t->dsview = VK_NULL_HANDLE;
}
/* the view of T that a pass over LAYERS layers draws into */
static VkImageView attachment_view(const IMTexture *t, uint32_t layers) { return layers > 1 ? (t->dsview ? t->dsview : t->view) : t->rtview ? t->rtview : t->view; }

IMTexture *im_texture_create_mip(IMDevice *d, int format, int type, int width, int height, int depth, int layers, int levels, int samples, int usage, char *err, size_t errlen) {
    if (type < 0 || type > 8) { seterr(err, errlen, "texture type %d is not supported", type); return NULL; }
    if (type != 7) depth = 1;
    if (type == 0 || type == 1) height = 1;
    if (depth < 1) depth = 1;
    if (layers < 1) layers = 1;
    if (levels < 1) levels = 1;
    if (samples < 1 || (type != 4 && type != 8)) samples = 1;
    if ((type == 5 || type == 6) && width != height) { seterr(err, errlen, "cube texture of %dx%d", width, height); return NULL; }
    /* mo-4zvmmv: no Metal device lets a shader write a depth or stencil format. visionOS's renderer asks for that usage all the same and then only draws to the texture. */
    if (depth_fmt(format)) usage &= ~2;
    int slices = type_slices(type, layers);
    VkImageAspectFlags aspect = fmt_aspect(format), every = image_aspects(format);
    IMTexture *t = calloc(1, sizeof *t); t->d = d; t->mtl_fmt = format; t->aspect = aspect; t->w = width; t->h = height; t->usage = usage; t->type = type; t->depth = depth; t->layers = slices;
    t->levels = levels; t->slices = slices; t->samples = samples;
    t->fmt = vkfmt(format, &t->bpp);
    if (t->fmt == VK_FORMAT_UNDEFINED) { seterr(err, errlen, "pixel format %d is not supported", format); free(t); return NULL; }
    VkFormatProperties fp; vkGetPhysicalDeviceFormatProperties(d->phys, t->fmt, &fp);
    VkImageUsageFlags u = VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    int storage = (usage & 2) && (fp.optimalTilingFeatures & VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT) && samples == 1;
    /* 10.INIX-715: an sRGB texture a shader writes is stored through a unorm view; the shader encodes and decodes (bit 33 of its handle) */
    int srgbw = 0;
    if ((usage & 2) && !storage && samples == 1 && srgb_storage_fmt(t->fmt) != VK_FORMAT_UNDEFINED) {
        VkFormatProperties up; vkGetPhysicalDeviceFormatProperties(d->phys, srgb_storage_fmt(t->fmt), &up);
        srgbw = storage = (up.optimalTilingFeatures & VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT) != 0;
    }
    /* an 8-bit unorm render target is also a storage image when the device can blend in the shader, which reads and writes it as one */
    int sbtarget = d->interlock && (usage & 4) && samples == 1 && (t->fmt == VK_FORMAT_R8G8B8A8_UNORM || t->fmt == VK_FORMAT_B8G8R8A8_UNORM) && (fp.optimalTilingFeatures & VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT);
    if ((usage & 2) && !storage) { seterr(err, errlen, "pixel format %d cannot be a shader-write texture on this device", format); free(t); return NULL; }
    storage |= sbtarget; t->storage = storage;
    if (storage) u |= VK_IMAGE_USAGE_STORAGE_BIT;
    if ((usage & 4) && (fp.optimalTilingFeatures & VK_FORMAT_FEATURE_COLOR_ATTACHMENT_BIT)) u |= VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
    if (depth_fmt(format)) u |= VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT;
    VkImageCreateInfo ii = {VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ii.imageType = type == 7 ? VK_IMAGE_TYPE_3D : (type == 0 || type == 1) ? VK_IMAGE_TYPE_1D : VK_IMAGE_TYPE_2D; ii.format = t->fmt;
    /* views in another format of the same size (newTextureViewWithPixelFormat:) need a mutable format; a cube needs a cube-compatible image */
    ii.flags = (!depth_fmt(format) ? VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT | VK_IMAGE_CREATE_EXTENDED_USAGE_BIT : 0) | ((type == 5 || type == 6) ? VK_IMAGE_CREATE_CUBE_COMPATIBLE_BIT : 0);
    ii.extent = (VkExtent3D){(uint32_t)width, (uint32_t)height, (uint32_t)depth};
    ii.mipLevels = (uint32_t)levels; ii.arrayLayers = (uint32_t)slices; ii.samples = (VkSampleCountFlagBits)samples; ii.tiling = VK_IMAGE_TILING_OPTIMAL; ii.usage = u; ii.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    if (samples > 1) {
        VkImageFormatProperties props;
        if ((samples & (samples - 1)) ||
            vkGetPhysicalDeviceImageFormatProperties(d->phys, ii.format, ii.imageType, ii.tiling,
                                                      ii.usage, ii.flags, &props) != VK_SUCCESS ||
            !(props.sampleCounts & ii.samples)) {
            seterr(err, errlen, "sample count %d is not supported for pixel format %d", samples, format);
            free(t);
            return NULL;
        }
    }
    int resolve_format = (t->fmt == VK_FORMAT_R8G8B8A8_UNORM && (type == 2 || type == 3)) ||
                         (t->fmt == VK_FORMAT_R16G16B16A16_SFLOAT && (type == 2 || type == 3));
    if (d->shader_resolve && !storage && samples == 1 && (usage & 4) &&
        resolve_format && (fp.optimalTilingFeatures & VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT)) {
        VkImageFormatProperties props;
        VkImageUsageFlags resolve_usage = u | VK_IMAGE_USAGE_STORAGE_BIT;
        if (vkGetPhysicalDeviceImageFormatProperties(d->phys, ii.format, ii.imageType, ii.tiling,
                                                      resolve_usage, ii.flags, &props) == VK_SUCCESS &&
            (uint32_t)width <= props.maxExtent.width && (uint32_t)height <= props.maxExtent.height &&
            ii.mipLevels <= props.maxMipLevels && ii.arrayLayers <= props.maxArrayLayers &&
            (props.sampleCounts & VK_SAMPLE_COUNT_1_BIT)) {
            ii.usage = resolve_usage;
            t->storage = 1;
        }
    }
    if (vkCreateImage(d->dev, &ii, NULL, &t->img) != VK_SUCCESS) { seterr(err, errlen, "vkCreateImage failed (type %d, %d levels, %d samples)", type, levels, samples); free(t); return NULL; }
    VkMemoryRequirements mr; vkGetImageMemoryRequirements(d->dev, t->img, &mr);
    VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, mr.size, (uint32_t)memtype(d, mr.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, 0)};
    vkAllocateMemory(d->dev, &ai, NULL, &t->mem); vkBindImageMemory(d->dev, t->img, t->mem, 0);
    VkImageViewUsageCreateInfo nu = {VK_STRUCTURE_TYPE_IMAGE_VIEW_USAGE_CREATE_INFO, NULL, u & ~(VkImageUsageFlags)VK_IMAGE_USAGE_STORAGE_BIT};   /* the sRGB views of an srgbw texture */
    VkImageViewCreateInfo vi = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, srgbw ? &nu : NULL, 0, t->img, view_type(type), t->fmt, {0}, {aspect, 0, (uint32_t)levels, 0, (uint32_t)slices}};
    VkImageView view = VK_NULL_HANDLE;
    VkResult view_result = vkCreateImageView(d->dev, &vi, NULL, &view);
    if (view_result == VK_SUCCESS) {
        t->view = view;
        if (srgbw) t->sview = srgb_storage_view(d, t->img, view_type(type), t->fmt, vi.subresourceRange);
    }
    if (view_result != VK_SUCCESS || (srgbw && !t->sview)) {
        seterr(err, errlen, "cannot create the image views for pixel format %d", format);
        t->index = MAX_TEX;
        im_texture_release(t);
        return NULL;
    }
    t->rtview = t->view;
    if (levels > 1 || slices > 1 || type == 0 || type == 1 || every != aspect) {   /* render passes draw into level 0 of slice 0 */
        VkImageViewCreateInfo rv = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, srgbw ? &nu : NULL, 0, t->img, (type == 0 || type == 1) ? VK_IMAGE_VIEW_TYPE_1D : type == 7 ? VK_IMAGE_VIEW_TYPE_3D : VK_IMAGE_VIEW_TYPE_2D,
                                    t->fmt, {0}, {every, 0, 1, 0, 1}};
        VkImageView rtview = VK_NULL_HANDLE;
        if (vkCreateImageView(d->dev, &rv, NULL, &rtview) == VK_SUCCESS) t->rtview = rtview;
        if (every != aspect && slices > 1) attachment_slices(t);
    }
    VkCommandBuffer cb = once_begin(d);
    VkImageSubresourceRange rng = {every, 0, (uint32_t)levels, 0, (uint32_t)slices};
    VkImageMemoryBarrier ib = {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, NULL, 0, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_GENERAL,
                               VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, t->img, rng};
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, NULL, 0, NULL, 1, &ib);
    VkClearColorValue zero = {{0}}; VkClearDepthStencilValue zd = {0, 0};
    if (depth_fmt(format)) vkCmdClearDepthStencilImage(cb, t->img, VK_IMAGE_LAYOUT_GENERAL, &zd, 1, &rng);
    else vkCmdClearColorImage(cb, t->img, VK_IMAGE_LAYOUT_GENERAL, &zero, 1, &rng);
    full_barrier(cb);
    once_end(d, cb);
    if (tex_publish(d, t, err, errlen)) { t->index = MAX_TEX; im_texture_release(t); return NULL; }
    return t;
}

/* 10.INIX-714: a view (newTextureViewWithPixelFormat:textureType:levels:slices:) of FORMAT and TYPE over levels [level0, level0 + nlevels) and slices [slice0, slice0 + nslices)
 * of BASE, with its own bindless index. It shares BASE's memory and must not outlive it. */
IMTexture *im_texture_view(IMTexture *base, int format, int type, int level0, int nlevels, int slice0, int nslices, char *err, size_t errlen) {
    IMDevice *d = base->d;
    while (base->parent) { level0 += base->base_level; slice0 += base->base_slice; base = base->parent; }
    if (level0 < 0 || nlevels < 1 || level0 + nlevels > base->levels || slice0 < 0 || nslices < 1 || slice0 + nslices > base->slices) {
        seterr(err, errlen, "view of levels %d+%d and slices %d+%d outside the texture (%d levels, %d slices)", level0, nlevels, slice0, nslices, base->levels, base->slices); return NULL;
    }
    IMTexture *t = calloc(1, sizeof *t); *t = *base; t->parent = base; t->mtl_fmt = format; t->type = type; t->levels = nlevels; t->slices = nslices; t->layers = nslices;
    t->base_level = level0; t->base_slice = slice0; t->shadow = NULL; t->mem = VK_NULL_HANDLE; t->rtview = VK_NULL_HANDLE; t->dsview = VK_NULL_HANDLE; t->aview = VK_NULL_HANDLE; t->sview = VK_NULL_HANDLE; t->uview = VK_NULL_HANDLE; memset(t->lv, 0, sizeof t->lv);
    t->w = base->w >> level0 ? base->w >> level0 : 1; t->h = base->h >> level0 ? base->h >> level0 : 1; t->depth = base->depth >> level0 ? base->depth >> level0 : 1;
    int bpp; t->fmt = vkfmt(format, &bpp);
    /* the image of 552 and 553 does not have their bits, so no other format can view it, and they can view no other */
    if (t->fmt == VK_FORMAT_UNDEFINED || bpp != base->bpp || ((xr10_fmt(format) || xr10_fmt(base->mtl_fmt)) && format != base->mtl_fmt)) { seterr(err, errlen, "view in pixel format %d of a texture in format %d", format, base->mtl_fmt); free(t); return NULL; }
    VkFormatProperties fp; vkGetPhysicalDeviceFormatProperties(d->phys, t->fmt, &fp);
    t->storage = base->storage && (fp.optimalTilingFeatures & VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT);
    int srgbw = base->storage && !t->storage && srgb_storage_fmt(t->fmt) != VK_FORMAT_UNDEFINED;   /* 10.INIX-715: as in im_texture_create_mip */
    VkImageViewUsageCreateInfo vu = {VK_STRUCTURE_TYPE_IMAGE_VIEW_USAGE_CREATE_INFO, NULL, VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT |
                                  (t->storage ? VK_IMAGE_USAGE_STORAGE_BIT : 0) | ((base->usage & 4) && (fp.optimalTilingFeatures & VK_FORMAT_FEATURE_COLOR_ATTACHMENT_BIT) ? VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT : 0)};
    VkImageViewCreateInfo vi = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, !depth_fmt(base->mtl_fmt) ? &vu : NULL, 0, base->img, view_type(type), t->fmt, {0},
                                {base->aspect, (uint32_t)level0, (uint32_t)nlevels, (uint32_t)slice0, (uint32_t)nslices}};
    if (vkCreateImageView(d->dev, &vi, NULL, &t->view) != VK_SUCCESS) { seterr(err, errlen, "vkCreateImageView failed for a view of type %d", type); free(t); return NULL; }
    if (srgbw) {
        t->sview = srgb_storage_view(d, base->img, view_type(type), t->fmt, vi.subresourceRange);
        if (!t->sview) {
            seterr(err, errlen, "cannot create the sRGB storage view for pixel format %d", format);
            t->index = MAX_TEX;
            im_texture_release(t);
            return NULL;
        }
        t->storage = 1;
    }
    VkImageViewCreateInfo rv = vi; rv.viewType = (type == 0 || type == 1) ? VK_IMAGE_VIEW_TYPE_1D : type == 7 ? VK_IMAGE_VIEW_TYPE_3D : VK_IMAGE_VIEW_TYPE_2D;
    rv.subresourceRange.levelCount = 1; rv.subresourceRange.layerCount = 1; rv.subresourceRange.aspectMask = image_aspects(base->mtl_fmt);
    if (vkCreateImageView(d->dev, &rv, NULL, &t->rtview) != VK_SUCCESS) t->rtview = t->view;
    if (nslices > 1 && image_aspects(base->mtl_fmt) != base->aspect) attachment_slices(t);
    if (tex_publish(d, t, err, errlen)) { t->index = MAX_TEX; im_texture_release(t); return NULL; }
    return t;
}

/* mo-4zvmmv: the contents of formats 552 and 553, as Apple documents them: blue, green, red and alpha in the upper 10 bits of 16, shader value = (code - 384) / 510. In 553 the colours
 * then take the sRGB transform, which is odd about 0 (Apple's range, -0.5271 to 1.66894, is that of the codes 0 and 1022). Alpha is clamped to 0...1. Half floats are close
 * enough together to keep every code. */
static uint16_t xr10_half[3][1024], xr10_code[3][65536];   /* 552's colours, 553's colours, alpha */
static float xr10_decode(int kind, int code) {
    float v = (float)(code - 384) / 510.0f, a = fabsf(v);
    if (kind == 2) return v < 0 ? 0 : v > 1 ? 1 : v;
    return kind ? copysignf(a <= 0.04045f ? a / 12.92f : powf((a + 0.055f) / 1.055f, 2.4f), v) : v;
}
static int xr10_encode(int kind, float v) {
    float a = fabsf(v);
    if (v != v) return 384;
    if (kind == 2) v = v < 0 ? 0 : v > 1 ? 1 : v;
    else if (kind) v = copysignf(a <= 0.0031308f ? a * 12.92f : 1.055f * powf(a, 1 / 2.4f) - 0.055f, v);
    v = floorf(v * 510.0f + 384.5f);
    return v < 0 ? 0 : v > 1023 ? 1023 : (int)v;
}
static void xr10_tables(void) {
    for (int k = 0; k < 3; k++) {
        for (int i = 0; i < 1024; i++) { _Float16 h = (_Float16)xr10_decode(k, i); memcpy(&xr10_half[k][i], &h, 2); }
        for (int i = 0; i < 65536; i++) { uint16_t b = (uint16_t)i; _Float16 h; memcpy(&h, &b, 2); xr10_code[k][i] = (uint16_t)(xr10_encode(k, (float)h) << 6); }
    }
}
/* N texels between the image's RGBA16Float and the contents' BGRA10_XR */
static void xr10_row(int mtl, uint16_t *to, const uint16_t *from, int n, int upload) {
    static pthread_once_t once = PTHREAD_ONCE_INIT; pthread_once(&once, xr10_tables);
    int k = mtl == 553;
    for (int i = 0; i < n; i++, to += 4, from += 4) {
        uint16_t x = from[0], y = from[1], z = from[2], w = from[3];
        if (upload) { to[0] = xr10_half[k][z >> 6]; to[1] = xr10_half[k][y >> 6]; to[2] = xr10_half[k][x >> 6]; to[3] = xr10_half[2][w >> 6]; }
        else { to[0] = xr10_code[k][z]; to[1] = xr10_code[k][y]; to[2] = xr10_code[k][x]; to[3] = xr10_code[2][w]; }
    }
}

static int tex_copy_level(IMTexture *t, int level, int x, int y, int z, int w, int h, int dd, int slice, void *bytes, size_t bpr, size_t bpi, int upload) {
    IMDevice *d = t->d; int tb = t->mtl_fmt == 260 ? 4 : t->bpp; size_t row = (size_t)w * tb, img = row * (size_t)h;   /* 260: the depth aspect, 4 of each 8 bytes */
    level += t->base_level; slice += t->base_slice;
    if (dd < 1) dd = 1;
    if (!bpi) bpi = bpr * (size_t)h;
    IMBuffer *s = im_buffer_create(d, img * (size_t)dd, NULL); if (!s) return -1;
    if (upload) for (int k = 0; k < dd; k++) for (int r = 0; r < h; r++) {
        if (xr10_fmt(t->mtl_fmt)) xr10_row(t->mtl_fmt, (uint16_t *)((char *)s->map + k * img + r * row), (const uint16_t *)((char *)bytes + k * bpi + r * bpr), w, 1);
        else if (tb == t->bpp) memcpy((char *)s->map + k * img + r * row, (char *)bytes + k * bpi + r * bpr, row);
        else for (int q = 0; q < w; q++) memcpy((char *)s->map + k * img + r * row + q * tb, (char *)bytes + k * bpi + r * bpr + q * t->bpp, tb);
    }
    VkCommandBuffer cb = once_begin(d);
    full_barrier(cb);
    VkBufferImageCopy c = {0, 0, 0, {t->aspect, (uint32_t)level, (uint32_t)slice, 1}, {x, y, z}, {(uint32_t)w, (uint32_t)h, (uint32_t)dd}};
    if (upload) vkCmdCopyBufferToImage(cb, s->buf, t->img, VK_IMAGE_LAYOUT_GENERAL, 1, &c);
    else vkCmdCopyImageToBuffer(cb, t->img, VK_IMAGE_LAYOUT_GENERAL, s->buf, 1, &c);
    full_barrier(cb);
    int r = once_end(d, cb);
    if (!upload) for (int k = 0; k < dd; k++) for (int q = 0; q < h; q++) {
        if (xr10_fmt(t->mtl_fmt)) xr10_row(t->mtl_fmt, (uint16_t *)((char *)bytes + k * bpi + q * bpr), (const uint16_t *)((char *)s->map + k * img + q * row), w, 0);
        else if (tb == t->bpp) memcpy((char *)bytes + k * bpi + q * bpr, (char *)s->map + k * img + q * row, row);
        else for (int x0 = 0; x0 < w; x0++) { memcpy((char *)bytes + k * bpi + q * bpr + x0 * t->bpp, (char *)s->map + k * img + q * row + x0 * tb, tb); memset((char *)bytes + k * bpi + q * bpr + x0 * t->bpp + tb, 0, t->bpp - tb); }
    }
    im_buffer_release(s);
    return r;
}
static int tex_copy(IMTexture *t, int x, int y, int z, int w, int h, int dd, int slice, void *bytes, size_t bpr, size_t bpi, int upload) {
    return tex_copy_level(t, 0, x, y, z, w, h, dd, slice, bytes, bpr, bpi, upload);
}
int im_texture_replace_level(IMTexture *t, int level, int slice, int x, int y, int z, int w, int h, int d, const void *bytes, size_t bpr, size_t bpi) {
    return tex_copy_level(t, level, x, y, z, w, h, d, slice, (void *)bytes, bpr, bpi, 1);
}
int im_texture_get_level(IMTexture *t, int level, int slice, int x, int y, int z, int w, int h, int d, void *bytes, size_t bpr, size_t bpi) {
    return tex_copy_level(t, level, x, y, z, w, h, d, slice, bytes, bpr, bpi, 0);
}
int im_texture_replace(IMTexture *t, int x, int y, int w, int h, const void *bytes, size_t bpr) { return tex_copy(t, x, y, 0, w, h, 1, 0, (void *)bytes, bpr, 0, 1); }
int im_texture_get(IMTexture *t, int x, int y, int w, int h, void *bytes, size_t bpr) { return tex_copy(t, x, y, 0, w, h, 1, 0, bytes, bpr, 0, 0); }
int im_texture_replace_ex(IMTexture *t, int x, int y, int z, int w, int h, int dd, int slice, const void *bytes, size_t bpr, size_t bpi) {
    return tex_copy(t, x, y, z, w, h, dd, slice, (void *)bytes, bpr, bpi, 1);
}
int im_texture_get_ex(IMTexture *t, int x, int y, int z, int w, int h, int dd, int slice, void *bytes, size_t bpr, size_t bpi) {
    return tex_copy(t, x, y, z, w, h, dd, slice, bytes, bpr, bpi, 0);
}
uint32_t im_texture_index(IMTexture *t) { return t->index; }
int im_texture_width(IMTexture *t) { return t->w; }
int im_texture_height(IMTexture *t) { return t->h; }
int im_texture_format(IMTexture *t) { return t->mtl_fmt; }
void im_texture_release(IMTexture *t) {
    if (!t) return;
    IMDevice *d = t->d; vkDeviceWaitIdle(d->dev);
    im_texture_release(t->shadow);
    if (t->index < MAX_TEX) { d->tex_used[t->index] = 0; d->tex_f16u[t->index] = 0; }
    if (t->rtview && t->rtview != t->view) vkDestroyImageView(d->dev, t->rtview, NULL);
    if (t->dsview) vkDestroyImageView(d->dev, t->dsview, NULL);
    for (int l = 1; l < MAX_LEVEL_VIEWS; l++) if (t->lv[l]) vkDestroyImageView(d->dev, t->lv[l], NULL);
    if (t->uview) vkDestroyImageView(d->dev, t->uview, NULL);
    if (t->aview) vkDestroyImageView(d->dev, t->aview, NULL);
    if (t->sview) vkDestroyImageView(d->dev, t->sview, NULL);
    if (t->view) vkDestroyImageView(d->dev, t->view, NULL);
    if (!t->parent) { vkDestroyImage(d->dev, t->img, NULL); vkFreeMemory(d->dev, t->mem, NULL); }
    free(t);
}

static VkSamplerAddressMode vkaddr(int m) {
    switch (m) { case 2: return VK_SAMPLER_ADDRESS_MODE_REPEAT; case 3: return VK_SAMPLER_ADDRESS_MODE_MIRRORED_REPEAT; case 4: case 5: return VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_BORDER;
                 case 1: return VK_SAMPLER_ADDRESS_MODE_MIRROR_CLAMP_TO_EDGE; default: return VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE; }
}
IMSampler *im_sampler_create(IMDevice *d, int minf, int magf, int mipf, int s, int t, int r, int normalized) {
    return im_sampler_create_aniso(d, minf, magf, mipf, s, t, r, normalized, 1);
}
/* 10.INIX-714: max_anisotropy above 1 (constexpr samplers); without the device feature it is dropped, which changes nothing at an explicit level */
IMSampler *im_sampler_create_aniso(IMDevice *d, int minf, int magf, int mipf, int s, int t, int r, int normalized, int aniso) {
    return im_sampler_create_cmp(d, minf, magf, mipf, s, t, r, normalized, aniso, -1);
}
IMSampler *im_sampler_create_cmp(IMDevice *d, int minf, int magf, int mipf, int s, int t, int r, int normalized, int aniso, int cmp) {
    /* 10.INIX-715: one slot per distinct state. A RealityKit process makes hundreds of sampler states and constexpr samplers of a few kinds;
     * one slot each ran out of the 256 */
    int key[9] = {minf, magf, mipf, s, t, r, normalized, aniso, cmp};
    for (int i = 0; i < MAX_SMP; i++) if (d->smp_used[i] && d->smp[i] && !memcmp(d->smp[i]->key, key, sizeof key)) { d->smp[i]->refs++; return d->smp[i]; }
    IMSampler *x = calloc(1, sizeof *x); x->d = d; memcpy(x->key, key, sizeof key); x->refs = 1;
    VkSamplerCreateInfo si = {VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
    si.minFilter = minf ? VK_FILTER_LINEAR : VK_FILTER_NEAREST; si.magFilter = magf ? VK_FILTER_LINEAR : VK_FILTER_NEAREST;
    si.mipmapMode = mipf == 2 ? VK_SAMPLER_MIPMAP_MODE_LINEAR : VK_SAMPLER_MIPMAP_MODE_NEAREST;
    si.addressModeU = vkaddr(s); si.addressModeV = vkaddr(t); si.addressModeW = vkaddr(r);
    si.maxLod = mipf ? VK_LOD_CLAMP_NONE : 0.25f; si.unnormalizedCoordinates = normalized ? VK_FALSE : VK_TRUE;
    si.borderColor = VK_BORDER_COLOR_FLOAT_TRANSPARENT_BLACK;
    if (aniso > 1 && d->aniso && normalized) { si.anisotropyEnable = VK_TRUE; si.maxAnisotropy = (float)aniso; }
    if (cmp >= 0 && cmp <= 7) { si.compareEnable = VK_TRUE; si.compareOp = (VkCompareOp)cmp; }
    vkCreateSampler(d->dev, &si, NULL, &x->s);
    VkSamplerCreateInfo nsi = si;   /* 11.INIX-722: nearest integer-border twin for bit-exact uint gathers of RGBA16Float textures */
    nsi.minFilter = VK_FILTER_NEAREST; nsi.magFilter = VK_FILTER_NEAREST; nsi.mipmapMode = VK_SAMPLER_MIPMAP_MODE_NEAREST;
    nsi.borderColor = VK_BORDER_COLOR_INT_TRANSPARENT_BLACK; nsi.anisotropyEnable = VK_FALSE; nsi.compareEnable = VK_FALSE;
    vkCreateSampler(d->dev, &nsi, NULL, &x->ns);
    uint32_t idx = 0; while (idx < MAX_SMP && d->smp_used[idx]) idx++;
    if (idx == MAX_SMP) { vkDestroySampler(d->dev, x->ns, NULL); vkDestroySampler(d->dev, x->s, NULL); free(x); return NULL; }
    d->smp_used[idx] = 1; x->index = idx; d->smp[idx] = x;
    d->smp_linear[idx] = minf && magf && !mipf && normalized;
    VkDescriptorImageInfo di[2] = {{x->s, VK_NULL_HANDLE, VK_IMAGE_LAYOUT_UNDEFINED}, {x->ns, VK_NULL_HANDLE, VK_IMAGE_LAYOUT_UNDEFINED}};
    VkWriteDescriptorSet w[2] = {
        {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, NULL, d->set, 1, idx, 1, VK_DESCRIPTOR_TYPE_SAMPLER, &di[0], NULL, NULL},
        {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, NULL, d->set, 1, idx + MAX_SMP, 1, VK_DESCRIPTOR_TYPE_SAMPLER, &di[1], NULL, NULL}};
    vkUpdateDescriptorSets(d->dev, 2, w, 0, NULL);
    return x;
}
uint32_t im_sampler_index(IMSampler *s) { return s->index; }
void im_sampler_release(IMSampler *s) {
    if (!s) return;
    if (--s->refs > 0) return;
    vkDeviceWaitIdle(s->d->dev); s->d->smp_used[s->index] = 0; s->d->smp[s->index] = NULL;
    vkDestroySampler(s->d->dev, s->ns, NULL); vkDestroySampler(s->d->dev, s->s, NULL); free(s);
}

/* ------------------------------------------------------------------------------------------------------------------------------------------------------------------ */
static char *slurp(const char *path, size_t *len) {
    FILE *f = fopen(path, "rb"); if (!f) return NULL;
    fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
    char *b = malloc((size_t)n + 1); if (fread(b, 1, (size_t)n, f) != (size_t)n) { fclose(f); free(b); return NULL; }
    b[n] = 0; fclose(f); if (len) *len = (size_t)n; return b;
}

static const char *translator(void) {
    const char *e = getenv("INIX_AIR2SPV");
    return e && *e ? e : INIX_AIR2SPV;
}

static void rmtree(const char *dir) {
    pid_t p = fork();
    if (p == 0) { execlp("rm", "rm", "-rf", dir, (char *)NULL); _exit(127); }
    int st; waitpid(p, &st, 0);
}

static void add_arg(LibFn *f, int kind, int slot, int size, const char *access, const char *type, const char *name) {
    f->args = realloc(f->args, sizeof(FArg) * (size_t)(f->narg + 1));
    FArg *a = &f->args[f->narg++]; a->kind = kind; a->slot = slot; a->size = size; a->fc = 0; a->wr = 0;
    snprintf(a->access, sizeof a->access, "%s", access); snprintf(a->type, sizeof a->type, "%s", type); snprintf(a->name, sizeof a->name, "%s", name);
}

/* Free the stitching inputs once the host disconnects. Existing pipelines only use the
 * translated parts of the library, whose lifetime is unchanged. */
void im_library_discard_stitch_data(IMLibrary *l) {
    free(l->source);
    l->source = NULL;
    l->source_len = 0;
    free(l->stitch_modules);
    l->stitch_modules = NULL;
    l->stitch_modules_len = 0;
    for (int i = 0; i < l->n; i++) {
        free(l->fns[i].graph);
        l->fns[i].graph = NULL;
        l->fns[i].graph_len = 0;
    }
}

static void destroy_library(IMLibrary *l) {
    im_library_discard_stitch_data(l);
    for (int i = 0; i < l->n; i++) {
        LibFn *f = &l->fns[i];
        free(f->spv);
        if (f->colour_variants) {
            for (int kind = 0; kind < 2; kind++)
                for (int loc = 0; loc < 8; loc++) free(f->colour_variants->shader[kind][loc].spv);
            free(f->colour_variants);
        }
        free(f->rtoption);
        free(f->tvspv);
        free(f->tcspv);
        free(f->consts);
        free(f->args);
        free(f->mem);
        free(f->meta);
    }
    free(l->fns);
    free(l);
}

static IMLibrary *translate_library(IMDevice *d, const void *data, size_t len, const char *mode, char *err, size_t errlen) {
    char dir[] = "/tmp/inixmtl-XXXXXX";
    const char *tmp = getenv("INIX_MTL_TMPDIR");
    char tdir[512];
    if (tmp && *tmp) { snprintf(tdir, sizeof tdir, "%s/inixmtl-XXXXXX", tmp); if (!mkdtemp(tdir)) { seterr(err, errlen, "mkdtemp: %s", strerror(errno)); return NULL; } }
    else { if (!mkdtemp(dir)) { seterr(err, errlen, "mkdtemp: %s", strerror(errno)); return NULL; } strcpy(tdir, dir); }
    char path[600], out[600], log[600];
    snprintf(path, sizeof path, "%s/lib.metallib", tdir); snprintf(out, sizeof out, "%s/out", tdir); snprintf(log, sizeof log, "%s/log.txt", tdir);
    int builtin_shader = mode && (!strcmp(mode, "--resolve-rgba8") || !strcmp(mode, "--resolve-rgba16f") ||
                                  !strcmp(mode, "--tile-msaa-extract") || !strcmp(mode, "--tile-msaa-scatter"));
    if (!builtin_shader) {
        FILE *f = fopen(path, "wb");
        int wrote = f && fwrite(data, 1, len, f) == len;
        if (f && fclose(f)) wrote = 0;
        if (!wrote) {
            seterr(err, errlen, "cannot write %s", path);
            rmtree(tdir);
            return NULL;
        }
    }
    pid_t p = fork();
    if (p == 0) {
        FILE *lf = freopen(log, "w", stdout); (void)lf; dup2(1, 2);
        /* lavapipe lowers Fma to a multiply and an add; on CPU devices the translator fuses in the next wider type instead (see air2spv.py, FMA) */
        if (d->cpu && d->float64) setenv("INIX_AIR_FMA", "wide", 0);
        if (d->float64) setenv("INIX_AIR_DIV", "wide", 0);
        if (d->cpu) setenv("INIX_AIR_TILE_COLLECTIVES", "workgroup", 1);
        else unsetenv("INIX_AIR_TILE_COLLECTIVES");
        if (d->cpu) setenv("INIX_AIR_VARY32", "1", 0);   /* llvmpipe's compiler fails on 16-bit varyings (air2spv.py: vary32) */
        if (!d->simd32 && d->subgroup < 32) setenv("INIX_AIR_MATSYNC", "scratch", 0);
        setenv("INIX_AIR_COMPUTE_DERIVATIVES_EXT", d->compute_derivatives_nv ? "NV" : "KHR", 1);
        setenv("INIX_AIR_RESOURCE_MIN_LOD", d->resource_min_lod ? "1" : "0", 1);
        setenv("INIX_AIR_DENORM_PRESERVE_16", d->denorm_preserve_16 ? "1" : "0", 1);
        setenv("INIX_AIR_DENORM_PRESERVE_64", d->denorm_preserve_64 ? "1" : "0", 1);
        /* Reflection and the multisample depth guard support this lowering. */
        setenv("INIX_AIR_CONDITIONAL_DEPTH", "1", 1);
        if (d->bounds) setenv("INIX_AIR_BOUNDS", d->bounds == 2 ? "2" : "1", 1); else unsetenv("INIX_AIR_BOUNDS");   /* the clamp must match the arena */
        /* 4.INIX-644: the cooperative-matrix lowering only on a device created for it; never let the translator emit it for one that was not */
        const char *mma = getenv("INIX_AIR_MMA");
        if (d->coopmat && !mma) setenv("INIX_AIR_MMA", "coopmat", 1);
        else if (!d->coopmat && mma && !strcmp(mma, "coopmat")) setenv("INIX_AIR_MMA", "chain", 1);
        const char *py = getenv("INIX_PYTHON");
        py = py && *py ? py : "python3";
        if (builtin_shader) execlp(py, "python3", "-I", translator(), mode, out, (char *)NULL);
        else if (mode) execlp(py, "python3", "-I", translator(), mode, path, out, (char *)NULL);
        else if (d->tile_layout) execlp(py, "python3", "-I", translator(), "--runtime-implicit-tile-imageblock", path, out, (char *)NULL);
        else execlp(py, "python3", "-I", translator(), path, out, (char *)NULL);
        _exit(127);
    }
    int st = 0;
    pid_t waited = -1;
    if (p > 0) do { waited = waitpid(p, &st, 0); } while (waited < 0 && errno == EINTR);
    char lp[700]; snprintf(lp, sizeof lp, "%s/library.txt", out);
    size_t n = 0; char *txt = slurp(lp, &n);
    if (waited < 0 || !WIFEXITED(st) || WEXITSTATUS(st) != 0 || !txt) {
        char *lg = slurp(log, NULL);
        seterr(err, errlen, "AIR translation failed (%s): %.400s", translator(), lg ? lg : "no output"); free(lg); free(txt); rmtree(tdir); return NULL;
    }
    IMLibrary *l = calloc(1, sizeof *l); l->d = d;
    int cap = 0;
    for (const char *q = txt; (q = strstr(q, "function ")); q += 9) if (q == txt || q[-1] == '\n') cap++;   /* a library has as many functions as it has: mlx has thousands */
    l->fns = calloc((size_t)(cap ? cap : 1), sizeof(LibFn));
    LibFn *cur = NULL;
    char *save;
    for (char *line = strtok_r(txt, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
        char a[256], b[256], c[256];
        if (!strncmp(line, "function ", 9)) {
            cur = &l->fns[l->n++];
            if (sscanf(line + 9, "%255s %255s %255s", a, b, c) != 3) continue;
            snprintf(cur->name, sizeof cur->name, "%s", a);
            cur->type = !strcmp(b, "kernel") ? IM_FN_KERNEL : !strcmp(b, "vertex") ? IM_FN_VERTEX : !strcmp(b, "fragment") ? IM_FN_FRAGMENT : !strcmp(b, "mesh") ? IM_FN_MESH :
                        !strcmp(b, "object") ? IM_FN_OBJECT : !strcmp(b, "visible") ? IM_FN_VISIBLE : 0;
            cur->supported = strcmp(b, "unsupported") != 0;
            if (cur->supported) {
                char sp[1300]; snprintf(sp, sizeof sp, "%s/%s", out, c);
                size_t sl = 0; char *bin = slurp(sp, &sl);
                if (!bin) { cur->supported = 0; snprintf(cur->reason, sizeof cur->reason, "missing %s", c); continue; }
                if (cur->type == IM_FN_VISIBLE) {
                    cur->graph = bin;
                    cur->graph_len = sl;
                    cur->supported = 0;
                    snprintf(cur->reason, sizeof cur->reason, "stitched function requires a staged pipeline");
                } else {
                    cur->spv = (uint32_t *)bin;
                    cur->nwords = sl / 4;
                }
            }
            continue;
        }
        if (!cur) continue;
        while (*line == ' ') line++;
        uint32_t u1, u2, u3, u4, u5 = 0;
        if (!strncmp(line, "fconst ", 7) || !strncmp(line, "vattr ", 6) || !strncmp(line, "marg ", 5) || !strncmp(line, "mmember ", 8)) {
            cur->meta = realloc(cur->meta, sizeof *cur->meta * (size_t)(cur->nmeta + 1)); snprintf(cur->meta[cur->nmeta++], sizeof *cur->meta, "%s", line);
        }
        else if (!strncmp(line, "reason ", 7)) { snprintf(cur->reason, sizeof cur->reason, "%s", line + 7); cur->type = cur->type ? cur->type : IM_FN_KERNEL; }
        else if (sscanf(line, "constant %u %255s %255s", &u1, b, c) == 3) {
            if (cur->nconst == cur->capconst) {
                int next = cur->capconst ? cur->capconst * 2 : 32;
                FConst *grown = realloc(cur->consts, (size_t)next * sizeof *grown);
                if (!grown) continue;
                cur->consts = grown;
                cur->capconst = next;
            }
            FConst *k = &cur->consts[cur->nconst++]; k->index = u1; snprintf(k->type, sizeof k->type, "%s", b); snprintf(k->name, sizeof k->name, "%s", c);
        }
        else if (sscanf(line, "varying %3s %u %255s", a, &u1, c) == 3 && cur->nvary < 32) {
            Varying *v = &cur->vary[cur->nvary++]; snprintf(v->dir, sizeof v->dir, "%s", a); v->word = u1; snprintf(v->name, sizeof v->name, "%s", c);
        }
        else if (sscanf(line, "buffer %u %u %255s", &u1, &u2, c) == 3) add_arg(cur, IM_ARG_BUFFER, (int)u1, (int)u2, "", "", c);
        else if (sscanf(line, "bufmember %u %u %u %u %u %255s %255s", &u1, &u2, &u3, &u4, &u5, a, c) == 7) {
            cur->mem = realloc(cur->mem, sizeof(FMember) * (size_t)(cur->nmem + 1)); FMember *mb = &cur->mem[cur->nmem++];
            mb->slot = (int)u1; mb->depth = (int)u2; mb->off = (int)u3; mb->size = (int)u4; mb->count = (int)u5; snprintf(mb->type, sizeof mb->type, "%s", a); snprintf(mb->name, sizeof mb->name, "%s", c);
        }
        else if (!strcmp(line, "vertex_storage_write")) cur->rate_replay_unsafe = 1;
        else if (!strncmp(line, "visible_error", 13)) cur->visible_error = 1;
        else if (!strncmp(line, "linked_visible", 14)) cur->linked_visible = 1;
        else if (sscanf(line, "visible_table %u", &u1) == 1 && u1 < SLOT_TEX) cur->visible_slots |= UINT32_C(1) << u1;
        else if ((sscanf(line, "visible_table_fc_default %u %u %u %u %u", &u1, &u2, &u3, &u4, &u5) == 5 ||
                  sscanf(line, "visible_table_fc %u %u %u %u", &u1, &u2, &u3, &u4) == 4) &&
                 u1 < SLOT_TEX && u3 < 4) {
            cur->visible_conditional |= UINT32_C(1) << u1;
            cur->visible_fc[u1].index = u2;
            cur->visible_fc[u1].lane = u3;
            cur->visible_fc[u1].mask = u4;
            cur->visible_fc[u1].default_on = u5;
        }
        else if (sscanf(line, "gentag %u", &u1) == 1) cur->gentag = (int)u1;
        else if (sscanf(line, "bufwrite %u", &u1) == 1) { for (int k = 0; k < cur->narg; k++) if (cur->args[k].kind == IM_ARG_BUFFER && cur->args[k].slot == (int)u1) cur->args[k].wr = 1; }
        else if (sscanf(line, "optbuffer %u", &u1) == 1) { for (int k = 0; k < cur->narg; k++) if (cur->args[k].kind == IM_ARG_BUFFER && cur->args[k].slot == (int)u1) cur->args[k].fc = 1; }
        else if (sscanf(line, "tgarg %u", &u1) == 1) {
            add_arg(cur, IM_ARG_THREADGROUP, (int)u1, 0, "", "", "");
            if (u1 < 8) cur->tgarg_mask |= 1u << u1;
        }
        else if (sscanf(line, "texture %u %255s %255s %255s", &u1, a, b, c) == 4) add_arg(cur, IM_ARG_TEXTURE, (int)u1, 0, a, b, c);
        else if (sscanf(line, "sampler %u %255s", &u1, c) == 2) add_arg(cur, IM_ARG_SAMPLER, (int)u1, 0, "", "", c);
        else if (!strncmp(line, "csampler ", 9)) {
            int k, mn, mg, mp, as, at, ar, an = 1, cmp = -1;   /* 10.INIX-717: cmp, a VkCompareOp for depth compares */
            if (sscanf(line + 9, "%d %d %d %d %d %d %d %d %d", &k, &mn, &mg, &mp, &as, &at, &ar, &an, &cmp) >= 7 && k >= 0 && k < 8) {
                IMSampler *sm = im_sampler_create_cmp(d, mn, mg, mp, as, at, ar, 1, an, cmp);   /* coord::pixel is normalised in the shader */
                if (!sm) { cur->supported = 0; snprintf(cur->reason, sizeof cur->reason, "out of sampler slots for a constexpr sampler"); continue; }
                cur->csmp[k] = im_sampler_index(sm); if (k >= cur->ncsmp) cur->ncsmp = k + 1;
            }
        }
        else if (sscanf(line, "patch %255s %u", b, &u1) == 2) { cur->patch_kind = !strcmp(b, "triangle") ? 1 : 2; cur->patch_n = (int)u1; }
        else if (!strncmp(line, "tessreason ", 11)) snprintf(cur->tessreason, sizeof cur->tessreason, "%s", line + 11);
        else if (sscanf(line, "tessvert %255s", c) == 1 || sscanf(line, "tessctrl %255s", c) == 1) {
            char sp[1300]; snprintf(sp, sizeof sp, "%s/%s", out, c);
            size_t sl = 0; char *bin = slurp(sp, &sl);
            if (!bin) { snprintf(cur->tessreason, sizeof cur->tessreason, "missing %s", c); continue; }
            if (line[4] == 'v') { cur->tvspv = (uint32_t *)bin; cur->tvwords = sl / 4; } else { cur->tcspv = (uint32_t *)bin; cur->tcwords = sl / 4; }
        }
        else if (sscanf(line, "barrier %u", &u1) == 1) cur->barrier = (int)u1;
        else if (!strcmp(line, "gridsize")) cur->gridsize = 1;
        else if (!strcmp(line, "barycentric")) cur->barycentric = 1;
        else if (!strcmp(line, "conditional_depth")) cur->conditional_depth = 1;
        else if (!strcmp(line, "stencil")) cur->stencil = 1;
        else if (sscanf(line, "rtoption %u %u %u %u", &u1, &u2, &u3, &u4) == 4) {
            RtOption *grown = realloc(cur->rtoption, sizeof *grown * (size_t)(cur->nrtoption + 1));
            if (grown) cur->rtoption = grown;
            if (!grown || u1 < 5 + 3 || u1 >= cur->nwords || cur->spv[u1 - 2] >= cur->spv[3] || u2 >= 8 || u4 >= 32) {
                cur->supported = 0;
                snprintf(cur->reason, sizeof cur->reason, "invalid optional colour output");
                continue;
            }
            cur->rtoption[cur->nrtoption++] = (RtOption){u1, u2, u3, u4};
        }
        else if (sscanf(line, "rtfc %u %u", &u1, &u2) == 2) { cur->rtfc = (int)u1 + 1; cur->rtfc_default = u2; }
        else if (sscanf(line, "rtfclane %u %u %u %u", &u1, &u2, &u3, &u4) == 4 && u2 < 4 && u3 < 32 && u4 > 0 && u4 < 8) {
            cur->rtfc = (int)u1 + 1; cur->rtfc_lane = u2; cur->rtfc_shift = u3; cur->rtfc_mask = u4;
        }
        else if (!strncmp(line, "rtselect ", 9)) {
            uint32_t start, count;
            if (cur->colour_variants ||
                sscanf(line + 9, "%u %u %u %u %u %u", &u1, &u2, &u3, &u4, &start, &count) != 6 ||
                u1 >= 0x4000 || u2 >= 4 || u3 >= 32 || !u4 || u4 >= 8 ||
                start > u4 || !count || count > u4 + 1 - start) {
                cur->supported = 0;
                snprintf(cur->reason, sizeof cur->reason, "invalid mixed colour selector");
                continue;
            }
            cur->colour_variants = calloc(1, sizeof *cur->colour_variants);
            if (!cur->colour_variants) {
                cur->supported = 0;
                snprintf(cur->reason, sizeof cur->reason, "could not allocate mixed colour variants");
                continue;
            }
            *cur->colour_variants = (ColourVariants){.index = u1, .lane = u2, .shift = u3, .mask = u4, .start = start, .count = count};
        }
        else if (sscanf(line, "rtvariant %u %u %255s", &u1, &u2, c) == 3 && cur->colour_variants && u1 < 2 && u2 < 8) {
            ColourVariants *variants = cur->colour_variants;
            char sp[1300]; snprintf(sp, sizeof sp, "%s/%s", out, c);
            size_t bytes = 0; char *bin = slurp(sp, &bytes);
            if (!bin || bytes < 20 || bytes % 4 || variants->shader[u1][u2].spv) {
                free(bin);
                cur->supported = 0;
                snprintf(cur->reason, sizeof cur->reason, "invalid mixed colour shader %s", c);
                continue;
            }
            variants->shader[u1][u2].spv = (uint32_t *)bin;
            variants->shader[u1][u2].words = bytes / 4;
        }
        else if (sscanf(line, "imageblockfc %u %u", &u1, &u2) == 2 && u2 < 32) { cur->imageblock_fc = (int)u1 + 1; cur->imageblock_bit = (int)u2; }
        else if (!strcmp(line, "imageblock")) {
            /* Older translators omit the byte count. Allow for float4 plus the discard mask. */
            cur->imageblock_bytes = 20;
            cur->imageblock_tgmem = 1;
        }
        else if (sscanf(line, "imageblock_bytes %u %u", &u1, &u2) == 2 &&
                 (u1 == 8 || u1 == 12 || u1 == 16 || u1 == 20) && u2 <= 1) {
            cur->imageblock_bytes = u1;
            cur->imageblock_tgmem = (int)u2;
        }
        else if (!strncmp(line, "implicit_tile_imageblock ", sizeof "implicit_tile_imageblock " - 1)) {
            if (d->tile_layout && cur->type == IM_FN_KERNEL &&
                !strcmp(line, "implicit_tile_imageblock 0 read 1 0 rgba16ui")) cur->implicit_tile = TILE_READ;
            else if (d->tile_layout && cur->type == IM_FN_KERNEL &&
                     !strcmp(line, "implicit_tile_imageblock 0 write 1 0 rgba16ui")) cur->implicit_tile = TILE_WRITE;
            else {
                cur->supported = 0;
                snprintf(cur->reason, sizeof cur->reason, "unsupported implicit tile attachment binding");
            }
        }
        else if (!strcmp(line, "implicit_tile_subgroup32")) cur->implicit_tile_subgroup32 = 1;
        else if (sscanf(line, "implicit_tile_scratch %u %u", &u1, &u2) == 2) {
            cur->tile_collective_width = u1;
            cur->tile_scratch_bytes_per_thread = u2;
        }
        else if (!strcmp(line, "compute_derivatives")) cur->compute_derivatives = 1;
        else if (!strncmp(line, "external ", 9) && cur->nexternal < 8) snprintf(cur->external[cur->nexternal++], sizeof cur->external[0], "%s", line + 9);
        else if (sscanf(line, "mesh %u %u", &u1, &u2) == 2) { cur->mesh_maxv = (int)u1; cur->mesh_maxp = (int)u2; }
        else if (sscanf(line, "payload %u", &u1) == 1) cur->payload = (int)u1;
        else if (sscanf(line, "tgstatic %u", &u1) == 1) cur->tgstatic = (int)u1;
        else if (sscanf(line, "matrix_scratch_bytes_per_simdgroup %u", &u1) == 1) cur->matrix_scratch_bytes_per_simdgroup = u1;
        else if (sscanf(line, "argbuf %u %u", &u1, &u2) == 2 && cur->nargbuf < 8) { ArgBuf *ab = &cur->argbuf[cur->nargbuf++]; ab->slot = (int)u1; ab->length = (int)u2; ab->nid = 0; }
        else if (sscanf(line, "argid %u %u %u %255s", &u1, &u2, &u3, b) == 4) {
            for (int k = 0; k < cur->nargbuf; k++) {
                ArgBuf *ab = &cur->argbuf[k];
                if (ab->slot != (int)u1 || ab->nid >= IM_ARGBUF_ENTRIES) continue;
                ab->ids[ab->nid] = (int)u2; ab->offs[ab->nid] = (int)u3; ab->kinds[ab->nid] = !strcmp(b, "buffer") ? 0 : !strcmp(b, "texture") ? 1 : !strcmp(b, "sampler") ? 2 : -1; ab->nid++;
            }
        }
    }
    free(txt);
    if (mode && !strcmp(mode, "--stitch-lib")) {
        snprintf(lp, sizeof lp, "%s/modules.bin", out);
        l->stitch_modules = slurp(lp, &l->stitch_modules_len);
    }
    if (!getenv("INIX_MTL_KEEP")) rmtree(tdir);
    return l;
}
IMLibrary *im_library_create(IMDevice *d, const void *data, size_t len, char *err, size_t errlen) {
    return translate_library(d, data, len, NULL, err, errlen);
}

IMLibrary *im_library_create_stitch_source(IMDevice *d, const void *data, size_t len, char *err, size_t errlen) {
    void *source = malloc(len);
    if (!source) { seterr(err, errlen, "cannot retain library AIR"); return NULL; }
    memcpy(source, data, len);
    IMLibrary *l = im_library_create(d, data, len, err, errlen);
    if (!l) { free(source); return NULL; }
    l->source = source;
    l->source_len = len;
    return l;
}

/* The translator input uses little-endian lengths, as does the Metal wire. */
enum { stitch_max_bytes = 64 * 1024 * 1024, stitch_max_items = 1024 };

typedef struct { FILE *file; size_t remaining; int oversized; } StitchWriter;

static int stitch_write(StitchWriter *out, const void *data, size_t len) {
    if (len > out->remaining) { out->oversized = 1; return 0; }
    out->remaining -= len;
    return fwrite(data, 1, len, out->file) == len;
}

static int stitch_word(StitchWriter *out, uint32_t value) {
    return stitch_write(out, &value, sizeof value);
}

static int stitch_blob(StitchWriter *out, const void *data, size_t len) {
    if (len > out->remaining) { out->oversized = 1; return 0; }
    return stitch_word(out, (uint32_t)len) && stitch_write(out, data, len);
}

static IMLibrary *translate_stitch(IMDevice *d, StitchWriter *out, int wrote, char **data, size_t *len,
                                   const char *mode, char *err, size_t errlen) {
    if (fclose(out->file) || !wrote) {
        seterr(err, errlen, out->oversized ? "stitch input exceeds 64 MiB" : "cannot write stitch input");
        free(*data);
        return NULL;
    }
    IMLibrary *l = translate_library(d, *data, *len, mode, err, errlen);
    free(*data);
    return l;
}

IMLibrary *im_stitched_library_create(IMDevice *d, IMFunction *const *functions, uint32_t nfunctions,
                                     const void *graphs, size_t len, uint32_t ngraphs, char *err, size_t errlen) {
    if (!functions || !nfunctions || nfunctions > stitch_max_items || !ngraphs || ngraphs > stitch_max_items || !graphs || !len) {
        seterr(err, errlen, "invalid stitched library descriptor");
        return NULL;
    }
    IMLibrary *sources[stitch_max_items];
    uint32_t indices[stitch_max_items], nsources = 0;
    for (uint32_t i = 0; i < nfunctions; i++) {
        IMFunction *f = functions[i];
        if (!f || f->lib->d != d || !f->lib->source || f->nval) {
            seterr(err, errlen, "stitch function %u requires unspecialised library AIR", i);
            return NULL;
        }
        uint32_t j = 0;
        while (j < nsources && sources[j] != f->lib) j++;
        if (j == nsources) sources[nsources++] = f->lib;
        indices[i] = j;
    }

    char *data = NULL;
    size_t bytes = 0;
    StitchWriter out = { open_memstream(&data, &bytes), stitch_max_bytes, 0 };
    if (!out.file) { seterr(err, errlen, "cannot allocate stitch input"); return NULL; }
    int wrote = stitch_word(&out, nsources);
    for (uint32_t i = 0; wrote && i < nsources; i++)
        wrote = stitch_blob(&out, sources[i]->source, sources[i]->source_len);
    wrote = wrote && stitch_word(&out, nfunctions);
    for (uint32_t i = 0; wrote && i < nfunctions; i++) {
        const char *name = functions[i]->fn->name;
        wrote = stitch_word(&out, indices[i]) && stitch_blob(&out, name, strlen(name));
    }
    wrote = wrote && stitch_word(&out, ngraphs) && stitch_write(&out, graphs, len);
    IMLibrary *l = translate_stitch(d, &out, wrote, &data, &bytes, "--stitch-lib", err, errlen);
    if (!l) return NULL;
    if (l->stitch_modules && l->n == (int)ngraphs) {
        int i = 0;
        while (i < l->n && l->fns[i].graph) i++;
        if (i == l->n) return l;
    }
    seterr(err, errlen, "missing stitched graph output");
    destroy_library(l);
    return NULL;
}

static int write_visible_functions(StitchWriter *out, IMLibrary *stage, IMFunction *const *functions,
                                   uint32_t count, int include_stage) {
    IMLibrary *libraries[IM_VISIBLE_MAX_ITEMS + 1] = {stage};
    uint32_t indices[IM_VISIBLE_MAX_ITEMS], nlibraries = 1;
    for (uint32_t i = 0; i < count; i++) {
        uint32_t j = 0;
        while (j < nlibraries && libraries[j] != functions[i]->lib) j++;
        if (j == nlibraries) libraries[nlibraries++] = functions[i]->lib;
        indices[i] = j;
    }
    int wrote = stitch_word(out, nlibraries);
    for (uint32_t i = include_stage ? 0 : 1; wrote && i < nlibraries; i++)
        wrote = stitch_blob(out, libraries[i]->source, libraries[i]->source_len);
    wrote = wrote && stitch_word(out, count);
    for (uint32_t i = 0; wrote && i < count; i++) {
        const char *symbol = functions[i]->fn->name;
        wrote = stitch_word(out, indices[i]) && stitch_blob(out, symbol, strlen(symbol));
    }
    for (uint32_t i = 0; wrote && i < count; i++) {
        const char *alias = functions[i]->link_name;
        wrote = stitch_blob(out, alias, strlen(alias));
    }
    return wrote;
}

/* AIR can declare constants that are absent from SPIR-V reflection. */
static const char *declared_constant(const char *line, uint32_t *index) {
    int name = 0;
    if (sscanf(line, "fconst %u %*s %n", index, &name) != 1 || !name || !line[name]) return NULL;
    return line + name;
}

/* Callers can share a constant set across several functions. Only a value
 * declared by this function requires a specialised definition at link time. */
static int has_visible_specialisation(const IMFunction *f) {
    for (int i = 0; i < f->nval; i++) {
        uint32_t index = f->vals[i].index;
        for (int j = 0; j < f->fn->nconst; j++)
            if (f->fn->consts[j].index == index) return 1;
        for (int j = 0; j < f->fn->nmeta; j++) {
            uint32_t declared;
            if (declared_constant(f->fn->meta[j], &declared) && declared == index) return 1;
        }
    }
    return 0;
}

static int visible_stage_supported(IMDevice *d, const LibFn *fn, char *err, size_t errlen) {
    if ((fn->type == IM_FN_VERTEX && !d->vertex_atomics) ||
        (fn->type == IM_FN_FRAGMENT && !d->fragment_atomics)) {
        seterr(err, errlen, "visible table error reporting requires shader atomics in this stage");
        return 0;
    }
    return 1;
}

IMFunction *im_stitch_stage(IMFunction *stage, IMFunction *const *functions, uint32_t nfunctions, char *err, size_t errlen) {
    if (!stage || !stage->lib->source || !functions || !nfunctions || nfunctions > stitch_max_items) {
        seterr(err, errlen, "stitched pipeline requires a stage with library AIR and linked functions");
        return NULL;
    }
    IMDevice *d = stage->lib->d;
    IMLibrary *libraries[stitch_max_items];
    IMFunction *graphs[stitch_max_items], *visible[stitch_max_items];
    uint32_t indices[stitch_max_items], nlibraries = 0, ngraphs = 0, nvisible = 0;
    for (uint32_t i = 0; i < nfunctions; i++) {
        IMFunction *f = functions[i];
        if (!f || f->lib->d != d || has_visible_specialisation(f) ||
            (f->fn->graph ? !f->lib->stitch_modules : !f->lib->source)) {
            seterr(err, errlen, "linked function %u requires an unspecialised visible AIR definition or stitch graph", i);
            return NULL;
        }
        if (!f->fn->graph) {
            visible[nvisible++] = f;
            continue;
        }
        uint32_t j = 0;
        while (j < nlibraries && libraries[j] != f->lib) j++;
        if (j == nlibraries) libraries[nlibraries++] = f->lib;
        indices[ngraphs] = j;
        graphs[ngraphs++] = f;
    }
    if (!ngraphs) {
        seterr(err, errlen, "stitched pipeline requires a stitch graph");
        return NULL;
    }

    char *data = NULL;
    size_t bytes = 0;
    StitchWriter out = { open_memstream(&data, &bytes), stitch_max_bytes, 0 };
    if (!out.file) { seterr(err, errlen, "cannot allocate stitch input"); return NULL; }
    const char *name = stage->fn->name;
    /* Each graph starts with the index of its library's shared AIR table. */
    int wrote = stitch_blob(&out, name, strlen(name)) && stitch_blob(&out, stage->lib->source, stage->lib->source_len)
             && stitch_word(&out, nlibraries);
    for (uint32_t i = 0; wrote && i < nlibraries; i++)
        wrote = stitch_write(&out, libraries[i]->stitch_modules, libraries[i]->stitch_modules_len);
    wrote = wrote && stitch_word(&out, ngraphs);
    for (uint32_t i = 0; wrote && i < ngraphs; i++)
        wrote = stitch_word(&out, indices[i]) && stitch_blob(&out, graphs[i]->fn->graph, graphs[i]->fn->graph_len);
    if (wrote && nvisible) wrote = write_visible_functions(&out, stage->lib, visible, nvisible, 0);
    IMLibrary *l = translate_stitch(d, &out, wrote, &data, &bytes, "--stitch-stage", err, errlen);
    if (!l) return NULL;
    if (l->n != 1 || !l->fns[0].supported || !l->fns[0].type || !l->fns[0].spv) {
        seterr(err, errlen, "%s has no executable stitched stage", name);
        destroy_library(l);
        return NULL;
    }
    if (nvisible && !visible_stage_supported(d, &l->fns[0], err, errlen)) {
        destroy_library(l);
        return NULL;
    }
    l->fns[0].visible_count = nvisible;
    IMFunction *f = im_function_create(l, name, stage->vals, stage->nval, err, errlen);
    if (f) f->owns_library = 1;
    else destroy_library(l);
    return f;
}

uint32_t im_device_visible_stages(IMDevice *d) {
    return (1u << IM_STAGE_KERNEL) | (d->vertex_atomics ? 1u << IM_STAGE_VERTEX : 0) |
           (d->fragment_atomics ? 1u << IM_STAGE_FRAGMENT : 0);
}

IMFunction *im_link_visible_stage(IMFunction *stage, IMFunction *const *functions, uint32_t count,
                                  char *err, size_t errlen) {
    if (!stage || !stage->lib->source || !functions || !count || count > IM_VISIBLE_MAX_ITEMS) {
        seterr(err, errlen, "visible table requires a stage with AIR and linked functions");
        return NULL;
    }
    IMDevice *d = stage->lib->d;
    for (uint32_t i = 0; i < count; i++) {
        IMFunction *f = functions[i];
        if (!f || f->lib->d != d || !f->lib->source || has_visible_specialisation(f)) {
            seterr(err, errlen, "linked function %u requires an unspecialised visible AIR definition", i);
            return NULL;
        }
    }

    char *data = NULL;
    size_t bytes = 0;
    StitchWriter out = {open_memstream(&data, &bytes), stitch_max_bytes, 0};
    if (!out.file) { seterr(err, errlen, "cannot allocate visible stage input"); return NULL; }
    const char *name = stage->fn->name;
    int wrote = stitch_blob(&out, name, strlen(name)) &&
                write_visible_functions(&out, stage->lib, functions, count, 1);
    IMLibrary *l = translate_stitch(d, &out, wrote, &data, &bytes, "--visible-stage", err, errlen);
    if (!l) return NULL;
    if (l->n != 1 || (!l->fns[0].visible_slots && !l->fns[0].linked_visible) || !l->fns[0].supported || !l->fns[0].spv) {
        seterr(err, errlen, "%s has no executable visible table stage", name);
        destroy_library(l);
        return NULL;
    }
    if (!visible_stage_supported(d, &l->fns[0], err, errlen)) {
        destroy_library(l);
        return NULL;
    }
    l->fns[0].visible_count = count;
    IMFunction *f = im_function_create(l, name, stage->vals, stage->nval, err, errlen);
    if (f) f->owns_library = 1;
    else destroy_library(l);
    return f;
}


int im_library_count(IMLibrary *l) { return l->n; }
const char *im_library_name(IMLibrary *l, int i) { return l->fns[i].name; }
int im_library_type(IMLibrary *l, int i) { return l->fns[i].type; }
const char *im_library_refusal(IMLibrary *l, int i) { return l->fns[i].supported ? NULL : l->fns[i].reason; }   /* 10.INIX-710 */
int im_library_constant_count(IMLibrary *l, int i) { return l->fns[i].nconst; }
int im_library_meta_count(IMLibrary *l, int i) { return l->fns[i].nmeta; }   /* 10.INIX-715 */
const char *im_library_meta(IMLibrary *l, int i, int k) { return l->fns[i].meta[k]; }
const char *im_library_constant(IMLibrary *l, int i, int k, uint32_t *index, const char **type) {
    FConst *c = &l->fns[i].consts[k]; if (index) *index = c->index; if (type) *type = c->type; return c->name;
}
int im_library_constant_index(IMLibrary *l, int i, const char *name, size_t len, uint32_t *index) {
    const LibFn *fn = &l->fns[i];
    for (int j = 0; j < fn->nconst; j++) {
        if (!strncmp(fn->consts[j].name, name, len)) {
            *index = fn->consts[j].index;
            return 1;
        }
    }
    for (int j = 0; j < fn->nmeta; j++) {
        uint32_t declared;
        const char *candidate = declared_constant(fn->meta[j], &declared);
        if (candidate && !strncmp(candidate, name, len)) {
            *index = declared;
            return 1;
        }
    }
    return 0;
}
void im_library_release(IMLibrary *l) { (void)l; /* functions keep pointers into the library; a lab process frees it at exit */ }

IMFunction *im_function_create(IMLibrary *l, const char *name, const IMConstant *values, int count, char *err, size_t errlen) {
    for (int i = 0; i < l->n; i++) {
        if (strcmp(l->fns[i].name, name)) continue;
        for (int k = 0; k < count && l->fns[i].imageblock_fc; k++)   /* 10.INIX-719 */
            if (values[k].index == (uint32_t)(l->fns[i].imageblock_fc - 1) && ((values[k].bits >> l->fns[i].imageblock_bit) & 1)) {
                seterr(err, errlen, "%s uses an imageblock when function constant %u is true; imageblocks are not supported", name, values[k].index); return NULL; }
        IMFunction *f = calloc(1, sizeof *f);
        if (!f) { seterr(err, errlen, "cannot allocate function %s", name); return NULL; }
        f->lib = l; f->fn = &l->fns[i]; f->refs = 1;
        if (count > 0) {
            f->vals = calloc((size_t)count, sizeof *f->vals);
            if (!f->vals) { free(f); seterr(err, errlen, "cannot allocate %d function constants for %s", count, name); return NULL; }
            for (int k = 0; k < count; k++) f->vals[k] = values[k];
            f->nval = count;
        }
        return f;
    }
    seterr(err, errlen, "no function %s", name); return NULL;
}
int im_function_type(IMFunction *f) { return f->fn->type; }
int im_function_patch(IMFunction *f, int *control_points) { if (control_points) *control_points = f->fn->patch_n; return f->fn->patch_kind; }
const char *im_function_name(IMFunction *f) { return f->fn->name; }
void im_function_set_link_name(IMFunction *f, const char *name) {
    snprintf(f->link_name, sizeof f->link_name, "%s", name);
}
int im_function_argbuf_length(IMFunction *f, int slot) {
    for (int k = 0; k < f->fn->nargbuf; k++) if (f->fn->argbuf[k].slot == slot) return f->fn->argbuf[k].length;
    return -1;
}
int im_function_argbuf_entry_count(IMFunction *f, int slot) {
    for (int k = 0; k < f->fn->nargbuf; k++) if (f->fn->argbuf[k].slot == slot) return f->fn->argbuf[k].nid;
    return 0;
}
int im_function_argbuf_entry(IMFunction *f, int slot, int index, int *id, int *kind) {
    for (int k = 0; k < f->fn->nargbuf; k++) {
        const ArgBuf *ab = &f->fn->argbuf[k];
        if (ab->slot != slot) continue;
        if (index < 0 || index >= ab->nid) return -1;
        *id = ab->ids[index];
        *kind = ab->kinds[index];
        return ab->offs[index];
    }
    return -1;
}
int im_function_argbuf_offset(IMFunction *f, int slot, int id, int *kind) {
    for (int k = 0; k < f->fn->nargbuf; k++) {
        ArgBuf *ab = &f->fn->argbuf[k]; if (ab->slot != slot) continue;
        for (int j = 0; j < ab->nid; j++) if (ab->ids[j] == id) { if (kind) *kind = ab->kinds[j]; return ab->offs[j]; }
    }
    if (kind) *kind = -1;
    return -1;
}
int im_function_arg_count(IMFunction *f) { return f->fn->narg; }
int im_function_member_count(IMFunction *f) { return f->fn->nmem; }
int im_function_member(IMFunction *f, int i, int *slot, int *depth, int *off, int *size, int *count, const char **type, const char **name) {
    if (i < 0 || i >= f->fn->nmem) return -1;
    FMember *m = &f->fn->mem[i];
    *slot = m->slot; *depth = m->depth; *off = m->off; *size = m->size; *count = m->count; *type = m->type; *name = m->name;
    return 0;
}
int im_function_arg(IMFunction *f, int i, int *kind, int *slot, int *size, const char **access, const char **type, const char **name) {
    if (i < 0 || i >= f->fn->narg) return -1;
    FArg *a = &f->fn->args[i];
    if (kind) *kind = a->kind;
    if (slot) *slot = a->slot;
    if (size) *size = a->size;
    if (access) *access = a->access;
    if (type) *type = a->type;
    if (name) *name = a->name;
    return 0;
}
int im_function_owns_library(const IMFunction *f) { return f && f->owns_library; }
static void function_retain(IMFunction *f) { if (f) f->refs++; }
void im_function_release(IMFunction *f) {
    if (!f || --f->refs) return;
    if (f->owns_library) destroy_library(f->lib);
    free(f->vals);
    free(f);
}

static VkShaderModule module(IMDevice *d, const uint32_t *words, size_t n, char *err, size_t errlen) {
    if (!d->shader_int8) {
        for (size_t i = 5; i < n; ) {
            uint32_t len = words[i] >> 16;
            if (!len || len > n - i) break;
            if ((words[i] & 0xFFFF) == 17 && len == 2 && words[i + 1] == 39) { /* OpCapability Int8 */
                seterr(err, errlen, "shader declares SPIR-V Int8, but the Vulkan device lacks shaderInt8");
                return VK_NULL_HANDLE;
            }
            i += len;
        }
    }
    VkShaderModuleCreateInfo ci = {VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, NULL, 0, n * 4, words};
    VkShaderModule m = VK_NULL_HANDLE;
    if (vkCreateShaderModule(d->dev, &ci, NULL, &m) != VK_SUCCESS) {
        seterr(err, errlen, "vkCreateShaderModule failed");
        return VK_NULL_HANDLE;
    }
    return m;
}

/* specialisation: function constants + threads per threadgroup + threadgroup memory */
typedef struct { VkSpecializationMapEntry *e; uint32_t *data; int n, cap, oom; VkSpecializationInfo info; } Spec;
static void spec_free(Spec *s) { free(s->e); free(s->data); *s = (Spec){0}; }
static void spec_add(Spec *s, uint32_t id, uint32_t v) {
    if (s->oom) return;
    for (int i = 0; i < s->n; i++) if (s->e[i].constantID == id) { s->data[i] = v; return; }
    if (s->n == s->cap) {
        int cap = s->cap ? s->cap * 2 : 64;
        VkSpecializationMapEntry *e = realloc(s->e, (size_t)cap * sizeof *e);
        if (!e) { s->oom = 1; return; }
        s->e = e;
        uint32_t *data = realloc(s->data, (size_t)cap * sizeof *data);
        if (!data) { s->oom = 1; return; }
        s->data = data;
        s->cap = cap;
    }
    s->e[s->n] = (VkSpecializationMapEntry){id, (uint32_t)(s->n * 4), 4}; s->data[s->n] = v; s->n++;
}
static VkSpecializationInfo *spec_info(Spec *s) { s->info = (VkSpecializationInfo){(uint32_t)s->n, s->e, (size_t)s->n * 4, s->data}; return &s->info; }
static void spec_consts(Spec *s, IMFunction *f) {
    for (int i = 0; i < f->fn->nconst; i++) {
        uint32_t v = 0, given = 0, more[3] = {0, 0, 0};
        for (int k = 0; k < f->nval; k++) if (f->vals[k].index == f->fn->consts[i].index) { v = f->vals[k].bits; more[0] = f->vals[k].bits1; more[1] = f->vals[k].bits2; more[2] = f->vals[k].bits3; given = 1; }
        spec_add(s, f->fn->consts[i].index, v);
        if (!strcmp(f->fn->consts[i].type, "uint4")) for (uint32_t k = 1; k < 4; k++) spec_add(s, SPEC_FCVEC + 4 * f->fn->consts[i].index + k, more[k - 1]);   /* 10.INIX-720 */
        spec_add(s, SPEC_FCDEF + f->fn->consts[i].index, given);   /* is_function_constant_defined (air2spv.py: fc_defined) */
    }
    for (int k = 0; k < f->fn->ncsmp; k++) spec_add(s, SPEC_CSMP + (uint32_t)k, f->fn->csmp[k]);
    if (f->fn->gentag) spec_add(s, SPEC_GEN_XOR, f->lib->d->gen_xor);
}

/* 10.INIX-717: the translator gives a call to a linked [[visible]] function an undefined value, which is right only when no function is linked under that name
   (Metal then needs the call dead under the function constants). A pipeline that links one is refused: the runtime does not link functions. */
int im_function_external_count(IMFunction *f) { return f && f->fn ? f->fn->nexternal : 0; }
const char *im_function_external(IMFunction *f, int i) { return f && f->fn && i >= 0 && i < f->fn->nexternal ? f->fn->external[i] : NULL; }
int im_function_check_linked(IMFunction *f, const char *const *names, int n, char *err, size_t errlen) {
    if (!f || !f->fn) return 0;
    for (int i = 0; i < n; i++)
        for (int k = 0; k < f->fn->nexternal; k++)
            if (names[i] && !strcmp(names[i], f->fn->external[k])) {
                seterr(err, errlen, "%s calls the linked visible function %s; linking functions into a pipeline is not supported", f->fn->name, names[i]); return -1;
            }
    return 0;
}
IMCompute *im_compute_create_linked(IMDevice *d, IMFunction *f, const char *const *linked, int nlinked, char *err, size_t errlen) {
    if (im_function_check_linked(f, linked, nlinked, err, errlen)) return NULL;
    return im_compute_create(d, f, err, errlen);
}
static const IMConstant *function_constant(const IMFunction *f, uint32_t index) {
    for (int k = f->nval - 1; k >= 0; k--)
        if (f->vals[k].index == index) return &f->vals[k];
    return NULL;
}

static uint32_t constant_lane(const IMConstant *value, uint32_t lane) {
    const uint32_t words[] = {value->bits, value->bits1, value->bits2, value->bits3};
    return words[lane];
}

static uint32_t function_constant_word(const IMFunction *f, uint32_t index, uint32_t lane, uint32_t fallback) {
    const IMConstant *value = function_constant(f, index);
    return value ? constant_lane(value, lane) : fallback;
}

static int visible_table_active(const IMFunction *f, int slot) {
    const LibFn *fn = f->fn;
    if (!(fn->visible_conditional & (UINT32_C(1) << slot))) return 1;
    const IMConstant *value = function_constant(f, fn->visible_fc[slot].index);
    if (!value) return fn->visible_fc[slot].default_on != 0;
    return (constant_lane(value, fn->visible_fc[slot].lane) & fn->visible_fc[slot].mask) != 0;
}

static uint32_t render_target_location(const IMFunction *f) {
    const LibFn *fn = f->fn;
    uint32_t word = function_constant_word(f, (uint32_t)(fn->rtfc - 1), fn->rtfc_lane, fn->rtfc_default);
    return fn->rtfc_mask ? (word >> fn->rtfc_shift) & fn->rtfc_mask : word;
}


IMRender *im_render_create_linked(IMDevice *d, IMFunction *vertex, IMFunction *fragment, IMFunction *object, IMFunction *mesh, int color_format, int rasterize,
                                  const char *const *linked, int nlinked, char *err, size_t errlen) {
    IMFunction *fs[4] = {vertex, fragment, object, mesh};
    for (int i = 0; i < 4; i++) if (im_function_check_linked(fs[i], linked, nlinked, err, errlen)) return NULL;
    return im_render_create(d, vertex, fragment, object, mesh, color_format, rasterize, err, errlen);
}

static IMCompute *compute_create(IMDevice *d, IMFunction *f, char *err, size_t errlen) {
    if (!f->fn->supported) { seterr(err, errlen, "%s cannot run on this runtime: %s", f->fn->name, f->fn->reason); return NULL; }
    if (f->fn->type != IM_FN_KERNEL) { seterr(err, errlen, "%s is not a kernel", f->fn->name); return NULL; }
    if (f->fn->compute_derivatives && !d->compute_derivatives) {
        seterr(err, errlen, "%s requires VK_KHR_compute_shader_derivatives or VK_NV_compute_shader_derivatives with computeDerivativeGroupQuads", f->fn->name);
        return NULL;
    }
    IMCompute *c = calloc(1, sizeof *c); c->d = d; c->f = f; c->mod = module(d, f->fn->spv, f->fn->nwords, err, errlen);
    if (!c->mod) { free(c); return NULL; }
    function_retain(f);
    return c;
}
IMCompute *im_compute_create(IMDevice *d, IMFunction *f, char *err, size_t errlen) {
    if (f->fn->implicit_tile) {
        seterr(err, errlen, "%s requires a render-pass tile pipeline", f->fn->name);
        return NULL;
    }
    return compute_create(d, f, err, errlen);
}

static int tile_colour_supported(IMDevice *d, VkFormat format) {
    if (format == VK_FORMAT_R16G16B16A16_SFLOAT) return 1;
    if (format != VK_FORMAT_B8G8R8A8_UNORM && format != VK_FORMAT_B8G8R8A8_SRGB) return 0;
    VkFormatProperties attachment, half;
    vkGetPhysicalDeviceFormatProperties(d->phys, format, &attachment);
    vkGetPhysicalDeviceFormatProperties(d->phys, VK_FORMAT_R16G16B16A16_SFLOAT, &half);
    VkFormatFeatureFlags blit = VK_FORMAT_FEATURE_BLIT_SRC_BIT | VK_FORMAT_FEATURE_BLIT_DST_BIT;
    return (attachment.optimalTilingFeatures & blit) == blit && (half.optimalTilingFeatures & blit) == blit;
}

int im_device_has_tile_shaders(IMDevice *d) {
    return d->tile_layout && d->subgroup >= 4 && tile_colour_supported(d, VK_FORMAT_B8G8R8A8_UNORM);
}

int im_device_has_simdgroup(IMDevice *d) {
    return !d->cpu && d->subgroup == 32 && (d->compute_subgroup_ops & VK_SUBGROUP_FEATURE_BASIC_BIT);
}

int im_device_has_simd_shuffle(IMDevice *d) {
    /* The CPU tile lowering emulates specific collectives with workgroup memory. */
    return im_device_has_simdgroup(d) && d->subgroup_float16_shuffle &&
           (d->compute_subgroup_ops & VK_SUBGROUP_FEATURE_SHUFFLE_BIT);
}

IMCompute *im_tile_create(IMDevice *d, IMFunction *f, uint32_t format, uint32_t samples,
                          int matches_size, char *err, size_t errlen) {
    if (!d->tile_layout || !f->fn->implicit_tile) {
        seterr(err, errlen, "%s has no supported implicit tile imageblock", f->fn->name);
        return NULL;
    }
    int bytes;
    VkFormat colour = vkfmt(format, &bytes);
    if (!samples || (samples & (samples - 1)) || !tile_colour_supported(d, colour)) {
        seterr(err, errlen, "tile pipeline requires RGBA16Float or BGRA8 colour attachment 0 with a valid sample count");
        return NULL;
    }
    if (samples > 1) {
        if (!d->sample_rate_shading || !d->shader_resolve) {
            seterr(err, errlen, "multisample tile pipeline requires sampleRateShading and descriptor indexing");
            return NULL;
        }
        VkImageFormatProperties props;
        if (vkGetPhysicalDeviceImageFormatProperties(d->phys, colour, VK_IMAGE_TYPE_2D, VK_IMAGE_TILING_OPTIMAL,
                VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT, 0, &props) != VK_SUCCESS ||
            !(props.sampleCounts & (VkSampleCountFlagBits)samples)) {
            seterr(err, errlen, "sample count %u is not supported for tile pipeline colour format %u", samples, format);
            return NULL;
        }
    }
    if (f->fn->implicit_tile_subgroup32 && d->subgroup != 32) {
        seterr(err, errlen, "%s requires 32-wide Vulkan subgroups (device width is %u)", f->fn->name, d->subgroup);
        return NULL;
    }
    /* Lavapipe can report 32-wide subgroups at a forced vector width.
       Dispatch of tile shaders that require this width can abort the process. */
    if (f->fn->implicit_tile_subgroup32 && d->cpu) {
        seterr(err, errlen, "%s cannot use 32-wide Vulkan subgroups on a CPU device", f->fn->name);
        return NULL;
    }
    IMCompute *p = compute_create(d, f, err, errlen);
    if (p) {
        p->tile_matches_size = matches_size;
        p->tile_format = colour;
        p->tile_samples = samples;
    }
    return p;
}

uint32_t im_compute_max_threads(IMCompute *c) { (void)c; return 1024; }
void im_compute_release(IMCompute *c) {
    if (!c) return;
    for (int i = 0; i < c->nvar; i++) vkDestroyPipeline(c->d->dev, c->var[i].p, NULL);
    vkDestroyShaderModule(c->d->dev, c->mod, NULL);
    im_function_release(c->f);
    free(c);
}

static VkPipeline compute_variant(IMCmd *cmd, IMCompute *c, uint32_t tx, uint32_t ty, uint32_t tz) {
    if (c->f->fn->compute_derivatives && ((tx | ty) & 1u)) {
        snprintf(cmd->err, sizeof cmd->err, "%s requires even X and Y threadgroup dimensions", c->f->fn->name);
        return VK_NULL_HANDLE;
    }
    int tile = c->f->fn->implicit_tile;
    uint32_t tg[8] = {0};
    if (!tile) memcpy(tg, cmd->tgmem, sizeof tg);
    uint32_t iw = tile ? cmd->tile_width : 0, ih = tile ? cmd->tile_height : 0;
    uint32_t bytes = c->f->fn->imageblock_bytes;
    if (bytes) {
        iw = cmd->ib_width;
        ih = cmd->ib_height;
        if (!iw || !ih) {
            snprintf(cmd->err, sizeof cmd->err, "%s requires explicit imageblock dispatch dimensions", c->f->fn->name);
            return VK_NULL_HANDLE;
        }
        uint64_t shared = (uint32_t)c->f->fn->tgstatic;
        for (int k = 0; k < 8; k++) shared += ((uint64_t)tg[k] + 15) & ~UINT64_C(15);
        if (shared < 4 && c->f->fn->imageblock_tgmem) shared = 4;
        /* The translator reserves one scratch region per group of up to 32 threads. */
        uint32_t simdgroups = (tx * ty * tz + 31) / 32;
        shared += (uint64_t)simdgroups * c->f->fn->matrix_scratch_bytes_per_simdgroup;
        uint32_t limit = c->d->max_compute_shared_memory;
        if (shared > limit || (uint64_t)iw * ih > (limit - shared) / bytes) {
            snprintf(cmd->err, sizeof cmd->err, "%s: imageblock %ux%u exceeds the %u-byte shared memory limit",
                     c->f->fn->name, iw, ih, limit);
            return VK_NULL_HANDLE;
        }
    }
    if (tile) {
        uint64_t shared = (uint32_t)c->f->fn->tgstatic;
        shared += (uint64_t)((tx * ty * tz + 31) / 32) * c->f->fn->matrix_scratch_bytes_per_simdgroup;
        shared += (uint64_t)tx * ty * c->f->fn->tile_scratch_bytes_per_thread;
        if (shared > c->d->max_compute_shared_memory) {
            snprintf(cmd->err, sizeof cmd->err, "%s exceeds the tile threadgroup memory limit", c->f->fn->name);
            return VK_NULL_HANDLE;
        }
    }
    for (int i = 0; i < c->nvar; i++) {
        CompVariant *v = &c->var[i];
        if (v->tx == tx && v->ty == ty && v->tz == tz && v->ib_width == iw && v->ib_height == ih &&
            !memcmp(v->tg, tg, sizeof tg)) return v->p;
    }
    Spec s = {0}; spec_consts(&s, c->f);
    spec_add(&s, SPEC_WG, tx); spec_add(&s, SPEC_WG + 1, ty); spec_add(&s, SPEC_WG + 2, tz);
    uint32_t off = (uint32_t)c->f->fn->tgstatic;
    for (int k = 0; k < 8; k++) { spec_add(&s, SPEC_TG_BASE + k, off); off += (tg[k] + 15) & ~15u; }
    spec_add(&s, SPEC_TG_WORDS, off / 4 ? off / 4 : 1);
    if (bytes || tile) {
        spec_add(&s, SPEC_IMAGEBLOCK, iw);
        spec_add(&s, SPEC_IMAGEBLOCK + 1, ih);
    }
    if (tile) spec_add(&s, SPEC_SAMPLES, c->tile_samples ? c->tile_samples : 1);
    if (s.oom) { spec_free(&s); snprintf(cmd->err, sizeof cmd->err, "out of memory for %s specialisation constants", c->f->fn->name); return VK_NULL_HANDLE; }
    VkComputePipelineCreateInfo ci = {VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    VkPipelineShaderStageRequiredSubgroupSizeCreateInfo rs = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_REQUIRED_SUBGROUP_SIZE_CREATE_INFO, NULL, 32};
    int native_simd32 = c->d->simd32 && !c->f->fn->tile_collective_width;
    ci.stage = (VkPipelineShaderStageCreateInfo){VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
        native_simd32 ? &rs : NULL, 0, VK_SHADER_STAGE_COMPUTE_BIT, c->mod, "main", spec_info(&s)};
    ci.layout = tile ? c->d->tile_layout : c->d->layout;
    VkPipeline p = VK_NULL_HANDLE;
    VkResult r = vkCreateComputePipelines(c->d->dev, VK_NULL_HANDLE, 1, &ci, NULL, &p);
    spec_free(&s);
    if (r != VK_SUCCESS) { snprintf(cmd->err, sizeof cmd->err, "vkCreateComputePipelines(%s) failed: %d", c->f->fn->name, r); return VK_NULL_HANDLE; }
    if (c->nvar < 32) {
        CompVariant *v = &c->var[c->nvar++];
        *v = (CompVariant){.tx = tx, .ty = ty, .tz = tz, .ib_width = iw, .ib_height = ih, .p = p};
        memcpy(v->tg, tg, sizeof tg);
    } else {
        size_t n = cmd->ntransient_compute;
        VkPipeline *pending = realloc(cmd->transient_compute, (n + 1) * sizeof *pending);
        if (!pending) {
            vkDestroyPipeline(c->d->dev, p, NULL);
            snprintf(cmd->err, sizeof cmd->err, "could not retain compute pipeline for %s", c->f->fn->name);
            return VK_NULL_HANDLE;
        }
        cmd->transient_compute = pending;
        pending[cmd->ntransient_compute++] = p;
    }
    return p;
}

/* The module without fragment shader interlock: the translator puts the interlock (capability, extension, execution mode, begin and end) in every fragment function that
   can blend in the shader, and only a pipeline that does keeps it. */
static VkShaderModule strip_interlock(IMDevice *d, const uint32_t *w, size_t n, char *err, size_t errlen) {
    uint32_t *o = malloc(n * 4); size_t m = 0;
    if (n < 5) { free(o); return module(d, w, n, err, errlen); }
    memcpy(o, w, 5 * 4); m = 5;
    for (size_t i = 5; i < n; ) {
        uint32_t len = w[i] >> 16, op = w[i] & 0xFFFF; if (!len || i + len > n) { len = (uint32_t)(n - i); }
        int drop = (op == 17 && len == 2 && w[i + 1] == 5378)                                            /* OpCapability FragmentShaderPixelInterlockEXT */
                || (op == 10 && len >= 2 && !strncmp((const char *)&w[i + 1], "SPV_EXT_fragment_shader_interlock", (len - 1) * 4))
                || (op == 16 && len == 3 && w[i + 2] == 5366)                                            /* OpExecutionMode PixelInterlockOrderedEXT */
                || op == 5364 || op == 5365;                                                             /* OpBegin/EndInvocationInterlockEXT */
        if (!drop) { memcpy(o + m, w + i, len * 4); m += len; }
        i += len;
    }
    VkShaderModule mod = module(d, o, m, err, errlen); free(o); return mod;
}

/* mo-4zvmmv: a fragment function can have several outputs for one attachment, each under a function constant (air2spv.py: output_options). Its module holds them all, at locations of
   their own. The words that this makes hold the outputs that the pipeline's constants turn on, at their attachments, and nothing of the others. */
static int select_outputs(IMRender *r, const uint32_t *w, size_t n, char *err, size_t errlen) {
    const LibFn *fn = r->ff->fn; uint32_t bound = w[3], all = 0, on = 0; size_t m = 5;
    enum { OFF = 1, ON = 2 };   /* ON + the attachment */
    uint8_t *state = calloc(bound, 1); uint32_t *o = malloc(n * 4);
    if (!state || !o) { seterr(err, errlen, "could not allocate the outputs of %s", fn->name); goto fail; }
    for (int i = 0; i < fn->nrtoption; i++) {
        const RtOption *k = &fn->rtoption[i]; uint32_t bit = 1u << k->loc;
        int enabled = function_constant_word(r->ff, k->index, 0, 0) >> k->bit & 1;
        state[w[k->word - 2]] = enabled ? (uint8_t)(ON + k->loc) : OFF;
        all |= bit;
        if (enabled && on & bit) { seterr(err, errlen, "the function constants of %s turn on two outputs for colour attachment %u", fn->name, k->loc); goto fail; }
        if (enabled) on |= bit;
    }
    memcpy(o, w, 5 * 4);
    for (size_t i = 5, len; i < n; i += len) {
        uint32_t op = w[i] & 0xFFFF; len = w[i] >> 16;
        if (!len || len > n - i) { seterr(err, errlen, "the shader of %s is damaged", fn->name); goto fail; }
        if (op == 15) {   /* OpEntryPoint: model, function, name (its last word has a zero byte at the top), the interface */
            size_t at = m, k = 3;
            while (k < len && w[i + k] >> 24) k++;
            k = k < len ? k + 1 : len;
            memcpy(o + m, w + i, k * 4); m += k;
            for (; k < len; k++) if (w[i + k] >= bound || state[w[i + k]] != OFF) o[m++] = w[i + k];
            o[at] = (uint32_t)(m - at) << 16 | op;
            continue;
        }
        uint32_t id = op == 59 && len > 2 ? w[i + 2] : (op == 5 || op == 62 || op == 71) && len > 2 ? w[i + 1] : 0;   /* OpVariable; OpName, OpStore, OpDecorate */
        uint8_t s = id < bound ? state[id] : 0;
        if (s == OFF) continue;
        memcpy(o + m, w + i, len * 4);
        if (s && op == 71 && len == 4 && w[i + 2] == 30) o[m + 3] = s - ON;   /* Location */
        m += len;
    }
    free(state); r->fspv = o; r->nfspv = m; r->unwritten = all & ~on;
    return 0;
fail:
    free(state); free(o);
    return -1;
}

static int patch_varyings(IMRender *r, char *err, size_t errlen) {
    /* vertex (or mesh) outputs get locations in declaration order; fragment inputs take the location of the output with the same name */
    IMFunction *src = r->vf ? r->vf : r->mf;
    LibFn *vf = src->fn, *ff = r->ff ? r->ff->fn : NULL;
    int loc = 0;
    for (int i = 0; i < vf->nvary; i++) if (!strcmp(vf->vary[i].dir, "out")) vf->spv[vf->vary[i].word] = (uint32_t)loc++;
    if (!ff) return 0;
    for (int i = 0; i < ff->nvary; i++) {
        if (strcmp(ff->vary[i].dir, "in")) continue;
        int found = -1, l = 0;
        for (int k = 0; k < vf->nvary; k++) if (!strcmp(vf->vary[k].dir, "out")) { if (!strcmp(vf->vary[k].name, ff->vary[i].name)) found = l; l++; }
        if (found < 0) { seterr(err, errlen, "fragment input %s has no matching %s output", ff->vary[i].name, r->vf ? "vertex" : "mesh"); return -1; }
        ff->spv[ff->vary[i].word] = (uint32_t)found;
    }
    return 0;
}

IMRender *im_render_create(IMDevice *d, IMFunction *vertex, IMFunction *fragment, IMFunction *object, IMFunction *mesh, int color_format, int rasterize, char *err, size_t errlen) {
    IMFunction *all[4] = {vertex, fragment, object, mesh};
    for (int i = 0; i < 4; i++) if (all[i] && !all[i]->fn->supported) { seterr(err, errlen, "%s cannot run on this runtime: %s", all[i]->fn->name, all[i]->fn->reason); return NULL; }
    if ((vertex && vertex->fn->type != IM_FN_VERTEX) || (fragment && fragment->fn->type != IM_FN_FRAGMENT) || (object && object->fn->type != IM_FN_OBJECT) || (mesh && mesh->fn->type != IM_FN_MESH)) {
        seterr(err, errlen, "a pipeline stage was given a function of another type"); return NULL;
    }
    if (mesh && mesh->fn->payload && !object) { seterr(err, errlen, "mesh function %s reads an object payload, and the pipeline has no object function", mesh->fn->name); return NULL; }
    if (mesh && !d->mesh) { seterr(err, errlen, "this Vulkan device has no mesh shaders"); return NULL; }
    if (!vertex && !mesh) { seterr(err, errlen, "no vertex or mesh function"); return NULL; }
    if (fragment && fragment->fn->barycentric && !d->bary) { seterr(err, errlen, "%s reads [[barycentric_coord]] and this Vulkan device cannot run it (no VK_KHR_fragment_shader_barycentric, or a CPU device whose compiler lacks it)", fragment->fn->name); return NULL; }
    if (fragment && fragment->fn->stencil && !d->stencil_export) { seterr(err, errlen, "%s writes [[stencil]] and this Vulkan device has no VK_EXT_shader_stencil_export", fragment->fn->name); return NULL; }
    if (vertex && vertex->fn->patch_kind) {   /* a post-tessellation vertex function: Vulkan's evaluation shader, after the generated vertex and control shaders */
        if (!d->tess) { seterr(err, errlen, "%s is a post-tessellation vertex function and this Vulkan device has no tessellation shaders", vertex->fn->name); return NULL; }
        if (!vertex->fn->tvspv || !vertex->fn->tcspv) {
            seterr(err, errlen, "%s is a post-tessellation vertex function without generated vertex and control shaders: %s", vertex->fn->name, vertex->fn->tessreason[0] ? vertex->fn->tessreason : "none"); return NULL;
        }
    }
    int bpp; VkFormat cf = vkfmt(color_format, &bpp);
    if (cf == VK_FORMAT_UNDEFINED && color_format) { seterr(err, errlen, "colour attachment format %d is not supported", color_format); return NULL; }   /* 0: no attachment 0 (10.INIX-714) */
    IMRender *r = calloc(1, sizeof *r); r->d = d; r->vf = vertex; r->ff = rasterize ? fragment : NULL; r->of = object; r->mf = mesh; r->color = cf; r->color_a8 = color_format == 1; r->rasterize = rasterize;
    if (patch_varyings(r, err, errlen)) { free(r); return NULL; }
    function_retain(r->vf);
    function_retain(r->ff);
    function_retain(r->of);
    function_retain(r->mf);
    if (vertex) r->vmod = module(d, vertex->fn->spv, vertex->fn->nwords, err, errlen);
    if (vertex && vertex->fn->patch_kind) {
        r->tess = 1; r->partition = 0; r->winding = 0; r->step = 0; r->maxf = 16.0f;   /* Metal's defaults */
        r->tvmod = module(d, vertex->fn->tvspv, vertex->fn->tvwords, err, errlen); r->tcmod = module(d, vertex->fn->tcspv, vertex->fn->tcwords, err, errlen);
        im_render_set_tessellation(r, 0, 0, 0, 16.0f);
    }
    if (r->ff) {
        /* OpDecorate (71) ... SpecId (1) SPEC_SHBLEND marks a fragment function that can blend in the shader; OpExecutionMode (16) ... DepthReplacing (12) one that writes depth */
        const uint32_t *w = r->ff->fn->spv; size_t n = r->ff->fn->nwords;
        uint32_t *patched = NULL;
        const ColourVariants *variants = r->ff->fn->colour_variants;
        if (variants) {
            uint32_t loc = render_target_location(r->ff);
            uint32_t word = function_constant_word(r->ff, variants->index, variants->lane, 0);
            uint32_t field = (word >> variants->shift) & variants->mask;
            int integer = field - variants->start < variants->count;
            if (integer || loc) {
                if (loc >= 8 || !variants->shader[integer][loc].spv) {
                    seterr(err, errlen, "missing mixed colour shader for attachment %u", loc);
                    im_render_release(r);
                    return NULL;
                }
                /* Translation verifies that fragment input locations use the same word offsets in every variant. */
                const uint32_t *input = w;
                w = variants->shader[integer][loc].spv;
                n = variants->shader[integer][loc].words;
                if (r->ff->fn->nvary) {
                    patched = malloc(n * sizeof *patched);
                    if (!patched) {
                        seterr(err, errlen, "could not allocate mixed colour shader");
                        im_render_release(r);
                        return NULL;
                    }
                    memcpy(patched, w, n * sizeof *patched);
                    for (int i = 0; i < r->ff->fn->nvary; i++) {
                        uint32_t offset = r->ff->fn->vary[i].word;
                        patched[offset] = input[offset];
                    }
                    w = patched;
                }
            }
        }
        if (r->ff->fn->nrtoption) {
            if (select_outputs(r, w, n, err, errlen)) { free(patched); im_render_release(r); return NULL; }
            w = r->fspv; n = r->nfspv;
        }
        for (size_t i = 5; i < n && (w[i] >> 16); i += w[i] >> 16) {
            if ((w[i] & 0xFFFF) == 71 && (w[i] >> 16) == 4 && w[i + 2] == 1 && w[i + 3] == SPEC_SHBLEND) r->shblend = 1;
            if ((w[i] & 0xFFFF) == 16 && (w[i] >> 16) >= 3 && w[i + 2] == 12) r->depth_out = 1;
        }
        r->fmod = strip_interlock(d, w, n, err, errlen);
        free(patched);
    }
    if (object) r->omod = module(d, object->fn->spv, object->fn->nwords, err, errlen);
    if (mesh) r->mmod = module(d, mesh->fn->spv, mesh->fn->nwords, err, errlen);
    if ((r->vf && !r->vmod) || (r->ff && !r->fmod) || (r->of && !r->omod) || (r->mf && !r->mmod) ||
        (r->tess && (!r->tvmod || !r->tcmod))) {
        im_render_release(r);
        return NULL;
    }
    if (fragment) {   /* OpDecorate (71) ... SpecId (1) SPEC_RTREAD */
        const uint32_t *w = fragment->fn->spv; size_t n = fragment->fn->nwords;
        for (size_t i = 5; i < n && (w[i] >> 16); i += w[i] >> 16) if ((w[i] & 0xFFFF) == 71 && (w[i] >> 16) == 4 && w[i + 2] == 1 && w[i + 3] == SPEC_RTREAD) r->rtread |= 1;
        for (size_t i = 5; i < n && (w[i] >> 16); i += w[i] >> 16) if ((w[i] & 0xFFFF) == 71 && (w[i] >> 16) == 4 && w[i + 2] == 1 && w[i + 3] == SPEC_RTREADALL) r->rtread |= 2;
    }
    return r;
}
void im_render_release(IMRender *r) {
    if (!r) return;
    for (int i = 0; i < r->nvar; i++) vkDestroyPipeline(r->d->dev, r->var[i].p, NULL);
    VkShaderModule modules[] = { r->vmod, r->fmod, r->omod, r->mmod, r->fmod_sb, r->tvmod, r->tcmod };
    for (size_t i = 0; i < sizeof modules / sizeof *modules; i++)
        if (modules[i]) vkDestroyShaderModule(r->d->dev, modules[i], NULL);
    im_function_release(r->vf);
    im_function_release(r->ff);
    im_function_release(r->of);
    im_function_release(r->mf);
    free(r->fspv);
    free(r);
}

/* The evaluation shader's spacing and vertex order come from the pipeline (OpExecutionMode (16): SpacingEqual 1, SpacingFractionalEven 2, SpacingFractionalOdd 3,
   VertexOrderCw 4, VertexOrderCcw 5); pow2, which Vulkan lacks, is equal spacing with factors the control shader rounds up to a power of two. */
int im_render_set_tessellation(IMRender *r, int partition, int winding, int step, float max_factor) {
    if (!r->tess) return -1;
    r->partition = partition; r->winding = winding; r->step = step; r->maxf = max_factor > 0 ? max_factor : 16.0f;
    const uint32_t *w = r->vf->fn->spv; size_t n = r->vf->fn->nwords;
    uint32_t *o = malloc(n * 4); memcpy(o, w, n * 4);
    uint32_t spacing = partition == 2 ? 3u : partition == 3 ? 2u : 1u, order = winding == 1 ? 5u : 4u;
    for (size_t i = 5; i < n && (o[i] >> 16); i += o[i] >> 16)
        if ((o[i] & 0xFFFF) == 16 && (o[i] >> 16) == 3) {
            if (o[i + 2] >= 1 && o[i + 2] <= 3) o[i + 2] = spacing;
            else if (o[i + 2] == 4 || o[i + 2] == 5) o[i + 2] = order;
        }
    VkShaderModule m = module(r->d, o, n, NULL, 0); free(o);
    if (!m) return -1;
    if (r->vmod) vkDestroyShaderModule(r->d->dev, r->vmod, NULL);
    r->vmod = m; r->nvar = 0;   /* set before the first draw (makeRenderPipelineState), so no pipeline holds the old module */
    return 0;
}
void im_render_set_attachment_blend(IMRender *r, int index, const IMBlend *b) {
    if (index < 0 || index >= 8) return;
    r->blend[index] = *b;
}
void im_render_set_blend(IMRender *r, const IMBlend *b) { im_render_set_attachment_blend(r, 0, b); }
void im_render_set_vertex_attribute(IMRender *r, uint32_t location, int vk_format, uint32_t offset, uint32_t buffer) {
    if (r->nattr < 16) r->attr[r->nattr++] = (VkVertexInputAttributeDescription){location, buffer, (VkFormat)vk_format, offset};
}
void im_render_set_vertex_layout(IMRender *r, uint32_t buffer, uint32_t stride, int per_instance) {
    if (r->nbind < 8) r->bind[r->nbind++] = (VkVertexInputBindingDescription){buffer, stride, per_instance ? VK_VERTEX_INPUT_RATE_INSTANCE : VK_VERTEX_INPUT_RATE_VERTEX};
}
void im_cmd_set_vertex_buffer(IMCmd *c, int slot, IMBuffer *b, uint64_t offset) { if (slot >= 0 && slot < 31) { c->vb[slot] = b ? b->buf : VK_NULL_HANDLE; c->vboff[slot] = offset; } }
int im_render_set_depth_format(IMRender *r, int format) { int bpp; r->depth = format ? vkfmt(format, &bpp) : VK_FORMAT_UNDEFINED; return format && r->depth == VK_FORMAT_UNDEFINED ? -1 : 0; }

/* Metal's factor order differs from Vulkan's from 4 on (destination before source alpha, the saturated factor before the constants); the operations and the compare functions agree. */
static VkBlendFactor vkblend(int f) {
    static const VkBlendFactor t[] = {VK_BLEND_FACTOR_ZERO, VK_BLEND_FACTOR_ONE, VK_BLEND_FACTOR_SRC_COLOR, VK_BLEND_FACTOR_ONE_MINUS_SRC_COLOR, VK_BLEND_FACTOR_SRC_ALPHA,
        VK_BLEND_FACTOR_ONE_MINUS_SRC_ALPHA, VK_BLEND_FACTOR_DST_COLOR, VK_BLEND_FACTOR_ONE_MINUS_DST_COLOR, VK_BLEND_FACTOR_DST_ALPHA, VK_BLEND_FACTOR_ONE_MINUS_DST_ALPHA,
        VK_BLEND_FACTOR_SRC_ALPHA_SATURATE, VK_BLEND_FACTOR_CONSTANT_COLOR, VK_BLEND_FACTOR_ONE_MINUS_CONSTANT_COLOR, VK_BLEND_FACTOR_CONSTANT_ALPHA, VK_BLEND_FACTOR_ONE_MINUS_CONSTANT_ALPHA};
    return f >= 0 && f < 15 ? t[f] : VK_BLEND_FACTOR_ONE;
}

/* The Metal alpha equation uses the logical destination alpha in the red lane. */
static VkBlendFactor vkblend_a8(int f) {
    switch (vkblend(f)) {
    case VK_BLEND_FACTOR_SRC_COLOR: return VK_BLEND_FACTOR_SRC_ALPHA;
    case VK_BLEND_FACTOR_ONE_MINUS_SRC_COLOR: return VK_BLEND_FACTOR_ONE_MINUS_SRC_ALPHA;
    case VK_BLEND_FACTOR_DST_ALPHA: return VK_BLEND_FACTOR_DST_COLOR;
    case VK_BLEND_FACTOR_ONE_MINUS_DST_ALPHA: return VK_BLEND_FACTOR_ONE_MINUS_DST_COLOR;
    case VK_BLEND_FACTOR_SRC_ALPHA_SATURATE: return VK_BLEND_FACTOR_ONE;
    case VK_BLEND_FACTOR_CONSTANT_COLOR: return VK_BLEND_FACTOR_CONSTANT_ALPHA;
    case VK_BLEND_FACTOR_ONE_MINUS_CONSTANT_COLOR: return VK_BLEND_FACTOR_ONE_MINUS_CONSTANT_ALPHA;
    default: return vkblend(f);
    }
}

static int pass_samples(IMCmd *c);
static VkPrimitiveTopology topo(int prim) {
    switch (prim) { case 0: return VK_PRIMITIVE_TOPOLOGY_POINT_LIST; case 1: return VK_PRIMITIVE_TOPOLOGY_LINE_LIST; case 2: return VK_PRIMITIVE_TOPOLOGY_LINE_STRIP;
                    case 4: return VK_PRIMITIVE_TOPOLOGY_TRIANGLE_STRIP; default: return VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST; }
}

/* Whether a draw blends in the shader: a blended 8-bit unorm attachment that is a storage image, on a device with pixel interlock, and no depth test or depth output
   (the shader writes the attachment before the late depth test would discard it). Otherwise the hardware blends. */
static int shader_blends(IMCmd *cmd, IMRender *r) {
    return r->d->interlock && r->shblend && r->blend[0].enabled && !r->depth_out && cmd->target && cmd->target->storage && cmd->target->fmt == r->color
        && (r->color == VK_FORMAT_R8G8B8A8_UNORM || r->color == VK_FORMAT_B8G8R8A8_UNORM)
        && (r->depth == VK_FORMAT_UNDEFINED || (cmd->depth_cmp == 7 && !cmd->depth_write)) && !(cmd->stencil && cmd->stencil_test);
}

static uint32_t blend_word(const IMBlend *b) {
    uint32_t m = b->mask >= 0 && b->set ? (uint32_t)b->mask & 15u : 15u;
    return 1u | (uint32_t)(b->src_rgb & 31) << 1 | (uint32_t)(b->dst_rgb & 31) << 6 | (uint32_t)(b->rgb_op & 7) << 11 | (uint32_t)(b->src_alpha & 31) << 14
         | (uint32_t)(b->dst_alpha & 31) << 19 | (uint32_t)(b->alpha_op & 7) << 24 | m << 27;
}

static VkPipeline render_variant(IMCmd *cmd, IMRender *r, int prim, uint32_t ox, uint32_t oy, uint32_t oz, uint32_t mx, uint32_t my, uint32_t mz, int sb) {
    /* the pass's other colour attachments (10.INIX-714) are part of the pipeline: their formats, and how many there are */
    int ncol = 1; VkFormat cols[8] = {cmd->target || !cmd->in_pass ? r->color : VK_FORMAT_UNDEFINED};
    for (int i = 1; i < 8; i++) { cols[i] = cmd->mrt[i] ? cmd->mrt[i]->fmt : VK_FORMAT_UNDEFINED; if (cmd->mrt[i]) ncol = i + 1; }
    int samples = pass_samples(cmd);
    if (samples > 1 && cmd->pass_depth && (cmd->depth_cmp != 7 || cmd->depth_write) && r->ff && r->ff->fn->conditional_depth) {
        /* A single FragCoord.z cannot preserve raster depth at each covered sample. */
        snprintf(cmd->err, sizeof cmd->err, "conditional fragment depth with a multisample depth attachment");
        return VK_NULL_HANDLE;
    }
    int key[22] = {prim, (int)ox, (int)oy, (int)oz, (int)mx, (int)my, (int)mz, cmd->depth_cmp, cmd->depth_write, sb, ncol};
    for (int i = 1; i < 8; i++) key[10 + i] = (int)cols[i];
    uint32_t alpha_targets = cols[0] != VK_FORMAT_UNDEFINED && r->color_a8;
    for (int i = 1; i < ncol; i++)
        if (cmd->mrt[i] && cmd->mrt[i]->mtl_fmt == 1) alpha_targets |= 1u << i;
    key[18] = (int)cols[0]; key[19] = samples; key[20] = (int)alpha_targets; key[21] = cmd->stencil ? (int)cmd->stencil->fmt : 0;
    for (int i = 0; i < r->nvar; i++) if (!memcmp(r->var[i].key, key, sizeof key)) return r->var[i].p;
    VkPipelineShaderStageCreateInfo st[5]; int ns = 0;
    Spec sv = {0}, sf = {0}, so = {0}, sm = {0}, sc = {0};
    if (r->tess) {
        float mf = r->maxf; uint32_t mfb; memcpy(&mfb, &mf, 4);
        spec_add(&sc, SPEC_TESS, (uint32_t)r->partition); spec_add(&sc, SPEC_TESS + 1, mfb); spec_add(&sc, SPEC_TESS + 2, (uint32_t)r->step);
        st[ns++] = (VkPipelineShaderStageCreateInfo){VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, NULL, 0, VK_SHADER_STAGE_VERTEX_BIT, r->tvmod, "main", NULL};
        st[ns++] = (VkPipelineShaderStageCreateInfo){VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, NULL, 0, VK_SHADER_STAGE_TESSELLATION_CONTROL_BIT, r->tcmod, "main", spec_info(&sc)};
        spec_consts(&sv, r->vf);
        st[ns++] = (VkPipelineShaderStageCreateInfo){VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, NULL, 0, VK_SHADER_STAGE_TESSELLATION_EVALUATION_BIT, r->vmod, "main", spec_info(&sv)};
    }
    else if (r->vf) { spec_consts(&sv, r->vf); st[ns++] = (VkPipelineShaderStageCreateInfo){VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, NULL, 0, VK_SHADER_STAGE_VERTEX_BIT, r->vmod, "main", spec_info(&sv)}; }
    if (r->of) {
        spec_consts(&so, r->of); spec_add(&so, SPEC_WG, ox); spec_add(&so, SPEC_WG + 1, oy); spec_add(&so, SPEC_WG + 2, oz);
        st[ns++] = (VkPipelineShaderStageCreateInfo){VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, NULL, 0, VK_SHADER_STAGE_TASK_BIT_EXT, r->omod, "main", spec_info(&so)};
    }
    if (r->mf) {
        spec_consts(&sm, r->mf); spec_add(&sm, SPEC_WG, mx); spec_add(&sm, SPEC_WG + 1, my); spec_add(&sm, SPEC_WG + 2, mz);
        st[ns++] = (VkPipelineShaderStageCreateInfo){VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, NULL, 0, VK_SHADER_STAGE_MESH_BIT_EXT, r->mmod, "main", spec_info(&sm)};
    }
    if (sb && !r->fmod_sb) {
        r->fmod_sb = module(r->d, r->fspv ? r->fspv : r->ff->fn->spv, r->fspv ? r->nfspv : r->ff->fn->nwords, cmd->err, sizeof cmd->err);
        if (!r->fmod_sb) { spec_free(&sv); spec_free(&sf); spec_free(&so); spec_free(&sm); spec_free(&sc); return VK_NULL_HANDLE; }
    }
    if (r->ff) {
        spec_consts(&sf, r->ff);
        if (alpha_targets) spec_add(&sf, SPEC_A8_TARGETS, alpha_targets);
        for (int i = 0; i < ncol; i++)
            if (!r->blend[i].enabled && ((alpha_targets & (1u << i)) || cols[i] == VK_FORMAT_R8G8B8A8_UNORM || cols[i] == VK_FORMAT_B8G8R8A8_UNORM))
                spec_add(&sf, i == 0 ? SPEC_UNORM8 : SPEC_UNORM8X + i, 1);
        if (sb) spec_add(&sf, SPEC_SHBLEND, blend_word(&r->blend[0]));
        spec_add(&sf, SPEC_SAMPLES, (uint32_t)samples);
        st[ns++] = (VkPipelineShaderStageCreateInfo){VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, NULL, 0, VK_SHADER_STAGE_FRAGMENT_BIT, sb ? r->fmod_sb : r->fmod, "main", spec_info(&sf)};
    }
    VkPipelineVertexInputStateCreateInfo vi = {VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    vi.vertexAttributeDescriptionCount = (uint32_t)r->nattr; vi.pVertexAttributeDescriptions = r->attr; vi.vertexBindingDescriptionCount = (uint32_t)r->nbind; vi.pVertexBindingDescriptions = r->bind;
    VkPipelineInputAssemblyStateCreateInfo ia = {VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO}; ia.topology = r->tess ? VK_PRIMITIVE_TOPOLOGY_PATCH_LIST : topo(prim);
    VkPipelineTessellationStateCreateInfo ts = {VK_STRUCTURE_TYPE_PIPELINE_TESSELLATION_STATE_CREATE_INFO}; ts.patchControlPoints = r->tess ? (uint32_t)r->vf->fn->patch_n : 0;
    VkPipelineViewportStateCreateInfo vp = {VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO}; vp.viewportCount = 1; vp.scissorCount = 1;
    VkPipelineRasterizationStateCreateInfo rs = {VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO};
    rs.rasterizerDiscardEnable = r->rasterize ? VK_FALSE : VK_TRUE; rs.polygonMode = VK_POLYGON_MODE_FILL; rs.cullMode = VK_CULL_MODE_NONE; rs.frontFace = VK_FRONT_FACE_CLOCKWISE; rs.lineWidth = 1.0f;
    VkPipelineMultisampleStateCreateInfo ms = {VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO}; ms.rasterizationSamples = (VkSampleCountFlagBits)samples;   /* 10.INIX-717: the pass's samples */
    VkPipelineDepthStencilStateCreateInfo dz = {VK_STRUCTURE_TYPE_PIPELINE_DEPTH_STENCIL_STATE_CREATE_INFO};
    dz.depthTestEnable = cmd->depth_cmp != 7 || cmd->depth_write ? VK_TRUE : VK_FALSE; dz.depthWriteEnable = cmd->depth_write ? VK_TRUE : VK_FALSE; dz.depthCompareOp = (VkCompareOp)cmd->depth_cmp;
    VkPipelineColorBlendAttachmentState bas[8] = {0};
    for (int i = 0; i < ncol; i++) {
        const IMBlend *b = &r->blend[i];
        VkPipelineColorBlendAttachmentState *ba = &bas[i];
        if (i == 0 && sb) continue;  /* The shader writes attachment 0. */
        ba->colorWriteMask = b->set && b->mask >= 0 ? (VkColorComponentFlags)b->mask : 0xF;
        if (alpha_targets & (1u << i)) {
            ba->colorWriteMask = ba->colorWriteMask & VK_COLOR_COMPONENT_A_BIT ? VK_COLOR_COMPONENT_R_BIT : 0;
            ba->blendEnable = b->enabled;
            ba->colorBlendOp = (VkBlendOp)b->alpha_op;
            ba->srcColorBlendFactor = vkblend_a8(b->src_alpha);
            ba->dstColorBlendFactor = vkblend_a8(b->dst_alpha);
        } else if (b->enabled) {
            ba->blendEnable = VK_TRUE;
            ba->colorBlendOp = (VkBlendOp)b->rgb_op; ba->alphaBlendOp = (VkBlendOp)b->alpha_op;
            ba->srcColorBlendFactor = vkblend(b->src_rgb); ba->dstColorBlendFactor = vkblend(b->dst_rgb);
            ba->srcAlphaBlendFactor = vkblend(b->src_alpha); ba->dstAlphaBlendFactor = vkblend(b->dst_alpha);
        }
    }
    if (r->ff && r->ff->fn->rtfc) {
        const LibFn *fn = r->ff->fn;
        uint32_t at = render_target_location(r->ff);
        /* Disable the other locations emitted for this output. Preserve fixed outputs. */
        uint32_t mask = fn->rtfc_mask ? fn->rtfc_mask : 7u;
        for (uint32_t i = 0; i < 8; i++) if (i != at && (i & mask) == i) bas[i].colorWriteMask = 0;
    }
    for (uint32_t i = 0; i < 8; i++) if (r->unwritten & 1u << i) bas[i].colorWriteMask = 0;
    if (sv.oom || sf.oom || so.oom || sm.oom || sc.oom) {
        spec_free(&sv); spec_free(&sf); spec_free(&so); spec_free(&sm); spec_free(&sc);
        snprintf(cmd->err, sizeof cmd->err, "out of memory for render pipeline specialisation constants");
        return VK_NULL_HANDLE;
    }
    if (!r->d->independent_blend) for (int i = 1; i < ncol; i++) {
        if (memcmp(&bas[0], &bas[i], sizeof bas[i])) {
            spec_free(&sv); spec_free(&sf); spec_free(&so); spec_free(&sm); spec_free(&sc);
            snprintf(cmd->err, sizeof cmd->err, "independent colour attachment blending is not supported");
            return VK_NULL_HANDLE;
        }
    }
    VkPipelineColorBlendStateCreateInfo cb = {VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO}; cb.attachmentCount = (uint32_t)ncol; cb.pAttachments = bas;
    VkDynamicState dyn[10] = {VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR, VK_DYNAMIC_STATE_BLEND_CONSTANTS, VK_DYNAMIC_STATE_CULL_MODE, VK_DYNAMIC_STATE_FRONT_FACE,
                              VK_DYNAMIC_STATE_STENCIL_TEST_ENABLE, VK_DYNAMIC_STATE_STENCIL_OP, VK_DYNAMIC_STATE_STENCIL_COMPARE_MASK, VK_DYNAMIC_STATE_STENCIL_WRITE_MASK,
                              VK_DYNAMIC_STATE_STENCIL_REFERENCE};   /* bind_render sets those from the cull mode on */
    VkPipelineDynamicStateCreateInfo ds = {VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO, NULL, 0, cmd->stencil ? 10 : 5, dyn};
    VkPipelineRenderingCreateInfo ri = {VK_STRUCTURE_TYPE_PIPELINE_RENDERING_CREATE_INFO}; ri.colorAttachmentCount = (uint32_t)ncol; ri.pColorAttachmentFormats = cols; ri.depthAttachmentFormat = r->depth;
    if (cmd->stencil) ri.stencilAttachmentFormat = cmd->stencil->fmt;
    VkGraphicsPipelineCreateInfo gi = {VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO, &ri};
    gi.stageCount = (uint32_t)ns; gi.pStages = st;
    if (r->vf) { gi.pVertexInputState = &vi; gi.pInputAssemblyState = &ia; }
    if (r->tess) gi.pTessellationState = &ts;
    gi.pViewportState = &vp; gi.pRasterizationState = &rs; gi.pMultisampleState = &ms; gi.pColorBlendState = &cb; gi.pDynamicState = &ds; gi.layout = r->d->layout;
    if (r->depth != VK_FORMAT_UNDEFINED || cmd->stencil) gi.pDepthStencilState = &dz;
    VkPipeline p = VK_NULL_HANDLE;
    VkResult res = vkCreateGraphicsPipelines(r->d->dev, VK_NULL_HANDLE, 1, &gi, NULL, &p);
    spec_free(&sv); spec_free(&sf); spec_free(&so); spec_free(&sm); spec_free(&sc);
    if (res != VK_SUCCESS) { snprintf(cmd->err, sizeof cmd->err, "vkCreateGraphicsPipelines failed: %d", res); return VK_NULL_HANDLE; }
    if (r->nvar < 16) { memcpy(r->var[r->nvar].key, key, sizeof key); r->var[r->nvar++].p = p; }
    return p;
}

/* ------------------------------------------------------------------------------------------------------------------------------------------------------------------ */
/* The tables air2spv.py's apple_* functions read (INIX_MTL_MATH overrides the file). Without them every entry is 0, so those functions give the correctly rounded value. */
static void load_math(IMDevice *d) {
    const char *path = getenv("INIX_MTL_MATH"); if (!path || !*path) path = INIX_MATH_TABLE;
    unsigned char *raw = calloc(1, MATH_BYTES); uLongf n = MATH_BYTES; int ok = 0;
    FILE *f = fopen(path, "rb");
    if (f) {
        fseek(f, 0, SEEK_END); long len = ftell(f); fseek(f, 0, SEEK_SET);
        unsigned char *z = len > 0 ? malloc((size_t)len) : NULL;
        if (z && fread(z, 1, (size_t)len, f) == (size_t)len && uncompress(raw, &n, z, (uLong)len) == Z_OK && n == MATH_BYTES) ok = 1;
        free(z); fclose(f);
    }
    if (!ok) { fprintf(stderr, "inixmtl: no float-function tables at %s; Apple's float functions fall back to correctly rounded values\n", path); memset(raw, 0, MATH_BYTES); }
    d->math = im_buffer_create(d, MATH_BYTES, raw); free(raw);
}

IMCmd *im_cmd_create(IMDevice *d) {
    IMCmd *c = calloc(1, sizeof *c);
    if (!c) return NULL;
    c->d = d; c->depth_cmp = 7;
    if (d->bounds == 2) {
        /* The two report words hold the loop limit and bounds escape flags. */
        c->safety_flags = im_buffer_create(d, 2 * sizeof(uint32_t), NULL);
        if (!c->safety_flags) { free(c); return NULL; }
        im_cmd_set_safety(c, c->safety_flags->addr, 0);
    }
    if (d->float64 && !d->math) load_math(d);
    if (d->math) for (int s = 0; s < 5; s++) c->table[s][SLOT_MATH] = d->math->addr;
    VkCommandBufferAllocateInfo ai = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, NULL, d->pool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1};
    vkAllocateCommandBuffers(d->dev, &ai, &c->cb);
    VkCommandBufferBeginInfo bi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, NULL, VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT, NULL};
    vkBeginCommandBuffer(c->cb, &bi);
    if (d->bounds) for (int s = 0; s < 5; s++) { c->table[s][SLOT_LO] = d->arena_addr; c->table[s][SLOT_HI] = d->arena_addr + d->arena_size - BOUNDS_GUARD; }
    return c;
}

static uint64_t upload(IMCmd *c, const void *data, size_t len) {
    size_t need = (len + 255) & ~(size_t)255;
    Chunk *ch = c->nchunks ? &c->chunks[c->nchunks - 1] : NULL;
    if (!ch || ch->used + need > ch->b->len) {
        c->chunks = realloc(c->chunks, sizeof(Chunk) * (size_t)(c->nchunks + 1));
        ch = &c->chunks[c->nchunks++]; ch->b = im_buffer_create(c->d, need > UPLOAD_CHUNK ? need : UPLOAD_CHUNK, NULL); ch->used = 0;
    }
    memcpy((char *)ch->b->map + ch->used, data, len);
    uint64_t a = ch->b->addr + ch->used; ch->used += need;
    return a;
}

void im_cmd_set_compute(IMCmd *c, IMCompute *p) { c->comp = p; }
void im_cmd_set_buffer(IMCmd *c, int stage, int slot, uint64_t address) {
    if (stage < 0 || stage >= 5 || slot < 0 || slot >= SLOT_TEX) return;
    if (stage < 3) c->visible[stage][slot] = NULL;
    c->table[stage][slot] = address;
}
void im_cmd_set_bytes(IMCmd *c, int stage, int slot, const void *bytes, size_t len) {
    if (stage >= 0 && stage < 5 && slot >= 0 && slot < SLOT_TEX)
        im_cmd_set_buffer(c, stage, slot, upload(c, bytes, len));
}

int im_cmd_set_visible_table(IMCmd *c, int stage, int slot, const IMFunction *owner,
                             const uint32_t *ordinals, uint32_t count) {
    if (c->err[0]) return -1;
    if (stage < 0 || stage >= 3 || slot < 0 || slot >= SLOT_TEX || count > IM_VISIBLE_MAX_ITEMS ||
        (count && (!owner || !ordinals || owner->lib->d != c->d ||
                   owner->fn->type != (stage == IM_STAGE_VERTEX ? IM_FN_VERTEX :
                                       stage == IM_STAGE_FRAGMENT ? IM_FN_FRAGMENT : IM_FN_KERNEL) ||
                   !(owner->fn->visible_slots & (UINT32_C(1) << slot))))) {
        im_cmd_fail(c, "invalid visible function table binding");
        return -1;
    }
    im_cmd_set_buffer(c, stage, slot, 0);
    if (!count) return 0;

    // Status word, table length, zero sentinel, then linked function ordinals.
    uint32_t data[3 + IM_VISIBLE_MAX_ITEMS] = {0, count, 0};
    for (uint32_t i = 0; i < count; i++) {
        if (ordinals[i] > owner->fn->visible_count) {
            im_cmd_fail(c, "invalid linked function ordinal in visible function table");
            return -1;
        }
        data[3 + i] = ordinals[i];
    }
    VisibleBinding *binding = malloc(sizeof *binding);
    IMBuffer *payload = binding ? im_buffer_create(c->d, (3 + count) * sizeof(uint32_t), data) : NULL;
    if (!payload) {
        free(binding);
        im_cmd_fail(c, "cannot allocate visible function table");
        return -1;
    }
    *binding = (VisibleBinding){c->visible_allocations, owner, payload};
    c->visible_allocations = binding;
    c->visible[stage][slot] = binding;
    return 0;
}

static uint64_t upload_stage_table(IMCmd *c, int stage, const IMFunction *fn) {
    uint32_t slots = fn ? fn->fn->visible_slots : 0;
    if (!slots) return upload(c, c->table[stage], sizeof c->table[0]);
    uint64_t table[TABLE_SLOTS];
    memcpy(table, c->table[stage], sizeof table);
    while (slots) {
        int slot = __builtin_ctz(slots);
        slots &= slots - 1;
        const VisibleBinding *binding = c->visible[stage][slot];
        table[slot] = (binding && binding->owner == fn ? binding->payload : c->inactive_visible_table)->addr;
    }
    return upload(c, table, sizeof table);
}

/* The same handle goes in direct bindings and argument buffers. Its high bits describe the available views. */
static uint64_t texture_handle(IMDevice *d, uint32_t index) {
    return index
        | (uint64_t)(index < MAX_TEX && d->tex_unorm8[index]) << 32
        | (uint64_t)(index < MAX_TEX && d->tex_srgbw[index]) << 33
        | (uint64_t)(index < MAX_TEX && d->tex_f16u[index]) << 34
        | (uint64_t)(index < MAX_TEX && d->tex_a8[index]) << 35
        | (index < MAX_TEX ? (uint64_t)d->tex_swizzle[index] << 36 : 0);
}
uint64_t im_texture_handle(IMTexture *t) { return texture_handle(t->d, t->index); }

void im_cmd_set_texture(IMCmd *c, int stage, int slot, uint32_t index) {
    if (stage >= 0 && stage < 5 && slot >= 0 && slot < 128) c->table[stage][SLOT_TEX + slot] = texture_handle(c->d, index);
}
void im_cmd_set_sampler(IMCmd *c, int stage, int slot, uint32_t index) {
    if (stage >= 0 && stage < 5 && slot >= 0 && slot < 16) c->table[stage][SLOT_SMP + slot] = index | (uint64_t)(index < MAX_SMP && c->d->smp_linear[index]) << 32;
}
void im_cmd_set_tgmem(IMCmd *c, int slot, uint32_t len) {
    if (c->in_pass) {
        (void)im_cmd_set_tile_tgmem(c, slot, len, 0);
        return;
    }
    if (slot >= 0 && slot < 8) c->tgmem[slot] = len;
}
int im_cmd_set_tile_tgmem(IMCmd *c, int slot, uint32_t len, uint32_t offset) {
    if (c->err[0]) return -1;
    if (!c->in_pass) {
        im_cmd_fail(c, "tile threadgroup memory requires an active render pass");
        return -1;
    }
    if (slot < 0 || slot >= 8 || (len & 15u) || (offset & 15u)) {
        im_cmd_fail(c, "invalid tile threadgroup memory length, offset or index");
        return -1;
    }
    if (!c->tile_pass_tgmem_len && offset) {
        im_cmd_fail(c, "non-zero tile threadgroup memory offset requires pass threadgroupMemoryLength");
        return -1;
    }
    uint32_t limit = c->tile_pass_tgmem_len ? c->tile_pass_tgmem_len : c->d->max_compute_shared_memory;
    if ((uint64_t)offset + (uint64_t)len > limit) {
        char msg[256];
        snprintf(msg, sizeof msg, "tile threadgroup memory range exceeds the %u-byte limit", limit);
        im_cmd_fail(c, msg);
        return -1;
    }
    c->tile_tgmem[slot] = len;
    c->tile_tgmem_off[slot] = offset;
    return 0;
}
int im_cmd_set_imageblock_size(IMCmd *c, uint32_t width, uint32_t height) {
    if (c->err[0]) return -1;
    if (!width || !height) {
        snprintf(c->err, sizeof c->err, "invalid imageblock dimensions %ux%u", width, height);
        return -1;
    }
    c->ib_width = width;
    c->ib_height = height;
    return 0;
}
void im_cmd_set_safety(IMCmd *c, uint64_t flags, uint64_t window) { for (int s = 0; s < 5; s++) { c->table[s][SLOT_FLAGS] = flags; c->table[s][SLOT_WINDOW] = window; } }

static void push_layout(IMCmd *c, VkPipelineLayout layout, uint64_t t0, uint64_t t1, uint64_t t2, uint32_t gx, uint32_t gy, uint32_t gz) {
    struct { uint64_t t[3]; uint32_t g[4]; } pc = {{t0, t1, t2}, {gx, gy, gz, 0}};
    vkCmdPushConstants(c->cb, layout, VK_SHADER_STAGE_ALL, 0, 40, &pc);
}

static void push(IMCmd *c, uint64_t t0, uint64_t t1, uint64_t t2, uint32_t gx, uint32_t gy, uint32_t gz) {
    push_layout(c, c->d->layout, t0, t1, t2, gx, gy, gz);
}

/* 10.INIX-715: a buffer argument of F with no buffer bound at its slot. The translated shader would read address 0, which on a real GPU is a
 * page fault and a lost device (seen once with a RealityKit frame). The argument is given ZERO_BUF zeroed bytes instead, and that is logged
 * once per function. (CoreRE draws its background with a vertex function whose entityConstants buffer it does not bind.)
 * 10.INIX-721: the zero buffer is shared by every command, so an argument the shader may write (air.read_write or air.write) is refused instead:
 * a write would change what every later unbound read sees. */
#define ZERO_BUF (1u << 20)
static int unbound(IMCmd *c, IMFunction *f, int stage) {
    if (!f) return 0;
    if (f->fn->visible_error) {
        if (!c->visible_error) c->visible_error = im_buffer_create(c->d, sizeof(uint32_t), NULL);
        if (!c->visible_error) {
            im_cmd_fail(c, "cannot allocate visible function error status");
            return -1;
        }
        c->table[stage][SLOT_VISIBLE_ERROR] = c->visible_error->addr;
    }
    uint32_t slots = f->fn->visible_slots;
    while (slots) {
        int slot = __builtin_ctz(slots);
        slots &= slots - 1;
        if (!c->visible[stage][slot] || c->visible[stage][slot]->owner != f) {
            if (!visible_table_active(f, slot)) {
                if (!c->inactive_visible_table) {
                    // Keep a safe table address for inactive arguments.
                    const uint32_t empty[3] = {0, 0, 0};
                    c->inactive_visible_table = im_buffer_create(c->d, sizeof empty, empty);
                    if (!c->inactive_visible_table) {
                        im_cmd_fail(c, "cannot allocate inactive visible function table");
                        return -1;
                    }
                }
                continue;
            }
            snprintf(c->err, sizeof c->err, "%s: visible function table %d is missing or belongs to another pipeline", f->fn->name, slot);
            return -1;
        }
    }
    for (int i = 0; i < f->fn->narg; i++) {
        FArg *a = &f->fn->args[i];
        if (a->kind == IM_ARG_BUFFER && a->slot >= 0 && a->slot < SLOT_TEX && !c->table[stage][a->slot]) {
            if (a->wr) {
                if (!a->fc) { snprintf(c->err, sizeof c->err, "%s: buffer %d (%s) is not bound and the function may write it", f->fn->name, a->slot, a->name); return -1; }
            } else {
                if (!c->d->zero && !(c->d->zero = im_buffer_create(c->d, ZERO_BUF, NULL))) { snprintf(c->err, sizeof c->err, "%s: buffer %d (%s) is not bound", f->fn->name, a->slot, a->name); return -1; }
                c->table[stage][a->slot] = c->d->zero->addr;
                if (!a->fc && !f->fn->zero_noted) { f->fn->zero_noted = 1; fprintf(stderr, "inixmtl: %s: buffer %d (%s) is not bound; it reads %u zero bytes\n", f->fn->name, a->slot, a->name, ZERO_BUF); }
            }
        }
        /* 10.INIX-721, 11.INIX-950: after the zero buffer is placed, so its address is checked too; XOR with gen_xor matches the shader's SPEC_GEN_XOR */
        if (f->fn->gentag && a->kind == IM_ARG_BUFFER && a->slot >= 0 && a->slot < SLOT_TEX && c->table[stage][a->slot]) {
            uint32_t raw = (uint32_t)(c->table[stage][a->slot] >> 62);
            uint32_t tag = raw ^ c->d->gen_xor;
            if ((f->fn->gentag >> tag) & 1) {
                snprintf(c->err, sizeof c->err, "%s: buffer %d (%s) is at device address %#llx, whose bits 62 and 63 (%u, XOR %u = tag %u) are a tag of the pointers this function has",
                         f->fn->name, a->slot, a->name, (unsigned long long)c->table[stage][a->slot], raw, c->d->gen_xor, tag);
                return -1;
            }
        }
    }
    return 0;
}

/* 10.INIX-717: dispatchThreadgroups:indirectBuffer: (MTLDispatchThreadgroupsIndirectArguments is VkDispatchIndirectCommand). The grid push constant is all ones, so
   the dispatchThreads guard passes every thread; a kernel that reads threads_per_grid is refused, as that value lives only in the GPU's copy of the arguments. */
int im_cmd_dispatch_indirect(IMCmd *c, IMBuffer *args, uint64_t offset, uint32_t tx, uint32_t ty, uint32_t tz) {
    if (c->err[0]) return -1;
    if (!c->comp) { snprintf(c->err, sizeof c->err, "dispatch without a compute pipeline"); return -1; }
    if (c->in_pass || c->comp->f->fn->implicit_tile) {
        im_cmd_fail(c, "compute dispatch requires a compute pipeline outside a render pass");
        return -1;
    }
    if (!args) { snprintf(c->err, sizeof c->err, "indirect dispatch without an argument buffer"); return -1; }
    if (!tx || !ty || !tz || tx > 1024 / ty / tz) { snprintf(c->err, sizeof c->err, "threads per threadgroup %ux%ux%u", tx, ty, tz); return -1; }
    if (c->comp->f->fn->gridsize) { snprintf(c->err, sizeof c->err, "indirect dispatch of %s, which reads threads_per_grid, is not supported", c->comp->f->fn->name); return -1; }
    if (unbound(c, c->comp->f, IM_STAGE_KERNEL)) return -1;
    VkPipeline p = compute_variant(c, c->comp, tx, ty, tz); if (!p) return -1;
    uint64_t t = upload_stage_table(c, IM_STAGE_KERNEL, c->comp->f);
    vkCmdBindPipeline(c->cb, VK_PIPELINE_BIND_POINT_COMPUTE, p);
    vkCmdBindDescriptorSets(c->cb, VK_PIPELINE_BIND_POINT_COMPUTE, c->d->layout, 0, 1, &c->d->set, 0, NULL);
    push(c, t, 0, 0, UINT32_MAX, UINT32_MAX, UINT32_MAX);
    vkCmdDispatchIndirect(c->cb, args->buf, offset);
    full_barrier(c->cb);
    return 0;
}

int im_cmd_dispatch(IMCmd *c, uint32_t gx, uint32_t gy, uint32_t gz, uint32_t tx, uint32_t ty, uint32_t tz, int threads) {
    if (c->err[0]) return -1;
    if (!c->comp) { snprintf(c->err, sizeof c->err, "dispatch without a compute pipeline"); return -1; }
    if (c->in_pass || c->comp->f->fn->implicit_tile) {
        im_cmd_fail(c, "compute dispatch requires a compute pipeline outside a render pass");
        return -1;
    }
    if (!tx || !ty || !tz || tx > 1024 / ty / tz) { snprintf(c->err, sizeof c->err, "threads per threadgroup %ux%ux%u", tx, ty, tz); return -1; }
    if (unbound(c, c->comp->f, IM_STAGE_KERNEL)) return -1;
    uint32_t nx = gx, ny = gy, nz = gz, grid[3] = {gx * tx, gy * ty, gz * tz};
    if (threads) {
        nx = (gx + tx - 1) / tx; ny = (gy + ty - 1) / ty; nz = (gz + tz - 1) / tz; grid[0] = gx; grid[1] = gy; grid[2] = gz;
        const LibFn *fn = c->comp->f->fn;
        if ((gx % tx || gy % ty || gz % tz) && (fn->barrier || fn->compute_derivatives)) {
            snprintf(c->err, sizeof c->err, "dispatchThreads with a partial threadgroup for %s, which uses %s, is not supported",
                     fn->name, fn->barrier ? "barriers" : "compute derivatives");
            return -1;
        }
    }
    VkPipeline p = compute_variant(c, c->comp, tx, ty, tz); if (!p) return -1;
    uint64_t t = upload_stage_table(c, IM_STAGE_KERNEL, c->comp->f);
    vkCmdBindPipeline(c->cb, VK_PIPELINE_BIND_POINT_COMPUTE, p);
    vkCmdBindDescriptorSets(c->cb, VK_PIPELINE_BIND_POINT_COMPUTE, c->d->layout, 0, 1, &c->d->set, 0, NULL);
    push(c, t, 0, 0, grid[0], grid[1], grid[2]);
    vkCmdDispatch(c->cb, nx, ny, nz);
    full_barrier(c->cb);
    return 0;
}

/* 10.INIX-719: Metal converts a clear colour the way it converts a shader's output: to float, then saturate(x) * 255 exactly, rounded half up, for 8-bit unorm, round to nearest for half
   (fx719: fx_fcidx1, fx_read1, fx_msaa4_h on Xcode 27). RADV clears 0.1 to 25 and 0.3 to half 0x34cc; the runtime gives the clear in the attachment's own values. */
static float clear_value(VkFormat f, double x) {
    float v = (float)x;
    if (f == VK_FORMAT_R8G8B8A8_UNORM || f == VK_FORMAT_B8G8R8A8_UNORM || f == VK_FORMAT_R8_UNORM || f == VK_FORMAT_R8G8_UNORM)
        return (float)(int)((double)(v > 1.0f ? 1.0f : v > 0.0f ? v : 0.0f) * 255.0 + 0.5) / 255.0f;   /* the exact product: 0.7f clears to 178, 0.3f to 77; NaN to 0 */
    if (f == VK_FORMAT_R16G16B16A16_SFLOAT || f == VK_FORMAT_R16_SFLOAT || f == VK_FORMAT_R16G16_SFLOAT) return (float)(_Float16)v;
    return v;
}

int im_cmd_render_begin(IMCmd *c, IMTexture *target, int load_action, int store_action, const double clear[4]) {
    return im_cmd_render_begin_depth(c, target, load_action, store_action, clear, NULL, 0, 0, 1.0);
}
void im_cmd_set_depth_state(IMCmd *c, int compare, int write) { c->depth_cmp = compare; c->depth_write = write; }
void im_cmd_set_blend_color(IMCmd *c, float r, float g, float b, float a) { const float k[4] = {r, g, b, a}; memcpy(c->blend_k, k, sizeof k); vkCmdSetBlendConstants(c->cb, k); }

/* 10.INIX-714: colour attachment INDEX (1-7) of the next pass, as a render pass descriptor's colorAttachments[INDEX]; NULL takes it away. The pass ends with them. */
void im_cmd_render_set_color(IMCmd *c, int index, IMTexture *t, int load_action, int store_action, const double clear[4]) {
    if (index < 1 || index > 7) return;
    c->mrt[index] = t; c->mrt_load[index] = load_action; c->mrt_store[index] = store_action;
    for (int i = 0; i < 4; i++) c->mrt_clear[index][i] = clear ? clear[i] : 0;
}

/* 10.INIX-717: the resolve texture of multisample colour attachment INDEX (0-7) of the next pass (MTLStoreActionMultisampleResolve and StoreAndMultisampleResolve) */
void im_cmd_render_set_resolve(IMCmd *c, int index, IMTexture *t) { if (index >= 0 && index < 8) c->resolve[index] = t; }
/* 10.INIX-719: Metal's depth resolve filters (MTLMultisampleDepthResolveFilter: 0 sample 0, 1 min, 2 max) are Vulkan's resolve modes of the same names */
int im_cmd_render_set_depth_resolve(IMCmd *c, IMTexture *t, int filter) {
    int mode = filter == 1 ? VK_RESOLVE_MODE_MIN_BIT : filter == 2 ? VK_RESOLVE_MODE_MAX_BIT : VK_RESOLVE_MODE_SAMPLE_ZERO_BIT;
    if (t && !(c->d->depth_resolve & mode)) { snprintf(c->err, sizeof c->err, "depth resolve filter %d is not supported by this Vulkan device", filter); return -1; }
    c->dresolve = t; c->dresolve_mode = mode; return 0;
}

/* mo-4zvmmv: the stencil attachment of the next pass, and the stencil half of the depth-stencil state. Metal's compare functions and stencil operations have Vulkan's numbers. */
void im_cmd_render_set_stencil(IMCmd *c, IMTexture *t, int load_action, int store_action, uint32_t clear) {
    if (c->in_pass) { im_cmd_fail(c, "cannot change stencil attachment inside a render pass"); return; }
    c->stencil = t; c->stencil_load = load_action; c->stencil_store = store_action; c->stencil_clear = clear;
}
void im_cmd_set_stencil_state(IMCmd *c, const IMStencil *front, const IMStencil *back) {
    c->stencil_test = front && back;
    if (c->stencil_test) { c->stencil_face[0] = *front; c->stencil_face[1] = *back; }
}
void im_cmd_set_stencil_reference(IMCmd *c, uint32_t front, uint32_t back) { c->stencil_ref[0] = front; c->stencil_ref[1] = back; }
/* Metal's cull modes have Vulkan's numbers: 0 none, 1 front, 2 back */
void im_cmd_set_cull(IMCmd *c, int mode, int winding) { c->cull = mode & 3; c->winding = winding; }

/* mo-4zvmmv: the visibility result buffer of the next pass, and the mode and offset of the draws that follow in it */
void im_cmd_render_set_visibility(IMCmd *c, IMBuffer *b) {
    if (c->in_pass) { im_cmd_fail(c, "cannot change visibility result buffer inside a render pass"); return; }
    c->vis = b;
}
static void visibility_begin(IMCmd *c);
static void visibility_end(IMCmd *c);
void im_cmd_set_visibility(IMCmd *c, int mode, uint64_t offset) {
    if (c->err[0] || !c->in_pass) return;
    visibility_end(c);
    c->vis_mode = 0;
    if (!mode) return;
    if (!c->d->visibility || (mode == 2 && !c->d->visibility_count)) { im_cmd_fail(c, "this Vulkan device has no occlusion queries of the kind that visibility results need"); return; }
    if (!c->vis || offset & 7 || c->vis->len < 8 || offset > c->vis->len - 8) { im_cmd_fail(c, "visibility result outside the pass's visibility result buffer"); return; }
    c->vis_mode = mode; c->vis_offset = offset;
    visibility_begin(c);
}

/* the stencil of FROM into TO, which has the same format, size and sample count */
static void copy_stencil(IMCmd *c, const IMTexture *from, const IMTexture *to) {
    uint32_t layers = c->rate_count > 1 ? c->rate_count : c->pass_layers > 1 ? c->pass_layers : 1;
    VkImageCopy r = {{VK_IMAGE_ASPECT_STENCIL_BIT, (uint32_t)from->base_level, (uint32_t)from->base_slice, layers}, {0, 0, 0},
                     {VK_IMAGE_ASPECT_STENCIL_BIT, (uint32_t)to->base_level, (uint32_t)to->base_slice, layers}, {0, 0, 0}, {(uint32_t)from->w, (uint32_t)from->h, 1}};
    full_barrier(c->cb);
    vkCmdCopyImage(c->cb, from->img, VK_IMAGE_LAYOUT_GENERAL, to->img, VK_IMAGE_LAYOUT_GENERAL, 1, &r);
    full_barrier(c->cb);
}
/* whether the pass keeps the stencil of its stencil texture in the image of its depth texture */
static int separate_stencil(const IMCmd *c, const IMTexture *depth) { return c->stencil && depth && c->stencil->img != depth->img; }
static int stencil_attachment(IMCmd *c, const IMTexture *depth) {
    const IMTexture *s = c->stencil;
    if (!s) return 0;
    if (image_aspects(s->mtl_fmt) == s->aspect) { snprintf(c->err, sizeof c->err, "stencil attachment in pixel format %d", s->mtl_fmt); return -1; }
    uint32_t layers = c->rate_count > 1 ? c->rate_count : c->pass_layers > 1 ? c->pass_layers : 1;
    if (layers > 1) {
        if (s->slices < 0 || (uint32_t)s->slices < layers) {
            im_cmd_fail(c, "layered render pass stencil attachment lacks required layers");
            return -1;
        }
        if (s->levels != 1) {
            im_cmd_fail(c, "layered render pass stencil attachment requires a single-level view");
            return -1;
        }
        if (separate_stencil(c, depth) && (depth->slices < 0 || (uint32_t)depth->slices < layers)) {
            im_cmd_fail(c, "layered render pass depth attachment lacks required layers");
            return -1;
        }
    }
    if (separate_stencil(c, depth) && (depth->fmt != s->fmt || depth->w != s->w || depth->h != s->h || depth->samples != s->samples)) {
        snprintf(c->err, sizeof c->err, "stencil attachment of %dx%d with %d samples and depth attachment of %dx%d with %d samples in pixel format %d", s->w, s->h, s->samples,
                 depth->w, depth->h, depth->samples, depth->mtl_fmt);
        return -1;
    }
    return 0;
}

static int int_format(VkFormat f) {
    switch (f) {
    case VK_FORMAT_R8_UINT: case VK_FORMAT_R8_SINT: case VK_FORMAT_R8G8_UINT: case VK_FORMAT_R8G8_SINT: case VK_FORMAT_R8G8B8A8_UINT: case VK_FORMAT_R8G8B8A8_SINT:
    case VK_FORMAT_R16_UINT: case VK_FORMAT_R16_SINT: case VK_FORMAT_R16G16_UINT: case VK_FORMAT_R16G16_SINT: case VK_FORMAT_R16G16B16A16_UINT: case VK_FORMAT_R16G16B16A16_SINT:
    case VK_FORMAT_R32_UINT: case VK_FORMAT_R32_SINT: case VK_FORMAT_R32G32_UINT: case VK_FORMAT_R32G32_SINT: case VK_FORMAT_R32G32B32A32_UINT: case VK_FORMAT_R32G32B32A32_SINT:
    case VK_FORMAT_A2B10G10R10_UINT_PACK32: return 1;
    default: return 0;
    }
}

/* the samples per pixel of the current pass: those of its first attachment */
static int pass_samples(IMCmd *c) {
    if (!c->in_pass) return 1;
    if (c->target) return c->target->samples > 1 ? c->target->samples : 1;
    for (int i = 1; i < 8; i++) if (c->mrt[i]) return c->mrt[i]->samples > 1 ? c->mrt[i]->samples : 1;
    return c->pass_depth && c->pass_depth->samples > 1 ? c->pass_depth->samples : 1;
}

int im_cmd_render_set_layers(IMCmd *c, uint32_t layers) {
    if (c->err[0]) return -1;
    if (c->in_pass || !layers) {
        im_cmd_fail(c, "invalid render-pass layer count");
        return -1;
    }
    c->pass_layers = layers;
    return 0;
}

int im_cmd_render_set_tile_size(IMCmd *c, uint32_t width, uint32_t height,
                                uint32_t render_width, uint32_t render_height) {
    if (c->err[0]) return -1;
    if (c->in_pass || !width || !height || width > UINT16_MAX || height > UINT16_MAX) {
        im_cmd_fail(c, "invalid render-pass tile dimensions");
        return -1;
    }
    c->tile_width = width;
    c->tile_height = height;
    c->tile_render_width = render_width;
    c->tile_render_height = render_height;
    return 0;
}

int im_cmd_render_set_tile_tgmem_length(IMCmd *c, uint32_t length) {
    if (c->err[0]) return -1;
    if (c->in_pass || (length & 15u) || length > c->d->max_compute_shared_memory) {
        im_cmd_fail(c, "invalid render-pass tile threadgroup memory length");
        return -1;
    }
    c->tile_pass_tgmem_len = length;
    return 0;
}

static IMBuffer *alloc_tile_tgmem_buf(IMCmd *c, size_t bytes) {
    IMBuffer *buf = im_buffer_create(c->d, bytes, NULL);
    if (!buf) {
        im_cmd_fail(c, "cannot allocate tile threadgroup memory buffer");
        return NULL;
    }
    TileTgmemBuf *node = malloc(sizeof *node);
    if (!node) {
        im_buffer_release(buf);
        im_cmd_fail(c, "cannot retain tile threadgroup memory buffer");
        return NULL;
    }
    node->buf = buf;
    node->next = c->tile_tgmem_allocations;
    c->tile_tgmem_allocations = node;
    return buf;
}

static uint32_t pass_layer_count(const IMCmd *c) {
    if (c->rate_count > 1) return c->rate_count;
    return c->pass_layers > 1 ? c->pass_layers : 1;
}

static int tile_attachments(IMCmd *c, IMTexture *target, IMTexture *depth) {
    if (!target) {
        im_cmd_fail(c, "tile render pass requires colour attachment 0");
        return -1;
    }
    int samples = target->samples > 1 ? target->samples : 1;
    if (samples > 1 && (!c->d->sample_rate_shading || !c->d->shader_resolve)) {
        im_cmd_fail(c, "multisample tile render pass requires sampleRateShading and descriptor indexing");
        return -1;
    }
    uint32_t layers = pass_layer_count(c);
    int valid_type;
    if (samples > 1) {
        valid_type = layers > 1 ? (target->type == 8 && target->slices >= (int)layers)
                                : (target->type == 4 || (target->type == 8 && target->slices >= 1));
    } else {
        valid_type = layers > 1 ? (target->type == 3 && target->slices >= (int)layers)
                                : (target->type == 2);
    }
    if (!valid_type || !(target->usage & 4) || !tile_colour_supported(c->d, target->fmt)) {
        im_cmd_fail(c, layers > 1
            ? "layered tile render pass requires a 2D array RGBA16Float or BGRA8 render target at colour attachment 0"
            : "tile render pass requires a 2D RGBA16Float or BGRA8 render target at colour attachment 0");
        return -1;
    }
    uint32_t w = c->rate_count ? c->rate_extent.width : (uint32_t)target->w;
    uint32_t h = c->rate_count ? c->rate_extent.height : (uint32_t)target->h;
    if ((c->tile_render_width && c->tile_render_width != w) ||
        (c->tile_render_height && c->tile_render_height != h)) {
        im_cmd_fail(c, c->rate_count ? "tile render pass dimensions differ from the physical render area"
                                     : "tile render pass dimensions differ from colour attachment 0");
        return -1;
    }
    for (int i = 1; i <= 8; i++) {
        IMTexture *t = i == 8 ? depth : c->mrt[i];
        if (!t) continue;
        int ts = t->samples > 1 ? t->samples : 1;
        if (ts != samples) {
            im_cmd_fail(c, "tile render pass attachment sample counts differ");
            return -1;
        }
        if (t->w != target->w || t->h != target->h) {
            im_cmd_fail(c, "tile render pass attachment dimensions differ");
            return -1;
        }
        if (layers > 1 && t->slices < (int)layers) {
            im_cmd_fail(c, "layered tile render pass attachment lacks required layers");
            return -1;
        }
    }
    return 0;
}

static VkPipeline *shader_resolve_pipeline(IMCmd *c, const IMTexture *src, const IMTexture *dst) {
    IMDevice *d = c->d;
    if (!d->shader_resolve || src->type != 4 || dst->type != 2 || dst->levels != 1 || !dst->storage)
        return NULL;
    if (src->fmt == VK_FORMAT_R16G16B16A16_SFLOAT)
        return &d->rgba16f_resolve_pipeline;
    if (src->fmt == VK_FORMAT_R8G8B8A8_UNORM && (c->rate_count || (src->w == dst->w && src->h == dst->h)))
        return &d->rgba8_resolve_pipeline;
    return NULL;
}

enum { RESOLVE_GROUP = 8 };

static int prepare_shader_resolve(IMCmd *c, VkPipeline *pipeline, VkFormat format) {
    if (*pipeline) return 0;
    IMDevice *d = c->d;
    const char *mode = format == VK_FORMAT_R16G16B16A16_SFLOAT ? "--resolve-rgba16f" : "--resolve-rgba8";
    IMLibrary *l = translate_library(d, NULL, 0, mode, c->err, sizeof c->err);
    if (!l) return -1;
    VkShaderModule shader = VK_NULL_HANDLE;
    if (l->n == 1 && l->fns[0].supported)
        shader = module(d, l->fns[0].spv, l->fns[0].nwords, c->err, sizeof c->err);
    destroy_library(l);
    if (!shader) {
        im_cmd_fail(c, "could not load the colour resolve shader");
        return -1;
    }

    Spec s = {0};
    spec_add(&s, SPEC_WG, RESOLVE_GROUP);
    spec_add(&s, SPEC_WG + 1, RESOLVE_GROUP);
    spec_add(&s, SPEC_WG + 2, 1);
    VkComputePipelineCreateInfo ci = {VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    ci.stage = (VkPipelineShaderStageCreateInfo){VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
        NULL, 0, VK_SHADER_STAGE_COMPUTE_BIT, shader, "main", spec_info(&s)};
    ci.layout = d->layout;
    VkPipeline created = VK_NULL_HANDLE;
    VkResult result = vkCreateComputePipelines(d->dev, VK_NULL_HANDLE, 1, &ci, NULL, &created);
    spec_free(&s);
    vkDestroyShaderModule(d->dev, shader, NULL);
    if (result != VK_SUCCESS) {
        vkDestroyPipeline(d->dev, created, NULL);
        snprintf(c->err, sizeof c->err, "could not create the colour resolve pipeline: %d", result);
        return -1;
    }
    *pipeline = created;
    return 0;
}

static void dispatch_shader_resolve(IMCmd *c, IMTexture *src, IMTexture *dst, VkPipeline pipeline) {
    uint64_t table[TABLE_SLOTS] = {
        [SLOT_TEX] = im_texture_handle(src),
        [SLOT_TEX + 1] = im_texture_handle(dst),
    };
    uint64_t address = upload(c, table, sizeof table);
    uint32_t w = c->render_extent.width, h = c->render_extent.height;
    vkCmdBindPipeline(c->cb, VK_PIPELINE_BIND_POINT_COMPUTE, pipeline);
    vkCmdBindDescriptorSets(c->cb, VK_PIPELINE_BIND_POINT_COMPUTE, c->d->layout, 0, 1, &c->d->set, 0, NULL);
    push(c, address, 0, 0, w, h, 1);
    vkCmdDispatch(c->cb, (w + RESOLVE_GROUP - 1) / RESOLVE_GROUP, (h + RESOLVE_GROUP - 1) / RESOLVE_GROUP, 1);
    full_barrier(c->cb);
}

static void clear_rate_map(IMCmd *c) {
    for (uint32_t layer = 0; layer < c->rate_count; layer++)
        for (int axis = 0; axis < 2; axis++)
            free(c->rate[layer].axis[axis].regions);
    memset(c->rate, 0, sizeof c->rate);
    c->rate_count = c->rate_layer = 0;
    c->rate_extent = (VkExtent2D){0};
}

static uint32_t first_pixel(float edge) {
    /* ceil(edge - 0.5) for the map's non-negative multiples of 1/16. */
    return (uint32_t)(edge + 7.0f / 16);
}

static int compile_rate_axis(RateAxis *axis, const char *data, uint32_t extent) {
    axis->regions = malloc(extent * sizeof *axis->regions);
    if (!axis->regions) return -1;
    axis->screen = extent;
    float left, right, scale = 0;
    memcpy(&left, data, sizeof left);
    if (left != 0) return -1;
    uint32_t start = 0;
    for (uint32_t i = 1; i <= extent; i++, left = right) {
        memcpy(&right, data + i * sizeof right, sizeof right);
        float step = right - left;
        if (!(step >= 1.0f / 16 && step <= 1) || right * 16 != (uint32_t)(right * 16)) return -1;
        if (i == 1 || step != scale) {
            uint32_t end = first_pixel(left);
            if (left != (uint32_t)left) axis->subpixel_boundary = 1;
            if (i > 1 && end != axis->regions[axis->count].first) {
                axis->regions[axis->count++].end = end;
            }
            start = i - 1;
            scale = step;
            axis->regions[axis->count] = (RateRegion){end, 0, scale, left - scale * start};
        }
    }
    uint32_t end = first_pixel(left);
    if (end != axis->regions[axis->count].first) axis->regions[axis->count++].end = end;
    axis->physical = (uint32_t)(left + 15.0f / 16);
    return 0;
}

static int set_rate_map(IMCmd *c, const void *data, size_t length, uint32_t layer, uint32_t count) {
    if (c->err[0]) return -1;
    if (c->in_pass) {
        im_cmd_fail(c, "rate map must be set before a render pass");
        return -1;
    }
    clear_rate_map(c);
    if (!data && !length) return 0;
    IMRateMap header;
    if (!data || length < sizeof header) goto invalid;
    memcpy(&header, data, sizeof header);
    if (header.magic != RATE_MAP_MAGIC || !header.layers || header.layers > IM_RATE_MAP_MAX_LAYERS ||
        layer >= header.layers || !count || count > header.layers - layer || !header.width || header.width > IM_RATE_MAP_MAX_EXTENT ||
        !header.height || header.height > IM_RATE_MAP_MAX_EXTENT ||
        length != rate_map_parameter_size(&header)) goto invalid;
    c->rate_count = count;
    for (uint32_t i = 0; i < count; i++) {
        const char *edges = (const char *)data + sizeof header + (layer + i) * rate_map_stride(&header) * sizeof(float);
        RateAxis *axis = c->rate[i].axis;
        if (compile_rate_axis(&axis[0], edges, header.width) ||
            compile_rate_axis(&axis[1], edges + (header.width + 1) * sizeof(float), header.height)) goto invalid;
        if (axis[0].physical > c->rate_extent.width) c->rate_extent.width = axis[0].physical;
        if (axis[1].physical > c->rate_extent.height) c->rate_extent.height = axis[1].physical;
    }
    return 0;
invalid:
    clear_rate_map(c);
    im_cmd_fail(c, "invalid render-pass rate map or layer");
    return -1;
}

int im_cmd_render_set_rate_map_data(IMCmd *c, const void *data, size_t length, uint32_t layer) {
    return set_rate_map(c, data, length, layer, 1);
}

int im_cmd_render_set_rate_map(IMCmd *c, const IMRateMap *map, uint32_t layer) {
    return im_cmd_render_set_rate_map_data(c, map, map ? rate_map_parameter_size(map) : 0, layer);
}

int im_cmd_render_set_rate_map_layers_data(IMCmd *c, const void *data, size_t length, uint32_t count) {
    return set_rate_map(c, data, length, 0, count);
}

int im_cmd_render_set_rate_map_layers(IMCmd *c, const IMRateMap *map, uint32_t count) {
    return im_cmd_render_set_rate_map_layers_data(c, map, map ? rate_map_parameter_size(map) : 0, count);
}

static VkExtent2D rate_layer_extent(IMCmd *c, uint32_t layer) {
    return (VkExtent2D){c->rate[layer].axis[0].physical, c->rate[layer].axis[1].physical};
}

static int rate_attachment(IMCmd *c, IMTexture *texture, int samples, VkImageAspectFlags aspect) {
    if (!texture) return 0;
    if (texture->d != c->d || !(texture->usage & 4) || texture->aspect != aspect ||
        texture->type == 7 || texture->samples != samples ||
        (c->rate_count > 1 && texture->slices < (int)c->rate_count)) {
        im_cmd_fail(c, "invalid render-pass rate-map attachment, layer count or sample count");
        return -1;
    }
    if (texture->w < (int)c->rate_extent.width || texture->h < (int)c->rate_extent.height) {
        im_cmd_fail(c, "rate-map pass attachments must fit the physical size");
        return -1;
    }
    return 0;
}

static int rate_view(IMCmd *c, IMTexture *texture, uint32_t layer, IMTexture **out) {
    if (!texture) return 0;
    RateView *entry = malloc(sizeof *entry);
    if (!entry) {
        im_cmd_fail(c, "cannot allocate rate-map attachment view");
        return -1;
    }
    int type = texture->samples > 1 ? 4 : 2;
    entry->texture = im_texture_view(texture, texture->mtl_fmt, type, 0, 1, (int)layer, 1, c->err, sizeof c->err);
    if (!entry->texture) { free(entry); return -1; }
    entry->next = c->rate_views;
    c->rate_views = entry;
    *out = entry->texture;
    return 0;
}

static void select_rate_layer(IMCmd *c, uint32_t layer) {
    RateLayer *rate = &c->rate[layer];
    c->rate_layer = layer;
    c->target = rate->color[0];
    c->pass_depth = rate->depth;
    c->dresolve = rate->depth_resolve;
    memcpy(c->mrt, rate->color, sizeof c->mrt);
    memcpy(c->resolve, rate->resolve, sizeof c->resolve);
}

static int layered_attachment(IMCmd *c, const IMTexture *t, uint32_t layers, const char *layers_err, const char *levels_err) {
    if (!t) return 0;
    if (t->slices < 0 || (uint32_t)t->slices < layers) {
        im_cmd_fail(c, layers_err);
        return -1;
    }
    if (t->levels != 1) {
        im_cmd_fail(c, levels_err);
        return -1;
    }
    return 0;
}

/* mo-4zvmmv: a pass's visibility results are Vulkan occlusion queries. A query lives inside one rendering, so a pass that the runtime splits has several for one offset. */
static void visibility_begin(IMCmd *c) {
    if (!c->vis_mode || c->err[0]) return;
    uint32_t i = c->nvis, at = i % VIS_POOL;
    if (i / VIS_POOL == c->nvis_pool) {
        VkQueryPoolCreateInfo qi = {VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO, NULL, 0, VK_QUERY_TYPE_OCCLUSION, VIS_POOL, 0};
        VkQueryPool pool, *pools = realloc(c->vis_pool, (c->nvis_pool + 1) * sizeof *pools);
        if (pools) c->vis_pool = pools;
        if (!pools || vkCreateQueryPool(c->d->dev, &qi, NULL, &pool) != VK_SUCCESS) { im_cmd_fail(c, "out of memory for visibility results"); return; }
        vkResetQueryPool(c->d->dev, pool, 0, VIS_POOL);
        c->vis_pool[c->nvis_pool++] = pool;
    }
    if (!at) {
        struct VisQuery *q = realloc(c->vis_query, (i + VIS_POOL) * sizeof *q);
        if (!q) { im_cmd_fail(c, "out of memory for visibility results"); return; }
        c->vis_query = q;
    }
    c->vis_query[c->nvis++] = (struct VisQuery){c->vis_offset, c->vis_mode};
    vkCmdBeginQuery(c->cb, c->vis_pool[i / VIS_POOL], at, c->vis_mode == 2 ? VK_QUERY_CONTROL_PRECISE_BIT : 0);
    c->vis_open = 1;
}
static void visibility_end(IMCmd *c) {
    if (c->vis_open) vkCmdEndQuery(c->cb, c->vis_pool[(c->nvis - 1) / VIS_POOL], (c->nvis - 1) % VIS_POOL);
    c->vis_open = 0;
}
static void visibility_release(IMCmd *c) {
    for (uint32_t i = 0; i < c->nvis_pool && c->d->status != IM_DEVICE_TIMED_OUT; i++) vkDestroyQueryPool(c->d->dev, c->vis_pool[i], NULL);
    free(c->vis_pool); free(c->vis_query); c->vis_pool = NULL; c->vis_query = NULL; c->nvis = c->nvis_pool = 0;
}

static int begin_rendering(IMCmd *c, IMTexture *target, int load_action, int store_action, const double clear[4], IMTexture *depth, int depth_load, int depth_store, double clear_depth) {
    IMTexture *ext = target;
    for (int i = 1; i < 8 && !ext; i++) ext = c->mrt[i];
    VkExtent2D extent = c->rate_count ? rate_layer_extent(c, c->rate_layer) : (VkExtent2D){(uint32_t)ext->w, (uint32_t)ext->h};
    for (int i = 0; i < 8; i++) {
        IMTexture *dst = c->resolve[i];
        if (!dst) continue;
        IMTexture *src = i ? c->mrt[i] : target;
        if (!src || src->samples <= 1 || dst->samples != 1 || src->fmt != dst->fmt ||
            src->w < (int)extent.width || src->h < (int)extent.height ||
            dst->w < (int)extent.width || dst->h < (int)extent.height) {
            snprintf(c->err, sizeof c->err, "invalid colour resolve attachment %d", i);
            return -1;
        }
        VkPipeline *pipeline = shader_resolve_pipeline(c, src, dst);
        if (pipeline && prepare_shader_resolve(c, pipeline, src->fmt)) return -1;
    }
    if (c->rate_count <= 1 && c->pass_layers > 1) {
        if (layered_attachment(c, target, c->pass_layers,
                "layered render pass attachment lacks required layers",
                "layered render pass attachment requires a single-level view") ||
            layered_attachment(c, depth, c->pass_layers,
                "layered render pass depth attachment lacks required layers",
                "layered render pass depth attachment requires a single-level view") ||
            layered_attachment(c, c->dresolve, c->pass_layers,
                "layered render pass depth resolve attachment lacks required layers",
                "layered render pass depth resolve attachment requires a single-level view")) {
            return -1;
        }
        for (int i = 0; i < 8; i++) {
            if ((i && layered_attachment(c, c->mrt[i], c->pass_layers,
                    "layered render pass attachment lacks required layers",
                    "layered render pass attachment requires a single-level view")) ||
                layered_attachment(c, c->resolve[i], c->pass_layers,
                    "layered render pass resolve attachment lacks required layers",
                    "layered render pass resolve attachment requires a single-level view")) {
                return -1;
            }
        }
    }
    c->target = target; c->in_pass = 1; c->sb_last = load_action == 2 ? 0 : -1; c->pass_depth = depth; c->pass_store = store_action; c->pass_depth_store = depth_store; memset(c->blend_k, 0, sizeof c->blend_k);
    /* Tile dispatch splits Vulkan rendering. Keep attachment contents across every split. */
    uint32_t layers = c->rate_count > 1 ? 1 : pass_layer_count(c);
    VkRenderingAttachmentInfo cas[8]; int ncol = 1;
    for (int i = 0; i < 8; i++) {
        IMTexture *t = i ? c->mrt[i] : target; int ld = i ? c->mrt_load[i] : load_action, stv = i ? c->mrt_store[i] : store_action;
        VkRenderingAttachmentInfo ca = {VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO};
        if (t) {
            if (i) ncol = i + 1;
            ca.imageView = attachment_view(t, layers); ca.imageLayout = VK_IMAGE_LAYOUT_GENERAL;
            ca.loadOp = ld == 2 ? VK_ATTACHMENT_LOAD_OP_CLEAR : ld == 1 ? VK_ATTACHMENT_LOAD_OP_LOAD : VK_ATTACHMENT_LOAD_OP_DONT_CARE;
            ca.storeOp = stv == 0 && !c->tile_width && c->rate_count <= 1 ? VK_ATTACHMENT_STORE_OP_DONT_CARE : VK_ATTACHMENT_STORE_OP_STORE;
            const double *colour = i ? c->mrt_clear[i] : clear;
            if (t->mtl_fmt == 1) {
                ca.clearValue.color.float32[0] = clear_value(t->fmt, colour[3]);
            } else if (t->fmt == VK_FORMAT_R16_UINT) {
                double red = colour[0];
                ca.clearValue.color.uint32[0] = red > 65535.0 ? 65535 : red > 0.0 ? (uint32_t)red : 0;
            } else {
                for (int k = 0; k < 4; k++) ca.clearValue.color.float32[k] = clear_value(t->fmt, colour[k]);
            }
            IMTexture *dst = c->resolve[i];
            if (dst) {
                if (!shader_resolve_pipeline(c, t, dst)) {
                    ca.resolveMode = int_format(t->fmt) ? VK_RESOLVE_MODE_SAMPLE_ZERO_BIT : VK_RESOLVE_MODE_AVERAGE_BIT;
                    ca.resolveImageView = attachment_view(dst, layers);
                    ca.resolveImageLayout = VK_IMAGE_LAYOUT_GENERAL;
                }
                ca.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
            }
        }
        cas[i] = ca;
        if (i) c->mrt_load[i] = 1;   /* a resumed pass loads them */
    }
    VkRenderingInfo ri = {VK_STRUCTURE_TYPE_RENDERING_INFO}; ri.renderArea.extent = extent; ri.layerCount = layers;
    ri.colorAttachmentCount = (uint32_t)ncol; ri.pColorAttachments = cas;
    VkRenderingAttachmentInfo da = {VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO};
    if (depth) {
        da.imageView = attachment_view(depth, layers); da.imageLayout = VK_IMAGE_LAYOUT_GENERAL;
        da.loadOp = depth_load == 2 ? VK_ATTACHMENT_LOAD_OP_CLEAR : depth_load == 1 ? VK_ATTACHMENT_LOAD_OP_LOAD : VK_ATTACHMENT_LOAD_OP_DONT_CARE;
        da.storeOp = depth_store == 0 && !c->tile_width && c->rate_count <= 1 ? VK_ATTACHMENT_STORE_OP_DONT_CARE : VK_ATTACHMENT_STORE_OP_STORE;
        da.clearValue.depthStencil.depth = (float)clear_depth; ri.pDepthAttachment = &da;
        if (c->dresolve && depth->samples > 1 && !c->stencil) {   /* 10.INIX-719; with a stencil attachment: resolve_depth */
            da.resolveMode = (VkResolveModeFlagBits)c->dresolve_mode; da.resolveImageView = attachment_view(c->dresolve, layers);
            da.resolveImageLayout = VK_IMAGE_LAYOUT_GENERAL; da.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
        }
    }
    VkRenderingAttachmentInfo sa = {VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO};
    if (c->stencil) {   /* the depth attachment's own view when there is one: Vulkan wants the same view for both */
        sa.imageView = depth ? da.imageView : attachment_view(c->stencil, layers); sa.imageLayout = VK_IMAGE_LAYOUT_GENERAL;
        sa.loadOp = c->stencil_load == 2 ? VK_ATTACHMENT_LOAD_OP_CLEAR : c->stencil_load == 1 ? VK_ATTACHMENT_LOAD_OP_LOAD : VK_ATTACHMENT_LOAD_OP_DONT_CARE;
        sa.storeOp = VK_ATTACHMENT_STORE_OP_STORE; sa.clearValue.depthStencil.stencil = c->stencil_clear; ri.pStencilAttachment = &sa;
        c->stencil_load = 1;   /* a resumed pass loads it */
    }
    vkCmdBeginRendering(c->cb, &ri);
    const float zero[4] = {0, 0, 0, 0}; vkCmdSetBlendConstants(c->cb, zero);
    c->render_extent = extent;
    /* A render split preserves the Metal encoder's viewport and scissor. */
    if (!c->scissor_set) c->scissor = (VkRect2D){.extent = c->rate_count ? c->rate_extent : extent};
    if (!c->viewport_set) {
        float w = c->rate_count ? c->rate[0].axis[0].screen : extent.width;
        float h = c->rate_count ? c->rate[0].axis[1].screen : extent.height;
        c->viewport = (VkViewport){0, h, w, -h, 0, 1};
    }
    if (!c->rate_count) {
        vkCmdSetViewport(c->cb, 0, 1, &c->viewport);
        vkCmdSetScissor(c->cb, 0, 1, &c->scissor);
    }
    visibility_begin(c);
    return 0;
}

static void end_rendering(IMCmd *c) {
    visibility_end(c);
    vkCmdEndRendering(c->cb);
    c->in_pass = 0;
    full_barrier(c->cb);
}

int im_cmd_render_begin_depth(IMCmd *c, IMTexture *target, int load_action, int store_action, const double clear[4], IMTexture *depth, int depth_load, int depth_store, double clear_depth) {
    if (c->err[0]) return -1;
    IMTexture *ext = target;
    for (int i = 1; i < 8 && !ext; i++) ext = c->mrt[i];
    if (c->tile_width && tile_attachments(c, target, depth)) return -1;
    if (!ext) { im_cmd_fail(c, "render pass without a colour attachment"); return -1; }
    if (stencil_attachment(c, depth)) return -1;
    if (separate_stencil(c, depth) && c->stencil_load == 1) copy_stencil(c, c->stencil, depth);
    c->stencil_home = depth;
    if (c->rate_count) {
        if (c->pass_layers > 1 && c->pass_layers != c->rate_count) {
            im_cmd_fail(c, "render-pass layer count differs from rate-map layer count");
            return -1;
        }
        for (uint32_t layer = 0; layer < c->rate_count && ext->samples > 1; layer++) {
            RateAxis *axis = c->rate[layer].axis;
            if (axis[0].subpixel_boundary || axis[1].subpixel_boundary) {
                im_cmd_fail(c, "MSAA rate-map regions must meet at physical pixel boundaries");
                return -1;
            }
        }
        if (rate_attachment(c, depth, ext->samples, VK_IMAGE_ASPECT_DEPTH_BIT) ||
            rate_attachment(c, c->dresolve, 1, VK_IMAGE_ASPECT_DEPTH_BIT)) return -1;
        if (c->dresolve && (!depth || depth->samples <= 1 || depth->fmt != c->dresolve->fmt)) {
            im_cmd_fail(c, "invalid rate-map depth resolve attachment");
            return -1;
        }
        for (int i = 0; i < 8; i++) {
            IMTexture *t = i ? c->mrt[i] : target;
            IMTexture *dst = c->resolve[i];
            if (rate_attachment(c, t, ext->samples, VK_IMAGE_ASPECT_COLOR_BIT) ||
                rate_attachment(c, dst, 1, VK_IMAGE_ASPECT_COLOR_BIT)) return -1;
            int store = i ? c->mrt_store[i] : store_action;
            if (t && (store == 2 || store == 3) && !dst) {
                im_cmd_fail(c, "missing rate-map colour resolve attachment");
                return -1;
            }
        }
        if (depth && (depth_store == 2 || depth_store == 3) && !c->dresolve) {
            im_cmd_fail(c, "missing rate-map depth resolve attachment");
            return -1;
        }
    }
    if (c->rate_count == 1) {
        for (int i = 0; i < 8; i++) {
            IMTexture *dst = c->resolve[i];
            if (!dst || !dst->storage ||
                (dst->fmt != VK_FORMAT_R8G8B8A8_UNORM && dst->fmt != VK_FORMAT_R16G16B16A16_SFLOAT)) continue;
            if ((dst->type == 3 || (dst->type == 2 && dst->levels > 1)) &&
                rate_view(c, dst, 0, &dst)) return -1;
            c->resolve[i] = dst;
            IMTexture **src = i ? &c->mrt[i] : &target;
            if (c->d->shader_resolve && dst->type == 2 && *src && (*src)->type == 8 &&
                (*src)->fmt == dst->fmt && rate_view(c, *src, 0, src)) return -1;
        }
    }
    if (c->rate_count <= 1)
        return begin_rendering(c, target, load_action, store_action, clear, depth, depth_load, depth_store, clear_depth);

    for (uint32_t layer = 0; layer < c->rate_count; layer++) {
        RateLayer *rate = &c->rate[layer];
        for (int i = 0; i < 8; i++) {
            if (rate_view(c, i ? c->mrt[i] : target, layer, &rate->color[i]) ||
                rate_view(c, c->resolve[i], layer, &rate->resolve[i])) return -1;
        }
        if (rate_view(c, depth, layer, &rate->depth) ||
            rate_view(c, c->dresolve, layer, &rate->depth_resolve)) return -1;
    }

    /* Apply the Metal load actions once in each layer's physical render area. */
    int loads[8], stencil_load = c->stencil_load;
    memcpy(loads, c->mrt_load, sizeof loads);
    for (uint32_t layer = 0; layer < c->rate_count; layer++) {
        select_rate_layer(c, layer);
        memcpy(c->mrt_load, loads, sizeof loads); c->stencil_load = stencil_load;
        if (begin_rendering(c, c->target, load_action, store_action, clear, c->pass_depth, depth_load, depth_store, clear_depth)) return -1;
        if (layer + 1 < c->rate_count) end_rendering(c);
    }
    return 0;
}

static int switch_rate_layer(IMCmd *c, uint32_t layer) {
    if (c->rate_layer == layer) return 0;
    const double clear[4] = {0};
    float blend[4];
    memcpy(blend, c->blend_k, sizeof blend);
    end_rendering(c);
    select_rate_layer(c, layer);
    if (begin_rendering(c, c->target, 1, c->pass_store, clear, c->pass_depth, 1, c->pass_depth_store, 1.0))
        return -1;
    im_cmd_set_blend_color(c, blend[0], blend[1], blend[2], blend[3]);
    return 0;
}

static int valid_viewport_axis(IMCmd *c, int axis, double lo, double hi) {
    const VkPhysicalDeviceLimits *limits = &c->d->limits;
    return hi > lo && hi - lo <= limits->maxViewportDimensions[axis] &&
           lo >= limits->viewportBoundsRange[0] && hi <= limits->viewportBoundsRange[1];
}

void im_cmd_set_viewport(IMCmd *c, double x, double y, double width, double height, double near, double far) {
    if (c->err[0]) return;
    if (!c->in_pass || !(width > 0 && height > 0 && near >= 0 && near <= 1 && far >= 0 && far <= 1) ||
        !isfinite((float)x) || !isfinite((float)(y + height)) || !isfinite((float)width) ||
        !isfinite((float)height) ||
        (!c->rate_count && (!valid_viewport_axis(c, 0, x, x + width) ||
                               !valid_viewport_axis(c, 1, y, y + height)))) {
        im_cmd_fail(c, "invalid render viewport");
        return;
    }
    c->viewport = (VkViewport){(float)x, (float)(y + height), (float)width, -(float)height, (float)near, (float)far};
    c->viewport_set = 1;
    if (!c->rate_count) vkCmdSetViewport(c->cb, 0, 1, &c->viewport);
}

void im_cmd_set_scissor(IMCmd *c, uint32_t x, uint32_t y, uint32_t width, uint32_t height) {
    if (c->err[0]) return;
    if (!c->in_pass) {
        im_cmd_fail(c, "scissor requires a render pass");
        return;
    }
    VkExtent2D extent = c->rate_count ? c->rate_extent : c->render_extent;
    if (x > extent.width || y > extent.height || width > extent.width - x || height > extent.height - y) {
        im_cmd_fail(c, "scissor rectangle exceeds the render target");
        return;
    }
    c->scissor = (VkRect2D){{(int32_t)x, (int32_t)y}, {width, height}};
    c->scissor_set = 1;
    if (!c->rate_count) vkCmdSetScissor(c->cb, 0, 1, &c->scissor);
}

void im_cmd_set_tile(IMCmd *c, IMCompute *p) { c->tile = p; }

static void tile_image_release(IMDevice *d, TileImage *tile) {
    vkDestroyDescriptorPool(d->dev, tile->pool, NULL);
    vkDestroyImageView(d->dev, tile->view, NULL);
    vkDestroyImage(d->dev, tile->image, NULL);
    vkFreeMemory(d->dev, tile->memory, NULL);
    vkDestroyImage(d->dev, tile->conversion, NULL);
    vkFreeMemory(d->dev, tile->conversion_memory, NULL);
    vkDestroyImage(d->dev, tile->view_image, NULL);
    vkFreeMemory(d->dev, tile->view_memory, NULL);
    free(tile);
}

static int tile_image_allocate(IMDevice *d, const VkImageCreateInfo *info,
                               VkImage *image, VkDeviceMemory *memory) {
    if (vkCreateImage(d->dev, info, NULL, image) != VK_SUCCESS) return -1;
    VkMemoryRequirements mr;
    vkGetImageMemoryRequirements(d->dev, *image, &mr);
    int mt = memtype(d, mr.memoryTypeBits, 0, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
    if (mt < 0) return -1;
    VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, mr.size, (uint32_t)mt};
    if (vkAllocateMemory(d->dev, &ai, NULL, memory) != VK_SUCCESS ||
        vkBindImageMemory(d->dev, *image, *memory, 0) != VK_SUCCESS) return -1;
    return 0;
}

/* Each staging image keeps its own descriptor for the lifetime of the command buffer. */
static TileImage *tile_image(IMCmd *c, uint32_t width, uint32_t height, uint32_t samples,
                             int convert, VkFormat view_format) {
    for (TileImage *tile = c->tile_images; tile; tile = tile->next)
        if (tile->width == width && tile->height == height && tile->samples == samples &&
            !!tile->conversion == convert && tile->view_format == view_format) return tile;

    TileImage *tile = calloc(1, sizeof *tile);
    if (!tile) return NULL;
    IMDevice *d = c->d;
    VkImageCreateInfo image = {VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    image.imageType = VK_IMAGE_TYPE_2D;
    image.format = VK_FORMAT_R16G16B16A16_UINT;
    image.extent = (VkExtent3D){width, height, 1};
    image.mipLevels = 1;
    image.arrayLayers = samples;
    image.samples = VK_SAMPLE_COUNT_1_BIT;
    image.usage = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    if (tile_image_allocate(d, &image, &tile->image, &tile->memory)) goto fail;
    if (convert) {
        VkImageCreateInfo half = image;
        half.format = VK_FORMAT_R16G16B16A16_SFLOAT;
        half.arrayLayers = 1;
        half.usage &= ~VK_IMAGE_USAGE_STORAGE_BIT;
        if (tile_image_allocate(d, &half, &tile->conversion, &tile->conversion_memory)) goto fail;
        if (view_format != VK_FORMAT_UNDEFINED) {
            VkImageCreateInfo view_image = half;
            view_image.format = view_format;
            if (tile_image_allocate(d, &view_image, &tile->view_image, &tile->view_memory)) goto fail;
        }
    }

    VkImageViewCreateInfo view = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, NULL, 0, tile->image,
        VK_IMAGE_VIEW_TYPE_2D_ARRAY, image.format, {0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, samples}};
    if (vkCreateImageView(d->dev, &view, NULL, &tile->view) != VK_SUCCESS) goto fail;
    VkDescriptorPoolSize size = {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1};
    VkDescriptorPoolCreateInfo pool = {VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, NULL, 0, 1, 1, &size};
    if (vkCreateDescriptorPool(d->dev, &pool, NULL, &tile->pool) != VK_SUCCESS) goto fail;
    VkDescriptorSetAllocateInfo alloc = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, NULL, tile->pool, 1, &d->tile_dsl};
    if (vkAllocateDescriptorSets(d->dev, &alloc, &tile->set) != VK_SUCCESS) goto fail;
    VkDescriptorImageInfo info = {VK_NULL_HANDLE, tile->view, VK_IMAGE_LAYOUT_GENERAL};
    VkWriteDescriptorSet write = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, NULL, tile->set, 0, 0, 1,
        VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, &info, NULL, NULL};
    vkUpdateDescriptorSets(d->dev, 1, &write, 0, NULL);

    tile->width = width;
    tile->height = height;
    tile->samples = samples;
    tile->view_format = view_format;
    tile->next = c->tile_images;
    c->tile_images = tile;
    return tile;
fail:
    tile_image_release(d, tile);
    return NULL;
}

/* The blit converts BGRA to and from half-float RGBA. The matching-sized
   image copy then moves the half bits that the tile shader uses. */
static void tile_blit(VkCommandBuffer cb, VkImage src, VkImage dst, VkImageCopy copy) {
    VkOffset3D end = {(int32_t)copy.extent.width, (int32_t)copy.extent.height, 1};
    VkImageBlit region = {copy.srcSubresource, {{0}, end}, copy.dstSubresource, {{0}, end}};
    vkCmdBlitImage(cb, src, VK_IMAGE_LAYOUT_GENERAL, dst, VK_IMAGE_LAYOUT_GENERAL, 1, &region, VK_FILTER_NEAREST);
    full_barrier(cb);
}

static int prepare_tile_msaa_extract(IMCmd *c) {
    IMDevice *d = c->d;
    if (d->tile_msaa_extract_pipeline) return 0;
    IMLibrary *l = translate_library(d, NULL, 0, "--tile-msaa-extract", c->err, sizeof c->err);
    if (!l) return -1;
    VkShaderModule shader = VK_NULL_HANDLE;
    if (l->n == 1 && l->fns[0].supported)
        shader = module(d, l->fns[0].spv, l->fns[0].nwords, c->err, sizeof c->err);
    destroy_library(l);
    if (!shader) {
        im_cmd_fail(c, "could not load the MSAA tile extract shader");
        return -1;
    }
    Spec s = {0};
    spec_add(&s, SPEC_WG, RESOLVE_GROUP);
    spec_add(&s, SPEC_WG + 1, RESOLVE_GROUP);
    spec_add(&s, SPEC_WG + 2, 1);
    spec_add(&s, SPEC_IMAGEBLOCK, RESOLVE_GROUP);
    spec_add(&s, SPEC_IMAGEBLOCK + 1, RESOLVE_GROUP);
    spec_add(&s, SPEC_SAMPLES, 64);
    VkComputePipelineCreateInfo ci = {VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    ci.stage = (VkPipelineShaderStageCreateInfo){VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
        NULL, 0, VK_SHADER_STAGE_COMPUTE_BIT, shader, "main", spec_info(&s)};
    ci.layout = d->tile_layout;
    VkPipeline created = VK_NULL_HANDLE;
    VkResult result = vkCreateComputePipelines(d->dev, VK_NULL_HANDLE, 1, &ci, NULL, &created);
    spec_free(&s);
    vkDestroyShaderModule(d->dev, shader, NULL);
    if (result != VK_SUCCESS) {
        vkDestroyPipeline(d->dev, created, NULL);
        snprintf(c->err, sizeof c->err, "could not create the MSAA tile extract pipeline: %d", result);
        return -1;
    }
    d->tile_msaa_extract_pipeline = created;
    return 0;
}

static void dispatch_tile_msaa_extract(IMCmd *c, IMTexture *src, TileImage *tile, uint32_t w, uint32_t h) {
    uint64_t table[TABLE_SLOTS] = {
        [SLOT_TEX] = im_texture_handle(src),
    };
    uint64_t address = upload(c, table, sizeof table);
    VkDescriptorSet sets[] = {c->d->set, tile->set};
    vkCmdBindPipeline(c->cb, VK_PIPELINE_BIND_POINT_COMPUTE, c->d->tile_msaa_extract_pipeline);
    vkCmdBindDescriptorSets(c->cb, VK_PIPELINE_BIND_POINT_COMPUTE, c->d->tile_layout, 0, 2, sets, 0, NULL);
    push_layout(c, c->d->tile_layout, address, 0, 0, w, h, 1);
    vkCmdDispatch(c->cb, (w + RESOLVE_GROUP - 1) / RESOLVE_GROUP, (h + RESOLVE_GROUP - 1) / RESOLVE_GROUP, 1);
    full_barrier(c->cb);
}

static VkPipeline prepare_tile_msaa_scatter(IMCmd *c, VkFormat fmt, uint32_t samples) {
    IMDevice *d = c->d;
    for (int i = 0; i < d->ntile_msaa_scatter; i++)
        if (d->tile_msaa_scatter[i].fmt == fmt && d->tile_msaa_scatter[i].samples == samples)
            return d->tile_msaa_scatter[i].p;
    if (!d->tile_msaa_scatter_vs || !d->tile_msaa_scatter_fs) {
        IMLibrary *l = translate_library(d, NULL, 0, "--tile-msaa-scatter", c->err, sizeof c->err);
        if (!l) return VK_NULL_HANDLE;
        VkShaderModule vs = VK_NULL_HANDLE, fs = VK_NULL_HANDLE;
        for (int i = 0; i < l->n; i++) {
            if (!l->fns[i].supported) continue;
            if (l->fns[i].type == IM_FN_VERTEX && !vs)
                vs = module(d, l->fns[i].spv, l->fns[i].nwords, c->err, sizeof c->err);
            else if (l->fns[i].type == IM_FN_FRAGMENT && !fs)
                fs = module(d, l->fns[i].spv, l->fns[i].nwords, c->err, sizeof c->err);
        }
        destroy_library(l);
        if (!vs || !fs) {
            if (vs) vkDestroyShaderModule(d->dev, vs, NULL);
            if (fs) vkDestroyShaderModule(d->dev, fs, NULL);
            im_cmd_fail(c, "could not load the MSAA tile scatter shaders");
            return VK_NULL_HANDLE;
        }
        d->tile_msaa_scatter_vs = vs;
        d->tile_msaa_scatter_fs = fs;
    }
    VkPipelineShaderStageCreateInfo stages[2] = {
        {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, NULL, 0, VK_SHADER_STAGE_VERTEX_BIT,
         d->tile_msaa_scatter_vs, "main", NULL},
        {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, NULL, 0, VK_SHADER_STAGE_FRAGMENT_BIT,
         d->tile_msaa_scatter_fs, "main", NULL},
    };
    VkPipelineVertexInputStateCreateInfo vi = {VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    VkPipelineInputAssemblyStateCreateInfo ia = {VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO,
        NULL, 0, VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST, VK_FALSE};
    VkPipelineViewportStateCreateInfo vp = {VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO, NULL, 0, 1, NULL, 1, NULL};
    VkPipelineRasterizationStateCreateInfo rs = {VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO};
    rs.polygonMode = VK_POLYGON_MODE_FILL;
    rs.cullMode = VK_CULL_MODE_NONE;
    rs.lineWidth = 1.0f;
    VkPipelineMultisampleStateCreateInfo ms = {VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO};
    ms.rasterizationSamples = (VkSampleCountFlagBits)samples;
    ms.sampleShadingEnable = VK_TRUE;
    ms.minSampleShading = 1.0f;
    VkPipelineColorBlendAttachmentState cba = {0};
    cba.colorWriteMask = VK_COLOR_COMPONENT_R_BIT | VK_COLOR_COMPONENT_G_BIT | VK_COLOR_COMPONENT_B_BIT | VK_COLOR_COMPONENT_A_BIT;
    VkPipelineColorBlendStateCreateInfo cb = {VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO};
    cb.attachmentCount = 1;
    cb.pAttachments = &cba;
    VkDynamicState dyn[2] = {VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR};
    VkPipelineDynamicStateCreateInfo ds = {VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO, NULL, 0, 2, dyn};
    VkPipelineRenderingCreateInfo pr = {VK_STRUCTURE_TYPE_PIPELINE_RENDERING_CREATE_INFO};
    pr.colorAttachmentCount = 1;
    pr.pColorAttachmentFormats = &fmt;
    VkGraphicsPipelineCreateInfo gi = {VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO, &pr};
    gi.stageCount = 2;
    gi.pStages = stages;
    gi.pVertexInputState = &vi;
    gi.pInputAssemblyState = &ia;
    gi.pViewportState = &vp;
    gi.pRasterizationState = &rs;
    gi.pMultisampleState = &ms;
    gi.pColorBlendState = &cb;
    gi.pDynamicState = &ds;
    gi.layout = d->tile_layout;
    VkPipeline created = VK_NULL_HANDLE;
    VkResult result = vkCreateGraphicsPipelines(d->dev, VK_NULL_HANDLE, 1, &gi, NULL, &created);
    if (result != VK_SUCCESS) {
        snprintf(c->err, sizeof c->err, "could not create the MSAA tile scatter pipeline: %d", result);
        return VK_NULL_HANDLE;
    }
    if (d->ntile_msaa_scatter < 16) {
        d->tile_msaa_scatter[d->ntile_msaa_scatter].fmt = fmt;
        d->tile_msaa_scatter[d->ntile_msaa_scatter].samples = samples;
        d->tile_msaa_scatter[d->ntile_msaa_scatter].p = created;
        d->ntile_msaa_scatter++;
    } else {
        size_t n = c->ntransient_compute;
        VkPipeline *pending = realloc(c->transient_compute, (n + 1) * sizeof *pending);
        if (!pending) {
            vkDestroyPipeline(d->dev, created, NULL);
            im_cmd_fail(c, "could not retain MSAA tile scatter pipeline");
            return VK_NULL_HANDLE;
        }
        c->transient_compute = pending;
        pending[c->ntransient_compute++] = created;
    }
    return created;
}

static void dispatch_tile_msaa_scatter(IMCmd *c, IMTexture *dst, IMTexture *resolve, TileImage *tile,
                                       uint32_t w, uint32_t h, VkPipeline pipeline) {
    VkRenderingAttachmentInfo ca = {VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO};
    ca.imageView = dst->rtview ? dst->rtview : dst->view;
    ca.imageLayout = VK_IMAGE_LAYOUT_GENERAL;
    ca.loadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE;
    ca.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
    if (resolve && !shader_resolve_pipeline(c, dst, resolve)) {
        ca.resolveMode = VK_RESOLVE_MODE_AVERAGE_BIT;
        ca.resolveImageView = resolve->rtview ? resolve->rtview : resolve->view;
        ca.resolveImageLayout = VK_IMAGE_LAYOUT_GENERAL;
    }
    VkRenderingInfo ri = {VK_STRUCTURE_TYPE_RENDERING_INFO};
    ri.renderArea.extent = (VkExtent2D){w, h};
    ri.layerCount = 1;
    ri.colorAttachmentCount = 1;
    ri.pColorAttachments = &ca;
    vkCmdBeginRendering(c->cb, &ri);
    VkDescriptorSet sets[] = {c->d->set, tile->set};
    vkCmdBindPipeline(c->cb, VK_PIPELINE_BIND_POINT_GRAPHICS, pipeline);
    vkCmdBindDescriptorSets(c->cb, VK_PIPELINE_BIND_POINT_GRAPHICS, c->d->tile_layout, 0, 2, sets, 0, NULL);
    VkViewport vp = {0, 0, (float)w, (float)h, 0, 1};
    VkRect2D sc = {{0, 0}, {w, h}};
    vkCmdSetViewport(c->cb, 0, 1, &vp);
    vkCmdSetScissor(c->cb, 0, 1, &sc);
    vkCmdDraw(c->cb, 3, 1, 0, 0);
    vkCmdEndRendering(c->cb);
    full_barrier(c->cb);
}

int im_cmd_dispatch_tile(IMCmd *c, uint32_t tx, uint32_t ty, uint32_t tz) {
    if (c->err[0]) return -1;
    if (!c->in_pass || !c->tile_width || !c->tile || !c->tile->f->fn->implicit_tile || c->tile->d != c->d) {
        im_cmd_fail(c, "tile dispatch requires a tile pipeline and an active tile render pass");
        return -1;
    }
    const VkPhysicalDeviceLimits *limits = &c->d->limits;
    uint32_t tw = c->tile_width, th = c->tile_height;
    uint32_t width = c->tile->f->fn->tile_collective_width;
    uint32_t subgroup = width ? width : c->d->subgroup;
    if (!tx || !ty || tz != 1 || tx > limits->maxComputeWorkGroupSize[0] ||
        ty > limits->maxComputeWorkGroupSize[1] || tx > tw || ty > th || subgroup < 4 ||
        tx > limits->maxComputeWorkGroupInvocations / ty || tx * ty % subgroup ||
        (width == 4 && ((tx | ty) & 1u)) ||
        (c->tile->tile_matches_size && (tx != tw || ty != th))) {
        im_cmd_fail(c, "tile dispatch threadgroup dimensions do not match tile or device limits");
        return -1;
    }

    IMTexture *target = c->target;
    uint32_t samples = target->samples > 1 ? (uint32_t)target->samples : 1;
    if (c->tile->tile_format != target->fmt) {
        im_cmd_fail(c, "tile pipeline colour format differs from colour attachment 0");
        return -1;
    }
    if (c->tile->tile_samples != samples) {
        im_cmd_fail(c, "tile pipeline sample count differs from colour attachment 0");
        return -1;
    }
    uint32_t tgmask = c->tile->f->fn->tgarg_mask;
    uint64_t tgmem_stride = 0;
    uint64_t tgmem_slot_off[8] = {0};
    if (tgmask) {
        uint64_t packed = 0;
        for (int k = 0; k < 8; k++) {
            if (!(tgmask & (1u << k))) continue;
            if (!c->tile_tgmem[k]) {
                char msg[256];
                snprintf(msg, sizeof msg, "%s requires tile threadgroup memory at index %d", c->tile->f->fn->name, k);
                im_cmd_fail(c, msg);
                return -1;
            }
            if (c->tile_pass_tgmem_len) {
                tgmem_slot_off[k] = c->tile_tgmem_off[k];
            } else {
                tgmem_slot_off[k] = packed;
                packed += ((uint64_t)c->tile_tgmem[k] + 15) & ~UINT64_C(15);
            }
        }
        tgmem_stride = c->tile_pass_tgmem_len ? (uint64_t)c->tile_pass_tgmem_len : packed;
        uint64_t static_shared = (uint32_t)c->tile->f->fn->tgstatic
            + (uint64_t)((tx * ty * tz + 31) / 32) * c->tile->f->fn->matrix_scratch_bytes_per_simdgroup
            + (uint64_t)tx * ty * c->tile->f->fn->tile_scratch_bytes_per_thread;
        if (static_shared + tgmem_stride > c->d->max_compute_shared_memory) {
            char msg[256];
            snprintf(msg, sizeof msg, "%s exceeds the tile threadgroup memory limit", c->tile->f->fn->name);
            im_cmd_fail(c, msg);
            return -1;
        }
    }
    uint32_t layers = pass_layer_count(c);
    int convert = samples == 1 && target->fmt != VK_FORMAT_R16G16B16A16_SFLOAT;
    if (unbound(c, c->tile->f, IM_STAGE_KERNEL)) return -1;
    VkPipeline p = compute_variant(c, c->tile, tx, ty, tz);
    if (!p) return -1;

    VkPipeline scatter = VK_NULL_HANDLE;
    IMTexture **msaa_views = NULL;
    if (samples > 1) {
        if (prepare_tile_msaa_extract(c)) return -1;
        if (c->tile->f->fn->implicit_tile == TILE_WRITE) {
            scatter = prepare_tile_msaa_scatter(c, target->fmt, samples);
            if (!scatter) return -1;
        }
        if (c->rate_count <= 1 && target->type == 8) {
            msaa_views = calloc(layers, sizeof *msaa_views);
            if (!msaa_views) {
                im_cmd_fail(c, "cannot allocate MSAA tile layer views");
                return -1;
            }
            for (uint32_t layer = 0; layer < layers; layer++) {
                if (rate_view(c, target, layer, &msaa_views[layer])) {
                    free(msaa_views);
                    return -1;
                }
            }
        }
    }

    /* Pre-validate and allocate staging images for every layer before ending the pass. */
    TileImage *tiles[IM_RATE_MAP_MAX_LAYERS];
    uint32_t layer_w[IM_RATE_MAP_MAX_LAYERS], layer_h[IM_RATE_MAP_MAX_LAYERS];
    uint32_t layer_nx[IM_RATE_MAP_MAX_LAYERS], layer_ny[IM_RATE_MAP_MAX_LAYERS];
    TileImage *shared_tile = NULL;
    uint32_t shared_w = c->render_extent.width, shared_h = c->render_extent.height;
    uint32_t shared_nx = (shared_w - 1) / tw + 1, shared_ny = (shared_h - 1) / th + 1;
    if (c->rate_count > 1) {
        for (uint32_t layer = 0; layer < layers; layer++) {
            IMTexture *layer_target = c->rate[layer].color[0];
            VkExtent2D ext = rate_layer_extent(c, layer);
            uint32_t nx = (ext.width - 1) / tw + 1, ny = (ext.height - 1) / th + 1;
            if (nx > limits->maxComputeWorkGroupCount[0] || ny > limits->maxComputeWorkGroupCount[1] ||
                nx > limits->maxImageDimension2D / tw || ny > limits->maxImageDimension2D / th) {
                free(msaa_views);
                im_cmd_fail(c, "padded tile attachment exceeds device limits");
                return -1;
            }
            VkFormat view_format = convert && layer_target->parent && layer_target->fmt != layer_target->parent->fmt
                ? layer_target->fmt : VK_FORMAT_UNDEFINED;
            tiles[layer] = tile_image(c, nx * tw, ny * th, samples, convert, view_format);
            if (!tiles[layer]) {
                free(msaa_views);
                im_cmd_fail(c, "cannot allocate implicit tile attachment storage");
                return -1;
            }
            layer_w[layer] = ext.width;
            layer_h[layer] = ext.height;
            layer_nx[layer] = nx;
            layer_ny[layer] = ny;
        }
    } else {
        if (shared_nx > limits->maxComputeWorkGroupCount[0] || shared_ny > limits->maxComputeWorkGroupCount[1] ||
            shared_nx > limits->maxImageDimension2D / tw || shared_ny > limits->maxImageDimension2D / th) {
            free(msaa_views);
            im_cmd_fail(c, "padded tile attachment exceeds device limits");
            return -1;
        }
        /* A blit uses the image format. Copy the attachment bits to an image
           in the view format when the backing format differs. */
        VkFormat view_format = convert && target->parent && target->fmt != target->parent->fmt
            ? target->fmt : VK_FORMAT_UNDEFINED;
        shared_tile = tile_image(c, shared_nx * tw, shared_ny * th, samples, convert, view_format);
        if (!shared_tile) {
            free(msaa_views);
            im_cmd_fail(c, "cannot allocate implicit tile attachment storage");
            return -1;
        }
    }
    IMBuffer *tgmem_buf = NULL;
    if (tgmask) {
        uint64_t total_tiles = 0;
        if (c->rate_count > 1) {
            for (uint32_t layer = 0; layer < layers; layer++)
                total_tiles += (uint64_t)layer_nx[layer] * layer_ny[layer];
        } else {
            total_tiles = (uint64_t)layers * shared_nx * shared_ny;
        }
        if (!total_tiles || total_tiles > SIZE_MAX / tgmem_stride) {
            free(msaa_views);
            im_cmd_fail(c, "tile threadgroup memory allocation exceeds size limits");
            return -1;
        }
        size_t total_bytes = (size_t)(total_tiles * tgmem_stride);
        if (c->tile_pass_tgmem_len) {
            if (!c->tile_pass_tgmem_buf) {
                c->tile_pass_tgmem_buf = alloc_tile_tgmem_buf(c, total_bytes);
                if (!c->tile_pass_tgmem_buf) {
                    free(msaa_views);
                    return -1;
                }
            }
            tgmem_buf = c->tile_pass_tgmem_buf;
        } else {
            tgmem_buf = alloc_tile_tgmem_buf(c, total_bytes);
            if (!tgmem_buf) {
                free(msaa_views);
                return -1;
            }
        }
    }
    uint64_t layer_table[TABLE_SLOTS];
    if (tgmem_buf) {
        memcpy(layer_table, c->table[IM_STAGE_KERNEL], sizeof layer_table);
        layer_table[SLOT_TILE_TGMEM_STRIDE] = tgmem_stride;
        for (int k = 0; k < 8; k++) layer_table[SLOT_TILE_TGMEM_OFF + k] = tgmem_slot_off[k];
    }
    uint64_t table = tgmem_buf ? 0 : upload(c, c->table[IM_STAGE_KERNEL], sizeof c->table[0]);
    float blend[4];
    memcpy(blend, c->blend_k, sizeof blend);
    end_rendering(c);

    VkImageSubresourceRange range = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, samples};
    VkImageSubresourceRange single_range = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    VkImageSubresourceLayers scratch_layer = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    uint64_t layer_tgmem_off = 0;
    for (uint32_t layer = 0; layer < layers; layer++) {
        IMTexture *layer_target = c->rate_count > 1 ? c->rate[layer].color[0] : target;
        TileImage *tile = c->rate_count > 1 ? tiles[layer] : shared_tile;
        uint32_t w = c->rate_count > 1 ? layer_w[layer] : shared_w;
        uint32_t h = c->rate_count > 1 ? layer_h[layer] : shared_h;
        uint32_t nx = c->rate_count > 1 ? layer_nx[layer] : shared_nx;
        uint32_t ny = c->rate_count > 1 ? layer_ny[layer] : shared_ny;
        uint32_t slice = c->rate_count > 1 ? (uint32_t)layer_target->base_slice
                                           : (uint32_t)layer_target->base_slice + layer;

        /* Discard the previous staging contents, then zero any pixels in edge tiles. */
        VkImageMemoryBarrier init[] = {
            {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, NULL, 0, VK_ACCESS_TRANSFER_WRITE_BIT | VK_ACCESS_SHADER_WRITE_BIT,
             VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_GENERAL, VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED,
             tile->image, range},
            {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, NULL, 0, VK_ACCESS_TRANSFER_WRITE_BIT,
             VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_GENERAL, VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED,
             tile->conversion, single_range},
            {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, NULL, 0, VK_ACCESS_TRANSFER_WRITE_BIT,
             VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_GENERAL, VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED,
             tile->view_image, single_range},
        };
        vkCmdPipelineBarrier(c->cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
            VK_PIPELINE_STAGE_TRANSFER_BIT | VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
            0, 0, NULL, 0, NULL, 1 + convert + !!tile->view_image, init);
        if (tile->width != w || tile->height != h) {
            const VkClearColorValue zero = {{0}};
            vkCmdClearColorImage(c->cb, tile->image, VK_IMAGE_LAYOUT_GENERAL, &zero, 1, &range);
            full_barrier(c->cb);
        }

        IMTexture *msaa_src = NULL;
        VkImageSubresourceLayers target_layer = {VK_IMAGE_ASPECT_COLOR_BIT,
            (uint32_t)layer_target->base_level, slice, 1};
        VkImageCopy copy = {target_layer, {0, 0, 0}, scratch_layer, {0, 0, 0}, {w, h, 1}};
        VkImage attachment = layer_target->img;
        VkImage half_image = attachment;
        if (samples > 1) {
            msaa_src = c->rate_count > 1 ? layer_target : (msaa_views ? msaa_views[layer] : target);
            dispatch_tile_msaa_extract(c, msaa_src, tile, w, h);
        } else {
            if (tile->view_image) {
                attachment = tile->view_image;
                vkCmdCopyImage(c->cb, layer_target->img, VK_IMAGE_LAYOUT_GENERAL, attachment, VK_IMAGE_LAYOUT_GENERAL, 1, &copy);
                full_barrier(c->cb);
                copy.srcSubresource = scratch_layer;
            }
            half_image = attachment;
            if (convert) {
                tile_blit(c->cb, attachment, tile->conversion, copy);
                half_image = tile->conversion;
                copy.srcSubresource = scratch_layer;
            }
            vkCmdCopyImage(c->cb, half_image, VK_IMAGE_LAYOUT_GENERAL, tile->image, VK_IMAGE_LAYOUT_GENERAL, 1, &copy);
            full_barrier(c->cb);
        }

        uint64_t dispatch_table = table;
        if (tgmem_buf) {
            layer_table[SLOT_TILE_TGMEM] = tgmem_buf->addr + layer_tgmem_off;
            dispatch_table = upload(c, layer_table, sizeof layer_table);
            layer_tgmem_off += (uint64_t)nx * ny * tgmem_stride;
        }
        VkDescriptorSet sets[] = {c->d->set, tile->set};
        vkCmdBindPipeline(c->cb, VK_PIPELINE_BIND_POINT_COMPUTE, p);
        vkCmdBindDescriptorSets(c->cb, VK_PIPELINE_BIND_POINT_COMPUTE, c->d->tile_layout, 0, 2, sets, 0, NULL);
        push_layout(c, c->d->tile_layout, dispatch_table, 0, 0, nx * tx, ny * ty, 1);
        uint32_t logical_layer = layer + 1;
        vkCmdPushConstants(c->cb, c->d->tile_layout, VK_SHADER_STAGE_ALL, 36, sizeof logical_layer, &logical_layer);
        vkCmdDispatch(c->cb, nx, ny, 1);
        full_barrier(c->cb);
        if (c->tile->f->fn->implicit_tile == TILE_WRITE) {
            if (samples > 1) {
                IMTexture *layer_resolve = c->rate_count > 1 ? c->rate[layer].resolve[0] : NULL;
                dispatch_tile_msaa_scatter(c, msaa_src, layer_resolve, tile, w, h, scatter);
            } else {
                copy.srcSubresource = scratch_layer;
                copy.dstSubresource = convert ? scratch_layer : target_layer;
                vkCmdCopyImage(c->cb, tile->image, VK_IMAGE_LAYOUT_GENERAL, half_image, VK_IMAGE_LAYOUT_GENERAL, 1, &copy);
                full_barrier(c->cb);
                if (convert) {
                    copy.dstSubresource = tile->view_image ? scratch_layer : target_layer;
                    tile_blit(c->cb, half_image, attachment, copy);
                    if (tile->view_image) {
                        copy.dstSubresource = target_layer;
                        vkCmdCopyImage(c->cb, attachment, VK_IMAGE_LAYOUT_GENERAL, layer_target->img, VK_IMAGE_LAYOUT_GENERAL, 1, &copy);
                        full_barrier(c->cb);
                    }
                }
            }
        }
    }
    free(msaa_views);

    const double clear[4] = {0};
    int rc = begin_rendering(c, target, 1, c->pass_store, clear, c->pass_depth, 1, c->pass_depth_store, 1.0);
    if (!rc) im_cmd_set_blend_color(c, blend[0], blend[1], blend[2], blend[3]);
    return rc;
}

void im_cmd_set_render(IMCmd *c, IMRender *r) { c->rend = r; c->tile = NULL; }

/* the dynamic states of the pipelines that render_variant makes for a pass with a stencil attachment */
static void set_stencil_state(IMCmd *c) {
    vkCmdSetStencilTestEnable(c->cb, c->stencil_test ? VK_TRUE : VK_FALSE);
    for (int i = 0; i < 2; i++) {
        const IMStencil *s = &c->stencil_face[i]; VkStencilFaceFlags face = i ? VK_STENCIL_FACE_BACK_BIT : VK_STENCIL_FACE_FRONT_BIT;
        vkCmdSetStencilOp(c->cb, face, (VkStencilOp)s->fail, (VkStencilOp)s->pass, (VkStencilOp)s->depth_fail, (VkCompareOp)s->compare);
        vkCmdSetStencilCompareMask(c->cb, face, s->read_mask); vkCmdSetStencilWriteMask(c->cb, face, s->write_mask); vkCmdSetStencilReference(c->cb, face, c->stencil_ref[i]);
    }
}

static int bind_render(IMCmd *c, VkPipeline p) {
    if (!p) return -1;
    vkCmdSetCullMode(c->cb, (VkCullModeFlags)c->cull);
    vkCmdSetFrontFace(c->cb, c->winding ? VK_FRONT_FACE_COUNTER_CLOCKWISE : VK_FRONT_FACE_CLOCKWISE);
    if (c->stencil) set_stencil_state(c);
    uint64_t t0 = upload_stage_table(c, c->rend->of ? IM_STAGE_OBJECT : IM_STAGE_VERTEX, c->rend->of ? c->rend->of : c->rend->vf);
    uint64_t t1 = upload_stage_table(c, IM_STAGE_FRAGMENT, c->rend->ff);
    uint64_t t2 = upload(c, c->table[IM_STAGE_MESH], sizeof c->table[0]);
    vkCmdBindPipeline(c->cb, VK_PIPELINE_BIND_POINT_GRAPHICS, p);
    vkCmdBindDescriptorSets(c->cb, VK_PIPELINE_BIND_POINT_GRAPHICS, c->d->layout, 0, 1, &c->d->set, 0, NULL);
    push(c, t0, t1, t2, 0, 0, 0);
    return 0;
}

/* Programmable blending: Vulkan offers input attachments, which would need a descriptor of their own per pass. A copy of the attachment made before the draw gives the same values for
   a draw that covers each pixel once, which is how the corpus uses it. */
/* attachment I of the pass, T, into its copy. T can be a view of any level and slice of its texture (mo-4zvmmv: CoreAnimation draws into such views) */
static int attachment_shadow(IMCmd *c, IMTexture *t, int i) {
    if (!t->shadow) {
        char err[300];
        t->shadow = im_texture_create(c->d, t->mtl_fmt, t->w, t->h, 1, err, sizeof err);
        if (!t->shadow) { snprintf(c->err, sizeof c->err, "attachment copy %d: %s", i, err); return -1; }
    }
    VkImageCopy ic = {{VK_IMAGE_ASPECT_COLOR_BIT, (uint32_t)t->base_level, (uint32_t)t->base_slice, 1}, {0, 0, 0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0},
                      {(uint32_t)t->w, (uint32_t)t->h, 1}};
    vkCmdCopyImage(c->cb, t->img, VK_IMAGE_LAYOUT_GENERAL, t->shadow->img, VK_IMAGE_LAYOUT_GENERAL, 1, &ic);
    return 0;
}
/* 10.INIX-719: a fragment function that reads colour attachments other than 0, or one a function constant picks (SPEC_RTREADALL): every attachment of the pass
   is copied, into table slots SLOT_RTREADALL + k (and attachment 0 also into SLOT_RTREAD) */
static int attachment_copy_all(IMCmd *c) {
    IMTexture *att[8]; int any = 0;
    for (int i = 0; i < 8; i++) { att[i] = i ? c->mrt[i] : c->target; any |= att[i] != NULL; }
    if (!any) { snprintf(c->err, sizeof c->err, "attachment read without a colour attachment"); return -1; }
    end_rendering(c);
    for (int i = 0; i < 8; i++) {
        IMTexture *t = att[i]; if (!t) continue;
        if (t->samples > 1) { snprintf(c->err, sizeof c->err, "attachment read of a multisample colour attachment %d", i); return -1; }
        if (attachment_shadow(c, t, i)) return -1;
        c->table[IM_STAGE_FRAGMENT][SLOT_RTREADALL + i] = t->shadow->index;
        if (!i) c->table[IM_STAGE_FRAGMENT][SLOT_RTREAD] = t->shadow->index;
    }
    full_barrier(c->cb);
    float k[4]; memcpy(k, c->blend_k, sizeof k);
    const double none[4] = {0, 0, 0, 0};
    int rc = begin_rendering(c, c->target, 1, c->pass_store, none, c->pass_depth, 1, c->pass_depth_store, 1.0);
    im_cmd_set_blend_color(c, k[0], k[1], k[2], k[3]);
    return rc;
}
static int attachment_copy(IMCmd *c) {
    if (c->rend->rtread & 2) return attachment_copy_all(c);
    IMTexture *t = c->target;
    if (!t) { snprintf(c->err, sizeof c->err, "attachment read without colour attachment 0"); return -1; }
    end_rendering(c);
    if (attachment_shadow(c, t, 0)) return -1;
    full_barrier(c->cb);
    float k[4]; memcpy(k, c->blend_k, sizeof k);
    const double none[4] = {0, 0, 0, 0};
    int rc = begin_rendering(c, t, 1, c->pass_store, none, c->pass_depth, 1, c->pass_depth_store, 1.0);
    im_cmd_set_blend_color(c, k[0], k[1], k[2], k[3]);
    c->table[IM_STAGE_FRAGMENT][SLOT_RTREAD] = t->shadow->index;
    return rc;
}

/* Between hardware writes of the attachment (the pass's clear, unblended or hardware-blended draws) and a shader blend's storage reads, or the other way round, the pass is
   ended and resumed with a barrier between. Shader blends that follow one another are ordered by the interlock. */
static int shader_blend_prepare(IMCmd *c, int sb) {
    if (c->sb_last >= 0 && sb != c->sb_last) {
        IMTexture *t = c->target; float k[4]; memcpy(k, c->blend_k, sizeof k);
        end_rendering(c);
        const double none[4] = {0, 0, 0, 0};
        if (begin_rendering(c, t, 1, c->pass_store, none, c->pass_depth, 1, c->pass_depth_store, 1.0)) return -1;
        im_cmd_set_blend_color(c, k[0], k[1], k[2], k[3]);
    }
    c->sb_last = sb;
    if (sb) {
        c->table[IM_STAGE_FRAGMENT][SLOT_BLENDIMG] = c->target->index;
        c->table[IM_STAGE_FRAGMENT][SLOT_BLENDK] = upload(c, c->blend_k, sizeof c->blend_k);
    }
    return 0;
}

/* Vulkan clips in the original clip volume. For each affine region, transform
 * the viewport and restrict rasterisation to that region's disjoint pixels.
 * This preserves point, line and triangle coverage and perspective interpolation
 * across rate changes (with 1-pixel points; larger [[point_size]] is physical
 * in Vulkan and does not scale by per-axis rate). Fragment position is physical.
 * Shaders use the AIR map decoder for screen space. */
static uint32_t draw_regions(IMCmd *c, int prim) {
    if (!c->rate_count) return 1;
    if (!c->rend->rasterize) {
        VkViewport vp = {0, 1, 1, -1, 0, 1};
        vkCmdSetViewport(c->cb, 0, 1, &vp);
        vkCmdSetScissor(c->cb, 0, 1, &c->scissor);
        return 1;
    }
    const LibFn *vertex = c->rend->vf->fn;
    if (prim < 0 || prim > 4 || c->rend->tess || vertex->rate_replay_unsafe) {
        im_cmd_fail(c, "rate-map draws require point, line or triangle primitives and a read-only vertex shader");
        return 0;
    }
    uint32_t regions = 0;
    for (uint32_t i = 0; i < c->rate_count; i++)
        regions += c->rate[i].axis[0].count * c->rate[i].axis[1].count;
    return regions;
}

static int set_draw_region(IMCmd *c, uint32_t index) {
    if (!c->rate_count || !c->rend->rasterize) return 1;
    uint32_t layer = 0;
    const RateAxis *axis = c->rate[layer].axis;
    while (index >= axis[0].count * axis[1].count) {
        index -= axis[0].count * axis[1].count;
        axis = c->rate[++layer].axis;
    }
    if (c->rate_count > 1 && index == 0) {
        if (switch_rate_layer(c, layer)) return 0;
        /* Zero leaves the Metal layer built-ins unchanged for ordinary draws. */
        uint32_t logical_layer = layer + 1;
        vkCmdPushConstants(c->cb, c->d->layout, VK_SHADER_STAGE_ALL, 36, sizeof logical_layer, &logical_layer);
    }
    const RateRegion *x = &axis[0].regions[index % axis[0].count];
    const RateRegion *y = &axis[1].regions[index / axis[0].count];
    VkRect2D clip = c->scissor;
    uint32_t left = (uint32_t)clip.offset.x, top = (uint32_t)clip.offset.y;
    uint32_t right = left + clip.extent.width, bottom = top + clip.extent.height;
    if (left < x->first) left = x->first;
    if (top < y->first) top = y->first;
    if (right > x->end) right = x->end;
    if (bottom > y->end) bottom = y->end;
    if (right <= left || bottom <= top) return 0;
    VkViewport vp = c->viewport;
    vp.x = x->offset + x->scale * vp.x;
    vp.y = y->offset + y->scale * vp.y;
    vp.width *= x->scale;
    vp.height *= y->scale;
    if (!valid_viewport_axis(c, 0, vp.x, (double)vp.x + vp.width) ||
        !valid_viewport_axis(c, 1, (double)vp.y + vp.height, vp.y)) {
        im_cmd_fail(c, "mapped viewport exceeds Vulkan limits");
        return 0;
    }
    clip = (VkRect2D){{(int32_t)left, (int32_t)top}, {right - left, bottom - top}};
    vkCmdSetViewport(c->cb, 0, 1, &vp);
    vkCmdSetScissor(c->cb, 0, 1, &clip);
    return 1;
}

int im_cmd_draw(IMCmd *c, int prim, uint32_t start, uint32_t count, uint32_t instances, uint32_t base_instance) {
    if (c->err[0]) return -1;
    if (!c->in_pass || !c->rend || !c->rend->vf) { snprintf(c->err, sizeof c->err, "draw without a render pass or vertex pipeline"); return -1; }
    if (unbound(c, c->rend->vf, IM_STAGE_VERTEX) || unbound(c, c->rend->ff, IM_STAGE_FRAGMENT)) return -1;
    if (c->rend->tess && prim != 5) { snprintf(c->err, sizeof c->err, "drawPrimitives with a tessellation pipeline (%s); Metal draws it with drawPatches", c->rend->vf->fn->name); return -1; }
    int sb = shader_blends(c, c->rend);
    if (c->rate_count && (c->rate_count > 1 || pass_samples(c) > 1) && (sb || c->rend->rtread)) {
        im_cmd_fail(c, "layered or MSAA rate-map draws do not support shader blending or attachment reads");
        return -1;
    }
    if (c->rend->rtread && attachment_copy(c)) return -1;
    if (shader_blend_prepare(c, sb)) return -1;
    if (bind_render(c, render_variant(c, c->rend, prim, 0, 0, 0, 0, 0, 0, sb))) return -1;
    for (int i = 0; i < c->rend->nbind; i++) {
        uint32_t b = c->rend->bind[i].binding;
        if (b >= 31 || !c->vb[b]) { snprintf(c->err, sizeof c->err, "vertex buffer %u is not set", b); return -1; }
        vkCmdBindVertexBuffers(c->cb, b, 1, &c->vb[b], &c->vboff[b]);
    }
    uint32_t regions = draw_regions(c, prim);
    for (uint32_t i = 0; i < regions && !c->err[0]; i++)
        if (set_draw_region(c, i)) vkCmdDraw(c->cb, count, instances ? instances : 1, start, base_instance);
    return c->err[0] ? -1 : 0;
}

/* 10.INIX-717: drawPrimitives:indirectBuffer: and drawIndexedPrimitives:...:indirectBuffer:. MTLDrawPrimitivesIndirectArguments {vertexCount, instanceCount, vertexStart,
   baseInstance} is VkDrawIndirectCommand word for word, and MTLDrawIndexedPrimitivesIndirectArguments {indexCount, instanceCount, indexStart, baseVertex, baseInstance} is
   VkDrawIndexedIndirectCommand, so the GPU reads the arguments where Metal's does. Metal's indexStart counts from the index buffer offset, as firstIndex does. */
static int draw_prepare(IMCmd *c, int prim, const char *what) {
    if (c->err[0]) return -1;
    if (!c->in_pass || !c->rend || !c->rend->vf) { snprintf(c->err, sizeof c->err, "draw without a render pass or vertex pipeline"); return -1; }
    if (((c->rend->vf->fn->visible_slots || c->rend->vf->fn->visible_error) && unbound(c, c->rend->vf, IM_STAGE_VERTEX)) ||
        (c->rend->ff && (c->rend->ff->fn->visible_slots || c->rend->ff->fn->visible_error) && unbound(c, c->rend->ff, IM_STAGE_FRAGMENT))) return -1;
    if (c->rend->tess) { snprintf(c->err, sizeof c->err, "%s with a tessellation pipeline (%s)", what, c->rend->vf->fn->name); return -1; }
    int sb = shader_blends(c, c->rend);
    if (c->rate_count && (c->rate_count > 1 || pass_samples(c) > 1) && (sb || c->rend->rtread)) {
        im_cmd_fail(c, "layered or MSAA rate-map draws do not support shader blending or attachment reads");
        return -1;
    }
    if (c->rend->rtread && attachment_copy(c)) return -1;
    if (shader_blend_prepare(c, sb)) return -1;
    if (bind_render(c, render_variant(c, c->rend, prim, 0, 0, 0, 0, 0, 0, sb))) return -1;
    for (int i = 0; i < c->rend->nbind; i++) {
        uint32_t b = c->rend->bind[i].binding;
        if (b >= 31 || !c->vb[b]) { snprintf(c->err, sizeof c->err, "vertex buffer %u is not set", b); return -1; }
        vkCmdBindVertexBuffers(c->cb, b, 1, &c->vb[b], &c->vboff[b]);
    }
    return 0;
}

int im_cmd_draw_indirect(IMCmd *c, int prim, IMBuffer *args, uint64_t offset) {
    if (!args) { snprintf(c->err, sizeof c->err, "drawPrimitives without an indirect buffer"); return -1; }
    if (draw_prepare(c, prim, "drawPrimitives:indirectBuffer:")) return -1;
    uint32_t regions = draw_regions(c, prim);
    for (uint32_t i = 0; i < regions && !c->err[0]; i++)
        if (set_draw_region(c, i)) vkCmdDrawIndirect(c->cb, args->buf, offset, 1, 16);
    return c->err[0] ? -1 : 0;
}

int im_cmd_draw_indexed_indirect(IMCmd *c, int prim, int type32, IMBuffer *ib, uint64_t ib_offset, IMBuffer *args, uint64_t offset) {
    if (!ib || !args) { snprintf(c->err, sizeof c->err, "drawIndexedPrimitives without an index or indirect buffer"); return -1; }
    if (draw_prepare(c, prim, "drawIndexedPrimitives:indirectBuffer:")) return -1;
    vkCmdBindIndexBuffer(c->cb, ib->buf, ib_offset, type32 ? VK_INDEX_TYPE_UINT32 : VK_INDEX_TYPE_UINT16);
    uint32_t regions = draw_regions(c, prim);
    for (uint32_t i = 0; i < regions && !c->err[0]; i++)
        if (set_draw_region(c, i)) vkCmdDrawIndexedIndirect(c->cb, args->buf, offset, 1, 20);
    return c->err[0] ? -1 : 0;
}

/* 10.INIX-710: drawIndexedPrimitives (softmtl's bridge). Vulkan's VertexIndex is the index plus vertexOffset, as Metal's vertex_id is the index plus baseVertex. */
int im_cmd_draw_indexed(IMCmd *c, int prim, uint32_t count, int type32, IMBuffer *ib, uint64_t offset, uint32_t instances, int32_t base_vertex, uint32_t base_instance) {
    if (c->err[0]) return -1;
    if (!c->in_pass || !c->rend || !c->rend->vf) { snprintf(c->err, sizeof c->err, "draw without a render pass or vertex pipeline"); return -1; }
    if (c->rend->tess) { snprintf(c->err, sizeof c->err, "drawIndexedPrimitives with a tessellation pipeline (%s)", c->rend->vf->fn->name); return -1; }
    if (!ib) { snprintf(c->err, sizeof c->err, "drawIndexedPrimitives without an index buffer"); return -1; }
    if (unbound(c, c->rend->vf, IM_STAGE_VERTEX) || unbound(c, c->rend->ff, IM_STAGE_FRAGMENT)) return -1;
    int sb = shader_blends(c, c->rend);
    if (c->rate_count && (c->rate_count > 1 || pass_samples(c) > 1) && (sb || c->rend->rtread)) {
        im_cmd_fail(c, "layered or MSAA rate-map draws do not support shader blending or attachment reads");
        return -1;
    }
    if (c->rend->rtread && attachment_copy(c)) return -1;
    if (shader_blend_prepare(c, sb)) return -1;
    if (bind_render(c, render_variant(c, c->rend, prim, 0, 0, 0, 0, 0, 0, sb))) return -1;
    for (int i = 0; i < c->rend->nbind; i++) {
        uint32_t b = c->rend->bind[i].binding;
        if (b >= 31 || !c->vb[b]) { snprintf(c->err, sizeof c->err, "vertex buffer %u is not set", b); return -1; }
        vkCmdBindVertexBuffers(c->cb, b, 1, &c->vb[b], &c->vboff[b]);
    }
    vkCmdBindIndexBuffer(c->cb, ib->buf, offset, type32 ? VK_INDEX_TYPE_UINT32 : VK_INDEX_TYPE_UINT16);
    uint32_t regions = draw_regions(c, prim);
    for (uint32_t i = 0; i < regions && !c->err[0]; i++)
        if (set_draw_region(c, i)) vkCmdDrawIndexed(c->cb, count, instances ? instances : 1, 0, base_vertex, base_instance);
    return c->err[0] ? -1 : 0;
}

void im_cmd_fail(IMCmd *c, const char *message) { if (!c->err[0]) snprintf(c->err, sizeof c->err, "%s", message); }
void im_cmd_set_tessellation_factor_buffer(IMCmd *c, IMBuffer *b, uint64_t offset, uint32_t instance_stride) { c->tf_addr = b ? b->addr + offset : 0; c->tf_stride = instance_stride; }

/* drawPatches without a patch index buffer: patch i of the draw is control points (patchStart + i) * N .. + N - 1. The control shader reads the factors at patchStart + PrimitiveId. */
int im_cmd_draw_patches(IMCmd *c, uint32_t control_points, uint32_t patch_start, uint32_t patch_count, uint32_t instances, uint32_t base_instance) {
    if (c->err[0]) return -1;
    if (!c->in_pass || !c->rend || !c->rend->tess) { snprintf(c->err, sizeof c->err, "drawPatches without a render pass or a pipeline with a post-tessellation vertex function"); return -1; }
    if ((int)control_points != c->rend->vf->fn->patch_n) {
        snprintf(c->err, sizeof c->err, "drawPatches with %u control points; %s takes %d", control_points, c->rend->vf->fn->name, c->rend->vf->fn->patch_n); return -1;
    }
    if (!c->tf_addr) { snprintf(c->err, sizeof c->err, "drawPatches without a tessellation factor buffer"); return -1; }
    c->table[IM_STAGE_VERTEX][SLOT_TESSF] = c->tf_addr;
    c->table[IM_STAGE_VERTEX][SLOT_TESSP] = patch_start | (uint64_t)c->tf_stride << 32;
    c->table[IM_STAGE_VERTEX][SLOT_TESSB] = base_instance;
    return im_cmd_draw(c, 5, patch_start * control_points, patch_count * control_points, instances, base_instance);
}

int im_cmd_draw_mesh(IMCmd *c, uint32_t gx, uint32_t gy, uint32_t gz, uint32_t ox, uint32_t oy, uint32_t oz, uint32_t mx, uint32_t my, uint32_t mz) {
    if (c->err[0]) return -1;
    if (!c->in_pass || !c->rend || !c->rend->mf) { snprintf(c->err, sizeof c->err, "mesh draw without a mesh pipeline"); return -1; }
    if (c->rend->ff && (c->rend->ff->fn->visible_slots || c->rend->ff->fn->visible_error) && unbound(c, c->rend->ff, IM_STAGE_FRAGMENT)) return -1;
    if (c->rate_count) {
        im_cmd_fail(c, "mesh draws with a render-pass rate map are not supported");
        return -1;
    }
    if (!c->rend->of) { ox = oy = oz = 0; }
    if (shader_blend_prepare(c, 0)) return -1;
    if (bind_render(c, render_variant(c, c->rend, 3, ox, oy, oz, mx, my, mz, 0))) return -1;
    c->d->draw_mesh(c->cb, gx, gy, gz);
    return 0;
}

int im_cmd_copy_buffer(IMCmd *c, IMBuffer *src, size_t src_off, IMBuffer *dst, size_t dst_off, size_t n) {
    VkBufferCopy r = {src_off, dst_off, n}; full_barrier(c->cb); vkCmdCopyBuffer(c->cb, src->buf, dst->buf, 1, &r); full_barrier(c->cb); return 0;
}
int im_cmd_fill_buffer(IMCmd *c, IMBuffer *b, size_t off, size_t n, int value) {
    if ((off | n) & 3) { snprintf(c->err, sizeof c->err, "fillBuffer on a range not aligned to 4 bytes is not supported"); return -1; }
    full_barrier(c->cb); vkCmdFillBuffer(c->cb, b->buf, off, n, 0x01010101u * (uint32_t)(value & 0xFF)); full_barrier(c->cb); return 0;
}
static int no_xr10_copy(IMCmd *c, IMTexture *t) {
    if (!xr10_fmt(t->mtl_fmt)) return 0;
    snprintf(c->err, sizeof c->err, "a copy of texels in pixel format %d on the device timeline is not supported", t->mtl_fmt); return -1;
}
static VkBufferImageCopy image_copy(IMTexture *t, size_t off, size_t bpr, size_t bpi, int slice, int x, int y, int z, int w, int h, int d) {
    uint32_t rl = bpr ? (uint32_t)(bpr / (size_t)t->bpp) : 0, ih = bpr && bpi ? (uint32_t)(bpi / bpr) : 0;
    VkBufferImageCopy r = {off, rl, ih, {t->aspect, 0, (uint32_t)slice, 1}, {x, y, z}, {(uint32_t)w, (uint32_t)h, (uint32_t)d}}; return r;
}
int im_cmd_copy_buffer_to_texture(IMCmd *c, IMBuffer *b, size_t off, size_t bpr, size_t bpi, IMTexture *t, int slice, int x, int y, int z, int w, int h, int d) {
    if (no_xr10_copy(c, t)) return -1;
    VkBufferImageCopy r = image_copy(t, off, bpr, bpi, slice, x, y, z, w, h, d);
    full_barrier(c->cb); vkCmdCopyBufferToImage(c->cb, b->buf, t->img, VK_IMAGE_LAYOUT_GENERAL, 1, &r); full_barrier(c->cb); return 0;
}
int im_cmd_copy_texture_to_buffer(IMCmd *c, IMTexture *t, int slice, int x, int y, int z, int w, int h, int d, IMBuffer *b, size_t off, size_t bpr, size_t bpi) {
    if (no_xr10_copy(c, t)) return -1;
    VkBufferImageCopy r = image_copy(t, off, bpr, bpi, slice, x, y, z, w, h, d);
    full_barrier(c->cb); vkCmdCopyImageToBuffer(c->cb, t->img, VK_IMAGE_LAYOUT_GENERAL, b->buf, 1, &r); full_barrier(c->cb); return 0;
}
int im_cmd_copy_texture(IMCmd *c, IMTexture *s, int ss, int sx, int sy, int sz, int w, int h, int d, IMTexture *t, int ds, int dx, int dy, int dz) {
    if (s->mtl_fmt != t->mtl_fmt && (no_xr10_copy(c, s) || no_xr10_copy(c, t))) return -1;
    VkImageCopy r = {{s->aspect, 0, (uint32_t)ss, 1}, {sx, sy, sz}, {t->aspect, 0, (uint32_t)ds, 1}, {dx, dy, dz}, {(uint32_t)w, (uint32_t)h, (uint32_t)d}};
    full_barrier(c->cb); vkCmdCopyImage(c->cb, s->img, VK_IMAGE_LAYOUT_GENERAL, t->img, VK_IMAGE_LAYOUT_GENERAL, 1, &r); full_barrier(c->cb); return 0;
}

/* mo-4zvmmv: the depth resolve of a pass with a stencil attachment, in a pass of its own: a device can require the same resolve mode for depth and stencil, and Metal
 * resolves them on their own */
static void resolve_depth(IMCmd *c) {
    uint32_t layers = c->rate_count > 1 ? 1 : pass_layer_count(c);
    VkRenderingAttachmentInfo da = {VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO};
    da.imageView = attachment_view(c->pass_depth, layers); da.imageLayout = VK_IMAGE_LAYOUT_GENERAL; da.loadOp = VK_ATTACHMENT_LOAD_OP_LOAD; da.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
    da.resolveMode = (VkResolveModeFlagBits)c->dresolve_mode; da.resolveImageView = attachment_view(c->dresolve, layers); da.resolveImageLayout = VK_IMAGE_LAYOUT_GENERAL;
    VkRenderingInfo ri = {VK_STRUCTURE_TYPE_RENDERING_INFO}; ri.renderArea.extent = c->render_extent; ri.layerCount = layers; ri.pDepthAttachment = &da;
    vkCmdBeginRendering(c->cb, &ri);
    vkCmdEndRendering(c->cb);
    full_barrier(c->cb);
}

static int submit(IMCmd *c) {
    int rc = once_end(c->d, c->cb);
    c->cb = VK_NULL_HANDLE;
    if (rc) snprintf(c->err, sizeof c->err, "queue submit or wait failed%s", c->d->status == IM_DEVICE_TIMED_OUT ? " (timed out)" : c->d->status == IM_DEVICE_LOST ? " (device lost)" : "");
    return rc ? -1 : 0;
}
/* mo-4zvmmv: the visibility results of the pass that ended, in its buffer before any work after the pass: the commands so far run now, and the rest gets a new command buffer.
 * As in Metal, an offset that the pass used starts from 0. */
static void visibility_results(IMCmd *c) {
    if (!c->nvis || c->err[0]) return;
    int rc = submit(c);
    c->cb = once_begin(c->d);   /* also after an error: the caller can record on until it asks for it */
    if (rc) return;
    for (int add = 0; add < 2; add++) for (uint32_t i = 0; i < c->nvis; i++) {
        uint64_t n = 0, *to = (uint64_t *)((char *)c->vis->map + c->vis_query[i].offset);
        if (!add) { *to = 0; continue; }
        if (vkGetQueryPoolResults(c->d->dev, c->vis_pool[i / VIS_POOL], i % VIS_POOL, 1, sizeof n, &n, sizeof n, VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT) != VK_SUCCESS) {
            im_cmd_fail(c, "no visibility result"); return;
        }
        *to = c->vis_query[i].mode == 2 ? *to + n : *to | (n != 0);
    }
}

void im_cmd_render_end(IMCmd *c) {
    if (!c->in_pass) return;
    end_rendering(c);
    if (separate_stencil(c, c->stencil_home) && (c->stencil_store == 1 || c->stencil_store == 3)) copy_stencil(c, c->stencil_home, c->stencil);
    for (uint32_t layer = 0; layer < (c->rate_count > 1 ? c->rate_count : 1) && !c->err[0]; layer++) {
        if (c->rate_count > 1) {
            select_rate_layer(c, layer);
            c->render_extent = rate_layer_extent(c, layer);
        }
        if (c->stencil && c->dresolve && c->pass_depth && c->pass_depth->samples > 1) resolve_depth(c);
        for (int i = 0; i < 8 && !c->err[0]; i++) {
            IMTexture *src = i ? c->mrt[i] : c->target;
            IMTexture *dst = c->resolve[i];
            VkPipeline *pipeline = src && dst ? shader_resolve_pipeline(c, src, dst) : NULL;
            if (pipeline) dispatch_shader_resolve(c, src, dst, *pipeline);
        }
    }
    visibility_results(c); visibility_release(c); c->vis = NULL; c->vis_mode = 0;
    c->scissor_set = c->viewport_set = 0;
    clear_rate_map(c);
    c->tile_width = c->tile_height = c->tile_render_width = c->tile_render_height = 0;
    c->tile_pass_tgmem_len = 0;
    c->tile_pass_tgmem_buf = NULL;
    memset(c->tile_tgmem, 0, sizeof c->tile_tgmem);
    memset(c->tile_tgmem_off, 0, sizeof c->tile_tgmem_off);
    c->pass_layers = 0;
    c->tile = NULL;
    memset(c->mrt, 0, sizeof c->mrt); memset(c->resolve, 0, sizeof c->resolve); c->dresolve = NULL;
    c->stencil = NULL; c->stencil_home = NULL; c->stencil_test = 0; c->stencil_ref[0] = c->stencil_ref[1] = 0; c->cull = c->winding = 0;
}

static void release_rate_views(IMCmd *c) {
    while (c->rate_views) {
        RateView *view = c->rate_views;
        c->rate_views = view->next;
        im_texture_release(view->texture);
        free(view);
    }
}

int im_cmd_commit(IMCmd *c) {
    if (c->in_pass) im_cmd_render_end(c);
    if (c->err[0]) {
        if (c->cb) vkFreeCommandBuffers(c->d->dev, c->d->pool, 1, &c->cb);
        c->cb = VK_NULL_HANDLE;
        release_rate_views(c);
        return -1;
    }
    if (submit(c)) return -1;
    release_rate_views(c);
    if (c->visible_error && *(const uint32_t *)c->visible_error->map) {
        im_cmd_fail(c, "shader called an unbound visible function");
        return -1;
    }
    for (VisibleBinding *binding = c->visible_allocations; binding; binding = binding->next) {
        if (*(const uint32_t *)binding->payload->map) {
            im_cmd_fail(c, "visible function table call used an out-of-bounds, empty or incompatible slot");
            return -1;
        }
    }
    return 0;
}
const char *im_cmd_error(IMCmd *c) { return c->err[0] ? c->err : NULL; }
void im_cmd_release(IMCmd *c) {
    if (!c) return;
    clear_rate_map(c);
    for (int i = 0; i < c->nchunks; i++) im_buffer_release(c->chunks[i].b);
    free(c->chunks);
    visibility_release(c);
    if (c->cb) vkFreeCommandBuffers(c->d->dev, c->d->pool, 1, &c->cb);
    release_rate_views(c);
    im_buffer_release(c->inactive_visible_table);
    im_buffer_release(c->visible_error);
    im_buffer_release(c->safety_flags);
    while (c->visible_allocations) {
        VisibleBinding *binding = c->visible_allocations;
        c->visible_allocations = binding->next;
        im_buffer_release(binding->payload);
        free(binding);
    }
    for (size_t i = 0; i < c->ntransient_compute; i++) vkDestroyPipeline(c->d->dev, c->transient_compute[i], NULL);
    free(c->transient_compute);
    while (c->tile_tgmem_allocations) {
        TileTgmemBuf *node = c->tile_tgmem_allocations;
        c->tile_tgmem_allocations = node->next;
        if (c->d->status != IM_DEVICE_TIMED_OUT) im_buffer_release(node->buf);
        free(node);
    }
    while (c->tile_images) {
        TileImage *tile = c->tile_images;
        c->tile_images = tile->next;
        /* A timed-out submit can still reference the staging resources. */
        if (c->d->status == IM_DEVICE_TIMED_OUT) free(tile);
        else tile_image_release(c->d, tile);
    }
    free(c);
}
