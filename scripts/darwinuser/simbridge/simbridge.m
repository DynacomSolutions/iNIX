// 14.INIX-809: stand-in for CoreSimulator's bridge (launchd job com.apple.CoreSimulator.bridge), as far as `simctl launch` uses it.
// On the Mac (oracle 43592960738) the bridge sends SpringBoard an open-application request through FrontBoard's FBSystemService;
// SpringBoard then has runningboardd submit the app as a launchd job. This program does only that: it asks Apple's own
// FrontBoardServices client (unchanged) to open BUNDLE-ID, prints the result and the app's pid, and stays alive while the app runs
// (lshost ends the run when its last client exits). Names come from FrontBoardServices' symbol table and Objective-C metadata only.
//   simbridge BUNDLE-ID [SECONDS [APP]]  exit 0 when the open succeeded and the app ran until SECONDS (default 120) or exited; 1 on failure
// With APP (a host path to the .app), the bridge first installs it as CoreSimulatorBridge does for `simctl install` (Mac oracle 43600963675,
// 10.INIX-694): +[IXAppInstallCoordinator _beginInstallForURL:forPersonaUniqueString:consumeSource:options:progressBlock:completionWithIdentity:]
// with persona nil, consumeSource NO and an MIInstallOptions built from {IsUserInitiated: YES, PackageType: Developer}. The client stages the
// bundle in its own home, so the job runs with HOME, CFFIXED_USER_HOME and TMPDIR on the device's data folder (sim-launch's clientJobs).
#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <errno.h>
#include <mach/mach.h>
#include <math.h>
#include <notify.h>
#include <objc/message.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

extern kern_return_t bootstrap_look_up(mach_port_t bp, const char *service_name, mach_port_t *sp);

// 14.INIX-920 (render plan R4): the screenshot control. On the Mac, CoreSimulatorBridge sets SpringBoard's SBSuppressDynamicIslandCompletely through
// cfprefsd for each `simctl io screenshot` and clears it after the frame is read (R3 58s, Mac run 44156243387). With INIX_BRIDGE_CTL=DIR this program
// does the same on request, from a thread of its own: a file DIR/island.set (or island.clear) makes it write (or remove) the key live, synchronize,
// remove the request file and create DIR/island.set.done (or island.clear.done), which holds the time of the write in seconds. The host side is
// scripts/darwinuser/iosnap.py.
static void island_apply(NSString *ctl, NSString *name, BOOL on)
{
    NSString *req = [ctl stringByAppendingPathComponent:name];
    if (access(req.fileSystemRepresentation, F_OK) != 0) return;
    unlink(req.fileSystemRepresentation);
    printf("simbridge: request %s\n", name.UTF8String); fflush(stdout);
    // the C API, on this thread: no NSUserDefaults state is shared with the main thread's FrontBoard work (a hang of the first call was seen with NSUserDefaults)
    CFStringRef app = CFSTR("com.apple.springboard"), key = CFSTR("SBSuppressDynamicIslandCompletely");
    CFPreferencesSetValue(key, on ? kCFBooleanTrue : NULL, app, kCFPreferencesCurrentUser, kCFPreferencesAnyHost);
    printf("simbridge: value written\n"); fflush(stdout);
    Boolean ok = CFPreferencesSynchronize(app, kCFPreferencesCurrentUser, kCFPreferencesAnyHost);
    CFPropertyListRef v = CFPreferencesCopyValue(key, app, kCFPreferencesCurrentUser, kCFPreferencesAnyHost);
    printf("simbridge: %s SBSuppressDynamicIslandCompletely synchronize=%d readback=%s\n", on ? "set" : "cleared", ok, v ? [[(__bridge id)v description] UTF8String] : "absent");
    fflush(stdout);
    if (v) CFRelease(v);
    NSString *done = [req stringByAppendingString:@".done"], *part = [done stringByAppendingString:@".part"];
    [[NSString stringWithFormat:@"%.3f\n", [NSDate date].timeIntervalSince1970] writeToFile:part atomically:NO encoding:NSUTF8StringEncoding error:nil];
    rename(part.fileSystemRepresentation, done.fileSystemRepresentation);
}


// 14.INIX-923: the accessibility tree of the frontmost app, from outside the app, as idb gets it (CoreSimulator sends an accessibility request to the
// simulator's translator). This uses AXPTranslator (AccessibilityPlatformTranslation.framework, Apple's own classes unchanged; names from its Objective-C
// metadata and from idb's published open source, no Apple binary was disassembled). A file CTL/ax.dump makes the bridge ask for the frontmost application
// and write CTL/ax.dump.done: one JSON reply as scripts/darwinuser/sim_axt.py describes ({"version":1,"pid","application","elements"}, or {"version":1,"error"}).
// INIX_BRIDGE_AX_AFTER=SECONDS asks once by itself that long after the app opened. Every missing class or selector goes into the reply's error, so a first run
// on a device says what the translator lacks. sim-ui (scripts/darwinuser/sim_ui.py) reads the reply and gives idb's element JSON.
static volatile int app_opened_pid;  // the PID returned by FrontBoard
static volatile int app_opened;   // set after the open succeeded: before it there is no frontmost app to ask for
static NSDate *volatile app_opened_at;   // when it was set (INIX_BRIDGE_AX_AFTER counts from it)
@interface AxBridgeDelegate : NSObject
@property (copy) id (^callback)(id);
@end
@implementation AxBridgeDelegate
// the translator's token-delegate protocol (AXPTranslationTokenDelegateHelper): it asks for a block that carries a request to the accessibility server of the
// device and returns the response. Inside the device the request is handled by the translator's own iOS side, in this process.
- (id)accessibilityTranslationDelegateBridgeCallbackWithToken:(NSString *)token { (void)token; return self.callback; }
- (CGRect)accessibilityTranslationConvertPlatformFrameToSystem:(CGRect)frame withToken:(NSString *)token { (void)token; return frame; }
- (id)accessibilityTranslationRootParentWithToken:(NSString *)token { (void)token; return nil; }
@end

