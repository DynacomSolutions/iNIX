#!/usr/bin/env python3
"""10.INIX-778: launch an iOS simulator app in a k3s pod (the consumer entry's `sim-launch`), as `simctl install`, `simctl launch`, a check
that the app is still running, and `simctl terminate` do on a Mac. Standard library only.

  sim-launch [--device NAME] [--udid UUID] [--springboard] [--alive SECONDS] [--wait-for TEXT] [--wait-log TEXT]... [--wait-log-exact] [--timeout SECONDS] APP.app [ARGS...]
  sim-launch [--device NAME] [--udid UUID] --springboard --screenshot PATH [--alive SECONDS] [--wait-log TEXT]... [--wait-log-exact] [--timeout SECONDS] APP.app
  sim-launch [--device NAME] [--udid UUID] --screenshot PATH [--alive SECONDS] [--timeout SECONDS] APP.app
  sim-launch [--device NAME] [--udid UUID] --until-exit [--timeout SECONDS] APP.app [ARGS...]

The app is copied into a fresh device (its bundle and data containers, as simctl.py install lays them out), then started under dxrun
the way 10.INIX-770 starts it (docs/research/inix-770-ios-launch-verdict.md): a booted device is a machbroker (cross-process Mach ports),
and fixtures/lshost.c is the bootstrap stand-in that starts the runtime's backboardd (com.apple.backboardd from the runtime's own launchd
plist), serves com.apple.GameController.gamecontrollerd's services as an on-demand job's, and starts the app once backboardd has checked
in com.apple.backboard.display.services (coresim_catalogue.json: launchDaemons, launchOnDemand, launchAfter, clientJobs). lshost and backboardd log to
the device's launch log (LSHOST_LOG); the app's own output reaches this command's stdout and stderr.

The --alive window starts when lshost spawns the app. Under qemu on a busy host the app can still be in dyld or SwiftUI start-up when the
window ends, so it is killed before its first own line (10.INIX-779). --wait-for TEXT starts the window only once a line of the app's
stdout or stderr contains TEXT (within --timeout), so the app is known to run its own code. The app's stdout is a pipe or file, so it is
fully buffered: write lines that must be seen to stderr, or flush stdout, since the terminate (SIGKILL, as simctl) drops what is buffered.
--wait-log TEXT (13.INIX-895; may be given more than once, each TEXT must appear): the same for the device's launch log, which also holds the output
of the jobs lshost starts (a loaded job's demand launch happens after the app's, so the app's window can end before the job's first line). The
wait starts once the app's pid is known, ends when a line of the launch log has contained every TEXT, and is bounded by what is left of --timeout and
by lshost's own end; then the --alive window starts. With --screenshot, it reserves the --alive window and up to 60 seconds for capture.
Use --wait-log-exact with --wait-log to match whole lines. A missing TEXT gives exit 1. --until-exit with --wait-log gives exit 2.

  0  the app started, was still running after --alive seconds (default 5), and was terminated (gone afterwards)
  1  the app did not start, exited before then, or never printed the --wait-for TEXT or logged the --wait-log TEXT; the launch log's tail is printed
  2  usage, or a missing input (APP.app, SIMROOT, DXROOT, DXRUN, the lshost and machbroker of the consumer entry)
  75 with --springboard (14.INIX-939): runningboardd started the app twice (two spawn lines), so the device log holds the lines of both runs; launch again

Prints `BUNDLE_ID: PID` once the app is started (as `simctl launch`), then `alive after N s` and `terminated`.
--until-exit (10.INIX-742): no liveness window and no terminate; wait until the app ends by itself (within --timeout) and exit with its exit code,
as lshost reports it (128+N for signal N; 1 when the timeout ends first). Prints `exited N` (or `killed by signal N`). inix-xcodebuild runs an app-hosted
XCTest bundle this way: XCTest ends the host app with its result once the tests have run.
--springboard (14.INIX-865; or INIX_SIM_SPRINGBOARD=1): boot the device with SpringBoard and open the app through it, as `simctl launch` does on the
Mac. The job set is the catalogue's jobSets.springboard (the LaunchServices daemons, runningboardd, backboardd, systemstatusd and SpringBoard),
and the last client is the CoreSimulatorBridge stand-in (INIX_SIMBRIDGE, scripts/darwinuser/simbridge): it installs the app through installd
and asks SpringBoard to open it, so the app gets a scene and its pid is the one runningboardd submits. Without the option sim-launch
starts the app itself, as before. Needs INIX_SIMBRIDGE. App arguments and app output are unavailable through the bridge.
Use --wait-for to match the bridge's own output. A scheduled --ax-translator query with --done-file reserves the --alive window beyond
the startup deadline so the device watchdog can keep running while the bridge writes its reply.
Set --alive to cover the query delay and the reply budget. A missing reply at the end of that window is exit 1.
Pass a bundle from SIMROOT/Applications to open the registered system app in place.
--screenshot PATH with --springboard (14.INIX-810, render plan R4): after the --alive window, write the device's screen as a PNG at PATH, as
`simctl io screenshot` does on the Mac: the pixel size of the device type's screen (iPhone 17 Pro: 1206x2622), SpringBoard without the Dynamic Island (the
device starts with SBSuppressDynamicIslandCompletely, as the Mac's CoreSimulatorBridge sets it for each screenshot). The frame is the newest one backboardd's
SimFramebuffer stand-in kept (scripts/darwinuser/simfb: a frame is kept at the first 1, 10, 60 and 200 submits and every 30th), converted by sfbraw2png.py.
Give an --alive window long enough for the app to be on screen and for a later frame to follow; exit 1 when no frame exists or its size is not the screen's.
Prints `screenshot PATH WxH`. imgcmp.py compares it with the Mac's (99% of the pixels within 8/255).
--screenshot PATH without --springboard (14.INIX-921, render plan R4; needs INIX_APPSNAP, the library built by scripts/darwinuser/appsnap/build.sh): the app has no scene and
backboardd shows no frame of it, so the library, inserted into the app only, draws the app's windows on the CPU (-[CALayer renderInContext:], lowest window
level first, onto black) at the screen's scale and writes the PNG at PATH after the --alive window. Same size as above. Not in the picture: the status bar,
the Dynamic Island, the home indicator and system blurs (SpringBoard's and the render server's). Exit 1 when the app writes no PNG or its size is not the screen's.
--udid UUID (10.INIX-849): the device's identifier, upper case (default: a new random one). inix-xcodebuild test gives the one it put in TARGET_DEVICE_IDENTIFIER.
--device NAME (10.INIX-754; or INIX_SIM_DEVICE): the device type, by its name or identifier. Only a device type whose spawn environment a Mac
oracle captured has the values a launch needs (coresim_catalogue.json "inix"): iPhone 17 Pro (the default; 10.INIX-663) and iPad Pro (12.9-inch)
(4th generation) (Mac oracle 43669985919: J420, iPad8,12, 2048x2732 at scale 2, dot pitch 264, legacy asset suffix ipad). Another one is refused
(exit 2). SIMULATOR_CAPABILITIES names the device type's capabilities.plist as the Mac captured it (devicetypes/IDENTIFIER.capabilities.plist beside
the catalogue, copied into the device): MobileGestalt reads the device class from it (an iPad's has ipad = true; UIKit's idiom on the Mac is then 1, pad).
Environment (the consumer entry's dxrun component sets them): SIMROOT (the runtime's RuntimeRoot; its real path is
used for DYLD_ROOT_PATH, SIMULATOR_ROOT and IPHONE_SIMULATOR_ROOT, 14.INIX-809), DXROOT, DXRUN, QEMU, INIX_LSHOST
(fixtures/lshost.c built for arm64-apple-ios18.0-simulator), INIX_NOTIFYHOST (optional: fixtures/notifyhost.c built for the simulator;
when set, it is the first lshost service and serves com.apple.system.notification_center, which the simulator lacks, so UIKit gets the
accessibility notification; 14.INIX-809 A2; INIX_NOTIFYHOST_LOG=1 makes it log), INIX_MACHBROKER, INIX_SIM_CATALOGUE (default coresim_catalogue.json beside
this file), SIM_LAUNCH_HOME (where devices go, default $INIX_HOME/sim-launch, else a temporary folder); SIMCTL_CHILD_NAME=value reaches
the app as NAME=value, as with simctl. backboardd stays up: its crash about 60 s after its start (10.INIX-770) was dxrun's missing
kqueue_workloop_ctl (10.INIX-790)."""
import atexit, json, math, os, plistlib, re, shutil, signal, struct, subprocess, sys, tempfile, threading, time, uuid, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path: sys.path.insert(0, HERE)
from dxengine import dxrun_command
CFPREFSD = "com.apple.cfprefsd.xpc.daemon"  # the runtime's user-preferences daemon (MachServices com.apple.cfprefsd.daemon), 10.INIX-862


def die(code, msg):
    sys.stderr.write("sim-launch: %s\n" % msg)
    sys.exit(code)


# 14.INIX-817: simulator GPU stand-in helpers (softmtl + com.apple.metal.simulator sink).
# Opt-in via INIX_SOFTMTL so existing lanes without softmtl stay unchanged.
METAL_SIM_SERVICE = "com.apple.metal.simulator"
SOFTMTL_ENV_KEYS = ("INIX_SOFTMTL_GPU", "INIX_SOFTMTL_TRACE", "INIX_SOFTMTL_DEVICE", "INIX_SOFTMTL_OSLOG", "INIX_SOFTMTL_FAMILIES")


def sim_standin_inserts(environ=None):
    src = os.environ if environ is None else environ
    out = []
    for k in ("INIX_IOSURFACE", "INIX_SOFTMTL"):
        v = src.get(k)
        if v and v not in out:
            out.append(v)
    return out


def apply_softmtl_env(env, environ=None):
    src = os.environ if environ is None else environ
    softmtl = src.get("INIX_SOFTMTL")
    if not softmtl:
        return
    for k in SOFTMTL_ENV_KEYS:
        if src.get(k):
            env[k] = src[k]
    sinks = [s for s in env.get("LSHOST_SINK", "").split(",") if s]
    if METAL_SIM_SERVICE not in sinks:
        sinks.append(METAL_SIM_SERVICE)
    env["LSHOST_SINK"] = ",".join(sinks)
    existing = [p for p in env.get("LSHOST_SUBMIT_INSERT", "").split(":") if p]
    for p in sim_standin_inserts(src):
        if p not in existing:
            existing.append(p)
    if existing:
        env["LSHOST_SUBMIT_INSERT"] = ":".join(existing)


# 10.INIX-877: evidence for a failed launch. With INIX_SIM_EVIDENCE_DIR set, stop() keeps a per-thread process list of the device's process
# group (before the kill) and the device's Logs folder (after it), so a CI run that hits --timeout leaves more than the 40-line tail.
# Every step is best effort: none changes the exit code or the stderr output.
EVIDENCE_CAP = 200 * 1024 * 1024


def evidence_dir(bid, suffix=""):
    base = os.environ.get("INIX_SIM_EVIDENCE_DIR")
    return os.path.join(base, "%s-%d%s" % (bid, time.time(), suffix)) if base else None


def evidence_ps(d, pgid):
    """d/ps.txt: every thread of every process in group pgid (pid, tid, ppid, state, wchan, command), then loadavg and I/O pressure."""
    os.makedirs(d, exist_ok=True)
    out = ["%7s %7s %7s %5s %-32s %s" % ("PID", "TID", "PPID", "STAT", "WCHAN", "ARGS")]
    for p in sorted((x for x in os.listdir("/proc") if x.isdigit()), key=int):
        try:
            st = open("/proc/%s/stat" % p).read()
            f = st[st.rindex(")") + 2:].split()  # after "pid (comm) ": state, ppid, pgrp, ...
            if int(f[2]) != pgid: continue
            args = open("/proc/%s/cmdline" % p, "rb").read().replace(b"\0", b" ").decode(errors="replace").strip() or st[st.index("(") + 1:st.rindex(")")]
            tids = sorted(os.listdir("/proc/%s/task" % p), key=int)
        except (OSError, ValueError): continue
        for t in tids:
            try:
                ts = open("/proc/%s/task/%s/stat" % (p, t)).read(); tf = ts[ts.rindex(")") + 2:].split()
                try: wc = open("/proc/%s/task/%s/wchan" % (p, t)).read().strip() or "-"
                except OSError: wc = "?"
                out.append("%7s %7s %7s %5s %-32s %s" % (p, t, tf[1], tf[0], wc[:32], args))
            except (OSError, ValueError): continue
    for extra in ("/proc/loadavg", "/proc/pressure/io"):
        try: out.append("--- %s\n%s" % (extra, open(extra).read().rstrip()))
        except OSError: pass
    open(os.path.join(d, "ps.txt"), "w").write("\n".join(out) + "\n")


def evidence_logs(d, logs, cap=EVIDENCE_CAP):
    """Copy the Logs folder into d/Logs, at most cap bytes in all; the names of files left out go to d/skipped.txt."""
    used, skipped = 0, []
    for root, _, files in os.walk(logs):
        for n in sorted(files):
            src = os.path.join(root, n); rel = os.path.relpath(src, logs)
            try:
                sz = os.path.getsize(src)
                if used + sz > cap: skipped.append(rel); continue
                dst = os.path.join(d, "Logs", rel); os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(src, dst); used += sz
            except OSError: skipped.append(rel)
    if skipped: open(os.path.join(d, "skipped.txt"), "w").write("\n".join(skipped) + "\n")


def ws_test():
    """10.INIX-877: the display.services restart decision, with a fake clock (no real wait)."""
    base = tempfile.mkdtemp(prefix="simlaunch-ws.")
    try:
        lg = os.path.join(base, "log"); mark = b"lshost: spawned /app/x pid "; nm = "com.apple.backboard.display.services"
        ck = 'lshost: check-in "%s"\n' % nm
        def run(text, name=nm, bound=240, first=True, end=900, dead=lambda: False):
            open(lg, "w").write(text); now = [0.0]
            def sl(d): now[0] += d
            r = wait_spawn(lg, mark, name, bound, first, 0.0, end, dead, lambda: now[0], sl)
            return r, now[0]
        assert run("lshost: a\n" + ck + "lshost: spawned /app/x pid 77\n")[0] == ("pid", 77), "check-in and spawn"
        r, t = run("lshost: a\n"); assert r == ("restart", None) and 240 <= t < 241, (r, t)
        assert run("lshost: a\n", first=False)[0] == ("timeout", None), "second attempt must not restart"
        assert run("lshost: a\n", first=False)[1] >= 900, "second attempt gave up before its limit"
        assert run("lshost: a\n", bound=0)[0] == ("timeout", None), "INIX_SIM_DS_BOUND=0 must never restart"
        assert run("lshost: a\n", name=None)[0] == ("timeout", None), "no launchAfter must never restart"
        assert run("lshost: a\n" + ck)[0] == ("timeout", None), "checked in, spawn pending: keep waiting"
        assert run("lshost: a\n", dead=lambda: True)[0] == ("timeout", None), "device already gone"
        gone = "lshost: ended before client ran: service com.apple.lsd pid 17220 exited status 0x86\n"
        for text, want in (("lshost: a\n" + gone, ("com.apple.lsd", "0x86")), ("lshost: a\n", None), (gone + "lshost: a\n" * 60, None), ("x " + gone, None)):
            open(lg, "w").write(text); assert ended_daemon(lg) == want, (text[:60], ended_daemon(lg))
        assert ended_daemon(lg + ".none") is None
        assert run("lshost: a\n", end=100)[0] == ("timeout", None), "limit before the bound"
        r, t = run("lshost: a\n", bound=0.75)
        assert r == ("restart", None) and t == 0.75, (r, t)
        r, t = run(ck, end=1.25)
        assert r == ("timeout", None) and t == 1.25, (r, t)

        # The readiness line survives later polls. Each complete line reaches the parser once.
        parts = iter([ck.encode(), mark + b"7", b"7\n"])
        seen = []
        now = 0.0
        open(lg, "wb").write(b"noise\n")

        def append(delay):
            nonlocal now
            now += delay
            with open(lg, "ab") as stream:
                stream.write(next(parts))

        def parse(line):
            seen.append(line)
            if line.startswith(mark):
                return int(line[len(mark):])
            return None

        assert wait_spawn(lg, parse, nm, 0.75, True, 0, 2,
                          clock=lambda: now, sleep=append) == ("pid", 77)
        assert seen == [b"noise", ck.rstrip().encode(), mark + b"77"], seen
        assert now == 1.5, now
        assert run((mark + b"bad\n" + mark + b"78\n").decode())[0] == ("pid", 78)

        for retry_kind in ("truncation", "regrowth", "replacement"):
            for content, expected in ((mark + b"88\n", ("pid", 88)), (b"noise\n", ("restart", None))):
                now = 0.0
                # The retry can reproduce the first 256 bytes of the old log.
                prefix = b"same startup line\n" * 20 if retry_kind == "regrowth" else b""
                initial = prefix + ck.encode() + mark + b"7"
                open(lg, "wb").write(initial)
                ino = os.stat(lg).st_ino

                def retry(delay):
                    nonlocal now
                    now += delay
                    if now != 0.5:
                        return
                    target = lg + ".retry" if retry_kind == "replacement" else lg
                    padding = b"noise\n" * len(initial) if retry_kind != "truncation" else b""
                    with open(target, "wb") as stream:
                        stream.write(prefix + content + padding)
                    if retry_kind == "replacement":
                        os.replace(target, lg)
                    elif retry_kind == "regrowth":
                        st = os.stat(lg)
                        assert st.st_ino == ino and st.st_size > len(initial)

                got = wait_spawn(lg, mark, nm, 0.75, True, 0, 2, clock=lambda: now, sleep=retry)
                assert got == expected, (retry_kind, got, expected)
        assert restart_msg(nm, 241) == "sim-launch: restart after no display.services in 241 s\n", restart_msg(nm, 241)
        # mo-4zvmmv: visionOS's backboardd never checks in display.services, so its job set names the first service that daemon does check in
        hid = "com.apple.backboard.hid-services.xpc"
        assert backboard_service({}) == nm and backboard_service({"backboardService": hid}) == hid
        assert restart_msg(hid, 241) == "sim-launch: restart after no hid-services.xpc in 241 s\n", restart_msg(hid, 241)
        for name, jobset, want in (("coresim_catalogue.json", "springboard", nm), ("coresim_catalogue_tvos.json", "pineboard", nm),
                                   ("coresim_catalogue_watchos.json", "carousel", nm), ("coresim_catalogue_xros.json", "surfboard", hid)):
            with open(os.path.join(HERE, name)) as fh: js = json.load(fh)["jobSets"][jobset]
            assert backboard_service(js) == want, (name, backboard_service(js))
            # the job whose frames are the screen is one of the set's own daemons
            assert frame_writer(js) == ("com.apple.wakeboardd" if jobset == "surfboard" else "com.apple.backboardd"), (name, frame_writer(js))
            assert frame_writer(js) in js["launchDaemons"], (name, frame_writer(js))
            assert set(js.get("jobEnv", {})) <= set(js["launchDaemons"]), (name, js.get("jobEnv"))
            # a UI test's touchscreen may answer backboardd later than the 32 ms that Apple allows
            if jobset in ("carousel", "surfboard"): assert "DXRUN_RPC_MIN_MS=2000" in jobset_env(js, "com.apple.backboardd", []), (name, js.get("jobEnv"))
        some = {"jobEnv": {"a.b": {"ONE": "1", "TWO": "2"}}}
        assert jobset_env(some, "a.b", []) == ["ONE=1", "TWO=2"] and jobset_env(some, "a.b", ["ONE=x"]) == ["TWO=2"], jobset_env(some, "a.b", ["ONE=x"])
        assert jobset_env(some, "a.c", []) == [] and jobset_env({}, "a.b", []) == []
    finally:
        shutil.rmtree(base, ignore_errors=True)


def wait_proc(pid, pred, bound=10.0, step=0.05):
    """10.INIX-889: True once pred(cmdline words, state) holds for process pid, polling /proc every step s; False after bound s. Popen returns
    before the child's exec shows in /proc, so a test that reads /proc at once may see the old command line."""
    end = time.monotonic() + bound
    while True:
        try:
            cmd = open("/proc/%d/cmdline" % pid, "rb").read().split(b"\0")
            st = open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[0]
            if pred([w.decode(errors="replace") for w in cmd if w], st): return True
        except (OSError, IndexError): pass
        if time.monotonic() >= end: return False
        time.sleep(step)


def ff_test():
    """14.INIX-837: feature-flag conditions of a job plist, on a synthetic runtime: Domain and Global defaults, a disclosure, nested and
    branchless conditions, a MachServices value false; and SpringBoard's form (four guarded services, 39 -> 35)"""
    t = tempfile.mkdtemp(prefix="simlaunch-selftest-")
    try:
        ffd = os.path.join(t, "System", "Library", "FeatureFlags"); os.makedirs(os.path.join(ffd, "Domain"))
        plistlib.dump({"Done": {"DevelopmentPhase": "FeatureComplete"}, "Wip": {"DevelopmentPhase": "UnderDevelopment"},
                       "Off": {"Enabled": False}, "On": {"Enabled": True}, "Hidden": {"DevelopmentPhase": "FeatureComplete", "DisclosureRequired": "u1"},
                       "Shown": {"DevelopmentPhase": "FeatureComplete", "DisclosureRequired": "u2"}, "Flipped": {"Enabled": False}},
                      open(os.path.join(ffd, "Domain", "D.plist"), "wb"))
        plistlib.dump({"D": {"Flipped": {"Enabled": True}}}, open(os.path.join(ffd, "Global.plist"), "wb"))
        plistlib.dump({"u2": {"Disclosed": True}}, open(os.path.join(ffd, "GlobalDisclosures.plist"), "wb"))
        ff = FeatureFlags(t)
        want = {"D/Done": True, "D/Wip": False, "D/Off": False, "D/On": True, "D/Hidden": False, "D/Shown": True, "D/Flipped": True,
                "D/Missing": False, "NoDomain/X": False}
        bad = ["flag %s: %s, want %s" % (k, ff.on(k), v) for k, v in want.items() if ff.on(k) != v]
        ife, ifd = "#IfFeatureFlagEnabled", "#IfFeatureFlagDisabled"
        job = {"Label": "t", "UserName": {ifd: "D/Done", "#Then": "_t", "#Else": "mobile"},
               "Disabled": {ife: "D/Wip", "#Then": False, "#Else": True},
               "MachServices": {"plain": True, "dict": {"ResetAtClose": True}, "gone": {ifd: "D/Done", "#Then": True},
                                "kept": {ife: "D/Done", "#Then": True}, "false": {ife: "D/Done", "#Then": False, "#Else": True},
                                "nested": {ife: "D/Wip", "#Then": True, "#Else": {ife: "D/On", "#Then": {"HideUntilCheckIn": True}}}},
               "LaunchEvents": {"s": {"e1": {ife: "D/Hidden", "#Then": {"N": 1}}, "e2": {ife: "D/Shown", "#Then": {"N": 2}}}},
               "Args": ["a", {ife: "D/Off", "#Then": "b"}, {ife: "D/Flipped", "#Then": "c"}]}
        jp = os.path.join(t, "job.plist"); plistlib.dump(job, open(jp, "wb"))
        got = load_job(jp, ff)
        exp = {"Label": "t", "UserName": "mobile", "Disabled": True,
               "MachServices": {"plain": True, "dict": {"ResetAtClose": True}, "kept": True, "nested": {"HideUntilCheckIn": True}},
               "LaunchEvents": {"s": {"e2": {"N": 2}}}, "Args": ["a", "c"]}
        for k in exp:
            if got.get(k) != exp[k]: bad.append("job %s: %r, want %r" % (k, got.get(k), exp[k]))
        if set(got) != set(exp): bad.append("job keys %s" % sorted(got))
        # the keys that rest on an inferred rule are noted: e1 and e2 (DisclosureRequired), Args/2 (Global.plist over the domain file)
        noted = sorted(k for j, k, f, rule, r in ff.notes if j == "job.plist")
        if noted != ["Args/2", "LaunchEvents/s/e1", "LaunchEvents/s/e2"]: bad.append("inferred-rule notes %s" % noted)
        # SpringBoard's guarded services (iOS 27.0 runtime plist): SystemStatus/EmbeddedDaemon and UIKit/kbarbiter_in_inputui both on
        plistlib.dump({"EmbeddedDaemon": {"DevelopmentPhase": "FeatureComplete"}}, open(os.path.join(ffd, "Domain", "SystemStatus.plist"), "wb"))
        plistlib.dump({"kbarbiter_in_inputui": {"DevelopmentPhase": "FeatureComplete"}}, open(os.path.join(ffd, "Domain", "UIKit.plist"), "wb"))
        sb = {"MachServices": dict({"s%d" % i: True for i in range(35)}, **{
            "com.apple.UIKit.KeyboardManagement.hosted": {ife: "UIKit/kbarbiter_in_inputui", "#Then": False, "#Else": True},
            "com.apple.systemstatus": {ifd: "SystemStatus/EmbeddedDaemon", "#Then": True},
            "com.apple.systemstatus.publisher": {ifd: "SystemStatus/EmbeddedDaemon", "#Then": True},
            "com.apple.systemstatus.activityattribution": {ifd: "SystemStatus/EmbeddedDaemon", "#Then": True}})}
        sp = os.path.join(t, "sb.plist"); plistlib.dump(sb, open(sp, "wb"))
        n = len(load_job(sp, FeatureFlags(t))["MachServices"])
        if n != 35: bad.append("SpringBoard form: %d MachServices, want 35" % n)
        assert not bad, "feature flags: " + "; ".join(bad)
    finally:
        shutil.rmtree(t, ignore_errors=True)


SPAWN = re.compile(rb"^lshost: (?:job \S+: )?spawned (.+) pid (\d+)\b")
UUIDDIR = re.compile(rb"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$")


def spawn_pid(line, exe):
    """the app's pid from one launch-log line, or None. lshost logs `lshost: spawned EXE pid N` when it starts the app as a client, and
    `lshost: job LABEL: spawned EXE pid N` when runningboardd submits it (14.INIX-865, --springboard: the bridge's open). EXE is this
    command's copy, or (bridge: installd makes the bundle container) the same APP.app/EXECUTABLE in another UUID directory beside it."""
    m = SPAWN.match(line)
    if not m: return None
    got, want = m.group(1), os.fsencode(exe)
    if got != want:
        g, w = got.rsplit(b"/", 3), want.rsplit(b"/", 3)  # [.../Bundle/Application, UUID, APP.app, EXECUTABLE]
        if len(g) != 4 or len(w) != 4 or g[0] != w[0] or g[2:] != w[2:] or not UUIDDIR.match(g[1]): return None
    return int(m.group(2))


def spawn_test():
    """14.INIX-865: the app's spawn line in both forms lshost writes; another program's spawn is not the app's"""
    cont = "/s/sl51/ADF63934-C65F-4177-B863-6E9F56B8181C/data/Containers"
    exe = cont + "/Bundle/Application/11111111-2222-3333-4444-555555555555/ScreenProbe.app/ScreenProbe"
    inst = cont + "/Bundle/Application/2B823295-02C8-4427-822D-3AA841BC2A25/ScreenProbe.app/ScreenProbe"
    cases = [("lshost: spawned %s pid 1234" % exe, exe, 1234),
             ("lshost: job UIKitApplication:uk.co.dynacom.inix.screenprobe[0d5b][rb-legacy]: spawned %s pid 2303870" % inst, exe, 2303870),
             ("lshost: job UIKitApplication:uk.co.dynacom.inix.screenprobe[0d5b][rb-legacy]: spawned %s pid 2303870" % exe, exe, 2303870),
             ("lshost: spawned /r/System/Library/CoreServices/SpringBoard.app/SpringBoard pid 1950212", exe, None),
             ("lshost: job com.apple.SpringBoard: spawned /r/System/Library/CoreServices/SpringBoard.app/SpringBoard pid 7", exe, None),
             ("lshost: job x: spawned %s pid 9" % inst.replace("ScreenProbe.app/", "Other.app/"), exe, None),
             ("lshost: job x: spawned /elsewhere/Bundle/Application/2B823295-02C8-4427-822D-3AA841BC2A25/ScreenProbe.app/ScreenProbe pid 9", exe, None)]
    bad = ["%r: %s, want %s" % (l[:60] + "...", spawn_pid(l.encode(), e), w) for l, e, w in cases if spawn_pid(l.encode(), e) != w]
    for b in bad: print("simlaunch self-test: FAIL spawn line " + b)
    print("simlaunch self-test: %s (%d spawn lines)" % ("FAIL" if bad else "ok", len(cases)))
    if bad: sys.exit(1)


