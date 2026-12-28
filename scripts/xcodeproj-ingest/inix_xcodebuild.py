#!/usr/bin/env python3
"""10.INIX-742, 10.INIX-743: `xcodebuild` for a repository's own .xcodeproj on Linux: the consumer entry's `inix-xcodebuild` (docs/consumer-ci.md).

  inix-xcodebuild -project P.xcodeproj|-workspace W.xcworkspace -scheme S [-configuration C] -destination D [-derivedDataPath DD] [-archivePath A.xcarchive]
                  [-only-testing:TARGET] [-test-timeout SECONDS] [KEY=VALUE ...] ACTION...

The arguments are xcodebuild's, so a Mac job's command line carries over. ACTION is one or more of:
  build    the scheme's launch target (scripts/xcodeproj-ingest/build_project.py, Swift Build on Linux)
  test     each unit-test or UI-test target selected by the scheme (or -only-testing:TARGET), for an iOS Simulator or macOS destination. The build
           request carries the destination's device keys (TARGET_DEVICE_*, ASSETCATALOG_FILTER_FOR_*, BUILD_ACTIVE_RESOURCES_ONLY) as Xcode's does
           (10.INIX-849, Mac run 43694394691); the actool stand-in accepts the filter options but does not thin. An app-hosted
           bundle (TEST_HOST, built into HOST.app/PlugIns) runs inside its host app in the iOS simulator runtime under dxrun: `sim-launch --until-exit`
           starts the host with the platform's libXCTestBundleInject.dylib and an XCTestConfiguration file (written by `xcconfig`, 10.INIX-662),
           as `xcodebuild test` starts it on the Mac without testmanagerd. An unhosted bundle runs under sim-xctest or macOS xctest. iOS UI tests use
           XCTRunner and testmanagerd. AppKit tests use the macOS host's WindowServer session.
  archive  the scheme's archive configuration (default Release) for a generic/platform=iOS destination with CODE_SIGNING_ALLOWED=NO: Swift Build's
           install action (DSTROOT, strip, dSYM), then A.xcarchive laid out as Xcode 27.1 lays it out (scripts/xcodeproj-ingest/oracle742.sh, run
           43195061378): Info.plist, Products/Applications/APP.app, dSYMs/APP.app.dSYM. The app is unsigned, as Xcode leaves it.
Destinations: platform=iOS Simulator[,...] and generic/platform=iOS Simulator (ios-simulator), generic/platform=iOS (ios); 10.INIX-746: platform=macOS[,arch=arm64] and
  generic/platform=macOS for build and test (a macOS app, arm64; archive refuses it). `-scheme NAME` names a target when the project has no shared scheme of that name. KEY=VALUE are build setting
overrides, as with xcodebuild. TEST_RUNNER_NAME=value in the environment reaches the tests as NAME=value, as with xcodebuild.
Prints `** BUILD|TEST|ARCHIVE SUCCEEDED **` or `** ... FAILED **`; exit 0, or 65 as xcodebuild (64 for a usage error).

Tools come from the consumer entry (components: swift dxrun xcodeproj): INIX_SWBUILD, INIX_SWIFT_BUILD, INIX_SWIFT_BIN, INIX_DEVELOPER_DIR, INIX_XCODEPROJ_SDKS,
INIX_RCODESIGN, INIX_LLVM_BIN, INIX_VIRAPTOR_ACTOOL, INIX_XCODE_VERSION_PLIST, INIX_PYDEPS (numpy for the app icon); for test also the dxrun commands and frameworks for the destination. The project is the caller's own: in a pod with no bubblewrap the build runs unsandboxed (INIX_SANDBOX_NONE=consumer), as `swift build` does.
"""
import datetime, json, os, plistlib, re, shutil, struct, subprocess, sys, uuid

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
FAILED = 65
SCAN_DEPTH = 5  # levels below the SDK bundle and the developer folder that are searched for links (the simulator runtime's sit 4-6 down)
CPU = {0x0100000C: "arm64", 0x0200000C: "arm64_32", 0x01000007: "x86_64", 0x0000000C: "armv7"}


def say(*a): print(*a, flush=True)


def usage(msg):
    sys.stderr.write("inix-xcodebuild: error: %s\n%s\n" % (msg, __doc__.split("\n\n")[1])); sys.exit(64)


def parse(argv):
    a = {"settings": [], "actions": [], "only": []}
    i = 0
    while i < len(argv):
        x = argv[i]
        if x in ("-project", "-scheme", "-configuration", "-destination", "-derivedDataPath", "-archivePath", "-test-timeout", "-workspace"):
            if i + 1 >= len(argv): usage(x + " needs a value")
            a[x[1:]] = argv[i + 1]; i += 2; continue
        if x.startswith("-only-testing:"): a["only"].append(x.split(":", 1)[1].split("/")[0])
        elif x in ("-quiet", "-showBuildTimingSummary", "-skipPackagePluginValidation", "-skipMacroValidation"): pass
        # 10.INIX-754: package versions come only from the committed Package.resolved here in any case (sandboxed_build.package_pif fetches
        # its pins and refuses remote packages without one), which is what this flag asks of xcodebuild (a consumer's tools/ci/ios-build.sh)
        elif x == "-onlyUsePackageVersionsFromResolvedFile": pass
        elif x == "-list": a["list"] = True
        elif x.startswith("-"): usage("option %s is not supported here" % x)
        elif re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", x): a["settings"].append(x)
        elif x in ("build", "test", "archive"): a["actions"].append(x)
        else: usage("unknown action %r (supported: build, test, archive)" % x)
        i += 1
    if "workspace" in a:
        # 10.INIX-794: the workspace is the container (build_project.py and ingest read an .xcworkspace and every project it lists, Pods.xcodeproj too)
        if "project" in a: usage("give -project or -workspace, not both")
        if a.get("list"): usage("-list with -workspace is not served; give -project")
        a["project"] = a["workspace"]
    for k in (("project",) if a.get("list") else ("project", "scheme")):
        if k not in a: usage("-%s is required" % k)
    if not a["actions"]: a["actions"] = ["build"]
    if "test-timeout" in a and not re.fullmatch("[1-9][0-9]*", a["test-timeout"]):
        usage("-test-timeout needs a positive number of seconds")
    return a


def platform_of(dest, action):
    d = dest or ""
    if re.match(r"^(generic/)?platform=iOS Simulator(,|$)", d): return "ios-simulator"
    if d == "generic/platform=iOS": return "ios"
    if re.match(r"^(generic/)?platform=macOS(,|$)", d):  # 10.INIX-746: arm64 (the Mac runner's host architecture)
        keys = dict(kv.split("=", 1) for kv in d.replace("generic/", "", 1).split(",") if "=" in kv)
        if "variant" in keys: usage("destination %r: variant=%s is not supported (Mac Catalyst is not built here)" % (dest, keys["variant"]))
        if keys.get("arch", "arm64") != "arm64": usage("destination %r: only arch=arm64 is built for macOS" % dest)
        return "macos"
    if not d and action == "archive": return "ios"
    usage("destination %r is not supported (use 'platform=iOS Simulator,...', 'generic/platform=iOS Simulator', 'generic/platform=iOS' or 'platform=macOS')" % dest)


