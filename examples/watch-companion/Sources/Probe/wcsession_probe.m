#import <Foundation/Foundation.h>
#import <WatchConnectivity/WatchConnectivity.h>

// Objective-C message sends to WatchConnectivity. clang turns each into an objc_msgSend$<selector> stub call when -mlinker-version is 811.2 or newer;
// ld64.lld cannot synthesise those for arm64_32, so this object is compiled with the INIX-140 flags (scripts/lib/objc_stubs.py).
__attribute__((used)) BOOL inix_wcsession_probe(void) {
    if (![WCSession isSupported]) return NO;
    WCSession *s = [WCSession defaultSession];
    NSDictionary *d = @{@"v": @1, @"kind": @"ping"};
    [s updateApplicationContext:d error:nil];
    return s.activationState == WCSessionActivationStateNotActivated;
}