RELAUNCH_RC = 75  # EX_TEMPFAIL: the app was started twice (14.INIX-939); a caller may launch the device again


class LaunchLogScanner:
    """Read complete lines and report when the previous log state expires."""

    def __init__(self):
        self.identity = None
        self.pos = 0
        self.partial = b""
        self.prefix = self.tail = b""

    def read(self, log):
        prefix, tail = self.prefix, self.tail
        try:
            with open(log, "rb") as f:
                st = os.fstat(f.fileno())
                identity = (st.st_dev, st.st_ino)
                reset = self.identity is not None and (identity != self.identity or st.st_size < self.pos)
                if self.pos and not reset:
                    # A truncated log can grow past the old offset between polls.
                    reset = f.read(len(prefix)) != prefix
                    if not reset:
                        f.seek(self.pos - len(tail))
                        reset = f.read(len(tail)) != tail
                pos = 0 if reset else self.pos
                f.seek(pos)
                data = f.read()
        except OSError:
            return [], False
        self.identity = identity
        self.pos = pos + len(data)
        if reset:
            self.partial = b""
            prefix = tail = b""
        self.prefix = prefix + data[:256 - len(prefix)]
        self.tail = (tail + data[-64:])[-64:]
        complete, _, self.partial = (self.partial + data).rpartition(b"\n")
        return complete.splitlines(), reset


def new_spawns(log, exe, scanner):
    """Return new app PIDs and whether to discard PIDs from the previous log."""
    lines, reset = scanner.read(log)
    return [pid for line in lines if (pid := spawn_pid(line, exe))], reset


def relaunch_of(pid, pids):
    """14.INIX-939: a pid of pids other than pid (the app was started again), else None"""
    return next((p for p in pids if p != pid), None)


def relaunch_test():
    """14.INIX-939: the order of run 45635880632 (attempt 3): runningboardd submitted the app as job [5998] (pid 7422), submitted it again 3.5 s later
    as job [0e0f] (pid 7455) and stopped the first, so a command that follows the first pid sees the app exit. new_spawns() reads complete
    spawn lines since the last scan, and relaunch_of() names a pid the app
    was started with besides the one followed."""
    cont = "/s/sl51/ADF63934-C65F-4177-B863-6E9F56B8181C/data/Containers"
    exe = cont + "/Bundle/Application/11111111-2222-3333-4444-555555555555/ScreenProbe.app/ScreenProbe"
    inst = cont + "/Bundle/Application/2B823295-02C8-4427-822D-3AA841BC2A25/ScreenProbe.app/ScreenProbe"
    first = "lshost: job UIKitApplication:uk.co.dynacom.inix.screenprobe[5998][rb-legacy]: spawned %s pid 7422\n" % inst
    second = "lshost: job UIKitApplication:uk.co.dynacom.inix.screenprobe[0e0f][rb-legacy]: spawned %s pid 7455\n" % inst
    other = "lshost: job UIKitApplication:com.apple.chrono.WidgetRenderer-Default[1458][rb-legacy]: spawned /r/WidgetRenderer pid 7037\n"
    reply = "lshost: jobreply t=1983719.141 routine 0x3f1 job x result 0 pid 7422 done 0 wait4 0x0 keys 1 bytes 768 endpoints 0\n"
    base = tempfile.mkdtemp(prefix="simlaunch-relaunch.")
    bad = []
    try:
        lg = os.path.join(base, "launch.log")
        def check(what, got, want):
            if got != want: bad.append("%s: %r, want %r" % (what, got, want))
        scanner = LaunchLogScanner()
        check("no launch log yet", new_spawns(lg, exe, scanner), ([], False))
        open(lg, "w").write(other + first + reply)
        pids, _ = new_spawns(lg, exe, scanner)
        check("the first spawn only", pids, [7422])
        check("relaunch of a single spawn", relaunch_of(7422, pids), None)
        check("wait_spawn follows the first pid", wait_spawn(lg, lambda l: spawn_pid(l, exe), None, 0, True, 0, 1e9)[1], 7422)
        # Hold the incomplete line until the writer adds the rest.
        open(lg, "a").write(second[:40])
        check("a half line", new_spawns(lg, exe, scanner), ([], False))
        open(lg, "a").write(second[40:] + other)
        pids2, _ = new_spawns(lg, exe, scanner)
        check("the second spawn", pids2, [7455])
        check("relaunch of the followed pid", relaunch_of(7422, pids + pids2), 7455)
        check("nothing new", new_spawns(lg, exe, scanner), ([], False))
        # both lines were there at the first read: wait_spawn takes the newest (7455), and the older one is the other start
        check("both at once", new_spawns(lg, exe, LaunchLogScanner())[0], [7422, 7455])
        check("wait_spawn takes the newest", wait_spawn(lg, lambda l: spawn_pid(l, exe), None, 0, True, 0, 1e9)[1], 7455)
        check("relaunch with both known", relaunch_of(7455, [7422, 7455]), 7422)
        check("the same pid twice is no relaunch", relaunch_of(7422, [7422, 7422]), None)
        check("no spawn at all", relaunch_of(7422, []), None)
        check("exit code", RELAUNCH_RC, 75)
        for retry_kind in ("truncation", "regrowth", "replacement"):
            scanner = LaunchLogScanner()
            # Keep the old pre-offset bytes identical during regrowth.
            tail = other * 3 + second[:40] if retry_kind == "regrowth" else second[:40]
            initial = first + reply + tail
            open(lg, "w").write(initial)
            ino = os.stat(lg).st_ino
            check("spawn before retry", new_spawns(lg, exe, scanner), ([7422], False))
            target = lg + ".retry" if retry_kind == "replacement" else lg
            if retry_kind == "regrowth":
                check("spawn lines have equal length", len(first), len(second))
                open(target, "w").write(second + reply + tail + "\n" + other)
                st = os.stat(lg)
                check("same-inode regrowth", (st.st_ino, st.st_size > len(initial)), (ino, True))
            else:
                open(target, "w").write(second + (other * 4 if retry_kind == "replacement" else ""))
            if retry_kind == "replacement":
                os.replace(target, lg)
            check("spawn after " + retry_kind, new_spawns(lg, exe, scanner), ([7455], True))
            check("retry spawn only once", new_spawns(lg, exe, scanner), ([], False))
    finally:
        shutil.rmtree(base, ignore_errors=True)
    for b in bad: print("simlaunch self-test: FAIL relaunch " + b)
    print("simlaunch self-test: %s (the app started twice)" % ("FAIL" if bad else "ok"))
    if bad: sys.exit(1)


BRIDGE_LABEL = "com.apple.CoreSimulator.bridge"
SPRINGBOARD_PREFS = {"SBSuppressDynamicIslandCompletely": True}
# 14.INIX-815 / 2.INIX-506: XCUIVoiceOverService.moveIn() and moveOut() need AXSVoiceOverNavigationStyle = 1 (Groups; 0 is Flat)
# in com.apple.VoiceOverTouch before VoiceOver (vot) starts (docs/research/inix-506-voiceover-groups.md).
VOICEOVER_DOMAIN = "com.apple.VoiceOverTouch"
VOICEOVER_GROUPS_PREFS = {"AXSVoiceOverNavigationStyle": 1}
VOICEOVER_DAEMON_LABELS = (
    "com.apple.VoiceOverTouch",
    "com.apple.scrod",
    "com.apple.audio.systemsoundserver-simd",
    "com.apple.pluginkit.pkd",
    "com.apple.voiced",
    "com.apple.sirittsd",
    "com.apple.speechmaintenanced",
    "com.apple.voicebankingd",
    "com.apple.mediaremoted",
    "com.apple.accessibility.axassetsd",
    "com.apple.mobileassetd",
    "com.apple.accessibility.axAuditDaemon.deviceservice",
)
# AudioUnit Speech Provider (AUSP) extensions launched via pkd for axassetsd / TextToSpeech / vot
# (Mac oracle traces: inix-694, inix-830, inix-915).
VOICEOVER_EXTENSION_PREFIXES = (
    "com.apple.speech.",
    "com.apple.ax.",
    "com.apple.texttospeech.",
    "com.apple.TextToSpeech.",
    "com.apple.audio.",
    "com.apple.accessibility.",
    "com.apple.AccessibilityUIServer.",
)
# VoiceOver/AX daemons that use IOSurface/CoreAnimation and need libinix_iosurface.dylib
# via per-job LSHOST_LOADED env under --voiceover-groups. com.apple.testmanagerd runs
# AccessibilityAudit screenshots in-process via IOSurfaceCreate() and deadlocks if it
# returns NULL.
VOICEOVER_IOSURFACE_LABELS = (
    "com.apple.VoiceOverTouch",
    "com.apple.AccessibilityUIServer",
    "com.apple.accessibility.axAuditDaemon.deviceservice",
    "com.apple.testmanagerd",
)
# AXMediaUtilities inside testmanagerd needs a CIContext Metal device during
# performAccessibilityAudit(); without softmtl [CIContext contextWithOptions:]
# returns nil and CFRelease(NULL) traps.
VOICEOVER_SOFTMTL_LABELS = ("com.apple.testmanagerd",)


def voiceover_job_inserts(surf, environ=None):
    src = os.environ if environ is None else environ
    inserts = {}
    if surf:
        for label in VOICEOVER_IOSURFACE_LABELS:
            inserts[label] = list(surf)
    sm = src.get("INIX_SOFTMTL") or src.get("INIX_SIM_SOFTMTL")
    if sm:
        for label in VOICEOVER_SOFTMTL_LABELS:
            cur = inserts.setdefault(label, [])
            if sm not in cur:
                cur.append(sm)
    return inserts or None
# 14.INIX-815: expose both extension discovery and sharingd's share-sheet endpoints.
SHARESHEET_DAEMON_LABELS = (
    "com.apple.pluginkit.pkd",
    "com.apple.sharingd",
)
SHARESHEET_FRAMEWORK_DIRS = (
    "System/Library/PrivateFrameworks/ShareSheet.framework",
    "System/Library/PrivateFrameworks/Sharing.framework",
    "System/Library/PrivateFrameworks/SharingUI.framework",
    "System/Library/PrivateFrameworks/UIKitCore.framework",
    "System/Library/Frameworks/UIKit.framework",
)
# 10.466: system remote view service bundle for UIActivityViewController (SharingUIService.app).
SHARESHEET_SYSTEM_APP_DIRS = (
    "Applications/SharingUIService.app",
    "System/Applications/SharingUIService.app",
    "System/Library/CoreServices/SharingUIService.app",
)
SHARESHEET_EXTENSION_PREFIXES = (
    "com.apple.ShareSheet.",
    "com.apple.SharingUIService",
    "com.apple.Sharing.",
    "com.apple.UIKit.",
)
# 10.466: Mobile Safari and WebKit under --springboard (curated XPCServices and 0x3ef extension allow-list).
MOBILE_SAFARI_BUNDLE_ID = "com.apple.mobilesafari"
WEBKIT_XPC_DIRS = (
    "System/Library/Frameworks/WebKit.framework/XPCServices",
    "System/Library/Frameworks/WebKit.framework/Versions/A/XPCServices",
    "System/Cryptexes/OS/System/Library/Frameworks/WebKit.framework/XPCServices",
    "System/Cryptexes/OS/System/Library/Frameworks/WebKit.framework/Versions/A/XPCServices",
)
SAFARI_FRAMEWORK_DIRS = (
    "System/Library/Frameworks/SafariServices.framework",
    "System/Library/PrivateFrameworks/MobileSafari.framework",
    "System/Library/PrivateFrameworks/SafariShared.framework",
    "System/Library/Frameworks/AuthenticationServices.framework",
)
WEBKIT_EXTENSION_PREFIXES = ("com.apple.WebKit.",)
MOBILE_SAFARI_EXTENSION_PREFIXES = ("com.apple.WebKit.", "com.apple.mobilesafari.")
SYSTEM_APP_DIRS = (
    "Applications",
    "System/Applications",
    "System/Cryptexes/App/System/Applications",
    "System/Library/CoreServices",
)


def write_voiceover_groups_prefs(data):
    """Write com.apple.VoiceOverTouch.plist with AXSVoiceOverNavigationStyle = 1 (Groups) under data/Library/Preferences."""
    prefs_dir = os.path.join(data, "Library", "Preferences")
    os.makedirs(prefs_dir, exist_ok=True)
    path = os.path.join(prefs_dir, VOICEOVER_DOMAIN + ".plist")
    with open(path, "wb") as f:
        plistlib.dump(VOICEOVER_GROUPS_PREFS, f, fmt=plistlib.FMT_BINARY)
    return path


AUDIO_PLIST_RELPATHS = (
    os.path.join("var", "run", "com.apple.coresimulator.audio.plist"),
    os.path.join("var", "run", "simulatoraudio", "audiosettings.plist"),
)


