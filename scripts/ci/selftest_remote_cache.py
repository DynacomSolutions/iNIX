#!/usr/bin/env python3 -I
"""Offline self-test for the standardised CI remote/BuildKit & Metal shader cache layer.

Covers:
  1. Deterministic cache key computation, unambiguous kind/arch/extra isolation,
     and manifest input hashing (including swapped basename collision check).
  2. GitHub-hosted `actions/cache` descriptor generation and wired env vars.
  3. BuildKit registry cache flag generation preserving target/SDK/toolchain
     isolation across explicit tags and custom scopes.
  4. Shell-safe `dirs --format env` quoting with single quotes in paths.
  5. Safe PAX tar.gz pack/unpack:
     - Empty-directory preservation (bare Git repo `refs/`, `objects/`).
     - Long (>120 char) paths.
     - Symlink, hardlink, and path-traversal rejection.
     - Unsafe destination rejection (empty, `.`, `/`, cwd, parent of cwd,
       non-empty directory without `.inix-cache-meta.json`).
     - Streaming extraction via `r|` over a bounded gzip stream, truncated gzip,
       and deeply nested JSON self-healing.
     - CLI `--expected-key` / `--allow-any-key` enforcement.
     - Restored directory mode `0o755`.
  6. Distributed Metal shader cache sync across two simulated CI runners:
     - Runner 1 compiles real MSL shader(s) via `compile_source_cached`.
     - Byte-identical deterministic PAX pack.
     - Runner 2 unpacks/merges and gets a 100% cache hit with compiler mocked to fail.
     - Compiler-version digest mismatch isolation.
     - Corrupt-entry eviction limited strictly to 64-hex dirs; non-hex untouched.
     - Unsafe `--cache-dir` / `--dest-dir` rejection.
     - Truncated gzip / deeply nested JSON self-healing.
     - Non-`EEXIST` `OSError` propagation in atomic install.
     - `re.fullmatch` rejecting trailing newline on 64-hex key.
  7. `.github/actions/setup/remote-cache.sh` shell syntax and CLI smoke check.
"""

import errno
import gzip
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "../.."))
SETUP_WRAPPER = os.path.join(REPO, ".github", "actions", "setup", "remote-cache.sh")


