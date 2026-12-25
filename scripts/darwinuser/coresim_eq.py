#!/usr/bin/env python3
"""10.INIX-663: compare a Linux run of scripts/darwinuser/coresim663.sh with the Mac oracle capture of scripts/darwinuser/oracle663.sh,
step by step: stdout, stderr and exit code of every simctl call, and the device files CoreSimulator writes.

  python3 -I scripts/darwinuser/coresim_eq.py ORACLE OURS [--refused NAME,...]

Before comparing, both sides are masked for what differs from run to run or from host to host and nowhere else: UDIDs and other UUIDs,
process IDs in `launch` output, dates in bootstatus, the work and device-set directories, and the host-only lines listed in MASKED below.
A step in REFUSED is reported as REFUSED and not compared (docs/research/inix-663-coresimulator.md says why for each). Prints one line per
step (EQ, DIFF, MISSING, REFUSED) and a summary; exits 1 when a step that is not refused differs or is missing."""
import re, sys

UUID = re.compile(r"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}")
SET = re.compile(r"\S*?/CoreSimulator/Devices/")
WORK = re.compile(r"(/private)?/var/folders/[^\s'\"]*?/tmp\.[A-Za-z0-9]+|/var/tmp/inix-663-coresim\.[A-Za-z0-9]+")
DATE = re.compile(r"\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4}\]")
ELAPSED = re.compile(r"Elapsed=\d\d:\d\d")
PID = re.compile(r"^(\S+): \d+$", re.M)
# values that are per boot, per process or per host on both sides
VOLATILE = [(re.compile(r"com\.apple\.launchd\.[A-Za-z0-9]{10}"), "com.apple.launchd.<L>"),   # launchd_sim's socket directories
            (re.compile(r"SIMULATOR_BOOT_TIME=\d+"), "SIMULATOR_BOOT_TIME=<T>"),
            (re.compile(r"oneshot\.0x[0-9a-f]+\."), "oneshot.<N>."),                           # launchd's one-shot job counter
            (re.compile(r"(UIKitApplication:\S+?)\[[0-9a-f]{4}\]"), r"\1[<H>]"),
            (re.compile(r'"(dataPathSize|logPathSize)": \d+'), r'"\1": <N>'),              # bytes on disk: the Mac's seeded data
            (re.compile(r'"lastUsedAt": "[^"]*"'), '"lastUsedAt": "<DATE>"'),
            (re.compile(r"installd\.staging/temp\.[A-Za-z0-9_]+"), "installd.staging/temp.<X>"),
            # refused: the guest libxpc sets 0x2 without launchd_sim (10.INIX-660); docs/research/inix-663-coresimulator.md
            (re.compile(r"XPC_FLAGS=0x[0-9a-f]+"), "XPC_FLAGS=<F>")]
# lines only the Linux side has, on purpose: CFPreferences works without cfprefsd only with this set (4.INIX-616)
MASKED = re.compile(r"^\S+: env __CFPREFERENCES_AVOID_DAEMON=1\n?", re.M)
# steps compared on their exit code and stderr only: their stdout is the host (HOST section) or holds values only the Mac has
EXIT_ONLY = {"list-runtimes"}
# steps whose stdout is compared on its first N lines only: iosurf's IOKit registry lines; its IOSurface lines are refused
PREFIX = {"iosurf": 8}
# docs/research/inix-663-coresimulator.md, "Refused", says why for each
DEFAULT_REFUSED = ["bootstatus", "ioslab-alive", "device tree", "installed tree"]


def sections(text):
    """{name: text} for every "--- NAME" block and every "=== INIX-663 NAME" block of a capture."""
    out, name, buf = {}, None, []
    for line in text.splitlines():
        m = re.match(r"^(?:\S+\s+)?(=== INIX-663 \S+|--- .+)$", line) if ("=== INIX-663" in line or line.startswith("--- ")) else None
        if m:
            if name is not None: out[name] = "\n".join(buf)
            name, buf = m.group(1), []
            continue
        if name is not None: buf.append(line)
    if name is not None: out[name] = "\n".join(buf)
    return out


