#!/usr/bin/env python3
"""12.INIX-697: gatekeeper.yml on Linux after 12.INIX-693, with the stapled ticket registered, the disk image type known to LaunchServices and
trustdFileHelper running. Apple's lsd, trustd, trustdFileHelper, securityd and syspolicyd run under dxrun as services of lshost; the clients
are the 16 steps of live693.py plus the two unquarantined spctl steps of live677.py on the notarised apps.

  python3 -I scripts/gatekeeper/live697.py run ROOT OUT      # needs DXRUN, MACHBROKER and LSHOST; writes OUT/transcript.txt and OUT/lshost.log
  python3 -I scripts/gatekeeper/live697.py compare TRANSCRIPT # compare a transcript with the Mac's recorded behaviour
  python3 -I scripts/gatekeeper/live697.py selftest           # offline checks of the rules

The rules are live693.py's: a step is EQ when Linux gives the Mac's recorded answer; a step in KNOWN is REFUSED, and the transcript must show
the recorded refusal (the head and tail lines of KNOWN_TEXT and the exit code); a known step that starts to agree, or any other difference,
fails. ROOT is the 693 root plus /System/Library/CoreServices/DiskImageMounter.app (sysvol.py, system volume); run() makes
/private/var/db/mds/messages, which securityd needs for a client's session."""
import os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import oracle as O
import static_inputs as S
import live677 as L677
import live693 as L

SERVICES = [["/usr/libexec/lsd"], ["/usr/libexec/trustd"], ["/usr/libexec/trustdFileHelper"], ["/usr/sbin/securityd", "-i"], ["/usr/libexec/syspolicyd"]]
NAMES = "com.apple.trustd$,com.apple.SecurityServer$,com.apple.security.,com.apple.lsd.,com.apple.trustdFileHelper$"
DIM = "/System/Library/CoreServices/DiskImageMounter.app"  # declares com.apple.disk-image-udif (.dmg); lsd registers it
LSREGISTER = "/System/Library/Frameworks/CoreServices.framework/Versions/A/Frameworks/LaunchServices.framework/Versions/A/Support/lsregister"
SIGNER, R297 = L.SIGNER, L.R297  # live693's -vv answers carry the origin line since 12.INIX-707
SETUP = [("setup lsregister", [LSREGISTER, "-f", DIM])]  # not compared: lsd already registers the bundle at start-up; this shows lsregister agrees


def steps(t):
    """live693's steps (with the Mac's -vv answers), then live677's unquarantined spctl steps of the two notarised apps (526 logs)."""
    out = list(L.steps(t))
    mac = L677.mac_steps()
    for app in L.APPS[3:]:
        runs = {v for _, v in [(log, (tuple(v[0]), v[1])) for log, v in mac[("spctl", app)]]}
        if len(runs) != 1: raise SystemExit(f"live697: the INIX-526 logs disagree on spctl {app}: {runs}")
        lines, code = next(iter(runs))
        out.append((f"spctl {app}", ["/usr/sbin/spctl", "--assess", "--verbose=4", "--type", "execute", f"{t}/{app}/IOSLab.app"], list(lines), code, L.R526))
    return out


# stapler validate asks Apple's CloudKit ticket service (api.apple-cloudkit.com, container com.apple.gk.ticket-delivery) for the ticket of the
# cdhash, after reading the stapled one. This row makes no network call to Apple's notarisation service; under dxrun there is no network route
# either (no mDNSResponder: the com.apple.dnssd.service look-up is unknown), so the look-up fails and stapler exits 68.
CLOUDKIT = "stapler validate looks the ticket up online (api.apple-cloudkit.com, com.apple.gk.ticket-delivery); no network call to Apple's notarisation service is allowed here"
KNOWN = {
    "stapler CatalystLab-maccatalyst-devid-notarised": ("REFUSED", CLOUDKIT),
    "stapler CatalystLab-maccatalyst-devid-notarised-min26": ("REFUSED", CLOUDKIT),
    "stapler dmg": ("REFUSED", CLOUDKIT + "; the dmg is now classed as a disk image (com.apple.disk-image-udif), no longer a Document"),
    "hdiutil-attach dmg": L.KNOWN["hdiutil-attach dmg"],
}
STAPLER_TAIL = ["CloudKit's response is inconsistent with expections: (null)", "The validate action failed! Error 68."]
# (first lines, last lines, exit code) Linux must show for a refusal; the lines between carry a request UUID and a resolver time
KNOWN_TEXT = {
    "stapler CatalystLab-maccatalyst-devid-notarised": (["Processing: IOSLab.app"], STAPLER_TAIL, 68),
    "stapler CatalystLab-maccatalyst-devid-notarised-min26": (["Processing: IOSLab.app"], STAPLER_TAIL, 68),
    "stapler dmg": (["Processing: CatalystLab-notarised.dmg"], STAPLER_TAIL, 68),
    "hdiutil-attach dmg": (["hdiutil: attach failed - Device not configured"], [], 1),
}


