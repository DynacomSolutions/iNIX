#!/usr/bin/env python3 -I
"""Distributed Metal shader cache pack/unpack/merge helper for iNIX CI runners.

Synchronises content-addressed entries produced by
`scripts/swiftbuild/standins/metal.py` (`compile_source_cached`) across CI
runners with:
  - Deterministic tar.gz packing (sorted entries, mtime=0, uid/gid=0).
  - SHA-256 verification of both the archive `index.json` and each entry's
    `manifest.json`.
  - Compiler-version key isolation using the exact module hash set from
    `metal.py` (`standin_metal`, `metal`, `msl`, `mslparse`, `reflect`,
    `bcw`, `llir`, `bitcode`, `airv29` plus `VERSION_STRING`), preventing
    poisoning across compiler updates.
  - Strict symlink/hardlink/special-file and path-traversal rejection.
  - Atomic installation and corrupt-entry eviction so bad cache state never
    breaks a build.

Uses only the Python standard library and works offline under `python3 -I`.
"""

import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import sys
import tarfile
import tempfile
import typing as t

HERE = os.path.dirname(os.path.realpath(__file__))
METAL_STANDIN_PATH = os.path.normpath(os.path.join(HERE, "../swiftbuild/standins/metal.py"))

SCHEMA_VERSION = 1
INDEX_NAME = "index.json"
ALLOWED_ENTRY_FILES = frozenset(
    {"manifest.json", "shader.air", "shader.inix.metallib", "default.metallib"}
)
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
MAX_ENTRY_BYTES = 128 * 1024 * 1024  # 128 MiB per shader file
MAX_ENTRIES = 50000


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_metal_standin():
    spec = importlib.util.spec_from_file_location("inix_metal_standin_sync", METAL_STANDIN_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load metal stand-in from {METAL_STANDIN_PATH}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["inix_metal_standin_sync"] = mod
    spec.loader.exec_module(mod)
    return mod


def compiler_version_info() -> dict[str, t.Any]:
    """Return the Metal stand-in version string, module hashes, and combined digest."""
    mod = _load_metal_standin()
    modules = dict(sorted(mod._compiler_module_hashes().items()))
    payload = json.dumps(
        {
            "version": mod.VERSION_STRING,
            "compiler_modules": modules,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return {
        "version": mod.VERSION_STRING,
        "compiler_modules": modules,
        "compiler_digest": _sha256(payload),
    }


def _read_regular_bytes(path: str) -> bytes:
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise OSError(f"not a regular file: {path}")
    if st.st_size > MAX_ENTRY_BYTES:
        raise OSError(f"file exceeds max size ({st.st_size} bytes): {path}")
    with open(path, "rb") as fh:
        return fh.read()


def _validate_entry_dir(entry_dir: str, key: str) -> tuple[dict[str, t.Any], dict[str, bytes]]:
    """Validate a single `compile_source_cached` entry directory.

    Returns `(manifest, files_map)` where `files_map` holds exact raw bytes for
    `manifest.json`, `shader.air`, and the mode-specific second artifact.
    """
    if not _HEX64_RE.match(key):
        raise ValueError(f"invalid cache key directory name: {key!r}")
    st = os.lstat(entry_dir)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise ValueError(f"cache entry is not a real directory: {key!r}")

    names = sorted(os.listdir(entry_dir))
    for name in names:
        if name not in ALLOWED_ENTRY_FILES:
            raise ValueError(f"unexpected file {name!r} in cache entry {key!r}")
    if "manifest.json" not in names or "shader.air" not in names:
        raise ValueError(f"cache entry {key!r} missing manifest.json or shader.air")

    meta_raw = _read_regular_bytes(os.path.join(entry_dir, "manifest.json"))
    meta = json.loads(meta_raw.decode("utf-8"))
    if not isinstance(meta, dict):
        raise ValueError(f"cache entry {key!r} manifest is not a JSON object")
    if meta.get("key") != key:
        raise ValueError(f"cache entry {key!r} manifest key mismatch")
    mode = meta.get("mode")
    if mode == "air":
        second_name = "shader.inix.metallib"
        second_key = "sidecar_sha256"
    elif mode == "metallib":
        second_name = "default.metallib"
        second_key = "lib_sha256"
    else:
        raise ValueError(f"cache entry {key!r} has invalid mode {mode!r}")

    if second_name not in names:
        raise ValueError(f"cache entry {key!r} missing {second_name}")
    extra_expected = {"manifest.json", "shader.air", second_name}
    if set(names) != extra_expected:
        raise ValueError(f"cache entry {key!r} has unexpected extra files")

    air_raw = _read_regular_bytes(os.path.join(entry_dir, "shader.air"))
    second_raw = _read_regular_bytes(os.path.join(entry_dir, second_name))
    if meta.get("air_sha256") != _sha256(air_raw):
        raise ValueError(f"cache entry {key!r} shader.air SHA-256 mismatch")
    if meta.get(second_key) != _sha256(second_raw):
        raise ValueError(f"cache entry {key!r} {second_name} SHA-256 mismatch")

    files_map = {
        "manifest.json": meta_raw,
        "shader.air": air_raw,
        second_name: second_raw,
    }
    return meta, files_map


def _validate_archive_member_name(name: str) -> str:
    if not name or "\x00" in name or "\\" in name or name.startswith("/") or name.endswith("/"):
        raise ValueError(f"unsafe archive member path: {name!r}")
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"path traversal rejected in archive member: {name!r}")
    if name == INDEX_NAME:
        return INDEX_NAME
    if len(parts) != 2:
        raise ValueError(f"unexpected archive layout: {name!r}")
    key, fname = parts
    if not _HEX64_RE.match(key):
        raise ValueError(f"invalid cache key in archive: {key!r}")
    if fname not in ALLOWED_ENTRY_FILES:
        raise ValueError(f"unexpected filename in archive entry: {name!r}")
    return name


def _remove_path_safely(path: str) -> None:
    st = os.lstat(path)
    if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode):
        shutil.rmtree(path, ignore_errors=True)
    else:
        os.unlink(path)


def pack_metal_cache(
    cache_dir: str,
    archive_path: str,
    *,
    compiler_digest: t.Optional[str] = None,
    evict_corrupt: bool = False,
) -> dict[str, t.Any]:
    """Pack valid Metal shader cache entries deterministically into `archive_path`."""
    warnings: list[str] = []
    evicted: list[str] = []
    info = compiler_version_info()
    active_digest = compiler_digest or info["compiler_digest"]
    if not _HEX64_RE.match(active_digest):
        raise ValueError(f"invalid compiler_digest: {active_digest!r}")

    cache_abs = os.path.abspath(cache_dir)
    if not os.path.isdir(cache_abs):
        os.makedirs(cache_abs, exist_ok=True)
    out_abs = os.path.abspath(archive_path)
    out_dir = os.path.dirname(out_abs)
    os.makedirs(out_dir, exist_ok=True)

    packed_entries: list[tuple[str, dict[str, t.Any], dict[str, bytes]]] = []
    index_entries: dict[str, dict[str, t.Any]] = {}

    for name in sorted(os.listdir(cache_abs)):
        entry_path = os.path.join(cache_abs, name)
        # Skip transient temp dirs created by concurrent writers.
        if "." in name:
            continue
        try:
            meta, files_map = _validate_entry_dir(entry_path, name)
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            msg = f"metal-cache-sync: skipping corrupt entry {name!r}: {exc}"
            print(msg, file=sys.stderr)
            warnings.append(msg)
            if evict_corrupt:
                try:
                    _remove_path_safely(entry_path)
                    evicted.append(name)
                except OSError:
                    pass
            continue

        packed_entries.append((name, meta, files_map))
        index_entries[name] = {
            "mode": meta["mode"],
            "files": {fname: _sha256(raw) for fname, raw in sorted(files_map.items())},
        }
        if len(packed_entries) > MAX_ENTRIES:
            raise ValueError(f"metal cache exceeds max entry count ({MAX_ENTRIES})")

    index_obj = {
        "schema_version": SCHEMA_VERSION,
        "version": info["version"],
        "compiler_digest": active_digest,
        "entries": dict(sorted(index_entries.items())),
    }
    index_bytes = json.dumps(index_obj, sort_keys=True, indent=2).encode("utf-8")

    fd, tmp_path = tempfile.mkstemp(prefix=".inix-metal-cache.", suffix=".tmp", dir=out_dir)
    os.close(fd)
    try:
        with open(tmp_path, "wb") as raw_fh:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, mtime=0) as gz_fh:
                with tarfile.open(fileobj=gz_fh, mode="w", format=tarfile.USTAR_FORMAT) as tf:
                    ti = tarfile.TarInfo(name=INDEX_NAME)
                    ti.size = len(index_bytes)
                    ti.mtime = 0
                    ti.uid = 0
                    ti.gid = 0
                    ti.uname = ""
                    ti.gname = ""
                    ti.mode = 0o644
                    tf.addfile(ti, io.BytesIO(index_bytes))

                    for key, _meta, files_map in packed_entries:
                        for fname in sorted(files_map.keys()):
                            data = files_map[fname]
                            mti = tarfile.TarInfo(name=f"{key}/{fname}")
                            mti.size = len(data)
                            mti.mtime = 0
                            mti.uid = 0
                            mti.gid = 0
                            mti.uname = ""
                            mti.gname = ""
                            mti.mode = 0o644
                            tf.addfile(mti, io.BytesIO(data))
        os.replace(tmp_path, out_abs)
        tmp_path = ""
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)

    with open(out_abs, "rb") as fh:
        archive_sha = _sha256(fh.read())
    return {
        "status": "packed",
        "archive": out_abs,
        "archive_sha256": archive_sha,
        "compiler_digest": active_digest,
        "packed_count": len(packed_entries),
        "evicted_corrupt": evicted,
        "warnings": warnings,
    }


