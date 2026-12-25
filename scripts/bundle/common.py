"""Shared platform table and a small Mach-O reader for the bundle tools (INIX-022). Python standard library only."""
import os, struct

# name -> Info.plist platform name, DTPlatformName, UIDeviceFamily, LC_BUILD_VERSION platform id, deep (Contents/) bundle.
# Values follow the Xcode platform Info.plist AdditionalInfo and SDKSettings.json SupportedTargets (checked in evidence.py).
PLATFORMS = {
    "iphoneos": ("iPhoneOS", [1, 2], 2, False), "iphonesimulator": ("iPhoneSimulator", [1, 2], 7, False),
    "appletvos": ("AppleTVOS", [3], 3, False), "appletvsimulator": ("AppleTVSimulator", [3], 8, False),
    "watchos": ("WatchOS", [4], 4, False), "watchsimulator": ("WatchSimulator", [4], 9, False),
    "xros": ("XROS", [7], 11, False), "xrsimulator": ("XRSimulator", [7], 12, False),
    "macosx": ("MacOSX", None, 1, True),
}
# xpc, bundle (loadable plug-in) and loginitem (an app in Contents/Library/LoginItems) exist on macOS only (INIX-165).
PACKAGE_TYPE = {"app": "APPL", "appex": "XPC!", "framework": "FMWK", "xpc": "XPC!", "bundle": "BNDL", "loginitem": "APPL", "xctest": "BNDL"}
MACOS_ONLY_KINDS = ("xpc", "bundle", "loginitem")
# A companion watch app is embedded in the iOS app of the same device or simulator family.
WATCH_HOST = {"watchos": "iphoneos", "watchsimulator": "iphonesimulator"}

def sp_to_platform(sp):
    return next((k for k, v in PLATFORMS.items() if v[0] == sp), None)

def layout(platform, kind, version="A"):
    """Relative paths inside one bundle (a macOS framework version is A unless the bundle says otherwise): exe_dir, res, info, frameworks, plugins, watch. Spec lines are cited in the research note."""
    deep = PLATFORMS[platform][3]
    if kind == "framework":
        base = f"Versions/{version}" if deep else ""
        return dict(exe_dir=base, res=base + ("/Resources" if deep else ""), info=(base + "/Resources/" if deep else "") + "Info.plist")
    c = "Contents/" if deep else ""
    return dict(exe_dir=c + "MacOS" if deep else "", res=c + "Resources" if deep else "", info=c + "Info.plist", pkginfo=c + "PkgInfo",
                frameworks=c + "Frameworks", plugins=c + "PlugIns", watch=c + "Watch", xpc=c + "XPCServices", loginitem=c + "Library/LoginItems", codesig=c + "_CodeSignature")

# ---- Mach-O (thin or fat, little-endian only) ----
LC_REQ_DYLD = 0x80000000
LOAD_DYLIB, LOAD_WEAK, REEXPORT, RPATH, ID_DYLIB, BUILD_VERSION = 0xC, 0x18 | LC_REQ_DYLD, 0x1F | LC_REQ_DYLD, 0x1C | LC_REQ_DYLD, 0xD, 0x32

