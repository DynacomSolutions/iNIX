#!/usr/bin/env python3
"""14.INIX-813: run an iOS, tvOS, watchOS or visionOS XCUITest bundle under dxrun with Apple's testmanagerd and XCTRunner. Standard library only.

  python3 -I scripts/darwinuser/xcuitest_run.py --host-app UIProbe.app --xctest LaunchUITests.xctest --work WORK [--target ios|tvos|watchos|visionos] [--springboard] [--timeout SECONDS]
  For the tvOS launch gate, use --target tvos --require-test testLaunchByBundleId with tvOS builds of the app, bundle and stand-ins.
  watchOS and visionOS (mo-4zvmmv) work the same way: --target watchos or --target visionos, with that platform's runtime, test frameworks and stand-ins.
  For VoiceOver, use --check-voiceover with UITests.xctest.
  For the ShareSheet gate, use --check-sharesheet --host-app ShareHost.app --xctest ShareHostUITests.xctest --install-app SampleApp.app --work WORK.
  python3 -I scripts/darwinuser/xcuitest_run.py --self-test

This harness does four steps:
1. Assembles `<Name>-Runner.app` from `--host-app`, `--xctest`, and `INIX_SIM_DEVELOPER` using `scripts/xctest/uitest_layout.py --target <target> --platform-dev`.
2. Writes `<Name>.xctestconfiguration` with `xcconfig make --ui --target-id <app_id> --target-path <host_app>` under `sim-run` (no IDE reporting).
3. Starts `<Name>-Runner.app` under `sim-launch --xcuitest` so lshost serves `com.apple.testmanagerd`
   (including socket check-in) and `com.apple.dt.automationmode-writer` on demand.
   When the platform shell is enabled, sim-launch installs the host app and any apps supplied with `--install-app`.
   On tvOS (`--target tvos`), it uses `coresim_catalogue_tvos.json` (`jobSets.pineboard`, `com.apple.PineBoard`), on watchOS
   `coresim_catalogue_watchos.json` (`jobSets.carousel`, `com.apple.Carousel`), on visionOS `coresim_catalogue_xros.json` (`jobSets.surfboard`, `com.apple.SurfBoard`).
4. Checks the test output with the 2.INIX-539 rule: at least one test executed, zero failures, and no uncaught exception or UI-testing init error.
"""
import argparse, json, os, plistlib, re, shutil, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
XCTEST_DIR = os.path.join(REPO, "scripts", "xctest")

EXEC_RE = re.compile(r"Executed\s+(\d+)\s+tests?,\s+with\s+(\d+)\s+failures?")
SWIFT_RE = re.compile(r"Test run with\s+(\d+)\s+tests?\b.*\b(passed|failed)\b")
CASE_FAIL_RE = re.compile(r"Test Case '.*?' failed\b")
OBJC_CASE_PASS_RE = re.compile(r"^[ \t]*Test Case '-\[([^'\s]+) ([^'\s]+)\]' passed\b", re.MULTILINE)
FATAL_RE = re.compile(r"Uncaught Exception:|Failed to initialize for UI testing:")

TARGET_SIMRUN_DEFAULTS = {
    "ios": {},
    "tvos": {
        "SIM_VERSION": "27.0",
        "SIM_BUILD": "24J360",
        "SIM_PRODUCT_CLASS": "J255",
        "SIM_DEVICE_NAME": "Apple TV 4K (3rd generation)",
        "SIM_MODEL": "AppleTV14,1",
    },
}


CATALOGUES = {
    "ios": "coresim_catalogue.json",
    "tvos": "coresim_catalogue_tvos.json",
    "watchos": "coresim_catalogue_watchos.json",
    "visionos": "coresim_catalogue_xros.json",
}


def catalogue_for_target(target, override=None):
    """Return the CoreSimulator catalogue path for target (a key of CATALOGUES), or override when given."""
    if override:
        return os.path.abspath(override)
    return os.path.join(HERE, CATALOGUES[target])


def simrun_defaults(target, simroot):
    """Return sim-run's runtime and device values for target. iOS has sim-run's own defaults and tvOS a fixed record. watchOS and visionOS (mo-4zvmmv)
    take the version from the runtime (as sim-launch does) and the device from the platform catalogue's default device."""
    if target in TARGET_SIMRUN_DEFAULTS:
        return TARGET_SIMRUN_DEFAULTS[target]
    with open(catalogue_for_target(target)) as fh:
        cat = json.load(fh)
    dev = next(d for d in cat["devicetypes"] if d["name"] == cat["defaultDevice"])
    with open(os.path.join(simroot, "System", "Library", "CoreServices", "SystemVersion.plist"), "rb") as fh:
        sv = plistlib.load(fh)
    return {
        "SIM_VERSION": sv["ProductVersion"],
        "SIM_BUILD": sv["ProductBuildVersion"],
        "SIM_PRODUCT_CLASS": dev["inix"]["productClass"],
        "SIM_DEVICE_NAME": dev["name"],
        "SIM_MODEL": dev["inix"]["modelIdentifier"],
    }


def simrun_env_for_target(target, base_env, fw_env):
    """Build the environment dict for sim-run xcconfig make for target (a key of CATALOGUES)."""
    env = dict(base_env)
    for k, v in simrun_defaults(target, env.get("SIMROOT")).items():
        env.setdefault(k, v)
    env["SIM_EXTRA_ENV"] = fw_env
    return env


