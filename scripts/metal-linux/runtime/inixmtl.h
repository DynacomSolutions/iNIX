/* 4.INIX-598: a small Metal runtime over Vulkan (C core). The Swift module Metal (Metal.swift) wraps it with Metal's API names.
 * Libraries are translated by scripts/metal-linux/air2spv.py (AIR -> SPIR-V); see docs/research/inix-598-metal-on-linux.md for the model. */
#ifndef INIXMTL_H
#define INIXMTL_H
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct IMDevice IMDevice;
typedef struct IMBuffer IMBuffer;
typedef struct IMRateMap IMRateMap;
typedef struct IMTexture IMTexture;
typedef struct IMSampler IMSampler;
typedef struct IMLibrary IMLibrary;
typedef struct IMFunction IMFunction;
typedef struct IMCompute IMCompute;
typedef struct IMRender IMRender;
typedef struct IMCmd IMCmd;

enum { IM_STAGE_VERTEX = 0, IM_STAGE_FRAGMENT = 1, IM_STAGE_KERNEL = 2, IM_STAGE_OBJECT = 3, IM_STAGE_MESH = 4 };
/* MTLFunctionType raw values */
enum { IM_VISIBLE_MAX_ITEMS = 1024 };
enum { IM_FN_VERTEX = 1, IM_FN_FRAGMENT = 2, IM_FN_KERNEL = 3, IM_FN_VISIBLE = 5, IM_FN_MESH = 7, IM_FN_OBJECT = 8 };
/* MTLArgumentType raw values */
enum { IM_ARG_BUFFER = 0, IM_ARG_THREADGROUP = 1, IM_ARG_TEXTURE = 2, IM_ARG_SAMPLER = 3 };
/* im_device_status: a timed-out or lost device runs nothing more; the process should stop using the GPU and exit. INIX_MTL_FENCE_TIMEOUT_MS bounds each submit (default: no bound). */
enum { IM_DEVICE_OK = 0, IM_DEVICE_TIMED_OUT = 1, IM_DEVICE_LOST = 2 };

IMDevice *im_device_create(char *err, size_t errlen);
const char *im_device_name(IMDevice *d);
uint32_t im_device_subgroup_size(IMDevice *d);
int im_device_has_tile_shaders(IMDevice *d);
int im_device_has_simdgroup(IMDevice *d);
int im_device_has_simd_shuffle(IMDevice *d);
int im_device_has_mesh(IMDevice *d);
int im_device_has_coopmat(IMDevice *d);   /* 4.INIX-644: the device was created for the cooperative-matrix lowering (INIX_MTL_COOPMAT=1 and a 16x16x16 half tile) */
int im_device_status(IMDevice *d);
/* 4.INIX-649: the size of the bounds arena when INIX_MTL_BOUNDS is on (every buffer is placed in it and shader accesses are clamped into it), else 0. */
uint64_t im_device_bounds(IMDevice *d);

IMBuffer *im_buffer_create(IMDevice *d, size_t len, const void *init);
void *im_buffer_contents(IMBuffer *b);
size_t im_buffer_length(IMBuffer *b);
uint64_t im_buffer_address(IMBuffer *b);
void im_buffer_release(IMBuffer *b);

enum { IM_RATE_MAP_MAX_LAYERS = 2, IM_RATE_MAP_MAX_EXTENT = 16384 };
/* Counts and samples use horizontal then vertical order for each layer. */
IMRateMap *im_rate_map_create(uint32_t width, uint32_t height, uint32_t layers,
                              const uint32_t *counts, const float *samples, size_t sample_count);
void im_rate_map_release(IMRateMap *map);
size_t im_rate_map_parameter_size(const IMRateMap *map);
size_t im_rate_map_parameter_alignment(void);
int im_rate_map_copy_parameters(const IMRateMap *map, IMBuffer *buffer, size_t offset);
int im_rate_map_physical_size(const IMRateMap *map, uint32_t layer, uint32_t *width, uint32_t *height);
int im_rate_map_coordinates(const IMRateMap *map, uint32_t layer, int inverse, float *x, float *y);

