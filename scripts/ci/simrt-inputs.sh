#!/bin/sh
# 10.INIX-918: the tvOS, watchOS and visionOS 27.0 simulator runtimes that dxrun hands a Linux-built program to (cell darwinuser-vmrtsim918-run), each as one
# registry artefact of two zstd tar layers, keyed by a hash of every script and pin that shapes it. One artefact for each platform, so the three builds run in
# parallel pods. The twin for iOS is scripts/ci/simroot-inputs.sh (10.INIX-761); this file follows it and leaves it unchanged, so the iOS key and the iOS
# artefact stay as they are. No Apple login: the runtimes come from the public Cirrus Xcode 27.1 image.
# Usage: INIX_SIMRT_PLATFORM=tvos|watchos|xros simrt-inputs.sh key | exists | build | push | pull        (ROOT = $INIX_SIMRT_ROOT, default $CI_SCRATCH/simrt-inputs-PLATFORM, else /tmp/ci/...)
#        simrt-inputs.sh protect      (no platform: all three; main's CI) tag each KEY artefact 0.0.0-KEY, which the registry's retention policy keeps (as setup.sh protect does for the other inputs)
#        simrt-inputs.sh env          (no platform: all three; prints the exports of VMRTSIM_ROOTS for the pulled roots)
#        simrt-inputs.sh pins         (no network: the pin table, one line per platform; scripts/ci/selftest_simrt_inputs.py reads it)
#        INIX_SIMRT_PLATFORM=... simrt-inputs.sh files      (no network: the Apple files that build puts beside the runtime, as the list of scripts/darwinuser/sysvol.py many)
#   build  ROOT/root from the Xcode 27.1 Cirrus image: RuntimeRoot/ is the 27.0 simulator runtime of the Data volume (the asset's Restore dmg, streamed to disk
#          by scripts/darwinuser/sysvol_stream.py, its size and SHA-256 checked against the pins below, unpacked by scripts/darwinuser/fetchsim.sh with a pinned
#          7-Zip). The shared cache file is left as Apple ships it (FETCHSIM_NO_PATCH=1, 10.INIX-674): no byte rewrite of an Apple file.
#          Developer/ is the same platform's test frameworks (scripts/darwinuser/root/sim-developer.txt), and Platform/ is CoreSimulator's folder of the
#          platform, whose SimulatorHID.framework brings a UI test's touches to the app. Both are for the UI test lanes.
#   push   ROOT/root as two layers: cache.tar.zst (RuntimeRoot/System/Library/Caches/com.apple.dyld) and runtime.tar.zst (the rest)
#   pull   the root into a per-node cache, INIX_SIMRT_CACHE (default /var/cache/ci-pkg/inix-simrt, the org pool's hostPath, else ROOT/cache), as simroot-inputs.sh pull does:
#          layers streamed through zstd into tar, digests checked on the way, one unpack per node and key (flock). Prints the root's path.
#   env    pulls each platform's root, puts it in the layout of a real .simruntime (scripts/ci/simroot-layout.sh, as setup.sh does for iOS), and prints
#          export VMRTSIM_ROOTS='tvos=PATH,watchos=PATH,xros=PATH' (the RuntimeRoot paths that scripts/darwinuser/vmrtsim772.py run reads)
# Apple's binaries stay in the private cluster registry; nothing Apple-made is committed (owner-accepted risk, docs/research/inix-596-darwin-userland.md).
# The pins come from docs/research/inix-673-tvos-runtime.md, docs/research/inix-674-watch-vision-runtime.md and the asset catalogue
# docs/research/artifacts/inix-441-runtime-slices.json (images/27.1: the same three assets as the 27.0 image). SIZE is the dmg's byte size in that catalogue.
# SHA is its SHA-256, or - while it is not pinned yet: the build then prints the SHA-256 it read, as a WARNING line, to be pinned here.
# A pull request run (INIX_CI_PR_PREFIX set) may build and push with an unpinned SHA. A default-branch run (INIX_CI_PR_PREFIX empty) refuses to build or push one: main never stores an unverified runtime.
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); DU=$REPO/scripts/darwinuser; SDK=$REPO/scripts/sdk
P=${INIX_SIMRT_PLATFORM:-}
pins() { # PLATFORM: prints ASSET DMG SIZE SHA SIMBUILD
  case $1 in
  tvos) echo "com_apple_MobileAsset_appleTVOSSimulatorRuntime/f6a3a9321156c52c0d245f50953d9867b2b139ab.asset 043-16887-522.dmg 3697822545 273a25b0538efab4a9c3d210fb2dcde627fdbc1ba3212ba268abdb761a882865 24J360" ;;
  watchos) echo "com_apple_MobileAsset_watchOSSimulatorRuntime/3f39f470a745ea5cc62fc1967054b0dcf8fb0875.asset 043-15869-561.dmg 3814435665 efa0ed26cb937543fa1e50a8090a4b0af18f86228d7a3a0b6fffd623a8509798 24R362" ;;
  xros) echo "com_apple_MobileAsset_xrOSSimulatorRuntime/870e651c5b56773428623ecc15e770d0886a390b.asset 043-16907-552.dmg 7480076129 afb1f311fcac7697a19af99347e6d068a5b2334d479c4abcc521654f7cbe93c2 24M362" ;;
  *) echo "simrt: INIX_SIMRT_PLATFORM must be tvos, watchos or xros (got '$1')" >&2; return 1 ;;
  esac
}
case "${1:-}" in
pins) for p in tvos watchos xros; do echo "$p $(pins $p)"; done; exit 0 ;;
env | protect) ;;
key | exists | build | push | pull | files) pins "$P" >/dev/null || exit 2; set -- "$1" $(pins "$P") ;;
*) sed -n '2,/^#   env /p' "$0"; exit 2 ;;
esac
CMD=$1
if [ "$CMD" != env ] && [ "$CMD" != protect ]; then ASSET=$2 DMG=$3 SIZE=$4 SHA=$5 SIMBUILD=$6; fi
SIMVER=27.0
ROOT=${INIX_SIMRT_ROOT:-${CI_SCRATCH:-/tmp/ci}/simrt-inputs${P:+-$P}}; R=$ROOT/root
NAME=inix-simrt-${P:-all}-inputs
. "$HERE/common.sh"
PIP_URL=https://bootstrap.pypa.io/pip/zipapp/pip-26.2.2.pyz
PIP_SHA=e5ef64ef63ff89a746014ad81658b76c1940385fdcdbc4fcbfa6e3ef1887352d
LZFSE_URL=https://github.com/lzfse/lzfse/archive/refs/tags/lzfse-1.0.tar.gz
LZFSE_SHA=cf85f373f09e9177c0b21dbfbb427efaedc02d035d2aade65eb58a3cbf9ad267
ZZ_URL=https://github.com/ip7z/7zip/releases/download/26.04/7z2604-linux-x64.tar.xz
ZZ_SHA=fc0327ba27e89bd086cf426dff17d77de582953cdbbc10a6576540a06853ffcd
export DXROOT_PIN=xcode-27.1-cirrus
APP=Xcode_27.1.app
LT=application/vnd.inix.simroot.layer.v1.tar+zstd
CACHE=RuntimeRoot/System/Library/Caches/com.apple.dyld
key() {
  { hash_recipe_files "$SELF" "$HERE/common.sh"
    cat "$HERE/pip-fsapfs.txt" "$HERE/numpy-requirements.txt" "$DU/fetchsim.sh" "$DU/sysvol.py" "$DU/sysvol_stream.py" \
      "$SDK/dyldcache.py" "$SDK/lazy_sdks.py" "$SDK/apfs_extract.py" "$SDK/tart_reassemble.py" "$SDK/xcode_images.py"
    cat "$DU/root/sim-developer.txt"
    echo "$P $ASSET $DMG $SIZE $SHA $SIMVER $SIMBUILD $DXROOT_PIN"; } | sha256sum | cut -c1-32
}
# 14.787 (tvOS), mo-4zvmmv (watchOS, visionOS): what build puts beside the runtime
files() {
  case $P in tvos) x=AppleTVSimulator c=appletvos ;; watchos) x=WatchSimulator c=watchos ;; xros) x=XRSimulator c=xros ;; esac
  sed -e "s#\$ROOT#$R#g" -e "s#/Applications/Xcode_27\.app/#/Applications/$APP/#g" -e "s#/iPhoneSimulator\.platform/#/$x.platform/#g" "$DU/root/sim-developer.txt"
  printf 'tree\t%s\t%s\t.dSYM\n' "/Library/Developer/PrivateFrameworks/CoreSimulator.framework/Versions/A/Resources/Platforms/$c/Library/Frameworks" "$R/Platform/Library/Frameworks"
}
# the tag a consumer reads: 0.0.0-KEY (kept by retention once main's run protects it) before KEY
tag() { for t in "0.0.0-$(key)" "$(key)"; do oras manifest fetch --plain-http "$REG/ci/$NAME:$t" >/dev/null 2>&1 && { echo "$t"; return 0; }; done; return 1; }
layers() { tar -C "$R" -cf - "$CACHE" | zstd -q -T0 -3 > "$1/cache.tar.zst"; tar -C "$R" --exclude="./$CACHE" -cf - . | zstd -q -T0 -3 > "$1/runtime.tar.zst"; }

