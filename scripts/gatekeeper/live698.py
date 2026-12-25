#!/usr/bin/env python3
"""12.INIX-698: gatekeeper.yml on Linux with a network path, so `stapler validate` makes its online ticket look-up as on the Mac.

12.INIX-697 left the three `stapler validate` rows refused: stapler asks Apple's public CloudKit ticket service
(api.apple-cloudkit.com, container com.apple.gk.ticket-delivery) for the ticket of the code directory hash, and under dxrun there was
no network. This row gives the run one:

  - dxrun with DXRUN_NET=1 (net.c) puts the Darwin socket calls on the host's sockets and answers Network.framework's NECP client
    calls with one satisfied path through one interface;
  - dnssdhost (scripts/darwinuser/fixtures/dnssdhost.c), a seventh lshost service, stands in for mDNSResponder's
    com.apple.dnssd.service: it forwards each getaddrinfo to the host's DNS resolver and passes the records on as received.

Nothing is answered locally: the HTTPS request goes from stapler's own CFNetwork to Apple's live endpoint, and trustd evaluates the
server's certificate chain as on a Mac. No Apple account or credential is used; the look-up is the public, read-only one stapler makes.

  python3 -I scripts/gatekeeper/live698.py run ROOT OUT       # needs DXRUN, MACHBROKER, LSHOST and DNSSDHOST; writes OUT/transcript.txt, OUT/lshost.log
  python3 -I scripts/gatekeeper/live698.py compare TRANSCRIPT
  python3 -I scripts/gatekeeper/live698.py selftest

The steps, the Mac's answers and the rules are live697.py's; only `hdiutil attach` stays refused (no disk image driver)."""
import os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import oracle as O
import static_inputs as S
import live693 as L
import live697 as P

DNSSD = "com.apple.dnssd.service"
NAMES = P.NAMES + f",{DNSSD}$"
STAPLER_STEPS = [f"stapler {a}" for a in L.APPS[3:]] + ["stapler dmg"]
KNOWN = {k: v for k, v in P.KNOWN.items() if k not in STAPLER_STEPS}
KNOWN_TEXT = {k: v for k, v in P.KNOWN_TEXT.items() if k not in STAPLER_STEPS}
steps = P.steps


def compare(ours, t="$TMP"):
    keep = P.KNOWN, P.KNOWN_TEXT
    try:
        P.KNOWN, P.KNOWN_TEXT = KNOWN, KNOWN_TEXT
        return P.compare(ours, t)
    finally:
        P.KNOWN, P.KNOWN_TEXT = keep


def report(rows):
    for st, step, note in rows: print(f"{st:<8} {step:<52} {note[:220]}")
    n = {s: sum(r[0] == s for r in rows) for s in ("EQ", "GAP", "REFUSED", "DIFF", "MISSING")}
    print(f"gatekeeper 698: {n['EQ']} EQ, {n['GAP']} known gaps, {n['REFUSED']} refused, {n['DIFF']} DIFF, {n['MISSING']} missing, over {len(rows)} steps")
    return 0 if not n["DIFF"] and not n["MISSING"] else 1


def services():
    return P.SERVICES + [[os.environ.get("DNSSDHOST", "dnssdhost")]]


def transcript_from_log(log, names, tmp):
    """live697's cutter, with dnssdhost's own lines (written while a client runs) left out of the client blocks."""
    keep = L.SERVICES
    try:
        L.SERVICES = services()
        return L.transcript_from_log("\n".join(l for l in log.splitlines() if not l.startswith("dnssdhost: ")), names, tmp)
    finally:
        L.SERVICES = keep


ART = os.path.join(REPO, "docs/research/artifacts/inix-698")
MAC_V = ["mac-xcode26-42091545468.txt", "mac-xcode27-42091552036.txt"]  # stapler698.sh on the Mac, 2026-11-05
LINUX_V = "linux-stapler-v.txt"  # `stapler validate -v` on the same three inputs under dxrun, the same day


def tickets(text):
    """[(recordName, recordChangeTag, signedTicket)] of the CloudKit answers that `stapler validate -v` prints, in order"""
    out = []
    for m in re.finditer(r'signedTicket =\s*\{\s*type = BYTES;\s*value = "([^"]+)";.*?recordChangeTag = (\S+);\s*recordName = "([^"]+)";', text, re.S):
        out.append((m.group(3), m.group(2), m.group(1)))
    return out


