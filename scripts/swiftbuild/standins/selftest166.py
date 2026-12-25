#!/usr/bin/env python3 -I
"""Offline self-test of the codesign stand-in options (3.INIX-166, 3.INIX-187, 3.INIX-188, 3.INIX-221, 3.INIX-222). Fixture Mach-O files built here, no SDK.

  python3 -I scripts/swiftbuild/standins/selftest166.py
Always: argument mapping against a recording fake rcodesign, loud failures, and codesign_assert.py against canned print-signature-info text.
With INIX_RCODESIGN set (rcodesign 0.29.0): the stand-in signs a fixture app nested code first and the assertions read the real signatures. Scratch under $INIX_TEST_TMPDIR.
"""
import os, plistlib, shutil, struct, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from codesign_assert import check
from codesign import blobs
CS = os.path.join(HERE, "codesign.py"); AS = os.path.join(HERE, "codesign_assert.py")
T = tempfile.mkdtemp(prefix="inix166-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
fails = []


def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: fails.append(msg)


def macho():
    """arm64 executable with __TEXT (one section) and __LINKEDIT, the least rcodesign 0.29.0 will sign."""
    seg = lambda n, va, fo, fs, sec=b"": struct.pack("<2I16s4Q4I", 0x19, 72 + len(sec), n, va, 0x4000, fo, fs, 7 if n == b"__TEXT" else 1, 5 if n == b"__TEXT" else 1, len(sec) // 80, 0) + sec
    sec = struct.pack("<16s16s2Q8I", b"__text", b"__TEXT", 0x3000, 4, 0x3000, 2, 0, 0, 0x80000400, 0, 0, 0)
    body = seg(b"__TEXT", 0, 0, 0x4000, sec) + seg(b"__LINKEDIT", 0x4000, 0x4000, 0x100) + struct.pack("<6I", 0x32, 24, 1, 27 << 16, 27 << 16, 0)
    h = struct.pack("<8I", 0xfeedfacf, 0x100000C, 0, 2, 3, len(body), 0, 0) + body
    return h + b"\0" * (0x4100 - len(h))


def with_uuid(m, uuid=bytes(range(1, 17))):
    """macho() plus an LC_UUID at the end of its load commands (there is room: the header page is zero-filled)."""
    d = bytearray(m); ncmds, size = struct.unpack_from("<2I", d, 16); struct.pack_into("<2I", d, 16, ncmds + 1, size + 24)
    d[32 + size:32 + size + 24] = struct.pack("<2I", 0x1b, 24) + uuid
    return bytes(d)


def cdinfo(rc, path):
    """Signed arm64 / x86_64 thin file -> (identifier, page size, code slots, code limit) of its primary CodeDirectory, read from rcodesign's raw signature."""
    cd = blobs(subprocess.run([rc, "extract", "signature-raw", path], capture_output=True).stdout)[0]
    u = lambda o: struct.unpack_from(">I", cd, o)[0]
    return cd[u(20):cd.index(b"\0", u(20))].decode(), 1 << cd[39], u(28), u(32)


def bundle(root, name, bid):
    os.makedirs(f"{root}/Contents/MacOS")
    open(f"{root}/Contents/MacOS/{name}", "wb").write(macho()); os.chmod(f"{root}/Contents/MacOS/{name}", 0o755)
    plistlib.dump({"CFBundleIdentifier": bid, "CFBundleExecutable": name, "CFBundleName": name, "CFBundleVersion": "1"}, open(f"{root}/Contents/Info.plist", "wb"))


def ents(name, d):
    p = f"{T}/{name}.entitlements"; plistlib.dump(d, open(p, "wb")); return p


def cs(*a, rc=None):
    return subprocess.run([sys.executable, "-I", CS, *a], capture_output=True, text=True, env={**os.environ, "INIX_RCODESIGN": rc or FAKE})


FAKE = f"{T}/fake"
open(FAKE, "w").write(f'#!/bin/sh\necho "$@" > {T}/args\n'); os.chmod(FAKE, 0o755)
last = lambda: open(f"{T}/args").read().strip()
try:
    E = ents("E", {"com.apple.security.app-sandbox": True}); F = f"{T}/file"; open(F, "w").write("x"); D = f"{T}/D.app"; bundle(D, "D", "t.d")
    full = ["--force", "--sign", "-", "--timestamp=none", "--generate-entitlement-der", "--options", "runtime", "--entitlements", E, "--identifier", "t.f"]
    r = cs(*full, F); expect(r.returncode == 0 and last() == f"sign --code-signature-flags runtime -e {E} --binary-identifier t.f {F}", f"file: all options map to rcodesign flags ({last()})")
    r = cs("-f", "-s", "-", "-o", "runtime", F); expect(r.returncode == 0 and last() == f"sign --code-signature-flags runtime {F}", "short -o runtime maps too")
    r = cs("-s", "-", F); expect(r.returncode == 0 and last() == f"sign {F}", "no --options: no flags passed")
    r = cs("-s", "-", "--entitlements", E, D); expect(last() == f"sign -e {E} --exclude ** {D}", f"bundle: shallow, nested signatures stay ({last()})")
    r = cs("-s", "-", "--deep", D); expect(last() == f"sign {D}", "bundle with --deep recurses")
    r = cs("-s", "-", "-i", "t.d", D); expect(r.returncode == 0, "bundle identifier equal to CFBundleIdentifier passes")
    LC = f"{T}/lc.plist"; plistlib.dump({"signing-identifier": "x", "is-init-proc": True}, open(LC, "wb"), fmt=plistlib.FMT_BINARY)
    LU = f"{T}/lu.plist"; plistlib.dump({"no-such-key": True}, open(LU, "wb"))
    for label, args, want in (("unknown option", ["--frobnicate", F], "unsupported option --frobnicate"), ("--options bogus", ["--options=bogus", F], "unsupported --options value ['bogus']"),
                              ("--keychain", ["--keychain", "k.keychain", F], "unsupported option --keychain"),
                              ("--generate-pre-encrypt-hashes", ["--generate-pre-encrypt-hashes", F], "unsupported option --generate-pre-encrypt-hashes"), ("bare --timestamp", ["--timestamp", F], "unsupported option --timestamp"),
                              ("requirement clause outside the subset", ["-r", "=designated => platform = 1", F], "not in the supported subset"),
                              ("requirement text file", ["--requirements", F, F], "not in the supported subset"), ("requirement syntax", ["-r", '=identifier "a" and', F], "requirement: unexpected"),
                              ("requirement file missing", ["-r", f"{T}/nope", F], "requirement file not found"), ("constraint not a plist", ["--launch-constraint-self", F, F], "not a readable property list"),
                              ("constraint missing", ["--library-constraint", f"{T}/nope", F], "not a readable property list"),
                              ("constraint unknown key", ["--launch-constraint-self", LU, F], "Unknown Key, Context: no-such-key"), ("library constraint with a launch-only key", ["--library-constraint", LC, F], "Key not supported for the specified category, Context: is-init-proc"), ("--deep with constraint", ["--deep", "--library-constraint", F, D], "--deep with --entitlements"), ("bare --preserve-metadata", ["--preserve-metadata", F], "unsupported option --preserve-metadata"),
                              ("--preserve-metadata item", ["--preserve-metadata=identifier,runtime", F], "unsupported --preserve-metadata item ['runtime']"), ("empty --preserve-metadata", ["--preserve-metadata=", F], "empty --preserve-metadata list"),
                              ("--deep with entitlements", ["--deep", "--entitlements", E, D], "--deep with --entitlements"), ("--deep with preserve", ["--deep", "--preserve-metadata=flags", D], "--deep with --entitlements"),
                              ("--deep with options", ["--deep", "-o", "runtime", D], "--deep with --entitlements"),
                              ("missing entitlements file", ["--entitlements", f"{T}/nope.plist", F], "entitlements file not found"), ("bundle identifier mismatch", ["-i", "other", D], "differs from CFBundleIdentifier"),
                              ("--timestamp=server", ["--timestamp=http://x", F], "unsupported option"), ("real identity", ["-s", "Developer ID", F], "only the ad-hoc identity")):
        r = cs(*(["-s", "-"] + args if "-s" not in args else args)); expect(r.returncode != 0 and want in r.stderr, f"{label} fails loudly ({r.stderr.strip()[:80]})")
    r = cs("--force", "--sign", "-", "--verbose", F); expect(r.returncode == 0 and last() == f"sign {F}", "swift-stdlib-tool call `--force --sign - --verbose PATH` signs")
    r = cs("-v", "-s", "-", F); expect(r.returncode == 0 and last() == f"sign {F}", "-v is accepted")
    LL = f"{T}/ll.plist"; plistlib.dump({"signing-identifier": "x"}, open(LL, "wb"))  # is-init-proc is a launch-only key (3.INIX-300)
    r = cs("-s", "-", "--launch-constraint-self", LC, "--launch-constraint-parent", LC, "--launch-constraint-responsible", LC, "--library-constraint", LL, F)
    got = last().split(); expect(r.returncode == 0 and [x for x in got if x.startswith("--")] == ["--launch-constraints-self-file", "--launch-constraints-parent-file", "--launch-constraints-responsible-file", "--library-constraints-file"], f"constraints map to rcodesign's file options ({last()[:90]})")
    # 3.INIX-404: developer-mode and the array operators reach rcodesign; what Apple refuses stays refused
    for label, plist, ok in (("developer-mode", {"developer-mode": True}, True), ("developer-mode 2", {"developer-mode": 2}, False), ("developer-mode string", {"developer-mode": "yes"}, False),
                             ("$or-array of $and tuples", {"$or-array": [["$and", {"apple-internal": True}], ["$and", {"signing-identifier": "x"}]]}, True), ("empty $or-array", {"$or-array": []}, True),
                             ("$or-array of dicts", {"$or-array": [{"signing-identifier": "x"}]}, False), ("$or-array in $optional", {"$optional": {"$or-array": []}}, False),
                             ("four nested arrays", {"$or-array": [["$and", {"$or-array": [["$and", {"$or-array": [["$and", {"$or-array": [["$and", {"signing-identifier": "x"}]]}]]}]]}]]}, False)):
        pf = f"{T}/arr.plist"; plistlib.dump(plist, open(pf, "wb")); r = cs("-s", "-", "--launch-constraint-self", pf, F)
        expect((r.returncode == 0) == ok and (ok or "Apple's constraint validation refuses it" in r.stderr), f"constraint {label}: {'accepted' if ok else 'refused'} ({r.stderr.strip()[-90:]})")
    r = cs("-s", "-", "-r", "=designated => identifier \"t.f\" and anchor apple", F); expect(r.returncode == 0 and last().startswith("sign --code-requirements-file "), "requirement text compiles and maps to --code-requirements-file")
    from reqtext import compile_requirement as creq
    expect(creq("anchor apple generic") == struct.pack(">4I", 0xfade0c00, 16, 1, 15) and creq("=designated => identifier \"t.f\"") == struct.pack(">5I", 0xfade0c00, 24, 1, 2, 3) + b"t.f\0", "reqtext: known encodings (anchor apple generic, identifier)")
    expect(creq("identifier t.f or !anchor apple") == creq("(identifier \"t.f\") or (!(anchor apple))") and creq("true and false or true")[12:16] == struct.pack(">I", 7), "reqtext: bare words, parentheses and precedence (and binds tighter than or)")
    src = open(os.path.join(HERE, "..", "make_developer_dir.py")).read()
    expect(all(f'"{m}.py"' in src for m in ("cdflags", "cmsresign", "reqtext", "constraints")), "make_developer_dir.py installs the modules codesign.py imports (cdflags, reqtext, constraints)")
    allopts = "expires hard host kill library runtime".split()
    r = cs("-s", "-", "--options", "host,hard,kill,expires,library,runtime,adhoc", F); expect(r.returncode == 0 and last() == "sign " + " ".join(f"--code-signature-flags {x}" for x in allopts) + f" {F}", f"every Apple option maps to its own flag ({last()})")
    r = cs("-s", "-", "-o", "kill", "-o", "hard,kill", F); expect(last() == f"sign --code-signature-flags hard --code-signature-flags kill {F}", "repeated -o merges, duplicates once")
    csreq = lambda blob: (open(f"{T}/req.bin", "wb").write(blob), f"{T}/req.bin")[1]
    one = struct.pack(">5I", 0xfade0c00, 24, 1, 2, 3) + b"t.f\0"; rset = struct.pack(">5I", 0xfade0c01, 44, 1, 3, 20) + one
    for label, blob in (("single", one), ("set", rset)):
        r = cs("-s", "-", "-r", csreq(blob), F); expect(r.returncode == 0 and last().startswith("sign --code-requirements-file ") and last().endswith(" " + F), f"compiled requirement ({label}) maps to --code-requirements-file")
    r = cs("-s", "-", "-r", csreq(struct.pack(">3I", 0xfade0c01, 12, 0)), F); expect(r.returncode != 0 and "without a designated entry" in r.stderr, "requirement set without designated entry fails")
    r = cs("-s", "-", "--preserve-metadata=identifier,entitlements,flags", F); expect(r.returncode == 0 and last() == f"sign {F}", "preserve-metadata on an unsigned file keeps nothing")
    # assertion parser on canned print-signature-info text
    info = lambda fl, slots="slot: Entitlements (5)\nslot: DER Entitlements (7)", plain="<key>k</key>", der="<key>k</key>": (
        f"{slots}\n        flags: CodeSignatureFlags({fl})\n        entitlements_plist:\n        - '{plain}'\n        entitlements_der_plist:\n        - '{der}'\n        cms: null\n")
    expect(check(info("ADHOC | RUNTIME"), {"k": 1}) == [], "assertion: runtime, entitlements and DER pass")
    expect(any("RUNTIME" in b for b in check(info("ADHOC"), {"k": 1})), "assertion: a signature without runtime is rejected")
    expect(any("DER" in b for b in check(info("ADHOC | RUNTIME", slots="slot: Entitlements (5)"), {"k": 1})), "assertion: missing DER blob is rejected")
    expect(any("keys" in b for b in check(info("ADHOC | RUNTIME", plain="<key>other</key>"), {"k": 1})), "assertion: another bundle's entitlements are rejected")
    expect(check(info("ADHOC | RUNTIME", slots="slot: CodeDirectory (0)"), None) == [], "assertion: none expected, none present")

    expect(check(info("ADHOC | FORCE_KILL | LIBRARY_VALIDATION"), {"k": 1}, flags={"kill", "library"}) == [], "assertion: exact flag set passes")
    expect(any("!= ADHOC" in b for b in check(info("ADHOC | FORCE_KILL"), {"k": 1}, flags={"hard"})), "assertion: the wrong flag is rejected")
    expect(any("!= ADHOC" in b for b in check(info("ADHOC | RUNTIME"), {"k": 1}, flags=set())), "assertion: an extra flag is rejected")
    expect(check(info("ADHOC"), {"k": 1}, flags=set()) == [], "assertion: no option, flags none")
    dr = info("ADHOC") + "        code_requirements:\n        - 'designated(3): 0: identifier \"t.g\";'\n"
    expect(check(dr, {"k": 1}, False, requirement='identifier "t.g";') == [] and any("designated" in b for b in check(info("ADHOC"), {"k": 1}, False, requirement="x")), "assertion: designated requirement text")

    RC = os.environ.get("INIX_RCODESIGN")
    if RC:
        A = f"{T}/A.app"; bundle(A, "A", "t.a"); bundle(f"{A}/Contents/XPCServices/X.xpc", "X", "t.a.x"); bundle(f"{A}/Contents/Library/LoginItems/L.app", "L", "t.a.l")
        os.makedirs(f"{A}/Contents/Helpers"); open(f"{A}/Contents/Helpers/tool", "wb").write(macho()); os.chmod(f"{A}/Contents/Helpers/tool", 0o755)
        ea, ex, el, et = (ents(n, {f"com.apple.security.{n}": True, "com.apple.security.app-sandbox": True}) for n in ("app", "xpc", "login", "tool"))
        base = ["--force", "--sign", "-", "--timestamp=none", "--generate-entitlement-der", "--options", "runtime"]
        steps = [(f"{A}/Contents/XPCServices/X.xpc", ex, "t.a.x"), (f"{A}/Contents/Library/LoginItems/L.app", el, "t.a.l"), (f"{A}/Contents/Helpers/tool", et, "t.tool"), (A, ea, "t.a")]
        for p, e, i in steps:
            r = cs(*base, "--entitlements", e, "--identifier", i, p, rc=RC); expect(r.returncode == 0, f"real rcodesign: signed {os.path.relpath(p, T)} ({r.stderr.strip()[-60:]})")
        pairs = [f"{A}/Contents/MacOS/A={ea}", f"{A}/Contents/XPCServices/X.xpc/Contents/MacOS/X={ex}", f"{A}/Contents/Library/LoginItems/L.app/Contents/MacOS/L={el}", f"{A}/Contents/Helpers/tool={et}"]
        r = subprocess.run([sys.executable, "-I", AS, "--rcodesign", RC, *pairs], capture_output=True, text=True)
        expect(r.returncode == 0 and r.stdout.count("ok ") == 4, "real signatures: runtime, own entitlements and DER on app and each nested code")
        r = subprocess.run([sys.executable, "-I", AS, "--rcodesign", RC, f"{A}/Contents/Helpers/tool={ea}"], capture_output=True, text=True)
        expect(r.returncode == 1 and "entitlements keys" in r.stdout, "real signatures: nested code with the app's entitlements expected is rejected")
        N = f"{T}/N.app"; bundle(N, "N", "t.n"); cs(*[x for x in base if x not in ("--options", "runtime")], N, rc=RC)
        r = subprocess.run([sys.executable, "-I", AS, "--rcodesign", RC, f"{N}/Contents/MacOS/N=none"], capture_output=True, text=True)
        expect(r.returncode == 1 and "lack RUNTIME" in r.stdout, "real signatures: a bundle signed without --options runtime is rejected")
        def asrt(p, *a, e="none"):
            return subprocess.run([sys.executable, "-I", AS, "--rcodesign", RC, *a, f"{p}={e}"], capture_output=True, text=True)
        for x in allopts + ["adhoc"]:  # each Apple option alone, written and read back
            g = f"{T}/g-{x}"; open(g, "wb").write(macho()); os.chmod(g, 0o755)
            r = cs("-s", "-", "--options", x, g, rc=RC); a = asrt(g, "--flags", "none" if x == "adhoc" else x)
            expect(r.returncode == 0 and a.returncode == 0, f"real signature: --options {x} gives exactly that flag ({a.stdout.strip()[-70:]})")
        g = f"{T}/g-all"; open(g, "wb").write(macho()); cs("-s", "-", "--options", "host,hard,kill,expires,library,runtime", g, rc=RC)
        a = asrt(g, "--flags", "host,hard,kill,expires,library,runtime"); expect(a.returncode == 0, f"real signature: all six flags together ({a.stdout.strip()[-70:]})")
        a = asrt(g, "--flags", "kill"); expect(a.returncode == 1, "real signature: a different expected flag set is rejected")
        g = f"{T}/g-req"; open(g, "wb").write(macho()); r = cs("-s", "-", "-r", csreq(rset), "-i", "t.f", g, rc=RC)
        a = asrt(g, "--requirement", 'identifier "t.f";', "--no-runtime-ok"); expect(r.returncode == 0 and a.returncode == 0, f"real signature: compiled requirement set stored as designated ({a.stdout.strip()[-70:]})")
        # --preserve-metadata, the way Swift Build's re-sign task calls it: nothing but the preserve list
        g = f"{T}/g-pm"; open(g, "wb").write(macho()); eg = ents("g", {"com.apple.security.g": True})
        cs("-s", "-", "--options", "runtime,library", "--entitlements", eg, "-i", "t.pm", g, rc=RC)
        r = cs("-f", "-s", "-", "--preserve-metadata=identifier,entitlements,flags", "--timestamp=none", "--generate-entitlement-der", g, rc=RC); a = asrt(g, "--flags", "runtime,library", e=eg)
        info_g = subprocess.run([RC, "print-signature-info", g], capture_output=True, text=True).stdout
        expect(r.returncode == 0 and a.returncode == 0 and "identifier: t.pm" in info_g, f"real re-sign keeps identifier, entitlements and flags ({a.stdout.strip()[-60:]})")
        cs("-f", "-s", "-", "--entitlements", eg, "-o", "kill", "--preserve-metadata=identifier,entitlements,flags", g, rc=RC); a = asrt(g, "--flags", "kill", e=eg)
        expect(a.returncode == 0, "real re-sign: an explicit --options overrides the preserved flags")
        gr = f"{T}/g-pmreq"; open(gr, "wb").write(macho()); cs("-s", "-", "-r", csreq(one), gr, rc=RC)
        cs("-f", "-s", "-", "--preserve-metadata=requirements", gr, rc=RC); a = asrt(gr, "--requirement", 'identifier "t.f";', "--no-runtime-ok"); expect(a.returncode == 0, "real re-sign keeps the designated requirement")
        # re-signing a signed file starts from nothing, as codesign --force does, or fails where rcodesign would keep stale values
        g = f"{T}/g-re"; open(g, "wb").write(macho()); cs("-s", "-", "-o", "runtime,kill", "--entitlements", eg, "-i", "t.old", g, rc=RC)
        r = cs("-f", "-s", "-", "-o", "hard", g, rc=RC); expect(r.returncode != 0 and "keep them" in r.stderr and "entitlements" in r.stderr, "re-sign without --entitlements fails when the old signature has entitlements")
        r = cs("-f", "-s", "-", "-o", "hard", "--entitlements", eg, g, rc=RC); a = asrt(g, "--flags", "hard", e=eg)
        expect(r.returncode == 0 and a.returncode == 0 and "identifier: g-re" in subprocess.run([RC, "print-signature-info", g], capture_output=True, text=True).stdout, "re-sign with explicit options and entitlements replaces flags and takes the file name as identifier")
        g = f"{T}/g-re2"; open(g, "wb").write(macho()); cs("-s", "-", "-o", "kill", g, rc=RC)
        r = cs("-f", "-s", "-", g, rc=RC); expect(r.returncode != 0 and "flags ['kill']" in r.stderr, "re-sign without --options fails when the old signature has flags")
        r = cs("-f", "-s", "-", "-o", "runtime", g, rc=RC); a = asrt(g, "--flags", "runtime"); expect(r.returncode == 0 and a.returncode == 0, "re-sign with --options replaces the old flags")
        g = f"{T}/g-ls"; open(g, "wb").write(macho()); cs("-s", "-", g, rc=RC)  # LINKER_SIGNED is not inherited, so it is not checked
        r = cs("-f", "-s", "-", "--verbose", g, rc=RC); a = asrt(g, "--flags", "none"); expect(r.returncode == 0 and a.returncode == 0, "re-sign of an ad hoc file without options passes")
        # bundle re-sign: flags and entitlements come from the main executable, the identifier from Info.plist
        B = f"{T}/B.app"; bundle(B, "B", "t.b"); eb = ents("b", {"com.apple.security.b": True})
        cs("-s", "-", "--options", "library", "--entitlements", eb, B, rc=RC)
        r = cs("-f", "-s", "-", "--preserve-metadata=identifier,entitlements,flags", B, rc=RC); a = asrt(f"{B}/Contents/MacOS/B", "--flags", "library", e=eb)
        expect(r.returncode == 0 and a.returncode == 0, f"real bundle re-sign keeps flags and entitlements ({a.stdout.strip()[-60:]})")
        # --deep alone: nested bundles are signed too, without flags
        P = f"{T}/P.app"; bundle(P, "P", "t.p"); bundle(f"{P}/Contents/XPCServices/Q.xpc", "Q", "t.p.q")
        r = cs("-s", "-", "--deep", P, rc=RC); a = asrt(f"{P}/Contents/XPCServices/Q.xpc/Contents/MacOS/Q", "--flags", "none")
        expect(r.returncode == 0 and a.returncode == 0, f"real --deep signs nested code ({a.stdout.strip()[-60:]})")
        # 3.INIX-221: restrict and linker-signed, written by cdflags after rcodesign signs
        for x, want in (("restrict", "restrict"), ("linker-signed", "linker-signed"), ("restrict,library", "restrict,library")):
            g = f"{T}/g-{x}"; open(g, "wb").write(macho()); os.chmod(g, 0o755)
            r = cs("-s", "-", "--options", x, g, rc=RC); a = asrt(g, "--flags", want)
            expect(r.returncode == 0 and a.returncode == 0, f"real signature: --options {x} gives exactly that flag set ({a.stdout.strip()[-70:]})")
        expect(asrt(g, "--flags", "library").returncode == 1, "real signature: restrict is not mistaken for another flag set")
        g = f"{T}/g-rs"; open(g, "wb").write(macho()); cs("-s", "-", "-o", "restrict,runtime", "--entitlements", eg, "-i", "t.rs", g, rc=RC)
        r = cs("-f", "-s", "-", "--preserve-metadata=identifier,entitlements,flags", g, rc=RC); a = asrt(g, "--flags", "restrict,runtime", e=eg)
        expect(r.returncode == 0 and a.returncode == 0, f"real re-sign preserves restrict ({a.stdout.strip()[-60:]})")
        r = cs("-f", "-s", "-", "--entitlements", eg, "-i", "t.rs", g, rc=RC); expect(r.returncode != 0 and "restrict" in r.stderr, "re-sign without --options fails when the old signature has restrict")
        g = f"{T}/g-ls2"; open(g, "wb").write(macho()); cs("-s", "-", "-o", "linker-signed", g, rc=RC)
        r = cs("-f", "-s", "-", "--preserve-metadata=flags", g, rc=RC); a = asrt(g, "--flags", "linker-signed")
        expect(r.returncode == 0 and a.returncode == 0, "real re-sign preserves linker-signed through --preserve-metadata=flags")
        R2 = f"{T}/R.app"; bundle(R2, "R", "t.r"); r = cs("-s", "-", "-o", "restrict,runtime", R2, rc=RC); a = asrt(f"{R2}/Contents/MacOS/R", "--flags", "restrict,runtime")
        expect(r.returncode == 0 and a.returncode == 0, "real bundle: restrict lands on the main executable")
        fat = f"{T}/fat"; m1 = macho(); m2 = bytearray(m1); struct.pack_into("<I", m2, 4, 0x1000007); m2 = bytes(m2)
        open(fat, "wb").write(struct.pack(">2I", 0xcafebabe, 2) + struct.pack(">5I", 0x100000C, 0, 0x4000, len(m1), 14) + struct.pack(">5I", 0x1000007, 3, 0xC000, len(m2), 14) + b"\0" * (0x4000 - 48) + m1 + b"\0" * (0x8000 - len(m1)) + m2)
        r = cs("-s", "-", "-o", "restrict", fat, rc=RC); fi = subprocess.run([RC, "print-signature-info", fat], capture_output=True, text=True).stdout
        expect(r.returncode == 0 and fi.count("RESTRICT") == 2, f"real universal file: restrict set on both slices ({r.stderr.strip()[-60:]})")
        # fat MH_BUNDLE plug-in with entitlements: rcodesign repacks the slices (here the second moves from 0x10000 to 0xC000), and the stand-in must still put MH_BUNDLE back and set restrict (found by the macOS lab)
        fb = f"{T}/fatb"; b1 = bytearray(macho()); b2 = bytearray(macho()); struct.pack_into("<I", b2, 4, 0x1000007)
        for x in (b1, b2): struct.pack_into("<I", x, 12, 8)
        open(fb, "wb").write(struct.pack(">2I", 0xcafebabe, 2) + struct.pack(">5I", 0x1000007, 3, 0x4000, len(b2), 14) + struct.pack(">5I", 0x100000C, 0, 0x10000, len(b1), 16) + b"\0" * (0x4000 - 48) + bytes(b2) + b"\0" * (0xC000 - len(b2)) + bytes(b1))
        r = cs("-s", "-", "-o", "restrict", "--entitlements", eg, fb, rc=RC); d = open(fb, "rb").read(); n = struct.unpack(">I", d[4:8])[0]
        ft = [struct.unpack("<I", d[struct.unpack(">I", d[16 + 20 * i:20 + 20 * i])[0] + 12:][:4])[0] for i in range(n)]
        expect(r.returncode == 0 and ft == [8, 8] and subprocess.run([RC, "print-signature-info", fb], capture_output=True, text=True).stdout.count("RESTRICT") == 2, f"real fat MH_BUNDLE: type restored, restrict set ({r.stderr.strip()[-60:]}, {ft})")
        # rcodesign cannot read a 64-bit universal file, so sign two thin slices, wrap them and patch with cdflags directly
        import cdflags
        sl = []
        for n, ct in enumerate((0x100000C, 0x1000007)):
            g = f"{T}/s{n}"; open(g, "wb").write(macho()); cs("-s", "-", g, rc=RC); sl.append(open(g, "rb").read())
        fat64 = f"{T}/fat64"; open(fat64, "wb").write(struct.pack(">2I", 0xcafebabf, 2) + struct.pack(">2I2Q2I", 0x100000C, 0, 0x8000, len(sl[0]), 15, 0) + struct.pack(">2I2Q2I", 0x1000007, 3, 0x10000, len(sl[1]), 15, 0)
                                                + b"\0" * (0x8000 - 72) + sl[0] + b"\0" * (0x8000 - len(sl[0])) + sl[1])
        n = cdflags.set_flags(fat64, cdflags.RESTRICT); d = open(fat64, "rb").read()
        for n2, (off, ln) in enumerate(((0x8000, len(sl[0])), (0x10000, len(sl[1])))): open(f"{T}/o{n2}", "wb").write(d[off:off + ln])
        outs = [subprocess.run([RC, "print-signature-info", f"{T}/o{k}"], capture_output=True, text=True).stdout for k in (0, 1)]
        expect(n == 2 and all("ADHOC | RESTRICT" in o for o in outs), f"64-bit universal file: restrict set on both slices ({n} patched)")
        # 3.INIX-222: launch and library constraints, requirement text
        LX = f"{T}/lx.plist"; plistlib.dump({"signing-identifier": "t.c"}, open(LX, "wb")); LY = f"{T}/ly.plist"; plistlib.dump({"team-identifier": "ABCDE12345"}, open(LY, "wb"), fmt=plistlib.FMT_BINARY)
        g = f"{T}/g-con"; open(g, "wb").write(macho())
        r = cs("-s", "-", "--launch-constraint-self", LX, "--launch-constraint-parent", LY, "--library-constraint", LX, g, rc=RC)
        a = asrt(g, "--no-runtime-ok", "--constraints", f"self={LX},parent={LY},library={LX}"); expect(r.returncode == 0 and a.returncode == 0, f"real signature: self, parent and library constraint slots with their keys ({a.stdout.strip()[-70:]})")
        expect(asrt(g, "--no-runtime-ok", "--constraints", "self,parent").returncode == 1 and asrt(g, "--no-runtime-ok", "--constraints", "none").returncode == 1, "real signature: a wrong constraint slot set is rejected")
        expect(asrt(g, "--no-runtime-ok", "--constraints", f"self={LY},parent={LY},library={LX}").returncode == 1, "real signature: constraint keys of another plist are rejected")
        r = cs("-f", "-s", "-", g, rc=RC); expect(r.returncode != 0 and "already carries constraints" in r.stderr, "re-sign without the constraints fails")
        r = cs("-f", "-s", "-", "--launch-constraint-self", LX, "--launch-constraint-parent", LY, "--library-constraint", LX, g, rc=RC); expect(r.returncode == 0, "re-sign with every constraint again passes")
        g = f"{T}/g-nocon"; open(g, "wb").write(macho()); cs("-s", "-", g, rc=RC); expect(asrt(g, "--no-runtime-ok", "--constraints", "none").returncode == 0, "real signature: no constraint option, no constraint slot")
        for txt, shown in (('=designated => identifier "t.f"', 'identifier "t.f";'), ('=designated => identifier "t.f" and anchor apple', '(identifier "t.f") and (anchor apple);'), ('=anchor apple generic', "anchor apple generic;")):
            g = f"{T}/g-rt"; open(g, "wb").write(macho()); r = cs("-s", "-", "-r", txt, g, rc=RC); a = asrt(g, "--requirement", shown, "--no-runtime-ok")
            expect(r.returncode == 0 and a.returncode == 0, f"real signature: requirement text {txt!r} stored as the designated requirement ({a.stdout.strip()[-60:]})")
        open(f"{T}/req.txt", "w").write('identifier "t.f" or cdhash H"0a0b0c0d0e0f"\n'); g = f"{T}/g-rf"; open(g, "wb").write(macho())
        r = cs("-s", "-", "-r", f"{T}/req.txt", g, rc=RC); expect(r.returncode == 0, f"real signature: requirement text file accepted ({r.stderr.strip()[-60:]})")
        # 3.INIX-398: 16 KiB code pages for arm64, Apple's default identifier of a bare Mach-O (measured on macOS 26.0, scripts/signing/slot_fixture.py)
        import cdflags, hashlib
        u = bytes(range(1, 17)); mu = with_uuid(macho(), u); suffix = (b"UUID" + u).hex()
        for name, want in (("tool", "tool-" + suffix), ("libswiftCore.dylib", "libswiftCore-" + suffix), ("a.b.c", "a.b"), ("com.example.tool", "com.example"), ("x", "x-" + suffix)):
            g = f"{T}/id/{name}"; os.makedirs(f"{T}/id", exist_ok=True); open(g, "wb").write(mu); os.chmod(g, 0o755)
            r = cs("-s", "-", g, rc=RC); got = cdinfo(RC, g)
            expect(r.returncode == 0 and got[0] == want, f"real signature: bare Mach-O {name} gets identifier {want} ({got[0]})")
        # 3.INIX-411: without LC_UUID the suffix is SHA-1(header[:28] + load commands); oracle = Apple's identifiers of docs/research/artifacts/inix-411 (run in docs/research/inix-411-nouuid.md)
        import zipfile
        with zipfile.ZipFile(os.path.join(HERE, "..", "..", "..", "docs", "research", "artifacts", "inix-411", "nouuid.zip")) as z: base = {n: z.read(n) for n in z.namelist()}
        for bn, sfx in (("a", "0564e7e436b3aad3a1b092efbc8d764733618dc3"), ("b", "674fbb50ed69427fa6bf00445796fc9687c3501c"), ("small", "6f159a8505b4308b7e22f08d9e374b0812aa00af"), ("mac", "ad1d0597c222d8468c209b45d6a3a32fd731af35"), ("dylib", "7faee0331f54a2612aa921596b587a9bd91f3794")):
            g = f"{T}/id/nu-{bn}/tool"; os.makedirs(os.path.dirname(g)); open(g, "wb").write(base[bn]); os.chmod(g, 0o755); di = cdflags.default_identifier(g); r = cs("-s", "-", g, rc=RC)
            expect(di == "tool-" + sfx and r.returncode == 0 and cdinfo(RC, g)[0] == "tool-" + sfx, f"real signature: no-LC_UUID Mach-O {bn} gets Apple's identifier tool-{sfx[:8]}... ({cdinfo(RC, g)[0]})")
        g = f"{T}/id/nu-a/a.b.c"; shutil.copy(f"{T}/id/nu-a/tool", g); expect(cdflags.default_identifier(g) == "a.b", "no-LC_UUID: a stem with a dot is the identifier alone, as with LC_UUID")
        g = f"{T}/id/tool"; r = cs("-f", "-s", "-", g, rc=RC); expect(r.returncode == 0 and cdinfo(RC, g)[0] == "tool-" + suffix, "re-signing a signed file starts from the default identifier again")
        g = f"{T}/id/explicit"; open(g, "wb").write(mu); r = cs("-s", "-", "-i", "t.explicit", g, rc=RC); expect(cdinfo(RC, g)[0] == "t.explicit", "an explicit -i is used as given")
        g = f"{T}/id/pm"; open(g, "wb").write(mu); cs("-s", "-", "-i", "t.pm", g, rc=RC); r = cs("-f", "-s", "-", "--preserve-metadata=identifier", g, rc=RC); expect(r.returncode == 0 and cdinfo(RC, g)[0] == "t.pm", "--preserve-metadata=identifier keeps the old identifier")
        g = f"{T}/id/arm"; open(g, "wb").write(mu); cs("-s", "-", g, rc=RC); d = open(g, "rb").read(); ident, page, ncode, limit = cdinfo(RC, g)
        cdb = blobs(subprocess.run([RC, "extract", "signature-raw", g], capture_output=True).stdout)[0]
        hashes = [cdb[struct.unpack_from(">I", cdb, 16)[0] + 32 * i:][:32] for i in range(ncode)]
        expect(page == 16384 and ncode == -(-limit // 16384) and hashes == [hashlib.sha256(d[i:min(i + 16384, limit)]).digest() for i in range(0, limit, 16384)], f"real signature: arm64 code hashed in 16 KiB pages ({ncode} slots for {limit} bytes)")
        expect(struct.unpack_from(">I", cdb, 4)[0] == len(cdb) and len(cdb) == struct.unpack_from(">I", cdb, 16)[0] + 32 * ncode, "real signature: the CodeDirectory length matches its slots")
        r = subprocess.run([RC, "print-signature-info", g], capture_output=True, text=True); expect(r.returncode == 0 and "ADHOC" in r.stdout, "real signature: rcodesign still reads the repaged signature")
        x = bytearray(mu); struct.pack_into("<I", x, 4, 0x1000007); g = f"{T}/id/x86"; open(g, "wb").write(x); cs("-s", "-", g, rc=RC); got = cdinfo(RC, g)
        expect(got[1] == 4096 and got[2] == -(-got[3] // 4096), "real signature: x86_64 code stays in 4 KiB pages")
        a32 = bytearray(mu); struct.pack_into("<I", a32, 4, 0x0200000C); g = f"{T}/id/a32"; open(g, "wb").write(a32); cs("-s", "-", g, rc=RC); got = cdinfo(RC, g)
        expect(got[1] == 16384, "real signature: arm64_32 code is in 16 KiB pages")
        expect(cdflags.repage(F) == 0 and cdflags.repage(g) == 0, "repage: a non-Mach-O file and an already repaged file change nothing")
        # 8.INIX-268: watchOS device code. rcodesign writes a SHA-1 primary plus a SHA-256 alternate; Apple writes SHA-256 alone from watchOS 12 (cdflags.drop_sha1).
        def watch(minos, name):
            w = bytearray(mu); cmd = w.index(struct.pack("<2I", 0x32, 24)); struct.pack_into("<2I", w, cmd + 8, 4, minos << 16); g = f"{T}/id/{name}"; open(g, "wb").write(w); return g
        def cdtypes(g): return [(t, b[37]) for t, b in blobs(subprocess.run([RC, "extract", "signature-raw", g], capture_output=True).stdout).items() if t == 0 or 0x1000 <= t < 0x1005]
        g = watch(26, "w26"); r = cs("-s", "-", g, rc=RC); got = cdinfo(RC, g); dw = open(g, "rb").read()
        expect(r.returncode == 0 and cdtypes(g) == [(0, 2)] and got[1] == 16384, f"watchOS 26 device code: one SHA-256 CodeDirectory, 16 KiB pages ({cdtypes(g)})")
        cdw = blobs(subprocess.run([RC, "extract", "signature-raw", g], capture_output=True).stdout)[0]
        expect([hashlib.sha256(dw[i:min(i + 16384, got[3])]).digest() for i in range(0, got[3], 16384)] == [cdw[struct.unpack_from(">I", cdw, 16)[0] + 32 * i:][:32] for i in range(got[2])], "watchOS 26 device code: the page hashes still match the file")
        expect(subprocess.run([RC, "print-signature-info", g], capture_output=True, text=True).returncode == 0 and cdflags.drop_sha1(g) == 0, "watchOS 26 device code: rcodesign reads the result, and a second drop changes nothing")
        g = watch(12, "w12"); r = cs("-s", "-", g, rc=RC); expect(r.returncode == 0 and cdtypes(g) == [(0, 2)], f"watchOS 12 (the first SHA-256-only minimum OS Apple writes) device code: one SHA-256 CodeDirectory ({cdtypes(g)})")
        g = watch(11, "w11"); r = cs("-s", "-", g, rc=RC); expect(r.returncode == 0 and cdtypes(g) == [(0, 1), (0x1000, 2)], f"watchOS 11 device code keeps both CodeDirectories ({cdtypes(g)})")
        g = watch(10, "w10"); r = cs("-s", "-", g, rc=RC); expect(r.returncode == 0 and cdtypes(g) == [(0, 1), (0x1000, 2)], f"watchOS 10 device code keeps the SHA-1 primary and the SHA-256 alternate, as Apple does ({cdtypes(g)})")
        e = ents("pg", {"com.apple.security.pg": True}); g = f"{T}/id/ent"; open(g, "wb").write(mu); r = cs("-s", "-", "--entitlements", e, "--generate-entitlement-der", "-o", "runtime,restrict", g, rc=RC)
        a = asrt(g, "--flags", "runtime,restrict", e=e); sl = blobs(subprocess.run([RC, "extract", "signature-raw", g], capture_output=True).stdout)
        expect(r.returncode == 0 and a.returncode == 0 and cdinfo(RC, g)[1] == 16384 and {5, 7} <= set(sl), f"real signature: entitlements, DER, flags and a constraint survive the repaging ({a.stdout.strip()[-60:]})")
        g = f"{T}/id/con"; open(g, "wb").write(mu); r = cs("-s", "-", "--launch-constraint-self", LX, "--library-constraint", LX, g, rc=RC); a = asrt(g, "--no-runtime-ok", "--constraints", f"self={LX},library={LX}")
        expect(r.returncode == 0 and a.returncode == 0 and cdinfo(RC, g)[1] == 16384, f"real signature: constraint slots survive the repaging ({a.stdout.strip()[-60:]})")
        dd = f"{T}/id/dyl"; open(dd, "wb").write(macho()); h = bytearray(open(dd, "rb").read())
        fat = f"{T}/id/fat"; m1, m2 = mu, bytes(x)
        open(fat, "wb").write(struct.pack(">2I", 0xcafebabe, 2) + struct.pack(">5I", 0x100000C, 0, 0x4000, len(m1), 14) + struct.pack(">5I", 0x1000007, 3, 0xC000, len(m2), 14) + b"\0" * (0x4000 - 48) + m1 + b"\0" * (0x8000 - len(m1)) + m2)
        r = cs("-s", "-", "-i", "t.fat", fat, rc=RC); dfat = open(fat, "rb").read(); pg = []
        for k in range(2):
            o, z = struct.unpack_from(">2I", dfat, 16 + 20 * k)[0], struct.unpack_from(">I", dfat, 20 + 20 * k)[0]; open(f"{T}/id/s{k}", "wb").write(dfat[o:o + z]); pg.append(cdinfo(RC, f"{T}/id/s{k}")[1])
        expect(r.returncode == 0 and pg == [16384, 4096], f"real universal file: arm64 slice in 16 KiB pages, x86_64 slice in 4 KiB pages ({pg})")
    else:
        print("skip real rcodesign phase (INIX_RCODESIGN not set)")
finally:
    shutil.rmtree(T, ignore_errors=True)
print(f"{len(fails)} failed" if fails else "self-test passed")
sys.exit(1 if fails else 0)
