#!/bin/bash
# 4.INIX-646: the Mac side of the float-function measurement. Builds examples/vm-runtime-fixtures/src/fx646.metal (fast math, as the corpus) and fx646.swift against Apple's Metal,
# prints the library (FXLIB, so Linux runs the same bytes) and runs fx646 over every float input. Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27).
# FX646_CHUNKS and FX646_REF_EVERY (fx646's arguments) can shorten a run. Always exits 0 so every step reports.
# capture646-tables.sh prints the whole dumps (every input) and nothing else; capture646-log2.sh the same for log2 alone. The whole range takes longer than one 30-minute job, so the links capture646-<start>-<chunks>.sh run the contiguous slice of chunks start ..< start + chunks.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
W="${RUNNER_TEMP:-/tmp}/inix646"; rm -rf "$W"; mkdir -p "$W"
S=examples/vm-runtime-fixtures/src
echo "=== 646 HOST"; sw_vers; xcodebuild -version; sysctl -n hw.ncpu hw.memsize machdep.cpu.brand_string
echo "=== 646 BUILD"; to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -o "$W/fx646" "$S/fx646.swift" 2>&1 | tail -30; ls -l "$W/fx646" 2>&1 | tail -1
echo "=== 646 FIXTURE"; xcrun metal --version >/dev/null 2>&1 || { to 600 xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -5; }
to 300 xcrun -sdk macosx metal -std=metal3.1 -mmacosx-version-min=14.0 -o "$W/fx646.metallib" "$S/fx646.metal" 2>&1 | tail -20
ls -l "$W/fx646.metallib"; xxd -p -c 2000 "$W/fx646.metallib" | sed 's/^/FXLIB /'   # short lines: one 250 KB line cut the job log off
echo "=== 646 BEGIN"
if [ "$(basename "$0")" = capture646-tables.sh ]; then export FX646_DUMP_STRIDE=1 FX646_DUMP_ONLY=u_rcp,u_rsqrt,u_exp2,u_log2,u_sinpi,u_cospi; FX646_CHUNKS=0; fi   # whole dumps only
if [ "$(basename "$0")" = capture646-log2.sh ]; then export FX646_DUMP_STRIDE=1 FX646_DUMP_ONLY=u_log2; FX646_CHUNKS=0; fi   # every log2 binade dumped
SLICE=(); if [[ "$(basename "$0")" =~ ^capture646-([0-9]+)-([0-9]+)\.sh$ ]]; then FX646_CHUNKS=${BASH_REMATCH[2]}; SLICE=("${BASH_REMATCH[1]}"); fi
to 1500 "$W/fx646" "$W/fx646.metallib" "${FX646_CHUNKS:-1024}" "${FX646_REF_EVERY:-1}" "${SLICE[@]}" 2>&1; echo "fx646 exit $?"
echo "=== 646 END"
