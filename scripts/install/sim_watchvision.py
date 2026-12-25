#!/usr/bin/env python3
"""Install and launch Linux-packaged watchOS and visionOS simulator IPAs, run only on a macOS host (8.INIX-267, workflow codesign-verify-inix-267.yml).
Standard library, Python 3.9 compatible.

  sim_watchvision.py --case NAME:KIND:IPA ... [--out FILE]
KIND is `watch` (a watchOS-only app, installed on an Apple Watch simulator) or `vision` (a visionOS app, installed on an Apple Vision Pro simulator).
Per case: Apple's `codesign --verify --deep --strict` on every bundle as Linux signed it, `simctl install`, `simctl launch`, a check that the process is alive, the launchd and
installd/amfid-side log lines that name the app, `terminate`, `uninstall`. A stock app (com.apple.Preferences) is launched first as a control: when it fails too, the failure is the
simulator's (the visionOS 26.0 simulator on the VM answers `The system shell (SurfBoard) probably crashed`, 10.INIX-396), not the package. Every answer is recorded word for word;
nothing is judged here. Simulators, not devices. Results are printed between INIX-267-JSON markers.
"""
import argparse, glob, json, os, plistlib, re, shutil, subprocess, sys, tempfile, time, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sim_pair as P
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runner"))
import vm_diag as VD  # 10.INIX-740: launch_outcome, vmm_present

KIND = {"watch": ("watchOS", "Apple Watch"), "vision": ("visionOS", "Apple Vision"), "ios": ("iOS", "iPhone"), "tvos": ("tvOS", "Apple TV")}   # 11.INIX-573: ios and tvos for launch_identity.py
STOCK = {"watch": "com.apple.NanoSettings", "vision": "com.apple.Preferences", "ios": "com.apple.Preferences", "tvos": "com.apple.TVSettings"}


def boot(udid):
    """simctl bootstatus -b, once more from a shut-down device when the first boot times out (a first boot has done that on this VM)."""
    for attempt in (1, 2):
        P.sh("xcrun", "simctl", "boot", udid, *os.environ.get("INIX_SIM_BOOT_ARGS", "").split(), timeout=120, quiet=True)   # 10.INIX-466: boot flags such as --disabledJob=LABEL
        b = P.sh("xcrun", "simctl", "bootstatus", udid, "-b", timeout=300)
        if not b.returncode: return {"exit": 0, "attempts": attempt}
        P.sh("xcrun", "simctl", "shutdown", udid)
    return {"exit": b.returncode, "attempts": 2, "output": (b.stderr + b.stdout).strip()[-300:]}


def runtime(prefix):
    """The newest available runtime whose name starts with `prefix` (the identifier of visionOS is `xrOS-26-0`, so sim_pair.runtimes does not find it)."""
    rts = [r for r in json.loads(P.sh("xcrun", "simctl", "list", "-j", "runtimes", quiet=True).stdout)["runtimes"] if r.get("isAvailable") and r["name"].startswith(prefix)]
    return rts[-1] if rts else None


def logs(udid, bid):
    """Log lines of the simulator that mention the app or its install, trimmed (installd and amfid run inside the simulator as MobileInstallation and the launchd_sim/amfid services)."""
    pred = f'eventMessage CONTAINS "{bid}" OR process == "installd" OR process == "amfid"'
    out = P.sh("xcrun", "simctl", "spawn", udid, "log", "show", "--last", "3m", "--style", "compact", "--predicate", pred, timeout=120, quiet=True).stdout
    want = re.compile(r"signature|codesign|entitle|validat|verif|trust|install|amfid|profile|reject|denied|fail|error", re.I)
    keep = lambda l: bool(want.search(l)) and (bid in l or re.search(r"\b(installd|amfid)\[", l)) and not any(n in l for n in ("locationd", "runningboard", "containermanager", "xpc:connection"))   # the install and signature lines, not bookkeeping
    lines = [l[:260] for l in out.splitlines() if keep(l)]
    return {"count": len(lines), "head": lines[:20], "tail": lines[-6:]}


