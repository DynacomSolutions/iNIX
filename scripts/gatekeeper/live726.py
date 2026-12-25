#!/usr/bin/env python3
"""10.INIX-726: the hdiutil attach cell of gatekeeper.yml on Linux, compared with a fresh Mac oracle on the same bytes.

The Mac side is scripts/gatekeeper/oracle726.sh, run by gatekeeper.yml on a carrier branch (run 42808374106, macOS 26.5 arm64), on the
committed notarised dmg of 10.INIX-591. Its result block is docs/research/artifacts/inix-726/mac-oracle.txt. The Linux side is
attach726.py (a user-space attach of the UDIF image's HFS+ volume, read-only). The steps after the attach that need Apple's daemons
(codesign and spctl on the mounted app, the launch from the volume, translocation, open, log show, enforce.sh) were run under dxrun;
their verdicts and evidence are in docs/research/inix-726-gatekeeper-attach-launch-rosetta.md, not in this comparison.

  python3 -I scripts/gatekeeper/live726.py lane OUT          # attach726 on a quarantined copy of the dmg; writes OUT (oracle format)
  python3 -I scripts/gatekeeper/live726.py compare LANE MAC  # step rules, LANE against the Mac's transcript
  python3 -I scripts/gatekeeper/live726.py selftest          # the committed transcripts agree; each rule fails on a changed answer

Rules (one per step, both transcripts in the "== notarised STEP ==" format of oracle726.sh):
  hdiutil attach   the lines are equal once the device number is N and the mount point is MNT (/private$W/mnt on the Mac);
  volume listing   the same paths in the same order with the same modes; files have the same sizes (folder sizes are the file
                   system's own: HFS+ counts entries, Linux counts blocks, so they are not compared);
  volume owners    the files belong to the user that attached the image (owners are ignored on an attached image);
  volume xattrs    none on either side;
  write on volume  refused on both (EROFS on the Mac, EACCES on Linux: the volume is read-only either way);
  detach           the lines are equal once the device number is N.

10.INIX-729: the launch from the mounted dmg (oracle726.sh's `"$3/$APP/$EXE" &`, then `alive`: ALIVE after 5 s?, SIGTERM, exit).
The Linux side runs under dxrun: attach726 mounts the quarantined copy, mac688.py jobs catalyst-trustd runs Apple's daemons (the
713 Catalyst set plus trustd) as lshost jobs and the app from the mount point as their client (DXRUN_TASKTOKENS=1), it is checked
after the same window, then sent SIGTERM; lshost's wait status is written as the shell's exit code (signal n: 128 + n).

  env DXRUN=.. DXROOT=.. MACHBROKER=.. LSHOST=.. python3 -I scripts/gatekeeper/live726.py launch OUT [--alive S]
                                                             # attach, launch, output, detach; writes OUT and OUT.json
  python3 -I scripts/gatekeeper/live726.py launch-compare LANE MAC
  python3 -I scripts/gatekeeper/live726.py launch-selftest   # offline: committed launch transcript vs the Mac; each rule fails on a change

Launch rules:
  hdiutil attach, detach   as above;
  launch from dmg          the same outcome: ALIVE on both, the Linux window at least the Mac's (5 s), and the same exit code after
                           SIGTERM (143 = 128 + SIGTERM); or EXITED on both with the same code;
  launch from dmg output   the Mac's app printed nothing. The Linux side lists the app's abort reasons and every job that died;
                           both must be empty (lshost mixes the app's output with the daemons', so the app's own lines are not
                           separable there; an abort or a dead daemon is what a launch failure prints).
"""
import json, os, re, shutil, stat, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import attach726 as A

DMG = os.path.join(REPO, "docs/research/artifacts/inix-591/CatalystLab-notarised.dmg")
ART = os.path.join(REPO, "docs/research/artifacts/inix-726")
ART729 = os.path.join(REPO, "docs/research/artifacts/inix-729")
STEPS = ["hdiutil attach", "volume listing", "volume owners", "volume xattrs", "write on volume", "detach"]


