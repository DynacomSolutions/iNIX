#!/usr/bin/env python3
"""10.INIX-929: `spctl --assess` of the installed ad hoc Tauri probe under dxrun, compared with a Mac oracle run.

The probe is the one of lane tauri2run (examples/tauri-apple-probe, ad hoc signed). It is installed three ways, as in 10.INIX-924:
from app.tar.gz, from app.tar.gz with a quarantine flag (a browser download), and from a dmg that is attached (attach726.py). Apple's lsd,
trustd, securityd and syspolicyd run under lshost as services (the job set of live733.py, offline), and spctl is the client of each step.
The reference was recorded by mac_oracle_spctl.sh on macOS 26.5 (Actions run 46055227473).

  python3 -I scripts/tauri-apple/spctl929.py selftest                         # offline: the rules, the cutter, the private root, the record reader
  python3 -I scripts/tauri-apple/spctl929.py run --bundle DIR --hfs-tools DIR --work DIR --out OUT [--addon DIR]
                                                                              # needs DXRUN, DXROOT, INIX_MACHBROKER, INIX_LSHOST_MACOS; writes OUT/transcript.txt
  python3 -I scripts/tauri-apple/spctl929.py changed < FILES                  # spctl=true or false: does a list of changed files touch an input of this step
  python3 -I scripts/tauri-apple/spctl929.py compare LANE MAC                 # the rules below
  python3 -I scripts/tauri-apple/spctl929.py extract LOG OUT                  # the Mac record from a runner log

DIR of --bundle is the folder that holds TauriAppleProbe.app (cargo-tauri's bundle/macos). The shared DXROOT is only read, and it has no syspolicyd
and no spctl: they come from the add-on (--addon, the registry artefact of scripts/ci/dxroot-spctl-inputs.sh, built from root/spctl929*.txt), so
the key of the shared root and every other lane stay as they are. The run makes a private root of symlinks to the shared trees and to the add-on's
files, with copies of var/db/SystemPolicyConfiguration (syspolicyd writes its databases), var/protected and var/folders (as sys814_linux.sh).

Rule, per step (both transcripts in the "== step ==" format of oracle733.sh): every line of spctl's output and the exit code are equal, and the
answer holds a verdict line (an empty or missing answer is never equal, also not to another empty one). Only the work folder is masked: both sides
write it as $W (the Mac's /private/var/... form too). No other path is cut, so a different path or name in a line is a difference. Steps: the app from
app.tar.gz, the same quarantined, the app on the attached dmg, `--type open` on the dmg.

A missing record, missing service inputs or incomplete transcript fails the gate.
"""
import os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
GK = os.path.join(REPO, "scripts", "gatekeeper")
MAC_RECORD = os.path.join(REPO, "examples", "tauri-apple-probe", "mac-spctl.txt")
APP = "TauriAppleProbe.app"
MARK = ("=====INIX-929-RESULTS-BEGIN=====", "=====INIX-929-RESULTS-END=====")
QTN_VALUE = b"0083;6a000000;Safari;"  # a browser download's flag, as oracle733.sh and live733.py set it
SPCTL = ["/usr/sbin/spctl", "--assess", "--type", "execute", "-vv"]
OPEN = ["/usr/sbin/spctl", "--assess", "--type", "open", "--context", "context:primary-signature", "-vv"]
VERDICT = re.compile(r"^(.+?): (accepted|rejected)\b")
# (step, argv with {targz} {targzq} {mnt} {dmg}); the order and names are mac_oracle_spctl.sh's
STEPS = [("spctl execute app from app.tar.gz", SPCTL + ["{targz}"]),
         ("spctl execute app from app.tar.gz, quarantined", SPCTL + ["{targzq}"]),
         ("spctl execute app on dmg", SPCTL + ["{mnt}"]),
         ("spctl open dmg", OPEN + ["{dmg}"])]
