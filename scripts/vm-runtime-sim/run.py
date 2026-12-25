#!/usr/bin/env python3 -I
"""4.INIX-245: run the Linux-built sanitizer, coverage and back-deployment binaries on macOS simulators and compare them with Xcode 26 builds of the same sources.

  run.py run [--fixtures examples/vm-runtime-sim-fixtures] [--work DIR] [--out result.json]    # on the macOS VM (mac-vm-apple)
  run.py oldos [--work DIR] [--out result.json]                                                 # 4.INIX-413: which simulator runtimes below iOS 15 can be had without an Apple login
  run.py --self-test                                                                            # Linux, no Apple tools

Variants are the directories of bin/ (build.sh there). For each variant and each simulator runtime (the oldest and the newest installed) the harness
runs the Linux-built binary and an Xcode-built binary of the same source, normalises the output and compares the two. Every step may fail: the
printed record (between markers) is the evidence. Every variant runs through `xcrun simctl spawn`. There is no macOS variant: iNIX makes arm64 macOS apps only (10.INIX-919).
Standard library only.
"""
import argparse, json, os, re, shutil, struct, subprocess, sys, tempfile

# variant: (simctl platform, Xcode SDK, triple used by build.sh and for the Xcode build, spawn arch, simctl runtime/device name prefixes)
VARIANTS = {
    "iossim-arm64": ("ios", "iphonesimulator", "arm64-apple-ios14.0-simulator", "arm64", ("iOS", "iPhone")),
    "tvossim-arm64": ("tvos", "appletvsimulator", "arm64-apple-tvos13.0-simulator", "arm64", ("tvOS", "Apple TV")),
    "watchossim-arm64": ("watchos", "watchsimulator", "arm64-apple-watchos7.0-simulator", "arm64", ("watchOS", "Apple Watch")),
    "xrossim-arm64": ("visionos", "xrsimulator", "arm64-apple-xros1.0-simulator", "arm64", ("visionOS", "Apple Vision")),
}
SRC = "../vm-runtime-fixtures/src"  # relative to the fixtures directory, as build.sh compiled them (keeps __FILE__ and coverage names equal)


def asan_sig(text, code):
    """What an AddressSanitizer report says, without addresses, thread ids or paths."""
    g = lambda p: (re.search(p, text) or [None, None])[1]
    return {"error": g(r"ERROR: AddressSanitizer: (\S+)"), "access": g(r"((?:READ|WRITE) of size \d+)"), "region": g(r"(\d+ bytes after \d+-byte region)"),
            "summary_function": g(r"SUMMARY: AddressSanitizer: \S+ .*? in (\w+)"), "exit": code}


def ubsan_sig(text, code):
    m = re.search(r"([\w./-]+:\d+:\d+): runtime error: (.*)", text)
    return {"location": m and os.path.basename(m[1]), "message": m and m[2].strip(), "continues": "-2147483648" in text.split(), "exit": code}


def profraw_header(path):
    """(magic ok, raw profile version) from the first 16 bytes of a .profraw."""
    try:
        magic, ver = struct.unpack("<QQ", open(path, "rb").read(16))
    except (OSError, struct.error):
        return None
    return {"magic_ok": magic == 0xFF6C70726F667281, "version": ver & 0xFFFFFFFF, "size": os.path.getsize(path)}


def cov_totals(js):
    """Totals of `llvm-cov export -summary-only` for the first export block."""
    t = json.loads(js)["data"][0]["totals"]
    return {k: (t[k]["count"], t[k]["covered"]) for k in ("functions", "lines", "regions")}


def cov_files(js):
    return [f["filename"] for f in json.loads(js)["data"][0]["files"]]


def compat_symbols(nm_out):
    """Swift back-deployment libraries linked into a binary: their force-load symbols."""
    return sorted(set(re.findall(r"_swift_FORCE_LOAD_\$_swiftCompatibility\w*", nm_out)))


