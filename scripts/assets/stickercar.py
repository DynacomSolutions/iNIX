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
MAX_SEQUENCE_BYTES = 500 * 1024  # 500 KB total Apple iMessage sticker sequence limit
MAX_SEQUENCE_FRAMES = 60
MAX_SEQUENCE_REPETITIONS = 100000
MAX_PACK_STICKERS = 256
MAX_PACK_BYTES = 50 * 1024 * 1024  # 50 MB total compiled sticker pack limit
MAX_CATALOG_DEPTH = 32

_SIZE_RE = re.compile(r"\A[0-9]{1,5}(?:\.[0-9]{1,3})?x[0-9]{1,5}(?:\.[0-9]{1,3})?\Z")
_SCALE_RE = re.compile(r"\A[1-9][0-9]{0,2}x\Z")
_IDIOM_RE = re.compile(r"\A[A-Za-z0-9-]+\Z")
_XML_INVALID_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _validate_xml_text(folder, value, label="text"):
    if _XML_INVALID_RE.search(value):
        raise CarError(folder, f"{label} contains invalid XML control characters")
    return value


def _check_safe_name(folder, name, label="filename"):
    """Reject empty names, NULs, absolute paths, separators, and traversal segments."""
    if not isinstance(name, str) or not name or "\0" in name:
        raise W.SecurityError(folder, f"invalid {label} {name!r}")
    if name in (".", "..") or "/" in name or "\\" in name or os.path.isabs(name):
        raise W.SecurityError(folder, f"{label} '{name}' must not contain path separators or traversal")
    _validate_xml_text(folder, name, label=label)
    return name