def _install_entry_atomically(dest_dir: str, key: str, files_map: dict[str, bytes]) -> str:
    """Atomically install a verified shader entry into `dest_dir`.

    Returns:
      - `"skipped_existing"` if a valid entry already exists for `key`
      - `"imported"` if installed into a missing slot
      - `"replaced_corrupt"` if a corrupt existing entry was evicted and replaced
    """
    entry_path = os.path.join(dest_dir, key)
    replaced_corrupt = False
    if os.path.lexists(entry_path):
        try:
            _validate_entry_dir(entry_path, key)
            return "skipped_existing"
        except (OSError, ValueError, UnicodeDecodeError):
            replaced_corrupt = True

    tmp_dir = tempfile.mkdtemp(prefix=f"{key}.sync.", dir=dest_dir)
    stale_dir = None
    try:
        for fname, data in sorted(files_map.items()):
            fpath = os.path.join(tmp_dir, fname)
            with open(fpath, "wb") as fh:
                fh.write(data)
            os.chmod(fpath, 0o644)
        if replaced_corrupt:
            stale_dir = tmp_dir + ".stale"
            try:
                os.replace(entry_path, stale_dir)
            except OSError:
                stale_dir = None
        try:
            os.replace(tmp_dir, entry_path)
            tmp_dir = ""
        except OSError:
            # Concurrent writer installed the same content-addressed entry.
            return "skipped_existing"
        return "replaced_corrupt" if replaced_corrupt else "imported"
    finally:
        if tmp_dir and os.path.exists(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)
        if stale_dir and os.path.lexists(stale_dir):
            _remove_path_safely(stale_dir)


