#!/usr/bin/env python3
"""10.INIX-730: the app translocation cells of gatekeeper.yml, and the launch lines of `log show` (runningboardd's assertion and
launchservicesd's check-in of the app, filed here by 10.INIX-729), on Linux.

Mac record: docs/research/artifacts/inix-730/mac-oracle.txt (oracle730.sh, run 42862099611, macOS 26.5 arm64) for translocation, and
docs/research/artifacts/inix-726/mac-oracle.txt (oracle726.sh) for "log show launch". The app is 8.INIX-297's notarised MacLab (deployment
target 26.0, so the Mac runner can open it; the 591 IOSLab has 27.0 and `open` fails there with -10825), committed unchanged as
artefacts/inix-730/MacLab.zip and MacLab.dmg (the zip oracle730.sh unpacks; no symbolic links in it).

  env DXRUN=.. MACHBROKER=.. LSHOST=.. NOTIFYHOST=.. SBX730=.. TL726=.. python3 -I scripts/gatekeeper/live730.py run ROOT OUT
  python3 -I scripts/gatekeeper/live730.py compare LANE MAC730 MAC726
  python3 -I scripts/gatekeeper/live730.py selftest      # offline: the committed transcript against both records; each rule fails on a change

ROOT is 731's root (726's, with logd and logd_helper) plus runningboardd: /usr/libexec/runningboardd, its LaunchDaemons plist and
/System/Library/LifecyclePolicy, and (10.INIX-734) /usr/libexec/configd, /usr/libexec/diskarbitrationd and their LaunchDaemons plists
(sysvol.py get). SBX730 and TL726 are the probes built on Linux (fixtures/sbx730.c, fixtures/tl726.c); NOTIFYHOST is
fixtures/notifyhost.c built for macOS like lshost.
The jobs are mac688's "catalyst-trustd" job set with runningboardd, logd and logd_helper, and (10.INIX-734) notifyhost (the notifyd
stand-in), configd and diskarbitrationd: lsd's translocation server opens a DiskArbitration session at start (published
libsecurity_translocate, SecTranslocateDANotification.cpp), diskarbitrationd needs configd's SCDynamicStore and notifyd's
notify_register_mach_port (published DAMain.c), and Apple's notifyd serves nothing until launchd's event publisher answers it (published
Libnotify notifyd.c), which lshost cannot. configd runs with -d, its foreground option: launchd's configd stays in the foreground, and
under lshost the plist's plain configd daemonises and its child aborts (10.INIX-688). The steps run in turn as lshost clients.

Rules (each step is "== name ==", lines, "exit: N" as oracle730.sh prints it):
  PROBE  the inputs of SecTranslocateURLShouldRunTranslocated (sbx730: fstatfs, quarantine flags, the Sandbox approval policy) and the
         call itself (tl726), on a quarantined (0083), a user-approved (00c3) and a plain copy of the app, the app on the attached
         quarantined dmg, an Apple `ditto` copy of it, and the 591 IOSLab on its volume and its copy: the same lines and exit code.
         sbx730's first step compares paths 1-3: the Mac's paths 4 and 5 (/Applications, Calculator on the sealed system volume) have
         no counterpart in the Darwin root. tl726 on a plain copy prints host paths and the device of the mount, normalised.
         tl726's secure-directory line (SecTranslocateCreateSecureDirectoryForURL) is one of them: lsd's translocation server
         refuses the probe (no com.apple.private.app-translocation.create entitlement), EPERM on both sides (10.INIX-734).
  LAUNCH "log show launch" (oracle726.sh's predicate and pipeline), with the launch of IOSLab from its volume before it: each class in
         SHARED shows on both sides; the kernel's Sandbox reports are Mac-only (dxrun's Sandbox reports nothing, 731); any other
         line is a DIFF.
The `open` launch (and so the translocated run and lsappinfo) is not here: see docs/research/inix-730-gatekeeper-open-translocation.md.
"""
import os, re, shutil, stat, subprocess, sys, tempfile, time, zipfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(REPO, "scripts/darwinuser"))

