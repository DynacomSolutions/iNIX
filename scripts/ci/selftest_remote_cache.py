#!/usr/bin/env python3 -I
"""Offline self-test for the standardised CI remote/BuildKit & Metal shader cache layer.

Covers:
  1. Deterministic cache key computation and manifest input hashing.
  2. Cross-target, cross-SDK, cross-toolchain, and cross-manifest key-poison isolation.
  3. GitHub-hosted `actions/cache` descriptor generation and safe restore keys.
  4. BuildKit registry cache flag generation (`--cache-from` / `--cache-to`) and ref validation.
  5. Standardised `sccache`, SwiftPM module, and Metal shader cache directory helpers.
  6. Atomic pack/unpack of generic remote cache archives, symlink/path-traversal rejection,
     and corrupt-archive / corrupt-manifest self-healing.
  7. Distributed Metal shader cache sync across two simulated CI runners:
     - Runner 1 compiles real MSL shader(s) via `compile_source_cached` (metallib + air modes).
     - Deterministic pack (two packs produce byte-identical archives).
     - Runner 2 unpacks/merges and achieves a 100% cache hit with compiler mocked to fail.
     - Compiler-version digest mismatch isolation prevents cross-compiler poisoning.
     - Corrupt-entry eviction/replacement heals tampered entries cleanly.
     - Symlink and path-traversal archive attacks are rejected.
  8. `.github/actions/setup/remote-cache.sh` shell syntax and CLI smoke check.
"""