def shows(got, code, kt):
    head, tail, kc = kt
    return code == kc and got[:len(head)] == head and (not tail or got[-len(tail):] == tail) and len(got) >= len(head) + len(tail)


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
    print(f"gatekeeper 697: {n['EQ']} EQ, {n['GAP']} known gaps, {n['REFUSED']} refused, {n['DIFF']} DIFF, {n['MISSING']} missing, over {len(rows)} steps")
    return 0 if not n["DIFF"] and not n["MISSING"] else 1


def transcript_from_log(log, names, tmp):
    """live693's cutter with this row's service count."""
    keep = L.SERVICES
    try:
        L.SERVICES = SERVICES; return L.transcript_from_log(log, names, tmp)
    finally:
        L.SERVICES = keep


def run(root, outdir):
    for v in ("DXRUN", "MACHBROKER", "LSHOST"):
        if not os.environ.get(v): sys.exit(f"live697: set {v}")
    if not os.path.isfile(os.path.join(root, DIM.lstrip("/"), "Contents/Info.plist")): sys.exit(f"live697: the root has no {DIM} (sysvol.py tree)")
    os.makedirs(outdir, exist_ok=True)
    spc = os.path.join(root, "var/db/SystemPolicyConfiguration"); keep = tempfile.mkdtemp(prefix="inix697-spc-", dir="/var/tmp")
    t = tempfile.mkdtemp(prefix="inix697-", dir="/var/tmp")
    try:
        shutil.copytree(spc, os.path.join(keep, "spc"), symlinks=True)
        L.prepare_root(root)  # with var/db/mds/messages, securityd's per-session MDS message files (a Mac has the directory)
        for app in L.APPS: S.extract_zip(os.path.join(O.ARTEFACTS, app + ".zip"), os.path.join(t, app))
        S.extract_zip(os.path.join(O.ARTEFACTS, L.APPS[0] + ".zip"), os.path.join(t, "q"))
        S.extract_zip(os.path.join(O.ARTEFACTS, L.APPS[3] + ".zip"), os.path.join(t, "qn"))
        os.makedirs(os.path.join(t, "dmg")); shutil.copy(L.DMG, os.path.join(t, "dmg"))
        import dmg_read
        dmg_read.extract_apps(L.DMG, os.path.join(t, "dmgapp"))
        argv = [os.environ["LSHOST"]]
        for i, s in enumerate(SERVICES): argv += (["--"] if i else []) + s
        st = steps(t); clients = SETUP + [(s, cmd) for s, cmd, *_ in st]
        for _, cmd in clients: argv += ["--"] + cmd
        env = dict(os.environ, DXROOT=root, DXRUN_LAUNCHD=os.environ["LSHOST"], DXRUN_ROOT_PROGS="/usr/sbin/securityd", LSHOST_QUIET="1",
                   LSHOST_SERVICES=str(len(SERVICES)), LSHOST_AFTER="5", LSHOST_DELAY="90", LSHOST_NAMES=NAMES,
                   LSHOST_ALIAS="com.apple.trustd.agent=com.apple.trustd")
        env.pop("DXRUN_TRACE", None)
        p = subprocess.run(["timeout", "3000", "sh", os.path.join(REPO, "scripts/darwinuser/broker.sh"), "sh", os.path.join(REPO, "scripts/darwinuser/run.sh"), "2940"] + argv,
                           env=env, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        log = p.stdout.decode("utf-8", "replace")
        open(os.path.join(outdir, "lshost.log"), "w").write("\n".join(l.replace(t, "$TMP") for l in log.splitlines() if not l.startswith("objc[")) + "\n")
        tr = transcript_from_log(log, [s for s, _ in clients], t); open(os.path.join(outdir, "transcript.txt"), "w").write(tr)
    finally:
        shutil.rmtree(spc, ignore_errors=True); shutil.copytree(os.path.join(keep, "spc"), spc, symlinks=True)
        shutil.rmtree(keep, ignore_errors=True); shutil.rmtree(t, ignore_errors=True)
    return report(compare(L.parse_transcript(tr)))


def selftest():
    n = 0
    st = steps("$TMP"); names = [s for s, *_ in st]
    assert len(st) == 18 and names[-2:] == [f"spctl {a}" for a in L.APPS[3:]], names; n += 1
    want = dict((s, (w, e)) for s, _, w, e, _ in st)
    assert want["spctl-quarantined devid-notarised"] == (["accepted", "source=Notarized Developer ID", SIGNER], 0); n += 1
    assert want[f"spctl {L.APPS[3]}"] == (["accepted", "source=Notarized Developer ID"], 0); n += 1
    # the Mac's answers everywhere: every step EQ, every known step fails as closed
    good = "".join(f"=== {s}\n" + "".join(x + "\n" for x in w) + f"exit {0 if e is None else e}\n" for s, _, w, e, _ in st)
    rows = compare(L.parse_transcript(good))
    assert all(r[0] == "EQ" for r in rows if r[1] not in KNOWN) and all(r[0] == "DIFF" for r in rows if r[1] in KNOWN), rows; n += 1
    # Linux as it is: the refusals show their head and tail; the lines between may vary
    today = good
    for s, (head, tail, kc) in KNOWN_TEXT.items():
        mid = ["error is Error Domain=NSURLErrorDomain Code=-1003 ... LocalDataTask <0-1>", "), NSLocalizedDescription=..."] if tail else []
        today = re.sub(rf"(=== {re.escape(s)}\n)[^=]*", lambda m: m.group(1) + "".join(x + "\n" for x in head + mid + tail) + f"exit {kc}\n", today)
    rows = compare(L.parse_transcript(today))
    assert not [r for r in rows if r[0] in ("DIFF", "MISSING")] and sum(r[0] == "REFUSED" for r in rows) == 4 and sum(r[0] == "EQ" for r in rows) == 14, rows; n += 1
    # failures: the notarised app rejected again, stapler back to "Document files", a changed attach refusal, a missing step
    bad = today.replace(f"=== spctl {L.APPS[3]}\naccepted\nsource=Notarized Developer ID\nexit 0", f"=== spctl {L.APPS[3]}\nrejected\nsource=Unnotarized Developer ID\nexit 3")
    assert ("DIFF", f"spctl {L.APPS[3]}") in [r[:2] for r in compare(L.parse_transcript(bad))]; n += 1
    bad = re.sub(r"(=== stapler dmg\n)[^=]*", lambda m: m.group(1) + "Processing: CatalystLab-notarised.dmg\nStapler is incapable of working with Document files.\nexit 66\n", today)
    assert ("DIFF", "stapler dmg") in [r[:2] for r in compare(L.parse_transcript(bad))]; n += 1
    bad = today.replace("hdiutil: attach failed - Device not configured", "hdiutil: attach failed - no mountable file systems")
    assert ("DIFF", "hdiutil-attach dmg") in [r[:2] for r in compare(L.parse_transcript(bad))]; n += 1
    assert ("MISSING", f"stapler {L.APPS[0]}") in [r[:2] for r in compare({})]; n += 1
    # the cutter skips five services and keeps the setup client as its own block
    log = "".join(f"lshost: spawned {s[0]} pid {10 + i}\n" for i, s in enumerate(SERVICES)) + \
          f"lshost: spawned {LSREGISTER} pid 50\nlshost: pid 50 exited status 0x0\nlshost: spawned {L.STAPLER} pid 51\nProcessing: /var/tmp/w/x/IOSLab.app\nlshost: pid 51 exited status 0x4400\n"
    tr = transcript_from_log(log, ["setup lsregister", names[0]], "/var/tmp/w")
    assert tr == f"=== setup lsregister\nexit 0\n=== {names[0]}\nProcessing: $TMP/x/IOSLab.app\nexit 68\n", tr; n += 1
    print(f"self-test gatekeeper 697: {n} cases pass")
    return 0


def main():
    a = sys.argv[1:]
    if a[:1] == ["selftest"]: return selftest()
    if a[:1] == ["compare"] and len(a) == 2: return report(compare(L.parse_transcript(open(a[1]).read())))
    if a[:1] == ["run"] and len(a) == 3: return run(os.path.abspath(a[1]), os.path.abspath(a[2]))
    sys.exit(__doc__)


if __name__ == "__main__": sys.exit(main())
