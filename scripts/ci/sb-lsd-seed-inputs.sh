#!/bin/sh
# 13.INIX-905: the LaunchServices database seed of the springboard lane, as a registry artefact. On a first boot, lsd builds its database alone (about 240 CPU seconds)
# and SpringBoard waits for it. A seed of var/db/lsd made by one cold boot cuts the boot to the app from 367 s to 224 s (same assertions, same frames).
# Usage: sb-lsd-seed-inputs.sh key | exists | files | changed BASE_DIR | build | push | pull | apply      (ROOT = $INIX_SB_SEED_ROOT, default $CI_SCRATCH/sb-lsd-seed-inputs, else /tmp/ci/sb-lsd-seed-inputs)
#   key     a hash of everything the seed depends on: this script and common.sh, the keys of the simroot, dxroot and dxqemu recipes, the OS build, the sim-launch,
#           simbridge, simfb and iosurf sources and fixtures, the lane script (sb865_linux.sh, sb865_seed.sh) and the fixed home, device identifier and device folder
#   files   print the relative paths of the files the key reads (the self-test changes each one)
#   changed BASE_DIR  print seed_changed=true or false: whether the key of this tree differs from the key of the checkout in BASE_DIR (the base of a pull request), made by
#           its own copy of this recipe. So the files the key reads and this decision cannot drift apart. A base with no recipe, or no key, counts as changed
#   build   boot the simulator cold once with the lane's own script and the fixed paths (INIX_HOME must be the fixed home), then keep the lsd files that a first boot makes.
#           Never fails: a failed build is a warning, and the lane then boots cold
#   push    pack ROOT/out (BUILDINFO and lsd/) as one OCI artefact tagged with the key. Never fails
#   pull    restore it into ROOT/out. Never fails
#   apply   (the springboard lane) decide the boot and print the lines for $GITHUB_ENV: INIX_SB_LSD_SEED=DIR for a seeded boot, INIX_SB_LSD_COLD=REASON for a cold one.
#           A boot is cold only (a) in a release run (INIX_SB_COLD_BOOT=true: the cold_boot input of consumer-setup.yml, set by release.yml and by a manual run) and (b) in a pull request
#           that changes a seed input (INIX_SB_SEED_CHANGED=true, from `changed`; no answer in a pull request counts as a change). Every other run seeds, a push to main
#           included: it has no exception. A missing, unpullable or stale seed
#           (other key, home, SIMROOT, missing or changed file) is a WARNING and a cold boot. It never fails
# The seed holds absolute paths: the simroot path under INIX_HOME, and the device folder with its identifier. So INIX_HOME is fixed (/scratch/inix, the org pool's scratch),
# the device identifier is SB_UDID of sb865_linux.sh, and the devices go to INIX_HOME/consumer-ci/sb865/sl, where check.sh runs the lane. The cold and the seeded boot use
# the same values, so that only the seed differs. sb865_seed.sh checks the device folder and identifier again when the lane starts.
# The name sorts after simroot-inputs.sh, so the dxinputs job has built or found the simroot before this recipe runs.
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")")
SRC=${INIX_SB_SRC:-$REPO}   # INIX_SB_SRC exists for scripts/ci/selftest_sb_lsd_seed.py only
ROOT=${INIX_SB_SEED_ROOT:-${CI_SCRATCH:-/tmp/ci}/sb-lsd-seed-inputs}; NAME=inix-sb-lsd-seed
FHOME=${INIX_SB_SEED_HOME:-/scratch/inix}   # the fixed INIX_HOME; INIX_SB_SEED_HOME exists for the self-test and for a local run
SL=$FHOME/consumer-ci/sb865/sl
LANE_SH=$SRC/scripts/darwinuser/sb865_linux.sh
UDID=$(sed -n 's/^SB_UDID=\([0-9A-Fa-f-]*\).*/\1/p' "$LANE_SH" 2>/dev/null | head -n 1)
. "$HERE/common.sh"

# every file the key reads, except the four sub-recipes (their keys are read instead). setup.sh builds dxrun (build.sh, dxrun/*), lshost, notifyhost, simbridge, simfb and
# iosurf with the toolchain's clang, so the toolchain key (xcode-inputs.sh) is in the key too. The dxqemu key covers qemu, dxtrap and machbroker, not dxrun.
FILES="scripts/darwinuser/simlaunch.py scripts/darwinuser/dxengine.py scripts/darwinuser/coresim_catalogue.json scripts/darwinuser/sb865_linux.sh scripts/darwinuser/sb865_seed.sh
  scripts/darwinuser/fixtures/lshost.c scripts/darwinuser/fixtures/notifyhost.c scripts/darwinuser/fixtures/screenprobe.m scripts/darwinuser/fixtures/screenprobe-Info.plist
  .github/actions/setup/simroot-cache.sh scripts/ci/root-unpack.sh scripts/ci/simroot-layout.sh scripts/ci/simroot-inputs.sh
  .github/actions/setup/setup.sh scripts/darwinuser/build.sh"
