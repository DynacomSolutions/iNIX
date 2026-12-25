#!/usr/bin/env python3
"""10.INIX-466: find an audio path and a network path for the macOS VM simulators. Standard library, Python 3.9 compatible. Every step is bounded and recorded, none is fatal.

  python3 -I scripts/runner/vm_466.py [--stages host,jobs,audio,net,loopback] [--artefact ZIP --sha256 HEX]
  python3 -I scripts/runner/vm_466.py --self-test

host     coreaudiod and network state of the VM itself (afplay, route, DNS, logs)
jobs     launchd job labels of the visionOS runtime that touch audio or the network
audio    visionOS boots with `simctl boot --disabledJob=LABEL` per audio job and for all of them; the winning flags are printed as INIX_SIM_BOOT_ARGS
net      `netcheck.swift` (interfaces, DNS, TCP, reachability, NWPath, URLSession) built for each simulator SDK and run before and after kickstarting the guest network jobs
loopback BlackHole installed as the default audio device, one visionOS boot, then removed again
Prints one JSON object between VM-466 markers.
"""
import argparse, glob, json, os, plistlib, re, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vm_diag as D  # noqa: E402

AUDIO = re.compile(r"audio|phase|mediaserver|sound|avconf|coremedia", re.I)
NETJ = re.compile(r"configd|nehelper|nesession|networkd|symptom|mdns|dnsresponder|nsurlsessiond|cfnetwork|network", re.I)
SDK = {"visionos": ("xrsimulator", "arm64-apple-xros26.0-simulator", "Apple Vision", "visionOS"),
       "watchos": ("watchsimulator", "arm64-apple-watchos10.0-simulator", "Apple Watch", "watchOS"),
       "ios": ("iphonesimulator", "arm64-apple-ios17.0-simulator", "iPhone", "iOS")}


def labels(root, pat):
    """Job labels in the runtime's LaunchDaemons whose label matches `pat`."""
    out = set()
    for f in glob.glob(root + "/System/Library/LaunchDaemons/*.plist") + glob.glob(root + "/System/Library/xpc/launchd.plist"):
        try:
            d = plistlib.load(open(f, "rb"))
        except Exception:
            continue
        if isinstance(d, dict) and pat.search(str(d.get("Label", ""))):
            out.add(d["Label"])
    return sorted(out)


def host():
    h = {}
    for k, c in (("afplay", "time afplay -v 0.01 /System/Library/Sounds/Ping.aiff; echo exit $?"), ("audio_devices", "system_profiler SPAudioDataType"),
                 ("coreaudiod", "pgrep -l coreaudiod; launchctl print system/com.apple.audio.coreaudiod 2>&1 | head -n 30"),
                 ("coreaudiod_log", "log show --last 15m --style compact --predicate 'process == \"coreaudiod\"' | tail -n 30"),
                 ("route", "route -n get default; netstat -rn -f inet | head -n 12; scutil --dns | head -n 25; scutil --nwi | head -n 12"),
                 ("ifconfig", "ifconfig | grep -E '^[a-z]|inet ' | head -n 30"), ("pf_firewall", "sudo -n pfctl -s info 2>&1 | head -n 4; /usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate 2>&1"),
                 ("sw_vers", "sw_vers; xcodebuild -version")):
        h[k] = D.sh(c, timeout=60, n=2500)
    return h


def boot_dev(rt, prefix, args=(), name="inix-466"):
    types = [t for t in rt["supportedDeviceTypes"] if t["name"].startswith(prefix)]
    dt = next((t for t in types if t["name"] in ("Apple Vision Pro", "iPhone 16", "Apple Watch Series 10 (46mm)")), types[-1])
    c, u = D.run("xcrun", "simctl", "create", name, dt["identifier"], rt["identifier"])
    if c:
        return None, {"error": u}
    b = D.run("xcrun", "simctl", "boot", u, *args, timeout=120)
    s = D.run("xcrun", "simctl", "bootstatus", u, "-b", timeout=240)
    return u, {"boot": b, "bootstatus": s}


def drop(u):
    D.run("xcrun", "simctl", "shutdown", u, timeout=120)
    D.run("xcrun", "simctl", "delete", u, timeout=120)


def build_netcheck(plat, tmp):
    sdk, tgt, _, _ = SDK[plat]
    exe = os.path.join(tmp, "netcheck-" + plat)
    r = D.run("xcrun", "--sdk", sdk, "swiftc", "-target", tgt, "-O", os.path.join(HERE, "netcheck.swift"), "-o", exe, timeout=300)
    D.run("codesign", "-f", "-s", "-", exe)
    return exe, r


