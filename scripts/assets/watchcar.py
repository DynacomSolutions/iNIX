#!/usr/bin/env python3
"""Assets.car writer for watchOS app icons and complications (4.INIX-141). Python 3 standard library only.

  watchcar.py CATALOGUE.xcassets... --compile DIR [--minimum-deployment-target V] [--app-icon NAME] [--complication NAME]
              [--include-all-app-icons] [--platform watchos|watchsimulator] [--output-partial-info-plist FILE]
  watchcar.py --self-test

Writes DIR/Assets.car and the partial Info.plist `actool` would emit. Supported (each form was measured against actool 24127 from Xcode 26.0,
CoreUI 969, on the macOS VM runner; docs/research/inix-141-watch-icons.md):
  * app icons: single-size 1024 (idiom universal, platform watchos) and the legacy per-size watch set (notificationCenter, companionSettings,
    appLauncher, quickLook, plus the 1024 watch-marketing icon);
  * complication sets with the roles circular, extra-large, modular, utilitarian and graphic-{bezel,circular,corner,large-rectangular};
  * plain imagesets with idiom watch and scale 2x.
Everything else (colour sets, other idioms, other complication roles, unlisted watch sizes) fails with `PATH: error: ...` and nothing is written.
Small bitmaps are packed into ZZZZPackedAsset atlases like actool (4.INIX-184, section "atlas packing" below): the members become layout 1003 renditions and each atlas
is a layout 1004 rendition with the key attribute dimension1 counting the atlases of one scale, idiom and subtype.
Bitmaps with at most 256 distinct premultiplied colours (flat icons, atlas sheets of them) are stored as deepmap2 (4.INIX-234): a palette and one index byte per pixel, the
index plane LZFSE-compressed with FSE ('bvx2') blocks, or raw LZVN below 4096 bytes, like actool; other bitmaps are LZFSE with LZVN blocks, falling back to stored blocks.
Differences from actool, all in how the bytes are chosen and not in the rendition keys: the compressor is not Apple's (same format, other match choices), the palette order and the
switch from deepmap2 to the other payload kinds follow what was measured in the committed oracle cars (see deepmap2), and the header strings name this writer. Loading by CoreUI was not tested.
"""
import hashlib, json, math, operator, os, plistlib, re, stat, struct, sys, unicodedata, zlib
from collections import Counter
from itertools import accumulate, repeat
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I does not put the script directory on the path
import colourdm2, jpegfile, lzfse

class CarError(Exception):
    def __init__(self, path, msg): super().__init__(f"{path}: error: {msg}"); self.path, self.msg = path, msg

class SecurityError(CarError):
    """Raised on path confinement, non-regular file, or resource-limit refusals (must never fall back to external tools)."""

MAX_FILE_BYTES = 256 * 1024 * 1024
MAX_PIXELS = 32 * 1024 * 1024
MAX_DECOMPRESSED = 128 * 1024 * 1024

def _catalogue_root(folder):
    cur = os.path.abspath(folder)
    while True:
        if cur.lower().endswith((".xcassets", ".icon")): return cur
        parent = os.path.dirname(cur)
        if parent == cur: return os.path.abspath(folder)
        cur = parent

def safe_path(folder, fn, root=None):
    """Resolve relative path `fn` under `folder`, refusing absolute paths, `..`, NULs and symlinks escaping the catalogue root."""
    if not isinstance(fn, str) or not fn or "\0" in fn: raise SecurityError(folder, f"invalid path '{fn}'")
    if os.path.isabs(fn) or fn.startswith(("/", "\\")): raise SecurityError(folder, f"path '{fn}' leaves the asset catalogue")
    parts = [p for seg in fn.replace("\\", "/").split("/") for p in (seg,) if p]
    if ".." in parts: raise SecurityError(folder, f"path '{fn}' leaves the asset catalogue")
    base = os.path.realpath(root or _catalogue_root(folder))
    target = os.path.realpath(os.path.join(folder, fn))
    try: common = os.path.commonpath([base, target])
    except ValueError: raise SecurityError(folder, f"path '{fn}' leaves the asset catalogue")
    if common != base: raise SecurityError(folder, f"path '{fn}' leaves the asset catalogue")
    return target

def read_file(folder, fn, root=None, limit=MAX_FILE_BYTES, head=None):
    """Read a regular file inside the asset catalogue, refusing devices, FIFOs, symlinks outside the catalogue and oversized files."""
    path = safe_path(folder, fn, root=root)
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    try: fd = os.open(path, flags)
    except OSError: raise CarError(folder, f"file '{fn}' is missing")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode): raise SecurityError(folder, f"file '{fn}' is not a regular file")
        if head is None and st.st_size > limit: raise SecurityError(folder, f"file '{fn}' exceeds size limit")
        with os.fdopen(fd, "rb") as f:
            fd = -1
            if head is not None: return f.read(head)
            data = f.read(limit + 1)
            if len(data) > limit: raise SecurityError(folder, f"file '{fn}' exceeds size limit")
            return data
    except CarError: raise
    except OSError: raise CarError(folder, f"file '{fn}' is missing")
    finally:
        if fd >= 0: os.close(fd)

def safe_isfile(folder, fn, root=None):
    try:
        p = safe_path(folder, fn, root=root)
        return stat.S_ISREG(os.stat(p).st_mode)
    except (CarError, OSError): return False

def safe_isdir(folder, fn, root=None):
    try:
        p = safe_path(folder, fn, root=root)
        return stat.S_ISDIR(os.stat(p).st_mode)
    except (CarError, OSError): return False

def zlib_decompress(data, max_bytes=MAX_DECOMPRESSED, path="zlib"):
    """Bounded zlib decompression that refuses bombs exceeding `max_bytes`."""
    d = zlib.decompressobj()
    try:
        out = d.decompress(data, max_bytes + 1)
        if len(out) > max_bytes or d.unconsumed_tail: raise SecurityError(path, f"compressed stream exceeds {max_bytes} bytes")
        tail = d.flush(max_bytes - len(out) + 1)
        if len(out) + len(tail) > max_bytes: raise SecurityError(path, f"compressed stream exceeds {max_bytes} bytes")
        return out + tail
    except zlib.error as e: raise CarError(path, f"compressed stream is damaged ({e})")

# ---- constants measured from actool output (docs/research/inix-141-watch-icons.md section 3) ----
COREUI, STORAGE = 969, 17
# 4.INIX-498: the output mode. 26 writes what actool 24127 (Xcode 26.0) wrote; 27 what actool 25098 (Xcode 27.0, 27A266a) writes (docs/research/inix-498-actool-xcode27-mode.md).
# Select with set_xcode(27), the environment variable INIX_ACTOOL_XCODE or the option --xcode 27 of watchcar.py, tvcar.py, visioncar.py and texturecar.py.
XCODE = int(os.environ.get("INIX_ACTOOL_XCODE", "26"))
X26_AUTHOR = "Xcode 26.0 (17A324) via AssetCatalogSimulatorAgent"  # the strings of actool 24127 (the committed Xcode 26.0 oracle), so that the Xcode 26 mode is byte-equal too (4.INIX-502)
X26_THEME_IOS = "@(#)PROGRAM:CoreThemeDefinition  PROJECT:CoreThemeDefinition-652  [IIO-2773.0.1.2]"
X26_AUTHOR_MAC = "Xcode 26.0 (17A324) via AssetCatalogAgent-AssetRuntime"
X26_THEME_MAC = "@(#)PROGRAM:CoreThemeDefinition  PROJECT:CoreThemeDefinition-652 [LAR] [IIO-2773.0.4.1][LAR] AppleJPEG[1][32]  CMPhoto[1][174]]"
X26_THEME_WATCH = "@(#)PROGRAM:CoreThemeDefinition  PROJECT:CoreThemeDefinition-651  [IIO-2773.0.2.1]"
X26_THEME_TV_VISION = "@(#)PROGRAM:CoreThemeDefinition  PROJECT:CoreThemeDefinition-651  [IIO-2772]"
X27_COREUI, X27_CAR = 1010, "@(#)PROGRAM:CoreUI  PROJECT:CoreUI-1010 [LAR]"
X27_AUTHOR = "Xcode 27.0 (27A266a) via AssetCatalogAgent-AssetRuntime"
# 9.INIX-643: actool 25098 is the same build in Xcode 27.0 and 27.1; the only byte its cars change is this authoring string of the CARHEADER, which names the
# Xcode release (Apple's 27.1 actool under dxrun, docs/research/inix-643-refit-27-1.md). INIX_ACTOOL_XCODE_RELEASE (or set_release) picks it in mode 27;
# unset means 27.0, the release the committed oracles were captured on. Any other release is refused rather than stamped with a wrong name.
X27_AUTHORS = {
    "27.0": X27_AUTHOR,
    "27.1": "Xcode 27.1 (27A9275) via AssetCatalogAgent-AssetRuntime",
    "27.3": "Xcode 27.3 (27C47) via AssetCatalogAgent-AssetRuntime",
}
RELEASE = os.environ.get("INIX_ACTOOL_XCODE_RELEASE") or "27.0"
X27_THEME = "@(#)PROGRAM:CoreThemeDefinition  PROJECT:CoreThemeDefinition-664 [LAR] [IIO-2851][LAR] AppleJPEG[1][32]  CMPhoto[1][%d]] [IR-120(hw)]"  # CMPhoto 219 in the iOS car, 218 in the others
X27_3_COREUI, X27_3_CAR = 1011, "@(#)PROGRAM:CoreUI  PROJECT:CoreUI-1011.5 [LAR]"
X27_3_THEME = "@(#)PROGRAM:CoreThemeDefinition  PROJECT:CoreThemeDefinition-664 [LAR] [IIO-2851.2.5][LAR] AppleJPEG[1][32]  CMPhoto[1][225]] [IR-120(hw)]"

# 10.INIX-544: the Xcode 26.0 strings of the Mac Catalyst car (run 40839325777); mode 27 takes X27_* in stamp()
CAT_COREUI, CAT_CAR = 969, "@(#)PROGRAM:CoreUI  PROJECT:CoreUI-969 [LAR]"
CAT_AUTHOR = "Xcode 26.0 (17A324) via AssetCatalogAgent-AssetRuntime"
CAT_THEME = "@(#)PROGRAM:CoreThemeDefinition  PROJECT:CoreThemeDefinition-652 [LAR] [IIO-2773.0.4.1][LAR] AppleJPEG[1][32]  CMPhoto[1][174]]"

def set_xcode(v):
    global XCODE
    if int(v) not in (26, 27): raise ValueError(f"unknown Xcode mode {v}: use 26 or 27")
    XCODE = int(v)

def set_release(v):
    global RELEASE
    if v not in X27_AUTHORS: raise ValueError(f"unknown Xcode 27 release {v}: use {' or '.join(X27_AUTHORS)}")
    RELEASE = v

def x27_author():
    if RELEASE not in X27_AUTHORS: raise CarError("INIX_ACTOOL_XCODE_RELEASE", f"unknown Xcode 27 release {RELEASE}: use {' or '.join(X27_AUTHORS)}")
    return X27_AUTHORS[RELEASE]

def stamp(hdr, meta, core, car_s, author, theme, ios=False):
    """Writes the version fields of the CARHEADER and the tool string of the EXTENDED_METADATA block: the given Xcode 26 strings, or those of actool 25098 in mode 27
    (the authoring string of the Xcode 27 release, x27_author)."""
    if XCODE == 27:
        if RELEASE == "27.3":
            core, car_s, author, theme = X27_3_COREUI, X27_3_CAR, x27_author(), X27_3_THEME
        else:
            core, car_s, author, theme = X27_COREUI, X27_CAR, x27_author(), X27_THEME % (219 if ios else 218)
    struct.pack_into("<I", hdr, 4, core)
    for b, off, s in ((hdr, 20, car_s), (hdr, 148, author), (meta, 772, theme)): b[off:off + len(s)] = s.encode()

