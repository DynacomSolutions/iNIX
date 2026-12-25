/* 10.INIX-661: the NSLog / os_log gate fixture. A trivial iOS-simulator program that logs one NSLog
 * line and one os_log line, with fprintf markers around them. Under dxrun the markers print but the
 * log lines do not, until csops(CS_OPS_ENTITLEMENTS_BLOB) stops returning ENOENT and logd_sim is
 * reachable. Built for the simulator (arm64-apple-ios-simulator) and run under scripts/darwinuser/simrun.sh,
 * and compiled the same way on the Mac oracle (scripts/darwinuser/oracle661.sh) with simctl spawn. */
#import <Foundation/Foundation.h>
#include <os/log.h>
#include <stdio.h>

int main(int argc, char **argv)
{
    (void)argc; (void)argv;
    @autoreleasepool {
        fprintf(stderr, "before\n");
        NSLog(@"nslog-661: hello %d", 42);
        os_log(OS_LOG_DEFAULT, "oslog-661: %{public}s", "world");
        fprintf(stderr, "after\n");
    }
    return 0;
}