def parse_verdict(text):
    """Return (passed, summary) from XCTest/Swift Testing output (2.INIX-539 rule: >0 tests executed, 0 failures, no fatal init error)."""
    if FATAL_RE.search(text):
        line = next((l.strip() for l in text.splitlines() if FATAL_RE.search(l)), "fatal error")
        return False, "fatal error: " + line
    if CASE_FAIL_RE.search(text):
        return False, "one or more test cases failed"
    total_tests = 0
    total_failures = 0
    # XCTest prints per-suite and "All tests" summaries; take the maximum executed count across summary lines
    for m in EXEC_RE.finditer(text):
        n, f = int(m.group(1)), int(m.group(2))
        total_tests = max(total_tests, n)
        total_failures += f
    for m in SWIFT_RE.finditer(text):
        n, state = int(m.group(1)), m.group(2)
        total_tests = max(total_tests, n)
        if state == "failed":
            total_failures += 1
    if total_failures > 0:
        return False, "executed %d tests with %d failure(s)" % (total_tests, total_failures)
    if total_tests <= 0:
        return False, "no tests executed (0 tests)"
    return True, "executed %d test(s), 0 failures" % total_tests


def passed_xctest_cases(text):
    """Return the (class, method) pairs from individual XCTest pass lines."""
    return OBJC_CASE_PASS_RE.findall(text)


def xctest_executable(bundle):
    """Return the Mach-O executable path for either a flat (.xctest/) or macOS (.xctest/Contents/MacOS/) test bundle."""
    contents = os.path.join(bundle, "Contents")
    if os.path.isdir(contents):
        info_path = os.path.join(contents, "Info.plist")
        exe_dir = os.path.join(contents, "MacOS")
    else:
        info_path = os.path.join(bundle, "Info.plist")
        exe_dir = bundle
    if os.path.islink(info_path):
        raise ValueError("Info.plist must not be a symlink in %s" % bundle)
    with open(info_path, "rb") as fh:
        name = plistlib.load(fh).get("CFBundleExecutable")
    if (
        not isinstance(name, str)
        or not name
        or name in (".", "..")
        or os.path.basename(name) != name
        or "/" in name
        or "\\" in name
        or "\x00" in name
    ):
        raise ValueError("invalid CFBundleExecutable in %s" % bundle)
    exe_path = os.path.join(exe_dir, name)
    if os.path.islink(exe_path):
        raise ValueError("CFBundleExecutable must not be a symlink in %s" % bundle)
    bundle_real = os.path.realpath(bundle)
    exe_real = os.path.realpath(exe_path)
    if os.path.commonpath([bundle_real, exe_real]) != bundle_real:
        raise ValueError("CFBundleExecutable escapes bundle in %s" % bundle)
    return exe_path


def _has_swift_tests_thin64(f, slice_offset, slice_size, binary):
    """Parse a thin 64-bit little-endian Mach-O slice for a non-empty __swift5_tests section."""
    if slice_size < 32:
        raise ValueError("truncated Mach-O 64-bit header in %s" % binary)
    f.seek(slice_offset)
    header = f.read(32)
    if len(header) < 32:
        raise ValueError("truncated Mach-O 64-bit header in %s" % binary)
    magic, _, _, _, ncmds, size, _, _ = struct.unpack("<8I", header)
    if magic != 0xfeedfacf:
        raise ValueError("unsupported Mach-O magic 0x%08x in %s" % (magic, binary))
    if size > slice_size - 32:
        raise ValueError("invalid Mach-O load command size in %s" % binary)
    end = slice_offset + 32 + size
    for _ in range(ncmds):
        start = f.tell()
        cmd_hdr = f.read(8)
        if len(cmd_hdr) < 8:
            raise ValueError("truncated load command in %s" % binary)
        cmd, length = struct.unpack("<II", cmd_hdr)
        if length < 8 or start + length > end:
            raise ValueError("invalid load command in %s" % binary)
        if cmd == 0x19:  # LC_SEGMENT_64
            if length < 72:
                raise ValueError("truncated LC_SEGMENT_64 command in %s" % binary)
            f.seek(start + 64)
            count, = struct.unpack("<I", f.read(4))
            if length != 72 + 80 * count:
                raise ValueError("invalid section count in %s" % binary)
            for i in range(count):
                f.seek(start + 72 + i * 80)
                name, nbytes = struct.unpack("<16s24xQ", f.read(48))
                if name.rstrip(b"\0") == b"__swift5_tests" and nbytes:
                    return True
        f.seek(start + length)
    return False


def has_swift_tests(binary):
    """Return True if a thin or universal/fat 64-bit Mach-O contains a non-empty __swift5_tests section.

    Raises ValueError or OSError on unreadable, truncated, or unsupported Mach-O files so callers fail closed.
    """
    with open(binary, "rb") as f:
        file_size = os.fstat(f.fileno()).st_size
        raw4 = f.read(4)
        if len(raw4) < 4:
            raise ValueError("truncated Mach-O header in %s" % binary)
        magic_le, = struct.unpack("<I", raw4)
        magic_be, = struct.unpack(">I", raw4)
        if magic_le == 0xfeedfacf:
            return _has_swift_tests_thin64(f, 0, file_size, binary)
        fat_specs = {
            0xcafebabe: (">", False),
            0xbebafeca: ("<", False),
            0xcafebabf: (">", True),
            0xbfbafeca: ("<", True),
        }
        spec = fat_specs.get(magic_be)
        if spec is None:
            raise ValueError("unsupported or corrupt Mach-O magic 0x%08x in %s" % (magic_le, binary))
        endian, is_fat64 = spec
        raw_n = f.read(4)
        if len(raw_n) < 4:
            raise ValueError("truncated fat Mach-O header in %s" % binary)
        nfat_arch, = struct.unpack(endian + "I", raw_n)
        entry_size = 32 if is_fat64 else 20
        table_end = 8 + nfat_arch * entry_size
        if nfat_arch <= 0 or table_end > file_size:
            raise ValueError("invalid fat Mach-O arch table in %s" % binary)
        slices = []
        for idx in range(nfat_arch):
            entry = f.read(entry_size)
            if len(entry) < entry_size:
                raise ValueError("truncated fat Mach-O arch entry %d in %s" % (idx, binary))
            if is_fat64:
                _, _, offset, size, _, _ = struct.unpack(endian + "2I2Q2I", entry)
            else:
                _, _, offset, size, _ = struct.unpack(endian + "5I", entry)
            if offset < table_end or size < 32 or offset + size > file_size:
                raise ValueError("invalid fat Mach-O slice %d bounds in %s" % (idx, binary))
            slices.append((offset, size))
        found = False
        for offset, size in slices:
            if _has_swift_tests_thin64(f, offset, size, binary):
                found = True
        return found