def mqp_order(n):
    """Indices of a sorted array of n in the order of CoreThemeDefinition's __midpointQuickPermuteInRange (4.INIX-502): the middle element (index lo + k // 2), then the left part, then the right part, recursively."""
    out = []
    def f(lo, k):
        mid = lo + k // 2
        if k >= 2:
            out.append(mid); f(lo, k // 2)
            if lo + k - 1 > mid: f(mid + 1, k - 1 - k // 2)
        elif k == 1: out.append(mid)
    f(0, n); return out

def rendition_pairs(pairs, rend):
    """Allocates the key and value blocks of the renditions in the order actool does (4.INIX-502): TDDistiller sorts the renditions by CUICompareRenditionKey (the key attributes as numbers, in key format order),
    permutes the sorted array with mqp_order and stores a placeholder per rendition in that order, so the block numbers follow the permuted order. rend is sorted by key bytes (the order of the tree); returns the (value, key) block
    pairs in that same order. pairs allocates the blocks of the given items in sequence."""
    emit = alloc_sequence(rend)
    got = dict(zip(emit, pairs([rend[i] for i in emit])))
    return [got[i] for i in range(len(rend))]

def alloc_sequence(rend):
    """Indices into rend (sorted by key bytes) in the order actool stores them: sorted by the key attributes as numbers, then permuted by mqp_order."""
    num = lambda k: struct.unpack(f"<{len(k) // 2}H", k)
    srt = sorted(range(len(rend)), key=lambda i: num(rend[i][0]))
    return [srt[j] for j in mqp_order(len(rend))]

CF_SIZES = [3, 7, 13, 23, 41, 71, 127, 191, 251, 383, 631, 1087, 1723, 2803, 4523, 7351, 11959, 19447, 31231, 50683, 82241, 133117, 215051, 348239]  # bucket counts of the CFBasicHash prime table
CF_CAPS = [3, 6, 11, 19, 32, 52, 85, 118, 155, 237, 390, 672, 1065, 1732, 2795, 4543, 7342, 11954, 19260, 31160, 50414, 81619, 132050, 213673]  # entries a bucket count holds
CF_GROW = [3, 7, 11, 21, 41, 71, 85] + [c + 2 for c in CF_CAPS[7:]]  # fitted (4.INIX-504, 5.INIX-599): the table grows to the next size when this many entries are in it; 75 of 75 distinct committed key sets fit (the 13 of 504 failed the 14 identifiers of ios-mix560; 11 and 12 fit, 20 and 21 fit)

def cf_dictionary_order_560(keys):
    """5.INIX-560 mode (FORM "560"): the rule before 4.INIX-502/504 (no CF_GROW, no final copy), which the iOS and macOS mix runs of bytes549.py were measured with. Enumeration order of an NSMutableDictionary with NSNumber keys (identifiers) inserted in the order given: hash |n| * 2654435761, linear probing, the table grows to the next size when the entries exceed its capacity
    and is rehashed in bucket order. Reproduces the BITMAPKEYS order of every committed watchOS, visionOS and macOS oracle car and the iOS single and legacy ones (not iOS dark-tinted, Icon Composer, tvOS: their bitmap identifiers are not all in the renditions here)."""
    tab, cnt, lvl = [None] * CF_SIZES[0], 0, 0
    def put(t, k):
        i = k * 2654435761 % len(t)
        while t[i] is not None: i = (i + 1) % len(t)
        t[i] = k
    for k in keys:
        if cnt + 1 > CF_CAPS[lvl]:
            old = [x for x in tab if x is not None]; lvl += 1; tab = [None] * CF_SIZES[lvl]
            for o in old: put(tab, o)
        put(tab, k); cnt += 1
    return [x for x in tab if x is not None]

def cf_dictionary_order(keys, min_size=0):
    """Enumeration order of the NSMutableDictionary with NSNumber keys (identifiers) that CUIMutableCommonAssetStorage fills (4.INIX-502, 4.INIX-504): hash |n| * 2654435761, linear probing, the table grows to the next
    size when CF_GROW entries are in it and is rehashed in bucket order; at the end it is copied into the smallest table that holds the entries (CF_CAPS), again in bucket order. 40 of 42 distinct committed
    key sets fit (the Xcode 26 and 27 oracle cars of watchOS, visionOS, tvOS, macOS, iOS single, legacy and Icon Composer, and 12 tvOS probe catalogues of 4.INIX-504); not iOS dark-tinted, whose
    bitmap indexes are not all in the renditions. min_size 7 for a visionOS icon stack (v149-two has 3 identifiers and a table of 7, v311-a-opaque3 has 3 and a table of 3; the reason is not known)."""
    tab, cnt, lvl = [None] * CF_SIZES[0], 0, 0
    def put(t, k):
        i = k * 2654435761 % len(t)
        while t[i] is not None: i = (i + 1) % len(t)
        t[i] = k
    for k in keys:
        while cnt >= CF_GROW[lvl]:
            old = [x for x in tab if x is not None]; lvl += 1; tab = [None] * CF_SIZES[lvl]
            for o in old: put(tab, o)
        put(tab, k); cnt += 1
    if lvl == 0 and not min_size: return [x for x in tab if x is not None]  # 5.INIX-599: a dictionary that never grew is not copied (the 32 px visionOS stack and v149-two, three identifiers each, need this)
    size = next(s for s, c in zip(CF_SIZES, CF_CAPS) if c >= cnt and s >= min_size); fin = [None] * size
    for o in (x for x in tab if x is not None): put(fin, o)
    return [x for x in fin if x is not None]

def bitmap_order(rend, kf, idents, members_first=False):
    """Identifiers of the BITMAPKEYS tree in the order actool allocates their value blocks: the dictionary of _addBitmapIndexForNameIdentifier fills in the order the renditions are stored (alloc_sequence), identifiers without rendition last."""
    pos = kf.index(17); seen = []
    seq = alloc_sequence(rend)
    if members_first:  # 10.INIX-544 (Mac Catalyst, c02-images): the identifiers of atlas members (layout 1003) enter the dictionary before those of the other bitmaps, each group in allocation order
        seq = [i for i in seq if int.from_bytes(rend[i][1][36:38], "little") == 1003] + [i for i in seq if int.from_bytes(rend[i][1][36:38], "little") != 1003]
    for i in seq:
        n = struct.unpack(f"<{len(kf)}H", rend[i][0])[pos]
        if n in idents and n not in seen: seen.append(n)
    if OLD_KEYS[0]: return cf_dictionary_order_560(seen + sorted(set(idents) - set(seen)))
    return cf_dictionary_order(seen + sorted(set(idents) - set(seen)))

def oracle_root(repo):
    """The committed actool oracle of the selected mode: examples/asset-oracle (Xcode 26.0) or examples/asset-oracle-xcode27 (Xcode 27.0, 27A266a)."""
    return os.path.join(repo, "examples", "asset-oracle-xcode27" if XCODE == 27 else "asset-oracle")

def oracle_path(repo, first, *rest):
    """Path of a committed oracle run of the selected mode (4.INIX-497: examples/asset-oracle-xcode27 holds every run directory of examples/asset-oracle)."""
    return os.path.join(oracle_root(repo), first, *rest)

def oracle_glob(repo, pattern):
    """Sorted paths of a pattern under the oracle of the mode."""
    import glob
    return sorted(glob.glob(os.path.join(oracle_root(repo), pattern)))

def oracle_is_27(repo, first): return XCODE == 27 and os.path.exists(os.path.join(oracle_root(repo), first))

def subtype_mask(subs):
    """The subtype mask of a facet in BITMAPKEYS."""
    return sum(1 << SUBTYPE_BIT[s] for s in subs)

def stack_tail(n, width=12):
    """XCODE 27 adds the TLV 1022 to a stack descriptor (visionOS SolidImageStack, tvOS ImageStack): the layer count and zeros, 8 + 12 * n bytes in the fixtures."""
    return tlv(1022, struct.pack("<II", n, 0) + bytes(width * n)) if XCODE == 27 else b""
KEYFORMAT_MAC = (7, 13, 1, 2, 3, 17, 11, 12)  # macOS: appearance, localization, element, part, size, identifier, layer, scale (5.INIX-560, examples/asset-oracle*/macos--*)
KEYFORMAT = (7, 13, 12, 15, 16, 17, 1, 2)  # appearance, localization, scale, idiom, subtype, identifier, element, part; 9 (dimension2) is inserted before 17 when an icon is present
IDIOM_WATCH, IDIOM_MARKETING = 5, 6
SUBTYPE = {"38mm": 320, "40mm": 340, "42mm": 384, "44mm": 390, "41mm": 430, "45mm": 484, "49mm": 502}
# (role, subtype name) -> (CoreUI subtype id, point size). appLauncher 38mm has subtype 0 in actool's keys. 41mm, 45mm and 49mm were measured in 4.INIX-185 (actool has no longLook slot and no 41mm or 49mm notificationCenter or 41mm quickLook); other sizes are rejected.
LEGACY_SLOTS = {("notificationCenter", "38mm"): (320, "24x24", 2), ("notificationCenter", "42mm"): (384, "27.5x27.5", 2), ("companionSettings", None): (0, "29x29", None),
                ("appLauncher", "38mm"): (0, "40x40", 2), ("appLauncher", "40mm"): (340, "44x44", 2), ("appLauncher", "44mm"): (390, "50x50", 2),
                ("quickLook", "38mm"): (320, "86x86", 2), ("quickLook", "42mm"): (384, "98x98", 2), ("quickLook", "44mm"): (390, "108x108", 2),
                ("notificationCenter", "45mm"): (484, "33x33", 2), ("appLauncher", "41mm"): (430, "46x46", 2), ("appLauncher", "45mm"): (484, "51x51", 2), ("appLauncher", "49mm"): (502, "54x54", 2),
                ("quickLook", "45mm"): (484, "117x117", 2), ("quickLook", "49mm"): (502, "129x129", 2)}
SUBTYPE_BIT = {0: 0, 568: 1, 320: 8, 384: 9, 340: 13, 390: 14, 1792: 16, 430: 23, 484: 24, 502: 28}  # bit of a subtype in a BITMAPKEYS mask, for icons and images (40 cars, 18 sets of subtypes; 4.INIX-378, mo-u65lcr)
COMPLICATION_ROLES = ("circular", "extra-large", "modular", "utilitarian", "graphic-bezel", "graphic-circular", "graphic-corner", "graphic-large-rectangular")
PLATFORMS = ("watchos", "watchsimulator")
MAC_PLATFORMS = ("macosx",)  # 5.INIX-560: image sets and colour sets for macOS
IOS_PLATFORMS = ("iphoneos", "iphonesimulator")  # 3.INIX-351: iOS catalogues with a single-size app icon (viraptor/actool writes no icon for it) plus plain universal image sets
IDIOM_PHONE, IDIOM_PAD, IOS_COREUI = 1, 2, 970  # the Xcode 26.0 iOS oracle (examples/asset-oracle/ios-whole-single) reports CoreUI 970

def name_units(name):
    """The UTF-16 code units of a name as it is on the disk, which actool hashes (mo-u65lcr: 23 names with accents, Han characters and an emoji, composed and decomposed)."""
    u = name.encode("utf-16-le", "surrogatepass"); return struct.unpack(f"<{len(u) // 2}H", u)

def file_spelling(name):
    """A name in the spelling macOS hands to the file system: decomposed, but U+2000 to U+2FFF, U+F900 to U+FAFF and U+2F800 to U+2FAFF stay. actool writes the names of assets and of image files this way."""
    return name if name.isascii() else re.sub("[^\u2000-\u2fff\uf900-\ufaff\U0002f800-\U0002faff]+", lambda m: unicodedata.normalize("NFD", m[0]), name)

def name_hash(name):
    """actool's 16-bit name identifier (viraptor/actool src/name_hash.rs, golden values from /usr/bin/actool; matches the measured keys)."""
    h = 0x189D7
    for b in name_units(name): h = (h * 33 + b) & (2**64 - 1)
    c = [(h >> (16 * i)) & 0xFFFF for i in range(4)]
    return ((c[0] * 33**3 + c[1] * 33**2 + c[2] * 33 + c[3]) & 0xFFFF) or 1

# ---- PNG ----
class Rgba(bytes):
    """RGBA pixels that remember whether the source PNG was grey (colour type 0 or 4): actool packs those into separate GA8 / G8 atlases. deep: (samples, channels) of a 16-bit PNG, for its GA16 rendition.
    turn: the orientation of the file, which actool stores next to the pixels."""
    gray = False
    alpha = True
    deep = None
    turn = 1
    def __new__(cls, src=b""): s = super().__new__(cls, src); s.deep = getattr(src, "deep", None); s.turn = getattr(src, "turn", 1); return s

_MOD256 = bytes(range(256)) * 2  # (x + y) & 255 of two bytes by index

_DITHER = []
_BY257 = bytes(min(255, i // 257) for i in range(65536 + 256))

def reduce16(vals, w, h, ch):
    """16-bit samples (ch for each pixel, rows from the top) -> bytes, as actool reduces them. A grey PNG (one or two channels) is rounded, (v + 128) // 257. A colour PNG is dithered, (v + n) // 257 with the 127 x 127 tile n of
    11.INIX-668 (dither668.bin), the same n for each channel of a pixel. The dither was found on macOS app icons; mo-u65lcr: 234 405 grey and
    110 700 alpha samples of actool 25098's image sets on five platforms are equal."""
    if ch < 3: return bytearray(map(_BY257.__getitem__, map((128).__add__, vals)))
    if not _DITHER: _DITHER.append(zlib.decompress(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dither668.bin"), "rb").read()))
    out = bytearray(w * h * ch); rows = [(_DITHER[0][y * 127:y * 127 + 127] * (w // 127 + 1))[:w] for y in range(min(h, 127))]
    for y in range(h):
        a, b = y * w * ch, (y + 1) * w * ch
        for c in range(ch): out[a + c:b:ch] = bytes(map(_BY257.__getitem__, map(operator.add, vals[a + c:b:ch], rows[y % 127])))
    return out

_ROUND = bytes((v + 128) // 257 for v in range(65536))
LUMA = .2225, .7169, .0606  # the weights of the luminance: sRGB seen under D50, as in a colour profile
LIGHT = []  # (linear light of a byte in 4096ths, the 4096ths of the sRGB curve of such a value): how actool converts between colour and grey
def light():
    if not LIGHT:
        near = lambda x: math.floor(x + .5); lin = lambda x: x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4; enc = lambda x: x * 12.92 if x <= .0031308 else 1.055 * x ** (1 / 2.4) - .055
        LIGHT.extend(([near(lin(v / 255) * 4096) for v in range(256)], [near(enc(v / 4096) * 4096) for v in range(4097)]))
    return LIGHT

def deep_grey(vals, ch, out):
    """A 16-bit colour PNG counts as grey when the visible pixels have equal channels after rounding to 8 bits (24 of 24 pictures, mo-u65lcr). Its 8-bit pixels (out, dithered) then become their luminance, taken in linear light
    of 12 bits (126 of 126 pairs). Returns whether it is one."""
    r, g, b = (map(_ROUND.__getitem__, vals[c::ch]) for c in range(3)); seen = map(_ROUND.__getitem__, vals[3::ch]) if ch == 4 else repeat(1)
    if not all(x == y == z or not a for x, y, z, a in zip(r, g, b, seen)): return False
    lin, enc = light(); got = {}
    for i in range(0, len(out), ch):
        c = bytes(out[i:i + 3])
        if c[0] == c[1] == c[2]: continue
        if c not in got: got[c] = bytes((math.floor(enc[math.floor(sum(a * lin[v] for a, v in zip(LUMA, c)) + .5)] / 4096 * 255 + .5),)) * 3
        out[i:i + 3] = got[c]
    return True

def png_decode(data, path="png"):
    """Grey, grey+alpha, RGB and RGBA of 8 or 16 bits and 8-bit palettes, not interlaced -> (width, height, RGBA bytes)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n": raise CarError(path, "not a PNG file")
    p, idat, hdr, plte, trns = 8, b"", None, b"", b""
    while p + 8 <= len(data):
        n, t = struct.unpack(">I4s", data[p:p + 8]); body = data[p + 8:p + 8 + n]
        if t == b"IHDR": hdr = struct.unpack(">IIBBBBB", body)
        elif t == b"IDAT": idat += body
        elif t == b"PLTE": plte = body
        elif t == b"tRNS": trns = body
        p += 12 + n
    if not hdr or not idat: raise CarError(path, "PNG has no IHDR or IDAT")
    w, h, depth, ctype, _, _, inter = hdr
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if depth not in (8, 16) or ch is None or inter or depth == 16 and ctype == 3: raise CarError(path, f"unsupported PNG (bit depth {depth}, colour type {ctype}, interlace {inter}); grey, RGB, RGBA of 8 or 16 bits and 8-bit palettes only")
    if w <= 0 or h <= 0 or w * h > MAX_PIXELS: raise CarError(path, f"PNG dimensions {w}x{h} exceed pixel limit")
    if ctype == 3 and not plte: raise CarError(path, "palette PNG without PLTE")
    bpp = ch * depth // 8; stride = w * bpp; need = h * (stride + 1)
    raw = zlib_decompress(idat, need, path)
    if len(raw) != need: raise CarError(path, "PNG data has the wrong length")
    out, prev = bytearray(), bytearray(stride)
    for y in range(h):  # 13.INIX-630: whole-row forms of the filters (the same bytes as the per byte loop: sums mod 256, Paeth from the bytes already unfiltered)
        f = raw[y * (stride + 1)]; row = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        if f == 1:
            for c in range(bpp): row[c::bpp] = bytes(map((255).__and__, accumulate(row[c::bpp])))
        elif f == 2: row = bytearray(map(_MOD256.__getitem__, map(operator.add, row, prev)))
        elif f == 3:
            for i in range(stride): row[i] = (row[i] + ((row[i - bpp] if i >= bpp else 0) + prev[i]) // 2) & 255
        elif f == 4:
            for i in range(stride):
                b = prev[i]
                if i >= bpp: a, c = row[i - bpp], prev[i - bpp]
                else: a = c = 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif f != 0: raise CarError(path, f"PNG filter {f}")
        out += row; prev = row
    if trns and ctype != 3: raise CarError(path, "tRNS in a PNG without a palette is not compared with actool")
    deep = None
    if depth == 16:
        deep = struct.unpack(f">{w * h * ch}H", out), ch; out = reduce16(deep[0], w, h, ch)
        if ch > 2: deep_grey(*deep, out)
    rgba = bytearray()
    if ctype == 3:  # 4.INIX-608: palette PNGs, with tRNS alpha (NukeDemo's logo, examples/asset-fixtures-608 i05, i07)
        lut = [plte[k * 3:k * 3 + 3] + bytes((trns[k] if k < len(trns) else 255,)) for k in range(len(plte) // 3)]
        try: rgba = bytearray(b"".join(lut[v] for v in out))
        except IndexError: raise CarError(path, "palette index outside PLTE")
    if ctype == 6: rgba = out
    elif ctype != 3:  # grey, grey and alpha, RGB: spread into RGBA, alpha 255 unless the PNG has it
        rgba = bytearray(4 * w * h); n = w * h
        for c in range(3): rgba[c::4] = out[c::ch] if ch == 3 else out[0::ch]
        rgba[3::4] = out[1::2] if ch == 2 else b"\xff" * n
    out = Rgba(rgba); out.gray = ctype in (0, 4); out.deep = deep; out.alpha = ctype in (4, 6) or bool(trns)  # alpha: the PNG has an alpha channel (4.INIX-509: it decides the opaque bit of a colour layer image)
    return w, h, out

# ---- bitmap payloads ----
def lzfse_stored(data):
    """A valid LZFSE stream made of one uncompressed block ('bvx-'): the format allows it."""
    return b"bvx-" + struct.pack("<I", len(data)) + data + b"bvx$"

lzvn_encode = lzfse.lzvn_encode  # a port of Apple's encoder: actool's index planes under 4096 bytes equal it byte for byte (7.INIX-445)

def lzfse_pack(data):
    """LZFSE stream for data, as Apple's encoder chooses the block kind: from 4096 bytes on 'bvx2' blocks (LZ matches with FSE-coded symbols, lzfse.py), also when they are larger than the data (mo-u65lcr: 26 blocks
    are up to 82 bytes larger, and no capture has a stored block of that size); below that one LZVN block ('bvxn'), or a stored block ('bvx-') when LZVN does not make it smaller."""
    if len(data) >= 4096: return lzfse.encode(data, True)
    if len(data) >= 8:
        z = lzvn_encode(data)
        if len(z) + 12 < len(data) + 8: return b"bvxn" + struct.pack("<II", len(data), len(z)) + z + b"bvx$"
    return lzfse_stored(data)

_PREMUL = bytes((v * a + 127) // 255 for a in range(256) for v in range(256))  # index a << 8 | v

def premul_rows(rgba, w, h):
    """Premultiplied BGRA rows (top row first, w * 4 bytes each), as actool stores them."""
    rows = []
    for y in range(h):  # 13.INIX-630: whole-row form, the same bytes as per pixel (alpha 255 leaves the value, (v * 255 + 127) // 255 == v)
        src = rgba[y * w * 4:(y + 1) * w * 4]; row = bytearray(4 * w); al = src[3::4]; row[3::4] = al
        if al.count(255) == w: row[0::4], row[1::4], row[2::4] = src[2::4], src[1::4], src[0::4]
        else:
            ai = [a << 8 for a in al]
            for c, o in ((2, 0), (1, 1), (0, 2)): row[o::4] = bytes(map(_PREMUL.__getitem__, map(operator.or_, ai, src[c::4])))
        rows.append(bytes(row))
    return rows

def pixels_bgra(rgba, w, h):
    """Premultiplied BGRA rows padded to a multiple of 32 bytes, as actool stores them."""
    stride = (w * 4 + 31) // 32 * 32
    return b"".join(r + bytes(stride - len(r)) for r in premul_rows(rgba, w, h)), stride

def bsd_qsort(a, key, lo=0, n=None):
    """In place, the libc qsort of macOS 26 on a[lo:lo+n] by key: unstable, so entries of equal key come out in the order this algorithm leaves them (7.INIX-470: the palette tie order of actool;
    7.INIX-493: ported from the instructions of qsort in the dyld cache of the public Cirrus image and equal to the real qsort, run under INIX-596's Darwin runner, in 1242 of 1242 random arrays of 2 to 1000
    entries with ties). FreeBSD's Bentley-McIlroy quicksort (insertion sort below 8 entries, median of three, of nine above 40), and when a partition pass moved nothing a bounded insertion sort of
    the whole range (n // 4 + 1 swaps, then it gives up and the partitions are sorted as usual). shortcut: no heapsort fallback after the depth limit of 2 * log2(n) - 2 partitions (adversarial input only)."""
    n = len(a) - lo if n is None else n
    c = lambda i, j: (key(a[i]) > key(a[j])) - (key(a[i]) < key(a[j]))
    def sw(i, j): a[i], a[j] = a[j], a[i]
    def med3(x, y, z): return (y if c(y, z) < 0 else z if c(x, z) < 0 else x) if c(x, y) < 0 else (y if c(y, z) > 0 else x if c(x, z) < 0 else z)
    def ins(lo, n, limit):
        moves = 0
        for pm in range(lo + 1, lo + n):
            pl = pm
            while pl > lo and c(pl - 1, pl) > 0:
                sw(pl, pl - 1); pl -= 1
                if limit:
                    if moves >= limit: return False
                    moves += 1
        return True
    while True:
        if n < 8: ins(lo, n, 0); return
        pm = lo + n // 2; pl, pn = lo, lo + n - 1
        if n > 40: d = n // 8; pl = med3(pl, pl + d, pl + 2 * d); pm = med3(pm - d, pm, pm + d); pn = med3(pn - 2 * d, pn - d, pn)
        sw(lo, med3(pl, pm, pn)); pa = pb = lo + 1; pc = pd = lo + n - 1; moved = False
        while True:
            while pb <= pc and (r := c(pb, lo)) <= 0:
                if r == 0: moved = True; sw(pa, pb); pa += 1
                pb += 1
            while pb <= pc and (r := c(pc, lo)) >= 0:
                if r == 0: moved = True; sw(pc, pd); pd -= 1
                pc -= 1
            if pb > pc: break
            sw(pb, pc); moved = True; pb += 1; pc -= 1
        end = lo + n; r = min(pa - lo, pb - pa)
        for k in range(r): sw(lo + k, pb - r + k)
        r = min(pd - pc, end - pd - 1)
        for k in range(r): sw(pb + k, end - r + k)
        if not moved and ins(lo, n, n // 4 + 1): return
        l, rr = pb - pa, pd - pc
        if l > 1: bsd_qsort(a, key, lo, l)
        if rr > 1: lo, n = end - rr, rr
        else: return

def deepmap2(rows, w, h, opaque=None):
    """The MLEC bytes (compression type 11) of premultiplied BGRA rows (w * 4 bytes each, top row first), or None when there are more than 256 distinct pixels.
    Layout, read from the actool 24127 cars (49 payloads in examples/asset-oracle): 'dmp2', then 4 1 10 4 (channels, ?, ?, channels), width, height (u16), the palette (u16 count, u16 4,
    BGRA entries), the u32 length of the index plane stream and the stream. The index plane has one byte per pixel with no row padding; planes under 4096 bytes are a raw LZVN op
    stream, larger ones an LZFSE stream ('bvx2' ... 'bvx$'). Palette order (7.INIX-445, 470): the values ascending, then sorted by the XOR of the four bytes of the BGRA value (a hash slot) with the unstable libc qsort (bsd_qsort), which fixes the order of entries of the same slot: 47 of 48 distinct palettes of the oracle cars. The MLEC version word is 2 for
    opaque bitmaps (every palette entry has alpha 255, or the atlas class says so) and 0 otherwise. shortcut: only the palette form; actool also writes a second form for images with many colours (v149-lab 'layer.png'), kept on the LZFSE path."""
    vals = [struct.unpack(f"<{w}I", r) for r in rows]; cnt = Counter(v for r in vals for v in r)
    if len(cnt) > 256: return None
    return _palette_dm2(vals, cnt, w, h, 4, b"", all(v >> 24 == 255 for v in cnt) if opaque is None else opaque)

def _palette_dm2(vals, colours, w, h, channels, front, opaque):
    pal = sorted(colours); bsd_qsort(pal, lambda v: v & 255 ^ v >> 8 & 255 ^ v >> 16 & 255 ^ v >> 24); ix = {v: i for i, v in enumerate(pal)}
    plane = front + b"".join(bytes(map(ix.__getitem__, r)) for r in vals)
    z = lzvn_encode(plane) if len(plane) < 4096 else lzfse.encode(plane)
    body = b"dmp2" + bytes((4, 1, 10, 4)) + struct.pack("<HHHH", w, h, len(pal), channels) + b"".join(struct.pack("<I", v) for v in pal) + struct.pack("<I", len(z)) + z
    return b"MLEC" + struct.pack("<III", 2 if opaque else 0, 11, 16 + len(body)) + struct.pack("<IIII", 1, 4, len(body), 0) + body

def deepmap2_split(rows, w, h, opaque):
    """The second palette form (mo-u65lcr): u16 3 in place of 4, palette entries without alpha, and the alpha plane before the index plane in the stream. Of small pictures that are not opaque it is often the smallest one,
    because the two planes reach the 4096 bytes from which the stream is LZFSE (5 flat squares of 48 px on iOS and tvOS). None for more than 256 colours."""
    vals = [[v & 0xFFFFFF for v in struct.unpack(f"<{w}I", r)] for r in rows]; colours = {v for r in vals for v in r}
    return _palette_dm2(vals, colours, w, h, 3, b"".join(r[3::4] for r in rows), opaque) if len(colours) <= 256 else None

DM2_COLOUR_LEAST = .0047
BAND_BYTES = colourdm2.BAND_BYTES
CHUNK_PIXELS = 1 << 20  # 7.INIX-473: actool cuts an image of more pixels into chunks of whole rows, CHUNK_PIXELS // w of them (1920, 2320, 3840 and 4640 px wide in the tvOS probes)

def mlec_chunks(parts, opaque):
    """MLEC version word 2 * opaque + 1, type 11, the chunk count, then per chunk `KCBC`, 0, 0, its rows, the length and the record (`1 channels len 0` and the dmp2 body) of an unchunked image. parts: [(rows, unchunked MLEC bytes)]."""
    return b"MLEC" + struct.pack("<III", 2 * opaque + 1, 11, len(parts)) + b"".join(b"KCBC" + struct.pack("<IIII", 0, 0, n, len(m) - 16) + m[16:] for n, m in parts)

def chunk_runs(w, h):
    cr = CHUNK_PIXELS // w
    return [(y, min(cr, h - y)) for y in range(0, h, cr)] if h > cr else None

def raw_dm2(rows, w, h, opaque):
    """deepmap2 `3 1 10 4`: the BGRA rows as they are (w * 4 bytes, no padding) in one LZVN (under 4096 bytes) or LZFSE stream. Read from actool's cars (tvOS flattened sheets, 40 px images, uniform images)."""
    raw = b"".join(rows); bh, parts = BAND_BYTES // (4 * w), []  # 7.INIX-473: bands of 2 MiB of pixels, each its own stream (the first band names w and its height; 1280 x 768 is two bands of 409 and 359 rows)
    for y in range(0, h, bh):
        z = lzvn_encode(raw[y * 4 * w:(y + bh) * 4 * w]) if min(bh, h - y) * 4 * w < 4096 else lzfse.encode(raw[y * 4 * w:(y + bh) * 4 * w])
        parts.append((struct.pack("<HHI", w, min(bh, h), len(z)) if y == 0 else struct.pack("<I", len(z))) + z)
    body = b"dmp2" + bytes((3, 1, 10, 4)) + b"".join(parts)
    return b"MLEC" + struct.pack("<III", 2 if opaque else 0, 11, 16 + len(body)) + struct.pack("<IIII", 1, 4, len(body), 0) + body

def plain_dm2(raw, w, h, opaque, ch=4):
    """deepmap2 `1 1 10 ch` (mo-u65lcr): the pixels as they are, without a stream."""
    return _dm2_mlec(b"dmp2" + bytes((1, 1, 10, ch)) + struct.pack("<HH", w, h) + raw, opaque, ch)

def fits_dm2(m, room):
    """Whether actool can write the deepmap2 payload m into the room (in bytes) that the plain form takes. It gives up a form whose LZVN stream does not fit with the reserve of the public LZFSE source (lzvn_encode_base.c:
    8 bytes for the end of the stream, 10 more for a run of literals and 8 for a match), even if the finished form is smaller. Read from 235 images of 1 to 16 pixels (mo-u65lcr); no other room gives all of them."""
    body = m[32:]; at = 20 + 4 * struct.unpack("<H", body[12:14])[0] if body[4] == 4 else 16; size, = struct.unpack("<I", body[at - 4:at]); z = body[at:]
    if len(body) > room or size != len(z) or z[:3] == b"bvx": return len(body) <= room  # LZFSE, or more than one band: only its size counts
    p, end = 0, room - at - 8
    if len(z) + 1 < end: return True  # the reserve of every step lies inside the stream: a run of literals wants one byte more than the end of the stream has
    while (op := z[p]) != 6:
        if op >> 4 == 14: n = op & 15 or z[p + 1] + 16; need, step = n + 10, n + (1 if op & 15 else 2)
        elif op >> 4 == 15: need = step = 1 if op & 15 else 2
        else: need, step = 8, 3 + (op >> 3 & 3) if op >> 5 == 5 else {7: 3, 6: 1}.get(op & 7, 2) + (op >> 6)
        if p + need >= end: return False
        p += step
    return True

def smallest_dm2(pix, rows, w, h, stride, opaque):
    """7.INIX-440/445: actool builds up to five deepmap2 forms of an image and keeps the smallest that it can write (fits_dm2): the plain pixels `1 1 10 4`, the two palette forms `4 1 10 4` up to 256 colours, the raw BGRA
    pixels `3 1 10 4` and the lossy colour form `2 1 10 4` (colourdm2.py). A tie goes to the later form in that order (lz-u10x9, lz-step; no tie of the split palette form was seen). The colour form takes 5 s per megapixel in
    Python; an image without any change has 4790 to 5150 bytes per megapixel in it, so it is only built when the others are larger than that."""
    cands = [c for c in (plain_dm2(b"".join(rows), w, h, opaque), deepmap2_split(rows, w, h, opaque), deepmap2(rows, w, h, opaque), raw_dm2(rows, w, h, opaque)) if c]; room = 12 + 4 * w * h
    if w * h <= 200000 or min(map(len, cands)) > w * h * DM2_COLOUR_LEAST:
        c = colourdm2.mlec_colour(pix, h, w, stride, opaque)
        if c: cands.append(c)
    return min((c for c in reversed(cands) if c is cands[0] or fits_dm2(c, room)), key=len)

def mlec(pix, h, w=0, stride=0, opaque=None, palette=False, ways=None, chunk_px=None, px=4):
    """The pixel data of a bitmap rendition. With palette set (actool does that for image set and vector content, flags other than 0; app icons stay LZFSE) and the width and row stride
    it is one of the deepmap2 forms, whatever its size (mo-u65lcr: images from 1 x 1 pixel). An app icon or a sheet of icons of less than 4096 bytes is stored as raw rows or as row runs, whatever is smaller
    (mo-u65lcr: 24 of 24 bitmaps of 16 to 44 pixels in all captures). px: the bytes of a pixel, 0 for a 16-bit icon, which has the LZFSE form at every size (nq-deep*).
    The MLEC version word: bit 1 (value 2) marks opaque pixels, bit 0 (value 1) the chunked LZFSE form; actool's cars hold 2 and 3 for opaque icons and 0 and 2 for deepmap2, and CoreUI
    (macOS runner, 4.INIX-234) drops the alpha channel of a bitmap whose word has bit 1 set, so a translucent bitmap gets 0 or 1. opaque: None works it out from the rows; without a width every pixel counts as opaque."""
    if opaque is None: opaque = not w or all(pix[y * stride + 3:y * stride + 4 * w:4].count(255) == w for y in range(h))
    if palette and w:
        rows = [pix[y * stride:y * stride + 4 * w] for y in range(h)]
        # an image of more than CHUNK_PIXELS pixels: every chunk has the form that is the smallest for it (mo-u65lcr: 18 of 18 chunked images; a sheet of 1526 x 1536 pixels has chunks of two forms)
        if runs := chunk_runs(w, h): return mlec_chunks([(n, smallest_dm2(pix[y * stride:(y + n) * stride], rows[y:y + n], w, n, stride, opaque)) for y, n in runs], opaque)
        return smallest_dm2(pix, rows, w, h, stride, opaque)
    if w and px and len(pix) < 4096: return min(b"MLEC" + struct.pack("<III", 2 * opaque, 0, len(pix)) + pix, mlec_rowrun(pix, h, w, stride, px, opaque), key=len)
    if len(pix) <= 256: return b"MLEC" + struct.pack("<III", 0, 0, len(pix)) + pix
    # a bitmap is cut from 4096 pixels on, whatever its format is (mo-u65lcr: 327 sizes of icons and icon sheets in all captures); without a width, and in the old watchOS writer, the limit is in bytes
    if (w * h < CUT_PIXELS if chunk_px or w and SMALL_CHUNK else len(pix) < (16384 if SMALL_CHUNK else 16385)): z = lzfse_pack(pix); return b"MLEC" + struct.pack("<III", 2 * opaque, 4, len(z)) + z
    ways = ways or (cut_parts(len(pix)) if SMALL_CHUNK else CHUNK_WAYS)
    # Xcode 27 cuts the LZFSE bitmaps of watchOS in thirds (1024 px: 341 + 341 + 341 + 1 rows, Xcode 26.0: 512 + 512)
    rows, bpr, chunks = max(h // ways, 1), len(pix) // h, []  # ways: 2 for bitmaps, 3 for flattened images (7.INIX-473: layout 0 renditions of 400 x 240 to 1400 x 800 in 6 of 6 oracle payloads); the remainder rows are a last chunk
    for y in range(0, h, rows):
        n = min(rows, h - y); z = lzfse_pack(pix[y * bpr:(y + n) * bpr]); chunks.append(struct.pack("<IIII", 0, 0, n, len(z)) + z)
    return b"MLEC" + struct.pack("<III", 2 * opaque + 1, 4, len(chunks)) + b"KCBC" + b"KCBC".join(chunks)

def mlec_rowrun(pix, h, w, stride, px=4, opaque=True):
    """MLEC type 1, the row-run form of tiny flattened tvOS images (7.INIX-445, 42 of 42 probe payloads) and of small app icons (mo-u65lcr): the version word (2 opaque, 0 not), then u32 4 (3 for grey and alpha), w, h, one u32 offset per
    row (from the start of the data; a row equal to the row above shares its offset) and per distinct row the ops: u32 0x80000000 | n and one pixel for a run of n equal pixels, u32 n and n pixels for the others. A run is one
    when it saves bytes against a literal: from 4 pixels of 4 bytes, from 6 pixels of 2 bytes. px: the bytes of a pixel."""
    offs, recs, prev, pos = [], [], None, 12 + 4 * h
    for y in range(h):
        line = pix[y * stride:y * stride + px * w]
        if line == prev: offs.append(offs[-1]); continue
        prev = line; r = [line[i:i + px] for i in range(0, px * w, px)]; offs.append(pos); out, lit, i = [], [], 0
        while i < w:
            j = i
            while j < w and r[j] == r[i]: j += 1
            if (j - i - 1) * px > 8:
                if lit: out += [struct.pack("<I", len(lit))] + lit; lit = []
                out += [struct.pack("<I", 0x80000000 | j - i), r[i]]
            else: lit += r[i:j]
            i = j
        if lit: out += [struct.pack("<I", len(lit))] + lit
        recs += out; pos += sum(map(len, out))
    body = struct.pack(f"<{3 + h}I", 4 if px == 4 else 3, w, h, *offs) + b"".join(recs)
    return b"MLEC" + struct.pack("<III", 2 * opaque, 1, len(body)) + body

def mlec_flat(pix, h, w, stride):
    """The pixel data of a ZZZZFlattenedImage. Under 4096 pixel bytes the smaller of raw pixels (type 0) and the row-run form (type 1), as in the probes (1x1 to 32x16 images of one colour, bands, noise, gradients);
    from 64x38 (9728 bytes) the LZFSE forms of mlec. shortcut: the switch lies between 3600 and 9728 bytes; 4096 is guessed."""
    if w * h * 4 >= 4096: return mlec(pix, h, ways=3)
    # the tiny forms hold opaque pixels: the colour stays premultiplied and alpha is 255 (a half transparent layer gives 142d76ff, a clear one 000000ff); the canvas size images of the LZFSE forms keep their alpha
    pix = bytearray(pix)
    for y in range(h): pix[y * stride + 3:y * stride + 4 * w:4] = b"\xff" * w
    pix = bytes(pix); opaque = True
    return min(mlec_rowrun(pix, h, w, stride), b"MLEC" + struct.pack("<III", 2 * opaque, 0, len(pix)) + pix, key=len)

def csi_pixels(c):
    """(width, height, rows) of a bitmap rendition (layout 12 or 1004, pixel format BGRA) written by mlec here or by actool: premultiplied BGRA rows of width * 4 bytes, top row first.
    Reads MLEC data types 0 (raw), 4 (LZFSE, chunked or not) and 11 (deepmap2 with a BGRA palette). Raises ValueError for anything else or damaged data."""
    w, h = struct.unpack("<II", c[12:20]); tl, = struct.unpack("<I", c[168:172]); d = c[184 + tl:]
    if d[:4] != b"MLEC": raise ValueError("no MLEC data")
    try: return _pixels(c, d, w, h)
    except (IndexError, struct.error, lzfse.LzfseError) as e: raise ValueError(f"damaged bitmap data: {e}")

def _dm2_rows(body, w, h):
    """Premultiplied BGRA rows of a colour `dmp2` body: palette form 4 1 10 4, raw form 3 1 10 4 (bands) or the lossy form 2 1 10 4 (7.INIX-473: decoded with the low bit of both chroma steps taken as 0, so the result
    is the pixel actool's own library would return up to that bit)."""
    if body[:4] != b"dmp2": raise ValueError("deepmap2 payload expected")
    if body[4:8] == bytes((3, 1, 10, 4)):
        w2, bh, sl = struct.unpack("<HHI", body[8:16]); p, pix = 16, b""
        while True:
            m = min(bh, h - len(pix) // (4 * w)) * 4 * w; z = body[p:p + sl]; pix += lzfse.lzvn_decode(z, m) if m < 4096 else lzfse.decode(z); p += sl
            if p >= len(body): break
            sl, = struct.unpack("<I", body[p:p + 4]); p += 4
        if w2 != w or len(pix) != 4 * w * h: raise ValueError("deepmap2 size does not match the rendition")
        return [pix[y * 4 * w:(y + 1) * 4 * w] for y in range(h)]
    if body[4:8] == bytes((2, 1, 10, 4)):
        out, (_, bh, sts) = [], colourdm2.band_streams(body)
        for st in sts:
            hb = min(bh, h - len(out))
            al, _, tri = colourdm2.stream_triples(st, w, hb)
            for a, row in zip((al[i * w:(i + 1) * w] for i in range(hb)), tri):
                r = bytearray()
                for av, (yy, s1, s2) in zip(a, row): t = yy - s2; rr = t - s1; r += bytes(((rr + 2 * s1) & 255, (t + 2 * s2) & 255, rr & 255, av))
                out.append(bytes(r))
        return out
    w2, h2, cnt = struct.unpack("<HHH", body[8:14]); q = 16 + 4 * cnt
    pal = [body[16 + 4 * i:20 + 4 * i] for i in range(cnt)]; sl, = struct.unpack("<I", body[q:q + 4]); z = body[q + 4:q + 4 + sl]
    plane = lzfse.lzvn_decode(z, w2 * h2) if w2 * h2 < 4096 else lzfse.decode(z)
    if (w2, h2) != (w, h) or len(plane) != w * h: raise ValueError("deepmap2 size does not match the rendition")
    return [b"".join(pal[i] for i in plane[y * w:(y + 1) * w]) for y in range(h)]

def _runs(u, w, h, px):
    """The rows of a bitmap in the row-run form (mlec_rowrun)."""
    if struct.unpack("<3I", u[:12]) != (4 if px == 4 else 3, w, h): raise ValueError("row-run header does not match the rendition")
    rows = []
    for q in struct.unpack(f"<{h}I", u[12:12 + 4 * h]):
        r = b""
        while len(r) < px * w:
            op, = struct.unpack("<I", u[q:q + 4]); n = op & 0x7FFFFFFF; one = op >> 31; q += 4; r += u[q:q + px] * n if one else u[q:q + px * n]; q += px if one else px * n
        if len(r) != px * w: raise ValueError("row-run row has the wrong length")
        rows.append(r)
    return rows

def _pixels(c, d, w, h):
    ver, typ, n = struct.unpack("<III", d[4:16]); stride = (w * 4 + 31) // 32 * 32
    if typ == 11 and d[16:20] == b"KCBC":  # chunked (7.INIX-473, mlec_chunks)
        q, rows = 16, []
        for _ in range(n): r_, ln = struct.unpack("<II", d[q + 12:q + 20]); rows += _dm2_rows(d[q + 36:q + 20 + ln], w, r_); q += 20 + ln
        return w, h, rows
    if typ == 11: return w, h, _dm2_rows(d[32:16 + n], w, h)
    if typ == 1: return w, h, _runs(d[16:16 + n], w, h, 4)
    if typ == 0: pix = d[16:16 + n]
    elif ver & 1 == 0 and ver < 4: pix = lzfse.decode(d[16:16 + n])  # bit 1 marks opaque pixels, see mlec
    elif ver in (1, 3):
        q, pix = 20, b""
        for _ in range(n): _, _, _, ln = struct.unpack("<IIII", d[q:q + 16]); pix += lzfse.decode(d[q + 16:q + 16 + ln]); q += 16 + ln + 4
    else: raise ValueError(f"MLEC version {ver} type {typ}")
    return w, h, [pix[y * stride:y * stride + 4 * w] for y in range(h)]

GA8 = b" 8AG"  # the pixel format word of grey and alpha bitmaps as it sits in the CSI header (reads GA8 backwards, like b"BGRA" for ARGB)

def is_gray(rgba):
    """True when every visible pixel has equal red, green and blue: actool then stores the bitmap as GA8 (7.INIX-238; the Middle layer of v149-lab is an RGBA PNG with grey pixels). Fully transparent pixels do not count."""
    return all(rgba[i] == rgba[i + 1] == rgba[i + 2] for i in range(0, len(rgba), 4) if rgba[i + 3])

def ga8_rows(rgba, w, h):
    """Premultiplied grey and alpha, interleaved, rows of w * 2 bytes without padding, top row first. Grey is rounded (g * a + 127) // 255: actool's GA8 differs from the floor of the BGRA path (v149-lab, 0 of 1048576 pixels differ)."""
    out = bytearray(w * h * 2)
    for i in range(w * h):
        g, a = rgba[4 * i], rgba[4 * i + 3]; out[2 * i] = (g * a + 127) // 255 if a != 255 else g; out[2 * i + 1] = a
    return bytes(out)

def ga8_dm2(raw, w, h):
    """The decoded stream of one band of actool's grey deepmap2 form 2 1 10 2 for interleaved GA8 rows (the alpha plane, h row mode bytes, the high bytes and the low bytes of the residual codes, zero padding
    to a multiple of 16): colourdm2.band_stream with one value per pixel (7.INIX-473; 4.INIX-415 read the first payloads, whose rows are zero (mode 0), repeats (3) or left residuals (2); the oracle cars also
    hold the modes 1 and 4 and high bytes)."""
    return colourdm2.band_stream([raw[y * w * 2:(y + 1) * w * 2] for y in range(h)], w, True)

def ga8_undm2(raw, w, h):
    """Inverse of ga8_dm2: interleaved GA8 rows. Raises ValueError for a stream that is not understood."""
    a, _, rows = colourdm2.stream_triples(raw, w, h, 1)
    return bytes(b_ for r, al in zip((v[0] & 255 for row in rows for v in row), a) for b_ in (r, al))

def mlec_ga8(raw, w, h, opaque, palette, sheet=False):
    """GA8 pixel data (ga8_rows). With palette (image set content, flags other than 0) actool writes deepmap2 in its grey form, measured in v149-lab and v311-a-four-classes: MLEC, the version word (2 opaque, 0 not), type 11,
    the length, `1 2 len 0`, then 'dmp2', the bytes 3 1 10 2, width and height (u16), the stream length and the stream (LZVN below 4096 bytes, else LZFSE) of the raw rows; no palette. Otherwise the plain LZFSE forms of mlec.
    sheet (4.INIX-415): the sheets of the opaque class (2.1.1) and the sheets without any grey (all grey bytes zero) are written in the second form (2 1 10 2, ga8_dm2) with or without palette, as in 5 of 5 oracle cases;
    the translucent grey sheet with grey (v311 2.0.1) and every member keep the first form. shortcut: that choice is read from 16 oracle payloads, not from actool's rule (its size order differs from ours)."""
    if sheet and (opaque or not any(raw[0::2])) and (dm := ga8_dm2(raw, w, h)): hdr, raw = (2, 1, 10, 2), dm
    elif not palette: return mlec(raw, h, w, 2 * w, opaque, False, px=2)
    else: return ga8_image(raw, w, h, opaque)
    z = lzvn_encode(raw) if len(raw) < 4096 else lzfse.encode(raw)
    return _dm2_mlec(b"dmp2" + bytes(hdr) + struct.pack("<HHI", w, h, len(z)) + z, opaque, 2)

def _dm2_mlec(body, opaque, ch):
    return b"MLEC" + struct.pack("<III", 2 if opaque else 0, 11, 16 + len(body)) + struct.pack("<IIII", 1, ch, len(body), 0) + body


def _ga8_body(raw, w, h):
    """The candidate `dmp2` bodies of one run of rows (7.INIX-473): the raw form 3 1 10 2 and, when every step fits a byte, the grey form 2 1 10 2 in bands of colourdm2.band_rows(w, 3) rows (the stream of each band is ga8_dm2 of its rows)."""
    z = lzvn_encode(raw) if len(raw) < 4096 else lzfse.encode(raw)
    out = {3: b"dmp2" + bytes((3, 1, 10, 2)) + struct.pack("<HHI", w, h, len(z)) + z}
    bh, parts = colourdm2.band_rows(w, 3), []
    for y in range(0, h, bh):
        n = min(bh, h - y); dm = ga8_dm2(raw[y * w * 2:(y + n) * w * 2], w, n)
        if dm is None: return out
        z = colourdm2.lzvn_or_lzfse(dm); parts.append((struct.pack("<HHI", w, min(h, bh), len(z)) if y == 0 else struct.pack("<I", len(z))) + z)
    out[2] = b"dmp2" + bytes((2, 1, 10, 2)) + b"".join(parts); return out

def ga8_image(raw, w, h, opaque):
    """The GA8 pixel data of an image set bitmap or stack layer (7.INIX-473): actool builds the raw and the grey deepmap2 form and keeps the smaller, a tie going to the grey one (7 of 7 ties, mo-u65lcr); an image of over CHUNK_PIXELS pixels is cut
    into chunks (mlec_chunks), the Top Shelf image of 1920 x 720 pixels into 2."""
    mk = lambda body: _dm2_mlec(body, opaque, 2)
    def least(raw, h): return min([m for _, b in sorted(_ga8_body(raw, w, h).items()) if fits_dm2(m := mk(b), 12 + 2 * w * h)] + [plain_dm2(raw, w, h, opaque, 2)], key=len)  # a tie goes to form 2
    if not (runs := chunk_runs(w, h)): return least(raw, h)
    return mlec_chunks([(n, least(raw[y * w * 2:(y + n) * w * 2], n)) for y, n in runs], opaque)

def _ga8_unbody(body, w, h):
    """The GA8 bytes of a `dmp2` body of the grey forms (3 1 10 2 raw, 2 1 10 2 in bands) for h rows."""
    if body[:4] != b"dmp2" or body[4:8] not in (bytes((3, 1, 10, 2)), bytes((2, 1, 10, 2))): raise ValueError("grey deepmap2 payload expected")
    two = body[4] == 2; w2, bh, sl = struct.unpack("<HHI", body[8:16]); p, out = 16, b""
    if w2 != w: raise ValueError("deepmap2 size does not match the rendition")
    while True:
        n = min(bh, h - len(out) // (2 * w)) if two else h; m = (w * n * 3 + n + 15) // 16 * 16 if two else w * n * 2
        z = body[p:p + sl]; r = lzfse.lzvn_decode(z, m) if m < 4096 else lzfse.decode(z); out += ga8_undm2(r, w, n) if two else r; p += sl
        if p >= len(body): return out
        sl, = struct.unpack("<I", body[p:p + 4]); p += 4

def ga8_bytes(c):
    """The interleaved grey and alpha bytes of a GA8 rendition (layout 12 or 1004) written by mlec_ga8 here or by actool, or ValueError."""
    w, h = struct.unpack("<II", c[12:20]); tl, = struct.unpack("<I", c[168:172]); d = c[184 + tl:]
    if d[:4] != b"MLEC": raise ValueError("no MLEC data")
    ver, typ, n = struct.unpack("<III", d[4:16])
    try:
        if typ == 11 and d[16:20] == b"KCBC":  # chunked (7.INIX-473, ga8_image)
            q, out = 16, b""
            for _ in range(n):
                rows, ln = struct.unpack("<II", d[q + 12:q + 20]); out += _ga8_unbody(d[q + 36:q + 20 + ln], w, rows); q += 20 + ln
            return out
        if typ == 11: return _ga8_unbody(d[32:16 + n], w, h)
        if typ == 1: return b"".join(_runs(d[16:16 + n], w, h, 2))
        return _plain(d, ver, typ, n)
    except (IndexError, struct.error, lzfse.LzfseError) as e: raise ValueError(f"damaged bitmap data: {e}")

def _plain(d, ver, typ, n):
    if typ == 0: return d[16:16 + n]
    if ver & 1 == 0 and ver < 4: return lzfse.decode(d[16:16 + n])
    q, pix = 20, b""
    for _ in range(n): _, _, _, ln = struct.unpack("<IIII", d[q:q + 16]); pix += lzfse.decode(d[q + 16:q + 16 + ln]); q += 16 + ln + 4
    return pix

def tlv(tag, body): return struct.pack("<II", tag, len(body)) + body

def csi(layout, name, flags, w, h, scale_pct, pixfmt, tlvs, data):
    hdr = bytearray(184); hdr[0:4] = b"ISTC"
    struct.pack_into("<IIIII4sII", hdr, 4, 1, flags, w, h, scale_pct, pixfmt, (2 if pixfmt == GA8 else 1) if pixfmt else 0, 0)  # colour space word 2 for GA8 (grey), 1 for the other bitmaps
    n = (name if layout in (1009, 1010) else file_spelling(name)).encode()[:127]  # a colour and an icon keep the name of their set as it is
    struct.pack_into("<HH", hdr, 36, layout, 0); hdr[40:40 + len(n)] = n
    struct.pack_into("<IIII", hdr, 168, len(tlvs), 1, 0, len(data))
    return bytes(hdr) + tlvs + data

MAC_ICON_GA8 = [False]  # 4.INIX-569 (c569 m_grey*, m_greya*, Xcode 26.0 and 27.0; set by maccar.py): the macOS actool stores the GA8 app icon renditions with the GA8 row stride and its icon sheets
# (no palette) with rows padded to 32 bytes, that stride in tlv 1007, in plain LZFSE chunked from 4096 pixels on (102 x 68: halves of 34 rows; 166 x 132: thirds of 44)


def bitmap_csi(name, flags, w, h, scale_pct, rgba, ga8=False, opaque=None):
    """Layout 12. ga8: grey and alpha (GA8) pixels as actool stores a grey bitmap; the stride in tlv 1007 is that of BGRA for a translucent image set image. opaque: the MLEC version word's opaque bit, None works it out from the pixels
    (7.INIX-445: actool clears it for every layer of an image stack above the Back layer, even when all its pixels are opaque)."""
    pix, stride = pixels_bgra(rgba, w, h)
    if ga8 and not flags: stride = (2 * w + 31) // 32 * 32  # an app icon, opaque or not (10.INIX-544; mo-u65lcr: the 60 lone grey icons of all captures)
    elif ga8 and rgba[3::4].count(255) == w * h: stride = (w + 31) // 32 * 32  # 7.INIX-473: a GA8 image of opaque pixels has the row stride of one byte per pixel (the G8 class of the sheets)
    t = (tlv(1001, struct.pack("<5I", 1, 0, 0, w, h)) + tlv(1003, struct.pack("<7I", 1, 0, 0, 0, 0, w, h)) + tlv(1004, struct.pack("<If", 0, 1.0))
         + tlv(1006, struct.pack("<I", getattr(rgba, "turn", 1))) + tlv(1007, struct.pack("<I", stride)))
    if ga8:
        raw = ga8_rows(rgba, w, h); full = rgba[3::4].count(255) == w * h if opaque is None else opaque
        if not flags: return csi(12, name, flags, w, h, scale_pct, GA8, t, mlec(b"".join(raw[y * 2 * w:(y + 1) * 2 * w].ljust(stride, b"\0") for y in range(h)), h, w, stride, full, px=2))  # the rows of an icon are padded (j-dleg-ios, 180 px)
        return csi(12, name, flags, w, h, scale_pct, GA8, t, mlec_ga8(raw, w, h, full, True))
    return csi(12, name, flags, w, h, scale_pct, b"BGRA", t, mlec(pix, h, w, stride, opaque, flags != 0))

def multisize_csi(name, entries):
    """Layout 1010: the sized icons of one idiom and subtype, as (width pt, height pt, dimension2 index)."""
    d = b"SISM" + struct.pack("<II", 1, len(entries)) + b"".join(struct.pack("<III", *e) for e in entries)
    return csi(1010, name, 0, 0, 0, 0, b"", tlv(1004, struct.pack("<II", 0, 0)) + tlv(1006, struct.pack("<I", 1)), d)

# ---- atlas packing (4.INIX-184, 4.INIX-383) ----
# Reversed from the actool 24127 cars in examples/asset-oracle (w141-*, watchos-whole, and the iOS, macOS and tvOS cars for the shared parts) and the probe cars of 4.INIX-233 and 4.INIX-383
# (workflow actool-oracle.yml, scopes atlas233 and atlas383); the evidence is in docs/research/inix-184-atlas.md, inix-233-atlas-limits.md and inix-383-atlas-cut.md.
# What was measured: member selection and the cut between sheets (below), the packer (a growing binary tree, see GrowPack), the 1 px edge bleed, the even sheet size, the dimension1 numbering
# and the 1003 / 1004 CSI layouts.
ATLAS_AREA = 18050      # px per scale step: a bitmap packs when w * h < ATLAS_AREA * scale (36099 px packs at 2x, 36100 does not; 18049 at 1x, 54149 at 3x); exactly that area only counts towards the two of a class, see pack_bitmaps
ATLAS_GAP = 2           # px around every member; the outer 1 px is the bleed

class GrowPack:
    """The growing packer of Jake Gordon's binpacking (a binary tree of free nodes whose root grows right or down), in actool's units: cells are (w + gap, h + gap), positions start at (gap, gap) with y measured
    from the bottom, the sheet is rounded down to even. add(w, h) places one member and returns ((x, y), grew); grew is True when the root had to grow."""
    class Node:
        __slots__ = ("x", "y", "w", "h", "used", "right", "down")
        def __init__(s, x, y, w, h): s.x, s.y, s.w, s.h, s.used, s.right, s.down = x, y, w, h, False, None, None
    def __init__(s, gap=ATLAS_GAP): s.gap, s.root, s.newest = gap, None, None   # newest: the free strip the last growth added
    def _find(s, n, w, h):  # depth first, right subtree before down subtree
        todo = [n]
        while todo:
            n = todo.pop()
            if n.used: todo += [n.down, n.right]
            elif w <= n.w and h <= n.h: return n
        return None
    def add(s, w, h):
        g, Node = s.gap, GrowPack.Node; w, h = w + g, h + g; grew = False
        if s.root is None: s.root = Node(0, 0, w, h)
        n = s._find(s.root, w, h)
        if n is None:
            grew, root = True, s.root
            can_down, can_right = w <= root.w, h <= root.h
            grow_right = can_right and root.h >= root.w + w; grow_down = can_down and root.w >= root.h + h
            r = Node(0, 0, 0, 0); r.used = True
            if grow_right or (not grow_down and can_right): r.w, r.h, r.down, r.right = root.w + w, root.h, root, Node(root.w, 0, w, root.h); s.newest = r.right
            else: r.w, r.h, r.down, r.right = root.w, root.h + h, Node(0, root.h, root.w, h), root; s.newest = r.down
            s.root = r; n = s._find(r, w, h)
            if n is None: raise CarError(".", f"cannot place a {w - g}x{h - g} member in the atlas")
        n.used = True; n.down = Node(n.x, n.y + h, n.w, n.h - h); n.right = Node(n.x + w, n.y, n.w - w, h)
        return (n.x + g, n.y + g), grew
    def size(s): return (s.root.w + s.gap) & ~1, (s.root.h + s.gap) & ~1
    def copy(s):
        def cp(n):
            if n is None: return None
            m = GrowPack.Node(n.x, n.y, n.w, n.h); m.used = n.used; m.down, m.right = cp(n.down), cp(n.right); return m
        t = GrowPack(s.gap); t.root = cp(s.root); return t

def grow_pack(sizes, gap=ATLAS_GAP):
    """Place (w, h) members, largest first as the caller sorts them. Returns (width, height, [(x, y)])."""
    p, out = GrowPack(gap), []
    for w, h in sizes: out.append(p.add(w, h)[0])
    return (*p.size(), out)

def atlas_partition(sizes, scale=2, limit=None):
    """Cut a size-sorted member list into atlases (4.INIX-383, 4.INIX-405). A sheet takes members until their pixel areas total ATLAS_AREA * scale; the first member always joins, and the member that finds the total reached starts the
    next sheet (a-many: 91 members of 20 px stay, 36400 >= 36100 from the 91st on; 36099 + 1 px = 36100 cuts the third member). Measured on watchOS, tvOS, iOS and visionOS bitmaps at 1x, 2x and 3x, solid and noise.
    When the member that reaches the total did not grow the sheet, more members join before the cut: 2 + the members placed in the strip of the last growth before it (the growth member itself included; all the members before it
    when the second member made the growth), and only all of them or none (fewer members left: none; a growth by one of them breaks the block). 1004 catalogues of 4.INIX-383 and 4.INIX-405 fit, random ones included."""
    limit, parts, i, n = limit or ATLAS_AREA * scale, [], 0, len(sizes)
    while i < n:
        pack, total, j, last, strip, before, grew = GrowPack(), 0, i, 0, 0, 0, False
        while j < n and (j == i or total < limit):
            before = strip; (x, y), grew = pack.add(*sizes[j]); total += sizes[j][0] * sizes[j][1]
            if grew: last, strip = j - i, 1
            elif pack.newest is None or (x - pack.gap >= pack.newest.x and y - pack.gap >= pack.newest.y): strip += 1
            j += 1
        k = j - i
        if j < n and not grew:
            e = (k - 1 if last < 2 else before) + 2
            if n - j >= e:
                trial = pack.copy()
                if not any(trial.add(*sizes[j + t])[1] for t in range(e - 1)): j += e
        parts.append(list(range(i, j))); i = j
    return parts

def atlas_name(scale, opaque, gray=False): return f"ZZZZPackedAsset-{scale}.{int(opaque)}.{int(gray)}-gamut0"  # opaque: every member pixel has alpha 255; gray: grey source PNG (GA8 is 2.0.1, G8 is 2.1.1)

def atlas_pixels(width, height, placed):
    """Premultiplied BGRA sheet (rows padded to 32 bytes, top row first) for placed = [(x, y, w, h, rgba)] with y from the bottom; each member gets a 1 px copy of its edge pixels around it."""
    stride = (width * 4 + 31) // 32 * 32; buf = bytearray(stride * height)
    for x, y, w, h, rgba in placed:
        rows = [r[:4] + r + r[-4:] for r in premul_rows(rgba, w, h)]; rows = [rows[0]] + rows + [rows[-1]]
        top = height - (y + h) - 1
        for i, r in enumerate(rows): o = (top + i) * stride + (x - 1) * 4; buf[o:o + len(r)] = r
    return bytes(buf), stride

def klni(x, y, w, h, key, layout=12):
    """The tlv 1010 body of a packed member: where it sits on the sheet and the key of the ZZZZPackedAsset rendition (attribute, value pairs for the non-zero attributes, in attribute order)."""
    order = (lambda t: (t[0] == 7, t[0])) if FORM[0] == "608" else None  # 4.INIX-608: the appearance comes last (the dark members of m01-maccy: 1, 2, 12, 7); 5.INIX-560: attribute order
    pairs = b"".join(struct.pack("<HH", a, v) for a, v in sorted(key.items(), key=order) if v) + bytes(4)
    return b"KLNI" + struct.pack("<5I", 0, x, y, w, h) + struct.pack("<HHH", layout, len(pairs), 0) + pairs  # layout: that of the bitmap the member stands for (21 for a sliced image)

def member_csi(name, flags, w, h, scale_pct, x, y, key, pixfmt=b"BGRA", slices=None, turn=1):
    """Layout 1003: a bitmap that lives on an atlas; no pixel data of its own. slices: the tlv 1001 body of a sliced image (slicing_csi)."""
    t = (tlv(1001, slices or struct.pack("<5I", 1, 0, 0, w, h)) + tlv(1003, struct.pack("<7I", 1, 0, 0, 0, 0, w, h)) + tlv(1010, klni(x, y, w, h, key, 21 if slices else 12))
         + tlv(1004, struct.pack("<If", 0, 1.0)) + tlv(1006, struct.pack("<I", turn)))
    return csi(1003, name, flags, w, h, scale_pct, pixfmt, t, b"")

def atlas_pixels_ga8(width, height, placed, opaque=False, stride=None):
    """The sheet of atlas_pixels as GA8 (ga8_rows, unpadded rows) for the grey classes 2.0.1 and, with opaque (4.INIX-415), 2.1.1, whose alpha is 255 everywhere, bleed and ground included."""
    st = stride or width * 2  # stride (MAC_ICON_GA8): rows padded to it, the padding zero
    buf = bytearray(b"\0\xff" * (st // 2 * height) if opaque else st * height)
    if opaque and st != width * 2:
        for r in range(height): buf[r * st + width * 2:(r + 1) * st] = bytes(st - width * 2)
    for x, y, w, h, rgba in placed:
        g = ga8_rows(rgba, w, h); rows = [g[r * w * 2:(r + 1) * w * 2] for r in range(h)]; rows = [r[:2] + r + r[-2:] for r in rows]; rows = [rows[0]] + rows + [rows[-1]]
        top = height - (y + h) - 1
        for i, r in enumerate(rows): o = (top + i) * st + (x - 1) * 2; buf[o:o + len(r)] = r
    return bytes(buf)

def atlas_csi(name, width, height, scale_pct, pix, stride, palette=True, ga8=False):
    """Layout 1004: the sheet. palette: deepmap2 when it has at most 256 colours; actool does that when any member is an image set or vector bitmap (flags other than 0), not for sheets of app icons only."""
    if ga8 and MAC_ICON_GA8[0] and not palette:
        t = tlv(1001, struct.pack("<5I", 1, 0, 0, 0, 0)) + tlv(1004, struct.pack("<If", 0, 1.0)) + tlv(1006, struct.pack("<I", 1)) + tlv(1007, struct.pack("<I", stride))
        return csi(1004, name, 0, width, height, scale_pct, GA8, t, mlec(pix, height, width, stride, name.split("-")[1].split(".")[1] == "1", False, 2 if cut_parts(len(pix)) == 2 else None, chunk_px=True, px=2))
    if ga8 and name.split("-")[1][1:] == ".1.1": stride = (width + 31) // 32 * 32  # the G8 class: the row stride of one byte per pixel (tvos 120 px: 128, v311 66 px: 96)
    t = tlv(1001, struct.pack("<5I", 1, 0, 0, 0, 0)) + tlv(1004, struct.pack("<If", 0, 1.0)) + tlv(1006, struct.pack("<I", 1)) + tlv(1007, struct.pack("<I", stride))
    if ga8: return csi(1004, name, 0, width, height, scale_pct, GA8, t, mlec_ga8(pix, width, height, name.split("-")[1].split(".")[1] == "1", palette, True))  # ga8: pix is atlas_pixels_ga8 (classes 2.0.1 and 2.1.1)
    return csi(1004, name, 0, width, height, scale_pct, b"BGRA", t, mlec(pix, height, width, stride, name.split("-")[1].split(".")[1] == "1", palette))  # name ZZZZPackedAsset-S.O.G-gamut0: O is 1 for an opaque class

def pack_bitmaps(items):
    """items: [(sort key, name, flags, w, h, scale, rgba, atlas key)] with atlas key = (appearance, localization, scale, idiom, subtype) and the sort key the rendition key without dimension1,
    for the bitmaps that share one scale, idiom and subtype (the caller groups by that). Returns ({item index: (dimension1, x, y)}, [(dimension1, name, width, height, scale, pix, stride, palette)]), palette being True when a member has flags other than 0.
    Members: only bitmaps under ATLAS_AREA * scale pixels, and only when at least two of one class qualify. The classes (opaque, gray) take dimension1 in order translucent RGBA 2.0.0, translucent GA8 2.0.1, opaque RGB 2.1.0, opaque G8 2.1.1, then by atlas.
    Order inside a class: largest area first, ties by the rendition key."""
    classes = {}
    for i, it in enumerate(items):
        w, h, rgba = it[3], it[4], it[6]
        if w * h <= ATLAS_AREA * it[5]: classes.setdefault((rgba[3::4].count(255) == w * h and not getattr(rgba, "layer", False), getattr(rgba, 'gray', False)), []).append(i)
    placed, sheets, dim1 = {}, [], 0
    for opaque, gray in sorted(classes):
        idx = sorted(classes[opaque, gray], key=lambda i: (-items[i][3] * items[i][4], items[i][0]))
        if len(idx) < 2: continue
        scale = items[idx[0]][5]; small = [i for i in idx if items[i][3] * items[i][4] < ATLAS_AREA * scale]
        # members of exactly ATLAS_AREA * scale px count towards the two of a class: they pack together in one sheet, and the small members pack even alone beside them (4.INIX-405)
        idx = small or idx
        for part in atlas_partition([(items[i][3], items[i][4]) for i in idx], scale) if small else [range(len(idx))]:
            members = [idx[j] for j in part]; W, H, pos = grow_pack([(items[i][3], items[i][4]) for i in members])
            pix, stride = atlas_pixels(W, H, [(x, y, *(getattr(items[i][6], 'draw', None) or (items[i][3], items[i][4], items[i][6]))) for i, (x, y) in zip(members, pos)])  # draw: (w, h, rgba) of a smaller picture drawn at the slot's origin (4.INIX-504)
            for i, (x, y) in zip(members, pos): placed[i] = (dim1, x, y)
            sheets.append((dim1, atlas_name(items[members[0]][5], opaque, gray), W, H, items[members[0]][5], pix, stride, any(items[i][2] or items[i][0][-1] == 181 for i in members))); dim1 += 1  # 4.INIX-608: also image sets of flags 0 (`original` intent, i08-nnw8)
    return placed, sheets

# ---- BOM container ----
def tree(root_idx, bs, npaths, flag, keysize):
    return b"tree" + struct.pack(">IIIIBII", 1, root_idx, bs, npaths, flag, keysize, 0)

def leaf(entries, bs, inline=None):
    """entries: (value block, key block or raw key); inline: the packed keys that follow the entry table (fixed-length keys), padded as actool pads."""
    n = struct.pack(">HHII", 1, len(entries), 0, 0) + b"".join(struct.pack(">II", v, k) for v, k in entries)
    if inline: n += b"\0" * 4 + b"".join(inline)
    n += b"\0" * max(0, bs - len(n))
    return n + b"\0" * max(0, bs + (sum(map(len, inline)) if inline else 0) - len(n))

def bom(var_blocks):
    """var_blocks: ordered [(var name or None, bytes)]. Blocks sit 16-byte aligned from offset 512; then the variable table and the block index."""
    blocks = [b""] + [b for _, b in var_blocks]; vars_ = [(n, i + 1) for i, (n, _) in enumerate(var_blocks) if n]
    off, entries, body = 512, [(0, 0)], b""
    for b in blocks[1:]:
        pad = -off % 16; body += b"\0" * pad + b; off += pad; entries.append((off, len(b))); off += len(b)
    vt = struct.pack(">I", len(vars_)) + b"".join(struct.pack(">IB", i, len(n)) + n.encode() for n, i in vars_)
    vo = off + -off % 16; io = vo + len(vt) + -(vo + len(vt)) % 16
    room = max(256, -(-len(entries) // 8) * 8)  # mo-u65lcr: the index grows by 8 entries (19 of 19 sizes from 268 to 6538 blocks)
    table = struct.pack(">I", room) + b"".join(struct.pack(">II", a, l) for a, l in entries) + b"\0" * 8 * (room - len(entries)) + b"\0" * 20
    out = b"BOMStore" + struct.pack(">IIIIII", 1, len(blocks) - 1, io, len(table), vo, len(vt)) + b"\0" * 480
    return out + body + b"\0" * (vo - off) + vt + b"\0" * (io - vo - len(vt)) + table

# ---- the catalogue ----
ENTRY_LISTS = ("images", "colors", "data", "symbols", "layers", "assets", "textures", "levels")
KEY_TYPES = {**dict.fromkeys(("filename", "idiom", "scale", "size", "subtype", "role", "platform", "display-gamut", "language-direction", "width-class", "height-class", "memory", "graphics-feature-set", "screen-width", "orientation", "extent",
                              "minimum-system-version", "mipmap-level", "pixel-format", "universal-type-identifier", "template-rendering-intent", "compression-type", "interpretation", "origin", "color-space", "reference"), str),
             **dict.fromkeys(("color", "components", "resizing", "alignment-insets"), dict), **dict.fromkeys(("preserves-vector-representation", "provides-namespace", "localizable", "pre-rendered"), (bool, int)), "appearances": list}

def mistyped(c):
    """The first value of a Contents.json that has not the JSON type of its key, or None. actool drops a set with such a value, stops or crashes (fy-*, fz-*)."""
    if not isinstance(c, dict): return "the file has no object"
    for k, v in c.items():
        if k in ("info", "properties") and not isinstance(v, dict) or k in ENTRY_LISTS and not isinstance(v, list): return f"'{k}' has a value of the wrong type"
        for e in v if k in ENTRY_LISTS else [v] if k == "properties" else ():
            if not isinstance(e, dict): return f"'{k}' has an entry of the wrong type"
            for n, x in [*e.items(), *(e["color"].items() if isinstance(e.get("color"), dict) else ())]:
                if n in KEY_TYPES and not isinstance(x, KEY_TYPES[n]): return f"'{n}' in '{k}' has a value of the wrong type"
                if n == "appearances" and not all(isinstance(a, dict) and all(isinstance(v, str) for v in a.values()) for a in x): return f"'appearances' in '{k}' has an entry of the wrong type"
                if n == "filename" and "\0" in x: return f"a file name in '{k}' has a NUL character"

def _strip_trailing_commas(text):
    """Remove trailing commas before `}` or `]` outside JSON strings in O(n) time."""
    out, i, n, in_str, esc = [], 0, len(text), False, False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if esc: esc = False
            elif c == "\\": esc = True
            elif c == '"': in_str = False
        elif c == '"': in_str = True; out.append(c)
        elif c == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n": j += 1
            if j < n and text[j] in "}]": i += 1; continue
            out.append(c)
        else: out.append(c)
        i += 1
    return "".join(out)

def parsed(data):
    """A JSON file as actool reads it: in UTF-8 or UTF-16, with or without a byte order mark, also with a comma behind the last entry (js-*, jt-*)."""
    def constant(v): raise ValueError(f"{v} is not valid JSON")
    try: return json.loads(data, parse_constant=constant)
    except json.JSONDecodeError as e:
        try: return json.loads(_strip_trailing_commas(data.decode(json.detect_encoding(data))), parse_constant=constant)
        except json.JSONDecodeError: raise e from None

def load(path):
    try: c = parsed(read_file(os.path.dirname(path), os.path.basename(path)))
    except (OSError, ValueError) as e: raise CarError(os.path.dirname(path), f"cannot read {os.path.basename(path)}: {e}")
    odd = mistyped(c)
    if odd: raise CarError(os.path.dirname(path), f"{os.path.basename(path)}: {odd}")
    return c

SRGB_ICC = "2b3aa1645779a9e634744faf9b01e9102b0c9b88fd6deced7934df86b949af7e"  # the 3144 byte "sRGB IEC61966-2.1" profile (macOS sRGB Profile.icc, Maccy's images)
SRGB_CHRM = (31270, 32900, 64000, 33000, 30000, 60000, 15000, 6000)
OLD_KEYS = [False]  # set by compile_catalogues: cf_dictionary_order_560 for the 5.INIX-560 iOS and macOS runs
COLOUR_CHECK = [False]  # 4.INIX-608: on for the iOS and macOS modes, whose PNG colour chunks were compared (m05-icc, m08-chunks)

def colour_check(data, path, *, allow_linear_gamma=False):
    """Refuses a PNG file whose colours actool converts in a way that is not reproduced: a profile other than sRGB, or a gAMA chunk that is not that of sRGB.

    actool ignores every other chunk, an orientation, a resolution and cICP too (m05-icc, m08-chunks; mo-u65lcr: 65 image sets with one chunk or a pair each, on iOS and macOS). It ignores gAMA and cHRM next to an sRGB chunk or a
    profile, cHRM without gAMA, and a gAMA of 0, 1 or 220000; 45450 to 45460 is sRGB. Set allow_linear_gamma for a measured linear PNG form.
    """
    p, ch = 8, {}
    while p + 8 <= len(data):
        n, t = struct.unpack(">I4s", data[p:p + 8]); ch.setdefault(t, data[p + 8:p + 8 + n]); p += 12 + n
    why = None
    if b"iCCP" in ch:
        try: prof = zlib_decompress(ch[b"iCCP"].split(b"\0", 1)[1][1:], 1024 * 1024, path)
        except (CarError, zlib.error, IndexError): prof = b""
        if hashlib.sha256(prof).hexdigest() != SRGB_ICC: why = "an ICC profile other than sRGB IEC61966-2.1"
    elif b"gAMA" in ch and b"sRGB" not in ch:
        gamma, = struct.unpack(">I", ch[b"gAMA"].rjust(4, b"\0")[:4]); chrm = struct.unpack(">8I", ch[b"cHRM"]) if len(ch.get(b"cHRM", b"")) == 32 else SRGB_CHRM
        if gamma in (0, 1, 220000): pass
        elif allow_linear_gamma and gamma == 100000 and b"cHRM" not in ch: why = "the chunk cICP next to a gAMA chunk of 1" if b"cICP" in ch else None
        elif not 45450 <= gamma <= 45460: why = f"a gAMA chunk of {gamma / 100000:g}"
        elif any(abs(a - b) > 1 for a, b in zip(chrm, SRGB_CHRM)): why = "gAMA and cHRM chunks of another colour space"
    if why: raise CarError(path, f"unsupported PNG with {why}: actool converts its colours (INIX-608)")

def png_size(folder, entry):
    """(width, height) from the IHDR of the entry's PNG, or None."""
    fn = entry.get("filename")
    if not fn: return None
    try: d = read_file(folder, fn, head=24)
    except (CarError, OSError, TypeError): return None
    return struct.unpack(">II", d[16:24]) if d[:8] == b"\x89PNG\r\n\x1a\n" and len(d) == 24 else None


ICON_IDIOMS = {"ios": {"iphone", "ipad", "ios-marketing", "car"}, "mac": {"mac"}, "watch": {"watch", "watch-marketing"}}; ICON_PLATFORMS = {"ios": "ios", "mac": "macos", "watch": "watchos"}

def icon_fits(e, plat):
    """Is this entry of an app icon set for the platform ("ios", "mac" or "watch")? An unknown one is: the writers refuse it."""
    if e.get("idiom") == "universal": return e.get("platform") == ICON_PLATFORMS[plat]
    return not any(e.get("idiom") in v for k, v in ICON_IDIOMS.items() if k != plat)

MAC_SLOTS = {(pt, k) for pt in (16, 32, 128, 256, 512) for k in (1, 2)}
def icon_slotted(e):
    """Is there a slot for this entry of an app icon set? An entry of another size, scale, role or subtype is an unassigned child on every platform (mc-odd-ios, mc-odd-mac, mc-odd-watch, 4.INIX-185). An entry for
    every device needs the platform ios or watchos; watchOS has no slot for 3x. Only an entry for every iOS device has one for an appearance (ic-noplat, id-odd-*, id-look-watch, sl-look). True for an unknown idiom: the writers look at it."""
    idiom, size, scale, what = e.get("idiom"), e.get("size"), e.get("scale"), (e.get("role"), e.get("subtype"))
    if idiom == "universal": return e.get("platform") == "ios" or e.get("platform") == "watchos" and scale != "3x" and not e.get("appearances")
    if idiom == "watch": slot = LEGACY_SLOTS.get(what); return bool(slot) and size == slot[1] and scale in ((f"{slot[2]}x",) if slot[2] else ("2x", "3x"))
    if idiom not in ("watch-marketing", "mac", *IOS_LEGACY_IDIOM): return bool(idiom)
    try: pt, k = float(size.partition("x")[0]), int(scale.removesuffix("x"))
    except (AttributeError, ValueError): return False
    return size == f"{pt:g}x{pt:g}" and what == (None, None) and not e.get("appearances") and ((pt, k) == (1024, 1) if idiom == "watch-marketing" else (pt, k) in MAC_SLOTS if idiom == "mac" else k in IOS_LEGACY.get((idiom, pt), ()))

def wrong_size(folder, e):
    """((width, height), the (width, height) that the entry asks for) of an app icon PNG that has another size, else None."""
    size = png_size(folder, e)
    try: want = tuple(round(v * int((e.get("scale") or "1x")[0])) for v in pts(e["size"]))
    except (KeyError, ValueError, AttributeError, TypeError): return None
    return (size, want) if size and size != want else None

def slot_winners(entries, slot, name=lambda e: e.get("filename")):
    """The positions of the entries that have their slot. Of several entries for one slot() actool takes one that names no file, else the one whose file name comes first, whatever their order in Contents.json: the others are
    unassigned children (mb-slot-ios, mb-sort-ios). It does so before it looks at the files: a slot whose entry has no usable file stays empty (mb-gone-ios)."""
    best = {}
    for i, e in enumerate(entries): fn = str(name(e) or ""); rank = bool(fn), unicodedata.normalize("NFD", fn), i; k = slot(e); best[k] = min(best.get(k, rank), rank)
    return {i for *_, i in best.values()}

def icon_slot(e):
    """What tells the slot of an app icon entry from the others."""
    return repr(sorted((k, repr(v)) for k, v in ({"scale": "1x", **e} if e.get("idiom") == "universal" else e).items() if k != "filename"))
def slotted(entries):
    """The entries of an app icon set or of a layer that have a slot of their own."""
    es = [e for e in entries if isinstance(e, dict)]; has = slot_winners(es, icon_slot); return [e for i, e in enumerate(es) if i in has and e.get("idiom") and not e.get("unassigned")]

def icon_entries(folder, plat=None):
    """The entries of an app icon set, one for each slot. One whose file is not there counts as an empty slot: actool warns about it and goes on (mo-u65lcr, zv-gone1-ios, zv-gone3-ios, zv-gone-mac).
    plat ("ios", "mac" or "watch"): the entries for this platform, because Xcode's template for a multiplatform app has one set for all of them (u-mixicon-*); an image of the wrong size counts as an empty slot too (wz-*)."""
    got = [{k: v for k, v in e.items() if k != "filename" or safe_isfile(folder, str(v))} for e in slotted(load(os.path.join(folder, "Contents.json")).get("images", [])) if icon_slotted(e)]
    return [{k: v for k, v in e.items() if k != "filename"} if wrong_size(folder, e) else e for e in got if icon_fits(e, plat)] if plat else got

def orientation(png):
    """The orientation (1 to 8) of a PNG file with an eXIf chunk before its image data; 1 without one. actool ignores a later chunk (y-chunk2-ios)."""
    p = 8
    while p + 8 <= len(png) and png[p + 4:p + 8] != b"IDAT":
        n, = struct.unpack(">I", png[p:p + 4]); v = jpegfile.exif_turn(png[p + 8:p + 8 + n]) if png[p + 4:p + 8] == b"eXIf" else 1
        if v != 1: return v
        p += 12 + n
    return 1

PNG_READER = [None]  # unicar.py sets its reader, which also takes Adam7, tRNS without a palette and fewer than 8 bits
def read_png(folder, entry, path, want=None):
    fn = entry.get("filename")
    try: data = read_file(folder, fn)
    except CarError as e:
        if "is missing" in e.msg: raise CarError(folder, f"image '{fn}' is missing")
        raise
    if not fn.lower().endswith(".png"): raise CarError(folder, f"unsupported image format of '{fn}'")  # the name decides, not the content: actool leaves an unknown type out with a warning (zz-ext2-ios)
    if COLOUR_CHECK[0]: colour_check(data, os.path.join(folder, fn))
    w, h, rgba = (PNG_READER[0] or png_decode)(data, os.path.join(folder, fn))
    rgba.turn = orientation(data)
    if want and (w, h) != want: raise CarError(folder, f"image '{fn}' is {w}x{h} pixels, the entry needs {want[0]}x{want[1]}")
    return w, h, rgba

def pts(size):
    w, _, h = size.partition("x"); return float(w), float(h)

class Cat:
    """The renditions, facets and descriptors for one car."""
    every_file = False  # --standalone-icon-behavior all
    only, thin = None, False  # the iOS idioms of the run's target devices (None: all), a Mac Catalyst car
    def __init__(self, ios=False, mac=False): self.rend, self.bitmaps, self.facets, self.bmk, self.dim2, self.dim1, self.ios, self.appearances, self.gamut, self.loose = [], [], {}, {}, False, False, ios, False, False, {}; self.catalyst = self.thinning = None; self.dark = False; self.mac = mac; self.app_values, self.kinds = set(), set(); self.plat = "ios" if ios else None  # appearances: the table of an Icon Composer car (4.INIX-503)

    def add(self, key, data): self.rend.append((key, data))  # key: (appearance, localization, scale, idiom, subtype, dimension2, identifier, element, part); dimension1 is added by finish
    def bitmap(self, key, name, flags, w, h, scale_pct, rgba): self.bitmaps.append((key, name, flags, w, h, scale_pct, rgba))  # same key; stored as layout 12 or packed into an atlas by finish

    def finish(self):
        """All renditions as (key with dimension1, CSI): the plain ones, the bitmaps (atlas members or layout 12) and the atlases. Bitmaps share an atlas when scale, idiom and subtype agree."""
        out, groups = [(k[:6] + (0,) + k[6:9] + k[9:], d) for k, d in self.rend], {}  # k[9:]: the display gamut of an Icon Composer image (4.INIX-503)
        for b in self.bitmaps: groups.setdefault(b[0][:5], []).append(b)
        for gk, bs in groups.items():
            placed, sheets = pack_bitmaps([(b[0], b[1], b[2], b[3], b[4], gk[2], b[6], gk) for b in bs])
            for i, (k, name, flags, w, h, pct, rgba) in enumerate(bs):
                if i in placed:
                    d1, x, y = placed[i]
                    pix = (GA8 if getattr(rgba, "gray", False) else b"BGRA") if FORM[0] == "608" else b"BGRA"
                    out.append((k[:6] + (0,) + k[6:], member_csi(name, flags, w, h, pct, x, y, {7: k[0], 13: k[1], 1: 9, 2: 181, 8: d1, 12: k[2], 15: k[3], 16: k[4]}, pix, slices=getattr(rgba, "slices", None), turn=getattr(rgba, "turn", 1))))
                elif getattr(rgba, "slices", None): out.append((k[:6] + (0,) + k[6:], slicing_csi(name, flags, w, h, pct, rgba)))
                else: out.append((k[:6] + (0,) + k[6:], bitmap_csi(name, flags, w, h, pct, rgba, ga8=getattr(rgba, "gray", False) if FORM[0] == "608" else bool(self.ios and is_gray(rgba)) or getattr(rgba, "gray", False))))
            for d1, name, W, H, scale, pix, stride, pal in sheets:
                g = FORM[0] == "608" and name.endswith(".1-gamut0")  # 4.INIX-608 (5.INIX-560 mode: as before 608): the grey classes as tvcar.Cat.finish (m01-maccy, the black template glyphs)
                if g and MAC_ICON_GA8[0] and not pal: stride = (W * 2 + 31) // 32 * 32  # 4.INIX-569
                if g: pix = atlas_pixels_ga8(W, H, [(x, y, bs[j][3], bs[j][4], bs[j][6]) for j, (d, x, y) in placed.items() if d == d1], name.endswith(".1.1-gamut0"), stride if MAC_ICON_GA8[0] and not pal else None)
                out.append((gk + (0, d1, 0, 9, 181), atlas_csi(name, W, H, scale * 100, pix, stride, pal, g))); self.dim1 = self.dim1 or d1 > 0
        return out

    def facet(self, name, part, marker, idiom_mask, sub_mask, dim_mask):
        ident = name_hash(name)
        if ident in {f[2] for f in self.facets.values()}: raise CarError(name, "two assets share the CoreUI name identifier")
        self.facets[name] = (85, part, ident); self.bmk[ident] = (marker, idiom_mask, sub_mask, dim_mask)
        return ident

def jpeg_size(path, data):
    """Width and height from the start-of-frame marker of a baseline or progressive JPEG."""
    if data[:2] != b"\xff\xd8": raise CarError(path, "not a JPEG file")
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF: raise CarError(path, "malformed JPEG")
        m = data[i + 1]
        if m == 0xFF: i += 1; continue
        n, = struct.unpack(">H", data[i + 2:i + 4])
        if m in (0xC0, 0xC1, 0xC2): h, w = struct.unpack(">HH", data[i + 5:i + 9]); return w, h
        i += 2 + n
    raise CarError(path, "JPEG without a frame header")

def jpeg_csi(name, flags, w, h, scale_pct, jpeg, layout=12, slices=None, rect=None):
    """The JPEG pixel format: the file, with the header that jpegfile.py gives it, is stored behind a RAWD header. TLV 1001 and 1003 carry the pixel size, for a sliced image (layout, slices) that of the parts it keeps; 1006 has the orientation of the file and
    1007 is absent. rect: the alignment rectangle."""
    jpeg, turn, _ = jpegfile.kept(jpeg); t = tlv(1001, slices or struct.pack("<5I", 1, 0, 0, w, h)) + tlv(1003, struct.pack("<7I", 1, *(rect or (0, 0, 0, 0, w, h)))) + tlv(1004, struct.pack("<If", 0, 1.0)) + tlv(1006, struct.pack("<I", turn))
    out = csi(layout, name, flags, 0, 0, scale_pct, b"GEPJ", t, b"DWAR" + struct.pack("<II", 0, len(jpeg)) + jpeg)
    return out[:28] + bytes(4) + out[32:]  # colour space word 0

def slice_blob(w, h, resizing, folder):
    """The tlv 1001 body of a 3-part horizontal stretch (5.INIX-560, one oracle image: caps 6 and 6, centre 4 wide, 16 x 16 px): the three slices (x, y, width, height)."""
    ins, ctr = resizing.get("cap-insets", {}), resizing.get("center", {})
    l, r = ins.get("left", 0), ins.get("right", 0)
    if resizing.get("mode") != "3-part-horizontal" or ctr.get("mode") != "stretch" or ins.get("top", 0) or ins.get("bottom", 0) or set(resizing) - {"mode", "cap-insets", "center"} or l + ctr.get("width", 0) + r != w:
        raise CarError(folder, f"unsupported resizing {resizing}: only a 3-part-horizontal stretch whose caps and centre add up to the image width was compared with actool")
    return struct.pack("<I", 3) + b"".join(struct.pack("<4I", x, 0, sw, h) for x, sw in ((0, l), (l, ctr["width"]), (l + ctr["width"], r)))

def slicing_csi(name, flags, w, h, scale_pct, rgba):
    """Layout 21: a sliced bitmap that is not on an atlas, the bitmap behind the slice list."""
    out = bitmap_csi(name, flags, w, h, scale_pct, rgba); t_old = tlv(1001, struct.pack("<5I", 1, 0, 0, w, h)); sl = rgba.slices; assert t_old in out
    out = bytearray(out.replace(t_old, tlv(1001, sl))); tl = struct.unpack_from("<I", out, 168)[0] + len(sl) - 20; struct.pack_into("<I", out, 168, tl); struct.pack_into("<H", out, 36, 21)
    return bytes(out)

def add_image_560(cat, setname, folder, entry, scale, ident_name, ios_set=None):
    if cat.ios and str(entry.get("filename")).lower().endswith((".jpg", ".jpeg")):
        path = safe_path(folder, entry["filename"])
        data = read_file(folder, entry["filename"])
        w, h = jpeg_size(path, data); marker, imask, flags, idiom, ap = ios_set
        ident = cat.facets[ident_name][2] if ident_name in cat.facets else cat.facet(ident_name, 181, marker, imask, 1, 1)
        cat.add((ap, 0, scale, idiom, 0, 0, ident, 85, 181), jpeg_csi(entry["filename"], flags, w, h, scale * 100, data)); return
    w, h, rgba = read_png(folder, entry, folder)
    if cat.ios:  # descriptor values as the iOS oracle: the marker is the bit set of the scales in the image set, the idiom mask the bit set of its idioms (universal 1, iphone 2, ipad 4)
        marker, imask, flags, idiom, ap = (ios_set or (14, 1, 16, 0, 0))
        if entry.get("resizing"): rgba = Rgba(rgba); rgba.slices = slice_blob(w, h, entry["resizing"], folder)
        ident = cat.facets[ident_name][2] if ident_name in cat.facets else cat.facet(ident_name, 181, marker, imask, 1, 1)  # one facet for all scales of the set
        cat.bitmap((ap, 0, scale, idiom, 0, 0, ident, 85, 181), entry["filename"], flags, w, h, scale * 100, rgba)
        return
    ident = cat.facet(ident_name, 181, 4, 1 << IDIOM_WATCH, 1, 1)
    cat.bitmap((0, 0, scale, IDIOM_WATCH, 0, 0, ident, 85, 181), entry["filename"], 16, w, h, scale * 100, rgba)

TV_PLATFORMS = ("appletvos", "appletvsimulator")   # 5.INIX-566: image sets and colour sets for tvOS and visionOS (cars with the iOS key format; app icons and stacks are tvcar.py and visioncar.py)
VISION_PLATFORMS = ("xros", "xrsimulator")
PLAT_IDIOMS = {"tv": {"tv": (3, 8)}, "vision": {"vision": (8, 256)}}  # idiom -> (rendition key value, bit in the facet's idiom mask)
PLAT_META = {"ios": ("ios", (2, 1, 2)), "tv": ("atv", (2, 1, 2)), "vision": ("vision", (1, 1, 4))}  # metadata platform string, CARHEADER words at 424
def idioms(cat): return PLAT_IDIOMS.get(cat.plat) or IOS_SET_IDIOMS

IOS_SET_IDIOMS = {"universal": (0, 1), "iphone": (IDIOM_PHONE, 2), "ipad": (IDIOM_PAD, 4)}  # idiom -> (rendition key value, bit in the facet's idiom mask)

def ios_imageset_560(cat, folder, facet_name):
    c = load(os.path.join(folder, "Contents.json")); imgs = [e for e in c.get("images", []) if e.get("filename")]
    if not imgs: raise CarError(folder, "image set holds no image")
    props = c.get("properties", {}); intent = props.get("template-rendering-intent")
    if set(c) - {"images", "info", "properties"} or set(props) - {"template-rendering-intent"} or intent not in (None, "template"):
        raise CarError(folder, f"unsupported image set properties {props}: only template-rendering-intent template was compared with actool")
    seen = set()
    for e in imgs:
        key = (e.get("idiom", "universal"), e.get("scale", "1x"), entry_appearance(folder, e))
        if set(e) - {"filename", "idiom", "scale", "appearances", "resizing"} or key[0] not in idioms(cat) or key[1] not in ("1x", "2x", "3x") or key in seen:
            raise CarError(folder, f"unsupported image set entry {e}: only universal, iphone and ipad PNG images, one per idiom and scale, were compared with actool")
        seen.add(key)
    marker = sum(1 << n for n in {int(sc[0]) for _, sc, _ in seen}); imask = sum(idioms(cat)[i][1] for i in {i for i, _, _ in seen})
    note_appearances(cat, [ap for *_, ap in seen], "image")
    for e in imgs:
        idiom = e.get("idiom", "universal")
        add_image_560(cat, None, folder, e, int(e.get("scale", "1x")[0]), facet_name, (marker, imask, 8 if intent else 16, idioms(cat)[idiom][0], entry_appearance(folder, e)))

IOS_APPEARANCES = {(): 0, ("dark",): 1, ("high",): 2, ("dark", "high"): 3}  # luminosity dark, contrast high -> the appearance value of the rendition key
IOS_APPEARANCE_ALLOC = {  # (Xcode mode, platform, kinds of asset in the catalogue, appearance values present) -> the values in the order actool allocates their names (the blocks of APPEARANCEKEYS), as seen in the oracle cars
    # Not a function of the strings alone (the same four names come in another order for colour sets and image sets), so only the measured combinations are written and every other one is refused.
    (27, "ios", ("colour",), (0, 1)): (0, 1), (27, "ios", ("colour",), (0, 1, 2, 3)): (3, 0, 1, 2), (27, "ios", ("image",), (0, 1, 2, 3)): (2, 3, 1, 0), (27, "ios", ("icon",), (0, 1, 10)): (0, 1, 10),
    (27, "ios", ("colour", "icon", "image"), (0, 1, 2, 3)): (2, 3, 0, 1), (27, "ios", ("colour", "icon", "image"), (0, 1, 10)): (0, 10, 1),
    (26, "ios", ("colour",), (0, 1)): (0, 1), (26, "ios", ("colour",), (0, 1, 2, 3)): (3, 2, 0, 1), (26, "ios", ("image",), (0, 1, 2, 3)): (1, 3, 2, 0), (26, "ios", ("icon",), (0, 1, 10)): (0, 10, 1),
    (26, "ios", ("colour", "icon", "image"), (0, 1, 2, 3)): (3, 0, 2, 1), (26, "ios", ("colour", "icon", "image"), (0, 1, 10)): (1, 0, 10),
    (27, "mac", ("colour",), (0, 1)): (0, 1), (27, "mac", ("colour", "icon", "image"), (0, 1)): (0, 1), (26, "mac", ("colour",), (0, 1)): (1, 0), (26, "mac", ("colour", "icon", "image"), (0, 1)): (0, 1)}
MAC_APPEARANCE_NAMES = {0: "NSAppearanceNameSystem", 1: "NSAppearanceNameDarkAqua"}
IOS_APPEARANCE_NAMES = {0: "UIAppearanceAny", 1: "UIAppearanceDark", 2: "UIAppearanceHighContrastAny", 3: "UIAppearanceHighContrastDark", 10: "ISAppearanceTintable"}
COLOUR_SPACES = {"srgb": (1, ("red", "green", "blue", "alpha")), "gray-gamma-22": (2, ("white", "alpha")), "display-p3": (3, ("red", "green", "blue", "alpha")), "extended-srgb": (4, ("red", "green", "blue", "alpha"))}

def entry_appearance(folder, e, mac=False):
    """The appearance value of a colour or image entry: luminosity dark and contrast high, alone or together."""
    flags = []
    for a in e.get("appearances", []):
        if a == {"appearance": "luminosity", "value": "dark"}: flags.append("dark")
        elif a == {"appearance": "contrast", "value": "high"}: flags.append("high")
        else: raise CarError(folder, f"unsupported appearance {a}")
    ap = IOS_APPEARANCES.get(tuple(sorted(flags)))
    if ap is None or len(flags) != len(set(flags)) or (mac and ap not in (0, 1)): raise CarError(folder, "unsupported appearance combination")
    return ap

def note_appearances(cat, values, kind):
    """Records the appearance values and the kind of asset that needs them; write_car picks the allocation order of the names from the measured table."""
    cat.app_values |= set(values) | {0}; cat.kinds.add(kind)

def colour_component(folder, v):
    """A colour component as actool stores it: a decimal is rounded to float32 first, a 0x hex byte and an integer are the exact quotient by 255 (`1` is 1/255, mo-u65lcr)."""
    try: x = int(v, 16) / 255.0 if isinstance(v, str) and v.lower().startswith("0x") else int(v) / 255.0 if "." not in str(v) else struct.unpack("<f", struct.pack("<f", float(v)))[0]
    except (TypeError, ValueError, OverflowError): raise CarError(folder, f"unsupported colour component {v!r}")
    return x

def colour_csi(name, space, comps):
    """Layout 1009 colour: RLOC, version 1, colour space (srgb 1, gray 2, display-p3 3, extended srgb 4), component count and the components as doubles."""
    return csi(1009, name, 0, 0, 0, 0, b"", tlv(1004, struct.pack("<II", 0, 0)) + tlv(1006, struct.pack("<I", 1)), b"RLOC" + struct.pack(f"<III{len(comps)}d", 1, space, len(comps), *comps))

def ios_colorset_560(cat, folder, name):
    mac = cat.mac  # macOS colour sets: universal idiom and the dark appearance only (names NSAppearanceNameSystem and NSAppearanceNameDarkAqua)
    c = load(os.path.join(folder, "Contents.json")); cols = c.get("colors", [])
    if set(c) - {"colors", "info"} or not cols: raise CarError(folder, "unsupported colour set: only a list of colors is supported")
    cols = [e for e in cols if not (isinstance(e, dict) and set(e) <= {"idiom", "appearances", "color"} and not e.get("color"))]
    if not cols: return
    entries, seen = [], set()
    for e in cols:
        col = e.get("color", {})
        if set(e) - {"color", "idiom", "appearances"} or e.get("idiom", "universal") not in (("universal",) if mac else idioms(cat)) or col.get("color-space") not in COLOUR_SPACES or set(col) - {"color-space", "components"}:
            raise CarError(folder, f"unsupported colour set entry {e}: only srgb, display-p3, extended-srgb and gray-gamma-22 colours with the idioms universal, iphone and ipad, and the dark and high contrast appearances, were compared with actool")
        ap = entry_appearance(folder, e, mac)
        space, names = COLOUR_SPACES[col["color-space"]]
        if set(col.get("components", {})) != set(names): raise CarError(folder, f"a {col['color-space']} colour needs the components {', '.join(names)}")
        comps = [colour_component(folder, col["components"][k]) for k in names]
        key = (ap, e.get("idiom", "universal")); 
        if key in seen: raise CarError(folder, "two colour entries share an appearance and idiom")
        seen.add(key); entries.append((ap, idioms(cat)[e.get("idiom", "universal")][0], space, comps))
    ident = cat.facet(name, 217, 2, sum(idioms(cat)[i][1] for i in {i for _, i in seen}), 1, 1)
    for ap, idiom, space, comps in entries: cat.add((ap, 0, 1, idiom, 0, 0, ident, 85, 217), colour_csi(name, space, comps))
    note_appearances(cat, [a for a, *_ in entries], "colour")

def mac_imageset_560(cat, folder, name):
    c = load(os.path.join(folder, "Contents.json")); imgs = [e for e in c.get("images", []) if e.get("filename")]
    if not imgs or set(c) - {"images", "info"}: raise CarError(folder, "unsupported macOS image set: only a list of images was compared with actool")
    seen = set()
    for e in imgs:
        if set(e) - {"filename", "idiom", "scale"} or e.get("idiom") != "mac" or e.get("scale") not in ("1x", "2x") or e["scale"] in seen or not e["filename"].lower().endswith(".png"):
            raise CarError(folder, f"unsupported macOS image set entry {e}: only PNG images with idiom mac, one per scale 1x and 2x, were compared with actool")
        seen.add(e["scale"])
    note_appearances(cat, (0,), "image"); ident = cat.facet(name, 181, sum(1 << int(sc[0]) for sc in seen), 1, 1, 1)
    for e in imgs:
        w, h, rgba = read_png(folder, e, folder); sc = int(e["scale"][0]); cat.bitmap((0, 0, sc, 0, 0, 0, ident, 85, 181), e["filename"], 16, w, h, sc * 100, rgba)

def ios_appicon_560(cat, folder, name, e):
    imgs = icon_entries(folder, "ios")
    if len(imgs) == 3 and any(i.get("appearances") for i in imgs): return ios_dark_tinted_appicon_560(cat, folder, name, imgs)
    if len(imgs) != 1 or e.get("platform") != "ios" or e.get("size") != "1024x1024" or set(e) - {"filename", "idiom", "platform", "size"}:
        raise CarError(folder, "unsupported iOS app icon: one universal 1024x1024 entry with platform ios and no appearance, or the three of the any, dark and tinted appearances, are supported")
    if not e.get("filename"): raise CarError(folder, "the required 1024x1024 icon has no image")
    w, h, rgba = read_png(folder, e, folder, (1024, 1024)); ident = cat.facet(name, 220, 2, (1 << IDIOM_PHONE) | (1 << IDIOM_PAD), 1, 3)
    for idiom in (IDIOM_PHONE, IDIOM_PAD):  # the oracle holds one multi-size and one icon image rendition per idiom
        cat.add((0, 0, 1, idiom, 0, 0, ident, 85, 218), multisize_csi(name, [(1024, 1024, 1)]))
        cat.bitmap((0, 0, 1, idiom, 0, 1, ident, 85, 220), e["filename"], 0, w, h, 100, rgba)
    cat.dim2 = True; note_appearances(cat, (0,), "icon")

IOS_ICON_APPEARANCES = {"": 0, "dark": 1, "tinted": 10}  # appearance of an app icon image -> value in the rendition key

def ios_dark_tinted_appicon_560(cat, folder, name, imgs):
    """5.INIX-560: the iOS 18 icon set of one 1024 px image per appearance: any and dark are colour bitmaps, tinted is a grey one (GA8). Compared on ios--AppIcon-DarkTinted."""
    by = {}
    for e in imgs:
        ap = e.get("appearances", []); kind = "" if not ap else {"dark": "dark", "tinted": "tinted"}.get(ap[0].get("value")) if len(ap) == 1 and ap[0].get("appearance") == "luminosity" else None
        if kind is None or kind in by or e.get("platform") != "ios" or e.get("idiom") != "universal" or e.get("size") != "1024x1024" or set(e) - {"filename", "idiom", "platform", "size", "appearances"} or not e.get("filename"):
            raise CarError(folder, f"unsupported iOS app icon entry {e}: one 1024x1024 universal image each for the any, dark and tinted appearances is supported")
        by[kind] = e
    if set(by) != set(IOS_ICON_APPEARANCES): raise CarError(folder, "unsupported iOS app icon: the any, dark and tinted images must all be present")
    ident = cat.facet(name, 220, 2, (1 << IDIOM_PHONE) | (1 << IDIOM_PAD), 1, 3)
    for idiom in (IDIOM_PHONE, IDIOM_PAD):
        cat.add((0, 0, 1, idiom, 0, 0, ident, 85, 218), multisize_csi(name, [(1024, 1024, 1)]))
        for kind, e in by.items():
            w, h, rgba = read_png(folder, e, folder, (1024, 1024)); key = (IOS_ICON_APPEARANCES[kind], 0, 1, idiom, 0, 1, ident, 85, 220)
            if kind == "tinted":
                if not is_gray(rgba): raise CarError(folder, "the tinted icon image must be grey")
                cat.add(key, bitmap_csi(e["filename"], 0, w, h, 100, rgba, ga8=True))
            else: cat.bitmap(key, e["filename"], 0, w, h, 100, rgba)
    cat.dim2 = True; note_appearances(cat, (0, 1, 10), "icon")

def add_image_608(cat, setname, folder, entry, scale, ident_name, ap=0, flags=16):
    w, h, rgba = read_png(folder, entry, folder)
    if cat.ios:  # descriptor values as the iOS oracle: marker 14, universal idiom bit 0
        ident = cat.facets[ident_name][2] if ident_name in cat.facets else cat.facet(ident_name, 181, 14, 1, 1, 1)  # one facet for all scales of the set
        rgba = Rgba(rgba); rgba.gray = is_gray(rgba); cat.dark = cat.dark or bool(ap)  # 4.INIX-608: actool stores a grey-valued RGBA image as GA8 (dark.png of ios-whole-darktinted; 7.INIX-238, 10.INIX-544)
        cat.bitmap((ap, 0, scale, 0, 0, 0, ident, 85, 181), entry["filename"], flags, w, h, scale * 100, rgba)
        return
    ident = cat.facet(ident_name, 181, 4, 1 << IDIOM_WATCH, 1, 1)
    cat.bitmap((0, 0, scale, IDIOM_WATCH, 0, 0, ident, 85, 181), entry["filename"], 16, w, h, scale * 100, rgba)

IOS_DARK = [{"appearance": "luminosity", "value": "dark"}]

def ios_imageset_608(cat, folder, facet_name):
    c = load(os.path.join(folder, "Contents.json")); imgs = [e for e in c.get("images", []) if e.get("filename")]
    if not imgs: raise CarError(folder, "image set holds no image")
    seen = set()
    for e in imgs:  # 4.INIX-608: a luminosity dark variant per scale (examples/asset-fixtures-608 i01)
        sc, ap = e.get("scale", "1x"), e.get("appearances")
        if set(e) - {"filename", "idiom", "scale", "appearances"} or e.get("idiom", "universal") != "universal" or sc not in ("1x", "2x", "3x") or (sc, bool(ap)) in seen or (ap and ap != IOS_DARK):
            raise CarError(folder, f"unsupported image set entry {e}: only universal PNG or JPEG images, one per scale and appearance (any, luminosity dark), were compared with actool")
        seen.add((sc, bool(ap)))
    props = c.get("properties", {})
    if set(props) - {"template-rendering-intent"} or props.get("template-rendering-intent", "template") not in ("template", "original"): raise CarError(folder, f"unsupported image set properties {props}")
    flags = {"template": 8, "original": 0, None: 16}[props.get("template-rendering-intent")]  # 4.INIX-608: the rendition flags of the intent (i01-nnw `original`: 0; Image-Template of ios-whole-*: 8)
    if any(d and (s, False) not in seen for s, d in seen): raise CarError(folder, "a dark image needs the any image of its scale beside it")
    cat.facet(facet_name, 181, sum(1 << int(sc) for sc in {s[0] for s, _ in seen}), 1, 1, 1)  # 4.INIX-608: the marker has one bit per scale present (4 for 2x alone: Image-Appearances of ios-whole-darktinted; 14 for 1x, 2x, 3x)
    for e in imgs:
        if not flags:  # a stand-alone bitmap of flags 0 would take the app icon payload; actool's choice for an `original` image too large for a sheet was not measured
            w, h, _ = read_png(folder, e, folder)
            if w * h > ATLAS_AREA * int(e.get("scale", "1x")[0]): raise CarError(folder, f"unsupported `original` image {e['filename']} of {w}x{h} px: only images small enough for an atlas sheet were compared with actool (INIX-608)")
        add_image_608(cat, None, folder, e, int(e.get("scale", "1x")[0]), facet_name, 1 if e.get("appearances") else 0, flags)

ICON_APPEARANCES = {None: 0, "dark": 1, "tinted": 10}  # 4.INIX-608: luminosity appearances of a single-size iOS icon and their CoreUI ids (examples/asset-oracle/ios-whole-darktinted)

def ios_colorset_608(cat, folder, name):
    """4.INIX-608: colour sets of the iOS mode, the rules of catalystcar.py (10.INIX-544) with the iOS key format (examples/asset-fixtures-608 i01)."""
    import catalystcar
    cat.pending = getattr(cat, "pending", [])
    catalystcar._colorset(cat, folder, name)
    for n, ap, space, comps in cat.pending: cat.add((ap, 0, 1, 0, 0, 0, cat.facets[n][2], 85, 217), catalystcar._colour_csi(n, space, comps))
    cat.pending.clear()

def sized(e, scales):
    """(points, scale) of a square icon entry that has one of the scales, else None. An entry for every device without a scale is one at 1x."""
    try: pt = float(e["size"].partition("x")[0]); k = int(e.get("scale", "1x").removesuffix("x"))
    except (AttributeError, KeyError, ValueError): return None
    return (pt, k) if e["size"] == f"{pt:g}x{pt:g}" and k in (scales(pt) if callable(scales) else scales) else None
def store_icon(e): return e.get("idiom") == "universal" and e.get("size") == "1024x1024" and "scale" not in e and not e.get("appearances")  # the one icon of a set that needs no other; with the scale 1x it is not (ic-scale1)

def sized_appicon(cat, folder, name, imgs):
    """An icon set of iOS or watchOS with entries for every device: the icon of 1024 pt alone (4.INIX-608), with dark and tinted variants, or images of any size, as "All Sizes" of Xcode 14 and later gives them (ic-*, iw-*, id-*), also beside entries for iPhone and iPad. dimension2
    numbers the point sizes in ascending order. An iPhone gets the 60 pt icon at 3x a second time, as in ios_legacy_appicon()."""
    plat = "ios" if cat.ios else "watchos"; every = (cat.only or (IDIOM_PHONE, IDIOM_PAD)) if cat.ios else (IDIOM_WATCH,); slots, pics = {}, {}
    for e in imgs:
        ap, idiom = e.get("appearances") or [], e.get("idiom"); look = ICON_APPEARANCES.get(ap[0].get("value") if ap else None) if len(ap) < 2 and all(a.get("appearance") == "luminosity" for a in ap) else None
        got = sized(e, (1, 2, 3) if cat.ios else (1, 2)) if idiom == "universal" and e.get("platform") == plat else sized(e, lambda pt: IOS_LEGACY.get((idiom, pt), ())) if cat.ios and not ap and "scale" in e else None
        if look is None or not got or set(e) - {"filename", "idiom", "platform", "scale", "size", "appearances"}: raise CarError(folder, f"unsupported {'iOS' if cat.ios else 'watchOS'} app icon entry {e}")
        if not e.get("filename"): continue
        for i in every if idiom == "universal" else (IOS_LEGACY_IDIOM[idiom],):
            for key in [(look, i, 0, *got)] + [(look, i, 1792, 90.0, 2)] * ((i, *got) == (IDIOM_PHONE, 60, 3)):
                if key in slots: raise CarError(folder, f"unsupported app icon: two images for {e['size']} (not compared with actool, mo-u65lcr)")
                slots[key] = e
    if not any(not look for look, *_ in slots): raise CarError(folder, "the required 1024x1024 icon has no image")
    rank = {pt: i + 1 for i, pt in enumerate(sorted({k[3] for k in slots}))}; multi = {}
    ident = cat.facet(name, 220, sum(1 << s for s in {1} | {k[4] for k in slots}), sum(1 << i for i in {k[1] for k in slots}), 1 | (1 << 16 if any(k[2] for k in slots) else 0), (1 << len(rank) + 1) - 1)
    for look, idiom, sub, pt, _ in slots:
        if not look: multi.setdefault((idiom, sub), set()).add(pt)
    for (idiom, sub), sizes in multi.items(): cat.add((0, 0, 1, idiom, sub, 0, ident, 85, 218), multisize_csi(name, [(int(pt), int(pt), rank[pt]) for pt in sorted(sizes)]))
    for (look, idiom, sub, pt, k), e in slots.items():
        px = 180 if sub else round(pt * k); w, h, rgba = pics[id(e)] = pics.get(id(e)) or read_png(folder, e, folder, (px, px))
        if look: rgba.gray = is_gray(rgba); cat.dark = cat.dark or look == 1; cat.tint = getattr(cat, "tint", False) or look == 10  # actool stores a grey-valued variant as GA8 (the tinted icon of ios-whole-darktinted)
        cat.bitmap((look, 0, k, idiom, sub, rank[pt], ident, 85, 220), e["filename"], 0, w, h, k * 100, rgba)
    cat.dim2 = True
    if not cat.ios: return loose_icons(cat, folder, name, slots.values())
    # 4.INIX-635: actool writes AppIcon60x60@2x.png and AppIcon76x76@2x~ipad.png beside the car and lists them in CFBundleIconFiles: the images for iPhone and iPad when the set has them, else the image of 1024 pt, scaled (iconscale.py)
    import iconscale
    for e in filter(store_icon, slots.values()):
        try:
            p = safe_path(folder, e["filename"]); cat.loose.update(iconscale.loose_files(name, read_file(folder, e["filename"]), p))
        except iconscale.ScaleError as x: raise CarError(folder, f"{x} (4.INIX-635)")
        break
    loose_icons(cat, folder, name, [e for _, e in sorted(slots.items(), key=lambda t: t[0][0])])
def loose_icons(cat, folder, name, entries):
    """The images that actool copies next to the car and lists in the partial Info.plist: that for the iPhone at 60 pt and that for the iPad at 76 pt, both at 2x. With --standalone-icon-behavior all these are all images but the
    ones for the App Store; a dark variant has the name of the other and takes its place (sl-*)."""
    for e in entries:
        key = e["idiom"], e["size"], e.get("scale", "1x")
        if key in (("iphone", "60x60", "2x"), ("ipad", "76x76", "2x")) or cat.every_file and key[0] in ("iphone", "ipad", "universal", "watch") and not store_icon(e):
            cat.loose[f"{name}{key[1]}{'' if key[2] == '1x' else '@' + key[2]}{'~ipad' * (key[0] == 'ipad')}.png"] = read_file(folder, e["filename"])
    cat.icon_files = bool(cat.loose)
def ios_appicon_608(cat, folder, name, e): return sized_appicon(cat, folder, name, icon_entries(folder, "ios"))

FORM = ["608"]  # which iOS/macOS writer the plain names below use: "608" (4.INIX-608, its fixtures and examples/asset-fixtures-608; the default) or "560"
# (5.INIX-560, the per-asset oracle runs of bytes549.py, which sets it). The two were written apart and differ in what they accept; bytes549.py checks that maccar.py and the 560 writer give the same macOS car on every
# oracle run (INIX-636). The stand-in uses unicar.py, which takes the icons of the 608 writer (mo-u65lcr).
def add_image(cat, *a, **k): return (add_image_560 if FORM[0] == "560" else add_image_608)(cat, *a, **k)
def ios_imageset(cat, folder, name): return (ios_imageset_560 if FORM[0] == "560" else ios_imageset_608)(cat, folder, name)
def ios_colorset(cat, folder, name): return (ios_colorset_560 if FORM[0] == "560" else ios_colorset_608)(cat, folder, name)
def ios_appicon(cat, folder, name, e): return (ios_appicon_560 if FORM[0] == "560" else ios_appicon_608)(cat, folder, name, e)
def mac_imageset(cat, folder, name): return mac_imageset_560(cat, folder, name)


def imageset(cat, folder, facet_name):
    c = load(os.path.join(folder, "Contents.json")); imgs = [e for e in c.get("images", []) if e.get("filename")]
    if not imgs: raise CarError(folder, "image set holds no image")
    for e in imgs:
        if set(e) - {"filename", "idiom", "scale"} or e.get("idiom") != "watch" or e.get("scale") != "2x":
            raise CarError(folder, f"unsupported image set entry {e}: only idiom watch at scale 2x was measured against actool")
    add_image(cat, None, folder, imgs[0], 2, facet_name)
    if len(imgs) > 1: raise CarError(folder, "unsupported image set: more than one entry")

def complication(cat, folder, name):
    c = load(os.path.join(folder, "Contents.json")); assets = c.get("assets", [])
    if not assets: raise CarError(folder, "complication set holds no asset")
    seen = set()
    for a in assets:
        role = a.get("role")
        if role not in COMPLICATION_ROLES: raise CarError(folder, f"unsupported complication family '{role}'; supported: {', '.join(COMPLICATION_ROLES)}")
        if a.get("idiom") != "watch" or role in seen: raise CarError(folder, f"complication family '{role}' must appear once with idiom watch")
        seen.add(role); fn = a.get("filename", "")
        if not fn.endswith(".imageset") or not safe_isdir(folder, fn): raise CarError(folder, f"complication '{role}' needs an .imageset ('{a.get('filename')}')")
        sub = safe_path(folder, fn)
        imageset(cat, sub, f"{name}/{os.path.splitext(a['filename'])[0]}")

def icon_composer(cat, folder, name):
    import iconcar
    iconcar.compile_icon(cat, folder, name)

# The legacy iOS icon set (5.INIX-560: ios--AppIcon-Legacy, Xcode 26.0 and 27.0; mo-u65lcr: sets with the iPad sizes at 1x and 83.5 pt, and sets with sizes missing, Xcode 27.1). dimension2 numbers the point sizes
# of the set in ascending order. A 60 pt icon at 3x is stored twice: as an ordinary scale 3 icon and as 180 px at scale 2 with subtype 1792, for which it counts as a size of 90 pt.
IOS_LEGACY = {("iphone", 20): (2, 3), ("iphone", 29): (1, 2, 3), ("iphone", 40): (2, 3), ("iphone", 57): (1, 2), ("iphone", 60): (2, 3), ("ipad", 20): (1, 2), ("ipad", 29): (1, 2), ("ipad", 40): (1, 2), ("ipad", 50): (1, 2), ("ipad", 72): (1, 2), ("ipad", 76): (1, 2),
              ("ipad", 83.5): (2,), ("car", 60): (2, 3), ("ios-marketing", 1024): (1,)}
IOS_LEGACY_IDIOM = {"iphone": IDIOM_PHONE, "ipad": IDIOM_PAD, "car": 4, "ios-marketing": 6}

def ios_legacy_appicon(cat, folder, name, imgs):
    seen = {}; imgs = [e for e in imgs if e.get("idiom") != "iphone"] if cat.only == (IDIOM_PAD,) and cat.thin else imgs
    for e in imgs:
        size, scale = e.get("size", ""), e.get("scale", "")
        try: pt = float(size.partition("x")[0]); sc = int(scale[0])
        except (ValueError, IndexError): raise CarError(folder, f"unsupported icon entry {e}")
        if sc not in IOS_LEGACY.get((e.get("idiom"), pt), ()) or size != f"{pt:g}x{pt:g}" or set(e) - {"filename", "idiom", "scale", "size"} or (e["idiom"], pt, sc) in seen:
            raise CarError(folder, f"unsupported legacy iOS icon entry {e}: the sizes of actool (iphone 20, 29, 40, 57, 60, ipad 20, 29, 40, 50, 72, 76, 83.5, car 60 and the 1024 marketing icon) are supported, each once")
        if e.get("filename"): seen[e["idiom"], pt, sc] = e
    if not seen: raise CarError(folder, "unsupported legacy iOS icon: the set holds no image")
    slots = [(IOS_LEGACY_IDIOM[i], 0, pt, sc, sc, e) for (i, pt, sc), e in seen.items()] + [(IDIOM_PHONE, 1792, 90.0, 2, 3, e) for (i, pt, sc), e in seen.items() if (i, pt, sc) == ("iphone", 60, 3)]
    rank = {pt: i + 1 for i, pt in enumerate(sorted({s[2] for s in slots}))}; multi = {}
    ident = cat.facet(name, 220, sum(1 << s for s in {1} | {s[3] for s in slots}), sum(1 << i for i in {s[0] for s in slots}), 1 | (1 << 16 if any(s[1] for s in slots) else 0), (1 << len(rank) + 1) - 1)
    for idiom, sub, pt, _, _, _ in slots: multi.setdefault((idiom, sub), set()).add(pt)
    for (idiom, sub), sizes in multi.items(): cat.add((0, 0, 1, idiom, sub, 0, ident, 85, 218), multisize_csi(name, [(int(pt), int(pt), rank[pt]) for pt in sorted(sizes)]))
    for idiom, sub, pt, k, sc, e in slots:
        px = round((60 if sub else pt) * sc); w, h, rgba = read_png(folder, e, folder, (px, px)); cat.bitmap((0, 0, k, idiom, sub, rank[pt], ident, 85, 220), e["filename"], 0, w, h, k * 100, rgba)
    cat.dim2 = True; note_appearances(cat, (0,), "icon")
    loose_icons(cat, folder, name, seen.values())

MAC_ICON_SIZES = (16, 32, 128, 256, 512)

def mac_appicon(cat, folder, name, imgs):
    """5.INIX-560: the macOS icon set of ten PNGs (16, 32, 128, 256 and 512 pt at 1x and 2x), compared on macos--AppIcon."""
    want = {(f"{pt}x{pt}", f"{sc}x") for pt in MAC_ICON_SIZES for sc in (1, 2)}; got = {}
    for e in imgs:
        key = (e.get("size"), e.get("scale"))
        if set(e) - {"filename", "idiom", "scale", "size"} or e.get("idiom") != "mac" or key not in want or key in got or not e.get("filename"):
            raise CarError(folder, f"unsupported macOS icon entry {e}: the ten PNGs of 16, 32, 128, 256 and 512 pt at 1x and 2x, one each, are supported")
        got[key] = e
    if set(got) != want: raise CarError(folder, "unsupported macOS icon set: all ten sizes must be present")
    ident = cat.facet(name, 220, 6, 1, 1, 63)
    cat.add((0, 0, 1, 0, 0, 0, ident, 85, 218), multisize_csi(name, [(pt, pt, i + 1) for i, pt in enumerate(MAC_ICON_SIZES)]))
    for i, pt in enumerate(MAC_ICON_SIZES):
        for sc in (1, 2):
            e = got[(f"{pt}x{pt}", f"{sc}x")]; w, h, rgba = read_png(folder, e, folder, (pt * sc, pt * sc))
            cat.bitmap((0, 0, sc, 0, 0, i + 1, ident, 85, 220), e["filename"], 0, w, h, sc * 100, rgba)
    cat.dim2 = True; note_appearances(cat, (0,), "icon")

def appicon(cat, folder, name):
    if cat.plat in ("tv", "vision"): raise CarError(folder, "app icons of tvOS and visionOS are written by tvcar.py and visioncar.py, not by this writer")
    imgs = icon_entries(folder, "mac" if cat.mac else "ios" if cat.ios else "watch")
    if cat.mac: return mac_appicon(cat, folder, name, imgs)
    single = [e for e in imgs if e.get("idiom") == "universal"]
    if single and cat.ios: return ios_appicon(cat, folder, name, single[0])
    if cat.ios: return ios_legacy_appicon(cat, folder, name, imgs)
    if single: return sized_appicon(cat, folder, name, imgs)
    groups, rows, marketing = {}, [], None  # group (role, subtype) -> dimension2 index, in the order of Contents.json
    for e in imgs:
        idiom = e.get("idiom")
        if idiom == "watch-marketing":
            if e.get("size") != "1024x1024" or e.get("scale") != "1x": raise CarError(folder, "the watch-marketing icon must be 1024x1024 at 1x")
            if not e.get("filename"): continue
            marketing = e; groups.setdefault(("marketing", None), len(groups) + 1); continue
        if idiom != "watch": raise CarError(folder, f"unsupported icon idiom '{idiom}' (watch and watch-marketing only)")
        slot = LEGACY_SLOTS.get((e.get("role"), e.get("subtype")))
        if not slot or e.get("scale") not in ("2x", "3x") or set(e) - {"filename", "idiom", "role", "scale", "size", "subtype"}:
            raise CarError(folder, f"unsupported watch icon entry (role {e.get('role')}, subtype {e.get('subtype')}, scale {e.get('scale')}): only the sizes measured against actool are supported")
        if not e.get("filename"): continue
        if e.get("size") not in (slot[1], "29x29") or (slot[2] and e["scale"] != f"{slot[2]}x"): raise CarError(folder, f"icon size {e.get('size')} at {e.get('scale')} does not fit role {e.get('role')} {e.get('subtype') or ''}".strip())
        groups.setdefault((e["role"], e.get("subtype")), len(groups) + 1); rows.append(e)
    # actool numbers the groups by ascending point size, whatever the order of Contents.json (4.INIX-185); the 1024 pt marketing icon comes last
    groups = {g: i + 1 for i, g in enumerate(sorted(groups, key=lambda g: pts(LEGACY_SLOTS[g][1])[0] if g in LEGACY_SLOTS else 1024))}
    if not rows: raise CarError(folder, "app icon holds no sized watch icon")
    subs = {LEGACY_SLOTS[(r["role"], r.get("subtype"))][0] for r in rows} | {0}  # the marketing icon has subtype 0
    marker = sum(1 << k for k in {1} | {int(r["scale"][0]) for r in rows})  # 4.INIX-403: one bit per scale present (2 at 1x, 4 at 2x, 8 at 3x): 6 for 2x-only sets, 14 once a 3x icon is there (examples/asset-oracle/s378-*, s403-*, w141-icon-*)
    ident = cat.facet(name, 220, marker, (1 << IDIOM_WATCH) | (1 << IDIOM_MARKETING if marketing else 0), subtype_mask(subs), (1 << (len(groups) + 1)) - 1)
    sizes = {}
    for e in rows:
        sub, sz, _ = LEGACY_SLOTS[(e["role"], e.get("subtype"))]; k = int(e["scale"][0]); px = round(pts(e["size"])[0] * k)
        w, h, rgba = read_png(folder, e, folder, (px, px)); idx = groups[(e["role"], e.get("subtype"))]
        cat.bitmap((0, 0, k, IDIOM_WATCH, sub, idx, ident, 85, 220), e["filename"], 0, w, h, k * 100, rgba)
        sizes.setdefault(sub, {})[idx] = (int(pts(e["size"])[0]), int(pts(e["size"])[1]), idx)
    for sub, d in sizes.items(): cat.add((0, 0, 1, IDIOM_WATCH, sub, 0, ident, 85, 218), multisize_csi(name, sorted(d.values(), key=lambda t: t[2])))
    cat.dim2 = True; loose_icons(cat, folder, name, rows)
    if marketing is None: return  # actool warns that the App Store needs it, and goes on (mo-u65lcr, zu-legnomk-watch)
    w, h, rgba = read_png(folder, marketing, folder, (1024, 1024)); idx = groups[("marketing", None)]
    cat.bitmap((0, 0, 1, IDIOM_MARKETING, 0, idx, ident, 85, 220), marketing["filename"], 0, w, h, 100, rgba)
    cat.add((0, 0, 1, IDIOM_MARKETING, 0, 0, ident, 85, 218), multisize_csi(name, [(1024, 1024, idx)]))

CHUNK_WAYS = 2  # rows of an LZFSE bitmap per chunk = height // CHUNK_WAYS; compile_catalogues sets 3 for watchOS in mode 27
SMALL_CHUNK = False  # all cars but those of the old watchOS writer: a bitmap is cut from CUT_PIXELS on (set by compile_catalogues)
CUT_PIXELS = 4096
def cut_parts(size):
    """In how many parts of whole rows actool cuts an LZFSE bitmap or texture of `size` bytes; the rows that are left are one more (mo-u65lcr: 43 sizes from 14000 to 26000 bytes in all captures, vs-cut)."""
    return 2 if size < 20480 else 3

LOOSE_FILES = {}  # file name -> PNG bytes of the last compile_catalogues call: the loose icons of an Icon Composer bundle (4.INIX-509), written by main

def compile_catalogues(docs, mdt="10.0", app_icon=None, comp=None, all_icons=False, platform="watchos"):
    """Return (Assets.car bytes or None when nothing is selected, partial Info.plist dict). Raises CarError."""
    global CHUNK_WAYS, SMALL_CHUNK
    if FORM[0] == "560":
        CHUNK_WAYS = 3 if (XCODE == 27 and platform in PLATFORMS) or platform in IOS_PLATFORMS + MAC_PLATFORMS else 2  # iOS and macOS cut in thirds in both modes (5.INIX-560); tvOS and visionOS: 2, as watchOS in Xcode 26 (not measured for these small cars)
        SMALL_CHUNK = platform in IOS_PLATFORMS + MAC_PLATFORMS + TV_PLATFORMS + VISION_PLATFORMS
    else: CHUNK_WAYS = 3 if XCODE == 27 and platform in PLATFORMS or platform in IOS_PLATFORMS else 2  # 4.INIX-608: the iOS actool cuts in thirds in both versions (the 1024 px icons of ios-whole-darktinted)
    COLOUR_CHECK[0] = platform in IOS_PLATFORMS + (MAC_PLATFORMS if FORM[0] == "560" else ())  # 4.INIX-608: PNG colour chunks not compared are refused
    OLD_KEYS[0] = FORM[0] == "560" and platform in IOS_PLATFORMS + MAC_PLATFORMS  # the BITMAPKEYS rule the 5.INIX-560 iOS and macOS runs were measured with; tvOS and visionOS take the 4.INIX-504 one
    try: return _compile_catalogues(docs, mdt, app_icon, comp, all_icons, platform)
    finally: CHUNK_WAYS, SMALL_CHUNK = 2, False; COLOUR_CHECK[0] = False; OLD_KEYS[0] = False

def _compile_catalogues(docs, mdt, app_icon, comp, all_icons, platform):
    if platform not in PLATFORMS + IOS_PLATFORMS + MAC_PLATFORMS + TV_PLATFORMS + VISION_PLATFORMS: raise CarError(docs[0] if docs else ".", f"unsupported platform '{platform}' (watchos, watchsimulator, iphoneos, iphonesimulator, macosx)")
    ios = platform in IOS_PLATFORMS + TV_PLATFORMS + VISION_PLATFORMS  # the iOS key format and writers
    mac = platform in MAC_PLATFORMS
    if ios and (comp or all_icons): raise CarError(docs[0] if docs else ".", "unsupported option for iOS: only a single-size app icon and image sets are written")
    cat, partial, found = Cat(ios, mac), {}, {"appicon": [], "comp": []}
    if platform in TV_PLATFORMS: cat.plat = "tv"
    if platform in VISION_PLATFORMS: cat.plat = "vision"
    for doc in docs:
        if not os.path.isdir(doc): raise CarError(doc, "asset catalogue not found")
        if doc.rstrip("/").endswith(".icon"):  # 4.INIX-503: an Icon Composer bundle given as an input of its own, like actool
            if not ios: raise CarError(doc, "Icon Composer .icon bundles are written for iOS only")
            found["appicon"].append((os.path.splitext(os.path.basename(doc.rstrip("/")))[0], doc)); continue
        for n in sorted(os.listdir(doc)):
            p = os.path.join(doc, n); stem, ext = os.path.splitext(n)
            if not os.path.isdir(p): continue
            if ext == ".imageset": (ios_imageset if ios else mac_imageset if mac and FORM[0] == "560" else imageset)(cat, p, stem)
            elif ext == ".colorset" and (ios or mac and FORM[0] == "560"): ios_colorset(cat, p, stem)
            elif ext == ".appiconset": found["appicon"].append((stem, p))
            elif ext == ".complicationset" and not ios: found["comp"].append((stem, p))
            else: raise CarError(p, f"unsupported asset type '{ext or 'folder'}' ({n}); this watchOS writer compiles .imageset, .appiconset and .complicationset only (INIX-141)")
    for want, kind, fn in ((app_icon, "appicon", appicon), (comp, "comp", complication)):
        todo = [(s, p) for s, p in found[kind] if s == want or (kind == "appicon" and all_icons)]
        if want and not any(s == want for s, _ in found[kind]): raise CarError(docs[0], f"{'app icon' if kind == 'appicon' else 'complication'} '{want}' not found in the catalogue")
        for s, p in todo: (icon_composer if p.endswith(".icon") else fn)(cat, p, s)
    if app_icon: partial.update(icon_plist(cat, app_icon))
    if comp: partial["CLKComplicationDefaultImagesAssetName"] = comp
    LOOSE_FILES.clear(); LOOSE_FILES.update(cat.loose)
    if not cat.rend and not cat.bitmaps: return None, partial
    return write_car(cat, mdt, platform), partial

def icon_plist(cat, app_icon):
    """The partial Info.plist keys of an iOS or watchOS app icon."""
    partial = {"CFBundleIcons": {"CFBundlePrimaryIcon": {"CFBundleIconName": app_icon}}}
    if cat.ios: partial["CFBundleIcons~ipad"] = {"CFBundlePrimaryIcon": {"CFBundleIconName": app_icon}}
    if getattr(cat, "icon_files", False) or cat.appearances:  # appearances: Icon Composer, where actool lists the flattened PNGs it writes next to the car
        files = [(float(m[1].partition("x")[0]), m[1], bool(m[2])) for fn in cat.loose or (f"{app_icon}60x60@2x.png", f"{app_icon}76x76@2x~ipad.png") if (m := re.fullmatch(re.escape(app_icon) + r"([\d.]+x[\d.]+)(?:@\dx)?(~ipad)?\.png", fn))]
        plain, pad = ([app_icon + n for _, n in sorted({(pt, n) for pt, n, own in files if own == kind})] for kind in (False, True))
        for key, names in (("CFBundleIcons", plain), ("CFBundleIcons~ipad", pad and plain + [n for n in pad if n not in plain])):  # no names for an iPad without a file of its own (mo-u65lcr: l-phone, sl-look3-ios)
            if key in partial and names: partial[key]["CFBundlePrimaryIcon"]["CFBundleIconFiles"] = names
    for idiom, k in ((IDIOM_PHONE, "CFBundleIcons"), (IDIOM_PAD, "CFBundleIcons~ipad")) if cat.ios and cat.only else ():
        if idiom not in cat.only and not any(r[0][3] == idiom for r in cat.rend):  # a device that is no target of the run and has no image gets no name (mo-u65lcr: zu-one-iphone, zu-one-ipad, zu-ipad-ios, zv-gone3-ios)
            icon = partial[k]["CFBundlePrimaryIcon"]; del icon["CFBundleIconName"]
            if not icon: del partial[k]
    return partial

def write_car(cat, mdt, platform):
    all_rend = cat.finish(); kf = list(KEYFORMAT_MAC if cat.mac else KEYFORMAT)  # finish first: it decides whether dimension1 is needed
    if cat.dim2: kf.insert(kf.index(11) if cat.mac else 5, 9)  # macOS: dimension2 sits before the layer
    if cat.dim1: kf.insert(kf.index(17), 8)
    if cat.gamut: kf.insert(kf.index(17), 24)
    pos = {7: 0, 13: 1, 12: 2, 15: 3, 16: 4, 9: 5, 8: 6, 17: 7, 1: 8, 2: 9, 24: 10, 3: 11, 11: 12}
    pack = lambda k: struct.pack(f"<{len(kf)}H", *[(k + (0,) * (13 - len(k)))[pos[t]] for t in kf])
    rend = sorted(((pack(k), d) for k, d in all_rend), key=lambda t: t[0])
    if len(rend) > 500: raise CarError(".", "too many renditions for one B-tree page")
    hdr = bytearray(436); hdr[0:4] = b"RATC"; core = IOS_COREUI if cat.plat == "ios" else COREUI if cat.plat in ("tv", "vision") else IOS_COREUI if cat.ios else COREUI; struct.pack_into("<IIII", hdr, 4, core, STORAGE, 0, len(rend))
    meta = bytearray(1028); meta[0:4] = b"META"
    if cat.catalyst:  # 10.INIX-544: the Mac Catalyst car carries the strings of the macOS actool (catalystcar.py)
        stamp(hdr, meta, CAT_COREUI, CAT_CAR, CAT_AUTHOR, CAT_THEME, False)
    elif cat.mac: stamp(hdr, meta, core, "@(#)PROGRAM:CoreUI  PROJECT:CoreUI-969 [LAR]", X26_AUTHOR_MAC, X26_THEME_MAC, False)  # 5.INIX-560: the CoreUI 969 build of the macOS runner (Xcode 26 oracle)
    else: stamp(hdr, meta, core, f"@(#)PROGRAM:CoreUI  PROJECT:CoreUI-{core}" + ("" if cat.plat in ("tv", "vision") else ".1"), X26_AUTHOR, X26_THEME_TV_VISION if cat.plat in ("tv", "vision") else X26_THEME_IOS if cat.ios else X26_THEME_WATCH, cat.plat == "ios")
    struct.pack_into("<III", hdr, 424, *(PLAT_META[cat.plat][1] if cat.plat in PLAT_META else (2, 1, 1 if cat.mac and not cat.catalyst else 2)))
    for off, s in ((260, mdt), (516, cat.catalyst or ("macosx" if cat.mac else PLAT_META[cat.plat][0] if cat.plat in PLAT_META else "ios" if cat.ios else "watch"))): meta[off:off + len(s)] = s.encode()
    if cat.thinning: meta[4:4 + len(cat.thinning)] = cat.thinning.encode()  # 10.INIX-544: the ThinningParameters string of a thinned (Mac Catalyst, iPad) car
    facets = sorted(((file_spelling(n), f) for n, f in cat.facets.items()), key=lambda t: t[0].encode())
    fval = lambda f: struct.pack("<HHH", 0, 0, 3) + struct.pack("<HHHHHH", 1, f[0], 2, f[1], 17, f[2])
    if FORM[0] == "608":
        appear = [(n.encode(), struct.pack("<H", v)) for n, v in ((("ISAppearanceTintable", 10), ("UIAppearanceAny", 0), ("UIAppearanceDark", 1), ("UIAppearanceLight", 4)) if cat.appearances else
                  (("ISAppearanceTintable", 10),) * getattr(cat, "tint", False) + (("UIAppearanceAny", 0),) + (("UIAppearanceDark", 1),) * cat.dark)]  # 4.INIX-608: a tinted single-size iOS icon adds ISAppearanceTintable
    else:
        appear = [(n.encode(), struct.pack("<H", v)) for n, v in ((("ISAppearanceTintable", 10), ("UIAppearanceAny", 0), ("UIAppearanceDark", 1), ("UIAppearanceLight", 4)) if cat.appearances else (("UIAppearanceAny", 0), ("UIAppearanceDark", 1)) if cat.dark else (("UIAppearanceAny", 0),))]
        if cat.ios and not cat.appearances and not cat.dark and cat.app_values - {0}:
            have = tuple(sorted(cat.app_values)); order = IOS_APPEARANCE_ALLOC.get((XCODE, "ios", tuple(sorted(cat.kinds)), have))
            if order is None: raise CarError(".", f"unsupported set of appearances {have} with assets of the kinds {sorted(cat.kinds)}: the allocation order of their names was measured for a few catalogues only")
            appear = [(IOS_APPEARANCE_NAMES[v].encode(), struct.pack("<H", v)) for v in order]
        if cat.mac and not cat.catalyst and cat.app_values - {0}:
            have = tuple(sorted(cat.app_values)); order = IOS_APPEARANCE_ALLOC.get((XCODE, "mac", tuple(sorted(cat.kinds)), have))
            if order is None: raise CarError(".", f"unsupported set of appearances {have} with assets of the kinds {sorted(cat.kinds)}: the allocation order of their names was measured for a few catalogues only")
            appear = [(MAC_APPEARANCE_NAMES[v].encode(), struct.pack("<H", v)) for v in order]
        elif cat.mac and not cat.catalyst: appear = []  # a macOS car without appearance variants has no APPEARANCEKEYS tree
    # block order as actool lays it out: header + leaf of each tree, then key/value pairs, KEYFORMAT, metadata, BITMAPKEYS
    has_ap = bool(appear)  # a macOS car without appearance variants has no APPEARANCEKEYS tree
    B = [("CARHEADER", bytes(hdr)), ("RENDITIONS", None), (None, None), ("FACETKEYS", None), (None, None)] + ([("APPEARANCEKEYS", None), (None, None)] if has_ap else [])
    nxt = len(B) + 1
    def pairs(items):
        nonlocal nxt
        out = []
        for k, v in items: out.append((nxt + 1, nxt)); B.append((None, k)); B.append((None, v)); nxt += 2
        return out
    # 10.INIX-544: Xcode 27 allocates the blocks of the Dark appearance before those of Any when the deployment target is 27 (the tree stays in key order)
    ap_e = pairs(appear[::-1])[::-1] if XCODE == 27 and cat.dark and str(mdt).split('.')[0] == '27' else pairs(appear)  # only at deployment 27 (Xcode 27 at 26.0 keeps Any first)
    ap_sorted = sorted(range(len(appear)), key=lambda i: appear[i][0]); ap_e = [ap_e[i] for i in ap_sorted]; appear = [appear[i] for i in ap_sorted]  # 5.INIX-560: the tree is sorted by name
    fc_e = pairs([(n.encode(), fval(f)) for n, f in facets])
    B.append(("KEYFORMAT", b"tmfk" + struct.pack("<II", 0, len(kf)) + b"".join(struct.pack("<I", t) for t in kf))); nxt += 1
    rn_e = rendition_pairs(pairs, rend)
    B.append(("EXTENDED_METADATA", bytes(meta))); nxt += 1
    def put(i, name, entries, keys, bs, flag=0):
        same = len(keys) > 0 and len({len(k) for k in keys}) == 1
        B[i] = (name, tree(i + 2, bs, len(entries), flag, len(keys[0]) if same else 0xFFFFFFFF))
        B[i + 1] = (None, leaf(entries, bs, keys if same else None))
    put(1, "RENDITIONS", rn_e, [k for k, _ in rend], 4096); put(3, "FACETKEYS", fc_e, [n.encode() for n, _ in facets], 4096); (put(5, "APPEARANCEKEYS", ap_e, [k for k, _ in appear], 4096) if has_ap else None)
    n = len(kf); bm = []
    for ident in bitmap_order(rend, kf, cat.bmk, bool(cat.catalyst)):
        marker, im, sm, dm = cat.bmk[ident]
        masks = ([dm] if cat.dim2 else []) + ([1] if cat.dim1 else [])  # one mask per dimension in key order; dimension1 always reads 1 in the actool cars
        if cat.mac: bm.append((ident, struct.pack(f"<{12 + len(masks)}I", 1, 0, 4 * n + 4, n, 0xFFFFFFFF, 1, 0xFFFFFFFF, 0xFFFFFFFF, 1, 0xFFFFFFFF, *masks, 1, marker))); continue  # macOS: the scale bit set is the last word
        bm.append((ident, struct.pack(f"<{12 + len(masks)}I", *([1, 0, 4 * n + 4, n, 0xFFFFFFFF, 1, marker, im, sm] + masks + [0xFFFFFFFF] * 3))))
    hi = len(B) + 1; B.append(("BITMAPKEYS", None)); B.append((None, None))
    ents = []
    for ident, v in bm: B.append((None, v)); ents.append((len(B), ident))
    ents.sort(key=lambda e: e[1])
    B[hi - 1] = ("BITMAPKEYS", tree(hi + 1, 1024, len(bm), 1, 0)); B[hi] = (None, leaf(ents, 1024))
    return bom(B)

def main(argv):
    docs, o, i = [], {}, 0
    valued = {"--compile", "--minimum-deployment-target", "--app-icon", "--complication", "--platform", "--output-partial-info-plist"}
    while i < len(argv):
        a = argv[i]
        if a in valued and i + 1 < len(argv): o[a] = argv[i + 1]; i += 2
        elif a == "--include-all-app-icons": o[a] = True; i += 1
        elif a == "--xcode" and i + 1 < len(argv): set_xcode(argv[i + 1]); i += 2
        elif a.startswith("--"): sys.exit(f"watchcar: unknown option {a}")
        else: docs.append(a); i += 1
    if not docs or "--compile" not in o: sys.exit(__doc__)
    try: car, partial = compile_catalogues(docs, o.get("--minimum-deployment-target", "10.0"), o.get("--app-icon"), o.get("--complication"), "--include-all-app-icons" in o, o.get("--platform", "watchos"))
    except CarError as e: print(e, file=sys.stderr); return 1
    os.makedirs(o["--compile"], exist_ok=True)
    if car: open(os.path.join(o["--compile"], "Assets.car"), "wb").write(car)
    for fn, data in LOOSE_FILES.items(): open(os.path.join(o["--compile"], fn), "wb").write(data)
    if "--output-partial-info-plist" in o: plistlib.dump(partial, open(o["--output-partial-info-plist"], "wb"), fmt=plistlib.FMT_XML)
    return 0

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
