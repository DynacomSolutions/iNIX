#!/usr/bin/env python3 -I
"""Check an ad hoc signed bundle (3.INIX-121 iOS `.app`, 3.INIX-167 macOS `.app` and nested code), the ad hoc counterpart of check.py (no certificate, no profile).

  adhoc.py --rcodesign BIN [--executable NAME] APP.app     exit 0 and a JSON report, or exit 1 and `REJECT: reason`  (NAME default: CFBundleExecutable)
  adhoc.py --self-test
`rcodesign verify` cannot be used: it wants a CMS signature, which an ad hoc signature does not have ("CMS error: missing further values"), and it
does not read bundles. So this recomputes what a verifier would. Layout: a flat bundle (Info.plist and _CodeSignature at the root) or a macOS one
(Contents/Info.plist, Contents/MacOS, Contents/_CodeSignature); sealed paths are relative to that root. Every slice of the executable (thin or fat) has an ad hoc
CodeDirectory whose page hashes equal the slice bytes and whose Info and Resources special slots equal the bundle's Info.plist and CodeResources. Every sealed file in
CodeResources (hash2, SHA-256) equals the file on disk, with no unsealed file left over. Every sealed nested item (`cdhash` entry: bundle or bare Mach-O) is checked
the same way, recursively, and its per-slice cdhashes (SHA-256 of the CodeDirectory blob, first 20 bytes) must equal the `cdhash` and the `requirement` cdhash list that
CodeResources holds. A macOS framework with Versions/ symlinks (8.INIX-254) is checked at its current version plus the symlink skeleton (check_versioned). 3.INIX-194: the Entitlements, DER Entitlements and
RequirementSet special slots must equal the SHA-256 of the blob embedded in each slice (and a blob needs its slot); a SHA-1 CodeDirectory, primary or alternate, is rejected except on a watchOS device slice, which Apple signs with a SHA-1 primary and a SHA-256 alternate (check_dual, 8.INIX-268); the legacy `files` (SHA-1) table of CodeResources must
match the files on disk. Not covered: `optional` sealed entries that are absent, the content of the blobs (suite.py compares them with the expected entitlements).
"""
import argparse, hashlib, json, os, plistlib, re, shutil, struct, subprocess, sys, tempfile

sha = lambda b: hashlib.sha256(b).hexdigest()


class Reject(Exception): pass


def run_rc(rcodesign, args):
    """stdout bytes of `rcodesign ARGS`; `rcodesign` may be a callable(args) -> (returncode, stdout bytes, stderr text) for the self-test."""
    try:
        if callable(rcodesign): rc, out, err = rcodesign(args)
        else: r = subprocess.run([rcodesign] + args, capture_output=True); rc, out, err = r.returncode, r.stdout, r.stderr.decode(errors="replace")
    except OSError as e: raise Reject(f"cannot run rcodesign: {e}")
    if rc: raise Reject(f"{args[-1]}: {err.strip().splitlines()[-1] if err.strip() else 'rcodesign failed'}")
    return out


def slices(path):
    """[(offset, size)] of a thin Mach-O or a fat one (32-bit and 64-bit fat headers); Reject for any other file."""
    d = open(path, "rb").read(); m = d[:4]
    if m in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"): return [(0, len(d))]
    if m not in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"): raise Reject(f"{path}: not a Mach-O")
    n = struct.unpack(">I", d[4:8])[0]; wide = m[3] == 0xbf; step = 32 if wide else 20; out = []
    for i in range(n):
        e = d[8 + i * step:8 + (i + 1) * step]
        off, size = struct.unpack(">QQ", e[8:24]) if wide else struct.unpack(">II", e[8:16])
        if off + size > len(d): raise Reject(f"{path}: slice {i} runs past the end of the file")
        out.append((off, size))
    return out


def blobs(rcodesign, exe, index=None):
    """{slot number: SHA-256 of the blob} of the embedded SuperBlob of slice `index`, from `rcodesign extract superblob`."""
    t = run_rc(rcodesign, ["extract", "superblob"] + ([] if index is None else ["--universal-index", str(index)]) + [exe]).decode()
    return {int(m.group(2)): m.group(3) for m in re.finditer(r"(?m)^\s+slot: ([\w #]+) \((\d+)\)\n(?:\s+(?:magic|length|sha1): .*\n)+\s+sha256: ([0-9a-f]{64})", t)}


SLOTS = ((2, "RequirementSet"), (5, "Entitlements"), (7, "DER Entitlements"))


def superblob(tag, sl):
    """{slot: blob bytes} of the embedded signature of one Mach-O slice; Reject when there is none."""
    sb = macho_signature(sl)[1]
    if sb is None or sb[:4] != b"\xfa\xde\x0c\xc0": raise Reject(f"{tag}: no embedded signature")
    bl = {}
    for i in range(struct.unpack_from(">I", sb, 8)[0]):
        t, o = struct.unpack_from(">2I", sb, 12 + 8 * i); bl[t] = sb[o:o + struct.unpack_from(">I", sb, o + 4)[0]]
    return bl


def native_code_directory(exe, index=None):
    """code_directory() without rcodesign (10.INIX-591): the same fields, read from the SuperBlob in Python. Used when `rcodesign` is None."""
    off, size = slices(exe)[index or 0]; sl = open(exe, "rb").read()[off:off + size]; bl = superblob(os.path.basename(exe), sl); cd = bl.get(0)
    if cd is None: raise Reject(f"{exe}: unexpected code-directory output (no CodeDirectory)")
    flags, hoff, ioff, nspec, ncode, limit = struct.unpack_from(">6I", cd, 12); hsize, htype = cd[36], cd[37]
    if htype == 1: raise Reject(f"{os.path.basename(exe)}: SHA-1 CodeDirectory (only SHA-256 is accepted)")
    if htype != 2 or hsize != 32: raise Reject(f"{exe}: unexpected code-directory output (SHA-256 only)")
    names = {1: "Info", 2: "RequirementSet", 3: "Resources", 4: "Application", 5: "Entitlements", 6: "Rep Specific", 7: "DER Entitlements"}
    slots = {n: cd[hoff - 32 * n:hoff - 32 * (n - 1)].hex() for n in range(1, nspec + 1)}
    return {"adhoc": bool(flags & 2), "limit": limit, "page": 1 << cd[39] if cd[39] else limit, "cdhash": sha(cd)[:40], "digests": [cd[hoff + 32 * k:hoff + 32 * (k + 1)].hex() for k in range(ncode)],
            "special": {names.get(n, str(n)): d for n, d in slots.items()}, "slots": slots, "blobs": {t: sha(b) for t, b in bl.items()}}


