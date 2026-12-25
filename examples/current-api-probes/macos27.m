#import <AppKit/AppKit.h>

API_AVAILABLE(macos(27.0))
NSViewCornerRadius *iNIXMacOS27CornerRadiusCanary(void) {
    NSViewCornerRadius *fixed = [NSViewCornerRadius fixedRadius:12.0];
    NSViewCornerRadius *adaptive = [NSViewCornerRadius containerConcentricRadiusWithMinimum:8.0];
    return fixed ?: adaptive;
}