# 10.INIX-918: no unverified runtime on main (a run with no INIX_CI_PR_PREFIX); a pull request run builds with a WARNING line and the hash to pin
need_pin() {
  [ "$SHA" != - ] || [ -n "${INIX_CI_PR_PREFIX:-}" ] || { echo "simrt: $P $DMG has no pinned SHA-256: a default-branch run does not $CMD an unverified runtime (pin it in scripts/ci/simrt-inputs.sh)" >&2; exit 1; }
}

case "$CMD" in
key) key ;;
files) files ;;
exists) tag >/dev/null ;;
protect)
  for p in ${INIX_SIMRT_PLATFORM:-tvos watchos xros}; do
    k=$(INIX_SIMRT_PLATFORM=$p sh "$SELF" key)
    # 10.INIX-918: no artefact of this key (the build job did not run or failed): nothing to tag, and no failure
    if ! INIX_SIMRT_PLATFORM=$p sh "$SELF" exists; then echo "simrt: no ci/inix-simrt-$p-inputs artefact of key $k: nothing to protect"; continue; fi
    if oras manifest fetch --plain-http "$REG/ci/inix-simrt-$p-inputs:0.0.0-$k" >/dev/null 2>&1; then echo "simrt: ci/inix-simrt-$p-inputs:0.0.0-$k already there"
    else oras tag --plain-http "$REG/ci/inix-simrt-$p-inputs:$k" "0.0.0-$k"; echo "simrt: tagged ci/inix-simrt-$p-inputs:$k as 0.0.0-$k"; fi
  done ;;
