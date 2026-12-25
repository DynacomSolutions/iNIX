#!/usr/bin/env python3 -I
"""Probe for 3.INIX-411: the default identifier suffix Apple's codesign gives a bare Mach-O without LC_UUID.

  nouuid_probe.py build --llvm DIR --out DIR   no-UUID Mach-O bases linked on Linux (ld64.lld -no_uuid) -> OUT/nouuid.zip
  nouuid_probe.py vm [DIR]                     macOS: `codesign -s -` on every case of DIR/nouuid.zip, prints `NOUUID case file size ident cdhash`
  nouuid_probe.py cases DIR                    writes every case file under DIR/<case>/<file> (for offline hypotheses)
"""
import os, subprocess, sys, tempfile, zipfile, re
HERE = os.path.dirname(os.path.realpath(__file__))
ART = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-411")
# base -> (target, arch, platform, min os, extra ld64.lld options, assembly body)
BASES = {
    "a": ("arm64-apple-ios17.0", "arm64", "ios", "17.0", [], "\tret\n\t.data\n\t.fill 70000,1,0xab\n"),
    "b": ("arm64-apple-ios17.0", "arm64", "ios", "17.0", [], "\tmov x0, #1\n\tret\n\t.data\n\t.fill 70000,1,0xcd\n"),
    "small": ("arm64-apple-ios17.0", "arm64", "ios", "17.0", [], "\tret\n"),
    "mac": ("arm64-apple-macos14.0", "arm64", "macos", "14.0", [], "\tret\n\t.data\n\t.fill 5000,1,0x11\n"),
    "dylib": ("arm64-apple-ios17.0", "arm64", "ios", "17.0", ["-dylib", "-install_name", "@rpath/l.dylib"], "\tret\n\t.data\n\t.fill 20000,1,0x22\n"),
}
# case -> (base, file name, mutation: None or (offset, xor byte); a negative offset counts from the end)
CASES = {"a:tool": ("a", "tool", None), "a:other": ("a", "other", None), "a:x": ("a", "x", None), "a:tool.bin": ("a", "tool.bin", None), "a:a.b.c": ("a", "a.b.c", None),
         "a:libswiftCore.dylib": ("a", "libswiftCore.dylib", None), "b:tool": ("b", "tool", None), "small:tool": ("small", "tool", None), "mac:tool": ("mac", "tool", None), "dylib:tool": ("dylib", "tool", None)}
for off in (24, 32, 100, 0x3000, 0x4000, 0x4004, 0x7fff, 0x8000, 0x10000, 0xc000, 0x20000 - 16, -1): CASES[f"a:flip{off}"] = ("a", "tool", (off, 1))
for off in (*range(0, 800, 4), 760, 764, 768, 775, 776, 780, 800, 1000, 1500, 2000, 4000, 8000, 12000, 12287): CASES.setdefault(f"a:flip{off}", ("a", "tool", (off, 1)))
CASES["a:append"] = ("a", "tool", (None, 1))


def data(base, mut, raw):
    if mut is None: return raw
    off, x = mut
    return raw + b"\0" if off is None else raw[:off % len(raw)] + bytes([raw[off % len(raw)] ^ x]) + raw[off % len(raw) + 1:]


def run(*a, **k):
    r = subprocess.run([str(x) for x in a], capture_output=True, text=True, **k)
    if r.returncode: raise SystemExit(f"nouuid_probe: {' '.join(map(str, a))}\n{r.stdout}{r.stderr}")
    return r


def build(llvm, out):
    os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nu-", dir=out) as w, zipfile.ZipFile(f"{out}/nouuid.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for n, (tr, arch, plat, v, extra, body) in BASES.items():
            s = f"{w}/{n}.s"; open(s, "w").write("\t.text\n\t.globl _fx\n_fx:\n" + body)
            run(f"{llvm}/clang", "-target", tr, "-c", s, "-o", s + ".o")
            run(f"{llvm}/ld64.lld", "-arch", arch, "-platform_version", plat, v, v, "-no_uuid", "-o", f"{w}/{n}", s + ".o", "-undefined", "dynamic_lookup", *(extra or ["-e", "_fx"]))
            z.write(f"{w}/{n}", n)


def files(art):
    with zipfile.ZipFile(f"{art}/nouuid.zip") as z: raw = {n: z.read(n) for n in z.namelist()}
    return {c: (name, data(b, m, raw[b])) for c, (b, name, m) in CASES.items()}


def vm(art):
    with tempfile.TemporaryDirectory() as w:
        for i, (c, (name, d)) in enumerate(files(art).items()):
            os.makedirs(f"{w}/{i}"); p = f"{w}/{i}/{name}"; open(p, "wb").write(d); os.chmod(p, 0o755)
            r = subprocess.run(["codesign", "--force", "-s", "-", p], capture_output=True, text=True)
            v = subprocess.run(["codesign", "-dvvv", p], capture_output=True, text=True).stderr
            g = lambda k: (re.search(rf"^{k}=(.*)$", v, re.M) or [0, ""])[1]
            print(f"NOUUID {c} {name} rc={r.returncode} size={len(d)} ident={g('Identifier')} cdhash={g('CDHash')} err={r.stderr.strip()[:100]!r}")
            if c in ("a:tool", "b:tool", "small:tool", "mac:tool"):  # the CDHash of the same file signed with a fixed identifier, to test "the suffix is a hash of the CodeDirectory"
                q = f"{w}/{i}/fixed"; open(q, "wb").write(d); os.chmod(q, 0o755); subprocess.run(["codesign", "--force", "-s", "-", "-i", name, q], capture_output=True)
                v = subprocess.run(["codesign", "-dvvv", q], capture_output=True, text=True).stderr; print(f"NOUUID-FIXED {c} ident={g('Identifier')} cdhash={g('CDHash')}")


if __name__ == "__main__":
    a = sys.argv[1:]; arg = lambda n: a[a.index(n) + 1]
    if a[:1] == ["build"]: build(arg("--llvm"), arg("--out"))
    elif a[:1] == ["vm"]: vm(a[1] if len(a) > 1 else ART)
    elif a[:1] == ["cases"]:
        for c, (name, d) in files(ART).items(): os.makedirs(f"{a[1]}/{c}", exist_ok=True); open(f"{a[1]}/{c}/{name}", "wb").write(d)
    else: sys.exit(__doc__)
