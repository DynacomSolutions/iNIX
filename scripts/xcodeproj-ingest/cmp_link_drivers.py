#!/usr/bin/env python3
"""3.INIX-557: compare the Mach-O products of two corpus_build.py runs of one build, one linked by swiftc (LINKER_DRIVER=swiftc, the
origin/inix-537 to_pif.py) and one by Apple clang (this row), built at the same paths.

  cmp_link_drivers.py SWIFTC_RES CLANG_RES BUILD_DIR SCRATCH OUT.json
  cmp_link_drivers.py --self-test
SWIFTC_RES and CLANG_RES hold <slug>/<target>/{Products,build.log} (copies of each run's dd/Products and build.log); BUILD_DIR is the
corpus_build.py OUT of the clang run, whose objects are still in place. Per binary: byte-equal or not; when not, the ld64.lld argv each
driver ran (the driver's `-###`, twice for swiftc, whose last job is clang) is run again into SCRATCH three ways: as swiftc ran it, as
clang ran it, and the swiftc argv without the two inputs only swiftc adds (`-force_load libswiftCompatibility56.a` and
`libswiftCompatibilityPacks.a`; clang gets both from the objects' autolink entries). `swiftc_minus_compat_equals_clang` true means that is the
whole difference. Otherwise the record names the symbol set (equal or not) and the LC_LOAD_DYLIB order of both.
Only our own fixture and corpus objects built in sandbox.sh are linked; ld64.lld runs no project code.
"""
import json, os, shlex, subprocess, sys

LLVM = os.environ.get("INIX_LLVM_BIN", os.path.expanduser("~/.inix/downloads/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"))
DRIVERS = ("/clang", "/clang++", "/swiftc")


def link_command(log, product):
    """(cwd, argv) of the driver call in a swbuild log whose -o ends with `product`."""
    found = None
    for line in open(log):
        try: d = json.loads(line)
        except ValueError: continue
        if not isinstance(d, dict): continue
        c = d.get("commandLineDisplayString", "").strip().split("\n")
        if len(c) < 2: continue
        a = shlex.split(c[-1].strip())
        if a[0].endswith(DRIVERS) and "-o" in a and a[a.index("-o") + 1].endswith(product) and "-c" not in a:
            found = (c[0].strip()[3:], a)
    return found


def jobs(cwd, argv):
    r = subprocess.run(argv + ["-###"], capture_output=True, text=True, cwd=cwd)
    return [shlex.split(x) for x in (r.stdout + r.stderr).splitlines() if x.lstrip().startswith(('"', "/"))]


def ld_argv(log, product):
    cwd, argv = link_command(log, product)
    last = jobs(cwd, argv)[-1]
    if last[0].endswith(("clang", "clang++")) and not argv[0].endswith(("clang", "clang++")):
        last = jobs(cwd, last)[-1]
    return last


def minus_compat(argv):
    out, i = [], 0
    while i < len(argv):
        if argv[i] == "-force_load" and i + 1 < len(argv) and "libswiftCompatibility" in argv[i + 1]: i += 2; continue
        if argv[i].endswith("libswiftCompatibilityPacks.a"): i += 1; continue
        out.append(argv[i]); i += 1
    return out


def relink(argv, dst):
    argv = list(argv); argv[argv.index("-o") + 1] = dst
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    r = subprocess.run(argv, capture_output=True, text=True)
    if r.returncode: raise SystemExit(f"relink failed: {r.stderr[-600:]}")
    return open(dst, "rb").read()


def tool(*a): return subprocess.run([os.path.join(LLVM, a[0])] + list(a[1:]), capture_output=True, text=True).stdout


def dylibs(p): return [l.split()[0] for l in tool("llvm-objdump", "--macho", "--dylibs-used", p).splitlines()[1:]]


def symbols(p): return sorted(l[17:] for l in tool("llvm-nm", "-m", p).splitlines())


def is_macho(p):
    with open(p, "rb") as f: return f.read(4) in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")


def compare(sw, cl, scratch):
    rows = []
    for slug in sorted(e for e in os.listdir(cl) if os.path.isdir(os.path.join(cl, e))):
        for target in sorted(os.listdir(os.path.join(cl, slug))):
            base = os.path.join(cl, slug, target, "Products")
            for root, _, files in os.walk(base):
                for f in sorted(files):
                    p = os.path.join(root, f); rel = os.path.relpath(p, base)
                    if ".dSYM/" in rel or os.path.islink(p) or not is_macho(p): continue
                    q = os.path.join(sw, slug, target, "Products", rel)
                    row = {"slug": slug, "target": target, "binary": rel, "byte_equal": open(p, "rb").read() == open(q, "rb").read()}
                    if not row["byte_equal"] and not link_command(os.path.join(cl, slug, target, "build.log"), rel):
                        row["linked_by"] = "none in this target's log (a copy of a product linked elsewhere)"
                    elif not row["byte_equal"]:
                        a = ld_argv(os.path.join(sw, slug, target, "build.log"), rel)
                        c = ld_argv(os.path.join(cl, slug, target, "build.log"), rel)
                        d = os.path.join(scratch, slug, target, rel.replace("/", "_"))
                        ra, rb, rc = (relink(x, os.path.join(d, k, os.path.basename(rel))) for k, x in (("swiftc", a), ("minus", minus_compat(a)), ("clang", c)))
                        row.update({"relinked_swiftc_equals_clang": ra == rc, "swiftc_minus_compat_equals_clang": rb == rc,
                                    "symbols_equal": symbols(os.path.join(d, "swiftc", os.path.basename(rel))) == symbols(os.path.join(d, "clang", os.path.basename(rel)))})
                        if rb != rc:
                            row["dylibs_swiftc"] = [os.path.basename(x) for x in dylibs(os.path.join(d, "minus", os.path.basename(rel)))]
                            row["dylibs_clang"] = [os.path.basename(x) for x in dylibs(os.path.join(d, "clang", os.path.basename(rel)))]
                            row["argv_only_swiftc"] = sorted(set(minus_compat(a)) - set(c)); row["argv_only_clang"] = sorted(set(c) - set(a))
                    rows.append(row)
    return rows


def self_test():
    a = ["ld64.lld", "-arch", "arm64", "-force_load", "/t/libswiftCompatibility56.a", "-o", "x", "m.o", "/t/libswiftCompatibilityPacks.a", "-lSystem"]
    assert minus_compat(a) == ["ld64.lld", "-arch", "arm64", "-o", "x", "m.o", "-lSystem"]
    assert minus_compat(["-force_load", "libFoo.a"]) == ["-force_load", "libFoo.a"]
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test(); sys.exit(0)
    sw, cl, _build, scratch, out = sys.argv[1:6]
    rows = compare(sw, cl, scratch)
    json.dump({"schema": "inix-557-link-drivers-v1", "binaries": rows}, open(out, "w"), indent=1)
    for r in rows:
        print(r["target"], r["binary"], "byte-equal" if r["byte_equal"] else "copy, not linked here" if "linked_by" in r else
              f"differs; minus-compat==clang {r['swiftc_minus_compat_equals_clang']}; symbols equal {r['symbols_equal']}")
