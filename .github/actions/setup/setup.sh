#!/bin/sh
# 10.INIX-741: the consumer CI entry. Gives a workflow of any DynacomSolutions repo on a runner pool that reaches the registry iNIX's pinned Swift toolchain,
# the Darwin Swift SDK bundle (macOS, iOS, iOS simulator), LLVM clang and ld64.lld, rcodesign and dxrun, without an iNIX checkout. action.yml runs it;
# consumers read docs/consumer-ci.md, not this file.
#   setup.sh install    pull the xcode-inputs bundle of this iNIX ref from the cluster registry, assemble the Swift SDK bundle, write $INIX_HOME/env.sh,
#                       and (in Actions) the same variables to GITHUB_ENV and the tool folders to GITHUB_PATH
#   setup.sh protect    (iNIX main only) give the bundle of this ref a semver-shaped tag, 0.0.0-KEY, which the registry's retention policy keeps:
#                       the KEY tags of ci/inix-*-inputs are pruned to the newest 3, so an older pinned action ref would otherwise lose its bundle
#   setup.sh pack-toolchain  (iNIX CI) push the trimmed toolchain as a zstd artefact (toolchain-cache.sh pack)
#   setup.sh pack-simroot    (iNIX CI) push the simulator runtime without non-English localisations as 4 zstd layers (simroot-cache.sh pack)
#   setup.sh warm       (iNIX main only, after protect) have the CI node's registry replica sync those four artefacts, so no consumer waits on a replica miss
# Inputs (environment): REGISTRY_USER, REGISTRY_PASSWORD (any registry account; reads are open to every account; a runner pod has its owner's account in them already), INIX_COMPONENTS (space or comma list:
# swift, dxrun (10.INIX-760: dxrun, pinned qemu on x86-64, the Darwin root, darwin-run; 10.INIX-761: the iOS simulator runtime, sim-run, sim-xctest;
# 10.INIX-778: sim-launch with machbroker and lshost), rust (10.INIX-782: INIX_LD64_LLD is the patched ld64.lld of scripts/lld-arm64e, else the stock one), tauri (10.INIX-745: implies rust; INIX_TAURI_CLI, default 2.12.4), xcodeproj
# (10.INIX-742, 10.INIX-743: inix-xcodebuild), launchd (10.INIX-751: implies dxrun; a launchctl stand-in that installs and runs launchd jobs, the job's
# Mach-O program under dxrun), cocoapods (10.INIX-794: `pod`, CocoaPods 1.16.2 with its pinned Ruby: scripts/ci/cocoapods-inputs.sh), metal-wine (native x86_64 Apple Metal tools under offline Wine: scripts/metal-wine/standin.py); default swift), INIX_SIM_LOCALES (10.INIX-825: en, the default, or all; simroot-cache.sh), INIX_HOME (default $CI_SCRATCH/inix, else ${TMPDIR:-/tmp}/ci/inix).
# 10.INIX-882: INIX_POD=1 is the mode for an `inix` toolset pod (DynacomSolutions/.cluster agent-runtime/toolsets/README.md, "inix in a pod"). The pod mounts
# the Apple SDKs, LLVM, rcodesign, Swift 6.4.1, the Darwin root, the simulator runtime and the patched qemu under /opt/inix and names them in INIX_CLANG,
# INIX_LLVM_BIN, INIX_SWIFT_BIN, INIX_SDK_*, INIX_RCODESIGN, DXROOT, SIMROOT, SIMROOT_HOME and QEMU (INIX_MACHBROKER on native ARM64). INIX_POD=1 skips the
# xcode-inputs bundle, the Darwin root, the simulator runtime or qemu (several GB). It fetches the pinned OpenAppleMacrosServer (about 20 MB), pulls the
# registry artefacts of the xcodeproj component (swbuild, viraptor actool, the SwiftPM driver, swbuild-inputs) and builds dxrun, xcodeproj-sdks
# and xcconfig from the checkout. Components: swift, dxrun, xcodeproj, launchd (rust and tauri are refused). `setup.sh pod-check` prints the pod's roots (selftest).
# Nothing here is hashed by xcode-inputs.sh key(), so changing this file never rebuilds the bundle.
set -eu
HERE=$(dirname "$(realpath "$0")"); REPO=$(dirname "$(dirname "$(dirname "$HERE")")")
INIX_HOME=${INIX_HOME:-${CI_SCRATCH:-${TMPDIR:-/tmp}/ci}/inix}  # not /var/tmp: a host build fills the root disk
export INIX_HOME  # the recipes that run as child scripts keep their caches in it
# As in darwinuser/run.sh, DXTRAP explicitly requests the QEMU plugin.
native_dxrun=
case "$(uname -s)/$(uname -m)" in
  Linux/aarch64|Linux/arm64) [ -n "${DXTRAP:-}" ] || native_dxrun=1 ;;
esac
KEY=$(sh "$REPO/scripts/ci/xcode-inputs.sh" key)
# common.sh's oras() keeps oras in $ROOT/bin and logs in to $REG; NAME is the artefact xcode-inputs.sh pushes
ROOT=$INIX_HOME/xcode-inputs; NAME=inix-xcode-inputs
. "$REPO/scripts/ci/common.sh"
. "$REPO/scripts/xcodeproj-ingest/developer_root.sh"
KEEP=0.0.0-$KEY

# 10.INIX-848: the roots the dxrun component unpacks. simulator: false (INIX_SIMULATOR) leaves out the iOS simulator runtime (8 GB on a node that has
# not unpacked it yet) and sim-run, sim-xctest and sim-launch, for jobs that only use darwin-run; default true. `setup.sh roots` prints them (selftest).
roots() {
  case ${INIX_SIMULATOR:-true} in true) echo "dxroot simroot" ;; false) echo dxroot ;; *) echo "inix setup: simulator must be true or false, not '$INIX_SIMULATOR'" >&2; return 2 ;; esac
}

# the requested components, checked
components() {
  comps_in=$(echo "${INIX_COMPONENTS:-swift}" | tr ',' ' ')
  for c in $comps_in; do case $c in swift|dxrun|rust|tauri|xcodeproj|launchd|cocoapods|metal-wine) ;; *) echo "inix setup: unknown component '$c' (known: swift, dxrun, rust, tauri, xcodeproj, launchd, cocoapods, metal-wine)" >&2; return 2 ;; esac; done
  echo "$comps_in"
}

