#!/usr/bin/env python3
"""11.INIX-559: run a command with the Dynacom Apple Development identity in its environment, so the scaffold harnesses sign every bundle a second time with it (scripts/signing/stage.py).

  python3 -I scripts/signing/with_identity.py [--kind DEVELOPMENT] -- COMMAND [ARGS...]

Sets INIX_CODESIGN_P12, INIX_CODESIGN_P12_PASSWORD_FILE and INIX_SIGN_IDENTITY (the certificate SHA-1) and INIX_SIGN_TEAM (the team ID, 11.INIX-602), runs the command, removes the decoded key material, and returns the command's exit code.
Approved scope only: certificates, bundle IDs, profiles and validation; nothing is submitted, uploaded or released. The key never reaches a log or a record (the records name the SHA-1 of the public certificate).
"""
import os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import identity

a = sys.argv[1:]
kind = "DEVELOPMENT"
if a[:1] == ["--kind"]: kind, a = a[1], a[2:]
if a[:1] != ["--"] or len(a) < 2: sys.exit(__doc__)
with identity.materialise(kind) as i:
    sys.exit(subprocess.run(a[1:], env={**os.environ, **i["env"]}).returncode)
