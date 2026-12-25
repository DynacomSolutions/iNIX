#!/bin/bash
# 4.INIX-598: the Mac side of the Metal-on-Linux gate. Builds examples/vm-runtime-fixtures/src/metalrun598.swift against Apple's Metal and runs it on the Xcode-built corpus
# libraries (docs/research/artifacts/inix-532/oracle-xcode<N>, byte-equal to the Linux-written ones). The full output buffers and render targets go to the log between markers;
# scripts/metal-linux/gate598.py compares them with the Linux run. Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
W="${RUNNER_TEMP:-/tmp}/inix598"; rm -rf "$W"; mkdir -p "$W"
XV=26; xcodebuild -version | grep -q "Xcode 27" && XV=27
O=docs/research/artifacts/inix-532/oracle-xcode$XV
echo "=== 598 HOST"; sw_vers; xcodebuild -version; system_profiler SPDisplaysDataType 2>/dev/null | grep -E "Chipset|Metal" | head -4
echo "=== 598 BUILD"; to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -o "$W/run598" examples/vm-runtime-fixtures/src/metalrun598.swift 2>&1 | tail -30; ls -l "$W/run598" 2>&1 | tail -1
echo "=== 598 BEGIN capture xcode$XV"; to 600 "$W/run598" "$PWD/$O" "$PWD/docs/research/artifacts/inix-127/oracle/wide/metal" 2>&1; echo "exit $?"; echo "=== 598 END capture"
# the mesh and object draws in their own process: 4.INIX-533 saw the paravirtual GPU crash on mesh draws; a crash here is a result
echo "=== 598 BEGIN mesh xcode$XV"; INIX_598_MESH=1 to 300 "$W/run598" "$PWD/$O" 2>&1 | grep -E "^(DEVICE|CASE (mesh|object)|HEX (mesh|object)|ERROR|SUMMARY)"; echo "exit ${PIPESTATUS[0]}"; echo "=== 598 END mesh"
# the lab programs of 4.INIX-414 and 4.INIX-533 on the same libraries, as a control for the Linux runs of the same programs
echo "=== 598 BEGIN lab-programs"
to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -o "$W/load533" examples/vm-runtime-fixtures/src/metalload533.swift 2>&1 | tail -5
to 300 "$W/load533" "$PWD/$O"/{compute,fconst,argbuf,pipeline,render,lab,probe,shader}-macosx.metallib 2>&1 | grep -E "^(RUN|SUMMARY|LOAD)"; echo "exit ${PIPESTATUS[0]}"
echo "=== 598 END lab-programs"
echo "=== 598 END"
