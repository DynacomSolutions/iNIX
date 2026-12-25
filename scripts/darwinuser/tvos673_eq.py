#!/usr/bin/env python3
"""10.INIX-673: compare a Linux capture of scripts/darwinuser/tvos673.sh with the Mac evidence for the tvOS simulator lane.

  python3 -I scripts/darwinuser/tvos673_eq.py OURS
  python3 -I scripts/darwinuser/tvos673_eq.py --self-test

The Mac side is what the Mac jobs this lane replaces recorded, committed in the repository:
  docs/research/artifacts/inix-524-run.txt          runtime line (tvOS 27.0 24J360); XCTest output (checked by tvos_oracle.py, whose
                                                    result is the XCTEST step of the capture)
  docs/research/artifacts/inix-119/oracle/diag/51-simctl.txt   the Apple TV 4K (3rd generation) device-type lines of `simctl list`
  docs/research/artifacts/inix-041-sim-results.json the install-sim.yml run: case tvos-sim (TVLab install output and exit, launch line)
                                                    and case tvos-device-dev (expect refuse), with the IPAs' sha256
  docs/research/artifacts/inix-663/oracle-41581646533.txt   simctl's exit codes for create, boot, terminate, uninstall, a container
                                                    after uninstall, shutdown and delete on the Mac (iOS runtime; simctl is the same)
  docs/research/artifacts/inix-259-sim-results.json the runtime-sim.yml cell tvos-sim-lifecycle-api (run 39698869647): TVLab launched with --alive 5,
                                                    lifecycle pass (the expected alive-tvlab)
  docs/research/artifacts/inix-699/mac-oracle699.txt  10.INIX-699, scripts/darwinuser/oracle699.sh on the Mac (run 42109044400, tvOS
                                                    27.0): TVLab's launch, still running 5 s later, terminate, gone after it; without
                                                    the file, alive-tvlab falls back to the inix-259 lifecycle cell
Each check prints EQ or DIFF; the exit code is 1 when any differs. PIDs and UDIDs are masked; nothing else is.
REFUSED checks are printed but not counted. 10.INIX-673 refused the TVLab launch (UIApplicationMain trapped in BackBoardServices
`_BKSDisplayServicesStart`) and the terminate after it; 10.INIX-699 runs the runtime's backboardd beside the app (simctl.py launch,
launchDaemons in coresim_catalogue_tvos.json) and both are compared now, so none is left (docs/research/inix-699-tvos-uikit-launch.md)."""
import json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); ART = REPO + "/docs/research/artifacts"
REFUSED = {}
UDID = re.compile(r"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}")


def steps(text):
    """{name: (stdout, stderr, exit)} for every `step` of a capture (coresim663.sh / tvos673.sh layout)."""
    out, cur, buf, part = {}, None, [], {}
    for line in text.splitlines():
        m = re.match(r"^--- (\S+?)( stderr| exit (\d+))?$", line)
        if m and (cur is None or m.group(1) == cur or not m.group(2)):
            if m.group(3) is not None:
                part["err"] = "\n".join(buf); out[cur] = (part.get("out", ""), part["err"], int(m.group(3))); cur, buf, part = None, [], {}
            elif m.group(2):
                part["out"] = "\n".join(buf); buf = []
            else:
                cur, buf, part = m.group(1), [], {}
            continue
        if cur is not None: buf.append(line)
    return out


