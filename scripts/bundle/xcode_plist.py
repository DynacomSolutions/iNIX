#!/usr/bin/env python3
"""The property lists that Xcode writes into a bundle and beside it, byte for byte on Linux (mo-hoxru0).

  python3 -I xcode_plist.py verify PATH...   write each Info.plist of a file, folder, .ipa or .zip again and compare every byte
  python3 -I xcode_plist.py --self-test

binary(value)  the Info.plist of an iOS, tvOS, watchOS or visionOS bundle
store(data)    the Info.plist of the app in an App Store export, which writes this file again
dsym(...)      the Info.plist of a .dSYM, a text that dsymutil prints
The XML property lists of Xcode (a macOS Info.plist, .xcarchive, export options) need nothing from here: plistlib writes the same bytes.

Xcode sorts the keys of each dictionary, and CoreFoundation writes the objects. CoreFoundation writes a string once for each object in memory, not once for each text, so the bytes
depend on which strings are one object in Xcode. Both sources are public (swb_stableData in swift-build, CFBinaryPList.c in swift-corelibs-foundation):
  values    equal strings are one object: the first key or value with this text
  keys      a key is the object of its own dictionary. A Swift string of 15 bytes or less becomes a new object each time, so UILaunchScreen in UILaunchScreen is written twice.
            A longer string keeps its object, and a very short one is a tagged pointer: equal text, equal pointer
  booleans  each one is written again, and all references go to the first
Measured on the files that parity_oracles.json counts. plistlib shares all equal strings and booleans, so its bytes differ when a file has two booleans or such a key.

An App Store export (the step IDEDistributionInfoPlistStep of its log, which skips the other methods) reads the Info.plist of the app and writes it again:
  order     the keys of each dictionary have the order of CoreFoundation's hash table (CFBasicHash.c, CFString.c), filled in the order of the file that was read
  objects   those of the file that was read. An empty dictionary is one object, written again each time like a boolean
  new key   TFInternalTestingOnly, when the options have testFlightInternalTestingOnly
Measured on the four public App Store exports of Xcode 13, 16 and 26. Their frameworks keep the sorted file (Xcode 13 wrote those again too).
"""
import datetime, os, plistlib, struct, sys, unicodedata, zipfile
from xml.sax.saxutils import escape

SIX_BIT = "eilotrm.apdnsIc ufkMShjTRxgC4013bDNvwyUL2O856P-B79AFKEWV_zGJ/HYX"  # the characters of a tagged string of 8 or 9; 10 or 11 characters use the first 32 only


def tagged(s):
    """True when CoreFoundation keeps the text in the pointer itself."""
    return s.isascii() if len(s) <= 7 else len(s) <= 11 and set(s) <= set(SIX_BIT if len(s) <= 9 else SIX_BIT[:32])


class Raw(bytes):
    """A number or a date in the form that it has in a file."""


class Obj:
    """One object in Xcode's memory. v: a scalar, a list of Obj, or (keys, values) for a dictionary."""
    __slots__ = ("v",)

    def __init__(self, v): self.v = v


YES, NO = Obj(True), Obj(False)  # CoreFoundation has one object for each


def _objects(value):
    """VALUE as the objects that Xcode hands to CoreFoundation."""
    single, interned = {}, {}

    def text(s): return single.setdefault(s, Obj(s)) if tagged(s) or len(s.encode()) > 15 else Obj(s)

    def tree(v):
        if isinstance(v, str):
            if v not in interned: interned[v] = text(v)
            return interned[v]
        if isinstance(v, dict):
            keys, values = [], []
            for k in sorted(v, key=lambda k: unicodedata.normalize("NFC", k)):
                key = text(k); interned.setdefault(k, key); keys.append(key); values.append(tree(v[k]))
            return Obj((keys, values))
        if isinstance(v, (list, tuple)): return Obj([tree(x) for x in v])
        if isinstance(v, bool): return YES if v else NO
        if isinstance(v, (int, datetime.datetime)): return single.setdefault((type(v), v), Obj(v))
        if isinstance(v, (float, bytes, bytearray)): return Obj(v)
        raise TypeError(f"no property list has a value of type {type(v).__name__}")
    return tree(value)


