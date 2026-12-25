#!/usr/bin/env python3
"""Prints the disassembly (otool -tvV) of the functions whose symbol matches a regular expression, or that call a function matching CALLS (4.INIX-391).
Usage: otoolfn.py <binary> <name regex> [<callee regex>]   (arm64 Mach-O, run on the macOS runner)"""
import re, subprocess, sys
binary, pat = sys.argv[1], re.compile(sys.argv[2]); calls = re.compile(sys.argv[3]) if len(sys.argv) > 3 else None
syms = []
for l in subprocess.run(["nm", "-n", binary], capture_output=True, text=True).stdout.splitlines():
    p = l.split(None, 2)
    if len(p) == 3 and p[1] in "tT": syms.append((int(p[0], 16), p[2]))
dis = subprocess.run(["otool", "-tvV", binary], capture_output=True, text=True).stdout.splitlines()
starts = [s for s, _ in syms]
import bisect
body = {}
for l in dis:
    m = re.match(r"([0-9a-f]{16})\t", l)
    if not m: continue
    a = int(m.group(1), 16); i = bisect.bisect_right(starts, a) - 1
    if i >= 0: body.setdefault(i, []).append(l)
for i, name in enumerate(n for _, n in syms):
    lines = body.get(i, [])
    if pat.search(name) or (calls and any(calls.search(x) for x in lines)):
        print("==== %s (%d instructions)" % (name, len(lines)))
        print("\n".join(lines))