ART = os.path.join(REPO, "docs/research/artifacts/inix-730")
MAC730 = os.path.join(ART, "mac-oracle.txt")
MAC726 = os.path.join(REPO, "docs/research/artifacts/inix-726/mac-oracle.txt")
IOSDMG = os.path.join(REPO, "docs/research/artifacts/inix-591/CatalystLab-notarised.dmg")
QTN = "user.darwin.com.apple.quarantine"
APP, EXE = "MacLab.app", "Contents/MacOS/MacLab"
EXTRA = ["/System/Library/LaunchDaemons/com.apple.runningboardd.plist",
         "/System/Library/LaunchDaemons/com.apple.logd.plist", "/System/Library/LaunchDaemons/com.apple.logd_helper.plist"]
# 10.INIX-734: lsd's translocation server needs diskarbitrationd, which needs configd and notifyd (NOTIFYHOST, the stand-in)
DA = ["/System/Library/LaunchDaemons/com.apple.configd.plist", "/System/Library/LaunchDaemons/com.apple.diskarbitrationd.plist"]
DA_ARGV = {"com.apple.configd": ["/usr/libexec/configd", "-d"]}
NOTIFY_NAME = "com.apple.system.notification_center"
LOG_ROOT = ["/usr/libexec/logd", "/usr/libexec/logd_helper", "/usr/bin/log"]  # logd checks a reader's admin group with opendirectoryd (731)
LAUNCH_TIME = 40  # seconds IOSLab runs before SIGTERM (the Mac's lines come in the first seconds)
# oracle726.sh's "log show launch"
PREDICATE = ('eventMessage CONTAINS[c] "IOSLab" AND (process == "launchservicesd" OR process == "runningboardd" OR process == "amfid" '
             'OR process == "kernel" OR process == "syspolicyd")')
CUT, TAIL = 240, 25

PROBES = ["sbx730 quarantined, user approved, plain", "tl726 quarantined", "tl726 user approved", "tl726 plain",
          "sbx730 on the volume and a ditto copy of it", "tl726 app on the volume", "sbx730 IOSLab on its volume and its ditto copy"]
SHARED = [("launchservicesd check-in", r"Df launchservicesd \[com\.apple\.launchservices:cas\] CHECKIN:0x0-0x[0-9a-f]+ <pid> uk\.co\.dynacom\.inix\.ioslab"),
          ("runningboardd assertion", r"Df runningboardd \[com\.apple\.runningboard:ttl\] Acquiring assertion targeting \[app<Unknown\(<pid>\)\(<uid>\)>:<pid>\] "
                                      r"from originator \[app<Unknown\(<pid>\)\(<uid>\)>:<pid>\] with description <RBSAssertionDescri.*")]
CONT = r"\t(?:<RBS\w+\| .*|\]>)"  # the assertion's message continues on these lines
HEADER = r"Timestamp +Ty Process\[PID:TID\]"  # log show's first line; the Mac's tail -n 25 cuts it off when there are more lines
# SecTranslocateCreateSecureDirectoryForURL: on the Mac lsd's translocation server refuses the probe (no
# com.apple.private.app-translocation.create entitlement: EPERM). Before 10.INIX-734 that server did not start here (no DiskArbitration
# session: lsd logged "Failed to start translocation service ... Code=12") and the client failed to connect: EINVAL. Now a DIFF.
SECURE_DIR = "create secure directory error: "
SECURE_DIR_MAC = SECURE_DIR + "domain code 1: The operation couldn't be completed. Operation not permitted"
SECURE_DIR_NOSERVER = SECURE_DIR + "domain code 22: The operation couldn't be completed. Invalid argument"
MAC_ONLY = [("kernel sandbox report", r"(?:E|Df) +kernel (?:\[com\.apple\.sandbox\.reporting:violation\] |IOUC ).*",
             "the kernel's Sandbox (MACF) reports violations; dxrun's Sandbox is a stand-in that denies nothing and reports nothing (731)")]


def blocks(text):
    return {m.group(1): (m.group(2).rstrip("\n").split("\n") if m.group(2).strip() else [], int(m.group(3)))
            for m in re.finditer(r"^== (.+?) ==\n(.*?)^exit: (\d+)$", text, re.M | re.S)}


