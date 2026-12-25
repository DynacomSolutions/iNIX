/* 10.INIX-692: softmtl, a software Metal device for Darwin processes under dxrun.
 *
 * Under dxrun there is no IOAccelerator service, so Metal finds no device: MTLCreateSystemDefaultDevice returns nil and CoreRE (RealityKit's
 * engine) stops at its own trap before any entity is read (docs/research/inix-680-realitytool-dxrun.md section 6). This library is loaded
 * with DYLD_INSERT_LIBRARIES and interposes the three public device entry points (MTLCreateSystemDefaultDevice, MTLCopyAllDevices,
 * MTLCopyAllDevicesWithObserver) with a device written here against the public Metal headers only.
 *
 * What it is: an honest CPU device. Buffers and textures are host memory; blit commands (copies, fills) run on the CPU when their command
 * buffer is committed; libraries keep their metallib bytes and list the function names from the metallib's function list; pipeline,
 * sampler and depth-stencil states keep their descriptors. Compute dispatches and draws are recorded but NOT executed: the device has no
 * shader execution (the 4.INIX-598 Vulkan path runs on the Linux side and is not bridged into dxrun), and every committed command buffer
 * that held one says so on stderr ("softmtl: not executed ..."), so no caller can mistake skipped GPU work for a result.
 *
 * Any message the classes here do not implement is answered with zero or nil and logged as "softmtl: miss CLASS SELECTOR", so the set of
 * Metal calls a program needs is observable.
 *
 * Built by build.sh with the host clang against the macOS SDK; no Apple binary is read beyond linking against the SDK's .tbd stubs.
 * INIX_SOFTMTL_TRACE=1 logs every call that reaches an implemented method of the device.
 */
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <IOSurface/IOSurfaceRef.h>
#import <objc/runtime.h>
#include <TargetConditionals.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdatomic.h>
#include <dlfcn.h>
#include <math.h>
#include <pthread.h>
#include <mach/mach.h>
#include <os/os_sync_wait_on_address.h>
#include <time.h>
#include <xpc/xpc.h>
#include "bridge.h"
#include "surface_order.h"
#include "../../metal-linux/runtime/rate_map.h"
#include "../iosurf/surface_sync.h"

static int trace = -1;
static int tracing(void) { if (trace < 0) { const char *v = getenv("INIX_SOFTMTL_TRACE"); trace = v && *v && *v != '0'; } return trace; }
#define TRACE(...) do { if (tracing()) { fprintf(stderr, "softmtl: " __VA_ARGS__); fputc('\n', stderr); } } while (0)

/* ------------------------------------------------------------------------------------------------------------------------------------ */
/* Base class: label, device, and the logged zero answer for anything not implemented. */

@interface INXObj : NSObject { @public id _device; NSString *_label; uint32_t _rid; NSString *_gpuerr; }   /* _rid: the object on mtlhost (10.INIX-710), _gpuerr: why it has none */
+ (Protocol *)proto;
@end

/* mo-4zvmmv: Metal's private protocols are named after the public one they extend (MTLDevice, MTLDeviceSPI), and a Swift caller casts to them: visionOS's
 * backboardd stops at `device as! MTLDeviceSPI`. Every class here answers any message of them (a miss is logged and gives zero), so it says yes to that name. */
static BOOL is_spi_of(Protocol *p, Protocol *pub)
{
    const char *a = protocol_getName(p), *b = protocol_getName(pub); size_t n = strlen(b);
    return !strncmp(a, b, n) && !strcmp(a + n, "SPI");
}

@implementation INXObj
+ (Protocol *)proto { return @protocol(NSObject); }
- (id)device { return _device; }
- (NSString *)label { return _label; }
- (void)setLabel:(NSString *)l { _label = [l copy]; }
- (NSMethodSignature *)methodSignatureForSelector:(SEL)s
{
    NSMethodSignature *m = [super methodSignatureForSelector:s];
    if (m) return m;
    Protocol *p = [[self class] proto];
    for (int req = 1; req >= 0; req--) {
        struct objc_method_description d = protocol_getMethodDescription(p, s, req, YES);
        if (d.types) return [NSMethodSignature signatureWithObjCTypes:d.types];
    }
    fprintf(stderr, "softmtl: miss %s %s (not in %s)\n", class_getName([self class]), sel_getName(s), protocol_getName(p));
    return [NSMethodSignature signatureWithObjCTypes:"@@:"];
}
- (void)forwardInvocation:(NSInvocation *)inv
{
    fprintf(stderr, "softmtl: miss %s %s\n", class_getName([self class]), sel_getName(inv.selector));
    NSUInteger n = inv.methodSignature.methodReturnLength;
    if (n) { void *z = calloc(1, n < 16 ? 16 : n); [inv setReturnValue:z]; free(z); }
}
- (BOOL)conformsToProtocol:(Protocol *)p { return protocol_conformsToProtocol([[self class] proto], p) || is_spi_of(p, [[self class] proto]) || [super conformsToProtocol:p]; }
- (BOOL)respondsToSelector:(SEL)s   /* 10.INIX-715: INIX_SOFTMTL_TRACE logs the selectors a caller checks for and this object does not answer */
{
    BOOL r = [super respondsToSelector:s];
    if (!r) TRACE("no %s %s", class_getName([self class]), sel_getName(s));
    return r;
}
@end

/* ------------------------------------------------------------------------------------------------------------------------------------ */
/* Pixel formats: bytes per block and block size, for the formats a texture upload can name. */

static NSUInteger levels_dim(NSUInteger v, NSUInteger l) { v >>= l; return v ? v : 1; }

struct pf { unsigned bytes, bw, bh; };
static struct pf pixfmt_k(MTLPixelFormat f, BOOL *known)
{
    *known = YES;
    switch (f) {
    case MTLPixelFormatA8Unorm: case MTLPixelFormatR8Unorm: case MTLPixelFormatR8Unorm_sRGB: case MTLPixelFormatR8Snorm:
    case MTLPixelFormatR8Uint: case MTLPixelFormatR8Sint: case MTLPixelFormatStencil8: return (struct pf){ 1, 1, 1 };
    case MTLPixelFormatR16Unorm: case MTLPixelFormatR16Snorm: case MTLPixelFormatR16Uint: case MTLPixelFormatR16Sint: case MTLPixelFormatR16Float:
    case MTLPixelFormatRG8Unorm: case MTLPixelFormatRG8Unorm_sRGB: case MTLPixelFormatRG8Snorm: case MTLPixelFormatRG8Uint: case MTLPixelFormatRG8Sint:
    case MTLPixelFormatB5G6R5Unorm: case MTLPixelFormatA1BGR5Unorm: case MTLPixelFormatABGR4Unorm: case MTLPixelFormatBGR5A1Unorm:
    case MTLPixelFormatDepth16Unorm: return (struct pf){ 2, 1, 1 };
    case MTLPixelFormatR32Uint: case MTLPixelFormatR32Sint: case MTLPixelFormatR32Float: case MTLPixelFormatRG16Unorm: case MTLPixelFormatRG16Snorm:
    case MTLPixelFormatRG16Uint: case MTLPixelFormatRG16Sint: case MTLPixelFormatRG16Float: case MTLPixelFormatRGBA8Unorm:
    case MTLPixelFormatRGBA8Unorm_sRGB: case MTLPixelFormatRGBA8Snorm: case MTLPixelFormatRGBA8Uint: case MTLPixelFormatRGBA8Sint:
    case MTLPixelFormatBGRA8Unorm: case MTLPixelFormatBGRA8Unorm_sRGB: case MTLPixelFormatRGB10A2Unorm: case MTLPixelFormatRGB10A2Uint:
    case MTLPixelFormatRG11B10Float: case MTLPixelFormatRGB9E5Float: case MTLPixelFormatBGR10A2Unorm: case MTLPixelFormatDepth32Float:
#if TARGET_OS_OSX
    case MTLPixelFormatDepth24Unorm_Stencil8:
#endif
        return (struct pf){ 4, 1, 1 };
    case MTLPixelFormatRG32Uint: case MTLPixelFormatRG32Sint: case MTLPixelFormatRG32Float: case MTLPixelFormatRGBA16Unorm:
    case MTLPixelFormatRGBA16Snorm: case MTLPixelFormatRGBA16Uint: case MTLPixelFormatRGBA16Sint: case MTLPixelFormatRGBA16Float:
    case MTLPixelFormatBGRA10_XR: case MTLPixelFormatBGRA10_XR_sRGB:   /* mo-4zvmmv */
    case MTLPixelFormatDepth32Float_Stencil8: return (struct pf){ 8, 1, 1 };
    case MTLPixelFormatRGBA32Uint: case MTLPixelFormatRGBA32Sint: case MTLPixelFormatRGBA32Float: return (struct pf){ 16, 1, 1 };
#if TARGET_OS_OSX
    case MTLPixelFormatBC1_RGBA: case MTLPixelFormatBC1_RGBA_sRGB: case MTLPixelFormatBC4_RUnorm: case MTLPixelFormatBC4_RSnorm:
#endif
    case MTLPixelFormatEAC_R11Unorm: case MTLPixelFormatEAC_R11Snorm: case MTLPixelFormatETC2_RGB8: case MTLPixelFormatETC2_RGB8_sRGB:
    case MTLPixelFormatETC2_RGB8A1: case MTLPixelFormatETC2_RGB8A1_sRGB: return (struct pf){ 8, 4, 4 };
#if TARGET_OS_OSX
    case MTLPixelFormatBC2_RGBA: case MTLPixelFormatBC2_RGBA_sRGB: case MTLPixelFormatBC3_RGBA: case MTLPixelFormatBC3_RGBA_sRGB:
    case MTLPixelFormatBC5_RGUnorm: case MTLPixelFormatBC5_RGSnorm: case MTLPixelFormatBC6H_RGBFloat: case MTLPixelFormatBC6H_RGBUfloat:
    case MTLPixelFormatBC7_RGBAUnorm: case MTLPixelFormatBC7_RGBAUnorm_sRGB:
#endif
    case MTLPixelFormatEAC_RG11Unorm: case MTLPixelFormatEAC_RG11Snorm:
    case MTLPixelFormatEAC_RGBA8: case MTLPixelFormatEAC_RGBA8_sRGB: return (struct pf){ 16, 4, 4 };
    case MTLPixelFormatASTC_4x4_LDR: case MTLPixelFormatASTC_4x4_sRGB: case MTLPixelFormatASTC_4x4_HDR: return (struct pf){ 16, 4, 4 };
    case MTLPixelFormatASTC_5x4_LDR: case MTLPixelFormatASTC_5x4_sRGB: case MTLPixelFormatASTC_5x4_HDR: return (struct pf){ 16, 5, 4 };
    case MTLPixelFormatASTC_5x5_LDR: case MTLPixelFormatASTC_5x5_sRGB: case MTLPixelFormatASTC_5x5_HDR: return (struct pf){ 16, 5, 5 };
    case MTLPixelFormatASTC_6x5_LDR: case MTLPixelFormatASTC_6x5_sRGB: case MTLPixelFormatASTC_6x5_HDR: return (struct pf){ 16, 6, 5 };
    case MTLPixelFormatASTC_6x6_LDR: case MTLPixelFormatASTC_6x6_sRGB: case MTLPixelFormatASTC_6x6_HDR: return (struct pf){ 16, 6, 6 };
    case MTLPixelFormatASTC_8x5_LDR: case MTLPixelFormatASTC_8x5_sRGB: case MTLPixelFormatASTC_8x5_HDR: return (struct pf){ 16, 8, 5 };
    case MTLPixelFormatASTC_8x6_LDR: case MTLPixelFormatASTC_8x6_sRGB: case MTLPixelFormatASTC_8x6_HDR: return (struct pf){ 16, 8, 6 };
    case MTLPixelFormatASTC_8x8_LDR: case MTLPixelFormatASTC_8x8_sRGB: case MTLPixelFormatASTC_8x8_HDR: return (struct pf){ 16, 8, 8 };
    case MTLPixelFormatASTC_10x5_LDR: case MTLPixelFormatASTC_10x5_sRGB: case MTLPixelFormatASTC_10x5_HDR: return (struct pf){ 16, 10, 5 };
    case MTLPixelFormatASTC_10x6_LDR: case MTLPixelFormatASTC_10x6_sRGB: case MTLPixelFormatASTC_10x6_HDR: return (struct pf){ 16, 10, 6 };
    case MTLPixelFormatASTC_10x8_LDR: case MTLPixelFormatASTC_10x8_sRGB: case MTLPixelFormatASTC_10x8_HDR: return (struct pf){ 16, 10, 8 };
    case MTLPixelFormatASTC_10x10_LDR: case MTLPixelFormatASTC_10x10_sRGB: case MTLPixelFormatASTC_10x10_HDR: return (struct pf){ 16, 10, 10 };
    case MTLPixelFormatASTC_12x10_LDR: case MTLPixelFormatASTC_12x10_sRGB: case MTLPixelFormatASTC_12x10_HDR: return (struct pf){ 16, 12, 10 };
    case MTLPixelFormatASTC_12x12_LDR: case MTLPixelFormatASTC_12x12_sRGB: case MTLPixelFormatASTC_12x12_HDR: return (struct pf){ 16, 12, 12 };
    default: *known = NO; return (struct pf){ 16, 1, 1 };
    }
}
static struct pf pixfmt(MTLPixelFormat f)
{
    BOOL k; struct pf p = pixfmt_k(f, &k);
    if (!k) fprintf(stderr, "softmtl: pixel format %lu has no size here; taken as 16 bytes per pixel\n", (unsigned long)f);
    return p;
}
/* CoreRE continues when softmtl refuses private format 500. Returning a texture makes MPS assert (see inix-715-realitykit-render.md). */
/* 10.INIX-715: INIX_SOFTMTL_YES=a,b,...: answer these device capabilities YES as the Mac does (barycentric, samplepositions, ratemap, amplification,
 * layered), for finding which of them CoreRE's choices depend on; this runtime does not carry them out */
static BOOL yes_env(const char *what) { const char *v = getenv("INIX_SOFTMTL_YES"); return v && strstr(v, what) != NULL; }
static BOOL refuse_format(MTLPixelFormat format)
{
    BOOL k; pixfmt_k(format, &k);
    const char *acc = getenv("INIX_SOFTMTL_ACCEPT_FORMATS");   /* experiment: these unknown formats get a texture (with no host texture) */
    if (!k && format != 500 && acc) { char want[16]; snprintf(want, sizeof want, "%lu", (unsigned long)format);
        for (const char *q = acc; (q = strstr(q, want)); q++) if ((q == acc || q[-1] == ',') && (q[strlen(want)] == ',' || !q[strlen(want)])) { TRACE("accepted: pixel format %s", want); return NO; } }
    if (!k) TRACE("refused: a texture of pixel format %lu", (unsigned long)format);
    return !k;
}

/* ------------------------------------------------------------------------------------------------------------------------------------ */
/* Buffers */

static _Atomic unsigned long long allocated;

@class INXBuffer;
@interface INXTexture : INXObj <MTLTexture> {
@public MTLTextureDescriptor *_d; NSMutableArray<NSMutableData *> *_planes; INXBuffer *_buffer; NSUInteger _offset, _bpr; INXTexture *_parent; uint64_t _gpu_handle;
    NSUInteger _lv0, _sl0, _plv;   /* 10.INIX-714: a view's first level and slice in the root texture, and the root's level count (plane indexing) */
    IOSurfaceRef _iosurface; NSUInteger _iosurfacePlane;   /* 14.INIX-817: IOSurface-backed texture (synced on CPU read/write and GPU bridge runs) */
    IOSurfaceRef _shared;   /* mo-4zvmmv: the memory of a texture that other processes can open; _planes are windows of it */
    INXTexture *_alias; __weak INXTexture *_original;   /* mo-4zvmmv: a root's host texture in the other BGRA10_XR format, and the root of such a texture (tex_alias) */
}
- (instancetype)initWithDevice:(id)dev descriptor:(MTLTextureDescriptor *)d;
- (instancetype)initWithDevice:(id)dev sharedDescriptor:(MTLTextureDescriptor *)d;
- (instancetype)initWithDevice:(id)dev sharedSurface:(IOSurfaceRef)surface;
- (instancetype)initWithDevice:(id)dev descriptor:(MTLTextureDescriptor *)d iosurface:(IOSurfaceRef)surface plane:(NSUInteger)plane;
- (NSMutableData *)plane:(NSUInteger)level slice:(NSUInteger)slice;
- (BOOL)writeRegion:(MTLRegion)r level:(NSUInteger)level slice:(NSUInteger)slice
              bytes:(const void *)src row:(NSUInteger)bpr image:(NSUInteger)bpi rebuild:(BOOL)rebuild;
@end
@class INXHeap;

@interface INXBuffer : INXObj <MTLBuffer> { @public void *_bytes; NSUInteger _length; MTLResourceOptions _opts; void (^_dealloc)(void *, NSUInteger); BOOL _owned; uint64_t _gaddr; }
@end
@implementation INXBuffer
+ (Protocol *)proto { return @protocol(MTLBuffer); }
- (void)dealloc
{
    smb_free(0, _rid);
    if (_owned) { free(_bytes); atomic_fetch_sub(&allocated, _length); }
    else if (_dealloc) _dealloc(_bytes, _length);
}
- (NSUInteger)length { return _length; }
- (void *)contents { return _bytes; }
- (void)didModifyRange:(NSRange)r { }
- (MTLGPUAddress)gpuAddress { return _rid ? _gaddr : (MTLGPUAddress)(uintptr_t)_bytes; }   /* with the bridge: the Vulkan device address on mtlhost */
- (MTLResourceOptions)resourceOptions { return _opts; }
- (MTLStorageMode)storageMode { return (MTLStorageMode)((_opts & MTLResourceStorageModeMask) >> MTLResourceStorageModeShift); }
- (MTLCPUCacheMode)cpuCacheMode { return (MTLCPUCacheMode)(_opts & MTLResourceCPUCacheModeMask); }
- (MTLHazardTrackingMode)hazardTrackingMode { return (MTLHazardTrackingMode)((_opts & MTLResourceHazardTrackingModeMask) >> MTLResourceHazardTrackingModeShift); }
- (NSUInteger)allocatedSize { return _length; }
- (id<MTLHeap>)heap { return nil; }
- (NSUInteger)heapOffset { return 0; }
- (MTLPurgeableState)setPurgeableState:(MTLPurgeableState)s { return MTLPurgeableStateNonVolatile; }
- (void)makeAliasable { }
- (BOOL)isAliasable { return NO; }
- (void)addDebugMarker:(NSString *)m range:(NSRange)r { }
- (void)removeAllDebugMarkers { }
#if TARGET_OS_OSX && __MAC_OS_X_VERSION_MAX_ALLOWED >= 260000
- (MTLBufferSparseTier)sparseBufferTier { return MTLBufferSparseTierNone; }
#endif
- (id<MTLTexture>)newTextureWithDescriptor:(MTLTextureDescriptor *)d offset:(NSUInteger)off bytesPerRow:(NSUInteger)bpr
{
    BOOL textureBuffer = d.textureType == MTLTextureTypeTextureBuffer;
    NSUInteger alignment = textureBuffer ? [_device minimumTextureBufferAlignmentForPixelFormat:d.pixelFormat]
                                         : [_device minimumLinearTextureAlignmentForPixelFormat:d.pixelFormat];
    struct pf p = pixfmt(d.pixelFormat);
    if (!_bytes || (d.textureType != MTLTextureType2D && !textureBuffer) ||
        (textureBuffer && d.height != 1) || off % alignment || bpr % alignment ||
        d.mipmapLevelCount != 1 || d.sampleCount != 1 ||
        d.arrayLength != 1 || d.depth != 1 || !d.width || !d.height || !p.bytes ||
        p.bw != 1 || p.bh != 1 || !bpr || d.width > bpr / p.bytes ||
        off > _length || d.width * p.bytes > _length - off ||
        d.height - 1 > (_length - off - d.width * p.bytes) / bpr) return nil;
    INXTexture *t = [[INXTexture alloc] initWithDevice:_device descriptor:d];
    if (!t) return nil;
    t->_buffer = self; t->_offset = off; t->_bpr = bpr;
    TRACE("buffer-backed texture %u offset %lu row stride %lu", t->_rid, off, bpr);
    return t;
}
@end

/* ------------------------------------------------------------------------------------------------------------------------------------ */
/* Textures: one host allocation per (slice, level), rows packed. */



/* 10.INIX-710, 10.INIX-714: the texture on mtlhost: every type but multisample, every mip level. A view is its own host texture over the root's memory
 * (newTextureViewWithPixelFormat:...); if the host refuses it, a view that keeps its parent's pixel format, type and ranges runs as the parent. */
static INXTexture *tex_root(INXTexture *t) { while (t && t->_parent) t = t->_parent; return t; }
/* mo-4zvmmv: BGRA10_XR and BGRA10_XR_sRGB have the same bits, but the host keeps the colours that the bits stand for, so its image of one cannot be viewed as the other. A view in
 * the other format is a view of a second host texture of the same planes, the root's alias. CoreAnimation draws the layers of a visionOS app through such views. The samples of a
 * multisample texture are on the host only, so it has no alias. */
static BOOL xr10(MTLPixelFormat f) { return f == MTLPixelFormatBGRA10_XR || f == MTLPixelFormatBGRA10_XR_sRGB; }
static void gpu_newtex(INXTexture *t);
static void tex_alias(INXTexture *root, MTLPixelFormat f)
{
    if (!smb_on() || root->_d.pixelFormat == f || !xr10(f) || !xr10(root->_d.pixelFormat) || root->_d.sampleCount > 1) return;
    @synchronized (root) {
        if (root->_alias) return;
        INXTexture *a = [INXTexture new]; a->_device = root->_device; a->_d = [root->_d copy]; a->_d.pixelFormat = f;
        a->_planes = root->_planes; a->_plv = root->_plv; a->_buffer = root->_buffer; a->_offset = root->_offset; a->_bpr = root->_bpr;
        if (root->_iosurface) { a->_iosurface = (IOSurfaceRef)CFRetain(root->_iosurface); a->_iosurfacePlane = root->_iosurfacePlane; }
        if (root->_shared) a->_shared = (IOSurfaceRef)CFRetain(root->_shared);
        gpu_newtex(a);
        a->_original = root; root->_alias = a;
    }
}
/* the texture whose contents a run sends for T: its root, or the root's alias */
static INXTexture *tex_host(INXTexture *t)
{
    INXTexture *root = tex_root(t);
    return root && root->_alias && root->_alias->_d.pixelFormat == t->_d.pixelFormat ? root->_alias : root;
}
/* The bridge sends packed rows and returns buffers before textures. */
static void buffer_texture_transfer(INXTexture *t, const uint8_t *readback)
{
    if (!t->_buffer) return;
    NSMutableData *plane = [t plane:0 slice:0];
    NSUInteger texel = pixfmt(t->_d.pixelFormat).bytes;
    NSUInteger row = t->_d.width * texel;
    uint8_t *packed = plane.mutableBytes;
    uint8_t *backing = (uint8_t *)t->_buffer->_bytes + t->_offset;
    for (NSUInteger y = 0; y < t->_d.height; y++) {
        uint8_t *uploaded = packed + y * row;
        uint8_t *local = backing + y * t->_bpr;
        if (!readback) {
            memcpy(uploaded, local, row);
            continue;
        }
        const uint8_t *result = readback + y * row;
        if (!memcmp(uploaded, result, row)) continue;
        // Preserve writes from the buffer readback to other texels in this row.
        for (NSUInteger x = 0; x < row; x += texel)
            if (memcmp(uploaded + x, result + x, texel))
                memcpy(local + x, result + x, texel);
    }
}

static NSUInteger tex_slices(MTLTextureDescriptor *d) { return d.textureType == MTLTextureTypeCube || d.textureType == MTLTextureTypeCubeArray ? 6 * d.arrayLength : d.arrayLength; }
static void gpu_newtex(INXTexture *t)
{
    if (!smb_on()) return;
    MTLTextureDescriptor *d = t->_d;
    /* The host owns the samples of multisample textures and their views. */
    BOOL multisample = d.textureType == MTLTextureType2DMultisample || d.textureType == MTLTextureType2DMultisampleArray;
    if ((d.sampleCount > 1) != multisample || (multisample && d.mipmapLevelCount > 1)) {
        t->_gpuerr = @"multisample texture"; return; }
    if (d.textureType == MTLTextureTypeTextureBuffer) { t->_gpuerr = @"texture buffer"; return; }
    INXTexture *root = tex_host(t);
    if (t->_parent && !root->_rid) { t->_gpuerr = [NSString stringWithFormat:@"view of a texture not on the host: %@", root->_gpuerr ?: @"?"]; return; }
    struct mw_tex w = { smb_id(SMB_TEX), (int32_t)d.pixelFormat, (int32_t)d.textureType, (int32_t)d.width, (int32_t)d.height, (int32_t)d.depth, (int32_t)d.arrayLength,
                        (int32_t)((d.usage & 7) | 1), (int32_t)d.mipmapLevelCount, (int32_t)(d.sampleCount > 1 ? d.sampleCount : 1), t->_parent ? root->_rid : 0, (int32_t)t->_lv0, (int32_t)t->_sl0, (int32_t)tex_slices(d) };
    MTLTextureSwizzleChannels channels = d.swizzle;
    MTLTextureSwizzleChannels identity = MTLTextureSwizzleChannelsDefault;
    BOOL swizzled = memcmp(&channels, &identity, sizeof channels) != 0;
    struct mw_tex_swizzle request = {w, {channels.red, channels.green, channels.blue, channels.alpha}};
    void *r = NULL; size_t n = 0;
    int status = swizzled ? smb_call(MW_NEWTEX_SWIZZLE, &request, sizeof request, &r, &n)
                          : smb_call(MW_NEWTEX, &w, sizeof w, &r, &n);
    if (swizzled) TRACE("texture %u format %lu swizzle %u %u %u %u", w.id, (unsigned long)d.pixelFormat,
                       channels.red, channels.green, channels.blue, channels.alpha);
    if (status != 0) {
        t->_gpuerr = [NSString stringWithFormat:@"%s", r ? (char *)r : "?"];
    } else if (n == sizeof(struct mw_tex_reply)) {
        struct mw_tex_reply reply;
        memcpy(&reply, r, sizeof reply);
        t->_rid = w.id;
        t->_gpu_handle = reply.handle;
    } else {
        smb_free(1, w.id);
        t->_gpuerr = @"unexpected texture reply size";
    }
    free(r);
}
static INXTexture *gpu_tex(INXTexture *t)
{
    if (!t) return nil;
    if (t->_rid) return t;
    INXTexture *p = t->_parent;
    if (!p || !p->_rid) return nil;
    MTLTextureSwizzleChannels parentChannels = p->_d.swizzle, channels = t->_d.swizzle;
    if (!memcmp(&parentChannels, &channels, sizeof channels) && p->_d.pixelFormat == t->_d.pixelFormat && p->_d.textureType == t->_d.textureType && !t->_lv0 && !t->_sl0
        && p->_d.mipmapLevelCount == t->_d.mipmapLevelCount && p->_d.arrayLength == t->_d.arrayLength) return p;
    return nil;
}

/* 14.INIX-817: sync IOSurface pixel memory with level 0 slice 0 of an IOSurface-backed INXTexture. */
static BOOL iosurface_pull(INXTexture *t, BOOL recover)
{
    if (!t || !t->_iosurface) return YES;
    NSMutableData *pl = [t plane:0 slice:0];
    if (!pl) return NO;
    IOSurfaceRef s = t->_iosurface;
    size_t plane = t->_iosurfacePlane;
    struct pf p = pixfmt(t->_d.pixelFormat);
    NSUInteger rowb = ((t->_d.width + p.bw - 1) / p.bw) * p.bytes;
    NSUInteger rows = (t->_d.height + p.bh - 1) / p.bh;
    size_t sbpr = IOSurfaceGetBytesPerRowOfPlane(s, plane);
    size_t sh = IOSurfaceGetHeightOfPlane(s, plane);
    if (!sbpr) sbpr = IOSurfaceGetBytesPerRow(s);
    if (!sh) sh = IOSurfaceGetHeight(s);
    if (rows > sh) rows = sh;
    size_t copyw = rowb < sbpr ? rowb : sbpr;
    IOSurfaceLockOptions options = kIOSurfaceLockReadOnly;
    kern_return_t result = IOSurfaceLock(s, options, NULL);
    if (result == KERN_FAILURE && recover) {
        // A file-backed surface can clear pixels left by a dead CPU writer.
        options = 0;
        result = IOSurfaceLock(s, options, NULL);
    }
    if (result != KERN_SUCCESS) return NO;
    const uint8_t *src = IOSurfaceGetBaseAddressOfPlane(s, plane);
    if (!src) src = IOSurfaceGetBaseAddress(s);
    if (src) {
        uint8_t *dst = pl.mutableBytes;
        for (NSUInteger y = 0; y < rows; y++)
            if ((y + 1) * rowb <= pl.length) memcpy(dst + y * rowb, src + y * sbpr, copyw);
    }
    return IOSurfaceUnlock(s, options, NULL) == KERN_SUCCESS && src != NULL;
}

static BOOL iosurface_push(INXTexture *t, const MTLRegion *region, BOOL rebuild)
{
    if (!t || !t->_iosurface) return YES;
    NSMutableData *pl = [t plane:0 slice:0];
    if (!pl) return NO;
    IOSurfaceRef s = t->_iosurface;
    size_t plane = t->_iosurfacePlane;
    struct pf p = pixfmt(t->_d.pixelFormat);
    NSUInteger rowb = ((t->_d.width + p.bw - 1) / p.bw) * p.bytes;
    NSUInteger rows = (t->_d.height + p.bh - 1) / p.bh;
    size_t sbpr = IOSurfaceGetBytesPerRowOfPlane(s, plane);
    size_t sh = IOSurfaceGetHeightOfPlane(s, plane);
    if (!sbpr) sbpr = IOSurfaceGetBytesPerRow(s);
    if (!sh) sh = IOSurfaceGetHeight(s);
    if (rows > sh) rows = sh;
    size_t copyw = rowb < sbpr ? rowb : sbpr;
    size_t x = 0, y = 0;
    if (region) {
        x = region->origin.x / p.bw * p.bytes;
        y = region->origin.y / p.bh;
        if (x >= copyw || y >= rows) return NO;
        size_t width = (region->size.width + p.bw - 1) / p.bw * p.bytes;
        size_t height = (region->size.height + p.bh - 1) / p.bh;
        copyw = width < copyw - x ? width : copyw - x;
        rows = height < rows - y ? height : rows - y;
    }
    if (IOSurfaceLock(s, 0, NULL) != KERN_SUCCESS) return NO;
    uint8_t *dst = IOSurfaceGetBaseAddressOfPlane(s, plane);
    if (!dst) dst = IOSurfaceGetBaseAddress(s);
    BOOL complete = dst && rows && copyw && y + rows <= pl.length / rowb;
    if (complete) {
        const uint8_t *src = pl.bytes;
        for (size_t row = y; row < y + rows; row++)
            memcpy(dst + row * sbpr + x, src + row * rowb + x, copyw);
    }
    complete = IOSurfaceUnlock(s, 0, NULL) == KERN_SUCCESS && complete;
    id<INIXSurfaceSync> sync = (__bridge id)s;
    if (complete && rebuild && !plane && IOSurfaceGetPlaneCount(s) <= 1 &&
        !x && !y && p.bw == 1 && p.bh == 1 && p.bytes == IOSurfaceGetBytesPerElement(s) &&
        copyw == IOSurfaceGetWidth(s) * p.bytes && rows == IOSurfaceGetHeight(s) &&
        [sync respondsToSelector:@selector(inixRebuildMetalSurface)])
        [sync inixRebuildMetalSurface];
    return complete;
}

/* mo-4zvmmv: shared textures (newSharedTextureWithDescriptor:, MTLSharedTextureHandle). visionOS's compositor hands its layers' textures from process to process with them.
 * The memory is one IOSurface that holds every slice and level packed, in the order of _planes, and the descriptor in its last bytes, so the surface of a handle is all that
 * newSharedTextureWithHandle: needs. Nothing is copied between the processes: as on a GPU, what one writes the other reads, and the order is the callers' concern. */
