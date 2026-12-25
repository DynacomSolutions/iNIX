/* 14.INIX-809 (R3 diagnostic 58e, render cadence): what makes backboardd's Core Animation server render a frame, on the Mac and on Linux.
 * On the Mac, SFBSwapchainSwapBegin comes from CA::WindowServer::Server::render_for_time(double, CVTimeStamp const*, ...), run as a block
 * on the server's CFRunLoop (__CFRunLoopDoBlocks), about 28 times a second; on Linux about once a minute (58b, 58d). This tap shows who
 * posts that block and on which timer. Inserted with DYLD_INSERT_LIBRARIES into backboardd only (Linux: INIX_JOB_ENV_com_apple_backboardd;
 * Mac: launchctl debug for com.apple.backboardd). It interposes, and passes through unchanged:
 *   CFRunLoopPerformBlock, CFRunLoopWakeUp, CFRunLoopTimerCreate, CFRunLoopTimerCreateWithHandler, CFRunLoopTimerSetNextFireDate,
 *   mk_timer_create, mk_timer_arm, mk_timer_arm_leeway, mk_timer_cancel, dispatch_source_set_timer, dispatch_after, dispatch_after_f.
 * Only calls whose caller (any of the first 4 frames) is in QuartzCore are counted. For each call site (function + return address) the
 * first 4 calls are logged with a 10-frame backtrace (frame-pointer walk, dladdr), the time, and for timers the deadline relative to now
 * in ms. Every 5 s up to 600 s: the counts per call site in the last 5 s, and for mk_timer arms the min/max of (deadline - now) in ms.
 * Lines go to $INIX_TAP_DIR/frametap-<process>-<pid>.log (stderr without INIX_TAP_DIR). Only processes named in INIX_TAP_PROCS (':' between,
 * default backboardd) log. Read only: nothing is changed, no dyld getter is hooked. */
#include <CoreFoundation/CoreFoundation.h>
#include <dispatch/dispatch.h>
#include <mach/mach.h>
#include <mach/mach_time.h>
#include <dlfcn.h>
#include <limits.h>
#include <mach-o/loader.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
extern const char *getprogname(void);
extern mach_port_name_t mk_timer_create(void);
extern kern_return_t mk_timer_arm(mach_port_name_t, uint64_t);
extern kern_return_t mk_timer_arm_leeway(mach_port_name_t, uint64_t, uint64_t, uint64_t);
extern kern_return_t mk_timer_cancel(mach_port_name_t, uint64_t *);

static int fd = -2;
static atomic_int ready;
static double t0;
static uintptr_t qc_lo, qc_hi;
static mach_timebase_info_data_t tb;
static double now(void) { struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); return ts.tv_sec + ts.tv_nsec / 1e9; }
static int on(void)
{
    if (fd != -2) return fd >= 0;
    const char *want = getenv("INIX_TAP_PROCS"), *me = getprogname();
    char w[512], m[300];
    snprintf(w, sizeof w, ":%s:", want && *want ? want : "backboardd");
    snprintf(m, sizeof m, ":%s:", me ? me : "?");
    if (!strstr(w, m)) { fd = -1; return 0; }
    const char *d = getenv("INIX_TAP_DIR");
    if (d && *d) { char p[1024]; snprintf(p, sizeof p, "%s/frametap-%s-%d.log", d, me, (int)getpid()); fd = open(p, O_WRONLY | O_CREAT | O_APPEND, 0644); }
    if (fd < 0) fd = 2;
    return 1;
}
static void lg(const char *f, ...)
{
    char o[4000]; int n = snprintf(o, sizeof o, "frametap: %8.3f ", now() - t0);
    va_list a; va_start(a, f); n += vsnprintf(o + n, sizeof o - n - 2, f, a); va_end(a);
    if (n > (int)sizeof o - 2) n = sizeof o - 2;
    o[n++] = '\n'; write(fd, o, n);
}
static uintptr_t strip(uintptr_t p) { return p & 0x7fffffffffull; }
static int bt(uintptr_t *pcs, int max)
{
    uintptr_t *fp = __builtin_frame_address(0);
    int n = 0;
    for (int i = 0; fp && i < 64 && n < max; i++) {
        uintptr_t *next = (uintptr_t *)fp[0];
        uintptr_t lr = strip(fp[1]);
        if (!lr) break;
        if (i >= 1) pcs[n++] = lr;   /* frame 0 is this function's caller frame: skip bt itself */
        if (next <= fp) break;
        fp = next;
    }
    return n;
}
static int fromqc(uintptr_t *pcs, int n) { for (int i = 0; i < n && i < 4; i++) if (pcs[i] >= qc_lo && pcs[i] < qc_hi) return 1; return 0; }
static void sym(char *o, size_t cap, uintptr_t pc)
{
    Dl_info di;
    if (dladdr((void *)pc, &di) && di.dli_fname) {
        const char *b = strrchr(di.dli_fname, '/'); b = b ? b + 1 : di.dli_fname;
        if (di.dli_sname) snprintf(o, cap, "%s:%s+0x%lx", b, di.dli_sname, (unsigned long)(pc - (uintptr_t)di.dli_saddr));
        else snprintf(o, cap, "%s+0x%lx", b, (unsigned long)(pc - (uintptr_t)di.dli_fbase));
    } else snprintf(o, cap, "0x%lx", (unsigned long)pc);
}

