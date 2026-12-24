// 14.INIX-807: iNIX IOSurface stand-in for iOS-simulator processes under dxrun (owner approval 2026-11-14: black-box stand-ins for
// CoreSimulator's host side). In the simulator, IOSurface.framework is a client of the host service com.apple.IOSurface.Remote, which dxrun
// does not have, so IOSurfaceCreate returns NULL ("IOSurface not available") and QuartzCore's display set-up stops with a {0, 0} main screen.
// This dylib, inserted with DYLD_INSERT_LIBRARIES, interposes the public IOSurface C API (IOSurfaceRef.h) and keeps each surface in a file
// under INIX_IOSURFACE_DIR, mapped shared, so other processes find it by ID with IOSurfaceLookup. Behaviour follows the Mac's answers to
// fixtures/iosurf.c (10.INIX-663 oracle): bytes-per-row alignment 128, alloc size = bytes per row * height, the seed changes on a writing
// unlock, a lookup in the same process maps the memory again. Every other IOSurface function is logged (INIX_IOSURFACE_LOG) and forwarded.
#import <Foundation/Foundation.h>
#include <IOSurface/IOSurfaceRef.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdbool.h>
#include <sys/stat.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <mach/mach.h>
#include <IOKit/IOReturn.h>
#include <xpc/xpc.h>
#include "surface_completion.h"
#include "surface_sync.h"

// The SDK exports the bulk getter but omits its declaration.
extern kern_return_t IOSurfaceGetBulkAttachments(IOSurfaceRef surface, void *out, size_t *size);

// The simulator SDK also omits the XPC declarations.
extern xpc_object_t IOSurfaceCreateXPCObject(IOSurfaceRef surface) NS_RETURNS_RETAINED;
extern IOSurfaceRef _Nullable IOSurfaceLookupFromXPCObject(xpc_object_t object) CF_RETURNS_RETAINED;

#define HDR 16384                       // file layout: header page(s), then the pixel memory
#define MAGIC 0x494e5853u               // 'INXS'
#define INIX_MAX_PLANES 4
struct plane_hdr { uint32_t width, height, bpe, ew, eh; uint64_t bpr, offset, size; };
struct hdr {
    uint32_t magic, id, width, height, bpe, ew, eh, fmt;
    uint64_t bpr, alloc;
    _Atomic int32_t use;
    _Atomic uint32_t seed;
    uint32_t plane_count;
    struct plane_hdr planes[INIX_MAX_PLANES];
    inix_surface_lock_word pixel_lock;  // Both lock words are zero in older headers.
    inix_surface_lock_word metal_completion;
    // mo-4zvmmv: Mach ports to this surface that nobody has looked up yet, whether its creator has released it, whether the file has lost its name
    _Atomic int32_t ports;
    _Atomic uint32_t released, unnamed;
};

static const char *dir(void) {
    static char d[1024];
    if (!d[0]) {
        const char *e = getenv("INIX_IOSURFACE_DIR"), *s = getenv("SIMULATOR_SHARED_RESOURCES_DIRECTORY"), *t = getenv("TMPDIR");
        if (e && *e) snprintf(d, sizeof d, "%s", e);
        else if (s && *s) snprintf(d, sizeof d, "%s/tmp/inix-iosurface", s);
        else snprintf(d, sizeof d, "%s/inix-iosurface", t && *t ? t : ".");
        mkdir(d, 0777);
    }
    return d;
}

void inix_iosurf_log(const char *fmt, ...) {
    const char *p = getenv("INIX_IOSURFACE_LOG"); if (!p || !*p) return;
    char b[512]; int n = snprintf(b, sizeof b, "[%d] ", getpid());
    va_list ap; va_start(ap, fmt); n += vsnprintf(b + n, sizeof b - n, fmt, ap); va_end(ap);
    if (n > (int)sizeof b - 2) n = sizeof b - 2; b[n++] = '\n';
    int fd = open(p, O_WRONLY | O_APPEND | O_CREAT, 0644); if (fd >= 0) { write(fd, b, n); close(fd); }
}

