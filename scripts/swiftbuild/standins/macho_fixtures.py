#!/usr/bin/env python3 -I
"""Build the Mach-O fixtures of 3.INIX-229 with the LLVM tools and write them with an expectation table.

  macho_fixtures.py build --llvm DIR --out OUT --cctools PREFIX [--lipo PATCHED]   (DIR holds clang, ld64.lld, llvm-lipo, llvm-objcopy, llvm-objdump)
  macho_fixtures.py --self-test                     (pure Python, no LLVM)

Every fixture is a dylib that carries a Swift ABI 7 `__objc_imageinfo` section and links Swift runtime libraries by their /usr/lib/swift paths (stub .tbd files or stub dylibs, no SDK).
Thin 64-bit slices come from clang and ld64.lld; the 32-bit (armv7, i386) and big-endian (ppc, ppc64) dylibs from the cctools-port `as` and `ld` (branch 877.8-ld64-253.9-ppc, built with
`--target=powerpc-apple-darwin11`, PREFIX is its install folder), because ld64.lld links none of those targets. Fat and fat64 files come from `llvm-lipo -create [-fat64]`; the section is removed
or added with `llvm-objcopy`. The hidden arm64 fat entry is written by hide_arm64() because
no released llvm-lipo has -hideARM64 (3.INIX-354 adds it in scripts/swiftbuild/standins/llvm-lipo-hidearm64.patch); with --lipo pointing at a build of that patch the hidden
fixtures come from `llvm-lipo -create -hideARM64` and must equal the Python output byte for byte. OUT/fixtures.json lists, per fixture, the Swift libraries a scan of it must find ("expect") or the error it must raise ("error").
"""
import json, os, struct, subprocess, sys, tempfile

CONC, SPAN = "libswift_Concurrency.dylib", "libswiftCompatibilitySpan.dylib"
CPU_ARM64 = 0x0100000C
# (cputype, magic) of the real linked 32-bit and big-endian fixtures; the magic is read as the first four bytes of the file
REAL = {"armv7": (12, b"\xce\xfa\xed\xfe"), "i386": (7, b"\xce\xfa\xed\xfe"), "ppc": (18, b"\xfe\xed\xfa\xce"), "ppc64": (0x01000012, b"\xfe\xed\xfa\xcf")}


def check_arch(b, arch):
    """Raise unless the thin Mach-O image b has the magic and cputype of arch (read in the file's own byte order)."""
    cpu, magic = REAL[arch]
    if b[:4] != magic or struct.unpack_from(">i" if magic[0] == 0xFE else "<i", b, 4)[0] != cpu: raise ValueError(f"not a thin {arch} Mach-O")


def hide_arm64(fat):
    """Move the arm64 entry of a fat or fat64 file behind the counted ones, as `lipo -hideARM64` does, so it is not counted in nfat_arch."""
    magic, n = struct.unpack_from(">II", fat); size = {0xCAFEBABE: 20, 0xCAFEBABF: 32}[magic]
    ents = [fat[8 + i * size:8 + (i + 1) * size] for i in range(n)]
    arm = [e for e in ents if struct.unpack_from(">I", e)[0] == CPU_ARM64]
    if len(arm) > 1: arm = [e for e in arm if struct.unpack_from(">I", e, 4)[0] & 0xFFFFFF == 0]   # 10.INIX-941: arm64 beside arm64e: the plain arm64 entry is the one to hide
    if len(arm) != 1 or n < 2: raise ValueError("need exactly one arm64 entry and one other")
    ents = [e for e in ents if e is not arm[0]] + arm
    first = min(struct.unpack_from(">I", e, 8)[0] if size == 20 else struct.unpack_from(">Q", e, 8)[0] for e in ents)
    if 8 + n * size > first: raise ValueError("no room before the first slice")
    return struct.pack(">II", magic, n - 1) + b"".join(ents) + fat[8 + n * size:]


def run(*a):
    r = subprocess.run([str(x) for x in a], capture_output=True, text=True)
    if r.returncode: raise SystemExit(f"macho_fixtures: {' '.join(map(str, a))}\n{r.stderr}")
    return r.stdout