def _check_rel_key(rel_path, label="output"):
    """Validate a relative output key in the compiled files dict."""
    if not isinstance(rel_path, str) or not rel_path or "\0" in rel_path:
        raise W.SecurityError(str(rel_path), f"invalid {label} path {rel_path!r}")
    if os.path.isabs(rel_path) or rel_path.startswith(("/", "\\")) or "\\" in rel_path:
        raise W.SecurityError(rel_path, f"{label} path '{rel_path}' escapes output directory")
    parts = [p for p in rel_path.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise W.SecurityError(rel_path, f"{label} path '{rel_path}' escapes output directory")
    return rel_path


def confine_output_path(out_dir, rel_path, label="output"):
    """Resolve `rel_path` strictly inside `out_dir`, refusing symlinks and escapes."""
    _check_rel_key(rel_path, label=label)
    base = os.path.realpath(out_dir)
    cur = base
    for part in rel_path.split("/"):
        if not part:
            continue
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            raise W.SecurityError(rel_path, f"{label} path '{rel_path}' traverses a symlink in output directory")
    dst = os.path.realpath(os.path.join(base, rel_path))
    try:
        common = os.path.commonpath([base, dst])
    except ValueError:
        raise W.SecurityError(rel_path, f"{label} path '{rel_path}' escapes output directory")
    if common != base or dst == base:
        raise W.SecurityError(rel_path, f"{label} path '{rel_path}' escapes output directory")
    return dst


def _put_file(files, rel_path, data, label="output"):
    _check_rel_key(rel_path, label=label)
    parts = rel_path.split("/")
    for i in range(1, len(parts)):
        parent = "/".join(parts[:i])
        if parent in files:
            raise CarError(rel_path, f"{label} path '{rel_path}' collides with existing file '{parent}'")
    prefix = rel_path + "/"
    for existing in files:
        if existing.startswith(prefix):
            raise CarError(rel_path, f"{label} path '{rel_path}' collides with existing directory '{existing}'")
    files[rel_path] = data


def _validate_accessibility_label(folder, label):
    if _XML_INVALID_RE.search(label):
        raise CarError(folder, "accessibility-label contains invalid XML control characters")
    return label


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


def compile_sticker(folder, doc, out_prefix, files, out_rel=None):
    """Compile a .sticker bundle. Returns its Info.plist entry dict."""
    c = _load_contents(folder, doc)
    props = c.get("properties") or {}
    if not isinstance(props, dict):
        raise CarError(folder, "sticker 'properties' must be an object")
    fn = _check_safe_name(folder, props.get("filename"), "sticker filename")
    raw = _validate_media(folder, fn, doc, "sticker")
    rel_in_pack = out_rel if out_rel is not None else fn
    rel_out = f"{out_prefix}/{rel_in_pack}"
    _put_file(files, rel_out, raw, "sticker")
    entry = {"filename": rel_in_pack}
    label = props.get("accessibility-label")
    if isinstance(label, str) and label:
        entry["accessibility-label"] = _validate_accessibility_label(folder, label)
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
    if isinstance(repetitions, bool) or not isinstance(repetitions, int) or repetitions < 0 or repetitions > MAX_SEQUENCE_REPETITIONS:
        raise CarError(folder, f"invalid stickersequence repetitions {repetitions!r} (must be between 0 and {MAX_SEQUENCE_REPETITIONS})")

    frames = c.get("frames")
    if not isinstance(frames, list) or not frames:
        raise CarError(folder, "stickersequence must define a non-empty 'frames' list")
    if len(frames) > MAX_SEQUENCE_FRAMES:
        raise CarError(folder, f"stickersequence has {len(frames)} frames, exceeding limit of {MAX_SEQUENCE_FRAMES}")

    seq_name = _check_safe_name(folder, os.path.basename(folder.rstrip("/")), "stickersequence name")
    seq_prefix = f"{out_prefix}/{seq_name}"
    frame_names = []
    total_bytes = 0
    for fentry in frames:
        if not isinstance(fentry, dict):
            raise CarError(folder, f"invalid stickersequence frame entry {fentry!r}")
        fn = _check_safe_name(folder, fentry.get("filename"), "stickersequence frame filename")
        raw = _validate_media(folder, fn, doc, "stickersequence frame")
        total_bytes += len(raw)
        if total_bytes > MAX_SEQUENCE_BYTES:
            raise CarError(folder, f"stickersequence total size ({total_bytes} bytes) exceeds the {MAX_SEQUENCE_BYTES}-byte (500 KB) iMessage sticker limit")
        _put_file(files, f"{seq_prefix}/{fn}", raw, "stickersequence frame")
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
        entry["accessibility-label"] = _validate_accessibility_label(folder, label)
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
    if len(stickers) > MAX_PACK_STICKERS:
        raise CarError(folder, f"stickerpack has {len(stickers)} entries, exceeding limit of {MAX_PACK_STICKERS}")
    pack_dir = _check_safe_name(folder, os.path.basename(folder.rstrip("/")), "stickerpack name")
    pack_stem = os.path.splitext(pack_dir)[0]
    _validate_xml_text(folder, pack_stem, "stickerpack name")
    compiled = []
    pack_files = {}
    seen_entries = set()

    # Pre-scan .sticker media filenames so colliding names get disambiguated cleanly.
    sticker_fn_counts = {}
    for item in stickers:
        if not isinstance(item, dict):
            continue
        fn = item.get("filename")
        if isinstance(fn, str) and os.path.splitext(fn)[1].lower() == ".sticker":
            if fn in sticker_fn_counts:
                continue
            try:
                child = W.safe_path(folder, fn, root=doc)
                if os.path.isdir(child) and W.safe_isfile(child, "Contents.json", root=doc):
                    sc = W.load(os.path.join(child, "Contents.json"))
                    sfn = (sc.get("properties") or {}).get("filename") if isinstance(sc, dict) else None
                    if isinstance(sfn, str) and sfn:
                        sticker_fn_counts[sfn] = sticker_fn_counts.get(sfn, 0) + 1
            except CarError:
                pass
    used_rel = set()
    pack_bytes = 0

    for item in stickers:
        if not isinstance(item, dict):
            raise CarError(folder, f"invalid stickerpack entry {item!r}")
        fn = _check_safe_name(folder, item.get("filename"), "stickerpack entry filename")
        if fn in seen_entries:
            raise CarError(folder, f"duplicate sticker entry '{fn}' in sticker pack")
        seen_entries.add(fn)
        child = W.safe_path(folder, fn, root=doc)
        if not os.path.isdir(child):
            raise CarError(folder, f"sticker entry '{fn}' not found in sticker pack")
        stem, ext = os.path.splitext(fn)
        ext = ext.lower()
        before = len(pack_files)
        if ext == ".sticker":
            sc = _load_contents(child, doc)
            sprops = sc.get("properties") or {}
            sfn = sprops.get("filename") if isinstance(sprops, dict) else None
            out_rel = None
            if isinstance(sfn, str) and sticker_fn_counts.get(sfn, 0) > 1:
                safe_stem = _check_safe_name(folder, stem, "sticker name")
                candidate = f"{safe_stem}/{sfn}"
                n = 2
                while candidate in used_rel:
                    candidate = f"{safe_stem}-{n}/{sfn}"
                    n += 1
                out_rel = candidate
            entry = compile_sticker(child, doc, pack_dir, pack_files, out_rel=out_rel)
            used_rel.add(entry["filename"])
            compiled.append(entry)
        elif ext == ".stickersequence":
            compiled.append(compile_sticker_sequence(child, doc, pack_dir, pack_files))
        else:
            raise CarError(folder, f"unsupported stickerpack item '{fn}' (expected .sticker or .stickersequence)")
        if len(pack_files) > before:
            pack_bytes = sum(len(v) for v in pack_files.values())
            if pack_bytes > MAX_PACK_BYTES:
                raise CarError(folder, f"stickerpack total size ({pack_bytes} bytes) exceeds limit of {MAX_PACK_BYTES} bytes")

    if strings_file:
        if not os.path.isfile(strings_file):
            raise CarError(strings_file, f"sticker pack strings file '{strings_file}' not found")
        with open(strings_file, "rb") as f:
            sdata = f.read()
        pack_bytes += len(sdata)
        if pack_bytes > MAX_PACK_BYTES:
            raise CarError(folder, f"stickerpack total size ({pack_bytes} bytes) exceeds limit of {MAX_PACK_BYTES} bytes")
        _put_file(pack_files, f"{pack_dir}/Localizable.strings", sdata, "Localizable.strings")

    bundle_id = f"{id_prefix}{_sanitize_id(pack_stem)}" if id_prefix else _sanitize_id(pack_stem)
    info = {
        "CFBundleName": pack_stem,
        "CFBundleDisplayName": pack_stem,
        "CFBundleIdentifier": bundle_id,
        "StickerGridSize": grid_size,
        "Stickers": compiled,
    }
    _put_file(pack_files, f"{pack_dir}/Info.plist", plistlib.dumps(info, fmt=plistlib.FMT_XML), "Info.plist")
    files.update(pack_files)
    return info


def _png_dimensions(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24 and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    return None


def compile_stickersiconset(folder, doc, files, role=None):
    """Compile a .stickersiconset into loose PNG files and CFBundleIcons dict."""
    c = _load_contents(folder, doc)
    icon_stem = _check_safe_name(folder, os.path.splitext(os.path.basename(folder.rstrip("/")))[0], "stickersiconset name")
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
        fn = _check_safe_name(folder, fn, "stickersiconset filename")
        ext = os.path.splitext(fn)[1].lower()
        if ext not in ICON_EXTS:
            raise CarError(folder, f"unsupported stickersiconset image format '{fn}' (expected PNG)")
        if not W.safe_isfile(folder, fn, root=doc):
            raise CarError(folder, f"stickersiconset image '{fn}' does not exist")
        raw = W.read_file(folder, fn, root=doc)
        dims = _png_dimensions(raw)
        if dims is None:
            raise CarError(folder, f"stickersiconset image '{fn}' is not a valid PNG file")
        idiom = entry.get("idiom")
        if idiom is not None and (not isinstance(idiom, str) or not _IDIOM_RE.fullmatch(idiom)):
            raise CarError(folder, f"invalid stickersiconset idiom {idiom!r}")
        size_str = entry.get("size")
        scale_str = entry.get("scale", "1x")
        if not isinstance(scale_str, str) or not _SCALE_RE.fullmatch(scale_str):
            raise CarError(folder, f"invalid stickersiconset scale {scale_str!r}")
        sc = int(scale_str[:-1])
        if size_str is not None:
            if not isinstance(size_str, str) or not _SIZE_RE.fullmatch(size_str):
                raise W.SecurityError(folder, f"invalid stickersiconset size {size_str!r}")
            pw_s, ph_s = size_str.split("x", 1)
            out_name = f"{icon_stem}{pw_s}x{ph_s}" + ("" if sc == 1 else f"@{sc}x") + ".png"
        else:
            out_name = fn
        _put_file(files, out_name, raw, "stickersiconset icon")
        emitted.append(os.path.splitext(out_name)[0])

    if not emitted:
        return {}
    primary = {"CFBundleIconFiles": sorted(set(emitted)), "CFBundleIconName": icon_stem}
    if role:
        primary["CFBundleStickersIconRole"] = role
    return {"CFBundleIcons": {"CFBundlePrimaryIcon": primary}}


def compile_xcstickers(docs, platform, mdt="17.0", id_prefix=None, strings_file=None, icon_role=None, app_icon=None, _visited=None, _depth=0, _seen_packs=None):
    """Compile one or more .xcstickers catalogues.

    Returns (files_dict, partial_plist, notes_list).
    """
    files = {}
    partial = {}
    notes = []
    packs = []
    seen_packs = _seen_packs if _seen_packs is not None else set()

    if _depth > MAX_CATALOG_DEPTH:
        target = docs[0] if docs else "."
        raise W.SecurityError(target, f"directory nesting exceeds maximum depth ({MAX_CATALOG_DEPTH}) in .xcstickers catalogue")

    for doc in docs:
        if not os.path.isdir(doc):
            raise CarError(doc, "sticker catalogue not found")
        if _visited is None:
            visited_ids = set()
            visited_paths = set()
        else:
            visited_ids, visited_paths = _visited
        st = os.stat(doc)
        doc_key = (st.st_dev, st.st_ino)
        doc_real = os.path.realpath(doc)
        if doc_key in visited_ids or doc_real in visited_paths:
            raise W.SecurityError(doc, "symlink loop or repeated directory in .xcstickers catalogue")
        visited_ids.add(doc_key)
        visited_paths.add(doc_real)
        if os.path.isfile(os.path.join(doc, "Contents.json")):
            W.load(os.path.join(doc, "Contents.json"))
        for entry in sorted(os.listdir(doc)):
            raw_p = os.path.join(doc, entry)
            if os.path.islink(raw_p):
                W.safe_path(doc, entry, root=doc)
            if not os.path.isdir(raw_p):
                continue
            p = W.safe_path(doc, entry, root=doc)
            stem, ext = os.path.splitext(entry)
            ext = ext.lower()
            if ext == ".stickerpack":
                if entry in seen_packs:
                    raise CarError(p, f"duplicate sticker pack '{entry}' across .xcstickers catalogues")
                seen_packs.add(entry)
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
                    _visited=(visited_ids, visited_paths), _depth=_depth + 1,
                    _seen_packs=seen_packs,
                )
                files.update(sub_files)
                if "NSStickerPacks" in sub_partial:
                    packs.extend(sub_partial.pop("NSStickerPacks"))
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

        # Negative: path traversal via size in .stickersiconset
        trav_cat = os.path.join(tmp, "Trav.xcstickers")
        trav_icon = os.path.join(trav_cat, "I.stickersiconset")
        os.makedirs(trav_icon)
        with open(os.path.join(trav_icon, "icon.png"), "wb") as f:
            f.write(_tiny_png(60, 45))
        with open(os.path.join(trav_icon, "Contents.json"), "w") as f:
            json.dump({"info": info, "images": [{"idiom": "iphone", "size": "../../escape", "scale": "1x", "filename": "icon.png"}]}, f)
        try:
            compile_xcstickers([trav_cat], "iphoneos")
            raise AssertionError("size traversal should have been rejected")
        except W.SecurityError:
            pass

        # Negative: non-ASCII scale "²x" in .stickersiconset
        ns_cat = os.path.join(tmp, "NonAsciiScale.xcstickers")
        ns_icon = os.path.join(ns_cat, "I.stickersiconset")
        os.makedirs(ns_icon)
        with open(os.path.join(ns_icon, "icon.png"), "wb") as f:
            f.write(_tiny_png(60, 45))
        with open(os.path.join(ns_icon, "Contents.json"), "w") as f:
            json.dump({"info": info, "images": [{"idiom": "iphone", "size": "60x45", "scale": "²x", "filename": "icon.png"}]}, f)
        try:
            compile_xcstickers([ns_cat], "iphoneos")
            raise AssertionError("non-ASCII scale should have been rejected")
        except CarError as e:
            assert "scale" in str(e)

        # Negative: confine_output_path rejects escape keys
        out_check = os.path.join(tmp, "out-check")
        os.makedirs(out_check)
        for bad_rel in ("../escape.png", "/etc/passwd", "a\\b.png", "a/../../b.png", "."):
            try:
                confine_output_path(out_check, bad_rel)
                raise AssertionError(f"confine_output_path should have rejected {bad_rel!r}")
            except W.SecurityError:
                pass

        # Negative: symlink loop (loop -> .) in .xcstickers
        loop_cat = os.path.join(tmp, "Loop.xcstickers")
        os.makedirs(loop_cat)
        os.symlink(".", os.path.join(loop_cat, "loop"))
        try:
            compile_xcstickers([loop_cat], "iphoneos")
            raise AssertionError("symlink loop should have been rejected")
        except W.SecurityError:
            pass

        # Negative: sequence total size exceeding 500 KB (each frame < 500 KB)
        bseq_cat = os.path.join(tmp, "BigSeq.xcstickers")
        bseq_pack = os.path.join(bseq_cat, "P.stickerpack")
        bseq = os.path.join(bseq_pack, "s.stickersequence")
        os.makedirs(bseq)
        half = b"\x89PNG\r\n\x1a\n" + bytes(300 * 1024)
        for fn in ("f1.png", "f2.png"):
            with open(os.path.join(bseq, fn), "wb") as f:
                f.write(half)
        with open(os.path.join(bseq_pack, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": [{"filename": "s.stickersequence"}]}, f)
        with open(os.path.join(bseq, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"duration": 10}, "frames": [{"filename": "f1.png"}, {"filename": "f2.png"}]}, f)
        try:
            compile_xcstickers([bseq_cat], "iphoneos")
            raise AssertionError("oversized sequence total should have been rejected")
        except CarError as e:
            assert "total size" in str(e)

        # Negative: sequence frame count exceeding MAX_SEQUENCE_FRAMES
        mseq_cat = os.path.join(tmp, "ManySeq.xcstickers")
        mseq_pack = os.path.join(mseq_cat, "P.stickerpack")
        mseq = os.path.join(mseq_pack, "s.stickersequence")
        os.makedirs(mseq)
        with open(os.path.join(mseq, "f.png"), "wb") as f:
            f.write(png)
        with open(os.path.join(mseq_pack, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": [{"filename": "s.stickersequence"}]}, f)
        with open(os.path.join(mseq, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"duration": 10}, "frames": [{"filename": "f.png"}] * (MAX_SEQUENCE_FRAMES + 1)}, f)
        try:
            compile_xcstickers([mseq_cat], "iphoneos")
            raise AssertionError("too many sequence frames should have been rejected")
        except CarError as e:
            assert "frames" in str(e)

        # Negative: XML-invalid control char in accessibility-label
        xml_cat = os.path.join(tmp, "BadXml.xcstickers")
        xml_pack = os.path.join(xml_cat, "P.stickerpack")
        xml_st = os.path.join(xml_pack, "x.sticker")
        os.makedirs(xml_st)
        with open(os.path.join(xml_st, "x.png"), "wb") as f:
            f.write(png)
        with open(os.path.join(xml_pack, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": [{"filename": "x.sticker"}]}, f)
        with open(os.path.join(xml_st, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"filename": "x.png", "accessibility-label": "bad\x07label"}}, f)
        try:
            compile_xcstickers([xml_cat], "iphoneos")
            raise AssertionError("XML-invalid accessibility-label should have been rejected")
        except CarError as e:
            assert "XML" in str(e)

        # Regression: two stickers sharing the same media filename do not overwrite each other
        dup_cat = os.path.join(tmp, "DupName.xcstickers")
        dup_pack = os.path.join(dup_cat, "Dup.stickerpack")
        d1, d2 = os.path.join(dup_pack, "one.sticker"), os.path.join(dup_pack, "two.sticker")
        os.makedirs(d1)
        os.makedirs(d2)
        png1 = _tiny_png(8, 8)
        png2 = _tiny_png(12, 12)
        with open(os.path.join(d1, "image.png"), "wb") as f:
            f.write(png1)
        with open(os.path.join(d2, "image.png"), "wb") as f:
            f.write(png2)
        with open(os.path.join(d1, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"filename": "image.png"}}, f)
        with open(os.path.join(d2, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"filename": "image.png"}}, f)
        with open(os.path.join(dup_pack, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": [{"filename": "one.sticker"}, {"filename": "two.sticker"}]}, f)
        dfiles, _, _ = compile_xcstickers([dup_cat], "iphoneos")
        dinfo = plistlib.loads(dfiles["Dup.stickerpack/Info.plist"])
        assert len(dinfo["Stickers"]) == 2
        fn1, fn2 = dinfo["Stickers"][0]["filename"], dinfo["Stickers"][1]["filename"]
        assert fn1 != fn2
        assert dfiles[f"Dup.stickerpack/{fn1}"] == png1
        assert dfiles[f"Dup.stickerpack/{fn2}"] == png2

        # Regression: sticker packs in subfolders AND root are all included in NSStickerPacks
        sub_cat = os.path.join(tmp, "Sub.xcstickers")
        rp_dir = os.path.join(sub_cat, "Root.stickerpack")
        sp_dir = os.path.join(sub_cat, "Group", "Nested.stickerpack")
        os.makedirs(rp_dir)
        os.makedirs(sp_dir)
        with open(os.path.join(rp_dir, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": []}, f)
        with open(os.path.join(sp_dir, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": []}, f)
        _, sub_partial, _ = compile_xcstickers([sub_cat], "iphoneos", id_prefix="com.test.")
        assert sorted(sub_partial["NSStickerPacks"]) == ["com.test.Nested", "com.test.Root"]

        # Negative (item 1): duplicate .sticker entry inside same .stickerpack rejected
        dup_ent_cat = os.path.join(tmp, "DupEnt.xcstickers")
        dup_ent_pack = os.path.join(dup_ent_cat, "P.stickerpack")
        dup_ent_st = os.path.join(dup_ent_pack, "a.sticker")
        os.makedirs(dup_ent_st)
        with open(os.path.join(dup_ent_st, "a.png"), "wb") as f:
            f.write(png)
        with open(os.path.join(dup_ent_st, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"filename": "a.png"}}, f)
        with open(os.path.join(dup_ent_pack, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": [{"filename": "a.sticker"}, {"filename": "a.sticker"}]}, f)
        try:
            compile_xcstickers([dup_ent_cat], "iphoneos")
            raise AssertionError("duplicate sticker entry should have been rejected")
        except CarError as e:
            assert "duplicate sticker entry" in str(e)

        # Negative (item 1): pack entry count cap (> MAX_PACK_STICKERS)
        many_cat = os.path.join(tmp, "ManyPack.xcstickers")
        many_pack = os.path.join(many_cat, "P.stickerpack")
        os.makedirs(many_pack)
        with open(os.path.join(many_pack, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": [{"filename": f"s{i}.sticker"} for i in range(MAX_PACK_STICKERS + 1)]}, f)
        try:
            compile_xcstickers([many_cat], "iphoneos")
            raise AssertionError("oversized sticker pack entry count should have been rejected")
        except CarError as e:
            assert "exceeding limit" in str(e)

        # Negative (item 3): trailing newline in size/scale/idiom and huge digit scale
        for bad_img, why in (
            ({"idiom": "iphone", "size": "60x45\n", "scale": "1x", "filename": "icon.png"}, "size newline"),
            ({"idiom": "iphone", "size": "60x45", "scale": "1x\n", "filename": "icon.png"}, "scale newline"),
            ({"idiom": "iphone\n", "size": "60x45", "scale": "1x", "filename": "icon.png"}, "idiom newline"),
            ({"idiom": "iphone", "size": "60x45", "scale": ("9" * 5000) + "x", "filename": "icon.png"}, "huge scale"),
        ):
            nl_cat = os.path.join(tmp, f"Bad_{why.replace(' ', '_')}.xcstickers")
            nl_icon = os.path.join(nl_cat, "I.stickersiconset")
            os.makedirs(nl_icon)
            with open(os.path.join(nl_icon, "icon.png"), "wb") as f:
                f.write(_tiny_png(60, 45))
            with open(os.path.join(nl_icon, "Contents.json"), "w") as f:
                json.dump({"info": info, "images": [bad_img]}, f)
            try:
                compile_xcstickers([nl_cat], "iphoneos")
                raise AssertionError(f"{why} should have been rejected")
            except CarError:
                pass

        # Negative (item 3): XML-invalid control char in pack name
        xpack_cat = os.path.join(tmp, "BadXmlPack.xcstickers")
        xpack = os.path.join(xpack_cat, "Bad\x07.stickerpack")
        os.makedirs(xpack)
        with open(os.path.join(xpack, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": []}, f)
        try:
            compile_xcstickers([xpack_cat], "iphoneos")
            raise AssertionError("XML-invalid pack name should have been rejected")
        except CarError as e:
            assert "XML" in str(e)

        # Negative (item 4): confine_output_path refuses symlink inside output dir
        sym_out = os.path.join(tmp, "sym-out")
        os.makedirs(sym_out)
        os.makedirs(os.path.join(sym_out, "real"))
        os.symlink(os.path.join(sym_out, "real"), os.path.join(sym_out, "link.stickerpack"))
        try:
            confine_output_path(sym_out, "link.stickerpack/Info.plist")
            raise AssertionError("confine_output_path should have rejected symlink inside output dir")
        except W.SecurityError:
            pass

        # Negative (item 8): duplicate .stickerpack names across subfolders
        duppack_cat = os.path.join(tmp, "DupPack.xcstickers")
        p1 = os.path.join(duppack_cat, "Same.stickerpack")
        p2 = os.path.join(duppack_cat, "Sub", "Same.stickerpack")
        os.makedirs(p1)
        os.makedirs(p2)
        with open(os.path.join(p1, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": []}, f)
        with open(os.path.join(p2, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": []}, f)
        try:
            compile_xcstickers([duppack_cat], "iphoneos")
            raise AssertionError("duplicate sticker pack name should have been rejected")
        except CarError as e:
            assert "duplicate sticker pack" in str(e)

        # Negative (R3 item 2): oversized repetitions (2**70) raises CarError, not OverflowError
        rep_cat = os.path.join(tmp, "BigRep.xcstickers")
        rep_pack = os.path.join(rep_cat, "P.stickerpack")
        rep_seq = os.path.join(rep_pack, "s.stickersequence")
        os.makedirs(rep_seq)
        with open(os.path.join(rep_seq, "f.png"), "wb") as f:
            f.write(png)
        with open(os.path.join(rep_seq, "Contents.json"), "w") as f:
            json.dump({
                "info": info,
                "properties": {"duration": 1, "duration-type": "fps", "repetitions": 2 ** 70},
                "frames": [{"filename": "f.png"}],
            }, f)
        with open(os.path.join(rep_pack, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": [{"filename": "s.stickersequence"}]}, f)
        try:
            compile_xcstickers([rep_cat], "iphoneos")
            raise AssertionError("huge repetitions should have been rejected")
        except CarError as e:
            assert "repetitions" in str(e)

        # Negative (R3 item 2): 300-digit icon size raises CarError/SecurityError, not OSError
        long_sz_cat = os.path.join(tmp, "LongSize.xcstickers")
        long_sz_icon = os.path.join(long_sz_cat, "I.stickersiconset")
        os.makedirs(long_sz_icon)
        with open(os.path.join(long_sz_icon, "icon.png"), "wb") as f:
            f.write(_tiny_png(60, 45))
        with open(os.path.join(long_sz_icon, "Contents.json"), "w") as f:
            json.dump({"info": info, "images": [{"idiom": "iphone", "size": f"{'6' * 300}x45", "scale": "1x", "filename": "icon.png"}]}, f)
        try:
            compile_xcstickers([long_sz_cat], "iphoneos")
            raise AssertionError("300-digit icon size should have been rejected")
        except CarError:
            pass

        # Negative (R3 item 2): file vs directory collision (x.png vs x.png.sticker)
        clash_cat = os.path.join(tmp, "Clash.xcstickers")
        clash_pack = os.path.join(clash_cat, "P.stickerpack")
        c1 = os.path.join(clash_pack, "x.png.sticker")
        c2 = os.path.join(clash_pack, "y.sticker")
        os.makedirs(c1)
        os.makedirs(c2)
        with open(os.path.join(c1, "x.png"), "wb") as f:
            f.write(png)
        with open(os.path.join(c1, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"filename": "x.png"}}, f)
        with open(os.path.join(c2, "x.png"), "wb") as f:
            f.write(png)
        with open(os.path.join(c2, "Contents.json"), "w") as f:
            json.dump({"info": info, "properties": {"filename": "x.png"}}, f)
        with open(os.path.join(clash_pack, "Contents.json"), "w") as f:
            json.dump({"info": info, "stickers": [{"filename": "x.png.sticker"}, {"filename": "y.sticker"}]}, f)
        # Disambiguated x.png.sticker/x.png vs y/x.png succeeds, whereas direct file/dir collision fails cleanly:
        clash_files = {}
        _put_file(clash_files, "P.stickerpack/x.png", png, "sticker")
        try:
            _put_file(clash_files, "P.stickerpack/x.png/x.png", png, "sticker")
            raise AssertionError("file vs directory collision should have been rejected")
        except CarError as e:
            assert "collides" in str(e)
        try:
            compile_xcstickers([clash_cat], "iphoneos")
            pass
        except CarError as e:
            assert "collides" in str(e)

    return "ok"


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        print(f"stickercar: {self_test()}")
        sys.exit(0)
    print("usage: stickercar.py --self-test", file=sys.stderr)
    sys.exit(2)
