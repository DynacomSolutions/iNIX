#!/usr/bin/env python3 -I
"""Linux `codesign` stand-in (3.INIX-078): ad-hoc signing only, written by rcodesign (apple-codesign 0.29.0, MPL-2.0, run as a separate process).

  codesign [--force] --sign - [--entitlements F] [--identifier ID] [--timestamp=none] [--generate-entitlement-der] [--options O] [--requirements R]
           [--preserve-metadata=L] [--deep] [--verbose] PATH
Every other option fails with exit 1 and a message (3.INIX-187): the stand-in never drops an option silently. --verbose and -v only make codesign log more; they are accepted
because swift-stdlib-tool (Swift Build's CopySwiftLibs) signs the libraries it embeds with `codesign --force --sign - --verbose PATH`; it also probes with `codesign -r- --display PATH`, which fails here (tolerated).
--options takes a comma list of host, hard, kill, expires, library, runtime (and adhoc, which the ad-hoc identity implies) and becomes one `--code-signature-flags`
per name (3.INIX-188). `restrict` (0x800; Swift Build passes it when CODE_SIGN_RESTRICT is set) and `linker-signed` (0x20000) are not writable by rcodesign 0.29.0, so cdflags.py ORs
the bits into the CodeDirectory right after signing (3.INIX-221); an ad-hoc signature has no CMS and nothing else hashes the flags. A bundle gets them on its main executable.
--launch-constraint-self|parent|responsible F and --library-constraint F (Swift Build's LAUNCH_CONSTRAINT_* and LIBRARY_LOAD_CONSTRAINT) become rcodesign's --launch-constraints-*-file and
--library-constraints-file (DER slots 8 to 11; 3.INIX-222). The plist may be XML or binary. constraints.py refuses what Apple's `codesign --enforce-constraint-validity` refuses (unknown keys, wrong types, launch-only keys in a library constraint, nesting beyond 4, 3.INIX-300), so nothing is signed that Apple's validator would reject.
Data (cdhash) and real values, which rcodesign cannot write, are signed as placeholders of the same length and the blob is then replaced by constraints.der(), Apple's bytes (3.INIX-394).
rcodesign keeps constraints of an existing signature, so a re-sign must pass each of them again, else it fails.
--requirements R / -r R takes a compiled requirement file (what Apple's `csreq -b` writes: a single 0xfade0c00 blob, or a 0xfade0c01 set whose designated entry is used).
Requirement text (`=designated => ...`, `=...`, or a text file; Swift Build passes it only when its client supplies designated requirements) is compiled by reqtext.py for a small
subset (identifier, anchor apple [generic], cdhash, true, false, and, or, !); any other clause fails, because rcodesign cannot compile and no encoding is guessed (3.INIX-222).
--preserve-metadata=LIST (identifier, entitlements, requirements, flags; Swift Build's re-sign task passes identifier,entitlements,flags) reads the existing signature of the
file, or of the main executable of a bundle, and reuses what the command line does not set. An unsigned target keeps nothing. Other items, and a bare --preserve-metadata, fail.
A bundle takes its identifier from its Info.plist, so `identifier` preserves nothing for a bundle. --entitlements F must exist (else exit 1) and the DER blob is written with it.
A bundle path is signed shallow (`--exclude '**'`, like codesign without --deep): the caller signs nested code first, one call per path, each with its own
--entitlements (Swift Build's CodeSign tasks do). --deep lets rcodesign sign nested bundles too, with identifiers from their Info.plists and no entitlements, flags or
requirements: rcodesign 0.29.0 applies those settings to the top bundle only, so --deep fails together with --entitlements, --options, --requirements or --preserve-metadata (3.INIX-188).
rcodesign keeps the entitlements, flags and identifier of an existing signature, where codesign --force starts from nothing (3.INIX-187): signing an already signed file without --entitlements or without --options while the old signature has them fails, and the identifier defaults to the file name. -i on a bundle must equal its CFBundleIdentifier (rcodesign takes the identifier from Info.plist), else the call
fails. A fat file with a hidden arm64 entry (lipo -hideARM64) fails (3.INIX-355): rcodesign 0.29.0 silently drops that slice, and Apple codesign rejects the file. A fat64 file, which rcodesign 0.29.0 cannot read, is split into its slices, each is signed as a thin file with the same options, and the fat64 header is written again around them with the same order and alignment (3.INIX-387; a bundle whose main binary is fat64 fails). Any other identity fails (`codesign: ... only the ad-hoc identity '-'`) unless it is the SHA-1 of the certificate in the p12 named by INIX_CODESIGN_P12 (8.INIX-220; the password is read from the file INIX_CODESIGN_P12_PASSWORD_FILE, timestamps are off); --keychain fails. The binary is $INIX_RCODESIGN.
Swift Build reaches it through the CODESIGN build setting (CodesignToolSpec.computeExecutablePath; the xcspec's absolute ExecPath is not used for the
command line): make_developer_dir.py --standins sets CODESIGN in each platform's Info.plist (3.INIX-121, docs/research/inix-121-codesign.md).
"""
import hashlib, os, plistlib, struct, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from common import parse_args
import cdflags, cmsresign, constraints
from reqtext import compile_requirement

