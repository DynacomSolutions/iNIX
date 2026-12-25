#!/bin/sh
# 10.INIX-805: the pre-filtered patch scan must patch every image byte for byte as the every-word scan does. Runs each PROGRAM under
# DXRUN_PATCH_CHECK=1 (dxrun patches each instruction section both ways and stops on the first differing word) and needs dxrun's
# "N bytes patched identically" line with N > 0. DXRUN, DXROOT and QEMU as for scripts/darwinuser/run.sh.
#   sh scripts/darwinuser/patch805_check.sh 'PROGRAM ARGS' ...      e.g. "$NODE -e 0" "$BUN -e 0"
# For the probe binaries: DXRUN_PATCH_CHECK=1 python3 scripts/cargo-apple/ci.py ... (every test binary of both triples is checked).
set -u
here=$(cd "$(dirname "$0")" && pwd)
fail=0
for c in "$@"; do
    # shellcheck disable=SC2086
    out=$(DXRUN_PATCH_CHECK=1 sh "$here/run.sh" 300 $c 2>&1 >/dev/null)
    line=$(printf '%s\n' "$out" | grep 'DXRUN_PATCH_CHECK' | tail -1)
    n=$(printf '%s\n' "$line" | sed -n 's/.*DXRUN_PATCH_CHECK: \([0-9]*\) bytes patched identically.*/\1/p')
    if [ -n "$n" ] && [ "$n" -gt 0 ]; then echo "ok $n bytes: $c"; else echo "FAIL: $c: ${line:-no DXRUN_PATCH_CHECK line}"; fail=1; fi
done
exit $fail
