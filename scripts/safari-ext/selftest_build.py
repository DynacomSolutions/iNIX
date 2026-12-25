#!/usr/bin/env python3
"""10.INIX-746 self-test: the consumer's Safari Web Extension build line on Linux. It needs the xcodeproj toolchain (inix-xcodebuild), so it is a toolchain cell.

Usage: python3 -I scripts/safari-ext/selftest_build.py [WORK]     (exit 0 and `safari-ext build selftest: ok` on success)
  WORK  a folder for the project, the derived data and build.log (default: a new folder under $TMPDIR, removed at the end; a given WORK is kept)
  INIX_XCODEBUILD  the inix-xcodebuild wrapper (components: swift xcodeproj of .github/actions/setup); else `inix-xcodebuild` on PATH

It runs the converter on examples/safari-web-extension/web with the consumer's flags, then the consumer's build line
  inix-xcodebuild -project OUT/NAME/NAME.xcodeproj -scheme NAME -configuration Debug -destination 'platform=macOS'
                  CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO build
and checks the exit code, `** BUILD SUCCEEDED **` and the product against the Mac record of the same build
(docs/research/artifacts/inix-746/converter-record.txt, sections PRODUCTS, APP INFO, APPEX INFO and MACHO, Xcode 27.0 on macOS 26.5):
  * the product folder lists the same files and folders (Xcode's debug dylib split, NAME.debug.dylib and __preview.dylib, may be there or not);
  * both Info.plist files equal the record's, apart from the host and Xcode release keys (BuildMachineOSBuild, DTXcode, DTXcodeBuild);
  * each executable is an arm64 Mach-O with one LC_BUILD_VERSION for macOS, minos as the record (the app 26.5, the extension 12.0), SDK 27.x;
  * the web files in the app and the extension equal the source files; the folder has no _CodeSignature.
"""
import os, plistlib, re, shutil, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
CONVERT = os.path.join(HERE, "convert.py")
SRC = os.path.join(REPO, "examples", "safari-web-extension", "web")
RECORD = os.path.join(REPO, "docs", "research", "artifacts", "inix-746", "converter-record.txt")
NAME = "Acorn Browser Connector"
EXT = NAME + " Extension"
FLAGS = ["--app-name", NAME, "--bundle-identifier", "dev.acorn.Acorn-Browser-Connector", "--macos-only", "--swift", "--no-open", "--no-prompt", "--copy-resources", "--force"]
HOST_KEYS = {"BuildMachineOSBuild", "DTXcode", "DTXcodeBuild"}  # the Mac's macOS build and the Xcode release (record: 27.0, setup pins 27.1)
LC_BUILD_VERSION, PLATFORM_MACOS, CPU_ARM64 = 0x32, 1, 0x0100000C
SPLIT = re.compile(r"(\.debug\.dylib|/__preview\.dylib)$")  # Xcode's debug dylib split of a Debug build: the Linux build has it only when the stub executor libraries are in the developer folder


def must(cond, msg):
    if not cond:
        raise AssertionError(msg)


def record():
    """{section: text} of the Mac record (`=== INIX-746 NAME` markers)."""
    must(os.path.isfile(RECORD), f"the Mac record {os.path.relpath(RECORD, REPO)} is missing")
    out, cur = {}, None
    for ln in open(RECORD, encoding="utf-8", errors="replace").read().split("\n"):
        m = re.match(r"^=== INIX-746 (.*)$", ln)
        if m:
            cur = None if m.group(1).startswith("TEXT ") else m.group(1)  # a TEXT section names a file and is not needed here
            if cur: out[cur] = []
        elif cur:
            out[cur].append(ln)
    return {k: "\n".join(v).strip("\n") for k, v in out.items()}