/* format: MTLPixelFormat raw value; usage: MTLTextureUsage bits (1 read, 2 write, 4 render target) */
IMTexture *im_texture_create(IMDevice *d, int format, int width, int height, int usage, char *err, size_t errlen);
/* type: MTLTextureType raw value (2 2D, 3 2D array, 7 3D); depth for 3D, layers for 2D arrays */
IMTexture *im_texture_create_ex(IMDevice *d, int format, int type, int width, int height, int depth, int layers, int usage, char *err, size_t errlen);
/* 10.INIX-714: every MTLTextureType (0 1D, 1 1D array, 2 2D, 3 2D array, 4 2D multisample, 5 cube, 6 cube array, 7 3D, 8 2D multisample array), LEVELS mip levels, SAMPLES samples;
   layers is the array length (of cubes for a cube array). Slices count array layers and cube faces (face-major within each cube). */
IMTexture *im_texture_create_mip(IMDevice *d, int format, int type, int width, int height, int depth, int layers, int levels, int samples, int usage, char *err, size_t errlen);
/* a view in another (same-size) format or type over a range of levels and slices, with its own bindless index; it shares the texture's memory */
IMTexture *im_texture_view(IMTexture *t, int format, int type, int level0, int nlevels, int slice0, int nslices, char *err, size_t errlen);
/* Select the RGBA components of sampled and storage reads using Metal's swizzle enum values. */
int im_texture_set_swizzle(IMTexture *t, const uint8_t channels[4], char *err, size_t errlen);
int im_texture_replace_level(IMTexture *t, int level, int slice, int x, int y, int z, int w, int h, int d, const void *bytes, size_t bytes_per_row, size_t bytes_per_image);
int im_texture_get_level(IMTexture *t, int level, int slice, int x, int y, int z, int w, int h, int d, void *bytes, size_t bytes_per_row, size_t bytes_per_image);
int im_texture_replace_ex(IMTexture *t, int x, int y, int z, int w, int h, int d, int slice, const void *bytes, size_t bytes_per_row, size_t bytes_per_image);
int im_texture_get_ex(IMTexture *t, int x, int y, int z, int w, int h, int d, int slice, void *bytes, size_t bytes_per_row, size_t bytes_per_image);
int im_texture_replace(IMTexture *t, int x, int y, int w, int h, const void *bytes, size_t bytes_per_row);
int im_texture_get(IMTexture *t, int x, int y, int w, int h, void *bytes, size_t bytes_per_row);
uint32_t im_texture_index(IMTexture *t);
uint64_t im_texture_handle(IMTexture *t);   /* argument buffers use the index and format flags */
int im_texture_width(IMTexture *t);
int im_texture_height(IMTexture *t);
int im_texture_format(IMTexture *t);
void im_texture_release(IMTexture *t);

/* filters: 0 nearest 1 linear; address: MTLSamplerAddressMode raw (0 clampToEdge, 2 repeat, 3 mirrorRepeat, 4 clampToZero) */
IMSampler *im_sampler_create(IMDevice *d, int min_filter, int mag_filter, int mip_filter, int s, int t, int r, int normalized);
IMSampler *im_sampler_create_aniso(IMDevice *d, int minf, int magf, int mipf, int s, int t, int r, int normalized, int aniso);   /* 10.INIX-714 */
IMSampler *im_sampler_create_cmp(IMDevice *d, int minf, int magf, int mipf, int s, int t, int r, int normalized, int aniso, int cmp);   /* 10.INIX-717: cmp a VkCompareOp, -1 none */
uint32_t im_sampler_index(IMSampler *s);
void im_sampler_release(IMSampler *s);

IMLibrary *im_library_create(IMDevice *d, const void *data, size_t len, char *err, size_t errlen);
/* The host retains source libraries for stitching. Ordinary runtime callers need only SPIR-V. */
IMLibrary *im_library_create_stitch_source(IMDevice *d, const void *data, size_t len, char *err, size_t errlen);
/* graphs contains ngraphs little-endian graph records as specified by mtlwire.h.
 * Only AIR functions from the supplied descriptor function table can be called. */
