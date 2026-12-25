#!/usr/bin/env python3 -I
"""3.INIX-189: build examples/macos-lab with `swbuild` (patched Swift Build 6.4.1) through the DEVELOPER_DIR stand-ins, read the CodeSign tasks from the build log and
assert the 3.INIX-166 `print-signature-info` properties on the result. Nothing is executed.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \\
    python3 -I scripts/macos-lab/swbuild_sign.py --downloads DIR --work DIR --repo REPO --bundle DARWIN.artifactbundle --swbuild SWBUILD \\
      --rcodesign BIN --viraptor BIN [--archs "arm64"] [--json OUT]
  python3 -I scripts/macos-lab/swbuild_sign.py --self-test

Unlike run.py (which assembles the bundle and calls the codesign stand-in itself), Swift Build plans the build: five targets, one CodeSign task per nested product (its
own .xcent entitlements, `-o runtime`), copy-files phases into the app, and the app's CodeSign task last. check_tasks() reads that order and those arguments from the log.
"""
import argparse, json, os, plistlib, shlex, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "swiftbuild", "standins")]
import codesign_assert, swbuild_pif
sys.path.insert(0, os.path.join(HERE, "..", "signing"))
import adhoc

# product name -> (path below Products/Debug, entitlements file of the lab or None)
PRODUCTS = {"LabXPCService": ("LabXPCService.xpc", "XPCService"), "LabLoginItem": ("LabLoginItem.app", "LoginItem"), "LabPlugIn": ("LabPlugIn.bundle", None),
            "lab-helper": ("lab-helper", "Tool"), "MacLab": ("MacLab.app", "App")}
# Mach-O of each product inside the app (the nested copy the app seals)
MACHO = {"MacLab": "Contents/MacOS/MacLab", "LabXPCService": "Contents/XPCServices/LabXPCService.xpc/Contents/MacOS/LabXPCService",
         "LabLoginItem": "Contents/Library/LoginItems/LabLoginItem.app/Contents/MacOS/LabLoginItem", "lab-helper": "Contents/Helpers/lab-helper",
         "LabPlugIn": "Contents/PlugIns/LabPlugIn.bundle/Contents/MacOS/LabPlugIn"}


def read_log(path):
    msgs = []
    for line in open(path, errors="replace"):
        try: j = json.loads(line)
        except ValueError: continue
        if isinstance(j, dict): msgs.append(j)
    return msgs


def tasks_of(msgs):
    """[(execution description, argv of the last command line)] in the order the tasks started."""
    out = []
    for m in msgs:
        if m.get("kind") == "taskStarted" and m.get("commandLineDisplayString"):
            last = [l.strip() for l in m["commandLineDisplayString"].splitlines() if l.strip()][-1]
            out.append((m["executionDescription"], shlex.split(last)))
    return out


