#!/bin/sh
# 4.INIX-597: run one iOS simulator program under dxrun, the way `simctl spawn` starts it on a Mac: the macOS dyld of the Darwin root
# loads the program, sees an iOS-simulator platform, and hands over to the runtime's dyld_sim through DYLD_ROOT_PATH.
#   scripts/darwinuser/simrun.sh SECONDS SIM_PROGRAM [ARGS...]
#   SIMROOT=the runtime's RuntimeRoot (default /var/tmp/inix-597/sim/.../iOS 27.0.simruntime/Contents/Resources/RuntimeRoot)
#   SIMHOME=the device's data directory (default /var/tmp/inix-597/device/data); DXRUN and DXROOT as for run.sh.
#   SIM_DT_MODE=value for OS_ACTIVITY_DT_MODE (default 1, as Xcode's test runs set it); set it empty to leave the variable
#   unset, as a plain `simctl spawn` does: then NSLog writes its own stderr line (INIX-661).
# The environment is the one CoreSimulator gives a spawned process (SIMULATOR_* names, HOME and TMPDIR in the device's data directory).
# 10.INIX-673: SIM_VERSION, SIM_BUILD, SIM_PRODUCT_CLASS, SIM_DEVICE_NAME and SIM_MODEL set the runtime and device values (default the
# iOS 27.0 runtime on an iPhone 17 Pro); scripts/darwinuser/tvos673.sh sets them for tvOS 27.0 (24J360) on an Apple TV 4K (3rd generation).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
sr=${SIMROOT:-"/var/tmp/inix-597/sim/Library/Developer/CoreSimulator/Profiles/Runtimes/iOS 27.0.simruntime/Contents/Resources/RuntimeRoot"}
# 14.INIX-809: DYLD_ROOT_PATH and the SIMULATOR_ROOT names get the real path: dyld_sim loads files outside its shared cache (accessibility
# bundles) only from a path that holds simruntime/Contents/Resources/RuntimeRoot, and a symlink path does not count
sr=$(realpath "$sr")
case $sr in *simruntime/Contents/Resources/RuntimeRoot*) ;; *) echo "sim-run: $sr is not in a .simruntime/Contents/Resources/RuntimeRoot layout; accessibility bundles will not load" >&2 ;; esac
home=${SIMHOME:-/var/tmp/inix-597/device/data}
mkdir -p "$home/tmp" "$home/Library/Preferences" "$home/Library/Caches" "$home/Documents"
dtmode=${SIM_DT_MODE-1}
udid=${SIMULATOR_UDID:-6F1D7E5A-597C-4E1B-9A4B-0000000597AA}
export DXRUN=${DXRUN:-/var/tmp/inix-597/bin/dxrun} DXROOT=${DXROOT:-/var/tmp/inix-597/root}
# 10.INIX-761: the consumer entry copies this file to $INIX_HOME/bin/sim-run beside darwin-run (run.sh); the qemu and scope settings of run.sh pass through
run=$here/run.sh; [ -f "$run" ] || run=$here/darwin-run
# 10.INIX-873: dxrun's cache of patched segments stays in the host's cache directory, not in the device's HOME set below
cache=${DXRUN_CACHE_DIR:-}; [ -n "$cache" ] || { [ -n "${XDG_CACHE_HOME:-}" ] && cache=$XDG_CACHE_HOME/dxrun/patched; } || { [ -n "${HOME:-}" ] && cache=$HOME/.cache/dxrun/patched; } || :
# 10.INIX-902: env -i below drops the host's TMPDIR (the guest's TMPDIR is the device's), so dxrun could not find where to put Darwin's /tmp. The
# folder is decided here: the caller's DXRUN_TMP (used, never removed), else a new $TMPDIR/dxrun-s.XXXXXX when the host's TMPDIR is an absolute path,
# removed when the run ends. Without either, dxrun uses the host's /tmp as before and this script still ends with exec.
dxtmp=${DXRUN_TMP:-}; own=
if [ -z "$dxtmp" ]; then case ${TMPDIR:-} in /*) dxtmp=$(mktemp -d "${TMPDIR%/}/dxrun-s.XXXXXX") && own=command || dxtmp= ;; esac; fi
if [ -n "$own" ]; then trap 'rm -rf "$dxtmp"' EXIT; trap 'exit 143' HUP INT TERM; fi
rc=0
${own:-exec} env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-}" ${DBUS_SESSION_BUS_ADDRESS:+DBUS_SESSION_BUS_ADDRESS=$DBUS_SESSION_BUS_ADDRESS} \
  ${DXRUN_TRACE:+DXRUN_TRACE=$DXRUN_TRACE} ${DXRUN_TRACE_TS:+DXRUN_TRACE_TS=$DXRUN_TRACE_TS} ${DXRUN_NO_DYLD_FAST:+DXRUN_NO_DYLD_FAST=$DXRUN_NO_DYLD_FAST} ${DXRUN_PATCH_CHECK:+DXRUN_PATCH_CHECK=$DXRUN_PATCH_CHECK} ${DXRUN_LOG:+DXRUN_LOG=$DXRUN_LOG} ${DXRUN_STRICT:+DXRUN_STRICT=$DXRUN_STRICT} ${DXRUN_IPC:+DXRUN_IPC=$DXRUN_IPC} ${DXRUN_BROKER:+DXRUN_BROKER=$DXRUN_BROKER} \
  ${cache:+DXRUN_CACHE_DIR=$cache} ${DXRUN_CACHE:+DXRUN_CACHE=$DXRUN_CACHE} ${DXRUN_CACHE_MAX:+DXRUN_CACHE_MAX=$DXRUN_CACHE_MAX} ${DXRUN_CACHE_MIN:+DXRUN_CACHE_MIN=$DXRUN_CACHE_MIN} \
  ${dxtmp:+DXRUN_TMP=$dxtmp} ${QEMU:+QEMU=$QEMU} ${DXTRAP:+DXTRAP=$DXTRAP} ${DXRUN_QEMU_CPU:+DXRUN_QEMU_CPU=$DXRUN_QEMU_CPU} ${DXRUN_NO_SCOPE:+DXRUN_NO_SCOPE=$DXRUN_NO_SCOPE} \
  DXRUN="$DXRUN" DXROOT="$DXROOT" \
  DYLD_ROOT_PATH="$sr" SIMULATOR_ROOT="$sr" IPHONE_SIMULATOR_ROOT="$sr" \
  SIMULATOR_RUNTIME_VERSION="${SIM_VERSION:-27.0}" SIMULATOR_RUNTIME_BUILD_VERSION="${SIM_BUILD:-24A434}" SIMULATOR_PRODUCT_CLASS="${SIM_PRODUCT_CLASS-D94}" \
  SIMULATOR_DEVICE_NAME="${SIM_DEVICE_NAME:-iPhone 17 Pro}" SIMULATOR_MODEL_IDENTIFIER="${SIM_MODEL-iPhone18,1}" SIMULATOR_UDID="$udid" \
  SIMULATOR_HOST_HOME="$home" SIMULATOR_SHARED_RESOURCES_DIRECTORY="$home" SIMULATOR_LOG_ROOT="$home/Library/Logs" \
  HOME="$home" CFFIXED_USER_HOME="$home" TMPDIR="$home/tmp/" ${dtmode:+OS_ACTIVITY_DT_MODE=$dtmode} \
  ${SIM_EXTRA_ENV:-} \
  sh "$run" "$@" || rc=$?
# the folder goes before the exit; a run that died of a signal is passed on as that signal, as run.sh does
if [ -n "$own" ]; then
  trap - EXIT
  rm -rf "$dxtmp"
  if [ $rc -gt 128 ] && [ $rc -lt 160 ]; then trap - $((rc - 128)) 2>/dev/null; kill -$((rc - 128)) $$; fi
  exit $rc
fi