def build(llvm, out, cctools, lipo_hide=None):
    L = lambda n: os.path.join(llvm, n)
    os.makedirs(out, exist_ok=True); w = os.path.join(out, "work"); os.makedirs(w, exist_ok=True)
    for lib in ("swift_Concurrency", "swiftCompatibilitySpan"):
        open(os.path.join(w, f"lib{lib}.tbd"), "w").write(
            "--- !tapi-tbd\ntbd-version: 4\ntargets: [ arm64-ios, x86_64-ios-simulator, arm64_32-watchos ]\n"
            f"install-name: '/usr/lib/swift/lib{lib}.dylib'\ncurrent-version: 1\nexports: []\n...\n")
    def thin(name, arch, lib, abi=7):
        tgt, plat = {"arm64": ("arm64-apple-ios17.0", "ios"), "x86_64": ("x86_64-apple-ios17.0-simulator", "ios-simulator"), "arm64_32": ("arm64_32-apple-watchos10.0", "watchos")}[arch]
        ver = "10.0" if arch == "arm64_32" else "17.0"
        s = os.path.join(w, name + ".s"); open(s, "w").write(f"\t.section __DATA,__objc_imageinfo,regular,no_dead_strip\n\t.long 0\n\t.long {abi << 8:#x}\n\t.text\n\t.globl _fx\n_fx:\n\t.long 0\n")
        run(L("clang"), "-target", tgt, "-c", s, "-o", s + ".o")
        o = os.path.join(w, name + ".dylib")
        run(L("ld64.lld"), "-arch", arch, "-platform_version", plat, ver, ver, "-dylib", "-o", o, s + ".o", "-L" + w, "-l" + lib, "-undefined", "dynamic_lookup", "-install_name", "@rpath/Fixture.dylib")
        return o
    def real(name, arch, lib, abi=7):
        """Assemble and link a 32-bit or big-endian dylib with the cctools-port as and ld (ppc, ppc64, i386, armv7), against a stub dylib of the Swift library."""
        pre = os.path.join(cctools, "bin", "powerpc-apple-darwin11-"); flag = ["-ios_version_min", "7.0"] if arch == "armv7" else ["-macosx_version_min", "10.6" if arch != "ppc" else "10.5"]
        stub = os.path.join(w, f"lib{lib}.{arch}.dylib"); sa = os.path.join(w, f"stub.{arch}.s"); open(sa, "w").write("\t.text\n\t.p2align 2\n\t.globl _st\n_st:\n\t.long 0\n")
        run(pre + "as", "-arch", arch, sa, "-o", sa + ".o"); run(pre + "ld", "-arch", arch, *flag, "-dylib", "-o", stub, "-install_name", f"/usr/lib/swift/lib{lib}.dylib", sa + ".o")
        s = os.path.join(w, f"{name}.s"); open(s, "w").write(f"\t.section __DATA,__objc_imageinfo,regular,no_dead_strip\n\t.long 0\n\t.long {abi << 8:#x}\n\t.text\n\t.p2align 2\n\t.globl _fx\n_fx:\n\t.long 0\n")
        run(pre + "as", "-arch", arch, s, "-o", s + ".o"); o = os.path.join(w, name + ".dylib")
        run(pre + "ld", "-arch", arch, *flag, "-dylib", "-o", o, s + ".o", "-L" + w, f"-l{lib}.{arch}", "-install_name", "@rpath/Fixture.dylib")
        check_arch(open(o, "rb").read(), arch); return o
    def lipo(name, *ins, fat64=False):
        o = os.path.join(w, name + ".dylib"); run(L("llvm-lipo"), "-create", *(["-fat64"] if fat64 else []), *ins, "-output", o); return o
    def put(name, path_or_bytes):
        p = os.path.join(out, name + ".dylib")
        open(p, "wb").write(path_or_bytes if isinstance(path_or_bytes, bytes) else open(path_or_bytes, "rb").read()); os.chmod(p, 0o755)
    rd = lambda p: open(p, "rb").read()
    a_c, x_s = thin("a_conc", "arm64", "swift_Concurrency"), thin("x_span", "x86_64", "swiftCompatibilitySpan")
    both = [CONC, SPAN]; cells = {}
    cells["thin"] = (a_c, [CONC]); cells["thin6432"] = (thin("w_conc", "arm64_32", "swift_Concurrency"), [CONC])
    cells["fat"] = (lipo("fat", a_c, x_s), both); cells["fat64"] = (lipo("fat64", a_c, x_s, fat64=True), both)
    cells["hidden"] = (hide_arm64(rd(lipo("h", a_c, x_s))), both); cells["hidden64"] = (hide_arm64(rd(lipo("h64", a_c, x_s, fat64=True))), both)
    if lipo_hide:  # patched llvm-lipo: same bytes as the Python writer
        for n, f64 in (("hidden", []), ("hidden64", ["-fat64"])):
            o = os.path.join(w, n + ".lipo.dylib"); run(lipo_hide, "-create", "-hideARM64", *f64, a_c, x_s, "-output", o)
            assert rd(o) == cells[n][0], f"{n}: llvm-lipo -hideARM64 differs from hide_arm64()"
    cells["thini386"] = (real("i_conc", "i386", "swift_Concurrency"), [CONC]); cells["thin32"] = (real("v_conc", "armv7", "swift_Concurrency"), [CONC])
    cells["be"] = (real("p_conc", "ppc", "swift_Concurrency"), [CONC]); cells["be64"] = (real("q_conc", "ppc64", "swift_Concurrency"), [CONC])
    cells["fatbe"] = (lipo("fatbe", a_c, real("p_span", "ppc", "swiftCompatibilitySpan")), both)  # one little-endian and one big-endian slice
    cells["fat32"] = (lipo("fat32", real("v_conc2", "armv7", "swift_Concurrency"), real("i_span", "i386", "swiftCompatibilitySpan")), both)
    nos = os.path.join(w, "noswift.dylib"); run(L("llvm-objcopy"), "--remove-section", "__DATA_CONST,__objc_imageinfo", a_c, nos)
    cells["noswift"] = (nos, [])
    ii = os.path.join(w, "ii.bin"); open(ii, "wb").write(struct.pack("<II", 0, 7 << 8))
    add = os.path.join(w, "objcopy_add.dylib"); run(L("llvm-objcopy"), "--add-section", "__DATA,__objc_imageinfo=" + ii, nos, add)
    cells["objcopyadd"] = (add, [CONC])
    cells["abimismatch"] = (lipo("abi", a_c, thin("x_old", "x86_64", "swiftCompatibilitySpan", abi=6)), None)
    table = []
    for n, (src, expect) in cells.items():
        put(n, src)
        table.append({"name": n, "file": n + ".dylib"} | ({"expect": expect} if expect is not None else {"error": "Expected a single Swift ABI version"}))
        # the LLVM reader must agree with the expectation on what the file is
        info = run(L("llvm-lipo"), "-info", os.path.join(out, n + ".dylib")) if n in ("fat", "fat64", "hidden", "hidden64", "fatbe", "fat32", "abimismatch") else ""
        table[-1]["lipo_info"] = info.strip()
    json.dump(table, open(os.path.join(out, "fixtures.json"), "w"), indent=1)
    print(json.dumps([t["name"] for t in table]))


