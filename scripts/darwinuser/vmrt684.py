#!/usr/bin/env python3
"""9.INIX-684: the vm-runtime checks of 9.INIX-679 (scripts/darwinuser/vmrt679.py) under dxrun with the Darwin roots of older macOS: 13 and 15.

  python3 -I scripts/darwinuser/vmrt684.py run 13|15 OUT.log     # DXRUN and DXROOT as for vmrt679.py, DXROOT the root of that macOS; runs the 679 checks, then
                                                                 # the two diagnosis sections below, and compares with the Mac log of 679
  python3 -I scripts/darwinuser/vmrt684.py compare 13|15 OURS.log   # the same comparison over a committed log
  python3 -I scripts/darwinuser/vmrt684.py selftest                 # offline: the committed logs give the committed verdicts, and the rules refuse what they must

The roots are built from the public Cirrus images macos-ventura-xcode:15.4 (macOS 13.7.4, 22H420) and macos-sequoia-xcode:16.4 (macOS 15.7.7,
24G720): dyldcache.py os-dmg, mkroot.py extract, patch and unpac, then fetchroot.sh with DXROOT_LIST=system-oldos.txt (docs/research/inix-684-*.md).

There is no Mac log of macOS 13 or 15 (the Mac oracle runner runs macOS 26.0 only), so the reference is the 679 Mac log (26.0), section by section, as in 679.
Verdicts per section: EQ, METAL-ELSEWHERE (as 679), and for a load section that did not run:
  NOT-RUN-OS      dyld itself refuses the loader because it is built for a newer macOS than the root (macOS 14.0 loader on macOS 13): a correct refusal, not a result
  NOT-RUN-DXRUN   the loader built for macOS 13.0 starts but dies before any load line (libobjc-trampolines.dylib: the arm64 process finds only an arm64e slice)
Both are failures of the load section (the Core Data and Core ML loads were not shown on that root). The exit code is 0 when the failing sections are exactly the
recorded ones (KNOWN: the two load sections on 13, none on 15); a new failure, or a refusal that went away, exits 1."""
import os, plistlib, re, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import vmrt679 as V

# The sections that are refused on that root, as recorded in docs/research/inix-684-*.md. The exit code is 0 when exactly these fail and nothing else:
# a new failure fails, and so does a refusal that went away (then the record is stale).
KNOWN = {"13": {"load-linux-built", "load-apple-built-control"}, "15": set()}
DIAG = ("load-diagnosis-loader", "load-diagnosis-loader13")


def diagnose(log, os_tag):
    """[(section, status, detail)] for the load sections of OURS that carry no LOAD lines, from the diagnosis sections."""
    s = V.sections(log); d = {k: "\n".join(s.get(k, [])) for k in DIAG}; out = {}
    if "newer than running OS" in d[DIAG[0]] and "Symbol not found" in d[DIAG[0]]: out["loader"] = "NOT-RUN-OS"
    if "libobjc-trampolines.dylib" in d[DIAG[1]] and "missing compatible architecture" in d[DIAG[1]]: out["loader13"] = "NOT-RUN-DXRUN"
    return out


def compare(os_tag, ours_text, mac_text):
    res = V.compare(ours_text, mac_text); s = V.sections(ours_text); why = diagnose(ours_text, os_tag); out = []
    for name, st, det in res:
        if st == "DIFF" and name.startswith("load-") and not any(l.startswith("LOAD ") for l in s.get(name, [])):
            v = why.get("loader") or "DIFF"; det = f"no LOAD line, {s.get(name, ['?'])[-1]}; " + (
                "dyld: the loader (macOS 14.0) is newer than the root" if v == "NOT-RUN-OS" else det)
            if "loader13" in why: det += "; loader13 (macOS 13.0): dies in libobjc-trampolines.dylib (arm64e-only slice for an arm64 process)"
            st = v
        out.append((name, st, det))
    return out


def report(os_tag, ours_text, mac_text):
    res = compare(os_tag, ours_text, mac_text)
    for s, st, d in res: print(f"{st:15} {s}" + (f"  {d}" if d else ""))
    neg = V.facts_load(V.sections(ours_text).get("load-negative-control", []))
    for k in ("mom", "mlmodelc"):
        if k in neg: print(f"{'REFUSED' if neg[k].startswith('REJECT') else 'NOT-REFUSED':15} load-negative-control/{k}  {neg[k][:100]}")
    bad = [r for r in res if r[1] not in ("EQ", "METAL-ELSEWHERE")]
    print(f"macOS {os_tag}: {len(res) - len(bad)} of {len(res)} sections EQ or METAL-ELSEWHERE; {len(bad)} refused or failing ({', '.join(r[0] for r in bad) or 'none'})")
    ok = {r[0] for r in bad} == KNOWN[os_tag] and all(r[1].startswith("NOT-RUN") for r in bad)
    print("matches the recorded verdict" if ok else "DOES NOT match the recorded verdict (" + ", ".join(sorted(KNOWN[os_tag])) + ")")
    return 0 if ok else 1


