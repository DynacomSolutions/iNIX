// 14.INIX-807: iNIX SimFramebuffer stand-in, the host side CoreSimulator's SimFramebuffer.framework provides to backboardd (QuartzCore's
// CAWindowServer). Owner decision 2026-11-14: black-box stand-ins for CoreSimulator's host side are allowed, under 10.INIX-737's rules.
// Function names come from the symbol table of Apple's plug-in; behaviour from the calls observed here (INIX_SFB_LOG) and from Mac probes.
// Functions not implemented in this file are trampolines from gen.py that log their arguments and return 0.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <malloc/malloc.h>
#import <dlfcn.h>
#include <mach/mach_time.h>
#import <IOSurface/IOSurfaceRef.h>
#include <stdio.h>
#include <fcntl.h>
#include <pthread.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "frame.h"
#include "../iosurf/surface_sync.h"

// ---- logging ----
static FILE *lf;
void sfb_log(const char *fmt, ...) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        const char *path = getenv("INIX_SFB_LOG");
        lf = path ? fopen(path, "a") : NULL;
        if (!lf) lf = stderr;
        setvbuf(lf, NULL, _IOLBF, 0);
    });
    flockfile(lf);
    va_list a; va_start(a, fmt); fprintf(lf, "sfb[%d] ", getpid()); vfprintf(lf, fmt, a); va_end(a);
    funlockfile(lf);
}
// the block ABI is public (clang's Block-ABI-Apple.rst): flags bit 30 = has signature; the signature follows the descriptor's size fields
struct blk { void *isa; int flags; int reserved; void *invoke; struct { unsigned long reserved, size; void *rest[]; } *desc; };
extern void *_NSConcreteGlobalBlock[32], *_NSConcreteStackBlock[32], *_NSConcreteMallocBlock[32];
static int blockisa(void *isa) {
    // in the simulator the block classes of the dyld cache and of this image's binding can differ, so the isa is checked by name
    Dl_info di; const char *in = dladdr(isa, &di) && di.dli_sname ? di.dli_sname : "";
    return isa == _NSConcreteGlobalBlock || isa == _NSConcreteStackBlock || isa == _NSConcreteMallocBlock || strstr(in, "_NSConcrete") != NULL;
}
// mo-4zvmmv: a block literal that the caller passes without a copy is on the caller's stack (visionOS's wakeboardd does this)
static int onstack(unsigned long v) {
    return v >= (unsigned long)__builtin_frame_address(0) && v + sizeof(struct blk) <= (unsigned long)pthread_get_stackaddr_np(pthread_self());
}
// 14.INIX-867: 1 only when v is readable memory (this thread's stack, an image or a malloc block of 32 bytes or more) that starts as a block; never sends a message
static int isblock(unsigned long v) {
    if (v < 0x10000 || (v & 7)) return 0;
    Dl_info di;
    if (!onstack(v) && !dladdr((void *)v, &di) && !(malloc_zone_from_ptr((void *)v) && malloc_size((void *)v) >= 32)) return 0;
    return blockisa(((struct blk *)v)->isa);
}
static const char *blocksig(unsigned long v) {
    struct blk *b = (struct blk *)v;
    if (!blockisa(b->isa)) {
        static char why[96]; snprintf(why, sizeof why, "isa %p not a block class (global %p)", b->isa, (void *)_NSConcreteGlobalBlock); return why; }
    if (!(b->flags & (1 << 30))) { static char nf[64]; snprintf(nf, sizeof nf, "block flags 0x%x, no signature", b->flags); return nf; }
    int i = (b->flags & (1 << 25)) ? 2 : 0;  // copy/dispose helpers come first
    return (const char *)b->desc->rest[i];
}
static void desc(unsigned long v, char *out, size_t n) {
    out[0] = 0;
    if (v < 0x10000) { snprintf(out, n, "%lu", v); return; }
    Dl_info di; const char *bs;
    if (dladdr((void *)v, &di) && di.dli_fname) {
        bs = di.dli_sname && strstr(di.dli_sname, "block_literal") ? blocksig(v) : NULL;
        snprintf(out, n, "0x%lx<%s:%s%s%s>", v, strrchr(di.dli_fname, '/') ? strrchr(di.dli_fname, '/') + 1 : di.dli_fname, di.dli_sname ?: "?", bs ? " sig " : "", bs ?: ""); return;
    }
    if (malloc_zone_from_ptr((void *)v) && malloc_size((void *)v) >= 16) {
        if ((bs = blocksig(v))) { snprintf(out, n, "0x%lx<block sig %s>", v, bs); return; }
        Class c = object_getClass((__bridge id)(void *)v);
        NSString *d = @""; @try { d = [(__bridge id)(void *)v description]; if (d.length > 200) d = [d substringToIndex:200]; } @catch (id e) {}
        snprintf(out, n, "0x%lx{%s %s}", v, c ? class_getName(c) : "?", d.UTF8String ?: ""); return;
    }
    snprintf(out, n, "0x%lx", v);
}
extern const char *sfb_names[]; extern int sfb_count;
struct regs { unsigned long x[8]; double d[8]; unsigned long x8, lr, fp, lr2; };
void sfb_trace(struct regs *r, long i) {
    char b[6][500], lr[300];
    for (int k = 0; k < 6; k++) desc(r->x[k], b[k], sizeof b[k]);
    desc(r->lr, lr, sizeof lr);
    sfb_log("%s(%s, %s, %s, %s, %s, %s) d0=%g d1=%g from %s [not implemented]\n", sfb_names[i], b[0], b[1], b[2], b[3], b[4], b[5], r->d[0], r->d[1], lr);
    r->x[0] = r->x[1] = 0; r->d[0] = r->d[1] = 0;
}
#define TRACE(fmt, ...) do { char _lr[300]; desc((unsigned long)__builtin_return_address(0), _lr, sizeof _lr); sfb_log(fmt " from %s\n", ##__VA_ARGS__, _lr); } while (0)

