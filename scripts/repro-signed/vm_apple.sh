#!/bin/bash
# 8.INIX-218: build and package one fixture twice with Apple's own tools (ad hoc codesign, ditto, hdiutil, pkgbuild, xcodebuild -exportArchive) on macOS.
# usage: vm_apple.sh OUT_DIR   -> OUT_DIR/<pass>-{a,b}/out/..., OUT_DIR/rc.txt. compare.py then runs on Linux (the macOS openssl has no `cms`).
# Passes: natural (nothing pinned), pinned (SOURCE_DATE_EPOCH exported, every source and bundle mtime set to it). Each pass builds in two directories, 3 s apart, source mtimes moved.
set -u
REPO=$(cd "$(dirname "$0")/../.." && pwd); O=$1; rm -rf "$O"; mkdir -p "$O"; O=$(cd "$O" && pwd); SDE=1700000000
stamp() { date -u -r "$1" +%Y%m%d%H%M.%S; }
step() { local n=$1; shift; "$@" > "$R/log/$n.txt" 2>&1; echo "$n ${R##*/} rc=$?" | tee -a "$O/rc.txt"; }
build() { # $1 pass $2 side $3 pinned(0|1) $4 parent directory
  local R=$4/$1-$2; mkdir -p "$R/log" "$R/out/mac" "$R/pkgroot" "$R/dmgsrc" "$R/src"; R=$(cd "$R" && pwd)
  if [ "$3" = 1 ]; then export SOURCE_DATE_EPOCH=$SDE; else unset SOURCE_DATE_EPOCH; fi
  cp "$REPO/scripts/macos-cross/src/hello_foundation.m" "$R/src/main.m"
  touch -t "$(stamp $((SDE + $([ "$2" = a ] && echo 0 || echo 9000))))" "$R/src/main.m"
  local A=$R/out/mac/Demo.app
  mkdir -p "$A/Contents/MacOS"
  # compile and link apart (as the Linux harness): a one-step clang links a temporary object whose path and mtime land in the N_OSO stabs. The dSYM stays out of the bundle.
  mkdir -p "$R/obj"
  step compile-arm64 xcrun clang -c -g -arch arm64 -mmacosx-version-min=14.0 -fobjc-arc -ffile-prefix-map="$R=." -fdebug-prefix-map="$R=." "$R/src/main.m" -o "$R/obj/a.o"
  [ "$3" = 1 ] && touch -t "$(stamp $SDE)" "$R/obj/a.o"
  step link-arm64 xcrun clang -arch arm64 -mmacosx-version-min=14.0 -framework Foundation -Wl,-oso_prefix,"$R/" "$R/obj/a.o" -o "$R/obj/Demo.arm64"
  cp "$R/obj/Demo.arm64" "$A/Contents/MacOS/Demo"   # 10.INIX-919: arm64 only, no fat binary
  step dsymutil dsymutil "$A/Contents/MacOS/Demo" -o "$R/out/Demo.dSYM"
  cat > "$A/Contents/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd"><plist version="1.0"><dict><key>CFBundleExecutable</key><string>Demo</string><key>CFBundleIdentifier</key><string>dev.inix.repro218</string><key>CFBundleName</key><string>Demo</string><key>CFBundlePackageType</key><string>APPL</string><key>CFBundleShortVersionString</key><string>1.0</string><key>CFBundleVersion</key><string>1</string><key>LSMinimumSystemVersion</key><string>14.0</string></dict></plist>
P
  printf 'APPL????' > "$A/Contents/PkgInfo"
  step codesign codesign -s - --force --options runtime --timestamp=none "$A"
  [ "$3" = 1 ] && find "$A" -exec touch -h -t "$(stamp $SDE)" {} +
  step codesign-verify codesign --verify --deep --strict -vv "$A"
  step ditto ditto -c -k --keepParent "$A" "$R/out/Demo.zip"
  step pkgbuild bash -c "cp -R '$A' '$R/pkgroot/' && pkgbuild --root '$R/pkgroot' --identifier dev.inix.repro218.pkg --version 1.0 --install-location /Applications '$R/out/Demo.pkg'"
  step hdiutil bash -c "cp -R '$A' '$R/dmgsrc/' && hdiutil create -quiet -volname Demo -srcfolder '$R/dmgsrc' -format UDZO -ov '$R/out/Demo.dmg'"
  # xcodebuild -exportArchive needs an .xcarchive: hand-made here (no project), exported without a team
  local X=$R/Demo.xcarchive; mkdir -p "$X/Products/Applications"; cp -R "$A" "$X/Products/Applications/"
  cat > "$X/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd"><plist version="1.0"><dict><key>ApplicationProperties</key><dict><key>ApplicationPath</key><string>Applications/Demo.app</string><key>CFBundleIdentifier</key><string>dev.inix.repro218</string><key>CFBundleShortVersionString</key><string>1.0</string><key>CFBundleVersion</key><string>1</string></dict><key>ArchiveVersion</key><integer>2</integer><key>CreationDate</key><date>2023-11-14T22:13:20Z</date><key>Name</key><string>Demo</string><key>SchemeName</key><string>Demo</string></dict></plist>
P
  cat > "$R/export.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd"><plist version="1.0"><dict><key>method</key><string>mac-application</string><key>signingStyle</key><string>manual</string><key>signingCertificate</key><string>-</string></dict></plist>
P
  step exportArchive xcodebuild -exportArchive -archivePath "$X" -exportOptionsPlist "$R/export.plist" -exportPath "$R/out/export"
  rm -rf "$R/pkgroot" "$R/dmgsrc" "$R/src" "$X"
}
for pass in natural:0 pinned:1; do n=${pass%:*}; p=${pass#*:}
  build "$n" a $p "$O"; sleep 3; mkdir -p "$O/deeper/more"; build "$n" b $p "$O/deeper/more"
done
echo "=====tools====="; sw_vers; xcodebuild -version; xcrun clang --version | head -1
# the artefact service of this runner does not serve downloads, so the runs travel through the log as base64 of a gzip tar
echo "=====INIX-218-TAR-BEGIN====="; tar -C "$O" -czf - . | base64 | fold -w 160; echo "=====INIX-218-TAR-END====="
