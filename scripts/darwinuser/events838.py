#!/usr/bin/env python3
"""14.INIX-838: the event streams in launchd's 0x2c8 attrs, as the Mac lists them, and the check of lshost's list against that.

  python3 -I scripts/darwinuser/events838.py --selftest [MAC_RECORD]      (default: the inix-830 record 43642805594, the Mac's 0x2c8 replies)

The Mac's rule (every daemon of that record): an endpoint with XPCServiceEndpointEvent true is one event stream. A stream from the plist's
LaunchEvents has NeedsActivation true, and Active true once the daemon has set a handler for it (xpc_set_event_stream_handler). A stream
the daemon sets a handler for that the plist does not list (a run-time one: com.apple.xpc.activity, com.apple.bg.system.task, ...) is
listed too, with NeedsActivation false and Active true. lshost (82978c704) listed the plist's streams only, all with Active false.
osservice830_eq.py applies check_probe to the `events` probe daemon of the lane (fixtures/osprobe.m -e): the Mac record of that daemon is
compared too, once the Mac run (osservice830.sh) has one."""
import ast
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MAC = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-830", "mac-oracle-op-43642805594.txt")
PROBE = "dev.inix.osprobe830.events"
# the probe's streams (osservice830.sh and osservice830_linux.sh): its plist has LaunchEvents for the first two, its handlers are for the
# first and the last. name: (Active, NeedsActivation); Event is true for all
EXPECT = {"com.apple.notifyd.matching": (True, True), "com.apple.distnoted.matching": (False, True), "com.apple.xpc.activity": (True, False)}


def endpoints(desc):
    """[(name, active, needs, event)] of the endpoint dictionaries in an xpc description (the probe's `wire 0x2c8` or `prop endpoints` text)"""
    out = []
    for seg in re.split(r"\d+: <dictionary: [^>]*> \{", desc)[1:]:
        g = lambda k: re.search(r'"%s" => <bool: [^>]*>: (true|false)' % k, seg)
        n = re.search(r'"XPCServiceEndpointName" => <string: [^>]*> \{[^}]*contents = "([^"]*)"', seg)
        a, nd, ev = g("XPCServiceEndpointActive"), g("XPCServiceEndpointNeedsActivation"), g("XPCServiceEndpointEvent")
        if n and a and nd and ev:
            out.append((n.group(1), a.group(1) == "true", nd.group(1) == "true", ev.group(1) == "true"))
    return out


def check_probe(desc):
    """the problems (strings) in the event streams of the events probe's 0x2c8 reply; none when they are the Mac's"""
    es = [e for e in endpoints(desc) if e[3]]
    got = {n: (a, nd) for n, a, nd, _ in es}
    bad = []
    for n, want in EXPECT.items():
        if n not in got:
            bad.append("%s: not listed (the Mac lists it Active %s, NeedsActivation %s)" % (n, str(want[0]).lower(), str(want[1]).lower()))
        elif got[n] != want:
            bad.append("%s: Active %s, NeedsActivation %s (the Mac: %s, %s)" % (n, str(got[n][0]).lower(), str(got[n][1]).lower(),
                                                                            str(want[0]).lower(), str(want[1]).lower()))
    bad += ["%s: a stream the probe has no plist entry or handler for" % n for n in got if n not in EXPECT]
    return bad


def mac_streams(path=MAC):
    """{daemon label: [(stream, active, needs)]} from the Mac record's 0x2c8 replies (python reprs of the decoded reply)"""
    r = {}
    for l in open(path, errors="replace"):
        m = re.search(r"0x2c8 \{'pid': \d+\} -> (\{.*\})\s*$", l)
        if not m:
            continue
        a = ast.literal_eval(m.group(1)).get("attrs", {})
        ev = [(e["XPCServiceEndpointName"], bool(e["XPCServiceEndpointActive"]), bool(e["XPCServiceEndpointNeedsActivation"]))
              for e in a.get("XPCServiceEndpoints", []) if e.get("XPCServiceEndpointEvent")]
        if a.get("label") and a["label"] not in r:
            r[a["label"]] = ev
    return r


