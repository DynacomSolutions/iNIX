#!/usr/bin/env python3
"""JPEG files as actool stores them (mo-u65lcr). Python 3 standard library only.

actool keeps the tables and the scan of a JPEG file and writes its header again. kept() does the same. The rules come from the JPEG files of four probe catalogues (v-jseg*) that Apple's actool 25098 compiled:
- The segments in front of the first table are sorted by their marker. APP0, one Exif segment, APP2, APP10, APP14 and an APP13 segment with IPTC data stay. Comments, XMP packets and the others go. What follows the first table
  does not change; an Exif segment found there is also written to the header.
- The Exif data become big-endian and sorted, each value has an even length. The position (GPS), the description, the artist and the tags that are not in TIFF_TAGS and EXIF_TAGS go. A text ends at its first NUL, a fraction is
  reduced, an orientation that is not 1 to 8 becomes 1.
- The orientation of an XMP packet becomes an Exif tag when the Exif data have none, but it does not turn the picture. actool also takes dates, names and sizes from the packet: kept() leaves them out and says that the file is not exact."""
import math, re, struct

TIFF_TAGS = {0x106, 0x10D, 0x10F, 0x110, 0x112, 0x11A, 0x11B, 0x128, 0x131, 0x132, 0x13C, 0x8298}
EXIF_TAGS = {0x829A, 0x829D, 0x8822, 0x8824, 0x8827, 0x8830, 0x8831, 0x8832, 0x9000, 0x9003, 0x9004, 0x9010, 0x9011, 0x9012, 0x9101, 0x9102, *range(0x9201, 0x920B), 0x9214, 0x927C, 0x9286, 0x9290, 0x9291, 0x9292, *range(0xA000, 0xA005), 0xA20B,
             0xA20E, 0xA20F, 0xA210, 0xA214, 0xA215, 0xA217, 0xA300, 0xA301, *range(0xA401, 0xA40B), 0xA40C, 0xA420, *range(0xA430, 0xA436), 0xA460, 0xA461, 0xA500}
CHANGED = {0x12D, 0x13E, 0x13F}  # actool writes one approximate number for these lists; they are left out here
ORIENTATION, EXIF_IFD, WIDTH, HEIGHT, AREA, THUMB_AT, THUMB_SIZE = 0x112, 0x8769, 0xA002, 0xA003, 0xA214, 0x201, 0x202
WIDTHS = {1: 1, 2: 1, 3: 2, 4: 4, 5: 4, 6: 1, 7: 1, 8: 2, 9: 4, 10: 4, 11: 4, 12: 8}  # bytes of a number of each type
APP0, APP1, APP2, APP13, APP14, COM, FIRST = 0xE0, 0xE1, 0xE2, 0xED, 0xEE, 0xFE, (0xDA, 0xD9)

def segments(data):
    """([(marker, body)] in front of the first table, the position of that table, [(marker, body)] up to the scan); None for a file whose header cannot be read."""
    p, table, head, rest = 2, None, [], []
    while p + 4 <= len(data) and data[p] == 0xFF and data[p + 1] != 0xFF:
        m, n = data[p + 1], struct.unpack(">H", data[p + 2:p + 4])[0]
        if table is None and not (0xE0 <= m <= 0xEF or m == COM): table = p
        if m in FIRST: return head, table, rest
        (head if table is None else rest).append((m, data[p + 4:p + 2 + n])); p += 2 + n
    return None