IMLibrary *im_stitched_library_create(IMDevice *d, IMFunction *const *functions, uint32_t nfunctions,
                                     const void *graphs, size_t len, uint32_t ngraphs, char *err, size_t errlen);
int im_library_count(IMLibrary *l);
const char *im_library_name(IMLibrary *l, int i);
int im_library_type(IMLibrary *l, int i);                 /* MTLFunctionType raw value */
const char *im_library_refusal(IMLibrary *l, int i);      /* 10.INIX-710: why function i cannot run on this runtime, or NULL when it can */
int im_library_constant_count(IMLibrary *l, int i);
/* 10.INIX-715: function i's declared constants and vertex inputs as "fconst INDEX TYPE NAME" and "vattr LOCATION TYPE NAME" lines, refused or not */
int im_library_meta_count(IMLibrary *l, int i);
const char *im_library_meta(IMLibrary *l, int i, int k);
const char *im_library_constant(IMLibrary *l, int i, int k, uint32_t *index, const char **type);
/* Resolve a name from reflection or AIR metadata. len bounds the name field. */
int im_library_constant_index(IMLibrary *l, int i, const char *name, size_t len, uint32_t *index);
void im_library_release(IMLibrary *l);
void im_library_discard_stitch_data(IMLibrary *l);

typedef struct { uint32_t index; uint32_t bits; uint32_t bits1, bits2, bits3; } IMConstant;  /* bool as 0/1, float as its bits, int as is; a uint4 is bits then bits1-3 */
IMFunction *im_function_create(IMLibrary *l, const char *name, const IMConstant *values, int count, char *err, size_t errlen);
/* Compile a staged function with the selected stitched visible functions, preserving its constants. */
uint32_t im_device_visible_stages(IMDevice *d);
IMFunction *im_link_visible_stage(IMFunction *stage, IMFunction *const *functions, uint32_t count, char *err, size_t errlen);
IMFunction *im_stitch_stage(IMFunction *stage, IMFunction *const *functions, uint32_t nfunctions, char *err, size_t errlen);
int im_function_type(IMFunction *f);
const char *im_function_name(IMFunction *f);
void im_function_set_link_name(IMFunction *f, const char *name);
int im_function_argbuf_length(IMFunction *f, int slot);
enum { IM_ARGBUF_ENTRIES = 64 };
int im_function_argbuf_entry_count(IMFunction *f, int slot);
/* Return the byte offset for an entry index, or -1 if the entry does not exist. */
int im_function_argbuf_entry(IMFunction *f, int slot, int index, int *id, int *kind);
int im_function_argbuf_offset(IMFunction *f, int slot, int id, int *kind);   /* kind: 0 buffer 1 texture 2 sampler; -1 when unknown */
/* The function's resource arguments, in declaration order. kind: IM_ARG_*; slot: the [[buffer(n)]], [[texture(n)]], [[sampler(n)]] or [[threadgroup(n)]] index; size: a buffer's
 * AIR data size (0 when AIR gives none); access: a texture's sample, read, write or read_write; type and name: as AIR gives them ("-" when absent). Strings live as long as the library. */
int im_function_arg_count(IMFunction *f);
int im_function_arg(IMFunction *f, int i, int *kind, int *slot, int *size, const char **access, const char **type, const char **name);
/* 10.INIX-715: the struct members of the function's buffer arguments, depth first (depth 0: a member of the buffer's struct); count: array length (0: not an array), size: of one element */
int im_function_member_count(IMFunction *f);
int im_function_member(IMFunction *f, int i, int *slot, int *depth, int *off, int *size, int *count, const char **type, const char **name);
void im_function_release(IMFunction *f);
/* A linked stage releases its translated library with the last function reference. */
int im_function_owns_library(const IMFunction *f);

IMCompute *im_compute_create(IMDevice *d, IMFunction *f, char *err, size_t errlen);
/* 10.INIX-717: functions that call linked [[visible]] functions (air2spv.py `external NAME`). A pipeline that links any of those names (MTLLinkedFunctions) is refused:
   im_function_check_linked returns -1 with the reason; the _linked creators check every stage function first. */