import gzip
import importlib.util
import io
import json
import os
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
    """Write a tar.gz with arbitrary member types ('reg', 'sym', 'lnk', 'dir')."""
    with open(path, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w") as tf:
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
    def test_deterministic_key_and_poison_isolation(self) -> None:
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

        # Changing any isolation axis must change the key and restore scope.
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

        # Same toolchain/target/SDK with a new manifest keeps restore_keys prefix but changes primary key.
        diff_manifest = remote_cache.compute_cache_key(
            toolchain_digest="tc-v1",
            target_triple="arm64-apple-ios-simulator",
            sdk_version="27.1",
            manifest_hash="manifest-def",
            kind="swiftpm",
            host_arch="x86_64",
        )
        self.assertNotEqual(base["key"], diff_manifest["key"])
        self.assertEqual(base["restore_keys"], diff_manifest["restore_keys"])

    def test_actions_cache_and_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = remote_cache.actions_cache_config(
                cache_root=td,
                toolchain_digest="a" * 64,
                target_triple="arm64-apple-ios",
                sdk_version="27.1",
                manifest_hash="b" * 64,
            )
            self.assertIn("arm64-apple-ios", cfg["key"])
            self.assertIn("sdk-27.1", cfg["key"])
            self.assertTrue(cfg["restore_keys"][0].startswith("inix-cache-v1-build-x86_64-arm64-apple-ios-sdk-27.1-"))
            self.assertEqual(len(cfg["paths"]), 4)
            self.assertEqual(cfg["env"]["INIX_METAL_SHADER_CACHE"], os.path.join(td, "metal-shaders"))
            self.assertEqual(cfg["env"]["SCCACHE_DIR"], os.path.join(td, "sccache"))

            dirs = remote_cache.cache_directories(td, create=True)
            for path in dirs.values():
                self.assertTrue(os.path.isdir(path))

    def test_buildkit_cache_flags(self) -> None:
        rw = remote_cache.buildkit_cache_flags(
            registry_ref="ghcr.io/example/inix-cache",
            target_triple="arm64-apple-macosx",
            sdk_version="27.0",
            toolchain_digest="tc-123",
            mode="max",
        )
        self.assertEqual(rw["flags"][0], "--cache-from")
        self.assertIn("type=registry,ref=ghcr.io/example/inix-cache:buildcache-", rw["flags"][1])
        self.assertEqual(rw["flags"][2], "--cache-to")
        self.assertIn("mode=max,oci-mediatypes=true,ignore-error=true", rw["flags"][3])

        ro = remote_cache.buildkit_cache_flags(
            registry_ref="ghcr.io/example/inix-cache:custom-tag",
            target_triple="arm64-apple-macosx",
            sdk_version="27.0",
            toolchain_digest="tc-123",
            read_only=True,
        )
        self.assertEqual(len(ro["flags"]), 2)
        self.assertIsNone(ro["cache_to"])
        self.assertEqual(ro["ref"], "ghcr.io/example/inix-cache:custom-tag")

        for bad_ref in ("", "https://ghcr.io/example/a", "ghcr.io/a..b/c", "ghcr.io/a,b/c", "ghcr.io/a b/c"):
            with self.assertRaises(remote_cache.CacheError):
                remote_cache.buildkit_cache_flags(
                    registry_ref=bad_ref,
                    target_triple="arm64-apple-macosx",
                    sdk_version="27.0",
                    toolchain_digest="tc-123",
                )

    def test_hash_inputs_rejects_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            real_f = os.path.join(td, "Package.swift")
            with open(real_f, "w", encoding="utf-8") as fh:
                fh.write("// manifest\n")
            h1 = remote_cache.hash_inputs([real_f])
            h2 = remote_cache.hash_inputs([real_f])
            self.assertEqual(h1, h2)
            link_f = os.path.join(td, "link.swift")
            os.symlink(real_f, link_f)
            with self.assertRaises(remote_cache.CacheError):
                remote_cache.hash_inputs([link_f])

    def test_generic_pack_unpack_and_security(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "src")
            os.makedirs(os.path.join(src, "sub"))
            with open(os.path.join(src, "a.bin"), "wb") as fh:
                fh.write(b"alpha")
            with open(os.path.join(src, "sub", "b.bin"), "wb") as fh:
                fh.write(b"bravo")

            arch1 = os.path.join(td, "cache1.tar.gz")
            arch2 = os.path.join(td, "cache2.tar.gz")
            p1 = remote_cache.pack_cache_dir(src, arch1, cache_key="k1")
            p2 = remote_cache.pack_cache_dir(src, arch2, cache_key="k1")
            self.assertEqual(p1["archive_sha256"], p2["archive_sha256"])

            dest = os.path.join(td, "dest")
            res = remote_cache.unpack_cache_archive(arch1, dest, expected_key="k1", strict=True)
            self.assertEqual(res["status"], "restored")
            self.assertEqual(res["file_count"], 2)
            with open(os.path.join(dest, "sub", "b.bin"), "rb") as fh:
                self.assertEqual(fh.read(), b"bravo")

            # Wrong expected key falls back cleanly when strict=False.
            dest_bad_key = os.path.join(td, "dest-bad-key")
            res_bk = remote_cache.unpack_cache_archive(arch1, dest_bad_key, expected_key="k2", strict=False)
            self.assertEqual(res_bk["status"], "corrupt_fallback")
            self.assertFalse(os.path.exists(dest_bad_key))

            # Corrupt bytes self-heal cleanly.
            corrupt_arch = os.path.join(td, "corrupt.tar.gz")
            with open(corrupt_arch, "wb") as fh:
                fh.write(b"not a gzip archive at all")
            dest_corrupt = os.path.join(td, "dest-corrupt")
            res_c = remote_cache.unpack_cache_archive(corrupt_arch, dest_corrupt, strict=False)
            self.assertEqual(res_c["status"], "corrupt_fallback")
            self.assertFalse(os.path.exists(dest_corrupt))

            # Symlink inside archive is rejected.
            sym_arch = os.path.join(td, "sym.tar.gz")
            _write_tar_gz(sym_arch, [("sym", "evil", b"/etc/passwd")])
            with self.assertRaises(remote_cache.CacheError):
                remote_cache.unpack_cache_archive(sym_arch, os.path.join(td, "dest-sym"), strict=True)

            # Path traversal inside archive is rejected.
            trav_arch = os.path.join(td, "trav.tar.gz")
            _write_tar_gz(trav_arch, [("reg", "../escape.txt", b"boom")])
            with self.assertRaises(remote_cache.CacheError):
                remote_cache.unpack_cache_archive(trav_arch, os.path.join(td, "dest-trav"), strict=True)

            # Hardlink inside archive is rejected.
            lnk_arch = os.path.join(td, "lnk.tar.gz")
            _write_tar_gz(lnk_arch, [("lnk", "hl", b"a.bin")])
            with self.assertRaises(remote_cache.CacheError):
                remote_cache.unpack_cache_archive(lnk_arch, os.path.join(td, "dest-lnk"), strict=True)

            # Symlink inside source dir is rejected during pack.
            os.symlink(os.path.join(src, "a.bin"), os.path.join(src, "sym.bin"))
            with self.assertRaises(remote_cache.CacheError):
                remote_cache.pack_cache_dir(src, os.path.join(td, "bad-pack.tar.gz"), cache_key="k1")


class MetalCacheSyncTest(unittest.TestCase):
    def test_two_runner_sync_gives_100_percent_hit(self) -> None:
        shader_path = os.path.join(REPO, "examples", "appletools-fixtures", "Shader.metal")
        with open(shader_path, "r", encoding="utf-8") as fh:
            shader_src = fh.read()

        with tempfile.TemporaryDirectory() as td:
            r1_cache = os.path.join(td, "runner1-cache")
            r2_cache = os.path.join(td, "runner2-cache")

            # Runner 1 compiles both metallib and compile-only air+sidecar modes.
            k_lib, hit1, (air1, lib1) = metal_standin.compile_source_cached(
                shader_src, "macosx27", "Shader.metal", driver_name="default.metallib", osver="26.0", cache_dir=r1_cache
            )
            k_air, hit2, (air2, sc2) = metal_standin.compile_source_cached(
                shader_src, "iphonesimulator27", "Shader.metal", compile_only=True, osver="27.0", cache_dir=r1_cache
            )
            self.assertFalse(hit1)
            self.assertFalse(hit2)

            # Pack twice and confirm byte-for-byte determinism.
            arch1 = os.path.join(td, "metal1.tar.gz")
            arch2 = os.path.join(td, "metal2.tar.gz")
            p1 = metal_sync.pack_metal_cache(r1_cache, arch1)
            p2 = metal_sync.pack_metal_cache(r1_cache, arch2)
            self.assertEqual(p1["packed_count"], 2)
            self.assertEqual(p1["archive_sha256"], p2["archive_sha256"])

            # Runner 2 merges archive into an empty cache directory.
            m = metal_sync.unpack_or_merge_metal_cache(arch1, r2_cache, strict=True)
            self.assertEqual(m["status"], "merged")
            self.assertEqual(m["imported"], 2)
            self.assertEqual(m["skipped_existing"], 0)

            # Re-merging into Runner 2 is idempotent.
            m2 = metal_sync.unpack_or_merge_metal_cache(arch1, r2_cache, strict=True)
            self.assertEqual(m2["imported"], 0)
            self.assertEqual(m2["skipped_existing"], 2)

            # Runner 2 gets 100% cache hit with native compiler mocked to fail.
            with mock.patch.object(
                metal_standin.msl, "compile_library_native", side_effect=AssertionError("runner 2 must hit cache")
            ), mock.patch.object(
                metal_standin.msl, "compile_unit_native", side_effect=AssertionError("runner 2 must hit cache")
            ):
                k_lib_r2, hit_r2_lib, (air1_r2, lib1_r2) = metal_standin.compile_source_cached(
                    shader_src,
                    "macosx27",
                    "Shader.metal",
                    driver_name="default.metallib",
                    osver="26.0",
                    cache_dir=r2_cache,
                )
                k_air_r2, hit_r2_air, (air2_r2, sc2_r2) = metal_standin.compile_source_cached(
                    shader_src,
                    "iphonesimulator27",
                    "Shader.metal",
                    compile_only=True,
                    osver="27.0",
                    cache_dir=r2_cache,
                )

            self.assertTrue(hit_r2_lib)
            self.assertTrue(hit_r2_air)
            self.assertEqual(k_lib, k_lib_r2)
            self.assertEqual(k_air, k_air_r2)
            self.assertEqual((air1, lib1), (air1_r2, lib1_r2))
            self.assertEqual((air2, sc2), (air2_r2, sc2_r2))

    def test_compiler_digest_isolation_and_corrupt_eviction(self) -> None:
        shader_path = os.path.join(REPO, "examples", "appletools-fixtures", "Shader.metal")
        with open(shader_path, "r", encoding="utf-8") as fh:
            shader_src = fh.read()

        with tempfile.TemporaryDirectory() as td:
            r1 = os.path.join(td, "r1")
            r2 = os.path.join(td, "r2")
            key, _, _ = metal_standin.compile_source_cached(
                shader_src, "macosx27", "Shader.metal", driver_name="default.metallib", osver="26.0", cache_dir=r1
            )

            # Archive tagged with a different compiler digest (e.g. metal.py/bitcode.py/airv29.py change) is rejected.
            stale_arch = os.path.join(td, "stale-compiler.tar.gz")
            metal_sync.pack_metal_cache(r1, stale_arch, compiler_digest="0" * 64)
            res_stale = metal_sync.unpack_or_merge_metal_cache(stale_arch, r2, strict=False)
            self.assertEqual(res_stale["status"], "compiler_mismatch")
            self.assertEqual(res_stale["rejected_compiler"], 1)
            self.assertEqual(os.listdir(r2), [])

            # Tamper with entry in r2; merging a clean archive evicts and replaces it.
            good_arch = os.path.join(td, "good.tar.gz")
            metal_sync.pack_metal_cache(r1, good_arch)
            bad_entry = os.path.join(r2, key)
            os.makedirs(bad_entry)
            with open(os.path.join(bad_entry, "manifest.json"), "w", encoding="utf-8") as fh:
                fh.write("{corrupt")
            res_heal = metal_sync.unpack_or_merge_metal_cache(good_arch, r2, strict=True)
            self.assertEqual(res_heal["replaced_corrupt"], 1)

            # Pack with --evict-corrupt removes a corrupt entry and still packs valid entries.
            corrupt_key = "f" * 64
            os.makedirs(os.path.join(r1, corrupt_key))
            with open(os.path.join(r1, corrupt_key, "shader.air"), "wb") as fh:
                fh.write(b"garbage")
            p_clean = metal_sync.pack_metal_cache(r1, os.path.join(td, "clean.tar.gz"), evict_corrupt=True)
            self.assertEqual(p_clean["packed_count"], 1)
            self.assertIn(corrupt_key, p_clean["evicted_corrupt"])
            self.assertFalse(os.path.exists(os.path.join(r1, corrupt_key)))

            # Archive traversal and symlink rejection.
            trav = os.path.join(td, "trav.tar.gz")
            _write_tar_gz(trav, [("reg", "../escape.air", b"bad")])
            res_trav = metal_sync.unpack_or_merge_metal_cache(trav, r2, strict=False)
            self.assertEqual(res_trav["status"], "corrupt_fallback")

            sym = os.path.join(td, "sym.tar.gz")
            _write_tar_gz(sym, [("sym", f"{'a' * 64}/shader.air", b"/etc/passwd")])
            res_sym = metal_sync.unpack_or_merge_metal_cache(sym, r2, strict=False)
            self.assertEqual(res_sym["status"], "corrupt_fallback")

    def test_compiler_digest_covers_key_modules(self) -> None:
        info = metal_sync.compiler_version_info()
        self.assertEqual(len(info["compiler_digest"]), 64)
        for mod_name in ("standin_metal", "metal", "msl", "bitcode", "airv29"):
            self.assertIn(mod_name, info["compiler_modules"])


class WrapperScriptTest(unittest.TestCase):
    def test_shell_wrapper_syntax_and_cli(self) -> None:
        self.assertEqual(subprocess.run(["sh", "-n", SETUP_WRAPPER], check=False).returncode, 0)
        res = subprocess.run(
            [
                "sh",
                SETUP_WRAPPER,
                "buildkit-flags",
                "--registry-ref",
                "ghcr.io/example/app-cache",
                "--target-triple",
                "arm64-apple-ios-simulator",
                "--sdk-version",
                "27.1",
                "--toolchain-digest",
                "tc-digest",
                "--format",
                "shell",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("--cache-from type=registry,ref=ghcr.io/example/app-cache:buildcache-", res.stdout)
        self.assertIn("--cache-to type=registry,ref=ghcr.io/example/app-cache:buildcache-", res.stdout)

        dig = subprocess.run(["sh", SETUP_WRAPPER, "metal-digest"], capture_output=True, text=True, check=False)
        self.assertEqual(dig.returncode, 0, dig.stderr)
        parsed = json.loads(dig.stdout)
        self.assertEqual(len(parsed["compiler_digest"]), 64)


if __name__ == "__main__":
    unittest.main(verbosity=2)
