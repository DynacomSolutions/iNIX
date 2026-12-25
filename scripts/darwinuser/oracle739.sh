#!/bin/bash
# 10.INIX-739: Mac oracle for scripts/darwinuser/pair739.sh (the non-watch-launch cells of codesign-verify-inix-178/179/435.yml).
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle739.sh. Output is between "=== INIX-739" markers.
# Only Apple's command-line tools are run; nothing is disassembled.
cd "$(dirname "$0")/../.." || exit 1
xcrun simctl list runtimes
bash scripts/darwinuser/pair739.sh
exit 0
