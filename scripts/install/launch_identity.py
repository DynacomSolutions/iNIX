#!/usr/bin/env python3
"""Launch the identity-signed scaffold apps on a macOS host: the iOS, tvOS and watchOS simulators, and the macOS app directly (11.INIX-573, workflow codesign-verify-inix-573.yml).
Run only on a macOS host. Standard library, Python 3.9 compatible.

  launch_identity.py DIR [--out FILE]      DIR holds launch-cases.json (written by scripts/signing/pack_identity.py) and the archives it names
  launch_identity.py --self-test

Case: {"scaffold", "platform": ios|tvos|watch|mac|vision, "file": archive, "expect": launch|refuse, "note"}. Per case the table row records, word for word and without judging:
Apple's `codesign --verify --deep --strict`, `simctl install`, `simctl launch`, whether the process is alive 3 s later (and the reason when not: the exit of a direct spawn, the launchd and
installd/amfid log lines), then terminate and uninstall. A `refuse` case must be refused by `simctl install` (a device build on a simulator). macOS apps are run directly (the main
executable, 5 s, then terminated): the exit status or signal, stderr and the AMFI lines of the log say why a launch fails. visionOS is recorded as refused without a launch (no usable simulator,
10.INIX-396). 11.INIX-602: a `run` case (the persist_net and media_hw_probes probes, which call their API and return) must run to completion: a launch FrontBoard accepts, `simctl spawn` exit 0 and no crash report on a simulator, exit 0 within 60 s and no crash report on macOS. A launch case whose MinimumOSVersion is above the simulator runtime must be refused by installd. A stock app of each simulator is launched first as a control, so a failure that the control shares is the simulator's. Simulators, not devices. Nothing is submitted, uploaded or released.
Results are printed between INIX-573-JSON markers; the table (scaffold, platform, result, reason) is printed between INIX-573-TABLE markers.
"""
import stat, argparse, glob, json, os, plistlib, shutil, signal, subprocess, sys, tempfile, time, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sim_watchvision as V
import sim_pair as P


def unpack(archive, d):
    with zipfile.ZipFile(archive) as z:  # extractall drops the Unix modes: the executable would not run (Permission denied in the first 11.INIX-573 run)
        for i in z.infolist():
            dest = os.path.realpath(os.path.join(d, i.filename))
            if not dest.startswith(os.path.realpath(d) + os.sep): raise SystemExit("unsafe path in archive: " + i.filename)
            mode = i.external_attr >> 16
            if stat.S_ISLNK(mode):
                os.makedirs(os.path.dirname(dest), exist_ok=True); os.symlink(z.read(i).decode(), dest)
            elif i.is_dir(): os.makedirs(dest, exist_ok=True)
            else:
                z.extract(i, d)
                if mode & 0o111: os.chmod(dest, mode & 0o7777)
    pat = d + "/Payload/*.app" if archive.endswith(".ipa") else d + "/*.app"
    return glob.glob(pat)[0]


MISSING_ENT = "signed without keychain-access-groups"  # errSecMissingEntitlement as the keychain probe prints it: the process ran, the capability did not


def vtuple(v):
    try: return tuple(int(x) for x in str(v).split("."))
    except ValueError: return (0,)


def crash_reports(names, since):
    """Crash reports (host ~/Library/Logs/DiagnosticReports, where simulator crashes land too) for an executable name, written after `since`."""
    d = os.path.expanduser("~/Library/Logs/DiagnosticReports")
    return sorted(os.path.basename(f) for n in names for f in glob.glob(f"{d}/{n}[-_.]*") + glob.glob(f"{d}/Retired/{n}[-_.]*") if os.path.getmtime(f) >= since - 1)


