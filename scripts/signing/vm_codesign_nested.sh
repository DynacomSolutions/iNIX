#!/bin/bash
# 8.INIX-286 and 8.INIX-266: Apple's verdict on IPAs and a package that carry nested bundles (extensions, XPC service, login item, helper, watch app) and were signed on Linux with the
# real Dynacom identity. Usage: vm_codesign_nested.sh FILE--TYPE.ipa|pkg ... where TYPE is the altool platform (ios, appletvos, visionos, macos).
# Per artefact: codesign --verify --deep --strict, codesign -d of every nested bundle, security cms -D of every embedded profile, then altool --validate-app (validation only; nothing is
# uploaded, submitted or released). Optional env ASC_KEY_ID, ASC_ISSUER_ID, ASC_KEY_P8_BASE64 (Actions secrets): without all three altool is skipped and says so.
set -u
W=$(mktemp -d); trap 'rm -rf "$W" ~/private_keys/AuthKey_"${ASC_KEY_ID:-none}".p8' EXIT; rc=0
run() { echo "--- $*"; "$@" 2>&1; r=$?; echo "rc=$r"; [ $r -eq 0 ] || rc=1; }
if [ -n "${ASC_KEY_ID:-}" ] && [ -n "${ASC_ISSUER_ID:-}" ] && [ -n "${ASC_KEY_P8_BASE64:-}" ]; then mkdir -p ~/private_keys; ( umask 077; echo "$ASC_KEY_P8_BASE64" | base64 -D > ~/private_keys/AuthKey_"$ASC_KEY_ID".p8 ); HAVE_KEY=1; else HAVE_KEY=0; fi
echo "--- altool options that name a platform"; xcrun altool --help 2>&1 | grep -iE -- '-t,|--type|--platform|watchos|visionos' | sort -u | head -12
if [ -n "${PROBE_ALTOOL:-}" ]; then   # 8.INIX-424: where altool decides the platform, and what else Xcode ships that validates without uploading
  CD=/Applications/Xcode_26.app/Contents/SharedFrameworks/ContentDelivery.framework
  echo "--- altool --help"; xcrun altool --help 2>&1 | head -120
  echo "--- ContentDelivery resources"; ls "$CD/Resources" "$CD/Versions/A/Resources" 2>&1 | head -40
  echo "--- tools"; for t in iTMSTransporter Transporter altool; do echo "$t: $(xcrun --find $t 2>&1 | tail -1)"; done
  echo "--- iTMSTransporter -help"; xcrun iTMSTransporter -help 2>&1 | head -80
  echo "--- strings: platform detection"; for f in "$CD"/Versions/A/ContentDelivery; do echo "# $f"; strings -a "$f" | grep -iE "determine the platform|specify --platform|watchos|WKWatchOnly|CFBundleSupportedPlatforms|invalid platform|--platform" | sort -u | head -60; done
fi
for spec in "$@"; do
  f="${spec%%:*}"; b=$(basename "$f"); n="${b%%--*}"; t="${b#*--}"; t="${t%.*}"; d="$W/$n"; mkdir -p "$d"
  echo "=====ARTEFACT $n type=$t $(stat -f%z "$f") bytes====="
  case "$b" in
    *.ipa) ditto -x -k "$f" "$d" || { echo "unzip failed"; rc=1; continue; }; A=$(echo "$d"/Payload/*.app) ;;
    *.pkg) run pkgutil --check-signature "$f"; pkgutil --expand-full "$f" "$d/x" || { echo "expand failed"; rc=1; continue; }; A=$(echo "$d"/x/*/Payload/*.app) ;;
  esac
  [ -d "$A" ] || { echo "no app found"; rc=1; continue; }
  run codesign --verify --deep --strict --verbose=4 "$A"
  # every bundle and executable that carries a signature: identifier, authority, entitlements, embedded profile
  { echo "$A"; find "$A" -mindepth 1 \( -name '*.app' -o -name '*.appex' -o -name '*.xpc' \) -print -prune -o -path '*/Contents/Helpers/*' -type f -print; } | while read -r p; do
    echo "--- nested ${p#$d/}"
    codesign -d -vvv "$p" 2>&1 | grep -E '^(Identifier|Format|Authority|TeamIdentifier|Signature size)'
    codesign -d --entitlements - --xml "$p" 2>/dev/null | plutil -p - 2>&1 | head -12
    for pf in "$p/embedded.mobileprovision" "$p/Contents/embedded.provisionprofile"; do
      [ -f "$pf" ] || continue
      if security cms -D -i "$pf" > "$W/prof.plist" 2>"$W/cms.err"; then
        echo "profile $(basename "$pf"): $(plutil -extract Name raw -o - "$W/prof.plist") | app id $(plutil -extract Entitlements.application-identifier raw -o - "$W/prof.plist" 2>/dev/null || plutil -extract Entitlements.com.apple.application-identifier raw -o - "$W/prof.plist" 2>/dev/null) | device list: $(plutil -extract ProvisionedDevices raw -o - "$W/prof.plist" >/dev/null 2>&1 && echo yes || echo none)"
      else echo "cms failed"; cat "$W/cms.err"; fi
    done
  done
  # a watch-only app has no altool type of its own: try the types altool knows and record each answer
  if [ "$t" = watchos ]; then types="watchos ios"; else types="$t"; fi
  for tt in $types; do
  echo "--- altool --validate-app -t $tt"
  if [ $HAVE_KEY = 1 ]; then
    xcrun altool --validate-app -f "$f" -t "$tt" --apiKey "$ASC_KEY_ID" --apiIssuer "$ASC_ISSUER_ID" --output-format json > "$W/altool.out" 2>&1; r=$?
    sed -E 's/[0-9a-f]{8}-[0-9a-f-]{27}/<uuid>/g' "$W/altool.out"; echo "altool rc=$r"
    # altool exits 0 on some refusals: the text decides
    if grep -q "VERIFY SUCCEEDED" "$W/altool.out"; then echo "RESULT $n -t $tt: VALID"; else echo "RESULT $n -t $tt: REFUSED"; rc=1; fi
  else echo "SKIPPED: ASC_KEY_ID, ASC_ISSUER_ID and ASC_KEY_P8_BASE64 are not set"; rc=1; fi
  done
  # 8.INIX-424: Transporter's verify mode checks a package without delivering it; the companion IPA is the control (altool says VALID)
  if [ -n "${PROBE_ALTOOL:-}" ] && [ $HAVE_KEY = 1 ] && { [ "$t" = watchos ] || [ "$n" = companion ]; }; then
    echo "--- iTMSTransporter -m verify ($n)"
    xcrun iTMSTransporter -m verify -assetFile "$f" -apiKey "$ASC_KEY_ID" -apiIssuer "$ASC_ISSUER_ID" -v informational > "$W/tr.out" 2>&1; r=$?
    sed -E 's/[0-9a-f]{8}-[0-9a-f-]{27}/<uuid>/g' "$W/tr.out" | head -60; echo "transporter rc=$r"
  fi
done
exit $rc
