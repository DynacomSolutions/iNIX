// 14.INIX-807: Mac probe of Apple's SimFramebuffer plug-in, black-box. Runs in a booted simulator (simctl spawn), loads the plug-in named by
// SIMULATOR_FRAMEBUFFER_FRAMEWORK, connects, and calls each display getter by its exported name with the display as the only argument.
// Each call runs in a forked child (a wrong guess only stops that child); x0, x1, d0, d1 after the call are printed, and x0 is described
// if it reads as a CF object or a C string. Nothing is disassembled.
#import <Foundation/Foundation.h>
#import <dlfcn.h>
#import <mach/mach.h>
#import <malloc/malloc.h>
#include <sys/wait.h>
#include <setjmp.h>
#include <signal.h>
static sigjmp_buf jb;
static void onfault(int sig) { siglongjmp(jb, sig); }
struct cap { unsigned long x0, x1; double d0, d1; };
extern void callcap(void *fn, unsigned long a0, unsigned long a1, unsigned long a2, struct cap *out);
// callcap4: four integer arguments and two doubles (d0, d1), as QuartzCore calls SFBDisplayCreateSwapchain (Linux trace, iteration 5)
extern void callcap4(void *fn, unsigned long a0, unsigned long a1, unsigned long a2, unsigned long a3, double f0, double f1, struct cap *out);
__asm__(".text\n.globl _callcap4\n.p2align 2\n_callcap4:\n stp x29, x30, [sp, #-32]!\n mov x29, sp\n str x5, [sp, #16]\n mov x9, x0\n mov x0, x1\n mov x1, x2\n mov x2, x3\n mov x3, x4\n"
        " blr x9\n ldr x9, [sp, #16]\n stp x0, x1, [x9]\n stp d0, d1, [x9, #16]\n ldp x29, x30, [sp], #32\n ret\n");
__asm__(".text\n.globl _callcap\n.p2align 2\n_callcap:\n stp x29, x30, [sp, #-32]!\n mov x29, sp\n str x4, [sp, #16]\n mov x9, x0\n mov x0, x1\n mov x1, x2\n mov x2, x3\n"
        " movi d0, #0\n movi d1, #0\n blr x9\n ldr x9, [sp, #16]\n stp x0, x1, [x9]\n stp d0, d1, [x9, #16]\n ldp x29, x30, [sp], #32\n ret\n");