def seed_audio_plists(data):
    """Seed minimal empty binary plists for SIMULATOR_AUDIO_DEVICES_PLIST_PATH and SIMULATOR_AUDIO_SETTINGS_PATH if missing."""
    paths = []
    for rel in AUDIO_PLIST_RELPATHS:
        path = os.path.join(data, rel)
        if not os.path.isfile(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                plistlib.dump({}, f, fmt=plistlib.FMT_BINARY)
        paths.append(path)
    return tuple(paths)


LAUNCH_PLIST_DIRS = (
    ("System", "Library", "LaunchDaemons"),
    ("System", "Library", "LaunchAngels"),
    ("System", "Library", "LaunchAgents"),
    ("Library", "LaunchDaemons"),
    ("Library", "LaunchAgents"),
    ("Developer", "Library", "LaunchDaemons"),
    ("Developer", "Library", "LaunchAgents"),
)


def resolve_daemon_plist(simroot, label):
    """Find a launchd job plist across standard Launch* directories, with case-insensitive filename and plist Label/CFBundleIdentifier fallbacks."""
    fname = label + ".plist"
    dirs = [os.path.join(simroot, *parts) for parts in LAUNCH_PLIST_DIRS]
    for d in dirs:
        path = os.path.join(d, fname)
        if os.path.isfile(path):
            return path
    fname_lower = fname.lower()
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for entry in sorted(os.listdir(d)):
            if entry.lower() == fname_lower:
                path = os.path.join(d, entry)
                if os.path.isfile(path):
                    return path
    label_lower = label.lower()
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for entry in sorted(os.listdir(d)):
            if not entry.lower().endswith(".plist"):
                continue
            path = os.path.join(d, entry)
            if not os.path.isfile(path):
                continue
            try:
                with open(path, "rb") as fh:
                    job = plistlib.load(fh)
            except Exception:
                continue
            if not isinstance(job, dict):
                continue
            jlabel = job.get("Label")
            jbid = job.get("CFBundleIdentifier")
            if (isinstance(jlabel, str) and jlabel.lower() == label_lower) or (
                isinstance(jbid, str) and jbid.lower() == label_lower
            ):
                return path
    return os.path.join(simroot, *LAUNCH_PLIST_DIRS[0], fname)


def _launchdaemon_plists(simroot, labels):
    out = []
    for label in labels:
        p = resolve_daemon_plist(simroot, label)
        if os.path.isfile(p):
            out.append(p)
    return out


def voiceover_jobs(simroot):
    """14.INIX-815: on-demand LaunchDaemon plists needed for VoiceOver UI tests (AccessibilityUIServer is already served as a LaunchAngel)."""
    return _launchdaemon_plists(simroot, VOICEOVER_DAEMON_LABELS)


def sharesheet_jobs(simroot):
    """Return the runtime plists for the ShareSheet on-demand daemons."""
    return _launchdaemon_plists(simroot, SHARESHEET_DAEMON_LABELS)


def jobset_xpc_paths(simroot, cat):
    """10.INIX-830: resolve curated jobSet xpcPaths directories that exist under simroot."""
    simroot = os.path.abspath(simroot)
    paths, seen = [], set()
    for rel in cat.get("xpcPaths", []):
        d = os.path.join(simroot, rel.lstrip("/"))
        if os.path.isdir(d) and d not in seen:
            seen.add(d)
            paths.append(d)
    return paths


def direct_app_job(xpc_name, exe, bid=""):
    """10.INIX-830: synthetic launchd app job plist for an app started directly by lshost beside runningboardd (no SpringBoard)."""
    job = {
        "Label": xpc_name,
        "Program": exe,
        "POSIXSpawnType": "App",
        "ServiceType": 4,
        "RunAtLoad": False,
        "KeepAlive": False,
        "EnableTransactions": False,
        "_AdditionalProperties": {"RunningBoard": {"Managed": True, "Reported": True}},
    }
    if bid:
        job["CFBundleIdentifier"] = bid
    return job


def direct_app_job_words(logs, bid, exe, xpc_name, daemons):
    """10.INIX-830: XPC_SERVICE_NAME and LSHOST_JOB words so lshost records a direct app as an app job (service-type 4, bundle-id) for runningboardd."""
    if "com.apple.runningboardd" not in daemons:
        return []
    ap = os.path.join(logs, "app-%s.plist" % bid)
    job = direct_app_job(xpc_name, exe, bid)
    with open(ap, "wb") as fh:
        plistlib.dump(job, fh)
    jw = lshost_job_word(ap, job)
    return ["XPC_SERVICE_NAME=" + xpc_name] + ([jw] if jw else [])


def _add_app_xpc_dirs(add_dir, app_abs):
    """Collect existing XPCServices directories inside an app bundle and its .appex PlugIns."""
    add_dir(os.path.join(app_abs, "XPCServices"))
    plugins = os.path.join(app_abs, "PlugIns")
    if os.path.isdir(plugins):
        for entry in sorted(os.listdir(plugins)):
            if entry.endswith(".appex"):
                add_dir(os.path.join(plugins, entry, "XPCServices"))


def sharesheet_xpc_paths(simroot, app_bundles=()):
    """14.INIX-815 / 10.466: curated XPCServices directories for ShareSheet / SharingUIService / UIKit and host app / .appex bundles.

    Returns only existing XPCServices directories (never PrivateFrameworks itself) so lshost never scans the full runtime.
    """
    simroot = os.path.abspath(simroot)
    paths, seen = [], set()

    def add_dir(d):
        if os.path.isdir(d) and d not in seen:
            seen.add(d)
            paths.append(d)

    for rel_fw in SHARESHEET_FRAMEWORK_DIRS:
        fw = os.path.join(simroot, rel_fw)
        add_dir(os.path.join(fw, "XPCServices"))
        add_dir(os.path.join(fw, "Versions", "A", "XPCServices"))
    for rel_app in SHARESHEET_SYSTEM_APP_DIRS:
        sys_app = os.path.join(simroot, rel_app)
        if os.path.isdir(sys_app):
            _add_app_xpc_dirs(add_dir, sys_app)
    for app in app_bundles:
        _add_app_xpc_dirs(add_dir, os.path.abspath(app))
    return paths


def sharesheet_extension_prefixes(app_bundles=()):
    """10.466: curated LSHOST_EXTENSIONS prefixes for ShareSheet, SharingUIService, and installed .appex bundle IDs."""
    out = list(SHARESHEET_EXTENSION_PREFIXES)
    seen = set(out)
    for app in app_bundles:
        plugins = os.path.join(os.path.abspath(app), "PlugIns")
        if not os.path.isdir(plugins):
            continue
        for entry in sorted(os.listdir(plugins)):
            if not entry.endswith(".appex"):
                continue
            plist_path = os.path.join(plugins, entry, "Info.plist")
            if not os.path.isfile(plist_path):
                continue
            try:
                bid = plistlib.load(open(plist_path, "rb")).get("CFBundleIdentifier")
            except Exception:
                continue
            if isinstance(bid, str) and bid and bid not in seen:
                seen.add(bid)
                out.append(bid)
    return out


def webkit_xpc_paths(simroot, app_bundles=(), include_safari=False):
    """10.466: curated WebKit (and optional Mobile Safari) XPCServices directories that exist under simroot."""
    simroot = os.path.abspath(simroot)
    paths, seen = [], set()

    def add_dir(d):
        if os.path.isdir(d) and d not in seen:
            seen.add(d)
            paths.append(d)

    for rel in WEBKIT_XPC_DIRS:
        add_dir(os.path.join(simroot, rel))
    if include_safari:
        for rel_fw in SAFARI_FRAMEWORK_DIRS:
            fw = os.path.join(simroot, rel_fw)
            add_dir(os.path.join(fw, "XPCServices"))
            add_dir(os.path.join(fw, "Versions", "A", "XPCServices"))
    for app in app_bundles:
        _add_app_xpc_dirs(add_dir, os.path.abspath(app))
    return paths


def webkit_extension_prefixes(bid=""):
    """10.466: curated LSHOST_EXTENSIONS prefixes for WebKit (and Mobile Safari when launching com.apple.mobilesafari)."""
    return MOBILE_SAFARI_EXTENSION_PREFIXES if bid == MOBILE_SAFARI_BUNDLE_ID else WEBKIT_EXTENSION_PREFIXES


def voiceover_extension_prefixes():
    """Curated LSHOST_EXTENSIONS prefixes for VoiceOver / TextToSpeech AUSP extensions."""
    return VOICEOVER_EXTENSION_PREFIXES


def merge_lshost_extensions(env, prefixes):
    """Merge comma-separated LSHOST_EXTENSIONS prefixes into env without overriding '*' / '1' or duplicating entries."""
    cur = env.get("LSHOST_EXTENSIONS", "").strip()
    if cur in ("1", "*"):
        return
    items = [p.strip() for p in cur.split(",") if p.strip()]
    seen = set(items)
    for p in prefixes:
        if p and p not in seen:
            seen.add(p)
            items.append(p)
    if items:
        env["LSHOST_EXTENSIONS"] = ",".join(items)


def springboard_prefs_test():
    bad = []; t = tempfile.mkdtemp(prefix="simlaunch-prefs."); island = {"SBSuppressDynamicIslandCompletely": True}
    try:
        folder = os.path.join(t, "Library/Preferences"); os.makedirs(folder)
        some = {"shellPreferences": {"One": True}, "shellBundleId": "a.shell"}
        for cat, springboard, no_island, want in (({}, True, True, {"com.apple.springboard.plist": island}), ({}, True, False, {}), ({}, False, False, {}),
                                                  (some, True, False, {"a.shell.plist": {"One": True}}), (some, True, True, {"a.shell.plist": dict(island, One=True)}),
                                                  (some, False, False, {})):
            write_shell_preferences(t, cat, springboard, no_island); got = {}
            for name in os.listdir(folder):
                with open(os.path.join(folder, name), "rb") as f: got[name] = plistlib.load(f)
                os.unlink(os.path.join(folder, name))
            if got != want: bad.append("%r instead of %r" % (got, want))
        for name, jobset in (("coresim_catalogue.json", "springboard"), ("coresim_catalogue_tvos.json", "pineboard"),
                             ("coresim_catalogue_watchos.json", "carousel"), ("coresim_catalogue_xros.json", "surfboard")):
            with open(os.path.join(HERE, name)) as f: got = json.load(f)["jobSets"][jobset].get("shellPreferences")
            if got != ({"BKNoWatchdogs": True} if jobset == "surfboard" else None): bad.append("%s: %r" % (name, got))
    finally:
        shutil.rmtree(t, ignore_errors=True)
    for b in bad: print("simlaunch self-test: FAIL shell preferences " + b)
    print("simlaunch self-test: %s (the preferences that the system shell starts with)" % ("FAIL" if bad else "ok"))
    if bad: sys.exit(1)


def voiceover_prefs_test():
    """14.INIX-815: VoiceOver Groups preference, on-demand VoiceOver/ShareSheet daemons, and curated LSHOST_XPC_PATHS."""
    t = tempfile.mkdtemp(prefix="simlaunch-vo.")
    bad = []
    try:
        path = write_voiceover_groups_prefs(t)
        raw = open(path, "rb").read()
        p = plistlib.loads(raw)
        v = p.get("AXSVoiceOverNavigationStyle")
        if not (
            path == os.path.join(t, "Library", "Preferences", "com.apple.VoiceOverTouch.plist")
            and raw.startswith(b"bplist00")
            and type(v) is int
            and v == 1
        ):
            bad.append("VoiceOver Groups preference plist invalid")

        audio_paths = seed_audio_plists(t)
        for ap in audio_paths:
            araw = open(ap, "rb").read()
            if not (araw.startswith(b"bplist00") and plistlib.loads(araw) == {}):
                bad.append("audio plist invalid: %s" % ap)
        # Existing audio plist must not be overwritten.
        with open(audio_paths[0], "wb") as fh:
            plistlib.dump({"keep": 1}, fh, fmt=plistlib.FMT_BINARY)
        seed_audio_plists(t)
        if plistlib.loads(open(audio_paths[0], "rb").read()) != {"keep": 1}:
            bad.append("seed_audio_plists overwrote existing plist")

        sr = os.path.join(t, "sr")
        sld = os.path.join(sr, "System", "Library", "LaunchDaemons")
        sla = os.path.join(sr, "System", "Library", "LaunchAngels")
        os.makedirs(sld)
        os.makedirs(sla)
        labels = VOICEOVER_DAEMON_LABELS + SHARESHEET_DAEMON_LABELS
        for label in labels:
            job = {"Label": label, "Program": "/usr/libexec/" + label, "ProcessType": "Adaptive", "MachServices": {label: True}}
            if label == "com.apple.VoiceOverTouch":
                job["Disabled"] = True
                job["ProcessType"] = "Background"
                job["MachServices"] = {label: {"_ExperimentalNonLaunching": True}}
            elif label == "com.apple.accessibility.axAuditDaemon.deviceservice":
                job["EnvironmentVariables"] = {"DYLD_INSERT_LIBRARIES": "/existing/extra.dylib"}
            with open(os.path.join(sld, label + ".plist"), "wb") as fh:
                plistlib.dump(job, fh)
        with open(os.path.join(sla, "com.apple.AccessibilityUIServer.plist"), "wb") as fh:
            plistlib.dump({
                "Label": "com.apple.AccessibilityUIServer",
                "Program": "/System/Library/CoreServices/AccessibilityUIServer.app/AccessibilityUIServer",
                "ProcessType": "App",
                "MachServices": {"com.apple.AccessibilityUIServer": True},
            }, fh)
        tm_plist = os.path.join(t, "com.apple.testmanagerd.plist")
        with open(tm_plist, "wb") as fh:
            plistlib.dump({
                "Label": "com.apple.testmanagerd",
                "Program": "/Developer/usr/libexec/testmanagerd",
                "ProcessType": "Adaptive",
                "MachServices": {"com.apple.testmanagerd.control": True},
            }, fh)
        with open(os.path.join(sld, "com.apple.disabled.other.plist"), "wb") as fh:
            plistlib.dump({"Label": "com.apple.disabled.other", "Program": "/usr/libexec/other", "Disabled": True, "MachServices": {"com.apple.disabled.other": True}}, fh)
        vo_j = voiceover_jobs(sr)
        ss_j = sharesheet_jobs(sr)
        if len(vo_j) != len(VOICEOVER_DAEMON_LABELS) or len(ss_j) != len(SHARESHEET_DAEMON_LABELS):
            bad.append("unexpected job counts vo=%r ss=%r" % (vo_j, ss_j))
        fake_surf = ["/fake/libinix_iosurface.dylib"]
        fake_softmtl = "/fake/libinix_softmtl.dylib"
        vo_inserts = voiceover_job_inserts(fake_surf, {"INIX_SOFTMTL": fake_softmtl})
        if vo_inserts.get("com.apple.testmanagerd") != [fake_surf[0], fake_softmtl]:
            bad.append("voiceover_job_inserts missing softmtl for testmanagerd: %r" % (vo_inserts,))
        if vo_inserts.get("com.apple.VoiceOverTouch") != fake_surf:
            bad.append("voiceover_job_inserts unexpected VoiceOverTouch inserts: %r" % (vo_inserts,))
        vo_inserts_dedup = voiceover_job_inserts([fake_surf[0], fake_softmtl], {"INIX_SIM_SOFTMTL": fake_softmtl})
        if vo_inserts_dedup.get("com.apple.testmanagerd") != [fake_surf[0], fake_softmtl]:
            bad.append("voiceover_job_inserts duplicated softmtl: %r" % (vo_inserts_dedup,))
        if voiceover_job_inserts([], {}) is not None:
            bad.append("voiceover_job_inserts([], {}) should return None")
        lines = loaded_jobs(sr, FeatureFlags(sr), set(), os.path.join(t, "data"), vo_j + ss_j + [tm_plist], job_inserts=vo_inserts)
        labels = [l.split("\t")[0] for l in lines]
        if len(labels) != len(set(labels)):
            bad.append("duplicate labels in loaded_jobs: %r" % labels)
        by_label = {l.split("\t")[0]: l.split("\t") for l in lines}
        if "com.apple.disabled.other" in by_label:
            bad.append("non-extra disabled daemon should stay skipped")
        for label in VOICEOVER_DAEMON_LABELS + ("com.apple.pluginkit.pkd", "com.apple.sharingd"):
            if label not in by_label or by_label[label][5] != "1":
                bad.append("%s not served on demand (serves=1): %r" % (label, by_label.get(label)))
        vo_nl = by_label["com.apple.VoiceOverTouch"][4].split("|")[8]
        if vo_nl:
            bad.append("VoiceOverTouch extra job kept nonlaunching endpoints: %r" % vo_nl)
        for label in ("com.apple.VoiceOverTouch", "com.apple.AccessibilityUIServer"):
            env_words = by_label[label][3].split("\x1f")
            if "DYLD_INSERT_LIBRARIES=/fake/libinix_iosurface.dylib" not in env_words:
                bad.append("%s missing per-job iosurface insert: %r" % (label, env_words))
        tm_env = by_label["com.apple.testmanagerd"][3].split("\x1f")
        if "DYLD_INSERT_LIBRARIES=/fake/libinix_iosurface.dylib:/fake/libinix_softmtl.dylib" not in tm_env:
            bad.append("testmanagerd missing per-job iosurface+softmtl inserts: %r" % (tm_env,))
        audit_env = by_label["com.apple.accessibility.axAuditDaemon.deviceservice"][3].split("\x1f")
        if "DYLD_INSERT_LIBRARIES=/fake/libinix_iosurface.dylib:/existing/extra.dylib" not in audit_env:
            bad.append("axAuditDaemon did not merge per-job iosurface insert: %r" % (audit_env,))
        sharing_env = by_label["com.apple.sharingd"][3].split("\x1f")
        if any(w.startswith("DYLD_INSERT_LIBRARIES=") for w in sharing_env):
            bad.append("sharingd unexpectedly received DYLD_INSERT_LIBRARIES: %r" % (sharing_env,))

        # Per-job INIX_JOB_ENV_<label> merges DYLD_INSERT_LIBRARIES and extra env vars into loaded jobs too.
        env_key = "INIX_JOB_ENV_com_apple_VoiceOverTouch"
        prev_job_env = os.environ.get(env_key)
        os.environ[env_key] = "DYLD_INSERT_LIBRARIES=/fake/oslog_tap.dylib INIX_SOFTMTL_OSLOG=1"
        try:
            lines_env = loaded_jobs(sr, FeatureFlags(sr), set(), os.path.join(t, "data"), vo_j, job_inserts=vo_inserts)
        finally:
            if prev_job_env is None:
                os.environ.pop(env_key, None)
            else:
                os.environ[env_key] = prev_job_env
        by_label_env = {l.split("\t")[0]: l.split("\t") for l in lines_env}
        vot_env = by_label_env["com.apple.VoiceOverTouch"][3].split("\x1f")
        if "DYLD_INSERT_LIBRARIES=/fake/libinix_iosurface.dylib:/fake/oslog_tap.dylib" not in vot_env or "INIX_SOFTMTL_OSLOG=1" not in vot_env:
            bad.append("VoiceOverTouch did not merge INIX_JOB_ENV: %r" % (vot_env,))

        # Curated XPC paths: only existing framework/app/appex XPCServices directories, never PrivateFrameworks itself.
        if sharesheet_xpc_paths(sr) != []:
            bad.append("empty simroot returned non-empty xpc paths")
        ss_xpc = os.path.join(sr, "System", "Library", "PrivateFrameworks", "ShareSheet.framework", "XPCServices")
        ui_xpc = os.path.join(sr, "System", "Library", "Frameworks", "UIKit.framework", "XPCServices")
        os.makedirs(ss_xpc)
        os.makedirs(ui_xpc)
        app = os.path.join(t, "Host.app")
        app_xpc = os.path.join(app, "XPCServices")
        appex_xpc = os.path.join(app, "PlugIns", "ShareExt.appex", "XPCServices")
        os.makedirs(app_xpc)
        os.makedirs(appex_xpc)
        got_paths = sharesheet_xpc_paths(sr, [app, app])
        want_paths = [ss_xpc, ui_xpc, app_xpc, appex_xpc]
        if got_paths != want_paths:
            bad.append("sharesheet_xpc_paths=%r, want %r" % (got_paths, want_paths))
        if any(x.endswith("PrivateFrameworks") for x in got_paths):
            bad.append("sharesheet_xpc_paths must never include PrivateFrameworks root")
        wk_xpc = os.path.join(sr, "System", "Library", "Frameworks", "WebKit.framework", "XPCServices")
        os.makedirs(wk_xpc)
        js_paths = jobset_xpc_paths(sr, {"xpcPaths": ["/System/Library/Frameworks/WebKit.framework/XPCServices", "/System/Library/Frameworks/Missing.framework/XPCServices", "/System/Library/Frameworks/WebKit.framework/XPCServices"]})
        if js_paths != [wk_xpc]:
            bad.append("jobset_xpc_paths=%r, want %r" % (js_paths, [wk_xpc]))
        # 10.466: SharingUIService.app XPCServices, ShareSheet extension prefixes, WebKit/Safari XPC paths and LSHOST_EXTENSIONS merging.
        su_xpc = os.path.join(sr, "Applications", "SharingUIService.app", "XPCServices")
        os.makedirs(su_xpc)
        if su_xpc not in sharesheet_xpc_paths(sr, [app]):
            bad.append("sharesheet_xpc_paths missed SharingUIService.app/XPCServices")
        with open(os.path.join(app, "PlugIns", "ShareExt.appex", "Info.plist"), "wb") as fh:
            plistlib.dump({"CFBundleIdentifier": "uk.co.dynacom.test.share"}, fh)
        ss_ext = sharesheet_extension_prefixes([app])
        if "com.apple.SharingUIService" not in ss_ext or "uk.co.dynacom.test.share" not in ss_ext:
            bad.append("sharesheet_extension_prefixes=%r" % (ss_ext,))
        saf_xpc = os.path.join(sr, "System", "Library", "Frameworks", "SafariServices.framework", "XPCServices")
        os.makedirs(saf_xpc)
        if webkit_xpc_paths(sr) != [wk_xpc]:
            bad.append("webkit_xpc_paths(non-safari)=%r" % (webkit_xpc_paths(sr),))
        if webkit_xpc_paths(sr, include_safari=True) != [wk_xpc, saf_xpc]:
            bad.append("webkit_xpc_paths(safari)=%r" % (webkit_xpc_paths(sr, include_safari=True),))
        env_ext = {"LSHOST_EXTENSIONS": "com.apple.WebKit."}
        merge_lshost_extensions(env_ext, webkit_extension_prefixes(MOBILE_SAFARI_BUNDLE_ID))
        merge_lshost_extensions(env_ext, ss_ext)
        if env_ext["LSHOST_EXTENSIONS"].split(",")[:4] != ["com.apple.WebKit.", "com.apple.mobilesafari.", "com.apple.ShareSheet.", "com.apple.SharingUIService"]:
            bad.append("merge_lshost_extensions=%r" % (env_ext,))
        vo_ext_env = {}
        merge_lshost_extensions(vo_ext_env, voiceover_extension_prefixes())
        vo_ext_items = vo_ext_env.get("LSHOST_EXTENSIONS", "").split(",")
        for want_p in ("com.apple.speech.", "com.apple.ax.", "com.apple.texttospeech.", "com.apple.TextToSpeech."):
            if want_p not in vo_ext_items:
                bad.append("voiceover_extension_prefixes missing %s: %r" % (want_p, vo_ext_items))
        wild = {"LSHOST_EXTENSIONS": "*"}
        merge_lshost_extensions(wild, ss_ext)
        if wild["LSHOST_EXTENSIONS"] != "*":
            bad.append("merge_lshost_extensions clobbered wildcard: %r" % (wild,))
    finally:
        shutil.rmtree(t, ignore_errors=True)
    for b in bad: print("simlaunch self-test: FAIL vo/sharesheet " + b)
    print("simlaunch self-test: %s (VoiceOver Groups and ShareSheet wiring)" % ("FAIL" if bad else "ok"))
    if bad: sys.exit(1)


def newest_frame(frame_dir):
    """Return the latest completed frame, or None if the directory is unavailable."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)  # python3 -I leaves out the script's folder
    import sfbraw2png

    try:
        return sfbraw2png.newest_frame(frame_dir)
    except OSError:
        return None


def take_screenshot(frame_dir, dest, size, *, state=None):
    """Write the latest completed frame as a PNG, or return None before the first dump."""
    if HERE not in sys.path: sys.path.insert(0, HERE)   # python3 -I leaves out the script's folder
    import sfbraw2png
    frame_pid = min_mtime = None
    if state is not None:
        from iosnap import current_frame_writer
        frame_pid, _, min_mtime = current_frame_writer(state)
    try:
        frame = sfbraw2png.newest_frame(frame_dir, frame_pid=frame_pid, min_mtime=min_mtime)
    except FileNotFoundError:
        return None
    if frame is None:
        return None
    w, h, _, _ = sfbraw2png.convert(frame, dest, size=size)
    return w, h, frame


def publish_screenshot_state(dev, udid, bid, frame_dir, size, ctl, *, frame_pid, log, executable):
    """Publish the live device's framebuffer source for simctl io."""
    path = os.path.join(dev, "sim-launch.json")
    state = {"pid": os.getpid(), "udid": udid, "frameDir": frame_dir, "bundleId": bid, "size": size,
             "framePid": frame_pid, "launchLog": log, "frameExecutable": executable}
    if ctl is not None:
        state["ctl"] = ctl
    with open(path + ".part", "w") as f:
        json.dump(state, f)
    os.replace(path + ".part", path)
    return path


def png_size(path):
    """14.INIX-921: (width, height) from the IHDR of a PNG file; ValueError when it is not one."""
    with open(path, "rb") as fh: head = fh.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR": raise ValueError("%s is not a PNG" % path)
    return struct.unpack(">II", head[16:24])


def simctl_screenshot_test(base):
    """Run the screenshot CLI with live test writers and synthetic swapchain dumps."""
    executable = "/runtime/usr/libexec/backboardd"
    # Match dxrun's guest argument and keep both writers alive until their stdin closes.
    command = [sys.executable, "-c", "import sys; sys.stdin.buffer.read()", "--", executable]
    with (subprocess.Popen(command, stdin=subprocess.PIPE) as writer,
          subprocess.Popen(command, stdin=subprocess.PIPE, start_new_session=True) as other_writer):
        simctl_screenshot_cases(base, executable, writer.pid, other_writer.pid)
    exited_main_thread_screenshot(base, executable)


def exited_main_thread_screenshot(base, executable):
    """mo-4zvmmv: a frame writer whose main thread called dispatch_main() (visionOS's wakeboardd) still runs; one that was killed does not."""
    from iosnap import SnapError, current_frame_writer, live_task, pid_alive

    code = ("import ctypes, sys, threading, time\nthreading.Thread(target=time.sleep, args=(60,), daemon=True).start()\n"
            "print('up', flush=True)\nctypes.CDLL(None).pthread_exit(None)")
    log = os.path.join(base, "exited-main.log")
    with subprocess.Popen([sys.executable, "-I", "-c", code, "--", executable], stdout=subprocess.PIPE) as writer:
        try:
            assert writer.stdout.readline() == b"up\n"
            if not wait_proc(writer.pid, lambda _, state: state == "Z"):
                raise AssertionError("the writer's main thread did not end")
            with open(log, "w") as f:
                f.write(f"lshost: spawned {executable} pid {writer.pid}\n")
            state = {"pid": os.getpid(), "launchLog": log, "frameExecutable": executable}
            assert pid_alive(writer.pid) and live_task(writer.pid) != writer.pid
            assert current_frame_writer(state)[0] == writer.pid
            try:
                current_frame_writer(dict(state, frameExecutable="/runtime/usr/libexec/other"))
                raise AssertionError("another program was taken for the frame writer")
            except SnapError:
                pass
        finally:
            writer.kill()
    try:
        current_frame_writer(state)
        raise AssertionError("a killed frame writer counted as running")
    except SnapError as e:
        assert "is not running" in str(e), e


def simctl_screenshot_cases(base, executable, writer, other_writer):
    home = os.path.join(base, "devices")
    udid = "A0000000-0000-0000-0000-000000000001"
    dev = os.path.join(home, udid)
    frames = os.path.join(dev, "frames")
    os.makedirs(frames)
    log = os.path.join(dev, "launch.log")
    with open(log, "w") as f:
        f.write(f"lshost: spawned {executable} pid {writer}\n")
    state_path = publish_screenshot_state(dev, udid, "test.app", frames, [2, 1], None,
                                          frame_pid=writer, log=log, executable=executable)
    env = dict(os.environ, SIM_LAUNCH_HOME=home)
    cli = [sys.executable, "-I", os.path.join(HERE, "simctl.py"), "io"]
    output = os.path.join(base, "io.png")
    frame = os.path.join(frames, f"sfbframe-{writer}-last.raw")

    def capture(*args, device=udid):
        return subprocess.run(cli + [device, "screenshot", *args], env=env, capture_output=True, timeout=5)

    header = struct.pack("<5I", 0x46424653, 2, 1, 12, 0x42475241)
    for payload, error in ((None, b"no completed swapchain frame"),
                           (b"", b"incomplete frame header"),
                           (header, b"frame payload length")):
        if payload is not None:
            with open(frame, "wb") as f:
                f.write(payload)
        result = capture(output)
        assert result.returncode == 1 and error in result.stderr, result
        assert not os.path.exists(output)
    pixels = bytes((1, 2, 3, 255, 4, 5, 6, 128))
    with open(frame, "wb") as f:
        f.write(header + pixels + bytes(4) + struct.pack("<Q", 123))
    numbered = os.path.join(frames, f"sfbframe-{writer}-seq-00000000001.raw")
    with open(numbered, "wb") as f:
        f.write(header + bytes(12))
    later = os.stat(frame).st_mtime + 2
    os.utime(numbered, (later, later))

    result = capture(output, device=udid.lower())
    assert result.returncode == 0 and not result.stdout, result
    assert png_size(output) == (2, 1)
    with open(output, "rb") as f:
        png = f.read()
    offset = png.index(b"IDAT")
    length = struct.unpack_from(">I", png, offset - 4)[0]
    assert zlib.decompress(png[offset + 4:offset + 4 + length]) == bytes((0, 3, 2, 1, 255, 6, 5, 4, 128))
    result = capture("--type=png", "--mask=ignored", "-", device="booted")
    assert result.returncode == 0 and result.stdout == png and not result.stderr, result
    result = capture("--type=png", os.path.join(base, "no-extension"))
    assert result.returncode == 0, result
    for display in (("--display=internal",), ("--display", "internal")):
        result = capture(*display, "-")
        assert result.returncode == 0 and result.stdout == png and not result.stderr, result
    for display in (("--display=external",), ("--display", "external")):
        result = capture(*display, output)
        assert result.returncode == 64 and not result.stdout and b"unsupported display 'external'" in result.stderr, result
    for option in ("--type=jpeg", "--mask=alpha"):
        result = capture(option, output)
        assert result.returncode == 64 and option.encode() in result.stderr, result
    for target in (frames, os.path.join(base, "missing-parent", "out.png")):
        result = capture("--type=png", target)
        assert result.returncode == 1 and b"simctl.py io:" in result.stderr, result
    with open(frame, "wb") as f:
        f.write(struct.pack("<5I", 0x46424653, 1, 1, 4, 0x42475241) + bytes(4))
    result = capture(output)
    assert result.returncode == 1 and b"the screen is 2x1" in result.stderr, result
    with open(output, "rb") as f:
        assert f.read() == png
    assert not any(name.startswith(".screenshot-") for name in os.listdir(base))

    other_udid = "A0000000-0000-0000-0000-000000000002"
    other_dev = os.path.join(home, other_udid)
    os.makedirs(other_dev)
    other_log = os.path.join(other_dev, "launch.log")
    with open(other_log, "w") as f:
        f.write(f"lshost: spawned {executable} pid {other_writer}\nlshost: spawned /app pid {writer}\n")
    publish_screenshot_state(other_dev, other_udid, "test.app", frames, [2, 1], None,
                             frame_pid=other_writer, log=other_log, executable=executable)

    with open(frame, "wb") as f:
        f.write(header + pixels + bytes(4))
    other_frame = os.path.join(frames, f"sfbframe-{other_writer}-last.raw")
    result = capture("-", device=other_udid)
    assert result.returncode == 1 and not result.stdout and b"no completed swapchain frame" in result.stderr, result
    with open(other_frame, "wb") as f:
        f.write(header + bytes(12))
    first = capture("-")
    second = capture("-", device=other_udid)
    assert first.returncode == 0 and first.stdout == png, first
    assert second.returncode == 0, second
    offset = second.stdout.index(b"IDAT")
    length = struct.unpack_from(">I", second.stdout, offset - 4)[0]
    assert zlib.decompress(second.stdout[offset + 4:offset + 4 + length]) == bytes(9)

    with open(state_path) as f:
        state = json.load(f)
    state.pop("framePid")
    invalid_states = [state] + [dict(state, framePid=pid) for pid in (None, True, 0, -1, "123", 1.5, 2**31)]
    for invalid in invalid_states:
        with open(state_path, "w") as f:
            json.dump(invalid, f)
        result = capture(output)
        assert result.returncode == 1 and not result.stdout and b"invalid frame writer PID" in result.stderr, result
        with open(output, "rb") as f:
            assert f.read() == png

    with subprocess.Popen([sys.executable, "-c", "pass"]) as old_writer:
        old_writer.wait(timeout=5)
        with open(log, "w") as f:
            f.write(f"lshost: spawned {executable} pid {old_writer.pid}\n")
        publish_screenshot_state(dev, udid, "test.app", frames, [2, 1], None,
                                 frame_pid=old_writer.pid, log=log, executable=executable)
        old_frame = os.path.join(frames, f"sfbframe-{old_writer.pid}-last.raw")
        with open(old_frame, "wb") as f:
            f.write(header + bytes(12))
        os.utime(old_frame, (1, 1))

    result = capture(output)
    assert result.returncode == 1 and not result.stdout and b"frame writer" in result.stderr and b"is not running" in result.stderr, result
    with open(output, "rb") as f:
        assert f.read() == png
    unrelated_pid = os.getpid()
    with open(log, "a") as f:
        f.write(f"lshost: loaded job com.apple.backboardd started: pid {unrelated_pid} (run 2)\n")
    with open(os.path.join(frames, f"sfbframe-{unrelated_pid}-last.raw"), "wb") as f:
        f.write(header + bytes(12))
    result = capture(output)
    assert result.returncode == 1 and not result.stdout and b"does not belong to this sim-launch" in result.stderr, result
    with open(output, "rb") as f:
        assert f.read() == png

    # The state still names the old writer when readiness completes.
    with open(state_path) as f:
        state = json.load(f)
    with open(log, "a") as f:
        f.write(f"lshost: loaded job com.apple.backboardd started: pid {writer} (run 3)\n")

    # Simulate a dump left behind by a previous process with the same PID.
    os.utime(frame, (1, 1))
    result = capture(output)
    assert result.returncode == 1 and not result.stdout and b"no completed swapchain frame" in result.stderr, result
    assert take_screenshot(frames, output, state["size"], state=state) is None
    with open(output, "rb") as f:
        assert f.read() == png

    with open(frame, "wb") as f:
        f.write(header + pixels + bytes(4))
    check_subsecond_screenshot_cutoff(home, udid, writer, state, frame, output, png)
    result = capture("-")
    assert result.returncode == 0 and result.stdout == png, result
    assert take_screenshot(frames, output, state["size"], state=state) == (2, 1, frame)
    with open(output, "rb") as f:
        assert f.read() == png


def check_subsecond_screenshot_cutoff(home, udid, writer, state, frame, output, png):
    from contextlib import redirect_stderr
    from io import StringIO
    from unittest.mock import patch

    from iosnap import proc_stat_fields
    from simctl import cmd_io

    with open("/proc/stat", "rb") as f:
        boot_seconds = next(int(line.split()[1]) for line in f if line.startswith(b"btime "))
    start_ticks = int(proc_stat_fields(writer)[19])
    ticks_per_second = os.sysconf("SC_CLK_TCK")
    # Set the boot epoch well inside the second that /proc/stat reports.
    boot_epoch = boot_seconds + 0.875
    start_time = boot_epoch + start_ticks / ticks_per_second
    original = os.stat(frame)
    try:
        with (patch.object(time, "time", return_value=boot_epoch + 10_000),
              patch.object(time, "clock_gettime", return_value=10_000),
              patch.dict(os.environ, SIM_LAUNCH_HOME=home)):
            stale = start_time - 0.7
            os.utime(frame, (stale, stale))
            stderr = StringIO()
            # The first wall-clock sample precedes a one-second stall.
            with (patch.object(time, "time", side_effect=[boot_epoch + 10_000, boot_epoch + 10_001]),
                  patch.object(time, "clock_gettime", side_effect=[10_000, 10_001, 10_001, 10_001]) as clock,
                  redirect_stderr(stderr)):
                result = cmd_io([udid, "screenshot", output])
            assert result == 1 and "no completed swapchain frame" in stderr.getvalue(), stderr.getvalue()
            assert clock.call_count == 4
            with open(output, "rb") as f:
                assert f.read() == png
            assert take_screenshot(state["frameDir"], output, state["size"], state=state) is None
            with open(output, "rb") as f:
                assert f.read() == png

            fresh = start_time + 1 / ticks_per_second
            os.utime(frame, (fresh, fresh))
            stalled_reads = list(range(10_000, 10_016))
            stderr = StringIO()
            with (patch.object(time, "time", side_effect=[boot_epoch + b for b in stalled_reads[::2]]),
                  patch.object(time, "clock_gettime", side_effect=stalled_reads) as clock,
                  redirect_stderr(stderr)):
                result = cmd_io([udid, "screenshot", output])
            assert result == 1 and "cannot sample the boot time" in stderr.getvalue(), stderr.getvalue()
            assert clock.call_count == 16
            with open(output, "rb") as f:
                assert f.read() == png

            with redirect_stderr(StringIO()):
                assert cmd_io([udid, "screenshot", output]) == 0
            assert take_screenshot(state["frameDir"], output, state["size"], state=state) == (2, 1, frame)
    finally:
        os.utime(frame, ns=(original.st_atime_ns, original.st_mtime_ns))


def screenshot_test():
    base = tempfile.mkdtemp(prefix="simlaunch-shot.")
    bad = []
    try:
        fd = os.path.join(base, "frames"); os.makedirs(fd)
        dst = os.path.join(base, "out.png")
        if take_screenshot(fd, dst, (2, 2)) is not None or os.path.exists(dst): bad.append("a frame was found in an empty directory")
        if take_screenshot(os.path.join(base, "none"), dst, (2, 2)) is not None: bad.append("a frame was found in a missing directory")
        def frame(name, w, h, b, age):
            p = os.path.join(fd, name)
            open(p, "wb").write(struct.pack("<5I", 0x46424653, w, h, w * 4, int.from_bytes(b"BGRA", "big")) + bytes([b, 0, 0, 255]) * (w * h))
            os.utime(p, (time.time() - age, time.time() - age))
        frame("sfbframe-10-last.raw", 2, 2, 1, 100); frame("sfbframe-20-last.raw", 2, 2, 7, 10)
        frame("sfbframe-30-60.raw", 2, 2, 9, 0)   # a numbered frame is never the last one
        got = take_screenshot(fd, dst, (2, 2))
        if not got or got[:2] != (2, 2) or os.path.basename(got[2]) != "sfbframe-20-last.raw": bad.append("the newest last frame was not chosen: %r" % (got,))
        else:
            png = open(dst, "rb").read(); i = png.index(b"IDAT"); n = struct.unpack(">I", png[i - 4:i])[0]
            raw = zlib.decompress(png[i + 4:i + 4 + n])
            if raw[1:5] != bytes([0, 0, 7, 255]): bad.append("the pixel bytes are %r (BGRA 7,0,0,255 is RGBA 0,0,7,255)" % (raw[1:5],))
        os.unlink(dst)
        try: take_screenshot(fd, dst, (1206, 2622)); bad.append("a frame of another size was accepted")
        except ValueError: pass
        if os.path.exists(dst) or os.path.exists(dst + ".part"): bad.append("a wrong-size frame left a file behind")
        simctl_screenshot_test(base)
        # the option's usage rules (exit 2, before anything starts)
        # (14.INIX-921: without --springboard the option needs INIX_APPSNAP, which only the appshot lane builds, so the test runs without it)
        noenv = {k: v for k, v in os.environ.items() if k != "INIX_APPSNAP"}
        for args, why in (([ "--screenshot", os.path.join(base, "x.png"), "a.app"], "INIX_APPSNAP"), (["--springboard", "--until-exit", "--screenshot", "x.png", "a.app"], "--until-exit"),
                          (["--io-screenshots", "a.app"], "--io-screenshots needs --springboard"), (["--until-exit", "--done-file", "done", "a.app"], "--done-file does not go with"), (["--springboard", "--io-screenshots", "--screenshot", "x.png", "a.app"], "--io-screenshots does not go with"),
                          (["--ax-translator", "5", "a.app"], "--ax-translator needs --springboard"), (["--springboard", "--ax-translator", "soon", "a.app"], "--ax-translator takes SECONDS"),
                          (["--springboard", "--ax-max-depth", "4", "a.app"], "--ax-max-depth and --ax-max-nodes need --ax-translator"),
                          (["--springboard", "--ax-translator", "0", "--ax-max-depth", "0", "a.app"], "--ax-max-depth takes an integer in 1..64"),
                          (["--springboard", "--ax-translator", "0", "--ax-max-depth", "65", "a.app"], "--ax-max-depth takes an integer in 1..64"),
                          (["--springboard", "--ax-translator", "0", "--ax-max-nodes", "0", "a.app"], "--ax-max-nodes takes an integer in 1..10000"),
                          (["--springboard", "--ax-translator", "0", "--ax-max-nodes", "10001", "a.app"], "--ax-max-nodes takes an integer in 1..10000")):
            r = subprocess.run([sys.executable, "-I", os.path.abspath(__file__)] + args, capture_output=True, text=True, env=noenv)
            if r.returncode != 2 or why not in r.stderr: bad.append("%s: exit %d, stderr %r" % (args, r.returncode, r.stderr[-200:]))
        sp = os.path.join(HERE, "..", "..", ".github", "actions", "setup", "setup.sh")
        # 14.INIX-921: the in-app snapshot's size check reads the PNG header
        w2 = os.path.join(base, "w.png")
        open(w2, "wb").write(b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 1206, 2622) + bytes(9))
        if png_size(w2) != (1206, 2622): bad.append("png_size read %r from a 1206x2622 header" % (png_size(w2),))
        open(w2, "wb").write(b"not a png at all, but long enough")
        try: png_size(w2); bad.append("png_size accepted a file that is not a PNG")
        except ValueError: pass
        # Both the setup action and image use dr_sim_tools to install sim-launch and its imports.
        if os.path.isfile(sp):
            with open(sp) as f:
                setup = f.read()
            if 'dr_sim_tools "$INIX_HOME"' not in setup:
                bad.append("setup.sh does not install simulator tools")
            with open(os.path.join(HERE, "..", "xcodeproj-ingest", "developer_root.sh")) as f:
                installer = f.read()
            for module in ("dxengine.py", "sfbraw2png.py", "iosnap.py"):
                if f'{module}" "$1/bin/{module}"' not in installer:
                    bad.append(f"dr_sim_tools does not copy {module} beside sim-launch")
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("simlaunch self-test: %s (--screenshot: frame choice, PNG, size check, usage)" % ("FAIL" if bad else "ok"))
    for b in bad: print("  FAIL " + b)
    if bad: sys.exit(1)


