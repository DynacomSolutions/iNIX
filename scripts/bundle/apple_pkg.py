#!/usr/bin/env python3
"""Apple's flat installer package of one app, byte for byte on Linux (mo-hoxru0): `productbuild --component App.app /Applications OUT.pkg` and `pkgbuild --component`.

  python3 -I apple_pkg.py verify PKG...     take each package apart, build it again from its inputs and compare every byte
  python3 -I apple_pkg.py --self-test

The package is a function of the app and of a few facts about the Mac that packed it. Its layers:
  Payload       cpio (odc) in gzip. Members count from inode 0 on device 0 in the order APFS returns names (ditto_zip.order_key); a directory has entries + 2 links; NUL
                padding to 512 bytes; a gzip header without time, zlib level 6.
  Bom           a block store with a best-fit allocator and B-trees of 4096-byte pages (Bom below). A directory has the size 32 * links. A Mach-O file lists its slices.
                With --component the entry "." is all zero.
  PackageInfo   numberOfFiles counts every path below "." (directories and links too); installKBytes is the sum of the Bom sizes, rounded down. No final newline.
  Distribution  (productbuild) the title is CFBundleName, the host architectures are those of the executable, the version is its leading numbers.
  xar           top-level files newest first, the files of a component folder have their name twice, zlib level 9; the table of contents ends with a sync flush.
Facts of the Mac, taken as inputs: times, the user, inode and device numbers, the links of the folder around the app, FinderCreateTime (Apple writes stray memory there)
and the signature. Our own packages use fixed values for them, so one app gives one file.

Measured, not guessed: `verify` rebuilds the public packages listed in parity_oracles.json. pkgbuild --root leaves .DS_Store files out, and verify knows this form too.
Extended attributes are AppleDouble files ("._name") in the Payload: verify knows them, and write() packs those that the app has as files.
Not covered: scripts and resources in our own packages, the signature container (rcodesign writes it). No public package has hard-linked files: scripts/ci/macos27_verify.sh asks a Mac.
"""
import argparse, gzip, hashlib, os, plistlib, re, shutil, stat, struct, sys, tempfile, time, xml.etree.ElementTree as ET, zlib
from xml.sax.saxutils import escape
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import archive, ditto_zip
from common import CPU, make_fat, make_macho, slices

GENERATOR = "InstallCmds-864 (25A354)"  # the tool of docs/research/oracle/productbuild-component.txt (macOS 26.0)
PAGE = 510  # entries of a 4096-byte tree page


class Entry:
    """One path of the payload: "." or "./name...". data: file content or link target (bytes), None for a directory. nlink: links of a directory (set by ordered())."""
    __slots__ = ("path", "mode", "mtime", "data", "uid", "gid", "nlink")

    def __init__(self, path, mode, mtime, data=None, uid=0, gid=0, nlink=None):
        self.path, self.mode, self.mtime, self.data, self.uid, self.gid, self.nlink = path, mode, int(mtime), data, uid, gid, nlink

    @property
    def double(self):
        """An AppleDouble file: the extended attributes of the file it is named after. pkgbuild puts it behind that file, and its row in the Bom is empty."""
        return self.data is not None and archive.apple_double(self.path, self.data)

    @property
    def size(self): return 32 * self.nlink if self.data is None else 0 if self.double else len(self.data)


def by_bytes(name): return name.encode("utf-8", "surrogateescape")


def ordered(entries, key=ditto_zip.order_key):
    """ENTRIES depth first from ".", siblings by KEY(name); the default is the order in which pkgbuild reads them from an APFS disk. Also sets the link counts."""
    kids = {}; by = {e.path: e for e in entries}
    if len(by) != len(entries) or "." not in by: raise ValueError("a payload has one entry per path, and '.'")
    for e in entries:
        if e.path == ".": continue
        parent = e.path.rpartition("/")[0]
        if parent not in by or by[parent].data is not None: raise ValueError("no directory entry for " + e.path)
        kids.setdefault(parent, []).append(e)
    for e in entries:
        if e.nlink is None: e.nlink = len(kids.get(e.path, ())) + 2 if e.data is None else 1
    def place(e): name = e.path.rpartition("/")[2]; return (key(name[2:]), 1) if e.double and key is ditto_zip.order_key else (key(name), 0)
    out = []; todo = [by["."]]
    while todo: e = todo.pop(); out.append(e); todo += sorted(kids.get(e.path, ()), key=place, reverse=True)
    return out


# ---------- Payload ----------
def payload(entries):
    out = []
    for i, e in enumerate(ordered(entries) + [None]):
        name = (e.path if e else "TRAILER!!!").encode("utf-8", "surrogateescape") + b"\0"; body = (e.data or b"") if e else b""
        if i > 0o777777 or len(body) > 0o77777777777: raise ValueError(f"{name.decode('utf-8', 'replace')[:-1]}: the Payload format holds 262,143 paths, and files of less than 8 GiB")
        out.append(b"070707" + b"%06o%06o%06o%06o%06o%06o%06o%011o%06o%011o" % (0, i, *((e.mode, e.uid, e.gid, e.nlink) if e else (0, 0, 0, 1)), 0, e.mtime if e else 0, len(name), len(body)) + name + body)
    raw = b"".join(out); raw += bytes(-len(raw) % 512)
    return b"\x1f\x8b\x08\0\0\0\0\0\0\3" + ditto_zip.deflate(raw) + struct.pack("<II", zlib.crc32(raw), len(raw) & 0xFFFFFFFF)


def read_payload(data):
    raw = gzip.decompress(data); out = []; p = 0
    while True:
        h = raw[p:p + 76]
        if h[:6] != b"070707": raise ValueError("the Payload is not an odc cpio archive")
        mode, uid, gid, nlink = (int(h[a:a + 6], 8) for a in (18, 24, 30, 36)); mtime, n, size = int(h[48:59], 8), int(h[59:65], 8), int(h[65:76], 8)
        name = raw[p + 76:p + 75 + n].decode("utf-8", "surrogateescape"); body = raw[p + 76 + n:p + 76 + n + size]; p += 76 + n + size
        if name == "TRAILER!!!": return out
        out.append(Entry(name, mode, mtime, None if stat.S_ISDIR(mode) else body, uid, gid, nlink))


# ---------- Bom ----------
def macho_slices(data):
    """[(cputype, cpusubtype, bytes)] of a 64-bit Mach-O or a fat file, else []."""
    if data[:4] == b"\xcf\xfa\xed\xfe" and len(data) >= 32: return [(*struct.unpack("<II", data[4:12]), data)]
    if data[:4] != b"\xca\xfe\xba\xbe" or not 0 < struct.unpack(">I", data[4:8])[0] < 20: return []  # a Java class file has a version number of 45 and more here
    return [(cpu, sub, data[off:off + size]) for cpu, sub, off, size, _ in struct.iter_unpack(">5I", data[8:8 + 20 * struct.unpack(">I", data[4:8])[0]])]


