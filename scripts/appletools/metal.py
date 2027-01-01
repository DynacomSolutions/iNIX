#!/usr/bin/env python3
"""Linux prototype for the Metal toolchain (4.INIX-021).

  python3 -I scripts/appletools/metal.py compile <Shader.metal> <out.metallib> [macosx|iphoneos] [--llvm-as]
  python3 -I scripts/appletools/metal.py info <x.metallib>

No open source MSL front end exists, so `compile` only handles the one kernel shape in the oracle fixture (three float buffers,
`out[i] = a[i] + b[i]`, thread_position_in_grid): it writes the AIR as LLVM IR from a template taken from Apple's output, assembles it
with llvm-as, applies the link step (drop air.source_file_name) and packs the MTLB container. The container packer and parser are general
and reproduce Apple's metallib files byte for byte from their own bitcode. Bitcode writer (4.INIX-246): the host LLVM 22 writes opaque pointers, a longer metadata kind table and its own identification string, and the Metal compiler
service on macOS 26 rejects that bitcode (docs/research/inix-246-metallib-reject.md). `compile` therefore writes the module as Apple-dialect text (typed pointers,
old attribute spellings) and writes native bitcode through `bcw.py` / `scripts/appletools/msl.py`.
`--llvm-as` keeps the old host-LLVM route, whose libraries macOS does not load; the offline self-tests use it for the structure checks.
"""
import hashlib, os, re, struct, subprocess, sys, tempfile

# Per platform and Xcode release (4.INIX-530): air, lang = AIR and Metal language versions of the MTLB VERS tag and of the module; osver = the library's OS version; sdk = the SDK Version module flag;
# ident = the compiler's string; xver = the version string the linked bitcode's string table carries; scalar_tbaa = vector and char types hang under their scalar's TBAA node (Metal 4.1).
# Xcode 27.0 on its macOS 26.5 host writes macosx26.0.0 / air64_v28 / Metal 4.0 for macOS (only the SDK flag moves) and ios27.0.0 / air64_v29 / AIR 2.9 / Metal 4.1 for iOS.
_X26 = dict(ident="Apple metal version 32023.830 (metalfe-32023.830.2)", xver=b"32023.830.2", sdk=26, sdk_minor=0)
_X27 = dict(ident="Apple metal version 32023.921 (metalfe-32023.921.6)", xver=b"32023.921.6", sdk=27, sdk_minor=0)
_X27_3 = dict(ident="Apple metal version 32023.928 (metalfe-32023.928.1)", xver=b"32023.928.1", sdk=27, sdk_minor=3)
PLATFORM = {"macosx": dict(word=0x8001, os=0x81, triple="air64_v28-apple-macosx26.0.0", air=(2, 8), lang=(4, 0), osver=26, scalar_tbaa=False, **_X26),
            "iphoneos": dict(word=0x0001, os=0x82, triple="air64_v28-apple-ios26.0.0", air=(2, 8), lang=(4, 0), osver=26, scalar_tbaa=False, **_X26),
            "macosx27": dict(word=0x8001, os=0x81, triple="air64_v28-apple-macosx26.0.0", air=(2, 8), lang=(4, 0), osver=26, scalar_tbaa=False, **_X27),
            "macosx27.3": dict(word=0x8001, os=0x81, triple="air64_v29-apple-macosx27.3.0", air=(2, 9), lang=(4, 1), osver=(27 | (3 << 16)), scalar_tbaa=True, **_X27_3),
            "iphoneos27": dict(word=0x0001, os=0x82, triple="air64_v29-apple-ios27.0.0", air=(2, 9), lang=(4, 1), osver=27, scalar_tbaa=True, **_X27)}
for _x in ("", "27"):   # tvOS and visionOS use the iPhone tables with their own OS byte and triple (4.INIX-532)
    for _p, _tri, _os in (("appletvos", "tvos", 0x83), ("xros", "xros", 0x8b)):
        PLATFORM[_p + _x] = dict(PLATFORM["iphoneos" + _x], os=_os, triple=PLATFORM["iphoneos" + _x]["triple"].replace("ios", _tri))
# 10.INIX-544: Mac Catalyst (target air64-apple-ios<v>-macabi, MTLB OS byte 0x86, platform word of macOS). Xcode 26.0 and 27.0 at deployment 26.0 write AIR 2.8; Xcode 27.0 at 27.0 writes AIR 2.9 and Metal 4.1 like the iPhone tables.
PLATFORM["maccatalyst"] = dict(word=0x8001, os=0x86, triple="air64_v28-apple-ios26.0.0-macabi", air=(2, 8), lang=(4, 0), osver=26, scalar_tbaa=False, **_X26)
PLATFORM["maccatalyst27"] = dict(PLATFORM["maccatalyst"], **_X27)
PLATFORM["maccatalyst27d27"] = dict(PLATFORM["iphoneos27"], word=0x8001, os=0x86, triple="air64_v29-apple-ios27.0.0-macabi")
for _x in ("", "27"):   # simulators: the same tables with the simulator OS byte and a `-simulator` triple
    for _p, _tri, _os in (("iphonesimulator", "ios", 0x87), ("appletvsimulator", "tvos", 0x88), ("xrsimulator", "xros", 0x8c)):
        PLATFORM[_p + _x] = dict(PLATFORM["iphoneos" + _x], os=_os, triple=PLATFORM["iphoneos" + _x]["triple"].replace("ios", _tri) + "-simulator")
WRAP = 20


class Unsupported(Exception):
    pass


def wrap(bc):  # llvm-as already wraps modules for apple air triples
    return bc if bc[:4] == b"\xde\xc0\x17\x0b" else struct.pack("<IIIII", 0x0B17C0DE, 0, WRAP, len(bc), 0xFFFFFFFF) + bc


