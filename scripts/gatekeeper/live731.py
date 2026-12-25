#!/usr/bin/env python3
"""10.INIX-731: the log show cell of gatekeeper.yml on Linux. Apple's logd and logd_helper run under dxrun beside 726's Gatekeeper
services (lsd, trustd, securityd, syspolicyd); spctl assesses the notarised IOSLab on the attached volume of the committed dmg, and Apple's
`log show` reads the store logd wrote. Its lines are compared with the Mac's `log show syspolicyd` block of oracle726.sh
(docs/research/artifacts/inix-726/mac-oracle.txt, run 42808374106, macOS 26.5 arm64).

  python3 -I scripts/gatekeeper/live731.py run ROOT OUT      # needs DXRUN, MACHBROKER and LSHOST; writes OUT/transcript.txt and OUT/lshost.log
  python3 -I scripts/gatekeeper/live731.py compare LANE MAC  # the rule below, LANE (transcript.txt) against the Mac's transcript
  python3 -I scripts/gatekeeper/live731.py selftest          # offline checks of the rule and the cutter

ROOT is 726's root (698's, with the notarised dmg's dependencies) plus /usr/libexec/logd_helper from the same system volume
(`sysvol.py get /usr/libexec/logd_helper`); run() empties ROOT/var/db/diagnostics (a fresh store) and keeps ROOT/var/db/uuidtext (logd_helper's
strings of the images, a cache). dxrun must have 10.INIX-731's fileports, proc_info flavours and mach_vm_allocate (DXRUN_TASKTOKENS=1).

The steps print what oracle726.sh prints: `log show --last 3m --predicate 'process == "syspolicyd"' --style compact`, then the same grep,
sed, cut and tail (PIPE below; selftest checks it against oracle726.sh).

Rule, "log show syspolicyd" (each line normalised: the [pid:tid] after the process name is dropped; both sides print it only for some lines):
  SHARED    each class must show on both sides, with the same text: Security's trust evaluation activity and the notarisation daemon's
            error 3. Counts are not compared: the Mac's block spans the launch, translocation and open steps, Linux's one assessment.
  MAC_ONLY  Gatekeeper's exec-time scan (performScan, evaluateScanResult, the denial breadcrumb, GatekeeperPolicyScanError). On the Mac
            the kernel's AppleSystemPolicy asks syspolicyd for it when quarantined code runs; dxrun has no such exec hook, and the
            kext's interface to syspolicyd is private. Must be absent on Linux: if one shows, the rule fails so the class is moved.
  LINUX_ONLY syspolicyd's start-up lines (it starts inside the 3-minute window here; on the Mac it started at boot) and the notarisation
            daemon's error 51 (ENETUNREACH: no network route under dxrun, as in 697).
  Any other line on either side is a DIFF: a new line must be classified.
The Mac's "log show launch" block (the app run from the volume) is not produced by this lane; LAUNCH classifies each of its lines.
"""
import os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)

DMG = os.path.join(REPO, "docs/research/artifacts/inix-591/CatalystLab-notarised.dmg")
ART = os.path.join(REPO, "docs/research/artifacts/inix-731")
MAC = os.path.join(REPO, "docs/research/artifacts/inix-726/mac-oracle.txt")
ORACLE = os.path.join(HERE, "oracle726.sh")

SERVICES = [["/usr/libexec/lsd"], ["/usr/libexec/trustd"], ["/usr/sbin/securityd", "-i"], ["/usr/libexec/syspolicyd"],
            ["/usr/libexec/logd"], ["/usr/libexec/logd_helper"]]
NAMES = "com.apple.trustd$,com.apple.SecurityServer$,com.apple.security.,com.apple.lsd.,com.apple.logd"
# logd and logd_helper are root daemons on the Mac; `log show` runs as an admin user there. logd checks an admin reader's group membership
# with opendirectoryd, which is not here, so the reader runs as root (the store and its lines are the same for both)
ROOT_PROGS = "/usr/sbin/securityd,/usr/libexec/logd,/usr/libexec/logd_helper,/usr/bin/log"
PREDICATE = 'process == "syspolicyd"'
# oracle726.sh's pipeline after `log show`: grep -iE, then sed -E (time stamp; "[digits:digits]"), cut -c1-240, tail -n 30
GREP = r"IOSLab|prompt|translocat|GK |evaluat|notari|scan"
SED = [(r"^[0-9-]+ [0-9:.]+ +", ""), (r"\[[0-9:]+\]", "")]
CUT, TAIL = 240, 30

