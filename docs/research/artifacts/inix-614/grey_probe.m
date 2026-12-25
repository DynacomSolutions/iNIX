// INIX-614 probe: draw a GA8 grey image into the coreui_check context (sRGB, premultiplied RGBA, copy) and write the pixels.
//   probe car OUT.rgba             the 1024x1024 rendition of the car through CUICatalog (as coreui_check)
//   probe raw IN.ga8 W H OUT.rgba  the same bytes through CGImageCreate (plain data provider)
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <dlfcn.h>
#import <objc/message.h>
@interface NSObject (P)
- (instancetype)initWithURL:(NSURL *)url error:(NSError **)error;
- (id)_themeStore; - (NSArray *)allAssetKeys; - (id)renditionWithKey:(const void *)key; - (const void *)keyList; - (CGImageRef)unslicedImage; - (NSString *)name;
@end
static void Draw(CGImageRef img, const char *out) {
    size_t w = CGImageGetWidth(img), h = CGImageGetHeight(img);
    printf("image %zux%zu bpc %zu bpp %zu bpr %zu bitmapinfo 0x%x alpha %u cs %s\n", w, h, CGImageGetBitsPerComponent(img), CGImageGetBitsPerPixel(img), CGImageGetBytesPerRow(img), (unsigned)CGImageGetBitmapInfo(img), (unsigned)CGImageGetAlphaInfo(img), [(__bridge NSString *)CGColorSpaceCopyName(CGImageGetColorSpace(img)) UTF8String]);
    CGColorSpaceRef cs = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    NSMutableData *buf = [NSMutableData dataWithLength:w * h * 4];
    CGContextRef cx = CGBitmapContextCreate(buf.mutableBytes, w, h, 8, w * 4, cs, kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    CGContextSetBlendMode(cx, kCGBlendModeCopy);
    CGContextDrawImage(cx, CGRectMake(0, 0, w, h), img);
    [buf writeToFile:[NSString stringWithUTF8String:out] atomically:NO];
    printf("wrote %s\n", out);
}
int main(int argc, char **argv) {
    @autoreleasepool {
        Dl_info di; if (dladdr((void *)CGContextDrawImage, &di)) printf("CG %s base %p sym %p\n", di.dli_fname, di.dli_fbase, (void *)CGContextDrawImage);
        if (argc == 4 && !strcmp(argv[1], "car")) {
            dlopen("/System/Library/PrivateFrameworks/CoreUI.framework/CoreUI", RTLD_NOW);
            id cat = [[NSClassFromString(@"CUICatalog") alloc] initWithURL:[NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[2]]] error:nil];
            id store = [cat _themeStore];
            for (id k in [store allAssetKeys]) {
                id r = [store renditionWithKey:[k keyList]]; CGImageRef img = [r unslicedImage];
                if (img && CGImageGetWidth(img) == 1024 && CGImageGetHeight(img) == 1024) { printf("rendition %s class %s\n", [r name].UTF8String, object_getClassName(r)); Draw(img, argv[3]); return 0; }
            }
            printf("no 1024 image\n"); return 1;
        }
        if (argc == 6 && !strcmp(argv[1], "raw")) {
            NSData *d = [NSData dataWithContentsOfFile:[NSString stringWithUTF8String:argv[2]]]; size_t w = atoi(argv[3]), h = atoi(argv[4]);
            CGDataProviderRef p = CGDataProviderCreateWithCFData((__bridge CFDataRef)d);
            CGColorSpaceRef g = CGColorSpaceCreateWithName(kCGColorSpaceGenericGrayGamma2_2);
            CGImageRef img = CGImageCreate(w, h, 8, 16, w * 2, g, kCGImageAlphaPremultipliedLast, p, NULL, false, kCGRenderingIntentDefault);
            Draw(img, argv[5]); return 0;
        }
        printf("usage\n"); return 2;
    }
}