def macho(path, index=0):
    """Return {platform, minos, sdk, filetype, deps, rpaths, id} of slice INDEX (default the first), or None if not a Mach-O or no such slice."""
    with open(path, "rb") as f: d = f.read()
    if d[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        n = struct.unpack(">I", d[4:8])[0]
        if index >= n: return None
        if d[3] == 0xbe: off = struct.unpack(">I", d[16 + 20 * index:20 + 20 * index])[0]
        else: off = struct.unpack(">Q", d[16 + 32 * index:24 + 32 * index])[0]
        d = d[off:]
    elif index: return None
    if d[:4] not in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"): return None
    is64 = d[:4] == b"\xcf\xfa\xed\xfe"
    _, _, _, ftype, ncmds, _ = struct.unpack("<6I", d[:24]); p = 32 if is64 else 28
    out = dict(platform=None, minos=None, sdk=None, filetype=ftype, deps=[], rpaths=[], id=None)
    ver = lambda v: f"{v >> 16}.{(v >> 8) & 255}" + (f".{v & 255}" if v & 255 else "")
    for _ in range(ncmds):
        cmd, size = struct.unpack("<2I", d[p:p + 8]); body = d[p:p + size]
        if cmd == BUILD_VERSION:
            out["platform"], out["minos"], out["sdk"] = struct.unpack("<3I", body[8:20]); out["minos"], out["sdk"] = ver(out["minos"]), ver(out["sdk"])
        elif cmd in (0x24, 0x25, 0x2F, 0x30):  # legacy LC_VERSION_MIN_{MACOSX,IPHONEOS,TVOS,WATCHOS}
            out["platform"] = {0x24: 1, 0x25: 2, 0x2F: 3, 0x30: 4}[cmd]; out["minos"], out["sdk"] = ver(struct.unpack("<I", body[8:12])[0]), ver(struct.unpack("<I", body[12:16])[0])
        elif cmd in (LOAD_DYLIB, LOAD_WEAK, REEXPORT, ID_DYLIB, RPATH):
            o = struct.unpack("<I", body[8:12])[0]
            s = body[o:].split(b"\0")[0].decode()
            if cmd == RPATH: out["rpaths"].append(s)
            elif cmd == ID_DYLIB: out["id"] = s
            else: out["deps"].append(s); out["weak"] = out.get("weak", []) + ([s] if cmd == LOAD_WEAK else [])
        p += size
    return out

def macho_slices(path):
    """macho() of every slice of a thin or fat Mach-O, in file order ([] if not a Mach-O)."""
    out = []
    while (m := macho(path, len(out))) is not None: out.append(m)
    return out

def ver_key(v):
    return tuple(int(x) for x in str(v).split(".")) if v else ()

CPU = {(0x100000c, 0): "arm64", (0x100000c, 2): "arm64e", (0x100000c, 12): "arm64e.x1", (0x1000007, 3): "x86_64", (0x200000c, 1): "arm64_32"}
LC_UUID = 0x1B

def slices(path):
    """Return [(cpu name, uuid hex or None, filetype)] for every slice of a thin or fat little-endian Mach-O, or [] if it is neither (INIX-124)."""
    with open(path, "rb") as f: d = f.read()
    parts = []
    if d[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        wide = d[3] == 0xbf; n = struct.unpack(">I", d[4:8])[0]; sz = 32 if wide else 20
        for i in range(n):
            e = d[8 + i * sz:8 + (i + 1) * sz]
            off = struct.unpack(">Q", e[8:16])[0] if wide else struct.unpack(">I", e[8:12])[0]
            parts.append(d[off:])
    else: parts.append(d)
    out = []
    for m in parts:
        if m[:4] not in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"): return []  # 32-bit: the arm64_32 slice of a watch app
        cpu, sub, ftype, ncmds = struct.unpack("<4I", m[4:8] + m[8:12] + m[12:20]); p = 32 if m[0] == 0xcf else 28; uuid = None
        for _ in range(ncmds):
            cmd, size = struct.unpack("<2I", m[p:p + 8])
            if cmd == LC_UUID: uuid = m[p + 8:p + 24].hex()
            p += size
        out.append((CPU.get((cpu, sub & 0xff), f"cpu{cpu:#x}.{sub & 0xff}"), uuid, ftype))
    return out

def make_fat(thin):
    """Concatenate thin Mach-O byte strings into a 32-bit fat file (16 KiB-aligned slices), like lipo."""
    hdr = 8 + 20 * len(thin); off = (hdr + 0x3fff) & ~0x3fff; ents = b""; body = b""
    for t in thin:
        cpu, sub = struct.unpack("<2I", t[4:12]); body += b"\0" * (-(off + len(body)) % 0x4000)
        ents += struct.pack(">5I", cpu, sub, off + len(body), len(t), 14); body += t
    return b"\xca\xfe\xba\xbe" + struct.pack(">I", len(thin)) + ents + b"\0" * (off - hdr) + body

def make_macho(platform, deps=(), rpaths=(), minos=(17, 0), sdk=(27, 0), ftype=2, dylib_id=None, uuid=None, cpu=(0x100000c, 0)):
    """Build a tiny, structurally valid Mach-O (load commands only, no code) for fixtures; arm64 unless cpu says otherwise."""
    pad = lambda b: b + b"\0" * (-len(b) % 8)
    cmds = [struct.pack("<6I", 0x32, 24, PLATFORMS[platform][2], minos[0] << 16 | minos[1] << 8, sdk[0] << 16 | sdk[1] << 8, 0)]
    for c, names in ((LOAD_DYLIB, deps), (RPATH, rpaths), (ID_DYLIB, [dylib_id] if dylib_id else [])):
        for s in names:
            b = pad(struct.pack("<3I", c, 0, 12) + s.encode() + b"\0" + (b"\0" * 8 if c != RPATH else b""))
            cmds.append(struct.pack("<2I", c, len(b)) + b[8:])
    if uuid: cmds.append(struct.pack("<2I", LC_UUID, 24) + bytes.fromhex(uuid))
    body = b"".join(cmds)
    return struct.pack("<8I", 0xfeedfacf, cpu[0], cpu[1], ftype, len(cmds), len(body), 0, 0) + body

def rpath_expand(p, exe_dir, loader_dir):
    return os.path.normpath(p.replace("@executable_path", exe_dir).replace("@loader_path", loader_dir))
