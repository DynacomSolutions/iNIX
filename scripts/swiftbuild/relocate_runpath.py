#!/usr/bin/env python3 -I
"""INIX-653: relocatable copies of the pinned swbuild, SWBBuildServiceBundle and swift-build. Stdlib only.

The pinned binaries in toolchains/swift-build-patched carry the RUNPATH of the host that built them
(<data>/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/lib/swift/linux:$ORIGIN), so on any machine without that
path (a CI pod) the loader cannot find libswiftCore.so and the tool exits 127. This writes NEW copies, never touching the originals:

  python3 -I relocate_runpath.py make --src TOOLCHAIN_DIR --swift-lib SWIFT_LIB_LINUX --out OUT
      (on this host: --src .../toolchains/swift-build-patched --out .../toolchains/swift-build-relocatable)
      OUT (must not exist) gets copies of the three binaries with RUNPATH "$ORIGIN/lib:$ORIGIN", lib/ with the Swift 6.4.1 runtime
      libraries they load (the transitive closure inside SWIFT_LIB_LINUX, without libncurses* and libtinfo*: those come from the
      system, as before), and copies of the SwiftBuild_* and SwiftPM_* resource folders (3.8 MB). Swift Build looks for those beside the
      running executable and for SWBBuildServiceBundle through their resolved path, so symlinks to the originals would start the old,
      host-bound service. Prints "sha256  ./name" per new binary and library.
      OUT must not lie inside TOOLCHAIN_DIR: Swift Build 6.4.1 looks for SWBBuildServiceBundle first in the parent of the executable's
      folder (SWBBuildServiceConnection.swift, Bundle(for:).bundleURL.deletingLastPathComponent()), so a nested copy would start the original.
  python3 -I relocate_runpath.py check DIR       fails when any ELF file directly in DIR or DIR/lib has an absolute RPATH or RUNPATH entry
  python3 -I relocate_runpath.py runpath FILE    prints the RUNPATH (or RPATH) of FILE
  python3 -I relocate_runpath.py --self-test

The rewrite is the one patchelf --set-rpath does for a shorter string: the new value overwrites the old one in .dynstr and the rest is
zero-filled, so no section moves and every other byte stays the same. A value longer than the old one, or an old string whose bytes another
dynamic string shares (linker tail merging), is refused.
"""
import hashlib, os, shutil, struct, sys, tempfile

BINARIES = ("swbuild", "SWBBuildServiceBundle", "swift-build")
NEW_RUNPATH = "$ORIGIN/lib:$ORIGIN"
SYSTEM = ("libncurses", "libtinfo")  # libncursesw.so.6 is the system's; a copy beside the runtime breaks the system one (_nc_safe_fopen)
DT_NULL, DT_NEEDED, DT_STRTAB, DT_STRSZ, DT_SONAME, DT_RPATH, DT_RUNPATH = 0, 1, 5, 10, 14, 15, 29


class Error(Exception):
    pass


def _elf(data):
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        raise Error("not a little-endian ELF64 file")
    phoff, = struct.unpack_from("<Q", data, 0x20)
    shoff, = struct.unpack_from("<Q", data, 0x28)
    phentsize, phnum, shentsize, shnum = struct.unpack_from("<HHHH", data, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", data, phoff + i * phentsize) for i in range(phnum)]
    sh = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize) for i in range(shnum)] if shoff else []
    return ph, sh


def _dynamic(data):
    """(dynamic entries [(offset, tag, val)], strtab file offset, strtab size, section headers)."""
    ph, sh = _elf(data)
    dyn = [p for p in ph if p[0] == 2]
    if not dyn:
        raise Error("no PT_DYNAMIC")
    off, size = dyn[0][2], dyn[0][5]
    ents = []
    for o in range(off, off + size, 16):
        tag, val = struct.unpack_from("<qQ", data, o)
        if tag == DT_NULL:
            break
        ents.append((o, tag, val))

    def v2o(vaddr):
        for p in ph:
            if p[0] == 1 and p[3] <= vaddr < p[3] + p[6]:
                return p[2] + vaddr - p[3]
        raise Error(f"address {vaddr:#x} is in no PT_LOAD segment")
    tags = {t: v for _, t, v in ents}
    if DT_STRTAB not in tags:
        raise Error("no DT_STRTAB")
    return ents, v2o(tags[DT_STRTAB]), tags.get(DT_STRSZ, 0), sh


def _cstr(data, o):
    return data[o:data.index(b"\0", o)].decode()


def runpath(data):
    ents, strtab, _, _ = _dynamic(data)
    for _, t, v in ents:
        if t in (DT_RUNPATH, DT_RPATH):
            return _cstr(data, strtab + v)
    return None


def needed(data):
    ents, strtab, _, _ = _dynamic(data)
    return [_cstr(data, strtab + v) for _, t, v in ents if t == DT_NEEDED]


