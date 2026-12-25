#!/bin/bash
set -u
D=${D:?set D to a scratch dir that holds the sources and gen788.c}
W=$(cd "$(dirname "$0")/../../../.." && pwd)
[ -x $D/dxrun ] || CC=$INIX_CLANG sh $W/scripts/darwinuser/build.sh $D/dxrun >/dev/null || exit 1
$INIX_CLANG --target=arm64-apple-macos14.0 -isysroot $INIX_SDK_MACOSX -fuse-ld=lld -O1 -o $D/win788b $D/win788b.c $D/gen788.c || exit 1
export DXRUN=$D/dxrun DXRUN_NO_SCOPE=1
for m in ${MODES:-3 4 5 6}; do for n in 1 4 8 16; do for k in 1 2; do
  sh $W/scripts/darwinuser/run.sh 60 $D/win788b $n $m 2>&1 | tail -1
done; done; done