def autolinks(ir):
    """Libraries the compiler asks the linker for in Swift IR: the `-l<name>` linker options, sorted."""
    return sorted(set(re.findall(r'"-l(\w+)"', ir)))


def same_text(a, b):
    """Process output equal apart from numbers such as process ids."""
    return re.sub(r"\d+", "N", a) == re.sub(r"\d+", "N", b)


def libs(otool_l):
    return sorted(re.findall(r"^\s+(\S+) \(compat", otool_l, re.M))


def sh(argv, timeout=120, env=None, cwd=None):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout, env=env, cwd=cwd)
        return p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired:
        return 124, f"timeout after {timeout}s: {' '.join(argv)}"
    except OSError as e:
        return 127, str(e)


def xcrun(*a, **k):
    return sh(["xcrun", *a], **k)


class Sim:
    """One booted simulator device of a platform and runtime."""
    def __init__(self, platform, rt, dt):
        self.rt, self.udid = rt, None
        rc, out = xcrun("simctl", "create", "inix-245", dt["identifier"], rt["identifier"])
        if rc:
            raise RuntimeError("create: " + out.strip()[:300])
        self.udid = out.strip()
        for attempt in (1, 2):  # the visionOS simulator sometimes never finishes booting; one retry
            xcrun("simctl", "boot", self.udid)
            rc, out = xcrun("simctl", "bootstatus", self.udid, "-b", timeout=240)
            if rc == 0:
                return
            xcrun("simctl", "shutdown", self.udid, timeout=120)
        raise RuntimeError("boot: " + out.strip()[:300])

    def spawn(self, binary, arch, env, timeout=120):
        e = dict(os.environ, **{"SIMCTL_CHILD_" + k: v for k, v in env.items()})
        return sh(["xcrun", "simctl", "spawn", f"--arch={arch}", self.udid, binary], timeout=timeout, env=e)

    def close(self):
        if self.udid:
            xcrun("simctl", "shutdown", self.udid, timeout=120)
            xcrun("simctl", "delete", self.udid, timeout=120)


def build_xcode(variant, fx, out):
    """Xcode 26 builds of the fixture sources; returns {name: path or error}."""
    _, sdk, triple, _, _ = VARIANTS[variant]
    os.makedirs(out, exist_ok=True)
    cc = lambda *x: xcrun("--sdk", sdk, "clang", "-target", triple, *x, cwd=fx)
    sw = lambda *x: xcrun("--sdk", sdk, "swiftc", "-target", triple, "-swift-version", "6", *x, cwd=fx)
    jobs = {"asan": lambda o: cc("-fsanitize=address", f"{SRC}/asan.c", "-o", o), "ubsan": lambda o: cc("-fsanitize=undefined", f"{SRC}/ubsan.c", "-o", o),
            "cov-c": lambda o: cc("-fprofile-instr-generate", "-fcoverage-mapping", f"{SRC}/cov.c", "-o", o), "backdeploy": lambda o: sw(f"{SRC}/backdeploy.swift", "-o", o),
            "cov-swift": lambda o: sw("-profile-generate", "-profile-coverage-mapping", f"{SRC}/backdeploy.swift", "-o", o)}
    res = {}
    for n, f in jobs.items():
        o = os.path.join(out, n)
        rc, log = f(o)
        res[n] = o if rc == 0 and os.path.exists(o) else "BUILD FAILED: " + log.strip()[-300:]
    return res


def sign_all(d):
    for f in os.listdir(d):
        sh(["codesign", "-f", "-s", "-", os.path.join(d, f)])