DIRS="scripts/darwinuser/devicetypes scripts/darwinuser/dxrun scripts/darwinuser/simbridge scripts/darwinuser/simfb scripts/darwinuser/iosurf"
list() {
  for f in $FILES; do echo "$f"; done
  for d in $DIRS; do (cd "$SRC" && find "$d" -type f -not -path '*/.build/*' | LC_ALL=C sort); done
}
# the key of a sub-recipe; INIX_SB_KEY_<NAME> replaces it (self-test only)
subkey() { eval "v=\${INIX_SB_KEY_$1:-}"; if [ -n "$v" ]; then echo "$v"; else sh "$HERE/$2-inputs.sh" key; fi; }
key() {
  [ -n "$UDID" ] || { echo "sb-lsd-seed: no SB_UDID line in $LANE_SH" >&2; return 1; }
  for f in $FILES; do [ -f "$SRC/$f" ] || { echo "sb-lsd-seed: $f is missing" >&2; return 1; }; done
  for d in $DIRS; do [ -n "$(cd "$SRC" 2>/dev/null && find "$d" -type f 2>/dev/null | head -n 1)" ] || { echo "sb-lsd-seed: no file in $d" >&2; return 1; }; done
  sr=$(subkey SIMROOT simroot) && dr=$(subkey DXROOT dxroot) && dq=$(subkey DXQEMU dxqemu) && xk=$(subkey XCODE xcode) || return 1
  { echo "home $FHOME"; echo "udid $UDID"; echo "sl $SL"
    echo "simroot-key $sr"; echo "dxroot-key $dr"; echo "dxqemu-key $dq"; echo "toolchain-key $xk"
    grep -h 'SIMVER=' "$SRC/scripts/ci/simroot-inputs.sh"   # the OS version and build of the runtime
    hash_recipe_files "$SELF" "$HERE/common.sh"
    list | while IFS= read -r f; do echo "$f"; cat "$SRC/$f"; done
  } | sha256sum | cut -c1-32
}
# the event that decides the boot: INIX_SB_EVENT (self-test), else GITHUB_EVENT_NAME
event() { echo "${INIX_SB_EVENT:-${GITHUB_EVENT_NAME:-}}"; }
fetch_seed() { # restore ROOT/out; true when it is there
  rm -rf "$ROOT/out" "$ROOT/pull"; mkdir -p "$ROOT/pull"; got=
  if oras pull --plain-http "$(REF)" -o "$ROOT/pull" >&2 && tar -xzf "$ROOT/pull/bundle.tgz" -C "$ROOT" && [ -f "$ROOT/out/BUILDINFO" ]; then got=1; fi
  rm -rf "$ROOT/pull"; [ -n "$got" ]
}

case "${1:-}" in
key) key ;;
files) list ;;
changed)
  # the base is judged by its own recipe, with no INIX_SB_SRC of this run: a base without the recipe is a change
  B=${2:?base dir}; K=$(key) || { echo "seed_changed=true"; exit 0; }
  BK=$(env -u INIX_SB_SRC -u INIX_SB_SEED_ROOT sh "$B/scripts/ci/sb-lsd-seed-inputs.sh" key 2>/dev/null) || BK=
  if [ -n "$BK" ] && [ "$BK" = "$K" ]; then echo "seed_changed=false"; else echo "seed_changed=true"; fi
  echo "sb-lsd-seed: key $K here, ${BK:-none} in $B" >&2; exit 0 ;;
