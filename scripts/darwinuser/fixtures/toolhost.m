// 10.INIX-662: a test host for an iOS simulator XCTest bundle without UIKit. UIApplicationMain needs backboardd's display services
// (BKSDisplayServicesStart traps without them), which do not run under dxrun; this host only runs the main run loop, so that
// libXCTestBundleInject can load the bundle into it and XCTest can run it. A hosted XCTest run starts when the host has finished
// launching, so once the run loop turns the host posts the notification UIApplicationMain would post (by name; UIKit is not linked).
// TOOLHOST_NO_LAUNCH_NOTE=1 leaves it out. The same binary is the host on the Mac (oracle662.sh).
#import <Foundation/Foundation.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    @autoreleasepool {
        fprintf(stderr, "toolhost: %s started\n", [[[NSBundle mainBundle] bundleIdentifier] UTF8String] ?: "(no bundle)");
        if (!getenv("TOOLHOST_NO_LAUNCH_NOTE"))
            dispatch_async(dispatch_get_main_queue(), ^{
                fprintf(stderr, "toolhost: posting UIApplicationDidFinishLaunchingNotification\n");
                [[NSNotificationCenter defaultCenter] postNotificationName:@"UIApplicationDidFinishLaunchingNotification" object:nil];
            });
        CFRunLoopRun();
    }
    return 0;
}
