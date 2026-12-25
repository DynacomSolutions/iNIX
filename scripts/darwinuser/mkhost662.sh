#!/bin/sh
# 10.INIX-662: build examples/xctest-oracle/toolhost.tar.gz on Linux: ToolHost.app (fixtures/toolhost.m, a Foundation-only test host) with
# UnitTests.xctest and SwiftTests.xctest from bundles-avail.tar.gz in its PlugIns, and xcconfig (fixtures/xcconfig.m), which writes the
# XCTestConfiguration a hosted run reads. The Mac oracle (oracle662.sh) and the Linux run (hosted_oracle.py) use the same files.
#   scripts/darwinuser/mkhost662.sh SDK [OUT]     SDK = an iPhoneSimulator.sdk; OUT defaults to examples/xctest-oracle/toolhost.tar.gz
set -eu
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
sdk=$1; out=${2:-$repo/examples/xctest-oracle/toolhost.tar.gz}
w=$(mktemp -d "${TMPDIR:-/tmp}/mkhost662.XXXXXX"); trap 'rm -rf "$w"' EXIT
cc() { clang --target=arm64-apple-ios17.0-simulator -isysroot "$sdk" -fuse-ld=lld -fobjc-arc -O1 -framework Foundation "$@"; }
mkdir -p "$w/a" "$w/o/ToolHost.app/PlugIns"
tar -C "$w/a" -xzf "$repo/examples/xctest-oracle/bundles-avail.tar.gz"
cc "$here/fixtures/toolhost.m" -o "$w/o/ToolHost.app/ToolHost"
cc "$here/fixtures/xcconfig.m" -o "$w/o/xcconfig"
cp "$here/fixtures/toolhost-Info.plist" "$w/o/ToolHost.app/Info.plist"; printf 'APPL????' >"$w/o/ToolHost.app/PkgInfo"
for b in UnitTests SwiftTests; do cp -R "$w/a/iossimulator/UIProbe.app/PlugIns/$b.xctest" "$w/o/ToolHost.app/PlugIns/"; done
tar -C "$w/o" --sort=name --owner=0 --group=0 --numeric-owner --mtime=@0 -cf - ToolHost.app xcconfig | gzip -n9 >"$out"
echo "$out"
