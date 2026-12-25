#!/usr/bin/env python3
"""10.INIX-751: compare two launchd751.sh outputs, the Mac's (Apple's launchctl and launchd) and Linux's (iNIX's launchctl stand-in, the
job under dxrun). Each "== STEP" record is compared line by line; each "== RAW" print record by the launchctl print keys that scripts read.

  python3 -I scripts/darwinuser/launchd751_eq.py MAC.txt LINUX.txt

Prints one line per record (EQ, DIFF, or KNOWN with the reason) and a summary; exits 1 on any DIFF, or when a domain of the Linux run has no
records. A domain only one side ran (the system domain needs root; a CI pod runs the lane as a user) is reported, not compared.
"""
import re
import sys

# launchctl print keys a script may read, compared by value; the rest of Apple's print (coalitions, jetsam, asid, spawn details) is
# launchd's bookkeeping, and the stand-in prints only "spawn type"
PRINT_KEYS = ["active count", "path", "type", "state", "program", "stdout path", "stderr path", "username", "minimum runtime", "exit timeout",
              "runs", "last exit code", "last terminating signal", "properties", "spawn type"]
PRINT_BLOCKS = ["arguments", "default environment", "environment"]
# the job's environment under dxrun has two names of dxrun's own: DYLD_SHARED_REGION (dxrun's private shared region mode, which dyld reads)
# and __CFPREFERENCES_AVOID_DAEMON (no cfprefsd: CFPreferences reads the plist files itself, 4.INIX-616)
DXRUN_ENV = {"DYLD_SHARED_REGION", "__CFPREFERENCES_AVOID_DAEMON"}


def norm(line):
    line = re.sub(r"^(\t\t)\d+$", r"\1PORT", line)
    line = re.sub(r'^(\t\t)"\d+";$', r'\1"PORT";', line)
    return line


def parse(path):
    """-> {domain: {record name: [lines]}}, the domain None for the records before the first == DOMAIN"""
    out, dom, cur = {None: {}}, None, None
    for raw in open(path, errors="replace"):
        line = raw.rstrip("\n")
        if "write error: Broken pipe" in line:
            continue
        m = re.match(r"^== (STEP|RAW|DOMAIN|END|DONE)\s*(.*)$", line)
        if m:
            kind, name = m.groups()
            if kind == "DOMAIN":
                dom = name
                out.setdefault(dom, {})
                cur = None
            elif kind in ("STEP", "RAW"):
                key = ("raw " if kind == "RAW" else "") + name
                out[dom][key] = []
                cur = out[dom][key]
            else:
                cur = None
            continue
        if cur is not None:
            cur.append(norm(line))
    return out


def print_fields(lines):
    keys, blocks, block = {}, {}, None
    for l in lines:
        if block is not None:
            if l == "\t}":
                block = None
            else:
                blocks[block].append(l.strip())
            continue
        m = re.match(r"^\t([a-z][a-z ()]*?) = \{$", l)
        if m:
            block = m.group(1)
            blocks[block] = []
            continue
        m = re.match(r"^\t([a-z][a-z ()]*?) = (.*)$", l)
        if m:
            keys[m.group(1)] = m.group(2)
    return keys, blocks


def compare_raw(a, b):
    ka, ba = print_fields(a)
    kb, bb = print_fields(b)
    diffs = []
    if a[:1] != b[:1]:
        diffs.append("header %r vs %r" % (a[:1], b[:1]))
    for k in PRINT_KEYS:
        if ka.get(k) != kb.get(k):
            diffs.append("%s: %r vs %r" % (k, ka.get(k), kb.get(k)))
    for k in PRINT_BLOCKS:
        va, vb = ba.get(k, []), bb.get(k, [])
        if k == "environment":
            va, vb = sorted(va), sorted(vb)
        if va != vb:
            diffs.append("%s: %r vs %r" % (k, va, vb))
    ia = [x.split(" => ")[0] for x in ba.get("inherited environment", [])]
    ib = [x.split(" => ")[0] for x in bb.get("inherited environment", [])]
    if ia != ib:
        diffs.append("inherited environment names: %r vs %r" % (ia, ib))
    return diffs


def compare_step(name, a, b):
    if name == "agent-start":
        ea = next((l for l in a if l.startswith("env ")), "env").split()[1:]
        eb = next((l for l in b if l.startswith("env ")), "env").split()[1:]
        extra = set(eb) - set(ea)
        rest_a = [l for l in a if not l.startswith("env ")]
        rest_b = [l for l in b if not l.startswith("env ")]
        diffs = []
        if set(ea) - set(eb):
            diffs.append("missing env %s" % sorted(set(ea) - set(eb)))
        if extra - DXRUN_ENV:
            diffs.append("extra env %s" % sorted(extra - DXRUN_ENV))
        if rest_a != rest_b:
            diffs.append("%r vs %r" % (rest_a, rest_b))
        return diffs, ("dxrun's own env %s" % sorted(extra & DXRUN_ENV)) if extra & DXRUN_ENV else None
    return ([] if a == b else ["%r vs %r" % (a, b)]), None


def main(mac, lin):
    A, B = parse(mac), parse(lin)
    eq = diff = known = 0
    bad = False
    for dom in [d for d in A if d is not None] + [d for d in B if d is not None and d not in A]:
        if dom not in B or not B[dom]:
            print("SKIP domain %s: the Mac only (Linux run without it)" % dom)
            continue
        if dom not in A:
            print("SKIP domain %s: Linux only" % dom)
            continue
        for name in A[dom]:
            if name not in B[dom]:
                print("DIFF %s/%s: no Linux record" % (dom, name))
                diff += 1
                continue
            if name.startswith("raw "):
                d, note = compare_raw(A[dom][name], B[dom][name]), None
            else:
                d, note = compare_step(name, A[dom][name], B[dom][name])
            if d:
                print("DIFF %s/%s: %s" % (dom, name, "; ".join(d)))
                diff += 1
            elif note:
                print("KNOWN %s/%s: %s" % (dom, name, note))
                known += 1
            else:
                print("EQ   %s/%s" % (dom, name))
                eq += 1
    # the records before the first domain: host facts and the error answers
    for name in A[None]:
        if name == "host":
            # only the print answers; the launchd, macOS version and domain lines name the host
            pa = [l for l in A[None][name] if l.startswith("print ")]
            pb = [l for l in B[None].get(name, []) if l.startswith("print ")]
            print("%s host print answers%s" % ("EQ  " if pa == pb else "DIFF", "" if pa == pb else ": %r vs %r" % (pa, pb)))
            eq, diff = (eq + 1, diff) if pa == pb else (eq, diff + 1)
            continue
        if name not in B[None]:
            print("DIFF %s: no Linux record" % name)
            diff += 1
        elif A[None][name] != B[None][name]:
            print("DIFF %s: %r vs %r" % (name, A[None][name], B[None][name]))
            diff += 1
        else:
            print("EQ   %s" % name)
            eq += 1
    if not any(B[d] for d in B if d is not None):
        bad = True
        print("FAIL: the Linux run has no domain records")
    print("launchd751: %d EQ, %d KNOWN, %d DIFF" % (eq, known, diff))
    return 1 if diff or bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
