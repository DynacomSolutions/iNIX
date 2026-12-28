#!/usr/bin/env python3
"""Run macOS XCTest and Swift Testing bundles, hosted tests and AppKit UI tests under dxrun."""
import argparse
import os
import plistlib
import struct
import tempfile
from pathlib import Path
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def need(name):
    value = os.environ.get(name)
    if not value:
        raise SystemExit("macxctest: %s is not set" % name)
    return value


sys.path.insert(0, HERE)
import xcuitest_run  # noqa: E402
from ws752 import lsjobs  # noqa: E402


def executable(bundle):
    contents = Path(bundle) / "Contents"
    with (contents / "Info.plist").open("rb") as f:
        name = plistlib.load(f).get("CFBundleExecutable")
    if not isinstance(name, str) or not name or Path(name).name != name or name == "..":
        raise ValueError(f"invalid CFBundleExecutable in {bundle}")
    return contents / "MacOS" / name


def has_swift_tests(binary):
    """Swift's @Test macro emits discovery records, even in a mixed XCTest bundle.
    Check the arm64 Mach-O load commands, not a string in the source or the link to Testing."""
    with binary.open("rb") as f:
        magic, _, _, _, ncmds, size, _, _ = struct.unpack("<8I", f.read(32))
        if magic != 0xfeedfacf or size > os.fstat(f.fileno()).st_size - 32:
            raise ValueError(f"expected a 64-bit Mach-O test bundle: {binary}")
        end = 32 + size
        for _ in range(ncmds):
            start = f.tell()
            cmd, length = struct.unpack("<II", f.read(8))
            if length < 8 or start + length > end:
                raise ValueError(f"invalid load command in {binary}")
            if cmd == 0x19:  # LC_SEGMENT_64
                f.seek(start + 64)
                count, = struct.unpack("<I", f.read(4))
                if length != 72 + 80 * count:
                    raise ValueError(f"invalid section count in {binary}")
                for i in range(count):
                    f.seek(start + 72 + i * 80)
                    name, nbytes = struct.unpack("<16s24xQ", f.read(48))
                    if name.rstrip(b"\0") == b"__swift5_tests" and nbytes:
                        return True
            f.seek(start + length)
    return False


def verdict(log, swift):
    ok, note = xcuitest_run.parse_verdict(log)
    if not ok:
        return False, note
    # Apple's xctest can report a successful XCTest run before Swift Testing even starts.
    if swift and not any(int(n) and result == "passed" for n, result in xcuitest_run.SWIFT_RE.findall(log)):
        return False, "Swift Testing discovery records present but no passing Swift Testing summary"
    if "Test Suite 'All tests' started" in log and "Test Suite 'All tests' passed" not in log:
        return False, "incomplete XCTest run"
    return True, note


def private_root(root, work):
    """Only the session's /var/folders is writable. Never populate that cache in a shared root."""
    dest = work / "root"
    (dest / "var").mkdir(parents=True)
    for source, omit in ((root, "var"), (root / "var", "folders")):
        if not source.is_dir(): continue
        for child in source.iterdir():
            if child.name != omit:
                (dest / child.relative_to(root)).symlink_to(child)
    # CoreServices needs a private dirhelper hierarchy before AppKit can register the host.
    for subdir in ("0", "T", "C"):
        folder = dest / lsjobs.mac688.SYS_FOLDER / subdir
        folder.mkdir(mode=0o700, parents=True)
        (folder / "com.apple.coreservicesd").mkdir(mode=0o700)
    return dest


def hosted(args, work, dev, paths, client):
    cfg = work / "tests.xctestconfiguration"
    make = [need("INIX_DARWIN_RUN"), args.timeout, need("INIX_XCCONFIG_MACOS"), "make",
            cfg, args.xctest, args.xctest.stem]
    # The configuration writer does not need the CI job's securityd session.
    subprocess.run(make, env=dict(os.environ, **paths, DXRUN_SESSION=""), check=True)
    if not cfg.is_file():
        raise ValueError("xcconfig did not produce an XCTestConfiguration")
    client.update(DYLD_INSERT_LIBRARIES=dev + "/usr/lib/libXCTestBundleInject.dylib",
                  XCInjectBundleInto="unused", XCTestConfigurationFilePath=str(cfg))
    return [executable(args.host_app)]