def wire(rows):
    """an xpc description of a reply with these endpoints (name, active, needs, event), in the shape the probe prints"""
    b = lambda v: "true" if v else "false"
    eps = " ".join('%d: <dictionary: 0x1> { count = 5, transaction: 0, voucher = 0x0, contents = "XPCServiceEndpointActive" => <bool: 0x2>: %s '
                   '"XPCServiceEndpointNonLaunching" => <bool: 0x2>: false "XPCServiceEndpointNeedsActivation" => <bool: 0x2>: %s '
                   '"XPCServiceEndpointName" => <string: 0x3> { string cache = 0x0, length = %d, contents = "%s" } '
                   '"XPCServiceEndpointEvent" => <bool: 0x2>: %s }' % (i, b(a), b(n), len(nm), nm, b(e)) for i, (nm, a, n, e) in enumerate(rows))
    return '"attrs" => <dictionary: 0x4> { "XPCServiceEndpoints" => <array: 0x5> { count = %d, contents = %s } }' % (len(rows), eps)


def selftest(path=MAC):
    fails = []
    ms = mac_streams(path)
    ev = [(d, s) for d, v in ms.items() for s in v]
    if len(ms) < 10 or len(ev) < 40:
        fails.append("Mac record: %d daemons, %d event streams (expected the daemons of oracle 43642805594: 33, 93)" % (len(ms), len(ev)))
    # the Mac's rule: a stream the plist does not list (NeedsActivation false) is Active; a handled plist stream is Active; some are not
    fails += ["Mac %s: run-time stream %s is not Active" % (d, s[0]) for d, s in ev if not s[2] and not s[1]]
    if not any(s[1] and s[2] for _, s in ev) or not any(not s[1] and s[2] for _, s in ev) or not any(not s[2] for _, s in ev):
        fails.append("Mac record: lacks one of: handled plist stream, unhandled plist stream, run-time stream")
    # the three daemons the board row names: run-time streams the plist does not list
    rt = {d: sorted(s[0] for s in v if not s[2]) for d, v in ms.items()}
    for d, names in (("com.apple.syncdefaultsd", ["com.apple.bg.system.task", "com.apple.xpc.activity"]),):
        if rt.get(d) != names:
            fails.append("Mac %s: run-time streams %r, expected %r" % (d, rt.get(d), names))
    # the Mac's own shape for the probe passes; lshost as of 82978c704 (plist streams only, all Active false) fails on two streams
    mac_like = wire([(n, a, nd, True) for n, (a, nd) in EXPECT.items()])
    if check_probe(mac_like):
        fails.append("the Mac's shape is reported as wrong: %r" % check_probe(mac_like))
    old = wire([("dev.inix.osprobe830.events", False, True, False), ("com.apple.notifyd.matching", False, True, True),
                ("com.apple.distnoted.matching", False, True, True)])
    bad = check_probe(old)
    if len(bad) != 2 or not any("notifyd.matching" in b and "Active false" in b for b in bad) or not any("xpc.activity: not listed" in b for b in bad):
        fails.append("lshost as of 82978c704 should differ on notifyd.matching (Active) and xpc.activity (missing): %r" % bad)
    extra = wire([(n, a, nd, True) for n, (a, nd) in EXPECT.items()] + [("com.apple.unexpected", True, False, True)])
    bad_extra = check_probe(extra)
    if len(bad_extra) != 1 or "com.apple.unexpected" not in bad_extra[0]:
        fails.append("unexpected stream should be rejected: %r" % bad_extra)
    wrong_needs = wire([("com.apple.notifyd.matching", True, True, True), ("com.apple.distnoted.matching", False, True, True),
                        ("com.apple.xpc.activity", True, True, True)])
    bad_needs = check_probe(wrong_needs)
    if len(bad_needs) != 1 or "xpc.activity" not in bad_needs[0]:
        fails.append("run-time stream with NeedsActivation true should be rejected: %r" % bad_needs)
    for f in fails:
        print("FAIL", f)
    print("events838 selftest: %d daemons, %d Mac event streams, %d FAIL" % (len(ms), len(ev), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        sys.exit(selftest(*sys.argv[2:3]))
    print(__doc__)
    sys.exit(2)
