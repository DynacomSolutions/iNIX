#!/bin/bash
# 3.INIX-609 Mac oracle (xcodebuild-oracle workflow, suite sign609, Xcode 26 and Xcode 27 runners): how Xcode signs examples/xcodeproj-multi.
#   oracle609.sh OUT
# Simulator, ad hoc (as oracle571.sh): the CodeSign commands, the contents of every .xcent Xcode writes, the __entitlements and __ents_der
# sections of each binary, and each signature (`codesign -dvvv`, its entitlements, its designated requirement).
# Device, unsigned: the iphoneos products and tasks with CODE_SIGNING_ALLOWED=NO (Debug and Release), always.
# Device (iphoneos, Release): signed with the Dynacom team's Apple Distribution identity and the App Store profiles of dev.inix.throwaway
# (MultiApp, MultiPkgApp) and dev.inix.throwaway.widget (MultiExt). No device is registered and nothing is uploaded. The identity and the two
# profiles come from SIGNING_TGZ_BASE64 (a tgz of id.p12, id.pw, team, app.mobileprovision, ext.mobileprovision; the repository Actions secret
# DYNACOM_INIX_DIST_SIGNING_609). They go into a keychain and a profiles folder made for this run, both deleted at the end, also on failure.
# Without the variable the device part is skipped. A copy of the fixture gets the bundle IDs, the team and the profile names; the fixture is
# ours, and only it is built. Results print between markers; the signing material never does.
set -u
out=$1; mkdir -p "$out"; w=$(mktemp -d); fx=$w/fx; cp -R examples/xcodeproj-multi "$fx"
xcodebuild -version > "$out/xcodebuild-version.txt"
plist() { plutil -convert xml1 -o - "$1" 2>/dev/null | sed -e '1,3d' -e '$d'; }  # the dict, without the XML header
# the entitlements in a section of a binary, as XML (the DER section: its size and sha256)
section() { local t=$w/sect; rm -f "$t"; xcrun segedit "$1" -extract __TEXT "$2" "$t" 2>/dev/null || { echo "none"; return; }
  if [ "$2" = __entitlements ]; then plutil -convert xml1 -o - "$t" 2>/dev/null || echo "$(wc -c < "$t") bytes, not a plist"
  else echo "$(wc -c < "$t" | tr -d ' ') bytes sha256 $(shasum -a 256 "$t" | cut -c1-64)"; fi; }
