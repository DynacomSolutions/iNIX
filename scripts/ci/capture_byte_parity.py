#!/usr/bin/env python3
"""Capture Apple outputs for byte comparisons. Run on a Mac with Xcode.

The two passes detect differences between repeated compiles. Keep all files
in the workflow artefact. Only hashes and build options belong in the tree.
"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
sys.path[:0] = [str(ROOT / "scripts" / name) for name in ("assets", "appletools", "bundle")]
import gen_omo_lab
import selftest_unified as catalogues
import xcode_projects

C_SOURCE = "int main(void) { return 0; }\n"


def record(directory, args, *, cwd=None, required=True):
    directory.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(args, cwd=cwd, capture_output=True)
    (directory / "stdout.txt").write_bytes(result.stdout)
    (directory / "stderr.txt").write_bytes(result.stderr)
    (directory / "rc").write_text(str(result.returncode) + "\n")
    print(directory.name, args[0], result.returncode, flush=True)
    if required and result.returncode:
        sys.stderr.buffer.write(result.stdout + result.stderr)
        result.check_returncode()
    return result.returncode


def assets(output, work):
    cases = {**catalogues.REFUSED, **catalogues.NOTED}
    for name, (make_files, platform, _) in cases.items():
        capture = output / "assets" / name
        path = work / "in" / (name + ".xcassets")
        source = catalogues.write(str(path), make_files())
        out = capture / "out"
        out.mkdir(parents=True)
        record(capture, ["xcrun", "actool", source, "--compile", str(out),
                         *catalogues.arguments(name, platform), *catalogues.symbolfiles(name, str(out)),
                         "--output-partial-info-plist", capture / "partial.plist",
                         "--output-format", "human-readable-text", "--errors", "--warnings", "--notices"],
               required=False)


def resources(output, work):
    lab = work / "olab"
    gen_omo_lab.write(str(lab))
    for name in [*gen_omo_lab.H, "T04", "Z27", "Z37"]:
        capture = output / "models" / name
        record(capture, ["xcrun", "momc", lab / (name + ".xcdatamodeld"), capture / "Lab.momd"])
    mapping = ROOT / "docs/research/artifacts/inix-127/oracle/wide/mapping/MapBare.xcmappingmodel"
    record(output / "map", ["xcrun", "mapc", mapping, output / "map" / "MapBare.cdm"])
    loc = EXAMPLES / "l10n-privacy"
    for path in [EXAMPLES / "consumer-ci/app/Info.plist", loc / "legacy/en.lproj/Localizable.strings"]:
        record(output / path.suffix[1:], ["plutil", "-convert", "binary1", "-o", output / path.name, path])
    record(output / "strings-catalogue", ["xcrun", "xcstringstool", "compile", "--output-directory",
                                         output / "strings-catalogue", loc / "catalog/Localizable.xcstrings"])
    for name in ("NotifyNoCategory", "NotifyNoOutlet", "NotifyImage"):
        folder = output / "watch" / name
        source = EXAMPLES / "ib-fixtures/watch624" / (name + ".storyboard")
        record(folder, ["xcrun", "ibtool", "--target-device", "watch", "--module", "WatchExt",
                        "--output-format", "human-readable-text", "--errors", "--warnings", "--notices",
                        "--compile", folder / "Interface.storyboardc", source], required=False)
    shader = EXAMPLES / "appletools-fixtures/Shader.metal"
    metal = output / "metal"
    if not record(metal, ["xcrun", "--sdk", "iphoneos", "metal", "-c", shader,
                          "-o", metal / "Shader.air"], required=False):
        record(output / "metallib", ["xcrun", "--sdk", "iphoneos", "metallib",
                                     metal / "Shader.air", "-o", metal / "Shader.metallib"])


def binary_commands(tool_dir, sdk, version):
    return [
        [tool_dir / "clang", "-target", "arm64-apple-ios17.0", "-isysroot", sdk, "-O2",
         "-fdebug-compilation-dir=.", "-c", "Probe.c", "-o", "Probe.o"],
        [tool_dir / "ld", "-arch", "arm64", "-platform_version", "ios", "17.0", version,
         "-syslibroot", sdk, "-o", "Probe", "Probe.o", "-lSystem"],
    ]


def binaries(output, work):
    sdk = subprocess.check_output(["xcrun", "--sdk", "iphoneos", "--show-sdk-path"], text=True).strip()
    version = subprocess.check_output(["xcrun", "--sdk", "iphoneos", "--show-sdk-version"], text=True).strip()
    tools = Path(subprocess.check_output(["xcrun", "--find", "clang"], text=True).strip()).parent
    (work / "Probe.c").write_text(C_SOURCE)
    for command in binary_commands(tools, sdk, version):
        record(output / command[0].name, command, cwd=work)
    for name in ("Probe.o", "Probe"):
        shutil.copy(work / name, output / name)
    project = work / "Throwaway.xcodeproj"
    project.mkdir()
    config = xcode_projects.project(xcode_projects.PROJECTS["Throwaway"])
    config = config.replace("Probe.swift", "Probe.c").replace("sourcecode.swift", "sourcecode.c.c")
    (project / "project.pbxproj").write_text(config)
    products = work / "products"
    record(output / "xcodebuild", ["xcodebuild", "-project", project, "-target", "Throwaway",
                                   "-sdk", "iphoneos", "-configuration", "Release",
                                   "CONFIGURATION_BUILD_DIR=" + str(products), "CODE_SIGNING_ALLOWED=NO",
                                   "DEBUG_INFORMATION_FORMAT=", "ARCHS=arm64", "build"])
    shutil.copytree(products / "Throwaway.app", output / "Throwaway.app")


def main(destination):
    for repeat in ("first", "second"):
        output = destination / repeat
        output.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            assets(output, work)
            resources(output, work)
            binaries(output, work)
    hashes = {str(f.relative_to(destination)): hashlib.sha256(f.read_bytes()).hexdigest()
              for f in sorted(destination.rglob("*")) if f.is_file()}
    (destination / "sha256.json").write_text(json.dumps(hashes, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
