#!/usr/bin/env python3
"""Reassemble a tart disk.v2 OCI image into a sparse raw disk.img.

Each disk.v2 layer is an Apple Compression "bv41" LZ4 stream (blocks may
reference the previous 64 KiB), holding up to 512 MiB; layers concatenate in
manifest order. Zero 4 MiB runs are skipped (sparse). Needs liblz4 via ctypes.

  tart_reassemble.py MANIFEST.json LAYERS_DIR OUT.img [START_LAYER_INDEX]   (LAYERS_DIR/<hex digest>)
  tart_reassemble.py --selftest
"""
import ctypes, ctypes.util, hashlib, json, os, struct, sys

HOLE = 4 << 20
_lz4 = ctypes.CDLL(ctypes.util.find_library("lz4") or "liblz4.so.1")
_lz4.LZ4_decompress_safe_usingDict.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]


def decode_bv41(buf):
    """Decode a whole Apple bv41 stream (bytes in, bytes out)."""
    out, pos = bytearray(), 0
    while True:
        magic = buf[pos:pos + 4]
        pos += 4
        if magic == b"bv4$":
            return bytes(out)
        if magic == b"bv41":
            ulen, clen = struct.unpack_from("<II", buf, pos)
            pos += 8
            data = buf[pos:pos + clen]
            pos += clen
            win = bytes(out[-65536:])
            dst = ctypes.create_string_buffer(ulen)
            n = _lz4.LZ4_decompress_safe_usingDict(data, dst, clen, ulen, win, len(win))
            if n != ulen:
                raise ValueError("lz4 block decode failed")
            out += dst.raw
        elif magic == b"bv4-":
            ulen = struct.unpack_from("<I", buf, pos)[0]
            pos += 4
            out += buf[pos:pos + ulen]
            pos += ulen
        else:
            raise ValueError("bad bv41 magic %r" % magic)


def write_sparse(f, off, data):
    for i in range(0, len(data), HOLE):
        c = data[i:i + HOLE]
        if c.count(0) != len(c):
            f.seek(off + i)
            f.write(c)


def reassemble(manifest, layers_dir, out, start=0):
    ls = [l for l in manifest["layers"] if l["mediaType"].endswith("disk.v2")]
    total = sum(int(l["annotations"]["org.cirruslabs.tart.uncompressed-size"]) for l in ls)
    with open(out, "r+b" if start else "wb") as f:
        f.truncate(total)
        off = 0
        for i, l in enumerate(ls):
            if i < start:  # resume: layers before START are already on disk
                off += int(l["annotations"]["org.cirruslabs.tart.uncompressed-size"])
                continue
            raw = open(os.path.join(layers_dir, l["digest"].split(":")[1]), "rb").read()
            if "sha256:" + hashlib.sha256(raw).hexdigest() != l["digest"]:
                raise ValueError("layer %d digest mismatch" % i)
            data = decode_bv41(raw)
            a = l["annotations"]
            if len(data) != int(a["org.cirruslabs.tart.uncompressed-size"]) or \
               "sha256:" + hashlib.sha256(data).hexdigest() != a["org.cirruslabs.tart.uncompressed-content-digest"]:
                raise ValueError("layer %d uncompressed check failed" % i)
            write_sparse(f, off, data)
            off += len(data)
            print("layer %d/%d ok" % (i + 1, len(ls)), flush=True)


def selftest():
    import tempfile
    # one stored (bv4-) block plus a real LZ4 block, via the lz4 CLI-free path
    lit = b"hello tart" * 3
    stream = b"bv4-" + struct.pack("<I", len(lit)) + lit + b"bv4$"
    assert decode_bv41(stream) == lit
    # LZ4 block: token 0x5f = 5 literals + match, here: 5 literals "abcde", no match (last sequence)
    blk = bytes([0x50]) + b"abcde"
    s2 = b"bv41" + struct.pack("<II", 5, len(blk)) + blk + b"bv4$"
    assert decode_bv41(s2) == b"abcde"
    with tempfile.NamedTemporaryFile() as t:
        with open(t.name, "wb") as f:
            f.truncate(3 * HOLE)
            write_sparse(f, 0, b"\0" * HOLE + b"x" + b"\0" * (HOLE - 1))
        assert os.path.getsize(t.name) == 3 * HOLE and os.stat(t.name).st_blocks * 512 < 2 * HOLE
    print("selftest ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest()
    else:
        reassemble(json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 0)
