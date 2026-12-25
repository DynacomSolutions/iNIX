#!/usr/bin/env python3
"""10.INIX-893: offline self-test of the cache key of xcode-macros-inputs.sh (python3 -I selftest_macros_key.py; about 1 s, exits 1 on a failure).

It points INIX_MACROS_SRC at a small fake package and checks:
  stable    the same tree gives the same key, also from a copy in another folder
  source    a change to Package.swift, Package.resolved or a file under Sources/ changes the key
  new/gone  a new file under Sources/ and a removed one change the key
  rename    the same bytes under another name change the key
  ignored   a file outside the build inputs (README.md, .build/) does not change the key
  swift     the key follows the SWIFT_URL and SWIFT_SHA lines of xcode-inputs.sh (and only those)
  env       `env` prints nothing without a binary and the export with one
"""
import os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RECIPE = os.path.join(HERE, "xcode-macros-inputs.sh")
fails = []


def key(src, root, xin=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("INIX_")}
    env.update(INIX_MACROS_SRC=src, INIX_MACROS_ROOT=root)
    if xin: env["INIX_XCODE_INPUTS_SH"] = xin
    p = subprocess.run(["sh", RECIPE, "key"], capture_output=True, text=True, env=env, timeout=60)
    if p.returncode or len(p.stdout.strip()) != 32:
        fails.append(f"key failed: rc={p.returncode} {p.stderr.strip()}")
    return p.stdout.strip()


def write(src, rel, text):
    path = os.path.join(src, rel); os.makedirs(os.path.dirname(path), exist_ok=True); open(path, "w").write(text)


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-macros-key-", dir=os.environ.get("TMPDIR"))
    try:
        src = os.path.join(tmp, "pkg"); root = os.path.join(tmp, "root")
        write(src, "Package.swift", "// package\n"); write(src, "Package.resolved", "{}\n")
        write(src, "Sources/A/a.swift", "let a = 1\n"); write(src, "Sources/B/b.swift", "let b = 2\n")
        base = key(src, root)
        check("stable: same tree, same key", key(src, root) == base)
        copy = os.path.join(tmp, "copy"); shutil.copytree(src, copy)
        check("stable: a copy in another folder, same key", key(copy, root) == base)
        for rel in ("Package.swift", "Package.resolved", "Sources/A/a.swift"):
            d = os.path.join(tmp, "m"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(src, d)
            with open(os.path.join(d, rel), "a") as f: f.write("// change\n")
            check(f"source: a change to {rel} changes the key", key(d, root) != base)
        d = os.path.join(tmp, "n"); shutil.copytree(src, d); write(d, "Sources/A/new.swift", "let n = 3\n")
        check("new: a new source file changes the key", key(d, root) != base)
        os.remove(os.path.join(d, "Sources/A/new.swift")); os.remove(os.path.join(d, "Sources/B/b.swift"))
        check("gone: a removed source file changes the key", key(d, root) != base)
        d = os.path.join(tmp, "r"); shutil.copytree(src, d); os.rename(os.path.join(d, "Sources/B/b.swift"), os.path.join(d, "Sources/B/c.swift"))
        check("rename: the same bytes under another name change the key", key(d, root) != base)
        d = os.path.join(tmp, "i"); shutil.copytree(src, d); write(d, "README.md", "x\n"); write(d, ".build/x/y.swift", "x\n"); write(d, "Sources/A/.build/z.swift", "x\n")
        check("ignored: README.md and .build do not change the key", key(d, root) == base)
        xin = os.path.join(tmp, "xcode-inputs.sh")
        line = "SWIFT_URL=https://x/swift-6.4.1-release/swift-6.4.1-RELEASE-ubuntu24.04.tar.gz\nSWIFT_SHA=aaaa\nOTHER=1\n"
        open(xin, "w").write(line); k0 = key(src, root, xin)
        open(xin, "w").write(line + "# a comment\nOTHER=2\n")
        check("swift: other lines of xcode-inputs.sh do not change the key", key(src, root, xin) == k0)
        open(xin, "w").write(line.replace("aaaa", "bbbb")); check("swift: SWIFT_SHA change changes the key", key(src, root, xin) != k0)
        open(xin, "w").write(line.replace("6.4.1", "6.5.0")); check("swift: SWIFT_URL change changes the key", key(src, root, xin) != k0)
        check("swift: the real xcode-inputs.sh gives a key", len(key(src, root)) == 32)
        env = {k: v for k, v in os.environ.items() if not k.startswith("INIX_")}; env.update(INIX_MACROS_SRC=src, INIX_MACROS_ROOT=root)
        out = subprocess.run(["sh", RECIPE, "env"], capture_output=True, text=True, env=env, timeout=60)
        check("env: nothing without a binary", out.returncode == 0 and out.stdout == "")
        os.makedirs(os.path.join(root, "out")); b = os.path.join(root, "out", "AppleMacrosPlugin"); open(b, "w").write("#!/bin/sh\n"); os.chmod(b, 0o755)
        out = subprocess.run(["sh", RECIPE, "env"], capture_output=True, text=True, env=env, timeout=60)
        check("env: the export with a binary", out.returncode == 0 and f"INIX_MACROS_PLUGIN='{b}'" in out.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if fails:
        print(f"FAILED: {len(fails)}"); return 1
    print("macros key self-test passed"); return 0


if __name__ == "__main__":
    sys.exit(main())
