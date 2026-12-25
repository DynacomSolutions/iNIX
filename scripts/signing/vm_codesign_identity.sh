#!/bin/bash
# 11.INIX-559: Apple's verdict on the IPAs that scripts/signing/identity_oracle.py signed on Linux with the Dynacom Apple Development identity.
# Usage: vm_codesign_identity.sh DIR   (DIR holds the *-id.ipa files). Prints the Xcode, then per bundle (app and every nested bundle):
# codesign --verify --deep --strict --verbose=4, and the signature facts (authority, team, flags). Exit 1 when any verify fails. Nothing is uploaded, submitted or released.
set -u
rc=0; echo "xcode: $(xcodebuild -version 2>&1 | tr '\n' ' ')"; echo "macos: $(sw_vers -productVersion 2>&1)"
for z in "$1"/*-id.ipa "$1"/*-id.zip; do
  [ -e "$z" ] || continue
  W=$(mktemp -d); ditto -x -k "$z" "$W" || { echo "FAIL unzip $z"; rc=1; continue; }
  case "$z" in *.zip) A=$(echo "$W"/*.app);; *) A=$(echo "$W"/Payload/*.app);; esac; n=$(basename "$z")
  echo "=== $n"
  for b in "$A" "$A"/PlugIns/*.appex "$A"/Watch/*.app "$A"/Frameworks/*.framework "$A"/Contents/XPCServices/*.xpc "$A"/Contents/Library/LoginItems/*.app "$A"/Contents/PlugIns/*.bundle; do
    [ -e "$b" ] || continue
    echo "--- codesign --verify --deep --strict $(basename "$b")"; codesign --verify --deep --strict --verbose=4 "$b" 2>&1; r=$?; echo "rc=$r"; [ $r -eq 0 ] || rc=1
  done
  echo "--- codesign -d -vvv $(basename "$A")"; codesign -d -vvv "$A" 2>&1 | grep -E '^(Identifier|Format|CodeDirectory|Signature|Authority|TeamIdentifier|Timestamp|Sealed Resources)'
  rm -rf "$W"
done
echo "overall rc=$rc"; exit $rc