SHARED = [("trust evaluation activity", r"A  syspolicyd \(Security\) SecTrustEvaluateIfNecessary"),
          ("notarisation daemon error 3", r"Df syspolicyd \[com\.apple\.securityd:SecError\] Error checking with notarization daemon: 3")]
EXEC_SCAN = "Gatekeeper's exec-time scan: the kernel's AppleSystemPolicy asks syspolicyd when quarantined code runs; dxrun has no exec hook"
MAC_ONLY = [("GK performScan", r"Df syspolicyd \[com\.apple\.syspolicy\.exec:default\] GK performScan: .*"),
            ("GK evaluateScanResult", r"Df syspolicyd \[com\.apple\.syspolicy\.exec:default\] GK evaluateScanResult: .*"),
            ("denial breadcrumb", r"Df syspolicyd \[com\.apple\.syspolicy\.exec:default\] Clearing Gatekeeper denial breadcrumb: .*"),
            ("policy scan error", r"E  syspolicyd \[com\.apple\.syspolicy\.exec:default\] Error Domain=GatekeeperPolicyScanError .*")]
LINUX_ONLY = [("syspolicyd start-up", r"Df syspolicyd \[com\.apple\.(?:network:path\] nw_path_evaluator_start |syspolicy\.kext:default\] Starting kext evaluation queue\.$"
                                      r"|syspolicy\.exec:default\] (?:Global YARA scan aggregation: |GK Migration Compatibility Date: |GK Skip Seen Software: |GK Is MDM System: )).*"),
              ("notarisation daemon error 51", r"Df syspolicyd \[com\.apple\.securityd:SecError\] Error checking with notarization daemon: 51")]
# the Mac's "log show launch" block: each line's class and why this lane does not produce it
LAUNCH = [("kernel sandbox report", r"(?:E|Df) +kernel\[\d+:[0-9a-f]+\] (?:\[com\.apple\.sandbox\.reporting:violation\] |IOUC ).*",
           "Mac-only: the kernel's Sandbox (MACF) reports violations; dxrun's Sandbox is a stand-in that denies nothing and reports nothing"),
          ("launchservicesd check-in", r"Df launchservicesd\[\d+:[0-9a-f]+\] \[com\.apple\.launchservices:cas\] CHECKIN:.*",
           "not run here: EQ in 10.INIX-730's lane (live730.py, logd beside 729's launch)"),
          ("runningboardd assertion", r"Df runningboardd\[\d+:[0-9a-f]+\] \[com\.apple\.runningboard:ttl\] Acquiring assertion .*",
           "not run here: EQ in 10.INIX-730's lane (live730.py, runningboardd as a job)"),
          ("runningboardd assertion (continued)", r"\t(?:<RBS\w+\| .*|\]>)", "the multi-line message of the line above")]


def blocks(text):
    """{step: (lines, exit)} of a transcript in oracle726.sh's "== step ==" format."""
    return {m.group(1): (m.group(2).rstrip("\n").split("\n") if m.group(2).strip() else [], int(m.group(3)))
            for m in re.finditer(r"^== (.+?) ==\n(.*?)^exit: (\d+)$", text, re.M | re.S)}


def pipe(lines):
    """oracle726.sh's grep | sed | cut | tail on `log show` output."""
    out = []
    for l in lines:
        if not re.search(GREP, l, re.I): continue
        for a, b in SED: l = re.sub(a, b, l, count=1 if a.startswith("^") else 0)
        out.append(l[:CUT])
    return out[-TAIL:]


def norm(l):
    """The [pid:tid] after the process name dropped (the compact style prints it for some lines only)."""
    return re.sub(r"^(\w+ +\S+?)\[\d+:[0-9a-f]+\]( |$)", r"\1\2", l)


def classify(l, table):
    for name, rx, *_ in table:
        if re.fullmatch(rx, l): return name
    return None