/* call sites: (function index, first QuartzCore return address) */
#define NS 512
static struct site { _Atomic uintptr_t key; atomic_uint n, win; } sites[NS];
static const char *fname[] = { "CFRunLoopPerformBlock", "CFRunLoopWakeUp", "CFRunLoopTimerCreate", "CFRunLoopTimerCreateWithHandler",
    "CFRunLoopTimerSetNextFireDate", "mk_timer_create", "mk_timer_arm", "mk_timer_arm_leeway", "mk_timer_cancel", "dispatch_source_set_timer",
    "dispatch_after", "dispatch_after_f" };
static _Atomic long long armmin = LLONG_MAX, armmax = LLONG_MIN;
static __thread int busy;
static long long ms_until(uint64_t deadline)
{
    uint64_t n = mach_absolute_time();
    long long d = (long long)deadline - (long long)n;
    return d * (long long)tb.numer / (long long)tb.denom / 1000000;
}
static void note(int fi, const char *fmt, ...)
{
    if (!atomic_load(&ready) || busy) return;
    busy = 1;
    uintptr_t pcs[12]; int n = bt(pcs, 12);
    if (fromqc(pcs, n)) {
        uintptr_t site = 0;
        for (int i = 0; i < n && i < 4; i++) if (pcs[i] >= qc_lo && pcs[i] < qc_hi) { site = pcs[i]; break; }
        uintptr_t key = site * 16 + (uintptr_t)fi;
        unsigned h = (unsigned)((key >> 2) * 2654435761u) % NS;
        struct site *s = NULL;
        for (int i = 0; i < NS; i++, h = (h + 1) % NS) {
            uintptr_t cur = atomic_load(&sites[h].key);
            if (cur == key) { s = &sites[h]; break; }
            if (!cur) { uintptr_t z = 0; if (atomic_compare_exchange_strong(&sites[h].key, &z, key) || z == key) { s = &sites[h]; break; } }
        }
        unsigned k = s ? atomic_fetch_add(&s->n, 1) : 99;
        if (s) atomic_fetch_add(&s->win, 1);
        if (k < 4) {
            char a[600]; va_list ap; va_start(ap, fmt); vsnprintf(a, sizeof a, fmt, ap); va_end(ap);
            char b[2400]; int m = 0;
            for (int i = 0; i < n && i < 10 && m < (int)sizeof b - 200; i++) { char s1[200]; sym(s1, sizeof s1, pcs[i]); m += snprintf(b + m, sizeof b - m, "%s%s", i ? " | " : "", s1); }
            lg("%s #%u (%s) from %s", fname[fi], k + 1, a, b);
        }
    }
    busy = 0;
}