def pack(bitcode, name, platform="macosx", ftype=2, air=None, lang=None, lib=(2, 9), osver=None):
    """bitcode: the wrapped bitcode (as llvm-as output wrapped by wrap())."""
    section = bitcode + bytes(-len(bitcode) % 16)
    p = PLATFORM[platform]; air = air or p["air"]; lang = lang or p["lang"]; osver = osver or p["osver"]
    nm = name.encode() + b"\0"
    tags = (b"NAME" + struct.pack("<H", len(nm)) + nm + b"TYPE" + struct.pack("<HB", 1, ftype) + b"HASH" + struct.pack("<H", 32) + hashlib.sha256(section).digest() +
            b"MDSZ" + struct.pack("<HQ", 8, len(section)) + b"OFFT" + struct.pack("<H3Q", 24, 0, 0, 0) + b"VERS" + struct.pack("<H4H", 8, *air, *lang) + b"ENDT")
    entry = struct.pack("<I", 4 + len(tags)) + tags
    funcs = struct.pack("<I", 1) + entry + b"ENDT"
    md = struct.pack("<I", 4) + b"ENDT"
    fo = 0x58; po = fo + len(funcs); vo = po + len(md); bo = vo + len(md); total = bo + len(section)
    hdr = (b"MTLB" + struct.pack("<HHHBBI", p["word"], lib[0], lib[1], 0, p["os"], osver) + struct.pack("<9Q", total, fo, len(entry), po, len(md), vo, len(md), bo, len(section)))
    return hdr + funcs + md + md + section


MTL_TYPE = {"float": 3, "float4": 6, "half": 16, "int": 29, "uint": 33, "short": 37, "bool": 53}  # MTLDataType of a function constant


SCALAR_BASE = {"float": 3, "half": 16, "int": 29, "uint": 33, "short": 37, "ushort": 41, "uchar": 49}  # MTLDataType of a scalar; a vector of n adds n - 1 (the codes of the stage-in attributes of the oracle)


def stage_in_type(name):
    import re
    m = re.fullmatch(r"([a-z]+)([234])?", name)
    if not m or m.group(1) not in SCALAR_BASE: raise Unsupported(f"stage-in attribute type {name}")
    return SCALAR_BASE[m.group(1)] + (int(m.group(2)) - 1 if m.group(2) else 0)


def public_md(consts, stage_in=None):
    """The public metadata block of a function: a CNST tag with (name, MTLDataType, index) per function constant, a VATT and a VATY tag for the stage-in attributes of a vertex function or a kernel
    ([(name, index, used, type name)]: names with the index and a 0x80 flag when the function reads it, then the data types); none of them: an empty block."""
    if consts and stage_in: raise Unsupported("function constants together with stage-in attributes (tag order not observed)")
    if stage_in:
        att = struct.pack("<H", len(stage_in)) + b"".join(n.encode() + b"\0" + struct.pack("<BB", i, 0x80 if used else 0) for n, i, used, t in stage_in)
        ty = struct.pack("<H", len(stage_in)) + bytes(stage_in_type(t) for n, i, used, t in stage_in)
        tags = b"VATT" + struct.pack("<H", len(att)) + att + b"VATY" + struct.pack("<H", len(ty)) + ty + b"ENDT"
        return struct.pack("<I", len(tags)) + tags
    if not consts: return struct.pack("<I", 4) + b"ENDT"
    payload = struct.pack("<H", len(consts)) + b"".join(c[0].encode() + b"\0" + struct.pack("<BHB", MTL_TYPE[c[1]], c[2], c[3] if len(c) > 3 else 1) for c in consts)
    tags = b"CNST" + struct.pack("<H", len(payload)) + payload + b"ENDT"
    return struct.pack("<I", len(tags)) + tags


def library_uuid(p, lib, parts, fname, reflections):
    """The UUID `air-lld` stores in a driver library (4.INIX-547; found by logging its CC_SHA256 calls on the Mac, scripts/metal-wine/oracle547_sha.sh): SHA-256 of the platform word, the library
    version (major, minor, as u16), the file type and OS bytes, the padded bitcode module of every function, the library file name (no NUL) and the reflection FlatBuffer of every function;
    the first 16 bytes with the UUID version 3 and the variant bits set."""
    h = bytearray(hashlib.sha256(struct.pack("<HHH", p["word"], *lib) + bytes([0, p["os"]]) + b"".join(parts) + fname.encode() + b"".join(reflections)).digest()[:16])
    h[6] = (h[6] & 0x0F) | 0x30; h[8] = (h[8] & 0x3F) | 0x80
    return bytes(h)


