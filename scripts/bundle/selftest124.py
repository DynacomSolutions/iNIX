#!/usr/bin/env python3
"""Offline self-test for the .xcarchive, IPA export, .pkg and .dmg support (INIX-124): positives plus negative mutants.

  python3 -I selftest124.py
Scratch goes under $INIX_TEST_TMPDIR (default: the system temporary directory) and is removed afterwards.
"""
import gzip, hashlib, os, plistlib, re, shutil, stat, struct, subprocess, sys, tempfile, zipfile, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import apple_pkg, archive as ar
from common import make_macho, make_fat, slices
from assemble import assemble, make_xcarchive, export_ipa, make_ipa, make_macos_pkg
from check import check_xcarchive, check_ipa, check_pkg, check_dmg

T = tempfile.mkdtemp(prefix="inix124-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
SDK = lambda p: {"canonical": p + "27.0", "version": "27.0"}
fails = []
def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: fails.append(msg)
def wr(name, data): p = os.path.join(T, name); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "wb").write(data); return p
def uu(n): return f"{n:02x}" * 16

def spec(p, uuid_base, swift=False):
    deep = p == "macosx"; rp = ["@executable_path/../Frameworks"] if deep else ["@executable_path/Frameworks"]
    fid = "@rpath/Core.framework/" + ("Versions/A/" if deep else "") + "Core"; mo = (14, 0) if deep else (17, 0)
    mk = lambda **k: make_macho(p, minos=mo, **k)
    # 10.INIX-941: the macOS app is thin arm64 (iNIX makes arm64 macOS apps only), as the iOS one
    exe = wr(f"{p}-exe", mk(deps=[fid, "/usr/lib/libSystem.B.dylib"] + (["@rpath/libswiftCore.dylib"] if swift else []), rpaths=rp, uuid=uu(uuid_base)))
    s = dict(kind="app", platform=p, name="Demo", bundle_id="uk.co.dynacom.inix.demo", min_os="%d.%d" % mo, sdk=SDK(p), executable=exe,
             frameworks=[dict(kind="framework", platform=p, name="Core", bundle_id="uk.co.dynacom.inix.core", min_os="%d.%d" % mo, sdk=SDK(p), executable=wr(f"{p}-core", mk(dylib_id=fid, ftype=6, uuid=uu(uuid_base + 8))))])
    if swift: s["embed"] = [wr("libswiftCore.dylib", make_macho(p, minos=mo, ftype=6, dylib_id="@rpath/libswiftCore.dylib"))]
    return s

def dwarfs(p, uuid_base):
    mk = lambda u, cpu=(0x100000c, 0): make_macho(p, ftype=10, uuid=uu(u), cpu=cpu)
    app = mk(uuid_base)
    return {"Demo.app": wr(f"{p}-dw-app", app), "Core.framework": wr(f"{p}-dw-core", mk(uuid_base + 8))}

def build(p, tag, uuid_base=0x10, swift=False):
    out = os.path.join(T, tag); shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
    return make_xcarchive(spec(p, uuid_base, swift), out, scheme="DemoScheme", dwarf=dwarfs(p, uuid_base))

def bad(r): return [k for k, v in r.items() if not v]
def mutant(label, arch, fn, want, checker=check_xcarchive, **kw):
    d = os.path.join(T, "mut-" + label); shutil.rmtree(d, ignore_errors=True); shutil.copytree(arch, d, symlinks=True)
    fn(d); b = bad(checker(d, **kw)); expect(any(want in x for x in b), f"mutant {label} rejected ({want})")
def edit_plist(path, fn):
    d = plistlib.load(open(path, "rb")); fn(d); plistlib.dump(d, open(path, "wb"), fmt=plistlib.FMT_XML)