def binary(value):
    """VALUE as a binary property list."""
    return _write(_objects(value))


def _write(top):
    """The file that CoreFoundation makes of these objects."""
    written, number = [], {}

    def visit(o):
        if id(o) in number and not isinstance(o.v, (bool, list, tuple)): return
        number.setdefault(id(o), len(written)); written.append(o)
        for x in o.v[0] + o.v[1] if isinstance(o.v, tuple) else o.v if isinstance(o.v, list) else (): visit(x)
    visit(top)

    def width(n): return 1 if n < 1 << 8 else 2 if n < 1 << 16 else 4 if n < 1 << 32 else 8

    def integer(n):
        if n >= 1 << 63: return b"\x14" + n.to_bytes(16, "big")
        size = 8 if n < 0 else width(n); return bytes([0x10 | size.bit_length() - 1]) + n.to_bytes(size, "big", signed=n < 0)

    def head(kind, n): return bytes([kind | n]) if n < 15 else bytes([kind | 15]) + integer(n)

    wide = width(len(written))
    def refs(objects): return b"".join(number[id(x)].to_bytes(wide, "big") for x in objects)
    out, at = bytearray(b"bplist00"), []
    for o in written:
        v = o.v; at.append(len(out))
        if isinstance(v, Raw): out += v
        elif isinstance(v, bool): out += b"\x09" if v else b"\x08"
        elif isinstance(v, int): out += integer(v)
        elif isinstance(v, float): out += b"\x23" + struct.pack(">d", v)
        elif isinstance(v, datetime.datetime): out += b"\x33" + struct.pack(">d", (v - datetime.datetime(2001, 1, 1)).total_seconds())
        elif isinstance(v, (bytes, bytearray)): out += head(0x40, len(v)) + v
        elif isinstance(v, str): out += head(0x50, len(v)) + v.encode() if v.isascii() else head(0x60, len(v.encode("utf-16-be")) // 2) + v.encode("utf-16-be")
        elif isinstance(v, tuple): out += head(0xD0, len(v[0])) + refs(v[0]) + refs(v[1])
        else: out += head(0xA0, len(v)) + refs(v)
    table = len(out); size = width(table); out += b"".join(a.to_bytes(size, "big") for a in at)
    return bytes(out) + struct.pack(">5x3B3Q", 0, size, wide, len(written), 0, table)


# ---------- an App Store export ----------
INTERNAL = "TFInternalTestingOnly"
TABLES = ((3, 3), (7, 6), (13, 11), (23, 19), (41, 32), (71, 52), (127, 85), (191, 118), (251, 155), (383, 237), (631, 390), (1087, 672))  # places, and the most keys that they take


def _hash(text):
    """CFStringHashCString for UTF-16 units: 32 from the start, the middle and the end of a string over 96."""
    u = text.encode("utf-16-be"); u = [u[i] << 8 | u[i + 1] for i in range(0, len(u), 2)]; n = h = len(u)
    for part in ([u] if n <= 96 else [u[:32], u[n // 2 - 16:n // 2 + 16], u[-32:]]):
        whole = len(part) & ~3
        for i in range(0, whole, 4): h = h * 67503105 + part[i] * 16974593 + part[i + 1] * 66049 + part[i + 2] * 257 + part[i + 3] & (1 << 64) - 1
        for x in part[whole:]: h = h * 257 + x & (1 << 64) - 1
    return h + (h << (n & 31)) & (1 << 64) - 1


def _places(count):
    size = next((n for n, most in TABLES if most >= count), None)
    if size is None: raise ValueError(f"a dictionary with {count} keys")
    return size


def hashed(keys):
    """KEYS in the order in which a CoreFoundation dictionary returns them: made for this number of keys, filled in this order."""
    size = _places(len(keys)); table = [None] * size
    for k in keys:
        at = _hash(k) % size
        while table[at] is not None: at = (at + 1) % size
        table[at] = k
    return [k for k in table if k is not None]


def wrapping(count, prefix="iNIX"):
    """Two keys for the last place of the table of a dictionary with COUNT keys: one of them goes on to its start. The Mac capture shows with them how often Xcode fills the table."""
    size = _places(count); return [k for k in (f"{prefix}{i}" for i in range(size * 20)) if _hash(k) % size == size - 1][:2]


def _read(data):
    """The objects that CoreFoundation makes from a binary property list: one for each string, number, date and data of the file."""
    size, wide, _, top, table = struct.unpack(">6x2B3Q", data[-32:]); made, single, inside = {}, {}, set()
    def number(p, n): return int.from_bytes(data[p:p + n], "big")

    def get(ref):
        if ref in made: return made[ref]
        if ref in inside: raise ValueError("a property list that holds itself")
        start = p = number(table + ref * size, size); kind, n = data[p] >> 4, data[p] & 15; p += 1
        if n == 15 and kind in (4, 5, 6, 10, 13): w = 1 << (data[p] & 15); n = number(p + 1, w); p += 1 + w
        if kind in (10, 13):
            inside.add(ref); x = [get(number(p + i * wide, wide)) for i in range(n * (1 + (kind == 13)))]; inside.discard(ref)
            o = Obj((x[:n], x[n:]) if kind == 13 else x) if x else single.setdefault(kind, Obj(([], []) if kind == 13 else []))
        elif kind == 0 and n in (8, 9): o = YES if n == 9 else NO
        elif kind == 1: v = int.from_bytes(data[p:p + (1 << n)], "big", signed=n > 2); o = single.setdefault(("int", v), Obj(v))
        elif kind in (2, 3): o = Obj(Raw(data[start:p + (1 << n)]))
        elif kind == 4: o = Obj(data[p:p + n])
        elif kind in (5, 6): v = data[p:p + n * (kind - 4)].decode("ascii" if kind == 5 else "utf-16-be"); o = single.setdefault(v, Obj(v)) if tagged(v) else Obj(v)
        else: raise ValueError(f"an object of kind {kind} in a property list")
        made[ref] = o; return o
    return get(top)


def store(data, internal=False):
    """(DATA, the Info.plist of an app, as an App Store export of Xcode writes it, proven). internal: with the option testFlightInternalTestingOnly.
    proven is False when the public exports do not tell the order: Xcode may copy the outer dictionary before it changes it, and then a key that had to go on from the end of
    the table to its start can change places, or the new key makes the table larger."""
    if data[:6] != b"bplist":  # CoreFoundation sorts the keys of an XML list. No public export has one
        v = plistlib.loads(data); return plistlib.dumps({**v, INTERNAL: True} if internal else v), False
    top = _read(data); count = len(top.v[0]); done = set()
    if internal and all(k.v != INTERNAL for k in top.v[0]): top.v[0].append(Obj(INTERNAL)); top.v[1].append(YES)

    def order(o):
        if id(o) in done or not isinstance(o.v, (list, tuple)): return
        done.add(id(o))
        if isinstance(o.v, tuple): pairs = {k.v: (k, x) for k, x in zip(*o.v)}; keys = hashed(list(pairs)); o.v = ([pairs[k][0] for k in keys], [pairs[k][1] for k in keys])
        for x in o.v[1] if isinstance(o.v, tuple) else o.v: order(x)
    order(top); keys = [k.v for k in top.v[0]]
    return _write(top), hashed(keys) == keys and _places(count) == _places(len(keys))


def before_store(data):
    """(the Info.plist that Xcode's build made, whether the export was for internal testing), from the one that an App Store export wrote. An XML one stays as it is."""
    if data[:6] != b"bplist": return data, False
    v = plistlib.loads(data); internal = v.pop(INTERNAL, False) is True; return binary(v), internal


def dsym(identifier, short_version="1.0", version="1"):
    """The Info.plist of a .dSYM. identifier: the ID of the bundle, or the name of the .dSYM without this extension when the code is in no bundle. short_version None: the bundle has none."""
    pairs = [("CFBundleDevelopmentRegion", "English"), ("CFBundleIdentifier", "com.apple.xcode.dsym." + identifier), ("CFBundleInfoDictionaryVersion", "6.0"), ("CFBundlePackageType", "dSYM"), ("CFBundleSignature", "????"),
             *([("CFBundleShortVersionString", short_version)] if short_version else []), ("CFBundleVersion", version)]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple Computer//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n\t<dict>\n'
            + "".join(f"\t\t<key>{k}</key>\n\t\t<string>{escape(v, {chr(34): '&quot;', chr(39): '&apos;'})}</string>\n" for k, v in pairs) + "\t</dict>\n</plist>\n").encode()


# ---------- verify ----------
def again(data):
    """DATA (an Info.plist) written again by the form it has, or None for the work of another writer: its keys have neither order, or its XML does not have CoreFoundation's layout."""
    v = plistlib.loads(data)
    if not isinstance(v, dict): return None
    if v.get("CFBundlePackageType") == "dSYM": return dsym(v["CFBundleIdentifier"][len("com.apple.xcode.dsym."):], v.get("CFBundleShortVersionString"), v["CFBundleVersion"])
    if data[:6] == b"bplist":
        if list(v) == sorted(v): return binary(v)
        if "CFBundlePackageType" not in v: return None  # the list in a .storyboardc: ibtool's
        mine = store(*before_store(data))[0]; return mine if list(plistlib.loads(mine)) == list(v) else None
    if list(v) != sorted(v): return None
    xml = plistlib.dumps(v); return xml if data[:200] == xml[:200] else None


def plists(path):
    """(name, bytes) of each Info.plist in a file, folder or zip archive."""
    if os.path.isdir(path):
        for d, _, names in sorted(os.walk(path)):
            if "Info.plist" in names:
                with open(os.path.join(d, "Info.plist"), "rb") as f: yield os.path.relpath(f.name, path), f.read()
    elif zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                if n.endswith("/Info.plist") and not n.startswith("__MACOSX/"): yield n, z.read(n)
    else:
        with open(path, "rb") as f: yield os.path.basename(path), f.read()


def verify(path):
    """[(True same, False differs, None not a form of Xcode, name, note)]"""
    out = []
    for name, data in plists(path):
        try: mine, why = again(data), "not compared: another writer's file, or an order of the keys that is not known here"
        except Exception as e: mine, why = None, f"unreadable, {type(e).__name__}: {e}"  # plistlib has no common error: a damaged file gives any of six
        if mine is None: out.append((None, name, why)); continue
        at = next((i for i, (a, b) in enumerate(zip(mine, data)) if a != b), min(len(mine), len(data)))
        out.append((mine == data, name, f"{len(data)} bytes" if mine == data else f"first difference at byte {at}, {len(data)} bytes, {len(mine)} from here"))
    return out


# ---------- self-test ----------
# The keys in the app of a public App Store export (Xcode 16.2, for internal testing), in the order of its file.
REAL_ORDER = """CFBundleName DTSDKName DTXcode CFBundleIcons~ipad UILaunchStoryboardName DTSDKBuild CFBundleDevelopmentRegion CFBundleVersion BuildMachineOSBuild DTPlatformName CFBundlePackageType
CFBundleShortVersionString CFBundleSupportedPlatforms UIApplicationSupportsIndirectInputEvents UIMainStoryboardFile UISupportedInterfaceOrientations~iphone TFInternalTestingOnly
CFBundleInfoDictionaryVersion CFBundleExecutable DTCompiler UIRequiredDeviceCapabilities MinimumOSVersion CFBundleIdentifier UIDeviceFamily DTPlatformVersion DTXcodeBuild CFBundleIcons
LSRequiresIPhoneOS UIApplicationSceneManifest UISupportedInterfaceOrientations~ipad DTPlatformBuild""".split()


def self_test():
    bad = 0

    def ok(name, value, note=""):
        nonlocal bad; bad += not value; print(("ok   " if value else "FAIL ") + name + (f": {note}" if note and not value else ""))

    def strings(data):
        """The text of each string object, in file order: what is written twice shows here."""
        size, wide, count, _, table = struct.unpack(">2x2B3Q", data[-28:]); found = []
        for i in range(count):
            p = int.from_bytes(data[table + i * size:table + i * size + size], "big"); kind, n = data[p] >> 4, data[p] & 15; p += 1
            if n == 15 and kind in (5, 6): w = 1 << (data[p] & 15); n = int.from_bytes(data[p + 1:p + 1 + w], "big"); p += 1 + w
            if kind == 5: found.append(data[p:p + n].decode())
            if kind == 6: found.append(data[p:p + 2 * n].decode("utf-16-be"))
        return found

    app = {"CFBundleName": "Demo", "CFBundleExecutable": "Demo", "CFBundlePackageType": "APPL", "UILaunchScreen": {"UILaunchScreen": {}}, "LSRequiresIPhoneOS": True, "UIFileSharingEnabled": True, "UIDeviceFamily": [1, 2], "Delay": 0.5, "Off": False,
           "When": datetime.datetime(2025, 1, 2, 3, 4, 5), "Blob": b"\0\1", "Text": "\u540d\u524d", "Long": "x" * 300, "Big": 1 << 40, "Below": -2, "CFBundleIcons": {"CFBundlePrimaryIcon": {"CFBundleIconName": "Demo"}},
           "CFBundleIcons~ipad": {"CFBundlePrimaryIcon": {"CFBundleIconName": "Demo"}}, "Empty": "", "None": [], "Huge": (1 << 63) + 1, "Six": {k: k for k in "abcdef"}}
    data = binary(app); s = strings(data)
    ok("plistlib reads the file back", plistlib.loads(data) == app)
    ok("the order of the keys in the input does not matter", binary(dict(reversed(app.items()))) == data)
    ok("a short key of a second dictionary is written again", s.count("UILaunchScreen") == 2)
    ok("a long key is written once", s.count("CFBundlePrimaryIcon") == s.count("CFBundleIconName") == 1)
    ok("equal values are written once", s.count("Demo") == 1)
    ok("each boolean is written again, both references go to the first", binary([True, False, True]) == b"bplist00" + b"\xa3\1\2\1" + b"\x09\x08\x09" + bytes([8, 12, 13, 14]) + bytes(6) + b"\1\1" + struct.pack(">3Q", 4, 0, 15) and plistlib.loads(binary([True, False, True])) == [True, False, True])
    # Written out by hand from the rules: {"a": true, "b": true} is one dictionary, two keys and two booleans, and both values refer to object 3.
    ok("known bytes, two booleans", binary({"b": True, "a": True}) == b"bplist00" + b"\xd2\x01\x02\x03\x03" + b"\x51a" + b"\x51b" + b"\x09\x09" + bytes([8, 13, 15, 17, 18]) + bytes(6) + b"\1\1" + struct.pack(">3Q", 5, 0, 19))
    ok("known bytes, a key in its own value", binary({"UILaunchScreen": {"UILaunchScreen": {}}}) == b"bplist00" + b"\xd1\1\2" + b"\x5eUILaunchScreen" + b"\xd1\3\4" + b"\x5eUILaunchScreen" + b"\xd0" + bytes([8, 11, 26, 29, 44]) + bytes(6) + b"\1\1" + struct.pack(">3Q", 5, 0, 45))
    plain = {"CFBundleName": "Demo", "CFBundleVersion": "1", "UIDeviceFamily": [4], "WKApplication": True}
    ok("without repeats the bytes are those of plistlib", binary(plain) == plistlib.dumps(plain, fmt=plistlib.FMT_BINARY))
    for n in (15, 255, 256, 300, 70000): ok(f"{n} items", plistlib.loads(binary([str(i) for i in range(n)])) == [str(i) for i in range(n)])
    ok("tagged strings", [tagged(x) for x in ("Any,7&!", "Any,8&!?", "MainMenu8", "Main,Menu", "eilotrm.apd", "eilotrm.apdn", "MainMenu8Ab", "\u00e9")] == [True, False, True, False, True, False, False, False])
    for v in ({"a": None}, {1: "a"}, {"a": {1, 2}}):
        try: binary(v); ok(f"{v} is refused", False)
        except TypeError: ok(f"{v} is refused", True)
    d = dsym("dev.inix.demo", "1.2", "34")
    ok("dSYM: a property list with dsymutil's layout", d.startswith(b"<?xml") and b'"-//Apple Computer//DTD PLIST 1.0//EN"' in d and b"\n\t<dict>\n\t\t<key>CFBundleDevelopmentRegion</key>\n" in d and plistlib.loads(d)["CFBundleIdentifier"] == "com.apple.xcode.dsym.dev.inix.demo" and again(d) == d)
    ok("dSYM: a bundle without a short version, and a name with special characters", b"ShortVersion" not in dsym("x", None) and plistlib.loads(dsym("a&'\"<b>"))["CFBundleIdentifier"].endswith("a&'\"<b>") and b"&apos;" in dsym("'"))
    plain = {k: "v" for k in REAL_ORDER if k != INTERNAL}; mine, proven = store(binary(plain), True); keys = lambda b: list(plistlib.loads(b))
    ok("store: the keys have the order of a real export, with the one for internal testing", keys(mine) == REAL_ORDER and proven and plistlib.loads(mine) == {**plain, INTERNAL: True}, keys(mine))
    ok("store: without the option there is no new key", plistlib.loads(store(binary(plain))[0]) == plain)
    out = store(data)[0]; ok("store: the same values and size, nested dictionaries are in this order too", plistlib.loads(out) == app and len(out) == len(data) and list(plistlib.loads(out)["Six"]) == hashed(list("abcdef")) != list("abcdef"))
    ok("store: a string that is twice in the file stays twice", strings(out).count("UILaunchScreen") == 2)
    ok("store: the file before the export can be made from the file after it", before_store(out) == (data, False) and before_store(mine) == (binary(plain), True) and again(out) == out and again(mine) == mine)
    # Written out by hand: an empty dictionary is one object in memory, written for each reference, and both references go to the first.
    ok("store: known bytes, two empty dictionaries", store(binary({"a": {}, "b": {}}))[0] == b"bplist00" + b"\xd2\x01\x02\x03\x03" + "".join("Q" + k for k in hashed(["a", "b"])).encode() + b"\xd0\xd0" + bytes([8, 13, 15, 17, 18]) + bytes(6) + b"\1\1" + struct.pack(">3Q", 5, 0, 19))
    ok("store: an order that the public exports do not prove is reported", not store(binary({**plain, **dict.fromkeys(wrapping(32), "v")}))[1] and not store(binary({str(i): "v" for i in range(32)}), True)[1])
    ok("store: an XML list stays XML and is reported", store(plistlib.dumps({"b": 1, "a": 2}), True) == (plistlib.dumps({"a": 2, "b": 1, INTERNAL: True}), False))
    for what, x in (("a list that holds itself", b"\xa1\0"), ("an unknown object", b"\x80\0"), ("more keys than the tables take", None)):
        try: store(b"bplist00" + x + b"\x08" + bytes(6) + b"\1\1" + struct.pack(">3Q", 1, 0, 10) if x else binary({str(i): "v" for i in range(673)})); ok(f"store: {what}", False)
        except ValueError: ok(f"store: {what} is refused", True)
    ok("verify sees a changed byte", again(data) == data and again(plistlib.dumps(app, fmt=plistlib.FMT_BINARY)) != plistlib.dumps(app, fmt=plistlib.FMT_BINARY))
    order = hashed(list(plain))[::-1]; ok("verify leaves out other writers: keys in no order of Xcode, a list without a package type, XML in another layout", order != sorted(order) and
        [again(plistlib.dumps(x, fmt=f, sort_keys=False)) for x, f in (({k: "v" for k in order}, plistlib.FMT_BINARY), ({"b": 1, "a": 2}, plistlib.FMT_BINARY), ({"b": 1, "a": 2}, plistlib.FMT_XML))] == [None] * 3
        and again(plistlib.dumps(plain)) == plistlib.dumps(plain) and again(plistlib.dumps(plain).replace(b"\n<dict>", b"\n  <dict>")) is None)
    print(f"xcode_plist self-test: {bad} failures"); return bad


def main(argv):
    if argv == ["--self-test"]: return 1 if self_test() else 0
    if len(argv) < 2 or argv[0] != "verify": sys.exit(__doc__)
    lines = [(p,) + x for p in argv[1:] for x in verify(p)]
    for p, same, name, note in lines: print({True: "same", False: "DIFF", None: "skip"}[same], f"{os.path.basename(p)}: {name}: {note}")
    count = [sum(x[1] is s for x in lines) for s in (True, False, None)]; print("%d same, %d DIFF, %d skip" % tuple(count)); return 1 if count[1] or not count[0] else 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
