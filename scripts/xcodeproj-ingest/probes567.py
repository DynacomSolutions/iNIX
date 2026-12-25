#!/usr/bin/env python3
"""3.INIX-567 probe inputs, written the same way on the Mac (oracle567.sh) and on Linux (watch567.py), so both sides run on identical bytes.

  probes567.py lipo-inputs WK OUTDIR    fat files built from the watchOS simulator SDK's WatchKit stub (x86_64 and arm64 slices) plus a header-only
                                        i386 slice; OUTDIR gets one file per LIPO_INPUTS entry
  probes567.py lipo-probes              one line per probe: INPUT ARCH[,ARCH...]
  probes567.py catalogues OUTDIR        the watchOS template catalogue shapes of the corpus watch apps (Alamofire's watchOS Example): an image-free
                                        AppIcon set, a complication set of eight image-free image sets, and an empty Preview Assets catalogue
  probes567.py lipo-thin-inputs WK DYLIB OUTDIR   thin inputs for `lipo -create` (LIPO_THIN_INPUTS) and the fat DYLIB as `dylib`, for `-thin`
  probes567.py lipo-create-probes | lipo-thin-probes   one line per probe: NAME INPUT[,INPUT...] / FATINPUT ARCH
  probes567.py --self-test

The lipo inputs test the two rules that the Xcode 26 and 27 oracles of 3.INIX-553 could not separate: Apple lipo -extract keeps the input file's slice
order (not cctools create_fat order), and Xcode 27 realigns x86 slices to 2^12. `rev` holds arm64 before x86_64 (cctools would put arm64 last);
`i386` holds arm64, i386 and x86_64, every entry at 2^14.
"""
import json, os, struct, sys, tempfile

FAT_MAGIC = 0xCAFEBABE
I386, X86_64, ARM64 = 7, 0x01000007, 0x0100000C
# i386 mach_header: MH_MAGIC, CPU_TYPE_I386, CPU_SUBTYPE_I386_ALL, MH_EXECUTE, no load commands; padded to one 4 KiB page
I386_THIN = struct.pack("<7I", 0xFEEDFACE, I386, 3, 2, 0, 0, 0).ljust(4096, b"\0")
LIPO_INPUTS = {"rev": ("arm64", "x86_64"), "i386": ("arm64", "i386", "x86_64")}
LIPO_PROBES = [("rev", "x86_64,arm64"), ("rev", "arm64,x86_64"), ("rev", "x86_64"), ("rev", "arm64"),
               ("i386", "i386"), ("i386", "i386,x86_64"), ("i386", "x86_64,i386"), ("i386", "arm64,i386"), ("i386", "arm64,i386,x86_64")]


def slices(data):
    """{arch: bytes} of a 32-bit fat file whose slices are x86_64 and arm64 (the watchOS simulator WK)."""
    if struct.unpack(">I", data[:4])[0] != FAT_MAGIC: sys.exit("probes567: the WatchKit stub is not a fat file")
    out = {}
    for i in range(struct.unpack(">I", data[4:8])[0]):
        cpu, sub, off, size, _ = struct.unpack(">iiIII", data[8 + 20 * i:28 + 20 * i])
        name = {X86_64: "x86_64", ARM64: "arm64"}.get(cpu)
        if name: out[name] = data[off:off + size]
    if set(out) != {"x86_64", "arm64"}: sys.exit(f"probes567: expected x86_64 and arm64 slices, found {sorted(out)}")
    return out


def fat(entries):
    """A fat file with the entries [(cputype, cpusubtype, bytes)] in this order, each at 2^14, zero padding, nothing after the last slice."""
    head, off, body = struct.pack(">II", FAT_MAGIC, len(entries)), 8 + 20 * len(entries), []
    for cpu, sub, b in entries:
        off = (off + 0x3FFF) & ~0x3FFF
        head += struct.pack(">IIIII", cpu, sub, off, len(b), 14); body.append((off, b)); off += len(b)
    out = bytearray(head)
    for o, b in body: out += b"\0" * (o - len(out)); out += b
    return bytes(out)


def lipo_inputs(wk, outdir):
    s = slices(open(wk, "rb").read()); s["i386"] = I386_THIN
    cs = {"arm64": (ARM64, 0), "x86_64": (X86_64, 3), "i386": (I386, 3)}
    os.makedirs(outdir, exist_ok=True)
    for name, archs in LIPO_INPUTS.items():
        open(os.path.join(outdir, name), "wb").write(fat([(*cs[a], s[a]) for a in archs]))


# 3.INIX-567 section G: `lipo -create` and `-thin` (Swift Build's CreateUniversalBinary, the macOS lab). Thin inputs: the watchOS simulator WatchKit
# stub's slices (executables), the macOS libXCTestSwiftSupport.dylib's slices (dylibs), the header-only i386 executable, two MH_OBJECT files, and two
# static archives (BSD ar, as Swift Build's libtool writes for a static library target) of an object with a 2^2 and one with a 2^3 section.
LIPO_THIN_INPUTS = ("wk-arm64", "wk-x86_64", "dy-x86_64", "dy-arm64", "dy-arm64e", "i386", "obj-arm64", "obj-x86_64", "ar-arm64", "ar-x86_64",
                    "exe0-x86_64", "objv-x86_64", "obj4-arm64", "ar4-arm64")