// ---- CF types (the CFRuntime ABI of Apple's published CF sources, CFRuntime.h) ----
typedef struct { CFIndex version; const char *className; void (*init)(CFTypeRef); CFTypeRef (*copy)(CFAllocatorRef, CFTypeRef); void (*finalize)(CFTypeRef);
    Boolean (*equal)(CFTypeRef, CFTypeRef); CFHashCode (*hash)(CFTypeRef); CFStringRef (*fmt)(CFTypeRef, CFDictionaryRef); CFStringRef (*dbg)(CFTypeRef); } RTClass;
extern CFTypeID _CFRuntimeRegisterClass(const RTClass *);
extern CFTypeRef _CFRuntimeCreateInstance(CFAllocatorRef, CFTypeID, CFIndex, unsigned char *);
struct cfhdr { void *isa; uint64_t info; };
struct conn { struct cfhdr h; void *block; };
static CFTypeID conn_t, disp_t;
struct disp { struct cfhdr h; uint32_t id; };
static CFStringRef disp_dbg(CFTypeRef o) { return CFStringCreateWithFormat(NULL, NULL, CFSTR("<SFBDisplay %p id %u (iNIX)>"), o, ((struct disp *)o)->id); }
static RTClass disp_c = { 0, "SFBDisplay", NULL, NULL, NULL, NULL, NULL, NULL, disp_dbg };
static struct disp *the_display;
struct swch {
    struct cfhdr h;
    uint32_t id;
    double w, h2;
    unsigned long a1, a2;
    void *disp;
    IOSurfaceRef pending, front;
    unsigned long submitted, staged;
    uint64_t submit_ns, render_start_ns;
};
static CFTypeID swch_t;
static struct swch *sw_live; static unsigned long sw_made;   // 14.INIX-868: the swapchain made last, while it lives
static void swch_fin(CFTypeRef o) {
    const struct swch *s = o;
    if (s->pending) CFRelease(s->pending);
    if (s->front) CFRelease(s->front);
    if (s == sw_live) sw_live = NULL;
}
static CFStringRef swch_dbg(CFTypeRef o) { return CFStringCreateWithFormat(NULL, NULL, CFSTR("<SFBSwapchain %p (iNIX)>"), o); }
static RTClass swch_c = { 0, "SFBSwapchain", NULL, NULL, swch_fin, NULL, NULL, NULL, swch_dbg };
static CFStringRef conn_dbg(CFTypeRef o) { return CFStringCreateWithFormat(NULL, NULL, CFSTR("<SFBConnection %p (iNIX)>"), o); }
static RTClass conn_c = { 0, "SFBConnection", NULL, NULL, NULL, NULL, NULL, NULL, conn_dbg };
__attribute__((constructor)) static void reg(void) {
    conn_t = _CFRuntimeRegisterClass(&conn_c); disp_t = _CFRuntimeRegisterClass(&disp_c); swch_t = _CFRuntimeRegisterClass(&swch_c);
    the_display = (struct disp *)_CFRuntimeCreateInstance(NULL, disp_t, sizeof(struct disp) - sizeof(struct cfhdr), NULL); the_display->id = 1;
}
CFTypeID SFBDisplayGetTypeID(void) { return disp_t; }