#define SHARED_MAGIC 0x54584e49u   /* 'INXT' */
#define SHARED_ROW 16384u
struct shared_desc { uint32_t magic, format, type, width, height, depth, levels, layers, usage, options; uint8_t swizzle[4]; };

/* a window of a shared surface, as the NSMutableData that every texture path here reads and writes */
@interface INXPlane : NSMutableData { @public uint8_t *_at; NSUInteger _n; id _surface; }
@end
@implementation INXPlane
- (NSUInteger)length { return _n; }
- (const void *)bytes { return _at; }
- (void *)mutableBytes { return _at; }
- (void)setLength:(NSUInteger)n { if (n != _n) [NSException raise:NSInvalidArgumentException format:@"a shared texture has a fixed size"]; }
@end

/* MTLSharedTextureHandle looks up the device of its surface among Metal's own devices (by the surface's kMetalRegistryID). None of those exists here, so its init gives nil
 * and softmtl_handles() makes an alloc of that class one of these. The methods are the class's own list, as the Objective-C runtime prints it. */
@interface INXTextureHandle : NSObject <NSSecureCoding> { @public IOSurfaceRef _surface; NSString *_label; }
- (instancetype)initWithIOSurface:(IOSurfaceRef)surface label:(NSString *)label;
- (instancetype)initWithMachPort:(mach_port_t)port;
- (IOSurfaceRef)ioSurface;
@end
extern xpc_object_t IOSurfaceCreateXPCObject(IOSurfaceRef surface) NS_RETURNS_RETAINED;   /* the simulator SDK omits the XPC pair */
extern IOSurfaceRef IOSurfaceLookupFromXPCObject(xpc_object_t object) CF_RETURNS_RETAINED;
@class INXDevice;
static INXDevice *the_device(void);
@implementation INXTextureHandle
+ (BOOL)supportsSecureCoding { return YES; }
- (Class)class { return NSClassFromString(@"MTLSharedTextureHandle"); }   /* also the name in an archive */
- (BOOL)isKindOfClass:(Class)c { return [super isKindOfClass:c] || c == [self class]; }
- (instancetype)initWithIOSurface:(IOSurfaceRef)surface label:(NSString *)label
{
    self = [super init];
    if (!self || !surface) return nil;
    _surface = (IOSurfaceRef)CFRetain(surface); _label = [label copy];
    return self;
}
- (instancetype)initWithMachPort:(mach_port_t)port
{
    IOSurfaceRef s = IOSurfaceLookupFromMachPort(port);
    self = [self initWithIOSurface:s label:nil];
    if (s) CFRelease(s);
    return self;
}
- (instancetype)initWithCoder:(NSCoder *)c
{
    xpc_object_t x = [c isKindOfClass:[NSXPCCoder class]] ? [(NSXPCCoder *)c decodeXPCObjectOfType:XPC_TYPE_DICTIONARY forKey:@"ioSurface"] : nil;
    IOSurfaceRef s = x ? IOSurfaceLookupFromXPCObject(x) : NULL;
    self = [self initWithIOSurface:s label:[c decodeObjectOfClass:[NSString class] forKey:@"label"]];
    if (s) CFRelease(s);
    return self;
}
- (void)encodeWithCoder:(NSCoder *)c
{
    if (![c isKindOfClass:[NSXPCCoder class]]) [NSException raise:NSInvalidArgumentException format:@"a shared texture handle goes to another process only"];
    [(NSXPCCoder *)c encodeXPCObject:IOSurfaceCreateXPCObject(_surface) forKey:@"ioSurface"];
    [c encodeObject:_label forKey:@"label"];
}
- (void)dealloc { if (_surface) CFRelease(_surface); }
- (IOSurfaceRef)ioSurface { return _surface; }
- (mach_port_t)createMachPort { return IOSurfaceCreateMachPort(_surface); }
- (NSString *)label { return _label; }
- (id<MTLDevice>)device { return (id<MTLDevice>)the_device(); }
@end
static id texture_handle_alloc(Class c, SEL s, struct _NSZone *z) NS_RETURNS_RETAINED { (void)c; (void)s; (void)z; return [INXTextureHandle alloc]; }

static BOOL plane_bytes_checked(MTLTextureDescriptor *d, NSUInteger level, NSUInteger *out)
{
    struct pf p = pixfmt(d.pixelFormat);
    NSUInteger w = levels_dim(d.width, level), h = levels_dim(d.height, level), z = levels_dim(d.depth, level);
    NSUInteger bw = (w + p.bw - 1) / p.bw, bh = (h + p.bh - 1) / p.bh;
    NSUInteger sc = d.sampleCount ? d.sampleCount : 1;
    NSUInteger n = 0;
    if (__builtin_mul_overflow(bw, bh, &n) || __builtin_mul_overflow(n, z, &n) ||
        __builtin_mul_overflow(n, (NSUInteger)p.bytes, &n) || __builtin_mul_overflow(n, sc, &n))
        return NO;
    *out = n;
    return YES;
}
static NSUInteger plane_bytes(MTLTextureDescriptor *d, NSUInteger level)
{
    NSUInteger n = 0;
    return plane_bytes_checked(d, level, &n) ? n : NSUIntegerMax;
}
static BOOL texture_bytes_checked(MTLTextureDescriptor *d, NSUInteger *out)
{
    if (!d.width || !d.height || !d.depth || !d.mipmapLevelCount || !d.arrayLength ||
        d.width > 16384 || d.height > 16384 || d.depth > 2048 || d.mipmapLevelCount > 16 || d.arrayLength > 2048 || d.sampleCount > 8)
        return NO;
    NSUInteger n = 0, pb = 0;
    for (NSUInteger l = 0; l < d.mipmapLevelCount; l++) {
        if (!plane_bytes_checked(d, l, &pb) || __builtin_add_overflow(n, pb, &n)) return NO;
    }
    if (__builtin_mul_overflow(n, tex_slices(d), &n)) return NO;
    *out = n;
    return YES;
}
static NSUInteger texture_bytes(MTLTextureDescriptor *d)
{
    NSUInteger n = 0;
    return texture_bytes_checked(d, &n) ? n : NSUIntegerMax;
}
static struct shared_desc *shared_trailer(IOSurfaceRef s)
{
    size_t n = IOSurfaceGetAllocSize(s); uint8_t *b = IOSurfaceGetBaseAddress(s);
    return b && n >= sizeof(struct shared_desc) ? (struct shared_desc *)(b + (n - sizeof(struct shared_desc)) / 16 * 16) : NULL;
}

@implementation INXTexture
+ (Protocol *)proto { return @protocol(MTLTexture); }
- (instancetype)initWithDevice:(id)dev descriptor:(MTLTextureDescriptor *)d { return [self initWithDevice:dev descriptor:d shared:NULL]; }
- (instancetype)initWithDevice:(id)dev sharedDescriptor:(MTLTextureDescriptor *)d
{
    /* "The texture's storage mode must be private" (Metal's own rule); a multisample texture's samples stay on the host */
    if (d.storageMode != MTLStorageModePrivate || d.sampleCount > 1 || refuse_format(d.pixelFormat)) {
        fprintf(stderr, "softmtl: no shared texture with storage mode %lu and %lu samples\n", (unsigned long)d.storageMode, (unsigned long)d.sampleCount); return nil; }
    NSUInteger tb = 0;
    if (!texture_bytes_checked(d, &tb) || tb > SIZE_MAX - sizeof(struct shared_desc) - 16 - SHARED_ROW) {
        fprintf(stderr, "softmtl: shared texture descriptor dimensions overflow\n"); return nil; }
    NSUInteger rows = (tb + sizeof(struct shared_desc) + 16 + SHARED_ROW - 1) / SHARED_ROW;
    IOSurfaceRef s = IOSurfaceCreate((__bridge CFDictionaryRef)@{ (__bridge id)kIOSurfaceWidth: @(SHARED_ROW), (__bridge id)kIOSurfaceHeight: @(rows),
                                                                   (__bridge id)kIOSurfaceBytesPerElement: @1, (__bridge id)kIOSurfacePixelFormat: @((uint32_t)'L008') });
    struct shared_desc *t = s ? shared_trailer(s) : NULL;
    if (!t) { fprintf(stderr, "softmtl: no surface for a shared texture of %lu bytes\n", (unsigned long)texture_bytes(d)); if (s) CFRelease(s); return nil; }
    MTLTextureSwizzleChannels c = d.swizzle;
    *t = (struct shared_desc){ SHARED_MAGIC, (uint32_t)d.pixelFormat, (uint32_t)d.textureType, (uint32_t)d.width, (uint32_t)d.height, (uint32_t)d.depth, (uint32_t)d.mipmapLevelCount,
                               (uint32_t)d.arrayLength, (uint32_t)d.usage, (uint32_t)d.resourceOptions, { c.red, c.green, c.blue, c.alpha } };
    self = [self initWithDevice:dev descriptor:d shared:s];
    CFRelease(s);
    return self;
}
- (instancetype)initWithDevice:(id)dev sharedSurface:(IOSurfaceRef)surface
{
    struct shared_desc *p = shared_trailer(surface), t;
    if (!p || p->magic != SHARED_MAGIC) { fprintf(stderr, "softmtl: surface %u of a texture handle is no shared texture\n", IOSurfaceGetID(surface)); return nil; }
    t = *p;   /* the other process can still write to it */
    MTLTextureDescriptor *d = [MTLTextureDescriptor new];
    d.textureType = t.type; d.pixelFormat = t.format; d.width = t.width; d.height = t.height; d.depth = t.depth; d.mipmapLevelCount = t.levels; d.arrayLength = t.layers;
    d.usage = t.usage; d.resourceOptions = t.options; d.swizzle = MTLTextureSwizzleChannelsMake(t.swizzle[0], t.swizzle[1], t.swizzle[2], t.swizzle[3]);
    return [self initWithDevice:dev descriptor:d shared:surface];
}
- (instancetype)initWithDevice:(id)dev descriptor:(MTLTextureDescriptor *)d shared:(IOSurfaceRef)shared
{
    self = [super init];
    if (!self || refuse_format(d.pixelFormat)) return nil;
    NSUInteger at = 0, tb = 0;
    if (shared && (!texture_bytes_checked(d, &tb) || IOSurfaceGetAllocSize(shared) < sizeof(struct shared_desc) || tb > IOSurfaceGetAllocSize(shared) - sizeof(struct shared_desc))) return nil;
    _device = dev; _d = [d copy];
    _planes = [NSMutableArray array]; _plv = d.mipmapLevelCount;
    if (shared) _shared = (IOSurfaceRef)CFRetain(shared);
    NSUInteger slices = tex_slices(d);
    for (NSUInteger s = 0; s < slices; s++)
        for (NSUInteger l = 0; l < d.mipmapLevelCount; l++) {
            NSUInteger n = plane_bytes(d, l);
            if (shared) {
                INXPlane *p = [INXPlane new]; p->_at = (uint8_t *)IOSurfaceGetBaseAddress(shared) + at; p->_n = n; p->_surface = (__bridge id)shared; at += n;
                [_planes addObject:p];
            } else [_planes addObject:[NSMutableData dataWithLength:n]];
            atomic_fetch_add(&allocated, n);
        }
    gpu_newtex(self);
    TRACE("texture %p %lux%lux%lu type %lu format %lu usage %lu levels %lu samples %lu storage %lu (host %u%s%s)", self, (unsigned long)d.width, (unsigned long)d.height, (unsigned long)d.depth,
          (unsigned long)d.textureType, (unsigned long)d.pixelFormat, (unsigned long)d.usage, (unsigned long)d.mipmapLevelCount, (unsigned long)d.sampleCount, (unsigned long)d.storageMode,
          _rid, _gpuerr ? ": " : "", _gpuerr ? _gpuerr.UTF8String : "");
    return self;
}
- (instancetype)initWithDevice:(id)dev descriptor:(MTLTextureDescriptor *)d iosurface:(IOSurfaceRef)surface plane:(NSUInteger)plane
{
    self = [self initWithDevice:dev descriptor:d];
    if (self && surface) {
        _iosurface = (IOSurfaceRef)CFRetain(surface);
        _iosurfacePlane = plane;
        iosurface_pull(self, NO);
        TRACE("texture %p backed by IOSurface id %u plane %lu", self, (unsigned)IOSurfaceGetID(surface), (unsigned long)plane);
    }
    return self;
}
- (void)dealloc { if (_iosurface) CFRelease(_iosurface); if (_shared) CFRelease(_shared); smb_free(1, _rid); }
- (NSMutableData *)plane:(NSUInteger)level slice:(NSUInteger)slice
{
    NSUInteger i = (slice + _sl0) * _plv + level + _lv0;
    return i < _planes.count ? _planes[i] : nil;
}
- (MTLTextureType)textureType { return _d.textureType; }
- (MTLPixelFormat)pixelFormat { return _d.pixelFormat; }
- (NSUInteger)width { return _d.width; }
- (NSUInteger)height { return _d.height; }
- (NSUInteger)depth { return _d.depth; }
- (NSUInteger)mipmapLevelCount { return _d.mipmapLevelCount; }
- (NSUInteger)sampleCount { return _d.sampleCount; }
- (NSUInteger)arrayLength { return _d.arrayLength; }
- (MTLTextureUsage)usage { return _d.usage; }
- (BOOL)isShareable { return _shared || _iosurface; }
- (id)newSharedTextureHandle
{
    if (!_shared) { fprintf(stderr, "softmtl: no shared handle for texture %p\n", self); return nil; }
    return [[INXTextureHandle alloc] initWithIOSurface:_shared label:_label];
}
- (IOSurfaceRef)iosurface { return _iosurface; }
- (NSUInteger)iosurfacePlane { return _iosurfacePlane; }
- (BOOL)isFramebufferOnly { return NO; }
- (BOOL)allowGPUOptimizedContents { return _d.allowGPUOptimizedContents; }
- (MTLTextureCompressionType)compressionType { return _d.compressionType; }
- (MTLTextureSwizzleChannels)swizzle { return _d.swizzle; }
- (MTLResourceOptions)resourceOptions { return _d.resourceOptions; }
- (MTLStorageMode)storageMode { return _d.storageMode; }
- (MTLCPUCacheMode)cpuCacheMode { return _d.cpuCacheMode; }
- (MTLHazardTrackingMode)hazardTrackingMode { return _d.hazardTrackingMode; }
- (NSUInteger)allocatedSize { NSUInteger n = 0; for (NSData *p in _planes) n += p.length; return n; }
- (id<MTLHeap>)heap { return nil; }
- (NSUInteger)heapOffset { return 0; }
- (id<MTLBuffer>)buffer { return _buffer; }
- (NSUInteger)bufferOffset { return _offset; }
- (NSUInteger)bufferBytesPerRow { return _bpr; }
- (id<MTLTexture>)parentTexture { return _parent; }
- (id<MTLTexture>)rootResource { return _parent ? _parent : (id)self; }
- (NSUInteger)parentRelativeLevel { return _parent ? _lv0 - _parent->_lv0 : 0; }
- (NSUInteger)parentRelativeSlice { return _parent ? _sl0 - _parent->_sl0 : 0; }
- (MTLResourceID)gpuResourceID
{
    INXTexture *g = gpu_tex(self);   /* Argument buffers hold the host texture handle, including format flags. */
    MTLResourceID r; r._impl = g ? g->_gpu_handle : (uint64_t)(uintptr_t)(__bridge void *)self; return r;
}
- (MTLPurgeableState)setPurgeableState:(MTLPurgeableState)s { return MTLPurgeableStateNonVolatile; }
- (void)makeAliasable { }
- (BOOL)isAliasable { return NO; }
- (BOOL)isSparse { return NO; }
/* not in the public headers; read by CoreRE (observed): no content protection here */
- (NSUInteger)protectionOptions { return 0; }
- (void)setResponsibleProcess:(pid_t)pid { (void)pid; }
- (BOOL)writeRegion:(MTLRegion)r level:(NSUInteger)level slice:(NSUInteger)slice
              bytes:(const void *)src row:(NSUInteger)bpr image:(NSUInteger)bpi rebuild:(BOOL)rebuild
{
    NSMutableData *pl = [self plane:level slice:slice];
    if (!pl || !src) return NO;
    struct pf p = pixfmt(_d.pixelFormat);
    NSUInteger w = levels_dim(_d.width, level), h = levels_dim(_d.height, level);
    NSUInteger rowb = ((w + p.bw - 1) / p.bw) * p.bytes, rows = (h + p.bh - 1) / p.bh;
    NSUInteger x0 = r.origin.x / p.bw, y0 = r.origin.y / p.bh;
    NSUInteger cw = ((r.size.width + p.bw - 1) / p.bw) * p.bytes, ch = (r.size.height + p.bh - 1) / p.bh;
    INXTexture *root = tex_root(self);
    INXBuffer *buffer = root->_buffer;
    u_int8_t *dst = buffer ? (uint8_t *)buffer->_bytes + root->_offset : pl.mutableBytes;
    if (buffer) {
        if (r.origin.z || r.size.depth > 1 || r.origin.x > w || r.size.width > w - r.origin.x ||
            r.origin.y > rows || ch > rows - r.origin.y) return NO;
        rowb = root->_bpr;
    }
    for (NSUInteger z = 0; z < r.size.depth; z++)
        for (NSUInteger y = 0; y < ch; y++) {
            NSUInteger o = ((r.origin.z + z) * rows + y0 + y) * rowb + x0 * p.bytes;
            if (buffer || o + cw <= pl.length)
                memcpy(dst + o, (const u_int8_t *)src + z * bpi + y * bpr, cw);
        }
    if (level + _lv0 != 0 || slice + _sl0 != 0 || !root->_iosurface) return YES;
    struct pf root_format = pixfmt(root->_d.pixelFormat);
    rebuild = rebuild && !r.origin.z && r.size.depth == 1 && bpr >= cw &&
        r.size.width == root->_d.width && r.size.height == root->_d.height &&
        p.bw == root_format.bw && p.bh == root_format.bh && p.bytes == root_format.bytes;
    return iosurface_push(root, &r, rebuild);
}
- (void)replaceRegion:(MTLRegion)r mipmapLevel:(NSUInteger)level slice:(NSUInteger)slice withBytes:(const void *)src bytesPerRow:(NSUInteger)bpr bytesPerImage:(NSUInteger)bpi
{
    INXTexture *root = tex_root(self);
    id<INIXSurfaceSync> surface = (__bridge id)root->_iosurface;
    BOOL reserved = level + _lv0 == 0 && slice + _sl0 == 0 &&
        [surface respondsToSelector:@selector(inixBeginMetalWrite)];
    if (reserved && ![surface inixBeginMetalWrite]) return;
    BOOL complete = [self writeRegion:r level:level slice:slice bytes:src row:bpr image:bpi rebuild:YES];
    if (reserved) [surface inixEndMetalWrite:complete];
}
- (void)replaceRegion:(MTLRegion)r mipmapLevel:(NSUInteger)level withBytes:(const void *)src bytesPerRow:(NSUInteger)bpr
{
    [self replaceRegion:r mipmapLevel:level slice:0 withBytes:src bytesPerRow:bpr bytesPerImage:0];
}
- (void)getBytes:(void *)out bytesPerRow:(NSUInteger)bpr bytesPerImage:(NSUInteger)bpi fromRegion:(MTLRegion)r mipmapLevel:(NSUInteger)level slice:(NSUInteger)slice
{
    INXTexture *root = tex_root(self);
    if (level + _lv0 == 0 && slice + _sl0 == 0) iosurface_pull(root, NO);
    NSMutableData *pl = [self plane:level slice:slice];
    if (!pl || !out) return;
    struct pf p = pixfmt(_d.pixelFormat);
    NSUInteger w = levels_dim(_d.width, level), h = levels_dim(_d.height, level);
    NSUInteger rowb = ((w + p.bw - 1) / p.bw) * p.bytes, rows = (h + p.bh - 1) / p.bh;
    NSUInteger x0 = r.origin.x / p.bw, y0 = r.origin.y / p.bh;
    NSUInteger cw = ((r.size.width + p.bw - 1) / p.bw) * p.bytes, ch = (r.size.height + p.bh - 1) / p.bh;
    INXBuffer *buffer = root->_buffer;
    const u_int8_t *s = buffer ? (const uint8_t *)buffer->_bytes + root->_offset : pl.bytes;
    if (buffer) {
        if (r.origin.z || r.size.depth > 1 || r.origin.x > w || r.size.width > w - r.origin.x ||
            r.origin.y > rows || ch > rows - r.origin.y) return;
        rowb = root->_bpr;
    }
    for (NSUInteger z = 0; z < r.size.depth; z++)
        for (NSUInteger y = 0; y < ch; y++) {
            NSUInteger o = ((r.origin.z + z) * rows + y0 + y) * rowb + x0 * p.bytes;
            if (buffer || o + cw <= pl.length)
                memcpy((u_int8_t *)out + z * bpi + y * bpr, s + o, cw);
        }
}
- (void)getBytes:(void *)out bytesPerRow:(NSUInteger)bpr fromRegion:(MTLRegion)r mipmapLevel:(NSUInteger)level
{
    [self getBytes:out bytesPerRow:bpr bytesPerImage:0 fromRegion:r mipmapLevel:level slice:0];
}
- (id<MTLTexture>)newTextureViewWithPixelFormat:(MTLPixelFormat)f
{
    return [self newTextureViewWithPixelFormat:f textureType:_d.textureType levels:NSMakeRange(0, _d.mipmapLevelCount) slices:NSMakeRange(0, tex_slices(_d))];
}
/* 10.INIX-714: the view covers its own levels and slices of the root's planes; its descriptor has the view's sizes (level LV.location of the parent) */
- (id<MTLTexture>)newTextureViewWithPixelFormat:(MTLPixelFormat)f textureType:(MTLTextureType)tt levels:(NSRange)lv slices:(NSRange)sl
{
    return [self newTextureViewWithPixelFormat:f textureType:tt levels:lv slices:sl swizzle:_d.swizzle];
}
- (id<MTLTexture>)newTextureViewWithPixelFormat:(MTLPixelFormat)f textureType:(MTLTextureType)tt levels:(NSRange)lv slices:(NSRange)sl swizzle:(MTLTextureSwizzleChannels)sw
{
    if (refuse_format(f)) return nil;
    NSUInteger ns = tex_slices(_d);
    INXTexture *root = tex_root(self);
    if (root->_buffer) {
        struct pf view = pixfmt(f), backing = pixfmt(root->_d.pixelFormat);
        if (tt != root->_d.textureType || view.bw != backing.bw || view.bh != backing.bh || view.bytes != backing.bytes)
            return nil;
    }
    if (!lv.length || lv.location >= _d.mipmapLevelCount || lv.length > _d.mipmapLevelCount - lv.location ||
        !sl.length || sl.location >= ns || sl.length > ns - sl.location) {
        fprintf(stderr, "softmtl: texture view of levels %lu+%lu slices %lu+%lu outside the texture (%lu levels, %lu slices)\n", (unsigned long)lv.location, (unsigned long)lv.length,
                (unsigned long)sl.location, (unsigned long)sl.length, (unsigned long)_d.mipmapLevelCount, (unsigned long)ns);
        return nil;
    }
    INXTexture *t = [INXTexture new]; t->_device = _device; t->_d = [_d copy]; t->_planes = _planes; t->_parent = self;
    t->_lv0 = _lv0 + lv.location; t->_sl0 = _sl0 + sl.location; t->_plv = _plv;
    MTLTextureDescriptor *d = t->_d; d.pixelFormat = f; d.textureType = tt; d.mipmapLevelCount = lv.length;
    d.width = levels_dim(_d.width, lv.location); d.height = levels_dim(_d.height, lv.location); d.depth = levels_dim(_d.depth, lv.location);
    d.arrayLength = tt == MTLTextureTypeCube || tt == MTLTextureTypeCubeArray ? (sl.length >= 6 ? sl.length / 6 : 1) : sl.length;
    d.swizzle = sw;
    tex_alias(root, f);
    gpu_newtex(t);
    TRACE("texture view %p of %p format %lu -> %lu type %lu levels %lu+%lu slices %lu+%lu (host %u%s%s)", t, self, (unsigned long)_d.pixelFormat, (unsigned long)f, (unsigned long)tt,
          (unsigned long)lv.location, (unsigned long)lv.length, (unsigned long)sl.location, (unsigned long)sl.length, t->_rid, t->_gpuerr ? ": " : "", t->_gpuerr ? t->_gpuerr.UTF8String : "");
    return t;
}
@end


/* ------------------------------------------------------------------------------------------------------------------------------------ */
/* Libraries and functions. A metallib (MTLB) has a function list: per function a tag group whose NAME tag holds the name and whose TYPE tag
 * holds the stage (layout as in scripts/appletools/metal.py parse: function list offset at 0x18, entries after a count word, each entry its size then tags). */

@interface INXFunction : INXObj <MTLFunction> { @public NSString *_name; MTLFunctionType _type; id _library; MTLFunctionConstantValues *_constants; NSData *_argbufs;
    NSData *_fargs, *_fmems; NSDictionary *_fconsts; NSArray *_vattrs; }
- (void)loadMeta;   /* 10.INIX-715: struct mw_fnarg[] and mw_fnmember[], the arguments and their struct members mtlhost reflects */
@end

/* 10.INIX-715: pipeline reflection. CoreRE asks for it (newRenderPipelineStateWithDescriptor:options:reflection:error:) and, without it, binds
 * no buffers for its render functions (RealityRenderer's background read an unbound buffer). Built from the arguments the translator
 * reflects, as objects that answer the public MTLBinding, MTLBufferBinding, MTLTextureBinding and MTLThreadgroupBinding protocols, and the
 * older MTLArgument getters. What a binding cannot say (struct member layouts) is left out, and asked-for gaps show as softmtl: miss lines. */
@interface INXStructType : INXObj { @public NSArray *_members; }
@end
@interface INXStructMember : INXObj { @public struct mw_fnmember _m; INXStructType *_st; }
@end
@interface INXArrayType : INXObj { @public INXStructMember *_e; }
@end
/* 10.INIX-715: MTLFunctionConstant and MTLVertexAttribute as a function declares them (air2spv.py meta_lines) */
@interface INXFunctionConstant : NSObject { @public NSString *_n; MTLDataType _t; NSUInteger _i; }
@end
@implementation INXFunctionConstant
- (NSString *)name { return _n; }
- (MTLDataType)type { return _t; }
- (NSUInteger)index { return _i; }
- (BOOL)required { return NO; }
@end
@interface INXVertexAttribute : NSObject { @public NSString *_n; MTLDataType _t; NSUInteger _i; }
@end
@implementation INXVertexAttribute
- (NSString *)name { return _n; }
- (NSUInteger)attributeIndex { return _i; }
- (MTLDataType)attributeType { return _t; }
- (BOOL)isActive { return YES; }
- (BOOL)active { return YES; }
- (BOOL)isPatchData { return NO; }
- (BOOL)isPatchControlPointData { return NO; }
@end
/* MTLDataType of a Metal type name (public enum values) */
static MTLDataType datatype(const char *t)
{
    static const struct { const char *n; MTLDataType d; } k[] = {
        { "float", MTLDataTypeFloat }, { "float2", MTLDataTypeFloat2 }, { "float3", MTLDataTypeFloat3 }, { "float4", MTLDataTypeFloat4 },
        { "float2x2", MTLDataTypeFloat2x2 }, { "float2x3", MTLDataTypeFloat2x3 }, { "float2x4", MTLDataTypeFloat2x4 }, { "float3x2", MTLDataTypeFloat3x2 },
        { "float3x3", MTLDataTypeFloat3x3 }, { "float3x4", MTLDataTypeFloat3x4 }, { "float4x2", MTLDataTypeFloat4x2 }, { "float4x3", MTLDataTypeFloat4x3 },
        { "float4x4", MTLDataTypeFloat4x4 }, { "half", MTLDataTypeHalf }, { "half2", MTLDataTypeHalf2 }, { "half3", MTLDataTypeHalf3 }, { "half4", MTLDataTypeHalf4 },
        { "half3x3", MTLDataTypeHalf3x3 }, { "half4x4", MTLDataTypeHalf4x4 },
        { "int", MTLDataTypeInt }, { "int2", MTLDataTypeInt2 }, { "int3", MTLDataTypeInt3 }, { "int4", MTLDataTypeInt4 },
        { "uint", MTLDataTypeUInt }, { "uint2", MTLDataTypeUInt2 }, { "uint3", MTLDataTypeUInt3 }, { "uint4", MTLDataTypeUInt4 },
        { "short", MTLDataTypeShort }, { "short2", MTLDataTypeShort2 }, { "ushort", MTLDataTypeUShort }, { "ushort2", MTLDataTypeUShort2 },
        { "char", MTLDataTypeChar }, { "uchar", MTLDataTypeUChar }, { "uchar2", MTLDataTypeUChar2 },
        { "bool", MTLDataTypeBool }, { "packed_float3", MTLDataTypeFloat3 }, { NULL, 0 } };
    for (int i = 0; k[i].n; i++) if (!strcmp(k[i].n, t)) return k[i].d;
    return strchr(t, '[') ? MTLDataTypeArray : strchr(t, '*') ? MTLDataTypePointer : MTLDataTypeStruct;
}
@implementation INXStructMember
- (NSString *)name { return @(_m.name); }
- (NSUInteger)offset { return (NSUInteger)_m.offset; }
- (MTLDataType)dataType { return _m.count > 0 ? MTLDataTypeArray : _st ? MTLDataTypeStruct : datatype(_m.type); }
- (MTLStructType *)structType { return _m.count > 0 ? nil : (MTLStructType *)_st; }
- (MTLArrayType *)arrayType { if (_m.count <= 0) return nil; INXArrayType *a = [INXArrayType new]; a->_e = self; return (MTLArrayType *)a; }
- (MTLPointerType *)pointerType { return nil; }
- (MTLTextureReferenceType *)textureReferenceType { return nil; }
- (NSUInteger)argumentIndex { return 0; }
@end
@implementation INXArrayType
- (NSUInteger)arrayLength { return (NSUInteger)_e->_m.count; }
- (MTLDataType)elementType { return _e->_st ? MTLDataTypeStruct : datatype(_e->_m.type); }
- (NSUInteger)stride { return (NSUInteger)_e->_m.size; }
- (NSUInteger)argumentIndexStride { return 0; }
- (MTLStructType *)elementStructType { return (MTLStructType *)_e->_st; }
- (MTLArrayType *)elementArrayType { return nil; }
- (MTLTextureReferenceType *)elementTextureReferenceType { return nil; }
- (MTLPointerType *)elementPointerType { return nil; }
- (MTLDataType)dataType { return MTLDataTypeArray; }
@end
@implementation INXStructType
- (NSArray *)members { TRACE("struct: members (%lu)", (unsigned long)_members.count); return _members; }
- (id)memberByName:(NSString *)n
{
    for (INXStructMember *m in _members) if ([n isEqualToString:@(m->_m.name)]) { TRACE("struct: member %s at %d", n.UTF8String, m->_m.offset); return m; }
    TRACE("struct: no member %s", n.UTF8String); return nil;
}
- (MTLDataType)dataType { return MTLDataTypeStruct; }
@end
/* the struct of buffer SLOT from the members (depth first) */
static INXStructType *struct_of(NSData *mems, int slot)
{
    const struct mw_fnmember *m = mems.bytes; NSUInteger n = mems.length / sizeof *m;
    NSMutableArray *stack = [NSMutableArray array];   /* INXStructType per depth */
    INXStructType *root = nil; INXStructMember *last[9] = { nil };
    for (NSUInteger i = 0; i < n; i++) {
        if (m[i].slot != slot || m[i].depth < 0 || m[i].depth > 8) continue;
        int d = m[i].depth;
        if (d == 0 && !root) { root = [INXStructType new]; root->_members = [NSMutableArray array]; [stack addObject:root]; }
        if (!root || d > (int)stack.count) continue;
        if (d == (int)stack.count) {   /* the first member of the previous member's struct */
            if (!last[d - 1]) continue;
            INXStructType *t = [INXStructType new]; t->_members = [NSMutableArray array]; last[d - 1]->_st = t; [stack addObject:t];
        }
        while ((int)stack.count > d + 1) [stack removeLastObject];
        INXStructMember *x = [INXStructMember new]; x->_m = m[i]; [(NSMutableArray *)((INXStructType *)stack[d])->_members addObject:x]; last[d] = x;
    }
    return root;
}

