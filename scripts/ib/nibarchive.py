#!/usr/bin/env python3
"""Linux reader and writer for Apple NIBArchive files (compiled .nib).

Layout (reverse engineered; matches the open parsers cited in docs/research/inix-019-ib.md):
  magic "NIBArchive", u32 major (1), u32 minor (10), then eight u32 table fields:
  object_count, object_offset, key_count, key_offset, value_count, value_offset, class_count, class_offset.
  objects: varint class index, varint first value index, varint value count.
  keys: varint length + UTF-8 bytes.
  values: varint key index, u8 type, payload (types below).
  classes: varint length (includes the NUL), varint extra count, extra x u32, name bytes + NUL.
Varint: 7 bits per byte, little endian, the byte with bit 7 SET is the last one.
"""
import struct, sys, json

MAGIC = b"NIBArchive"
INT8, INT16, INT32, INT64, TRUE, FALSE, FLOAT, DOUBLE, DATA, NIL, OBJ = range(11)


def _varint(b, p):
    c = b[p]
    if c & 0x80: return c & 0x7F, p + 1  # 10.INIX-893: one byte is the common case
    v = s = 0
    while True:
        c = b[p]; p += 1
        v |= (c & 0x7F) << s; s += 7
        if c & 0x80:
            return v, p


def _wvarint(v):
    if v < 0x80: return bytes((v | 0x80,))  # 10.INIX-893: one byte is the common case
    out = bytearray()
    while v >= 0x80:
        out.append(v & 0x7F); v >>= 7
    out.append(v | 0x80)
    return bytes(out)


_FMT = {INT8: "<b", INT16: "<h", INT32: "<i", INT64: "<q", FLOAT: "<f", DOUBLE: "<d", OBJ: "<I"}
_STRUCT = {t: struct.Struct(f) for t, f in _FMT.items()}  # 10.INIX-893: compiled once
_NAME = {INT8: "int8", INT16: "int16", INT32: "int32", INT64: "int64", TRUE: "true", FALSE: "false",
         FLOAT: "float", DOUBLE: "double", DATA: "data", NIL: "nil", OBJ: "object"}
_TID = {n: i for i, n in _NAME.items()}


def parse(b):
    """Return {'objects': [{'class': str, 'values': [(key, type_name, value)]}], 'classes': [...]}."""
    if b[:10] != MAGIC:
        raise ValueError("not a NIBArchive")
    major, minor, nobj, oobj, nkey, okey, nval, oval, ncls, ocls = struct.unpack_from("<10I", b, 10)
    if (major, minor) != (1, 10):
        raise ValueError(f"unsupported version {major}.{minor}")
    classes, extras, p = [], [], ocls
    for _ in range(ncls):
        n, p = _varint(b, p)
        extra, p = _varint(b, p)
        extras.append(list(struct.unpack_from(f"<{extra}I", b, p))); p += 4 * extra
        classes.append(b[p:p + n - 1].decode()); p += n
    tail = bytes(b[p:])
    keys, p = [], okey
    for _ in range(nkey):
        n, p = _varint(b, p)
        keys.append(b[p:p + n].decode()); p += n
    values, p = [], oval; vapp, structs, names = values.append, _STRUCT, _NAME  # locals: this loop runs 31 M times in the ib self-test
    for _ in range(nval):
        k = b[p]
        if k & 0x80: k &= 0x7F; p += 1  # 10.INIX-893: the inline form of _varint for one byte
        else: k, p = _varint(b, p)
        t = b[p]; p += 1
        st = structs.get(t)
        if st is not None:
            v = st.unpack_from(b, p)[0]; p += st.size
        elif t == DATA:
            n, p = _varint(b, p); v = bytes(b[p:p + n]); p += n
        elif t in (TRUE, FALSE, NIL):
            v = {TRUE: True, FALSE: False, NIL: None}[t]
        else:
            raise ValueError(f"unknown value type {t}")
        vapp((keys[k], names[t], v))
    objs, p = [], oobj
    for _ in range(nobj):
        c, p = _varint(b, p); f, p = _varint(b, p); n, p = _varint(b, p)
        objs.append({"class": classes[c], "values": values[f:f + n], "first": f})
    return {"objects": objs, "classes": classes, "class_extras": extras, "keys": keys, "tail": tail}


