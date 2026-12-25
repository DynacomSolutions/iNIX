#!/usr/bin/env python3 -I
"""Fixtures and comparison for 3.INIX-398: the CodeDirectory layout (page size, code and special slots, default identifier) of the codesign stand-in against Apple's codesign.

  slot_fixture.py build --llvm DIR --out DIR   Mach-O fixtures linked on Linux with LLVM (ld64.lld) -> OUT/fixtures.zip
  slot_fixture.py sign --out DIR               the stand-in signs every case of OUT/fixtures.zip -> OUT/standin.zip     (needs INIX_RCODESIGN)
  slot_fixture.py vm [DIR]                     macOS: Apple signs every case (and the iOS-layout app of 3.INIX-228); DIR/standin.zip, signed by the stand-in, is verified by Apple and summarised too
  slot_fixture.py compare LOG                  differences between the Apple and the stand-in summaries printed by `vm`
  slot_fixture.py summary FILE                 CodeDirectory summary of a signed Mach-O (JSON, one entry per slice)
  slot_fixture.py --self-test
`vm` and `compare` use the same summary(), so what Apple wrote and what the stand-in wrote are read by the same code.
"""
import hashlib, json, os, re, shutil, struct, subprocess, sys, tempfile, zipfile
HERE = os.path.dirname(os.path.realpath(__file__))
STANDIN = os.path.join(HERE, "..", "swiftbuild", "standins", "codesign.py")
ENT = {"com.apple.security.get-task-allow": True}
CONS = {"validation-category": 1}
# fixture name -> (clang target, arch, platform, minos, extra ld64.lld options, padded to several 16 KiB pages)
FIXTURES = {
    "exe-ios-arm64": ("arm64-apple-ios17.0", "arm64", "ios", "17.0", [], True), "exe-ios-small": ("arm64-apple-ios17.0", "arm64", "ios", "17.0", [], False),
    "exe-mac-arm64": ("arm64-apple-macos14.0", "arm64", "macos", "14.0", [], True),   # 10.INIX-941: no exe-mac-x86_64 and no fat-mac (arm64 macOS only)
    "exe-mac-arm64e": ("arm64e-apple-macos14.0", "arm64e", "macos", "14.0", [], True), "exe-watch-arm64_32": ("arm64_32-apple-watchos10.0", "arm64_32", "watchos", "10.0", [], True),
    "exe-ios-nouuid": ("arm64-apple-ios17.0", "arm64", "ios", "17.0", ["-no_uuid"], True),
    "dylib-ios-arm64": ("arm64-apple-ios17.0", "arm64", "ios", "17.0", ["-dylib", "-install_name", "@rpath/lib.dylib"], True),
}
# case -> (fixture, file name, codesign arguments).
CASES = {}
for f in FIXTURES: CASES[f"{f}:tool"] = (f, "tool", [])
for n in ("tool.bin", "a.b.c", "com.example.tool", "libswiftCore.dylib", "foo-bar.dylib", "x"): CASES[f"exe-ios-arm64:{n}"] = ("exe-ios-arm64", n, [])
CASES["dylib-ios-arm64:libswiftCore.dylib"] = ("dylib-ios-arm64", "libswiftCore.dylib", [])
CASES["exe-ios-nouuid:tool-again"] = ("exe-ios-nouuid", "tool", [])  # same bytes again: is the suffix random without LC_UUID?
CASES["exe-ios-arm64:tool-i-dots"] = ("exe-ios-arm64", "tool", ["-i", "com.example.explicit"])
CASES["exe-ios-arm64:tool-i-bare"] = ("exe-ios-arm64", "tool", ["-i", "explicit"])
CASES["exe-ios-arm64:ents"] = ("exe-ios-arm64", "tool", ["--entitlements", "ent.plist"])
CASES["exe-ios-arm64:ents-der"] = ("exe-ios-arm64", "tool", ["--entitlements", "ent.plist", "--generate-entitlement-der"])
CASES["exe-ios-arm64:runtime"] = ("exe-ios-arm64", "tool", ["-o", "runtime"])
CASES["exe-ios-arm64:launch-self"] = ("exe-ios-arm64", "tool", ["--launch-constraint-self", "cons.plist"])
CASES["exe-ios-arm64:library"] = ("exe-ios-arm64", "tool", ["--library-constraint", "cons.plist"])
CASES["exe-ios-arm64:all"] = ("exe-ios-arm64", "tool", ["--entitlements", "ent.plist", "--generate-entitlement-der", "--launch-constraint-self", "cons.plist", "--library-constraint", "cons.plist", "-i", "com.example.all"])
# the iOS-layout app of seal_fixture.py (3.INIX-228): nested code is signed first, then the app, as Swift Build does; its main binaries are compared too
SEAL = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-228", "unsigned.zip")
NESTED = ["Frameworks/Fw.framework", "PlugIns/Ext.appex", "Frameworks/libswiftCore.dylib", ""]
SEAL_FILES = {"seal:App": "App.app/App", "seal:Fw": "App.app/Frameworks/Fw.framework/Fw", "seal:Ext": "App.app/PlugIns/Ext.appex/Ext", "seal:libswiftCore": "App.app/Frameworks/libswiftCore.dylib"}
COMPARED = ("ident", "pagesize", "ncode", "nspecial", "slots", "codelimit", "flags")


