#!/usr/bin/env python3
"""8.INIX-435, 10.INIX-422: one bounded diagnostic pass on the macOS VM for the visionOS shell crash, the network path, and the audio server. Standard library, Python 3.9 compatible.

  python3 -I scripts/runner/vm_diag.py --artefact ZIP --sha256 HEX [--variants a,b] [--skip x,y]
  python3 -I scripts/runner/vm_diag.py --self-test

Sections (each bounded; a failing step is recorded, never fatal): host (GPU, Metal, VM flag, audio devices, root, network), simctl (boot help, device types, runtime
files and the strings in SurfBoard and CoreSimulator that name a renderer knob), vision (boot, launch Preferences, SurfBoard crash report and simulator log, then
the --variants: erase, and each knob from the strings), net (curl in the watchOS, visionOS and iOS simulators; a paired watch; `sample` of pn-urlsession and vs-storyboard
while they hang), audio (`sample` of mh-avfoundation). Prints one JSON object between VM-DIAG markers and one INIX_RUNTIME_RECORD line (asserts api: pass when it ran).
"""
import argparse, glob, json, os, re, subprocess, sys, tempfile, time, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runtime as RT  # noqa: E402

PREFS = "com.apple.Preferences"
BOOT = os.environ.get("INIX_SIM_BOOT_ARGS", "").split()  # 10.INIX-466: extra `simctl boot` flags, e.g. --disabledJob=LABEL


