// 14.INIX-807: UIKit app that prints what UIKit knows about the screen and its scene, at launch and every 10 s (up to 120 s).
// Lines start with "screenprobe:" so Linux (sim-launch) and Mac (simctl launch --console-pty) captures compare line by line.
#import <UIKit/UIKit.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <unistd.h>
// CoreAnimation's main display (CADisplay, read by key-value coding only, each key on its own: a missing key prints "-")
static void cadisplay(const char *when) {
    id d = [NSClassFromString(@"CADisplay") valueForKey:@"mainDisplay"];
    printf("screenprobe: %s cadisplay %s\n", when, d ? "found" : "none");
    for (NSString *k in @[ @"name", @"deviceName", @"bounds", @"frame", @"currentMode", @"preferredMode", @"displayType", @"uniqueId" ]) {
        NSString *v; @try { id x = [d valueForKey:k]; v = [x isKindOfClass:NSValue.class] && !strcmp([x objCType], @encode(CGRect)) ? NSStringFromCGRect([x CGRectValue]) : [x description]; }
        @catch (NSException *e) { v = @"-"; }
        printf("screenprobe: %s cadisplay %s %s\n", when, k.UTF8String, [v stringByReplacingOccurrencesOfString:@"\n" withString:@" "].UTF8String);
    }
    fflush(stdout);
}
// 14.INIX-809 A1: the app's own RunningBoard state, as RunningBoardServices reports it (RBSProcessHandle +currentProcess, -currentState):
// the task state (2 = running-suspended, 4 = running-active on the Mac) and whether the endowment namespaces hold
// com.apple.frontboard.visibility (FrontBoard's foreground endowment). Read through the runtime: RunningBoardServices is private, UIKit loads it.
static void rbstate(const char *when) {
    Class hc = objc_getClass("RBSProcessHandle");
    id h = hc && [hc respondsToSelector:@selector(currentProcess)] ? ((id (*)(id, SEL))objc_msgSend)(hc, @selector(currentProcess)) : nil;
    id st = h && [h respondsToSelector:@selector(currentState)] ? ((id (*)(id, SEL))objc_msgSend)(h, @selector(currentState)) : nil;
    if (!st) { printf("screenprobe: %s rbs %s\n", when, hc ? (h ? "no state" : "no handle") : "no RBSProcessHandle"); return; }
    long ts = [st respondsToSelector:@selector(taskState)] ? (long)((unsigned char (*)(id, SEL))objc_msgSend)(st, @selector(taskState)) : -1L;
    NSSet *ns = [st respondsToSelector:@selector(endowmentNamespaces)] ? ((id (*)(id, SEL))objc_msgSend)(st, @selector(endowmentNamespaces)) : nil;
    NSArray *names = [[ns allObjects] sortedArrayUsingSelector:@selector(compare:)];
    printf("screenprobe: %s rbs taskState %ld visibility %d endowments %s\n", when, ts, [ns containsObject:@"com.apple.frontboard.visibility"],
           names.count ? [names componentsJoinedByString:@","].UTF8String : "-");
}
static void dump(const char *when) {
    if (!strcmp(when, "launch")) cadisplay(when);
    UIScreen *s = UIScreen.mainScreen;
    printf("screenprobe: %s bounds %s scale %g nativeBounds %s nativeScale %g fps %ld\n", when,
           NSStringFromCGRect(s.bounds).UTF8String, s.scale, NSStringFromCGRect(s.nativeBounds).UTF8String, s.nativeScale, (long)s.maximumFramesPerSecond);
    for (UIScene *sc in UIApplication.sharedApplication.connectedScenes) {
        UIWindowScene *ws = [sc isKindOfClass:UIWindowScene.class] ? (UIWindowScene *)sc : nil;
        printf("screenprobe: %s scene %s state %ld windows %lu", when, NSStringFromClass(sc.class).UTF8String, (long)sc.activationState, (unsigned long)ws.windows.count);
        // 14.INIX-809 A1: each window's safe area insets beside its frame and key flag
        for (UIWindow *w in ws.windows) printf(" frame %s key %d safeArea %s", NSStringFromCGRect(w.frame).UTF8String, w.isKeyWindow,
                                               NSStringFromUIEdgeInsets(w.safeAreaInsets).UTF8String);
        printf("\n");
    }
    rbstate(when);
    fflush(stdout);
}
// 14.INIX-925: the tN lines count seconds since the scene became active, so that they follow the connect and active lines on every run. The Mac connects and
// activates the scene less than a second after launch, so a timer from launch gave the same order there. On a slow or cold Linux run the scene connects 30 s or more after
// launch: the t10 to t30 lines came before connect and active, and the line-by-line gate of sb865_linux.sh (the Mac's order) failed on some runs and passed on others.
static void startticks(void) {
    static BOOL started;
    if (started) return;
    started = YES;
    __block int n = 0;
    [NSTimer scheduledTimerWithTimeInterval:10 repeats:YES block:^(NSTimer *t) { char b[32]; snprintf(b, sizeof b, "t%d", (++n) * 10); dump(b); if (n >= 12) [t invalidate]; }];
}
@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate
- (BOOL)application:(UIApplication *)a didFinishLaunchingWithOptions:(NSDictionary *)o {
    dump("launch");
    return YES;
}
@end
// 14.INIX-865 (from 14.INIX-809): a fixed test pattern over the whole window, no text (the UIKit text gap is 14.INIX-806's),
// so the last frame under sim-launch --springboard and the Mac's `simctl io screenshot` compare pixel by pixel (99% within 8/255, status bar masked):
//   top half: 8 vertical bars, white, yellow, cyan, green, magenta, red, blue, black (sRGB 0 or 1 per channel)
//   bottom half: a checkerboard of 32-point squares, black and white, starting black at its top left
//   a 4-point mid-grey (0.5) frame along the window's edges
// Each part is placed in points from the window's bounds, so a wrong UIScreen size or scale shows in the shot.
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
// 14.INIX-809 A2: SCREENPROBE_AX=1 (or the compile flag -DSCREENPROBE_AX, which sb865_linux.sh sets, since an app started by SpringBoard has no env) adds five standard controls with fixed frames and prints the accessibility tree twice, so that a Linux and a Mac
// simulator run compare line by line (grep "screenprobe: ax"). Pass "public" walks the public UIAccessibility protocol before any accessibility
// runtime is loaded. Pass "runtime" runs after libAccessibility is switched on and UIKit.axbundle is loaded. Lines hold no pointers or addresses.
#ifdef SCREENPROBE_AX
#define AX_ON 1
#else
#define AX_ON (getenv("SCREENPROBE_AX") != NULL)
#endif
static NSString *axesc(id v) {
    if (!v) return @"-";
    NSString *s = [v isKindOfClass:NSString.class] ? v : [v description];
    s = [s stringByReplacingOccurrencesOfString:@"\\" withString:@"\\\\"];
    s = [s stringByReplacingOccurrencesOfString:@"\"" withString:@"\\\""];
    s = [s stringByReplacingOccurrencesOfString:@"\n" withString:@"\\n"];
    return [s stringByReplacingOccurrencesOfString:@"\r" withString:@"\\r"];
}
static int axwalk(const char *pass, id o, int depth) {
    int n = 1;
    BOOL elem = [o isAccessibilityElement];
    id ident = [o respondsToSelector:@selector(accessibilityIdentifier)] ? [o accessibilityIdentifier] : nil;
    unsigned long long tr = (unsigned long long)[o accessibilityTraits];
    BOOL hid = [o isKindOfClass:UIView.class] ? [(UIView *)o isHidden] : NO;
    if (pass) printf("screenprobe: ax %s %d %s elem %d id \"%s\" label \"%s\" value \"%s\" hint \"%s\" traits 0x%llx frame %s hidden %d\n", pass, depth,
           NSStringFromClass([o class]).UTF8String, elem, axesc(ident).UTF8String, axesc([o accessibilityLabel]).UTF8String,
           axesc([o accessibilityValue]).UTF8String, axesc([o accessibilityHint]).UTF8String, tr,
           NSStringFromCGRect([o accessibilityFrame]).UTF8String, hid);
    // 14.INIX-934: a slider's real value (the line above has the "34%" the app says); not an `ax ` line, so sb865 check 1c still diffs the same lines. sim-ui gives idb's AXValue this number.
    if ([o isKindOfClass:UISlider.class]) printf("screenprobe: axvalue %.17g\n", (double)((UISlider *)o).value);
    if ([o isKindOfClass:UIPickerView.class])  // a picker's component is a slider for idb whose value is the selected row (one line per component)
        for (NSInteger c = 0; c < [(UIPickerView *)o numberOfComponents]; c++) printf("screenprobe: axvalue %ld\n", (long)[(UIPickerView *)o selectedRowInComponent:c]);
    if (elem) return n;
    NSArray *kids = [o accessibilityElements];
    if (!kids) {
        NSInteger c = [o accessibilityElementCount];
        if (c != NSNotFound && c > 0) {
            NSMutableArray *m = [NSMutableArray array];
            for (NSInteger i = 0; i < c; i++) { id k = [o accessibilityElementAtIndex:i]; if (k) [m addObject:k]; }
            kids = m;
        }
    }
    if (!kids && [o isKindOfClass:UIView.class]) kids = [(UIView *)o subviews];
    for (id k in kids) n += axwalk(pass, k, depth + 1);
    return n;
}
#ifdef SCREENPROBE_AX_MORE
@interface PickerSource : NSObject <UIPickerViewDataSource, UIPickerViewDelegate>
@end
@implementation PickerSource
- (NSInteger)numberOfComponentsInPickerView:(UIPickerView *)p { return 1; }
- (NSInteger)pickerView:(UIPickerView *)p numberOfRowsInComponent:(NSInteger)c { return 3; }
- (NSString *)pickerView:(UIPickerView *)p titleForRow:(NSInteger)r forComponent:(NSInteger)c { return @[ @"Red", @"Green", @"Blue" ][r]; }
@end
static PickerSource *pickersource;
// 14.INIX-934: a stepper, a segmented control, a slider at 0.337, a picker, a link, a static image, a disabled button, a header, a selected button,
// a search field and an element with no traits, in two columns below the five controls (frames in points of the 402 x 874 window)
static NSArray<UIView *> *axmore(void) {
    UIStepper *st = [[UIStepper alloc] initWithFrame:CGRectMake(20, 340, 94, 32)]; st.value = 3; st.maximumValue = 10; st.accessibilityIdentifier = @"probe.stepper";
    UILabel *hd = [[UILabel alloc] initWithFrame:CGRectMake(230, 340, 150, 30)]; hd.text = @"Section"; hd.accessibilityTraits = UIAccessibilityTraitHeader; hd.accessibilityIdentifier = @"probe.header";
    UISegmentedControl *sg = [[UISegmentedControl alloc] initWithItems:@[ @"One", @"Two", @"Three" ]]; sg.frame = CGRectMake(20, 385, 200, 32); sg.selectedSegmentIndex = 1; sg.accessibilityIdentifier = @"probe.segment";
    UIButton *sel = [UIButton buttonWithType:UIButtonTypeSystem]; sel.frame = CGRectMake(230, 385, 100, 32); [sel setTitle:@"Picked" forState:UIControlStateNormal]; sel.selected = YES; sel.accessibilityIdentifier = @"probe.selected";
    UISlider *s2 = [[UISlider alloc] initWithFrame:CGRectMake(20, 430, 200, 30)]; s2.value = 0.337; s2.accessibilityIdentifier = @"probe.slider2";
    UIButton *off = [UIButton buttonWithType:UIButtonTypeSystem]; off.frame = CGRectMake(230, 430, 100, 40); [off setTitle:@"Off" forState:UIControlStateNormal]; off.enabled = NO; off.accessibilityIdentifier = @"probe.disabled";
    UILabel *lk = [[UILabel alloc] initWithFrame:CGRectMake(20, 480, 100, 30)]; lk.text = @"Docs"; lk.isAccessibilityElement = YES; lk.accessibilityTraits = UIAccessibilityTraitLink; lk.accessibilityIdentifier = @"probe.link";
    UIImageView *im = [[UIImageView alloc] initWithFrame:CGRectMake(230, 480, 40, 40)]; im.backgroundColor = UIColor.redColor; im.isAccessibilityElement = YES; im.accessibilityLabel = @"Logo"; im.accessibilityTraits = UIAccessibilityTraitImage; im.accessibilityIdentifier = @"probe.image";
    UISearchTextField *se = [[UISearchTextField alloc] initWithFrame:CGRectMake(20, 525, 200, 34)]; se.placeholder = @"Find"; se.accessibilityIdentifier = @"probe.search";
    UIView *pl = [[UIView alloc] initWithFrame:CGRectMake(230, 525, 80, 30)]; pl.isAccessibilityElement = YES; pl.accessibilityLabel = @"Plain"; pl.accessibilityTraits = UIAccessibilityTraitNone; pl.accessibilityIdentifier = @"probe.plain";
    UIPickerView *pk = [[UIPickerView alloc] initWithFrame:CGRectMake(20, 570, 300, 120)]; pickersource = [PickerSource new]; pk.dataSource = pickersource; pk.delegate = pickersource; pk.accessibilityIdentifier = @"probe.picker";
    [pk selectRow:2 inComponent:0 animated:NO];
    UISwitch *w2 = [[UISwitch alloc] initWithFrame:CGRectMake(20, 700, 60, 32)]; w2.on = NO; w2.accessibilityIdentifier = @"probe.switch2";
    UITextField *t2 = [[UITextField alloc] initWithFrame:CGRectMake(120, 700, 150, 34)]; t2.text = @"Alice"; t2.accessibilityIdentifier = @"probe.field2";
    UITextField *t3 = [[UITextField alloc] initWithFrame:CGRectMake(20, 745, 150, 34)]; t3.secureTextEntry = YES; t3.text = @"hunter2"; t3.accessibilityIdentifier = @"probe.secure";
    UISlider *s3 = [[UISlider alloc] initWithFrame:CGRectMake(20, 790, 150, 30)]; s3.value = 0; s3.accessibilityIdentifier = @"probe.slider3";
    UISlider *s4 = [[UISlider alloc] initWithFrame:CGRectMake(200, 790, 150, 30)]; s4.value = 1; s4.accessibilityIdentifier = @"probe.slider4";
    return @[ st, hd, sg, sel, s2, off, lk, im, se, pl, pk, w2, t2, t3, s3, s4 ];
}
#endif
#ifdef SCREENPROBE_AX_TRAITS
// 14.INIX-934: one plain view per accessibility trait, so that idb's name for each trait bit (and the type it gives) is on record. Bits 0 to 39 one by one, the
// Toggle bit, and some pairs; four columns of 80 x 12 points from y 700 (the five controls stay above).
static NSArray<UIView *> *axmore(void) {
    NSMutableArray *a = [NSMutableArray array];
    unsigned long long t[64]; int n = 0;
    for (int i = 0; i < 40; i++) t[n++] = 1ULL << i;
    t[n++] = 0x20000000000000ULL; t[n++] = 0x0ULL;
    static const unsigned long long pairs[] = { 0x10040ULL, 0x41ULL, 0x3ULL, 0x1001ULL, 0x5ULL, 0x20000000000008ULL, 0x401ULL, 0x40001ULL };
    for (size_t i = 0; i < sizeof pairs / sizeof *pairs; i++) t[n++] = pairs[i];
    for (int i = 0; i < n; i++) {
        UIView *v = [[UIView alloc] initWithFrame:CGRectMake(20 + (i % 4) * 90, 700 + (i / 4) * 14, 80, 12)];
        v.isAccessibilityElement = YES; v.accessibilityLabel = [NSString stringWithFormat:@"T%llx", t[i]]; v.accessibilityTraits = t[i];
        v.accessibilityIdentifier = [NSString stringWithFormat:@"probe.trait.%llx", t[i]];
        [a addObject:v];
    }
    return a;
}
#endif
#if defined(SCREENPROBE_AX_PAIRS) || defined(SCREENPROBE_AX_MIXED)
// 14.INIX-934: the trait bits that give idb a type, in pairs (PAIRS), and with the bits that change a subrole, a description or the enabled flag, and bits 40 to 63 on
// their own (MIXED). About 90 views each: the dump of more makes the simulator slow. Six columns of 60 x 10 points, 12 points apart, from y 335.
static NSArray<UIView *> *axmore(void) {
    static const unsigned long long ty[] = { 0x20000000000000ULL, 0x1ULL, 0x20ULL, 0x400000ULL, 0x2ULL, 0x4ULL, 0x1000000000ULL, 0x40ULL, 0x2000000000ULL, 0x1000ULL, 0x10000ULL,
                                             0x40000ULL, 0x100000ULL, 0x10000000ULL };
    static const unsigned long long ex[] = { 0x400ULL, 0x1000000ULL, 0x8ULL, 0x8000000ULL, 0x100ULL };
    NSMutableArray *a = [NSMutableArray array];
    NSMutableArray<NSNumber *> *t = [NSMutableArray array];
    size_t nt = sizeof ty / sizeof *ty, ne = sizeof ex / sizeof *ex;
#ifdef SCREENPROBE_AX_PAIRS
    for (size_t i = 0; i < nt; i++) for (size_t j = i + 1; j < nt; j++) [t addObject:@(ty[i] | ty[j])];
#else
    for (size_t i = 0; i < nt; i++) for (size_t j = 0; j < ne; j++) [t addObject:@(ty[i] | ex[j])];
    for (int b = 40; b < 64; b++) if (b != 53) [t addObject:@(1ULL << b)];
#endif
    for (NSUInteger i = 0; i < t.count; i++) {
        unsigned long long v = t[i].unsignedLongLongValue;
        UIView *w = [[UIView alloc] initWithFrame:CGRectMake(10 + (i % 6) * 64, 335 + (i / 6) * 12, 60, 10)];
        w.isAccessibilityElement = YES; w.accessibilityLabel = [NSString stringWithFormat:@"T%llx", v]; w.accessibilityTraits = v;
        w.accessibilityIdentifier = [NSString stringWithFormat:@"probe.trait.%llx", v];
        [a addObject:w];
    }
    return a;
}
#endif
static NSArray<UIView *> *axviews;  // removed after the dump, so the last frame stays the fixed test pattern
static void axcontrols(UIView *root) {
    UILabel *l = [[UILabel alloc] initWithFrame:CGRectMake(20, 120, 200, 30)]; l.text = @"iNIX probe"; l.accessibilityIdentifier = @"probe.label";
    UIButton *b = [UIButton buttonWithType:UIButtonTypeSystem]; b.frame = CGRectMake(20, 160, 100, 40);
    [b setTitle:@"Tap" forState:UIControlStateNormal]; b.accessibilityIdentifier = @"probe.button";
    UISwitch *w = [[UISwitch alloc] initWithFrame:CGRectMake(20, 210, 60, 32)]; w.on = YES; w.accessibilityIdentifier = @"probe.switch";
    UISlider *sl = [[UISlider alloc] initWithFrame:CGRectMake(20, 250, 200, 30)]; sl.value = 0.5; sl.accessibilityIdentifier = @"probe.slider";
    UITextField *tf = [[UITextField alloc] initWithFrame:CGRectMake(20, 290, 200, 34)]; tf.placeholder = @"Name"; tf.accessibilityIdentifier = @"probe.field";
    axviews = @[ l, b, w, sl, tf ];
#if defined(SCREENPROBE_AX_MORE) || defined(SCREENPROBE_AX_TRAITS) || defined(SCREENPROBE_AX_PAIRS) || defined(SCREENPROBE_AX_MIXED)  // 14.INIX-934: more controls, for the Mac idb oracle only (oracle934.sh); the Linux lanes build without them, so their tree stays the five controls
    axviews = [axviews arrayByAddingObjectsFromArray:axmore()];
#endif
    for (UIView *v in axviews) [root addSubview:v];
}
#ifndef SCREENPROBE_AX_KEEP
static void axremove(void) {
    for (UIView *v in axviews) [v removeFromSuperview];
}
static void axwait(NSString *reply, NSTimeInterval deadline) {
    if ([[NSFileManager defaultManager] fileExistsAtPath:reply] || NSProcessInfo.processInfo.systemUptime >= deadline) {
        axremove();
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 4), dispatch_get_main_queue(), ^{ axwait(reply, deadline); });
}
#endif
// 14.INIX-925: the runtime pass counts the tree without printing, once a second, from 1 s after the bundle load. It prints once, with the same code as before,
// when the count differs from the public pass and is the same as at the last check, or at the 61st check (about 61 s). On a slow run the first print came too early (CI job
// 139311324749: the runtime pass saw the 31 elements of the public pass, the Mac sees 9, so the accessibility tree gate failed on that run only). A tree that never
// changes still prints at the 61st check and fails the gate as before. The printed lines, their order and the gate are the same.
static void axruntime(UIWindow *win, int pub, double delay, int checks, int last) {
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(delay * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
        int c = axwalk(NULL, win, 0);
        int same = (c != pub && c == last) ? 1 : 0;
        if (!same && checks < 60) { axruntime(win, pub, 1.0, checks + 1, c); return; }
        int rt = axwalk("runtime", win, 0);
        printf("screenprobe: ax end public %d runtime %d\n", pub, rt); fflush(stdout);
#ifndef SCREENPROBE_AX_KEEP  // 14.INIX-922: the Mac idb oracle builds with it, so that the controls stay on screen for `idb ui describe-all`
        // Keep the controls on screen until the bridge publishes its independent reply.
        const char *path = getenv("INIX_SCREENPROBE_AX_REQUEST");
        NSString *request = path ? @(path) : nil;
        if (request && [@"" writeToFile:request atomically:YES encoding:NSUTF8StringEncoding error:NULL])
            axwait([request stringByAppendingString:@".done"], NSProcessInfo.processInfo.systemUptime + 30);
        else
            axremove();
#endif
    });
}
static void axdump(UIWindow *win) {
    int pub = axwalk("public", win, 0); fflush(stdout);
    void *h = dlopen("/usr/lib/libAccessibility.dylib", RTLD_NOW);
    int (*get)(void) = h ? (int (*)(void))dlsym(h, "_AXSApplicationAccessibilityEnabled") : NULL;
    void (*set)(int) = h ? (void (*)(int))dlsym(h, "_AXSApplicationAccessibilitySetEnabled") : NULL;
    printf("screenprobe: ax runtime lib %s enabled-before %d\n", get && set ? "found" : "missing", get ? get() : -1);
    printf("screenprobe: dump pid %d\n", (int)getpid());  // 14.INIX-934: the process that makes this dump (sim-ui gives idb's pid field this value); not an `ax` line, as sb865 check 1c diffs the `ax` lines against the Mac
    const char *root = getenv("IPHONE_SIMULATOR_ROOT") ?: getenv("SIMULATOR_ROOT") ?: "";
    if (set) set(1);
    NSBundle *bu = [NSBundle bundleWithPath:[@(root) stringByAppendingString:@"/System/Library/AccessibilityBundles/UIKit.axbundle"]];
    NSError *err = nil; BOOL ok = bu && [bu loadAndReturnError:&err];
    if (ok) printf("screenprobe: ax runtime bundle UIKit.axbundle loaded enabled-after %d\n", get ? get() : -1);
    else if (!bu) printf("screenprobe: ax runtime bundle UIKit.axbundle missing enabled-after %d\n", get ? get() : -1);
    else printf("screenprobe: ax runtime bundle UIKit.axbundle error %s %ld enabled-after %d\n", err.domain.UTF8String, (long)err.code, get ? get() : -1);
    fflush(stdout);
    axruntime(win, pub, 1.0, 0, -1);
}
@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property (strong, nonatomic) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)o {
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    PatternController *vc = [PatternController new]; vc.view = [[PatternView alloc] initWithFrame:self.window.bounds];
    self.window.rootViewController = vc; [self.window makeKeyAndVisible];
    if (AX_ON) axcontrols(vc.view);
    dump("connect");
}
- (void)sceneDidBecomeActive:(UIScene *)scene {
    dump("active"); cadisplay("active");  // 14.INIX-809 A1: CoreAnimation's display once more with the scene active, as the Mac reference has it
    startticks();
    static BOOL axdone;
    if (AX_ON && !axdone) { axdone = YES;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{ axdump(self.window); }); }
}
@end
int main(int argc, char **argv) {
    printf("screenprobe: started\n"); fflush(stdout);
    // 14.INIX-807: SCREENPROBE_DIRECT=1: the main screen as backboardd reports it, before UIApplicationMain (no scene or RunningBoard needed)
    // 14.INIX-807: SCREENPROBE_DIRECT=1: CoreAnimation's main display before UIApplicationMain (no scene or RunningBoard needed), read on
    // another queue and given 20 s, so that a read that blocks prints "timeout"
    if (getenv("SCREENPROBE_DIRECT")) {
        dispatch_semaphore_t done = dispatch_semaphore_create(0);
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{ cadisplay("direct"); dispatch_semaphore_signal(done); });
        if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 20 * NSEC_PER_SEC))) { printf("screenprobe: direct cadisplay timeout\n"); fflush(stdout); }
    }
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass(AppDelegate.class)); }
}