def code_directory(rcodesign, exe, index=None):
    """Parsed CodeDirectory of slice `index` (None: a thin file) plus its cdhash (first 20 bytes of the SHA-256 of the CodeDirectory blob). `rcodesign` None: read in Python (native_code_directory)."""
    if rcodesign is None: return native_code_directory(exe, index)
    ix = [] if index is None else ["--universal-index", str(index)]
    t = run_rc(rcodesign, ["extract", "code-directory"] + ix + [exe]).decode()
    cdhash = hashlib.sha256(run_rc(rcodesign, ["extract", "code-directory-raw"] + ix + [exe])).hexdigest()[:40]
    flags = re.search(r"flags: CodeSignatureFlags\(\s*([^)]*?)\s*,?\s*\)", t); limit = re.search(r"code_limit: (\d+)", t); page = re.search(r"page_size: (\d+)", t)
    digests = re.search(r"code_digests: \[(.*?)\]", t, re.S); special = re.search(r"special_digests: \{(.*?)\}", t, re.S)
    if "digest_type: Sha1" in t: raise Reject(f"{os.path.basename(exe)}: SHA-1 CodeDirectory (only SHA-256 is accepted)")
    if not (flags and limit and page and digests and special) or "digest_type: Sha256" not in t: raise Reject(f"{exe}: unexpected code-directory output (SHA-256 only)")
    return {"adhoc": "ADHOC" in flags.group(1), "limit": int(limit.group(1)), "page": int(page.group(1)), "cdhash": cdhash,
            "digests": re.findall(r"[0-9a-f]{64}", digests.group(1)),
            "special": {m.group(1).strip(): m.group(3) for m in re.finditer(r"([\w ]+) \((\d+)\): ([0-9a-f]{64})", special.group(1))},
            "slots": {int(m.group(2)): m.group(3) for m in re.finditer(r"([\w ]+) \((\d+)\): ([0-9a-f]{64})", special.group(1))}, "blobs": blobs(rcodesign, exe, index)}


LC_CODE_SIGNATURE, LC_BUILD_VERSION, PLATFORM_WATCHOS = 0x1D, 0x32, 4
HASHES = {1: ("sha1", 20), 2: ("sha256", 32)}


def macho_signature(sl):
    """(platform id of LC_BUILD_VERSION or None, SuperBlob bytes or None) of one little-endian 32- or 64-bit Mach-O slice."""
    m = sl[:4]
    if m not in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"): return None, None
    p, plat, sig = (32 if m == b"\xcf\xfa\xed\xfe" else 28), None, None
    try:
        for _ in range(struct.unpack_from("<I", sl, 16)[0]):
            cmd, size = struct.unpack_from("<2I", sl, p)
            if cmd == LC_BUILD_VERSION: plat = struct.unpack_from("<I", sl, p + 8)[0]
            if cmd == LC_CODE_SIGNATURE: o, n = struct.unpack_from("<2I", sl, p + 8); sig = sl[o:o + n]
            p += size
    except struct.error: return None, None   # the self-tests use stub files with a Mach-O magic and nothing else
    return plat, sig


def macho_minos_major(sl):
    """Major version of the minimum OS in LC_BUILD_VERSION of one little-endian Mach-O slice, or None."""
    p = 32 if sl[:4] == b"\xcf\xfa\xed\xfe" else 28
    try:
        for _ in range(struct.unpack_from("<I", sl, 16)[0]):
            cmd, size = struct.unpack_from("<2I", sl, p)
            if cmd == LC_BUILD_VERSION: return struct.unpack_from("<I", sl, p + 12)[0] >> 16
            p += size
    except struct.error: pass
    return None