def bridge_job(prog):
    """14.INIX-865: the job plist of CoreSimulator's bridge for a device, as the runtime's launchd_sim has it: the stand-in at PROG (a host path,
    RootedSimulatorPath) runs as /usr/libexec/CoreSimulatorBridge, with the notification events and the Mach services of the real job"""
    n = lambda k: {"Notification": k}
    return {"KeepAlive": True, "Label": BRIDGE_LABEL,
            "LaunchEvents": {"com.apple.notifyd.matching": {k: n(k) for k in (
                "com.apple.backboardd.safetosetidletimer", "com.apple.CoreSimulator.audio.devices_changed", "com.apple.springboard.ringerstate",
                "com.apple.springboard.volumestate", "CSLSCarouselLaunchDidHideLogoNotification")}},
            "MachServices": {"com.apple.CoreSimulator.accessibility": True,
                             "com.apple.CoreSimulator.CoreSimulatorBridge.lifecycle_support": {"ResetAtClose": True},
                             "com.apple.CoreSimulator.darwin_notification_bridge": True, "com.apple.CoreSimulator.host_support": True,
                             "com.apple.CoreSimulator.SimPasteboardInterface": True},
            "Program": prog, "ProgramArguments": ["/usr/libexec/CoreSimulatorBridge"], "RootedSimulatorPath": True}


def launch_after_name(cat, bridge):
    """14.INIX-869: when the CoreSimulator bridge runs (--springboard), start it once lsd checks in com.apple.lsd.mapdb
    instead of waiting for SpringBoard's com.apple.frontboard.systemappservices (~100 s). The bridge runs its
    LaunchServices lookup and app install before opening FrontBoardServices, overlapping both with SpringBoard's start-up."""
    return "com.apple.lsd.mapdb" if bridge else cat.get("launchAfter")


def bridge_test():
    j = plistlib.loads(plistlib.dumps(bridge_job("/h/lib/simbridge")))
    bad = []
    if j["Label"] != BRIDGE_LABEL or j["Program"] != "/h/lib/simbridge" or j["RootedSimulatorPath"] is not True: bad.append("identity %r" % j)
    if j["ProgramArguments"] != ["/usr/libexec/CoreSimulatorBridge"]: bad.append("arguments")
    if len(j["LaunchEvents"]["com.apple.notifyd.matching"]) != 5 or len(j["MachServices"]) != 5: bad.append("events or services")
    if launch_after_name({"launchAfter": "com.apple.frontboard.systemappservices"}, "/h/lib/simbridge") != "com.apple.lsd.mapdb": bad.append("launch_after with bridge")
    if launch_after_name({"launchAfter": "com.apple.frontboard.systemappservices"}, None) != "com.apple.frontboard.systemappservices": bad.append("launch_after without bridge")
    if launch_after_name({}, None) is not None: bad.append("launch_after empty")
    with tempfile.TemporaryDirectory() as root:
        apps = os.path.join(root, "Applications")
        settings = os.path.join(apps, "Preferences.app")
        external = os.path.join(root, "External.app")
        os.makedirs(settings)
        os.mkdir(external)
        link = os.path.join(apps, "External.app")
        os.symlink(external, link)
        cryptex_apps = os.path.join(root, "System", "Cryptexes", "App", "System", "Applications")
        safari_real = os.path.join(cryptex_apps, "MobileSafari.app")
        os.makedirs(safari_real)
        safari_link = os.path.join(apps, "MobileSafari.app")
        os.symlink(safari_real, safari_link)
        assert bridge_app_location(settings, root) == (settings, [])
        assert bridge_app_location(safari_real, root) == (safari_real, [])
        assert bridge_app_location(safari_link, root) == (safari_real, [])
        assert bridge_app_location(external, root) == (None, [external])
        assert bridge_app_location(link, root) == (None, [link])
    for b in bad: print("simlaunch self-test: FAIL bridge job " + b)
    print("simlaunch self-test: %s (bridge job plist)" % ("FAIL" if bad else "ok"))
    if bad: sys.exit(1)


def bridge_app_location(src, simroot):
    """Return the registered system bundle, or the path to install before opening."""
    bundle = os.path.realpath(src)
    root = os.path.realpath(simroot)
    parent = os.path.dirname(bundle)
    for rel in SYSTEM_APP_DIRS:
        if parent == os.path.join(root, rel):
            return bundle, []
    return None, [src]


def testmanagerd_jobs(simroot, dest_dir):
    """14.INIX-813: on-demand job plists for iOS XCUITest under dxrun: Apple's testmanagerd (Developer/Library/LaunchDaemons/com.apple.testmanagerd.plist,
    with its Sockets names and com.apple.dt.xctestd.remote.runner merged into MachServices so lshost serves both Mach check-ins and launch_activate_socket)
    and com.apple.dt.automationmode-writer (System/Library/LaunchDaemons)."""
    out = []
    tmd_src = os.path.join(simroot, "Developer", "Library", "LaunchDaemons", "com.apple.testmanagerd.plist")
    if os.path.isfile(tmd_src):
        job = plistlib.load(open(tmd_src, "rb"))
        ms = dict(job.get("MachServices") or {})
        for s in (job.get("Sockets") or {}): ms[s] = True
        ms["com.apple.dt.xctestd.remote.runner"] = True
        job["MachServices"] = ms
        tmd_dst = os.path.join(dest_dir, "com.apple.testmanagerd.plist")
        with open(tmd_dst, "wb") as fh: plistlib.dump(job, fh)
        out.append(tmd_dst)
    am_src = os.path.join(simroot, "System", "Library", "LaunchDaemons", "com.apple.dt.automationmode-writer.plist")
    if os.path.isfile(am_src):
        out.append(am_src)
    return out


def exit_status(line, pid):
    """Parse lshost's exit status line for pid: direct ('lshost: pid N exited status 0x...') or springboard job ('lshost: job LABEL pid N exited status 0x...')."""
    start = line.find(b"lshost: ")
    if start < 0: return None
    line = line[start:]
    marker = (" pid %d exited status 0x" % pid).encode()
    i = line.find(marker)
    if i < 0: return None
    prefix = line[:i]
    if prefix != b"lshost:" and not prefix.startswith(b"lshost: job "): return None
    try: return int(line[i + len(marker):].split()[0], 16)
    except (IndexError, ValueError): return None


def target_crash(lines, target_id):
    """XCTRunner can exit successfully even if the target crashed after reaching the foreground.
    Inspect only its UIKit jobs. A normal terminate() can send SIGTERM or SIGKILL."""
    marker = b"lshost: job UIKitApplication:" + target_id.encode() + b"["
    for line in lines:
        if marker not in line: continue
        match = re.search(rb" pid (\d+) exited status 0x([a-fA-F0-9]+)\b", line)
        if not match: continue
        st = int(match[2], 16)
        if os.WIFSIGNALED(st) and os.WTERMSIG(st) not in (signal.SIGKILL, signal.SIGTERM):
            return "%s (pid %d) crashed with signal %d" % (target_id, int(match[1]), os.WTERMSIG(st))
    return None


def xcuitest_test():
    """14.INIX-813: testmanagerd_jobs() merges Sockets and remote.runner into MachServices, deduplicates loaded_jobs, parses job exit status, and --install-app requires --springboard."""
    base = tempfile.mkdtemp(prefix="simlaunch-xcuitest.")
    bad = []
    try:
        sr = os.path.join(base, "sr")
        dld = os.path.join(sr, "Developer", "Library", "LaunchDaemons"); os.makedirs(dld)
        sld = os.path.join(sr, "System", "Library", "LaunchDaemons"); os.makedirs(sld)
        plistlib.dump({"Label": "com.apple.testmanagerd", "Program": "/usr/libexec/testmanagerd", "ProcessType": "Interactive",
                       "MachServices": {"com.apple.testmanagerd": True, "com.apple.testmanagerd.control": True, "com.apple.dt.xctestd.target": True},
                       "Sockets": {"com.apple.testmanagerd.unix-domain.socket": {"SockFamily": "Unix"},
                                   "com.apple.testmanagerd.remote-automation.uds": {"SockFamily": "Unix"}}},
                      open(os.path.join(dld, "com.apple.testmanagerd.plist"), "wb"))
        plistlib.dump({"Label": "com.apple.dt.automationmode-writer", "Program": "/System/Library/PrivateFrameworks/AutomationMode.framework/automationmode-writer",
                       "ProcessType": "Adaptive", "MachServices": {"com.apple.dt.automationmode.writer": True, "com.apple.dt.automationmode.reader": True}},
                      open(os.path.join(sld, "com.apple.dt.automationmode-writer.plist"), "wb"))
        out_dir = os.path.join(base, "out"); os.makedirs(out_dir)
        jobs = testmanagerd_jobs(sr, out_dir)
        if len(jobs) != 2: bad.append("expected 2 jobs, got %d" % len(jobs))
        else:
            tmd = plistlib.load(open(jobs[0], "rb"))
            want_ms = {"com.apple.testmanagerd", "com.apple.testmanagerd.control", "com.apple.dt.xctestd.target",
                       "com.apple.dt.xctestd.remote.runner", "com.apple.testmanagerd.unix-domain.socket", "com.apple.testmanagerd.remote-automation.uds"}
            if set(tmd.get("MachServices") or {}) != want_ms: bad.append("testmanagerd MachServices %r" % sorted(tmd.get("MachServices") or {}))
            lines = loaded_jobs(sr, FeatureFlags(sr), set(), os.path.join(base, "data"), jobs)
            labels = [l.split("\t")[0] for l in lines]
            if len(labels) != len(set(labels)):
                bad.append("duplicate labels in loaded_jobs: %r" % labels)
            by_label = {l.split("\t")[0]: l.split("\t") for l in lines}
            if "com.apple.testmanagerd" not in by_label or by_label["com.apple.testmanagerd"][5] != "1":
                bad.append("testmanagerd not served in loaded_jobs: %r" % (by_label.get("com.apple.testmanagerd"),))
            if "com.apple.dt.automationmode-writer" not in by_label or by_label["com.apple.dt.automationmode-writer"][5] != "1":
                bad.append("automationmode-writer not served in loaded_jobs")
        if exit_status(b"lshost: pid 42 exited status 0x0", 42) != 0:
            bad.append("exit_status direct")
        if exit_status(b"lshost: job UIKitApplication:uk.co.dynacom.inix.runner[1a2b] pid 42 exited status 0x100", 42) != 0x100:
            bad.append("exit_status springboard job")
        if exit_status(b"lshost: service pid 42 exited status 0x0", 42) is not None:
            bad.append("exit_status matched service line")
        if exit_status(b"lshost: pid 142 exited status 0x0", 42) is not None:
            bad.append("exit_status matched wrong pid")
        cp = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--install-app", "/nonexistent.app", "a.app"],
                            capture_output=True, text=True)
        if cp.returncode != 2 or "--springboard" not in cp.stderr:
            bad.append("--install-app without --springboard: rc=%d stderr=%r" % (cp.returncode, cp.stderr[-120:]))
        # 14.INIX-813: tvOS catalogue selection (PineBoard shell, Apple TV 4K default device, runtime platform)
        tv_cat_path = os.path.join(HERE, "coresim_catalogue_tvos.json")
        if os.path.isfile(tv_cat_path):
            tv_cat = json.load(open(tv_cat_path))
            tv_known = [t for t in tv_cat["devicetypes"] if t.get("inix")]
            if runtime_platform(tv_cat) != "tvOS":
                bad.append("tvOS catalogue platform=%r" % (runtime_platform(tv_cat),))
            if default_device(tv_cat, tv_known) != "Apple TV 4K (3rd generation)":
                bad.append("tvOS default_device=%r" % (default_device(tv_cat, tv_known),))
            if shell_jobset(tv_cat) != "pineboard":
                bad.append("tvOS shell_jobset=%r" % (shell_jobset(tv_cat),))
            if shell_bundle_id(tv_cat) != "com.apple.PineBoard":
                bad.append("tvOS shell_bundle_id=%r" % (shell_bundle_id(tv_cat),))
            pb = tv_cat.get("jobSets", {}).get("pineboard") or {}
            if "com.apple.PineBoard" not in (pb.get("launchDaemons") or ()):
                bad.append("tvOS pineboard jobSet missing com.apple.PineBoard")
        # mo-4zvmmv: only the watch's shell opens the runner, and only in a UI test run with the shell
        for name, want in (("coresim_catalogue.json", False), ("coresim_catalogue_tvos.json", False), ("coresim_catalogue_watchos.json", True), ("coresim_catalogue_xros.json", False)):
            with open(os.path.join(HERE, name)) as fh: c = json.load(fh)
            if runner_by_shell(c, True, True) != want: bad.append("runner_by_shell(%s) != %r" % (name, want))
            if runner_by_shell(c, False, True) or runner_by_shell(c, True, False): bad.append("runner_by_shell(%s) without the shell or without a UI test" % name)
        if set(data_folders(True)) - set(data_folders(False)) != {"var/db/com.apple.dt.automationmode"}: bad.append("data_folders: %r" % (data_folders(True),))
        if [bridge_mode(True, True), bridge_mode(True, False), bridge_mode(False, False)] != [["INIX_BRIDGE_WAIT_AX=1"], ["INIX_BRIDGE_INSTALL_ONLY=1"], []]:
            bad.append("bridge_mode")
        for name, jobset in (("coresim_catalogue.json", "springboard"), ("coresim_catalogue_watchos.json", "carousel"), ("coresim_catalogue_xros.json", "surfboard")):
            with open(os.path.join(HERE, name)) as fh: got = bridge_shown(json.load(fh)["jobSets"][jobset])
            if got != (["INIX_BRIDGE_SHOWN=com.apple.RealitySimulation.DisplayRevealFirstBoot"] if jobset == "surfboard" else []): bad.append("bridge_shown(%s): %r" % (name, got))
        # 14.787: tvOS com.apple.PineBoard.plist lives in System/Library/LaunchAngels; resolve_daemon_plist falls back cleanly
        sla = os.path.join(sr, "System", "Library", "LaunchAngels"); os.makedirs(sla)
        pb_plist = os.path.join(sla, "com.apple.PineBoard.plist")
        plistlib.dump({"Label": "com.apple.PineBoard", "Program": "/Applications/PineBoard.app/PineBoard", "ProcessType": "App",
                       "MachServices": {"com.apple.frontboard.systemappservices": True}},
                      open(pb_plist, "wb"))
        got_pb = resolve_daemon_plist(sr, "com.apple.PineBoard")
        if got_pb != pb_plist:
            bad.append("resolve_daemon_plist(PineBoard)=%r want %r" % (got_pb, pb_plist))
        else:
            pb_job = load_job(got_pb, FeatureFlags(sr))
            pb_word = lshost_job_word(got_pb, pb_job)
            if not pb_word or pb_word.split("|")[7] != "3":
                bad.append("PineBoard LaunchAngel lshost_job_word=%r" % (pb_word,))
        if resolve_daemon_plist(sr, "com.apple.testmanagerd") != os.path.join(dld, "com.apple.testmanagerd.plist"):
            bad.append("resolve_daemon_plist Developer fallback failed")
        if resolve_daemon_plist(sr, "com.apple.dt.automationmode-writer") != os.path.join(sld, "com.apple.dt.automationmode-writer.plist"):
            bad.append("resolve_daemon_plist LaunchDaemons lookup failed")
        # 14.787: case-insensitive filename, LaunchAgents directory, and plist Label fallback
        sl_agents = os.path.join(sr, "System", "Library", "LaunchAgents"); os.makedirs(sl_agents)
        ci_plist = os.path.join(sl_agents, "com.apple.Pineboard.plist")
        plistlib.dump({"Label": "com.apple.PineBoard", "Program": "/Applications/PineBoard.app/PineBoard",
                       "MachServices": {"com.apple.frontboard.systemappservices": True}},
                      open(ci_plist, "wb"))
        os.unlink(pb_plist)
        if resolve_daemon_plist(sr, "com.apple.PineBoard") != ci_plist:
            bad.append("resolve_daemon_plist case-insensitive LaunchAgents fallback failed")
        os.unlink(ci_plist)
        alt_plist = os.path.join(sld, "PineBoard.sim.plist")
        plistlib.dump({"Label": "com.apple.PineBoard", "Program": "/Applications/PineBoard.app/PineBoard",
                       "MachServices": {"com.apple.frontboard.systemappservices": True}},
                      open(alt_plist, "wb"))
        if resolve_daemon_plist(sr, "com.apple.PineBoard") != alt_plist:
            bad.append("resolve_daemon_plist Label scan fallback failed")
        if os.path.isfile(resolve_daemon_plist(sr, "com.apple.nonexistent.daemon")):
            bad.append("resolve_daemon_plist returned existing file for nonexistent daemon")
    finally:
        shutil.rmtree(base, ignore_errors=True)
    for b in bad: print("simlaunch self-test: FAIL xcuitest " + b)
    print("simlaunch self-test: %s (xcuitest testmanagerd jobs and usage)" % ("FAIL" if bad else "ok"))
    if bad: sys.exit(1)


def notify_group(nh, data, words, log=False):
    """14.INIX-809 A2: the notifyd stand-in as the first lshost command group, then the other groups; and the name it serves"""
    g = (["NOTIFYHOST_LOG=1"] if log else []) + ["XPC_SERVICE_NAME=com.apple.notifyd", "HOME=" + data, "CFFIXED_USER_HOME=" + data,
                                                 "TMPDIR=" + data + "/tmp/", nh]
    return g + (["--"] + words if words else []), "com.apple.system.notification_center"


def services(ndaemons, nh):
    """LSHOST_SERVICES: one per launchDaemons job (at least 1), plus the notifyd stand-in at the front when there is one"""
    return max(1, ndaemons + (1 if nh else 0))


CHECKIN_SCOPED_SERVICE = "com.apple.containermanagerd.system"


def lshost_checkin(daemon_services, notify_name=None):
    """LSHOST_CHECKIN 'N=NAME' (fixtures/lshost.c): restrict only com.apple.containermanagerd.system to the 0-based
    command-group index of the first started daemon that declares it (shifted by +1 when notifyhost occupies index 0).
    Prevents com.apple.containermanagerd from checking in com.apple.containermanagerd.system ahead of
    containermanagerd_system on cold boots without gating any other daemon or helper check-in."""
    offset = 1 if notify_name else 0
    for i, mnames in enumerate(daemon_services):
        if CHECKIN_SCOPED_SERVICE in mnames:
            return "%d=%s" % (i + offset, CHECKIN_SCOPED_SERVICE)
    return ""


# mo-jd0wzg: containermanagerd_system builds every new container in data/Containers/Staging, then moves it into place. containermanagerd lists that
# folder once, at its own start, and deletes what it finds. When both start at the same time, it can take a container that is half made: the program
# that asked for it gets GENERAL_FILESYSTEM_ERROR (127) and aborts, at the boot (lsd, installcoordinationd). So nothing may ask for a container
# before that clean-up. lshost waits for it: a marker is in the folder before the device starts, and it is gone once containermanagerd has the list.
STAGING_CLEANER = "com.apple.containermanagerd"


def staging_gate(data, daemons):
    """LSHOST_UNTIL_GONE 'LABEL=PATH' (fixtures/lshost.c): no job after containermanagerd starts until it has removed the marker PATH.
    Empty for a device that does not have both daemons (tvOS: containermanagerd alone does both parts)."""
    if CHECKIN_SCOPED_SERVICE not in daemons or STAGING_CLEANER not in daemons: return ""
    return "%s=%s" % (STAGING_CLEANER, os.path.join(data, "Containers", "Staging", "inix-boot"))


def staging_mark(gate):
    """Put the marker of staging_gate in place, before each start of the device."""
    if gate: os.makedirs(gate.partition("=")[2], exist_ok=True)


def staging_test():
    bad = []
    base = tempfile.mkdtemp(prefix="simlaunch-staging.")
    try:
        both = [CFPREFSD, CHECKIN_SCOPED_SERVICE, STAGING_CLEANER, "com.apple.lsd"]
        gate = staging_gate(base, both)
        marker = os.path.join(base, "Containers", "Staging", "inix-boot")
        if gate != "com.apple.containermanagerd=" + marker: bad.append("both daemons: %r" % gate)
        if os.path.exists(marker): bad.append("the marker is there before the start")
        for n in (1, 2):  # a restart needs the marker again, and one that is still there does no harm
            staging_mark(gate)
            if not os.path.isdir(marker): bad.append("start %d: no marker" % n)
        for daemons in (["com.apple.backboardd"], [STAGING_CLEANER, "com.apple.lsd"], [CHECKIN_SCOPED_SERVICE]):
            if staging_gate(base, daemons): bad.append("a wait with %s" % daemons)
        staging_mark("")
        # the wait helps only when no job that can ask for a container starts before containermanagerd
        for name in sorted(os.listdir(HERE)):
            if not (name.startswith("coresim_catalogue") and name.endswith(".json")): continue
            for js, v in sorted(__import__("json").load(open(os.path.join(HERE, name))).get("jobSets", {}).items()):
                d = v.get("launchDaemons", [])
                if STAGING_CLEANER in d and CHECKIN_SCOPED_SERVICE in d and d[:2] != [CHECKIN_SCOPED_SERVICE, STAGING_CLEANER]:
                    bad.append("%s, job set %s: %s start first" % (name, js, d[:2]))
    finally:
        shutil.rmtree(base, ignore_errors=True)
    for b in bad: print("simlaunch self-test: FAIL staging " + b)
    print("simlaunch self-test: %s (nothing starts before containermanagerd has emptied its Staging folder)" % ("FAIL" if bad else "ok"))
    if bad: sys.exit(1)


def checkin_test():
    """LSHOST_CHECKIN scoped ownership: with/without notifyhost, skipped optional daemons, duplicate owners, and absent."""
    bad = []
    # Without notifyhost: indices start at 0, only com.apple.containermanagerd.system is emitted
    ds = [
        ["com.apple.cfprefsd.daemon"],
        ["com.apple.containermanagerd.system"],
        ["com.apple.containermanagerd"],
        [],
        ["com.apple.lsd.mapdb", "com.apple.lsd.modifydb"],
    ]
    got = lshost_checkin(ds)
    want = "1=com.apple.containermanagerd.system"
    if got != want:
        bad.append("no-notify: got %r want %r" % (got, want))
    # With notifyhost: notifyhost takes index 0 and daemon index shifts by +1
    got_nh = lshost_checkin(ds, "com.apple.system.notification_center")
    want_nh = "2=com.apple.containermanagerd.system"
    if got_nh != want_nh:
        bad.append("with-notify: got %r want %r" % (got_nh, want_nh))
    # Skipped optional daemon before containermanagerd_system shifts its index down vs present
    ds_with_opt = [
        ["com.apple.cfprefsd.daemon"],
        ["com.apple.optional.svc"],
        ["com.apple.containermanagerd.system"],
        ["com.apple.containermanagerd"],
    ]
    if lshost_checkin(ds_with_opt) != "2=com.apple.containermanagerd.system":
        bad.append("opt-present: got %r" % (lshost_checkin(ds_with_opt),))
    if lshost_checkin(ds_with_opt, "com.apple.system.notification_center") != "3=com.apple.containermanagerd.system":
        bad.append("opt-present-notify: got %r" % (lshost_checkin(ds_with_opt, "com.apple.system.notification_center"),))
    # First started daemon declaring com.apple.containermanagerd.system wins
    ds_dup = [
        ["com.apple.cfprefsd.daemon"],
        ["com.apple.containermanagerd.system", "com.apple.extra"],
        ["com.apple.containermanagerd.system"],
    ]
    if lshost_checkin(ds_dup) != "1=com.apple.containermanagerd.system":
        bad.append("dup: got %r" % (lshost_checkin(ds_dup),))
    # Absent: returns empty string with or without notifyhost
    ds_absent = [
        ["com.apple.cfprefsd.daemon"],
        ["com.apple.containermanagerd"],
        ["com.apple.lsd.mapdb"],
    ]
    if lshost_checkin(ds_absent) != "":
        bad.append("absent: got %r" % (lshost_checkin(ds_absent),))
    if lshost_checkin(ds_absent, "com.apple.system.notification_center") != "":
        bad.append("absent-notify: got %r" % (lshost_checkin(ds_absent, "com.apple.system.notification_center"),))
    if lshost_checkin([]) != "":
        bad.append("empty: got %r" % (lshost_checkin([]),))
    for b in bad:
        print("simlaunch self-test: FAIL checkin " + b)
    print("simlaunch self-test: %s (LSHOST_CHECKIN service ownership)" % ("FAIL" if bad else "ok"))
    if bad:
        sys.exit(1)


def notify_test():
    w = ["A=1", "/bin/x"]
    g, n = notify_group("/l/notifyhost", "/d", w)
    bad = []
    if g != ["XPC_SERVICE_NAME=com.apple.notifyd", "HOME=/d", "CFFIXED_USER_HOME=/d", "TMPDIR=/d/tmp/", "/l/notifyhost", "--"] + w: bad.append("words %r" % g)
    if n != "com.apple.system.notification_center": bad.append("name " + n)
    if notify_group("/l/notifyhost", "/d", [])[0][-1] != "/l/notifyhost": bad.append("no other jobs")
    if notify_group("/l/notifyhost", "/d", w, True)[0][0] != "NOTIFYHOST_LOG=1": bad.append("log word")
    if services(3, None) != 3 or services(3, "x") != 4 or services(0, None) != 1 or services(0, "x") != 1: bad.append("service count")
    for b in bad: print("simlaunch self-test: FAIL notifyhost " + b)
    print("simlaunch self-test: %s (notifyhost group, name, service count)" % ("FAIL" if bad else "ok"))
    if bad: sys.exit(1)