def norm_probe(l):
    l = l.replace("’", "'")
    l = re.sub(r"from /dev/\S+", "from <dev>", l)
    return l


def paths(lines, n):
    """sbx730's lines of paths 1..n."""
    out = []; k = 0
    for l in lines:
        m = re.match(r"path (\d+):$", l)
        if m: k = int(m.group(1))
        if k <= n: out.append(l)
    return out


def norm_launch(l):
    l = re.sub(r"^(\S+ +\S+?)\[\d+:[0-9a-f]+\]( |$)", r"\1\2", l)                      # [pid:tid] after the process name
    l = re.sub(r"(CHECKIN:0x0-0x[0-9a-f]+) \d+ ", r"\1 <pid> ", l)
    l = re.sub(r"app<Unknown\(\d+\)\(\d+\)>:\d+", "app<Unknown(<pid>)(<uid>)>:<pid>", l)
    return l


def launch_class(l):
    for name, rx in SHARED:
        if re.fullmatch(rx, l): return "shared", name
    for name, rx, _ in MAC_ONLY:
        if re.fullmatch(rx, l): return "mac-only", name
    if re.fullmatch(CONT, l) or re.fullmatch(HEADER, l): return "cont", None
    return None, None


def rules(lane_t, mac730_t, mac726_t):
    """[(verdict, step or class, why)]: EQ, MAC-ONLY, DIFF, MISSING."""
    L, M, M6 = blocks(lane_t), blocks(mac730_t), blocks(mac726_t); out = []
    for s in PROBES:
        if s not in L or s not in M: out.append(("MISSING", s, "lane" if s not in L else "mac")); continue
        (a, ac), (b, bc) = L[s], M[s]
        if s == PROBES[0]: a, b = paths(a, 3), paths(b, 3)
        a, b = [norm_probe(x) for x in a], [norm_probe(x) for x in b]
        if a == b and ac == bc: out.append(("EQ", s, f"{len(a)} lines, exit {ac}"))
        else: out.append(("DIFF", s, f"exit lane {ac} mac {bc}; lane {a} mac {b}"))
    s = "log show launch"
    if s not in L or s not in M6: return out + [("MISSING", s, "lane" if s not in L else "mac")]
    seen = {"lane": {}, "mac": {}}
    for side, (xs, c) in (("lane", L[s]), ("mac", M6[s])):
        if c: out.append(("DIFF", s, f"{side} exit {c}"))
        for x in xs:
            k, name = launch_class(norm_launch(x))
            if k is None or (side == "lane" and k == "mac-only"): out.append(("DIFF", "unclassified", f"{side}: {x}")); continue
            if name: seen[side][name] = seen[side].get(name, 0) + 1
    for name, _ in SHARED:
        a, b = seen["lane"].get(name, 0), seen["mac"].get(name, 0)
        out.append(("EQ" if a and b else "DIFF", name, f"lane {a}, mac {b} lines" + ("" if a and b else ": must show on both")))
    for name, _, why in MAC_ONLY:
        if seen["mac"].get(name): out.append(("MAC-ONLY", name, f"mac {seen['mac'][name]} lines; {why}"))
    return out


def report(rs):
    for v, c, why in rs: print(f"{v:9} {c}" + (f"  ({why})" if why else ""))
    n = {v: sum(r[0] == v for r in rs) for v in ("EQ", "MAC-ONLY", "DIFF", "MISSING")}
    want = len(PROBES) + len(SHARED)
    print(f"live730: {n['EQ']} EQ of {want}, {n['MAC-ONLY']} Mac-only, {n['DIFF']} DIFF, {n['MISSING']} missing")
    return 0 if n["EQ"] == want and not n["DIFF"] and not n["MISSING"] else 1


def pipe_launch(lines):
    """oracle726.sh's grep -v CFNetwork | sed -E (time stamp) | cut -c1-240 | tail -n 25."""
    out = [re.sub(r"^[0-9-]+ [0-9:.]+ +", "", l, count=1)[:CUT] for l in lines if "CFNetwork" not in l]
    return out[-TAIL:]


