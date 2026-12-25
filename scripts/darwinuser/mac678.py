#!/usr/bin/env python3
"""10.INIX-678: macOS XCTest, the macOS app api checks and the macOS/Catalyst app launch under dxrun on Linux, compared with the Mac evidence.

  mac678.py xctest OUTDIR BUNDLES           run the macOS UnitTests, SwiftTests and UITests bundles through the Xcode 27 `usr/bin/xctest` under dxrun
                                            (env DXRUN, DXROOT; the root needs the MacOSX.platform Developer frameworks, see scripts/darwinuser/root/data.txt)
                                            and write OUTDIR/<bundle>.txt (output and `exit N`); then compare them like `compare`.
                                            BUNDLES is the folder that holds macos/UIProbe.app after `scripts/xctest/run.py --only macos`, or a .tar.gz of it.
                                            Set INIX_MAC678_BUNDLES=UnitTests,SwiftTests for a new build: the UITests record is of an older source, and the
                                            present one needs testmanagerd
  mac678.py compare DIR                     compare DIR/<bundle>.txt with the Mac: UnitTests and UITests with the `--- <bundle>: xcrun xctest` sections of
                                            the Xcode 27 run (docs/research/artifacts/inix-386-oracle27-run1.txt), SwiftTests with the later run in which
                                            the @Test functions ran (inix-678/mac-swift-testing.txt, from the third Mac run of 2.INIX-500). Dates, durations and the build's source path are masked
  mac678.py api ZIP WORK [--rcodesign BIN]  the `api` assertion of scripts/runner/runtime.py macos without a Mac: ad hoc re-sign (rcodesign; the Mac runs
                                            `codesign -f -s - --deep`), check the seal (scripts/signing/adhoc.py, for `codesign --verify --deep --strict`), the bundle id
                                            and the executable's slices (`lipo -archs`), and compare with the Mac record of run 41030117653
  mac678.py launch ZIP WORK [--alive S] [--no-entitlements] [--expect pass|refused]
                                            the `lifecycle` assertion under dxrun: start the app's executable, require it to still run after S seconds
                                            (default 60: qemu-user start-up is slower than a Mac's), SIGTERM it and wait. Prints a JSON record.
                                            --expect refused exits 0 only while the app still stops before S (the state 10.INIX-678 documents)
  mac678.py selftest                        offline checks of the masking, the comparison, the slice parser and the refusal classifier
Runs Apple binaries only as black boxes: nothing is disassembled or patched."""
import json, os, plistlib, re, shutil, struct, subprocess, sys, tempfile, time, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
ORACLE = REPO + "/docs/research/artifacts/inix-386-oracle27-run1.txt"
# The first run's SwiftTests bundle linked only Testing, so the Mac ran 0 tests. Since 2.INIX-500 run.py links XCTest and libXCTestSwiftSupport too, as Xcode
# does, and this Mac run (macOS destination, hostless) executes the @Test functions.
SWIFT_ORACLE = REPO + "/docs/research/artifacts/inix-678/mac-swift-testing.txt"
DEFAULT_XCTEST = "/Applications/Xcode_27.app/Contents/Developer/usr/bin/xctest"


def xctest_path():
    return os.environ.get("INIX_XCTEST", DEFAULT_XCTEST)


NAMES = ("UnitTests", "SwiftTests", "UITests")
# scripts/runner/runtime.py macos on the Mac VM, run 41030117653 (macOS 26.5 25F71, VirtualMac2,1): docs/research/artifacts/inix-678/mac-41030117653.txt
MAC_API = {"bundle_id": "uk.co.dynacom.inix.macoslab", "slices": ["x86_64", "arm64"], "codesign_verify": "pass"}
MAC_SHA = "457b8d7e01792b79662c19964506306bb99e943e8204aa8dd2738c1db41c0106"
NOISE = re.compile(r"^(qemu: uncaught target signal|timeout: the monitored command)")
SWIFT = re.compile(r"^[\u25c7\u2714\u2718\u21b7\u21b3] ")  # the marks that start a Swift Testing line: started, passed, failed, skipped, detail


def mask(s):
    s = re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}", "DATE", s)
    s = re.sub(r"in \d+\.\d+ \(\d+\.\d+\) seconds", "in T (T) seconds", s)
    s = re.sub(r"\(\d+\.\d+ seconds\)", "(T seconds)", s)
    s = re.sub(r"after \d+\.\d+ seconds", "after T seconds", s).replace("\u200b", "")  # Swift Testing's zero-width spaces mark a line of another thread
    return re.sub(r"^\S*/examples/xctest-probe/", "$REPO/examples/xctest-probe/", s)


