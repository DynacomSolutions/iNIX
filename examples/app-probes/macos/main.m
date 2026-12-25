#import <AppKit/AppKit.h>

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSApplication *application = NSApplication.sharedApplication;
        NSWindow *window = [[NSWindow alloc]
            initWithContentRect:NSMakeRect(0, 0, 480, 240)
                      styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable
                        backing:NSBackingStoreBuffered
                          defer:NO];
        NSTextField *label = [NSTextField labelWithString:@"iNIX Linux macOS app probe"];
        label.frame = NSMakeRect(40, 100, 400, 40);
        label.alignment = NSTextAlignmentCenter;
        window.contentView = [[NSView alloc] initWithFrame:window.frame];
        [window.contentView addSubview:label];
        [window center];
        [window makeKeyAndOrderFront:nil];
        [application run];
    }
    return 0;
}
