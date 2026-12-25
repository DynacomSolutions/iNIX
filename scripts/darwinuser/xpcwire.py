#!/usr/bin/env python3
"""10.INIX-738: read the xpc_pipe messages in an lshost log (LSHOST_QUIET unset: a hex dump after each "lshost: msg id" line) as dictionaries.

  python3 -I scripts/darwinuser/xpcwire.py LOG [ID...]      every message, or those with the given ids (0x400003e8 ...)

The wire form is libxpc's serialisation as the messages show it: the magic "CPX@" (macOS) or "?cpx" (simulator), a version word, then one
object, each a type word and its payload, 4-byte aligned: dictionary 0xf000 (length, count, then key strings and values), array 0xe000
(length, count, values), string 0x9000 (length with the NUL, bytes), data 0x8000, int64 0x3000, uint64 0x4000, bool 0x2000, double 0x5000,
date 0x7000, uuid 0xa000, null 0x1000, and port and descriptor types, whose right travels as a Mach descriptor and has no payload here.
"""
import re
import struct
import sys

PORTS = {0xd000: "shmem", 0x15000: "mach_send", 0x16000: "mach_recv", 0x17000: "mach_send_once", 0x18000: "endpoint", 0xb000: "fd",
         0x19000: "fd", 0x12000: "connection"}


def rd(b, o, n):
    return struct.unpack_from("<" + n, b, o)


def obj(b, o):
    t, = rd(b, o, "I")
    o += 4
    if t == 0xf000:
        ln, cnt = rd(b, o, "II")
        o += 8
        d = {}
        for _ in range(cnt):
            e = b.index(b"\0", o)
            k = b[o:e].decode("utf-8", "replace")
            o = (e + 4) & ~3
            v, o = obj(b, o)
            d[k] = v
        return d, o
    if t == 0xe000:
        ln, cnt = rd(b, o, "II")
        o += 8
        a = []
        for _ in range(cnt):
            v, o = obj(b, o)
            a.append(v)
        return a, o
    if t == 0x9000:
        ln, = rd(b, o, "I")
        s = b[o + 4:o + 4 + ln].rstrip(b"\0").decode("utf-8", "replace")
        return s, o + 4 + ((ln + 3) & ~3)
    if t == 0x8000:
        ln, = rd(b, o, "I")
        return ("data", b[o + 4:o + 4 + ln].hex()), o + 4 + ((ln + 3) & ~3)
    if t == 0x3000:
        return rd(b, o, "q")[0], o + 8
    if t == 0x4000:
        return ("u64", rd(b, o, "Q")[0]), o + 8
    if t == 0x2000:
        return bool(rd(b, o, "I")[0]), o + 4
    if t == 0x5000:
        return rd(b, o, "d")[0], o + 8
    if t == 0x7000:
        return ("date", rd(b, o, "q")[0]), o + 8
    if t == 0xa000:
        return ("uuid", b[o:o + 16].hex()), o + 16
    if t == 0x1000:
        return None, o
    if t in PORTS:
        return ("<%s>" % PORTS[t]), o
    raise ValueError("type 0x%x at 0x%x" % (t, o - 4))


def decode(body):
    for magic in (b"CPX@", b"?cpx", b"@XPC"):
        i = body.find(magic)
        if i >= 0:
            v, _ = obj(body, i + 8)
            return v
    return None


def messages(path):
    """(header line, bytes) for each dumped message"""
    cur, head = None, None
    for line in open(path, errors="replace"):
        if line.startswith("lshost: msg id"):
            if cur is not None:
                yield head, bytes(cur)
            head, cur = line.strip(), bytearray()
            continue
        m = re.match(r"^  ([0-9a-f]{4}):((?: [0-9a-f]{2})+)  ", line)
        if m and cur is not None:
            cur += bytes(int(x, 16) for x in m.group(2).split())
        elif cur is not None and not m:
            yield head, bytes(cur)
            cur = None
    if cur is not None:
        yield head, bytes(cur)


def main(argv):
    want = {int(x, 16) for x in argv[1:]}
    for head, body in messages(argv[0]):
        mid = int(re.search(r"msg id (0x[0-9a-f]+)", head).group(1), 16)
        if want and mid not in want:
            continue
        print(head)
        try:
            print("  ", decode(body))
        except Exception as e:
            print("   (not decoded: %s)" % e)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
