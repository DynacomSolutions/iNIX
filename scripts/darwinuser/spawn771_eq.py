#!/usr/bin/env python3
"""10.INIX-771: compare a Linux capture of scripts/darwinuser/spawn771.sh (simctl.py under dxrun, no Mac) with the Mac oracle's capture of the
same script (scripts/darwinuser/oracle771.sh, workflow xctest-oracle.yml, runner xcode27), probe by probe.

  python3 -I scripts/darwinuser/spawn771_eq.py MAC OURS
  python3 -I scripts/darwinuser/spawn771_eq.py --self-test
  python3 -I scripts/darwinuser/spawn771_eq.py --evidence docs/research/artifacts/inix-926/mac926.txt
  python3 -I scripts/darwinuser/spawn771_eq.py --network-latency TIMED_CAPTURE

The steps are the spawn part of cell watchos-sim-probes of runtime-sim.yml (scripts/watch-vision-probes/vm_run.py): each non-UI probe is run
by `simctl spawn` and its exit code, stdout and stderr are the result. The launch probes are dropped (owner decision 10.INIX-737).
Masked, and nothing else: UUIDs, PIDs, times, the temporary directory that holds the unpacked probes, the device set and runtime root paths.
Each `spawn-PROBE` step compares its exit code, masked stdout and masked stderr. Steps boot, bootstatus, create, shutdown and delete compare
the exit code only. A probe in REFUSED is printed as REFUSED when it differs and is not counted: its reason names the refusal. The exit
code is 1 when any other step differs or is missing."""
import os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import wv674_eq as W

REPO = os.path.dirname(os.path.dirname(HERE))
ART = REPO + "/docs/research/artifacts/inix-771"
EXIT_ONLY = {"create", "boot", "bootstatus", "shutdown", "delete"}
# probe -> reason, for a spawn step that Linux does not match (docs/research/inix-771-watchos-spawn-probes.md, "Refused")
REFUSED = {
    "mh-avfoundation": "no oracle: the Mac VM has no audio hardware, so AVAudioEngine aborts in AURemoteIO::Initialize (_ReportRPCTimeout, exit 134; "
                       "inix-396-runtime-probes.md, vm_limit); under dxrun the probe returns with exit 0",
}
# 10.INIX-926: pn-network is racy on the Mac itself. Its handlers print from dispatch queues while main returns, so the lines that arrive before
# the process exits change from run to run. Mac run 45642995255 (scripts/darwinuser/oracle926.sh, 12 runs on one device, the log in
# docs/research/artifacts/inix-926/mac926.txt): 10 runs print the four lines of NETWORK_FULL, 2 runs print only the first line (NETWORK_FIRST).
# Both are the Mac's answer, so one step that prints either one is EQ, and any other output is a difference.
# 10.INIX-932: the one-line shape is accepted only because the Mac itself prints it in 2 of 12 runs (Mac run 45642995255). dxrun must print the
# four-line shape in most runs: `--network-repeats CAPTURE` reads a Linux capture of PROBE_REPEAT runs and fails unless more than half of them are
# the four-line shape and none is a third shape. Linux prints the one-line shape in 12 of 12 runs (10.INIX-932, scratch capture; no committed cell
# until the four-line shape works): the path monitor of the probe sees no interface, see the open row 10.INIX-943.
NETWORK_FIRST = ["offline or denied POSIXErrorCode(rawValue: 50): Network is down"]
NETWORK_FULL = sorted(NETWORK_FIRST * 2 + ["Optional(POSIXErrorCode(rawValue: 89): Operation canceled)", "true false false"])
NETWORK_RUN = re.compile(r"^--- (spawn-pn-network#\d+)\n(.*?)^--- \1 stderr\n(.*?)^--- \1 exit (\d+)$", re.M | re.S)
NETWORK_TIMING = re.compile(r"^NWPathMonitor update ns: ([0-9]{1,20})\n", re.M)
NETWORK_LIMIT_NS = 10_000_000