def check_tasks(tasks, dev, products, ents):
    """tasks: tasks_of(). products: Products/Debug folder. ents: function(entitlement-file stem, None for the plug-in) -> expected key set. Returns the list of problems."""
    bad = []
    signs = [(d, a) for d, a in tasks if d.startswith("Sign ")]
    want = {os.path.join(products, rel): (n, e) for n, (rel, e) in PRODUCTS.items()}
    got = [a[-1] for _, a in signs]
    if sorted(got) != sorted(want):
        bad.append(f"CodeSign tasks cover {[os.path.basename(g) for g in got]}, expected {sorted(os.path.basename(w) for w in want)}")
    if got and got[-1] != os.path.join(products, "MacLab.app"):
        bad.append(f"the app is not signed last: {[os.path.basename(g) for g in got]}")
    for d, a in signs:
        name = os.path.basename(a[-1])
        if a[0] != f"{dev}/usr/bin/codesign": bad.append(f"{name}: signed by {a[0]}, not the stand-in")
        opts = [a[i + 1] for i, x in enumerate(a[:-1]) if x in ("-o", "--options")]
        if "runtime" not in opts: bad.append(f"{name}: no -o runtime in {a[1:]}")
        if a[1:4] != ["--force", "--sign", "-"]: bad.append(f"{name}: arguments start {a[1:4]}, expected --force --sign -")
        e = [a[i + 1] for i, x in enumerate(a[:-1]) if x == "--entitlements"]
        stem = want.get(a[-1], (None, None))[1]
        have = [plistlib.load(open(x, "rb")) for x in e if os.path.isfile(x)]
        # 3.INIX-571 (Swift Build patch 0016): the plug-in is an MH_BUNDLE, and only an executable takes entitlements, as in Xcode
        if stem is None and a[-1] in want:
            if e: bad.append(f"{name}: --entitlements {e} on a non-executable product")
        elif len(e) != 1 or len(have) != 1: bad.append(f"{name}: --entitlements {e} is not one existing file")
        elif sorted(have[0]) != sorted(ents(stem)): bad.append(f"{name}: entitlements {sorted(have[0])} != {sorted(ents(stem))}")
        if "--generate-entitlement-der" not in a: bad.append(f"{name}: no --generate-entitlement-der")
    if any(a[0].startswith("/usr/bin/codesign") for _, a in tasks): bad.append("a task ran /usr/bin/codesign")
    copies = [i for i, (d, _) in enumerate(tasks) if d.startswith("Copy ") and any(os.sep + PRODUCTS[n][0] in " ".join(tasks[i][1]) for n in PRODUCTS if n != "MacLab")]
    app_sign = next((i for i, (d, a) in enumerate(tasks) if d.startswith("Sign ") and a[-1].endswith("MacLab.app")), None)
    if len(copies) < 4: bad.append(f"{len(copies)} copy tasks for the four nested products, expected 4")
    elif app_sign is not None and max(copies) > app_sign: bad.append("a nested product is copied after the app is signed")
    for n, (rel, _) in PRODUCTS.items():
        if n == "MacLab": continue
        s = next((i for i, (d, a) in enumerate(tasks) if d.startswith("Sign ") and a[-1].endswith(os.sep + rel)), None)
        if s is None or app_sign is None or s > app_sign: bad.append(f"{rel} is not signed before the app")
    return bad


def install_linker_probe(work, manifest, env):
    """Make Swift Build discover the same linker that its clang tasks invoke."""
    bundle = os.path.dirname(manifest)
    with open(manifest) as f:
        toolsets = json.load(f)["targetTriples"]["arm64-apple-macosx"]["toolsetPaths"]
    for toolset_path in reversed(toolsets):
        config = os.path.join(bundle, toolset_path)
        with open(config) as f:
            toolset = json.load(f)
        path = (toolset.get("linker") or {}).get("path")
        if path:
            linker = os.path.join(os.path.dirname(config), toolset.get("rootPath") or "", path)
            break
    else:
        return
    # Swift Build probes ld.lld by name, ahead of PATH. Its Link tasks use the
    # SDK toolset path. Give discovery its own directory to avoid shadowing other tools.
    directory = os.path.join(work, "linker-probe")
    os.makedirs(directory)
    probe = os.path.join(directory, "ld.lld")
    with open(probe, "w") as f:
        f.write("#!/bin/sh\n"
                'if [ "$#" -eq 1 ] && [ "$1" = "-v" ]; then set -- --version; fi\n'
                f'exec {shlex.quote(linker)} "$@"\n')
    os.chmod(probe, 0o755)
    key = "__XCODE_BUILT_PRODUCTS_DIR_PATHS"
    env[key] = os.pathsep.join(filter(None, (directory, env.get(key))))


