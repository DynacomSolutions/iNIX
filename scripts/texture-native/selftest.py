#!/usr/bin/env python3
"""Self-test of the native TextureConverter stand-in tc27 (4.INIX-545). Standard library only.

  INIX_TC27=/path/to/tc27 selftest.py     runs every case of examples/texture-fixtures/cases.txt through tc27 and compares with the Xcode 27.0 Mac output
  selftest.py                              without a binary: checks cases27.json against cases.txt and the committed oracle only

cases27.json is the expectation per case: `equal` (tc27 must write the oracle's bytes), `refused` (tc27 must exit 3 and write nothing), `no-oracle` (the Mac run wrote no file).
A case that is written but differs fails; so does an `equal` case that is refused. Build with build.sh (pinned NVTT, see PINS)."""
import json, os, shlex, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
X26 = os.environ.get("TC27_XCODE") == "26"  # 4.INIX-600: compare --xcode=26 with the Xcode 26.0 oracle and cases26.json
ORA = os.environ.get("TC27_ORACLE") or os.path.join(ROOT, "docs/research/artifacts/inix-528/" + ("oracle" if X26 else "oracle-xcode27") + "/tex")  # TC27_ORACLE: another oracle directory (4.INIX-606)
FX = os.path.join(ROOT, "examples/texture-fixtures")
KTX2_MAGIC = b"\xabKTX 20\xbb\r\n\x1a\n"


def has_oracle(ora):
    return os.path.isdir(ora) and any(f.endswith(".ktx2") for f in os.listdir(ora))


def main():
    exp = json.load(open(os.path.join(HERE, "cases26.json" if X26 else "cases27.json")))
    cases = [l.rstrip("\n").split("|", 2) for l in open(f"{FX}/cases.txt", encoding="utf-8") if l.strip() and not l.startswith("#")]
    assert sorted(exp) == sorted(c[0] for c in cases), "cases27.json does not list the cases of cases.txt"
    oracle = has_oracle(ORA)
    if oracle:
        for n, st in exp.items(): assert (st == "no-oracle") == (not os.path.exists(f"{ORA}/{n}.ktx2")), (n, st)
    exe = os.environ.get("INIX_TC27")
    counts = {k: sum(v == k for v in exp.values()) for k in sorted(set(exp.values()))}
    if not exe or not os.path.exists(exe):
        if os.environ.get("CI") and exe: print("error: INIX_TC27 set but missing", file=sys.stderr); return 1
        print(f"skip: no tc27 binary (INIX_TC27); expectation table consistent ({'with' if oracle else 'without'} oracle):", counts); return 0
    bad = []
    with tempfile.TemporaryDirectory() as t:
        for n, inp, args in cases:
            out = f"{t}/{n}.ktx2"
            r = subprocess.run([exe] + ([f"--xcode={os.environ['TC27_XCODE']}"] if os.environ.get("TC27_XCODE") else []) + shlex.split(args) + [f"--output={out}", f"{FX}/{inp}"], capture_output=True, text=True, cwd=ROOT)
            if r.returncode == 3:
                st = "wrote-and-refused" if os.path.exists(out) else "refused"
            elif r.returncode:
                st = "error"
            elif oracle:
                st = "equal" if os.path.exists(f"{ORA}/{n}.ktx2") and open(out, "rb").read() == open(f"{ORA}/{n}.ktx2", "rb").read() else "DIFFERS"
            else:
                got = open(out, "rb").read() if os.path.exists(out) else b""
                st = "equal" if got.startswith(KTX2_MAGIC) and len(got) >= 80 else "invalid-ktx2"
            if st != exp[n] and not (exp[n] == "no-oracle" and st in ("refused", "DIFFERS", "equal")): bad.append((n, exp[n], st, r.stderr.strip()[-80:]))
    for b in bad: print("FAIL", *b)
    mode = "oracle" if oracle else "no-oracle (valid KTX2)"
    print(f"tc27 ({mode}): {len(exp) - len(bad)} of {len(exp)} cases as expected", counts)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
