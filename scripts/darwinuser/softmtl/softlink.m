/* 10.INIX-692: a display link for a process with no display, part of softmtl.dylib.
 *
 * RealityKit's engine (CoreRE) steps its frames, and with them the asset load queue, from a CVDisplayLink. Under dxrun there is no
 * WindowServer, so CVDisplayLinkCreateWithActiveCGDisplays fails (observed: -6661) and nothing ever steps the engine: Entity(contentsOf:)
 * then waits for ever in re::AssetManager::waitForLoadQueueToComplete (the frame names come from dladdr at run time).
 *
 * This file interposes the public CVDisplayLink calls (CoreVideo/CVDisplayLink.h). The real call is tried first; only when it fails is a
 * software link made: a thread that calls the output callback or handler every 1/60 s with host-time stamps, as a 60 Hz display would.
 * Every other CVDisplayLink call passes through to CoreVideo for a real link. The software link is an Objective-C object, so CFRetain and
 * CFRelease work on it as on any toll-free object.
 */
#import <Foundation/Foundation.h>
#import <CoreVideo/CoreVideo.h>
#import <objc/runtime.h>
#include <mach/mach_time.h>
#include <pthread.h>
#include <stdio.h>
#include <unistd.h>
#include <execinfo.h>

#define PERIOD_NS 16666667ull   /* 60 Hz */
static int trace(void);
/* INIX_SOFTMTL_TRACE=2: also the caller's frames, named by the runtime (backtrace_symbols, as a crash report) */
static void trace_bt(void) { const char *v = getenv("INIX_SOFTMTL_TRACE"); if (!v || *v != '2') return; void *f[12]; int n = backtrace(f, 12); backtrace_symbols_fd(f, n, 2); }
static int trace(void) { const char *v = getenv("INIX_SOFTMTL_TRACE"); return v && *v && *v != '0'; }

@interface INXDisplayLink : NSObject {
@public CVDisplayLinkOutputCallback _cb; void *_ctx; CVDisplayLinkOutputHandler _handler; volatile int _running; pthread_t _thread; uint64_t _frame;
}
@end
@implementation INXDisplayLink
@end

static int is_soft(CVDisplayLinkRef l) { return l && object_getClass((__bridge id)(void *)l) == [INXDisplayLink class]; }

static double ticks_per_ns(void) { static mach_timebase_info_data_t tb; if (!tb.denom) mach_timebase_info(&tb); return (double)tb.denom / tb.numer; }

static void stamp(INXDisplayLink *l, uint64_t frame, uint64_t host, CVTimeStamp *t)
{
    memset(t, 0, sizeof *t);
    t->version = 0;
    t->videoTimeScale = 1000000000;
    t->videoTime = (int64_t)(frame * PERIOD_NS);
    t->hostTime = host;
    t->rateScalar = 1.0;
    t->videoRefreshPeriod = (int64_t)PERIOD_NS;
    t->flags = kCVTimeStampVideoTimeValid | kCVTimeStampHostTimeValid | kCVTimeStampRateScalarValid | kCVTimeStampVideoRefreshPeriodValid;
}

static void *run(void *arg)
{
    INXDisplayLink *l = (__bridge INXDisplayLink *)arg;
    pthread_setname_np("softmtl display link (60 Hz, no display)");
    double tpn = ticks_per_ns();
    uint64_t next = mach_absolute_time();
    while (l->_running) {
        uint64_t now = mach_absolute_time();
        CVTimeStamp in, out; CVOptionFlags fo = 0;
        stamp(l, l->_frame, now, &in);
        stamp(l, l->_frame + 1, now + (uint64_t)(PERIOD_NS * tpn), &out);
        l->_frame++;
        if (trace() && (l->_frame < 4 || l->_frame % 600 == 0)) fprintf(stderr, "softmtl: display link frame %llu (%s)\n", (unsigned long long)l->_frame, l->_handler ? "handler" : l->_cb ? "callback" : "nothing set");
        @autoreleasepool {
            if (l->_handler) l->_handler((CVDisplayLinkRef)(__bridge void *)l, &in, &out, 0, &fo);
            else if (l->_cb) l->_cb((CVDisplayLinkRef)(__bridge void *)l, &in, &out, 0, &fo, l->_ctx);
        }
        next += (uint64_t)(PERIOD_NS * tpn);
        now = mach_absolute_time();
        if (next > now) usleep((useconds_t)((next - now) / tpn / 1000));
        else next = now;
    }
    CFRelease((__bridge CFTypeRef)l);
    return NULL;
}