class Exif:
    """The tags that actool keeps: {tag: (type, count, value)} of the first image and of its Exif part, the thumbnail and the orientation."""
    def __init__(s, body=None):
        s.tiff, s.exif, s.thumb, s.turn, s.exact, s._seen, s._exif_done = {}, {}, None, None, True, set(), False
        if body is None: return
        s.t = t = body[6:]; s.e = {b"MM": ">", b"II": "<"}.get(t[:2])
        try:
            at, = struct.unpack_from(s.e + "I", t, 4); more = s.read(at, TIFF_TAGS, s.tiff)
            if more:
                small = {}; s.read(more, {0x103, THUMB_AT, THUMB_SIZE}, small)
                if THUMB_AT in small and THUMB_SIZE in small: a, n = (struct.unpack(">I", small[k][2])[0] for k in (THUMB_AT, THUMB_SIZE)); s.thumb = small.get(0x103), t[a:a + n]; s.exact &= ORIENTATION in s.tiff and 0x103 in small
                else: s.exact = False
        except (struct.error, TypeError): s.tiff, s.exif, s.thumb = {}, {}, None

    def read(s, at, tags, out):
        if at in s._seen or at < 0: return 0
        s._seen.add(at)
        t, e = s.t, s.e; n, = struct.unpack_from(e + "H", t, at)
        if n > (len(t) - at) // 12 + 1: raise struct.error
        for i in range(n):
            tag, kind, count = struct.unpack_from(e + "HHI", t, at + 2 + 12 * i); z = WIDTHS.get(kind, 1); size = z * count * (2 if kind in (5, 10) else 1); p = at + 10 + 12 * i
            if size > 4: p, = struct.unpack_from(e + "I", t, p)
            v = t[p:p + size]
            if len(v) < size: raise struct.error
            if e == "<" and z > 1: v = b"".join(v[i:i + z][::-1] for i in range(0, size, z))
            if tag == EXIF_IFD and tags is TIFF_TAGS and not s._exif_done: s._exif_done = True; s.read(struct.unpack(">I", v)[0], EXIF_TAGS, s.exif)
            if tag == ORIENTATION and tags is TIFF_TAGS and v: s.turn = turned(int.from_bytes(v[:z], "big"))
            if tag in CHANGED and tags is TIFF_TAGS: s.exact = False
            if tag in tags: s.keep(out, tag, kind, count, v)
        return struct.unpack_from(e + "I", t, at + 2 + 12 * n)[0]

    def keep(s, out, tag, kind, count, v):
        if kind == 2:
            v = v.split(b"\0")[0]
            if not v: return
            v += b"\0"; count = len(v)
        elif kind in (5, 10): v = b"".join(fraction(v[i:i + 8], kind) for i in range(0, len(v), 8))
        elif tag == ORIENTATION:
            if kind != 3: return  # actool turns the picture and writes no tag
            v = struct.pack(">H", s.turn)
        elif tag in (WIDTH, HEIGHT) and kind == 3 and count == 1: kind, v = 4, b"\0\0" + v
        elif tag == AREA: count, v = 1, v[:4]
        out[tag] = kind, count, v

    def body(s):
        """The body of the Exif segment, or None without a tag."""
        if not s.tiff and not s.exif: return None
        first = {**s.tiff, **({EXIF_IFD: (4, 1, bytes(4))} if s.exif else {})}; end = 8 + len(directory(first, 8))
        if s.exif: first[EXIF_IFD] = 4, 1, struct.pack(">I", end)
        part = directory(s.exif, end) if s.exif else b""; last = end + len(part); small = b""
        if s.thumb:
            tags = {**({0x103: s.thumb[0]} if s.thumb[0] else {}), **{t: s.tiff[t] for t in (ORIENTATION, 0x11A, 0x11B, 0x128) if t in s.tiff}, THUMB_AT: (4, 1, bytes(4)), THUMB_SIZE: (4, 1, struct.pack(">I", len(s.thumb[1])))}
            tags[THUMB_AT] = 4, 1, struct.pack(">I", last + len(directory(tags, last))); small = directory(tags, last) + s.thumb[1]
        return b"Exif\0\0MM\0*" + struct.pack(">I", 8) + directory(first, 8, last if small else 0) + part + small

def turned(v): return v if 1 <= v <= 8 else 1