def run_case(c, udid, kind):
    """11.INIX-602: a probe app runs its API calls and returns. Install, launch with --console-pty (simctl returns when the app exits), then run the
    executable once more with `simctl spawn` for its exit status. Met when the launch was accepted, the spawn exited 0 and no crash report was written."""
    name = c["scaffold"] + ":" + kind; d = tempfile.mkdtemp(prefix="inix602-")
    r = {"case": name, "scaffold": c["scaffold"], "kind": kind, "expect": "run", "ipa": os.path.basename(c["file"]), "steps": {}, **({"variant": c["variant"]} if c.get("variant") else {})}
    try:
        app = unpack(c["file"], d); info = plistlib.load(open(app + "/Info.plist", "rb")); bid = info["CFBundleIdentifier"]; exe_name = info["CFBundleExecutable"]; r["bundle_id"] = bid
        v = P.sh("codesign", "--verify", "--deep", "--strict", "--verbose=2", app); r["steps"]["codesign_verify_app"] = {"exit": v.returncode, "output": (v.stderr + v.stdout).strip()[-200:]}
        s = P.sh("codesign", "-dvv", "--entitlements", "-", os.path.join(app, exe_name), quiet=True); r["codesign_display"] = (s.stderr + s.stdout).strip()[-600:]
        i = P.sh("xcrun", "simctl", "install", udid, app, timeout=180); r["steps"]["install"] = {"exit": i.returncode, "output": (i.stderr + i.stdout).strip()[-300:]}
        if i.returncode: r["logs"] = V.logs(udid, bid); return r
        t0 = time.time()
        l = P.sh("xcrun", "simctl", "launch", "--console-pty", "--terminate-running-process", udid, bid, timeout=120)
        r["steps"]["launch"] = {"exit": l.returncode, "output": (l.stdout + l.stderr).strip()[-400:], "seconds": round(time.time() - t0, 1)}
        time.sleep(2); r["steps"]["launch"]["still_running"] = bid in P.sh("xcrun", "simctl", "spawn", udid, "launchctl", "list", timeout=60, quiet=True).stdout
        cont = P.sh("xcrun", "simctl", "get_app_container", udid, bid, "app").stdout.strip()
        e = P.sh("xcrun", "simctl", "spawn", udid, os.path.join(cont, exe_name), timeout=120)
        r["steps"]["spawn"] = {"exit": e.returncode, "output": (e.stdout + e.stderr).strip()[-400:]}
        time.sleep(3); r["steps"]["crash_reports"] = crash_reports([exe_name], t0)
        r["logs"] = V.logs(udid, bid)
        P.sh("xcrun", "simctl", "terminate", udid, bid, timeout=60, quiet=True); u = P.sh("xcrun", "simctl", "uninstall", udid, bid, timeout=60)
        r["steps"]["uninstall"] = {"exit": u.returncode}
    except Exception as e: r["error"] = str(e)[:300]
    finally: shutil.rmtree(d, ignore_errors=True)
    return r


def sim_case(c, udid, kind, rt_version=None):
    """One simulator case: V.one() for an app that must stay running, run_case() for a probe, install only for a case that must be refused. 11.INIX-602: an
    app whose MinimumOSVersion is above the simulator runtime must be refused by installd (Apple's own behaviour), so that is what such a case expects."""
    name = c["scaffold"] + ":" + kind
    minos = None
    try:
        with zipfile.ZipFile(c["file"]) as z:
            n = next(x for x in z.namelist() if x.count("/") == 2 and x.startswith("Payload/") and x.endswith(".app/Info.plist"))
            minos = plistlib.loads(z.read(n)).get("MinimumOSVersion")
    except (StopIteration, KeyError, OSError, zipfile.BadZipFile): pass
    expect, why = c.get("expect"), None
    if expect != "refuse" and minos and rt_version and vtuple(minos) > vtuple(rt_version):
        expect, why = "refuse", f"MinimumOSVersion {minos} is above the {rt_version} simulator runtime"
    if expect == "run": return run_case(c, udid, kind)
    if expect != "refuse":
        r = V.one(name + ":" + c["file"], udid, kind); r["scaffold"] = c["scaffold"]; return r
    d = tempfile.mkdtemp(prefix="inix573-"); r = {"case": name, "scaffold": c["scaffold"], "kind": kind, "ipa": os.path.basename(c["file"]), "expect": "refuse", "steps": {}, **({"refuse_reason": why} if why else {})}
    try:
        app = unpack(c["file"], d); i = P.sh("xcrun", "simctl", "install", udid, app, timeout=180)
        r["steps"]["install"] = {"exit": i.returncode, "output": (i.stderr + i.stdout).strip()[-300:]}
        if i.returncode == 0: P.sh("xcrun", "simctl", "uninstall", udid, plistlib.load(open(app + "/Info.plist", "rb"))["CFBundleIdentifier"])
    except Exception as e: r["error"] = str(e)[:300]
    finally: shutil.rmtree(d, ignore_errors=True)
    return r


