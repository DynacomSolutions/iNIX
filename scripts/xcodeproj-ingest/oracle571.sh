#!/bin/bash
# 3.INIX-571 Mac oracle (xcodebuild-oracle workflow, suite ent571, Xcode 26 and Xcode 27 runners): which products of examples/xcodeproj-multi
# Xcode gives entitlements, on the simulator (the linker's __entitlements and __ents_der sections) and on the device (the signature), so the
# Linux build (swbuild with patch 0016) can be compared. Per SDK: the ProcessProductPackaging tasks (the .xcent files Xcode writes), the Ld
# and CodeSign command lines, the entitlements each binary carries (sections and signature), ENTITLEMENTS_DESTINATION and MACH_O_TYPE of
# every target, and the package prelink (Greeter.o) Ld command. Only the fixture is built (it is ours); results are printed between markers.
#   oracle571.sh OUT
set -u
out=$1; mkdir -p "$out"; fx=examples/xcodeproj-multi; w=$(mktemp -d)
xcodebuild -version > "$out/xcodebuild-version.txt"
for sdk in iphonesimulator iphoneos; do
  rm -rf "$w/build" "$w/obj"
  for t in MultiApp MultiPkgApp; do
    log="$w/$sdk-$t.log"
    xcodebuild -project "$fx/Multi.xcodeproj" -target "$t" -sdk "$sdk" -configuration Debug -arch arm64 CODE_SIGN_IDENTITY=- CODE_SIGN_STYLE=Manual \
      DEVELOPMENT_TEAM= PROVISIONING_PROFILE_SPECIFIER= AD_HOC_CODE_SIGNING_ALLOWED=YES SYMROOT="$w/build" OBJROOT="$w/obj" build > "$log" 2>&1
    echo "rc=$?" > "$out/$sdk-$t-rc.txt"
    # task blocks: the title line, then the indented cd and command lines
    awk '/^(Ld|CodeSign|ProcessProductPackaging|ProcessProductPackagingDER) /{on=1; print; next} on&&/^    /{print; next} {on=0}' "$log" > "$out/$sdk-$t-tasks.txt"
    grep -E 'warning:|error:' "$log" | sort -u > "$out/$sdk-$t-diagnostics.txt"
  done
  xcodebuild -project "$fx/Multi.xcodeproj" -alltargets -sdk "$sdk" -configuration Debug -showBuildSettings 2>/dev/null \
    | grep -E '^Build settings for|^    (ENTITLEMENTS_DESTINATION|MACH_O_TYPE|PRODUCT_TYPE|CODE_SIGN_ENTITLEMENTS|ENTITLEMENTS_REQUIRED|ENTITLEMENTS_ALLOWED) =' > "$out/$sdk-settings.txt"
  (cd "$w/obj" && find . -name '*.xcent*' | sort) > "$out/$sdk-xcent-files.txt"
  : > "$out/$sdk-entitlements.txt"
  for b in $(cd "$w/build/Debug-$sdk" 2>/dev/null && find . -type f -perm -u+x | grep -v '\.dSYM/' | sort); do
    f="$w/build/Debug-$sdk/$b"
    file -b "$f" | grep -q Mach-O || continue
    { echo "## $b"; echo "# sections"; xcrun otool -l "$f" | grep -E 'sectname __(entitlements|ents_der)' | sort -u
      echo "# signature entitlements"; codesign -d --entitlements - --xml "$f" 2>/dev/null | plutil -convert xml1 -o - - 2>/dev/null | grep -E '<key>' ; echo; } >> "$out/$sdk-entitlements.txt"
  done
done
for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