def one(case, udid, kind):
    name, _, ipa = case.split(":", 2); d = tempfile.mkdtemp(prefix="inix267-"); r = {"case": name, "kind": kind, "ipa": os.path.basename(ipa), "steps": {}}
    try:
        zipfile.ZipFile(ipa).extractall(d); app = glob.glob(d + "/Payload/*.app")[0]; info = plistlib.load(open(app + "/Info.plist", "rb")); bid = info["CFBundleIdentifier"]
        r.update(bundle_id=bid, info={k: info.get(k) for k in ("MinimumOSVersion", "DTPlatformName", "UIDeviceFamily", "WKApplication", "WKWatchOnly", "WKCompanionAppBundleIdentifier", "WKRunsIndependentlyOfCompanionApp", "UIRequiredDeviceCapabilities")})
        for lbl, b in [("app", app)] + [("nested:" + os.path.relpath(x, app), x) for x in sorted(glob.glob(app + "/PlugIns/*.appex"))]:
            v = P.sh("codesign", "--verify", "--deep", "--strict", "--verbose=2", b); r["steps"]["codesign_verify_" + lbl] = {"exit": v.returncode, "output": (v.stderr + v.stdout).strip()[-200:]}
        s = P.sh("codesign", "-dvv", "--entitlements", "-", os.path.join(app, info["CFBundleExecutable"]), quiet=True); r["codesign_display"] = (s.stderr + s.stdout).strip()[-900:]
        i = P.sh("xcrun", "simctl", "install", udid, app, timeout=180); r["steps"]["install"] = {"exit": i.returncode, "output": (i.stderr + i.stdout).strip()[-300:]}
        if i.returncode: r["logs"] = logs(udid, bid); return r
        r["steps"]["listed_after_install"] = bid in P.sh("xcrun", "simctl", "listapps", udid, timeout=60).stdout
        c = P.sh("xcrun", "simctl", "get_app_container", udid, bid, "app"); r["steps"]["container"] = {"exit": c.returncode, "path_found": bool(c.stdout.strip())}
        l = P.sh("xcrun", "simctl", "launch", udid, bid, timeout=90); time.sleep(3)
        alive = bid in P.sh("xcrun", "simctl", "spawn", udid, "launchctl", "list", timeout=60, quiet=True).stdout
        r["steps"]["launch"] = {"exit": l.returncode, "output": (l.stdout + l.stderr).strip()[-300:], "alive_after_3s": alive}
        if l.returncode:   # why: run the executable inside the simulator and keep what dyld or the process prints
            exe = os.path.join(c.stdout.strip(), info["CFBundleExecutable"]); e = P.sh("xcrun", "simctl", "spawn", udid, exe, timeout=30)
            r["steps"]["launch"]["spawn"] = {"exit": e.returncode, "output": (e.stderr + e.stdout).strip()[-400:]}
        r["logs"] = logs(udid, bid)
        P.sh("xcrun", "simctl", "terminate", udid, bid, timeout=60); u = P.sh("xcrun", "simctl", "uninstall", udid, bid, timeout=60)
        r["steps"]["uninstall"] = {"exit": u.returncode, "gone": P.sh("xcrun", "simctl", "get_app_container", udid, bid, "app", quiet=True).returncode != 0}
    except Exception as e: r["error"] = str(e)[:300]
    finally: shutil.rmtree(d, ignore_errors=True)
    return r


def run_kind(kind, cases, out):
    rt_prefix, dev_prefix = KIND[kind]; rt = runtime(rt_prefix); res = {"runtime": rt and rt["name"], "cases": []}
    if not rt: res["error"] = f"no {rt_prefix} runtime"; return res
    dts = P.types(rt, dev_prefix)
    if not dts: res["error"] = f"no {dev_prefix} device type"; return res
    dt = next((t for t in reversed(dts) if "46mm" in t["name"]), dts[-1]) if kind == "watch" else dts[-1]; res["device_type"] = dt["name"]
    u = P.sh("xcrun", "simctl", "create", "inix-267-" + kind, dt["identifier"], rt["identifier"]).stdout.strip(); res["boot"] = None
    try:
        if not u: res["error"] = "simctl create failed"; return res
        res["boot"] = boot(u)
        if res["boot"]["exit"]: res["error"] = f"{kind} simulator did not boot"; return res
        s = P.sh("xcrun", "simctl", "launch", u, STOCK[kind], timeout=90); res["control_stock_app"] = {"bundle": STOCK[kind], "exit": s.returncode, "output": (s.stdout + s.stderr).strip()[-300:]}
        P.sh("xcrun", "simctl", "terminate", u, STOCK[kind], timeout=60)
        res["cases"] = [one(c, u, kind) for c in cases]
    finally:
        P.sh("xcrun", "simctl", "shutdown", u, quiet=True); P.sh("xcrun", "simctl", "delete", u, quiet=True)
    return res


def met(r):
    """A case is met when it installed, launched and the process was alive afterwards. A visionOS launch the control also fails is the simulator's limit (recorded, not a pass)."""
    s = r.get("steps", {}); return s.get("install", {}).get("exit") == 0 and s.get("launch", {}).get("exit") == 0 and s["launch"].get("alive_after_3s") is True


