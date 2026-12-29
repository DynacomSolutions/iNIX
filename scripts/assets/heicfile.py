#!/usr/bin/env python3
"""ISOBMFF HEIC/HEIF container parser and optional decoder hook for actool.

Pure Python standard library for detection, metadata parsing (dimensions,
bit depth, alpha auxiliary presence, rotation, UTI) and lossless passthrough
validation. Pixel decoding delegates to an installed Linux decoder when
available: pillow-heif (via PIL), heif-convert, ImageMagick (magick/convert),
or ffmpeg.

  python3 -I scripts/assets/heicfile.py --self-test
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import watchcar as W

CarError = W.CarError

HEIC_BRANDS = frozenset({
    b"heic", b"heix", b"hevc", b"hevx",
    b"heim", b"heis", b"hevm", b"hevs",
})
HEIF_BRANDS = HEIC_BRANDS | frozenset({b"mif1", b"msf1", b"heif", b"avic", b"avis"})
HEIF_EXTS = (".heic", ".heif")
_MAX_DEPTH = 16
_MAX_COMPAT_BRANDS = 256
_MAX_IPCO_PROPS = 1024
_MAX_IPMA_ENTRIES = 1024


def is_heif_ext(filename):
    return os.path.splitext(str(filename))[1].lower() in HEIF_EXTS


def is_heic(data):
    """Return True if bytes start with an ISOBMFF ftyp box naming a HEIC/HEIF brand."""
    if not isinstance(data, (bytes, bytearray, memoryview)) or len(data) < 16:
        return False
    if data[4:8] != b"ftyp":
        return False
    size = struct.unpack(">I", data[0:4])[0]
    if size < 16 or size > len(data):
        return False
    major = bytes(data[8:12])
    if major in HEIF_BRANDS:
        return True
    compat = data[16:size]
    limit = min(len(compat) - 3, _MAX_COMPAT_BRANDS * 4)
    for i in range(0, limit, 4):
        if bytes(compat[i:i + 4]) in HEIF_BRANDS:
            return True
    return False


def _iter_boxes(buf, start, end, path, depth=0):
    """Yield (box_type, header_end, box_end) for ISOBMFF boxes in buf[start:end]."""
    if depth > _MAX_DEPTH:
        raise CarError(path, "HEIC/HEIF box nesting exceeds limit")
    pos = start
    while pos < end:
        if end - pos < 8:
            raise CarError(path, f"truncated HEIC/HEIF box header at offset {pos}")
        size32, btype = struct.unpack(">I4s", buf[pos:pos + 8])
        hdr = 8
        if size32 == 1:
            if end - pos < 16:
                raise CarError(path, f"truncated 64-bit HEIC/HEIF box header at offset {pos}")
            size = struct.unpack(">Q", buf[pos + 8:pos + 16])[0]
            hdr = 16
        elif size32 == 0:
            size = end - pos
        else:
            size = size32
        if size < hdr or pos + size > end:
            raise CarError(path, f"invalid HEIC/HEIF box {btype!r} size {size} at offset {pos}")
        yield btype, pos + hdr, pos + size
        pos += size


def _parse_ftyp(buf, s, e, path="<heic>"):
    if e - s < 8:
        return None, ()
    major = bytes(buf[s:s + 4])
    n_brands = max(0, (e - (s + 8)) // 4)
    if n_brands > _MAX_COMPAT_BRANDS:
        raise W.SecurityError(path, f"HEIC/HEIF compatible brand count {n_brands} exceeds limit ({_MAX_COMPAT_BRANDS})")
    compat = tuple(bytes(buf[i:i + 4]) for i in range(s + 8, e - 3, 4))
    return major, compat


def _parse_meta(buf, s, e, path, info, depth):
    # FullBox header: 1-byte version + 3-byte flags
    if e - s < 4:
        raise CarError(path, "truncated HEIC/HEIF meta box")
    primary_id = None
    ispes = []
    has_alpha = False
    rotation = 0
    bit_depth = 8

    for btype, bs, be in _iter_boxes(buf, s + 4, e, path, depth + 1):
        if btype == b"pitm":
            if be - bs >= 6:
                ver = buf[bs]
                if ver == 0:
                    primary_id = struct.unpack(">H", buf[bs + 4:bs + 6])[0]
                elif ver == 1 and be - bs >= 8:
                    primary_id = struct.unpack(">I", buf[bs + 4:bs + 8])[0]
        elif btype == b"iprp":
            for ptype, ps, pe in _iter_boxes(buf, bs, be, path, depth + 2):
                if ptype == b"ipco":
                    prop_idx = 0
                    total_props = info.get("_prop_count", 0)
                    ipco_ispes = {}
                    for ctype, cs, ce in _iter_boxes(buf, ps, pe, path, depth + 3):
                        prop_idx += 1
                        total_props += 1
                        if total_props > _MAX_IPCO_PROPS:
                            raise W.SecurityError(path, f"HEIC/HEIF property count exceeds limit ({_MAX_IPCO_PROPS})")
                        if ctype == b"ispe" and ce - cs >= 12:
                            w, h = struct.unpack(">II", buf[cs + 4:cs + 12])
                            ipco_ispes[prop_idx] = (w, h)
                            ispes.append((w, h))
                        elif ctype == b"pixi" and ce - cs >= 5:
                            num_ch = buf[cs + 4]
                            if num_ch > 0 and ce - cs >= 5 + num_ch:
                                bit_depth = buf[cs + 5]
                            if num_ch >= 4:
                                has_alpha = True
                        elif ctype == b"auxC" and ce - cs > 4:
                            aux_type = bytes(buf[cs + 4:ce]).split(b"\0", 1)[0]
                            if aux_type in (
                                b"urn:mpeg:mpegB:cicp:systems:auxiliary:alpha",
                                b"urn:mpeg:hevc:2015:auxid:1",
                            ):
                                has_alpha = True
                        elif ctype == b"irot" and ce - cs >= 1:
                            angle = buf[cs] & 3
                            rotation = angle * 90
                    info["_prop_count"] = total_props
                    info["_ipco_ispes"] = ipco_ispes
                elif ptype == b"ipma" and primary_id is not None and "_ipco_ispes" in info:
                    if pe - ps >= 8:
                        ver, flags = buf[ps], int.from_bytes(buf[ps + 1:ps + 4], "big")
                        count = struct.unpack(">I", buf[ps + 4:ps + 8])[0]
                        if count > _MAX_IPMA_ENTRIES:
                            raise W.SecurityError(path, f"HEIC/HEIF ipma entry count {count} exceeds limit ({_MAX_IPMA_ENTRIES})")
                        cur = ps + 8
                        for _ in range(count):
                            if ver < 1:
                                if cur + 2 > pe:
                                    break
                                item_id = struct.unpack(">H", buf[cur:cur + 2])[0]
                                cur += 2
                            else:
                                if cur + 4 > pe:
                                    break
                                item_id = struct.unpack(">I", buf[cur:cur + 4])[0]
                                cur += 4
                            if cur + 1 > pe:
                                break
                            assoc_cnt = buf[cur]
                            cur += 1
                            for _ in range(assoc_cnt):
                                if flags & 1:
                                    if cur + 2 > pe:
                                        break
                                    idx = struct.unpack(">H", buf[cur:cur + 2])[0] & 0x7FFF
                                    cur += 2
                                else:
                                    if cur + 1 > pe:
                                        break
                                    idx = buf[cur] & 0x7F
                                    cur += 1
                                if item_id == primary_id and idx in info["_ipco_ispes"]:
                                    info["width"], info["height"] = info["_ipco_ispes"][idx]
        elif btype == b"iinf":
            if b"urn:mpeg:mpegB:cicp:systems:auxiliary:alpha" in buf[bs:be]:
                has_alpha = True

    info.pop("_ipco_ispes", None)
    if (info["width"], info["height"]) == (0, 0) and ispes:
        # Fallback: largest ispe extent (primary image is typically largest)
        info["width"], info["height"] = max(ispes, key=lambda wh: wh[0] * wh[1])
    info["primary_id"] = primary_id
    info["has_alpha"] = info["has_alpha"] or has_alpha
    info["rotation"] = rotation
    info["bit_depth"] = bit_depth


def parse_heic(data, path="<heic>"):
    """Parse ISOBMFF/HEIC/HEIF container metadata.

    Returns dict with keys: major_brand, compatible_brands, width, height,
    bit_depth, has_alpha, rotation, exif_orientation, primary_id, uti.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise CarError(path, "HEIC/HEIF input must be bytes")
    buf = bytes(data)
    if not is_heic(buf):
        raise CarError(path, "not a valid HEIC/HEIF container (missing ftyp HEIF brand)")

    info = {
        "major_brand": None,
        "compatible_brands": (),
        "width": 0,
        "height": 0,
        "bit_depth": 8,
        "has_alpha": False,
        "rotation": 0,
        "primary_id": None,
    }
    has_meta = False
    for btype, bs, be in _iter_boxes(buf, 0, len(buf), path, 0):
        if btype == b"ftyp":
            info["major_brand"], info["compatible_brands"] = _parse_ftyp(buf, bs, be, path)
        elif btype == b"meta":
            has_meta = True
            _parse_meta(buf, bs, be, path, info, 0)

    info.pop("_prop_count", None)
    if not has_meta:
        raise CarError(path, "HEIC/HEIF container missing meta box")
    w, h = info["width"], info["height"]
    if w < 0 or h < 0 or (w and h and w * h > W.MAX_PIXELS):
        raise W.SecurityError(path, f"HEIC/HEIF dimensions {w}x{h} exceed pixel limit")
    brands = {info["major_brand"], *info["compatible_brands"]}
    info["uti"] = "public.heic" if (brands & HEIC_BRANDS) else "public.heif"
    # ISOBMFF irot specifies anticlockwise rotation: 90 CCW -> EXIF 8, 270 CCW -> EXIF 6.
    info["exif_orientation"] = {0: 1, 90: 8, 180: 3, 270: 6}.get(info["rotation"], 1)
    return info