def pack_multi(funcs, platform="macosx", lib=(2, 9), driver=None, osver=None):
    """A library of several functions (4.INIX-532). funcs: dicts with name, type, bitcode (raw, not wrapped), optionally air, lang (default: the platform's) and consts [(name, type, index)].
    Each function's module is wrapped and padded to 16 bytes and the modules follow one another; OFFT holds the running offsets into the public and private metadata and the bitcode sections.
    driver=(file name, [reflection FlatBuffer per function], 16 byte UUID or None: library_uuid): the library `metal -o` writes (4.INIX-547), as Swift Build's default.metallib is: the function tags come in the order NAME TYPE HASH OFFT
    VERS MDSZ RFLT, and after the bitcode section follow the file name and one `RBUF` blob per function, which RFLT locates."""
    p = PLATFORM[platform]; parts, ents, pubs, off, poff = [], [], [], 0, 0
    for k, f in enumerate(funcs):
        part = wrap(f["bitcode"]); part += bytes(-len(part) % 16)
        pub = public_md(f.get("consts"), f.get("stage_in")); nm = f["name"].encode() + b"\0"
        head = b"NAME" + struct.pack("<H", len(nm)) + nm + b"TYPE" + struct.pack("<HB", 1, f["type"]) + b"HASH" + struct.pack("<H", 32) + hashlib.sha256(part).digest()
        offt = b"OFFT" + struct.pack("<H3Q", 24, poff, 8 * k, off); vers = b"VERS" + struct.pack("<H4H", 8, *f.get("air", p["air"]), *f.get("lang", p["lang"])); mdsz = b"MDSZ" + struct.pack("<HQ", 8, len(part))
        if f.get("layer"): vers += b"LAYR" + struct.pack("<HB", 1, stage_in_type(f["layer"]))  # a vertex function that writes render_target_array_index: the data type of the layer
        ents.append([head, offt, vers, mdsz]); parts.append(part); pubs.append(pub); off += len(part); poff += len(pub)
    n = len(funcs); section = b"".join(parts)
    # the metadata blocks: the length of the tool's is that of the tags, the driver's (`metal -o`) is that of the whole block, the length word included
    block = (lambda x: struct.pack("<I", len(x)) + x[4:]) if driver else (lambda x: x)
    pubb = b"".join(block(x) for x in pubs); privb = block(struct.pack("<I", 4) + b"ENDT") * n
    fo = 0x58
    def table(rflt):
        out = []
        for k, (head, offt, vers, mdsz) in enumerate(ents):
            tags = (head + offt + vers + mdsz + (b"RFLT" + struct.pack("<HQ", 8, rflt[k])) if driver else head + mdsz + offt + vers) + b"ENDT"
            out.append(struct.pack("<I", 4 + len(tags)) + tags)
        return out
    es = table([0] * n); extra = 66 if driver else 0
    funcs_len = 4 + sum(len(e) for e in es) + extra + 4
    po = fo + funcs_len; vo = po + len(pubb); bo = vo + len(privb); tail = b""; rflt = [0] * n; uuid = bytes(16)
    if driver:
        fname, refl, uuid = driver; nm = fname.encode() + b"\0"
        if uuid is None: uuid = library_uuid(p, lib, parts, fname, refl)
        name_tag = b"NAME" + struct.pack("<H", len(nm)) + nm + b"ENDT"; rest = struct.pack("<I", n); count_at = bo + len(section) + len(name_tag); blobs = b""; rflt = []
        for fb in refl:
            start = count_at + 4 + len(blobs); rflt.append(start - count_at); pad = -(start + 12) % 16
            blobs += struct.pack("<I", 12 + pad + len(fb) + 4) + b"RBUF" + struct.pack("<I", pad + len(fb)) + bytes(pad) + fb + b"ENDT"
        tail = name_tag + rest + blobs; es = table(rflt)
    dyn = b"" if not driver else (b"HDYN" + struct.pack("<HQQ", 16, bo + len(section), len(name_tag)) + b"RLST" + struct.pack("<HQQ", 16, bo + len(section) + len(name_tag), len(rest) + len(blobs)) + b"UUID" + struct.pack("<H", 16) + uuid)
    funcs_b = struct.pack("<I", n) + b"".join(es) + dyn + b"ENDT"; total = bo + len(section) + len(tail)
    ov = p["osver"] if osver is None else int(osver)
    hdr = (b"MTLB" + struct.pack("<HHHBBI", p["word"], lib[0], lib[1], 0, p["os"], ov) + struct.pack("<9Q", total, fo, sum(len(e) for e in es), po, len(pubb), vo, len(privb), bo, len(section)))
    return hdr + funcs_b + pubb + privb + section + tail


def parse(b):
    """The MTLB container. One function: the fields of that function at the top level (name, type, air, lang, hash_ok, mdsz, bitcode). Several functions (4.INIX-530): the same
    top-level fields for the library, name "a,b", and `functions`: one dict per function with its own name, type, air, lang, hash_ok, mdsz, offt and bitcode. `section` is the whole
    bitcode section either way; every function's bitcode is the slice its OFFT names, as long as MDSZ says (the slices follow one another)."""
    if b[:4] != b"MTLB": raise Unsupported("not an MTLB container")
    word, lmaj, lmin, ftype, osb, osver = struct.unpack_from("<HHHBBI", b, 4)
    total, fo, fsz, po, psz, vo, vsz, bo, bsz = struct.unpack_from("<9Q", b, 0x10)
    n, = struct.unpack_from("<I", b, fo)
    if n < 1: raise Unsupported("a library without functions")
    sec, i, fns = b[bo:bo + bsz], fo + 4, []
    for _ in range(n):
        esz, = struct.unpack_from("<I", b, i); j, f = i + 4, {}
        while b[j:j + 4] != b"ENDT":
            tag = b[j:j + 4].decode(); ln, = struct.unpack_from("<H", b, j + 4); f[tag] = b[j + 6:j + 6 + ln]; j += 6 + ln
        i += esz
        mdsz, = struct.unpack("<Q", f["MDSZ"]); offt = struct.unpack("<3Q", f["OFFT"]); part = sec[offt[2]:offt[2] + mdsz]
        fns.append({"name": f["NAME"].rstrip(b"\0").decode(), "type": f["TYPE"][0], "air": struct.unpack("<2H", f["VERS"][:4]), "lang": struct.unpack("<2H", f["VERS"][4:]),
                    "hash_ok": hashlib.sha256(part).digest() == f["HASH"], "mdsz": mdsz, "offt": offt, "bitcode": part[WRAP:WRAP + struct.unpack_from("<I", part, 12)[0]]})
    one = fns[0]
    r = {"platform_word": word, "lib": (lmaj, lmin), "file_type": ftype, "os": osb, "os_version": osver, "total": total, "size_ok": total == len(b), "section": sec,
         "name": ",".join(f["name"] for f in fns), "type": one["type"], "air": one["air"], "lang": one["lang"], "mdsz": one["mdsz"] if n == 1 else sum(f["mdsz"] for f in fns),
         "hash_ok": all(f["hash_ok"] for f in fns) and sum(f["mdsz"] for f in fns) == bsz, "bitcode": one["bitcode"]}
    if n > 1: r["functions"] = fns
    return r


