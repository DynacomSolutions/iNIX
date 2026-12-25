#!/bin/bash
# 3.INIX-537: `swbuild build` of a to_pif.py output inside sandbox.sh (no network, unprivileged), under the IOWeight=10 memory-capped scope.
#   swbuild_sandboxed.sh PIF_DIR TARGET DERIVED_DATA LOG [RO_DIR ...]
# Swift Build runs one compiler per CPU it sees; on a 128-CPU host that overruns the 8G scope, so it sees INIX_BUILD_CPUS (default 12).
# Env: SWBUILD, DEV (make_developer_dir.py output), HOSTBIN (host Swift bin), INIX_RCODESIGN, INIX_BITCODE_STRIP, INIX_VIRAPTOR_ACTOOL, XCODE_VERSION_PLIST.
# RO_DIR: what the build may read besides the PIF directory (sources, the SDK bundle and what its symlinks point at, the tools).
set -u
pif=$1 target=$2 dd=$3 log=$4; shift 4
H=$(cd "$(dirname "$0")" && pwd)
[ -n "${INIX_KEEP_DD:-}" ] || rm -rf "$dd"  # INIX_KEEP_DD: build_project.py emptied it before the scheme pre-actions (3.INIX-568), which may write into it
mkdir -p "$dd" "$(dirname "$log")"
# 10.INIX-781: INIX_SCRIPT_ENV=caller (only with INIX_SANDBOX_NONE=consumer): Run Script phases see the caller's PATH after Xcode's own folders, as
# xcodebuild passes its environment on; a Tauri app's "Build Rust Code" phase finds cargo and the tauri-cli there (scripts/tauri-apple/bin/xcodebuild).
P="$DEV/usr/bin:$HOSTBIN:/usr/bin"
[ "${INIX_SCRIPT_ENV:-}" = caller ] && [ "${INIX_SANDBOX_NONE:-}" = consumer ] && P="$DEV/usr/bin:$HOSTBIN:$PATH"
systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 \
  "$H/sandbox.sh" "$dd" "$pif" "$@" -- \
  env XCODE_EXTRA_PLATFORM_FOLDERS="$DEV/Platforms" DEVELOPER_DIR="$DEV" PATH="$P" INIX_RCODESIGN="$INIX_RCODESIGN" \
    INIX_BITCODE_STRIP="$INIX_BITCODE_STRIP" INIX_VIRAPTOR_ACTOOL="$INIX_VIRAPTOR_ACTOOL" XCODE_VERSION_PLIST="$XCODE_VERSION_PLIST" \
    timeout 5400 nice -n19 taskset -c 0-$((${INIX_BUILD_CPUS:-12}-1)) "$SWBUILD" build --target "$target" --buildParametersFile "$pif/params.json" --derivedDataPath "$dd" "$pif/pif.json" > "$log" 2>&1
