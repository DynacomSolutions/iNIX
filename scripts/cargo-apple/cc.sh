#!/bin/sh
# 10.INIX-744: clang for one Apple triple with its SDK and ld64.lld; the linker and C/C++ compiler Cargo and the cc crate call.
# Called as bin/<rust-triple>-cc or bin/<rust-triple>-c++ (symlinks to this file). Values come from scripts/cargo-apple/env.sh.
# rustc passes -arch and the deployment target (-mmacosx-version-min / -mios-simulator-version-min ...) itself; the cc crate passes
# --target=<llvm triple>; a bare --target here only picks the platform for calls that name none.
set -eu
n=$(basename "$0"); t=${n%-c++}; t=${t%-cc}
cl=${CARGO_APPLE_CLANG:-clang}
case "$n" in *-c++) cl=$(dirname "$cl")/clang++; [ -x "$cl" ] || cl=clang++ ;; esac
case "$t" in
  aarch64-apple-darwin) tt=arm64-apple-macos11.0; s=${CARGO_APPLE_SDK_MACOSX:?run scripts/cargo-apple/env.sh} ;;
  x86_64-apple-darwin) echo "cargo-apple: x86_64 macOS is not supported: iNIX makes arm64 macOS apps only (use aarch64-apple-darwin)" >&2; exit 2 ;;   # 10.INIX-919
  aarch64-apple-ios) tt=arm64-apple-ios10.0; s=${CARGO_APPLE_SDK_IPHONEOS:?run scripts/cargo-apple/env.sh} ;;
  aarch64-apple-ios-sim) tt=arm64-apple-ios14.0-simulator; s=${CARGO_APPLE_SDK_IPHONESIMULATOR:?run scripts/cargo-apple/env.sh} ;;
  *) echo "cargo-apple: unknown triple $t" >&2; exit 2 ;;
esac
# 10.INIX-773: C++ uses the SDK's libc++ headers, as Xcode's clang does. A full LLVM install's clang prefers its own bin/../include/c++/v1,
# which has no __config_site for Apple targets (and is not the libc++ the SDK's libc++.tbd links). -stdlib++-isystem replaces that
# directory in the same place of the search order (after the caller's -I/-isystem); -nostdinc++ from the caller still turns it off.
cxx=; [ -d "$s/usr/include/c++/v1" ] && cxx=$s/usr/include/c++/v1
# rustc gives the deployment target as -m<os>-version-min (from MACOSX_DEPLOYMENT_TARGET and the like, 10.INIX-745); a versioned --target
# would override it (clang -Woverriding-option), so the triple then carries no version
tgt=--target=$tt; for a in "$@"; do case "$a" in --target=*|-target) tgt= ;; -m*-version-min=*|-mtargetos=*) tgt=--target=$(echo "$tt" | sed -E 's/(macos|ios)[0-9.]+/\1/');; esac; done
# 10.INIX-781: -lclang_rt.<os> (swift-rs) from Xcode's clang runtimes, where Apple's clang finds it (env.sh: CARGO_APPLE_CLANG_RT_DIR)
rt=; [ -n "${CARGO_APPLE_CLANG_RT_DIR:-}" ] && rt=-L$CARGO_APPLE_CLANG_RT_DIR
exec "$cl" ${tgt:+"$tgt"} -isysroot "$s" ${cxx:+-stdlib++-isystem "$cxx"} -fuse-ld=lld --ld-path="${CARGO_APPLE_LD64_LLD:-ld64.lld}" -Wno-unused-command-line-argument ${rt:+"$rt"} "$@"