def set_runpath(data, new):
    """Return a copy of data with its RUNPATH (or RPATH) replaced by the shorter or equal string new."""
    ents, strtab, strsz, sh = _dynamic(data)
    hit = [(t, v) for _, t, v in ents if t in (DT_RUNPATH, DT_RPATH)]
    if len(hit) != 1:
        raise Error(f"expected one RUNPATH or RPATH entry, found {len(hit)}")
    start = hit[0][1]
    old = _cstr(data, strtab + start)
    end = start + len(old.encode())  # index of the terminating NUL
    enc = new.encode()
    if len(enc) > len(old.encode()):
        raise Error(f"new RUNPATH ({len(enc)} bytes) is longer than the old one ({len(old.encode())}); only shrinking is done in place")
    users = [v for _, t, v in ents if t in (DT_NEEDED, DT_SONAME, DT_RPATH, DT_RUNPATH) and v != start]
    for s in sh:  # symbol names in .dynsym point into the same .dynstr
        if s[1] == 11 and s[9]:  # SHT_DYNSYM
            users += [struct.unpack_from("<I", data, s[4] + i)[0] for i in range(0, s[5], s[9])]
    shared = [u for u in users if start <= u <= end]
    if shared:
        raise Error(f"{len(shared)} other dynamic string(s) share the bytes of the old RUNPATH")
    if strsz and end >= strsz:
        raise Error("RUNPATH lies outside .dynstr")
    out = bytearray(data)
    o = strtab + start
    out[o:o + len(old.encode())] = enc + b"\0" * (len(old.encode()) - len(enc))
    assert runpath(bytes(out)) == new
    return bytes(out)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def closure(names, libdir):
    """The runtime libraries among names (and what they load in turn) that live in libdir, without the system ones."""
    seen, todo = set(), list(names)
    while todo:
        n = todo.pop()
        if n in seen or n.startswith(SYSTEM) or not os.path.isfile(os.path.join(libdir, n)):
            continue
        seen.add(n)
        todo += needed(open(os.path.join(libdir, n), "rb").read())
    return sorted(seen)


def make(src, swift_lib, out):
    if os.path.lexists(out):
        raise Error(f"{out} exists; this never overwrites, pick a new folder")
    if os.path.lexists(os.path.join(os.path.dirname(os.path.abspath(out)), "SWBBuildServiceBundle")):
        raise Error(f"the parent of {out} holds an SWBBuildServiceBundle, which Swift Build would start instead of the copy; put OUT elsewhere")
    tmp = out + ".partial"
    if os.path.lexists(tmp):
        raise Error(f"{tmp} exists from an interrupted run; remove it first")
    os.makedirs(os.path.join(tmp, "lib"))
    want = set()
    for b in BINARIES:
        data = open(os.path.join(src, b), "rb").read()
        open(os.path.join(tmp, b), "wb").write(set_runpath(data, NEW_RUNPATH))
        os.chmod(os.path.join(tmp, b), 0o555)
        want.update(needed(data))
    libs = closure(want, swift_lib)
    for n in libs:
        shutil.copyfile(os.path.join(swift_lib, n), os.path.join(tmp, "lib", n))
        os.chmod(os.path.join(tmp, "lib", n), 0o444)
    for n in sorted(os.listdir(src)):  # copies, not symlinks: swbuild finds SWBBuildServiceBundle through the resolved path of these
        if n.startswith(("SwiftBuild_", "SwiftPM_")):
            (shutil.copytree if os.path.isdir(os.path.join(src, n)) else shutil.copyfile)(os.path.join(src, n), os.path.join(tmp, n), symlinks=True)
    check(tmp)
    os.rename(tmp, out)
    lines = [f"{sha(os.path.join(out, b))}  ./{b}" for b in BINARIES] + [f"{sha(os.path.join(out, 'lib', n))}  ./lib/{n}" for n in libs]
    return lines


def check(d):
    bad = []
    for sub in (d, os.path.join(d, "lib")):
        for n in sorted(os.listdir(sub)) if os.path.isdir(sub) else []:
            p = os.path.join(sub, n)
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            data = open(p, "rb").read(64)
            if data[:4] != b"\x7fELF":
                continue
            rp = runpath(open(p, "rb").read()) or ""
            if any(e and not e.startswith("$ORIGIN") for e in rp.split(":")):
                bad.append(f"{os.path.relpath(p, d)}: {rp}")
    if bad:
        raise Error("absolute RUNPATH entries:\n  " + "\n  ".join(bad))


