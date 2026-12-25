#!/usr/bin/env python3
"""Offline self-tests of the 8.INIX-273/274 scripts (owner_prepare, build_artefacts, owner_upload, owner_devid, owner_notarise, validate). No network, no Apple, no ~/.secrets."""
import os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
for s in ("owner_prepare.py", "build_artefacts.py", "owner_upload.py", "owner_devid.py", "owner_notarise.py", "validate.py"):
    p = subprocess.run([sys.executable, "-I", os.path.join(here, s), "--self-test"], capture_output=True, text=True)
    print(p.stdout.strip()); 
    if p.returncode: sys.exit(f"{s} self-test failed:\n{p.stderr[-800:]}")
