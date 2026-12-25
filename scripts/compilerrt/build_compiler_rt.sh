#!/usr/bin/env bash
# INIX-090: cross-build Darwin compiler-rt (builtins, sanitizers, profile) on Linux against the Xcode 27.0 SDKs.
#   build_compiler_rt.sh DATA WORK        (DATA = .data/<org>/<repo>; WORK = scratch dir; sources are cloned into WORK/src)
# Run under: systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 ...
# Builtin arch lists are preset: compiler-rt reads macOS arm64 support from SDKSettings.plist via PlistBuddy (absent here) and would add armv7 slices.
# The HAS_<lib> probes only compile (STATIC_LIBRARY try-compile), so they find Linux-only -lrt/-lgcc_s; force them off.
# INIX-116: the tvOS/watchOS 27 SDKs mark fork, posix_spawn*, execve, sigaltstack, syscall and thread_* unavailable (__TVOS_PROHIBITED /
# __WATCHOS_PROHIBITED, defined empty on the command line since Availability.h defines them only `#ifndef`; __API_UNAVAILABLE(watchos, tvos),
# neutralised by sdk-shim/AvailabilityInternal.h). That lets compiler-rt's arch probe, sanitizers and profile build. patches/*.patch are
# applied to the checkout. See docs/research/inix-116-compilerrt-rest.md. INIX-152: patch 0002 adds the watchOS arm64_32 profile runtime.
# INIX-413: patch 0003 adds the visionOS (xros, xrossim) sanitizer and profile runtimes.
# Result: WORK/install/usr/lib/clang/$CLANG_MAJOR/lib/darwin/libclang_rt.*
set -euo pipefail
DATA=$1; WORK=$2; HERE=$(cd "$(dirname "$0")" && pwd)
. "${PINS_ENV:-$HERE/pins.env}"   # PINS_ENV: 10.INIX-521 intake points it at a pins file for a newer tag
SW=$DATA/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr
LLVM=$DATA/downloads/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin   # llvm-lipo, llvm-libtool-darwin and ld64.lld: the Swift 21 lld cannot read the arm64e.x1 targets in the 27 SDK .tbd files
SDKS=$DATA/downloads/xcode-27-cirrus/sdks
# 10.INIX-946: fetch missing downloads entries on demand from the archive host (rsync over ssh), keeping the local folder as cache
python3 -I "$HERE/../lib/downloads.py" ensure --root "$DATA/downloads" swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr llvm-23.1.3/LLVM-23.1.3-Linux-X64 xcode-27-cirrus/sdks || exit 1
sdk() { echo "$SDKS/$1.platform/Developer/SDKs/$1$SDK_VER.sdk"; }
mkdir -p "$WORK/src"
if [ ! -d "$WORK/src/llvm-project" ]; then
  git clone -q --depth 1 --branch "$LLVM_TAG" https://github.com/swiftlang/llvm-project "$WORK/src/llvm-project"
