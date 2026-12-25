#!/bin/bash
# build dxrun and the repro, then run N = 1 4 8 16 for each mode
set -u
D=${D:?set D to a scratch dir that holds the sources and gen788.c}
W=$(cd "$(dirname "$0")/../../../.." && pwd)
CC=$INIX_CLANG sh $W/scripts/darwinuser/build.sh $D/dxrun >/dev/null || exit 1
$INIX_CLANG --target=arm64-apple-macos14.0 -isysroot $INIX_SDK_MACOSX -fuse-ld=lld -O1 -o $D/win788 $D/win788.c || exit 1
export DXRUN=$D/dxrun DXRUN_NO_SCOPE=1
for m in ${MODES:-0 1 2}; do for n in 1 4 8 16; do for k in 1 2 3; do
  sh $W/scripts/darwinuser/run.sh 60 $D/win788 $n $m 2>&1 | tail -1
done; done; done
