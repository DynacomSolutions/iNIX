#!/usr/bin/env python3
"""10.INIX-396: run the shared watchOS and visionOS probes (7.INIX-215/216) on an Xcode simulator and record each API result. Standard library, Python 3.9 compatible (runs on the macOS VM).

  python3 -I scripts/watch-vision-probes/vm_run.py --artefact ZIP --sha256 HEX --platform watchos|visionos [--per-probe-s 25]

The artefact is made by pack_sim.py. Per probe:
  spawn   (every probe that is not a SwiftUI or UIKit app) `simctl spawn` runs the probe executable inside the booted simulator, so its stdout, stderr and exit status are the API result.
          Bundle.main is the unpacked Probe.app, so resources (Core Data model, Core ML model) resolve. The bundle is re-signed ad hoc first; nothing is rebuilt.
  launch  (SwiftUI and UIKit app probes) install, `simctl launch --console`, the app must still run after --alive seconds, terminate, uninstall.
Every call has its own timeout, so one hung probe or simulator cannot hold the single Mac runner. A probe that is still running at its limit is recorded as `timed_out`, not as a pass.
Prints the results between INIX-PROBES-BEGIN/END as JSON and one `INIX_RUNTIME_RECORD` line; each probe gets a verdict from expect.py.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile, time, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "runner"))
import expect  # noqa: E402
import runtime as RT  # noqa: E402

BID = "uk.co.dynacom.inix.sharedprobe"


def clip(s, n=2500):
    return s if len(s) <= n else s[:n] + "...[clipped]"


def crash_summary(since):
    """Exception, assertion text and top frames of the crash reports of a Probe process written since `since` (the ips file is a header line plus one JSON object)."""
    d, out = os.path.expanduser("~/Library/Logs/DiagnosticReports"), []
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        p = os.path.join(d, f)
        if not f.startswith("Probe") or os.path.getmtime(p) < since:
            continue
        try:
            body = json.loads(open(p, errors="replace").read().split("\n", 1)[1])
            th = (body.get("threads") or [{}])[body.get("faultingThread", 0)]
            imgs = body.get("usedImages") or []
            name = lambda x: (imgs[x["imageIndex"]].get("name") if x.get("imageIndex") is not None and x["imageIndex"] < len(imgs) else "?")
            out.append({"file": f, "exception": body.get("exception"), "asi": body.get("asi"), "termination": body.get("termination"),
                        "frames": ["%s %s" % (name(x), x.get("symbol")) for x in (body.get("lastExceptionBacktrace") or th.get("frames") or [])[:14]]})
        except (ValueError, IndexError):
            out.append({"file": f, "unparsed": True})
    return out


def spawn(udid, exe, limit):
    t = time.time()
    since = t
    try:
        p = subprocess.run(["xcrun", "simctl", "spawn", udid, exe], capture_output=True, text=True, timeout=limit)
        r = {"method": "spawn", "exit": p.returncode, "timed_out": False, "stdout": clip(p.stdout), "stderr": clip(p.stderr), "seconds": round(time.time() - t, 1)}
        if p.returncode:
            # the crash reporter writes the report after the process is gone; on a busy VM that took longer than 3 s (10.INIX-408), so wait up to 45 s for it
            for _ in range(15):
                time.sleep(3)
                r["crash"] = crash_summary(since)
                if r["crash"]:
                    break
        return r
    except subprocess.TimeoutExpired as e:  # subprocess kills simctl only; the probe keeps running inside the simulator and can wedge it, so kill it by its path (inside this run's temp directory)
        subprocess.run(["pkill", "-9", "-f", exe], capture_output=True)
        text = lambda b: (b.decode("utf-8", "replace") if isinstance(b, bytes) else b or "")
        return {"method": "spawn", "exit": None, "timed_out": True, "stdout": clip(text(e.stdout)), "stderr": clip(text(e.stderr)), "seconds": round(time.time() - t, 1)}


def launch(udid, app, alive):
    """Install, launch with the console attached and require the process to be running after `alive` seconds; the error text of a refused call is kept verbatim."""
    t = time.time()
    rec = {"method": "launch", "exit": None, "timed_out": False, "stdout": "", "stderr": "", "alive": False}
    try:
        RT.sh("xcrun", "simctl", "install", udid, app, timeout=60)
    except RuntimeError as e:
        rec.update(stderr=clip(str(e), 1500), phase="install")
        return rec
    lp = subprocess.Popen(["xcrun", "simctl", "launch", "--console", udid, BID], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(alive)
    rec["alive"] = lp.poll() is None
    if rec["alive"]:
        try:
            RT.sh("xcrun", "simctl", "terminate", udid, BID, timeout=45)
        except RuntimeError as e:  # seen on the visionOS simulator: terminate does not return while the console client is attached (10.INIX-259), so drop the client and ask again
            rec["terminate_stalled"] = clip(str(e), 300)
            lp.kill()
            try:
                RT.sh("xcrun", "simctl", "terminate", udid, BID, timeout=45)
            except RuntimeError as e2:
                rec["stderr"] = clip(str(e2), 1500)
    try:
        out = lp.communicate(timeout=60)[0]
    except subprocess.TimeoutExpired:
        lp.kill()
        out = lp.communicate()[0]
        rec["timed_out"] = True
    rec.update(stdout=clip(out, 2500), exit=lp.returncode, phase="launch", seconds=round(time.time() - t, 1))
    try:
        RT.sh("xcrun", "simctl", "uninstall", udid, BID, timeout=60)
    except RuntimeError as e:  # cleanup only; the device is deleted at the end
        rec["cleanup_error"] = clip(str(e), 300)
    return rec


def wait_for_shell(udid, limit):
    """visionOS: the system shell (SurfBoard) crash-loops for a while after boot. Launch a stock app every 15 s until one launch works, up to `limit` seconds; returns what happened."""
    t, n, err = time.time(), 0, ""
    while time.time() - t < limit:
        n += 1
        try:
            RT.sh("xcrun", "simctl", "launch", udid, expect_app, timeout=45)
            try:
                RT.sh("xcrun", "simctl", "terminate", udid, expect_app, timeout=30)
            except RuntimeError:
                pass
            return {"ready": True, "seconds": round(time.time() - t), "launch_attempts": n}
        except RuntimeError as e:
            err = clip(str(e), 1200)
            time.sleep(15)
    return {"ready": False, "seconds": round(time.time() - t), "launch_attempts": n, "last_error": err}


expect_app = "com.apple.Preferences"


def reboot(udid):
    """Shutdown and boot the device again (visionOS: a stalled terminate leaves the next install hanging). Returns an error text or ''."""
    try:
        RT.sh("xcrun", "simctl", "shutdown", udid, timeout=90)
        RT.sh("xcrun", "simctl", "boot", udid, *os.environ.get("INIX_SIM_BOOT_ARGS", "").split(), timeout=90)
        RT.sh("xcrun", "simctl", "bootstatus", udid, "-b", timeout=150)
        return ""
    except RuntimeError as e:
        return clip(str(e), 500)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--artefact", required=True)
    ap.add_argument("--sha256", required=True)
    ap.add_argument("--platform", choices=("watchos", "visionos"), required=True)
    ap.add_argument("--per-probe-s", type=int, default=25)
    ap.add_argument("--alive", type=int, default=6)
    ap.add_argument("--shell-wait-s", type=int, default=240, help="visionOS: how long to retry a stock app launch before the app probes (the system shell crash-loops after boot)")
    ap.add_argument("--only", default="", help="comma separated build ids (trial runs)")
    a = ap.parse_args()
    got = RT.check_hash(a)
    if not got:
        return 1
    rname, tname, want = RT.SIM[a.platform]
    rts = [r for r in json.loads(RT.sh("xcrun", "simctl", "list", "-j", "runtimes"))["runtimes"] if r.get("isAvailable") and r["name"].startswith(rname)]
    if not rts:
        print("no %s simulator runtime is installed on this host" % rname, file=sys.stderr)
        return 3
    rt = rts[-1]
    types = [t for t in rt.get("supportedDeviceTypes", []) if t["name"].startswith(tname)]
    dt = next((t for t in types if t["name"] == want), types[-1])
    tmp, udid, results, t0, blocked, shell, stalled = tempfile.mkdtemp(prefix="inix-396-"), None, [], time.time(), False, None, False
    try:
        z = zipfile.ZipFile(a.artefact)
        z.extractall(tmp)
        for i in z.infolist():
            os.chmod(os.path.join(tmp, i.filename), (i.external_attr >> 16) or 0o644)
        man = [m for m in json.load(open(os.path.join(tmp, "probes", "manifest.json"))) if m["platform"] == a.platform and (not a.only or m["id"] in a.only.split(","))]
        # watchOS: app launches last, so a stuck simulator costs no spawn result. visionOS: app launches first, on the freshest shell, because probes that hang leave it wedged.
        man.sort(key=lambda m: (m["probe"].startswith("ui-") == (a.platform == "watchos"), m["id"]))
        udid = RT.sh("xcrun", "simctl", "create", "inix-396", dt["identifier"], rt["identifier"]).strip()
        RT.boot_device(udid)
        for m in man:
            app = os.path.join(tmp, "probes", m["id"], "Probe.app")
            RT.sh("codesign", "-f", "-s", "-", app)  # signing only; the executable is not rebuilt
            ui = m["probe"].startswith("ui-")
            if ui and a.platform == "visionos" and (shell is None or stalled):
                if stalled:
                    shell = {"reboot_error": reboot(udid)}
                shell = {**(shell or {}), **wait_for_shell(udid, a.shell_wait_s if not stalled else 120)}
                print("system shell:", shell, flush=True)
                blocked, stalled = not shell["ready"], False
            if ui and blocked:  # one proof that apps cannot start is enough; do not spend more of the shared runner on the rest
                r = {"method": "launch", "exit": None, "timed_out": False, "alive": False, "stdout": "", "stderr": "SurfBoard probably crashed: no stock app launch worked within %ds, this app was not tried" % a.shell_wait_s}
            else:
                r = launch(udid, app, a.alive) if ui else spawn(udid, os.path.join(app, "Probe"), a.per_probe_s)
            r.update(id=m["id"], probe=m["probe"], rows=m["rows"])
            r["verdict"], r["why"] = expect.verdict(m["probe"], a.platform, r)
            r["expected"] = list(expect.expected(m["probe"], a.platform))
            blocked = blocked or r["verdict"] == "blocked"
            stalled = ui and ("terminate_stalled" in r or r.get("phase") == "install" and not r["alive"])
            results.append(r)
            print("%s %s %s" % (m["id"], r["method"], r["verdict"]), flush=True)
    except Exception as e:  # report through the record, never hide it
        print("harness error: %s" % e, file=sys.stderr)
    finally:
        if udid:
            for verb in ("shutdown", "delete"):
                RT.sh("xcrun", "simctl", verb, udid, check=False, timeout=120)
        shutil.rmtree(tmp, ignore_errors=True)
    ok = bool(results) and len(results) == len(man) and all(r["verdict"] in r["expected"] for r in results)
    print("=====INIX-PROBES-BEGIN=====\n" + json.dumps({"runtime": rt["name"] + " " + rt["version"], "device": dt["name"], "platform": a.platform, "seconds": round(time.time() - t0), "system_shell": shell, "results": results}, indent=1, sort_keys=True) + "\n=====INIX-PROBES-END=====")
    print(RT.MARK + json.dumps({"os_version": rt["name"] + " " + rt["version"], "device_model": dt["name"] + " (simulator)", "artefact_sha256": got, "asserts": {"api": "pass" if ok else "fail"}}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
