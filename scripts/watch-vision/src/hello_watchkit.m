#import <Foundation/Foundation.h>
#import <WatchKit/WatchKit.h>
int main(void) { @autoreleasepool { NSLog(@"%@", [[WKInterfaceDevice currentDevice] systemVersion]); } return 0; }
