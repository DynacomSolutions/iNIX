#!/bin/bash
# 4.INIX-428: macOS-side probes for the texture work, run by apple-tools-oracle.yml (mode texture-probe). Output goes to OUT_DIR as text, printed between markers by the workflow.
#   texture_probe_mac.sh FIXTURE_DIR OUT_DIR
# 1. flag: the alpha-premultiplied bit of the KTX2 data format descriptor against the length of the output file name (Apple's tool, native). The Wine build of the same tool shows 0 for names of up to 10 characters and 1 for longer ones.
# 2. strings: framework and tool binaries of Xcode that mention texture sets, with their texture related strings.
# 3. actool: a matrix of texture set Contents.json guesses and a control image set, for several platforms; Assets.car (if any) is listed with assetutil.
set -u
F=$1; O=$2; mkdir -p "$O/flag" "$O/strings" "$O/actool"; TC=$(xcrun --find TextureConverter)
# 1
: > "$O/flag/flag.txt"
for n in $(seq 1 24); do
  nm=$(printf 'a%.0s' $(seq "$n")); f="$O/flag/$nm.ktx2"
  "$TC" --compression_format=ASTC4x4 --output="$f" "$F/swatch.png" > /dev/null 2>&1; rc=$?
  off=$(od -An -tu4 -j48 -N4 "$f" | tr -d ' '); fl=$(od -An -tu1 -j$((off + 15)) -N1 "$f" | tr -d ' ')
  echo "name_len=$n output_path_len=${#f} rc=$rc flag=$fl" >> "$O/flag/flag.txt"; rm -f "$f"
done
for f in swatch odd; do for fmt in BC1 ASTC4x4; do
  "$TC" --compression_format=$fmt --output="$O/flag/x.ktx2" "$F/$f.png" > /dev/null 2>&1; off=$(od -An -tu4 -j48 -N4 "$O/flag/x.ktx2" | tr -d ' ')
  echo "$f $fmt flag=$(od -An -tu1 -j$((off + 15)) -N1 "$O/flag/x.ktx2" | tr -d ' ')" >> "$O/flag/flag.txt"
done; done
"$TC" --compression_format=ASTC4x4 --disable_multithreading --output="$O/flag/x.ktx2" "$F/swatch.png" > /dev/null 2>&1; off=$(od -An -tu4 -j48 -N4 "$O/flag/x.ktx2" | tr -d ' ')
echo "swatch ASTC4x4 single-thread flag=$(od -An -tu1 -j$((off + 15)) -N1 "$O/flag/x.ktx2" | tr -d ' ')" >> "$O/flag/flag.txt"; rm -f "$O/flag/x.ktx2"
# 2
X=$(dirname "$(dirname "$(xcode-select -p)")")
{ xcrun --find actool; find "$X" \( -ipath '*AssetCatalog*' -o -ipath '*CoreUI*' -o -ipath '*IBAssetCatalog*' \) -type f -perm +111 2>/dev/null | head -60; } > "$O/strings/candidates.txt"
while read -r f; do
  [ -f "$f" ] || continue
  if grep -q -a -i 'textureset' "$f" 2>/dev/null; then
    echo "=== $f"; strings -a "$f" | grep -i -E 'texture|mipmap|pixelformat|pixel-format|interpretation' | sort -u | head -400
  fi
done < "$O/strings/candidates.txt" > "$O/strings/texture-strings.txt"
# 2a. every short kebab-case or camel-case token of the asset catalogue framework (candidate values of texture-content-intent, texture-origin and pixel-format)
strings -a $X/Contents/Frameworks/AssetRuntime/AssetCatalogFoundation.framework/Versions/A/AssetCatalogFoundation | grep -E '^[a-zA-Z][a-zA-Z0-9]*(-[a-zA-Z0-9]+)*$' | awk 'length($0) <= 32 && !s[$0]++' > "$O/strings/tokens.txt"
# 2c. CoreUI and the asset framework: names of the texture interpretations
for f in $X/Contents/Developer/Platforms/MacOSX.platform/System/AssetRuntime/System/Library/PrivateFrameworks/CoreUI.framework/Versions/A/CoreUI $X/Contents/Frameworks/AssetRuntime/AssetCatalogFoundation.framework/Versions/A/AssetCatalogFoundation; do
  echo "=== $f"; strings -a "$f" | grep -E -i 'premultiplied|non-?color|normal map|data \(|color \(|unorm|snorm|BC[1-7]|ASTC|ETC2|EAC|^Texture ' | awk '!s[$0]++' | head -120
