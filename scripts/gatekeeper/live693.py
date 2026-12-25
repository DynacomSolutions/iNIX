#!/usr/bin/env python3
"""12.INIX-693: the rest of gatekeeper.yml on Linux, after the live decision of 12.INIX-677. Apple's lsd, trustd, securityd and syspolicyd run under dxrun as services of lshost; stapler, xattr, spctl, codesign, hdiutil and arch run as its clients, on the five
Catalyst zips of 10.INIX-526 (examples/runtime-artefacts) and the notarised dmg of 10.INIX-591 (docs/research/artifacts/inix-591).

  python3 -I scripts/gatekeeper/live693.py run ROOT OUT      # needs DXRUN, MACHBROKER and LSHOST; writes OUT/transcript.txt and OUT/lshost.log
  python3 -I scripts/gatekeeper/live693.py compare TRANSCRIPT # compare a transcript with the Mac's recorded behaviour
  python3 -I scripts/gatekeeper/live693.py selftest           # offline checks of the parser and the rules

Each step has the Mac's recorded answer and where it is recorded. A step is EQ when Linux gives that answer. A step listed in KNOWN is GAP
(Linux differs for a known reason) or REFUSED (Linux cannot do it black-box; the transcript must show the recorded refusal text). A known step
that starts to agree, or any other difference, fails the comparison, so a closed gap must be taken out of KNOWN. Exit 0 when every step is
EQ or a known GAP or REFUSED.

12.INIX-707: since 12.INIX-697 (dxrun gives a DXRUN_ROOT_PROGS sender uid 0 and answers task_name_for_pid), the stapled ticket registers and
securityd sets up each client's session; that needs /private/var/db/mds/messages in the root, and without it securityd stopped on a SIGSEGV
at the fourth stapler step. prepare_root() makes it (live697.py and live698.py use the same set-up). The ticket gaps of 693 are closed: the two
quarantined spctl steps are EQ with the -vv origin line (297), the notarised apps' stapler steps are REFUSED (online CloudKit look-up, as in
697). The dmg's stapler step stays GAP here: this root has no DiskImageMounter.app, which 697 adds."""
import os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import oracle as O
import static_inputs as S

APPS = ["CatalystLab-maccatalyst-adhoc", "CatalystLab-maccatalyst-adhoc-min26", "CatalystLab-maccatalyst-adhoc-min26-idiom-mac",
        "CatalystLab-maccatalyst-devid-notarised", "CatalystLab-maccatalyst-devid-notarised-min26"]
DMG = os.path.join(REPO, "docs/research/artifacts/inix-591/CatalystLab-notarised.dmg")
STAPLER = "/Applications/Xcode_27.app/Contents/Developer/usr/bin/stapler"
QTN = "0083;69a00000;Safari;"  # as a browser download sets it (vm_check.sh), with a fixed time so the transcript is stable
# trustdFileHelper is left out: it now starts and checks in, but with it trustd stops on a SIGSEGV (docs/research/artifacts/inix-693/trustdfilehelper.txt)
SERVICES = [["/usr/libexec/lsd"], ["/usr/libexec/trustd"], ["/usr/sbin/securityd", "-i"], ["/usr/libexec/syspolicyd"]]

R526 = "docs/research/artifacts/inix-526-check-{xcode26,xcode27,xcode26-repeat}.txt"
R270 = "docs/research/inix-270-results.json and inix-297-gatekeeper-enforcing.md (MacLab, both runners)"
R523 = "docs/research/inix-523-results.json and inix-523-rosetta.md"
SIGNER = "origin=Developer ID Application: Dynacom Solutions Ltd (EXAMPLE001)"
R297 = "docs/research/inix-297-gatekeeper-enforcing.md (-vv: accepted, source Notarized Developer ID, origin Developer ID Application: Dynacom Solutions Ltd (EXAMPLE001))"