def rules(lane_t, mac_t):
    """[(verdict, class, why)]: EQ, MAC-ONLY, LINUX-ONLY, LAUNCH (a Mac launch line, classified), DIFF, MISSING."""
    L, M = blocks(lane_t), blocks(mac_t); out = []
    for side, b in (("lane", L), ("mac", M)):
        if "log show syspolicyd" not in b: return [("MISSING", "log show syspolicyd", f"no block in the {side} transcript")]
    (lines, lc), (mlines, mc) = L["log show syspolicyd"], M["log show syspolicyd"]
    ln, mn = [norm(x) for x in lines], [norm(x) for x in mlines]
    if lc or mc: out.append(("DIFF", "exit", f"log show exit: lane {lc}, mac {mc}"))
    for name, rx in SHARED:
        a, b = sum(bool(re.fullmatch(rx, x)) for x in ln), sum(bool(re.fullmatch(rx, x)) for x in mn)
        out.append(("EQ" if a and b else "DIFF", name, f"lane {a}, mac {b} lines" + ("" if a and b else ": must show on both")))
    for name, rx in MAC_ONLY:
        a, b = sum(bool(re.fullmatch(rx, x)) for x in ln), sum(bool(re.fullmatch(rx, x)) for x in mn)
        if a: out.append(("DIFF", name, f"a Mac-only class now shows on Linux ({a} lines): move it to SHARED"))
        elif b: out.append(("MAC-ONLY", name, f"mac {b} lines; {EXEC_SCAN}"))
    for name, rx in LINUX_ONLY:
        a = sum(bool(re.fullmatch(rx, x)) for x in ln)
        if a: out.append(("LINUX-ONLY", name, f"lane {a} lines"))
    for side, xs, tables in (("lane", ln, SHARED + LINUX_ONLY), ("mac", mn, SHARED + MAC_ONLY)):
        for x in xs:
            if not classify(x, tables): out.append(("DIFF", "unclassified", f"{side}: {x}"))
    if "log show launch" in M:
        seen = {}
        for x in M["log show launch"][0]:
            c = classify(x, LAUNCH)
            if not c: out.append(("DIFF", "unclassified", f"mac launch: {x}")); continue
            seen[c] = seen.get(c, 0) + 1
        why = {n: w for n, _, w in LAUNCH}
        for c, k in seen.items(): out.append(("LAUNCH", c, f"mac {k} lines; {why[c]}"))
    return out


def report(rs):
    for v, c, why in rs: print(f"{v:10} {c}" + (f"  ({why})" if why else ""))
    n = {v: sum(r[0] == v for r in rs) for v in ("EQ", "MAC-ONLY", "LINUX-ONLY", "LAUNCH", "DIFF", "MISSING")}
    print(f"live731: {n['EQ']} EQ of {len(SHARED)} shared line classes, {n['MAC-ONLY']} Mac-only, {n['LINUX-ONLY']} Linux-only, "
          f"{n['LAUNCH']} launch classes, {n['DIFF']} DIFF, {n['MISSING']} missing")
    return 0 if n["EQ"] == len(SHARED) and not n["DIFF"] and not n["MISSING"] else 1


def client_blocks(log, nserv):
    """lshost's output cut into [(pid, lines, exit)] per client, in spawn order; service, lshost and dxrun lines dropped."""
    seen = 0; order = []; body = {}; codes = {}; cur = None
    for l in log.splitlines():
        m = re.match(r"lshost: spawned (\S+) pid (\d+)$", l)
        if m:
            seen += 1
            if seen > nserv: p = int(m.group(2)); order.append(p); body[p] = []; cur = p
            continue
        m = re.match(r"lshost: (?:service )?pid (\d+) exited status 0x([0-9a-f]+)$", l)
        if m:
            p, st = int(m.group(1)), int(m.group(2), 16); codes[p] = st >> 8 if (st & 0x7f) == 0 else 128 + (st & 0x7f)
            if p == cur: cur = None
            continue
        if cur is None or l.startswith(("lshost:", "dxrun:", "objc[", "qemu")): continue
        body[cur].append(l)
    return [(p, body[p], codes.get(p, 255)) for p in order]


def transcript(log, tmp):
    (_, a, ac), (_, s, sc) = client_blocks(log, len(SERVICES))
    out = "== spctl assess (setup) ==\n" + "".join(l.replace(tmp, "$W") + "\n" for l in a) + f"exit: {ac}\n"
    out += "\n== log show syspolicyd ==\n" + "".join(l + "\n" for l in pipe(s)) + f"exit: {sc}\n"
    return out


