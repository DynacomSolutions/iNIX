#!/usr/bin/env python3
"""10.INIX-053: the apple-runtime cell class. Standard library, Python 3.9 compatible (it also runs on the macOS VM).

Library (used by run.py): check_cell, preflight, parse_record.
CLI, run on an Apple host: python3 -I scripts/runner/runtime.py simctl [--platform ios|tvos|watchos|visionos] [--alive SECS] --artefact ZIP --sha256 HEX --bundle-id ID --asserts lifecycle,api
Installs a prebuilt simulator app and prints one line `INIX_RUNTIME_RECORD {json}` with OS version, device model, artefact hash and per-assertion results.
`macos` (10.INIX-259) runs a prebuilt .app natively on the macOS host instead: signature, Info.plist and Mach-O slices for `api`, launch and terminate for `lifecycle`.
With --alive SECS the `lifecycle` assertion also requires the launched process to still run after SECS seconds, so a dyld or launch crash fails it.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time, zipfile

ASSERTS = ("ui", "lifecycle", "hardware", "api")
# A runtime cell consumes a prebuilt artefact. Any build tool or build script in its command is refused.
BUILD_TOOLS = {"xcodebuild", "swift", "swiftc", "swift-build", "clang", "clang++", "cc", "gcc", "ld", "ld64.lld", "make", "ninja", "cmake", "actool", "ibtool", "xcrun-build"}
BUILD_VERBS = {"build", "archive", "build-for-testing", "--build", "--rebuild"}
MARK = "INIX_RUNTIME_RECORD "
SHA = lambda b: hashlib.sha256(b).hexdigest()


def check_cell(c):
    """Return a problem string for a malformed manifest cell, or None. Portable cells must not carry a runtime block."""
    cls, rt = c.get("class", "portable"), c.get("runtime")
    if cls == "portable":
        return "portable cell has a runtime block" if rt else None
    if cls != "apple-runtime":
        return f"unknown class {cls}"
    if c["kind"] != "toolchain":
        return "apple-runtime cell must be kind toolchain (it never runs in the offline CI set)"
    if not isinstance(rt, dict):
        return "apple-runtime cell has no runtime block"
    a = rt.get("asserts")
    if not a or not isinstance(a, list) or any(x not in ASSERTS for x in a):
        return f"runtime.asserts must be a non-empty subset of {list(ASSERTS)}"
    for k in ("target_os", "target_model"):
        if not rt.get(k):
            return f"runtime.{k} is missing"
    art = rt.get("artefact") or {}
    if not art.get("path") or not re.fullmatch(r"[0-9a-f]{64}", art.get("sha256", "")):
        return "runtime.artefact needs path and sha256"
    for tok in c["argv"]:
        base = os.path.basename(tok)
        if base in BUILD_TOOLS or tok in BUILD_VERBS or re.match(r"build.*\.py$", base):
            return f"would rebuild the application (command contains {tok!r}); a runtime cell may only consume a prebuilt artefact"
    return None


def preflight(c, repo):
    """Return a failure reason when the declared artefact is absent or its hash differs, else None."""
    art = c["runtime"]["artefact"]
    p = os.path.join(repo, art["path"])
    if not os.path.isfile(p):
        return f"artefact {art['path']} is missing"
    got = SHA(open(p, "rb").read())
    return None if got == art["sha256"] else f"artefact sha256 mismatch: declared {art['sha256']}, found {got}"


def parse_record(c, out):
    """Return (record, problem) from a cell's output. The record must name OS, model and the declared artefact hash and pass every declared assertion."""
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith(MARK):
            try:
                r = json.loads(line[len(MARK):])
            except ValueError:
                return None, "runtime record is not JSON"
            rt = c["runtime"]
            if not r.get("os_version") or not r.get("device_model"):
                return None, "runtime record lacks os_version or device_model"
            if r.get("artefact_sha256") != rt["artefact"]["sha256"]:
                return None, "runtime record artefact_sha256 differs from the declared artefact"
            res = r.get("asserts", {})
            bad = [a for a in rt["asserts"] if res.get(a) != "pass"]
            if bad:
                return None, f"assertions not passed: {', '.join(bad)}"
            return {k: r[k] for k in ("os_version", "device_model", "artefact_sha256", "asserts")}, None
    return None, "no runtime record in output"