@interface INXBinding : INXObj <MTLBufferBinding, MTLTextureBinding, MTLThreadgroupBinding> { @public struct mw_fnarg _a; NSData *_mems; }
@end
@implementation INXBinding
+ (Protocol *)proto { return @protocol(MTLBufferBinding); }
- (NSString *)name { TRACE("binding %s: name", _a.name); return @(_a.name); }
- (MTLBindingType)type { TRACE("binding %s: type", _a.name); return _a.kind == 0 ? MTLBindingTypeBuffer : _a.kind == 1 ? MTLBindingTypeThreadgroupMemory : _a.kind == 2 ? MTLBindingTypeTexture : MTLBindingTypeSampler; }
- (MTLBindingAccess)access { TRACE("binding %s: access", _a.name); return !strcmp(_a.access, "write") ? MTLBindingAccessWriteOnly : !strcmp(_a.access, "read_write") ? MTLBindingAccessReadWrite : MTLBindingAccessReadOnly; }
- (NSUInteger)index { TRACE("binding %s: index", _a.name); return (NSUInteger)_a.slot; }
- (BOOL)isUsed { TRACE("binding %s: isUsed", _a.name); return YES; }
- (BOOL)used { TRACE("binding %s: used", _a.name); return YES; }
- (BOOL)isActive { TRACE("binding %s: isActive", _a.name); return YES; }
- (BOOL)isArgument { TRACE("binding %s: isArgument", _a.name); return YES; }   /* as the Mac answers (42195571846) */
- (BOOL)argument { TRACE("binding %s: argument", _a.name); return YES; }
- (NSUInteger)bufferAlignment { TRACE("binding %s: bufferAlignment", _a.name); return 16; }
- (NSUInteger)bufferDataSize { TRACE("binding %s: bufferDataSize", _a.name); return (NSUInteger)_a.size; }
- (MTLDataType)bufferDataType { TRACE("binding %s: bufferDataType", _a.name); return MTLDataTypeStruct; }
- (MTLStructType *)bufferStructType { TRACE("binding %s: bufferStructType", _a.name); return _a.kind == 0 ? (MTLStructType *)struct_of(_mems, _a.slot) : nil; }
- (MTLPointerType *)bufferPointerType { TRACE("binding %s: bufferPointerType", _a.name); return nil; }
- (NSUInteger)threadgroupMemoryAlignment { TRACE("binding %s: threadgroupMemoryAlignment", _a.name); return 16; }
- (NSUInteger)threadgroupMemoryDataSize { TRACE("binding %s: threadgroupMemoryDataSize", _a.name); return (NSUInteger)_a.size; }
- (MTLTextureType)textureType
{
    const char *t = _a.type;
    return strstr(t, "texture1d_array") ? MTLTextureType1DArray : strstr(t, "texture1d") ? MTLTextureType1D : strstr(t, "texture2d_ms_array") ? MTLTextureType2DMultisampleArray
         : strstr(t, "texture2d_ms") || strstr(t, "depth2d_ms") ? MTLTextureType2DMultisample : strstr(t, "texture2d_array") || strstr(t, "depth2d_array") ? MTLTextureType2DArray
         : strstr(t, "texturecube_array") || strstr(t, "depthcube_array") ? MTLTextureTypeCubeArray : strstr(t, "texturecube") || strstr(t, "depthcube") ? MTLTextureTypeCube
         : strstr(t, "texture3d") ? MTLTextureType3D : strstr(t, "texture_buffer") ? MTLTextureTypeTextureBuffer : MTLTextureType2D;
}
- (MTLDataType)textureDataType { const char *t = strchr(_a.type, '<'); return !t ? MTLDataTypeFloat : !strncmp(t, "<half", 5) ? MTLDataTypeHalf : !strncmp(t, "<int", 4) ? MTLDataTypeInt : !strncmp(t, "<uint", 5) ? MTLDataTypeUInt : !strncmp(t, "<short", 6) ? MTLDataTypeShort : !strncmp(t, "<ushort", 7) ? MTLDataTypeUShort : MTLDataTypeFloat; }
- (BOOL)isDepthTexture { TRACE("binding %s: isDepthTexture", _a.name); return !strncmp(_a.type, "depth", 5); }
- (NSUInteger)arrayLength { TRACE("binding %s: arrayLength", _a.name); return 1; }
@end

static NSArray *fn_bindings(id f)
{
    if (![f isKindOfClass:[INXFunction class]]) return @[];
    INXFunction *x = f; NSMutableArray *r = [NSMutableArray array];
    if (!x->_fargs) [x loadMeta];   /* a function mtlhost cannot run: its arguments as its metadata declares them */
    const struct mw_fnarg *a = x->_fargs.bytes;
    for (NSUInteger i = 0; a && i < x->_fargs.length / sizeof *a; i++) { INXBinding *b = [INXBinding new]; b->_a = a[i]; b->_mems = x->_fmems; [r addObject:b]; }
    return r;
}

@interface INXReflection : INXObj { @public NSArray *_vb, *_fb, *_cb, *_tb; }
@end
@implementation INXReflection
- (NSArray *)tileBindings { return _tb ?: @[]; }
- (NSArray *)tileArguments { return _tb ?: @[]; }
- (NSArray *)vertexBindings { return _vb ?: @[]; }
- (NSArray *)fragmentBindings { return _fb ?: @[]; }
- (NSArray *)objectBindings { return @[]; }
- (NSArray *)meshBindings { return @[]; }
- (NSArray *)bindings { return _cb ?: @[]; }
- (NSArray *)vertexArguments { return _vb ?: @[]; }
- (NSArray *)fragmentArguments { return _fb ?: @[]; }
- (NSArray *)arguments { return _cb ?: @[]; }
- (NSString *)userAnnotation { return nil; }
@end

/* 10.INIX-710: function constant values. MTLFunctionConstantValues has no public getters, so its three public setters are wrapped (at load) to
 * keep a copy of each value next to the object; the bridge sends that copy to mtlhost with the function. */
static const char fc_key = 0;
static NSMutableArray<NSData *> *fc_list(id cv, BOOL make)
{
    NSMutableArray *a = objc_getAssociatedObject(cv, &fc_key);
    if (!a && make) { a = [NSMutableArray array]; objc_setAssociatedObject(cv, &fc_key, a, OBJC_ASSOCIATION_RETAIN); }
    return a;
}
static size_t fc_size(MTLDataType t)
{
    switch (t) { case MTLDataTypeBool: case MTLDataTypeChar: case MTLDataTypeUChar: return 1;
    case MTLDataTypeShort: case MTLDataTypeUShort: case MTLDataTypeHalf: case MTLDataTypeUChar2: return 2;
    case MTLDataTypeUInt4: case MTLDataTypeInt4: case MTLDataTypeFloat4: return 16;   /* 10.INIX-720: four words reach the host (mw_const.more) */
    default: return 4; }
}
static void fc_add(id cv, const void *v, MTLDataType t, long index, NSString *name)
{
    if (!v) return;
    struct mw_const c; memset(&c, 0, sizeof c); c.index = (int32_t)index;
    size_t n = fc_size(t); memcpy(&c.bits, v, n > 4 ? 4 : n); if (n > 4) memcpy(c.more, (const char *)v + 4, n - 4);
    if (t == MTLDataTypeBool) c.bits = c.bits ? 1 : 0;
    if (name) snprintf(c.name, sizeof c.name, "%s", name.UTF8String);
    @synchronized (cv) { [fc_list(cv, YES) addObject:[NSData dataWithBytes:&c length:sizeof c]]; }
}
static void fc_wrap_class(Class k);
__attribute__((constructor)) static void fc_wrap(void)
{
    Class k = objc_getClass("MTLFunctionConstantValues");
    if (!k) return;
    fc_wrap_class(k);
    /* the object handed out may be of a subclass with its own setters: wrap that class as well (observed by asking an instance its class) */
    Class real = [[k new] class];
    if (real && real != k) fc_wrap_class(real);
}
static Method own_method(Class k, SEL s)   /* the method only when K itself defines it (an inherited one is wrapped with its own class) */
{
    unsigned n = 0; Method *ms = class_copyMethodList(k, &n), r = NULL;
    for (unsigned i = 0; i < n; i++) if (method_getName(ms[i]) == s) { r = ms[i]; break; }
    free(ms); return r;
}
static void fc_wrap_class(Class k)
{
    Method m1 = own_method(k, @selector(setConstantValue:type:atIndex:));
    Method m2 = own_method(k, @selector(setConstantValue:type:withName:));
    Method m3 = own_method(k, @selector(setConstantValues:type:withRange:));
    if (m1) { void (*o)(id, SEL, const void *, MTLDataType, NSUInteger) = (void *)method_getImplementation(m1);
        method_setImplementation(m1, imp_implementationWithBlock(^(id me, const void *v, MTLDataType t, NSUInteger i) { fc_add(me, v, t, (long)i, nil); o(me, @selector(setConstantValue:type:atIndex:), v, t, i); })); }
    if (m2) { void (*o)(id, SEL, const void *, MTLDataType, NSString *) = (void *)method_getImplementation(m2);
        method_setImplementation(m2, imp_implementationWithBlock(^(id me, const void *v, MTLDataType t, NSString *nm) { fc_add(me, v, t, -1, nm); o(me, @selector(setConstantValue:type:withName:), v, t, nm); })); }
    if (m3) { void (*o)(id, SEL, const void *, MTLDataType, NSRange) = (void *)method_getImplementation(m3);
        method_setImplementation(m3, imp_implementationWithBlock(^(id me, const void *v, MTLDataType t, NSRange r) {
            for (NSUInteger i = 0; i < r.length; i++) fc_add(me, (const char *)v + i * fc_size(t), t, (long)(r.location + i), nil);
            o(me, @selector(setConstantValues:type:withRange:), v, t, r); })); }

    // Metal copies constant values when it stores them in a function descriptor.
    // Copy the bridge records too so the host receives the same specialisation.
    Method copy = own_method(k, @selector(copyWithZone:));
    if (copy) {
        typedef id (*CopyIMP)(id, SEL, NSZone *) NS_RETURNS_RETAINED;
        CopyIMP original = (CopyIMP)method_getImplementation(copy);
        method_setImplementation(copy, imp_implementationWithBlock(^id(id me, NSZone *zone) NS_RETURNS_RETAINED {
            @synchronized (me) {
                id result = original(me, @selector(copyWithZone:), zone);
                if (result && result != me) {
                    NSMutableArray *values = [fc_list(me, NO) mutableCopy];
                    objc_setAssociatedObject(result, &fc_key, values, OBJC_ASSOCIATION_RETAIN);
                }
                return result;
            }
        }));
    }
    Method reset = own_method(k, @selector(reset));
    if (reset) {
        void (*original)(id, SEL) = (void *)method_getImplementation(reset);
        method_setImplementation(reset, imp_implementationWithBlock(^(id me) {
            @synchronized (me) {
                original(me, @selector(reset));
                objc_setAssociatedObject(me, &fc_key, nil, OBJC_ASSOCIATION_RETAIN);
            }
        }));
    }
}

/* 10.INIX-710: an argument encoder from the layout mtlhost read in the function's AIR (4.INIX-598: a buffer member is a device address, a
 * texture or sampler member a bindless index, each 8 bytes). mo-4zvmmv: or from argument descriptors, then with a range for each of them. */
struct arg_range { NSUInteger first, count, offset, stride; };
@interface INXArgEnc : INXObj <MTLArgumentEncoder> { @public struct mw_argbuf_v2 _ab; NSData *_ranges; NSUInteger _align; id<MTLBuffer> _buf; NSUInteger _off; }
- (instancetype)initWithArguments:(NSArray<MTLArgumentDescriptor *> *)arguments;
@end

/* The size and alignment of a member of type T in a Metal struct (Metal Shading Language, 2.1 to 2.3): a vector of three takes the room of four, a matrix is its columns, and
 * everything that is no number is an 8-byte handle or address. A struct or an array has no layout of its own here: NO. */
static BOOL member_layout(MTLDataType t, NSUInteger *size, NSUInteger *align)
{
    static const struct { MTLDataType scalar; uint8_t bytes; } vectors[] = {   /* T, T2, T3 and T4 have consecutive numbers */
        { MTLDataTypeFloat, 4 }, { MTLDataTypeHalf, 2 }, { MTLDataTypeBFloat, 2 }, { MTLDataTypeInt, 4 }, { MTLDataTypeUInt, 4 }, { MTLDataTypeShort, 2 }, { MTLDataTypeUShort, 2 },
        { MTLDataTypeChar, 1 }, { MTLDataTypeUChar, 1 }, { MTLDataTypeBool, 1 }, { MTLDataTypeLong, 8 }, { MTLDataTypeULong, 8 } };
    static const struct { MTLDataType first; uint8_t bytes; } matrices[] = { { MTLDataTypeFloat2x2, 4 }, { MTLDataTypeHalf2x2, 2 } };   /* 2x2, 2x3, 2x4, 3x2 ... 4x4, columns first */
    if (t == MTLDataTypeNone || t == MTLDataTypeStruct || t == MTLDataTypeArray) return NO;
    for (size_t i = 0; i < sizeof vectors / sizeof *vectors; i++) if (t >= vectors[i].scalar && t < vectors[i].scalar + 4) {
        NSUInteger n = t - vectors[i].scalar + 1; *size = *align = (n == 3 ? 4 : n) * vectors[i].bytes; return YES;
    }
    for (size_t i = 0; i < sizeof matrices / sizeof *matrices; i++) if (t >= matrices[i].first && t < matrices[i].first + 9) {
        NSUInteger k = t - matrices[i].first, columns = k / 3 + 2, rows = k % 3 + 2; *align = (rows == 3 ? 4 : rows) * matrices[i].bytes; *size = columns * *align; return YES;
    }
    *size = *align = 8; return YES;
}

@implementation INXArgEnc
+ (Protocol *)proto { return @protocol(MTLArgumentEncoder); }
/* mo-4zvmmv: the struct that has the described members in the order of their indices; an array takes one index for each element */
- (instancetype)initWithArguments:(NSArray<MTLArgumentDescriptor *> *)arguments
{
    if (!(self = [super init])) return nil;
    NSMutableData *ranges = [NSMutableData data]; NSUInteger end = 0, widest = 1, next = 0;
    for (MTLArgumentDescriptor *a in [arguments sortedArrayUsingComparator:^NSComparisonResult(MTLArgumentDescriptor *x, MTLArgumentDescriptor *y) { return x.index < y.index ? NSOrderedAscending : x.index > y.index; }]) {
        NSUInteger size, align, count = a.arrayLength ?: 1;
        if (!member_layout(a.dataType, &size, &align) || a.index < next) {
            fprintf(stderr, "softmtl: no argument encoder: argument %lu of type %lu\n", (unsigned long)a.index, (unsigned long)a.dataType); return nil;
        }
        if (a.constantBlockAlignment > align) align = a.constantBlockAlignment;
        struct arg_range r = { a.index, count, (end + align - 1) / align * align, size };
        [ranges appendBytes:&r length:sizeof r]; end = r.offset + count * size; next = a.index + count;
        if (align > widest) widest = align;
    }
    _ranges = ranges; _align = widest; _ab.length = (int32_t)((end + widest - 1) / widest * widest);
    return self;
}
- (NSUInteger)encodedLength { return (NSUInteger)_ab.length; }
- (NSUInteger)alignment { return MAX(_align, 16); }
- (void)setArgumentBuffer:(id<MTLBuffer>)b offset:(NSUInteger)o { _buf = b; _off = o; }
- (void)setArgumentBuffer:(id<MTLBuffer>)b startOffset:(NSUInteger)o arrayElement:(NSUInteger)e { _buf = b; _off = o + e * (NSUInteger)_ab.length; }
- (void *)slot:(NSUInteger)i
{
    for (int k = 0; k < _ab.nid; k++) if ((NSUInteger)_ab.ids[k] == i && _buf) return (char *)_buf.contents + _off + _ab.offs[k];
    const struct arg_range *r = _ranges.bytes, *end = r ? r + _ranges.length / sizeof *r : r;
    for (; r < end; r++) if (i >= r->first && i - r->first < r->count && _buf) return (char *)_buf.contents + _off + r->offset + (i - r->first) * r->stride;
    return NULL;
}
- (void)put:(NSUInteger)i value:(uint64_t)v { uint64_t *p = [self slot:i]; if (p) memcpy(p, &v, 8); else TRACE("gpu: argument encoder has no member %lu", (unsigned long)i); }
- (void)setBuffer:(id<MTLBuffer>)b offset:(NSUInteger)o atIndex:(NSUInteger)i { [self put:i value:b ? b.gpuAddress + o : 0]; }
- (void)setBuffers:(const id<MTLBuffer> [])b offsets:(const NSUInteger [])o withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self setBuffer:b[k] offset:o[k] atIndex:r.location + k]; }
- (void)setTexture:(id<MTLTexture>)t atIndex:(NSUInteger)i { [self put:i value:t ? t.gpuResourceID._impl : 0]; }
- (void)setTextures:(const id<MTLTexture> [])t withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self setTexture:t[k] atIndex:r.location + k]; }
- (void)setSamplerState:(id<MTLSamplerState>)s atIndex:(NSUInteger)i { [self put:i value:s ? s.gpuResourceID._impl : 0]; }
- (void)setSamplerStates:(const id<MTLSamplerState> [])s withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self setSamplerState:s[k] atIndex:r.location + k]; }
- (void *)constantDataAtIndex:(NSUInteger)i { return [self slot:i]; }
@end
@implementation INXFunction
+ (Protocol *)proto { return @protocol(MTLFunction); }
/* not in the public MTLFunction protocol; asked by CoreRE (observed, 10.INIX-715). Answered as the public MTLFunctionReflection (bindings). */
- (id)reflectionWithOptions:(NSUInteger)o { INXReflection *x = [INXReflection new]; x->_cb = fn_bindings(self); return x; }
- (NSString *)name { return _name; }
- (MTLFunctionType)functionType { return _type; }
- (MTLPatchType)patchType { return MTLPatchTypeNone; }
- (NSInteger)patchControlPointCount { return -1; }
- (void)loadMeta   /* 10.INIX-715: the declared constants and vertex inputs, from mtlhost (MW_FNMETA), also for a function it cannot run */
{
    if (_fconsts) return;
    NSMutableDictionary *cs = [NSMutableDictionary dictionary]; NSMutableArray *vs = [NSMutableArray array];
    NSMutableData *margs = [NSMutableData data], *mmems = [NSMutableData data];
    uint32_t lib = _library ? ((INXObj *)_library)->_rid : 0;
    if (lib && smb_on()) {
        NSMutableData *m = [NSMutableData dataWithBytes:&lib length:4]; [m appendData:[_name dataUsingEncoding:NSUTF8StringEncoding]];
        void *r = NULL; size_t rn = 0;
        if (smb_call(MW_FNMETA, m.bytes, m.length, &r, &rn) == 0 && r) {
            NSString *t = [[NSString alloc] initWithBytes:r length:rn encoding:NSUTF8StringEncoding];
            for (NSString *line in [t componentsSeparatedByString:@"\n"]) {
                NSArray *w = [line componentsSeparatedByString:@" "];
                if (w.count < 4) continue;
                if ([w[0] isEqual:@"fconst"]) {
                    INXFunctionConstant *c = [INXFunctionConstant new]; c->_n = w[3]; c->_t = datatype([w[2] UTF8String]); c->_i = (NSUInteger)[w[1] integerValue];
                    cs[w[3]] = c;
                } else if ([w[0] isEqual:@"marg"] && w.count >= 7) {
                    struct mw_fnarg a; memset(&a, 0, sizeof a); a.kind = [w[1] intValue]; a.slot = [w[2] intValue]; a.size = [w[3] intValue];
                    snprintf(a.access, sizeof a.access, "%s", [w[4] UTF8String]); snprintf(a.type, sizeof a.type, "%s", [w[5] UTF8String]); snprintf(a.name, sizeof a.name, "%s", [w[6] UTF8String]);
                    [margs appendBytes:&a length:sizeof a];
                } else if ([w[0] isEqual:@"mmember"] && w.count >= 8) {
                    struct mw_fnmember b; memset(&b, 0, sizeof b); b.slot = [w[1] intValue]; b.depth = [w[2] intValue]; b.offset = [w[3] intValue]; b.size = [w[4] intValue]; b.count = [w[5] intValue];
                    snprintf(b.type, sizeof b.type, "%s", [w[6] UTF8String]); snprintf(b.name, sizeof b.name, "%s", [w[7] UTF8String]);
                    [mmems appendBytes:&b length:sizeof b];
                } else if ([w[0] isEqual:@"vattr"]) {
                    INXVertexAttribute *a = [INXVertexAttribute new]; a->_n = w[3]; a->_t = datatype([w[2] UTF8String]); a->_i = (NSUInteger)[w[1] integerValue];
                    [vs addObject:a];
                }
            }
        }
        free(r);
    }
    if (!_fargs && margs.length) { _fargs = margs; _fmems = mmems; }
    TRACE("function %s: %lu constants, %lu vertex attributes, %lu declared arguments", _name.UTF8String, (unsigned long)cs.count, (unsigned long)vs.count,
          (unsigned long)(margs.length / sizeof(struct mw_fnarg)));
    _vattrs = vs; _fconsts = cs;
}
- (NSArray *)vertexAttributes { [self loadMeta]; return _type == MTLFunctionTypeVertex ? (NSArray *)_vattrs : nil; }
- (NSArray *)stageInputAttributes { [self loadMeta]; return _type == MTLFunctionTypeVertex ? (NSArray *)_vattrs : @[]; }
- (NSDictionary *)functionConstantsDictionary { [self loadMeta]; return _fconsts; }
- (MTLFunctionOptions)options { return MTLFunctionOptionNone; }
- (id<MTLArgumentEncoder>)newArgumentEncoderWithBufferIndex:(NSUInteger)i
{
    const struct mw_argbuf_v2 *ab = _argbufs.bytes;
    for (NSUInteger k = 0; ab && k < _argbufs.length / sizeof *ab; k++) if ((NSUInteger)ab[k].slot == i) {
        INXArgEnc *e = [INXArgEnc new]; e->_device = _device; e->_ab = ab[k]; return e;
    }
    fprintf(stderr, "softmtl: miss INXFunction newArgumentEncoderWithBufferIndex: (%s)\n", _rid ? "the function has no argument buffer there" : "no reflection on this device without the GPU bridge");
    return nil;
}
@end

@interface INXLibrary : INXObj <MTLLibrary> { @public NSData *_data; NSArray<NSString *> *_names; NSArray<NSNumber *> *_types; NSString *_installName; BOOL _stitched; }
@end
static uint32_t visible_stage_caps(void);

@implementation INXLibrary
+ (Protocol *)proto { return @protocol(MTLLibrary); }
- (instancetype)initWithDevice:(id)dev data:(NSData *)data
{
    self = [super init];
    _device = dev; _data = data;
    NSMutableArray *names = [NSMutableArray array], *types = [NSMutableArray array];
    const u_int8_t *b = data.bytes; NSUInteger n = data.length;
    if (n >= 48 && !memcmp(b, "MTLB", 4)) {
        u_int64_t off, size; memcpy(&off, b + 24, 8); memcpy(&size, b + 32, 8);
        if (off + 4 <= n) {
            u_int32_t count; memcpy(&count, b + off, 4);
            NSUInteger p = off + 4;
            for (u_int32_t i = 0; i < count && p + 4 <= n; i++) {
                u_int32_t gl; memcpy(&gl, b + p, 4);
                NSUInteger q = p + 4, end = p + gl; NSString *nm = nil; int ty = -1;
                if (gl < 4 || end > n) break;
                while (q + 6 <= end && end <= n) {
                    if (!memcmp(b + q, "ENDT", 4)) break;
                    u_int16_t tl; memcpy(&tl, b + q + 4, 2);
                    if (!memcmp(b + q, "NAME", 4) && tl) nm = [[NSString alloc] initWithBytes:b + q + 6 length:strnlen((const char *)b + q + 6, tl) encoding:NSUTF8StringEncoding];
                    if (!memcmp(b + q, "TYPE", 4) && tl) ty = b[q + 6];
                    q += 6 + tl;
                }
                if (nm) { [names addObject:nm]; [types addObject:@(ty)]; }
                p = end;
            }
        }
    }
    _names = names; _types = types;
    if (smb_on()) {   /* 10.INIX-710: translated on mtlhost (air2spv.py) once, when the library is made */
        uint32_t id = smb_id(SMB_LIB); void *r = NULL; size_t rn = 0;
        if (smb_call2(MW_LIB, &id, 4, data.bytes, data.length, &r, &rn) == 0) _rid = id;
        else { _gpuerr = [NSString stringWithFormat:@"%s", r ? (char *)r : "?"]; fprintf(stderr, "softmtl: gpu: library not on the host: %s\n", _gpuerr.UTF8String); }
        free(r);
    }
    return self;
}
- (NSArray<NSString *> *)functionNames { return _names; }
- (MTLLibraryType)type { return MTLLibraryTypeExecutable; }
- (NSString *)installName { return _installName; }
- (id<MTLFunction>)functionNamed:(NSString *)name constants:(MTLFunctionConstantValues *)cv linkName:(NSString *)linkName
{
    NSUInteger i = name ? [_names indexOfObject:name] : NSNotFound;
    if (i == NSNotFound) { TRACE("library has no function %s", name.UTF8String ?: "?"); return nil; }
    TRACE("function %s%s", name.UTF8String, cv ? " (with constants)" : "");
    INXFunction *f = [INXFunction new]; f->_device = _device; f->_name = linkName.length ? linkName : name; f->_library = self; f->_constants = cv;
    /* metallib TYPE tag: 0 vertex, 1 fragment, 2 kernel (as read by scripts/metal), 7 mesh, 8 object */
    int t = _stitched ? -1 : _types[i].intValue;
    f->_type = t == 0 ? MTLFunctionTypeVertex : t == 1 ? MTLFunctionTypeFragment : t == 2 ? MTLFunctionTypeKernel : t == 7 ? MTLFunctionTypeMesh
             : t == 8 ? MTLFunctionTypeObject : MTLFunctionTypeVisible;
    NSData *alias = nil;
    if (f->_type == MTLFunctionTypeVisible && linkName.length && (visible_stage_caps() & MW_VISIBLE_CAP_LINK_NAMES)) {
        alias = [linkName dataUsingEncoding:NSUTF8StringEncoding];
        if (!alias || alias.length > MW_STITCH_MAX_NAME) return nil;
    }
    if (_rid) {   /* 10.INIX-710: the function on mtlhost, with the constant values */
        NSArray<NSData *> *cs = cv ? fc_list(cv, NO) : nil;
        if (cv) TRACE("gpu: function %s with %lu constant values (%s)", name.UTF8String, (unsigned long)cs.count, class_getName([cv class]));
        NSMutableData *m = [NSMutableData data];
        struct mw_fn h = { smb_id(SMB_FN), _rid, (uint32_t)cs.count, (uint32_t)alias.length };
        [m appendBytes:&h length:sizeof h];
        for (NSData *c in cs) [m appendData:c];
        [m appendData:[name dataUsingEncoding:NSUTF8StringEncoding]];
        if (alias.length) [m appendData:alias];
        void *r = NULL; size_t rn = 0;
        if (smb_fn(m.bytes, m.length, &r, &rn) == 0) {
            struct mw_fninfo fi; memcpy(&fi, r, sizeof fi);
            size_t nab = (size_t)fi.nargbuf * sizeof(struct mw_argbuf_v2), at = sizeof fi + nab;
            f->_rid = h.id; f->_argbufs = [NSData dataWithBytes:(char *)r + sizeof fi length:nab];
            if (rn >= at + 4) {   /* 10.INIX-715: the arguments */
                int32_t na; memcpy(&na, (char *)r + at, 4); at += 4;
                if (na > 0 && rn >= at + (size_t)na * sizeof(struct mw_fnarg)) f->_fargs = [NSData dataWithBytes:(char *)r + at length:(size_t)na * sizeof(struct mw_fnarg)];
                at += na > 0 ? (size_t)na * sizeof(struct mw_fnarg) : 0;
                int32_t nm = 0; if (rn >= at + 4) { memcpy(&nm, (char *)r + at, 4); at += 4; }
                if (nm > 0 && rn >= at + (size_t)nm * sizeof(struct mw_fnmember)) f->_fmems = [NSData dataWithBytes:(char *)r + at length:(size_t)nm * sizeof(struct mw_fnmember)];
            }
        } else f->_gpuerr = [NSString stringWithFormat:@"%s", r ? (char *)r : "?"];
        free(r);
    } else if (_gpuerr) f->_gpuerr = _gpuerr;
    return _stitched && !f->_rid ? nil : f;
}
- (id<MTLFunction>)functionNamed:(NSString *)name constants:(MTLFunctionConstantValues *)cv
{
    return [self functionNamed:name constants:cv linkName:nil];
}
- (id<MTLFunction>)newFunctionWithName:(NSString *)name { return [self functionNamed:name constants:nil]; }
- (id)reflectionForFunctionWithName:(NSString *)name { return [(INXFunction *)[self functionNamed:name constants:nil] reflectionWithOptions:0]; }   /* 10.INIX-715 */
- (id<MTLFunction>)newFunctionWithName:(NSString *)name constantValues:(MTLFunctionConstantValues *)cv error:(NSError **)err
{
    id f = [self functionNamed:name constants:cv];
    if (!f && err) *err = [NSError errorWithDomain:MTLLibraryErrorDomain code:MTLLibraryErrorFunctionNotFound userInfo:@{ NSLocalizedDescriptionKey: [NSString stringWithFormat:@"no function %@", name] }];
    return f;
}
- (void)newFunctionWithName:(NSString *)name constantValues:(MTLFunctionConstantValues *)cv completionHandler:(void (^)(id<MTLFunction>, NSError *))h
{
    NSError *e = nil; id f = [self newFunctionWithName:name constantValues:cv error:&e]; h(f, e);
}
- (id<MTLFunction>)newFunctionWithDescriptor:(MTLFunctionDescriptor *)d error:(NSError **)err
{
    id<MTLFunction> f = [self functionNamed:d.name constants:d.constantValues linkName:d.specializedName];
    if (!f && err) *err = [NSError errorWithDomain:MTLLibraryErrorDomain code:MTLLibraryErrorFunctionNotFound
                                        userInfo:@{NSLocalizedDescriptionKey: [NSString stringWithFormat:@"no function %@", d.name]}];
    return f;
}
@end

/* Resolve data and control dependencies before serialising each node. Metal node
 * identity matters: two calls to the same function can have different arguments. */
static BOOL stitch_visit(MTLFunctionStitchingFunctionNode *node, NSHashTable *members, NSHashTable *visiting,
                         NSMapTable *indices, NSMutableArray *ordered)
{
    if (![members containsObject:node] || [visiting containsObject:node]) return NO;
    if ([indices objectForKey:node]) return YES;
    [visiting addObject:node];
    if (node.arguments.count > MW_STITCH_MAX_ITEMS || node.controlDependencies.count > MW_STITCH_MAX_ITEMS) return NO;
    for (id dependency in node.controlDependencies)
        if (!stitch_visit(dependency, members, visiting, indices, ordered)) return NO;
    for (id argument in node.arguments) {
        if ([argument isKindOfClass:[MTLFunctionStitchingInputNode class]]) continue;
        if (!stitch_visit(argument, members, visiting, indices, ordered)) return NO;
    }
    [visiting removeObject:node];
    [indices setObject:@(ordered.count) forKey:node];
    [ordered addObject:node];
    return YES;
}

