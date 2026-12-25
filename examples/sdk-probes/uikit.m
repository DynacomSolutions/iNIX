#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>

__attribute__((visibility("default")))
id probe_framework_api(void) {
    @autoreleasepool {
        NSDate *date = [NSDate date];
        id frameworkObject = [UIDevice currentDevice];
        return frameworkObject ? date : nil;
    }
}