def blocks(text, tag="notarised"):
    """{step: (lines, exit)} of one transcript, for the steps of TAG."""
    out = {}
    for m in re.finditer(r"^== %s (.+?) ==\n(.*?)^exit: (\d+)$" % re.escape(tag), text, re.M | re.S):
        out[m.group(1)] = (m.group(2).rstrip("\n").split("\n") if m.group(2).strip() else [], int(m.group(3)))
    return out


def mode_string(m):
    t = "d" if stat.S_ISDIR(m) else "l" if stat.S_ISLNK(m) else "-"
    return t + "".join(c if m & b else "-" for c, b in zip("rwxrwxrwx", (0o400, 0o200, 0o100, 0o40, 0o20, 0o10, 4, 2, 1)))


def lane(out):
    t = tempfile.mkdtemp(prefix="inix726-lane-"); w = os.path.join(t, "w"); os.makedirs(w); mnt = os.path.join(w, "mnt")
    img = os.path.join(w, "notarised.dmg"); shutil.copy(DMG, img)
    try: os.setxattr(img, A.QTN, b"0083;6a000000;Safari;")  # quarantined first, as oracle726.sh does
    except OSError: pass
    r = []
    def step(name, lines, code): r.append(f"\n== notarised {name} ==\n" + "".join(l + "\n" for l in lines) + f"exit: {code}")
    try:
        step("hdiutil attach", [l.replace(os.path.realpath(w), "$W") for l in A.attach(img, mnt)], 0)
        # The Mac lists the volume as it is mounted: owners ignored, so every file shows the attaching user, and the volume is read-only.
        # stat -f '%Sp %z %N%SY' on the Mac: mode, size, name and the link target after "->"; folders keep their file system size.
        ls = []
        for rel in sorted(["."] + [os.path.relpath(p, mnt) for p in A.walk(mnt)], key=lambda x: ("./" + x if x != "." else ".").encode()):
            p = os.path.join(mnt, rel); st = os.lstat(p); name = "." if rel == "." else "./" + rel
            m = st.st_mode | (0o200 if not stat.S_ISLNK(st.st_mode) and st.st_mode & 0o400 else 0)  # the stored mode; the lane drops w to make it read-only
            ls.append(f"{mode_string(m)} {st.st_size} {name}" + (f" -> {os.readlink(p)}" if stat.S_ISLNK(st.st_mode) else ""))
        step("volume listing", ls, 0)
        import pwd, grp
        st = os.stat(os.path.join(mnt, "IOSLab.app")); me = pwd.getpwuid(os.getuid()).pw_name
        step("volume owners", [f"{pwd.getpwuid(st.st_uid).pw_name} {grp.getgrgid(st.st_gid).gr_name}", me], 0)
        xs = sorted(f"{os.path.relpath(p, mnt)}: {x}" for p in [mnt] + list(A.walk(mnt)) if not os.path.islink(p) for x in A.darwin_xattrs(p))
        step("volume xattrs", xs, 0)
        try: open(os.path.join(mnt, "inix726"), "w").close(); wr = ["allowed"]
        except OSError as e: wr = [f"touch: mnt/inix726: {e.strerror}", "refused"]
        step("write on volume", wr, 0)
        step("detach", A.detach(mnt), 0)
    finally:
        for p in A.walk(t):
            if not os.path.islink(p): os.chmod(p, 0o700)
        shutil.rmtree(t, ignore_errors=True)
    open(out, "w").write("".join(r).lstrip("\n") + "\n")
    return 0


def norm_dev(lines):
    """The device number as N, and the device column without its padding (hdiutil pads it to 20 characters)."""
    return [re.sub(r"^(/dev/diskN(s\d+)?) +\t", r"\1\t", re.sub(r"/dev/disk\d+", "/dev/diskN", re.sub(r'"disk\d+"', '"diskN"', l))) for l in lines]