static CVReturn make_soft(CVDisplayLinkRef *out, CVReturn real)
{
    fprintf(stderr, "softmtl: no display (CVDisplayLink create returned %d); software display link at 60 Hz\n", real);
    INXDisplayLink *l = [INXDisplayLink new];
    *out = (CVDisplayLinkRef)CFBridgingRetain(l);
    return kCVReturnSuccess;
}

static CVReturn soft_active(CVDisplayLinkRef *out)
{ if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); }
    CVReturn r = CVDisplayLinkCreateWithActiveCGDisplays(out);
    return r == kCVReturnSuccess ? r : make_soft(out, r);
}
static CVReturn soft_display(CGDirectDisplayID d, CVDisplayLinkRef *out)
{ if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); }
    CVReturn r = CVDisplayLinkCreateWithCGDisplay(d, out);
    return r == kCVReturnSuccess ? r : make_soft(out, r);
}
static CVReturn soft_displays(CGDirectDisplayID *d, CFIndex n, CVDisplayLinkRef *out)
{ if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); }
    CVReturn r = CVDisplayLinkCreateWithCGDisplays(d, n, out);
    return r == kCVReturnSuccess ? r : make_soft(out, r);
}
static CVReturn soft_start(CVDisplayLinkRef l);
static CVReturn soft_set_cb(CVDisplayLinkRef l, CVDisplayLinkOutputCallback cb, void *ctx)
{ if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); }
    if (!is_soft(l)) return CVDisplayLinkSetOutputCallback(l, cb, ctx);
    INXDisplayLink *s = (__bridge INXDisplayLink *)(void *)l; s->_cb = cb; s->_ctx = ctx;
    { const char *v = getenv("INIX_SOFTMTL_AUTOSTART"); if (v && *v == '1') soft_start(l); }
    return kCVReturnSuccess;
}
static CVReturn soft_set_handler(CVDisplayLinkRef l, CVDisplayLinkOutputHandler h)
{ if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); }
    if (!is_soft(l)) return CVDisplayLinkSetOutputHandler(l, h);
    INXDisplayLink *s = (__bridge INXDisplayLink *)(void *)l; s->_handler = [h copy]; return kCVReturnSuccess;
}
static CVReturn soft_start(CVDisplayLinkRef l)
{ if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); }
    if (!is_soft(l)) return CVDisplayLinkStart(l);
    INXDisplayLink *s = (__bridge INXDisplayLink *)(void *)l;
    if (trace()) fprintf(stderr, "softmtl: display link start\n");
    if (s->_running) return kCVReturnSuccess;
    s->_running = 1;
    CFRetain(l);   /* the thread's reference, dropped when it ends */
    pthread_create(&s->_thread, NULL, run, (void *)l);
    pthread_detach(s->_thread);
    return kCVReturnSuccess;
}
static CVReturn soft_stop(CVDisplayLinkRef l)
{ if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); }
    if (!is_soft(l)) return CVDisplayLinkStop(l);
    ((__bridge INXDisplayLink *)(void *)l)->_running = 0; return kCVReturnSuccess;
}
static Boolean soft_running(CVDisplayLinkRef l) { if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); } return is_soft(l) ? ((__bridge INXDisplayLink *)(void *)l)->_running != 0 : CVDisplayLinkIsRunning(l); }
static CVReturn soft_now(CVDisplayLinkRef l, CVTimeStamp *t)
{ if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); }
    if (!is_soft(l)) return CVDisplayLinkGetCurrentTime(l, t);
    INXDisplayLink *s = (__bridge INXDisplayLink *)(void *)l; stamp(s, s->_frame, mach_absolute_time(), t); return kCVReturnSuccess;
}
static CVTime soft_nominal(CVDisplayLinkRef l)
{ if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); }
    if (!is_soft(l)) return CVDisplayLinkGetNominalOutputVideoRefreshPeriod(l);
    return (CVTime){ (int64_t)PERIOD_NS, 1000000000, 0 };
}
static double soft_actual(CVDisplayLinkRef l) { if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); } return is_soft(l) ? PERIOD_NS / 1e9 : CVDisplayLinkGetActualOutputVideoRefreshPeriod(l); }
static CVTime soft_latency(CVDisplayLinkRef l) { if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); } return is_soft(l) ? (CVTime){ 0, 1000000000, 0 } : CVDisplayLinkGetOutputVideoLatency(l); }
static CGDirectDisplayID soft_cur(CVDisplayLinkRef l) { if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); } return is_soft(l) ? 0 : CVDisplayLinkGetCurrentCGDisplay(l); }
static CVReturn soft_setcur(CVDisplayLinkRef l, CGDirectDisplayID d) { if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); } return is_soft(l) ? kCVReturnSuccess : CVDisplayLinkSetCurrentCGDisplay(l, d); }
static CVReturn soft_translate(CVDisplayLinkRef l, const CVTimeStamp *in, CVTimeStamp *out)
{ if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); }
    if (!is_soft(l)) return CVDisplayLinkTranslateTime(l, in, out);
    *out = *in; return kCVReturnSuccess;
}
static CVDisplayLinkRef soft_retain(CVDisplayLinkRef l) { if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); } if (is_soft(l)) { CFRetain(l); return l; } return CVDisplayLinkRetain(l); }
static void soft_release(CVDisplayLinkRef l) { if (trace()) { fprintf(stderr, "softmtl: %s\n", __func__); trace_bt(); } if (is_soft(l)) CFRelease(l); else CVDisplayLinkRelease(l); }