static id ax_get(id o, NSString *k) { @try { return [o valueForKey:k]; } @catch (id e) { return nil; } }

static NSDictionary *ax_error(NSString *reason)
{
    return @{@"version": @1, @"error": reason};
}

static CGRect ax_frame(id el, BOOL native)
{
    if (native) {
        // AXPTranslator reads the remote frame in simulator points.
        // AXElement.frame applies an extra window-to-display conversion.
        enum { AXRuntimeFrameAttribute = 2003 };
        id ui = ax_get(el, @"uiElement");
        SEL rect = NSSelectorFromString(@"rectWithAXAttribute:");
        if ([ui respondsToSelector:rect]) {
            @try {
                return ((CGRect (*)(id, SEL, long))objc_msgSend)(ui, rect, AXRuntimeFrameAttribute);
            } @catch (id e) {}
        }
    }

    id fr = ax_get(el, native ? @"frame" : @"accessibilityFrame");
    CGRect r = {{0, 0}, {0, 0}};
    if ([fr isKindOfClass:[NSValue class]] && !strcmp([fr objCType], @encode(CGRect)))
        [(NSValue *)fr getValue:&r size:sizeof(r)];
    return r;
}

static NSDictionary *ax_entry(id el, int depth, BOOL native)
{
    NSMutableDictionary *d = [NSMutableDictionary dictionary];
    d[@"depth"] = @(depth);
    static NSString *const keys[][3] = {
        {@"role", @"accessibilityRole", nil},
        {@"subrole", @"accessibilitySubrole", nil},
        {@"roleDescription", @"accessibilityRoleDescription", nil},
        {@"label", @"accessibilityLabel", @"label"},
        {@"value", @"accessibilityValue", @"value"},
        {@"identifier", @"accessibilityIdentifier", @"axIdentifier"},
        {@"help", @"accessibilityHelp", @"hint"},
    };
    for (NSUInteger i = 0; i < sizeof(keys) / sizeof(keys[0]); i++) {
        NSString *key = keys[i][native ? 2 : 1];
        if (!key) continue;
        id v = ax_get(el, key);
        if ([v isKindOfClass:[NSString class]]) {
            d[keys[i][0]] = v;
        } else if ([v isKindOfClass:[NSNumber class]] && isfinite([v doubleValue])) {
            if ([keys[i][0] isEqualToString:@"value"]) {
                if (CFGetTypeID((__bridge CFTypeRef)v) != CFBooleanGetTypeID())
                    d[keys[i][0]] = v;
                else
                    d[keys[i][0]] = [v boolValue] ? @"1" : @"0";
            } else {
                d[keys[i][0]] = [(NSNumber *)v stringValue];
            }
        }
    }
    CGRect r = ax_frame(el, native);
    double x = isfinite(r.origin.x) ? r.origin.x : 0.0;
    double y = isfinite(r.origin.y) ? r.origin.y : 0.0;
    double w = isfinite(r.size.width) ? r.size.width : 0.0;
    double h = isfinite(r.size.height) ? r.size.height : 0.0;
    if (w < 0.0) { x += w; w = -w; }
    if (h < 0.0) { y += h; h = -h; }
    d[@"frame"] = @[@(isfinite(x) ? x : 0.0), @(isfinite(y) ? y : 0.0), @(w), @(h)];
    id en = native ? nil : ax_get(el, @"isAccessibilityEnabled");
    if ([en isKindOfClass:[NSNumber class]]) d[@"enabled"] = en;
    id tr = ax_get(el, native ? @"traits" : @"accessibilityTraits");
    if ([tr isKindOfClass:[NSNumber class]] && (!native || depth > 0)) d[@"traitsMask"] = tr;
    return d;
}

static BOOL ax_has_unvisited_child(id el, BOOL native, NSHashTable *visited)
{
    id kids = ax_get(el, native ? @"children" : @"accessibilityChildren");
    if (![kids isKindOfClass:[NSArray class]]) return NO;
    for (id k in (NSArray *)kids) {
        if (k != [NSNull null] && ![visited containsObject:k]) return YES;
    }
    return NO;
}

typedef struct {
    int maxDepth;
    NSUInteger maxNodes;
    NSUInteger visitedNodes;
    int maxDepthSeen;
    BOOL depthTruncated;
    BOOL nodeTruncated;
} AxWalkState;

static BOOL ax_walk(id el, int depth, BOOL native, NSMutableArray *out,
                    AxWalkState *state, NSHashTable *visited)
{
    id kids = ax_get(el, native ? @"children" : @"accessibilityChildren");
    if (![kids isKindOfClass:[NSArray class]]) return NO;
    for (id k in (NSArray *)kids) {
        if (k == [NSNull null] || [visited containsObject:k]) continue;
        if (state->visitedNodes >= state->maxNodes) {
            state->nodeTruncated = YES;
            break;
        }
        state->visitedNodes++;
        if (depth > state->maxDepthSeen) state->maxDepthSeen = depth;
        [visited addObject:k];
        id accessible = native ? ax_get(k, @"isAccessibleElement") : nil;
        if (!accessible || ([accessible respondsToSelector:@selector(boolValue)] && [accessible boolValue]))
            [out addObject:ax_entry(k, depth, native)];
        if (depth < state->maxDepth) {
            if (state->visitedNodes < state->maxNodes) {
                ax_walk(k, depth + 1, native, out, state, visited);
            } else if (ax_has_unvisited_child(k, native, visited)) {
                state->nodeTruncated = YES;
            }
        } else if (ax_has_unvisited_child(k, native, visited)) {
            state->depthTruncated = YES;
        }
        if (state->nodeTruncated) break;
    }
    return YES;
}

