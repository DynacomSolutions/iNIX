#!/bin/sh
# 9.INIX-585: the SDKs of the two Xcode lanes the WatchKit cell builds with (Xcode 26.0 17A324 and Xcode 27.0 27A266a, the builds of the Mac oracle runners), one registry-cached bundle.
# Usage: xcode-lanes-inputs.sh key | exists | build | push | pull | env      (ROOT = $INIX_XCODE_LANES_ROOT, default $CI_SCRATCH/xcode-lanes-inputs, else /tmp/ci/xcode-lanes-inputs)
#   build  LANES/xcode-26-cirrus and LANES/xcode-27.0-cirrus, each with sdks/ (the tvOS, visionOS and watchOS platforms make_developer_dir.py wants, about 1.2 GB) and meta/version.plist,
#          read from the pinned public Cirrus images (scripts/sdk/lazy_lanes.py, no Apple login, no disk reassembly)
#          INIX-610: STUBS/xcode-26-cirrus and STUBS/xcode-27.0-cirrus with the .tbd stubs of iPhoneSimulator and MacOSX, read in the same pass, and
#          STUBS/xcode-26.5-cirrus with those of MacOSX 26.5 (Xcode 26.5 17F42): the SDK trees of scripts/launch-static/check.py sdkcheck. Stubs only, so they
#          cannot compile; measured 0.36 GB (26.0), 0.51 GB (27.0) and 0.34 GB (26.5) uncompressed.
#   pull   restore the bundle, plus the pinned swift-build-relocatable and viraptor-actool from the toolchains recipe (its default pull leaves swift-build-relocatable out;
#          INIX-658: its $ORIGIN-relative RUNPATH runs without LD_LIBRARY_PATH, see docs/research/inix-653-relocatable-runpath.md section 7)
#   env    exports INIX_XCODE_LANES, INIX_XCODE_LANES_STUBS, INIX_SWBUILD and INIX_VIRAPTOR_ACTOOL. The Swift toolchain, LLVM and rcodesign come from xcode-inputs.
# Same registry and credentials as lld-inputs.sh. No new runner pool.
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")")
ROOT=${INIX_XCODE_LANES_ROOT:-${CI_SCRATCH:-/tmp/ci}/xcode-lanes-inputs}; NAME=inix-xcode-lanes-inputs
. "$HERE/common.sh"
PLATFORMS=AppleTVOS,AppleTVSimulator,XROS,XRSimulator,WatchOS,WatchSimulator
STUB_PLATFORMS=iPhoneSimulator,MacOSX
PIP_URL=https://bootstrap.pypa.io/pip/zipapp/pip-26.2.2.pyz   # the same pins as xcode-inputs.sh (13.INIX-638: every download goes through get, bounded and hashed)
PIP_SHA=e5ef64ef63ff89a746014ad81658b76c1940385fdcdbc4fcbfa6e3ef1887352d
LZFSE_URL=https://github.com/lzfse/lzfse/archive/refs/tags/lzfse-1.0.tar.gz   # the same pin as xcode-inputs.sh: the SDK files of the image are LZFSE-compressed (decmpfs)
LZFSE_SHA=cf85f373f09e9177c0b21dbfbb427efaedc02d035d2aade65eb58a3cbf9ad267

key() { { hash_recipe_files "$SELF" "$HERE/common.sh"; cat "$HERE/pip-fsapfs.txt" "$HERE/../sdk/xcode_images.py" "$HERE/../sdk/lazy_sdks.py" "$HERE/../sdk/lazy_lanes.py" "$HERE/../sdk/apfs_extract.py"; } | sha256sum | cut -c1-32; }

case "${1:-}" in
key) key ;;
exists) exists ;;
env) echo "export INIX_XCODE_LANES='$ROOT/lanes' INIX_XCODE_LANES_STUBS='$ROOT/stubs'"; sh "$HERE/toolchains-inputs.sh" env ;;
build)
  mkdir -p "$ROOT/lanes" "$ROOT/stubs" "$ROOT/dl"
  python3 -m pip --version >/dev/null 2>&1 || { get "$PIP_URL" "$PIP_SHA" "$ROOT/dl/pip.pyz"; PIPRUN="python3 $ROOT/dl/pip.pyz"; }
  ${PIPRUN:-python3 -m pip} install --quiet --break-system-packages --target "$ROOT/pydeps" --require-hashes -r "$HERE/pip-fsapfs.txt"
  export INIX_PYDEPS="$ROOT/pydeps"   # python3 -I ignores PYTHONPATH, so lazy_sdks.py reads INIX_PYDEPS
  if [ ! -f "$ROOT/lib/liblzfse.so" ]; then
    get "$LZFSE_URL" "$LZFSE_SHA" "$ROOT/dl/lzfse.tgz"; untar "$ROOT/dl/lzfse.tgz" "$ROOT/deps-src"; mkdir -p "$ROOT/lib"
    gcc -O2 -shared -fPIC -o "$ROOT/lib/liblzfse.so" $(ls "$ROOT"/deps-src/lzfse-lzfse-1.0/src/*.c | grep -v lzfse_main)
  fi
  export INIX_LIBLZFSE=$ROOT/lib/liblzfse.so
  for lane in "xcode-26-cirrus xcode-26-cirrus $PLATFORMS $STUB_PLATFORMS" "xcode-27.0-cirrus xcode-27-cirrus $PLATFORMS $STUB_PLATFORMS" "xcode-26.5-cirrus xcode-26.5-cirrus - MacOSX"; do
    set -- $lane; full=$3; [ "$full" = - ] && full=""
    out=$ROOT/lanes/$1; [ -z "$full" ] && out=$ROOT/stubs/$1   # the 26.5 lane is stubs only; its meta/version.plist goes with them
    [ -f "$out/meta/version.plist" ] || INIX_LAYER_CACHE="$ROOT/layers" python3 -I "$REPO/scripts/sdk/lazy_lanes.py" --out "$out" --lane "$2" --platforms "$full" \
      --stubs-out "$ROOT/stubs/$1" --stub-platforms "$4" --layers "${INIX_LAZY_LAYERS:-16}"
    rm -rf "$ROOT/layers"
  done
  rm -rf "$ROOT/dl" "$ROOT/pydeps" "$ROOT/deps-src" "$ROOT/lib" ;;
push) pack_push application/vnd.inix.xcode-lanes-inputs.v1.tar+gzip lanes stubs ;;
pull)
  pull_unpack
  sh "$HERE/toolchains-inputs.sh" pull viraptor-actool swift-build-relocatable ;;
*) sed -n 2,12p "$0"; exit 2 ;;
esac
