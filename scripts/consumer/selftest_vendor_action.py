#!/usr/bin/env python3
"""10.INIX-830 self-test for scripts/consumer/vendor_action.py (offline).

Usage: python3 -I scripts/consumer/selftest_vendor_action.py [COMMIT]   (default HEAD; the change must be committed)
It vendors COMMIT into a new folder and checks: the INIX-VENDORED marker, that no selftest_ file is copied, that every stand-in file of
make_developer_dir.py (STANDIN_FILES) is in the copy, that the xcodeproj files of setup.sh are there, that the artefact keys of the copy equal
the keys of the checkout (so the copy finds the registry artefacts), and that a second run into a non-empty folder is refused.
Prints `vendor_action selftest: ok` and exits 0 on success.
"""
import os, re, shutil, subprocess, sys, tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VENDOR = os.path.join(REPO, "scripts", "consumer", "vendor_action.py")
KEYS = ("swiftpm-driver-inputs", "swbuild-inputs", "toolchains-inputs")  # xcodegen-inputs needs scripts/tauri-apple (not vendored)


def run(*a, **k):
    return subprocess.run(a, capture_output=True, text=True, **k)


def main():
    rev = subprocess.run(["git", "-C", REPO, "rev-parse", sys.argv[1] if len(sys.argv) > 1 else "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    work = tempfile.mkdtemp(prefix="vendor-selftest-", dir=os.environ.get("INIX_SELFTEST_DIR"))
    try:
        dest = os.path.join(work, ".github", "actions", "inix-apple-toolchain")
        r = run(sys.executable, "-I", VENDOR, "--rev", rev, "--dest", dest, "--repo", REPO)
        assert r.returncode == 0, r.stderr
        m = open(os.path.join(dest, "INIX-VENDORED")).read()
        assert m.startswith(f"iNIX commit {rev}\n") and "scripts/swiftbuild" in m and "scripts/xcodeproj-ingest" in m, m
        files = [os.path.relpath(os.path.join(d, f), dest) for d, _, fs in os.walk(dest) for f in fs]
        assert not [f for f in files if os.path.basename(f).startswith("selftest_")], "selftest_ file copied"
        for need in ("scripts/swiftbuild/build_driver.sh", "scripts/swiftbuild/relocate_runpath.py", "scripts/swiftbuild/swift-build-driver.Package.resolved",
                     "scripts/ci/linux-host.sh", "scripts/darwinuser/dxengine.py", "scripts/image/no-viraptor/actool",
                     "scripts/swiftbuild/swbuild.Package.resolved", "scripts/swiftbuild/make_swift_sdk.py", "scripts/swiftbuild/make_developer_dir.py",
                     "scripts/swiftbuild/ld64-relocatable.sh", "scripts/swiftbuild/standins/actool.py", "scripts/xcodeproj-ingest/inix_xcodebuild.py",
                     "scripts/xcodeproj-ingest/swb_builtins.py", "scripts/safari-ext/convert.py", "scripts/bundle", "scripts/darwinuser/fixtures/xcconfig.m"):
            assert any(f == need or f.startswith(need + "/") for f in files), "missing in copy: " + need
        assert [f for f in files if f.startswith("scripts/swiftbuild/patches/0020-")], "patch 0020 missing"
        src = open(os.path.join(REPO, "scripts", "swiftbuild", "make_developer_dir.py")).read()
        ns = {}
        exec("L=" + re.search(r"STANDIN_FILES = (\[.*?\])\n", src, re.S).group(1), ns)
        miss = [f for f in ns["L"] if "scripts/" + f not in files and not any(x.startswith("scripts/" + f.rsplit("/", 1)[0] + "/") and x == "scripts/" + f for x in files)]
        assert not miss, "make_developer_dir STANDIN_FILES not vendored: %s" % miss
        # the copy is a checkout of main at REV: the keys must equal the keys of REV in this checkout
        for k in KEYS:
            a = run("sh", os.path.join(dest, "scripts", "ci", k + ".sh"), "key")
            assert a.returncode == 0 and re.fullmatch(r"[0-9a-f]{32}", a.stdout.strip()), (k, a.stderr)
            c = run("sh", os.path.join(REPO, "scripts", "ci", k + ".sh"), "key")
            if run("git", "-C", REPO, "status", "--porcelain", "--untracked-files=no").stdout.strip() == "":
                assert a.stdout == c.stdout, f"{k}: key of the copy {a.stdout.strip()} differs from the checkout {c.stdout.strip()}"
        r = run(sys.executable, "-I", VENDOR, "--rev", rev, "--dest", dest, "--repo", REPO)
        assert r.returncode != 0 and "not empty" in r.stderr, "second run must refuse a non-empty folder"
        r = run(sys.executable, "-I", VENDOR, "--rev", rev[:12], "--dest", os.path.join(work, "x"), "--repo", REPO)
        assert r.returncode != 0, "short SHA must be refused"
        print(f"vendor_action selftest: ok ({len(files)} files)")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
