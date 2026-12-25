#!/bin/bash
# 3.INIX-357: Apple's codesign on the swbuild-signed macOS lab app (zip fixture), incl. the plug-in DER entitlements blob.
set -u
Z=${1:-docs/research/artifacts/inix-357-MacLab.app.zip}; W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
ditto -x -k "$Z" "$W" || exit 1
A=$W/MacLab.app; P=$A/Contents/PlugIns/LabPlugIn.bundle
run() { echo "--- $*"; "$@" 2>&1; echo "rc=$?"; }
run codesign --verify --deep --strict --verbose=4 "$A"
run codesign --verify --deep --strict --verbose=4 "$P"
run codesign -d --entitlements :- --xml "$P"
run codesign -d -vvv "$P"
run spctl -a -vv -t exec "$A"
