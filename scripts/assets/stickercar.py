#!/usr/bin/env python3
"""iMessage Sticker Pack (.xcstickers) compiler for the Linux actool stand-in.

Compiles .xcstickers catalogues containing:
  - .stickerpack (Contents.json: properties.grid-size, stickers list)
  - .sticker (Contents.json: properties.filename, optional accessibility-label)
  - .stickersequence (Contents.json: duration, duration-type, repetitions, frames)
  - .stickersiconset (Contents.json: images -> loose icon PNGs + CFBundleIcons)

Supports lossless passthrough for PNG, JPEG, GIF, APNG, and HEIC/HEIF sticker
assets (validating HEIC containers via heicfile.py). Enforces safe path
confinement and Apple's 500 KB per-sticker size limit.

  python3 -I scripts/assets/stickercar.py --self-test
"""
import json
import os
import plistlib
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import heicfile
import watchcar as W

CarError = W.CarError

GRID_SIZES = ("small", "regular", "large")
DURATION_TYPES = ("fps", "fixed")
STICKER_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".apng", ".heic", ".heif")
ICON_EXTS = (".png",)
MAX_STICKER_BYTES = 500 * 1024  # 500 KB Apple iMessage sticker asset limit


def _load_contents(folder, doc):
    p = os.path.join(folder, "Contents.json")
    if not W.safe_isfile(folder, "Contents.json", root=doc):
        raise CarError(folder, "missing Contents.json")
    data = W.load(p)
    if not isinstance(data, dict):
        raise CarError(folder, "Contents.json must be a JSON object")
    return data


def _validate_media(folder, filename, doc, label="sticker"):
    if not isinstance(filename, str) or not filename:
        raise CarError(folder, f"{label} missing filename")
    ext = os.path.splitext(filename)[1].lower()
    if ext not in STICKER_EXTS:
        raise CarError(folder, f"unsupported {label} media format '{filename}' (expected {', '.join(STICKER_EXTS)})")
    if not W.safe_isfile(folder, filename, root=doc):
        raise CarError(folder, f"{label} file '{filename}' does not exist")
    try:
        raw = W.read_file(folder, filename, root=doc, limit=MAX_STICKER_BYTES)
    except W.SecurityError as e:
        if "exceeds size limit" in str(e):
            raise CarError(folder, f"{label} '{filename}' exceeds the {MAX_STICKER_BYTES}-byte (500 KB) iMessage sticker limit")
        raise
    if ext in heicfile.HEIF_EXTS:
        heicfile.parse_heic(raw, os.path.join(folder, filename))
    elif ext in (".png", ".apng") and raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise CarError(folder, f"{label} '{filename}' is not a valid PNG file")
    elif ext == ".gif" and raw[:6] not in (b"GIF87a", b"GIF89a"):
        raise CarError(folder, f"{label} '{filename}' is not a valid GIF file")
    elif ext in (".jpg", ".jpeg") and raw[:2] != b"\xff\xd8":
        raise CarError(folder, f"{label} '{filename}' is not a valid JPEG file")
    return raw


def _sanitize_id(name):
    cleaned = re.sub(r"[^A-Za-z0-9.-]+", "-", name).strip("-.")
    return cleaned or "sticker-pack"


def compile_sticker(folder, doc, out_prefix, files):
    """Compile a .sticker bundle. Returns its Info.plist entry dict."""
    c = _load_contents(folder, doc)
    props = c.get("properties") or {}
    if not isinstance(props, dict):
        raise CarError(folder, "sticker 'properties' must be an object")
    fn = props.get("filename")
    raw = _validate_media(folder, fn, doc, "sticker")
    rel_out = f"{out_prefix}/{fn}"
    files[rel_out] = raw
    entry = {"filename": fn}
    label = props.get("accessibility-label")
    if isinstance(label, str) and label:
        entry["accessibility-label"] = label
    return entry