def record_macho(text):
    """{product-relative executable: (platform, minos, sdk)} from the MACHO section (`--- PATH`, then `platform N`, `minos X.Y`, `sdk X.Y`)."""
    out, cur = {}, None
    for ln in text.split("\n"):
        m = re.match(r"^--- (\S.*)$", ln)
        if m and not m.group(1).startswith("codesign"):
            cur = m.group(1); out[cur] = {}
        elif ln.startswith("--- codesign"):
            cur = None
        elif cur:
            m = re.match(r"^\s*(platform|minos|sdk) (\S+)$", ln)
            if m: out[cur][m.group(1)] = m.group(2)
    return out


def ver(v):
    return tuple(int(x) for x in v.split("."))


def macho(path):
    """(cpu type, [(platform, minos, sdk)] of the LC_BUILD_VERSION commands) of a thin 64-bit little-endian Mach-O."""
    b = open(path, "rb").read()
    must(len(b) > 32 and struct.unpack_from("<I", b)[0] == 0xFEEDFACF, f"{path} is not a thin 64-bit Mach-O")
    cpu, _, _, _, ncmds, _, _, _ = struct.unpack_from("<iiIIIIII", b, 4)
    off, builds = 32, []
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", b, off)
        if cmd == LC_BUILD_VERSION:
            plat, minos, sdk, _ = struct.unpack_from("<IIII", b, off + 8)
            builds.append((plat, (minos >> 16, (minos >> 8) & 255), (sdk >> 16, (sdk >> 8) & 255)))
        off += size
    return cpu & 0xFFFFFFFF, builds


def tree(root):
    """Sorted paths below root, `./` first, as `find . | sort` of the record lists them."""
    out = ["."]
    for d, dirs, files in os.walk(root):
        out += ["./" + os.path.relpath(os.path.join(d, n), root) for n in dirs + files]
    return sorted(out)


def same_plist(got, want, what):
    g = {k: v for k, v in got.items() if k not in HOST_KEYS}
    w = {k: v for k, v in want.items() if k not in HOST_KEYS}
    must(g == w, f"{what} differs from the Mac record:\n  only in the record: {sorted(set(w) - set(g))}\n  only here: {sorted(set(g) - set(w))}\n"
                 f"  other values: {sorted((k, g[k], w[k]) for k in set(g) & set(w) if g[k] != w[k])}")