// mo-4zvmmv: a Mach port holds its surface on a Mac, so a sender may release the surface before the receiver looks the port up. QuartzCore does, and
// backboardd's render server then read through the NULL of the lookup. The file keeps its name until the creator has released the surface and every port
// has been looked up; the process that finds both true removes it. A port that nobody looks up leaves the file, as a killed creator does.
static void drop_name(struct hdr *h) {
    if (!atomic_load(&h->released) || atomic_load(&h->ports) > 0 || atomic_exchange(&h->unnamed, 1)) return;
    char p[1100]; snprintf(p, sizeof p, "%s/%u", dir(), h->id); unlink(p);
}
static void port_taken(struct hdr *h) {
    int32_t n = atomic_load(&h->ports);
    while (n > 0 && !atomic_compare_exchange_weak(&h->ports, &n, n - 1)) { }   // a second look-up of one port takes nothing
    drop_name(h);
}

@interface INIXSurface : NSObject <INIXSurfaceSync> {
@public
    struct hdr *h;
    uint8_t *base;
    size_t maplen;
    int fd, creator;
    NSMutableDictionary *values;
    uint32_t plane_count;
    struct plane_hdr planes[INIX_MAX_PLANES];
}
@end

static const struct plane_hdr *plane_at(INIXSurface *s, NSUInteger i) {
    return i < (s->plane_count ? s->plane_count : 1) ? &s->planes[i] : NULL;
}
@implementation INIXSurface
- (unsigned long)_cfTypeID { return IOSurfaceGetTypeID(); }   // the framework's own type: CFGetTypeID(s) == IOSurfaceGetTypeID()
- (void)dealloc {
    if (h) {
        if (creator) { atomic_store(&h->released, 1); drop_name(h); }
        munmap(h, maplen);
        close(fd);
    }
}
- (NSString *)description { return [NSString stringWithFormat:@"<INIXSurface %u %ux%u '%.4s'>", h->id, h->width, h->height, (char *)&h->fmt]; }
// 14.INIX-813: public IOSurface ObjC interface (IOSurfaceObjC.h), used by SpringBoard's SBSceneSnapshotDataProvider when snapshotting an app on termination
- (NSInteger)allocationSize { return (NSInteger)h->alloc; }
- (NSInteger)width { return (NSInteger)h->width; }
- (NSInteger)height { return (NSInteger)h->height; }
- (void *)baseAddress { return base; }
- (OSType)pixelFormat { return h->fmt; }
- (NSInteger)bytesPerRow { return (NSInteger)h->bpr; }
- (NSInteger)bytesPerElement { return (NSInteger)h->bpe; }
- (NSInteger)elementWidth { return (NSInteger)h->ew; }
- (NSInteger)elementHeight { return (NSInteger)h->eh; }
- (uint32_t)surfaceID { return h->id; }
- (uint32_t)seed { return atomic_load(&h->seed); }
- (NSUInteger)planeCount { return plane_count; }
- (NSInteger)widthOfPlaneAtIndex:(NSUInteger)i {
    const struct plane_hdr *plane = plane_at(self, i);
    return plane ? (NSInteger)plane->width : 0;
}
- (NSInteger)heightOfPlaneAtIndex:(NSUInteger)i {
    const struct plane_hdr *plane = plane_at(self, i);
    return plane ? (NSInteger)plane->height : 0;
}
- (NSInteger)bytesPerRowOfPlaneAtIndex:(NSUInteger)i {
    const struct plane_hdr *plane = plane_at(self, i);
    return plane ? (NSInteger)plane->bpr : 0;
}
- (NSInteger)bytesPerElementOfPlaneAtIndex:(NSUInteger)i {
    const struct plane_hdr *plane = plane_at(self, i);
    return plane ? (NSInteger)plane->bpe : 0;
}
- (NSInteger)elementWidthOfPlaneAtIndex:(NSUInteger)i {
    const struct plane_hdr *plane = plane_at(self, i);
    return plane ? (NSInteger)plane->ew : 0;
}
- (NSInteger)elementHeightOfPlaneAtIndex:(NSUInteger)i {
    const struct plane_hdr *plane = plane_at(self, i);
    return plane ? (NSInteger)plane->eh : 0;
}
- (void *)baseAddressOfPlaneAtIndex:(NSUInteger)i {
    const struct plane_hdr *plane = plane_at(self, i);
    return plane ? base + plane->offset : NULL;
}
- (kern_return_t)lockWithOptions:(IOSurfaceLockOptions)o seed:(uint32_t *)seed {
    enum inix_surface_lock_result result =
        inix_surface_lock(&h->pixel_lock, o & kIOSurfaceLockReadOnly,
                          o & kIOSurfaceLockAvoidSync, base, h->alloc);
    if (result == INIX_SURFACE_INCOMPLETE) return KERN_FAILURE;
    if (result == INIX_SURFACE_BUSY) return KERN_OPERATION_TIMED_OUT;
    if (seed) *seed = atomic_load(&h->seed);
    return KERN_SUCCESS;
}
- (kern_return_t)unlockWithOptions:(IOSurfaceLockOptions)o seed:(uint32_t *)seed {
    uint32_t v = (o & kIOSurfaceLockReadOnly) ? atomic_load(&h->seed) : atomic_fetch_add(&h->seed, 1) + 1;
    if (seed) *seed = v;
    inix_surface_unlock(&h->pixel_lock);
    return KERN_SUCCESS;
}
- (BOOL)inixBeginMetalWrite {
    return inix_metal_write_begin(&h->metal_completion);
}
- (void)inixRebuildMetalSurface {
    inix_metal_write_rebuilt(&h->metal_completion);
}
- (void)inixEndMetalWrite:(BOOL)complete {
    inix_metal_write_end(&h->metal_completion, complete);
}
- (kern_return_t)inixLockForCapture {
    enum inix_surface_lock_result result =
        inix_surface_capture_lock(&h->pixel_lock, &h->metal_completion, INIX_METAL_WRITE_TIMEOUT_MS);
    if (result == INIX_SURFACE_INCOMPLETE) return KERN_FAILURE;
    if (result == INIX_SURFACE_BUSY) return KERN_OPERATION_TIMED_OUT;
    return KERN_SUCCESS;
}
- (void)setAttachment:(id)anObject forKey:(NSString *)key { if (key && anObject) values[key] = anObject; }
- (id)attachmentForKey:(NSString *)key { return key ? values[key] : nil; }
- (void)removeAttachmentForKey:(NSString *)key { if (key) [values removeObjectForKey:key]; }
- (void)setAllAttachments:(NSDictionary *)dict { if (dict) [values addEntriesFromDictionary:dict]; }
- (NSDictionary *)allAttachments { return [values copy]; }
- (void)removeAllAttachments { [values removeAllObjects]; }
- (BOOL)isInUse { return atomic_load(&h->use) > 0; }
- (void)incrementUseCount { atomic_fetch_add(&h->use, 1); }
- (void)decrementUseCount { atomic_fetch_sub(&h->use, 1); }
- (int32_t)localUseCount { return atomic_load(&h->use); }
- (BOOL)allowsPixelSizeCasting { return YES; }
- (kern_return_t)setPurgeable:(IOSurfacePurgeabilityState)newState oldState:(IOSurfacePurgeabilityState *)oldState {
    (void)newState; if (oldState) *oldState = kIOSurfacePurgeableNonVolatile; return KERN_SUCCESS;
}
@end
#define S(x) ((__bridge INIXSurface *)(x))