def self_test():
    for arch, (cpu, magic) in REAL.items():
        be = magic[0] == 0xFE; img = magic + struct.pack(">i" if be else "<i", cpu) + b"\0" * 24
        check_arch(img, arch)
        for other in REAL:
            if other != arch:
                try: check_arch(img, other); raise AssertionError("expected refusal")
                except ValueError: pass
    def fat(is64, cpus):  # entries: cputype, subtype, offset, size, align (+ reserved for fat64)
        ents = b"".join((struct.pack(">IIQQII", c, 0, 0x4000 * (i + 1), 8, 14, 0) if is64 else struct.pack(">IIIII", c, 0, 0x4000 * (i + 1), 8, 14)) for i, c in enumerate(cpus))
        return struct.pack(">II", 0xCAFEBABF if is64 else 0xCAFEBABE, len(cpus)) + ents
    for is64 in (False, True):
        f = fat(is64, [CPU_ARM64, 0x01000007]); h = hide_arm64(f); size = 32 if is64 else 20
        assert struct.unpack_from(">II", h)[1] == 1 and struct.unpack_from(">I", h, 8)[0] == 0x01000007 and struct.unpack_from(">I", h, 8 + size)[0] == CPU_ARM64 and len(h) == len(f)
        for bad in ([0x01000007, 7], [CPU_ARM64]):
            try: hide_arm64(fat(is64, bad)); raise AssertionError("expected refusal")
            except ValueError: pass
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif sys.argv[1:2] == ["build"]:
        a = dict(zip(sys.argv[2::2], sys.argv[3::2])); build(a["--llvm"], a["--out"], a["--cctools"], a.get("--lipo"))
    else: raise SystemExit(__doc__)
