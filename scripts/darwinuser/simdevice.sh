#!/bin/bash
# mo-4zvmmv: a watchOS or visionOS simulator device on Linux: Apple's own runtime under dxrun, booted to the platform's shell (Carousel, SurfBoard).
#   simdevice.sh run   PLATFORM [sim-launch options] APP.app
#                      install the app through installd, open it through the shell and check that it stays alive (simlaunch.py --springboard;
#                      --screenshot FILE.png also keeps the device's screen)
#   simdevice.sh test  PLATFORM [xcuitest_run.py options] --host-app APP.app --xctest UITESTS.xctest --work DIR
#                      run an XCUITest bundle against the app
#   simdevice.sh build PLATFORM
#                      only build the device stand-ins; prints their folder
# PLATFORM is watchos or visionos. `inix sim` (cmd/sim.go) and the CI lane (watchvision_linux.sh) call this script.
# Environment:
#   INIX_SIM_RUNTIME   the platform's simulator runtime: a folder with RuntimeRoot/, Developer/ and Platform/ (what scripts/ci/simrt-inputs.sh pull prints),
#                      or a .simruntime bundle. `test` needs two more things of the platform. The test frameworks are Developer/ beside RuntimeRoot/, else
#                      --platform-dev DIR. SimulatorHID.framework, which brings the touches to the app, is in Platform/ beside RuntimeRoot/, else in
#                      INIX_SIM_PLATFORM_DIR (CoreSimulator's folder of the platform, .../Resources/Platforms/watchos or xros)
#   INIX_SIM_KIT       where the stand-ins are kept, one folder for each version of their sources (default $INIX_HOME/simkit, else ~/.cache/inix/simkit)
#   VK_DRIVER_FILES    visionOS only: the Vulkan driver that runs the shaders of the display (default: Lavapipe in /usr/share/vulkan/icd.d). Without one the app
#                      runs, but the screen stays empty. INIX_MTLHOST: a prebuilt executor (scripts/darwinuser/softmtl/hostbuild.sh); INIX_SIM_GPU_LOGS: a
#                      folder for its logs; INIX_AIR_CACHE: the folder of the translated shaders (default: air/ in the folder of the stand-ins)
#   and the dxrun component's env.sh: INIX_CLANG, DXROOT, DXRUN, INIX_MACHBROKER and INIX_SDK_IPHONESIMULATOR (the other simulator SDKs are beside it)
# Exit status: that of sim-launch or of xcuitest_run.py; 1 also when a shader executor ended during the run; 2 for a usage error or a missing input.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
die() { echo "simdevice: $*" >&2; exit 2; }
usage() { sed -n '2,/^# Exit status/p' "$0" | sed 's/^# \{0,1\}//'; }

