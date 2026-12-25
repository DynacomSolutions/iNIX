// 10.466: Minimal UIKit app that presents a real UIActivityViewController on viewDidAppear:
// and logs structured readiness lines so the 10.466 acceptance runner can verify presentation deterministically.
#import <UIKit/UIKit.h>
#include <stdio.h>

@interface ShareProbeController : UIViewController
@property (nonatomic) BOOL presentedOnce;
@property (nonatomic) BOOL loggedPresented;
@end

@implementation ShareProbeController

- (void)emitPresentedOnce:(UIViewController *)presented {
    if (self.loggedPresented) {
        return;
    }
    self.loggedPresented = YES;
    BOOL isActivity = [presented isKindOfClass:UIActivityViewController.class];
    printf("shareprobe: presented UIActivityViewController=%d\n", isActivity ? 1 : 0);
    printf("shareprobe: presentedViewController=%s\n",
           isActivity ? NSStringFromClass(presented.class).UTF8String : "nil");
    fflush(stdout);
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = [UIColor colorWithRed:0.15 green:0.35 blue:0.65 alpha:1.0];

    UILabel *label = [[UILabel alloc] initWithFrame:CGRectMake(24, 120, 354, 48)];
    label.text = @"iNIX ShareProbe 466";
    label.textColor = UIColor.whiteColor;
    label.textAlignment = NSTextAlignmentCenter;
    label.font = [UIFont boldSystemFontOfSize:24.0];
    label.autoresizingMask = UIViewAutoresizingFlexibleWidth;
    [self.view addSubview:label];
}

- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    if (self.presentedOnce) {
        return;
    }
    self.presentedOnce = YES;

    UIWindow *win = self.view.window;
    printf("shareprobe: window key=%d frame=%s\n",
           win.isKeyWindow ? 1 : 0,
           NSStringFromCGRect(win.frame).UTF8String);
    fflush(stdout);

    @try {
        UIActivityViewController *avc = [[UIActivityViewController alloc]
            initWithActivityItems:@[@"iNIX ShareSheet 466"]
            applicationActivities:nil];
        printf("shareprobe: avc init ok\n");
        fflush(stdout);

        avc.popoverPresentationController.sourceView = self.view;
        avc.popoverPresentationController.sourceRect = CGRectMake(
            CGRectGetMidX(self.view.bounds),
            CGRectGetMidY(self.view.bounds),
            1.0,
            1.0);

        __weak typeof(self) weakSelf = self;
        [self presentViewController:avc animated:NO completion:^{
            ShareProbeController *strongSelf = weakSelf;
            if (!strongSelf) {
                return;
            }
            UIViewController *presented = strongSelf.presentedViewController;
            BOOL isActivity = [presented isKindOfClass:UIActivityViewController.class];
            printf("shareprobe: completion UIActivityViewController=%d\n", isActivity ? 1 : 0);
            fflush(stdout);
            [strongSelf emitPresentedOnce:presented];
        }];

        UIViewController *immediate = self.presentedViewController;
        printf("shareprobe: presentViewController called presented=%s\n",
               immediate ? NSStringFromClass(immediate.class).UTF8String : "nil");
        fflush(stdout);

        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
            ShareProbeController *strongSelf = weakSelf;
            if (!strongSelf) {
                return;
            }
            [strongSelf emitPresentedOnce:strongSelf.presentedViewController];
        });
    } @catch (NSException *ex) {
        printf("shareprobe: exception %s: %s\n",
               ex.name ? ex.name.UTF8String : "(null)",
               ex.reason ? ex.reason.UTF8String : "(null)");
        fflush(stdout);
    }
}

@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end

@implementation AppDelegate

- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)launchOptions {
    (void)application;
    (void)launchOptions;
    printf("shareprobe: launched\n");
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
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [ShareProbeController new];
    [self.window makeKeyAndVisible];
    printf("shareprobe: connect scene %s windows %lu\n",
           NSStringFromClass(scene.class).UTF8String,
           (unsigned long)((UIWindowScene *)scene).windows.count);
    fflush(stdout);
}

@end

int main(int argc, char **argv) {
    printf("shareprobe: started\n");
    fflush(stdout);
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(AppDelegate.class));
    }
}