def _toy(rp, need="libfoo.so"):
    """A minimal ELF64 with one PT_LOAD over the whole file and a PT_DYNAMIC holding DT_NEEDED, DT_STRTAB, DT_STRSZ and DT_RUNPATH.
    Returns (bytes, file offset of the RUNPATH string)."""
    strtab = b"\0" + need.encode() + b"\0" + rp.encode() + b"\0"
    rp_off = 2 + len(need.encode())
    dynoff, stroff = 64 + 2 * 56, 64 + 2 * 56 + 6 * 16
    dyn = b"".join(struct.pack("<qQ", t, v) for t, v in ((DT_NEEDED, 1), (DT_STRTAB, stroff), (DT_STRSZ, len(strtab)), (DT_RUNPATH, rp_off), (DT_NULL, 0), (DT_NULL, 0)))
    size = stroff + len(strtab)
    eh = b"\x7fELF\x02\x01\x01" + b"\0" * 9 + struct.pack("<HHIQQQIHHHHHH", 3, 62, 1, 0, 64, 0, 0, 64, 56, 2, 64, 0, 0)
    ph = struct.pack("<IIQQQQQQ", 1, 4, 0, 0, 0, size, size, 0x1000) + struct.pack("<IIQQQQQQ", 2, 4, dynoff, dynoff, dynoff, 6 * 16, 6 * 16, 8)
    return eh + ph + dyn + strtab, stroff + rp_off


def self_test():
    host = "/home/x/.data/iNIX/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/lib/swift/linux:$ORIGIN"
    t, at = _toy(host)
    assert runpath(t) == host and needed(t) == ["libfoo.so"]
    n = set_runpath(t, NEW_RUNPATH)
    assert runpath(n) == NEW_RUNPATH and needed(n) == ["libfoo.so"] and len(n) == len(t)
    diff = [i for i in range(len(t)) if t[i] != n[i]]
    assert diff and at <= min(diff) and max(diff) < at + len(host)  # only the old string's bytes change
    for bad, why in ((lambda: set_runpath(_toy("$ORIGIN")[0], NEW_RUNPATH), "longer"), (lambda: set_runpath(b"not elf" + b"\0" * 64, "x"), "ELF64")):
        try:
            bad(); raise AssertionError("not refused: " + why)
        except Error as e:
            assert why in str(e), e
    with tempfile.TemporaryDirectory() as d:  # make: three toy binaries, a toy runtime with a transitive dependency and a system library left out
        src, lib = os.path.join(d, "tc"), os.path.join(d, "swift")
        os.makedirs(os.path.join(src, "SwiftBuild_SWBCore.resources")); os.makedirs(lib)
        for b in BINARIES:
            open(os.path.join(src, b), "wb").write(t)
        open(os.path.join(lib, "libfoo.so"), "wb").write(_toy("$ORIGIN", "libbar.so")[0])
        open(os.path.join(lib, "libbar.so"), "wb").write(_toy("$ORIGIN", "libtinfo.so.6")[0])
        open(os.path.join(lib, "libtinfo.so.6"), "wb").write(_toy("$ORIGIN", "libc.so.6")[0])
        try:
            make(src, lib, os.path.join(src, "nested")); raise AssertionError("nested copy accepted")
        except Error as e:
            assert "would start instead" in str(e), e
        out = os.path.join(d, "out")
        lines = make(src, lib, out)
        assert [l.split()[1] for l in lines] == ["./swbuild", "./SWBBuildServiceBundle", "./swift-build", "./lib/libbar.so", "./lib/libfoo.so"], lines
        assert os.path.isdir(os.path.join(out, "SwiftBuild_SWBCore.resources")) and not os.path.islink(os.path.join(out, "SwiftBuild_SWBCore.resources"))
        assert open(os.path.join(src, "swbuild"), "rb").read() == t  # the original is untouched
        try:
            make(src, lib, out); raise AssertionError("overwrote")
        except Error as e:
            assert "never overwrites" in str(e)
        os.makedirs(os.path.join(d, "abs"))
        open(os.path.join(d, "abs", "x"), "wb").write(t)
        try:
            check(os.path.join(d, "abs")); raise AssertionError("absolute path passed")
        except Error as e:
            assert "absolute RUNPATH" in str(e)
    print("self-test ok")


def main(argv):
    if argv[:1] == ["--self-test"]:
        return self_test()
    if argv[:1] == ["runpath"] and len(argv) == 2:
        print(runpath(open(argv[1], "rb").read())); return
    if argv[:1] == ["check"] and len(argv) == 2:
        check(argv[1]); print(f"{argv[1]}: every RUNPATH is $ORIGIN-relative"); return
    if argv[:1] == ["make"]:
        a = dict(zip(argv[1::2], argv[2::2]))
        if set(a) != {"--src", "--swift-lib", "--out"}:
            raise Error("make needs --src, --swift-lib and --out")
        print("\n".join(make(a["--src"], a["--swift-lib"], a["--out"]))); return
    print(__doc__.strip()); sys.exit(2)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Error as e:
        print(f"relocate_runpath: {e}", file=sys.stderr); sys.exit(1)
