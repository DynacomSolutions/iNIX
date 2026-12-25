/* mo-jd0wzg: linked into the test bundles of the lanes vo789 and xcuitest787, so that XCTest waits long enough for a slow device.
 *
 * XCTest gives up after 60 s in two places:
 *   - +[XCTRunnerDaemonSession sharedSession] waits for the first answer of testmanagerd, which launchd starts on demand. After 60 s it throws,
 *     and no test runs ("Timed out while initiating daemon session"). On slow nodes this has failed five jobs of the lanes. The 60 is a constant
 *     in its call of -[XCTFuture initWithTimeout:promise:].
 *   - XCUIAutomation waits for the app to start, for its automation session and until it is idle. This limit is a user default of XCTest,
 *     XCUIApplicationStateTimeout, also 60 s. An automation session has taken 49 s in a green run. When it is late, the test goes on without it.
 * Every wait still ends when the answer is there, so a good run takes no longer, and nothing is tried a second time.
 *
 * XCTest loads the bundle before it waits for the session, so a constructor is early enough.
 * The lane gives the limit in seconds, a part of its own time limit: -DXCUITEST787_LIMIT=SECONDS.
 */
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>

@interface NSObject (XCTRunnerDaemonSession)
+ (id)sharedSessionPromiseAndImplicitlyInitiateSession:(BOOL)initiate;
@end

static Class session;
static id (*init_future)(id self, SEL cmd, double seconds, id promise);

static id init_future_of_session(id self, SEL cmd, double seconds, id promise)
{
    // NO: only name the promise. The wait stays Apple's, one future and one wait, and so does the error at its end.
    if (promise == [session sharedSessionPromiseAndImplicitlyInitiateSession:NO]) seconds = XCUITEST787_LIMIT;
    return init_future(self, cmd, seconds, promise);
}

__attribute__((constructor)) static void set_limits(void)
{
    session = objc_getClass("XCTRunnerDaemonSession");
    Method init = class_getInstanceMethod(objc_getClass("XCTFuture"), sel_registerName("initWithTimeout:promise:"));
    if (!init || !class_getClassMethod(session, @selector(sharedSessionPromiseAndImplicitlyInitiateSession:))) {
        fprintf(stderr, "xcuitest787 limits: this XCTest has other methods, so its 60 s limits would come back. Adapt xcuitest787_limits.m.\n");
        abort();
    }
    // First the old method, then the new one: a session thread of XCTest can call it at any time.
    init_future = (id (*)(id, SEL, double, id))method_getImplementation(init);
    method_setImplementation(init, (IMP)init_future_of_session);
    @autoreleasepool {
        [NSUserDefaults.standardUserDefaults registerDefaults:@{ @"XCUIApplicationStateTimeout" : @(XCUITEST787_LIMIT) }];
    }
    fprintf(stderr, "xcuitest787 limits: XCTest waits up to %d s for testmanagerd and for the app\n", XCUITEST787_LIMIT);
}

/* For a test that reads or touches the app. Call it when the app has started: the first setter also tells testmanagerd, so it needs the session.
 *   - A snapshot of the app has 60 s. The app answers when its main thread is free, and it first loads its accessibility code there. This took
 *     56 s in a slow run. A snapshot that is late fails the test, in waitForExistence too.
 *   - A touch has 30 s until testmanagerd confirms it. This took 9 s. */
void xcuitest787_set_request_limits(void)
{
    const char *setters[] = { "_XCTSetAXIPCTimeout", "_XCTSetEventConfirmationTimeout" };
    for (int i = 0; i < 2; i++) {
        void (*set)(double) = (void (*)(double))dlsym(RTLD_DEFAULT, setters[i]);
        if (!set) {
            fprintf(stderr, "xcuitest787 limits: this XCTest has no %s, so its limit would come back. Adapt xcuitest787_limits.m.\n", setters[i]);
            abort();
        }
        set(XCUITEST787_LIMIT);
    }
    fprintf(stderr, "xcuitest787 limits: XCTest waits up to %d s for a snapshot of the app and for a touch\n", XCUITEST787_LIMIT);
}