def bom_row(e, zero=False):
    """What the Bom holds about one path (zero: the "." of a --component package)."""
    if zero: return struct.pack(">BBHHIIIIBII", 2, 1, 1, 0, 0, 0, 0, 0, 1, 0, 0)
    if e.double: return struct.pack(">BBHHIIIIBII", 1, 1, 1, e.mode, 0, 0, 0, 0, 1, 0, 0)
    kind = 2 if e.data is None else 3 if stat.S_ISLNK(e.mode) else 1; parts = macho_slices(e.data) if kind == 1 else []
    row = struct.pack(">BBHHIIIIBI", kind, 1, 0xF | (0x2000 if e.data[:1] == b"\xca" else 0x1000) if parts else 0xF, e.mode, e.uid, e.gid, e.mtime, e.size, 1, archive.cksum(e.data or b"") if kind != 2 else 0)
    if parts: row += struct.pack(">BI", 1, len(parts)) + b"".join(struct.pack(">IIII", cpu, sub, len(d), archive.cksum(d)) for cpu, sub, d in parts)
    if kind == 3: row += struct.pack(">I", len(e.data) + 1) + e.data + b"\0"
    return row + bytes(4 if kind == 2 else 8)


class Tree:
    """A B-tree of one Bom variable: pages of (value block, key block), split 256 / 255 when entry 511 arrives."""
    def __init__(self, store, name, page=4096):
        self.store, self.page, self.count = store, page, 0; self.id = store.new(); store.var(name, self.id); self.leaves = [(store.new(), [])]; self.root = None; self.write()

    def add(self, order, value, key):
        import bisect
        i = 0
        while i < len(self.leaves) - 1 and order > self.leaves[i][1][-1][0]: i += 1
        rows = self.leaves[i][1]; bisect.insort(rows, (order, value, key)); self.count += 1
        if len(rows) > PAGE:
            self.leaves.insert(i + 1, (self.store.new(), rows[256:])); del rows[256:]
            if self.root is None: self.root = self.store.new()
            if len(self.leaves) > PAGE: raise ValueError("a Bom of more than two tree levels is not known")

    def write(self, count=None):
        for i, (block, rows) in enumerate(self.leaves):
            head = struct.pack(">HHII", 1, len(rows), self.leaves[i + 1][0] if i + 1 < len(self.leaves) else 0, self.leaves[i - 1][0] if i else 0)
            self.store.put(block, (head + b"".join(struct.pack(">II", v, k) for _, v, k in rows)).ljust(self.page, b"\0"))
        if self.root is not None:
            body = b"".join(struct.pack(">II", block, rows[-1][2]) for block, rows in self.leaves[:-1]) + struct.pack(">I", self.leaves[-1][0])
            self.store.put(self.root, (struct.pack(">HHII", 0, len(self.leaves) - 1, 0, 0) + body).ljust(self.page, b"\0"))
        self.store.put(self.id, self.head(self.root or self.leaves[0][0], self.page, self.count if count is None else count))

    @staticmethod
    def head(child, page, count): return b"tree" + struct.pack(">IIIIB", 1, child, page, count, 0)


class Store:
    """The file: numbered blocks and named variables. A block goes to the smallest free range that holds it (of equal ones the newest), else to the end of the file."""
    def __init__(self): self.buf = bytearray(512); self.free = []; self.blocks = [(0, 0)]; self.vars = []; self.at = None; self.index = None

    def release(self, at, size):
        i = 0
        while i < len(self.free) and self.free[i][1] < size: i += 1
        self.free.insert(i, (at, size))

    def place(self, data, size=None):
        size = len(data) if size is None else size
        for i, (at, have) in enumerate(self.free):
            if have >= size:
                del self.free[i]
                if have > size: self.release(at + size, have - size)
                break
        else: at = len(self.buf); self.buf += bytes(size)
        self.buf[at:at + len(data)] = data; return at, size

    def new(self): self.blocks.append((0, 0)); return len(self.blocks) - 1

    def put(self, block, data):
        old = self.blocks[block]
        if old[1] == len(data): self.buf[old[0]:old[0] + old[1]] = data; return
        self.blocks[block] = self.place(data)
        if old[1]: self.release(*old)

    def var(self, name, block):
        self.vars.append((block, name)); old = self.at
        self.at = self.place(struct.pack(">I", len(self.vars)) + b"".join(struct.pack(">IB", b, len(n)) + n for b, n in self.vars))
        if old: self.release(*old)

    def commit(self, more=0):
        """Write the block index, then the header that points to it."""
        slots = 32768
        while len(self.blocks) > slots // 12: slots *= 2
        slots //= 12; old = self.index; self.index = self.place(b"", 4 + 8 * slots + 4 + 8 * (len(self.free) + 2))
        if old: self.release(*old)
        body = struct.pack(">I", slots) + b"".join(struct.pack(">II", *b) for b in self.blocks).ljust(8 * slots, b"\0") + struct.pack(">I", len(self.free)) + b"".join(struct.pack(">II", *f) for f in self.free)
        self.buf[self.index[0]:sum(self.index)] = body.ljust(self.index[1], b"\0")
        self.buf[:32] = b"BOMStore" + struct.pack(">IIIIII", 1, sum(1 for b in self.blocks if b[1]) + more, *self.index, *self.at)


def bom(entries, component=True, links=True, dropped=()):
    """component: the form of --component (else pkgbuild --root). links: fill the hard-link index, as macOS 15 and 26 do; macOS 14 and 27 leave it empty.
    dropped: numbers of the paths that pkgbuild --root left out. It numbers each .DS_Store file, and then removes it: the number stays unused, the blocks become free space."""
    rows = ordered(entries)
    if component: rows.sort(key=lambda e: by_bytes(e.path))  # by the whole path, so "a-b/c" comes before "a/b"; the hard-link index below is depth first
    rows = [e for e in rows if not e.double] + [e for e in ordered(entries, by_bytes) if e.double]
    numbers = [i for i in range(1, len(rows) + len(dropped) + 1) if i not in dropped]; ids = {e.path: i for i, e in zip(numbers, rows)}; s = Store()
    info = s.new(); s.var(b"BomInfo", info); s.put(info, struct.pack(">III", 1, 1, 0)); paths, hard = Tree(s, b"Paths"), Tree(s, b"HLIndex")
    v = s.new(); s.var(b"VIndex", v); t, leaf = s.new(), s.new(); s.put(leaf, struct.pack(">HHII", 1, 0, 0, 0).ljust(128, b"\0")); s.put(t, Tree.head(leaf, 128, 0)); s.put(v, struct.pack(">IIIB", 1, t, 0, 0))
    Tree(s, b"Size64"); block = {}; gone = []; store = Entry(".DS_Store", 0o100644, 0, b"")
    for i, e in sorted([*zip(numbers, rows), *((i, store) for i in dropped)], key=lambda x: x[0]):
        parent, _, name = e.path.rpartition("/"); owner = ids.get(parent, 0); name = name.encode("utf-8", "surrogateescape")
        if e is store:
            gone.append([s.new() for _ in range(3)])
            for b, data in zip(gone[-1], (bom_row(e), bytes(4) + name + b"\0", bytes(8))): s.put(b, data)
            continue
        block[e.path] = b = s.new(); s.put(b, bytes(4) if component and i == 1 else bom_row(e)); f = s.new(); s.put(f, struct.pack(">I", owner) + name + b"\0")
        o = s.new(); s.put(o, struct.pack(">II", i, b)); paths.add((owner, name), o, f)
    if paths.root is None: paths.write()
    def index(row):
        t, leaf, key, value = (s.new() for _ in range(4)); s.put(leaf, struct.pack(">HHII", 1, 0, 0, 0).ljust(64, b"\0")); s.put(t, Tree.head(leaf, 64, 0))
        s.put(key, struct.pack(">I", row)); s.put(value, struct.pack(">I", t)); hard.add(row, value, key)
    for blocks in gone:
        index(blocks[0])
        for b in blocks: s.release(*s.blocks[b]); s.blocks[b] = (0xFFFFFFFF, 0xFFFFFFFF)
    for i, e in enumerate(ordered(entries, by_bytes)):
        index(block[e.path])
        if component and not i: s.put(block["."], bom_row(e, zero=True))
    total = {0: 0}
    for i, e in enumerate(rows):
        parts = macho_slices(e.data) if e.data is not None and stat.S_ISREG(e.mode) else []
        if not parts and (e.data is not None or (i > 0 if component else i == 0 and not links)): total[0] += e.size  # directories: all but "." with --component, none with --root ("." on macOS 14)
        for cpu, _, d in parts: total[cpu] = total.get(cpu, 0) + len(d)
    s.put(info, struct.pack(">III", 1, len(rows) + len(dropped) + 1, len(total)) + b"".join(struct.pack(">IIII", cpu, 0, n, 0) for cpu, n in total.items()))  # in the order of the paths: a --root package shows it, in the public --component packages it is also the sorted order
    if paths.root is not None: paths.write()
    s.commit(0 if links or paths.root is None else len(paths.leaves))  # macOS 14 counts the pages that a split made once more
    if links: hard.write(); s.commit()
    return bytes(s.buf)