def wait_log_test():
    """13.INIX-895: --wait-log against a fake launch log written by the test. The line comes late but in time; it never comes (the limit ends the
    wait, with the message main() passes to stop(1, ...)); lshost ended (at once, after one last read); two texts; and --until-exit is a usage error."""
    base = tempfile.mkdtemp(prefix="simlaunch-waitlog.")
    try:
        lg = os.path.join(base, "launch.log"); svc = b"ms830: serve lingering"
        def run(text, texts=(svc,), end=900, dead=lambda: False):
            if text is not None: open(lg, "w").write(text)
            now = [0.0]
            def sl(d): now[0] += d
            return wait_log(lg, list(texts), end, dead, lambda: now[0], sl), now[0]
        noise = "lshost: loaded job dev.inix.ms830.svc started: pid 9\n"
        assert run(noise + "ms830: serve check-in x kr 0x0 pid 9\nms830: serve lingering, SIGTERM ignored\n")[0] is None, "line already there"
        r, t = run(noise); assert r and "ms830: serve lingering" in r and "within --timeout" in r and t >= 900, (r, t)  # never appears
        r, t = run(noise, dead=lambda: True); assert r and "ended" in r and t == 0.0, (r, t)  # lshost ended: no wait at all
        r, t = run(noise + "ms830: serve lingering\n", dead=lambda: True); assert r is None, "the last line, written as lshost ended, was missed"
        r, t = run(noise, end=100); assert r and 100 <= t < 101, (r, t)  # the limit is the one given, not more
        os.unlink(lg); r, t = run(None, end=10); assert r and t >= 10, "no launch log yet: keep waiting to the limit"
        assert run(noise + "a one\nb two\n", texts=(b"a one", b"b two"))[0] is None, "two texts"
        r, t = run(noise + "a one\n", texts=(b"a one", b"b two"), end=5); assert r and "b two" in r and "a one" not in r, r
        marker = b"PingApp: foreground frame rendered"
        open(os.path.join(base, "sim-launch.out"), "wb").write(marker + b"\n")
        reserve = 30 + SCREENSHOT_WAIT
        for write_at in (0.4, 1.0, None):
            with open(lg, "wb") as stream:
                stream.write(b"PingApp: started 9 bytes\n" + marker + b" (extra)\n" + marker)
            now = 0.0
            def advance(seconds):
                nonlocal now
                now += seconds
                if now == write_at:
                    with open(lg, "ab") as stream:
                        stream.write(b"\n")
            r = wait_log(lg, [marker], 91, clock=lambda: now, sleep=advance, exact=True, reserve=reserve)
            if write_at == 0.4:
                assert r is None and now == write_at, (r, now)
            else:
                assert r and "reserved 90 s" in r and now == 1.0, (r, now)
        # usage: --wait-log with --until-exit is exit 2 before anything else is looked at; so is an empty TEXT
        for args, want in ((["--until-exit", "--wait-log", "x", "/nonexistent.app"], "--until-exit"),
                           (["--wait-log", "", "/nonexistent.app"], "non-empty"),
                           (["--wait-log-exact", "/nonexistent.app"], "needs --wait-log TEXT")):
            cp = subprocess.run([sys.executable, "-I", os.path.abspath(__file__)] + args, capture_output=True, text=True, timeout=60)
            assert cp.returncode == 2 and want in cp.stderr, (args, cp.returncode, cp.stderr)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("simlaunch self-test: ok (--wait-log)")


def pidsuspend_default(env, springboard):
    """14.INIX-914: dxrun's pid_suspend works where SpringBoard runs: the app holds a FrontBoard assertion there. A device with no SpringBoard
    gets DXRUN_PIDSUSPEND=0 (pid_suspend answers ENOSYS), else runningboardd holds the app (RBSProbe) and the rbs738 lane loses its probe
    lines. A value the caller set is kept."""
    if not springboard: env.setdefault("DXRUN_PIDSUSPEND", "0")


def dxrun_cache_dir_default(env, home, environ=None, mkdir=True):
    """14.806: share one dxrun patched-segment cache across all processes in the device and across launches."""
    src = os.environ if environ is None else environ
    cache_dir = env.get("DXRUN_CACHE_DIR") or src.get("DXRUN_CACHE_DIR")
    if not cache_dir:
        inix_home = src.get("INIX_HOME")
        cache_dir = os.path.join(inix_home, "dxrun-cache") if inix_home else os.path.join(os.path.abspath(home), "dxrun-cache")
    env["DXRUN_CACHE_DIR"] = cache_dir
    if mkdir and cache_dir.startswith("/") and not (
        cache_dir == "/tmp" or cache_dir.startswith("/tmp/") or cache_dir == "/var/tmp" or cache_dir.startswith("/var/tmp/")
    ):
        try:
            os.makedirs(cache_dir, exist_ok=True)
        except OSError:
            pass
    return cache_dir


def dxrun_cache_dir_test():
    """14.806: DXRUN_CACHE_DIR passes through or defaults to INIX_HOME/dxrun-cache or <home>/dxrun-cache."""
    with tempfile.TemporaryDirectory(prefix="dxrun-cache-test.") as td:
        cache_a = os.path.join(td, "cache", "a")
        cache_b = os.path.join(td, "cache", "b")
        inix_dir = os.path.join(td, "inix")
        devhome = os.path.join(td, "devhome")
        cases = [
            ({"DXRUN_CACHE_DIR": cache_a}, devhome, {"INIX_HOME": inix_dir}, cache_a),
            ({}, devhome, {"DXRUN_CACHE_DIR": cache_b, "INIX_HOME": inix_dir}, cache_b),
            ({}, devhome, {"INIX_HOME": inix_dir}, os.path.join(inix_dir, "dxrun-cache")),
            ({}, devhome, {}, os.path.join(devhome, "dxrun-cache")),
            ({"DXRUN_CACHE_DIR": ""}, devhome, {"DXRUN_CACHE_DIR": ""}, os.path.join(devhome, "dxrun-cache")),
        ]
        bad = []
        for env0, home, host_env, want in cases:
            env = dict(env0)
            got = dxrun_cache_dir_default(env, home, host_env, mkdir=False)
            if got != want or env.get("DXRUN_CACHE_DIR") != want:
                bad.append("env=%s host=%s: %r, want %r" % (env0, host_env, got, want))
    for b in bad: print("simlaunch self-test: FAIL dxrun_cache_dir " + b)
    print("simlaunch self-test: %s (%d dxrun_cache_dir defaults)" % ("FAIL" if bad else "ok", len(cases)))
    if bad: sys.exit(1)


def pidsuspend_test():
    """14.INIX-914: dxrun's pid_suspend works where SpringBoard runs, and answers ENOSYS (DXRUN_PIDSUSPEND=0) in a device with none, where
    runningboardd would hold an app that has no FrontBoard assertion (the rbs738 lane lost its 26 probe lines). The caller's value wins."""
    cases = [(True, {}, None), (False, {}, "0"), (True, {"DXRUN_PIDSUSPEND": "0"}, "0"), (False, {"DXRUN_PIDSUSPEND": "1"}, "1"), (False, {"DXRUN_PIDSUSPEND": "0"}, "0")]
    bad = []
    for springboard, env0, want in cases:
        env = dict(env0); pidsuspend_default(env, springboard)
        if env.get("DXRUN_PIDSUSPEND") != want: bad.append("springboard=%s env=%s: %r, want %r" % (springboard, env0, env.get("DXRUN_PIDSUSPEND"), want))
    for b in bad: print("simlaunch self-test: FAIL pid_suspend " + b)
    print("simlaunch self-test: %s (%d pid_suspend defaults)" % ("FAIL" if bad else "ok", len(cases)))
    if bad: sys.exit(1)


def springboard_boot_p7_test():
    """14.806 Pass 7: --springboard background LaunchAngel DXRUN_NICE/DXRUN_NCPU and LSHOST_LOWPRIO_JOBS."""
    bad = []
    # Non-springboard must remain completely unaltered.
    for lbl in ("com.apple.PosterBoard", "com.apple.InputUI", "com.apple.AccessibilityUIServer"):
        got = springboard_daemon_env_defaults(lbl, [], False)
        if got:
            bad.append("non-springboard %s got %r" % (lbl, got))
    # Critical foreground and boot-critical infrastructure daemons stay at nice 0 with uncapped DXRUN_NCPU
    # and QEMU's default TCG TB cache size.
    for lbl in (
        "com.apple.SpringBoard",
        "com.apple.backboardd",
        "com.apple.runningboardd",
        CFPREFSD,
        "com.apple.mobile.installd",
        "com.apple.installcoordinationd",
        "com.apple.containermanagerd",
        "com.apple.containermanagerd_system",
        "com.apple.containermanagerd.system",
        "com.apple.lsd",
        "com.apple.systemstatusd",
    ):
        got = springboard_daemon_env_defaults(lbl, [], True, environ={})
        if got:
            bad.append("uncapped daemon %s got %r" % (lbl, got))
    # Nice 19 + NCPU 1 + CPU_PIN last for pure-background PosterBoard.
    got_pb = springboard_daemon_env_defaults("com.apple.PosterBoard", [], True)
    if got_pb != ["DXRUN_NICE=19", "DXRUN_NCPU=1", "DXRUN_CPU_PIN=last"]:
        bad.append("com.apple.PosterBoard: %r" % (got_pb,))
    # Nice 19 + NCPU 1 (unpinned) for InputUI so it can still inject boardservices endpoints.
    got_iu = springboard_daemon_env_defaults("com.apple.InputUI", [], True)
    if got_iu != ["DXRUN_NICE=19", "DXRUN_NCPU=1"]:
        bad.append("com.apple.InputUI: %r" % (got_iu,))
    # Moderate nice 10 + NCPU 1 (unpinned) for AccessibilityUIServer on normal --springboard.
    got_ax = springboard_daemon_env_defaults("com.apple.AccessibilityUIServer", [], True)
    if got_ax != ["DXRUN_NICE=10", "DXRUN_NCPU=1"]:
        bad.append("com.apple.AccessibilityUIServer: %r" % (got_ax,))
    # On --voiceover-groups, AccessibilityUIServer is on the VoiceOver/AX IPC critical path
    # and stays uncapped at nice 0 while PosterBoard and InputUI remain deprioritised.
    got_ax_vo = springboard_daemon_env_defaults("com.apple.AccessibilityUIServer", [], True, voiceover_groups=True)
    if got_ax_vo != []:
        bad.append("voiceover_groups com.apple.AccessibilityUIServer: %r" % (got_ax_vo,))
    got_pb_vo = springboard_daemon_env_defaults("com.apple.PosterBoard", [], True, voiceover_groups=True)
    if got_pb_vo != ["DXRUN_NICE=19", "DXRUN_NCPU=1", "DXRUN_CPU_PIN=last"]:
        bad.append("voiceover_groups com.apple.PosterBoard: %r" % (got_pb_vo,))
    got_iu_vo = springboard_daemon_env_defaults("com.apple.InputUI", [], True, voiceover_groups=True)
    if got_iu_vo != ["DXRUN_NICE=19", "DXRUN_NCPU=1"]:
        bad.append("voiceover_groups com.apple.InputUI: %r" % (got_iu_vo,))
    # Pre-existing values are preserved.
    if springboard_daemon_env_defaults("com.apple.PosterBoard", ["DXRUN_NICE=5"], True) != ["DXRUN_NCPU=1", "DXRUN_CPU_PIN=last"]:
        bad.append("pre-existing DXRUN_NICE was not preserved")
    if springboard_daemon_env_defaults("com.apple.PosterBoard", ["DXRUN_NICE=3", "DXRUN_NCPU=2", "DXRUN_CPU_PIN=0"], True) != []:
        bad.append("pre-existing DXRUN_NICE, DXRUN_NCPU and DXRUN_CPU_PIN were not preserved")
    # simbridge stays at nice 0 (no default DXRUN_NICE injected).
    if springboard_bridge_env_defaults([], {}) != []:
        bad.append("bridge default should be empty")
    if springboard_bridge_env_defaults(["DXRUN_NICE=4"], {}) != []:
        bad.append("bridge existing word not preserved")
    if springboard_bridge_env_defaults([], {"DXRUN_NICE": "7"}) != []:
        bad.append("bridge host env not preserved")
    # LSHOST_LOWPRIO_JOBS only on --springboard and respects pre-existing value.
    env_sb = {}
    springboard_lowprio_default(env_sb, True)
    if env_sb.get("LSHOST_LOWPRIO_JOBS") != SPRINGBOARD_LOWPRIO_JOBS:
        bad.append("LSHOST_LOWPRIO_JOBS springboard=%r" % (env_sb,))
    env_no = {}
    springboard_lowprio_default(env_no, False)
    if "LSHOST_LOWPRIO_JOBS" in env_no:
        bad.append("LSHOST_LOWPRIO_JOBS set on non-springboard")
    env_pre = {"LSHOST_LOWPRIO_JOBS": "custom.prefix"}
    springboard_lowprio_default(env_pre, True)
    if env_pre.get("LSHOST_LOWPRIO_JOBS") != "custom.prefix":
        bad.append("LSHOST_LOWPRIO_JOBS overwrote pre-existing value")
    for b in bad:
        print("simlaunch self-test: FAIL boot_p7 " + b)
    print("simlaunch self-test: %s (14.806 pass 7 springboard priority defaults)" % ("FAIL" if bad else "ok"))
    if bad:
        sys.exit(1)


def springboard_guard_test():
    """mo-86of8b: shared --springboard BKHID guard wiring and deduplication."""
    base = tempfile.mkdtemp(prefix="simlaunch-sbguard.")
    bad = []
    try:
        guard = os.path.join(base, SPRINGBOARD_GUARD_NAME)
        other_guard = os.path.join(base, "build", SPRINGBOARD_GUARD_NAME)
        os.makedirs(os.path.dirname(other_guard))
        open(guard, "wb").close()
        open(other_guard, "wb").close()
        guard_link = os.path.join(base, "sb-guard-link.dylib")
        os.symlink(guard, guard_link)
        tap = os.path.join(base, "oslog_tap.dylib")
        surf = os.path.join(base, "libinix_iosurface.dylib")

        # Path resolution: explicit env var, relative path normalization, empty/missing disable, and invalid characters.
        if springboard_guard_path({SPRINGBOARD_GUARD_ENV: guard}) != guard:
            bad.append("explicit INIX_SPRINGBOARD_GUARD not returned")
        old_cwd = os.getcwd()
        try:
            os.chdir(base)
            if springboard_guard_path({SPRINGBOARD_GUARD_ENV: SPRINGBOARD_GUARD_NAME}) != guard:
                bad.append("relative INIX_SPRINGBOARD_GUARD was not resolved to absolute path")
        finally:
            os.chdir(old_cwd)
        for bad_name, bad_val in (
            ("colon", os.path.join(base, "a:b.dylib")),
            ("nul", base + "/a\x00b.dylib"),
            ("newline", base + "/a\nb.dylib"),
        ):
            try:
                springboard_guard_path({SPRINGBOARD_GUARD_ENV: bad_val})
                bad.append("%s INIX_SPRINGBOARD_GUARD should be rejected" % bad_name)
            except ValueError:
                pass
        colon_dir = os.path.join(base, "dir:colon")
        os.makedirs(colon_dir)
        colon_guard = os.path.join(colon_dir, SPRINGBOARD_GUARD_NAME)
        open(colon_guard, "wb").close()
        try:
            springboard_guard_path({SPRINGBOARD_GUARD_ENV: colon_guard})
            bad.append("existing guard path with colon should be rejected")
        except ValueError:
            pass
        if springboard_guard_path({SPRINGBOARD_GUARD_ENV: ""}) is not None:
            bad.append("empty INIX_SPRINGBOARD_GUARD should disable guard")
        if springboard_guard_path({SPRINGBOARD_GUARD_ENV: os.path.join(base, "missing.dylib")}) is not None:
            bad.append("missing INIX_SPRINGBOARD_GUARD should return None")

        # Non-springboard boots keep caller entries untouched.
        raw_non_sb = ["%s:%s::%s" % (surf, tap, tap)]
        if springboard_guard_inserts(SPRINGBOARD_LABEL, raw_non_sb, False, {SPRINGBOARD_GUARD_ENV: guard}) != raw_non_sb:
            bad.append("non-springboard boot should not normalize unrelated entries")

        # Colon flattening and deduplication.
        if merge_dyld_inserts([surf], ["%s:%s::%s" % (surf, tap, tap)]) != [surf, tap]:
            bad.append("merge_dyld_inserts did not flatten/dedupe in order")

        env_on = {SPRINGBOARD_GUARD_ENV: guard}
        env_off = {SPRINGBOARD_GUARD_ENV: ""}
        if springboard_guard_inserts(SPRINGBOARD_LABEL, [], True, env_on) != [guard]:
            bad.append("SpringBoard on --springboard did not receive guard")
        if springboard_guard_inserts("alias.label", [], True, env_on, job_label=SPRINGBOARD_LABEL) != [guard]:
            bad.append("SpringBoard job_label alias did not receive guard")
        if springboard_guard_inserts(SPRINGBOARD_LABEL, [tap], True, env_on) != [tap, guard]:
            bad.append("guard did not append after caller insert")
        if springboard_guard_inserts(SPRINGBOARD_LABEL, [], False, env_on) != []:
            bad.append("non-springboard boot must not receive guard")
        if springboard_guard_inserts("com.apple.backboardd", [], True, env_on) != []:
            bad.append("backboardd must not receive SpringBoard guard")
        if springboard_guard_inserts("com.apple.PineBoard", [], True, env_on) != []:
            bad.append("PineBoard must not receive SpringBoard guard")
        if springboard_guard_inserts(SPRINGBOARD_LABEL, [guard], True, env_on) != [guard]:
            bad.append("exact guard path was duplicated")
        if springboard_guard_inserts(SPRINGBOARD_LABEL, [other_guard], True, env_on) != [other_guard]:
            bad.append("caller springboard.dylib was duplicated")
        if springboard_guard_inserts(SPRINGBOARD_LABEL, ["%s:%s" % (tap, other_guard)], True, env_on) != [tap, other_guard]:
            bad.append("colon-joined caller springboard.dylib was duplicated")
        if springboard_guard_inserts(SPRINGBOARD_LABEL, [guard_link], True, env_on) != [guard_link]:
            bad.append("symlink to guard dylib was duplicated")
        if springboard_guard_inserts(SPRINGBOARD_LABEL, [], True, env_off) != []:
            bad.append("disabled guard was still injected")
    finally:
        shutil.rmtree(base, ignore_errors=True)
    for b in bad:
        print("simlaunch self-test: FAIL springboard_guard " + b)
    print("simlaunch self-test: %s (mo-86of8b shared springboard guard wiring)" % ("FAIL" if bad else "ok"))
    if bad:
        sys.exit(1)


def terminate_broker(bk):
    """Stop the broker process group without unlinking the socket path (the broker owns unlink by dev/ino)."""
    if bk is None:
        return
    try:
        os.killpg(bk.pid, signal.SIGTERM)
        bk.wait(5)
    except (OSError, subprocess.TimeoutExpired):
        try:
            os.killpg(bk.pid, signal.SIGKILL)
            bk.wait(2)
        except (OSError, subprocess.TimeoutExpired):
            pass


def join_relays(relays):
    """Join only relay threads that are alive so a signal during spawn never raises on an unstarted thread."""
    for t in relays:
        if t.is_alive():
            t.join(5)


def broker_socket_path(directory, name):
    """Keep the broker in the caller's temporary directory even with a long TMPDIR.

    Linux sockaddr_un.sun_path holds 108 bytes including the terminating NUL.
    As in broker.sh, use an open directory for the short name. The launcher
    lives through broker restarts and owns the descriptor until shutdown.
    """
    path = os.path.join(directory, name)
    if sys.platform == "linux" and len(os.fsencode(path)) >= 108:
        fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
        atexit.register(os.close, fd)
        return "/proc/%d/fd/%d/%s" % (os.getpid(), fd, name)
    return path


def halt_socket_ownership_test():
    """mo-9691yn: stopping launch A's broker must not unlink a newer broker's socket on the same path."""
    import socket as _socket
    base = tempfile.mkdtemp(prefix="simlaunch-sockown.")
    bk_a = bk_b = None
    try:
        directory = os.path.join(base, "long-" + "x" * 108) if sys.platform == "linux" else base
        os.makedirs(directory, exist_ok=True)
        sock_path = broker_socket_path(directory, "b.sock")
        broker_code = (
            "import os, signal, socket, sys\n"
            "path = sys.argv[1]\n"
            "try: os.unlink(path)\n"
            "except FileNotFoundError: pass\n"
            "s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n"
            "s.bind(path); s.listen(1)\n"
            "st = os.lstat(path)\n"
            "print('%d:%d' % (st.st_dev, st.st_ino), flush=True)\n"
            "def bye(*_):\n"
            "    try:\n"
            "        cur = os.lstat(path)\n"
            "        if (cur.st_dev, cur.st_ino) == (st.st_dev, st.st_ino):\n"
            "            os.unlink(path)\n"
            "    except FileNotFoundError:\n"
            "        pass\n"
            "    s.close(); sys.exit(0)\n"
            "signal.signal(signal.SIGTERM, bye)\n"
            "while True:\n"
            "    try:\n"
            "        c, _ = s.accept(); c.close()\n"
            "    except OSError:\n"
            "        break\n"
        )
        bk_a = subprocess.Popen(["python3", "-I", "-c", broker_code, sock_path],
                                stdout=subprocess.PIPE, start_new_session=True)
        id_a = bk_a.stdout.readline().decode().strip()
        assert id_a, "broker A did not report socket identity"
        assert os.path.samefile(sock_path, os.path.join(directory, "b.sock"))

        bk_b = subprocess.Popen(["python3", "-I", "-c", broker_code, sock_path],
                                stdout=subprocess.PIPE, start_new_session=True)
        id_b = bk_b.stdout.readline().decode().strip()
        assert id_b and id_b != id_a, "broker B did not replace socket (%r vs %r)" % (id_a, id_b)

        # Simulate halt() stopping launch A's broker (and also joining an unstarted relay thread).
        unstarted = threading.Thread(target=lambda: None, daemon=True)
        join_relays([unstarted])
        terminate_broker(bk_a)
        bk_a = None

        assert os.path.exists(sock_path), "launch A halt removed launch B's live socket"
        cur = os.lstat(sock_path)
        assert "%d:%d" % (cur.st_dev, cur.st_ino) == id_b, "socket identity changed after launch A halt"
        c = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
        try:
            c.settimeout(2)
            c.connect(sock_path)
        finally:
            c.close()

        terminate_broker(bk_b)
        bk_b = None
        assert not os.path.exists(sock_path), "owning broker B did not unlink its socket on SIGTERM"
    finally:
        for proc in (bk_a, bk_b):
            if proc is not None and proc.poll() is None:
                try: os.killpg(proc.pid, signal.SIGKILL); proc.wait(2)
                except OSError: pass
        shutil.rmtree(base, ignore_errors=True)
    print("simlaunch self-test: ok (halt preserves newer broker socket and skips unstarted relays)")


def self_test():
    halt_socket_ownership_test()
    ws_test()
    wait_log_test()
    ff_test()
    notify_test()
    checkin_test()
    staging_test()
    spawn_test()
    relaunch_test()
    bridge_test()
    xcuitest_test()
    springboard_prefs_test()
    springboard_boot_p7_test()
    springboard_guard_test()
    pidsuspend_test()
    dxrun_cache_dir_test()
    voiceover_prefs_test()
    screenshot_test()
    base = tempfile.mkdtemp(prefix="simlaunch-selftest.")
    try:
        logs = os.path.join(base, "Logs"); os.makedirs(logs)
        open(os.path.join(logs, "launch-x.log"), "w").write("lshost: hello\n")
        open(os.path.join(logs, "big.log"), "w").write("x" * 100)
        # 10.INIX-889: Popen returns before the child's exec shows in /proc; this child execs after 0.5 s, so the window is always open
        sl = subprocess.Popen(["python3", "-I", "-c", "import os,time; time.sleep(0.5); os.execvp('sleep', ['sleep', '30'])"], start_new_session=True)
        try:
            os.environ.pop("INIX_SIM_EVIDENCE_DIR", None)
            assert evidence_dir("b") is None, "evidence_dir with the variable unset"
            assert not os.path.exists(os.path.join(base, "ev")), "files written with the variable unset"
            os.environ["INIX_SIM_EVIDENCE_DIR"] = os.path.join(base, "ev")
            d = evidence_dir("app.id"); assert d and d.startswith(os.path.join(base, "ev", "app.id-")), d
            assert wait_proc(sl.pid, lambda w, st: w == ["sleep", "30"], 10.0), "10.INIX-889: the child did not exec sleep 30 within 10 s"
            evidence_ps(d, sl.pid)
            ps = open(os.path.join(d, "ps.txt")).read()
            assert any(l.split()[:2] == [str(sl.pid)] * 2 and "sleep 30" in l for l in ps.splitlines()), ps
            assert "/proc/loadavg" in ps, ps
            evidence_logs(d, logs)
            assert open(os.path.join(d, "Logs", "launch-x.log")).read() == "lshost: hello\n"
            assert not os.path.exists(os.path.join(d, "skipped.txt"))
            d2 = d + "-cap"; os.makedirs(d2); evidence_logs(d2, logs, cap=50)  # big.log (100 bytes) is skipped, the 14-byte file fits
            assert open(os.path.join(d2, "skipped.txt")).read().split() == ["big.log"], os.listdir(d2)
            assert os.path.exists(os.path.join(d2, "Logs", "launch-x.log"))
        finally:
            sl.kill(); sl.wait()
    finally:
        shutil.rmtree(base, ignore_errors=True)
    # 10.INIX-877: reap() ends a job in its own session that ignores SIGTERM and has a second thread, and only the pids it was given
    base = tempfile.mkdtemp(prefix="simlaunch-reap.")
    kids = []
    try:
        job = ["python3", "-I", "-c", "import signal,threading,time,ctypes,sys\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
               "threading.Thread(target=time.sleep, args=(60,), daemon=True).start()\nprint('up', flush=True)\n"
               "if sys.argv[1] == 'leader-exits': ctypes.CDLL(None).pthread_exit(None)\ntime.sleep(60)", ]
        by = subprocess.Popen(["sleep", "60"], start_new_session=True); kids.append(by)
        for mode in ("main", "leader-exits"):
            c = subprocess.Popen(job + [mode], start_new_session=True, stdout=subprocess.PIPE); kids.append(c)
            assert c.stdout.readline() == b"up\n", "the job did not start"
            if mode == "leader-exits":  # the leader ends while a thread lives on: the state the runtime's cfprefsd was left in
                e = time.monotonic() + 3
                while time.monotonic() < e and open("/proc/%d/stat" % c.pid).read().rsplit(")", 1)[1].split()[0] != "Z": time.sleep(0.05)
                if open("/proc/%d/stat" % c.pid).read().rsplit(")", 1)[1].split()[0] != "Z": continue  # not reproducible here
                assert not gone(c.pid), "a zombie leader with a live thread counted as gone"
            lg = os.path.join(base, "log"); open(lg, "w").write("lshost: x\nlshost: spawned /x/usr/sbin/cfprefsd pid %d\n" % c.pid)
            t0 = time.monotonic(); victims = collect(lg, by.pid + 10 ** 7)  # a root pid that does not exist
            assert victims == {c.pid}, victims
            reap(victims)
            assert gone(c.pid), "%s: the job is still there after %.1f s" % (mode, time.monotonic() - t0)
            assert not gone(by.pid), "a pid outside the set was killed"
    finally:
        for k in kids:
            try: k.kill(); k.wait()
            except OSError: pass
        shutil.rmtree(base, ignore_errors=True)
    print("simlaunch self-test ok")


def need(name):
    v = os.environ.get(name)
    if not v: die(2, "%s is not set (components: swift dxrun of DynacomSolutions/iNIX/.github/actions/setup)" % name)
    return v


def real_root(path):
    """14.INIX-809: the runtime root as the real path. dyld_sim finds a file outside its shared cache (an accessibility bundle) only when the
    path holds simruntime/Contents/Resources/RuntimeRoot, and NSBundle resolves symlinks, so an env that names a compatibility symlink is not enough."""
    r = os.path.realpath(path)
    if "simruntime/Contents/Resources/RuntimeRoot" not in r:
        sys.stderr.write("sim-launch: %s is not in a .simruntime/Contents/Resources/RuntimeRoot layout; accessibility bundles will not load\n" % r)
    return r


def alive(pid):
    """Running and not a zombie."""
    try: return open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError): return False


