#!/usr/bin/env python3 -I
"""Standardised, deterministic CI remote/BuildKit cache helper for iNIX.

Provides:
  - Deterministic cache key computation combining toolchain/compiler digest,
    target triple, SDK version, host arch, extra salt, and source/manifest hash
    (prevents unversioned, ambiguous, or cross-target cache poisoning).
  - GitHub-hosted `actions/cache` key/restore-key/path descriptor generation.
  - BuildKit registry cache flag generation (`--cache-from` / `--cache-to type=registry`)
    that always preserves target, SDK, and toolchain isolation.
  - `sccache`, SwiftPM scratch, and Metal shader cache directory layout helpers.
  - Safe, atomic PAX tar.gz archive export/import with empty-directory
    preservation, symlink and path-traversal rejection, strict streaming size
    budgets, SHA-256 manifest verification, and corruption self-healing.

Security note: SHA-256 manifests verify archive integrity, not origin. Never
restore or merge cache archives produced by untrusted fork or pull-request jobs
into trusted branches or release jobs.

This module uses only the Python standard library and works offline under `python3 -I`.
"""

import argparse
import gzip
import hashlib
import io
import json
import os
import posixpath
import re
import shlex
import shutil
import stat
import sys
import tarfile
import tempfile
import typing as t
import zlib

SCHEMA_VERSION = 1
DEFAULT_KEY_PREFIX = "inix-cache-v1"
CACHE_MARKER_NAME = ".inix-cache-meta.json"
DEFAULT_MAX_FILE_BYTES = 256 * 1024 * 1024  # 256 MiB per archive entry
DEFAULT_MAX_TOTAL_BYTES = 512 * 1024 * 1024  # 512 MiB total extracted budget
DEFAULT_MAX_ENTRIES = 20000
MAX_ARCHIVE_MEMBERS = DEFAULT_MAX_ENTRIES + 1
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

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
_SAFE_SCOPE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
_OCI_REF_RE = re.compile(
    r"^[a-zA-Z0-9][a-zA-Z0-9._:-]*(?:/[a-zA-Z0-9][a-zA-Z0-9._-]*)+(?::[A-Za-z0-9_][A-Za-z0-9._-]{0,127})?$"
)
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


class CacheError(ValueError):
    """Raised on invalid cache parameters or unsafe archive content in strict mode."""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def _require_token(name: str, value: str) -> str:
    val = (value or "").strip()
    if not val or not _SAFE_TOKEN_RE.fullmatch(val) or ".." in val:
        raise CacheError(f"invalid {name}: {value!r}")
    return val


def _validate_target_dir(path: str, label: str = "directory") -> str:
    """Reject empty/whitespace paths, `.`, `/`, cwd, and any parent of cwd."""
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        raise CacheError(f"invalid {label}: {path!r}")
    if path.strip() == ".":
        raise CacheError(f"unsafe {label}: {path!r}")
    abs_path = os.path.abspath(path)
    real_path = os.path.realpath(abs_path)
    cwd_real = os.path.realpath(os.getcwd())
    if real_path == os.sep:
        raise CacheError(f"refusing to use filesystem root as {label}: {path!r}")
    try:
        common = os.path.commonpath([real_path, cwd_real])
    except ValueError:
        common = ""
    if common == real_path:
        raise CacheError(f"refusing to use cwd or parent of cwd as {label}: {path!r}")
    return abs_path


def _validate_relpath(rel: str) -> str:
    if not isinstance(rel, str) or not rel or "\x00" in rel or "\\" in rel:
        raise CacheError(f"unsafe archive path: {rel!r}")
    rel = rel.rstrip("/") if rel.endswith("/") else rel
    if not rel or rel.startswith("/"):
        raise CacheError(f"absolute or empty archive path rejected: {rel!r}")
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise CacheError(f"path traversal segment rejected: {rel!r}")
    norm = posixpath.normpath(rel)
    if norm != rel or norm.startswith("/") or norm.startswith("../") or norm == "..":
        raise CacheError(f"non-canonical archive path rejected: {rel!r}")
    return norm


def _validate_oci_ref(ref: str) -> str:
    val = (ref or "").strip()
    if not val or "\x00" in val or any(c.isspace() for c in val) or "," in val:
        raise CacheError(f"invalid OCI registry ref: {ref!r}")
    if "://" in val or ".." in val:
        raise CacheError(f"invalid OCI registry ref: {ref!r}")
    if not _OCI_REF_RE.fullmatch(val):
        raise CacheError(f"invalid OCI registry ref format: {ref!r}")
    return val


