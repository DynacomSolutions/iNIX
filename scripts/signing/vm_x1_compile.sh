#!/bin/bash
# 7.INIX-419: compile a small C, ObjC and Swift set for arm64e.x1 (and arm64e as the control) with Xcode 27, link it, and dump header, load commands,
# relocations, fixups and code, next to the Linux-linked 7.INIX-235 slice. Every rc is kept: a refusal is evidence. Objects and images go to $1 (artefact).
set -u
O=${1:-out}; D=docs/research/artifacts/inix-235; mkdir -p "$O"; W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
run() { echo "--- $*"; "$@" 2>&1; echo "rc=$?"; }
xcodebuild -version; sw_vers -productVersion; xcode-select -p
SDK=$(xcrun --sdk iphoneos --show-sdk-path); echo "sdk $SDK"
run xcrun clang --version; run xcrun swiftc --version
cat > "$W/c.c" <<'X'
#include <stdint.h>
extern void swift_entry(void); extern void objc_entry(void);
typedef long (*fn)(long);
static long twice(long x) { return 2 * x; }
fn table[2] = { twice, twice };
const char *msg = "x1";
char *advance(char *p, long n) { return p + n; }
long idx(long *a, long i) { return a[i + 3]; }
long call(long i) { return table[i & 1](i); }
int main(void) { objc_entry(); swift_entry(); return (int)call(1) + (advance((char *)msg, 1) != 0) + (int)idx((long *)0, 0) * 0; }
X
cat > "$W/o.m" <<'X'
#import <Foundation/Foundation.h>
@interface Thing : NSObject
- (NSInteger)n;
@end
@implementation Thing
- (NSInteger)n { return 7; }
@end
void objc_entry(void) { NSLog(@"%ld", (long)[[Thing new] n]); }
X
cat > "$W/s.swift" <<'X'
protocol P { func f() -> Int }
class K: P { func f() -> Int { 3 } }
@_cdecl("swift_entry") public func swiftEntry() { print(K().f()) }
X
for a in arm64e.x1 arm64e; do
  T=$a-apple-ios27.0; d=$O/$a; mkdir -p "$d"; echo "=== $a"
  run xcrun clang -target $T -isysroot "$SDK" -O2 -c "$W/c.c" -o "$d/c.o"
  run xcrun clang -target $T -isysroot "$SDK" -O2 -fobjc-arc -c "$W/o.m" -o "$d/o.o"
  run xcrun swiftc -target $T -sdk "$SDK" -O -parse-as-library -c "$W/s.swift" -o "$d/s.o"
  run xcrun clang -### -target $T -isysroot "$SDK" -O2 -c "$W/c.c"
  run xcrun clang -arch $a -isysroot "$SDK" -miphoneos-version-min=27.0 -O2 -c "$W/c.c" -o "$d/c-arch.o"
  run xcrun swiftc -target $T -sdk "$SDK" -O "$d/c.o" "$d/o.o" "$d/s.o" -framework Foundation -o "$d/exe"
  run xcrun clang -target $T -isysroot "$SDK" -fuse-ld=ld "$d/c.o" "$d/o.o" "$d/s.o" -framework Foundation -L"$SDK/usr/lib/swift" -o "$d/exe-clang"
  for f in c o s c-arch; do [ -f "$d/$f.o" ] || continue
    echo "##### $a $f.o"
    run xxd -s 0 -l 16 -e -g 4 "$d/$f.o"; run lipo -info "$d/$f.o"; run otool -hv "$d/$f.o"; run otool -l "$d/$f.o"; run otool -rv "$d/$f.o"; run vtool -show "$d/$f.o"
  done
  for f in exe exe-clang; do [ -f "$d/$f" ] || continue
    echo "##### $a $f"
    run xxd -s 0 -l 16 -e -g 4 "$d/$f"; run lipo -info "$d/$f"; run otool -hv "$d/$f"; run otool -l "$d/$f"; run vtool -show "$d/$f"
    run dyld_info -fixups "$d/$f"; run dyld_info -segments "$d/$f"; run otool -tv "$d/$f"; run otool -s __DATA_CONST __auth_got "$d/$f"
    run codesign -s - -f "$d/$f"; run codesign -dvv "$d/$f"
  done
  echo "##### $a c.o code"; run otool -tv "$d/c.o"
done
echo "=== linux slice (7.INIX-235)"
mkdir "$W/l" && ditto -x -k "$D/IOSLab-arm64e-x1.app.zip" "$W/l" && X=$W/l/IOSLab.app/IOSLab
run xxd -s 0 -l 16 -e -g 4 "$X"; run lipo -info "$X"; run otool -hv "$X"; run otool -l "$X"; run vtool -show "$X"
run dyld_info -fixups "$X"; run dyld_info -segments "$X"
# 7.INIX-494: Linux-made x1 objects (C, ObjC, Swift; addpt, cpusubtype retagged) and the Linux-linked IOSLab image (patched ld64.lld, addpt inside), read by Xcode 27's tools.
L=docs/research/artifacts/inix-494
echo "=== linux x1 objects (7.INIX-494)"
for f in c objc swift; do echo "##### linux $f.o"
  run xxd -s 0 -l 16 -e -g 4 "$L/$f.o"; run lipo -info "$L/$f.o"; run otool -hv "$L/$f.o"; run otool -rv "$L/$f.o"; run vtool -show "$L/$f.o"; run otool -tv "$L/$f.o"
