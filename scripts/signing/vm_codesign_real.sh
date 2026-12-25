#!/bin/bash
# 8.INIX-220: Apple's verdict on the iOS IPA that scripts/xcodeproj-ingest/e2e_real.sh signed on Linux with the real Dynacom identity and App Store profile.
# Usage: vm_codesign_real.sh IPA. Optional env ASC_KEY_ID, ASC_ISSUER_ID, ASC_KEY_P8_BASE64 (GitHub Actions secrets): without all three the altool step is skipped and says so.
# altool only VALIDATES; nothing is uploaded, submitted or released. Profile and certificate data are printed as names, dates and counts, never as blobs.
set -u
W=$(mktemp -d); trap 'rm -rf "$W" ~/private_keys/AuthKey_"${ASC_KEY_ID:-none}".p8' EXIT; rc=0
run() { echo "--- $*"; "$@" 2>&1; r=$?; echo "rc=$r"; [ $r -eq 0 ] || rc=1; }
ditto -x -k "$1" "$W" || exit 1
A=$(echo "$W"/Payload/*.app)
run codesign --verify --deep --strict --verbose=4 "$A"
echo "--- codesign -d -vvv (certificate chain and flags)"; codesign -d -vvv "$A" 2>&1 | grep -E '^(Identifier|Format|CodeDirectory|Signature|Authority|TeamIdentifier|Timestamp|Info.plist|Sealed Resources)' ; echo "rc=$?"
echo "--- codesign -d --entitlements -"; codesign -d --entitlements - --xml "$A" 2>/dev/null | plutil -p - ; echo "rc=$?"
echo "--- security cms -D (embedded profile)"
security cms -D -i "$A/embedded.mobileprovision" > "$W/prof.plist" 2> "$W/cms.err"; r=$?; cat "$W/cms.err"; echo "rc=$r"; [ $r -eq 0 ] || rc=1
for k in Name UUID TeamIdentifier ExpirationDate Platform Entitlements ProvisionedDevices ProvisionsAllDevices; do echo "$k: $(plutil -extract $k raw -o - "$W/prof.plist" 2>&1 | tr '\n' ' ')"; done
echo "--- profile certificate = signing certificate"
plutil -extract DeveloperCertificates.0 raw -o - "$W/prof.plist" | base64 -D > "$W/prof.cer"; openssl x509 -inform DER -in "$W/prof.cer" -noout -subject -enddate
codesign -d --extract-certificates="$W/leaf" "$A" 2>/dev/null; cmp "$W/leaf0" "$W/prof.cer" && echo "leaf certificate of the signature equals the profile certificate"
echo "--- altool --validate-app"
if [ -n "${ASC_KEY_ID:-}" ] && [ -n "${ASC_ISSUER_ID:-}" ] && [ -n "${ASC_KEY_P8_BASE64:-}" ]; then
  mkdir -p ~/private_keys; umask 077; echo "$ASC_KEY_P8_BASE64" | base64 -D > ~/private_keys/AuthKey_"$ASC_KEY_ID".p8
  xcrun altool --validate-app -f "$1" -t ios --apiKey "$ASC_KEY_ID" --apiIssuer "$ASC_ISSUER_ID" --output-format json > "$W/altool.out" 2>&1; r=$?; sed -E 's/[0-9a-f]{8}-[0-9a-f-]{27}/<uuid>/g' "$W/altool.out"; echo "rc=$r"
else echo "SKIPPED: ASC_KEY_ID, ASC_ISSUER_ID and ASC_KEY_P8_BASE64 are not set (repo secrets missing)"; fi
exit $rc
