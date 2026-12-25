#!/usr/bin/env python3
"""10.INIX-674: compare a Linux capture of scripts/darwinuser/wv674.sh (under dxrun, no Mac) with the Mac oracle's capture of the same
script (scripts/darwinuser/oracle674.sh, workflow xctest-oracle.yml, runner xcode27), step by step, for watchOS or visionOS.

  python3 -I scripts/darwinuser/wv674_eq.py PLATFORM MAC OURS     # PLATFORM watchos or xros; MAC holds both platforms' sections
  python3 -I scripts/darwinuser/wv674_eq.py --self-test

Masked, and nothing else: UDIDs and other UUIDs, PIDs after "BUNDLE_ID: ", times and durations, the host directory that holds the device
set (the Mac's ~/Library/Developer/CoreSimulator/Devices, the Linux INIX_CORESIM_HOME), the runtime root's host path, the launchd
socket directory names and SIMULATOR_BOOT_TIME and the instance tag of a UIKitApplication service name. Each step compares its exit code and its masked stdout; the XCTest steps compare the
test lines of stdout and stderr (Test Suite, Test Case, Executed, the error line, probe lines, and the Swift Testing lines sorted).
A step whose name is in REFUSED for the platform is printed as REFUSED when it differs and not counted
(docs/research/inix-674-watch-vision-runtime.md, "Refused"); the exit code is 1 when any other step differs."""
import os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); ART = REPO + "/docs/research/artifacts/inix-674"
EXIT_ONLY = {"boot", "bootstatus", "install-probe", "uninstall-lab", "uninstall-probe", "container-after-uninstall", "terminate-lab",
             "shutdown", "delete", "device-dir-after-delete", "create"}
