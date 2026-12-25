// 14.INIX-812: UIKit app that prints the input it gets, so Linux (sim-launch, launch log) and Mac (simctl launch --console-pty) captures compare line by line.
// Lines start with "touchprobe:". Layout in points (iPhone 17 Pro, 402x874): a system button "Tap me" at {101, 300, 200, 60} whose title becomes "tapped N" on
// touch up inside, and a text field at {101, 400, 200, 40}. The window logs every touch (phase, location in window coordinates, previous location, tap count)
// and every hardware key press (HID usage, characters). A state line (button title, field text) comes at launch, after each input and every 2 s.
#import <UIKit/UIKit.h>
#include <mach/mach.h>
#include <time.h>
#import <objc/runtime.h>
static UILabel *gestureLabel;
static UIButton *btn; static UITextField *fld; static int taps;
static unsigned long long gesture_time(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (unsigned long long)ts.tv_sec * 1000000000 + ts.tv_nsec;
}
static void state(const char *why) {
    printf("touchprobe: state %s button \"%s\" field \"%s\" taps %d\n", why, btn.currentTitle.UTF8String ?: "", fld.text.UTF8String ?: "", taps); fflush(stdout);
}
static const char *ph(UITouchPhase p) {
    switch (p) { case UITouchPhaseBegan: return "began"; case UITouchPhaseMoved: return "moved"; case UITouchPhaseStationary: return "stationary";
                 case UITouchPhaseEnded: return "ended"; case UITouchPhaseCancelled: return "cancelled"; default: return "other"; }
}
static const char *pph(UIPressPhase p) {
    switch (p) { case UIPressPhaseBegan: return "began"; case UIPressPhaseChanged: return "changed"; case UIPressPhaseStationary: return "stationary";
                 case UIPressPhaseEnded: return "ended"; case UIPressPhaseCancelled: return "cancelled"; default: return "other"; }
}
@interface TPScrollObserver : NSObject <UIScrollViewDelegate>
@end
@implementation TPScrollObserver
- (void)scrollViewDidScroll:(UIScrollView *)view {
    printf("touchprobe: gesture scroll %.3f,%.3f %llu\n", view.contentOffset.x, view.contentOffset.y, gesture_time()); fflush(stdout);
}
@end

