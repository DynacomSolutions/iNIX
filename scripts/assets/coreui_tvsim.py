#!/usr/bin/env python3
"""Run a binary on a tvOS simulator and print its output between markers (7.INIX-240): coreui_tvsim.py BINARY CAR...
Creates one Apple TV device on the newest available tvOS runtime, boots it (one retry), runs `simctl spawn BINARY CAR` for every car (CoreUI of the simulator runtime loads it,
not the host's) and always deletes the device. Python 3.9 standard library only (the Mac runner's python3)."""
import json, subprocess, sys

def sh(cmd, timeout):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, universal_newlines=True, errors="replace"); return p.returncode, p.stdout
    except subprocess.TimeoutExpired as e: return 124, (e.stdout or "") + "\ntimeout"

def simctl(*a, timeout=120): return sh(["xcrun", "simctl"] + list(a), timeout)

def main(binary, cars):
    rts = [r for r in json.loads(simctl("list", "-j", "runtimes")[1])["runtimes"] if r.get("platform") == "tvOS" and r.get("isAvailable")]
    dts = [d for d in json.loads(simctl("list", "-j", "devicetypes")[1])["devicetypes"] if d["name"].startswith("Apple TV")]
    if not rts or not dts: print("no tvOS runtime or Apple TV device type", rts, dts); return 1
    rt = sorted(rts, key=lambda r: [int(x) for x in r["version"].split(".")])[-1]
    print("runtime", rt["name"], rt["version"], rt.get("buildversion"), "device type", dts[0]["name"]); sys.stdout.flush()
    rc, out = simctl("create", "inix-240", dts[0]["identifier"], rt["identifier"])
    if rc: print("create failed", out); return 1
    udid, bad = out.strip(), 0
    try:
        for attempt in (1, 2):
            simctl("boot", udid); rc, out = simctl("bootstatus", udid, "-b", timeout=240)
            if rc == 0: break
            simctl("shutdown", udid)
        else: print("boot failed", out[-300:]); return 1
        for car in cars:
            rc, out = sh(["xcrun", "simctl", "spawn", "--arch=arm64", udid, binary, car], 180)
            print("=====BEGIN tvsim %s=====" % car); print(out.rstrip()); print("exit %d" % rc); print("=====END tvsim %s=====" % car); sys.stdout.flush()
            bad += rc != 0 or "DONE bad=0" not in out  # coreui_check prints bad=0 only when CoreUI loaded the car and every rendition
    finally:
        simctl("shutdown", udid); simctl("delete", udid)
    return 1 if bad else 0

if __name__ == "__main__": sys.exit(main(sys.argv[1], sys.argv[2:]) if len(sys.argv) > 2 else sys.exit(__doc__))