def steps(t):
    """[(step, argv, expected lines, compare exit, source)] for the work directory t. Expected lines have paths cut as verdict() cuts them."""
    a = lambda app: f"{t}/{app}/IOSLab.app"
    mac = mac_stapler()
    out = [(f"stapler {app}", [STAPLER, "validate", a(app)], mac[app], None, R526) for app in APPS]
    out += [
        ("quarantine-write adhoc", ["/usr/bin/xattr", "-w", "-r", "com.apple.quarantine", QTN, f"{t}/q/IOSLab.app"], [], 0, "vm_check.sh (no output, exit 0)"),
        ("quarantine-read adhoc", ["/usr/bin/xattr", "-p", "com.apple.quarantine", f"{t}/q/IOSLab.app"], [QTN], 0, "xattr(1): the value written"),
        ("spctl-quarantined adhoc", ["/usr/sbin/spctl", "--assess", "--type", "execute", "-vv", f"{t}/q/IOSLab.app"], ["rejected"], 3, R523),
        ("quarantine-write devid-notarised", ["/usr/bin/xattr", "-w", "-r", "com.apple.quarantine", QTN, f"{t}/qn/IOSLab.app"], [], 0, "vm_check.sh"),
        ("spctl-quarantined devid-notarised", ["/usr/sbin/spctl", "--assess", "--type", "execute", "-vv", f"{t}/qn/IOSLab.app"],
         ["accepted", "source=Notarized Developer ID", SIGNER], 0, R297),
        ("stapler dmg", [STAPLER, "validate", f"{t}/dmg/CatalystLab-notarised.dmg"], ["Processing: CatalystLab-notarised.dmg", "The validate action worked!"], None, R270),
        ("quarantine-write dmg", ["/usr/bin/xattr", "-w", "com.apple.quarantine", QTN, f"{t}/dmg/CatalystLab-notarised.dmg"], [], 0, "vm_check.sh"),
        ("spctl-open dmg", ["/usr/sbin/spctl", "--assess", "--type", "open", "--context", "context:primary-signature", "-vv", f"{t}/dmg/CatalystLab-notarised.dmg"],
         ["accepted", "source=Notarized Developer ID", SIGNER], 0, R297),
        ("hdiutil-verify dmg", ["/usr/bin/hdiutil", "verify", f"{t}/dmg/CatalystLab-notarised.dmg"], ['hdiutil: verify: checksum of "CatalystLab-notarised.dmg" is VALID'], 0, R270),
        ("hdiutil-attach dmg", ["/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", f"{t}/mnt", f"{t}/dmg/CatalystLab-notarised.dmg"],
         ["/dev/disk", "mounted"], 0, R270),
        ("codesign dmg-app", ["/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=2", f"{t}/dmgapp/IOSLab.app"],
         ["valid on disk", "satisfies its Designated Requirement"], 0, R270),
        # 10.INIX-939: the "arch -x86_64 no-rosetta" step is gone: iNIX makes arm64 macOS apps only and checks no Rosetta (10.INIX-919)
    ]
    return out