enum {
    AX_DEFAULT_MAX_DEPTH = 40,
    AX_HARD_MAX_DEPTH = 64,
    AX_DEFAULT_MAX_NODES = 5000,
    AX_HARD_MAX_NODES = 10000,
};

static BOOL ax_parse_cap_env(const char *name, int defaultVal, int hardMax, int *outVal, NSString **errOut)
{
    const char *raw = getenv(name);
    if (!raw || !*raw) {
        *outVal = defaultVal;
        return YES;
    }
    if (raw[0] < '0' || raw[0] > '9') {
        if (errOut)
            *errOut = [NSString stringWithFormat:@"%s must be an integer in 1..%d (got %s)", name, hardMax, raw];
        return NO;
    }
    char *end = NULL;
    errno = 0;
    long v = strtol(raw, &end, 10);
    if (errno != 0 || end == raw || *end != '\0' || v < 1 || v > hardMax) {
        if (errOut)
            *errOut = [NSString stringWithFormat:@"%s must be an integer in 1..%d (got %s)", name, hardMax, raw];
        return NO;
    }
    *outVal = (int)v;
    return YES;
}

static id ax_application_from_translation(id resolver, Class elementClass, id translation)
{
    // The iOS converter returns an AXUIElement reference. AXElement reads its remote attributes.
    SEL convert = NSSelectorFromString(@"createPlatformElementFromTranslationObject:");
    CFTypeRef ref = ((CFTypeRef (*)(id, SEL, id))objc_msgSend)(resolver, convert, translation);
    if (!ref) return nil;
    @try {
        SEL wrap = NSSelectorFromString(@"elementWithAXUIElement:");
        return ((id (*)(id, SEL, CFTypeRef))objc_msgSend)(elementClass, wrap, ref);
    } @finally {
        CFRelease(ref);
    }
}

static NSDictionary *ax_snapshot_scoped(id translator, id resolver, Class elementClass, Class uiElementClass,
                                        int openedPid, int maxDepth, int maxNodes)
{
    if (maxDepth < 1 || maxDepth > AX_HARD_MAX_DEPTH)
        return ax_error([NSString stringWithFormat:@"maxDepth must be in 1..%d", AX_HARD_MAX_DEPTH]);
    if (maxNodes < 1 || maxNodes > AX_HARD_MAX_NODES)
        return ax_error([NSString stringWithFormat:@"maxNodes must be in 1..%d", AX_HARD_MAX_NODES]);

    SEL front = NSSelectorFromString(@"frontmostApplicationWithDisplayId:bridgeDelegateToken:");
    SEL request = NSSelectorFromString(@"processTranslatorRequest:");
    SEL tokenDelegate = NSSelectorFromString(@"setBridgeTokenDelegate:");
    SEL supportsTokens = NSSelectorFromString(@"setSupportsDelegateTokens:");
    SEL nativeElement = NSSelectorFromString(@"createPlatformElementFromTranslationObject:");
    SEL wrap = NSSelectorFromString(@"elementWithAXUIElement:");
    SEL mac = NSSelectorFromString(@"macPlatformElementFromTranslation:");
    BOOL native = [resolver respondsToSelector:nativeElement] && [elementClass respondsToSelector:wrap];

    if (![translator respondsToSelector:front])
        return ax_error(@"AXPTranslator lacks frontmostApplicationWithDisplayId:bridgeDelegateToken:");
    if (!native && ![translator respondsToSelector:mac])
        return ax_error(@"need createPlatformElementFromTranslationObject: and AXElement +elementWithAXUIElement:, or macPlatformElementFromTranslation:");
    if (![resolver respondsToSelector:request])
        return ax_error(@"AXPTranslator request resolver lacks processTranslatorRequest:");
    if (![translator respondsToSelector:tokenDelegate])
        return ax_error(@"AXPTranslator lacks setBridgeTokenDelegate:");
    if (![translator respondsToSelector:supportsTokens])
        return ax_error(@"AXPTranslator lacks setSupportsDelegateTokens:");

    AxBridgeDelegate *delegate = [AxBridgeDelegate new];
    delegate.callback = ^id(id message) {
        return ((id (*)(id, SEL, id))objc_msgSend)(resolver, request, message);
    };
    NSString *token = NSUUID.UUID.UUIDString;
    ((void (*)(id, SEL, BOOL))objc_msgSend)(translator, supportsTokens, YES);
    ((void (*)(id, SEL, id))objc_msgSend)(translator, tokenDelegate, delegate);
    @try {
        id translation = ((id (*)(id, SEL, unsigned, id))objc_msgSend)(translator, front, 0, token);
        id pid = ax_get(translation, @"pid");
        id app = nil;
        NSString *focusError;
        if (!translation) {
            focusError = @"AXPTranslator returned no frontmost application";
        } else if (![pid isKindOfClass:[NSNumber class]] || [pid intValue] <= 0) {
            focusError = @"AXPTranslator returned a frontmost application without a valid PID";
        } else if (native) {
            app = ax_application_from_translation(resolver, elementClass, translation);
            focusError = @"createPlatformElementFromTranslationObject: or +elementWithAXUIElement: returned no application element";
        } else {
            SEL setToken = NSSelectorFromString(@"setBridgeDelegateToken:");
            if ([translation respondsToSelector:setToken])
                ((void (*)(id, SEL, id))objc_msgSend)(translation, setToken, token);
            app = ((id (*)(id, SEL, id))objc_msgSend)(translator, mac, translation);
            focusError = @"macPlatformElementFromTranslation: returned no application element";
        }

        BOOL usedPidFallback = !app;
        if (usedPidFallback) {
            // The iOS runtime can resolve the app by the PID that FrontBoard returned.
            if (openedPid <= 0) return ax_error(focusError);
            SEL create = NSSelectorFromString(@"uiApplicationWithPid:");
            SEL wrapUI = NSSelectorFromString(@"elementWithUIElement:");
            if (![uiElementClass respondsToSelector:create] || ![elementClass respondsToSelector:wrapUI])
                return ax_error([focusError stringByAppendingString:@". PID fallback needs AXUIElement +uiApplicationWithPid: and AXElement +elementWithUIElement:"]);
            id ui = ((id (*)(id, SEL, int))objc_msgSend)(uiElementClass, create, openedPid);
            app = ui ? ((id (*)(id, SEL, id))objc_msgSend)(elementClass, wrapUI, ui) : nil;
            if (!app) return ax_error([NSString stringWithFormat:@"no AXElement for opened PID %d", openedPid]);
            pid = @(openedPid);
            native = YES;
        }

        NSMutableArray *els = [NSMutableArray array];
        AxWalkState state = {
            .maxDepth = maxDepth,
            .maxNodes = (NSUInteger)maxNodes,
            .visitedNodes = 0,
            .maxDepthSeen = 0,
            .depthTruncated = NO,
            .nodeTruncated = NO,
        };
        NSHashTable *visited = [NSHashTable hashTableWithOptions:NSPointerFunctionsObjectPointerPersonality];
        [visited addObject:app];
        if (!ax_walk(app, 1, native, els, &state, visited))
            return ax_error(native ? @"AXElement returned no children array for the frontmost application" :
                                     @"the Mac platform element returned no accessibilityChildren array");
        NSMutableDictionary *a = [ax_entry(app, 0, native) mutableCopy];
        a[@"role"] = @"AXApplication";
        NSMutableArray *reasons = [NSMutableArray array];
        if (state.depthTruncated) [reasons addObject:@"max_depth"];
        if (state.nodeTruncated) [reasons addObject:@"max_nodes"];
        BOOL truncated = state.depthTruncated || state.nodeTruncated;
        NSMutableDictionary *reply = [@{@"version": @1, @"pid": pid, @"application": a, @"elements": els} mutableCopy];
        if (native) reply[@"platform"] = @"ios";
        if (usedPidFallback) reply[@"source"] = @"AXRuntime PID fallback";
        reply[@"scope"] = @{
            @"maxDepth": @(maxDepth),
            @"maxNodes": @(maxNodes),
            @"visitedNodes": @(state.visitedNodes),
            @"emittedElements": @([els count]),
            @"maxDepthSeen": @(state.maxDepthSeen),
            @"truncated": @(truncated),
            @"truncationReasons": reasons,
        };
        return reply;
    } @finally {
        ((void (*)(id, SEL, id))objc_msgSend)(translator, tokenDelegate, nil);
        ((void (*)(id, SEL, BOOL))objc_msgSend)(translator, supportsTokens, NO);
    }
}

