#!/usr/bin/env python3
"""10.INIX-396: try the VM fixes for the visionOS 26.0 simulator, at most three attempts, and record which one (if any) lets an app launch. Standard library, Python 3.9 compatible.

  python3 -I scripts/runner/visionos_boot.py --artefact ZIP --sha256 HEX --bundle-id ID
  python3 -I scripts/runner/visionos_boot.py --self-test

Attempts, each on its own device, stopping at the first one where `simctl launch` of com.apple.Preferences and of the lab app both return a pid:
  device-type  another visionOS device type of the runtime (skipped, without using an attempt, when the runtime has only one)
  long-wait    default device type, `bootstatus -b`, then a stock app (Preferences) launch every 15 s for up to 300 s until one works (the system shell may crash-loop after boot), then the lab app
  erase        shutdown, `simctl erase`, boot again (bootstatus up to 240 s), launch
Every call has its own timeout so a hung simulator cannot hold the single Mac runner. Prints, between VISIONOS-BOOT markers, one JSON object with every attempt, the exact
launch errors and the simulator log lines about the shell crash, and one `INIX_RUNTIME_RECORD` line. The cell asserts `api`: every attempt ran and every launch either worked or
failed with a known signature (the SurfBoard crash, or a call that returned nothing within its time limit). `launch_works` in the JSON says whether an app could be launched; while
it is false the visionOS app lifecycle is a recorded VM limit. An unknown error (boot failed, a new message) fails the cell so that it is looked at.
"""
import argparse, json, os, shutil, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runtime as RT  # noqa: E402

PREFS = "com.apple.Preferences"
BOOT_WAIT = {"device-type": 240, "long-wait": 240, "erase": 240}


def shell_crash(text):
    """True when a launch error is the SurfBoard (visionOS system shell) crash this row is about."""
    return "SurfBoard" in text and "crashed" in text


def known(err):
    """A launch failure the evidence already records: the shell crash, or a call that returned nothing in time."""
    return shell_crash(err) or "no result after" in err


def launch(udid, bid):
    """Return {ok, pid, error} for one `simctl launch`; the error is kept verbatim (trimmed) because it is the evidence of a VM limit."""
    try:
        out = RT.sh("xcrun", "simctl", "launch", udid, bid, timeout=45).strip()
        return {"ok": True, "pid": int(out.split(":")[-1]), "error": ""}
    except (RuntimeError, ValueError) as e:
        return {"ok": False, "pid": 0, "error": str(e)[:1500]}


def sim_log(udid):
    lg = os.path.expanduser("~/Library/Logs/CoreSimulator/%s/system.log" % udid)
    if not os.path.isfile(lg):
        return "(no system.log)"
    return RT.sh("sh", "-c", "grep -i -E 'crash|SurfBoard|Metal|GPU|fatal|abort' '%s' | tail -n 12" % lg, check=False)[:2500]


def attempt(name, rt, dt, app, bid, reuse=None):
    """Run one recipe; returns its record. `reuse` is the udid of an earlier device (erase recipe)."""
    rec = {"recipe": name, "device_type": dt["name"], "booted": False, "launches": {}}
    t0, udid = time.time(), reuse
    try:
        if not udid:
            udid = RT.sh("xcrun", "simctl", "create", "inix-396-" + name, dt["identifier"], rt["identifier"]).strip()
        rec["udid"] = udid
        if name == "erase":
            RT.sh("xcrun", "simctl", "shutdown", udid, check=False, timeout=120)
            RT.sh("xcrun", "simctl", "erase", udid, timeout=120)
        rec["boot_retries"] = RT.boot_device(udid, (BOOT_WAIT[name], 240))  # 10.INIX-408: a hung first boot is retried once after an erase and recorded
        rec["booted"] = True
        if name == "long-wait":  # poll instead of one launch: records how long the shell needs, or that it never comes up
            t1, tries = time.time(), 0
            while time.time() - t1 < 300:
                tries += 1
                rec["launches"][PREFS] = launch(udid, PREFS)
                if rec["launches"][PREFS]["ok"]:
                    break
                time.sleep(15)
            rec["poll"] = {"seconds": round(time.time() - t1), "launch_attempts": tries}
        else:
            rec["launches"][PREFS] = launch(udid, PREFS)
        RT.sh("xcrun", "simctl", "install", udid, app, timeout=120)
        rec["launches"][bid] = launch(udid, bid)
    except RuntimeError as e:
        rec["error"] = str(e)[:1500]
    rec["ok"] = rec["booted"] and bool(rec["launches"]) and all(l["ok"] for l in rec["launches"].values()) and len(rec["launches"]) == 2
    rec["shell_crash"] = any(shell_crash(l["error"]) for l in rec["launches"].values())
    if udid:
        rec["log"] = sim_log(udid)
    rec["seconds"] = round(time.time() - t0)
    return rec