def repack(b):
    """Rebuild a library from its own parsed fields: proves the packer reproduces Apple's container."""
    p = parse(b); plat = "macosx" if p["os"] == 0x81 else "iphoneos"
    return pack(wrap(p["bitcode"]), p["name"], plat, p["type"], p["air"], p["lang"], p["lib"], p["os_version"])


# ---- MSL subset -> AIR ----
# Element types: MSL name -> (LLVM type, size and alignment in bytes, TBAA name, floating point). The oracle holds float, half, int, uint, short
# (docs/research/artifacts/inix-127/oracle/wide/metal), plus char, uchar and float4.
# The TBAA type node is the scalar's own name for float, half, int, short; char and the vector float4 hang directly under "omnipotent char" (one node fewer).
TYPES = {"float": ("float", 4, "float", True), "half": ("half", 2, "half", True), "int": ("i32", 4, "int", False), "uint": ("i32", 4, "int", False),
         "short": ("i16", 2, "short", False), "ushort": ("i16", 2, "short", False), "char": ("i8", 1, None, False), "uchar": ("i8", 1, None, False),
         "float4": ("<4 x float>", 16, None, True)}
# integer flags on add, sub and mul: Apple marks signed 32-bit arithmetic `nsw` (add and mul seen); 16-bit values are promoted to int and truncated, so no flag
INT_FLAGS = {"int": "nsw ", "uint": "", "short": "", "ushort": "", "char": "", "uchar": ""}
OPS = {"+": ("fadd", "add"), "-": ("fsub", "sub"), "*": ("fmul", "mul"), "/": ("fdiv", "div")}  # integer `div` becomes sdiv (int) or udiv (uint); 8 and 16-bit division is not in the oracle
COMMUTATIVE = "+*"
HEAD = r"""#include\s*<metal_stdlib>\s*using\s+namespace\s+metal;\s*kernel\s+void\s+(\w+)\s*\((.*)\)\s*\{\s*([^{}]*?)\s*\}\s*$"""
PARAM = [re.compile(r"device\s+const\s+(\w+)\s*\*\s*(\w+)\s*\[\[\s*buffer\((\d+)\)\s*\]\]$"), re.compile(r"device\s+(\w+)\s*\*\s*(\w+)\s*\[\[\s*buffer\((\d+)\)\s*\]\]$"),
         re.compile(r"constant\s+(\w+)\s*&\s*(\w+)\s*\[\[\s*buffer\((\d+)\)\s*\]\]$"), re.compile(r"uint\s+(\w+)\s*\[\[\s*thread_position_in_grid\s*\]\]$")]
BODY = re.compile(r"(\w+)\[(\w+)\]\s*=\s*(\w+)(?:\[(\w+)\])?\s*([-+*/])\s*(\w+)(?:\[(\w+)\])?\s*;$")
TEX = re.compile(r"texture2d<float,\s*access::read>\s*(\w+)\s*\[\[\s*texture\((\d+)\)\s*\]\]\s*,\s*texture2d<float,\s*access::write>\s*(\w+)\s*\[\[\s*texture\((\d+)\)\s*\]\]\s*,\s*"
                 r"uint2\s+(\w+)\s*\[\[\s*thread_position_in_grid\s*\]\]$")
TEX_BODY = re.compile(r"(\w+)\.write\(\s*(\w+)\.read\(\s*(\w+)\s*\)\s*,\s*(\w+)\s*\)\s*;$")

COMMON_HEAD = r"""; ModuleID = 'prototype.air'
source_filename = "@SRC@"
target datalayout = "e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32"
target triple = "@TRIPLE@"

"""
FLAGS = r"""!llvm.module.flags = !{!0, !1, !2, !3, !4, !5, !6, !7, !8}
!0 = !{i32 2, !"SDK Version", [2 x i32] [i32 @SDK@, i32 @SDK_MINOR@]}
!1 = !{i32 1, !"wchar_size", i32 4}
!2 = !{i32 7, !"frame-pointer", i32 2}
!3 = !{i32 7, !"air.max_device_buffers", i32 31}
!4 = !{i32 7, !"air.max_constant_buffers", i32 31}
!5 = !{i32 7, !"air.max_threadgroup_buffers", i32 31}
!6 = !{i32 7, !"air.max_textures", i32 128}
!7 = !{i32 7, !"air.max_read_write_textures", i32 8}
!8 = !{i32 7, !"air.max_samplers", i32 16}
"""
BUF_ATTRS = ('attributes #0 = { mustprogress nofree norecurse nosync nounwind willreturn memory(argmem: readwrite) "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="0" '
             '"no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }\n')