# Key table order (4.INIX-462). ibtool inserts keys into a growing open-addressing hash table (CFString hash, linear probing, the old
# table re-inserted in slot order on each growth), then copies it once more into a table sized for the count. Keys are inserted in
# depth-first order of the encoder (a key, then the object it numbers next). The growth thresholds are fitted: 33 of 36 distinct reference key tables
# are reproduced exactly; the other 3 differ by two adjacent keys (insertion order of a few keys is not modelled).
_SIZES = [3, 7, 13, 23, 41, 71, 127, 191, 251, 383, 631, 1087, 1723, 2803, 4523, 7307, 11819, 19121, 30941, 50063]
_CAPS = [3, 6, 11, 19, 32, 52, 85, 118, 155, 237, 390, 672, 1064, 1735, 2801, 4529, 7327, 11856, 19182, 31038]
_GROW = dict(zip(_SIZES, [3, 7, 13] + [c + 2 for c in _CAPS[3:]]))  # grow when the count reaches this


_PARENT = {"UIColor": "NSColor", "UIFont": "NSFont", "_UILayoutGuide": "UIView", "_UILayoutSupportConstraint": "NSLayoutConstraint", "UITableViewCellContentView": "UIView"}


_HASH = {}


def cf_hash(s):
    """CFStringHash of a (BMP) string. 10.INIX-893: remembered per string (a pure function; the same key names come back thousands of times)."""
    h = _HASH.get(s)
    if h is None: h = _HASH[s] = _cf_hash(s)
    return h


