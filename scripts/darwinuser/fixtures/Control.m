#import <XCTest/XCTest.h>
#include <TargetConditionals.h>
#if TARGET_OS_WATCH
#import <WatchKit/WatchKit.h>  // 10.INIX-674: watchOS has no UIDevice; WKInterfaceDevice answers the same questions
#else
#import <UIKit/UIDevice.h>
#endif
#import <sys/sysctl.h>
#include <dlfcn.h>
@interface Control : XCTestCase
@end
@implementation Control
- (void)testPasses { XCTAssertEqual(2 + 2, 4); }
- (void)testFailsOnPurpose { XCTAssertEqual(2 + 2, 5, @"negative control"); }
- (void)testIsTheSimulatorRuntime {
    XCTAssertEqual(TARGET_OS_SIMULATOR, 1);
    NSOperatingSystemVersion v = [NSProcessInfo processInfo].operatingSystemVersion;
    XCTAssertEqual(v.majorVersion, 27);
    Dl_info i; dladdr((__bridge void *)[NSObject class], &i);
    dprintf(2, "probe: operatingSystemVersionString=%s\n", [NSProcessInfo processInfo].operatingSystemVersionString.UTF8String);
    dprintf(2, "probe: NSObject image=%s\n", i.dli_fname);
#if TARGET_OS_WATCH
    WKInterfaceDevice *d = [WKInterfaceDevice currentDevice];
    dprintf(2, "probe: WKInterfaceDevice %s %s %s\n", d.systemName.UTF8String, d.systemVersion.UTF8String, d.model.UTF8String);
#else
    UIDevice *d = [UIDevice currentDevice];
    dprintf(2, "probe: UIDevice %s %s %s\n", d.systemName.UTF8String, d.systemVersion.UTF8String, d.model.UTF8String);
#endif
#if TARGET_OS_WATCH
    XCTAssertEqualObjects(d.systemName, @"watchOS");  // 10.INIX-674
#elif TARGET_OS_VISION
    XCTAssertEqualObjects(d.systemName, @"visionOS");  // 10.INIX-674
#elif TARGET_OS_TV
    XCTAssertEqualObjects(d.systemName, @"tvOS");  // 10.INIX-673: the same control, built for the tvOS simulator
#else
    XCTAssertEqualObjects(d.systemName, @"iOS");
#endif
}
@end