CFTypeID SFBConnectionGetTypeID(void) { return conn_t; }
void *SFBConnectionCreate(unsigned long a0, void *block) {
    char d0[300], d1[500]; desc(a0, d0, sizeof d0); desc((unsigned long)block, d1, sizeof d1);
    struct conn *c = (struct conn *)_CFRuntimeCreateInstance(NULL, conn_t, sizeof(struct conn) - sizeof(struct cfhdr), NULL);
    c->block = block ? (__bridge_retained void *)[(__bridge id)block copy] : NULL;
    TRACE("SFBConnectionCreate(%s, %s) -> %p", d0, d1, c);
    return c;
}

// 2nd argument: a stack slot, CFErrorRef * by its use (left alone on success)
unsigned long SFBConnectionConnect(void *c, void *err) { TRACE("SFBConnectionConnect(%p, %p) -> 1", c, err); return 1; }
CFArrayRef SFBConnectionCopyDisplays(void *c) {
    CFArrayRef a = CFArrayCreate(NULL, (const void **)&the_display, 1, &kCFTypeArrayCallBacks);
    TRACE("SFBConnectionCopyDisplays(%p) -> %p (1 display)", c, a); return a;
}

// ---- the display (values: Apple's plug-in on the Mac, sfbprobe in xctest-oracle runs 43572001579 and later) ----
// The panel: INIX_SFB_DEVICE names one of the table below; else the SIMULATOR_MAINSCREEN_* values that sim-launch sets from the device
// type (coresim_catalogue.json); else the iPhone 17 Pro of the consumer entry.
struct panel { const char *name; double w, h; unsigned long dotpitch; uint32_t scale; };
static const struct panel panels[] = {
    { "iphone-17-pro", 1206, 2622, 460, 3 },    // iPhone 17 Pro (runs 43569942447, 43572001579)
    { "ipad-pro-12.9-4", 2048, 2732, 264, 2 },  // iPad Pro 12.9-inch (4th generation) (runs 43569942447, 43572476016)
};
static const struct panel *panel(void) {
    const char *d = getenv("INIX_SFB_DEVICE");
    for (unsigned i = 0; d && i < sizeof panels / sizeof *panels; i++) if (!strcmp(d, panels[i].name)) return &panels[i];
    static struct panel env; const char *w = getenv("SIMULATOR_MAINSCREEN_WIDTH"), *h = getenv("SIMULATOR_MAINSCREEN_HEIGHT"),
        *p = getenv("SIMULATOR_MAINSCREEN_PITCH"), *sc = getenv("SIMULATOR_MAINSCREEN_SCALE");
    if (w && h && p && sc && atof(w) > 0 && atof(h) > 0 && atof(p) > 0 && atof(sc) > 0) {
        env = (struct panel){ "env", atof(w), atof(h), (unsigned long)atof(p), (uint32_t)atof(sc) }; return &env;
    }
    return &panels[0];
}
typedef struct { double width, height; } sfbsize;
unsigned long SFBDisplayGetType(void *d) { TRACE("SFBDisplayGetType(%p) -> 0", d); return 0; }
unsigned long SFBDisplayGetID(void *d) { TRACE("SFBDisplayGetID(%p) -> 1", d); return 1; }
unsigned long SFBDisplayGetFlags(void *d) { TRACE("SFBDisplayGetFlags(%p) -> 1", d); return 1; }
unsigned long SFBDisplayGetPowerState(void *d) { TRACE("SFBDisplayGetPowerState(%p) -> 1", d); return 1; }
unsigned long SFBDisplayGetDotPitch(void *d) { TRACE("SFBDisplayGetDotPitch(%p) -> %lu", d, panel()->dotpitch); return panel()->dotpitch; }
sfbsize SFBDisplayGetDeviceSize(void *d) { TRACE("SFBDisplayGetDeviceSize(%p) -> %gx%g", d, panel()->w, panel()->h); return (sfbsize){ panel()->w, panel()->h }; }
unsigned long SFBDisplayGetModeCount(void *d) { TRACE("SFBDisplayGetModeCount(%p) -> 1", d); return 1; }
CFStringRef SFBDisplayGetDisplayUID(void *d) {
    static CFStringRef uid; if (!uid) uid = CFSTR("1E1A0807-0000-4000-8000-494E49580001");  // fixed: a "Get" result, not retained for the caller
    TRACE("SFBDisplayGetDisplayUID(%p) -> %s", d, CFStringGetCStringPtr(uid, kCFStringEncodingUTF8)); return uid;
}

