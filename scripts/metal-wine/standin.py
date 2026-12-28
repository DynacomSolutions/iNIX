#!/usr/bin/env python3
"""`metal` and `metallib` stand-ins for the build pipeline (4.INIX-169): the command line Swift Build, SwiftPM or a harness builds for Apple's tools is passed to
Apple's metal.exe or metallib.exe under offline Wine (toolchain.py). Standard library only.

  metal -c [options] X.metal -o X.air          compile (Swift Build's CompileMetalFile)
  metal [options] A.air ... -o default.metallib  link (Swift Build's MetalLink; metal.exe links .air inputs itself)
  metallib A.air ... -o X.metallib             Apple's linker

Direct CLI invocation is also supported:
  python3 -I scripts/metal-wine/standin.py <tool> [args...]

Unix paths pass through unchanged (Wine maps them to Z:). `-isysroot DIR` is dropped because the Windows tool has no SDK and the Metal headers come with it.
Starting in Metal 3.0, Apple renamed `-std=macos-metal3.x` / `-std=osx-metal3.x` to `-std=metal3.x`; those prefixes are normalized for compatibility with metal.exe.
The dependency file (`-MF F`) is rewritten from Windows to Unix paths, and Z: paths in the diagnostics too, so Swift Build reads both.
A missing installer, Wine or tool is `metal: error: MESSAGE` with exit code 1. There is no other route to fall back to.
"""
import os, pathlib, re, subprocess, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import textures, toolchain

_METAL3_STD_RE = re.compile(r"^(?:macos|osx)-metal([3-9](?:\.\d+)?)$")
VALID_TOOLS = frozenset({
    "TextureConverter",
    "metal",
    "metallib",
    "metal-ar",
    "metal-as",
    "metal-config",
    "metal-dsymutil",
    "metal-libtool",
    "metal-link",
    "metal-lipo",
    "metal-lld",
    "metal-nm",
    "metal-objcopy",
    "metal-objdump",
    "metal-opt",
    "metal-ranlib",
    "metal-readobj",
    "metal-size",
    "metal-strip",
    "metal-vtool",
})


def _normalize_std(val):
    m = _METAL3_STD_RE.match(val)
    return f"metal{m.group(1)}" if m else val


def translate(argv):
    out, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a == "-isysroot":
            i += 2
            continue
        if a.startswith("-isysroot="):
            i += 1
            continue
        if a.startswith("-std="):
            out.append("-std=" + _normalize_std(a[5:]))
            i += 1
            continue
        if a == "-std" and i + 1 < len(argv):
            out.append("-std")
            out.append(_normalize_std(argv[i + 1]))
            i += 2
            continue
        out.append(a)
        i += 1
    return out


def fix_depfile(path):
    """Makefile dependency file written by Windows clang: `\\home\\x\\a.metal \\` -> `/home/x/a.metal \\` (line continuations stay)."""
    p = pathlib.Path(path)
    if not p.is_file(): return
    lines = []
    for l in p.read_text().splitlines():
        cont = l.endswith(" \\")
        body = l[:-2] if cont else l
        body = re.sub(r"[Zz]:(?=\\)", "", body).replace("\\", "/")
        lines.append(body + (" \\" if cont else ""))
    p.write_text("\n".join(lines) + "\n")


def native_texture(args):
    """4.INIX-601: TextureConverter is the native tc27 (scripts/texture-native, `--xcode=26` for Apple's Xcode 26.0 tool 4.0.200200); there is no Wine route any more (the Windows TextureConverter.exe
    reproduced 24 of the 68 fixture cases; tc27 reproduces 64 and refuses the rest with their cause). INIX_TC27 names the built binary (scripts/texture-native/build.sh); INIX_TC27_XCODE picks the release."""
    exe = os.environ.get("INIX_TC27")
    if not exe or not os.path.exists(exe):
        print("TextureConverter: error: INIX_TC27 must name a built tc27 (scripts/texture-native/build.sh)", file=sys.stderr); return 1
    r = subprocess.run([exe, "--xcode=" + os.environ.get("INIX_TC27_XCODE", "26")] + args, capture_output=True, text=True, timeout=600)
    sys.stdout.write(r.stdout); sys.stderr.write(r.stderr)
    return r.returncode


def main(tool, argv):
    if tool not in VALID_TOOLS:
        print(f"standin: error: unsupported tool '{tool}'", file=sys.stderr)
        return 2
    args = translate(argv)
    if tool == "TextureConverter":  # 4.INIX-232: refuse the (compressor, format) pairs that Apple's tool cannot do; the guard stays, the tool is tc27
        why = textures.guard(args)
        if why:
            print("TextureConverter: error: " + "; ".join(why), file=sys.stderr)
            return 1
        return native_texture(args)
    try:
        rc, out = toolchain.run_tool(tool + ".exe", args)
    except toolchain.ToolError as e:
        print(f"{tool}: error: {e}", file=sys.stderr)
        return 1
    (sys.stdout if rc == 0 and ("--version" in args or "-v" in args) else sys.stderr).write(out)
    for i, a in enumerate(args[:-1]):
        if a == "-MF": fix_depfile(args[i + 1])
    return rc


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: standin.py <tool> [args...]", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2:]))
