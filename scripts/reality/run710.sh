#!/bin/sh
# 10.INIX-710: the Linux side. Runs the Mac-built metalrun598 and render710 (from a capture710.sh job log, reality710.py extract) under dxrun with
# softmtl and its GPU bridge to mtlhost, and compares them with the Mac's output.
#   sh scripts/reality/run710.sh WORK MACDIR
#     WORK    a scratch directory (FIFOs, logs, the softmtl and mtlhost builds)
#     MACDIR  the output of `reality710.py extract`: metalrun598, render710, metalrun598.txt, render710.txt
#   DXRUN, DXROOT: as scripts/darwinuser/run.sh (the 10.INIX-692 root: CoreRE resources included). SDK: a MacOSX.sdk for softmtl (default: the root's Xcode 27).
#   XV: the Xcode the Mac capture used (26 or 27; default 27), for the corpus libraries. INIX_MTL_DEVICE, VK_DRIVER_FILES: the Vulkan device mtlhost uses.
#   R710_FAMILIES: passed to softmtl as INIX_SOFTMTL_FAMILIES for the render run (default: softmtl's own list).
# Writes WORK/dxrun-metalrun598.txt, WORK/dxrun-render710.txt and the comparisons WORK/gate598.txt, WORK/compare710.txt.
set -u
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
W=$(mkdir -p "$1" && cd "$1" && pwd); M=$(cd "$2" && pwd)
root=${DXROOT:-/var/tmp/inix-596/root}; XV=${XV:-27}
sdk=${SDK:-$root/Applications/Xcode_27.app/Contents/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk}
sh "$repo/scripts/darwinuser/softmtl/build.sh" "$sdk" "$W/softmtl.dylib" >"$W/build.log" 2>&1 || { tail "$W/build.log"; exit 2; }
sh "$repo/scripts/darwinuser/softmtl/hostbuild.sh" "$W/mtlhost" >>"$W/build.log" 2>&1 || { tail "$W/build.log"; exit 2; }
mkdir -p "$W/tmp"
# mtlhost: bounded like every run here; killed by its PID at the end
INIX_MTL_TMPDIR="$W/tmp" INIX_MTL_FENCE_TIMEOUT_MS=60000 systemd-run --user --scope -q -p IOWeight=10 -p RuntimeMaxSec=3600 timeout 3600 "$W/mtlhost" "$W/gpu" >"$W/mtlhost.log" 2>&1 &
host=$!
i=0; while [ ! -p "$W/gpu/resp" ] && [ $i -lt 100 ]; do sleep 0.2; i=$((i + 1)); done
run() {  # SECONDS OUT PROGRAM ARGS...
  t=$1; out=$2; shift 2
  INIX_SOFTMTL_GPU="$W/gpu" DYLD_INSERT_LIBRARIES="$W/softmtl.dylib" sh "$repo/scripts/darwinuser/run.sh" "$t" "$@" >"$out" 2>&1
  echo "exit $?" >>"$out"
}
O=$repo/docs/research/artifacts/inix-532/oracle-xcode$XV
run 900 "$W/dxrun-metalrun598.txt" "$M/metalrun598" "$O" "$repo/docs/research/artifacts/inix-127/oracle/wide/metal"
python3 -I "$repo/scripts/metal-linux/gate598.py" "$M/metalrun598.txt" "$W/dxrun-metalrun598.txt" >"$W/gate598.txt"; echo "gate598 exit $?" >>"$W/gate598.txt"
grep -E "^(DIFF|MISSING|gate598)" "$W/gate598.txt"
if [ -n "${R710_FAMILIES:-}" ]; then export INIX_SOFTMTL_FAMILIES="$R710_FAMILIES"; fi
python3 -I "$repo/scripts/reality/usdz.py" pack "$W/Scene.usdz" "$repo/examples/visionos-lab/Assets.rkassets/Scene.usda" >/dev/null
R710_FRAMES=${R710_FRAMES:-8} run 1800 "$W/dxrun-render710.txt" "$M/render710" "$W/Scene.usdz"
python3 -I "$repo/scripts/reality/reality710.py" compare "$W/dxrun-render710.txt" "$M/render710.txt" >"$W/compare710.txt"; echo "compare exit $?" >>"$W/compare710.txt"
cat "$W/compare710.txt"
grep "softmtl: gpu: summary" "$W/dxrun-metalrun598.txt" "$W/dxrun-render710.txt"
kill "$host" 2>/dev/null; wait "$host" 2>/dev/null
exit 0