SERVICES = [["/usr/libexec/lsd"], ["/usr/libexec/trustd"], ["/usr/sbin/securityd", "-i"], ["/usr/libexec/syspolicyd"]]
NAMES = "com.apple.trustd$,com.apple.SecurityServer$,com.apple.security.,com.apple.lsd."
RUN_CEILING = 600  # seconds for the whole dxrun call (the services' start delay is 60 s); a longer run is cut and its steps have no client block
# the files whose change makes the step run in a pull request (a path or a folder with a trailing slash). Anything else leaves it out, at no cost.
INPUTS = ("scripts/tauri-apple/", "scripts/ci/oras-replica.sh", "scripts/ci/oras-replica-idle.py", "examples/tauri-apple-probe/", "scripts/gatekeeper/", "scripts/distribute/", "scripts/hfsdmg/",
          "scripts/ci/dxroot-spctl-inputs.sh", "scripts/ci/dxroot-inputs.sh", "scripts/ci/common.sh", "scripts/ci/rust-inputs.sh", "scripts/ci/tauri-inputs.sh",
          "scripts/ci/dxqemu-inputs.sh", ".github/actions/setup/",
          "scripts/darwinuser/root/", "scripts/darwinuser/dxrun/", "scripts/darwinuser/machbroker/", "scripts/darwinuser/dxtrap/", "scripts/darwinuser/qemu/",
          "scripts/darwinuser/run.sh", "scripts/darwinuser/broker.sh", "scripts/darwinuser/build.sh", "scripts/darwinuser/session.sh",
          "scripts/darwinuser/fetchroot.sh", "scripts/darwinuser/mkroot.py", "scripts/darwinuser/sysvol.py", "scripts/darwinuser/fixtures/lshost.c", "scripts/sdk/",
          ".github/workflows/consumer-setup.yml", "scripts/darwinuser/stallbound.py", "scripts/ci/pip-fsapfs.txt", "scripts/ci/build-unless-pushed.sh",
          "scripts/ci/oras-replica-install.sh")
WRITABLE = ("var/db/SystemPolicyConfiguration",)  # copied, not linked: syspolicyd writes its databases there
NEEDED = ("usr/libexec/syspolicyd", "usr/sbin/spctl", "usr/libexec/trustd", "usr/sbin/securityd", "usr/libexec/lsd")


def blocks(text):
    """Read each step independently. Ignore ambiguous or incomplete steps."""
    out = {}
    seen = set()
    parts = re.split(r"^== (.+?) ==$", text, flags=re.M)
    for step, body in zip(parts[1::2], parts[2::2]):
        if step in seen:
            out.pop(step, None)
            continue
        seen.add(step)
        lines = body.strip("\n").splitlines()
        exit_line = re.fullmatch(r"exit: (\d+)", lines[-1]) if lines else None
        if exit_line and not any(line.startswith("exit: ") for line in lines[:-1]):
            out[step] = (lines[:-1], int(exit_line[1]))
    return out

def answer(lines):
    """The non-empty lines of spctl's output, trailing blanks cut. The only path change is /private$W to $W (the Mac's realpath form of the work folder)."""
    return [l.rstrip().replace("/private$W", "$W") for l in lines if l.strip()]


def has_verdict(lines):
    return any(VERDICT.match(line) for line in lines)


def rules(lane_t, mac_t):
    """[(verdict, step, why)]: EQ, DIFF, MISSING."""
    L, M = blocks(lane_t), blocks(mac_t); out = []
    for step, _ in STEPS:
        if step not in L: out.append(("MISSING", step, "no block in the lane")); continue
        if step not in M: out.append(("MISSING", step, "no block in the Mac record")); continue
        (ll, lc), (ml, mc) = L[step], M[step]
        a, b = answer(ll), answer(ml)
        same = a == b and lc == mc and has_verdict(a)
        out.append(("EQ" if same else "DIFF", step, f"{a[:2]} exit {lc}" if same else f"lane {a} exit {lc}, mac {b} exit {mc}"))
    return out


def report(rs):
    for v, s, why in rs: print(f"{v:8} {s:52} {why[:220]}")
    n = {v: sum(r[0] == v for r in rs) for v in ("EQ", "DIFF", "MISSING")}
    print(f"spctl929: {n['EQ']} EQ of {len(rs)}, {n['DIFF']} DIFF, {n['MISSING']} missing")
    return 0 if n["EQ"] == len(rs) else 1


def fail(why):
    print(f"spctl929: FAIL, {why}. Nothing compared.", file=sys.stderr)
    return 1


