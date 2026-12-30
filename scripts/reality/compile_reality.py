#!/usr/bin/env python3 -I
"""Compile a Reality Composer Pro `.rkassets` bundle into a deterministic `.reality` archive on Linux.

  python3 -I scripts/reality/compile_reality.py compile <input.rkassets> <output.reality> [--platform visionOS]
  python3 -I scripts/reality/compile_reality.py inspect <file.reality>
  python3 -I scripts/reality/compile_reality.py --self-test

The output `.reality` is an uncompressed zip archive containing:
  - `header.json` (format metadata for the iNIX USDZ-backed container)
  - `assetMap.json` (deterministic SHA-256-derived GUIDs for every asset entry)
  - `assets/Scene.usdz` (USDZ-packed scene layers and sibling assets)
  - `assets/<relpath>` (raw auxiliary assets such as textures, audio, or shaders)

All entries are stored uncompressed (method 0), 64-byte aligned, with fixed timestamps so repeated
runs produce byte-for-byte identical archives. Stdlib only.
"""
import hashlib
import json
import os
import stat
import struct
import sys
import tempfile
import uuid
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usdz

USD_EXTS = (".usd", ".usda", ".usdc")
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
HEADER_VERSION = {
    "major": 1,
    "minor": 0,
    "patch": 0,
}
MAX_FILE_BYTES = 128 * 1024 * 1024  # 128 MiB per bundle file
MAX_TOTAL_BYTES = 512 * 1024 * 1024  # 512 MiB total decompressed archive budget
MAX_META_BYTES = 16 * 1024 * 1024  # 16 MiB cap for header.json / assetMap.json
_READ_CHUNK = 1024 * 1024


def _deterministic_guid(relpath, digest):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"inix:reality:{relpath}:{digest}")).upper()


def _write_aligned(zf, name, data):
    pad = (-(zf.fp.tell() + 30 + len(name.encode("utf-8"))) % 64)
    if 0 < pad < 4:
        pad += 64
    zi = zipfile.ZipInfo(name, FIXED_TIME)
    zi.compress_type = zipfile.ZIP_STORED
    zi.extra = struct.pack("<HH", 0x1986, pad - 4) + b"\0" * (pad - 4) if pad else b""
    zf.writestr(zi, data)


def _check_no_symlink_components(path):
    """Reject symlinks at any existing component along `path`."""
    abs_path = os.path.abspath(path)
    if os.path.islink(abs_path):
        raise ValueError(f"output path must not be a symlink: {path}")
    cur = abs_path
    while True:
        if os.path.lexists(cur) and os.path.islink(cur):
            raise ValueError(f"output path traverses symlink: {cur}")
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent


def _read_regular_file(path, max_bytes=MAX_FILE_BYTES):
    """Read a regular non-symlink file safely with O_NOFOLLOW and a hard size cap."""
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"not a regular file: {path}")
    if st.st_size > max_bytes:
        raise ValueError(f"file exceeds {max_bytes} byte limit: {path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode):
            raise ValueError(f"not a regular file: {path}")
        if fst.st_size > max_bytes:
            raise ValueError(f"file exceeds {max_bytes} byte limit: {path}")
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, _READ_CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"file exceeds {max_bytes} byte limit: {path}")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _read_zip_bounded(zf, info, max_bytes):
    if info.file_size > max_bytes:
        raise ValueError(f"{info.filename}: decompressed size {info.file_size} exceeds {max_bytes} byte limit")
    chunks = []
    total = 0
    with zf.open(info, "r") as fh:
        while True:
            chunk = fh.read(_READ_CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"{info.filename}: decompressed data exceeds {max_bytes} byte limit")
            chunks.append(chunk)
    return b"".join(chunks)


