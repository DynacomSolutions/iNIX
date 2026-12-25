#!/bin/bash
# 4.INIX-608: Xcode's actool as the oracle for the Maccy- and NetNewsWire-iOS-shaped catalogues of examples/asset-fixtures-608 (scripts/assets/make_fixtures_608.py; our own images).
# Runs via xctest-oracle.yml (script input) on Xcode 26 and 27; always exits 0. Each catalogue is compiled with Swift Build 6.4.1's actool options for its platform
# (scripts/assets/make_oracle_552.py: the CompileAssetCatalog run C and the GenerateAssetSymbols run S) at two deployment targets; every output file is printed base64 between markers
# (fetch with scripts/catalyst-lab/fetch_oracle.py RUN_ID DIR).
set +e
cd "$(dirname "$0")/../.." || exit 1
R="$PWD"; W="${RUNNER_TEMP:-/tmp}/inix608"; rm -rf "$W"; mkdir -p "$W/out"
echo "=== INIX-544 HOST"; sw_vers; uname -m; xcodebuild -version; xcrun actool --version | tr -d '\n' | head -c 600; echo
emit() { echo "=====BEGIN-FILE $1 $(shasum -a 256 "$2" | cut -c1-64) $(stat -f %z "$2")====="; base64 -b 100 < "$2"; echo "=====END-FILE $1====="; }
python3 -I scripts/assets/make_fixtures_608.py --inject-icc examples/asset-fixtures-608/m01-maccy.xcassets "$W/m05-icc.xcassets" "/System/Library/ColorSync/Profiles/sRGB Profile.icc"; shasum -a 256 "/System/Library/ColorSync/Profiles/sRGB Profile.icc"; ls -l "/System/Library/ColorSync/Profiles/sRGB Profile.icc"
for P in "$R"/examples/asset-fixtures-608/*.xcassets "$W/m05-icc.xcassets"; do
  N=$(basename "$P" .xcassets)
  case "$N" in
    m07*) PLATS="macosx"; MDTS="14.0 26.0"; DEV=(--target-device mac); EXT=YES; ACC=(--accent-color AccentColor) ;;
    m*) PLATS="macosx"; MDTS="14.0 26.0"; DEV=(--target-device mac); EXT=YES; ACC=() ;;
    i09*) PLATS="iphoneos"; MDTS="18.0 26.0"; DEV=(--target-device iphone --target-device ipad); EXT=NO; ACC=(--accent-color AccentColor) ;;
    i01*) PLATS="iphoneos iphonesimulator"; MDTS="18.0 26.0"; DEV=(--target-device iphone --target-device ipad); EXT=NO; ACC=(--accent-color AccentColor) ;;
    i05*|i07*) PLATS="iphoneos iphonesimulator"; MDTS="16.0 17.0"; DEV=(--target-device iphone --target-device ipad); EXT=NO; ACC=() ;;
    *) PLATS="iphoneos"; MDTS="18.0 26.0"; DEV=(--target-device iphone --target-device ipad); EXT=NO; ACC=() ;;
  esac
  for PL in $PLATS; do for M in $MDTS; do for RUN in C S; do
    T="$N-$PL-$M-$RUN"; O="$W/out/$T"; mkdir -p "$O/res"
    A=("$P" --compile "$O/res" --output-format human-readable-text --notices --warnings --export-dependency-info "$O/assetcatalog_dependencies"
       --output-partial-info-plist "$O/assetcatalog_generated_info.plist" --app-icon AppIcon "${ACC[@]}" --enable-on-demand-resources NO --development-region en "${DEV[@]}"
       --minimum-deployment-target "$M" --platform "$PL")
    [ "$RUN" = S ] && A+=(--bundle-identifier dev.inix.c608 --generate-swift-asset-symbol-extensions "$EXT" --generate-swift-asset-symbols "$O/GeneratedAssetSymbols.swift"
       --generate-objc-asset-symbols "$O/GeneratedAssetSymbols.h" --generate-asset-symbol-index "$O/GeneratedAssetSymbols-Index.plist")
    echo "=== INIX-608 ACTOOL $T"
    xcrun actool "${A[@]}" > "$O/stdout.txt" 2>&1; echo "exit $?"
    sed "s#$W#\$W#g; s#$R#\$R#g" "$O/stdout.txt" | head -c 3000; echo
    (cd "$O" && find . -type f ! -name stdout.txt | sort) | while read -r F; do G=${F#./}; emit "$T--${G//\//_}" "$O/$F"; done
  done; done; done
done
echo "=== INIX-608 END"