def tools():
    e = os.environ
    need = {"swbuild": "INIX_SWBUILD", "swift_build": "INIX_SWIFT_BUILD", "host_swift_bin": "INIX_SWIFT_BIN", "developer_dir": "INIX_DEVELOPER_DIR",
            "sdks": "INIX_XCODEPROJ_SDKS", "rcodesign": "INIX_RCODESIGN", "llvm_bin": "INIX_LLVM_BIN", "viraptor_actool": "INIX_VIRAPTOR_ACTOOL",
            "xcode_version_plist": "INIX_XCODE_VERSION_PLIST"}
    t = {k: e.get(v) for k, v in need.items()}
    miss = [need[k] for k, v in t.items() if not v]
    if miss:
        sys.stderr.write("inix-xcodebuild: %s not set (components: swift dxrun xcodeproj of DynacomSolutions/iNIX/.github/actions/setup)\n" % ", ".join(miss)); sys.exit(64)
    # 10.INIX-742: real paths. The setup's folders are links into the node caches (10.INIX-800); the sandbox binds the link targets, so a tool
    # named through a link (INIX_SWIFT_BIN under xcode-inputs/downloads) would not be found inside it
    return {k: os.path.realpath(v) for k, v in t.items()}


def works(argv):
    return bool(shutil.which(argv[0])) and subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def sandbox_env():
    """No bubblewrap in a pod (no user namespaces) and no systemd user manager: the consumer's own project builds in its own pod, as `swift build` does."""
    env = dict(os.environ)
    # mo-v3vqcw: with /proc and /dev, as sandbox.sh mounts them: a rootless container can allow the namespaces and refuse a new /proc
    if not works(["bwrap", "--unshare-all", "--die-with-parent", "--ro-bind", "/", "/", "--proc", "/proc", "--dev", "/dev", "--overlay-src", "/usr/libexec", "--tmp-overlay", "/usr/libexec", "true"]):
        env["INIX_SANDBOX_NONE"] = "consumer"
        sys.stderr.write("inix-xcodebuild: warning: bubblewrap cannot start here, so the scripts of this project run without a sandbox, with your files and network. Build only projects you trust.\n")
    if not works(["systemd-run", "--user", "--scope", "-q", "true"]):
        env["PATH"] = os.path.join(REPO, "scripts", "ci", "shims") + ":" + env.get("PATH", "")
    return env


def sandbox_binds(t, depth=SCAN_DEPTH):
    """The folders build_project.py binds read-only into the sandbox (--ro), in order: the tools' folders and what the links in the SDK bundle and
    the developer folder reach (checked without bubblewrap by --self-test)."""
    binds = []
    ro = {os.path.dirname(t["swbuild"]), os.path.dirname(os.path.realpath(t["swbuild"])), os.path.dirname(t["rcodesign"]), os.path.dirname(t["viraptor_actool"]),
          os.path.dirname(t["xcode_version_plist"]), os.path.realpath(t["sdks"]), t["llvm_bin"], os.path.dirname(t["host_swift_bin"].rstrip("/"))}
    ro |= {os.path.realpath(x) for x in (os.environ.get("INIX_XCODEPROJ_RO") or "").split(":") if x}
    if os.environ.get("INIX_PYDEPS"): ro.add(os.path.realpath(os.environ["INIX_PYDEPS"]))  # numpy for the stand-ins (app icon scaling)
    # what the links in the SDK bundle and the developer folder reach (the simulator runtime's links sit up to 6 levels down). 10.INIX-742: a link's
    # target can itself go through a link (the setup's xcode-inputs/downloads points into the node cache, 10.INIX-800); such a link folder is bound
    # at its own path as well (bwrap mounts the real folder there), else the target is not found inside the sandbox
    lit = set()
    for top in (t["sdks"], t["developer_dir"]):
        for root, dirs, files in os.walk(top):
            if root.count(os.sep) - top.rstrip(os.sep).count(os.sep) > depth: dirs[:] = []; continue
            for n in dirs + files:
                q = os.path.join(root, n)
                if not (os.path.islink(q) and os.path.exists(q)): continue
                ro.add(os.path.dirname(os.path.realpath(q)))
                tgt = os.path.normpath(os.path.join(root, os.readlink(q))); c = os.sep
                for part in tgt.strip(os.sep).split(os.sep)[:-1]:
                    c = os.path.join(c, part)
                    if os.path.islink(c): lit.add(c); break
    ro = {os.path.realpath(r) for r in ro}
    for r in sorted(ro):  # a folder inside another one is bound with it (bwrap cannot bind over a link inside a bound folder)
        if not any(r != o and r.startswith(o + "/") for o in ro): binds.append(r)
    for r in sorted(lit):  # a link folder outside every bound folder, at its own path
        if not any(r.startswith(o + "/") for o in ro): binds.append(r)
    return binds


# 10.INIX-839: the overrides Xcode synthesizes into its build request (XCBuildData/*.xcbuilddata/build-request.json, "synthesized" table) for
# `xcodebuild build` (schemeCommand launch), `build-for-testing` and `test` (schemeCommand test) and `archive` (schemeCommand archive): Mac
# oracles scripts/darwinuser/oracle839b.sh (run 43692972821), oracle839c.sh (run 43693539274) and oracle839d.sh (run 43694394691, a fixture
# copy with one XCTest target), Xcode 27.0. They select Swift Build's XOJIT preview style, which with ENABLE_DEBUG_DYLIB (Debug) splits an app
# into the stub executor, <App>.debug.dylib and __preview.dylib. inix-xcodebuild has no build-for-testing action; one added later passes them too.
# test's request also carries the run destination's device keys (TARGET_DEVICE_*, ASSETCATALOG_FILTER_FOR_*, BUILD_ACTIVE_RESOURCES_ONLY): device_keys()
# adds them for test only (10.INIX-849, run 43694394691); build and archive have none. The actool stand-in (scripts/swiftbuild/standins/actool.py)
# accepts the --filter-for-* options but does not thin, so only the request equals Xcode's.
XCODE_SYNTHESIZED = ("ENABLE_PREVIEWS=NO", "ENABLE_XOJIT_PREVIEWS=YES")