def strip_log(text):
    """A GitHub Actions log has "JOB\\tSTEP\\tTIMESTAMP " before every line; keep what follows, from the first marker to the end one."""
    lines = []
    for l in text.splitlines():
        p = l.split("\t")
        if len(p) >= 3: l = p[2]
        l = re.sub(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z ", "", l)
        lines.append(l)
    t = "\n".join(lines)
    a = t.find("=== INIX-663 HOST")
    return t[a:] if a >= 0 else t


HOSTS = []  # (literal, replacement): the host's home, runtime bundle and /Library/Developer of each capture, set by main()


def host_paths(text):
    """The paths a capture's spawned process reports for the host's home, the runtime bundle and /Library/Developer."""
    out = []
    m = re.search(r"env SIMULATOR_HOST_HOME=(.+)", text)
    if m: out.append((m.group(1), "<HOME>"))
    m = re.search(r"env SIMULATOR_ROOT=(.+)/Contents/Resources/RuntimeRoot$", text, re.M)
    if m: out.append((m.group(1), "<RUNTIME>"))
    m = re.search(r"env SIMULATOR_FRAMEBUFFER_FRAMEWORK=(.*)/Library/Developer/PrivateFrameworks/", text)
    if m and m.group(1): out.append((m.group(1) + "/Library/Developer/", "/Library/Developer/"))
    return out


def mask(s, hosts=()):
    for a, b in hosts: s = s.replace(a, b)
    s = MASKED.sub("", s)
    for r, t in VOLATILE: s = r.sub(t, s)
    s = SET.sub("<SET>/", s)
    s = WORK.sub("<W>", s)
    s = UUID.sub("<UUID>", s)
    s = DATE.sub("[<DATE>]", s)
    s = ELAPSED.sub("Elapsed=<T>", s)
    s = PID.sub(r"\1: <PID>", s)
    return s.rstrip("\n")


def steps(sec):
    names = []
    for k in sec:
        if k.startswith("--- ") and k.endswith(" stderr"): names.append(k[4:-7])
    out = {}
    for n in names:
        ex = [k for k in sec if k.startswith("--- %s exit " % n)]
        out[n] = (sec.get("--- " + n, ""), sec.get("--- %s stderr" % n, ""), ex[0].rsplit(" ", 1)[1] if ex else "?")
    return out


def show(tag, x, y):
    """The first differing lines of X (Mac) and Y (Linux)."""
    xl, yl = x.split("\n"), y.split("\n")
    i = 0
    while i < min(len(xl), len(yl)) and xl[i] == yl[i]: i += 1
    print("    %s (from line %d)\n      mac:   %r\n      linux: %r" % (tag, i + 1, "\n".join(xl[i:i + 4])[:600], "\n".join(yl[i:i + 4])[:600]))


def main(argv):
    if len(argv) < 2: sys.exit(__doc__)
    refused = set(DEFAULT_REFUSED)
    if "--refused" in argv:
        i = argv.index("--refused"); refused |= set(argv[i + 1].split(",")); argv = argv[:i] + argv[i + 2:]
    ta, tb = strip_log(open(argv[0]).read()), strip_log(open(argv[1]).read())
    ha, hb = host_paths(ta), host_paths(tb)
    a, b = sections(ta), sections(tb)
    sa, sb = steps(a), steps(b)
    bad = 0; counts = {}
    for n in sa:
        if n in refused: r = "REFUSED"
        elif n not in sb: r = "MISSING"
        else:
            (o1, e1, x1), (o2, e2, x2) = sa[n], sb[n]
            if n in PREFIX:   # the rest of the step, its stderr and exit code are refused
                o1, o2 = ("\n".join(o.split("\n")[:PREFIX[n]]) for o in (o1, o2)); e1 = e2 = ""; x2 = x1
            same = x1 == x2 and mask(e1, ha) == mask(e2, hb) and (n in EXIT_ONLY or mask(o1, ha) == mask(o2, hb))
            r = "EQ" if same else "DIFF"
        counts[r] = counts.get(r, 0) + 1
        if r in ("DIFF", "MISSING"): bad += 1
        print("%-8s %s%s" % (r, n, " (first %d lines; the rest refused)" % PREFIX[n] if n in PREFIX and r != "REFUSED" else ""))
        if r == "DIFF":
            for tag, x, y in (("exit", x1, x2), ("stderr", mask(e1, ha), mask(e2, hb)), ("stdout", mask(o1, ha), mask(o2, hb))):
                if x != y and not (tag == "stdout" and n in EXIT_ONLY): show(tag, x, y)
    for k in ("--- device tree", "--- installed tree"):
        if k in a:
            if k[4:] in refused: r = "REFUSED"
            else: r = "EQ" if k in b and mask(a[k], ha) == mask(b[k], hb) else "DIFF"
            counts[r] = counts.get(r, 0) + 1
            print("%-8s %s" % (r, k[4:]))
            if r == "DIFF": bad += 1; show("files", mask(a[k], ha), mask(b.get(k, ""), hb))
    print("summary: " + ", ".join("%s %d" % kv for kv in sorted(counts.items())))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
