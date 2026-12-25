#!/usr/bin/env python3 -I
"""3.INIX-393: ask Apple's `codesign --validate-constraint` about entitlement query tuples and a few more operator shapes, one plist per probe.

  vm_constraint_query.py        prints `PROBE <json plist> rc=N msg=...` per probe (bytes are written as {"$data": hex}); the probe set is the last roundN generator
Probes are built in the script, not in constraint_cases.py, because the tuple space is searched by program. Apple's replies (the accepted ones above all) become cases of the oracle.
"""
import json, plistlib, subprocess, sys, tempfile, os, itertools

def show(v): return json.dumps(v, default=lambda b: {"$data": b.hex()})
def ent(*tuples): return {"entitlements": {"$query": [list(t) for t in tuples]}}
ARGS = ["a", 1, True, b"x", ["a"], {"a": 1}]

def ROUND():
    for first in [*range(0, 40), True, False, -1, 1000]:
        yield ent([first])
        for x in ARGS: yield ent([first, x])
        yield ent([first, "a", "b"]); yield ent([first, "a", 1]); yield ent([first, 1, 1])
    for k in ("$or-array", "$and-array", "$in-array", "$not", "$or", "$and"):
        yield {k: [{"signing-identifier": "a"}]}; yield {k: [{"signing-identifier": "a"}, {"team-identifier": "T"}]}; yield {k: {"signing-identifier": "a"}}
    yield {"developer-mode": True}; yield {"$or-array": []}

with tempfile.TemporaryDirectory() as t:
    for v in ROUND():
        p = os.path.join(t, "c.plist"); plistlib.dump(v, open(p, "wb"), fmt=plistlib.FMT_XML)
        r = subprocess.run(["codesign", "--validate-constraint", p], capture_output=True, text=True)
        print(f"PROBE {show(v)} rc={r.returncode} msg={(r.stdout + r.stderr).strip()!r}")
