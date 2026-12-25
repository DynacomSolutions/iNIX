// 14.INIX-921: an app with no scene (a classic AppDelegate window, no UIApplicationSceneManifest) that draws the same fixed test pattern as
// screenprobe.m, so that `sim-launch --screenshot` (the in-app snapshot, scripts/darwinuser/appsnap) and the Mac's `simctl io screenshot` of
// ScreenProbe compare pixel by pixel. The pattern is part of the window, placed from its bounds; the status bar and home indicator are hidden.
#import <UIKit/UIKit.h>
@interface PatternView : UIView
@end
@implementation PatternView
- (void)drawRect:(CGRect)r {
    CGContextRef c = UIGraphicsGetCurrentContext(); CGRect b = self.bounds; CGFloat w = b.size.width, h = b.size.height, top = floor(h / 2);
    static const CGFloat bars[8][3] = { {1,1,1}, {1,1,0}, {0,1,1}, {0,1,0}, {1,0,1}, {1,0,0}, {0,0,1}, {0,0,0} };
    for (int i = 0; i < 8; i++) {
        CGFloat x0 = floor(w * i / 8), x1 = floor(w * (i + 1) / 8);
        CGContextSetRGBFillColor(c, bars[i][0], bars[i][1], bars[i][2], 1); CGContextFillRect(c, CGRectMake(x0, 0, x1 - x0, top));
    }
    for (int y = 0; top + y * 32 < h; y++) for (int x = 0; x * 32 < w; x++) {
        CGFloat v = (x + y) % 2; CGContextSetRGBFillColor(c, v, v, v, 1); CGContextFillRect(c, CGRectMake(x * 32, top + y * 32, 32, 32));
    }
    CGContextSetRGBFillColor(c, 0.5, 0.5, 0.5, 1);
    CGContextFillRect(c, CGRectMake(0, 0, w, 4)); CGContextFillRect(c, CGRectMake(0, h - 4, w, 4));
    CGContextFillRect(c, CGRectMake(0, 0, 4, h)); CGContextFillRect(c, CGRectMake(w - 4, 0, 4, h));
}
@end
@interface PatternController : UIViewController
@end
@implementation PatternController
- (BOOL)prefersStatusBarHidden { return YES; }
- (BOOL)prefersHomeIndicatorAutoHidden { return YES; }
@end
@interface AppDelegate : UIResponder <UIApplicationDelegate>
@property (strong, nonatomic) UIWindow *window;
@end
@implementation AppDelegate
- (BOOL)application:(UIApplication *)a didFinishLaunchingWithOptions:(NSDictionary *)o {
    self.window = [[UIWindow alloc] initWithFrame:UIScreen.mainScreen.bounds];
    PatternController *vc = [PatternController new]; vc.view = [[PatternView alloc] initWithFrame:self.window.bounds];
    self.window.rootViewController = vc; [self.window makeKeyAndVisible];
    printf("appsnap-probe: window %s scale %g\n", NSStringFromCGRect(self.window.frame).UTF8String, UIScreen.mainScreen.scale); fflush(stdout);
    return YES;
}
@end
int main(int argc, char **argv) {
    printf("appsnap-probe: started\n"); fflush(stdout);
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass(AppDelegate.class)); }
}
