#!/bin/bash
# 13.INIX-905: the LaunchServices database seed of the springboard lane (scripts/ci/sb-lsd-seed-inputs.sh), sourced by sb865_linux.sh.
# sb865_seed SEED_DIR SL UDID prints one line on stdout: `springboard boot: seeded KEY` or `springboard boot: cold (REASON)`.
#   SEED_DIR  the folder of the seed artefact (BUILDINFO and lsd/), empty for a boot with no seed. INIX_SB_LSD_COLD names why the setup step chose none.
#   SL        the SIM_LAUNCH_HOME of this run. UDID is the fixed device identifier.
# With a good seed it copies SEED_DIR/lsd into SL/UDID/data/var/db/lsd before sim-launch makes the device. The seed holds absolute paths, so it
# is used only when BUILDINFO names the same SL and UDID. A missing, partial or stale seed is a WARNING on stderr and a cold boot. It never fails the lane.
# sb865_seed_check SEED_DIR SL UDID: prints why the seed cannot be used, nothing when it can. Also used by the recipe's apply command.
sb865_seed_check() {
  local seed=$1 sl=$2 udid=$3 line tag want f path validated main= system= types= protection=
  if [ ! -f "$seed/BUILDINFO" ] || [ ! -d "$seed/lsd" ]; then echo "no BUILDINFO or lsd folder in $seed"; return 0; fi
  if ! grep -Fqx "sl $sl" "$seed/BUILDINFO"; then echo "the seed was made for $(sed -n 's/^sl //p' "$seed/BUILDINFO"), this run uses $sl"; return 0; fi
  if ! grep -Fqx "udid $udid" "$seed/BUILDINFO"; then echo "the seed was made for another device identifier"; return 0; fi
  # Keep the validated filenames in this function's positional parameters.
  shift 3
  while IFS= read -r line || [ -n "$line" ]; do
    IFS=' ' read -r tag want f <<EOF
$line
EOF
    [ "$tag" = file ] || continue
    case "$f" in ""|*/*) echo "invalid seed filename $f"; return 0 ;; esac
    if [ ! -f "$seed/lsd/$f" ] || [ -L "$seed/lsd/$f" ] || [ "$(sha256sum "$seed/lsd/$f" | cut -d' ' -f1)" != "$want" ]; then echo "seed file $f is missing or changed"; return 0; fi
    case "$f" in
      com.apple.LaunchServices-*-v2.csstore) main=1 ;;
      SystemDataOnly-com.apple.LaunchServices-*-v2.csstore) system=1 ;;
      com.apple.LaunchServices.unregisteredtypes-*.db) types=1 ;;
      com.apple.LaunchServicesAppProtectionStore.plist) protection=1 ;;
      com.apple.LaunchServices-*-v2\(*~\).csstore) ;;
      *) echo "unexpected seed file $f"; return 0 ;;
    esac
    set -- "$@" "$f"
  done < "$seed/BUILDINFO"
  if [ -z "$main" ] || [ -z "$system" ] || [ -z "$types" ] || [ -z "$protection" ]; then
    echo "BUILDINFO lists an incomplete LaunchServices database"; return 0
  fi
  for path in "$seed/lsd"/* "$seed/lsd"/.[!.]* "$seed/lsd"/..?*; do
    [ -e "$path" ] || [ -L "$path" ] || continue
    f=${path##*/}
    for validated in "$@"; do
      [ "$validated" != "$f" ] || continue 2
    done
    echo "unlisted seed file $f"; return 0
  done
  return 0
}
sb865_seed() {
  local seed=$1 sl=$2 udid=$3 why= d
  if [ -z "$seed" ]; then
    echo "springboard boot: cold (${INIX_SB_LSD_COLD:-no seed requested})"; return 0
  fi
  why=$(sb865_seed_check "$seed" "$sl" "$udid")
  if [ -z "$why" ]; then
    d=$sl/$udid/data/var/db
    # nothing of this device exists yet (the lane clears $sl first), so a failed copy leaves no trace: a cold boot starts from the same state as one with no seed
    if mkdir -p "$d" && cp -a "$seed/lsd" "$d/lsd"; then
      echo "springboard boot: seeded $(sed -n 's/^key //p' "$seed/BUILDINFO")"; return 0
    fi
    rm -rf "${sl:?}/${udid:?}"; why="the copy into $d failed"
  fi
  echo "springboard boot: WARNING the LaunchServices seed is not used: $why" >&2
  echo "springboard boot: cold ($why)"; return 0
}