def coverage(binary, raw, fx, tag):
    """Apple llvm-profdata and llvm-cov on one profraw: header, merge result and totals."""
    r = {"profraw": profraw_header(raw)}
    prof = raw + ".profdata"
    rc, log = xcrun("llvm-profdata", "merge", "-o", prof, raw)
    r["merge"] = "ok" if rc == 0 else log.strip()[:300]
    if rc == 0:
        rc, js = xcrun("llvm-cov", "export", "-summary-only", binary, f"-instr-profile={prof}", cwd=fx)
        try:
            r["totals"], r["files"] = cov_totals(js), cov_files(js)
        except (ValueError, KeyError, IndexError):
            r["totals"] = "llvm-cov export failed: " + js.strip()[:300]
        rc, rep = xcrun("llvm-cov", "report", binary, f"-instr-profile={prof}", cwd=fx)
        r["report"] = [l for l in rep.splitlines() if l.strip()][:8]
    return r


def run_variant(variant, fx, work, runner, rtname):
    """Linux-built and Xcode-built binaries of one variant through `runner(binary, env)`; returns the comparison record."""
    arch = VARIANTS[variant][3]
    lin, xc = os.path.join(work, "linux", variant), os.path.join(work, "xcode", variant)
    rec = {}
    xb = build_xcode(variant, fx, xc) if variant not in work_built else work_built[variant]
    work_built[variant] = xb
    for kind, d in (("linux", lin), ("xcode", xc)):
        r = rec[kind] = {}
        b = (lambda n: os.path.join(d, n)) if kind == "linux" else (lambda n: xb[n])
        for n, sig in (("asan", asan_sig), ("ubsan", ubsan_sig)):
            if not os.path.exists(b(n)) or b(n).startswith("BUILD"):
                r[n] = {"missing": xb[n] if kind == "xcode" else "no such binary (sanitizer runtime not built for this variant)"}
                continue
            rc, out = runner(b(n), {})
            r[n] = {"sig": sig(out, rc), "head": out.strip().splitlines()[:6]}
        for n in ("cov-c", "cov-swift"):
            if not os.path.exists(b(n)):
                r[n] = {"missing": "no such binary"}
                continue
            raw = os.path.join(work, f"{kind}-{variant}-{rtname}-{n}.profraw")
            rc, out = runner(b(n), {"LLVM_PROFILE_FILE": raw})
            r[n] = {"exit": rc, "stdout": out.strip()[:200]}
            r[n]["coverage"] = coverage(b(n), raw, fx, kind) if os.path.exists(raw) else "no .profraw written"
        rc, out = runner(b("backdeploy"), {})
        _, ol = xcrun("otool", "-L", b("backdeploy"))
        _, ov = xcrun("otool", "-l", b("backdeploy"))
        _, nm = xcrun("nm", b("backdeploy"))
        r["backdeploy"] = {"exit": rc, "stdout": out.strip()[:200], "libs": libs(ol), "compat_symbols": compat_symbols(nm), "build_version": re.findall(r"^\s+(?:platform|minos|sdk) \S+", ov, re.M)[:3]}
    # verdict: the same normalised signature from both builds
    v = {}
    for n in ("asan", "ubsan"):
        a, b = rec["linux"][n].get("sig"), rec["xcode"][n].get("sig")
        v[n] = "not compared" if a is None or b is None else "no report from either build" if not (a.get("error") or a.get("message")) and not (b.get("error") or b.get("message")) else ("match" if a == b else "DIFFERENT")
    for n in ("cov-c", "cov-swift"):
        a, b = (rec[k][n].get("coverage") for k in ("linux", "xcode"))
        ta, tb = (x.get("totals") if isinstance(x, dict) else None for x in (a, b))
        v[n] = "not compared" if ta is None or tb is None else ("match" if ta == tb else "DIFFERENT")
    la, xa = rec["linux"]["backdeploy"], rec["xcode"]["backdeploy"]
    v["backdeploy"] = "match" if la["exit"] == xa["exit"] and same_text(la["stdout"], xa["stdout"]) else "DIFFERENT"
    v["backdeploy-linked-libraries"] = "match" if (la["libs"], la["compat_symbols"]) == (xa["libs"], xa["compat_symbols"]) else "DIFFERENT"
    v["backdeploy-ran"] = "yes" if la["exit"] == 0 else "no, exit %s" % la["exit"]
    rec["verdict"] = v
    return rec