TEXTURE_LL = COMMON_HEAD + r"""define void @@K@(ptr addrspace(1) readonly captures(none) %0, ptr addrspace(1) captures(none) %1, <2 x i32> noundef %2) local_unnamed_addr #0 {
  %4 = tail call ptr addrspace(2) @air.get_read_sampler() #4
  %5 = tail call { <4 x float>, i8 } @air.read_texture_2d.v4f32(ptr addrspace(1) readonly captures(none) %0, ptr addrspace(2) %4, <2 x i32> %2, <2 x i32> zeroinitializer, i32 0, i32 1) #5
  %6 = extractvalue { <4 x float>, i8 } %5, 0
  tail call void @air.write_texture_2d.v4f32(ptr addrspace(1) captures(none) %1, <2 x i32> %2, <4 x float> %6, i32 0, i32 2) #6, !alias.scope !22
  ret void
}

declare ptr addrspace(2) @air.get_read_sampler() local_unnamed_addr #1
declare { <4 x float>, i8 } @air.read_texture_2d.v4f32(ptr addrspace(1) readonly captures(none), ptr addrspace(2), <2 x i32>, <2 x i32>, i32, i32) local_unnamed_addr #2
declare void @air.write_texture_2d.v4f32(ptr addrspace(1) captures(none), <2 x i32>, <4 x float>, i32, i32) local_unnamed_addr #3

attributes #0 = { mustprogress nounwind willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="128" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #1 = { mustprogress nofree nounwind willreturn memory(inaccessiblemem: read) }
attributes #2 = { mustprogress nofree nounwind willreturn memory(argmem: read) }
attributes #3 = { mustprogress nounwind willreturn memory(argmem: readwrite) }
attributes #4 = { nounwind willreturn memory(inaccessiblemem: read) }
attributes #5 = { nounwind willreturn memory(argmem: read) }
attributes #6 = { nounwind willreturn memory(argmem: readwrite) }

""" + FLAGS + r"""!air.kernel = !{!9}
!air.compile_options = !{!15, !16, !17}
!llvm.ident = !{!18}
!air.version = !{!19}
!air.language_version = !{!20}
!air.source_file_name = !{!21}

!9 = !{ptr @@K@, !10, !11}
!10 = !{}
!11 = !{!12, !13, !14}
!12 = !{i32 0, !"air.texture", !"air.location_index", i32 @SL@, i32 1, !"air.read", !"air.arg_type_name", !"texture2d<float, read>", !"air.arg_name", !"@S@"}
!13 = !{i32 1, !"air.texture", !"air.location_index", i32 @DL@, i32 1, !"air.write", !"air.arg_type_name", !"texture2d<float, write>", !"air.arg_name", !"@D@"}
!14 = !{i32 2, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint2", !"air.arg_name", !"@G@"}
!15 = !{!"air.compile.denorms_disable"}
!16 = !{!"air.compile.fast_math_enable"}
!17 = !{!"air.compile.framebuffer_fetch_enable"}
!18 = !{!"@IDENT@"}
!19 = !{i32 2, i32 @AIR1@, i32 0}
!20 = !{!"Metal", i32 @LANG0@, i32 @LANG1@, i32 0}
!21 = !{!"@SRC@"}
!22 = !{!23}
!23 = distinct !{!23, !24, !"air-alias-scope-textures"}
!24 = distinct !{!24, !"air-alias-scopes(@K@)"}
"""


def parse_kernel(msl):
    m = re.match(HEAD, msl.strip(), re.S)
    if not m: raise Unsupported("expected `#include <metal_stdlib> using namespace metal; kernel void name(...) { ... }`")
    name, params, body = m.group(1), [x.strip() for x in m.group(2).split(",")], m.group(3)
    t = TEX.match(", ".join(params))
    if t:
        b = TEX_BODY.match(body)
        if not b or b.group(1) != t.group(3) or b.group(2) != t.group(1) or b.group(3) != t.group(5) or b.group(4) != t.group(5):
            raise Unsupported("texture kernel body must be `dst.write(src.read(gid), gid);` over the declared names")
        return {"kind": "texture", "name": name, "src": t.group(1), "sl": t.group(2), "dst": t.group(3), "dl": t.group(4), "gid": t.group(5)}
    args, tid = [], None
    for p in params:
        for kind, rx in zip(("in", "out", "const", "tid"), PARAM):
            q = rx.match(p)
            if q:
                if kind == "tid": tid = q.group(1)
                else:
                    if q.group(1) not in TYPES: raise Unsupported(f"element type {q.group(1)!r} is not in the oracle")
                    args.append({"kind": kind, "type": q.group(1), "name": q.group(2), "loc": int(q.group(3))})
                break
        else:
            raise Unsupported(f"parameter {p!r}: only device buffers, constant scalar references and thread_position_in_grid are handled")
    if tid is None or [a["kind"] for a in args].count("out") != 1 or tid != params[-1].split()[1].split("[")[0] or args and params.index(params[-1]) != len(args):
        raise Unsupported("expected buffers and constants first, one output buffer, then `uint i [[thread_position_in_grid]]` last")
    b = BODY.match(body)
    if not b: raise Unsupported("kernel body must be one statement `out[i] = x[i] OP y[i];` or with one operand a constant scalar")
    o, oi, l, li, op, r, ri = b.groups()
    by = {a["name"]: a for a in args}
    if o not in by or by[o]["kind"] != "out" or oi != tid: raise Unsupported("the result must be stored to the output buffer at the thread index")
    operands = []
    for n, i in ((l, li), (r, ri)):
        a = by.get(n)
        if a is None or a["kind"] == "out" or (a["kind"] == "in") != (i == tid) or (a["kind"] == "const" and i is not None): raise Unsupported(f"operand {n}: expected buffer[i] or a constant scalar")
        operands.append(a)
    if len({a["type"] for a in args}) != 1: raise Unsupported("all buffers and constants must have the same element type")
    ty = args[0]["type"]
    if op == "/" and ty not in ("float", "half", "float4", "int", "uint"): raise Unsupported(f"`/` on {ty} is not in the oracle")
    return {"kind": "buffers", "name": name, "args": args, "tid": tid, "type": ty, "op": op, "operands": operands, "out": by[o]}


class Scopes:
    """Alias-scope metadata numbered as Apple does: a node first, then the children it introduces (argument scopes, then the shared domain)."""
    def __init__(self, first, kernel):
        self.n, self.lines, self.ids, self.kernel = first, {}, {}, kernel

    def node(self, key):
        if key in self.ids: return self.ids[key]
        i = self.ids[key] = self.n; self.n += 1
        if key[0] == "list":
            kids = [self.node(("arg", c)) for c in key[1]]
            self.lines[i] = "!{" + ", ".join(f"!{x}" for x in kids) + "}"
        elif key[0] == "domain":
            self.lines[i] = f'distinct !{{!{i}, !"air-alias-scopes({self.kernel})"}}'
        else:  # ("arg", number)
            dom = self.node(("domain",))
            self.lines[i] = f'distinct !{{!{i}, !{dom}, !"air-alias-scope-arg({key[1]})"}}'
        return i


