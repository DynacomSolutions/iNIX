// mo-4zvmmv: uiready.m and gazed.m without XCTest and without a device: classes with the names and methods of XCTest and of the render server's client. This
// program also starts itself in the place of gazed.
//   build.sh --selftest OUT; sh simrun.sh 60 OUT      exit 0 when every check passes (watchvision_linux.sh runs it)
#define main gazed_main
#import "gazed.m"
#undef main
#import "uiready.m"
#include <sys/wait.h>

// The file FRONT holds the process in front, or "end" for a render server that gives an error
@interface RSSApplicationService : NSObject
- (int)gazedApplicationPIDWithError:(NSError **)error;
@end
@implementation RSSApplicationService
- (int)gazedApplicationPIDWithError:(NSError **)error
{
    NSString *s = [NSString stringWithContentsOfFile:@(getenv("FRONT")) encoding:NSUTF8StringEncoding error:nil];
    if ([s isEqualToString:@"end"]) *error = [NSError errorWithDomain:@"selftest" code:1 userInfo:nil];
    return s.intValue;
}
@end

static int waits, starts; static BOOL got_animations, got_before; static id got_url;
@interface XCUIApplicationProcess : NSObject
@property int processID;
- (void)waitForQuiescenceIncludingAnimationsIdle:(BOOL)animations isPreEvent:(BOOL)before;
@end
@implementation XCUIApplicationProcess
- (void)waitForQuiescenceIncludingAnimationsIdle:(BOOL)animations isPreEvent:(BOOL)before { waits++; got_animations = animations; got_before = before; }
@end
@interface XCUIApplication : XCUIApplicationProcess
- (void)launch;
- (void)activate;
- (void)openURL:(NSURL *)url;
@end
@implementation XCUIApplication
- (void)launch { starts++; }
- (void)activate { starts++; }
- (void)openURL:(NSURL *)url { starts++; got_url = url; }
@end

static int failures, checks;
static void check(const char *what, BOOL ok) { checks++; if (!ok) { failures++; fprintf(stderr, "FAIL %s\n", what); } }
static XCUIApplication *app(int pid) { XCUIApplication *a = [XCUIApplication new]; a.processID = pid; return a; }
static const char *front_file;
static void front(int pid) { [(pid < 0 ? @"end" : @(pid).stringValue) writeToFile:@(front_file) atomically:YES encoding:NSUTF8StringEncoding error:nil]; }
// Sends one event (or only the wait after one) to PID. FIRST is in front before it, and THEN from half a second later. Returns the seconds of the wait.
static double event(int pid, BOOL before, int first, int then)
{
    waits = 0; front(first);
    for (int i = 0; i < 100 && reports >= 0 && in_front != first; i++) { usleep(100000); read_reports(); }
    if (then != first) [NSTimer scheduledTimerWithTimeInterval:0.5 repeats:NO block:^(NSTimer *t) { (void)t; front(then); }];
    NSDate *start = [NSDate date];
    [app(pid) waitForQuiescenceIncludingAnimationsIdle:YES isPreEvent:before];
    return -[start timeIntervalSinceNow];
}

int main(int argc, char **argv)
{
    (void)argc;
    if (getenv("FRONT")) return getenv("DYLD_INSERT_LIBRARIES") ? 3 : gazed_main();
    @autoreleasepool {
        front_file = strdup([NSTemporaryDirectory() stringByAppendingPathComponent:[NSString stringWithFormat:@"uiready-front.%d", getpid()]].fileSystemRepresentation);
        setenv("FRONT", front_file, 1); setenv("INIX_UIREADY_GAZED", argv[0], 1); setenv("INIX_UIREADY_LIMIT", "10", 1); setenv("DYLD_INSERT_LIBRARIES", "/nowhere/runner.dylib", 1);

        double s = event(7, YES, 0, 0);
        check("an app that the test did not start has no wait (the shell)", waits == 1 && s < 4 && reports < 0);
        [app(7) launch]; [app(8) activate]; [app(9) openURL:[NSURL URLWithString:@"probe:x"]]; [app(0) launch];
        check("launch, activate and openURL: still do their work", starts == 4 && [[got_url absoluteString] isEqualToString:@"probe:x"]);
        check("a start that failed is not an app", started.count == 3);
        s = event(7, NO, 0, 0);
        check("the wait after an event is XCTest's own", waits == 1 && got_animations && !got_before && s < 4 && reports < 0);
        s = event(7, YES, 0, 7);
        check("an event waits until the window of the app is in front, and the run loop goes on", waits == 1 && got_animations && got_before && s >= 0.3 && s < 8);
        s = event(7, YES, 7, 7);
        check("a window that is in front needs no wait", waits == 1 && s < 1);
        s = event(7, YES, 5, 7);
        check("an event waits again when another app is in front", waits == 1 && s >= 0.3 && s < 2);
        s = event(8, YES, 7, 8);
        check("an activated app has the wait too", waits == 1 && s >= 0.3 && s < 8);
        s = event(9, YES, 8, 9);
        check("so has an app that opened a URL", waits == 1 && s >= 0.3 && s < 8);
        s = event(9, YES, 5, 5);
        check("a covered window has a fifth of the limit", waits == 1 && s >= 2 && s < 8);
        s = event(9, YES, 5, 5);
        check("after the limit the events of an app do not wait", waits == 1 && s < 1);
        s = event(7, YES, 5, 5);
        check("a window that does not come has the whole limit", waits == 1 && s >= 10);

        int status = 0;
        s = event(8, YES, -1, -1);
        check("the test goes on when gazed has ended", waits == 1 && s < 8 && reports < 0);
        check("an error of the render server ends gazed", wait(&status) > 0 && WIFEXITED(status) && WEXITSTATUS(status) == 1);
        front(5); start_gazed(); close(reports); reports = -1;
        check("gazed ends when nobody reads its output", wait(&status) > 0 && WIFEXITED(status) && WEXITSTATUS(status) == 0);
        setenv("INIX_UIREADY_GAZED", "/nowhere/gazed", 1); start_gazed(); [app(6) launch];
        s = event(6, YES, 5, 5);
        check("the test goes on without gazed", waits == 1 && s < 4 && reports < 0);
        unlink(front_file);
    }
    fprintf(stderr, "uiready selftest: %s (%d/%d)\n", failures ? "FAIL" : "ok", checks - failures, checks);
    return failures ? 1 : 0;
}
