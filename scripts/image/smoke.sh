#!/bin/sh
# mo-v3vqcw: the smoke test of the public image. Dockerfile.inix runs it in the stage `smoke`, and the stage `release` needs its report, so an image that
# fails here cannot be pushed. It needs no Apple root and no container runtime. Every check runs, so one build names all failures: exit 1 after the last.
set -eu
R=${INIX_REPO:-/opt/inix/share/inix}; W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
bad=
fail() { echo "FAIL $1"; [ ! -s "$W/out" ] || tail -n 20 "$W/out"; bad=1; }
# starts NAME TEXT COMMAND...: exit 0 and TEXT in the output. TEXT is never empty: grep finds nothing in an empty output
starts() { n=$1; t=$2; shift 2; refuses "$n" 0 "$t" "$@"; }
# refuses NAME CODE TEXT COMMAND...
refuses() {
  n=$1; c=$2; t=$3; shift 3; rc=0; : > "$W/out"
  if [ -z "$t" ]; then fail "$n: no TEXT to look for"; return 0; fi
  "$@" > "$W/out" 2>&1 < /dev/null || rc=$?
  if [ "$rc" != "$c" ]; then fail "$n: exit $rc, expected $c"
  elif ! grep -qF -- "$t" "$W/out"; then fail "$n: no '$t' in the output"
  else echo "ok   $n: $(grep -F -- "$t" "$W/out" | head -n 1 | cut -c1-160)"; fi
}

starts swift "Swift version 6.4.1" "$INIX_SWIFT_BIN/swift" --version
starts "swift package" "Swift Package Manager" "$INIX_SWIFT_BIN/swift" package --version
starts clang "clang version 23.1.3" "$INIX_CLANG" --version
starts ld64.lld "LLD 23.1.3" "$INIX_LD64_LLD" --version
for t in llvm-libtool-darwin dsymutil llvm-bitcode-strip llvm-lipo; do starts "$t" "LLVM version 23.1.3" "$INIX_LLVM_BIN/$t" --version; done
starts rcodesign "0.29.0" "$INIX_RCODESIGN" --version
case $(uname -m) in
aarch64|arm64)
  arch=aarch64
  [ -z "${QEMU:-}${INIX_DXTRAP:-}" ] || fail "native dxrun must not default to QEMU" ;;
x86_64|amd64)
  arch=x86_64
  starts qemu-aarch64 "11.1.3" "$QEMU" --version
  starts dxtrap "x86-64 ELF" python3 -I -c 'import struct, sys; b = open(sys.argv[1], "rb").read(20); assert b[:4] == b"\x7fELF" and struct.unpack_from("<H", b, 18)[0] == 62; print("x86-64 ELF")' "$INIX_DXTRAP"
  ;;
*) echo "unsupported Linux architecture" >&2; exit 1 ;;
esac
starts dxrun "ELF" python3 -I -c 'import struct, sys; b = open(sys.argv[1], "rb").read(20); assert b[:4] == b"\x7fELF" and struct.unpack_from("<H", b, 18)[0] == 183; print("aarch64 ELF")' "$INIX_DXRUN"
: > "$W/out"; [ -x "$INIX_MACHBROKER" ] || fail "machbroker is not executable"
: > "$W/out"; ! ldd "$INIX_OPENAPPLEMACROS" 2>/dev/null | grep "not found" || fail "OpenAppleMacrosServer lacks a library"
starts bubblewrap "bubblewrap" bwrap --version
starts "bubblewrap overlays" "--tmp-overlay" bwrap --help
starts swbuild "showSDKs" "$INIX_SWBUILD" --help
starts "Swift Build service" "Swift Build Build Service" "$(dirname "$INIX_SWBUILD")/SWBBuildServiceBundle" --help
starts "SwiftPM driver" "6.4.1" "$INIX_SWIFT_BUILD" --version
starts numpy "2.4.4" python3 -I -c 'import numpy as n; a = n.arange(9.0).reshape(3, 3) + n.eye(3); assert n.allclose(a @ n.linalg.solve(a, n.ones(3)), 1); print(n.__version__)'
starts "NumPy uses the libgfortran of Ubuntu" "/usr/lib/$arch-linux-gnu/libgfortran.so.5" python3 -I -c 'import numpy.linalg; print(*sorted({l.split()[-1] for l in open("/proc/self/maps") if "gfortran" in l or "quadmath" in l}))'

starts "inix version" "inix" inix version
refuses "inix doctor (no root)" 1 "swift" inix doctor --root "$W/none"
refuses "inix-xcodebuild usage error" 64 "-project is required" inix-xcodebuild
refuses "inix-xcodebuild without a root" 64 "inix pull" env INIX_ROOT="$W/none" inix-xcodebuild -project P.xcodeproj -scheme S -destination generic/platform=iOS build
# as `inix run` starts it for a user that the image does not know
refuses "the same as another user" 64 "inix pull" setpriv --reuid 1000 --regid 1000 --clear-groups env HOME=/tmp/inix-home INIX_ROOT="$W/none" inix-xcodebuild -project P.xcodeproj -scheme S -destination generic/platform=iOS build
starts "root assembly with a toy root" "self-test passed" python3 -I "$R/scripts/image/selftest_inix_xcodebuild.py" --image

: > "$W/out"; for f in LICENSE THIRD_PARTY_NOTICES.md SOURCES.md IMAGE_ID scripts/darwinuser/qemu/build.sh scripts/darwinuser/qemu/patches/COPYING scripts/darwinuser/dxtrap/COPYING; do [ -s "$R/$f" ] || fail "$R/$f is missing"; done
: > "$W/out"; for f in scripts/ci/check_oss_hygiene.py scripts/ci/selftest_oss_hygiene.py scripts/ci/selftest_public_ci.py scripts/ci/switch-to-public-ci.sh; do [ ! -e "$R/$f" ] || fail "$R/$f must not be packaged in the public image"; done
if [ "$arch" = x86_64 ]; then
  echo "$(sed -n 's/^SHA256=//p' "$R/scripts/darwinuser/qemu/build.sh")  /opt/inix/share/sources/qemu-11.1.3.tar.xz" | sha256sum -c - > "$W/out" 2>&1 || fail "the QEMU source archive"
fi
[ -z "$bad" ] || { echo "image smoke test failed"; exit 1; }
echo "ok   licences and sources"
echo "image smoke test passed"
