// 14.INIX-866: the SimFramebuffer swap protocol, as QuartzCore drives it (R3 58a: tap of SimFramebufferClient in the Mac's backboardd, oracle run
// 44071759665). Loads the plug-in named by SIMULATOR_FRAMEBUFFER_FRAMEWORK, connects, creates the swapchain of display 0 as QuartzCore's map_surfaces
// does, then runs 12 frames over three BGRA IOSurfaces of the framebuffer size that take turns: SwapBegin(swapchain, time, ptr);
// SwapAddSurface(swapchain, surface, 0, 0; 0, 0, width, height); SwapSetCallback(swapchain, ctx, 0, block); SwapSubmit(swapchain, ptr, 0, 0, 0).
// 14.INIX-867 (R3 58b, oracle run 44089834616): ctx is a 32-byte heap block as QuartzCore makes it ([0] frame number, [8] pointer to ctx+16, rest 0;
// not an Objective-C object, run 59's stand-in sent it -copy and crashed backboardd in libobjc), block is void (^)(CFErrorRef, void *, uint64_t,
// uint64_t, void *). The plug-in calls it once per submit, on its queue "com.apple.SimFramebuffer.2", as block(NULL, swapchain, t_begin, t_done,
// ctx); t_begin is the time given to SwapBegin (mach_absolute_time() here), the block frees ctx. Frame k's surface is filled with one colour
// (B, G, R, A) = (20k, 255-20k, 7k, 255).
// The expected values come from the R3 58a/58b taps of the Mac's backboardd. A standalone swapprobe gets no swapchain from Apple's plug-in
// ("swapprobe: no swapchain", Mac oracle run 44803985178), so it checks the iNIX stand-in only. Prints:
//   swapprobe: swapchain WxH
//   swapprobe: second CreateSwapchain: the same swapchain | a new swapchain | NULL
// 14.INIX-868: a second SFBDisplayCreateSwapchain call with the same arguments. Only "the same swapchain" passes. This is the stand-in's own rule:
// the Mac's QuartzCore never makes a second call (backboardd calls it once), on Linux CA's sim_hotplug_callback does, after the display update.
//   swapprobe: 12 frames: begin B, add A, callback queue LABEL, submit S     (each value the same in every frame, else "varies")
//   swapprobe: 12 callbacks: error NULL, swapchain same, ctx in frame order, t_begin from SwapBegin, t_done not before t_begin, queue com.apple.SimFramebuffer.2
// (14.INIX-867; the 12 completion callbacks, waited for 10 s in total; when not all arrive or a property fails, instead
//   swapprobe: callbacks N of 12 in 10 s: error NULL E, swapchain same S, ctx in frame order C, t_begin from SwapBegin T, t_done not before t_begin D, queue Q
// with counts or yes/no, and the exit status is 1)
// (diagnostic lines for the CI log; the t_done tick count varies per run)
//   swapprobe: block sig SIGNATURE | none     (the type encoding of the completion block, from the public block ABI; none: no signature flag)
//   swapprobe: callback 1: error 0x0, swapchain same, frame 1, ctx frame 1's, t_begin from SwapBegin, t_done N ticks after t_begin, queue LABEL
// (the first completion callback alone; "other", "before t_begin" when a property differs, "error %p" for an error, or
//   swapprobe: callback 1: none in 10 s
// when no callback arrives; neither line changes the exit status)
//   swapprobe: own queue, stack block: N of 3 callbacks
// (mo-4zvmmv: visionOS's wakeboardd passes its own queue as argument 2, no ctx, and a block literal that is still on its stack. A callback counts when it
// runs on that queue with error NULL, the swapchain, the SwapBegin time and ctx NULL. Fewer than 3 is a failure.)
// With INIX_SFB_FRAME_DIR set (the stand-in's diagnostic dump, R3 run 62), one more SwapBegin, then the dumped frames, read back:
//   swapprobe: dump TAG: SFBF WxH bpr N format 0xF, colour of frame K | absent | wrong ...
// for TAG 1, 10 and last (last: the frame submitted last, frame 12). Exits 0 when the protocol line is as on the Mac (begin 1, add 1, queue
// com.apple.SimFramebuffer.2, submit 1) and, with INIX_SFB_FRAME_DIR, every dump holds its frame; else 1.
#import <Foundation/Foundation.h>
#import <IOSurface/IOSurfaceRef.h>
#import <dlfcn.h>
#include <errno.h>
#include <mach/mach_time.h>
#include <pthread.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