def mac_case(c):
    d = tempfile.mkdtemp(prefix="inix573-"); r = {"case": c["scaffold"] + ":mac", "scaffold": c["scaffold"], "kind": "mac", "file": os.path.basename(c["file"]), "steps": {}, **({"variant": c["variant"]} if c.get("variant") else {})}
    try:
        app = unpack(c["file"], d); info = plistlib.load(open(app + "/Contents/Info.plist", "rb")); exe = os.path.join(app, "Contents", "MacOS", info["CFBundleExecutable"]); r["bundle_id"] = info["CFBundleIdentifier"]
        for lbl, b in [("app", app)] + [("nested:" + os.path.relpath(x, app), x) for x in sorted(glob.glob(app + "/Contents/PlugIns/*") + glob.glob(app + "/Contents/XPCServices/*") + glob.glob(app + "/Contents/Library/LoginItems/*"))]:
            v = P.sh("codesign", "--verify", "--deep", "--strict", "--verbose=2", b, quiet=True); r["steps"]["codesign_verify_" + lbl] = {"exit": v.returncode, "output": (v.stderr + v.stdout).strip()[-200:]}
        out_f = tempfile.TemporaryFile()
        t0 = time.time(); p = subprocess.Popen([exe], stdin=subprocess.DEVNULL, stdout=out_f, stderr=subprocess.PIPE, start_new_session=True)
        if c.get("expect") == "run":   # 11.INIX-602: a probe returns by itself; give it up to 60 s, then judge its exit status and crash reports
            try: p.wait(timeout=60)
            except subprocess.TimeoutExpired: pass
        else: time.sleep(5)
        rc = p.poll(); alive = rc is None
        if c.get("expect") == "run":
            r["expect"] = "run"
            if alive: p.kill(); p.wait()
            secs = round(time.time() - t0, 1); out_f.seek(0); time.sleep(3)
            r["steps"]["run"] = {"exit": rc, "seconds": secs, "timed_out": alive, "signal": (signal.Signals(-rc).name if rc is not None and rc < 0 else None),
                                 "stdout": out_f.read().decode("utf-8", "replace")[-300:], "stderr": ("" if alive else p.stderr.read().decode("utf-8", "replace")[-300:]),
                                 "crash_reports": crash_reports([os.path.basename(exe)], t0)}
            if rc != 0:
                lg = P.sh("log", "show", "--last", "2m", "--style", "compact", "--predicate", 'process == "amfid" OR process == "taskgated-helper" OR (process == "kernel" AND eventMessage CONTAINS "AMFI")', timeout=90, quiet=True).stdout
                r["logs"] = [l[:260] for l in lg.splitlines() if info["CFBundleIdentifier"] in l or os.path.basename(exe) in l][-8:]
            return r
        if alive:
            p.terminate()
            try: p.wait(timeout=30)
            except subprocess.TimeoutExpired: p.kill(); p.wait()
            err = ""
        else: err = p.stderr.read().decode("utf-8", "replace")[-400:]
        why = {"exit": rc, "signal": (signal.Signals(-rc).name if rc is not None and rc < 0 else None), "stderr": err}
        r["steps"]["launch"] = {"exit": 0 if alive else (rc if rc else 1), "alive_after_5s": alive, **({} if alive else why)}
        if not alive:
            lg = P.sh("log", "show", "--last", "2m", "--style", "compact", "--predicate", 'process == "amfid" OR process == "taskgated-helper" OR (process == "kernel" AND eventMessage CONTAINS "AMFI")', timeout=90, quiet=True).stdout
            r["logs"] = [l[:260] for l in lg.splitlines() if info["CFBundleIdentifier"] in l or os.path.basename(exe) in l or "AMFI" in l][-8:]
    except Exception as e: r["error"] = str(e)[:300]
    finally: shutil.rmtree(d, ignore_errors=True)
    return r