case "${1:-}" in
-h | --help) usage; exit 0 ;;
run | test | build) cmd=$1 ;;
*) usage >&2; exit 2 ;;
esac
case "${2:-}" in
watchos) CATALOGUE=$HERE/coresim_catalogue_watchos.json SDKNAME=WatchSimulator ;;
visionos) CATALOGUE=$HERE/coresim_catalogue_xros.json SDKNAME=XRSimulator ;;
*) die "PLATFORM must be watchos or visionos, got '${2:-}'" ;;
esac
platform=$2; shift 2
for v in INIX_CLANG INIX_SDK_IPHONESIMULATOR; do [ -n "${!v:-}" ] || die "$v is not set (source the env.sh of the dxrun component)"; done
TARGET=$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["simTarget"])' "$CATALOGUE")
SDK=${INIX_SDK_IPHONESIMULATOR%/iPhoneSimulator.platform/*}/$SDKNAME.platform/Developer/SDKs/$SDKNAME.sdk
[ -f "$SDK/SDKSettings.json" ] || die "no $SDKNAME.sdk beside INIX_SDK_IPHONESIMULATOR ($SDK)"

# The stand-ins of the parts of a Mac that a device needs: launchd (lshost), notifyd, CoreSimulatorBridge, the display, IOSurface and Metal, and the maker of
# test configurations. The watchOS SDK marks mach_msg and posix_spawn unavailable, though the runtime's libSystem has them.
build_kit() { # OUT
  local t=$1.$$ pid rc=0; local -a pids=()
  rm -rf "$t"; mkdir -p "$t/SimFramebuffer.framework"
  cc() { "$INIX_CLANG" --target="$TARGET" -isysroot "$SDK" -fuse-ld=lld -D__WATCHOS_PROHIBITED= -D__WATCHOS_UNAVAILABLE= -O1 "$@"; }
  export INIX_SIM_TARGET=$TARGET INIX_SIM_SDK=$SDK
  cc -framework CoreFoundation -o "$t/lshost" "$HERE/fixtures/lshost.c" & pids+=($!)
  cc -framework CoreFoundation -o "$t/notifyhost" "$HERE/fixtures/notifyhost.c" & pids+=($!)
  cc -fobjc-arc -framework Foundation -lobjc -o "$t/xcconfig" "$HERE/fixtures/xcconfig.m" & pids+=($!)
  bash "$HERE/simbridge/build.sh" "$t/simbridge" & pids+=($!)
  sh "$HERE/simfb/build.sh" "$t/SimFramebuffer.framework/SimFramebuffer" & pids+=($!)
  sh "$HERE/iosurf/build.sh" "$t/iosurface.dylib" & pids+=($!)
  sh "$HERE/softmtl/build.sh" --sim "$t/softmtl.dylib" & pids+=($!)
  if [ "$platform" = visionos ]; then bash "$HERE/uiready/build.sh" "$t/uiready" & pids+=($!); fi   # UI tests wait for the window of the app
  for pid in "${pids[@]}"; do wait "$pid" || rc=1; done
  [ "$rc" -eq 0 ] || { rm -rf "$t"; return 1; }
  printf '#!/bin/sh\nexec sh "%s/simrun.sh" "$@"\n' "$HERE" > "$t/sim-run"; chmod +x "$t/sim-run"
  mv -T "$t" "$1" 2>/dev/null || rm -rf "$t"   # another process made the same folder first
}
kit_root=${INIX_SIM_KIT:-${INIX_HOME:+$INIX_HOME/simkit}}; kit_root=${kit_root:-${XDG_CACHE_HOME:-$HOME/.cache}/inix/simkit}
key=$({ echo "$HERE $TARGET"; "$INIX_CLANG" --version; cat "$SDK/SDKSettings.json"; cd "$HERE"
  find simdevice.sh simrun.sh fixtures/lshost.c fixtures/notifyhost.c fixtures/xcconfig.m fixtures/simfw.sh simbridge simfb iosurf softmtl uiready ../metal-linux/runtime -type f | LC_ALL=C sort | xargs cat; } | sha256sum | cut -c1-16)
kit=$kit_root/$platform-$key
if [ ! -d "$kit" ]; then
  mkdir -p "$kit_root"
  build_kit "$kit" >&2 && [ -x "$kit/lshost" ] || { echo "simdevice: the $platform stand-ins did not build in $kit_root" >&2; exit 1; }
fi
[ "$cmd" != build ] || { echo "$kit"; exit 0; }

for v in DXROOT DXRUN INIX_MACHBROKER INIX_SIM_RUNTIME; do [ -n "${!v:-}" ] || die "$v is not set (see simdevice.sh --help)"; done
rt=${INIX_SIM_RUNTIME%/}
if [ -d "$rt/Contents/Resources/RuntimeRoot" ]; then SIMROOT=$(cd "$rt/Contents/Resources/RuntimeRoot" && pwd -P)
elif [ -d "$rt/RuntimeRoot" ]; then SIMROOT=$(sh "$HERE/../ci/simroot-layout.sh" "$rt") || die "$rt is not a runtime folder"   # dyld_sim needs the path of a .simruntime
else die "INIX_SIM_RUNTIME $rt has no RuntimeRoot (it must be the runtime folder that $0 --help describes, or a .simruntime bundle)"; fi
have=$(python3 -I -c 'import plistlib, sys; print(plistlib.load(open(sys.argv[1], "rb"))["ProductName"])' "$SIMROOT/System/Library/CoreServices/SystemVersion.plist") || die "$SIMROOT has no SystemVersion.plist"
case "$platform:$have" in
watchos:Watch\ OS | watchos:watchOS | visionos:xrOS | visionos:visionOS) ;;
*) die "INIX_SIM_RUNTIME is a $have runtime, not a $platform one" ;;
esac
export SIMROOT INIX_SIM_CATALOGUE=$CATALOGUE INIX_LSHOST=$kit/lshost INIX_NOTIFYHOST=$kit/notifyhost INIX_SIMBRIDGE=$kit/simbridge INIX_SIM_RUN=$kit/sim-run \
  INIX_SIM_FRAMEBUFFER=$kit/SimFramebuffer.framework/SimFramebuffer INIX_IOSURFACE=$kit/iosurface.dylib INIX_SIM_LAUNCH=$HERE/simlaunch.py
# the settings that env.sh makes for an iOS device
unset INIX_SOFTMTL INIX_SIM_SOFTMTL INIX_SOFTMTL_GPU INIX_SIM_JOBSET INIX_SIM_DEVICE INIX_SIM_DEVELOPER INIX_XCCONFIG INIX_SB_LSD_SEED SIMHOME SIMROOT_HOME
tmp=$(mktemp -d "${TMPDIR:-/tmp}/simdevice.XXXXXX"); hosts=() host_jobs=()
cleanup() { local p; for p in ${hosts[@]+"${hosts[@]}"}; do kill "$p" 2>/dev/null || true; done; wait; rm -rf "$tmp"; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# visionOS draws everything with RealityKit, whose render server stops without a Metal device; Carousel draws on the CPU, as SpringBoard does. The device of
# softmtl runs no shader by itself: each daemon that the catalogue names in gpuJobs gets an executor of its own (mtlhost, on the host's Vulkan driver).
# gpuLibraries are the shader libraries those daemons load.
start_executors() {
  local host=${INIX_MTLHOST:-$kit/mtlhost} job dir i
  if [ -z "${VK_DRIVER_FILES:-}" ]; then
    VK_DRIVER_FILES=$(ls /usr/share/vulkan/icd.d/lvp_icd*.json 2>/dev/null | head -n 1 || true)
    [ -n "$VK_DRIVER_FILES" ] || { echo "simdevice: no Vulkan driver (Lavapipe, or VK_DRIVER_FILES)" >&2; return 1; }
  fi
  export INIX_AIR_JOBS=${INIX_AIR_JOBS:-$(nproc)} VK_DRIVER_FILES INIX_MTL_TMPDIR=$tmp/mtl INIX_AIR_CACHE=${INIX_AIR_CACHE:-$kit_root/air} INIX_AIR_MATSYNC=${INIX_AIR_MATSYNC:-scratch} INIX_MTLHOST_TRACE=${INIX_MTLHOST_TRACE:-1}
  mkdir -p "$INIX_MTL_TMPDIR" "$INIX_AIR_CACHE"
  job=${INIX_LLVM_BIN:-$(dirname "$INIX_CLANG")}; export INIX_LLVM_DIS=${INIX_LLVM_DIS:-$job/llvm-dis} INIX_LLVM_LINK=${INIX_LLVM_LINK:-$job/llvm-link}   # for air2spv.py
  if [ ! -x "$host" ]; then
    sh "$HERE/softmtl/hostbuild.sh" "$kit/mtlhost.$$" > "$kit/mtlhost.log" 2>&1 || { echo "simdevice: mtlhost did not build (a C compiler, zlib and Vulkan's headers): $kit/mtlhost.log" >&2; return 1; }
    mv "$kit/mtlhost.$$" "$host"
  fi
  # The shell refuses to open an app while its render server waits for shaders, and the first translation of these libraries takes minutes: make it before the boot.
  # A later boot finds them in INIX_AIR_CACHE. A library that this runtime does not have, or that fails here, is translated when a daemon asks for it.
  local -a libraries=()
  while read -r job; do [ ! -f "$SIMROOT$job" ] || libraries+=("$SIMROOT$job"); done < <(job_sets gpuLibraries)
  for job in ${libraries[@]+"${libraries[@]}"}; do "$host" --translate "$job" || true; done > "${INIX_SIM_GPU_LOGS:-$tmp}/mtlhost-translate.log" 2>&1
  while read -r job; do
    dir=$tmp/gpu-${#hosts[@]}; mkdir "$dir"
    "$host" "$dir" > "${INIX_SIM_GPU_LOGS:-$tmp}/mtlhost-$job.log" 2>&1 & hosts+=($!); host_jobs+=("$job")
    for i in $(seq 100); do [ ! -p "$dir/resp" ] || break; sleep 0.1; done
    [ -p "$dir/resp" ] || { echo "simdevice: mtlhost did not start" >&2; cat "${INIX_SIM_GPU_LOGS:-$tmp}/mtlhost-$job.log" >&2; return 1; }
    i=INIX_JOB_ENV_${job//./_}; export "$i=INIX_SOFTMTL_GPU=$dir${!i:+ ${!i}}"
  done < <(job_sets gpuJobs)
}
# The daemon of an executor that ended draws nothing more, so the screen and the run after that prove nothing.
executor_ended() {
  local i ended=1
  for i in ${hosts[@]+"${!hosts[@]}"}; do
    if ! kill -0 "${hosts[$i]}" 2>/dev/null; then
      ended=0; echo "simdevice: the shader executor of ${host_jobs[$i]} ended during the run: $(tail -n 1 "${INIX_SIM_GPU_LOGS:-$tmp}/mtlhost-${host_jobs[$i]}.log")" >&2
    fi
  done
  return "$ended"
}
job_sets() { python3 -I -c 'import json, sys; [print(j) for s in json.load(open(sys.argv[1]))["jobSets"].values() for j in s.get(sys.argv[2], ())]' "$CATALOGUE" "$1"; }   # KEY
if [ "$platform" = visionos ]; then
  export INIX_SOFTMTL=$kit/softmtl.dylib
  start_executors || echo "simdevice: no shaders run, so the screen stays empty" >&2
fi
[ ! -d "$rt/Platform" ] || export INIX_SIM_PLATFORM_DIR=$rt/Platform
rc=0
if [ "$cmd" = run ]; then
  python3 -I "$HERE/simlaunch.py" --springboard --timeout 1800 "$@" || rc=$?
  if executor_ended && [ "$rc" -eq 0 ]; then rc=1; fi
  exit "$rc"
fi
[ -e "${INIX_SIM_PLATFORM_DIR:-}/Library/Frameworks/SimulatorHID.framework/SimulatorHID" ] || die "no SimulatorHID.framework for $platform (Platform/ beside RuntimeRoot/, or INIX_SIM_PLATFORM_DIR): a UI test's touches would not reach the app"
dev=(); [ ! -d "$rt/Developer" ] || dev=(--platform-dev "$rt/Developer")
[ "$platform" != visionos ] || dev+=(--uiready "$kit/uiready")
python3 -I "$HERE/xcuitest_run.py" --target "$platform" --simroot "$SIMROOT" --xcconfig "$kit/xcconfig" --timeout 1800 "${dev[@]}" "$@" || rc=$?
if executor_ended && [ "$rc" -eq 0 ]; then rc=1; fi
exit "$rc"