# Apple-dialect text (typed pointers, pre-LLVM-19 attribute spellings) for the texture kernel: the opaque text above, rewritten. These attribute groups are what
# Apple's own `metal-opt -S` prints for the oracle module (docs/research/artifacts/inix-127/oracle/wide/metal/copy_texture-macosx.air).
TEXT, SAMP = "%struct._texture_2d_t", "%struct._sampler_t"
TYPED_TEXTTURE_ATTRS = {1: "inaccessiblememonly mustprogress nofree nounwind readonly willreturn", 2: "argmemonly mustprogress nofree nounwind readonly willreturn",
                       3: "argmemonly mustprogress nounwind willreturn", 4: "inaccessiblememonly nounwind readonly willreturn", 5: "argmemonly nounwind readonly willreturn",
                       6: "argmemonly nounwind willreturn"}


def typed_texture(t):
    t = t.replace("ptr addrspace(1)", TEXT + " addrspace(1)*").replace("ptr addrspace(2)", SAMP + " addrspace(2)*").replace("captures(none)", "nocapture")
    for n, a in TYPED_TEXTTURE_ATTRS.items(): t = re.sub(rf"^attributes #{n} = .*$", f"attributes #{n} = {{ {a} }}", t, flags=re.M)
    t = t.replace("\n\n", f"\n{TEXT} = type opaque\n{SAMP} = type opaque\n\n", 1)  # after the target triple line
    return t.replace("!{ptr @@K@,", f"!{{void ({TEXT} addrspace(1)*, {TEXT} addrspace(1)*, <2 x i32>)* @@K@,")


def kernel_ll(k, platform="macosx", src="Shader.metal", typed=False):
    """typed=False: LLVM 22 text (opaque pointers) for llvm-as. typed=True: the Apple dialect for Apple's metal-as."""
    P = PLATFORM[platform]; triple = P["triple"]
    fill = lambda t: t.replace("@SDK@", str(P["sdk"])).replace("@SDK_MINOR@", str(P.get("sdk_minor", 0))).replace("@IDENT@", P["ident"]).replace("@AIR1@", str(P["air"][1])).replace("@LANG0@", str(P["lang"][0])).replace("@LANG1@", str(P["lang"][1]))
    if k["kind"] == "texture":
        t = typed_texture(TEXTURE_LL) if typed else TEXTURE_LL
        for key, v in (("@TRIPLE@", triple), ("@SRC@", src), ("@K@", k["name"]), ("@SL@", k["sl"]), ("@DL@", k["dl"]), ("@S@", k["src"]), ("@D@", k["dst"]), ("@G@", k["gid"])): t = t.replace(key, v)
        return fill(t)
    llty, size, tbaa, is_float = TYPES[k["type"]]
    if P["scalar_tbaa"] and k["type"] == "float4": tbaa = "float"  # Metal 4.1: the vector's access tag names the scalar type
    args = k["args"]; n = len(args)
    plist, meta, ptys = [], [], []
    ptr = (lambda space: f"{llty} addrspace({space})*") if typed else (lambda space: f"ptr addrspace({space})")
    nocap = "nocapture" if typed else "captures(none)"
    for i, a in enumerate(args):
        if a["kind"] == "const":
            plist.append(f'{ptr(2)} noundef readonly align {size} {nocap} dereferenceable({size}) "air-buffer-no-alias" %{i}'); ptys.append(ptr(2))
            meta.append(f'!{{i32 {i}, !"air.buffer", !"air.buffer_size", i32 {size}, !"air.location_index", i32 {a["loc"]}, i32 1, !"air.read", !"air.address_space", i32 2, '
                        f'!"air.arg_type_size", i32 {size}, !"air.arg_type_align_size", i32 {size}, !"air.arg_type_name", !"{a["type"]}", !"air.arg_name", !"{a["name"]}"}}')
        else:
            plist.append(f'{ptr(1)} noundef {"readonly" if a["kind"] == "in" else "writeonly"} {nocap} "air-buffer-no-alias" %{i}'); ptys.append(ptr(1))
            meta.append(f'!{{i32 {i}, !"air.buffer", !"air.location_index", i32 {a["loc"]}, i32 1, !"{"air.read" if a["kind"] == "in" else "air.read_write"}", !"air.address_space", i32 1, '
                        f'!"air.arg_type_size", i32 {size}, !"air.arg_type_align_size", i32 {size}, !"air.arg_type_name", !"{a["type"]}", !"air.arg_name", !"{a["name"]}"}}')
    plist.append(f"i32 noundef %{n}"); ptys.append("i32")
    meta.append(f'!{{i32 {n}, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"{k["tid"]}"}}')
    base = 12 + n + 1  # first node after the argument nodes: compile options x3, ident, air.version, language, source name, then the TBAA nodes
    tb = base + 7
    chain = [f'!{{!{tb + 1}, !{tb + 1}, i64 0}}']  # the access tag, then the type nodes
    chain += [f'!{{!"{tbaa}", !{tb + 2}, i64 0}}', f'!{{!"omnipotent char", !{tb + 3}, i64 0}}', '!{!"Simple C++ TBAA"}'] if tbaa else [f'!{{!"omnipotent char", !{tb + 2}, i64 0}}', '!{!"Simple C++ TBAA"}']
    sc = Scopes(tb + len(chain), k["name"])
    where = {a["name"]: i for i, a in enumerate(args)}
    body, v = [f"  %{n + 2} = zext i32 %{n} to i64"], n + 3  # %{n+1} is the unnamed entry block
    ext = n + 2

    def access(argi, value=None):
        nonlocal v
        sid = sc.node(("list", (argi,))); nid = sc.node(("list", tuple(i for i in range(n) if i != argi)))
        tail = f", align {size}, !tbaa !{tb}, !alias.scope !{sid}, !noalias !{nid}"
        if args[argi]["kind"] == "const":
            body.append(f"  %{v} = load {llty}, {ptr(2)} %{argi}{tail}"); v += 1; return v - 1
        body.append(f"  %{v} = getelementptr inbounds {llty}, {ptr(1)} %{argi}, i64 %{ext}"); g = v; v += 1
        if value is not None:
            body.append(f"  store {llty} %{value}, {ptr(1)} %{g}{tail}"); return None
        body.append(f"  %{v} = load {llty}, {ptr(1)} %{g}{tail}"); v += 1; return v - 1
    left, right = [access(where[o["name"]]) for o in k["operands"]]
    op = k["op"]
    if op in COMMUTATIVE: left, right = right, left  # LLVM puts the operand loaded last first; the oracle shows this for + and *
    if is_float: mnemonic, flags = OPS[op][0], "fast "
    elif op == "/": mnemonic, flags = ("sdiv" if k["type"] == "int" else "udiv"), ""
    else: mnemonic, flags = OPS[op][1], (INT_FLAGS[k["type"]])
    body.append(f"  %{v} = {mnemonic} {flags}{llty} %{left}, %{right}"); v += 1
    access(where[k["out"]["name"]], v - 1)
    body.append("  ret void")
    out = [COMMON_HEAD + f"define void @{k['name']}(" + ", ".join(plist) + ") local_unnamed_addr #0 {"] + body + ["}", "", (BUF_ATTRS.replace("mustprogress nofree norecurse nosync nounwind willreturn memory(argmem: readwrite)", "argmemonly mustprogress nofree norecurse nosync nounwind willreturn") if typed else BUF_ATTRS) + FLAGS +
           f"!air.kernel = !{{!9}}\n!air.compile_options = !{{!{base}, !{base + 1}, !{base + 2}}}\n!llvm.ident = !{{!{base + 3}}}\n!air.version = !{{!{base + 4}}}\n"
           f"!air.language_version = !{{!{base + 5}}}\n!air.source_file_name = !{{!{base + 6}}}\n", (f"!9 = !{{void ({', '.join(ptys)})* @{k['name']}, !10, !11}}" if typed else f"!9 = !{{ptr @{k['name']}, !10, !11}}"), "!10 = !{}",
           "!11 = !{" + ", ".join(f"!{12 + i}" for i in range(n + 1)) + "}"]
    out += [f"!{12 + i} = {m}" for i, m in enumerate(meta)]
    out += [f'!{base} = !{{!"air.compile.denorms_disable"}}', f'!{base + 1} = !{{!"air.compile.fast_math_enable"}}', f'!{base + 2} = !{{!"air.compile.framebuffer_fetch_enable"}}',
            f'!{base + 3} = !{{!"@IDENT@"}}', f"!{base + 4} = !{{i32 2, i32 @AIR1@, i32 0}}", f'!{base + 5} = !{{!"Metal", i32 @LANG0@, i32 @LANG1@, i32 0}}',
            f'!{base + 6} = !{{!"@SRC@"}}'] + [f"!{tb + i} = {c}" for i, c in enumerate(chain)]
    lines = sc.lines
    out += [f"!{i} = {lines[i]}" for i in sorted(lines)]
    t = "\n".join(out) + "\n"
    for key, val in (("@TRIPLE@", triple), ("@SRC@", src)): t = t.replace(key, val)
    return fill(t)


