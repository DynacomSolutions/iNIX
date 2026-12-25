#!/usr/bin/env python3
"""10.INIX-843: compare fixtures/tstate843.c's lines under dxrun with the Mac's (scripts/darwinuser/tstate843_mac.sh record).
    python3 -I tstate843_eq.py MAC_RECORD host|sim LINUX_OUTPUT
Each "ts843: " line is a fact without addresses; a line is EQ when it is the Mac's, KNOWN when it differs only where dxrun is known to
differ (the instruction before a stopped call's pc: dxrun rewrites svc as brk), DIFF otherwise. Exit 1 on any DIFF or a missing line."""
import re
import sys

KNOWN = [
    # the instruction before a stopped call's pc: Mac "svc #0x80", dxrun "brk" (it rewrites svc)
    (re.compile(r"insn before pc [^\s;]+( #0x80)?"), "insn before pc X"),
    # values that change between two Mac runs of the same program (oracles 43690277165, 43690686154), so not compared:
    # ARM_EXCEPTION_STATE64's esr, the thread's stale last exception (svc 0x56000080, data abort 0x9200004f, instruction abort 0x82000007);
    # an idle workqueue thread's x16 (368 workq_kernreturn, -27); dxrun gives the svc and 368
    (re.compile(r"(EXCEPTION_STATE64: kr 0x0 count 4 far 0x0) esr 0x[0-9a-f]+"), r"\1 esr X"),
    (re.compile(r"(workqueue idle: THREAD_STATE64 kr 0x0 count 68) x16 -?\d+"), r"\1 x16 X"),
]


def section(path, which):
    head = "== macOS host:" if which == "host" else "== iOS simulator"
    out, on = [], False
    for l in open(path, errors="replace").read().splitlines():
        if l.startswith("== "):
            if l.startswith(head): on = True; continue
            if on and (l.startswith("== macOS") or l.startswith("== iOS") or l.startswith("== rc")): break
        if on and l.startswith("ts843: "): out.append(l.strip())
    return out


def key(l):
    m = re.match(r"ts843: (\w+(?: \w+)?)", l)
    return m.group(1) if m else l


def main(mac, which, lin):
    a = section(mac, which)
    b = [l.strip() for l in open(lin, errors="replace").read().splitlines() if l.startswith("ts843: ")]
    if not a: print("tstate843: no Mac lines for %s in %s" % (which, mac)); return 1
    eq = known = diff = 0
    for i, ml in enumerate(a):
        ll = b[i] if i < len(b) else None
        if ll == ml: eq += 1; continue
        mk, lk = ml, ll or ""
        for rx, rp in KNOWN: mk, lk = rx.sub(rp, mk), rx.sub(rp, lk)
        if ll is not None and mk == lk: known += 1; print("KNOWN %s\n      Mac   %s\n      Linux %s" % (key(ml), ml, ll)); continue
        diff += 1; print("DIFF  %s\n      Mac   %s\n      Linux %s" % (key(ml), ml, ll))
    for ll in b[len(a):]: diff += 1; print("DIFF  Linux only: %s" % ll)
    print("tstate843 %s: %d EQ, %d KNOWN, %d DIFF" % (which, eq, known, diff))
    return 1 if diff else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