def _collect_files(rkassets_dir):
    try:
        root_st = os.lstat(rkassets_dir)
    except OSError as exc:
        raise ValueError(f"cannot access .rkassets bundle {rkassets_dir}: {exc}") from exc
    if stat.S_ISLNK(root_st.st_mode):
        raise ValueError(f".rkassets bundle must not be a symlink: {rkassets_dir}")
    if not stat.S_ISDIR(root_st.st_mode):
        raise ValueError(f"not a directory: {rkassets_dir}")

    root_abs = os.path.realpath(rkassets_dir)
    files = []
    seen_basenames = {}
    total_bytes = 0
    for dirpath, dirnames, filenames in os.walk(root_abs, followlinks=False):
        dirnames.sort()
        for dn in list(dirnames):
            dpath = os.path.join(dirpath, dn)
            if os.path.islink(dpath):
                raise ValueError(f"symlinked directory rejected in .rkassets bundle: {dpath}")
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            full = os.path.join(dirpath, fn)
            st = os.lstat(full)
            if stat.S_ISLNK(st.st_mode):
                raise ValueError(f"symlink rejected in .rkassets bundle: {full}")
            if not stat.S_ISREG(st.st_mode):
                raise ValueError(f"non-regular file rejected in .rkassets bundle: {full}")
            if st.st_size > MAX_FILE_BYTES:
                raise ValueError(f"file exceeds {MAX_FILE_BYTES} byte limit: {full}")
            total_bytes += st.st_size
            if total_bytes > MAX_TOTAL_BYTES:
                raise ValueError(f".rkassets bundle exceeds {MAX_TOTAL_BYTES} byte limit")
            real = os.path.realpath(full)
            if not real.startswith(root_abs + os.sep) and real != root_abs:
                raise ValueError(f"path escapes .rkassets bundle: {full}")
            rel = os.path.relpath(full, root_abs).replace(os.sep, "/")
            if rel.lower() == "scene.usdz":
                raise ValueError(f"bundle entry '{rel}' collides with compiled assets/Scene.usdz")
            bn = os.path.basename(rel)
            if bn in seen_basenames:
                raise ValueError(f"bundle filename collision between '{seen_basenames[bn]}' and '{rel}'")
            seen_basenames[bn] = rel
            files.append((rel, full))
    return files


def compile_rkassets(rkassets_dir, out_path, platform="visionOS"):
    """Compile `rkassets_dir` into a deterministic `.reality` archive at `out_path`.

    Returns a summary dict with `output`, `platform`, `entries`, and `sha256`.
    """
    _check_no_symlink_components(out_path)
    files = _collect_files(rkassets_dir)
    if not files:
        raise ValueError(f"empty .rkassets bundle: {rkassets_dir}")

    root_abs = os.path.realpath(rkassets_dir)
    out_abs = os.path.abspath(out_path)
    out_parent = os.path.dirname(out_abs) or "."
    out_parent_real = os.path.realpath(out_parent)
    out_real = os.path.join(out_parent_real, os.path.basename(out_abs))
    if out_real == root_abs or out_real.startswith(root_abs + os.sep):
        raise ValueError(f"output path must not be inside .rkassets bundle: {out_path}")

    usd_layers = [(rel, full) for rel, full in files if rel.lower().endswith(USD_EXTS)]
    if not usd_layers:
        raise ValueError(f"no USD scene layer (.usd/.usda/.usdc) found in {rkassets_dir}")

    # Prefer Scene.usda / Scene.usd / Scene.usdc as the primary root layer when present.
    usd_layers.sort(key=lambda item: (0 if os.path.splitext(os.path.basename(item[0]))[0].lower() == "scene" else 1, item[0]))
    primary_rel, primary_full = usd_layers[0]
    other_files = [full for rel, full in files if full != primary_full]

    os.makedirs(out_parent, exist_ok=True)
    asset_map = {}
    packed_entries = []

    with tempfile.TemporaryDirectory(prefix="inix-reality-") as tmp:
        scene_usdz = os.path.join(tmp, "Scene.usdz")
        usdz.pack(scene_usdz, primary_full, other_files)
        scene_bytes = _read_regular_file(scene_usdz, MAX_TOTAL_BYTES)
        scene_sha = hashlib.sha256(scene_bytes).hexdigest()
        scene_entry = "assets/Scene.usdz"
        packed_entries.append((scene_entry, scene_bytes))
        asset_map[primary_rel] = {
            "GUID": _deterministic_guid(primary_rel, scene_sha),
            "compiledPath": scene_entry,
            "externalSource": primary_rel,
            "typeName": "Scene",
            "sha256": scene_sha,
            "size": len(scene_bytes),
        }

        for rel, full in files:
            data = _read_regular_file(full, MAX_FILE_BYTES)
            sha = hashlib.sha256(data).hexdigest()
            entry_name = f"assets/{rel}"
            packed_entries.append((entry_name, data))
            ext = os.path.splitext(rel)[1].lower()
            if ext in USD_EXTS:
                kind = "USDLayer"
            elif ext in (".png", ".jpg", ".jpeg", ".heic", ".ktx", ".exr"):
                kind = "Texture"
            elif ext in (".wav", ".mp3", ".m4a", ".caf"):
                kind = "Audio"
            elif ext in (".metal", ".metallib"):
                kind = "Shader"
            else:
                kind = "Asset"
            asset_map[f"raw:{rel}"] = {
                "GUID": _deterministic_guid(f"raw:{rel}", sha),
                "compiledPath": entry_name,
                "externalSource": rel,
                "typeName": kind,
                "sha256": sha,
                "size": len(data),
            }

        header = {
            "format": "inix-reality-usdz-v1",
            "originPlatform": platform,
            "rootScene": scene_entry,
            "sourceBundle": os.path.basename(os.path.normpath(rkassets_dir)),
            "versionInfo": {
                "archiveVersion": HEADER_VERSION,
                "frameworkVersion": "iNIX-Linux-USDZ-1.0",
            },
        }
        header_bytes = json.dumps(header, indent=2, sort_keys=True).encode("utf-8") + b"\n"
        map_bytes = json.dumps(asset_map, indent=2, sort_keys=True).encode("utf-8") + b"\n"

        tmp_fd, tmp_out = tempfile.mkstemp(prefix=".inix-reality-", suffix=".tmp", dir=out_parent)
        os.close(tmp_fd)
        try:
            with zipfile.ZipFile(tmp_out, "w", zipfile.ZIP_STORED) as zf:
                _write_aligned(zf, "header.json", header_bytes)
                _write_aligned(zf, "assetMap.json", map_bytes)
                for name, payload in packed_entries:
                    _write_aligned(zf, name, payload)
            os.chmod(tmp_out, 0o644)
            _check_no_symlink_components(out_path)
            os.replace(tmp_out, out_abs)
        except Exception:
            if os.path.lexists(tmp_out):
                os.unlink(tmp_out)
            raise

    out_bytes = _read_regular_file(out_abs, MAX_TOTAL_BYTES)
    return {
        "output": out_path,
        "platform": platform,
        "entries": ["header.json", "assetMap.json", *(n for n, _ in packed_entries)],
        "sha256": hashlib.sha256(out_bytes).hexdigest(),
        "size": len(out_bytes),
    }