def rules(lane_t, mac_t):
    """[(step, verdict, why)] for STEPS: EQ when the rule holds."""
    L, M = blocks(lane_t), blocks(mac_t); out = []
    for s in STEPS:
        if s not in L or s not in M: out.append((s, "MISSING", "lane" if s not in L else "mac")); continue
        (l, lc), (m, mc) = L[s], M[s]; ok, why = False, ""
        if s == "hdiutil attach":
            l2 = [x.replace("$W/mnt", "MNT") for x in norm_dev(l)]; m2 = [x.replace("/private$W/mnt", "MNT") for x in norm_dev(m)]
            ok, why = l2 == m2 and lc == mc == 0, "lines differ" if l2 != m2 else ""
        elif s == "volume listing":
            def key(x):
                mode, size, name = x.split(" ", 2); return (mode, None if mode.startswith("d") else size, name)
            ok = [key(x) for x in l] == [key(x) for x in m] and lc == mc == 0; why = "" if ok else "paths, modes or file sizes differ"
        elif s == "volume owners":
            ok = len(l) == len(m) == 2 and l[0].split()[0] == l[1] and m[0].split()[0] == m[1]; why = "" if ok else "not owned by the attaching user"
        elif s == "volume xattrs":
            ok = l == m == []; why = "" if ok else "attributes on the volume"
        elif s == "write on volume":
            ok = l[-1:] == m[-1:] == ["refused"]; why = "" if ok else "a write was allowed"
        elif s == "detach":
            ok = norm_dev(l) == norm_dev(m) and lc == mc == 0; why = "" if ok else "lines differ"
        out.append((s, "EQ" if ok else "DIFF", why))
    return out


LAUNCH_STEPS = ["hdiutil attach", "launch from dmg", "launch from dmg output", "detach"]
MAC688 = os.path.join(REPO, "scripts/darwinuser/mac688.py")


def shell_code(status):
    """lshost's wait status (hex) as the shell's $?: 128 + n for signal n, else the exit status."""
    w = int(status, 16)
    return 128 + (w & 0x7f) if w & 0x7f else (w >> 8) & 0xff


def launch_lines(rec):
    """oracle726.sh's `alive` lines and the output step, from a mac688 jobs record."""
    t = "notarised launch from dmg"
    if "alive_after_s" in rec:
        alive = [f"{t}: ALIVE after {rec['alive_after_s']} s"]
        alive.append(f"{t}: exit after SIGTERM {shell_code(rec['term_exit'])}" if rec.get("term_exit") else f"{t}: still alive after SIGTERM")
    elif rec.get("app_pid") is None: alive = [f"{t}: not started ({rec.get('blocked_on') or 'no app pid'})"]
    else: alive = [f"{t}: EXITED, code {shell_code(rec['app_exit_status']) if rec.get('app_exit_status') else '?'}"]
    died = [e for e in rec.get("service_exits", []) if e["status"] not in ("0x0", "0xf", "0x8f")]
    output = ["abort: " + r for r in rec.get("abort_reasons", [])] + [f"job {os.path.basename(e['program'])} died, wait status {e['status']}" for e in died]
    return alive, output


def launch(out, alive=5):
    for v in ("DXRUN", "DXROOT", "MACHBROKER", "LSHOST"):
        if not os.environ.get(v): sys.exit(f"live726 launch: set {v}")
    t = tempfile.mkdtemp(prefix="i729-"); w = os.path.join(t, "w"); os.makedirs(w); mnt = os.path.join(w, "mnt")
    img = os.path.join(w, "notarised.dmg"); shutil.copy(DMG, img)
    try: os.setxattr(img, A.QTN, b"0083;6a000000;Safari;")
    except OSError: pass
    r = []
    def step(name, lines, code): r.append(f"\n== notarised {name} ==\n" + "".join(l + "\n" for l in lines) + f"exit: {code}")
    try:
        step("hdiutil attach", [l.replace(os.path.realpath(w), "$W") for l in A.attach(img, mnt)], 0)
        e = dict(os.environ); e.setdefault("DXRUN_TASKTOKENS", "1")
        p = subprocess.run([sys.executable, "-I", MAC688, "jobs", "catalyst-trustd", os.path.join(mnt, "IOSLab.app"), os.path.join(t, "work"),
                            "--alive", str(alive)], env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=alive + 900)
        try: rec = json.loads(p.stdout)
        except ValueError: sys.exit(f"live726 launch: mac688 jobs gave no record (rc {p.returncode}): {p.stderr.strip()[-400:]}")
        json.dump(rec, open(out + ".json", "w"), indent=1)
        a, o = launch_lines(rec)
        step("launch from dmg", a, 0); step("launch from dmg output", o, 0)
        step("detach", A.detach(mnt), 0)
    finally:
        for q in A.walk(t):
            if not os.path.islink(q): os.chmod(q, 0o700)
        shutil.rmtree(t, ignore_errors=True)
    open(out, "w").write("".join(r).lstrip("\n") + "\n")
    return 0


