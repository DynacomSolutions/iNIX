#!/usr/bin/env python3 -I
"""Distributed Metal shader cache pack/unpack/merge helper for iNIX CI runners.

Synchronises content-addressed entries produced by
`scripts/swiftbuild/standins/metal.py` (`compile_source_cached`) across CI
runners with:
  - Deterministic PAX tar.gz packing (sorted entries, mtime=0, uid/gid=0).
  - SHA-256 verification of both the archive `index.json` and each entry's
    `manifest.json`.
  - Compiler-version key isolation using the exact module hash set from
    `metal.py` (`standin_metal`, `metal`, `msl`, `mslparse`, `reflect`,
    `bcw`, `llir`, `bitcode`, `airv29` plus `VERSION_STRING`), preventing
    poisoning across compiler updates.
  - Strict symlink/hardlink/special-file and path-traversal rejection.
  - Incremental streaming extraction (`r|`) over a bounded gzip stream with strict total byte budget.
  - Atomic installation and corrupt-entry eviction so bad cache state never
    breaks a build.

Security note: SHA-256 manifests prove integrity, not origin. Trusted branches
and release jobs must NEVER merge Metal cache archives produced by untrusted
fork or pull-request jobs.

Uses only the Python standard library and works offline under `python3 -I`.
"""

import argparse
import errno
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
import zlib

HERE = os.path.dirname(os.path.realpath(__file__))
METAL_STANDIN_PATH = os.path.normpath(os.path.join(HERE, "../swiftbuild/standins/metal.py"))

SCHEMA_VERSION = 1
INDEX_NAME = "index.json"
ALLOWED_ENTRY_FILES = frozenset(
    {"manifest.json", "shader.air", "shader.inix.metallib", "default.metallib"}
)
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
MAX_ENTRY_BYTES = 128 * 1024 * 1024  # 128 MiB per shader file
MAX_TOTAL_BYTES = 512 * 1024 * 1024  # 512 MiB total extracted budget
MAX_ENTRIES = 50000
MAX_ARCHIVE_MEMBERS = (MAX_ENTRIES * 3) + 1
STREAM_HEADER_SLACK_BYTES = MAX_ARCHIVE_MEMBERS * 4096  # tar/PAX header + padding slack per member
STREAM_CHUNK_BYTES = 64 * 1024


class _BoundedReader:
    """Wraps a readable binary stream and caps total decompressed bytes read."""

    def __init__(self, stream: t.BinaryIO, max_bytes: int) -> None:
        self._stream = stream
        self._max_bytes = max_bytes
        self._read = 0

    def read(self, size: int = -1) -> bytes:
        chunk = self._stream.read(size)
        if chunk:
            self._read += len(chunk)
            if self._read > self._max_bytes:
                raise ValueError(f"decompressed archive exceeds byte budget ({self._max_bytes} bytes)")
        return chunk


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(STREAM_CHUNK_BYTES), b""):
            h.update(chunk)
    return h.hexdigest()


def _validate_cache_dir(path: str, label: str = "cache_dir") -> str:
    """Reject empty/whitespace paths, `.`, `/`, cwd, and any parent of cwd."""
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        raise ValueError(f"invalid {label}: {path!r}")
    if path.strip() == ".":
        raise ValueError(f"unsafe {label}: {path!r}")
    abs_path = os.path.abspath(path)
    real_path = os.path.realpath(abs_path)
    cwd_real = os.path.realpath(os.getcwd())
    if real_path == os.sep:
        raise ValueError(f"refusing to use filesystem root as {label}: {path!r}")
    try:
        common = os.path.commonpath([real_path, cwd_real])
    except ValueError:
        common = ""
    if common == real_path:
        raise ValueError(f"refusing to use cwd or parent of cwd as {label}: {path!r}")
    return abs_path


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