def heic_size(data, path="<heic>"):
    """Return (width, height) from HEIC/HEIF container metadata."""
    info = parse_heic(data, path)
    if not info["width"] or not info["height"]:
        raise CarError(path, "HEIC/HEIF container has no image dimensions (missing ispe)")
    return info["width"], info["height"]


def available_decoder():
    """Return name of the first available Linux HEIC decoder backend, or None."""
    try:
        import PIL.Image  # noqa: F401
        import pillow_heif  # noqa: F401
        return "pillow-heif"
    except ImportError:
        pass
    if shutil.which("heif-convert"):
        return "heif-convert"
    for cmd in ("magick", "convert"):
        exe = shutil.which(cmd)
        if exe:
            try:
                r = subprocess.run([exe, "-list", "format"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
                if any(tok in r.stdout.upper() for tok in ("HEIC", "HEIF")):
                    return cmd
            except (OSError, subprocess.SubprocessError):
                pass
    if shutil.which("ffmpeg"):
        return "ffmpeg"
    return None


def _decode_with_pillow_heif(data, path):
    from io import BytesIO
    import PIL.Image
    import pillow_heif
    pillow_heif.register_heif_opener()
    with PIL.Image.open(BytesIO(data)) as im:
        w, h = im.size
        if w <= 0 or h <= 0 or w * h > W.MAX_PIXELS:
            raise W.SecurityError(path, f"HEIC/HEIF dimensions {w}x{h} exceed pixel limit")
        im = im.convert("RGBA")
        raw = im.tobytes()
    px = W.Rgba(raw)
    px.gray = W.is_gray(px)
    px.alpha = any(a != 255 for a in raw[3::4])
    return w, h, px


def _decode_via_png_tool(data, path, cmd_builder, name):
    with tempfile.TemporaryDirectory(prefix="inix-heic-") as tmp:
        src = os.path.join(tmp, "in.heic")
        dst = os.path.join(tmp, "out.png")
        with open(src, "wb") as f:
            f.write(data)
        cmd = cmd_builder(src, dst)
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        except (OSError, subprocess.SubprocessError) as e:
            raise CarError(path, f"HEIC decoder {name} failed: {e}")
        if r.returncode != 0 or not os.path.isfile(dst):
            detail = (r.stderr or r.stdout or "").strip().splitlines()
            msg = detail[-1] if detail else f"exit {r.returncode}"
            raise CarError(path, f"HEIC decoder {name} failed: {msg}")
        with open(dst, "rb") as f:
            png_data = f.read()
    return W.png_decode(png_data, path)


def decode_rgba(data, path="<heic>"):
    """Decode HEIC/HEIF bytes to (width, height, W.Rgba).

    Validates ISOBMFF container metadata first, then tries available Linux
    decoders (pillow-heif, heif-convert, ImageMagick, ffmpeg). Raises CarError
    with a clear diagnostic if decoding fails or no decoder is available.
    """
    heic_size(data, path)
    errors = []

    try:
        import PIL.Image  # noqa: F401
        import pillow_heif  # noqa: F401
        try:
            w, h, px = _decode_with_pillow_heif(data, path)
        except PIL.Image.DecompressionBombError as e:
            raise W.SecurityError(path, f"HEIC/HEIF decompression bomb rejected: {e}")
        px.turn = 1  # decoders apply ISOBMFF irot during decode
        return w, h, px
    except W.SecurityError:
        raise
    except ImportError:
        errors.append("pillow-heif not installed")
    except Exception as e:
        errors.append(f"pillow-heif: {e}")

    tools = []
    if shutil.which("heif-convert"):
        tools.append(("heif-convert", lambda s, d: ["heif-convert", "-q", "100", s, d]))
    for cmd in ("magick", "convert"):
        if shutil.which(cmd):
            tools.append((cmd, lambda s, d, c=cmd: [c, s, d]))
    if shutil.which("ffmpeg"):
        tools.append(("ffmpeg", lambda s, d: ["ffmpeg", "-y", "-loglevel", "error", "-i", s, "-frames:v", "1", d]))

    for name, builder in tools:
        try:
            w, h, px = _decode_via_png_tool(data, path, builder, name)
            px.turn = 1  # decoders apply ISOBMFF irot during decode
            return w, h, px
        except W.SecurityError:
            raise
        except CarError as e:
            errors.append(str(e))

    tried = "; ".join(errors) if errors else "no decoders found"
    raise CarError(path, f"cannot decode HEIC/HEIF image on this host ({tried})")


def _box(btype, payload):
    return struct.pack(">I4s", 8 + len(payload), btype) + payload


def make_synthetic_heic(width, height, brand=b"heic", has_alpha=False, rotation=0, bit_depth=8, payload=b"\x00\x00\x00\x01"):
    """Build a minimal valid ISOBMFF/HEIC container for offline testing."""
    ftyp = _box(b"ftyp", brand + struct.pack(">I", 0) + b"mif1" + brand)
    hdlr = _box(b"hdlr", bytes(4) + bytes(4) + b"pict" + bytes(12) + b"\0")
    pitm = _box(b"pitm", bytes(4) + struct.pack(">H", 1))
    ispe = _box(b"ispe", bytes(4) + struct.pack(">II", width, height))
    ch_count = 4 if has_alpha else 3
    pixi = _box(b"pixi", bytes(4) + bytes([ch_count]) + bytes([bit_depth] * ch_count))
    props = [ispe, pixi]
    if has_alpha:
        props.append(_box(b"auxC", bytes(4) + b"urn:mpeg:mpegB:cicp:systems:auxiliary:alpha\0"))
    if rotation:
        angle = (rotation // 90) & 3
        props.append(_box(b"irot", bytes([angle])))
    ipco = _box(b"ipco", b"".join(props))
    # Associate item 1 with property indices 1..len(props)
    assoc = bytes([len(props)]) + bytes(range(1, len(props) + 1))
    ipma = _box(b"ipma", bytes(4) + struct.pack(">I", 1) + struct.pack(">H", 1) + assoc)
    iprp = _box(b"iprp", ipco + ipma)
    meta = _box(b"meta", bytes(4) + hdlr + pitm + iprp)
    mdat = _box(b"mdat", payload)
    return ftyp + meta + mdat


def self_test():
    """Offline self-test for HEIC/HEIF container parsing and validation."""
    # Valid HEIC
    d = make_synthetic_heic(640, 480, brand=b"heic", has_alpha=True, rotation=90, bit_depth=10)
    assert is_heic(d), "is_heic rejected valid synthetic HEIC"
    assert not is_heic(b"\x89PNG\r\n\x1a\n" + bytes(20)), "is_heic accepted PNG"
    assert not is_heic(b"short"), "is_heic accepted short bytes"
    assert is_heif_ext("sticker.HEIC") and is_heif_ext("photo.heif") and not is_heif_ext("a.png")

    info = parse_heic(d, "test.heic")
    assert info["major_brand"] == b"heic"
    assert info["width"] == 640 and info["height"] == 480
    assert info["has_alpha"] is True
    # ISOBMFF irot is anticlockwise: 90 CCW -> EXIF 8, 270 CCW -> EXIF 6.
    assert info["rotation"] == 90 and info["exif_orientation"] == 8
    assert info["bit_depth"] == 10
    assert info["uti"] == "public.heic"
    assert heic_size(d, "test.heic") == (640, 480)

    d270 = make_synthetic_heic(640, 480, brand=b"heic", rotation=270)
    assert parse_heic(d270, "rot270.heic")["exif_orientation"] == 6
    d180 = make_synthetic_heic(640, 480, brand=b"heic", rotation=180)
    assert parse_heic(d180, "rot180.heic")["exif_orientation"] == 3

    # HEIF mif1 brand
    h = make_synthetic_heic(128, 96, brand=b"mif1")
    hinfo = parse_heic(h, "test.heif")
    assert hinfo["uti"] == "public.heif"
    assert hinfo["width"] == 128 and hinfo["height"] == 96
    assert hinfo["has_alpha"] is False
    assert hinfo["exif_orientation"] == 1

    # Negative: truncated ftyp / non-HEIC
    for bad, why in (
        (b"not a heic file at all", "non-heic"),
        (d[:10], "truncated"),
        (struct.pack(">I4s", 16, b"ftyp") + b"heic" + bytes(4), "missing meta"),
        (make_synthetic_heic(100000, 100000), "oversized"),
    ):
        try:
            parse_heic(bad, f"bad-{why}.heic")
            raise AssertionError(f"parse_heic should have rejected {why}")
        except CarError:
            pass

    # Negative: 0x0 dimensions rejected by heic_size and decode_rgba
    zero_heic = make_synthetic_heic(0, 0)
    for fn in (heic_size, decode_rgba):
        try:
            fn(zero_heic, "zero.heic")
            raise AssertionError(f"{fn.__name__} should have rejected 0x0 HEIC")
        except CarError:
            pass

    # Negative: compatible brands cap
    many_brands = _box(b"ftyp", b"heic" + struct.pack(">I", 0) + b"mif1" * (_MAX_COMPAT_BRANDS + 1)) + _box(b"meta", bytes(4))
    try:
        parse_heic(many_brands, "many-brands.heic")
        raise AssertionError("excessive compatible brands should have been rejected")
    except W.SecurityError:
        pass

    # Negative: ipco property count cap (single box)
    many_props = _box(b"ipco", _box(b"ispe", bytes(4) + struct.pack(">II", 1, 1)) * (_MAX_IPCO_PROPS + 1))
    many_meta = _box(b"meta", bytes(4) + _box(b"iprp", many_props))
    many_prop_heic = _box(b"ftyp", b"heic" + struct.pack(">I", 0) + b"mif1") + many_meta
    try:
        parse_heic(many_prop_heic, "many-props.heic")
        raise AssertionError("excessive ipco properties should have been rejected")
    except W.SecurityError:
        pass

    # Negative (item 6): cumulative ipco property count cap across multiple ipco boxes
    half_count = (_MAX_IPCO_PROPS // 2) + 1
    half_ipco = _box(b"ipco", _box(b"ispe", bytes(4) + struct.pack(">II", 1, 1)) * half_count)
    multi_meta = _box(b"meta", bytes(4) + _box(b"iprp", half_ipco + half_ipco))
    multi_prop_heic = _box(b"ftyp", b"heic" + struct.pack(">I", 0) + b"mif1") + multi_meta
    try:
        parse_heic(multi_prop_heic, "multi-ipco.heic")
        raise AssertionError("cumulative ipco properties should have been rejected")
    except W.SecurityError:
        pass

    # Negative (item 5): DecompressionBombError from Pillow raises SecurityError (never falls through)
    import types
    saved_pil = sys.modules.get("PIL")
    saved_pil_img = sys.modules.get("PIL.Image")
    saved_ph = sys.modules.get("pillow_heif")
    saved_dec = globals()["_decode_with_pillow_heif"]
    try:
        class _BombError(Exception):
            pass
        fake_img_mod = types.SimpleNamespace(DecompressionBombError=_BombError)
        sys.modules["PIL"] = types.SimpleNamespace(Image=fake_img_mod)
        sys.modules["PIL.Image"] = fake_img_mod
        sys.modules["pillow_heif"] = types.SimpleNamespace()
        def _raise_bomb(_data, _path):
            raise _BombError("bomb")
        globals()["_decode_with_pillow_heif"] = _raise_bomb
        try:
            decode_rgba(d, "bomb.heic")
            raise AssertionError("DecompressionBombError should have raised SecurityError")
        except W.SecurityError:
            pass
    finally:
        globals()["_decode_with_pillow_heif"] = saved_dec
        for name, mod in (("PIL", saved_pil), ("PIL.Image", saved_pil_img), ("pillow_heif", saved_ph)):
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod

    # Regression: non-UTF-8 stderr from a decoder tool does not raise UnicodeDecodeError
    try:
        _decode_via_png_tool(
            d,
            "nonutf8.heic",
            lambda s, dst: [sys.executable, "-c", "import sys; sys.stderr.buffer.write(b'bad:\\xff\\xfe\\n'); sys.exit(1)"],
            "fake-nonutf8",
        )
        raise AssertionError("failing decoder should have raised CarError")
    except CarError as e:
        assert "fake-nonutf8" in str(e)

    # Decoder discovery should return None or a known string
    dec = available_decoder()
    assert dec in (None, "pillow-heif", "heif-convert", "magick", "convert", "ffmpeg")
    return "ok"


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        print(f"heicfile: {self_test()}")
        sys.exit(0)
    if len(sys.argv) == 2:
        with open(sys.argv[1], "rb") as f:
            import json
            info = parse_heic(f.read(), sys.argv[1])
            info["major_brand"] = info["major_brand"].decode("ascii", "replace")
            info["compatible_brands"] = [b.decode("ascii", "replace") for b in info["compatible_brands"]]
            print(json.dumps(info, indent=2))
        sys.exit(0)
    print("usage: heicfile.py [--self-test | FILE.heic]", file=sys.stderr)
    sys.exit(2)