def outcome(lines):
    """('ALIVE', window, code) or ('EXITED', None, code) from the `alive` lines; None when neither."""
    t = "\n".join(lines)
    m = re.search(r"launch from dmg: ALIVE after (\d+) s", t); c = re.search(r"launch from dmg: exit after SIGTERM (\d+)", t)
    if m: return ("ALIVE", int(m.group(1)), int(c.group(1)) if c else None)
    m = re.search(r"launch from dmg: EXITED, code (\d+)", t)
    return ("EXITED", None, int(m.group(1))) if m else None


def launch_rules(lane_t, mac_t):
    L, M = blocks(lane_t), blocks(mac_t); base = dict((s, (v, why)) for s, v, why in rules(lane_t, mac_t)); out = []
    for s in LAUNCH_STEPS:
        if s not in L or s not in M: out.append((s, "MISSING", "lane" if s not in L else "mac")); continue
        (l, lc), (m, mc) = L[s], M[s]
        if s in ("hdiutil attach", "detach"): out.append((s,) + base[s]); continue
        if s == "launch from dmg":
            lo, mo = outcome(l), outcome(m)
            if lo is None or mo is None: ok, why = False, "no outcome line"
            elif lo[0] != mo[0]: ok, why = False, f"{lo[0]} on Linux, {mo[0]} on the Mac"
            elif lo[0] == "ALIVE" and lo[1] < mo[1]: ok, why = False, f"alive window {lo[1]} s shorter than the Mac's {mo[1]} s"
            elif lo[2] != mo[2] or lo[2] is None: ok, why = False, f"exit {lo[2]} on Linux, {mo[2]} on the Mac"
            else: ok, why = True, ""
        else:
            ok = l == m == []; why = "" if ok else "output differs: " + "; ".join((l or m)[:2])
        out.append((s, "EQ" if ok else "DIFF", why))
    return out


def launch_selftest():
    lt = open(os.path.join(ART729, "launch-transcript.txt")).read(); mac_t = open(os.path.join(ART, "mac-oracle.txt")).read(); n = 0
    assert all(v == "EQ" for _, v, _ in launch_rules(lt, mac_t)), launch_rules(lt, mac_t); n += 1
    rec = json.load(open(os.path.join(ART729, "launch-transcript.txt.json")))
    a, o = launch_lines(rec); assert blocks(lt)["launch from dmg"][0] == a and blocks(lt)["launch from dmg output"][0] == o, "transcript from the record"; n += 1
    assert rec["kind"] == "catalyst-trustd" and rec["lifecycle"] == "pass" and "com.apple.trustd" in rec["checked_in"], "the committed run had trustd"; n += 1
    assert shell_code("0xf") == 143 and shell_code("0x86") == 134 and shell_code("0x100") == 1 and shell_code("0x0") == 0; n += 1
    assert launch_lines({"app_pid": 9, "app_exit_status": "0x85", "abort_reasons": ["x"], "service_exits": [{"program": "/a/trustd", "status": "0x8b"}]}) == (
        ["notarised launch from dmg: EXITED, code 133"], ["abort: x", "job trustd died, wait status 0x8b"]); n += 1
    for step, old, new in [("launch from dmg", "ALIVE after 5 s", "ALIVE after 3 s"),                      # a shorter window
                           ("launch from dmg", "exit after SIGTERM 143", "exit after SIGTERM 134"),        # another exit code
                           ("launch from dmg", "notarised launch from dmg: ALIVE after 5 s\nnotarised launch from dmg: exit after SIGTERM 143",
                            "notarised launch from dmg: EXITED, code 133"),                               # stopped in start-up
                           ("launch from dmg output", "== notarised launch from dmg output ==\n",
                            "== notarised launch from dmg output ==\njob launchservicesd died, wait status 0x8b\n"),
                           ("detach", '"diskN" ejected.', 'hdiutil: detach failed')]:
        bad = lt.replace(old, new, 1); assert bad != lt, (step, old)
        assert dict((s, v) for s, v, _ in launch_rules(bad, mac_t))[step] == "DIFF", step; n += 1
    assert dict((s, v) for s, v, _ in launch_rules(lt.replace("ALIVE after 5 s", "ALIVE after 40 s", 1), mac_t))["launch from dmg"] == "EQ", "a longer window is still EQ"; n += 1
    print(f"live726 launch-selftest: {n} checks OK")
    return 0


