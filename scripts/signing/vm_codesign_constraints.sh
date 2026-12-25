#!/bin/bash
# 3.INIX-300: Apple's own verdict on launch and library constraint plists (macOS VM). Signs a copy of /usr/bin/true ad hoc with each candidate of constraint_cases.py as each of
# --launch-constraint-self|parent|responsible and --library-constraint, with and without --enforce-constraint-validity (parent and responsible behaved exactly like self in the first run), and records Apple's exit code, its first LWCR error and
# the DER blob it wrote; `codesign --validate-constraint` runs on each plist too. Linux side: scripts/signing/constraint_compare.py.
set -u
: "${INIX_REPO:?needs the repository path}"
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; cd "$W" || exit 1
sw_vers; codesign --help 2>&1 | grep -i constraint
cp /usr/bin/true thin.bin
exec python3 -I - "$INIX_REPO/scripts/signing" <<'PY'
import sys, os, plistlib, subprocess, re; sys.path.insert(0, sys.argv[1]); import constraint_cases as c
OPTS = {"self": "--launch-constraint-self", "parent": "--launch-constraint-parent", "responsible": "--launch-constraint-responsible", "library": "--library-constraint"}
run = lambda *a: subprocess.run(a, capture_output=True, text=True)
def blob():
    i = 0; d = open("t.sig", "rb").read()
    i = d.find(b"\xfa\xde\x81\x81")
    return d[i:i + int.from_bytes(d[i + 4:i + 8], "big")].hex() if i >= 0 else ""
for n, v in {**c.CASES, **c.PROBES}.items():
    try: plistlib.dump(v, open("c.plist", "wb"), fmt=plistlib.FMT_XML)
    except Exception as e: print(f"CASE {n} unwritable {e}"); continue
    r = run("codesign", "--validate-constraint", "c.plist"); print(f"VALIDATE {n} rc={r.returncode} msg={(r.stdout + r.stderr).strip()!r}")
    if n in c.PROBES: continue
    for k, opt in OPTS.items():
        if k in ("parent", "responsible"): continue  # identical to self in the first run (3.INIX-300: 166 cases, no difference)
        for enf in (False, True):
            if os.path.exists("t.sig"): os.remove("t.sig")
            r = run("codesign", "--force", "--sign", "-", *(["--enforce-constraint-validity"] if enf else []), opt, "c.plist", "--detached", "t.sig", "thin.bin")
            m = re.search(r'Code=(\d+) "([^"]*)"', r.stderr); err = f"{m.group(1)}:{m.group(2)}" if m else r.stderr.strip().replace("\n", " ")[:120]
            print(f"CASE {n} {k} enforce={int(enf)} rc={r.returncode} err={err!r} der={blob() if r.returncode == 0 and not enf else ''}")
PY
