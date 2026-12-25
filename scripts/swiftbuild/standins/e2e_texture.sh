#!/bin/bash
# 4.INIX-409 end to end: an app target converts its textures at build time. `swbuild build` runs the "Convert textures" shell-script phase that metal_pif.py --texture writes; the phase calls the native DEVELOPER_DIR
# `TextureConverter` stand-in (guard + native tc27) and writes NAME.ktx2 into the bundle. Asserts the files (format, size, levels, equal to a direct stand-in run), that an unchanged rebuild
# runs no tool, that a changed source or format runs it again, the five platforms, and the negatives (refused pair, no stand-in). Measures bundle bytes and build time per format.
# Env as e2e_metal.sh: S (default .data/.../scratch/inix-409), SWBUILD, BUNDLE (Darwin Swift SDK bundle, read only), INIX_RCODESIGN, INIX_VIRAPTOR_ACTOOL, XCODE_SDKS. Results: $S/logs, $S/measure.tsv.
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${S:-$D/scratch/inix-409}
H=$(cd "$(dirname "$0")" && pwd); R=$H/../../..; X=$R/examples/metal-pipeline; F=$R/examples/texture-fixtures
HOSTBIN=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin
XCODE_SDKS=${XCODE_SDKS:-$D/downloads/xcode-27-cirrus/sdks}
mkdir -p "$S/logs"; rc=0; : > "$S/logs/tc-cmds.jsonl"; printf 'name\tformat\tsources_png_bytes\tktx2_bytes\tbundle_bytes\tbuild_seconds\ttc_runs\n' > "$S/measure.tsv"
mkdev() {  # NAME [EXTRA make_developer_dir ARGS]
  local n=$1; shift; rm -rf "$S/$n"
  python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$BUNDLE" --out "$S/$n" --standins --viraptor "$INIX_VIRAPTOR_ACTOOL" --rcodesign "$INIX_RCODESIGN" --xcode-sdks "$XCODE_SDKS" "$@" > /dev/null
}
tcruns() { grep -c 'TextureConverter' "$S/logs/tc-cmds.jsonl"; }
build() {  # NAME DEV PLATFORM DEPLOYMENT [metal_pif args...]; keeps the derived data of NAME (an incremental build reuses it)
  local n=$1 dev=$2 plat=$3 dep=$4; shift 4
  python3 -I "$H/metal_pif.py" --main "$X/main.swift" --metal "$X/Shaders.metal" --platform "$plat" --deployment "$dep" --sdk-manifest "$BUNDLE/swift-sdk.json" --out "$S/p-$n" --host-swift-bin "$HOSTBIN" "$@" || return 99
  (cd "$S" && XCODE_EXTRA_PLATFORM_FOLDERS="$dev/Platforms" DEVELOPER_DIR="$dev" PATH="$dev/usr/bin:$HOSTBIN:$PATH" INIX_METAL_LOG="$S/logs/tc-cmds.jsonl" \
    systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 timeout 1500 nice -n19 \
    "$SWBUILD" build --target MetalApp --buildParametersFile "$S/p-$n/params.json" --derivedDataPath "$S/dd-$n" "$S/p-$n/pif.json") > "$S/logs/$n.log" 2>&1
}
app() { echo "$S/dd-$1/Products/$2/MetalApp.app"; }  # NAME PRODUCTDIR
check() {  # NAME APPRESDIR FORMAT FLAGS SRC...: every SRC has a KTX2 with the layout of the format that equals a direct stand-in run
  local n=$1 res=$2 fmt=$3 flags=$4; shift 4; local ok=1 s b
  for s in "$@"; do
    b=$(basename "${s%.*}")
    [ -s "$res/$b.ktx2" ] || { echo "$n: $b.ktx2 missing"; ok=0; continue; }
    # shellcheck disable=SC2086
    env INIX_METAL_LOG="$S/logs/tc-cmds.jsonl" "$S/dev/usr/bin/TextureConverter" --compression_format="$fmt" $flags --output="$S/direct-$n-$b.ktx2" "$s" > /dev/null 2>&1
    cmp -s "$res/$b.ktx2" "$S/direct-$n-$b.ktx2" || { echo "$n: $b.ktx2 differs from the direct stand-in run"; ok=0; }  # byte equal: the stand-in sets the premultiplied bit itself (4.INIX-428)
    python3 -I -c "
import sys; sys.path.insert(0, '$R/scripts/metal-wine'); import texture as T
k = T.ktx2(open('$res/$b.ktx2', 'rb').read()); p = T.check_layout(k)
sys.exit(0 if not p and T.BLOCK[k['vk']][3] == '$fmt' else 'layout %s %s' % (k['vk'], p))" || { echo "$n: $b.ktx2 layout"; ok=0; }
  done
  [ "$ok" = 1 ] && echo "$n ktx2 ok" || { echo "$n ktx2 FAILED"; rc=1; }
}
mkdev dev
SRC=("$F/odd.png" "$F/swatch.png"); TEX=(); for s in "${SRC[@]}"; do TEX+=(--texture "$s"); done
png=$(cat "${SRC[@]}" | wc -c)
# baseline: no textures
t0=$(date +%s.%N); build base "$S/dev" ios 17.0; brc=$?; t=$(echo "$(date +%s.%N) - $t0" | bc | cut -c1-5)
[ "$brc" -eq 0 ] && echo "base build rc=0 in $t s" || { echo "base build FAILED"; rc=1; }
printf 'base\t-\t0\t0\t%s\t%s\t0\n' "$(du -sb "$(app base Debug-iphoneos)" | cut -f1)" "$t" >> "$S/measure.tsv"
# one build per format, iOS
for fmt in BC1 BC7 ASTC4x4 ASTC6x6 ASTC8x8 ETC2_RGB8; do
  n=f-$fmt; r0=$(tcruns); t0=$(date +%s.%N); fl=""; [ "$fmt" = BC7 ] && fl="--compressor=ISPC"  # NVTT's BC7 fails on swatch.png (exit 3), see neg-bc7-nvtt
  build "$n" "$S/dev" ios 17.0 "${TEX[@]}" --setting TEXTURE_FORMAT="$fmt" --texture-flags="$fl"; brc=$?
  t=$(echo "$(date +%s.%N) - $t0" | bc | cut -c1-5); runs=$(( $(tcruns) - r0 )); echo "$n build rc=$brc in $t s, $runs TextureConverter runs"
  if [ "$brc" -ne 0 ]; then echo "$n BUILD FAILED"; rc=1; continue; fi
  res=$(app "$n" Debug-iphoneos); check "$n" "$res" "$fmt" "$fl" "${SRC[@]}"
  grep -q 'Convert textures' "$S/logs/$n.log" && echo "$n phase ran" || { echo "$n PHASE MISSING"; rc=1; }
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$n" "$fmt" "$png" "$(cat "$res"/*.ktx2 | wc -c)" "$(du -sb "$(app "$n" Debug-iphoneos)" | cut -f1)" "$t" "$runs" >> "$S/measure.tsv"
done
# incremental: unchanged -> no tool run; changed source -> runs again; changed format -> runs again
n=f-BC7; r0=$(tcruns); build "$n" "$S/dev" ios 17.0 "${TEX[@]}" --setting TEXTURE_FORMAT=BC7 --texture-flags=--compressor=ISPC; r1=$(tcruns)
[ "$r1" -eq "$r0" ] && echo "incremental-unchanged ok (no TextureConverter run)" || { echo "incremental-unchanged FAILED ($((r1 - r0)) runs)"; rc=1; }
mkdir -p "$S/chg"; cp "$F/odd.png" "$S/chg/odd.png"; cp "$F/swatch.png" "$S/chg/swatch.png"
build inc "$S/dev" ios 17.0 --texture "$S/chg/odd.png" --setting TEXTURE_FORMAT=BC7; r0=$(tcruns)
python3 -I -c "
import sys; sys.path.insert(0, '$R/scripts/metal-wine'); import texture as T
open('$S/chg/odd.png', 'wb').write(T.png(100, 75, lambda x, y: (x * 2, y * 3, x + y + 9), alpha=False))"
cp "$(app inc Debug-iphoneos)/odd.ktx2" "$S/chg/before.ktx2"
build inc "$S/dev" ios 17.0 --texture "$S/chg/odd.png" --setting TEXTURE_FORMAT=BC7; r1=$(tcruns)
if [ "$r1" -gt "$r0" ] && ! cmp -s "$(app inc Debug-iphoneos)/odd.ktx2" "$S/chg/before.ktx2"; then echo "incremental-source ok (tool ran, output changed)"; else echo "incremental-source FAILED"; rc=1; fi
build inc "$S/dev" ios 17.0 --texture "$S/chg/odd.png" --setting TEXTURE_FORMAT=ASTC6x6; r2=$(tcruns)
if [ "$r2" -gt "$r1" ] && python3 -I -c "
import sys; sys.path.insert(0, '$R/scripts/metal-wine'); import texture as T
sys.exit(0 if T.ktx2(open('$(app inc Debug-iphoneos)/odd.ktx2', 'rb').read())['vk'] == 165 else 1)"; then echo "incremental-format ok (BC7 to ASTC6x6)"; else echo "incremental-format FAILED"; rc=1; fi
# options through TEXTURE_FLAGS
build flags "$S/dev" ios 17.0 --texture "$F/odd.png" --setting TEXTURE_FORMAT=BC1 --texture-flags="--max_mipmaps=1 --disable_annotation"; brc=$?
if [ "$brc" -eq 0 ] && python3 -I -c "
import sys; sys.path.insert(0, '$R/scripts/metal-wine'); import texture as T
k = T.ktx2(open('$(app flags Debug-iphoneos)/odd.ktx2', 'rb').read()); sys.exit(0 if k['levels'] == 1 and not T.check_layout(k) else 1)"; then echo "flags ok (one mip level)"; else echo "flags FAILED"; rc=1; fi
# the default BC7 compressor (NVTT) exits 3 on swatch.png with no message: the build fails and no half-written file stays in the bundle
build neg-bc7-nvtt "$S/dev" ios 17.0 "${TEX[@]}" --setting TEXTURE_FORMAT=BC7; nrc=$?
if [ "$nrc" -ne 0 ] && grep -q "exit code 3" "$S/logs/neg-bc7-nvtt.log" && [ ! -s "$(app neg-bc7-nvtt Debug-iphoneos)/swatch.ktx2" ]; then echo "neg-bc7-nvtt ok (exit code 3, no swatch.ktx2)"; else echo "neg-bc7-nvtt FAILED"; rc=1; fi
# the other platforms
while read -r p dep dir res; do
  build "p-$p" "$S/dev" "$p" "$dep" --texture "$F/odd.png" --setting TEXTURE_FORMAT=ASTC6x6; brc=$?; echo "$p build rc=$brc"
  [ "$brc" -eq 0 ] && [ -s "$S/dd-p-$p/Products/$dir/MetalApp.app/$res/odd.ktx2" ] && echo "$p ktx2 ok ($res)" || { echo "$p ktx2 FAILED"; rc=1; }
done <<'L'
macos 14.0 Debug Contents/Resources
iossimulator 17.0 Debug-iphonesimulator .
tvos 17.0 Debug-appletvos .
visionos 26.0 Debug-xros .
L
# negatives: a pair the guard refuses fails the app build with the stand-in's message and leaves no ktx2; no stand-in fails clearly
build neg-guard "$S/dev" ios 17.0 --texture "$F/odd.png" --setting TEXTURE_FORMAT=ASTC4x4 --texture-flags="--compressor=STB"; nrc=$?
if [ "$nrc" -ne 0 ] && grep -q "compressor STB cannot write ASTC4x4" "$S/logs/neg-guard.log" && [ -z "$(find "$S/dd-neg-guard/Products" -name '*.ktx2' 2>/dev/null)" ]; then echo "neg-guard ok"; else echo "neg-guard FAILED"; rc=1; fi
mkdev dev-nostandin; rm "$S/dev-nostandin/usr/bin/TextureConverter"
build neg-nostandin "$S/dev-nostandin" ios 17.0 --texture "$F/odd.png"; nrc=$?
if [ "$nrc" -ne 0 ] && grep -q "TextureConverter" "$S/logs/neg-nostandin.log" && grep -qi "not found" "$S/logs/neg-nostandin.log" && [ -z "$(find "$S/dd-neg-nostandin/Products" -name '*.ktx2' 2>/dev/null)" ]; then echo "neg-nostandin ok"; else echo "neg-nostandin FAILED"; rc=1; fi
cat "$S/measure.tsv"; exit $rc