int im_function_external_count(IMFunction *f);
const char *im_function_external(IMFunction *f, int i);
int im_function_check_linked(IMFunction *f, const char *const *names, int n, char *err, size_t errlen);
IMCompute *im_compute_create_linked(IMDevice *d, IMFunction *f, const char *const *linked, int nlinked, char *err, size_t errlen);
IMCompute *im_tile_create(IMDevice *d, IMFunction *f, uint32_t format, uint32_t samples,
                          int matches_size, char *err, size_t errlen);
uint32_t im_compute_max_threads(IMCompute *c);
void im_compute_release(IMCompute *c);

/* vertex+fragment (raster) or object(optional)+mesh+fragment; color_format: MTLPixelFormat */
IMRender *im_render_create(IMDevice *d, IMFunction *vertex, IMFunction *fragment, IMFunction *object, IMFunction *mesh, int color_format, int rasterize, char *err, size_t errlen);
IMRender *im_render_create_linked(IMDevice *d, IMFunction *vertex, IMFunction *fragment, IMFunction *object, IMFunction *mesh, int color_format, int rasterize,
                                  const char *const *linked, int nlinked, char *err, size_t errlen);   /* 10.INIX-717 */
void im_render_release(IMRender *r);
typedef struct { int set, enabled, rgb_op, alpha_op, src_rgb, dst_rgb, src_alpha, dst_alpha, mask; } IMBlend;   /* factors and operations are Metal's raw values; mask is Vulkan's R1 G2 B4 A8 */
void im_render_set_blend(IMRender *r, const IMBlend *b);
void im_render_set_attachment_blend(IMRender *r, int index, const IMBlend *b);
void im_render_set_vertex_attribute(IMRender *r, uint32_t location, int vk_format, uint32_t offset, uint32_t buffer);
void im_render_set_vertex_layout(IMRender *r, uint32_t buffer, uint32_t stride, int per_instance);
void im_cmd_set_vertex_buffer(IMCmd *c, int slot, IMBuffer *b, uint64_t offset);
int im_render_set_depth_format(IMRender *r, int format);
/* Tessellation (4.INIX-645). A post-tessellation vertex function reports its patch type (0 none, 1 triangle, 2 quad, MTLPatchType) and control points.
   im_render_set_tessellation takes MTLTessellationPartitionMode, MTLWinding, MTLTessellationFactorStepFunction and the maximum factor; returns -1 for a pipeline without one. */
int im_function_patch(IMFunction *f, int *control_points);
int im_render_set_tessellation(IMRender *r, int partition, int winding, int step, float max_factor);

IMCmd *im_cmd_create(IMDevice *d);
void im_cmd_set_compute(IMCmd *c, IMCompute *p);
void im_cmd_set_buffer(IMCmd *c, int stage, int slot, uint64_t address);
int im_cmd_set_visible_table(IMCmd *c, int stage, int slot, const IMFunction *owner,
                             const uint32_t *ordinals, uint32_t count);
