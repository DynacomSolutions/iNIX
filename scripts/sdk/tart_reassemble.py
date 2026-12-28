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
_lz4.LZ4_decompress_safe_usingDict.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
_lz4.LZ4_decompress_safe_usingDict.restype = ctypes.c_int


def decode_bv41(buf, expected_size=None):
    """Decode a whole Apple bv41 stream (bytes in, bytes out).

    When expected_size is provided, decodes directly into a single preallocated
    bytearray with zero per-block dictionary or output buffer allocations.
    """
    pos = 0
    if expected_size is not None and expected_size >= 0:
        out = bytearray(expected_size)
        out_arr = (ctypes.c_char * expected_size).from_buffer(out)
        out_pos = 0
        try:
            while True:
                magic = buf[pos:pos + 4]
                pos += 4
                if magic == b"bv4$":
                    del out_arr
                    return bytes(out) if out_pos == expected_size else bytes(out[:out_pos])
                if magic == b"bv41":
                    ulen, clen = struct.unpack_from("<II", buf, pos)
                    pos += 8
                    if out_pos + ulen > expected_size:
                        raise ValueError("bv41 output exceeds expected size")
                    data = buf[pos:pos + clen]
                    pos += clen
                    dlen = min(out_pos, 65536)
                    win = ctypes.byref(out_arr, out_pos - dlen) if dlen else None
                    n = _lz4.LZ4_decompress_safe_usingDict(data, ctypes.byref(out_arr, out_pos), clen, ulen, win, dlen)
                    if n != ulen:
                        raise ValueError("lz4 block decode failed")
                    out_pos += ulen
                elif magic == b"bv4-":
                    ulen = struct.unpack_from("<I", buf, pos)[0]
                    pos += 4
                    if out_pos + ulen > expected_size:
                        raise ValueError("bv41 output exceeds expected size")
                    out[out_pos:out_pos + ulen] = buf[pos:pos + ulen]
                    pos += ulen
                    out_pos += ulen
                else:
                    raise ValueError("bad bv41 magic %r" % magic)
        except Exception:
            try:
                del out_arr
            except UnboundLocalError:
                pass
            raise

    out = bytearray()
    dst_cap = 0
    dst_buf = None
    win_buf = bytearray(65536)
    win_arr = (ctypes.c_char * 65536).from_buffer(win_buf)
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
            if ulen > dst_cap:
                dst_cap = ulen
                dst_buf = ctypes.create_string_buffer(dst_cap)
            dlen = min(len(out), 65536)
            if dlen:
                win_buf[:dlen] = out[-dlen:]
                win = win_arr
            else:
                win = None
            n = _lz4.LZ4_decompress_safe_usingDict(data, dst_buf, clen, ulen, win, dlen)
            if n != ulen:
                raise ValueError("lz4 block decode failed")
            out.extend(memoryview(dst_buf)[:ulen])
        elif magic == b"bv4-":
            ulen = struct.unpack_from("<I", buf, pos)[0]
            pos += 4
            out.extend(memoryview(buf)[pos:pos + ulen])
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
            a = l["annotations"]
            expected_size = int(a["org.cirruslabs.tart.uncompressed-size"])
            data = decode_bv41(raw, expected_size=expected_size)
            if len(data) != expected_size or \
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
    assert decode_bv41(s2, expected_size=5) == b"abcde"
    # Multi-block dictionary window across >64 KiB output:
    # Block 1 stores 66000 bytes with a known 16-byte pattern at offset 100 (outside the last 64 KiB is 0..463;
    # offset 1000 is inside the trailing 64 KiB window at distance 65000 from end).
    p1 = bytearray(66000)
    marker = b"0123456789ABCDEF"
    p1[1000:1016] = marker
    p1_bytes = bytes(p1)
    # Block 2: LZ4 match copying 16 bytes from distance 65000 (0xFDE8 LE: E8 FD), then 5 literal bytes "END!!"
    # Token 1: 0 literals, match length 16 -> encoded len = 16 - 4 = 12 (0x0C)
    # Offset: 65000 -> struct.pack("<H", 65000)
    # Token 2 (last sequence): 5 literals (0x50) + b"END!!"
    b2 = bytes([0x0C]) + struct.pack("<H", 65000) + bytes([0x50]) + b"END!!"
    s3 = b"bv4-" + struct.pack("<I", len(p1_bytes)) + p1_bytes + b"bv41" + struct.pack("<II", 21, len(b2)) + b2 + b"bv4$"
    want3 = p1_bytes + marker + b"END!!"
    assert decode_bv41(s3) == want3
    assert decode_bv41(s3, expected_size=len(want3)) == want3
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