done
echo "##### apple ld on the linux objects"
run xcrun swiftc -target arm64e.x1-apple-ios27.0 -sdk "$SDK" -emit-library "$L/c.o" "$L/objc.o" "$L/swift.o" -framework Foundation -o "$W/linuxobjs.dylib"
[ -f "$W/linuxobjs.dylib" ] && { run otool -hv "$W/linuxobjs.dylib"; run lipo -info "$W/linuxobjs.dylib"; run dyld_info -fixups "$W/linuxobjs.dylib"; run otool -tv "$W/linuxobjs.dylib"; }
echo "=== linux slice with addpt (7.INIX-494)"
mkdir "$W/l2" && ditto -x -k "$L/IOSLab-arm64e-x1.app.zip" "$W/l2" && X=$W/l2/IOSLab.app/IOSLab
run xxd -s 0 -l 16 -e -g 4 "$X"; run lipo -info "$X"; run otool -hv "$X"; run otool -l "$X"; run vtool -show "$X"
run dyld_info -fixups "$X"; run dyld_info -segments "$X"
echo "addpt count: $(otool -tv "$X" | grep -c addpt)"
run codesign -s - -f "$X"; run codesign -dvv "$X"
# 7.INIX-501: the same three sources (docs/research/artifacts/inix-510) compiled by Xcode 27 for arm64e.x1, against the Linux objects made by the patched clang (apple-a20, pauth-lr).
L5=docs/research/artifacts/inix-510; echo "=== xcode 27 against linux objects, same sources (7.INIX-501)"
X5=$O/x5; mkdir -p "$X5"; T5=arm64e.x1-apple-ios27.0
run xcrun clang -target $T5 -isysroot "$SDK" -O2 -c "$L5/c.c" -o "$X5/c.o"
run xcrun clang -target $T5 -isysroot "$SDK" -O2 -fobjc-arc -c "$L5/o.m" -o "$X5/objc.o"
run xcrun swiftc -target $T5 -sdk "$SDK" -O -parse-as-library -c "$L5/swift.swift" -o "$X5/swift.o"
norm() { otool -tv "$1" | sed -e '1,2d' -e 's/^[0-9a-f]\{16\}\t//' -e 's/0x[0-9a-f]*/0xN/g' -e 's/#-0xN/#N/' -e 's/<[^>]*>//'; }
for f in c objc swift; do
  echo "##### compare $f.o"; run otool -hv "$X5/$f.o"; run otool -hv "$L5/$f.o"
  norm "$X5/$f.o" > "$W/x.$f"; norm "$L5/$f.o" > "$W/l.$f"
  echo "mnemonics xcode:"; awk '{print $1}' "$W/x.$f" | sort | uniq -c | sort -rn | head -40
  echo "mnemonics linux:"; awk '{print $1}' "$W/l.$f" | sort | uniq -c | sort -rn | head -40
  echo "diff of instruction text (xcode < > linux): $(diff "$W/x.$f" "$W/l.$f" | grep -c '^[<>]') differing lines of $(wc -l < "$W/x.$f")"
  diff "$W/x.$f" "$W/l.$f" | head -60
  run otool -rv "$X5/$f.o"; run otool -rv "$L5/$f.o"
done
run xcrun swiftc -target $T5 -sdk "$SDK" -emit-library -Xlinker -undefined -Xlinker dynamic_lookup "$L5/c.o" "$L5/objc.o" "$L5/swift.o" -framework Foundation -o "$W/linux5.dylib"
[ -f "$W/linux5.dylib" ] && { run otool -hv "$W/linux5.dylib"; run dyld_info -fixups "$W/linux5.dylib"; }
mkdir "$W/l5" && ditto -x -k "$L5/IOSLab-arm64e-x1.app.zip" "$W/l5" && X=$W/l5/IOSLab.app/IOSLab
run otool -hv "$X"; run lipo -info "$X"; run vtool -show "$X"; run dyld_info -fixups "$X"
echo "image instruction counts:"; otool -tv "$X" | awk '{print $2}' | grep -E '^(addpt|pacibsppc|retabsppc|autibsppc|pacibsp|retab|autibsp)$' | sort | uniq -c
run codesign -s - -f "$X"; run codesign -dvv "$X"
# 7.INIX-510: which pointer-arithmetic shapes get `addpt` in Xcode 27 (scripts/ios-lab/x1_probe/addpt.c)
echo "=== addpt shapes (7.INIX-510)"
P=scripts/ios-lab/x1_probe
for o in O0 O1 O2 Os; do
  run xcrun clang -target arm64e.x1-apple-ios27.0 -isysroot "$SDK" -$o -c "$P/addpt.c" -o "$O/addpt-$o.o" && { echo "##### addpt $o"; run otool -tv "$O/addpt-$o.o"; }
done
echo "=== xcode 27 on the Linux Swift module name (7.INIX-510)"
# The runner's artefact service does not register uploads (same as 10.INIX-295): print the objects and images as a base64 tar between markers instead.
echo "=====INIX-419-TAR-BEGIN"; tar -C "$O" -czf - . | base64; echo "=====INIX-419-TAR-END"