static NSString *stitch_graph(NSMutableData *data, id object, NSDictionary<NSString *, NSNumber *> *functions,
                               NSMutableArray<NSString *> *names)
{
    if (![object isKindOfClass:[MTLFunctionStitchingGraph class]]) return @"invalid stitch graph descriptor";
    MTLFunctionStitchingGraph *graph = object;
    NSString *name = graph.functionName;
    NSData *encoded = [name dataUsingEncoding:NSUTF8StringEncoding];
    if (!encoded.length || encoded.length > MW_STITCH_MAX_NAME || [names containsObject:name]) return @"invalid or duplicate stitch graph name";
    NSArray *nodes = graph.nodes;
    if (!nodes.count || nodes.count > MW_STITCH_MAX_ITEMS) return @"invalid stitch graph node count";
    for (id attribute in graph.attributes)
        if (![attribute isKindOfClass:[MTLFunctionStitchingAttributeAlwaysInline class]]) return @"unsupported stitch graph attribute";

    NSHashTable *members = [NSHashTable hashTableWithOptions:NSPointerFunctionsObjectPointerPersonality];
    NSHashTable *visiting = [NSHashTable hashTableWithOptions:NSPointerFunctionsObjectPointerPersonality];
    NSMapTable *indices = [NSMapTable mapTableWithKeyOptions:NSPointerFunctionsObjectPointerPersonality valueOptions:NSPointerFunctionsStrongMemory];
    NSMutableArray *ordered = [NSMutableArray arrayWithCapacity:nodes.count];
    for (id node in nodes) {
        if (![node isKindOfClass:[MTLFunctionStitchingFunctionNode class]] || [members containsObject:node]) return @"invalid or duplicate stitch graph node";
        [members addObject:node];
    }
    for (id node in nodes)
        if (!stitch_visit(node, members, visiting, indices, ordered)) return @"invalid stitch dependency or cycle";
    MTLFunctionStitchingFunctionNode *output = graph.outputNode;
    NSNumber *outputIndex = output ? [indices objectForKey:output] : nil;
    if (output && !outputIndex) return @"stitch output is outside the graph";
    struct mw_stitch_graph h = { (uint32_t)encoded.length, (uint32_t)ordered.count, outputIndex ? outputIndex.unsignedIntValue : MW_STITCH_VOID };
    if (data.length + sizeof h + encoded.length > MW_STITCH_LIB_MAX_BYTES) return @"stitched library frame exceeds 64 MiB";
    [data appendBytes:&h length:sizeof h];
    [data appendData:encoded];
    for (MTLFunctionStitchingFunctionNode *node in ordered) {
        NSNumber *fn = node.name ? functions[node.name] : nil;
        if (!fn) return [NSString stringWithFormat:@"missing stitch function %@", node.name];
        struct mw_stitch_node call = { fn.unsignedIntValue, (uint32_t)node.arguments.count };
        if (data.length + sizeof call + call.nargs * sizeof(uint32_t) > MW_STITCH_LIB_MAX_BYTES)
            return @"stitched library frame exceeds 64 MiB";
        [data appendBytes:&call length:sizeof call];
        for (id argument in node.arguments) {
            uint32_t ref;
            if ([argument isKindOfClass:[MTLFunctionStitchingInputNode class]]) {
                NSUInteger index = [argument argumentIndex];
                if (index >= MW_STITCH_MAX_ITEMS) return @"invalid stitch input index";
                ref = MW_STITCH_INPUT | (uint32_t)index;
            } else {
                ref = [[indices objectForKey:argument] unsignedIntValue];
            }
            [data appendBytes:&ref length:sizeof ref];
        }
    }
    [names addObject:name];
    return nil;
}

static INXLibrary *stitched_library(id device, MTLStitchedLibraryDescriptor *descriptor, NSString **failure)
{
    if (!smb_on()) { *failure = @"stitched libraries require the GPU bridge"; return nil; }
    NSArray *functions = descriptor.functions, *graphs = descriptor.functionGraphs;
    if (!functions.count || !graphs.count || functions.count > MW_STITCH_MAX_ITEMS || graphs.count > MW_STITCH_MAX_ITEMS) {
        *failure = @"invalid stitched library descriptor";
        return nil;
    }
    if (([descriptor respondsToSelector:@selector(binaryArchives)] && descriptor.binaryArchives.count) ||
        ([descriptor respondsToSelector:@selector(options)] && descriptor.options)) {
        *failure = @"stitched library binary archives and options are unsupported";
        return nil;
    }
    struct mw_stitch_lib h = { smb_id(SMB_LIB), (uint32_t)functions.count, (uint32_t)graphs.count };
    NSMutableData *data = [NSMutableData dataWithBytes:&h length:sizeof h];
    NSMutableDictionary *functionIndices = [NSMutableDictionary dictionaryWithCapacity:functions.count];
    uint32_t index = 0;
    for (id object in functions) {
        if (![object isKindOfClass:[INXFunction class]]) { *failure = @"stitch function is not from softmtl"; return nil; }
        INXFunction *fn = object;
        if (!fn->_rid || fn->_device != device || !fn->_name.length || functionIndices[fn->_name]) {
            *failure = @"invalid or duplicate stitch function";
            return nil;
        }
        functionIndices[fn->_name] = @(index++);
        [data appendBytes:&fn->_rid length:sizeof fn->_rid];
    }
    NSMutableArray *names = [NSMutableArray arrayWithCapacity:graphs.count];
    for (id graph in graphs) {
        *failure = stitch_graph(data, graph, functionIndices, names);
        if (*failure) return nil;
    }
    void *r = NULL;
    if (smb_call(MW_STITCH_LIB, data.bytes, data.length, &r, NULL)) {
        *failure = r ? [NSString stringWithUTF8String:r] : nil;
        if (!*failure) *failure = @"GPU bridge could not create stitched library";
        free(r);
        return nil;
    }
    free(r);
    INXLibrary *library = [INXLibrary new];
    library->_device = device;
    library->_rid = h.id;
    library->_names = [names copy];
    library->_stitched = YES;
    return library;
}

/* ------------------------------------------------------------------------------------------------------------------------------------ */
/* States: descriptor holders. */

@interface INXFunctionHandle : INXObj <MTLFunctionHandle> {
@public id _owner; INXFunction *_function; uint32_t _ordinal, _stage;
}
@end
@implementation INXFunctionHandle
+ (Protocol *)proto { return @protocol(MTLFunctionHandle); }
- (NSString *)name { return _function->_name; }
- (MTLFunctionType)functionType { return MTLFunctionTypeVisible; }
@end

@interface INXVisibleTable : INXObj <MTLVisibleFunctionTable> {
@public id _owner; uint32_t _stage; NSMutableData *_ordinals; NSString *_failure; uint64_t _revision;
}
@end
@implementation INXVisibleTable
+ (Protocol *)proto { return @protocol(MTLVisibleFunctionTable); }
- (MTLStorageMode)storageMode { return MTLStorageModeShared; }
- (MTLCPUCacheMode)cpuCacheMode { return MTLCPUCacheModeDefaultCache; }
- (MTLHazardTrackingMode)hazardTrackingMode { return MTLHazardTrackingModeTracked; }
- (MTLResourceOptions)resourceOptions { return MTLResourceStorageModeShared | MTLResourceHazardTrackingModeTracked; }
- (NSUInteger)allocatedSize { return _ordinals.length; }
- (MTLResourceID)gpuResourceID { return (MTLResourceID){0}; }
- (void)setFunctions:(const id<MTLFunctionHandle> [])functions withRange:(NSRange)range
{
    @synchronized (self) {
        NSUInteger count = _ordinals.length / sizeof(uint32_t);
        if (range.location > count || range.length > count - range.location || (!functions && range.length)) {
            _failure = @"visible function table update is out of bounds";
            return;
        }
        uint32_t ordinals[MW_VISIBLE_MAX_ITEMS];
        for (NSUInteger i = 0; i < range.length; i++) {
            id function = functions[i];
            INXFunctionHandle *handle = function;
            if (function && (![function isKindOfClass:[INXFunctionHandle class]] ||
                             handle->_owner != _owner || handle->_stage != _stage)) {
                _failure = @"visible function handle belongs to another pipeline or stage";
                return;
            }
            ordinals[i] = handle ? handle->_ordinal : 0;
        }
        memcpy((uint32_t *)_ordinals.mutableBytes + range.location, ordinals, range.length * sizeof(uint32_t));
        _failure = nil;
        _revision++;
    }
}
- (void)setFunction:(id<MTLFunctionHandle>)function atIndex:(NSUInteger)index
{
    const id<MTLFunctionHandle> functions[] = {function};
    [self setFunctions:functions withRange:NSMakeRange(index, 1)];
}
@end

static int visible_render_stage(MTLRenderStages stage)
{
    return stage == MTLRenderStageVertex ? 0 : stage == MTLRenderStageFragment ? 1 : -1;
}

static uint32_t wire_caps(uint32_t opcode)
{
    void *reply = NULL;
    size_t length = 0;
    uint32_t mask = 0;
    if (!smb_call(opcode, NULL, 0, &reply, &length) && length == sizeof mask)
        memcpy(&mask, reply, sizeof mask);
    free(reply);
    return mask;
}

static uint32_t visible_stage_caps(void)
{
    if (!smb_on()) return 0;
    static uint32_t mask;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ mask = wire_caps(MW_VISIBLE_CAPS); });
    return mask;
}

static uint32_t compositor_caps(void)
{
    if (!smb_on()) return 0;
    static uint32_t mask;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ mask = wire_caps(MW_COMPOSITOR_CAPS); });
    return mask;
}

@interface INXState : INXObj <MTLRenderPipelineState, MTLComputePipelineState, MTLSamplerState, MTLDepthStencilState> { @public id _desc; uint32_t _gidx; BOOL _logged, _tile;
    uint32_t _visibleStages[3];
    NSArray<INXFunction *> *_visibleFunctions[3];
}
@end
@implementation INXState
+ (Protocol *)proto { return @protocol(MTLRenderPipelineState); }
- (NSMethodSignature *)methodSignatureForSelector:(SEL)s
{
    Protocol *ps[] = { @protocol(MTLComputePipelineState), @protocol(MTLSamplerState), @protocol(MTLDepthStencilState) };
    if (![super respondsToSelector:s]) for (int i = 0; i < 3; i++) for (int req = 1; req >= 0; req--) {
        struct objc_method_description d = protocol_getMethodDescription(ps[i], s, req, YES);
        if (d.types) return [NSMethodSignature signatureWithObjCTypes:d.types];
    }
    return [super methodSignatureForSelector:s];
}
- (NSUInteger)maxTotalThreadsPerThreadgroup { return 1024; }
- (NSUInteger)threadExecutionWidth { return 32; }
- (NSUInteger)staticThreadgroupMemoryLength { return 0; }
- (BOOL)supportIndirectCommandBuffers { return YES; }
- (MTLResourceID)gpuResourceID { MTLResourceID r; r._impl = _rid && [_desc isKindOfClass:[MTLSamplerDescriptor class]] ? (uint64_t)_gidx : (uint64_t)(uintptr_t)(__bridge void *)self; return r; }   /* a sampler on mtlhost: its bindless index */
- (id<MTLFunctionHandle>)visibleHandle:(id<MTLFunction>)function stage:(int)stage
{
    if (stage < 0 || !_rid || !_visibleStages[stage] || !function) return nil;
    NSUInteger index = [_visibleFunctions[stage] indexOfObjectIdenticalTo:(id)function];
    if (index == NSNotFound) return nil;
    INXFunctionHandle *handle = [INXFunctionHandle new];
    handle->_device = _device;
    handle->_owner = self;
    handle->_function = (INXFunction *)function;
    handle->_ordinal = (uint32_t)index + 1;
    handle->_stage = (uint32_t)stage;
    return handle;
}
- (id<MTLFunctionHandle>)functionHandleWithFunction:(id<MTLFunction>)function
{
    return [self visibleHandle:function stage:2];
}
- (id<MTLFunctionHandle>)functionHandleWithFunction:(id<MTLFunction>)function stage:(MTLRenderStages)stage
{
    return [self visibleHandle:function stage:visible_render_stage(stage)];
}
- (id<MTLVisibleFunctionTable>)visibleTable:(MTLVisibleFunctionTableDescriptor *)descriptor stage:(int)stage
{
    NSUInteger count = descriptor.functionCount;
    if (stage < 0 || !_rid || !_visibleStages[stage] || !count || count > MW_VISIBLE_MAX_ITEMS) return nil;
    INXVisibleTable *table = [INXVisibleTable new];
    table->_device = _device;
    table->_owner = self;
    table->_stage = (uint32_t)stage;
    table->_revision = 1;
    table->_ordinals = [NSMutableData dataWithLength:count * sizeof(uint32_t)];
    return table;
}
- (id<MTLVisibleFunctionTable>)newVisibleFunctionTableWithDescriptor:(MTLVisibleFunctionTableDescriptor *)descriptor
{
    return [self visibleTable:descriptor stage:2];
}
- (id<MTLVisibleFunctionTable>)newVisibleFunctionTableWithDescriptor:(MTLVisibleFunctionTableDescriptor *)descriptor stage:(MTLRenderStages)stage
{
    return [self visibleTable:descriptor stage:visible_render_stage(stage)];
}
- (void)dealloc
{
    if (_visibleStages[0] || _visibleStages[1] || _visibleStages[2]) {
        if (_rid) smb_free(_visibleStages[2] ? MW_FREE_COMPUTE_PIPELINE : MW_FREE_RENDER_PIPELINE, _rid);
        for (int i = 0; i < 3; i++) if (_visibleStages[i]) smb_free(MW_FREE_STITCH_STAGE, _visibleStages[i]);
    } else if (_tile) smb_free(MW_FREE_TILE_PIPELINE, _rid);
    else if ([_desc isKindOfClass:[MTLSamplerDescriptor class]]) smb_free(2, _rid);
}
- (NSUInteger)maxTotalThreadsPerObjectThreadgroup { return 1024; }
- (NSUInteger)maxTotalThreadsPerMeshThreadgroup { return 1024; }
- (NSUInteger)objectThreadExecutionWidth { return 32; }
- (NSUInteger)meshThreadExecutionWidth { return 32; }
- (NSUInteger)imageblockSampleLength { return _tile ? 8 : 0; }
- (NSUInteger)imageblockMemoryLengthForDimensions:(MTLSize)d
{
    NSUInteger sample = [self imageblockSampleLength];
    if (!sample || !d.width || !d.height) return 0;
    NSUInteger samples = 1;
    if (_tile && [_desc isKindOfClass:[MTLTileRenderPipelineDescriptor class]]) {
        NSUInteger n = ((MTLTileRenderPipelineDescriptor *)_desc).rasterSampleCount;
        if (n > 1) samples = n;
    }
    if (d.width > NSUIntegerMax / d.height) return 0;
    NSUInteger pixels = d.width * d.height;
    if (samples > NSUIntegerMax / sample) return 0;
    NSUInteger stride = samples * sample;
    if (pixels > NSUIntegerMax / stride) return 0;
    NSUInteger bytes = pixels * stride;
    if (bytes > NSUIntegerMax - 15) return 0;
    return (bytes + 15) & ~(NSUInteger)15;
}
- (BOOL)threadgroupSizeMatchesTileSize { return _tile && ((MTLTileRenderPipelineDescriptor *)_desc).threadgroupSizeMatchesTileSize; }
- (MTLShaderValidation)shaderValidation { return MTLShaderValidationDefault; }
@end

/* ------------------------------------------------------------------------------------------------------------------------------------ */
/* Events and fences */

/* mo-4zvmmv: an event that another process has too. visionOS's render server and its display daemon pass each frame between them with a pair. The value is in the memory of
 * a small IOSurface, which has a Mach port and an XPC form already, and waits are on that address (os_sync_wait_on_address, shared). Such an event is exact: a wait blocks,
 * a listener runs when the value is reached, and a command buffer waits for its turn. An event of this process alone stays as it was: nothing here runs out of order. */