exists) exists ;;
build)
  [ "${INIX_HOME:-}" = "$FHOME" ] || { echo "sb-lsd-seed: WARNING INIX_HOME is '${INIX_HOME:-}', not $FHOME: no seed built, the lane boots cold" >&2; exit 0; }
  K=$(key) || { echo "sb-lsd-seed: WARNING no key: no seed built" >&2; exit 0; }
  rm -rf "$ROOT/out" "$ROOT/lane"; mkdir -p "$ROOT/out/lsd" "$ROOT/lane"
  # the lane's own script, cold: no seed, the fixed device folder $SL. It stops after the launch checks (the frame checks are the lane's job)
  # and keeps the app 10 s, which is long after lsd has written its database.
  rm -rf "$FHOME/consumer-ci/sb865"; mkdir -p "$FHOME/consumer-ci"
  if env -u INIX_SB_LSD_SEED -u INIX_SB_LSD_COLD SB865_ALIVE=10 SB865_STOP_AFTER_LAUNCH=1 SB865_TIMEOUT=1200 timeout 1500 bash "$LANE_SH" "$FHOME/consumer-ci/sb865" > "$ROOT/lane/sb865.log" 2>&1; then
    D=$SL/$UDID/data/var/db/lsd
    # the files of a first boot that a later boot may read: the main store, the system-data store, the per-client store copies (hash~), the unregistered types and the app protection store.
    # Not .dirty (a later boot would rescan) and not InstallJournal (installd would replay it: 327 s instead of 46 s, measured)
    for f in "$D"/com.apple.LaunchServices-*-v2.csstore "$D"/com.apple.LaunchServices-*-v2\(*~\).csstore "$D"/SystemDataOnly-com.apple.LaunchServices-*-v2.csstore \
             "$D"/com.apple.LaunchServices.unregisteredtypes-*.db "$D"/com.apple.LaunchServicesAppProtectionStore.plist; do
      [ -f "$f" ] && cp -p "$f" "$ROOT/out/lsd/"
    done
    have() { ls "$ROOT"/out/lsd/$1 >/dev/null 2>&1; }
    if have 'com.apple.LaunchServices-*-v2.csstore' && have 'SystemDataOnly-com.apple.LaunchServices-*-v2.csstore' && have 'com.apple.LaunchServices.unregisteredtypes-*.db' && have 'com.apple.LaunchServicesAppProtectionStore.plist'; then
      { echo "key $K"; echo "home $FHOME"; echo "sl $SL"; echo "udid $UDID"; echo "simroot ${SIMROOT:-}"
        sed -n 's/.*\(SIMVER=[0-9.]*\) .*\(SIMBUILD=[A-Za-z0-9]*\).*/os \1 \2/p' "$SRC/scripts/ci/simroot-inputs.sh" | head -n 1
        (cd "$ROOT/out/lsd" && for f in *; do echo "file $(sha256sum "$f" | cut -d' ' -f1) $f"; done)
      } > "$ROOT/out/BUILDINFO"
      echo "sb-lsd-seed: built $K: $(ls "$ROOT/out/lsd" | wc -l) files, $(du -sk "$ROOT/out/lsd" | cut -f1) KiB"
    else
      echo "sb-lsd-seed: WARNING the boot left no complete LaunchServices database in $D: no seed built" >&2; ls -la "$D" >&2 || true; rm -rf "$ROOT/out"
    fi
  else
    tail -n 40 "$ROOT/lane/sb865.log" >&2; echo "sb-lsd-seed: WARNING the cold boot failed: no seed built, the lane boots cold" >&2; rm -rf "$ROOT/out"
  fi
  rm -rf "$FHOME/consumer-ci/sb865"; exit 0 ;;
push)
  [ -f "$ROOT/out/BUILDINFO" ] || { echo "sb-lsd-seed: nothing to push" >&2; exit 0; }
  grep -qx "key $(key)" "$ROOT/out/BUILDINFO" || { echo "sb-lsd-seed: WARNING $ROOT/out is not a seed of key $(key): not pushed" >&2; exit 0; }
  # pack_push ends with rm, so its status says nothing: ask the registry instead
  pack_push application/vnd.inix.sb-lsd-seed.v1.tar+gzip out || true
  exists 2>/dev/null || echo "sb-lsd-seed: WARNING push failed, the next run builds it again" >&2
  exit 0 ;;
pull)
  fetch_seed || { rm -rf "$ROOT/out"; echo "sb-lsd-seed: WARNING pull of $(REF) failed" >&2; }
  exit 0 ;;
apply)
  cold() { echo "springboard seed: cold ($1)" >&2; echo "INIX_SB_LSD_COLD=$1"; exit 0; }
  stale() { echo "springboard seed: WARNING $1: the lane boots cold" >&2; cold "$1"; }
  ev=$(event)
  [ "${INIX_SB_COLD_BOOT:-}" != true ] || cold "release run: cold_boot is set"
  if [ "$ev" = pull_request ]; then
    case "${INIX_SB_SEED_CHANGED:-}" in
      false) ;;
      true) cold "this pull request changes a seed input" ;;
      *) stale "no answer on whether this pull request changes a seed input" ;;
    esac
  fi
  K=$(key) || stale "no seed key"
  [ "${INIX_HOME:-}" = "$FHOME" ] || stale "INIX_HOME is '${INIX_HOME:-}', not $FHOME"
  fetch_seed || stale "no seed for key $K in the registry or the pull failed"
  grep -qx "key $K" "$ROOT/out/BUILDINFO" || stale "the pulled seed is not of key $K"
  grep -qx "home $FHOME" "$ROOT/out/BUILDINFO" || stale "the pulled seed was made under another INIX_HOME"
  grep -qx "simroot ${SIMROOT:-}" "$ROOT/out/BUILDINFO" && [ -n "${SIMROOT:-}" ] || stale "the pulled seed was made for another SIMROOT than ${SIMROOT:-none}"
  . "$SRC/scripts/darwinuser/sb865_seed.sh"
  why=$(sb865_seed_check "$ROOT/out" "$SL" "$UDID"); [ -z "$why" ] || stale "$why"
  echo "springboard seed: ready, key $K" >&2
  echo "INIX_SB_LSD_SEED=$ROOT/out"; exit 0 ;;
*) sed -n 2,16p "$0"; exit 2 ;;
esac
