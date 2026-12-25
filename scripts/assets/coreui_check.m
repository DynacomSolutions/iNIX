// Decode every rendition of Assets.car files through CoreUI and print size and pixel hash (4.INIX-234). macOS only.
//   clang -fobjc-arc -framework Foundation -framework CoreGraphics -o coreui_check scripts/assets/coreui_check.m && ./coreui_check A.car B.car
// Per car, lines "CAR path", then "R <rendition name> <type> <w>x<h> <sha256>" for every rendition CoreUI can decode to a CGImage (pixels drawn as premultiplied RGBA in sRGB,
// rows without padding), "E <rendition name> <reason>" for every one it cannot, and "N <image name> <w>x<h> <scale> <sha256>" for the named images of CUICatalog.
// Private CoreUI API (CUICatalog, CUIThemeStore), found with `nm`/class-dump knowledge of the Xcode 26.0 runner; every call is guarded and reported.
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <CommonCrypto/CommonDigest.h>
#import <dlfcn.h>
#import <objc/message.h>
#import <objc/runtime.h>

// type and scale clash with Foundation selectors of another return type, so they are sent by hand.
static long long TypeOf(id o) { return ((long long (*)(id, SEL))objc_msgSend)(o, NSSelectorFromString(@"type")); }
static double ScaleOf(id o) { return ((double (*)(id, SEL))objc_msgSend)(o, NSSelectorFromString(@"scale")); }

@interface NSObject (CoreUIPrivate)
- (instancetype)initWithURL:(NSURL *)url error:(NSError **)error;
- (id)_themeStore;
- (NSArray *)allAssetKeys;
- (NSArray *)allImageNames;
- (NSArray *)imagesWithName:(NSString *)name;
- (id)renditionWithKey:(const void *)key;
- (const void *)keyList;
- (CGImageRef)unslicedImage;
- (CGImageRef)image;
- (NSString *)name;
@end

static NSString *Hash(CGImageRef img, size_t *w, size_t *h) {
    *w = CGImageGetWidth(img); *h = CGImageGetHeight(img);
    CGColorSpaceRef cs = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    NSMutableData *buf = [NSMutableData dataWithLength:(*w) * (*h) * 4];
    CGContextRef cx = CGBitmapContextCreate(buf.mutableBytes, *w, *h, 8, (*w) * 4, cs, kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    CGContextSetBlendMode(cx, kCGBlendModeCopy);
    CGContextDrawImage(cx, CGRectMake(0, 0, *w, *h), img);
    if (getenv("COREUI_DUMP") && *w * *h <= 400) { NSMutableString *x = [NSMutableString stringWithFormat:@"X %zux%zu alpha-info %u first-pixels", *w, *h, (unsigned)CGImageGetAlphaInfo(img)]; for (int i = 0; i < 8 * 4; i++) [x appendFormat:@"%s%02x", i % 4 ? "" : " ", ((unsigned char *)buf.bytes)[i]]; printf("%s\n", x.UTF8String); }
    // 7.INIX-239: COREUI_PIXELS=WxH prints the decoded pixels of the images of that size (base64 of premultiplied RGBA, 76 columns)
    if (getenv("COREUI_PIXELS") && *getenv("COREUI_PIXELS") && [[NSString stringWithFormat:@"%zux%zu", *w, *h] isEqualToString:[NSString stringWithUTF8String:getenv("COREUI_PIXELS")]])
        printf("PIXELS %zux%zu\n%s\nENDPIXELS\n", *w, *h, [buf base64EncodedStringWithOptions:NSDataBase64Encoding76CharacterLineLength | NSDataBase64EncodingEndLineWithLineFeed].UTF8String);
    unsigned char d[CC_SHA256_DIGEST_LENGTH]; CC_SHA256(buf.bytes, (CC_LONG)buf.length, d);
    NSMutableString *s = [NSMutableString string]; for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++) [s appendFormat:@"%02x", d[i]];
    CGContextRelease(cx); CGColorSpaceRelease(cs); return s;
}