typedef struct { double w, h; } sfbsz;
static void *P;
static void *sym(const char *n) { void *f = dlsym(P, n); if (!f) { printf("swapprobe: %s missing\n", n); exit(1); } return f; }
static void colour(int k, uint8_t c[4]) { c[0] = (uint8_t)(20 * k); c[1] = (uint8_t)(255 - 20 * k); c[2] = (uint8_t)(7 * k); c[3] = 255; }

static void fill_rows(IOSurfaceRef surface, size_t first, size_t end, int frame) {
    uint8_t v[4]; colour(frame, v);
    uint8_t *base = IOSurfaceGetBaseAddress(surface);
    size_t bpr = IOSurfaceGetBytesPerRow(surface), width = IOSurfaceGetWidth(surface);
    for (size_t y = first; y < end; y++)
        for (size_t x = 0; x < width; x++) memcpy(base + y * bpr + 4 * x, v, 4);
}

// signature of block BLK from the public block ABI (Block-ABI-Apple): flags bit 30 = has signature; with bit 25 (copy/dispose) it is desc->rest[2], else rest[0]
struct bdesc { unsigned long reserved, size; void *rest[]; };
struct blk { void *isa; int flags, reserved; void *invoke; struct bdesc *desc; };
static const char *bsig(const void *blk) {
    const struct blk *b = blk;
    if (!(b->flags & (1 << 30))) return NULL;
    return (const char *)b->desc->rest[(b->flags & (1 << 25)) ? 2 : 0];
}

// TAG's dump: which frame's colour fills it (0: none), with its header
static void dump(const char *dir, const char *tag, int want, int *bad) {
    char p[1024]; snprintf(p, sizeof p, "%s/sfbframe-%d-%s.raw", dir, getpid(), tag);
    FILE *f = fopen(p, "rb");
    if (!f) { printf("swapprobe: dump %s: absent\n", tag); *bad = 1; return; }
    uint32_t h[5] = {0}; size_t got = fread(h, sizeof h, 1, f);
    size_t n = got ? (size_t)h[2] * h[3] : 0; uint8_t *b = n ? malloc(n) : NULL;
    size_t rd = b ? fread(b, 1, n, f) : 0; fclose(f);
    int k = 0;
    if (got && h[0] == 0x46424653 && rd == n && n >= 4)
        for (int c = 1; c <= 12 && !k; c++) {
            uint8_t v[4]; colour(c, v); int all = 1;
            for (uint32_t y = 0; y < h[2] && all; y++) for (uint32_t x = 0; x < h[1] && all; x++) all = !memcmp(b + (size_t)y * h[3] + 4 * x, v, 4);
            if (all) k = c;
        }
    if (k) printf("swapprobe: dump %s: SFBF %ux%u bpr %u format 0x%x, colour of frame %d\n", tag, h[1], h[2], h[3], h[4], k);
    else printf("swapprobe: dump %s: wrong (magic 0x%x %ux%u bpr %u, %zu of %zu bytes, no frame's colour)\n", tag, h[0], h[1], h[2], h[3], rd, n);
    if (k != want) *bad = 1;
    free(b);
}