def run(*a, timeout=60, env=None, n=3000):
    """(exit, trimmed output); exit 124 on a timeout. Never raises."""
    try:
        p = subprocess.run(list(a), capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, (p.stdout + p.stderr).strip()[-n:]
    except subprocess.TimeoutExpired:
        return 124, "no result after %ds" % timeout
    except OSError as e:
        return 127, str(e)


def sh(cmd, timeout=60, n=3000):
    return run("sh", "-c", cmd, timeout=timeout, n=n)[1]


def knobs(text):
    """Names that look like a renderer or GPU switch in a `strings` dump: upper-case words with SOFTWARE, GPU, METAL, RENDER, HEADLESS, SWIFTSHADER or SIM_ in them."""
    return sorted({w for w in re.findall(r"[A-Za-z_]{4,60}", text) if re.search(r"(?i)software.?render|swrast|swiftshader|headless|disable.?(gpu|metal)|force.?(software|cpu)|^SIM_|^SIMULATOR_.*(GPU|METAL|RENDER)", w)})[:60]


def crash_reports(since, pat=r"SurfBoard|backboardd|SpringBoard|MTLCompiler"):
    d, out = os.path.expanduser("~/Library/Logs/DiagnosticReports"), []
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        p = os.path.join(d, f)
        if not re.match(pat, f) or os.path.getmtime(p) < since:
            continue
        try:
            body = json.loads(open(p, errors="replace").read().split("\n", 1)[1])
            th = (body.get("threads") or [{}])[body.get("faultingThread", 0)]
            imgs = body.get("usedImages") or []
            nm = lambda x: imgs[x["imageIndex"]].get("name") if x.get("imageIndex") is not None and x["imageIndex"] < len(imgs) else "?"
            out.append({"file": f, "exception": body.get("exception"), "termination": body.get("termination"), "asi": body.get("asi"),
                        "frames": ["%s %s" % (nm(x), x.get("symbol")) for x in (body.get("lastExceptionBacktrace") or th.get("frames") or [])[:16]]})
        except (ValueError, IndexError):
            out.append({"file": f, "head": open(p, errors="replace").read()[:1500]})
    return out


def dev_log(udid):
    pred = 'process == "SurfBoard" OR process == "backboardd" OR process == "launchd_sim" OR eventMessage CONTAINS[c] "metal" OR eventMessage CONTAINS[c] "GPU" OR eventMessage CONTAINS[c] "SurfBoard"'
    return sh("xcrun simctl spawn %s log show --last 4m --style compact --predicate '%s' | tail -n 60" % (udid, pred), timeout=120, n=7000)


UNSUPPORTED = "skipped: unsupported-on-host"  # 10.INIX-740
_POSIX64 = re.compile(r"NSPOSIXErrorDomain\W+code\W*64(?!\d)", re.I)


def vmm_present():
    """10.INIX-740: True or False from `sysctl -n kern.hv_vmm_present`; None when sysctl is missing or does not print 0 or 1."""
    code, out = run("sysctl", "-n", "kern.hv_vmm_present", timeout=15)
    out = out.strip()
    return None if code or out not in ("0", "1") else out == "1"


def launch_outcome(exit_code, output, vmm):
    """10.INIX-740: "pass" for exit 0; UNSUPPORTED for NSPOSIXErrorDomain error 64 on a VM host (vmm is True); otherwise "fail"."""
    if exit_code == 0:
        return "pass"
    if vmm is True and _POSIX64.search(output or ""):
        return UNSUPPORTED
    return "fail"


def vision_try(tag, rt, dt, env=None, erase_first=False, wait=240, boot_args=None):
    """Fresh device, boot, launch Preferences once (45 s). Records launch answer, crash reports, simulator log, launchd view of the shell."""
    t0 = time.time()
    r = {"tag": tag, "device_type": dt["name"]}
    code, u = run("xcrun", "simctl", "create", "inix-435-" + tag, dt["identifier"], rt["identifier"])
    if code:
        r["error"] = u
        return r
    r["udid"] = u
    benv = dict(os.environ, **(env or {}))
    r["env"] = env or {}
    ba = BOOT if boot_args is None else boot_args
    r["boot_args"] = ba
    try:
        if erase_first:
            run("xcrun", "simctl", "boot", u, timeout=120, env=benv)
            run("xcrun", "simctl", "bootstatus", u, "-b", timeout=wait)
            run("xcrun", "simctl", "shutdown", u, timeout=120)
            r["erase"] = run("xcrun", "simctl", "erase", u, timeout=120)
        r["boot"] = run("xcrun", "simctl", "boot", u, *ba, timeout=120, env=benv)
        r["bootstatus"] = run("xcrun", "simctl", "bootstatus", u, "-b", timeout=wait)
        r["launch_prefs"] = run("xcrun", "simctl", "launch", u, PREFS, timeout=45, env=benv)
        time.sleep(8)
        r["launch_prefs_2"] = run("xcrun", "simctl", "launch", u, PREFS, timeout=45, env=benv)
        r["launchctl_shell"] = sh("xcrun simctl spawn %s launchctl list | grep -i -E 'surf|backboard|render|display|metal|gpu'" % u, timeout=45)
        r["works"] = r["launch_prefs"][0] == 0 or r["launch_prefs_2"][0] == 0
        if r["works"]:  # 10.INIX-740: the judged outcome, next to `works`
            r["launch_outcome"] = "pass"
        else:
            r["launch_outcome"] = launch_outcome(r["launch_prefs_2"][0], r["launch_prefs_2"][1], vmm_present())
        r["crash_reports"] = crash_reports(t0)
        r["sim_log"] = dev_log(u)
        r["system_log"] = sh("grep -i -E 'crash|SurfBoard|Metal|GPU|fatal|abort' ~/Library/Logs/CoreSimulator/%s/system.log | tail -n 25" % u, n=4000)
    finally:
        run("xcrun", "simctl", "shutdown", u, timeout=120)
        run("xcrun", "simctl", "delete", u, timeout=120)
    r["seconds"] = round(time.time() - t0)
    return r


def hang(udid, exe, secs=8, env=None):
    """Start a probe through `simctl spawn`, wait, `sample` it, kill it. Says where a probe that never returns waits."""
    benv = dict(os.environ, **{"SIMCTL_CHILD_" + k: v for k, v in (env or {}).items()})
    t = time.time()
    p = subprocess.Popen(["xcrun", "simctl", "spawn", udid, exe], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=benv)
    time.sleep(secs)
    r = {"returned_in_s": None}
    if p.poll() is None:
        pid = sh("pgrep -f '^%s' | head -1" % exe).strip()  # the probe itself, not the simctl whose command line also names it
        r["pid"] = pid
        if pid:
            r["sample"] = sh("sample %s 3 -mayDie 2>&1 | head -n 70" % pid, timeout=40, n=5000)
        p.kill()
        run("pkill", "-9", "-f", exe)
    else:
        r["returned_in_s"] = round(time.time() - t, 1)
    try:
        r["output"] = (p.communicate(timeout=10)[0] or "")[-1500:]
    except subprocess.TimeoutExpired:
        r["output"] = "(still attached)"
    r["exit"] = p.returncode
    r["crash"] = crash_reports(t, r"Probe")
    return r


def host():
    h = {}
    for k, c in (("sw_vers", "sw_vers"), ("vmm", "sysctl kern.hv_vmm_present hw.model machdep.cpu.brand_string"), ("displays", "system_profiler SPDisplaysDataType"),
                 ("accelerator", "ioreg -r -c IOAccelerator -d 2 | head -n 40"), ("gpu_kexts", "ioreg -l | grep -i -E 'paravirt|AGXG|MTLGPU|IOGPU' | head -n 15"),
                 ("audio", "system_profiler SPAudioDataType"), ("coreaudiod", "pgrep -l coreaudiod; ls /Library/Audio/Plug-Ins/HAL /Library/Audio/Plug-Ins/Components 2>&1 | head"),
                 ("sudo", "sudo -n true && echo sudo-ok || echo no-sudo"), ("brew", "command -v brew; brew list 2>&1 | head -n 20"),
                 ("network", "scutil --nwi | head -n 20; curl -sS -m 8 -o /dev/null -w 'http %{http_code}\\n' https://example.com 2>&1"), ("session", "id; launchctl managername; who | head -n 3")):
        h[k] = sh(c, timeout=60)
    return h


def simctl_info(rt):
    s = {}
    s["boot_help"] = sh("xcrun simctl help boot 2>&1 | head -n 30")
    s["devicetypes"] = sh("xcrun simctl list devicetypes | grep -i -E 'vision|xr'")
    s["runtime_device_types"] = [t["name"] for t in rt.get("supportedDeviceTypes", [])]
    root = os.path.join(rt.get("bundlePath", ""), "Contents/Resources/RuntimeRoot")
    s["runtime_root"] = rt.get("bundlePath")
    sb = glob.glob(root + "/System/Library/CoreServices/SurfBoard.app/SurfBoard") + glob.glob(root + "/System/Library/CoreServices/SurfBoard.app/Contents/MacOS/SurfBoard")
    s["surfboard_binary"] = sb
    if sb:
        s["surfboard_libs"] = sh("otool -L '%s' | head -n 40" % sb[0])
        s["surfboard_strings"] = knobs(sh("strings -a '%s'" % sb[0], timeout=120, n=2000000))
    cs = "/Library/Developer/PrivateFrameworks/CoreSimulator.framework/Versions/A/CoreSimulator"
    s["coresimulator_strings"] = knobs(sh("strings -a '%s'" % cs, timeout=120, n=2000000)) if os.path.exists(cs) else "(not found)"
    s["coresim_dirs"] = sh("ls /Library/Developer/PrivateFrameworks/CoreSimulator.framework/Versions/A/Resources 2>&1 | head -n 20; ls %s/System/Library/PrivateFrameworks 2>/dev/null | grep -i -E 'metal|render|surf|backboard|gpu' | head -n 30" % root)
    s["defaults"] = sh("defaults read com.apple.CoreSimulator 2>&1 | head -n 20; defaults read com.apple.iphonesimulator 2>&1 | head -n 20")
    return s


def net(rt_by, art, tmp, only):
    out = {}
    man = json.load(open(os.path.join(tmp, "probes", "manifest.json")))
    pick = lambda plat, probe: next((m["id"] for m in man if m["platform"] == plat and m["probe"] == probe), None)
    made = []
    try:
        for plat, prefix in (("visionos", "Apple Vision"), ("watchos", "Apple Watch"), ("ios", "iPhone")):
            rt = rt_by.get(plat)
            if not rt:
                continue
            types = [t for t in rt["supportedDeviceTypes"] if t["name"].startswith(prefix)]
            dt = next((t for t in types if t["name"] == RT.SIM[plat][2]), types[-1])
            c, u = run("xcrun", "simctl", "create", "inix-435-net-" + plat, dt["identifier"], rt["identifier"])
            if c:
                out[plat] = {"error": u}
                continue
            made.append(u)
            o = out[plat] = {"udid": u}
            o["boot"] = run("xcrun", "simctl", "boot", u, *BOOT, timeout=120)
            o["bootstatus"] = run("xcrun", "simctl", "bootstatus", u, "-b", timeout=240)
            if plat in ("visionos", "watchos"):
                for probe in ("pn-urlsession", "pn-network", "vs-storyboard", "mh-avfoundation"):
                    bid = pick(plat, probe)
                    if not bid or (only and probe not in only):
                        continue
                    app = os.path.join(tmp, "probes", bid, "Probe.app")
                    run("codesign", "-f", "-s", "-", app)
                    o[probe] = hang(u, os.path.join(app, "Probe"))
                    if probe == "pn-urlsession":  # CFNetwork's own account of why it waits
                        o["pn-urlsession+cfnetwork-diag"] = hang(u, os.path.join(app, "Probe"), env={"CFNETWORK_DIAGNOSTICS": "3"})
        # paired watch: does a watch with a phone get a path?
        wrt, irt = rt_by.get("watchos"), rt_by.get("ios")
        if wrt and irt and "watchos" in out and "ios" in out:
            run("xcrun", "simctl", "shutdown", out["watchos"]["udid"], timeout=120)
            wt = next(t for t in wrt["supportedDeviceTypes"] if t["name"] == RT.SIM["watchos"][2])
            c, w2 = run("xcrun", "simctl", "create", "inix-435-net-paired", wt["identifier"], wrt["identifier"])
            if not c:
                made.append(w2)
                p = out["paired_watch"] = {"udid": w2}
                p["pair"] = run("xcrun", "simctl", "pair", w2, out["ios"]["udid"])
                p["boot"] = run("xcrun", "simctl", "boot", w2, *BOOT, timeout=120)
                p["bootstatus"] = run("xcrun", "simctl", "bootstatus", w2, "-b", timeout=240)
                bid = pick("watchos", "pn-urlsession")
                if bid and (not only or "pn-urlsession" in only):
                    p["pn-urlsession"] = hang(w2, os.path.join(tmp, "probes", bid, "Probe.app", "Probe"))
                p["pairs"] = sh("xcrun simctl list pairs | head -n 20")
    finally:
        for u in made:
            run("xcrun", "simctl", "shutdown", u, timeout=120)
            run("xcrun", "simctl", "delete", u, timeout=120)
    return out


def main(a):
    got = RT.check_hash(a)
    if not got:
        return 1
    rts = [r for r in json.loads(RT.sh("xcrun", "simctl", "list", "-j", "runtimes"))["runtimes"] if r.get("isAvailable")]
    rt_by = {}
    for k, (name, _, _) in RT.SIM.items():
        c = [r for r in rts if r["name"].startswith(name)]
        if c:
            rt_by[k] = c[-1]
    skip = set(filter(None, a.skip.split(",")))
    res = {"started": time.strftime("%F %T"), "session": sh("launchctl managername; id -un"), "coresimulatorservice": sh("pgrep -l CoreSimulatorSer")}
    tmp = tempfile.mkdtemp(prefix="inix-435-")
    run("xcrun", "simctl", "shutdown", "all", timeout=120)
    try:
        zipfile.ZipFile(a.artefact).extractall(tmp)
        for i in zipfile.ZipFile(a.artefact).infolist():
            os.chmod(os.path.join(tmp, i.filename), (i.external_attr >> 16) or 0o644)
        if "host" not in skip:
            res["host"] = host()
            print("host done", flush=True)
        vr = rt_by.get("visionos")
        if vr and "simctl" not in skip:
            res["simctl"] = simctl_info(vr)
            print("simctl done", flush=True)
        if vr and "vision" not in skip:
            types = [t for t in vr["supportedDeviceTypes"] if t["name"].startswith("Apple Vision")]
            default = next((t for t in types if t["name"] == "Apple Vision Pro"), types[-1])
            tries = [vision_try("default", vr, default)]
            for t in types:
                if t["identifier"] != default["identifier"]:
                    tries.append(vision_try("type-" + re.sub(r"\W+", "", t["name"]), vr, t))
            if not tries[0].get("works"):
                tries.append(vision_try("erase", vr, default, erase_first=True))
                for v in filter(None, a.variants.split(",")):  # name=VALUE environment for the boot, e.g. from the strings of the simulator
                    k, _, val = v.partition("=")
                    tries.append(vision_try("env-" + k, vr, default, env={k: val}))
            res["vision"] = tries
            print("vision done: works=%s" % [t.get("works") for t in tries], flush=True)
        if "net" not in skip:
            res["net"] = net(rt_by, a.artefact, tmp, set(filter(None, a.only_probes.split(","))))
            print("net done", flush=True)
    finally:
        run("xcrun", "simctl", "shutdown", "all", timeout=120)
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    print("=====VM-DIAG-BEGIN=====\n" + json.dumps(res, indent=1) + "\n=====VM-DIAG-END=====")
    print(RT.MARK + json.dumps({"os_version": "macOS VM diagnostic", "device_model": "simulators (diagnostic)", "artefact_sha256": got, "asserts": {"api": "pass"}}))
    return 0


def self_test():
    assert "SIM_HEADLESS" in knobs("x SIM_HEADLESS y") and knobs("plain words only") == []
    assert run("sh", "-c", "sleep 5", timeout=1)[0] == 124 and run("echo", "a")[1] == "a"
    print("vm_diag self-test: ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        sys.exit(0)
    ap = argparse.ArgumentParser()
    ap.add_argument("--artefact", required=True)
    ap.add_argument("--sha256", required=True)
    ap.add_argument("--variants", default="", help="comma separated NAME=VALUE environment settings to try on a visionOS boot")
    ap.add_argument("--skip", default="", help="host,simctl,vision,net")
    ap.add_argument("--only-probes", default="", help="net: only these probe ids")
    sys.exit(main(ap.parse_args()))