def _validate_entry_dir(entry_dir: str, key: str) -> tuple[dict[str, t.Any], dict[str, tuple[str, int, str]]]:
    """Validate a single `compile_source_cached` entry directory.

    Returns `(manifest, files_meta)` where `files_meta` maps filename to
    `(sha256, size, full_path)`.
    """
    if not _HEX64_RE.fullmatch(key):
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

    meta_path = os.path.join(entry_dir, "manifest.json")
    meta_raw = _read_regular_bytes(meta_path)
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
    if set(names) != {"manifest.json", "shader.air", second_name}:
        raise ValueError(f"cache entry {key!r} has unexpected extra files")

    air_path = os.path.join(entry_dir, "shader.air")
    second_path = os.path.join(entry_dir, second_name)
    for fp in (air_path, second_path):
        fst = os.lstat(fp)
        if stat.S_ISLNK(fst.st_mode) or not stat.S_ISREG(fst.st_mode):
            raise ValueError(f"non-regular file in cache entry {key!r}: {fp}")
        if fst.st_size > MAX_ENTRY_BYTES:
            raise ValueError(f"file exceeds max size in cache entry {key!r}: {fp}")

    air_sha = _sha256_file(air_path)
    second_sha = _sha256_file(second_path)
    if meta.get("air_sha256") != air_sha:
        raise ValueError(f"cache entry {key!r} shader.air SHA-256 mismatch")
    if meta.get(second_key) != second_sha:
        raise ValueError(f"cache entry {key!r} {second_name} SHA-256 mismatch")

    files_meta = {
        "manifest.json": (_sha256(meta_raw), len(meta_raw), meta_path),
        "shader.air": (air_sha, os.lstat(air_path).st_size, air_path),
        second_name: (second_sha, os.lstat(second_path).st_size, second_path),
    }
    return meta, files_meta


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
    if not _HEX64_RE.fullmatch(key):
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


def _new_pax_info(name: str, size: int) -> tarfile.TarInfo:
    ti = tarfile.TarInfo(name=name)
    ti.type = tarfile.REGTYPE
    ti.size = size
    ti.mtime = 0
    ti.uid = 0
    ti.gid = 0
    ti.uname = ""
    ti.gname = ""
    ti.mode = 0o644
    ti.pax_headers = {}
    return ti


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
    if not _HEX64_RE.fullmatch(active_digest):
        raise ValueError(f"invalid compiler_digest: {active_digest!r}")

    cache_abs = _validate_cache_dir(cache_dir, "cache_dir")
    if not os.path.isdir(cache_abs):
        os.makedirs(cache_abs, exist_ok=True)
    out_abs = os.path.abspath(archive_path)
    out_dir = os.path.dirname(out_abs)
    os.makedirs(out_dir, exist_ok=True)

    packed_entries: list[tuple[str, dict[str, t.Any], dict[str, tuple[str, int, str]]]] = []
    index_entries: dict[str, dict[str, t.Any]] = {}
    total_bytes = 0

    for name in sorted(os.listdir(cache_abs)):
        entry_path = os.path.join(cache_abs, name)
        # Skip transient temp dirs created by concurrent writers and non-64-hex entries.
        if not _HEX64_RE.fullmatch(name):
            continue
        try:
            meta, files_meta = _validate_entry_dir(entry_path, name)
        except (OSError, ValueError, UnicodeDecodeError, RecursionError) as exc:
            msg = f"metal-cache-sync: skipping corrupt entry {name!r}: {exc}"
            print(msg, file=sys.stderr)
            warnings.append(msg)
            if evict_corrupt and _HEX64_RE.fullmatch(name):
                try:
                    _remove_path_safely(entry_path)
                    evicted.append(name)
                except OSError:
                    pass
            continue

        entry_bytes = sum(sz for _sha, sz, _fp in files_meta.values())
        total_bytes += entry_bytes
        if total_bytes > MAX_TOTAL_BYTES:
            raise ValueError(f"metal cache exceeds max total byte budget ({MAX_TOTAL_BYTES} bytes)")
        packed_entries.append((name, meta, files_meta))
        index_entries[name] = {
            "mode": meta["mode"],
            "files": {fname: sha for fname, (sha, _sz, _fp) in sorted(files_meta.items())},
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
    if len(index_bytes) > 16 * 1024 * 1024:
        raise ValueError("index.json exceeds 16 MiB limit")
    if total_bytes + len(index_bytes) > MAX_TOTAL_BYTES:
        raise ValueError(
            f"metal cache (including index.json) exceeds max total byte budget ({MAX_TOTAL_BYTES} bytes)"
        )

    fd, tmp_path = tempfile.mkstemp(prefix=".inix-metal-cache.", suffix=".tmp", dir=out_dir)
    os.close(fd)
    try:
        with open(tmp_path, "wb") as raw_fh:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, mtime=0) as gz_fh:
                with tarfile.open(fileobj=gz_fh, mode="w", format=tarfile.PAX_FORMAT) as tf:
                    tf.addfile(_new_pax_info(INDEX_NAME, len(index_bytes)), io.BytesIO(index_bytes))
                    for key, _meta, files_meta in packed_entries:
                        for fname in sorted(files_meta.keys()):
                            _sha, size, full_path = files_meta[fname]
                            with open(full_path, "rb") as src_fh:
                                tf.addfile(_new_pax_info(f"{key}/{fname}", size), src_fh)
        os.replace(tmp_path, out_abs)
        tmp_path = ""
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)

    return {
        "status": "packed",
        "archive": out_abs,
        "archive_sha256": _sha256_file(out_abs),
        "compiler_digest": active_digest,
        "packed_count": len(packed_entries),
        "evicted_corrupt": evicted,
        "warnings": warnings,
    }