def hash_inputs(paths: t.Sequence[str]) -> str:
    """Compute a deterministic SHA-256 digest over the given input files or directories.

    Preserves each input's positional index and normalised relative path so
    swapping two identically named files in different directories changes the hash.
    """
    h = hashlib.sha256()
    seen: list[tuple[str, str]] = []
    cwd_real = os.path.realpath(os.getcwd())
    for idx, raw_path in enumerate(paths):
        p = os.path.abspath(raw_path)
        if not os.path.lexists(p):
            raise CacheError(f"missing input path for manifest hash: {raw_path}")
        st = os.lstat(p)
        if stat.S_ISLNK(st.st_mode):
            raise CacheError(f"symlink rejected in manifest hash inputs: {raw_path}")
        if os.path.commonpath([p, cwd_real]) == cwd_real:
            label = os.path.relpath(p, cwd_real).replace(os.sep, "/")
        else:
            label = p.replace(os.sep, "/")
        if stat.S_ISREG(st.st_mode):
            with open(p, "rb") as fh:
                digest_h = hashlib.sha256()
                for chunk in iter(lambda: fh.read(STREAM_CHUNK_BYTES), b""):
                    digest_h.update(chunk)
                seen.append((f"{idx}:{label}", digest_h.hexdigest()))
        elif stat.S_ISDIR(st.st_mode):
            for dirpath, dirnames, filenames in os.walk(p, followlinks=False):
                dirnames.sort()
                filenames.sort()
                for dname in dirnames:
                    full_d = os.path.join(dirpath, dname)
                    if os.path.islink(full_d):
                        raise CacheError(f"symlink directory rejected in manifest hash inputs: {full_d}")
                for fname in filenames:
                    full_f = os.path.join(dirpath, fname)
                    fst = os.lstat(full_f)
                    if stat.S_ISLNK(fst.st_mode) or not stat.S_ISREG(fst.st_mode):
                        raise CacheError(f"non-regular file rejected in manifest hash inputs: {full_f}")
                    rel = os.path.relpath(full_f, p).replace(os.sep, "/")
                    with open(full_f, "rb") as fh:
                        digest_h = hashlib.sha256()
                        for chunk in iter(lambda: fh.read(STREAM_CHUNK_BYTES), b""):
                            digest_h.update(chunk)
                        seen.append((f"{idx}:{label}/{rel}", digest_h.hexdigest()))
        else:
            raise CacheError(f"non-regular input path rejected: {raw_path}")
    for rel, digest in sorted(seen):
        h.update(f"{rel}\0{digest}\n".encode("utf-8"))
    return h.hexdigest()


