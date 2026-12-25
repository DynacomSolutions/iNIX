#!/usr/bin/env python3
"""Core Foundation's binary property list writer, byte for byte (4.INIX-618: the WatchKit Interface.plist that ibtool writes).

Measured on Xcode 26.0 and 27.0 ibtool output (oracle567.sh section E, examples/ib-fixtures/watch618):
- Dictionary order is the order of the hash buckets. A key's hash is CFStringHash (64-bit), the table is linear-probed, its size comes from the prime
  table below. A dictionary built by inserting one key at a time grows from empty, rehashing in bucket order at each step (Dict(grown=True)); the key that
  outgrows a table still goes into it when a bucket is free and is rehashed with the rest (4.INIX-624: 348 of 348 link samples, up to 40 keys).
- Objects are written depth first: a dictionary, then its keys, then each value with everything below it.
- An object is written once per identity, not per value. Strings short enough to be tagged pointers, numbers and literal strings are one object each;
  a string ibtool copied from the document is its own object at every use (Str(text, shared=False)).
- A boolean is appended at every use, but every reference names its first copy.
"""
import struct

M64 = (1 << 64) - 1
SIZES = (0, 3, 7, 13, 23, 41, 71, 127, 191, 251, 383, 631, 1087, 1723, 2803, 4523)
CAPS = (0, 3, 6, 11, 19, 32, 52, 85, 118, 155, 237, 390, 672, 1065, 1732, 2795)
TAG6 = "eilotrm.apdnsIc ufkMShjTRxgC4013bDNvwyUL2O856P-B79AFKEWV_zGJ/HYX"
TAG5 = "eilotrm.apdnsIc ufkMShjTRxgC4013"


def cf_hash(s):
    """CFStringHash of a string of UTF-16 code units (__CFStrHashCharacters): every code unit up to 96, else the first, middle and last 32."""
    b = s.encode("utf-16-be")
    c = [b[i] << 8 | b[i + 1] for i in range(0, len(b), 2)]
    n = len(c); r = n

    def run(i, end, tail):
        nonlocal r
        while i + 4 <= end:
            r = (r * 67503105 + c[i] * 16974593 + c[i + 1] * 66049 + c[i + 2] * 257 + c[i + 3]) & M64; i += 4
        while tail and i < end:
            r = (r * 257 + c[i]) & M64; i += 1
    if n <= 96: run(0, n, True)
    else:
        mid = 32 + (n - 96) // 2
        run(0, 32, False); run(mid, mid + 32, False); run(n - 32, n, False)
    return (r + ((r << (n & 31)) & M64)) & M64


def tagged(s):
    """Whether Foundation stores this string as a tagged pointer (so every copy of it is one object)."""
    if not s or any(ord(ch) > 127 for ch in s): return False
    return len(s) <= 7 or len(s) <= 9 and all(ch in TAG6 for ch in s) or len(s) <= 11 and all(ch in TAG5 for ch in s)


class Str:
    """A string. shared=True: one object for every use of this text (a literal or a tagged pointer). Otherwise one object per Str instance."""
    def __init__(self, text, shared=False):
        self.text, self.shared = text, shared or tagged(text)

    def ident(self): return ("s", self.text) if self.shared else ("o", id(self))


class Own(Str):
    """A string that is its own object at every use, however short (the names in a storyboard's Info.plist: ibtool's are never tagged pointers)."""
    def __init__(self, text):
        self.text, self.shared = text, False


class Dict:
    """keys: Str or str (str: a literal key), in insertion order; grown: built one key at a time from empty, else created at its final size."""
    def __init__(self, items, grown):
        self.items = [(k if isinstance(k, Str) else Str(k, True), v) for k, v in items]
        self.grown = grown

    def ordered(self):
        def place(table, kv):
            p = cf_hash(kv[0].text) % len(table)
            while table[p] is not None: p = (p + 1) % len(table)
            table[p] = kv
        if not self.items: return []
        if not self.grown:
            t = [None] * SIZES[next(i for i, c in enumerate(CAPS) if c >= len(self.items))]
            for kv in self.items: place(t, kv)
            return [x for x in t if x]
        t = []
        for n, kv in enumerate(self.items, 1):
            if not t or n > CAPS[SIZES.index(len(t))]:
                # the key that outgrows the table still goes into it when a bucket is free, and is rehashed with the rest (4.INIX-624)
                late = bool(t) and None in t
                if late: place(t, kv)
                old = [x for x in t if x]; t = [None] * table_size(n)
                for o in old: place(t, o)
                if late: continue
            place(t, kv)
        return [x for x in t if x]


def walk(roots, segues):
    """Controllers in the order ibtool enters them into a storyboard's identifier dictionaries: depth first from each root, each controller before the ones its
    segues lead to, in document order. segues: a function from a controller to its destinations (mo-hmukin: all 620 dictionaries of two or more keys in the
    UIKit and AppKit references of 4.INIX-119 to 4.INIX-626, up to 20 controllers)."""
    seen, todo = {}, list(roots)[::-1]
    while todo:
        c = todo.pop()
        if c in seen: continue
        seen[c] = True; todo += list(segues(c))[::-1]
    return list(seen)


class Laid(Dict):
    """A dictionary whose keys are given in the bucket order of the table that holds them (check it with is_table_order)."""
    def __init__(self, items):
        super().__init__(items, False)

    def ordered(self):
        return list(self.items)


def table_size(n):
    """The number of buckets of a table that holds n keys."""
    return SIZES[next(i for i, c in enumerate(CAPS) if c >= n)]


