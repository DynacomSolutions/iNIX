#!/bin/bash
# 3.INIX-219: Apple's codesign on the iOS `.app` bundles that package_pif.py + swbuild produce from examples/swiftpm-resources (ad hoc, device and simulator).
set -u
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; rc=0
run() { echo "--- $*"; "$@" 2>&1; r=$?; echo "rc=$r"; [ $r -eq 0 ] || rc=1; }
for c in iphoneos iphonesimulator; do
  echo "##### $c"; mkdir "$W/$c"; ditto -x -k "${1:-docs/research/artifacts}/inix-219-ResApp-$c.zip" "$W/$c" || exit 1
  A=$W/$c/ResApp.app
  run codesign --verify --deep --strict --verbose=4 "$A"
  run codesign -d -vvv "$A"
  run plutil -p "$A/Info.plist"
  run ls "$A"
done
exit $rc