env)
  # a failed pull or layout stops here: the cell then has no VMRTSIM_ROOTS and says so
  out=
  for p in ${INIX_SIMRT_PLATFORM:-tvos watchos xros}; do
    r=$(INIX_SIMRT_PLATFORM=$p sh "$SELF" pull) || exit 1
    rr=$(sh "$REPO/scripts/ci/simroot-layout.sh" "$r") || exit 1
    out="$out${out:+,}$p=$rr"
  done
  echo "export VMRTSIM_ROOTS='$out'" ;;
build)
  need_pin
  mkdir -p "$ROOT/dl" "$ROOT/deps-src" "$ROOT/work" "$ROOT/lib" "$ROOT/bin"
  # registry cache of the pinned Cirrus image layers (13.INIX-905, scripts/sdk/source_cache.py): same lines as simroot-inputs.sh
  oras version >/dev/null 2>&1 || true
  [ ! -x "$ROOT/bin/oras" ] || export INIX_SOURCE_CACHE_ORAS="$ROOT/bin/oras" INIX_SOURCE_CACHE_REF="$REG/ci/inix-source-cache" INIX_SOURCE_CACHE_TMP="$ROOT/source-cache"
  python3 -m pip --version >/dev/null 2>&1 || { get "$PIP_URL" "$PIP_SHA" "$ROOT/dl/pip.pyz"; PIPRUN="python3 $ROOT/dl/pip.pyz"; }
  ${PIPRUN:-python3 -m pip} install --quiet --break-system-packages --target "$ROOT/pydeps" --require-hashes -r "$HERE/pip-fsapfs.txt"
  ${PIPRUN:-python3 -m pip} install --quiet --break-system-packages --target "$ROOT/pydeps" --require-hashes --only-binary=:all: -r "$HERE/numpy-requirements.txt"
  export INIX_PYDEPS="$ROOT/pydeps"
  if [ ! -f "$ROOT/lib/liblzfse.so" ]; then
    get "$LZFSE_URL" "$LZFSE_SHA" "$ROOT/dl/lzfse.tgz"; untar "$ROOT/dl/lzfse.tgz" "$ROOT/deps-src"
    gcc -O2 -shared -fPIC -o "$ROOT/lib/liblzfse.so" $(ls "$ROOT"/deps-src/lzfse-lzfse-1.0/src/*.c | grep -v lzfse_main)
  fi
  export INIX_LIBLZFSE=$ROOT/lib/liblzfse.so
  [ -x "$ROOT/bin/7zz" ] || { get "$ZZ_URL" "$ZZ_SHA" "$ROOT/dl/7zip.tar.xz"; untar "$ROOT/dl/7zip.tar.xz" "$ROOT/deps-src/7zip"; cp "$ROOT/deps-src/7zip/7zz" "$ROOT/bin/7zz"; }
  # no INIX_LAYER_CACHE (the pod's scratch is an 80 GiB emptyDir); layers are read into the reader's in-memory LRU of 16 x 512 MiB
  unset INIX_LAYER_CACHE
  export SYSVOL_KEEP=16
  if [ ! -f "$ROOT/.runtime-done" ]; then
    rm -rf "$R" "$ROOT/work/sim"
    dmg=$ROOT/work/runtime-$DMG
    # 1. the dmg streamed to disk (fetchsim.sh finds it there and does not read it again), its size and SHA-256 checked against the pins
    [ -s "$dmg" ] || SYSVOL_NAME=Data timeout 7200 python3 -I "$DU/sysvol_stream.py" "/System/Library/AssetsV2/$ASSET/AssetData/Restore/$DMG" "$dmg"
    got=$(stat -c %s "$dmg")
    [ "$got" = "$SIZE" ] || { echo "simrt: $P $DMG is $got bytes, the pin says $SIZE" >&2; exit 1; }
    sum=$(sha256sum "$dmg" | cut -d' ' -f1)
    if [ "$SHA" = - ]; then echo "simrt: WARNING $P $DMG sha256 $sum is not pinned yet: put it in scripts/ci/simrt-inputs.sh" >&2
    else [ "$sum" = "$SHA" ] || { echo "simrt: $P $DMG sha256 is $sum, the pin says $SHA" >&2; exit 1; }; fi
    # 2. unpacked (SampleContent left out), the shared cache as Apple ships it; the dmg dropped
    FETCHSIM_NO_PATCH=1 ZZ=$ROOT/bin/7zz sh "$DU/fetchsim.sh" "$ROOT/work" "$ASSET" "$DMG"
    rm -f "$dmg"
    rt=$(ls -d "$ROOT"/work/sim/Library/Developer/CoreSimulator/Profiles/Runtimes/*.simruntime/Contents/Resources/RuntimeRoot)
    [ "$(echo "$rt" | wc -l)" -eq 1 ] && [ -f "$rt/System/Library/CoreServices/SystemVersion.plist" ] || { echo "simrt: no single RuntimeRoot in $ROOT/work/sim" >&2; exit 1; }
    mkdir -p "$R"; mv "$rt" "$R/RuntimeRoot"; rm -rf "$ROOT/work/sim"
    : > "$ROOT/.runtime-done"
  fi
  rm -rf "$R/Developer" "$R/Platform"
  files | SYSVOL_NAME=Data timeout 21600 python3 -I "$DU/sysvol.py" many
  for f in Developer/Library/Frameworks/XCTest.framework Developer/Library/Frameworks/XCUIAutomation.framework Developer/Library/Xcode/Agents/xctest \
    Developer/Library/Xcode/Agents/XCTRunner.app Platform/Library/Frameworks/SimulatorHID.framework; do
    [ -e "$R/$f" ] || { echo "simrt: $R/$f is missing" >&2; exit 1; }
  done
  printf 'key %s\npin %s\nplatform %s\nruntime %s (%s)\nasset %s\n' "$(key)" "$DXROOT_PIN" "$P" "$SIMVER" "$SIMBUILD" "$ASSET" > "$R/.inix-simrt"
  du -sh "$R" "$R/$CACHE" "$R/Developer" "$R/Platform"
  rm -rf "$ROOT/dl" "$ROOT/deps-src" "$ROOT/work" "$ROOT/source-cache" ;;
push)
  need_pin
  [ -f "$R/.inix-simrt" ] && grep -q "^key $(key)\$" "$R/.inix-simrt" || { echo "simrt: $R is not a built root of key $(key)" >&2; exit 1; }
  mkdir -p "$ROOT/push"; layers "$ROOT/push"; ls -l "$ROOT/push"
  (cd "$ROOT/push" && oras push --plain-http "$(REF)" "cache.tar.zst:$LT" "runtime.tar.zst:$LT")
  rm -rf "$ROOT/push" ;;
pull)
  K=$(key); C=${INIX_SIMRT_CACHE:-/var/cache/ci-pkg/inix-simrt}
  { mkdir -p "$C" 2>/dev/null && [ -w "$C" ]; } || { C=$ROOT/cache; mkdir -p "$C"; }
  D=$C/$P-$K
  if [ ! -f "$D/.ready" ]; then
    exec 9>"$C/.lock-$P"
    flock -w 5400 9 || { echo "simrt: $C/.lock-$P held for 90 minutes" >&2; exit 1; }
    if [ ! -f "$D/.ready" ]; then
      t=$(tag) || { echo "simrt: no ci/$NAME:0.0.0-$K or :$K in $REG; its CI build (consumer-setup.yml, job simrt) has not run for this iNIX ref" >&2; exit 1; }
      echo "simrt: unpacking ci/$NAME:$t into $D" >&2
      oras manifest fetch --plain-http "$REG/ci/$NAME:$t" > "$C/.manifest-$P.json"
      rm -rf "$D.tmp"; mkdir -p "$D.tmp/root"
      for l in $(python3 -I -c 'import json, sys; print(" ".join(x["digest"] for x in json.load(open(sys.argv[1]))["layers"]))' "$C/.manifest-$P.json"); do
        n=0
        while :; do
          # the stream is hashed beside the unpack (a fifo into sha256sum), so a short or mixed read is caught
          rm -f "$C/.fifo-$P"; mkfifo "$C/.fifo-$P"; sha256sum < "$C/.fifo-$P" > "$C/.sum-$P" &
          ok=1; oras blob fetch --plain-http --output - "$REG/ci/$NAME@$l" | tee "$C/.fifo-$P" | zstd -dc | tar -xf - -C "$D.tmp/root" || ok=
          wait
          [ -n "$ok" ] && [ "sha256:$(cut -d' ' -f1 "$C/.sum-$P")" = "$l" ] && break
          n=$((n + 1)); [ $n -lt 3 ] || { echo "simrt: layer $l failed 3 times" >&2; exit 1; }
          echo "simrt: layer $l short or corrupt, again" >&2
        done
      done
      rm -f "$C/.fifo-$P" "$C/.sum-$P" "$C/.manifest-$P.json"
      grep -q "^key $K\$" "$D.tmp/root/.inix-simrt" || { echo "simrt: the unpacked root is not of key $K" >&2; exit 1; }
      find "$D.tmp/root" -type f -perm /222 -exec chmod a-w {} +
      : > "$D.tmp/.ready"; mv "$D.tmp" "$D"
      # keep the newest other root of this platform on the node; one unused for 3 days goes
      for o in $(ls -dt "$C/$P"-*/.ready 2>/dev/null | sed 's#/\.ready$##' | grep -v "^$D\$" | tail -n +2; find "$C" -mindepth 2 -maxdepth 2 -name .ready -path "$C/$P-*" -mtime +3 | sed 's#/\.ready$##' | grep -v "^$D\$"); do
        echo "simrt: pruning $o" >&2; chmod -R u+w "$o" 2>/dev/null || true; rm -rf "$o"
      done
    fi
    exec 9>&-
  fi
  touch "$D/.ready"; echo "$D/root" ;;
esac