void im_cmd_set_bytes(IMCmd *c, int stage, int slot, const void *bytes, size_t len);
void im_cmd_set_texture(IMCmd *c, int stage, int slot, uint32_t index);
void im_cmd_set_sampler(IMCmd *c, int stage, int slot, uint32_t index);
void im_cmd_set_tgmem(IMCmd *c, int slot, uint32_t len);
int im_cmd_set_tile_tgmem(IMCmd *c, int slot, uint32_t len, uint32_t offset);
/* For functions translated with INIX_AIR_LOOP_LIMIT, INIX_AIR_CONTAIN or INIX_AIR_BOUNDS=2 (see air2spv.py): flags is the address of two words the function may set, window the base of its memory window. */
void im_cmd_set_safety(IMCmd *c, uint64_t flags, uint64_t window);
/* threads != 0: (gx, gy, gz) counts threads (dispatchThreads); else threadgroups */
/* 10.INIX-717: indirect dispatch and draws; the argument layouts are Metal's (MTLDispatchThreadgroupsIndirectArguments, MTLDraw[Indexed]PrimitivesIndirectArguments) */
/* Applies to following compute dispatches until the next size change in this command. */
int im_cmd_set_imageblock_size(IMCmd *c, uint32_t width, uint32_t height);
int im_cmd_dispatch_indirect(IMCmd *c, IMBuffer *args, uint64_t offset, uint32_t tx, uint32_t ty, uint32_t tz);
int im_cmd_draw_indirect(IMCmd *c, int prim, IMBuffer *args, uint64_t offset);
int im_cmd_draw_indexed_indirect(IMCmd *c, int prim, int type32, IMBuffer *ib, uint64_t ib_offset, IMBuffer *args, uint64_t offset);
int im_cmd_dispatch(IMCmd *c, uint32_t gx, uint32_t gy, uint32_t gz, uint32_t tx, uint32_t ty, uint32_t tz, int threads);
int im_cmd_render_begin(IMCmd *c, IMTexture *target, int load_action, int store_action, const double clear[4]);
/* Configure the next render pass layer count (default 1) for non-rate-map layered passes. */
int im_cmd_render_set_layers(IMCmd *c, uint32_t layers);
/* Configure the next render pass for tile dispatch. Zero render dimensions use the attachment extent. */
int im_cmd_render_set_tile_size(IMCmd *c, uint32_t width, uint32_t height,
                                uint32_t render_width, uint32_t render_height);
/* Configure per-tile persistent threadgroup memory length for the next render pass. */
int im_cmd_render_set_tile_tgmem_length(IMCmd *c, uint32_t length);
void im_cmd_set_tile(IMCmd *c, IMCompute *p);
int im_cmd_dispatch_tile(IMCmd *c, uint32_t tx, uint32_t ty, uint32_t tz);
void im_cmd_set_render(IMCmd *c, IMRender *r);
/* prim: MTLPrimitiveType raw (0 point 1 line 2 lineStrip 3 triangle 4 triangleStrip) */
int im_cmd_draw(IMCmd *c, int prim, uint32_t start, uint32_t count, uint32_t instances, uint32_t base_instance);
/* 10.INIX-710: indexed draw; type32 1 for uint32 indices, 0 for uint16 */
int im_cmd_draw_indexed(IMCmd *c, int prim, uint32_t count, int type32, IMBuffer *ib, uint64_t offset, uint32_t instances, int32_t base_vertex, uint32_t base_instance);
void im_cmd_set_tessellation_factor_buffer(IMCmd *c, IMBuffer *b, uint64_t offset, uint32_t instance_stride);
void im_cmd_fail(IMCmd *c, const char *message);   /* the command buffer fails at commit with MESSAGE (the first one wins) */
int im_cmd_draw_patches(IMCmd *c, uint32_t control_points, uint32_t patch_start, uint32_t patch_count, uint32_t instances, uint32_t base_instance);
int im_cmd_draw_mesh(IMCmd *c, uint32_t gx, uint32_t gy, uint32_t gz, uint32_t ox, uint32_t oy, uint32_t oz, uint32_t mx, uint32_t my, uint32_t mz);
void im_cmd_render_end(IMCmd *c);
/* 10.INIX-714: colour attachment INDEX (1-7) of the next pass (load/store actions as im_cmd_render_begin); the pass ends with them. Attachment 0 may then be NULL. */
void im_cmd_render_set_color(IMCmd *c, int index, IMTexture *t, int load_action, int store_action, const double clear[4]);
/* 10.INIX-717: resolve texture of multisample colour attachment INDEX (0-7) of the next pass */
/* Use a single-level 2D view to resolve into a specific colour mip and slice. */
void im_cmd_render_set_resolve(IMCmd *c, int index, IMTexture *t);
/* 10.INIX-719: the depth resolve texture of the next pass's multisample depth attachment; FILTER is MTLMultisampleDepthResolveFilter (0 sample 0, 1 min, 2 max). -1 when the device lacks it. */
int im_cmd_render_set_depth_resolve(IMCmd *c, IMTexture *t, int filter);
int im_cmd_render_begin_depth(IMCmd *c, IMTexture *target, int load_action, int store_action, const double clear[4], IMTexture *depth, int depth_load, int depth_store, double clear_depth);
void im_cmd_set_depth_state(IMCmd *c, int compare, int write);
/* mo-4zvmmv: the stencil attachment of the next pass, as a render pass descriptor's stencilAttachment (the actions as in im_cmd_render_begin): a texture in pixel format 253 or
 * the pass's depth texture in format 260. With a depth attachment beside a 253 texture both must have one size and sample count, and the depth format must be 252 or 260. */