def synthesized_for(t, platform):
    """XCODE_SYNTHESIZED, except that a macOS build whose developer folder lacks the stub executor libraries of the debug-dylib split (10.INIX-746):
    Xcode splits a Debug app into <App>, <App>.debug.dylib and __preview.dylib, and links libPreviewsJITStubExecutor.a from MacOSX.platform/Developer/usr/lib.
    The pinned Xcode inputs have it for the iOS Simulator only (the simulator runtime's Developer folder), not for macOS. Without it the Debug build is one
    executable, as Release is; the product differs from the Mac's by those two files. Xcode passes ENABLE_PREVIEWS=NO on any command-line build, so only
    ENABLE_XOJIT_PREVIEWS=YES is left out then. 10.INIX-794: the same for an iOS device build (iPhoneOS.platform), which the pinned inputs do not hold
    either (a CocoaPods workspace Debug build stopped at ConstructStubExecutorLinkFileList: "Build input files cannot be found").
    10.INIX-830: the iOS Simulator too. Its library comes from the simulator runtime's Developer folder (INIX_SIM_DEVELOPER, passed to
    make_developer_dir.py as --platform-developer), which a job with `simulator: false` does not have: Swift Build then stopped at the same
    task for libPreviewsJITStubExecutor.a and libPreviewsJITStubExecutor_no_swift_entry_point.a. With the runtime both keys stay, as Xcode's."""
    folder = {"macos": "MacOSX.platform", "ios": "iPhoneOS.platform", "ios-simulator": "iPhoneSimulator.platform"}.get(platform)
    lib = folder and os.path.join(t["developer_dir"], "Platforms", folder, "Developer", "usr", "lib", "libPreviewsJITStubExecutor.a")
    return XCODE_SYNTHESIZED if not lib or os.path.exists(lib) else tuple(k for k in XCODE_SYNTHESIZED if not k.startswith("ENABLE_XOJIT_PREVIEWS="))


def build(t, a, work, platform, scheme=None, target=None, configuration=None, action="build", settings=(), launch_check="off", synthesized=()):
    """build_project.py for one scheme or target; its result (xcodeproj-build-v1). synthesized: Xcode's build request overrides, put before the
    command line's KEY=VALUE words, which win over them as in Xcode (a later --setting replaces an earlier one in to_pif.py)."""
    out = os.path.join(work, "result.json")
    argv = [sys.executable, "-I", os.path.join(HERE, "build_project.py"), "--project", os.path.abspath(a["project"]), "--platform", platform, "--work", work,
            "--sdks", t["sdks"], "--pkgs", os.path.join(work, "pkgs"), "--out", out, "--launch-check", launch_check, "--action", action,
            "--swbuild", t["swbuild"], "--developer-dir", t["developer_dir"], "--host-swift-bin", t["host_swift_bin"], "--swift-build", t["swift_build"],
            "--rcodesign", t["rcodesign"], "--bitcode-strip", os.path.join(t["llvm_bin"], "llvm-bitcode-strip"), "--viraptor-actool", t["viraptor_actool"],
            "--xcode-version-plist", t["xcode_version_plist"]]
    for r in sandbox_binds(t): argv += ["--ro", r]
    argv += ["--scheme", scheme] if scheme else ["--target", target]
    if configuration: argv += ["--configuration", configuration]
    for kv in list(synthesized) + list(a["settings"]) + list(settings): argv += ["--setting", kv]
    os.makedirs(work, exist_ok=True)
    r = subprocess.run(argv, cwd="/", env=sandbox_env())
    try: res = json.load(open(out))
    except (OSError, ValueError): res = {"status": "failed", "reason": "build_project.py wrote no result (rc %d)" % r.returncode}
    if r.returncode and res.get("status") == "built":
        res = {"status": "failed", "reason": "build_project.py exited with status %s" % r.returncode}
    if res.get("status") != "built":
        sys.stderr.write("inix-xcodebuild: %s %s: %s\n" % (res.get("status"), res.get("stage", ""), res.get("reason") or "; ".join(res.get("errors") or [])))
        log = os.path.join(work, "build.log")
        if os.path.exists(log): sys.stderr.write("inix-xcodebuild: Swift Build log: %s\n" % log)
    return res


def scheme_of(a):
    import ingest
    plan = ingest.ingest(os.path.abspath(a["project"]))
    for p in plan["projects"]:
        for s in p["schemes"]:
            if s["name"] == a["scheme"] and s["shared"]: return p, s
    auto = ingest.autocreated_scheme(plan, a["scheme"])  # 10.INIX-746: the scheme Xcode creates for a target when the project has no shared scheme of that name
    if auto: return auto
    usage("no shared scheme %r in %s" % (a["scheme"], a["project"]))


UNIT_TEST = "com.apple.product-type.bundle.unit-test"
UI_TEST = "com.apple.product-type.bundle.ui-testing"


def testables(proj, sch, only):
    types = {t["name"]: t.get("product_type") for t in proj["targets"]}
    entries = sch.get("testables")
    if entries is None:
        entries = [e["target"] for e in sch["build_entries"] if "testing" in e["for"]]
    got = list(dict.fromkeys(name for name in entries if types.get(name) in (UNIT_TEST, UI_TEST)))
    if only:
        bad = [x for x in only if x not in got]
        if bad: usage("-only-testing: %s is not a test target of scheme %s (it has: %s)" % (", ".join(bad), sch["name"], ", ".join(got) or "none"))
        got = [x for x in got if x in only]
    return got


def runner_env():
    """TEST_RUNNER_NAME=value of the caller's environment reaches the tests as NAME=value, as with xcodebuild."""
    return ["%s=%s" % (k[12:], v) for k, v in sorted(os.environ.items()) if k.startswith("TEST_RUNNER_") and len(k) > 12]


def sim_tools():
    """The setup action and image wrapper prepare these commands for simulator tests."""
    miss = [x for x in ("sim-run", "sim-launch", "sim-xctest") if not shutil.which(x)]
    if miss: usage("test needs %s on PATH (component dxrun of .github/actions/setup); this installation can only build and archive" % ", ".join(miss))


def test_tools(platform):
    if platform == "ios-simulator":
        sim_tools()
    elif platform == "macos":
        miss = [x for x in ("INIX_DARWIN_RUN", "INIX_XCTEST", "DXROOT") if not os.environ.get(x)]
        if miss: usage("macOS test needs %s (component dxrun of .github/actions/setup)" % ", ".join(miss))
    else:
        usage("test needs an iOS Simulator or macOS destination")


