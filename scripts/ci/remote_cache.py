#!/usr/bin/env python3 -I
"""Standardised, deterministic CI remote/BuildKit cache helper for iNIX.

Provides:
  - Deterministic cache key computation combining toolchain/compiler digest,
    target triple, SDK version, and source/manifest hash (prevents unversioned
    or cross-target cache poisoning).
  - GitHub-hosted `actions/cache` key/restore-key/path descriptor generation.
  - BuildKit registry cache flag generation (`--cache-from` / `--cache-to type=registry`).
  - `sccache`, SwiftPM module, and Metal shader cache directory layout helpers.
  - Safe, atomic tar.gz archive export/import with symlink and path-traversal
    rejection, SHA-256 manifest verification, and corruption self-healing.

This module uses only the Python standard library and works offline under `python3 -I`.
"""

import argparse
import gzip
import hashlib
import json
import os
import posixpath
import re
import shutil
import stat
import sys
import tarfile
import tempfile
import typing as t

SCHEMA_VERSION = 1
DEFAULT_KEY_PREFIX = "inix-cache-v1"
DEFAULT_MAX_FILE_BYTES = 512 * 1024 * 1024  # 512 MiB safety cap per archive entry
DEFAULT_MAX_ENTRIES = 20000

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
    if not val or not _SAFE_TOKEN_RE.match(val) or ".." in val:
        raise CacheError(f"invalid {name}: {value!r}")
    return val


def _validate_relpath(rel: str) -> str:
    if not isinstance(rel, str) or not rel or "\x00" in rel or "\\" in rel:
        raise CacheError(f"unsafe archive path: {rel!r}")
    if rel.startswith("/") or rel.endswith("/"):
        raise CacheError(f"absolute or directory archive path rejected: {rel!r}")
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
    if not _OCI_REF_RE.match(val):
        raise CacheError(f"invalid OCI registry ref format: {ref!r}")
    return val


