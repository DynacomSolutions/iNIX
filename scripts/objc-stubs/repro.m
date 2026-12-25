// INIX-140 minimal reproducer: any message send makes clang emit objc_msgSend$stringByAppendingString: when -mlinker-version is 811.2 or newer.
#import <Foundation/Foundation.h>
int main(void) { @autoreleasepool { NSLog(@"%@", [@"x" stringByAppendingString:@"y"]); } return 0; }