def ui_host(proj, target, cfg, overrides, bundle, platform):
    """TEST_TARGET_NAME names a target, not necessarily the product on disk."""
    from sandboxed_build import product_names
    def settings(t):
        by_sdk = t["resolved"][cfg]
        entry = by_sdk.get("macosx") if platform == "macos" else by_sdk.get("iphonesimulator") or by_sdk.get("iphoneos")
        return (entry or {}).get("settings", {})
    name = overrides.get("TEST_TARGET_NAME", settings(target).get("TEST_TARGET_NAME"))
    apps = [t for t in proj["targets"] if t["product_type"] == "com.apple.product-type.application"
            and (t["name"] == name if name else t["name"] in target["dependencies"])]
    if len(apps) != 1:
        usage("%s needs an unambiguous TEST_TARGET_NAME application" % target["name"])
    app = apps[0]
    for product in product_names(settings(app), overrides, app["name"], app["product_type"]):
        path = os.path.join(os.path.dirname(bundle), product)
        if os.path.basename(product) == product and os.path.isdir(path): return path
    sys.stderr.write("inix-xcodebuild: %s did not build its target app %s alongside %s\n" % (target["name"], app["name"], bundle))
    return None


def run_tests(t, a, proj, sch, dd):
    platform = platform_of(a.get("destination"), "test")
    cfg = a.get("configuration") or sch["configurations"].get("TestAction") or "Debug"
    names = testables(proj, sch, a["only"])
    if not names: say("inix-xcodebuild: scheme %s has no test targets to run" % sch["name"]); return False
    synthesized = synthesized_for(t, platform) if platform == "macos" else XCODE_SYNTHESIZED
    if platform == "ios-simulator":
        # The build request, the host and XCTRunner must all refer to the same simulator.
        dev = sim_device(a.get("destination")) or os.environ.get("INIX_SIM_DEVICE") or DEFAULT_DEVICE
        udid = destination_udid(a.get("destination"))
        keys = device_keys(dev, udid)
        if keys is None: return False
        kv = dict(k.split("=", 1) for k in keys)
        say("inix-xcodebuild: test destination: %s (%s), iOS %s, %s" % (dev, kv["TARGET_DEVICE_MODEL"], kv["TARGET_DEVICE_OS_VERSION"], udid))
        synthesized += tuple(keys)
    timeout = a.get("test-timeout") or "1800"
    ok = True
    for name in names:
        target = next(t for t in proj["targets"] if t["name"] == name)
        ui = target["product_type"] == UI_TEST
        work = os.path.join(dd, "test-" + name)
        # Stage the simulator runner ourselves (Swift Build would call Darwin strip).
        # On macOS we use xctest and an AppKit channel to the target process.
        settings = ["USES_XCTRUNNER=NO"] if ui else []
        res = build(t, a, work, platform, target=name, configuration=cfg, synthesized=synthesized, settings=settings)
        if res.get("status") != "built": return False
        xt = res["product"]
        parent = os.path.dirname(xt)
        host = os.path.dirname(parent) if os.path.basename(parent) == "PlugIns" else None
        common = ["--xctest", xt, "--work", work, "--timeout", timeout]
        if ui:
            overrides = dict(kv.split("=", 1) for kv in a["settings"])
            app = ui_host(proj, target, cfg, overrides, xt, platform)
            if not app: return False
        if platform == "macos":
            cmd = [sys.executable, "-I", os.path.join(REPO, "scripts", "darwinuser", "macxctest.py"), *common]
            if ui:
                cmd += ["--target-app", app]
            elif host and os.path.basename(host) == "Contents":
                cmd += ["--host-app", os.path.dirname(host)]
            rc = subprocess.run(cmd).returncode
        elif ui:
            cmd = [sys.executable, "-I", os.path.join(REPO, "scripts", "darwinuser", "xcuitest_run.py"), *common,
                   "--host-app", app, "--springboard", "--device", dev, "--udid", udid]
            env = dict(os.environ)
            env.update(("SIMCTL_CHILD_" + k, v) for k, v in (x.split("=", 1) for x in runner_env()))
            rc = subprocess.run(cmd, env=env).returncode
        elif host and host.endswith(".app"):
            rc = hosted(xt, host, name, timeout, dd, dev, udid)
        else:
            rc = subprocess.run(["sim-xctest", timeout, xt], env=dict(os.environ, SIM_EXTRA_ENV=" ".join(runner_env()))).returncode
        ok = ok and rc == 0
    return ok