#define EVENT_MAGIC 0x494e5845u   /* 'INXE' */
struct shared_event { _Atomic uint64_t value; uint32_t magic; };
static struct shared_event *shared_event_of(IOSurfaceRef s) { return s && IOSurfaceGetAllocSize(s) >= sizeof(struct shared_event) ? IOSurfaceGetBaseAddress(s) : NULL; }
static uint64_t uptime_ns(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
/* how long a command buffer waits for another process. A GPU ends such a command buffer with an error; here the work goes on, and a line says so */
static uint64_t event_limit_ms(void)
{
    static uint64_t ms; static dispatch_once_t once;
    dispatch_once(&once, ^{ const char *v = getenv("INIX_SOFTMTL_EVENT_MS"); ms = v ? strtoull(v, NULL, 10) : 10000; });
    return ms;
}

@interface INXEventHandle : NSObject <NSSecureCoding> { @public IOSurfaceRef _surface; NSString *_label; mach_port_t _port; }
- (instancetype)initWithSurface:(IOSurfaceRef)surface label:(NSString *)label;
@end
@implementation INXEventHandle   /* in place of MTLSharedEventHandle, as INXTextureHandle is for its class */
+ (BOOL)supportsSecureCoding { return YES; }
- (Class)class { return NSClassFromString(@"MTLSharedEventHandle"); }
- (BOOL)isKindOfClass:(Class)c { return [super isKindOfClass:c] || c == [self class]; }
- (instancetype)initWithSurface:(IOSurfaceRef)surface label:(NSString *)label
{
    self = [super init];
    if (!self || !surface) return nil;
    _surface = (IOSurfaceRef)CFRetain(surface); _label = [label copy];
    return self;
}
- (instancetype)initWithCoder:(NSCoder *)c
{
    xpc_object_t x = [c isKindOfClass:[NSXPCCoder class]] ? [(NSXPCCoder *)c decodeXPCObjectOfType:XPC_TYPE_DICTIONARY forKey:@"event"] : nil;
    IOSurfaceRef s = x ? IOSurfaceLookupFromXPCObject(x) : NULL;
    self = [self initWithSurface:s label:[c decodeObjectOfClass:[NSString class] forKey:@"label"]];
    if (s) CFRelease(s);
    return self;
}
- (void)encodeWithCoder:(NSCoder *)c
{
    if (![c isKindOfClass:[NSXPCCoder class]]) [NSException raise:NSInvalidArgumentException format:@"a shared event handle goes to another process only"];
    [(NSXPCCoder *)c encodeXPCObject:IOSurfaceCreateXPCObject(_surface) forKey:@"event"];
    [c encodeObject:_label forKey:@"label"];
}
- (void)dealloc { if (_port) mach_port_deallocate(mach_task_self(), _port); if (_surface) CFRelease(_surface); }
- (mach_port_t)eventPort { @synchronized (self) { if (!_port) _port = IOSurfaceCreateMachPort(_surface); return _port; } }
- (uint64_t)labelTraceID { return 0; }
- (NSString *)label { return _label; }
@end
static id event_handle_alloc(Class c, SEL s, struct _NSZone *z) NS_RETURNS_RETAINED { (void)c; (void)s; (void)z; return [INXEventHandle alloc]; }

@interface INXEvent : INXObj <MTLSharedEvent, MTLFence> { @public _Atomic uint64_t _value; IOSurfaceRef _shared; struct shared_event *_cell; NSMutableArray *_listeners; BOOL _watching; }
@end
@implementation INXEvent
+ (Protocol *)proto { return @protocol(MTLSharedEvent); }
- (instancetype)initWithDevice:(id)device surface:(IOSurfaceRef)surface label:(NSString *)label
{
    struct shared_event *c = shared_event_of(surface);
    self = [super init];
    if (!self || !c || c->magic != EVENT_MAGIC) { if (surface) fprintf(stderr, "softmtl: surface %u of an event handle is no shared event\n", IOSurfaceGetID(surface)); return nil; }
    _device = device; _label = [label copy]; _shared = (IOSurfaceRef)CFRetain(surface); _cell = c;
    return self;
}
- (void)dealloc { if (_shared) CFRelease(_shared); }
- (struct shared_event *)cell { @synchronized (self) { return _cell; } }
- (uint64_t)signaledValue
{
    uint64_t v; @synchronized (self) { v = atomic_load(_cell ? &_cell->value : &_value); }
    TRACE("event %p signaledValue %llu", self, (unsigned long long)v); return v;
}
- (void)setSignaledValue:(uint64_t)v
{
    TRACE("event %p set %llu", self, (unsigned long long)v);
    struct shared_event *c;
    @synchronized (self) { c = _cell; atomic_store(c ? &c->value : &_value, v); }
    if (c) os_sync_wake_by_address_all((void *)&c->value, sizeof c->value, OS_SYNC_WAKE_BY_ADDRESS_SHARED);   /* an error only says that nobody waits */
}
/* a process that ends while it holds the turn never signals: nothing wakes the waiter then, so each wait has an end */
static BOOL cell_wait(struct shared_event *c, uint64_t v, uint64_t ns)
{
    uint64_t start = uptime_ns(), now, cur;
    while ((cur = atomic_load(&c->value)) < v) {
        if ((now = uptime_ns() - start) >= ns) return NO;
        os_sync_wait_on_address_with_timeout((void *)&c->value, cur, sizeof c->value, OS_SYNC_WAIT_ON_ADDRESS_SHARED, OS_CLOCK_MACH_ABSOLUTE_TIME, ns - now);
    }
    return YES;
}
- (BOOL)waitUntilSignaledValue:(uint64_t)v timeoutMS:(uint64_t)ms
{
    struct shared_event *c = [self cell];
    return c ? cell_wait(c, v, ms > UINT64_MAX / 1000000 ? UINT64_MAX : ms * 1000000) : self.signaledValue >= v;
}
- (void)turnForValue:(uint64_t)v
{
    struct shared_event *c = [self cell];
    if (c && !cell_wait(c, v, event_limit_ms() * 1000000))
        fprintf(stderr, "softmtl: a command buffer went on after %llu ms: event \"%s\" of another process is at %llu, not at %llu\n", (unsigned long long)event_limit_ms(),
                _label.UTF8String ? _label.UTF8String : "", (unsigned long long)self.signaledValue, (unsigned long long)v);
}
- (void)notifyListener:(MTLSharedEventListener *)l atValue:(uint64_t)v block:(MTLSharedEventNotificationBlock)b
{
    TRACE("event %p listener at %llu (now %llu)", self, (unsigned long long)v, (unsigned long long)self.signaledValue);
    dispatch_queue_t q = l.dispatchQueue ? l.dispatchQueue : dispatch_get_global_queue(0, 0);
    if (![self cell]) { dispatch_async(q, ^{ b(self, self.signaledValue); }); return; }
    BOOL start;
    @synchronized (self) {
        if (!_listeners) _listeners = [NSMutableArray array];
        [_listeners addObject:@[ @(v), q, [b copy] ]];
        start = !_watching; _watching = YES;
    }
    if (start) [NSThread detachNewThreadWithBlock:^{ [self watch]; }];
}
/* one thread for each event with waiting listeners. It looks again after 50 ms at the latest: a listener with a lower value can come at any time */
- (void)watch
{
    [NSThread currentThread].name = @"softmtl event listeners";
    for (struct shared_event *c = [self cell];;) {
        uint64_t next = UINT64_MAX, now = atomic_load(&c->value);
        @synchronized (self) {
            for (NSUInteger i = 0; i < _listeners.count;) {
                NSArray *w = _listeners[i]; uint64_t at = [w[0] unsignedLongLongValue];
                if (at > now) { if (at < next) next = at; i++; continue; }
                MTLSharedEventNotificationBlock b = w[2];
                [_listeners removeObjectAtIndex:i];
                dispatch_async((dispatch_queue_t)w[1], ^{ b(self, now); });
            }
            if (!_listeners.count) { _watching = NO; return; }
        }
        cell_wait(c, next, 50 * 1000000);
    }
}
- (MTLSharedEventHandle *)newSharedEventHandle
{
    @synchronized (self) {
        if (!_shared) {
            IOSurfaceRef s = IOSurfaceCreate((__bridge CFDictionaryRef)@{ (__bridge id)kIOSurfaceWidth: @64, (__bridge id)kIOSurfaceHeight: @1,
                                                                           (__bridge id)kIOSurfaceBytesPerElement: @1, (__bridge id)kIOSurfacePixelFormat: @((uint32_t)'L008') });
            struct shared_event *c = shared_event_of(s);
            if (!c) { fprintf(stderr, "softmtl: no surface for a shared event\n"); if (s) CFRelease(s); return nil; }
            c->magic = EVENT_MAGIC; atomic_store(&c->value, atomic_load(&_value));
            _shared = s; _cell = c;
        }
        return (MTLSharedEventHandle *)[[INXEventHandle alloc] initWithSurface:_shared label:_label];
    }
}
@end

/* ------------------------------------------------------------------------------------------------------------------------------------ */
/* Command encoders. Blit commands are recorded as blocks and run on commit. Without the GPU bridge compute and render work is counted, not
 * run. With it (10.INIX-710, INIX_SOFTMTL_GPU) each compute or render encoder records a segment of mtlhost commands (mtlwire.h MR_*) and the
 * resources it touches; at commit, in order with the blit blocks, a segment's resources are copied to mtlhost, the commands run there on the
 * 4.INIX-598 Vulkan runtime and the resources are copied back. A segment that cannot run (a resource or pipeline mtlhost does not have, a
 * command the bridge does not carry) is reported on stderr as not executed, with the reason. */

static struct { _Atomic unsigned long runs, failed, dispatches, draws, skipped, notrun; } gpust;
static void gpu_summary(void)
{
    if (!smb_on()) return;
    fprintf(stderr, "softmtl: gpu: summary: %lu runs on mtlhost (%lu dispatches, %lu draws), %lu runs failed, %lu dispatches or draws skipped (pipeline not on the host), %lu not carried\n",
            atomic_load(&gpust.runs), atomic_load(&gpust.dispatches), atomic_load(&gpust.draws), atomic_load(&gpust.failed), atomic_load(&gpust.skipped), atomic_load(&gpust.notrun));
}

@interface INXSeg : NSObject {
@public NSMutableData *_cmd; NSMutableOrderedSet *_res; NSMutableString *_why; NSUInteger _dispatches, _draws; NSString *_label;
    NSMutableOrderedSet<id<INIXSurfaceSync>> *_surfaces;
    NSMutableSet<INXTexture *> *_cleared;
    NSMutableSet<INXTexture *> *_writtenTex;
    NSMutableSet<INXState *> *_pipelines;
    BOOL _visible, _rateMapped;
}
@end
@implementation INXSeg
@end

@interface INXQueue : INXObj <MTLCommandQueue> { @public dispatch_queue_t _serial; }
- (dispatch_queue_t)serial;
@end

@interface INXCmdBuf : INXObj <MTLCommandBuffer> {
@public id _queue; NSMutableArray *_ops; NSMutableArray *_scheduled, *_completed; MTLCommandBufferStatus _status;
    NSMutableOrderedSet<id<INIXSurfaceSync>> *_surfaces;
    BOOL _submissionSucceeded;
    NSUInteger _dispatches, _draws, _protectionOptions; NSError *_error; dispatch_group_t _submitted, _done; BOOL _retained; NSMutableDictionary *_user;
}
@end

@interface INXRateMap : INXObj <MTLRasterizationRateMap> { @public IMRateMap *_map; }
@end

@interface INXEncoder : INXObj <MTLBlitCommandEncoder, MTLComputeCommandEncoder, MTLRenderCommandEncoder> {
@public INXCmdBuf *_cb; int _kind; INXSeg *_seg; INXState *_pipe; id _bufs[3][31];   /* _kind 1 compute 2 render; _bufs: for set*BufferOffset */
    INXVisibleTable *_visibleTables[3][31];
    uint64_t _visibleRevisions[3][31];
    NSUInteger _tileWidth, _tileHeight, _tileRenderWidth, _tileRenderHeight, _renderBegin;
    BOOL _tileConfigured;
    int32_t _cull[2];   /* MTLCullMode, MTLWinding */
}
@end

static void seg_rec(INXSeg *g, uint32_t kind, const void *a, size_t na, const void *b, size_t nb)
{
    struct mw_rec r = { kind, 0, na + nb };
    [g->_cmd appendBytes:&r length:sizeof r]; if (na) [g->_cmd appendBytes:a length:na]; if (nb) [g->_cmd appendBytes:b length:nb];
}
static void seg_refuse(INXSeg *g, NSString *why) { if (!g->_why) g->_why = [NSMutableString stringWithString:why]; }
static void track_surface(NSMutableOrderedSet<id<INIXSurfaceSync>> *surfaces, INXTexture *texture)
{
    INXTexture *root = tex_root(texture);
    if (!root) return;
    id<INIXSurfaceSync> surface = (__bridge id)root->_iosurface;
    if ([surface respondsToSelector:@selector(inixBeginMetalWrite)]) [surfaces addObject:surface];
}

static void track_blit(INXCmdBuf *cb, id<MTLTexture> dst, NSUInteger level, NSUInteger slice)
{
    if (![(id)dst isKindOfClass:[INXTexture class]]) return;
    INXTexture *texture = (INXTexture *)dst;
    if (level + texture->_lv0 == 0 && slice + texture->_sl0 == 0) track_surface(cb->_surfaces, texture);
}

static BOOL blit_write(id<MTLTexture> dst, MTLRegion region, NSUInteger level, NSUInteger slice,
                       const void *bytes, NSUInteger row, NSUInteger image, BOOL rebuild)
{
    if ([(id)dst isKindOfClass:[INXTexture class]])
        return [(INXTexture *)dst writeRegion:region level:level slice:slice bytes:bytes row:row image:image rebuild:rebuild];
    [dst replaceRegion:region mipmapLevel:level slice:slice withBytes:bytes bytesPerRow:row bytesPerImage:image];
    return YES;
}

/* mo-4zvmmv: mipmaps. Metal makes them for the colour formats that can be filtered, and leaves the filter open. Here a texel is the mean of the area that it covers in the level
 * above, so each level keeps the mean of level 0, at odd sizes too. sRGB components are averaged in linear light, as a GPU filters them. */
enum mip_kind { MIP_NONE, MIP_UNORM8, MIP_SRGB8, MIP_SNORM8, MIP_UNORM16, MIP_SNORM16, MIP_HALF, MIP_FLOAT, MIP_UNORM10A2, MIP_FLOAT11, MIP_XR10, MIP_XR10_SRGB };
static enum mip_kind mip_format(MTLPixelFormat f, int *components)
{
    *components = 1;
    switch (f) {
    case MTLPixelFormatA8Unorm: case MTLPixelFormatR8Unorm: return MIP_UNORM8;
    case MTLPixelFormatR8Unorm_sRGB: return MIP_SRGB8;
    case MTLPixelFormatR8Snorm: return MIP_SNORM8;
    case MTLPixelFormatR16Unorm: return MIP_UNORM16;
    case MTLPixelFormatR16Snorm: return MIP_SNORM16;
    case MTLPixelFormatR16Float: return MIP_HALF;
    case MTLPixelFormatR32Float: return MIP_FLOAT;
    default: break;
    }
    *components = 2;
    switch (f) {
    case MTLPixelFormatRG8Unorm: return MIP_UNORM8;
    case MTLPixelFormatRG8Unorm_sRGB: return MIP_SRGB8;
    case MTLPixelFormatRG8Snorm: return MIP_SNORM8;
    case MTLPixelFormatRG16Unorm: return MIP_UNORM16;
    case MTLPixelFormatRG16Snorm: return MIP_SNORM16;
    case MTLPixelFormatRG16Float: return MIP_HALF;
    case MTLPixelFormatRG32Float: return MIP_FLOAT;
    default: break;
    }
    *components = 4;
    switch (f) {
    case MTLPixelFormatRGBA8Unorm: case MTLPixelFormatBGRA8Unorm: return MIP_UNORM8;
    case MTLPixelFormatRGBA8Unorm_sRGB: case MTLPixelFormatBGRA8Unorm_sRGB: return MIP_SRGB8;
    case MTLPixelFormatRGBA8Snorm: return MIP_SNORM8;
    case MTLPixelFormatRGBA16Unorm: return MIP_UNORM16;
    case MTLPixelFormatRGBA16Snorm: return MIP_SNORM16;
    case MTLPixelFormatRGBA16Float: return MIP_HALF;
    case MTLPixelFormatRGBA32Float: return MIP_FLOAT;
    case MTLPixelFormatBGRA10_XR: return MIP_XR10;
    case MTLPixelFormatBGRA10_XR_sRGB: return MIP_XR10_SRGB;
    case MTLPixelFormatRGB10A2Unorm: case MTLPixelFormatBGR10A2Unorm: return MIP_UNORM10A2;
    case MTLPixelFormatRG11B10Float: *components = 3; return MIP_FLOAT11;
    default: return MIP_NONE;
    }
}
/* the unsigned floats of RG11B10Float: a half without its sign and with M mantissa bits */
static float small_float(uint32_t v, int m) { uint16_t h = (uint16_t)(v << (10 - m)); __fp16 f; memcpy(&f, &h, 2); return f; }
static uint32_t to_small_float(float v, int m)
{
    __fp16 f = v > 0 ? (__fp16)v : 0; uint16_t h; memcpy(&h, &f, 2);
    uint32_t r = ((uint32_t)h + (1u << (9 - m))) >> (10 - m), infinity = 31u << m;
    return isnan(v) ? infinity | 1 : r > infinity ? infinity : r;
}
/* the sRGB transform and its inverse, odd about 0 for the extended range */
static float from_srgb(float v) { float a = fabsf(v); return copysignf(a <= 0.04045f ? a / 12.92f : powf((a + 0.055f) / 1.055f, 2.4f), v); }
static float to_srgb(float v) { float a = fabsf(v); return copysignf(a <= 0.0031308f ? a * 12.92f : 1.055f * powf(a, 1 / 2.4f) - 0.055f, v); }
/* the colours of BGRA10_XR_sRGB by their 10-bit code: a window's layer has millions of them */
static const float *xr10_linear(void)
{
    static float v[1024]; static dispatch_once_t once;
    dispatch_once(&once, ^{ for (int i = 0; i < 1024; i++) v[i] = from_srgb((i - 384) / 510.0f); });
    return v;
}
static void mip_read(const uint8_t *s, enum mip_kind kind, int n, float *v)
{
    uint32_t w;
    if (kind == MIP_XR10 || kind == MIP_XR10_SRGB) {
        uint16_t c[4]; memcpy(c, s, 8); const float *linear = kind == MIP_XR10_SRGB ? xr10_linear() : NULL;
        for (int i = 0; i < 3; i++) v[i] = linear ? linear[c[i] >> 6] : ((c[i] >> 6) - 384) / 510.0f;
        v[3] = fminf(fmaxf(((c[3] >> 6) - 384) / 510.0f, 0), 1);
        return;
    }
    if (kind == MIP_UNORM10A2) { memcpy(&w, s, 4); for (int i = 0; i < 3; i++) v[i] = (w >> 10 * i & 1023) / 1023.0f; v[3] = (w >> 30) / 3.0f; return; }
    if (kind == MIP_FLOAT11) { memcpy(&w, s, 4); v[0] = small_float(w & 2047, 6); v[1] = small_float(w >> 11 & 2047, 6); v[2] = small_float(w >> 22, 5); return; }
    for (int i = 0; i < n; i++)
        switch (kind) {
        case MIP_SRGB8: if (i < 3) { v[i] = from_srgb(s[i] / 255.0f); break; } /* alpha is linear */ __attribute__((fallthrough));
        case MIP_UNORM8: v[i] = s[i] / 255.0f; break;
        case MIP_SNORM8: v[i] = fmaxf((int8_t)s[i] / 127.0f, -1); break;
        case MIP_UNORM16: { uint16_t c; memcpy(&c, s + 2 * i, 2); v[i] = c / 65535.0f; break; }
        case MIP_SNORM16: { int16_t c; memcpy(&c, s + 2 * i, 2); v[i] = fmaxf(c / 32767.0f, -1); break; }
        case MIP_HALF: { __fp16 c; memcpy(&c, s + 2 * i, 2); v[i] = c; break; }
        default: memcpy(v + i, s + 4 * i, 4); break;
        }
}
static void mip_write(uint8_t *d, enum mip_kind kind, int n, const float *v)
{
    if (kind == MIP_XR10 || kind == MIP_XR10_SRGB) {
        uint16_t c[4];
        for (int i = 0; i < 4; i++) c[i] = (uint16_t)((int)fminf(fmaxf(floorf((kind == MIP_XR10_SRGB && i < 3 ? to_srgb(v[i]) : v[i]) * 510 + 384.5f), 0), 1023) << 6);
        memcpy(d, c, 8); return;
    }
    if (kind == MIP_UNORM10A2) { uint32_t w = (uint32_t)lrintf(v[3] * 3) << 30; for (int i = 0; i < 3; i++) w |= (uint32_t)lrintf(v[i] * 1023) << 10 * i; memcpy(d, &w, 4); return; }
    if (kind == MIP_FLOAT11) { uint32_t w = to_small_float(v[0], 6) | to_small_float(v[1], 6) << 11 | to_small_float(v[2], 5) << 22; memcpy(d, &w, 4); return; }
    for (int i = 0; i < n; i++)
        switch (kind) {
        case MIP_SRGB8: if (i < 3) { d[i] = (uint8_t)lrintf(255 * to_srgb(v[i])); break; } __attribute__((fallthrough));
        case MIP_UNORM8: d[i] = (uint8_t)lrintf(v[i] * 255); break;
        case MIP_SNORM8: d[i] = (uint8_t)(int8_t)lrintf(v[i] * 127); break;
        case MIP_UNORM16: { uint16_t c = (uint16_t)lrintf(v[i] * 65535); memcpy(d + 2 * i, &c, 2); break; }
        case MIP_SNORM16: { int16_t c = (int16_t)lrintf(v[i] * 32767); memcpy(d + 2 * i, &c, 2); break; }
        case MIP_HALF: { __fp16 c = (__fp16)v[i]; memcpy(d + 2 * i, &c, 2); break; }
        default: memcpy(d + 4 * i, v + i, 4); break;
        }
}
/* the texels FIRST to LAST of FROM that texel I of TO covers on one axis, and how much of texel K it covers, in parts of FROM */
static void mip_span(NSUInteger i, NSUInteger from, NSUInteger to, NSUInteger *first, NSUInteger *last) { *first = i * from / to; *last = ((i + 1) * from - 1) / to; }
static float mip_part(NSUInteger i, NSUInteger k, NSUInteger from, NSUInteger to)
{
    NSUInteger start = MAX(k * to, i * from), end = MIN((k + 1) * to, (i + 1) * from);
    return (float)(end - start) / from;
}
/* LEVEL of SLICE from the level above it */
static BOOL mip_level(id<MTLTexture> t, NSUInteger slice, NSUInteger level)
{
    int n; enum mip_kind kind = mip_format(t.pixelFormat, &n);
    NSUInteger size = pixfmt(t.pixelFormat).bytes, from[3], to[3], of[3] = { t.width, t.height, t.depth };
    for (int a = 0; a < 3; a++) { from[a] = levels_dim(of[a], level - 1); to[a] = levels_dim(of[a], level); }
    NSUInteger srow = from[0] * size, simage = srow * from[1], drow = to[0] * size, dimage = drow * to[1];
    uint8_t *src = malloc(simage * from[2]), *dst = malloc(dimage * to[2]);
    BOOL ok = src && dst;
    if (ok) {
        [t getBytes:src bytesPerRow:srow bytesPerImage:simage fromRegion:MTLRegionMake3D(0, 0, 0, from[0], from[1], from[2]) mipmapLevel:level - 1 slice:slice];
        for (NSUInteger z = 0; z < to[2]; z++) for (NSUInteger y = 0; y < to[1]; y++) for (NSUInteger x = 0; x < to[0]; x++) {
            NSUInteger x0, x1, y0, y1, z0, z1; float sum[4] = { 0 }, v[4];
            mip_span(x, from[0], to[0], &x0, &x1); mip_span(y, from[1], to[1], &y0, &y1); mip_span(z, from[2], to[2], &z0, &z1);
            for (NSUInteger c = z0; c <= z1; c++) for (NSUInteger b = y0; b <= y1; b++) for (NSUInteger a = x0; a <= x1; a++) {
                float part = mip_part(x, a, from[0], to[0]) * mip_part(y, b, from[1], to[1]) * mip_part(z, c, from[2], to[2]);
                mip_read(src + c * simage + b * srow + a * size, kind, n, v);
                for (int i = 0; i < n; i++) sum[i] += part * v[i];
            }
            mip_write(dst + z * dimage + y * drow + x * size, kind, n, sum);
        }
        ok = blit_write(t, MTLRegionMake3D(0, 0, 0, to[0], to[1], to[2]), level, slice, dst, drow, dimage, YES);
    }
    free(src); free(dst);
    return ok;
}

static uint32_t seg_use(INXSeg *g, id r)
{
    if (!r) return 0;
    if ([r isKindOfClass:[INXBuffer class]]) {
        INXBuffer *b = r;
        if (!b->_rid) { seg_refuse(g, [NSString stringWithFormat:@"buffer of %lu bytes not on the host: %@", (unsigned long)b->_length, b->_gpuerr]); return 0; }
        [g->_res addObject:b]; return b->_rid;
    }
    if ([r isKindOfClass:[INXTexture class]]) {
        INXTexture *t = gpu_tex(r);
        if (!t) { INXTexture *x = r; seg_refuse(g, [NSString stringWithFormat:@"texture %lux%lu format %lu not on the host: %@", (unsigned long)x->_d.width, (unsigned long)x->_d.height,
                                                    (unsigned long)x->_d.pixelFormat, x->_gpuerr ? x->_gpuerr : @"a view"]); return 0; }
        [g->_res addObject:tex_host(t)];   /* a view's contents are its root's (10.INIX-714) */
        if (t->_parent) [g->_res addObject:t];   /* kept alive until the run; gpu_run sends roots only */
        return t->_rid;
    }
    if ([r isKindOfClass:objc_getClass("INXHeap")]) return 0;   /* heap resources are their own objects here */
    seg_refuse(g, [NSString stringWithFormat:@"resource %s is not softmtl's", class_getName([r class])]);
    return 0;
}
static void seg_mark_tex_written(INXSeg *g, id<MTLTexture> tex)
{
    if (!g || ![(id)tex isKindOfClass:[INXTexture class]]) return;
    INXTexture *root = tex_host((INXTexture *)tex);
    if (!root) return;
    track_surface(g->_surfaces, root);
    if (!g->_writtenTex) g->_writtenTex = [NSMutableSet set];
    [g->_writtenTex addObject:root];
}
/* an attachment's texture; in a level or slice other than 0, a 2D view of that level and slice, which the host draws into (10.INIX-714) */
static uint32_t att_use(INXSeg *g, MTLRenderPassAttachmentDescriptor *a, NSUInteger layers)
{
    id<MTLTexture> t = a.texture;
    if ([(id)t isKindOfClass:[INXTexture class]]) {
        track_surface(g->_surfaces, (INXTexture *)t);
        seg_mark_tex_written(g, t);
    }
    if (a.depthPlane) { seg_refuse(g, @"render pass into a 3D texture plane"); return 0; }
    if (a.level || a.slice) {
        MTLTextureType type = t.sampleCount > 1
            ? (layers > 1 ? MTLTextureType2DMultisampleArray : MTLTextureType2DMultisample)
            : (layers > 1 ? MTLTextureType2DArray : MTLTextureType2D);
        t = [t newTextureViewWithPixelFormat:t.pixelFormat textureType:type levels:NSMakeRange(a.level, 1) slices:NSMakeRange(a.slice, layers)];
        if (!t || !((INXTexture *)t)->_rid) { seg_refuse(g, [NSString stringWithFormat:@"render pass into level %lu slice %lu: no host view", (unsigned long)a.level, (unsigned long)a.slice]); return 0; }
    }
    return seg_use(g, t);
}
/* 10.INIX-719: the resolve texture of a multisample attachment (colour INDEX 0-7, or -1 for depth) as MR_RESOLVE, when the store action resolves */
static void res_use(INXSeg *g, MTLRenderPassAttachmentDescriptor *a, int index, NSUInteger layers)
{
    if (!a.resolveTexture) return;
    if (a.storeAction != MTLStoreActionMultisampleResolve && a.storeAction != MTLStoreActionStoreAndMultisampleResolve) return;
    if ([(id)a.resolveTexture isKindOfClass:[INXTexture class]]) {
        track_surface(g->_surfaces, (INXTexture *)a.resolveTexture);
        seg_mark_tex_written(g, a.resolveTexture);
    }
    id<MTLTexture> target = a.resolveTexture;
    if (a.resolveDepthPlane || (index < 0 && (a.resolveLevel || a.resolveSlice))) {
        seg_refuse(g, @"multisample resolve into an unsupported subresource"); return;
    }
    if (a.resolveLevel || a.resolveSlice ||
        (layers == 1 && index >= 0 && target.pixelFormat == MTLPixelFormatRGBA16Float &&
         (target.textureType == MTLTextureType2DArray || target.mipmapLevelCount > 1))) {
        if (target.sampleCount != 1 ||
            (target.textureType != MTLTextureType2D && target.textureType != MTLTextureType2DArray) ||
            a.resolveLevel >= target.mipmapLevelCount || a.resolveSlice >= target.arrayLength ||
            layers > target.arrayLength - a.resolveSlice) {
            seg_refuse(g, @"invalid colour resolve subresource"); return;
        }
        MTLTextureType type = layers > 1 ? MTLTextureType2DArray : MTLTextureType2D;
        target = [target newTextureViewWithPixelFormat:target.pixelFormat textureType:type
                                              levels:NSMakeRange(a.resolveLevel, 1) slices:NSMakeRange(a.resolveSlice, layers)];
        if (!target) { seg_refuse(g, @"cannot create the colour resolve view"); return; }
    }
    int filter = index < 0 ? (int)((MTLRenderPassDepthAttachmentDescriptor *)a).depthResolveFilter : 0;
    struct mr_resolve r = { index, seg_use(g, target), filter, 0 };
    seg_rec(g, MR_RESOLVE, &r, sizeof r, NULL, 0);
}
@implementation INXEncoder
+ (Protocol *)proto { return @protocol(MTLRenderCommandEncoder); }
- (NSMethodSignature *)methodSignatureForSelector:(SEL)s
{
    Protocol *ps[] = { @protocol(MTLBlitCommandEncoder), @protocol(MTLComputeCommandEncoder) };
    if (![super respondsToSelector:s]) for (int i = 0; i < 2; i++) for (int req = 1; req >= 0; req--) {
        struct objc_method_description d = protocol_getMethodDescription(ps[i], s, req, YES);
        if (d.types) return [NSMethodSignature signatureWithObjCTypes:d.types];
    }
    return [super methodSignatureForSelector:s];
}
- (void)forwardInvocation:(NSInvocation *)inv
{
    /* state setters (set*, use*, memoryBarrier*, update/wait fences) only matter to execution, which this device does not do */
    const char *n = sel_getName(inv.selector);
    if (_seg) {   /* with the bridge: a command it does not carry */
        if (!strncmp(n, "dispatch", 8) || !strncmp(n, "draw", 4) || !strncmp(n, "execute", 7)) {
            atomic_fetch_add(&gpust.notrun, 1); fprintf(stderr, "softmtl: gpu: not executed: %s (not carried by the bridge)\n", n); return; }
        if (!strncmp(n, "set", 3) || !strncmp(n, "use", 3)) {
            static NSMutableSet *seen; @synchronized ([INXEncoder class]) { if (!seen) seen = [NSMutableSet set];
                NSString *k = @(n); if (![seen containsObject:k]) { [seen addObject:k]; fprintf(stderr, "softmtl: gpu: ignored %s (not carried by the bridge)\n", n); } }
            return;
        }
    }
    if (!strncmp(n, "set", 3) || !strncmp(n, "use", 3) || !strncmp(n, "memoryBarrier", 13) || !strncmp(n, "updateFence", 11) ||
        !strncmp(n, "waitForFence", 12) || !strncmp(n, "pushDebugGroup", 14) || !strncmp(n, "popDebugGroup", 13) || !strncmp(n, "insertDebugSignpost", 19)) return;
    if (!strncmp(n, "dispatch", 8)) { _cb->_dispatches++; return; }
    if (!strncmp(n, "draw", 4)) { _cb->_draws++; return; }
    [super forwardInvocation:inv];
}
- (void)endEncoding { if (_seg && _kind == 2) seg_rec(_seg, MR_REND, NULL, 0, NULL, 0); }
/* not in the public headers; read by CoreRE (observed, 10.INIX-710): a number naming the encoder */
- (uint64_t)globalTraceObjectID { static _Atomic uint64_t n; return atomic_fetch_add(&n, 1) + 1; }

/* ---- 10.INIX-710: compute and render commands for the bridge. Without it they count, as before. ---- */
- (void)bind:(int)stage buffer:(id<MTLBuffer>)b offset:(NSUInteger)o index:(NSUInteger)i
{
    if (!_seg || i >= 31) return;
    _bufs[stage][i] = b;
    _visibleTables[stage][i] = nil;
    if (stage == 0) { struct { int32_t slot; uint32_t id; uint64_t off; } w = { (int32_t)i, seg_use(_seg, b), o }; seg_rec(_seg, MR_VBUF, &w, sizeof w, NULL, 0); }
    else { struct { int32_t stage, slot; uint32_t id, pad; uint64_t off; } w = { stage, (int32_t)i, seg_use(_seg, b), 0, o }; seg_rec(_seg, MR_SETBUF, &w, sizeof w, NULL, 0); }
}
- (void)bindVisibleTable:(id<MTLVisibleFunctionTable>)resource stage:(uint32_t)stage index:(NSUInteger)index
{
    if (!_seg) return;
    _seg->_visible = YES;
    if (index >= 31 || (resource && ![(id)resource isKindOfClass:[INXVisibleTable class]])) {
        seg_refuse(_seg, @"invalid visible function table binding");
        return;
    }
    _bufs[stage][index] = nil;
    INXVisibleTable *table = (INXVisibleTable *)resource;
    _visibleTables[stage][index] = table;
    _visibleRevisions[stage][index] = 0;
    if (!table) {
        struct mr_visible_table w = {stage, (uint32_t)index, 0, 0};
        seg_rec(_seg, MR_VISIBLE_TABLE, &w, sizeof w, NULL, 0);
        return;
    }
    @synchronized (table) {
        if (table->_stage != stage || ((INXState *)table->_owner)->_device != _device || table->_failure) {
            seg_refuse(_seg, table->_failure ?: @"visible function table belongs to another device or stage");
            return;
        }
        if (!_seg->_pipelines) _seg->_pipelines = [NSMutableSet set];
        [_seg->_pipelines addObject:table->_owner];
    }
}
- (void)refreshVisibleTablesForStage:(uint32_t)stage
{
    // Each draw or dispatch uses the table contents when that command is encoded.
    for (uint32_t index = 0; index < 31; index++) {
        INXVisibleTable *table = _visibleTables[stage][index];
        if (!table) continue;
        @synchronized (table) {
            if (table->_failure) {
                seg_refuse(_seg, table->_failure);
                return;
            }
            if (_visibleRevisions[stage][index] == table->_revision) continue;
            INXState *owner = table->_owner;
            struct mr_visible_table w = {stage, index, owner->_visibleStages[stage],
                                         (uint32_t)(table->_ordinals.length / sizeof(uint32_t))};
            seg_rec(_seg, MR_VISIBLE_TABLE, &w, sizeof w, table->_ordinals.bytes, table->_ordinals.length);
            _visibleRevisions[stage][index] = table->_revision;
        }
    }
}
- (void)bindVisibleTables:(const id<MTLVisibleFunctionTable> [])tables stage:(uint32_t)stage range:(NSRange)range
{
    if (!_seg) return;
    if (range.location > 31 || range.length > 31 - range.location || (!tables && range.length)) {
        _seg->_visible = YES;
        seg_refuse(_seg, @"visible function table binding range is out of bounds");
        return;
    }
    for (NSUInteger i = 0; i < range.length; i++)
        [self bindVisibleTable:tables[i] stage:stage index:range.location + i];
}
- (void)bind:(int)stage bytes:(const void *)p length:(NSUInteger)n index:(NSUInteger)i
{
    if (!_seg) return;
    if (i < 31) _visibleTables[stage][i] = nil;
    int32_t w[2] = { stage, (int32_t)i }; seg_rec(_seg, MR_BYTES, w, 8, p, n);
}
- (void)bind:(int)stage texture:(id<MTLTexture>)t index:(NSUInteger)i
{
    if (!_seg) return;
    /* Only compute/tile bindings or shaderWrite textures can modify a bound texture. */
    if (t && [(id)t isKindOfClass:[INXTexture class]] &&
        (stage == 2 || (((INXTexture *)t)->_d.usage & MTLTextureUsageShaderWrite)))
        seg_mark_tex_written(_seg, t);
    struct { int32_t stage, slot; uint32_t id; } w = { stage, (int32_t)i, seg_use(_seg, t) }; seg_rec(_seg, MR_SETTEX, &w, sizeof w, NULL, 0);
}
- (void)bind:(int)stage sampler:(id<MTLSamplerState>)s index:(NSUInteger)i
{
    if (!_seg) return;
    INXState *x = (INXState *)s;
    if (s && !x->_rid) seg_refuse(_seg, [NSString stringWithFormat:@"sampler not on the host: %@", x->_gpuerr]);
    struct { int32_t stage, slot; uint32_t id; } w = { stage, (int32_t)i, s ? x->_rid : 0 }; seg_rec(_seg, MR_SETSAMP, &w, sizeof w, NULL, 0);
}
- (BOOL)runnable:(const char *)what
{
    if (_pipe && _pipe->_tile) {
        seg_refuse(_seg, @"tile pipeline requires dispatchThreadsPerTile:");
        return NO;
    }
    if (!_pipe || !_pipe->_rid) {
        atomic_fetch_add(&gpust.skipped, 1);
        if (_pipe && !_pipe->_logged) { _pipe->_logged = YES; fprintf(stderr, "softmtl: gpu: not executed: %s with pipeline %s: %s\n", what, _pipe->_label.UTF8String ?: "(unlabelled)", _pipe->_gpuerr.UTF8String ?: "?"); }
        if (!_pipe) fprintf(stderr, "softmtl: gpu: not executed: %s without a pipeline\n", what);
        return NO;
    }
    if (_seg->_visible) {
        if (_kind == 1) [self refreshVisibleTablesForStage:2];
        else {
            [self refreshVisibleTablesForStage:0];
            [self refreshVisibleTablesForStage:1];
        }
    }
    return YES;
}
/* compute */
- (void)setComputePipelineState:(id<MTLComputePipelineState>)p
{
    if (!_seg) return;
    _pipe = (INXState *)p;
    if (!_pipe || !_pipe->_rid) return;
    if (_pipe->_visibleStages[2]) {
        _seg->_visible = YES;
        if (!_seg->_pipelines) _seg->_pipelines = [NSMutableSet set];
        [_seg->_pipelines addObject:_pipe];
    }
    seg_rec(_seg, MR_CPIPE, &_pipe->_rid, 4, NULL, 0);
}
- (void)setVisibleFunctionTable:(id<MTLVisibleFunctionTable>)table atBufferIndex:(NSUInteger)index
{ [self bindVisibleTable:table stage:2 index:index]; }
- (void)setVisibleFunctionTables:(const id<MTLVisibleFunctionTable> [])tables withBufferRange:(NSRange)range
{ [self bindVisibleTables:tables stage:2 range:range]; }
- (void)setBuffer:(id<MTLBuffer>)b offset:(NSUInteger)o atIndex:(NSUInteger)i { [self bind:2 buffer:b offset:o index:i]; }
- (void)setBufferOffset:(NSUInteger)o atIndex:(NSUInteger)i { if (i < 31) [self bind:2 buffer:_bufs[2][i] offset:o index:i]; }
- (void)setBuffers:(const id<MTLBuffer> [])b offsets:(const NSUInteger [])o withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self bind:2 buffer:b[k] offset:o[k] index:r.location + k]; }
- (void)setBytes:(const void *)p length:(NSUInteger)n atIndex:(NSUInteger)i { [self bind:2 bytes:p length:n index:i]; }
- (void)setTexture:(id<MTLTexture>)t atIndex:(NSUInteger)i { [self bind:2 texture:t index:i]; }
- (void)setTextures:(const id<MTLTexture> [])t withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self bind:2 texture:t[k] index:r.location + k]; }
- (void)setSamplerState:(id<MTLSamplerState>)s atIndex:(NSUInteger)i { [self bind:2 sampler:s index:i]; }
- (void)setSamplerStates:(const id<MTLSamplerState> [])s withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self bind:2 sampler:s[k] index:r.location + k]; }
- (void)setThreadgroupMemoryLength:(NSUInteger)n atIndex:(NSUInteger)i { if (!_seg) return; int32_t w[2] = { (int32_t)i, (int32_t)n }; seg_rec(_seg, MR_TGMEM, w, 8, NULL, 0); }
- (void)setImageblockWidth:(NSUInteger)width height:(NSUInteger)height
{
    if (!_seg) return;
    if (!width || !height || width > UINT32_MAX || height > UINT32_MAX) {
        seg_refuse(_seg, @"invalid imageblock dimensions");
        return;
    }
    struct mr_imageblock_size size = { (uint32_t)width, (uint32_t)height };
    seg_rec(_seg, MR_IMAGEBLOCK_SIZE, &size, sizeof size, NULL, 0);
}
- (void)dispatch:(MTLSize)g threads:(MTLSize)t counted:(int)threads
{
    if (!_seg) { _cb->_dispatches++; return; }
    if (![self runnable:"dispatch"]) return;
    struct { uint32_t g[3], t[3]; int32_t th; } w = { { (uint32_t)g.width, (uint32_t)g.height, (uint32_t)g.depth }, { (uint32_t)t.width, (uint32_t)t.height, (uint32_t)t.depth }, threads };
    seg_rec(_seg, MR_DISPATCH, &w, sizeof w, NULL, 0); _seg->_dispatches++;
}
- (void)dispatchThreadgroups:(MTLSize)g threadsPerThreadgroup:(MTLSize)t { [self dispatch:g threads:t counted:0]; }
/* 10.INIX-719: indirect dispatches and draws; the argument buffer's contents go with the run like any other buffer */
- (void)dispatchThreadgroupsWithIndirectBuffer:(id<MTLBuffer>)b indirectBufferOffset:(NSUInteger)o threadsPerThreadgroup:(MTLSize)t
{
    if (!_seg) { _cb->_dispatches++; return; }
    if (![self runnable:"indirect dispatch"]) return;
    struct mr_dispatchind w = { seg_use(_seg, b), 0, o, { (uint32_t)t.width, (uint32_t)t.height, (uint32_t)t.depth }, 0 };
    seg_rec(_seg, MR_DISPATCHIND, &w, sizeof w, NULL, 0); _seg->_dispatches++;
}
- (void)drawPrimitives:(MTLPrimitiveType)t indirectBuffer:(id<MTLBuffer>)b indirectBufferOffset:(NSUInteger)o
{
    if (!_seg) { _cb->_draws++; return; }
    if (![self runnable:"indirect draw"]) return;
    struct mr_drawind w = { (int32_t)t, seg_use(_seg, b), o };
    seg_rec(_seg, MR_DRAWIND, &w, sizeof w, NULL, 0); _seg->_draws++;
}
- (void)drawIndexedPrimitives:(MTLPrimitiveType)t indexType:(MTLIndexType)it indexBuffer:(id<MTLBuffer>)ib indexBufferOffset:(NSUInteger)io
               indirectBuffer:(id<MTLBuffer>)b indirectBufferOffset:(NSUInteger)o
{
    if (!_seg) { _cb->_draws++; return; }
    if (![self runnable:"indexed indirect draw"]) return;
    struct mr_drawidxind w = { (int32_t)t, it == MTLIndexTypeUInt32, seg_use(_seg, ib), seg_use(_seg, b), io, o };
    seg_rec(_seg, MR_DRAWIDXIND, &w, sizeof w, NULL, 0); _seg->_draws++;
}
- (void)dispatchThreads:(MTLSize)g threadsPerThreadgroup:(MTLSize)t { [self dispatch:g threads:t counted:1]; }
- (void)useResource:(id<MTLResource>)r usage:(MTLResourceUsage)u
{
    if (!_seg) return;
    if ((u & MTLResourceUsageWrite) && [(id)r isKindOfClass:[INXTexture class]]) seg_mark_tex_written(_seg, (id<MTLTexture>)r);
    seg_use(_seg, r);
}
- (void)useResources:(const id<MTLResource> [])r count:(NSUInteger)n usage:(MTLResourceUsage)u
{
    for (NSUInteger k = 0; _seg && k < n; k++) [self useResource:r[k] usage:u];
}
- (void)useResource:(id<MTLResource>)r usage:(MTLResourceUsage)u stages:(MTLRenderStages)st { (void)st; [self useResource:r usage:u]; }
- (void)useResources:(const id<MTLResource> [])r count:(NSUInteger)n usage:(MTLResourceUsage)u stages:(MTLRenderStages)st { (void)st; [self useResources:r count:n usage:u]; }
- (void)memoryBarrierWithScope:(MTLBarrierScope)s { }
- (void)memoryBarrierWithResources:(const id<MTLResource> [])r count:(NSUInteger)n { }
/* render */
- (void)setRenderPipelineState:(id<MTLRenderPipelineState>)p
{
    if (!_seg) return;
    _pipe = (INXState *)p;
    if (!_pipe || !_pipe->_rid) return;
    BOOL visible = _pipe->_visibleStages[0] || _pipe->_visibleStages[1];
    if (_pipe->_tile || visible) {
        if (!_seg->_pipelines) _seg->_pipelines = [NSMutableSet set];
        [_seg->_pipelines addObject:_pipe];
        _seg->_visible |= visible;
    }
    seg_rec(_seg, _pipe->_tile ? MR_TILEPIPE : MR_RPIPE, &_pipe->_rid, sizeof _pipe->_rid, NULL, 0);
}
- (NSUInteger)tileWidth { return _tileWidth; }
- (NSUInteger)tileHeight { return _tileHeight; }
- (void)setTileBuffer:(id<MTLBuffer>)b offset:(NSUInteger)o atIndex:(NSUInteger)i { [self bind:2 buffer:b offset:o index:i]; }
- (void)setTileBufferOffset:(NSUInteger)o atIndex:(NSUInteger)i { if (i < 31) [self bind:2 buffer:_bufs[2][i] offset:o index:i]; }
- (void)setTileBuffers:(const id<MTLBuffer> [])b offsets:(const NSUInteger [])o withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self bind:2 buffer:b[k] offset:o[k] index:r.location + k]; }
- (void)setTileBytes:(const void *)p length:(NSUInteger)n atIndex:(NSUInteger)i { [self bind:2 bytes:p length:n index:i]; }
- (void)setTileTexture:(id<MTLTexture>)t atIndex:(NSUInteger)i { [self bind:2 texture:t index:i]; }
- (void)setTileTextures:(const id<MTLTexture> [])t withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self bind:2 texture:t[k] index:r.location + k]; }
- (void)setTileSamplerState:(id<MTLSamplerState>)s atIndex:(NSUInteger)i { [self bind:2 sampler:s index:i]; }
- (void)setTileSamplerStates:(const id<MTLSamplerState> [])s withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self bind:2 sampler:s[k] index:r.location + k]; }
- (void)setThreadgroupMemoryLength:(NSUInteger)n offset:(NSUInteger)o atIndex:(NSUInteger)i
{
    if (!_seg) return;
    if (n > UINT32_MAX || o > UINT32_MAX || i >= 8 || (n & 15) || (o & 15)) {
        seg_refuse(_seg, @"unsupported tile threadgroup memory offset, length or index");
        return;
    }
    struct mr_tile_tgmem tg = { (int32_t)i, (uint32_t)n, (uint32_t)o };
    seg_rec(_seg, MR_TILE_TGMEM, &tg, sizeof tg, NULL, 0);
}
- (void)dispatchThreadsPerTile:(MTLSize)t
{
    if (!_seg) { _cb->_dispatches++; return; }
    if (_kind != 2 || !_pipe || !_pipe->_tile || !_pipe->_rid) {
        seg_refuse(_seg, @"tile dispatch without a tile pipeline");
        return;
    }
    if (!t.width || !t.height || t.depth != 1 || t.width > UINT32_MAX || t.height > UINT32_MAX ||
        _tileWidth > UINT16_MAX || _tileHeight > UINT16_MAX ||
        _tileRenderWidth > UINT32_MAX || _tileRenderHeight > UINT32_MAX) {
        seg_refuse(_seg, @"invalid tile render or dispatch dimensions");
        return;
    }
    if (!_tileConfigured) {
        /* Mark only render passes that use tiles, before the host begins the pass. */
        struct {
            struct mw_rec rec;
            struct mr_tile_size size;
        } config = {{MR_TILE_SIZE, 0, sizeof(struct mr_tile_size)},
                    {(uint32_t)_tileWidth, (uint32_t)_tileHeight, (uint32_t)_tileRenderWidth, (uint32_t)_tileRenderHeight}};
        [_seg->_cmd replaceBytesInRange:NSMakeRange(_renderBegin, 0) withBytes:&config length:sizeof config];
        _tileConfigured = YES;
    }
    struct mr_dispatch_tile threads = {(uint32_t)t.width, (uint32_t)t.height, 1};
    seg_rec(_seg, MR_DISPATCH_TILE, &threads, sizeof threads, NULL, 0);
    _seg->_dispatches++;
}
- (void)setVertexVisibleFunctionTable:(id<MTLVisibleFunctionTable>)table atBufferIndex:(NSUInteger)index
{ [self bindVisibleTable:table stage:0 index:index]; }
- (void)setVertexVisibleFunctionTables:(const id<MTLVisibleFunctionTable> [])tables withBufferRange:(NSRange)range
{ [self bindVisibleTables:tables stage:0 range:range]; }
- (void)setVertexBuffer:(id<MTLBuffer>)b offset:(NSUInteger)o atIndex:(NSUInteger)i { [self bind:0 buffer:b offset:o index:i]; }
- (void)setVertexBufferOffset:(NSUInteger)o atIndex:(NSUInteger)i { if (i < 31) [self bind:0 buffer:_bufs[0][i] offset:o index:i]; }
- (void)setVertexBuffers:(const id<MTLBuffer> [])b offsets:(const NSUInteger [])o withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self bind:0 buffer:b[k] offset:o[k] index:r.location + k]; }
- (void)setVertexBytes:(const void *)p length:(NSUInteger)n atIndex:(NSUInteger)i { [self bind:0 bytes:p length:n index:i]; }
- (void)setVertexTexture:(id<MTLTexture>)t atIndex:(NSUInteger)i { [self bind:0 texture:t index:i]; }
- (void)setVertexTextures:(const id<MTLTexture> [])t withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self bind:0 texture:t[k] index:r.location + k]; }
- (void)setVertexSamplerState:(id<MTLSamplerState>)s atIndex:(NSUInteger)i { [self bind:0 sampler:s index:i]; }
- (void)setFragmentVisibleFunctionTable:(id<MTLVisibleFunctionTable>)table atBufferIndex:(NSUInteger)index
{ [self bindVisibleTable:table stage:1 index:index]; }
- (void)setFragmentVisibleFunctionTables:(const id<MTLVisibleFunctionTable> [])tables withBufferRange:(NSRange)range
{ [self bindVisibleTables:tables stage:1 range:range]; }
- (void)setFragmentBuffer:(id<MTLBuffer>)b offset:(NSUInteger)o atIndex:(NSUInteger)i { [self bind:1 buffer:b offset:o index:i]; }
- (void)setFragmentBufferOffset:(NSUInteger)o atIndex:(NSUInteger)i { if (i < 31) [self bind:1 buffer:_bufs[1][i] offset:o index:i]; }
- (void)setFragmentBuffers:(const id<MTLBuffer> [])b offsets:(const NSUInteger [])o withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self bind:1 buffer:b[k] offset:o[k] index:r.location + k]; }
- (void)setFragmentBytes:(const void *)p length:(NSUInteger)n atIndex:(NSUInteger)i { [self bind:1 bytes:p length:n index:i]; }
- (void)setFragmentTexture:(id<MTLTexture>)t atIndex:(NSUInteger)i { [self bind:1 texture:t index:i]; }
- (void)setFragmentTextures:(const id<MTLTexture> [])t withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self bind:1 texture:t[k] index:r.location + k]; }
- (void)setFragmentSamplerState:(id<MTLSamplerState>)s atIndex:(NSUInteger)i { [self bind:1 sampler:s index:i]; }
- (void)setFragmentSamplerStates:(const id<MTLSamplerState> [])s withRange:(NSRange)r { for (NSUInteger k = 0; k < r.length; k++) [self bind:1 sampler:s[k] index:r.location + k]; }
- (void)setDepthStencilState:(id<MTLDepthStencilState>)d
{
    if (!_seg) return;
    MTLDepthStencilDescriptor *x = d ? ((INXState *)d)->_desc : nil;
    int32_t w[2] = { x ? (int32_t)x.depthCompareFunction : (int32_t)MTLCompareFunctionAlways, x ? x.depthWriteEnabled : 0 }; seg_rec(_seg, MR_DEPTH, w, 8, NULL, 0);
    /* mo-4zvmmv: a face that always passes and keeps its values is no stencil test */
    MTLStencilDescriptor *f[2] = { x.frontFaceStencil, x.backFaceStencil };
    struct mr_stencil k = { 0 };
    for (int i = 0; i < 2; i++) {
        MTLStencilDescriptor *q = f[i];
        k.face[i].compare = q ? (int32_t)q.stencilCompareFunction : (int32_t)MTLCompareFunctionAlways;
        if (!q) continue;
        k.face[i].fail = (int32_t)q.stencilFailureOperation; k.face[i].depth_fail = (int32_t)q.depthFailureOperation; k.face[i].pass = (int32_t)q.depthStencilPassOperation;
        k.face[i].read_mask = q.readMask; k.face[i].write_mask = q.writeMask;
        if (k.face[i].compare != MTLCompareFunctionAlways || k.face[i].fail || k.face[i].depth_fail || k.face[i].pass) k.on = 1;
    }
    if (compositor_caps() & MW_COMPOSITOR_CAP_STENCIL) seg_rec(_seg, MR_STENCIL, &k, sizeof k, NULL, 0);
    else if (k.on) [self note:"stencil test"];
}
- (void)setBlendColorRed:(float)r green:(float)g blue:(float)b alpha:(float)a { if (!_seg) return; float k[4] = { r, g, b, a }; seg_rec(_seg, MR_BLENDC, k, 16, NULL, 0); }
- (void)setScissorRect:(MTLScissorRect)r
{
    if (!_seg) return;
    if (r.x > UINT32_MAX || r.y > UINT32_MAX || r.width > UINT32_MAX || r.height > UINT32_MAX) {
        seg_refuse(_seg, @"scissor rectangle exceeds the bridge coordinate range");
        return;
    }
    struct mr_scissor scissor = {(uint32_t)r.x, (uint32_t)r.y, (uint32_t)r.width, (uint32_t)r.height};
    seg_rec(_seg, MR_SCISSOR, &scissor, sizeof scissor, NULL, 0);
}
- (void)setScissorRects:(const MTLScissorRect *)r count:(NSUInteger)c
{
    if (!_seg || !r || !c) return;
    if (c > 1) { [self note:"setScissorRects"]; return; }
    [self setScissorRect:r[0]];
}
/* Log the unsupported fixed render states once. */
- (void)note:(const char *)what { static NSMutableSet *seen; @synchronized ([INXEncoder class]) { if (!seen) seen = [NSMutableSet set]; NSString *k = @(what);
    if (_seg && ![seen containsObject:k]) { [seen addObject:k]; fprintf(stderr, "softmtl: gpu: ignored %s (the runtime uses its fixed state)\n", what); } } }
