#!/usr/bin/env python3
"""12.INIX-677: the live Gatekeeper decision of the Mac oracle, replayed on Linux. Apple's own syspolicyd, trustd and securityd run under dxrun
(scripts/darwinuser) as services of lshost, the launchd stand-in; codesign and spctl run as its clients, on the five Catalyst zips that
10.INIX-526 judged on the Mac (examples/runtime-artefacts, logs docs/research/artifacts/inix-526-check-*.txt).

  python3 -I scripts/gatekeeper/live677.py run ROOT OUT      # needs DXRUN, MACHBROKER and LSHOST (the built dxrun, machbroker and lshost);
                                                            # writes OUT/transcript.txt and compares it as below
  python3 -I scripts/gatekeeper/live677.py compare TRANSCRIPT # compare a transcript with the INIX-526 logs
  python3 -I scripts/gatekeeper/live677.py selftest           # offline checks of the parser and the comparison rules

Per app two steps: `codesign --verify --deep --strict --verbose=2` and `spctl --assess --type execute -vv`. A step agrees (EQ) when its verdict
lines (path removed) and its exit code equal the Mac's in every INIX-526 log. A disagreement listed in KNOWN_GAPS is printed as GAP with its
reason and does not fail the comparison; any other disagreement, or a gap that no longer shows, is a failure, so a closed gap must be taken
out of KNOWN_GAPS. Exit 0 when every step is EQ or a known GAP."""
import os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import oracle as O
import static_inputs as S

APPS = ["CatalystLab-maccatalyst-adhoc", "CatalystLab-maccatalyst-adhoc-min26", "CatalystLab-maccatalyst-adhoc-min26-idiom-mac",
        "CatalystLab-maccatalyst-devid-notarised", "CatalystLab-maccatalyst-devid-notarised-min26"]
TOOLS = {"codesign": ["/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=2"], "spctl": ["/usr/sbin/spctl", "--assess", "--type", "execute", "-vv"]}
MAC_SECTION = {"codesign": "--- codesign --verify", "spctl": "--- spctl --assess --type execute"}
SERVICES = [["/usr/libexec/trustd"], ["/usr/sbin/securityd", "-i"], ["/usr/libexec/syspolicyd"]]
# (tool, app) -> why Linux differs. The notarised apps: syspolicyd refuses to register the stapled ticket (SecAssessmentTicketRegister -1, after
# trustd accepted the ticket's chain), so the notarisation requirement fails and spctl reads the app as an unnotarised Developer ID one.
TICKET = "syspolicyd does not register the stapled ticket under dxrun (SecAssessmentTicketRegister -1): spctl says Unnotarized Developer ID"
KNOWN_GAPS = {("spctl", "CatalystLab-maccatalyst-devid-notarised"): TICKET, ("spctl", "CatalystLab-maccatalyst-devid-notarised-min26"): TICKET}


def verdict(lines, exit):
    """The comparable part of a step's output: lines with the app path cut off, without blank lines, and the exit code."""
    out = []
    for l in lines:
        l = l.rstrip()
        if not l: continue
        m = re.match(r".*/IOSLab\.app: (.*)$", l)
        out.append(m.group(1) if m else l)
    return out, exit


def mac_steps():
    """{(tool, app): [(log, verdict)]} from the INIX-526 logs."""
    out = {}
    for log in O.LOGS:
        lines = open(log).read().splitlines(); app = None
        for i, l in enumerate(lines):
            m = re.match(r"=== INIX-526 APP (\S+)", l)
            if m: app = m.group(1); continue
            for tool, head in MAC_SECTION.items():
                if app and l == head:
                    j = i + 1; body = []
                    while j < len(lines) and not lines[j].startswith(("---", "===")) and not lines[j].startswith("exit "): body.append(lines[j]); j += 1
                    code = int(lines[j].split()[1]) if j < len(lines) and lines[j].startswith("exit ") else None
                    out.setdefault((tool, app), []).append((os.path.basename(log), verdict(body, code)))
    return out


def parse_transcript(text):
    """{(tool, app): verdict} from a transcript: blocks '=== TOOL APP', output lines, 'exit N'."""
    out = {}; cur = None; body = []
    for l in text.splitlines():
        m = re.match(r"=== (\S+) (\S+)$", l)
        if m: cur = (m.group(1), m.group(2)); body = []; continue
        m = re.match(r"exit (\d+)$", l)
        if m and cur: out[cur] = verdict(body, int(m.group(1))); cur = None; continue
        if cur: body.append(l)
    return out


