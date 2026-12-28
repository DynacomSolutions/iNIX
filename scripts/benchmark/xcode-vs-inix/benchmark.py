#!/usr/bin/env python3
"""Build, sign and execute the same ARM64 workload on Xcode or iNIX."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1]
DARWIN = SCRIPTS / "darwinuser"
CATALOGUE = HERE / "Assets.xcassets"
sys.path[:0] = [str(HERE), str(SCRIPTS / "assets")]
import car  # noqa: E402
from standalone import make_static  # noqa: E402

HOSTS = {
    "xcode": ("Darwin", "arm64", "native macOS"),
    "linux-x86_64": ("Linux", "x86_64", "dxrun under QEMU"),
    "linux-arm64": ("Linux", "arm64", "native dxrun"),
}
STAGES = {
    "clang": "Compile C and Objective-C",
    "swift": "Compile Swift",
    "link": "Link Mach-O",
    "resources": "Compile resources",
    "sign": "Sign ad hoc",
    "execute": "Execute",
}
# Independent reference for @encode(Pixel) == "{Pixel=CCCC}" and the final
# frame of the integer filter. Any missing or extra stdout also fails.
EXPECTED = struct.pack("<II", 0xB7489AC3, 0x0530220E)
IDENTIFIER = "org.inix.benchmark"
DEPLOYMENT = "15.0"


def workload_hash():
    digest = hashlib.sha256()
    for path in sorted([HERE / name for name in ("main.c", "pixel.m", "palette.swift", "start.S")]
                       + list(CATALOGUE.rglob("Contents.json"))):
        digest.update(str(path.relative_to(HERE)).encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def host_id():
    machine = platform.machine().lower()
    if machine == "aarch64":
        machine = "arm64"
    for name, (system, arch, _) in HOSTS.items():
        if platform.system() == system and machine == arch:
            return name
    raise ValueError(f"unsupported host {platform.system()} {machine}")


def command(argv, cwd=None, env=None):
    proc = subprocess.run(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, check=True)
    return proc.stdout


def tool(name):
    path = shutil.which(name)
    if not path:
        raise ValueError(f"missing tool {name}")
    return path


def check_resource(path):
    data = path.read_bytes()
    renditions = car.parse(data)["renditions"]
    if len(renditions) != 1 or renditions[0]["facet"] != "AccentColor" or renditions[0]["layout"] != 1009:
        raise ValueError("expected exactly one AccentColor rendition")
    bom = car.Bom(data)
    value = bom.block(bom.tree("RENDITIONS")[0][1])
    # Compare the sRGB payload. CoreUI metadata can vary by Xcode release.
    colour = struct.unpack_from("<4d", value, len(value) - 32)
    if tuple(round(v, 6) for v in colour) != (0.2, 0.4, 0.8, 1.0):
        raise ValueError("wrong AccentColor components")
    return hashlib.sha256(data).hexdigest()


def prepare(host, root):
    mac = host == "xcode"
    env = os.environ.copy()
    if mac:
        def xcode(name):
            return command(["xcrun", "--sdk", "macosx", "--find", name]).decode().strip()

        env["SDKROOT"] = command(["xcrun", "--sdk", "macosx", "--show-sdk-path"]).decode().strip()
        clang, swift = xcode("clang"), xcode("swiftc")
        resources = [xcode("actool"), CATALOGUE, "--platform", "macosx", "--compile", "."]
        execute = ["./render"]
        versions = {"xcode": command(["xcodebuild", "-version"]).decode().strip()}
    else:
        clang, swift = tool("clang"), tool("swiftc")
        linker = tool("ld64.lld")
        resources = [sys.executable, "-I", SCRIPTS / "assets/maccar.py", CATALOGUE, "--xcode", "27", "--compile", "."]
        for key in list(env):
            if key.startswith("DXRUN_") or key in ("DXTRAP", "QEMU_CPU", "SDKROOT"):
                env.pop(key)
        env.update(CC=clang, DXRUN=str(root / "dxrun"), QEMU_LD_PREFIX="/")
        command(["sh", DARWIN / "build.sh", env["DXRUN"]], env=env)
        execute = ["sh", DARWIN / "run.sh", "0", "/render"]
        versions = {"lld": command([tool("ld64.lld"), "--version"]).decode().splitlines()[0]}
        if host == "linux-x86_64":
            env["QEMU"] = tool(env.get("QEMU") or "qemu-aarch64")
            versions["qemu"] = command([env["QEMU"], "--version"]).decode().splitlines()[0]
        else:
            env.pop("QEMU", None)
    for name, binary in (("clang", clang), ("swift", swift)):
        versions[name] = command([binary, "--version"]).decode().splitlines()[0]
    resources += ["--minimum-deployment-target", DEPLOYMENT]

    def trial(work):
        env["DXROOT"] = str(work)
        target = f"arm64-apple-macos{DEPLOYMENT}" if mac else "arm64-apple-none-macho"
        exe = work / "render"
        timings = {}

        def stage(name, args, finish=None):
            start = time.perf_counter_ns()
            output = command(args, work, env)
            if finish:
                finish(exe)
            timings[name] = (time.perf_counter_ns() - start) / 1e9
            return output

        start = time.perf_counter_ns()
        stage("clang", [clang, "-target", target, "-O2", "-ffreestanding", "-fno-stack-protector",
                        "-c", HERE / "main.c", HERE / "pixel.m"])
        if mac:
            swift_args = [swift, "-wmo", "-parse-as-library", "-O", "-target", target,
                          "-module-name", "Palette", "-c", HERE / "palette.swift", "-o", "palette.o"]
        else:
            swift_args = [swift, "-enable-experimental-feature", "Embedded", "-wmo", "-parse-as-library",
                          "-O", "-target", "arm64-apple-none-macho", "-module-name", "Palette",
                          "-c", HERE / "palette.swift", "-o", "palette.o"]
        stage("swift", swift_args)
        objects = ["main.o", "pixel.o", "palette.o"]
        if mac:
            stage("link", [clang, "-target", target, "-Wl,-dead_strip,-no_adhoc_codesign",
                           "-L", f"{env['SDKROOT']}/usr/lib/swift", "-lswiftCore",
                           *objects, "-o", "render"])
        else:
            stage("link", [linker, "-arch", "arm64", "-platform_version", "macos", DEPLOYMENT,
                           DEPLOYMENT, "-dead_strip", "-e", "_start", "-no_adhoc_codesign", "-headerpad",
                           "400", *objects, root / "start.o", "-o", "render"], make_static)
        stage("resources", resources)
        if mac:
            stage("sign", ["codesign", "--force", "--sign", "-", "--identifier", IDENTIFIER, exe])
        else:
            stage("sign", [sys.executable, "-I", DARWIN / "adhocsign.py", "sign", exe,
                           "--identifier", IDENTIFIER])
        end_build = time.perf_counter_ns()
        result = stage("execute", execute)
        timings["total"] = (time.perf_counter_ns() - start) / 1e9
        timings["build"] = (end_build - start) / 1e9
        if result != EXPECTED:
            raise ValueError(f"wrong executable output {result.hex()}, expected {EXPECTED.hex()}")
        if struct.unpack_from("<II", exe.read_bytes(), 0) != (0xFEEDFACF, 0x0100000C):
            raise ValueError("expected a thin ARM64 Mach-O")
        if mac:
            command(["codesign", "--verify", "--strict", exe])
        else:
            command([sys.executable, "-I", DARWIN / "adhocsign.py", "verify", exe])
        resource = check_resource(work / "Assets.car")
        return timings, resource

    if not mac:
        # This is the platform startup object, analogous to the system
        # entry code supplied by the Mac. Build it once alongside dxrun.
        command([clang, "-target", "arm64-apple-none-macho", "-c", HERE / "start.S",
                 "-o", root / "start.o"], env=env)
    return versions, trial


def benchmark(host, samples):
    if host != host_id():
        raise ValueError(f"requested {host}, running on {host_id()}")
    if samples < 1:
        raise ValueError("a run needs at least one measured sample")
    rows = []
    resources = []
    with tempfile.TemporaryDirectory(prefix="inix-bench-") as folder:
        root = Path(folder)
        versions, trial = prepare(host, root)
        for i in range(samples + 1):
            work = root / str(i)
            work.mkdir()
            times, resource = trial(work)
            if i:  # One unmeasured warm-up. Every build has an empty output directory.
                rows.append(times)
                resources.append(resource)
    system, arch, engine = HOSTS[host]
    return {
        "schema": 1, "host": host, "os": system, "architecture": arch, "engine": engine,
        "os_release": platform.release(), "tools": versions, "workload_sha256": workload_hash(),
        "commit": command(["git", "rev-parse", "HEAD"], HERE).decode().strip(),
        "warmups": 1, "samples_seconds": rows, "stdout_hex": EXPECTED.hex(),
        "resource_sha256": resources, "colour": "AccentColor #3366ccff", "signature_verified": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", choices=HOSTS, help="require this host, or detect it locally")
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    row = benchmark(args.host or host_id(), args.samples)
    args.output.write_text(json.dumps(row, indent=2, sort_keys=True, allow_nan=False) + "\n")
    print(f"{row['host']}: {len(row['samples_seconds'])} validated samples in {args.output}")


if __name__ == "__main__":
    main()
