#import <Foundation/Foundation.h>

__attribute__((visibility("default")))
id probe_foundation_api(void) {
    @autoreleasepool { return [NSDate date]; }
}