def hosted(xt, host, name, timeout, dd, dev, udid):
    """An app-hosted bundle: write its XCTestConfiguration with xcconfig (under sim-run), then start the host with the inject library (sim-launch)."""
    sd = os.environ.get("INIX_SIM_DEVELOPER"); xc = os.environ.get("INIX_XCCONFIG")
    if not sd or not xc: sys.stderr.write("inix-xcodebuild: INIX_SIM_DEVELOPER and INIX_XCCONFIG are needed for app-hosted tests (components: swift dxrun xcodeproj)\n"); return 1
    cfg = os.path.join(dd, "test-" + name, "%s-%s.xctestconfiguration" % (name, uuid.uuid4().hex[:8]))
    module = re.sub(r"[^A-Za-z0-9_]", "_", name)
    fw = "DYLD_FRAMEWORK_PATH=%s/Library/Frameworks:%s/Library/PrivateFrameworks DYLD_LIBRARY_PATH=%s/usr/lib" % (sd, sd, sd)
    r = subprocess.run(["sim-run", "300", xc, "make", cfg, xt, module], env=dict(os.environ, SIM_EXTRA_ENV=fw), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode or not os.path.isfile(cfg): sys.stderr.write("inix-xcodebuild: xcconfig make: rc %d\n%s\n" % (r.returncode, r.stdout[-2000:])); return 1
    env = dict(os.environ)
    # what xcodebuild gives a hosted test's host on the Mac (docs/research/artifacts/inix-662/oracle-run2.txt, HOST ENVIRONMENT), with the configuration file
    # in place of testmanagerd (10.INIX-662)
    child = {"DYLD_INSERT_LIBRARIES": sd + "/usr/lib/libXCTestBundleInject.dylib", "XCTestBundleInjectPath": sd + "/usr/lib/libXCTestBundleInject.dylib",
             "XCInjectBundleInto": "unused", "XCTestBundlePath": "PlugIns/" + os.path.basename(xt), "XCTestConfigurationFilePath": cfg,
             "NSUnbufferedIO": "YES"}  # no XCTestSessionIdentifier: with one, XCTest connects to an IDE (testmanagerd) instead of reading the file
    for kv in runner_env():
        k, v = kv.split("=", 1); child[k] = v
    for k, v in child.items(): env["SIMCTL_CHILD_" + k] = v
    say("inix-xcodebuild: running %s in %s (iOS simulator runtime, dxrun)" % (os.path.basename(xt), os.path.basename(host)))
    return subprocess.run(["sim-launch", "--until-exit", "--timeout", str(timeout), "--device", dev, "--udid", udid, host], env=env).returncode


DEFAULT_DEVICE = "iPhone 17 Pro"  # must equal DEFAULT_DEVICE in scripts/darwinuser/simlaunch.py: the device sim-launch runs when given none


def destination_udid(dest):
    """10.INIX-849: the UDID of the test run's simulator, upper case: an id=UUID part of the destination (Xcode names that simulator), else a new one."""
    m = re.search(r"(?:^|,)id=([^,]+)", dest or "")
    if m:
        try: return str(uuid.UUID(m.group(1).strip())).upper()
        except ValueError: usage("destination id %r is not a UUID" % m.group(1))
    return str(uuid.uuid4()).upper()


def device_keys(dev, udid):
    """10.INIX-849: the run destination's device keys in the build request of `xcodebuild test` (Mac run 43694394691, Xcode 27.0), as KEY=VALUE words
    in sorted key order: the model identifier from the catalogue (INIX_SIM_CATALOGUE, else sim-launch's own) and the OS version from the runtime's
    SystemVersion.plist ($SIMROOT). None, with a message on stderr, when one is missing: the test action then fails; no key is left out."""
    try:
        catalogue = os.environ.get("INIX_SIM_CATALOGUE") or os.path.join(REPO, "scripts", "darwinuser", "coresim_catalogue.json")
        with open(catalogue) as f:
            cat = json.load(f)
        model = next(x["modelIdentifier"] for x in cat["devicetypes"] if x.get("inix") and dev in (x["name"], x.get("identifier")))
    except (OSError, ValueError, KeyError, StopIteration):
        sys.stderr.write("inix-xcodebuild: no model identifier for device type %r in the simulator catalogue (INIX_SIM_CATALOGUE)\n" % dev); return None
    simroot = os.environ.get("SIMROOT")
    try:
        with open(os.path.join(simroot or "", "System", "Library", "CoreServices", "SystemVersion.plist"), "rb") as f:
            ver = plistlib.load(f)["ProductVersion"]
    except (OSError, ValueError, KeyError, plistlib.InvalidFileException):
        sys.stderr.write("inix-xcodebuild: SIMROOT (%s) has no System/Library/CoreServices/SystemVersion.plist with a ProductVersion; the test destination's OS version is unknown\n" % simroot); return None
    kv = {"ASSETCATALOG_FILTER_FOR_DEVICE_MODEL": model, "ASSETCATALOG_FILTER_FOR_DEVICE_OS_VERSION": ver, "ASSETCATALOG_FILTER_FOR_THINNING_DEVICE_CONFIGURATION": model,
          "BUILD_ACTIVE_RESOURCES_ONLY": "YES", "TARGET_DEVICE_IDENTIFIER": udid, "TARGET_DEVICE_MODEL": model, "TARGET_DEVICE_OS_VERSION": ver,
          "TARGET_DEVICE_PLATFORM_NAME": "iphonesimulator"}
    return ["%s=%s" % (k, kv[k]) for k in sorted(kv)]


def sim_device(dest):
    """10.INIX-754: the device type a 'platform=iOS Simulator,name=NAME' destination names, when sim-launch has a Mac-captured spawn environment
    for it (coresim_catalogue.json "inix": iPhone 17 Pro, iPad Pro (12.9-inch) (4th generation)); else None, and sim-launch's default (iPhone 17 Pro),
    as before. A name without one is reported, not refused: Xcode would pick that simulator, sim-launch can only start the captured ones."""
    m = re.search(r"(?:^|,)name=([^,]+)", dest or "")
    if not m: return None
    name = m.group(1).strip()
    try:
        with open(os.environ.get("INIX_SIM_CATALOGUE") or "") as f:
            cat = json.load(f)
        known = [t["name"] for t in cat["devicetypes"] if t.get("inix")]
    except (OSError, ValueError, KeyError): return None
    if name in known: return name
    say("inix-xcodebuild: destination name %r has no captured device type; the test host runs as iPhone 17 Pro, sim-launch's default (supported: %s)" % (name, ", ".join(known)))
    return None


def archs(exe):
    b = open(exe, "rb").read(4096)
    if struct.unpack_from("<I", b)[0] in (0xFEEDFACF, 0xFEEDFACE): return [CPU.get(struct.unpack_from("<I", b, 4)[0], "unknown")]
    m = struct.unpack_from(">I", b)[0]
    if m in (0xCAFEBABE, 0xCAFEBABF):
        w = 32 if m == 0xCAFEBABF else 20
        return [CPU.get(struct.unpack_from(">I", b, 8 + i * w)[0], "unknown") for i in range(struct.unpack_from(">I", b, 4)[0])]
    return []


def archive(t, a, proj, sch, dd):
    if platform_of(a.get("destination"), "archive") != "ios": usage("archive needs -destination generic/platform=iOS")
    if "CODE_SIGNING_ALLOWED=NO" not in a["settings"]:
        usage("archive is done unsigned only (CODE_SIGNING_ALLOWED=NO, as measured on the Mac); sign and export with .github/workflows/apple-distribute.yml")
    if "archivePath" not in a: usage("archive needs -archivePath")
    cfg = a.get("configuration") or sch["configurations"].get("ArchiveAction") or "Release"
    # under the build's derived data folder WORK/dd, the one folder Swift Build may write in its sandbox (swbuild_sandboxed.sh)
    s = sch["name"]; inter = os.path.join(dd, "archive", "dd", "Build", "Intermediates.noindex", "ArchiveIntermediates", s)
    dst = os.path.join(inter, "InstallationBuildProductsLocation"); sym = os.path.join(inter, "BuildProductsPath")
    res = build(t, a, os.path.join(dd, "archive"), "ios", scheme=s, configuration=cfg, action="install", launch_check="warn", synthesized=XCODE_SYNTHESIZED,
                settings=["CHMOD=" + os.path.join(HERE, "chmod_rh.sh"), "DSTROOT=" + dst, "OBJROOT=" + os.path.join(inter, "IntermediateBuildFilesPath"), "SYMROOT=" + sym,
                          "SHARED_PRECOMPS_DIR=" + os.path.join(inter, "PrecompiledHeaders")])
    if res.get("status") != "built": return False
    app = res["product"]
    out = os.path.abspath(a["archivePath"]); shutil.rmtree(out, ignore_errors=True)
    apps = os.path.join(out, "Products", "Applications"); os.makedirs(apps)
    shutil.copytree(app, os.path.join(apps, os.path.basename(app)), symlinks=True)
    os.makedirs(os.path.join(out, "dSYMs"))
    bp = os.path.join(sym, cfg + "-iphoneos")
    for d in sorted(os.listdir(bp)) if os.path.isdir(bp) else []:
        if d.endswith(".dSYM"): shutil.copytree(os.path.join(bp, d), os.path.join(out, "dSYMs", d), symlinks=True)
    info = plistlib.load(open(os.path.join(app, "Info.plist"), "rb"))
    props = {"ApplicationPath": "Applications/" + os.path.basename(app), "Architectures": archs(os.path.join(app, info["CFBundleExecutable"])),
             "CFBundleIdentifier": info["CFBundleIdentifier"], "CFBundleShortVersionString": info.get("CFBundleShortVersionString", ""),
             "CFBundleVersion": info.get("CFBundleVersion", ""), "SigningIdentity": "", "Team": ""}
    now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0, tzinfo=None)
    with open(os.path.join(out, "Info.plist"), "wb") as f:
        plistlib.dump({"ApplicationProperties": props, "ArchiveVersion": 2, "CreationDate": now, "Name": s, "SchemeName": s}, f, fmt=plistlib.FMT_XML)
    say("inix-xcodebuild: archived %s to %s" % (os.path.basename(app), out))
    return True