static NSDictionary *ax_snapshot(id translator, id resolver, Class elementClass, Class uiElementClass, int openedPid)
{
    return ax_snapshot_scoped(translator, resolver, elementClass, uiElementClass, openedPid,
                              AX_DEFAULT_MAX_DEPTH, AX_DEFAULT_MAX_NODES);
}

static NSDictionary *ax_reply(void)
{
    int maxDepth = AX_DEFAULT_MAX_DEPTH, maxNodes = AX_DEFAULT_MAX_NODES;
    NSString *capErr = nil;
    if (!ax_parse_cap_env("INIX_BRIDGE_AX_MAX_DEPTH", AX_DEFAULT_MAX_DEPTH, AX_HARD_MAX_DEPTH, &maxDepth, &capErr))
        return ax_error(capErr);
    if (!ax_parse_cap_env("INIX_BRIDGE_AX_MAX_NODES", AX_DEFAULT_MAX_NODES, AX_HARD_MAX_NODES, &maxNodes, &capErr))
        return ax_error(capErr);
    static void *framework;
    if (!framework)
        framework = dlopen("/System/Library/PrivateFrameworks/AccessibilityPlatformTranslation.framework/AccessibilityPlatformTranslation", RTLD_NOW);
    Class tc = NSClassFromString(@"AXPTranslator");
    if (!tc) {
        const char *reason = framework ? NULL : dlerror();
        return ax_error(reason ? [NSString stringWithFormat:@"cannot load AccessibilityPlatformTranslation: %s", reason] : @"no AXPTranslator class");
    }
    SEL shared = NSSelectorFromString(@"sharedInstance");
    if (![tc respondsToSelector:shared]) return ax_error(@"AXPTranslator lacks +sharedInstance");
    id translator = ((id (*)(id, SEL))objc_msgSend)(tc, shared);
    if (!translator) return ax_error(@"AXPTranslator +sharedInstance returned nil");
    SEL sharedIOS = NSSelectorFromString(@"sharediOSInstance");
    id resolver = [tc respondsToSelector:sharedIOS] ? ((id (*)(id, SEL))objc_msgSend)(tc, sharedIOS) : nil;
    return ax_snapshot_scoped(translator, resolver ?: translator, NSClassFromString(@"AXElement"),
                              NSClassFromString(@"AXUIElement"), app_opened_pid, maxDepth, maxNodes);
}

