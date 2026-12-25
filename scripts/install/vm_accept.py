#!/usr/bin/env python3
"""Apple's verdict on the install artefacts, run on the macOS runner only (8.INIX-263, 8.INIX-264, workflow codesign-verify-inix-263.yml, removed in 10.INIX-699). Simulators, not devices.

  vm_accept.py --sim IPA... --device IPA... [--out FILE]
--sim: simulator builds (8.INIX-041). Each one: codesign --verify --deep --strict, the signed entitlements (a simulator binary must carry none: 8.INIX-424), simctl install, launch, uninstall,
  on an iPhone and an iPad simulator (iOS apps) or an Apple TV simulator (tvOS apps).
--device: accept_build.py output, named PLATFORM-VARIANT--ALTOOLTYPE.ipa. Each one: codesign verify and details, the embedded profile (security cms -D, names only), what a simulator says on
  install, and, for the real-* variants and when ASC_KEY_ID, ASC_ISSUER_ID and ASC_KEY_P8_BASE64 are set, altool --validate-app (validation only: nothing is uploaded, submitted or released).
Prints one JSON document between INIX-263-RESULTS markers. Exit 0 when every simulator build installed and launched.
"""
import argparse, base64, json, os, plistlib, re, shutil, subprocess, sys, tempfile, time

KIND = {"iphoneos": "ios", "iphonesimulator": "ios", "appletvos": "tvos", "appletvsimulator": "tvos"}
WANT = {"ios": [("iPhone", "iPhone 17"), ("iPad", "iPad Pro 13-inch (M5)")], "tvos": [("Apple TV", "Apple TV 4K (3rd generation)")]}


def sh(*a, inp=None, t=240):
    """Every call is bounded: a hung simctl must not eat the job (the first run printed nothing before its timeout). Progress goes to the log as it happens."""
    print("+", " ".join(a[:6]), flush=True)
    try: return subprocess.run(a, capture_output=True, text=True, input=inp, timeout=t)
    except subprocess.TimeoutExpired as e: return subprocess.CompletedProcess(a, 124, (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or ""), f"timed out after {t}s")


def tail(p, n=400): return (p.stderr + p.stdout).strip()[-n:]


def clean(s): return re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", "<uuid>", s)


def pick(kind, prefix, preferred):
    rts = [r for r in json.loads(sh("xcrun", "simctl", "list", "-j", "runtimes").stdout)["runtimes"] if r.get("isAvailable") and r["identifier"].split(".")[-1].startswith({"ios": "iOS", "tvos": "tvOS"}[kind])]
    if not rts: return None, None
    rt = rts[-1]; types = [t for t in rt.get("supportedDeviceTypes", []) if t["name"].startswith(prefix)]
    return rt, (next((t for t in types if t["name"] == preferred), types[-1]) if types else None)


def app_of(ipa, d):
    sh("ditto", "-x", "-k", ipa, d); return os.path.join(d, "Payload", [x for x in os.listdir(os.path.join(d, "Payload")) if x.endswith(".app")][0])


def signature(app):
    v = sh("codesign", "--verify", "--deep", "--strict", "--verbose=4", app); r = {"verify": {"exit": v.returncode, "output": clean(tail(v, 500))}}
    r["details"] = [l for l in (sh("codesign", "-d", "-vvv", app).stderr).splitlines() if re.match(r"(Identifier|Format|Authority|TeamIdentifier|Timestamp|Signature)", l)]
    e = sh("codesign", "-d", "--entitlements", "-", "--xml", app); r["entitlement_keys"] = sorted(plistlib.loads(e.stdout.encode()).keys()) if e.stdout.strip().startswith("<") else []
    pf = os.path.join(app, "embedded.mobileprovision")
    if os.path.exists(pf):
        c = sh("security", "cms", "-D", "-i", pf); r["profile"] = {"cms_exit": c.returncode}
        if c.returncode: r["profile"]["error"] = clean(c.stderr.strip()[-200:])
        else:
            d = plistlib.loads(c.stdout.encode()); r["profile"].update(name=d.get("Name"), platform=d.get("Platform"), devices=len(d.get("ProvisionedDevices", [])), all_devices=d.get("ProvisionsAllDevices", False),
                                                                      get_task_allow=d.get("Entitlements", {}).get("get-task-allow"), app_id=d.get("Entitlements", {}).get("application-identifier"), expires=str(d.get("ExpirationDate")))
    return r