CFStringRef SFBDisplayGetName(void *d) { TRACE("SFBDisplayGetName(%p) -> LCD", d); return CFSTR("LCD"); }
CFStringRef SFBDisplayGetDeviceName(void *d) { TRACE("SFBDisplayGetDeviceName(%p) -> primary", d); return CFSTR("primary"); }
// a mode as Apple's plug-in fills it (u32 words, run 43572476016): 1, width, height, scale, 1, 'BGRA', 2, refresh x100, 0x010101
static void fill_mode(uint32_t *m) {
    const struct panel *p = panel();
    uint32_t v[9] = { 1, (uint32_t)p->w, (uint32_t)p->h, p->scale, 1, 0x42475241, 2, 6000, 0x010101 };
    memcpy(m, v, sizeof v);
}
unsigned long SFBDisplayGetMode(void *d, unsigned long i, uint32_t *m) { if (m) fill_mode(m); TRACE("SFBDisplayGetMode(%p, %lu, %p) -> 1", d, i, m); return 1; }
unsigned long SFBDisplayGetCurrentMode(void *d, uint32_t *m) { if (m) fill_mode(m); TRACE("SFBDisplayGetCurrentMode(%p, %p) -> 1", d, m); return 1; }
unsigned long SFBDisplayGetPreferredMode(void *d, uint32_t *m) { if (m) fill_mode(m); TRACE("SFBDisplayGetPreferredMode(%p, %p) -> 1", d, m); return 1; }
unsigned long SFBDisplayGetCanvasSizeCount(void *d) { TRACE("SFBDisplayGetCanvasSizeCount(%p) -> 0", d); return 0; }
sfbsize SFBDisplayGetCurrentCanvasSize(void *d) { TRACE("SFBDisplayGetCurrentCanvasSize(%p)", d); return (sfbsize){ panel()->w, panel()->h }; }
unsigned long SFBDisplayGetMaxLayerCount(void *d) { TRACE("SFBDisplayGetMaxLayerCount(%p) -> 1", d); return 1; }
unsigned long SFBDisplayGetMaxSwapchainCount(void *d) { TRACE("SFBDisplayGetMaxSwapchainCount(%p) -> 1", d); return 1; }
unsigned long SFBDisplayGetSupportedPresentationModes(void *d) { TRACE("SFBDisplayGetSupportedPresentationModes(%p) -> 3", d); return 3; }
unsigned long SFBDisplayGetSupportedSurfaceFlags(void *d) { TRACE("SFBDisplayGetSupportedSurfaceFlags(%p) -> 0x38", d); return 0x38; }
CFStringRef SFBDisplayGetMaskPath(void *d) { TRACE("SFBDisplayGetMaskPath(%p) -> NULL (no DeviceKit mask on Linux)", d); return NULL; }

