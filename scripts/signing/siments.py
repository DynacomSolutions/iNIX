#!/usr/bin/env python3
"""11.INIX-602: entitlements of a simulator executable, the way Xcode places them (8.INIX-424).

The simulator refuses to spawn an executable whose code signature carries entitlements (CoreSimulator LaunchdSimError 162 "Codesigning issue" or
163 "Security policy issue"; the 11.INIX-573 launch table: persist_net). Xcode links them into the executable instead, as the sections
__TEXT,__entitlements (the XML plist, `<target>.app-Simulated.xcent`) and __TEXT,__ents_der (its DER form, what `derq` writes), and signs the simulator
build without entitlements. This module writes both files and the linker flags, says whether an executable already carries them, and reads them back.

  siments.py --self-test
  python3 -I scripts/signing/siments.py show EXECUTABLE          prints the __TEXT,__entitlements plist of a Mach-O (first 64-bit slice)

Standard library only.
"""
import os, plistlib, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "swiftbuild", "standins"))
import derq  # noqa: E402

SIMULATOR_PLATFORMS = {7: "iOS", 8: "tvOS", 9: "watchOS", 12: "visionOS"}  # LC_BUILD_VERSION platform ids of the simulators


def expand(ents, team):
    """Xcode replaces $(AppIdentifierPrefix) and $(TeamIdentifierPrefix) with the team ID and a dot; without a team the value stays as written."""
    if not team: return ents
    f = lambda v: v.replace("$(AppIdentifierPrefix)", team + ".").replace("$(TeamIdentifierPrefix)", team + ".") if isinstance(v, str) else \
        [f(x) for x in v] if isinstance(v, list) else {k: f(x) for k, x in v.items()} if isinstance(v, dict) else v
    return f(ents)


def write(ents, out_dir, name):
    """Write <name>-Simulated.xcent (XML plist) and <name>-Simulated.xcent.der; return their paths."""
    os.makedirs(out_dir, exist_ok=True)
    xcent, der = os.path.join(out_dir, f"{name}-Simulated.xcent"), os.path.join(out_dir, f"{name}-Simulated.xcent.der")
    with open(xcent, "wb") as f: plistlib.dump(ents, f, fmt=plistlib.FMT_XML)
    with open(der, "wb") as f: f.write(derq.encode(ents))
    return xcent, der


def link_flags(xcent, der):
    """Clang driver flags that link both files as Xcode does for a simulator target."""
    return [f"-Wl,-sectcreate,__TEXT,__entitlements,{xcent}", f"-Wl,-sectcreate,__TEXT,__ents_der,{der}"]


def _slice(d):
    """Offset of the first 64-bit little-endian Mach-O slice of d (thin or fat), or None."""
    if d[:4] == b"\xcf\xfa\xed\xfe": return 0
    if d[:4] == b"\xca\xfe\xba\xbe":
        for i in range(struct.unpack(">I", d[4:8])[0]):
            o = struct.unpack(">I", d[16 + 20 * i:20 + 20 * i])[0]
            if d[o:o + 4] == b"\xcf\xfa\xed\xfe": return o
    return None


def _walk(d):
    """(platform id or None, {(segment, section): bytes}) of the first 64-bit slice."""
    o = _slice(d)
    if o is None: return None, {}
    ncmds = struct.unpack("<I", d[o + 16:o + 20])[0]; p = o + 32; plat = None; secs = {}
    for _ in range(ncmds):
        cmd, size = struct.unpack("<II", d[p:p + 8])
        if cmd == 0x32: plat = struct.unpack("<I", d[p + 8:p + 12])[0]
        elif cmd == 0x19:   # LC_SEGMENT_64
            for k in range(struct.unpack("<I", d[p + 64:p + 68])[0]):
                s = p + 72 + 80 * k
                sect, seg = d[s:s + 16].rstrip(b"\0").decode(), d[s + 16:s + 32].rstrip(b"\0").decode()
                addr_size, off = struct.unpack("<Q", d[s + 40:s + 48])[0], struct.unpack("<I", d[s + 48:s + 52])[0]
                secs[(seg, sect)] = bytes(d[o + off:o + off + addr_size])
        p += size
    return plat, secs


