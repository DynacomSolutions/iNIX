#!/bin/bash
# 4.INIX-428: does Apple's actool run TextureConverter when it compiles a texture set, and are its ASTC renditions the same bytes as TextureConverter's? Run by apple-tools-oracle.yml (mode texture-trace).
#   texture_actool_trace_mac.sh FIXTURE_DIR OUT_DIR
# 1. strings of the asset frameworks that mention TextureConverter or the ASTC encoders; 2. actool on a texture set (odd.png, a 50 by 37 half.png as level 1) while `ps` is polled every 20 ms for a TextureConverter process;
# 3. TextureConverter ASTC4x4 and ASTC6x6 of the same files, so the level data can be compared with the ASTC renditions in Assets.car offline; 4. the same actool run for every platform, to see which ones get ASTC.
set -u
F=$1; O=$2; mkdir -p "$O"; TC=$(xcrun --find TextureConverter); X=$(dirname "$(dirname "$(xcode-select -p)")")
for f in $X/Contents/Frameworks/AssetRuntime/AssetCatalogFoundation.framework/Versions/A/AssetCatalogFoundation $X/Contents/Developer/Platforms/MacOSX.platform/System/AssetRuntime/System/Library/PrivateFrameworks/CoreUI.framework/Versions/A/CoreUI $X/Contents/Developer/usr/bin/actool; do
  echo "=== $f"; strings -a "$f" | grep -i -E 'TextureConverter|astcenc|libastc|ARMASTC|texturetool|TexturesInCARFiles|APPLE1|GPUFamily|graphics-class|graphicsclass' | awk '!s[$0]++' | head -80
done > "$O/strings.txt"
A=$O/in/X.xcassets; mkdir -p "$A/Wall.textureset/Wall.mipmapset"; echo '{"info":{"author":"xcode","version":1}}' > "$A/Contents.json"
sips -z 37 50 "$F/odd.png" --out "$O/half.png" > /dev/null 2>&1; cp "$F/odd.png" "$O/half.png" "$A/Wall.textureset/Wall.mipmapset/"
I='"info":{"author":"xcode","version":1}'
echo "{$I,\"levels\":[{\"filename\":\"odd.png\",\"mipmap-level\":\"base\"},{\"filename\":\"half.png\",\"mipmap-level\":\"mipmap-level-1\"}]}" > "$A/Wall.textureset/Wall.mipmapset/Contents.json"
echo "{$I,\"textures\":[{\"idiom\":\"universal\",\"filename\":\"Wall.mipmapset\"}]}" > "$A/Wall.textureset/Contents.json"
: > "$O/ps.txt"
for plat in iphoneos macosx appletvos xros watchos; do
  d=$O/out-$plat; mkdir -p "$d"
  xcrun actool --output-format human-readable-text --notices --warnings --errors --platform $plat --minimum-deployment-target 17.0 --compile "$d" --output-partial-info-plist "$d/p.plist" "$O/in/X.xcassets" > "$d/actool.log" 2>&1 &
  pid=$!
  while kill -0 $pid 2> /dev/null; do ps -axo pid,ppid,command | grep -i -E 'textureconv|astc|texturetool|swift-frontend|actool|AssetCatalog' | grep -v grep | sed "s/^/$plat /" >> "$O/ps.txt"; sleep 0.02; done
  xcrun assetutil --info "$d/Assets.car" > "$d/info.json" 2>&1
done
sort -u -k2 "$O/ps.txt" | cut -c1-260 > "$O/ps-unique.txt"
mkdir -p "$O/tc"
for fmt in ASTC4x4 ASTC6x6 ASTC8x8; do for img in odd half; do
  f=$O/in/X.xcassets/Wall.textureset/Wall.mipmapset/$img.png
  "$TC" --compression_format=$fmt --max_mipmaps=1 --output="$O/tc/$img-$fmt.ktx2" "$f" > "$O/tc/$img-$fmt.log" 2>&1
  "$TC" --compression_format=$fmt --max_mipmaps=1 --srgb_format --gamma_in=sRGB --gamma_out=sRGB --output="$O/tc/$img-$fmt-srgb.ktx2" "$f" > "$O/tc/$img-$fmt-srgb.log" 2>&1
done; done