def u32(b, o, e=">"): return struct.unpack_from(e + "I", b, o)[0]


def slices(d):
    """Mach-O bytes -> [(offset, size)] of the slices of a thin or fat (not fat64) file."""
    if d[:4] == b"\xca\xfe\xba\xbe": return [(u32(d, 16 + 20 * i), u32(d, 20 + 20 * i)) for i in range(u32(d, 4))]
    return [(0, len(d))]


def summary(path):
    """Signed Mach-O file -> list (one per slice) of the CodeDirectory facts Apple and the stand-in are compared on."""
    d = open(path, "rb").read(); out = []
    for off, size in slices(d):
        s = d[off:off + size]
        if s[:4] == b"\xcf\xfa\xed\xfe": hdr = 32
        elif s[:4] == b"\xce\xfa\xed\xfe": hdr = 28
        else: out.append({"error": "not a little-endian Mach-O"}); continue
        cpu, ncmds, p, uuid, sig = u32(s, 4, "<"), u32(s, 16, "<"), hdr, None, None
        for _ in range(ncmds):
            c, z = struct.unpack_from("<2I", s, p)
            if c == 0x1b: uuid = s[p + 8:p + 24].hex()
            if c == 0x1d: sig = struct.unpack_from("<2I", s, p + 8)
            p += z
        e = {"cpu": hex(cpu), "uuid": uuid, "filesize": len(s)}
        if sig is None or s[sig[0]:sig[0] + 4] != b"\xfa\xde\x0c\xc0": out.append({**e, "error": "no embedded signature"}); continue
        sb = s[sig[0]:sig[0] + sig[1]]; n = u32(sb, 8); ents = [struct.unpack_from(">2I", sb, 12 + 8 * i) for i in range(n)]
        cd = sb[dict(ents)[0]:]; cd = cd[:u32(cd, 4)]; pg = cd[39]
        out.append({**e, "ident": cd[u32(cd, 20):cd.index(b"\0", u32(cd, 20))].decode(), "flags": hex(u32(cd, 12)), "nspecial": u32(cd, 24), "ncode": u32(cd, 28), "pagesize": 1 << pg if pg else 0,
                    "codelimit": u32(cd, 32), "hash": cd[37], "cdlen": len(cd), "slots": sorted(t for t, _ in ents), "sblen": u32(sb, 4), "datasize": sig[1]})
    return out


def run(*a, **k):
    r = subprocess.run([str(x) for x in a], capture_output=True, text=True, **k)
    if r.returncode: raise SystemExit(f"slot_fixture: {' '.join(map(str, a))}\n{r.stdout}{r.stderr}")
    return r


def pack(src, zpath):
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for d, ds, fs in sorted(os.walk(src)):
            ds.sort()
            for f in sorted(fs):
                p = os.path.join(d, f); i = zipfile.ZipInfo(os.path.relpath(p, src), (2026, 1, 1, 0, 0, 0)); i.external_attr = (os.stat(p).st_mode & 0o777) << 16
                z.writestr(i, open(p, "rb").read(), zipfile.ZIP_DEFLATED)


def unpack(zpath, dst):
    with zipfile.ZipFile(zpath) as z:
        for i in z.infolist(): z.extract(i, dst); os.chmod(os.path.join(dst, i.filename), (i.external_attr >> 16) or 0o644)


def build(llvm, out):
    os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="slot-", dir=out) as w:
        os.mkdir(f"{w}/fx")
        for name, (tr, arch, plat, v, extra, big) in FIXTURES.items():
            s = f"{w}/{name}.s"; open(s, "w").write("\t.text\n\t.globl _fx\n_fx:\n\tret\n" + ("\t.data\n\t.fill 70000,1,0xab\n" if big else ""))
            run(f"{llvm}/clang", "-target", tr, "-c", s, "-o", s + ".o")
            run(f"{llvm}/ld64.lld", "-arch", arch, "-platform_version", plat, v, v, "-o", f"{w}/fx/{name}", s + ".o", "-undefined", "dynamic_lookup", *(extra or ["-e", "_fx"])); os.chmod(f"{w}/fx/{name}", 0o755)
        import plistlib
        plistlib.dump(ENT, open(f"{w}/fx/ent.plist", "wb")); plistlib.dump(CONS, open(f"{w}/fx/cons.plist", "wb"))
        pack(f"{w}/fx", f"{out}/fixtures.zip")