def hash_inputs(paths: t.Sequence[str]) -> str:
    """Compute a deterministic SHA-256 digest over the given input files or directories."""
    h = hashlib.sha256()
    seen: list[tuple[str, str]] = []
    for raw_path in sorted(paths):
        p = os.path.abspath(raw_path)
        if not os.path.lexists(p):
            raise CacheError(f"missing input path for manifest hash: {raw_path}")
        st = os.lstat(p)
        if stat.S_ISLNK(st.st_mode):
            raise CacheError(f"symlink rejected in manifest hash inputs: {raw_path}")
        if stat.S_ISREG(st.st_mode):
            with open(p, "rb") as fh:
                seen.append((os.path.basename(p), _sha256_bytes(fh.read())))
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
                        seen.append((rel, _sha256_bytes(fh.read())))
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

    Every key binds together:
      - schema version & prefix
      - cache kind (e.g. `build`, `swiftpm`, `sccache`, `metal`, `buildkit`)
      - host architecture
      - toolchain / compiler digest
      - target triple (prevents cross-target poisoning)
      - SDK version (prevents cross-SDK poisoning)
      - source / manifest hash

    `restore_keys` deliberately keep the full toolchain + target + SDK + host
    isolation prefix so a fallback restore can never poison across targets,
    SDK versions, or compiler versions.
    """
    norm_prefix = _require_token("prefix", prefix)
    norm_kind = _require_token("kind", kind)
    norm_arch = _require_token("host_arch", host_arch)
    norm_target = _require_token("target_triple", target_triple)
    norm_sdk = _require_token("sdk_version", sdk_version)
    tc_raw = (toolchain_digest or "").strip()
    if not tc_raw:
        raise CacheError("toolchain_digest must not be empty")
    tc_hash = tc_raw if _SHA256_HEX_RE.match(tc_raw) else _sha256_text(tc_raw)
    mf_raw = (manifest_hash or "").strip()
    if not mf_raw:
        raise CacheError("manifest_hash must not be empty")
    mf_hash = mf_raw if _SHA256_HEX_RE.match(mf_raw) else _sha256_text(mf_raw)

    extra_norm = {str(k): str(v) for k, v in sorted((extra or {}).items())}
    payload = json.dumps(
        {
            "schema_version": SCHEMA_VERSION,
            "prefix": norm_prefix,
            "kind": norm_kind,
            "host_arch": norm_arch,
            "toolchain_digest": tc_hash,
            "target_triple": norm_target,
            "sdk_version": norm_sdk,
            "manifest_hash": mf_hash,
            "extra": extra_norm,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = _sha256_text(payload)
    scope = (
        f"{norm_prefix}-{norm_kind}-{norm_arch}-{norm_target}"
        f"-sdk-{norm_sdk}-tc-{tc_hash[:12]}"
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
    """Return standardised cache directories for sccache, SwiftPM, and Metal shaders."""
    base = os.path.abspath(root)
    dirs = {
        "root": base,
        "sccache": os.path.join(base, "sccache"),
        "swiftpm_cache": os.path.join(base, "swiftpm", "cache"),
        "swiftpm_modules": os.path.join(base, "swiftpm", "modules"),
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
    include: t.Sequence[str] = ("sccache", "swiftpm_cache", "swiftpm_modules", "metal_shaders"),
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
            "INIX_SWIFTPM_CACHE": dirs["swiftpm_cache"],
            "INIX_SWIFTPM_MODULE_CACHE": dirs["swiftpm_modules"],
            "INIX_METAL_SHADER_CACHE": dirs["metal_shaders"],
        },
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
    """Generate deterministic BuildKit `--cache-from` / `--cache-to` registry flags."""
    ref = _validate_oci_ref(registry_ref)
    if mode not in ("min", "max"):
        raise CacheError(f"invalid BuildKit cache mode: {mode!r} (expected 'min' or 'max')")
    norm_target = _require_token("target_triple", target_triple)
    norm_sdk = _require_token("sdk_version", sdk_version)
    norm_arch = _require_token("host_arch", host_arch)
    tc_hash = toolchain_digest if _SHA256_HEX_RE.match(toolchain_digest) else _sha256_text(toolchain_digest)
    if not toolchain_digest.strip():
        raise CacheError("toolchain_digest must not be empty")

    if scope:
        norm_scope = scope.strip().strip("/")
        if not norm_scope or not _SAFE_SCOPE_RE.match(norm_scope) or ".." in norm_scope:
            raise CacheError(f"invalid BuildKit cache scope: {scope!r}")
    else:
        norm_scope = f"{norm_arch}-{norm_target}-sdk-{norm_sdk}-tc-{tc_hash[:12]}"

    # Split optional existing tag from repo ref.
    last_slash = ref.rfind("/")
    last_colon = ref.rfind(":")
    base_repo = ref[:last_colon] if last_colon > last_slash else ref
    tag = ref[last_colon + 1 :] if last_colon > last_slash else f"buildcache-{norm_scope}"
    full_ref = f"{base_repo}:{tag}".replace("/", "/", 1)
    if len(tag) > 128:
        digest_suffix = _sha256_text(tag)[:12]
        tag = f"{tag[:115]}-{digest_suffix}"
        full_ref = f"{base_repo}:{tag}"
    _validate_oci_ref(full_ref)

    cache_from = f"type=registry,ref={full_ref}"
    flags = ["--cache-from", cache_from]
    cache_to = None
    if not read_only:
        parts = [f"type=registry", f"ref={full_ref}", f"mode={mode}", "oci-mediatypes=true"]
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


def pack_cache_dir(
    source_dir: str,
    archive_path: str,
    *,
    cache_key: str,
    metadata: t.Optional[t.Mapping[str, t.Any]] = None,
) -> dict[str, t.Any]:
    """Deterministically pack `source_dir` into `archive_path` with a SHA-256 manifest.

    Rejects symlinks, special files, and path traversal. Writes atomically via
    a temporary file in the destination directory and `os.replace`.
    """
    src_real = os.path.realpath(source_dir)
    if not os.path.isdir(src_real):
        raise CacheError(f"source cache directory does not exist: {source_dir}")
    out_abs = os.path.abspath(archive_path)
    out_dir = os.path.dirname(out_abs)
    os.makedirs(out_dir, exist_ok=True)

    entries: list[tuple[str, str, bytes, int]] = []
    manifest_files: dict[str, dict[str, t.Any]] = {}
    for dirpath, dirnames, filenames in os.walk(src_real, followlinks=False):
        dirnames.sort()
        filenames.sort()
        for dname in dirnames:
            full_d = os.path.join(dirpath, dname)
            if os.path.islink(full_d):
                raise CacheError(f"symlink directory rejected in cache pack: {full_d}")
        for fname in filenames:
            full_f = os.path.join(dirpath, fname)
            st = os.lstat(full_f)
            if stat.S_ISLNK(st.st_mode):
                raise CacheError(f"symlink rejected in cache pack: {full_f}")
            if not stat.S_ISREG(st.st_mode):
                raise CacheError(f"non-regular file rejected in cache pack: {full_f}")
            rel = _validate_relpath(os.path.relpath(full_f, src_real).replace(os.sep, "/"))
            if rel == "inix-cache-manifest.json":
                raise CacheError("reserved filename inix-cache-manifest.json present in source_dir")
            if st.st_size > DEFAULT_MAX_FILE_BYTES:
                raise CacheError(f"file exceeds max size ({st.st_size} bytes): {rel}")
            with open(full_f, "rb") as fh:
                data = fh.read()
            mode = 0o755 if (st.st_mode & 0o111) else 0o644
            entries.append((rel, _sha256_bytes(data), data, mode))
            manifest_files[rel] = {
                "sha256": entries[-1][1],
                "size": len(data),
                "mode": oct(mode),
            }
            if len(entries) > DEFAULT_MAX_ENTRIES:
                raise CacheError(f"cache exceeds max entry count ({DEFAULT_MAX_ENTRIES})")

    entries.sort(key=lambda item: item[0])
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "key": cache_key,
        "metadata": dict(sorted((metadata or {}).items())),
        "files": dict(sorted(manifest_files.items())),
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8")

    fd, tmp_path = tempfile.mkstemp(prefix=".inix-cache-pack.", suffix=".tmp", dir=out_dir)
    os.close(fd)
    try:
        with open(tmp_path, "wb") as raw_fh:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, mtime=0) as gz_fh:
                with tarfile.open(fileobj=gz_fh, mode="w", format=tarfile.USTAR_FORMAT) as tf:
                    mi = tarfile.TarInfo(name="inix-cache-manifest.json")
                    mi.size = len(manifest_bytes)
                    mi.mtime = 0
                    mi.uid = 0
                    mi.gid = 0
                    mi.uname = ""
                    mi.gname = ""
                    mi.mode = 0o644
                    tf.addfile(mi, _BytesReader(manifest_bytes))

                    for rel, _digest, data, mode in entries:
                        ti = tarfile.TarInfo(name=rel)
                        ti.size = len(data)
                        ti.mtime = 0
                        ti.uid = 0
                        ti.gid = 0
                        ti.uname = ""
                        ti.gname = ""
                        ti.mode = mode
                        tf.addfile(ti, _BytesReader(data))
        os.replace(tmp_path, out_abs)
        tmp_path = ""
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)

    with open(out_abs, "rb") as fh:
        archive_sha = _sha256_bytes(fh.read())
    return {
        "status": "packed",
        "archive": out_abs,
        "archive_sha256": archive_sha,
        "key": cache_key,
        "file_count": len(entries),
    }


def _BytesReader(data: bytes):
    import io

    return io.BytesIO(data)


def unpack_cache_archive(
    archive_path: str,
    dest_dir: str,
    *,
    expected_key: t.Optional[str] = None,
    strict: bool = False,
) -> dict[str, t.Any]:
    """Safely unpack and verify a cache archive into `dest_dir`.

    Validates every archive member (rejects symlinks, hardlinks, devices,
    absolute paths, `..` traversal) and checks every file's SHA-256 against
    `inix-cache-manifest.json`. Extracts atomically via a staging directory.

    When `strict=False` (default for resilient CI builds), corrupt archives or
    mismatched keys log a warning to stderr, leave `dest_dir` clean, and return
    `{"status": "corrupt_fallback", ...}` so the build never fails due to a bad cache.
    """
    warnings: list[str] = []
    dest_abs = os.path.abspath(dest_dir)
    dest_parent = os.path.dirname(dest_abs)

    def _fail_or_heal(reason: str, status: str = "corrupt_fallback") -> dict[str, t.Any]:
        msg = f"remote-cache: warning: {reason}; falling back to cold build"
        print(msg, file=sys.stderr)
        warnings.append(reason)
        if strict:
            raise CacheError(reason)
        return {
            "status": status,
            "dest": dest_abs,
            "file_count": 0,
            "warnings": warnings,
        }

    if not os.path.isfile(archive_path):
        return _fail_or_heal(f"cache archive not found: {archive_path}", status="miss")

    staging = None
    backup = None
    try:
        os.makedirs(dest_parent, exist_ok=True)
        staging = tempfile.mkdtemp(prefix=".inix-cache-unpack.", dir=dest_parent)
        stage_real = os.path.realpath(staging)
        seen_names: set[str] = set()
        extracted_files: dict[str, tuple[str, int]] = {}
        manifest: t.Optional[dict[str, t.Any]] = None

        with tarfile.open(archive_path, mode="r:*") as tf:
            members = tf.getmembers()
            if len(members) > DEFAULT_MAX_ENTRIES + 1:
                raise CacheError(f"archive exceeds max member count ({len(members)})")
            for member in members:
                if member.issym() or member.islnk():
                    raise CacheError(f"symlink/hardlink rejected in archive: {member.name!r}")
                if not member.isreg():
                    raise CacheError(f"non-regular member rejected in archive: {member.name!r}")
                rel = _validate_relpath(member.name)
                if rel in seen_names:
                    raise CacheError(f"duplicate archive member rejected: {rel!r}")
                seen_names.add(rel)
                if member.size < 0 or member.size > DEFAULT_MAX_FILE_BYTES:
                    raise CacheError(f"archive member exceeds size limit: {rel!r} ({member.size})")
                fh = tf.extractfile(member)
                if fh is None:
                    raise CacheError(f"unreadable archive member: {rel!r}")
                data = fh.read()
                if len(data) != member.size:
                    raise CacheError(f"truncated archive member: {rel!r}")

                if rel == "inix-cache-manifest.json":
                    parsed = json.loads(data.decode("utf-8"))
                    if not isinstance(parsed, dict):
                        raise CacheError("manifest must be a JSON object")
                    manifest = parsed
                    continue

                target = os.path.join(stage_real, *rel.split("/"))
                target_parent = os.path.dirname(target)
                if os.path.commonpath([stage_real, os.path.realpath(target_parent)]) != stage_real:
                    raise CacheError(f"archive member escapes staging dir: {rel!r}")
                os.makedirs(target_parent, exist_ok=True)
                mode = 0o755 if (member.mode & 0o111) else 0o644
                with open(target, "wb") as out_fh:
                    out_fh.write(data)
                os.chmod(target, mode)
                extracted_files[rel] = (_sha256_bytes(data), len(data))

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

        if os.path.lexists(dest_abs):
            backup = tempfile.mktemp(prefix=".inix-cache-old.", dir=dest_parent)
            os.replace(dest_abs, backup)
        os.replace(staging, dest_abs)
        staging = None
        if backup is not None and os.path.lexists(backup):
            if os.path.isdir(backup) and not os.path.islink(backup):
                shutil.rmtree(backup, ignore_errors=True)
            else:
                os.unlink(backup)
            backup = None

        return {
            "status": "restored",
            "dest": dest_abs,
            "key": manifest.get("key"),
            "file_count": len(extracted_files),
            "warnings": warnings,
        }
    except (CacheError, tarfile.TarError, gzip.BadGzipFile, OSError, UnicodeDecodeError, ValueError) as exc:
        if staging is not None and os.path.exists(staging):
            shutil.rmtree(staging, ignore_errors=True)
            staging = None
        if backup is not None and os.path.lexists(backup) and not os.path.lexists(dest_abs):
            os.replace(backup, dest_abs)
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
        print(" ".join(result["flags"]))
    else:
        print(json.dumps(result, sort_keys=True))
    return 0


def _cmd_dirs(args: argparse.Namespace) -> int:
    dirs = cache_directories(args.cache_root, create=args.create)
    if args.format == "env":
        print(f"export SCCACHE_DIR='{dirs['sccache']}'")
        print(f"export INIX_SWIFTPM_CACHE='{dirs['swiftpm_cache']}'")
        print(f"export INIX_SWIFTPM_MODULE_CACHE='{dirs['swiftpm_modules']}'")
        print(f"export INIX_METAL_SHADER_CACHE='{dirs['metal_shaders']}'")
    else:
        print(json.dumps(dirs, sort_keys=True))
    return 0


def _cmd_pack(args: argparse.Namespace) -> int:
    result = pack_cache_dir(args.source_dir, args.archive_path, cache_key=args.key)
    print(json.dumps(result, sort_keys=True))
    return 0


def _cmd_unpack(args: argparse.Namespace) -> int:
    result = unpack_cache_archive(
        args.archive_path,
        args.dest_dir,
        expected_key=args.expected_key,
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

    p_pack = sub.add_parser("pack", help="Deterministically pack a cache directory into tar.gz")
    p_pack.add_argument("--source-dir", required=True)
    p_pack.add_argument("--archive", dest="archive_path", required=True)
    p_pack.add_argument("--key", required=True)
    p_pack.set_defaults(func=_cmd_pack)

    p_unpack = sub.add_parser("unpack", help="Safely unpack and verify a cache tar.gz archive")
    p_unpack.add_argument("--archive", dest="archive_path", required=True)
    p_unpack.add_argument("--dest-dir", required=True)
    p_unpack.add_argument("--expected-key", default=None)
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