def run(os_tag, out):
    root = os.environ.get("DXROOT"); dx = os.environ.get("DXRUN")
    if not root or not dx: sys.exit("set DXRUN and DXROOT (the Darwin root of macOS %s)" % os_tag)
    v = plistlib.load(open(os.path.join(root, "System/Library/CoreServices/SystemVersion.plist"), "rb"))
    if not v["ProductVersion"].startswith(os_tag + "."): sys.exit(f"DXROOT is macOS {v['ProductVersion']}, not {os_tag}")
    V.run(out)  # writes OUT (its own comparison output is the 679 one)
    extra = []
    runsh = os.path.join(HERE, "run.sh")
    for name, b in zip(DIAG, ("loader", "loader13")):
        p = subprocess.run(["sh", runsh, "120", os.path.join(V.FX, "bin", b), "files/shader-macosx.metallib", "files/Fixture.momd/Fixture 2.mom", "files/Tiny.mlmodelc"],
                           cwd=V.FX, env=os.environ, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        lines = [l for l in p.stdout.decode("utf-8", "replace").splitlines() if not l.startswith("dxrun:") and not l.startswith("qemu:") and not l.startswith("timeout:")]
        lines = [re.sub(r"dyld\[\d+\]", "dyld[PID]", re.sub(r"objc\[\d+\]", "objc[PID]", l.replace(V.REPO, "$REPO"))) for l in lines]
        extra += [f"=== BEGIN {name}"] + lines[:6] + [f"exit {128 - p.returncode if p.returncode < 0 else p.returncode}", f"=== END {name}"]
    with open(out, "a") as f: f.write("\n".join(extra).replace(dx, "$DXRUN") + "\n")
    return report(os_tag, open(out).read(), open(V.MAC_LOG).read())


def selftest():
    ok = 0
    def check(c, what):
        nonlocal ok
        if not c: sys.exit(f"FAIL {what}")
        ok += 1
    mac = open(V.MAC_LOG).read(); a = os.path.join(V.REPO, "docs/research/artifacts/inix-684")
    l15 = open(os.path.join(a, "dxrun-15.log")).read(); l13 = open(os.path.join(a, "dxrun-13.log")).read()
    r15 = compare("15", l15, mac); r13 = compare("13", l13, mac)
    check(all(st in ("EQ", "METAL-ELSEWHERE") for _, st, _ in r15), "macOS 15: every section EQ or METAL-ELSEWHERE")
    check(len(r15) == 11 and "ProductVersion:\t\t15.7.7" in l15 and "BuildVersion:\t\t24G720" in l15, "macOS 15 log is 15.7.7 (24G720), 11 sections")
    st13 = dict((n, s) for n, s, _ in r13)
    check(all(st13[n] == "EQ" for n in ("signatures-as-committed", "asan", "ubsan", "coverage-c", "coverage-swift", "backdeploy", "asan-from-other-directory")), "macOS 13: seven checks EQ")
    check(st13["load-linux-built"] == st13["load-apple-built-control"] == "NOT-RUN-OS", "macOS 13: both loads NOT-RUN-OS")
    check("ProductVersion:\t\t13.7.4" in l13 and "BuildVersion:\t\t22H420" in l13, "macOS 13 log is 13.7.4 (22H420)")
    check("loader13" in diagnose(l13, "13"), "macOS 13: the loader13 diagnosis is recognised")
    # negatives: a changed asan access, a missing diagnosis and an accepted-looking load without LOAD lines must not pass
    bad = l15.replace("WRITE of size 1", "READ of size 1")
    check(dict((n, s) for n, s, _ in compare("15", bad, mac))["asan"] == "DIFF", "negative: another access is DIFF")
    nodiag = re.sub(r"=== BEGIN load-diagnosis-loader\n.*?=== END load-diagnosis-loader\n", "", l13, flags=re.S)
    check(dict((n, s) for n, s, _ in compare("13", nodiag, mac))["load-linux-built"] == "DIFF", "negative: no diagnosis, the empty load stays DIFF")
    check(report("13", l13, mac) == 0 and report("15", l15, mac) == 0, "both match the recorded verdicts")
    check(report("13", l13.replace("WRITE of size 1", "READ of size 1"), mac) == 1, "negative: a new failure on 13 fails")
    check(report("15", l13.replace("ProductVersion:\t\t13.7.4", "ProductVersion:\t\t15.7.7"), mac) == 1, "negative: 13's refusals are not accepted as 15")
    print(f"vmrt684 selftest: {ok} checks ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["run"] and len(a) == 3 and a[1] in ("13", "15"): sys.exit(run(a[1], a[2]))
    elif a[:1] == ["compare"] and len(a) == 3 and a[1] in ("13", "15"): sys.exit(report(a[1], open(a[2]).read(), open(V.MAC_LOG).read()))
    elif a == ["selftest"]: selftest()
    else: sys.exit(__doc__)
