#!/bin/bash
# 4.INIX-635: which API scales Apple's app icons. An interposer dylib logs calls to the vImage, CoreGraphics and ImageIO scaling entry points (with a short backtrace) while a re-signed copy of
# actool compiles (a) a Mac Catalyst icon from a 1024 px noise marketing image and (b) an iOS single-size 1024 px icon. Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 0
R="$PWD"; W="${RUNNER_TEMP:-/tmp}/inix635t"; rm -rf "$W"; mkdir -p "$W"
echo "=== INIX-635 HOST"; sw_vers; xcodebuild -version
cat > $W/tr.c <<'EOC'
#include <Accelerate/Accelerate.h>
#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>
#include <execinfo.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
static FILE *lg(void) { static FILE *f; if (!f) { const char *p = getenv("TRLOG"); f = fopen(p ? p : "/tmp/tr.log", "a"); } return f; }
static void bt(void) { void *a[14]; int n = backtrace(a, 14); char **s = backtrace_symbols(a, n); FILE *f = lg(); for (int i = 1; i < n; i++) fprintf(f, "    %s\n", s[i]); fflush(f); }
#define L(...) do { FILE *f = lg(); if (f) { fprintf(f, "[%d] ", getpid()); fprintf(f, __VA_ARGS__); fputc('\n', f); bt(); } } while (0)
#define B(b) (unsigned long)(b)->width, (unsigned long)(b)->height, (unsigned long)(b)->rowBytes
#define SCALE(fn) vImage_Error my_##fn(const vImage_Buffer *s, const vImage_Buffer *d, void *t, vImage_Flags fl) { L(#fn " %lux%lu rb%lu -> %lux%lu rb%lu flags %x", B(s), B(d), (unsigned)fl); return fn(s, d, t, fl); }
SCALE(vImageScale_ARGB8888) SCALE(vImageScale_ARGB16U) SCALE(vImageScale_ARGB16S) SCALE(vImageScale_ARGB16F) SCALE(vImageScale_ARGBFFFF) SCALE(vImageScale_Planar8) SCALE(vImageScale_PlanarF)
SCALE(vImageScale_Planar16F) SCALE(vImageScale_Planar16U) SCALE(vImageScale_Planar16S) SCALE(vImageScale_XRGB2101010W)
ResamplingFilter my_vImageNewResamplingFilter(float sc, vImage_Flags fl) { L("vImageNewResamplingFilter scale %.9g flags %x", sc, (unsigned)fl); return vImageNewResamplingFilter(sc, fl); }
vImage_Error my_vImageNewResamplingFilterForFunctionUsingBuffer(ResamplingFilter fb, float sc, void (*k)(const float *, float *, unsigned long, void *), float w, void *ud, vImage_Flags fl) { L("vImageNewResamplingFilterForFunctionUsingBuffer scale %.9g width %.9g flags %x", sc, w, (unsigned)fl); return vImageNewResamplingFilterForFunctionUsingBuffer(fb, sc, k, w, ud, fl); }
#define SHEAR(fn, PT) vImage_Error my_##fn(const vImage_Buffer *s, const vImage_Buffer *d, vImagePixelCount x, vImagePixelCount y, float o, float sh, ResamplingFilter fi, PT bg, vImage_Flags fl) { L(#fn " %lux%lu -> %lux%lu at %lu,%lu offset %.9g shear %.9g flags %x", (unsigned long)s->width, (unsigned long)s->height, (unsigned long)d->width, (unsigned long)d->height, (unsigned long)x, (unsigned long)y, o, sh, (unsigned)fl); return fn(s, d, x, y, o, sh, fi, bg, fl); }
SHEAR(vImageHorizontalShear_ARGBFFFF, const Pixel_FFFF) SHEAR(vImageVerticalShear_ARGBFFFF, const Pixel_FFFF) SHEAR(vImageHorizontalShear_ARGB8888, const Pixel_8888) SHEAR(vImageVerticalShear_ARGB8888, const Pixel_8888)
SHEAR(vImageHorizontalShear_PlanarF, Pixel_F) SHEAR(vImageVerticalShear_PlanarF, Pixel_F)
static const char *csn(CGColorSpaceRef c) { static char b[4][200]; static int k; k = (k + 1) & 3; if (!c) return "null"; CFStringRef n = CGColorSpaceCopyName(c); if (!n) { snprintf(b[k], 200, "unnamed model %d", (int)CGColorSpaceGetModel(c)); return b[k]; } CFStringGetCString(n, b[k], 200, kCFStringEncodingUTF8); CFRelease(n); return b[k]; }
void my_CGContextDrawImage(CGContextRef c, CGRect r, CGImageRef im) { CGAffineTransform t = CGContextGetCTM(c); L("CGContextDrawImage %zux%zu bpc %zu bpp %zu info %x cs %s intent %d into %.3f,%.3f %.3fx%.3f ctx %zux%zu bpc %zu info %x cs %s interp %d ctm %.4g %.4g %.4g %.4g %.4g %.4g alpha-ctx", CGImageGetWidth(im), CGImageGetHeight(im), CGImageGetBitsPerComponent(im), CGImageGetBitsPerPixel(im), (unsigned)CGImageGetBitmapInfo(im), csn(CGImageGetColorSpace(im)), (int)CGImageGetRenderingIntent(im), r.origin.x, r.origin.y, r.size.width, r.size.height, CGBitmapContextGetWidth(c), CGBitmapContextGetHeight(c), CGBitmapContextGetBitsPerComponent(c), (unsigned)CGBitmapContextGetBitmapInfo(c), csn(CGBitmapContextGetColorSpace(c)), (int)CGContextGetInterpolationQuality(c), t.a, t.b, t.c, t.d, t.tx, t.ty); CGContextDrawImage(c, r, im); }
void my_CGContextSetInterpolationQuality(CGContextRef c, CGInterpolationQuality q) { L("CGContextSetInterpolationQuality %d", (int)q); CGContextSetInterpolationQuality(c, q); }
CGContextRef my_CGBitmapContextCreate(void *d, size_t w, size_t h, size_t bpc, size_t rb, CGColorSpaceRef cs, uint32_t bi) { L("CGBitmapContextCreate %zux%zu bpc %zu rb %zu info %x", w, h, bpc, rb, bi); return CGBitmapContextCreate(d, w, h, bpc, rb, cs, bi); }
CGImageRef my_CGImageSourceCreateThumbnailAtIndex(CGImageSourceRef s, size_t i, CFDictionaryRef o) { L("CGImageSourceCreateThumbnailAtIndex %zu", i); if (o) CFShow(o); return CGImageSourceCreateThumbnailAtIndex(s, i, o); }
#define IP(b) __attribute__((used)) static struct { const void *n; const void *o; } _ip_##b __attribute__((section("__DATA,__interpose"))) = { (const void *)(unsigned long)&my_##b, (const void *)(unsigned long)&b }
IP(vImageScale_ARGB8888); IP(vImageScale_ARGB16U); IP(vImageScale_ARGB16S); IP(vImageScale_ARGB16F); IP(vImageScale_ARGBFFFF); IP(vImageScale_Planar8); IP(vImageScale_PlanarF);
IP(vImageScale_Planar16F); IP(vImageScale_Planar16U); IP(vImageScale_Planar16S); IP(vImageScale_XRGB2101010W); IP(vImageNewResamplingFilter); IP(vImageNewResamplingFilterForFunctionUsingBuffer);
IP(vImageHorizontalShear_ARGBFFFF); IP(vImageVerticalShear_ARGBFFFF); IP(vImageHorizontalShear_ARGB8888); IP(vImageVerticalShear_ARGB8888); IP(vImageHorizontalShear_PlanarF); IP(vImageVerticalShear_PlanarF);
IP(CGContextDrawImage); IP(CGContextSetInterpolationQuality); IP(CGBitmapContextCreate); IP(CGImageSourceCreateThumbnailAtIndex);
EOC
xcrun clang -dynamiclib -framework Accelerate -framework CoreGraphics -framework ImageIO -framework CoreFoundation -o $W/tr.dylib $W/tr.c 2>&1 | head -20; ls -l $W/tr.dylib
python3 - "$W" <<'PY'
import json, os, random, struct, sys, zlib
w = sys.argv[1]
def png(n, px):
    raw = b"".join(b"\0" + bytes(px[y * n * 4:(y + 1) * n * 4]) for y in range(n))
    ch = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 6)) + ch(b"IEND", b"")