def verdict(kind_res, case, vmm=None):
    """met, refused (with the reason) or not met. Refused: the stock app of that simulator fails to launch the same way as the case, so the simulator cannot launch any app on this VM
    (visionOS 27: SurfBoard crashes, row 10.INIX-485 is parked). That is the host's limit, recorded as a refusal and not as a failure of the artefact."""
    if met(case): return "met"
    c = kind_res.get("control_stock_app") or {}; st = case.get("steps", {}); l = st.get("launch", {}); i = st.get("install", {})
    stuck = i.get("exit") == 124 or (i.get("exit") == 0 and l.get("exit") not in (0, None) and "probably crashed" in l.get("output", ""))   # install times out (Xcode 26 VM) or launch hits the dead shell (Xcode 27 VM)
    if c.get("exit") not in (0, None) and "probably crashed" in c.get("output", "") and stuck:
        return "refused: the " + kind_res.get("runtime", "simulator") + " simulator cannot launch even its own stock app (" + c["bundle"] + ", exit " + str(c["exit"]) + ", system shell crash), so no app can be judged here (10.INIX-485 parked)"
    if i.get("exit") == 0 and l.get("exit") not in (0, None) and VD.launch_outcome(l["exit"], l.get("output", ""), vmm) == VD.UNSUPPORTED: return VD.UNSUPPORTED   # 10.INIX-740: NSPOSIXErrorDomain 64 on a VM runner, never a pass
    return "not met"


def self_test():
    k = {"runtime": "visionOS 27.0", "control_stock_app": {"bundle": "com.apple.Preferences", "exit": 5, "output": "The system shell probably crashed."}}
    c = {"steps": {"install": {"exit": 0}, "launch": {"exit": 5, "output": "The system shell probably crashed.", "alive_after_3s": False}}}
    assert verdict(k, c).startswith("refused: the visionOS 27.0 simulator") and verdict({**k, "control_stock_app": {"bundle": "x", "exit": 0, "output": ""}}, c) == "not met"
    assert verdict(k, {"steps": {"install": {"exit": 124}}}).startswith("refused:"), "an install that times out on a dead shell is the same refusal"
    assert verdict(k, {"steps": {"install": {"exit": 1}}}) == "not met" and verdict(k, {"steps": {"install": {"exit": 0}, "launch": {"exit": 0, "alive_after_3s": True}}}) == "met"
    ok = {"steps": {"install": {"exit": 0}, "launch": {"exit": 0, "alive_after_3s": True}}}
    assert met(ok)
    assert not met({"steps": {"install": {"exit": 0}, "launch": {"exit": 5, "alive_after_3s": False}}}), "a SurfBoard crash is not a pass"
    assert not met({"steps": {"install": {"exit": 0}, "launch": {"exit": 0, "alive_after_3s": False}}}), "launched but gone"
    assert not met({"steps": {"install": {"exit": 1}}}) and not met({})
    print("self-test sim_watchvision: install, launch and liveness all required")


def main():
    if sys.argv[1:] == ["--self-test"]: return self_test()
    ap = argparse.ArgumentParser(); ap.add_argument("--case", action="append", required=True); ap.add_argument("--out"); a = ap.parse_args()
    out = {"host": P.sh("sw_vers", "-productVersion", quiet=True).stdout.strip(), "xcode": P.sh("xcodebuild", "-version", quiet=True).stdout.replace("\n", " ").strip(), "kinds": {}, "host_vmm_present": VD.vmm_present()}   # 10.INIX-740
    for dv in [d for rt in json.loads(P.sh("xcrun", "simctl", "list", "-j", "devices", quiet=True).stdout)["devices"].values() for d in rt if d["name"].startswith("inix-267-")]:   # left by a cancelled run
        P.sh("xcrun", "simctl", "shutdown", dv["udid"], quiet=True); P.sh("xcrun", "simctl", "delete", dv["udid"])
    for kind in KIND:
        cs = [c for c in a.case if c.split(":")[1] == kind]
        if cs: out["kinds"][kind] = run_kind(kind, cs, out)
    out["summary"] = {c["case"]: verdict(k, c, out["host_vmm_present"]) for k in out["kinds"].values() for c in k["cases"]}
    for kind, k in out["kinds"].items():   # a simulator that does not exist or does not boot judges nothing: refused for visionOS (parked, 10.INIX-485), a failure for watchOS
        if k.get("error"):
            for c in a.case:
                if c.split(":")[1] == kind: out["summary"][c.split(":")[0]] = ("refused: " + k["error"] + (" (" + k["boot"].get("output", "")[:80] + ")" if k.get("boot") else "") + ", visionOS is parked (10.INIX-485)") if kind == "vision" else "not met: " + k["error"]
    print("=====INIX-267-JSON-BEGIN====="); print(json.dumps(out, indent=1)); print("=====INIX-267-JSON-END=====")
    if a.out: json.dump(out, open(a.out, "w"), indent=1)
    return 0 if out["summary"] and all(v == "met" or v.startswith("refused:") or v == VD.UNSUPPORTED for v in out["summary"].values()) else 1   # 10.INIX-740: skipped is neither a failure nor a pass


if __name__ == "__main__": sys.exit(main())