def visible(p, binds, hops=0):
    """Whether path P resolves inside the sandbox that binds BINDS read-only (bwrap --ro-bind B B: the real folder of B appears at B itself),
    following links inside it as the sandbox would."""
    p = os.path.normpath(p)
    under = [b for b in binds if p == b or p.startswith(b.rstrip(os.sep) + os.sep)]
    if not under or hops > 40: return False
    b = max(under, key=len); host = os.path.realpath(b); sbx = b
    for c in [x for x in p[len(b):].split(os.sep) if x]:
        hc = os.path.join(host, c); sbx = os.path.join(sbx, c)
        if os.path.islink(hc):
            return visible(os.path.join(os.path.dirname(sbx), os.readlink(hc)) + p[len(sbx):], binds, hops + 1)
        if not os.path.exists(hc): return False
        host = hc
    return True


def self_test():
    """10.INIX-742: the bind list covers what a build inside the sandbox opens, without bubblewrap (CI pods have none, so a wrong bind list only
    fails on a runner where bubblewrap starts). A tree laid out as the setup action lays it out: xcode-inputs/downloads is a link into the node
    cache (10.INIX-800); tools are named through it; the SDK bundle and the developer folder have links 2 to 6 levels down whose targets go
    through it. Every tool path and every link (searched deeper than sandbox_binds searches) must resolve inside the sandbox."""
    import tempfile
    with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR") or None) as w:
        w = os.path.realpath(w); dl = os.path.join(w, "cache", "xcode", "k", "downloads"); home = os.path.join(w, "home")
        def touch(p, x=False):
            os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").close()
            if x: os.chmod(p, 0o755)
        def link(target, at):
            os.makedirs(os.path.dirname(at), exist_ok=True); os.symlink(target, at)
        for f in ("swift/usr/bin/swiftc", "llvm/bin/llvm-bitcode-strip", "llvm/bin/clang", "rcodesign/rcodesign", "xcode/meta/version.plist",
                  "xcode/sdks/iPhoneSimulator.sdk/SDKSettings.json", "xcode/sdks/iPhoneOS.sdk/SDKSettings.json",
                  "simruntime/RuntimeRoot/Developer/Library/Frameworks/XCTest.framework/XCTest", "openapplemacros/OpenAppleMacrosServer"):
            touch(os.path.join(dl, f), True)
        xi = os.path.join(home, "xcode-inputs", "downloads"); link(os.path.relpath(dl, os.path.dirname(xi)), xi)   # the link folder
        tc = os.path.join(w, "cache", "xctools", "k")
        for f in ("swift-build-relocatable/swbuild", "swift-build-relocatable/swift-build", "viraptor-actool/actool"): touch(os.path.join(tc, f), True)
        link(tc, os.path.join(home, "toolchains"))
        sdks = os.path.join(home, "xcodeproj-sdks"); bundle = os.path.join(sdks, "darwin.artifactbundle")
        sp = os.path.join(bundle, "Developer", "Platforms")
        link(os.path.join(xi, "xcode", "sdks", "iPhoneSimulator.sdk"), os.path.join(sp, "iPhoneSimulator.platform", "Developer", "SDKs", "iPhoneSimulator.sdk"))   # depth 5
        link(os.path.join(xi, "xcode", "sdks", "iPhoneOS.sdk"), os.path.join(sp, "iPhoneOS.platform", "Developer", "SDKs", "iPhoneOS.sdk"))
        link(os.path.join(xi, "openapplemacros", "OpenAppleMacrosServer"), os.path.join(bundle, "OpenAppleMacrosServer"))   # depth 1
        dev = os.path.join(home, "developer")
        link(os.path.join(xi, "llvm", "bin"), os.path.join(dev, "Toolchains", "XcodeDefault.xctoolchain", "usr", "bin"))   # depth 3
        link(os.path.join(sp, "iPhoneSimulator.platform"), os.path.join(dev, "Platforms", "iPhoneSimulator.platform"))   # into the bundle
        link(os.path.join(xi, "simruntime", "RuntimeRoot", "Developer", "Library", "Frameworks", "XCTest.framework"),
             os.path.join(dev, "Platforms", "iPhoneSimulator.platform", "Developer", "Library", "Frameworks", "XCTest.framework") + ".x")   # via a link
        link(os.path.join(xi, "simruntime", "RuntimeRoot", "Developer", "Library", "Frameworks", "XCTest.framework"),
             os.path.join(dev, "SimRuntime", "a", "b", "c", "Frameworks", "XCTest.framework"))   # depth 6
        env = {"INIX_SWBUILD": os.path.join(home, "toolchains", "swift-build-relocatable", "swbuild"),
               "INIX_SWIFT_BUILD": os.path.join(home, "toolchains", "swift-build-relocatable", "swift-build"),
               "INIX_SWIFT_BIN": os.path.join(xi, "swift", "usr", "bin"), "INIX_DEVELOPER_DIR": dev, "INIX_XCODEPROJ_SDKS": sdks,
               "INIX_RCODESIGN": os.path.join(xi, "rcodesign", "rcodesign"), "INIX_LLVM_BIN": os.path.join(xi, "llvm", "bin"),
               "INIX_VIRAPTOR_ACTOOL": os.path.join(home, "toolchains", "viraptor-actool", "actool"),
               "INIX_XCODE_VERSION_PLIST": os.path.join(xi, "xcode", "meta", "version.plist")}
        old = dict(os.environ)
        try:
            for k in ("INIX_XCODEPROJ_RO", "INIX_PYDEPS"): os.environ.pop(k, None)
            os.environ.update(env)
            t = tools(); binds = sandbox_binds(t) + [t["developer_dir"], t["sdks"]]   # build_project.py binds these two itself (its --ro list)
        finally:
            os.environ.clear(); os.environ.update(old)
        need = [(k, v) for k, v in sorted(t.items())]
        need += [("link", os.path.join(r, n)) for top in (t["sdks"], t["developer_dir"]) for r, ds, fs in os.walk(top) for n in ds + fs
                 if os.path.islink(os.path.join(r, n)) and os.path.exists(os.path.join(r, n))]
        miss = [(k, os.path.relpath(v, w)) for k, v in need if not visible(v, binds)]
        assert len([1 for k, _ in need if k == "link"]) == 7, need
        if miss:
            print("inix-xcodebuild self-test: FAIL: not reachable inside the sandbox: %s; binds %s" % (miss, [os.path.relpath(b, w) for b in binds]))
            return 1
        n = test_request_part(w) + destination_part() + synthesized_part(w) + workspace_part()
        print("inix-xcodebuild self-test: ok (%d tool paths and %d links reachable through %d binds; %d test-request checks)" % (len(t), len(need) - len(t), len(binds), n))
        return 0


