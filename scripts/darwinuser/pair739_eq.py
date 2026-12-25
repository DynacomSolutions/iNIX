#!/usr/bin/env python3
"""10.INIX-739: compare a Linux capture of scripts/darwinuser/pair739.sh (simctl.py and Apple's codesign under dxrun, no Mac) with the Mac
oracle's capture of the same script (scripts/darwinuser/oracle739.sh, workflow xctest-oracle.yml, runner xcode27), step by step.

  python3 -I scripts/darwinuser/pair739_eq.py MAC OURS
  python3 -I scripts/darwinuser/pair739_eq.py --self-test

The steps are the cells of codesign-verify-inix-178/179/435.yml that remain after owner decision 10.INIX-737 (no watch app launch, no
WatchConnectivity traffic). Parsing and masking are pair675_eq.py's: UUIDs named on `id NAME UUID` lines become <NAME>, PIDs after
"BUNDLE_ID: ", times and the device-set directory are masked. Boot, install, uninstall and delete steps compare the exit code only (their
text is volatile progress output), and so do the 10.INIX-770 `ps -p PID` steps (alive 5 s after an iPhone app launch, gone after its
terminate: the PID differs). Every other step compares exit code, stdout and stderr; exit 1 when a step differs or is missing. 10.INIX-770
closed the open steps of 10.INIX-739 (the iPhone app launch: docs/research/inix-770-ios-launch-verdict.md)."""
import os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import pair675_eq as P

ART = os.path.join(os.path.dirname(os.path.dirname(HERE)), "docs", "research", "artifacts", "inix-770")  # 10.INIX-770: with the alive and gone steps
EXIT_ONLY = re.compile(r"^(late-)?(boot|bootstatus)-|^(control-)?(install|uninstall)|^late-install-|^install-|^uninstall-|^delete$"
                       r"|^control-(alive|gone)$|^(alive|gone)-phone-")


def section(text):
    m = re.search(r"^=== INIX-739 HOST$(.*?)^=== INIX-739 (END|NO-RUNTIME)$", text, re.M | re.S)
    if not m: sys.exit("no INIX-739 section")
    return m.group(1)


def view(name, st, mask):
    o, e, rc = st
    if EXIT_ONLY.search(name): return rc, [], []
    return rc, mask(o).splitlines(), mask(e).splitlines()


def compare(mac_text, ours_text, quiet=False):
    ms, os_ = section(mac_text), section(ours_text)
    m, s = P.steps(ms), P.steps(os_); mm, om = P.masker(ms), P.masker(os_); bad = eq = 0
    pr = (lambda *a: None) if quiet else print
    for name in m:
        a = view(name, m[name], mm)
        b = view(name, s[name], om) if name in s else None
        ok = a == b
        bad += not ok; eq += ok
        detail = ""
        if not ok:
            if b is None: detail = "missing"
            elif a[0] != b[0]: detail = "exit mac %r ours %r" % (a[0], b[0])
            else:
                d = [("mac", x) for x in a[1] + a[2] if x not in b[1] + b[2]][:3] + [("ours", x) for x in b[1] + b[2] if x not in a[1] + a[2]][:3]
                detail = "; ".join("%s %r" % x for x in d) or "order"
        pr("%-44s %s%s" % (name, "EQ" if ok else "DIFF", "  " + detail if detail else ""))
    for name in s:
        if name not in m: pr("%-44s EXTRA (not in the Mac capture)" % name)
    pr("pair739: %d EQ, %s" % (eq, "ok" if not bad else "%d differ" % bad))
    return bad


def self_test():
    """The Mac capture equals itself; a wrong exit code, a watch app that the companion pushed, a changed codesign verdict, a missing
    step, a failed iPhone app launch and an iPhone app that died before the alive check are caught."""
    mac = open(os.path.join(ART, "mac-oracle770.txt")).read()
    if compare(mac, mac, True): sys.exit("self-test: the Mac capture differs from itself")
    if not compare(mac, mac.replace("--- pair exit 0", "--- pair exit 1", 1), True): sys.exit("self-test: a wrong exit code was not caught")
    pushed = re.sub(r"(--- watch-app-after-install-pair-standin\n)absent\n", r"\g<1>present\n", mac)
    if pushed == mac or not compare(mac, pushed, True): sys.exit("self-test: a pushed watch app was not caught")
    cs = mac.replace("satisfies its Designated Requirement", "does not satisfy its designated Requirement", 1)
    if cs == mac or not compare(mac, cs, True): sys.exit("self-test: a changed codesign verdict was not caught")
    if not compare(mac, re.sub(r"--- late-pair\n.*?--- late-pair exit \d+\n", "", mac, flags=re.S), True): sys.exit("self-test: a missing step was not caught")
    if not compare(mac, re.sub(r"(--- launch-phone-pair-standin exit )0", r"\g<1>3", mac), True): sys.exit("self-test: a failed launch was not caught")
    dead = re.sub(r"(--- control-alive exit )0", r"\g<1>1", mac)
    if dead == mac or not compare(mac, dead, True): sys.exit("self-test: a dead IOSLab was not caught")
    print("self-test ok")


def main(a):
    if a == ["--self-test"]: return self_test()
    if len(a) != 2: sys.exit(__doc__)
    sys.exit(1 if compare(open(a[0]).read(), open(a[1]).read()) else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