def fraction(v, kind):
    a, b = struct.unpack(">II" if kind == 5 else ">ii", v); g = math.gcd(a, b)
    return struct.pack(">II" if kind == 5 else ">ii", *((a // g, b // g) if a and b else (0, 1) if not a else (a, b)))

def directory(tags, at, more=0):
    """An image file directory at the offset at, with its values."""
    head, tail, p = struct.pack(">H", len(tags)), b"", at + 6 + 12 * len(tags)
    for tag, (kind, count, v) in sorted(tags.items()):
        if len(v) > 4: head += struct.pack(">HHII", tag, kind, count, p + len(tail)); tail += v + b"\0" * (len(v) % 2)
        else: head += struct.pack(">HHI", tag, kind, count) + v.ljust(4, b"\0")
    return head + struct.pack(">I", more) + tail

def exif_turn(tiff):
    """The orientation (1 to 8) in Exif data without their marker; 1 without one."""
    return Exif(b"Exif\0\0" + tiff).turn or 1

XMP = b"http://ns.adobe.com/xap/1.0/\0"; NAMED = re.compile(rb"\b(tiff|exif|exifEX|aux|xmp|photoshop|dc):(\w+)(?=\s*[=>])"); DATES = {b"CreateDate", b"ModifyDate", b"MetadataDate", b"DateCreated"}

def resources(body):
    """{number: data} of the Photoshop resources in an APP13 segment."""
    out, p = {}, 14
    while body[p:p + 4] == b"8BIM":
        n = p + 6 + (body[p + 6] + 2) // 2 * 2; k, = struct.unpack(">H", body[p + 4:p + 6]); size, = struct.unpack(">I", body[n:n + 4]); out[k] = out.get(k, b"") + body[n + 4:n + 4 + size]; p = n + 4 + size + size % 2
    return out

def kept(data):
    """(the file as actool stores it, its orientation, whether the bytes are known to be those of actool)."""
    got = segments(data)
    if not got: return data, 1, False
    head, table, rest = got; both = head + rest; exif = next((Exif(b) for m, b in both if m == APP1 and b[:6] == b"Exif\0\0"), None) or Exif(); exact = exif.exact; stay = []
    for packet in (b[len(XMP):] for m, b in both if m == APP1 and b[:len(XMP)] == XMP):
        names = set(NAMED.findall(packet)); m = re.search(rb"tiff:Orientation\s*(?:=\s*[\"']|>)\s*(\d+)", packet)
        if m and exif.turn is None: exif.tiff.setdefault(ORIENTATION, (3, 1, struct.pack(">H", turned(int(m[1])))))
        names.discard((b"tiff", b"Orientation")); exact &= not (names and (exif.tiff or exif.exif) or any(a in (b"tiff", b"exif", b"exifEX", b"aux") or b in DATES for a, b in names))
    for m, b in head:
        if m == APP13:
            try: r = resources(b) if b[:14] == b"Photoshop 3.0\0" else {}
            except (struct.error, IndexError): r, exact = {}, False
            exact &= not (0x404 in r and ({0x9003, 0x9004} & set(exif.exif) or len(r) > 1 and r[0x404]))  # actool adds the dates of the picture to the IPTC data
            if r.get(0x404): stay.append((m, b))
        elif m in (APP0, APP2, 0xEA, APP14): stay.append((m, b))
    body = exif.body()
    if body: stay.append((APP1, body))
    return data[:2] + b"".join(bytes((0xFF, m)) + struct.pack(">H", len(b) + 2) + b for m, b in sorted(stay, key=lambda t: t[0])) + data[table:], exif.turn or 1, exact

def self_test():
    seg = lambda m, b: bytes((0xFF, m)) + struct.pack(">H", len(b) + 2) + b; tail = seg(0xDB, b"table") + b"\xff\xda\0\2scan"; make = lambda *s: b"\xff\xd8" + b"".join(s) + tail; jfif = seg(APP0, b"JFIF\0")
    little = lambda *t: seg(APP1, b"Exif\0\0II*\0" + struct.pack("<IH", 8, len(t)) + b"".join(struct.pack("<HHI", a, k, n) + v.ljust(4, b"\0") for a, k, n, v in t) + bytes(4)); big = lambda *t: seg(APP1, b"Exif\0\0MM\0*" + struct.pack(">I", 8) + directory({a: (k, n, v) for a, k, n, v in t}, 8))
    assert kept(make(jfif)) == (make(jfif), 1, True) and kept(make()) == (make(), 1, True)
    assert kept(make(seg(COM, b"text"), little((ORIENTATION, 3, 1, b"\6\0"), (0x13B, 2, 3, b"Me\0")), seg(0xE5, b"x"), jfif)) == (make(jfif, big((ORIENTATION, 3, 1, b"\0\6"))), 6, True)
    assert kept(make(big((ORIENTATION, 3, 1, b"\0\x09"), (0x10F, 2, 6, b"Abc\0de"), (0x11A, 5, 1, struct.pack(">II", 720, 10)))))[0] == make(big((ORIENTATION, 3, 1, b"\0\1"), (0x10F, 2, 4, b"Abc\0"), (0x11A, 5, 1, struct.pack(">II", 72, 1))))
    packet = lambda s: seg(APP1, XMP + b"<rdf:Description " + s + b"/>"); assert kept(make(packet(b'tiff:Orientation="8"'))) == (make(big((ORIENTATION, 3, 1, b"\0\x08"))), 1, True) and not kept(make(packet(b'tiff:Make="A"')))[2]
    iptc = seg(APP13, b"Photoshop 3.0\0" + b"8BIM\x04\x04\0\0\0\0\0\2ab"); assert kept(make(iptc)) == (make(iptc), 1, True) and kept(make(seg(APP13, b"Photoshop 3.0\0" + b"8BIM\x03\xed\0\0\0\0\0\2ab"))) == (make(), 1, True)
    assert exif_turn(b"II*\0" + struct.pack("<IHHHIII", 8, 1, ORIENTATION, 4, 1, 3, 0)) == 3 and exif_turn(b"none") == 1 and kept(b"\xff\xd8\xff\xff")[2] is False
    print("jpegfile ok")

if __name__ == "__main__": self_test()