static size_t mapping_length(uint64_t alloc) {
    // The aligned length must fit both size_t and the signed file size.
    if (alloc > INT64_MAX - HDR - (HDR - 1)) return 0;
    return HDR + (((size_t)alloc + (HDR - 1)) & ~(size_t)(HDR - 1));
}

// Takes ownership of fd on success. The caller closes it on failure.
static INIXSurface *map_fd(int fd, uint32_t sid, int creator) {
    struct stat st;
    struct hdr hh;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) ||
        pread(fd, &hh, sizeof hh, 0) != sizeof hh || hh.magic != MAGIC || hh.id != sid ||
        !hh.ew || !hh.eh || hh.plane_count > INIX_MAX_PLANES) return nil;
    size_t len = mapping_length(hh.alloc);
    if (!len || st.st_size < (off_t)len) return nil;
    for (uint32_t i = 0; i < hh.plane_count; i++) {
        const struct plane_hdr *plane = &hh.planes[i];
        if (!plane->ew || !plane->eh || plane->offset > hh.alloc ||
            plane->size > hh.alloc - plane->offset) return nil;
    }
    void *m = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (m == MAP_FAILED) return nil;
    INIXSurface *s = [INIXSurface new]; s->h = m; s->base = (uint8_t *)m + HDR; s->maplen = len;
    s->fd = fd; s->creator = creator;
    // Keep the validated layout local. Plane zero also represents a non-planar surface.
    s->plane_count = hh.plane_count;
    memcpy(s->planes, hh.planes, sizeof s->planes);
    if (!s->plane_count) {
        s->planes[0] = (struct plane_hdr){ .width = hh.width, .height = hh.height, .bpe = hh.bpe,
                                           .ew = hh.ew, .eh = hh.eh, .bpr = hh.bpr,
                                           .offset = 0, .size = hh.alloc };
    }
    s->values = [NSMutableDictionary new];
    return s;
}