def msl_to_air_ll(msl, platform="macosx", src="Shader.metal", typed=False):
    return kernel_ll(parse_kernel(msl), platform, src, typed)


def link_ll(ll):
    """What AIR-LLD changed in the oracle: it dropped air.source_file_name and renamed the module source to the function name."""
    name = re.search(r"define void @(\w+)\(", ll).group(1)
    ll = re.sub(r"^!air\.source_file_name = .*\n", "", ll, flags=re.M)
    if "@air.get_read_sampler()" in ll:  # texture kernels: the linker lists the declarations as write, read, sampler and renumbers their attribute groups
        d = {m.group(1): m.group(0) for m in re.finditer(r"^declare .*? @(air\.[\w.]+)\(.*$", ll, re.M)}
        w, r, g = d["air.write_texture_2d.v4f32"], d["air.read_texture_2d.v4f32"], d["air.get_read_sampler"]
        ll = ll.replace(g + "\n", "").replace(w + "\n", "").replace(r + "\n", "")
        ll = ll.replace("\nattributes #0", "\n" + w[:-2] + "#1\n" + r + "\n" + g[:-2] + "#3\n\nattributes #0", 1)
        a1, a3 = re.search(r"^attributes #1 = (.*)$", ll, re.M).group(1), re.search(r"^attributes #3 = (.*)$", ll, re.M).group(1)
        ll = ll.replace("attributes #1 = " + a1, "attributes #1 = @@3").replace("attributes #3 = " + a3, "attributes #3 = " + a1).replace("@@3", a3)
    return re.sub(r'^source_filename = ".*"$', f'source_filename = "{name}"', ll, flags=re.M)


def llvm(tool, data, *args):
    p = subprocess.run([tool, *args, "-o", "-", "-"], input=data, capture_output=True)
    if p.returncode: raise RuntimeError(p.stderr.decode())
    return p.stdout


def apple_tool(exe, args, env):
    raise RuntimeError(f"Apple's {exe} (Wine Metal tools) is no longer available; use native scripts/appletools/msl.py or pass --llvm-as for offline structure checks")


# Version string of the tool that wrote the module (the symbol table's string table carries it). The Metal Developer Tools for Windows are 32023.850.1; Xcode 26.0 writes 32023.830.2.
TOOL_VERSION, LINKER_AIR_MINOR = b"32023.850.1", 8


def apple_as(ll, env=os.environ):
    """Assemble Apple-dialect text with Apple's metal-as.exe under offline Wine (4.INIX-246); returns the wrapped bitcode its own writer produces (an `.air` file)."""
    with tempfile.TemporaryDirectory(dir=env.get("INIX_TEST_TMPDIR") or None) as d:
        src, out = os.path.join(d, "in.ll"), os.path.join(d, "out.air")
        with open(src, "w") as f: f.write(ll)
        rc, text = apple_tool("metal-as.exe", [src, "-o", out], env)
        if rc != 0 or not os.path.exists(out): raise RuntimeError(f"metal-as failed (exit {rc}): {text.strip()}")
        with open(out, "rb") as f: return wrap(f.read())