rnd = random.Random(635); n = 1024; px = bytearray(n * n * 4)
for i in range(n * n): px[4 * i:4 * i + 3] = bytes(rnd.randrange(256) for _ in range(3)); px[4 * i + 3] = 255
for name, imgs in (("cat", [{"idiom": "ios-marketing", "size": "1024x1024", "scale": "1x", "filename": "m.png"}]), ("ios", [{"idiom": "universal", "platform": "ios", "size": "1024x1024", "filename": "m.png"}])):
    d = os.path.join(w, name + ".xcassets", "AppIcon.appiconset"); os.makedirs(d)
    open(os.path.join(w, name + ".xcassets", "Contents.json"), "w").write('{"info":{"author":"xcode","version":1}}')
    open(os.path.join(d, "m.png"), "wb").write(png(n, px)); json.dump({"images": imgs, "info": {"author": "xcode", "version": 1}}, open(os.path.join(d, "Contents.json"), "w"))
PY
A=$(xcrun -find actool); echo "actool: $A"; file "$A"; codesign -dv --verbose=2 "$A" 2>&1 | head -8; otool -L "$A" | head -30; otool -l "$A" | grep -A2 LC_RPATH
# a copy beside the real one keeps @executable_path; else a mirror of Contents
D=$(dirname "$A"); C="$D/actool-635"
if cp "$A" "$C" 2>/dev/null; then echo "copy in place"; else
  X=$W/X/Contents; mkdir -p $X/Developer/usr/bin; XC=${A%%/Contents/*}/Contents
  for e in "$XC"/*; do [ "$(basename $e)" = Developer ] || ln -s "$e" "$X/$(basename $e)"; done
  for e in "$XC"/Developer/*; do [ "$(basename $e)" = usr ] || ln -s "$e" "$X/Developer/$(basename $e)"; done
  for e in "$XC"/Developer/usr/*; do [ "$(basename $e)" = bin ] || ln -s "$e" "$X/Developer/usr/$(basename $e)"; done
  for e in "$XC"/Developer/usr/bin/*; do ln -s "$e" "$X/Developer/usr/bin/$(basename $e)"; done
  rm "$X/Developer/usr/bin/actool"; C=$X/Developer/usr/bin/actool; cp "$A" "$C"; echo "copy in mirror"; fi
codesign --remove-signature "$C" 2>&1 | head -3; codesign -f -s - "$C" 2>&1 | head -3
pkill -f ibtoold; ls "$(dirname "$A")" | tr '\n' ' '; echo; find "${A%%/Contents/*}/Contents" -maxdepth 6 -iname '*Agent*' 2>/dev/null | grep -i -E 'asset|ibtool|interface' | head
B=$(dirname "$C"); for t in ibtoold; do [ -e "$B/$t" ] || continue; rm "$B/$t"; cp "$(dirname "$A")/$t" "$B/$t"; codesign --remove-signature "$B/$t"; codesign -f -s - "$B/$t" 2>&1 | head -2; done
# the iOS simulator side: the same interposer built for the simulator, handed to its children with SIMCTL_CHILD_ and plain DYLD_ variables
xcrun -sdk iphonesimulator clang -target arm64-apple-ios26.0-simulator -dynamiclib -framework Accelerate -framework CoreGraphics -framework ImageIO -framework CoreFoundation -o $W/trsim.dylib $W/tr.c 2>&1 | head -5; ls -l $W/trsim.dylib
for k in cat ios; do
  O=$W/out-$k; mkdir -p $O; rm -f $W/$k.log
  if [ $k = cat ]; then args="--platform macosx --ui-framework-family uikit --target-device ipad --minimum-deployment-target 26.0"; else args="--platform iphoneos --target-device iphone --target-device ipad --minimum-deployment-target 26.0"; fi
  ( for i in $(seq 1 60); do ps -axo pid,ppid,command | grep -v grep | grep -i -E "actool|ibtool|asset|agent" >> $W/$k.ps; sleep 1; done ) & PSP=$!
  TRLOG=$W/$k.log SIMCTL_CHILD_TRLOG=$W/$k.log SIMCTL_CHILD_DYLD_INSERT_LIBRARIES=$W/trsim.dylib DYLD_INSERT_LIBRARIES=$W/tr.dylib "$C" $W/$k.xcassets --compile $O $args --app-icon AppIcon --output-partial-info-plist $O/partial.plist --output-format human-readable-text --errors --warnings 2>&1 | head -20
  kill $PSP 2>/dev/null; sort -u $W/$k.ps | cut -c1-300 | head -40; pkill -f ibtoold
  echo "--- $k outputs: $(ls $O | tr '\n' ' ')"; echo "--- $k log $(wc -l < $W/$k.log 2>/dev/null) lines"
  echo "=====BEGIN-LOG $k"; grep -v -E "^    (1 |[ 0-9]*(libdispatch|libsystem|dyld|ibtoold|Foundation) )" $W/$k.log 2>/dev/null | head -2500; echo "=====END-LOG $k"
  grep -o '^\[[0-9]*\] [A-Za-z_0-9]*' $W/$k.log 2>/dev/null | awk '{print $2}' | sort | uniq -c
  ps -A | grep -i -E "assetcatalog|actool|ibtool" | grep -v grep | head
done
rm -f "$D/actool-635"
pkill -f ibtoold; echo "=== INIX-635 END"
