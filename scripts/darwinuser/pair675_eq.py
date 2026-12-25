#!/usr/bin/env python3
"""10.INIX-675: compare a Linux capture of scripts/darwinuser/pair675.sh (simctl.py, no Mac) with the Mac oracle's capture of the same
script (scripts/darwinuser/oracle675.sh, workflow xctest-oracle.yml, runner xcode27), step by step.

  python3 -I scripts/darwinuser/pair675_eq.py MAC OURS
  python3 -I scripts/darwinuser/pair675_eq.py --self-test

Masked, and nothing else: each UUID the lane names on an `id NAME UUID` line becomes <NAME> (so a pair state that names the wrong watch
is caught); other UUIDs, PIDs after "BUNDLE_ID: ", times, and the host directory of the device set. Each step compares its exit code,
its masked stdout (a `list -j pairs` step as JSON, keys sorted after masking) and its masked stderr. A step in REFUSED is printed as REFUSED when it differs and is not counted
(docs/research/inix-675-watch-pairing.md, "Refused"); the exit code is 1 when any other step differs or is missing."""
import json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); ART = REPO + "/docs/research/artifacts/inix-675"
EXIT_ONLY = {"boot-phone", "boot-watch", "bootstatus-phone", "bootstatus-watch", "boot-pair", "install-lab", "uninstall-lab", "shutdown-watch", "shutdown-phone",
             "delete-paired-watch", "delete-paired-phone", "delete"}
REFUSED = {
    "launch-lab": "the WatchLab launch needs LaunchServices registration in the simulator (10.INIX-694): WatchKit aborts 'Unexpected app "
                  "type 0. Can't launch. currentBundleRecord: (null)' (artifacts/inix-690)",
    "terminate-lab": "follows the refused launch (10.INIX-694)",
    "pair-activate-booted": "the Mac gives no answer within 60 s with the phone booted (runs 42087004564, 42090078409); simctl.py makes the "
                            "state change the Mac made and refuses instead of imitating a hang (the listings after it are compared)",
    "pair-activate-active": "as pair-activate-booted",
}
UUID = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")


def steps(text):
    """{name: (stdout, stderr, exit)} for every `step` of a capture."""
    out, cur, buf, part = {}, None, [], {}
    for line in text.splitlines():
        m = re.match(r"^--- (\S+?)( stderr| exit (\d+))?$", line)
        if m and (cur is None or m.group(1) == cur or not m.group(2)):
            if m.group(3) is not None:
                part["err"] = "\n".join(buf); out[cur] = (part.get("out", ""), part["err"], int(m.group(3))); cur, buf, part = None, [], {}
            elif m.group(2): part["out"] = "\n".join(buf); buf = []
            else: cur, buf, part = m.group(1), [], {}
            continue
        if cur is not None: buf.append(line)
    # the device_set.plist records the lane prints after "--- device-set pairs" (the keys, then each pair's record)
    m = re.search(r"^--- device-set pairs\n(.*?)(?=^--- )", text, re.M | re.S)
    if m: out["device-set"] = (m.group(1).rstrip("\n"), "", 0)
    return out


def section(text):
    m = re.search(r"^=== INIX-675 HOST$(.*?)^=== INIX-675 (END|NO-RUNTIME)$", text, re.M | re.S)
    if not m: sys.exit("no INIX-675 section")
    return m.group(1)


def masker(sec):
    names = {u.upper(): n for n, u in re.findall(r"^id (\w+) (\S+)$", sec, re.M) if UUID.fullmatch(u)}
    def mask(s):
        s = re.sub(r"\S*/Devices/(?=[0-9A-Fa-f]{8}-|device_set)", "<DEVICES>/", s)
        s = UUID.sub(lambda m: "<%s>" % names.get(m.group(0).upper(), "UUID"), s)
        s = re.sub(r"^(\S+): \d+$", r"\1: <PID>", s, flags=re.M)
        s = re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d( [+-]\d{4})?", "<TIME>", s)
        s = re.sub(r"Elapsed=\d\d:\d\d", "Elapsed=<T>", s)
        return s
    return mask


def view(name, st, mask):
    o, e, rc = st
    if name in EXIT_ONLY: return rc, [], []
    if name.endswith("-json"):  # the lane sorts the pairs by UUID, which differ run to run: compared as JSON in the order of their masked names
        try: return rc, json.dumps(json.loads(mask(o)), indent=1, sort_keys=True).splitlines(), mask(e).splitlines()
        except ValueError: pass
    return rc, mask(o).splitlines(), mask(e).splitlines()


def compare(mac_text, ours_text, quiet=False):
    ms, os_ = section(mac_text), section(ours_text)
    m, s = steps(ms), steps(os_); mm, om = masker(ms), masker(os_); bad = eq = ref = 0
    pr = (lambda *a: None) if quiet else print
    for name in m:
        a = view(name, m[name], mm)
        b = view(name, s[name], om) if name in s else None
        ok = a == b
        if not ok and name in REFUSED: ref += 1; pr("%-30s REFUSED  %s" % (name, REFUSED[name])); continue
        bad += not ok; eq += ok
        detail = ""
        if not ok:
            if b is None: detail = "missing"
            elif a[0] != b[0]: detail = "exit mac %r ours %r" % (a[0], b[0])
            else:
                d = [("mac", x) for x in a[1] + a[2] if x not in b[1] + b[2]][:3] + [("ours", x) for x in b[1] + b[2] if x not in a[1] + a[2]][:3]
                detail = "; ".join("%s %r" % x for x in d) or "order"
        pr("%-30s %s%s" % (name, "EQ" if ok else "DIFF", "  " + detail if detail else ""))
    for name in s:
        if name not in m: pr("%-30s EXTRA (not in the Mac capture)" % name)
    pr("pair675: %d EQ, %d refused, %s" % (eq, ref, "ok" if not bad else "%d differ" % bad))
    return bad


def self_test():
    """The Mac capture compared with itself is equal; a wrong exit code, a pair state naming the wrong watch and a missing step are
    caught; a refused step is not counted."""
    mac = open(ART + "/mac-oracle675.txt").read()
    if compare(mac, mac, True): sys.exit("self-test: the Mac capture differs from itself")
    if not compare(mac, mac.replace("--- pair exit 0", "--- pair exit 1"), True): sys.exit("self-test: a wrong exit code was not caught")
    ids = dict(re.findall(r"^id (\w+) (\S+)$", section(mac), re.M))
    sec = section(mac); pb = steps(sec)["pairs-one"][0]
    swapped = mac.replace(sec, sec.replace(pb, pb.replace(ids["WATCH"], ids["WATCH2"])))
    if not compare(mac, swapped, True): sys.exit("self-test: a pair naming the wrong watch was not caught")
    if not compare(mac, re.sub(r"--- unpair\n.*?--- unpair exit \d+\n", "", mac, flags=re.S), True): sys.exit("self-test: a missing step was not caught")
    lab = re.search(r"--- launch-lab exit (\d+)", mac).group(1)
    if compare(mac, mac.replace("--- launch-lab exit %s" % lab, "--- launch-lab exit 99"), True): sys.exit("self-test: a refused step was counted")
    print("self-test ok")


def main(a):
    if a == ["--self-test"]: return self_test()
    if len(a) != 2: sys.exit(__doc__)
    sys.exit(1 if compare(open(a[0]).read(), open(a[1]).read()) else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
