#!/usr/bin/env python3
"""Test the actual ARM64 Darwin clock and compare identical ELF and Mach-O loops.

The default is native Linux ARM64. --qemu is an explicit x86 Linux correctness
control. Neither path uses Apple files. For the real Swift test see clock_parity.py.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import runpy
import statistics
import struct
import subprocess
import tempfile
import time


HERE = Path(__file__).resolve().parent
SOURCE = HERE / "fixtures/arm64_clock.S"
MACH_HZ = 24_000_000


def build(work, steps):
    cc = os.environ.get("CC", "clang")
    flags = [cc, f"-DITERATIONS={steps}"]
    elf = work / "linux"
    subprocess.run([*flags, "--target=aarch64-linux-gnu", "-fuse-ld=lld", "-static", "-nostdlib",
                    SOURCE, "-o", elf], check=True)
    # Use the same minimal LC_UNIXTHREAD wrapper as the PAC fixture, with
    # CPU_SUBTYPE_ARM64_ALL. The executable has no dynamic loader dependency.
    macho = runpy.run_path(str(HERE / "pac676.py"))
    for name, extra in (("wait", ["-DCLOCK_PROBE"]), ("loop", []),
                        ("relative", ["-DKQUEUE_PROBE"]), ("absolute", ["-DKQUEUE_PROBE", "-DABSOLUTE"])):
        obj = work / f"{name}.o"
        subprocess.run([*flags, "--target=arm64-apple-macos14", *extra, "-c", SOURCE, "-o", obj], check=True)
        path = work / name
        path.write_bytes(macho["wrap"](macho["text_of"](obj.read_bytes()), subtype=0))
        path.chmod(0o755)


def invoke(command, env, fmt):
    start = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
    proc = subprocess.run(command, stdout=subprocess.PIPE, env=env, check=True, timeout=60)
    wall = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW) - start
    return struct.unpack(fmt, proc.stdout), wall


def check_wait(name, elapsed, wall):
    # Allow a single tick of rounding in the Linux clock bracket.
    if elapsed < 100_000_000 or wall < 100_000_000 or elapsed > wall + 42:
        raise ValueError(f"{name}: guest elapsed {elapsed} ns outside host bracket {wall} ns")


def benchmark(work, args):
    build(work, args.iterations)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DXRUN", "DXTRAP", "QEMU"))}
    dxrun = os.environ.get("DXRUN")
    if not dxrun:
        dxrun = work / "dxrun"
        subprocess.run(["sh", HERE / "build.sh", dxrun], stdout=subprocess.DEVNULL, check=True)
    env.update(DXRUN=str(dxrun), DXROOT=str(work), DXRUN_NO_SCOPE="1", DXRUN_CACHE="0")
    elf = [work / "linux"]
    if args.qemu:
        cpu = os.environ.get("DXRUN_QEMU_CPU", "neoverse-n2,pauth-impdef=on")
        env.update(QEMU=args.qemu, DXRUN_QEMU_CPU=cpu)
        elf = [args.qemu, "-cpu", cpu, *elf]
    launch = ["sh", args.launcher, "0"]
    (hz, _, reference), _ = invoke(elf, env, "<3Q")
    # The guest starts and ends the timed wait inside the host bracket.
    row, host = invoke([*launch, "/wait"], dict(env, DXRUN_PATCH_CHECK="1"), "<II8Q")
    numer, denom, switches, freq, a, c, t, t2, c2, a2 = row
    if (numer, denom, switches, freq) != (125, 3, 0x101 if hz == MACH_HZ else 0, MACH_HZ):
        raise ValueError(f"wrong timebase or commpage mode for {hz} Hz: {row}")
    if not (a <= c <= t < t2 <= c2 <= a2 and t2 - t >= MACH_HZ // 10):
        raise ValueError(f"non-monotonic clock or early mach_wait_until: {row}")
    guest = (a2 - a) * numer // denom
    check_wait("mach_wait_until", guest, host)
    timers = {}
    for name in ("absolute", "relative"):
        (start, end), wall = invoke([*launch, f"/{name}"], env, "<2Q")
        elapsed = (end - start) * numer // denom
        check_wait(name, elapsed, wall)
        timers[name] = {"guest_ns": elapsed, "process_ns": wall}

    # Interleave matched runs, reversing their order on alternate pairs.
    # One untimed warm-up per executable. No timing threshold on a shared runner.
    cases = {"linux": elf, "dxrun": [*launch, "/loop"]}
    loop_ns = {name: [] for name in cases}
    process_ns = {name: [] for name in cases}
    for pair in range(args.runs + 1):
        for name in list(cases)[::1 if pair % 2 else -1]:
            (rate, ticks, result), wall = invoke(cases[name], env, "<3Q")
            if result != reference or rate != (hz if name == "linux" else MACH_HZ) or ticks == 0:
                raise ValueError(f"unexpected {name} loop result: {rate}, {ticks}, {result}")
            if pair:
                loop_ns[name].append(ticks * 1_000_000_000 // rate)
                process_ns[name].append(wall)
    median = {name: statistics.median(times) for name, times in loop_ns.items()}
    return dict(mode="qemu-control" if args.qemu else "native-arm64", linux_hz=hz, mach_hz=freq,
                timebase=[numer, denom], page_size=os.sysconf("SC_PAGE_SIZE"), mach_wait_ns=guest,
                wait_process_ns=host, kqueue=timers, iterations=args.iterations, result=hex(reference), loop_ns=loop_ns,
                process_ns=process_ns, median_loop_ns=median, dxrun_over_linux=median["dxrun"] / median["linux"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launcher", type=Path, default=HERE / "run.sh", help="run.sh or installed darwin-run")
    parser.add_argument("--qemu", help="QEMU binary on x86 Linux, for correctness only")
    parser.add_argument("--runs", type=int, default=5, help="measured pairs after warm-up")
    parser.add_argument("--iterations", type=int, default=1 << 24, help="loop iterations in each process")
    args = parser.parse_args()
    if args.runs < 1 or not 1 <= args.iterations <= 0xffffffff:
        parser.error("use a positive pair count and a positive 32-bit iteration count")
    native = platform.machine() in ("aarch64", "arm64")
    if platform.system() != "Linux" or native == bool(args.qemu):
        parser.error("requires native Linux ARM64, or Linux x86 with --qemu PATH")
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(benchmark(Path(tmp), args), sort_keys=True))


if __name__ == "__main__":
    main()
