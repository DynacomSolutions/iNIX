#!/bin/bash
# 10.INIX-771: Mac oracle for scripts/darwinuser/spawn771.sh (the spawn part of cell watchos-sim-probes in runtime-sim.yml).
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle771.sh. Output is between "=== INIX-771" markers.
# Only Apple's command-line tools are run; nothing is disassembled.
cd "$(dirname "$0")/../.." || exit 1
xcrun simctl list runtimes
bash scripts/darwinuser/spawn771.sh
exit 0