def lookups(log):
    """dnssdhost's resolver lines: each name asked, and the records the host's resolver gave for it"""
    return [l for l in log.splitlines() if l.startswith("dnssdhost: ")]


def run(root, outdir):
    for v in ("DXRUN", "MACHBROKER", "LSHOST", "DNSSDHOST"):
        if not os.environ.get(v): sys.exit(f"live698: set {v}")
    if not os.path.isfile(os.path.join(root, P.DIM.lstrip("/"), "Contents/Info.plist")): sys.exit(f"live698: the root has no {P.DIM} (sysvol.py tree)")
    os.makedirs(outdir, exist_ok=True)
    spc = os.path.join(root, "var/db/SystemPolicyConfiguration"); keep = tempfile.mkdtemp(prefix="inix698-spc-", dir="/var/tmp")
    t = tempfile.mkdtemp(prefix="inix698-", dir="/var/tmp")
    try:
        shutil.copytree(spc, os.path.join(keep, "spc"), symlinks=True)
        L.prepare_root(root)
        for app in L.APPS: S.extract_zip(os.path.join(O.ARTEFACTS, app + ".zip"), os.path.join(t, app))
        S.extract_zip(os.path.join(O.ARTEFACTS, L.APPS[0] + ".zip"), os.path.join(t, "q"))
        S.extract_zip(os.path.join(O.ARTEFACTS, L.APPS[3] + ".zip"), os.path.join(t, "qn"))
        os.makedirs(os.path.join(t, "dmg")); shutil.copy(L.DMG, os.path.join(t, "dmg"))
        import dmg_read
        dmg_read.extract_apps(L.DMG, os.path.join(t, "dmgapp"))
        svc = services()
        argv = [os.environ["LSHOST"]]
        for i, s in enumerate(svc): argv += (["--"] if i else []) + s
        st = steps(t); clients = P.SETUP + [(s, cmd) for s, cmd, *_ in st]
        for _, cmd in clients: argv += ["--"] + cmd
        env = dict(os.environ, DXROOT=root, DXRUN_LAUNCHD=os.environ["LSHOST"], DXRUN_ROOT_PROGS="/usr/sbin/securityd", DXRUN_NET="1",
                   LSHOST_QUIET="1", LSHOST_SERVICES=str(len(svc)), LSHOST_AFTER="6", LSHOST_DELAY="90", LSHOST_NAMES=NAMES,
                   LSHOST_ALIAS="com.apple.trustd.agent=com.apple.trustd")
        env.pop("DXRUN_TRACE", None)
        p = subprocess.run(["timeout", "3000", "sh", os.path.join(REPO, "scripts/darwinuser/broker.sh"), "sh", os.path.join(REPO, "scripts/darwinuser/run.sh"), "2940"] + argv,
                           env=env, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        log = p.stdout.decode("utf-8", "replace")
        open(os.path.join(outdir, "lshost.log"), "w").write("\n".join(l.replace(t, "$TMP") for l in log.splitlines() if not l.startswith("objc[")) + "\n")
        open(os.path.join(outdir, "dns.txt"), "w").write("\n".join(lookups(log)) + "\n")
        tr = transcript_from_log(log, [s for s, _ in clients], t); open(os.path.join(outdir, "transcript.txt"), "w").write(tr)
    finally:
        shutil.rmtree(spc, ignore_errors=True); shutil.copytree(os.path.join(keep, "spc"), spc, symlinks=True)
        shutil.rmtree(keep, ignore_errors=True); shutil.rmtree(t, ignore_errors=True)
    return report(compare(L.parse_transcript(tr)))


def selftest():
    n = 0
    st = steps("$TMP"); names = [s for s, *_ in st]
    assert len(st) == 18 and set(STAPLER_STEPS) <= set(names); n += 1
    assert set(KNOWN) == {"hdiutil-attach dmg"} and set(KNOWN_TEXT) == {"hdiutil-attach dmg"}; n += 1
    want = dict((s, (w, e)) for s, _, w, e, _ in st)
    assert want["stapler dmg"][0] == ["Processing: CatalystLab-notarised.dmg", "The validate action worked!"], want["stapler dmg"]; n += 1
    assert all(want[s][0][-1] == "The validate action worked!" for s in STAPLER_STEPS), [want[s] for s in STAPLER_STEPS]; n += 1
    # the Mac's answers everywhere, attach refused as recorded: 18 EQ, 1 refused
    good = "".join(f"=== {s}\n" + "".join(x + "\n" for x in w) + f"exit {0 if e is None else e}\n" for s, _, w, e, _ in st)
    head, tail, kc = KNOWN_TEXT["hdiutil-attach dmg"]
    today = re.sub(r"(=== hdiutil-attach dmg\n)[^=]*", lambda m: m.group(1) + "".join(x + "\n" for x in head + tail) + f"exit {kc}\n", good)
    rows = compare(L.parse_transcript(today))
    assert not [r for r in rows if r[0] in ("DIFF", "MISSING")] and sum(r[0] == "REFUSED" for r in rows) == 1 and sum(r[0] == "EQ" for r in rows) == 17, rows; n += 1
    # failures: stapler back to the offline refusal (697), a failed look-up of another kind, a missing step
    for body in (["Processing: IOSLab.app", "error is Error Domain=NSURLErrorDomain Code=-1003 ...", *P.STAPLER_TAIL], ["Processing: IOSLab.app", "The validate action failed! Error 65."]):
        s = STAPLER_STEPS[0]
        bad = re.sub(rf"(=== {re.escape(s)}\n)[^=]*", lambda m: m.group(1) + "".join(x + "\n" for x in body) + "exit 68\n", today)
        assert ("DIFF", s) in [r[:2] for r in compare(L.parse_transcript(bad))]; n += 1
    assert ("MISSING", "stapler dmg") in [r[:2] for r in compare({})]; n += 1
    # the cutter skips seven services (dnssdhost last) and drops dnssdhost's lines from a client's block
    svc = services()
    log = "".join(f"lshost: spawned {s[0]} pid {10 + i}\n" for i, s in enumerate(svc)) + \
          f"lshost: spawned {P.LSREGISTER} pid 50\nlshost: pid 50 exited status 0x0\nlshost: spawned {L.STAPLER} pid 51\nProcessing: /var/tmp/w/x/IOSLab.app\n" \
          f"dnssdhost: getaddrinfo id 1 api.apple-cloudkit.com protocols 0\nThe validate action worked!\nlshost: pid 51 exited status 0x0\n"
    tr = transcript_from_log(log, ["setup lsregister", names[0]], "/var/tmp/w")
    assert tr == f"=== setup lsregister\nexit 0\n=== {names[0]}\nProcessing: $TMP/x/IOSLab.app\nThe validate action worked!\nexit 0\n", tr; n += 1
    assert lookups(log) == ["dnssdhost: getaddrinfo id 1 api.apple-cloudkit.com protocols 0"]; n += 1
    # Apple's answer: the Linux look-ups returned the same CloudKit records, change tags and signed tickets as both Macs that day
    lin = tickets(open(os.path.join(ART, LINUX_V)).read())
    assert len(lin) == 3 and [r[0] for r in lin] == ["2/2/ec8bd11bc369d0d26cfc78e91ad465995e65ea5a", "2/2/743d207fa0d261cc1040f99cbe3f08564e914d00",
                                                       "2/2/2c045cf8fda9ebdeb96addf2d1d21a5147907615"], [r[:2] for r in lin]; n += 1
    for f in MAC_V:
        assert tickets(open(os.path.join(ART, f)).read()) == lin, f; n += 1
    assert open(os.path.join(ART, LINUX_V)).read().count("The validate action worked!") == 3; n += 1
    print(f"self-test gatekeeper 698: {n} cases pass")
    return 0


def main():
    a = sys.argv[1:]
    if a[:1] == ["selftest"]: return selftest()
    if a[:1] == ["compare"] and len(a) == 2: return report(compare(L.parse_transcript(open(a[1]).read())))
    if a[:1] == ["run"] and len(a) == 3: return run(os.path.abspath(a[1]), os.path.abspath(a[2]))
    sys.exit(__doc__)


if __name__ == "__main__": sys.exit(main())
