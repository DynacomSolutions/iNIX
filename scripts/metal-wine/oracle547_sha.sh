#!/bin/bash
# 4.INIX-547: which bytes air-lld hashes (CC_SHA256) to make the library UUID. An interposer dylib logs every CC_SHA256_Init/Update/Final of `metal -o`; the log is emitted base64 with the
# library it belongs to. Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0.
set +e
cd "$(dirname "$0")/../.."
xcodebuild -version; xcrun metal --version >/dev/null 2>&1 || { xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -3; }
W=$(mktemp -d); mkdir -p $W/o $W/ref
cat > $W/shalog.c <<'EOC'
#include <CommonCrypto/CommonDigest.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static FILE *lg(void) { static FILE *f; if (!f) { const char *p = getenv("SHALOG"); f = fopen(p ? p : "/tmp/shalog.bin", "ab"); } return f; }
static void rec(char tag, const void *p, unsigned long n) { FILE *f = lg(); if (!f) return; unsigned long long len = n; fputc(tag, f); fwrite(&len, 8, 1, f); if (n) fwrite(p, 1, n, f); fflush(f); }
int my_init(CC_SHA256_CTX *c) { rec('I', "", 0); return CC_SHA256_Init(c); }
int my_update(CC_SHA256_CTX *c, const void *d, CC_LONG n) { rec('U', d, n); return CC_SHA256_Update(c, d, n); }
int my_final(unsigned char *o, CC_SHA256_CTX *c) { int r = CC_SHA256_Final(o, c); rec('F', o, 32); return r; }
unsigned char *my_sha(const void *d, CC_LONG n, unsigned char *o) { rec('S', d, n); unsigned char *r = CC_SHA256(d, n, o); rec('F', o, 32); return r; }
#define INTERPOSE(a, b) __attribute__((used)) static struct { const void *n; const void *o; } _ip_##b __attribute__((section("__DATA,__interpose"))) = { (const void *)(unsigned long)&a, (const void *)(unsigned long)&b }
INTERPOSE(my_init, CC_SHA256_Init); INTERPOSE(my_update, CC_SHA256_Update); INTERPOSE(my_final, CC_SHA256_Final); INTERPOSE(my_sha, CC_SHA256);
EOC
xcrun clang -dynamiclib -o $W/shalog.dylib $W/shalog.c 2>&1 | head -20; ls -l $W/shalog.dylib
emit() { python3 - "$1" "$2" <<'PY'
import base64, hashlib, sys, pathlib
name, path = sys.argv[1], pathlib.Path(sys.argv[2]); b = path.read_bytes() if path.exists() else b""
e = base64.b64encode(b).decode()
print(f"=====BEGIN-FILE {name} {hashlib.sha256(b).hexdigest()} {len(b)}=====\n" + "\n".join(e[i:i + 100] for i in range(0, len(e), 100)) + f"\n=====END-FILE {name}=====", flush=True)
PY
}
SDK=$(xcrun -sdk macosx --show-sdk-path)
u=$(dirname "$(xcrun -find metal)"); LLD="$u/../metal/current/bin/air-lld"; RT=$(ls "$u"/../metal/*/lib/clang/*/lib/darwin/libmetal_rt_osx.a 2>/dev/null | head -1)
echo "air-lld: $LLD"; echo "rt: $RT"; codesign -dv --verbose=4 "$LLD" 2>&1 | head -12
mkdir -p $W/bin; cp "$LLD" $W/bin/air-lld; codesign --remove-signature $W/bin/air-lld 2>&1 | head -3; codesign -f -s - $W/bin/air-lld 2>&1 | head -3  # air-lld picks its flavour from argv[0]
for c in "shader:examples/metal-pipeline/Shaders.metal" "compute:examples/metal-wine-corpus/compute.metal" "lab:examples/macos-lab/Resources/Lab.metal"; do
  n=${c%%:*}; s=${c#*:}
  xcrun -sdk macosx metal -mmacosx-version-min=26.0 -c "$s" -o $W/$n.air || continue
  xcrun -sdk macosx metal -mmacosx-version-min=26.0 -o $W/ref/$n-driver.metallib $W/$n.air
  for variant in a; do
    out=$W/o/$n-driver.metallib; rm -f $W/$n-$variant.log
    SHALOG=$W/$n-$variant.log DYLD_INSERT_LIBRARIES=$W/shalog.dylib $W/bin/air-lld -arch air64_v28 -platform_version macos 26.0.0 26.0 -sysroot "$SDK" -o $out $W/$n.air "$RT" -mllvm -opaque-pointers=false 2>&1 | head -5
    echo "$n $variant: log $(stat -f %z $W/$n-$variant.log 2>/dev/null) bytes, library $(stat -f %z $out 2>/dev/null), same as the driver's: $(cmp -s $out $W/ref/$n-driver.metallib && echo yes || echo no)"
    emit $n-$variant.shalog $W/$n-$variant.log; emit $n-$variant-driver.metallib $out; emit $n-ref-driver.metallib $W/ref/$n-driver.metallib; emit $n.air $W/$n.air
  done
done
echo "=== INIX-547 SHA END"