# stapler validate asks Apple's CloudKit ticket service (api.apple-cloudkit.com, container com.apple.gk.ticket-delivery) for the ticket of the
# cdhash, after reading the stapled one (12.INIX-697). No network call to Apple's notarisation service is made here; without DXRUN_NET dxrun
# has no resolver either, so the look-up fails and stapler exits 68 (12.INIX-698 makes it with DXRUN_NET=1).
CLOUDKIT = "stapler validate looks the ticket up online (api.apple-cloudkit.com, com.apple.gk.ticket-delivery); no network call to Apple's notarisation service is allowed here"
KNOWN = {
    "stapler CatalystLab-maccatalyst-devid-notarised": ("REFUSED", CLOUDKIT),
    "stapler CatalystLab-maccatalyst-devid-notarised-min26": ("REFUSED", CLOUDKIT),
    "stapler dmg": ("GAP", "stapler classes the dmg as a document (this root has no DiskImageMounter.app, so LaunchServices has no disk image type) and exits 66"),
    "hdiutil-attach dmg": ("REFUSED", "attaching needs the kernel's disk image driver and diskarbitrationd; there is no kernel side under dxrun"),
}
STAPLER_TAIL = ["CloudKit's response is inconsistent with expections: (null)", "The validate action failed! Error 68."]
# (first lines, last lines, exit code) Linux must show for a known gap or refusal, so a changed failure is seen; the lines between carry a
# request UUID and a resolver time
KNOWN_TEXT = {
    "stapler CatalystLab-maccatalyst-devid-notarised": (["Processing: IOSLab.app"], STAPLER_TAIL, 68),
    "stapler CatalystLab-maccatalyst-devid-notarised-min26": (["Processing: IOSLab.app"], STAPLER_TAIL, 68),
    "stapler dmg": (["Processing: CatalystLab-notarised.dmg", "Stapler is incapable of working with Document files."], [], 66),
    "hdiutil-attach dmg": (["hdiutil: attach failed - Device not configured"], [], 1),
}


def shows(got, code, kt):
    head, tail, kc = kt
    return code == kc and got[:len(head)] == head and (not tail or got[-len(tail):] == tail) and len(got) >= len(head) + len(tail) \
        and (tail or len(got) == len(head))


def prepare_root(root):
    """What the services need in ROOT that is not in the system volume (live693, live697 and live698 alike). A path missing from the root
    goes to the host's, where a daemon running as root under dxrun gets EACCES."""
    open(os.path.join(root, "var/db/.GKRearmTimer"), "a").close()  # syspolicyd opens it O_CREAT
    for d in ("0", "T", "C"): os.makedirs(os.path.join(root, "var/folders/zz/zyxvpxvq6csfxvn_n0000000000000", d), exist_ok=True)  # lsd's system store
    # securityd's per-session MDS message files (a Mac has the directory); without it securityd stops on a SIGSEGV when it sets up a
    # client's session (12.INIX-697, 12.INIX-707)
    os.makedirs(os.path.join(root, "var/db/mds/messages"), exist_ok=True)


def cut(l):
    """One output line with the work directory's paths reduced to the last component."""
    l = l.rstrip()
    m = re.match(r"(.*?)(?:\$TMP|/var/tmp|/tmp)\S*/((?:IOSLab\.app|CatalystLab-notarised\.dmg))(\"?)(.*)$", l)
    if m: l = m.group(1) + m.group(2) + m.group(3) + m.group(4)
    m = re.match(r"^(?:IOSLab\.app|CatalystLab-notarised\.dmg): (.*)$", l)
    return m.group(1) if m else l


def verdict(lines):
    return [cut(l) for l in lines if l.strip() and not l.startswith(("Checksumming ", "verified ")) and ": verified " not in l]


def mac_stapler():
    """{app: lines} of `stapler validate` in the INIX-526 logs; the three logs must agree."""
    got = {}
    for log in O.LOGS:
        lines = open(log).read().splitlines(); app = None
        for i, l in enumerate(lines):
            m = re.match(r"=== INIX-526 APP (\S+)", l)
            if m: app = m.group(1); continue
            if app and l == "--- stapler validate":
                j = i + 1; body = []
                while j < len(lines) and not lines[j].startswith(("---", "===", "exit ")): body.append(lines[j]); j += 1
                got.setdefault(app, set()).add(tuple(verdict(body)))
    for app, v in got.items():
        if len(v) != 1: raise SystemExit(f"live693: the INIX-526 logs disagree on stapler {app}: {v}")
    return {app: list(next(iter(v))) for app, v in got.items()}


def parse_transcript(text):
    out = {}; cur = None; body = []
    for l in text.splitlines():
        m = re.match(r"=== (.+)$", l)
        if m: cur = m.group(1); body = []; continue
        m = re.match(r"exit (\d+)$", l)
        if m and cur: out[cur] = (verdict(body), int(m.group(1))); cur = None; continue
        if cur is not None: body.append(l)
    return out