static void t_perform(CFRunLoopRef rl, CFTypeRef mode, void (^blk)(void))
{
    note(0, "rl %p main %d mode %s", rl, rl == CFRunLoopGetMain(), mode && CFGetTypeID(mode) == CFStringGetTypeID() ? CFStringGetCStringPtr(mode, kCFStringEncodingUTF8) ?: "?" : "set");
    CFRunLoopPerformBlock(rl, mode, blk);
}
static void t_wake(CFRunLoopRef rl) { note(1, "rl %p main %d", rl, rl == CFRunLoopGetMain()); CFRunLoopWakeUp(rl); }
static CFRunLoopTimerRef t_tcreate(CFAllocatorRef a, CFAbsoluteTime fd_, CFTimeInterval iv, CFOptionFlags f, CFIndex o, CFRunLoopTimerCallBack cb, CFRunLoopTimerContext *c)
{
    note(2, "fire in %.1f ms interval %.3f ms", (fd_ - CFAbsoluteTimeGetCurrent()) * 1e3, iv * 1e3);
    return CFRunLoopTimerCreate(a, fd_, iv, f, o, cb, c);
}
static CFRunLoopTimerRef t_tcreateh(CFAllocatorRef a, CFAbsoluteTime fd_, CFTimeInterval iv, CFOptionFlags f, CFIndex o, void (^h)(CFRunLoopTimerRef))
{
    note(3, "fire in %.1f ms interval %.3f ms", (fd_ - CFAbsoluteTimeGetCurrent()) * 1e3, iv * 1e3);
    return CFRunLoopTimerCreateWithHandler(a, fd_, iv, f, o, h);
}
static void t_tset(CFRunLoopTimerRef t, CFAbsoluteTime fd_) { note(4, "timer %p fire in %.1f ms", t, (fd_ - CFAbsoluteTimeGetCurrent()) * 1e3); CFRunLoopTimerSetNextFireDate(t, fd_); }
static mach_port_name_t t_mkc(void) { mach_port_name_t p = mk_timer_create(); note(5, "-> 0x%x", p); return p; }
static void arm_range(long long ms)
{
    long long c = atomic_load(&armmin); while (ms < c && !atomic_compare_exchange_weak(&armmin, &c, ms)) {}
    c = atomic_load(&armmax); while (ms > c && !atomic_compare_exchange_weak(&armmax, &c, ms)) {}
}
static kern_return_t t_mka(mach_port_name_t p, uint64_t dl)
{
    long long ms = ms_until(dl); if (atomic_load(&ready) && !busy) arm_range(ms);
    note(6, "port 0x%x in %lld ms", p, ms);
    return mk_timer_arm(p, dl);
}
static kern_return_t t_mkal(mach_port_name_t p, uint64_t fl, uint64_t dl, uint64_t lw)
{
    long long ms = ms_until(dl); if (atomic_load(&ready) && !busy) arm_range(ms);
    note(7, "port 0x%x flags 0x%llx in %lld ms leeway %llu", p, (unsigned long long)fl, ms, (unsigned long long)lw);
    return mk_timer_arm_leeway(p, fl, dl, lw);
}
static kern_return_t t_mkx(mach_port_name_t p, uint64_t *r) { note(8, "port 0x%x", p); return mk_timer_cancel(p, r); }
static void t_dst(dispatch_source_t s, dispatch_time_t st, uint64_t iv, uint64_t lw)
{
    note(9, "start 0x%llx interval %.3f ms leeway %.3f ms", (unsigned long long)st, iv / 1e6, lw / 1e6);
    dispatch_source_set_timer(s, st, iv, lw);
}
static void t_da(dispatch_time_t w, dispatch_queue_t q, dispatch_block_t b) { note(10, "when 0x%llx q %s", (unsigned long long)w, dispatch_queue_get_label(q)); dispatch_after(w, q, b); }
static void t_daf(dispatch_time_t w, dispatch_queue_t q, void *c, dispatch_function_t f) { note(11, "when 0x%llx q %s", (unsigned long long)w, dispatch_queue_get_label(q)); dispatch_after_f(w, q, c, f); }

