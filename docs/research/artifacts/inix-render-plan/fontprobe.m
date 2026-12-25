// 14.INIX-807 text-pixel gap probe: which font file UIKit's system font comes from (path, size, SHA-256), and the same string drawn
// with CoreText straight into a bitmap with and without antialiasing (hash each). Run on Linux (sim-run) and on the Mac (simctl spawn).
#import <Foundation/Foundation.h>
#import <CoreText/CoreText.h>
#import <CommonCrypto/CommonDigest.h>
#import <UIKit/UIKit.h>
static unsigned long long fnv(const unsigned char *p, size_t n) { unsigned long long h = 1469598103934665603ULL; for (size_t i = 0; i < n; i++) { h ^= p[i]; h *= 1099511628211ULL; } return h; }
static void draw(CTFontRef f, bool aa, bool smooth, const char *tag) {
    size_t W = 200, H = 40; CGColorSpaceRef cs = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef c = CGBitmapContextCreate(NULL, W, H, 8, W * 4, cs, (CGBitmapInfo)kCGImageAlphaPremultipliedLast);
    CGContextSetRGBFillColor(c, 1, 1, 1, 1); CGContextFillRect(c, CGRectMake(0, 0, W, H));
    CGContextSetShouldAntialias(c, aa); CGContextSetAllowsFontSmoothing(c, smooth); CGContextSetShouldSmoothFonts(c, smooth);
    NSAttributedString *s = [[NSAttributedString alloc] initWithString:@"Hello iNIX" attributes:@{(id)kCTFontAttributeName: (__bridge id)f}];
    CTLineRef l = CTLineCreateWithAttributedString((__bridge CFAttributedStringRef)s);
    CGFloat asc, desc, lead; double w = CTLineGetTypographicBounds(l, &asc, &desc, &lead);
    CGContextSetTextPosition(c, 4, 10); CTLineDraw(l, c);
    printf("%s width %.6f ascent %.6f descent %.6f fnv %016llx\n", tag, w, asc, desc, fnv(CGBitmapContextGetData(c), W * H * 4));
}
int main(void) {
    @autoreleasepool {
        UIFont *u = [UIFont systemFontOfSize:20];
        printf("uifont name %s family %s\n", u.fontName.UTF8String, u.familyName.UTF8String);
        CTFontRef f = (__bridge CTFontRef)u;
        NSURL *url = (__bridge_transfer NSURL *)CTFontCopyAttribute(f, kCTFontURLAttribute);
        NSData *d = url ? [NSData dataWithContentsOfURL:url] : nil;
        unsigned char md[32]; if (d) CC_SHA256(d.bytes, (CC_LONG)d.length, md);
        printf("font url %s bytes %lu sha256 ", url.path.UTF8String ?: "-", (unsigned long)d.length);
        for (int i = 0; i < 32 && d; i++) printf("%02x", md[i]); printf("\n");
        NSString *ver = (__bridge_transfer NSString *)CTFontCopyName(f, kCTFontVersionNameKey);
        printf("font version %s\n", ver.UTF8String ?: "-");
        printf("os %s\n", [NSProcessInfo processInfo].operatingSystemVersionString.UTF8String);
        draw(f, true, true, "aa+smooth"); draw(f, true, false, "aa"); draw(f, false, false, "noaa");
        CTFontRef h = CTFontCreateWithName(CFSTR("Helvetica"), 20, NULL); draw(h, true, false, "helvetica-aa"); draw(h, false, false, "helvetica-noaa");
    }
    return 0;
}