- (void)setViewport:(MTLViewport)v
{
    if (!_seg) return;
    struct mr_viewport viewport = {v.originX, v.originY, v.width, v.height, v.znear, v.zfar};
    seg_rec(_seg, MR_VIEWPORT, &viewport, sizeof viewport, NULL, 0);
}
- (void)setViewports:(const MTLViewport *)v count:(NSUInteger)c
{
    if (!_seg || !v || !c) return;
    if (c > 1) { [self note:"setViewports"]; return; }
    [self setViewport:v[0]];
}
- (void)setCullMode:(MTLCullMode)m
{
    _cull[0] = (int32_t)m;
    if (_seg && compositor_caps() & MW_COMPOSITOR_CAP_STENCIL) seg_rec(_seg, MR_CULL, _cull, sizeof _cull, NULL, 0);
    else if (m != MTLCullModeNone) [self note:"setCullMode"];
}
- (void)setFrontFacingWinding:(MTLWinding)w
{
    _cull[1] = (int32_t)w;
    if (_seg && compositor_caps() & MW_COMPOSITOR_CAP_STENCIL) seg_rec(_seg, MR_CULL, _cull, sizeof _cull, NULL, 0);
}
- (void)setTriangleFillMode:(MTLTriangleFillMode)m { if (m != MTLTriangleFillModeFill) [self note:"setTriangleFillMode"]; }
- (void)setDepthBias:(float)b slopeScale:(float)s clamp:(float)c { if (b || s) [self note:"setDepthBias"]; }
- (void)setDepthClipMode:(MTLDepthClipMode)m { if (m != MTLDepthClipModeClip) [self note:"setDepthClipMode"]; }
- (void)setStencilReferenceValue:(uint32_t)v { [self setStencilFrontReferenceValue:v backReferenceValue:v]; }
- (void)setStencilFrontReferenceValue:(uint32_t)f backReferenceValue:(uint32_t)b
{
    uint32_t w[2] = { f, b };
    if (_seg && compositor_caps() & MW_COMPOSITOR_CAP_STENCIL) seg_rec(_seg, MR_STENCIL_REF, w, sizeof w, NULL, 0);
    else if (f || b) [self note:"setStencilReferenceValue"];
}
/* mo-4zvmmv: RealityKit asks with these which of its objects are behind others, and draws nothing for a result of 0 */
- (void)setVisibilityResultMode:(MTLVisibilityResultMode)m offset:(NSUInteger)o
{
    struct mr_visibility k = { (uint32_t)m, 0, o };
    if (_seg && compositor_caps() & MW_COMPOSITOR_CAP_VISIBILITY) seg_rec(_seg, MR_VISIBILITY, &k, sizeof k, NULL, 0);
    else if (m != MTLVisibilityResultModeDisabled) [self note:"setVisibilityResultMode"];
}
- (void)drawPrimitives:(MTLPrimitiveType)t vertexStart:(NSUInteger)s vertexCount:(NSUInteger)n instanceCount:(NSUInteger)ic baseInstance:(NSUInteger)bi
{
    if (!_seg) { _cb->_draws++; return; }
    if (![self runnable:"draw"]) return;
    struct { int32_t prim; uint32_t start, count, inst, base; } w = { (int32_t)t, (uint32_t)s, (uint32_t)n, (uint32_t)ic, (uint32_t)bi };
    seg_rec(_seg, MR_DRAW, &w, sizeof w, NULL, 0); _seg->_draws++;
}
- (void)drawPrimitives:(MTLPrimitiveType)t vertexStart:(NSUInteger)s vertexCount:(NSUInteger)n instanceCount:(NSUInteger)ic { [self drawPrimitives:t vertexStart:s vertexCount:n instanceCount:ic baseInstance:0]; }
- (void)drawPrimitives:(MTLPrimitiveType)t vertexStart:(NSUInteger)s vertexCount:(NSUInteger)n { [self drawPrimitives:t vertexStart:s vertexCount:n instanceCount:1 baseInstance:0]; }
- (void)drawIndexedPrimitives:(MTLPrimitiveType)t indexCount:(NSUInteger)n indexType:(MTLIndexType)it indexBuffer:(id<MTLBuffer>)ib indexBufferOffset:(NSUInteger)off
                instanceCount:(NSUInteger)ic baseVertex:(NSInteger)bv baseInstance:(NSUInteger)bi
{
    if (!_seg) { _cb->_draws++; return; }
    if (![self runnable:"indexed draw"]) return;
    struct mr_drawidx w = { (int32_t)t, (uint32_t)n, it == MTLIndexTypeUInt32, seg_use(_seg, ib), off, (uint32_t)ic, (int32_t)bv, (uint32_t)bi, 0 };
    seg_rec(_seg, MR_DRAWIDX, &w, sizeof w, NULL, 0); _seg->_draws++;
}
- (void)drawIndexedPrimitives:(MTLPrimitiveType)t indexCount:(NSUInteger)n indexType:(MTLIndexType)it indexBuffer:(id<MTLBuffer>)ib indexBufferOffset:(NSUInteger)off instanceCount:(NSUInteger)ic
{
    [self drawIndexedPrimitives:t indexCount:n indexType:it indexBuffer:ib indexBufferOffset:off instanceCount:ic baseVertex:0 baseInstance:0];
}
- (void)drawIndexedPrimitives:(MTLPrimitiveType)t indexCount:(NSUInteger)n indexType:(MTLIndexType)it indexBuffer:(id<MTLBuffer>)ib indexBufferOffset:(NSUInteger)off
{
    [self drawIndexedPrimitives:t indexCount:n indexType:it indexBuffer:ib indexBufferOffset:off instanceCount:1 baseVertex:0 baseInstance:0];
}
- (void)copyFromBuffer:(id<MTLBuffer>)s sourceOffset:(NSUInteger)so toBuffer:(id<MTLBuffer>)d destinationOffset:(NSUInteger)dof size:(NSUInteger)n
{
    [_cb->_ops addObject:^BOOL{ memmove((char *)d.contents + dof, (const char *)s.contents + so, n); return YES; }];
}
- (void)fillBuffer:(id<MTLBuffer>)b range:(NSRange)r value:(uint8_t)v
{
    [_cb->_ops addObject:^BOOL{ memset((char *)b.contents + r.location, v, r.length); return YES; }];
}
- (void)copyFromBuffer:(id<MTLBuffer>)s sourceOffset:(NSUInteger)so sourceBytesPerRow:(NSUInteger)bpr sourceBytesPerImage:(NSUInteger)bpi
            sourceSize:(MTLSize)size toTexture:(id<MTLTexture>)t destinationSlice:(NSUInteger)slice destinationLevel:(NSUInteger)level destinationOrigin:(MTLOrigin)o
{
    track_blit(_cb, t, level, slice);
    [_cb->_ops addObject:^BOOL{
        return blit_write(t, (MTLRegion){ o, size }, level, slice, (const char *)s.contents + so, bpr, bpi, YES);
    }];
}
- (void)copyFromBuffer:(id<MTLBuffer>)s sourceOffset:(NSUInteger)so sourceBytesPerRow:(NSUInteger)bpr sourceBytesPerImage:(NSUInteger)bpi
            sourceSize:(MTLSize)size toTexture:(id<MTLTexture>)t destinationSlice:(NSUInteger)slice destinationLevel:(NSUInteger)level destinationOrigin:(MTLOrigin)o
               options:(MTLBlitOption)opt
{
    [self copyFromBuffer:s sourceOffset:so sourceBytesPerRow:bpr sourceBytesPerImage:bpi sourceSize:size toTexture:t destinationSlice:slice destinationLevel:level destinationOrigin:o];
}
- (void)copyFromTexture:(id<MTLTexture>)s sourceSlice:(NSUInteger)ss sourceLevel:(NSUInteger)sl sourceOrigin:(MTLOrigin)so sourceSize:(MTLSize)size
               toBuffer:(id<MTLBuffer>)b destinationOffset:(NSUInteger)dof destinationBytesPerRow:(NSUInteger)bpr destinationBytesPerImage:(NSUInteger)bpi
{
    [_cb->_ops addObject:^BOOL{ [s getBytes:(char *)b.contents + dof bytesPerRow:bpr bytesPerImage:bpi fromRegion:(MTLRegion){ so, size } mipmapLevel:sl slice:ss]; return YES; }];
}
- (void)copyFromTexture:(id<MTLTexture>)s sourceSlice:(NSUInteger)ss sourceLevel:(NSUInteger)sl sourceOrigin:(MTLOrigin)so sourceSize:(MTLSize)size
              toTexture:(id<MTLTexture>)d destinationSlice:(NSUInteger)ds destinationLevel:(NSUInteger)dl destinationOrigin:(MTLOrigin)dorig
{
    track_blit(_cb, d, dl, ds);
    [_cb->_ops addObject:^BOOL{
        struct pf p = pixfmt(s.pixelFormat);
        NSUInteger bpr = ((size.width + p.bw - 1) / p.bw) * p.bytes, bpi = bpr * ((size.height + p.bh - 1) / p.bh);
        void *tmp = malloc(bpi * size.depth);
        if (!tmp) return NO;
        [s getBytes:tmp bytesPerRow:bpr bytesPerImage:bpi fromRegion:(MTLRegion){ so, size } mipmapLevel:sl slice:ss];
        // An IOSurface source can itself contain pixels from an incomplete frame.
        BOOL complete = blit_write(d, (MTLRegion){ dorig, size }, dl, ds, tmp, bpr, bpi,
                                   ![(id)s isKindOfClass:[INXTexture class]] || !tex_root((INXTexture *)s)->_iosurface);
        free(tmp);
        return complete;
    }];
}
- (void)copyFromTexture:(id<MTLTexture>)s toTexture:(id<MTLTexture>)d
{
    NSUInteger slices = s.arrayLength * (s.textureType == MTLTextureTypeCube || s.textureType == MTLTextureTypeCubeArray ? 6 : 1);
    for (NSUInteger sl = 0; sl < slices; sl++)
        for (NSUInteger l = 0; l < s.mipmapLevelCount && l < d.mipmapLevelCount; l++)
            [self copyFromTexture:s sourceSlice:sl sourceLevel:l sourceOrigin:(MTLOrigin){ 0, 0, 0 }
                       sourceSize:MTLSizeMake(levels_dim(s.width, l), levels_dim(s.height, l), levels_dim(s.depth, l))
                        toTexture:d destinationSlice:sl destinationLevel:l destinationOrigin:(MTLOrigin){ 0, 0, 0 }];
}
- (void)generateMipmapsForTexture:(id<MTLTexture>)t
{
    int n;
    if (mip_format(t.pixelFormat, &n) == MIP_NONE) {
        fprintf(stderr, "softmtl: not executed: generateMipmapsForTexture in pixel format %lu (levels above 0 keep their contents)\n", (unsigned long)t.pixelFormat);
        return;
    }
    NSUInteger slices = t.arrayLength * (t.textureType == MTLTextureTypeCube || t.textureType == MTLTextureTypeCubeArray ? 6 : 1);
    for (NSUInteger s = 0; s < slices; s++)
        for (NSUInteger l = 1; l < t.mipmapLevelCount; l++) [_cb->_ops addObject:^BOOL{ return mip_level(t, s, l); }];
}
- (void)synchronizeResource:(id<MTLResource>)r { }
- (void)synchronizeTexture:(id<MTLTexture>)t slice:(NSUInteger)s level:(NSUInteger)l { }
- (void)optimizeContentsForGPUAccess:(id<MTLTexture>)t { }
- (void)optimizeContentsForCPUAccess:(id<MTLTexture>)t { }
@end

/* One segment on mtlhost: resources in, commands, resources back (mtlwire.h MW_RUN). */
static BOOL gpu_run(INXSeg *g)
{
    if (g->_why) {
        atomic_fetch_add(&gpust.failed, 1);
        fprintf(stderr, "softmtl: gpu: not executed: %lu dispatches and %lu draws in command buffer %s: %s\n", (unsigned long)g->_dispatches, (unsigned long)g->_draws,
                g->_label.UTF8String ?: "(unlabelled)", g->_why.UTF8String);
        return NO;
    }
    if (!g->_dispatches && !g->_draws && !g->_res.count) return YES;
    NSUInteger total = g->_cmd.length;   /* mo-4zvmmv: one allocation; the contents of a 4K scene are tens of megabytes */
    for (id r in g->_res) {
        total += sizeof(struct mw_rec) + 8;
        if ([r isKindOfClass:[INXBuffer class]]) total += ((INXBuffer *)r)->_length;
        else for (NSData *pl in ((INXTexture *)r)->_planes) total += pl.length;
    }
    NSMutableData *m = [NSMutableData dataWithCapacity:total];
    NSMutableSet<INXTexture *> *writeback = [NSMutableSet set];
    NSMutableDictionary<NSNumber *, NSNumber *> *sent = [NSMutableDictionary dictionary];   /* mo-4zvmmv: where a shared or paired texture's contents are in m, by texture ID */
    for (id r in g->_res) {
        if ([r isKindOfClass:[INXBuffer class]]) {
            INXBuffer *b = r; uint32_t h[2] = { b->_rid, 0 };
            struct mw_rec rec = { MR_BUF, 0, 8 + b->_length }; [m appendBytes:&rec length:sizeof rec]; [m appendBytes:h length:8]; [m appendBytes:b->_bytes length:b->_length];
        } else if (!((INXTexture *)r)->_parent && ((INXTexture *)r)->_d.sampleCount <= 1) {   /* 10.INIX-719: a multisample texture's samples stay on the host */
            INXTexture *t = r;
            if (t->_iosurface) {
                id<INIXSurfaceSync> surface = (__bridge id)t->_iosurface;
                BOOL written = [g->_writtenTex containsObject:t];
                BOOL recover = written && [surface respondsToSelector:@selector(inixBeginMetalWrite)];
                if (!iosurface_pull(t, recover)) {
                    atomic_fetch_add(&gpust.failed, 1);
                    fprintf(stderr, "softmtl: gpu: could not read IOSurface %u\n", IOSurfaceGetID(t->_iosurface));
                    return NO;
                }
                if (written) [writeback addObject:t];
            }
            buffer_texture_transfer(t, NULL);
            uint32_t h[2] = { t->_rid, 0 }; NSUInteger n = 0;   /* a root: all its planes, slice-major (mtlwire.h MR_TEX) */
            for (NSData *pl in t->_planes) n += pl.length;
            struct mw_rec rec = { MR_TEX, 0, 8 + n }; [m appendBytes:&rec length:sizeof rec]; [m appendBytes:h length:8];
            if (t->_shared || t->_alias || t->_original) sent[@(t->_rid)] = @(m.length);
            for (NSData *pl in t->_planes) [m appendData:pl];
        }
    }
    [m appendData:g->_cmd];
    void *rep = NULL; size_t rn = 0;
    if (smb_call(MW_RUN, m.bytes, m.length, &rep, &rn) != 0) {
        atomic_fetch_add(&gpust.failed, 1);
        fprintf(stderr, "softmtl: gpu: not executed: %lu dispatches and %lu draws in command buffer %s: mtlhost: %s\n", (unsigned long)g->_dispatches, (unsigned long)g->_draws,
                g->_label.UTF8String ?: "(unlabelled)", rep ? (char *)rep : "?");
        if (g->_visible || g->_rateMapped)
            seg_refuse(g, (rep ? [NSString stringWithUTF8String:rep] : nil) ?: @"GPU bridge unavailable");
        free(rep); return NO;
    }
    atomic_fetch_add(&gpust.runs, 1); atomic_fetch_add(&gpust.dispatches, g->_dispatches); atomic_fetch_add(&gpust.draws, g->_draws);
    NSMutableDictionary *byid = [NSMutableDictionary dictionary];
    for (id r in g->_res) byid[@(((uint64_t)[r isKindOfClass:[INXTexture class]] << 32) | ((INXObj *)r)->_rid)] = r;
    BOOL complete = YES;
    size_t o = 0;
    while (rn - o >= sizeof(struct mw_rec) + 8) {
        struct mw_rec rec; memcpy(&rec, (char *)rep + o, sizeof rec); o += sizeof rec;
        if (rec.len < 8 || rec.len > rn - o) { complete = NO; break; }
        uint32_t rid; memcpy(&rid, (char *)rep + o, 4);
        const char *d = (char *)rep + o + 8; size_t n = rec.len - 8; o += rec.len;
        id obj = byid[@(((uint64_t)(rec.kind == MR_TEX) << 32) | rid)];
        if (rec.kind == MR_BUF && obj) { INXBuffer *b = obj; memcpy(b->_bytes, d, n < b->_length ? n : b->_length); }
        if (rec.kind == MR_TEX && obj) {
            INXTexture *t = obj;
            NSUInteger size = 0;
            for (NSData *pl in t->_planes) size += pl.length;
            if (size != n) { complete = NO; continue; }
            INXTexture *pair = t->_alias ?: t->_original;   /* the run can have written the same planes in the other format */
            if (pair && [g->_res containsObject:pair] && ![g->_writtenTex containsObject:t]) continue;
            buffer_texture_transfer(t, (const uint8_t *)d);
            NSUInteger at = 0;
            NSNumber *place = sent[@(rid)];
            const char *before = place ? (const char *)m.bytes + place.unsignedIntegerValue : NULL;
            for (NSMutableData *pl in t->_planes) {
                /* mtlhost sends the textures that a run only read back too, and another process can have written to a shared one in the meantime. A run can write one plane in each
                 * of the two formats of a pair. */
                if (!before || memcmp(before + at, d + at, pl.length)) memcpy(pl.mutableBytes, d + at, pl.length);
                at += pl.length;
            }
            if ([writeback containsObject:t]) {
                if (iosurface_push(t, NULL, [g->_cleared containsObject:t])) [writeback removeObject:t];
                else complete = NO;
            }
        }
    }
    free(rep);
    if (!complete || o != rn || writeback.count) {
        atomic_fetch_add(&gpust.failed, 1);
        fprintf(stderr, "softmtl: gpu: incomplete texture writeback\n");
        return NO;
    }
    TRACE("gpu: ran %lu dispatches and %lu draws on mtlhost", (unsigned long)g->_dispatches, (unsigned long)g->_draws);
    return YES;
}