def prepare(zpath, w):
    """Unpack fixtures into W/fx and make W/<case dir>/<file name> for every case; returns {case: path}."""
    unpack(zpath, f"{w}/fx"); paths = {}
    for i, (case, (fx, name, _)) in enumerate(CASES.items()):
        os.makedirs(f"{w}/c{i}"); shutil.copy(f"{w}/fx/{fx}", f"{w}/c{i}/{name}"); paths[case] = f"{w}/c{i}/{name}"
    return paths


def args_for(w, args): return [f"{w}/fx/{a}" if a in ("ent.plist", "cons.plist") else a for a in args]


def sign(out):
    exe = os.environ.get("INIX_RCODESIGN") or sys.exit("slot_fixture: INIX_RCODESIGN is not set")
    with tempfile.TemporaryDirectory(prefix="slot-", dir=out) as w:
        paths = prepare(f"{out}/fixtures.zip", w)
        for case, (_, _, a) in CASES.items():
            run(sys.executable, "-I", STANDIN, "--force", "--sign", "-", "--timestamp=none", *args_for(w, a), paths[case], env={**os.environ, "INIX_RCODESIGN": exe})
        os.makedirs(f"{w}/out"); unpack(SEAL, f"{w}/out/seal")
        for n in NESTED: run(sys.executable, "-I", STANDIN, "--force", "--sign", "-", "--timestamp=none", f"{w}/out/seal/App.app/{n}".rstrip("/"), env={**os.environ, "INIX_RCODESIGN": exe})
        for i, case in enumerate(CASES): os.makedirs(f"{w}/out/c{i}"); shutil.copy(paths[case], f"{w}/out/c{i}/{os.path.basename(paths[case])}")
        pack(f"{w}/out", f"{out}/standin.zip")


def vm(art):
    """macOS: print `APPLE case json`, `STANDIN case json` (+ Apple's verdict and its `-dv` lines) per case."""
    with tempfile.TemporaryDirectory() as w:
        paths = prepare(f"{art}/fixtures.zip", w)
        print(subprocess.run(["sw_vers"], capture_output=True, text=True).stdout)
        for case, (_, _, a) in CASES.items():
            r = subprocess.run(["codesign", "--force", "--sign", "-", *args_for(w, a), paths[case]], capture_output=True, text=True)
            v = subprocess.run(["codesign", "-dv", paths[case]], capture_output=True, text=True)
            ver = subprocess.run(["codesign", "--verify", "--strict", "-vv", paths[case]], capture_output=True, text=True)
            print(f"APPLE {case} rc={r.returncode} verify={ver.returncode} err={r.stderr.strip()[:200]!r} dv={' | '.join(l for l in v.stderr.splitlines() if l.startswith(('Identifier', 'CodeDirectory', 'Format')))!r}")
            if r.returncode == 0: print(f"APPLE-SUMMARY {case} {json.dumps(summary(paths[case]))}")
        ap = f"{w}/seal"; unpack(SEAL, ap)
        for n in NESTED: subprocess.run(["codesign", "--force", "--sign", "-", f"{ap}/App.app/{n}".rstrip("/")], capture_output=True, text=True)
        for c, f in SEAL_FILES.items(): print(f"APPLE-SUMMARY {c} {json.dumps(summary(f'{ap}/{f}'))}")
        if os.path.exists(f"{art}/standin.zip"):
            sd = f"{w}/standin"; unpack(f"{art}/standin.zip", sd)
            for c, f in SEAL_FILES.items(): print(f"STANDIN-SUMMARY {c} {json.dumps(summary(f'{sd}/seal/{f}'))}")
            v = subprocess.run(["codesign", "--verify", "--deep", "--strict", "-vv", f"{sd}/seal/App.app"], capture_output=True, text=True)
            print(f"STANDIN seal verify={v.returncode} err={v.stderr.strip()[:300]!r}")
            t = f"{w}/tamper"; shutil.copytree(f"{sd}/seal", t, symlinks=True); open(f"{t}/App.app/Frameworks/libswiftCore.dylib", "ab").write(b"x")
            v = subprocess.run(["codesign", "--verify", "--deep", "--strict", f"{t}/App.app"], capture_output=True, text=True); print(f"STANDIN seal-tamper verify={v.returncode} err={v.stderr.strip()[:200]!r}")
            for i, case in enumerate(CASES):
                p = f"{sd}/c{i}/{os.path.basename(paths[case])}"
                ver = subprocess.run(["codesign", "--verify", "--strict", "-vv", p], capture_output=True, text=True)
                v = subprocess.run(["codesign", "-dv", p], capture_output=True, text=True)
                print(f"STANDIN {case} verify={ver.returncode} err={ver.stderr.strip()[:200]!r} dv={' | '.join(l for l in v.stderr.splitlines() if l.startswith(('Identifier', 'CodeDirectory', 'Format')))!r}")
                print(f"STANDIN-SUMMARY {case} {json.dumps(summary(p))}")