def verify_output(text, check_voiceover=False, check_sharesheet=False, required_tests=(), expects_swift=False):
    """Return (passed, summary) combining the 2.INIX-539 XCTest verdict with optional Swift Testing and 14.INIX-815 VoiceOver/ShareSheet checks."""
    ok, summary = parse_verdict(text)
    if not ok:
        return False, summary
    if expects_swift and not any(int(n) and result == "passed" for n, result in SWIFT_RE.findall(text)):
        return False, "Swift Testing discovery records present but no passing Swift Testing summary"
    if required_tests:
        passed = {method for _, method in passed_xctest_cases(text)}
        missing = [method for method in required_tests if method not in passed]
        if missing:
            return False, "missing passed test case(s): " + ", ".join(missing)
    if check_voiceover or check_sharesheet:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import vo_share815
        if check_voiceover:
            vo_ok, vo_errs = vo_share815.check_voiceover_log(text)
            if not vo_ok:
                return False, "voiceover check failed: " + "; ".join(vo_errs)
        if check_sharesheet:
            ss_ok, ss_errs = vo_share815.check_sharesheet_log(text)
            if not ss_ok:
                return False, "sharesheet check failed: " + "; ".join(ss_errs)
    return True, summary


def runner_env(runner_app, sim_dev, cfg_path, target_id=None, uiready=None):
    """Build the SIMCTL_CHILD_* environment variables for XCTRunner.app. UIREADY is the folder that uiready/build.sh made (mo-4zvmmv)."""
    fw = ":".join([
        os.path.join(runner_app, "Frameworks"),
        os.path.join(sim_dev, "Library", "Frameworks"),
        os.path.join(sim_dev, "Library", "PrivateFrameworks"),
    ])
    lib = ":".join([
        os.path.join(runner_app, "Frameworks"),
        os.path.join(sim_dev, "usr", "lib"),
    ])
    child = {
        "XCTestConfigurationFilePath": cfg_path,
        "DYLD_FRAMEWORK_PATH": fw,
        "DYLD_LIBRARY_PATH": lib,
        "NSUnbufferedIO": "YES",
    }
    if target_id:
        child["INIX_TARGET_APP_ID"] = target_id
    if uiready:
        child["DYLD_INSERT_LIBRARIES"] = os.path.join(uiready, "uiready.dylib")
        child["INIX_UIREADY_GAZED"] = os.path.join(uiready, "gazed")
    return {"SIMCTL_CHILD_" + k: v for k, v in child.items()}


def build_xcconfig_cmd(sim_run, xcconfig, cfg_path, staged_xctest, test_name, target_id, staged_app, test_timeout=None):
    """Build the sim-run xcconfig make command line."""
    cmd = [sim_run, "120", xcconfig, "make", cfg_path, staged_xctest, test_name, "--ui", "--target-id", target_id, "--target-path", staged_app]
    if test_timeout is not None:
        cmd += ["--test-timeout", str(int(test_timeout))]
    return cmd


def build_simlaunch_cmd(
    sim_launch,
    runner_app,
    host_app,
    timeout,
    springboard=False,
    device=None,
    udid=None,
    voiceover_groups=False,
    sharesheet=False,
    target="ios",
    install_apps=(),
):
    """Build the sim-launch command line for running XCTRunner.app with --xcuitest."""
    cmd = [sim_launch, "--xcuitest", "--timeout", str(int(timeout))]
    if device:
        cmd += ["--device", device]
    if udid:
        cmd += ["--udid", udid]
    if springboard or target != "ios" or voiceover_groups or sharesheet or install_apps:
        cmd += ["--springboard", "--install-app", host_app]
        for app in install_apps:
            cmd += ["--install-app", app]
    if voiceover_groups:
        cmd.append("--voiceover-groups")
    if sharesheet:
        cmd.append("--sharesheet")
    cmd += ["--until-exit", runner_app]
    return cmd


def need_env(name):
    v = os.environ.get(name)
    if not v:
        sys.stderr.write("xcuitest_run: %s is not set\n" % name)
        sys.exit(2)
    return v