def group_alive(pgid):
    for p in os.listdir("/proc"):
        if p.isdigit():
            try:
                f = open("/proc/%s/stat" % p).read().rsplit(")", 1)[1].split()
                if int(f[2]) == pgid and f[0] != "Z": return True
            except (OSError, IndexError, ValueError): pass
    return False


def proc_table():
    """pid -> (ppid, state, pgrp) of every process in /proc (a race with an exiting process just drops it)."""
    t = {}
    for p in os.listdir("/proc"):
        if p.isdigit():
            try: f = open("/proc/%s/stat" % p).read().rsplit(")", 1)[1].split(); t[int(p)] = (int(f[1]), f[0], int(f[2]))
            except (OSError, IndexError, ValueError): pass
    return t


def collect(log, root):
    """10.INIX-877: the pids stop() must reap: every `lshost: spawned PATH pid N` of the launch log that still exists, and the live
    descendants of root and of those. lshost starts the device's jobs in their own sessions, so killing root's group does not reach them."""
    t, seeds = proc_table(), {root}
    try:
        for line in open(log, "rb").read().splitlines():
            m = re.match(rb"lshost: spawned .* pid (\d+)", line)
            if m and int(m.group(1)) in t: seeds.add(int(m.group(1)))
    except OSError: pass
    kids = {}
    for p, (pp, _, _) in t.items(): kids.setdefault(pp, []).append(p)
    out, todo = set(), list(seeds)
    while todo:
        p = todo.pop()
        if p in out: continue
        out.add(p); todo += kids.get(p, [])
    return {p for p in out if p in t and p > 1 and p != os.getpid()}  # never init, never this command


def gone(pid):
    """Not there, or a zombie whose threads are all dead (a zombie leader with live threads still holds the process)."""
    try:
        if open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[0] != "Z": return False
        return os.listdir("/proc/%d/task" % pid) in ([], [str(pid)])
    except (OSError, IndexError): return True


def reap(pids, term_wait=2.0, kill_wait=5.0):
    """SIGTERM, then SIGKILL, to each pid of the set and to its process group (never this command's own group); wait until all are gone."""
    pids, mine = set(pids), os.getpgrp()
    for sig, wait in ((signal.SIGTERM, term_wait), (signal.SIGKILL, kill_wait)):
        for p in pids:
            if gone(p): continue
            for send in (lambda: os.kill(p, sig), lambda: os.getpgid(p) not in (mine, 0, 1) and os.killpg(os.getpgid(p), sig)):
                try: send()
                except OSError: pass
        e = time.monotonic() + wait
        while not all(gone(p) for p in pids) and time.monotonic() < e: time.sleep(0.1)
        if all(gone(p) for p in pids): break


def backboard_service(cat):
    """The service whose check-in shows that backboardd started. visionOS's backboardd never checks in display.services (the display is wakeboardd's), so
    without its own name there every boot slower than DS_BOUND was started again (mo-4zvmmv)."""
    return cat.get("backboardService") or "com.apple.backboard.display.services"


def frame_writer(cat):
    """The label of the job that owns the display, so whose frames are the device's screen: backboardd, but wakeboardd on visionOS (mo-4zvmmv)."""
    return cat.get("frameWriter") or "com.apple.backboardd"


def runner_by_shell(cat, springboard, xcuitest):
    """Does the system shell open the UI test runner? On iOS, tvOS and visionOS lshost starts it from its staged path. WatchKit looks up the
    LaunchServices record of its own process and stops a runner that the shell did not launch, so watchOS's catalogue says runnerLaunch: shell (mo-4zvmmv)."""
    return bool(springboard and xcuitest and cat.get("runnerLaunch") == "shell")


def bridge_mode(xcuitest, by_shell):
    """The bridge's words for a UI test run: install and wait for accessibility, then end (lshost starts the runner), or then open the runner."""
    if by_shell: return ["INIX_BRIDGE_WAIT_AX=1"]
    return ["INIX_BRIDGE_INSTALL_ONLY=1"] if xcuitest else []


def runner_prerequisites(platform, bridge, xcuitest, by_shell, voiceover):
    # On iOS the bridge enables VoiceOver. Only the following XCTRunner
    # client needs its server, so waiting before the bridge would deadlock.
    if platform == "iOS" and bridge and xcuitest and not by_shell and voiceover:
        return {"LSHOST_FINAL_AFTER_NAME": "com.apple.accessibility.AXVoiceOverServer"}
    return {}


def bridge_shown(cat):
    """The bridge's word for the notification that the display shows the shell (mo-4zvmmv). visionOS's SurfBoard keeps its layout locked until RealityKit has drawn
    its first frames, which takes minutes on a busy host, and an app that opens before that starts in the background."""
    return ["INIX_BRIDGE_SHOWN=" + cat["shownNotification"]] if cat.get("shownNotification") else []


def data_folders(xcuitest):
    """The folders of a new device's data. A UI test also needs the one automationmode-writer keeps its state in: that daemon does not make it, so
    testmanagerd could not turn Automation Mode on, and an app on watchOS then refuses the test's session ("Lost connection to the application", mo-4zvmmv)."""
    return ("Library/Caches", "Library/Preferences", "tmp", "var/run", "var/spool/mdt") + (("var/db/com.apple.dt.automationmode",) if xcuitest else ())


def restart_msg(service, waited):
    return "sim-launch: restart after no %s in %d s\n" % (service.replace("com.apple.backboard.", ""), waited)


def ended_daemon(log):
    """mo-4zvmmv: the daemon whose end stopped the device before the app started (lshost's last line), or None. launchd starts such a daemon again; lshost
    ends. lsd did so in 1 of about 30 starts: containermanagerd could not move its container into place while the device's data folder was new."""
    try: ls = open(log, "rb").read().splitlines()[-40:]
    except OSError: return None
    for l in reversed(ls):
        m = re.match(rb"lshost: ended before client ran: service (\S+) pid \d+ exited status (0x[0-9a-f]+)$", l)
        if m: return m[1].decode(errors="replace"), m[2].decode()
    return None


DS_BOUND = 240  # seconds; passing launches check in display.services within 60 s at the slowest (10.INIX-877), so 4 times that


def wait_spawn(log, mark, name, bound, first, t_att, t_end, dead=lambda: False, clock=time.monotonic, sleep=time.sleep):
    """10.INIX-877: wait for lshost's `spawned APP pid N` line in log. Returns ("pid", N), ("timeout", None) (clock reached t_end, or dead()), or
    ("restart", None): first attempt, name given, bound > 0, and no `lshost: check-in "NAME"` line within bound seconds of t_att (backboardd
    never checked in display.services, so lshost never starts the app)."""
    want = ('lshost: check-in "%s"' % name).encode() if name else None
    scanner = LaunchLogScanner()
    checked = False
    while True:
        pid = None
        lines, reset = scanner.read(log)
        if reset:
            checked = False
        for line in lines:
            if callable(mark):
                pid = mark(line) or pid
            elif line.startswith(mark):
                try:
                    pid = int(line[len(mark):].split()[0])
                except (IndexError, ValueError):
                    pass
            if want and line.startswith(want):
                checked = True
        if pid is not None: return "pid", pid
        now = clock()
        if dead() or now >= t_end: return "timeout", None
        wake = t_end
        if first and want and bound > 0 and not checked:
            if now >= t_att + bound: return "restart", None
            wake = min(wake, t_att + bound)
        sleep(min(0.5, wake - now))


SCREENSHOT_WAIT = 60


def wait_log(log, texts, t_end, dead=lambda: False, clock=time.monotonic, sleep=time.sleep, *, exact=False, reserve=0):
    """Wait for each text in the launch log. Return None on success or a message on timeout or device exit."""
    deadline = t_end - reserve
    missing = texts
    while not reserve or clock() < deadline:
        try:
            with open(log, "rb") as stream:
                data = stream.read()
        except OSError:
            data = b""
        remaining = deadline - clock()
        if reserve and remaining <= 0: break
        if exact:
            # A write can be in progress. Match only lines that end with LF.
            lines = set(data.split(b"\n")[:-1])
            missing = [t for t in texts if t not in lines]
        else:
            lines = data.splitlines()
            missing = [t for t in texts if not any(t in line for line in lines)]
        if not missing: return None
        if dead(): return "the device ended without logging %s" % ", ".join(repr(t.decode(errors="replace")) for t in missing)
        if remaining <= 0: break
        sleep(min(0.2, remaining))
    match = "equal to" if exact else "with"
    budget = " (reserved %g s for --alive and --screenshot)" % reserve if reserve else ""
    return "no line %s %s in the launch log within --timeout%s" % (
        match, ", ".join(repr(t.decode(errors="replace")) for t in missing), budget)


def relay(src, dst, want, seen):
    """Copy the app's output line by line to this command's own stream; set seen once a line contains want."""
    for line in iter(src.readline, b""):
        dst.write(line); dst.flush()
        if want and want in line: seen.set()
    src.close()


DEFAULT_DEVICE = "iPhone 17 Pro"


def runtime_platform(cat):
    """Return the simulator runtime platform name from a catalogue (e.g. 'iOS' or 'tvOS')."""
    return (cat.get("runtime") or {}).get("platform") or "iOS"


def default_device(cat, known):
    """Return the default device name for a catalogue: explicit defaultDevice, else iPhone 17 Pro if present, else first known device."""
    if cat.get("defaultDevice"):
        return cat["defaultDevice"]
    if any(DEFAULT_DEVICE in (t.get("name"), t.get("identifier")) for t in known):
        return DEFAULT_DEVICE
    return known[0]["name"] if known else DEFAULT_DEVICE


SHELL_JOBSETS = ("springboard", "pineboard", "carousel", "surfboard")


def shell_jobset(cat):
    """Return the system-shell job set name for a catalogue ('springboard' on iOS, 'pineboard' on tvOS, 'carousel' on watchOS, 'surfboard' on visionOS)."""
    jsets = cat.get("jobSets") or {}
    return next((n for n in SHELL_JOBSETS if n in jsets), "springboard")


def shell_bundle_id(cat):
    """Return the system shell bundle identifier for simbridge LaunchServices readiness."""
    return cat.get("shellBundleId") or ("com.apple.PineBoard" if runtime_platform(cat) == "tvOS" else "com.apple.springboard")


# 14.INIX-830: launchd's spawn type of a job, from its plist's POSIXSpawnType (no key: adaptive), as `launchctl print` shows it on the Mac
# (spawn type = adaptive (6), app (1), interactive (4): oracles 43595112374, 43566631026, 43595689122). lshost's 0x2c8 answer reports it as
# process-type << 8. A type the Mac record does not show (Background, Standard) has no entry: that job gets no LSHOST_JOB word, and lshost
# answers nothing for it (as before).
SPAWN_TYPES = {"Adaptive": 6, "App": 1, "Interactive": 4}


def xpc_enc(v):
    """a plist value in the XPC wire form lshost sends (the form libxpc reads: type word, payload, 4-byte aligned)"""
    import struct
    pad = lambda b: b + b"\0" * (-len(b) % 4)
    if isinstance(v, bool): return struct.pack("<II", 0x2000, int(v))
    if isinstance(v, int): return struct.pack("<Iq", 0x3000, v)
    if isinstance(v, str): b = v.encode() + b"\0"; return struct.pack("<II", 0x9000, len(b)) + pad(b)
    if isinstance(v, bytes): return struct.pack("<II", 0x8000, len(v)) + pad(v)
    if isinstance(v, list):
        body = b"".join(xpc_enc(x) for x in v); return struct.pack("<III", 0xe000, 4 + len(body), len(v)) + body
    if isinstance(v, dict):
        body = b"".join(pad(k.encode() + b"\0") + xpc_enc(x) for k, x in v.items()); return struct.pack("<III", 0xf000, 4 + len(body), len(v)) + body
    return struct.pack("<II", 0x2000, 0)


# 14.INIX-830: launchd's service type of a job by where its plist is: LaunchDaemons 1 (Mac oracle 43595112374), LaunchAngels 3
# (43675922611: InputUI, AccessibilityUIServer); a plist elsewhere (a clientJobs path) is treated as a daemon
def service_type(path):
    return 3 if os.path.basename(os.path.dirname(path)) == "LaunchAngels" else 1


def lshost_job_word(path, job):
    """LSHOST_JOB=PLIST|RUNATLOAD|KEEPALIVE|TRANSACTIONS|PROCESS_TYPE|ENDPOINTS|EVENTS|SERVICE_TYPE|NONLAUNCHING|ADDL[|BUNDLE_ID[|MANAGER]]: lshost's record of a
    job (not the program's environment), from the job's plist; lshost answers launchd's 0x2c8 {pid}, 0x3f1, 0x3ee and 0x3e9 with it, so
    RunningBoard names the process osservice<label>. EVENTS: the plist's LaunchEvents stream names; launchd_sim lists each as an endpoint with
    XPCServiceEndpointEvent true (Mac oracle 43642805594). SERVICE_TYPE: service_type(). NONLAUNCHING: the MachServices with
    _ExperimentalNonLaunching (XPCServiceEndpointNonLaunching true: InputUI's six, 43675922611). ADDL: the plist's _AdditionalProperties
    in XPC form, hex (InputUI's {RunningBoard: {Managed, Reported}} in its attrs, info and monitor answers, 43675922611).
    The spawn type is POSIXSpawnType, else ProcessType (a LaunchAngel's key: InputUI ProcessType App, launchctl "spawn type = app (1)")."""
    st = SPAWN_TYPES.get(job.get("POSIXSpawnType") or job.get("ProcessType") or "Adaptive")
    if st is None:
        return None
    b = lambda v: "1" if v else "0"
    ms = job.get("MachServices", {})
    nl = sorted(k for k, v in ms.items() if isinstance(v, dict) and v.get("_ExperimentalNonLaunching"))
    ap = job.get("_AdditionalProperties")
    stype = job.get("ServiceType")
    if not isinstance(stype, int):
        stype = service_type(path)
    bid = job.get("CFBundleIdentifier") if isinstance(job.get("CFBundleIdentifier"), str) else ""
    word = "LSHOST_JOB=%s|%s|%s|%s|%d|%s|%s|%d|%s|%s" % (path, b(job.get("RunAtLoad")), b(job.get("KeepAlive")), b(job.get("EnableTransactions", True)),
                                                        st << 8, ",".join(sorted(ms)), ",".join(job.get("LaunchEvents") or {}), stype,
                                                        ",".join(nl), xpc_enc(ap).hex() if isinstance(ap, dict) else "")
    manager = job.get("_ManagedBy")
    if isinstance(manager, str) and manager and not any(c in manager for c in "|\t\n"):
        return word + "|" + bid + "|" + manager
    return (word + "|" + bid) if bid else word


# 14.INIX-837: launchd evaluates a job plist's feature-flag conditions before it uses the job: any value may be
# {"#IfFeatureFlagEnabled" | "#IfFeatureFlagDisabled": "Domain/flag", "#Then": V, "#Else": V}, nested; with no branch for the outcome the key
# is left out. The flags' defaults are the runtime's own: System/Library/FeatureFlags/Global.plist (domain -> flag -> entry) over
# Domain/<Domain>.plist (flag -> entry). An entry is on with Enabled true, or with no Enabled key and DevelopmentPhase FeatureComplete (the
# only two forms in the iOS 27.0 runtime's 425 domains). A flag with no entry is off. Two rules are INFERRED, NOT OBSERVED on the Mac: that
# Global.plist overrides the domain file, and that an entry with DisclosureRequired is on only when GlobalDisclosures.plist has its uuid
# Disclosed. A job key whose result rests on either rule is logged ("sim-launch: note: ... inferred rule"), so a case that matters shows. Mac oracle: SpringBoard's 39 MachServices give the 35 endpoints launchd_sim lists (43642805594), and systemstatusd,
# not SpringBoard, has com.apple.systemstatus.* (SystemStatus/EmbeddedDaemon FeatureComplete). A MachServices value false is no service.
_DROP = object()


class FeatureFlags:
    def __init__(self, simroot):
        self.d = os.path.join(simroot, "System", "Library", "FeatureFlags")
        self.doms = {}
        self.glob = self._load("Global.plist")
        self.disc = self._load("GlobalDisclosures.plist")
        self.notes = []   # (job, key path, flag, inferred rule, outcome): keys that rest on an inferred rule

    def _load(self, rel):
        p = os.path.join(self.d, rel)
        try: return plistlib.load(open(p, "rb")) if os.path.isfile(p) else {}
        except Exception: return {}

    @staticmethod
    def _entry_on(e):
        if not isinstance(e, dict): return False
        if "Enabled" in e: return bool(e["Enabled"])
        return e.get("DevelopmentPhase") == "FeatureComplete"

    def why(self, spec):
        """(on, inferred rule the outcome rests on, or None)"""
        dom, _, name = str(spec).partition("/")
        if dom not in self.doms: self.doms[dom] = self._load(os.path.join("Domain", dom + ".plist"))
        de = self.doms[dom].get(name)
        ge = (self.glob.get(dom) or {}).get(name)
        e = ge if ge is not None else de
        on, rule = self._entry_on(e), None
        if ge is not None and self._entry_on(ge) != self._entry_on(de):   # INFERRED: Global.plist over the domain file
            rule = "Global.plist overrides Domain/%s.plist (%s there)" % (dom, "on" if self._entry_on(de) else "off or absent")
        if on and isinstance(e, dict) and e.get("DisclosureRequired"):   # INFERRED: DisclosureRequired needs Disclosed
            on = bool((self.disc.get(e["DisclosureRequired"]) or {}).get("Disclosed"))
            rule = (rule + "; " if rule else "") + "DisclosureRequired %s %s" % (e["DisclosureRequired"], "Disclosed" if on else "not Disclosed")
        return on, rule

    def on(self, spec):
        return self.why(spec)[0]

    def resolve(self, v, path=(), job=""):
        if isinstance(v, dict):
            for k, want in (("#IfFeatureFlagEnabled", True), ("#IfFeatureFlagDisabled", False)):
                if k in v:
                    on, rule = self.why(v[k])
                    br = "#Then" if on == want else "#Else"
                    r = self.resolve(v[br], path, job) if br in v else _DROP
                    if rule: self.notes.append((job, "/".join(map(str, path)), v[k], rule, "left out" if r is _DROP else repr(r)[:80]))
                    return r
            out = {}
            for k, x in v.items():
                r = self.resolve(x, path + (k,), job)
                if r is not _DROP: out[k] = r
            return out
        if isinstance(v, list): return [r for r in (self.resolve(x, path + (i,), job) for i, x in enumerate(v)) if r is not _DROP]
        return v


def load_job(path, flags):
    """a job plist as launchd uses it: feature-flag conditions evaluated, MachServices false left out"""
    n = len(flags.notes)
    job = flags.resolve(plistlib.load(open(path, "rb")), (), os.path.basename(path))
    for j, k, f, rule, r in flags.notes[n:]:
        sys.stderr.write("sim-launch: note: %s %s: flag %s rests on an inferred rule (%s): %s\n" % (j, k, f, rule, r))
    if isinstance(job.get("MachServices"), dict): job["MachServices"] = {k: v for k, v in job["MachServices"].items() if v is not False}
    return job


# 14.INIX-830: launchd_sim loads every job plist of the runtime and starts the on-demand ones when asked: runningboardd looks one up by label
# (copyJobWithLabel 0x3ed) and starts it with 0x3ee (Mac oracle 43675922611: InputUI not running, 0x3f1 XPCExtensionPID 0, 0x3ee pid 2590).
# sim-launch gives lshost a record of each loaded job it does not start itself: every LaunchAngels plist and every LaunchDaemons plist,
# Disabled ones left out (feature-flag conditions evaluated: 14.INIX-837). A line: LABEL TAB PROGRAM TAB ARGV (0x1f between) TAB ENV (0x1f) TAB the
# LSHOST_JOB word's value. A job whose spawn type has no Mac record gets no line (lshost answers nothing for it, as before). LaunchAgents
# have no Mac record of their service type and are not loaded. Looking up a loaded job's MachServices does not start it (not served yet).
# The catalogue key loadedJobs adds job plists of its own (a lane's on-demand probe), loaded and not started like the runtime's.
# 14.806 Pass 7: per-daemon CPU priority and concurrency caps on --springboard so
# SpringBoard, backboardd, runningboardd, cfprefsd, boot-critical infrastructure daemons
# (lsd, installd, installcoordinationd, containermanagerd*, systemstatusd), simbridge, and
# the target app stay at nice 0 with uncapped DXRUN_NCPU while background UIKit LaunchAngels
# yield under QEMU contention.
SPRINGBOARD_DAEMON_ENV = {
    "com.apple.PosterBoard": (("DXRUN_NICE", "19"), ("DXRUN_NCPU", "1"), ("DXRUN_CPU_PIN", "last")),
    "com.apple.InputUI": (("DXRUN_NICE", "19"), ("DXRUN_NCPU", "1")),
    "com.apple.AccessibilityUIServer": (("DXRUN_NICE", "10"), ("DXRUN_NCPU", "1")),
    # mo-4zvmmv: visionOS's display daemon asks libxpc whether launchd manages it and exits if not ("this process is not managed by launchd"). libxpc
    # answers from bit 0 of XPC_FLAGS and sends launchd no request. No other daemon of the job sets asks, so only this one gets the bit.
    "com.apple.wakeboardd": (("XPC_FLAGS", "0x1"),),
}
SPRINGBOARD_LOWPRIO_JOBS = "UIKitApplication:com.apple.chrono.WidgetRenderer-Default"


def springboard_daemon_env_defaults(label, existing_words, springboard, voiceover_groups=False, environ=None):
    """Return missing KEY=VALUE words for label on --springboard, preserving any pre-existing keys."""
    if not springboard:
        return []
    if voiceover_groups and label == "com.apple.AccessibilityUIServer":
        return []
    pairs = SPRINGBOARD_DAEMON_ENV.get(label)
    if not pairs:
        return []
    if environ is None:
        environ = os.environ
    present = {w.partition("=")[0] for w in existing_words if "=" in w}
    out = []
    for k, v in pairs:
        if k in present:
            continue
        if k == "DXRUN_QEMU_TB_SIZE" and (
            "QEMU_TB_SIZE" in present
            or environ.get("DXRUN_QEMU_TB_SIZE")
            or environ.get("QEMU_TB_SIZE")
        ):
            continue
        out.append("%s=%s" % (k, v))
    return out


def write_shell_preferences(data, cat, springboard, no_island):
    """The preferences that the device's system shell starts with: the job set's shellPreferences (mo-4zvmmv) and, with NO_ISLAND, SPRINGBOARD_PREFS."""
    values = dict(cat.get("shellPreferences") or {}, **(SPRINGBOARD_PREFS if no_island else {})) if springboard else {}
    if values:
        with open(os.path.join(data, "Library/Preferences", shell_bundle_id(cat) + ".plist"), "wb") as f:
            plistlib.dump(values, f, fmt=plistlib.FMT_BINARY)


def jobset_env(cat, label, existing_words):
    """mo-4zvmmv: the NAME=VALUE words that the job set gives LABEL (jobEnv: {LABEL: {NAME: VALUE}}), without the names that EXISTING_WORDS set."""
    present = {w.partition("=")[0] for w in existing_words}
    return ["%s=%s" % (k, v) for k, v in cat.get("jobEnv", {}).get(label, {}).items() if k not in present]


def springboard_bridge_env_defaults(existing_words, environ=None):
    """simbridge stays at nice 0 on --springboard; no default DXRUN_NICE is injected."""
    return []


def springboard_lowprio_default(env, springboard):
    """Set LSHOST_LOWPRIO_JOBS on --springboard unless already set."""
    if springboard:
        env.setdefault("LSHOST_LOWPRIO_JOBS", SPRINGBOARD_LOWPRIO_JOBS)


SPRINGBOARD_LABEL = "com.apple.SpringBoard"
SPRINGBOARD_GUARD_ENV = "INIX_SPRINGBOARD_GUARD"
SPRINGBOARD_GUARD_NAME = "springboard.dylib"


def merge_dyld_inserts(*groups):
    """Flatten colon-separated DYLD_INSERT_LIBRARIES entries, preserving order and dropping duplicates."""
    out, seen = [], set()
    for group in groups:
        for raw in group:
            if not raw:
                continue
            for entry in raw.split(":"):
                if entry and entry not in seen:
                    seen.add(entry)
                    out.append(entry)
    return out


def validate_dyld_insert_path(path, label):
    """Reject paths that cannot be represented safely in colon-separated DYLD_INSERT_LIBRARIES."""
    if any(ch in path for ch in (":", "\x00", "\n")):
        raise ValueError("%s contains unsupported character for DYLD_INSERT_LIBRARIES: %r" % (label, path))


def springboard_guard_path(environ=None):
    """Absolute path to the compiled SpringBoard BKHIDUISensorService guard dylib, if configured or installed beside simlaunch.py or in ../lib."""
    src = os.environ if environ is None else environ
    if SPRINGBOARD_GUARD_ENV in src:
        val = src[SPRINGBOARD_GUARD_ENV]
        if not val:
            return None
        validate_dyld_insert_path(val, SPRINGBOARD_GUARD_ENV)
        resolved = os.path.abspath(val)
        validate_dyld_insert_path(resolved, SPRINGBOARD_GUARD_ENV)
        return resolved if os.path.isfile(resolved) else None
    here_real = os.path.dirname(os.path.realpath(__file__))
    candidates = [
        os.path.join(HERE, SPRINGBOARD_GUARD_NAME),
        os.path.join(os.path.dirname(here_real), "lib", SPRINGBOARD_GUARD_NAME),
    ]
    if here_real != HERE:
        candidates.insert(1, os.path.join(here_real, SPRINGBOARD_GUARD_NAME))
    for cand in candidates:
        resolved = os.path.abspath(cand)
        if os.path.isfile(resolved):
            validate_dyld_insert_path(resolved, SPRINGBOARD_GUARD_NAME)
            return resolved
    return None


def springboard_guard_inserts(label, more, springboard, environ=None, job_label=None):
    """Append the SpringBoard BKHID guard dylib on --springboard boots when present and not already inserted."""
    if not springboard or SPRINGBOARD_LABEL not in (label, job_label):
        return list(more)
    merged = merge_dyld_inserts(more)
    guard = springboard_guard_path(environ)
    if not guard:
        return merged
    guard_real = os.path.realpath(guard)
    for entry in merged:
        if (
            entry == guard
            or os.path.basename(entry) == SPRINGBOARD_GUARD_NAME
            or os.path.realpath(entry) == guard_real
        ):
            return merged
    merged.append(guard)
    return merged