CFTypeID SFBSwapchainGetTypeID(void) { return swch_t; }
// (display, 2, 0, CFErrorRef *) with the framebuffer size in d0, d1 (QuartzCore CA::WindowServer::SimDisplay::map_surfaces, Linux trace)
// 14.INIX-868: on the Mac backboardd calls this once (run 44089834616). On Linux the display update of this stand-in makes CA's
// sim_hotplug_callback -> update_display_modes call it again. A "Create" result is retained for the caller, so the same object comes
// back with one more reference.
void *SFBDisplayCreateSwapchain(void *d, unsigned long a1, unsigned long a2, void *err, double w, double h) {
    if (sw_live && sw_live->disp == d && sw_live->w == w && sw_live->h2 == h && sw_live->a1 == a1 && sw_live->a2 == a2) {
        CFRetain(sw_live);
        TRACE("SFBDisplayCreateSwapchain(%p, %lu, %lu, %p, %gx%g) -> %p (the live swapchain, retained: one swapchain as on the Mac)", d, a1, a2, err, w, h, sw_live);
        return sw_live;
    }
    struct swch *s = (struct swch *)_CFRuntimeCreateInstance(NULL, swch_t, sizeof(struct swch) - sizeof(struct cfhdr), NULL);
    s->id = 1; s->w = w; s->h2 = h; s->a1 = a1; s->a2 = a2; s->disp = d;
    sw_live = s; sw_made++;
    TRACE("SFBDisplayCreateSwapchain(%p, %lu, %lu, %p, %gx%g) -> %p (swapchain #%lu)", d, a1, a2, err, w, h, s, sw_made); return s;
}
// ---- the swap protocol (R3 58a/58b: tap of SimFramebufferClient in the Mac's backboardd, oracle runs 44071759665 and 44089834616). Once per
// frame, from CA::WindowServer::Server::render_for_time: SwapBegin(swapchain, mach time, ptr) -> 1; SwapAddSurface(swapchain, IOSurface, 0, 0;
// d2 width, d3 height) -> 1; SwapSetCallback(swapchain, ctx, 0, block) -> a serial queue "com.apple.SimFramebuffer.2"; SwapSubmit(swapchain,
// ptr, ...) -> 1. Three 1206x2622 BGRA surfaces take turns. SwapSetCallback takes 4 arguments. ctx is a 32-byte heap block that QuartzCore
// allocates per frame ([0] frame number, [8] pointer to ctx+16, rest 0); it is not an Objective-C object and gets no message. The block is
// called once per submit, on com.apple.SimFramebuffer.2, as block(NULL, swapchain, t_begin, t_done, ctx); QuartzCore's block frees ctx, so
// without the call 32 bytes leak per frame. t_begin is the time of the SwapBegin of that frame, t_done is mach_absolute_time() at the call.
// INIX_SFB_FRAME_DIR snapshots the latest submitted surface at the next SwapBegin.
// The Mac trace shows black frames when copied at SwapSubmit. The delayed copy
// writes a last frame and samples 1, 10, 60 and 200 as SFBF files.
static unsigned long sw_submits;
static dispatch_queue_t sw_q;
static int sw_logn(unsigned long n) { return n <= 5 || n % 100 == 0; }