def apple_link(air, name, platform="macosx", env=os.environ):
    """Apple's own linker step (`metallib.exe`, the AIR-LLD of the Metal Developer Tools) over an `.air` file, packed with our MTLB packer. Its bitcode, rewritten by the linker, has the
    constant and metadata order of Xcode's libraries (4.INIX-414). Only the tool version string in the string table is the Windows tools' (same length); it is set to Xcode 26.0's."""
    with tempfile.TemporaryDirectory(dir=env.get("INIX_TEST_TMPDIR") or None) as d:
        src, out = os.path.join(d, "in.air"), os.path.join(d, "out.metallib")
        with open(src, "wb") as f: f.write(air)
        rc, text = apple_tool("metallib.exe", ["--split-module", src, "-o", out], env)
        if rc != 0 or not os.path.exists(out): raise RuntimeError(f"metallib failed (exit {rc}): {text.strip()}")
        with open(out, "rb") as f: p = parse(f.read())
    bc = p["bitcode"]
    if bc.count(TOOL_VERSION) != 1: raise RuntimeError(f"expected the tool version {TOOL_VERSION.decode()} once in the linked bitcode, found {bc.count(TOOL_VERSION)}")
    bc = bc.replace(TOOL_VERSION, PLATFORM[platform]["xver"])
    if PLATFORM[platform]["air"][1] != LINKER_AIR_MINOR:  # the Windows linker takes AIR 2.8 only (4.INIX-530): its output is rewritten into what Xcode 27's linker writes for 2.9
        import airv29
        bc = airv29.bump(bc, LINKER_AIR_MINOR, PLATFORM[platform]["air"][1])
    return pack(wrap(bc), name, platform)


def compile_msl(msl, platform="macosx", src="Shader.metal", writer="apple", env=os.environ):
    """writer "apple": Apple-dialect text through metal-as and Apple's linker; the bytes equal Xcode 26's (4.INIX-414). "llvm": host llvm-as, kept for the offline structure tests."""
    if writer not in ("apple", "llvm", "native"): raise ValueError(writer)
    ll = msl_to_air_ll(msl, platform, src, typed=writer != "llvm")
    if writer == "native":   # 4.INIX-534: no Apple tool; the module is written by bcw.py
        import bcw
        name = re.search(r"define void @(\w+)\(", ll).group(1); pl = PLATFORM[platform]; producer = pl["xver"].decode()
        ftype = {"air.kernel": 2}["air.kernel"]
        return wrap(bcw.air_bitcode(ll, producer)), pack(wrap(bcw.module_bitcode(ll, name, producer)), name, platform)
    name = re.search(r"define void @(\w+)\(", ll).group(1)
    if writer == "apple":
        air = apple_as(ll, env)
        want = PLATFORM[platform]["air"][1]
        link_in = air if want == LINKER_AIR_MINOR else apple_as(ll.replace(f"!{{i32 2, i32 {want}, i32 0}}", f"!{{i32 2, i32 {LINKER_AIR_MINOR}, i32 0}}"), env)
        return air, apple_link(link_in, name, platform, env)
    asm = lambda t: wrap(llvm("llvm-as", t.encode()))
    return asm(ll), pack(asm(link_ll(ll)), name, platform)


# ---- canonical form of a module, independent of metadata numbering and ordering ----
def canon_ll(ll):
    nodes = {m.group(1): m.group(3) for m in re.finditer(r"^!(\d+) = (distinct )?!\{(.*)\}$", ll, re.M)}
    named = {m.group(1): m.group(2) for m in re.finditer(r"^!([A-Za-z_.]+) = !\{(.*)\}$", ll, re.M)}

    def split(s):
        out, cur, q, d = [], "", False, 0
        for c in s:
            q ^= c == '"'
            d += (not q) * ((c in "[{(") - (c in "]})"))
            if c == "," and not q and d == 0: out.append(cur.strip()); cur = ""
            else: cur += c
        return out + [cur.strip()] if cur.strip() else out

    def res(ref, stack):
        n = ref[1:]
        if n in stack: return f"^{len(stack) - stack.index(n)}"
        return "{" + ",".join(res(x, stack + [n]) if re.fullmatch(r"!\d+", x) else x for x in split(nodes[n])) + "}"
    body = []
    for line in ll.splitlines():
        if line.startswith(("; ModuleID", "!")): continue
        body.append(re.sub(r"!(\d+)", lambda m: res(m.group(0), []), line))
    nm = {k: sorted(res(x, []) if re.fullmatch(r"!\d+", x) else x for x in split(v)) for k, v in named.items() if k not in ("llvm.ident", "air.source_file_name")}  # compiler ident and absolute source path are build-environment strings
    return body, nm


def disasm(bc): return llvm("llvm-dis", bc).decode()


def main(argv):
    try:
        if argv[1] == "compile":
            llvm_route = "--llvm-as" in argv; argv = [a for a in argv if a != "--llvm-as"]
            plat = argv[4] if len(argv) > 4 else "macosx"
            air, lib = compile_msl(open(argv[2]).read(), plat, os.path.basename(argv[2]), "llvm" if llvm_route else "native")
            for path, data in ((argv[3] + ".air", air), (argv[3], lib)):
                with open(path, "wb") as f: f.write(data)
        elif argv[1] == "info":
            with open(argv[2], "rb") as f: p = parse(f.read()); p.pop("section"); p.pop("bitcode"); print(p)
        else:
            raise IndexError
    except (Unsupported, IndexError, RuntimeError, FileNotFoundError) as e:
        print(f"metal: {e or __doc__}", file=sys.stderr); return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