def result(r):
    """(result, reason) of one record for the table."""
    if r.get("error"): return "not launched", r["error"][:120]
    s = r.get("steps", {})
    if r.get("expect") == "refuse":
        if s.get("install", {}).get("exit"): return "refused as expected", r.get("refuse_reason") or s["install"].get("output", "")[-100:]
        return "installed", (r.get("refuse_reason", "") + ", but installd accepted it") if r.get("refuse_reason") else "a device build was accepted by the simulator"
    if r.get("expect") == "run" and r.get("kind") == "mac":
        x = s.get("run", {})
        if MISSING_ENT in x.get("stdout", ""): return "failed", "ran, but the probe reports: " + MISSING_ENT
        if x.get("exit") == 0 and not x.get("crash_reports"): return "ran to completion", f"exit 0 after {x.get('seconds')} s, no crash report"
        return "failed", ("did not return in 60 s" if x.get("timed_out") else f"exit {x.get('exit')}" + (f" ({x['signal']})" if x.get("signal") else "")) + (f", crash report {x['crash_reports'][0]}" if x.get("crash_reports") else "")
    if r.get("expect") == "run":
        if s.get("install", {}).get("exit"): return "not launched", "install: " + s["install"].get("output", "")[-110:].replace("\n", " ")
        l, sp, cr = s.get("launch", {}), s.get("spawn", {}), s.get("crash_reports", [])
        if MISSING_ENT in sp.get("output", ""): return "failed", "ran, but the probe reports: " + MISSING_ENT
        if l.get("exit") == 0 and sp.get("exit") == 0 and not cr and not l.get("still_running"): return "ran to completion", "launch accepted, spawn exit 0, no crash report"
        return "failed", "; ".join(x for x in (f"launch exit {l.get('exit')}: {l.get('output', '')[-80:]}" if l.get("exit") else "", f"spawn exit {sp.get('exit')}: {sp.get('output', '')[-80:]}" if sp.get("exit") else "",
                                                  "still running after it should have returned" if l.get("still_running") else "", f"crash report {cr[0]}" if cr else "") if x).replace("\n", " ")
    if r.get("kind") == "mac":
        l = s.get("launch", {})
        if l.get("alive_after_5s"): return "launched", "running after 5 s, terminated"
        return "not launched", (f"exited {l.get('exit')}" + (f" ({l['signal']})" if l.get("signal") else "") + (": " + l.get("stderr", "").strip().replace("\n", " ")[:100] if l.get("stderr") else "")).strip()
    if V.met(r): return "launched", "installed, launched, alive after 3 s"
    if s.get("install", {}).get("exit"): return "not launched", "install: " + s["install"].get("output", "")[-110:].replace("\n", " ")
    l = s.get("launch", {})
    return "not launched", ("launch exit %s: %s" % (l.get("exit"), l.get("output", "")[-100:].replace("\n", " "))) if l.get("exit") else "launched but not alive after 3 s"


