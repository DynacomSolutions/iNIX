#!/bin/bash
# 10.INIX-295: one build of examples/swiftpm-resources with `swift build --build-system swiftbuild` (patched Swift Build, 3.INIX-078) for one triple,
# for scripts/runner/perf.py. The scratch path lives in the cell's cache, so a second triple built there shares it with the first.
# usage: perf-swiftbuild.sh OUT CACHE TRIPLE DOWNLOADS TOOLCHAINS REPO VIRAPTOR WORK
# The Swift SDK copy and the stand-in Developer dir are inputs, not cache: they are made once under WORK/swb-inputs.
set -eu
OUT=$1; CACHE=$2; TRIPLE=$3; DL=$4; TC=$5; REPO=$6; VIRAPTOR=$7; WORK=$8
SW=$DL/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr; BASE=$HOME/.swiftpm/swift-sdks/darwin.artifactbundle
RCS=$(ls "$DL"/rcodesign-0.29.0/*/rcodesign "$DL"/rcodesign-0.29.0/rcodesign 2>/dev/null | head -1)
I=$WORK/swb-inputs
if [ ! -f "$I/ok" ]; then
  rm -rf "$I"; mkdir -p "$I"
  python3 -I "$REPO/scripts/swiftbuild/make_swift_sdk.py" --bundle "$BASE" --host-clang-resource-dir "$SW/lib/clang/21" --out "$I/sdks/darwin.artifactbundle" >/dev/null
  python3 -I "$REPO/scripts/swiftbuild/make_developer_dir.py" --bundle "$I/sdks/darwin.artifactbundle" --out "$I/dev" --standins --viraptor "$VIRAPTOR" --rcodesign "$RCS" >/dev/null
  cp -r "$REPO/examples/swiftpm-resources" "$I/pkg"; touch "$I/ok"
fi
case $TRIPLE in
  arm64-apple-ios) DIR=Debug-iphoneos ;;
  arm64-apple-ios-simulator) DIR=Debug-iphonesimulator ;;
  *) echo "perf-swiftbuild.sh: unknown triple $TRIPLE" >&2; exit 2 ;;
esac
# the patched swift-build needs libswiftCore.so; the toolchain's libncurses/libtinfo 6.4 copies (for swiftc's RUNPATH) must not shadow the system ones it also loads
LIBS=$WORK/swb-libs; mkdir -p "$LIBS"; for f in "$SW"/lib/swift/linux/*.so*; do case $f in */libncurses*|*/libtinfo*) ;; *) ln -sf "$f" "$LIBS/";; esac; done
export PATH=$SW/bin:$PATH LD_LIBRARY_PATH=$LIBS DEVELOPER_DIR=$I/dev INIX_VIRAPTOR_ACTOOL=$VIRAPTOR INIX_RCODESIGN=$RCS
cd "$I/pkg"
"$TC/swift-build-patched/swift-build" --swift-sdk "$TRIPLE" --swift-sdks-path "$I/sdks" --scratch-path "$CACHE/b" --build-system swiftbuild -c debug -j 4 -v
mkdir -p "$OUT/products"; cp -a "$CACHE/b/out/Products/$DIR/." "$OUT/products/"
