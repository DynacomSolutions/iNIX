// 4.INIX-635: CGContextDrawImage with kCGInterpolationHigh as actool's writeScaledAndLooseBundleIconReps calls it (traced, vm_635_trace.sh), on probe images.
// Usage: cgscale SPEC_FILE OUT_DIR. Each line of SPEC_FILE: name png dst_px scale fmt [rows]
//   fmt: 8 (8-bit, info 0x2002 like actool), f (32-bit float, info 0x2101), 16 (16-bit, info 0x1001); cs from env CG635_CS (srgb | device | none=image's)
//   rows: "all" or a list like 0,1,76 (only those rows are written). Output: OUT_DIR/name.raw (the context bytes of the rows, in order).
#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(int argc, char **argv) {
  FILE *f = fopen(argv[1], "r"); char line[4096];
  while (fgets(line, sizeof line, f)) {
    char name[256], png[1024], fmt[16], rows[2048] = "all"; int px; double sc;
    if (sscanf(line, "%255s %1023s %d %lf %15s %2047s", name, png, &px, &sc, fmt, rows) < 5) continue;
    CFURLRef u = CFURLCreateFromFileSystemRepresentation(NULL, (const UInt8 *)png, strlen(png), false);
    CGImageSourceRef src = CGImageSourceCreateWithURL(u, NULL); CGImageRef im = src ? CGImageSourceCreateImageAtIndex(src, 0, NULL) : NULL;
    if (!im) { printf("%s: cannot read %s\n", name, png); continue; }
    const char *cse = getenv("CG635_CS"); CGColorSpaceRef cs = (cse && !strcmp(cse, "device")) ? CGColorSpaceCreateDeviceRGB() : CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    size_t bpc = 8, bpp = 4; uint32_t info = 0x2002;
    if (!strcmp(fmt, "f")) { bpc = 32; bpp = 16; info = kCGImageAlphaPremultipliedLast | kCGBitmapFloatComponents | kCGBitmapByteOrder32Little; }
    if (!strcmp(fmt, "16")) { bpc = 16; bpp = 8; info = kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder16Little; }
    CGContextRef c = CGBitmapContextCreate(NULL, px, px, bpc, px * bpp, cs, info);
    if (!c) { printf("%s: no context\n", name); continue; }
    CGContextScaleCTM(c, sc, sc); CGContextSetInterpolationQuality(c, kCGInterpolationHigh);
    CGContextDrawImage(c, CGRectMake(0, 0, px / sc, px / sc), im);
    unsigned char *d = CGBitmapContextGetData(c); char out[2048]; snprintf(out, sizeof out, "%s/%s.raw", argv[2], name); FILE *o = fopen(out, "wb");
    if (!strcmp(rows, "all")) fwrite(d, 1, px * bpp * px, o);
    else { char *t = strtok(rows, ","); while (t) { int r = atoi(t); fwrite(d + (size_t)r * px * bpp, 1, px * bpp, o); t = strtok(NULL, ","); } }
    fclose(o); printf("%s: %zux%zu bpc %zu info %x cs %s -> %d\n", name, CGImageGetWidth(im), CGImageGetHeight(im), CGImageGetBitsPerComponent(im), (unsigned)CGImageGetBitmapInfo(im), "", px);
    CGContextRelease(c); CGImageRelease(im); CFRelease(src); CFRelease(u); CGColorSpaceRelease(cs);
  }
  return 0;
}
