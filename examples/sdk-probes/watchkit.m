#import <Foundation/Foundation.h>
#import <WatchKit/WatchKit.h>

__attribute__((visibility("default")))
id probe_framework_api(void) {
    @autoreleasepool {
        NSDate *date = [NSDate date];
        id frameworkObject = [WKInterfaceDevice currentDevice];
        return frameworkObject ? date : nil;
    }
}