static INIXSurface *map_id(uint32_t id) {
    char p[1100]; snprintf(p, sizeof p, "%s/%u", dir(), id);
    int fd = open(p, O_RDWR | O_CLOEXEC);
    if (fd < 0) return nil;
    INIXSurface *s = map_fd(fd, id, 0);
    if (!s) close(fd);
    return s;
}

static size_t num(CFDictionaryRef d, CFStringRef k, size_t dflt) {
    CFNumberRef n = d ? CFDictionaryGetValue(d, k) : NULL; long long v;
    return n && CFGetTypeID(n) == CFNumberGetTypeID() && CFNumberGetValue(n, kCFNumberLongLongType, &v) ? (size_t)v : dflt;
}
static size_t align128(size_t v) { return (v + 127) & ~(size_t)127; }

static bool layout(CFDictionaryRef props, CFStringRef row_key, size_t w, size_t h,
                   size_t bpe, size_t ew, size_t eh, size_t *bpr, size_t *size) {
    if (!ew || !eh || w > UINT32_MAX || h > UINT32_MAX || bpe > UINT32_MAX ||
        ew > UINT32_MAX || eh > UINT32_MAX) return false;
    size_t columns = (w + ew - 1) / ew, rows = (h + eh - 1) / eh;
    size_t row = num(props, row_key, columns * bpe);
    if (row > SIZE_MAX - 127) return false;
    *bpr = align128(row);
    return !__builtin_mul_overflow(*bpr, rows, size);
}

