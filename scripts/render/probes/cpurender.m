// Render probe for docs/research/inix-render-plan.md: draws a small UIKit (iOS simulator) or AppKit (macOS) view tree
// on the CPU with CALayer -renderInContext: and prints a hash of the pixels. No render server, no window server, no scene.
// Build: clang -fobjc-arc -framework UIKit|AppKit -framework QuartzCore -framework ImageIO -framework CoreServices
#import <Foundation/Foundation.h>
#import <QuartzCore/QuartzCore.h>
#import <ImageIO/ImageIO.h>
#if TARGET_OS_IPHONE
#import <UIKit/UIKit.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#else
#import <AppKit/AppKit.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#endif

static unsigned long long fnv(const unsigned char *p, size_t n) {
    unsigned long long h = 1469598103934665603ULL;
    for (size_t i = 0; i < n; i++) { h ^= p[i]; h *= 1099511628211ULL; }
    return h;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        const char *out = argc > 1 ? argv[1] : "render.png";
        size_t W = 240, H = 120;
        CALayer *root;
#if TARGET_OS_IPHONE
        UIView *v = [[UIView alloc] initWithFrame:CGRectMake(0, 0, W, H)];
        v.backgroundColor = [UIColor colorWithRed:0.95 green:0.95 blue:1 alpha:1];
        UIView *box = [[UIView alloc] initWithFrame:CGRectMake(10, 10, 60, 60)];
        box.backgroundColor = UIColor.systemRedColor; box.layer.cornerRadius = 12;
        [v addSubview:box];
        UILabel *l = [[UILabel alloc] initWithFrame:CGRectMake(80, 20, 150, 30)];
        l.text = @"Hello iNIX"; l.font = [UIFont systemFontOfSize:20];
        [v addSubview:l];
        UIButton *b = [UIButton buttonWithType:UIButtonTypeSystem];
        [b setTitle:@"Tap" forState:UIControlStateNormal]; b.frame = CGRectMake(80, 70, 80, 30);
        [v addSubview:b];
        [v layoutIfNeeded];
        root = v.layer;
        printf("platform ios-sim screen scale %g bounds %s\n", UIScreen.mainScreen.scale, NSStringFromCGRect(UIScreen.mainScreen.bounds).UTF8String);
#else
        NSView *v = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, W, H)];
        v.wantsLayer = YES; v.layer.backgroundColor = CGColorCreateSRGB(0.95, 0.95, 1, 1);
        NSView *box = [[NSView alloc] initWithFrame:NSMakeRect(10, 50, 60, 60)];
        box.wantsLayer = YES; box.layer.backgroundColor = NSColor.systemRedColor.CGColor; box.layer.cornerRadius = 12;
        [v addSubview:box];
        NSTextField *l = [NSTextField labelWithString:@"Hello iNIX"]; l.font = [NSFont systemFontOfSize:20];
        l.frame = NSMakeRect(80, 70, 150, 30); [v addSubview:l];
        [v layoutSubtreeIfNeeded]; [v displayIfNeeded];
        root = v.layer;
        printf("platform macos\n");
#endif
        CGColorSpaceRef cs = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        CGContextRef ctx = CGBitmapContextCreate(NULL, W, H, 8, W * 4, cs, kCGImageAlphaPremultipliedLast);
#if TARGET_OS_IPHONE
        CGContextTranslateCTM(ctx, 0, H); CGContextScaleCTM(ctx, 1, -1);
#endif
        [root renderInContext:ctx];
        const unsigned char *px = CGBitmapContextGetData(ctx);
        size_t nonbg = 0;
        for (size_t i = 0; i < W * H; i++) if (!(px[4*i] == px[0] && px[4*i+1] == px[1] && px[4*i+2] == px[2])) nonbg++;
        printf("render %zux%zu fnv %016llx nonbg %zu\n", W, H, fnv(px, W * H * 4), nonbg);
        CGImageRef img = CGBitmapContextCreateImage(ctx);
        CFURLRef url = CFURLCreateFromFileSystemRepresentation(NULL, (const UInt8 *)out, strlen(out), false);
        CGImageDestinationRef d = CGImageDestinationCreateWithURL(url, (__bridge CFStringRef)UTTypePNG.identifier, 1, NULL);
        CGImageDestinationAddImage(d, img, NULL);
        printf("png %s\n", CGImageDestinationFinalize(d) ? "ok" : "failed");
#if !TARGET_OS_IPHONE
        // AppKit's own CPU path: drawRect: of every view into a bitmap (what NSView snapshot tests use), no window.
        NSView *w = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, W, H)];
        NSBox *bx = [[NSBox alloc] initWithFrame:NSMakeRect(10, 50, 60, 60)];
        bx.boxType = NSBoxCustom; bx.fillColor = NSColor.systemRedColor; bx.cornerRadius = 12; bx.borderWidth = 0;
        [w addSubview:bx];
        NSTextField *l2 = [NSTextField labelWithString:@"Hello iNIX"]; l2.font = [NSFont systemFontOfSize:20];
        l2.frame = NSMakeRect(80, 70, 150, 30); [w addSubview:l2];
        NSButton *bt = [NSButton buttonWithTitle:@"Tap" target:nil action:nil]; bt.frame = NSMakeRect(80, 20, 80, 30);
        [w addSubview:bt];
        NSBitmapImageRep *rep = [w bitmapImageRepForCachingDisplayInRect:w.bounds];
        [w cacheDisplayInRect:w.bounds toBitmapImageRep:rep];
        const unsigned char *p2 = rep.bitmapData; size_t n2 = rep.bytesPerRow * rep.pixelsHigh, nb2 = 0;
        for (size_t i = 0; i + 3 < n2; i += 4) if (p2[i + 3]) nb2++;
        printf("cache %ldx%ld fnv %016llx opaque %zu\n", (long)rep.pixelsWide, (long)rep.pixelsHigh, fnv(p2, n2), nb2);
        NSData *png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        NSString *o2 = [[NSString stringWithUTF8String:out] stringByAppendingString:@".cache.png"];
        printf("png2 %s\n", [png writeToFile:o2 atomically:NO] ? "ok" : "failed");
        CFArrayRef sc = NULL; (void)sc;
        uint32_t nd = 0; CGError e = CGGetActiveDisplayList(0, NULL, &nd);
        printf("CGGetActiveDisplayList err %d count %u\n", e, nd);
        fflush(stdout);
        [NSApplication sharedApplication];
        printf("NSApplication ok\n");
#endif
    }
    return 0;
}