def compare(lane, mac):
    try:
        with open(mac) as source:
            mac_text = source.read()
        with open(lane) as source:
            lane_text = source.read()
    except OSError as error:
        return fail(error.strerror + " for " + os.path.relpath(error.filename, REPO))
    return report(rules(lane_text, mac_text))


def spctl_inputs(names):
    """Return the changed files that the assessment and add-on jobs use."""
    return [
        name for name in (line.strip() for line in names)
        if any(name == path or name.startswith(path.rstrip("/") + "/") for path in INPUTS)
    ]


def changed(names):
    """spctl=true when one of the file NAMES (git diff --name-only lines) is an input of this step, else spctl=false."""
    hit = spctl_inputs(names)
    print(f"spctl929: {len(hit)} changed input file(s)" + ("".join(f"\n  {n}" for n in hit[:10])), file=sys.stderr)
    print("spctl=" + ("true" if hit else "false"))
    return 0


def extract(log, out):
    """Extract a complete Mac record and remove runner timestamps."""
    timestamp = re.compile(r"^(?:[^\t]+\t[^\t]+\t)?\d{4}-\d\d-\d\dT[\d:.]+Z ")
    with open(log, errors="replace") as source:
        lines = [timestamp.sub("", line) for line in source.read().splitlines()]
    if lines.count(MARK[0]) != 1 or lines.count(MARK[1]) != 1:
        return fail("expected one pair of Mac record markers")
    i = lines.index(MARK[0])
    j = lines.index(MARK[1])
    if i >= j:
        return fail("the Mac record markers are out of order")
    record = "\n".join(lines[i + 1:j]).strip("\n") + "\n"
    assessments = blocks(record)
    targets = {
        "targz": f"$W/targz/{APP}",
        "targzq": f"$W/targzq/{APP}",
        "mnt": f"$W/mnt/{APP}",
        "dmg": "$W/dmg/n.dmg",
    }
    for step, argv in STEPS:
        if step not in assessments:
            return fail(f"missing or incomplete Mac assessment for {step}")
        output, _ = assessments[step]
        verdicts = [match[1] for line in answer(output) if (match := VERDICT.match(line))]
        expected = argv[-1].format(**targets)
        if verdicts != [expected]:
            return fail(f"expected one verdict for {expected} in {step}")
    if sum(bool(VERDICT.match(line)) for line in answer(record.splitlines())) != len(STEPS):
        return fail("the Mac log contains a verdict outside its assessment")
    with open(out, "w") as target:
        target.write(record)
    print(f"spctl929: {j - i - 1} lines written to {out}")
    return 0


def client_blocks(log, nserv):
    """lshost's output cut into [(lines, exit)] per client, in spawn order (live733.client_blocks)."""
    sys.path.insert(0, GK)
    import live733
    return live733.client_blocks(log, nserv)


def private_root(src, dst):
    """A root of our own: symlinks to the trees of the shared root SRC, and a writable copy of var/protected and var/folders (the shared root is only read, and it is read-only)."""
    os.makedirs(dst)
    for n in os.listdir(src):
        if n != "var": os.symlink(os.path.join(src, n), os.path.join(dst, n))
    sv = os.path.realpath(os.path.join(src, "var")); dv = os.path.join(dst, "var"); os.makedirs(dv)
    if not os.path.isdir(sv): return dst
    for n in os.listdir(sv):
        s, d = os.path.join(sv, n), os.path.join(dv, n)
        if n == "db":  # prepare_root writes into var/db: a folder of our own, with links to what the shared root holds
            os.makedirs(d)
            for m in os.listdir(s): os.symlink(os.path.join(s, m), os.path.join(d, m))
        elif n in ("protected", "folders"): shutil.copytree(s, d, symlinks=True)
        else: os.symlink(s, d)
    make_writable(dv)
    return dst


def make_writable(top):
    for dp, dn, fn in os.walk(top):  # copies keep the shared root's read-only modes
        for q in dn + fn:
            p = os.path.join(dp, q)
            if not os.path.islink(p): os.chmod(p, os.stat(p).st_mode | 0o200)


