#!/bin/bash
# Clean rebuild of every cell, then the negative tests. Writes $W/rc-all.txt for make_evidence.py.
set -u
D=${INIX_DATA:-$HOME/.inix}; W=${MACROS_SCRATCH:-$D/scratch/inix-085}
H=$(cd "$(dirname "$0")" && pwd)
rm -rf "$W"/b-* "$W/logs" "$W/plugin-build"; mkdir -p "$W/logs"
: > "$W/rc-all.txt"
EXP=(-Xswiftc -Xfrontend -Xswiftc -dump-macro-expansions)
"$H/build-fixture.sh" ios-debug arm64-apple-ios debug "${EXP[@]}" | tee -a "$W/rc-all.txt"
"$H/build-fixture.sh" ios-release arm64-apple-ios release | tee -a "$W/rc-all.txt"
"$H/build-fixture.sh" mac-release arm64-apple-macosx release "${EXP[@]}" | tee -a "$W/rc-all.txt"
"$H/build-fixture.sh" sim-debug arm64-apple-ios-simulator debug | tee -a "$W/rc-all.txt"
"$H/negative.sh" | tee -a "$W/rc-all.txt"