def simulator(path):
    """Name of the simulator platform of an executable (iOS, tvOS, watchOS, visionOS), or None."""
    try: d = open(path, "rb").read()
    except OSError: return None
    return SIMULATOR_PLATFORMS.get(_walk(d)[0])


def linked(path):
    """The __TEXT,__entitlements plist of an executable as a dict, or None when it has none."""
    try: d = open(path, "rb").read()
    except OSError: return None
    raw = _walk(d)[1].get(("__TEXT", "__entitlements"))
    if not raw: return None
    try: return plistlib.loads(raw.rstrip(b"\0"))
    except Exception: return None


def sign_entitlements(exe, ents):
    """What a signature of `exe` should carry: None for a simulator executable that links its entitlements (Xcode signs it without them), else `ents`."""
    return None if ents and simulator(exe) and linked(exe) is not None else ents


def _macho(platform, sections):
    """A minimal thin arm64 Mach-O with LC_BUILD_VERSION and one __TEXT segment holding `sections` ({name: bytes}), for the self-test."""
    body = b"".join(sections.values()); nsec = len(sections)
    seg_size = 72 + 80 * nsec; bv = struct.pack("<IIIIII", 0x32, 24, platform, 0x1b0000, 0x1b0000, 0)
    hdr_len = 32 + seg_size + len(bv); off = hdr_len; secs = b""
    for name, data in sections.items():
        secs += name.encode().ljust(16, b"\0") + b"__TEXT".ljust(16, b"\0") + struct.pack("<QQIIIIIIII", off, len(data), off, 0, 0, 0, 0, 0, 0, 0); off += len(data)
    seg = struct.pack("<II", 0x19, seg_size) + b"__TEXT".ljust(16, b"\0") + struct.pack("<QQQQIIII", 0, off, 0, off, 5, 5, nsec, 0) + secs
    return struct.pack("<IiiIIIII", 0xfeedfacf, 0x0100000C, 0, 2, 2, seg_size + len(bv), 0, 0) + seg + bv + body


def self_test():
    import tempfile
    ents = {"com.apple.security.application-groups": ["group.uk.co.dynacom.inix.persistnet"]}
    with tempfile.TemporaryDirectory() as t:
        x, der = write(ents, t, "Probe.app")
        assert plistlib.load(open(x, "rb")) == ents and open(der, "rb").read()[:1] == b"\x70", "xcent is the plist, the DER blob is [APPLICATION 16]"
        assert link_flags(x, der) == [f"-Wl,-sectcreate,__TEXT,__entitlements,{x}", f"-Wl,-sectcreate,__TEXT,__ents_der,{der}"]
        sim = os.path.join(t, "sim"); open(sim, "wb").write(_macho(7, {"__entitlements": open(x, "rb").read(), "__ents_der": open(der, "rb").read()}))
        dev = os.path.join(t, "dev"); open(dev, "wb").write(_macho(2, {"__entitlements": open(x, "rb").read()}))
        bare = os.path.join(t, "bare"); open(bare, "wb").write(_macho(7, {"__text": b"\0" * 8}))
        assert simulator(sim) == "iOS" and simulator(dev) is None and linked(sim) == ents
        assert sign_entitlements(sim, "e.plist") is None, "a simulator executable that links its entitlements is signed without them"
        assert sign_entitlements(dev, "e.plist") == "e.plist", "device code keeps entitlements in the signature"
        assert sign_entitlements(bare, "e.plist") == "e.plist", "a simulator executable without the section keeps them (the stand-in warns)"
        assert linked(bare) is None and linked(os.path.join(t, "missing")) is None
    k = {"keychain-access-groups": ["$(AppIdentifierPrefix)a.b"], "x": True}
    assert expand(k, "TEAM000001") == {"keychain-access-groups": ["TEAM000001.a.b"], "x": True} and expand(k, None) == k
    print("siments self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif sys.argv[1:2] == ["show"] and len(sys.argv) == 3: print(linked(sys.argv[2]))
    else: sys.exit(__doc__)
