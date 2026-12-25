// 14.INIX-921 (render plan R4): the in-app window snapshot. A library that sim-launch inserts into an app that no SpringBoard opens (`sim-launch
// --screenshot PATH` without --springboard). The app has no scene and backboardd shows no frame of it, so the app draws its own windows on the CPU.
//   INIX_APPSNAP_OUT=PATH   where the PNG goes. sim-launch asks for a snapshot by creating PATH.want; the library takes it on the main queue,
//                           writes PATH.part, renames it to PATH and removes PATH.want. A failure is a line `appsnap: FAIL ...` on stderr and PATH.err.
// The PNG has the pixel size of the main screen (bounds times scale: 1206x2622 on the iPhone 17 Pro). The windows are drawn from the lowest window
// level up with -[CALayer renderInContext:], the CPU route that matches the Mac byte for byte (scripts/render/probes/btnprobe.m, 14.INIX-806), onto black.
// Not drawn, as they are not in the app's layer tree: the status bar, the Dynamic Island, the home indicator, system blurs (render plan R4).
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#import <ImageIO/ImageIO.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#import <objc/runtime.h>
#include <unistd.h>
#pragma clang diagnostic ignored "-Wdeprecated-declarations"

// An app with no scene has windows that UIApplication.windows does not list (run 2: the delegate's window existed, the list was empty). The library
// keeps the windows that were made key and visible (-[UIWindow makeKeyAndVisible] is wrapped) and adds the delegate's `window` and the key window.
static NSHashTable<UIWindow *> *seen;
static void (*orig_mkv)(id, SEL);
static void my_mkv(id self, SEL _cmd) { [seen addObject:self]; orig_mkv(self, _cmd); }
static NSArray<UIWindow *> *all_windows(void) {
    NSMutableOrderedSet<UIWindow *> *s = [NSMutableOrderedSet orderedSet];
    UIApplication *app = UIApplication.sharedApplication;
    for (UIWindow *w in app.windows) [s addObject:w];
    for (UIWindow *w in seen.allObjects) [s addObject:w];
    id d = app.delegate; if ([d respondsToSelector:@selector(window)] && [[d window] isKindOfClass:UIWindow.class]) [s addObject:[d window]];
    if (app.keyWindow) [s addObject:app.keyWindow];
    return s.array;
}

static void fail(NSString *out, NSString *why) {
    fprintf(stderr, "appsnap: FAIL %s\n", why.UTF8String); fflush(stderr);
    [why writeToFile:[out stringByAppendingString:@".err"] atomically:YES encoding:NSUTF8StringEncoding error:nil];
}

// Without FrontBoard (no SpringBoard) UIApplicationMain never gets the launch event, so the app delegate's -application:didFinishLaunchingWithOptions: does not run
// and the app has no window. The library then makes the call itself, once, as UIKit would on a launch with no options (14.INIX-921; run 1: the app printed
// only its main()'s line). An app whose windows exist already (it ran its launch another way) is not touched.
static BOOL launched_by_uikit;   // UIKit ran the launch itself: the notification came
static BOOL launch_delegate(void) {
    static BOOL done;
    if (done || launched_by_uikit) return NO;
    id<UIApplicationDelegate> d = UIApplication.sharedApplication.delegate;
    if (![d respondsToSelector:@selector(application:didFinishLaunchingWithOptions:)]) return NO;
    done = YES;
    fprintf(stderr, "appsnap: no window; calling %s's didFinishLaunchingWithOptions\n", NSStringFromClass([(id)d class]).UTF8String); fflush(stderr);
    [d application:UIApplication.sharedApplication didFinishLaunchingWithOptions:@{}];
    return YES;
}

static BOOL has_window(void) {
    for (UIWindow *w in all_windows()) if (!w.hidden && w.alpha > 0) return YES;
    return NO;
}

