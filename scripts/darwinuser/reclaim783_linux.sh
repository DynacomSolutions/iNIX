#!/bin/bash
# 10.INIX-783: the deferred reclamation ring under dxrun, against the Mac record (docs/research/artifacts/inix-783/mac-oracle-rc-*.txt):
# fixtures/reclaim783.c as a macOS program (darwin-run) and as an iOS simulator program (sim-run), the same sections as
# reclaim783_mac.sh except the root child one (no task_for_pid of a suspended child here); a malloc program on a terminal prints no xzm
# notice; fixtures/reclaim783_stress.c keeps its bytes with the ring in use. Exit 1 on any difference.
#   bash scripts/darwinuser/reclaim783_linux.sh OUT [MAC_RECORD]
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:?usage: reclaim783_linux.sh OUT [MAC_RECORD]}; MAC=${2:-$HERE/../../docs/research/artifacts/inix-783/mac-oracle-rc-43696727286.txt}
: "${INIX_CLANG:?}" "${INIX_SDK_MACOSX:?}" "${INIX_SDK_IPHONESIMULATOR:?}" "${INIX_DARWIN_RUN:?}" "${INIX_SIM_RUN:?}"
mkdir -p "$OUT"; export TMPDIR=${TMPDIR:-$OUT}
mac() { "$INIX_CLANG" --target=arm64-apple-macos14.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 -o "$OUT/$1" "$2" || exit 1; }
mac reclaim783 "$HERE/fixtures/reclaim783.c"; mac reclaim783_stress "$HERE/fixtures/reclaim783_stress.c"
printf '#include <stdio.h>\n#include <stdlib.h>\nint main(void){void*p=malloc(100);free(p);puts("hi");return 0;}\n' > "$OUT/hi.c"; mac hi "$OUT/hi.c"
"$INIX_CLANG" --target=arm64-apple-ios17.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -O1 -o "$OUT/reclaim783-sim" "$HERE/fixtures/reclaim783.c" || exit 1
L=$OUT/linux.txt
{
  echo "== macOS host, user:"; timeout 120 "$INIX_DARWIN_RUN" 100 "$OUT/reclaim783" 2>/dev/null; echo "== rc $?"
  echo "== macOS host, user, direct:"; timeout 120 "$INIX_DARWIN_RUN" 100 "$OUT/reclaim783" direct 2>/dev/null; echo "== rc $?"
  echo "== macOS host, malloc program on a terminal:"; timeout 120 script -qec "$INIX_DARWIN_RUN 100 $OUT/hi" /dev/null 2>&1 | tr -d '\r' | sed 's/^/hi-tty: /'; echo "== rc $?"
  echo "== iOS simulator:"; SIMHOME=$OUT/simhome timeout 300 "$INIX_SIM_RUN" 240 "$OUT/reclaim783-sim" 2>/dev/null; echo "== rc $?"
  echo "== iOS simulator, direct:"; SIMHOME=$OUT/simhome timeout 300 "$INIX_SIM_RUN" 240 "$OUT/reclaim783-sim" direct 2>/dev/null; echo "== rc $?"
  echo "== stress:"; timeout 600 "$INIX_DARWIN_RUN" 500 "$OUT/reclaim783_stress" 2>/dev/null; echo "== rc $?"
} > "$L" 2>&1
python3 -I - "$MAC" "$L" <<'EOF'
import re, sys
def sections(path):
    out, cur = {}, None
    for l in open(path, errors="replace").read().splitlines():
        m = re.match(r"== (macOS host[^:]*|iOS simulator[^:]*|stress):$", l)
        if m:
            cur = re.sub(r" \(com\.apple[^)]*\)", "", m.group(1)); out[cur] = []; continue
        if cur is None: continue
        if l.startswith("== rc "): out[cur].append(l); cur = None; continue
        if l.startswith(("rc783: ", "stress: ")): out[cur].append(l)
        elif l.startswith("hi-tty: "): out[cur].append("hi-tty: xzm notice" if "xzm" in l else "hi-tty: hi" if l.endswith("hi") else "")
        elif "Killed" in l or "signal 9" in l: pass
    return {k: [x for x in v if x] for k, v in out.items()}
mac, lin = sections(sys.argv[1]), sections(sys.argv[2])
eq = diff = 0
for k in [k for k in lin if k != "stress"]:
    if k not in mac: print("DIFF  %s: no Mac section" % k); diff += 1; continue
    if lin[k] == mac[k]: eq += 1; print("EQ    %s" % k); continue
    diff += 1; print("DIFF  %s\n      Mac   %s\n      Linux %s" % (k, mac[k], lin[k]))
st = lin.get("stress", [])
if any(l.startswith("stress: done, 0 bad bytes") for l in st) and "== rc 0" in st: eq += 1; print("EQ    stress (0 bad bytes, rc 0)")
else: diff += 1; print("DIFF  stress %s" % st)
print("reclaim783: %d EQ, %d DIFF" % (eq, diff))
sys.exit(1 if diff else 0)
EOF
