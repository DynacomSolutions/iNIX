"""10.INIX-526: files shared by the Linux Catalyst build (run.py) and the Xcode oracle project (make_xcodeproj.py). Python standard library only."""
import json, os, re, struct, zlib


def png(px, rgba):
    """A solid-colour RGBA PNG, px by px pixels, so no binary image is committed."""
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", px, px, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress((b"\0" + bytes(rgba) * px) * px)) + chunk(b"IEND", b"")


def fill_images(catalogue):
    """Write every image file the catalogue names: NxN@S.png is N*S pixels, market.png 1024, sN.png 16*N (as scripts/ios-lab/run.py)."""
    for root, _, files in os.walk(catalogue):
        if "Contents.json" not in files:
            continue
        for im in json.load(open(os.path.join(root, "Contents.json"))).get("images", []):
            f = im.get("filename")
            m1, m2 = f and re.fullmatch(r"(\d+)x\d+@(\d)\.png", f), f and re.fullmatch(r"s(\d)\.png", f)
            px = 1024 if f == "market.png" else int(m1[1]) * int(m1[2]) if m1 else 16 * int(m2[1]) if m2 else None
            if px:
                open(os.path.join(root, f), "wb").write(png(px, (0x1F, 0x6F, 0xEB, 0xFF)))
