#!/usr/bin/env python3 -I
"""Offline check that the file:line symbolication expectations in run.py still match the fixture sources (INIX-033)."""
import os, re, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "examples", "macos-cli", "Sources")
run_py = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "run.py")).read()
bad = 0
for sym, spec in re.findall(r'"--symbolize", "([^"=]+)=([^"]+)"', run_py):
    name, line = spec.rsplit(":", 1)
    hits = [os.path.join(d, name) for d, _, fs in os.walk(ROOT) if name in fs]
    text = open(hits[0]).read().splitlines()[int(line) - 1] if hits else ""
    # the symbol is a linker name; its source token is the part after the last '_' or 'greetingFor'-style selector fragment
    token = {"_ccore_add": "ccore_add", "OKGreeter greetingFor": "greetingFor", "Counter5labelEv": "label", "6option_7default": "func option"}[sym]
    ok = bool(hits) and token in text
    print(("ok   " if ok else "FAIL ") + f"{name}:{line} contains {token}")
    bad += not ok
sys.exit(1 if bad else 0)