def unpack_or_merge_metal_cache(
    archive_path: str,
    dest_dir: str,
    *,
    expected_compiler_digest: t.Optional[str] = None,
    strict: bool = False,
) -> dict[str, t.Any]:
    """Verify and atomically unpack/merge a Metal shader cache archive into `dest_dir`.

    Never breaks a build when `strict=False`: corrupt archives or compiler-digest
    mismatches emit a warning to stderr and return cleanly.
    """
    warnings: list[str] = []
    dest_abs = os.path.abspath(dest_dir)
    os.makedirs(dest_abs, exist_ok=True)
    active_digest = expected_compiler_digest or compiler_version_info()["compiler_digest"]

    def _reject(reason: str, status: str) -> dict[str, t.Any]:
        msg = f"metal-cache-sync: warning: {reason}"
        print(msg, file=sys.stderr)
        warnings.append(reason)
        if strict:
            raise ValueError(reason)
        return {
            "status": status,
            "dest": dest_abs,
            "compiler_digest": active_digest,
            "imported": 0,
            "skipped_existing": 0,
            "replaced_corrupt": 0,
            "rejected_compiler": 1 if status == "compiler_mismatch" else 0,
            "warnings": warnings,
        }

    if not os.path.isfile(archive_path):
        return _reject(f"archive not found: {archive_path}", status="miss")

    try:
        index_obj: t.Optional[dict[str, t.Any]] = None
        grouped: dict[str, dict[str, bytes]] = {}
        seen_members: set[str] = set()

        with tarfile.open(archive_path, mode="r:*") as tf:
            members = tf.getmembers()
            if len(members) > (MAX_ENTRIES * 3) + 1:
                raise ValueError(f"archive exceeds max member count ({len(members)})")
            for member in members:
                if member.issym() or member.islnk():
                    raise ValueError(f"symlink/hardlink rejected in archive: {member.name!r}")
                if not member.isreg():
                    raise ValueError(f"non-regular member rejected in archive: {member.name!r}")
                rel = _validate_archive_member_name(member.name)
                if rel in seen_members:
                    raise ValueError(f"duplicate member rejected in archive: {rel!r}")
                seen_members.add(rel)
                if member.size < 0 or member.size > MAX_ENTRY_BYTES:
                    raise ValueError(f"member exceeds max size: {rel!r}")
                fh = tf.extractfile(member)
                if fh is None:
                    raise ValueError(f"cannot read member: {rel!r}")
                data = fh.read()
                if len(data) != member.size:
                    raise ValueError(f"truncated member: {rel!r}")

                if rel == INDEX_NAME:
                    parsed = json.loads(data.decode("utf-8"))
                    if not isinstance(parsed, dict):
                        raise ValueError("index.json must be a JSON object")
                    index_obj = parsed
                else:
                    key, fname = rel.split("/")
                    grouped.setdefault(key, {})[fname] = data

        if index_obj is None:
            raise ValueError("missing index.json in archive")
        if index_obj.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"unsupported index schema_version: {index_obj.get('schema_version')!r}")

        archive_digest = index_obj.get("compiler_digest")
        if archive_digest != active_digest:
            return _reject(
                f"compiler digest mismatch (archive={archive_digest!r}, local={active_digest!r}); "
                "refusing archive to prevent cross-compiler poisoning",
                status="compiler_mismatch",
            )

        index_entries = index_obj.get("entries")
        if not isinstance(index_entries, dict):
            raise ValueError("index.json entries must be a JSON object")
        if set(index_entries.keys()) != set(grouped.keys()):
            raise ValueError("archive entry set does not match index.json")

        # Validate every entry BEFORE installing any of them.
        validated: list[tuple[str, dict[str, bytes]]] = []
        for key in sorted(index_entries.keys()):
            meta_idx = index_entries[key]
            files_map = grouped[key]
            if not isinstance(meta_idx, dict):
                raise ValueError(f"invalid index entry for {key!r}")
            idx_files = meta_idx.get("files")
            if not isinstance(idx_files, dict) or set(idx_files.keys()) != set(files_map.keys()):
                raise ValueError(f"file list mismatch for entry {key!r}")
            for fname, expected_sha in idx_files.items():
                if _sha256(files_map[fname]) != expected_sha:
                    raise ValueError(f"SHA-256 mismatch for {key}/{fname}")

            if "manifest.json" not in files_map or "shader.air" not in files_map:
                raise ValueError(f"entry {key!r} missing manifest.json or shader.air")
            entry_meta = json.loads(files_map["manifest.json"].decode("utf-8"))
            if not isinstance(entry_meta, dict) or entry_meta.get("key") != key:
                raise ValueError(f"entry {key!r} manifest key mismatch")
            mode = entry_meta.get("mode")
            if mode != meta_idx.get("mode"):
                raise ValueError(f"entry {key!r} mode mismatch against index.json")
            if mode == "air":
                second_name, second_key = "shader.inix.metallib", "sidecar_sha256"
            elif mode == "metallib":
                second_name, second_key = "default.metallib", "lib_sha256"
            else:
                raise ValueError(f"entry {key!r} invalid mode {mode!r}")
            if set(files_map.keys()) != {"manifest.json", "shader.air", second_name}:
                raise ValueError(f"entry {key!r} invalid file set")
            if entry_meta.get("air_sha256") != _sha256(files_map["shader.air"]):
                raise ValueError(f"entry {key!r} manifest air_sha256 mismatch")
            if entry_meta.get(second_key) != _sha256(files_map[second_name]):
                raise ValueError(f"entry {key!r} manifest {second_key} mismatch")
            validated.append((key, files_map))

        imported = 0
        skipped = 0
        replaced = 0
        for key, files_map in validated:
            outcome = _install_entry_atomically(dest_abs, key, files_map)
            if outcome == "imported":
                imported += 1
            elif outcome == "replaced_corrupt":
                replaced += 1
            else:
                skipped += 1

        return {
            "status": "merged",
            "dest": dest_abs,
            "compiler_digest": active_digest,
            "imported": imported,
            "skipped_existing": skipped,
            "replaced_corrupt": replaced,
            "rejected_compiler": 0,
            "warnings": warnings,
        }
    except (ValueError, tarfile.TarError, gzip.BadGzipFile, OSError, UnicodeDecodeError) as exc:
        return _reject(f"corrupt or unsafe archive: {exc}", status="corrupt_fallback")


