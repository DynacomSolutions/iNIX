#!/usr/bin/env python3
"""10.INIX-182: remove the embedded code signature from 64-bit little-endian Mach-O files, in place, so a built lab bundle can be fed to the signing suite as an unsigned input.

  python3 -I scripts/signing/unsign.py --lipo LLVM_LIPO FILE...      thin files are rewritten; fat files are split, stripped and joined with llvm-lipo

Swift Build signs the macOS lab (3.INIX-224); scripts/signing/suite.py wants unsigned or linker-signed inputs and rejects a bundle whose entitlements are already sealed.
shortcut: the signature must be the last thing in the file (as every signer writes it), 32-bit and big-endian Mach-O are refused; upgrade if a lab ever needs them.
"""
import struct, subprocess, sys, tempfile

LC_SEGMENT_64, LC_CODE_SIGNATURE = 0x19, 0x1D


def unsign_thin(b):
    """The bytes of a thin Mach-O without LC_CODE_SIGNATURE and without the signature data; the input when it carries none."""
    magic, _, _, _, ncmds, sizeofcmds, _, _ = struct.unpack_from("<8I", b, 0)
    if magic != 0xFEEDFACF: raise ValueError("not a 64-bit little-endian Mach-O")
    off, keep, sig = 32, [], None
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<2I", b, off)
        if cmd == LC_CODE_SIGNATURE: sig = struct.unpack_from("<2I", b, off + 8)
        else: keep.append(bytearray(b[off:off + size]))
        off += size
    if sig is None: return bytes(b)
    dataoff, datasize = sig
    if dataoff + datasize != len(b): raise ValueError("the signature is not at the end of the file")
    for c in keep:
        if struct.unpack_from("<I", c, 0)[0] == LC_SEGMENT_64 and bytes(c[8:24]).rstrip(b"\0") == b"__LINKEDIT":
            fileoff, = struct.unpack_from("<Q", c, 40); filesize = dataoff - fileoff
            struct.pack_into("<Q", c, 32, (filesize + 0x3FFF) & ~0x3FFF); struct.pack_into("<Q", c, 48, filesize)  # vmsize (page aligned), filesize
    out, cmds = bytearray(b[:dataoff]), b"".join(keep)
    out[32:32 + sizeofcmds] = cmds + b"\0" * (sizeofcmds - len(cmds))
    struct.pack_into("<2I", out, 16, ncmds - 1, len(cmds))
    return bytes(out)


def unsign_file(path, lipo=None):
    data = open(path, "rb").read()
    if data[:4] == b"\xcf\xfa\xed\xfe": open(path, "wb").write(unsign_thin(data))
    elif data[:4] == b"\xca\xfe\xba\xbe":  # fat, 32-bit offsets
        if not lipo: raise ValueError("a fat file needs --lipo")
        n, = struct.unpack_from(">I", data, 4)
        with tempfile.TemporaryDirectory() as t:
            parts = []
            for i in range(n):
                _, _, off, size, _ = struct.unpack_from(">5I", data, 8 + 20 * i)
                parts.append(f"{t}/s{i}"); open(parts[-1], "wb").write(unsign_thin(data[off:off + size]))
            subprocess.run([lipo, "-create", *parts, "-o", path], check=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    lipo = a[a.index("--lipo") + 1] if "--lipo" in a else None
    for p in ([x for i, x in enumerate(a) if x != "--lipo" and (i == 0 or a[i - 1] != "--lipo")]):
        unsign_file(p, lipo)