fi
[ "$(git -C "$WORK/src/llvm-project" rev-parse HEAD)" = "$LLVM_COMMIT" ] || { echo "llvm-project not at $LLVM_COMMIT" >&2; exit 1; }
for p in "$HERE"/patches/*.patch; do
  git -C "$WORK/src/llvm-project" apply --check "$p" 2>/dev/null && git -C "$WORK/src/llvm-project" apply "$p" || \
    git -C "$WORK/src/llvm-project" apply --reverse --check "$p"   # already applied is fine
done
# The Darwin driver runs `lipo` for multi-arch compiles (-arch arm64 -arch arm64e) and finds it on PATH.
mkdir -p "$WORK/tools"; ln -sf "$LLVM/llvm-lipo" "$WORK/tools/lipo"; export PATH="$WORK/tools:$PATH"
PROHIBITED="-D__TVOS_PROHIBITED= -D__WATCHOS_PROHIBITED= -isystem $HERE/sdk-shim -ffile-prefix-map=$DATA=DATA -ffile-prefix-map=$WORK=WORK -ffile-prefix-map=$HERE=compilerrt"
rm -rf "$WORK/build"
cmake -G Ninja -S "$WORK/src/llvm-project/compiler-rt" -B "$WORK/build" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$WORK/install/usr" \
  -DCMAKE_SYSTEM_NAME=Darwin -DCMAKE_CROSSCOMPILING=ON -DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY \
  -DCMAKE_C_COMPILER="$SW/bin/clang" -DCMAKE_CXX_COMPILER="$SW/bin/clang++" -DCMAKE_ASM_COMPILER="$SW/bin/clang" \
  -DCMAKE_C_COMPILER_TARGET=arm64-apple-darwin -DCMAKE_CXX_COMPILER_TARGET=arm64-apple-darwin -DCMAKE_ASM_COMPILER_TARGET=arm64-apple-darwin \
  -DCMAKE_C_FLAGS="--ld-path=$LLVM/ld64.lld -mlinker-version=1000 $PROHIBITED" -DCMAKE_CXX_FLAGS="--ld-path=$LLVM/ld64.lld -mlinker-version=1000 $PROHIBITED" \
  -DCMAKE_AR="$SW/bin/llvm-ar" -DCMAKE_RANLIB="$SW/bin/llvm-ranlib" -DCMAKE_NM="$SW/bin/llvm-nm" \
  -DCMAKE_LIBTOOL="$LLVM/llvm-libtool-darwin" -DCMAKE_LIPO="$LLVM/llvm-lipo" -DCMAKE_OBJCOPY="$SW/bin/llvm-objcopy" \
  -DLLVM_CONFIG_PATH="" -DCOMPILER_RT_INCLUDE_TESTS=OFF -DCOMPILER_RT_BUILD_BUILTINS=ON -DCOMPILER_RT_BUILD_SANITIZERS=ON \
  -DCOMPILER_RT_BUILD_PROFILE=ON -DCOMPILER_RT_BUILD_XRAY=OFF -DCOMPILER_RT_BUILD_LIBFUZZER=OFF -DCOMPILER_RT_BUILD_MEMPROF=OFF \
  -DCOMPILER_RT_BUILD_ORC=OFF -DCOMPILER_RT_BUILD_CTX_PROFILE=OFF -DCOMPILER_RT_BUILD_GWP_ASAN=OFF \
  -DCOMPILER_RT_ENABLE_IOS=ON -DCOMPILER_RT_ENABLE_WATCHOS=ON -DCOMPILER_RT_ENABLE_TVOS=ON \
  -DCOMPILER_RT_ENABLE_XROS=ON \
  $(for n in macosx:MacOSX iphonesimulator:iPhoneSimulator iphoneos:iPhoneOS appletvsimulator:AppleTVSimulator appletvos:AppleTVOS watchsimulator:WatchSimulator watchos:WatchOS xrsimulator:XRSimulator xros:XROS; do
    echo "-DDARWIN_${n%%:*}_CACHED_SYSROOT=$(sdk "${n##*:}") -DDARWIN_${n%%:*}_OVERRIDE_SDK_VERSION=$SDK_VER"; done) \
  -DDARWIN_osx_ARCHS=arm64 -DDARWIN_iossim_ARCHS=arm64 -DDARWIN_ios_ARCHS=arm64 \
  $(for l in GCC_S_LIB LIBATOMIC LIBDL LIBEXECINFO LIBPTHREAD LIBRT LIBSTDCXX LIBUNWIND; do echo -n "-DCOMPILER_RT_HAS_$l=OFF "; done) \
  -DCOMPILER_RT_INSTALL_PATH="$WORK/install/usr/lib/clang/$CLANG_MAJOR" \
  -DDARWIN_osx_BUILTIN_ARCHS='arm64;arm64e' -DDARWIN_ios_BUILTIN_ARCHS='arm64;arm64e' -DDARWIN_iossim_BUILTIN_ARCHS=arm64 \
  -DDARWIN_tvos_ARCHS=arm64 -DDARWIN_tvossim_ARCHS=arm64 -DDARWIN_watchos_ARCHS='arm64;arm64_32' -DDARWIN_watchossim_ARCHS=arm64 \
  -DDARWIN_tvos_BUILTIN_ARCHS=arm64 -DDARWIN_tvossim_BUILTIN_ARCHS=arm64 -DDARWIN_watchos_BUILTIN_ARCHS='arm64_32;arm64' -DDARWIN_watchossim_BUILTIN_ARCHS=arm64 \
  -DDARWIN_xros_BUILTIN_ARCHS='arm64;arm64e' -DDARWIN_xrossim_BUILTIN_ARCHS=arm64 -DDARWIN_xros_ARCHS=arm64 -DDARWIN_xrossim_ARCHS=arm64 \
  -DCOMPILER_RT_HAS_Z_TEXT=OFF -DCOMPILER_RT_DEFAULT_TARGET_ONLY=OFF
ninja -C "$WORK/build" -j16
ninja -C "$WORK/build" install
