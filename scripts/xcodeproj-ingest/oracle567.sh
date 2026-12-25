#!/bin/bash
# 3.INIX-567 Mac oracle (xcodebuild-oracle workflow, suite watch567, Xcode 26 and Xcode 27 runners). Only our own fixtures are built.
#   A. devfam: examples/xcodeproj-devfam (one app target) for every SDK, unsigned, with the default TARGETED_DEVICE_FAMILY and with "1,2,3,4,6,7":
#      the UIDeviceFamily Xcode writes, the default setting, and the SDK's DeviceFamilies.
#   B. adhoc: CODE_SIGN_IDENTITY=- device builds of the same app (Debug and Release, base entitlements injected or not) and of examples/xcodeproj-watch:
#      which ones Xcode refuses and with what message.
#   C. lipo: `lipo -extract` over the scripts/xcodeproj-ingest/probes567.py inputs (input order unlike cctools order, and an i386 slice).
#   D. assets: examples/xcodeproj-watch-assets (the watch fixture with the corpus template catalogues) for the watchOS simulator, unsigned: the bundle
#      tree, Info.plist files, Swift Build's actool command lines and every actool output file; and actool run with Alamofire's command lines.
#   E. ib: examples/xcodeproj-watch-ib (the watch fixture with a five-page WatchKit storyboard, the shape of Kingfisher-watchOS-Demo's) for the watchOS
#      simulator and device, unsigned: the bundle tree with every file of the app and the extension (gzip, base64) and the ibtool command lines.
#   F. the XCODE_VERSION_* settings Xcode computes, and DevFam for the watchOS simulator with WATCHOS_DEPLOYMENT_TARGET 3.0 (below the SDK's range) and with
#      a deployment target chosen through $(XCODE_VERSION_MAJOR), the form of Alamofire's project.
#   G. lipo -create and -thin (CreateUniversalBinary; the macOS lab) over probes567.py thin inputs, and -remove for the record.
#   oracle567.sh OUT
set -u
out=$1; mkdir -p "$out"; w=$(mktemp -d)
xcodebuild -version > "$out/xcodebuild-version.txt"
unsigned=(CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY=)
arch_of() { [ "$1" = watchos ] && echo arm64_32 || echo arm64; }
tree() {  # tree APP: one line per path, sha256 and size for files
  (cd "$1" && find . -print | sort | while IFS= read -r f; do
     if [ -L "$f" ]; then echo "L $f -> $(readlink "$f")"; elif [ -d "$f" ]; then echo "D $f"; else echo "F $f $(shasum -a 256 "$f" | cut -c1-64) $(stat -f %z "$f")"; fi
   done)
}
xb() {  # xb NAME PROJECT TARGET SDK CONFIG ARGS...: build, keep rc and diagnostics; prints the product directory
  n=$1; p=$2; t=$3; s=$4; c=$5; shift 5
  xcodebuild -project "$p" -target "$t" -sdk "$s" -configuration "$c" -arch "$(arch_of "$s")" "$@" SYMROOT="$w/$n/build" OBJROOT="$w/$n/obj" build > "$w/$n.log" 2>&1
  echo "rc=$?" > "$out/$n-rc.txt"
  grep -E 'warning:|error:' "$w/$n.log" | sed "s#$w#\$W#g; s#$PWD#\$SRC#g" | sort -u > "$out/$n-diagnostics.txt"
}

# A. device families
fx=examples/xcodeproj-devfam/DevFam.xcodeproj
for sdk in iphoneos iphonesimulator appletvos appletvsimulator watchos watchsimulator xros xrsimulator macosx; do
  sp=$(xcrun --sdk $sdk --show-sdk-path)
  plutil -extract SupportedTargets json -o "$out/sdk-$sdk-SupportedTargets.json" "$sp/SDKSettings.plist" 2>/dev/null
  xcodebuild -project $fx -target DevFam -sdk $sdk -showBuildSettings 2>/dev/null | grep -E '^ *TARGETED_DEVICE_FAMILY = ' > "$out/devfam-$sdk-default-setting.txt"
  for tdf in default all; do
    n=devfam-$sdk-$tdf; extra=(); [ $tdf = all ] && extra=(TARGETED_DEVICE_FAMILY=1,2,3,4,6,7)
    xb $n $fx DevFam $sdk Debug "${unsigned[@]}" ${extra[@]+"${extra[@]}"}  # bash 3.2: an empty array is unbound under set -u
    app=$(ls -d "$w/$n"/build/Debug*/DevFam.app 2>/dev/null | head -1)
    [ -n "$app" ] || { tail -n 30 "$w/$n.log" > "$out/$n-log-tail.txt"; continue; }
    ip="$app/Info.plist"; [ $sdk = macosx ] && ip="$app/Contents/Info.plist"
    plutil -convert json -o "$out/$n-Info.json" "$ip"
  done
done