static void Dump(Class c, const char *tag) {
    for (; c && c != [NSObject class]; c = class_getSuperclass(c)) {
        unsigned n = 0; Method *m = class_copyMethodList(c, &n); NSMutableArray *names = [NSMutableArray array];
        for (unsigned i = 0; i < n; i++) { NSString *sel = NSStringFromSelector(method_getName(m[i])); if ([sel rangeOfString:@"enditionKey"].length || [sel rangeOfString:@"allRendition"].length || [sel rangeOfString:@"renditionWith"].length || [sel rangeOfString:@"allAsset"].length) [names addObject:sel]; }
        free(m); printf("M %s %s: %s\n", tag, class_getName(c), [names componentsJoinedByString:@" "].UTF8String);
    }
}

int main(int argc, char **argv) {
    @autoreleasepool {
        void *h = dlopen("/System/Library/PrivateFrameworks/CoreUI.framework/CoreUI", RTLD_NOW);
        printf("CoreUI dlopen %s\n", h ? "ok" : dlerror());
        Class cls = NSClassFromString(@"CUICatalog"); printf("CUICatalog %s\n", cls ? "found" : "missing");
        int bad = 0;
        for (int a = 1; a < argc; a++) {
            NSString *path = [NSString stringWithUTF8String:argv[a]]; printf("CAR %s\n", argv[a]);
            @try {
                NSError *err = nil; id cat = [[cls alloc] initWithURL:[NSURL fileURLWithPath:path] error:&err];
                if (!cat) { printf("E catalog %s\n", err.localizedDescription.UTF8String); bad++; continue; }
                id store = [cat _themeStore]; if (a == 1) Dump([store class], "store");
                SEL sk = [store respondsToSelector:NSSelectorFromString(@"allRenditionKeys")] ? NSSelectorFromString(@"allRenditionKeys") : NSSelectorFromString(@"allAssetKeys");
                @try {
                    NSArray *keys = [store respondsToSelector:sk] ? ((id (*)(id, SEL))objc_msgSend)(store, sk) : nil;
                    printf("keys %lu selector %s class %s\n", (unsigned long)keys.count, NSStringFromSelector(sk).UTF8String, keys.count ? NSStringFromClass([keys[0] class]).UTF8String : "-");
                    for (id k in keys) {
                        @try {
                            id r = [store renditionWithKey:[k respondsToSelector:@selector(keyList)] ? [k keyList] : [(NSData *)k bytes]]; NSString *name = [r name] ?: @"?"; CGImageRef img = [r unslicedImage];
                            if (!img) { printf("E %s %lld no-image\n", name.UTF8String, TypeOf(r)); continue; }
                            size_t w, hh; NSString *sha = Hash(img, &w, &hh);
                            printf("R %s %lld %zux%zu %s\n", name.UTF8String, TypeOf(r), w, hh, sha.UTF8String);
                        } @catch (NSException *e) { printf("E rendition %s\n", e.reason.UTF8String); bad++; }
                    }
                } @catch (NSException *e) { printf("E keys %s\n", e.reason.UTF8String); bad++; }
                for (NSString *n in [cat allImageNames]) {
                    for (id ni in [cat imagesWithName:n]) {
                        @try {
                            if (![ni respondsToSelector:@selector(image)]) { printf("N %s %s\n", n.UTF8String, NSStringFromClass([ni class]).UTF8String); continue; }
                            CGImageRef img = [ni image]; if (!img) { printf("N %s no-image\n", n.UTF8String); continue; }
                            size_t w, hh; NSString *sha = Hash(img, &w, &hh); printf("N %s %zux%zu %.0f %s\n", n.UTF8String, w, hh, ScaleOf(ni), sha.UTF8String);
                        } @catch (NSException *e) { printf("E named %s %s\n", n.UTF8String, e.reason.UTF8String); }
                    }
                }
            } @catch (NSException *e) { printf("E car %s\n", e.reason.UTF8String); bad++; }
        }
        printf("DONE bad=%d\n", bad);
    }
    return 0;
}
