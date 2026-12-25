#import <Foundation/Foundation.h>
#import <AppKit/AppKit.h>

__attribute__((visibility("default")))
id probe_framework_api(void) {
    @autoreleasepool {
        NSDate *date = [NSDate date];
        id frameworkObject = [NSApplication sharedApplication];
        return frameworkObject ? date : nil;
    }
}