work_built = {}


def pick_sim(platform, names):
    rc, out = xcrun("simctl", "list", "-j", "runtimes")
    rts = [r for r in json.loads(out)["runtimes"] if r.get("isAvailable") and r["name"].startswith(names[0])] if rc == 0 else []
    return rts


XPC_MODULES = ("Darwin", "Dispatch", "CoreFoundation", "ObjectiveC", "Foundation")


def xpc_probe(work):
    """4.INIX-413: does the Xcode 26 SDK of each platform ship libswiftXPC, and which `import` makes swiftc autolink it (Foundation does in the 27 SDKs)?"""
    out = {}
    for variant, (plat, sdk, triple, _, _) in VARIANTS.items():
        _, path = xcrun("--sdk", sdk, "--show-sdk-path")
        _, ver = xcrun("--sdk", sdk, "--show-sdk-version")
        r = out[variant] = {"sdk_version": ver.strip(), "libswiftXPC.tbd": os.path.exists(os.path.join(path.strip(), "usr/lib/swift/libswiftXPC.tbd")), "autolink": {}}
        for m in XPC_MODULES:
            src = os.path.join(work, f"xpc-{m}.swift")
            open(src, "w").write(f"import {m}\n")
            rc, ir = xcrun("--sdk", sdk, "swiftc", "-target", triple, "-emit-ir", src, "-o", "-", timeout=300)
            r["autolink"][m] = autolinks(ir) if rc == 0 else "swiftc failed: " + ir.strip()[-200:]
        r["swiftXPC_from"] = [m for m, v in r["autolink"].items() if isinstance(v, list) and "swiftXPC" in v]
    return out


PROFILES = os.path.expanduser("~/Library/Developer/CoreSimulator/Profiles/Runtimes")


def remove_runtime(name):
    """Delete one `<name>.simruntime` bundle this harness put in the user's CoreSimulator profile directory (a legacy runtime is about 10 GB)."""
    target = os.path.join(PROFILES, name)
    if not name.endswith(".simruntime") or os.sep in name or not os.path.isdir(target):
        return {"removed": False, "path": target}
    shutil.rmtree(target)
    return {"removed": True, "path": target}


def listing(root, depth=4, limit=60):
    """The first LIMIT paths under ROOT down to DEPTH levels, for the record when an unpacked image has not the shape we expect."""
    out = []
    for r, ds, fs in os.walk(root):
        if r[len(root):].count(os.sep) >= depth:
            ds[:] = []
        out += [os.path.join(r, n)[len(root):] + ("/" if n in ds else "") for n in sorted(ds + fs)]
        if len(out) >= limit:
            break
    return out[:limit]