static void snapshot(NSString *out) {
    UIScreen *screen = UIScreen.mainScreen; CGFloat sc = screen.scale; CGSize pts = screen.bounds.size;
    size_t W = (size_t)llround(pts.width * sc), H = (size_t)llround(pts.height * sc);
    if (!W || !H) return fail(out, @"the main screen has no size");
    NSMutableArray<UIWindow *> *ws = [NSMutableArray array];
    for (UIWindow *w in all_windows()) if (!w.hidden && w.alpha > 0 && w.layer) [ws addObject:w];
    [ws sortWithOptions:NSSortStable usingComparator:^NSComparisonResult(UIWindow *a, UIWindow *b) {
        return a.windowLevel < b.windowLevel ? NSOrderedAscending : a.windowLevel > b.windowLevel ? NSOrderedDescending : NSOrderedSame; }];
    if (!ws.count) return fail(out, [NSString stringWithFormat:@"the app has no visible window (%lu known, %lu in UIApplication.windows)", (unsigned long)all_windows().count, (unsigned long)UIApplication.sharedApplication.windows.count]);
    CGColorSpaceRef cs = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(NULL, W, H, 8, W * 4, cs, (CGBitmapInfo)kCGImageAlphaPremultipliedLast);
    CGColorSpaceRelease(cs);
    if (!ctx) return fail(out, @"no bitmap context");
    CGContextSetRGBFillColor(ctx, 0, 0, 0, 1); CGContextFillRect(ctx, CGRectMake(0, 0, W, H));
    for (UIWindow *w in ws) {
        [w layoutIfNeeded]; [w.layer layoutIfNeeded];
        CGContextSaveGState(ctx);
        CGContextTranslateCTM(ctx, 0, H); CGContextScaleCTM(ctx, sc, -sc);          // UIKit's top-left origin, in points
        CGContextTranslateCTM(ctx, w.frame.origin.x, w.frame.origin.y);
        [w.layer renderInContext:ctx];
        CGContextRestoreGState(ctx);
    }
    CGImageRef img = CGBitmapContextCreateImage(ctx); CGContextRelease(ctx);
    NSString *part = [out stringByAppendingString:@".part"];
    CGImageDestinationRef d = CGImageDestinationCreateWithURL((__bridge CFURLRef)[NSURL fileURLWithPath:part], (__bridge CFStringRef)UTTypePNG.identifier, 1, NULL);
    BOOL ok = d && img; if (ok) { CGImageDestinationAddImage(d, img, NULL); ok = CGImageDestinationFinalize(d); }
    if (d) CFRelease(d);
    if (img) CGImageRelease(img);
    if (!ok || rename(part.fileSystemRepresentation, out.fileSystemRepresentation) != 0) return fail(out, @"the PNG was not written");
    printf("appsnap: ok %zux%zu windows %lu scale %g\n", W, H, (unsigned long)ws.count, sc); fflush(stdout);
}

__attribute__((constructor)) static void appsnap_start(void) {
    const char *o = getenv("INIX_APPSNAP_OUT");
    if (!o || !*o) return;
    seen = [NSHashTable weakObjectsHashTable];
    Method m = class_getInstanceMethod(UIWindow.class, @selector(makeKeyAndVisible));
    if (m) { orig_mkv = (void (*)(id, SEL))method_getImplementation(m); method_setImplementation(m, (IMP)my_mkv); }
    NSString *out = @(o), *want = [out stringByAppendingString:@".want"];
    unsetenv("INIX_APPSNAP_OUT");   // a process that the app starts loads this library too: it must not take the app's request
    [NSNotificationCenter.defaultCenter addObserverForName:UIApplicationDidFinishLaunchingNotification object:nil queue:nil usingBlock:^(NSNotification *n) { launched_by_uikit = YES; }];
    dispatch_source_t t = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_main_queue());
    dispatch_source_set_timer(t, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 4), NSEC_PER_SEC / 4, NSEC_PER_SEC / 20);
    dispatch_source_set_event_handler(t, ^{
        if (access(want.fileSystemRepresentation, F_OK) != 0) return;
        unlink(want.fileSystemRepresentation);
        @autoreleasepool {
            if (!has_window() && launch_delegate()) {   // let the app's first layout and display happen, then take the snapshot
                dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 2 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{ @autoreleasepool { snapshot(out); } });
                return;
            }
            snapshot(out);
        }
    });
    dispatch_resume(t);
    static dispatch_source_t keep; keep = t;
}