static void *P;
static int readable(unsigned long a, void *buf, size_t n) { vm_size_t got = 0; return vm_read_overwrite(mach_task_self(), a, n, (vm_address_t)buf, &got) == KERN_SUCCESS && got == n; }
static void show(const char *name, struct cap *c) {
    printf("sfbprobe: %s x0=0x%lx x1=0x%lx d0=%.17g d1=%.17g", name, c->x0, c->x1, c->d0, c->d1);
    char s[96] = {0};
    if ((long)c->x0 < 0) { @try { printf(" tagged \"%s\"", [[(__bridge id)(void *)c->x0 description] UTF8String]); } @catch (id e) {} }
    if (c->x0 > 0x10000 && readable(c->x0, s, 64)) {
        unsigned long isa; readable(c->x0, &isa, 8);
        CFTypeRef o = (CFTypeRef)c->x0; Dl_info di;
        if (dladdr((void *)c->x0, &di) && di.dli_sname) printf(" sym %s", di.dli_sname);
        int str = 1; for (int i = 0; i < 64 && s[i]; i++) if (s[i] < 32 || s[i] > 126) str = 0;
        if (str && s[0]) printf(" cstr \"%.64s\"", s);
        else if (malloc_zone_from_ptr((void *)c->x0)) { CFStringRef d = CFCopyDescription(o); printf(" cf %s", d ? CFStringGetCStringPtr(d, kCFStringEncodingUTF8) ?: [(__bridge NSString *)d UTF8String] : "-"); }
        printf(" bytes"); for (int i = 0; i < 32; i++) printf(" %02x", (unsigned char)s[i]);
    }
    printf("\n"); fflush(stdout);
}
static void dumpbuf(const char *name, unsigned char *b) {
    printf("sfbprobe: %s buf u32", name); for (int i = 0; i < 16; i++) printf(" %u", ((uint32_t *)b)[i]);
    printf(" f64"); for (int i = 0; i < 8; i++) printf(" %g", ((double *)b)[i]);
    printf(" f32"); for (int i = 0; i < 16; i++) printf(" %g", ((float *)b)[i]);
    printf("\n"); fflush(stdout);
}
typedef struct { double w, h; } sfbsz;
static CFArrayRef displays(void) {
    void *(*create)(void *, CFStringRef) = dlsym(P, "SFBConnectionCreate");  // (0, name): Connect reads the name with CFStringGetCString (Mac run 43571058162)
    unsigned long (*connect)(void *, CFErrorRef *) = dlsym(P, "SFBConnectionConnect");
    CFArrayRef (*copy)(void *) = dlsym(P, "SFBConnectionCopyDisplays");
    void *c = create(NULL, CFSTR("inix-sfbprobe"));
    CFErrorRef e = NULL; unsigned long ok = connect(c, &e);
    CFArrayRef a = copy(c);
    printf("sfbprobe: connect %lu error %s displays %ld\n", ok, e ? [[(__bridge NSError *)e description] UTF8String] : "-", a ? (long)CFArrayGetCount(a) : -1L);
    return a;
}
int main(int argc, char **argv) {
    const char *path = getenv("SIMULATOR_FRAMEBUFFER_FRAMEWORK");
    P = dlopen(path, RTLD_NOW); printf("sfbprobe: plug-in %s %s\n", path ?: "-", P ? "loaded" : dlerror()); if (!P) return 1;
    @autoreleasepool {
        CFArrayRef a = displays();
        for (CFIndex i = 0; a && i < CFArrayGetCount(a); i++) {
            CFStringRef d = CFCopyDescription(CFArrayGetValueAtIndex(a, i)); printf("sfbprobe: display %ld %s\n", (long)i, [(__bridge NSString *)d UTF8String]);
        }
        fflush(stdout);
    }
    const char *one[] = { "SFBDisplayGetType", "SFBDisplayGetID", "SFBDisplayGetName", "SFBDisplayGetDeviceName", "SFBDisplayGetDisplayUID",
        "SFBDisplayGetFlags", "SFBDisplayGetPowerState", "SFBDisplayGetDotPitch", "SFBDisplayGetDeviceSize", "SFBDisplayGetModeCount",
        "SFBDisplayGetCurrentMode", "SFBDisplayGetPreferredMode", "SFBDisplayGetCanvasSizeCount", "SFBDisplayGetCurrentCanvasSize",
        "SFBDisplayGetMaxLayerCount", "SFBDisplayGetMaxSwapchainCount", "SFBDisplayGetMaskPath", "SFBDisplayGetSupportedPresentationModes",
        "SFBDisplayGetSupportedSurfaceFlags", "SFBDisplayCopyExtendedPropertyProtocols", "SFBDisplayGetConnectionID",
        NULL };  // SFBConnectionGetID takes a connection: with a display it asserts "connection" (run 43573923849)
    // in process: libdispatch does not work in a forked child (the first run's children all faulted in Connect's dispatch_sync).
    // A getter that faults with a wrong guess is caught (SIGSEGV/SIGBUS) and the next one runs.
    signal(SIGSEGV, onfault); signal(SIGBUS, onfault);
    CFArrayRef a = displays();
    for (CFIndex di = 0; a && di < CFArrayGetCount(a); di++) {
        unsigned long arg = (unsigned long)CFArrayGetValueAtIndex(a, di);
        printf("sfbprobe: --- display %ld\n", (long)di);
        for (int k = 0; one[k]; k++) {
            void *fn = dlsym(P, one[k]); struct cap c = {0}; int sig;
            if (!fn) { printf("sfbprobe: %s missing\n", one[k]); continue; }
            if ((sig = sigsetjmp(jb, 1))) { printf("sfbprobe: %s fault %d\n", one[k], sig); signal(SIGSEGV, onfault); signal(SIGBUS, onfault); continue; }
            // the mode getters take an out-pointer (Apple's assertion text "mode", run 43572001579): (display, buffer)
            static unsigned char buf[256];
            int out = strstr(one[k], "CurrentMode") || strstr(one[k], "PreferredMode") || strstr(one[k], "CurrentCanvasSize");
            memset(buf, 0, sizeof buf);
            callcap(fn, !strcmp(one[k], "SFBConnectionGetID") ? 0 : arg, out ? (unsigned long)buf : 0, 0, &c); show(one[k], &c);
            if (out) dumpbuf(one[k], buf);
            if (strstr(one[k], "Count") && c.x0 > 0 && c.x0 < 64) {
                const char *ix = strstr(one[k], "Mode") ? "SFBDisplayGetMode" : "SFBDisplayGetCanvasSize";
                for (unsigned long n = 0; n < c.x0 && n < 8; n++) {
                    struct cap m = {0}; char nm[80]; snprintf(nm, sizeof nm, "%s[%lu]", ix, n);
                    if ((sig = sigsetjmp(jb, 1))) { printf("sfbprobe: %s fault %d\n", nm, sig); signal(SIGSEGV, onfault); signal(SIGBUS, onfault); break; }
                    static unsigned char mb[256]; memset(mb, 0, sizeof mb);
                    callcap(dlsym(P, ix), arg, n, (unsigned long)mb, &m); show(nm, &m); dumpbuf(nm, mb);
                }
            }
        }
    }
    // the swapchain of display 0: (display, 2, 0, &error) with the framebuffer size in d0, d1, as QuartzCore's map_surfaces calls it
    if (a && CFArrayGetCount(a)) {
        unsigned long d = (unsigned long)CFArrayGetValueAtIndex(a, 0); struct cap c = {0}, s0 = {0}; int sig; CFErrorRef err = NULL;
        sfbsz sz = ((sfbsz (*)(unsigned long))dlsym(P, "SFBDisplayGetDeviceSize"))(d);
        if (!(sig = sigsetjmp(jb, 1))) {
            callcap4(dlsym(P, "SFBDisplayCreateSwapchain"), d, 2, 0, (unsigned long)&err, sz.w, sz.h, &s0); show("SFBDisplayCreateSwapchain(d,2,0,&err,size)", &s0);
            if (err) printf("sfbprobe: swapchain error %s\n", [[(__bridge NSError *)err description] UTF8String]);
        } else printf("sfbprobe: SFBDisplayCreateSwapchain fault %d\n", sig);
        const char *sw[] = { "SFBSwapchainGetID", "SFBSwapchainGetDisplayID", "SFBSwapchainGetConnectionID", "SFBSwapchainGetFramebufferSize",
            "SFBSwapchainGetPixelFormat", "SFBSwapchainGetColorspace", "SFBSwapchainGetHDRMode", "SFBSwapchainGetPresentationMode",
            "SFBSwapchainGetMaxSurfacesPerOperation", "SFBSwapchainGetTypeID", NULL };
        for (int k = 0; s0.x0 && sw[k]; k++) {
            signal(SIGSEGV, onfault); signal(SIGBUS, onfault);
            if ((sig = sigsetjmp(jb, 1))) { printf("sfbprobe: %s fault %d\n", sw[k], sig); continue; }
            callcap(dlsym(P, sw[k]), s0.x0, 0, 0, &c); show(sw[k], &c);
        }
        (void)c;
    }
    // 14.INIX-807: the display-updated handler, in QuartzCore's order (Create, Connect, CopyDisplays, SetDisplayUpdatedHandler on the main queue);
    // its block type is v24@?0^{__SFBDisplay=}8Q16 (Linux trace): every call is printed for 5 s
    {
        void *(*create)(void *, CFStringRef) = dlsym(P, "SFBConnectionCreate");
        unsigned long (*connect)(void *, CFErrorRef *) = dlsym(P, "SFBConnectionConnect");
        CFArrayRef (*copy)(void *) = dlsym(P, "SFBConnectionCopyDisplays");
        void (*seth)(void *, dispatch_queue_t, void (^)(void *, unsigned long)) = dlsym(P, "SFBConnectionSetDisplayUpdatedHandler");
        void *c = create(NULL, CFSTR("inix-sfbprobe-handler")); CFErrorRef e = NULL; connect(c, &e); CFArrayRef a = copy(c);
        __block int n = 0;
        seth(c, dispatch_get_main_queue(), ^(void *d, unsigned long f) {
            long idx = -1; for (CFIndex i = 0; a && i < CFArrayGetCount(a); i++) if (CFArrayGetValueAtIndex(a, i) == d) idx = i;
            printf("sfbprobe: handler %d display %p (index %ld of CopyDisplays) flags 0x%lx\n", ++n, d, idx, f); fflush(stdout);
        });
        printf("sfbprobe: handler set\n"); fflush(stdout);
        CFRunLoopRunInMode(kCFRunLoopDefaultMode, 5, false);
        printf("sfbprobe: handler calls %d in 5 s\n", n); fflush(stdout);
    }
    return 0;
}