def workspace_part():
    """10.INIX-794: -workspace W.xcworkspace is the container (a CocoaPods workspace: the app's project and Pods.xcodeproj); -project and
    -workspace together are refused, as xcodebuild refuses them; returns the number of checks."""
    a = parse(["-workspace", "App.xcworkspace", "-scheme", "App", "-destination", "generic/platform=iOS", "build"])
    assert a["project"] == "App.xcworkspace" and a["actions"] == ["build"], a
    n = 1
    real = usage
    def refuse(msg): raise ValueError(msg)
    globals()["usage"] = refuse
    try:
        for argv in (["-project", "A.xcodeproj", "-workspace", "A.xcworkspace", "-scheme", "A"], ["-workspace", "A.xcworkspace", "-list"], ["-scheme", "A"]):
            try: parse(argv)
            except ValueError: n += 1
            else: raise AssertionError("%r was accepted" % (argv,))
    finally:
        globals()["usage"] = real
    return n


def destination_part():
    """10.INIX-746: the destinations platform_of accepts (build and test for macOS, arm64), and the refusals; returns the number of checks."""
    for d, want in (("platform=macOS", "macos"), ("generic/platform=macOS", "macos"), ("platform=macOS,arch=arm64", "macos"), ("platform=macOS,name=My Mac", "macos"),
                    ("platform=iOS Simulator,name=iPhone 17", "ios-simulator"), ("generic/platform=iOS Simulator", "ios-simulator"), ("generic/platform=iOS", "ios")):
        assert platform_of(d, "build") == want, d
    assert platform_of(None, "archive") == "ios"
    n = 8
    real = usage
    def refuse(msg): raise ValueError(msg)
    globals()["usage"] = refuse
    try:
        for d in ("platform=macOS,arch=x86_64", "platform=macOS,variant=Mac Catalyst", "platform=macOS-extra", "platform=visionOS", None):
            try: platform_of(d, "build")
            except ValueError: n += 1
            else: raise AssertionError("destination %r was accepted" % d)
    finally:
        globals()["usage"] = real
    return n


def test_request_part(w):
    """10.INIX-849: the --setting words of the build request of `test` for a simulator destination (build_project.py not run: subprocess.run is replaced)."""
    simroot = os.path.join(w, "simroot"); os.makedirs(os.path.join(simroot, "System", "Library", "CoreServices"))
    with open(os.path.join(simroot, "System", "Library", "CoreServices", "SystemVersion.plist"), "wb") as f: plistlib.dump({"ProductVersion": "27.0"}, f)
    cat = os.path.join(REPO, "scripts", "darwinuser", "coresim_catalogue.json")
    proj = {"targets": [{"name": "UT", "product_type": "com.apple.product-type.bundle.unit-test"}]}
    sch = {"name": "S", "configurations": {}, "build_entries": [{"target": "UT", "for": ["testing"]}]}
    t = {k: "/x" for k in ("sdks", "swbuild", "swift_build", "host_swift_bin", "developer_dir", "rcodesign", "llvm_bin", "viraptor_actool", "xcode_version_plist")}
    calls, real_run, real_binds, real_say, old = [], subprocess.run, sandbox_binds, say, dict(os.environ)
    def fake_run(argv, **kw):
        calls.append(argv); return subprocess.CompletedProcess(argv, 1)   # no result.json: build() reports a failure and run_tests stops
    def settings(dest, simroot_env, catalogue=None):
        del calls[:]
        for k in ("INIX_SIM_CATALOGUE", "SIMROOT", "INIX_SIM_DEVICE"): os.environ.pop(k, None)
        if simroot_env: os.environ["SIMROOT"] = simroot_env
        if catalogue: os.environ["INIX_SIM_CATALOGUE"] = catalogue
        a = {"project": "P.xcodeproj", "settings": ["FOO=1"], "actions": ["test"], "only": [], "destination": dest}
        ok = run_tests(t, a, proj, sch, os.path.join(w, "dd"))
        return ok, [x for c in calls for i, x in enumerate(c) if i and c[i - 1] == "--setting"]
    err, sys.stderr = sys.stderr, open(os.devnull, "w")   # build()'s expected failure report and device_keys()'s message
    try:
        subprocess.run = fake_run; globals()["sandbox_binds"] = lambda t: []; globals()["say"] = lambda *a: None
        u = "258E3193-3DC4-437F-8D87-6D09680FDF84"
        ok, got = settings("platform=iOS Simulator,id=" + u.lower(), simroot, cat)
        want = ["ENABLE_PREVIEWS=NO", "ENABLE_XOJIT_PREVIEWS=YES", "ASSETCATALOG_FILTER_FOR_DEVICE_MODEL=iPhone18,1", "ASSETCATALOG_FILTER_FOR_DEVICE_OS_VERSION=27.0",
                "ASSETCATALOG_FILTER_FOR_THINNING_DEVICE_CONFIGURATION=iPhone18,1", "BUILD_ACTIVE_RESOURCES_ONLY=YES", "TARGET_DEVICE_IDENTIFIER=" + u,
                "TARGET_DEVICE_MODEL=iPhone18,1", "TARGET_DEVICE_OS_VERSION=27.0", "TARGET_DEVICE_PLATFORM_NAME=iphonesimulator", "FOO=1"]
        assert not ok and got == want, got
        ok, got = settings("platform=iOS Simulator,name=iPad Pro (12.9-inch) (4th generation)", simroot, cat)
        d = dict(x.split("=", 1) for x in got)
        assert d["TARGET_DEVICE_MODEL"] == d["ASSETCATALOG_FILTER_FOR_DEVICE_MODEL"] == "iPad8,12" and str(uuid.UUID(d["TARGET_DEVICE_IDENTIFIER"])) == d["TARGET_DEVICE_IDENTIFIER"].lower(), got
        ok, got = settings("platform=iOS Simulator", None, cat)
        assert ok is False and calls == [], (ok, calls)
    finally:
        sys.stderr.close(); sys.stderr = err
        subprocess.run = real_run; globals()["sandbox_binds"] = real_binds; globals()["say"] = real_say; os.environ.clear(); os.environ.update(old)
    return 3