def _cf_hash(s):
    u = [int.from_bytes(b, "little") for b in zip(*[iter(s.encode("utf-16-le"))] * 2)]
    n, r, M = len(u), len(u), (1 << 64) - 1
    if n <= 96:
        i = 0
        while i + 4 <= n:
            r = (r * 67503105 + u[i] * 16974593 + u[i + 1] * 66049 + u[i + 2] * 257 + u[i + 3]) & M; i += 4
        for c in u[i:]:
            r = (r * 257 + c) & M
    else:
        for a in (0, n // 2 - 16, n - 32):
            for i in range(a, a + 32, 4):
                r = (r * 67503105 + u[i] * 16974593 + u[i + 1] * 66049 + u[i + 2] * 257 + u[i + 3]) & M
    return (r + (r << (n & 31))) & M


def _insert(t, k):
    i = cf_hash(k) % len(t)
    while t[i] is not None:
        i = (i + 1) % len(t)
    t[i] = k


# shortcut: the one key set the model misses (4.INIX-519). A macOS controller nib has 28 keys; ibtool lists NSOidsKeys and NS.intval last and
# NSAccessibilityConnectors/NSAccessibilityOidsKeys second and third, where the growth model puts the first two at the start. Five reference nibs
# (Window, Solved, KeyTable01..03) share this table, so the order is taken from them as written. Upgrade to a model when a second 28 key set
# with a different order shows up (the growth thresholds for 23 to 41 slots are then wrong, not this table).
_KEYS28 = ['NSObjectsKeys', 'NSAccessibilityConnectors', 'NSAccessibilityOidsKeys', 'uniqueIdentifierForStoryboardCompilation', 'NSExternalObjectsTableForViewLoading', 'IB.systemFontUpdateVersion', 'NSConnections', 'NSDestination', 'NS.bytes', 'NSExternalObjectPlaceholderIdentifier', 'NSObjectsValues', 'NSVisibleWindows', 'UINibEncoderEmptyKey', 'NSChildControllerCreationSelectorName', 'NSOriginalClassName', 'NSAccessibilityOidsValues', 'showSeguePresentationStyle', 'connectionsRequireClassSwapperForStoryboardCompilation', 'NSLabel', 'NSInlinedValue', 'NSRoot', 'IB.objectdata', 'NSClassName', 'NSNibName', 'NSOidsValues', 'NSSource', 'NSOidsKeys', 'NS.intval']
_KEYS28_SET = frozenset(_KEYS28)


# 3.INIX-570: the same kind of shortcut for the 20 key iOS controller nibs of a controller with a storyboard identifier (the SbId570 probes:
# 11 nibs on Xcode 26.0, 11 on Xcode 27.0, one order per key set). The model puts UINibName in slot 22 too late: NS.bytes and
# IBUINibLNEVersionKey (or UINibAccessibilityConfigurationsKey and UINibKeyValuePairsKey) are reinserted after it, not before.
_MEASURED = {frozenset(k): k for k in (
    # 4.INIX-618: the AppKit view nibs of a view controller and the nibs of a plain NSViewController that a show segue opens (macos618 and CollectionMenu,
    # Xcode 26.0 and 27.0, one order per key set): NS.intval and NSAccessibilityConnectors share a bucket and ibtool keeps the second first.
    # 29 keys: AppBare.storyboardc/vc00-aa-001-view-vw00-aa-001.nib (18 nibs)
    ['NSObjectsKeys', 'NSFrameSize', 'NSAccessibilityConnectors', 'NSvFlags', 'IBNSLayoutMarginsGuide', 'IBNSSafeAreaLayoutGuide', 'NSNextResponder', 'IB.systemFontUpdateVersion', 'NSConnections', 'NSDestination', 'NSViewWantsBestResolutionOpenGLSurface', 'NS.bytes', 'UINibEncoderEmptyKey', 'NSVisibleWindows', 'NSObjectsValues', 'NSChildControllerCreationSelectorName', 'NSAccessibilityOidsValues', 'NSNibTouchBar', 'NSLabel', 'NSOidsValues', 'IBNSClipsToBounds', 'NSRoot', 'NSInlinedValue', 'NSClassName', 'IB.objectdata', 'NSAccessibilityOidsKeys', 'NSSource', 'NSOidsKeys', 'NS.intval'],
    # 27 keys: CollectionMenu.storyboardc/NSViewController-287-2D-210.nib (4 nibs)
    ['NSObjectsKeys', 'NSAccessibilityConnectors', 'uniqueIdentifierForStoryboardCompilation', 'NSExternalObjectsTableForViewLoading', 'IB.systemFontUpdateVersion', 'NSConnections', 'NSDestination', 'NS.bytes', 'NSExternalObjectPlaceholderIdentifier', 'NSObjectsValues', 'NSVisibleWindows', 'UINibEncoderEmptyKey', 'NSChildControllerCreationSelectorName', 'NSOriginalClassName', 'NSAccessibilityOidsValues', 'showSeguePresentationStyle', 'NSLabel', 'NSOidsValues', 'NSInlinedValue', 'NSRoot', 'IB.objectdata', 'NSClassName', 'NSNibName', 'NSAccessibilityOidsKeys', 'NSOidsKeys', 'NSSource', 'NS.intval'],
    # 26 keys: AppShow.storyboardc/NSViewController-vc01-aa-001.nib (8 nibs)
    ['NSObjectsKeys', 'NSAccessibilityConnectors', 'uniqueIdentifierForStoryboardCompilation', 'NSExternalObjectsTableForViewLoading', 'IB.systemFontUpdateVersion', 'NSConnections', 'NSDestination', 'NS.bytes', 'NSExternalObjectPlaceholderIdentifier', 'UINibEncoderEmptyKey', 'NSVisibleWindows', 'NSObjectsValues', 'NSChildControllerCreationSelectorName', 'NSAccessibilityOidsValues', 'showSeguePresentationStyle', 'NSOidsValues', 'NSLabel', 'NSInlinedValue', 'NSRoot', 'IB.objectdata', 'NSClassName', 'NSNibName', 'NSAccessibilityOidsKeys', 'NSOidsKeys', 'NSSource', 'NS.intval'],
    ['UIClassName', 'UISource', 'UILabel', 'IBUINibLNEVersionKey', 'UIDestination', 'UINibTopLevelObjectsKey', 'UINibVisibleWindowsKey', 'NSInlinedValue',
     'UIStoryboardIdentifier', 'UIExternalObjectsTableForViewLoading', 'UINibEncoderEmptyKey', 'UIOriginalClassName', 'UINibAccessibilityConfigurationsKey',
     'UINibConnectionsKey', 'NS.bytes', 'UINibKeyValuePairsKey', 'UINibTraitStorageListsKey', 'UINibObjectsKey', 'UIProxiedObjectIdentifier', 'UINibName'],
    ['UIClassName', 'UISource', 'UILabel', 'UINibKeyValuePairsKey', 'UIDestination', 'UINibTopLevelObjectsKey', 'UINibVisibleWindowsKey', 'NSInlinedValue',
     'UIStoryboardIdentifier', 'UIExternalObjectsTableForViewLoading', 'UIRestorationIdentifier', 'UINibEncoderEmptyKey', 'UIOriginalClassName',
     'UINibConnectionsKey', 'NS.bytes', 'UINibAccessibilityConfigurationsKey', 'UINibTraitStorageListsKey', 'UINibObjectsKey', 'UIProxiedObjectIdentifier', 'UINibName'])}


def key_order(objs):
    """Key table order ibtool writes for these objects (see above)."""
    order, seen, nxt = [], set(), [1]

    def visit(i):
        seen.add(i)
        for k, t, v in objs[i]["values"]:
            if k not in order: order.append(k)
            # An object is encoded where it gets its number: the reference to the next unnumbered object. Any other reference is conditional (an
            # object numbered earlier, or one that a later key encodes: UINavigationItem.UINavigationBar), so its keys are not inserted here.
            if t == "object" and v == nxt[0] and v not in seen:
                nxt[0] += 1; visit(v)
    for i in range(len(objs)):
        if i not in seen:
            nxt[0] = max(nxt[0], i + 1); visit(i)  # object 0 first; the rest only if unreachable
    if len(order) == 28 and set(order) == _KEYS28_SET:
        return list(_KEYS28)
    if frozenset(order) in _MEASURED:
        return list(_MEASURED[frozenset(order)])
    si, t, cnt = 0, [None] * 3, 0
    for k in order:
        while cnt >= _GROW[_SIZES[si]]:
            old = [x for x in t if x is not None]; si += 1; t = [None] * _SIZES[si]
            for x in old: _insert(t, x)
        _insert(t, k); cnt += 1
    fin = [None] * next(s for s, c in zip(_SIZES, _CAPS) if c + 1 >= len(order) and s >= len(order))  # 10.INIX-903: and room for every key (4 keys fitted 3 slots and _insert never ended)
    for x in (x for x in t if x is not None): _insert(fin, x)
    return [x for x in fin if x is not None]


def write(objs, classes=None, class_extras=None, keys=None, tail=b""):
    """Inverse of parse (used by the prototype compiler and the self-test). Pass the parsed class and key tables to keep it byte-exact
    (without them the key table gets ibtool's hash order from key_order)."""
    keys_given = keys is not None
    classes, keys, values, o = list(classes or []), list(keys) if keys_given else key_order(objs), [], bytearray()
    class_extras = class_extras or [[] for _ in classes]
    cidx, kidx = {}, {}  # 10.INIX-893: first index of a class name and of a key, kept in step with the lists (list.index and `in` scan the whole list)
    for i, c in reversed(list(enumerate(classes))): cidx[c] = i
    for i, k in reversed(list(enumerate(keys))): kidx[k] = i
    for ob in objs:
        if ob["class"] not in cidx:
            cidx[ob["class"]] = len(classes); classes.append(ob["class"]); class_extras.append([])
        # ibtool: an empty object points at value 0
        o += _wvarint(cidx[ob["class"]]) + _wvarint(ob["first"] if ob.get("first") is not None and not ob["values"] else len(values) if ob["values"] else 0) + _wvarint(len(ob["values"]))
        for k, t, v in ob["values"]:
            if k not in kidx:
                kidx[k] = len(keys); keys.append(k)
            tid = _TID[t]
            pl = _STRUCT[tid].pack(v) if tid in _STRUCT else (_wvarint(len(v)) + v if tid == DATA else b"")
            values.append(_wvarint(kidx[k]) + bytes([tid]) + pl)
    if not keys_given:  # superclass entries ibtool adds after the used classes, and the "LNE" tail that goes with IBUINibLNEVersionKey
        for c, p in _PARENT.items():
            if c in classes:
                if p not in classes:
                    classes.append(p); class_extras.append([])
                class_extras[classes.index(c)] = [classes.index(p)]
        tail = tail or (b"LNE\0" if "IBUINibLNEVersionKey" in keys else b"")
    kb = b"".join(_wvarint(len(k.encode())) + k.encode() for k in keys)
    vb = b"".join(values)
    cb = b"".join(_wvarint(len(c) + 1) + _wvarint(len(x)) + struct.pack(f"<{len(x)}I", *x) + c.encode() + b"\0"
                  for c, x in zip(classes, class_extras))
    off = 50
    hdr = MAGIC + struct.pack("<10I", 1, 10, len(objs), off, len(keys), off + len(o),
                              len(values), off + len(o) + len(kb), len(classes), off + len(o) + len(kb) + len(vb))
    return hdr + bytes(o) + kb + vb + cb + tail


def graph(a):
    """Canonical object graph: object refs become the referenced class plus index, floats rounded."""
    out = []
    for i, ob in enumerate(a["objects"]):
        vs = []
        for k, t, v in ob["values"]:
            if t == "data":
                v = graph(parse(v)) if v[:10] == MAGIC else v.hex()  # UINib archiveData holds a nested archive; compare it as a graph
            elif t in ("float", "double"):
                v = round(v, 4)
            vs.append([k, t, v])
        if ob["class"] == "NSSet":  # a set is written in hash order (SizeClasses vs Main.storyboard differ), so compare it unordered
            vs = [[f"NS.object.{n}", t, v] for n, (_, t, v) in enumerate(sorted(vs, key=lambda x: (x[1], x[2])))]
        out.append({"i": i, "class": ob["class"], "values": vs})
    return out


def diff(ga, gb, limit=8):
    """First differences between two graphs as readable lines (empty list = equal)."""
    out = []
    if len(ga) != len(gb):
        out.append(f"object count {len(ga)} != {len(gb)}")
    for x, y in zip(ga, gb):
        if x == y:
            continue
        if x["class"] != y["class"]:
            out.append(f"#{x['i']} class {x['class']} != {y['class']}")
        else:
            kx, ky = {k: (t, v) for k, t, v in x["values"]}, {k: (t, v) for k, t, v in y["values"]}
            if [k for k, _, _ in x["values"]] != [k for k, _, _ in y["values"]]:
                out.append(f"#{x['i']} {x['class']} keys {[k for k, _, _ in x['values']]} != {[k for k, _, _ in y['values']]}")
            for k in kx:
                if k in ky and kx[k] != ky[k]:
                    out.append(f"#{x['i']} {x['class']}.{k} {kx[k]} != {ky[k]}")
        if len(out) >= limit:
            break
    return out


if __name__ == "__main__":
    a = parse(open(sys.argv[1], "rb").read())
    for g in graph(a):
        print(g["i"], g["class"])
        for k, t, v in g["values"]:
            print("   ", k, t, v if t != "data" else v[:60])