def install_legacy_runtime(version, items, work):
    """Download the legacy `iOS <version> Simulator` image from Apple's public CDN, unpack its package without root and put the .simruntime in the
    user's CoreSimulator profile directory. Returns the step records; every step may fail and says so."""
    steps = []

    def step(name, argv, timeout=120):
        rc, out = sh(argv, timeout=timeout)
        steps.append({"step": name, "exit": rc, "out": out.strip()[-400:]})
        return rc == 0

    hit = [d for d in items if d.get("name") == f"iOS {version} Simulator"]
    if not hit:
        steps.append({"step": "index", "exit": 1, "out": f"no 'iOS {version} Simulator' in the index"})
        return steps
    dmg, mnt, exp = (os.path.join(work, n) for n in ("rt.dmg", "mnt", "expanded"))
    step("df-before", ["df", "-h", work])
    free = shutil.disk_usage(work).free
    if free < 25e9:  # the image, its unpacked package and the runtime need about 15 GB; keep the runner usable for others
        steps.append({"step": "disk-guard", "exit": 1, "out": f"only {free / 1e9:.0f} GB free, 25 GB needed; not downloading"})
        return steps
    ok = step("download", ["curl", "-fsSL", "--max-time", "1800", "-o", dmg, hit[0]["source"]], timeout=1900)
    try:
        ok = ok and step("attach", ["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", mnt, dmg], timeout=300)
        pkgs = [os.path.join(r, f) for r, ds, fs in os.walk(mnt) for f in ds + fs if f.endswith(".pkg")] if ok else []
        steps.append({"step": "image-contents", "exit": 0, "out": "; ".join(listing(mnt, 3)), "pkgs": pkgs})
        ok = ok and bool(pkgs) and step("expand", ["pkgutil", "--expand-full", pkgs[0], exp], timeout=1200)
        found = [os.path.join(r, d) for r, ds, _ in os.walk(exp) for d in ds if d.endswith(".simruntime")] if ok else []
        steps.append({"step": "find-simruntime", "exit": 0 if found else 1, "out": ", ".join(found)[-300:], "expanded": listing(exp, 6, 80)})
        # The legacy package installs its Payload as /Library/Developer/CoreSimulator/Profiles/Runtimes/<name>.simruntime, so the Payload is the bundle.
        payload = os.path.join(exp, "Payload")
        if not found and os.path.exists(os.path.join(payload, "Contents", "Info.plist")):
            found = [payload]
        dest = PROFILES
        os.makedirs(dest, exist_ok=True)
        for f in found:
            target = os.path.join(dest, f"iOS {version}.simruntime" if os.path.basename(f) == "Payload" else os.path.basename(f))
            step("ditto " + os.path.basename(f), ["ditto", f, target], timeout=1200)
    finally:
        sh(["hdiutil", "detach", mnt, "-force"], timeout=120)
        for p in (dmg, exp):
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.exists(p):
                os.unlink(p)
    step("df-after", ["df", "-h", work])
    return steps


def main_oldos(a):
    """4.INIX-413: record the simulator runtimes installed, the ones Apple offers, and whether the offered ones below iOS 15 download without a login.
    Nothing is installed; a HEAD request tells whether the file is public."""
    work = a.work or tempfile.mkdtemp(prefix="inix-413-")
    os.makedirs(work, exist_ok=True)
    res = {}
    cmds = [("sw_vers", ["sw_vers"]), ("xcode", ["xcodebuild", "-version"]), ("simctl_runtime_list", ["xcrun", "simctl", "runtime", "list"]),
            ("simctl_list_runtimes", ["xcrun", "simctl", "list", "runtimes"]), ("showsdks", ["xcodebuild", "-showsdks"])]
    if a.try_download:  # downloads a runtime image into WORK (not installed); off by default because it moves gigabytes
        cmds.append(("downloadPlatform", ["xcodebuild", "-downloadPlatform", "iOS", "-buildVersion", a.try_download, "-exportPath", os.path.join(work, "dl")]))
    for k, cmd in cmds:
        rc, out = sh(cmd, timeout=a.download_timeout if k == "downloadPlatform" else 120)
        res[k] = {"exit": rc, "out": out.strip()[-3000:]}
    # The index Xcode itself reads; entries of iOS 15 or older with their source URL and the unauthenticated HEAD status.
    idx = "https://devimages-cdn.apple.com/downloads/xcode/simulators/index2.dvtdownloadableindex"
    idxfile = os.path.join(work, "index.plist")
    rc, out = sh(["curl", "-sS", "-L", "--max-time", "60", "-o", idxfile, idx], timeout=90)
    res["index"] = {"url": idx, "exit": rc, "out": out.strip()[-300:], "bytes": os.path.getsize(idxfile) if os.path.exists(idxfile) else 0}
    if rc == 0:
        try:
            import plistlib
            items = plistlib.load(open(idxfile, "rb"))["downloadables"]
        except Exception as e:  # noqa: BLE001 - evidence, not control flow
            items, res["index"]["parse_error"] = [], repr(e)[:200]
        res["index"]["entries"] = len(items)
        res["index"]["names"] = sorted({d.get("name", "") for d in items if d.get("name", "").startswith("iOS ")})
        rows = []
        for d in items:
            m = re.match(r"iOS (\d+)", d.get("name", ""))
            if not m or int(m[1]) > 15:
                continue
            rc2, hdr = sh(["curl", "-sSI", "-L", "--max-time", "60", "-o", "/dev/null", "-w", "%{http_code} %{url_effective}", d.get("source", "")], timeout=90)
            rows.append({"name": d.get("name"), "version": d.get("version"), "source": d.get("source"), "head": hdr.strip()[-300:], "exit": rc2})
        res["index"]["ios_15_or_older"] = rows
        if a.install:
            res["install"] = install_legacy_runtime(a.install, items, work)
            res["after_install"] = {k: dict(zip(("exit", "out"), sh(c))) for k, c in (("simctl_list_runtimes", ["xcrun", "simctl", "list", "runtimes"]), ("simctl_list_runtimes_json", ["xcrun", "simctl", "list", "-j", "runtimes"]),
                                                                                  ("simctl_runtime_list", ["xcrun", "simctl", "runtime", "list"]), ("installed_bundle", ["ls", "-la", PROFILES]))}
    res["removed"] = [remove_runtime(n) for n in a.remove]
    print("=====INIX-413-OLDOS-BEGIN=====")
    print(json.dumps(res, indent=1, sort_keys=True))
    print("=====INIX-413-OLDOS-END=====")
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1, sort_keys=True)
    return 0


