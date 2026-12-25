#!/bin/bash
# 10.INIX-758: Mac oracle for the host identity (IOPlatformExpertDevice, IOPlatformUUID, gethostuuid) and KERN_PROCARGS2 answers.
# Dispatch: gh workflow run xctest-oracle.yml -f ref=<branch> -f script=scripts/darwinuser/oracle758.sh
# Builds fixtures/probe758.c (its raw MIG section runs only with PROBE758_RAW=1, under dxrun: the Mac kills a process that sends that hand-made message) with the Mac's clang and prints its output between markers; the dxrun run of the Linux-built probe must print the same (plus the raw lines of PROBE758_RAW=1).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); w=${RUNNER_TEMP:-/tmp}/oracle758; mkdir -p "$w"
sw_vers
clang -O1 -o "$w/probe758" "$here/fixtures/probe758.c" -framework IOKit -framework CoreFoundation
echo "=== probe758 begin"; "$w/probe758"; echo "=== probe758 end"
echo "=== ioreg begin"; ioreg -rd1 -c IOPlatformExpertDevice | sed -E 's/("IOPlatform(UUID|SerialNumber)" = ")[^"]*/\1<redacted>/; s/("(serial-number|platform-uuid|mlb-serial-number)" = )<[^>]*>/\1<redacted>/'; echo "=== ioreg end"