def compare(ours, mac):
    """[(status, tool, app, note)]; status EQ, GAP, DIFF or MISSING."""
    rows = []
    for app in APPS:
        for tool in TOOLS:
            k = (tool, app); want = mac.get(k, [])
            if not want: rows.append(("DIFF", tool, app, "no Mac verdict in the INIX-526 logs")); continue
            if len({repr(v) for _, v in want}) != 1: rows.append(("DIFF", tool, app, f"the Mac logs disagree: {want}")); continue
            w = want[0][1]
            if k not in ours: rows.append(("MISSING", tool, app, "no step in the transcript")); continue
            got = ours[k]; same = got == w
            if k in KNOWN_GAPS: rows.append(("GAP" if not same else "DIFF", tool, app, KNOWN_GAPS[k] + f"; Linux {got}, Mac {w}" if not same else "known gap no longer shows: take it out of KNOWN_GAPS"))
            else: rows.append(("EQ" if same else "DIFF", tool, app, f"{got[0]} exit {got[1]}" if same else f"Linux {got}, Mac {w}"))
    return rows


def report(rows):
    for st, tool, app, note in rows: print(f"{st:<7} {tool:<8} {app:<46} {note[:200]}")
    n = {s: sum(r[0] == s for r in rows) for s in ("EQ", "GAP", "DIFF", "MISSING")}
    print(f"gatekeeper live decision: {n['EQ']} EQ, {n['GAP']} known gaps, {n['DIFF']} DIFF, {n['MISSING']} missing, over {len(rows)} Mac steps")
    return 0 if not n["DIFF"] and not n["MISSING"] else 1


def transcript_from_log(log, clients, tmp):
    """Cut lshost's combined output into one block per client, in spawn order. Lines of dxrun, lshost and the objc runtime are not client output."""
    pids = {}; order = []; body = {}; codes = {}; cur = None
    for l in log.splitlines():
        m = re.match(r"lshost: spawned (\S+) pid (\d+)$", l)
        if m:
            p = int(m.group(2))
            if m.group(1) in (TOOLS["codesign"][0], TOOLS["spctl"][0]): order.append(p); body[p] = []; cur = p
            continue
        m = re.match(r"lshost: pid (\d+) exited status 0x([0-9a-f]+)$", l)
        if m:
            p = int(m.group(1)); st = int(m.group(2), 16); codes[p] = st >> 8 if (st & 0x7f) == 0 else 128 + (st & 0x7f); cur = None
            continue
        if l.startswith(("lshost:", "dxrun:", "objc[")) or cur is None: continue
        body[cur].append(l.replace(tmp, "$TMP"))
    out = []
    for (tool, app), p in zip(clients, order):
        out.append(f"=== {tool} {app}"); out += body[p]; out.append(f"exit {codes.get(p, 255)}")
    return "\n".join(out) + "\n"


