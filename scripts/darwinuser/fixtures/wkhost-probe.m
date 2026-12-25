// 10.830 (iOS WKWebView host probe): an app with a classic UIWindow (no scene) that holds a WKWebView, loads an HTML string, waits for
// didFinish, evaluates a script, takes a WKWebView snapshot and writes it as a PNG to the path in WKHOST_PNG (the test writes the file itself: iNIX
// has no .xcresult). Lines (stdout, flushed): wkhost: started, window, created, start, commit, finish, `js TITLE VALUE WIDTH`, `snap WxH`,
// `snap centre R G B`, `png written`. On a fault: `snap fail`, `snap timeout`, `fail ...`, `webcontent terminated`. Exit 0 after the PNG,
// 2 on a navigation error, 3 on WebContent termination, 4 at the time limit (WKHOST_APP_TIMEOUT seconds, default 480).
#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>
#import <objc/message.h>
// Every line goes to stdout and, when WKHOST_LOG names a file, to that file too (stdout can be lost when sim-launch kills the app).
static void say(NSString *s) {
    printf("wkhost: %s\n", s.UTF8String); fflush(stdout);
    const char *lp = getenv("WKHOST_LOG");
    if (lp) { FILE *f = fopen(lp, "a"); if (f) { fprintf(f, "wkhost: %s\n", s.UTF8String); fclose(f); } }
}
static BOOL g_launched;
@interface AppDelegate : UIResponder <UIApplicationDelegate, WKNavigationDelegate>
@property (strong, nonatomic) UIWindow *window;
@property (strong, nonatomic) WKWebView *web;
@end
@implementation AppDelegate
- (BOOL)application:(UIApplication *)a willFinishLaunchingWithOptions:(NSDictionary *)o { say(@"will-finish-launching"); return YES; }
- (void)applicationDidBecomeActive:(UIApplication *)a { say(@"did-become-active"); }
- (BOOL)application:(UIApplication *)a didFinishLaunchingWithOptions:(NSDictionary *)o {
    g_launched = YES;
    self.window = [[UIWindow alloc] initWithFrame:UIScreen.mainScreen.bounds];
    UIViewController *vc = [UIViewController new]; vc.view.backgroundColor = UIColor.whiteColor;
    self.window.rootViewController = vc; [self.window makeKeyAndVisible];
    say([NSString stringWithFormat:@"window %@ scale %g", NSStringFromCGRect(self.window.frame), UIScreen.mainScreen.scale]);
    if (getenv("WKHOST_PLAIN")) {  // no WebKit: a label, to tell a launch stall from a WebKit stall
        UILabel *l = [[UILabel alloc] initWithFrame:CGRectMake(0, 100, 320, 40)]; l.text = @"iNIX plain"; [vc.view addSubview:l];
        say(@"created");
        [NSTimer scheduledTimerWithTimeInterval:1 repeats:NO block:^(NSTimer *t) {
            say(@"start"); say(@"finish");
            if (!getenv("WKHOST_STAY")) exit(0);
        }];
        return YES;
    }
    self.web = [[WKWebView alloc] initWithFrame:CGRectMake(0, 0, 320, 240) configuration:[WKWebViewConfiguration new]];
    self.web.navigationDelegate = self; [vc.view addSubview:self.web];
    say(@"created");
    [self.web loadHTMLString:@"<!doctype html><html><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>iNIX page</title></head>"
        "<body style=\"margin:0;background:#f00\"><div id=\"o\">-</div>"
        "<script>document.getElementById('o').textContent = String(6 * 7);</script></body></html>" baseURL:nil];
    say(@"loading");
    const char *to = getenv("WKHOST_APP_TIMEOUT");
    double secs = (to && atof(to) > 0) ? atof(to) : 480;
    [NSTimer scheduledTimerWithTimeInterval:secs repeats:NO block:^(NSTimer *t) {
        int wpid = 0;
        if ([self.web respondsToSelector:@selector(_webProcessIdentifier)]) {
            wpid = ((int (*)(id, SEL))objc_msgSend)(self.web, @selector(_webProcessIdentifier));
        }
        NSString *rb = @"-";
        Class rbh = NSClassFromString(@"RBSProcessHandle");
        if (rbh && [rbh respondsToSelector:@selector(currentProcess)]) {
            id cur = ((id (*)(id, SEL))objc_msgSend)(rbh, @selector(currentProcess));
            if (cur) rb = [cur description];
        }
        say([NSString stringWithFormat:@"timeout loading=%d progress=%.2f url=%@ appState=%ld webPid=%d rb=%@",
            (int)self.web.isLoading, self.web.estimatedProgress, self.web.URL.absoluteString ?: @"-",
            (long)UIApplication.sharedApplication.applicationState, wpid, rb]);
        exit(4);
    }];
    return YES;
}
- (void)webView:(WKWebView *)w didStartProvisionalNavigation:(WKNavigation *)n { say(@"start"); }
- (void)webView:(WKWebView *)w didCommitNavigation:(WKNavigation *)n { say(@"commit"); }
- (void)webView:(WKWebView *)w didFailNavigation:(WKNavigation *)n withError:(NSError *)e { say([NSString stringWithFormat:@"fail %@", e.description]); exit(2); }
- (void)webView:(WKWebView *)w didFailProvisionalNavigation:(WKNavigation *)n withError:(NSError *)e { say([NSString stringWithFormat:@"failprov %@", e.description]); exit(2); }
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)w { say(@"webcontent terminated"); exit(3); }
- (void)takeSnap:(WKWebView *)w triesLeft:(int)tries {
    // 10.830: without a simulator Metal GPU, backboardd's CARenderServerSnapshot leaves the IOSurface zeroed (alpha 0).
    // Hiding the window with afterScreenUpdates=NO makes WKWebViewIOS take its CPU WebPage::takeSnapshot path instead.
    WKSnapshotConfiguration *cfg = [WKSnapshotConfiguration new];
    cfg.afterScreenUpdates = NO;
    BOOL wasHidden = self.window.hidden;
    self.window.hidden = YES;
    [w takeSnapshotWithConfiguration:cfg completionHandler:^(UIImage *img, NSError *err) {
        self.window.hidden = wasHidden;
        if (!img) {
            if (tries > 1) {
                say([NSString stringWithFormat:@"snap retry %@ (%@ %ld)", err.localizedDescription ?: @"-", err.domain ?: @"-", (long)err.code]);
                [NSTimer scheduledTimerWithTimeInterval:2 repeats:NO block:^(NSTimer *t) { [self takeSnap:w triesLeft:tries - 1]; }];
                return;
            }
            say([NSString stringWithFormat:@"snap fail %@ (%@ %ld)", err.localizedDescription ?: @"-", err.domain ?: @"-", (long)err.code]);
            exit(0);
        }
        CGImageRef cg = img.CGImage; size_t pw = CGImageGetWidth(cg), ph = CGImageGetHeight(cg);
        uint8_t px[4] = {0}; CGColorSpaceRef cs = CGColorSpaceCreateDeviceRGB();
        CGContextRef c = CGBitmapContextCreate(px, 1, 1, 8, 4, cs, kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
        CGContextDrawImage(c, CGRectMake(-(CGFloat)(pw / 2), -(CGFloat)(ph / 2), pw, ph), cg);
        CGContextRelease(c); CGColorSpaceRelease(cs);
        if (px[0] == 0 && px[1] == 0 && px[2] == 0 && tries > 1) {
            say([NSString stringWithFormat:@"snap retry black %dx%d alpha %d", (int)pw, (int)ph, px[3]]);
            [NSTimer scheduledTimerWithTimeInterval:2 repeats:NO block:^(NSTimer *t) { [self takeSnap:w triesLeft:tries - 1]; }];
            return;
        }
        say([NSString stringWithFormat:@"snap %dx%d", (int)pw, (int)ph]);
        say([NSString stringWithFormat:@"snap centre %d %d %d", px[0], px[1], px[2]]);
        const char *path = getenv("WKHOST_PNG");
        if (path) { BOOL ok = [UIImagePNGRepresentation(img) writeToFile:@(path) atomically:YES]; say(ok ? @"png written" : @"png write failed"); }
        exit(0);
    }];
}
- (void)webView:(WKWebView *)w didFinishNavigation:(WKNavigation *)n {
    say(@"finish");
    [w evaluateJavaScript:@"document.title + ' ' + document.getElementById('o').textContent + ' ' + document.body.scrollWidth" completionHandler:^(id r, NSError *e) {
        say(e ? [NSString stringWithFormat:@"js %@ %@", [r description] ?: @"-", e.localizedDescription]
              : [NSString stringWithFormat:@"js %@", [r description] ?: @"-"]);
        [NSTimer scheduledTimerWithTimeInterval:60 repeats:NO block:^(NSTimer *t) { say(@"snap timeout"); exit(0); }];
        [self takeSnap:w triesLeft:3];
    }];
}
@end
int main(int argc, char **argv) {
    say(@"started");
    // Without FrontBoard (no SpringBoard) UIApplicationMain gets no launch event, so the delegate's launch methods never run (scripts/darwinuser/appsnap
    // does the same call; 14.INIX-921). The runtime-side fix is not in this row: the probe makes the call itself, once, when the launch has not come.
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        say(@"main queue runs (3 s after main)");
        if (!g_launched) {
            id<UIApplicationDelegate> d = UIApplication.sharedApplication.delegate; say(@"no launch event: calling didFinishLaunchingWithOptions");
            [d application:UIApplication.sharedApplication didFinishLaunchingWithOptions:@{}];
        }
    });
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass(AppDelegate.class)); }
}
