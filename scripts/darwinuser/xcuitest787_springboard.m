/* mo-jd0wzg: loaded into SpringBoard by the iOS lanes vo789 and xcuitest787, so that SpringBoard does not abort in the boot by chance.
 *
 * In every boot SpringBoard asks backboardd for the proximity sensor (BKHIDUISensorService). The simulator's backboardd declares this service, but has
 * nothing that listens for it, so it refuses the connection. SpringBoard goes on without the service, with one exception: directly after -activate it
 * asserts that the connection has a remote target ("we must have a remote target", -[_BKSHIDUISensorOverseer _server]). The target is nil as soon as
 * the refusal is there. In a measured boot that was only about 1 ms after the check. When the main thread loses its CPU at that place, SpringBoard
 * aborts, and no test runs.
 *
 * So for this one service a target that is nil becomes an object that answers nil to every message. That is what SpringBoard gets from the nil target
 * that it reads a moment later. Nothing waits here, and nothing is tried a second time.
 */
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <stdio.h>
#include <stdlib.h>

@interface NSObject (BSServiceConnection)
- (NSString *)service;
- (id)remoteTarget;
@end

@interface InixRefusedService : NSObject
@end

static id answer_nil(id self, SEL cmd) { return nil; }

@implementation InixRefusedService
+ (BOOL)resolveInstanceMethod:(SEL)selector { return class_addMethod(self, selector, (IMP)answer_nil, "@@:"); }
@end

static id refused;
static id (*remote_target)(id self, SEL cmd);

static id remote_target_or_refused(id self, SEL cmd)
{
    id target = remote_target(self, cmd);
    if (target || ![[self service] isEqualToString:@"BKHIDUISensorService"]) return target;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ fprintf(stderr, "xcuitest787 springboard: BKHIDUISensorService is refused, SpringBoard goes on without it\n"); });
    return refused;
}

__attribute__((constructor)) static void keep_springboard_alive(void)
{
    Class connection = objc_getClass("BSServiceConnection");
    Method target = class_getInstanceMethod(connection, @selector(remoteTarget));
    if (!target || !class_getInstanceMethod(connection, @selector(service))) {
        fprintf(stderr, "xcuitest787 springboard: this BoardServices has other methods, so SpringBoard could abort by chance. Adapt xcuitest787_springboard.m.\n");
        abort();
    }
    refused = [InixRefusedService new];
    remote_target = (id (*)(id, SEL))method_getImplementation(target);
    method_setImplementation(target, (IMP)remote_target_or_refused);
}
