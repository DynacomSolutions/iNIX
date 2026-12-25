// 14.INIX-812 (R6, input): Mac host tool for the oracle. It sends input to a booted simulator the way a host client does: SimulatorKit's SimDeviceLegacyHIDClient
// takes an Indigo message, which the SimulatorKit functions IndigoHIDMessageForMouseNSEvent and IndigoHIDMessageForKeyboardArbitrary build. Every message is printed as
// hex before it is sent, so that the Linux client can build the same bytes. Private interfaces are used from their names only (the runtime, dlsym); nothing is disassembled.
//   SIMKIT=path/to/SimulatorKit hidsend812 UDID DEVELOPER_DIR COMMAND...
//   tap X Y V            touch down and up at point X,Y (iPhone 17 Pro points 402x874); V = the last argument of the mouse function (0 or 1)
//   swipe X1 Y1 X2 Y2 N V  down at the start, N-1 drags, up at the end
//   key USAGE            keyboard usage page 7 key down and up (4 = a)
//   sleep S              seconds
//   window on|off        create or remove $INIX_TAP_DIR/window (the backboardd tap logs every message while it exists)
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import <malloc/malloc.h>
#include <dlfcn.h>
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
static MouseFn mouse; static KeyFn keyfn;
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
        void *skh = dlopen(sk.UTF8String, RTLD_NOW);
        printf("hidsend: CoreSimulator %s, SimulatorKit %s (%s)\n", cs ? "loaded" : dlerror(), skh ? "loaded" : dlerror(), sk.UTF8String);
        if (!cs || !skh) return 3;
        mouse = (MouseFn)dlsym(skh, "IndigoHIDMessageForMouseNSEvent"); keyfn = (KeyFn)dlsym(skh, "IndigoHIDMessageForKeyboardArbitrary");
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
            else if (!strcmp(c, "sleep") && i + 1 < argc) [NSThread sleepForTimeInterval:atof(argv[++i])];
            else if (!strcmp(c, "window") && i + 1 < argc) { if (!strcmp(argv[++i], "on")) fclose(fopen(wf, "w")); else unlink(wf); }
            else { printf("hidsend: bad command %s\n", c); return 6; }
        }
        printf("hidsend: done\n");
    }
    return 0;
}