# Swift Build option -> rcodesign option (LAUNCH_CONSTRAINT_SELF|PARENT|RESPONSIBLE, LIBRARY_LOAD_CONSTRAINT), and the CodeDirectory-adjacent slot each writes (3.INIX-222)
CONSTRAINTS = {"--launch-constraint-self": ("--launch-constraints-self-file", 8), "--launch-constraint-parent": ("--launch-constraints-parent-file", 9),
               "--launch-constraint-responsible": ("--launch-constraints-responsible-file", 10), "--library-constraint": ("--library-constraints-file", 11)}
VALUED = {"-s", "--sign", "--entitlements", "-i", "--identifier", "-o", "--options", "--requirements", "-r", *CONSTRAINTS}
FLAGS = {"-f", "--force", "--generate-entitlement-der", "--timestamp=none", "--deep", "-v", "--verbose"}
OPTIONS = {"host", "hard", "kill", "expires", "library", "runtime"}  # `adhoc` is accepted too and adds nothing
PATCHED = {"restrict": cdflags.RESTRICT, "linker-signed": cdflags.LINKER_SIGNED}  # rcodesign cannot write these; cdflags sets the bits after signing (3.INIX-221)
PRESERVE = {"identifier", "entitlements", "requirements", "flags"}
# CodeDirectory flag bits (cs_blobs.h) -> option name
BITS = {0x1: "host", 0x100: "hard", 0x200: "kill", 0x400: "expires", 0x800: "restrict", 0x2000: "library", 0x10000: "runtime", 0x20000: "linker-signed"}
MASK = sum(BITS) - cdflags.LINKER_SIGNED  # rcodesign keeps restrict on re-sign but drops linker-signed (checked: a linker-signed library comes out ADHOC)
u32 = lambda b, o: struct.unpack(">I", b[o:o + 4])[0]


def blobs(sb):
    """SuperBlob bytes -> {slot type: blob bytes}."""
    if len(sb) < 12 or u32(sb, 0) not in (0xfade0cc0, 0xfade0c01): return {}
    ents = [(u32(sb, 12 + 8 * i), u32(sb, 16 + 8 * i)) for i in range(u32(sb, 8))]
    return {t: sb[o:o + u32(sb, o + 4)] for t, o in ents}


def _walk(v):
    yield v
    for x in (v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()): yield from _walk(x)


def slices(d):
    """Mach-O bytes -> offsets of the 64-bit little-endian slices (a thin file or every fat slice); anything else gives none."""
    if d[:4] == b"\xca\xfe\xba\xbe": return [o for o in (u32(d, 16 + 20 * i) for i in range(u32(d, 4))) if d[o:o + 4] == b"\xcf\xfa\xed\xfe"]
    return [0] if d[:4] == b"\xcf\xfa\xed\xfe" else []