def run_xcuitest(args):
    sim_dev = args.platform_dev or need_env("INIX_SIM_DEVELOPER")
    sim_run = os.environ.get("INIX_SIM_RUN") or shutil.which("sim-run") or need_env("INIX_SIM_RUN")
    sim_launch = os.environ.get("INIX_SIM_LAUNCH") or shutil.which("sim-launch") or os.path.join(HERE, "simlaunch.py")
    xcconfig = args.xcconfig or need_env("INIX_XCCONFIG")

    work = os.path.abspath(args.work)
    products = os.path.join(work, "products")
    os.makedirs(products, exist_ok=True)

    host_app = os.path.abspath(args.host_app.rstrip("/"))
    xctest = os.path.abspath(args.xctest.rstrip("/"))
    with open(os.path.join(host_app, "Info.plist"), "rb") as fh:
        host_info = plistlib.load(fh)
    target_id = args.target_id or host_info["CFBundleIdentifier"]
    test_name = os.path.basename(xctest)[:-len(".xctest")]

    if XCTEST_DIR not in sys.path:
        sys.path.insert(0, XCTEST_DIR)
    import uitest_layout as U

    target = args.target
    _, config_dir = U.TARGETS[target]
    U.assemble_products(host_app, xctest, None, products, target=target, platform_dev=sim_dev)
    runner_app = os.path.join(products, config_dir, test_name + "-Runner.app")
    staged_app = os.path.join(products, config_dir, os.path.basename(host_app))
    staged_xctest = os.path.join(runner_app, "PlugIns", test_name + ".xctest")
    cfg_path = os.path.join(work, test_name + ".xctestconfiguration")
    try:
        os.unlink(cfg_path)
    except FileNotFoundError:
        pass

    base_env = dict(os.environ)
    if args.simroot:
        base_env["SIMROOT"] = os.path.abspath(args.simroot)

    fw_env = "DYLD_FRAMEWORK_PATH=%s/Library/Frameworks:%s/Library/PrivateFrameworks DYLD_LIBRARY_PATH=%s/usr/lib" % (sim_dev, sim_dev, sim_dev)
    config_env = simrun_env_for_target(target, base_env, fw_env)
    config_env.setdefault("SIMHOME", os.path.join(work, "config-device"))
    mk = subprocess.run(
        build_xcconfig_cmd(sim_run, xcconfig, cfg_path, staged_xctest, test_name, target_id, staged_app, test_timeout=args.test_timeout),
        env=config_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if mk.returncode != 0 or not os.path.isfile(cfg_path):
        sys.stderr.write("xcuitest_run: xcconfig make failed (rc %d):\n%s\n" % (mk.returncode, mk.stdout[-2000:]))
        return 1

    env = dict(base_env)
    child = runner_env(runner_app, sim_dev, cfg_path, target_id=target_id, uiready=args.uiready and os.path.abspath(args.uiready))
    insert = "SIMCTL_CHILD_DYLD_INSERT_LIBRARIES"
    if insert in child and base_env.get(insert): child[insert] += ":" + base_env[insert]   # the caller's own libraries stay
    env.update(child)
    env.setdefault("SIM_LAUNCH_HOME", os.path.join(work, "sl"))
    if args.catalogue or target != "ios":
        env["INIX_SIM_CATALOGUE"] = catalogue_for_target(target, override=args.catalogue)
    elif "INIX_SIM_CATALOGUE" not in env:
        env["INIX_SIM_CATALOGUE"] = catalogue_for_target(target)
    cmd = build_simlaunch_cmd(
        sim_launch,
        runner_app,
        staged_app,
        timeout=args.timeout,
        springboard=args.springboard,
        device=args.device,
        udid=args.udid,
        voiceover_groups=args.voiceover_groups or args.check_voiceover,
        sharesheet=args.sharesheet or args.check_sharesheet,
        target=target,
        install_apps=args.install_app,
    )
    if cmd[0].endswith(".py"):
        cmd = [sys.executable, "-I"] + cmd
    proc = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    sys.stdout.write(proc.stdout)
    sys.stdout.flush()
    try:
        expects_swift = has_swift_tests(xctest_executable(staged_xctest))
    except (OSError, ValueError, struct.error) as exc:
        sys.stderr.write("xcuitest_run: FAIL (could not inspect test executable for Swift Testing: %s, sim-launch rc %d)\n" % (exc, proc.returncode))
        return 1
    ok, summary = verify_output(
        proc.stdout,
        check_voiceover=args.check_voiceover,
        check_sharesheet=args.check_sharesheet,
        required_tests=args.require_test,
        expects_swift=expects_swift,
    )
    passed = ok and proc.returncode == 0
    sys.stderr.write("xcuitest_run: %s (%s, sim-launch rc %d)\n" % ("PASS" if passed else "FAIL", summary, proc.returncode))
    return 0 if passed else 1


def self_test():
    # 1. Verdict parser checks (2.INIX-539 rules)
    ok, msg = parse_verdict("Test Case '-[LaunchUITests.LaunchUITests testLaunchByBundleId]' passed (6.589 seconds).\n\t Executed 1 test, with 0 failures (0 unexpected) in 6.589 (6.594) seconds\n")
    assert ok and "1 test" in msg, (ok, msg)

    ok, msg = parse_verdict("Test Suite 'All tests' passed.\n\t Executed 0 tests, with 0 failures (0 unexpected) in 0.000 (0.001) seconds\n")
    assert not ok and "0 tests" in msg, (ok, msg)

    ok, msg = parse_verdict("Test Case '-[LaunchUITests testLaunchByBundleId]' failed (1.200 seconds).\n\t Executed 1 test, with 1 failure (0 unexpected)\n")
    assert not ok, (ok, msg)

    ok, msg = parse_verdict("Default issue handler recorded issue: Uncaught Exception: Failed to initiate daemon session\n")
    assert not ok and "fatal" in msg, (ok, msg)

    ok, msg = parse_verdict("Failed to initialize for UI testing: Error Domain=NSCocoaErrorDomain Code=4099\n")
    assert not ok and "fatal" in msg, (ok, msg)

    ok, msg = parse_verdict("✔ Test run with 2 tests in 1 suite passed after 0.001 seconds.\n")
    assert ok and "2 test" in msg, (ok, msg)

    # 2. Runner env checks
    e = runner_env("/w/LaunchUITests-Runner.app", "/dev/iPhone", "/w/cfg.xctestconfiguration", target_id="uk.co.dynacom.inix.uiprobe")
    assert e["SIMCTL_CHILD_XCTestConfigurationFilePath"] == "/w/cfg.xctestconfiguration"
    assert "/w/LaunchUITests-Runner.app/Frameworks" in e["SIMCTL_CHILD_DYLD_FRAMEWORK_PATH"]
    assert "/dev/iPhone/Library/PrivateFrameworks" in e["SIMCTL_CHILD_DYLD_FRAMEWORK_PATH"]
    assert e["SIMCTL_CHILD_NSUnbufferedIO"] == "YES"
    assert e["SIMCTL_CHILD_INIX_TARGET_APP_ID"] == "uk.co.dynacom.inix.uiprobe"
    assert "SIMCTL_CHILD_DYLD_INSERT_LIBRARIES" not in e
    e = runner_env("/w/LaunchUITests-Runner.app", "/dev/Vision", "/w/cfg.xctestconfiguration", uiready="/kit/uiready")
    assert (e["SIMCTL_CHILD_DYLD_INSERT_LIBRARIES"], e["SIMCTL_CHILD_INIX_UIREADY_GAZED"]) == ("/kit/uiready/uiready.dylib", "/kit/uiready/gazed")

    # 3. sim-launch command builder checks
    c1 = build_simlaunch_cmd("sim-launch", "/w/R.app", "/w/App.app", 300, springboard=False)
    assert c1 == ["sim-launch", "--xcuitest", "--timeout", "300", "--until-exit", "/w/R.app"], c1
    c2 = build_simlaunch_cmd("sim-launch", "/w/R.app", "/w/App.app", 600, springboard=True, device="iPhone 17 Pro", udid="81300000-0000-4000-8000-000000000813")
    assert "--xcuitest" in c2 and "--springboard" in c2 and "--install-app" in c2 and "/w/App.app" in c2 and "--until-exit" in c2 and "--alive" not in c2, c2
    c3 = build_simlaunch_cmd("sim-launch", "/w/R.app", "/w/App.app", 600, springboard=True, voiceover_groups=True, sharesheet=True)
    assert "--voiceover-groups" in c3 and "--sharesheet" in c3, c3
    xc1 = build_xcconfig_cmd("sim-run", "/w/xcconfig", "/w/T.xctestconfiguration", "/w/T.xctest", "T", "uk.co.app", "/w/App.app")
    assert "--test-timeout" not in xc1, xc1
    xc2 = build_xcconfig_cmd("sim-run", "/w/xcconfig", "/w/T.xctestconfiguration", "/w/T.xctest", "T", "uk.co.app", "/w/App.app", test_timeout=180)
    assert xc2[-2:] == ["--test-timeout", "180"], xc2
    for opts in ({"target": "tvos"}, {"target": "watchos"}, {"target": "visionos"}, {"voiceover_groups": True}, {"sharesheet": True}):
        cmd = build_simlaunch_cmd("sim-launch", "/w/R.app", "/w/App.app", 600, **opts)
        start = cmd.index("--springboard") + 1
        assert cmd[start:start + 2] == ["--install-app", "/w/App.app"], cmd

    launch_log = ("Test Case '-[LaunchUITests.LaunchUITests testLaunchByBundleId]' passed (6.589 seconds).\n"
                  "Executed 1 test, with 0 failures (0 unexpected)\n")
    assert verify_output(launch_log, required_tests=["testLaunchByBundleId"])[0]
    for wrong_log in (launch_log.replace("testLaunchByBundleId", "testOther"),
                      launch_log.replace("Test Case", "Test Suite")):
        ok, msg = verify_output(wrong_log, required_tests=["testLaunchByBundleId"])
        assert not ok and "missing passed test case" in msg, (ok, msg)

    # 3b. 14.INIX-815 combined verdict + VoiceOver / ShareSheet log checks
    vo_pass = "\n".join([
        "INIX506 moveForward: <XCUIVoiceOverOutput: Back button>",
        "INIX506 currentSpeech: <XCUIVoiceOverOutput: Back button>",
        "INIX506 moveBackward: <XCUIVoiceOverOutput: Back button>",
        "INIX506 moveIn: <XCUIVoiceOverOutput: Back button>",
        "INIX506 moveOut: <XCUIVoiceOverOutput: Back button>",
        "INIX506 audit default ok",
        "Executed 2 tests, with 0 failures (0 unexpected)",
    ])
    ok, msg = verify_output(vo_pass, check_voiceover=True)
    assert ok, (ok, msg)
    ok, msg = verify_output(vo_pass.replace("INIX506 moveIn: <XCUIVoiceOverOutput: Back button>", "moveIn() requires VoiceOver Navigation Style to be set to Groups."), check_voiceover=True)
    assert not ok and "voiceover check failed" in msg, (ok, msg)

    ss_pass = (
        "Test Case '-[ShareHostUITests.ShareSheetUITests testShareOneFileToSample]' passed (2.1 seconds).\n"
        "Executed 1 test, with 0 failures (0 unexpected)\n"
    )
    ok, msg = verify_output(ss_pass, check_sharesheet=True)
    assert ok, (ok, msg)
    ok, msg = verify_output(ss_pass + "pluginkit error: connection invalidated\n", check_sharesheet=True)
    assert not ok and "sharesheet check failed" in msg, (ok, msg)

    # 4. Integration check with simlaunch.testmanagerd_jobs, loaded_jobs deduplication, and exit_status
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import simlaunch as SL

    base = tempfile.mkdtemp(prefix="xcuitest-selftest.")
    try:
        sr = os.path.join(base, "sr")
        os.makedirs(os.path.join(sr, "Developer", "Library", "LaunchDaemons"))
        os.makedirs(os.path.join(sr, "System", "Library", "LaunchDaemons"))
        plistlib.dump({"Label": "com.apple.testmanagerd", "Program": "/usr/libexec/testmanagerd", "ProcessType": "Interactive",
                       "MachServices": {"com.apple.testmanagerd": True},
                       "Sockets": {"com.apple.testmanagerd.unix-domain.socket": {"SockFamily": "Unix"}}},
                      open(os.path.join(sr, "Developer", "Library", "LaunchDaemons", "com.apple.testmanagerd.plist"), "wb"))
        plistlib.dump({"Label": "com.apple.dt.automationmode-writer", "Program": "/System/Library/PrivateFrameworks/AutomationMode.framework/automationmode-writer",
                       "ProcessType": "Adaptive", "MachServices": {"com.apple.dt.automationmode.writer": True}},
                      open(os.path.join(sr, "System", "Library", "LaunchDaemons", "com.apple.dt.automationmode-writer.plist"), "wb"))
        out_dir = os.path.join(base, "logs"); os.makedirs(out_dir)
        jobs = SL.testmanagerd_jobs(sr, out_dir)
        assert len(jobs) == 2, jobs
        tmd = plistlib.load(open(jobs[0], "rb"))
        assert "com.apple.testmanagerd.unix-domain.socket" in tmd["MachServices"]
        assert "com.apple.dt.xctestd.remote.runner" in tmd["MachServices"]
        lines = SL.loaded_jobs(sr, SL.FeatureFlags(sr), set(), os.path.join(base, "data"), jobs)
        labels = [l.split("\t")[0] for l in lines]
        assert len(labels) == len(set(labels)), ("duplicate labels", labels)
        by_label = {l.split("\t")[0]: l.split("\t") for l in lines}
        assert by_label["com.apple.dt.automationmode-writer"][5] == "1", by_label["com.apple.dt.automationmode-writer"]
        assert SL.exit_status(b"lshost: pid 77 exited status 0x0", 77) == 0
        assert SL.exit_status(b"lshost: job UIKitApplication:x[abcd] pid 77 exited status 0x0", 77) == 0
        assert SL.exit_status(b"IOSurface not availablelshost: pid 23194 exited status 0x100", 23194) == 0x100
        assert SL.exit_status(b"IOSurface not availablelshost: job UIKitApplication:x[abcd] pid 77 exited status 0x0", 77) == 0
        assert SL.exit_status(b"unrelated line pid 77 exited status 0x0", 77) is None
    finally:
        shutil.rmtree(base, ignore_errors=True)

    # 5. Slice 2 & tvOS wiring checks: Accessibility pre-seed, install-only simbridge, SpringBoard/PineBoard axserver ownership, INIXSurface ObjC API, tvOS build overrides, and 14.INIX-815 wiring
    sl_src = open(os.path.join(HERE, "simlaunch.py")).read()
    assert "com.apple.Accessibility.plist" in sl_src and "ApplicationAccessibilityEnabled" in sl_src
    assert "INIX_BRIDGE_INSTALL_ONLY=1" in sl_src and "INIX_BRIDGE_SHELL_ID=" in sl_src
    assert "voiceover_jobs" in sl_src and "sharesheet_jobs" in sl_src and "sharesheet_xpc_paths" in sl_src and "--sharesheet" in sl_src
    sb_src = open(os.path.join(HERE, "simbridge", "simbridge.m")).read()
    assert "INIX_BRIDGE_INSTALL_ONLY" in sb_src and "com.apple.accessibility.loaded" in sb_src and "INIX_BRIDGE_SHELL_ID" in sb_src
    ls_src = open(os.path.join(HERE, "fixtures", "lshost.c")).read()
    shells = re.search(r"static int is_system_shell\(.*?\n}", ls_src, re.S).group(0)
    assert "com.apple.iphone.axserver" in ls_src and "is_system_shell(lj[k].label)" in ls_src
    for shell in ("com.apple.SpringBoard", "com.apple.PineBoard", "com.apple.Carousel", "com.apple.SurfBoard"):
        assert '"%s"' % shell in shells, ("lshost does not know the system shell", shell)
    io_src = open(os.path.join(HERE, "iosurf", "iosurf.m")).read()
    for sel in ("- (OSType)pixelFormat", "- (NSInteger)width", "- (NSInteger)height", "- (NSInteger)bytesPerRow", "- (void *)baseAddress"):
        assert sel in io_src, ("missing INIXSurface selector", sel)
    for rel_build in ("simbridge/build.sh", "simfb/build.sh", "iosurf/build.sh"):
        bsrc = open(os.path.join(HERE, rel_build)).read()
        assert "INIX_SIM_TARGET" in bsrc and "INIX_SIM_SDK" in bsrc, ("missing tvOS override in", rel_build)

    # 6. tvOS target layout, catalogue, and sim-run environment checks (14.INIX-813)
    assert catalogue_for_target("tvos").endswith("coresim_catalogue_tvos.json")
    assert catalogue_for_target("ios").endswith("coresim_catalogue.json")
    tv_sr_env = simrun_env_for_target("tvos", {}, "DYLD_FRAMEWORK_PATH=/x")
    assert tv_sr_env["SIM_BUILD"] == "24J360" and tv_sr_env["SIM_DEVICE_NAME"] == "Apple TV 4K (3rd generation)" and tv_sr_env["SIM_MODEL"] == "AppleTV14,1", tv_sr_env
    tv_sr_override = simrun_env_for_target("tvos", {"SIM_DEVICE_NAME": "Apple TV 4K (3rd generation) (at 1080p)"}, "DYLD_FRAMEWORK_PATH=/x")
    assert tv_sr_override["SIM_DEVICE_NAME"] == "Apple TV 4K (3rd generation) (at 1080p)"

    if XCTEST_DIR not in sys.path:
        sys.path.insert(0, XCTEST_DIR)
    import uitest_layout as U

    # 6b. watchOS and visionOS (mo-4zvmmv): the platform's own shell, catalogue, products folder and device; the version is the runtime's own
    wv_base = tempfile.mkdtemp(prefix="xcuitest-wv-selftest.")
    try:
        core = os.path.join(wv_base, "System", "Library", "CoreServices")
        os.makedirs(core)
        with open(os.path.join(core, "SystemVersion.plist"), "wb") as fh:
            plistlib.dump({"ProductVersion": "99.1", "ProductBuildVersion": "99X1"}, fh)
        for target, catalogue, jobset, shell, products, device, model, product in (
            ("watchos", "coresim_catalogue_watchos.json", "carousel", "com.apple.Carousel", "Debug-watchsimulator", "Apple Watch Series 11 (46mm)", "Watch7,18", "N227b"),
            ("visionos", "coresim_catalogue_xros.json", "surfboard", "com.apple.SurfBoard", "Debug-xrsimulator", "Apple Vision Pro", "RealityDevice14,1", "N301"),
        ):
            path = catalogue_for_target(target)
            assert os.path.basename(path) == catalogue and U.TARGETS[target][1] == products, (target, path, U.TARGETS[target])
            with open(path) as fh:
                cat = json.load(fh)
            assert SL.shell_jobset(cat) == jobset and SL.shell_bundle_id(cat) == shell, target
            assert shell in cat["jobSets"][jobset]["launchDaemons"], target
            env = simrun_env_for_target(target, {"SIMROOT": wv_base}, "DYLD_FRAMEWORK_PATH=/x")
            got = {k: env[k] for k in ("SIM_VERSION", "SIM_BUILD", "SIM_DEVICE_NAME", "SIM_MODEL", "SIM_PRODUCT_CLASS")}
            assert got == {"SIM_VERSION": "99.1", "SIM_BUILD": "99X1", "SIM_DEVICE_NAME": device, "SIM_MODEL": model, "SIM_PRODUCT_CLASS": product}, got
            assert simrun_env_for_target(target, {"SIMROOT": wv_base, "SIM_BUILD": "own"}, "")["SIM_BUILD"] == "own", target
    finally:
        shutil.rmtree(wv_base, ignore_errors=True)

    tv_base = tempfile.mkdtemp(prefix="xcuitest-tvos-selftest.")
    try:
        tv_dev = os.path.join(tv_base, "tvdev")
        tmpl = os.path.join(tv_dev, "Library", "Xcode", "Agents", "XCTRunner.app")
        os.makedirs(tmpl)
        open(os.path.join(tmpl, "XCTRunner"), "wb").write(b"\xcf\xfa\xed\xfe" + b"\x00" * 16)
        plistlib.dump({"CFBundleName": "$(WRAPPEDPRODUCTNAME)", "CFBundleExecutable": "$(WRAPPEDPRODUCTNAME)",
                       "CFBundleIdentifier": "$(WRAPPEDPRODUCTBUNDLEIDENTIFIER)"}, open(os.path.join(tmpl, "Info.plist"), "wb"))
        open(os.path.join(tmpl, "PkgInfo"), "wb").write(b"APPL????")
        for sub, fw in U.FRAMEWORKS:
            fdir = os.path.join(tv_dev, sub, fw + ".framework")
            os.makedirs(fdir)
            open(os.path.join(fdir, fw), "wb").write(b"\xcf\xfa\xed\xfe" + b"\x00" * 16)
            plistlib.dump({"CFBundleIdentifier": "com.apple." + fw}, open(os.path.join(fdir, "Info.plist"), "wb"))
            plistlib.dump({"CFBundleShortVersionString": "27.0"}, open(os.path.join(fdir, "version.plist"), "wb"))
        os.makedirs(os.path.join(tv_dev, "usr", "lib"))
        open(os.path.join(tv_dev, "usr", "lib", "libXCTestSwiftSupport.dylib"), "wb").write(b"\xcf\xfa\xed\xfe" + b"\x00" * 16)
        tv_app = os.path.join(tv_base, "TVLab.app")
        os.makedirs(tv_app)
        plistlib.dump({"CFBundleIdentifier": "uk.co.dynacom.inix.tvoslab", "CFBundleExecutable": "TVLab"}, open(os.path.join(tv_app, "Info.plist"), "wb"))
        open(os.path.join(tv_app, "TVLab"), "wb").write(b"\xcf\xfa\xed\xfe" + b"\x00" * 16)
        tv_xt = os.path.join(tv_base, "LaunchUITests.xctest")
        os.makedirs(tv_xt)
        plistlib.dump({"CFBundleIdentifier": "uk.co.dynacom.inix.launchuitests", "CFBundleExecutable": "LaunchUITests"}, open(os.path.join(tv_xt, "Info.plist"), "wb"))
        open(os.path.join(tv_xt, "LaunchUITests"), "wb").write(struct.pack("<8I", 0xfeedfacf, 0x0100000C, 0, 8, 0, 0, 0, 0))
        tv_out = os.path.join(tv_base, "products")
        rc_path = U.assemble_products(tv_app, tv_xt, None, tv_out, target="tvos", platform_dev=tv_dev)
        assert os.path.isfile(rc_path)
        tv_runner = os.path.join(tv_out, "Debug-appletvsimulator", "LaunchUITests-Runner.app")
        assert os.path.isfile(os.path.join(tv_runner, "LaunchUITests-Runner"))
        assert os.path.isdir(os.path.join(tv_runner, "PlugIns", "LaunchUITests.xctest"))
        assert os.path.isdir(os.path.join(tv_runner, "Frameworks", "XCTest.framework"))
        assert os.path.isdir(os.path.join(tv_out, "Debug-appletvsimulator", "TVLab.app"))
        rc = plistlib.load(open(rc_path, "rb"))
        assert rc["LaunchUITests"]["TestingEnvironmentVariables"]["INIX_TARGET_APP_ID"] == "uk.co.dynacom.inix.tvoslab"

        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        from unittest.mock import patch

        def fake_make(cmd, **kwargs):
            cfg = cmd[4]
            assert not os.path.exists(cfg), "xcconfig must not reuse a stale file"
            with open(cfg, "wb") as fh:
                fh.write(b"configuration")
            return subprocess.CompletedProcess(cmd, 0, "")

        def fake_launch(cmd, **kwargs):
            start = cmd.index("--springboard") + 1
            assert cmd[start:start + 2] == [
                "--install-app", os.path.join(tv_out, "Debug-appletvsimulator", "TVLab.app"),
            ], cmd
            assert cmd[-1] == tv_runner
            assert kwargs["env"]["INIX_SIM_CATALOGUE"] == catalogue_for_target("tvos")
            assert kwargs["env"]["SIMROOT"] == "/test/tvos-simroot"
            return subprocess.CompletedProcess(cmd, next(launch_codes), launch_log)

        argv = ["--target", "tvos", "--simroot", "/test/tvos-simroot",
                "--host-app", tv_app, "--xctest", tv_xt, "--work", tv_base,
                "--platform-dev", tv_dev, "--xcconfig", "/test/xcconfig",
                "--require-test", "testLaunchByBundleId"]
        report = StringIO()
        launch_codes = iter((0, 1))
        def dispatch(cmd, **kwargs):
            if cmd[0] == "/test/sim-run":
                assert kwargs["env"]["SIM_BUILD"] == "24J360"
                assert kwargs["env"]["SIMROOT"] == "/test/tvos-simroot"
                return fake_make(cmd, **kwargs)
            return fake_launch(cmd, **kwargs)

        with patch.dict(os.environ, {"INIX_SIM_RUN": "/test/sim-run", "INIX_SIM_LAUNCH": "/test/sim-launch"}, clear=True):
            with patch.object(subprocess, "run", side_effect=dispatch) as run:
                with redirect_stdout(StringIO()), redirect_stderr(report):
                    assert main(argv) == 0
                    assert main(argv) == 1
                assert run.call_count == 4
        assert report.getvalue().count("xcuitest_run: PASS") == 1, report.getvalue()
        assert report.getvalue().count("xcuitest_run: FAIL") == 1, report.getvalue()

        # Check that the CLI registers both apps with sim-launch for ShareSheet.
        share_host = os.path.join(tv_base, "ShareHost.app")
        share_tests = os.path.join(tv_base, "ShareHostUITests.xctest")
        extension_app = os.path.join(tv_base, "SampleApp.app")
        for bundle, name in ((share_host, "ShareHost"), (share_tests, "ShareHostUITests"), (extension_app, "SampleApp")):
            os.makedirs(bundle)
            with open(os.path.join(bundle, "Info.plist"), "wb") as fh:
                plistlib.dump({"CFBundleIdentifier": "com.example.test." + name, "CFBundleExecutable": name}, fh)
            with open(os.path.join(bundle, name), "wb") as fh:
                fh.write(struct.pack("<8I", 0xfeedfacf, 0x0100000C, 0, 8, 0, 0, 0, 0))

        def share_dispatch(cmd, **kwargs):
            if cmd[0] == "/test/sim-run":
                return fake_make(cmd, **kwargs)
            staged_host = os.path.join(tv_out, "Debug-iphonesimulator", "ShareHost.app")
            assert os.path.isfile(os.path.join(staged_host, "Info.plist"))
            assert cmd[cmd.index("--springboard") + 1:-2] == [
                "--install-app", staged_host, "--install-app", extension_app, "--sharesheet",
            ], cmd
            assert cmd[-1].endswith("/ShareHostUITests-Runner.app"), cmd
            return subprocess.CompletedProcess(cmd, 0, ss_pass)

        share_argv = [
            "--host-app", share_host, "--xctest", share_tests, "--work", tv_base,
            "--platform-dev", tv_dev, "--xcconfig", "/test/xcconfig",
            "--check-sharesheet", "--install-app", extension_app,
        ]
        with patch.dict(os.environ, {"INIX_SIM_RUN": "/test/sim-run", "INIX_SIM_LAUNCH": "/test/sim-launch"}, clear=True):
            with patch.object(subprocess, "run", side_effect=share_dispatch) as run:
                with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                    assert main(share_argv) == 0
                assert run.call_count == 2
    finally:
        shutil.rmtree(tv_base, ignore_errors=True)

    print("xcuitest_run self-test: ok")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true", help="run offline unit tests")
    ap.add_argument("--host-app", help="target app bundle (.app)")
    ap.add_argument("--xctest", help="UI test bundle (.xctest)")
    ap.add_argument("--work", help="working directory for assembled runner and device logs")
    ap.add_argument("--target", choices=tuple(CATALOGUES), default="ios", help="simulator target platform (default: ios)")
    ap.add_argument("--simroot", help="override SIMROOT runtime path (default: SIMROOT env)")
    ap.add_argument("--catalogue", help="override CoreSimulator catalogue JSON path (default: platform catalogue)")
    ap.add_argument("--platform-dev", help="platform Developer directory (default: INIX_SIM_DEVELOPER)")
    ap.add_argument("--xcconfig", help="path to simulator xcconfig binary (default: INIX_XCCONFIG)")
    ap.add_argument("--uiready", metavar="DIR", help="uiready.dylib and gazed (uiready/build.sh): each event waits until the user of the device looks at the app; visionOS needs it (mo-4zvmmv)")
    ap.add_argument("--target-id", help="override target application bundle identifier")
    ap.add_argument("--springboard", action="store_true", help="boot the platform shell and install the host app through simbridge")
    ap.add_argument("--install-app", action="append", default=[], metavar="APP",
                    help="install an additional app alongside the host app through simbridge (repeat for multiple apps)")
    ap.add_argument("--voiceover-groups", action="store_true", help="seed VoiceOver Groups navigation style and serve VoiceOver daemons on demand (14.INIX-815)")
    ap.add_argument("--sharesheet", action="store_true", help="serve PlugInKit on demand and configure curated LSHOST_XPC_PATHS for ShareSheet (14.INIX-815)")
    ap.add_argument("--check-voiceover", action="store_true", help="enable VoiceOver Groups and check navigation and audit output")
    ap.add_argument("--check-sharesheet", action="store_true", help="enable ShareSheet services and check UI test output")
    ap.add_argument("--require-test", action="append", default=[], metavar="METHOD",
                    help="require an individual XCTest method to pass (repeat for multiple methods)")
    ap.add_argument("--timeout", type=int, default=600, help="overall timeout in seconds")
    ap.add_argument("--test-timeout", type=int, default=None, help="per-test execution time allowance in seconds (sets XCTestConfiguration testTimeoutsEnabled + defaultTestExecutionTimeAllowance)")
    ap.add_argument("--device", help="simulator device name or identifier")
    ap.add_argument("--udid", help="simulator device UDID")
    a = ap.parse_args(argv)
    if a.self_test:
        self_test()
        return 0
    if not (a.host_app and a.xctest and a.work):
        ap.error("--host-app, --xctest, and --work are required (or use --self-test)")
    return run_xcuitest(a)


if __name__ == "__main__":
    sys.exit(main())