def check_dual(sl, tag, info, res, want_adhoc):
    """A watchOS device slice carries two CodeDirectories, a SHA-1 primary (slot 0) and a SHA-256 alternate (slot 0x1000): rcodesign 0.29.0 writes that for every watchOS device executable whatever
    --digest says, and so does Apple's codesign, measured on the macOS runner for arm64 and arm64_32 at minimum OS 10.0 (8.INIX-268). Both are checked against the slice bytes: same flags, limit, page size and
    identifier, every page digest, the Info, Resources, RequirementSet, Entitlements and DER Entitlements special slots against the files and the embedded blobs. Returns the cdhash, the SHA-256 of the alternate
    CodeDirectory (first 20 bytes), as Apple's verifier takes it for a SHA-256 capable OS."""
    bl = superblob(tag, sl)
    if sorted(t for t in bl if t == 0 or 0x1000 <= t < 0x1005) != [0, 0x1000]: raise Reject(f"{tag}: a watchOS device slice needs a primary and one alternate CodeDirectory, found slots {sorted(bl)}")
    cds = {}
    for t, hw in ((0, 1), (0x1000, 2)):
        cd = bl[t]; hoff, ioff, nspec, ncode, limit = struct.unpack_from(">5I", cd, 16); hsize, htype, page = cd[36], cd[37], 1 << cd[39]
        if htype != hw or HASHES[htype][1] != hsize: raise Reject(f"{tag}: CodeDirectory slot {t:#x} has hash type {htype}, expected {hw} ({HASHES[hw][0]})")
        algo = HASHES[htype][0]; h = lambda b: hashlib.new(algo, b).digest()[:hsize]; body = sl[:limit]
        if ncode != -(-limit // page) or [h(body[j:j + page]) for j in range(0, limit, page)] != [cd[hoff + k * hsize:hoff + (k + 1) * hsize] for k in range(ncode)]:
            raise Reject(f"{tag}: executable pages differ from the CodeDirectory (executable changed after signing; {algo})")
        for n in range(1, nspec + 1):
            d = cd[hoff - n * hsize:hoff - (n - 1) * hsize]; blob = {2: bl.get(2), 5: bl.get(5), 7: bl.get(7)}.get(n); path = {1: info, 3: res}.get(n)
            if path and d != h(open(path, "rb").read()): raise Reject(f"{tag}: {'Info' if n == 1 else 'Resources'} slot differs from {os.path.basename(path)} ({algo})")
            if n in (2, 5, 7):
                name = dict(SLOTS)[n]
                if d == bytes(hsize) and blob: raise Reject(f"{tag}: {name} blob is not covered by a CodeDirectory slot ({algo})")
                if d != bytes(hsize) and not blob: raise Reject(f"{tag}: {name} slot is set but the signature has no {name} blob ({algo})")
                if blob and d != h(blob): raise Reject(f"{tag}: {name} blob differs from the CodeDirectory slot digest ({algo})")
        cds[t] = (struct.unpack_from(">I", cd, 12)[0], limit, page, cd[ioff:cd.index(b"\0", ioff)])
    if cds[0] != cds[0x1000]: raise Reject(f"{tag}: the SHA-1 and SHA-256 CodeDirectories differ in flags, limit, page size or identifier")
    if bool(cds[0][0] & 2) != want_adhoc: raise Reject(f"{tag}: signature is not ad hoc" if want_adhoc else f"{tag}: signature is ad hoc, an identity signature was expected")
    return hashlib.sha256(bl[0x1000]).hexdigest()[:40], len(range(0, cds[0][1], cds[0][2]))


def check_executable(rcodesign, exe, info, res, want_adhoc=True):
    """Every slice of `exe` (thin or fat): ad hoc, page hashes equal the slice bytes, and, for a bundle executable, the Info and Resources slots equal `info` and `res`.
    Returns the cdhash of each slice in file order. A bare helper passes info=res=None."""
    data = open(exe, "rb").read(); sl = slices(exe); out = []; pages_n = 0; special = []
    for i, (off, size) in enumerate(sl):
        tag = f"{os.path.basename(exe)} slice {i}" if len(sl) > 1 else os.path.basename(exe)
        # 8.INIX-268: Apple's own shape for watchOS device code below minimum OS 12; from 12 on it is SHA-256 alone (the stand-in's drop_sha1), checked as any other slice (11.INIX-548)
        if macho_signature(data[off:off + size])[0] == PLATFORM_WATCHOS and (macho_minos_major(data[off:off + size]) or 0) < 12:
            h, n = check_dual(data[off:off + size], tag, info, res, want_adhoc); out.append(h); pages_n += n; continue
        cd = code_directory(rcodesign, exe, i if len(sl) > 1 else None)
        if cd["adhoc"] != want_adhoc: raise Reject(f"{tag}: signature is not ad hoc" if want_adhoc else f"{tag}: signature is ad hoc, an identity signature was expected")
        blob = data[off:off + size][:cd["limit"]]
        if [sha(blob[j:j + cd["page"]]) for j in range(0, len(blob), cd["page"])] != cd["digests"]: raise Reject(f"{tag}: executable pages differ from the CodeDirectory (executable changed after signing)")
        for slot, path in (("Resources", res), ("Info", info)):
            if path and cd["special"].get(slot) != sha(open(path, "rb").read()): raise Reject(f"{tag}: {slot} slot differs from {os.path.basename(path)}")
        for n in sorted(b for b in cd["blobs"] if 4096 <= b < 4101): raise Reject(f"{tag}: alternate CodeDirectory (slot {n}) present; only the SHA-256 primary is verified (SHA-1 is rejected)")
        for n, name in SLOTS:  # a slot digest and the embedded blob must agree; no blob needs a zero digest, a blob needs a digest
            d, b = cd["slots"].get(n, "0" * 64), cd["blobs"].get(n)
            if d == "0" * 64 and b: raise Reject(f"{tag}: {name} blob is not covered by a CodeDirectory slot")
            if d != "0" * 64 and not b: raise Reject(f"{tag}: {name} slot is set but the signature has no {name} blob")
            if b and d != b: raise Reject(f"{tag}: {name} blob differs from the CodeDirectory slot digest ({'entitlements' if n != 2 else 'requirements'} changed after signing)")
        out.append(cd["cdhash"]); pages_n += len(cd["digests"]); special = sorted(cd["special"])
    return out, pages_n, special


def versioned(bundle):
    """True for a macOS framework laid out as Versions/<v>/ plus a Versions/Current symlink."""
    return os.path.islink(os.path.join(bundle, "Versions/Current"))


def layout(bundle, exe_name=None):
    """(root, executable, Info.plist, name) of a flat (iOS) bundle, a macOS `Contents/` bundle or a versioned framework (root = Versions/<Current>); Reject if none."""
    if versioned(bundle):
        cur = os.readlink(os.path.join(bundle, "Versions/Current"))
        if cur in ("", ".", "..") or "/" in cur: raise Reject(f"{os.path.basename(bundle)}: Versions/Current -> {cur} is not a version directory name")
        root = os.path.join(bundle, "Versions", cur); info = os.path.join(root, "Resources/Info.plist")
    else:
        root = os.path.join(bundle, "Contents") if os.path.isfile(os.path.join(bundle, "Contents/Info.plist")) else bundle
        info = os.path.join(root, "Info.plist")
    if not os.path.isfile(info): raise Reject(f"{os.path.basename(bundle)}: no {os.path.relpath(info, bundle)}")
    name = exe_name or plistlib.load(open(info, "rb")).get("CFBundleExecutable")
    if not isinstance(name, str) or name in ("", ".", "..") or "/" in name or "\\" in name:
        raise Reject(f"{os.path.basename(bundle)}: invalid executable name (CFBundleExecutable)")
    return root, os.path.join(root, "MacOS" if root == os.path.join(bundle, "Contents") else "", name), info, name


def check_versioned(fw):
    """8.INIX-254: the symlink skeleton around Versions/<v>, which no CodeResources seals. Current must name a real version directory, no other version may exist, and the framework root
    holds only `Versions` and symlinks of the form Versions/Current/... that resolve to existing files inside the current version (Apple's strict check rejects anything else in the root).
    The main executable and `Resources` symlinks must exist."""
    vs = os.path.join(fw, "Versions"); cur = os.readlink(os.path.join(vs, "Current")); name = os.path.basename(fw)
    if os.path.islink(vs) or not os.path.isdir(os.path.join(vs, cur)) or os.path.islink(os.path.join(vs, cur)): raise Reject(f"{name}: Versions/Current -> {cur} is not a version directory")
    real = os.path.realpath(os.path.join(vs, cur))
    for e in sorted(os.listdir(vs)):
        if e not in ("Current", cur): raise Reject(f"{name}: Versions/{e} is a version that Current does not select (unsealed)")
    for e in sorted(os.listdir(fw)):
        p = os.path.join(fw, e)
        if e == "Versions": continue
        if not os.path.islink(p): raise Reject(f"{name}: unsealed contents in the framework root: {e}")
        t = os.readlink(p)
        if not t.startswith("Versions/Current/") or ".." in t.split("/"): raise Reject(f"{name}: root symlink {e} -> {t} does not point into Versions/Current")
        if not os.path.exists(p) or not os.path.realpath(p).startswith(real + os.sep): raise Reject(f"{name}: root symlink {e} -> {t} does not resolve inside Versions/{cur}")
    exe = layout(fw)[3]
    for need in (exe, "Resources"):
        if not os.path.islink(os.path.join(fw, need)): raise Reject(f"{name}: root symlink {need} missing")
    if not os.path.isdir(os.path.join(fw, "Resources")): raise Reject(f"{name}: root symlink Resources is not a directory")


def _sealed_path(root, rel):
    """Resolve a CodeResources relative path and reject traversal or symlinks escaping `root`."""
    if not isinstance(rel, str) or not rel or "\0" in rel or os.path.isabs(rel) or rel.startswith(("/", "\\")):
        raise Reject(f"invalid CodeResources path: {rel!r}")
    if "\\" in rel or ".." in rel.split("/"):
        raise Reject(f"invalid CodeResources path: {rel!r}")
    base = os.path.realpath(root); p = os.path.join(root, rel); real = os.path.realpath(p)
    if not real.startswith(base + os.sep):
        raise Reject(f"CodeResources path escapes bundle root: {rel!r}")
    return p


def verify(app, exe_name, rcodesign, want_adhoc=True):
    """Check a bundle and, recursively, every nested code item CodeResources seals by cdhash. `exe_name` None: read CFBundleExecutable. `want_adhoc` False (8.INIX-040): every CodeDirectory must be identity-signed (not ad hoc); the CMS check lives in suite.py."""
    if versioned(app): check_versioned(app)
    root, exe, info, exe_name = layout(app, exe_name); res = os.path.join(root, "_CodeSignature/CodeResources")
    if not os.path.isfile(res): raise Reject(f"no {os.path.relpath(res, app)}")
    if not os.path.isfile(exe): raise Reject(f"no executable {os.path.relpath(exe, app)}")
    cdh, pages, special = check_executable(rcodesign, exe, info, res, want_adhoc)
    cr = plistlib.load(open(res, "rb")); sealed = cr.get("files2", {}); nested = {}
    def omitted(rel):  # the highest-weight matching rule of rules2 decides; `omit` files (Info.plist, PkgInfo, .DS_Store) are not sealed
        best = max(((1.0 if r is True else r.get("weight", 1.0), r) for pat, r in cr.get("rules2", {}).items() if re.search(pat, rel)), key=lambda x: x[0], default=(0, {}))[1]
        return best is not True and best.get("omit", False)
    for rel, ent in sealed.items():
        p = _sealed_path(root, rel)
        if "cdhash" in ent:  # nested code: a bundle directory or a bare Mach-O
            if not os.path.exists(p): raise Reject(f"sealed nested code missing: {rel}")
            if os.path.isdir(p): rep = verify(p, None, rcodesign, want_adhoc); cds = rep["cdhashes"]
            else: cds = check_executable(rcodesign, p, None, None, want_adhoc)[0]
            want = re.findall(r'cdhash H"([0-9a-f]+)"', ent.get("requirement", ""))
            if ent["cdhash"].hex() != cds[0] or (want and set(want) != set(cds)): raise Reject(f"nested code changed or re-signed: {rel} (cdhash differs from CodeResources)")
            nested[rel] = {"cdhashes": cds, **({"nested": rep["nested"]} if os.path.isdir(p) else {})}
        elif not os.path.isfile(p): raise Reject(f"sealed file missing: {rel}")
        elif ent.get("hash2") != hashlib.sha256(open(p, "rb").read()).digest(): raise Reject(f"sealed file changed: {rel}")
    for rel, v in cr.get("files", {}).items():  # legacy SHA-1 table (macOS 10.8 to 10.9 verifiers); a plain digest or {hash, optional}
        p = _sealed_path(root, rel)
        want, opt = (v, False) if isinstance(v, bytes) else (v.get("hash"), v.get("optional", False))
        if not os.path.isfile(p):
            if not opt: raise Reject(f"legacy files entry missing: {rel}")
        elif want != hashlib.sha1(open(p, "rb").read()).digest(): raise Reject(f"legacy files (SHA-1) entry changed: {rel}")
    on_disk = {os.path.relpath(os.path.join(r, f), root) for r, _, fs in os.walk(root) for f in fs} - {os.path.relpath(exe, root)}
    covered = lambda f: f in sealed or any(f.startswith(n + "/") for n in nested)
    extra = sorted(f for f in on_disk if not f.startswith("_CodeSignature/") and not covered(f) and not omitted(f) and not (f == "CodeResources" and root != app))  # 8.INIX-271: the stapled notarisation ticket, which Apple's codesign --verify and spctl accept unsealed (macOS layout only)
    if extra: raise Reject(f"files not sealed by CodeResources: {extra}")
    return {"executable": exe_name, "layout": "versioned" if versioned(app) else "macos" if root != app else "flat", "adhoc": want_adhoc, "slices": len(cdh), "cdhashes": cdh, "sealed_files": len(sealed), "pages": pages, "special": special, "nested": nested}


def self_test():
    """Fake rcodesign over a registry of 'signatures': check_executable sees real file bytes against signed-time digests, so tampering after `sign` is detected for real."""
    with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR") or None) as t:
        NUM = {"Info": 1, "RequirementSet": 2, "Resources": 3, "Application": 4, "Entitlements": 5, "DER Entitlements": 7}; db = {}  # (exe path, slice index or None) -> CodeDirectory spec
        def fake(args):
            ix = int(args[args.index("--universal-index") + 1]) if "--universal-index" in args else None; exe = args[-1]; cd = db.get((exe, ix))
            if cd is None: return 1, b"", "Error: no code signature"
            if args[1] == "code-directory-raw": return 0, repr(sorted(cd.items())).encode(), ""
            if args[1] == "superblob": return 0, ("file start offset: 0\nblobs:\n" + "".join(f"- index: {n}\n  offsets: 0x0-0x1 (0-1)\n  length: 8\n  slot: S ({n})\n  magic: M (0x1)\n  sha1: aa\n  sha256: {h}\n" for n, h in cd.get("blobs", {}).items())).encode(), ""
            if cd.get("sha1"): return 0, b"CodeDirectoryBlob {\n digest_type: Sha1,\n}\n", ""
            return 0, ("CodeDirectoryBlob {\n flags: CodeSignatureFlags(\n  %s,\n ),\n code_limit: %d,\n digest_type: Sha256,\n page_size: 4096,\n code_digests: [\n%s ],\n special_digests: {\n"
                       "%s }\n}\n" % ("ADHOC" if cd["adhoc"] else "NONE", cd["limit"], "".join(f"  {h},\n" for h in cd["pages"]),
                                       "".join(f"  {k} ({NUM[k]}): {v},\n" for k, v in cd["special"].items()))).encode(), ""
        def macho(seed, n=1):  # thin: magic + body; fat: big-endian fat header with n 16 KiB-aligned slices
            body = lambda i: b"\xcf\xfa\xed\xfe" + bytes((seed + i + j) % 251 for j in range(5000 + 700 * i))
            if n == 1: return body(0)
            hdr = b"\xca\xfe\xba\xbe" + struct.pack(">I", n); out = b""; off = 16384; sl = []
            for i in range(n): sl.append(body(i)); hdr += struct.pack(">5I", 7 + i, 3, off, len(sl[-1]), 14); off += (len(sl[-1]) + 16383) // 16384 * 16384
            out = hdr.ljust(16384, b"\0")
            for b_ in sl: out += b_.ljust((len(b_) + 16383) // 16384 * 16384, b"\0")
            return out
        def sign(exe, info=None, res=None, adhoc=True, ents=()):  # register a signature over the file as it is now; returns the cdhash of each slice
            data = open(exe, "rb").read(); out = []
            for i, (off, size) in enumerate(slices(exe)):
                blob = data[off:off + size][:size - 300 if size > 300 else size]; lim = len(blob)
                cd = {"adhoc": adhoc, "limit": lim, "pages": [sha(blob[j:j + 4096]) for j in range(0, lim, 4096)], "special": {}}
                if info: cd["special"]["Info"] = sha(open(info, "rb").read())
                if res: cd["special"]["Resources"] = sha(open(res, "rb").read())
                cd["special"]["Application"] = "0" * 64
                for k in ents: cd["special"][k] = cd.setdefault("blobs", {})[NUM[k]] = sha(k.encode())  # embedded blob and slot digest agree
                db[(exe, i if len(slices(exe)) > 1 else None)] = cd
                out.append(hashlib.sha256(repr(sorted(cd.items())).encode()).hexdigest()[:40])
            return out
        def seal(bundle, files, nested=(), n=1, adhoc=True, ents=()):  # build and sign a macOS bundle `bundle` (Contents/ layout); nested = [(rel path in Contents, cdhashes)]
            c = bundle + "/Contents"; name = os.path.basename(bundle).split(".")[0]
            os.makedirs(c + "/MacOS", exist_ok=True); os.makedirs(c + "/_CodeSignature", exist_ok=True)
            plistlib.dump({"CFBundleExecutable": name}, open(c + "/Info.plist", "wb")); open(f"{c}/MacOS/{name}", "wb").write(macho(len(name), n))
            for k, v in files.items(): os.makedirs(os.path.dirname(f"{c}/{k}"), exist_ok=True); open(f"{c}/{k}", "wb").write(v)
            ent = {k: {"hash2": hashlib.sha256(v).digest()} for k, v in files.items()}
            for rel, cds in nested: ent[rel] = {"cdhash": bytes.fromhex(cds[0]), "requirement": " or ".join(f'(cdhash H"{h}")' for h in cds)}
            plistlib.dump({"files2": ent, "rules2": {"^.*": True, "^Info\\.plist$": {"omit": True, "weight": 20.0}, "^(Helpers|XPCServices|PlugIns|Library/LoginItems)/": {"nested": True, "weight": 10.0}}},
                          open(c + "/_CodeSignature/CodeResources", "wb"))
            return sign(f"{c}/MacOS/{name}", c + "/Info.plist", c + "/_CodeSignature/CodeResources", adhoc, ents)
        def build(app):  # fat app, nested XPC service (fat) with a resource, nested bare fat helper
            xpc = seal(app + "/Contents/XPCServices/Svc.xpc", {"Resources/s.dat": b"svc"}, n=2)
            os.makedirs(app + "/Contents/Helpers"); open(app + "/Contents/Helpers/h", "wb").write(macho(9, 2)); hc = sign(app + "/Contents/Helpers/h")
            return seal(app, {"Resources/a.nib": b"nib"}, [("XPCServices/Svc.xpc", xpc), ("Helpers/h", hc)], n=2, ents=("Entitlements", "DER Entitlements", "RequirementSet"))
        def must_fail(app, msg):
            try: verify(app, None, fake); raise AssertionError("tamper accepted: " + msg)
            except Reject as e: assert msg in str(e), (msg, str(e))
        def fresh(name):
            app = f"{t}/{name}/A.app"; build(app); return app
        def poke(path, off, delta=1):  # change one byte
            d = bytearray(open(path, "rb").read()); d[off] ^= delta; open(path, "wb").write(bytes(d))
        # macOS layout, fat executables, nested code: accepted
        app = fresh("ok"); rep = verify(app, None, fake)
        assert rep["layout"] == "macos" and rep["slices"] == 2 and set(rep["nested"]) == {"XPCServices/Svc.xpc", "Helpers/h"} and rep["nested"]["XPCServices/Svc.xpc"]["cdhashes"] and rep["sealed_files"] == 3, rep
        assert verify(app, "A", fake)["executable"] == "A"
        # 8.INIX-271: a stapled ticket (Contents/CodeResources) is not an unsealed file; the same name elsewhere still is
        a = fresh("tk"); open(a + "/Contents/CodeResources", "wb").write(b"ticket"); assert verify(a, None, fake)["layout"] == "macos"
        a = fresh("tk2"); open(a + "/Contents/Resources/CodeResources", "wb").write(b"ticket"); must_fail(a, "Resources/CodeResources")
        # each tamper below is rejected for its own reason
        a = fresh("t1"); poke(a + "/Contents/MacOS/A", 16384 + 16384 + 100); must_fail(a, "A slice 1: executable pages differ")  # x86 slice only
        a = fresh("t2"); poke(a + "/Contents/MacOS/A", 16384 + 100); must_fail(a, "A slice 0: executable pages differ")
        a = fresh("t3"); open(a + "/Contents/Info.plist", "ab").write(b" "); must_fail(a, "Info slot differs")
        a = fresh("t4"); open(a + "/Contents/_CodeSignature/CodeResources", "ab").write(b" "); must_fail(a, "Resources slot differs")
        a = fresh("t5"); open(a + "/Contents/Resources/a.nib", "ab").write(b"x"); must_fail(a, "sealed file changed: Resources/a.nib")
        a = fresh("t6"); os.remove(a + "/Contents/Resources/a.nib"); must_fail(a, "sealed file missing: Resources/a.nib")
        a = fresh("t7"); open(a + "/Contents/Resources/extra", "w").write("x"); must_fail(a, "not sealed")
        a = fresh("t8"); os.makedirs(a + "/Contents/PlugIns/P.bundle/Contents"); open(a + "/Contents/PlugIns/P.bundle/Contents/x", "w").write("x"); must_fail(a, "PlugIns/P.bundle/Contents/x")  # unsealed nested bundle
        a = fresh("t9"); poke(a + "/Contents/XPCServices/Svc.xpc/Contents/MacOS/Svc", 16384 + 16384 + 50); must_fail(a, "Svc slice 1: executable pages differ")
        a = fresh("t10"); open(a + "/Contents/XPCServices/Svc.xpc/Contents/Resources/s.dat", "ab").write(b"x"); must_fail(a, "sealed file changed: Resources/s.dat")
        a = fresh("t11"); poke(a + "/Contents/Helpers/h", 16384 + 20); must_fail(a, "h slice 0: executable pages differ")
        a = fresh("t12"); shutil.rmtree(a + "/Contents/XPCServices/Svc.xpc"); must_fail(a, "sealed nested code missing: XPCServices/Svc.xpc")
        a = fresh("t13"); open(a + "/Contents/XPCServices/Svc.xpc/Contents/Info.plist", "ab").write(b" "); must_fail(a, "Svc slice 0: Info slot differs")
        # nested code replaced by a consistently re-signed copy: its own checks pass, the outer cdhash no longer matches
        a = fresh("t14"); open(a + "/Contents/Helpers/h", "wb").write(macho(77, 2)); sign(a + "/Contents/Helpers/h"); must_fail(a, "nested code changed or re-signed: Helpers/h")
        a = fresh("t15"); seal(a + "/Contents/XPCServices/Svc.xpc", {"Resources/s.dat": b"other"}, n=2); must_fail(a, "nested code changed or re-signed: XPCServices/Svc.xpc")
        # one slice dropped from the nested requirement; one slice unsigned; one not ad hoc; a thin copy of a fat executable
        a = fresh("t16"); p = a + "/Contents/_CodeSignature/CodeResources"; cr = plistlib.load(open(p, "rb")); e = cr["files2"]["Helpers/h"]
        e["requirement"] = e["requirement"].split(" or ")[0]; plistlib.dump(cr, open(p, "wb")); sign(a + "/Contents/MacOS/A", a + "/Contents/Info.plist", p); must_fail(a, "nested code changed or re-signed: Helpers/h")
        a = fresh("t17"); del db[(a + "/Contents/MacOS/A", 1)]; must_fail(a, "no code signature")
        a = fresh("t18"); db[(a + "/Contents/MacOS/A", 1)]["adhoc"] = False; must_fail(a, "A slice 1: signature is not ad hoc")
        a = fresh("t19"); d = open(a + "/Contents/MacOS/A", "rb").read(); open(a + "/Contents/MacOS/A", "wb").write(d[16384:16384 + 5000]); must_fail(a, "no code signature")  # slice 0 only, thin, unsigned as thin
        a = fresh("t20"); os.remove(a + "/Contents/_CodeSignature/CodeResources"); must_fail(a, "no Contents/_CodeSignature/CodeResources")
        # 3.INIX-194: Entitlements, DER Entitlements and RequirementSet slots against the embedded blobs; SHA-1 CodeDirectories; the legacy SHA-1 files table
        X = "/Contents/MacOS/A"
        a = fresh("e0"); assert {"Entitlements", "DER Entitlements", "RequirementSet"} <= set(verify(a, None, fake)["special"])
        for n, name, why in ((5, "Entitlements", "entitlements"), (7, "DER Entitlements", "entitlements"), (2, "RequirementSet", "requirements")):
            a = fresh(f"e{n}"); db[(a + X, 1)]["blobs"][n] = "f" * 64; must_fail(a, f"A slice 1: {name} blob differs from the CodeDirectory slot digest ({why} changed after signing)")
        a = fresh("e8"); del db[(a + X, 0)]["blobs"][5]; must_fail(a, "A slice 0: Entitlements slot is set but the signature has no Entitlements blob")
        a = fresh("e9"); db[(a + X, 0)]["special"].pop("DER Entitlements"); must_fail(a, "A slice 0: DER Entitlements blob is not covered by a CodeDirectory slot")
        a = fresh("e10"); db[(a + X, 1)]["sha1"] = True; must_fail(a, "A: SHA-1 CodeDirectory")
        a = fresh("e11"); db[(a + X, 0)]["blobs"][4096] = "1" * 64; must_fail(a, "A slice 0: alternate CodeDirectory (slot 4096) present")
        for name, mut, msg in (("l1", lambda p, c: c["files"].update({"Resources/a.nib": hashlib.sha1(b"nib").digest()}), None), ("l2", lambda p, c: c["files"].update({"Resources/a.nib": bytes(20)}), "legacy files (SHA-1) entry changed: Resources/a.nib"),
                               ("l3", lambda p, c: c["files"].update({"Resources/gone": hashlib.sha1(b"x").digest()}), "legacy files entry missing: Resources/gone"),
                               ("l4", lambda p, c: c["files"].update({"Resources/gone": {"hash": bytes(20), "optional": True}}), None)):
            a = fresh(name); p = a + "/Contents/_CodeSignature/CodeResources"; cr = plistlib.load(open(p, "rb")); cr["files"] = {}; mut(p, cr); plistlib.dump(cr, open(p, "wb")); sign(a + X, a + "/Contents/Info.plist", p, ents=("Entitlements", "DER Entitlements", "RequirementSet"))
            if msg: must_fail(a, msg)
            else: verify(a, None, fake)  # a correct entry, and an optional one that is absent, are accepted
        # CodeResources path traversal and invalid CFBundleExecutable must be rejected without reading outside the bundle
        for i, (tbl, rel, val) in enumerate((
            ("files2", "/etc/hostname", {"hash2": bytes(32)}),
            ("files2", "../outside", {"hash2": bytes(32)}),
            ("files", "/etc/hostname", bytes(20)),
            ("files", "../outside", bytes(20)),
        )):
            a = fresh(f"trav{i}"); p = a + "/Contents/_CodeSignature/CodeResources"; cr = plistlib.load(open(p, "rb"))
            cr.setdefault(tbl, {})[rel] = val; plistlib.dump(cr, open(p, "wb"))
            sign(a + X, a + "/Contents/Info.plist", p, ents=("Entitlements", "DER Entitlements", "RequirementSet"))
            must_fail(a, "invalid CodeResources path")
        for i, bad_exe in enumerate(("", ".", "..", "../escape", "/bin/sh", "sub\\bin")):
            bdir = f"{t}/badexe{i}/B.app"; os.makedirs(bdir); plistlib.dump({"CFBundleExecutable": bad_exe}, open(bdir + "/Info.plist", "wb"))
            try: layout(bdir); raise AssertionError(f"bad CFBundleExecutable accepted: {bad_exe!r}")
            except Reject as e: assert "invalid executable name" in str(e), (bad_exe, str(e))
        # flat (iOS) layout, thin executable: the original checks still hold
        flat = t + "/F.app"; os.makedirs(flat + "/_CodeSignature"); open(flat + "/F", "wb").write(macho(3)); open(flat + "/Assets.car", "wb").write(b"car")
        plistlib.dump({"CFBundleExecutable": "F"}, open(flat + "/Info.plist", "wb"))
        plistlib.dump({"files2": {"Assets.car": {"hash2": hashlib.sha256(b"car").digest()}}, "rules2": {"^.*": True, "^Info\\.plist$": {"omit": True, "weight": 20.0}}}, open(flat + "/_CodeSignature/CodeResources", "wb"))
        sign(flat + "/F", flat + "/Info.plist", flat + "/_CodeSignature/CodeResources"); rep = verify(flat, "F", fake); assert rep["layout"] == "flat" and rep["slices"] == 1 and rep["sealed_files"] == 1, rep
        open(flat + "/Assets.car", "ab").write(b"x"); must_fail(flat, "sealed file changed: Assets.car")
        poke(flat + "/F", 100); open(flat + "/Assets.car", "wb").write(b"car"); must_fail(flat, "executable pages differ")
        # 8.INIX-254: the symlink skeleton of a versioned framework (no signatures needed)
        def fw(name):
            f = f"{t}/{name}/F.framework"; os.makedirs(f + "/Versions/A/Resources")
            plistlib.dump({"CFBundleExecutable": "F"}, open(f + "/Versions/A/Resources/Info.plist", "wb")); open(f + "/Versions/A/F", "wb").write(b"x")
            for l, to in (("Versions/Current", "A"), ("F", "Versions/Current/F"), ("Resources", "Versions/Current/Resources")): os.symlink(to, f"{f}/{l}")
            return f
        def skel_fail(f, msg):
            try: check_versioned(f); raise AssertionError("accepted: " + msg)
            except Reject as e: assert msg in str(e), (msg, str(e))
        f = fw("v0"); check_versioned(f); assert versioned(f) and layout(f)[1] == f + "/Versions/A/F" and layout(f)[2] == f + "/Versions/A/Resources/Info.plist"
        f = fw("v1"); open(f + "/extra", "w").write("x"); skel_fail(f, "unsealed contents in the framework root")
        f = fw("v2"); os.remove(f + "/F"); open(f + "/F", "w").write("x"); skel_fail(f, "unsealed contents in the framework root: F")
        f = fw("v3"); os.remove(f + "/Resources"); skel_fail(f, "root symlink Resources missing")
        f = fw("v4"); os.remove(f + "/Resources"); os.symlink("../../x", f + "/Resources"); skel_fail(f, "does not point into Versions/Current")
        f = fw("v5"); os.remove(f + "/Resources"); os.symlink("Versions/Current/F", f + "/Resources"); skel_fail(f, "Resources is not a directory")
        f = fw("v6"); shutil.copytree(f + "/Versions/A", f + "/Versions/B"); skel_fail(f, "a version that Current does not select")
        f = fw("v7"); os.remove(f + "/Versions/Current"); os.symlink("../A", f + "/Versions/Current")
        try: layout(f); raise AssertionError("path in Current accepted")
        except Reject: pass
        f = fw("v8"); os.remove(f + "/Versions/Current"); os.symlink("Z", f + "/Versions/Current"); skel_fail(f, "is not a version directory")
    dual_test()
    print("self-test ok")


def dual_test():
    """8.INIX-268: a watchOS device slice with a SHA-1 primary and a SHA-256 alternate CodeDirectory, built by hand: accepted, then one mutant per rule."""
    LIM = 128   # code limit and signature offset; the code is the Mach-O header and load commands padded with zeros
    def lcs(sig_len):
        return struct.pack("<4I", LC_CODE_SIGNATURE, 16, LIM, sig_len) + struct.pack("<6I", LC_BUILD_VERSION, 24, PLATFORM_WATCHOS, 10 << 16, 27 << 16, 0)
    def cd(htype, code, req, flags=2):
        hs, algo = (20, "sha1") if htype == 1 else (32, "sha256"); h = lambda b: hashlib.new(algo, b).digest()[:hs]; ident = b"w.x\0"
        ioff = 88; hoff = ioff + len(ident) + 2 * hs; pages = [h(code[j:j + 64]) for j in range(0, LIM, 64)]
        head = struct.pack(">IIIIIIIBBBBI", 0x20400, flags, hoff, ioff, 2, len(pages), LIM, hs, htype, 0, 6, 0) + bytes(44)   # to offset 88: scatter, team, 64-bit limit, execSeg
        blob = head[:ioff - 8] + ident + h(req) + bytes(hs) + b"".join(pages)   # special slots, lowest address first: 2 (RequirementSet), 1 (Info, unset)
        return struct.pack(">II", 0xFADE0C02, 8 + len(blob)) + blob
    def make(alt=2, alt_flags=2, req=b"RS"):
        reqb = struct.pack(">II", 0xFADE0C01, 8 + len(req)) + req; sig_len = 0
        for _ in range(2):   # the signature length goes into the header, which the page digests cover: build until it is stable
            hdr = struct.pack("<7I", 0xFEEDFACE, 0x0200000C, 0, 2, 2, 40, 0) + lcs(sig_len); code = hdr + bytes(LIM - len(hdr))
            parts = [(0, cd(1, code, reqb)), (2, reqb), (0x1000, cd(alt, code, reqb, alt_flags))]; idx = 12 + 8 * len(parts); out = table = b""
            for t, b in parts: table += struct.pack(">II", t, idx + len(out)); out += b
            sb = struct.pack(">III", 0xFADE0CC0, idx + len(out), len(parts)) + table + out; sig_len = len(sb)
        return code + sb, reqb
    good, reqb = make(); plat, sb = macho_signature(good); assert plat == PLATFORM_WATCHOS and sb, (plat, sb)
    h, n = check_dual(good, "t", None, None, True); assert len(h) == 40 and n == 2, (h, n)
    def bad(sl, msg, adhoc=True):
        try: check_dual(sl, "t", None, None, adhoc); raise AssertionError("accepted: " + msg)
        except Reject as e: assert msg in str(e), (msg, str(e))
    bad(good, "an identity signature was expected", adhoc=False)
    x = bytearray(good); x[100] ^= 1; bad(bytes(x), "executable pages differ")
    bad(make(alt=1)[0], "hash type 1, expected 2")
    x = bytearray(good); x[good.index(reqb) + 8] ^= 1; bad(bytes(x), "RequirementSet blob differs")
    bad(make(alt_flags=0)[0], "differ in flags")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--self-test", action="store_true"); ap.add_argument("--rcodesign"); ap.add_argument("--executable", help="default: CFBundleExecutable"); ap.add_argument("--identity", action="store_true", help="10.INIX-755: expect an identity signature (not ad hoc), as the stand-in codesign --verify needs for a released app"); ap.add_argument("app", nargs="?")
    a = ap.parse_args()
    if a.self_test: self_test(); sys.exit(0)
    try: print(json.dumps(verify(a.app, a.executable, a.rcodesign, want_adhoc=not a.identity), indent=1))
    except Reject as e: print("REJECT:", e); sys.exit(1)