# B. ad hoc device builds
for sdk in iphoneos appletvos watchos xros macosx; do
  for c in Debug Release; do
    xb adhoc-devfam-$sdk-$c $fx DevFam $sdk $c CODE_SIGN_IDENTITY=-
    xb adhoc-devfam-$sdk-$c-noinject $fx DevFam $sdk $c CODE_SIGN_IDENTITY=- CODE_SIGN_INJECT_BASE_ENTITLEMENTS=NO
  done
done
for c in Debug Release; do
  xb adhoc-watch-watchos-$c examples/xcodeproj-watch/Watch.xcodeproj WatchApp watchos $c CODE_SIGN_IDENTITY=-
  xb adhoc-watch-watchos-$c-noinject examples/xcodeproj-watch/Watch.xcodeproj WatchApp watchos $c CODE_SIGN_IDENTITY=- CODE_SIGN_INJECT_BASE_ENTITLEMENTS=NO
done
for f in "$w"/adhoc-*/build/*/*.app; do
  [ -d "$f" ] || continue; n=$(echo "$f" | sed "s#$w/##; s#/build/.*##")
  codesign -d --entitlements - --xml "$f" > "$out/$n-entitlements.plist" 2>/dev/null
done

# C. lipo -extract over inputs that tell input order from cctools order, and with an i386 slice
wk="$(xcrun --sdk watchsimulator --show-sdk-path)/Library/Application Support/WatchKit/WK"
python3 -I scripts/xcodeproj-ingest/probes567.py lipo-inputs "$wk" "$w/lipo" && (cd "$w/lipo" && shasum -a 256 *) > "$out/lipo567-inputs.txt"
python3 -I scripts/xcodeproj-ingest/probes567.py lipo-probes | while read -r in set; do
  o="$w/lipo-$in-$set"; lipo "$w/lipo/$in" -output "$o" $(echo "$set" | tr , '\n' | sed 's/^/-extract /') > "$out/lipo567-$in-$set.txt" 2>&1
  { echo "rc=$?"; [ -f "$o" ] && { shasum -a 256 "$o"; lipo -detailed_info "$o"; }; } >> "$out/lipo567-$in-$set.txt" 2>&1
done

# D. the watch fixture with the corpus template catalogues, and actool with Alamofire's own command lines
for sdk in watchsimulator watchos; do
  n=assets-$sdk; xb $n examples/xcodeproj-watch-assets/WatchAssets.xcodeproj WatchApp $sdk Debug "${unsigned[@]}"
  grep -E -A3 '^(CompileAssetCatalog|CompileAssetCatalogVariant|GenerateAssetSymbols|LinkAssetCatalog|ProcessInfoPlistFile) ' "$w/$n.log" | sed "s#$w#\$W#g; s#$PWD#\$SRC#g" > "$out/$n-commands.txt"
  app=$(ls -d "$w/$n"/build/Debug-$sdk/WatchApp.app 2>/dev/null | head -1)
  [ -n "$app" ] || { tail -n 40 "$w/$n.log" > "$out/$n-log-tail.txt"; continue; }
  tree "$app" > "$out/$n-files.txt"
  plutil -convert json -o "$out/$n-Info.json" "$app/Info.plist"; plutil -convert json -o "$out/$n-ext-Info.json" "$app/PlugIns/WatchExt.appex/Info.plist"
  (cd "$w/$n/obj" && find . -type f \( -name 'assetcatalog_*' -o -name 'GeneratedAssetSymbols*' \) | sort | while IFS= read -r f; do
     echo "== $f $(shasum -a 256 "$f" | cut -c1-64)"; gzip -9n < "$f" | base64; done) > "$out/$n-actool-outputs.txt"
done
cat=$w/alamo; python3 -I scripts/xcodeproj-ingest/probes567.py catalogues "$cat"
for form in symbols thinned; do
  o=$w/alamo-$form; mkdir -p "$o/out" "$o/DerivedSources"
  args=(--compile "$o/out" --output-format human-readable-text --notices --warnings --export-dependency-info "$o/assetcatalog_dependencies"
        --output-partial-info-plist "$o/assetcatalog_generated_info.plist" --target-device watch --enable-on-demand-resources NO --development-region en
        --complication Complication --minimum-deployment-target 6.0 --platform watchsimulator)
  [ $form = symbols ] && args+=(--bundle-identifier org.alamofire.watchOS-Example.watchkitapp.watchkitextension --generate-swift-asset-symbol-extensions NO
        --generate-swift-asset-symbols "$o/DerivedSources/GeneratedAssetSymbols.swift" --generate-objc-asset-symbols "$o/DerivedSources/GeneratedAssetSymbols.h"
        --generate-asset-symbol-index "$o/DerivedSources/GeneratedAssetSymbols-Index.plist")
  (cd "$cat/ext" && xcrun actool "Preview Assets.xcassets" Assets.xcassets "${args[@]}" > "$o/stdout.txt" 2>&1; echo "rc=$?" >> "$o/stdout.txt")
  (cd "$o" && find . -type f | sort | while IFS= read -r f; do echo "== $f $(shasum -a 256 "$f" | cut -c1-64)"; gzip -9n < "$f" | base64; done) | sed "s#$w#\$W#g" > "$out/alamo-$form-outputs.txt"
done

# E. the watch fixture with a WatchKit storyboard
for sdk in watchsimulator watchos; do
  n=ib-$sdk; xb $n examples/xcodeproj-watch-ib/WatchIB.xcodeproj WatchApp $sdk Debug "${unsigned[@]}"
  grep -E -A3 '^(CompileStoryboard|LinkStoryboards|ProcessInfoPlistFile) ' "$w/$n.log" | sed "s#$w#\$W#g; s#$PWD#\$SRC#g" > "$out/$n-commands.txt"
  app=$(ls -d "$w/$n"/build/Debug-$sdk/WatchApp.app 2>/dev/null | head -1)
  [ -n "$app" ] || { tail -n 40 "$w/$n.log" > "$out/$n-log-tail.txt"; continue; }
  tree "$app" > "$out/$n-files.txt"
  plutil -convert json -o "$out/$n-Info.json" "$app/Info.plist"; plutil -convert json -o "$out/$n-ext-Info.json" "$app/PlugIns/WatchExt.appex/Info.plist"
  (cd "$app" && find . -type f ! -name WatchApp ! -name WK ! -name WatchExt | sort | while IFS= read -r f; do
     echo "== $f $(shasum -a 256 "$f" | cut -c1-64)"; gzip -9n < "$f" | base64; done) > "$out/$n-bundle-files.txt"
  (cd "$w/$n/obj" && find . -path '*Base.lproj*' -type f | sort | while IFS= read -r f; do
     echo "== $f $(shasum -a 256 "$f" | cut -c1-64)"; gzip -9n < "$f" | base64; done) > "$out/$n-ibtool-outputs.txt"
done

# F. the Xcode version settings, and a watchOS deployment target below the SDK's range or picked through $(XCODE_VERSION_MAJOR) (Alamofire's form)
xcodebuild -project $fx -target DevFam -sdk watchsimulator -showBuildSettings 2>/dev/null | grep -E '^ *(XCODE_VERSION_MAJOR|XCODE_VERSION_MINOR|XCODE_VERSION_ACTUAL|XCODE_PRODUCT_BUILD_VERSION) = ' > "$out/xcode-version-settings.txt"
dtx=('WATCHOS_DEPLOYMENT_TARGET=$(DT567_$(XCODE_VERSION_MAJOR))' DT567_2600=10.0 DT567_2700=11.0)
for dt in dt-low dt-xcode; do  # not $n: xb sets n
  [ $dt = dt-low ] && set -- WATCHOS_DEPLOYMENT_TARGET=3.0 || set -- "${dtx[@]}"
  xb $dt-watchsimulator $fx DevFam watchsimulator Debug "${unsigned[@]}" "$@"
  app=$(ls -d "$w/$dt-watchsimulator"/build/Debug*/DevFam.app 2>/dev/null | head -1)
  if [ -n "$app" ]; then plutil -convert json -o "$out/$dt-watchsimulator-Info.json" "$app/Info.plist"; else tail -n 20 "$w/$dt-watchsimulator.log" > "$out/$dt-watchsimulator-log-tail.txt"; fi