# the clients, in order: (step name or None for a set-up step, argv); W is the work folder
def clients(w, sbx, tl):
    q, qa, u = (os.path.join(w, x, APP) for x in ("q", "qa", "u"))
    mnt, dc = os.path.join(w, "mnt", APP), os.path.join(w, "dc", APP)
    cm, cu = os.path.join(w, "cmnt", "IOSLab.app"), os.path.join(w, "cu", "IOSLab.app")
    return [(PROBES[0], [sbx, q, qa, u]), (PROBES[1], [tl, q]), (PROBES[2], [tl, qa]), (PROBES[3], [tl, u]),
            ("ditto (setup)", ["/usr/bin/ditto", mnt, dc]), (PROBES[4], [sbx, mnt, dc]), (PROBES[5], [tl, mnt]),
            ("ditto IOSLab (setup)", ["/usr/bin/ditto", cm, cu]), (PROBES[6], [sbx, cm, cu]),
            ("launch IOSLab from its volume (setup)", [os.path.join(cm, "Contents/MacOS/IOSLab")]),
            ("log show launch", ["/usr/bin/log", "show", "--last", "3m", "--predicate", PREDICATE, "--style", "compact"])]


def transcript(log, w, steps, nserv):
    import live731 as L731
    cs = L731.client_blocks(log, nserv); out = ""
    for (name, _), (_, lines, code) in zip(steps, cs):
        if name == "log show launch": lines = pipe_launch(lines)
        else: lines = [l.replace(w, "$W") for l in lines]
        out += f"\n== {name} ==\n" + "".join(l + "\n" for l in lines) + f"exit: {code}\n"
    for name, _ in steps[len(cs):]: out += f"\n== {name} ==\nnot run\nexit: 255\n"
    return out.lstrip("\n")


def stage(w):
    """The work folder: three copies of the notarised MacLab (quarantined, user approved, plain), MacLab.dmg attached from a
    quarantined copy, the 591 IOSLab dmg attached the same way; the quarantine values are oracle730.sh's."""
    import attach726 as A
    t = "%x" % int(time.time()); vals = {"q": f"0083;{t};Safari;", "qa": f"00c3;{t};Safari;", "u": None}
    for d, v in vals.items():
        os.makedirs(os.path.join(w, d))
        with zipfile.ZipFile(os.path.join(ART, "MacLab.zip")) as z:
            for i in z.infolist():
                assert not stat.S_ISLNK(i.external_attr >> 16) and ".." not in i.filename.split("/"), i.filename
                x = z.extract(i, os.path.join(w, d))
                if i.external_attr >> 16: os.chmod(x, (i.external_attr >> 16) & 0o7777)
        if v:
            for r, ds, fs in os.walk(os.path.join(w, d, APP)):
                for x in [r] + [os.path.join(r, y) for y in fs]:
                    if not os.path.islink(x): os.setxattr(x, QTN, v.encode())
    for img, mnt in ((os.path.join(ART, "MacLab.dmg"), "mnt"), (IOSDMG, "cmnt")):
        c = os.path.join(w, os.path.basename(img)); shutil.copy(img, c); os.setxattr(c, QTN, vals["q"].encode())
        A.attach(c, os.path.join(w, mnt))
    for d in ("dc", "cu"): os.makedirs(os.path.join(w, d))
    return A


