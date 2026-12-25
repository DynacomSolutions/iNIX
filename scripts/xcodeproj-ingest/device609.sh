#!/bin/bash
# 3.INIX-609: build examples/xcodeproj-multi (MultiApp, its MultiExt widget extension and the MultiKit framework) for iOS devices on Linux and sign
# every bundle with the Dynacom Apple Distribution identity, one App Store profile per bundle ID, as Xcode does for a device build.
#   device609.sh OUT [CONFIG] [store]   CONFIG: Release (default) or Debug
# With `store`, the copy also gets what App Store validation asks of the fixture and has nothing to do with signing (altool, run 41165812088): the
# icon set of examples/swiftpm-resources, the four orientations, CFBundleDisplayName, and CURRENT_PROJECT_VERSION 1 and MARKETING_VERSION 1.0 on
# every target (the framework had none); the IPA is then OUT/MultiAppStore--ios.ipa.
# Bundle IDs: the app dev.inix.throwaway (profile DYNACOM_INIX_THROWAWAY_STORE), the extension dev.inix.throwaway.widget (DYNACOM_INIX_NESTED_WIDGET),
# the framework dev.inix.throwaway.multikit (no profile: Xcode signs a framework with the identity alone). These are the team's existing IDs; nothing
# is created or registered. Secrets come from ~/.secrets (DYNACOM_INIX_*) and are decoded under SEC (mode 0700, outside the repository), removed at
# the end. scripts/signing/provisioning_inputs.py writes SEC/pi/<bundle id>/inputs.json for patch 0019's per-bundle lookup of INIX_PROVISIONING_DIR.
# Env as e2e_real.sh: SWBUILD (with patches 0012, 0018 and 0019), DEV (make_developer_dir.py --standins output), BUNDLE, HOSTBIN, INIX_RCODESIGN,
# INIX_BITCODE_STRIP, INIX_VIRAPTOR_ACTOOL, XCODE_VERSION_PLIST. Results: OUT/MultiApp--ios.ipa (or MultiAppStore--ios.ipa; real signature and profiles: keep it out of the
# repository), OUT/build.log, OUT/products (the products folder). Exit 0 when the build succeeds.
set -u
OUT=$1; CFG=${2:-Release}; STORE=${3:-}
D=${D:-${INIX_DATA:-$HOME/.inix}}; SEC=${SEC:-${INIX_SECRETS_DIR:-$D/secrets}/inix-609}
H=$(cd "$(dirname "$0")" && pwd); R=$(cd "$H/../.." && pwd)
mkdir -p "$OUT" "$SEC"; chmod 700 "$SEC"; trap 'rm -rf "$SEC"' EXIT
python3 -I - "$SEC" <<'PY' || exit 99
import base64, os, sys
sec = sys.argv[1]; d = {}
for l in open(os.path.expanduser("~/.secrets"), encoding="utf-8"):
    k, _, v = l.rstrip("\n").partition("=")
    if k.startswith("DYNACOM_INIX_"): d[k] = v