capture() { # sdk config builddir tag
  local sdk=$1 cfg=$2 b=$3 tag=$4
  (cd "$w/obj" && find . -name '*.xcent' | sort) > "$out/$tag-xcent-files.txt"
  : > "$out/$tag-xcent.txt"
  for x in $(cat "$out/$tag-xcent-files.txt"); do { echo "## $x"; plist "$w/obj/$x"; echo; } >> "$out/$tag-xcent.txt"; done
  : > "$out/$tag-signatures.txt"
  for f in $(cd "$b" 2>/dev/null && find . -type f -perm -u+x | grep -v '\.dSYM/' | sort); do
    file -b "$b/$f" | grep -q Mach-O || continue
    { echo "## $f"
      echo "# __entitlements"; section "$b/$f" __entitlements
      echo "# __ents_der"; section "$b/$f" __ents_der
      echo "# codesign -dvvv"; codesign -dvvv "$b/$f" 2>&1 | grep -vE '^(Executable|Timestamp|Signed Time)=' | sed "s|$b|B|"
      echo "# signature entitlements"; codesign -d --entitlements - --xml "$b/$f" 2>/dev/null | plutil -convert xml1 -o - - 2>/dev/null | sed -e '1,3d' -e '$d'
      echo "# designated requirement"; codesign -d -r- "$b/$f" 2>&1 | grep -v '^Executable='
      echo; } >> "$out/$tag-signatures.txt"
  done
  # the sealed resources of each bundle and whether a profile is embedded
  for c in $(cd "$b" 2>/dev/null && find . -name CodeResources -path '*/_CodeSignature/*' | sort); do
    { echo "## $c"; plist "$b/$c"; } >> "$out/$tag-coderesources.txt"
  done
  (cd "$b" 2>/dev/null && find . -name embedded.mobileprovision | sort) > "$out/$tag-embedded-profiles.txt"
  # each bundle's Info.plist, and the load commands of each Mach-O file that a loader or a signature check reads
  for i in $(cd "$b" 2>/dev/null && find . -name Info.plist -not -path '*.dSYM/*' -not -path '*/Modules/*' | sort); do
    { echo "## $i"; plist "$b/$i"; } >> "$out/$tag-info.txt"
  done
  for f in $(cd "$b" 2>/dev/null && find . -type f -perm -u+x -not -path '*.dSYM/*' | sort); do
    file -b "$b/$f" | grep -q Mach-O || continue
    { echo "## $f"; xcrun otool -hl "$b/$f" | awk '/^Load command/{n=$3} /cmd LC_(BUILD_VERSION|LOAD_DYLIB|LOAD_WEAK_DYLIB|RPATH|ID_DYLIB|ENCRYPTION_INFO_64|CODE_SIGNATURE|DYLD_CHAINED_FIXUPS|MAIN)/{c=$2; print c} c&&/^ +(name|path|platform|minos|sdk|ntools|cryptid|cryptsize) /{print "  " $1 " " $2} /^Load command/{c=""}' ; } >> "$out/$tag-loadcmds.txt"
  done
  # every product file: sha256, size, path
  (cd "$b" 2>/dev/null && find . -type f -not -path '*.dSYM/*' | sort | while read -r f; do echo "$(shasum -a 256 "$f" | cut -c1-64) $(wc -c < "$f" | tr -d ' ') $f"; done) > "$out/$tag-files.txt"
}
build() { # sdk config tag target... (extra settings after --)
  local sdk=$1 cfg=$2 tag=$3; shift 3; local ts=() ; while [ $# -gt 0 ] && [ "$1" != -- ]; do ts+=("$1"); shift; done; [ $# -gt 0 ] && shift
  rm -rf "$w/build" "$w/obj"
  for t in "${ts[@]}"; do
    log="$w/$tag-$t.log"
    xcodebuild -project "$fx/Multi.xcodeproj" -target "$t" -sdk "$sdk" -configuration "$cfg" -arch arm64 SYMROOT="$w/build" OBJROOT="$w/obj" "$@" build > "$log" 2>&1
    echo "rc=$?" > "$out/$tag-$t-rc.txt"
    awk '/^(CodeSign|ProcessProductPackaging|ProcessProductPackagingDER|ProcessInfoPlistFile|Ld) /{on=1; print; next} on&&/^    /{print; next} {on=0}' "$log" \
      | sed "s|$w|W|g" > "$out/$tag-$t-tasks.txt"
    grep -E 'warning:|error:' "$log" | sed "s|$w|W|g" | sort -u > "$out/$tag-$t-diagnostics.txt"
  done
  capture "$sdk" "$cfg" "$w/build/$cfg-$sdk" "$tag"
}
# Simulator, ad hoc, as oracle571.sh.
adhoc=(CODE_SIGN_IDENTITY=- CODE_SIGN_STYLE=Manual PROVISIONING_PROFILE_SPECIFIER= AD_HOC_CODE_SIGNING_ALLOWED=YES)
build iphonesimulator Debug sim MultiApp MultiPkgApp -- "${adhoc[@]}" DEVELOPMENT_TEAM=
# With a team (a made-up ID: ad hoc signing does not check it), and with project entitlements (CODE_SIGN_ENTITLEMENTS) on the app and the extension.
build iphonesimulator Debug sim-team MultiApp -- "${adhoc[@]}" DEVELOPMENT_TEAM=ABCDE12345
cat > "$w/app.entitlements" <<'PL'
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
build iphonesimulator Debug sim-ents MultiApp -- "${adhoc[@]}" DEVELOPMENT_TEAM= CODE_SIGN_ENTITLEMENTS="$w/app.entitlements"
build iphonesimulator Debug sim-ents-team MultiApp -- "${adhoc[@]}" DEVELOPMENT_TEAM=ABCDE12345 CODE_SIGN_ENTITLEMENTS="$w/app.entitlements"

# Device, unsigned (CODE_SIGNING_ALLOWED=NO): the products and tasks Xcode makes for iphoneos before signing, in Debug and Release.
build iphoneos Debug device-unsigned-debug MultiApp MultiPkgApp -- CODE_SIGNING_ALLOWED=NO
build iphoneos Release device-unsigned-release MultiApp MultiPkgApp -- CODE_SIGNING_ALLOWED=NO

# Device, real identity.
if [ -n "${SIGNING_TGZ_BASE64:-}" ]; then
  s=$w/sec; mkdir -m 700 "$s"; kc=$w/sign609.keychain-db; pdirs=("$HOME/Library/MobileDevice/Provisioning Profiles" "$HOME/Library/Developer/Xcode/UserData/Provisioning Profiles")
  old=$(security list-keychains -d user | tr -d '"' | xargs)
  cleanup() {
    security list-keychains -d user -s $old >/dev/null 2>&1; security delete-keychain "$kc" >/dev/null 2>&1
    for d in "${pdirs[@]}"; do for u in $(cat "$s/uuids" 2>/dev/null); do rm -f "$d/$u.mobileprovision"; done; done
    rm -rf "$s"
  }
  trap cleanup EXIT
  printf '%s' "$SIGNING_TGZ_BASE64" | base64 -D | tar -xzf - -C "$s"
  kpw=$(openssl rand -hex 16)
  security create-keychain -p "$kpw" "$kc" && security set-keychain-settings -lut 3600 "$kc" && security unlock-keychain -p "$kpw" "$kc"
  security import "$s/id.p12" -k "$kc" -P "$(cat "$s/id.pw")" -T /usr/bin/codesign > /dev/null
  security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$kpw" "$kc" > /dev/null
  security list-keychains -d user -s "$kc" $old
  team=$(cat "$s/team"); : > "$s/uuids"
  for p in app ext; do
    security cms -D -i "$s/$p.mobileprovision" > "$s/$p.plist"
    u=$(/usr/libexec/PlistBuddy -c 'Print :UUID' "$s/$p.plist"); echo "$u" >> "$s/uuids"
    eval "name_$p=\$(/usr/libexec/PlistBuddy -c 'Print :Name' \"\$s/\$p.plist\")"
    for d in "${pdirs[@]}"; do mkdir -p "$d"; cp "$s/$p.mobileprovision" "$d/$u.mobileprovision"; done
  done
  idh=$(security find-identity -v -p codesigning "$kc" | awk '/Apple Distribution/{print $2; exit}')
  security find-identity -v -p codesigning "$kc" | sed -E 's/[0-9A-F]{40}/<hash>/' > "$out/device-identity.txt"
  # The fixture copy: bundle IDs, manual signing, team and profile per target (the project's own settings are not changed otherwise).
  python3 - "$fx/Multi.xcodeproj/project.pbxproj" "$team" "$name_app" "$name_ext" <<'PY'
import re, sys
p, team, app, ext = sys.argv[1:]; s = open(p).read()
ids = {"org.inix.multi.app": ("dev.inix.throwaway", app), "org.inix.multi.pkgapp": ("dev.inix.throwaway", app), "org.inix.multi.app.ext": ("dev.inix.throwaway.widget", ext)}
def sub(m):
    old = m.group(1); new, prof = ids.get(old, (None, None))
    if new is None: return m.group(0)
    return (f'PRODUCT_BUNDLE_IDENTIFIER = {new};\n\t\t\t\tCODE_SIGN_STYLE = Manual;\n\t\t\t\tDEVELOPMENT_TEAM = {team};\n'
            f'\t\t\t\tPROVISIONING_PROFILE_SPECIFIER = "{prof}";')
s, n = re.subn(r"PRODUCT_BUNDLE_IDENTIFIER = ([A-Za-z0-9.]+);", sub, s)
s = s.replace("PRODUCT_BUNDLE_IDENTIFIER = org.inix.multi.kit;", f"PRODUCT_BUNDLE_IDENTIFIER = dev.inix.throwaway.multikit;\n\t\t\t\tDEVELOPMENT_TEAM = {team};")
open(p, "w").write(s); print("bundle ids set", n, file=sys.stderr)
PY
  # CODE_SIGN_IDENTITY is the certificate's hash, so another Apple Distribution identity on the runner cannot be picked.
  build iphoneos Release device MultiApp MultiPkgApp -- CODE_SIGN_IDENTITY="$idh" OTHER_CODE_SIGN_FLAGS="--keychain $kc"
  sed -i '' "s/$team/<team>/g" "$out"/device-* 2>/dev/null
  cleanup; trap - EXIT
  security find-identity -v -p codesigning | grep -c "Apple Distribution" > "$out/device-cleanup-identities-left.txt"
else
  echo "no SIGNING_TGZ_BASE64: device part skipped" > "$out/device-skipped.txt"
fi
for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
rm -rf "$w"
