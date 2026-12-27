// 14.INIX-937 (R6, input round 2): hidsend812 plus the home button, a two-finger touch and scroll candidates. Mac host tool for the oracle. It sends input to a booted simulator the way a host client does: SimulatorKit's SimDeviceLegacyHIDClient
// takes an Indigo message, which the SimulatorKit functions IndigoHIDMessageForMouseNSEvent and IndigoHIDMessageForKeyboardArbitrary build. Every message is printed as
// hex before it is sent, so that the Linux client can build the same bytes. Private interfaces are used from their names only (the runtime, dlsym); nothing is disassembled.
//   SIMKIT=path/to/SimulatorKit hidsend812 UDID DEVELOPER_DIR COMMAND...
//   tap X Y V            touch down and up at point X,Y (iPhone 17 Pro points 402x874); V = the last argument of the mouse function (0 or 1)
//   swipe X1 Y1 X2 Y2 N V  down at the start, N-1 drags, up at the end
//   key USAGE            keyboard usage page 7 key down and up (4 = a)
//   sleep S              seconds
//   button CODE TARGET   IndigoHIDMessageForButton(code, direction, target): down then up (code 0 = home button in idb's table, TARGET 0x33)
//   tap2 X1 Y1 X2 Y2 V   two fingers: mouse function with a second point; down, 6 drags toward the mirrored point, up
//   scroll NAME VARIANT DX DY SEND   candidate scroll function NAME (dlsym) called with signature guess VARIANT (1 to 6); SEND=1 sends it when it looks like an Indigo message
//   scrollreg NAME        round 2: call NAME with 4 distinct integers (x0 to x3) and 5 distinct doubles (d0 to d4), twice with other values; dump only, never sent
//   scrollx NAME ARG0 DX DY DZ ARG1 SEND  round 3: the scroll function as decoded in round 2 (ints in x0 and x1, doubles d0 to d2); SEND=1 sends it
//   mouseconn TARGET     register a virtual mouse service for TARGET (1..49; target 0 aborts backboardd) matching sim_input.py mouse_connection_message
//   buttondump CODE TARGET  round 2: the button messages (down, up) of CODE as hex, not sent
//   have NAME            print whether dlsym finds NAME
//   window on|off        create or remove $INIX_TAP_DIR/window (the backboardd tap logs every message while it exists)
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import <malloc/malloc.h>
#include <dlfcn.h>
#include <stdint.h>
static const double SW = 402, SH = 874;
static id hid; static dispatch_queue_t q;
static void dumpmsg(const char *label, void *m) {
    size_t n = m ? malloc_size(m) : 0;
    printf("hidsend: msg %s size %zu\n", label, n);
    const unsigned char *p = m;
    for (size_t o = 0; o < n; o += 16) { printf("hidsend:   %04zx ", o); for (size_t i = 0; i < 16 && o + i < n; i++) printf("%02x%s", p[o + i], i % 4 == 3 ? " " : ""); printf("\n"); }
    fflush(stdout);
}
static void sendmsg(const char *label, void *m) {
    dumpmsg(label, m);
    if (!m) return;
    dispatch_semaphore_t s = dispatch_semaphore_create(0);
    ((void (*)(id, SEL, void *, BOOL, dispatch_queue_t, void (^)(NSError *)))objc_msgSend)(hid, NSSelectorFromString(@"sendWithMessage:freeWhenDone:completionQueue:completion:"),
        m, YES, q, ^(NSError *e) { printf("hidsend: sent %s error %s\n", label, e ? e.description.UTF8String : "none"); fflush(stdout); dispatch_semaphore_signal(s); });
    if (dispatch_semaphore_wait(s, dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC))) { printf("hidsend: sent %s no completion in 10 s\n", label); fflush(stdout); }
}
typedef void *(*MouseFn)(CGPoint *, CGPoint *, int, long, double, double, long);
typedef void *(*KeyFn)(int, int);
typedef void *(*BtnFn)(int, int, int);
static MouseFn mouse; static KeyFn keyfn; static BtnFn btnfn; static void *skh;
static void touch2(const char *what, double x, double y, double x2, double y2, long type, long v) {
    CGPoint p = CGPointMake(x, y), p2 = CGPointMake(x2, y2); char l[96]; snprintf(l, sizeof l, "%s %g,%g %g,%g", what, x, y, x2, y2);
    sendmsg(l, mouse(&p, &p2, 0x32, type, SW, SH, v));
}
typedef void *(*RegFn)(long, long, long, long, double, double, double, double, double);
static void scrollreg(const char *name) {
    RegFn f = (RegFn)dlsym(skh, name); printf("hidsend: scrollreg %s %s\n", name, f ? "found" : "missing"); if (!f) return;
    dumpmsg("scrollreg A ints 0x11,0x22,0x33,0x44 doubles 1.25,2.5,5.5,7.75,9.5", f(0x11, 0x22, 0x33, 0x44, 1.25, 2.5, 5.5, 7.75, 9.5));
    dumpmsg("scrollreg B ints 0x55,0x66,0x77,0x88 doubles 3.5,-6.25,0.75,100.5,-12", f(0x55, 0x66, 0x77, 0x88, 3.5, -6.25, 0.75, 100.5, -12));
}
static int plausible(void *m);
static void scrollx(const char *name, long a0, double dx, double dy, double dz, long a1, int send) {
    RegFn f = (RegFn)dlsym(skh, name); if (!f) { printf("hidsend: scrollx %s missing\n", name); return; }
    char l[128]; snprintf(l, sizeof l, "scrollx %ld %g,%g,%g %ld", a0, dx, dy, dz, a1);
    void *m = f(a0, a1, 0, 0, dx, dy, dz, 0, 0); dumpmsg(l, m);
    if (send && plausible(m)) sendmsg(l, m); else printf("hidsend: scrollx not sent\n");
}
static void put_le32(uint8_t *buf, size_t off, uint32_t v) {
    buf[off + 0] = (uint8_t)(v & 0xffu);
    buf[off + 1] = (uint8_t)((v >> 8) & 0xffu);
    buf[off + 2] = (uint8_t)((v >> 16) & 0xffu);
    buf[off + 3] = (uint8_t)((v >> 24) & 0xffu);
}
static int mouseconn(long target) {
    if (target <= 0 || target >= 50) {
        fprintf(stderr, "hidsend: mouseconn target %ld out of range (expected 1..49)\n", target);
        return 6;
    }
    uint8_t *m = calloc(1, 0x88);
    if (!m) {
        fprintf(stderr, "hidsend: mouseconn calloc failed\n");
        return 6;
    }
    put_le32(m, 0x18 + 0, 0x68u);
    put_le32(m, 0x18 + 4, 1u);
    put_le32(m, 0x18 + 8, 0x7fff0001u);
    put_le32(m, 0x18 + 16, 1u);
    put_le32(m, 0x18 + 24, 5u);
    put_le32(m, 0x18 + 40, (uint32_t)target);
    char l[48];
    snprintf(l, sizeof l, "mouseconn %ld", target);
    sendmsg(l, m);
    return 0;
}
static int plausible(void *m) { size_t n = m ? malloc_size(m) : 0; if (n < 0x20) return 0; const unsigned *w = m; return w[6] == 0xa0 && (w[7] == 1 || w[7] == 2); }
static void scrollcall(const char *name, int var, double dx, double dy, int send) {
    void *f = dlsym(skh, name); printf("hidsend: scroll %s %s variant %d dx %g dy %g\n", name, f ? "found" : "missing", var, dx, dy); fflush(stdout);
    CGPoint c = CGPointMake(SW / 2, SH / 2); void *m = NULL;
    if (var == 5) m = mouse(&c, NULL, 0x32, 22, SW, SH, 0);
    else if (!f) return;
    else if (var == 1) m = ((void *(*)(double, double))f)(dx, dy);
    else if (var == 2) m = ((void *(*)(int, double, double))f)(0x32, dx, dy);
    else if (var == 3) m = ((void *(*)(CGPoint *, double, double, int))f)(&c, dx, dy, 0x32);
    else if (var == 4) m = ((void *(*)(double, double, int))f)(dx, dy, 0x32);
    else if (var == 6) m = ((void *(*)(CGPoint *, CGPoint *, int, double, double, double, double))f)(&c, NULL, 0x32, dx, dy, SW, SH);
    char l[96]; snprintf(l, sizeof l, "scroll %s v%d %g,%g", name, var, dx, dy);
    dumpmsg(l, m);
    if (send && plausible(m)) sendmsg(l, m); else printf("hidsend: scroll %s v%d not sent (plausible %d)\n", name, var, plausible(m));
}
static void touch(const char *what, double x, double y, long type, long v) {
    CGPoint p = CGPointMake(x, y);  /* the function divides by the NSSize it is given (round 3: 0.5/402) */ char l[64]; snprintf(l, sizeof l, "%s %g,%g", what, x, y);
    sendmsg(l, mouse(&p, NULL, 0x32, type, SW, SH, v));
}
int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc < 4) { fprintf(stderr, "usage\n"); return 2; }
        NSString *udid = @(argv[1]), *dev = @(argv[2]);
        void *cs = dlopen("/Library/Developer/PrivateFrameworks/CoreSimulator.framework/CoreSimulator", RTLD_NOW);
        NSString *sk = @(getenv("SIMKIT") ?: "");
        skh = dlopen(sk.UTF8String, RTLD_NOW);
        printf("hidsend: CoreSimulator %s, SimulatorKit %s (%s)\n", cs ? "loaded" : dlerror(), skh ? "loaded" : dlerror(), sk.UTF8String);
        if (!cs || !skh) return 3;
        mouse = (MouseFn)dlsym(skh, "IndigoHIDMessageForMouseNSEvent"); keyfn = (KeyFn)dlsym(skh, "IndigoHIDMessageForKeyboardArbitrary"); btnfn = (BtnFn)dlsym(skh, "IndigoHIDMessageForButton");
        printf("hidsend: IndigoHIDMessageForButton %s\n", btnfn ? "found" : "missing");
        printf("hidsend: IndigoHIDMessageForMouseNSEvent %s, IndigoHIDMessageForKeyboardArbitrary %s\n", mouse ? "found" : "missing", keyfn ? "found" : "missing");
        NSError *err = nil;
        Class sc = NSClassFromString(@"SimServiceContext");
        id ctx = ((id (*)(Class, SEL, id, NSError **))objc_msgSend)(sc, NSSelectorFromString(@"sharedServiceContextForDeveloperDir:error:"), dev, &err);
        id set = ctx ? ((id (*)(id, SEL, NSError **))objc_msgSend)(ctx, NSSelectorFromString(@"defaultDeviceSetWithError:"), &err) : nil;
        id device = nil;
        for (id d in [set valueForKey:@"devices"]) if ([[[d valueForKey:@"UDID"] UUIDString] isEqualToString:udid]) device = d;
        printf("hidsend: device %s\n", device ? [[device description] UTF8String] : (err ? err.description.UTF8String : "not found"));
        if (!device) return 4;
        Class hc = NSClassFromString(@"SimulatorKit.SimDeviceLegacyHIDClient") ?: NSClassFromString(@"SimDeviceLegacyHIDClient");
        printf("hidsend: HID client class %s\n", hc ? class_getName(hc) : "none");
        hid = ((id (*)(id, SEL, id, NSError **))objc_msgSend)([hc alloc], NSSelectorFromString(@"initWithDevice:error:"), device, &err);
        printf("hidsend: SimDeviceLegacyHIDClient %s %s\n", hid ? "created" : "failed", err ? err.description.UTF8String : "");
        if (!hid || !mouse || !keyfn) return 5;
        q = dispatch_queue_create("hidsend", DISPATCH_QUEUE_SERIAL);
        const char *td = getenv("INIX_TAP_DIR"); char wf[1100]; snprintf(wf, sizeof wf, "%s/window", td ? td : ".");
        for (int i = 3; i < argc; i++) {
            const char *c = argv[i];
            if (!strcmp(c, "tap") && i + 3 < argc) { double x = atof(argv[i+1]), y = atof(argv[i+2]); long v = atol(argv[i+3]); i += 3;
                touch("down", x, y, 1, v); [NSThread sleepForTimeInterval:0.1]; touch("up", x, y, 2, v); }
            else if (!strcmp(c, "swipe") && i + 6 < argc) {
                double x1 = atof(argv[i+1]), y1 = atof(argv[i+2]), x2 = atof(argv[i+3]), y2 = atof(argv[i+4]); int n = atoi(argv[i+5]); long v = atol(argv[i+6]); i += 6;
                touch("down", x1, y1, 1, v);
                for (int k = 1; k < n; k++) { [NSThread sleepForTimeInterval:0.02]; touch("drag", x1 + (x2 - x1) * k / n, y1 + (y2 - y1) * k / n, 6, v); }
                [NSThread sleepForTimeInterval:0.02]; touch("up", x2, y2, 2, v); }
            else if (!strcmp(c, "key") && i + 1 < argc) { int u = (int)strtol(argv[++i], NULL, 0); char l[32];
                snprintf(l, sizeof l, "key down 0x%x", u); sendmsg(l, keyfn(u, 1)); [NSThread sleepForTimeInterval:0.05]; snprintf(l, sizeof l, "key up 0x%x", u); sendmsg(l, keyfn(u, 2)); }
            else if (!strcmp(c, "button") && i + 2 < argc && btnfn) { int code = (int)strtol(argv[i+1], NULL, 0), tg = (int)strtol(argv[i+2], NULL, 0); i += 2; char l[48];
                snprintf(l, sizeof l, "button down %d t%x", code, tg); sendmsg(l, btnfn(code, 1, tg)); [NSThread sleepForTimeInterval:0.1]; snprintf(l, sizeof l, "button up %d t%x", code, tg); sendmsg(l, btnfn(code, 2, tg)); }
            else if (!strcmp(c, "tap2") && i + 5 < argc) { double x1 = atof(argv[i+1]), y1 = atof(argv[i+2]), x2 = atof(argv[i+3]), y2 = atof(argv[i+4]); long v = atol(argv[i+5]); i += 5;
                touch2("down", x1, y1, x2, y2, 1, v);
                for (int k = 1; k <= 6; k++) { [NSThread sleepForTimeInterval:0.02]; touch2("drag", x1 + (x2 - x1) * k / 12, y1 + (y2 - y1) * k / 12, x2 - (x2 - x1) * k / 12, y2 - (y2 - y1) * k / 12, 6, v); }
                [NSThread sleepForTimeInterval:0.02]; touch2("up", x1, y1, x2, y2, 2, v); }
            else if (!strcmp(c, "scroll") && i + 5 < argc) { scrollcall(argv[i+1], atoi(argv[i+2]), atof(argv[i+3]), atof(argv[i+4]), atoi(argv[i+5])); i += 5; }
            else if (!strcmp(c, "scrollx") && i + 7 < argc) { scrollx(argv[i+1], strtol(argv[i+2], NULL, 0), atof(argv[i+3]), atof(argv[i+4]), atof(argv[i+5]), strtol(argv[i+6], NULL, 0), atoi(argv[i+7])); i += 7; }
            else if (!strcmp(c, "mouseconn") && i + 1 < argc) { int rc = mouseconn(strtol(argv[++i], NULL, 0)); if (rc) return rc; }
            else if (!strcmp(c, "scrollreg") && i + 1 < argc) { scrollreg(argv[i+1]); i++; }
            else if (!strcmp(c, "buttondump") && i + 2 < argc && btnfn) { int code = (int)strtol(argv[i+1], NULL, 0), tg = (int)strtol(argv[i+2], NULL, 0); i += 2; char l[48];
                snprintf(l, sizeof l, "button down %d t%x", code, tg); dumpmsg(l, btnfn(code, 1, tg)); snprintf(l, sizeof l, "button up %d t%x", code, tg); dumpmsg(l, btnfn(code, 2, tg)); }
            else if (!strcmp(c, "have") && i + 1 < argc) { printf("hidsend: have %s %s\n", argv[i+1], dlsym(skh, argv[i+1]) ? "yes" : "no"); i++; }
            else if (!strcmp(c, "sleep") && i + 1 < argc) [NSThread sleepForTimeInterval:atof(argv[++i])];
            else if (!strcmp(c, "window") && i + 1 < argc) { if (!strcmp(argv[++i], "on")) fclose(fopen(wf, "w")); else unlink(wf); }
            else { printf("hidsend: bad command %s\n", c); return 6; }
        }
        printf("hidsend: done\n");
    }
    return 0;
}
