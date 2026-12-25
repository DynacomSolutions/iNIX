// 14.INIX-807 / 14.INIX-809: the system button's title in the CPU render (docs/research/inix-render-plan.md section 8). Builds the cpurender view tree
// (red box, UILabel, system UIButton), optionally set up for a screen scale (BTNPROBE_SCALE: trait displayScale, contentScaleFactor, contentsScale),
// prints the layout facts of every view (frame in root coordinates, contents scale; fonts and resolved colours of labels; the traits), renders it on
// the CPU with -[CALayer renderInContext:] and writes the PNG. Lines start with "btnprobe:" so Linux and Mac outputs compare line by line.
#import <UIKit/UIKit.h>
#import <ImageIO/ImageIO.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
static NSString *rgba(UIColor *c, UITraitCollection *t) {
    CGFloat r = -1, g = -1, b = -1, a = -1; [[c resolvedColorWithTraitCollection:t] getRed:&r green:&g blue:&b alpha:&a];
    return [NSString stringWithFormat:@"%.6f %.6f %.6f %.6f", r, g, b, a];
}
static void facts(UIView *v, UIView *root, int depth) {
    CGRect f = [v convertRect:v.bounds toView:root];
    printf("btnprobe: view %*s%s frame %s scale %g layer %g\n", depth * 2, "", NSStringFromClass(v.class).UTF8String, NSStringFromCGRect(f).UTF8String,
           v.contentScaleFactor, v.layer.contentsScale);
    if ([v isKindOfClass:UILabel.class]) {
        UILabel *l = (UILabel *)v; UIFont *ft = l.font;
        printf("btnprobe: label %*s\"%s\" font %s %s size %.6f weight? ascender %.6f descender %.6f leading %.6f lineHeight %.6f capHeight %.6f xHeight %.6f\n",
               depth * 2, "", l.text.UTF8String, ft.fontName.UTF8String, ft.familyName.UTF8String, ft.pointSize, ft.ascender, ft.descender, ft.leading,
               ft.lineHeight, ft.capHeight, ft.xHeight);
        printf("btnprobe: label %*scolor %s align %ld intrinsic %s textRect %s\n", depth * 2, "", rgba(l.textColor, l.traitCollection).UTF8String,
               (long)l.textAlignment, NSStringFromCGSize(l.intrinsicContentSize).UTF8String,
               NSStringFromCGRect([l textRectForBounds:l.bounds limitedToNumberOfLines:l.numberOfLines]).UTF8String);
    }
    if ([v isKindOfClass:UIButton.class]) {
        UIButton *b = (UIButton *)v;
        printf("btnprobe: button tint %s configuration %s intrinsic %s\n", rgba(b.tintColor, b.traitCollection).UTF8String,
               b.configuration ? "yes" : "no", NSStringFromCGSize(b.intrinsicContentSize).UTF8String);
    }
    for (UIView *s in v.subviews) facts(s, root, depth + 1);
}
int main(int argc, char **argv) {
    @autoreleasepool {
        const char *out = argc > 1 ? argv[1] : "btn.png";
        size_t W = 240, H = 120;
        UIView *v = [[UIView alloc] initWithFrame:CGRectMake(0, 0, W, H)];
        v.backgroundColor = [UIColor colorWithRed:0.95 green:0.95 blue:1 alpha:1];
        UIView *box = [[UIView alloc] initWithFrame:CGRectMake(10, 10, 60, 60)];
        box.backgroundColor = UIColor.systemRedColor; box.layer.cornerRadius = 12; [v addSubview:box];
        UILabel *l = [[UILabel alloc] initWithFrame:CGRectMake(80, 20, 150, 30)]; l.text = @"Hello iNIX"; l.font = [UIFont systemFontOfSize:20]; [v addSubview:l];
        UIButton *b = [UIButton buttonWithType:UIButtonTypeSystem];
        [b setTitle:@"Tap" forState:UIControlStateNormal]; b.frame = CGRectMake(80, 70, 80, 30); [v addSubview:b];
        // the scale to force: argv[2] (sim-run starts the program with a clean environment), or BTNPROBE_SCALE
        const char *force = argc > 2 ? argv[2] : getenv("BTNPROBE_SCALE");
        if (force) {
            CGFloat s = atof(force);

            [v.traitOverrides setDisplayScale:s];
            [v updateTraitsIfNeeded]; [b updateTraitsIfNeeded];  // without these the button keeps displayScale 1 and centres its title on whole points
            NSMutableArray *q = [NSMutableArray arrayWithObject:v];
            while (q.count) { UIView *x = q.lastObject; [q removeLastObject]; x.contentScaleFactor = s; [q addObjectsFromArray:x.subviews]; }
            [v setNeedsLayout]; [v layoutIfNeeded];
            q = [NSMutableArray arrayWithObject:v];
            while (q.count) { UIView *x = q.lastObject; [q removeLastObject]; x.contentScaleFactor = s; x.layer.contentsScale = s; [x setNeedsDisplay]; [q addObjectsFromArray:x.subviews]; }
        }
        [v layoutIfNeeded];
        UITraitCollection *t = b.traitCollection;
        printf("btnprobe: screen scale %g traits displayScale %g idiom %ld legibility %ld sizeCategory %s style %ld contrast %ld\n", UIScreen.mainScreen.scale,
               t.displayScale, (long)t.userInterfaceIdiom, (long)t.legibilityWeight, t.preferredContentSizeCategory.UTF8String, (long)t.userInterfaceStyle,
               (long)t.accessibilityContrast);
        facts(v, v, 0);
        CGColorSpaceRef cs = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        CGContextRef ctx = CGBitmapContextCreate(NULL, W, H, 8, W * 4, cs, (CGBitmapInfo)kCGImageAlphaPremultipliedLast);
        CGContextTranslateCTM(ctx, 0, H); CGContextScaleCTM(ctx, 1, -1);
        [v.layer renderInContext:ctx];
        const unsigned char *px = CGBitmapContextGetData(ctx); uint64_t h = 1469598103934665603ULL, hb = h;
        for (size_t i = 0; i < W * H * 4; i++) h = (h ^ px[i]) * 1099511628211ULL;
        for (size_t y = 70; y < 100; y++) for (size_t x = 80; x < 160; x++) for (int k = 0; k < 4; k++) hb = (hb ^ px[(y * W + x) * 4 + k]) * 1099511628211ULL;
        printf("btnprobe: render %zux%zu fnv %016llx button-area fnv %016llx\n", W, H, (unsigned long long)h, (unsigned long long)hb);
        CGImageRef img = CGBitmapContextCreateImage(ctx);
        CGImageDestinationRef d = CGImageDestinationCreateWithURL((__bridge CFURLRef)[NSURL fileURLWithPath:@(out)], (__bridge CFStringRef)UTTypePNG.identifier, 1, NULL);
        CGImageDestinationAddImage(d, img, NULL); CGImageDestinationFinalize(d);
    }
    return 0;
}
