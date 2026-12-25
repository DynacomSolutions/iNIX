#!/bin/sh
# Rebuilds bin/ on Linux (4.INIX-245): sanitizer, coverage and back-deployment binaries for the arm64 simulator variants (no macOS variant and no x86_64 simulator variant: iNIX builds arm64 only, 10.INIX-919, 10.INIX-942), to run on the macOS VM.
# Usage: build.sh DATA WORK. DATA is the iNIX data directory (pinned Swift 6.4.1, LLVM 23.1.3, Xcode 27.0 SDKs). WORK holds install/ from
# scripts/compilerrt/build_compiler_rt.sh and build_swift_compat.py. Sources are shared with ../vm-runtime-fixtures/src. Never run the results on Linux.
set -eu
D=$1; W=$2; H=$(cd "$(dirname "$0")" && pwd); R=$(cd "$H/../.." && pwd); S=../vm-runtime-fixtures/src
python3 -I "$R/scripts/lib/downloads.py" ensure --root "$D/downloads" swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr swift-6.4.1/usr/lib/x86_64-linux-gnu llvm-23.1.3/LLVM-23.1.3-Linux-X64 xcode-27-cirrus/sdks || exit 1   # 10.INIX-946: a missing entry comes from hq
SW=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr; LLVM=$D/downloads/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin; X=$D/downloads/xcode-27-cirrus/sdks
RES=$W/res; RT=$RES/clang/lib/darwin
export LD_LIBRARY_PATH=$D/downloads/swift-6.4.1/usr/lib/x86_64-linux-gnu
if [ ! -d "$RES" ]; then  # Linux Swift resource directory with the built compiler-rt and compatibility libraries overlaid (as scripts/compilerrt/prove.py does)
  mkdir -p "$RES"
  for e in $(ls "$SW/lib/swift"); do case $e in CoreFoundation|Block|dispatch|os|_FoundationCShims|_foundation_unicode) ;; *) ln -s "$SW/lib/swift/$e" "$RES/$e";; esac; done
  sed 's|header "|header "shims/|' "$SW/lib/swift/shims/module.modulemap" > "$RES/module.modulemap"
  python3 -I "$R/scripts/swiftbuild/make_compat_sdk.py" --compat-root "$W/install" --overlay-resource-dir "$RES" --clang-version 21
fi
rm -rf "$H/bin"; cd "$H"  # relative source paths keep the build host out of __FILE__ and coverage names
# The coverage mapping stores the compilation directory; "." keeps the build host out (llvm-cov then resolves against its working directory).
# variant | clang/swift target | SDK platform dir | SDK name | compiler-rt suffix | sanitizers and profile runtime built (1) or not (0)
while IFS='|' read -r V T P N RS RTOK; do
  SDK=$X/$P.platform/Developer/SDKs/$N.sdk; O=$H/bin/$V; mkdir -p "$O"
  cc() { "$SW/bin/clang" --target=$T -isysroot "$SDK" -mlinker-version=1000 --ld-path="$LLVM/ld64.lld" -resource-dir "$RES/clang" "$@"; }
  swiftc() { "$SW/bin/swiftc" -target $T -sdk "$SDK" -resource-dir "$RES" -Xcc -isystem -Xcc "$SW/lib/swift/clang/include" -module-cache-path "$W/mc245" -language-mode 6 \
    -use-ld="$LLVM/ld64.lld" -Xclang-linker -mlinker-version=1000 -Xclang-linker -isysroot -Xclang-linker "$SDK" -Xclang-linker -resource-dir -Xclang-linker "$RES/clang" "$@"; }
  swiftc $S/backdeploy.swift -o "$O/backdeploy"
  [ "$RTOK" = 1 ] || continue
  # The Swift 6.4.1 clang does not count xros as iOS in its ASan shadow mapping (it uses the constant AArch64 offset), but the runtime does (dynamic
  # shadow): without this flag the first instrumented access faults (BUS) on the visionOS simulator.
  case $V in xros*) FDS="-mllvm -asan-force-dynamic-shadow";; *) FDS="";; esac
  cc -fsanitize=address $FDS $S/asan.c -o "$O/asan"
  cc -fsanitize=undefined $S/ubsan.c -o "$O/ubsan"
  cc -fprofile-instr-generate -fcoverage-mapping -fcoverage-compilation-dir=. $S/cov.c -o "$O/cov-c"
  swiftc -profile-generate -profile-coverage-mapping -file-prefix-map "$H=." $S/backdeploy.swift -o "$O/cov-swift"
  for l in asan ubsan; do cp "$RT/libclang_rt.${l}_${RS}_dynamic.dylib" "$O/"; "$LLVM/llvm-strip" -S "$O/libclang_rt.${l}_${RS}_dynamic.dylib"; done
  for b in asan ubsan; do "$LLVM/llvm-install-name-tool" -delete_rpath "$RT" "$O/$b"; done  # the dylib beside the binary is used (@executable_path)
done <<LIST
iossim-arm64|arm64-apple-ios13.0-simulator|iPhoneSimulator|iPhoneSimulator27.0|iossim|1
tvossim-arm64|arm64-apple-tvos13.0-simulator|AppleTVSimulator|AppleTVSimulator27.0|tvossim|1
watchossim-arm64|arm64-apple-watchos7.0-simulator|WatchSimulator|WatchSimulator27.0|watchossim|1
xrossim-arm64|arm64-apple-xros1.0-simulator|XRSimulator|XRSimulator27.0|xrossim|1
LIST