def overlay(addon, dst, rel=""):
    """Add the files of ADDON to the private root DST. The shared root is never written: a folder that DST holds as a link to it becomes a real folder of links first,
    each file is linked, and the WRITABLE trees are copied. A file of the add-on replaces a link to the shared root's file of that name."""
    for n in sorted(os.listdir(os.path.join(addon, rel))):
        r = os.path.join(rel, n); s, d = os.path.join(addon, r), os.path.join(dst, r)
        if os.path.isdir(s) and not os.path.islink(s):
            if r in WRITABLE:
                if os.path.lexists(d): os.remove(d) if os.path.islink(d) else shutil.rmtree(d)
                shutil.copytree(s, d, symlinks=True); make_writable(d)
                continue
            if os.path.islink(d):
                t = os.path.realpath(d); os.remove(d); os.makedirs(d)
                for m in os.listdir(t): os.symlink(os.path.join(t, m), os.path.join(d, m))
            elif not os.path.lexists(d): os.makedirs(d)
            overlay(addon, dst, r)
        else:
            if os.path.lexists(d): os.remove(d)
            os.makedirs(os.path.dirname(d), exist_ok=True); os.symlink(s, d)


def root_has_tools(root):
    return [p for p in NEEDED if not os.path.exists(os.path.join(root, p))]


def tool(cmd, **kw):
    print("== " + " ".join(cmd), flush=True)
    return subprocess.run(cmd, **kw)