def check_reality(path):
    """Validate a `.reality` archive produced by `compile_rkassets`."""
    bad = []
    try:
        raw = _read_regular_file(path, MAX_TOTAL_BYTES)
    except (OSError, ValueError) as exc:
        return [str(exc)]
    try:
        zf = zipfile.ZipFile(path, "r")
    except zipfile.BadZipFile as exc:
        return [f"not a zip: {exc}"]
    with zf:
        infos = zf.infolist()
        names = [i.filename for i in infos]
        if len(set(names)) != len(names):
            bad.append("archive contains duplicate entry names")
        total_uncompressed = sum(i.file_size for i in infos)
        if total_uncompressed > MAX_TOTAL_BYTES:
            return [f"archive exceeds {MAX_TOTAL_BYTES} byte decompressed size limit"]
        for req in ("header.json", "assetMap.json", "assets/Scene.usdz"):
            if req not in names:
                bad.append(f"missing required entry {req}")
        for i in infos:
            if i.compress_type != zipfile.ZIP_STORED:
                bad.append(f"{i.filename}: compressed")
            if i.header_offset + 30 > len(raw):
                bad.append(f"{i.filename}: truncated local file header")
                continue
            n, m = struct.unpack_from("<HH", raw, i.header_offset + 26)
            if (i.header_offset + 30 + n + m) % 64:
                bad.append(f"{i.filename}: data not 64-byte aligned")
        by_name = {i.filename: i for i in infos}
        if "header.json" in by_name:
            try:
                h = json.loads(_read_zip_bounded(zf, by_name["header.json"], MAX_META_BYTES).decode("utf-8"))
                if h.get("rootScene") != "assets/Scene.usdz":
                    bad.append("header.json rootScene mismatch")
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                bad.append(f"header.json invalid: {exc}")
        if "assetMap.json" in by_name:
            try:
                am = json.loads(_read_zip_bounded(zf, by_name["assetMap.json"], MAX_META_BYTES).decode("utf-8"))
                if not am:
                    bad.append("assetMap.json is empty")
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                bad.append(f"assetMap.json invalid: {exc}")
    return bad