__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *replacement, *replacee; } softlink_interpose[] = {
    { (const void *)soft_active, (const void *)CVDisplayLinkCreateWithActiveCGDisplays },
    { (const void *)soft_display, (const void *)CVDisplayLinkCreateWithCGDisplay },
    { (const void *)soft_displays, (const void *)CVDisplayLinkCreateWithCGDisplays },
    { (const void *)soft_set_cb, (const void *)CVDisplayLinkSetOutputCallback },
    { (const void *)soft_set_handler, (const void *)CVDisplayLinkSetOutputHandler },
    { (const void *)soft_start, (const void *)CVDisplayLinkStart },
    { (const void *)soft_stop, (const void *)CVDisplayLinkStop },
    { (const void *)soft_running, (const void *)CVDisplayLinkIsRunning },
    { (const void *)soft_now, (const void *)CVDisplayLinkGetCurrentTime },
    { (const void *)soft_nominal, (const void *)CVDisplayLinkGetNominalOutputVideoRefreshPeriod },
    { (const void *)soft_actual, (const void *)CVDisplayLinkGetActualOutputVideoRefreshPeriod },
    { (const void *)soft_latency, (const void *)CVDisplayLinkGetOutputVideoLatency },
    { (const void *)soft_cur, (const void *)CVDisplayLinkGetCurrentCGDisplay },
    { (const void *)soft_setcur, (const void *)CVDisplayLinkSetCurrentCGDisplay },
    { (const void *)soft_translate, (const void *)CVDisplayLinkTranslateTime },
    { (const void *)soft_retain, (const void *)CVDisplayLinkRetain },
    { (const void *)soft_release, (const void *)CVDisplayLinkRelease },
};