def run(root, outdir):
    for v in ("DXRUN", "MACHBROKER", "LSHOST"):
        if not os.environ.get(v): sys.exit(f"live677: set {v}")
    os.makedirs(outdir, exist_ok=True)
    spc = os.path.join(root, "var/db/SystemPolicyConfiguration"); keep = tempfile.mkdtemp(prefix="inix677-spc-", dir="/var/tmp")
    tmp = tempfile.mkdtemp(prefix="inix677-apps-", dir="/var/tmp")  # outside the root: dxrun shows a host path the root lacks
    try:
        shutil.copytree(spc, os.path.join(keep, "spc"), symlinks=True)  # spctl writes the SystemPolicy database: every run starts from the same one
        open(os.path.join(root, "var/db/.GKRearmTimer"), "a").close()  # syspolicyd opens it O_CREAT; through the overlay it would be the host /var/db
        argv = [os.environ["LSHOST"]]
        for i, s in enumerate(SERVICES): argv += (["--"] if i else []) + s
        clients = []
        for app in APPS:
            a = S.extract_zip(os.path.join(O.ARTEFACTS, app + ".zip"), os.path.join(tmp, app))
            for tool, cmd in TOOLS.items(): argv += ["--"] + cmd + [a]; clients.append((tool, app))
        env = dict(os.environ, DXROOT=root, DXRUN_LAUNCHD=os.environ["LSHOST"], DXRUN_ROOT_PROGS="/usr/sbin/securityd", LSHOST_QUIET="1",
                   LSHOST_SERVICES=str(len(SERVICES)), LSHOST_AFTER="5", LSHOST_DELAY="5", LSHOST_NAMES="com.apple.trustd$,com.apple.SecurityServer$,com.apple.security.",
                   LSHOST_ALIAS="com.apple.trustd.agent=com.apple.trustd")  # dxrun runs as a user: the per-user trustd agent is the system one here
        env.pop("DXRUN_TRACE", None)
        p = subprocess.run(["timeout", "1500", "sh", os.path.join(REPO, "scripts/darwinuser/broker.sh"), "sh", os.path.join(REPO, "scripts/darwinuser/run.sh"), "1440"] + argv,
                           env=env, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        log = p.stdout.decode("utf-8", "replace")
        open(os.path.join(outdir, "lshost.log"), "w").write("\n".join(l.replace(tmp, "$TMP") for l in log.splitlines() if not l.startswith("objc[")) + "\n")
        t = transcript_from_log(log, clients, tmp); open(os.path.join(outdir, "transcript.txt"), "w").write(t)
    finally:
        shutil.rmtree(spc, ignore_errors=True); shutil.copytree(os.path.join(keep, "spc"), spc, symlinks=True)
        shutil.rmtree(keep, ignore_errors=True); shutil.rmtree(tmp, ignore_errors=True)
    return report(compare(parse_transcript(t), mac_steps()))


def selftest():
    n = 0
    mac = mac_steps()
    assert len(mac) == 10 and all(len(v) == 3 for v in mac.values()), sorted(mac); n += 1
    assert mac[("spctl", "CatalystLab-maccatalyst-devid-notarised")][0][1] == (["accepted", "source=Notarized Developer ID"], 0); n += 1
    assert mac[("spctl", "CatalystLab-maccatalyst-adhoc")][0][1] == (["rejected"], 3); n += 1
    assert mac[("codesign", "CatalystLab-maccatalyst-adhoc")][0][1] == (["valid on disk", "satisfies its Designated Requirement"], 0); n += 1
    # a transcript equal to the Mac: every step EQ, and the known gaps then fail as closed
    good = "".join(f"=== {t} {a}\n" + "".join(f"$TMP/{a}/IOSLab.app: {x}\n" for x in mac[(t, a)][0][1][0]) + f"exit {mac[(t, a)][0][1][1]}\n" for a in APPS for t in TOOLS)
    rows = compare(parse_transcript(good), mac)
    assert [r[0] for r in rows if (r[1], r[2]) not in KNOWN_GAPS] == ["EQ"] * 8 and all(r[0] == "DIFF" for r in rows if (r[1], r[2]) in KNOWN_GAPS), rows; n += 1
    # the gap as Linux shows it today: GAP, and the run passes
    gap = re.sub(r"(=== spctl CatalystLab-maccatalyst-devid-notarised(?:-min26)?\n)[^=]*", lambda m: m.group(1) + "$TMP/x/IOSLab.app: rejected\nsource=Unnotarized Developer ID\nexit 3\n", good)
    rows = compare(parse_transcript(gap), mac); assert sorted(r[0] for r in rows) == ["EQ"] * 8 + ["GAP"] * 2, rows; n += 1
    # an ad hoc app accepted, a wrong exit code, a missing step: failures
    bad = good.replace("$TMP/CatalystLab-maccatalyst-adhoc/IOSLab.app: rejected\nexit 3", "$TMP/CatalystLab-maccatalyst-adhoc/IOSLab.app: accepted\nexit 0", 1)
    assert ("DIFF", "spctl", "CatalystLab-maccatalyst-adhoc") in [r[:3] for r in compare(parse_transcript(bad), mac)]; n += 1
    bad = good.replace("satisfies its Designated Requirement\nexit 0", "satisfies its Designated Requirement\nexit 1", 1)
    assert sum(r[0] == "DIFF" for r in compare(parse_transcript(bad), mac)) == 3; n += 1
    assert ("MISSING", "codesign", APPS[0]) in [r[:3] for r in compare({}, mac)]; n += 1
    # lshost's output cut into client blocks, with service and runtime lines dropped and a signal death read as 128+N
    log = ("lshost: spawned /usr/libexec/trustd pid 7\nobjc[7]: noise\nlshost: spawned /usr/sbin/spctl pid 9\n/var/tmp/x/A/IOSLab.app: rejected\ndxrun: noise\n"
           "lshost: pid 9 exited status 0x300\nlshost: spawned /usr/bin/codesign pid 11\n/var/tmp/x/A/IOSLab.app: valid on disk\nlshost: pid 11 exited status 0x6\n")
    t = transcript_from_log(log, [("spctl", "A"), ("codesign", "A")], "/var/tmp/x")
    assert t == "=== spctl A\n$TMP/A/IOSLab.app: rejected\nexit 3\n=== codesign A\n$TMP/A/IOSLab.app: valid on disk\nexit 134\n", t; n += 1
    print(f"self-test gatekeeper live decision: {n} cases pass")
    return 0


def main():
    a = sys.argv[1:]
    if a[:1] == ["selftest"]: return selftest()
    if a[:1] == ["compare"] and len(a) == 2: return report(compare(parse_transcript(open(a[1]).read()), mac_steps()))
    if a[:1] == ["run"] and len(a) == 3: return run(os.path.abspath(a[1]), os.path.abspath(a[2]))
    sys.exit(__doc__)


if __name__ == "__main__": sys.exit(main())
