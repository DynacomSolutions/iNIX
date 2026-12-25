#!/bin/bash
# 3.INIX-609: build the simulator cases of oracle609.sh on Linux and compare each signature with Xcode's capture (compare609.py).
#   linux609.sh WORK ORACLE_DIR [CASE ...]        CASE: sim sim-team sim-ents sim-ents-team (default: all four)
# Each case copies examples/xcodeproj-multi to WORK/fx-CASE and passes the settings oracle609.sh passes to xcodebuild as overrides of every target
# (DEVELOPMENT_TEAM=ABCDE12345 for -team, CODE_SIGN_ENTITLEMENTS=WORK/fx-CASE/app.entitlements, the same file, for -ents), then build_project.py builds MultiApp for ios-simulator in WORK/CASE and compare609.py compares it with ORACLE_DIR/CASE-signatures.txt and CASE-xcent.txt into
# WORK/CASE-cmp.json. Environment: as build_project.py (SWBUILD, DEV, HOSTBIN, SWIFT_BUILD_BIN, INIX_RCODESIGN, INIX_BITCODE_STRIP,
# INIX_VIRAPTOR_ACTOOL, XCODE_VERSION_PLIST), plus SDKS (the folder with darwin.artifactbundle), PKGS, LLVM_BIN (llvm-objcopy) and RO (the
# read-only folders the sandbox needs, separated by spaces). Prints one line per case; exit 0 when every case is equal.
set -eu
WORK=$1; ORACLE=$2; shift 2; CASES=${*:-sim sim-team sim-ents sim-ents-team}
H=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$H/../.." && pwd)
mkdir -p "$WORK"; bad=0
ro=(); for d in $RO; do ro+=(--ro "$d"); done
for c in $CASES; do
  fx=$WORK/fx-$c; rm -rf "$fx" "$WORK/$c"; cp -r "$REPO/examples/xcodeproj-multi" "$fx"
  set=()
  case $c in *team*) set+=(--setting DEVELOPMENT_TEAM=ABCDE12345) ;; esac
  case $c in *ents*)
    set+=(--setting "CODE_SIGN_ENTITLEMENTS=$fx/app.entitlements")
    cat > "$fx/app.entitlements" <<'PL'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>com.apple.security.application-groups</key>
	<array><string>group.org.inix.multi</string></array>
	<key>keychain-access-groups</key>
	<array><string>$(AppIdentifierPrefix)org.inix.multi.shared</string></array>
	<key>aps-environment</key>
	<string>development</string>
</dict>
</plist>
PL
  ;; esac
  (cd / && python3 -I "$H/build_project.py" --project "$fx/Multi.xcodeproj" --target MultiApp --platform ios-simulator --work "$WORK/$c" \
     --sdks "$SDKS" --pkgs "$PKGS" "${ro[@]}" --ro "$WORK" "${set[@]}" --out "$WORK/$c.json" > "$WORK/$c.log" 2>&1) || { echo "$c: build failed ($WORK/$c.log)"; bad=1; continue; }
  if python3 -I "$H/compare609.py" --xcode "$ORACLE/$c-signatures.txt" --linux "$WORK/$c/dd/Products/Debug-iphonesimulator" \
       --rcodesign "$INIX_RCODESIGN" --llvm-bin "$LLVM_BIN" \
       --xcent "$ORACLE/$c-xcent.txt" --derived "$WORK/$c/dd" --out "$WORK/$c-cmp.json" > /dev/null; then echo "$c: equal"
  else echo "$c: differs ($WORK/$c-cmp.json)"; bad=1; fi
done
exit $bad
