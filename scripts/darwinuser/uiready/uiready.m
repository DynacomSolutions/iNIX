// mo-4zvmmv: a UI test on the visionOS device sends an event to an app only when the window of the app can take it. xcuitest_run.py inserts this library into the
// test runner, and into no other process.
// Before each event XCTest waits until the main thread of the app is idle. On a Mac the window is on the screen by then. In visionOS the render server finds
// the receiver of a touch in the scene that it has drawn, and here a frame can take some seconds. So a new window can come into that scene after its app is
// idle, and a touch before that goes to what is there, the hand menu of the shell. For an app that the test has started, XCTest's wait before an event
// therefore also waits for the window: the render server says which app the user looks at, and the user of a simulator looks straight ahead, where the window
// opens. The render server tells this only a program with an entitlement, which a test runner does not have, so a program of its own asks (gazed.m).
// launch, activate and openURL: are public. The name of XCTest's wait comes from WebDriverAgent's published source and from the Objective-C metadata.
//   INIX_UIREADY_GAZED   the program gazed
//   INIX_UIREADY_LIMIT   seconds to wait for the window of a new app (default 600: the first pictures need minutes while the host compiles their shaders), and
//                        a fifth of that for a window that was in front before, because an alert that the test must answer can cover it. After that the
//                        test goes on, and the events of that app do not wait any more.
#import <Foundation/Foundation.h>
#include <fcntl.h>
#include <objc/message.h>
#include <objc/runtime.h>
#include <spawn.h>
#include <unistd.h>

extern char **environ;
static NSMutableSet *started;             // the processes that the test has started
static int reports = -1, in_front = -1;   // the output of gazed, and its newest line: the process that the user looks at

static void start_gazed(void)
{
    const char *program = getenv("INIX_UIREADY_GAZED");
    int ends[2], n = 0, count = 0;
    if (!program || pipe(ends)) return;
    // gazed gets none of the libraries and search paths of the runner
    while (environ[count]) count++;
    char **env = calloc(count + 1, sizeof *env);
    for (int i = 0; i < count; i++)
        if (strncmp(environ[i], "DYLD_", 5) || !strncmp(environ[i], "DYLD_ROOT_PATH=", 15)) env[n++] = environ[i];
    posix_spawn_file_actions_t io;
    posix_spawn_file_actions_init(&io);
    posix_spawn_file_actions_adddup2(&io, ends[1], STDOUT_FILENO);
    posix_spawn_file_actions_addclose(&io, ends[0]);
    posix_spawn_file_actions_addclose(&io, ends[1]);
    pid_t pid;
    int err = posix_spawn(&pid, program, &io, NULL, (char *[]){(char *)program, NULL}, env);
    posix_spawn_file_actions_destroy(&io);
    free(env);
    close(ends[1]);
    if (err) { fprintf(stderr, "uiready: %s did not start: %s\n", program, strerror(err)); close(ends[0]); return; }
    fcntl(ends[0], F_SETFD, FD_CLOEXEC);
    fcntl(ends[0], F_SETFL, O_NONBLOCK);
    reports = ends[0];
}

static void read_reports(void)
{
    static char line[32]; static size_t n;
    ssize_t got = -1;
    while (reports >= 0 && (got = read(reports, line + n, 1)) == 1) {
        if (line[n] == '\n') { line[n] = 0; in_front = atoi(line); n = 0; }
        else if (n < sizeof line - 1) n++;
    }
    if (got == 0) { close(reports); reports = in_front = -1; }   // gazed has ended
}

static void wait_for_window(NSNumber *process)
{
    static BOOL asked; static int last;
    if (![started containsObject:process]) return;
    if (!asked) { asked = YES; start_gazed(); }
    int pid = process.intValue;
    const char *limit = getenv("INIX_UIREADY_LIMIT");
    NSDate *start = [NSDate date], *end = [start dateByAddingTimeInterval:(limit ? atof(limit) : 600) / (last == pid ? 5 : 1)];
    read_reports();
    if (in_front == pid && last == pid) return;
    if (in_front != pid) fprintf(stderr, "uiready: the window of process %d is not in front yet, the event waits\n", pid);
    while (in_front != pid && reports >= 0 && [end timeIntervalSinceNow] > 0) {
        // XCTest works with the run loop of the thread, so this does not block it. A run loop without sources returns NO at once
        if (![[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.1]]) usleep(100000);
        read_reports();
    }
    double seconds = -[start timeIntervalSinceNow];
    if (in_front == pid) { last = pid; fprintf(stderr, "uiready: the window of process %d is in front after %.1f s\n", pid, seconds); return; }
    [started removeObject:process];
    const char *why = reports < 0 ? "the render server does not say what is in front" : "no window";
    fprintf(stderr, "uiready: %s after %.1f s, so the events of process %d do not wait for its window\n", why, seconds, pid);
}

static NSNumber *process_id(id app) { return @(((int (*)(id, SEL))objc_msgSend)(app, sel_registerName("processID"))); }

static void (*wait_until_idle)(id, SEL, BOOL, BOOL);
static void wait_until_ready(id self, SEL name, BOOL animations, BOOL before_event)
{
    if (before_event) wait_for_window(process_id(self));
    wait_until_idle(self, name, animations, before_event);
}

static void replace(Class class, const char *name, IMP (^make)(IMP original))
{
    Method method = class_getInstanceMethod(class, sel_registerName(name));
    if (method) method_setImplementation(method, make(method_getImplementation(method)));
    else fprintf(stderr, "uiready: this XCTest has no -[%s %s], so events do not wait for the window\n", class ? class_getName(class) : "?", name);
}

__attribute__((constructor)) static void install(void)
{
    started = [NSMutableSet set];
    replace(objc_getClass("XCUIApplicationProcess"), "waitForQuiescenceIncludingAnimationsIdle:isPreEvent:", ^(IMP original) {
        wait_until_idle = (void (*)(id, SEL, BOOL, BOOL))original;
        return (IMP)wait_until_ready;
    });
    Class app = objc_getClass("XCUIApplication");
    for (NSString *name in @[@"launch", @"activate", @"openURL:"]) {
        SEL selector = NSSelectorFromString(name);
        replace(app, name.UTF8String, ^(IMP original) {
            return imp_implementationWithBlock(^(id self, void *url) {   // launch and activate have no argument: this one is then no object, and they do not read it
                ((void (*)(id, SEL, void *))original)(self, selector, url);
                NSNumber *process = process_id(self);
                if (process.intValue > 0) [started addObject:process];
            });
        });
    }
}