# ---------- PackageInfo and Distribution ----------
def attr(v): return escape(v, {'"': "&quot;"})


def sizes(entries, component=True):
    """(numberOfFiles, installKBytes) of PackageInfo."""
    if component: return len(entries) - 1, sum(e.size for e in entries if e.path != ".") // 1024
    return len(entries), sum(-(-e.size // 512) for e in entries) // 2


def three(version):
    """The package version: the leading numbers of CFBundleShortVersionString, three of them (0.1.0-50 gives 0.1.0, 1.0 gives 1.0.0)."""
    return ".".join(((re.match(r"\d+(?:\.\d+)*", version) or [""])[0].split(".") + ["0", "0", "0"])[:3]) if re.match(r"\d", version) else "0.0.0"


def package_info(app, info, counts, location="/Applications", generator=GENERATOR, product=True, version=None, relocate=None):
    i = attr(info["CFBundleIdentifier"]); lines = [f'        <bundle id="{i}"/>']; block = lambda tag, full=True: [f"    <{tag}>", *lines, f"    </{tag}>"] if full else [f"    <{tag}/>"]
    return "\n".join(['<?xml version="1.0" encoding="utf-8"?>',
        f'<pkg-info overwrite-permissions="true" relocatable="false" identifier="{i}" postinstall-action="none" version="{attr(version or three(info["CFBundleShortVersionString"]))}" format-version="2" '
        f'generator-version="{attr(generator)}" install-location="{attr(location)}" auth="root"' + (' preserve-xattr="true">' if product else ">"),
        '    <payload numberOfFiles="%d" installKBytes="%d"/>' % counts,
        f'    <bundle path="./{attr(app)}" id="{i}" CFBundleShortVersionString="{attr(info["CFBundleShortVersionString"])}" CFBundleVersion="{attr(info["CFBundleVersion"])}"/>',
        *block("bundle-version"), *block("upgrade-bundle"), *block("update-bundle", False), *block("atomic-update-bundle", False), *block("strict-identifier"), *block("relocate", product if relocate is None else relocate), "</pkg-info>"]).encode()


def distribution(app, info, kbytes, hosts, location="/Applications"):
    i, short = attr(info["CFBundleIdentifier"]), attr(info["CFBundleShortVersionString"]); title = attr(info.get("CFBundleName") or app[:-4]); low = info.get("LSMinimumSystemVersion")
    volume = f'''    <volume-check>
        <allowed-os-versions>
            <os-version min="{attr(low)}"/>
        </allowed-os-versions>
    </volume-check>
''' if low else ""
    return f'''<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="2">
    <pkg-ref id="{i}">
        <bundle-version>
            <bundle CFBundleShortVersionString="{short}" CFBundleVersion="{attr(info["CFBundleVersion"])}" id="{i}" path="{attr(app)}"/>
        </bundle-version>
    </pkg-ref>
    <product id="{i}" version="{short}"/>
    <title>{title}</title>
    <options customize="never" require-scripts="false" hostArchitectures="{attr(hosts)}"/>
{volume}    <choices-outline>
        <line choice="default">
            <line choice="{i}"/>
        </line>
    </choices-outline>
    <choice id="default" title="{title}" versStr="{short}"/>
    <choice id="{i}" title="{title}" visible="false" customLocation="{attr(location)}">
        <pkg-ref id="{i}"/>
    </choice>
    <pkg-ref id="{i}" version="{three(info["CFBundleShortVersionString"])}" onConclusion="none" installKBytes="{kbytes}" updateKBytes="0">#{i}.pkg</pkg-ref>
</installer-gui-script>'''.encode()


# ---------- xar ----------
class Node:
    """One <file> of the table of contents. facts: the elements about the file on disk in Apple's order, or None (PackageInfo and Distribution are made in memory).
    lost: copies in front of the data that nothing refers to: productbuild stores a background again when the Distribution names it for the light and the dark appearance."""
    def __init__(self, id, name, data=None, facts=None, packed=True): self.id, self.name, self.data, self.facts, self.packed, self.kids, self.at, self.lost = id, name, data, facts, packed, [], 0, 0


def facts(when, mode=0o644, birth="1970-01-01T00:00:00"):
    t = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when))
    return ([("FinderCreateTime", [("nanoseconds", "0"), ("time", birth)])] if birth else []) + [("ctime", t), ("mtime", t), ("atime", t), ("group", "wheel"), ("gid", "0"), ("user", "root"), ("uid", "0"),
                                                                                                ("mode", "%04o" % mode), ("deviceno", "0"), ("inode", "0")]