def w(n, b): open(os.open(f"{sec}/{n}", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb").write(b)
w("id.p12", base64.b64decode(d["DYNACOM_INIX_APPLE_DISTRIBUTION_P12_BASE64"])); w("id.pw", d["DYNACOM_INIX_APPLE_DISTRIBUTION_P12_PASSWORD"].encode())
w("id.cer", base64.b64decode(d["DYNACOM_INIX_APPLE_DISTRIBUTION_CERT_BASE64"])); w("team", d["DYNACOM_INIX_APPLE_TEAM_ID"].encode())
w("app.mobileprovision", base64.b64decode(d["DYNACOM_INIX_THROWAWAY_STORE_PROFILE_BASE64"]))
w("widget.mobileprovision", base64.b64decode(d["DYNACOM_INIX_NESTED_WIDGET_PROFILE_BASE64"]))
PY
for p in "app dev.inix.throwaway" "widget dev.inix.throwaway.widget"; do
  set -- $p; python3 -I "$R/scripts/signing/provisioning_inputs.py" --profile "$SEC/$1.mobileprovision" --cert "$SEC/id.cer" --out "$SEC/pi/$2" > /dev/null || exit 98
  # to_pif.py overrides PROVISIONING_PROFILE_SPECIFIER for every target with "": the folder's bundle ID picks the profile, so patch 0012 must compare with ""
  python3 -I -c "import json,sys;f=sys.argv[1];j=json.load(open(f));j['profileSpecifier']='';json.dump(j,open(f,'w'),indent=1)" "$SEC/pi/$2/inputs.json"
done
cp "$SEC/pi/dev.inix.throwaway/inputs.json" "$SEC/pi/inputs.json"   # the identity, for the framework (no profile)
CSI=$(python3 -I -c "import json,sys;print(json.load(open(sys.argv[1]))['codeSignIdentity'])" "$SEC/pi/inputs.json")
# the fixture with the team's bundle IDs (longest first)
rm -rf "$OUT/fx"; cp -r "$R/examples/xcodeproj-multi" "$OUT/fx"
sed -i -e 's/org\.inix\.multi\.app\.ext;/dev.inix.throwaway.widget;/' -e 's/org\.inix\.multi\.app;/dev.inix.throwaway;/' -e 's/org\.inix\.multi\.kit;/dev.inix.throwaway.multikit;/' \
  "$OUT/fx/Multi.xcodeproj/project.pbxproj"
extra=(); name=MultiApp
if [ "$STORE" = store ]; then
  name=MultiAppStore; rm -rf "$OUT/fx/App/Assets.xcassets/AppIcon.appiconset"
  cp -r "$R/examples/swiftpm-resources/Sources/ResApp/Resources/Assets.xcassets/AppIcon.appiconset" "$OUT/fx/App/Assets.xcassets/"
  o="UIInterfaceOrientationPortrait UIInterfaceOrientationPortraitUpsideDown UIInterfaceOrientationLandscapeLeft UIInterfaceOrientationLandscapeRight"
  extra=(--setting "INFOPLIST_KEY_UISupportedInterfaceOrientations=$o" --setting "INFOPLIST_KEY_UISupportedInterfaceOrientations_iPad=$o"
         --setting INFOPLIST_KEY_CFBundleDisplayName=MultiApp --setting CURRENT_PROJECT_VERSION=1 --setting MARKETING_VERSION=1.0)
fi
python3 -I "$H/to_pif.py" --project "$OUT/fx/Multi.xcodeproj" --target MultiApp --config "$CFG" --sdk-manifest "$BUNDLE/swift-sdk.json" --triple arm64-apple-ios \
  --host-swift-bin "$HOSTBIN" --out "$OUT/p" --identity "$CSI" --setting "DEVELOPMENT_TEAM=$(cat "$SEC/team")" "${extra[@]}" > "$OUT/to_pif.log" 2>&1 || { echo "to_pif failed"; exit 97; }
rm -rf "$OUT/dd"
(cd "$OUT" && env XCODE_EXTRA_PLATFORM_FOLDERS="$DEV/Platforms" DEVELOPER_DIR="$DEV" PATH="$DEV/usr/bin:$HOSTBIN:$PATH" INIX_RCODESIGN="$INIX_RCODESIGN" \
  INIX_BITCODE_STRIP="$INIX_BITCODE_STRIP" INIX_VIRAPTOR_ACTOOL="$INIX_VIRAPTOR_ACTOOL" XCODE_VERSION_PLIST="$XCODE_VERSION_PLIST" \
  INIX_PROVISIONING_DIR="$SEC/pi" INIX_CODESIGN_P12="$SEC/id.p12" INIX_CODESIGN_P12_PASSWORD_FILE="$SEC/id.pw" \
  systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 -p RuntimeMaxSec=1800 timeout 1500 nice -n19 \
  "$SWBUILD" build --target MultiApp --buildParametersFile "$OUT/p/params.json" --derivedDataPath "$OUT/dd" "$OUT/p/pif.json") > "$OUT/build.log" 2>&1
rc=$?; echo "build rc=$rc"; [ $rc = 0 ] || exit 1
rm -rf "$OUT/products"; cp -a "$OUT/dd/Products/$CFG-iphoneos" "$OUT/products"
python3 -I -c "import sys; sys.path.insert(0, sys.argv[1]); from assemble import make_ipa; make_ipa(sys.argv[2], sys.argv[3])" "$R/scripts/bundle" "$OUT/products/MultiApp.app" "$OUT/$name--ios.ipa"
echo "ipa $OUT/$name--ios.ipa"