def main(argv):
    ap = argparse.ArgumentParser()
    for n in ("downloads", "work", "repo", "bundle", "swbuild", "rcodesign", "viraptor"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--archs", default="arm64"); ap.add_argument("--json")
    ap.add_argument("--gate", action="store_true", help="also build MacLabGate (lab plus the 028 canary objects, unsigned) and cut one thin Mach-O per architecture below WORK/gate (3.INIX-224)")
    a = ap.parse_args(argv)
    if "x86_64" in a.archs.split(): sys.exit("macos-lab: x86_64 macOS is not supported: iNIX makes arm64 macOS apps only (10.INIX-939, use --archs arm64)")
    DL, W, REPO, B = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo, a.bundle))
    RCS, LLVM = os.path.abspath(a.rcodesign), f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    HOSTBIN = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin"
    ents = f"{REPO}/examples/macos-lab/Resources"
    exp = f"{W}/expected"  # the lab's entitlements plus application-identifier, which swbuild's console delegate adds to every executable's ad hoc signature (the plug-in gets none, 3.INIX-571)
    shutil.rmtree(W, ignore_errors=True); os.makedirs(f"{W}/logs")
    dev = f"{W}/dev"
    vp = f"{a.downloads}/xcode-27-cirrus/meta/version.plist"  # 3.INIX-388: DTXcode and DTXcodeBuild as Xcode writes them, not Swift Build's 10989 and 99T999
    xcode_version = ["--xcode-version-plist", vp] if os.path.isfile(vp) else []
    subprocess.run([sys.executable, "-I", f"{REPO}/scripts/swiftbuild/make_developer_dir.py", "--bundle", B, "--out", dev, "--standins", "--viraptor", a.viraptor, "--rcodesign", RCS,
                    "--bitcode-strip", f"{LLVM}/llvm-bitcode-strip", *xcode_version], check=True, stdout=subprocess.DEVNULL)
    os.makedirs(exp)
    for stem in ("App", "XPCService", "LoginItem", "Tool"):
        plistlib.dump({**plistlib.load(open(f"{ents}/{stem}.entitlements", "rb")), "application-identifier": "x"}, open(f"{exp}/{stem}.entitlements", "wb"))
    sys.path.insert(0, f"{REPO}/scripts/ib")
    import macnib  # noqa: E402
    # CreateUniversalBinary runs `lipo` from the search path (no Xcode toolchain here). W/bin comes before the DEVELOPER_DIR, whose lipo stand-in
    # (3.INIX-553) only copies slices and refuses `-create` (3.INIX-571: the macOS lab stopped at LabPlugIn's universal binary).
    os.makedirs(f"{W}/bin"); os.symlink(f"{LLVM}/llvm-lipo", f"{W}/bin/lipo")
    nib = f"{W}/MainMenu.nib"
    open(nib, "wb").write(macnib.compile_xib(open(f"{ents}/MainMenu.xib", encoding="utf-8").read())[0])
    swbuild_pif.write(f"{W}/p", REPO, nib, f"{B}/swift-sdk.json", HOSTBIN, f"{B}/OpenAppleMacrosServer", a.archs)
    env = {**os.environ, "XCODE_EXTRA_PLATFORM_FOLDERS": f"{dev}/Platforms", "DEVELOPER_DIR": dev, "PATH": f"{W}/bin:{dev}/usr/bin:{HOSTBIN}:{os.environ['PATH']}", "INIX_RCODESIGN": RCS,
           "INIX_BITCODE_STRIP": f"{LLVM}/llvm-bitcode-strip", "INIX_VIRAPTOR_ACTOOL": os.path.abspath(a.viraptor)}
    install_linker_probe(W, f"{B}/swift-sdk.json", env)
    log = f"{W}/logs/build.log"
    with open(log, "w") as f:
        rc = subprocess.run([a.swbuild, "build", "--target", "MacLab", "--buildParametersFile", f"{W}/p/params.json", "--derivedDataPath", f"{W}/dd", f"{W}/p/pif.json"],
                            cwd=W, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=2400).returncode
    msgs = read_log(log)
    done = [m for m in msgs if m.get("kind") == "buildCompleted"]
    problems = [] if done and done[-1].get("result") == "ok" else [f"build did not complete ok (rc {rc}): {done}"]
    products, app = f"{W}/dd/Products/Debug", f"{W}/dd/Products/Debug/MacLab.app"
    tasks = tasks_of(msgs); verify_fails = rep = None
    if not problems:
        problems += check_tasks(tasks, dev, products, lambda stem: plistlib.load(open(f"{exp}/{stem}.entitlements", "rb")))
        pairs = [f"{app}/{MACHO[n]}=" + (f"{exp}/{PRODUCTS[n][1]}.entitlements" if PRODUCTS[n][1] else "none") for n in MACHO]  # the plug-in: no entitlements blob (3.INIX-571)
        r = subprocess.run([sys.executable, "-I", f"{REPO}/scripts/swiftbuild/standins/codesign_assert.py", "--rcodesign", RCS, *pairs], capture_output=True, text=True)
        print(r.stdout, end="")
        if r.returncode: problems.append("print-signature-info assertion failed:\n" + r.stdout)
        try: rep = adhoc.verify(app, "MacLab", RCS)  # 3.INIX-167: page hashes, special slots, nested cdhashes against CodeResources, every fat slice
        except adhoc.Reject as e: problems.append(f"adhoc.py rejected the built app: {e}"); rep = None
        # verify.py (3.INIX-032): every check holds; since 3.INIX-223 it accepts the application-identifier equal to the signature's identifier that swbuild adds, and nothing else
        r = subprocess.run([sys.executable, "-I", f"{HERE}/verify.py", app, "--minos", os.environ.get("INIX_DEPLOYMENT_TARGET", "26.0"), "--sdk", "27.0", "--entitlements-dir", ents, "--require-signed"], capture_output=True, text=True, env={**os.environ, "INIX_RCODESIGN": RCS})
        fails = [l for l in r.stdout.splitlines() if l.startswith("FAIL")]
        print(r.stdout.splitlines()[-1] if r.stdout else r.stderr)
        problems += fails
        import dt_assert  # 3.INIX-390: the DT keys against the Xcode macOS oracle
        dt = dt_assert.check(plistlib.load(open(f"{app}/Contents/Info.plist", "rb")), vp if os.path.isfile(vp) else None)
        print("dt keys ok" if not dt else "dt keys FAILED: " + "; ".join(dt)); problems += dt
        verify_fails = len(fails)
        if a.gate:
            glog = f"{W}/logs/gate.log"
            with open(glog, "w") as f:
                grc = subprocess.run([a.swbuild, "build", "--target", "MacLabGate", "--buildParametersFile", f"{W}/p/params.json", "--derivedDataPath", f"{W}/dd", f"{W}/p/pif.json"],
                                     cwd=W, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=2400).returncode
            gdone = [m for m in read_log(glog) if m.get("kind") == "buildCompleted"]
            gexe = f"{products}/MacLabGate.app/Contents/MacOS/MacLabGate"
            if grc or not gdone or gdone[-1].get("result") != "ok" or not os.path.isfile(gexe): problems.append(f"MacLabGate build did not complete ok (rc {grc})")
            else:
                os.makedirs(f"{W}/gate")
                archs = a.archs.split()
                for arch in archs:
                    if len(archs) == 1:  # a thin executable (arm64 only): llvm-lipo -thin accepts only a fat file
                        shutil.copyfile(gexe, f"{W}/gate/{arch}"); os.chmod(f"{W}/gate/{arch}", 0o755); continue
                    t = subprocess.run([f"{LLVM}/llvm-lipo", "-thin", arch, gexe, "-output", f"{W}/gate/{arch}"], capture_output=True, text=True)
                    if t.returncode: problems.append(f"lipo -thin {arch} of the gate executable: {t.stderr.strip()}")
    # negative: a DEVELOPER_DIR without the stand-in must fail the CodeSign task with the explicit diagnostic (one target is enough)
    nodev = f"{W}/dev-nocodesign"
    subprocess.run([sys.executable, "-I", f"{REPO}/scripts/swiftbuild/make_developer_dir.py", "--bundle", B, "--out", nodev, "--standins", "--viraptor", a.viraptor, "--rcodesign", RCS], check=True, stdout=subprocess.DEVNULL)
    os.remove(f"{nodev}/usr/bin/codesign")
    nolog = f"{W}/logs/nocodesign.log"
    with open(nolog, "w") as f:
        nrc = subprocess.run([a.swbuild, "build", "--target", "LabXPCService", "--buildParametersFile", f"{W}/p/params.json", "--derivedDataPath", f"{W}/dd-neg", f"{W}/p/pif.json"], cwd=W,
                             env={**env, "XCODE_EXTRA_PLATFORM_FOLDERS": f"{nodev}/Platforms", "DEVELOPER_DIR": nodev, "PATH": env["PATH"].replace(dev, nodev)}, stdout=f, stderr=subprocess.STDOUT, timeout=2400).returncode
    want = f"unable to spawn process '{nodev}/usr/bin/codesign' (No such file or directory)"
    neg_ok = nrc != 0 and want in open(nolog, errors="replace").read()
    if not neg_ok: problems.append(f"negative build without the codesign stand-in (rc {nrc}) did not fail with: {want}")
    out = {"build_rc": rc, "nocodesign_rc": nrc, "negative_nocodesign": "pass" if neg_ok else "fail", "build_ok": not problems or bool(done and done[-1].get("result") == "ok"), "problems": problems, "archs": a.archs, "verify_entitlement_fails": verify_fails, "adhoc_report": rep,
           "sign_tasks": [d + " :: " + " ".join(x.replace(W, "$WORK") for x in args[:-1]) + " " + os.path.basename(args[-1]) for d, args in tasks if d.startswith("Sign ")]}
    print(json.dumps(out, indent=1))
    if a.json: json.dump(out, open(a.json, "w"), indent=1)
    return 1 if problems else 0


