#!/usr/bin/env python3
"""INIX-205: run the lld/test/MachO/arm64e-*.s lit tests carried in lld-arm64e.patch (arm64-32-*.s in lld-arm64_32.patch, INIX-418, and reexport-*.s in lld-reexport-order.patch, 10.INIX-782) against a patched ld64.lld.

  python3 -I scripts/lld-arm64e/lit.py --lld PATCHED_LD64_LLD --llvm-bin DIR --src LLVM_SRC --work DIR
  python3 -I scripts/lld-arm64e/lit.py --self-test

--src is the sparse LLVM checkout of build.sh (it supplies lld/test/MachO/Inputs/MacOSX.sdk). The tests are cut out of the patch, so nothing else is
needed from the PR. lit and FileCheck come from PATH (the distro packages are enough); split-file is a small shim because the prebuilt LLVM lacks it.
Exit 0 only if lit reports every test passed and at least one test ran.
"""
import argparse, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SPLIT_FILE = '''#!/usr/bin/env python3
import os, re, sys
src, out = sys.argv[1:3]; os.makedirs(out, exist_ok=True); name = None; buf = []
def flush():
    if name is not None:  # 10.INIX-782: a part may sit in a sub folder (sdk/usr/lib/libSystem.tbd)
        p = os.path.join(out, name); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write("".join(buf))
for line in open(src):
    m = re.match(r"(?:#|//|;)--- (\\S+)", line)
    if m: flush(); name, buf = m.group(1), []
    elif name is not None: buf.append(line)
flush()
'''
CFG = '''import lit.formats
config.name = "arm64e-lld"
config.test_format = lit.formats.ShTest(execute_external=False)
config.suffixes = [".s"]
config.excludes = ["Inputs"]
config.available_features.update(["aarch64-registered-target", "aarch64"])  # llvm-mc and llvm-objdump in the prebuilt LLVM have the AArch64 target
config.test_source_root = config.test_exec_root = {root!r}
config.environment["PATH"] = {path!r}
config.substitutions.append(("%lld-watchos", {lld!r} + " -lSystem -arch arm64_32 -platform_version watchos 7.0 8.0 -fatal_warnings -syslibroot " + {root!r} + "/Inputs/WatchOS.sdk"))
for k in ("%no-arg-lld", "%lld"): config.substitutions.append((k, {lld!r}))
'''


def tests_from_patch(patch):
    """{name: text} of the added lld/test/MachO/arm64e-*.s, arm64-32-*.s and reexport-*.s files in a unified diff."""
    out, name = {}, None
    for line in open(patch).read().splitlines():
        m = re.match(r"\+\+\+ b/lld/test/MachO/(arm64e-[\w-]+\.s|arm64-32-[\w-]+\.s|reexport-[\w-]+\.s)$", line)
        if m: name = m.group(1); out[name] = []; continue
        if line.startswith("diff --git"): name = None
        elif name and line.startswith("+"): out[name].append(line[1:])
    return {k: "\n".join(v) + "\n" for k, v in out.items()}


def all_tests():
    return {k: v for p in ("lld-arm64e.patch", "lld-arm64_32.patch", "lld-reexport-order.patch") for k, v in tests_from_patch(os.path.join(HERE, p)).items()}


def self_test():
    t = all_tests()
    assert len(t) == 14 and all("RUN:" in v for v in t.values()), sorted(t)
    assert not any(v.startswith("++") for v in t.values())
    print("lld-arm64e lit self-test: ok")


def main():
    ap = argparse.ArgumentParser()
    for n in ("lld", "llvm-bin", "src", "work"): ap.add_argument("--" + n)
    ap.add_argument("--self-test", action="store_true"); a = ap.parse_args()
    if a.self_test: return self_test()
    root = os.path.join(a.work, "MachO"); shutil.rmtree(a.work, ignore_errors=True); os.makedirs(root); bin_ = os.path.join(a.work, "bin"); os.makedirs(bin_)
    for n, t in all_tests().items(): open(os.path.join(root, n), "w").write(t)
    os.symlink(os.path.join(a.src, "lld/test/MachO/Inputs"), os.path.join(root, "Inputs"))
    open(os.path.join(bin_, "split-file"), "w").write(SPLIT_FILE); os.chmod(os.path.join(bin_, "split-file"), 0o755)
    open(os.path.join(root, "lit.cfg.py"), "w").write(CFG.format(root=root, lld=os.path.abspath(a.lld), path=f"{bin_}:{a.llvm_bin}:{os.environ['PATH']}"))
    p = subprocess.run([shutil.which("lit") or "lit", "-v", root]); return p.returncode


if __name__ == "__main__":
    sys.exit(main() or 0)
