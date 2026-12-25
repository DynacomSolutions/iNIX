// 10.INIX-752: the WindowServer-side calls of a consumer's and a consumer's macOS tests (survey: docs/research/inix-752-windowserver.md), in
// labelled phases. Every line goes to stderr with the "wsprobe:" prefix, interleaved with msglog.dylib's lines when that is inserted, so each Mach
// message can be tied to the call that sent it. Only public CoreGraphics API and the CGVirtualDisplay classes (by name, objc runtime) are used.
//   wsprobe [child-session-change DISPLAY IOMODE]
//   wsprobe repeat-mode-changes  check 260 app-only mode commits, alternating the selected and original modes
//   wsprobe list     only the list and session phases (14.INIX-820, W2: the Linux lane, scripts/darwinuser/ws752/ws752_linux.sh); no argument runs all phases
//   wsprobe display  the phases of `change` and, after session-revert, the origin phases (origin-app, rollback-session, origin-cancel), without the virtual display
//                    and event phases: what the Linux lane runs, in the order of the Mac's default run
//   wsprobe display-events  the same and the events phase (W4), before session as in the Mac's default run: the lane with WS752_ARG=display-events
//   wsprobe display-virtual  the same as `display` and the virtual-display and virtual-released phases (W5), after origin-cancel as in the Mac's default run: the CI lane
//   wsprobe display-all  the same as `display-virtual` and the events phase (14.INIX-892): every phase of the Mac's default run, the CI lane (WS752_ARG=display-all)
//   wsprobe events   only the events phase (W4), in a process that has made no other WindowServer call
//   wsprobe origin   the list, callback-register, origin-app, rollback-session and origin-cancel phases (CGConfigureDisplayOrigin; the default run has them after session-revert)
//   wsprobe virtual-join  (10.INIX-899) the list, callback-register, virtual-display (create, the online list, the display, the spike's mode and origin steps on it), virtual-released and session phases:
//                    no earlier change of a display in the process, so the display joins the online list (the CI lane's second run)
//   wsprobe virtual-hold [APP]  (10.INIX-899, Mac oracle only, no lane) create the virtual display, hold it 20 s, poll the online list and NSScreen every 0.5 s and log the
//                    reconfiguration callbacks and the audit session; with APP, make the process an NSApplication (accessory policy) first
//   wsprobe change   the list, callback-register, app-only-change, app-only-revert, session-change-child, session-revert and session phases (W3): the display
//                    changes, without the virtual display and event phases
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <ApplicationServices/ApplicationServices.h>
#import <objc/message.h>
#include <spawn.h>
#include <sys/wait.h>
#include <mach-o/dyld.h>
#include <bsm/libbsm.h>
#import <AppKit/AppKit.h>
extern char **environ;
#define P(...) do { fprintf(stderr, "wsprobe: " __VA_ARGS__); fputc('\n', stderr); fflush(stderr); } while (0)
static void phase(const char *n) { P("phase %s", n); }
static void mode(const char *tag, CGDisplayModeRef m) {
    P("%s mode %zux%zu pixels %zux%zu refresh %.3f io %d flags 0x%x usable %d", tag, CGDisplayModeGetWidth(m), CGDisplayModeGetHeight(m),
      CGDisplayModeGetPixelWidth(m), CGDisplayModeGetPixelHeight(m), CGDisplayModeGetRefreshRate(m), CGDisplayModeGetIODisplayModeID(m),
      CGDisplayModeGetIOFlags(m), CGDisplayModeIsUsableForDesktopGUI(m));
}
static void display(CGDirectDisplayID d, int all) {
    CGRect b = CGDisplayBounds(d);
    CFUUIDRef u = CGDisplayCreateUUIDFromDisplayID(d); CFStringRef us = u ? CFUUIDCreateString(NULL, u) : NULL;
    P("display %u bounds %g,%g %gx%g rotation %g main %d builtin %d active %d asleep %d online %d mirrors %u vendor 0x%x model 0x%x serial 0x%x unit %u uuid %s ioport %d",
      d, b.origin.x, b.origin.y, b.size.width, b.size.height, CGDisplayRotation(d), CGDisplayIsMain(d), CGDisplayIsBuiltin(d), CGDisplayIsActive(d),
      CGDisplayIsAsleep(d), CGDisplayIsOnline(d), CGDisplayMirrorsDisplay(d), CGDisplayVendorNumber(d), CGDisplayModelNumber(d), CGDisplaySerialNumber(d),
      CGDisplayUnitNumber(d), us ? [(__bridge NSString *)us UTF8String] : "-", CGDisplayIOServicePort(d) != 0);
    CGDisplayModeRef cur = CGDisplayCopyDisplayMode(d); if (cur) { mode("current", cur); CGDisplayModeRelease(cur); }
    if (!all) return;
    CFArrayRef a = CGDisplayCopyAllDisplayModes(d, NULL);
    NSDictionary *o = @{ (__bridge NSString *)kCGDisplayShowDuplicateLowResolutionModes: @YES };
    CFArrayRef ad = CGDisplayCopyAllDisplayModes(d, (__bridge CFDictionaryRef)o);
    P("modes %ld with-duplicates %ld", a ? CFArrayGetCount(a) : -1L, ad ? CFArrayGetCount(ad) : -1L);
    for (CFIndex i = 0; ad && i < CFArrayGetCount(ad); i++) mode("all", (CGDisplayModeRef)CFArrayGetValueAtIndex(ad, i));
}
static void list(void) {
    CGDirectDisplayID on[16], ac[16]; uint32_t non = 0, nac = 0;
    CGError e1 = CGGetOnlineDisplayList(16, on, &non), e2 = CGGetActiveDisplayList(16, ac, &nac);
    P("main %u online err %d count %u active err %d count %u", CGMainDisplayID(), e1, non, e2, nac);
    for (uint32_t i = 0; i < non; i++) P("online[%u] %u", i, on[i]);
}
static int cbs;
static void cb(CGDirectDisplayID d, CGDisplayChangeSummaryFlags f, void *u) { cbs++; P("callback display %u flags 0x%x", d, f); }
static CGDisplayModeRef other_mode(CGDirectDisplayID d) {
    CGDisplayModeRef cur = CGDisplayCopyDisplayMode(d); CFArrayRef a = CGDisplayCopyAllDisplayModes(d, NULL); CGDisplayModeRef r = NULL;
    for (CFIndex i = 0; cur && a && i < CFArrayGetCount(a); i++) {
        CGDisplayModeRef m = (CGDisplayModeRef)CFArrayGetValueAtIndex(a, i);
        if (CGDisplayModeIsUsableForDesktopGUI(m) && (CGDisplayModeGetIODisplayModeID(m) != CGDisplayModeGetIODisplayModeID(cur) ||
            CGDisplayModeGetPixelWidth(m) != CGDisplayModeGetPixelWidth(cur))) { r = CGDisplayModeRetain(m); break; }
    }
    return r;
}
static CGError change(CGDirectDisplayID d, CGDisplayModeRef m, CGConfigureOption opt) {
    CGDisplayConfigRef c; CGError e = CGBeginDisplayConfiguration(&c); P("begin err %d", e); if (e) return e;
    e = CGConfigureDisplayWithDisplayMode(c, d, m, NULL); P("configure mode err %d", e);
    if (e) { CGCancelDisplayConfiguration(c); return e; }
    e = CGCompleteDisplayConfiguration(c, opt); P("complete option %u err %d", opt, e); return e;
}
// Exercise more commits than the original WindowServer notification log held.
static int repeat_mode_changes(void) {
    CGDirectDisplayID d = CGMainDisplayID();
    CGDisplayModeRef original = CGDisplayCopyDisplayMode(d), alternate = other_mode(d);
    unsigned completed = 0;
    if (original && alternate) {
        for (; completed < 260; completed++) {
            CGDisplayModeRef target = completed % 2 ? original : alternate;
            if (change(d, target, kCGConfigureForAppOnly)) break;
            CGDisplayModeRef actual = CGDisplayCopyDisplayMode(d);
            int matches = actual && CGDisplayModeGetIODisplayModeID(actual) == CGDisplayModeGetIODisplayModeID(target);
            if (actual) CGDisplayModeRelease(actual);
            if (!matches) break;
        }
    }
    if (original) CGDisplayModeRelease(original);
    if (alternate) CGDisplayModeRelease(alternate);
    P("repeated mode changes completed %u", completed);
    return completed == 260 ? 0 : 1;
}
static int g_join;   // 10.INIX-899: `virtual-join`
static int skip(const char *w) { if (g_join && (!strcmp(w, "change") || !strcmp(w, "origin"))) return 1; const char *e = getenv("WS899_SKIP"); return e && strstr(e, w); }   // 10.INIX-899, Mac oracle only: WS899_SKIP=change,origin,cb leaves those phases out
static void spin(double s) { CFRunLoopRunInMode(kCFRunLoopDefaultMode, s, false); }
static void events(void) {   // the events phase (W4): the routines behind CGEventSourceCreate(HIDSystemState) and event creation; nothing is posted
    phase("events");
    CGEventSourceRef src = CGEventSourceCreate(kCGEventSourceStateHIDSystemState); P("source %d", src != NULL);
    CGEventRef k = CGEventCreateKeyboardEvent(src, 1, true); CGEventSetFlags(k, kCGEventFlagMaskCommand);
    UniChar u[4]; UniCharCount ul = 0; CGEventKeyboardGetUnicodeString(k, 4, &ul, u);
    P("key keycode %lld flags 0x%llx unicode len %lu first 0x%x", CGEventGetIntegerValueField(k, kCGKeyboardEventKeycode), (unsigned long long)CGEventGetFlags(k),
      (unsigned long)ul, ul ? u[0] : 0);
    CGEventRef e = CGEventCreate(src); CGEventSetType(e, kCGEventFlagsChanged); CGEventSetFlags(e, kCGEventFlagMaskAlternate);
    P("event type %u flags 0x%llx", CGEventGetType(e), (unsigned long long)CGEventGetFlags(e));
}
static void virtual_hold(int app) {   // 10.INIX-899: does the virtual display join the online list later, or in a process that is an application?
    P("audit asid %d", ({ auditinfo_addr_t a; getaudit_addr(&a, sizeof a) ? -1 : (int)a.ai_asid; }));
    if (app) { NSApplication *a = [NSApplication sharedApplication]; P("app policy set %d", (int)[a setActivationPolicy:NSApplicationActivationPolicyAccessory]); [a finishLaunching]; }
    P("screens before %lu", (unsigned long)[[NSScreen screens] count]); list();
    CGDisplayRegisterReconfigurationCallback(cb, NULL);
    Class D = NSClassFromString(@"CGVirtualDisplayDescriptor"), V = NSClassFromString(@"CGVirtualDisplay"), S = NSClassFromString(@"CGVirtualDisplaySettings"), M = NSClassFromString(@"CGVirtualDisplayMode");
    id desc = [D new];
    [desc setValue:@"iNIX 899" forKey:@"name"]; [desc setValue:@1920 forKey:@"maxPixelsWide"]; [desc setValue:@1080 forKey:@"maxPixelsHigh"];
    [desc setValue:[NSValue valueWithSize:NSMakeSize(527, 296)] forKey:@"sizeInMillimeters"];
    [desc setValue:@0x4046 forKey:@"productID"]; [desc setValue:@0x4046 forKey:@"vendorID"]; [desc setValue:@1 forKey:@"serialNum"];
    [desc setValue:dispatch_get_main_queue() forKey:@"queue"];
    id vd = ((id (*)(id, SEL, id))objc_msgSend)([V alloc], NSSelectorFromString(@"initWithDescriptor:"), desc);
    id m1 = ((id (*)(id, SEL, unsigned, unsigned, double))objc_msgSend)([M alloc], NSSelectorFromString(@"initWithWidth:height:refreshRate:"), 1920, 1080, 60.0);
    id st = [S new]; [st setValue:@0 forKey:@"hiDPI"]; [st setValue:@[ m1 ] forKey:@"modes"];
    BOOL ok = ((BOOL (*)(id, SEL, id))objc_msgSend)(vd, NSSelectorFromString(@"applySettings:"), st);
    unsigned vid = vd ? [[vd valueForKey:@"displayID"] unsignedIntValue] : 0;
    P("virtual created %d applied %d id %u", vd != nil, ok, vid);
    uint32_t last = 99, lastscr = 99;
    for (int i = 0; i < 40; i++) {
        spin(0.5);
        CGDirectDisplayID on[16]; uint32_t non = 0; CGGetOnlineDisplayList(16, on, &non);
        uint32_t scr = (uint32_t)[[NSScreen screens] count];
        if (non != last || scr != lastscr) { P("t %.1f online %u screens %u", (i + 1) * 0.5, non, scr); last = non; lastscr = scr; }
    }
    list(); if (vid) display(vid, 0);
    P("callbacks %d", cbs);
    vd = nil; spin(2); phase("virtual-released"); list(); phase("end");
}
int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc == 2 && !strcmp(argv[1], "repeat-mode-changes")) return repeat_mode_changes();
        if (argc == 4 && !strcmp(argv[1], "child-session-change")) {
            CGDirectDisplayID d = (CGDirectDisplayID)atoi(argv[2]); int io = atoi(argv[3]);
            CFArrayRef a = CGDisplayCopyAllDisplayModes(d, NULL);
            for (CFIndex i = 0; a && i < CFArrayGetCount(a); i++) {
                CGDisplayModeRef m = (CGDisplayModeRef)CFArrayGetValueAtIndex(a, i);
                if (CGDisplayModeGetIODisplayModeID(m) == io) { P("child change to io %d: err %d", io, change(d, m, kCGConfigureForSession)); return 0; }
            }
            P("child: io %d not found", io); return 1;
        }
        if (argc >= 2 && !strcmp(argv[1], "virtual-hold")) { virtual_hold(argc > 2); return 0; }
        if (argc == 2 && !strcmp(argv[1], "events")) { events(); phase("end"); return 0; }   // W4: the events phase alone, with no earlier connection (the case of a test that only makes events)
        int only_list = argc == 2 && !strcmp(argv[1], "list"), only_change = argc == 2 && !strcmp(argv[1], "change"), only_origin = argc == 2 && !strcmp(argv[1], "origin"), only_display = argc == 2 && (!strcmp(argv[1], "display") || !strcmp(argv[1], "display-events") || !strcmp(argv[1], "display-virtual") || !strcmp(argv[1], "display-all") || !strcmp(argv[1], "virtual-join")),
            no_events = argc == 2 && (!strcmp(argv[1], "display") || !strcmp(argv[1], "display-virtual") || !strcmp(argv[1], "virtual-join")), with_virtual = argc == 2 && (!strcmp(argv[1], "display-virtual") || !strcmp(argv[1], "display-all") || !strcmp(argv[1], "virtual-join"));
        g_join = argc == 2 && !strcmp(argv[1], "virtual-join");
        phase("list"); list();
        CGDirectDisplayID main = CGMainDisplayID(); display(main, 1);
        if (!only_list) {
        phase("callback-register"); if (!skip("cb")) P("register err %d", CGDisplayRegisterReconfigurationCallback(cb, NULL));
        CGDisplayModeRef cur = CGDisplayCopyDisplayMode(main), oth = other_mode(main);
        if (only_origin) {
        } else if (cur && oth && !skip("change")) {
            if (!skip("app")) { phase("app-only-change"); mode("target", oth); cbs = 0; change(main, oth, kCGConfigureForAppOnly); spin(2); P("callbacks %d", cbs); display(main, 0);
            phase("app-only-revert"); cbs = 0; change(main, cur, kCGConfigureForAppOnly); spin(2); P("callbacks %d", cbs); display(main, 0); }
            if (!skip("child")) { phase("session-change-child"); cbs = 0;
            char self[1024]; uint32_t n = sizeof self; _NSGetExecutablePath(self, &n);
            char ds[16], ios[16]; snprintf(ds, sizeof ds, "%u", main); snprintf(ios, sizeof ios, "%d", CGDisplayModeGetIODisplayModeID(oth));
            char *av[] = { self, "child-session-change", ds, ios, NULL }; pid_t pid; int st = 0;
            P("spawn %d", posix_spawn(&pid, self, NULL, NULL, av, environ)); waitpid(pid, &st, 0); spin(3); P("callbacks %d", cbs); display(main, 0); }
            if (!skip("sessrev")) { phase("session-revert"); cbs = 0; change(main, cur, kCGConfigureForSession); spin(3); P("callbacks %d", cbs); display(main, 0); }
            if (getenv("WS899_SESSPARENT")) { phase("session-parent"); cbs = 0; change(main, oth, kCGConfigureForSession); spin(2); P("callbacks %d", cbs); change(main, cur, kCGConfigureForSession); spin(2); P("callbacks %d", cbs); display(main, 0); }
        } else if (!skip("change")) P("no second usable mode (current %d)", cur != NULL);
        if (!only_change && cur && !skip("origin")) {   // the origin phases (14.INIX-820, W3 follow-up): the Mac oracle's capture of CGConfigureDisplayOrigin
            CGDisplayConfigRef c; CGError e;
            phase("origin-app"); cbs = 0;
            e = CGBeginDisplayConfiguration(&c); P("begin err %d", e);
            if (!e) { e = CGConfigureDisplayOrigin(c, main, 0, 0); P("configure origin err %d", e); e = CGCompleteDisplayConfiguration(c, kCGConfigureForAppOnly); P("complete option %u err %d", kCGConfigureForAppOnly, e); }
            spin(2); P("callbacks %d", cbs); display(main, 0);
            phase("rollback-session"); cbs = 0;   // one transaction as a consumer's rollback: the current mode and the origin
            e = CGBeginDisplayConfiguration(&c); P("begin err %d", e);
            if (!e) {
                e = CGConfigureDisplayWithDisplayMode(c, main, cur, NULL); P("configure mode err %d", e);
                e = CGConfigureDisplayOrigin(c, main, 0, 0); P("configure origin err %d", e);
                e = CGCompleteDisplayConfiguration(c, kCGConfigureForSession); P("complete option %u err %d", kCGConfigureForSession, e);
            }
            spin(3); P("callbacks %d", cbs); display(main, 0);
            phase("origin-cancel");
            e = CGBeginDisplayConfiguration(&c); P("begin err %d", e);
            if (!e) { e = CGConfigureDisplayOrigin(c, main, 0, 0); P("configure origin err %d", e); e = CGCancelDisplayConfiguration(c); P("cancel err %d", e); }
        }
        if (!only_change && !only_origin && (!only_display || with_virtual)) {   // the virtual display phases (W5): the default run, `display-virtual` and `display-all`
        phase("virtual-display");
        Class D = NSClassFromString(@"CGVirtualDisplayDescriptor"), V = NSClassFromString(@"CGVirtualDisplay"),
              S = NSClassFromString(@"CGVirtualDisplaySettings"), M = NSClassFromString(@"CGVirtualDisplayMode");
        P("classes %d %d %d %d", D != nil, V != nil, S != nil, M != nil);
        if (D && V && S && M) {
            id desc = [D new];
            [desc setValue:@"iNIX 752" forKey:@"name"]; [desc setValue:@1920 forKey:@"maxPixelsWide"]; [desc setValue:@1080 forKey:@"maxPixelsHigh"];
            [desc setValue:[NSValue valueWithSize:NSMakeSize(527, 296)] forKey:@"sizeInMillimeters"];
            [desc setValue:@0x4046 forKey:@"productID"]; [desc setValue:@0x4046 forKey:@"vendorID"]; [desc setValue:@1 forKey:@"serialNum"];
            [desc setValue:dispatch_get_main_queue() forKey:@"queue"];
            id vd = ((id (*)(id, SEL, id))objc_msgSend)([V alloc], NSSelectorFromString(@"initWithDescriptor:"), desc);
            id m1 = ((id (*)(id, SEL, unsigned, unsigned, double))objc_msgSend)([M alloc], NSSelectorFromString(@"initWithWidth:height:refreshRate:"), 1920, 1080, 60.0);
            id m2 = ((id (*)(id, SEL, unsigned, unsigned, double))objc_msgSend)([M alloc], NSSelectorFromString(@"initWithWidth:height:refreshRate:"), 1440, 810, 60.0);
            id st = [S new]; [st setValue:@0 forKey:@"hiDPI"]; [st setValue:(getenv("WS899_MODES1") ? @[ m1 ] : @[ m1, m2 ]) forKey:@"modes"];   // WS899_MODES1: Mac oracle only
            BOOL ok = ((BOOL (*)(id, SEL, id))objc_msgSend)(vd, NSSelectorFromString(@"applySettings:"), st);
            unsigned vid = vd ? [[vd valueForKey:@"displayID"] unsignedIntValue] : 0;
            P("virtual created %d applied %d id %u", vd != nil, ok, vid); spin(3); list();
            if (getenv("WS899_POLL")) for (int i = 0; i < 10; i++) { spin(0.5); CGDirectDisplayID on[16]; uint32_t non = 0; CGGetOnlineDisplayList(16, on, &non); P("poll %.1f online %u", (i + 1) * 0.5, non); } if (vid) display(vid, 1);
            if (vid && (g_join || getenv("WS899_VOPS"))) {   // the second-output steps of the consumer app spike: change mode, revert, move the origin by 40, move back (session scope)
                phase("virtual-ops"); CGDisplayModeRef vc = CGDisplayCopyDisplayMode(vid), vo = other_mode(vid);
                if (vc && vo) { cbs = 0; mode("target", vo); change(vid, vo, kCGConfigureForSession); spin(2); P("callbacks %d", cbs); display(vid, 0); change(vid, vc, kCGConfigureForSession); spin(2); P("callbacks %d", cbs); display(vid, 0); } else P("no second mode");
                for (int k = 0; k < 2; k++) { CGDisplayConfigRef c; CGError e = CGBeginDisplayConfiguration(&c); P("begin err %d", e); if (e) break; e = CGConfigureDisplayOrigin(c, vid, k ? 1920 : 1960, 0); P("configure origin err %d", e); e = CGCompleteDisplayConfiguration(c, kCGConfigureForSession); P("complete err %d", e); spin(2); P("callbacks %d", cbs); display(vid, 0); }
            }
            vd = nil; spin(3); phase("virtual-released"); list();
        }
        }
        if (!only_change && !only_origin && !no_events) {   // the events phase (W4): the default run, `display-events` and `display-all`
        events();
        }
        }
        if (!only_origin) {
        phase("session");
        CFDictionaryRef sd = CGSessionCopyCurrentDictionary(); P("session dictionary %s", sd ? [[[(__bridge NSDictionary *)sd allKeys] sortedArrayUsingSelector:@selector(compare:)] componentsJoinedByString:@","].UTF8String : "NULL");
        }
        phase("end");
    }
    return 0;
}