static void ax_apply(NSString *ctl, double afterSecs, BOOL *autodone)
{
    NSString *req = [ctl stringByAppendingPathComponent:@"ax.dump"];
    BOOL asked = access(req.fileSystemRepresentation, F_OK) == 0;
    BOOL due = afterSecs > 0 && !*autodone && app_opened && -[app_opened_at timeIntervalSinceNow] >= afterSecs;
    if (!app_opened || (!asked && !due)) return;
    if (asked) unlink(req.fileSystemRepresentation);
    if (due) *autodone = YES;
    printf("simbridge: accessibility request\n"); fflush(stdout);
    NSDictionary *reply = nil;
    @try { reply = ax_reply(); } @catch (id e) { reply = @{@"version": @1, @"error": [NSString stringWithFormat:@"exception %@", e]}; }
    NSData *j = nil;
    @try { if ([NSJSONSerialization isValidJSONObject:reply]) j = [NSJSONSerialization dataWithJSONObject:reply options:NSJSONWritingSortedKeys error:nil]; } @catch (id e) { j = nil; }
    if (!j) {   // an exception here would end this thread and with it the bridge: write an error reply instead
        reply = @{@"version": @1, @"error": @"the reply is no valid JSON"};
        j = [NSJSONSerialization dataWithJSONObject:reply options:0 error:nil];
    }
    NSString *done = [req stringByAppendingString:@".done"], *part = [done stringByAppendingString:@".part"];
    if (![j writeToFile:part atomically:NO] || rename(part.fileSystemRepresentation, done.fileSystemRepresentation) != 0) {
        unlink(part.fileSystemRepresentation);
        printf("simbridge: accessibility reply could not be written to %s\n", done.fileSystemRepresentation);
    } else {
        printf("simbridge: accessibility reply %lu bytes%s\n", (unsigned long)j.length, reply[@"error"] ? ", error" : "");
    }
    fflush(stdout);
}

static void island_control(NSString *ctl)
{
    [NSThread detachNewThreadWithBlock:^{
        BOOL autodone = NO; double after = getenv("INIX_BRIDGE_AX_AFTER") ? atof(getenv("INIX_BRIDGE_AX_AFTER")) : 0;
        for (;;) {
            @autoreleasepool { island_apply(ctl, @"island.set", YES); island_apply(ctl, @"island.clear", NO); ax_apply(ctl, after, &autodone); }
            [NSThread sleepForTimeInterval:0.1];
            static int ticks; if (++ticks % 300 == 0) { printf("simbridge: control alive (%d)\n", ticks); fflush(stdout); }
        }
    }];
}

static NSString *key(void *h, const char *name)
{
    NSString *__unsafe_unretained *p = (NSString *__unsafe_unretained *)dlsym(h, name);
    return p ? *p : nil;
}

static uint64_t notify_state_of(const char *name)
{
    int tok = 0;
    uint64_t st = 0;
    if (notify_register_check(name, &tok) == NOTIFY_STATUS_OK) {
        notify_get_state(tok, &st);
        notify_cancel(tok);
    }
    return st;
}

static void notify_set_state_and_post(const char *name, uint64_t val)
{
    int tok = 0;
    if (notify_register_check(name, &tok) == NOTIFY_STATUS_OK) {
        notify_set_state(tok, val);
        notify_cancel(tok);
    }
    notify_post(name);
}

static void prime_ax_cache(const char *name, int (*getter)(void))
{
    if (!getter || !getter()) return;
    if (notify_state_of(name) != 0) return;
    /* Probe 1 vs 2 against the live getter so we only keep a value that
     * actually toggles the cached boolean to true. Restore 0 if neither does. */
    notify_set_state_and_post(name, 1);
    usleep(50000);
    int g1 = getter();
    notify_set_state_and_post(name, 2);
    usleep(50000);
    int g2 = getter();
    if (!g1 && g2) return;
    if (g1 && !g2) {
        notify_set_state_and_post(name, 1);
        return;
    }
    notify_set_state_and_post(name, 0);
}

static void enable_app_accessibility(void)
{
    void *axh = dlopen("/usr/lib/libAccessibility.dylib", RTLD_NOW);
    int (*app_get)(void) = axh ? (int (*)(void))dlsym(axh, "_AXSApplicationAccessibilityEnabled") : NULL;
    void (*app_set)(int) = axh ? (void (*)(int))dlsym(axh, "_AXSApplicationAccessibilitySetEnabled") : NULL;
    int (*ax_get)(void) = axh ? (int (*)(void))dlsym(axh, "_AXSAccessibilityEnabled") : NULL;
    int (*auto_get)(void) = axh ? (int (*)(void))dlsym(axh, "_AXSAutomationEnabled") : NULL;
    void (*auto_set)(int) = axh ? (void (*)(int))dlsym(axh, "_AXSSetAutomationEnabled") : NULL;
    int ab = app_get ? app_get() : -1;
    int ub = auto_get ? auto_get() : -1;
    uint64_t sab = notify_state_of("com.apple.accessibility.application.status");
    uint64_t sxb = notify_state_of("com.apple.accessibility.status");
    uint64_t cab = notify_state_of("com.apple.accessibility.cache.app.ax");
    uint64_t cxb = notify_state_of("com.apple.accessibility.cache.ax");
    if (app_set) { app_set(0); app_set(1); }
    if (auto_set) { auto_set(0); auto_set(1); }
    notify_set_state_and_post("com.apple.accessibility.application.status", 1);
    notify_set_state_and_post("com.apple.accessibility.status", 1);
    prime_ax_cache("com.apple.accessibility.cache.app.ax", app_get);
    prime_ax_cache("com.apple.accessibility.cache.ax", ax_get);
    int aa = app_get ? app_get() : -1;
    int ua = auto_get ? auto_get() : -1;
    uint64_t saa = notify_state_of("com.apple.accessibility.application.status");
    uint64_t sxa = notify_state_of("com.apple.accessibility.status");
    uint64_t caa = notify_state_of("com.apple.accessibility.cache.app.ax");
    uint64_t cxa = notify_state_of("com.apple.accessibility.cache.ax");
    printf("simbridge: ax enable app=%d->%d auto=%d->%d state(app=%llu->%llu, ax=%llu->%llu) cache(app=%llu->%llu, ax=%llu->%llu)\n",
           ab, aa, ub, ua, (unsigned long long)sab, (unsigned long long)saa,
           (unsigned long long)sxb, (unsigned long long)sxa,
           (unsigned long long)cab, (unsigned long long)caa,
           (unsigned long long)cxb, (unsigned long long)cxa);
}

