#!/usr/bin/env python3 -I
"""Verdict for run.sh: verdict.py SUMS N | --self-test. SUMS holds unset-1..N and, if present, set-1..N (lines `sha256 path`).
2.INIX-412 expected the runs without SWIFT_DETERMINISTIC_HASHING to differ; since 2.INIX-420 (patch 0013, sorted keys in the plist writer) exit 0 means every run is
identical to the others in its mode: 0 differing files without the variable and, when run, with it."""
import itertools, sys

def load(p): return dict(l.split(None, 1)[::-1] for l in open(p).read().splitlines())
def diff(a, b): return sorted(f for f in a.keys() | b.keys() if a.get(f) != b.get(f))
def judge(runs):
    """runs = {"unset": [dict...], "set": [dict...]} -> (ok, files differing among unset runs, files differing among set runs)"""
    d = lambda m: sorted({f for a, b in itertools.combinations(runs[m], 2) for f in diff(a, b)})
    u, s = d("unset"), d("set")
    return not u and not s, u, s

if sys.argv[1:] == ["--self-test"]:
    a, b = {"x": "1", "y": "2"}, {"x": "1", "y": "3"}
    assert judge({"unset": [a, a], "set": [a, a]}) == (True, [], [])
    assert judge({"unset": [a, b], "set": [a, a]}) == (False, ["y"], [])
    assert not judge({"unset": [a, a], "set": [a, b]})[0] and not judge({"unset": [a, a], "set": [a, {"x": "1"}]})[0]
    assert judge({"unset": [a, a, a], "set": []})[0]   # a run without the set mode (swbapp/run.sh)
    print("self-test ok"); sys.exit(0)
S, N = sys.argv[1], int(sys.argv[2])
import os
ok, u, s = judge({m: [load(f"{S}/{m}-{i}") for i in range(1, N + 1)] if os.path.exists(f"{S}/{m}-1") else [] for m in ("unset", "set")})
print(f"unset: {len(u)} files differ between runs: {u}"); print(f"set:   {len(s)} files differ between runs: {s}" if os.path.exists(f"{S}/set-1") else "set:   not run")
print("verdict:", "ok (the Swift Build app is identical in every run of each mode that was run)" if ok else "NOT ok"); sys.exit(0 if ok else 1)