def compare(text):
    """Log of `vm` -> {"differences": [...], "verify": {...}}: what differs between Apple and the stand-in per case, per compared field and slice."""
    got = {k: {} for k in ("APPLE", "STANDIN")}
    for m in re.finditer(r"^(APPLE|STANDIN)-SUMMARY (\S+) (.*)$", text, re.M): got[m[1]][m[2]] = json.loads(m[3])
    diffs = []
    for case in [*CASES, *SEAL_FILES]:
        a, s = got["APPLE"].get(case), got["STANDIN"].get(case)
        if a is None or s is None: diffs.append(f"{case}: no {'Apple' if a is None else 'stand-in'} summary"); continue
        for i, (x, y) in enumerate(zip(a, s)):
            for f in COMPARED:
                if x.get(f) != y.get(f): diffs.append(f"{case}[{i}] {f}: Apple {x.get(f)}, stand-in {y.get(f)}")
    bad = [(c, v) for c, v in re.findall(r"^STANDIN (\S+) verify=(\d+)", text, re.M) if (v != "0") != (c == "seal-tamper")]  # the tampered tree must fail, everything else must verify
    return {"cases": len(CASES) + len(SEAL_FILES), "differences": diffs, "standin_verify_failures": [c for c, _ in bad]}


def self_test():
    with tempfile.TemporaryDirectory() as w:
        # a hand-made Mach-O with a one-page signature: the summary reads every field back
        cd = bytearray(88 + 8 + 32); struct.pack_into(">IIIIIIIII", cd, 0, 0xfade0c02, len(cd), 0x20400, 2, 88 + 8, 88, 0, 1, 100)
        cd[36], cd[37], cd[39] = 32, 2, 14; cd[88:96] = b"abc\0\0\0\0\0"
        sb = struct.pack(">3I", 0xfade0cc0, 20 + len(cd), 1) + struct.pack(">2I", 0, 20) + bytes(cd)
        lc = struct.pack("<2I2I", 0x1d, 16, 100, len(sb)); uu = struct.pack("<2I", 0x1b, 24) + bytes(range(16))
        s = struct.pack("<8I", 0xfeedfacf, 0x100000C, 0, 2, 2, len(lc) + len(uu), 0, 0) + uu + lc; s += bytes(100 - len(s)) + sb
        open(f"{w}/m", "wb").write(s); r = summary(f"{w}/m")[0]
        assert (r["ident"], r["pagesize"], r["ncode"], r["nspecial"], r["slots"], r["uuid"]) == ("abc", 16384, 1, 0, [0], bytes(range(16)).hex()), r
    ok = "".join(f"{k}-SUMMARY {c} {json.dumps([{'ident': 'x', 'pagesize': 16384 if k == 'APPLE' else 4096}])}\n" for k in ("APPLE", "STANDIN") for c in [*CASES, *SEAL_FILES])
    r = compare(ok); assert len(r["differences"]) == len(CASES) + len(SEAL_FILES) and "pagesize: Apple 16384, stand-in 4096" in r["differences"][0], r
    assert compare("")["differences"][0].endswith("no Apple summary")
    assert compare(ok + "STANDIN seal verify=1 err=''\nSTANDIN seal-tamper verify=0\n")["standin_verify_failures"] == ["seal", "seal-tamper"]
    assert compare(ok + "STANDIN seal verify=0\nSTANDIN seal-tamper verify=1\n")["standin_verify_failures"] == []
    print("slot_fixture self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]; arg = lambda n: a[a.index(n) + 1]
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["build"]: build(arg("--llvm"), arg("--out"))
    elif a[:1] == ["sign"]: sign(arg("--out"))
    elif a[:1] == ["vm"]: vm(a[1] if len(a) > 1 else os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-398"))
    elif a[:1] == ["compare"]: print(json.dumps(compare(open(a[1]).read()), indent=1))
    elif a[:1] == ["summary"]: print(json.dumps(summary(a[1]), indent=1))
    else: sys.exit(__doc__)