static BOOL warm_voiceover(NSTimeInterval wait)
{
    void *axh = dlopen("/usr/lib/libAccessibility.dylib", RTLD_NOW);
    int (*vo_get)(void) = axh ? (int (*)(void))dlsym(axh, "_AXSVoiceOverTouchEnabled") : NULL;
    void (*vo_set)(int) = axh ? (void (*)(int))dlsym(axh, "_AXSVoiceOverTouchSetEnabled") : NULL;
    void (*vo_ui)(int) = axh ? (void (*)(int))dlsym(axh, "_AXSVoiceOverTouchSetUIEnabled") : NULL;
    void (*vo_usage)(int) = axh ? (void (*)(int))dlsym(axh, "_AXSVoiceOverTouchSetUsageConfirmed") : NULL;
    void (*vo_tut)(int) = axh ? (void (*)(int))dlsym(axh, "_AXSVoiceOverTouchSetTutorialUsageConfirmed") : NULL;
    void (*vo_no_home)(int) = axh ? (void (*)(int))dlsym(axh, "_AXSVoiceOverTouchSetUserHasReadNoHomeButtonGestureDescription") : NULL;
    if (!vo_set) {
        printf("simbridge: warm_voiceover: _AXSVoiceOverTouchSetEnabled missing\n");
        return NO;
    }
    if (vo_usage) vo_usage(1);
    if (vo_tut) vo_tut(1);
    if (vo_no_home) vo_no_home(1);
    if (vo_ui) vo_ui(1);
    NSDate *t0 = [NSDate date];
    vo_set(1);
    /* Wait for vot to boot and set VOTIsRunningKey so XCUIVoiceOverService.enable()
     * does not hit its ~25 s XCTFuture timeout while vot cold-boots under QEMU. */
    int running = 0;
    NSDate *end = [NSDate dateWithTimeIntervalSinceNow:wait];
    while (!running && [end timeIntervalSinceNow] > 0) {
        CFPreferencesAppSynchronize(CFSTR("com.apple.Accessibility"));
        CFPropertyListRef v = CFPreferencesCopyAppValue(CFSTR("VOTIsRunningKey"), CFSTR("com.apple.Accessibility"));
        if (v) {
            if (CFGetTypeID(v) == CFBooleanGetTypeID() && CFBooleanGetValue((CFBooleanRef)v))
                running = 1;
            else if (CFGetTypeID(v) == CFNumberGetTypeID()) {
                int n = 0;
                CFNumberGetValue((CFNumberRef)v, kCFNumberIntType, &n);
                if (n) running = 1;
            }
            CFRelease(v);
        }
        if (!running) {
            [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:1.0]];
        }
    }
    printf("simbridge: warm_voiceover enabled=%d ui=%d tut=%d no_home=%d running=%d after %.0f s\n",
           vo_get ? vo_get() : -1, vo_ui != NULL, vo_tut != NULL, vo_no_home != NULL, running, -[t0 timeIntervalSinceNow]);
    return running;
}

static int install_app(const char *path)
{
    NSDate *ti = [NSDate date];
    dlopen("/System/Library/PrivateFrameworks/InstallCoordination.framework/InstallCoordination", RTLD_NOW);
    Class IX = NSClassFromString(@"IXAppInstallCoordinator");
    SEL bs = NSSelectorFromString(@"_beginInstallForURL:forPersonaUniqueString:consumeSource:options:progressBlock:completionWithIdentity:");
    if (!IX || ![(id)IX respondsToSelector:bs]) { printf("simbridge: IXAppInstallCoordinator %s\n", IX ? "has no simple installer" : "missing"); return 1; }
    SEL oi = NSSelectorFromString(@"initWithLegacyOptionsDictionary:");
    id opts = ((id (*)(id, SEL, id))objc_msgSend)([NSClassFromString(@"MIInstallOptions") alloc], oi, @{ @"IsUserInitiated": @YES, @"PackageType": @"Developer" });
    if (!opts) { printf("simbridge: no MIInstallOptions\n"); return 1; }
    __block int idone = 0; __block NSString *ierr = nil, *ident = nil;
    printf("simbridge: install %s\n", path);
    ((void (*)(id, SEL, id, id, BOOL, id, id, id))objc_msgSend)((id)IX, bs, [NSURL fileURLWithPath:@(path)], nil, NO, opts, nil,
        ^(id identity, NSError *error) { ident = [identity description]; ierr = error.description; idone = 1; });
    NSDate *ie = [NSDate dateWithTimeIntervalSinceNow:600];
    while (!idone && [ie timeIntervalSinceNow] > 0) [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.2]];
    if (!idone) { printf("simbridge: install: no answer in 600 s\n"); return 1; }
    if (ierr) { printf("simbridge: install failed: %s\n", ierr.UTF8String); return 1; }
    printf("simbridge: installed %s after %.0f s\n", ident.UTF8String ?: "-", -[ti timeIntervalSinceNow]);
    return 0;
}