def section(text):
    m = re.search(r"^=== INIX-771 HOST$(.*?)^=== INIX-771 (END|NO-RUNTIME)$", text, re.M | re.S)
    if not m: sys.exit("no INIX-771 section")
    return m.group(1)


def mask(s):
    s = W.mask(s)
    s = re.sub(r"\S*/inix-771\.[A-Za-z0-9]+/", "<TMP>/", s)
    s = re.sub(r"\b\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(\.\d+)?( [+-]\d{4})?", "<TIME>", s)
    s = re.sub(r"\bpid[ =:]\d+", "pid <PID>", s)
    return s


def probe_lines(name, text):
    """The masked lines of one probe's output. Values that depend on the host or on the moment are masked per probe (a pattern, not a result):
    pn-filemanager prints a file time and the free space; pn-cryptokit ends with the Secure Enclave flag of the host; ws-system-stat prints the
    device number of the volume; pn-network prints its lines in a racy order, so they are sorted."""
    t = mask(text)
    if name == "spawn-pn-filemanager":
        t = re.sub(r"Optional\(<TIME>[^)]*\) Optional\(\d+\)", "Optional(<TIME>) Optional(<N>)", t)
    elif name == "spawn-ws-system-stat":
        # 10.INIX-926: the probe stats "/". dxrun serves "/" from the host (path.c: a path outside the Darwin root is the host path), so the
        # size, the permissions, the allocated size and the device are the host file system's. Mac survey (run 45642995255, oracle926.sh STAT): the
        # size of a directory on APFS is 32 times its link count (/ 704 = 32 x 22, /usr 352 = 32 x 11, /usr/lib 1088 = 32 x 34, /System 320 = 32 x 10,
        # /Library 2112 = 32 x 66), its allocated size 0. Linux, same host: `stat /` is dr-xr-xr-x 4096, which is what the probe printed (4096, r-x for all,
        # allocated 4096). The type tests (directory, not a symbolic link) are kept.
        t = re.sub(r"^\d+ \[[^\]]*\] (true|false) (true|false) \d+$", r"<SIZE> [<MODE>] \1 \2 <ALLOC>", t, flags=re.M)
        t = re.sub(r"^\d+ DeviceID\(rawValue: \d+\)$", "<SIZE> DeviceID(<N>)", t, flags=re.M)
    lines = t.splitlines()
    if name == "spawn-pn-network" and sorted(lines) in (NETWORK_FIRST, NETWORK_FULL): return ["<NETWORK: a shape the Mac prints>"]
    if name == "spawn-pn-cryptokit" and lines: lines[-1] = "<BOOL>"
    return sorted(lines) if name == "spawn-pn-network" else lines


def mask_lines(text):
    return mask(text).splitlines()


def view(name, st):
    o, e, rc = st
    if name in EXIT_ONLY: return rc, [], []
    return rc, probe_lines(name, o), probe_lines(name, e)


def compare(mac_text, ours_text, quiet=False):
    m, s = W.steps(section(mac_text)), W.steps(section(ours_text)); bad = eq = 0
    pr = (lambda *a: None) if quiet else print
    for name in m:
        a = view(name, m[name])
        b = view(name, s[name]) if name in s else None
        ok = a == b
        probe = name[len("spawn-"):] if name.startswith("spawn-") else None
        if not ok and probe in REFUSED:
            pr("%-34s REFUSED  %s" % (name, REFUSED[probe])); continue
        bad += not ok; eq += ok
        detail = ""
        if not ok:
            if b is None: detail = "missing"
            elif a[0] != b[0]: detail = "exit mac %r ours %r" % (a[0], b[0])
            else:
                d = [("mac", x) for x in a[1] + a[2] if x not in b[1] + b[2]][:3] + [("ours", x) for x in b[1] + b[2] if x not in a[1] + a[2]][:3]
                detail = "; ".join("%s %r" % x for x in d) or "order"
        if ok and name == "spawn-pn-network" and sorted(mask_lines(s[name][0])) == NETWORK_FIRST:
            detail = "(the one-line shape, the Mac prints it in 2 of 12 runs; the four-line shape in most runs is checked by --network-repeats, open row 10.INIX-943)"
        pr("%-34s %s%s" % (name, "EQ" if ok else "DIFF", "  " + detail if detail else ""))
    for name in s:
        if name not in m:
            bad += 1; pr("%-34s EXTRA (not in the Mac capture)" % name)
    pr("spawn771: %d EQ, %d differ" % (eq, bad))
    return bad