def run(root, outdir):
    import attach726 as A
    for v in ("DXRUN", "MACHBROKER", "LSHOST"):
        if not os.environ.get(v): sys.exit(f"live731: set {v}")
    for p in ("usr/libexec/logd", "usr/libexec/logd_helper"):
        if not os.path.isfile(os.path.join(root, p)): sys.exit(f"live731: the root has no /{p} (sysvol.py get /{p})")
    os.makedirs(outdir, exist_ok=True)
    diag = os.path.join(root, "var/db/diagnostics"); shutil.rmtree(diag, ignore_errors=True); os.makedirs(diag)  # a fresh store
    os.makedirs(os.path.join(root, "var/db/uuidtext"), exist_ok=True)  # logd creates neither; on the Mac both exist
    spc = os.path.join(root, "var/db/SystemPolicyConfiguration"); keep = tempfile.mkdtemp(prefix="inix731-spc-", dir="/var/tmp")
    t = tempfile.mkdtemp(prefix="inix731-", dir="/var/tmp"); mnt = os.path.join(t, "mnt")
    try:
        if os.path.isdir(spc): shutil.copytree(spc, os.path.join(keep, "spc"), symlinks=True)
        import live693 as L693
        L693.prepare_root(root)
        A.attach(DMG, mnt)  # the notarised app on the attached volume, as oracle726.sh assesses it
        argv = [os.environ["LSHOST"]]
        for i, s in enumerate(SERVICES): argv += (["--"] if i else []) + s
        argv += ["--", "/usr/sbin/spctl", "--assess", "-vv", os.path.join(mnt, "IOSLab.app")]
        argv += ["--", "/usr/bin/log", "show", "--last", "3m", "--predicate", PREDICATE, "--style", "compact"]
        env = dict(os.environ, DXROOT=root, DXRUN_LAUNCHD=os.environ["LSHOST"], DXRUN_ROOT_PROGS=ROOT_PROGS, DXRUN_TASKTOKENS="1",
                   LSHOST_QUIET="1", LSHOST_SERVICES=str(len(SERVICES)), LSHOST_AFTER=str(len(SERVICES)), LSHOST_DELAY="60",
                   LSHOST_NAMES=NAMES, LSHOST_ALIAS="com.apple.trustd.agent=com.apple.trustd")
        env.pop("DXRUN_TRACE", None)
        p = subprocess.run(["timeout", "1500", "sh", os.path.join(REPO, "scripts/darwinuser/broker.sh"), "sh", os.path.join(REPO, "scripts/darwinuser/run.sh"), "1440"] + argv,
                           env=env, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        log = p.stdout.decode("utf-8", "replace")
        open(os.path.join(outdir, "lshost.log"), "w").write("\n".join(l.replace(t, "$W") for l in log.splitlines() if not l.startswith("objc[")) + "\n")
        tr = transcript(log, t); open(os.path.join(outdir, "transcript.txt"), "w").write(tr)
    finally:
        try: A.detach(mnt)
        except Exception: pass
        if os.path.isdir(os.path.join(keep, "spc")): shutil.rmtree(spc, ignore_errors=True); shutil.copytree(os.path.join(keep, "spc"), spc, symlinks=True)
        shutil.rmtree(keep, ignore_errors=True)
        for q in A.walk(t):
            if not os.path.islink(q): os.chmod(q, 0o700)
        shutil.rmtree(t, ignore_errors=True)
    return report(rules(tr, open(MAC).read()))


def selftest():
    lane_t = open(os.path.join(ART, "transcript.txt")).read(); mac_t = open(MAC).read(); n = 0
    rs = rules(lane_t, mac_t)
    assert sum(r[0] == "EQ" for r in rs) == len(SHARED) and not [r for r in rs if r[0] in ("DIFF", "MISSING")], rs; n += 1
    assert {r[1] for r in rs if r[0] == "MAC-ONLY"} == {c for c, _ in MAC_ONLY}, rs; n += 1          # the Mac record holds every exec-scan class
    assert {r[1] for r in rs if r[0] == "LAUNCH"} == {c for c, *_ in LAUNCH}, rs; n += 1             # and every launch line is classified
    # the pipeline is oracle726.sh's
    sh = open(ORACLE).read(); line = next(l for l in sh.splitlines() if l.startswith('step "log show syspolicyd"'))
    assert f"grep -iE '{GREP}'" in line and f"cut -c1-{CUT}" in line and f"tail -n {TAIL}" in line and PREDICATE.replace('"', '\\"') in line, line; n += 1
    assert pipe(["2026-11-10 21:14:41.890 Df syspolicyd[3672492:38616f] [com.apple.syspolicy.exec:default] GK Is MDM System: 0", "x"]) == \
        ["Df syspolicyd[3672492:38616f] [com.apple.syspolicy.exec:default] GK Is MDM System: 0"]; n += 1  # hex tid: the Mac's sed keeps it too
    assert norm("A  syspolicyd[182:21eb] (Security) SecTrustEvaluateIfNecessary") == "A  syspolicyd (Security) SecTrustEvaluateIfNecessary"; n += 1
    # each rule fails on a changed answer
    blk = lambda t: t.split("== log show syspolicyd ==\n", 1)
    def lane_with(lines):
        head, _ = blk(lane_t); return head + "== log show syspolicyd ==\n" + "".join(l + "\n" for l in lines) + "exit: 0\n"
    ll = blocks(lane_t)["log show syspolicyd"][0]
    for name, bad in [("trust evaluation activity", [l for l in ll if "SecTrustEvaluateIfNecessary" not in l]),              # the activity gone
                      ("notarisation daemon error 3", [l.replace("notarization daemon: 3", "notarization daemon: 5") for l in ll]),  # another code
                      ("GK performScan", ll + ["Df syspolicyd[1:2a] [com.apple.syspolicy.exec:default] GK performScan: PST: (path: 0), (team: x)"]),
                      ("unclassified", ll + ["Df syspolicyd [com.apple.syspolicy:default] something new"])]:
        assert ("DIFF", name) in [r[:2] for r in rules(lane_with(bad), mac_t)], name; n += 1
    assert ("DIFF", "unclassified") in [r[:2] for r in rules(lane_t, mac_t.replace("GK performScan: PST", "GK somethingElse: PST", 1))]; n += 1
    assert ("DIFF", "unclassified") in [r[:2] for r in rules(lane_t, mac_t.replace("CHECKIN:0x0", "CHECKOUT:0x0", 1))]; n += 1
    assert ("DIFF", "exit") in [r[:2] for r in rules(lane_with(ll)[:-len("exit: 0\n")] + "exit: 1\n", mac_t)]; n += 1   # log show failed
    assert rules(lane_t.replace("== log show syspolicyd ==", "== gone =="), mac_t)[0][0] == "MISSING"; n += 1
    # the cutter: six services skipped, two clients, their lines only
    log = "".join(f"lshost: spawned {s[0]} pid {10 + i}\n" for i, s in enumerate(SERVICES)) + \
          "lshost: spawned /usr/sbin/spctl pid 50\n/var/tmp/w/mnt/IOSLab.app: rejected\nobjc[3]: x\nlshost: pid 50 exited status 0x300\n" \
          "lshost: spawned /usr/bin/log pid 51\nTimestamp               Ty Process[PID:TID]\n" \
          "2026-11-10 21:14:41.890 A  syspolicyd[3:4] (Security) SecTrustEvaluateIfNecessary\nlshost: pid 51 exited status 0x0\n"
    tr = transcript(log, "/var/tmp/w")
    assert tr == "== spctl assess (setup) ==\n$W/mnt/IOSLab.app: rejected\nexit: 3\n\n== log show syspolicyd ==\nA  syspolicyd (Security) SecTrustEvaluateIfNecessary\nexit: 0\n", tr; n += 1
    print(f"live731 selftest: {n} checks OK")
    return 0


def main(a):
    if a[:1] == ["selftest"]: return selftest()
    if a[:1] == ["run"] and len(a) == 3: return run(os.path.abspath(a[1]), os.path.abspath(a[2]))
    if a[:1] == ["compare"] and len(a) == 3: return report(rules(open(a[1]).read(), open(a[2]).read()))
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
