#!/usr/bin/env python3 -I
"""Offline self-test of reqtext.py against Apple's `csreq -b` output (3.INIX-299). Every case in scripts/swiftbuild/standins/csreq-oracle.json
(captured by csreq_oracle.sh on mac-vm-apple) must compile to the same bytes, or, where csreq refused the text, raise ValueError.

  python3 -I scripts/swiftbuild/standins/selftest299.py
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from reqtext import compile_requirement
ev = json.load(open(os.path.join(HERE, "csreq-oracle.json")))
fails = []
for c in ev["cases"]:
    try: got = compile_requirement(c["text"]).hex()
    except ValueError as e: got = e
    if "unsupported" in c: ok = isinstance(got, ValueError)  # csreq accepts it; we refuse on purpose
    elif "hex" in c: ok = got == c["hex"]
    else: ok = isinstance(got, ValueError)
    print(("ok   " if ok else "FAIL ") + c["text"] + ("" if ok else f"   want {c.get('hex') or 'error'}, got {got}"))
    if not ok: fails.append(c["text"])
# loud failures for forms outside the subset
for t in ('platform = 1', 'certificate leaf[timestamp.1.2.3] < timestamp "2020-01-01T00:00:00Z"', 'info[A] = foo-bar', 'certificate leaf[subject.CN] = "a\\"b"', 'certificate leaf[issuer.CN] = "x"', 'anchor H"0001"', 'certificate leaf[field.1] exists'):
    try: compile_requirement(t); print("FAIL accepted " + t); fails.append(t)
    except ValueError: print("ok   rejects " + t)
print(f"{len(ev['cases'])} oracle cases, {len(fails)} failures")
sys.exit(1 if fails else 0)