static IOSurfaceRef my_Create(CFDictionaryRef props) {
    size_t w = num(props, kIOSurfaceWidth, 0), h = num(props, kIOSurfaceHeight, 0), bpe = num(props, kIOSurfaceBytesPerElement, 0);
    size_t ew = num(props, kIOSurfaceElementWidth, 1), eh = num(props, kIOSurfaceElementHeight, 1);
    uint32_t fmt = (uint32_t)num(props, kIOSurfacePixelFormat, 0);
    if (!bpe) bpe = fmt == 'L008' ? 1 : 4;
    size_t bpr, min_alloc;
    if (!layout(props, kIOSurfaceBytesPerRow, w, h, bpe, ew, eh, &bpr, &min_alloc)) return NULL;
    size_t alloc = num(props, kIOSurfaceAllocSize, 0);
    if (alloc < min_alloc) alloc = min_alloc;
    uint32_t plane_count = 0;
    struct plane_hdr planes[INIX_MAX_PLANES];
    memset(planes, 0, sizeof planes);
    CFArrayRef pi = props ? CFDictionaryGetValue(props, kIOSurfacePlaneInfo) : NULL;
    if (pi && CFGetTypeID(pi) == CFArrayGetTypeID()) {
        CFIndex npi = CFArrayGetCount(pi);
        if (npi > INIX_MAX_PLANES) npi = INIX_MAX_PLANES;
        size_t cursor = 0;
        for (CFIndex i = 0; i < npi; i++) {
            CFDictionaryRef pd = CFArrayGetValueAtIndex(pi, i);
            if (!pd || CFGetTypeID(pd) != CFDictionaryGetTypeID()) continue;
            size_t pw = num(pd, kIOSurfacePlaneWidth, 0), ph = num(pd, kIOSurfacePlaneHeight, 0);
            size_t pbpe = num(pd, kIOSurfacePlaneBytesPerElement, 1);
            size_t pew = num(pd, kIOSurfacePlaneElementWidth, 1), peh = num(pd, kIOSurfacePlaneElementHeight, 1);
            size_t pbpr, min_size;
            if (!layout(pd, kIOSurfacePlaneBytesPerRow, pw, ph, pbpe, pew, peh, &pbpr, &min_size)) return NULL;
            size_t psz = num(pd, kIOSurfacePlaneSize, min_size);
            if (psz < min_size) psz = min_size;
            size_t poff = num(pd, kIOSurfacePlaneOffset, cursor), end;
            if (__builtin_add_overflow(poff, psz, &end) || !mapping_length(end)) return NULL;
            planes[plane_count++] = (struct plane_hdr){ (uint32_t)pw, (uint32_t)ph, (uint32_t)pbpe, (uint32_t)pew, (uint32_t)peh, pbpr, poff, psz };
            if (alloc < end) alloc = end;
            cursor = align128(end);
        }
        if (plane_count > 0 && (!w || !h)) { w = planes[0].width; h = planes[0].height; bpe = planes[0].bpe; bpr = planes[0].bpr; }
    }
    if (!w || !h) { inix_iosurf_log("IOSurfaceCreate %zux%zu: refused", w, h); return NULL; }
    size_t len = mapping_length(alloc);
    if (!len) return NULL;
    static _Atomic uint32_t n; uint32_t sid = 0; int fd = -1; char p[1100];
    for (int i = 0; i < 4096 && fd < 0; i++) {
        sid = ((uint32_t)getpid() * 4099u + atomic_fetch_add(&n, 1) + 1) & 0x7fffffff; if (!sid) continue;
        snprintf(p, sizeof p, "%s/%u", dir(), sid); fd = open(p, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0666);
    }
    if (fd < 0) { inix_iosurf_log("IOSurfaceCreate: no file in %s", dir()); return NULL; }
    struct hdr hh = { MAGIC, sid, (uint32_t)w, (uint32_t)h, (uint32_t)bpe, (uint32_t)ew, (uint32_t)eh, fmt, bpr, alloc };
    hh.seed = 1;
    hh.plane_count = plane_count;
    memcpy(hh.planes, planes, sizeof planes);
    if (ftruncate(fd, (off_t)len) || pwrite(fd, &hh, sizeof hh, 0) != sizeof hh) { close(fd); unlink(p); return NULL; }
    INIXSurface *s = map_fd(fd, sid, 1);
    if (!s) { close(fd); unlink(p); return NULL; }
    if (props) {
        CFStringRef nm = CFDictionaryGetValue(props, kIOSurfaceName); if (nm) s->values[(__bridge NSString *)kIOSurfaceName] = (__bridge id)nm;
    }
    inix_iosurf_log("IOSurfaceCreate %zux%zu fmt 0x%08x bpe %zu bpr %zu alloc %zu -> id %u", w, h, fmt, bpe, bpr, alloc, sid);
    return (__bridge_retained IOSurfaceRef)s;
}
static IOSurfaceRef my_Lookup(IOSurfaceID id) { INIXSurface *s = map_id(id); return s ? (__bridge_retained IOSurfaceRef)s : NULL; }

/* 14.INIX-809 (R3 runs 34, 35, 38): QuartzCore sends a surface to another process with IOSurfaceCreateMachPort and the receiver (backboardd's
 * render server) opens it with IOSurfaceLookupFromMachPort. Apple's pair goes to the host service this stand-in replaces, so the lookup gave
 * NULL and backboardd's CA::Render::Surface read through it (fault address 0x8). Here the port is a send right to a one-page memory entry that
 * holds the surface ID (PMAGIC, id); the receiver maps it, reads the ID and maps the surface file as IOSurfaceLookup does. As with Apple's
 * function, the caller owns the returned send right, and a port that is not such an entry gives NULL. */
#define PMAGIC 0x494e5850u              // 'INXP'
/* 14.INIX-809 (R3 58n, run 64): the entry is a snapshot of the page (MAP_MEM_VM_COPY), not a plain share. With DXRUN_TASKTOKENS=1, dxrun
 * keeps a plain-share entry as an address in this process and the receiver asks for those pages, but the page is freed below, so the
 * receiver's vm_map gave KERN_INVALID_ADDRESS (run 63: backboardd fault at 0x8). A snapshot goes through machbroker. The page never changes,
 * so a copy is correct. Workaround: remove when 10.INIX-860 lands (a plain entry keeps its memory alive in task-token mode, as on xnu). */