def main_run(a):
    fx = os.path.abspath(a.fixtures)
    work = a.work or tempfile.mkdtemp(prefix="inix-245-")
    if os.path.exists(work + "/linux"):
        shutil.rmtree(work + "/linux")
    shutil.copytree(os.path.join(fx, "bin"), work + "/linux")
    for v in os.listdir(work + "/linux"):
        sign_all(os.path.join(work, "linux", v))  # llvm-strip and llvm-install-name-tool edited them on Linux
    result = {"host": {}, "runs": {}}
    for k, cmd in (("sw_vers", ["sw_vers"]), ("arch", ["uname", "-m"]), ("xcode", ["xcodebuild", "-version"]),
                   ("llvm-profdata", ["xcrun", "llvm-profdata", "--version"]), ("llvm-cov", ["xcrun", "llvm-cov", "--version"])):
        rc, out = sh(cmd)
        result["host"][k] = {"exit": rc, "out": out.strip()[:300]}
    for variant in VARIANTS:
        plat, _, _, arch, names = VARIANTS[variant]
        if not os.path.isdir(os.path.join(work, "linux", variant)):
            result["runs"][variant] = {"error": "no fixtures for this variant"}
            continue
        rts = pick_sim(plat, names)
        result["runs"][variant] = {}
        for rt in sorted({rts[0]["name"]: rts[0], rts[-1]["name"]: rts[-1]}.values(), key=lambda r: r["name"]) if rts else []:
            try:
                dts = [t for t in rt.get("supportedDeviceTypes", []) if t["name"].startswith(names[1])]
                sim = Sim(plat, rt, dts[-1])
            except (RuntimeError, IndexError) as e:
                result["runs"][variant][rt["name"]] = {"error": str(e)}
                continue
            try:
                result["runs"][variant][rt["name"]] = run_variant(variant, fx, work, lambda b, e, s=sim, arch=arch: s.spawn(b, arch, e), rt["name"].replace(" ", ""))
            finally:
                sim.close()
        if not rts:
            result["runs"][variant]["error"] = f"no {names[0]} simulator runtime installed"
    result["swiftxpc"] = xpc_probe(work)
    result["runtimes_seen"] = [{k: r.get(k) for k in ("name", "version", "isAvailable", "availabilityError", "bundlePath")} for r in json.loads(xcrun("simctl", "list", "-j", "runtimes")[1] or "{}").get("runtimes", [])]
    print("=====INIX-245-BEGIN=====")
    print(json.dumps(result, indent=1, sort_keys=True))
    print("=====INIX-245-END=====")
    if a.out:
        json.dump(result, open(a.out, "w"), indent=1, sort_keys=True)
    return 0