def self_test():
    """The Mac capture compared with itself is equal; a changed exit code, a changed stdout line and a missing step are caught."""
    mac_text = open(ART + "/mac-oracle771.txt").read()
    if compare(mac_text, mac_text, True): sys.exit("self-test: the Mac capture differs from itself")
    sec = section(mac_text)
    probes = re.findall(r"^--- (spawn-\S+) exit (\d+)$", sec, re.M)
    if len(probes) < 10: sys.exit("self-test: fewer than 10 spawn steps in the Mac capture")
    n, rc = next(x for x in probes if x[0][len("spawn-"):] not in REFUSED)
    if not compare(mac_text, mac_text.replace(sec, sec.replace("--- %s exit %s" % (n, rc), "--- %s exit %d" % (n, int(rc) + 1))), True):
        sys.exit("self-test: a wrong exit code was not caught")
    sec_out = re.search(r"^--- (spawn-\S+)\n(.+?)\n--- \1 stderr$", sec, re.M | re.S)
    if sec_out and not compare(mac_text, mac_text.replace(sec, sec.replace(sec_out.group(2), sec_out.group(2) + "\nextra line")), True):
        sys.exit("self-test: a changed stdout was not caught")
    rn, rrc = next((x, c) for x, c in probes if x[len("spawn-"):] in REFUSED)  # a refused probe that differs is printed and not counted
    if compare(mac_text, mac_text.replace(sec, sec.replace("--- %s exit %s" % (rn, rrc), "--- %s exit %d" % (rn, int(rrc) + 1))), True):
        sys.exit("self-test: a refused probe was counted")
    gone = re.sub(r"--- %s\n.*?--- %s exit \d+\n" % (re.escape(n), re.escape(n)), "", sec, flags=re.S)
    if not compare(mac_text, mac_text.replace(sec, gone), True): sys.exit("self-test: a missing step was not caught")
    if not (set(REFUSED) <= {x[len("spawn-"):] for x, _ in probes}): sys.exit("self-test: REFUSED names a probe that is not in the capture")
    # 10.INIX-926: the two shapes of pn-network and the host values of ws-system-stat are accepted; any other change is a difference
    def swap(step, new):
        m = re.search(r"^--- %s\n(.*?)^--- %s stderr$" % (step, step), sec, re.M | re.S)
        if not m: sys.exit("self-test: no step " + step)
        return mac_text.replace(sec, sec.replace(m.group(0), "--- %s\n%s--- %s stderr" % (step, new, step)))
    if compare(mac_text, swap("spawn-pn-network", NETWORK_FIRST[0] + "\n"), True): sys.exit("self-test: the one-line network shape was not accepted")
    if not compare(mac_text, swap("spawn-pn-network", NETWORK_FIRST[0] + "\nanother line\n"), True): sys.exit("self-test: a changed network output was accepted")
    if compare(mac_text, swap("spawn-ws-system-stat", "4096 [.ownerReadExecute] true false 4096\n4096 DeviceID(rawValue: 7)\n"), True): sys.exit("self-test: host values of ws-system-stat were not masked")
    if not compare(mac_text, swap("spawn-ws-system-stat", "704 [.ownerReadExecute] false false 0\n704 DeviceID(rawValue: 7)\n"), True): sys.exit("self-test: a changed directory flag of ws-system-stat was accepted")
    network_self_test()
    print("self-test ok")