#ifndef MAP_MEM_VM_COPY
#define MAP_MEM_VM_COPY 0x200000
#endif
static mach_port_t my_CreateMachPort(IOSurfaceRef s) {
    if (!s) return MACH_PORT_NULL;
    vm_address_t a = 0; vm_size_t sz = 16384; mach_port_t port = MACH_PORT_NULL;
    if (vm_allocate(mach_task_self(), &a, sz, VM_FLAGS_ANYWHERE) != KERN_SUCCESS) return MACH_PORT_NULL;
    ((uint32_t *)(uintptr_t)a)[0] = PMAGIC; ((uint32_t *)(uintptr_t)a)[1] = S(s)->h->id;
    atomic_fetch_add(&S(s)->h->ports, 1);
    memory_object_size_t esz = sz;
    kern_return_t kr = mach_make_memory_entry_64(mach_task_self(), &esz, (memory_object_offset_t)a, VM_PROT_READ | VM_PROT_WRITE | MAP_MEM_VM_COPY, &port, MACH_PORT_NULL);
    vm_deallocate(mach_task_self(), a, sz);
    if (kr != KERN_SUCCESS) { port_taken(S(s)->h); inix_iosurf_log("IOSurfaceCreateMachPort id %u: memory entry failed (%d)", S(s)->h->id, kr); return MACH_PORT_NULL; }
    inix_iosurf_log("IOSurfaceCreateMachPort id %u -> port 0x%x", S(s)->h->id, port);
    return port;
}
static IOSurfaceRef my_LookupFromMachPort(mach_port_t port) {
    if (!MACH_PORT_VALID(port)) return NULL;
    vm_address_t a = 0; vm_size_t sz = 16384;
    kern_return_t kr = vm_map(mach_task_self(), &a, sz, 0, VM_FLAGS_ANYWHERE, port, 0, FALSE, VM_PROT_READ, VM_PROT_READ, VM_INHERIT_NONE);
    if (kr != KERN_SUCCESS) { inix_iosurf_log("IOSurfaceLookupFromMachPort 0x%x: not a surface port (%d)", port, kr); return NULL; }
    uint32_t m = ((uint32_t *)(uintptr_t)a)[0], id = ((uint32_t *)(uintptr_t)a)[1];
    vm_deallocate(mach_task_self(), a, sz);
    if (m != PMAGIC) { inix_iosurf_log("IOSurfaceLookupFromMachPort 0x%x: not a surface port", port); return NULL; }
    errno = 0;
    INIXSurface *s = map_id(id); int e = errno;
    if (s) port_taken(s->h);
    inix_iosurf_log("IOSurfaceLookupFromMachPort 0x%x -> id %u%s%s", port, id, s ? "" : ": no such surface: ", s ? "" : strerror(e));
    return s ? (__bridge_retained IOSurfaceRef)s : NULL;
}
/* The XPC file descriptor keeps the backing file alive after the creator unlinks its name. */
static xpc_object_t my_CreateXPCObject(IOSurfaceRef s) NS_RETURNS_RETAINED {
    if (!s) return NULL;
    xpc_object_t d = xpc_dictionary_create(NULL, NULL, 0);
    if (!d) return NULL;
    xpc_dictionary_set_uint64(d, "inix_iosurf_magic", PMAGIC);
    xpc_dictionary_set_uint64(d, "inix_iosurf_id", S(s)->h->id);
    xpc_dictionary_set_fd(d, "inix_iosurf_fd", S(s)->fd);
    if (!xpc_dictionary_get_value(d, "inix_iosurf_fd")) return NULL;
    inix_iosurf_log("IOSurfaceCreateXPCObject id %u", S(s)->h->id);
    return d;
}
static IOSurfaceRef _Nullable my_LookupFromXPCObject(xpc_object_t x) CF_RETURNS_RETAINED {
    if (!x || xpc_get_type(x) != XPC_TYPE_DICTIONARY) return NULL;
    if (xpc_dictionary_get_uint64(x, "inix_iosurf_magic") != PMAGIC) return NULL;
    uint64_t sid = xpc_dictionary_get_uint64(x, "inix_iosurf_id");
    if (!sid || sid > UINT32_MAX) return NULL;
    uint32_t id = (uint32_t)sid;
    INIXSurface *s;
    if (xpc_dictionary_get_value(x, "inix_iosurf_fd")) {
        int fd = xpc_dictionary_dup_fd(x, "inix_iosurf_fd");
        if (fd < 0) return NULL;
        s = map_fd(fd, id, 0);
        if (!s) close(fd);
    } else {
        s = map_id(id);
    }
    inix_iosurf_log("IOSurfaceLookupFromXPCObject -> id %u%s", id, s ? "" : " (no such surface)");
    return s ? (__bridge_retained IOSurfaceRef)s : NULL;
}
// mo-4zvmmv: Apple's functions take a NULL surface: the getters give 0, a lock gives kIOReturnBadArgument, the rest does nothing (asked in the watchOS and
// visionOS runtimes). QuartzCore and RealityKit ask for the size or the pixel format of a surface that they could not get, so a fault here ends backboardd.
static IOSurfaceID my_GetID(IOSurfaceRef s) { return s ? S(s)->h->id : 0; }
static size_t my_GetWidth(IOSurfaceRef s) { return s ? S(s)->h->width : 0; }
static size_t my_GetHeight(IOSurfaceRef s) { return s ? S(s)->h->height : 0; }
static size_t my_GetBytesPerElement(IOSurfaceRef s) { return s ? S(s)->h->bpe : 0; }
static size_t my_GetBytesPerRow(IOSurfaceRef s) { return s ? S(s)->h->bpr : 0; }
static size_t my_GetElementWidth(IOSurfaceRef s) { return s ? S(s)->h->ew : 0; }
static size_t my_GetElementHeight(IOSurfaceRef s) { return s ? S(s)->h->eh : 0; }
static size_t my_GetAllocSize(IOSurfaceRef s) { return s ? S(s)->h->alloc : 0; }
static OSType my_GetPixelFormat(IOSurfaceRef s) { return s ? S(s)->h->fmt : 0; }
static void *my_GetBaseAddress(IOSurfaceRef s) { return s ? S(s)->base : NULL; }
static size_t my_GetPlaneCount(IOSurfaceRef s) { return [S(s) planeCount]; }
static void *my_GetBaseAddressOfPlane(IOSurfaceRef s, size_t i) { return [S(s) baseAddressOfPlaneAtIndex:i]; }
static size_t my_GetWidthOfPlane(IOSurfaceRef s, size_t i) { return (size_t)[S(s) widthOfPlaneAtIndex:i]; }
static size_t my_GetHeightOfPlane(IOSurfaceRef s, size_t i) { return (size_t)[S(s) heightOfPlaneAtIndex:i]; }
static size_t my_GetBytesPerRowOfPlane(IOSurfaceRef s, size_t i) { return (size_t)[S(s) bytesPerRowOfPlaneAtIndex:i]; }
static size_t my_GetBytesPerElementOfPlane(IOSurfaceRef s, size_t i) { return (size_t)[S(s) bytesPerElementOfPlaneAtIndex:i]; }
static size_t my_GetElementWidthOfPlane(IOSurfaceRef s, size_t i) { return (size_t)[S(s) elementWidthOfPlaneAtIndex:i]; }
static size_t my_GetElementHeightOfPlane(IOSurfaceRef s, size_t i) { return (size_t)[S(s) elementHeightOfPlaneAtIndex:i]; }
static uint32_t my_GetSeed(IOSurfaceRef s) { return s ? atomic_load(&S(s)->h->seed) : 0; }
static kern_return_t my_Lock(IOSurfaceRef s, IOSurfaceLockOptions o, uint32_t *seed) {
    return s ? [S(s) lockWithOptions:o seed:seed] : kIOReturnBadArgument;
}
static kern_return_t my_Unlock(IOSurfaceRef s, IOSurfaceLockOptions o, uint32_t *seed) {
    return s ? [S(s) unlockWithOptions:o seed:seed] : kIOReturnBadArgument;
}
static int32_t my_GetUseCount(IOSurfaceRef s) { return s ? atomic_load(&S(s)->h->use) : 0; }
static void my_IncrementUseCount(IOSurfaceRef s) { if (s) atomic_fetch_add(&S(s)->h->use, 1); }
static void my_DecrementUseCount(IOSurfaceRef s) { if (s) atomic_fetch_sub(&S(s)->h->use, 1); }
static Boolean my_IsInUse(IOSurfaceRef s) { return s && atomic_load(&S(s)->h->use) > 0; }
static void my_SetValue(IOSurfaceRef s, CFStringRef k, CFTypeRef v) { if (s && k && v) S(s)->values[(__bridge NSString *)k] = (__bridge id)v; }
static CFTypeRef my_CopyValue(IOSurfaceRef s, CFStringRef k) { id v = s && k ? S(s)->values[(__bridge NSString *)k] : nil; return v ? CFBridgingRetain(v) : NULL; }
static void my_RemoveValue(IOSurfaceRef s, CFStringRef k) { if (s && k) [S(s)->values removeObjectForKey:(__bridge NSString *)k]; }
static void my_SetValues(IOSurfaceRef s, CFDictionaryRef d) { if (s && d) [S(s)->values addEntriesFromDictionary:(__bridge NSDictionary *)d]; }
static CFDictionaryRef my_CopyAllValues(IOSurfaceRef s) { return s ? CFBridgingRetain([S(s)->values copy]) : NULL; }
static void my_RemoveAllValues(IOSurfaceRef s) { if (s) [S(s)->values removeAllObjects]; }
static kern_return_t my_GetBulkAttachments(IOSurfaceRef surface, void *out, size_t *size) {
    if (![(__bridge id)surface isKindOfClass:[INIXSurface class]])
        return IOSurfaceGetBulkAttachments(surface, out, size);

    // File-backed surfaces have no native bulk slots. The empty metadata is
    // separate from the pixel mapping and has the size of the native block.
    static const uint8_t empty[132];
    if (!out || !size) return kIOReturnBadArgument;
    if (*size > sizeof empty) return kIOReturnError;
    memcpy(out, empty, *size);
    return KERN_SUCCESS;
}
static size_t my_GetPropertyAlignment(CFStringRef k) { return k && CFEqual(k, kIOSurfaceBytesPerRow) ? 128 : 1; }
// the Mac's answers (10.INIX-663 oracle): bytes per row 32767, width 16384; height as width
static size_t my_GetPropertyMaximum(CFStringRef k) {
    return !k ? 0 : CFEqual(k, kIOSurfaceBytesPerRow) ? 32767 : CFEqual(k, kIOSurfaceWidth) || CFEqual(k, kIOSurfaceHeight) ? 16384 : 0;
}
static size_t my_AlignProperty(CFStringRef k, size_t v) { size_t a = my_GetPropertyAlignment(k); return (v + a - 1) / a * a; }

