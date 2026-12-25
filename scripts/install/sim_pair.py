#!/usr/bin/env python3
"""Install an iPhone app with an embedded watch app on a paired iOS and watchOS simulator pair, run only on a macOS host (8.INIX-179; its workflow codesign-verify-inix-179.yml was removed by
10.INIX-770: every cell is EQ on Linux in scripts/darwinuser/pair739.sh or dropped with the Macs, docs/research/inix-770-ios-launch-verdict.md).
Standard library, Python 3.9 compatible.

  sim_pair.py IPA... [--out FILE]

Per IPA a fresh iPhone simulator and Apple Watch simulator are created, paired, booted, and Apple's `codesign --verify --deep --strict` runs on the app and its watch app as Linux signed them.
Then the iPhone app is installed on the iPhone simulator and the watch simulator is polled for the watch app (does the companion install reach the paired watch by itself?). If it does not,
the watch app is installed on the watch simulator directly. Both apps are launched. Everything is recorded, nothing is judged: the cases differ only in the watch app's Info.plist keys
(WKCompanionAppBundleIdentifier, WKRunsIndependentlyOfCompanionApp), so the results show what each key changes. Simulators, not devices. Results are printed between INIX-179-JSON markers.
"""
import argparse, glob, json, os, plistlib, re, shutil, signal, subprocess, sys, tempfile, time, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "signing"))
import sig_dump


ORDER_TEST = False
NO_WATCH_LAUNCH = False   # 10.INIX-739: owner decision 10.INIX-737 drops the watch app launch and the WatchConnectivity traffic with the Macs