def synthesized_part(w):
    """10.INIX-746: the build request overrides of a build, by platform and by the stub executor library of the macOS platform folder."""
    dev = os.path.join(w, "synth-dev"); lib = os.path.join(dev, "Platforms", "MacOSX.platform", "Developer", "usr", "lib")
    t = {"developer_dir": dev}
    os.makedirs(lib)
    assert synthesized_for(t, "ios-simulator") == ("ENABLE_PREVIEWS=NO",), synthesized_for(t, "ios-simulator")   # 10.INIX-830: no simulator stub library (no simulator runtime): the split is off
    assert synthesized_for(t, "macos") == ("ENABLE_PREVIEWS=NO",), synthesized_for(t, "macos")   # no stub library: the debug-dylib split is off, ENABLE_PREVIEWS=NO stays
    assert synthesized_for(t, "ios") == ("ENABLE_PREVIEWS=NO",), synthesized_for(t, "ios")   # 10.INIX-794: iOS device, no iPhoneOS stub library: the same
    open(os.path.join(lib, "libPreviewsJITStubExecutor.a"), "wb").close()
    assert synthesized_for(t, "macos") == XCODE_SYNTHESIZED and synthesized_for(t, "ios") == ("ENABLE_PREVIEWS=NO",)   # with it: Xcode's request, both keys
    ios = os.path.join(dev, "Platforms", "iPhoneOS.platform", "Developer", "usr", "lib"); os.makedirs(ios)
    open(os.path.join(ios, "libPreviewsJITStubExecutor.a"), "wb").close()
    assert synthesized_for(t, "ios") == XCODE_SYNTHESIZED
    sim = os.path.join(dev, "Platforms", "iPhoneSimulator.platform", "Developer", "usr", "lib"); os.makedirs(sim)
    assert synthesized_for(t, "ios-simulator") == ("ENABLE_PREVIEWS=NO",)   # a lib folder without the stub library: still off
    open(os.path.join(sim, "libPreviewsJITStubExecutor.a"), "wb").close()
    assert synthesized_for(t, "ios-simulator") == XCODE_SYNTHESIZED   # with the simulator runtime's library: Xcode's request, both keys
    return 4


def manifest(t, pkgdir):
    """`swift package dump-package` only reads Package.swift: no fetch and no build."""
    swift = os.path.join(t["host_swift_bin"], "swift") if t.get("host_swift_bin") else "swift"
    r = subprocess.run([swift, "package", "dump-package"], cwd=pkgdir, capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else None


def list_project(t, a):
    """10.INIX-754: `xcodebuild -project P -list`, in the Mac's layout (xctest-oracle run 43615556212). The package-graph log lines
    (Resolve Package Graph, Fetching, Checking out) are left out: they depend on the fetch cache, and nothing is fetched here. Package
    lines come from the committed Package.resolved. A remote package is named by its manifest name when a checkout of it exists in
    -derivedDataPath (as the Mac does); without one, by its pin identity, because naming it would mean fetching it."""
    import ingest
    path = os.path.abspath(a["project"].rstrip("/"))
    plan = ingest.ingest(path)
    proj = plan["projects"][0]
    say("Command line invocation:\n    xcodebuild %s\n" % " ".join(sys.argv[1:]))
    locals_ = [os.path.normpath(os.path.join(os.path.dirname(path), q["path"])) for q in proj["packages"] if q.get("kind") == "local"]
    resolved = None
    for cand in [os.path.join(path, "project.xcworkspace", "xcshareddata", "swiftpm", "Package.resolved")] + [os.path.join(d, "Package.resolved") for d in locals_]:
        if os.path.exists(cand): resolved = json.load(open(cand)); break
    lines, schemes = [], [s["name"] for s in proj["schemes"] if s["shared"]]
    dd = a.get("derivedDataPath")
    for pin in (resolved or {}).get("pins", []):
        name = pin["identity"]
        if dd:
            for root, dirs, files in os.walk(os.path.abspath(dd)):
                if os.path.basename(root) == pin["identity"] and "Package.swift" in files:
                    m = manifest(t, root); name = m["name"] if m else name; break
        st = pin.get("state", {})
        lines.append("  %s: %s @ %s" % (name, pin["location"], st.get("version") or st.get("branch") or st.get("revision", "")[:7]))
    for d in locals_:
        m = manifest(t, d)
        if not m: continue
        lines.append("  %s: %s" % (m["name"], d))
        schemes += [q["name"] for q in m["products"] if "library" in q.get("type", {})]
    if lines: say("\nResolved source packages:\n" + "\n".join(lines) + "\n")
    say('Information about project "%s":' % os.path.splitext(os.path.basename(path))[0])
    say("    Targets:"); [say("        " + x["name"]) for x in proj["targets"]]
    say("\n    Build Configurations:"); [say("        " + c) for c in proj["configurations"]]
    say('\n    If no build configuration is specified and -scheme is not passed then "%s" is used.\n' % (proj["configurations"][0] if proj["configurations"] else "Release"))
    say("    Schemes:"); [say("        " + x) for x in sorted(set(schemes))]
    say("")


def main(argv):
    if argv == ["--self-test"]: sys.exit(self_test())
    if argv[:1] == ["--check-args"]:  # mo-v3vqcw: scripts/image/inix-xcodebuild reports a usage error before it looks for the Apple root
        a = parse(argv[1:])
        if not a.get("list"):
            for act in a["actions"]: platform_of(a.get("destination"), act)
            if "test" in a["actions"]:
                platform = platform_of(a.get("destination"), "test")
                if platform == "ios": usage("test needs an iOS Simulator or macOS destination")
                print(platform)  # the image prepares only the requested guest tools
        return
    a = parse(argv)
    if a.get("list"): list_project(tools(), a); return
    t = tools()
    proj, sch = scheme_of(a)
    dd = os.path.abspath(a.get("derivedDataPath") or os.path.join(os.environ.get("INIX_HOME") or os.environ.get("TMPDIR") or os.path.expanduser("~"), "inix-xcodebuild", a["scheme"]))
    for act in a["actions"]:
        if act == "build":
            p = platform_of(a.get("destination"), act)
            ok = build(t, a, os.path.join(dd, "build-" + p), p, scheme=a["scheme"], configuration=a.get("configuration"),
                       synthesized=synthesized_for(t, p)).get("status") == "built"
        elif act == "test":
            test_tools(platform_of(a.get("destination"), act))
            ok = run_tests(t, a, proj, sch, dd)
        else: ok = archive(t, a, proj, sch, dd)
        say("** %s %s **" % (act.upper(), "SUCCEEDED" if ok else "FAILED"))
        if not ok: sys.exit(FAILED)


if __name__ == "__main__":
    main(sys.argv[1:])
