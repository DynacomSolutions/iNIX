#!/bin/bash
# 10.INIX-926: Mac oracle for the sys814.c iopolicy mode (workflow xctest-oracle.yml, runner xcode27): the mode must print "sys814: iopolicy ok" on the Mac.
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d "${TMPDIR:-/tmp}/inix-926b.XXXXXX")
xcrun clang -O1 -o "$W/sys814" scripts/darwinuser/fixtures/sys814.c && "$W/sys814" iopolicy; echo "=== INIX-926b iopolicy exit $?"
rm -rf "$W"
exit 0
