#!/usr/bin/env python3 -I
"""Assemble an .xcframework on Linux, with a minimal universal (fat) Mach-O writer (INIX-015).

  make_xcframework.py create SPEC.json OUT.xcframework
  make_xcframework.py fat OUT IN [IN...]
  make_xcframework.py --self-test

SPEC.json: {"slices": [{"platform": "ios", "variant": "simulator", "kind": "library"|"framework",
    "inputs": ["thin-or-fat.a", ...], "headers": "dir", "framework": "Name.framework"}]}
`platform` is ios, macos, tvos, watchos or xros. `variant` is omitted, "simulator" or "maccatalyst".
`inputs` are thin or universal Mach-O files or static archives of one kind; their architectures are merged.
`library`: the result is `<id>/<basename of the first input>` plus `<id>/Headers`. `framework`: `framework` is a
template bundle; its binary is replaced by the merged inputs. The slice id follows Xcode: `ios-arm64-simulator`. No x86_64 input is accepted (10.INIX-940: iNIX builds arm64 Apple targets only).
There is no `lipo` or `xcodebuild -create-xcframework` on Linux, hence this tool. Not verified against Xcode itself.
"""
import json, os, plistlib, shutil, struct, subprocess, sys, tempfile

FAT_MAGIC = 0xCAFEBABE
MH_MAGIC = 0xFEEDFACE
MH_MAGIC_64 = 0xFEEDFACF
CPU = {(0x0100000C, 0): "arm64", (0x0100000C, 2): "arm64e", (0x0200000C, 1): "arm64_32"}
CPU_TYPE_X86_64 = 0x01000007
CPU_REV = {v: k for k, v in CPU.items()}
ALIGN = {"arm64": 14, "arm64e": 14, "arm64_32": 14}  # log2: 16 KiB for arm64/arm64e/arm64_32, 4 KiB otherwise, as lipo does
PLATFORMS = {"ios", "macos", "tvos", "watchos", "xros"}


def arch_of(cputype, subtype):
    if cputype == CPU_TYPE_X86_64:
        raise SystemExit("make_xcframework: x86_64 is not supported: iNIX builds arm64 Apple targets only (10.INIX-940)")
    k = (cputype, subtype & 0x00FFFFFF)
    if k not in CPU:
        raise SystemExit(f"unsupported cputype {cputype:#x} subtype {subtype:#x}")
    return CPU[k]


def thin_arch(data):
    """Architecture of a thin Mach-O object (64-bit, or 32-bit arm64_32) or of the first Mach-O member of an ar archive."""
    if len(data) >= 12 and struct.unpack("<I", data[:4])[0] in (MH_MAGIC_64, MH_MAGIC):
        return arch_of(*struct.unpack("<II", data[4:12]))
    if data[:8] == b"!<arch>\n":
        pos = 8
        while pos + 60 <= len(data):
            name, size = data[pos:pos + 16].decode().strip(), int(data[pos + 48:pos + 58])
            body = data[pos + 60:pos + 60 + size]
            if name.startswith("#1/"):  # BSD long name: the name precedes the member data
                n = int(name[3:])
                body = body[n:]
            if len(body) >= 12 and struct.unpack("<I", body[:4])[0] in (MH_MAGIC_64, MH_MAGIC):
                return arch_of(*struct.unpack("<II", body[4:12]))
            pos += 60 + size + (size & 1)
        raise SystemExit("archive holds no supported Mach-O member")
    raise SystemExit("not a Mach-O object, fat file or ar archive")


def split_fat(data):
    """[(arch, bytes)] of a fat file, or [(arch, data)] for a thin input."""
    if struct.unpack(">I", data[:4])[0] != FAT_MAGIC:
        return [(thin_arch(data), data)]
    n = struct.unpack(">I", data[4:8])[0]
    out = []
    for i in range(n):
        ct, st, off, size, _ = struct.unpack(">IIIII", data[8 + 20 * i:28 + 20 * i])
        out.append((arch_of(ct, st), data[off:off + size]))
    return out


def merge(paths):
    """Universal file bytes for the architectures found in `paths` (one slice per architecture)."""
    slices = {}
    for p in paths:
        for arch, blob in split_fat(open(p, "rb").read()):
            if arch in slices:
                raise SystemExit(f"architecture {arch} appears twice ({p})")
            slices[arch] = blob
    if not slices:
        raise SystemExit("no inputs")
    if len(slices) == 1:
        return next(iter(slices.values())), sorted(slices)
    order = sorted(slices)
    off = 8 + 20 * len(order)
    table, body = b"", b""
    for a in order:
        al = ALIGN.get(a, 12)
        pad = (-off) % (1 << al)
        body += b"\0" * pad
        off += pad
        ct, st = CPU_REV[a]
        table += struct.pack(">IIIII", ct, st, off, len(slices[a]), al)
        body += slices[a]
        off += len(slices[a])
    return struct.pack(">II", FAT_MAGIC, len(order)) + table + body, order