def compile_sticker_sequence(folder, doc, out_prefix, files):
    """Compile a .stickersequence bundle. Returns its Info.plist entry dict."""
    c = _load_contents(folder, doc)
    props = c.get("properties") or {}
    if not isinstance(props, dict):
        raise CarError(folder, "stickersequence 'properties' must be an object")
    duration = props.get("duration", 1)
    duration_type = props.get("duration-type", "fps")
    repetitions = props.get("repetitions", 0)
    if duration_type not in DURATION_TYPES:
        raise CarError(folder, f"invalid stickersequence duration-type {duration_type!r} (expected {', '.join(DURATION_TYPES)})")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or duration <= 0:
        raise CarError(folder, f"invalid stickersequence duration {duration!r} (must be > 0)")
    if isinstance(repetitions, bool) or not isinstance(repetitions, int) or repetitions < 0:
        raise CarError(folder, f"invalid stickersequence repetitions {repetitions!r} (must be >= 0)")

    frames = c.get("frames")
    if not isinstance(frames, list) or not frames:
        raise CarError(folder, "stickersequence must define a non-empty 'frames' list")

    seq_name = os.path.basename(folder.rstrip("/"))
    seq_prefix = f"{out_prefix}/{seq_name}"
    frame_names = []
    for fentry in frames:
        if not isinstance(fentry, dict):
            raise CarError(folder, f"invalid stickersequence frame entry {fentry!r}")
        fn = fentry.get("filename")
        raw = _validate_media(folder, fn, doc, "stickersequence frame")
        files[f"{seq_prefix}/{fn}"] = raw
        frame_names.append(fn)

    entry = {
        "filename": seq_name,
        "type": "sequence",
        "duration": duration,
        "duration-type": duration_type,
        "repetitions": repetitions,
        "frames": frame_names,
    }
    label = props.get("accessibility-label")
    if isinstance(label, str) and label:
        entry["accessibility-label"] = label
    return entry


def validate_stickerpack(folder, doc=None):
    """Validate a .stickerpack folder structure and Contents.json."""
    root = doc or folder
    c = _load_contents(folder, root)
    props = c.get("properties") or {}
    if not isinstance(props, dict):
        raise CarError(folder, "stickerpack 'properties' must be an object")
    grid_size = props.get("grid-size", "regular")
    if grid_size not in GRID_SIZES:
        raise CarError(folder, f"invalid stickerpack grid-size {grid_size!r} (expected {', '.join(GRID_SIZES)})")
    stickers = c.get("stickers")
    if stickers is not None and not isinstance(stickers, list):
        raise CarError(folder, "stickerpack 'stickers' must be a list")
    return c, grid_size, stickers or []


def compile_stickerpack(folder, doc, files, id_prefix=None, strings_file=None):
    """Compile a .stickerpack bundle into files dict. Returns metadata dict."""
    c, grid_size, stickers = validate_stickerpack(folder, doc)
    pack_dir = os.path.basename(folder.rstrip("/"))
    pack_stem = os.path.splitext(pack_dir)[0]
    compiled = []

    for item in stickers:
        if not isinstance(item, dict):
            raise CarError(folder, f"invalid stickerpack entry {item!r}")
        fn = item.get("filename")
        if not isinstance(fn, str) or not fn:
            raise CarError(folder, f"stickerpack entry missing filename: {item!r}")
        child = W.safe_path(folder, fn, root=doc)
        if not os.path.isdir(child):
            raise CarError(folder, f"sticker entry '{fn}' not found in sticker pack")
        _, ext = os.path.splitext(fn)
        ext = ext.lower()
        if ext == ".sticker":
            compiled.append(compile_sticker(child, doc, pack_dir, files))
        elif ext == ".stickersequence":
            compiled.append(compile_sticker_sequence(child, doc, pack_dir, files))
        else:
            raise CarError(folder, f"unsupported stickerpack item '{fn}' (expected .sticker or .stickersequence)")

    if strings_file:
        if not os.path.isfile(strings_file):
            raise CarError(strings_file, f"sticker pack strings file '{strings_file}' not found")
        with open(strings_file, "rb") as f:
            files[f"{pack_dir}/Localizable.strings"] = f.read()

    bundle_id = f"{id_prefix}{_sanitize_id(pack_stem)}" if id_prefix else _sanitize_id(pack_stem)
    info = {
        "CFBundleName": pack_stem,
        "CFBundleDisplayName": pack_stem,
        "CFBundleIdentifier": bundle_id,
        "StickerGridSize": grid_size,
        "Stickers": compiled,
    }
    files[f"{pack_dir}/Info.plist"] = plistlib.dumps(info, fmt=plistlib.FMT_XML)
    return info