def appkit(args, client):
    # testmanagerd in a fresh Mac guest has no system Accessibility grant. Give
    # the test access only to the AppKit app it starts, on its own socketpair.
    with (args.target_app / "Contents/Info.plist").open("rb") as f:
        identifier = plistlib.load(f).get("CFBundleIdentifier")
    if not identifier:
        raise ValueError(f"missing CFBundleIdentifier in {args.target_app}")
    agent = Path(need("INIX_APPKIT_AGENT")).resolve(strict=True)
    client.update(INIX_TARGET_APP_ID=identifier, INIX_APPKIT_EXECUTABLE=str(executable(args.target_app)),
                  INIX_APPKIT_AGENT=str(agent))
    print(f"macxctest: Swift AppKit driver for {identifier} (separate app process)", flush=True)
    return [need("INIX_XCTEST"), args.xctest]


def window_session(args, work, dev, paths, extra):
    # Set injection variables on the client only. Leave the session services unchanged.
    client = {**extra, **paths, "NSUnbufferedIO": "YES", "INIX_DXRUN": "1"}
    program = appkit(args, client) if args.target_app else hosted(args, work, dev, paths, client)
    root = private_root(Path(need("DXROOT")).resolve(), work)
    jobs, env = lsjobs.launch(str(root))
    ls, ws = need("INIX_LSHOST_MACOS"), need("INIX_WSHOST_MACOS")
    (work / "home").mkdir()
    env = dict(os.environ, **env, MACHBROKER=need("INIX_MACHBROKER"), DXROOT=str(root), DXRUN_SESSION="",
               HOME=str(work / "home"), TMPDIR=str(work), DXRUN_TASKTOKENS="1", DXRUN_LAUNCHD=ls + "," + ws,
               LSHOST_QUIET="1", LSHOST_CLIENT_EXIT="1")
    cmd = ["sh", os.path.join(HERE, "broker.sh"), need("INIX_DARWIN_RUN"), args.timeout,
           ls, *jobs, "--", ws, *(k + "=" + v for k, v in client.items()), *program]
    return cmd, env


def run(args):
    tool = need("INIX_XCTEST")
    dev = str(Path(tool).parents[2] / "Platforms/MacOSX.platform/Developer")
    paths = dict(DYLD_FRAMEWORK_PATH=dev + "/Library/Frameworks:" + dev + "/Library/PrivateFrameworks",
                 DYLD_LIBRARY_PATH=dev + "/usr/lib")
    extra = {k[12:]: v for k, v in os.environ.items() if k.startswith("TEST_RUNNER_") and k[12:]}
    swift = has_swift_tests(executable(args.xctest))
    args.work.mkdir(parents=True, exist_ok=True)
    log = args.work / "test.log"
    with tempfile.TemporaryDirectory(prefix="inix-test-") as w:
        if args.host_app or args.target_app:
            cmd, env = window_session(args, Path(w), dev, paths, extra)
        else:
            cmd = [need("INIX_DARWIN_RUN"), args.timeout, tool, args.xctest]
            env = {**os.environ, **extra, **paths}
        with log.open("w") as out:
            rc = subprocess.run(cmd, env=env, stdout=out, stderr=subprocess.STDOUT).returncode
    # Keep diagnostics, but do not count interleaved launchd logs as test output.
    with log.open(errors="replace") as f:
        text = "".join(line for line in f if not line.startswith(("wshost:", "lshost:")))
    sys.stdout.write(text)
    ok, note = verdict(text, swift)
    if rc or not ok:
        sys.stderr.write(f"macxctest: failed (exit {rc}, {note}), log: {log}\n")
        return rc or 1
    return 0


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--xctest", required=True, type=Path)
    app = p.add_mutually_exclusive_group()
    app.add_argument("--host-app", type=lambda s: Path(s).absolute())
    app.add_argument("--target-app", type=lambda s: Path(s).absolute())
    p.add_argument("--work", required=True, type=Path)
    p.add_argument("--timeout", type=int, default=1800)
    a = p.parse_args(argv)
    if a.timeout <= 0:
        p.error("--timeout must be positive")
    a.timeout = str(a.timeout)
    a.xctest = a.xctest.absolute()
    try:
        return run(a)
    except (OSError, ValueError, struct.error, subprocess.CalledProcessError) as e:
        sys.stderr.write(f"macxctest: {e}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
