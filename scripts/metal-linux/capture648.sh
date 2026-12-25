#!/bin/bash
# 4.INIX-648: the Mac side of the real-shape run of the llama.cpp and mlx kernels (docs/research/artifacts/inix-648/plan.txt, made by scripts/metal-linux/plan648.py).
# The corpus libraries it needs (mlx binary 18 MB, copy 10 MB, ...) are too big to commit, so the Mac builds them from examples/metal-real-corpus with the commands of
# scripts/metal-wine/oracle540.sh and prints each one's sha256 next to the 4.INIX-540 oracle's (docs/research/artifacts/inix-540/oracle-xcode26.txt): Linux runs the
# oracle's libraries, so equal hashes mean both sides ran the same bytes. Then it runs the plan with examples/vm-runtime-fixtures/src/metalcorpus611.swift in chunks of
# 20 cases, each in its own process with a time limit. scripts/metal-linux/gate611.py compares the log with a Linux run (scripts/metal-linux/run648.sh).
# Run by xctest-oracle.yml (script=this file, runner=xcode26). Always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
W="${RUNNER_TEMP:-/tmp}/inix648"; rm -rf "$W"; mkdir -p "$W/libs"
A=docs/research/artifacts/inix-648
echo "=== 648 HOST"; sw_vers; xcodebuild -version; shasum -a 256 "$A/plan.txt"
xcrun metal --version >/dev/null 2>&1 || { to 600 xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -5; }
xcrun metal --version 2>&1 | head -2
echo "=== 648 BUILD"; to 600 xcrun -sdk macosx swiftc -swift-version 5 -O -o "$W/run648" examples/vm-runtime-fixtures/src/metalcorpus611.swift 2>&1 | tail -30; ls -l "$W/run648" 2>&1 | tail -1
echo "=== 648 LIBS"
python3 - "$PWD" "$W/libs" <<'PY'
import hashlib, json, os, re, subprocess, sys
R, out = sys.argv[1], sys.argv[2]
C = os.path.join(R, "examples/metal-real-corpus"); pins = json.load(open(os.path.join(C, "pins.json")))
want = sorted({l.split()[3] for l in open(os.path.join(R, "docs/research/artifacts/inix-648/plan.txt")) if l.startswith("case ")})
oracle = {}
for l in open(os.path.join(R, "docs/research/artifacts/inix-540/oracle-xcode26.txt")):
    m = re.match(r"RESULT (\S+) macosx .*sha256=(\w+)", l)
    if m: oracle[m.group(1)] = m.group(2)
for p in pins["projects"]:
    root = os.path.join(C, p["name"]); inc = {root}
    for f in p["files"] + p.get("headers", []): inc.add(os.path.dirname(os.path.join(root, f["path"])))
    flags = [x for d in sorted(inc) for x in ("-I", d)]
    for f in p["files"]:
        key = f"{p['name']}/{f['path']}"; name = key.replace("/", "__") + "@macosx.metallib"
        if name not in want: continue
        src = os.path.join(root, f["path"]); air = os.path.join(out, name[:-9] + ".air"); lib = os.path.join(out, name)
        a = subprocess.run(["xcrun", "-sdk", "macosx", "metal", *flags, "-c", src, "-o", air], capture_output=True, text=True, cwd=os.path.dirname(src))
        b = subprocess.run(["xcrun", "-sdk", "macosx", "metallib", air, "-o", lib], capture_output=True, text=True) if a.returncode == 0 else None
        sha = hashlib.sha256(open(lib, "rb").read()).hexdigest() if b and b.returncode == 0 else "-"
        print(f"LIB {name} sha256={sha} oracle={oracle.get(key, '-')} {'same' if sha == oracle.get(key) else 'DIFFERENT'} | {(a.stderr or (b.stderr if b else ''))[:200]}", flush=True)
PY
n=$(grep -c '^end' "$A/plan.txt")
echo "=== 648 BEGIN capture cases=$n"
for ((i = 0; i < n; i += 20)); do
  echo "=== 648 CHUNK $i"; to 300 "$W/run648" "$PWD/$A/plan.txt" "$W/libs" "$i" 20 2>&1 | grep -v '^DEVICE' ; echo "chunk $i exit ${PIPESTATUS[0]}"
done
"$W/run648" "$PWD/$A/plan.txt" "$W/libs" 0 0 2>&1 | grep '^DEVICE'
echo "=== 648 END capture"
