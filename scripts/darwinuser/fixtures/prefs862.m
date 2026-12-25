/* 10.INIX-862: a live preference change reaches another process of the simulated device, as on the Mac (cfprefsd).
 *   prefs862 [SECONDS]  observes KEY of the suite uk.co.dynacom.inix.prefs862.shared through NSUserDefaults key-value observing, starts itself
 *                       as a second process ("write") with posix_spawn (so it shares this process's bootstrap port and HOME), and waits
 *                       up to SECONDS (default 120) for the change notification; then reads the value again.
 *   prefs862 write      sets KEY to a fresh value in that suite and synchronizes, as CoreSimulatorBridge sets SpringBoard's
 *                       SBSuppressDynamicIslandCompletely for `simctl io screenshot` (R3 58s).
 * Lines (stderr, unbuffered; the Mac record is compared line by line, values and pids masked by prefs862_eq.py):
 *   prefs862: start value=<absent|V>       before the write
 *   prefs862: writer synchronize=<0|1> readback=<V>
 *   prefs862: writer exit=<status>
 *   prefs862: notified value=<V>           the observer was called with the new value (or "prefs862: no notification")
 *   prefs862: final value=<V>              read again after the notification or the time limit
 *   prefs862: PASS | FAIL (<what>)         PASS when notified, and the final value is the written one
 * On Linux before 10.INIX-862 every device process runs with __CFPREFERENCES_AVOID_DAEMON=1 and no cfprefsd: the write goes straight
 * to the plist file and the observer is never called. */
#import <Foundation/Foundation.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
#include <mach-o/dyld.h>
extern char **environ;

static NSString *const kSuite = @"uk.co.dynacom.inix.prefs862.shared";  /* not the app's bundle ID: NSUserDefaults refuses a suite named after it */
static NSString *const kKey = @"Prefs862Value";

static void say(NSString *fmt, ...)
{
    va_list a; va_start(a, fmt);
    NSString *s = [[NSString alloc] initWithFormat:fmt arguments:a];
    va_end(a);
    fprintf(stderr, "prefs862: %s\n", s.UTF8String);
}
static NSString *show(id v) { return v ? [v description] : @"absent"; }

@interface Watch : NSObject
@property (atomic, copy) NSString *seen;
@end
@implementation Watch
- (void)observeValueForKeyPath:(NSString *)path ofObject:(id)obj change:(NSDictionary *)change context:(void *)ctx
{
    id v = change[NSKeyValueChangeNewKey];
    if ([v isKindOfClass:[NSNull class]]) v = nil;
    if (!self.seen && v) { self.seen = [v description]; say(@"notified value=%@", self.seen); }
}
@end

static int writer(void)
{
    NSUserDefaults *d = [[NSUserDefaults alloc] initWithSuiteName:kSuite];
    NSString *v = [NSString stringWithFormat:@"v-%d", (int)getpid()];
    [d setObject:v forKey:kKey];
    Boolean ok = CFPreferencesAppSynchronize((__bridge CFStringRef)kSuite);
    say(@"writer synchronize=%d readback=%@", (int)ok, show([d objectForKey:kKey]));
    printf("%s\n", v.UTF8String); fflush(stdout);   /* the value, for the parent (a pipe) */
    return 0;
}

int main(int argc, char **argv)
{
    @autoreleasepool {
        setvbuf(stderr, NULL, _IONBF, 0);
        if (argc > 1 && !strcmp(argv[1], "write")) return writer();
        int limit = argc > 1 ? atoi(argv[1]) : 120;
        if (limit <= 0) limit = 120;
        NSUserDefaults *d = [[NSUserDefaults alloc] initWithSuiteName:kSuite];
        [d removeObjectForKey:kKey];
        CFPreferencesAppSynchronize((__bridge CFStringRef)kSuite);
        say(@"start value=%@", show([d objectForKey:kKey]));
        Watch *w = [Watch new];
        [d addObserver:w forKeyPath:kKey options:NSKeyValueObservingOptionNew context:NULL];

        int pfd[2]; pipe(pfd);
        posix_spawn_file_actions_t fa; posix_spawn_file_actions_init(&fa);
        posix_spawn_file_actions_adddup2(&fa, pfd[1], 1);
        posix_spawn_file_actions_addclose(&fa, pfd[0]);
        char self[4096]; uint32_t sz = sizeof self;
        if (_NSGetExecutablePath(self, &sz)) snprintf(self, sizeof self, "%s", argv[0]);
        char *av[] = { self, "write", NULL };
        pid_t pid = 0;
        int e = posix_spawn(&pid, self, &fa, NULL, av, environ);
        close(pfd[1]);
        if (e) { say(@"FAIL (posix_spawn %d)", e); return 1; }
        char buf[128] = {0}; ssize_t n = read(pfd[0], buf, sizeof buf - 1); close(pfd[0]);
        if (n > 0 && buf[n - 1] == '\n') buf[n - 1] = 0;
        NSString *want = @(buf);
        int st = 0; waitpid(pid, &st, 0);
        say(@"writer exit=%d", st);

        NSDate *end = [NSDate dateWithTimeIntervalSinceNow:limit];
        while (!w.seen && [end timeIntervalSinceNow] > 0)
            [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.25]];
        if (!w.seen) say(@"no notification");
        [d removeObserver:w forKeyPath:kKey];
        CFPreferencesAppSynchronize((__bridge CFStringRef)kSuite);
        NSString *fin = show([d objectForKey:kKey]);
        say(@"final value=%@", fin);
        BOOL pass = w.seen && [w.seen isEqualToString:want] && [fin isEqualToString:want];
        if (pass) say(@"PASS");
        else say(@"FAIL (%@)", !w.seen ? @"no notification" : ![w.seen isEqualToString:want] ? @"notified with another value" : @"final value differs");
        /* tidy: the suite's key goes again, so a second run starts from absent */
        [d removeObjectForKey:kKey]; CFPreferencesAppSynchronize((__bridge CFStringRef)kSuite);
        return pass ? 0 : 1;
    }
}