def self_test():
    ok = {"steps": {"install": {"exit": 0}, "launch": {"exit": 0, "alive_after_3s": True}}}
    assert result(ok)[0] == "launched"
    assert result({"steps": {"install": {"exit": 1, "output": "bad"}}})[0] == "not launched"
    assert result({"expect": "refuse", "steps": {"install": {"exit": 1, "output": "refused"}}})[0] == "refused as expected"
    assert result({"expect": "refuse", "steps": {"install": {"exit": 0}}})[0] == "installed"
    assert result({"kind": "mac", "steps": {"launch": {"exit": -9, "alive_after_5s": False, "signal": "SIGKILL", "stderr": ""}}})[1].startswith("exited -9 (SIGKILL)")
    assert result({"kind": "mac", "steps": {"launch": {"exit": 0, "alive_after_5s": True}}})[0] == "launched"
    assert result({"error": "x"})[0] == "not launched"
    # 11.INIX-602: probes run to completion; a too-new MinimumOSVersion is an expected refusal
    assert result({"kind": "mac", "expect": "run", "steps": {"run": {"exit": 0, "seconds": 0.2, "crash_reports": []}}})[0] == "ran to completion"
    assert result({"kind": "mac", "expect": "run", "steps": {"run": {"exit": 0, "crash_reports": ["P-2026.ips"]}}})[0] == "failed", "a crash report fails a probe"
    assert result({"kind": "mac", "expect": "run", "steps": {"run": {"exit": -9, "signal": "SIGKILL", "crash_reports": []}}})[1].startswith("exit -9 (SIGKILL)")
    assert result({"kind": "mac", "expect": "run", "steps": {"run": {"exit": None, "timed_out": True}}})[1] == "did not return in 60 s"
    run_ok = {"kind": "ios", "expect": "run", "steps": {"install": {"exit": 0}, "launch": {"exit": 0, "still_running": False}, "spawn": {"exit": 0}, "crash_reports": []}}
    assert result(run_ok)[0] == "ran to completion"
    assert result({**run_ok, "steps": {**run_ok["steps"], "spawn": {"exit": 163, "output": "Security policy issue"}}})[0] == "failed"
    assert result({**run_ok, "steps": {**run_ok["steps"], "crash_reports": ["Probe-x.ips"]}})[0] == "failed"
    assert result({**run_ok, "steps": {**run_ok["steps"], "spawn": {"exit": 0, "output": MISSING_ENT}}})[0] == "failed", "exit 0 with a missing entitlement is not a pass"
    assert result({"expect": "refuse", "refuse_reason": "MinimumOSVersion 27.0 is above the 26.0 simulator runtime", "steps": {"install": {"exit": 16}}}) == ("refused as expected", "MinimumOSVersion 27.0 is above the 26.0 simulator runtime")
    assert vtuple("27.0") > vtuple("26.0") and vtuple("26.0") == vtuple("26.0") and not vtuple("17.0") > vtuple("26.0")
    # the manifest pack_identity.py writes (including the visionOS case without a file) is read back
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        json.dump({"cases": [{"scaffold": "a", "platform": "ios", "expect": "launch", "file": "x.ipa"}, {"scaffold": "v", "platform": "vision", "expect": "refuse", "note": "n"}], "missing": []}, open(t + "/launch-cases.json", "w"))
        cs = read_cases(t); assert cs[0]["file"] == t + "/x.ipa" and "file" not in cs[1], cs
        json.dump({"cases": [{"scaffold": "a", "platform": "ios", "expect": "launch"}]}, open(t + "/launch-cases.json", "w"))
        try: read_cases(t); raise AssertionError("no file accepted")
        except SystemExit: pass
    with tempfile.TemporaryDirectory() as t:  # unpack keeps the executable bit and symlinks
        zi = zipfile.ZipInfo("A.app/Contents/MacOS/A"); zi.external_attr = 0o100755 << 16
        zl = zipfile.ZipInfo("A.app/Contents/Current"); zl.external_attr = 0o120755 << 16
        with zipfile.ZipFile(t + "/a.zip", "w") as z: z.writestr(zi, b"x"); z.writestr(zl, "MacOS")
        a = unpack(t + "/a.zip", t + "/o") if os.makedirs(t + "/o") is None else None
        assert os.access(a + "/Contents/MacOS/A", os.X_OK) and os.readlink(a + "/Contents/Current") == "MacOS"
    print("launch_identity self-test ok")


def read_cases(d):
    """launch-cases.json as pack_identity.py writes it; a case without "file" (visionOS: refused, nothing to install) stays without one."""
    cases = json.load(open(os.path.join(d, "launch-cases.json")))["cases"]
    for c in cases:
        if c.get("file"): c["file"] = os.path.join(d, c["file"])
        elif c["platform"] != "vision": raise SystemExit(f"launch-cases.json: case {c['scaffold']}:{c['platform']} has no file")
    return cases


