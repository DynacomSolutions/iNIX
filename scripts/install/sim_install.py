#!/usr/bin/env python3
"""Install and launch IPAs on an Apple simulator, run only on a macOS host (8.INIX-041, workflow install-sim.yml, removed in 10.INIX-699: the Linux lane is scripts/darwinuser/tvos673.sh). Standard library, Python 3.9 compatible.

  sim_install.py --case NAME:PLATFORM:IPA:EXPECT ... [--out FILE]
PLATFORM is ios or tvos. EXPECT is `install` (the app must install, launch and be removed) or `refuse` (the simulator must refuse it: a device-signed IPA).
Each case first runs Apple's `codesign --verify --deep --strict` on the unpacked app as Linux produced it, so the result is a second opinion on the signature.
Prints one JSON document between INIX-041-RESULTS markers (artifacts do not register on mac-vm-apple). Exit 0 only if every case met its expectation.
"""
import argparse, hashlib, json, os, plistlib, shutil, subprocess, sys, tempfile, time


def sh(*a, check=False):
    p = subprocess.run(a, capture_output=True, text=True)
    if check and p.returncode: raise RuntimeError(f"{' '.join(a[:3])}: exit {p.returncode}: {(p.stderr or p.stdout).strip()[:300]}")
    return p


def device(platform):
    rts = [r for r in json.loads(sh("xcrun", "simctl", "list", "-j", "runtimes").stdout)["runtimes"] if r.get("isAvailable") and r["identifier"].split(".")[-1].startswith({"ios": "iOS", "tvos": "tvOS"}[platform])]
    if not rts: return None, None
    rt = rts[-1]; want = {"ios": "iPhone", "tvos": "Apple TV"}[platform]
    types = [t for t in rt.get("supportedDeviceTypes", []) if t["name"].startswith(want)]
    return rt, (next((t for t in types if t["name"] in ("iPhone 17", "Apple TV 4K (3rd generation)")), types[-1]) if types else None)


def one(case, udid):
    name, platform, ipa, expect = case.split(":"); d = tempfile.mkdtemp(prefix="inix041-"); r = {"case": name, "platform": platform, "ipa_sha256": hashlib.sha256(open(ipa, "rb").read()).hexdigest(), "expect": expect}
    try:
        sh("unzip", "-q", ipa, "-d", d, check=True); app = os.path.join(d, "Payload", [x for x in os.listdir(os.path.join(d, "Payload")) if x.endswith(".app")][0])
        bid = plistlib.load(open(app + "/Info.plist", "rb"))["CFBundleIdentifier"]; r["bundle_id"] = bid
        v = sh("codesign", "--verify", "--deep", "--strict", "--verbose=2", app); r["codesign_verify"] = {"exit": v.returncode, "output": (v.stderr + v.stdout).strip()[-300:]}
        i = sh("xcrun", "simctl", "install", udid, app); r["install"] = {"exit": i.returncode, "output": (i.stderr + i.stdout).strip()[-300:]}
        if expect == "refuse": r["met"] = i.returncode != 0; return r
        if i.returncode: r["met"] = False; return r
        r["container"] = bool(sh("xcrun", "simctl", "get_app_container", udid, bid, "app").stdout.strip())
        l = sh("xcrun", "simctl", "launch", udid, bid); r["launch"] = {"exit": l.returncode, "output": (l.stdout + l.stderr).strip()[-200:]}
        pid = int(l.stdout.split(":")[-1]) if l.returncode == 0 and l.stdout.split(":")[-1].strip().isdigit() else 0
        time.sleep(3); ls = sh("xcrun", "simctl", "spawn", udid, "launchctl", "list").stdout; r["alive_after_3s"] = bid in ls  # informational: a stub app may exit at once
        sh("xcrun", "simctl", "terminate", udid, bid); sh("xcrun", "simctl", "uninstall", udid, bid)
        gone = sh("xcrun", "simctl", "get_app_container", udid, bid, "app").returncode != 0; r["removed"] = gone; r["pid"] = pid
        r["met"] = bool(pid) and r["container"] and gone
    except Exception as e: r["error"] = str(e)[:300]; r["met"] = False
    finally: shutil.rmtree(d, ignore_errors=True)
    return r


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--case", action="append", required=True); ap.add_argument("--out"); a = ap.parse_args()
    out = {"host": sh("sw_vers", "-productVersion").stdout.strip(), "xcode": sh("xcodebuild", "-version").stdout.replace("\n", " ").strip(), "devices": {}, "cases": []}; made = {}
    try:
        for c in a.case:
            p = c.split(":")[1]
            if p not in made:
                rt, dt = device(p)
                if not (rt and dt): out["devices"][p] = "no runtime or device type"; made[p] = None
                else:
                    u = sh("xcrun", "simctl", "create", "inix-041-" + p, dt["identifier"], rt["identifier"], check=True).stdout.strip(); made[p] = u
                    sh("xcrun", "simctl", "boot", u, check=True); sh("xcrun", "simctl", "bootstatus", u, "-b"); out["devices"][p] = rt["name"] + " " + rt["version"] + ", " + dt["name"]
            out["cases"].append(one(c, made[p]) if made[p] else {"case": c.split(":")[0], "met": False, "error": "no simulator for " + p})
    finally:
        for u in made.values():
            if u: sh("xcrun", "simctl", "shutdown", u); sh("xcrun", "simctl", "delete", u)
    print("=====INIX-041-RESULTS-BEGIN====="); print(json.dumps(out, indent=1)); print("=====INIX-041-RESULTS-END=====")
    if a.out: json.dump(out, open(a.out, "w"), indent=1)
    return 0 if all(c.get("met") for c in out["cases"]) else 1


if __name__ == "__main__": sys.exit(main())