def xar(tops, created, signature="", signed=b"", names=1):
    """The file. tops: nodes in the order they were added. signature: the XML after the checksum, signed: the bytes it points to (both empty without a signature).
    names: how often a top-level file has its name. Each tool that writes the archive again (productsign) adds the name once more."""
    heap = bytearray(20) + signed
    def store(n):
        for k in n.kids: store(k)
        if n.data is not None: n.stored = zlib.compress(n.data, 9) if n.packed else n.data; heap.extend(n.stored * n.lost); n.at = len(heap); heap.extend(n.stored)
    for n in tops: store(n)
    out = ['<?xml version="1.0" encoding="UTF-8"?>\n<xar>\n <toc>\n', f"  <creation-time>{created}</creation-time>\n", '  <checksum style="sha1">\n   <offset>0</offset>\n   <size>20</size>\n  </checksum>\n', signature]
    def tag(d, name, value):
        if isinstance(value, list): out.append(" " * d + f"<{name}>\n"); [tag(d + 1, *v) for v in value]; out.append(" " * d + f"</{name}>\n")
        else: out.append(" " * d + f"<{name}>{escape(value)}</{name}>\n")
    def show(n, d, folder=""):
        out.append(" " * d + f'<file id="{n.id}">\n'); p = " " * (d + 2)
        if n.data is not None:
            enc = p + '<encoding style="application/%s"/>\n' % ("x-gzip" if n.packed else "octet-stream"); pos = p + f"<offset>{n.at}</offset>\n"; size = p + f"<size>{len(n.data)}</size>\n"
            out.append(" " * (d + 1) + "<data>\n" + p + f"<length>{len(n.stored)}</length>\n" + (pos + size + enc if n.packed else enc + pos + size)
                       + "".join(p + f'<{k}-checksum style="sha1">{hashlib.sha1(v).hexdigest()}</{k}-checksum>\n' for k, v in (("extracted", n.data), ("archived", n.stored))) + " " * (d + 1) + "</data>\n")
        for f in n.facts or (): tag(d + 1, *f)
        tag(d + 1, "type", "file" if n.data is not None else "directory")
        for _ in range(names + folder.endswith(".pkg")): tag(d + 1, "name", n.name)
        for k in n.kids: show(k, d + 1, n.name)
        out.append(" " * d + "</file>\n")
    for n in reversed(tops): show(n, 2)
    toc = ("".join(out) + " </toc>\n</xar>\n").encode(); z = zlib.compressobj(9); packed = z.compress(toc) + z.flush(zlib.Z_SYNC_FLUSH) + z.flush()
    heap[:20] = hashlib.sha1(packed).digest(); return struct.pack(">4sHHQQI", b"xar!", 28, 1, len(packed), len(toc), 1) + packed + bytes(heap)


# ---------- our packages ----------
def scan(app, when):
    """The entries of an installed app. Modes as archive.store_modes: every user can read what root installs (App Store Connect refuses other packages, error 90255)."""
    out = [Entry(".", 0o40755, when)]
    def add(p, path):
        st = os.lstat(p)
        if stat.S_ISLNK(st.st_mode): out.append(Entry(path, stat.S_IFLNK | 0o755, when, os.fsencode(os.readlink(p)))); return
        mode = archive.store_modes([(path, st.st_mode, 0, None)])[0][1]
        if stat.S_ISDIR(mode):
            out.append(Entry(path, mode, when))
            for n in sorted(os.listdir(p)): add(os.path.join(p, n), path + "/" + n)
        elif stat.S_ISREG(mode):
            with open(p, "rb") as f: out.append(Entry(path, mode, when, f.read()))
        else: raise ValueError(p + " is not a file, a directory or a symlink")
    add(app, "./" + os.path.basename(app)); return out


def host_architectures(exe):
    """The host architectures a Distribution names for the executable; both when the app has none (Apple's tool was not asked)."""
    if not os.path.isfile(exe): return "arm64,x86_64"
    names = {s[0].split(".")[0].replace("arm64e", "arm64") for s in slices(exe)}; return ",".join(a for a in ("arm64", "x86_64") if a in names) or "arm64,x86_64"


def write(app, out, product=True, version=None, when=None, location="/Applications", generator=GENERATOR, relocate=None):
    """Pack the macOS APP for LOCATION. product: as `productbuild --component` (what the Mac App Store reads), else one component as `pkgbuild --component`. Unsigned.
    when: one time for everything; default SOURCE_DATE_EPOCH, else 2025-01-01."""
    app = app.rstrip("/"); name = os.path.basename(app); when = int(when if when is not None else os.environ.get("SOURCE_DATE_EPOCH") or archive.EPOCH)
    with open(os.path.join(app, "Contents/Info.plist"), "rb") as f: info = plistlib.load(f)
    entries = scan(app, when); body, book = payload(entries), bom(entries); counts = sizes(entries)
    pi = package_info(name, info, counts, location, generator, product, version, relocate=relocate); parts = [Node(2, "Bom", book, facts(when)), Node(3, "Payload", body, facts(when), packed=False), Node(4, "PackageInfo", pi)]
    if product:
        folder = Node(1, info["CFBundleIdentifier"] + ".pkg", facts=facts(0, 0o700, birth=None)); folder.kids = parts
        tops = [folder, Node(5, "Distribution", distribution(name, info, counts[1], host_architectures(os.path.join(app, "Contents/MacOS", info.get("CFBundleExecutable", ""))), location))]
    else:
        for n in parts: n.id -= 1
        tops = parts
    data = xar(tops, time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(when)))
    with open(out, "wb") as f: f.write(data)
    return out


# ---------- XAR inspection ----------
MAX_XAR_TOC_COMPRESSED = 8 * 1024 * 1024    # 8 MiB hard cap
MAX_XAR_TOC_UNCOMPRESSED = 16 * 1024 * 1024  # 16 MiB hard cap
# Apple xar.h: XAR_CKSUM_NONE=0, XAR_CKSUM_SHA1=1, XAR_CKSUM_MD5=2, XAR_CKSUM_SHA256=3, XAR_CKSUM_SHA512=4
XAR_CKSUM_ALGOS = {
    1: ("sha1", 20),
    3: ("sha256", 32),
    4: ("sha512", 64),
}


def _parse_u64_field(text):
    """Parse a bounded ASCII non-negative integer field without risking ValueError on huge/Unicode digits."""
    s = (text or "").strip()
    if not s or not s.isascii() or not s.isdigit() or len(s) > 20:
        return None
    return int(s)


