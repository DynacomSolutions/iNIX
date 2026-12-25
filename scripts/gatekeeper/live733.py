#!/usr/bin/env python3
"""10.INIX-733: `spctl --assess` of the notarised IOSLab on the mounted dmg, in 726's job set, offline and online, against the Mac.

The app inside docs/research/artifacts/inix-591/CatalystLab-notarised.dmg carries no stapled ticket. Its two cdhashes (APP_HASHES) are only
in the dmg's stapled ticket, beside the dmg's own (DMG_HASH). syspolicyd therefore calls the app notarised only when it holds a ticket for
those hashes: from its online look-up (api.apple-cloudkit.com, 12.INIX-698), or from the dmg's stapled ticket, which an assessment of the
dmg registers. The Mac oracle (oracle733.sh, xctest-oracle.yml) shows both, and shows that `hdiutil attach` registers nothing:

  offline (CloudKit's name and Apple's 17.0.0.0/8 blocked)  the app rejected, Unnotarized Developer ID, before and after attach;
                                                            `spctl --assess --type open` on the dmg accepted, then the app accepted
  online                                                    the app accepted; the look-up registers the two app hashes only

726's job set (lsd, trustd, securityd, syspolicyd under lshost) had no network path, so its `rejected` was the Mac's offline answer, not a
fault. This lane runs that job set twice, with a fresh SystemPolicyConfiguration each time: offline, and online with 698's network path
(DXRUN_NET=1 and dnssdhost as a fifth service). The clients are oracle733.sh's spctl steps; the volume comes from attach726.py and the copy
from dmg_read.py, as on the Mac. After each run the lane reads syspolicyd's Tickets database (`tickets at end`).

  python3 -I scripts/gatekeeper/live733.py run ROOT OUT            # needs DXRUN, MACHBROKER, LSHOST, DNSSDHOST; writes OUT/transcript.txt
  python3 -I scripts/gatekeeper/live733.py compare LANE MACOFF MACON # the rules below
  python3 -I scripts/gatekeeper/live733.py selftest

ROOT is 726's root (731's without logd is enough). The online run needs DNS through the host's resolver and HTTPS to api.apple-cloudkit.com.

Rules, per mode, LANE's "MODE: step" block against the same step of that mode's Mac record:
  spctl steps     the verdict line, the source line, the origin line and the exit code equal (paths masked as $W)
  tickets at end  the same subset of APP_HASHES + DMG_HASH present (the Mac VM starts with other tickets, so counts are not compared)
  726             "online: spctl execute app on dmg" must also equal oracle726.sh's "notarised spctl execute app on dmg" (run 42808374106)
"""
import os, re, shutil, sqlite3, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(os.path.dirname(HERE), "hfsdmg"))

DMG = os.path.join(REPO, "docs/research/artifacts/inix-591/CatalystLab-notarised.dmg")
ART = os.path.join(REPO, "docs/research/artifacts/inix-733")
MAC726 = os.path.join(REPO, "docs/research/artifacts/inix-726/mac-oracle.txt")
MACS = {"offline": os.path.join(ART, "mac-offline.txt"), "online": os.path.join(ART, "mac-online.txt")}
APP_HASHES = ["0243a616c34d522ba4917664f5612a46967ec62f", "8e89191ee9dc323e62bc527795825b2cfc6554cc"]
DMG_HASH = "2c045cf8fda9ebdeb96addf2d1d21a5147907615"
MODES = ("offline", "online")
SPCTL = ["/usr/sbin/spctl", "--assess", "--type", "execute", "-vv"]
OPEN = ["/usr/sbin/spctl", "--assess", "--type", "open", "--context", "context:primary-signature", "-vv"]
# (step, argv with {copy} {mnt} {dmg}); the order is oracle733.sh's, without hdiutil (attach726.py attaches before the services start;
# on the Mac the attach registers nothing, "tickets after attach")
STEPS = [("spctl execute copy, before attach", SPCTL + ["{copy}"]),
         ("spctl execute app on dmg", SPCTL + ["{mnt}"]),
         ("spctl open dmg", OPEN + ["{dmg}"]),
         ("spctl execute copy, after open dmg", SPCTL + ["{copy}"])]
SERVICES = [["/usr/libexec/lsd"], ["/usr/libexec/trustd"], ["/usr/sbin/securityd", "-i"], ["/usr/libexec/syspolicyd"]]
NAMES = "com.apple.trustd$,com.apple.SecurityServer$,com.apple.security.,com.apple.lsd."
DNSSD = "com.apple.dnssd.service"


