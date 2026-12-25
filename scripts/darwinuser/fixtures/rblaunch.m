/* 10.INIX-738 (render plan R2): launch an app through runningboardd, as FrontBoard does on the Mac (RBSLaunchRequest), so runningboardd
 * submits the app's launchd job and knows the process as app<BUNDLE_ID>. Built for the iOS simulator; started as a client of lshost beside
 * runningboardd (scripts/darwinuser/simlaunch.py).
 *   rblaunch BUNDLE_ID EXECUTABLE [WAIT]    print the handle or the error, then wait WAIT seconds (default 30) and exit 0, or 1 on an error
 * Only class and selector names are used, through the Objective-C runtime. */
#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <objc/message.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

#define MSG(ret, ...) ((ret (*)(__VA_ARGS__))objc_msgSend)

static const char *d(id o) { return o ? [[[o description] stringByReplacingOccurrencesOfString:@"\n" withString:@" "] UTF8String] : "(nil)"; }

int main(int argc, char **argv)
{
    @autoreleasepool {
        /* one write per line: the log is shared with lshost, and an unbuffered printf of a long line went out in pieces with lshost's lines between */
        static char obuf[1 << 16]; setvbuf(stdout, obuf, _IOLBF, sizeof obuf);
        if (argc < 3) { fprintf(stderr, "usage: rblaunch BUNDLE_ID EXECUTABLE [WAIT]\n"); return 2; }
        NSString *bid = @(argv[1]), *exe = @(argv[2]);
        int wait = argc > 3 ? atoi(argv[3]) : 30;
        if (!dlopen("/System/Library/PrivateFrameworks/RunningBoardServices.framework/RunningBoardServices", RTLD_NOW)) { printf("rblaunch: %s\n", dlerror()); return 1; }
        id identity = MSG(id, id, SEL, id)((id)NSClassFromString(@"RBSProcessIdentity"), sel_registerName("identityForEmbeddedApplicationIdentifier:"), bid);
        printf("rblaunch: identity %s\n", d(identity));
        id ctx = MSG(id, id, SEL, id)((id)NSClassFromString(@"RBSLaunchContext"), sel_registerName("contextWithIdentity:"), identity);
        MSG(void, id, SEL, id)(ctx, sel_registerName("setExplanation:"), @"iNIX sim-launch");
        MSG(void, id, SEL, id)(ctx, sel_registerName("setBundleIdentifier:"), bid);
        MSG(void, id, SEL, id)(ctx, sel_registerName("_setOverrideExecutablePath:"), exe);
        id req = MSG(id, id, SEL, id)([NSClassFromString(@"RBSLaunchRequest") alloc], sel_registerName("initWithContext:"), ctx);
        id handle = nil;
        NSError *err = nil;
        BOOL ok = MSG(BOOL, id, SEL, id *, NSError **)(req, sel_registerName("execute:error:"), &handle, &err);
        printf("rblaunch: execute %s handle %s error %s\n", ok ? "ok" : "failed", d(handle), err ? d(err) : "none");
        fprintf(stderr, "rblaunch: done\n");
        sleep(wait);
        return ok ? 0 : 1;
    }
}