// 14.INIX-916: the frame count of the run. With INIX_SFB_FRAME_DIR set, every SwapSubmit rewrites one 64-byte line of sfbcount-<pid>.txt:
// "submits N first S last S" (CLOCK_MONOTONIC seconds, first and last submit), padded with spaces. The lane (sb865_frames.py) reads it after the
// run: backboardd is stopped by then, so no exit hook could write it. One pwrite, so a reader never sees a part of a line.
static void sw_count(unsigned long n) {
    static int fd = -2, tfd = -2; static double first;
    if (fd == -1) return;
    if (fd == -2) {
        const char *d = getenv("INIX_SFB_FRAME_DIR");
        if (!d || !*d) { fd = -1; return; }
        struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); first = ts.tv_sec + ts.tv_nsec / 1e9;
        char p[1024]; snprintf(p, sizeof p, "%s/sfbcount-%d.txt", d, getpid());
        fd = open(p, O_WRONLY | O_CREAT | O_TRUNC, 0644); if (fd < 0) { fd = -1; return; }
        snprintf(p, sizeof p, "%s/sfbtimes-%d.txt", d, getpid());
        tfd = open(p, O_WRONLY | O_CREAT | O_TRUNC | O_APPEND, 0644);
    }
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); double t = ts.tv_sec + ts.tv_nsec / 1e9;
    // The time of every submit, one "%.3f" line each, appended: the lane splits the count per window (boot, app launch).
    if (tfd >= 0) { char tl[32]; int tk = snprintf(tl, sizeof tl, "%.3f\n", t); write(tfd, tl, tk); }
    char l[65]; int k = snprintf(l, sizeof l, "submits %lu first %.3f last %.3f", n, first, t);
    while (k < 63) l[k++] = ' ';
    l[63] = '\n'; pwrite(fd, l, 64, 0);
}
static kern_return_t sw_lock_for_capture(IOSurfaceRef surface) {
    id<INIXSurfaceSync> sync = (__bridge id)surface;
    if ([sync respondsToSelector:@selector(inixLockForCapture)]) return [sync inixLockForCapture];
    return IOSurfaceLock(surface, kIOSurfaceLockReadOnly | kIOSurfaceLockAvoidSync, NULL);
}
#include "swap_capture.h"
void inix_sfb_drain_captures(void);
#include "capture_shutdown.h"

static dispatch_queue_t sw_capture_queue;
static dispatch_semaphore_t sw_capture_slots;

static void sw_init_capture(void) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        sw_capture_queue = dispatch_queue_create("dev.dynacom.inix.simfb.capture", DISPATCH_QUEUE_SERIAL);
        sw_capture_slots = dispatch_semaphore_create(2);
        const char *job = getenv("XPC_SERVICE_NAME");
        const char *dir = getenv("INIX_SFB_FRAME_DIR");
        if (job && !strcmp(job, "com.apple.backboardd") && dir && *dir && !sw_install_stop_handler())
            sfb_log("could not install capture shutdown handler\n");
    });
}

static void sw_reserve_capture(void) {
    sw_init_capture();
    // Bound the backlog without losing frames from the numbered screenshot ring.
    // If the writer falls behind, wait before locking the IOSurface.
    dispatch_semaphore_wait(sw_capture_slots, DISPATCH_TIME_FOREVER);
}

static void sw_release_capture(void) {
    dispatch_semaphore_signal(sw_capture_slots);
}