def compute_cache_key(
    *,
    toolchain_digest: str,
    target_triple: str,
    sdk_version: str,
    manifest_hash: str,
    kind: str = "build",
    prefix: str = DEFAULT_KEY_PREFIX,
    host_arch: str = "x86_64",
    extra: t.Optional[t.Mapping[str, str]] = None,
) -> dict[str, t.Any]:
    """Compute a deterministic, collision-isolated cache key descriptor.

    `scope` and `restore_keys` embed a SHA-256 digest of all isolation axes
    (prefix, kind, host_arch, target_triple, sdk_version, toolchain_digest, and
    extra) so no two distinct tuples can ever collide or cross-restore.
    """
    norm_prefix = _require_token("prefix", prefix)
    norm_kind = _require_token("kind", kind)
    norm_arch = _require_token("host_arch", host_arch)
    norm_target = _require_token("target_triple", target_triple)
    norm_sdk = _require_token("sdk_version", sdk_version)
    tc_raw = (toolchain_digest or "").strip()
    if not tc_raw:
        raise CacheError("toolchain_digest must not be empty")
    tc_hash = tc_raw if _SHA256_HEX_RE.fullmatch(tc_raw) else _sha256_text(tc_raw)
    mf_raw = (manifest_hash or "").strip()
    if not mf_raw:
        raise CacheError("manifest_hash must not be empty")
    mf_hash = mf_raw if _SHA256_HEX_RE.fullmatch(mf_raw) else _sha256_text(mf_raw)

    extra_norm = {str(k): str(v) for k, v in sorted((extra or {}).items())}
    scope_payload = json.dumps(
        {
            "schema_version": SCHEMA_VERSION,
            "prefix": norm_prefix,
            "kind": norm_kind,
            "host_arch": norm_arch,
            "toolchain_digest": tc_hash,
            "target_triple": norm_target,
            "sdk_version": norm_sdk,
            "extra": extra_norm,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    scope_hash = _sha256_text(scope_payload)

    payload = json.dumps(
        {
            "schema_version": SCHEMA_VERSION,
            "scope_hash": scope_hash,
            "manifest_hash": mf_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = _sha256_text(payload)
    scope = (
        f"{norm_prefix}-{norm_kind}-{norm_arch}-{norm_target}"
        f"-sdk-{norm_sdk}-tc-{tc_hash[:12]}-s-{scope_hash[:12]}"
    )
    primary_key = f"{scope}-m-{mf_hash[:12]}-{digest[:12]}"
    restore_keys = [f"{scope}-"]
    return {
        "schema_version": SCHEMA_VERSION,
        "key": primary_key,
        "restore_keys": restore_keys,
        "scope": scope,
        "digest": digest,
        "components": {
            "prefix": norm_prefix,
            "kind": norm_kind,
            "host_arch": norm_arch,
            "toolchain_digest": tc_hash,
            "target_triple": norm_target,
            "sdk_version": norm_sdk,
            "manifest_hash": mf_hash,
            "extra": extra_norm,
        },
    }


def cache_directories(root: str, *, create: bool = False) -> dict[str, str]:
    """Return standardised cache directories for sccache, SwiftPM scratch, and Metal shaders."""
    base = os.path.abspath(root)
    dirs = {
        "root": base,
        "sccache": os.path.join(base, "sccache"),
        "swiftpm_scratch": os.path.join(base, "swiftpm", "scratch"),
        "metal_shaders": os.path.join(base, "metal-shaders"),
        "archives": os.path.join(base, "archives"),
    }
    if create:
        for path in dirs.values():
            os.makedirs(path, exist_ok=True)
    return dirs


def actions_cache_config(
    *,
    cache_root: str,
    toolchain_digest: str,
    target_triple: str,
    sdk_version: str,
    manifest_hash: str,
    kind: str = "build",
    host_arch: str = "x86_64",
    include: t.Sequence[str] = ("sccache", "swiftpm_scratch", "metal_shaders"),
) -> dict[str, t.Any]:
    """Generate a deterministic `actions/cache` descriptor for GitHub-hosted runners."""
    dirs = cache_directories(cache_root, create=False)
    paths: list[str] = []
    for name in include:
        if name not in dirs or name == "root":
            raise CacheError(f"unknown cache directory key: {name!r}")
        paths.append(dirs[name])
    key_info = compute_cache_key(
        toolchain_digest=toolchain_digest,
        target_triple=target_triple,
        sdk_version=sdk_version,
        manifest_hash=manifest_hash,
        kind=kind,
        host_arch=host_arch,
    )
    return {
        "key": key_info["key"],
        "restore_keys": key_info["restore_keys"],
        "paths": paths,
        "env": {
            "SCCACHE_DIR": dirs["sccache"],
            "INIX_METAL_SHADER_CACHE": dirs["metal_shaders"],
        },
        "swiftpm_scratch_path": dirs["swiftpm_scratch"],
        "digest": key_info["digest"],
    }


def buildkit_cache_flags(
    *,
    registry_ref: str,
    target_triple: str,
    sdk_version: str,
    toolchain_digest: str,
    mode: str = "max",
    read_only: bool = False,
    ignore_error: bool = True,
    host_arch: str = "x86_64",
    scope: t.Optional[str] = None,
) -> dict[str, t.Any]:
    """Generate deterministic BuildKit `--cache-from` / `--cache-to` registry flags.

    Target triple, SDK version, host architecture, and toolchain digest are
    always bound into the final tag digest so explicit tags or custom scopes
    can never share cache layers across incompatible targets.
    """
    ref = _validate_oci_ref(registry_ref)
    if mode not in ("min", "max"):
        raise CacheError(f"invalid BuildKit cache mode: {mode!r} (expected 'min' or 'max')")
    norm_target = _require_token("target_triple", target_triple)
    norm_sdk = _require_token("sdk_version", sdk_version)
    norm_arch = _require_token("host_arch", host_arch)
    tc_raw = (toolchain_digest or "").strip()
    if not tc_raw:
        raise CacheError("toolchain_digest must not be empty")
    tc_hash = tc_raw if _SHA256_HEX_RE.fullmatch(tc_raw) else _sha256_text(tc_raw)

    last_slash = ref.rfind("/")
    last_colon = ref.rfind(":")
    has_explicit_tag = last_colon > last_slash
    if has_explicit_tag and scope:
        raise CacheError("cannot specify both an explicit registry tag and --scope")

    base_repo = ref[:last_colon] if has_explicit_tag else ref
    explicit_tag = ref[last_colon + 1 :] if has_explicit_tag else ""

    iso_payload = json.dumps(
        {
            "host_arch": norm_arch,
            "target_triple": norm_target,
            "sdk_version": norm_sdk,
            "toolchain_digest": tc_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    iso_hash = _sha256_text(iso_payload)[:12]

    if scope:
        clean_scope = scope.strip().strip("/")
        if not clean_scope or not _SAFE_SCOPE_RE.fullmatch(clean_scope) or ".." in clean_scope:
            raise CacheError(f"invalid BuildKit cache scope: {scope!r}")
        norm_scope = f"{clean_scope}-{norm_arch}-{norm_target}-sdk-{norm_sdk}-tc-{tc_hash[:12]}-{iso_hash}"
        raw_tag = f"buildcache-{norm_scope.replace('/', '-')}"
    elif has_explicit_tag:
        norm_scope = f"{norm_arch}-{norm_target}-sdk-{norm_sdk}-tc-{tc_hash[:12]}-{iso_hash}"
        raw_tag = f"{explicit_tag}-{iso_hash}"
    else:
        norm_scope = f"{norm_arch}-{norm_target}-sdk-{norm_sdk}-tc-{tc_hash[:12]}-{iso_hash}"
        raw_tag = f"buildcache-{norm_scope}"

    if len(raw_tag) > 128:
        raw_tag = f"{raw_tag[:115]}-{_sha256_text(raw_tag)[:12]}"
    full_ref = f"{base_repo}:{raw_tag}"
    _validate_oci_ref(full_ref)

    cache_from = f"type=registry,ref={full_ref}"
    flags = ["--cache-from", cache_from]
    cache_to = None
    if not read_only:
        parts = ["type=registry", f"ref={full_ref}", f"mode={mode}", "oci-mediatypes=true"]
        if ignore_error:
            parts.append("ignore-error=true")
        cache_to = ",".join(parts)
        flags.extend(["--cache-to", cache_to])

    return {
        "ref": full_ref,
        "scope": norm_scope,
        "cache_from": cache_from,
        "cache_to": cache_to,
        "flags": flags,
    }


def _new_pax_info(name: str, *, is_dir: bool = False, size: int = 0, mode: int = 0o644) -> tarfile.TarInfo:
    ti = tarfile.TarInfo(name=name)
    ti.type = tarfile.DIRTYPE if is_dir else tarfile.REGTYPE
    ti.size = 0 if is_dir else size
    ti.mtime = 0
    ti.uid = 0
    ti.gid = 0
    ti.uname = ""
    ti.gname = ""
    ti.mode = 0o755 if is_dir else mode
    ti.pax_headers = {}
    return ti


def pack_cache_dir(
    source_dir: str,
    archive_path: str,
    *,
    cache_key: str,
    metadata: t.Optional[t.Mapping[str, t.Any]] = None,
) -> dict[str, t.Any]:
    """Deterministically pack `source_dir` into a PAX tar.gz with a SHA-256 manifest.

    Preserves empty directories (e.g. bare Git repositories inside SwiftPM caches).
    Rejects symlinks, special files, and path traversal. Writes atomically via a
    temporary file in the destination directory and `os.replace`.
    """
    src_abs = _validate_target_dir(source_dir, "source cache directory")
    src_real = os.path.realpath(src_abs)
    if not os.path.isdir(src_real):
        raise CacheError(f"source cache directory does not exist: {source_dir}")
    out_abs = os.path.abspath(archive_path)
    out_dir = os.path.dirname(out_abs)
    os.makedirs(out_dir, exist_ok=True)

    file_entries: list[tuple[str, str, int, int, str]] = []  # (rel, sha256, size, mode, full_path)
    dir_entries: list[str] = []
    manifest_files: dict[str, dict[str, t.Any]] = {}
    total_bytes = 0

    for dirpath, dirnames, filenames in os.walk(src_real, followlinks=False):
        dirnames.sort()
        filenames.sort()
        for dname in dirnames:
            full_d = os.path.join(dirpath, dname)
            if os.path.islink(full_d):
                raise CacheError(f"symlink directory rejected in cache pack: {full_d}")
            rel_d = _validate_relpath(os.path.relpath(full_d, src_real).replace(os.sep, "/"))
            dir_entries.append(rel_d)
        for fname in filenames:
            full_f = os.path.join(dirpath, fname)
            st = os.lstat(full_f)
            if stat.S_ISLNK(st.st_mode):
                raise CacheError(f"symlink rejected in cache pack: {full_f}")
            if not stat.S_ISREG(st.st_mode):
                raise CacheError(f"non-regular file rejected in cache pack: {full_f}")
            rel = _validate_relpath(os.path.relpath(full_f, src_real).replace(os.sep, "/"))
            if rel == CACHE_MARKER_NAME:
                continue
            if rel == "inix-cache-manifest.json":
                raise CacheError("reserved filename inix-cache-manifest.json present in source_dir")
            if st.st_size > DEFAULT_MAX_FILE_BYTES:
                raise CacheError(f"file exceeds max size ({st.st_size} bytes): {rel}")
            total_bytes += st.st_size
            if total_bytes > DEFAULT_MAX_TOTAL_BYTES:
                raise CacheError(f"cache exceeds max total size ({DEFAULT_MAX_TOTAL_BYTES} bytes)")
            digest_h = hashlib.sha256()
            with open(full_f, "rb") as fh:
                for chunk in iter(lambda: fh.read(STREAM_CHUNK_BYTES), b""):
                    digest_h.update(chunk)
            mode = 0o755 if (st.st_mode & 0o111) else 0o644
            file_entries.append((rel, digest_h.hexdigest(), st.st_size, mode, full_f))
            manifest_files[rel] = {
                "sha256": digest_h.hexdigest(),
                "size": st.st_size,
                "mode": oct(mode),
            }
            if len(file_entries) + len(dir_entries) > DEFAULT_MAX_ENTRIES:
                raise CacheError(f"cache exceeds max entry count ({DEFAULT_MAX_ENTRIES})")

    dir_entries.sort()
    file_entries.sort(key=lambda item: item[0])
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "key": cache_key,
        "metadata": dict(sorted((metadata or {}).items())),
        "dirs": dir_entries,
        "files": dict(sorted(manifest_files.items())),
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8")
    if len(manifest_bytes) > 16 * 1024 * 1024:
        raise CacheError("manifest exceeds 16 MiB limit")
    if total_bytes + len(manifest_bytes) > DEFAULT_MAX_TOTAL_BYTES:
        raise CacheError(
            f"cache (including manifest) exceeds max total size ({DEFAULT_MAX_TOTAL_BYTES} bytes)"
        )

    fd, tmp_path = tempfile.mkstemp(prefix=".inix-cache-pack.", suffix=".tmp", dir=out_dir)
    os.close(fd)
    try:
        with open(tmp_path, "wb") as raw_fh:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, mtime=0) as gz_fh:
                with tarfile.open(fileobj=gz_fh, mode="w", format=tarfile.PAX_FORMAT) as tf:
                    mi = _new_pax_info("inix-cache-manifest.json", size=len(manifest_bytes), mode=0o644)
                    tf.addfile(mi, io.BytesIO(manifest_bytes))

                    for rel_d in dir_entries:
                        di = _new_pax_info(rel_d + "/", is_dir=True)
                        tf.addfile(di)

                    for rel, _digest, size, mode, full_f in file_entries:
                        ti = _new_pax_info(rel, size=size, mode=mode)
                        with open(full_f, "rb") as src_fh:
                            tf.addfile(ti, src_fh)
        os.replace(tmp_path, out_abs)
        tmp_path = ""
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)

    archive_h = hashlib.sha256()
    with open(out_abs, "rb") as fh:
        for chunk in iter(lambda: fh.read(STREAM_CHUNK_BYTES), b""):
            archive_h.update(chunk)
    return {
        "status": "packed",
        "archive": out_abs,
        "archive_sha256": archive_h.hexdigest(),
        "key": cache_key,
        "dir_count": len(dir_entries),
        "file_count": len(file_entries),
    }


def unpack_cache_archive(
    archive_path: str,
    dest_dir: str,
    *,
    expected_key: t.Optional[str] = None,
    allow_any_key: bool = False,
    strict: bool = False,
) -> dict[str, t.Any]:
    """Safely unpack and verify a cache PAX tar.gz archive into `dest_dir`.

    - Rejects empty/`.`/cwd/parent-of-cwd destination paths.
    - Refuses to replace a non-empty destination lacking `.inix-cache-meta.json`.
    - Streams members via `r|` over a bounded gzip stream with hard per-file and total byte caps.
    - Rejects symlinks, hardlinks, special files, and path traversal.
    - Preserves empty directories and sets restored directory mode to `0o755`.
    - On `strict=False`, catches corruption/truncation/deep-nesting errors cleanly.
    """
    warnings: list[str] = []
    dest_abs = _validate_target_dir(dest_dir, "dest_dir")
    dest_parent = os.path.dirname(dest_abs)

    if expected_key is None and not allow_any_key:
        msg = "remote-cache: warning: unpacking without --expected-key; pass --expected-key to prevent cross-key restores"
        print(msg, file=sys.stderr)
        warnings.append("missing expected_key")

    def _fail_or_heal(reason: str, status: str = "corrupt_fallback") -> dict[str, t.Any]:
        print(f"remote-cache: warning: {reason}; falling back to cold build", file=sys.stderr)
        warnings.append(reason)
        if strict:
            raise CacheError(reason)
        return {
            "status": status,
            "dest": dest_abs,
            "file_count": 0,
            "dir_count": 0,
            "warnings": warnings,
        }

    if not os.path.isfile(archive_path):
        return _fail_or_heal(f"cache archive not found: {archive_path}", status="miss")

    if os.path.lexists(dest_abs):
        if os.path.islink(dest_abs) or not os.path.isdir(dest_abs):
            return _fail_or_heal(f"destination exists and is not a directory: {dest_abs}")
        if os.listdir(dest_abs) and not os.path.isfile(os.path.join(dest_abs, CACHE_MARKER_NAME)):
            raise CacheError(
                f"refusing to replace non-empty directory without {CACHE_MARKER_NAME}: {dest_abs}"
            )

    staging = None
    backup = None
    try:
        os.makedirs(dest_parent, exist_ok=True)
        staging = tempfile.mkdtemp(prefix=".inix-cache-unpack.", dir=dest_parent)
        os.chmod(staging, 0o755)
        stage_real = os.path.realpath(staging)
        seen_names: set[str] = set()
        extracted_files: dict[str, tuple[str, int]] = {}
        extracted_dirs: set[str] = set()
        manifest: t.Optional[dict[str, t.Any]] = None
        total_bytes = 0
        member_count = 0

        stream_budget = DEFAULT_MAX_TOTAL_BYTES + STREAM_HEADER_SLACK_BYTES
        with open(archive_path, "rb") as raw_fh:
            with gzip.GzipFile(filename="", mode="rb", fileobj=raw_fh) as gz_fh:
                bounded = _BoundedReader(gz_fh, stream_budget)
                with tarfile.open(fileobj=bounded, mode="r|") as tf:
                    for member in tf:
                        member_count += 1
                        if member_count > DEFAULT_MAX_ENTRIES + 1:
                            raise CacheError(f"archive exceeds max member count ({member_count})")
                        if member.issym() or member.islnk():
                            raise CacheError(f"symlink/hardlink rejected in archive: {member.name!r}")
                        if member.isdir():
                            rel_d = _validate_relpath(member.name)
                            if rel_d in seen_names:
                                raise CacheError(f"duplicate archive member rejected: {rel_d!r}")
                            seen_names.add(rel_d)
                            target_d = os.path.join(stage_real, *rel_d.split("/"))
                            os.makedirs(target_d, mode=0o755, exist_ok=True)
                            if os.path.commonpath([stage_real, os.path.realpath(target_d)]) != stage_real:
                                raise CacheError(f"archive directory escapes staging dir: {rel_d!r}")
                            os.chmod(target_d, 0o755)
                            extracted_dirs.add(rel_d)
                            continue
                        if not member.isreg():
                            raise CacheError(f"non-regular member rejected in archive: {member.name!r}")

                        rel = _validate_relpath(member.name)
                        if rel in seen_names:
                            raise CacheError(f"duplicate archive member rejected: {rel!r}")
                        seen_names.add(rel)
                        if member.size < 0 or member.size > DEFAULT_MAX_FILE_BYTES:
                            raise CacheError(f"archive member exceeds size limit: {rel!r} ({member.size})")
                        total_bytes += member.size
                        if total_bytes > DEFAULT_MAX_TOTAL_BYTES:
                            raise CacheError(
                                f"archive exceeds total extracted byte budget ({DEFAULT_MAX_TOTAL_BYTES} bytes)"
                            )
                        fh = tf.extractfile(member)
                        if fh is None:
                            raise CacheError(f"unreadable archive member: {rel!r}")

                        if rel == "inix-cache-manifest.json":
                            if member.size > 16 * 1024 * 1024:
                                raise CacheError("manifest exceeds 16 MiB limit")
                            raw_manifest = fh.read(member.size + 1)
                            if len(raw_manifest) != member.size:
                                raise CacheError("truncated manifest member")
                            parsed = json.loads(raw_manifest.decode("utf-8"))
                            if not isinstance(parsed, dict):
                                raise CacheError("manifest must be a JSON object")
                            manifest = parsed
                            continue

                        target = os.path.join(stage_real, *rel.split("/"))
                        target_parent = os.path.dirname(target)
                        os.makedirs(target_parent, mode=0o755, exist_ok=True)
                        if os.path.commonpath([stage_real, os.path.realpath(target_parent)]) != stage_real:
                            raise CacheError(f"archive member escapes staging dir: {rel!r}")
                        file_h = hashlib.sha256()
                        written = 0
                        with open(target, "wb") as out_fh:
                            while True:
                                chunk = fh.read(STREAM_CHUNK_BYTES)
                                if not chunk:
                                    break
                                written += len(chunk)
                                if written > member.size or written > DEFAULT_MAX_FILE_BYTES:
                                    raise CacheError(f"archive member exceeded declared size: {rel!r}")
                                file_h.update(chunk)
                                out_fh.write(chunk)
                        if written != member.size:
                            raise CacheError(f"truncated archive member: {rel!r}")
                        os.chmod(target, 0o755 if (member.mode & 0o111) else 0o644)
                        extracted_files[rel] = (file_h.hexdigest(), written)

        if manifest is None:
            raise CacheError("missing inix-cache-manifest.json in archive")
        if manifest.get("schema_version") != SCHEMA_VERSION:
            raise CacheError(f"unsupported manifest schema_version: {manifest.get('schema_version')!r}")
        if expected_key is not None and manifest.get("key") != expected_key:
            raise CacheError(
                f"cache key mismatch (expected {expected_key!r}, got {manifest.get('key')!r})"
            )
        manifest_files = manifest.get("files")
        if not isinstance(manifest_files, dict):
            raise CacheError("manifest files field must be a JSON object")
        if set(manifest_files.keys()) != set(extracted_files.keys()):
            raise CacheError("archive contents do not match manifest file list")
        for rel, meta in manifest_files.items():
            if not isinstance(meta, dict):
                raise CacheError(f"invalid manifest entry for {rel!r}")
            actual_sha, actual_size = extracted_files[rel]
            if meta.get("sha256") != actual_sha or meta.get("size") != actual_size:
                raise CacheError(f"SHA-256 or size mismatch for {rel!r}")

        manifest_dirs = manifest.get("dirs")
        if manifest_dirs is not None:
            if not isinstance(manifest_dirs, list) or not all(isinstance(d, str) for d in manifest_dirs):
                raise CacheError("manifest dirs field must be a JSON array of strings")
            if set(manifest_dirs) != extracted_dirs:
                raise CacheError("archive directories do not match manifest dir list")

        marker_path = os.path.join(stage_real, CACHE_MARKER_NAME)
        with open(marker_path, "w", encoding="utf-8") as mf:
            json.dump(
                {"schema_version": SCHEMA_VERSION, "key": manifest.get("key")},
                mf,
                sort_keys=True,
            )
        os.chmod(marker_path, 0o644)
        os.chmod(stage_real, 0o755)

        if os.path.lexists(dest_abs):
            backup = tempfile.mktemp(prefix=".inix-cache-old.", dir=dest_parent)
            os.replace(dest_abs, backup)
        os.replace(staging, dest_abs)
        staging = None
        if backup is not None and os.path.lexists(backup):
            shutil.rmtree(backup, ignore_errors=True)
            backup = None

        return {
            "status": "restored",
            "dest": dest_abs,
            "key": manifest.get("key"),
            "dir_count": len(extracted_dirs),
            "file_count": len(extracted_files),
            "warnings": warnings,
        }
    except (
        CacheError,
        tarfile.TarError,
        gzip.BadGzipFile,
        EOFError,
        zlib.error,
        OSError,
        UnicodeDecodeError,
        ValueError,
        TypeError,
        RecursionError,
    ) as exc:
        if staging is not None and os.path.exists(staging):
            shutil.rmtree(staging, ignore_errors=True)
            staging = None
        if backup is not None and os.path.lexists(backup) and not os.path.lexists(dest_abs):
            os.replace(backup, dest_abs)
        if isinstance(exc, CacheError) and "refusing to replace non-empty directory" in str(exc):
            raise
        return _fail_or_heal(str(exc))
    finally:
        if staging is not None and os.path.exists(staging):
            shutil.rmtree(staging, ignore_errors=True)


def _cmd_key(args: argparse.Namespace) -> int:
    mf_hash = args.manifest_hash
    if args.input:
        mf_hash = hash_inputs(args.input)
    result = compute_cache_key(
        toolchain_digest=args.toolchain_digest,
        target_triple=args.target_triple,
        sdk_version=args.sdk_version,
        manifest_hash=mf_hash,
        kind=args.kind,
        prefix=args.prefix,
        host_arch=args.host_arch,
    )
    print(json.dumps(result, sort_keys=True))
    return 0


def _cmd_actions_cache(args: argparse.Namespace) -> int:
    mf_hash = args.manifest_hash
    if args.input:
        mf_hash = hash_inputs(args.input)
    result = actions_cache_config(
        cache_root=args.cache_root,
        toolchain_digest=args.toolchain_digest,
        target_triple=args.target_triple,
        sdk_version=args.sdk_version,
        manifest_hash=mf_hash,
        kind=args.kind,
        host_arch=args.host_arch,
    )
    print(json.dumps(result, sort_keys=True))
    return 0


def _cmd_buildkit_flags(args: argparse.Namespace) -> int:
    result = buildkit_cache_flags(
        registry_ref=args.registry_ref,
        target_triple=args.target_triple,
        sdk_version=args.sdk_version,
        toolchain_digest=args.toolchain_digest,
        mode=args.mode,
        read_only=args.read_only,
        ignore_error=not args.no_ignore_error,
        host_arch=args.host_arch,
        scope=args.scope,
    )
    if args.format == "shell":
        print(" ".join(shlex.quote(f) for f in result["flags"]))
    else:
        print(json.dumps(result, sort_keys=True))
    return 0


def _cmd_dirs(args: argparse.Namespace) -> int:
    dirs = cache_directories(args.cache_root, create=args.create)
    if args.format == "env":
        print(f"export SCCACHE_DIR={shlex.quote(dirs['sccache'])}")
        print(f"export INIX_METAL_SHADER_CACHE={shlex.quote(dirs['metal_shaders'])}")
    else:
        print(json.dumps(dirs, sort_keys=True))
    return 0


def _cmd_pack(args: argparse.Namespace) -> int:
    result = pack_cache_dir(args.source_dir, args.archive_path, cache_key=args.key)
    print(json.dumps(result, sort_keys=True))
    return 0


def _cmd_unpack(args: argparse.Namespace) -> int:
    if args.expected_key is None and not args.allow_any_key:
        raise CacheError("unpack requires --expected-key KEY (or explicit --allow-any-key)")
    result = unpack_cache_archive(
        args.archive_path,
        args.dest_dir,
        expected_key=args.expected_key,
        allow_any_key=args.allow_any_key,
        strict=args.strict,
    )
    print(json.dumps(result, sort_keys=True))
    return 0


def main(argv: t.Optional[t.Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Standardised CI remote/BuildKit cache helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_key = sub.add_parser("key", help="Compute a deterministic cache key JSON descriptor")
    p_key.add_argument("--toolchain-digest", required=True)
    p_key.add_argument("--target-triple", required=True)
    p_key.add_argument("--sdk-version", required=True)
    p_key.add_argument("--manifest-hash", default="")
    p_key.add_argument("--input", action="append", default=[])
    p_key.add_argument("--kind", default="build")
    p_key.add_argument("--prefix", default=DEFAULT_KEY_PREFIX)
    p_key.add_argument("--host-arch", default="x86_64")
    p_key.set_defaults(func=_cmd_key)

    p_ac = sub.add_parser("actions-cache", help="Emit GitHub actions/cache config JSON")
    p_ac.add_argument("--cache-root", required=True)
    p_ac.add_argument("--toolchain-digest", required=True)
    p_ac.add_argument("--target-triple", required=True)
    p_ac.add_argument("--sdk-version", required=True)
    p_ac.add_argument("--manifest-hash", default="")
    p_ac.add_argument("--input", action="append", default=[])
    p_ac.add_argument("--kind", default="build")
    p_ac.add_argument("--host-arch", default="x86_64")
    p_ac.set_defaults(func=_cmd_actions_cache)

    p_bk = sub.add_parser("buildkit-flags", help="Emit BuildKit registry cache flags")
    p_bk.add_argument("--registry-ref", required=True)
    p_bk.add_argument("--target-triple", required=True)
    p_bk.add_argument("--sdk-version", required=True)
    p_bk.add_argument("--toolchain-digest", required=True)
    p_bk.add_argument("--mode", default="max", choices=("min", "max"))
    p_bk.add_argument("--read-only", action="store_true")
    p_bk.add_argument("--no-ignore-error", action="store_true")
    p_bk.add_argument("--host-arch", default="x86_64")
    p_bk.add_argument("--scope", default=None)
    p_bk.add_argument("--format", default="json", choices=("json", "shell"))
    p_bk.set_defaults(func=_cmd_buildkit_flags)

    p_dirs = sub.add_parser("dirs", help="Resolve standardised sccache/SwiftPM/Metal cache dirs")
    p_dirs.add_argument("--cache-root", required=True)
    p_dirs.add_argument("--create", action="store_true")
    p_dirs.add_argument("--format", default="json", choices=("json", "env"))
    p_dirs.set_defaults(func=_cmd_dirs)

    p_pack = sub.add_parser("pack", help="Deterministically pack a cache directory into PAX tar.gz")
    p_pack.add_argument("--source-dir", required=True)
    p_pack.add_argument("--archive", dest="archive_path", required=True)
    p_pack.add_argument("--key", required=True)
    p_pack.set_defaults(func=_cmd_pack)

    p_unpack = sub.add_parser("unpack", help="Safely unpack and verify a cache PAX tar.gz archive")
    p_unpack.add_argument("--archive", dest="archive_path", required=True)
    p_unpack.add_argument("--dest-dir", required=True)
    p_unpack.add_argument("--expected-key", default=None)
    p_unpack.add_argument("--allow-any-key", action="store_true")
    p_unpack.add_argument("--strict", action="store_true")
    p_unpack.set_defaults(func=_cmd_unpack)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except CacheError as exc:
        print(f"remote-cache: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