def sh(*a, check=True, timeout=300):
    """Run a command; a hung simctl call fails the cell after `timeout` seconds instead of stalling the shared runner."""
    try:
        p = subprocess.run(a, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{' '.join(a)}: no result after {timeout}s")
    if check and p.returncode:
        raise RuntimeError(f"{' '.join(a)}: exit {p.returncode}: {(p.stderr or p.stdout).strip()[:300]}")
    return p.stdout


def boot_device(udid, waits=(150, 240)):
    """Boot and wait for the device. 10.INIX-408: the first boot of a new visionOS device sometimes gives no bootstatus result for 240 s or more, while a boot after
    `simctl erase` finished in 54 to 99 s in every run. So a failed wait is followed by shutdown, erase and one more boot; each wait is bounded. Returns the number of retries."""
    for i, w in enumerate(waits):
        try:
            sh("xcrun", "simctl", "boot", udid, *os.environ.get("INIX_SIM_BOOT_ARGS", "").split(), timeout=120)
            sh("xcrun", "simctl", "bootstatus", udid, "-b", timeout=w)
            return i
        except RuntimeError as e:
            print(f"boot attempt {i + 1}: {e}", file=sys.stderr)
            if i == len(waits) - 1:
                raise
            sh("xcrun", "simctl", "shutdown", udid, check=False, timeout=120)
            sh("xcrun", "simctl", "erase", udid, check=False, timeout=120)


# platform -> (runtime name prefix, device type name prefix, preferred device type name)
SIM = {"ios": ("iOS", "iPhone", "iPhone 17"), "tvos": ("tvOS", "Apple TV", "Apple TV 4K (3rd generation)"),
       "watchos": ("watchOS", "Apple Watch", "Apple Watch Series 11 (46mm)"), "visionos": ("visionOS", "Apple Vision", "Apple Vision Pro")}


def unpack(artefact, tmp):
    """Unzip with the mode bits restored and return the .app path; the executable inside is not touched."""
    z = zipfile.ZipFile(artefact)
    z.extractall(tmp)
    for i in z.infolist():  # extractall drops the mode bits
        os.chmod(os.path.join(tmp, i.filename), (i.external_attr >> 16) or 0o644)
    return next(os.path.join(tmp, d) for d in os.listdir(tmp) if d.endswith(".app"))


def listapps(udid):
    return json.loads(sh("sh", "-c", f"xcrun simctl listapps {udid} | plutil -convert json -o - -"))


def check_hash(a):
    got = SHA(open(a.artefact, "rb").read())
    if got != a.sha256:
        print(f"artefact sha256 mismatch: declared {a.sha256}, found {got}", file=sys.stderr)
        return None
    return got


def crash_reports(since):
    """Names and the head of crash reports written on this host since the epoch time `since`, so a launch failure explains itself in the log."""
    d, out = os.path.expanduser("~/Library/Logs/DiagnosticReports"), ""
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if os.path.getmtime(os.path.join(d, f)) >= since:
            out += f"\n--- {f}\n" + open(os.path.join(d, f), errors="replace").read()[:2500]
    return out


def control_launch(udid):
    """After a failed app launch, launch a stock system app and tail the simulator log, so the log tells an app fault from a simulator fault."""
    r = subprocess.run(["xcrun", "simctl", "launch", udid, "com.apple.Preferences"], capture_output=True, text=True, timeout=120)
    lg = os.path.expanduser(f"~/Library/Logs/CoreSimulator/{udid}/system.log")
    tail = sh("sh", "-c", f"grep -i -E 'crash|SurfBoard|Metal|GPU|fatal' {lg} | tail -n 15", check=False) if os.path.isfile(lg) else "(no system.log)"
    return f"control launch of com.apple.Preferences: exit {r.returncode}: {(r.stdout + r.stderr).strip()[:400]}\nsimulator log:\n{tail}"


def pid_of(out, bid):
    """Process id from `simctl launch` output `BUNDLE: PID`; the Xcode 27 runner prints a CoreSimulator `Malformed bundle` warning before it (10.INIX-258)."""
    m = re.search(r"^" + re.escape(bid) + r": (\d+)\s*$", out, re.M)
    if not m:
        raise AssertionError("no process id in launch output: " + out[:300])
    return int(m.group(1))


def simctl(a):
    t0 = time.time()
    got = check_hash(a)
    if not got:
        return 1
    rname, tname, want = SIM[a.platform]
    rts = [r for r in json.loads(sh("xcrun", "simctl", "list", "-j", "runtimes"))["runtimes"] if r.get("isAvailable") and r["name"].startswith(rname) and r["version"].startswith(a.runtime_version)]  # 10.INIX-258: --runtime-version 27 pins the 27.x runtime
    print("simulator runtimes:", [r["name"] for r in rts])
    if not rts:
        print(f"no {rname} simulator runtime is installed on this host", file=sys.stderr)
        return 3
    rt = rts[-1]
    types = [t for t in rt.get("supportedDeviceTypes", []) if t["name"].startswith(tname)]
    if not types:
        print(f"no {tname} device type supported by " + rt["name"], file=sys.stderr)
        return 3
    dt = next((t for t in types if t["name"] == want), types[-1])
    tmp = tempfile.mkdtemp(prefix="inix-rt-")
    udid, res = None, {}
    try:
        app = unpack(a.artefact, tmp)
        sh("codesign", "-f", "-s", "-", app)  # signing only; the executable is not rebuilt
        udid = sh("xcrun", "simctl", "create", "inix-053", dt["identifier"], rt["identifier"]).strip()
        boot_device(udid)
        sh("xcrun", "simctl", "install", udid, app)
        bid = a.bundle_id
        if "api" in a.asserts:
            cont = sh("xcrun", "simctl", "get_app_container", udid, bid, "app").strip()
            info = json.loads(sh("plutil", "-convert", "json", "-o", "-", os.path.join(cont, "Info.plist")))
            apps = listapps(udid)
            assert info["CFBundleIdentifier"] == bid and bid in apps, (info.get("CFBundleIdentifier"), list(apps))
            res["api"] = "pass"
        if "lifecycle" in a.asserts:
            if a.alive:  # --console keeps `simctl launch` running while the app runs, and carries its stdout, stderr and dyld errors
                lp = subprocess.Popen(["xcrun", "simctl", "launch", "--console", udid, bid], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                time.sleep(a.alive)
                if lp.poll() is not None:
                    raise AssertionError(f"app exited within {a.alive}s with {lp.returncode}: {lp.stdout.read()[:1500]}{crash_reports(t0)}\n{control_launch(udid)}")
                try:
                    sh("xcrun", "simctl", "terminate", udid, bid, timeout=60)
                except RuntimeError as e:  # seen on the visionOS simulator: terminate does not return while the console client is attached
                    print(f"terminate stalled ({e}); processes of the app:\n" + sh("sh", "-c", f"ps -axo pid,stat,etime,command | grep -i {os.path.basename(app)[:-4]} | grep -v grep", check=False))
                    lp.kill()
                    sh("xcrun", "simctl", "terminate", udid, bid, timeout=60)
                lp.wait(timeout=60)  # raises TimeoutExpired (an Exception) when the launch client never returns
                pid = pid_of(lp.stdout.read(), bid)
            else:
                pid = pid_of(sh("xcrun", "simctl", "launch", udid, bid), bid)
            assert pid > 0
            sh("xcrun", "simctl", "terminate", udid, bid, check=not a.alive)
            sh("xcrun", "simctl", "uninstall", udid, bid)
            assert bid not in listapps(udid)
            res["lifecycle"] = "pass"
    except Exception as e:  # report which assertion failed through the record rather than hiding it
        print(f"assertion error: {e}", file=sys.stderr)
    finally:
        if udid:
            for verb in ("shutdown", "delete"):
                try:
                    sh("xcrun", "simctl", verb, udid, check=False, timeout=120)
                except RuntimeError as e:
                    print(f"cleanup: {e}", file=sys.stderr)
        shutil.rmtree(tmp, ignore_errors=True)
    res = {k: res.get(k, "fail") for k in a.asserts}
    print(MARK + json.dumps({"os_version": rt["name"] + " " + rt["version"], "device_model": dt["name"] + " (simulator)", "artefact_sha256": got, "asserts": res}))
    return 0 if all(v == "pass" for v in res.values()) else 1


def macos(a):
    """Run a prebuilt macOS .app on this macOS host. Assertions: api (signature, bundle id, executable slice for this CPU) and lifecycle (launch, still running after --alive seconds, terminate)."""
    if a.arch == "x86_64":   # 10.INIX-919
        sys.exit("runtime macos: x86_64 macOS is not supported: iNIX makes arm64 macOS apps only (use arm64)")
    got = check_hash(a)
    if not got:
        return 1
    tmp = tempfile.mkdtemp(prefix="inix-rt-")
    res, proc = {}, None
    try:
        app = unpack(a.artefact, tmp)
        sh("codesign", "-f", "-s", "-", "--deep", app)  # signing only; the executables are not rebuilt
        info = json.loads(sh("plutil", "-convert", "json", "-o", "-", os.path.join(app, "Contents", "Info.plist")))
        exe = os.path.join(app, "Contents", "MacOS", info["CFBundleExecutable"])
        if "api" in a.asserts:
            sh("codesign", "--verify", "--deep", "--strict", app)
            slices = sh("lipo", "-archs", exe).split()
            print("executable slices:", slices, "host cpu:", os.uname().machine)
            assert info["CFBundleIdentifier"] == a.bundle_id, info["CFBundleIdentifier"]
            host = os.uname().machine
            assert host in slices or (host == "arm64" and "arm64e" in slices) or a.arch, slices
            res["api"] = "pass"
        if "lifecycle" in a.asserts:
            argv = ["arch", "-" + a.arch, exe] if a.arch else [exe]
            proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            time.sleep(a.alive or 1)
            assert proc.poll() is None, f"app exited with {proc.returncode}: {proc.stderr.read().decode('utf-8', 'replace')[:300]}"
            proc.terminate()
            proc.wait(timeout=30)
            proc = None
            res["lifecycle"] = "pass"
    except Exception as e:
        print(f"assertion error: {e}", file=sys.stderr)
    finally:
        if proc and proc.poll() is None:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)
    res = {k: res.get(k, "fail") for k in a.asserts}
    ver = sh("sw_vers", "-productVersion").strip() + " (" + sh("sw_vers", "-buildVersion").strip() + ")"
    print(MARK + json.dumps({"os_version": "macOS " + ver, "device_model": sh("sysctl", "-n", "hw.model").strip() + " " + os.uname().machine + " (native, VM)", "artefact_sha256": got, "asserts": res}))
    return 0 if all(v == "pass" for v in res.values()) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("simctl", "macos"):
        s = sub.add_parser(name)
        s.add_argument("--artefact", required=True)
        s.add_argument("--sha256", required=True)
        s.add_argument("--bundle-id", required=True)
        s.add_argument("--asserts", required=True, type=lambda v: v.split(","))
        s.add_argument("--alive", type=int, default=0, help="seconds the launched app must keep running")
        if name == "simctl":
            s.add_argument("--platform", choices=sorted(SIM), default="ios")
            s.add_argument("--runtime-version", default="", help="only simulator runtimes whose version starts with this (10.INIX-258)")
        else:
            s.add_argument("--arch", help="run the executable under `arch -ARCH` (arm64 only: iNIX makes arm64 macOS apps only, 10.INIX-919)")
    a = ap.parse_args()
    sys.exit({"simctl": simctl, "macos": macos}[a.cmd](a))