def main(argv: t.Optional[t.Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Distributed Metal shader cache sync helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_dig = sub.add_parser("digest", help="Print the local Metal compiler version digest JSON")
    p_dig.set_defaults(func=lambda _a: (print(json.dumps(compiler_version_info(), sort_keys=True)), 0)[1])

    p_pack = sub.add_parser("pack", help="Deterministically pack a Metal shader cache directory")
    p_pack.add_argument("--cache-dir", required=True)
    p_pack.add_argument("--archive", dest="archive_path", required=True)
    p_pack.add_argument("--compiler-digest", default=None)
    p_pack.add_argument("--evict-corrupt", action="store_true")
    p_pack.set_defaults(
        func=lambda a: (
            print(
                json.dumps(
                    pack_metal_cache(
                        a.cache_dir,
                        a.archive_path,
                        compiler_digest=a.compiler_digest,
                        evict_corrupt=a.evict_corrupt,
                    ),
                    sort_keys=True,
                )
            ),
            0,
        )[1]
    )

    for name in ("unpack", "merge"):
        p_m = sub.add_parser(name, help="Verify and atomically merge a Metal shader cache archive")
        p_m.add_argument("--archive", dest="archive_path", required=True)
        p_m.add_argument("--dest-dir", required=True)
        p_m.add_argument("--expected-compiler-digest", default=None)
        p_m.add_argument("--strict", action="store_true")
        p_m.set_defaults(
            func=lambda a: (
                print(
                    json.dumps(
                        unpack_or_merge_metal_cache(
                            a.archive_path,
                            a.dest_dir,
                            expected_compiler_digest=a.expected_compiler_digest,
                            strict=a.strict,
                        ),
                        sort_keys=True,
                    )
                ),
                0,
            )[1]
        )

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ValueError as exc:
        print(f"metal-cache-sync: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
