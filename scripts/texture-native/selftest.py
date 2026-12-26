#!/usr/bin/env python3
"""Self-test of the native TextureConverter stand-in tc27 (4.INIX-545). Standard library only.

  INIX_TC27=/path/to/tc27 selftest.py     runs every case of examples/texture-fixtures/cases.txt through tc27 and compares with the Xcode 27.0 Mac output
  selftest.py                              without a binary: checks cases27.json against cases.txt and the committed oracle only

cases27.json is the expectation per case: `equal` (tc27 must write the oracle's bytes), `refused` (tc27 must exit 3 and write nothing), `no-oracle` (the Mac run wrote no file).
A case that is written but differs fails; so does an `equal` case that is refused. Build with build.sh (pinned NVTT, see PINS)."""
import hashlib, json, os, shlex, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
X26 = os.environ.get("TC27_XCODE") == "26"  # 4.INIX-600: compare --xcode=26 with the Xcode 26.0 oracle and cases26.json
ORA = os.environ.get("TC27_ORACLE") or os.path.join(ROOT, "docs/research/artifacts/inix-528/" + ("oracle" if X26 else "oracle-xcode27") + "/tex")  # TC27_ORACLE: another oracle directory (4.INIX-606)
ORACLE_SHA256 = os.environ.get("TC27_ORACLE_SHA256") or os.path.join(ROOT, "docs/research/artifacts/inix-606/oracle606-41136181665.json")
FX = os.path.join(ROOT, "examples/texture-fixtures")


def has_oracle(ora):
    return os.path.isdir(ora) and any(f.endswith(".ktx2") for f in os.listdir(ora))


def load_sha256():
    if X26 or not os.path.exists(ORACLE_SHA256):
        return {}, set()
    row = json.load(open(ORACLE_SHA256, encoding="utf-8")).get("lists", {}).get("fixtures")
    if not row:
        return {}, set()
    return row.get("sha256", {}), {v["case"] for v in row.get("varies", [])}


def main():
    exp = json.load(open(os.path.join(HERE, "cases26.json" if X26 else "cases27.json")))
    cases = [l.rstrip("\n").split("|", 2) for l in open(f"{FX}/cases.txt", encoding="utf-8") if l.strip() and not l.startswith("#")]
    assert sorted(exp) == sorted(c[0] for c in cases), "cases27.json does not list the cases of cases.txt"
    oracle = has_oracle(ORA)
    sha_map, varies = ({}, set()) if oracle else load_sha256()
    use_sha = bool(sha_map) and not oracle
    if oracle:
        for n, st in exp.items(): assert (st == "no-oracle") == (not os.path.exists(f"{ORA}/{n}.ktx2")), (n, st)
    elif use_sha:
        for n, st in exp.items(): assert (st == "no-oracle") == (n not in sha_map), (n, st)
    exe = os.environ.get("INIX_TC27")
    counts = {k: sum(v == k for v in exp.values()) for k in sorted(set(exp.values()))}
    mode = "oracle" if oracle else ("sha256" if use_sha else "no-oracle (not compared)")
    if not exe or not os.path.exists(exe):
        if os.environ.get("CI") and exe: print("error: INIX_TC27 set but missing", file=sys.stderr); return 1
        print(f"skip: no tc27 binary (INIX_TC27); expectation table consistent ({mode}):", counts); return 0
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
            elif use_sha:
                if n in varies:
                    st = "not-compared"
                elif n in sha_map:
                    got_sha = hashlib.sha256(open(out, "rb").read()).hexdigest() if os.path.exists(out) else ""
                    st = "equal" if got_sha == sha_map[n] else "DIFFERS"
                else:
                    st = "no-oracle" if exp[n] == "no-oracle" else "not-compared"
            else:
                st = "not-compared"
            if st != exp[n] and not (exp[n] == "no-oracle" and st in ("refused", "DIFFERS", "equal")): bad.append((n, exp[n], st, r.stderr.strip()[-80:]))
    for b in bad: print("FAIL", *b)
    print(f"tc27 ({mode}): {len(exp) - len(bad)} of {len(exp)} cases as expected", counts)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