@implementation INXCmdBuf
+ (Protocol *)proto { return @protocol(MTLCommandBuffer); }
- (id<MTLCommandQueue>)commandQueue { return _queue; }
- (BOOL)retainedReferences { return _retained; }
- (MTLCommandBufferErrorOption)errorOptions { return MTLCommandBufferErrorOptionNone; }
- (NSUInteger)protectionOptions { return _protectionOptions; }
- (void)setProtectionOptions:(NSUInteger)o { _protectionOptions = o; }
- (MTLCommandBufferStatus)status { return _status; }
- (NSError *)error { return _error; }
- (CFTimeInterval)GPUStartTime { return 0; }
- (CFTimeInterval)GPUEndTime { return 0; }
- (CFTimeInterval)kernelStartTime { return 0; }
- (CFTimeInterval)kernelEndTime { return 0; }
- (id<MTLLogContainer>)logs { return nil; }
/* not in the public headers; read by CoreRE (observed, 10.INIX-710): a dictionary the caller keeps per command buffer */
- (NSMutableDictionary *)userDictionary { @synchronized (self) { if (!_user) _user = [NSMutableDictionary dictionary]; } return _user; }
- (id)encoder
{
    INXEncoder *e = [INXEncoder new]; e->_device = _device; e->_cb = self; return e;
}
- (id<MTLBlitCommandEncoder>)blitCommandEncoder { return [self encoder]; }
- (id<MTLBlitCommandEncoder>)blitCommandEncoderWithDescriptor:(MTLBlitPassDescriptor *)d { return [self encoder]; }
- (INXEncoder *)gpuEncoder:(int)kind rateMapped:(BOOL)rateMapped
{
    INXEncoder *e = [self encoder]; e->_kind = kind;
    if (smb_configured() || rateMapped) {
        INXSeg *g = [INXSeg new];
        g->_rateMapped = rateMapped;
        g->_cmd = [NSMutableData data];
        g->_res = [NSMutableOrderedSet orderedSet];
        g->_label = _label;
        g->_surfaces = _surfaces;
        if (!smb_on()) seg_refuse(g, @"GPU bridge unavailable");
        e->_seg = g;
        [_ops addObject:g];
    }
    return e;
}
- (id<MTLComputeCommandEncoder>)computeCommandEncoder { return [self gpuEncoder:1 rateMapped:NO]; }
- (id<MTLComputeCommandEncoder>)computeCommandEncoderWithDispatchType:(MTLDispatchType)t { return [self gpuEncoder:1 rateMapped:NO]; }
- (id<MTLComputeCommandEncoder>)computeCommandEncoderWithDescriptor:(MTLComputePassDescriptor *)d { return [self gpuEncoder:1 rateMapped:NO]; }
- (id<MTLRenderCommandEncoder>)renderCommandEncoderWithDescriptor:(MTLRenderPassDescriptor *)d
{
    INXRateMap *rate = (INXRateMap *)d.rasterizationRateMap;
    INXEncoder *e = [self gpuEncoder:2 rateMapped:rate != nil];
    e->_tileWidth = d.tileWidth ?: 32;
    e->_tileHeight = d.tileHeight ?: 32;
    e->_tileRenderWidth = d.renderTargetWidth;
    e->_tileRenderHeight = d.renderTargetHeight;
    INXSeg *g = e->_seg;
    if (!g) return e;
    if (d.threadgroupMemoryLength) {
        if (d.threadgroupMemoryLength > UINT32_MAX || (d.threadgroupMemoryLength & 15)) {
            seg_refuse(g, @"invalid render-pass tile threadgroup memory length");
            return e;
        }
        uint32_t tgmemLen = (uint32_t)d.threadgroupMemoryLength;
        seg_rec(g, MR_TILE_TGMEM_LEN, &tgmemLen, sizeof tgmemLen, NULL, 0);
    }
    NSUInteger layers = d.renderTargetArrayLength > 1 ? d.renderTargetArrayLength : 1;
    if (layers > UINT32_MAX) {
        seg_refuse(g, @"invalid render-pass layer count");
        return e;
    }
    if (rate) {
        if (![rate isKindOfClass:[INXRateMap class]] || rate.device != _device || layers > rate.layerCount) {
            seg_refuse(g, @"rate-map passes require a local map with enough layers");
            return e;
        }
        if (layers > 1 && !(visible_stage_caps() & MW_CAP_LAYERED_RATE_MAP)) {
            seg_refuse(g, @"the GPU host does not support layered rate-map passes");
            return e;
        }
        uint32_t mapLayers = layers > 1 ? (uint32_t)layers : 0;
        seg_rec(g, layers > 1 ? MR_RATE_MAP_LAYERS : MR_RATE_MAP, &mapLayers, sizeof mapLayers,
                rate->_map, rate_map_parameter_size(rate->_map));
    } else if (layers > 1) {
        uint32_t renderLayers = (uint32_t)layers;
        seg_rec(g, MR_RENDER_LAYERS, &renderLayers, sizeof renderLayers, NULL, 0);
    }
    /* 10.INIX-714: colour attachments 1-7 (MR_RCOLOR before MR_RBEGIN), and attachments in a level or slice other than 0 (a host view of it) */
    int any = 0;
    for (NSUInteger i = 1; i < 8; i++) {
        MTLRenderPassColorAttachmentDescriptor *a = d.colorAttachments[i];
        if (!a.texture) continue;
        res_use(g, a, (int)i, layers);
        MTLClearColor q = a.clearColor;
        struct mr_rcolor rc = { (int32_t)i, att_use(g, a, layers), (int32_t)a.loadAction, (int32_t)a.storeAction, { q.red, q.green, q.blue, q.alpha } };
        seg_rec(g, MR_RCOLOR, &rc, sizeof rc, NULL, 0); any = 1;
    }
    MTLRenderPassColorAttachmentDescriptor *c = d.colorAttachments[0];
    if (!c.texture && !any) { seg_refuse(g, @"render pass without a colour target"); return e; }
    if (c.texture) res_use(g, c, 0, layers);
    if (d.depthAttachment.texture) res_use(g, d.depthAttachment, -1, layers);
    MTLRenderPassStencilAttachmentDescriptor *s = d.stencilAttachment;
    if (s.texture) {
        if (compositor_caps() & MW_COMPOSITOR_CAP_STENCIL) {
            /* the stencil of a multisample attachment is not resolved: nothing here reads the result, and Metal's filter for it is not in the bridge */
            if (s.resolveTexture && (s.storeAction == MTLStoreActionMultisampleResolve || s.storeAction == MTLStoreActionStoreAndMultisampleResolve)) [e note:"stencil resolve"];
            struct mr_stencil_att k = { att_use(g, s, layers), (int32_t)s.loadAction, (int32_t)s.storeAction, s.clearStencil };
            seg_rec(g, MR_STENCIL_ATT, &k, sizeof k, NULL, 0);
        } else if (s.texture != d.depthAttachment.texture) seg_refuse(g, @"render pass with a separate stencil target");
    }
    if (d.visibilityResultBuffer && compositor_caps() & MW_COMPOSITOR_CAP_VISIBILITY) {
        uint32_t results = seg_use(g, d.visibilityResultBuffer);
        seg_rec(g, MR_VISIBILITY_BUF, &results, sizeof results, NULL, 0);
    }
    MTLRenderPassDepthAttachmentDescriptor *z = d.depthAttachment;
    MTLClearColor k = c.clearColor;
    struct mr_rbegin b = { c.texture ? att_use(g, c, layers) : 0, (int32_t)c.loadAction, (int32_t)c.storeAction, 0, { k.red, k.green, k.blue, k.alpha },
                           z.texture ? att_use(g, z, layers) : 0, (int32_t)z.loadAction, (int32_t)z.storeAction, 0, z.clearDepth };
    e->_renderBegin = g->_cmd.length;
    seg_rec(g, MR_RBEGIN, &b, sizeof b, NULL, 0);
    MTLRenderPassColorAttachmentDescriptor *extent = c;
    for (NSUInteger i = 1; !extent.texture && i < 8; i++)
        if (d.colorAttachments[i].texture) extent = d.colorAttachments[i];
    NSUInteger width = levels_dim(extent.texture.width, extent.level);
    NSUInteger height = levels_dim(extent.texture.height, extent.level);
    if (rate) {
        uint32_t physicalWidth, physicalHeight;
        rate_map_physical_size(rate->_map, 0, &physicalWidth, &physicalHeight);
        width = physicalWidth;
        height = physicalHeight;
    }
    for (NSUInteger i = 0; i < 8; i++) {
        MTLRenderPassColorAttachmentDescriptor *a = d.colorAttachments[i];
        if (a.loadAction != MTLLoadActionClear) continue;
        id<MTLTexture> stored = a.texture;
        if (a.storeAction == MTLStoreActionStore) {
            if (a.level || a.slice || a.depthPlane) continue;
        } else if (a.storeAction == MTLStoreActionMultisampleResolve ||
                   a.storeAction == MTLStoreActionStoreAndMultisampleResolve) {
            if (a.texture.sampleCount <= 1 || a.resolveLevel || a.resolveSlice || a.resolveDepthPlane) continue;
            stored = a.resolveTexture;
        } else continue;
        if (![(id)stored isKindOfClass:[INXTexture class]]) continue;
        INXTexture *t = (INXTexture *)stored;
        INXTexture *root = tex_host(t);
        if (!root->_iosurface || t->_lv0 || t->_sl0 || root->_d.sampleCount > 1 ||
            width != root->_d.width || height != root->_d.height) continue;
        if (!g->_cleared) g->_cleared = [NSMutableSet set];
        [g->_cleared addObject:root];
    }
    return e;
}
- (void)pushDebugGroup:(NSString *)s { }
- (void)popDebugGroup { }
- (void)encodeWaitForEvent:(id<MTLEvent>)e value:(uint64_t)v
{
    TRACE("cb %p waits for event %p value %llu", self, e, (unsigned long long)v);
    if ([(id)e isKindOfClass:[INXEvent class]]) [_ops addObject:^BOOL{ [(INXEvent *)e turnForValue:v]; return YES; }];
}
- (void)encodeSignalEvent:(id<MTLEvent>)e value:(uint64_t)v
{
    TRACE("cb %p signals event %p value %llu", self, e, (unsigned long long)v);
    [_ops addObject:^BOOL{ if ([(id)e isKindOfClass:[INXEvent class]]) [(INXEvent *)e setSignaledValue:v]; return YES; }];
}
- (void)useResidencySet:(id<MTLResidencySet>)s { }
- (void)useResidencySets:(const id<MTLResidencySet> [])s count:(NSUInteger)n { }
- (void)enqueue { if (_status < MTLCommandBufferStatusEnqueued) _status = MTLCommandBufferStatusEnqueued; }
- (void)addScheduledHandler:(MTLCommandBufferHandler)b { [_scheduled addObject:[b copy]]; }
- (void)addCompletedHandler:(MTLCommandBufferHandler)b { [_completed addObject:[b copy]]; }
- (void)presentDrawable:(id<MTLDrawable>)d { }
- (void)commit
{
    dispatch_group_enter(_submitted);
    _status = MTLCommandBufferStatusCommitted;
    NSArray *ops = [_ops copy]; [_ops removeAllObjects];
    if (_dispatches || _draws)
        fprintf(stderr, "softmtl: not executed: %lu compute dispatches and %lu draws in command buffer %s (no shader execution on this device)\n",
                (unsigned long)_dispatches, (unsigned long)_draws, _label.UTF8String ? _label.UTF8String : "(unlabelled)");
    TRACE("commit %p: %lu ops, %lu scheduled and %lu completed handlers", self, (unsigned long)ops.count, (unsigned long)_scheduled.count, (unsigned long)_completed.count);
    INXCmdBuf *me = self;
    /* with the bridge, command buffers of one queue run in commit order, as Metal runs them */
    dispatch_queue_t q = smb_configured() ? [(INXQueue *)_queue serial] : dispatch_get_global_queue(0, 0);
    // Reserve surfaces before dispatch, including work waiting behind an earlier buffer.
    NSMutableData *targetData = [NSMutableData dataWithLength:_surfaces.count * sizeof(struct inix_surface_target)];
    struct inix_surface_target *targets = targetData.mutableBytes;
    size_t count = 0;
    for (id<INIXSurfaceSync> surface in _surfaces)
        targets[count++] = (struct inix_surface_target){
            IOSurfaceGetID((__bridge IOSurfaceRef)surface), (__bridge void *)surface,
        };
    count = inix_order_metal_targets(targets, count);
    NSMutableArray<id<INIXSurfaceSync>> *reserved = [NSMutableArray arrayWithCapacity:count];
    for (size_t i = 0; i < count; i++) {
        id<INIXSurfaceSync> surface = (__bridge id)targets[i].surface;
        if ([surface inixBeginMetalWrite]) [reserved addObject:surface];
        else fprintf(stderr, "softmtl: could not reserve IOSurface for command buffer\n");
    }
    BOOL allReserved = reserved.count == count;
    [_surfaces removeAllObjects];
    dispatch_group_async(_done, q, ^{
        BOOL complete = allReserved;
        /* mo-4zvmmv: a pool for each: libdispatch drains a worker's own pool when its queue is empty, and the queue of a renderer that draws all the time never is */
        for (id op in ops) @autoreleasepool {
            INXSeg *g = [op isKindOfClass:[INXSeg class]] ? op : nil;
            BOOL ok = allReserved && (g ? gpu_run(g) : ((BOOL (^)(void))op)());
            if (!ok && !me->_error && g && (g->_rateMapped || (allReserved && g->_visible))) {
                NSString *reason = @"could not reserve IOSurface for command buffer";
                if (allReserved)
                    reason = g->_why ?: (g->_rateMapped ? @"rate-map pass execution failed" : @"visible function table execution failed");
                me->_error = [NSError errorWithDomain:MTLCommandBufferErrorDomain code:MTLCommandBufferErrorInternal
                    userInfo:@{NSLocalizedDescriptionKey: reason}];
            }
            complete = complete && ok;
        }
        // The reply arrives after the GPU fence. Signal submission after all
        // writeback and before callbacks that can request capture on this queue.
        for (id<INIXSurfaceSync> surface in reserved) [surface inixEndMetalWrite:complete];
        me->_submissionSucceeded = complete && !me->_dispatches && !me->_draws;
        me->_status = MTLCommandBufferStatusScheduled;
        dispatch_group_leave(me->_submitted);
        for (MTLCommandBufferHandler h in me->_scheduled) h(me);
        me->_status = me->_error ? MTLCommandBufferStatusError : MTLCommandBufferStatusCompleted;
        for (MTLCommandBufferHandler h in me->_completed) h(me);
    });
}
// The bridge reports submission only after its fence and surface writeback.
- (BOOL)commitAndWaitUntilSubmitted
{
    if (_status < MTLCommandBufferStatusCommitted) [self commit];
    dispatch_group_wait(_submitted, DISPATCH_TIME_FOREVER);
    return _submissionSucceeded;
}
- (void)waitUntilScheduled { dispatch_group_wait(_done, DISPATCH_TIME_FOREVER); }
- (void)waitUntilCompleted { dispatch_group_wait(_done, DISPATCH_TIME_FOREVER); }
@end

@implementation INXQueue
+ (Protocol *)proto { return @protocol(MTLCommandQueue); }
- (dispatch_queue_t)serial { @synchronized (self) { if (!_serial) _serial = dispatch_queue_create("softmtl.gpu.queue", DISPATCH_QUEUE_SERIAL); } return _serial; }
- (id<MTLCommandBuffer>)commandBuffer
{
    INXCmdBuf *b = [INXCmdBuf new];
    b->_device = _device; b->_queue = self; b->_ops = [NSMutableArray array]; b->_surfaces = [NSMutableOrderedSet orderedSet]; b->_scheduled = [NSMutableArray array]; b->_completed = [NSMutableArray array];
    b->_status = MTLCommandBufferStatusNotEnqueued; b->_done = dispatch_group_create(); b->_retained = YES;
    b->_submitted = dispatch_group_create();
    return b;
}
- (id<MTLCommandBuffer>)commandBufferWithUnretainedReferences { return [self commandBuffer]; }
- (id<MTLCommandBuffer>)commandBufferWithDescriptor:(MTLCommandBufferDescriptor *)d { return [self commandBuffer]; }
- (void)insertDebugCaptureBoundary { }
/* not in the public headers; set by CoreRE (observed). Priorities mean nothing here. */
- (void)setGPUPriority:(NSUInteger)p { }
- (void)setBackgroundGPUPriority:(NSUInteger)p { }
- (void)addResidencySet:(id<MTLResidencySet>)s { }
- (void)addResidencySets:(const id<MTLResidencySet> [])s count:(NSUInteger)n { }
- (void)removeResidencySet:(id<MTLResidencySet>)s { }
- (void)removeResidencySets:(const id<MTLResidencySet> [])s count:(NSUInteger)n { }
@end


/* ------------------------------------------------------------------------------------------------------------------------------------ */
/* Heaps: each resource is its own host allocation; the heap only keeps the count. */

@interface INXHeap : INXObj <MTLHeap> { @public MTLHeapDescriptor *_d; _Atomic NSUInteger _used; }
@end

@interface INXDevice : INXObj <MTLDevice>
- (INXBuffer *)buffer:(NSUInteger)n options:(MTLResourceOptions)o;
@end

@implementation INXRateMap
+ (Protocol *)proto { return @protocol(MTLRasterizationRateMap); }
- (void)dealloc { rate_map_release(_map); }
- (MTLSize)screenSize { return MTLSizeMake(_map->width, _map->height, 0); }
- (MTLSize)physicalGranularity { return MTLSizeMake(1, 1, 0); }
- (NSUInteger)layerCount { return _map->layers; }
- (MTLSizeAndAlign)parameterBufferSizeAndAlign {
    return (MTLSizeAndAlign){rate_map_parameter_size(_map), rate_map_parameter_alignment()};
}
- (void)copyParameterDataToBuffer:(id<MTLBuffer>)buffer offset:(NSUInteger)offset {
    if (buffer.device != _device || buffer.storageMode != MTLStorageModeShared ||
        rate_map_copy(_map, buffer.contents, buffer.length, offset) != 0) {
        [NSException raise:NSInvalidArgumentException format:@"Invalid rasterisation rate map buffer, range or alignment"];
    }
}
- (MTLSize)physicalSizeForLayer:(NSUInteger)layer {
    uint32_t width = 0, height = 0;
    if (layer < _map->layers) rate_map_physical_size(_map, (uint32_t)layer, &width, &height);
    return MTLSizeMake(width, height, 0);
}
- (MTLCoordinate2D)mapScreenToPhysicalCoordinates:(MTLCoordinate2D)xy forLayer:(NSUInteger)layer {
    if (layer >= _map->layers) return (MTLCoordinate2D){0, 0};
    rate_map_coordinates(_map, (uint32_t)layer, 0, &xy.x, &xy.y);
    return xy;
}
- (MTLCoordinate2D)mapPhysicalToScreenCoordinates:(MTLCoordinate2D)xy forLayer:(NSUInteger)layer {
    if (layer >= _map->layers) return (MTLCoordinate2D){0, 0};
    rate_map_coordinates(_map, (uint32_t)layer, 1, &xy.x, &xy.y);
    return xy;
}
@end

@implementation INXHeap
+ (Protocol *)proto { return @protocol(MTLHeap); }
- (MTLStorageMode)storageMode { return _d.storageMode; }
- (MTLCPUCacheMode)cpuCacheMode { return _d.cpuCacheMode; }
- (MTLHazardTrackingMode)hazardTrackingMode { return _d.hazardTrackingMode; }
- (MTLResourceOptions)resourceOptions { return _d.resourceOptions; }
- (MTLHeapType)type { return MTLHeapTypeAutomatic; }   /* 10.INIX-715: as the Mac answers CoreRE (42195571846: 0) */
- (NSUInteger)size { return _d.size; }
- (NSUInteger)usedSize { return atomic_load(&_used); }
- (NSUInteger)currentAllocatedSize { return _d.size; }
- (NSUInteger)maxAvailableSizeWithAlignment:(NSUInteger)a { NSUInteger u = atomic_load(&_used); return u < _d.size ? _d.size - u : 0; }
- (MTLPurgeableState)setPurgeableState:(MTLPurgeableState)s { return MTLPurgeableStateNonVolatile; }
- (id<MTLBuffer>)newBufferWithLength:(NSUInteger)n options:(MTLResourceOptions)o { atomic_fetch_add(&_used, n); return [(INXDevice *)_device buffer:n options:o]; }
- (id<MTLBuffer>)newBufferWithLength:(NSUInteger)n options:(MTLResourceOptions)o offset:(NSUInteger)off { return [self newBufferWithLength:n options:o]; }
- (id<MTLTexture>)newTextureWithDescriptor:(MTLTextureDescriptor *)d
{
    INXTexture *t = [[INXTexture alloc] initWithDevice:_device descriptor:d]; atomic_fetch_add(&_used, t.allocatedSize); return t;
}
- (id<MTLTexture>)newTextureWithDescriptor:(MTLTextureDescriptor *)d offset:(NSUInteger)off { return [self newTextureWithDescriptor:d]; }
@end

/* ------------------------------------------------------------------------------------------------------------------------------------ */
/* 10.INIX-710: buffers and pipelines on mtlhost. A pipeline that mtlhost cannot make (a function the translator refuses, a format the runtime
 * lacks) is still handed out, as the Mac would hand it out; its dispatches and draws are then skipped and counted as not executed. */

static void gpu_newbuf(INXBuffer *b)
{
    if (!smb_on()) return;
    struct { uint32_t id, pad; uint64_t len; } w = { smb_id(SMB_BUF), 0, b->_length };
    void *r = NULL; size_t n = 0;
    if (smb_call(MW_NEWBUF, &w, sizeof w, &r, &n) == 0 && n >= 8) { b->_rid = w.id; memcpy(&b->_gaddr, r, 8); }
    else b->_gpuerr = [NSString stringWithFormat:@"%s", r ? (char *)r : "?"];
    free(r);
}

static NSString *fn_err(id f, const char *what)
{
    if (!f) return nil;
    if (![(id)f isKindOfClass:[INXFunction class]]) return [NSString stringWithFormat:@"%s function is not softmtl's", what];
    INXFunction *x = f;
    return x->_rid ? nil : [NSString stringWithFormat:@"%s function %@: %@", what, x->_name, x->_gpuerr ? x->_gpuerr : @"not on the host"];
}

static BOOL is_stitched_function(id object)
{
    if (![object isKindOfClass:[INXFunction class]]) return NO;
    INXLibrary *library = ((INXFunction *)object)->_library;
    return library && library->_stitched;
}

static BOOL has_stitched_functions(MTLLinkedFunctions *linked)
{
    for (id f in linked.functions) if (is_stitched_function(f)) return YES;
    for (id f in linked.privateFunctions) if (is_stitched_function(f)) return YES;
    return NO;
}

static uint32_t gpu_stage_id(INXState *s, id<MTLFunction> stage, MTLLinkedFunctions *linked, int stageIndex)
{
    uint32_t original = stage ? ((INXFunction *)stage)->_rid : 0;
    if (!linked.functions.count && !linked.privateFunctions.count) return original;
    if (!original) { s->_gpuerr = @"linked functions require a pipeline stage"; return 0; }
    if (linked.groups.count || linked.binaryFunctions.count ||
        linked.functions.count + linked.privateFunctions.count > MW_STITCH_MAX_ITEMS) {
        s->_gpuerr = @"unsupported pipeline linked functions";
        return 0;
    }
    NSArray *functions = [(linked.functions ?: @[]) arrayByAddingObjectsFromArray:linked.privateFunctions ?: @[]];
    struct mw_stitch_fn h = { smb_id(SMB_FN), original, (uint32_t)functions.count };
    NSMutableData *data = [NSMutableData dataWithBytes:&h length:sizeof h];
    BOOL stitched = NO;
    NSMutableArray<INXFunction *> *visible = [NSMutableArray array];
    for (id f in functions) {
        if (![f isKindOfClass:[INXFunction class]]) {
            s->_gpuerr = @"invalid linked function";
            return 0;
        }
        INXFunction *fn = f;
        if (!fn->_rid || fn->_device != s->_device || fn->_type != MTLFunctionTypeVisible) {
            s->_gpuerr = @"invalid linked function";
            return 0;
        }
        if (is_stitched_function(fn)) stitched = YES;
        else [visible addObject:fn];
        [data appendBytes:&fn->_rid length:sizeof fn->_rid];
    }
    if (visible.count && !(visible_stage_caps() & (1u << stageIndex))) {
        s->_gpuerr = @"the GPU bridge does not support visible function tables in this stage";
        return 0;
    }
    void *r = NULL;
    int result = smb_call(stitched ? MW_STITCH_FN : MW_VISIBLE_FN, data.bytes, data.length, &r, NULL);
    if (result) {
        s->_gpuerr = r ? [NSString stringWithUTF8String:r] : nil;
        if (!s->_gpuerr) s->_gpuerr = @"GPU bridge could not link stage";
    } else if (visible.count) {
        s->_visibleStages[stageIndex] = h.id;
        s->_visibleFunctions[stageIndex] = [visible copy];
    }
    free(r);
    return result ? 0 : h.id;
}

static BOOL linked_pipeline_failed(INXState *s, NSError **error)
{
    if (s->_rid) return NO;
    if (error) *error = [NSError errorWithDomain:MTLLibraryErrorDomain code:MTLLibraryErrorCompileFailure
                                        userInfo:@{NSLocalizedDescriptionKey: s->_gpuerr ?: @"GPU bridge unavailable for linked pipeline"}];
    return YES;
}

static void gpu_cpipe(INXState *s, id<MTLFunction> f)
{
    if (!smb_on()) return;
    if (!f) { s->_gpuerr = @"no compute function"; return; }
    if ((s->_gpuerr = fn_err(f, "compute"))) return;
    MTLLinkedFunctions *linked = [s->_desc isKindOfClass:[MTLComputePipelineDescriptor class]] ?
        ((MTLComputePipelineDescriptor *)s->_desc).linkedFunctions : nil;
    uint32_t stage = gpu_stage_id(s, f, linked, 2);
    if (!stage) return;
    uint32_t w[2] = { smb_id(SMB_CPIPE), stage };
    void *r = NULL; size_t n = 0;
    if (smb_call(MW_CPIPE, w, sizeof w, &r, &n) == 0) s->_rid = w[0];
    else { s->_gpuerr = [NSString stringWithFormat:@"%s", r ? (char *)r : "?"]; fprintf(stderr, "softmtl: gpu: compute pipeline not on the host: %s\n", s->_gpuerr.UTF8String); }
    free(r);
}

static int32_t vkvertex(MTLVertexFormat f)
{
    switch (f) {
    case MTLVertexFormatUChar4Normalized: return 37; case MTLVertexFormatChar4Normalized: return 38; case MTLVertexFormatUChar4: return 41; case MTLVertexFormatChar4: return 42;
    case MTLVertexFormatUChar2Normalized: return 16; case MTLVertexFormatUChar4Normalized_BGRA: return 44;
    case MTLVertexFormatUShort2Normalized: return 77; case MTLVertexFormatShort2Normalized: return 78; case MTLVertexFormatUShort2: return 81; case MTLVertexFormatShort2: return 82;
    case MTLVertexFormatUShort4Normalized: return 91; case MTLVertexFormatShort4Normalized: return 92; case MTLVertexFormatUShort4: return 95; case MTLVertexFormatShort4: return 96;
    case MTLVertexFormatHalf: return 76; case MTLVertexFormatHalf2: return 83; case MTLVertexFormatHalf3: return 90; case MTLVertexFormatHalf4: return 97;
    case MTLVertexFormatFloat: return 100; case MTLVertexFormatFloat2: return 103; case MTLVertexFormatFloat3: return 106; case MTLVertexFormatFloat4: return 109;
    case MTLVertexFormatUInt: return 98; case MTLVertexFormatInt: return 99; case MTLVertexFormatUInt2: return 101; case MTLVertexFormatInt2: return 102;
    case MTLVertexFormatUInt3: return 104; case MTLVertexFormatInt3: return 105; case MTLVertexFormatUInt4: return 107; case MTLVertexFormatInt4: return 108;
    case MTLVertexFormatUInt1010102Normalized: return 64; case MTLVertexFormatInt1010102Normalized: return 65;
    default: return 0;
    }
}

static struct mw_blend attachment_blend(MTLRenderPipelineColorAttachmentDescriptor *a)
{
    MTLColorWriteMask m = a.writeMask;
    int32_t mask = (m & MTLColorWriteMaskRed ? 1 : 0) | (m & MTLColorWriteMaskGreen ? 2 : 0)
                 | (m & MTLColorWriteMaskBlue ? 4 : 0) | (m & MTLColorWriteMaskAlpha ? 8 : 0);
    return (struct mw_blend){ 1, a.blendingEnabled, (int32_t)a.rgbBlendOperation, (int32_t)a.alphaBlendOperation,
        (int32_t)a.sourceRGBBlendFactor, (int32_t)a.destinationRGBBlendFactor,
        (int32_t)a.sourceAlphaBlendFactor, (int32_t)a.destinationAlphaBlendFactor, mask };
}

static void gpu_rpipe(INXState *s, MTLRenderPipelineDescriptor *d)
{
    if (!smb_on()) return;
    if ((s->_gpuerr = fn_err(d.vertexFunction, "vertex")) || (s->_gpuerr = fn_err(d.fragmentFunction, "fragment"))) return;
    if (!d.vertexFunction) { s->_gpuerr = @"no vertex function"; return; }
    /* 10.INIX-719: the samples per pixel come from the pass's attachments on the host; alpha to coverage and to one are not carried */
    if (d.rasterSampleCount > 1 && (d.alphaToCoverageEnabled || d.alphaToOneEnabled)) { s->_gpuerr = @"alpha to coverage or alpha to one"; return; }
    MTLRenderPipelineColorAttachmentDescriptor *c = d.colorAttachments[0];
    struct mw_rpipe h = { smb_id(SMB_RPIPE), 0, 0,
        (int32_t)c.pixelFormat, (int32_t)d.depthAttachmentPixelFormat, d.rasterizationEnabled, attachment_blend(c), 0, 0 };
    struct mw_blend other[MW_SECONDARY_COLORS] = {0};
    for (NSUInteger i = 1; i <= MW_SECONDARY_COLORS; i++) {
        MTLRenderPipelineColorAttachmentDescriptor *a = d.colorAttachments[i];
        if (a.pixelFormat != MTLPixelFormatInvalid) other[i - 1] = attachment_blend(a);
    }
    NSMutableData *attrs = [NSMutableData data], *lays = [NSMutableData data];
    MTLVertexDescriptor *vd = d.vertexDescriptor;
    if (vd) {
        for (uint32_t i = 0; i < 31; i++) {
            MTLVertexAttributeDescriptor *a = vd.attributes[i];
            if (a.format == MTLVertexFormatInvalid) continue;
            int32_t f = vkvertex(a.format);
            if (!f) { s->_gpuerr = [NSString stringWithFormat:@"vertex format %lu", (unsigned long)a.format]; return; }
            struct mw_attr x = { i, f, (uint32_t)a.offset, (uint32_t)a.bufferIndex }; [attrs appendBytes:&x length:sizeof x]; h.nattr++;
        }
        for (uint32_t i = 0; i < 31; i++) {
            MTLVertexBufferLayoutDescriptor *l = vd.layouts[i];
            if (!l.stride) continue;
            BOOL konst = l.stepFunction == MTLVertexStepFunctionConstant;   /* 10.INIX-715: every vertex reads the same element: a stride-0 per-vertex binding */
            if (!konst && l.stepFunction != MTLVertexStepFunctionPerVertex && l.stepFunction != MTLVertexStepFunctionPerInstance) { s->_gpuerr = [NSString stringWithFormat:@"vertex step function %lu", (unsigned long)l.stepFunction]; return; }
            if (!konst && l.stepRate != 1) { s->_gpuerr = @"vertex step rate other than 1"; return; }
            struct mw_layout x = { i, konst ? 0 : (uint32_t)l.stride, l.stepFunction == MTLVertexStepFunctionPerInstance, 0 }; [lays appendBytes:&x length:sizeof x]; h.nlayout++;
        }
    }
    h.vfn = gpu_stage_id(s, d.vertexFunction, d.vertexLinkedFunctions, 0);
    if (s->_gpuerr) return;
    h.ffn = gpu_stage_id(s, d.fragmentFunction, d.fragmentLinkedFunctions, 1);
    if (s->_gpuerr) {
        if (!s->_visibleStages[0] && has_stitched_functions(d.vertexLinkedFunctions)) {
            uint32_t release[] = { MW_FREE_STITCH_STAGE, h.vfn };
            smb_call(MW_FREE, release, sizeof release, NULL, NULL);
        }
        return;
    }
    NSMutableData *m2 = [NSMutableData dataWithBytes:&h length:sizeof h]; [m2 appendData:attrs]; [m2 appendData:lays];
    void *r = NULL; size_t n = 0;
    if (smb_rpipe(m2.bytes, m2.length, other, &r, &n) == 0) s->_rid = h.id;
    else { s->_gpuerr = [NSString stringWithFormat:@"%s", r ? (char *)r : "?"]; fprintf(stderr, "softmtl: gpu: render pipeline not on the host: %s\n", s->_gpuerr.UTF8String); }
    free(r);
}

/* ------------------------------------------------------------------------------------------------------------------------------------ */
/* The device */