def self_test():
    a = asan_sig("==1==ERROR: AddressSanitizer: heap-buffer-overflow on address 0x6020 at pc 0x1 bp 0x2\nWRITE of size 1 at 0x6020 thread T0\n0x6020 is located 0 bytes after 8-byte region [0x6018,0x6020)\n"
                 "SUMMARY: AddressSanitizer: heap-buffer-overflow asan.c:6 in main\n", 134)
    assert a == {"error": "heap-buffer-overflow", "access": "WRITE of size 1", "region": "0 bytes after 8-byte region", "summary_function": "main", "exit": 134}, a
    u = ubsan_sig("../vm-runtime-fixtures/src/ubsan.c:6:7: runtime error: signed integer overflow: 2147483647 + 1 cannot be represented in type 'int'\n-2147483648\n", 0)
    assert u["location"] == "ubsan.c:6:7" and u["continues"] and u["exit"] == 0, u
    assert cov_totals('{"data":[{"totals":{"functions":{"count":1,"covered":1},"lines":{"count":3,"covered":2},"regions":{"count":1,"covered":1}}}]}') == {"functions": (1, 1), "lines": (3, 2), "regions": (1, 1)}
    assert compat_symbols("0000 T _swift_FORCE_LOAD_$_swiftCompatibility56\n0000 T _x\n") == ["_swift_FORCE_LOAD_$_swiftCompatibility56"]
    assert autolinks('!0 = !{!"-lswiftCore"}\n!1 = !{!"-lswiftXPC"}\n!2 = !{!"-lswiftCore"}') == ["swiftCore", "swiftXPC"]
    assert same_text("dyld[123]: x", "dyld[9]: x") and not same_text("a", "b")
    assert cov_files('{"data":[{"files":[{"filename":"a.c"}]}]}') == ["a.c"]
    assert libs("x:\n\t/usr/lib/libSystem.B.dylib (compatibility version 1.0.0, current version 1.0)\n") == ["/usr/lib/libSystem.B.dylib"]
    with tempfile.NamedTemporaryFile() as f:
        f.write(struct.pack("<QQ", 0xFF6C70726F667281, 10)); f.flush()
        assert profraw_header(f.name) == {"magic_ok": True, "version": 10, "size": 16}
    assert profraw_header("/nonexistent") is None
    assert not any("macos" in v or "osx" in v or v.endswith("x86_64") for v in VARIANTS), "10.INIX-919, 10.INIX-942: no macOS and no x86_64 variant (arm64 only)"
    print("self-test ok")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    sp = ap.add_subparsers(dest="cmd")
    r = sp.add_parser("run")
    r.add_argument("--fixtures", default="examples/vm-runtime-sim-fixtures"); r.add_argument("--work"); r.add_argument("--out")
    o = sp.add_parser("oldos")
    o.add_argument("--work"); o.add_argument("--out"); o.add_argument("--download-timeout", type=int, default=300); o.add_argument("--remove", action="append", default=[], metavar="NAME.simruntime", help="delete this bundle from the user's CoreSimulator profile directory (cleanup of --install)")
    o.add_argument("--try-download", metavar="IOS_BUILD_VERSION")
    o.add_argument("--install", metavar="IOS_VERSION", help="download and install this legacy iOS simulator runtime (for the run cell that follows); needs about 15 GB of disk")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.cmd == "run":
        return main_run(a)
    if a.cmd == "oldos":
        return main_oldos(a)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