void im_cmd_render_set_stencil(IMCmd *c, IMTexture *t, int load_action, int store_action, uint32_t clear);
/* the stencil half of an MTLDepthStencilDescriptor, with Metal's numbers, for the draws that follow in the pass; NULL switches the test off, as at the start of each pass.
 * Metal's reference value is 0 at the start of a pass. */
typedef struct { int compare, fail, depth_fail, pass; uint32_t read_mask, write_mask; } IMStencil;
void im_cmd_set_stencil_state(IMCmd *c, const IMStencil *front, const IMStencil *back);
void im_cmd_set_stencil_reference(IMCmd *c, uint32_t front, uint32_t back);
/* an MTLCullMode and an MTLWinding for the draws that follow in the pass; a pass starts with no culling and clockwise front faces */
void im_cmd_set_cull(IMCmd *c, int mode, int winding);
/* the visibilityResultBuffer of the next pass; NULL for none */
void im_cmd_render_set_visibility(IMCmd *c, IMBuffer *b);
/* setVisibilityResultMode:offset: with an MTLVisibilityResultMode (0 off, 1 boolean, 2 counting). The 64-bit result is in the buffer for all work after the pass; draws that use
 * the same offset in one pass count together. */
void im_cmd_set_visibility(IMCmd *c, int mode, uint64_t offset);
/* Bind a map to the next single-layer render pass. NULL clears it.
 * The data entry point takes the parameter buffer format, copied before return. */
int im_cmd_render_set_rate_map(IMCmd *c, const IMRateMap *map, uint32_t layer);
int im_cmd_render_set_rate_map_data(IMCmd *c, const void *data, size_t length, uint32_t layer);
int im_cmd_render_set_rate_map_layers(IMCmd *c, const IMRateMap *map, uint32_t count);
int im_cmd_render_set_rate_map_layers_data(IMCmd *c, const void *data, size_t length, uint32_t count);
/* The viewport uses screen coordinates. The scissor tests physical fragments. */
void im_cmd_set_viewport(IMCmd *c, double x, double y, double width, double height, double near, double far);
void im_cmd_set_scissor(IMCmd *c, uint32_t x, uint32_t y, uint32_t width, uint32_t height);
void im_cmd_set_blend_color(IMCmd *c, float r, float g, float b, float a);
int im_cmd_copy_buffer(IMCmd *c, IMBuffer *src, size_t src_off, IMBuffer *dst, size_t dst_off, size_t n);
int im_cmd_fill_buffer(IMCmd *c, IMBuffer *b, size_t off, size_t n, int value);
int im_cmd_copy_buffer_to_texture(IMCmd *c, IMBuffer *b, size_t off, size_t bpr, size_t bpi, IMTexture *t, int slice, int x, int y, int z, int w, int h, int d);
int im_cmd_copy_texture_to_buffer(IMCmd *c, IMTexture *t, int slice, int x, int y, int z, int w, int h, int d, IMBuffer *b, size_t off, size_t bpr, size_t bpi);
int im_cmd_copy_texture(IMCmd *c, IMTexture *s, int ss, int sx, int sy, int sz, int w, int h, int d, IMTexture *t, int ds, int dx, int dy, int dz);
int im_cmd_commit(IMCmd *c);          /* submits and waits; returns 0 on success */
const char *im_cmd_error(IMCmd *c);   /* first recording or execution error, or NULL */
void im_cmd_release(IMCmd *c);

#ifdef __cplusplus
}
#endif
#endif