#define I(f) { (const void *)my_##f, (const void *)IOSurface##f },
__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *r, *o; } interposers[] = {
    I(Create) I(Lookup) I(CreateMachPort) I(LookupFromMachPort) I(CreateXPCObject) I(LookupFromXPCObject)
    I(GetID) I(GetWidth) I(GetHeight) I(GetBytesPerElement) I(GetBytesPerRow) I(GetElementWidth) I(GetElementHeight)
    I(GetAllocSize) I(GetPixelFormat) I(GetBaseAddress) I(GetPlaneCount) I(GetBaseAddressOfPlane) I(GetWidthOfPlane) I(GetHeightOfPlane)
    I(GetBytesPerRowOfPlane) I(GetBytesPerElementOfPlane) I(GetElementWidthOfPlane) I(GetElementHeightOfPlane) I(GetSeed) I(Lock) I(Unlock) I(GetUseCount) I(IncrementUseCount)
    I(DecrementUseCount) I(IsInUse) I(SetValue) I(CopyValue) I(RemoveValue) I(SetValues) I(CopyAllValues) I(RemoveAllValues)
    I(GetBulkAttachments) I(GetPropertyAlignment) I(GetPropertyMaximum) I(AlignProperty)
};

// the generated trampolines (gen.py) call this once per call of a function iosurf.m does not cover
extern const char *inix_iosurf_names[]; extern const int inix_iosurf_count;
void inix_iosurf_seen(long i) {
    static _Atomic unsigned char seen[512];
    if (i >= 0 && i < inix_iosurf_count && i < 512 && !atomic_exchange(&seen[i], 1)) inix_iosurf_log("forwarded %s (not covered)", inix_iosurf_names[i]);
}