def slice_id(platform, archs, variant):
    return f"{platform}-{'_'.join(archs)}" + (f"-{variant}" if variant else "")


def create(spec, out):
    if os.path.exists(out):
        raise SystemExit(f"{out} exists")
    libs, seen = [], set()
    os.makedirs(out)
    for s in spec["slices"]:
        platform, variant = s["platform"], s.get("variant")
        if platform not in PLATFORMS:
            raise SystemExit(f"unknown platform {platform}")
        if variant not in (None, "simulator", "maccatalyst"):
            raise SystemExit(f"unknown variant {variant}")
        data, archs = merge(s["inputs"])
        sid = slice_id(platform, archs, variant)
        if sid in seen:
            raise SystemExit(f"duplicate slice {sid}")
        seen.add(sid)
        d = os.path.join(out, sid)
        os.makedirs(d)
        entry = {"LibraryIdentifier": sid, "SupportedArchitectures": archs, "SupportedPlatform": platform}
        if variant:
            entry["SupportedPlatformVariant"] = variant
        if s.get("kind", "library") == "library":
            name = os.path.basename(s["inputs"][0])
            open(os.path.join(d, name), "wb").write(data)
            entry["LibraryPath"] = name
            if s.get("headers"):
                shutil.copytree(s["headers"], os.path.join(d, "Headers"), symlinks=True)
                entry["HeadersPath"] = "Headers"
        else:
            fw = os.path.basename(s["framework"].rstrip("/"))
            shutil.copytree(s["framework"], os.path.join(d, fw), symlinks=True)
            bin_rel = os.path.join(fw, "Versions/A", fw[:-10]) if os.path.isdir(os.path.join(d, fw, "Versions")) else os.path.join(fw, fw[:-10])
            open(os.path.join(d, bin_rel), "wb").write(data)  # follows symlinks only if the target is a regular file
            entry["LibraryPath"] = fw
            entry["BinaryPath"] = os.path.join(fw, fw[:-10]) if not os.path.isdir(os.path.join(d, fw, "Versions")) else os.path.join(fw, "Versions/A", fw[:-10])
        libs.append(entry)
    with open(os.path.join(out, "Info.plist"), "wb") as f:
        plistlib.dump({"AvailableLibraries": libs, "CFBundlePackageType": "XFWK", "XCFrameworkFormatVersion": "1.0"}, f)
    return [e["LibraryIdentifier"] for e in libs]


# ---- self-test ----

def fake_macho(arch, tail=b""):
    ct, st = CPU_REV[arch]
    magic = MH_MAGIC if arch == "arm64_32" else MH_MAGIC_64
    return struct.pack("<IIIIIIII", magic, ct, st, 1, 0, 0, 0, 0) + tail


def fake_archive(obj):
    """ar archive with a BSD-style long-named member, like llvm-libtool-darwin writes."""
    name = b"b.o\0"
    size = len(name) + len(obj)
    hdr = b"#1/4".ljust(16) + b"0".ljust(12) + b"0".ljust(6) + b"0".ljust(6) + b"644".ljust(8) + str(size).encode().ljust(10) + b"`\n"
    body = name + obj
    return b"!<arch>\n" + hdr + body + (b"\n" if size & 1 else b"")