try:
    # --- .xcarchive and IPA export ---
    for p in ("iphoneos", "macosx"):
        a = build(p, p); r = check_xcarchive(a)
        expect(not bad(r), f"{p} .xcarchive with framework dSYM passes ({len(r)} checks)" + (f": {bad(r)[:2]}" if bad(r) else ""))
    ios_spec = spec("iphoneos", 0x10)
    ios_spec["dwarf"] = {name: os.path.relpath(path, T) for name, path in dwarfs("iphoneos", 0x10).items()}
    arc = make_xcarchive(ios_spec, os.path.join(T, "ios-spec-dwarf"), base=T)
    expect(not bad(check_xcarchive(arc)), "archive includes DWARF files relative to the app spec")
    top = plistlib.load(open(build("macosx", "m2") + "/Info.plist", "rb"))
    expect(top["ApplicationProperties"]["Architectures"] == ["arm64"], "arm64 macOS app records the one Architecture (10.INIX-941: no universal macOS app)")
    ios = build("iphoneos", "ios-sw", swift=True)
    expect(sorted(os.listdir(ios + "/SwiftSupport/iphoneos")) == ["libswiftCore.dylib"] and not bad(check_xcarchive(ios)), "back-deploying archive carries SwiftSupport/iphoneos/libswiftCore.dylib")
    expect(not os.path.exists(build("iphoneos", "ios-plain") + "/SwiftSupport"), "no SwiftSupport when the app embeds no libswift")
    for m in ("development", "ad-hoc", "app-store-connect"):
        for tag, arch in (("plain", build("iphoneos", "ios-plain")), ("sw", ios)):
            ipa = export_ipa(arch, os.path.join(T, f"exp-{m}-{tag}"), m); r = check_ipa(ipa)
            names = zipfile.ZipFile(ipa).namelist()
            expect(not bad(r) and (any(n.startswith("SwiftSupport/iphoneos/libswiftCore") for n in names) == (tag == "sw" and m == "app-store-connect")), f"{m} export of {tag} archive passes; SwiftSupport only for App Store Connect and when back-deploying ({len(r)} checks)")
    # mutants on the archive
    base = ios
    ap = lambda d: d + "/Info.plist"
    mutant("missing-ApplicationProperties-key", base, lambda d: edit_plist(ap(d), lambda x: x["ApplicationProperties"].pop("SigningIdentity")), "required keys")
    mutant("archive-version-1", base, lambda d: edit_plist(ap(d), lambda x: x.update(ArchiveVersion=1)), "ArchiveVersion 2")
    mutant("no-scheme", base, lambda d: edit_plist(ap(d), lambda x: x.pop("SchemeName")), "SchemeName")
    mutant("wrong-application-path", base, lambda d: edit_plist(ap(d), lambda x: x["ApplicationProperties"].update(ApplicationPath="Applications/Other.app")), "ApplicationPath")
    mutant("wrong-bundle-id", base, lambda d: edit_plist(ap(d), lambda x: x["ApplicationProperties"].update(CFBundleIdentifier="x.y")), "agree with the app")
    mutant("wrong-architectures", base, lambda d: edit_plist(ap(d), lambda x: x["ApplicationProperties"].update(Architectures=["x86_64"])), "Architectures")
    mutant("no-app-dsym", base, lambda d: shutil.rmtree(d + "/dSYMs/Demo.app.dSYM"), "dSYMs holds")
    mutant("dsym-uuid-mismatch", base, lambda d: open(d + "/dSYMs/Demo.app.dSYM/Contents/Resources/DWARF/Demo", "wb").write(make_macho("iphoneos", ftype=10, uuid=uu(0x77))), "UUIDs equal")
    mutant("framework-dsym-uuid-mismatch", base, lambda d: open(d + "/dSYMs/Core.framework.dSYM/Contents/Resources/DWARF/Core", "wb").write(make_macho("iphoneos", ftype=10, uuid=uu(0x78))), "Core.framework.dSYM DWARF")
    mutant("dsym-not-dsym-filetype", base, lambda d: open(d + "/dSYMs/Demo.app.dSYM/Contents/Resources/DWARF/Demo", "wb").write(make_macho("iphoneos", uuid=uu(0x10))), "filetype 10")
    mutant("dsym-info-wrong-type", base, lambda d: edit_plist(d + "/dSYMs/Demo.app.dSYM/Contents/Info.plist", lambda x: x.update(CFBundlePackageType="APPL")), "package type dSYM")
    mutant("orphan-dsym", base, lambda d: shutil.copytree(d + "/dSYMs/Core.framework.dSYM", d + "/dSYMs/Gone.framework.dSYM"), "belongs to a bundle")
    mutant("bcsymbolmaps-present", base, lambda d: os.makedirs(d + "/BCSymbolMaps"), "no BCSymbolMaps")
    mutant("unknown-top-folder", base, lambda d: os.makedirs(d + "/Payload"), "top level holds only")
    mutant("swiftsupport-missing-lib", base, lambda d: os.remove(d + "/SwiftSupport/iphoneos/libswiftCore.dylib"), "every embedded libswift")
    mutant("swiftsupport-extra-lib", base, lambda d: open(d + "/SwiftSupport/iphoneos/libswiftFoo.dylib", "wb").write(b"x"), "every SwiftSupport dylib")
    mutant("swiftsupport-bad-shape", base, lambda d: open(d + "/SwiftSupport/stray.txt", "w").write("x"), "SwiftSupport holds")
    mutant("products-extra", base, lambda d: os.makedirs(d + "/Products/usr"), "Products holds only")
    mutant("app-broken", base, lambda d: os.remove(d + "/Products/Applications/Demo.app/Info.plist"), "Info.plist")
    # an archive of somebody else: the export writes only into its own folder, and reads only the archive
    for n, (what, change) in enumerate((("a Name with ..", lambda d: edit_plist(ap(d), lambda x: x.update(Name="../pwned"))), ("an app outside the archive", lambda d: edit_plist(ap(d), lambda x: x["ApplicationProperties"].update(ApplicationPath=ios + "/Products/Applications/Demo.app"))),
                                         ("a link for SwiftSupport", lambda d: (shutil.rmtree(d + "/SwiftSupport"), os.symlink(ios + "/SwiftSupport", d + "/SwiftSupport"))))):
        d = os.path.join(T, f"foreign{n}", "A.xcarchive"); shutil.copytree(ios, d, symlinks=True); change(d)
        try: r = "accepted: " + export_ipa(d, os.path.join(T, f"foreign{n}", "out"), "app-store-connect")
        except ValueError as e: r = str(e)
        expect("leads out of its own folder" in r and os.listdir(os.path.dirname(d)) == ["A.xcarchive"], f"export-ipa refuses {what} and writes nothing" + (f": {r}" if "leads" not in r else ""))
    # IPA mutants
    good = export_ipa(ios, os.path.join(T, "exp-good"), "app-store-connect")
    # an app that is too big for ditto's layout (the limit is made small here) still gives an .ipa, and the caller hears about it
    import ditto_zip; limit, said, ditto_zip.COUNT = ditto_zip.COUNT, [], 5
    try: big = make_ipa(os.path.join(ios, "Products/Applications/Demo.app"), os.path.join(T, "big.ipa"), log=said)
    finally: ditto_zip.COUNT = limit
    with zipfile.ZipFile(big) as zb, zipfile.ZipFile(good) as zg: same = all(zb.read(n) == zg.read(n) for n in zg.namelist() if n.startswith("Payload/")) and len(zb.namelist()) > 5
    expect(same and len(said) == 1 and said[0].startswith("gap: ") and "zip64" in said[0] and all(check_ipa(big).values()), "an app over the zip limits becomes a zip64 .ipa, and Packaging.log gets the gap")
    def zipmut(label, fn, want):
        z = zipfile.ZipFile(good); out = os.path.join(T, f"mut-{label}", "x.ipa"); os.makedirs(os.path.dirname(out), exist_ok=True)
        with zipfile.ZipFile(out, "w") as o:
            for i in z.infolist(): fn(o, i, z.read(i))
        b = bad(check_ipa(out)); expect(any(want in x for x in b), f"mutant {label} rejected ({want})")
    zipmut("ipa-swiftsupport-not-embedded", lambda o, i, d: (o.writestr(i, d), o.writestr("SwiftSupport/iphoneos/libswiftBar.dylib", b"x")) if i.filename == "Payload/" else o.writestr(i, d), "every SwiftSupport dylib")
    zipmut("ipa-swiftsupport-bad-shape", lambda o, i, d: None if i.filename == "SwiftSupport/iphoneos/" else o.writestr(i.filename.replace("SwiftSupport/iphoneos/", "SwiftSupport/") if i.filename.startswith("SwiftSupport/") else i, d), "has the shape")
    mutant("ipa-bad-export-method", os.path.join(T, "exp-good"), lambda d: plistlib.dump({"method": "nonsense"}, open(d + "/ExportOptions.plist", "wb")), "export method", checker=lambda d: check_ipa(d + "/Demo.ipa"))

    from apple_codesign import linked_image
    watch = wr("watch-exe", make_fat([linked_image((10, 0), platform=4, cpu=(0x200000C, 1)), linked_image((26, 0), platform=4)]))
    expect([s[0] for s in slices(watch)] == ["arm64_32", "arm64"], "slices() names both slices of a watch executable, the 32-bit one too (Architectures in an .xcarchive)")

    # --- BOM, xar, cpio ---
    ents = [(".", stat.S_IFDIR | 0o755, 0, None), ("./a", stat.S_IFDIR | 0o755, 0, None), ("./a/f", stat.S_IFREG | 0o644, 3, b"hi\n"), ("./a/l", stat.S_IFLNK | 0o755, 1, "f")]
    expect(ar.cksum(b"hi\n") == 1479881546, "POSIX cksum matches `echo hi | cksum`")
    big = ents + [(f"./a/g{i:03d}", stat.S_IFREG | 0o644, 1, b"x") for i in range(600)]
    for es in (ents, big):
        want = [(n, m, len(d.encode() if isinstance(d, str) else d or b"")) for n, m, _, d in es]
        got = ar.bom_read(apple_pkg.bom([apple_pkg.Entry(n, m, 5, None if d is None else d.encode() if isinstance(d, str) else d) for n, m, _, d in es], component=False))
        expect(sorted((r[0], r[2], r[6] if r[1] != 2 else 0) for r in got) == sorted(want), f"BOM of {len(es)} paths reads back" + (" (two leaf pages and a branch)" if len(es) > 510 else ""))
    expect(ar.cpio_list(ar.cpio_odc(ents))[2][3] == b"hi\n", "cpio odc round-trips a file")

    # --- .pkg ---
    app = assemble(spec("macosx", 0x30), os.path.join(T, "pkgapp"))
    for prod in (True, False):
        pkg = make_macos_pkg(app, os.path.join(T, f"demo-{int(prod)}.pkg"), product=prod); r = check_pkg(pkg)
        expect(not bad(r), f"{'product' if prod else 'component'} .pkg passes ({len(r)} checks)" + (f": {bad(r)[:2]}" if bad(r) else ""))
    good = ar.xar_read(open(os.path.join(T, "demo-1.pkg"), "rb").read())
    def pk(label, fn, want):
        f = dict(good); fn(f); p = wr(f"mut-{label}.pkg", ar.xar_write({k: v for k, v in f.items() if v is not None}))
        expect(any(want in x for x in bad(check_pkg(p))), f"mutant {label} rejected ({want})")
    c = next(k for k in good if k.endswith("/Payload"))[:-7]
    pk("no-distribution", lambda f: f.pop("Distribution"), "has Distribution")
    pk("missing-bom", lambda f: f.pop(c + "Bom"), "PackageInfo and Bom parse")
    pk("distribution-dangling-ref", lambda f: f.update(Distribution=f["Distribution"].replace(b"#" + c[:-1].encode(), b"#Nope.pkg")), "pkg-ref targets exist")
    pk("distribution-unknown-choice", lambda f: f.update(Distribution=f["Distribution"].replace(b'<line choice="default">', b'<line choice="zzz">')), "choices-outline")
    pk("wrong-file-count", lambda f: f.update({c + "PackageInfo": f[c + "PackageInfo"].replace(b'numberOfFiles="', b'numberOfFiles="9')}), "numberOfFiles")
    pk("links-not-counted", lambda f: f.update({c + "PackageInfo": re.sub(rb'numberOfFiles="(\d+)"', lambda m: b'numberOfFiles="%d"' % (int(m[1]) - 1), f[c + "PackageInfo"])}), "numberOfFiles")
    pk("wrong-size", lambda f: f.update({c + "PackageInfo": f[c + "PackageInfo"].replace(b'installKBytes="', b'installKBytes="9')}), "installKBytes")
    pk("payload-not-cpio", lambda f: f.update({c + "Payload": gzip.compress(b"nonsense")}), "gzip or pbzx cpio")
    pk("payload-extra-file", lambda f: f.update({c + "Payload": gzip.compress(ar.cpio_odc(ar.tree(os.path.dirname(app)) + [("./Extra", stat.S_IFREG | 0o644, 1, b"x")]))}), "same paths")
    pk("payload-content-differs", lambda f: f.update({c + "Payload": gzip.compress(ar.cpio_odc([(n, m, s, (d if not isinstance(d, bytes) or not d else bytes([d[0] ^ 1]) + d[1:])) for n, m, s, d in ar.tree(os.path.dirname(app))]))}), "cksum")
    pk("payload-absolute-path", lambda f: f.update({c + "Payload": gzip.compress(ar.cpio_odc([("/etc/x", stat.S_IFREG | 0o644, 0, b"")]))}), "same paths")
    # a "._" file has no size and no checksum in the Bom: only a real AppleDouble file, beside its file, may be there
    def dotted(name, data, listed):
        """The good package and one more file: DATA in the Payload, the Bom and PackageInfo made for LISTED."""
        es, book = ([*apple_pkg.scan(app, 5), apple_pkg.Entry(name, stat.S_IFREG | 0o644, 5, d)] for d in (data, listed)); n, kb = apple_pkg.sizes(apple_pkg.ordered(book))
        f = {**good, c + "Payload": apple_pkg.payload(es), c + "Bom": apple_pkg.bom(book), c + "PackageInfo": re.sub(rb'numberOfFiles="\d+" installKBytes="\d+"', b'numberOfFiles="%d" installKBytes="%d"' % (n, kb), good[c + "PackageInfo"])}
        return bad(check_pkg(wr("dotted.pkg", ar.xar_write({k: v for k, v in f.items() if v is not None}))))
    attrs = b"\0\5\x16\7\0\2\0\0Mac OS X        " + bytes(2); there = "./Demo.app/Contents/._Info.plist"
    expect(dotted(there, attrs, attrs) == [], "a package with an AppleDouble file beside its file passes")
    for label, name, data in (("hidden-file", there, b"#!/bin/sh\n"), ("hidden-empty-magic", there, b"\0\5\x16"), ("double-without-its-file", "./Demo.app/Contents/._Other", attrs)):
        r = dotted(name, data, attrs); expect(len(r) == 2 and any("agree on file mode and size" in x for x in r) and any("cksum" in x for x in r), f"mutant {label} rejected, for its size and its checksum" + (f": {r}" if len(r) != 2 else ""))
    raw = open(os.path.join(T, "demo-1.pkg"), "rb").read()
    flip = bytearray(raw); flip[-5] ^= 1
    for label, data, want in (("xar-member-corrupt", bytes(flip), "readable xar"), ("xar-truncated", raw[:len(raw) // 2], "readable xar"), ("xar-bad-magic", b"zar!" + raw[4:], "readable xar")):
        expect(any(want in x for x in bad(check_pkg(wr(f"mut-{label}.pkg", data)))), f"mutant {label} rejected ({want})")

    # --- .dmg ---
    def old_dmg_write(image, out, name="disk image", chunk_sectors=2048):
        """The writer before 10.INIX-732: one blkx over the whole disk, no DDM, no partition map of its own. The Mac refused its output (hdiutil imageinfo: Bad file descriptor, run 44810134796). Kept to make mutants whose image holds a map of its own."""
        image += b"\0" * (-len(image) % 512); total = len(image) // 512; data = b""; chunks = []
        for s in range(0, total, chunk_sectors):
            n = min(chunk_sectors, total - s); raw = image[s * 512:(s + n) * 512]
            if not raw.strip(b"\0"): chunks.append((0, s, n, len(data), 0)); continue
            z = zlib.compress(raw, 9)
            if len(z) >= len(raw): chunks.append((1, s, n, len(data), len(raw))); data += raw
            else: chunks.append((0x80000005, s, n, len(data), len(z))); data += z
        chunks.append((0xFFFFFFFF, total, 0, len(data), 0))
        crc = zlib.crc32(image) & 0xFFFFFFFF; dcrc = zlib.crc32(data) & 0xFFFFFFFF; ck = lambda c: struct.pack(">II", 2, 32) + struct.pack(">I", c) + b"\0" * 124
        mish = b"mish" + struct.pack(">IQQQII", 1, 0, total, 0, chunk_sectors * 512, 0) + b"\0" * 24 + ck(crc) + struct.pack(">I", len(chunks))
        for t, s_, n, off, ln in chunks: mish += struct.pack(">IIQQQQ", t, 0, s_, n, off, ln)
        pl = plistlib.dumps({"resource-fork": {"blkx": [{"Attributes": "0x0050", "CFName": f"{name} (Apple_HFS : 0)", "Data": mish, "ID": "0", "Name": f"{name} (Apple_HFS : 0)"}]}}, fmt=plistlib.FMT_XML)
        koly = b"koly" + struct.pack(">IIIQQQQQII", 4, 512, 1, 0, 0, len(data), 0, 0, 1, 1) + hashlib.md5(image).digest() + ck(dcrc)
        koly += struct.pack(">QQ", len(data), len(pl)) + b"\0" * 120 + ck(zlib.crc32(struct.pack(">I", crc)) & 0xFFFFFFFF) + struct.pack(">IQ", 1, total) + b"\0" * 12
        open(out, "wb").write(data + pl + koly); return out
    hfs = bytearray(1 << 20); hfs[1024:1028] = b"H+\x00\x04"; hfs[1024 + 40:1024 + 48] = struct.pack(">II", 4096, 256)
    for i in range(0, 1 << 18, 4096): hfs[(1 << 19) + i] = 7  # some non-zero data to compress, the rest stays zero-filled chunks
    dmg = ar.dmg_write(bytes(hfs), os.path.join(T, "ok.dmg"), "Demo"); r = check_dmg(dmg)
    expect(not bad(r), f"UDIF .dmg around an HFS+ image passes ({len(r)} checks)")
    d = open(dmg, "rb").read(); i = bytearray(d); i[10] ^= 0xff
    plain = bytearray(hfs); plain[1024:1028] = b"\0\0\0\0"; nbs = bytearray(hfs); nbs[1024 + 40:1024 + 44] = struct.pack(">I", 3000)
    for label, data, want in (("dmg-data-corrupt", bytes(i), "valid UDIF"), ("dmg-no-koly", d[:-512], "valid UDIF"), ("dmg-truncated", d[:len(d) // 2], "valid UDIF"),
                              ("dmg-bad-trailer-version", d[:-508] + b"\0\0\0\5" + d[-504:], "valid UDIF"),
                              ("dmg-no-hfsplus", ar.dmg_write(bytes(plain), os.path.join(T, "p.dmg")) and open(os.path.join(T, "p.dmg"), "rb").read(), "holds an HFS+"),
                              ("dmg-bad-blocksize", open(ar.dmg_write(bytes(nbs), os.path.join(T, "b.dmg")), "rb").read(), "power of two"),
                              ("dmg-single-blkx", open(old_dmg_write(bytes(hfs), os.path.join(T, "s.dmg")), "rb").read(), "one blkx per partition")):
        expect(any(want in x for x in bad(check_dmg(wr(f"mut-{label}.dmg", data)))), f"mutant {label} rejected ({want})")
    # --- .dmg writer (10.INIX-732) ---
    # GEN writes a libisofs-shaped hybrid image. Layout after libisofs system_area.c iso_write_apm and iso_write_apm_entry: block 0 is "ER", the block size (big-endian u16) and x86 code;
    # entry i sits at (i + 1) * apm block size; entry 0 is the map itself (start 1, count in apm units); the others count in 2048-byte units times 2048 / apm block size.
    GEN = """import struct
def apm_image(bs):
    fac = 2048 // bs; hs = 32 * 2048; hb = 256; img = bytearray(hs + hb * 2048)
    img[0:8] = b"ER" + struct.pack(">H", bs) + bytes.fromhex("eb02ffff")
    ents = [("Apple", "Apple_partition_map", 1, 3, 3), ("Gap0", "ISO9660_data", 0, 32 * fac, 0x13), ("HFSPLUS_Hybrid", "Apple_HFS", 32 * fac, hb * fac, 0x40000013)]
    for i, (nm, ty, st, ct, fl) in enumerate(ents): img[(i + 1) * bs:(i + 1) * bs + 92] = struct.pack(">4sIII32s32sIII", b"PM", 3, st, ct, nm.encode(), ty.encode(), 0, ct, fl)
    img[32768:32774] = b"\\x01CD001"; img[hs + 1024:hs + 1028] = b"H+\\x00\\x04"; img[hs + 1024 + 40:hs + 1024 + 48] = struct.pack(">II", 2048, hb)
    return bytes(img)
"""
    exec(GEN); sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gatekeeper")); import attach726
    fb = os.path.join(T, "fakebin"); os.makedirs(fb)
    open(os.path.join(fb, "xorriso"), "w").write("#!" + sys.executable + """
import sys
a = sys.argv[1:]; assert "-hfsplus" in a, a
bs = int(a[a.index("-apm-block-size") + 1]) if "-apm-block-size" in a else 0
open(a[a.index("-o") + 1], "wb").write(apm_image(bs or 512))
""".replace("import sys", GEN + "import sys", 1)); os.chmod(os.path.join(fb, "xorriso"), 0o755)
    def parts_ok(p):
        try: sch, ps = attach726.partitions(attach726.disk(p)[0]); return sch == "Apple_partition_scheme" and any(x[0] == "Apple_HFS" for x in ps)
        except attach726.Unsupported: return False
    real = shutil.which("xorriso"); mk = os.path.join(T, "Demo.app/Contents"); os.makedirs(mk); open(os.path.join(mk, "Info.plist"), "wb").write(plistlib.dumps({"CFBundleName": "Demo"}))
    from assemble import make_macos_dmg
    def via(path, out):
        old = os.environ["PATH"]; os.environ["PATH"] = path
        try: return make_macos_dmg(os.path.join(T, "Demo.app"), out)
        finally: os.environ["PATH"] = old
    sd = via(fb + os.pathsep + os.environ["PATH"], os.path.join(T, "stand.dmg")); r = check_dmg(sd)
    expect(parts_ok(sd), "make_macos_dmg image: attach726 reads an Apple_HFS entry in the partition map")
    expect(not bad(r) and any("512-byte blocks" in k for k in r), f"make_macos_dmg image: check_dmg passes, with the 512-byte APM check ({bad(r)[:2]})")
    expect(not bad(r) and all(any(w in k for k in r) for w in ("one blkx per partition", "plst entry")), f"make_macos_dmg image: check_dmg passes, with the libdmg layout and plst checks ({bad(r)[:2]})")
    md = old_dmg_write(apm_image(2048), os.path.join(T, "apm2048.dmg"), "Demo")  # the image keeps its own 2048-byte map, as the old writer left it
    expect(any("512-byte blocks" in x for x in bad(check_dmg(md))), "mutant APM with 2048-byte blocks rejected by check_dmg (512-byte blocks)")
    try: attach726.partitions(attach726.disk(md)[0]); why = ""
    except attach726.Unsupported as e: why = str(e)
    expect("-192" in why, "mutant APM with 2048-byte blocks rejected by attach726 (-192)")
    if real:
        rd = via(os.environ["PATH"], os.path.join(T, "real.dmg")); r = check_dmg(rd)
        expect(parts_ok(rd) and not bad(r), f"real xorriso image: attach726 partitions and check_dmg pass ({bad(r)[:2]})")
        mnt = os.path.join(T, "mnt"); a726 = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gatekeeper/attach726.py")
        p = subprocess.run([sys.executable, "-I", a726, "attach", rd, mnt], capture_output=True, text=True, timeout=120)
        expect(p.returncode == 0 and os.path.isdir(os.path.join(mnt, "Demo.app")) and os.readlink(os.path.join(mnt, "Applications")) == "/Applications", f"real xorriso image: attach726 attach shows Demo.app and the Applications link ({p.stderr[-200:]})")
        subprocess.run([sys.executable, "-I", a726, "detach", mnt], capture_output=True, timeout=120)
    else: print("skip real xorriso: not on PATH")

    # --- synthetic single-blkx mutant and udif.hfs_udif round-trip parity (10.INIX-732) ---
    REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    def fork(path):
        d = open(path, "rb").read(); k = d[-512:]; xo, xl = struct.unpack(">QQ", k[216:232])
        return d, k, d[:xo], plistlib.loads(d[xo:xo + xl])["resource-fork"]
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import udif
    LIBDMG_ID = bytes.fromhex("7348336669983c64c6237b3267458b6b")  # libdmg: rand() without a seed
    # libdmg's digest for the volume, and the SHA-256 of what its `dmg build` (pinned commit 7ac55ec6, built by dist.py hfs-tools) writes for it. applink756.dmg is that file.
    LIBDMG = {"applink756.dmg": ("ba9616e35323eb7c2dbe021c5c4450c62eaaa04f", "88096d1bccddb7131787d055bf00548a7f5776d317a493c384556c8e83c50179"),
              "layout796.dmg": ("7fdfd53f75255a44935195af8730be3f7b4398e0", "c8835cf7fed44a8c239b051b7050c76f1002c4408e9f0a32a068d81f768efa6a")}
    for rel in ("scripts/distribute/fixtures/applink756.dmg", "scripts/distribute/fixtures/layout796.dmg"):
        src = os.path.join(REPO, rel); n = os.path.basename(rel); img, _ = ar.dmg_read(src)
        es = [img[512 * (i + 1):512 * (i + 2)] for i in range(struct.unpack(">I", img[516:520])[0])]
        e = next(e for e in es if e[48:80].split(b"\0")[0] in (b"Apple_HFS", b"Apple_HFSX")); st, ct = struct.unpack(">II", e[8:16]); vol = img[st * 512:(st + ct) * 512]
        mine = udif.hfs_udif(vol, os.path.join(T, "par-" + n)); img2, _ = ar.dmg_read(mine)
        expect(not bad(check_dmg(mine)), f"synthetic {n}: passes every check_dmg check ({bad(check_dmg(mine))})")
        sb = bad(check_dmg(old_dmg_write(img, os.path.join(T, "single-" + n))))
        expect(len(sb) == 2 and any("one blkx per partition" in x for x in sb) and any("plst entry" in x for x in sb), f"synthetic single-blkx {n}: fails the per-partition and plst checks only ({sb})")
        (d1, k1, f1, r1), (d2, k2, f2, r2) = fork(src), fork(mine)
        expect(img == img2, f"parity {n}: the decoded disk equals fixture's")
        expect(f1 == f2, f"parity {n}: the compressed data fork is byte-identical ({len(f1)} bytes)")
        expect(list(r1) == list(r2) and all(len(r1[k]) == len(r2[k]) for k in r1), f"parity {n}: the same resource keys and counts ({list(r1)})")
        same = lambda k: all({x: y for x, y in a.items() if x != "Data"} == {x: y for x, y in b_.items() if x != "Data"} for a, b_ in zip(r1[k], r2[k]))
        expect(same("blkx") and all(a["Data"] == b_["Data"] for a, b_ in zip(r1["blkx"], r2["blkx"])), f"parity {n}: every blkx has matching name, ID, Attributes, mish header, chunk types, sector runs and offsets")
        expect(all(same(k) and all(a["Data"] == b_["Data"] for a, b_ in zip(r1[k], r2[k])) for k in ("cSum", "plst", "size")), f"parity {n}: cSum, plst and size match")
        digest, want = LIBDMG[n]; same_id = open(udif.hfs_udif(vol, os.path.join(T, "lib-" + n), LIBDMG_ID, bytes.fromhex(digest)), "rb").read()
        expect(hashlib.sha256(same_id).hexdigest() == want and (n != "applink756.dmg" or same_id == d1), f"parity {n}: with libdmg's segment ID and digest every byte equals libdmg's file ({len(same_id)} bytes)")
        a1, a2 = ([plistlib.loads(x["Data"]) for x in r["nsiz"]] for r in (plistlib.loads(same_id[len(f2):-512])["resource-fork"], r2))
        expect([x.get("SHA-1-digest") for x in a2 if "SHA-1-digest" in x] == [hashlib.sha1(vol).digest()] and [{k: v for k, v in x.items() if k != "SHA-1-digest"} for x in a1] == [{k: v for k, v in x.items() if k != "SHA-1-digest"} for x in a2],
               f"parity {n}: our own nsiz differs from libdmg's in the digest only, which is the true SHA-1 of the volume")
        diff = [i for i in range(512) if same_id[i - 512] != k2[i]]
        expect(k2[64:80] == hashlib.md5(vol).digest() and all(64 <= i < 80 for i in diff), f"parity {n}: our own trailer differs from libdmg's in the segment ID only ({diff[:5]})")
    # --- Xcode's bundles and export: byte layouts, the Mac's refusals and signed exports (mo-hoxru0), at the same time ---
    env = {k: v for k, v in os.environ.items() if k != "INIX_RCODESIGN"}; here = os.path.dirname(os.path.abspath(__file__))
    jobs = [(c, subprocess.Popen([sys.executable, "-I", os.path.join(here, c[0]), *c[1:]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env))
            for c in (("xcode_plist.py", "--self-test"), ("xcode_fixture.py", "check", *(os.path.join(REPO, f"examples/debug-dylib-oracle/bundles-xcode{v}.tar.xz") for v in (26, 27))), ("ditto_zip.py", "--self-test"), ("apple_pkg.py", "--self-test"), ("apple_codesign.py", "--self-test"), ("export681.py", "refusals"), ("export702.py", "refusals"), *(("export681.py", "selftest", part) for part in ("signed", "nested", "foreign")), ("test_mac_oracle.py",))]
    for c, p in jobs:
        out = p.communicate()[0]; n = sum(l.startswith("ok ") for l in out.split("\n")); expect(p.returncode == 0 and n > 0, f"{' '.join(map(os.path.basename, c))}: {n} checks" + ("" if p.returncode == 0 else "\n" + out[-3000:]))
finally: shutil.rmtree(T, ignore_errors=True)
print(f"{len(fails)} failures" if fails else "0 failures")
sys.exit(1 if fails else 0)