def swift_oracle(text=None):
    """The SwiftTests half of the Mac's hostless macOS run: from its own `All tests` line to the end of the Swift Testing run. xcodebuild ran it, so the exit
    status is xcodebuild's."""
    t = (text if text is not None else open(SWIFT_ORACLE).read()).split("=== INIX-490B MACOS\n")[1].split("\n=== ")[0]
    rc = re.match(r"xcodebuild (exit \d+)\n", t)[1]
    t = t[t.rindex("Test Suite 'All tests' started"):]
    end = re.search(r"^.*Test run with .*$", t, re.M).end()
    return [mask(l) for l in t[:end].split("\n")] + [rc]


def oracle(name, text=None):
    if name == "SwiftTests": return swift_oracle()
    t = (text if text is not None else open(ORACLE).read()).split(f"--- {name}: xcrun xctest\n")[1]
    return [mask(l) for l in t[:t.index("\n", t.index("\nexit ") + 1)].split("\n")]


def got(path):
    return [mask(l) for l in open(path).read().rstrip("\n").split("\n") if l and not NOISE.match(l)]


def ordered(lines):
    """Swift Testing runs its tests in parallel, so the order of its lines differs between two runs on a Mac. The first and the last line (the start of the run
    and its verdict) keep their place, the lines between them are sorted. XCTest's lines stay in order."""
    sw = [l for l in lines if SWIFT.match(l)]
    return [l for l in lines if not SWIFT.match(l)] + sw[:1] + sorted(sw[1:-1]) + sw[1:][-1:]


def selected_names(raw=None):
    if raw is None: raw = os.environ.get("INIX_MAC678_BUNDLES", "")
    if not raw: return NAMES
    names = tuple(n.strip() for n in raw.split(",") if n.strip())
    if not names or len(set(names)) != len(names) or any(n not in NAMES for n in names):
        raise ValueError(f"invalid INIX_MAC678_BUNDLES: {raw}")
    return names


def compare(d, text=None, names=None):
    bad = 0
    for n in names or selected_names():
        want, have = ordered([l for l in oracle(n, text) if l]), ordered(got(os.path.join(d, n + ".txt")))
        if want == have:
            print(f"OK   {n}: {len(have)} lines equal the Mac's (Xcode 27.0 xctest)")
        else:
            bad += 1
            print(f"DIFF {n}")
            for i in range(max(len(want), len(have))):
                w, h = (want[i] if i < len(want) else "<none>"), (have[i] if i < len(have) else "<none>")
                if w != h: print(f"  line {i + 1}\n    mac:   {w}\n    dxrun: {h}")
    return 1 if bad else 0


def env():
    keep = ("PATH", "QEMU", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "DXRUN", "DXROOT", "DXRUN_NO_SCOPE")
    e = {k: os.environ[k] for k in keep if k in os.environ}
    e["HOME"] = tempfile.gettempdir()
    return e