LIPO_CREATE = [("exe", "wk-arm64,wk-x86_64"), ("exe-rev", "wk-x86_64,wk-arm64"), ("exe-one", "wk-arm64"), ("dylib", "dy-arm64,dy-x86_64"),
               ("dylib-e", "dy-arm64e,dy-arm64,dy-x86_64"), ("exe-i386", "wk-arm64,i386,wk-x86_64"), ("obj", "obj-arm64,obj-x86_64"),
               ("ar", "ar-arm64,ar-x86_64"), ("ar-rev", "ar-x86_64,ar-arm64"),
               ("exe0", "exe0-x86_64"), ("objv", "objv-x86_64"), ("i386-dy", "i386,dy-x86_64"), ("i386-dy-arm", "dy-arm64,i386,dy-x86_64"),
               ("obj4", "obj4-arm64"), ("ar4", "ar4-arm64")]
LIPO_THIN = [("rev", "arm64"), ("rev", "x86_64"), ("i386", "i386"), ("dylib", "arm64e"), ("dylib", "x86_64")]


def macho_object(cpu, sub, align=2, vmaddr=0, ftype=1):
    """A minimal 64-bit MH_OBJECT: one LC_SEGMENT_64 with one __TEXT,__text section (8 bytes, align 2^align), as an assembler would write it.
    vmaddr and ftype (2, MH_EXECUTE) make the probes that tell how lipo -create picks a slice's alignment."""
    sect = struct.pack("<16s16sQQIIIIIIII", b"__text", b"__TEXT", vmaddr, 8, 32 + 72 + 80, align, 0, 0, 0x80000400, 0, 0, 0)
    seg = struct.pack("<II16sQQQQiiII", 0x19, 72 + 80, b"", vmaddr, 8, 32 + 72 + 80, 8, 7, 7, 1, 0) + sect
    return struct.pack("<IiiIIIII", 0xFEEDFACF, cpu, sub, ftype, 1, len(seg), 0x2000, 0) + seg + b"\x1f\x20\x03\xd5" * 2


def ar_archive(members):
    """A BSD ar archive with zero dates, uid, gid and mode 644, as ZERO_AR_DATE=1 libtool writes; names of up to 16 characters are inline."""
    out = b"!<arch>\n"
    for n, d in members:
        out += b"%-16s%-12s%-6s%-6s%-8s%-10s`\n" % (n.encode(), b"0", b"0", b"0", b"100644", str(len(d)).encode()) + d + (b"\n" if len(d) % 2 else b"")
    return out


def all_slices(data):
    """{arch name: bytes} of a 32-bit fat file (arm64, arm64e, x86_64)."""
    out = {}
    for i in range(struct.unpack(">I", data[4:8])[0]):
        cpu, sub, off, size, _ = struct.unpack(">iiIII", data[8 + 20 * i:28 + 20 * i])
        out[{(X86_64, 3): "x86_64", (ARM64, 0): "arm64", (ARM64, 2): "arm64e"}.get((cpu, sub & 0xFFFFFF), f"{cpu}.{sub}")] = data[off:off + size]
    return out


def lipo_thin_inputs(wk, dylib, outdir):
    os.makedirs(outdir, exist_ok=True)
    w, d = slices(open(wk, "rb").read()), all_slices(open(dylib, "rb").read())
    files = {"wk-arm64": w["arm64"], "wk-x86_64": w["x86_64"], "dy-x86_64": d["x86_64"], "dy-arm64": d["arm64"], "dy-arm64e": d["arm64e"], "i386": I386_THIN,
             "obj-arm64": macho_object(ARM64, 0), "obj-x86_64": macho_object(X86_64, 3),
             **{f"ar-{a}": ar_archive([("a.o", macho_object(c, sb)), ("b.o", macho_object(c, sb, 3))]) for a, c, sb in (("arm64", ARM64, 0), ("x86_64", X86_64, 3))},
             "exe0-x86_64": macho_object(X86_64, 3, ftype=2), "objv-x86_64": macho_object(X86_64, 3, vmaddr=0x1000),
             "obj4-arm64": macho_object(ARM64, 0, 4), "ar4-arm64": ar_archive([("a.o", macho_object(ARM64, 0)), ("b.o", macho_object(ARM64, 0, 4))])}
    for n in LIPO_THIN_INPUTS: open(os.path.join(outdir, n), "wb").write(files[n])
    open(os.path.join(outdir, "dylib"), "wb").write(open(dylib, "rb").read())