def self_test():
    root = tempfile.mkdtemp(prefix="mkxcf-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        def w(rel, data):
            p = os.path.join(root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "wb").write(data)
            return p
        a = w("a/libX.a", fake_archive(fake_macho("arm64", b"A" * 33)))
        x = w("x/libX.a", fake_archive(fake_macho("arm64e", b"X" * 7)))   # the second architecture of a fat file (10.INIX-940: no x86_64)
        e = w("e/libX.a", fake_archive(fake_macho("arm64e", b"E")))
        o = w("o.o", fake_macho("arm64"))
        assert thin_arch(open(a, "rb").read()) == "arm64" and thin_arch(open(o, "rb").read()) == "arm64"
        fat, archs = merge([x, a])
        assert archs == ["arm64", "arm64e"], archs
        magic, n = struct.unpack(">II", fat[:8])
        assert magic == FAT_MAGIC and n == 2
        for i, (ct, st, off, size, al) in enumerate(struct.iter_unpack(">IIIII", fat[8:48])):
            assert off % (1 << al) == 0 and fat[off:off + size] == open([a, x][i], "rb").read(), i
        assert [s[0] for s in split_fat(fat)] == ["arm64", "arm64e"]
        assert merge([a])[0] == open(a, "rb").read()  # a single architecture stays thin
        for bad in ([a, a], [], [w("junk", b"hello world!")]):
            try:
                merge(bad)
            except SystemExit:
                continue
            raise AssertionError(f"accepted {bad}")
        # 10.INIX-940: an x86_64 input is refused with a message that names arm64
        x86 = w("x86/o.o", struct.pack("<IIIIIIII", MH_MAGIC_64, CPU_TYPE_X86_64, 3, 1, 0, 0, 0, 0))
        try:
            thin_arch(open(x86, "rb").read())
        except SystemExit as ex:
            assert "arm64" in str(ex) and "x86_64" in str(ex), ex
        else:
            raise AssertionError("x86_64 accepted")
        # xcframework layout and Info.plist
        hd = os.path.join(root, "hdr")
        os.makedirs(hd)
        open(os.path.join(hd, "X.h"), "w").write("int x;\n")
        spec = {"slices": [{"platform": "ios", "inputs": [a], "headers": hd},
                           {"platform": "ios", "variant": "simulator", "inputs": [a, x], "headers": hd},
                           {"platform": "macos", "inputs": [x, a, ], "headers": hd},
                           {"platform": "tvos", "inputs": [e], "headers": hd}]}
        out = os.path.join(root, "X.xcframework")
        ids = create(spec, out)
        assert ids == ["ios-arm64", "ios-arm64_arm64e-simulator", "macos-arm64_arm64e", "tvos-arm64e"], ids
        pl = plistlib.load(open(os.path.join(out, "Info.plist"), "rb"))
        assert pl["CFBundlePackageType"] == "XFWK" and pl["XCFrameworkFormatVersion"] == "1.0"
        sim = pl["AvailableLibraries"][1]
        assert sim == {"LibraryIdentifier": "ios-arm64_arm64e-simulator", "SupportedArchitectures": ["arm64", "arm64e"],
                       "SupportedPlatform": "ios", "SupportedPlatformVariant": "simulator", "LibraryPath": "libX.a", "HeadersPath": "Headers"}, sim
        assert os.path.isfile(os.path.join(out, "ios-arm64/Headers/X.h")) and "SupportedPlatformVariant" not in pl["AvailableLibraries"][0]
        try:
            create({"slices": [{"platform": "ios", "inputs": [a]}, {"platform": "ios", "inputs": [a]}]}, os.path.join(root, "dup.xcframework"))
            raise AssertionError("duplicate slice accepted")
        except SystemExit:
            pass
        # framework slice: macOS style versioned bundle
        fw = os.path.join(root, "F.framework")
        os.makedirs(os.path.join(fw, "Versions/A"))
        open(os.path.join(fw, "Versions/A/F"), "wb").write(b"x")
        os.symlink("A", os.path.join(fw, "Versions/Current"))
        os.symlink("Versions/Current/F", os.path.join(fw, "F"))
        ids = create({"slices": [{"platform": "macos", "kind": "framework", "framework": fw, "inputs": [x, a]}]}, os.path.join(root, "F.xcframework"))
        assert ids == ["macos-arm64_arm64e"]
        assert split_fat(open(os.path.join(root, "F.xcframework", ids[0], "F.framework/Versions/A/F"), "rb").read())[0][0] == "arm64"
        # tvOS, watchOS (arm64 + arm64_32), and visionOS (xros) slices: static library layout, extraction, and flat framework bundles
        w32 = w("w32/libX.a", fake_archive(fake_macho("arm64_32", b"W" * 19)))
        assert thin_arch(open(w32, "rb").read()) == "arm64_32"
        wfat, warchs = merge([w32, a])
        assert warchs == ["arm64", "arm64_32"], warchs
        wmagic, wn = struct.unpack(">II", wfat[:8])
        assert wmagic == FAT_MAGIC and wn == 2
        for i, (ct, st, off, size, al) in enumerate(struct.iter_unpack(">IIIII", wfat[8:48])):
            assert off % (1 << al) == 0 and wfat[off:off + size] == open([a, w32][i], "rb").read(), i
        assert [s[0] for s in split_fat(wfat)] == ["arm64", "arm64_32"]
        assert split_fat(wfat)[0][1] == open(a, "rb").read()
        assert split_fat(wfat)[1][1] == open(w32, "rb").read()
        tv_watch_xr_spec = {"slices": [
            {"platform": "tvos", "inputs": [a], "headers": hd},
            {"platform": "tvos", "variant": "simulator", "inputs": [a], "headers": hd},
            {"platform": "watchos", "inputs": [w32, a], "headers": hd},
            {"platform": "watchos", "variant": "simulator", "inputs": [a], "headers": hd},
            {"platform": "xros", "inputs": [a], "headers": hd},
            {"platform": "xros", "variant": "simulator", "inputs": [a], "headers": hd},
        ]}
        twx_out = os.path.join(root, "TWX.xcframework")
        twx_ids = create(tv_watch_xr_spec, twx_out)
        assert twx_ids == [
            "tvos-arm64", "tvos-arm64-simulator",
            "watchos-arm64_arm64_32", "watchos-arm64-simulator",
            "xros-arm64", "xros-arm64-simulator",
        ], twx_ids
        twx_pl = plistlib.load(open(os.path.join(twx_out, "Info.plist"), "rb"))
        by_id = {e["LibraryIdentifier"]: e for e in twx_pl["AvailableLibraries"]}
        for sid, plat, archs, var in (
            ("tvos-arm64", "tvos", ["arm64"], None),
            ("tvos-arm64-simulator", "tvos", ["arm64"], "simulator"),
            ("watchos-arm64_arm64_32", "watchos", ["arm64", "arm64_32"], None),
            ("watchos-arm64-simulator", "watchos", ["arm64"], "simulator"),
            ("xros-arm64", "xros", ["arm64"], None),
            ("xros-arm64-simulator", "xros", ["arm64"], "simulator"),
        ):
            ent = by_id[sid]
            assert ent["SupportedPlatform"] == plat, ent
            assert ent["SupportedArchitectures"] == archs, ent
            assert ent.get("SupportedPlatformVariant") == var, ent
            assert ent["LibraryPath"] == "libX.a" and ent["HeadersPath"] == "Headers", ent
            assert os.path.isfile(os.path.join(twx_out, sid, "Headers/X.h")), sid
            lib_bytes = open(os.path.join(twx_out, sid, "libX.a"), "rb").read()
            assert [s[0] for s in split_fat(lib_bytes)] == archs, (sid, archs)
        # Flat (non-versioned) framework bundle slices for tvOS, watchOS, and visionOS
        ffw = os.path.join(root, "Flat.framework")
        os.makedirs(ffw)
        open(os.path.join(ffw, "Flat"), "wb").write(b"x")
        flat_out = os.path.join(root, "Flat.xcframework")
        flat_ids = create({"slices": [
            {"platform": "tvos", "kind": "framework", "framework": ffw, "inputs": [a]},
            {"platform": "watchos", "kind": "framework", "framework": ffw, "inputs": [w32, a]},
            {"platform": "xros", "kind": "framework", "framework": ffw, "inputs": [a]},
        ]}, flat_out)
        assert flat_ids == ["tvos-arm64", "watchos-arm64_arm64_32", "xros-arm64"], flat_ids
        flat_pl = plistlib.load(open(os.path.join(flat_out, "Info.plist"), "rb"))
        for ent, want_archs in zip(flat_pl["AvailableLibraries"], (["arm64"], ["arm64", "arm64_32"], ["arm64"])):
            assert ent["LibraryPath"] == "Flat.framework" and ent["BinaryPath"] == "Flat.framework/Flat", ent
            bdata = open(os.path.join(flat_out, ent["LibraryIdentifier"], ent["BinaryPath"]), "rb").read()
            assert [s[0] for s in split_fat(bdata)] == want_archs, (ent, want_archs)
        # cross-check the fat files with llvm-lipo when it is installed
        lipo = shutil.which("llvm-lipo")
        if lipo:
            f = w("fat.bin", fat)
            info = subprocess.run([lipo, "-info", f], capture_output=True, text=True)
            assert "arm64 arm64e" in info.stdout, info
            wf = os.path.join(twx_out, "watchos-arm64_arm64_32/libX.a")
            winfo = subprocess.run([lipo, "-info", wf], capture_output=True, text=True)
            assert winfo.returncode == 0 and "arm64" in winfo.stdout and "arm64_32" in winfo.stdout, winfo
            wver = subprocess.run([lipo, wf, "-verify_arch", "arm64", "arm64_32"], capture_output=True, text=True)
            assert wver.returncode == 0, wver
            for arch, orig in (("arm64", a), ("arm64_32", w32)):
                thin_out = os.path.join(root, f"thin-watchos-{arch}.a")
                tr = subprocess.run([lipo, wf, "-thin", arch, "-output", thin_out], capture_output=True, text=True)
                assert tr.returncode == 0 and open(thin_out, "rb").read() == open(orig, "rb").read(), (arch, tr)
            print("llvm-lipo agrees:", info.stdout.strip().rsplit(": ", 1)[-1], "| watchos:", winfo.stdout.strip().rsplit(": ", 1)[-1])
        else:
            print("llvm-lipo not installed: structural checks only")
        print("self-test ok")
    finally:
        shutil.rmtree(root)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]:
        self_test()
    elif len(a) == 3 and a[0] == "create":
        print("\n".join(create(json.load(open(a[1])), a[2])))
    elif len(a) >= 3 and a[0] == "fat":
        open(a[1], "wb").write(merge(a[2:])[0])
    else:
        sys.exit(__doc__)