done > "$O/strings/interpretations.txt"
# 2b. cstring pool context around the texture set keys (the values of a key sit next to it)
AF=$X/Contents/Frameworks/AssetRuntime/AssetCatalogFoundation.framework/Versions/A/AssetCatalogFoundation
strings -a "$AF" > "$O/strings/acf-all.txt"
for k in texture-content-intent texture-origin pixel-format mipmap-level texture-set cubetextureset mipmapset; do
  echo "=== context of $k"; grep -n -x -F -m1 -- "$k" "$O/strings/acf-all.txt" | cut -d: -f1 | while read -r n; do sed -n "$((n > 40 ? n - 40 : 1)),$((n + 40))p" "$O/strings/acf-all.txt"; done
done > "$O/strings/context.txt"
rm -f "$O/strings/acf-all.txt"
# 3
A=$O/actool; mkdir -p "$A/in"
mkset() {  # NAME EXT JSON: a catalogue with one set called Wall
  local d="$A/in/$1/X.xcassets"; mkdir -p "$d/Wall.$2"; echo '{"info":{"author":"xcode","version":1}}' > "$d/Contents.json"
  cp "$F/swatch.png" "$F/odd.png" "$d/Wall.$2/"; printf '%s\n' "$3" > "$d/Wall.$2/Contents.json"
}
I='"info":{"author":"xcode","version":1}'
mkset control-image imageset "{$I,\"images\":[{\"idiom\":\"universal\",\"filename\":\"swatch.png\",\"scale\":\"1x\"}]}"
mkset bogus bogusset "{$I,\"images\":[{\"idiom\":\"universal\",\"filename\":\"swatch.png\"}]}"
mkset t-empty textureset "{$I}"
mkset t-textures textureset "{$I,\"textures\":[{\"idiom\":\"universal\",\"filename\":\"swatch.png\"}]}"
mkset t-images textureset "{$I,\"images\":[{\"idiom\":\"universal\",\"filename\":\"swatch.png\"}]}"
mkset t-data textureset "{$I,\"data\":[{\"idiom\":\"universal\",\"filename\":\"swatch.png\"}]}"
mkset t-props textureset "{$I,\"properties\":{\"interpretation\":\"data\",\"mipmaps\":\"automatic\",\"pixelFormat\":\"bc7\"},\"textures\":[{\"idiom\":\"universal\",\"filename\":\"swatch.png\"}]}"
mkset t-mips textureset "{$I,\"textures\":[{\"idiom\":\"universal\",\"filename\":\"odd.png\",\"mipmap-level\":\"base\"},{\"idiom\":\"universal\",\"filename\":\"swatch.png\",\"mipmap-level\":\"1\"}]}"
mkms() {  # NAME MIPMAPSET-JSON TEXTURESET-JSON: a texture set with one mipmap set child
  local d="$A/in/$1/X.xcassets"; mkdir -p "$d/Wall.textureset/Wall.mipmapset"; echo '{"info":{"author":"xcode","version":1}}' > "$d/Contents.json"
  cp "$F/swatch.png" "$F/odd.png" "$d/Wall.textureset/Wall.mipmapset/"; printf '%s\n' "$2" > "$d/Wall.textureset/Wall.mipmapset/Contents.json"; printf '%s\n' "$3" > "$d/Wall.textureset/Contents.json"
}
L='"levels":[{"filename":"odd.png","mipmap-level":"base"},{"filename":"swatch.png","mipmap-level":"1"}]'
mkms m-levels "{$I,$L}" "{$I,\"textures\":[{\"idiom\":\"universal\",\"filename\":\"Wall.mipmapset\"}]}"
mkms m-images "{$I,\"images\":[{\"filename\":\"odd.png\",\"mipmap-level\":\"base\"}]}" "{$I,\"textures\":[{\"idiom\":\"universal\",\"filename\":\"Wall.mipmapset\"}]}"
mkms m-props "{$I,\"images\":[{\"filename\":\"odd.png\",\"mipmap-level\":\"base\"}]}" "{$I,\"properties\":{\"texture-content-intent\":\"color\",\"texture-origin\":\"top-left\",\"pixel-format\":\"bgra8Unorm\"},\"textures\":[{\"idiom\":\"universal\",\"filename\":\"Wall.mipmapset\"}]}"
mkms m-noname "{$I,\"images\":[{\"filename\":\"odd.png\",\"mipmap-level\":\"base\"}]}" "{$I,\"textures\":[{\"idiom\":\"universal\"}]}"
# a proper mip chain (50 by 37 is half of odd.png) and the value spellings: one texture set per value, the property under "properties" of the texture set
sips -z 37 50 "$F/odd.png" --out "$A/half.png" > /dev/null 2>&1
mkmc() {  # NAME PROPS-JSON LEVEL1VALUE [TEXTURE-ENTRY-EXTRA]: odd.png as base, half.png as the next level
  local d="$A/in/$1/X.xcassets"; mkdir -p "$d/Wall.textureset/Wall.mipmapset"; echo '{"info":{"author":"xcode","version":1}}' > "$d/Contents.json"
  cp "$F/odd.png" "$A/half.png" "$d/Wall.textureset/Wall.mipmapset/"
  printf '%s\n' "{$I,\"levels\":[{\"filename\":\"odd.png\",\"mipmap-level\":\"base\"},{\"filename\":\"half.png\",\"mipmap-level\":\"$3\"}]}" > "$d/Wall.textureset/Wall.mipmapset/Contents.json"
  printf '%s\n' "{$I,$2\"textures\":[{\"idiom\":\"universal\",\"filename\":\"Wall.mipmapset\"${4:-}}]}" > "$d/Wall.textureset/Contents.json"
}
mkmc v-level-1 "" "mipmap-level-1"
for key in interpretation; do for v in color data; do mkmc "w-$key-$v" "\"properties\":{\"$key\":\"$v\"}," mipmap-level-1; done; done
# pixel-format spellings as strings, in the texture entry and in the properties
for v in rgba8Unorm RGBA8Unorm "RGBA8 Unorm" RGBA8Unorm_sRGB bgra8Unorm bc7 BC7_RGBAUnorm BC7 bc1 BC1_RGBA astc4x4 ASTC_4x4_LDR r8Unorm; do
  k=$(echo "$v" | tr -c 'A-Za-z0-9\n' '_')
  mkmc "x-pixel-entry-$k" "" mipmap-level-1 ",\"pixel-format\":\"$v\""
  mkmc "x-pixel-prop-$k" "\"properties\":{\"pixel-format\":\"$v\"}," mipmap-level-1
