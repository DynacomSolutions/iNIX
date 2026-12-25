#!/bin/bash
# 10.INIX-721 (review of #1086): the call-arity and mixed address-space fixtures on the Vulkan device the environment gives (VK_DRIVER_FILES selects lavapipe), compared
# with the committed Mac capture (Xcode 27, run 42241568410) through gate611.
#   scripts/metal-linux/run_fx721.sh WORKDIR     SWIFTC and VK_DRIVER_FILES are honoured.
# A plan case with no record in the Mac capture is pending (fx_arity_a6 and b6: their sources are new and no Mac run captured them). It is listed and skipped, never counted as equal.
# Fails when Linux could not run a case the Mac ran (linux-error), lost a case (missing) or differs from the Mac (different). Near results are counted and printed.
set -u
cd "$(dirname "$0")/../.." || exit 2
W="$(mkdir -p "$1" && cd "$1" && pwd)"
A=docs/research/artifacts/inix-721; MAC=$A/mac-capture-xcode27.txt
if [ "${INIX_FX721_LIBS+set}" = set ]; then
  LIBS="$INIX_FX721_LIBS"
  if [ -z "$LIBS" ] || [ ! -d "$LIBS" ] || [ -z "$(find "$LIBS" -maxdepth 1 -name '*.metallib' -print -quit 2>/dev/null)" ]; then
    echo "ERROR: INIX_FX721_LIBS is set to '$LIBS', which is missing or contains no *.metallib files" >&2
    echo "run_fx721: FAIL" >&2
    exit 1
  fi
else
  LIBS="$PWD/$A/libs"
fi
scripts/metal-linux/runtime/build.sh "$W/build" examples/vm-runtime-fixtures/src/metalcorpus611.swift >"$W/build.log" 2>&1 || { tail -30 "$W/build.log"; exit 2; }
if [ ! -d "$LIBS" ] || [ -z "$(find "$LIBS" -maxdepth 1 -name '*.metallib' -print -quit 2>/dev/null)" ]; then
  n_cases=$(grep -c '^case ' "$A/plan.txt" || true)
  echo "SKIP: precompiled Apple metallib fixtures absent at $LIBS ($n_cases planned fx721 cases skipped; clean OSS tree contains no committed Apple metallibs)"
  echo "run_fx721: SKIP ($n_cases precompiled Apple oracle cases absent; runtime build OK)"
  exit 0
fi
python3 -I - "$A/plan.txt" "$MAC" "$W/plan.txt" <<'PY' || exit 2
import re, sys
plan, mac, out = sys.argv[1:]
have = {m.group(1) for line in open(mac, errors="replace") for m in [re.search(r"(?:HEX|ERROR|SKIP) (.+?@[a-z]+:[^.\s]+)", line)] if m}
keep, pend, cur, case = [], [], [], None
for line in open(plan):
    if line.startswith("case "): case = line.split()[1]; cur = [line]
    elif case and line.startswith("end"):
        cur.append(line)
        if case in have: keep += cur
        else: pend.append(case)
        case = None
    elif case: cur.append(line)
open(out, "w").write("".join(keep))
for c in pend: print("PENDING", c, "(no Mac capture; skipped)")
print("cases", sum(l.startswith("case ") for l in keep), "pending", len(pend))
PY
export INIX_MTL_TMPDIR="$W" INIX_MTL_FENCE_TIMEOUT_MS="${INIX_MTL_FENCE_TIMEOUT_MS:-60000}"
timeout 1200 "$W/build/metalcorpus611" "$W/plan.txt" "$LIBS" >"$W/linux.log" 2>&1; echo "metalcorpus611 exit $?"
grep -E "^(DEVICE|SUMMARY)" "$W/linux.log" | cut -c1-200
python3 -I scripts/metal-linux/gate611.py "$MAC" "$W/linux.log" --plan "$W/plan.txt" >"$W/gate.txt"
grep -E "^(NEAR|DIFFERENT|LINUX-ERROR|MISSING|project|gate611)" "$W/gate.txt" | cut -c1-240
tail -1 "$W/gate.txt" | grep -qE "different 0, linux-error 0, mac-error [0-9]+, no-output [0-9]+, missing 0$" && { echo "run_fx721: PASS"; exit 0; }
echo "run_fx721: FAIL"; exit 1