def on_sim(app, udid, launch=True):
    bid = plistlib.load(open(app + "/Info.plist", "rb"))["CFBundleIdentifier"]; i = sh("xcrun", "simctl", "install", udid, app); r = {"bundle_id": bid, "install": {"exit": i.returncode, "output": clean(tail(i))}}
    if i.returncode: return r
    l = sh("xcrun", "simctl", "launch", udid, bid); out = (l.stdout + l.stderr).strip(); pid = out.split(":")[-1].strip()
    r["launch"] = {"exit": l.returncode, "pid": int(pid) if l.returncode == 0 and pid.isdigit() else 0, "output": clean(out[-300:])}
    if r["launch"]["pid"]: time.sleep(3); r["alive_after_3s"] = bid in sh("xcrun", "simctl", "spawn", udid, "launchctl", "list").stdout   # informational: a stub app may exit at once
    sh("xcrun", "simctl", "terminate", udid, bid); sh("xcrun", "simctl", "uninstall", udid, bid); r["removed"] = sh("xcrun", "simctl", "get_app_container", udid, bid, "app").returncode != 0
    return r


def altool(ipa, typ, key):
    kid, iss = key; o = sh("xcrun", "altool", "--validate-app", "-f", ipa, "-t", typ, "--apiKey", kid, "--apiIssuer", iss, "--output-format", "json"); t = clean(o.stdout + o.stderr)
    return {"type": typ, "exit": o.returncode, "valid": "VERIFY SUCCEEDED" in t, "output": t.strip()[-1500:]}   # altool exits 0 on some refusals: the text decides


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--sim", nargs="*", default=[]); ap.add_argument("--device", nargs="*", default=[]); ap.add_argument("--out"); a = ap.parse_args()
    out = {"host": sh("sw_vers", "-productVersion").stdout.strip(), "xcode": sh("xcodebuild", "-version").stdout.replace("\n", " ").strip(), "simulator_not_device": True, "devices": {}, "simulator_builds": [], "device_signed": []}
    for l in json.loads(sh("xcrun", "simctl", "list", "-j", "devices").stdout)["devices"].values():
        for d in l:
            if d["name"].startswith("inix-263-"): sh("xcrun", "simctl", "delete", d["udid"])   # left by a cancelled run
    kid, iss, p8 = os.environ.get("ASC_KEY_ID"), os.environ.get("ASC_ISSUER_ID"), os.environ.get("ASC_KEY_P8_BASE64"); keyfile = None; root = tempfile.mkdtemp(prefix="inix263-"); recs = []
    try:
        if kid and iss and p8:
            os.makedirs(os.path.expanduser("~/private_keys"), exist_ok=True); keyfile = os.path.expanduser(f"~/private_keys/AuthKey_{kid}.p8")
            fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600); os.write(fd, base64.b64decode(p8)); os.close(fd)
        for ipa in a.sim + a.device:   # signature checks and altool first, simulators after (one booted at a time: three at once hung the first run)
            dev = ipa in a.device; name = os.path.basename(ipa); d = os.path.join(root, str(len(recs))); os.makedirs(d); app = app_of(ipa, d); info = plistlib.load(open(app + "/Info.plist", "rb"))
            r = {"ipa": name, "platform": info["CFBundleSupportedPlatforms"][0], "bundle_id": info["CFBundleIdentifier"], "min_os": info.get("MinimumOSVersion"), "device_family": info.get("UIDeviceFamily"), "simulators": {}}
            r.update(signature(app)); typ = name.split("--")[-1].rsplit(".", 1)[0]
            if dev and "-real-" in name and keyfile: r["altool"] = altool(ipa, typ, (kid, iss))
            recs.append((r, app, KIND[info["CFBundleSupportedPlatforms"][0].lower()], dev)); (out["device_signed"] if dev else out["simulator_builds"]).append(r)
        for kind, specs in WANT.items():
            for prefix, pref in specs:
                rt, dt = pick(kind, prefix, pref)
                if not (rt and dt): out["devices"][prefix] = "no runtime or device type"; continue
                u = sh("xcrun", "simctl", "create", "inix-263-" + prefix.replace(" ", ""), dt["identifier"], rt["identifier"]).stdout.strip(); out["devices"][prefix] = f"{rt['name']} {rt['version']}, {dt['name']}"
                try:
                    sh("xcrun", "simctl", "boot", u); sh("xcrun", "simctl", "bootstatus", u, "-b", t=300)
                    for r, app, k, dev in recs:
                        if k == kind and (kind == "tvos" or prefix == "iPhone" or 2 in (r["device_family"] or [1])): r["simulators"][prefix] = on_sim(app, u)
                finally: sh("xcrun", "simctl", "shutdown", u); sh("xcrun", "simctl", "delete", u)
    finally:
        shutil.rmtree(root, ignore_errors=True)
        if keyfile and os.path.exists(keyfile): os.remove(keyfile)
    print("=====INIX-263-RESULTS-BEGIN====="); print(json.dumps(out, indent=1)); print("=====INIX-263-RESULTS-END=====")
    if a.out: json.dump(out, open(a.out, "w"), indent=1)
    ok = all(s.get("launch", {}).get("pid") for r in out["simulator_builds"] for s in r["simulators"].values()) and all(r["verify"]["exit"] == 0 for r in out["simulator_builds"]) and bool(out["simulator_builds"])
    return 0 if ok else 1


if __name__ == "__main__": sys.exit(main())