def validate_xar(path):
    """Validate a XAR flat package with bounded reads/decompression, digest check, and CMS bounds/tag check."""
    if not path or not os.path.isfile(path):
        return False, {"error": "file not found"}
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            file_size = f.tell()
            if file_size < 28:
                return False, {"error": "truncated XAR header"}
            f.seek(0)
            head = f.read(28)
            magic, hlen, ver, clen, ulen, cksum_alg = struct.unpack(">4sHHQQI", head)
            if magic != b"xar!":
                return False, {"error": "bad XAR magic"}
            if hlen < 28 or hlen > file_size:
                return False, {"error": "invalid XAR header length"}
            if clen == 0 or clen > MAX_XAR_TOC_COMPRESSED:
                return False, {"error": f"invalid compressed TOC length: {clen}"}
            if ulen == 0 or ulen > MAX_XAR_TOC_UNCOMPRESSED:
                return False, {"error": f"invalid uncompressed TOC length: {ulen}"}
            if hlen + clen > file_size:
                return False, {"error": "compressed TOC exceeds file bounds"}
            algo_info = XAR_CKSUM_ALGOS.get(cksum_alg)
            if algo_info is None:
                return False, {"error": f"unsupported XAR checksum algorithm: {cksum_alg}"}
            algo_name, digest_len = algo_info
            heap_start = hlen + clen
            heap_size = file_size - heap_start
            if heap_size < digest_len:
                return False, {"error": "truncated XAR checksum digest in heap"}

            f.seek(hlen)
            packed = f.read(clen)
            if len(packed) != clen:
                return False, {"error": "short read for compressed TOC"}
            f.seek(heap_start)
            digest_bytes = f.read(digest_len)
            if len(digest_bytes) != digest_len:
                return False, {"error": "short read for TOC digest"}
            actual_digest = hashlib.new(algo_name, packed).digest()
            if actual_digest != digest_bytes:
                return False, {"error": f"TOC {algo_name.upper()} checksum mismatch"}

            try:
                decomp = zlib.decompressobj()
                toc_bytes = decomp.decompress(packed, MAX_XAR_TOC_UNCOMPRESSED + 1)
                if decomp.unconsumed_tail:
                    return False, {"error": "uncompressed TOC exceeds maximum allowed size"}
                tail = decomp.flush(MAX_XAR_TOC_UNCOMPRESSED + 1 - len(toc_bytes))
                toc_bytes += tail
                if len(toc_bytes) > MAX_XAR_TOC_UNCOMPRESSED:
                    return False, {"error": "uncompressed TOC exceeds maximum allowed size"}
                if not decomp.eof:
                    return False, {"error": "compressed TOC stream did not reach EOF"}
                if len(toc_bytes) != ulen:
                    return False, {"error": f"TOC uncompressed length mismatch: got {len(toc_bytes)}, declared {ulen}"}
            except zlib.error as exc:
                return False, {"error": f"corrupt TOC stream: {exc}"}

            try:
                toc_text = toc_bytes.decode("utf-8")
                root = ET.fromstring(toc_text)
            except (UnicodeDecodeError, LookupError, ET.ParseError) as exc:
                return False, {"error": f"corrupt TOC XML: {exc}"}

            toc = root.find("toc")
            if toc is None:
                return False, {"error": "missing <toc> element"}
            sig_els = toc.findall("signature") + toc.findall("x-signature")
            sig_styles = []
            has_signature = False
            for sig in sig_els:
                style = (sig.get("style") or ("CMS" if sig.tag == "x-signature" else "")).upper()
                sig_off = _parse_u64_field(sig.findtext("offset"))
                sig_sz = _parse_u64_field(sig.findtext("size"))
                if sig_off is None or sig_sz is None:
                    return False, {"error": "signature element has invalid offset/size"}
                if sig_off < digest_len or sig_sz <= 0 or sig_off + sig_sz > heap_size:
                    return False, {"error": "signature offset/size out of heap bounds"}
                if style == "CMS":
                    f.seek(heap_start + sig_off)
                    first_byte = f.read(1)
                    if first_byte != b"\x30":
                        return False, {"error": "CMS signature payload does not begin with ASN.1 DER SEQUENCE (0x30)"}
                elif style == "RSA":
                    # Raw RSA signature bytes are non-DER; verified to be non-empty and within heap bounds above.
                    pass
                else:
                    return False, {"error": f"unsupported signature style: {style or '(missing)'}"}
                sig_styles.append(style)
                has_signature = True

            sig_style = "CMS" if "CMS" in sig_styles else (sig_styles[0] if sig_styles else None)
            return True, {
                "version": ver,
                "checksum_algo": algo_name,
                "has_signature": has_signature,
                "signature_style": sig_style,
                "signature_styles": sig_styles,
                "top_level_files": [el.findtext("name") for el in toc.findall("file")],
            }
    except OSError as exc:
        return False, {"error": f"I/O error: {exc}"}


# ---------- proof on Apple's packages ----------
def verify(path):
    """(True, note) when this file, taken apart, is built again to the same bytes. note names what was built from the payload and what was taken from the file."""
    with open(path, "rb") as f: data = f.read()
    archive.xar_read(data); clen = struct.unpack(">Q", data[8:16])[0]; text = zlib.decompress(data[28:28 + clen]).decode(); heap = data[28 + clen:]; made, taken = [], []
    if "\n <toc>" not in text: raise ValueError("signed by another tool: the table of contents is on one line")
    toc = ET.fromstring(text).find("toc"); cut = text.index("  </checksum>\n") + len("  </checksum>\n"); signature = text[cut:text.index("  <file ")]
    def node(el, d):
        x = el.find("data"); packed = x is not None and "gzip" in x.find("encoding").get("style"); body = at = raw = None
        if x is not None: at, n = int(x.findtext("offset")), int(x.findtext("length")); raw = heap[at:at + n]; body = zlib.decompress(raw) if packed else raw
        known = [(c.tag, [(k.tag, k.text) for k in c] if len(c) else c.text) for c in el if c.tag not in ("data", "type", "name", "file")]
        n = Node(el.get("id"), el.findtext("name"), body, known or None, packed); n.kids = [node(k, d + 1) for k in el.findall("file")]; n.old, n.raw = at, raw; return n
    tops = [node(el, 0) for el in toc.findall("file")][::-1]; first = min((n.old for t in tops for n in _all(t) if n.old is not None), default=20)
    stored = sorted((n for t in tops for n in _all(t) if n.old is not None), key=lambda n: n.old)
    for a, b in zip(stored, stored[1:]):
        gap = heap[a.old + len(a.raw):b.old]; b.lost = len(gap) // (len(b.raw) or 1)
        if gap != b.raw * b.lost or b.old < a.old + len(a.raw): raise ValueError("the files are not stored one after the other")
    tail = heap[max((n.old + len(n.raw) for t in tops for n in _all(t) if n.old is not None), default=len(heap)):]  # stapler puts the ticket after the last member
    for group in [t.kids for t in tops if t.kids] + [tops]:
        part = {n.name: n for n in group}
        if not {"Payload", "Bom", "PackageInfo"} <= set(part): continue
        entries = read_payload(part["Payload"].data); book = part["Bom"].data; pi = part["PackageInfo"].data.decode(); root = archive.bom_read(book)[0]; component = root[2] == 0
        if component: entries[0].uid = entries[0].gid = 0
        if any(e.data is not None and e.nlink > 1 for e in entries): raise ValueError("holds hard-linked files, and no public package showed how Apple stores them")
        links = _word(_var(book, b"HLIndex"), 16) > 0; skip = _skipped(book); part["Payload"].data = payload(entries[::-1]); part["Bom"].data = bom(entries[::-1], component, links, skip)
        made += ["Payload", "Bom" + f" ({len(skip)} .DS_Store left out)" * bool(skip)]
        counts = tuple(int(re.search(k + r'="(\d+)"', pi)[1]) for k in ("numberOfFiles", "installKBytes")); generator = re.search(r'generator-version="([^"]*)"', pi)[1]; location = re.search(r'install-location="([^"]*)"', pi)
        if counts != sizes(entries, component): return False, f"{path}: PackageInfo counts {counts}, expected {sizes(entries, component)}"
        app = next((e.path[2:] for e in entries if re.fullmatch(r"\./[^/]+\.app", e.path)), None); plist = next((e for e in entries if e.path == f"./{app}/Contents/Info.plist"), None); taken.append("PackageInfo")
        if component and plist:
            info = plistlib.loads(plist.data); product = "preserve-xattr" in pi; made.append(taken.pop()); version = None if product else re.search(r'none" version="([^"]*)"', pi)[1]
            part["PackageInfo"].data = package_info(app, info, counts, location[1], generator, product, version, relocate="<relocate>" in pi); d = next((t for t in tops if t.name == "Distribution"), None)
            if product and d:
                exe = next(e.data for e in entries if e.path == f"./{app}/Contents/MacOS/{info['CFBundleExecutable']}"); names = {CPU.get((c, s & 0xFF), "").replace("arm64e", "arm64") for c, s, _ in macho_slices(exe)}
                d.data = distribution(app, info, counts[1], ",".join(a for a in ("arm64", "x86_64") if a in names), location[1]); made.append("Distribution")
    if signature: taken.append("signature")
    if tail: taken.append("stapled ticket")
    taken += sorted({n.name for t in tops for n in (t.kids if t.name.endswith(".pkg") else [t])} - {"Payload", "Bom", "PackageInfo", *made})  # Distribution, Scripts, resources
    mine = xar(tops, toc.findtext("creation-time"), signature, heap[20:first], len(toc.find("file").findall("name"))) + tail; made.append("table of contents")
    note = f"{len(data)} bytes; built: {', '.join(made)}" + (f"; taken: {', '.join(taken)}" if taken else "")
    if mine == data: return True, note
    at = next((i for i, (a, b) in enumerate(zip(mine, data)) if a != b), min(len(mine), len(data))); return False, f"{note}; first difference at byte {at}, {len(mine)} bytes built"