static void sw_queue_capture(struct sw_frame *frame, unsigned long number, uint64_t bucket, uint64_t queued) {
    pthread_mutex_lock(&sw_capture_admission);
    if (!sw_capture_stopping) {
        dispatch_async(sw_capture_queue, ^{
            sw_process_capture(frame, number, bucket, queued);
            sw_release_capture();
        });
        pthread_mutex_unlock(&sw_capture_admission);
        return;
    }
    pthread_mutex_unlock(&sw_capture_admission);
    sw_frame_release(frame);
    sw_release_capture();
}

// A caller that stops submitting can wait for its pending captures before reading the files.
void inix_sfb_drain_captures(void) {
    sw_init_capture();
    dispatch_sync(sw_capture_queue, ^{});
}

unsigned long SFBSwapchainSwapAddSurface(void *sc, IOSurfaceRef s, unsigned long a2, unsigned long a3, double d0, double d1, double w, double h) {
    struct swch *chain = sc;
    if (s) CFRetain(s);
    if (chain->pending) CFRelease(chain->pending);
    chain->pending = s;
    if (sw_logn(atomic_load_explicit(&sw_begins, memory_order_relaxed))) TRACE("SFBSwapchainSwapAddSurface (%p, surface id %u %zux%zu, %lu, %lu, %gx%g) -> 1", sc, s ? IOSurfaceGetID(s) : 0,
                                  s ? IOSurfaceGetWidth(s) : 0, s ? IOSurfaceGetHeight(s) : 0, a2, a3, w, h);
    return 1;
}
// 14.INIX-867: the completion callback of the frame, taken at SwapSubmit. ctx stays a raw pointer and gets no message.
typedef void (^sfb_done_t)(CFErrorRef, void *, uint64_t, uint64_t, void *);
static sfb_done_t sw_cb; static void *sw_cbctx, *sw_cbsc; static uint64_t sw_cbt; static unsigned long sw_dones; static dispatch_queue_t sw_cbq;
// mo-4zvmmv: argument 2 is the queue for the callback. QuartzCore gives none and gets the plug-in's own; visionOS's wakeboardd gives its own.
static dispatch_queue_t sw_queue_arg(unsigned long v) {
    Dl_info di;
    if (v < 0x10000 || (v & 7) || !(malloc_zone_from_ptr((void *)v) || dladdr((void *)v, &di))) return nil;
    id o = (__bridge id)(void *)v; Class c = object_getClass(o);
    return c && !strncmp(class_getName(c), "OS_dispatch_queue", 17) ? o : nil;
}
void *SFBSwapchainSwapSetCallback(void *sc, void *ctx, unsigned long a2, void *cb) {
    static dispatch_once_t once; static int sigseen, replaced;
    dispatch_once(&once, ^{ sw_q = dispatch_queue_create("com.apple.SimFramebuffer.2", DISPATCH_QUEUE_SERIAL); });
    dispatch_queue_t q = sw_queue_arg(a2) ?: sw_q;
    if (a2 && q == sw_q) sfb_log("SwapSetCallback: arg 2 is 0x%lx, not a queue\n", a2);
    unsigned long begins = atomic_load_explicit(&sw_begins, memory_order_relaxed);
    if (isblock((unsigned long)cb)) {
        if (!sigseen) { sigseen = 1; sfb_log("SwapSetCallback: block %p sig %s\n", cb, blocksig((unsigned long)cb)); }
        if (sw_cb && !replaced) { replaced = 1; sfb_log("SwapSetCallback: a callback was pending, replaced (logged once)\n"); }
        sw_cb = (__bridge sfb_done_t)cb;   // ARC copies the block
        sw_cbctx = ctx; sw_cbsc = sc; sw_cbt = atomic_load_explicit(&sw_tbegin, memory_order_relaxed); sw_cbq = q;
        if (sw_logn(begins)) TRACE("SFBSwapchainSwapSetCallback (%p, ctx %p, %lu, block %p) -> queue %p", sc, ctx, a2, cb, (__bridge void *)q);
    } else if (sw_logn(begins)) TRACE("SFBSwapchainSwapSetCallback (%p, ctx %p, %lu, %p not a block, nothing stored) -> queue %p", sc, ctx, a2, cb, (__bridge void *)q);
    return (__bridge void *)q;
}
unsigned long SFBSwapchainSwapSubmit(void *sc, void *p, unsigned long a2, unsigned long a3, unsigned long a4) {
    static int stamp = -1;
    if (stamp < 0) stamp = getenv("INIX_SFB_SUBMIT_STAMP") != NULL;
    struct swch *chain = sc;
    if (chain->render_start_ns) {
        sw_cadence_span(SB_RENDER, chain->render_start_ns, chain->render_start_ns, sw_clock_ns());
        chain->render_start_ns = 0;
    }
    if (stamp) chain->submit_ns = sw_clock_ns();
    if (chain->front) CFRelease(chain->front);
    chain->front = chain->pending;
    chain->pending = NULL;
    chain->submitted = ++sw_submits;
    sw_count(sw_submits);
    if (sw_logn(sw_submits)) TRACE("SFBSwapchainSwapSubmit #%lu (%p, %p, 0x%lx, 0x%lx, 0x%lx) -> 1", sw_submits, sc, p, a2, a3, a4);
    if (sw_cb) {
        sfb_done_t b = sw_cb; void *ctxl = sw_cbctx, *scl = sw_cbsc; uint64_t tb = sw_cbt; sw_cb = nil;
        unsigned long n = ++sw_dones; dispatch_queue_t q = sw_cbq;
        dispatch_async(q, ^{
            uint64_t td = mach_absolute_time();
            b(NULL, scl, tb, td, ctxl);
            if (sw_logn(n)) sfb_log("completion callback #%lu (NULL, %p, t_begin 0x%llx, t_done 0x%llx, ctx %p) on %s\n", n, scl, tb, td, ctxl, dispatch_queue_get_label(q));
        });
    }
    return 1;
}

