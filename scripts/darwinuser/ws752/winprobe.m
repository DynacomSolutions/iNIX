// 14.INIX-821 (windows slice of 10.INIX-752): the smallest client that needs a window. It does what a Tauri or AppKit app does at start: NSApplication, activation
// policy, activate, one NSWindow, order it front, a few turns of the run loop. It prints one `winprobe: ...` line for each step, so that the lane (ws821_linux.sh)
// sees how far the stand-in gets. Written for this repository; no Apple code is read or copied.
#import <AppKit/AppKit.h>
#import <WebKit/WebKit.h>

static void say(NSString *s) { fprintf(stdout, "winprobe: %s\n", s.UTF8String); fflush(stdout); }

static unsigned long long fnv64(const unsigned char *p, size_t n) {
    unsigned long long h = 1469598103934665603ULL;
    for (size_t i = 0; i < n; i++) { h ^= p[i]; h *= 1099511628211ULL; }
    return h;
}

static int status_item_probe(void) {
    say(@"status item start");
    NSApplication *app = [NSApplication sharedApplication];
    [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
    [app finishLaunching];

    NSStatusBar *bar = [NSStatusBar systemStatusBar];
    NSStatusItem *item = [bar statusItemWithLength:NSVariableStatusItemLength];
    NSStatusBarButton *button = item.button;
    if (!item || !button) {
        say(@"status item or button missing");
        return 1;
    }
    button.title = @"iNIX";
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@"iNIX"];
    [menu addItemWithTitle:@"About iNIX" action:nil keyEquivalent:@""];
    item.menu = menu;
    if (!item.isVisible || ![button.title isEqualToString:@"iNIX"] || item.menu != menu ||
        menu.numberOfItems != 1 || ![[menu itemAtIndex:0].title isEqualToString:@"About iNIX"]) {
        say(@"status item initial state failed");
        return 1;
    }
    say(@"status item configured");

    item.visible = NO;
    if (item.isVisible) {
        say(@"status item hide failed");
        return 1;
    }
    say(@"status item hidden");
    item.visible = YES;
    if (!item.isVisible) {
        say(@"status item show failed");
        return 1;
    }
    say(@"status item shown");
    [bar removeStatusItem:item];
    say(@"status item removed");
    return 0;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc == 2 && !strcmp(argv[1], "status-item")) return status_item_probe();
        say(@"start");
        NSApplication *app = [NSApplication sharedApplication];
        say(@"app created");
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        say([NSString stringWithFormat:@"policy set %ld", (long)app.activationPolicy]);
        NSWindow *w = [[NSWindow alloc] initWithContentRect:NSMakeRect(100, 100, 320, 200)
                                                  styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
                                                    backing:NSBackingStoreBuffered defer:NO];
        w.title = @"winprobe";
        NSBox *box = [[NSBox alloc] initWithFrame:NSMakeRect(20, 60, 80, 80)];
        box.boxType = NSBoxCustom;
        box.fillColor = NSColor.systemRedColor;
        box.borderWidth = 0;
        [w.contentView addSubview:box];
        NSTextField *lbl = [NSTextField labelWithString:@"winprobe"];
        lbl.frame = NSMakeRect(120, 90, 160, 28);
        [w.contentView addSubview:lbl];
        say([NSString stringWithFormat:@"window created number %ld", (long)w.windowNumber]);
        [app finishLaunching];
        say(@"launched");
        if (argc > 1 && !strcmp(argv[1], "webview")) {   // a Tauri app: a WKWebView is the window's content view
            WKWebView *v = [[WKWebView alloc] initWithFrame:[w.contentView bounds] configuration:[[WKWebViewConfiguration alloc] init]];
            [w.contentView addSubview:v];
            [v loadHTMLString:@"<title>winprobe</title><p>hello</p>" baseURL:nil];
            say(@"webview added");
        }
        [w makeKeyAndOrderFront:nil];
        [app activateIgnoringOtherApps:YES];
        say(@"activated");
        NSDate *end = [NSDate dateWithTimeIntervalSinceNow:15.0];
        while ([end timeIntervalSinceNow] > 0) {
            NSEvent *e = [app nextEventMatchingMask:NSEventMaskAny untilDate:[NSDate dateWithTimeIntervalSinceNow:0.2] inMode:NSDefaultRunLoopMode dequeue:YES];
            if (e) [app sendEvent:e];
            if (app.isActive && w.isKeyWindow) break;
        }
        say([NSString stringWithFormat:@"window visible %d key %d number %ld", w.isVisible, w.isKeyWindow, (long)w.windowNumber]);
        say([NSString stringWithFormat:@"app active %d", app.isActive]);
        NSView *cv = w.contentView;
        [cv layoutSubtreeIfNeeded];
        NSBitmapImageRep *rep = [cv bitmapImageRepForCachingDisplayInRect:cv.bounds];
        if (rep) {
            [cv cacheDisplayInRect:cv.bounds toBitmapImageRep:rep];
            const unsigned char *px = rep.bitmapData;
            size_t bpr = (size_t)rep.bytesPerRow, ph = (size_t)rep.pixelsHigh, pw = (size_t)rep.pixelsWide;
            size_t opaque = 0, nonbg = 0;
            unsigned char r0 = px ? px[0] : 0, g0 = px ? px[1] : 0, b0 = px ? px[2] : 0;
            for (size_t y = 0; px && y < ph; y++) {
                const unsigned char *row = px + y * bpr;
                for (size_t x = 0; x < pw; x++) {
                    const unsigned char *p = row + x * 4;
                    if (p[3]) opaque++;
                    if (p[0] != r0 || p[1] != g0 || p[2] != b0) nonbg++;
                }
            }
            unsigned long long h = px ? fnv64(px, bpr * ph) : 0;
            say([NSString stringWithFormat:@"snapshot %zux%zu opaque %zu nonbg %zu fnv %016llx", pw, ph, opaque, nonbg, h]);
            const char *snapPath = getenv("WINPROBE_SNAP");
            if (snapPath && *snapPath) {
                NSData *png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
                BOOL wrote = png && [png writeToFile:[NSString stringWithUTF8String:snapPath] atomically:NO];
                say([NSString stringWithFormat:@"snapshot png %d bytes %lu", wrote, (unsigned long)png.length]);
            }
        } else {
            say(@"snapshot failed");
        }
        say(@"finish");
    }
    return 0;
}