def _all(node): return [node] + [n for k in node.kids for n in _all(k)]


def _word(data, at): return struct.unpack(">I", data[at:at + 4])[0]


def _block(book, i): at = _word(book, 16) + 4 + 8 * i; off = _word(book, at); return book[off:off + _word(book, at + 4)]


def _var(book, name):
    """The block of a Bom variable."""
    at = _word(book, 24); p = at + 4
    while p < at + _word(book, 28):
        block, n = struct.unpack(">IB", book[p:p + 5])
        if book[p + 5:p + 5 + n] == name: return _block(book, block)
        p += 5 + n
    raise ValueError("the Bom has no " + name.decode())


def _skipped(book):
    """The path numbers that a Bom does not use (see bom: dropped)."""
    page = _block(book, _word(_var(book, b"Paths"), 8)); used = set()
    while not page[1]: page = _block(book, _word(page, 12))
    while True:
        used |= {_word(_block(book, _word(page, 12 + 8 * i)), 0) for i in range(struct.unpack(">H", page[2:4])[0])}
        if not _word(page, 4): return sorted(set(range(1, _word(_var(book, b"BomInfo"), 4))) - used)
        page = _block(book, _word(page, 4))


# ---------- self-test ----------
def fixture(d, many=0):
    """A small app with a versioned framework (three links), a universal executable, an arm64 library and names whose APFS, byte and path orders differ."""
    app = os.path.join(d, "Demo-1.2.app"); fw = app + "/Contents/Frameworks/Kit.framework"; arm = make_macho("macosx"); intel = make_macho("macosx", cpu=(0x1000007, 3))
    info = {"CFBundleIdentifier": "dev.inix.demo", "CFBundleName": "Demo & Co", "CFBundleExecutable": "Demo", "CFBundlePackageType": "APPL", "CFBundleShortVersionString": "1.2-7", "CFBundleVersion": "34", "LSMinimumSystemVersion": "13.0"}
    files = {"Contents/Info.plist": plistlib.dumps(info), "Contents/PkgInfo": b"APPL????", "Contents/MacOS/Demo": make_fat([intel, arm]), "Contents/Resources/pt.lproj/x.strings": b"a", "Contents/Resources/pt-BR.lproj/x.strings": b"b",
             "Contents/Resources/pt/x": b"", "Contents/Resources/pt-BR/x": b"c" * 700, "Contents/Frameworks/Kit.framework/Versions/A/Kit": arm, "Contents/Frameworks/Kit.framework/Versions/A/Resources/Info.plist": b"<plist/>"}
    files.update({f"Contents/Resources/many/f{i:04d}": b"%d" % i for i in range(many)})
    for rel, body in files.items():
        q = os.path.join(app, rel); os.makedirs(os.path.dirname(q), exist_ok=True)
        with open(q, "wb") as f: f.write(body)
        os.chmod(q, 0o755 if body[:1] in (b"\xca", b"\xcf") else 0o644)
    for link, target in ((fw + "/Versions/Current", "A"), (fw + "/Kit", "Versions/Current/Kit"), (fw + "/Resources", "Versions/Current/Resources")): os.symlink(target, link)
    for dp, _, _ in os.walk(app): os.chmod(dp, 0o755)
    return app


