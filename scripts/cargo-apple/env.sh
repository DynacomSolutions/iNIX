#!/bin/sh
# 10.INIX-744: Cargo set-up for the Apple targets on Linux: iNIX's SDKs, clang and ld64.lld as linker and C compiler, and dxrun as the
# test runner (CARGO_TARGET_<TRIPLE>_RUNNER). Prints export lines:
#   eval "$(sh scripts/cargo-apple/env.sh)"            then: cargo build|test --target aarch64-apple-darwin (or another triple below)
#   sh scripts/cargo-apple/env.sh --github             appends the same to $GITHUB_ENV and $GITHUB_PATH (CI steps after this one)
# Triples: aarch64-apple-darwin and aarch64-apple-ios-sim build and run under dxrun; aarch64-apple-ios builds only (no iOS device runtime):
# use `cargo test --no-run` for it; its runner says so and fails. x86_64-apple-darwin is wired to a linker and a runner that refuse with a message:
# iNIX makes arm64 macOS apps only (10.INIX-919).
# Reads the 10.INIX-741 consumer contract (.github/actions/setup, $INIX_HOME/env.sh): INIX_SDK_MACOSX, INIX_SDK_IPHONEOS,
# INIX_SDK_IPHONESIMULATOR, INIX_CLANG, INIX_LD64_LLD, INIX_CLANG_RT_DARWIN, DXRUN, QEMU, DXROOT; SIMROOT (an iOS simulator RuntimeRoot) for -ios-sim runs.
# Without INIX_SDK_* the SDKs are looked up under $INIX_HOME/downloads (or $INIX_DOWNLOADS) xcode-27-cirrus, then xcode-27.1-cirrus.
# Without INIX_CLANG and INIX_LD64_LLD the PATH's clang and ld64.lld are used.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
dl=${INIX_DOWNLOADS:-${INIX_HOME:+$INIX_HOME/downloads}}
sdk() {   # sdk VAR PLATFORM: the .sdk path from VAR or the downloads tree
  eval "v=\${$1:-}"
  if [ -z "$v" ] && [ -n "$dl" ]; then
    for pin in xcode-27-cirrus xcode-27.1-cirrus; do
      c="$dl/$pin/sdks/$2.platform/Developer/SDKs/$2.sdk"; [ -d "$c" ] && { v=$c; break; }
    done
  fi
  [ -n "$v" ] && [ -d "$v" ] || { echo "cargo-apple: no $2 SDK: set $1 (10.INIX-741 setup) or INIX_HOME" >&2; exit 2; }
  echo "$v"
}
mac=$(sdk INIX_SDK_MACOSX MacOSX); ios=$(sdk INIX_SDK_IPHONEOS iPhoneOS); sim=$(sdk INIX_SDK_IPHONESIMULATOR iPhoneSimulator)
clang=${INIX_CLANG:-$(command -v clang)}; lld=${INIX_LD64_LLD:-$(command -v ld64.lld)}
[ -x "$clang" ] && [ -x "$lld" ] || { echo "cargo-apple: clang ($clang) or ld64.lld ($lld) not found" >&2; exit 2; }
out() {
  if [ "${github:-}" ]; then printf '%s=%s\n' "$1" "$2" >> "$GITHUB_ENV"; else printf "export %s='%s'\n" "$1" "$2"; fi
}
github=; [ "${1:-}" = --github ] && github=1
out CARGO_APPLE_SDK_MACOSX "$mac"; out CARGO_APPLE_SDK_IPHONEOS "$ios"; out CARGO_APPLE_SDK_IPHONESIMULATOR "$sim"
out CARGO_APPLE_CLANG "$clang"; out CARGO_APPLE_LD64_LLD "$lld"
# 10.INIX-781: Xcode's clang runtimes (libclang_rt.ios.a, .osx.a, ...): swift-rs (Tauri's iOS plugins) links -lclang_rt.<os>, which Apple's
# clang finds in its resource folder. From INIX_CLANG_RT_DARWIN, else the downloads tree's Xcode toolchain; none, no variable.
rt=${INIX_CLANG_RT_DARWIN:-}
if [ -z "$rt" ] && [ -n "$dl" ]; then
  for c in "$dl"/xcode-27-cirrus/toolchain/usr/lib/clang/*/lib/darwin "$dl"/xcode-27.1-cirrus/toolchain/usr/lib/clang/*/lib/darwin; do
    [ -f "$c/libclang_rt.ios.a" ] && { rt=$c; break; }
  done
fi
[ -n "$rt" ] && out CARGO_APPLE_CLANG_RT_DIR "$rt"
for t in aarch64-apple-darwin x86_64-apple-darwin aarch64-apple-ios aarch64-apple-ios-sim; do
  T=$(echo "$t" | tr 'a-z-' 'A-Z_'); u=$(echo "$t" | tr - _)
  out "CARGO_TARGET_${T}_LINKER" "$here/bin/$t-cc"
  out "CARGO_TARGET_${T}_RUNNER" "$here/runner.sh $t"
  # the cc crate (C dependencies) and bindgen-free build scripts: compiler, archiver
  out "CC_$u" "$here/bin/$t-cc"; out "CXX_$u" "$here/bin/$t-c++"; out "AR_$u" "$(dirname "$clang")/llvm-ar"
  # 10.INIX-818: the cmake crate (whisper-rs-sys, other -sys crates that run CMake): toolchain file with the LLVM binutils under the names CMake looks for
  out "CMAKE_TOOLCHAIN_FILE_$u" "$here/cmake-toolchain.cmake"
done
# xcrun stand-in (bin/xcrun) for build scripts that ask for the SDK path, as cc-rs does when SDKROOT is not set
if [ "$github" ]; then echo "$here/bin" >> "$GITHUB_PATH"; else printf "export PATH='%s':\"\$PATH\"\n" "$here/bin"; fi