dxrun_key() {
  {
    echo "$KEY"
    cat "$REPO/scripts/darwinuser/build.sh" "$REPO/scripts/darwinuser/simfb/cadence.h" \
      "$REPO"/scripts/darwinuser/dxrun/start.S "$REPO"/scripts/darwinuser/dxrun/*.c "$REPO"/scripts/darwinuser/dxrun/*.h
  } | sha256sum | cut -c1-32
}

# 14.806: node-shared dxrun patched-segment cache when the node cache is writable, else under INIX_HOME.
dxrun_cache_dir() {
  c=${INIX_NODE_CACHE:-$INIX_HOME/cache}/inix-dxrun-cache
  if mkdir -p "$c" 2>/dev/null && [ -w "$c" ]; then
    echo "$c"
  else
    c=$INIX_HOME/dxrun-cache
    mkdir -p "$c"
    echo "$c"
  fi
}

# 10.INIX-882: INIX_POD=1: check what the pod holds and print PODX (the Xcode tree: sdks, toolchain, meta). Components in COMPS (a space list).
pod_check() {
  case " $1 " in *" rust "* | *" tauri "*) echo "inix setup: INIX_POD=1 supports the components swift, dxrun, xcodeproj and launchd, not rust or tauri" >&2; return 2 ;; esac
  need="INIX_CLANG INIX_LLVM_BIN INIX_SWIFT_BIN INIX_SDK_MACOSX INIX_SDK_IPHONEOS INIX_SDK_IPHONESIMULATOR INIX_RCODESIGN"
  case " $1 " in *" dxrun "* | *" launchd "*)
    need="$need DXROOT"
    if [ -n "$native_dxrun" ]; then need="$need INIX_MACHBROKER"; else need="$need QEMU"; fi
    [ "$(roots)" = dxroot ] || need="$need SIMROOT SIMROOT_HOME" ;; esac
  for v in $need; do
    eval "val=\${$v:-}"
    [ -n "$val" ] || { echo "inix setup: INIX_POD=1 needs $v from the inix toolset pod (DynacomSolutions/.cluster agent-runtime/toolsets/README.md, \"inix in a pod\"); it is not set" >&2; return 2; }
  done
  PX=${INIX_SDK_MACOSX%/MacOSX.platform/Developer/SDKs/MacOSX.sdk}
  [ "$PX" != "$INIX_SDK_MACOSX" ] && [ "$INIX_SDK_IPHONEOS" = "$PX/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk" ] \
    && [ "$INIX_SDK_IPHONESIMULATOR" = "$PX/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" ] \
    || { echo "inix setup: INIX_POD=1: INIX_SDK_MACOSX, INIX_SDK_IPHONEOS and INIX_SDK_IPHONESIMULATOR must be <sdks>/<Platform>.platform/Developer/SDKs/<Platform>.sdk of one <sdks> folder" >&2; return 2; }
  XR=$(dirname "$PX")
  for p in "$INIX_SDK_MACOSX" "$INIX_SDK_IPHONEOS" "$INIX_SDK_IPHONESIMULATOR" "$XR/toolchain/usr/lib/swift" "$XR/toolchain/usr/lib/swift_static" "$XR/meta/version.plist" \
      "$INIX_LLVM_BIN/clang" "$INIX_LLVM_BIN/ld64.lld" "$INIX_LLVM_BIN/llvm-libtool-darwin" "$INIX_LLVM_BIN/dsymutil" "$INIX_LLVM_BIN/llvm-bitcode-strip" \
      "$INIX_SWIFT_BIN/swift" "$INIX_RCODESIGN"; do
    [ -e "$p" ] || { echo "inix setup: INIX_POD=1: $p is missing in the pod (toolset inix)" >&2; return 2; }
  done
  case " $1 " in *" dxrun "* | *" launchd "*)
    if [ -n "$native_dxrun" ]; then
      set -- "$DXROOT/.inix-dxroot" "$INIX_MACHBROKER"
    else
      set -- "$DXROOT/.inix-dxroot" "$QEMU" "$(dirname "$QEMU")/machbroker" "$(dirname "$(dirname "$QEMU")")/lib/dxtrap.so"
    fi
    for p do
      [ -e "$p" ] || { echo "inix setup: INIX_POD=1: $p is missing in the pod (toolset inix)" >&2; return 2; }
    done
    if [ "$(roots)" != dxroot ]; then
      for p in "$SIMROOT_HOME/.inix-simroot" "$SIMROOT/System" "$SIMROOT_HOME/Developer"; do
        [ -e "$p" ] || { echo "inix setup: INIX_POD=1: $p is missing in the pod (toolset inix)" >&2; return 2; }
      done
    fi ;;
  esac
  echo "$XR"
}

# Local-root mode (mo-x6oi6q) accepts env.sh, a standalone Darwin root or the SDK tree from inix pull.
local_root_valid() {
  d=$1
  [ -n "$d" ] && [ -d "$d" ] || return 1
  [ -f "$d/env.sh" ] && return 0
  [ -d "$d/dxroot" ] && return 0
  [ -d "$d/xcode-inputs/sdks/MacOSX.platform/Developer/SDKs/MacOSX.sdk" ] && return 0
  [ -d "$d/xcode-inputs/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk" ] && return 0
  [ -d "$d/xcode-inputs/sdks/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" ] && return 0
  return 1
}

# Resolve a local Apple root when INIX_ROOT is set or when no registry credentials are configured and $HOME/.inix is populated.
find_local_root() {
  if [ -n "${INIX_ROOT:-}" ]; then
    if local_root_valid "$INIX_ROOT"; then (cd "$INIX_ROOT" && pwd -P); return 0; fi
    echo "inix setup: INIX_ROOT='$INIX_ROOT' is not a valid local Apple root (expected env.sh, dxroot or xcode-inputs/sdks)" >&2
    return 2
  fi
  if [ -z "${REGISTRY_USER:-}" ] && [ -n "${HOME:-}" ] && local_root_valid "$HOME/.inix"; then
    (cd "$HOME/.inix" && pwd -P)
    return 0
  fi
  return 1
}

# mo-v3vqcw: a local root serves the components whose tools it, or the environment, holds. Every other one is refused, so a green setup never lacks a command.
local_components() {  # COMPONENTS: checks $envf, installs the commands
  have() { hv=$(sed -n "s/^$1=//p" "$envf"); [ -n "$hv" ] && [ -e "$hv" ]; }
  for c in $1; do
    case $c in
    swift)
      have INIX_SDK_MACOSX || have INIX_SDK_IPHONEOS || have INIX_SDK_IPHONESIMULATOR || { echo "inix setup: component swift: the local root has no SDK (run: inix pull --components sdks ...)" >&2; return 2; }
      have INIX_SWIFT_BIN || command -v swift >/dev/null 2>&1 || { echo "inix setup: component swift: a local root holds no Swift toolchain; set INIX_SWIFT_BIN, put swift on PATH, or use the iNIX image" >&2; return 2; } ;;
    dxrun)
      have DXROOT || { echo "inix setup: component dxrun: the local root has no Darwin root (run: inix pull --components dxroot ...)" >&2; return 2; }
      if ! have DXRUN; then
        if [ -n "$hv" ]; then
          echo "inix setup: component dxrun: DXRUN=$hv does not exist" >&2
          return 2
        elif have INIX_DXRUN; then
          echo "DXRUN=$hv" >> "$envf"
        elif [ -n "$native_dxrun" ] && [ -z "$hv" ]; then
          CC=${INIX_CLANG:-${CC:-clang}} sh "$REPO/scripts/darwinuser/build.sh" "$INIX_HOME/bin/dxrun" >&2 || return 2
          echo "DXRUN=$INIX_HOME/bin/dxrun" >> "$envf"
        else
          echo "inix setup: component dxrun: set DXRUN to a binary built with scripts/darwinuser/build.sh" >&2
          return 2
        fi
      fi
      if [ -z "$native_dxrun" ]; then
        have QEMU || { echo "inix setup: component dxrun: set QEMU to qemu-aarch64" >&2; return 2; }
        if [ -n "${DXTRAP:-}" ]; then
          [ -f "$DXTRAP" ] || { echo "inix setup: component dxrun: DXTRAP=$DXTRAP is not a file" >&2; return 2; }
          echo "DXTRAP=$DXTRAP" >> "$envf"
        elif ! have INIX_DXTRAP; then
          echo "inix setup: component dxrun: set INIX_DXTRAP to the dxtrap.so plugin" >&2
          return 2
        fi
      fi
      cp "$REPO/scripts/darwinuser/run.sh" "$INIX_HOME/bin/darwin-run"; chmod +x "$INIX_HOME/bin/darwin-run"
      echo "INIX_DARWIN_RUN=$INIX_HOME/bin/darwin-run" >> "$envf"
      if [ "$(roots)" != dxroot ]; then
        have SIMROOT || { echo "inix setup: component dxrun: the local root has no simulator runtime (run: inix pull --components simroot ..., or set simulator: false)" >&2; return 2; }
        simroot=$hv
        cp "$REPO/scripts/darwinuser/simrun.sh" "$INIX_HOME/bin/sim-run"; cp "$REPO/scripts/darwinuser/simxctest.sh" "$INIX_HOME/bin/sim-xctest"; chmod +x "$INIX_HOME/bin/sim-run" "$INIX_HOME/bin/sim-xctest"
        [ -z "$simroot" ] || echo "INIX_SIM_RUN=$INIX_HOME/bin/sim-run" >> "$envf"
        [ -z "$simroot" ] || echo "INIX_SIM_XCTEST=$INIX_HOME/bin/sim-xctest" >> "$envf"
        echo "inix setup: sim-launch needs the registry artefacts and is not installed from a local root" >&2
      fi ;;
    *) echo "inix setup: component '$c' is not available from a local root (available: swift, dxrun); it needs a registry account (docs/consumer-ci.md)" >&2; return 2 ;;
    esac
  done
}

# Emit KEY=VALUE lines from a local Apple root without touching any private registry.
install_local_root() {
  lr=$(cd "$1" && pwd -P); lcomps=$2
  t0=$(date +%s)
  mkdir -p "$INIX_HOME/bin"
  INIX_HOME=$(cd "$INIX_HOME" && pwd -P)
  envf=$INIX_HOME/env
  : > "$envf"
  {
    printf 'INIX_HOME=%s\n' "$INIX_HOME"
    printf 'INIX_ROOT=%s\n' "$lr"
    printf 'INIX_LOCAL_ROOT=%s\n' "$lr"
  } >> "$envf"
  if [ -f "$lr/env.sh" ]; then
    # Parse `export KEY='VALUE'` or `export KEY=VALUE` lines from <root>/env.sh into KEY=VALUE.
    (
      set -a
      . "$lr/env.sh" >/dev/null
      for v in INIX_SDK_MACOSX INIX_SDK_IPHONEOS INIX_SDK_IPHONESIMULATOR INIX_SWIFT_BIN INIX_LLVM_BIN INIX_CLANG INIX_LD64_LLD INIX_RCODESIGN INIX_CLANG_RT_DARWIN \
               DXROOT SIMROOT SIMROOT_HOME INIX_SIM_DEVELOPER INIX_METAL_ROOT QEMU INIX_DXRUN DXRUN INIX_DXTRAP INIX_MACHBROKER; do
        eval "val=\${$v:-}"
        if [ -n "$val" ]; then printf '%s=%s\n' "$v" "$val"; fi
      done
    ) >> "$envf"
  else
    # Discover standard `inix pull` layout under <root> when env.sh is absent.
    for v in INIX_SWIFT_BIN INIX_LLVM_BIN INIX_CLANG INIX_LD64_LLD INIX_RCODESIGN QEMU INIX_DXRUN DXRUN INIX_DXTRAP INIX_MACHBROKER; do
      eval "val=\${$v:-}"
      if [ -n "$val" ]; then printf '%s=%s\n' "$v" "$val" >> "$envf"; fi
    done
    for s in "INIX_SDK_MACOSX MacOSX" "INIX_SDK_IPHONEOS iPhoneOS" "INIX_SDK_IPHONESIMULATOR iPhoneSimulator"; do
      set -- $s
      p="$lr/xcode-inputs/sdks/$2.platform/Developer/SDKs/$2.sdk"
      if [ -d "$p" ]; then printf '%s=%s\n' "$1" "$p" >> "$envf"; fi
    done
    if [ -d "$lr/dxroot" ]; then printf 'DXROOT=%s\n' "$lr/dxroot" >> "$envf"; fi
    if [ -d "$lr/simroot" ]; then
      printf 'SIMROOT_HOME=%s\n' "$lr/simroot" >> "$envf"
      if [ -d "$lr/simroot/Runtime.simruntime/Contents/Resources/RuntimeRoot" ]; then printf 'SIMROOT=%s\n' "$lr/simroot/Runtime.simruntime/Contents/Resources/RuntimeRoot" >> "$envf"; fi
      if [ -d "$lr/simroot/Developer" ]; then printf 'INIX_SIM_DEVELOPER=%s\n' "$lr/simroot/Developer" >> "$envf"; fi
    fi
    if [ -d "$lr/metal" ]; then printf 'INIX_METAL_ROOT=%s\n' "$lr/metal" >> "$envf"; fi
  fi
  local_components "$lcomps" || exit 2
  # Deduplicate keeping the last assignment per key.
  awk -F= '{ k=$1; order[k]=NR; val[k]=$0 } END { for (k in val) printf "%09d %s\n", order[k], val[k] }' "$envf" | sort | sed 's/^[0-9]* //' > "$envf.tmp"
  mv "$envf.tmp" "$envf"
  sed -e "s/'/'\\\\''/g" -e "s/^\\([A-Z0-9_]*\\)=\\(.*\\)\$/export \\1='\\2'/" "$envf" > "$INIX_HOME/env.sh"
  add_paths=""
  for d in "$lr/bin" "$INIX_HOME/bin"; do
    if [ -d "$d" ]; then add_paths="${add_paths:+$add_paths:}$d"; fi
  done
  if [ -n "$add_paths" ]; then
    escaped_paths=$(printf '%s' "$add_paths" | sed "s/'/'\\\\''/g")
    printf "export PATH='%s':\"\$PATH\"\n" "$escaped_paths" >> "$INIX_HOME/env.sh"
  fi
  if [ -n "${GITHUB_ENV:-}" ]; then
    cat "$envf" >> "$GITHUB_ENV"
  fi
  if [ -n "${GITHUB_PATH:-}" ]; then
    for d in "$INIX_HOME/bin" "$lr/bin"; do
      if [ -d "$d" ]; then printf '%s\n' "$d" >> "$GITHUB_PATH"; fi
    done
  fi
  tt=$(( $(date +%s) - t0 ))
  echo "inix setup: local root $lr (${tt}s, no registry pull)" >&2
  if [ -n "${GITHUB_OUTPUT:-}" ]; then
    echo "home=$INIX_HOME" >> "$GITHUB_OUTPUT"
    echo "key=$KEY" >> "$GITHUB_OUTPUT"
    echo "seconds=$tt" >> "$GITHUB_OUTPUT"
  fi
  cat "$envf"
}

case "${1:-}" in
roots) roots ;;
dxrun-key) dxrun_key ;;
dxrun-cache-dir) dxrun_cache_dir ;;
pod-check) pod_check "$(echo "${INIX_COMPONENTS:-swift}" | tr ',' ' ')" ;;
local-root) find_local_root ;;
install)
  # Local-root mode (mo-x6oi6q): when INIX_ROOT is set, or when no registry account is configured and $HOME/.inix is populated,
  # export from the local Apple root without requiring REGISTRY_USER or pulling from any private registry.
  if [ -z "${INIX_POD:-}" ] || [ "${INIX_POD:-}" = 0 ]; then
    lr_rc=0
    lr=$(find_local_root) || lr_rc=$?
    if [ "$lr_rc" -eq 2 ]; then exit 2; fi
    if [ "$lr_rc" -eq 0 ] && [ -n "$lr" ]; then
      lcomps=$(components) || exit 2
      install_local_root "$lr" "$lcomps"
      exit 0
    fi
  fi
  comps=$(components) || exit 2
  sims=$(roots) || exit 2
  # 10.INIX-751: launchd runs its jobs' Mach-O programs with dxrun
  case " $comps " in *" launchd "*) case " $comps " in *" dxrun "*) ;; *) comps="$comps dxrun" ;; esac ;; esac
  # 10.INIX-745: tauri builds with the rust component's Cargo linker and C compiler
  case " $comps " in *" tauri "*) case " $comps " in *" rust "*) ;; *) comps="$comps rust" ;; esac ;; esac
  # 10.INIX-882: INIX_POD=1 reuses the inix toolset pod's mounts (see the header); XR is its Xcode tree
  pod=; XR=
  case ${INIX_POD:-} in
  "" | 0) ;;
  1) pod=1; XR=$(pod_check "$comps") || exit 2 ;;
  *) echo "inix setup: INIX_POD must be 1 or empty, not '$INIX_POD'" >&2; exit 2 ;;
  esac
  # the registry holds the xcodeproj and metal-wine components' artefacts in pod mode
  podreg=1; [ -z "$pod" ] || case " $comps " in *" xcodeproj "* | *" metal-wine "*) ;; *) podreg= ;; esac
  [ -z "$podreg" ] || [ -n "${REGISTRY_USER:-}" ] || { echo "inix setup: no registry account: the runner pod has no REGISTRY_USER, and registry-user is empty; pass secrets.INIX_REGISTRY_USER and secrets.INIX_REGISTRY_PASSWORD (docs/consumer-ci.md)" >&2; exit 2; }
  mkdir -p "$INIX_HOME/bin"; t0=$(date +%s)
  # reads go through the pull-through replica on the CI node, with the primary as fallback (13.INIX-689)
  # 10.INIX-882: in a pod only the xcodeproj component's recipes use the registry, and each installs its own oras shim
  [ -n "$pod" ] || [ -x "$ROOT/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$ROOT" >&2
  # 10.INIX-882: in a pod, INIX_CI_REGISTRY_READ can point to the cluster replica host when configured
  [ -z "$pod" ] || [ -z "${INIX_CI_REGISTRY_READ:-}" ] || export INIX_CI_REGISTRY_READ
  # 10.INIX-785: the dxrun component's Darwin root and simulator runtime unpack into the node cache in parallel with the toolchain (on a cold node each is
  # a stream of several GB; on a warm one a second). Their paths and seconds land in INIX_HOME/.pull-*.
  # a node cache folder NAME (under INIX_NODE_CACHE; else under INIX_HOME)
  # INIX_NODE_CACHE names a folder that the jobs of a node share; without it the folder is private to the job (mo-v3vqcw, common-transport.sh says why)
  ncache() { c=${INIX_NODE_CACHE:-$INIX_HOME/cache}/$1; { mkdir -p "$c" 2>/dev/null && [ -w "$c" ]; } || { c=$INIX_HOME/cache/$1; mkdir -p "$c"; }; echo "$c"; }
  # 10.INIX-800: nfill NAME KEY CMD...: CMD fills "$NF" once per node and key (flock), in the node cache NAME; prints the folder. The 2 newest other keys
  # are kept, and none unused for 3 days. Jobs copy what they need out of it (these trees are written to at run time, so they are not shared in place).
  nfill() {
    nc=$(ncache "$1"); nd=$nc/$2; shift 2
    if [ ! -f "$nd/.ready" ]; then
      ( exec 9>"$nc/.lock"; flock -w 900 9 || exit 1
        if [ ! -f "$nd/.ready" ]; then
          rm -rf "$nd.tmp"; mkdir -p "$nd.tmp"; export NF=$nd.tmp; "$@" >&2 || exit 1; : > "$nd.tmp/.ready"; mv "$nd.tmp" "$nd"
          for o in $(ls -dt "$nc"/*/.ready 2>/dev/null | sed 's#/\.ready$##' | grep -v "^$nd\$" | tail -n +3; find "$nc" -mindepth 2 -maxdepth 2 -name .ready -mtime +3 | sed 's#/\.ready$##' | grep -v "^$nd\$"); do
            chmod -R u+w "$o" 2>/dev/null || true; rm -rf "$o"
          done
        fi ) || return 1
    fi
    touch "$nd/.ready"; echo "$nd"
  }
  pids=
  # 10.INIX-800: the xcodeproj tools (toolchains.lock: relocatable Swift Build, viraptor actool) and the numpy wheel, and the Rust toolchain of the tauri
  # component (scripts/cargo-apple/ci.py rust: Rust 1.99.0 with the three Apple targets, when PATH has no cargo 1.99.0), fetched into node caches in
  # parallel with the big pulls; the component steps below copy them in (seconds) instead of fetching them one after another (about 70 s cold, every job)
  case " $comps " in *" xcodeproj "*)
    xtfill() { export INIX_TOOLCHAINS_ROOT=$NF; sh "$REPO/scripts/ci/oras-replica-install.sh" "$NF" && sh "$REPO/scripts/ci/toolchains-inputs.sh" pull swift-build-relocatable viraptor-actool; }
    (nfill inix-xctools "$(sh "$REPO/scripts/ci/toolchains-inputs.sh" key)" xtfill > "$INIX_HOME/.fill-xctools") &
    pids="$pids $!"
    # The Swift Build overlays have their own cache keys. Restore them while the toolchain and roots pull.
    drvfill() { sh "$REPO/scripts/ci/oras-replica-install.sh" "$NF/r" && INIX_SWIFTPM_DRIVER_ROOT=$NF/r sh "$REPO/scripts/ci/swiftpm-driver-inputs.sh" pull "$NF/drv" && rm -rf "$NF/r"; }
    (nfill inix-swiftpm-driver "$(sh "$REPO/scripts/ci/swiftpm-driver-inputs.sh" key)" drvfill > "$INIX_HOME/.fill-swiftpm-driver") &
    pids="$pids $!"
    swbfill() { sh "$REPO/scripts/ci/oras-replica-install.sh" "$NF/r" && INIX_SWBUILD_ROOT=$NF/r sh "$REPO/scripts/ci/swbuild-inputs.sh" pull "$NF/swb" && rm -rf "$NF/r"; }
    (nfill inix-swbuild "$(sh "$REPO/scripts/ci/swbuild-inputs.sh" key)" swbfill > "$INIX_HOME/.fill-swbuild") &
    pids="$pids $!" ;;
  esac
  case " $comps " in *" metal-wine "*)
    mwfill() { export INIX_TOOLCHAINS_ROOT=$NF; sh "$REPO/scripts/ci/oras-replica-install.sh" "$NF" && sh "$REPO/scripts/ci/toolchains-inputs.sh" pull wine-11.19-amd64 metal-wine-cache; }
    (nfill inix-metal-wine "$(sh "$REPO/scripts/ci/toolchains-inputs.sh" key)" mwfill > "$INIX_HOME/.fill-metal-wine") &
    pids="$pids $!" ;;
  esac
  case " $comps " in *" tauri "*)
    # 10.INIX-822: from the registry (scripts/ci/rust-inputs.sh, in-cluster) first; rustup's internet download only on a miss
    rsfill() { RI=$INIX_HOME/rust-inputs; [ -x "$RI/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$RI" >&2
      INIX_RUST_ROOT=$RI sh "$REPO/scripts/ci/rust-inputs.sh" pull "$NF" && return 0
      echo "inix setup: no Rust artefact in the registry; installing Rust with rustup" >&2; rm -rf "$NF/rust"
      python3 -I -c 'import importlib.util, os, sys; s = importlib.util.spec_from_file_location("c", sys.argv[1]); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); m.rust(sys.argv[2])' "$REPO/scripts/cargo-apple/ci.py" "$NF"; }
    (nfill inix-rust "$(sha256sum "$REPO/scripts/cargo-apple/ci.py" | cut -c1-32)" rsfill > "$INIX_HOME/.fill-rust") &
    pids="$pids $!" ;;
  esac
  case " $comps " in *" rust "*)
    # 10.INIX-782: the patched ld64.lld (scripts/ci/ld64-inputs.sh) for INIX_LD64_LLD. A registry miss empties .fill-ld64 and exits 0, so it never fails the wait below.
    ldfill() { LI=$INIX_HOME/ld64-inputs; [ -x "$LI/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$LI" >&2; INIX_LD64_ROOT=$LI sh "$REPO/scripts/ci/ld64-inputs.sh" pull "$NF"; }
    (nfill inix-ld64 "$(sh "$REPO/scripts/ci/ld64-inputs.sh" key)" ldfill > "$INIX_HOME/.fill-ld64" || : > "$INIX_HOME/.fill-ld64") &
    pids="$pids $!" ;;
  esac
  case " $comps " in *" dxrun "*)
    if [ -n "$pod" ]; then
      # 10.INIX-882: the pod mounts the patched qemu, the Darwin root and the simulator runtime read-only; nothing is pulled
      [ -n "$native_dxrun" ] || QC=$(dirname "$(dirname "$QEMU")")
    else
    export INIX_DXROOT_ROOT=$INIX_HOME/dxroot-inputs INIX_SIMROOT_ROOT=$INIX_HOME/simroot-inputs
    for r in "$INIX_DXROOT_ROOT" "$INIX_SIMROOT_ROOT"; do [ -x "$r/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$r" >&2; done
    rm -f "$INIX_HOME"/.pull-*
    # the qemu artefact too (small, but its registry login and pull took 20 s of a warm job): once per node and key, INIX_HOME/dxqemu links to it
    if [ -z "$native_dxrun" ]; then
      export INIX_DXQEMU_ROOT=$INIX_HOME/dxqemu-inputs
      [ -x "$INIX_DXQEMU_ROOT/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$INIX_DXQEMU_ROOT" >&2
      QC=$(ncache inix-dxqemu)/$(sh "$REPO/scripts/ci/dxqemu-inputs.sh" key)
      (exec 9>"$QC.lock"; flock -w 900 9; sh "$REPO/scripts/ci/dxqemu-inputs.sh" pull "$QC" >&2) &
      pids="$pids $!"
    fi
    for a in $sims; do
      # 10.INIX-848: scripts/ci/root-unpack.sh, the inputs scripts' pull with progress, stall retry and resume (same node cache)
      # 10.INIX-825: the simulator runtime through simroot-cache.sh: without non-English localisations unless INIX_SIM_LOCALES=all (root-unpack.sh simroot-trim)
      if [ "$a" = simroot ]; then pa="env ROOT=$INIX_SIMROOT_ROOT sh $HERE/simroot-cache.sh pull"; else pa="sh $REPO/scripts/ci/root-unpack.sh $a"; fi
      (s=$(date +%s); $pa > "$INIX_HOME/.pull-$a.part"; mv "$INIX_HOME/.pull-$a.part" "$INIX_HOME/.pull-$a"; echo $(( $(date +%s) - s )) > "$INIX_HOME/.pull-$a.s") &
      pids="$pids $!"
    done
    fi ;;
  esac
  # the xcode-inputs bundle, unpacked once per node (toolchain-cache.sh); INIX_HOME/xcode-inputs/downloads links to it
  s=$(date +%s)
  DL=$ROOT/downloads
  if [ -n "$pod" ]; then
    # 10.INIX-882: INIX_HOME/xcode-inputs/downloads is a folder of links to the pod's mounts, in the layout of the bundle (so darwin_bundle.py and the steps
    # below read it as before), and the pinned OpenAppleMacrosServer, the one file of the bundle that is a public download (xcode-inputs.sh pins it).
    dr_link_downloads "$DL" "$XR" "$(dirname "$INIX_SWIFT_BIN")" "$INIX_LLVM_BIN" "$INIX_RCODESIGN"
    oam() { sed -n "s/^$1=//p" "$REPO/scripts/ci/xcode-inputs.sh"; }
    get "$(oam OAM_URL)" "$(oam OAM_SHA)" "$DL/openapplemacros/OpenAppleMacrosServer" >&2; chmod +x "$DL/openapplemacros/OpenAppleMacrosServer"
    ttc=$(( $(date +%s) - s ))
  else
  TC=$(export ROOT REG NAME KEY KEEP; sh "$HERE/toolchain-cache.sh" pull) || { kill $pids 2>/dev/null; exit 1; }
  ttc=$(( $(date +%s) - s ))
  [ "$(readlink "$DL" 2>/dev/null)" = "$TC/downloads" ] || { rm -rf "$DL"; ln -s "$TC/downloads" "$DL"; }
  fi
  for p in $pids; do wait "$p" || { echo "inix setup: a parallel pull (Darwin root, simulator runtime, qemu, xcodeproj tools, metal-wine, Rust) failed" >&2; exit 1; }; done
  X=$DL/xcode-27-cirrus/sdks; SW=$DL/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin; LL=$DL/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin
  [ -z "$pod" ] || { X=$XR/sdks; SW=$INIX_SWIFT_BIN; LL=$INIX_LLVM_BIN; }   # 10.INIX-882: the pod's own paths, not links to them
  # 10.INIX-782: the rust and tauri components link with the patched ld64.lld when the registry has it, else with the stock one
  LD=$LL/ld64.lld
  case " $comps " in *" rust "*)
    lf=$(cat "$INIX_HOME/.fill-ld64" 2>/dev/null || :)
    if [ -n "$lf" ] && [ -x "$lf/ld64.lld" ]; then
      mkdir -p "$INIX_HOME/ld64"; cmp -s "$lf/ld64.lld" "$INIX_HOME/ld64/ld64.lld" || { cp "$lf/ld64.lld" "$INIX_HOME/ld64/ld64.lld.new"; chmod +x "$INIX_HOME/ld64/ld64.lld.new"; mv -f "$INIX_HOME/ld64/ld64.lld.new" "$INIX_HOME/ld64/ld64.lld"; }
      LD=$INIX_HOME/ld64/ld64.lld
    else echo "inix setup: no patched ld64.lld in the registry; the rust component links with the stock LLVM ld64.lld (10.INIX-782)" >&2; fi ;;
  esac
  # the Darwin Swift SDK bundle, as xcode-inputs.sh pull assembles it, but under INIX_HOME; ~/.swiftpm/swift-sdks/darwin.artifactbundle links to it
  # (SwiftPM's default search folder), unless a bundle of that name is already there
  B=$INIX_HOME/swift-sdks/darwin.artifactbundle
  dr_sdk_bundle "$DL" "$B" "$LL"
  H=${HOME:-/root}/.swiftpm/swift-sdks
  if [ ! -e "$H/darwin.artifactbundle" ]; then mkdir -p "$H"; ln -s "$B" "$H/darwin.artifactbundle"
  elif [ "$(realpath "$H/darwin.artifactbundle")" != "$(realpath "$B")" ]; then echo "inix setup: $H/darwin.artifactbundle is another bundle; pass --swift-sdks-path $INIX_HOME/swift-sdks" >&2; fi
  {
    echo "INIX_HOME=$INIX_HOME"
    echo "INIX_KEY=$KEY"
    echo "INIX_SWIFT_BIN=$SW"
    echo "INIX_SWIFT_SDK=darwin"
    echo "INIX_SWIFT_SDKS_PATH=$INIX_HOME/swift-sdks"
    echo "INIX_LLVM_BIN=$LL"
    echo "INIX_CLANG=$LL/clang"
    echo "INIX_LD64_LLD=$LD"
    echo "INIX_SDK_MACOSX=$X/MacOSX.platform/Developer/SDKs/MacOSX.sdk"
    echo "INIX_SDK_IPHONEOS=$X/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk"
    echo "INIX_SDK_IPHONESIMULATOR=$X/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk"
    echo "INIX_RCODESIGN=$DL/rcodesign-0.29.0/rcodesign"
    # 10.INIX-781: Xcode's clang runtimes (libclang_rt.ios.a, ...), from the bundle's Xcode toolchain subset; swift-rs links -lclang_rt.<os>
    for c in "$DL"/xcode-27-cirrus/toolchain/usr/lib/clang/*/lib/darwin; do [ -f "$c/libclang_rt.ios.a" ] && { echo "INIX_CLANG_RT_DARWIN=$c"; break; }; done
  } > "$INIX_HOME/env"
  for s in MacOSX iPhoneOS iPhoneSimulator; do [ -d "$X/$s.platform/Developer/SDKs/$s.sdk" ] || { echo "inix setup: $s.sdk missing in the bundle" >&2; exit 1; }; done
  case " $comps " in *" dxrun "*)
    # dxrun is a static freestanding aarch64 ELF. On x86-64 it runs under qemu-aarch64.
    # built once per node and source hash (10.INIX-785: 4 s a job otherwise)
    DC=$(ncache inix-dxrun)/$(dxrun_key)
    if [ ! -x "$DC/dxrun" ]; then mkdir -p "$DC"; CC=$LL/clang sh "$REPO/scripts/darwinuser/build.sh" "$DC/dxrun.$$" >&2; mv -f "$DC/dxrun.$$" "$DC/dxrun"; fi
    cp "$DC/dxrun" "$INIX_HOME/bin/dxrun"
    # 10.INIX-760: the pinned qemu-aarch64 with the iNIX patches and the dxtrap plugin (scripts/ci/dxqemu-inputs.sh). The consumer Darwin root
    # (scripts/ci/dxroot-inputs.sh) and, 10.INIX-761, the iOS 27.0 simulator runtime with the iPhoneSimulator test frameworks (scripts/ci/simroot-inputs.sh)
    # were pulled above, in parallel with the toolchain, into the node cache and shared read-only. darwin-run is scripts/darwinuser/run.sh:
    # `darwin-run SECONDS PROGRAM [ARGS...]` runs a Darwin program under qemu + dxrun with that root, bounded by timeout. sim-run is
    # scripts/darwinuser/simrun.sh (`sim-run SECONDS SIM_PROGRAM [ARGS...]`, as `simctl spawn` starts it); sim-xctest runs an .xctest bundle in it.
    engine="native Linux arm64"
    if [ -z "$native_dxrun" ]; then
      [ "$(readlink "$INIX_HOME/dxqemu" 2>/dev/null)" = "$QC" ] || { rm -rf "$INIX_HOME/dxqemu"; ln -s "$QC" "$INIX_HOME/dxqemu"; }
      INIX_MACHBROKER=$INIX_HOME/dxqemu/bin/machbroker
      engine="QEMU $("$INIX_HOME/dxqemu/bin/qemu-aarch64" --version | head -n 1)"
    fi
    if [ -n "$pod" ]; then dxroot=$DXROOT; simroot=; [ "$sims" = dxroot ] || simroot=$SIMROOT_HOME   # 10.INIX-882: the pod's mounts
    else dxroot=$(cat "$INIX_HOME/.pull-dxroot"); simroot=; [ "$sims" = dxroot ] || simroot=$(cat "$INIX_HOME/.pull-simroot"); fi
    # 14.INIX-809: SIMROOT is the real path of the runtime, .../Runtime.simruntime/Contents/Resources/RuntimeRoot (scripts/ci/simroot-layout.sh; a no-op
    # after root-unpack.sh, which has moved it already). dyld_sim loads the accessibility bundles only from a path that holds simruntime/Contents/Resources/RuntimeRoot;
    # DYLD_ROOT_PATH and SIMULATOR_ROOT, set from SIMROOT by sim-run and sim-launch, must name that real path, not the compatibility symlink $simroot/RuntimeRoot
    SR=; [ -z "$simroot" ] || if [ -n "$pod" ]; then SR=$SIMROOT; else SR=$(sh "$REPO/scripts/ci/simroot-layout.sh" "$simroot"); fi
    cp "$REPO/scripts/darwinuser/run.sh" "$INIX_HOME/bin/darwin-run"; chmod +x "$INIX_HOME/bin/darwin-run"
    mkdir -p "$INIX_HOME/lib"
    DXRUN_CACHE_DIR=$(dxrun_cache_dir)
    export DXRUN_CACHE_DIR
    if [ -n "$simroot" ]; then
    cp "$REPO/scripts/darwinuser/simrun.sh" "$INIX_HOME/bin/sim-run"; cp "$REPO/scripts/darwinuser/simxctest.sh" "$INIX_HOME/bin/sim-xctest"
    chmod +x "$INIX_HOME/bin/sim-run" "$INIX_HOME/bin/sim-xctest"
    # 10.INIX-778: sim-launch (scripts/darwinuser/simlaunch.py) installs and launches an iOS simulator app with the runtime's backboardd, as
    # 10.INIX-770: machbroker from the dxqemu artefact, the bootstrap stand-in fixtures/lshost.c built here for the simulator
    # (coresim_catalogue.json simTarget) and the catalogue's job set (launchDaemons backboardd, launchOnDemand gamecontrollerd)
    cp "$REPO/scripts/darwinuser/simlaunch.py" "$INIX_HOME/bin/sim-launch"; chmod +x "$INIX_HOME/bin/sim-launch"
    # 14.INIX-810: sim-launch --screenshot imports these modules from its own folder.
    cp "$REPO/scripts/darwinuser/sfbraw2png.py" "$INIX_HOME/bin/sfbraw2png.py"
    cp "$REPO/scripts/darwinuser/iosnap.py" "$INIX_HOME/bin/iosnap.py"
    cp "$REPO/scripts/darwinuser/coresim_catalogue.json" "$INIX_HOME/lib/coresim_catalogue.json"
    # 14.INIX-811, 14.INIX-812: sim-ui, the idb-shaped commands for the device sim-launch started: describe-all and describe-point (sim_ui.py), tap, swipe, key and text (sim_input.py, beside it)
    cp "$REPO/scripts/darwinuser/sim_ui.py" "$INIX_HOME/bin/sim-ui"; cp "$REPO/scripts/darwinuser/sim_input.py" "$INIX_HOME/bin/sim_input.py"; cp "$REPO/scripts/darwinuser/sim_axt.py" "$INIX_HOME/bin/sim_axt.py"; chmod +x "$INIX_HOME/bin/sim-ui"
    # 10.INIX-754: the device types' capabilities.plist as the Mac captured them; sim-launch reads them beside the catalogue
    rm -rf "$INIX_HOME/lib/devicetypes"; cp -R "$REPO/scripts/darwinuser/devicetypes" "$INIX_HOME/lib/devicetypes"
    "$LL/clang" --target=arm64-apple-ios18.0-simulator -isysroot "$X/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" -fuse-ld=lld -O1 \
      -o "$INIX_HOME/lib/lshost-iphoneos" "$REPO/scripts/darwinuser/fixtures/lshost.c" >&2
    # 14.INIX-809 A2: the notifyd stand-in for the simulator, which has no Darwin notify server; sim-launch starts it as the first service
    "$LL/clang" --target=arm64-apple-ios18.0-simulator -isysroot "$X/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" -fuse-ld=lld -O1 \
      -o "$INIX_HOME/lib/notifyhost-iphoneos" "$REPO/scripts/darwinuser/fixtures/notifyhost.c" >&2
    # 14.INIX-865: the CoreSimulatorBridge stand-in (scripts/darwinuser/simbridge); sim-launch --springboard runs it to install and open the app
    INIX_CLANG="$LL/clang" INIX_SDK_IPHONESIMULATOR="$X/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" \
      bash "$REPO/scripts/darwinuser/simbridge/build.sh" "$INIX_HOME/lib/simbridge" >&2
    # 14.INIX-807: the iNIX SimFramebuffer stand-in (backboardd's display) and IOSurface stand-in (inserted into the jobs and the app), built here
    # for the simulator; sim-launch uses them through INIX_SIM_FRAMEBUFFER and INIX_IOSURFACE
    mkdir -p "$INIX_HOME/lib/SimFramebuffer.framework"
    INIX_CLANG="$LL/clang" INIX_SDK_IPHONESIMULATOR="$X/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" \
      sh "$REPO/scripts/darwinuser/simfb/build.sh" "$INIX_HOME/lib/SimFramebuffer.framework/SimFramebuffer" >&2
    INIX_CLANG="$LL/clang" INIX_SDK_IPHONESIMULATOR="$X/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" \
      sh "$REPO/scripts/darwinuser/iosurf/build.sh" "$INIX_HOME/lib/libinix_iosurface.dylib" >&2
    INIX_CLANG="$LL/clang" INIX_SDK_IPHONESIMULATOR="$X/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" \
      sh "$REPO/scripts/darwinuser/softmtl/build.sh" --sim "$INIX_HOME/lib/libinix_softmtl.dylib" >&2
    # mo-86of8b: SpringBoard BKHIDUISensorService guard dylib; sim-launch --springboard loads it from INIX_SPRINGBOARD_GUARD or ../lib/springboard.dylib
    "$LL/clang" --target=arm64-apple-ios17.0-simulator -isysroot "$X/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" \
      -O1 -fobjc-arc -dynamiclib -fuse-ld=lld -mlinker-version=1000 \
      -framework Foundation -install_name @rpath/springboard.dylib \
      -o "$INIX_HOME/lib/springboard.dylib" "$REPO/scripts/darwinuser/xcuitest787_springboard.m" >&2
    "$DL/rcodesign-0.29.0/rcodesign" sign "$INIX_HOME/lib/springboard.dylib" >&2
    else rm -f "$INIX_HOME/bin/sim-run" "$INIX_HOME/bin/sim-xctest" "$INIX_HOME/bin/sim-launch" "$INIX_HOME/bin/sim-ui" "$INIX_HOME/bin/sim_input.py" "$INIX_HOME/bin/sim_axt.py" "$INIX_HOME/lib/springboard.dylib"
    fi
    # 10.INIX-753: darwin-run's macOS session (scripts/darwinuser/session.sh): Apple's securityd under lshost, built here for macOS, started by the
    # first darwin-run of the job in $RUNNER_TEMP/darwin-session and shared by the later ones, so keychain calls and `security` work as on the Mac runner
    "$LL/clang" --target=arm64-apple-macos15.0 -isysroot "$X/MacOSX.platform/Developer/SDKs/MacOSX.sdk" -fuse-ld=lld -O1 \
      -o "$INIX_HOME/lib/lshost-macos" "$REPO/scripts/darwinuser/fixtures/lshost.c" >&2
    # 10.INIX-804: WindowServer protocol stand-in (scripts/darwinuser/ws752/wshost.c) for darwin-run's macOS session
    "$LL/clang" --target=arm64-apple-macos15.0 -isysroot "$X/MacOSX.platform/Developer/SDKs/MacOSX.sdk" -fuse-ld=lld -O1 \
      -o "$INIX_HOME/lib/wshost-macos" "$REPO/scripts/darwinuser/ws752/wshost.c" >&2
    cp "$REPO/scripts/darwinuser/session.sh" "$INIX_HOME/bin/darwin-session"; chmod +x "$INIX_HOME/bin/darwin-session"
    if [ -n "$native_dxrun" ] && [ -z "${INIX_MACHBROKER:-}" ] && command -v go >/dev/null; then
      # The x86-64 bundle pairs the broker with QEMU. These two files
      # build with the Go standard library alone on the native host.
      INIX_MACHBROKER=$INIX_HOME/bin/machbroker
      (cd "$REPO/scripts/darwinuser/machbroker" && CGO_ENABLED=0 GO111MODULE=off GOTOOLCHAIN=local go build -trimpath -o "$INIX_MACHBROKER" main.go broker.go)
    fi
    [ -x "${INIX_MACHBROKER:-}" ] || { echo "inix setup: set INIX_MACHBROKER to the host machbroker for darwin-session" >&2; exit 1; }
    SD=; [ -z "$simroot" ] || SD=$simroot/Developer
    {
      echo "DXRUN=$INIX_HOME/bin/dxrun"; echo "INIX_DXRUN=$INIX_HOME/bin/dxrun"
      echo "DXROOT=$dxroot"
      if [ -z "$native_dxrun" ]; then
        echo "QEMU=$INIX_HOME/dxqemu/bin/qemu-aarch64"
        echo "INIX_DXTRAP=$INIX_HOME/dxqemu/lib/dxtrap.so"
      fi
      echo "INIX_DARWIN_RUN=$INIX_HOME/bin/darwin-run"
      echo "INIX_XCTEST=/Applications/$(sed -n 's/^app //p' "$dxroot/.inix-dxroot")/Contents/Developer/usr/bin/xctest"
      echo "DXRUN_NO_SCOPE=1"
      echo "DXRUN_CACHE_DIR=$DXRUN_CACHE_DIR"
      [ -z "$simroot" ] || echo "SIMROOT=$SR"
      [ -z "$simroot" ] || echo "SIMROOT_HOME=$simroot"
      [ -z "$simroot" ] || echo "SIMHOME=$INIX_HOME/sim-device/data"
      [ -z "$simroot" ] || echo "INIX_SIM_DEVELOPER=$SD"
      [ -z "$simroot" ] || echo "INIX_SIM_RUN=$INIX_HOME/bin/sim-run"
      [ -z "$simroot" ] || echo "INIX_SIM_XCTEST=$INIX_HOME/bin/sim-xctest"
      [ -z "$simroot" ] || echo "INIX_SIM_LAUNCH=$INIX_HOME/bin/sim-launch"
      [ -z "$simroot" ] || echo "INIX_SIM_CATALOGUE=$INIX_HOME/lib/coresim_catalogue.json"
      [ -z "$simroot" ] || echo "INIX_LSHOST=$INIX_HOME/lib/lshost-iphoneos"
      [ -z "$simroot" ] || echo "INIX_NOTIFYHOST=$INIX_HOME/lib/notifyhost-iphoneos"
      [ -z "$simroot" ] || echo "INIX_SIMBRIDGE=$INIX_HOME/lib/simbridge"
      [ -z "$simroot" ] || echo "INIX_SIM_FRAMEBUFFER=$INIX_HOME/lib/SimFramebuffer.framework/SimFramebuffer"
      [ -z "$simroot" ] || echo "INIX_IOSURFACE=$INIX_HOME/lib/libinix_iosurface.dylib"
      [ -z "$simroot" ] || echo "INIX_SIM_SOFTMTL=$INIX_HOME/lib/libinix_softmtl.dylib"
      [ -z "$simroot" ] || echo "INIX_SPRINGBOARD_GUARD=$INIX_HOME/lib/springboard.dylib"
      echo "INIX_MACHBROKER=$INIX_MACHBROKER"
      echo "INIX_LSHOST_MACOS=$INIX_HOME/lib/lshost-macos"
      echo "INIX_WSHOST_MACOS=$INIX_HOME/lib/wshost-macos"
      echo "INIX_DARWIN_SESSION=$INIX_HOME/bin/darwin-session"
      echo "DXRUN_SESSION=${RUNNER_TEMP:-$INIX_HOME}/darwin-session"
      # what `swift build --swift-sdk arm64-apple-ios-simulator --build-tests` needs beyond the SDK bundle: XCTest and Testing (frameworks and Swift modules)
      [ -z "$simroot" ] || echo "INIX_SIM_TEST_FLAGS=-Xswiftc -F -Xswiftc $SD/Library/Frameworks -Xswiftc -I -Xswiftc $SD/usr/lib -Xlinker -F -Xlinker $SD/Library/Frameworks -Xlinker -L -Xlinker $SD/usr/lib"
    } >> "$INIX_HOME/env"
    echo "inix setup: dxrun, DXROOT $dxroot, $([ -n "$simroot" ] && echo "SIMROOT $SR ($(sed -n 's/^runtime //p' "$simroot/.inix-simroot"))" || echo "no simulator runtime (simulator: false)"), $engine" >&2 ;;
  esac
  case " $comps " in *" xcodeproj "*)
    # 10.INIX-742, 10.INIX-743: inix-xcodebuild (scripts/xcodeproj-ingest/inix_xcodebuild.py) builds, tests and archives the repository's own .xcodeproj
    # as xcodebuild does: Swift Build (the pinned relocatable swbuild, toolchains.lock, with the patched SwiftPM driver of swiftpm-driver-inputs.sh), a developer folder made here from the SDK bundle
    # (make_developer_dir.py, with the simulator runtime's XCTest when dxrun is there too), viraptor actool, and for app-hosted tests xcconfig
    # (fixtures/xcconfig.m, 10.INIX-662) built here for the simulator. `test` needs the dxrun component as well.
    export INIX_TOOLCHAINS_ROOT=$INIX_HOME/toolchains; T=$INIX_TOOLCHAINS_ROOT
    [ -x "$T/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$T" >&2
    lk=$(sh "$REPO/scripts/ci/toolchains-inputs.sh" key)
    if [ ! -f "$T/.pulled-$lk" ]; then
      rm -rf "$T/swift-build-relocatable" "$T/viraptor-actool" "$T"/.pulled-*
      xc=$(cat "$INIX_HOME/.fill-xctools"); cp -a "$xc/swift-build-relocatable" "$xc/viraptor-actool" "$T/"; chmod -R u+w "$T/swift-build-relocatable" "$T/viraptor-actool"; touch "$T/.pulled-$lk"
    fi
    # asset compilation scales the app icon (scripts/assets/iconscale.py, 4.INIX-635) with numpy. No pip (the runner image has none): the wheel of this
    # Python (scripts/ci/numpy-wheels.txt, whose sha256 must also be a pin of scripts/ci/numpy-requirements.txt, as ci.yml installs) fetched with its
    # sha256 checked and unzipped into a folder that INIX_PYDEPS names (the stand-ins run python3 -I), once per node and wheel
    tag=$(python3 -I -S -c 'import sys; print("cp%d%d" % sys.version_info[:2])')
    nsha=$(awk -v t="$tag" '$1 == t { print $2 }' "$REPO/scripts/ci/numpy-wheels.txt"); nurl=$(awk -v t="$tag" '$1 == t { print $3 }' "$REPO/scripts/ci/numpy-wheels.txt")
    [ -n "$nsha" ] && [ -n "$nurl" ] && [ "$(uname -m)" = x86_64 ] || { echo "inix setup: no pinned numpy wheel for $tag on $(uname -m) (scripts/ci/numpy-wheels.txt)" >&2; exit 1; }
    grep -q "sha256:$nsha" "$REPO/scripts/ci/numpy-requirements.txt" || { echo "inix setup: numpy wheel $nsha is not pinned in numpy-requirements.txt" >&2; exit 1; }
    # 10.INIX-800: once per node and wheel (read only at run time, so jobs share it in place)
    npfill() { mkdir -p "$NF/dl" && get "$nurl" "$nsha" "$NF/dl/numpy.whl" && python3 -I -S -m zipfile -e "$NF/dl/numpy.whl" "$NF/py" && rm -rf "$NF/dl"; }
    PY=$(nfill inix-numpy "$nsha" npfill)/py
    INIX_PYDEPS=$PY python3 -I -S -c 'import os, sys; sys.path.append(os.environ["INIX_PYDEPS"]); import numpy' \
      || { echo "inix setup: numpy in $PY does not import" >&2; exit 1; }
    # 10.INIX-742: the SwiftPM driver with patch 0020 (scripts/ci/swiftpm-driver-inputs.sh) over this job's copy of the pinned swift-build: package
    # products that a test bundle and its host app both link become dynamic frameworks, as in Xcode. swbuild and the build service stay the pinned
    # ones. Pulled once per node and key (10.INIX-800 node cache), like the tools above.
    drv=$(cat "$INIX_HOME/.fill-swiftpm-driver")/drv
    cmp -s "$drv/swift-build" "$T/swift-build-relocatable/swift-build" || cp "$drv/swift-build" "$T/swift-build-relocatable/swift-build"
    # 10.INIX-839: and swbuild and its build service with patch 0021 (scripts/ci/swbuild-inputs.sh): the Debug debug-dylib split of an app (Xcode's
    # XOJIT preview style, which inix-xcodebuild now asks for as Xcode does) reads each slice's __swift5_entry section. lib/ and the resources stay
    # the pinned ones (the recipe checks that its build's resources equal them).
    swb_cache=$(cat "$INIX_HOME/.fill-swbuild")
    swb=$swb_cache/swb
    sk=${swb_cache##*/}
    for b in swbuild SWBBuildServiceBundle; do cmp -s "$swb/$b" "$T/swift-build-relocatable/$b" || cp "$swb/$b" "$T/swift-build-relocatable/$b"; done
    # 10.INIX-882: in a pod the pod's own Xcode tree (XR), not the link to it
    XS=$INIX_HOME/xcodeproj-sdks
    dr_xcodeproj "$B" "${XR:-$DL/xcode-27-cirrus}" "$SW" "$LL" "$DL/rcodesign-0.29.0/rcodesign" "$T/viraptor-actool/actool" "$XS" "$INIX_HOME/developer" "${SD:-}"
    printf '#!/bin/sh\nexec python3 -I %s/scripts/xcodeproj-ingest/inix_xcodebuild.py "$@"\n' "$REPO" > "$INIX_HOME/bin/inix-xcodebuild"; chmod +x "$INIX_HOME/bin/inix-xcodebuild"
    # 10.INIX-746: the Safari Web Extension converter (scripts/safari-ext/convert.py, the Linux stand-in for `xcrun safari-web-extension-converter`) beside it: its project is built by inix-xcodebuild
    printf '#!/bin/sh\nexec python3 -I %s/scripts/safari-ext/convert.py "$@"\n' "$REPO" > "$INIX_HOME/bin/inix-safari-web-extension-converter"; chmod +x "$INIX_HOME/bin/inix-safari-web-extension-converter"
    if [ -n "${SD:-}" ]; then
      "$LL/clang" --target=arm64-apple-ios18.0-simulator -isysroot "$X/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk" -fuse-ld=lld -O1 \
        -framework Foundation -lobjc -o "$INIX_HOME/lib/xcconfig" "$REPO/scripts/darwinuser/fixtures/xcconfig.m" >&2
      echo "INIX_XCCONFIG=$INIX_HOME/lib/xcconfig" >> "$INIX_HOME/env"
    fi
    {
      echo "INIX_SWBUILD=$T/swift-build-relocatable/swbuild"
      echo "INIX_PYDEPS=$PY"
      echo "INIX_SWIFT_BUILD=$T/swift-build-relocatable/swift-build"
      echo "INIX_DEVELOPER_DIR=$INIX_HOME/developer"
      echo "INIX_XCODEPROJ_SDKS=$XS"
      echo "INIX_VIRAPTOR_ACTOOL=$T/viraptor-actool/actool"
      echo "INIX_XCODE_VERSION_PLIST=$DL/xcode-27-cirrus/meta/version.plist"
      echo "INIX_XCODEBUILD=$INIX_HOME/bin/inix-xcodebuild"
      echo "INIX_SAFARI_WEB_EXTENSION_CONVERTER=$INIX_HOME/bin/inix-safari-web-extension-converter"
    } >> "$INIX_HOME/env"
    echo "inix setup: inix-xcodebuild (swbuild $(sh "$REPO/scripts/ci/toolchains-inputs.sh" key | cut -c1-12) with swbuild-inputs $(echo "$sk" | cut -c1-12), developer folder $INIX_HOME/developer)" >&2 ;;
  esac
  case " $comps " in *" launchd "*)
    # 10.INIX-751: `launchctl` (scripts/darwinuser/launchctl.py) on PATH, in a folder of its own that only this component adds, so a consumer's Linux
    # script that looks for launchctl to tell macOS from Linux keeps its answer unless it asks for launchd. Jobs keep their state in INIX_LAUNCHD_STATE.
    mkdir -p "$INIX_HOME/launchd/bin" "$INIX_HOME/lib"
    cp "$REPO/scripts/darwinuser/launchctl.py" "$INIX_HOME/lib/launchctl.py"
    printf '#!/bin/sh\nexec python3 -I %s/lib/launchctl.py "$@"\n' "$INIX_HOME" > "$INIX_HOME/launchd/bin/launchctl"; chmod +x "$INIX_HOME/launchd/bin/launchctl"
    { echo "INIX_LAUNCHCTL=$INIX_HOME/launchd/bin/launchctl"; echo "INIX_LAUNCHD_STATE=$INIX_HOME/launchd/state"; } >> "$INIX_HOME/env"
    echo "inix setup: launchctl stand-in in $INIX_HOME/launchd/bin (jobs' Mach-O programs under dxrun)" >&2 ;;
  esac
  case " $comps " in *" metal-wine "*)
    # Native x86_64 Apple Metal tools under offline Wine (scripts/metal-wine/standin.py).
    # Link each verified entry's ok.json and unpack into a job-local INIX_HOME/metal-wine-cache so toolchain.py writes
    # its Wine prefix and .lock locally and never mutates the shared node cache.
    mwc=$(cat "$INIX_HOME/.fill-metal-wine")
    jmc=$INIX_HOME/metal-wine-cache
    mkdir -p "$jmc"
    for entry in "$mwc"/metal-wine-cache/*; do
      [ -d "$entry" ] || continue
      ename=$(basename "$entry")
      case $ename in prefix|prefix-*) continue ;; esac
      mkdir -p "$jmc/$ename"
      for part in ok.json unpack; do
        [ -e "$entry/$part" ] || continue
        [ "$(readlink "$jmc/$ename/$part" 2>/dev/null || :)" = "$entry/$part" ] || { rm -rf "$jmc/$ename/$part"; ln -s "$entry/$part" "$jmc/$ename/$part"; }
      done
    done
    mwbin=$INIX_HOME/metal-wine/bin
    mkdir -p "$mwbin"
    esc_repo=$(printf '%s' "$REPO" | sed "s/'/'\\\\''/g")
    for tool in metal metallib metal-ar metal-as metal-dsymutil metal-libtool metal-link metal-lipo metal-lld metal-nm metal-objcopy metal-objdump metal-opt metal-ranlib metal-readobj metal-size metal-strip metal-vtool metal-config; do
      printf '#!/bin/sh\nexec python3 -I '\''%s/scripts/metal-wine/standin.py'\'' '\''%s'\'' "$@"\n' "$esc_repo" "$tool" > "$mwbin/$tool"
      chmod +x "$mwbin/$tool"
    done
    {
      echo "INIX_WINE=$mwc/wine-11.19-amd64/bin/wine"
      echo "INIX_METAL_CACHE=$jmc"
      echo "INIX_METAL_BIN=$mwbin"
    } >> "$INIX_HOME/env"
    echo "inix setup: metal-wine shims in $mwbin (INIX_WINE=$mwc/wine-11.19-amd64/bin/wine, INIX_METAL_CACHE=$jmc)" >&2 ;;
  esac
  sed 's/^\([A-Z0-9_]*\)=\(.*\)$/export \1='"'"'\2'"'"'/' "$INIX_HOME/env" > "$INIX_HOME/env.sh"
  echo "export PATH='$INIX_HOME/bin:$SW:$DL/rcodesign-0.29.0:$LL':\"\$PATH\"" >> "$INIX_HOME/env.sh"
  if [ -n "${GITHUB_ENV:-}" ]; then cat "$INIX_HOME/env" >> "$GITHUB_ENV"; printf '%s\n' "$LL" "$DL/rcodesign-0.29.0" "$SW" "$INIX_HOME/bin" >> "$GITHUB_PATH"; fi
  case " $comps " in *" launchd "*)
    echo "export PATH='$INIX_HOME/launchd/bin':\"\$PATH\"" >> "$INIX_HOME/env.sh"
    if [ -n "${GITHUB_PATH:-}" ]; then echo "$INIX_HOME/launchd/bin" >> "$GITHUB_PATH"; fi ;;
  esac
  case " $comps " in *" metal-wine "*)
    echo "export PATH='$INIX_HOME/metal-wine/bin':\"\$PATH\"" >> "$INIX_HOME/env.sh"
    if [ -n "${GITHUB_PATH:-}" ]; then echo "$INIX_HOME/metal-wine/bin" >> "$GITHUB_PATH"; fi ;;
  esac
  case " $comps " in *" rust "*)
    # 10.INIX-744: Cargo linker, C compiler and dxrun runner for the three Apple triples (scripts/cargo-apple, docs/research/inix-744-rust-apple-targets.md),
    # from the SDKs, clang and ld64.lld above. The Rust toolchain itself is the consumer's (rustup); its three targets are added when rustup is on PATH.
    (set -a; . "$INIX_HOME/env.sh"; sh "$REPO/scripts/cargo-apple/env.sh") >> "$INIX_HOME/env.sh"
    if [ -n "${GITHUB_ENV:-}" ]; then (set -a; . "$INIX_HOME/env.sh"; sh "$REPO/scripts/cargo-apple/env.sh" --github); fi
    if command -v rustup >/dev/null 2>&1; then rustup target add aarch64-apple-darwin aarch64-apple-ios aarch64-apple-ios-sim >&2; fi
    echo "inix setup: cargo-apple set for aarch64-apple-darwin, aarch64-apple-ios, aarch64-apple-ios-sim (arm64 macOS only, 10.INIX-919)" >&2 ;;
  esac
  case " $comps " in *" tauri "*)
    # 10.INIX-745: `cargo tauri build --target <apple triple> --bundles app` on Linux: tauri-cli INIX_TAURI_CLI from crates.io with the macOS
    # bundler enabled on Linux hosts (scripts/tauri-apple/patch.py, built once per version into INIX_HOME), and the codesign (rcodesign), xattr
    # and lipo (llvm-lipo) it calls. Rust is PATH's cargo, else Rust 1.99.0 under INIX_HOME/rust (with the three Apple targets).
    tv=${INIX_TAURI_CLI:-2.12.4}
    # 10.INIX-791: the prebuilt cargo-tauri of this version from the registry (scripts/ci/tauri-inputs.sh); build.sh then finds it built. On a miss it is built here.
    export INIX_TAURI_ROOT=$INIX_HOME/tauri-inputs INIX_TAURI_CLI=$tv
    # 10.INIX-893: through the node cache, one entry per version key, like ld64 and rust: a warm node copies it (seconds) and does not pull it again.
    # A registry miss leaves no entry, so the fallback build below runs as before.
    tfill() { [ -x "$INIX_TAURI_ROOT/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$INIX_TAURI_ROOT" >&2; sh "$REPO/scripts/ci/tauri-inputs.sh" pull "$NF"; }
    if tc=$(nfill inix-tauri "$(sh "$REPO/scripts/ci/tauri-inputs.sh" key)" tfill); then
      if ! cmp -s "$tc/BUILDINFO" "$INIX_HOME/tauri-$tv/BUILDINFO"; then rm -rf "$INIX_HOME/tauri-$tv"; mkdir -p "$INIX_HOME/tauri-$tv"; cp -p "$tc/cargo-tauri" "$tc/stamp" "$tc/BUILDINFO" "$INIX_HOME/tauri-$tv/"; fi
    else
      echo "inix setup: no prebuilt tauri-cli $tv in the registry; building it (about 5 minutes)" >&2
    fi
    # 10.INIX-800: Rust from the node cache filled above (empty when PATH's cargo is 1.99.0); ci.py finds INIX_HOME/rust installed and skips rustup
    rc=$(cat "$INIX_HOME/.fill-rust"); if [ -x "$rc/rust/cargo/bin/cargo" ] && [ ! -x "$INIX_HOME/rust/cargo/bin/cargo" ]; then rm -rf "$INIX_HOME/rust"; cp -a "$rc/rust" "$INIX_HOME/rust"; fi
    (set -a; . "$INIX_HOME/env.sh"; python3 -I "$REPO/scripts/tauri-apple/ci.py" cli --version "$tv" --home "$INIX_HOME") > "$INIX_HOME/tauri.env"
    # only KEY=VALUE lines may reach env.sh and $GITHUB_ENV (a stray tool line there fails the whole step)
    if grep -vqE '^[A-Z_][A-Z0-9_]*=' "$INIX_HOME/tauri.env"; then echo "inix setup: tauri.env has lines that are not KEY=VALUE:" >&2; grep -vE '^[A-Z_][A-Z0-9_]*=' "$INIX_HOME/tauri.env" >&2; exit 1; fi
    tb=$(sed -n 's/^INIX_TAURI_BIN=//p' "$INIX_HOME/tauri.env"); rb=$(sed -n 's/^INIX_RUST_BIN=//p' "$INIX_HOME/tauri.env")
    cp "$REPO/scripts/tauri-apple/bin/codesign" "$REPO/scripts/tauri-apple/bin/xattr" "$REPO/scripts/tauri-apple/bin/lipo" "$REPO/scripts/tauri-apple/bin/inix-unsign.py" "$REPO/scripts/tauri-apple/bin/inix-adhoc.py" "$INIX_HOME/bin/"
    grep -v '^INIX_TAURI_SHIMS=' "$INIX_HOME/tauri.env" | sed 's/^\([A-Z0-9_]*\)=\(.*\)$/export \1='"'"'\2'"'"'/' >> "$INIX_HOME/env.sh"
    echo "export PATH='$tb${rb:+:$rb}':\"\$PATH\"" >> "$INIX_HOME/env.sh"
    if [ -n "${GITHUB_ENV:-}" ]; then grep -v '^INIX_TAURI_SHIMS=' "$INIX_HOME/tauri.env" >> "$GITHUB_ENV"; printf '%s\n' $rb "$tb" >> "$GITHUB_PATH"; fi
    echo "inix setup: tauri-cli $tv (macOS bundler on Linux) in $tb; codesign, xattr, lipo stand-ins (and inix-unsign.py, inix-adhoc.py) in $INIX_HOME/bin" >&2
    case " $comps " in *" xcodeproj "*)
      # 10.INIX-781: `cargo tauri ios init` and `cargo tauri ios build` on Linux: XcodeGen built here (xcodegen.sh), and on PATH before the rest the
      # xcodebuild (inix-xcodebuild and export_archive.py), xcrun (simctl, agvtool), security (file keychains) and swift (swift-rs) stand-ins of
      # scripts/tauri-apple/bin. tauri-cli starts xcodebuild with a filtered environment; the stand-in reads the INIX_* variables back from
      # TAURI_INIX_ENV, this env.sh without its PATH lines.
      # the CI build from the registry (scripts/ci/xcodegen-inputs.sh); xcodegen.sh then finds it built. On a miss it is built here (about 3 minutes).
      export INIX_XCODEGEN_ROOT=$INIX_HOME/xcodegen-inputs
      [ -x "$INIX_XCODEGEN_ROOT/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$INIX_XCODEGEN_ROOT" >&2
      sh "$REPO/scripts/ci/xcodegen-inputs.sh" pull "$INIX_HOME/$(sh "$REPO/scripts/tauri-apple/xcodegen.sh" --dir)" ||
        echo "inix setup: no prebuilt XcodeGen in the registry; building it (about 3 minutes)" >&2
      xg=$(PATH="$SW:$PATH" sh "$REPO/scripts/tauri-apple/xcodegen.sh" "$INIX_HOME")
      # swift-rs asks SWIFT_RS_CLANG (else /usr/bin/clang) for the clang runtimes folder: the stand-in answers from INIX_CLANG_RT_DARWIN
      echo "export SWIFT_RS_CLANG='$REPO/scripts/tauri-apple/bin/swift-rs-clang'" >> "$INIX_HOME/env.sh"
      if [ -n "${GITHUB_ENV:-}" ]; then echo "SWIFT_RS_CLANG=$REPO/scripts/tauri-apple/bin/swift-rs-clang" >> "$GITHUB_ENV"; fi
      grep '^export [A-Za-z_][A-Za-z0-9_]*=' "$INIX_HOME/env.sh" | grep -v '^export PATH=' > "$INIX_HOME/tauri-inix.env"
      echo "export TAURI_INIX_ENV='$INIX_HOME/tauri-inix.env'" >> "$INIX_HOME/env.sh"
      echo "export PATH='$REPO/scripts/tauri-apple/bin:$xg':\"\$PATH\"" >> "$INIX_HOME/env.sh"
      if [ -n "${GITHUB_ENV:-}" ]; then echo "TAURI_INIX_ENV=$INIX_HOME/tauri-inix.env" >> "$GITHUB_ENV"; printf '%s\n' "$xg" "$REPO/scripts/tauri-apple/bin" >> "$GITHUB_PATH"; fi
      echo "inix setup: Tauri iOS: xcodegen $("$xg/xcodegen" --version 2>/dev/null | tail -n 1) in $xg; xcodebuild, xcrun, security, swift, swift-rs-clang stand-ins in $REPO/scripts/tauri-apple/bin" >&2 ;;
    esac ;;
  esac
  case " $comps " in *" cocoapods "*)
    # 10.INIX-794: `pod` (CocoaPods 1.16.2, Ruby 3.3.6, the gem closure pinned in scripts/ci/cocoapods-inputs.sh) for `pod install` into the
    # workspace; in an inix toolset pod (INIX_POD=1) the pod's Ruby layer has it on PATH
    if [ -n "$pod" ]; then
      command -v pod >/dev/null || { echo "inix setup: INIX_POD=1: no pod on PATH (the inix toolset's Ruby layer)" >&2; exit 1; }
      echo "inix setup: CocoaPods $(pod --version) from the pod's Ruby layer ($(command -v pod))" >&2
    else
      export INIX_COCOAPODS_ROOT=$INIX_HOME/cocoapods-inputs
      [ -x "$INIX_COCOAPODS_ROOT/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$INIX_COCOAPODS_ROOT" >&2
      sh "$REPO/scripts/ci/cocoapods-inputs.sh" pull "$INIX_HOME/cocoapods" || { echo "inix setup: no CocoaPods artefact ci/inix-cocoapods-inputs:$(sh "$REPO/scripts/ci/cocoapods-inputs.sh" key) in the registry" >&2; exit 1; }
      echo "export PATH='$INIX_HOME/cocoapods/bin':\"\$PATH\"" >> "$INIX_HOME/env.sh"
      if [ -n "${GITHUB_PATH:-}" ]; then echo "$INIX_HOME/cocoapods/bin" >> "$GITHUB_PATH"; fi
      echo "inix setup: CocoaPods $("$INIX_HOME/cocoapods/bin/pod" --version) in $INIX_HOME/cocoapods/bin" >&2
    fi ;;
  esac
  tt=$(( $(date +%s) - t0 ))
  echo "inix setup: ${tt}s in all (toolchain ${ttc}s$(for a in dxroot simroot; do [ -f "$INIX_HOME/.pull-$a.s" ] && printf ', %s %ss' $a "$(cat "$INIX_HOME/.pull-$a.s")"; done))" >&2
  if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "home=$INIX_HOME" >> "$GITHUB_OUTPUT"; echo "key=$KEY" >> "$GITHUB_OUTPUT"; echo "seconds=$tt" >> "$GITHUB_OUTPUT"; fi
  cat "$INIX_HOME/env" ;;
protect)
  # pushes need the release account of the owner (the job gets it from the Runwarden release login, .github/scripts/registry-release-login.sh, as REGISTRY_USER); the KEY tag must exist, which the CI `inputs` job of the same commit makes sure of
  [ -x "$ROOT/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$ROOT" >&2
  # 10.INIX-760: the same for the dxrun component's root and qemu; 10.INIX-761: and its simulator runtime; 10.INIX-791: and each prebuilt tauri-cli;
  # 10.INIX-781: and the prebuilt XcodeGen; 10.INIX-840: and the protobuf inputs of the projgen lane
  for a in "$NAME $KEY" "inix-dxroot-inputs $(sh "$REPO/scripts/ci/dxroot-inputs.sh" key)" "inix-dxqemu-inputs $(sh "$REPO/scripts/ci/dxqemu-inputs.sh" key)" \
           "inix-simroot-inputs $(sh "$REPO/scripts/ci/simroot-inputs.sh" key)" $(for v in $(sh "$REPO/scripts/ci/tauri-inputs.sh" versions); do echo "inix-tauri-inputs:$(INIX_TAURI_CLI=$v sh "$REPO/scripts/ci/tauri-inputs.sh" key)"; done) "inix-xcodegen-inputs $(sh "$REPO/scripts/ci/xcodegen-inputs.sh" key)" "inix-protobuf-inputs $(sh "$REPO/scripts/ci/protobuf-inputs.sh" key)" "inix-swiftpm-driver-inputs $(sh "$REPO/scripts/ci/swiftpm-driver-inputs.sh" key)" "inix-swbuild-inputs $(sh "$REPO/scripts/ci/swbuild-inputs.sh" key)" "inix-rust-inputs $(sh "$REPO/scripts/ci/rust-inputs.sh" key)" "inix-ld64-inputs $(sh "$REPO/scripts/ci/ld64-inputs.sh" key)" "inix-cocoapods-inputs $(sh "$REPO/scripts/ci/cocoapods-inputs.sh" key)"; do
    set -- $(echo "$a" | tr : ' ')   # the tauri entries are NAME:KEY words, one per tauri-inputs.sh version
    if oras manifest fetch --plain-http "$REG/ci/$1:0.0.0-$2" >/dev/null 2>&1; then echo "inix setup: ci/$1:0.0.0-$2 already there"
    else oras tag --plain-http "$REG/ci/$1:$2" "0.0.0-$2"; echo "inix setup: tagged ci/$1:$2 as 0.0.0-$2"; fi
  done ;;
pack-simroot)
  # 10.INIX-825: (iNIX CI, push account) the simulator runtime without non-English localisations, 4 zstd layers (simroot-cache.sh pack)
  export INIX_SIMROOT_ROOT=${INIX_SIMROOT_ROOT:-${CI_SCRATCH:-/tmp/ci}/simroot-inputs}; mkdir -p "$INIX_SIMROOT_ROOT"
  [ -x "$INIX_SIMROOT_ROOT/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$INIX_SIMROOT_ROOT" >&2
  export REG; ROOT=$INIX_SIMROOT_ROOT sh "$HERE/simroot-cache.sh" pack ;;
pack-toolchain)
  # 10.INIX-785: (iNIX CI, push account) the trimmed toolchain as a zstd artefact that consumer pulls read (toolchain-cache.sh pack)
  [ -x "$ROOT/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$ROOT" >&2
  export ROOT REG NAME KEY KEEP; sh "$HERE/toolchain-cache.sh" pack ;;
warm)
  # 10.INIX-785: (after protect) make the CI node's pull-through replica hold this ref's four artefacts, so the first consumer job on a cold node streams
  # them from the replica in-cluster instead of waiting for the replica's on-demand sync (up to 7 minutes) or falling back to the primary over the WAN.
  # A manifest request makes zot sync the whole image; each layer is then checked on the replica. In parallel, each bounded to 8 minutes.
  [ -x "$ROOT/bin/oras.real" ] || sh "$REPO/scripts/ci/oras-replica-install.sh" "$ROOT" >&2
  RP=${INIX_CI_REGISTRY_READ:-}; [ -n "$RP" ] || { echo "inix setup: no replica set"; exit 0; }
  O=$ROOT/bin/oras.real
  printf %s "$REGISTRY_PASSWORD" | "$O" login $(plain_flag "$RP") -u "$REGISTRY_USER" --password-stdin "$RP" >&2
  pids=
  for a in "$NAME $KEY" "inix-xcode-trim $(KEY=$KEY sh "$HERE/toolchain-cache.sh" tag)" "inix-simroot-trim $(sh "$HERE/simroot-cache.sh" tag)" "inix-dxroot-inputs $(sh "$REPO/scripts/ci/dxroot-inputs.sh" key)" "inix-dxqemu-inputs $(sh "$REPO/scripts/ci/dxqemu-inputs.sh" key)" \
           "inix-simroot-inputs $(sh "$REPO/scripts/ci/simroot-inputs.sh" key)" $(for v in $(sh "$REPO/scripts/ci/tauri-inputs.sh" versions); do echo "inix-tauri-inputs:$(INIX_TAURI_CLI=$v sh "$REPO/scripts/ci/tauri-inputs.sh" key)"; done) "inix-xcodegen-inputs $(sh "$REPO/scripts/ci/xcodegen-inputs.sh" key)" "inix-protobuf-inputs $(sh "$REPO/scripts/ci/protobuf-inputs.sh" key)" "inix-swiftpm-driver-inputs $(sh "$REPO/scripts/ci/swiftpm-driver-inputs.sh" key)" "inix-swbuild-inputs $(sh "$REPO/scripts/ci/swbuild-inputs.sh" key)" "inix-rust-inputs $(sh "$REPO/scripts/ci/rust-inputs.sh" key)" "inix-cocoapods-inputs $(sh "$REPO/scripts/ci/cocoapods-inputs.sh" key)"; do
    set -- $(echo "$a" | tr : ' ')   # 10.INIX-791: the tauri entries are NAME:KEY words, one per tauri-inputs.sh version
    (
      s=$(date +%s); m=$ROOT/.warm-$1.json
      timeout 480 "$O" manifest fetch $(plain_flag "$RP") "$RP/ci/$1:0.0.0-$2" > "$m" || { echo "inix setup: replica $RP could not sync ci/$1:0.0.0-$2" >&2; exit 1; }
      for l in $(python3 -I -c 'import json, sys; print(" ".join(x["digest"] for x in json.load(open(sys.argv[1]))["layers"]))' "$m"); do
        timeout 60 "$O" blob fetch $(plain_flag "$RP") --descriptor "$RP/ci/$1@$l" >/dev/null || { echo "inix setup: replica $RP lacks layer $l of ci/$1" >&2; exit 1; }
      done
      echo "inix setup: replica $RP holds ci/$1:0.0.0-$2 ($(( $(date +%s) - s ))s)"
    ) &
    pids="$pids $!"
  done
  bad=0; for p in $pids; do wait "$p" || bad=1; done; exit $bad ;;
*) sed -n 2,15p "$0"; exit 2 ;;
esac