int main(int argc, char **argv) {
    if (argc == 3 && strcmp(argv[1], "--abandon-surface") == 0) {
        IOSurfaceRef surface = IOSurfaceLookup((IOSurfaceID)strtoul(argv[2], NULL, 10));
        if (!surface || IOSurfaceLock(surface, 0, NULL) != KERN_SUCCESS) _exit(1);
        fill_rows(surface, 0, IOSurfaceGetHeight(surface) / 2, 3);
        _exit(0);
    }
    setvbuf(stdout, NULL, _IONBF, 0);
    const char *path = getenv("SIMULATOR_FRAMEBUFFER_FRAMEWORK");
    P = dlopen(path, RTLD_NOW);
    if (!P) { printf("swapprobe: plug-in %s: %s\n", path ? path : "-", dlerror()); return 1; }
    void *(*create)(void *, CFStringRef) = sym("SFBConnectionCreate");
    unsigned long (*connect)(void *, CFErrorRef *) = sym("SFBConnectionConnect");
    CFArrayRef (*copy)(void *) = sym("SFBConnectionCopyDisplays");
    sfbsz (*devsize)(void *) = sym("SFBDisplayGetDeviceSize");
    void *(*mk)(void *, unsigned long, unsigned long, CFErrorRef *, double, double) = sym("SFBDisplayCreateSwapchain");
    unsigned long (*begin)(void *, unsigned long, void *) = sym("SFBSwapchainSwapBegin");
    unsigned long (*add)(void *, IOSurfaceRef, unsigned long, unsigned long, double, double, double, double) = sym("SFBSwapchainSwapAddSurface");
    void *(*setcb)(void *, void *, unsigned long, void *) = sym("SFBSwapchainSwapSetCallback");
    unsigned long (*submit)(void *, void *, unsigned long, unsigned long, unsigned long) = sym("SFBSwapchainSwapSubmit");
    void *c = create(NULL, CFSTR("inix-swapprobe")); CFErrorRef e = NULL; connect(c, &e);
    CFArrayRef a = copy(c);
    if (!a || !CFArrayGetCount(a)) { printf("swapprobe: no display\n"); return 1; }
    void *d = (void *)CFArrayGetValueAtIndex(a, 0); sfbsz sz = devsize(d);
    void *sc = mk(d, 2, 0, &e, sz.w, sz.h);
    if (!sc) { printf("swapprobe: no swapchain\n"); return 1; }
    printf("swapprobe: swapchain %gx%g\n", sz.w, sz.h);
    int bad = 0;
    void *sc2 = mk(d, 2, 0, &e, sz.w, sz.h);
    if (sc2 == sc) { printf("swapprobe: second CreateSwapchain: the same swapchain\n"); CFRelease(sc2); }
    else { printf("swapprobe: second CreateSwapchain: %s\n", sc2 ? "a new swapchain" : "NULL"); bad = 1; }
    IOSurfaceRef s[3];
    for (int i = 0; i < 3; i++) {
        int w = (int)sz.w, h = (int)sz.h, bpe = 4, pf = 0x42475241, bpr = 4 * w;
        NSDictionary *p = @{ (id)kIOSurfaceWidth: @(w), (id)kIOSurfaceHeight: @(h), (id)kIOSurfaceBytesPerElement: @(bpe),
                             (id)kIOSurfaceBytesPerRow: @(bpr), (id)kIOSurfacePixelFormat: @(pf) };
        s[i] = IOSurfaceCreate((__bridge CFDictionaryRef)p);
        if (!s[i]) { printf("swapprobe: IOSurfaceCreate failed\n"); return 1; }
    }
    // 14.INIX-867: what the completion blocks record; they run one at a time on the plug-in's serial queue and the main thread reads after the semaphore
    enum { NF = 12 };
    static uint64_t tb[NF + 1]; static void *ctxs[NF + 1];
    static int cb_n, cb_err, cb_sc, cb_ord, cb_tb, cb_td, cb_q;
    static void *f_err; static int f_sc, f_tb, f_ctx, f_early; static uint64_t f_fr, f_dt; static char f_q[64];   // the first callback alone
    dispatch_semaphore_t sem = dispatch_semaphore_create(0);
    uint8_t token[64] = {0};
    long rb = -2, ra = -2, rs = -2; const char *rq = NULL; int vb = 0, va = 0, vs = 0, vq = 0;
    for (int k = 1; k <= 12; k++) {
        IOSurfaceRef cur = s[(k - 1) % 3];
        tb[k] = mach_absolute_time();
        long b = (long)begin(sc, (unsigned long)tb[k], token);
        if (IOSurfaceLock(cur, 0, NULL) != KERN_SUCCESS) return 1;
        fill_rows(cur, 0, IOSurfaceGetHeight(cur), k);
        IOSurfaceUnlock(cur, 0, NULL);
        long ad = (long)add(sc, cur, 0, 0, 0, 0, sz.w, sz.h);
        uint64_t *ctx = calloc(4, 8); ctx[0] = (uint64_t)k; ctx[1] = (uint64_t)(uintptr_t)(ctx + 2); ctxs[k] = ctx;
        void (^done)(CFErrorRef, void *, uint64_t, uint64_t, void *) = ^(CFErrorRef err, void *swc, uint64_t t_begin, uint64_t t_done, void *cx) {
            int i = cb_n++;   // the order the blocks run in
            uint64_t fr = cx ? ((uint64_t *)cx)[0] : 0;
            if (i == 0) {
                const char *ql = dispatch_queue_get_label(DISPATCH_CURRENT_QUEUE_LABEL);
                f_err = (void *)err; f_sc = swc == sc; f_tb = fr >= 1 && fr <= NF && t_begin == tb[fr]; f_ctx = cx == ctxs[1]; f_fr = fr;
                f_early = t_done < t_begin; f_dt = f_early ? 0 : t_done - t_begin;
                strncpy(f_q, ql ? ql : "", sizeof f_q - 1);
            }
            cb_err += err != NULL; cb_sc += swc == sc; cb_ord += fr == (uint64_t)(i + 1) && cx == ctxs[i + 1 <= NF ? i + 1 : 0];
            cb_tb += fr >= 1 && fr <= NF && t_begin == tb[fr]; cb_td += t_done >= t_begin;
            cb_q += strcmp(dispatch_queue_get_label(DISPATCH_CURRENT_QUEUE_LABEL), "com.apple.SimFramebuffer.2") == 0;
            free(cx);
            dispatch_semaphore_signal(sem);
        };
        if (k == 1) { const char *sg = bsig((__bridge const void *)done); printf("swapprobe: block sig %s\n", sg ? sg : "none"); }
        void *q = setcb(sc, ctx, 0, (__bridge void *)done);
        const char *lab = q ? dispatch_queue_get_label((__bridge dispatch_queue_t)q) : "(null)";
        long su = (long)submit(sc, token, 0, 0, 0);
        if (k == 1) { rb = b; ra = ad; rs = su; rq = lab; }
        vb |= b != rb; va |= ad != ra; vs |= su != rs; vq |= strcmp(lab, rq) != 0;
    }
    char pb[24], pa[24], ps[24];
    snprintf(pb, sizeof pb, "%ld", rb); snprintf(pa, sizeof pa, "%ld", ra); snprintf(ps, sizeof ps, "%ld", rs);
    printf("swapprobe: 12 frames: begin %s, add %s, callback queue %s, submit %s\n", vb ? "varies" : pb, va ? "varies" : pa, vq ? "varies" : rq,
           vs ? "varies" : ps);
    bad |= vb || va || vs || vq || rb != 1 || ra != 1 || rs != 1 || strcmp(rq, "com.apple.SimFramebuffer.2");
    dispatch_time_t dl = dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC); int got = 0;
    while (got < NF && dispatch_semaphore_wait(sem, dl) == 0) got++;
    if (got == NF && cb_n == NF && !cb_err && cb_sc == NF && cb_ord == NF && cb_tb == NF && cb_td == NF && cb_q == NF)
        printf("swapprobe: 12 callbacks: error NULL, swapchain same, ctx in frame order, t_begin from SwapBegin, t_done not before t_begin, queue com.apple.SimFramebuffer.2\n");
    else {
        printf("swapprobe: callbacks %d of 12 in 10 s: error NULL %d, swapchain same %d, ctx in frame order %d, t_begin from SwapBegin %d, t_done not before t_begin %d, queue %d\n",
               got, cb_n - cb_err, cb_sc, cb_ord, cb_tb, cb_td, cb_q);
        bad = 1;
    }
    if (got > 0) {
        char es[24]; if (f_err) snprintf(es, sizeof es, "%p", f_err); else snprintf(es, sizeof es, "0x0");
        char ds[64]; if (f_early) snprintf(ds, sizeof ds, "before t_begin"); else snprintf(ds, sizeof ds, "%llu ticks after t_begin", (unsigned long long)f_dt);
        printf("swapprobe: callback 1: error %s, swapchain %s, frame %llu, ctx %s, t_begin %s, t_done %s, queue %s\n", es, f_sc ? "same" : "other",
               (unsigned long long)f_fr, f_ctx ? "frame 1's" : "other", f_tb ? "from SwapBegin" : "other", ds, f_q);
    } else printf("swapprobe: callback 1: none in 10 s\n");
    dispatch_queue_t own = dispatch_queue_create("inix.swapprobe.own", DISPATCH_QUEUE_SERIAL);
    static int own_n;
    for (int k = 1; k <= 3; k++) {
        uint64_t t0 = mach_absolute_time();
        begin(sc, (unsigned long)t0, token);
        add(sc, s[(NF - 1) % 3], 0, 0, 0, 0, sz.w, sz.h);   // frame 12 again, for the dump below
        __unsafe_unretained void (^onstack)(CFErrorRef, void *, uint64_t, uint64_t, void *) = ^(CFErrorRef err, void *swc, uint64_t t_begin, uint64_t t_done, void *cx) {
            own_n += !err && swc == sc && t_begin == t0 && t_done >= t0 && !cx && !strcmp(dispatch_queue_get_label(DISPATCH_CURRENT_QUEUE_LABEL), "inix.swapprobe.own");
            dispatch_semaphore_signal(sem);
        };
        const char *mark = (__bridge void *)onstack, *top = pthread_get_stackaddr_np(pthread_self());
        if (mark >= top || mark < top - pthread_get_stacksize_np(pthread_self())) { printf("swapprobe: the block is not on the stack\n"); return 1; }
        setcb(sc, NULL, (unsigned long)(__bridge void *)own, (__bridge void *)onstack);
        submit(sc, token, 0, 0, 0);
        if (dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC))) break;
    }
    printf("swapprobe: own queue, stack block: %d of 3 callbacks\n", own_n);
    bad |= own_n != 3;
    const char *dir = getenv("INIX_SFB_FRAME_DIR");
    if (dir && *dir) {
        void (*drain)(void) = sym("inix_sfb_drain_captures");
        begin(sc, (unsigned long)mach_absolute_time(), token);   // the frame submitted last is written at the next SwapBegin
        drain();
        dump(dir, "1", 1, &bad); dump(dir, "10", 10, &bad); dump(dir, "last", 12, &bad);

        // Pause the writer between two groups of rows in a separate mapping.
        IOSurfaceRef writer = IOSurfaceLookup(IOSurfaceGetID(s[0]));
        if (!writer || IOSurfaceLock(writer, 0, NULL) != KERN_SUCCESS) {
            puts("swapprobe: delayed writer could not lock");
            return 1;
        }
        size_t rows = IOSurfaceGetHeight(writer);
        fill_rows(writer, 0, rows / 2, 2);
        add(sc, s[0], 0, 0, 0, 0, sz.w, sz.h);
        submit(sc, token, 0, 0, 0);
        begin(sc, (unsigned long)mach_absolute_time(), token);
        drain();
        dump(dir, "last", 12, &bad);

        fill_rows(writer, rows / 2, rows, 2);
        IOSurfaceUnlock(writer, 0, NULL);
        CFRelease(writer);
        begin(sc, (unsigned long)mach_absolute_time(), token);
        drain();
        dump(dir, "last", 2, &bad);
        if (!bad) puts("swapprobe: delayed writer passed");

        char id[16];
        snprintf(id, sizeof id, "%u", IOSurfaceGetID(s[0]));
        char *args[] = {argv[0], "--abandon-surface", id, NULL};
        pid_t child;
        if (posix_spawn(&child, argv[0], NULL, NULL, args, environ) != 0) {
            puts("swapprobe: could not spawn the writer");
            return 1;
        }
        siginfo_t info = {0};
        int observed;
        do {
            observed = waitid(P_PID, child, &info, WEXITED | WNOWAIT);
        } while (observed == -1 && errno == EINTR);
        if (observed || info.si_pid != child || info.si_code != CLD_EXITED || info.si_status != 0) {
            puts("swapprobe: writer failed before leaving partial pixels");
            return 1;
        }
        add(sc, s[0], 0, 0, 0, 0, sz.w, sz.h);
        submit(sc, token, 0, 0, 0);
        begin(sc, (unsigned long)mach_absolute_time(), token);
        drain();
        dump(dir, "last", 2, &bad);

        if (IOSurfaceLock(s[0], 0, NULL) != KERN_SUCCESS) {
            puts("swapprobe: next writer could not recover the surface");
            bad = 1;
        } else {
            fill_rows(s[0], 0, rows, 4);
            IOSurfaceUnlock(s[0], 0, NULL);
            begin(sc, (unsigned long)mach_absolute_time(), token);
            drain();
            dump(dir, "last", 4, &bad);
        }
        int status;
        pid_t waited;
        do {
            waited = waitpid(child, &status, 0);
        } while (waited == -1 && errno == EINTR);
        if (waited != child || !WIFEXITED(status) || WEXITSTATUS(status) != 0) {
            puts("swapprobe: could not reap the writer");
            return 1;
        }
        if (!bad) puts("swapprobe: dead writer recovery passed");
    }
    return bad;
}