def dylib_only(path):
    """True when every 64-bit slice of a Mach-O file is an MH_DYLIB (filetype 6)."""
    try: d = open(path, "rb").read(1 << 16)
    except OSError: return False
    o = slices(d)
    return bool(o) and all(struct.unpack("<I", d[x + 12:x + 16])[0] == 6 for x in o)


def empty_plist(path):
    try: return plistlib.load(open(path, "rb")) == {}
    except (OSError, plistlib.InvalidFileException, ValueError): return False


SIMULATOR_PLATFORMS = {7: "iOS", 8: "tvOS", 9: "watchOS", 12: "visionOS"}  # LC_BUILD_VERSION platform ids of the simulators


def simulator_platform(path):
    """Name of the simulator platform of the first slice of a Mach-O file (LC_BUILD_VERSION), or None."""
    try:
        with open(path, "rb") as f: d = f.read(1 << 16)
    except OSError: return None
    off = slices(bytearray(d))[:1]
    if not off: return None
    o = off[0] + 32
    for _ in range(struct.unpack("<I", d[off[0] + 16:off[0] + 20])[0]):
        cmd, size = struct.unpack("<2I", d[o:o + 8])
        if cmd == 0x32: return SIMULATOR_PLATFORMS.get(struct.unpack("<I", d[o + 8:o + 12])[0])
        o += size
    return None


def fat_problem(head, size):
    """First bytes and size of a file -> why rcodesign 0.29.0 cannot sign it, or None (3.INIX-355). It reads only the nfat_arch counted entries of a fat or fat64 file, so the arm64 entry
    that lipo -hideARM64 put behind them is dropped without a message (a lone x86_64 slice comes out as a thin file, exit 0)."""
    if head[:4] not in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf") or len(head) < 8: return None
    n, w = u32(head, 4), 20 if head[3] == 0xbe else 32; at = 8 + w * n
    # shortcut: the entry must lie in the bytes read (about 200 entries); no real fat file has more
    if len(head) >= at + w and u32(head, at) == 0x0100000C and at + w <= (u32(head, at + 8) if w == 20 else struct.unpack(">Q", head[at + 8:at + 16])[0]) < size: return f"fat Mach-O with a hidden arm64 entry after {n} counted ones: rcodesign 0.29.0 would drop it"


