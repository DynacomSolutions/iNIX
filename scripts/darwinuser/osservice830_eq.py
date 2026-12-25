#!/usr/bin/env python3
"""14.INIX-830: compare the Mac's osservice830.sh record with the Linux lane's (osservice830_linux.sh).

  python3 -I scripts/darwinuser/osservice830_eq.py MAC.txt [MAC.txt...] LINUX.txt   (the Mac records' daemons together: each run has one)

For each probe daemon both sides ran (dev.inix.osprobe830.mach: its Mach service not checked in; .checkin: checked in first): RunningBoard's
view of the daemon's own process (currentProcess, handle, identity osservice<label>, every LASSProperties4RB property) and launchd's 0x2c8
reply (keys, types and values). Paths (the probe and its plist), pids and xpc addresses are normalised. On Linux: no crash. Exits 1 on any
DIFF, or when the Linux record has no probe daemon. Linux only: the .huge daemon (301 endpoints) gets {error: 12}, logged.
14.INIX-838: the .events daemon's event streams (events838.py). Binding by default once lshost serves event-stream registration (0x40000325
with flags 0x10). Set OSS830_EVENTS_BINDING=0 to make it report-only.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I: the script's folder is not on the path
import events838

# 14.INIX-838: True now that lshost serves event-stream registration (0x40000325 flags 0x10).
EVENTS_BINDING = os.environ.get("OSS830_EVENTS_BINDING", "1") != "0"


def lines(path):
    t = open(path, errors="replace").read()
    i, j = t.find("===== OSS830 BEGIN ====="), t.find("===== OSS830 END =====")
    return t[i:j].splitlines() if i >= 0 else []


def norm(s):
    s = re.sub(r"0x[0-9a-f]{6,}", "ADDR", s)
    s = re.sub(r"[^ \"]*/(osprobe|dev\.inix\.osprobe830\.\w+\.plist)\b", r"DIR/\1", s)
    s = re.sub(r"(osservice<[^>]+>):\d+", r"\1:PID", s)
    s = re.sub(r'("XPCExtensionPID" => <int64: ADDR>: )\d+', r"\1PID", s)
    return s


def xpc_items(desc):
    """the (key, type, value) items of an xpc description, in order of key, nested dictionaries flattened"""
    return sorted(re.findall(r'"([A-Za-z-]+)" => <(\w+)(?:: ADDR>)?(?:: ([^ ]+)| \{ string cache = ADDR, length = \d+, contents = ("[^"]*"))?', desc))


def facts(ls):
    """{daemon label: {fact: value}}: "prop NAME" and "wire 0x2c8" take two words, the others one"""
    f = {}
    for l in ls:
        m = re.match(r"^osp: (dev\.inix\.osprobe830\.\w+) (.*)$", l)
        if not m:
            continue
        lab, rest = m.groups()
        w = rest.split(" ", 2)
        n = 2 if w[0] in ("prop", "wire") and len(w) > 1 else 1
        k, v = " ".join(w[:n]), " ".join(w[n:])
        f.setdefault(lab, {})[k] = norm(v)
    return f


def main(macs, lin):
    A, B = {}, facts(lines(lin))
    for m in macs:
        for d, v in facts(lines(m)).items(): A.setdefault(d, v)
    diff = eq = info = 0

    def out(ok, name, msg="", binding=True):
        nonlocal diff, eq, info
        if not ok and not binding:  # report-only: shown, not counted as a DIFF
            print("INFO  %s (report-only, not binding): %s" % (name, msg))
            info += 1
            return
        print("%-5s %s%s" % ("EQ" if ok else "DIFF", name, "" if ok else ": " + msg))
        if ok: eq += 1
        else: diff += 1

    ll = lines(lin)
    out("crashes 0" in ll, "no crash on Linux", next((l for l in ll if l.startswith("crashes")), "crashes ?"))
    both = [d for d in A if d in B]
    if not both:
        out(False, "probe daemons", "Mac %s, Linux %s" % (sorted(A), sorted(B)))
    for d in both:
        bd = EVENTS_BINDING or d != events838.PROBE  # 14.INIX-838: the events daemon's endpoint lists carry the streams: report-only for now
        for k in A[d]:
            a, b = A[d][k], B[d].get(k, "(missing)")
            if k == "wire 0x2c8":
                ia, ib = xpc_items(a), xpc_items(b)
                out(ia == ib and a.startswith("rc 0") == b.startswith("rc 0"), "%s %s" % (d, k), "%r vs %r" % (sorted(set(ia) ^ set(ib)), b[:80]), bd)
            elif k == "prop endpoints":
                out(xpc_items(a) == xpc_items(b), "%s %s" % (d, k), "%r" % sorted(set(xpc_items(a)) ^ set(xpc_items(b))), bd)
            elif k == "self":
                continue
            else:
                out(a == b, "%s %s" % (d, k), "%r vs %r" % (a[:200], b[:200]), bd)
    for d in A:
        if d not in B:
            print("SKIP  %s: the Mac only" % d)
    # launchd's 0x2cf look-up by label, by a caller without the entitlement (oracle 43597292787): a probe daemon's own label while it runs,
    # and its label after it has exited (still loaded), both {error: 144}; a label never loaded {error: 113}. The Mac's look-ups after
    # bootout (113) have no Linux counterpart: the lane does not boot jobs out.
    def lookups(ls):
        r, sec = {}, ""
        for l in ls:
            if l.startswith("== "): sec = l
            m = re.match(r'^osp: label (\S+) wire 0x2cf rc (\d+) reply .*"error" => <int64: (?:0x[0-9a-f]+|ADDR)>: (\d+)', l)
            if m and "bootout" not in sec:
                r.setdefault(m.group(1), set()).add(m.group(3))
        return r
    ma, la = {}, lookups(ll)
    for m in macs:
        for k, v in lookups(lines(m)).items(): ma.setdefault(k, set()).update(v)
    for k in sorted(set(ma) & set(la)):
        out(ma[k] == la[k], "0x2cf label %s" % k, "Mac %s, Linux %s" % (sorted(ma[k]), sorted(la[k])))
    # 14.INIX-838: the events probe (osprobe -e): its event streams listed as the Mac lists them: a stream with a handler Active, a plist
    # stream without one not, a run-time stream (no LaunchEvents entry) listed with NeedsActivation false. Checked on Linux against the
    # Mac's rule (events838.py), and as a whole against the Mac's record when that has the probe
    ev = B.get(events838.PROBE)
    if ev is not None:
        bad = events838.check_probe(ev.get("wire 0x2c8", ""))
        out(not bad, "%s event streams as the Mac lists them" % events838.PROBE, "; ".join(bad), EVENTS_BINDING)
    # Linux only: a daemon whose reply is larger than lshost's 64 KB gets {error: 12} (logged), and lshost goes on
    h = B.get("dev.inix.osprobe830.huge")
    if h is not None:
        wire = h.get("wire 0x2c8", "")
        logged = any("reply to 0x400002c8 does not fit" in l and "error 12" in l for l in ll)
        out(wire.startswith("rc 0") and '"error" => <int64: ADDR>: 12' in wire and logged, "dev.inix.osprobe830.huge 0x2c8 over 64 KB: error 12, logged",
            "%r logged %s" % (wire[:120], logged))
    # an on-demand job, started as runningboardd starts InputUI (Mac oracle 43675922611): 0x3ed {job-handle}; 0x3f1 attrs before the start
    # with XPCExtensionPID 0; 0x3ee starts it (job-state 1 and its pid); 0x3e9 hands a monitor; lshost logs the start
    od = [l for l in ll if l.startswith("osp: start dev.inix.osprobe830.ondemand ")]
    if od:
        g = lambda r: next((l for l in od if " %s " % r in l), "")
        ok = ("handle yes" in g("0x3ed") and "XPCExtensionPID 0 " in g("0x3f1") and re.search(r"job-state 1 pid [1-9]", g("0x3ee"))
              and "monitor yes" in g("0x3e9") and any("loaded job dev.inix.osprobe830.ondemand started" in l for l in ll))
        out(bool(ok), "on-demand job: 0x3ed handle, 0x3f1 XPCExtensionPID 0, 0x3ee starts it, 0x3e9 monitor", "; ".join(od)[:300])
    # a loaded job's MachServices: a client's look-up and message before the job runs start it (demand launch, inferred), its check-in gets
    # the receive right and the message; and lshost ends what it spawned (the job ignores SIGTERM: SIGKILL), nothing left
    if any(l.startswith("== ms830") for l in ll):
        has = lambda t: any(t in l for l in ll)
        out(has("ms830: client look-up dev.inix.ms830.svc kr 0x0") and has("ms830: client send kr 0x0") and has("demand launch of dev.inix.ms830.svc")
            and has("ms830: serve check-in dev.inix.ms830.svc kr 0x0") and has("ms830: serve receive kr 0x0 id 830"),
            "loaded job's MachServices: look-up, demand launch, check-in, message", "; ".join(l for l in ll if "ms830" in l)[:300])
        out(has("== left after sim-launch: 0") and has("still up after SIGTERM: SIGKILL"), "lshost ends its spawned jobs (SIGTERM, then SIGKILL)",
            next((l for l in ll if l.startswith("== left")), "?"))
    print("osservice830: %d EQ, %d DIFF%s" % (eq, diff, ", %d INFO (events, report-only)" % info if info else ""))
    return 1 if diff or not both else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:-1], sys.argv[-1]))