def compare(ours, t="$TMP"):
    rows = []
    for step, _, want, wexit, src in steps(t):
        if step not in ours: rows.append(("MISSING", step, "no step in the transcript")); continue
        got, code = ours[step]
        same = got == want and (wexit is None or code == wexit)
        if step in KNOWN:
            kind, why = KNOWN[step]
            if same: rows.append(("DIFF", step, f"known {kind.lower()} no longer shows: take it out of KNOWN")); continue
            if not shows(got, code, KNOWN_TEXT[step]): rows.append(("DIFF", step, f"known {kind.lower()} changed: Linux {got} exit {code}, expected {KNOWN_TEXT[step]}")); continue
            rows.append((kind, step, f"{why}; Mac {want} ({src})")); continue
        rows.append(("EQ" if same else "DIFF", step, f"{got} exit {code} ({src})" if same else f"Linux {got} exit {code}, Mac {want} exit {wexit} ({src})"))
    return rows


def report(rows):
    for st, step, note in rows: print(f"{st:<8} {step:<52} {note[:220]}")
    n = {s: sum(r[0] == s for r in rows) for s in ("EQ", "GAP", "REFUSED", "DIFF", "MISSING")}
    print(f"gatekeeper remainder: {n['EQ']} EQ, {n['GAP']} known gaps, {n['REFUSED']} refused, {n['DIFF']} DIFF, {n['MISSING']} missing, over {len(rows)} steps")
    return 0 if not n["DIFF"] and not n["MISSING"] else 1


def transcript_from_log(log, names, tmp):
    """lshost's combined output cut into one block per client, in spawn order; the services' lines are dropped."""
    nserv = len(SERVICES); seen = 0; order = []; body = {}; codes = {}; cur = None
    for l in log.splitlines():
        m = re.match(r"lshost: spawned (\S+) pid (\d+)$", l)
        if m:
            p = int(m.group(2)); seen += 1
            if seen > nserv: order.append(p); body[p] = []; cur = p
            continue
        m = re.match(r"lshost: (?:service )?pid (\d+) exited status 0x([0-9a-f]+)$", l)
        if m:
            p = int(m.group(1)); st = int(m.group(2), 16)
            codes[p] = st >> 8 if (st & 0x7f) == 0 else 128 + (st & 0x7f)
            if p == cur: cur = None
            continue
        if l.startswith(("lshost:", "dxrun:", "objc[", "qemu-aarch64:")) or cur is None: continue
        body[cur].append(l.replace(tmp, "$TMP"))
    out = []
    for name, p in zip(names, order):
        out.append(f"=== {name}"); out += body[p]; out.append(f"exit {codes.get(p, 255)}")
    return "\n".join(out) + "\n"