def blocks(text):
    """{step: (lines, exit)} of a transcript in oracle726.sh's "== step ==" format."""
    return {m.group(1): (m.group(2).rstrip("\n").split("\n") if m.group(2).strip() else [], int(m.group(3)))
            for m in re.finditer(r"^== (.+?) ==\n(.*?)^exit: (\d+)$", text, re.M | re.S)}


def answer(lines):
    """spctl's verdict, source and origin lines, the path cut to its last component."""
    return [re.sub(r"^\S*/(IOSLab\.app|n\.dmg|CatalystLab-notarised\.dmg): ", lambda m: ("dmg" if m.group(1) != "IOSLab.app" else m.group(1)) + ": ", l)
            for l in lines if re.match(r"^\S+: (accepted|rejected)|^(source|origin)=", l)]


def ours(lines):
    return {h for h in APP_HASHES + [DMG_HASH] if h in [l.strip().lower() for l in lines]}


def rules(lane_t, mac_t, mac726_t=None):
    """[(verdict, step, why)]: EQ, DIFF, MISSING."""
    L = blocks(lane_t); out = []
    for mode in MODES:
        M = blocks(mac_t[mode])
        for step, _ in STEPS + [("tickets at end", None)]:
            k = f"{mode}: {step}"
            if k not in L: out.append(("MISSING", k, "no block in the lane")); continue
            if step not in M: out.append(("MISSING", k, "no block in the Mac record")); continue
            (ll, lc), (ml, mc) = L[k], M[step]
            if step == "tickets at end":
                a, b = ours(ll), ours(ml)
                out.append(("EQ" if a == b else "DIFF", k, f"lane {sorted(x[:8] for x in a)}, mac {sorted(x[:8] for x in b)}")); continue
            a, b = answer(ll), answer(ml)
            same = a == b and lc == mc and a
            out.append(("EQ" if same else "DIFF", k, f"{a[:2]} exit {lc}" if same else f"lane {a} exit {lc}, mac {b} exit {mc}"))
    if mac726_t is not None:
        k = "online: spctl execute app on dmg"; M = blocks(mac726_t).get("notarised spctl execute app on dmg")
        if k in L and M:
            a, b = answer(L[k][0]), answer(M[0])
            out.append(("EQ" if a == b and L[k][1] == M[1] else "DIFF", "726: notarised spctl execute app on dmg", f"lane {a} exit {L[k][1]}, mac726 {b} exit {M[1]}"))
        else: out.append(("MISSING", "726: notarised spctl execute app on dmg", "no block"))
    return out


def report(rs):
    for v, s, why in rs: print(f"{v:8} {s:52} {why[:200]}")
    n = {v: sum(r[0] == v for r in rs) for v in ("EQ", "DIFF", "MISSING")}
    print(f"live733: {n['EQ']} EQ of {len(rs)}, {n['DIFF']} DIFF, {n['MISSING']} missing")
    return 0 if n["EQ"] == len(rs) else 1


def client_blocks(log, nserv):
    """lshost's output cut into [(lines, exit)] per client in spawn order; service, lshost, dxrun and dnssdhost lines dropped."""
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
        if cur is None or l.startswith(("lshost:", "dxrun:", "objc[", "qemu", "dnssdhost:")): continue
        body[cur].append(l)
    return [(body[p], codes.get(p, 255)) for p in order]


def ticket_hashes(spc):
    """The hashes in syspolicyd's Tickets database (read from a copy: the WAL is applied, the original is left alone)."""
    d = tempfile.mkdtemp(prefix="inix733-tk-", dir="/var/tmp")
    try:
        for f in ("Tickets", "Tickets-wal"):
            if os.path.exists(os.path.join(spc, f)): shutil.copy(os.path.join(spc, f), d)
        if not os.path.exists(os.path.join(d, "Tickets")): return []
        c = sqlite3.connect(os.path.join(d, "Tickets"))
        try: return sorted(r[0] for r in c.execute("select lower(hex(hash)) from hashes"))
        finally: c.close()
    finally: shutil.rmtree(d, ignore_errors=True)


def mode_block(mode, cb, hashes, tmp):
    out = []
    for (step, _), (lines, code) in zip(STEPS, cb):
        out.append(f"\n== {mode}: {step} ==\n" + "".join(l.replace(tmp, "$W") + "\n" for l in lines) + f"exit: {code}\n")
    for step, _ in STEPS[len(cb):]: out.append(f"\n== {mode}: {step} ==\nno client block\nexit: 255\n")
    out.append(f"\n== {mode}: tickets at end ==\n{len(hashes)}\n" + "".join(h + "\n" for h in hashes if h in APP_HASHES + [DMG_HASH]) + "exit: 0\n")
    return "".join(out)