// (connection, queue, block) from -[CAWindowServer _detectSimDisplays] (Linux trace). Kept; its signature is logged so that it can be called.
static dispatch_queue_t upd_q; static id upd_b;
void SFBConnectionSetDisplayUpdatedHandler(void *c, dispatch_queue_t q, id block) {
    upd_q = q; upd_b = [block copy];
    // called once, as for a display update: CA serves its clients (CADisplay in apps) only after the first one (iterations 12 to 15).
    // Flags: INIX_SFB_UPDATE_FLAGS, default 1 (provisional: the Mac's sfbprobe prints Apple's)
    if (upd_q && upd_b) {
        const char *e = getenv("INIX_SFB_UPDATE_FLAGS"); unsigned long f = e ? strtoul(e, NULL, 0) : 1; void (^b)(void *, unsigned long) = upd_b;
        dispatch_async(upd_q, ^{ TRACE("display updated handler (%p, 0x%lx)", the_display, f); b(the_display, f); });
    }
    TRACE("SFBConnectionSetDisplayUpdatedHandler(%p, %p, %p sig %s)", c, (__bridge void *)q, (__bridge void *)block, block ? blocksig((unsigned long)(__bridge void *)block) : "-");
}
// (connection, UID string) from CA::WindowServer::SimDisplay::update_display_modes after a display update (Linux trace); "Copy": retained
void *SFBConnectionCopyDisplayByUID(void *c, CFStringRef uid) {
    // CA passes the device name ("primary", iteration 16); the display UID is accepted as well
    int match = uid && CFGetTypeID(uid) == CFStringGetTypeID() && (CFEqual(uid, CFSTR("primary")) || CFEqual(uid, SFBDisplayGetDisplayUID(the_display)));
    TRACE("SFBConnectionCopyDisplayByUID(%p, %p \"%s\") -> %s", c, uid, uid && CFGetTypeID(uid) == CFStringGetTypeID() ? [(__bridge NSString *)uid UTF8String] : "?", match ? "the display" : "NULL");
    return match ? (void *)CFRetain(the_display) : NULL;
}