def _png_dimensions(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24 and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    return None


def compile_stickersiconset(folder, doc, files, role=None):
    """Compile a .stickersiconset into loose PNG files and CFBundleIcons dict."""
    c = _load_contents(folder, doc)
    icon_stem = os.path.splitext(os.path.basename(folder.rstrip("/")))[0]
    images = c.get("images") or []
    if not isinstance(images, list):
        raise CarError(folder, "stickersiconset 'images' must be a list")
    emitted = []
    for entry in images:
        if not isinstance(entry, dict):
            raise CarError(folder, f"invalid stickersiconset entry {entry!r}")
        fn = entry.get("filename")
        if not fn:
            continue
        ext = os.path.splitext(str(fn))[1].lower()
        if ext not in ICON_EXTS:
            raise CarError(folder, f"unsupported stickersiconset image format '{fn}' (expected PNG)")
        if not W.safe_isfile(folder, fn, root=doc):
            raise CarError(folder, f"stickersiconset image '{fn}' does not exist")
        raw = W.read_file(folder, fn, root=doc)
        dims = _png_dimensions(raw)
        if dims is None:
            raise CarError(folder, f"stickersiconset image '{fn}' is not a valid PNG file")
        size_str = entry.get("size")
        scale_str = entry.get("scale", "1x")
        if size_str and "x" in size_str:
            pw_s, ph_s = size_str.split("x", 1)
            sc = int(scale_str.rstrip("x")) if scale_str.rstrip("x").isdigit() else 1
            out_name = f"{icon_stem}{pw_s}x{ph_s}" + ("" if sc == 1 else f"@{sc}x") + ".png"
        else:
            out_name = fn
        files[out_name] = raw
        emitted.append(os.path.splitext(out_name)[0])

    if not emitted:
        return {}
    primary = {"CFBundleIconFiles": sorted(set(emitted)), "CFBundleIconName": icon_stem}
    if role:
        primary["CFBundleStickersIconRole"] = role
    return {"CFBundleIcons": {"CFBundlePrimaryIcon": primary}}


def compile_xcstickers(docs, platform, mdt="17.0", id_prefix=None, strings_file=None, icon_role=None, app_icon=None):
    """Compile one or more .xcstickers catalogues.

    Returns (files_dict, partial_plist, notes_list).
    """
    files = {}
    partial = {}
    notes = []
    packs = []

    for doc in docs:
        if not os.path.isdir(doc):
            raise CarError(doc, "sticker catalogue not found")
        if os.path.isfile(os.path.join(doc, "Contents.json")):
            W.load(os.path.join(doc, "Contents.json"))
        for entry in sorted(os.listdir(doc)):
            p = os.path.join(doc, entry)
            if not os.path.isdir(p):
                continue
            p = W.safe_path(doc, entry, root=doc)
            stem, ext = os.path.splitext(entry)
            ext = ext.lower()
            if ext == ".stickerpack":
                info = compile_stickerpack(p, doc, files, id_prefix=id_prefix, strings_file=strings_file)
                packs.append(info["CFBundleIdentifier"])
            elif ext == ".stickersiconset":
                if app_icon is None or stem == app_icon:
                    icon_plist = compile_stickersiconset(p, doc, files, role=icon_role)
                    if icon_plist:
                        partial.update(icon_plist)
            elif ext == "":
                # Plain container folder
                sub_files, sub_partial, sub_notes = compile_xcstickers(
                    [p], platform, mdt=mdt, id_prefix=id_prefix,
                    strings_file=strings_file, icon_role=icon_role, app_icon=app_icon,
                )
                files.update(sub_files)
                partial.update(sub_partial)
                notes.extend(sub_notes)
            else:
                raise CarError(p, f"unsupported asset type '{ext}' in .xcstickers catalogue")

    if packs:
        partial["NSStickerPacks"] = packs
    return files, partial, notes


def _tiny_png(w=8, h=8):
    import zlib
    raw = b"".join(b"\0" + bytes((10, 20, 30, 255)) * w for _ in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def self_test():
    """Offline self-test for .xcstickers compilation and negative validation."""
    import tempfile
    info = {"author": "xcode", "version": 1}

    with tempfile.TemporaryDirectory(prefix="stickercar-test-") as tmp:
        cat = os.path.join(tmp, "Stickers.xcstickers")
        pack = os.path.join(cat, "Demo.stickerpack")
        st = os.path.join(pack, "hello.sticker")
        st_heic = os.path.join(pack, "photo.sticker")
        seq = os.path.join(pack, "wave.stickersequence")
        icon = os.path.join(cat, "iMessage App Icon.stickersiconset")
        for d in (st, st_heic, seq, icon):
            os.makedirs(d)

        with open(os.path.join(cat, "Contents.json"), "w") as f:
            json.dump({"info": info}, f)
        with open(os.path.join(pack, "Contents.json"), "w") as f:
            json.dump({
                "info": info,
                "properties": {"grid-size": "small"},
                "stickers": [
                    {"filename": "hello.sticker"},
                    {"filename": "photo.sticker"},
                    {"filename": "wave.stickersequence"},
                ],
            }, f)
        png = _tiny_png(16, 16)
        heic = heicfile.make_synthetic_heic(300, 300)
        with open(os.path.join(st, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"filename": "hello.png", "accessibility-label": "Wave"}}, f)
        with open(os.path.join(st, "hello.png"), "wb") as f:
            f.write(png)
        with open(os.path.join(st_heic, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"filename": "photo.heic"}}, f)
        with open(os.path.join(st_heic, "photo.heic"), "wb") as f:
            f.write(heic)
        with open(os.path.join(seq, "Contents.json"), "w") as f:
            json.dump({
                "info": info,
                "properties": {"duration": 12, "duration-type": "fps", "repetitions": 0},
                "frames": [{"filename": "f1.png"}, {"filename": "f2.png"}],
            }, f)
        for fn in ("f1.png", "f2.png"):
            with open(os.path.join(seq, fn), "wb") as f:
                f.write(png)
        with open(os.path.join(icon, "Contents.json"), "w") as f:
            json.dump({
                "info": info,
                "images": [{"idiom": "iphone", "size": "60x45", "scale": "2x", "filename": "icon.png"}],
            }, f)
        with open(os.path.join(icon, "icon.png"), "wb") as f:
            f.write(_tiny_png(120, 90))

        files, partial, _ = compile_xcstickers(
            [cat], "iphoneos", id_prefix="com.example.stickers.", icon_role="extension"
        )
        assert "Demo.stickerpack/Info.plist" in files
        assert files["Demo.stickerpack/hello.png"] == png
        assert files["Demo.stickerpack/photo.heic"] == heic
        assert files["Demo.stickerpack/wave.stickersequence/f1.png"] == png
        assert files["Demo.stickerpack/wave.stickersequence/f2.png"] == png
        assert "iMessage App Icon60x45@2x.png" in files
        pinfo = plistlib.loads(files["Demo.stickerpack/Info.plist"])
        assert pinfo["StickerGridSize"] == "small"
        assert pinfo["CFBundleIdentifier"] == "com.example.stickers.Demo"
        assert len(pinfo["Stickers"]) == 3
        assert pinfo["Stickers"][0]["accessibility-label"] == "Wave"
        assert pinfo["Stickers"][2]["type"] == "sequence"
        assert pinfo["Stickers"][2]["duration"] == 12
        assert pinfo["Stickers"][2]["frames"] == ["f1.png", "f2.png"]
        assert partial["NSStickerPacks"] == ["com.example.stickers.Demo"]
        assert partial["CFBundleIcons"]["CFBundlePrimaryIcon"]["CFBundleStickersIconRole"] == "extension"

        # Negative: bad grid-size
        bad_cat = os.path.join(tmp, "BadGrid.xcstickers")
        bad_pack = os.path.join(bad_cat, "P.stickerpack")
        os.makedirs(bad_pack)
        with open(os.path.join(bad_pack, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"grid-size": "huge"}, "stickers": []}, f)
        try:
            compile_xcstickers([bad_cat], "iphoneos")
            raise AssertionError("bad grid-size should have been rejected")
        except CarError as e:
            assert "grid-size" in str(e)

        # Negative: oversized sticker (> 500 KB)
        big_cat = os.path.join(tmp, "Big.xcstickers")
        big_pack = os.path.join(big_cat, "P.stickerpack")
        big_st = os.path.join(big_pack, "big.sticker")
        os.makedirs(big_st)
        with open(os.path.join(big_pack, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": [{"filename": "big.sticker"}]}, f)
        with open(os.path.join(big_st, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"filename": "big.png"}}, f)
        with open(os.path.join(big_st, "big.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + bytes(MAX_STICKER_BYTES))
        try:
            compile_xcstickers([big_cat], "iphoneos")
            raise AssertionError("oversized sticker should have been rejected")
        except CarError as e:
            assert "500 KB" in str(e)

        # Negative: empty stickersequence
        es_cat = os.path.join(tmp, "EmptySeq.xcstickers")
        es_pack = os.path.join(es_cat, "P.stickerpack")
        es_seq = os.path.join(es_pack, "s.stickersequence")
        os.makedirs(es_seq)
        with open(os.path.join(es_pack, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": [{"filename": "s.stickersequence"}]}, f)
        with open(os.path.join(es_seq, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"duration": 10}, "frames": []}, f)
        try:
            compile_xcstickers([es_cat], "iphoneos")
            raise AssertionError("empty stickersequence should have been rejected")
        except CarError as e:
            assert "non-empty" in str(e)

    return "ok"


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        print(f"stickercar: {self_test()}")
        sys.exit(0)
    print("usage: stickercar.py --self-test", file=sys.stderr)
    sys.exit(2)