done

# G. lipo -create (Swift Build's CreateUniversalBinary) and -thin over probes567.py thin inputs: WatchKit stub slices, macOS libXCTestSwiftSupport.dylib
#    slices, a header-only i386 executable and two MH_OBJECT files
dy="$(xcrun --sdk macosx --show-sdk-platform-path)/Developer/usr/lib/libXCTestSwiftSupport.dylib"
python3 -I scripts/xcodeproj-ingest/probes567.py lipo-thin-inputs "$wk" "$dy" "$w/lt" && (cd "$w/lt" && shasum -a 256 *) > "$out/lipo567c-inputs.txt"
python3 -I scripts/xcodeproj-ingest/probes567.py lipo-create-probes | while read -r pn ins; do
  o="$w/lc-$pn"; lipo -create $(echo "$ins" | tr , '\n' | sed "s#^#$w/lt/#") -output "$o" > "$out/lipo567c-create-$pn.txt" 2>&1
  { echo "rc=$?"; [ -f "$o" ] && { shasum -a 256 "$o"; lipo -detailed_info "$o"; }; } >> "$out/lipo567c-create-$pn.txt" 2>&1
done
python3 -I scripts/xcodeproj-ingest/probes567.py lipo-thin-probes | while read -r in arch; do
  o="$w/lthin-$in-$arch"; f="$w/lt/$in"; [ "$in" = dylib ] || f="$w/lipo/$in"
  lipo "$f" -thin "$arch" -output "$o" > "$out/lipo567c-thin-$in-$arch.txt" 2>&1
  { echo "rc=$?"; [ -f "$o" ] && shasum -a 256 "$o"; } >> "$out/lipo567c-thin-$in-$arch.txt" 2>&1
done
lipo "$w/lt/dylib" -remove x86_64 -output "$w/lremove" > "$out/lipo567c-remove.txt" 2>&1; { echo "rc=$?"; [ -f "$w/lremove" ] && shasum -a 256 "$w/lremove"; } >> "$out/lipo567c-remove.txt"

for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