def loaded_jobs(simroot, flags, started, data, extra=(), prewarm=(), job_inserts=None, springboard=False, voiceover_groups=False):
    by_label = {}
    prewarm_set = set(prewarm)
    paths = []
    for d in ("LaunchAngels", "LaunchDaemons"):
        dd = os.path.join(simroot, "System", "Library", d)
        paths += [(os.path.join(dd, f), False) for f in sorted(os.listdir(dd)) if f.endswith(".plist")] if os.path.isdir(dd) else []
    paths += [(p, True) for p in extra]
    # SERVES (a 6th column, 2, 1 or 0): 1 = lshost registers the job's MachServices and starts it on demand;
    # 2 = also prewarms it once LSHOST_AFTER_NAME is ready (VoiceOver/AX audit daemons that start slowly under QEMU).
    # LaunchAngels and loadedJobs only:
    # with every LaunchDaemon's names served, a client's look-up started the runtime's logd and notifyd under dxrun and the run hung
    # (830 lane, Linux host); a LaunchDaemon not started keeps the old answer for its names (the catalogue's launchOnDemand serves some, unstarted)
    angels = os.path.join(simroot, "System", "Library", "LaunchAngels") + os.sep
    for p, is_extra in paths:
        try: job = load_job(p, flags)
        except Exception: continue
        label = job.get("Label")
        if not label or label in started or (not is_extra and job.get("Disabled") is True): continue
        a = list(job.get("ProgramArguments") or ([job["Program"]] if job.get("Program") else []))
        if not a: continue
        prog = job.get("Program") or a[0]
        prog = prog if job.get("RootedSimulatorPath") else simroot + prog
        a[0] = prog
        job_for_word = job
        if is_extra and isinstance(job.get("MachServices"), dict):
            cleaned_ms = {
                k: ({mk: mv for mk, mv in v.items() if mk != "_ExperimentalNonLaunching"} if isinstance(v, dict) else v)
                for k, v in job["MachServices"].items()
            }
            job_for_word = dict(job)
            job_for_word["MachServices"] = cleaned_ms
        jw = lshost_job_word(p, job_for_word)
        if not jw and is_extra:
            fallback_job = dict(job_for_word)
            fallback_job["POSIXSpawnType"] = "Adaptive"
            jw = lshost_job_word(p, fallback_job)
        if not jw: continue
        env = ["XPC_SERVICE_NAME=" + label, "HOME=" + data, "CFFIXED_USER_HOME=" + data, "TMPDIR=" + data + "/tmp/"]
        env += ["%s=%s" % (k, v) for k, v in (job.get("EnvironmentVariables") or {}).items() if isinstance(v, str)]
        extra_env = os.environ.get("INIX_JOB_ENV_" + label.replace(".", "_"), "").split()
        extra_ins = [x for x in ((job_inserts or {}).get(label) or ()) if x]
        for word in extra_env:
            if word.startswith("DYLD_INSERT_LIBRARIES="):
                for lib in word[22:].split(":"):
                    if lib and lib not in extra_ins:
                        extra_ins.append(lib)
            elif "=" in word:
                env.append(word)
        env += springboard_daemon_env_defaults(label, env, springboard, voiceover_groups=voiceover_groups)
        if extra_ins:
            for idx, item in enumerate(env):
                if item.startswith("DYLD_INSERT_LIBRARIES="):
                    merged = []
                    for lib in extra_ins + [x for x in item[22:].split(":") if x]:
                        if lib not in merged:
                            merged.append(lib)
                    env[idx] = "DYLD_INSERT_LIBRARIES=" + ":".join(merged)
                    break
            else:
                env.append("DYLD_INSERT_LIBRARIES=" + ":".join(extra_ins))
        if any("\t" in x or "\x1f" in x or "\n" in x for x in a + env + [prog, jw]): continue
        serves = "2" if (is_extra and label in prewarm_set) else ("1" if is_extra or p.startswith(angels) else "0")
        line = "\t".join([label, prog, "\x1f".join(a), "\x1f".join(env), jw[len("LSHOST_JOB="):], serves])
        if is_extra or label not in by_label:
            by_label[label] = line
    return list(by_label.values())


def launch_watchdog_limits(startup_s, alive_s, ax_after, done_file):
    """Allow a scheduled AX capture to finish after a late startup."""
    reserve = 0
    if done_file and ax_after is not None and math.isfinite(ax_after) and ax_after > 0 and math.isfinite(alive_s):
        reserve = max(0, math.ceil(alive_s))
    # Keep the existing teardown grace for the device and broker.
    return startup_s + reserve + 30, startup_s + reserve + 60


def wait_alive_window(pid, duration, done_file, relaunched):
    """Wait for the completion file, a relaunch, app exit, or the end of the window."""
    started = time.monotonic()
    end = started + duration
    other, next_scan = relaunched(), 0.0
    completed = False
    while other is None:
        remaining = end - time.monotonic()
        if not remaining > 0 or not alive(pid):
            break
        if done_file and os.path.exists(done_file):
            completed = True
            break
        time.sleep(min(0.2, remaining))
        if time.monotonic() >= next_scan:
            other, next_scan = relaunched(), time.monotonic() + 1
    return other, min(duration, time.monotonic() - started), completed