def _install_entry_atomically(dest_dir: str, key: str, staged_entry_dir: str) -> str:
    """Atomically install a verified staged shader entry into `dest_dir`.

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
        except (OSError, ValueError, UnicodeDecodeError, RecursionError):
            replaced_corrupt = True

    os.chmod(staged_entry_dir, 0o755)
    stale_path = None
    try:
        if replaced_corrupt:
            try:
                est = os.lstat(entry_path)
            except FileNotFoundError:
                replaced_corrupt = False
            else:
                try:
                    if stat.S_ISDIR(est.st_mode) and not stat.S_ISLNK(est.st_mode):
                        stale_path = tempfile.mkdtemp(prefix=f"{key}.stale.", dir=dest_dir)
                    else:
                        fd, stale_path = tempfile.mkstemp(prefix=f"{key}.stale.", dir=dest_dir)
                        os.close(fd)
                    os.replace(entry_path, stale_path)
                except FileNotFoundError:
                    if stale_path and os.path.lexists(stale_path):
                        _remove_path_safely(stale_path)
                    stale_path = None
                    replaced_corrupt = False
        try:
            os.replace(staged_entry_dir, entry_path)
        except OSError as exc:
            if isinstance(exc, FileExistsError) or exc.errno in (errno.EEXIST, errno.ENOTEMPTY):
                # Only treat as skipped_existing if a valid entry now exists on disk.
                try:
                    _validate_entry_dir(entry_path, key)
                    return "skipped_existing"
                except (OSError, ValueError, UnicodeDecodeError, RecursionError):
                    pass
            raise
        return "replaced_corrupt" if replaced_corrupt else "imported"
    finally:
        if stale_path and os.path.lexists(stale_path):
            _remove_path_safely(stale_path)


def unpack_or_merge_metal_cache(
    archive_path: str,
    dest_dir: str,
    *,
    expected_compiler_digest: t.Optional[str] = None,
    strict: bool = False,
) -> dict[str, t.Any]:
    """Verify and atomically unpack/merge a Metal shader cache archive into `dest_dir`.

    Streams members directly to a staging directory with strict byte budgets.
    Never breaks a build when `strict=False`: corrupt archives, truncations,
    deeply nested JSON, or compiler-digest mismatches emit a warning to stderr
    and return cleanly.
    """
    warnings: list[str] = []
    dest_abs = _validate_cache_dir(dest_dir, "dest_dir")
    os.makedirs(dest_abs, exist_ok=True)
    active_digest = expected_compiler_digest or compiler_version_info()["compiler_digest"]

    def _reject(reason: str, status: str) -> dict[str, t.Any]:
        print(f"metal-cache-sync: warning: {reason}", file=sys.stderr)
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

    staging_root = tempfile.mkdtemp(prefix=".inix-metal-stage.", dir=dest_abs)
    try:
        index_obj: t.Optional[dict[str, t.Any]] = None
        grouped_sha: dict[str, dict[str, str]] = {}
        seen_members: set[str] = set()
        total_bytes = 0
        member_count = 0

        stream_budget = MAX_TOTAL_BYTES + STREAM_HEADER_SLACK_BYTES
        with open(archive_path, "rb") as raw_fh:
            with gzip.GzipFile(filename="", mode="rb", fileobj=raw_fh) as gz_fh:
                bounded = _BoundedReader(gz_fh, stream_budget)
                with tarfile.open(fileobj=bounded, mode="r|") as tf:
                    for member in tf:
                        member_count += 1
                        if member_count > (MAX_ENTRIES * 3) + 1:
                            raise ValueError(f"archive exceeds max member count ({member_count})")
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
                        total_bytes += member.size
                        if total_bytes > MAX_TOTAL_BYTES:
                            raise ValueError(
                                f"archive exceeds total extracted byte budget ({MAX_TOTAL_BYTES} bytes)"
                            )

                        fh = tf.extractfile(member)
                        if fh is None:
                            raise ValueError(f"cannot read member: {rel!r}")

                        if rel == INDEX_NAME:
                            if member.size > 16 * 1024 * 1024:
                                raise ValueError("index.json exceeds 16 MiB limit")
                            raw_idx = fh.read(member.size + 1)
                            if len(raw_idx) != member.size:
                                raise ValueError("truncated index.json member")
                            parsed = json.loads(raw_idx.decode("utf-8"))
                            if not isinstance(parsed, dict):
                                raise ValueError("index.json must be a JSON object")
                            index_obj = parsed
                        else:
                            key, fname = rel.split("/")
                            entry_stage = os.path.join(staging_root, key)
                            os.makedirs(entry_stage, mode=0o755, exist_ok=True)
                            target = os.path.join(entry_stage, fname)
                            file_h = hashlib.sha256()
                            written = 0
                            with open(target, "wb") as out_fh:
                                while True:
                                    chunk = fh.read(STREAM_CHUNK_BYTES)
                                    if not chunk:
                                        break
                                    written += len(chunk)
                                    if written > member.size or written > MAX_ENTRY_BYTES:
                                        raise ValueError(f"member exceeded declared size: {rel!r}")
                                    file_h.update(chunk)
                                    out_fh.write(chunk)
                            if written != member.size:
                                raise ValueError(f"truncated member: {rel!r}")
                            os.chmod(target, 0o644)
                            grouped_sha.setdefault(key, {})[fname] = file_h.hexdigest()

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
        if set(index_entries.keys()) != set(grouped_sha.keys()):
            raise ValueError("archive entry set does not match index.json")

        # Validate every staged entry against BOTH index.json and entry manifest.json before installing.
        validated_keys: list[str] = []
        for key in sorted(index_entries.keys()):
            meta_idx = index_entries[key]
            actual_shas = grouped_sha[key]
            if not isinstance(meta_idx, dict):
                raise ValueError(f"invalid index entry for {key!r}")
            idx_files = meta_idx.get("files")
            if not isinstance(idx_files, dict) or set(idx_files.keys()) != set(actual_shas.keys()):
                raise ValueError(f"file list mismatch for entry {key!r}")
            for fname, expected_sha in idx_files.items():
                if actual_shas[fname] != expected_sha:
                    raise ValueError(f"SHA-256 mismatch for {key}/{fname}")

            entry_stage = os.path.join(staging_root, key)
            entry_meta, _files_meta = _validate_entry_dir(entry_stage, key)
            if entry_meta.get("mode") != meta_idx.get("mode"):
                raise ValueError(f"entry {key!r} mode mismatch against index.json")
            validated_keys.append(key)

        imported = 0
        skipped = 0
        replaced = 0
        for key in validated_keys:
            entry_stage = os.path.join(staging_root, key)
            outcome = _install_entry_atomically(dest_abs, key, entry_stage)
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
    except (
        ValueError,
        tarfile.TarError,
        gzip.BadGzipFile,
        EOFError,
        zlib.error,
        OSError,
        UnicodeDecodeError,
        RecursionError,
    ) as exc:
        return _reject(f"corrupt or unsafe archive: {exc}", status="corrupt_fallback")
    finally:
        if os.path.exists(staging_root):
            shutil.rmtree(staging_root, ignore_errors=True)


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
