#!/bin/bash
# 4.INIX-648: the Linux side of the real-shape run (docs/research/artifacts/inix-648/plan.txt) on a real GPU, under the 4.INIX-613 safety rules of run617.py (chunks of
# 5, a fence timeout on every submit, deny.txt, a stop at 3 device losses, the kernel log checked after every chunk), compared with the Mac capture.
#   scripts/metal-linux/run648.sh WORKDIR LIBDIR     SWIFTC is honoured; LIBDIR holds the 4.INIX-540 oracle libraries (Xcode 26), checked against their sha256 first.
# The libraries are 1-18 MB each and are not committed, so this is not a CI step (see docs/research/inix-648-real-shapes.md). Translations are shared between the
# chunk processes through INIX_AIR_CACHE, and the runtime's scratch copies go to /dev/shm.
set -u
cd "$(dirname "$0")/../.." || exit 2
W="$(mkdir -p "$1" && cd "$1" && pwd)"; L="$2"
A=docs/research/artifacts/inix-648
for lib in $(awk '/^case /{print $4}' "$A/plan.txt" | sort -u); do
  key="${lib%@macosx.metallib}"; key="${key//__//}"
  want=$(grep -E "^RESULT $key macosx " docs/research/artifacts/inix-540/oracle-xcode26.txt | sed -E 's/.*sha256=([0-9a-f]+).*/\1/')
  have=$(sha256sum "$L/$lib" | cut -d' ' -f1)
  [ "$want" = "$have" ] || { echo "run648: $lib sha256 $have is not the oracle's $want"; exit 2; }
done
echo "run648: libraries are the 4.INIX-540 oracle's"
scripts/metal-linux/runtime/build.sh "$W/build" examples/vm-runtime-fixtures/src/metalcorpus611.swift >"$W/build.log" 2>&1 || { tail -30 "$W/build.log"; exit 2; }
mkdir -p /dev/shm/inix648 "$W/cache"
export INIX_MTL_TMPDIR=/dev/shm/inix648 INIX_AIR_CACHE="$W/cache" INIX_AIR_JOBS="${INIX_AIR_JOBS:-16}"
python3 -I scripts/metal-linux/run617.py "$W/build/metalcorpus611" "$PWD/$A/plan.txt" "$L" "$W/run" >"$W/linux.log" 2>&1; echo "run617 exit $?"
rm -rf /dev/shm/inix648
grep -E "^(DEVICE|LOSS|STOPPED|DONE)" "$W/linux.log" | sort | uniq -c | cut -c1-200
python3 -I scripts/metal-linux/gate611.py "$A/mac-xcode26.log.gz" "$W/linux.log" --plan "$A/plan.txt" >"$W/gate.txt"
grep -E "^(project|gate611)" "$W/gate.txt"