def report(rs, what="attach"):
    for s, v, why in rs: print(f"{v:8} {s}" + (f"  ({why})" if why else ""))
    eq = sum(v == "EQ" for _, v, _ in rs); print(f"live726: {eq} EQ of {len(rs)} {what} steps")
    return 0 if eq == len(rs) else 1


def selftest():
    lane_t = open(os.path.join(ART, "lane-transcript.txt")).read(); mac_t = open(os.path.join(ART, "mac-oracle.txt")).read(); n = 0
    assert all(v == "EQ" for _, v, _ in rules(lane_t, mac_t)), rules(lane_t, mac_t); n += 1
    t = tempfile.mkdtemp(prefix="inix726-st-")
    try:
        fresh = os.path.join(t, "lane.txt"); lane(fresh)
        assert all(v == "EQ" for _, v, _ in rules(open(fresh).read(), mac_t)), "a fresh lane run differs from the Mac"; n += 1
    finally: shutil.rmtree(t, ignore_errors=True)
    for step, old, new in [("hdiutil attach", "CRC32 $DCDEFBE2", "CRC32 $DCDEFBE3"),           # a checksum line
                           ("hdiutil attach", "Apple_HFS                      \t$W/mnt", "Apple_HFS                      \t"),  # not mounted
                           ("volume listing", "-rwxr-xr-x 1305776", "-rw-r--r-- 1305776"),     # the executable bit lost
                           ("volume listing", "-rw-r--r-- 6160 ", "-rw-r--r-- 6161 "),           # a file size
                           ("volume xattrs", "== notarised volume xattrs ==\n", "== notarised volume xattrs ==\nIOSLab.app: com.apple.quarantine\n"),
                           ("write on volume", "refused", "allowed"),
                           ("detach", '"diskN" ejected.', 'hdiutil: detach failed')]:
        bad = lane_t.replace(old, new, 1); assert bad != lane_t, (step, old)
        assert dict((s, v) for s, v, _ in rules(bad, mac_t))[step] == "DIFF", step; n += 1
    assert any(v == "MISSING" for _, v, _ in rules(lane_t.replace("== notarised detach ==", "== notarised gone =="), mac_t)); n += 1
    print(f"live726 selftest: {n} checks OK")
    return 0


def main(a):
    if a[:1] == ["selftest"]: return selftest()
    if a[:1] == ["lane"] and len(a) == 2: return lane(a[1])
    if a[:1] == ["compare"] and len(a) == 3: return report(rules(open(a[1]).read(), open(a[2]).read()))
    if a[:1] == ["launch"] and len(a) in (2, 4): return launch(a[1], int(a[3]) if len(a) == 4 and a[2] == "--alive" else 5)
    if a[:1] == ["launch-compare"] and len(a) == 3: return report(launch_rules(open(a[1]).read(), open(a[2]).read()), "launch")
    if a[:1] == ["launch-selftest"]: return launch_selftest()
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