def self_test():
    with tempfile.TemporaryDirectory() as t:
        sdk = os.path.join(t, "test SDK")
        tools = os.path.join(sdk, "toolsets")
        os.makedirs(os.path.join(tools, "bin"))
        with open(os.path.join(sdk, "swift-sdk.json"), "w") as f:
            json.dump({"targetTriples": {"arm64-apple-macosx": {
                "toolsetPaths": ["toolsets/default.json", "toolsets/override.json"]
            }}}, f)
        with open(os.path.join(tools, "default.json"), "w") as f:
            json.dump({"linker": {"path": "unused"}}, f)
        with open(os.path.join(tools, "override.json"), "w") as f:
            json.dump({"rootPath": "bin", "linker": {"path": "ld64.lld"}}, f)
        linker = os.path.join(tools, "bin", "ld64.lld")
        with open(linker, "w") as f:
            f.write('#!/bin/sh\n[ "$1" = "--version" ] && printf "LLD 23.1.3\\n"\n')
        os.chmod(linker, 0o755)
        key = "__XCODE_BUILT_PRODUCTS_DIR_PATHS"
        env = {key: "/caller/products"}
        install_linker_probe(t, os.path.join(sdk, "swift-sdk.json"), env)
        directory, caller = env[key].split(os.pathsep)
        assert caller == "/caller/products" and os.listdir(directory) == ["ld.lld"]
        assert subprocess.check_output([os.path.join(directory, "ld.lld"), "-v"], text=True) == "LLD 23.1.3\n"

        dev, pr = f"{t}/dev", f"{t}/Products/Debug"
        ent = {s: f"{t}/{s}.xcent" for s in ("XPCService", "LoginItem", "Tool", "App", None)}
        keys = {"XPCService": ["a"], "LoginItem": ["a"], "Tool": ["a", "b"], "App": ["a", "c"], None: ["id"]}
        for s, e in ent.items(): plistlib.dump({k: True for k in keys[s]}, open(e, "wb"))
        sign = lambda rel, stem, extra=(), plug=False: (f"Sign {rel}", [f"{dev}/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", "-o", "runtime", *([] if stem is None and not plug else ["--entitlements", ent[stem]]), "--generate-entitlement-der", *extra, f"{pr}/{rel}"])
        cp = lambda rel: (f"Copy {rel}", ["builtin-copy", "-exclude", ".DS_Store", f"{pr}/{rel}", f"{pr}/MacLab.app/Contents/x"])
        good = [sign("LabXPCService.xpc", "XPCService"), sign("LabLoginItem.app", "LoginItem"), sign("LabPlugIn.bundle", None), sign("lab-helper", "Tool")] + [cp(r) for r in ("LabXPCService.xpc", "LabLoginItem.app", "LabPlugIn.bundle", "lab-helper")] + [sign("MacLab.app", "App")]
        ex = lambda stem: keys[stem]
        assert check_tasks(good, dev, pr, ex) == [], check_tasks(good, dev, pr, ex)
        def rejects(name, tasks, frag):
            r = check_tasks(tasks, dev, pr, ex)
            assert any(frag in x for x in r), (name, r)
        rejects("no runtime", [(d, [x for x in a if x not in ("-o", "runtime")]) for d, a in good[:1]] + good[1:], "no -o runtime")
        rejects("app first", [good[-1]] + good[:-1], "not signed last")
        rejects("missing nested sign", good[1:], "cover")
        rejects("wrong entitlements", [(d, [ent["App"] if x == ent["XPCService"] else x for x in a]) for d, a in good[:1]] + good[1:], "entitlements")
        rejects("app entitlements on plug-in", good[:2] + [sign("LabPlugIn.bundle", "App")] + good[3:], "entitlements")
        rejects("entitlements on the plug-in", good[:2] + [sign("LabPlugIn.bundle", None, plug=True)] + good[3:], "non-executable")  # 3.INIX-571
        rejects("no entitlements file", [("Sign LabXPCService.xpc", [x for x in good[0][1] if x not in ("--entitlements", ent["XPCService"])])] + good[1:], "not one existing file")
        rejects("real codesign", [("Sign LabXPCService.xpc", ["/usr/bin/codesign", *good[0][1][1:]])] + good[1:], "not the stand-in")
        rejects("copy after app", good[:4] + good[8:] + good[4:8], "copied after")
        rejects("no der", [(d, [x for x in a if x != "--generate-entitlement-der"]) for d, a in good[:1]] + good[1:], "no --generate-entitlement-der")
        # log reading: only taskStarted messages with a command line, last command line, shell escapes undone
        log = f"{t}/l"
        open(log, "w").write("noise\n" + json.dumps({"kind": "taskStarted", "executionDescription": "Sign A", "commandLineDisplayString": "    cd /x\n    /d/codesign --timestamp\\=none /p/A\n"}) + "\n" + json.dumps({"kind": "other"}) + "\n")
        assert tasks_of(read_log(log)) == [("Sign A", ["/d/codesign", "--timestamp=none", "/p/A"])]
        # stand-ins that Swift Build runs for a macOS app (patch 0008)
        sd = os.path.join(HERE, "..", "swiftbuild", "standins")
        run = lambda tool, *x: subprocess.run([sys.executable, "-I", f"{sd}/{tool}.py", *x], capture_output=True, text=True)
        os.makedirs(f"{t}/B.app")  # embeddedBinaryValidationUtility is covered by standins/selftest.py
        assert run("lsregister", "-f", "-R", "-trusted", f"{t}/B.app").returncode == 0
        assert run("lsregister", "-f", "-R", "-trusted", f"{t}/missing.app").returncode and run("lsregister", "-u", f"{t}/B.app").returncode
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    else: sys.exit(main(sys.argv[1:]))