def main():
    keep = len(sys.argv) > 1
    work = os.path.abspath(sys.argv[1]) if keep else tempfile.mkdtemp(prefix="safari-ext-build-", dir=os.environ.get("TMPDIR") or None)
    xb = os.environ.get("INIX_XCODEBUILD") or shutil.which("inix-xcodebuild")
    if not xb:
        print("safari-ext build selftest: inix-xcodebuild not found (INIX_XCODEBUILD or PATH; components: swift xcodeproj)", file=sys.stderr)
        return 2
    try:
        rec = record()
        if keep:
            shutil.rmtree(work, ignore_errors=True)
        out, dd = os.path.join(work, "OUT"), os.path.join(work, "dd")
        os.makedirs(work, exist_ok=True)
        p = subprocess.run([sys.executable, "-I", CONVERT, SRC, "--project-location", out] + FLAGS, capture_output=True, text=True, timeout=300)
        must(p.returncode == 0, f"convert failed: {p.returncode}\n{p.stdout}{p.stderr}")
        proj = os.path.join(out, NAME, NAME + ".xcodeproj")
        argv = [xb, "-project", proj, "-scheme", NAME, "-configuration", "Debug", "-destination", "platform=macOS", "-derivedDataPath", dd,
                "CODE_SIGNING_ALLOWED=NO", "CODE_SIGNING_REQUIRED=NO", "build"]
        p = subprocess.run(argv, capture_output=True, text=True, timeout=3300)
        log = os.path.join(work, "build.log")
        open(log, "w").write(p.stdout + p.stderr)
        must(p.returncode == 0, f"inix-xcodebuild exit {p.returncode} (log {log}):\n{(p.stdout + p.stderr)[-3000:]}")
        must("** BUILD SUCCEEDED **" in p.stdout.splitlines(), f"no `** BUILD SUCCEEDED **` line (log {log})")

        found = sorted({d for d, dirs, _ in os.walk(dd) if os.path.basename(d) == "Debug" and os.path.basename(os.path.dirname(d)) == "Products"})
        must(len(found) == 1 and os.path.isdir(os.path.join(found[0], NAME + ".app")), f"want one Products/Debug folder with {NAME}.app under the derived data folder, got {found}")
        prod = found[0]
        app = os.path.join(prod, NAME + ".app")
        appex = os.path.join(app, "Contents", "PlugIns", EXT + ".appex")

        # the product folder: the record's PRODUCTS list
        want = sorted(x for x in rec["PRODUCTS"].split("\n") if x.strip() and not SPLIT.search(x))
        have = [x for x in tree(prod) if not SPLIT.search(x)]
        must(want == have, "product folder differs from the Mac record (PRODUCTS):\n  only in the record: %s\n  only here: %s" % (sorted(set(want) - set(have)), sorted(set(have) - set(want))))
        must(not any("_CodeSignature" in x for x in tree(prod)), "a _CodeSignature folder in an unsigned build")

        # Info.plist of the app and of the embedded extension, and of the extension's copy beside the app
        want_app = plistlib.loads(rec["APP INFO"].encode())
        want_ext = plistlib.loads(rec["APPEX INFO"].encode())
        same_plist(plistlib.load(open(os.path.join(app, "Contents", "Info.plist"), "rb")), want_app, "app Info.plist")
        same_plist(plistlib.load(open(os.path.join(appex, "Contents", "Info.plist"), "rb")), want_ext, "embedded extension Info.plist")
        same_plist(plistlib.load(open(os.path.join(prod, EXT + ".appex", "Contents", "Info.plist"), "rb")), want_ext, "extension Info.plist beside the app")
        ns = want_ext["NSExtension"]
        must(ns["NSExtensionPointIdentifier"] == "com.apple.Safari.web-extension", ns)

        # arm64 Mach-O files with the macOS build version of the record
        for rel, w in sorted(record_macho(rec["MACHO"]).items()):
            cpu, builds = macho(os.path.join(prod, rel))
            must(cpu == CPU_ARM64, f"{rel}: not arm64 (cpu {cpu:#x})")
            must(len(builds) == 1 and builds[0][0] == PLATFORM_MACOS, f"{rel}: LC_BUILD_VERSION {builds}, want one for macOS")
            must(builds[0][1] == ver(w["minos"]), f"{rel}: minos {builds[0][1]}, record {w['minos']}")
            must(builds[0][2][0] == ver(w["sdk"])[0], f"{rel}: SDK {builds[0][2]}, record {w['sdk']}")
        must(len(record_macho(rec["MACHO"])) == 2, "the record's MACHO section does not name two executables")

        # the web files reach the app (Resources) and the extension (the folder copy) unchanged
        res = os.path.join(out, NAME, NAME, "Resources")
        for d, _, fs in os.walk(res):
            for f in fs:
                rel = os.path.relpath(os.path.join(d, f), res)
                must(open(os.path.join(app, "Contents", "Resources", rel), "rb").read() == open(os.path.join(res, rel), "rb").read(), f"app resource {rel} differs from the source")
        n = 0
        for d, _, fs in os.walk(SRC):
            for f in fs:
                rel = os.path.relpath(os.path.join(d, f), SRC); n += 1
                must(open(os.path.join(appex, "Contents", "Resources", rel), "rb").read() == open(os.path.join(SRC, rel), "rb").read(), f"extension resource {rel} differs from the source")
        must(n >= 6, f"fixture too small ({n} files)")
        print("safari-ext build selftest: ok")
        return 0
    except AssertionError as e:
        print("safari-ext build selftest: FAIL: %s" % e, file=sys.stderr)
        return 1
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
