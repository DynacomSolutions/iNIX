#!/bin/bash
# INIX-607: the provisioned builds of the launch-static gate. No Apple call: the certificates and the App Store profile are the Dynacom team's existing ones
# (8.INIX-220, DYNACOM_INIX_* in ~/.secrets), the bundle ID is dev.inix.throwaway. Validation only; nothing is submitted, released or installed, and no device is registered.
#   OUT/real-store.ipa  scripts/xcodeproj-ingest/e2e_real.sh: examples/xcodeproj-ios-app signed by Swift Build with the Apple Distribution certificate and its App Store profile
#   OUT/devcert.ipa     the same IPA re-signed by scripts/signing/sign_ipa.py with the Apple Development certificate (not in the profile)
#   OUT/wrongteam.ipa   re-signed with the Apple Distribution certificate and entitlements that name another team
# Usage: provisioned.sh OUT        Env as e2e_real.sh (D, BUNDLE, SWBUILD, INIX_RCODESIGN, INIX_BITCODE_STRIP, INIX_VIRAPTOR_ACTOOL).
# Secrets are decoded under SEC (mode 0700, outside the repository) and removed at the end. The IPAs carry real signatures: they stay out of the repository.
set -u
OUT=$1; H=$(cd "$(dirname "$0")" && pwd); R=$H/../..
D=${D:-${INIX_DATA:-$HOME/.inix}}; SEC=${SEC:-${INIX_SECRETS_DIR:-$D/secrets}/inix-607}
mkdir -p "$OUT" "$SEC"; chmod 700 "$SEC"; trap 'rm -rf "$SEC"' EXIT
S=$OUT/build SEC=$SEC bash "$R/scripts/xcodeproj-ingest/e2e_real.sh" || exit 2
cp "$OUT/build/real-ios.ipa" "$OUT/real-store.ipa" || exit 3
python3 -I - "$SEC" <<'PY' || exit 4
import base64, os, sys
sec = sys.argv[1]; d = {}
for l in open(os.path.expanduser("~/.secrets"), encoding="utf-8"):
    k, _, v = l.rstrip("\n").partition("=")
    if k.startswith("DYNACOM_INIX_APPLE_DEVELOPMENT_P12"): d[k] = v
def w(n, b): open(os.open(f"{sec}/{n}", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb").write(b)
w("dev.p12", base64.b64decode(d["DYNACOM_INIX_APPLE_DEVELOPMENT_P12_BASE64"])); w("dev.pw", d["DYNACOM_INIX_APPLE_DEVELOPMENT_P12_PASSWORD"].encode())
w("wrongteam.plist", b'<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict><key>application-identifier</key><string>ZZZZZZZZZZ.dev.inix.throwaway</string>'
  b'<key>com.apple.developer.team-identifier</key><string>ZZZZZZZZZZ</string><key>get-task-allow</key><false/></dict></plist>\n')
PY
SIGN="python3 -I $R/scripts/signing/sign_ipa.py --rcodesign $INIX_RCODESIGN --profile $SEC/p.mobileprovision"
$SIGN --p12-file "$SEC/dev.p12" --p12-password-file "$SEC/dev.pw" "$OUT/real-store.ipa" "$OUT/devcert.ipa" || exit 5
$SIGN --p12-file "$SEC/id.p12" --p12-password-file "$SEC/id.pw" --entitlements "$SEC/wrongteam.plist" "$OUT/real-store.ipa" "$OUT/wrongteam.ipa" || exit 6
echo "provisioned: $OUT/real-store.ipa $OUT/devcert.ipa $OUT/wrongteam.ipa"