XCTEST = re.compile(r"^(Test Suite |Test Case |\s+Executed |.*: error: |probe: |[\u25c7\u21b3\u2714\u2718] )")
REFUSED = {
    # 10.INIX-690: dxrun now gets WatchLab past SwiftUI's first thread-local read (inix-690-watchos-swiftui-launch.md); it then stops in WatchKit
    "watchos": {"launch-lab": "WatchKit aborts: 'Unexpected app type 0. Can't launch. currentBundleRecord: (null)'; LaunchServices has no "
                              "record of the app: the runtime's lsd, installd and containermanagerd now run under dxrun (opt-in, "
                              "INIX_SIM_LAUNCHD=1), but lsd never finishes its first database, so the app cannot be registered "
                              "(inix-694-launchservices-registration.md)",
                "lab-alive": "follows the refused launch; the check lists launchd's jobs (spawn launchctl list), which the stand-in does not serve",
                "terminate-lab": "follows the refused launch"},
    "xros": {"launch-probe": "no oracle: on the Mac VM every visionOS launch fails, SurfBoard crashes (exit 5, 10.INIX-485)",
             "launch-lab": "no oracle: as launch-probe; on Linux VisionLab starts and is still running at terminate",
             "terminate-lab": "no oracle: follows the launch the Mac VM cannot do"},
}
# 10.INIX-695: steps the Linux capture has and the Mac capture (run 41918693372) lacks. Not counted; each is set beside the same step of
# the other platform's Mac section (the same Linux-built test sources), with the line that names the platform left out. That is a proxy,
# not an oracle: the visionOS lines are only claimed once a Mac run of wv674.sh xros records them.
NO_ORACLE = {
    "xros": {"xctest-unittests": "watchos", "xctest-swifttests": "watchos"},
    "watchos": {},
}
PLATFORM_LINE = re.compile(r"^\u21b3 Target Platform: ")
# steps whose exit code alone is refused; their lines are still compared
EXIT_REFUSED = {
    "watchos": {},
    "xros": {},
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
    return out


def section(text, plat):
    """The lines of one platform's run in a capture (between its HOST and END markers)."""
    m = re.search(r"^=== INIX-674 %s HOST$(.*?)^=== INIX-674 %s (END|NO-RUNTIME)$" % (plat, plat), text, re.M | re.S)
    if not m: sys.exit("no %s section" % plat)
    return m.group(1)


def mask(s):
    s = s.replace("\u200b", "")
    s = re.sub(r"\S*/Devices/(?=[0-9A-Fa-f]{8}-)", "<DEVICES>/", s)
    s = re.sub(r"(?:/Volumes/Xcode/Runtimes/[^/]*\.simruntime|/[^\s:]*?\.simruntime)/Contents/Resources/RuntimeRoot", "<ROOT>", s)
    s = re.sub(r"/\S*?/Library/Logs/CoreSimulator/", "<LOGS>/", s)
    s = re.sub(r"com\.apple\.launchd\.[A-Za-z0-9]{10}", "com.apple.launchd.<X>", s)
    s = UUID.sub("<UUID>", s)
    s = re.sub(r"^(\S+): \d+$", r"\1: <PID>", s, flags=re.M)
    s = re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+", "<TIME>", s)
    s = re.sub(r"\(\d+\.\d+ seconds\)", "(<T> seconds)", s)
    s = re.sub(r"in \d+\.\d+ \(\d+\.\d+\) seconds", "in <T> (<T>) seconds", s)
    s = re.sub(r"after \d+\.\d+ seconds", "after <T> seconds", s)
    s = re.sub(r"SIMULATOR_BOOT_TIME=\d+", "SIMULATOR_BOOT_TIME=<T>", s)
    s = re.sub(r"(UIKitApplication:\S+?)\[[0-9a-f]{4}\]", r"\1[<X>]", s)
    s = re.sub(r"XPC_FLAGS=0x[0-9a-f]+", "XPC_FLAGS=<F>", s)  # refused: the guest libxpc sets 0x2 without launchd_sim (10.INIX-660, inix-663)
    return s


def view(name, st):
    """What is compared of one step: (exit, lines)."""
    o, e, rc = st
    if name in EXIT_ONLY: return rc, []
    if name.startswith("xctest-"):  # Swift Testing's lines interleave (its tests run in parallel): compared as a sorted set, as tvos_oracle.py does
        t = [l for l in mask(o + "\n" + e).splitlines() if XCTEST.match(l)]
        st = re.compile("^[\u25c7\u21b3\u2714\u2718] ")
        return rc, [l for l in t if not st.match(l)] + sorted(l for l in t if st.match(l))
    if name == "launch-probe":  # the console pty interleaves the probe's lines with blank ones: its argv and device identity are compared
        keep = re.compile(r"^simprobe: (argc|arg \d|env (SIMULATOR_RUNTIME_\w+|SIMULATOR_DEVICE_NAME|SIMULATOR_MODEL_IDENTIFIER|SIMULATOR_PRODUCT_CLASS|SIMULATOR_MAINSCREEN_\w+|XPC_SERVICE_NAME)=)")
        return rc, sorted(l for l in mask(o).splitlines() if keep.match(l))
    if name == "spawn":  # the host's paths differ: the device set and runtime root are masked; host-only variables are not compared
        lines = [l for l in mask(o).splitlines() if not re.match(r"simprobe: env (SIMULATOR_HOST_HOME|SIMULATOR_CAPABILITIES|SIMULATOR_FRAMEBUFFER_FRAMEWORK|SIMULATOR_HID_SYSTEM_MANAGER|__CFPREFERENCES_AVOID_DAEMON)=", l)]
        return rc, lines + [l for l in e.splitlines()]
    return rc, mask(o).splitlines()


def compare(plat, mac_text, ours_text):
    m, s = steps(section(mac_text, plat)), steps(section(ours_text, plat)); bad = 0
    for name in m:
        a, b = view(name, m[name]), view(name, s.get(name, ("", "", None)))
        if name in EXIT_REFUSED[plat] and a[0] != b[0] and a[1] == b[1]:
            print("%-28s REFUSED  exit mac %r ours %r: %s" % (name, a[0], b[0], EXIT_REFUSED[plat][name])); continue
        ok = a == b
        if not ok and name in REFUSED[plat]: print("%-28s REFUSED  %s" % (name, REFUSED[plat][name])); continue
        bad += not ok
        detail = ""
        if not ok:
            if a[0] != b[0]: detail = "exit mac %r ours %r" % (a[0], b[0])
            else:
                d = [("mac", x) for x in a[1] if x not in b[1]][:3] + [("ours", x) for x in b[1] if x not in a[1]][:3]
                detail = "; ".join("%s %r" % x for x in d) or "order"
        print("%-28s %s%s" % (name, "EQ" if ok else "DIFF", "  " + detail if detail else ""))
    for name in s:
        if name in m: continue
        other = NO_ORACLE[plat].get(name)
        if not other: print("%-28s EXTRA (not in the Mac capture)" % name); continue
        p = steps(section(mac_text, other)).get(name)
        a = p and (lambda v: (v[0], [l for l in v[1] if not PLATFORM_LINE.match(l)]))(view(name, p))
        b = (lambda v: (v[0], [l for l in v[1] if not PLATFORM_LINE.match(l)]))(view(name, s[name]))
        print("%-28s NO ORACLE  not counted; %s" % (name, "the %s Mac step: %s" % (other, "same exit and lines" if a == b else "DIFFERS") if p else "no %s Mac step either" % other))
    print("%s: %s" % (plat, "ok" if not bad else "%d differ" % bad))
    return bad


def self_test():
    """The Mac capture compared with itself is equal; a changed exit code, a changed test line and a missing step are caught; a
    refused step is not counted."""
    mac_text = open(ART + "/mac-oracle674.txt").read()
    for plat in ("watchos", "xros"):
        if compare(plat, mac_text, mac_text): sys.exit("self-test: the Mac capture differs from itself (%s)" % plat)
        sec = section(mac_text, plat)
        bad = mac_text.replace(sec, sec.replace("--- install-lab exit 0", "--- install-lab exit 1"))
        if not compare(plat, mac_text, bad): sys.exit("self-test: a wrong exit code was not caught")
        bad = mac_text.replace(sec, sec.replace("Executed 3 tests, with 1 failure", "Executed 3 tests, with 0 failures"))
        if not compare(plat, mac_text, bad): sys.exit("self-test: a wrong XCTest summary was not caught")
        bad = mac_text.replace(sec, re.sub(r"--- spawn\n.*?--- spawn exit \d+\n", "", sec, flags=re.S))
        if not compare(plat, mac_text, bad): sys.exit("self-test: a missing step was not caught")
    sec = section(mac_text, "watchos")
    if compare("watchos", mac_text, mac_text.replace(sec, sec.replace("--- lab-alive exit 0", "--- lab-alive exit 9"))):
        sys.exit("self-test: a refused step was counted")
    if not compare("watchos", mac_text, mac_text.replace(sec, sec.replace("--- launch-probe exit 3", "--- launch-probe exit 0"))):
        sys.exit("self-test: a wrong probe launch exit code was not caught (10.INIX-690)")
    sec = section(mac_text, "xros")  # 10.INIX-695: a step with no Mac record is not counted
    extra = "--- xctest-unittests\n--- xctest-unittests stderr\n--- xctest-unittests exit 0\n=== INIX-674 xros SHUTDOWN"
    if compare("xros", mac_text, mac_text.replace(sec, sec.replace("=== INIX-674 xros SHUTDOWN", extra))):
        sys.exit("self-test: a step with no Mac record was counted")
    print("self-test ok")


def main(a):
    if a == ["--self-test"]: return self_test()
    if len(a) != 3 or a[0] not in REFUSED: sys.exit(__doc__)
    sys.exit(1 if compare(a[0], open(a[1]).read(), open(a[2]).read()) else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
