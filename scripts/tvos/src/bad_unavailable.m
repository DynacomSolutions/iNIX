#import <UIKit/UIKit.h>
// batteryLevel is API_UNAVAILABLE(tvos): must not compile for tvOS.
float f(void) { return UIDevice.currentDevice.batteryLevel; }
