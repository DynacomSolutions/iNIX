// mo-4zvmmv: which app does the user of the visionOS device look at? This program writes the process of that app, or 0 for none, and a new line for each change.
// The render server (backboardd) answers the question once for each frame that it draws. The program ends when nobody reads its output any more, or when the
// render server gives an error (the reason goes to the error output). uiready.m starts it.
// The render server answers a program that has the entitlement com.apple.realitysimulation.apps (entitlements.plist); a text in AXRuntime names it. The
// class and the selector are in the Objective-C metadata of RealitySimulationServices.
#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <objc/message.h>
#include <poll.h>

int main(void)
{
    @autoreleasepool {
        dlopen("/System/Library/PrivateFrameworks/RealitySimulationServices.framework/RealitySimulationServices", RTLD_NOW);
        id service = [[NSClassFromString(@"RSSApplicationService") alloc] init];
        SEL ask = NSSelectorFromString(@"gazedApplicationPIDWithError:");
        if (![service respondsToSelector:ask]) { fprintf(stderr, "gazed: this runtime does not say which app the user looks at\n"); return 1; }
        int last = -1;
        // the pause between two questions ends early when the reader is gone
        for (struct pollfd output = {1, 0, 0}; poll(&output, 1, 100) == 0;) @autoreleasepool {
            NSError *__autoreleasing error = nil;
            int pid = ((int (*)(id, SEL, NSError *__autoreleasing *))objc_msgSend)(service, ask, &error);
            if (error) { fprintf(stderr, "gazed: %s\n", error.description.UTF8String); return 1; }
            if (pid != last) { printf("%d\n", pid); fflush(stdout); }
            last = pid;
        }
    }
    return 0;
}
