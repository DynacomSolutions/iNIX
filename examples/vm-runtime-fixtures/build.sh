#!/bin/sh
# Rebuilds bin/ and files/ on Linux (4.INIX-117, 4.INIX-126). Usage: build.sh DATA WORK [RTLIB]
# DATA is the iNIX data directory (pinned Swift 6.4.1, LLVM 23.1.3, Xcode 27.0 SDKs); WORK holds the Darwin runtime install and the prove resource dir
# from scripts/compilerrt/prove.py (WORK/prove/res already has libclang_rt.* and libswiftCompatibility*.a overlaid). Never run the results on Linux.
# RTLIB is the lib/darwin directory of a scripts/compilerrt/build_compiler_rt.sh install built with its file-prefix maps; the two shipped sanitizer
# dylibs are copied from there (LLVM compiler-rt built from swiftlang/llvm-project, not Apple's Xcode copies). Default: the prove resource dir.
set -eu
D=$1; W=$2; H=$(cd "$(dirname "$0")" && pwd); R=$(cd "$H/../.." && pwd)
python3 -I "$R/scripts/lib/downloads.py" ensure --root "$D/downloads" swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr swift-6.4.1/usr/lib/x86_64-linux-gnu llvm-23.1.3/LLVM-23.1.3-Linux-X64 xcode-27-cirrus/sdks || exit 1   # 10.INIX-946: a missing entry comes from hq
SW=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr; LLVM=$D/downloads/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin
SDK=$D/downloads/xcode-27-cirrus/sdks/MacOSX.platform/Developer/SDKs/MacOSX27.0.sdk; RES=$W/prove/res
RT=$RES/clang/lib/darwin; RTLIB=${3:-$RT}; T=arm64-apple-macos12.0
export LD_LIBRARY_PATH=$D/downloads/swift-6.4.1/usr/lib/x86_64-linux-gnu
cc() { "$SW/bin/clang" --target=$T -isysroot "$SDK" -mlinker-version=1000 --ld-path="$LLVM/ld64.lld" -resource-dir "$RES/clang" "$@"; }
mkdir -p "$H/bin" "$H/files"; cd "$H"  # relative source paths keep the build host out of __FILE__ and coverage names
cc -fsanitize=address src/asan.c -o "$H/bin/asan"
cc -fsanitize=undefined src/ubsan.c -o "$H/bin/ubsan"
cc -fprofile-instr-generate -fcoverage-mapping src/cov.c -o "$H/bin/cov-c"
cp "$RTLIB/libclang_rt.asan_osx_dynamic.dylib" "$RTLIB/libclang_rt.ubsan_osx_dynamic.dylib" "$H/bin/"
# Strip debug-map stabs (build host object paths). The macOS job re-signs everything anyway.
for l in asan ubsan; do "$LLVM/llvm-strip" -S "$H/bin/libclang_rt.${l}_osx_dynamic.dylib"; done
# Swift: deployment macOS 11.0 (below the 5.5 concurrency and 5.9 pack thresholds), so the compatibility libraries are force-loaded.
swiftc() { "$SW/bin/swiftc" -target arm64-apple-macos11.0 -sdk "$SDK" -resource-dir "$RES" -Xcc -isystem -Xcc "$SW/lib/swift/clang/include" -module-cache-path "$W/mc117" -language-mode 6 \
  -use-ld="$LLVM/ld64.lld" -Xclang-linker -mlinker-version=1000 -Xclang-linker -isysroot -Xclang-linker "$SDK" -Xclang-linker -resource-dir -Xclang-linker "$RES/clang" "$@"; }
swiftc src/backdeploy.swift -o "$H/bin/backdeploy"
swiftc -profile-generate -profile-coverage-mapping src/backdeploy.swift -o "$H/bin/cov-swift"
F=$R/examples/appletools-fixtures
python3 -I "$R/scripts/appletools/metal.py" compile "$F/Shader.metal" "$H/files/shader-macosx.metallib" macosx
rm -f "$H/files/shader-macosx.metallib.air"
rm -rf "$H/files/Fixture.momd" "$H/files/Tiny.mlmodelc"
python3 -I "$R/scripts/appletools/coredata.py" compile "$F/Fixture.xcdatamodeld" "$H/files/Fixture.momd"
python3 -I "$R/scripts/appletools/coreml.py" "$F/Tiny.mlmodel" "$H/files"
# The driver adds the build host's runtime directory as an rpath; drop it so no host path ships and the dylib beside the binary is used.
for b in asan ubsan; do "$LLVM/llvm-install-name-tool" -delete_rpath "$RT" "$H/bin/$b"; done
# 9.INIX-679: the loader of the Metal / Core Data / Core ML step, built on Linux so the dxrun lane needs no Mac swiftc. It imports Foundation,
# CoreData, CoreML and Metal from the SDK, so the resource directory must not carry the Linux CoreFoundation, Block, dispatch and os modules
# (they shadow the SDK's): a resource directory of links to everything else, with the shims module map moved up one level.
LR=$W/res679/lib/swift; rm -rf "$W/res679"; mkdir -p "$LR"
for e in "$SW"/lib/swift/*; do case ${e##*/} in CoreFoundation|Block|dispatch|os|_FoundationCShims|_foundation_unicode) ;; *) ln -s "$e" "$LR/";; esac; done
sed 's|header "|header "shims/|' "$SW/lib/swift/shims/module.modulemap" > "$LR/module.modulemap"
loader() { "$SW/bin/swiftc" -target arm64-apple-macos$1 -sdk "$SDK" -resource-dir "$LR" -Xcc -isystem -Xcc "$SW/lib/swift/clang/include" -module-cache-path "$W/mc679" \
  -Xcc -fmodules-cache-path="$W/cmc679" -use-ld="$LLVM/ld64.lld" -Xclang-linker -mlinker-version=1000 ${3:-src/loader.swift} -o "$2"; }
loader 14.0 "$H/bin/loader"
# 9.INIX-684: the same source with deployment macOS 13.0, for the macOS 13 root (the macOS 14.0 loader is refused there by dyld: it needs a Swift 5.9 symbol).
loader 13.0 "$H/bin/loader13" src/loader13.swift