def run_mode(root, mode, t):
    import live693 as L693
    spc = os.path.join(root, "var/db/SystemPolicyConfiguration"); keep = os.path.join(t, "spc.keep")
    if not os.path.isdir(keep): shutil.copytree(spc, keep, symlinks=True)
    shutil.rmtree(spc, ignore_errors=True); shutil.copytree(keep, spc, symlinks=True)  # each mode starts from the root's own tickets
    for h in ticket_hashes(spc):
        if h in APP_HASHES + [DMG_HASH]: sys.exit(f"live733: the root's Tickets already hold {h}: use a root without this row's tickets")
    L693.prepare_root(root)
    svc = SERVICES + ([[os.environ["DNSSDHOST"]]] if mode == "online" else [])
    argv = [os.environ["LSHOST"]]
    for i, s in enumerate(svc): argv += (["--"] if i else []) + s
    v = {"copy": os.path.join(t, "copy/IOSLab.app"), "mnt": os.path.join(t, "mnt/IOSLab.app"), "dmg": os.path.join(t, "dmg/n.dmg")}
    for _, cmd in STEPS: argv += ["--"] + [c.format(**v) for c in cmd]
    env = dict(os.environ, DXROOT=root, DXRUN_LAUNCHD=os.environ["LSHOST"], DXRUN_ROOT_PROGS="/usr/sbin/securityd", DXRUN_TASKTOKENS="1",
               LSHOST_QUIET="1", LSHOST_SERVICES=str(len(svc)), LSHOST_AFTER=str(len(svc)), LSHOST_DELAY="60",
               LSHOST_NAMES=NAMES + (f",{DNSSD}$" if mode == "online" else ""), LSHOST_ALIAS="com.apple.trustd.agent=com.apple.trustd")
    env.pop("DXRUN_TRACE", None); env.pop("DXRUN_NET", None)
    if mode == "online": env["DXRUN_NET"] = "1"
    p = subprocess.run(["timeout", "1500", "sh", os.path.join(REPO, "scripts/darwinuser/broker.sh"), "sh", os.path.join(REPO, "scripts/darwinuser/run.sh"), "1440"] + argv,
                       env=env, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log = p.stdout.decode("utf-8", "replace")
    return log, client_blocks(log, len(svc)), ticket_hashes(spc)


def run(root, outdir):
    import attach726 as A, dmg_read
    for v in ("DXRUN", "MACHBROKER", "LSHOST", "DNSSDHOST"):
        if not os.environ.get(v): sys.exit(f"live733: set {v}")
    os.makedirs(outdir, exist_ok=True)
    spc = os.path.join(root, "var/db/SystemPolicyConfiguration")
    t = tempfile.mkdtemp(prefix="inix733-", dir="/var/tmp"); mnt = os.path.join(t, "mnt"); tr = ""; logs = []
    try:
        os.makedirs(os.path.join(t, "dmg")); shutil.copy(DMG, os.path.join(t, "dmg/n.dmg"))
        os.setxattr(os.path.join(t, "dmg/n.dmg"), A.QTN, b"0083;6a000000;Safari;")  # quarantined, as oracle733.sh does
        dmg_read.extract_apps(DMG, os.path.join(t, "copy"))  # the copy: read out of the image, nothing registered
        A.attach(os.path.join(t, "dmg/n.dmg"), mnt)
        for mode in MODES:
            log, cb, hashes = run_mode(root, mode, t)
            logs.append(f"===== {mode}\n" + "\n".join(l.replace(t, "$W") for l in log.splitlines() if not l.startswith("objc[")))
            tr += mode_block(mode, cb, hashes, t)
        open(os.path.join(outdir, "lshost.log"), "w").write("\n".join(logs) + "\n")
        open(os.path.join(outdir, "transcript.txt"), "w").write(tr.lstrip("\n"))
    finally:
        try: A.detach(mnt)
        except Exception: pass
        keep = os.path.join(t, "spc.keep")
        if os.path.isdir(keep): shutil.rmtree(spc, ignore_errors=True); shutil.copytree(keep, spc, symlinks=True)
        for q in A.walk(t):
            if not os.path.islink(q): os.chmod(q, 0o700)
        shutil.rmtree(t, ignore_errors=True)
    return report(rules(tr, {m: open(MACS[m]).read() for m in MODES}, open(MAC726).read()))


def selftest():
    n = 0; lane_t = open(os.path.join(ART, "transcript.txt")).read()
    mac = {m: open(MACS[m]).read() for m in MODES}; m726 = open(MAC726).read()
    rs = rules(lane_t, mac, m726)
    assert all(r[0] == "EQ" for r in rs) and len(rs) == 2 * (len(STEPS) + 1) + 1, rs; n += 1
    # the Mac records say what this row claims: offline rejected until the dmg is assessed, attach registers nothing; online accepted
    MO, MN = blocks(mac["offline"]), blocks(mac["online"])
    assert "mode=offline" in MO["host"][0] and "mode=online" in MN["host"][0]; n += 1
    assert answer(MO["spctl execute app on dmg"][0])[:2] == ["IOSLab.app: rejected", "source=Unnotarized Developer ID"] and MO["spctl execute app on dmg"][1] == 3; n += 1
    assert ours(MO["tickets after attach"][0]) == set() and ours(MO["tickets at end"][0]) == set(APP_HASHES + [DMG_HASH]); n += 1
    assert answer(MO["spctl execute copy, after open dmg"][0])[:2] == ["IOSLab.app: accepted", "source=Notarized Developer ID"]; n += 1
    assert ours(MN["tickets after attach"][0]) == set(APP_HASHES) and answer(MN["spctl execute app on dmg"][0])[0] == "IOSLab.app: accepted"; n += 1
    assert any(l.startswith("curl 17.248.224.13: 000") for l in MO["block cloudkit"][0]); n += 1  # Apple's address unreachable offline
    # the committed app hashes are the app's: the dmg's stapled ticket carries them, and the zip apps' ticket does not
    b = open(DMG, "rb").read(); s8 = b.find(b"s8ch")
    assert s8 > 0 and all(b.find(bytes.fromhex(h)) > s8 for h in APP_HASHES); n += 1
    # each changed answer fails
    def swap(text, step, old, new):
        k = f"== {step} ==\n"; i = text.index(k); j = text.index("exit:", i)
        return text[:i] + text[i:j].replace(old, new) + text[j:]
    bad = swap(lane_t, "offline: spctl execute app on dmg", "rejected", "accepted")
    assert ("DIFF", "offline: spctl execute app on dmg") in [r[:2] for r in rules(bad, mac, m726)]; n += 1
    bad = swap(lane_t, "online: spctl execute app on dmg", "source=Notarized Developer ID", "source=Unnotarized Developer ID")
    r = [x[:2] for x in rules(bad, mac, m726)]
    assert ("DIFF", "online: spctl execute app on dmg") in r and ("DIFF", "726: notarised spctl execute app on dmg") in r; n += 1
    bad = swap(lane_t, "online: tickets at end", DMG_HASH + "\n", "")
    if bad == lane_t: bad = swap(lane_t, "online: tickets at end", APP_HASHES[0] + "\n", "")
    assert ("DIFF", "online: tickets at end") in [r[:2] for r in rules(bad, mac, m726)]; n += 1
    bad = lane_t.replace("== offline: spctl open dmg ==", "== gone ==")
    assert ("MISSING", "offline: spctl open dmg") in [r[:2] for r in rules(bad, mac, m726)]; n += 1
    # the cutter: services skipped, dnssdhost lines dropped, exit codes from the wait status
    log = "".join(f"lshost: spawned {s[0]} pid {10 + i}\n" for i, s in enumerate(SERVICES + [["/x/dnssdhost"]])) + \
          "lshost: spawned /usr/sbin/spctl pid 50\ndnssdhost: getaddrinfo id 2 api.apple-cloudkit.com\n/var/tmp/w/mnt/IOSLab.app: accepted\n" \
          "objc[3]: x\nlshost: pid 50 exited status 0x300\nlshost: spawned /usr/sbin/spctl pid 51\nlshost: pid 51 exited status 0x8b\n"
    assert client_blocks(log, 5) == [(["/var/tmp/w/mnt/IOSLab.app: accepted"], 3), ([], 139)]; n += 1
    assert answer(["/private/var/x/n.dmg: accepted"]) == ["dmg: accepted"] and answer(["$W/mnt/IOSLab.app: rejected", "noise"]) == ["IOSLab.app: rejected"]; n += 1
    # the steps are oracle733.sh's
    sh = open(os.path.join(HERE, "oracle733.sh")).read()
    assert all(f'step "{s}"' in sh for s, _ in STEPS) and 'step "tickets at end"' in sh; n += 1
    print(f"live733 selftest: {n} checks OK")
    return 0


def main(a):
    if a[:1] == ["selftest"]: return selftest()
    if a[:1] == ["run"] and len(a) == 3: return run(os.path.abspath(a[1]), os.path.abspath(a[2]))
    if a[:1] == ["compare"] and len(a) == 4:
        return report(rules(open(a[1]).read(), {"offline": open(a[2]).read(), "online": open(a[3]).read()}, open(MAC726).read()))
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
