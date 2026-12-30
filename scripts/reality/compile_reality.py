#!/usr/bin/env python3 -I
"""Compile a Reality Composer Pro `.rkassets` bundle into a deterministic `.reality` archive on Linux.

  python3 -I scripts/reality/compile_reality.py compile <input.rkassets> <output.reality> [--platform visionOS]
  python3 -I scripts/reality/compile_reality.py inspect <file.reality>
  python3 -I scripts/reality/compile_reality.py --self-test

The output `.reality` is an uncompressed zip archive containing:
  - `header.json` (format metadata matching Apple RealityKit archive layout)
  - `assetMap.json` (deterministic SHA-256-derived GUIDs for every asset entry)
  - `assets/<relpath>.usdz` (USDZ-packed scene layers and sibling assets)
  - `assets/<relpath>` (raw auxiliary assets such as textures, audio, or shaders)

All entries are stored uncompressed (method 0), 64-byte aligned, with fixed timestamps so repeated
runs produce byte-for-byte identical archives. Stdlib only.
"""
import hashlib
import json
import os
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


def _collect_files(rkassets_dir):
    if not os.path.isdir(rkassets_dir):
        raise ValueError(f"not a directory: {rkassets_dir}")
    root_abs = os.path.realpath(rkassets_dir)
    files = []
    for dirpath, dirnames, filenames in os.walk(root_abs):
        dirnames.sort()
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            full = os.path.join(dirpath, fn)
            real = os.path.realpath(full)
            if not real.startswith(root_abs + os.sep) and real != root_abs:
                raise ValueError(f"path escapes .rkassets bundle: {full}")
            rel = os.path.relpath(full, root_abs).replace(os.sep, "/")
            files.append((rel, full))
    return files


def compile_rkassets(rkassets_dir, out_path, platform="visionOS"):
    """Compile `rkassets_dir` into a deterministic `.reality` archive at `out_path`.

    Returns a summary dict with `output`, `platform`, `entries`, and `sha256`.
    """
    files = _collect_files(rkassets_dir)
    if not files:
        raise ValueError(f"empty .rkassets bundle: {rkassets_dir}")

    usd_layers = [(rel, full) for rel, full in files if rel.lower().endswith(USD_EXTS)]
    if not usd_layers:
        raise ValueError(f"no USD scene layer (.usd/.usda/.usdc) found in {rkassets_dir}")

    # Prefer Scene.usda / Scene.usd / Scene.usdc as the primary root layer when present.
    usd_layers.sort(key=lambda item: (0 if os.path.splitext(os.path.basename(item[0]))[0].lower() == "scene" else 1, item[0]))
    primary_rel, primary_full = usd_layers[0]
    other_files = [full for rel, full in files if full != primary_full]

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    asset_map = {}
    packed_entries = []

    with tempfile.TemporaryDirectory(prefix="inix-reality-") as tmp:
        scene_usdz = os.path.join(tmp, "Scene.usdz")
        usdz.pack(scene_usdz, primary_full, other_files)
        scene_bytes = open(scene_usdz, "rb").read()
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
            data = open(full, "rb").read()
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

        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_STORED) as zf:
            _write_aligned(zf, "header.json", header_bytes)
            _write_aligned(zf, "assetMap.json", map_bytes)
            for name, payload in packed_entries:
                _write_aligned(zf, name, payload)

    out_bytes = open(out_path, "rb").read()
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
    raw = open(path, "rb").read()
    try:
        zf = zipfile.ZipFile(path, "r")
    except zipfile.BadZipFile as exc:
        return [f"not a zip: {exc}"]
    infos = zf.infolist()
    names = [i.filename for i in infos]
    for req in ("header.json", "assetMap.json", "assets/Scene.usdz"):
        if req not in names:
            bad.append(f"missing required entry {req}")
    for i in infos:
        if i.compress_type != zipfile.ZIP_STORED:
            bad.append(f"{i.filename}: compressed")
        n, m = struct.unpack_from("<HH", raw, i.header_offset + 26)
        if (i.header_offset + 30 + n + m) % 64:
            bad.append(f"{i.filename}: data not 64-byte aligned")
    if "header.json" in names:
        h = json.loads(zf.read("header.json").decode("utf-8"))
        if h.get("rootScene") != "assets/Scene.usdz":
            bad.append("header.json rootScene mismatch")
    if "assetMap.json" in names:
        am = json.loads(zf.read("assetMap.json").decode("utf-8"))
        if not am:
            bad.append("assetMap.json is empty")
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
        res = compile_rkassets(argv[1], argv[2], platform=plat)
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
