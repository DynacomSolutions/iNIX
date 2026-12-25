// INIX-614: what vImage alone does with the formats CoreGraphics hands it: GA8 premultiplied Generic Gray Gamma 2.2 to RGBA8 premultiplied sRGB.
#include <stdio.h>
#include <stdlib.h>
#include <dlfcn.h>
#include <CoreFoundation/CoreFoundation.h>
#include <CoreGraphics/CoreGraphics.h>
typedef struct { uint32_t bitsPerComponent, bitsPerPixel; CGColorSpaceRef colorSpace; CGBitmapInfo bitmapInfo; uint32_t version; const CGFloat *decode; CGColorRenderingIntent renderingIntent; } Fmt;
typedef struct { void *data; size_t height, width, rowBytes; } Buf;
int main(int c, char **v) {
    void *h = dlopen("/System/Library/Frameworks/Accelerate.framework/Versions/A/Frameworks/vImage.framework/Versions/A/vImage", RTLD_NOW);
    void *(*mk)(const Fmt *, const Fmt *, const CGFloat *, uint32_t, long *) = dlsym(h, "vImageConverter_CreateWithCGImageFormat");
    long (*run)(void *, const Buf *, const Buf *, void *, uint32_t) = dlsym(h, "vImageConvert_AnyToAny");
    Fmt s = {8, 16, CGColorSpaceCreateWithName(kCGColorSpaceGenericGrayGamma2_2), kCGImageAlphaPremultipliedLast, 0, 0, kCGRenderingIntentDefault};
    Fmt d = {8, 32, CGColorSpaceCreateWithName(kCGColorSpaceSRGB), kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big, 0, 0, kCGRenderingIntentDefault};
    long err = 0; void *cv = mk(&s, &d, 0, 0, &err); printf("converter %p err %ld\n", cv, err);
    if (!cv) return 1;
    CFShow(cv);
    size_t n = 65536 * 2; unsigned char *in = malloc(n), *out = malloc(65536 * 4); FILE *f = fopen(v[1], "rb"); fread(in, 1, n, f); fclose(f);
    Buf a = {in, 256, 256, 512}, b = {out, 256, 256, 1024};
    err = run(cv, &a, &b, 0, 0); printf("convert err %ld\n", err);
    f = fopen(v[2], "wb"); fwrite(out, 1, 65536 * 4, f); fclose(f);
    return 0;
}