@implementation INXDevice
+ (Protocol *)proto { return @protocol(MTLDevice); }
- (NSString *)name
{
    if (smb_on()) return [NSString stringWithFormat:@"iNIX software Metal device (softmtl, shaders on Vulkan: %s)", smb_device()];
    return @"iNIX software Metal device (softmtl, no shader execution)";
}
- (uint64_t)registryID { return 0x692; }
- (MTLArchitecture *)architecture { return nil; }
- (MTLSize)maxThreadsPerThreadgroup { return MTLSizeMake(1024, 1024, 1024); }
- (BOOL)isLowPower { return NO; }
- (BOOL)isHeadless { return YES; }
- (BOOL)isRemovable { return NO; }
- (BOOL)hasUnifiedMemory { return YES; }
- (uint64_t)recommendedMaxWorkingSetSize { return 8ull << 30; }
#if TARGET_OS_OSX
- (MTLDeviceLocation)location { return MTLDeviceLocationBuiltIn; }
- (NSUInteger)locationNumber { return 0; }
- (uint64_t)maxTransferRate { return 0; }
- (BOOL)isDepth24Stencil8PixelFormatSupported { return YES; }
#endif
- (MTLReadWriteTextureTier)readWriteTextureSupport { return MTLReadWriteTextureTier2; }
- (MTLArgumentBuffersTier)argumentBuffersSupport { return MTLArgumentBuffersTier2; }
- (BOOL)areRasterOrderGroupsSupported { return NO; }
- (BOOL)supports32BitFloatFiltering { return YES; }
- (BOOL)supports32BitMSAA { return NO; }
- (BOOL)supportsQueryTextureLOD { return YES; }
#if TARGET_OS_OSX
- (BOOL)supportsBCTextureCompression { return YES; }
#endif
- (BOOL)supportsPullModelInterpolation { return NO; }
- (BOOL)areBarycentricCoordsSupported { return NO; }
- (BOOL)supportsShaderBarycentricCoordinates { return yes_env("barycentric"); }
- (NSUInteger)currentAllocatedSize { return (NSUInteger)atomic_load(&allocated); }
- (NSUInteger)maxThreadgroupMemoryLength { return 32768; }
- (NSUInteger)maxArgumentBufferSamplerCount { return 1024; }
- (BOOL)areProgrammableSamplePositionsSupported { return yes_env("samplepositions"); }
- (BOOL)supportsRasterizationRateMapWithLayerCount:(NSUInteger)n {
    if (!n || n > IM_RATE_MAP_MAX_LAYERS) return NO;
    uint32_t cap = n == 1 ? MW_CAP_RATE_MAP_PASS : MW_CAP_LAYERED_RATE_MAP;
    return (visible_stage_caps() & cap) || yes_env("ratemap");
}
- (id<MTLRasterizationRateMap>)newRasterizationRateMapWithDescriptor:(MTLRasterizationRateMapDescriptor *)d {
    MTLSize size = d.screenSize;
    NSUInteger layers = d.layerCount;
    if (!layers || layers > IM_RATE_MAP_MAX_LAYERS || !size.width || size.width > IM_RATE_MAP_MAX_EXTENT ||
        !size.height || size.height > IM_RATE_MAP_MAX_EXTENT) return nil;

    uint32_t counts[2 * IM_RATE_MAP_MAX_LAYERS];
    NSMutableData *samples = [NSMutableData data];
    for (NSUInteger i = 0; i < layers; i++) {
        MTLRasterizationRateLayerDescriptor *layer = [d layerAtIndex:i];
        MTLSize n = layer.sampleCount;
        if (!n.width || n.width > IM_RATE_MAP_MAX_EXTENT || !n.height || n.height > IM_RATE_MAP_MAX_EXTENT) return nil;
        counts[2 * i] = (uint32_t)n.width;
        counts[2 * i + 1] = (uint32_t)n.height;
        [samples appendBytes:layer.horizontalSampleStorage length:n.width * sizeof(float)];
        [samples appendBytes:layer.verticalSampleStorage length:n.height * sizeof(float)];
    }

    IMRateMap *map = rate_map_create((uint32_t)size.width, (uint32_t)size.height, (uint32_t)layers,
                                    counts, samples.bytes, samples.length / sizeof(float));
    if (!map) return nil;
    INXRateMap *result = [INXRateMap new];
    result->_map = map;
    result->_device = self;
    result.label = d.label;
    return result;
}
- (BOOL)supportsVertexAmplificationCount:(NSUInteger)n { return n == 1 || (n == 2 && yes_env("amplification")); }
- (BOOL)supportsTextureSampleCount:(NSUInteger)n { return n == 1 || n == 4; }
- (BOOL)supportsDynamicLibraries { return NO; }
- (BOOL)supportsRenderDynamicLibraries { return NO; }
- (BOOL)supportsRaytracing { return NO; }
- (BOOL)supportsFunctionPointers { return (visible_stage_caps() & (1u << 2)) != 0; }
- (BOOL)supportsTextureWriteRoundingMode:(NSInteger)m { return m >= 0 && m <= 2; }   /* 10.INIX-715: as the Mac answers (0:1 1:1 2:1 3:0, 42195571846); not in the public headers */
- (BOOL)supportsFunctionPointersFromRender { return (visible_stage_caps() & 3) == 3; }
- (BOOL)supportsRaytracingFromRender { return NO; }
- (BOOL)supportsPrimitiveMotionBlur { return NO; }
- (BOOL)shouldMaximizeConcurrentCompilation { return NO; }
- (void)setShouldMaximizeConcurrentCompilation:(BOOL)b { }
- (NSUInteger)maximumConcurrentCompilationTaskCount { return 1; }
- (NSUInteger)maxBufferLength { return 8ull << 30; }   /* 10.INIX-715: as the Mac (42195571846) */
- (NSUInteger)sparseTileSizeInBytes { return 16384; }
- (BOOL)supportsCounterSampling:(MTLCounterSamplingPoint)p { return NO; }
- (NSArray *)counterSets { return @[]; }
- (NSUInteger)minimumLinearTextureAlignmentForPixelFormat:(MTLPixelFormat)f { return 16; }
- (NSUInteger)minimumTextureBufferAlignmentForPixelFormat:(MTLPixelFormat)f { return 16; }
- (MTLSize)sparseTileSizeWithTextureType:(MTLTextureType)t pixelFormat:(MTLPixelFormat)f sampleCount:(NSUInteger)n { return MTLSizeMake(0, 0, 0); }
- (void)getDefaultSamplePositions:(MTLSamplePosition *)p count:(NSUInteger)n { for (NSUInteger i = 0; i < n; i++) p[i] = MTLSamplePositionMake(0.5f, 0.5f); }
- (BOOL)supportsFamily:(MTLGPUFamily)f
{
    /* 10.INIX-692: the portable families and Mac2 only (until 10.INIX-715, below).
     * 10.INIX-710: INIX_SOFTMTL_FAMILIES=N,N,... (MTLGPUFamily raw values, e.g. 1007 Apple7, 2002 Mac2, 3003 Common3, 5001 Metal3) replaces that
     * list, so a run can take the code paths the Mac's device takes; what the bridge then cannot run is reported as not executed. */
    const char *fl = getenv("INIX_SOFTMTL_FAMILIES");
    /* 10.INIX-715: the families the Mac's device claims (render710 "R710 FAMILIES", probe715 "P715 DEV families"): Apple1-5, Mac1, Mac2, Common1-3.
     * With only the portable ones MPS refuses CoreRE's sRGB textures ("format 81 must be writable"). INIX_SOFTMTL_FAMILIES still replaces the list. */
    BOOL r = (f >= MTLGPUFamilyApple1 && f <= MTLGPUFamilyApple5) || f == 2001 || f == MTLGPUFamilyMac2 || f == MTLGPUFamilyCommon1 || f == MTLGPUFamilyCommon2 || f == MTLGPUFamilyCommon3;
    if (fl) { r = NO; for (const char *q = fl; *q; ) { long v = strtol(q, (char **)&q, 10); if (v == (long)f) r = YES; while (*q && (*q < '0' || *q > '9')) q++; } }
    TRACE("supportsFamily %ld -> %d", (long)f, r);
    return r;
}
- (BOOL)supportsFeatureSet:(MTLFeatureSet)fs { return NO; }
/* not in the public headers; asked by CoreRE (observed). A software device claims neither. */
- (BOOL)supportsLayeredRendering { return yes_env("layered"); }
- (BOOL)supportsSeparateDepthStencil { return YES; }   /* 10.INIX-715: as the Mac (42195571846); depth 252 and stencil 253 are separate textures */
/* not in the public headers; asked by MetalPerformanceShaders (observed). Limits as the public ones above; no optional shader feature. */
- (NSString *)productName { return self.name; }
- (NSUInteger)maxTextureLayers { return 2048; }
/* 10.INIX-715: not in the public headers; answered as the Mac answers CoreRE (42195571846) */
- (BOOL)isFloat32FilteringSupported { return YES; }
- (BOOL)isMsaa32bSupported { return YES; }
- (BOOL)supportsTextureSwizzle { return YES; }
- (NSUInteger)maxComputeThreadgroupMemory { return 32768; }
- (BOOL)supportsArrayOfTextures { return NO; }
- (BOOL)supportsWritableArrayOfTextures { return NO; }
- (BOOL)supportsReadWriteTextureArgumentsTier2 { return NO; }
- (BOOL)supportsTileShaders { BOOL r = (compositor_caps() & MW_COMPOSITOR_CAP_TILE) != 0; TRACE("supportsTileShaders -> %d", r); return r; }
- (BOOL)supportsSIMDGroup { BOOL r = (compositor_caps() & MW_COMPOSITOR_CAP_SIMDGROUP) != 0; TRACE("supportsSIMDGroup -> %d", r); return r; }
- (BOOL)supportsSIMDShuffleAndFill { BOOL r = (compositor_caps() & MW_COMPOSITOR_CAP_SHUFFLE) != 0; TRACE("supportsSIMDShuffleAndFill -> %d", r); return r; }
- (BOOL)supportsSIMDReduction { return NO; }
- (BOOL)supportsSIMDShufflesAndBroadcast { return NO; }
- (BOOL)supportsQuadShufflesAndBroadcast { return NO; }
- (BOOL)supportsFloat16BCubicFiltering { return NO; }
- (BOOL)supportsNorm16BCubicFiltering { return NO; }
- (BOOL)supportsCommandBufferJump { return NO; }
- (BOOL)supportsBufferWithIOSurface { return NO; }
/* 14.793: MTLDeviceSPI limits and capabilities queried by QuartzCore (backboardd) before Metal compositor init. */
- (NSUInteger)maxTextureWidth1D { return 16384; }
- (NSUInteger)maxTextureWidth2D { return 16384; }
- (NSUInteger)maxTextureHeight2D { return 16384; }
- (NSUInteger)maxTextureWidth3D { return 2048; }
- (NSUInteger)maxTextureHeight3D { return 2048; }
- (NSUInteger)maxTextureDepth3D { return 2048; }
- (NSUInteger)maxTextureDimensionCube { return 16384; }
- (NSUInteger)maxColorAttachments { return 8; }
- (NSUInteger)maxFragmentTextures { return 96; }
- (NSUInteger)maxVertexTextures { return 96; }
- (NSUInteger)maxComputeTextures { return 96; }
- (NSUInteger)maxFragmentSamplers { return 16; }
- (NSUInteger)maxVertexSamplers { return 16; }
- (NSUInteger)maxComputeSamplers { return 16; }
- (NSUInteger)maxFragmentBuffers { return 31; }
- (NSUInteger)maxVertexBuffers { return 31; }
- (NSUInteger)maxComputeBuffers { return 31; }
- (NSUInteger)maxVertexAttributes { return 16; }
- (NSUInteger)minConstantBufferAlignmentBytes { return 16; }
- (NSUInteger)minBufferNoCopyAlignmentBytes { return 16384; }
- (NSUInteger)iosurfaceReadOnlyTextureAlignmentBytes { return 16; }
- (NSUInteger)iosurfaceTextureAlignmentBytes { return 16; }
- (NSUInteger)maxFramebufferStorageBits { return 256; }
- (NSUInteger)maxComputeThreadgroupMemoryAlignmentBytes { return 16; }
- (BOOL)supportsMemorylessRenderTargets { return YES; }
- (BOOL)supportsNonUniformThreadgroupSize { return NO; }
- (BOOL)isFramebufferReadSupported { return YES; }
- (BOOL)supportsRasterOrderGroups { return [self areRasterOrderGroupsSupported]; }
- (BOOL)supportsYCBCRFormats12 { return NO; }
- (BOOL)supportsYCBCRPackedFormats12 { return NO; }
- (BOOL)supportsLossyCompression { return NO; }

- (INXBuffer *)buffer:(NSUInteger)n options:(MTLResourceOptions)o
{
    INXBuffer *b = [INXBuffer new]; b->_device = self; b->_opts = o; b->_length = n; b->_owned = YES;
    if (posix_memalign(&b->_bytes, 16384, n ? n : 1)) return nil;
    memset(b->_bytes, 0, n);
    atomic_fetch_add(&allocated, n);
    gpu_newbuf(b);
    return b;
}
- (id<MTLBuffer>)newBufferWithLength:(NSUInteger)n options:(MTLResourceOptions)o { return [self buffer:n options:o]; }
- (id<MTLBuffer>)newBufferWithBytes:(const void *)p length:(NSUInteger)n options:(MTLResourceOptions)o
{
    INXBuffer *b = [self buffer:n options:o]; if (b && p) memcpy(b->_bytes, p, n); return b;
}
- (id<MTLBuffer>)newBufferWithBytesNoCopy:(void *)p length:(NSUInteger)n options:(MTLResourceOptions)o deallocator:(void (^)(void *, NSUInteger))d
{
    if (!p && n) return nil;
    INXBuffer *b = [INXBuffer new]; b->_device = self; b->_opts = o; b->_length = n; b->_bytes = p; b->_dealloc = [d copy]; gpu_newbuf(b); return b;
}
- (id<MTLTexture>)newTextureWithDescriptor:(MTLTextureDescriptor *)d { return [[INXTexture alloc] initWithDevice:self descriptor:d]; }
- (id<MTLTexture>)newTextureWithDescriptor:(MTLTextureDescriptor *)d iosurface:(IOSurfaceRef)surface plane:(NSUInteger)plane
{
    if (!d || !surface) return nil;
    size_t planeCount = IOSurfaceGetPlaneCount(surface);
    if (planeCount ? plane >= planeCount : plane > 0) return nil;
    return [[INXTexture alloc] initWithDevice:self descriptor:d iosurface:surface plane:plane];
}
- (BOOL)supportsSharedTextureHandles { return YES; }
- (id<MTLTexture>)newSharedTextureWithDescriptor:(MTLTextureDescriptor *)d { return d ? [[INXTexture alloc] initWithDevice:self sharedDescriptor:d] : nil; }
- (id<MTLTexture>)newSharedTextureWithHandle:(id)h
{
    IOSurfaceRef s = [h respondsToSelector:@selector(ioSurface)] ? [(INXTextureHandle *)h ioSurface] : NULL;
    if (!s) { fprintf(stderr, "softmtl: a shared texture handle without a surface\n"); return nil; }
    return [[INXTexture alloc] initWithDevice:self sharedSurface:s];
}
- (MTLSizeAndAlign)heapTextureSizeAndAlignWithDescriptor:(MTLTextureDescriptor *)d
{
    INXTexture *t = [[INXTexture alloc] initWithDevice:self descriptor:d];
    if (!t) return (MTLSizeAndAlign){0, 0};
    NSUInteger n = t.allocatedSize; atomic_fetch_sub(&allocated, n);
    return (MTLSizeAndAlign){ (n + 16383) & ~16383ul, 16384 };
}
- (MTLSizeAndAlign)heapBufferSizeAndAlignWithLength:(NSUInteger)n options:(MTLResourceOptions)o { return (MTLSizeAndAlign){ (n + 16383) & ~16383ul, 16384 }; }
- (id<MTLSamplerState>)newSamplerStateWithDescriptor:(MTLSamplerDescriptor *)d
{
    INXState *s = [INXState new]; s->_device = self; s->_desc = [d copy]; s->_label = d.label;
    if (smb_on()) {
        struct mw_samp w = { smb_id(SMB_SAMP), (int32_t)d.minFilter, (int32_t)d.magFilter, (int32_t)d.mipFilter, (int32_t)d.sAddressMode, (int32_t)d.tAddressMode, (int32_t)d.rAddressMode, d.normalizedCoordinates };
        void *r = NULL; size_t n = 0;
        if (smb_call(MW_NEWSAMP, &w, sizeof w, &r, &n) == 0 && n >= 4) { s->_rid = w.id; memcpy(&s->_gidx, r, 4); }
        else s->_gpuerr = [NSString stringWithFormat:@"%s", r ? (char *)r : "?"];
        free(r);
    }
    return s;
}
- (id<MTLDepthStencilState>)newDepthStencilStateWithDescriptor:(MTLDepthStencilDescriptor *)d { INXState *s = [INXState new]; s->_device = self; s->_desc = [d copy]; s->_label = d.label; return s; }
- (id<MTLCommandQueue>)newCommandQueue { INXQueue *q = [INXQueue new]; q->_device = self; return q; }
- (id<MTLCommandQueue>)newCommandQueueWithMaxCommandBufferCount:(NSUInteger)n { return [self newCommandQueue]; }
- (id<MTLCommandQueue>)newCommandQueueWithDescriptor:(MTLCommandQueueDescriptor *)d { return [self newCommandQueue]; }
- (id<MTLEvent>)newEvent { INXEvent *e = [INXEvent new]; e->_device = self; return e; }
- (id<MTLSharedEvent>)newSharedEvent { INXEvent *e = [INXEvent new]; e->_device = self; return e; }
- (id<MTLSharedEvent>)newSharedEventWithHandle:(MTLSharedEventHandle *)h
{
    if (object_getClass(h) != [INXEventHandle class]) { fprintf(stderr, "softmtl: %s\n", h ? "a shared event handle of another device" : "no shared event handle"); return nil; }   /* it names Metal's class as its own */
    return [[INXEvent alloc] initWithDevice:self surface:((INXEventHandle *)h)->_surface label:h.label];
}
- (id<MTLSharedEvent>)newSharedEventWithMachPort:(mach_port_t)port
{
    IOSurfaceRef s = IOSurfaceLookupFromMachPort(port);
    INXEvent *e = [[INXEvent alloc] initWithDevice:self surface:s label:nil];
    if (s) CFRelease(s);
    return e;
}
- (id<MTLHeap>)newHeapWithDescriptor:(MTLHeapDescriptor *)d { INXHeap *h = [INXHeap new]; h->_device = self; h->_d = [d copy]; return h; }
- (id<MTLFence>)newFence { INXEvent *e = [INXEvent new]; e->_device = self; return e; }
/* mo-4zvmmv: RealityKit describes the argument buffer of its draws this way */
- (id<MTLArgumentEncoder>)newArgumentEncoderWithArguments:(NSArray<MTLArgumentDescriptor *> *)a { INXArgEnc *e = [[INXArgEnc alloc] initWithArguments:a]; if (e) e->_device = self; return e; }

- (id<MTLLibrary>)libraryFromData:(NSData *)data error:(NSError **)err what:(NSString *)what
{
    if (!data) {
        TRACE("library %s: not found", what.UTF8String);
        if (err) *err = [NSError errorWithDomain:MTLLibraryErrorDomain code:MTLLibraryErrorFileNotFound userInfo:@{ NSLocalizedDescriptionKey: what ? what : @"(no path)" }];
        return nil;
    }
    INXLibrary *l = [[INXLibrary alloc] initWithDevice:self data:data];
    TRACE("library %s: %lu functions", what.UTF8String, (unsigned long)l->_names.count);
    return l;
}
- (id<MTLLibrary>)newLibraryWithURL:(NSURL *)u error:(NSError **)err { return [self libraryFromData:u ? [NSData dataWithContentsOfURL:u] : nil error:err what:u.absoluteString]; }
- (id<MTLLibrary>)newLibraryWithFile:(NSString *)p error:(NSError **)err { return [self libraryFromData:[NSData dataWithContentsOfFile:p] error:err what:p]; }
- (id<MTLLibrary>)newLibraryWithData:(dispatch_data_t)d error:(NSError **)err
{
    NSMutableData *m = [NSMutableData data];
    dispatch_data_apply(d, ^bool(dispatch_data_t r, size_t o, const void *b, size_t n) { [m appendBytes:b length:n]; return true; });
    return [self libraryFromData:m error:err what:@"(data)"];
}
- (id<MTLLibrary>)newDefaultLibraryWithBundle:(NSBundle *)b error:(NSError **)err
{
    NSString *p = [b pathForResource:@"default" ofType:@"metallib"];
    return [self libraryFromData:p ? [NSData dataWithContentsOfFile:p] : nil error:err what:p ? p : [NSString stringWithFormat:@"no default.metallib in %@", b.bundlePath]];
}
- (id<MTLLibrary>)newDefaultLibrary { return [self newDefaultLibraryWithBundle:[NSBundle mainBundle] error:NULL]; }
- (id<MTLLibrary>)newLibraryWithSource:(NSString *)s options:(MTLCompileOptions *)o error:(NSError **)err
{
    fprintf(stderr, "softmtl: refused: newLibraryWithSource (no Metal compiler on this device)\n");
    if (err) *err = [NSError errorWithDomain:MTLLibraryErrorDomain code:MTLLibraryErrorUnsupported userInfo:@{ NSLocalizedDescriptionKey: @"softmtl has no Metal source compiler" }];
    return nil;
}
- (id<MTLLibrary>)newLibraryWithStitchedDescriptor:(MTLStitchedLibraryDescriptor *)d error:(NSError **)err
{
    NSString *failure = nil;
    INXLibrary *library = stitched_library(self, d, &failure);
    if (!library && err) *err = [NSError errorWithDomain:MTLLibraryErrorDomain code:MTLLibraryErrorCompileFailure
                                                userInfo:@{NSLocalizedDescriptionKey: failure ?: @"could not create stitched library"}];
    return library;
}
- (void)newLibraryWithStitchedDescriptor:(MTLStitchedLibraryDescriptor *)d completionHandler:(MTLNewLibraryCompletionHandler)handler
{
    MTLStitchedLibraryDescriptor *descriptor = [d copy];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{
        NSError *error = nil;
        id<MTLLibrary> library = [self newLibraryWithStitchedDescriptor:descriptor error:&error];
        handler(library, error);
    });
}
- (id<MTLRenderPipelineState>)newRenderPipelineStateWithDescriptor:(MTLRenderPipelineDescriptor *)d error:(NSError **)err
{
    INXState *s = [INXState new]; s->_device = self; s->_desc = [d copy]; s->_label = d.label; gpu_rpipe(s, d);
    TRACE("render pipeline %s: %s + %s, linked %lu + %lu%s%s", d.label.UTF8String ?: "-", d.vertexFunction.name.UTF8String ?: "-", d.fragmentFunction.name.UTF8String ?: "-",
          (unsigned long)d.vertexLinkedFunctions.functions.count, (unsigned long)d.fragmentLinkedFunctions.functions.count, s->_gpuerr ? ": not on the host: " : "", s->_gpuerr ? s->_gpuerr.UTF8String : "");
    if ((is_stitched_function(d.vertexFunction) || is_stitched_function(d.fragmentFunction) ||
         d.vertexLinkedFunctions.functions.count || d.vertexLinkedFunctions.privateFunctions.count ||
         d.fragmentLinkedFunctions.functions.count || d.fragmentLinkedFunctions.privateFunctions.count ||
         [s->_gpuerr containsString:@"visible function table"]) &&
        linked_pipeline_failed(s, err)) return nil;
    return s;
}
- (id<MTLRenderPipelineState>)newRenderPipelineStateWithDescriptor:(MTLRenderPipelineDescriptor *)d options:(MTLPipelineOption)o reflection:(MTLAutoreleasedRenderPipelineReflection *)r error:(NSError **)err
{
    if (r) { INXReflection *x = [INXReflection new]; x->_vb = fn_bindings(d.vertexFunction); x->_fb = fn_bindings(d.fragmentFunction); *r = (MTLRenderPipelineReflection *)x; }
    return [self newRenderPipelineStateWithDescriptor:d error:err];
}
- (void)newRenderPipelineStateWithDescriptor:(MTLRenderPipelineDescriptor *)d completionHandler:(MTLNewRenderPipelineStateCompletionHandler)h
{
    NSError *e = nil; id s = [self newRenderPipelineStateWithDescriptor:d error:&e]; h(s, e);
}
- (void)newRenderPipelineStateWithDescriptor:(MTLRenderPipelineDescriptor *)d options:(MTLPipelineOption)o completionHandler:(MTLNewRenderPipelineStateWithReflectionCompletionHandler)h
{
    NSError *e = nil; MTLAutoreleasedRenderPipelineReflection x = nil; id s = [self newRenderPipelineStateWithDescriptor:d options:o reflection:&x error:&e]; h(s, x, e);
}
- (id<MTLRenderPipelineState>)newRenderPipelineStateWithTileDescriptor:(MTLTileRenderPipelineDescriptor *)d error:(NSError **)err
{
    return [self newRenderPipelineStateWithTileDescriptor:d options:0 reflection:nil error:err];
}
- (id<MTLRenderPipelineState>)newRenderPipelineStateWithTileDescriptor:(MTLTileRenderPipelineDescriptor *)d
    options:(MTLPipelineOption)o reflection:(MTLAutoreleasedRenderPipelineReflection *)r error:(NSError **)err
{
    INXState *s = [INXState new];
    s->_device = self;
    s->_desc = [d copy];
    s->_label = d.label;
    s->_tile = YES;
    if (r) *r = nil;
    if (!smb_on()) s->_gpuerr = @"GPU bridge unavailable for tile pipeline";
    else if (!d.tileFunction) s->_gpuerr = @"tile pipeline has no function";
    else if (d.linkedFunctions.functions.count || d.preloadedLibraries.count)
        s->_gpuerr = @"tile pipeline uses linked functions or preloaded libraries";
    else if (!(s->_gpuerr = fn_err(d.tileFunction, "tile"))) {
        struct mw_tilepipe w = {smb_id(SMB_CPIPE), ((INXFunction *)d.tileFunction)->_rid,
            (uint32_t)d.colorAttachments[0].pixelFormat, (uint32_t)d.rasterSampleCount, d.threadgroupSizeMatchesTileSize};
        void *reply = NULL;
        if (smb_call(MW_TILEPIPE, &w, sizeof w, &reply, NULL) == 0) s->_rid = w.id;
        else s->_gpuerr = reply ? [NSString stringWithUTF8String:reply] : @"GPU bridge refused tile pipeline";
        free(reply);
    }
    if (!s->_rid) {
        if (err) *err = [NSError errorWithDomain:MTLLibraryErrorDomain code:MTLLibraryErrorCompileFailure
            userInfo:@{NSLocalizedDescriptionKey: s->_gpuerr ?: @"GPU bridge refused tile pipeline"}];
        return nil;
    }
    if (r) {
        INXReflection *x = [INXReflection new];
        x->_tb = fn_bindings(d.tileFunction);
        *r = (MTLRenderPipelineReflection *)x;
    }
    return s;
}
- (void)newRenderPipelineStateWithTileDescriptor:(MTLTileRenderPipelineDescriptor *)d
    options:(MTLPipelineOption)o completionHandler:(MTLNewRenderPipelineStateWithReflectionCompletionHandler)h
{
    NSError *error = nil;
    MTLAutoreleasedRenderPipelineReflection reflection = nil;
    id pipeline = [self newRenderPipelineStateWithTileDescriptor:d options:o reflection:&reflection error:&error];
    h(pipeline, reflection, error);
}
- (id<MTLComputePipelineState>)newComputePipelineStateWithFunction:(id<MTLFunction>)f error:(NSError **)err
{
    INXState *s = [INXState new]; s->_device = self; s->_desc = f; gpu_cpipe(s, f);
    if ((is_stitched_function(f) || [s->_gpuerr containsString:@"visible function table"]) && linked_pipeline_failed(s, err)) return nil;
    return s;
}
- (id<MTLComputePipelineState>)newComputePipelineStateWithFunction:(id<MTLFunction>)f options:(MTLPipelineOption)o reflection:(MTLAutoreleasedComputePipelineReflection *)r error:(NSError **)err
{
    if (r) { INXReflection *x = [INXReflection new]; x->_cb = fn_bindings(f); *r = (MTLComputePipelineReflection *)x; }
    return [self newComputePipelineStateWithFunction:f error:err];
}
- (id<MTLComputePipelineState>)newComputePipelineStateWithDescriptor:(MTLComputePipelineDescriptor *)d error:(NSError **)err
{
    return [self newComputePipelineStateWithDescriptor:d options:0 reflection:nil error:err];
}
- (id<MTLComputePipelineState>)newComputePipelineStateWithDescriptor:(MTLComputePipelineDescriptor *)d options:(MTLPipelineOption)o reflection:(MTLAutoreleasedComputePipelineReflection *)r error:(NSError **)err
{
    if (r) { INXReflection *x = [INXReflection new]; x->_cb = fn_bindings(d.computeFunction); *r = (MTLComputePipelineReflection *)x; }
    INXState *s = [INXState new]; s->_device = self; s->_desc = [d copy]; s->_label = d.label; gpu_cpipe(s, d.computeFunction);
    if ((is_stitched_function(d.computeFunction) || d.linkedFunctions.functions.count || d.linkedFunctions.privateFunctions.count ||
         [s->_gpuerr containsString:@"visible function table"]) &&
        linked_pipeline_failed(s, err)) return nil;
    return s;
}
- (void)newComputePipelineStateWithFunction:(id<MTLFunction>)f completionHandler:(MTLNewComputePipelineStateCompletionHandler)h
{
    NSError *e = nil; id s = [self newComputePipelineStateWithFunction:f error:&e]; h(s, e);
}
- (void)newComputePipelineStateWithDescriptor:(MTLComputePipelineDescriptor *)d completionHandler:(MTLNewComputePipelineStateCompletionHandler)h
{
    NSError *e = nil; id s = [self newComputePipelineStateWithDescriptor:d error:&e]; h(s, e);
}
- (void)newComputePipelineStateWithDescriptor:(MTLComputePipelineDescriptor *)d options:(MTLPipelineOption)o completionHandler:(MTLNewComputePipelineStateWithReflectionCompletionHandler)h
{
    NSError *e = nil; MTLAutoreleasedComputePipelineReflection x = nil; id s = [self newComputePipelineStateWithDescriptor:d options:o reflection:&x error:&e]; h(s, x, e);
}
@end

/* ------------------------------------------------------------------------------------------------------------------------------------ */
/* Entry points, interposed */

/* INIX_SOFTMTL_MSGS=1: libobjc's own message log (instrumentObjcMessageSends, /tmp/msgSends-PID), from the first device request on */
extern void instrumentObjcMessageSends(BOOL);

static INXDevice *the_device(void)
{
    { const char *v = getenv("INIX_SOFTMTL_MSGS"); if (v && *v == '1') instrumentObjcMessageSends(YES); }
    static INXDevice *d; static dispatch_once_t once;
    dispatch_once(&once, ^{ d = [INXDevice new]; fprintf(stderr, "softmtl: device %s\n", d.name.UTF8String); atexit(gpu_summary); });
    return d;
}
/* INIX_SOFTMTL_DEVICE=0 hands out the system's own devices (for an oracle run on a Mac that keeps the display link part only) */
static int passthrough(void) { const char *v = getenv("INIX_SOFTMTL_DEVICE"); return v && *v == '0'; }
static id<MTLDevice> softmtl_create(void) NS_RETURNS_RETAINED { TRACE("MTLCreateSystemDefaultDevice"); return passthrough() ? MTLCreateSystemDefaultDevice() : the_device(); }
#if TARGET_OS_OSX
static NSArray<id<MTLDevice>> *softmtl_copy_all(void) NS_RETURNS_RETAINED { TRACE("MTLCopyAllDevices"); return passthrough() ? MTLCopyAllDevices() : @[ the_device() ]; }
static NSArray<id<MTLDevice>> *softmtl_copy_all_observer(id<NSObject> __strong *obs, MTLDeviceNotificationHandler h) NS_RETURNS_RETAINED
{
    TRACE("MTLCopyAllDevicesWithObserver");
    if (passthrough()) return MTLCopyAllDevicesWithObserver(obs, h);
    if (obs) *obs = [NSObject new];
    return @[ the_device() ];
}
#endif

__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *replacement, *replacee; } softmtl_interpose[] = {
    { (const void *)softmtl_create, (const void *)MTLCreateSystemDefaultDevice },
#if TARGET_OS_OSX
    { (const void *)softmtl_copy_all, (const void *)MTLCopyAllDevices },
    { (const void *)softmtl_copy_all_observer, (const void *)MTLCopyAllDevicesWithObserver },
#endif
};

__attribute__((constructor)) static void softmtl_handles(void)
{
    if (passthrough()) return;
    Class c = NSClassFromString(@"MTLSharedTextureHandle"), e = NSClassFromString(@"MTLSharedEventHandle");
    if (c) class_addMethod(object_getClass(c), @selector(allocWithZone:), (IMP)texture_handle_alloc, "@@:^{_NSZone=}");
    if (e) class_addMethod(object_getClass(e), @selector(allocWithZone:), (IMP)event_handle_alloc, "@@:^{_NSZone=}");
}

/* mo-4zvmmv: RealityKit's renderer asks for its audio engine (PHASEEngine) between two frames, and again after each failure. There is no audio device here, and PHASE finds that
 * out only when it has made its filters, which takes seconds: visionOS drew one frame in that time. The first failure therefore counts for the process: later requests get
 * the same nil at once. An engine that starts is not touched. All initialisers have at most three arguments, each in an integer register. */
typedef void *(*phase_init_t)(void *self, SEL s, void *a, void *b, void *c);
static struct { SEL s; phase_init_t f; } phase_inits[16];
static int phase_ninits;
static _Atomic int phase_failed;
static void *phase_init(void *self, SEL s, void *a, void *b, void *c)
{
    void *r = NULL;
    for (int i = 0; i < phase_ninits; i++) if (phase_inits[i].s == s) { r = phase_inits[i].f(self, s, a, b, c); break; }
    if (!r && !phase_failed) { phase_failed = 1; fprintf(stderr, "softmtl: no PHASE engine in this process: it could not start, and it is not tried again\n"); }
    return r;
}
static id phase_alloc(Class c, SEL s, struct _NSZone *z) NS_RETURNS_RETAINED { (void)s; (void)z; return phase_failed ? nil : class_createInstance(c, 0); }
__attribute__((constructor)) static void phase_once(void)
{
    Class c = passthrough() ? Nil : objc_getClass("PHASEEngine");
    unsigned n = 0; Method *m = c ? class_copyMethodList(c, &n) : NULL;
    for (unsigned i = 0; i < n && phase_ninits < 16; i++) {
        SEL s = method_getName(m[i]); const char *type = method_getTypeEncoding(m[i]);
        if (strncmp(sel_getName(s), "initWith", 8) || !type || type[0] != '@' || method_getNumberOfArguments(m[i]) > 5) continue;
        phase_inits[phase_ninits].s = s; phase_inits[phase_ninits].f = (phase_init_t)method_getImplementation(m[i]); phase_ninits++;
        method_setImplementation(m[i], (IMP)phase_init);
    }
    free(m);
    if (phase_ninits) class_addMethod(object_getClass(c), @selector(allocWithZone:), (IMP)phase_alloc, "@@:^{_NSZone=}");
}

/* INIX_SOFTMTL_SYM=ADDR,ADDR,...: print dladdr's image and nearest exported symbol for each address at load (as a crash report's
 * symbolication would), to name the frames of a dxrun backtrace (DXRUN_BT). */
__attribute__((constructor)) static void softmtl_sym(void)
{
    const char *v = getenv("INIX_SOFTMTL_SYM");
    if (!v) return;
    char *s = strdup(v), *save = NULL;
    for (char *t = strtok_r(s, ",", &save); t; t = strtok_r(NULL, ",", &save)) {
        Dl_info i; void *a = (void *)strtoull(t, NULL, 16);
        if (dladdr(a, &i)) fprintf(stderr, "softmtl: sym %s %s %s+0x%lx\n", t, i.dli_fname ? strrchr(i.dli_fname, '/') + 1 : "?", i.dli_sname ? i.dli_sname : "?",
                                   (unsigned long)((char *)a - (char *)i.dli_saddr));
        else fprintf(stderr, "softmtl: sym %s ?\n", t);
    }
    free(s);
}
