#!/usr/bin/env python3
"""Make the throwaway development identity both reproducibility builds sign with (2.INIX-112). Key material is an input, so it is made once.

  ident.py OUT_DIR   ->  dev.pem dev.key wwdr.pem root.pem and one .mobileprovision for org.inix.repro
"""
import glob, os, shutil, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "signing"))
from fake_apple import FakeAppleService

out = os.path.abspath(sys.argv[1]); tmp = out + ".work"; shutil.rmtree(tmp, ignore_errors=True); os.makedirs(out, exist_ok=True)
f = FakeAppleService(tmp); n, cert = f.new_identity("development")
prof = f.download_profile("org.inix.repro", "development", cert)
for src, dst in ((cert, "dev.pem"), (f.p(n + ".key"), "dev.key"), (f.p("wwdr.pem"), "wwdr.pem"), (f.p("root.pem"), "root.pem"), (prof, "dev.mobileprovision")): shutil.copy(src, os.path.join(out, dst))
shutil.rmtree(tmp); print("identity in", out)