def xctest(out, bundles):
    os.makedirs(out, exist_ok=True)
    names = selected_names()
    work = tempfile.mkdtemp(prefix="mac678-", dir="/var/tmp")  # a host /var/tmp path: dxrun serves it from the host, not from the root
    try:
        if os.path.isdir(bundles): root = os.path.abspath(bundles)
        else:
            root = work
            subprocess.run(["tar", "-xzf", bundles, "-C", work], check=True)
        for n in names:
            b = f"{root}/macos/UIProbe.app/Contents/PlugIns/{n}.xctest"
            if not os.path.isdir(b): sys.exit(f"mac678: no {b}: build the bundles with scripts/xctest/run.py --only macos")
            p = subprocess.run(["sh", HERE + "/run.sh", "800", xctest_path(), b], env=env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=900)
            with open(f"{out}/{n}.txt", "w") as f: f.write(p.stdout.rstrip("\n") + f"\nexit {p.returncode}\n")
            print(f"{n}: exit {p.returncode}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return compare(out, names=names)


CPU = {(0x01000007, 3): "x86_64", (0x01000007, 8): "x86_64h", (0x0100000C, 0): "arm64", (0x0100000C, 2): "arm64e", (0x0100000C, 1): "arm64"}


def slices(path):
    """The slice names in fat-header order, as `lipo -archs` prints them."""
    b = open(path, "rb").read(4096)
    magic = struct.unpack(">I", b[:4])[0]
    if magic in (0xCAFEBABE, 0xCAFEBABF):
        n, w = struct.unpack(">I", b[4:8])[0], (20 if magic == 0xCAFEBABE else 32)
        return [CPU.get((t, s & 0x00FFFFFF), hex(t)) for t, s in (struct.unpack(">Ii", b[8 + i * w:16 + i * w]) for i in range(n))]
    t, s = struct.unpack("<Ii", b[4:12])
    return [CPU.get((t, s & 0x00FFFFFF), hex(t))]


def rcodesign(a):
    if a: return a
    if os.environ.get("INIX_RCODESIGN"): return os.environ["INIX_RCODESIGN"]
    d = os.environ.get("INIX_DOWNLOADS", "")
    for c in (f"{d}/rcodesign-0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl/rcodesign", shutil.which("rcodesign") or ""):
        if c and os.access(c, os.X_OK): return c
    sys.exit("no rcodesign: pass --rcodesign or set INIX_RCODESIGN")


def unpack(z, work):
    os.makedirs(work, exist_ok=True)
    with zipfile.ZipFile(z) as f: f.extractall(work)
    app = [os.path.join(work, x) for x in os.listdir(work) if x.endswith(".app")][0]
    for r, _, fs in os.walk(app):  # zipfile drops the mode bits
        for x in fs:
            p = os.path.join(r, x)
            if open(p, "rb").read(4) in (b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe"): os.chmod(p, 0o755)
    return app


def api(z, work, rc):
    import hashlib
    sha = hashlib.sha256(open(z, "rb").read()).hexdigest()
    app = unpack(z, work)
    subprocess.run([rc, "sign", app], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    info = plistlib.load(open(app + "/Contents/Info.plist", "rb"))
    v = subprocess.run([sys.executable, "-I", REPO + "/scripts/signing/adhoc.py", "--rcodesign", rc, app], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    res = {"bundle_id": info["CFBundleIdentifier"], "slices": slices(app + "/Contents/MacOS/" + info["CFBundleExecutable"]),
           "codesign_verify": "pass" if v.returncode == 0 else "fail: " + v.stdout.strip().splitlines()[-1]}
    print(json.dumps({"artefact_sha256": sha, "linux": res, "mac": MAC_API}, indent=1))
    ok = res == MAC_API and (sha == MAC_SHA or os.path.basename(z) != "MacLab-macos-universal.zip")
    print("api: " + ("pass, equal to the Mac record" if ok else "DIFFERS from the Mac record"))
    return 0 if ok else 1


def classify(rec, alive):
    """pass: still running after `alive` s and ended by SIGTERM; refused: the app stopped by itself first."""
    return "pass" if rec.get("alive_after_s") == alive and rec.get("term_exit") is not None else "refused"


def launch(z, work, alive, noent, expect):
    app = unpack(z, work)
    info = plistlib.load(open(app + "/Contents/Info.plist", "rb"))
    if noent:  # the Mac's `codesign -f -s -` drops the entitlements; rcodesign keeps them unless given an empty set
        e = os.path.join(work, "empty.plist"); plistlib.dump({}, open(e, "wb"))
        subprocess.run([rcodesign(None), "sign", "-e", e, app], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    exe = app + "/Contents/MacOS/" + info["CFBundleExecutable"]
    t0 = time.time()
    p = subprocess.Popen(["sh", HERE + "/run.sh", str(alive + 60), exe], env=env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    rec = {"artefact": os.path.basename(z), "bundle_id": info["CFBundleIdentifier"], "entitlements": "dropped" if noent else "as signed", "window_s": alive}
    try:
        p.wait(timeout=alive)
        rec.update(exited_by_itself_after_s=round(time.time() - t0, 1), exit=p.returncode)
    except subprocess.TimeoutExpired:
        rec["alive_after_s"] = alive
        p.terminate()
        try: rec["term_exit"] = p.wait(timeout=30)
        except subprocess.TimeoutExpired: p.kill(); p.wait(); rec["term_exit"] = None
    out = p.stdout.read()
    rec["output_tail"] = [l for l in out.splitlines() if l][-6:]
    rec["lifecycle"] = classify(rec, alive)
    print(json.dumps(rec, indent=1))
    if expect: return 0 if rec["lifecycle"] == expect else 1
    return 0 if rec["lifecycle"] == "pass" else 1


def swift_selftest(d):
    """The Swift Testing comparison: another order of the parallel tests is equal; no test, a failed test and a missing case are not."""
    mac = oracle("SwiftTests")
    assert "\u2714 Test run with 2 tests in 1 suite passed after T seconds." in mac and mac[-1] == "exit 0", mac
    sw = [i for i, l in enumerate(mac) if SWIFT.match(l)]
    assert len(sw) == 13 and mac[sw[0]] == "\u25c7 Test run started.", (len(sw), mac)

    def verdict(lines):
        with open(f"{d}/SwiftTests.txt", "w") as f: f.write("\n".join(lines).replace("after T seconds", "after 1.234 seconds") + "\n")
        return compare(d, names=("SwiftTests",))

    inner = sw[1:-1]
    swapped = list(mac)
    for i, j in zip(inner, reversed(inner)): swapped[i] = "\u200b" + mac[j]
    assert verdict(swapped) == 0, "the order of parallel tests must not matter"
    assert verdict([l for l in mac if not SWIFT.match(l)]) == 1, "a bundle that loads and runs no @Test must not compare equal"
    assert verdict([l.replace("\u2714 Test addition() passed", "\u2718 Test addition() failed") for l in mac]) == 1, "a failed @Test must not compare equal"
    assert verdict([l for l in mac if "n \u2192 2" not in l]) == 1, "a missing test case must not compare equal"
    assert verdict(mac[:-1] + ["exit 1"]) == 1, "a different exit status must not compare equal"


def selftest():
    text = open(ORACLE).read()
    xctest = os.environ.get("INIX_XCTEST")
    try:
        os.environ["INIX_XCTEST"] = "/Applications/Xcode_27.1.app/Contents/Developer/usr/bin/xctest"
        assert xctest_path() == os.environ["INIX_XCTEST"], "use the installed Xcode xctest path"
    finally:
        if xctest is None: os.environ.pop("INIX_XCTEST", None)
        else: os.environ["INIX_XCTEST"] = xctest
    no_scope = os.environ.get("DXRUN_NO_SCOPE")
    try:
        os.environ["DXRUN_NO_SCOPE"] = "1"
        assert env().get("DXRUN_NO_SCOPE") == "1", "the pod's no-scope setting must reach xctest"
    finally:
        if no_scope is None: os.environ.pop("DXRUN_NO_SCOPE", None)
        else: os.environ["DXRUN_NO_SCOPE"] = no_scope
    d = tempfile.mkdtemp(prefix="mac678-st-")
    try:
        for n in NAMES:  # the Mac's own sections, re-timed and moved to another source path, must compare equal
            lines = oracle(n, text)
            s = "\n".join(lines).replace("DATE", "2030-01-02 03:04:05.678").replace("(T seconds)", "(1.234 seconds)").replace("in T (T) seconds", "in 9.000 (9.500) seconds")
            s = s.replace("$REPO/examples/xctest-probe/", "/build/x/examples/xctest-probe/")
            open(f"{d}/{n}.txt", "w").write(s + "\nqemu: uncaught target signal 6 (Aborted) - core dumped\n")
        assert compare(d, text) == 0
        assert selected_names("UnitTests,SwiftTests") == ("UnitTests", "SwiftTests")
        try: selected_names("UnitTests,VoiceOver")
        except ValueError: pass
        else: raise AssertionError("an unknown bundle must be refused")
        u = open(f"{d}/UnitTests.txt").read()
        open(f"{d}/UnitTests.txt", "w").write(u.replace("testThrowing]' passed", "testThrowing]' failed", 1))
        assert compare(d, text) == 1, "a failed test case must not compare equal"
        open(f"{d}/UnitTests.txt", "w").write(u.replace("exit 0", "exit 1"))
        assert compare(d, text) == 1, "a different exit status must not compare equal"
        swift_selftest(d)
        fat = struct.pack(">II", 0xCAFEBABE, 2) + struct.pack(">IiIII", 0x01000007, 3, 0, 0, 0) + struct.pack(">IiIII", 0x0100000C, 0, 0, 0, 0)
        open(f"{d}/fat", "wb").write(fat); assert slices(f"{d}/fat") == ["x86_64", "arm64"], slices(f"{d}/fat")
        open(f"{d}/thin", "wb").write(struct.pack("<IIi", 0xFEEDFACF, 0x0100000C, 2)); assert slices(f"{d}/thin") == ["arm64e"]
        assert classify({"alive_after_s": 60, "term_exit": -15}, 60) == "pass"
        assert classify({"exited_by_itself_after_s": 4.1, "exit": 134}, 60) == "refused"
        assert classify({"alive_after_s": 60, "term_exit": None}, 60) == "refused", "a process that ignores SIGTERM fails the lifecycle"
        for f in ("lifecycle-maclab.json", "lifecycle-catalyst.json", "lifecycle-catalyst-noent.json"):  # the committed records say what the doc says
            r = json.load(open(f"{REPO}/docs/research/artifacts/inix-678/dxrun/{f}"))
            assert r["lifecycle"] == classify(r, r["window_s"]) == "refused", f
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("mac678 selftest: ok")
    return 0


def main(a):
    if not a: sys.exit(__doc__)
    c = a[0]
    if c == "xctest" and len(a) == 3: return xctest(a[1], a[2])
    if c == "compare": return compare(a[1])
    if c == "api":
        rc = a[a.index("--rcodesign") + 1] if "--rcodesign" in a else None
        return api(a[1], a[2], rcodesign(rc))
    if c == "launch":
        alive = int(a[a.index("--alive") + 1]) if "--alive" in a else 60
        exp = a[a.index("--expect") + 1] if "--expect" in a else None
        return launch(a[1], a[2], alive, "--no-entitlements" in a, exp)
    if c == "selftest": return selftest()
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