__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *n, *o; } itp[] = {
    { (const void *)t_perform, (const void *)CFRunLoopPerformBlock },
    { (const void *)t_wake, (const void *)CFRunLoopWakeUp },
    { (const void *)t_tcreate, (const void *)CFRunLoopTimerCreate },
    { (const void *)t_tcreateh, (const void *)CFRunLoopTimerCreateWithHandler },
    { (const void *)t_tset, (const void *)CFRunLoopTimerSetNextFireDate },
    { (const void *)t_mkc, (const void *)mk_timer_create },
    { (const void *)t_mka, (const void *)mk_timer_arm },
    { (const void *)t_mkal, (const void *)mk_timer_arm_leeway },
    { (const void *)t_mkx, (const void *)mk_timer_cancel },
    { (const void *)t_dst, (const void *)dispatch_source_set_timer },
    { (const void *)t_da, (const void *)dispatch_after },
    { (const void *)t_daf, (const void *)dispatch_after_f },
};

static void report(int at)
{
    char o[3600]; int k = 0; o[0] = 0;   /* 14.INIX-916: a window with no QuartzCore call printed junk bytes */
    for (int i = 0; i < NS && k < (int)sizeof o - 300; i++) {
        uintptr_t key = atomic_load(&sites[i].key);
        if (!key) continue;
        unsigned w = atomic_exchange(&sites[i].win, 0);
        if (!w) continue;
        char s1[200]; sym(s1, sizeof s1, key / 16);
        k += snprintf(o + k, sizeof o - k, " %s@%s:%u", fname[key % 16], s1, w);
    }
    long long lo = atomic_exchange(&armmin, LLONG_MAX), hi = atomic_exchange(&armmax, LLONG_MIN);
    if (lo == LLONG_MAX) lg("window to %d s: arms none;%s", at, o);
    else lg("window to %d s: mk_timer arms in %lld..%lld ms;%s", at, lo, hi, o);
}
static void report_cb(void *c) { report((int)(intptr_t)c); }
__attribute__((constructor)) static void start(void)
{
    t0 = now();
    if (!on()) return;
    mach_timebase_info(&tb);
    Dl_info di;
    if (dladdr((void *)CFRunLoopGetMain, &di)) {}   /* load CoreFoundation symbols */
    void *qc = dlopen("/System/Library/Frameworks/QuartzCore.framework/QuartzCore", RTLD_NOLOAD | RTLD_LAZY);
    void *any = qc ? dlsym(qc, "CATransactionCommit") ?: dlsym(qc, "CARenderServerGetServerPort") : NULL;
    if (!any && qc) any = dlsym(qc, "kCAFilterLinear");
    if (any && dladdr(any, &di)) {
        const struct mach_header_64 *mh = di.dli_fbase;
        const struct load_command *lc = (const void *)(mh + 1);
        for (uint32_t i = 0; i < mh->ncmds; i++, lc = (const void *)((const char *)lc + lc->cmdsize))
            if (lc->cmd == LC_SEGMENT_64 && !strcmp(((const struct segment_command_64 *)lc)->segname, "__TEXT")) {
                qc_lo = (uintptr_t)mh; qc_hi = qc_lo + ((const struct segment_command_64 *)lc)->vmsize;
            }
    }
    lg("start %s pid %d timebase %u/%u QuartzCore __TEXT 0x%lx..0x%lx", getprogname(), (int)getpid(), tb.numer, tb.denom, (unsigned long)qc_lo, (unsigned long)qc_hi);
    if (!qc_lo) return;
    atomic_store(&ready, 1);
    for (int s = 5; s <= 600; s += 5)
        dispatch_after_f(dispatch_time(DISPATCH_TIME_NOW, (int64_t)s * NSEC_PER_SEC), dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), (void *)(intptr_t)s,
                         report_cb);
}
