#!/bin/bash
# 10.INIX-675: Mac oracle for the paired iPhone and Apple Watch simulator lane (scripts/darwinuser/pair675.sh).
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle675.sh. Output is between "=== INIX-675" markers.
# Only Apple's command-line tools are run; nothing is disassembled.
cd "$(dirname "$0")/../.." || exit 1
xcrun simctl list runtimes
bash scripts/darwinuser/pair675.sh
exit 0
