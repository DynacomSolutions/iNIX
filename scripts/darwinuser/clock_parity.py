#!/usr/bin/env python3
"""Run the Swift early-return regression with an independent Linux clock.

Needs a Darwin root and Swift SDK. Run once per QEMU build or directly on
Linux arm64. No SDK or prebuilt Swift fixture is part of the repository.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import time


HERE = Path(__file__).resolve().parent
WAIT_NS = 200_000_000


def build(work):
    bundle = Path(os.environ.get("INIX_SWIFT_SDKS_PATH", "")) / "darwin.artifactbundle/Developer"
    sdk = bundle / "Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk"
    resources = bundle / "Toolchains/XcodeDefault.xctoolchain/usr/lib/swift"
    if not sdk.is_dir():
        sdk = Path(os.environ["INIX_SDK_MACOSX"])
    if not resources.is_dir():
        resources = Path(os.environ["INIX_SWIFT_RESOURCES"])
    exe = work / "ClockParity"
    subprocess.run([
        Path(os.environ["INIX_SWIFT_BIN"]) / "swiftc", "-parse-as-library", "-O",
        "-target", "arm64-apple-macos14.0", "-sdk", sdk, "-resource-dir", resources,
        "-module-cache-path", work / "modules", "-tools-directory", os.environ["INIX_LLVM_BIN"],
        "-use-ld=lld", "-Xlinker", "-no_adhoc_codesign", HERE / "fixtures/clock_parity.swift",
        "-o", exe,
    ], check=True)
    return exe


def check(exe):
    # Disable buffering in the conversation. A separate request after each
    # reply excludes Swift startup and previous waits from the host interval.
    with subprocess.Popen(["sh", HERE / "run.sh", "60", exe], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True, env=dict(os.environ, DXRUN_NO_SCOPE="1")) as proc:
        try:
            header = proc.stdout.readline().split()
            if header != ["timebase", "125", "3"]:
                raise ValueError(f"unexpected Mach timebase {header}")
            # The original failure was visible over 16 consecutive task
            # sleeps. The first sleep on its own can pass on a broken host.
            for kind, count in (("task", 16), ("continuous", 4), ("dispatch", 4)):
                for _ in range(count):
                    before = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
                    proc.stdin.write(f"{kind} {WAIT_NS}\n")
                    proc.stdin.flush()
                    row = proc.stdout.readline().split()
                    host = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW) - before
                    if len(row) != 5 or row[0] != kind:
                        raise ValueError(f"unexpected reply {row}")
                    absolute, continuous, dispatch, swift = map(int, row[1:])
                    clocks = [absolute * 125 // 3, continuous * 125 // 3, dispatch, swift]
                    print(f"{kind} host_ns={host} mach_ns={clocks[0]} continuous_ns={clocks[1]} "
                          f"dispatch_ns={dispatch} swift_ns={swift}", flush=True)
                    # A Mach tick spans 125/3 ns. Permit a single tick of
                    # quantisation, with no upper limit on scheduler delay.
                    if host < WAIT_NS or min(clocks) + 42 < WAIT_NS or max(clocks) > host + 42:
                        raise ValueError(f"{kind} wait or clock disagreement")
        finally:
            proc.stdin.close()
        if proc.wait():
            raise SystemExit(f"clock fixture exited {proc.returncode}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(build(Path(tmp)))