def run(a):
    need = {"DXRUN": os.environ.get("DXRUN"), "DXROOT": os.environ.get("DXROOT"), "INIX_MACHBROKER": os.environ.get("INIX_MACHBROKER"),
            "INIX_LSHOST_MACOS": os.environ.get("INIX_LSHOST_MACOS")}
    mac = a.mac or MAC_RECORD
    if not (a.addon and os.path.isdir(a.addon)):
        return fail("the Darwin root has no spctl add-on")
    app = os.path.join(os.path.abspath(a.bundle), APP); tgz = app + ".tar.gz"
    work = os.path.abspath(a.work); out = os.path.abspath(a.out)
    if not (os.path.isdir(app) and os.path.isfile(tgz)):
        return fail(f"{app} and {tgz} must exist")
    sys.path.insert(0, GK)
    import attach726 as A, live693 as L693
    shutil.rmtree(work, ignore_errors=True); os.makedirs(work); os.makedirs(out, exist_ok=True)
    mnt = os.path.join(work, "mnt"); attached = False
    try:
        try:
            for k, v in need.items():
                if not v: raise RuntimeError(f"set {k}")
            for tag in ("targz", "targzq"):
                os.makedirs(os.path.join(work, tag)); tool(["tar", "-xzf", tgz, "-C", os.path.join(work, tag)], check=True)
            os.setxattr(os.path.join(work, "targzq", APP), A.QTN, QTN_VALUE)
            dmg = os.path.join(work, "dmg", "n.dmg"); os.makedirs(os.path.dirname(dmg))
            if tool([sys.executable, "-I", os.path.join(REPO, "scripts", "distribute", "dist.py"), "dmg", "--app", app, "--out", dmg, "--hfs-tools", a.hfs_tools,
                     "--volname", "TauriAppleProbe", "--applications-link"]).returncode != 0: raise RuntimeError("the dmg was not written")
            os.setxattr(dmg, A.QTN, QTN_VALUE)
            A.attach(dmg, mnt); attached = True
            root = private_root(need["DXROOT"], os.path.join(work, "root")); overlay(os.path.abspath(a.addon), root)
        except Exception as e:
            return fail(f"set-up failed ({type(e).__name__}: {e})")
        miss = root_has_tools(root)
        if miss: return fail("the private root lacks " + ", ".join(miss))
        L693.prepare_root(root)
        v = {"targz": os.path.join(work, "targz", APP), "targzq": os.path.join(work, "targzq", APP), "mnt": os.path.join(mnt, APP), "dmg": dmg}
        ls = need["INIX_LSHOST_MACOS"]; argv = [ls]
        for i, s in enumerate(SERVICES): argv += (["--"] if i else []) + s
        for _, cmd in STEPS: argv += ["--"] + [c.format(**v) for c in cmd]
        env = dict(os.environ, DXROOT=root, MACHBROKER=need["INIX_MACHBROKER"], DXRUN_LAUNCHD=ls, DXRUN_ROOT_PROGS="/usr/sbin/securityd", DXRUN_TASKTOKENS="1",
                   LSHOST_QUIET="1", LSHOST_SERVICES=str(len(SERVICES)), LSHOST_AFTER=str(len(SERVICES)), LSHOST_DELAY="60", LSHOST_NAMES=NAMES,
                   LSHOST_ALIAS="com.apple.trustd.agent=com.apple.trustd")
        env.pop("DXRUN_TRACE", None); env.pop("DXRUN_NET", None)  # offline, as the Mac record
        run_sh = os.environ.get("INIX_DARWIN_RUN") or os.path.join(REPO, "scripts", "darwinuser", "run.sh")
        cmd = ["timeout", "-k", "5", str(RUN_CEILING), "sh", os.path.join(REPO, "scripts", "darwinuser", "broker.sh"), "sh", run_sh, str(RUN_CEILING - 20)] + argv
        r = subprocess.run(cmd, env=env, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        log = r.stdout.decode("utf-8", "replace")
        cb = client_blocks(log, len(SERVICES))
        tr = ""
        for (step, _), (lines, code) in zip(STEPS, cb):
            tr += f"\n== {step} ==\n" + "".join(l.replace(work, "$W") + "\n" for l in lines) + f"exit: {code}\n"
        for step, _ in STEPS[len(cb):]: tr += f"\n== {step} ==\nno client block\nexit: 255\n"
        open(os.path.join(out, "lshost.log"), "w").write("\n".join(l.replace(work, "$W") for l in log.splitlines() if not l.startswith("objc[")) + "\n")
        open(os.path.join(out, "transcript.txt"), "w").write(tr.lstrip("\n"))
        print(tr)
    finally:
        if attached:
            try: A.detach(mnt)
            except Exception: pass
        for q in A.walk(work):
            if not os.path.islink(q): os.chmod(q, 0o700)
        shutil.rmtree(work, ignore_errors=True)
    return compare(os.path.join(out, "transcript.txt"), mac)


def selftest():
    n = 0
    with open(MAC_RECORD) as source:
        mac = source.read()
    lane = mac[mac.index(f"== {STEPS[0][0]} =="):]
    rs = rules(lane, mac)
    assert [r[0] for r in rs] == ["EQ"] * 4, rs; n += 1
    def swap(text, step, old, new):
        k = f"== {step} ==\n"; i = text.index(k); j = text.index("exit:", i)
        return text[:i] + text[i:j].replace(old, new) + text[j:]
    for what, bad in [("verdict", swap(lane, STEPS[0][0], "rejected", "accepted")),
                      ("source line", swap(lane, STEPS[3][0], "no usable signature", "Unnotarized Developer ID")),
                      ("extra message line", swap(lane, STEPS[2][0], ": rejected", ": rejected\nsource=no usable signature")),
                      ("exit code", lane.replace("exit: 3", "exit: 0", 1))]:
        assert "DIFF" in [r[0] for r in rules(bad, mac)], what; n += 1
    assert ("MISSING", STEPS[3][0]) in [r[:2] for r in rules(lane.replace(f"== {STEPS[3][0]} ==", "== gone =="), mac)]; n += 1
    assert ("MISSING", STEPS[3][0]) in [r[:2] for r in rules(lane, mac.replace(f"== {STEPS[3][0]} ==", "== gone =="))]; n += 1
    incomplete = lane.replace("exit: 3\n", "", 1)
    assert [r[0] for r in rules(incomplete, mac)] == ["MISSING", "EQ", "EQ", "EQ"]; n += 1
    assert [r[0] for r in rules(lane + "\n" + lane, mac)] == ["MISSING"] * 4; n += 1
    # two answers with no verdict line are not equal answers
    empty = "".join(f"\n== {s} ==\nexit: 255\n" for s, _ in STEPS)
    assert all(r[0] == "DIFF" for r in rules(empty, empty)); n += 1
    # path rule: the Mac's /private form of the work folder equals the lane's $W; every other path stays, so a different path or name is a difference
    assert answer(["/private$W/mnt/TauriAppleProbe.app: rejected"]) == ["$W/mnt/TauriAppleProbe.app: rejected"]; n += 1
    assert answer(["$W/dmg/n.dmg: rejected", "", "  ", "source=no usable signature "]) == ["$W/dmg/n.dmg: rejected", "source=no usable signature"]; n += 1
    for what, bad in [("other folder", swap(lane, STEPS[0][0], "$W/targz/TauriAppleProbe.app", "/Applications/TauriAppleProbe.app")),
                      ("other name", swap(lane, STEPS[1][0], "TauriAppleProbe.app", "Other.app")),
                      ("other step folder", swap(lane, STEPS[2][0], "$W/mnt/", "$W/x/"))]:
        assert "DIFF" in [r[0] for r in rules(bad, mac)], what; n += 1
    # an empty record or an empty lane is never equal: every step is missing or different
    assert [r[0] for r in rules(lane, "")] == ["MISSING"] * 4 and [r[0] for r in rules("", mac)] == ["MISSING"] * 4; n += 1
    # a verdict line with spaces in its path still counts as a verdict
    assert has_verdict(["/a b/c.app: rejected"]) and not has_verdict(["usage: spctl", "source=x"]) and not has_verdict([]); n += 1
    # the add-on recipe: a key of 32 hex digits that does not read the shared root's key (the recipe and its lists are the only inputs it names)
    r = subprocess.run(["sh", os.path.join(REPO, "scripts", "ci", "dxroot-spctl-inputs.sh"), "key"], capture_output=True, text=True)
    assert r.returncode == 0 and re.fullmatch(r"[0-9a-f]{32}", r.stdout.strip()), r; n += 1
    rec_sh = open(os.path.join(REPO, "scripts", "ci", "dxroot-spctl-inputs.sh")).read()
    kf = rec_sh[rec_sh.index("\nkey() {"):rec_sh.index("\n}\n", rec_sh.index("\nkey() {"))]
    assert "dxroot-inputs" not in kf and "spctl929.txt" in kf and "spctl929-data.txt" in kf and "sysvol.py" in kf; n += 1
    # the shared root's key reads neither add-on list: its lists stay as they are
    shared = open(os.path.join(REPO, "scripts", "ci", "dxroot-inputs.sh")).read()
    assert "spctl929" not in shared and not any("syspolicyd" in open(os.path.join(REPO, "scripts", "darwinuser", "root", f)).read() for f in ("system.txt", "consumer-data.txt")); n += 1
    # the steps are the Mac script's
    sh = open(os.path.join(HERE, "mac_oracle_spctl.sh")).read()
    assert all(f'step "{s}"' in sh for s, _ in STEPS) and MARK[0] in sh and MARK[1] in sh; n += 1
    # the record reader
    d = tempfile.mkdtemp(prefix="spctl929-", dir=os.environ.get("SPCTL929_TMP") or os.environ.get("RUNNER_TEMP"))  # the lane's work folder, not /tmp
    try:
        log = os.path.join(d, "log"); rec = os.path.join(d, "rec"); body = mac.strip("\n")
        open(log, "w").write("2026-11-28T10:00:00.0000000Z noise\n" + "".join(f"2026-11-28T10:00:01.0000000Z {l}\n" for l in [MARK[0]] + body.split("\n") + [MARK[1]]) + "2026-11-28T10:00:02.0000000Z after\n")
        assert extract(log, rec) == 0 and open(rec).read() == body + "\n" and all(r[0] == "EQ" for r in rules(lane, open(rec).read())); n += 1
        # gh run view adds job and step columns before each timestamp.
        with open(log) as source:
            raw_log = source.read()
        with open(log, "w") as target:
            target.writelines(f"Mac oracle\tRun assessment\t{line}" for line in raw_log.splitlines(keepends=True))
        assert extract(log, rec) == 0 and open(rec).read() == mac; n += 1
        open(log, "w").write(raw_log + raw_log)
        assert extract(log, rec) == 1 and open(rec).read() == mac; n += 1
        open(log, "w").write("no markers\n"); assert extract(log, rec) == 1; n += 1
        open(log, "w").write(f"{MARK[0]}\n{incomplete}{MARK[1]}\n")
        assert extract(log, rec) == 1 and open(rec).read() == body + "\n"; n += 1
        rejected = f"$W/targz/{APP}: rejected"
        for what, verdicts in (
            ("conflicting verdicts", f"{rejected}\n$W/targz/{APP}: accepted"),
            ("unexpected target", f"{rejected}\n/other.app: accepted"),
            ("wrong target", "/other.app: rejected"),
            ("verdict outside assessment", f"{rejected}\nexit: 3\n\n== extra ==\n/other.app: accepted"),
        ):
            bad = mac.replace(rejected, verdicts, 1)
            with open(log, "w") as target:
                target.write(f"{MARK[0]}\n{bad}{MARK[1]}\n")
            assert extract(log, rec) == 1 and open(rec).read() == mac, what
            n += 1
        # A missing input fails the comparison.
        lt = os.path.join(d, "lane"); open(lt, "w").write(lane)
        assert compare(lt, os.path.join(d, "absent")) == 1; n += 1
        assert compare(os.path.join(d, "absent"), rec) == 1; n += 1
        open(rec, "w").write(mac); assert compare(lt, rec) == 0; n += 1
        open(lt, "w").write(swap(lane, STEPS[0][0], "rejected", "accepted")); assert compare(lt, rec) == 1; n += 1
        # A missing add-on and a corrupt archive both fail the gate.
        import argparse, io, contextlib
        bd = os.path.join(d, "bundle"); os.makedirs(os.path.join(bd, APP)); open(os.path.join(bd, APP + ".tar.gz"), "w").write("not a tar")
        envs = {k: "/x" for k in ("DXRUN", "DXROOT", "INIX_MACHBROKER", "INIX_LSHOST_MACOS")}; old_env = {k: os.environ.get(k) for k in envs}; os.environ.update(envs)
        try:
            for addon in (None, d):
                ns = argparse.Namespace(bundle=bd, hfs_tools=d, work=os.path.join(d, "w"), out=os.path.join(d, "o"), mac=rec, addon=addon)
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    assert run(ns) == 1
                n += 1
        finally:
            for k, v in old_env.items():
                if v is None: os.environ.pop(k, None)
                else: os.environ[k] = v
        # the private root and the add-on: the shared root (read-only here, as in CI) is never written; the add-on's tools are linked, its policy folder is copied
        src = os.path.join(d, "shared"); sv = os.path.join(src, "var"); ad = os.path.join(d, "addon")
        for p in ("usr/sbin", "usr/libexec", "System/Library/dyld", "System/Library/Security", "var/db/other", "var/protected/trustd", "var/folders/zz", "var/extra"): os.makedirs(os.path.join(src, p))
        for p in ("usr/sbin/securityd", "usr/libexec/trustd", "usr/libexec/lsd", "System/Library/Security/keep", "System/Library/dyld/cache"):
            open(os.path.join(src, p), "w").write("x")
        for p in ("usr/sbin/spctl", "usr/libexec/syspolicyd", "System/Library/Security/new", "System/Library/Keychains/k", "var/db/SystemPolicyConfiguration/Tickets"):
            os.makedirs(os.path.dirname(os.path.join(ad, p)), exist_ok=True); open(os.path.join(ad, p), "w").write("a")
        open(os.path.join(src, ".inix-dxroot"), "w").write("")
        for t in (src, ad):
            for dp, dn, fn in os.walk(t):
                for q in fn: os.chmod(os.path.join(dp, q), 0o444)
        dst = private_root(src, os.path.join(d, "priv"))
        j = lambda *p: os.path.join(dst, *p)
        assert os.path.islink(j("usr")) and os.path.islink(j(".inix-dxroot")) and os.path.islink(j("var", "extra")) and os.path.islink(j("var", "db", "other")); n += 1
        assert not os.path.islink(j("var", "db")) and not os.path.islink(j("var", "protected")) and not os.path.islink(j("var", "folders")); n += 1
        assert root_has_tools(dst) == ["usr/libexec/syspolicyd", "usr/sbin/spctl"]; n += 1
        overlay(ad, dst)
        assert root_has_tools(dst) == []; n += 1
        # usr and System/Library/Security became real folders of links, the rest of the shared root is still linked, and the shared root has no new file
        assert not os.path.islink(j("usr")) and os.path.islink(j("usr", "sbin", "securityd")) and os.path.islink(j("usr", "sbin", "spctl")) and os.path.islink(j("System")) is False; n += 1
        assert os.path.islink(j("System", "Library", "dyld")) and os.path.islink(j("System", "Library", "Security", "keep")) and os.path.islink(j("System", "Library", "Security", "new")); n += 1
        assert os.path.exists(j("System", "Library", "Keychains", "k")) and not os.path.exists(os.path.join(src, "usr", "sbin", "spctl")) and not os.path.exists(os.path.join(src, "System", "Library", "Keychains")); n += 1
        tk = j("var", "db", "SystemPolicyConfiguration", "Tickets")
        assert not os.path.islink(tk) and not os.path.islink(j("var", "db", "SystemPolicyConfiguration")); n += 1
        open(tk, "a").write("y")  # writable; the add-on's file is unchanged
        assert open(os.path.join(ad, "var", "db", "SystemPolicyConfiguration", "Tickets")).read() == "a"; n += 1
        assert root_has_tools(os.path.join(d, "none")) == list(NEEDED); n += 1
        # the step selection: an input of the step runs it (the workflow and the helpers of the add-on build too); an unrelated file and the board do not
        import io, contextlib
        def sel(names):
            o = io.StringIO()
            with contextlib.redirect_stdout(o), contextlib.redirect_stderr(io.StringIO()): changed(names)
            return o.getvalue().strip()
        assert sel(["TASKS.md", "scripts/cocoapods/x.py", "scripts/darwinuser/sim_ui.py", "scripts/tauri-appleX/a"]) == "spctl=false"; n += 1
        for f in ("scripts/tauri-apple/ci.py", "scripts/tauri-apple/spctl929.py", "examples/tauri-apple-probe/src-tauri/Cargo.toml", "scripts/ci/dxroot-spctl-inputs.sh",
                  "scripts/darwinuser/root/spctl929.txt", "scripts/darwinuser/dxrun/net.c", "scripts/gatekeeper/live693.py", "scripts/darwinuser/run.sh",
                  ".github/workflows/consumer-setup.yml", "scripts/darwinuser/stallbound.py", "scripts/ci/pip-fsapfs.txt", "scripts/ci/build-unless-pushed.sh", "scripts/ci/oras-replica-install.sh"):
            assert sel(["TASKS.md", f]) == "spctl=true", f; n += 1
        assert sel([]) == "spctl=false"; n += 1
        for dp, dn, fn in os.walk(d):
            for q in dn + fn:
                if not os.path.islink(os.path.join(dp, q)): os.chmod(os.path.join(dp, q), 0o700)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    # the cutter: services skipped, exit codes from the wait status
    lg = "".join(f"lshost: spawned {s[0]} pid {10 + i}\n" for i, s in enumerate(SERVICES)) + "lshost: spawned /usr/sbin/spctl pid 50\n$W/a/TauriAppleProbe.app: rejected\nsource=x\nlshost: pid 50 exited status 0x300\n"
    assert client_blocks(lg, 4) == [(["$W/a/TauriAppleProbe.app: rejected", "source=x"], 3)]; n += 1
    print(f"spctl929 selftest: {n} checks OK")
    return 0


def main(a):
    import argparse
    if a[:1] in (["selftest"], ["--self-test"]): return selftest()
    if a[:1] == ["compare"] and len(a) == 3: return compare(a[1], a[2])
    if a[:1] == ["extract"] and len(a) == 3: return extract(a[1], a[2])
    if a[:1] == ["changed"] and len(a) == 1: return changed(sys.stdin)
    if a[:1] == ["run"]:
        p = argparse.ArgumentParser(prog="spctl929.py run"); p.add_argument("--bundle", required=True); p.add_argument("--hfs-tools", required=True)
        p.add_argument("--work", required=True); p.add_argument("--out", required=True); p.add_argument("--mac"); p.add_argument("--addon")
        return run(p.parse_args(a[1:]))
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