def self_test():
    with tempfile.TemporaryDirectory(prefix="inix-reality-selftest-") as tmp:
        bundle = os.path.join(tmp, "Assets.rkassets")
        os.makedirs(bundle)
        with open(os.path.join(bundle, "Scene.usda"), "w", encoding="utf-8") as f:
            f.write('#usda 1.0\n(\n    defaultPrim = "Root"\n)\ndef Xform "Root"\n{\n}\n')
        with open(os.path.join(bundle, "tex.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\0" * 16)

        out1 = os.path.join(tmp, "out1.reality")
        out2 = os.path.join(tmp, "out2.reality")
        r1 = compile_rkassets(bundle, out1)
        r2 = compile_rkassets(bundle, out2)
        assert r1["sha256"] == r2["sha256"], "compile_rkassets must be deterministic"
        assert check_reality(out1) == [], check_reality(out1)

        with zipfile.ZipFile(out1, "r") as zf:
            nested = os.path.join(tmp, "extracted.usdz")
            with open(nested, "wb") as f:
                f.write(zf.read("assets/Scene.usdz"))
            assert usdz.check(nested) == [], usdz.check(nested)

        # Reject output inside bundle
        try:
            compile_rkassets(bundle, os.path.join(bundle, "Scene.usda"))
            raise AssertionError("expected error writing inside bundle")
        except ValueError:
            pass

        # Reject symlink output
        sym_out = os.path.join(tmp, "link.reality")
        os.symlink(out1, sym_out)
        try:
            compile_rkassets(bundle, sym_out)
            raise AssertionError("expected error on symlink output")
        except ValueError:
            pass

        # Reject Scene.usdz collision inside bundle
        col1 = os.path.join(tmp, "ColScene.rkassets")
        os.makedirs(col1)
        with open(os.path.join(col1, "Scene.usda"), "w", encoding="utf-8") as f:
            f.write('#usda 1.0\ndef Xform "Root" {}\n')
        with open(os.path.join(col1, "Scene.usdz"), "wb") as f:
            f.write(b"x")
        try:
            compile_rkassets(col1, os.path.join(tmp, "col1.reality"))
            raise AssertionError("expected error on Scene.usdz collision")
        except ValueError:
            pass

        # Reject duplicate basename across subdirectories
        col2 = os.path.join(tmp, "ColBase.rkassets")
        os.makedirs(os.path.join(col2, "a"))
        os.makedirs(os.path.join(col2, "b"))
        with open(os.path.join(col2, "Scene.usda"), "w", encoding="utf-8") as f:
            f.write('#usda 1.0\ndef Xform "Root" {}\n')
        for sub in ("a", "b"):
            with open(os.path.join(col2, sub, "t.png"), "wb") as f:
                f.write(b"x")
        try:
            compile_rkassets(col2, os.path.join(tmp, "col2.reality"))
            raise AssertionError("expected error on duplicate basename")
        except ValueError:
            pass

        # Reject symlinked file inside bundle
        sym_b = os.path.join(tmp, "SymFile.rkassets")
        os.makedirs(sym_b)
        with open(os.path.join(sym_b, "Scene.usda"), "w", encoding="utf-8") as f:
            f.write('#usda 1.0\ndef Xform "Root" {}\n')
        os.symlink(out1, os.path.join(sym_b, "evil.png"))
        try:
            compile_rkassets(sym_b, os.path.join(tmp, "symb.reality"))
            raise AssertionError("expected error on symlinked bundle file")
        except ValueError:
            pass

        # Reject empty bundle
        empty = os.path.join(tmp, "Empty.rkassets")
        os.makedirs(empty)
        try:
            compile_rkassets(empty, os.path.join(tmp, "empty.reality"))
            raise AssertionError("expected error on empty bundle")
        except ValueError:
            pass
    print("compile_reality ok")


def main(argv):
    if argv[:1] == ["--self-test"]:
        self_test()
        return 0
    if argv[:1] == ["compile"] and len(argv) >= 3:
        plat = "visionOS"
        rest = argv[3:]
        i = 0
        while i < len(rest):
            if rest[i] == "--platform" and i + 1 < len(rest):
                plat = rest[i + 1]
                i += 2
            else:
                print(f"unknown option: {rest[i]}", file=sys.stderr)
                return 2
        try:
            res = compile_rkassets(argv[1], argv[2], platform=plat)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(res, sort_keys=True))
        return 0
    if argv[:1] == ["inspect"] and len(argv) == 2:
        errs = check_reality(argv[1])
        print("\n".join(errs) or "ok")
        return 1 if errs else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