int main(int argc, char **argv)
{
    @autoreleasepool {
        setvbuf(stdout, NULL, _IOLBF, 0);
        if (argc < 2) { fprintf(stderr, "usage: simbridge BUNDLE-ID [SECONDS]\n"); return 2; }
        NSString *bid = @(argv[1]);
        if (getenv("INIX_BRIDGE_CTL") && *getenv("INIX_BRIDGE_CTL")) island_control(@(getenv("INIX_BRIDGE_CTL")));
        // 14.INIX-813: in install-only mode (XCUITest), register for com.apple.accessibility.loaded before lookup/install so early SpringBoard posts are not missed
        int install_only = getenv("INIX_BRIDGE_INSTALL_ONLY") && *getenv("INIX_BRIDGE_INSTALL_ONLY");
        // mo-4zvmmv: INIX_BRIDGE_WAIT_AX waits for accessibility in the same way and then opens the app: watchOS's WatchKit stops a UI test runner that
        // the shell did not launch
        int wait_ax = install_only || (getenv("INIX_BRIDGE_WAIT_AX") && *getenv("INIX_BRIDGE_WAIT_AX"));
        __block int ax_ready = 0;
        int ax_tok = 0;
        if (wait_ax) {
            notify_register_dispatch("com.apple.accessibility.loaded", &ax_tok, dispatch_get_main_queue(), ^(int t) {
                (void)t; ax_ready = 1;
            });
        }
        // mo-4zvmmv: INIX_BRIDGE_SHOWN names the notification that the device posts when its display shows the shell for the first time. The registration comes first
        // here too, since a notification that is posted before it is lost
        const char *shown_name = getenv("INIX_BRIDGE_SHOWN");
        __block int shown = !(shown_name && *shown_name);
        int shown_tok = 0, wait_shown = !shown;
        if (wait_shown) notify_register_dispatch(shown_name, &shown_tok, dispatch_get_main_queue(), ^(int t) { (void)t; shown = 1; });
        double secs = argc > 2 ? atof(argv[2]) : 120;
        // 14.INIX-869: run the LaunchServices lookup and app install before touching FrontBoardServices.
        // sim-launch starts the bridge once lsd checks in com.apple.lsd.mapdb, so lookup and install overlap with
        // SpringBoard's start-up instead of waiting for com.apple.frontboard.systemappservices (~100 s) first.
        // lsd checks com.apple.lsd.mapdb in before its first database exists (cold boot writes it minutes later),
        // so wait until a lookup of SpringBoard's own record through the public LSApplicationRecord succeeds.
        NSDate *end = [NSDate dateWithTimeIntervalSinceNow:600], *t0 = [NSDate date];
        printf("simbridge: lookup start\n");   // 14.INIX-869: the lane's phase marker (scripts/darwinuser/sb865_phases.py)
        Class rec = NSClassFromString(@"LSApplicationRecord");
        SEL init = NSSelectorFromString(@"initWithBundleIdentifier:allowPlaceholder:error:");
        // 14.INIX-813: on tvOS, INIX_BRIDGE_SHELL_ID is com.apple.PineBoard instead of com.apple.springboard
        const char *shell_env = getenv("INIX_BRIDGE_SHELL_ID");
        NSString *shell_id = (shell_env && *shell_env) ? @(shell_env) : @"com.apple.springboard";
        for (;;) {
            id r = nil; NSString *errDesc = nil;
            @autoreleasepool {
                NSError * __autoreleasing e = nil;
                if (rec) {
                    id a = [rec alloc]; NSString *sb = shell_id; BOOL ph = NO; NSError * __autoreleasing *ep = &e;
                    NSInvocation *ri = [NSInvocation invocationWithMethodSignature:[a methodSignatureForSelector:init]];
                    ri.target = a; ri.selector = init; [ri setArgument:&sb atIndex:2]; [ri setArgument:&ph atIndex:3]; [ri setArgument:&ep atIndex:4];
                    [ri invoke]; void *rv = NULL; [ri getReturnValue:&rv]; r = (__bridge id)rv;
                }
                if (!r && e) errDesc = [e.description copy];
            }
            if (r) { printf("simbridge: LaunchServices database ready after %.0f s\n", -[t0 timeIntervalSinceNow]); break; }
            if ([end timeIntervalSinceNow] <= 0) { printf("simbridge: no LaunchServices record of %s in 600 s (%s)\n", shell_id.UTF8String, errDesc.UTF8String ?: "-"); return 1; }
            [NSThread sleepForTimeInterval:1];
        }
        // 14.INIX-813: optional extra apps to install before the primary app (e.g. target app under test before XCTRunner)
        const char *extra = getenv("INIX_BRIDGE_INSTALL_EXTRA");
        if (extra && *extra) {
            for (NSString *p in [@(extra) componentsSeparatedByString:@":"]) {
                if (!p.length) continue;
                if (install_app(p.UTF8String) != 0) return 1;
            }
        }
        if (argc > 3 && install_app(argv[3]) != 0) return 1;
        double ax_wait = fmax(360.0, secs * 0.5);
        if (wait_shown) {
            // An app that opens earlier starts in the background. The open still works after the limit, so this is a note and no failure
            NSDate *s0 = [NSDate date], *send = [NSDate dateWithTimeIntervalSinceNow:ax_wait];
            printf("simbridge: waiting up to %.0f s for %s\n", ax_wait, shown_name);
            while (!shown && [send timeIntervalSinceNow] > 0) [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.2]];
            notify_cancel(shown_tok);
            printf("simbridge: the display %s after %.0f s\n", shown ? "shows the shell" : "does not show the shell", -[s0 timeIntervalSinceNow]);
        }
        if (wait_ax) {
            printf("simbridge: %swaiting up to %.0f s for com.apple.accessibility.loaded\n", install_only ? "install-only mode, " : "", ax_wait);
            NSDate *at0 = [NSDate date];
            NSDate *aend = [NSDate dateWithTimeIntervalSinceNow:ax_wait];
            int probe_ticks = 0;
            BOOL check_sb_ax = [shell_id isEqualToString:@"com.apple.springboard"];
            while (!ax_ready && [aend timeIntervalSinceNow] > 0) {
                [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.2]];
                if (!ax_ready && check_sb_ax && (++probe_ticks % 10 == 0)) {
                    mach_port_t axp = MACH_PORT_NULL;
                    if (bootstrap_look_up(bootstrap_port, "com.apple.accessibility.AXSpringBoardServer", &axp) == KERN_SUCCESS && axp != MACH_PORT_NULL) {
                        mach_port_deallocate(mach_task_self(), axp);
                        printf("simbridge: AXSpringBoardServer ready after %.0f s\n", -[at0 timeIntervalSinceNow]);
                        ax_ready = 1;
                    }
                }
            }
            notify_cancel(ax_tok);
            if (ax_ready) {
                enable_app_accessibility();
                // Do not let the install-only bridge release XCTRunner on the SpringBoard
                // notification alone. The VoiceOver daemon starts in a separate process.
                if (getenv("INIX_BRIDGE_WARM_VOICEOVER") && *getenv("INIX_BRIDGE_WARM_VOICEOVER") &&
                    !warm_voiceover([aend timeIntervalSinceNow])) {
                    fprintf(stderr, "simbridge: VoiceOver did not become ready before the accessibility deadline\n");
                    return 1;
                }
            }
            printf("simbridge: ax_ready=%d after %.0f s%s\n", ax_ready, -[at0 timeIntervalSinceNow], install_only ? ", exiting install-only" : "");
            if (install_only || !ax_ready) return ax_ready ? 0 : 1;
        }
        void *h = dlopen("/System/Library/PrivateFrameworks/FrontBoardServices.framework/FrontBoardServices", RTLD_NOW);
        if (!h) { printf("simbridge: FrontBoardServices: %s\n", dlerror()); return 1; }
        // On the Mac the bridge's first connection to com.apple.frontboard.systemappservices is an orientation observer
        // (SpringBoard: "Received connection: <BSXPC(com.apple.frontboard.systemappservices[pid...])-as(com.apple.frontboard.
        // orientation-observer)>"), and that connection is when SpringBoard bootstraps the bridge's FBProcess ("Asked to bootstrap a new
        // process for handle osservice<com.apple.CoreSimulator.bridge>"), 40 s before the open; it later logs "Registering orientation
        // interest". xctest-oracle run 43615333455. The trusted open is then made "from <FBProcess ...>".
        static id observer;
        Class oc = NSClassFromString(@"FBSOrientationObserver");
        if (oc) {
            observer = [[oc alloc] init];
            SEL sh = NSSelectorFromString(@"setHandler:");
            if ([observer respondsToSelector:sh]) {
                void (^hb)(id) = ^(id update) { (void)update; };
                ((void (*)(id, SEL, id))objc_msgSend)(observer, sh, hb);
            }
            printf("simbridge: orientation observer %s%s\n", observer ? "created" : "failed", [observer respondsToSelector:sh] ? ", handler set" : "");
        } else printf("simbridge: no FBSOrientationObserver class\n");
        Class svc = NSClassFromString(@"FBSOpenApplicationService"), opt = NSClassFromString(@"FBSOpenApplicationOptions");
        if (!svc || !opt) { printf("simbridge: classes missing (service %p options %p)\n", svc, opt); return 1; }
        NSMutableDictionary *d = [NSMutableDictionary dictionary];
        NSString *k;
        if ((k = key(h, "FBSOpenApplicationOptionKeyUnlockDevice"))) d[k] = @YES;
        if ((k = key(h, "FBSOpenApplicationOptionKeyActivateSuspended"))) d[k] = @NO;
        printf("simbridge: options %s\n", d.description.UTF8String);
        id service = [svc performSelector:NSSelectorFromString(@"serviceWithDefaultShellEndpoint")];
        id options = [opt performSelector:NSSelectorFromString(@"optionsWithDictionary:") withObject:d];
        if (!service || !options) { printf("simbridge: service %p options %p\n", service, options); return 1; }
        __block int done = 0, pid = 0; __block NSString *err = nil, *pinfo = nil, *einfo = nil;
        void (^completion)(id, NSError *) = ^(id process, NSError *error) {
            // diagnostic only: what the completion got, printed after the existing lines
            pinfo = [NSString stringWithFormat:@"%@ %@", NSStringFromClass([process class]), process ? [process description] : @"(null)"];
            einfo = [NSString stringWithFormat:@"%@ %ld %@", error ? error.domain : @"(null)", error ? (long)error.code : 0L, error ? [error description] : @"(null)"];
            if (error) err = error.description;
            else if ([process respondsToSelector:NSSelectorFromString(@"pid")]) pid = (int)(intptr_t)[process performSelector:NSSelectorFromString(@"pid")];
            done = 1;
        };
        SEL open = NSSelectorFromString(@"openApplication:withOptions:completion:");
        NSMethodSignature *sig = [service methodSignatureForSelector:open];
        if (!sig) { printf("simbridge: no openApplication:withOptions:completion:\n"); return 1; }
        NSInvocation *inv = [NSInvocation invocationWithMethodSignature:sig];
        inv.target = service; inv.selector = open;
        [inv setArgument:&bid atIndex:2]; [inv setArgument:&options atIndex:3]; [inv setArgument:&completion atIndex:4];
        [inv retainArguments];
        printf("simbridge: open %s\n", argv[1]);
        [inv invoke];
        printf("simbridge: open call returned\n");
        /* the open has a cap of its own, from when it is sent: SpringBoard queues an open that arrives before its Startup transition and
         * answers it after that transition (Mac oracle 43683599094, device B), and under qemu that transition takes many minutes (R3 run 37) */
        NSDate *oend = [NSDate dateWithTimeIntervalSinceNow:3600], *ot0 = [NSDate date];
        while (!done && [oend timeIntervalSinceNow] > 0) [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.2]];
        if (!done) { printf("simbridge: no answer to the open within 3600 s\n"); return 1; }
        printf("simbridge: open answered after %.0f s\n", -[ot0 timeIntervalSinceNow]);
        if (err) { printf("simbridge: open failed: %s\n", err.UTF8String); return 1; }
        printf("simbridge: opened pid %d\n", pid);
        app_opened_pid = pid; app_opened_at = [NSDate date]; app_opened = 1;
        printf("simbridge: open completion process %s error %s\n", pinfo.UTF8String ?: "(null)", einfo.UTF8String ?: "(null)");
        end = [NSDate dateWithTimeIntervalSinceNow:secs];
        while ([end timeIntervalSinceNow] > 0 && (pid <= 0 || kill(pid, 0) == 0)) [NSThread sleepForTimeInterval:1];
        printf("simbridge: %s\n", pid > 0 && kill(pid, 0) != 0 ? "app exited" : "done");
        return 0;
    }
}