def sh(*a, check=False, timeout=240, quiet=False):
    """Run a command with a timeout (a hung simctl once blocked the runner for 20 minutes); a timeout returns exit 124 with the command in stderr. Each call is logged."""
    if not quiet: print("+", " ".join(a[:6]), flush=True)
    try: p = subprocess.run(a, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e: p = subprocess.CompletedProcess(a, 124, "", f"timed out after {timeout}s: {' '.join(a[:5])}")
    if not quiet: print("  rc", p.returncode, (p.stderr or p.stdout).strip()[-160:].replace("\n", " "), flush=True)
    if check and p.returncode: raise RuntimeError(f"{' '.join(a[:4])}: exit {p.returncode}: {(p.stderr or p.stdout).strip()[:300]}")
    return p


def runtimes(prefix):
    rts = [r for r in json.loads(sh("xcrun", "simctl", "list", "-j", "runtimes").stdout)["runtimes"] if r.get("isAvailable") and r["identifier"].split(".")[-1].startswith(prefix)]
    return rts[-1] if rts else None


def types(rt, prefix): return [t for t in rt.get("supportedDeviceTypes", []) if t["name"].startswith(prefix)]


def listed(udid, bid): return bid in sh("xcrun", "simctl", "listapps", udid).stdout


def listed_watch(w, wbid): return wbid in sh("xcrun", "simctl", "listapps", w, quiet=True).stdout


def wait_watch(w, wbid, secs):
    """Seconds until the paired watch lists the watch app, or None."""
    t0 = time.time()
    while time.time() - t0 < secs:
        if listed_watch(w, wbid): return round(time.time() - t0)
        time.sleep(3)
    return None


def reboot(*us):
    """Shut the simulators down, then boot them in the order given and wait for each."""
    for u in us: sh("xcrun", "simctl", "shutdown", u)
    for u in us: sh("xcrun", "simctl", "bootstatus", u, "-b", timeout=300)


LADDER_FAILS = 0   # 10.INIX-576: consecutive cases where no step of the full ladder showed the watch app; after two, later cases wait once (90 s) instead of 330 s plus reboots


def companion_install(ph, w, pbid, wbid, steps, short=False):
    """Does `simctl install` of the iPhone app put the watch app on the paired watch (7.INIX-178)? The phone app is installed already. Waits, then tries what usually makes the companion
    sync run (the phone app launched, the watch rebooted, both rebooted) and stops at the first that shows the watch app. Every step is recorded with its wait. True when the watch has it."""
    def launch_phone(): sh("xcrun", "simctl", "launch", ph, pbid); time.sleep(10); sh("xcrun", "simctl", "terminate", ph, pbid)
    ladder = (("wait_after_install", lambda: None, 90), ("launch_phone_app", launch_phone, 60), ("reboot_watch", lambda: reboot(w), 90), ("reboot_both", lambda: reboot(w, ph), 90))
    for name, act, secs in (ladder[:1] if short else ladder):
        act(); got = wait_watch(w, wbid, secs); steps.append({"step": name, "watch_app_listed_after_s": got, "waited_s": secs})
        if got is not None: return True
    return False


def conduit_log(u):
    """What the simulator's companion-install daemons logged (the reason, when the watch app does not arrive)."""
    lg = sh("xcrun", "simctl", "spawn", u, "log", "show", "--last", "15m", "--style", "compact", "--predicate", '(process CONTAINS[c] "conduit") OR (process CONTAINS[c] "ACX") OR (subsystem CONTAINS[c] "AppConduit")', timeout=120, quiet=True).stdout
    return sorted({l.split("] ", 1)[-1][:300] for l in lg.splitlines() if l.strip() and not l.startswith("Timestamp")})[:40]


def order_test(ph, w, pbid, wbid):
    """8.INIX-435, activation order: queued transfers are handed to an app when it connects to wcd. Send from one side while the other app is NOT running, then launch the receiver
    (without -inix-autosend) and count what it received since the marker; then the other direction. Returns {direction: {"received": {channel: n}, "wcd": [...]}}."""
    out = {}
    for name, (su, sb, ru, rb) in (("watch_sends_phone_launches_later", (w, wbid, ph, pbid)), ("phone_sends_watch_launches_later", (ph, pbid, w, wbid))):
        for u, b in ((ph, pbid), (w, wbid)): sh("xcrun", "simctl", "terminate", u, b, quiet=True)
        mark = sh("date", "+%Y-%m-%d %H:%M:%S", quiet=True).stdout.strip()
        sh("xcrun", "simctl", "launch", su, sb, "-inix-autosend"); time.sleep(50); sh("xcrun", "simctl", "terminate", su, sb)
        sh("xcrun", "simctl", "launch", ru, rb); time.sleep(45)
        lg = sh("xcrun", "simctl", "spawn", ru, "log", "show", "--start", mark, "--info", "--debug", "--style", "compact", "--predicate", 'eventMessage CONTAINS "INIX-WC" OR process == "wcd"', timeout=180, quiet=True).stdout
        lines = [l.split("] ", 1)[-1][:240] for l in lg.splitlines()]
        got = wc_summary({"r": [l for l in lines if "INIX-WC" in l]})["r"]["received"]
        keep = [l for l in lines if re.search(r"(?i)dequeu|deliver|didReceive|pairingID", l)]
        out[name] = {"received": got, "wcd": sorted(set(keep))[:25]}
        sh("xcrun", "simctl", "terminate", ru, rb)
    return out


def wcd_log(u):
    """Lines of the WatchConnectivity daemon (subsystem com.apple.WatchConnectivity, process wcd or IDS-bound helpers) about installed state and the queued transfers (8.INIX-435)."""
    pred = 'subsystem CONTAINS[c] "WatchConnectivity" OR process == "wcd" OR eventMessage CONTAINS[c] "isWatchAppInstalled" OR eventMessage CONTAINS[c] "userInfoTransfer" OR eventMessage CONTAINS[c] "fileTransfer"'
    lg = sh("xcrun", "simctl", "spawn", u, "log", "show", "--last", "5m", "--info", "--debug", "--style", "compact", "--predicate", pred, timeout=180, quiet=True).stdout
    keep = [l.split("] ", 1)[-1][:280] for l in lg.splitlines() if re.search(r"(?i)dequeu|deliver|receiv|install|transfer|userinfo|companion|activat|7006|7018|not supported|result:", l)]
    seen, out = set(), []
    for l in keep:
        if l not in seen: seen.add(l); out.append(l)
    return {"lines": len(keep), "unique_head": out[:60], "unique_tail": out[-15:]}


def wc_summary(lines):
    """{side: {"sent": {channel: n}, "received": {channel: n}}} from the INIX-WC lines of each side (unique lines, so one per id and sequence). Delivered in a direction: the sender's sent count
    is matched by the other side's received count (WatchConnectivity may coalesce updateApplicationContext, which keeps only the latest value, so that channel is judged by 'received > 0')."""
    out = {}
    for side, ls in lines.items():
        o = out[side] = {"sent": {}, "received": {}}
        for l in ls:
            for key, tag in (("sent", "INIX-WC send channel="), ("received", "INIX-WC received channel=")):
                if tag in l: ch = l.split(tag, 1)[1].split()[0]; o[key][ch] = o[key].get(ch, 0) + 1
    return out


def one(ipa, ph, w):
    """One IPA on the shared, booted, paired simulators. Leaves both simulators clean for the next case."""
    name = os.path.basename(ipa)[:-4]; d = tempfile.mkdtemp(prefix="inix179-"); r = {"case": name, "steps": {}}
    try:
        zipfile.ZipFile(ipa).extractall(d); app = glob.glob(d + "/Payload/*.app")[0]; watch = glob.glob(app + "/Watch/*.app")
        if not watch: raise RuntimeError("no Watch/*.app in the IPA")
        watch = watch[0]; pi, wi = (plistlib.load(open(x + "/Info.plist", "rb")) for x in (app, watch)); pbid, wbid = pi["CFBundleIdentifier"], wi["CFBundleIdentifier"]
        r.update(phone=pbid, watch=wbid, watch_keys={k: wi.get(k) for k in ("WKApplication", "WKCompanionAppBundleIdentifier", "WKRunsIndependentlyOfCompanionApp", "WKWatchOnly")})
        for label, x in (("phone", app), ("watch", watch)):
            v = sh("codesign", "--verify", "--deep", "--strict", "--verbose=2", x); r["steps"]["codesign_" + label] = {"exit": v.returncode, "output": (v.stderr + v.stdout).strip()[-200:]}
        i = sh("xcrun", "simctl", "install", ph, app); r["steps"]["install_phone"] = {"exit": i.returncode, "output": (i.stderr + i.stdout).strip()[-300:]}
        if i.returncode: return r
        global LADDER_FAILS
        short = LADDER_FAILS >= 2; auto = companion_install(ph, w, pbid, wbid, r["steps"].setdefault("companion_install", []), short=short); r["steps"]["companion_install_short_ladder"] = short
        if not short: LADDER_FAILS = 0 if auto else LADDER_FAILS + 1
        r["steps"]["watch_app_on_paired_watch_after_phone_install"] = {"present": auto}
        if not auto: r["conduit_log"] = {"phone": conduit_log(ph), "watch": conduit_log(w)}
        if not auto:
            j = sh("xcrun", "simctl", "install", w, watch); r["steps"]["install_watch_directly"] = {"exit": j.returncode, "output": (j.stderr + j.stdout).strip()[-300:]}
        for label, u, bid, x in (("phone", ph, pbid, app),) + ((("watch", w, wbid, watch),) if not NO_WATCH_LAUNCH else ()):
            l = sh("xcrun", "simctl", "launch", u, bid, "-inix-autosend"); time.sleep(3)
            r["steps"]["launch_" + label] = {"exit": l.returncode, "output": (l.stdout + l.stderr).strip()[-200:], "alive_after_3s": bid in sh("xcrun", "simctl", "spawn", u, "launchctl", "list", quiet=True).stdout}
            if l.returncode:   # why it was denied: run the executable inside the simulator and keep what dyld or the process prints
                c = sh("xcrun", "simctl", "get_app_container", u, bid, "app").stdout.strip(); exe = os.path.join(c, wi["CFBundleExecutable"] if label == "watch" else pi["CFBundleExecutable"])
                e = sh("xcrun", "simctl", "spawn", u, exe, timeout=20); r["steps"]["launch_" + label]["spawn"] = {"exit": e.returncode, "output": (e.stderr + e.stdout).strip()[-400:]}
                cs = sh("codesign", "-dvv", "--entitlements", "-", exe, quiet=True); vt = sh("xcrun", "vtool", "-show-build", exe, quiet=True)
                r["steps"]["launch_" + label]["diagnosis"] = {"codesign": (cs.stderr + cs.stdout).strip()[-700:], "build": vt.stdout.strip()[-300:]}
        if r["steps"]["launch_phone"]["exit"] == 0 and r["steps"].get("launch_watch", {}).get("exit") == 0:   # both run: WatchConnectivity traffic (7.INIX-178). The apps send over every channel for ~40 s and log INIX-WC lines.
            time.sleep(70); r["wc_log"] = {}
            for label, u in (("phone", ph), ("watch", w)):
                lg = sh("xcrun", "simctl", "spawn", u, "log", "show", "--last", "4m", "--style", "compact", "--predicate", 'eventMessage CONTAINS "INIX-WC"', timeout=120, quiet=True).stdout
                lines = sorted({l.split("] ", 1)[-1] if "] " in l else l for l in lg.splitlines() if "INIX-WC" in l})
                r["wc_log"][label] = lines[:90]
            r["wc_summary"] = wc_summary(r["wc_log"])
            r["wcd_log"] = {label: wcd_log(u) for label, u in (("phone", ph), ("watch", w))}   # 8.INIX-435: what the WatchConnectivity daemon says about the queued transfers
            r["pairs"] = sh("xcrun", "simctl", "list", "pairs", quiet=True).stdout[-1200:]
            if ORDER_TEST: r["order_test"] = order_test(ph, w, pbid, wbid)
        for u, bid in ((ph, pbid), (w, wbid)): sh("xcrun", "simctl", "terminate", u, bid); sh("xcrun", "simctl", "uninstall", u, bid)
        if r["steps"]["launch_phone"]["exit"]:   # same bundle signed again by Apple's codesign on the VM: tells the Linux signature from the binary
            exes = {"phone": os.path.join(app, pi["CFBundleExecutable"]), "watch": os.path.join(watch, wi["CFBundleExecutable"])}
            r["signature_linux"] = {k: sig_dump.dump(v) for k, v in exes.items()}   # field by field, to diff against Apple's (8.INIX-424)
            sh("codesign", "--force", "--deep", "--sign", "-", app); sh("codesign", "--force", "--sign", "-", watch); sh("codesign", "--force", "--deep", "--sign", "-", app)
            r["signature_apple"] = {k: sig_dump.dump(v) for k, v in exes.items()}
            i2 = sh("xcrun", "simctl", "install", ph, app); l2 = sh("xcrun", "simctl", "launch", ph, pbid)
            r["steps"]["apple_resigned_launch_phone"] = {"install": i2.returncode, "launch": l2.returncode, "output": (l2.stdout + l2.stderr).strip()[-160:]}
            sh("xcrun", "simctl", "terminate", ph, pbid); sh("xcrun", "simctl", "uninstall", ph, pbid)
            # the same entitlement the Linux signature carries, written by Apple's codesign: is the entitlement itself refused, or only rcodesign's blobs?
            ef = os.path.join(d, "gta.plist"); plistlib.dump({"get-task-allow": True}, open(ef, "wb"))
            sh("codesign", "--force", "--deep", "--sign", "-", "--entitlements", ef, app)
            r["signature_apple_entitled"] = {"phone": sig_dump.dump(exes["phone"])}
            i3 = sh("xcrun", "simctl", "install", ph, app); l3 = sh("xcrun", "simctl", "launch", ph, pbid)
            r["steps"]["apple_entitled_launch_phone"] = {"install": i3.returncode, "launch": l3.returncode, "output": (l3.stdout + l3.stderr).strip()[-160:]}
            sh("xcrun", "simctl", "terminate", ph, pbid); sh("xcrun", "simctl", "uninstall", ph, pbid)
    except Exception as e: r["error"] = str(e)[:300]
    finally: shutil.rmtree(d, ignore_errors=True)
    return r


def late_pair(ipa, ri, rw, wtype):
    """The companion sync might run at pairing time, not at install time: install the iPhone app on a booted phone first, then create, pair and boot a fresh watch, and look for the watch app (7.INIX-178)."""
    d = tempfile.mkdtemp(prefix="inix178l-"); made = []; r = {"case": os.path.basename(ipa)[:-4]}
    try:
        zipfile.ZipFile(ipa).extractall(d); app = glob.glob(d + "/Payload/*.app")[0]; watch = glob.glob(app + "/Watch/*.app")[0]
        pbid, wbid = (plistlib.load(open(x + "/Info.plist", "rb"))["CFBundleIdentifier"] for x in (app, watch))
        ph = sh("xcrun", "simctl", "create", "inix-179-latephone", (types(ri, "iPhone 17") or types(ri, "iPhone"))[-1]["identifier"], ri["identifier"], check=True).stdout.strip(); made.append(ph)
        sh("xcrun", "simctl", "bootstatus", ph, "-b", timeout=300); r["install_phone"] = sh("xcrun", "simctl", "install", ph, app).returncode
        w = sh("xcrun", "simctl", "create", "inix-179-latewatch", wtype, rw["identifier"], check=True).stdout.strip(); made.append(w)
        r["pair"] = sh("xcrun", "simctl", "pair", w, ph).returncode; sh("xcrun", "simctl", "bootstatus", w, "-b", timeout=300)
        r["watch_app_listed_after_s"] = wait_watch(w, wbid, 120)
    except Exception as e: r["error"] = str(e)[:300]
    finally:
        for u in made: sh("xcrun", "simctl", "shutdown", u, quiet=True); sh("xcrun", "simctl", "delete", u, quiet=True)
        shutil.rmtree(d, ignore_errors=True)
    return r


def control(ipa, ph):
    """An app that launched in 8.INIX-041, on this same phone simulator: tells a broken environment from a broken artefact."""
    d = tempfile.mkdtemp(prefix="inix179c-")
    try:
        zipfile.ZipFile(ipa).extractall(d); app = glob.glob(d + "/Payload/*.app")[0]; bid = plistlib.load(open(app + "/Info.plist", "rb"))["CFBundleIdentifier"]
        i = sh("xcrun", "simctl", "install", ph, app); l = sh("xcrun", "simctl", "launch", ph, bid); sh("xcrun", "simctl", "terminate", ph, bid); sh("xcrun", "simctl", "uninstall", ph, bid)
        return {"bundle": bid, "install": i.returncode, "launch": l.returncode, "output": (l.stdout + l.stderr).strip()[-200:]}
    finally: shutil.rmtree(d, ignore_errors=True)


def self_test():
    ls = {"phone": ["INIX-WC send channel=userInfo id=phone seq=1", "INIX-WC send channel=userInfo id=phone seq=2", "INIX-WC received channel=message id=watch seq=1", "INIX-WC activation state=2"],
          "watch": ["INIX-WC received channel=userInfo id=phone seq=1", "INIX-WC send channel=message id=watch seq=1"]}
    assert wc_summary(ls) == {"phone": {"sent": {"userInfo": 2}, "received": {"message": 1}}, "watch": {"sent": {"message": 1}, "received": {"userInfo": 1}}}, wc_summary(ls)
    assert wc_summary({"phone": []}) == {"phone": {"sent": {}, "received": {}}}
    global sh, wait_watch, reboot
    calls = []; real = (sh, wait_watch, reboot)
    try:   # the ladder stops at the first step that shows the watch app, and records the steps before it
        sh = lambda *a, **k: calls.append(a) or subprocess.CompletedProcess(a, 0, "", ""); reboot = lambda *u: calls.append(("reboot",) + u); answers = iter([None, None, 42])
        wait_watch = lambda w, b, secs: next(answers); steps = []
        assert companion_install("P", "W", "p.b", "w.b", steps) is True and [x["step"] for x in steps] == ["wait_after_install", "launch_phone_app", "reboot_watch"] and steps[-1]["watch_app_listed_after_s"] == 42, steps
        assert ("reboot", "W") in calls and ("reboot", "W", "P") not in calls
        answers = iter([None] * 4); steps = []; assert companion_install("P", "W", "p.b", "w.b", steps) is False and len(steps) == 4 and ("reboot", "W", "P") in calls
        answers = iter([None]); steps = []; assert companion_install("P", "W", "p.b", "w.b", steps, short=True) is False and [x["step"] for x in steps] == ["wait_after_install"]
    finally: sh, wait_watch, reboot = real
    print("self-test sim_pair: WatchConnectivity log summary and the companion-install ladder pass")


def main():
    global ORDER_TEST, NO_WATCH_LAUNCH
    ap = argparse.ArgumentParser(); ap.add_argument("ipa", nargs="+"); ap.add_argument("--out"); ap.add_argument("--order-test", action="store_true", help="8.INIX-435: send while the receiver is not running, launch it later"); ap.add_argument("--late-pair", action="store_true", help="also install the iPhone app first and pair a fresh watch afterwards"); ap.add_argument("--no-watch-launch", action="store_true", help="10.INIX-739: launch only the iPhone app; no watch app launch and no WatchConnectivity traffic (dropped with the Macs, 10.INIX-737)"); ap.add_argument("--budget", type=int, default=5400, help="10.INIX-576: seconds after which the remaining cases are recorded as skipped, so the JSON is always printed (a case takes about 7 minutes when the watch app never arrives)"); ap.add_argument("--control", help="a simulator IPA known to launch (8.INIX-041), installed and launched on the phone first"); a = ap.parse_args(); ORDER_TEST = a.order_test; NO_WATCH_LAUNCH = a.no_watch_launch; T0 = time.time(); left = lambda: a.budget - (time.time() - T0)
    for sg in (signal.SIGTERM, signal.SIGINT): signal.signal(sg, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))   # a cancelled job still prints what it has
    ri, rw = runtimes("iOS"), runtimes("watchOS"); out = {"host": sh("sw_vers", "-productVersion", quiet=True).stdout.strip(), "xcode": sh("xcodebuild", "-version", quiet=True).stdout.replace("\n", " ").strip(),
                                                           "ios_runtime": ri and ri["name"], "watchos_runtime": rw and rw["name"], "cases": []}; made = []
    try:
        if not (ri and rw): out["error"] = "an iOS and a watchOS simulator runtime are both required"
        else:
            for rt in json.loads(sh("xcrun", "simctl", "list", "-j", "devices", quiet=True).stdout)["devices"].values():   # simulators a cancelled run left behind hold memory and block the next boot
                for dv in rt:
                    if dv["name"].startswith("inix-179-"): sh("xcrun", "simctl", "shutdown", dv["udid"], quiet=True); sh("xcrun", "simctl", "delete", dv["udid"])
            # one pair for every case: booting is the slow part, and each case uninstalls what it installed
            ph = sh("xcrun", "simctl", "create", "inix-179-phone", (types(ri, "iPhone 17") or types(ri, "iPhone"))[-1]["identifier"], ri["identifier"], check=True).stdout.strip(); made.append(ph)
            w = None
            for wt in types(rw, "Apple Watch Series"):   # the first watch type the iPhone accepts
                w = sh("xcrun", "simctl", "create", "inix-179-watch", wt["identifier"], rw["identifier"], check=True).stdout.strip(); made.append(w)
                p = sh("xcrun", "simctl", "pair", w, ph)
                if p.returncode == 0: out["watch_device"] = wt["name"]; break
                w = None
            if not w: out["error"] = "no watch type pairs with the iPhone"
            else:
                for label, u in (("phone", ph), ("watch", w)):
                    for attempt in (1, 2):   # a first boot after another run's simulators went away has timed out; one retry from a shut-down device
                        b = sh("xcrun", "simctl", "bootstatus", u, "-b", timeout=300); out["boot_" + label] = b.returncode
                        if not b.returncode: break
                        sh("xcrun", "simctl", "shutdown", u)
                    if b.returncode: out["error"] = f"{label} simulator did not boot"
                if "error" not in out and a.control: out["control"] = control(a.control, ph)
                if "error" not in out: out["cases"] = [one(p, ph, w) if left() > 480 else {"case": os.path.basename(p)[:-4], "skipped": f"time budget of {a.budget} s used"} for p in a.ipa]
                if "error" not in out and a.late_pair:   # on fresh simulators, so the shared pair is shut down first (memory)
                    for u in (ph, w): sh("xcrun", "simctl", "shutdown", u, quiet=True)
                    wt = next(t for t in types(rw, "Apple Watch Series") if t["name"] == out["watch_device"]); out["late_pair"] = []
                    for p in a.ipa:   # 10.INIX-576: after three fresh pairs that never showed the watch app, the rest would only repeat the answer (2 to 3 minutes each)
                        none3 = len(out["late_pair"]) >= 3 and all(x.get("watch_app_listed_after_s") is None and "skipped" not in x for x in out["late_pair"][:3])
                        out["late_pair"].append({"case": os.path.basename(p)[:-4], "skipped": f"time budget of {a.budget} s used"} if left() <= 360 else {"case": os.path.basename(p)[:-4], "skipped": "the first three fresh pairs did not show the watch app either"} if none3 else late_pair(p, ri, rw, wt["identifier"]))
    except KeyboardInterrupt: out["error"] = "interrupted (the job was cancelled or timed out)"
    finally:
        for u in made: sh("xcrun", "simctl", "shutdown", u, quiet=True); sh("xcrun", "simctl", "delete", u, quiet=True)
    print("=====INIX-179-JSON-BEGIN====="); print(json.dumps(out, indent=1)); print("=====INIX-179-JSON-END=====")
    if a.out: json.dump(out, open(a.out, "w"), indent=1)
    return 0 if out["cases"] and "error" not in out and any("skipped" not in c for c in out["cases"]) else 1   # 10.INIX-576: the verdicts are in the JSON (pair-mismatch and pair-watchonly are meant to be refused at install); only a run that produced nothing fails


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test(); sys.exit(0)
    sys.exit(main())