def main(argv):
    if argv == ["--self-test"]: self_test(); sys.exit(0)
    if argv == ["--self-test-screenshot"]: screenshot_test(); sys.exit(0)
    alive_s, limit, want, until_exit, device = 5.0, 600, None, False, os.environ.get("INIX_SIM_DEVICE") or None
    wait_logs, wait_log_exact, shot, io_shots, ax_after, ax_max_depth, ax_max_nodes, install_apps = [], False, None, False, None, None, None, []
    done_file = None
    springboard = os.environ.get("INIX_SIM_SPRINGBOARD") == "1"
    voiceover_groups = os.environ.get("INIX_SIM_VOICEOVER_GROUPS") == "1"
    sharesheet = os.environ.get("INIX_SIM_SHARESHEET") == "1"
    webkit = os.environ.get("INIX_SIM_WEBKIT") == "1"
    xcuitest = os.environ.get("INIX_SIM_XCUITEST") == "1"
    udid = str(uuid.uuid4()).upper()
    while argv and argv[0].startswith("--"):
        if argv[0] == "--until-exit": until_exit = True; argv = argv[1:]
        elif argv[0] == "--springboard": springboard = True; argv = argv[1:]
        elif argv[0] == "--voiceover-groups": voiceover_groups = True; argv = argv[1:]
        elif argv[0] == "--sharesheet": sharesheet = True; argv = argv[1:]
        elif argv[0] == "--webkit": webkit = True; argv = argv[1:]
        elif argv[0] == "--xcuitest": xcuitest = True; argv = argv[1:]
        elif argv[0] == "--install-app" and len(argv) > 1:
            if not argv[1]: die(2, "--install-app takes an APP.app path")
            install_apps.append(os.path.abspath(argv[1].rstrip("/"))); argv = argv[2:]
        elif argv[0] == "--io-screenshots": io_shots = True; argv = argv[1:]
        elif argv[0] == "--done-file" and len(argv) > 1:
            if not argv[1]: die(2, "--done-file takes a path")
            done_file = os.path.abspath(argv[1]); argv = argv[2:]
        elif argv[0] == "--ax-translator" and len(argv) > 1:   # 14.INIX-923: the bridge asks the accessibility translator for the frontmost app's tree that many seconds after the open
            try: ax_after = float(argv[1])
            except ValueError: die(2, "--ax-translator takes SECONDS")
            argv = argv[2:]
        elif argv[0] == "--ax-max-depth" and len(argv) > 1:   # mo-9i927c: capped-scope accessibility traversal depth limit
            if not re.fullmatch(r"[0-9]+", argv[1]) or not (1 <= int(argv[1]) <= 64):
                die(2, "--ax-max-depth takes an integer in 1..64")
            ax_max_depth = int(argv[1]); argv = argv[2:]
        elif argv[0] == "--ax-max-nodes" and len(argv) > 1:   # mo-9i927c: capped-scope accessibility traversal node limit
            if not re.fullmatch(r"[0-9]+", argv[1]) or not (1 <= int(argv[1]) <= 10000):
                die(2, "--ax-max-nodes takes an integer in 1..10000")
            ax_max_nodes = int(argv[1]); argv = argv[2:]
        elif argv[0] == "--screenshot" and len(argv) > 1:
            if not argv[1]: die(2, "--screenshot takes a PATH")
            shot = os.path.abspath(argv[1]); argv = argv[2:]
        elif argv[0] == "--device" and len(argv) > 1: device = argv[1]; argv = argv[2:]
        elif argv[0] == "--udid" and len(argv) > 1:
            try: udid = str(uuid.UUID(argv[1])).upper()
            except ValueError: die(2, "--udid takes a UUID, not %r" % argv[1])
            argv = argv[2:]
        elif argv[0] == "--wait-for" and len(argv) > 1:
            want = argv[1].encode(); argv = argv[2:]
            if not want: die(2, "--wait-for takes a non-empty TEXT")
        elif argv[0] == "--wait-log" and len(argv) > 1:
            if not argv[1]: die(2, "--wait-log takes a non-empty TEXT")
            wait_logs.append(argv[1].encode()); argv = argv[2:]
        elif argv[0] == "--wait-log-exact":
            wait_log_exact = True; argv = argv[1:]
        elif argv[0] in ("--alive", "--timeout") and len(argv) > 1:
            try: v = float(argv[1])
            except ValueError: die(2, "%s takes seconds" % argv[0])
            if argv[0] == "--alive": alive_s = v
            else: limit = int(v)
            argv = argv[2:]
        else: die(2, "unknown option %s\n%s" % (argv[0], __doc__.split("\n\n")[1]))
    if not argv: die(2, "usage: sim-launch [--device NAME] [--udid UUID] [--springboard] [--screenshot PATH] [--io-screenshots] [--ax-translator SECONDS] [--alive SECONDS] [--wait-for TEXT] [--wait-log TEXT]... [--wait-log-exact] [--timeout SECONDS] APP.app [ARGS...]")
    if done_file and until_exit: die(2, "--done-file does not go with --until-exit")
    if shot and until_exit: die(2, "--screenshot does not go with --until-exit (the app ends before there is a screen to keep)")
    if shot and not springboard and not os.environ.get("INIX_APPSNAP"):
        die(2, "--screenshot without --springboard needs INIX_APPSNAP (the in-app snapshot library, scripts/darwinuser/appsnap/build.sh; scripts/render/appshot-lane.sh builds and sets it)")
    if shot and not springboard and not os.path.isfile(os.environ["INIX_APPSNAP"]):
        die(2, "INIX_APPSNAP is not a file: %s" % os.environ["INIX_APPSNAP"])
    if io_shots and not springboard: die(2, "--io-screenshots needs --springboard (the frames are SpringBoard's and the app's)")
    if io_shots and (until_exit or shot): die(2, "--io-screenshots does not go with --until-exit or --screenshot (the device starts with the Dynamic Island, and `simctl io` takes the screenshots)")
    if ax_after is not None and not springboard: die(2, "--ax-translator needs --springboard (the bridge asks for the frontmost app's tree)")
    if (ax_max_depth is not None or ax_max_nodes is not None) and ax_after is None:
        die(2, "--ax-max-depth and --ax-max-nodes need --ax-translator")
    if wait_logs and until_exit: die(2, "--wait-log does not go with --until-exit (that has no liveness window to start)")
    if wait_log_exact and not wait_logs: die(2, "--wait-log-exact needs --wait-log TEXT")
    if install_apps and not springboard: die(2, "--install-app needs --springboard (installd installs the extra app through simbridge)")
    for extra_app in install_apps:
        if not os.path.isfile(os.path.join(extra_app, "Info.plist")): die(2, "--install-app %s is not an app bundle (no Info.plist)" % extra_app)
    src = os.path.abspath(argv[0].rstrip("/"))
    if not os.path.isfile(os.path.join(src, "Info.plist")): die(2, "%s is not an app bundle (no Info.plist)" % argv[0])
    simroot, dxroot, dxrun = real_root(need("SIMROOT")), need("DXROOT"), need("DXRUN")
    lshost, broker = need("INIX_LSHOST"), need("INIX_MACHBROKER")
    bridge = os.environ.get("INIX_SIMBRIDGE") if springboard else None
    if springboard and not (bridge and os.path.isfile(bridge)):
        die(2, "--springboard needs INIX_SIMBRIDGE (the CoreSimulatorBridge stand-in, scripts/darwinuser/simbridge; the consumer entry sets it)")
    nh = os.environ.get("INIX_NOTIFYHOST")
    if nh and not os.path.isfile(nh): die(2, "INIX_NOTIFYHOST %s does not exist" % nh)
    catp = os.environ.get("INIX_SIM_CATALOGUE") or os.path.join(HERE, "coresim_catalogue.json")
    cat = __import__("json").load(open(catp))
    # 10.INIX-694: INIX_SIM_JOBSET=NAME takes launchDaemons, launchOnDemand, launchAfter and xpcServices from the catalogue's jobSets[NAME]
    # (launchservices: containermanagerd, installd, lsd and MobileInstallationHelperService, so that lsd builds its database)
    js = os.environ.get("INIX_SIM_JOBSET")
    if springboard:  # 14.INIX-865 / 14.INIX-813: the job set that boots SpringBoard (iOS) or PineBoard (tvOS)
        want_js = shell_jobset(cat)
        if js and js != want_js: die(2, "--springboard needs the %s job set, but INIX_SIM_JOBSET is %s" % (want_js, js))
        js = want_js
    if js:
        if js not in cat.get("jobSets", {}): die(2, "INIX_SIM_JOBSET %s is not in the catalogue's jobSets" % js)
        cat.update(cat["jobSets"][js])
    known = [t for t in cat["devicetypes"] if t.get("inix")]  # the device types whose spawn environment a Mac oracle captured
    key = device or default_device(cat, known)
    dt = next((t for t in known if key in (t["name"], t["identifier"])), None)
    if dt is None:
        what = "has no captured spawn environment" if any(key in (t["name"], t["identifier"]) for t in cat["devicetypes"]) else "is not a device type"
        die(2, "device %r %s; supported: %s" % (key, what, ", ".join(t["name"] for t in known)))
    ix = dt["inix"]
    rplat = runtime_platform(cat)
    sv = plistlib.load(open(os.path.join(simroot, "System", "Library", "CoreServices", "SystemVersion.plist"), "rb"))
    info = plistlib.load(open(os.path.join(src, "Info.plist"), "rb"))
    bid, exe_name = info.get("CFBundleIdentifier"), info.get("CFBundleExecutable")
    if not bid or not exe_name: die(2, "%s/Info.plist has no CFBundleIdentifier or CFBundleExecutable" % src)
    by_shell = runner_by_shell(cat, springboard, xcuitest)
    system_app, bridge_install = bridge_app_location(src, simroot) if bridge and (by_shell or not xcuitest) else (None, [])

    # a fresh device, laid out as simctl.py create and install lay it out (short paths: a socket path is limited to 108 bytes)
    home = os.environ.get("SIM_LAUNCH_HOME") or (os.path.join(os.environ["INIX_HOME"], "sim-launch") if os.environ.get("INIX_HOME") else tempfile.mkdtemp(prefix="sim-launch."))
    dev = os.path.join(home, udid); data = os.path.join(dev, "data"); logs = os.path.join(dev, "Logs")
    for p in data_folders(xcuitest): os.makedirs(os.path.join(data, p))
    os.makedirs(logs)
    open(os.path.join(data, "var/run/memory_warning_simulation"), "wb").close()  # libdispatch needs it (10.INIX-690)
    seed_audio_plists(data)
    # 14.INIX-865: SpringBoard draws no Dynamic Island, as in the Mac's screenshot: CoreSimulatorBridge sets this preference for each
    # `simctl io screenshot` on the Mac (14.INIX-862); a device that starts with it gives the same frames
    write_shell_preferences(data, cat, springboard, springboard and not io_shots and rplat == "iOS")
    if voiceover_groups:
        # 14.INIX-815 / 2.INIX-506: seed AXSVoiceOverNavigationStyle = 1 (Groups) before cfprefsd and VoiceOver start
        write_voiceover_groups_prefs(data)
    if xcuitest:
        # 14.INIX-813: pre-seed Accessibility preferences so backboardd and SpringBoard load AX during boot and post com.apple.accessibility.loaded
        ax_prefs = {"ApplicationAccessibilityEnabled": 1, "AccessibilityEnabled": True, "AutomationEnabled": 1}
        if voiceover_groups:
            # 14.789: suppress first-run VoiceOver modal alerts (such as "VoiceOver Gestures")
            # that otherwise capture SpringBoard focus and make axauditd reject target apps (-902).
            ax_prefs.update({
                "VoiceOverTouchUsageConfirmed": True,
                "VoiceOverTouchTutorialUsageConfirmed": True,
                "VoiceOverTouchUserHasReadNoHomeButtonGestureDescription": True,
            })
        with open(os.path.join(data, "Library/Preferences/com.apple.Accessibility.plist"), "wb") as f:
            plistlib.dump(ax_prefs, f, fmt=plistlib.FMT_BINARY)
    # 10.INIX-754: the device type's capabilities.plist, as the Mac captured it, where SIMULATOR_CAPABILITIES names it (on the Mac: inside the
    # .simdevicetype bundle; DXROOT has no device type bundles, so before this the path named no file)
    caps_src = os.path.join(os.path.dirname(os.path.abspath(catp)), "devicetypes", dt["identifier"] + ".capabilities.plist")  # beside the catalogue
    caps = os.path.join(dev, "devicetype", "capabilities.plist")
    if os.path.isfile(caps_src): os.makedirs(os.path.dirname(caps)); shutil.copyfile(caps_src, caps)
    else: caps = dxroot + dt.get("bundlePath", "") + "/Contents/Resources/capabilities.plist"
    cont = os.path.join(data, "Containers")
    app = system_app
    if not app:
        app = os.path.join(cont, "Bundle", "Application", str(uuid.uuid4()).upper(), os.path.basename(src))
        shutil.copytree(src, app, symlinks=True)
    adata = os.path.join(cont, "Data", "Application", str(uuid.uuid4()).upper())
    for p in ("Documents", "Library/Caches", "Library/Preferences", "SystemData", "tmp"): os.makedirs(os.path.join(adata, p))
    # 14.INIX-813: with --springboard --xcuitest, installd sweeps unregistered bundle containers on boot, so run XCTRunner from its staged source path
    # 10.INIX-830: the same holds for the launchservices job set (installd runs there too): the first WKWebView run in it ended with
    # `lshost: spawn .../Bundle/Application/UUID/WkHostProbe.app/WkHostProbe: 2` (ENOENT, the swept container), so it runs from its source path as well
    exe = os.path.join(src, exe_name) if ((springboard and xcuitest and not by_shell) or (js in ("launchservices", "wkhost") and not springboard)) else os.path.join(app, exe_name)

    # the environment CoreSimulator gives a launched app (simctl.py sim_env and cmd_launch; oracle 41581646533)
    # INIX_SIM_PLATFORM_DIR: CoreSimulator's folder of the platform, when it comes with the runtime (scripts/ci/simrt-inputs.sh) and not with the dxroot
    plat = os.environ.get("INIX_SIM_PLATFORM_DIR") or os.path.join(
        dxroot, "Library/Developer/PrivateFrameworks/CoreSimulator.framework/Versions/A/Resources/Platforms", cat.get("platformDir", "iphoneos"))
    disp = os.path.join(data, "Library/Application Support/Simulator/extended_display.plist")
    lsock = "/private/var/tmp/com.apple.launchd.%s"
    rnd = lambda: uuid.uuid4().hex[:10]
    env = {
        "CFFIXED_USER_HOME": adata, "HOME": adata, "TMPDIR": os.path.join(adata, "tmp"), "_DYLD_CLOSURE_HOME": adata,
        "DYLD_FALLBACK_FRAMEWORK_PATH": simroot + "/System/Library/Frameworks", "DYLD_FALLBACK_LIBRARY_PATH": simroot + "/usr/lib",
        "DYLD_ROOT_PATH": simroot, "DYLD_SHARED_CACHE_DIR": simroot + "/System/Library/Caches/com.apple.dyld",
        "IOS_SIMULATOR_SYSLOG_SOCKET": "/private/var/tmp/com.apple.CoreSimulator.SimDevice.%s/syslogsock" % udid,
        "IPHONE_SHARED_RESOURCES_DIRECTORY": data, "IPHONE_SIMULATOR_ROOT": simroot, "IPHONE_TVOUT_EXTENDED_PROPERTIES": disp,
        "LS_ENABLE_BUNDLE_LOCALIZATION_CACHING": "1",
        "PATH": ":".join(simroot + p for p in ("/usr/bin", "/bin", "/usr/sbin", "/sbin", "/usr/local/bin")),
        "RWI_LISTEN_SOCKET": lsock % rnd() + "/com.apple.webinspectord_sim.socket",
        "SIMULATOR_ARCHS": "arm64",
        "SIMULATOR_AUDIO_DEVICES_PLIST_PATH": data + "/var/run/com.apple.coresimulator.audio.plist",
        "SIMULATOR_AUDIO_SETTINGS_PATH": data + "/var/run/simulatoraudio/audiosettings.plist",
        "SIMULATOR_BOOT_TIME": str(int(time.time())),
        "SIMULATOR_CAPABILITIES": caps,
        "SIMULATOR_DEVICE_NAME": dt["name"], "SIMULATOR_EXTENDED_DISPLAY_PROPERTIES": disp,
        # 14.INIX-807: the iNIX SimFramebuffer stand-in (scripts/darwinuser/simfb) gives backboardd its display; Apple's plug-in needs the
        # host's CoreSimulatorService
        "SIMULATOR_FRAMEBUFFER_FRAMEWORK": os.environ.get("INIX_SIM_FRAMEBUFFER") or plat + "/Library/PrivateFrameworks/SimFramebuffer.framework/SimFramebuffer",
        "SIMULATOR_HID_SYSTEM_MANAGER": plat + "/Library/Frameworks/SimulatorHID.framework",
        "SIMULATOR_HOST_HOME": home, "SIMULATOR_LEGACY_ASSET_SUFFIX": ix.get("legacyAssetSuffix", ""), "SIMULATOR_LOG_ROOT": logs,
        "SIMULATOR_MAINSCREEN_HEIGHT": ix.get("mainScreenHeight", ""), "SIMULATOR_MAINSCREEN_PITCH": ix.get("mainScreenPitch", ""),
        "SIMULATOR_MAINSCREEN_SCALE": ix.get("mainScreenScale", ""), "SIMULATOR_MAINSCREEN_WIDTH": ix.get("mainScreenWidth", ""),
        "SIMULATOR_MEMORY_WARNINGS": data + "/var/run/memory_warning_simulation",
        "SIMULATOR_MODEL_IDENTIFIER": ix.get("modelIdentifier", dt.get("modelIdentifier", "")), "SIMULATOR_PRODUCT_CLASS": ix.get("productClass", ""),
        "SIMULATOR_ROOT": simroot, "SIMULATOR_RUNTIME_BUILD_VERSION": sv["ProductBuildVersion"], "SIMULATOR_RUNTIME_VERSION": sv["ProductVersion"],
        "SIMULATOR_SHARED_RESOURCES_DIRECTORY": data, "SIMULATOR_UDID": udid,
        "SIMULATOR_VERSION_INFO": "CoreSimulator 0 - Device: %s (%s) - Runtime: %s %s (%s) - DeviceType: %s" % (
            dt["name"], udid, rplat, sv["ProductVersion"], sv["ProductBuildVersion"], dt["name"]),
        "TESTMANAGERD_REMOTE_AUTOMATION_SIM_SOCK": lsock % rnd() + "/com.apple.testmanagerd.remote-automation.uds",
        "TESTMANAGERD_SIM_SOCK": lsock % rnd() + "/com.apple.testmanagerd.unix-domain.socket",
        "XPC_FLAGS": "0x0", "XPC_SIMULATOR_LAUNCHD_NAME": "com.apple.CoreSimulator.SimDevice." + udid,
        "XPC_SERVICE_NAME": "UIKitApplication:%s[%04x][rb-legacy]" % (bid, int(uuid.uuid4().hex[:4], 16)),
    }
    if cat.get("extendedDisplay") is False:  # mo-4zvmmv: a watch or a Vision Pro has no second display (the spawn step of the Mac oracle of 10.INIX-674)
        for k in ("IPHONE_TVOUT_EXTENDED_PROPERTIES", "SIMULATOR_EXTENDED_DISPLAY_PROPERTIES"): env.pop(k)
    # 14.INIX-807, 14.INIX-817: the iNIX IOSurface stand-in (and optional softmtl GPU stand-in when INIX_SOFTMTL is set) go into every job and the app, first in DYLD_INSERT_LIBRARIES
    surf = sim_standin_inserts()
    def inserts(more):
        if springboard:
            merged = merge_dyld_inserts(surf, more)
        else:
            merged = surf + more
        return ["DYLD_INSERT_LIBRARIES=" + ":".join(merged)] if merged else []
    app_ins, app_words = [], []
    for k, v in os.environ.items():
        if not (k.startswith("SIMCTL_CHILD_") and len(k) > 13): continue
        # 10.INIX-742: inserted libraries go to the app only, as with `simctl launch`. In the shared environment lshost and backboardd would load
        # them first, and libXCTestBundleInject removes itself from DYLD_INSERT_LIBRARIES there, so the app would never get it.
        if k[13:] == "DYLD_INSERT_LIBRARIES": app_ins.append(v)
        else: env[k[13:]] = v

    # the launchd jobs (simctl.py launch_daemons): lshost words for each, and the Mach service names lshost answers for
    # 10.INIX-862: the runtime's cfprefsd runs in every device, as launchd_sim runs it on the Mac, so a preference change one process
    # makes reaches the others (CoreSimulatorBridge sets SpringBoard's SBSuppressDynamicIslandCompletely for each `simctl io screenshot`,
    # 14.INIX-809 R3 58s). It goes first, so that it is up before any job reads a preference.
    daemons = [CFPREFSD] + [l for l in cat.get("launchDaemons", []) if l != CFPREFSD]
    opt_daemons = set(cat.get("optionalDaemons") or ())
    loaded_daemons = []
    daemon_services = []
    words, names = [], []
    backboard_frame_dir = None
    backboard_executable = None
    flags = FeatureFlags(simroot)   # 14.INIX-837
    for label in daemons:
        jp = resolve_daemon_plist(simroot, label)
        if not os.path.isfile(jp) and label in opt_daemons:
            continue
        job = load_job(jp, flags)
        job_label = job.get("Label") if isinstance(job.get("Label"), str) and job.get("Label") else label
        loaded_daemons.append(job_label)
        a = list(job.get("ProgramArguments") or [job["Program"]]); a[0] = simroot + a[0]
        if words: words.append("--")
        jw = lshost_job_word(jp, job)
        # INIX_JOB_ENV_<label with _ for .>: extra NAME=VALUE words for one job (diagnosis, e.g. an os_log tap); its DYLD_INSERT_LIBRARIES joins the stand-in's
        extra = os.environ.get("INIX_JOB_ENV_" + label.replace(".", "_"), "").split()
        if not extra and job_label != label:
            extra = os.environ.get("INIX_JOB_ENV_" + job_label.replace(".", "_"), "").split()
        if frame_writer(cat) in (label, job_label):
            backboard_executable = a[0]
            for i, word in enumerate(extra):
                key, _, value = word.partition("=")
                if key == "INIX_SFB_FRAME_DIR":
                    backboard_frame_dir = os.path.abspath(value) if value else ""
                    extra[i] = key + "=" + backboard_frame_dir
                    break
        more = [w[22:] for w in extra if w.startswith("DYLD_INSERT_LIBRARIES=")]
        try:
            more = springboard_guard_inserts(label, more, springboard, job_label=job_label)
        except ValueError as ex:
            die(2, str(ex))
        job_env_words = [w for w in extra if not w.startswith("DYLD_INSERT_LIBRARIES=")]
        job_env_words += jobset_env(cat, job_label, job_env_words)
        job_env_words += springboard_daemon_env_defaults(job_label, job_env_words, springboard, voiceover_groups=voiceover_groups)
        if label != job_label:
            job_env_words += springboard_daemon_env_defaults(label, job_env_words, springboard, voiceover_groups=voiceover_groups)
        words += inserts(more) + job_env_words + ["XPC_SERVICE_NAME=" + job_label] + ([jw] if jw else []) + ["HOME=" + data, "CFFIXED_USER_HOME=" + data, "TMPDIR=" + data + "/tmp/"] + a
        mnames = sorted(job.get("MachServices", {}))
        daemon_services.append(mnames)
        names += mnames
    cat["launchDaemons"] = loaded_daemons
    # 14.INIX-809 A2: the simulator has no Darwin notify server, so the stand-in is the first service
    nname = None
    if nh:
        words, nname = notify_group(nh, data, words, os.environ.get("INIX_NOTIFYHOST_LOG") == "1")
        names.append(nname)
    # 14.INIX-830: clientJobs, job plists (absolute paths) started as lshost clients before the app, each with its Label as
    # XPC_SERVICE_NAME and lshost's record of the job (the CoreSimulator bridge: R3, 14.INIX-809; a probe daemon: osservice830_linux.sh).
    # RootedSimulatorPath true: the program is a host path, as launchd_sim reads it (Mac oracle 43594705097); else under the runtime root.
    for path in cat.get("clientJobs", []):
        job = load_job(path, flags)
        a = list(job.get("ProgramArguments") or [job["Program"]])
        prog = job.get("Program") or a[0]
        a[0] = prog if job.get("RootedSimulatorPath") else simroot + prog
        jw = lshost_job_word(path, job)
        words += ["--", "XPC_SERVICE_NAME=" + job["Label"]] + ([jw] if jw else []) + ["HOME=" + data, "CFFIXED_USER_HOME=" + data,
                                                                                    "TMPDIR=" + data + "/tmp/"] + a
        names += sorted(job.get("MachServices", {}))
    # 14.INIX-865: --springboard: the last client is the CoreSimulator bridge job (its plist is written here, Program from INIX_SIMBRIDGE). It gets the
    # bundle id, this command's limit and the path of any bundle to install, then asks SpringBoard
    # to open it; runningboardd then submits the app to lshost (0x3e8). No app client follows, since lshost runs its clients one after another.
    bridge_group = None
    ctl = os.path.join(logs, "ctl")   # 14.INIX-920: the bridge's screenshot control (scripts/darwinuser/iosnap.py)
    if io_shots or ax_after is not None: os.makedirs(ctl)   # 14.INIX-923: also the bridge's accessibility reply (ctl/ax.dump.done)
    if bridge:
        bp = os.path.join(logs, "bridge.plist")
        with open(bp, "wb") as fh: plistlib.dump(bridge_job(bridge), fh)
        job = load_job(bp, flags)
        jw = lshost_job_word(bp, job)
        shell_id = shell_bundle_id(cat)
        bridge_env = springboard_bridge_env_defaults([])
        bridge_group = inserts([]) + bridge_env + ["XPC_SERVICE_NAME=" + job["Label"]] + ([jw] if jw else []) + [
            "HOME=" + data, "CFFIXED_USER_HOME=" + data, "TMPDIR=" + data + "/tmp/"] + (
            ["INIX_BRIDGE_SHELL_ID=" + shell_id] if shell_id != "com.apple.springboard" else []) + (
            ["INIX_BRIDGE_CTL=" + ctl] if io_shots or ax_after is not None else []) + (
            ["INIX_BRIDGE_AX_AFTER=%g" % ax_after] if ax_after is not None else []) + (
            ["INIX_BRIDGE_AX_MAX_DEPTH=%d" % ax_max_depth] if ax_max_depth is not None else []) + (
            ["INIX_BRIDGE_AX_MAX_NODES=%d" % ax_max_nodes] if ax_max_nodes is not None else []) + (
            ["INIX_BRIDGE_INSTALL_EXTRA=" + ":".join(install_apps)] if install_apps else []) + (
            bridge_mode(xcuitest, by_shell)) + bridge_shown(cat) + (
            ["INIX_BRIDGE_WARM_VOICEOVER=1"] if (xcuitest and voiceover_groups) else []) + (
            [bridge, bid, str(limit)] + bridge_install)
        names += sorted(job.get("MachServices", {}))
    for label in cat.get("launchOnDemand", []):
        names += sorted(load_job(resolve_daemon_plist(simroot, label), flags).get("MachServices", {}))
    # 10.INIX-694: XPC service bundles (launchd's XPCService jobs): lshost gets each one's identifier, executable and XPCService dictionary
    # from its Info.plist, serves the identifier as its endpoint, and starts it when a client looks it up
    xsv = []
    for rel in cat.get("xpcServices", []):
        bp = simroot + rel
        bi = plistlib.load(open(os.path.join(bp, "Info.plist"), "rb"))
        items = []
        for k, v in (bi.get("XPCService") or {}).items():
            if isinstance(v, bool): items.append("%s=b:%d" % (k, v))
            elif isinstance(v, str): items.append("%s=s:%s" % (k, v))
            else: die(2, "%s: XPCService key %s has a type lshost does not pass on (%s)" % (bp, k, type(v).__name__))
        e = "%s|%s|%s" % (bi["CFBundleIdentifier"], os.path.join(bp, bi["CFBundleExecutable"]), ",".join(items))
        if any(c in x for x in items + [bp] for c in ";|,"): die(2, "%s: a path or value holds ; | or ," % bp)
        xsv.append(e); names.append(bi["CFBundleIdentifier"])
    log = os.path.join(logs, "launch-%s.log" % bid)
    # 14.INIX-921: --screenshot without --springboard: the in-app snapshot library goes into the app only, with the PNG's path
    if shot and not springboard:
        # the library writes into the app's own tmp (a /tmp or /var/tmp path would be moved into dxrun's DXRUN_TMP, which the host does not see); the PNG
        # goes to PATH only after the size check, so a failed run leaves no file at PATH
        snap = os.path.join(adata, "tmp", "appsnap.png")
        app_ins.append(os.environ["INIX_APPSNAP"]); app_words.append("INIX_APPSNAP_OUT=" + snap)
        try: os.unlink(shot)
        except OSError: pass
    if not bridge:
        app_words = direct_app_job_words(logs, bid, exe, env["XPC_SERVICE_NAME"], loaded_daemons) + app_words
    app_words = inserts(app_ins) + app_words
    # the stand-ins' own settings (diagnosis logs; the IOSurface directory, default the device's data/tmp/inix-iosurface) reach every process
    for k in ("INIX_SFB_LOG", "INIX_IOSURFACE_LOG", "INIX_IOSURFACE_DIR"):
        if os.environ.get(k): env[k] = os.environ[k]
    # SpringBoard uses its own frame directory unless the caller supplies one.
    frame_dir = None
    if springboard and backboard_frame_dir != "":
        frame_dir = os.path.abspath(backboard_frame_dir or env.get("INIX_SFB_FRAME_DIR") or os.path.join(logs, "frames"))
        env["INIX_SFB_FRAME_DIR"] = frame_dir; os.makedirs(frame_dir, exist_ok=True)
        if io_shots: env.setdefault("INIX_SFB_KEEP", "24")   # 14.INIX-920: the stand-in keeps the last 24 frames as numbered files (simfb.m), for iosnap.py
    # every launchDaemons job is started as a service (fixtures/lshost.c LSHOST_SERVICES; default: the first one only)
    env["LSHOST_SERVICES"] = str(services(len(cat.get("launchDaemons", [])), nh))
    started = set()
    for label in cat.get("launchDaemons", []): started.add(label)
    for path in cat.get("clientJobs", []): started.add(plistlib.load(open(path, "rb")).get("Label"))
    if bridge: started.add(BRIDGE_LABEL)
    lf = os.path.join(logs, "lshost-loaded-%s.txt" % bid)
    extra_loaded = list(cat.get("loadedJobs", []))
    if xcuitest: extra_loaded += testmanagerd_jobs(simroot, logs)
    if by_shell: env["LSHOST_CLIENT_APP"] = bid  # the runner is runningboardd's job, and its output is the verdict: it comes to this command's own streams
    if voiceover_groups: extra_loaded += voiceover_jobs(simroot)
    if sharesheet: extra_loaded += sharesheet_jobs(simroot)
    job_inserts = voiceover_job_inserts(surf) if voiceover_groups else None
    with open(lf, "w") as fh:
        fh.write("".join(l + "\n" for l in loaded_jobs(simroot, flags, started, data, extra_loaded, job_inserts=job_inserts, springboard=springboard, voiceover_groups=voiceover_groups)))
    env["LSHOST_LOADED"] = lf
    env.update({"LSHOST_NAMES": ",".join(n + "$" for n in names), "LSHOST_XPC_FLAGS": "0x0", "LSHOST_QUIET": "2" if springboard else "1", "LSHOST_LOG": log})
    checkin_map = lshost_checkin(daemon_services, nname)
    if checkin_map: env["LSHOST_CHECKIN"] = checkin_map
    gate = staging_gate(data, loaded_daemons)
    if gate: env["LSHOST_UNTIL_GONE"] = gate
    after_name = launch_after_name(cat, bridge)
    if after_name: env["LSHOST_AFTER_NAME"] = after_name
    if xsv: env.update({"LSHOST_XPC_SERVICES": ";".join(xsv), "LSHOST_XPC_HOME": data})  # the services' HOME, as the daemons' (oracle 43581973670)
    xpc_paths = jobset_xpc_paths(simroot, cat)
    is_safari = bid == MOBILE_SAFARI_BUNDLE_ID
    webkit_enabled = webkit or is_safari
    if sharesheet:
        # 14.INIX-815 / 10.466: explicit curated XPCServices paths for ShareSheet / SharingUIService / UIKit and host app / .appex bundles; never auto-scan PrivateFrameworks
        for d in sharesheet_xpc_paths(simroot, [src] + install_apps):
            if d not in xpc_paths:
                xpc_paths.append(d)
    if webkit_enabled:
        # 10.466: explicit curated WebKit (and Mobile Safari) XPCServices paths for WKWebView / MobileSafari under --springboard
        for d in webkit_xpc_paths(simroot, [src] + install_apps, include_safari=is_safari):
            if d not in xpc_paths:
                xpc_paths.append(d)
    if xpc_paths:
        env["LSHOST_XPC_PATHS"] = ":".join(xpc_paths)
        env.setdefault("LSHOST_XPC_HOME", data)
    env.update(cat.get("lshostEnv", {}))  # a job set's lshost and dxrun settings (10.INIX-694: the diagnosticd sink, lsd's user-sessions answer; mo-4zvmmv: visionOS's shared memory entries)
    if webkit_enabled:
        merge_lshost_extensions(env, webkit_extension_prefixes(bid))
    if voiceover_groups:
        merge_lshost_extensions(env, voiceover_extension_prefixes())
        env.update(runner_prerequisites(rplat, bridge, xcuitest, by_shell, voiceover_groups))
    if sharesheet:
        merge_lshost_extensions(env, sharesheet_extension_prefixes([src] + install_apps))
    # WebKit, Mobile Safari, and ShareSheet submit separate jobs through lshost. Give those
    # processes the same IOSurface implementation as the app and backboardd. Do not inject
    # iosurf.dylib for voiceover_groups: it also injects into testmanagerd, which then hits
    # com.apple.metal.simulator.testmanagerd and traps (SIGTRAP 0x85).
    if surf and (js == "wkhost" or sharesheet or webkit_enabled):
        env.setdefault("LSHOST_SUBMIT_INSERT", ":".join(surf))
    # 14.INIX-817: when INIX_SOFTMTL is set, forward softmtl env vars, sink com.apple.metal.simulator, and pass stand-in inserts to submitted jobs.
    apply_softmtl_env(env)
    # 14.INIX-812: with SpringBoard and INIX_SIM_INPUT=1, lshost serves IndigoHIDRegistrationPort, the host side of the simulator's HID input, and hands each record of
    # this spool to backboardd (sim-ui appends them). The spool starts empty, so that input of an earlier run is not replayed. Off by default: with the registration
    # backboardd's HID system comes up, which the springboard lane (14.INIX-865) has not been compared with the Mac for.
    if springboard and (os.environ.get("INIX_SIM_INPUT") == "1" or xcuitest):
        spool = os.path.join(data, "inix-indigo.spool"); open(spool, "wb").close(); env["LSHOST_INDIGO"] = spool
        env.setdefault("DXRUN_MEMSHARE", "1")  # 14.INIX-936: backboardd's HID client connection needs shared memory entries; other lanes keep the copies of main
    # 10.INIX-738: every launchDaemons job is a service, started at once, as launchd_sim starts them (lshost: the first N command groups)
    if len(cat.get("launchDaemons", [])) + (1 if nh else 0) > 1: env["LSHOST_SERVICES"] = str(services(len(cat.get("launchDaemons", [])), nh))
    springboard_lowprio_default(env, springboard)  # 14.806
    # lshost's own settings from the caller's environment win (LSHOST_QUIET=, LSHOST_ROUTINE_ERR=0xID=ERR for a diagnosis run)
    for k, v in os.environ.items():
        if k.startswith("LSHOST_"):
            if v: env[k] = v
            else: env.pop(k, None)   # an empty value removes it (LSHOST_QUIET= : lshost dumps every message)

    sock = broker_socket_path(tempfile.gettempdir(), "inix-sim-%s.sock" % udid[:8])
    to = shutil.which("timeout") or "timeout"
    ds_bound = os.environ.get("INIX_SIM_DS_BOUND")  # 10.INIX-877: seconds to wait for display.services before the one restart; 0 turns it off
    try: ds_bound = float(ds_bound) if ds_bound else DS_BOUND
    except ValueError: die(2, "INIX_SIM_DS_BOUND takes seconds")
    bk = pr = seen = None; relays = []

    # dxrun as run.sh starts it (qemu-aarch64 with a Neoverse N2 model on x86_64), with the app's environment as the guest's whole
    # environment (simctl.py dx_command): DXRUN_GUEST_ENV keeps dxrun's own settings out of it
    client = (bridge_group + ["--"] + app_words + [exe] + list(argv[1:])) if (bridge_group and xcuitest and not by_shell) else (bridge_group if bridge_group else app_words + [exe] + list(argv[1:]))
    inner = [dxrun, "-r", dxroot, lshost] + words + ["--"] + client
    # 10.INIX-862: no __CFPREFERENCES_AVOID_DAEMON here: the device's processes use its cfprefsd, as on the Mac. 4.INIX-616 keeps the
    # setting for dxrun batches of build tools (run.sh, ibtool and the like), which run outside any device.
    env.update({"DXRUN_BROKER": sock, "DXRUN_LAUNCHD": lshost, "DXRUN_GUEST_ENV": "INVOCATION_ID:SYSTEMD_EXEC_PID:JOURNAL_STREAM"})
    env.pop("__CFPREFERENCES_AVOID_DAEMON", None)
    for k, v in os.environ.items():
        if k.startswith("DXRUN_") and k not in env and k not in ("DXRUN_NO_SCOPE",): env[k] = v
    # 10.INIX-861: the device starts with dxrun's task tokens (10.INIX-708, 10.INIX-860): a task port crosses to another process of the device
    # as on the Mac, so each client's CAContext reaches backboardd with its task port (R3 58m/run 63). DXRUN_TASKTOKENS=0 (or
    # SIMCTL_CHILD_DXRUN_TASKTOKENS=0) turns them off
    env.setdefault("DXRUN_TASKTOKENS", "1")
    pidsuspend_default(env, springboard)  # 14.INIX-914
    dxrun_cache_dir_default(env, home)  # 14.806
    # 10.INIX-902: the device's launchd_sim, its services, lshost and the app are separate dxrun trees that share files and sockets under Darwin's /tmp
    # and /private/var/tmp: one DXRUN_TMP for all of them. The caller's (copied above) is used and never removed; else, with an absolute host TMPDIR,
    # $TMPDIR/dxrun-s.XXXXXX, removed when sim-launch ends (after halt() has stopped the device). The device's own TMPDIR (env above) is not the host's.
    if "DXRUN_TMP" not in env and (os.environ.get("TMPDIR") or "").startswith("/"):
        dxtmp = tempfile.mkdtemp(prefix="dxrun-s.", dir=os.environ["TMPDIR"])
        env["DXRUN_TMP"] = dxtmp
        atexit.register(shutil.rmtree, dxtmp, True)
    inner = dxrun_command(inner, env)
    def start(lim):
        """The device's broker, then the device (bounded by lim seconds), with their relays; called once, or twice after a restart."""
        nonlocal bk, pr, seen, relays
        if os.path.exists(sock): os.unlink(sock)
        staging_mark(env.get("LSHOST_UNTIL_GONE", ""))
        device_limit, broker_limit = launch_watchdog_limits(lim, alive_s, ax_after, done_file)
        bk = subprocess.Popen([to, str(broker_limit), broker, "-socket", sock], stdin=subprocess.DEVNULL, stdout=open(os.path.join(logs, "machbroker.log"), "wb"),
                              stderr=subprocess.STDOUT, start_new_session=True)
        end = time.monotonic() + 10
        while not os.path.exists(sock) and bk.poll() is None and time.monotonic() < end: time.sleep(0.05)
        if not os.path.exists(sock): die(2, "the device's broker did not start (%s)" % os.path.join(logs, "machbroker.log"))
        # the app's output through pipes, relayed line by line, so --wait-for can see it (stderr stays stderr)
        sys.stdout.flush(); sys.stderr.flush()
        # 10.INIX-877: the outer timeout gives stop() time to record a hung device before the watchdog kills it.
        pr = subprocess.Popen([to, "-k", "5", str(device_limit)] + inner, env=env, cwd="/", stdin=subprocess.DEVNULL, start_new_session=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        seen = threading.Event()
        new_relays = [threading.Thread(target=relay, args=(f, d, want, seen), daemon=True)
                      for f, d in ((pr.stdout, sys.stdout.buffer), (pr.stderr, sys.stderr.buffer))]
        relays = new_relays
        for t in new_relays:
            if halted: break
            t.start()

    def halt(evidence, suffix=""):
        """Stop the device, its jobs and its broker; with evidence, keep the process list before the kill and the device logs after it."""
        ev = None
        if pr is not None:
            if evidence:  # 10.INIX-877: the process list before the kill, the device logs after it
                try:
                    ev = evidence_dir(bid, suffix)
                    if ev: evidence_ps(ev, pr.pid)
                except Exception: pass
            try: victims = collect(log, pr.pid)  # 10.INIX-877: before the kill, while the children still point at their parents
            except Exception: victims = set()
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try: os.killpg(pr.pid, sig)
                except OSError: pass
                e = time.monotonic() + 5
                while group_alive(pr.pid) and time.monotonic() < e: time.sleep(0.1)
                if not group_alive(pr.pid): break
            try: pr.wait(5)
            except subprocess.TimeoutExpired: pass
            try: reap(victims)  # the device's jobs live in their own sessions: the group kill missed them (cfprefsd stayed after every launch)
            except Exception: pass
        join_relays(relays)  # the app's last lines, before this command's own
        terminate_broker(bk)
        if ev:
            try: evidence_logs(ev, logs)
            except Exception: pass
            sys.stderr.write("sim-launch: evidence in %s\n" % ev)

    halted = False
    def on_signal(signum, _frame):
        nonlocal halted
        if halted: return
        halted = True
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        try: halt(False)
        finally: sys.exit(128 + signum)
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    t0 = time.monotonic()
    start(limit)

    def stop(code, msg=None):
        halt(bool(msg))
        if msg:
            sys.stdout.flush(); sys.stderr.write("sim-launch: %s\n" % msg)
            # the launch log's last lines, without the look-ups lshost does not answer (libtrace retries com.apple.diagnosticd for each message)
            try:
                ls = [l for l in open(log, "rb").read().splitlines() if not l.startswith((b"lshost: msg id ", b"lshost: unknown "))]
                sys.stderr.write("--- %s (last 40 lines without look-up noise)\n%s\n" % (log, b"\n".join(ls[-40:]).decode(errors="replace")))
            except OSError: pass
        sys.exit(code)

    # the app's pid: lshost logs its spawn once backboardd has checked in (the app's start, as FrontBoard would report it)
    mark = (lambda line: spawn_pid(line, exe)) if (springboard and (by_shell or not xcuitest)) else ("lshost: spawned %s pid " % exe).encode()
    # 14.INIX-877: the restart looks for display.services, the first thing backboardd does; SpringBoard's own check-in comes later
    after = backboard_service(cat) if springboard else cat.get("launchAfter")
    first, ta = True, t0
    while True:
        res, pid = wait_spawn(log, mark, after, ds_bound, first, ta, t0 + limit, lambda: pr.poll() is not None)
        gone = ended_daemon(log) if first and pid is None and pr.poll() is not None else None
        if res != "restart" and not gone: break
        # 10.INIX-877: backboardd never checked in display.services (cause open), or mo-4zvmmv: a daemon ended. One restart, within what is left of --timeout.
        waited = int(time.monotonic() - ta)
        halt(True, "-attempt1")
        try: os.replace(log, log + ".attempt1")
        except OSError: pass
        sys.stderr.write("sim-launch: restart after %s ended with status %s in %d s\n" % (gone + (waited,)) if gone else restart_msg(after, waited)); sys.stderr.flush()
        first, ta = False, time.monotonic()
        start(max(1, int(limit - (ta - t0))))
    if pid is None: stop(1, "%s did not start (exit %s after %d s)" % (bid, pr.poll(), time.monotonic() - t0))
    print("%s: %d" % (bid, pid), flush=True)
    frame_pid = None
    if frame_dir:
        if backboard_executable:
            if HERE not in sys.path: sys.path.insert(0, HERE)
            from sfbraw2png import frame_writer_pid
            frame_pid = frame_writer_pid(log, backboard_executable)
        if frame_pid is None:
            msg = "screenshot: cannot identify the %s frame writer in %s" % (frame_writer(cat).rpartition(".")[2], log)
            if shot or io_shots: stop(1, msg)
            print(msg, file=sys.stderr)
    if frame_pid is not None:
        size = [int(ix.get("mainScreenWidth") or 0), int(ix.get("mainScreenHeight") or 0)]
        sp = publish_screenshot_state(dev, udid, bid, frame_dir, size, ctl if io_shots else None,
                                      frame_pid=frame_pid, log=os.path.abspath(log), executable=backboard_executable)
        atexit.register(lambda: os.path.exists(sp) and os.unlink(sp))
        if io_shots:
            print("io-screenshots: %s" % sp, flush=True)
    if until_exit:
        st = None
        while st is None and time.monotonic() - t0 < limit:
            try:
                for line in open(log, "rb").read().splitlines():
                    parsed = exit_status(line, pid)
                    if parsed is not None: st = parsed
            except (OSError, ValueError): pass
            if st is None:
                if pr.poll() is not None and not alive(pid): time.sleep(1); st = st if st is not None else -1
                else: time.sleep(0.5)
        if st is None: stop(1, "%s (pid %d) still running after --timeout %d s" % (bid, pid, limit))
        if st == -1: stop(1, "%s (pid %d) ended without an exit status in the launch log" % (bid, pid))
        for t in relays: t.join(10)  # the app's last lines before this command's own
        target_id = os.environ.get("SIMCTL_CHILD_INIX_TARGET_APP_ID")
        if xcuitest and target_id and not st:
            with open(log, "rb") as f: crash = target_crash(f, target_id)
            if crash: stop(1, crash)
        if st & 0x7f: print("killed by signal %d" % (st & 0x7f), flush=True); stop(128 + (st & 0x7f))
        print("exited %d" % ((st >> 8) & 0xff), flush=True); stop((st >> 8) & 0xff)
    if wait_logs:  # 13.INIX-895: a loaded job's demand launch can come after the app's start; its line is in the launch log
        why = wait_log(log, wait_logs, t0 + limit, lambda: pr.poll() is not None,
                       exact=wait_log_exact, reserve=alive_s + SCREENSHOT_WAIT if shot else 0)
        if why: stop(1, "%s (pid %d): %s (%d s after the launch)" % (bid, pid, why, time.monotonic() - t0))
    if want:
        while not seen.is_set() and alive(pid) and time.monotonic() - t0 < limit: seen.wait(0.2)
        if not seen.is_set():
            stop(1, "%s (pid %d) %s without printing %r (%d s after the launch)" % (
                bid, pid, "is still running" if alive(pid) else "exited", want.decode(errors="replace"), time.monotonic() - t0))
    # 14.INIX-939 (--springboard): under load runningboardd has started the app twice, as job [5998] and 3.5 s later as job [0e0f] (run 45635880632), and
    # stopped the first one. This command follows the first pid and would report an exit, and the device log holds the lines of both runs, which no gate
    # of a lane can tell apart. So a second spawn line of the app ends the launch with RELAUNCH_RC, and the evidence of both starts is kept.
    spawn_log, spawned = LaunchLogScanner(), []
    def relaunched():
        if not springboard: return None
        new, reset = new_spawns(log, exe, spawn_log)
        if reset:
            spawned.clear()
        spawned.extend(new)
        return relaunch_of(pid, spawned)
    require_ax_reply = done_file and ax_after is not None
    # 14.INIX-920: with --io-screenshots the window ends early when the caller creates CTL/done (the screenshots are taken)
    done_file = done_file or (os.path.join(ctl, "done") if io_shots else None)
    other, alive_done, completed = wait_alive_window(pid, alive_s, done_file, relaunched)
    if other is None and not alive(pid):  # the second spawn line can come after the first app has gone
        g = time.monotonic() + 10
        while other is None and time.monotonic() < g:
            time.sleep(0.5); other = relaunched()
    if other is not None:
        reported_pids = dict.fromkeys(spawned)
        if pid not in reported_pids:
            reported_pids = dict.fromkeys([pid, *reported_pids])
        stop(RELAUNCH_RC, "%s was started twice (pids %s), %d s after the first start: runningboardd launched it again, so the device log holds the lines of both runs; "
                          "launch the device again" % (bid, ", ".join(str(p) for p in reported_pids), time.monotonic() - t0))
    if not alive(pid): stop(1, "%s (pid %d) exited within %g s of its start" % (bid, pid, alive_s))
    if require_ax_reply and not completed: stop(1, "no AX translator reply within %g s (%s)" % (alive_s, done_file))
    print("alive after %g s" % (alive_done if done_file else alive_s), flush=True)
    if shot and not springboard:  # 14.INIX-921: ask the library in the app for its snapshot, wait for the PNG (bounded)
        size = (int(ix.get("mainScreenWidth") or 0), int(ix.get("mainScreenHeight") or 0))
        open(snap + ".want", "w").close()
        e = min(time.monotonic() + SCREENSHOT_WAIT, t0 + limit); res = None
        while res is None and time.monotonic() < e and alive(pid):
            if os.path.exists(snap + ".err"): stop(1, "screenshot: the app's snapshot failed: %s" % open(snap + ".err", errors="replace").read().strip())
            if os.path.exists(snap):
                try: res = png_size(snap)
                except ValueError as ex: stop(1, "screenshot: %s" % ex)
            if res is None: time.sleep(0.5)
        if res is None: stop(1, "screenshot: the app wrote no PNG (does it show a window? give --alive more seconds)")
        if res != size: stop(1, "screenshot: the app's PNG is %dx%d, the screen is %dx%d" % (res[0], res[1], size[0], size[1]))
        shutil.copyfile(snap, shot + ".part"); os.replace(shot + ".part", shot)
        print("screenshot %s %dx%d" % (shot, res[0], res[1]), flush=True)
    elif shot:  # 14.INIX-810: the screen as `simctl io screenshot` gives it; a frame can still be on its way, so wait for one (bounded)
        if frame_pid is None: stop(1, "screenshot: no backboardd frame capture is configured")
        from iosnap import SnapError, device_state
        try:
            state = device_state(home, udid)
        except SnapError as ex:
            stop(1, "screenshot: %s" % ex)
        e = min(time.monotonic() + SCREENSHOT_WAIT, t0 + limit); res = None
        writer_error = None
        while res is None and time.monotonic() < e and alive(pid):
            try:
                res = take_screenshot(frame_dir, shot, size, state=state)
                writer_error = None
            except SnapError as ex:
                writer_error = ex
            except ValueError as ex:
                stop(1, "screenshot: %s" % ex)
            if res is None: time.sleep(1)
        if writer_error is not None: stop(1, "screenshot: %s" % writer_error)
        if res is None: stop(1, "screenshot: %s kept no frame in %s (is the app on screen? give --alive more seconds)" % (frame_writer(cat).rpartition(".")[2], frame_dir))
        print("screenshot %s %dx%d" % (shot, res[0], res[1]), flush=True)
    # simctl terminate: the app is stopped; then its launchd jobs and the device's broker
    try: os.kill(pid, signal.SIGKILL)
    except OSError: pass
    e = time.monotonic() + 10
    while alive(pid) and time.monotonic() < e: time.sleep(0.1)
    if alive(pid): stop(1, "%s (pid %d) still running after SIGKILL" % (bid, pid))
    print("terminated", flush=True)
    stop(0)


if __name__ == "__main__":
    main(sys.argv[1:])
