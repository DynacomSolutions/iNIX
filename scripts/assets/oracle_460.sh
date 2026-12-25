#!/bin/sh
# 7.INIX-460: compile the probe catalogues of make_oracle_460.py with actool for several platforms, and run Apple's TextureConverter ASTC encode and decode pairs.
#   [TEXTURE_GROUPS="name ..."] oracle_460.sh WORKDIR OUTDIR     (run on the macOS runner by actool-oracle.yml, scope texture460; the groups limit the catalogues)
# Output: OUTDIR/<catalogue>--<platform>[-variant]/{car/Assets.car,assetutil.json,actool.log,exit.txt,partial.plist}; OUTDIR/tc/*.ktx2 (TextureConverter files).
set -u
W="$1"; O="$2"; mkdir -p "$W" "$O"
xcodebuild -version > "$O/xcodebuild-version.txt"; xcrun actool --version > "$O/actool-version.txt" 2>&1; sw_vers > "$O/sw_vers.txt"
# shellcheck disable=SC2086
python3 scripts/assets/make_oracle_460.py "$W" ${TEXTURE_GROUPS:-} > "$O/names.txt"
# run CATALOGUE TAG PLATFORM MDT DEVICES...
run() {
  c="$1"; tag="$2"; plat="$3"; mdt="$4"; shift 4
  o="$O/$c--$tag"; mkdir -p "$o/car"; args=""
  for d in "$@"; do args="$args --target-device $d"; done
  rc=0; xcrun actool --compile "$o/car" --platform "$plat" --minimum-deployment-target "$mdt" $args --output-format human-readable-text --notices --warnings --errors --output-partial-info-plist "$o/partial.plist" "$W/$c.xcassets" > "$o/actool.log" 2>&1 || rc=$?
  echo "$rc" > "$o/exit.txt"
  if [ -f "$o/car/Assets.car" ]; then xcrun assetutil --info "$o/car/Assets.car" > "$o/assetutil.json" 2> "$o/assetutil.err" || true; fi
}
for c in $(cat "$O/names.txt"); do
  run "$c" iphoneos iphoneos 17.0 iphone ipad
  run "$c" macosx macosx 14.0 mac
  case "$c" in
    noise) run "$c" watchos watchos 10.0 watch; run "$c" appletvos appletvos 17.0 tv; run "$c" xros xros 1.0 vision; run "$c" iphonesimulator iphonesimulator 17.0 iphone ipad
           run "$c" iphoneos13 iphoneos 13.0 iphone ipad; run "$c" iphoneos26 iphoneos 26.0 iphone ipad; run "$c" iphone iphoneos 17.0 iphone; run "$c" ipad iphoneos 17.0 ipad ;;
    explicit|multi) run "$c" watchos watchos 10.0 watch; run "$c" appletvos appletvos 17.0 tv; run "$c" xros xros 1.0 vision ;;
    mixed) run "$c" watchos watchos 10.0 watch; run "$c" appletvos appletvos 17.0 tv; run "$c" xros xros 1.0 vision ;;
    sizes) run "$c" appletvos appletvos 17.0 tv; run "$c" xros xros 1.0 vision ;;
  esac
done
grep -L '^0$' "$O"/*/exit.txt | sed 's/^/non-zero exit: /' || true
ls -l "$O"/*/car/Assets.car
# TextureConverter: ASTC 4x4 encode and ARM decode of three inputs (a validation pair for the decoder in scripts/assets/astc.py)
T="$O/tc"; mkdir -p "$T"; TC="$(xcrun --find TextureConverter)"; "$TC" --version > "$T/version.txt" 2>&1 || true
for src in noise/N64o noise/N100a big/G128 probe/Grad photo/P200 photo/P200a photo/P256 chunks/C99x67 chunks/C200x300; do
  d="${src%%/*}"; n="${src##*/}"; f="$W/$d.xcassets/$n.textureset/$n.mipmapset/base.png"; [ -f "$f" ] || continue
  for v in plain srgb; do
    extra=""; [ "$v" = srgb ] && extra="--srgb_format"
    # shellcheck disable=SC2086
    "$TC" --compression_format=ASTC4x4 $extra --output="$T/$n-$v.ktx2" "$f" > "$T/$n-$v.log" 2>&1; echo "enc $n $v rc=$?" >> "$T/results.txt"
    "$TC" --mode=decompress --decompressor=ARM --decompression_format=RGBA8 --decompressed="$T/$n-$v-dec.ktx2" "$T/$n-$v.ktx2" > "$T/$n-$v-dec.log" 2>&1; echo "dec $n $v rc=$?" >> "$T/results.txt"
  done
  cp "$f" "$T/$n.png"
done
