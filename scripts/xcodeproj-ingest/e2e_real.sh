#!/bin/bash
# 8.INIX-220 end to end: examples/xcodeproj-ios-app -> to_pif.py -> `swbuild build` (iOS device) signed with the real Apple Distribution identity and the App Store profile
# of the Dynacom team (DYNACOM_INIX_* in ~/.secrets, minted by scripts/signing/mint_identity.py), then an App Store IPA. Env as e2e_pif.sh, plus
# SWBUILD must be the swbuild with patches/0012 (INIX_PROVISIONING_DIR). Secrets are decoded under SEC (mode 0700, outside the repository) and removed at the end.
# Results: $S/real-ios.ipa, $S/e2e-real.json, logs $S/logs. The IPA carries a real signature: it stays out of the repository.
set -u
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${S:-$D/inix-220}; SEC=${SEC:-${INIX_SECRETS_DIR:-$D/secrets}/inix-220}
export XCODE_VERSION_PLIST=${XCODE_VERSION_PLIST:-$D/downloads/xcode-27-cirrus/meta/version.plist}
H=$(cd "$(dirname "$0")" && pwd); R=$H/../..; ST=$R/scripts/swiftbuild/standins
ENS=swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr; [ -f "$XCODE_VERSION_PLIST" ] || ENS="$ENS xcode-27-cirrus/meta/version.plist"   # a plist that XCODE_VERSION_PLIST names is used as it is
python3 -I "$R/scripts/lib/downloads.py" ensure --root "$D/downloads" $ENS || exit 1   # 10.INIX-946: fetch any missing entry from INIX_DOWNLOADS_HOST
HOSTBIN=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin
# BID is the bundle ID, PROFILE the infix of DYNACOM_INIX_<PROFILE>_PROFILE_BASE64; the profile must be for BID.
KIND=${KIND:-DISTRIBUTION}; PROFILE=${PROFILE:-THROWAWAY_STORE}; BID=${BID:-dev.inix.throwaway}
mkdir -p "$S/logs" "$SEC"; chmod 700 "$SEC"; trap 'rm -rf "$SEC/pi"' EXIT
python3 -I - "$SEC" "$KIND" "$PROFILE" <<'PY' || exit 99
import base64, os, sys
sec, kind, prof = sys.argv[1:]; d = {}
for l in open(os.path.expanduser("~/.secrets"), encoding="utf-8"):
    k, _, v = l.rstrip("\n").partition("=")
    if k.startswith("DYNACOM_INIX_"): d[k] = v
def w(n, b): open(os.open(f"{sec}/{n}", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb").write(b)
w("id.p12", base64.b64decode(d[f"DYNACOM_INIX_APPLE_{kind}_P12_BASE64"])); w("id.pw", d[f"DYNACOM_INIX_APPLE_{kind}_P12_PASSWORD"].encode())
w("id.cer", base64.b64decode(d[f"DYNACOM_INIX_APPLE_{kind}_CERT_BASE64"])); w("p.mobileprovision", base64.b64decode(d[f"DYNACOM_INIX_{prof}_PROFILE_BASE64"]))
w("team", d["DYNACOM_INIX_APPLE_TEAM_ID"].encode())
PY
python3 -I "$R/scripts/signing/provisioning_inputs.py" --profile "$SEC/p.mobileprovision" --cert "$SEC/id.cer" --out "$SEC/pi" || exit 98
IDN=$(python3 -I -c "import json,sys;j=json.load(open(sys.argv[1]));print(j['codeSignIdentity'], j['profileSpecifier'], j['identityHash'], sep='|')" "$SEC/pi/inputs.json"); IFS='|' read -r CSI SPEC HASH <<<"$IDN"
rm -rf "$S/dev"; python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$BUNDLE" --out "$S/dev" --xcode-version-plist "$XCODE_VERSION_PLIST" --standins --viraptor "$INIX_VIRAPTOR_ACTOOL" --rcodesign "$INIX_RCODESIGN" --bitcode-strip "$INIX_BITCODE_STRIP" > /dev/null || exit 99
python3 -I "$H/to_pif.py" --project "$R/examples/xcodeproj-ios-app/App.xcodeproj" --target ResApp --config Debug --sdk-manifest "$BUNDLE/swift-sdk.json" --triple arm64-apple-ios \
  --host-swift-bin "$HOSTBIN" --out "$S/p-real" --identity "$CSI" --setting "PRODUCT_BUNDLE_IDENTIFIER=$BID" --setting TARGETED_DEVICE_FAMILY=1,2 --setting INFOPLIST_FILE="$R/examples/xcodeproj-ios-app/App/Info-extra.plist" --setting CURRENT_PROJECT_VERSION=1 --setting MARKETING_VERSION=1.0 --setting ASSETCATALOG_COMPILER_APPICON_NAME=AppIcon --setting "PROVISIONING_PROFILE_SPECIFIER=$SPEC" --setting "DEVELOPMENT_TEAM=$(cat "$SEC/team")" || exit 97
rm -rf "$S/dd-real"
(cd "$S" && env XCODE_EXTRA_PLATFORM_FOLDERS="$S/dev/Platforms" DEVELOPER_DIR="$S/dev" PATH="$S/dev/usr/bin:$HOSTBIN:$PATH" INIX_RCODESIGN="$INIX_RCODESIGN" INIX_BITCODE_STRIP="$INIX_BITCODE_STRIP" INIX_VIRAPTOR_ACTOOL="$INIX_VIRAPTOR_ACTOOL" \
  INIX_PROVISIONING_DIR="$SEC/pi" INIX_CODESIGN_P12="$SEC/id.p12" INIX_CODESIGN_P12_PASSWORD_FILE="$SEC/id.pw" \
  systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 timeout 900 nice -n19 \
  "$SWBUILD" build --target ResApp --buildParametersFile "$S/p-real/params.json" --derivedDataPath "$S/dd-real" "$S/p-real/pif.json") > "$S/logs/app-real.log" 2>&1; echo "build rc=$?"
app=$S/dd-real/Products/Debug-iphoneos/ResApp.app
python3 -I "$ST/e2e_real_assert.py" --log "$S/logs/app-real.log" --app "$app" --exe ResApp --dev "$S/dev" --rcodesign "$INIX_RCODESIGN" --inputs "$SEC/pi/inputs.json" --profile "$SEC/p.mobileprovision" --bundle-id "$BID" --ipa "$S/real-ios.ipa" --json "$S/e2e-real.json"
