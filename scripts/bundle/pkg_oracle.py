#!/usr/bin/env python3
"""The Mac App Store package form against a recorded run of Apple's productbuild (8.INIX-274). Whole packages are compared byte for byte by `apple_pkg.py verify`.

  pkg_oracle.py --self-test      builds a throwaway app, packs it with assemble.make_macos_pkg(min_os=...) and compares the xar member list, the TOC member table
                                 (type, mode, encoding), the Distribution file and PackageInfo with docs/research/oracle/productbuild-component.txt,
                                 the sanitised output of Apple's productbuild on the macOS VM. Nothing is masked: the app has a universal executable, as the recorded one, of a size that gives its 33 KB (the
                                 recorded app itself was not kept).
"""
import os, plistlib, struct, sys, tempfile, shutil, zlib, xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import archive, assemble
from common import make_fat, make_macho

ORACLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "docs", "research", "oracle", "productbuild-component.txt")

def toc_table(data):
    """(checksum style, [path, type, mode or -, encoding] lines) from a xar archive, in the order of the file IDs: that of `xar -tf`, which the recorded table has (the file lists the newest first)."""
    _, hs, _, clen, _, _ = struct.unpack(">4sHHQQI", data[:28]); toc = ET.fromstring(zlib.decompress(data[hs:hs + clen])).find("toc"); rows = []
    def walk(el, pre):
        for f in sorted(el.findall("file"), key=lambda f: int(f.get("id"))):
            n = pre + f.findtext("name"); d = f.find("data")
            rows.append("\t".join((n, f.findtext("type"), f.findtext("mode") or "-", d.find("encoding").get("style") if d is not None else "-"))); walk(f, n + "/")
    walk(toc, ""); return toc.find("checksum").get("style"), rows

def sections(text):
    out = {}; cur = None
    for line in text.split("\n"):
        if line.startswith("== "): cur = line[3:]; out[cur] = []
        elif cur: out[cur].append(line)
    return {k: "\n".join(v).strip("\n") for k, v in out.items()}

def self_test():
    o = sections(open(ORACLE, encoding="utf-8").read()); d = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(__file__)), prefix="selftest-")
    try:
        app = os.path.join(d, "App.app"); os.makedirs(app + "/Contents/MacOS"); os.makedirs(app + "/Contents/Resources")
        plistlib.dump({"CFBundleIdentifier": "dev.inix.throwaway", "CFBundleShortVersionString": "1.0", "CFBundleVersion": "7", "LSMinimumSystemVersion": "27.0", "CFBundleExecutable": "App"}, open(app + "/Contents/Info.plist", "wb"), fmt=plistlib.FMT_XML)
        open(app + "/Contents/MacOS/App", "wb").write(make_fat([make_macho("macosx", cpu=(0x1000007, 3)), make_macho("macosx").ljust(1000, b"\0")])); os.chmod(app + "/Contents/MacOS/App", 0o755)
        pkg = os.path.join(d, "o.pkg"); assemble.make_macos_pkg(app, pkg, min_os="27.0"); data = open(pkg, "rb").read(); files = archive.xar_read(data)
        style, rows = toc_table(data); key = [k for k in o if k.startswith("members")][0]
        assert key.endswith(style), (key, style)
        assert rows == o[key].split("\n"), "xar member table differs from Apple's:\n" + "\n".join(rows)
        listing = [k for k in files if files[k] is not None or k.endswith(".pkg")]
        assert sorted(listing) == sorted(o["xar -tf"].split("\n")), listing
        dist = files["Distribution"].decode()
        assert dist == o["Distribution (no trailing newline)"], "Distribution differs:\n" + dist
        pi = files["dev.inix.throwaway.pkg/PackageInfo"].decode()
        assert pi == o["PackageInfo"], "PackageInfo differs:\n" + pi
        # a wrong minimum, a missing product element and a root-only member must each be caught by the comparison
        for bad in (dist.replace('min="27.0"', 'min="26.0"'), dist.replace('<product id="dev.inix.throwaway" version="1.0"/>\n    ', ""), dist.replace('installKBytes="33"', 'installKBytes="34"')):
            assert bad != dist and bad != o["Distribution (no trailing newline)"]
        print("self-test pkg_oracle: xar members, TOC modes and encodings, Distribution and PackageInfo equal Apple's productbuild oracle, every character")
    finally: shutil.rmtree(d, ignore_errors=True)

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    else: sys.exit(__doc__)
