#!/usr/bin/env python3
"""mo-12zzrk: offline self-test for metal-toolchain-inputs.sh, darwin-run-inputs.sh,
dxroot MobileDevice/Mercury staging, and consumer-setup.yml wiring.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
fails = []


def check(name, ok, detail=""):
    suffix = f" ({detail})" if detail else ""
    print(("ok   " if ok else "FAIL ") + name + suffix)
    if not ok:
        fails.append(name + suffix)


def copy_repo_subset(dest):
    for rel in ("scripts/ci", "scripts/sdk", "scripts/darwinuser"):
        src = os.path.join(REPO, rel)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(dest, rel), symlinks=True)


def run_cmd(root, argv, extra_env=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "CI_REGISTRY", "REGISTRY_"))}
    if extra_env:
        env.update(extra_env)
    return subprocess.run(argv, capture_output=True, text=True, env=env, cwd=root, timeout=60)


def run_key(root, recipe, extra_env=None):
    p = run_cmd(root, ["sh", os.path.join(root, "scripts/ci", recipe), "key"], extra_env=extra_env)
    k = p.stdout.strip()
    if p.returncode != 0 or not re.fullmatch(r"[0-9a-f]{32}", k):
        raise RuntimeError(f"{recipe} key failed: rc={p.returncode} out={k!r} err={p.stderr.strip()!r}")
    return k


def append_text(root, rel, text):
    with open(os.path.join(root, rel), "a", encoding="utf-8") as fh:
        fh.write(text)


def test_keys_and_env():
    recipes = ("metal-toolchain-inputs.sh", "darwin-run-inputs.sh")
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "base")
        copy_repo_subset(base)

        baseline = {r: run_key(base, r) for r in recipes}
        for r in recipes:
            check(f"key format 32-hex: {r}", bool(re.fullmatch(r"[0-9a-f]{32}", baseline[r])))

        # Transport env vars must not change key().
        tr_env = {
            "INIX_CI_REGISTRY": "registry.alt.example/other",
            "INIX_CI_REGISTRY_READ": "replica.alt.example/other",
            "CI_REGISTRY_CACHE": "cache.alt.example/other",
            "REGISTRY_USER": "other",
            "REGISTRY_PASSWORD": "secret",
        }
        for r in recipes:
            check(f"transport env invariant: {r}", run_key(base, r, tr_env) == baseline[r])

        # common-transport.sh edit must not change key().
        tr = os.path.join(tmp, "transport")
        shutil.copytree(base, tr, symlinks=True)
        append_text(tr, "scripts/ci/common-transport.sh", "\nREG=registry.other.example/inix\n")
        for r in recipes:
            check(f"common-transport.sh edit invariant: {r}", run_key(tr, r) == baseline[r])

        # Comment-only and blank-line edits in recipe + common.sh must not change key().
        c_only = os.path.join(tmp, "comment-only")
        shutil.copytree(base, c_only, symlinks=True)
        append_text(c_only, "scripts/ci/common.sh", "\n# comment-only edit\n  # indented\n\n")
        for r in recipes:
            append_text(c_only, f"scripts/ci/{r}", "\n\n# comment-only edit\n  #\n\n")
        for r in recipes:
            check(f"comment-only invariant: {r}", run_key(c_only, r) == baseline[r])

        # Real code edit in each recipe must change key().
        for r in recipes:
            code = os.path.join(tmp, f"code-{r}")
            shutil.copytree(base, code, symlinks=True)
            append_text(code, f"scripts/ci/{r}", "\n: code-change\n")
            check(f"code edit invalidates: {r}", run_key(code, r) != baseline[r])

        # Compiled wshost headers and cadence.h must invalidate darwin-run key().
        for hdr in (
            "scripts/darwinuser/ws752/wsdata.h",
            "scripts/darwinuser/ws752/wstxn.h",
            "scripts/darwinuser/simfb/cadence.h",
        ):
            hc = os.path.join(tmp, "hdr-" + os.path.basename(hdr))
            shutil.copytree(base, hc, symlinks=True)
            append_text(hc, hdr, "\n/* key change */\n")
            check(f"header edit invalidates darwin-run key: {hdr}", run_key(hc, "darwin-run-inputs.sh") != baseline["darwin-run-inputs.sh"])

        # env subcommand outputs.
        p_mt = run_cmd(base, ["sh", os.path.join(base, "scripts/ci/metal-toolchain-inputs.sh"), "env", "/opt/mt"])
        check(
            "metal-toolchain-inputs.sh env exports INIX_METAL_TOOLCHAIN",
            p_mt.returncode == 0 and p_mt.stdout.strip() == "export INIX_METAL_TOOLCHAIN='/opt/mt'",
            p_mt.stdout.strip(),
        )

        p_dr = run_cmd(base, ["sh", os.path.join(base, "scripts/ci/darwin-run-inputs.sh"), "env", "/opt/dr"])
        want_dr = (
            "export INIX_DARWIN_RUN='/opt/dr/bin/darwin-run' "
            "DXRUN='/opt/dr/bin/dxrun' "
            "INIX_DXRUN='/opt/dr/bin/dxrun' "
            "INIX_DARWIN_SESSION='/opt/dr/bin/darwin-session' "
            "INIX_LSHOST_MACOS='/opt/dr/lib/lshost-macos' "
            "INIX_WSHOST_MACOS='/opt/dr/lib/wshost-macos' "
            "DXRUN_NO_SCOPE=1"
        )
        check(
            "darwin-run-inputs.sh env exports all variables",
            p_dr.returncode == 0 and p_dr.stdout.strip() == want_dr,
            p_dr.stdout.strip(),
        )


def test_dxroot_mobiledevice_and_mercury():
    cdata_path = os.path.join(REPO, "scripts/darwinuser/root/consumer-data.txt")
    cdata = open(cdata_path, encoding="utf-8").read()
    for fw in ("MobileDevice.framework", "Mercury.framework"):
        want_line = (
            f"tree\t/Library/Apple/System/Library/PrivateFrameworks/{fw}"
            f"\t$ROOT/Library/Apple/System/Library/PrivateFrameworks/{fw}\t.dSYM"
        )
        check(f"consumer-data.txt lists {fw}", want_line in cdata.splitlines())

    dxroot_path = os.path.join(REPO, "scripts/ci/dxroot-inputs.sh")
    dxroot_src = open(dxroot_path, encoding="utf-8").read()
    m = re.search(
        r"(# mo-12zzrk: macOS sealed-volume relative symlinks.*?done\n  for p in .*?done\n)",
        dxroot_src,
        re.S,
    )
    check("dxroot-inputs.sh contains MobileDevice/Mercury symlink and check block", m is not None)
    if not m:
        return
    snippet = "set -eu\n" + m.group(1)

    with tempfile.TemporaryDirectory() as tmp:
        r_ok = os.path.join(tmp, "root-ok")
        for fw, bin_name in (("MobileDevice.framework", "MobileDevice"), ("Mercury.framework", "Mercury")):
            p = os.path.join(r_ok, "Library/Apple/System/Library/PrivateFrameworks", fw, "Versions/A", bin_name)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as fh:
                fh.write(b"\xcf\xfa\xed\xfe")
        # Pre-create a stale directory and a stale symlink to verify safe replacement.
        stale_dir = os.path.join(r_ok, "System/Library/PrivateFrameworks/MobileDevice.framework")
        os.makedirs(stale_dir, exist_ok=True)
        stale_link = os.path.join(r_ok, "System/Library/PrivateFrameworks/Mercury.framework")
        os.symlink("/nonexistent/old", stale_link)

        p_ok = subprocess.run(["sh", "-c", snippet], env={**os.environ, "R": r_ok}, capture_output=True, text=True)
        check("dxroot symlink+check passes on valid root (replacing stale dir/link)", p_ok.returncode == 0, p_ok.stderr.strip())
        for fw in ("MobileDevice.framework", "Mercury.framework"):
            link = os.path.join(r_ok, "System/Library/PrivateFrameworks", fw)
            check(
                f"dxroot relative symlink target: {fw}",
                os.path.islink(link) and os.readlink(link) == f"../../../Library/Apple/System/Library/PrivateFrameworks/{fw}",
            )

        # Missing binary must fail deterministically.
        r_bad = os.path.join(tmp, "root-bad")
        os.makedirs(r_bad, exist_ok=True)
        p_bad = subprocess.run(["sh", "-c", snippet], env={**os.environ, "R": r_bad}, capture_output=True, text=True)
        check("dxroot check fails when MobileDevice/Mercury missing", p_bad.returncode != 0)


def test_workflow_wiring():
    wf_path = os.path.join(REPO, ".github/workflows/consumer-setup.yml")
    wf = open(wf_path, encoding="utf-8").read()
    for rel in (
        "scripts/ci/metal-toolchain-inputs.sh",
        "scripts/ci/darwin-run-inputs.sh",
        "scripts/ci/selftest_metal_and_darwin_run_inputs.py",
    ):
        check(f"consumer-setup.yml pull_request.paths includes {rel}", f"- {rel}" in wf)

    check("consumer-setup.yml has metal-toolchain job", re.search(r"^  metal-toolchain:\s*$", wf, re.M) is not None)
    check("consumer-setup.yml has darwin-run job", re.search(r"^  darwin-run:\s*$", wf, re.M) is not None)
    check("consumer-setup.yml protects inix-metal-toolchain", "inix-metal-toolchain:" in wf and "0.0.0-$k" in wf)
    check("consumer-setup.yml protects inix-darwin-run", "inix-darwin-run:" in wf and "0.0.0-$k" in wf)

    p_scope = subprocess.run(
        ["python3", "-I", os.path.join(REPO, "scripts/ci/consumer-setup-scope.py"), "--self-test", wf_path],
        capture_output=True,
        text=True,
        timeout=30,
    )
    check("consumer-setup-scope.py --self-test passes", p_scope.returncode == 0, p_scope.stdout.strip() or p_scope.stderr.strip())

    # Verify wshost headers and cadence.h trigger darwin_run in consumer-setup-scope.py.
    sys.path.insert(0, HERE)
    import importlib
    scope_mod = importlib.import_module("consumer-setup-scope")
    paths = scope_mod.pr_paths(wf_path)
    for rel in (
        "scripts/darwinuser/ws752/wsdata.h",
        "scripts/darwinuser/ws752/wstxn.h",
        "scripts/darwinuser/simfb/cadence.h",
    ):
        plan = scope_mod.plan_for([rel], paths)
        check(f"consumer-setup-scope triggers darwin_run for {rel}", bool(plan.get("darwin_run")))


def test_pull_integrity():
    import tarfile

    with tempfile.TemporaryDirectory() as tmp:
        for recipe, folder, root_sub in (
            ("darwin-run-inputs.sh", "darwin-run", "darwin-run-inputs"),
            ("metal-toolchain-inputs.sh", "metal-toolchain", "metal-toolchain-inputs"),
        ):
            # Build a fake bundle.tgz with a wrong key in BUILDINFO.
            bundle_root = os.path.join(tmp, f"src-{folder}")
            os.makedirs(os.path.join(bundle_root, folder), exist_ok=True)
            with open(os.path.join(bundle_root, folder, "BUILDINFO"), "w", encoding="utf-8") as fh:
                fh.write("key 00000000000000000000000000000000\n")
            tgz = os.path.join(tmp, f"{folder}.tgz")
            with tarfile.open(tgz, "w:gz") as tf:
                tf.add(os.path.join(bundle_root, folder), arcname=folder)

            scratch = os.path.join(tmp, f"scratch-{folder}")
            oras_dir = os.path.join(scratch, root_sub, "bin")
            os.makedirs(oras_dir, exist_ok=True)
            oras_stub = os.path.join(oras_dir, "oras")
            with open(oras_stub, "w", encoding="utf-8") as fh:
                fh.write(
                    "#!/bin/sh\n"
                    "if [ \"$1\" = manifest ]; then exit 0; fi\n"
                    "if [ \"$1\" = pull ]; then\n"
                    "  out=\n"
                    "  while [ $# -gt 0 ]; do\n"
                    "    if [ \"$1\" = -o ]; then out=$2; shift 2; continue; fi\n"
                    "    shift\n"
                    "  done\n"
                    f"  cp '{tgz}' \"$out/bundle.tgz\"\n"
                    "  exit 0\n"
                    "fi\n"
                    "exit 1\n"
                )
            os.chmod(oras_stub, 0o755)

            env = {
                "INIX_CI_REGISTRY": "registry.example.invalid:5000",
                "CI_SCRATCH": scratch,
            }

            # 1. Non-empty unrelated DEST without BUILDINFO must be refused untouched.
            unrelated = os.path.join(tmp, f"unrelated-{folder}")
            os.makedirs(unrelated)
            sentinel = os.path.join(unrelated, "keep.txt")
            with open(sentinel, "w", encoding="utf-8") as fh:
                fh.write("preserve\n")
            p_unrel = run_cmd(REPO, ["sh", os.path.join(HERE, recipe), "pull", unrelated], env)
            check(
                f"{recipe} pull refuses non-empty unrelated DEST",
                p_unrel.returncode != 0
                and "refusing to overwrite non-empty" in p_unrel.stderr
                and os.path.isfile(sentinel),
                p_unrel.stderr.strip(),
            )

            # 2. Bundle with mismatched key in BUILDINFO must be rejected.
            dest = os.path.join(tmp, f"dest-{folder}")
            p_badkey = run_cmd(REPO, ["sh", os.path.join(HERE, recipe), "pull", dest], env)
            check(
                f"{recipe} pull rejects mismatched BUILDINFO key",
                p_badkey.returncode != 0
                and "unpacked bundle does not match key" in p_badkey.stderr
                and not os.path.exists(dest),
                p_badkey.stderr.strip(),
            )


def test_metal_7zz_guard():
    with open(os.path.join(HERE, "metal-toolchain-inputs.sh"), encoding="utf-8") as fh:
        mt_sh = fh.read()
    m = re.search(r"python3 -I - \"\$ROOT/work/mt\" \"\$log\" \"\$rc\" <<'PY'\n(.*?)\nPY", mt_sh, re.S)
    check("metal-toolchain-inputs.sh contains 7zz link-restore python block", m is not None)
    if not m:
        return
    py_block = m.group(1)

    with tempfile.TemporaryDirectory() as tmp:
        def run_guard(name, log_text, rc):
            root = os.path.join(tmp, f"mt-{name}")
            os.makedirs(os.path.join(root, "Metal.xctoolchain/usr/bin"), exist_ok=True)
            log_path = os.path.join(tmp, f"{name}.log")
            with open(log_path, "w", encoding="utf-8") as fh:
                fh.write(log_text)
            p = subprocess.run(
                [sys.executable, "-I", "-c", py_block, root, log_path, str(rc)],
                capture_output=True,
                text=True,
                check=False,
            )
            return p, root

        # 1. Complete archive with one dangerous link (rc=2) passes and restores link.
        p1, r1 = run_guard(
            "ok",
            "ERROR: Dangerous link path was ignored : Metal.xctoolchain/usr/bin/link : ../target\n",
            2,
        )
        check(
            "7zz guard passes on dangerous link only (rc=2)",
            p1.returncode == 0 and os.path.islink(os.path.join(r1, "Metal.xctoolchain/usr/bin/link")),
            p1.stderr.strip(),
        )

        # 2. Truncated archive (ERRORS: / Open Errors: 1 alongside dangerous link) fails.
        p2, _ = run_guard(
            "trunc",
            "ERROR: Dangerous link path was ignored : Metal.xctoolchain/usr/bin/link : ../target\n"
            "ERRORS:\nUnexpected end of archive\nOpen Errors: 1\n",
            2,
        )
        check("7zz guard fails on truncated archive ERRORS:/Open Errors:", p2.returncode != 0, p2.stderr.strip())

        # 3. Signal / unexpected exit code (rc=139) fails even with a dangerous link logged.
        p3, _ = run_guard(
            "sigsegv",
            "ERROR: Dangerous link path was ignored : Metal.xctoolchain/usr/bin/link : ../target\n",
            139,
        )
        check("7zz guard fails on rc=139 with dangerous link", p3.returncode != 0, p3.stderr.strip())

        # 4. Path traversal outside unpack root fails.
        p4, _ = run_guard(
            "escape",
            "ERROR: Dangerous link path was ignored : ../escape : /etc/passwd\n",
            2,
        )
        check("7zz guard rejects path escaping unpack root", p4.returncode != 0, p4.stderr.strip())


def main():
    test_keys_and_env()
    test_dxroot_mobiledevice_and_mercury()
    test_workflow_wiring()
    test_pull_integrity()
    test_metal_7zz_guard()
    if fails:
        print(f"FAIL ({len(fails)}): {fails}", file=sys.stderr)
        return 1
    print("PASS: all metal-toolchain, darwin-run and dxroot MobileDevice/Mercury checks succeeded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
