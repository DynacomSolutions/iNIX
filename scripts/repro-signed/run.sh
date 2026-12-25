#!/bin/bash
# 2.INIX-112 driver, extended by 2.INIX-217. usage: run.sh [S [DOWNLOADS [PASSES]]]   S = scratch root (default .../scratch/inix-112), PASSES = objc|swift|spm|macro|swb|all (swift = swiftc and spm passes) (default all), DOWNLOADS default $D/downloads (pinned LLVM, Xcode 27 SDKs, rcodesign).
# Builds every pass twice from different parent directories, seconds apart, with different source mtimes, inside a network namespace that has
# only loopback (as 2.INIX-012), then compares. Passes: default (signing time = now), fixed (signing time pinned), tsa (local RFC 3161 server,
# genTime and nonce from the server), naive (no zip or dmg normalisation), nomap (negative control: no path prefix map).
# swift-* passes (2.INIX-217) build the Swift fixture (app, framework, iOS extension): swift-default, swift-fixed, swift-nomap, swift-nocache (module caches in the run
# directory) and swift-nohash (SWIFT_DETERMINISTIC_HASHING unset): nomap is a negative control, the last two are sensitivity probes (see the note). spm-* is the same for a SwiftPM package.
# macro-* and swb-* (2.INIX-395): the macro package (prebuilt Linux Apple-macros plugin) and the spm package built with the patched Swift Build; default, fixed, nomap, nocache (compile inside the run directory) and nohash.
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${1:-$D/scratch/inix-112}; DL=${2:-$D/downloads}; PASSES=${3:-all}; H=$(cd "$(dirname "$0")" && pwd)
[ "$(df --output=avail -BG / | tail -1 | tr -dc 0-9)" -gt "${MINFREE_GB:-600}" ] || { echo "less than ${MINFREE_GB:-600} GB free"; exit 3; }
rm -rf "$S/runs" "$S/other" "$S/res" "$S/fixed"; mkdir -p "$S/runs" "$S/other" "$S/res"
[ -f "$S/ident/dev.pem" ] || python3 -I "$H/ident.py" "$S/ident"
if [ "$PASSES" = all ] || [ "$PASSES" = macro ] || [ "$PASSES" = swb ]; then   # 2.INIX-395: shared inputs of the macro and swb passes (needs the global Swift SDK and the prebuilt plugin)
  R=$H/../..; SW=$DL/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr; BASE=$HOME/.swiftpm/swift-sdks/darwin.artifactbundle; rm -rf "$S/shared"; mkdir -p "$S/shared"
  python3 -I "$R/scripts/swiftbuild/make_swift_sdk.py" --bundle "$BASE" --host-clang-resource-dir "$SW/lib/clang/21" --out "$S/shared/sdks077/darwin.artifactbundle" > /dev/null &&
  python3 -I "$R/scripts/macro-plugin-load/make_macro_bundle.py" --bundle "$S/shared/sdks077/darwin.artifactbundle" --plugin "${PLUGIN:-$D/toolchains/apple-macros-plugin/release/AppleMacrosPlugin}" --out "$S/shared/sdks/darwin.artifactbundle" > /dev/null &&
  for f in "$SW"/lib/swift/linux/*.so*; do case $f in */libncurses*|*/libtinfo*) ;; *) ln -sf "$f" "$S/shared/sdks/darwin.artifactbundle/";; esac; done &&   # 10.INIX-484: the plugin's RUNPATH names the build host's Swift folder, then $ORIGIN; swift-frontend does not pass LD_LIBRARY_PATH on, so $ORIGIN gets the runtime
  python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$BASE" --out "$S/shared/dev-stubs" --stubs > /dev/null || { echo "shared inputs failed"; exit 6; }
fi
INNER=$(cat <<'IN'
set -u
H=$1; S=$2; DL=$3; PASSES=$4; FIX=2023-11-14T22:13:20Z
python3 -I "$H/../offline-rebuild/preflight.py" > "$S/res/preflight.json" || { echo not isolated; exit 4; }
python3 -I "$H/tsa.py" "$S/tsa" 3161 & TP=$!; sleep 2
b() { python3 -I "$H/build.py" --ident "$S/ident" --downloads "$DL" "$@" > /dev/null || exit 5; }
pass() { n=$1; shift; b --run "$S/runs/$n-a" "$@"; sleep 3; b --run "$S/other/deeper/$n-b" --skew 9000 "$@"
         python3 -I "$H/compare.py" "$S/runs/$n-a" "$S/other/deeper/$n-b" --json "$S/res/$n.json" > "$S/res/$n.txt"; echo "$n exit=$?"; }
if [ "$PASSES" = all ] || [ "$PASSES" = objc ]; then
pass default
pass fixed --signing-time $FIX
pass tsa --signing-time $FIX --tsa http://127.0.0.1:3161/
pass naive --signing-time $FIX --naive
pass nomap --signing-time $FIX --no-prefix-map
fi
if [ "$PASSES" = all ] || [ "$PASSES" = swift ]; then
SW="--lang swift --fixed $S/fixed"
pass swift-default $SW
pass swift-fixed $SW --signing-time $FIX
pass swift-nomap $SW --signing-time $FIX --no-prefix-map
pass swift-nocache $SW --signing-time $FIX --no-fixed-cache
pass swift-nohash $SW --signing-time $FIX --no-det-hash
fi
if [ "$PASSES" = all ] || [ "$PASSES" = swift ] || [ "$PASSES" = spm ]; then
pass spm-default --lang spm
pass spm-fixed --lang spm --signing-time $FIX
pass spm-nomap --lang spm --signing-time $FIX --no-prefix-map
fi
if [ "$PASSES" = all ] || [ "$PASSES" = macro ] || [ "$PASSES" = swb ]; then
# 2.INIX-395: macro = SwiftPM package using the prebuilt Linux Apple-macros plugin (SwiftData, TipKit, App Intents, Foundation macros); swb = the spm package built with Swift Build.
# $S/shared (Swift SDK bundle carrying the plugin, DEVELOPER_DIR stubs) is made by the outer script, so both runs of a pass use the same files.
SH="--shared $S/shared --fixed $S/fixed"
if [ "$PASSES" != swb ]; then
pass macro-default --lang macro $SH
pass macro-fixed --lang macro $SH --signing-time $FIX
pass macro-nomap --lang macro $SH --signing-time $FIX --no-prefix-map
pass macro-nocache --lang macro $SH --signing-time $FIX --no-fixed-cache
pass macro-nohash --lang macro $SH --signing-time $FIX --no-det-hash
fi
if [ "$PASSES" != macro ]; then
pass swb-default --lang swb $SH
pass swb-fixed --lang swb $SH --signing-time $FIX
pass swb-nomap --lang swb $SH --signing-time $FIX --no-prefix-map
pass swb-nocache --lang swb $SH --signing-time $FIX --no-fixed-cache
pass swb-nohash --lang swb $SH --signing-time $FIX --no-det-hash
fi
fi
kill $TP
python3 -I "$H/compare.py" --verdict "$S/res"
IN
)
NS=(unshare --net --mount --map-root-user bash -c 'ip link set lo up && exec unshare --user --map-user=$(id -u) --map-group=$(id -g) "$@"' _)
systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 nice -n19 "${NS[@]}" bash -c "$INNER" _ "$H" "$S" "$DL" "$PASSES"
