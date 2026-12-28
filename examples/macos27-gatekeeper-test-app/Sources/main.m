#import <AppKit/AppKit.h>
#import <Foundation/Foundation.h>

@interface GatekeeperAppDelegate : NSObject <NSApplicationDelegate>
@property (strong, nonatomic) NSWindow *window;
@end

@implementation GatekeeperAppDelegate

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    (void)notification;

    NSRect frame = NSMakeRect(0, 0, 560, 260);
    NSWindowStyleMask style = NSWindowStyleMaskTitled |
                              NSWindowStyleMaskClosable |
                              NSWindowStyleMaskMiniaturizable;

    self.window = [[NSWindow alloc] initWithContentRect:frame
                                              styleMask:style
                                                backing:NSBackingStoreBuffered
                                                  defer:NO];
    self.window.title = @"iNIX macOS 27 Gatekeeper Test";
    [self.window center];

    NSView *content = self.window.contentView;

    NSTextField *titleLabel = [NSTextField labelWithString:@"iNIX macOS 27 Gatekeeper & Notarisation Verification \u2014 Built on Linux"];
    titleLabel.font = [NSFont boldSystemFontOfSize:15.0];
    titleLabel.alignment = NSTextAlignmentCenter;
    titleLabel.lineBreakMode = NSLineBreakByWordWrapping;
    titleLabel.frame = NSMakeRect(24, 178, 512, 48);
    [content addSubview:titleLabel];

    NSBundle *bundle = [NSBundle mainBundle];
    NSString *bundleId = bundle.bundleIdentifier ?: @"unknown";
    NSString *version = [bundle objectForInfoDictionaryKey:@"CFBundleShortVersionString"] ?: @"1.0.0";
    NSString *osVersion = [[NSProcessInfo processInfo] operatingSystemVersionString];
    NSString *details = [NSString stringWithFormat:
                         @"Bundle ID: %@\nVersion: %@ (arm64)\nRunning on: %@",
                         bundleId, version, osVersion];

    NSTextField *detailLabel = [NSTextField labelWithString:details];
    detailLabel.font = [NSFont systemFontOfSize:12.5];
    detailLabel.alignment = NSTextAlignmentCenter;
    detailLabel.textColor = [NSColor secondaryLabelColor];
    detailLabel.frame = NSMakeRect(24, 96, 512, 68);
    [content addSubview:detailLabel];

    NSButton *quitButton = [NSButton buttonWithTitle:@"Quit"
                                              target:NSApp
                                              action:@selector(terminate:)];
    quitButton.keyEquivalent = @"\r";
    quitButton.frame = NSMakeRect(230, 32, 100, 32);
    [content addSubview:quitButton];

    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender {
    (void)sender;
    return YES;
}

@end

static void buildMainMenu(void) {
    NSMenu *menubar = [[NSMenu alloc] init];
    NSMenuItem *appMenuItem = [[NSMenuItem alloc] init];
    [menubar addItem:appMenuItem];
    [NSApp setMainMenu:menubar];

    NSMenu *appMenu = [[NSMenu alloc] init];
    NSMenuItem *quitItem = [[NSMenuItem alloc] initWithTitle:@"Quit"
                                                      action:@selector(terminate:)
                                               keyEquivalent:@"q"];
    [appMenu addItem:quitItem];
    [appMenuItem setSubmenu:appMenu];
}

int main(int argc, const char *argv[]) {
    (void)argc;
    (void)argv;
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        buildMainMenu();
        GatekeeperAppDelegate *delegate = [[GatekeeperAppDelegate alloc] init];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
