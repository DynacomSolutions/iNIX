#!/usr/bin/env python3
"""Writes scripts/ib/mac_record.json: the SHA-256 digests of what ibtool wrote for the documents of examples/ib-fixtures/mac-hmukin.
python3 -I scripts/ib/make_mac_record.py REAL_DIR   REAL_DIR/NAME/Doc.nib is the nib that ibtool wrote for NAME.xib (Xcode 27.0, minimum deployment target 14.0, target device mac, module IBFixtures)."""
import hashlib, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); FX = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "mac-hmukin")
real = sys.argv[1]; REC = os.path.join(HERE, "mac_record.json")
docs = json.load(open(REC))["documents"] if os.path.exists(REC) else {}  # a digest stays unless REAL_DIR has the nib of that document again
for f in sorted(os.listdir(FX)):
    if f.endswith(".xib"):
        n = f[:-4]
        if os.path.exists(os.path.join(real, n, "Doc.nib")):
            with open(os.path.join(real, n, "Doc.nib"), "rb") as g: docs[n] = hashlib.sha256(g.read()).hexdigest()
        else: assert n in docs, f"no nib of ibtool for {n}"
with open(REC, "w") as f: json.dump({"tool": "ibtool 27.0", "module": "IBFixtures", "target": "14.0", "documents": docs}, f, indent=1, sort_keys=True); f.write("\n")
print(len(docs), "digests")