def net(rt_by):
    out, tmp = {}, tempfile.mkdtemp(prefix="inix-466-")
    for plat, (_, _, prefix, _) in SDK.items():
        rt = rt_by.get(plat)
        if not rt:
            continue
        exe, br = build_netcheck(plat, tmp)
        o = out[plat] = {"build": br}
        u, info = boot_dev(rt, prefix, D.BOOT, "inix-466-net-" + plat)
        o.update(info)
        if not u:
            continue
        try:
            run = lambda env=None: D.run("xcrun", "simctl", "spawn", u, exe, timeout=60, n=3000, env=dict(os.environ, **{"SIMCTL_CHILD_" + k: v for k, v in (env or {}).items()}))
            o["netcheck"] = run()
            o["jobs"] = D.sh("xcrun simctl spawn %s launchctl list | grep -i -E 'configd|network|nehelper|nesession|mdns|dns|symptom|nsurl' " % u, n=2500)
            o["print_system"] = D.sh("xcrun simctl spawn %s launchctl print system | grep -i -E 'configd|nehelper|nesession|networkd|mdns|symptoms' | head -n 20" % u, n=2500)
            labs = sorted(set(re.findall(r"[\w.]*(?:configd|nehelper|nesessionmanager|networkd|mDNSResponder|symptomsd)[\w.]*", o["jobs"])))
            o["kickstart"] = {l: D.run("xcrun", "simctl", "spawn", u, "launchctl", "kickstart", "-k", "system/" + l, timeout=30) for l in labs[:6]}
            time.sleep(5)
            o["netcheck_after_kickstart"] = run()
            o["log"] = D.sh("xcrun simctl spawn %s log show --last 3m --style compact --predicate 'process == \"configd_sim\" OR process == \"nehelper_sim\" OR process == \"networkd_sim\" OR process == \"symptomsd\" OR eventMessage CONTAINS[c] \"network is down\" OR eventMessage CONTAINS[c] \"reachab\"' | tail -n 40" % u, timeout=120, n=5000)
        finally:
            drop(u)
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    return out


def audio(rt, cands):
    types = [t for t in rt["supportedDeviceTypes"] if t["name"].startswith("Apple Vision")]
    dt = next((t for t in types if t["name"] == "Apple Vision Pro"), types[-1])
    sets = [[l] for l in cands[:6]] + ([cands] if len(cands) > 1 else [])
    res = []
    for s in sets:
        args = ["--disabledJob=" + l for l in s]
        r = D.vision_try("dj%d" % len(res), rt, dt, boot_args=args)
        r["jobs_disabled"] = s
        for k in ("system_log", "sim_log", "launchctl_shell"):
            r[k] = (r.get(k) or "")[-1200:]
        res.append(r)
        if r.get("works"):
            break
    return res


def loopback(rt):
    r = {"install": D.run("brew", "install", "--cask", "blackhole-2ch", timeout=400)}
    D.run("brew", "install", "switchaudio-osx", timeout=300)
    D.run("sudo", "-n", "killall", "coreaudiod")
    time.sleep(8)
    r["devices"] = D.sh("system_profiler SPAudioDataType | grep -E '^        [A-Za-z]|Default'")
    r["switch"] = D.sh("SwitchAudioSource -s 'BlackHole 2ch' -t output; SwitchAudioSource -s 'BlackHole 2ch' -t input; SwitchAudioSource -c")
    types = [t for t in rt["supportedDeviceTypes"] if t["name"].startswith("Apple Vision")]
    try:
        r["try"] = D.vision_try("loopback", rt, types[-1], boot_args=[])
    finally:
        D.sh("SwitchAudioSource -s 'Apple Virtual Sound Device' -t output; SwitchAudioSource -s 'Apple Virtual Sound Device' -t input")
        r["uninstall"] = D.run("brew", "uninstall", "--cask", "blackhole-2ch", timeout=200)
        D.run("sudo", "-n", "killall", "coreaudiod")
    return r


def main(a):
    import json as J
    rts = [r for r in J.loads(D.RT.sh("xcrun", "simctl", "list", "-j", "runtimes"))["runtimes"] if r.get("isAvailable")]
    rt_by = {k: [r for r in rts if r["name"].startswith(v[3])][-1] for k, v in SDK.items() if any(r["name"].startswith(v[3]) for r in rts)}
    st = set(a.stages.split(","))
    res = {"started": time.strftime("%F %T"), "session": D.sh("launchctl managername; id -un"), "boot_args_env": D.BOOT}
    D.run("xcrun", "simctl", "shutdown", "all", timeout=120)
    vr = rt_by.get("visionos")
    steps = [("host", lambda: host()), ("jobs", lambda: {"audio": labels(vr["bundlePath"] + "/Contents/Resources/RuntimeRoot", AUDIO), "network": labels(vr["bundlePath"] + "/Contents/Resources/RuntimeRoot", NETJ)}),
             ("net", lambda: net(rt_by))]
    for name, fn in steps:
        if name in st:
            try:
                res[name] = fn()
            except Exception as e:
                res[name] = {"error": repr(e)}
            print(name, "done", flush=True)
    for name, fn in (("audio", lambda: audio(vr, [l for l in res.get("jobs", {}).get("audio", []) if not re.search(r"backboardd|SurfBoard", l)])), ("loopback", lambda: loopback(vr))):
        if name in st and vr:
            try:
                res[name] = fn()
            except Exception as e:
                res[name] = {"error": repr(e)}
            print(name, "done", flush=True)
    win = next((t for t in res.get("audio", []) if isinstance(t, dict) and t.get("works")), None)
    res["INIX_SIM_BOOT_ARGS"] = " ".join(win["boot_args"]) if win else None
    D.run("xcrun", "simctl", "shutdown", "all", timeout=120)
    print("=====VM-466-BEGIN=====\n" + J.dumps(res, indent=1) + "\n=====VM-466-END=====")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        assert AUDIO.search("com.apple.audio.coreaudiod") and not AUDIO.search("com.apple.cfprefsd") and NETJ.search("com.apple.SystemConfiguration.configd")
        print("vm_466 self-test: ok")
        sys.exit(0)
    ap = argparse.ArgumentParser()
    ap.add_argument("--stages", default="host,jobs,audio,net")
    sys.exit(main(ap.parse_args()))