def run(root, outdir):
    import mac688 as M
    for v in ("DXRUN", "MACHBROKER", "LSHOST", "NOTIFYHOST", "SBX730", "TL726"):
        if not os.environ.get(v): sys.exit(f"live730: set {v}")
    for p in ["usr/libexec/runningboardd", "usr/libexec/logd", "usr/libexec/logd_helper", "usr/libexec/configd",
              "usr/libexec/diskarbitrationd"] + [x.lstrip("/") for x in EXTRA + DA]:
        if not os.path.isfile(os.path.join(root, p)): sys.exit(f"live730: the root has no /{p} (sysvol.py get /{p})")
    os.makedirs(outdir, exist_ok=True)
    pls = DA + M.JOBS["catalyst-trustd"] + EXTRA
    jobs = [M.job_of(open(os.path.join(root, p.lstrip("/")), "rb").read(), p) for p in pls]
    for j in jobs: j["argv"] = DA_ARGV.get(j["label"], j["argv"])
    jobs.insert(0, {"plist": "-", "label": "notifyhost", "argv": [os.environ["NOTIFYHOST"]], "names": [NOTIFY_NAME], "root": False})
    diag = os.path.join(root, "var/db/diagnostics"); shutil.rmtree(diag, ignore_errors=True); os.makedirs(diag)  # a fresh store (731)
    os.makedirs(os.path.join(root, "var/db/uuidtext"), exist_ok=True)
    w = tempfile.mkdtemp(prefix="i730-", dir="/var/tmp"); home = os.path.join(w, "home"); tmp = os.path.join(w, "tmp")
    os.makedirs(home); os.makedirs(tmp); M.prepare_root(root, home)
    A = None
    try:
        A = stage(w)
        steps = clients(w, os.environ["SBX730"], os.environ["TL726"])
        argv = [os.environ["LSHOST"]]
        for i, j in enumerate(jobs): argv += (["--"] if i else []) + j["argv"]
        for _, c in steps: argv += ["--"] + c
        env = {k: os.environ[k] for k in ("PATH", "DXRUN", "MACHBROKER", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") if k in os.environ}
        env.update({k: v for k, v in os.environ.items() if k in M.DX_OPTS})
        le = M.lshost_env(jobs)
        le["DXRUN_ROOT_PROGS"] = ",".join(sorted(set(le["DXRUN_ROOT_PROGS"].split(",") + LOG_ROOT) - {""}))
        env.update(le, DXROOT=root, HOME=home, TMPDIR=tmp, DXRUN_LAUNCHD=os.environ["LSHOST"], LSHOST_QUIET="1", DXRUN_TASKTOKENS="1",
                   LSHOST_DELAY="10", LSHOST_GAP="5", LSHOST_CLIENT_TIMEOUT=str(LAUNCH_TIME))
        p = subprocess.run(["timeout", "1500", "sh", os.path.join(REPO, "scripts/darwinuser/broker.sh"), "sh", os.path.join(REPO, "scripts/darwinuser/run.sh"), "1440"] + argv,
                           env=env, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        log = p.stdout.decode("utf-8", "replace")
        open(os.path.join(outdir, "lshost.log"), "w").write("\n".join(l.replace(w, "$W") for l in log.splitlines() if not l.startswith("objc[")) + "\n")
        tr = transcript(log, w, steps, len(jobs)); open(os.path.join(outdir, "transcript.txt"), "w").write(tr)
    finally:
        if A:
            for m in ("mnt", "cmnt"):
                try: A.detach(os.path.join(w, m))
                except Exception: pass
        for r, ds, fs in os.walk(w):
            for x in ds + fs:
                q = os.path.join(r, x)
                if not os.path.islink(q): os.chmod(q, 0o700)
        shutil.rmtree(w, ignore_errors=True)
    return report(rules(tr, open(MAC730).read(), open(MAC726).read()))


def selftest():
    lane_t = open(os.path.join(ART, "transcript.txt")).read(); m730 = open(MAC730).read(); m726 = open(MAC726).read(); n = 0
    rs = rules(lane_t, m730, m726)
    assert sum(r[0] == "EQ" for r in rs) == len(PROBES) + len(SHARED) and not [r for r in rs if r[0] in ("DIFF", "MISSING")], rs; n += 1
    assert {r[1] for r in rs if r[0] == "MAC-ONLY"} == {c for c, *_ in MAC_ONLY}, rs; n += 1
    # oracle726.sh's launch predicate and pipeline; oracle730.sh's quarantine values and probe steps
    sh = open(os.path.join(HERE, "oracle726.sh")).read(); line = next(l for l in sh.splitlines() if l.startswith('step "log show launch"'))
    assert PREDICATE.replace('"', '\\"') in line and f"cut -c1-{CUT}" in line and f"tail -n {TAIL}" in line and "grep -v CFNetwork" in line, line; n += 1
    sh = open(os.path.join(HERE, "oracle730.sh")).read()
    assert 'Q="0083;' in sh and 'QA="00c3;' in sh and all(f'step "{s}"' in sh for s in PROBES), "oracle730.sh steps"; n += 1
    # each rule fails on a changed answer
    def sub(t, step, a, b):
        h, rest = t.split(f"== {step} ==\n", 1); body, tail = rest.split("exit:", 1)
        return h + f"== {step} ==\n" + body.replace(a, b) + "exit:" + tail
    def add(t, step, line):
        h, rest = t.split(f"== {step} ==\n", 1); body, tail = rest.split("exit:", 1)
        return h + f"== {step} ==\n" + body + line + "\nexit:" + tail
    # 10.INIX-734: the secure-directory line is the Mac's EPERM in each tl726 step that reaches it; lsd's server not started (EINVAL) is a DIFF
    for st in (PROBES[1], PROBES[2], PROBES[5]):
        assert SECURE_DIR_MAC in [norm_probe(x) for x in blocks(lane_t)[st][0]] and SECURE_DIR_MAC in [norm_probe(x) for x in blocks(m730)[st][0]], st; n += 1
        assert ("DIFF", st) in [r[:2] for r in rules(sub(lane_t, st, SECURE_DIR_MAC.replace("'", "’"), SECURE_DIR_NOSERVER), m730, m726)], st; n += 1
    for step, a, b in [(PROBES[0], "flags 0x00c3", "flags 0x0083"),                               # the user approval lost
                       (PROBES[0], "rv 0 errno 0 approval none", "rv 0 errno 0 approval set"),     # 726's EPERM cause back
                       (PROBES[1], "ok=1 value=1", "ok=0 value=0"),                                # translocation refused
                       (PROBES[3], "ok=1 value=0", "ok=1 value=1"),                                # a plain copy translocated
                       (PROBES[4], "quarantine-mount 1", "quarantine-mount 0"),                    # the mount's quarantine lost
                       (PROBES[4], "flags 0x0083", "none (-1)"),                                   # the volume's files not quarantined
                       (PROBES[6], "type hfs", "type apfs")]:
        assert ("DIFF", step) in [r[:2] for r in rules(sub(lane_t, step, a, b), m730, m726)], (step, a); n += 1
    assert ("DIFF", "launchservicesd check-in") in [r[:2] for r in rules(sub(lane_t, "log show launch", "CHECKIN", "CHECKOUT"), m730, m726)]; n += 1
    assert ("DIFF", "runningboardd assertion") in [r[:2] for r in rules(sub(lane_t, "log show launch", "Acquiring assertion", "Dropping assertion"), m730, m726)]; n += 1
    assert ("DIFF", "unclassified") in [r[:2] for r in rules(add(lane_t, "log show launch", "Df launchservicesd [x] new"), m730, m726)]; n += 1
    assert ("DIFF", "unclassified") in [r[:2] for r in rules(add(lane_t, "log show launch",
             "E  kernel[0:1] [com.apple.sandbox.reporting:violation] Sandbox: IOSLab(1) deny(1) x"), m730, m726)]; n += 1  # Mac-only on Linux
    assert rules(lane_t.replace(f"== {PROBES[5]} ==", "== gone =="), m730, m726)[5][0] == "MISSING"; n += 1
    # normalisers
    assert norm_launch("Df launchservicesd[128:2111] [com.apple.launchservices:cas] CHECKIN:0x0-0x24024 1940 uk.co.dynacom.inix.ioslab") == \
        "Df launchservicesd [com.apple.launchservices:cas] CHECKIN:0x0-0x24024 <pid> uk.co.dynacom.inix.ioslab"; n += 1
    assert paths(["path 1:", "a", "path 4:", "b"], 3) == ["path 1:", "a"]; n += 1
    assert pipe_launch(["2026-11-10 12:00:00.000 Df x CFNetwork y", "2026-11-10 12:00:00.000 Df launchservicesd z"]) == ["Df launchservicesd z"]; n += 1
    print(f"live730 selftest: {n} checks OK")
    return 0


def main(a):
    if a[:1] == ["selftest"]: return selftest()
    if a[:1] == ["run"] and len(a) == 3: return run(os.path.abspath(a[1]), os.path.abspath(a[2]))
    if a[:1] == ["compare"] and len(a) == 4: return report(rules(open(a[1]).read(), open(a[2]).read(), open(a[3]).read()))
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