def main():
    if sys.argv[1:] == ["--self-test"]: return self_test()
    ap = argparse.ArgumentParser(); ap.add_argument("dir"); ap.add_argument("--out"); a = ap.parse_args()
    cases = read_cases(a.dir)
    out = {"host": P.sh("sw_vers", "-productVersion", quiet=True).stdout.strip(), "xcode": P.sh("xcodebuild", "-version", quiet=True).stdout.replace("\n", " ").strip(), "kinds": {}, "cases": []}
    for dv in [d for rt in json.loads(P.sh("xcrun", "simctl", "list", "-j", "devices", quiet=True).stdout)["devices"].values() for d in rt if d["name"].startswith("inix-267-")]:
        P.sh("xcrun", "simctl", "shutdown", dv["udid"], quiet=True); P.sh("xcrun", "simctl", "delete", dv["udid"])
    for kind in ("ios", "tvos", "watch"):
        cs = [c for c in cases if c["platform"] == kind]
        if not cs: continue
        rt_prefix, dev_prefix = V.KIND[kind]; rt = V.runtime(rt_prefix); res = {"runtime": rt and rt["name"]}; out["kinds"][kind] = res
        if not rt:
            res["error"] = f"no {rt_prefix} runtime"; out["cases"] += [{"case": c["scaffold"] + ":" + kind, "scaffold": c["scaffold"], "kind": kind, "error": res["error"]} for c in cs]; continue
        dts = P.types(rt, dev_prefix); dt = next((t for t in reversed(dts) if "46mm" in t["name"]), dts[-1]) if kind == "watch" else (next((t for t in dts if t["name"] in ("iPhone 17", "Apple TV 4K (3rd generation)")), dts[-1]))
        res["device_type"] = dt["name"]; u = P.sh("xcrun", "simctl", "create", "inix-267-" + kind, dt["identifier"], rt["identifier"], quiet=True).stdout.strip()
        try:
            res["boot"] = V.boot(u) if u else {"exit": 1, "output": "simctl create failed"}
            if res["boot"]["exit"]:
                out["cases"] += [{"case": c["scaffold"] + ":" + kind, "scaffold": c["scaffold"], "kind": kind, "error": f"{kind} simulator did not boot"} for c in cs]; continue
            s = P.sh("xcrun", "simctl", "launch", u, V.STOCK[kind], timeout=90); res["control_stock_app"] = {"bundle": V.STOCK[kind], "exit": s.returncode, "output": (s.stdout + s.stderr).strip()[-300:]}
            P.sh("xcrun", "simctl", "terminate", u, V.STOCK[kind], timeout=60)
            out["cases"] += [sim_case(c, u, kind, rt.get("version")) for c in cs]
        finally:
            P.sh("xcrun", "simctl", "shutdown", u, quiet=True); P.sh("xcrun", "simctl", "delete", u, quiet=True)
    out["cases"] += [mac_case(c) for c in cases if c["platform"] == "mac"]
    out["cases"] += [{"case": c["scaffold"] + ":vision", "scaffold": c["scaffold"], "kind": "vision", "refused": c.get("note") or "no visionOS simulator that can launch an app (10.INIX-396)"} for c in cases if c["platform"] == "vision"]
    rows = [(c["scaffold"] + (f" ({c['variant']} probe)" if c.get("variant") else ""), c["kind"], *(("refused", c["refused"][:120]) if c.get("refused") else result(c))) for c in out["cases"]]
    print("=====INIX-573-JSON-BEGIN====="); print(json.dumps(out, indent=1)); print("=====INIX-573-JSON-END=====")
    print("=====INIX-573-TABLE-BEGIN=====")
    for r in rows: print("\t".join(r))
    print("=====INIX-573-TABLE-END=====")
    if a.out: json.dump(out, open(a.out, "w"), indent=1)
    return 0   # a launch that fails is a result, not an error of this script


if __name__ == "__main__": sys.exit(main())