def self_test():
    fails = []; n = 0
    def ok(good, what):
        nonlocal n; n += 1; print(("ok   " if good else "FAIL ") + what)
        if not good: fails.append(what)
    ref = ditto_zip.deflate_is_reference(); d = tempfile.mkdtemp(prefix="apple-pkg-", dir=os.environ.get("INIX_TEST_TMPDIR") or None); sha = lambda b: hashlib.sha256(b).hexdigest()
    try:
        app = fixture(d); out = os.path.join(d, "out.pkg"); read = lambda: open(out, "rb").read()
        write(app, out, when=1700000001); a = read(); files = archive.xar_read(a); c = "dev.inix.demo.pkg/"; pi, di = files[c + "PackageInfo"].decode(), files["Distribution"].decode()
        ok(sha(files[c + "Bom"]) == GOLD["bom"], "Bom: known bytes " + sha(files[c + "Bom"]))
        if ref: ok(sha(a) == GOLD["product"], "product: known bytes " + sha(a)); write(app, out, product=False, when=1700000001); ok(sha(read()) == GOLD["component"], "component: known bytes " + sha(read()))
        else: print("skip known bytes of the package: this Python has another zlib")
        for product in (True, False):
            write(app, out, product, when=1700000001); same, note = verify(out); ok(same, f"verify builds our own {'product' if product else 'component'} again: {note}")
        # macOS 27 productbuild emits empty <relocate/> in PackageInfo; verify round-trip reproduces it byte for byte
        write(app, out, product=True, when=1700000001, relocate=False)
        pi27 = archive.xar_read(read())[c + "PackageInfo"].decode()
        ok("<relocate/>" in pi27 and "<relocate><bundle" not in pi27, "package_info(product=True, relocate=False) emits empty <relocate/>")
        same, note = verify(out); ok(same, "verify builds macOS 27 product package (<relocate/>) again: " + note)
        raw = bytearray(read()); raw[-1] ^= 1
        with open(out, "wb") as f: f.write(raw)
        try: same = verify(out)[0]
        except (ValueError, zlib.error): same = False
        ok(not same, "verify refuses a damaged package")
        rows = {r[0]: r for r in archive.bom_read(files[c + "Bom"])}; cp = {x[0]: x for x in archive.cpio_list(gzip.decompress(files[c + "Payload"]))}
        ok(set(rows) == set(cp) and all(rows[k][7] == archive.cksum(cp[k][3]) for k in rows if rows[k][1] == 1), f"Bom and Payload hold the same {len(rows)} paths and checksums")
        count, kb = (int(re.search(k + r'="(\d+)"', pi)[1]) for k in ("numberOfFiles", "installKBytes"))
        ok(count == len(rows) - 1 and kb == sum(r[6] for r in rows.values()) // 1024 and f'installKBytes="{kb}"' in di, f"PackageInfo counts directories and links ({count}) and sums the Bom sizes ({kb} KB)")
        ok(rows["."][2:7] == (0, 0, 0, 0, 0) and rows["./Demo-1.2.app/Contents/Resources"][6] == 32 * 6, "'.' is all zero, a directory has 32 bytes per link")
        ok('version="1.2.0" format' in pi and "<title>Demo &amp; Co</title>" in di and 'version="1.2-7"/>' in di and not pi.endswith("\n"), "package version 1.2.0 from 1.2-7, title from CFBundleName, escaped")
        ok('hostArchitectures="arm64,x86_64"' in di and 'min="13.0"' in di, "architectures from the executable, minimum system from Info.plist")
        order = [x[0] for x in archive.cpio_list(gzip.decompress(files[c + "Payload"]))]; ok(order != sorted(order), "the Payload is in APFS order, not sorted")
        big = os.path.join(d, "big"); os.makedirs(big); entries = scan(fixture(big, 700), 1700000001)
        for component, links in ((True, True), (True, False), (False, True)):
            b = bom(entries, component, links); key = f"big-{int(component)}{int(links)}"; ok(sha(b) == GOLD[key] and len(archive.bom_read(b)) == len(entries), f"Bom of {len(entries)} paths (two tree levels), component={component} links={links}: known bytes {sha(b)}")
        attrs = os.path.join(big, "Demo-1.2.app/Contents/Resources/many/._f0003"); shutil.copyfile(os.path.join(big, "Demo-1.2.app/Contents/Info.plist"), attrs[:-7] + "._f0004")
        with open(attrs, "wb") as f: f.write(b"\0\5\x16\7" + bytes(60))
        write(os.path.join(big, "Demo-1.2.app"), out, when=1700000001); f = archive.xar_read(read()); names = [x[0].rpartition("/")[2] for x in archive.cpio_list(gzip.decompress(f[c + "Payload"]))]; rows = [r for r in archive.bom_read(f[c + "Bom"]) if "/._" in r[0]]
        ok(names.index("._f0003") == names.index("f0003") + 1 and sorted((r[6], r[7]) for r in rows)[0] == (0, 0) and len(rows) == 2 and rows[-1][6] + rows[0][6] > 0, "an AppleDouble file follows its file and has an empty Bom row; another ._ file is a plain file")
        same, note = verify(out); ok(same, "verify builds a package with extended attributes again: " + note)
        tops = [Node(2, "a", b"a" * 99, facts(1)), Node(3, "b", b"b" * 99, facts(1))]; tops[1].lost = 2; once = xar(tops[:1], "1970-01-01T00:00:00"); twice = xar(tops, "1970-01-01T00:00:00", names=2)
        ok(archive.xar_read(twice) == {"a": b"a" * 99, "b": b"b" * 99} and twice.endswith(tops[1].stored * 3) and not once.endswith(tops[0].stored * 2), "xar: copies that nothing refers to, and names repeated by each tool")
        b = bom(entries, False, True, [2, 90]); ok(_skipped(b) == [2, 90] and not _skipped(bom(entries)) and archive.bom_read(b) == archive.bom_read(bom(entries, False)), "two .DS_Store files left out: their numbers stay unused, the paths are the same")
        ok(sha(b) == GOLD["big-dropped"], "Bom without them: known bytes " + sha(b))
        for bad, why in ((entries + [entries[1]], "two entries"), ([e for e in entries if e.path != "."], "no '.'"), ([e for e in entries if not e.path.endswith("/many")], "a missing directory")):
            try: bom(bad); ok(False, f"{why} refused")
            except ValueError as e: ok(True, f"{why} refused ({e})")
        few = scan(app, 1700000001); few[-1].nlink = 2
        with open(out, "wb") as f: f.write(xar([Node(1, "Bom", bom(few), facts(1)), Node(2, "Payload", payload(few), facts(1), packed=False), Node(3, "PackageInfo", b"<pkg-info/>")], "1970-01-01T00:00:00"))
        try: verify(out); ok(False, "hard-linked files refused")
        except ValueError as e: ok("hard-linked" in str(e), f"hard-linked files refused ({e})")
        ok([three(v) for v in ("1.0", "0.1.0-50", "2.1.5.8", "7", "x")] == ["1.0.0", "0.1.0", "2.1.5", "7.0.0", "0.0.0"], "package version forms")
        # validate_xar checks (mo-03tg72)
        write(app, out, product=True, when=1700000001)
        xok, xinfo = validate_xar(out)
        ok(xok and not xinfo["has_signature"] and xinfo["signature_style"] is None, "validate_xar accepts unsigned product pkg")
        cms_der = b"\x30\x03\x02\x01\x00"
        signed_xar = os.path.join(d, "signed.pkg")
        with open(signed_xar, "wb") as f:
            f.write(xar([Node(1, "Distribution", b"<installer-gui-script/>")], "1970-01-01T00:00:00",
                        signature=f'  <signature style="CMS">\n   <offset>20</offset>\n   <size>{len(cms_der)}</size>\n  </signature>\n',
                        signed=cms_der))
        xok_s, xinfo_s = validate_xar(signed_xar)
        ok(xok_s and xinfo_s["has_signature"] and xinfo_s["signature_style"] == "CMS", "validate_xar detects valid CMS signature in XAR TOC")
        # Negative tests: corrupted TOC SHA-1, mismatched uncompressed length, unsupported checksum algo, invalid/non-DER signature
        raw_good = bytearray(open(out, "rb").read())
        magic, hlen, ver, clen, ulen, cksum_alg = struct.unpack(">4sHHQQI", raw_good[:28])
        bad_sha = bytearray(raw_good); bad_sha[hlen + clen] ^= 0xFF
        bad_sha_p = os.path.join(d, "bad-sha.pkg"); open(bad_sha_p, "wb").write(bad_sha)
        ok(not validate_xar(bad_sha_p)[0], "validate_xar rejects corrupted TOC SHA-1 digest")
        bad_ulen = bytearray(raw_good); struct.pack_into(">Q", bad_ulen, 16, ulen + 1)
        bad_ulen_p = os.path.join(d, "bad-ulen.pkg"); open(bad_ulen_p, "wb").write(bad_ulen)
        ok(not validate_xar(bad_ulen_p)[0], "validate_xar rejects mismatched uncompressed TOC length")
        bad_alg = bytearray(raw_good); struct.pack_into(">I", bad_alg, 24, 99)
        bad_alg_p = os.path.join(d, "bad-alg.pkg"); open(bad_alg_p, "wb").write(bad_alg)
        ok(not validate_xar(bad_alg_p)[0], "validate_xar rejects unsupported checksum algorithm")
        zero_sig_p = os.path.join(d, "zero-sig.pkg")
        with open(zero_sig_p, "wb") as f:
            f.write(xar([Node(1, "Distribution", b"<installer-gui-script/>")], "1970-01-01T00:00:00",
                        signature='  <signature style="CMS">\n   <offset>20</offset>\n   <size>0</size>\n  </signature>\n'))
        ok(not validate_xar(zero_sig_p)[0], "validate_xar rejects zero-size signature element")
        non_der_p = os.path.join(d, "nonder-sig.pkg")
        with open(non_der_p, "wb") as f:
            f.write(xar([Node(1, "Distribution", b"<installer-gui-script/>")], "1970-01-01T00:00:00",
                        signature='  <signature style="CMS">\n   <offset>20</offset>\n   <size>5</size>\n  </signature>\n',
                        signed=b"NOTDR"))
        ok(not validate_xar(non_der_p)[0], "validate_xar rejects non-DER CMS signature payload")
        # Dual-signature package (rcodesign 0.29.0 / Apple productsign): <signature style="RSA"> + <x-signature style="CMS">
        rsa_raw = b"\xAB\xCD\xEF\x01\x02\x03\x04\x05"  # non-0x30 raw RSA bytes
        dual_sig_xml = (
            f'  <signature style="RSA">\n   <offset>20</offset>\n   <size>{len(rsa_raw)}</size>\n  </signature>\n'
            f'  <x-signature style="CMS">\n   <offset>{20 + len(rsa_raw)}</offset>\n   <size>{len(cms_der)}</size>\n  </x-signature>\n'
        )
        dual_p = os.path.join(d, "dual-sig.pkg")
        with open(dual_p, "wb") as f:
            f.write(xar([Node(1, "Distribution", b"<installer-gui-script/>")], "1970-01-01T00:00:00",
                        signature=dual_sig_xml, signed=rsa_raw + cms_der))
        xok_d, xinfo_d = validate_xar(dual_p)
        ok(xok_d and xinfo_d["has_signature"] and xinfo_d["signature_style"] == "CMS" and xinfo_d["signature_styles"] == ["RSA", "CMS"],
           "validate_xar accepts dual RSA + CMS signature package")
        # SHA-256 (Apple xar.h XAR_CKSUM_SHA256 = 3) accepted, MD5 (= 2) rejected
        sha256_toc = b'<?xml version="1.0" encoding="UTF-8"?><xar><toc></toc></xar>'
        sha256_packed = zlib.compress(sha256_toc)
        sha256_digest = hashlib.sha256(sha256_packed).digest()
        sha256_p = os.path.join(d, "sha256.pkg")
        with open(sha256_p, "wb") as f:
            f.write(struct.pack(">4sHHQQI", b"xar!", 28, 1, len(sha256_packed), len(sha256_toc), 3) + sha256_packed + sha256_digest)
        xok_256, xinfo_256 = validate_xar(sha256_p)
        ok(xok_256 and xinfo_256["checksum_algo"] == "sha256", "validate_xar accepts SHA-256 (cksum_alg=3)")
        md5_alg = bytearray(raw_good); struct.pack_into(">I", md5_alg, 24, 2)
        md5_alg_p = os.path.join(d, "md5-alg.pkg"); open(md5_alg_p, "wb").write(md5_alg)
        ok(not validate_xar(md5_alg_p)[0], "validate_xar rejects MD5 (cksum_alg=2)")
        # Non-ASCII / oversized digit strings in signature offset/size must not raise ValueError
        for label, bad_off in (("superscript digit", "\u00b2"), ("6000-digit offset", "9" * 6000)):
            bad_num_p = os.path.join(d, f"bad-{label.replace(' ', '-')}.pkg")
            with open(bad_num_p, "wb") as f:
                f.write(xar([Node(1, "Distribution", b"<installer-gui-script/>")], "1970-01-01T00:00:00",
                            signature=f'  <signature style="CMS">\n   <offset>{bad_off}</offset>\n   <size>5</size>\n  </signature>\n',
                            signed=cms_der))
            ok(not validate_xar(bad_num_p)[0], f"validate_xar rejects {label} without ValueError")
        # Declared TOC size caps (compressed > 8 MiB, uncompressed > 16 MiB)
        big_clen = bytearray(raw_good); struct.pack_into(">Q", big_clen, 8, MAX_XAR_TOC_COMPRESSED + 1)
        big_clen_p = os.path.join(d, "big-clen.pkg"); open(big_clen_p, "wb").write(big_clen)
        ok(not validate_xar(big_clen_p)[0], "validate_xar rejects declared compressed TOC > 8 MiB")
        big_ulen = bytearray(raw_good); struct.pack_into(">Q", big_ulen, 16, MAX_XAR_TOC_UNCOMPRESSED + 1)
        big_ulen_p = os.path.join(d, "big-ulen.pkg"); open(big_ulen_p, "wb").write(big_ulen)
        ok(not validate_xar(big_ulen_p)[0], "validate_xar rejects declared uncompressed TOC > 16 MiB")
        bad_xar = os.path.join(d, "bad.pkg")
        with open(bad_xar, "wb") as f:
            f.write(b"not a xar archive")
        xok_b, xinfo_b = validate_xar(bad_xar)
        ok(not xok_b and "error" in xinfo_b, "validate_xar refuses non-XAR/corrupt file")
        xok_m, _ = validate_xar(os.path.join(d, "does-not-exist.pkg"))
        ok(not xok_m, "validate_xar refuses missing file")
    finally: shutil.rmtree(d, ignore_errors=True)
    print(f"{n - len(fails)} of {n} checks hold"); return 1 if fails else 0


# SHA-256 of what this writer makes of fixture(); the writer itself is proven by `verify` on Apple's packages (parity_oracles.json)
GOLD = {"product": "197cf7e8198c0f2f4f3b80f14f901b9c4c852e06783092017947cca5ccf1d9ee",
        "bom": "843f8f804464e4a08170d5cb6ac4e6e61440c7bda5e41cb2825b2775f9489ef9",
        "component": "6a785c5830ef5ababde609e9f9cee36dac248e03749ea8cc2e605eee2a5ae128",
        "big-11": "5ba7add7c588eb38306adc93143f23789814526cffd722f1cc870b9d376ae025",
        "big-10": "904524e8b38e7d0b74c10c251244c0164825123f36ad1e56adbcd4531bf44cb2",
        "big-01": "9d99eca30200609d8e573c248d33eaece8842868a8bc631782a0c925e008da52",
        "big-dropped": "f210b4637cd902d6944e586d75b9ffbefdb74be0ea129f2249ff6020c867999a"}


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); a.add_argument("--self-test", action="store_true"); s = a.add_subparsers(dest="cmd")
    v = s.add_parser("verify"); v.add_argument("files", nargs="+"); a = a.parse_args(argv)
    if a.self_test: return self_test()
    if a.cmd != "verify": print(__doc__); return 2
    bad = 0
    for f in a.files:
        try: same, note = verify(f)
        except (ValueError, KeyError, zlib.error, struct.error) as e: same, note = False, f"cannot compare: {e}"
        print(f"{'same' if same else 'DIFF'} {f}: {note}"); bad += not same
    return 1 if bad else 0


if __name__ == "__main__": sys.exit(main())