def j(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write(json.dumps(obj, indent=2) + "\n")


INFO = {"info": {"author": "xcode", "version": 1}}
WATCH_ICON = [("24x24", "notificationCenter", "38mm"), ("27.5x27.5", "notificationCenter", "42mm"), ("29x29", "companionSettings", None),
              ("29x29", "companionSettings", None), ("40x40", "appLauncher", "38mm"), ("44x44", "appLauncher", "40mm"), ("50x50", "appLauncher", "44mm"),
              ("86x86", "quickLook", "38mm"), ("98x98", "quickLook", "42mm"), ("108x108", "quickLook", "44mm"), ("1024x1024", None, None)]
COMPLICATION = [("Circular", "circular"), ("Extra Large", "extra-large"), ("Graphic Bezel", "graphic-bezel"), ("Graphic Circular", "graphic-circular"),
                ("Graphic Corner", "graphic-corner"), ("Graphic Large Rectangular", "graphic-large-rectangular"), ("Modular", "modular"), ("Utilitarian", "utilitarian")]
SCREENS = ["<=145", ">161", ">145", ">183"]


def catalogues(outdir):
    """app/Assets.xcassets, ext/Assets.xcassets and ext/Preview Assets.xcassets: the Xcode watchOS app template shapes, with no image file."""
    a = os.path.join(outdir, "app", "Assets.xcassets")
    j(os.path.join(a, "Contents.json"), INFO)
    icons = []
    for i, (size, role, sub) in enumerate(WATCH_ICON):
        e = {"size": size, "idiom": "watch-marketing" if size == "1024x1024" else "watch", "scale": "1x" if size == "1024x1024" else ("3x" if i == 3 else "2x")}
        if role: e["role"] = role
        if sub: e["subtype"] = sub
        icons.append(e)
    j(os.path.join(a, "AppIcon.appiconset", "Contents.json"), {"images": icons, **INFO})
    e = os.path.join(outdir, "ext", "Assets.xcassets")
    j(os.path.join(e, "Contents.json"), INFO)
    c = os.path.join(e, "Complication.complicationset")
    j(os.path.join(c, "Contents.json"), {"assets": [{"idiom": "watch", "filename": f"{n}.imageset", "role": r} for n, r in COMPLICATION], **INFO})
    for n, _ in COMPLICATION:
        j(os.path.join(c, f"{n}.imageset", "Contents.json"), {"images": [{"idiom": "watch", "scale": "2x", "screen-width": w} for w in SCREENS], **INFO})
    j(os.path.join(outdir, "ext", "Preview Assets.xcassets", "Contents.json"), INFO)


def self_test():
    with tempfile.TemporaryDirectory() as t:
        x, a = b"\xcf\xfa\xed\xfe" + b"x" * 60, b"\xcf\xfa\xed\xfe" + b"a" * 70
        wk = os.path.join(t, "WK"); open(wk, "wb").write(fat([(X86_64, 3, x), (ARM64, 0, a)]))
        lipo_inputs(wk, os.path.join(t, "in"))
        rev = open(os.path.join(t, "in", "rev"), "rb").read()
        assert struct.unpack(">IIIIIII", rev[:28]) == (FAT_MAGIC, 2, ARM64, 0, 0x4000, len(a), 14) and rev[0x4000:0x4000 + len(a)] == a
        assert rev[0x8000:] == x and len(rev) == 0x8000 + len(x)
        i = open(os.path.join(t, "in", "i386"), "rb").read()
        assert [struct.unpack(">I", i[8 + 20 * k:12 + 20 * k])[0] for k in range(3)] == [ARM64, I386, X86_64]
        assert {p for p, _ in LIPO_PROBES} == set(LIPO_INPUTS)
        catalogues(os.path.join(t, "cat"))
        n = sorted(os.path.relpath(os.path.join(dp, f), t) for dp, _, fs in os.walk(os.path.join(t, "cat")) for f in fs)
        assert len(n) == 1 + 1 + 1 + 1 + 8 + 1 and all(x.endswith("Contents.json") for x in n), n
        o = macho_object(ARM64, 0); assert struct.unpack("<I", o[12:16])[0] == 1 and len(o) == 32 + 152 + 8
        fat2 = fat([(X86_64, 3, x), (ARM64, 0, a), (ARM64, 0x80000002, a + b"e")])
        assert sorted(all_slices(fat2)) == ["arm64", "arm64e", "x86_64"]
        assert {n for _, s in LIPO_CREATE for n in s.split(",")} <= set(LIPO_THIN_INPUTS)
    print("probes567 self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["lipo-inputs"] and len(a) == 3: lipo_inputs(a[1], a[2])
    elif a == ["lipo-probes"]: print("\n".join(f"{p} {s}" for p, s in LIPO_PROBES))
    elif a[:1] == ["lipo-thin-inputs"] and len(a) == 4: lipo_thin_inputs(a[1], a[2], a[3])
    elif a == ["lipo-create-probes"]: print("\n".join(f"{n} {s}" for n, s in LIPO_CREATE))
    elif a == ["lipo-thin-probes"]: print("\n".join(f"{n} {s}" for n, s in LIPO_THIN))
    elif a[:1] == ["catalogues"] and len(a) == 2: catalogues(a[1])
    else: sys.exit(__doc__)