def mac():
    """The expected values, read from the committed Mac evidence."""
    rt = [l for l in open(ART + "/inix-524-run.txt", errors="replace").read().splitlines() if "SimRuntime.tvOS-27-0" in l][0]
    dt = [l for l in open(ART + "/inix-119/oracle/diag/51-simctl.txt", errors="replace").read().splitlines() if l.startswith("Apple TV 4K (3rd generation)")]
    cases = {c["case"]: c for c in json.load(open(ART + "/inix-041-sim-results.json"))["cases"]}
    ios = steps(open(ART + "/inix-663/oracle-41581646533.txt", errors="replace").read())
    o = ART + "/inix-699/mac-oracle699.txt"
    tv = steps(open(o, errors="replace").read()) if os.path.exists(o) else {}
    # the Mac's tvOS lifecycle cell with --alive 5 (runtime-sim.yml, 10.INIX-259): TVLab launched, still running 5 s later, terminated
    life = [c for r in json.load(open(ART + "/inix-259-sim-results.json"))["runs"] for c in r["results"]["cells"] if c["id"] == "tvos-sim-lifecycle-api"][0]
    tv.setdefault("alive-tvlab", ("", "", 0 if life["status"] == "pass" and "--alive" in life["command"] and life["runtime"]["asserts"]["lifecycle"] == "pass" else None))
    return rt, dt, cases["tvos-sim"], cases["tvos-device-dev"], {k: v[2] for k, v in ios.items()}, tv


def compare(ours, expect):
    rt, dt, sim, dev, ios, tv = expect
    s = steps(ours); bad = 0
    def check(name, ok, detail=""):
        nonlocal bad
        if not ok and name in REFUSED: print("%-28s REFUSED  %s" % (name, REFUSED[name])); return
        bad += not ok
        print("%-28s %s%s" % (name, "EQ" if ok else "DIFF", ("  " + detail) if detail and not ok else ""))
    get = lambda n: s.get(n, ("", "", None))
    check("runtime", rt in get("list-runtimes")[0].splitlines() and get("list-runtimes")[2] == 0, repr(get("list-runtimes")))
    check("devicetypes Apple TV 4K", get("list-devicetypes-appletv")[0].splitlines() == ["== Device Types =="] + dt, repr(get("list-devicetypes-appletv")[0]))
    c = get("create"); check("create", c[2] == ios["create"] and bool(UDID.fullmatch(c[0].strip())), repr(c))
    for n, m in (("boot", "boot"), ("terminate-tvlab", "terminate-ioslab"), ("uninstall-tvlab", "uninstall-ioslab"),
                 ("container-after-uninstall", "container-after-uninstall"), ("shutdown", "shutdown"), ("delete", "delete")):
        check(n, get(n)[2] == ios[m], "ours %r mac %r" % (get(n)[2], ios[m]))
    sp = get("spawn")[0].splitlines()
    check("spawn", get("spawn")[2] == 7 and sp[:5] == ["simprobe: argc 4", "simprobe: arg 1 7", "simprobe: arg 2 a", "simprobe: arg 3 b c"] + sp[4:5]
          and "simprobe: env INIX_FOO=bar" in sp and "simprobe: env SIMULATOR_RUNTIME_BUILD_VERSION=24J360" in sp, repr(sp[:6]))
    i = get("install-tvlab"); check("install TVLab", (i[2], i[0]) == (sim["install"]["exit"], sim["install"]["output"]), repr(i))
    l = get("launch-tvlab"); mm = re.sub(r": \d+$", ": PID", l[0].strip()), re.sub(r": \d+$", ": PID", sim["launch"]["output"])
    check("launch TVLab", l[2] == sim["launch"]["exit"] and mm[0] == mm[1], "ours %r mac %r" % (l, sim["launch"]))
    # 10.INIX-699: against the Mac's own tvOS run (oracle699.sh): the launch line and exit, alive 5 s later, terminate, gone
    # (alive-tvlab: from inix-259's lifecycle cell when there is no oracle699 capture; the others only with that capture)
    if "launch-tvlab" in tv:
        t = tv["launch-tvlab"]; mt = re.sub(r": \d+$", ": PID", t[0].strip())
        check("launch TVLab (oracle699)", (l[2], mm[0]) == (t[2], mt), "ours %r mac %r" % (l, t))
    for n in ("alive-tvlab", "terminate-tvlab", "gone-tvlab"):
        if n not in tv: print("%-28s NO-MAC   no oracle699 capture (not counted)" % (n + " (oracle699)")); continue
        check(n + " (Mac)", get(n)[2] is not None and get(n)[2] == tv[n][2], "ours %r mac %r" % (get(n)[2], tv[n][2]))
    d = get("install-device-build"); check("device build refused", dev["expect"] == "refuse" and d[2] not in (0, None), repr(d))
    x = get("xctest"); check("XCTest (tvos_oracle.py)", x[2] == 0 and x[0].rstrip().endswith("ok"), repr(x[0][-400:]))
    gone = get("device-dir-after-delete"); check("device directory removed", gone[2] == 1, repr(gone))
    print("ok" if not bad else "%d differ" % bad)
    return bad


