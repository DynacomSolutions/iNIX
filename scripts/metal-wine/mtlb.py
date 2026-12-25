"""Read an MTLB metal library with any number of functions (scripts/appletools/metal.py handles one). Standard library only."""
import hashlib, struct

TYPES = {0: "vertex", 1: "fragment", 2: "kernel", 7: "mesh"}  # observed in Apple output; other values stay numeric


def parse(b, modules=None):
    """modules: an optional dict that receives each function's bitcode module by name (4.INIX-169)."""
    if b[:4] != b"MTLB": raise ValueError("not an MTLB container")
    word, lmaj, lmin, ftype, osb, osver = struct.unpack_from("<HHHBBI", b, 4)
    total, fo, fsz, po, psz, vo, vsz, bo, bsz = struct.unpack_from("<9Q", b, 0x10)
    if total != len(b): raise ValueError("size field does not match file size")
    sec = b[bo:bo + bsz]
    n, = struct.unpack_from("<I", b, fo)
    i, funcs = fo + 4, []
    for _ in range(n):
        esz, = struct.unpack_from("<I", b, i); j, end, f = i + 4, i + esz, {}
        while b[j:j + 4] != b"ENDT":
            ln, = struct.unpack_from("<H", b, j + 4); f[b[j:j + 4].decode()] = b[j + 6:j + 6 + ln]; j += 6 + ln
        i = end
        off, size = struct.unpack("<3Q", f["OFFT"])[2], struct.unpack("<Q", f["MDSZ"])[0]  # each function hashes its own module inside the bitcode section
        if modules is not None: modules[f["NAME"].rstrip(b"\0").decode()] = sec[off:off + size]
        funcs.append({"name": f["NAME"].rstrip(b"\0").decode(), "type": TYPES.get(f["TYPE"][0], f["TYPE"][0]), "air": list(struct.unpack("<2H", f["VERS"][:4])),
                      "lang": list(struct.unpack("<2H", f["VERS"][4:8])), "hash_ok": f["HASH"] == hashlib.sha256(sec[off:off + size]).digest()})
    return {"platform_word": word, "lib": [lmaj, lmin], "os": osb, "os_version": osver, "functions": funcs, "bitcode_magic": sec[:4].hex()}
