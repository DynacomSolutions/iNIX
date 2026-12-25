// 14.793 Pass 6: UIKit blur probe for live Lavapipe backboardd GPU blur verification.
// Renders a full-screen vertical red/blue split with a centred UIVisualEffectView
// (UIBlurEffectStyleLight) across the seam so QuartzCore CABackdropLayer blur runs
// through softmtl and mtlhost on Lavapipe.
#import <UIKit/UIKit.h>
#include <stdio.h>

@interface BlurSplitView : UIView
@end

@implementation BlurSplitView

- (void)drawRect:(CGRect)rect {
    (void)rect;
    CGContextRef ctx = UIGraphicsGetCurrentContext();
    if (!ctx) {
        return;
    }
    CGRect bounds = self.bounds;
    CGFloat halfW = floor(bounds.size.width / 2.0);

    // Solid red on the left half, solid blue on the right half.
    CGContextSetRGBFillColor(ctx, 1.0, 0.0, 0.0, 1.0);
    CGContextFillRect(ctx, CGRectMake(0.0, 0.0, halfW, bounds.size.height));

    CGContextSetRGBFillColor(ctx, 0.0, 0.0, 1.0, 1.0);
    CGContextFillRect(ctx, CGRectMake(halfW, 0.0, bounds.size.width - halfW, bounds.size.height));
}

@end

@interface BlurProbeController : UIViewController
@property (strong, nonatomic) BlurSplitView *splitView;
@property (strong, nonatomic) UIVisualEffectView *blurView;
@property (strong, nonatomic) UIView *pulseView;
@property (strong, nonatomic) NSTimer *pulseTimer;
@property (nonatomic) BOOL loggedReady;
@property (nonatomic) BOOL pulseToggle;
@end

@implementation BlurProbeController

- (void)dealloc {
    [self.pulseTimer invalidate];
}

- (BOOL)prefersStatusBarHidden {
    return YES;
}

- (BOOL)prefersHomeIndicatorAutoHidden {
    return YES;
}

- (void)loadView {
    self.splitView = [[BlurSplitView alloc] initWithFrame:UIScreen.mainScreen.bounds];
    self.splitView.opaque = YES;
    self.view = self.splitView;
}

- (void)viewDidLoad {
    [super viewDidLoad];

    UIBlurEffect *effect = [UIBlurEffect effectWithStyle:UIBlurEffectStyleLight];
    self.blurView = [[UIVisualEffectView alloc] initWithEffect:effect];
    self.blurView.clipsToBounds = YES;
    [self.view addSubview:self.blurView];

    // Harmless 1x1 corner view at (0, 0), well outside the mid-row y = H/2 check,
    // toggled periodically after ready so backboardd always issues SwapBegin #(N+1)
    // to publish Frame N.
    self.pulseView = [[UIView alloc] initWithFrame:CGRectMake(0.0, 0.0, 1.0, 1.0)];
    self.pulseView.backgroundColor = [UIColor colorWithRed:1.0 green:0.0 blue:0.0 alpha:1.0];
    self.pulseView.alpha = 1.0;
    [self.view addSubview:self.pulseView];
}

- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    CGRect b = self.view.bounds;
    // Centred over the vertical red/blue seam, leaving wide unblurred margins on all four sides.
    CGFloat blurW = floor(b.size.width * 0.5);
    CGFloat blurH = floor(b.size.height * 0.4);
    CGFloat blurX = floor((b.size.width - blurW) / 2.0);
    CGFloat blurY = floor((b.size.height - blurH) / 2.0);
    self.blurView.frame = CGRectMake(blurX, blurY, blurW, blurH);
    [self.splitView setNeedsDisplay];
}

- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    if (self.loggedReady) {
        return;
    }
    self.loggedReady = YES;
    UIWindow *win = self.view.window;
    printf("blurprobe793: ready key=%d window=%s blur=%s\n",
           win.isKeyWindow ? 1 : 0,
           NSStringFromCGRect(win.frame).UTF8String,
           NSStringFromCGRect(self.blurView.frame).UTF8String);
    fflush(stdout);

    __weak typeof(self) weakSelf = self;
    self.pulseTimer = [NSTimer scheduledTimerWithTimeInterval:1.0
                                                      repeats:YES
                                                        block:^(NSTimer *timer) {
        (void)timer;
        __strong typeof(weakSelf) strongSelf = weakSelf;
        if (!strongSelf) {
            return;
        }
        strongSelf.pulseToggle = !strongSelf.pulseToggle;
        strongSelf.pulseView.backgroundColor = strongSelf.pulseToggle
            ? [UIColor colorWithRed:0.95 green:0.0 blue:0.0 alpha:1.0]
            : [UIColor colorWithRed:1.0 green:0.0 blue:0.0 alpha:1.0];
        strongSelf.pulseView.alpha = strongSelf.pulseToggle ? 0.5 : 1.0;
    }];
}

@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end

@implementation AppDelegate

- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)launchOptions {
    (void)application;
    (void)launchOptions;
    printf("blurprobe793: launched\n");
    fflush(stdout);
    return YES;
}

@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property (strong, nonatomic) UIWindow *window;
@end

@implementation SceneDelegate

- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)connectionOptions {
    (void)session;
    (void)connectionOptions;
    if (![scene isKindOfClass:UIWindowScene.class]) {
        return;
    }
    UIWindowScene *windowScene = (UIWindowScene *)scene;
    UIWindow *window = [[UIWindow alloc] initWithWindowScene:windowScene];
    window.frame = windowScene.coordinateSpace.bounds;
    window.rootViewController = [[BlurProbeController alloc] init];
    [window makeKeyAndVisible];
    self.window = window;
    printf("blurprobe793: scene connected frame=%s\n", NSStringFromCGRect(window.frame).UTF8String);
    fflush(stdout);
}

@end

int main(int argc, char *argv[]) {
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(AppDelegate.class));
    }
}