def run(root, outdir):
    for v in ("DXRUN", "MACHBROKER", "LSHOST"):
        if not os.environ.get(v): sys.exit(f"live693: set {v}")
    os.makedirs(outdir, exist_ok=True)
    spc = os.path.join(root, "var/db/SystemPolicyConfiguration"); keep = tempfile.mkdtemp(prefix="inix693-spc-", dir="/var/tmp")
    t = tempfile.mkdtemp(prefix="inix693-", dir="/var/tmp")
    try:
        shutil.copytree(spc, os.path.join(keep, "spc"), symlinks=True)
        prepare_root(root)
        for app in APPS: S.extract_zip(os.path.join(O.ARTEFACTS, app + ".zip"), os.path.join(t, app))
        S.extract_zip(os.path.join(O.ARTEFACTS, APPS[0] + ".zip"), os.path.join(t, "q"))
        S.extract_zip(os.path.join(O.ARTEFACTS, APPS[3] + ".zip"), os.path.join(t, "qn"))
        os.makedirs(os.path.join(t, "dmg")); shutil.copy(DMG, os.path.join(t, "dmg"))
        import dmg_read
        dmg_read.extract_apps(DMG, os.path.join(t, "dmgapp"))  # the app the Mac checks on the mounted dmg, read out of the HFS+ volume
        argv = [os.environ["LSHOST"]]
        for i, s in enumerate(SERVICES): argv += (["--"] if i else []) + s
        st = steps(t)
        for _, cmd, _, _, _ in st: argv += ["--"] + cmd
        env = dict(os.environ, DXROOT=root, DXRUN_LAUNCHD=os.environ["LSHOST"], DXRUN_ROOT_PROGS="/usr/sbin/securityd", LSHOST_QUIET="1",
                   LSHOST_SERVICES=str(len(SERVICES)), LSHOST_AFTER="5", LSHOST_DELAY="90",
                   LSHOST_NAMES="com.apple.trustd$,com.apple.SecurityServer$,com.apple.security.,com.apple.lsd.",
                   LSHOST_ALIAS="com.apple.trustd.agent=com.apple.trustd")
        env.pop("DXRUN_TRACE", None)
        p = subprocess.run(["timeout", "2700", "sh", os.path.join(REPO, "scripts/darwinuser/broker.sh"), "sh", os.path.join(REPO, "scripts/darwinuser/run.sh"), "2640"] + argv,
                           env=env, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        log = p.stdout.decode("utf-8", "replace")
        open(os.path.join(outdir, "lshost.log"), "w").write("\n".join(l.replace(t, "$TMP") for l in log.splitlines() if not l.startswith("objc[")) + "\n")
        tr = transcript_from_log(log, [s[0] for s in st], t); open(os.path.join(outdir, "transcript.txt"), "w").write(tr)
    finally:
        shutil.rmtree(spc, ignore_errors=True); shutil.copytree(os.path.join(keep, "spc"), spc, symlinks=True)
        shutil.rmtree(keep, ignore_errors=True); shutil.rmtree(t, ignore_errors=True)
    return report(compare(parse_transcript(tr)))


def selftest():
    n = 0
    mac = mac_stapler()
    assert mac[APPS[0]] == ["Processing: IOSLab.app", "IOSLab.app does not have a ticket stapled to it."], mac; n += 1
    assert mac[APPS[3]] == ["Processing: IOSLab.app", "The validate action worked!"], mac; n += 1
    assert cut('hdiutil: verify: checksum of "/var/tmp/inix693-x/dmg/CatalystLab-notarised.dmg" is VALID') == 'hdiutil: verify: checksum of "CatalystLab-notarised.dmg" is VALID'; n += 1
    # a transcript with the Mac's answers everywhere: every step EQ, every known step fails as closed
    st = steps("$TMP")
    good = "".join(f"=== {s}\n" + "".join(x + "\n" for x in want) + f"exit {0 if wexit is None else wexit}\n" for s, _, want, wexit, _ in st)
    rows = compare(parse_transcript(good))
    assert all(r[0] == "EQ" for r in rows if r[1] not in KNOWN) and all(r[0] == "DIFF" for r in rows if r[1] in KNOWN), rows; n += 1
    # Linux as it is today: known steps show their recorded head and tail (the lines between may vary), the run passes
    today = good
    for s, (head, tail, kc) in KNOWN_TEXT.items():
        mid = ["error is Error Domain=NSURLErrorDomain Code=-1003 ... LocalDataTask <0-1>", "), NSLocalizedDescription=..."] if tail else []
        today = re.sub(rf"(=== {re.escape(s)}\n)[^=]*", lambda m: m.group(1) + "".join(x + "\n" for x in head + mid + tail) + f"exit {kc}\n", today)
    rows = compare(parse_transcript(today))
    assert not [r for r in rows if r[0] in ("DIFF", "MISSING")] and [sum(r[0] == k for r in rows) for k in ("EQ", "GAP", "REFUSED")] == [12, 1, 3], rows; n += 1
    # 12.INIX-707: the ticket gaps of 693 stay closed: an Unnotarized answer or stapler's old exit 65 is a DIFF
    bad = today.replace(f"=== spctl-open dmg\naccepted\nsource=Notarized Developer ID\n{SIGNER}\nexit 0", "=== spctl-open dmg\nrejected\nsource=Unnotarized Developer ID\nexit 3")
    assert ("DIFF", "spctl-open dmg") in [r[:2] for r in compare(parse_transcript(bad))]; n += 1
    bad = re.sub(rf"(=== stapler {APPS[3]}\n)[^=]*", lambda m: m.group(1) + "Processing: IOSLab.app\nexit 65\n", today)
    assert ("DIFF", f"stapler {APPS[3]}") in [r[:2] for r in compare(parse_transcript(bad))]; n += 1
    # 12.INIX-707: the root set-up makes securityd's MDS directory (without it securityd stops on a SIGSEGV at the fourth stapler step)
    with tempfile.TemporaryDirectory() as r:
        os.makedirs(os.path.join(r, "var/db")); prepare_root(r)
        assert all(os.path.isdir(os.path.join(r, d)) for d in ("var/db/mds/messages", "var/folders/zz/zyxvpxvq6csfxvn_n0000000000000/T")), r; n += 1
    # failures: an accepted ad hoc app, a lost quarantine flag, a changed refusal, a missing step
    bad = today.replace("=== spctl-quarantined adhoc\nrejected\nexit 3", "=== spctl-quarantined adhoc\naccepted\nexit 0")
    assert ("DIFF", "spctl-quarantined adhoc") in [r[:2] for r in compare(parse_transcript(bad))]; n += 1
    bad = today.replace(f"=== quarantine-read adhoc\n{QTN}\nexit 0", "=== quarantine-read adhoc\nxattr: No such xattr: com.apple.quarantine\nexit 1")
    assert ("DIFF", "quarantine-read adhoc") in [r[:2] for r in compare(parse_transcript(bad))]; n += 1
    bad = today.replace("hdiutil: attach failed - Device not configured", "hdiutil: attach failed - no mountable file systems")
    assert ("DIFF", "hdiutil-attach dmg") in [r[:2] for r in compare(parse_transcript(bad))]; n += 1
    assert ("MISSING", f"stapler {APPS[0]}") in [r[:2] for r in compare({})]; n += 1
    # the cutter: services skipped, clients in order, a signal death read as 128+N
    names = [s for s, *_ in st][:2]
    log = "".join(f"lshost: spawned {s[0]} pid {10 + i}\n" for i, s in enumerate(SERVICES)) + 'lshost: check-in "com.apple.trustd"\n' + \
          f"lshost: spawned {STAPLER} pid 50\nProcessing: /var/tmp/w/{APPS[0]}/IOSLab.app\ndxrun: noise\nlshost: pid 50 exited status 0x4100\n" + \
          f"lshost: spawned {STAPLER} pid 51\nlshost: pid 51 exited status 0x6\n"
    tr = transcript_from_log(log, names, "/var/tmp/w")
    assert tr == f"=== {names[0]}\nProcessing: $TMP/{APPS[0]}/IOSLab.app\nexit 65\n=== {names[1]}\nexit 134\n", tr; n += 1
    print(f"self-test gatekeeper remainder: {n} cases pass")
    return 0


def main():
    a = sys.argv[1:]
    if a[:1] == ["selftest"]: return selftest()
    if a[:1] == ["compare"] and len(a) == 2: return report(compare(parse_transcript(open(a[1]).read())))
    if a[:1] == ["run"] and len(a) == 3: return run(os.path.abspath(a[1]), os.path.abspath(a[2]))
    sys.exit(__doc__)


if __name__ == "__main__": sys.exit(main())