def is_table_order(keys, size=None):
    """Whether `keys`, read in bucket order, is a layout that linear probing can leave in a table of `size` buckets (default: the size for len(keys)).
    In a valid layout every key sits at its home or after an unbroken run of keys from it. Counted from a bucket st that no run crosses into, nothing
    wraps, so each key's bucket is its home or the one after the previous key's: try every st and every split of `keys` around it."""
    n = len(keys); size = size or table_size(n)
    if not n: return True
    if n > size: return False
    home = [cf_hash(k) % size for k in keys]
    for st in range(size):
        for j in range(n + 1):  # keys[:j] sit below st, keys[j:] at st or above
            prev, slots, occ = -1, [], set()
            for i in list(range(j, n)) + list(range(j)):
                h = (home[i] - st) % size
                r = h if prev < h else prev + 1
                if r >= size or any(x not in occ for x in range(h, r)): break
                slots.append((r + st) % size); occ.add(r); prev = r
            else:
                if all(x >= st for x in slots[:n - j]) and all(x < st for x in slots[n - j:]): return True
    return False


def _int(v):
    if v < 0: return b"\x13" + struct.pack(">q", v)
    for m, fmt, lim in ((0x10, ">B", 1 << 8), (0x11, ">H", 1 << 16), (0x12, ">I", 1 << 32)):
        if v < lim: return bytes([m]) + struct.pack(fmt, v)
    return b"\x13" + struct.pack(">q", v)


def _len(marker, n):
    return bytes([marker | n]) if n < 15 else bytes([marker | 15]) + _int(n)


def write(top):
    """Plain Python values (bool, int, float, str, list) or Str and Dict; a str value is a shared literal."""
    objs, index = [], {}

    def ident(v):
        if isinstance(v, bool): return ("b", v)
        if isinstance(v, (int, float)): return ("n", type(v), v)
        if isinstance(v, str): return ("s", v)
        if isinstance(v, Str): return v.ident()
        return ("c", id(v))

    def flat(v):
        k = ident(v)
        if isinstance(v, bool):  # appended at every use; references name the first copy
            objs.append(v); index.setdefault(k, len(objs) - 1); return
        if k in index and k[0] != "c": return
        objs.append(v); index[k] = len(objs) - 1
        if isinstance(v, Dict):
            kv = v.ordered()
            for key, _ in kv: flat(key)
            for _, val in kv: flat(val)
        elif isinstance(v, list):
            for x in v: flat(x)

    flat(top)
    rs = 1 if len(objs) < 256 else 2
    ref = lambda v: index[ident(v)].to_bytes(rs, "big")
    out, offs = bytearray(b"bplist00"), []
    for v in objs:
        offs.append(len(out))
        if isinstance(v, bool): out += b"\x09" if v else b"\x08"
        elif isinstance(v, int): out += _int(v)
        elif isinstance(v, float): out += b"\x23" + struct.pack(">d", v)
        elif isinstance(v, (str, Str)):
            t = v if isinstance(v, str) else v.text
            if all(ord(ch) < 128 for ch in t): out += _len(0x50, len(t)) + t.encode("ascii")
            else:
                u = t.encode("utf-16-be"); out += _len(0x60, len(u) // 2) + u
        elif isinstance(v, list): out += _len(0xA0, len(v)) + b"".join(ref(x) for x in v)
        elif isinstance(v, Dict):
            kv = v.ordered()
            out += _len(0xD0, len(kv)) + b"".join(ref(k) for k, _ in kv) + b"".join(ref(x) for _, x in kv)
        else: raise TypeError(type(v))
    table = len(out)
    os_ = 1 if table < 256 else 2 if table < 65536 else 4
    for o in offs: out += o.to_bytes(os_, "big")
    out += b"\0" * 6 + bytes([os_, rs]) + struct.pack(">QQQ", len(objs), 0, table)
    return bytes(out)


def read(data):
    """A binary plist back as Dict(grown=True) / list / Str values with the identities the file has (the link step reads the compiled file)."""
    if data[:8] != b"bplist00": raise ValueError("not a binary plist")
    os_, rs, n, top, tbl = struct.unpack(">6xBBQQQ", data[-32:])
    offs = [int.from_bytes(data[tbl + i * os_:tbl + (i + 1) * os_], "big") for i in range(n)]
    cache = {}

    def ln(p, lo):
        if lo != 15: return lo, p + 1
        m = data[p + 1]; k = 1 << (m & 15); return int.from_bytes(data[p + 2:p + 2 + k], "big"), p + 2 + k

    def obj(i):
        if i in cache: return cache[i]
        o = offs[i]; m = data[o]; hi, lo = m >> 4, m & 15
        if m == 8 or m == 9: v = m == 9
        elif hi == 1: v = int.from_bytes(data[o + 1:o + 1 + (1 << lo)], "big", signed=lo == 3)
        elif m == 0x23: v = struct.unpack(">d", data[o + 1:o + 9])[0]
        elif hi == 5: k, p = ln(o, lo); v = Str(data[p:p + k].decode("ascii"))
        elif hi == 6: k, p = ln(o, lo); v = Str(data[p:p + 2 * k].decode("utf-16-be"))
        elif hi == 0xA:
            k, p = ln(o, lo); v = []; cache[i] = v
            v += [obj(int.from_bytes(data[p + j * rs:p + (j + 1) * rs], "big")) for j in range(k)]
        elif hi == 0xD:
            k, p = ln(o, lo)
            r = [int.from_bytes(data[p + j * rs:p + (j + 1) * rs], "big") for j in range(2 * k)]
            v = Dict([(obj(r[j]), obj(r[k + j])) for j in range(k)], True)
        else: raise ValueError(f"binary plist marker {m:#x} is not read here")
        cache[i] = v
        return v
    return obj(top)