def _load_module(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load module {name} from {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


remote_cache = _load_module("inix_remote_cache_test", os.path.join(HERE, "remote_cache.py"))
metal_sync = _load_module("inix_metal_cache_sync_test", os.path.join(HERE, "metal_cache_sync.py"))
metal_standin = _load_module(
    "inix_metal_standin_test",
    os.path.join(REPO, "scripts", "swiftbuild", "standins", "metal.py"),
)


def _write_tar_gz(path: str, members: list[tuple[str, str, bytes]]) -> None:
    with open(path, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
                for kind, name, payload in members:
                    ti = tarfile.TarInfo(name=name)
                    if kind == "sym":
                        ti.type = tarfile.SYMTYPE
                        ti.linkname = payload.decode("utf-8")
                        tf.addfile(ti)
                    elif kind == "lnk":
                        ti.type = tarfile.LNKTYPE
                        ti.linkname = payload.decode("utf-8")
                        tf.addfile(ti)
                    elif kind == "dir":
                        ti.type = tarfile.DIRTYPE
                        tf.addfile(ti)
                    else:
                        ti.type = tarfile.REGTYPE
                        ti.size = len(payload)
                        tf.addfile(ti, io.BytesIO(payload))


class RemoteCacheTest(unittest.TestCase):
    def test_deterministic_key_and_unambiguous_isolation(self) -> None:
        base = remote_cache.compute_cache_key(
            toolchain_digest="tc-v1",
            target_triple="arm64-apple-ios-simulator",
            sdk_version="27.1",
            manifest_hash="manifest-abc",
            kind="swiftpm",
            host_arch="x86_64",
        )
        same = remote_cache.compute_cache_key(
            toolchain_digest="tc-v1",
            target_triple="arm64-apple-ios-simulator",
            sdk_version="27.1",
            manifest_hash="manifest-abc",
            kind="swiftpm",
            host_arch="x86_64",
        )
        self.assertEqual(base, same)

        # Key isolation by target triple, SDK version, and toolchain digest.
        diff_target = remote_cache.compute_cache_key(
            toolchain_digest="tc-v1",
            target_triple="arm64-apple-macosx",
            sdk_version="27.1",
            manifest_hash="manifest-abc",
            kind="swiftpm",
            host_arch="x86_64",
        )
        self.assertNotEqual(base["key"], diff_target["key"])
        self.assertNotEqual(base["restore_keys"], diff_target["restore_keys"])

        diff_sdk = remote_cache.compute_cache_key(
            toolchain_digest="tc-v1",
            target_triple="arm64-apple-ios-simulator",
            sdk_version="26.5",
            manifest_hash="manifest-abc",
            kind="swiftpm",
            host_arch="x86_64",
        )
        self.assertNotEqual(base["key"], diff_sdk["key"])
        self.assertNotEqual(base["restore_keys"], diff_sdk["restore_keys"])

        diff_tc = remote_cache.compute_cache_key(
            toolchain_digest="tc-v2",
            target_triple="arm64-apple-ios-simulator",
            sdk_version="27.1",
            manifest_hash="manifest-abc",
            kind="swiftpm",
            host_arch="x86_64",
        )
        self.assertNotEqual(base["key"], diff_tc["key"])
        self.assertNotEqual(base["restore_keys"], diff_tc["restore_keys"])

        # Unambiguous kind/arch boundary.
        k1 = remote_cache.compute_cache_key(
            toolchain_digest="tc", target_triple="arm64-apple-ios", sdk_version="27.1",
            manifest_hash="m", kind="a-b", host_arch="c",
        )
        k2 = remote_cache.compute_cache_key(
            toolchain_digest="tc", target_triple="arm64-apple-ios", sdk_version="27.1",
            manifest_hash="m", kind="a", host_arch="b-c",
        )
        self.assertNotEqual(k1["key"], k2["key"])
        self.assertNotEqual(k1["restore_keys"], k2["restore_keys"])

        # extra participates in restore_keys.
        e1 = remote_cache.compute_cache_key(
            toolchain_digest="tc", target_triple="arm64-apple-ios", sdk_version="27.1",
            manifest_hash="m", extra={"config": "debug"},
        )
        e2 = remote_cache.compute_cache_key(
            toolchain_digest="tc", target_triple="arm64-apple-ios", sdk_version="27.1",
            manifest_hash="m", extra={"config": "release"},
        )
        self.assertNotEqual(e1["restore_keys"], e2["restore_keys"])

        # Same scope with new manifest keeps restore_keys prefix.
        m2 = remote_cache.compute_cache_key(
            toolchain_digest="tc-v1",
            target_triple="arm64-apple-ios-simulator",
            sdk_version="27.1",
            manifest_hash="manifest-def",
            kind="swiftpm",
            host_arch="x86_64",
        )
        self.assertNotEqual(base["key"], m2["key"])
        self.assertEqual(base["restore_keys"], m2["restore_keys"])

    def test_actions_cache_dirs_and_shell_quoting(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            quoted_root = os.path.join(td, "it's a cache")
            cfg = remote_cache.actions_cache_config(
                cache_root=quoted_root,
                toolchain_digest="a" * 64,
                target_triple="arm64-apple-ios",
                sdk_version="27.1",
                manifest_hash="b" * 64,
            )
            self.assertEqual(set(cfg["env"].keys()), {"SCCACHE_DIR", "INIX_METAL_SHADER_CACHE"})
            self.assertEqual(cfg["swiftpm_scratch_path"], os.path.join(quoted_root, "swiftpm", "scratch"))
            self.assertEqual(len(cfg["paths"]), 3)

            res = subprocess.run(
                [sys.executable, "-I", os.path.join(HERE, "remote_cache.py"), "dirs", "--cache-root", quoted_root, "--format", "env"],
                capture_output=True, text=True, check=True,
            )
            # Single quote must be safely escaped so sh parses it back to the exact path.
            check = subprocess.run(
                ["sh", "-c", f'{res.stdout}\nprintf "%s" "$SCCACHE_DIR"'],
                capture_output=True, text=True, check=True,
            )
            self.assertEqual(check.stdout, os.path.join(quoted_root, "sccache"))

    def test_buildkit_isolation_always_preserved(self) -> None:
        ios_explicit = remote_cache.buildkit_cache_flags(
            registry_ref="ghcr.io/example/inix-cache:shared",
            target_triple="arm64-apple-ios-simulator",
            sdk_version="27.1",
            toolchain_digest="tc-1",
        )
        mac_explicit = remote_cache.buildkit_cache_flags(
            registry_ref="ghcr.io/example/inix-cache:shared",
            target_triple="arm64-apple-macosx",
            sdk_version="27.1",
            toolchain_digest="tc-1",
        )
        self.assertNotEqual(ios_explicit["ref"], mac_explicit["ref"])

        ios_scope = remote_cache.buildkit_cache_flags(
            registry_ref="ghcr.io/example/inix-cache",
            target_triple="arm64-apple-ios-simulator",
            sdk_version="27.1",
            toolchain_digest="tc-1",
            scope="ci/main",
        )
        mac_scope = remote_cache.buildkit_cache_flags(
            registry_ref="ghcr.io/example/inix-cache",
            target_triple="arm64-apple-macosx",
            sdk_version="27.1",
            toolchain_digest="tc-1",
            scope="ci/main",
        )
        self.assertNotEqual(ios_scope["ref"], mac_scope["ref"])

        # --read-only omits --cache-to while keeping --cache-from.
        ro = remote_cache.buildkit_cache_flags(
            registry_ref="ghcr.io/example/inix-cache",
            target_triple="arm64-apple-ios-simulator",
            sdk_version="27.1",
            toolchain_digest="tc-1",
            read_only=True,
        )
        self.assertIsNone(ro["cache_to"])
        self.assertIn("--cache-from", ro["flags"])
        self.assertNotIn("--cache-to", ro["flags"])

        # Conflicting explicit tag + scope rejected.
        with self.assertRaises(remote_cache.CacheError):
            remote_cache.buildkit_cache_flags(
                registry_ref="ghcr.io/example/inix-cache:tag",
                target_triple="arm64-apple-macosx",
                sdk_version="27.1",
                toolchain_digest="tc-1",
                scope="ci/main",
            )

        for bad_ref in ("", "https://ghcr.io/example/a", "ghcr.io/a..b/c", "ghcr.io/a,b/c", "ghcr.io/a b/c"):
            with self.assertRaises(remote_cache.CacheError):
                remote_cache.buildkit_cache_flags(
                    registry_ref=bad_ref,
                    target_triple="arm64-apple-macosx",
                    sdk_version="27.0",
                    toolchain_digest="tc-123",
                )

    def test_hash_inputs_swapped_basenames_and_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dir_a = os.path.join(td, "A")
            dir_b = os.path.join(td, "B")
            os.makedirs(dir_a)
            os.makedirs(dir_b)
            fa = os.path.join(dir_a, "Package.swift")
            fb = os.path.join(dir_b, "Package.swift")
            with open(fa, "w", encoding="utf-8") as fh:
                fh.write("// A\n")
            with open(fb, "w", encoding="utf-8") as fh:
                fh.write("// B\n")
            self.assertNotEqual(remote_cache.hash_inputs([fa, fb]), remote_cache.hash_inputs([fb, fa]))

            sym = os.path.join(td, "link.swift")
            os.symlink(fa, sym)
            with self.assertRaises(remote_cache.CacheError):
                remote_cache.hash_inputs([sym])

    def test_pack_unpack_bare_git_long_paths_and_safety(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "src")
            # Bare Git repo layout with empty dirs + long >120 char path.
            os.makedirs(os.path.join(src, "repo.git", "objects", "pack"))
            os.makedirs(os.path.join(src, "repo.git", "refs", "heads"))
            with open(os.path.join(src, "repo.git", "HEAD"), "w", encoding="utf-8") as fh:
                fh.write("ref: refs/heads/main\n")
            long_rel = os.path.join("deep", "a" * 50, "b" * 50, "c" * 40 + ".txt")
            os.makedirs(os.path.join(src, os.path.dirname(long_rel)))
            with open(os.path.join(src, long_rel), "wb") as fh:
                fh.write(b"long-path-ok")

            arch1 = os.path.join(td, "c1.tar.gz")
            arch2 = os.path.join(td, "c2.tar.gz")
            p1 = remote_cache.pack_cache_dir(src, arch1, cache_key="k1")
            p2 = remote_cache.pack_cache_dir(src, arch2, cache_key="k1")
            self.assertEqual(p1["archive_sha256"], p2["archive_sha256"])

            dest = os.path.join(td, "dest")
            res = remote_cache.unpack_cache_archive(arch1, dest, expected_key="k1", strict=True)
            self.assertEqual(res["status"], "restored")
            self.assertEqual(stat.S_IMODE(os.stat(dest).st_mode), 0o755)
            self.assertTrue(os.path.isdir(os.path.join(dest, "repo.git", "objects", "pack")))
            self.assertTrue(os.path.isdir(os.path.join(dest, "repo.git", "refs", "heads")))
            with open(os.path.join(dest, long_rel), "rb") as fh:
                self.assertEqual(fh.read(), b"long-path-ok")

            # Unsafe destinations rejected.
            for bad_dest in ("", "   ", ".", "/", os.getcwd(), os.path.dirname(os.getcwd())):
                with self.assertRaises(remote_cache.CacheError):
                    remote_cache.unpack_cache_archive(arch1, bad_dest, expected_key="k1", strict=True)

            # Non-empty dir without marker is never replaced.
            unmarked = os.path.join(td, "unmarked")
            os.makedirs(unmarked)
            with open(os.path.join(unmarked, "keep.txt"), "w", encoding="utf-8") as fh:
                fh.write("do not delete")
            with self.assertRaises(remote_cache.CacheError):
                remote_cache.unpack_cache_archive(arch1, unmarked, expected_key="k1", strict=False)

            # Wrong expected key is rejected (both strict and non-strict fallback).
            with self.assertRaises(remote_cache.CacheError):
                remote_cache.unpack_cache_archive(arch1, os.path.join(td, "d-wrong-strict"), expected_key="wrong", strict=True)
            res_wrong = remote_cache.unpack_cache_archive(arch1, os.path.join(td, "d-wrong"), expected_key="wrong", strict=False)
            self.assertEqual(res_wrong["status"], "corrupt_fallback")
            self.assertFalse(os.path.exists(os.path.join(td, "d-wrong")))

            # Symlink, path traversal, and hardlink rejection in unpack (with valid manifest).
            valid_manifest = json.dumps({
                "schema_version": remote_cache.SCHEMA_VERSION,
                "key": "k1",
                "dirs": [],
                "files": {},
            }).encode("utf-8")

            sym_arch = os.path.join(td, "sym.tar.gz")
            _write_tar_gz(sym_arch, [
                ("reg", "inix-cache-manifest.json", valid_manifest),
                ("sym", "evil", b"/etc/passwd"),
            ])
            with self.assertRaisesRegex(remote_cache.CacheError, r"symlink"):
                remote_cache.unpack_cache_archive(sym_arch, os.path.join(td, "d-sym"), expected_key="k1", strict=True)

            trav_arch = os.path.join(td, "trav.tar.gz")
            _write_tar_gz(trav_arch, [
                ("reg", "inix-cache-manifest.json", valid_manifest),
                ("reg", "../escape.txt", b"boom"),
            ])
            with self.assertRaisesRegex(remote_cache.CacheError, r"path traversal"):
                remote_cache.unpack_cache_archive(trav_arch, os.path.join(td, "d-trav"), expected_key="k1", strict=True)

            lnk_arch = os.path.join(td, "lnk.tar.gz")
            _write_tar_gz(lnk_arch, [
                ("reg", "inix-cache-manifest.json", valid_manifest),
                ("lnk", "hl", b"repo.git/HEAD"),
            ])
            with self.assertRaisesRegex(remote_cache.CacheError, r"hardlink"):
                remote_cache.unpack_cache_archive(lnk_arch, os.path.join(td, "d-lnk"), expected_key="k1", strict=True)

            # Symlink rejection in pack.
            os.symlink(os.path.join(src, "repo.git", "HEAD"), os.path.join(src, "bad-link"))
            with self.assertRaises(remote_cache.CacheError):
                remote_cache.pack_cache_dir(src, os.path.join(td, "bad-pack.tar.gz"), cache_key="k1")
            os.unlink(os.path.join(src, "bad-link"))

            # SHA-256 mismatch in manifest is rejected.
            bad_sha_arch = os.path.join(td, "bad-sha.tar.gz")
            bad_manifest = json.dumps({
                "schema_version": remote_cache.SCHEMA_VERSION,
                "key": "k1",
                "dirs": [],
                "files": {"a.bin": {"sha256": "0" * 64, "size": 5, "mode": "0o644"}},
            }).encode("utf-8")
            _write_tar_gz(bad_sha_arch, [
                ("reg", "inix-cache-manifest.json", bad_manifest),
                ("reg", "a.bin", b"hello"),
            ])
            with self.assertRaises(remote_cache.CacheError):
                remote_cache.unpack_cache_archive(bad_sha_arch, os.path.join(td, "d-bad-sha"), expected_key="k1", strict=True)

            # Malformed manifest dirs ([[]]) returns corrupt_fallback cleanly (no TypeError crash).
            bad_dirs_arch = os.path.join(td, "bad-dirs.tar.gz")
            bad_dirs_manifest = json.dumps({
                "schema_version": remote_cache.SCHEMA_VERSION,
                "key": "k1",
                "dirs": [[]],
                "files": {},
            }).encode("utf-8")
            _write_tar_gz(bad_dirs_arch, [("reg", "inix-cache-manifest.json", bad_dirs_manifest)])
            r_bad_dirs = remote_cache.unpack_cache_archive(bad_dirs_arch, os.path.join(td, "d-bad-dirs"), expected_key="k1", strict=False)
            self.assertEqual(r_bad_dirs["status"], "corrupt_fallback")

            # Byte-budget enforcement (bounded decompressed stream) including oversized PAX header.
            pax_arch = os.path.join(td, "pax-bomb.tar.gz")
            with open(pax_arch, "wb") as raw:
                with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
                    with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
                        ti = tarfile.TarInfo(name="inix-cache-manifest.json")
                        ti.type = tarfile.REGTYPE
                        ti.size = len(valid_manifest)
                        ti.pax_headers = {"comment": "X" * 8192}
                        tf.addfile(ti, io.BytesIO(valid_manifest))
            with mock.patch.object(remote_cache, "DEFAULT_MAX_TOTAL_BYTES", 2048), \
                 mock.patch.object(remote_cache, "STREAM_HEADER_SLACK_BYTES", 0):
                r_pax = remote_cache.unpack_cache_archive(pax_arch, os.path.join(td, "d-pax"), expected_key="k1", strict=False)
                self.assertEqual(r_pax["status"], "corrupt_fallback")
                self.assertTrue(any("decompressed archive exceeds byte budget" in w for w in r_pax["warnings"]), r_pax["warnings"])

            # Header-slack boundary round-trip: archive at max total bytes with slack derived from entry limit succeeds.
            boundary_src = os.path.join(td, "boundary-src")
            os.makedirs(boundary_src)
            with open(os.path.join(boundary_src, "a.bin"), "wb") as fh:
                fh.write(b"Z" * 1024)
            boundary_arch = os.path.join(td, "boundary.tar.gz")
            with mock.patch.object(remote_cache, "DEFAULT_MAX_TOTAL_BYTES", 1024 + 512), \
                 mock.patch.object(remote_cache, "DEFAULT_MAX_ENTRIES", 10), \
                 mock.patch.object(remote_cache, "STREAM_HEADER_SLACK_BYTES", 11 * 4096):
                remote_cache.pack_cache_dir(boundary_src, boundary_arch, cache_key="kb")
                r_bound = remote_cache.unpack_cache_archive(boundary_arch, os.path.join(td, "boundary-dest"), expected_key="kb", strict=True)
                self.assertEqual(r_bound["status"], "restored")

            # Truncated gzip self-heals cleanly without crashing.
            with open(arch1, "rb") as fh:
                raw_gz = fh.read()
            trunc = os.path.join(td, "trunc.tar.gz")
            with open(trunc, "wb") as fh:
                fh.write(raw_gz[: max(10, len(raw_gz) // 2)])
            r_trunc = remote_cache.unpack_cache_archive(trunc, os.path.join(td, "d-trunc"), expected_key="k1", strict=False)
            self.assertEqual(r_trunc["status"], "corrupt_fallback")

            # Plain (uncompressed) tar rejected by strict gzip reader.
            plain_tar = os.path.join(td, "plain.tar")
            with tarfile.open(plain_tar, "w") as tf:
                ti = tarfile.TarInfo("inix-cache-manifest.json")
                data = b"{}"
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            r_plain = remote_cache.unpack_cache_archive(plain_tar, os.path.join(td, "d-plain"), expected_key="k1", strict=False)
            self.assertEqual(r_plain["status"], "corrupt_fallback")

            # Real RecursionError handler test (mocked to be Python-version independent).
            with mock.patch.object(remote_cache.json, "loads", side_effect=RecursionError("maximum recursion depth exceeded")):
                r_nested = remote_cache.unpack_cache_archive(arch1, os.path.join(td, "d-nested"), expected_key="k1", strict=False)
                self.assertEqual(r_nested["status"], "corrupt_fallback")
                self.assertTrue(any("recursion" in w.lower() for w in r_nested["warnings"]))

            # CLI unpack requires --expected-key or --allow-any-key.
            cli_no_key = subprocess.run(
                [sys.executable, "-I", os.path.join(HERE, "remote_cache.py"), "unpack", "--archive", arch1, "--dest-dir", os.path.join(td, "d-cli")],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(cli_no_key.returncode, 2)


class MetalCacheSyncTest(unittest.TestCase):
    def test_two_runner_sync_gives_100_percent_hit(self) -> None:
        shader_path = os.path.join(REPO, "examples", "appletools-fixtures", "Shader.metal")
        with open(shader_path, "r", encoding="utf-8") as fh:
            shader_src = fh.read()

        with tempfile.TemporaryDirectory() as td:
            r1_cache = os.path.join(td, "runner1-cache")
            r2_cache = os.path.join(td, "runner2-cache")

            k_lib, hit1, (air1, lib1) = metal_standin.compile_source_cached(
                shader_src, "macosx27", "Shader.metal", driver_name="default.metallib", osver="26.0", cache_dir=r1_cache
            )
            k_air, hit2, (air2, sc2) = metal_standin.compile_source_cached(
                shader_src, "iphonesimulator27", "Shader.metal", compile_only=True, osver="27.0", cache_dir=r1_cache
            )
            self.assertFalse(hit1)
            self.assertFalse(hit2)

            arch1 = os.path.join(td, "metal1.tar.gz")
            arch2 = os.path.join(td, "metal2.tar.gz")
            p1 = metal_sync.pack_metal_cache(r1_cache, arch1)
            p2 = metal_sync.pack_metal_cache(r1_cache, arch2)
            self.assertEqual(p1["packed_count"], 2)
            self.assertEqual(p1["archive_sha256"], p2["archive_sha256"])

            m = metal_sync.unpack_or_merge_metal_cache(arch1, r2_cache, strict=True)
            self.assertEqual(m["status"], "merged")
            self.assertEqual(m["imported"], 2)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(r2_cache, k_lib)).st_mode), 0o755)

            with mock.patch.object(
                metal_standin.msl, "compile_library_native", side_effect=AssertionError("runner 2 must hit cache")
            ), mock.patch.object(
                metal_standin.msl, "compile_unit_native", side_effect=AssertionError("runner 2 must hit cache")
            ):
                k_lib_r2, hit_r2_lib, (air1_r2, lib1_r2) = metal_standin.compile_source_cached(
                    shader_src, "macosx27", "Shader.metal", driver_name="default.metallib", osver="26.0", cache_dir=r2_cache
                )
                k_air_r2, hit_r2_air, (air2_r2, sc2_r2) = metal_standin.compile_source_cached(
                    shader_src, "iphonesimulator27", "Shader.metal", compile_only=True, osver="27.0", cache_dir=r2_cache
                )
            self.assertTrue(hit_r2_lib)
            self.assertTrue(hit_r2_air)
            self.assertEqual((k_lib, air1, lib1), (k_lib_r2, air1_r2, lib1_r2))
            self.assertEqual((k_air, air2, sc2), (k_air_r2, air2_r2, sc2_r2))

    def test_safety_eviction_truncation_nested_and_oserror(self) -> None:
        shader_path = os.path.join(REPO, "examples", "appletools-fixtures", "Shader.metal")
        with open(shader_path, "r", encoding="utf-8") as fh:
            shader_src = fh.read()

        with tempfile.TemporaryDirectory() as td:
            r1 = os.path.join(td, "r1")
            r2 = os.path.join(td, "r2")

            # Unsafe --cache-dir / --dest-dir rejected.
            for bad in ("", " ", ".", "/", os.getcwd(), os.path.dirname(os.getcwd())):
                with self.assertRaises(ValueError):
                    metal_sync.pack_metal_cache(bad, os.path.join(td, "x.tar.gz"))
                with self.assertRaises(ValueError):
                    metal_sync.unpack_or_merge_metal_cache(os.path.join(td, "x.tar.gz"), bad)

            # Trailing newline does NOT match _HEX64_RE.
            self.assertIsNone(metal_sync._HEX64_RE.fullmatch("a" * 64 + "\n"))

            key, _, _ = metal_standin.compile_source_cached(
                shader_src, "macosx27", "Shader.metal", driver_name="default.metallib", osver="26.0", cache_dir=r1
            )

            # Compiler digest mismatch isolation.
            stale_arch = os.path.join(td, "stale.tar.gz")
            metal_sync.pack_metal_cache(r1, stale_arch, compiler_digest="0" * 64)
            res_stale = metal_sync.unpack_or_merge_metal_cache(stale_arch, r2, strict=False)
            self.assertEqual(res_stale["status"], "compiler_mismatch")
            self.assertEqual(os.listdir(r2), [])

            # --evict-corrupt removes ONLY strict 64-hex corrupt dirs, preserving non-hex files/dirs.
            corrupt_hex = "f" * 64
            os.makedirs(os.path.join(r1, corrupt_hex))
            os.makedirs(os.path.join(r1, "keep-me"))
            with open(os.path.join(r1, "keep-me", "note.txt"), "w", encoding="utf-8") as fh:
                fh.write("safe")
            good_arch = os.path.join(td, "good.tar.gz")
            p_clean = metal_sync.pack_metal_cache(r1, good_arch, evict_corrupt=True)
            self.assertEqual(p_clean["packed_count"], 1)
            self.assertEqual(p_clean["evicted_corrupt"], [corrupt_hex])
            self.assertFalse(os.path.exists(os.path.join(r1, corrupt_hex)))
            self.assertTrue(os.path.isfile(os.path.join(r1, "keep-me", "note.txt")))

            # Corrupt entry directory replacement.
            bad_entry_dir = os.path.join(r2, key)
            os.makedirs(bad_entry_dir)
            with open(os.path.join(bad_entry_dir, "manifest.json"), "w", encoding="utf-8") as fh:
                fh.write("{corrupt")
            res_heal_dir = metal_sync.unpack_or_merge_metal_cache(good_arch, r2, strict=True)
            self.assertEqual(res_heal_dir["replaced_corrupt"], 1)

            # Corrupt regular file at 64-hex entry path replaced cleanly (no ENOTDIR).
            r3 = os.path.join(td, "r3")
            os.makedirs(r3)
            with open(os.path.join(r3, key), "w", encoding="utf-8") as fh:
                fh.write("not a dir")
            res_heal_file = metal_sync.unpack_or_merge_metal_cache(good_arch, r3, strict=True)
            self.assertEqual(res_heal_file["replaced_corrupt"], 1)
            self.assertTrue(os.path.isdir(os.path.join(r3, key)))

            # Corrupt symlink at 64-hex entry path replaced cleanly (no ENOTDIR).
            r4 = os.path.join(td, "r4")
            os.makedirs(r4)
            os.symlink("/nonexistent/target", os.path.join(r4, key))
            res_heal_sym = metal_sync.unpack_or_merge_metal_cache(good_arch, r4, strict=True)
            self.assertEqual(res_heal_sym["replaced_corrupt"], 1)
            self.assertTrue(os.path.isdir(os.path.join(r4, key)) and not os.path.islink(os.path.join(r4, key)))

            # Byte-budget enforcement via oversized PAX header (_BoundedReader).
            valid_idx = json.dumps({
                "schema_version": metal_sync.SCHEMA_VERSION,
                "version": metal_sync.compiler_version_info()["version"],
                "compiler_digest": metal_sync.compiler_version_info()["compiler_digest"],
                "entries": {},
            }).encode("utf-8")
            pax_metal = os.path.join(td, "pax-metal.tar.gz")
            with open(pax_metal, "wb") as raw:
                with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
                    with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
                        ti = tarfile.TarInfo(name="index.json")
                        ti.type = tarfile.REGTYPE
                        ti.size = len(valid_idx)
                        ti.pax_headers = {"comment": "X" * 8192}
                        tf.addfile(ti, io.BytesIO(valid_idx))
            with mock.patch.object(metal_sync, "MAX_TOTAL_BYTES", 2048), \
                 mock.patch.object(metal_sync, "STREAM_HEADER_SLACK_BYTES", 0):
                res_budget = metal_sync.unpack_or_merge_metal_cache(pax_metal, r2, strict=False)
                self.assertEqual(res_budget["status"], "corrupt_fallback")
                self.assertTrue(
                    any("decompressed archive exceeds byte budget" in w for w in res_budget["warnings"]),
                    res_budget["warnings"],
                )

            # Header-slack boundary round-trip: valid pack output always fits unpack budget.
            self.assertGreaterEqual(
                metal_sync.STREAM_HEADER_SLACK_BYTES,
                ((metal_sync.MAX_ENTRIES * 3) + 1) * 4096,
            )

            # Truncated gzip self-heals cleanly.
            with open(good_arch, "rb") as fh:
                raw = fh.read()
            trunc = os.path.join(td, "trunc.tar.gz")
            with open(trunc, "wb") as fh:
                fh.write(raw[: max(10, len(raw) // 2)])
            res_trunc = metal_sync.unpack_or_merge_metal_cache(trunc, r2, strict=False)
            self.assertEqual(res_trunc["status"], "corrupt_fallback")

            # Real RecursionError handler test (mocked to be Python-version independent).
            with mock.patch.object(metal_sync.json, "loads", side_effect=RecursionError("maximum recursion depth exceeded")):
                res_nested = metal_sync.unpack_or_merge_metal_cache(good_arch, r2, strict=False)
                self.assertEqual(res_nested["status"], "corrupt_fallback")
                self.assertTrue(any("recursion" in w.lower() for w in res_nested["warnings"]))

            # Symlink, hardlink, and traversal rejection in Metal archive (with valid index.json).
            trav = os.path.join(td, "trav.tar.gz")
            _write_tar_gz(trav, [
                ("reg", "index.json", valid_idx),
                ("reg", "../escape.air", b"bad"),
            ])
            r_trav = metal_sync.unpack_or_merge_metal_cache(trav, r2, strict=False)
            self.assertEqual(r_trav["status"], "corrupt_fallback")
            self.assertTrue(any("path traversal" in w for w in r_trav["warnings"]), r_trav["warnings"])

            sym = os.path.join(td, "sym.tar.gz")
            _write_tar_gz(sym, [
                ("reg", "index.json", valid_idx),
                ("sym", f"{'a' * 64}/shader.air", b"/etc/passwd"),
            ])
            r_sym = metal_sync.unpack_or_merge_metal_cache(sym, r2, strict=False)
            self.assertEqual(r_sym["status"], "corrupt_fallback")
            self.assertTrue(any("symlink" in w for w in r_sym["warnings"]), r_sym["warnings"])

            lnk = os.path.join(td, "lnk.tar.gz")
            _write_tar_gz(lnk, [
                ("reg", "index.json", valid_idx),
                ("lnk", f"{'a' * 64}/shader.air", b"index.json"),
            ])
            r_lnk = metal_sync.unpack_or_merge_metal_cache(lnk, r2, strict=False)
            self.assertEqual(r_lnk["status"], "corrupt_fallback")
            self.assertTrue(any("hardlink" in w for w in r_lnk["warnings"]), r_lnk["warnings"])

            # ENOTEMPTY race returns skipped_existing ONLY when existing entry is valid.
            staged = os.path.join(td, "staged")
            os.makedirs(staged)
            # r2/key is valid (installed above), so ENOTEMPTY during race skips cleanly.
            with mock.patch("os.replace", side_effect=OSError(errno.ENOTEMPTY, "Directory not empty")):
                self.assertEqual(metal_sync._install_entry_atomically(r2, key, staged), "skipped_existing")
            # For a missing/invalid entry, ENOTEMPTY is re-raised instead of silently skipped.
            with mock.patch("os.replace", side_effect=OSError(errno.ENOTEMPTY, "Directory not empty")):
                with self.assertRaises(OSError) as ctx_empty:
                    metal_sync._install_entry_atomically(r2, "c" * 64, staged)
                self.assertEqual(ctx_empty.exception.errno, errno.ENOTEMPTY)
            with mock.patch("os.replace", side_effect=OSError(errno.ENOSPC, "No space left on device")):
                with self.assertRaises(OSError) as ctx:
                    metal_sync._install_entry_atomically(r2, "b" * 64, staged)
                self.assertEqual(ctx.exception.errno, errno.ENOSPC)

            # ENOSPC during mkdtemp for corrupt-entry replacement is NOT swallowed into skipped_existing.
            r5 = os.path.join(td, "r5")
            corrupt_dir = os.path.join(r5, key)
            os.makedirs(corrupt_dir)
            with open(os.path.join(corrupt_dir, "manifest.json"), "w", encoding="utf-8") as fh:
                fh.write("{bad")
            with mock.patch("tempfile.mkdtemp", side_effect=OSError(errno.ENOSPC, "No space left on device")):
                with self.assertRaises(OSError) as ctx_mkdtemp:
                    metal_sync._install_entry_atomically(r5, key, staged)
                self.assertEqual(ctx_mkdtemp.exception.errno, errno.ENOSPC)

            # Compiler digest covers key modules.
            info = metal_sync.compiler_version_info()
            self.assertEqual(len(info["compiler_digest"]), 64)
            for mod_name in ("standin_metal", "metal", "msl", "bitcode", "airv29"):
                self.assertIn(mod_name, info["compiler_modules"])


class WrapperScriptTest(unittest.TestCase):
    def test_shell_wrapper_syntax_and_cli(self) -> None:
        self.assertEqual(subprocess.run(["sh", "-n", SETUP_WRAPPER], check=False).returncode, 0)
        res = subprocess.run(
            [
                "sh", SETUP_WRAPPER, "buildkit-flags",
                "--registry-ref", "ghcr.io/example/app-cache",
                "--target-triple", "arm64-apple-ios-simulator",
                "--sdk-version", "27.1",
                "--toolchain-digest", "tc-digest",
                "--format", "shell",
            ],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("type=registry,ref=ghcr.io/example/app-cache:buildcache-", res.stdout)

        dig = subprocess.run(["sh", SETUP_WRAPPER, "metal-digest"], capture_output=True, text=True, check=False)
        self.assertEqual(dig.returncode, 0, dig.stderr)
        self.assertEqual(len(json.loads(dig.stdout)["compiler_digest"]), 64)


if __name__ == "__main__":
    unittest.main(verbosity=2)
