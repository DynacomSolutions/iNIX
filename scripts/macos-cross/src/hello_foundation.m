#import <Foundation/Foundation.h>
int main(void) {
  @autoreleasepool {
    NSLog(@"hello from Objective-C %@", [[NSProcessInfo processInfo] operatingSystemVersionString]);
  }
  return 0;
}