def sign_fat64(argv, path):
    """rcodesign 0.29.0 does not read fat64 (3.INIX-387): sign each slice as a thin file named like the original (so the default identifier is the same), then write the fat64 header again."""
    d = open(path, "rb").read(); n = u32(d, 4)
    ents = [struct.unpack(">IIQQII", d[8 + 32 * i:40 + 32 * i]) for i in range(n)] if 0 < n <= 64 and len(d) >= 8 + 32 * n else []
    if not ents or any(o + z > len(d) or a > 30 for _, _, o, z, a, _ in ents): print(f"codesign: {path}: damaged fat64 header; INIX-387 stand-in", file=sys.stderr); return 1
    i = len(argv) - 1 - argv[::-1].index(path)
    if not any(a in ("-i", "--identifier") for a in argv) and (ident := cdflags.default_identifier(path)): argv, i = argv[:i] + ["-i", ident] + argv[i:], i + 2  # one identifier for all slices, as Apple writes (3.INIX-398)
    with tempfile.TemporaryDirectory(prefix="inix-fat64-") as tmp:
        for k, (_, _, o, z, _, _) in enumerate(ents):
            os.mkdir(f"{tmp}/{k}"); open(f"{tmp}/{k}/{os.path.basename(path)}", "wb").write(d[o:o + z])
            if rc := main(argv[:i] + [f"{tmp}/{k}/{os.path.basename(path)}"] + argv[i + 1:]): return rc
        out, body = bytearray(struct.pack(">II", 0xCAFEBABF, n)), bytearray(); at = 8 + 32 * n
        for k, (ct, cs, _, _, a, r) in enumerate(ents):
            data = open(f"{tmp}/{k}/{os.path.basename(path)}", "rb").read(); o = -(-(at + len(body)) // (1 << a)) * (1 << a)
            body += bytes(o - at - len(body)) + data; out += struct.pack(">IIQQII", ct, cs, o, len(data), a, r)
        open(path, "wb").write(out + bytes(at - len(out)) + body)
    return 0


def retype(d, offs, ftype):
    for o in offs: d[o + 12:o + 16] = struct.pack("<I", ftype)


def reseal_bundle(d, offs):
    """rcodesign writes the DER entitlements blob only for MH_EXECUTE, so a plug-in (MH_BUNDLE) is signed as one and put back (3.INIX-292). Once the type is MH_BUNDLE again,
    undo the two things the type changed in each slice's primary CodeDirectory: the main-binary exec-segment flag and the hash of page 0 (it holds the header)."""
    for n, o in enumerate(offs):
        cmd = o + 32  # 64-bit Mach-O header
        for _ in range(struct.unpack("<I", d[o + 16:o + 20])[0]):
            c, size = struct.unpack("<II", d[cmd:cmd + 8])
            if c == 0x1d: sig = o + struct.unpack("<I", d[cmd + 8:cmd + 12])[0]; break
            cmd += size
        else: raise ValueError(f"slice {n}: no LC_CODE_SIGNATURE")
        if u32(d, sig + 12) != 0: raise ValueError(f"slice {n}: first SuperBlob entry is not the CodeDirectory")
        cd = sig + u32(d, sig + 16)
        if d[cd + 37] != 2 or u32(d, cd + 8) < 0x20400: raise ValueError(f"slice {n}: primary CodeDirectory is not SHA-256 with an exec segment")
        d[cd + 80:cd + 88] = struct.pack(">Q", struct.unpack(">Q", d[cd + 80:cd + 88])[0] & ~1)
        page = 1 << d[cd + 39] if d[cd + 39] else u32(d, cd + 32)
        h = cd + u32(d, cd + 16); d[h:h + 32] = hashlib.sha256(d[o:o + min(page, u32(d, cd + 32))]).digest()


def requirement(data):
    """Compiled requirement file -> single-requirement blob for rcodesign, or None when the file is not compiled (text) or a set without a designated entry."""
    if data[:4] == b"\xfa\xde\x0c\x00": return data
    return blobs(data).get(3) if data[:4] == b"\xfa\xde\x0c\x01" else None


def main(argv):
    pm = [a for a in argv if a.startswith("--preserve-metadata=")]
    argv = [a for a in argv if not a.startswith("--preserve-metadata=")]
    o, pos = parse_args(argv, VALUED, FLAGS, "codesign")
    one = lambda *ks: next((v for k in ks for v in reversed(o.get(k, []))), None)
    ident = one("-s", "--sign")
    p12 = None
    if ident != "-" and len(pos) == 1:  # 8.INIX-220: the identity is the SHA-1 of the certificate in INIX_CODESIGN_P12 (password in the file INIX_CODESIGN_P12_PASSWORD_FILE)
        p12, pwf = os.environ.get("INIX_CODESIGN_P12"), os.environ.get("INIX_CODESIGN_P12_PASSWORD_FILE")
        if not (p12 and pwf and os.path.isfile(p12) and os.path.isfile(pwf)):
            print(f"codesign: {pos[0]}: only the ad-hoc identity '-' unless INIX_CODESIGN_P12 and INIX_CODESIGN_P12_PASSWORD_FILE name a p12 (got identity {ident!r}); INIX-220 stand-in", file=sys.stderr); return 1
        pem = subprocess.run(["openssl", "pkcs12", "-in", p12, "-clcerts", "-nokeys", "-passin", f"file:{pwf}"], capture_output=True)
        der = subprocess.run(["openssl", "x509", "-outform", "DER"], input=pem.stdout, capture_output=True).stdout if pem.returncode == 0 else b""
        if not der or hashlib.sha1(der).hexdigest().upper() != ident.upper():
            print(f"codesign: {pos[0]}: identity {ident!r} is not the certificate of INIX_CODESIGN_P12; INIX-220 stand-in", file=sys.stderr); return 1
    elif ident != "-" or len(pos) != 1:
        print(f"codesign: {pos[0] if pos else ''}: unsupported request: only the ad-hoc identity '-' and exactly one path (got identity {ident!r}); INIX-078 stand-in", file=sys.stderr)
        return 1
    exe = os.environ.get("INIX_RCODESIGN")
    if not exe or not os.access(exe, os.X_OK):
        print("codesign: INIX_RCODESIGN does not point to rcodesign", file=sys.stderr); return 1
    cmd, path, ident, ent = [exe, "sign"], pos[0], one("-i", "--identifier"), one("--entitlements")
    if p12: cmd += ["--p12-file", p12, "--p12-password-file", pwf, "--timestamp-url", "none"]  # --timestamp=none is what Swift Build passes for iOS
    fail = lambda m: print(f"codesign: {path}: {m}", file=sys.stderr) or 1
    opts = [x for v in o.get("-o", []) + o.get("--options", []) for x in v.split(",")]
    if bad := sorted(set(opts) - OPTIONS - set(PATCHED) - {"adhoc"}):
        return fail(f"unsupported --options value {bad}: only {sorted(OPTIONS | set(PATCHED))} (INIX-188 stand-in)")
    opts = sorted(set(opts) & (OPTIONS | set(PATCHED)))
    req = one("-r", "--requirements")
    keep = {x for v in (a.split("=", 1)[1] for a in pm) for x in v.split(",")}
    if not all(a.split("=", 1)[1] for a in pm): return fail("empty --preserve-metadata list")
    if bad := sorted(keep - PRESERVE): return fail(f"unsupported --preserve-metadata item {bad}: only {sorted(PRESERVE)}")
    cons = {k: one(k) for k in CONSTRAINTS if one(k)}; fixup = {}
    if o.get("--deep") and (ent or pm or opts or req or cons):
        return fail("--deep with --entitlements, --options, --requirements, --preserve-metadata or a constraint: rcodesign applies them to the top bundle only, so nested code would differ from what codesign does; sign each bundle in turn instead")
    isdir = os.path.isdir(path)
    with tempfile.TemporaryDirectory(prefix="inix-codesign-") as tmp:
        if req:
            if not req.startswith("=") and not os.path.isfile(req): return fail(f"requirement file not found: {req}")
            data = req.encode() if req.startswith("=") else open(req, "rb").read()
            if data[:2] == b"\xfa\xde":
                blob = requirement(data)
                if blob is None: return fail(f"requirement file {req} is a compiled requirement set without a designated entry")
            else:
                try: blob = compile_requirement(data.decode())
                except (ValueError, UnicodeDecodeError) as e: return fail(f"{e}; compile it with csreq -b or use the supported subset (reqtext.py)")
            open(f"{tmp}/req", "wb").write(blob); req = f"{tmp}/req"
        for k, f in cons.items():  # codesign reads a plist; rcodesign wants XML
            try: plist = plistlib.load(open(f, "rb"))
            except (OSError, plistlib.InvalidFileException, ValueError) as e: return fail(f"{k} {f}: not a readable property list ({e})")
            try: constraints.validate(plist, "library" if k == "--library-constraint" else "launch")
            except constraints.Invalid as e: return fail(f"{k} {f}: Apple's constraint validation refuses it: {e} (constraints.py, 3.INIX-300)")
            plistlib.dump(constraints.placeholder(plist), open(f"{tmp}/{CONSTRAINTS[k][1]}", "wb"))
            if any(isinstance(x, bytes) for x in _walk(plist)): fixup[CONSTRAINTS[k][1]] = constraints.der(plist)  # rcodesign cannot write data: patched in afterwards (3.INIX-394)
        main_exe = path
        if isdir:
            for info in ("Contents/Info.plist", "Info.plist"):
                if os.path.isfile(f"{path}/{info}"):
                    name = plistlib.load(open(f"{path}/{info}", "rb")).get("CFBundleExecutable", "")
                    main_exe = f"{path}/{'Contents/MacOS/' if info.startswith('Contents') else ''}{name}"; break
        if os.path.isfile(main_exe):  # the main binary only: --deep leaves nested code unchecked, no caller does that on a fat file
            with open(main_exe, "rb") as f: head = f.read(4096); why = fat_problem(head, os.fstat(f.fileno()).st_size)
            if why: return fail(f"{why}; INIX-355 stand-in")
            if head[:4] == b"\xca\xfe\xba\xbf":
                if isdir: return fail("fat64 main binary of a bundle: sign the slices apart and rebuild the file; INIX-387 stand-in")
                return sign_fat64(argv, path)
        r = subprocess.run([exe, "extract", "signature-raw", main_exe], capture_output=True) if os.path.isfile(main_exe) else None
        old = blobs(r.stdout) if r is not None and r.returncode == 0 else {}
        cd = old.get(0)
        if cd:
            if "identifier" in keep and not isdir and not ident: ident = cd[u32(cd, 20):cd.index(b"\0", u32(cd, 20))].decode()
            if "flags" in keep and not opts and not o.get("-o") and not o.get("--options"):
                fl = u32(cd, 12)
                opts = sorted(n for b, n in BITS.items() if fl & b)
            if "entitlements" in keep and not ent and 5 in old:
                open(f"{tmp}/ent", "wb").write(old[5][8:]); ent = f"{tmp}/ent"
            if "requirements" in keep and not req and (dr := (blobs(old[2]).get(3) if 2 in old else None)):
                open(f"{tmp}/req", "wb").write(dr); req = f"{tmp}/req"
            # rcodesign re-signs with the old entitlements and flags unless told otherwise; codesign --force starts from nothing
            if not ent and 5 in old: return fail("already carries entitlements and rcodesign would keep them; pass --entitlements or --preserve-metadata=entitlements, or sign an unsigned copy")
            if not opts and u32(cd, 12) & MASK: return fail(f"already carries code-signature flags {sorted(n for b, n in BITS.items() if u32(cd, 12) & b)} and rcodesign would keep them; pass --options or --preserve-metadata=flags, or sign an unsigned copy")
            if lost := [k for k, (_, slot) in CONSTRAINTS.items() if slot in old and k not in cons]: return fail(f"already carries constraints for {lost} and rcodesign would keep them; pass them again, or sign an unsigned copy")
            if not isdir and not ident: ident = cdflags.default_identifier(path) or os.path.splitext(os.path.basename(path))[0]  # rcodesign would keep the old identifier
        elif not isdir and not ident: ident = cdflags.default_identifier(path)  # Apple's default for a bare Mach-O (3.INIX-398)
        for x in opts:
            if x in OPTIONS: cmd += ["--code-signature-flags", x]
        for k in cons: cmd += [CONSTRAINTS[k][0], f"{tmp}/{CONSTRAINTS[k][1]}"]
        if ent and os.path.isfile(ent) and os.path.isfile(main_exe) and dylib_only(main_exe) and empty_plist(ent):
            ent = None   # 3.INIX-609: Apple's codesign writes no entitlements blob into a dylib for an empty <dict/> (Xcode's framework .xcent with CODE_SIGN_ENTITLEMENTS)
        if ent:
            if not os.path.isfile(ent): return fail(f"entitlements file not found: {ent}")
            cmd += ["-e", ent]
            if (sim := simulator_platform(main_exe)):   # 8.INIX-424: Apple's own codesign does the same, and the simulator then refuses to spawn the process (LaunchdSimError 162 "Codesigning issue")
                print(f"codesign: warning: {path}: a {sim} simulator binary signed with entitlements will not launch; Xcode links them into the executable as __TEXT,__entitlements and signs without them (8.INIX-424)", file=sys.stderr)
        if req: cmd += ["--code-requirements-file", req]
        if isdir:
            if not o.get("--deep"): cmd += ["--exclude", "**"]
            for info in ("Contents/Info.plist", "Info.plist"):
                if ident and os.path.isfile(f"{path}/{info}") and plistlib.load(open(f"{path}/{info}", "rb")).get("CFBundleIdentifier") != ident:
                    return fail(f"--identifier {ident} differs from CFBundleIdentifier of the bundle (rcodesign cannot override it)")
        elif ident: cmd += ["--binary-identifier", ident]
        bun = []
        if ent and os.path.isfile(main_exe) and not o.get("--deep"):  # shortcut: --deep leaves nested plug-ins without a DER blob, no caller does that
            d = bytearray(open(main_exe, "rb").read()); bun = [x for x in slices(d) if struct.unpack("<I", d[x + 12:x + 16])[0] == 8]
            if bun: retype(d, bun, 2); open(main_exe, "wb").write(d)
        if p12 and (fixup or set(opts) & set(PATCHED)):  # 10.INIX-564: these rewrite the CodeDirectory after signing; the CMS signature covers it, so Apple's codesign would call the result invalid
            return fail("with an identity, " + ("constraint data, " if fixup else "") + (f"{sorted(set(opts) & set(PATCHED))}, " if set(opts) & set(PATCHED) else "") + "cannot be written: they are patched into the CodeDirectory after signing and would invalidate the CMS signature (INIX-564)")
        rc = subprocess.run(cmd + [path]).returncode
        if bun:
            d = bytearray(open(main_exe, "rb").read()); bun = [x for x in slices(d) if struct.unpack("<I", d[x + 12:x + 16])[0] == 2]  # rcodesign may move the slices
            retype(d, bun, 8)
            if rc == 0: reseal_bundle(d, bun)
            open(main_exe, "wb").write(d)
        if rc == 0 and fixup:
            try: constraints.patch(main_exe, fixup)
            except (OSError, ValueError) as e: return fail(f"cannot write the constraint data: {e}")
        if rc == 0 and p12 and (bun or fixup) and os.path.isfile(main_exe):   # 11.INIX-573: the CodeDirectory changed after rcodesign signed it, so the CMS is redone (cmsresign.py)
            try: cmsresign.resign_file(main_exe, p12, pwf)
            except (OSError, cmsresign.Error) as e: return fail(f"cannot redo the CMS signature: {e}")
        if rc: return rc
        try: os.path.isfile(main_exe) and cdflags.repage(main_exe)  # Apple hashes arm64 code in 16 KiB pages, rcodesign in 4 KiB ones (3.INIX-398); with --deep only the main executable, nested code stays as rcodesign sealed it
        except (OSError, ValueError, struct.error) as e: return fail(f"cannot hash the code in 16 KiB pages: {e}")
        if p12 and os.path.isfile(main_exe):   # 10.INIX-578: an identity signature is repaged like an ad hoc one, then its CMS is redone over the new CodeDirectories (cmsresign.py)
            try: cmsresign.resign_file(main_exe, p12, pwf)
            except (OSError, cmsresign.Error) as e: return fail(f"cannot redo the CMS signature after repaging: {e}")
        try: os.path.isfile(main_exe) and not p12 and cdflags.drop_sha1(main_exe)  # watchOS device code at minimum OS 12 or later: SHA-256 alone, as Apple writes it (8.INIX-268)
        except ValueError as e: print(f"codesign: warning: {path}: keeps the SHA-1 primary CodeDirectory of rcodesign ({e}); Apple writes SHA-256 alone for watchOS 12 and later (8.INIX-268)", file=sys.stderr)
        if not set(opts) & set(PATCHED): return rc
        try: cdflags.set_flags(main_exe, sum(PATCHED[x] for x in opts if x in PATCHED))
        except (OSError, ValueError) as e: return fail(f"cannot set {sorted(set(opts) & set(PATCHED))}: {e}")
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