def evidence(path):
    """10.INIX-926: checks the claims that the normalisers above rest on against the Mac capture of scripts/darwinuser/oracle926.sh (STAT survey and
    PROBE_REPEAT runs of the five probes that 10.INIX-771 left untraced). Exits 1 when a claim does not hold in the capture."""
    text = open(path).read()
    bad = []
    stat = re.findall(r"^(/\S*) size=(\d+) nlink=(\d+) mode=\S+ entries=(\d+) blocks=(\d+)$", text, re.M)
    dirs = [x for x in stat if x[0] not in ("/tmp", "/etc")]  # /tmp and /etc are symbolic links on macOS: their size is the length of the target (11)
    if len(dirs) < 6: bad.append("fewer than 6 directories in the STAT survey")
    for d, size, nlink, ent, blocks in dirs:
        if int(size) != 32 * int(nlink): bad.append("%s: size %s is not 32 x nlink %s" % (d, size, nlink))
        if blocks != "0": bad.append("%s: allocated blocks %s, not 0" % (d, blocks))
    steps = re.findall(r"^--- (spawn-\S+)#\d+\n(.*?)^--- \1#\d+ stderr\n(.*?)^--- \1#\d+ exit (\d+)$", text, re.M | re.S)
    runs = {}
    for n, o, e, rc in steps: runs.setdefault(n, []).append((o, e, rc))
    need = ("spawn-pn-filemanager", "spawn-pn-keychain", "spawn-pn-network", "spawn-pn-swiftdata", "spawn-ws-system-stat")
    for n in need:
        if len(runs.get(n, [])) < 12: bad.append("%s: fewer than 12 runs" % n)
    for n in ("spawn-pn-keychain", "spawn-pn-swiftdata", "spawn-ws-system-stat"):
        if len(set(runs.get(n, []))) != 1: bad.append("%s: the runs differ from each other" % n)
    for o, e, rc in runs.get("spawn-pn-filemanager", []):
        if rc != "0" or e or len(o.splitlines()) != 2 or not o.splitlines()[1].startswith("file:///"): bad.append("spawn-pn-filemanager: no file URL line")
    for o, e, rc in runs.get("spawn-pn-swiftdata", []):
        if e or o != "1\n": bad.append("spawn-pn-swiftdata: stderr or stdout differs")
    shapes = {"full": 0, "first": 0, "other": 0}
    for o, e, rc in runs.get("spawn-pn-network", []):
        ls = sorted(o.splitlines())
        shapes["full" if ls == NETWORK_FULL else "first" if ls == NETWORK_FIRST else "other"] += 1
    if shapes["other"] or not shapes["full"] or not shapes["first"]: bad.append("spawn-pn-network shapes %r: both shapes must occur, no other" % shapes)
    print("evidence926: %d directories, network shapes %r of %d runs, %s" % (len(dirs), shapes, len(runs.get("spawn-pn-network", [])), "FAIL: " + "; ".join(bad) if bad else "ok"))
    sys.exit(1 if bad else 0)


def network_repeats(path, quiet=False, text=None):
    """10.INIX-932: a Linux capture of PROBE_REPEAT=N runs of pn-network (steps spawn-pn-network#I). The four-line shape must be the result of more
    than half of the runs (the Mac: 10 of 12, run 45642995255); the one-line shape is the Mac's own race and is allowed in the rest; no third shape.
    Returns the number of problems."""
    if text is None: text = open(path).read()
    steps = NETWORK_RUN.findall(text)
    shapes = {"full": 0, "first": 0, "other": 0}
    for _, o, e, rc in steps:
        ls = sorted(mask_lines(o))
        k = "full" if ls == NETWORK_FULL and rc == "0" and not e.strip() else "first" if ls == NETWORK_FIRST and rc == "0" and not e.strip() else "other"
        shapes[k] += 1
    n = len(steps)
    bad = []
    if n < 6: bad.append("fewer than 6 runs")
    if shapes["other"]: bad.append("a run printed a third shape or a wrong exit code")
    if shapes["full"] * 2 <= n: bad.append("the four-line shape is not in most runs")
    if not quiet: print("network932: four-line shape in %d of %d runs, one-line shape in %d, other %d, %s" % (shapes["full"], n, shapes["first"], shapes["other"], "FAIL: " + "; ".join(bad) if bad else "ok"))
    return len(bad)


