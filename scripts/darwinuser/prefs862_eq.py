#!/usr/bin/env python3
"""10.INIX-862: compare prefs862_linux.sh's prefs862.txt with the Mac record (prefs862.sh). The "== app" section's prefs862: lines must be
the Mac's, with the written value (v-PID) and the wait status masked.
  python3 -I scripts/darwinuser/prefs862_eq.py MAC.txt LINUX.txt     exit 0 when equal, 1 with a DIFF, 2 when a record is missing"""
import re, sys

def app_lines(path):
    t = open(path, errors="replace").read()
    m = re.search(r"===== PREFS862 BEGIN =====(.*?)===== PREFS862 END =====", t, re.S)
    if not m: sys.exit("prefs862_eq: no PREFS862 block in %s" % path) or 2
    sec = re.search(r"^== app\n(.*?)^== ", m.group(1), re.S | re.M)
    lines = [l for l in (sec.group(1) if sec else "").splitlines() if l.startswith("prefs862: ")]
    return [re.sub(r"v-\d+", "v-PID", l) for l in lines]

mac, lin = app_lines(sys.argv[1]), app_lines(sys.argv[2])
if mac == lin:
    print("prefs862_eq: same (%d lines)" % len(mac)); sys.exit(0)
print("prefs862_eq: DIFF")
for i in range(max(len(mac), len(lin))):
    a = mac[i] if i < len(mac) else "(none)"; b = lin[i] if i < len(lin) else "(none)"
    print(("  " if a == b else "! ") + "mac   " + a); 
    if a != b: print("! linux " + b)
sys.exit(1)
