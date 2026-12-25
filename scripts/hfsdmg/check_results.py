#!/usr/bin/env python3
"""Offline check (INIX-207): the committed fixtures match the hdiutil results file and carry the intended partition labels."""
import hashlib, json, os, sys, zlib
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../docs/research")
res = json.load(open(R + "/inix-207-results.json"))
for name, want in res["images"].items():
    raw = open(f"{R}/artifacts/inix-207/{name}", "rb").read()
    assert hashlib.sha256(raw).hexdigest() == want["sha256"], f"{name}: sha256 differs from results"
    # the blkx names sit in the XML plist, which is stored uncompressed at the end of a UDIF
    assert (b"Apple_HFSX : 3" in raw) == (want["label"] == "Apple_HFSX"), f"{name}: label differs from results"
    assert (b"Apple_HFS : 3" in raw) == (want["label"] == "Apple_HFS"), f"{name}: label differs from results"
print("ok")
