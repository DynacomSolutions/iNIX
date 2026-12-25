#import <Foundation/Foundation.h>
#if TARGET_OS_OSX
#import <AppKit/AppKit.h>
#else
#import <UIKit/UIKit.h>
#endif

extern int inix_canary_swift64_module_selector(void);
extern int inix_canary_swift64_any_apple_os(void);
extern int inix_canary_system_stat(void);

// API canary (INIX-003 row uikit-nstexttable): -[NSTextBlock setWidth:type:forLayer:rectEdge:] is API_AVAILABLE(27.0) on all five platforms.
int inix_canary_objc_nstextblock(void) {
    if (@available(macOS 27.0, iOS 27.0, tvOS 27.0, watchOS 27.0, visionOS 27.0, *)) {
        NSTextBlock *block = [[NSTextBlock alloc] init];
        [block setWidth:2.0 type:NSTextBlockValueTypeAbsolute forLayer:NSTextBlockLayerBorder rectEdge:CGRectMinXEdge];
        return [block widthForLayer:NSTextBlockLayerBorder rectEdge:CGRectMinXEdge] == 2.0 ? 0 : 1;
    }
    return -1;  // older OS: guarded call skipped
}

// Never executed by this investigation; it only keeps every canary referenced in the linked Mach-O.
int main(void) {
    return inix_canary_swift64_module_selector() | inix_canary_swift64_any_apple_os() | inix_canary_system_stat() | inix_canary_objc_nstextblock();
}