def self_test():
    """The comparer must pass a capture shaped like the Mac's values and fail one with a wrong value."""
    rt, dt, sim, dev, ios, tv = expect = mac()
    def blk(n, o, e, rc): return "--- %s\n%s\n--- %s stderr\n%s\n--- %s exit %d\n" % (n, o, n, e, n, rc)
    good = "".join([blk("list-runtimes", "== Runtimes ==\n" + rt, "", 0), blk("list-devicetypes-appletv", "\n".join(["== Device Types =="] + dt), "", 0),
                    blk("create", "0E0E0E0E-0000-4000-8000-000000000673", "", ios["create"]), blk("boot", "", "", ios["boot"]),
                    blk("spawn", "simprobe: argc 4\nsimprobe: arg 1 7\nsimprobe: arg 2 a\nsimprobe: arg 3 b c\nsimprobe: cwd /\nsimprobe: env INIX_FOO=bar\nsimprobe: env SIMULATOR_RUNTIME_BUILD_VERSION=24J360", "", 7),
                    blk("install-tvlab", sim["install"]["output"], "", sim["install"]["exit"]), blk("install-device-build", "", "refused", 4),
                    blk("launch-tvlab", "uk.co.dynacom.inix.tvoslab: 123", "", 0), blk("alive-tvlab", "123", "", tv["alive-tvlab"][2]),
                    blk("terminate-tvlab", "", "", ios["terminate-ioslab"]), blk("gone-tvlab", "", "", tv.get("gone-tvlab", ("", "", 1))[2]),
                    blk("uninstall-tvlab", "", "", ios["uninstall-ioslab"]), blk("container-after-uninstall", "", "x", ios["container-after-uninstall"]),
                    blk("xctest", "HOSTLESS ... EQ\nok", "", 0), blk("shutdown", "", "", ios["shutdown"]), blk("delete", "", "", ios["delete"]),
                    blk("device-dir-after-delete", "", "", 1)])
    if compare(good, expect): sys.exit("self-test: a matching capture was reported as different")
    if not compare(good.replace("--- install-tvlab exit 0", "--- install-tvlab exit 1"), expect): sys.exit("self-test: a wrong exit code was not caught")
    if not compare(good.replace("--- device-dir-after-delete exit 1", "--- device-dir-after-delete exit 0"), expect): sys.exit("self-test: a device left behind was not caught")
    if not compare(good.replace("HOSTLESS ... EQ\nok", "HOSTLESS ... DIFF\n1 differ"), expect): sys.exit("self-test: an XCTest difference was not caught")
    # 10.INIX-699: a launch that exits (as the 673 refusal did) and an app that has died by the alive check must both be caught
    if not compare(good.replace("uk.co.dynacom.inix.tvoslab: 123\n--- launch-tvlab stderr\n\n--- launch-tvlab exit 0", "\n--- launch-tvlab stderr\nThe process did launch, but has since exited or crashed.\n--- launch-tvlab exit 3"), expect): sys.exit("self-test: a failed launch was not caught")
    if not compare(good.replace("--- alive-tvlab exit 0", "--- alive-tvlab exit 1"), expect): sys.exit("self-test: a dead app was not caught")
    print("self-test ok")


def main(a):
    if a == ["--self-test"]: return self_test()
    if len(a) != 1: sys.exit(__doc__)
    sys.exit(1 if compare(open(a[0]).read(), mac()) else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