def network_latency(text, quiet=False):
    """Require the full shape and one first-update time of at most 10 ms per run."""
    steps = NETWORK_RUN.findall(text)
    started = re.findall(r"^--- (spawn-pn-network#\d+)$", text, re.M)
    complete = [name for name, *_ in steps]
    if len(steps) < 6 or started != complete or len(set(complete)) != len(complete):
        if not quiet:
            print("network latency: FAIL: expected at least 6 distinct, complete runs")
        return 1
    bad = 0
    for name, stdout, stderr, rc in steps:
        samples = NETWORK_TIMING.findall(stdout)
        lines = sorted(mask_lines(NETWORK_TIMING.sub("", stdout)))
        if len(samples) != 1 or lines != NETWORK_FULL or stderr.strip() or rc != "0":
            bad += 1
            if not quiet:
                print(f"{name}: FAIL: expected four output lines, one timing, empty stderr and exit 0")
            continue
        elapsed = int(samples[0])
        late = elapsed > NETWORK_LIMIT_NS
        bad += late
        if not quiet:
            print(f"{name}: {elapsed / 1_000_000:.6f} ms ({'FAIL' if late else 'ok'})")
    return bad


def network_self_test():
    def cap(shapes, rc=0, err="", timing=""):
        out = []
        for i, sh in enumerate(shapes, 1):
            body = "\n".join(NETWORK_FULL if sh == "full" else NETWORK_FIRST if sh == "first" else ["x"]) + "\n"
            out.append("--- spawn-pn-network#%d\n%s%s--- spawn-pn-network#%d stderr\n%s--- spawn-pn-network#%d exit %d\n" % (i, body, timing, i, err, i, rc))
        return "".join(out)
    def check(shapes, **kw): return network_repeats(None, True, cap(shapes, **kw))
    if check(["full"] * 10 + ["first"] * 2): sys.exit("self-test: the Mac's own distribution (10 of 12) was refused")
    if not check(["first"] * 12): sys.exit("self-test: twelve one-line runs were accepted")
    if not check(["full"] * 5 + ["first"] * 7): sys.exit("self-test: the four-line shape in a minority of runs was accepted")
    if not check(["full"] * 6 + ["first"] * 6): sys.exit("self-test: the four-line shape in exactly half of the runs was accepted")
    if not check(["full"] * 11 + ["other"]): sys.exit("self-test: a third shape was accepted")
    if not check(["full"] * 4): sys.exit("self-test: fewer than 6 runs were accepted")
    if not check(["full"] * 12, rc=1): sys.exit("self-test: a non-zero exit code was accepted")
    if not check(["full"] * 12, err="boom\n"): sys.exit("self-test: stderr output was accepted")
    full = ["full"] * 6
    edge = "NWPathMonitor update ns: 10000000\n"
    timed = cap(full, timing=edge)
    if network_latency(timed, True): sys.exit("self-test: the 10 ms limit was refused")
    for label, rejected in (
        ("one late update", timed.replace("10000000", "10000001", 1)),
        ("missing timing", timed.replace(edge, "", 1)),
        ("duplicate timing", timed.replace(edge, edge * 2, 1)),
        ("malformed timing", timed.replace("10000000", "-1", 1)),
        ("incomplete capture", timed + "--- spawn-pn-network#7\n"),
        ("duplicate run", timed + timed),
        ("partial shape", cap(["first"] + full[1:], timing=edge)),
        ("non-zero exit", cap(full, rc=1, timing=edge)),
        ("stderr output", cap(full, err="boom\n", timing=edge)),
    ):
        if not network_latency(rejected, True): sys.exit(f"self-test: {label} was accepted")


def main(a):
    if a == ["--self-test"]: return self_test()
    if len(a) == 2 and a[0] == "--network-repeats": sys.exit(1 if network_repeats(a[1]) else 0)
    if len(a) == 2 and a[0] == "--network-latency":
        with open(a[1]) as capture:
            sys.exit(1 if network_latency(capture.read()) else 0)
    if len(a) == 2 and a[0] == "--evidence": return evidence(a[1])
    if len(a) != 2: sys.exit(__doc__)
    sys.exit(1 if compare(open(a[0]).read(), open(a[1]).read()) else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