done
# compressed files from Apple's own TextureConverter as the mip levels: ktx, ktx2 and dds containers
for fmt in BC7 BC1 ASTC4x4; do for ext in ktx ktx2 dds; do
  "$TC" --compression_format=$fmt --compressor=$( [ $fmt = BC7 ] && echo ISPC || echo Auto ) --max_mipmaps=1 --file_format=$(echo $ext | tr a-z A-Z) --output="$A/c-$fmt.$ext" "$F/odd.png" > "$A/c-$fmt-$ext.log" 2>&1
  d="$A/in/y-$fmt-$ext/X.xcassets"; mkdir -p "$d/Wall.textureset/Wall.mipmapset"; echo '{"info":{"author":"xcode","version":1}}' > "$d/Contents.json"
  cp "$A/c-$fmt.$ext" "$d/Wall.textureset/Wall.mipmapset/odd.$ext" 2>/dev/null
  printf '%s\n' "{$I,\"levels\":[{\"filename\":\"odd.$ext\",\"mipmap-level\":\"base\"}]}" > "$d/Wall.textureset/Wall.mipmapset/Contents.json"
  printf '%s\n' "{$I,\"textures\":[{\"idiom\":\"universal\",\"filename\":\"Wall.mipmapset\"}]}" > "$d/Wall.textureset/Contents.json"
done; done
mkset t-direct-level textureset "{$I,\"textures\":[{\"idiom\":\"universal\",\"filename\":\"odd.png\",\"mipmap-level\":\"base\"}]}"
mkset t-props-kebab textureset "{$I,\"properties\":{\"texture-content-intent\":\"color\",\"texture-origin\":\"top-left\",\"pixel-format\":\"bgra8Unorm\"},\"textures\":[{\"idiom\":\"universal\",\"filename\":\"odd.png\",\"mipmap-level\":\"base\"}]}"
: > "$A/matrix.txt"
for g in "$A"/in/*; do
  n=$(basename "$g"); PLATS="iphoneos macosx appletvos watchos xros"; case $n in v-*|w-*|x-*|y-*) PLATS="iphoneos macosx";; esac
  for plat in $PLATS; do
    d="$A/out/$n-$plat"; mkdir -p "$d"
    xcrun actool --output-format human-readable-text --notices --warnings --errors --platform $plat --minimum-deployment-target 17.0 --compile "$d" --output-partial-info-plist "$d/p.plist" "$g/X.xcassets" > "$d/actool.log" 2>&1; rc=$?
    car=no; [ -f "$d/Assets.car" ] && { car=yes; xcrun assetutil --info "$d/Assets.car" > "$d/info.json" 2>&1; }
    echo "$n $plat rc=$rc car=$car" >> "$A/matrix.txt"
  done
done