def run(a):
    got = RT.check_hash(a)
    if not got:
        return 1
    rts = [r for r in json.loads(RT.sh("xcrun", "simctl", "list", "-j", "runtimes"))["runtimes"] if r.get("isAvailable") and r["name"].startswith("visionOS")]
    if not rts:
        print("no visionOS simulator runtime is installed on this host", file=sys.stderr)
        return 3
    rt = rts[-1]
    types = [t for t in rt.get("supportedDeviceTypes", []) if t["name"].startswith("Apple Vision")]
    default = next((t for t in types if t["name"] == "Apple Vision Pro"), types[-1])
    others = [t for t in types if t["identifier"] != default["identifier"]]
    print("host:", RT.sh("sh", "-c", "sw_vers -productVersion; sysctl -n hw.model; system_profiler SPDisplaysDataType | head -12", check=False).replace("\n", " | "))
    print("visionOS device types:", [t["name"] for t in types])
    tmp, recs, udids = tempfile.mkdtemp(prefix="inix-396-"), [], []
    try:
        app = RT.unpack(a.artefact, tmp)
        RT.sh("codesign", "-f", "-s", "-", app)
        RT.sh("xcrun", "simctl", "shutdown", "all", check=False, timeout=120)
        plan = [("device-type", others[0])] if others else []
        if not others:
            print("recipe device-type skipped: the runtime has only %s" % [t["name"] for t in types])
        plan += [("long-wait", default), ("erase", default)]
        reuse = None
        for name, dt in plan[:3]:
            r = attempt(name, rt, dt, app, a.bundle_id, reuse=reuse if name == "erase" else None)
            recs.append(r)
            if r.get("udid"):
                udids.append(r["udid"])
                reuse = r["udid"]
            print("recipe %s: booted=%s ok=%s shell_crash=%s (%ss)" % (name, r["booted"], r["ok"], r["shell_crash"], r["seconds"]), flush=True)
            if r["ok"]:
                break
            RT.sh("xcrun", "simctl", "shutdown", "all", check=False, timeout=120)
    finally:
        for u in udids:
            for verb in ("shutdown", "delete"):
                RT.sh("xcrun", "simctl", verb, u, check=False, timeout=120)
        shutil.rmtree(tmp, ignore_errors=True)
    ok = any(r["ok"] for r in recs)
    recognised = bool(recs) and all(r["booted"] and all(l["ok"] or known(l["error"]) for l in r["launches"].values()) for r in recs)
    print("=====VISIONOS-BOOT-BEGIN=====\n" + json.dumps({"runtime": rt["name"] + " " + rt["version"], "attempts": recs, "launch_works": ok}, indent=1) + "\n=====VISIONOS-BOOT-END=====")
    print(RT.MARK + json.dumps({"os_version": rt["name"] + " " + rt["version"], "device_model": default["name"] + " (simulator)", "artefact_sha256": got, "asserts": {"api": "pass" if recognised else "fail"}}))
    return 0 if recognised else 1


def self_test():
    assert shell_crash("The system shell (SurfBoard) probably crashed")
    assert not shell_crash("Unable to lookup in current state: Shutdown")
    assert known("xcrun simctl launch U com.apple.Preferences: no result after 45s") and not known("exit 1: Unable to boot device")
    # a failed launch keeps its error text and is not ok
    RT.sh = lambda *x, **k: (_ for _ in ()).throw(RuntimeError("xcrun simctl launch: exit 1: The system shell (SurfBoard) probably crashed"))
    r = launch("U", PREFS)
    assert not r["ok"] and shell_crash(r["error"]), r
    # 10.INIX-408: a boot that gives no bootstatus result is retried after shutdown and erase; a second failure is raised
    calls = []
    def fake(*x, **k):
        calls.append(x[2]); 
        if x[2] == "bootstatus" and calls.count("bootstatus") == 1: raise RuntimeError("no result after 150s")
        return ""
    RT.sh = fake
    assert RT.boot_device("U") == 1 and calls == ["boot", "bootstatus", "shutdown", "erase", "boot", "bootstatus"], calls
    RT.sh = lambda *x, **k: (_ for _ in ()).throw(RuntimeError("no result"))
    try: RT.boot_device("U"); raise AssertionError("second failure not raised")
    except RuntimeError: pass
    print("visionos_boot self-test: ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        sys.exit(0)
    ap = argparse.ArgumentParser()
    ap.add_argument("--artefact", required=True)
    ap.add_argument("--sha256", required=True)
    ap.add_argument("--bundle-id", required=True)
    sys.exit(run(ap.parse_args()))