@interface TPWindow : UIWindow
@end
@implementation TPWindow
- (void)sendEvent:(UIEvent *)e {
    if (e.type == UIEventTypeTouches) {
        NSUInteger began = 0, moved = 0, ended = 0;
        for (UITouch *t in [e allTouches]) {
            if (gestureLabel && t.view == gestureLabel) {
                began += t.phase == UITouchPhaseBegan;
                moved += t.phase == UITouchPhaseMoved;
                ended += t.phase == UITouchPhaseEnded;
            }
            CGPoint l = [t locationInView:nil], p = [t previousLocationInView:nil];
            printf("touchprobe: touch %s at %.3f,%.3f prev %.3f,%.3f taps %lu type %ld\n", ph(t.phase), l.x, l.y, p.x, p.y, (unsigned long)t.tapCount, (long)t.type);
        }
        if (began == 2) printf("touchprobe: gesture two began\n");
        if (moved == 2) printf("touchprobe: gesture two moved\n");
        if (ended == 2) {
            static NSUInteger gestures;
            unsigned long long time = gesture_time();
            gestureLabel.text = [NSString stringWithFormat:@"Two-finger gestures: %lu", (unsigned long)++gestures];
            printf("touchprobe: gesture two ended %llu\n", time);
        }
        fflush(stdout);
    } else if (e.type == UIEventTypePresses) {
        for (UIPress *p in [(UIPressesEvent *)e allPresses])
            printf("touchprobe: press %s usage 0x%lx chars \"%s\" mods 0x%lx\n", pph(p.phase), (unsigned long)p.key.keyCode, p.key.characters.UTF8String ?: "",
                   (unsigned long)p.key.modifierFlags);
        fflush(stdout);
    }
    [super sendEvent:e];
    if (e.type == UIEventTypeTouches || e.type == UIEventTypePresses) state("input");
}
@end
@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate
- (BOOL)application:(UIApplication *)a didFinishLaunchingWithOptions:(NSDictionary *)o {
    printf("touchprobe: launched\n"); fflush(stdout);
    return YES;
}
@end
@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property (strong, nonatomic) UIWindow *window;
@property (strong, nonatomic) TPScrollObserver *scrollObserver;
@end
@implementation SceneDelegate
- (void)sceneWillResignActive:(UIScene *)scene {
    if (gestureLabel) { printf("touchprobe: gesture scene resign %llu\n", gesture_time()); fflush(stdout); }
}
- (void)sceneDidEnterBackground:(UIScene *)scene {
    if (gestureLabel) { printf("touchprobe: gesture scene background\n"); fflush(stdout); }
}
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)o {
    TPWindow *w = [[TPWindow alloc] initWithWindowScene:(UIWindowScene *)scene]; self.window = w;
    UIViewController *vc = [UIViewController new]; vc.view.backgroundColor = UIColor.whiteColor; w.rootViewController = vc;
    btn = [UIButton buttonWithType:UIButtonTypeSystem]; btn.frame = CGRectMake(101, 300, 200, 60);
    [btn setTitle:@"Tap me" forState:UIControlStateNormal]; btn.backgroundColor = [UIColor colorWithRed:0.9 green:0.9 blue:1 alpha:1];
    [btn addAction:[UIAction actionWithHandler:^(UIAction *a) { taps++; [btn setTitle:[NSString stringWithFormat:@"tapped %d", taps] forState:UIControlStateNormal]; }]
        forControlEvents:UIControlEventTouchUpInside];
    fld = [[UITextField alloc] initWithFrame:CGRectMake(101, 400, 200, 40)]; fld.borderStyle = UITextBorderStyleRoundedRect; fld.placeholder = @"Type";
    fld.autocorrectionType = UITextAutocorrectionTypeNo; fld.autocapitalizationType = UITextAutocapitalizationTypeNone;
    // 14.INIX-936 fix (CI run 47556863336, stacks of the main thread): the software keyboard (UIKeyboardImpl, UISystemKeyboardDockController, the input mode and dictation language look-ups) keeps the main thread
    // busy for minutes under dxrun on a loaded runner, so the run loop does not read the key presses (field "" for 300 s). The Mac simulator shows no software keyboard while the hardware keyboard is connected.
    // An empty input view and no assistant bars keep the field first responder and its text input, so that hardware keys reach it, without that keyboard UI.
    if (getenv("INIX_TOUCHPROBE_NO_SPEECH")) {  // only the dxrun lane sets it (siminput_linux.sh); the Mac oracle captures run the field as it was
        fld.inputView = [[UIView alloc] initWithFrame:CGRectZero]; fld.inputAccessoryView = nil;
        fld.inputAssistantItem.leadingBarButtonGroups = @[]; fld.inputAssistantItem.trailingBarButtonGroups = @[];
        fld.spellCheckingType = UITextSpellCheckingTypeNo; fld.smartQuotesType = UITextSmartQuotesTypeNo; fld.smartDashesType = UITextSmartDashesTypeNo; fld.smartInsertDeleteType = UITextSmartInsertDeleteTypeNo;
    }
    [vc.view addSubview:btn]; [vc.view addSubview:fld];
    if (getenv("INIX_TOUCHPROBE_GESTURES")) {
        gestureLabel = [[UILabel alloc] initWithFrame:CGRectMake(51, 160, 300, 100)];
        gestureLabel.text = @"Two-finger gestures: 0";
        gestureLabel.textAlignment = NSTextAlignmentCenter;
        gestureLabel.backgroundColor = UIColor.systemYellowColor;
        gestureLabel.userInteractionEnabled = YES;
        gestureLabel.multipleTouchEnabled = YES;
        [vc.view addSubview:gestureLabel];

        UIScrollView *scroll = [[UIScrollView alloc] initWithFrame:CGRectMake(51, 650, 300, 130)];
        scroll.contentInsetAdjustmentBehavior = UIScrollViewContentInsetAdjustmentNever;
        scroll.contentSize = CGSizeMake(300, 520);
        scroll.contentOffset = CGPointMake(0, 130);
        scroll.bounces = NO;
        for (int i = 0; i < 4; i++) {
            UILabel *row = [[UILabel alloc] initWithFrame:CGRectMake(0, i * 130, 300, 130)];
            row.text = [NSString stringWithFormat:@"Scroll page %d", i + 1];
            row.textAlignment = NSTextAlignmentCenter;
            row.backgroundColor = i % 2 ? UIColor.systemMintColor : UIColor.systemOrangeColor;
            [scroll addSubview:row];
        }
        self.scrollObserver = [TPScrollObserver new];
        scroll.delegate = self.scrollObserver;
        [vc.view addSubview:scroll];
        printf("touchprobe: gesture scroll baseline %.3f,%.3f\n", scroll.contentOffset.x, scroll.contentOffset.y);
    }
    [w makeKeyAndVisible];
    printf("touchprobe: scene connected window %s button %s field %s\n", NSStringFromCGRect(w.frame).UTF8String, NSStringFromCGRect(btn.frame).UTF8String,
           NSStringFromCGRect(fld.frame).UTF8String);
    state("connect");
    [NSTimer scheduledTimerWithTimeInterval:2 repeats:YES block:^(NSTimer *t) { state("tick"); }];
}
@end
// 14.INIX-936 diagnosis: can an app get a send right to backboardd's HID system service? (a line the gate ignores)
extern mach_port_t bootstrap_port;
extern kern_return_t bootstrap_look_up(mach_port_t bp, const char *name, mach_port_t *sp);
int main(int argc, char **argv) {
    printf("touchprobe: started\n"); fflush(stdout);
    for (int i = 0; i < 2; i++) {
        mach_port_t hp = MACH_PORT_NULL; kern_return_t kr = bootstrap_look_up(bootstrap_port, "com.apple.iohideventsystem", &hp);
        mach_port_type_t ty = 0; kern_return_t kt = hp ? mach_port_type(mach_task_self(), hp, &ty) : -1;
        printf("touchprobe: diag iohideventsystem look-up kr 0x%x port 0x%x type kr 0x%x 0x%x\n", kr, hp, kt, ty); fflush(stdout);
    }
    // 14.INIX-936 fix (CI run 47610934406): dxrun has no speech service, so every dictation availability query reports a change. UIKit posts a notification, the keyboard dock
    // asks again, and the main queue never empties, so the run loop never reads the key presses. The callback does nothing here. docs/research/inix-936-keyboard-stall.md has the evidence.
    if (getenv("INIX_TOUCHPROBE_NO_SPEECH")) {
        Class dc = NSClassFromString(@"UIDictationConnection"); SEL sel = NSSelectorFromString(@"dictationConnnectionDidChangeAvailability:");
        Method m = dc && [dc instancesRespondToSelector:sel] ? class_getInstanceMethod(dc, sel) : NULL;
        if (m) method_setImplementation(m, imp_implementationWithBlock(^(id self_, void *arg) { (void)self_; (void)arg; }));
        printf("touchprobe: note dictation availability callback: class %s selector found %d\n", dc ? "found" : "missing", m != NULL); fflush(stdout);
    }
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass(AppDelegate.class)); }
}
