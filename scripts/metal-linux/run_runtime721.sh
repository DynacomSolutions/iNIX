#!/bin/bash
# 10.INIX-721 (review of #1086): run the C and Swift runtime tests. VK_DRIVER_FILES selects the Vulkan driver.
#   scripts/metal-linux/run_runtime721.sh WORKDIR     CC and SWIFTC select the compilers.
# Builds the runtime and the AIR test libraries, then builds and runs runtime721.c (sampler slots, depth32+stencil8,
# zero buffer, buffer address tags) and runtime717.c (indirect draws and dispatches, barycentrics, 4x multisample, refused visible-function link).
# INIX_QUARTZCORE_METALLIB points to the optional iOS 27 QuartzCore library.
# INIX_FX719_METALLIB overrides the optional fx719a.metallib used by runtime_bicubic.py.
# The Swift test checks the sRGB argument handle written by MTLArgumentEncoder.
# bridge717.py checks the client against both a legacy peer and the current mtlhost.
# Exits 1 when a test fails and 2 when a build fails.
set -u
cd "$(dirname "$0")/../.." || exit 2
W="$(mkdir -p "$1" && cd "$1" && pwd)"; CC="${CC:-cc}"; M=scripts/metal-linux; R=$M/runtime
"$R/build.sh" "$W" "$M/runtime721_encoder.swift" "$M/runtime_rate_pass.swift" >"$W/build.log" 2>&1 || { tail -30 "$W/build.log"; exit 2; }
export INIX_MTL_TMPDIR="$W"
rc=0
for n in 721 717; do
  python3 -I "$M/runtime$n.py" "$W/t$n.metallib" || { echo "runtime$n.py: FAIL"; exit 2; }
  "$CC" -std=c11 -O2 -I"$R" -o "$W/runtime$n" "$M/runtime$n.c" -L"$W" -linixmtl -Wl,-rpath,"$W" >"$W/build$n.log" 2>&1 || { tail -30 "$W/build$n.log"; exit 2; }
  timeout 600 "$W/runtime$n" "$W/t$n.metallib" 2>&1 | tee "$W/run$n.log"; r=${PIPESTATUS[0]}
  echo "runtime$n exit $r"; [ "$r" = 0 ] || rc=1
  grep -q "^KNOWN:" "$W/run$n.log" && echo "runtime$n: known case on this device (listed above), not a pass of that case"
  if [ "$n" = 717 ]; then
    INIX_MTL_BOUNDS=2 timeout 600 "$W/runtime717" "$W/t717.metallib" --resolve-only 2>&1 | tee "$W/run717-bounds.log"
    r=${PIPESTATUS[0]}
    echo "runtime717 resolve with bounds reporting exit $r"; [ "$r" = 0 ] || rc=1
  fi
done
timeout 600 "$W/runtime721_encoder" "$W/t721.metallib" 2>&1 | tee "$W/run721_encoder.log"; r=${PIPESTATUS[0]}
echo "runtime721_encoder exit $r"; [ "$r" = 0 ] || rc=1
case "${VK_DRIVER_FILES:-}" in
  *lvp_icd*)
    for bounds in 0 2; do
      INIX_MTL_BOUNDS="$bounds" timeout 60 python3 -I "$M/runtime_bicubic.py" "$W/libinixmtl.so" || rc=1
    done
    ;;
esac
B=scripts/darwinuser/softmtl
"$CC" -std=c11 -D_POSIX_C_SOURCE=200809L -O2 -fPIC -shared -pthread -o "$W/bridge717.so" "$B/bridge.c" || exit 2
CC="$CC" sh "$B/hostbuild.sh" "$W/mtlhost" >"$W/build-host.log" 2>&1 || { tail -30 "$W/build-host.log"; exit 2; }
CC="$CC" INIX_MTLHOST_OWNERSHIP_TEST=1 sh "$B/hostbuild.sh" "$W/mtlhost-ownership" >"$W/build-host-ownership.log" 2>&1 ||
  { tail -30 "$W/build-host-ownership.log"; exit 2; }
timeout 60 python3 -I "$M/bridge717.py" legacy "$W" || rc=1
case "${VK_DRIVER_FILES:-}" in
  *lvp_icd*)
    python3 -I "$M/bridge717.py" rate-library "$W/rate_pass.metallib" || exit 2
    for bounds in 0 2; do
      INIX_MTL_BOUNDS="$bounds" timeout 60 python3 -I "$M/bridge717.py" rate "$W" || rc=1
      INIX_MTL_BOUNDS="$bounds" timeout 60 "$W/runtime_rate_pass" "$W/rate_pass.metallib" || rc=1
    done
    ;;
esac
if timeout 60 python3 -I "$M/bridge717.py" current "$W" mtlhost-ownership; then
  "$CC" -std=c11 -O2 -I"$R" -o "$W/runtime_tile" "$M/runtime_tile.c" -L"$W" -linixmtl -Wl,-rpath,"$W" || exit 2
  timeout 60 "$W/runtime_tile" "$W/tile_store.metallib" || rc=1
  case "${VK_DRIVER_FILES:-}" in
    *lvp_icd*)
      for bounds in 0 2; do
        INIX_MTL_BOUNDS="$bounds" timeout 60 "$W/runtime_tile" "$W/tile_shuffle.metallib" shuffle || rc=1
        if [ -n "${INIX_QUARTZCORE_METALLIB:-}" ]; then
          INIX_MTL_BOUNDS="$bounds" timeout 310 python3 -IB "$M/bridge717.py" quartz "$W" "$INIX_QUARTZCORE_METALLIB" || rc=1
        fi
      done
      LP_NATIVE_VECTOR_WIDTH=256 timeout 60 "$W/runtime_tile" "$W/tile_barrier.metallib" 8 || rc=1
      LP_NATIVE_VECTOR_WIDTH=1024 timeout 60 "$W/runtime_tile" "$W/tile_barrier.metallib" 32 || rc=1
      ;;
  esac
else
  rc=1
fi
[ "$rc" = 0 ] && echo "run_runtime721: PASS" || echo "run_runtime721: FAIL"
exit $rc
