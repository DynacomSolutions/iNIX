#!/bin/bash
# 4.INIX-598: build the Linux Metal shim, run the lab programs on the Vulkan device the environment gives (VK_DRIVER_FILES selects lavapipe), compare with the committed Mac capture.
#   scripts/metal-linux/run_gate.sh WORKDIR     SWIFTC, INIX_MTL_DEVICE and VK_DRIVER_FILES are honoured. Exit 0 only when every gate line passes.
set -u
cd "$(dirname "$0")/../.." || exit 2
W="$(mkdir -p "$1" && cd "$1" && pwd)"; fail=0
S=examples/vm-runtime-fixtures/src
scripts/metal-linux/runtime/build.sh "$W/build" $S/metalrun598.swift $S/metalload533.swift $S/metalrun.swift >"$W/build.log" 2>&1 || { tail -30 "$W/build.log"; exit 2; }
export INIX_MTL_TMPDIR="$W"
O="$PWD/docs/research/artifacts/inix-532/oracle-xcode26"
WIDE="$PWD/docs/research/artifacts/inix-127/oracle/wide/metal"
if [ ! -d "$O" ]; then
  O="$W/oracle-o"; mkdir -p "$O"
  for spec in \
    argbuf:examples/metal-wine-corpus/argbuf.metal \
    compute:examples/metal-wine-corpus/compute.metal \
    fconst:examples/metal-wine-corpus/fconst.metal \
    lab:examples/macos-lab/Resources/Lab.metal \
    labios:examples/ios-ipados-lab/Resources/Lab.metal \
    mesh:examples/metal-wine-corpus/mesh.metal \
    object:examples/metal-wine-corpus/object.metal \
    pipeline:examples/metal-pipeline/Shaders.metal \
    probe:examples/media-hw-probes/probes/metal/Probe.metal \
    render:examples/metal-wine-corpus/render.metal \
    shader:examples/appletools-fixtures/Shader.metal; do
    name="${spec%%:*}"; src="${spec#*:}"
    python3 -I scripts/appletools/msl.py compile "$src" "$O/$name-macosx.metallib" macosx || { echo "msl.py compile failed for $src"; exit 2; }
  done
  echo "compiled 11 oracle-o metallibs on the fly with scripts/appletools/msl.py"
fi
if [ ! -d "$WIDE" ]; then
  WIDE="$W/oracle-wide"; mkdir -p "$WIDE"
  for name in add_const div_arrays mul_arrays mul_swapped scale_floats sub_arrays sub_swapped; do
    src="examples/appletools-wide-fixtures/metal/$name.metal"
    python3 -I scripts/appletools/msl.py compile "$src" "$WIDE/$name-macosx.metallib" macosx || { echo "msl.py compile failed for $src"; exit 2; }
  done
  echo "compiled 7 float wide metallibs on the fly with scripts/appletools/msl.py (20 non-float precompiled Apple oracle metallibs absent in clean OSS tree)"
fi
INIX_598_MESH=1 timeout 300 "$W/build/metalrun598" "$O" "$WIDE" >"$W/linux.log" 2>&1; rc=$?; echo "metalrun598 exit $rc"; [ $rc = 0 ] || fail=1
grep -E "^(DEVICE|ERROR|SUMMARY)" "$W/linux.log" | cut -c1-200
python3 -I scripts/metal-linux/gate598.py docs/research/artifacts/inix-598/mac-xcode26.log "$W/linux.log" >"$W/gate.txt"; rc=$?; grep -E "^(DIFF|MISSING|NOREF|SKIPPED|gate598)" "$W/gate.txt" | cut -c1-200; [ $rc = 0 ] || fail=1
# the unchanged programs of 4.INIX-414: committed Mac hashes in docs/research/artifacts/inix-414/runner-log.txt
check414() {  # LIB KERNEL OP FNV
  l=$(timeout 60 "$W/build/metalrun" "$1" "$2" "$3" 2>&1 | grep RESULT); echo "$l"
  case "$l" in *"mismatches=0 fnv=$4 "*) ;; *) fail=1 ;; esac
}
check414 "$O/shader-macosx.metallib" add_arrays add fad0ab5b00723841
check414 "$WIDE/sub_arrays-macosx.metallib" sub_arrays sub dd37f135c56a41e9
check414 "$WIDE/scale_floats-macosx.metallib" scale_floats scale 82280a676adcca24
# the program of 4.INIX-533, mesh draw included
INIX_533_MESHDRAW=1 timeout 300 "$W/build/metalload533" "$O"/{argbuf,compute,fconst,lab,labios,mesh,pipeline,probe,render,shader}-macosx.metallib >"$W/load533.log" 2>&1; rc=$?
grep -E "^(RUN|SUMMARY)" "$W/load533.log" | cut -c1-120; [ $rc = 0 ] || fail=1
echo "run_gate: $([ $fail = 0 ] && echo PASS || echo FAIL)"; exit $fail
