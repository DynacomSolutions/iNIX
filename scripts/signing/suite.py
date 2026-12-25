#!/usr/bin/env python3 -I
"""Consolidated signing verification suite (8.INIX-040): sign a lab bundle per target, verify it, tamper with it, and require every tamper class to be rejected.

  suite.py run --rcodesign BIN --labs DIR --work DIR --out RESULTS.json     DIR holds ios/ tvos/ macos/ watchos/ visionos/, each with one unsigned or linker-signed .app
  suite.py --self-test                                                       offline: canned rcodesign output, byte-poke helpers, signing plan, committed results

Signers: `adhoc` and `identity` (a throwaway development certificate from fake_apple.py, never a real Apple identity). Per Mach-O slice the suite checks the CodeDirectory pages and the
Info and Resources slots (adhoc.py), the exact CodeDirectory flags, the XML and DER entitlements blobs against the CodeDirectory slot digests and against the expected dictionary, the
RequirementSet slot, and, for an identity, the CMS signature (openssl cms against the throwaway root and `rcodesign verify`). Sealed resources, unsealed files and nested bundles,
frameworks, extensions and bare helpers come from adhoc.py. Nothing here is Apple's `codesign --verify` (`run --export DIR` writes the bundles for scripts/signing/vm_codesign.sh, 8.INIX-253); see docs/research/inix-253-255-signing-suite.md.

8.INIX-254: the macOS lab gets a framework in Apple's Versions/A layout (`stage_versioned_framework`), signed at Versions/A and checked by adhoc.check_versioned. 8.INIX-255: every app and extension of the iOS family
embeds a throwaway `embedded.mobileprovision` before signing; the identity bundles are checked with check.py against the entitlements parsed from their own signature.
"""
import argparse, contextlib, io, json, os, plistlib, re, shutil, struct, subprocess, sys, tarfile, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adhoc, check
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../lib"))
import board_refs  # rows of TASKS.md by old or new id (scripts/lib/board_refs.py)
from adhoc import Reject, run_rc

SUFFIXES = (".app", ".appex", ".xpc", ".framework", ".bundle")
TARGETS = ("ios", "tvos", "macos", "watchos", "visionos")
SIGNERS = ("adhoc", "identity")
RESTRICTED = "adhoc-restricted"  # 3.INIX-298: the ad hoc signer again, through the codesign stand-in with `--options restrict,linker-signed` and launch and library constraints on the root
STANDIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "swiftbuild/standins")
CONSTRAINTS = {"self": ("--launch-constraint-self", {"signing-identifier": "org.example.lab", "is-init-proc": True}, 8), "library": ("--library-constraint", {"team-identifier": "TESTTEAM01"}, 11)}
MAGICS = {b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"}
TEAM = "TESTTEAM01"
# Platform values of Apple profiles; the iOS family embeds `embedded.mobileprovision`. Apple's own App Store profiles for a watch app and a visionOS app read ['iOS', 'xrOS', 'visionOS']: there is no
# watchOS value (8.INIX-268, docs/research/inix-268-watch-vision-compare.md), so a watch app's profile says iOS.
PLATFORM = {"ios": "iOS", "tvos": "tvOS", "watchos": "iOS", "visionos": "xrOS"}
PROFILE_ENTS = {"com.apple.security.application-groups": ["group.org.example.lab"]}
UDID = "00000000-0000000000000001"
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def is_macho(p):
    try:
        with open(p, "rb") as f: return os.path.isfile(p) and not os.path.islink(p) and f.read(4) in MAGICS
    except OSError: return False


def items(app):
    """{relative path: kind} of the root ("" : .app), every nested bundle (kind = its suffix) and every Mach-O that is not a bundle executable (kind `bare`)."""
    out = {"": ".app"}; exes = set()
    for r, ds, _ in os.walk(app):
        for d in ds:
            if d.endswith(SUFFIXES): out[os.path.relpath(os.path.join(r, d), app)] = os.path.splitext(d)[1]
    for rel in list(out):
        try: exes.add(os.path.realpath(adhoc.layout(os.path.join(app, rel))[1]))
        except Reject: pass
    for r, _, fs in os.walk(app):
        for f in fs:
            p = os.path.join(r, f)
            if is_macho(p) and os.path.realpath(p) not in exes: out[os.path.relpath(p, app)] = "bare"
    return out


def expected_ents(target, kind, signer):
    """The entitlements dictionary an item of this kind is signed with, or None for none."""
    if kind in (".framework", ".bundle"): return None
    if target == "macos": return {"com.apple.security.app-sandbox": True, **({"com.apple.security.inherit": True} if kind == "bare" else {"com.apple.security.network.client": True})}
    d = {"com.apple.security.application-groups": ["group.org.example.lab"]}
    if signer == "identity": d.update({"application-identifier": TEAM + ".org.example.lab", "com.apple.developer.team-identifier": TEAM, "get-task-allow": True})
    return d


def expected_flags(target, signer, restricted=False):
    """Exact CodeDirectory flag names: hardened runtime on macOS only (Swift Build never sets it for the iOS family), ADHOC only for the ad hoc signer, RESTRICT and LINKER_SIGNED for the restricted variant."""
    return ({"RUNTIME"} if target == "macos" else set()) | ({"ADHOC"} if signer == "adhoc" else set()) | ({"RESTRICT", "LINKER_SIGNED"} if restricted else set())


def sign_args(rc, target, signer, kind, ident, workdir, flags=None, name="item"):
    a = [rc, "sign"] + (["--exclude", "**"] if kind != "bare" else [])
    fl = flags if flags is not None else (["runtime"] if target == "macos" else [])
    for f in fl: a += ["--code-signature-flags", f]
    e = expected_ents(target, kind, signer)
    if e is not None:
        p = os.path.join(workdir, name + ".ent.plist"); plistlib.dump(e, open(p, "wb")); a += ["-e", p]
    if signer == "identity": a += ["--p12-file", ident["p12"], "--p12-password-file", ident["pw"], "--certificate-der-file", ident["chain"], "--timestamp-url", "none"]
    return a


def make_profile(ident, target, cert=None, ents=PROFILE_ENTS, days=365):
    """A throwaway development profile (fake_apple.download_profile) with a wildcard App ID, the lab's app group and one device."""
    f = ident["fake"]; f.register_device(UDID, "Lab device")
    return f.download_profile("*", "development", cert or ident["cert"], udids=[UDID], entitlements=ents, days=days, platform=PLATFORM[target])


def embed_profile(app, its, profile):
    """8.INIX-255: `embedded.mobileprovision` in every app and extension of the iOS family, before signing, so CodeResources seals it."""
    for rel, kind in its.items():
        if kind in (".app", ".appex"): shutil.copy(profile, os.path.join(app, rel, "embedded.mobileprovision"))


def sign_path(p):
    """What `rcodesign sign` is given for a bundle: a versioned framework is signed at its current version (Versions/A), where rcodesign applies the flags and writes _CodeSignature."""
    return os.path.join(p, "Versions", os.readlink(os.path.join(p, "Versions/Current"))) if adhoc.versioned(p) else p


def sign_restricted(rc, target, kind, path, workdir, name, root):
    """3.INIX-298: sign one item as `codesign -s - -o [runtime,]restrict,linker-signed [--launch-constraint-self F --library-constraint F]` through the stand-in (codesign.py), which maps
    the options to rcodesign and sets the two bits afterwards. The root also gets the launch-on-self and library constraints. shortcut: a versioned framework is signed at Versions/A with rcodesign and
    cdflags.py (the stand-in finds no Info.plist there), upgrade when the stand-in follows Versions/Current."""
    sys.path.insert(0, STANDIN)
    import cdflags
    if adhoc.versioned(path):
        r = subprocess.run(sign_args(rc, target, "adhoc", kind, None, workdir, name=name) + [sign_path(path)], capture_output=True, text=True)
        if not r.returncode: cdflags.set_flags(adhoc.layout(path)[1], cdflags.RESTRICT | cdflags.LINKER_SIGNED)
        return r
    a = ["python3", "-I", os.path.join(STANDIN, "codesign.py"), "-s", "-", "-o", ",".join((["runtime"] if target == "macos" else []) + ["restrict", "linker-signed"])]
    e = expected_ents(target, kind, "adhoc")
    if e is not None:
        ep = os.path.join(workdir, name + ".ent.plist"); plistlib.dump(e, open(ep, "wb")); a += ["--entitlements", ep]
    for k, (opt, body, _) in (CONSTRAINTS.items() if root else ()):
        cp = os.path.join(workdir, f"{k}.constraint.plist"); plistlib.dump(body, open(cp, "wb")); a += [opt, cp]
    return subprocess.run(a + [path], capture_output=True, text=True, env=dict(os.environ, INIX_RCODESIGN=rc))


def sign_tree(rc, target, app, signer, ident, workdir, restricted=False):
    """Sign every nested item first (deepest first, one call per path, bundles shallow), the root last."""
    its = items(app)
    if signer == "identity" and target in PLATFORM: embed_profile(app, its, make_profile(ident, target))
    for i, rel in enumerate(sorted(its, key=lambda r: (-r.count("/"), r))):
        r = sign_restricted(rc, target, its[rel], os.path.join(app, rel), workdir, f"i{i}", rel == "") if restricted else subprocess.run(sign_args(rc, target, signer, its[rel], ident, workdir, name=f"i{i}") + [sign_path(os.path.join(app, rel))], capture_output=True, text=True)
        if r.returncode: raise Reject(f"signing {rel or '.'} failed: {r.stderr.strip().splitlines()[-1:]}")


def parse_info(text):
    """One dict per Mach-O slice of `rcodesign print-signature-info`: signed, flags (set of names), blobs {slot number: sha256}, digests {slot number: sha256}, ents, der (dicts or None)."""
    out = []
    for ent in re.split(r"(?m)^- path: ", text)[1:]:
        d = {"signed": not re.search(r"(?m)^\s+signature: null", ent), "flags": set(), "blobs": {}, "digests": {}, "ents": None, "der": None}
        if d["signed"]:
            m = re.search(r"flags: CodeSignatureFlags\(([^)]*)\)", ent); d["flags"] = set(re.findall(r"[A-Z][A-Z_]+", m.group(1))) if m else set()
            for m in re.finditer(r"- slot: [\w ]+ \((\d+)\)\n\s+magic: \w+\n\s+length: \d+\n\s+sha1: \w+\n\s+sha256: (\w+)", ent): d["blobs"][int(m.group(1))] = m.group(2)
            for m in re.finditer(r"- '[\w ]+ \((\d+)\): ([0-9a-f]{64})'", ent): d["digests"][int(m.group(1))] = m.group(2)
            for key, nxt in (("ents", "entitlements_plist"), ("der", "entitlements_der_plist")):
                m = re.search(r"\n\s+%s:\n(.*?)(?=\n\s+[a-z_]+:)" % nxt, ent, re.S)
                if m:
                    lines = [re.sub(r"^\s*- ", "", l) for l in m.group(1).split("\n")]
                    lines = [l[1:-1].replace("''", "'") if l.startswith("'") and l.endswith("'") else l for l in lines]
                    try: d[key] = plistlib.loads("\n".join(lines).encode())
                    except Exception: d[key] = "unparseable"  # a corrupted blob; the slot digest check reports it first
        out.append(d)
    return out


def check_slice(d, tag, target, signer, kind, has_requirements=True, restricted=False, constraints=()):
    """Policy checks on one parsed slice; Reject with the first problem. constraints: the DER constraint slots (8 to 11) the slice must carry, and only those, each matching its CodeDirectory slot digest."""
    if not d["signed"]: raise Reject(f"{tag}: no code signature")
    if d["flags"] != expected_flags(target, signer, restricted): raise Reject(f"{tag}: CodeDirectory flags {sorted(d['flags'])} != expected {sorted(expected_flags(target, signer, restricted))} (hardened-runtime flag policy)")
    for num in (8, 9, 10, 11):
        if (num in constraints) != (num in d["blobs"]): raise Reject(f"{tag}: constraint slot {num} {'missing' if num in constraints else 'present, none expected'}")
        if num in constraints and d["digests"].get(num) != d["blobs"][num]: raise Reject(f"{tag}: constraint slot {num} blob differs from the CodeDirectory slot digest (constraint changed after signing)")
    want = expected_ents(target, kind, signer)
    for name, num, key in (("Entitlements", 5, "ents"), ("DER Entitlements", 7, "der")):
        if want is None:
            if num in d["blobs"] or d["digests"].get(num, "0" * 64) != "0" * 64: raise Reject(f"{tag}: {name} present, none expected")
            continue
        if num not in d["blobs"]: raise Reject(f"{tag}: no {name} blob")
        if d["digests"].get(num) != d["blobs"][num]: raise Reject(f"{tag}: {name} blob differs from the CodeDirectory slot digest (entitlements changed after signing)")
        if d[key] != want: raise Reject(f"{tag}: {name} {d[key]} != expected {want}")
    if has_requirements and 2 in d["blobs"] and d["digests"].get(2) != d["blobs"][2]: raise Reject(f"{tag}: RequirementSet blob differs from the CodeDirectory slot digest")


def cms_check(rc, exe, idx, root, work):
    """Identity only: the CMS signature must verify over the CodeDirectory with openssl (chain to the throwaway root) and rcodesign must agree."""
    ix = [] if idx is None else ["--universal-index", str(idx)]
    cms, cd = run_rc(rc, ["extract", "cms-raw"] + ix + [exe]), run_rc(rc, ["extract", "code-directory-raw"] + ix + [exe])
    if not cms: raise Reject(f"{os.path.basename(exe)}: no CMS signature")
    c, b = os.path.join(work, "cms.der"), os.path.join(work, "cd.bin"); open(c, "wb").write(cms); open(b, "wb").write(cd)
    r = subprocess.run(["openssl", "cms", "-verify", "-inform", "DER", "-in", c, "-content", b, "-binary", "-CAfile", root, "-purpose", "any", "-ignore_critical", "-out", os.devnull], capture_output=True, text=True)
    if r.returncode: raise Reject(f"{os.path.basename(exe)}: CMS signature does not verify against the root ({(r.stderr.strip().splitlines() or ['openssl failed'])[-1][-90:]})")


def rc_verify(rc, exe):
    r = subprocess.run([rc, "verify", exe], capture_output=True, text=True)
    if r.returncode or "no problems detected" not in r.stdout + r.stderr: raise Reject(f"{os.path.basename(exe)}: rcodesign verify reports problems")


def check_profile(app, rel, d, ident, work):
    """8.INIX-255: the bundle embeds a profile, CodeResources seals it, and scripts/signing/check.py accepts the entitlements the binary was signed with (slice 0, parsed from its
    signature) against that profile for this bundle id, the throwaway signing certificate and the throwaway root. Returns the capability list."""
    b = os.path.join(app, rel); root, _, info, _ = adhoc.layout(b); tag = rel or "."
    pp = os.path.join(root, "embedded.mobileprovision")
    if not os.path.isfile(pp): raise Reject(f"{tag}: no embedded.mobileprovision")
    if "hash2" not in plistlib.load(open(os.path.join(root, "_CodeSignature/CodeResources"), "rb"))["files2"].get("embedded.mobileprovision", {}): raise Reject(f"{tag}: embedded.mobileprovision is not sealed by CodeResources")
    if not isinstance(d["ents"], dict): raise Reject(f"{tag}: signed entitlements unreadable")
    ep = os.path.join(work, "signed.ent.plist"); plistlib.dump(d["ents"], open(ep, "wb")); out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = check.main(["--cert", ident["cert"], "--intermediate", ident["wwdr"], "--profile", pp, "--root", ident["root"], "--bundle-id", plistlib.load(open(info, "rb"))["CFBundleIdentifier"], "--entitlements", ep])
    if code: raise Reject(f"{tag}: profile check rejected: {check.LAST}")
    return json.loads(out.getvalue())["capabilities"]


def verify_app(rc, target, app, signer, root, work, ident=None, restricted=False):
    """Structure (adhoc.py), then every Mach-O slice. Returns a report; Reject on the first problem."""
    adhoc_mode = signer == "adhoc"; profiles = signer == "identity" and target in PLATFORM and ident is not None; caps = set()
    rep = adhoc.verify(app, None, rc, adhoc_mode); its = items(app); slices_n = 0; kinds = {}
    for rel, kind in sorted(its.items()):
        exe = adhoc.layout(os.path.join(app, rel))[1] if kind != "bare" else os.path.join(app, rel)
        if not is_macho(exe): raise Reject(f"{rel or '.'}: executable missing")
        sl = adhoc.slices(exe); r = subprocess.run([rc, "print-signature-info", exe], capture_output=True, text=True)
        if r.returncode: raise Reject(f"{rel or '.'}: rcodesign print-signature-info failed")
        infos = parse_info(r.stdout)
        if len(infos) != len(sl): raise Reject(f"{rel or '.'}: slice count differs from the file")
        for i, d in enumerate(infos):
            tag = f"{os.path.basename(exe)} slice {i}" if len(sl) > 1 else os.path.basename(exe)
            if not adhoc_mode: cms_check(rc, exe, i if len(sl) > 1 else None, root, work)
            check_slice(d, tag, target, signer, kind, restricted=restricted, constraints=[c[2] for c in CONSTRAINTS.values()] if restricted and rel == "" else ()); slices_n += 1
            if profiles and i == 0 and kind in (".app", ".appex"): caps |= set(check_profile(app, rel, d, ident, work))
        if not adhoc_mode: rc_verify(rc, exe)
        kinds[kind] = kinds.get(kind, 0) + 1
    return {"items": len(its), "kinds": kinds, "slices": slices_n, "sealed_files": rep["sealed_files"], "nested_sealed": sorted(rep["nested"]), **({"profile_capabilities": sorted(caps)} if profiles else {})}


def poke(path, magic, rel, delta=1, nth=0):
    """Flip bits in the byte `rel` after the first (`nth` + 1) occurrence of `magic` (`rel` < 0: that far before the end of the blob whose length follows the magic)."""
    d = bytearray(open(path, "rb").read()); i = -1
    for _ in range(nth + 1): i = d.find(magic, i + 1)
    if i < 0: raise Reject(f"{path}: no blob {magic.hex()}")
    d[i + (rel if rel >= 0 else struct.unpack(">I", d[i + 4:i + 8])[0] + rel)] ^= delta; open(path, "wb").write(bytes(d))


def flip_at(path, off):
    d = bytearray(open(path, "rb").read()); d[off] ^= 1; open(path, "wb").write(bytes(d))

def append(path): open(path, "ab").write(b" ")


def edit_plist(path):
    """Change the last character of CFBundleIdentifier in place (same length, so a binary plist stays parseable)."""
    d = open(path, "rb").read(); v = plistlib.loads(d)["CFBundleIdentifier"].encode(); assert d.count(v) >= 1, path
    open(path, "wb").write(d.replace(v, v[:-1] + (b"x" if v[-1:] != b"x" else b"y"), 1))
CD, ENT, DER, CMS = b"\xfa\xde\x0c\x02", b"\xfa\xde\x71\x71", b"\xfa\xde\x71\x72", b"\xfa\xde\x0b\x01"
DERCON = b"\xfa\xde\x81\x81"  # DER launch and library constraint blobs: slot 8 comes before slot 11 in the SuperBlob


def cases(app, target, signer, restricted=False):
    """[(class, name, mutate(dir, rc, ident, work), tokens)]: every tamper class that applies; tokens: substrings of which one must appear in the rejection."""
    its = items(app)
    root_exe = adhoc.layout(app)[1]; rel_exe = os.path.relpath(root_exe, app); infop = os.path.relpath(adhoc.layout(app)[2], app)
    res = os.path.relpath(os.path.join(adhoc.layout(app)[0], "_CodeSignature/CodeResources"), app)
    sealed = [k for k, v in plistlib.load(open(os.path.join(app, res), "rb"))["files2"].items() if "hash2" in v]
    base = os.path.relpath(adhoc.layout(app)[0], app); base = "" if base == "." else base + "/"
    slice0 = lambda p: adhoc.slices(p)[0][0] + 100
    nested = {}
    for rel, kind in sorted(its.items()):
        if rel: nested.setdefault(kind, rel)
    idn = signer == "identity"; C = []
    C.append(("main-executable", "main-exe-byte", lambda d, *_: flip_at(os.path.join(d, rel_exe), slice0(os.path.join(d, rel_exe))), ["executable pages differ"]))
    C.append(("info-plist", "info-plist-appended", lambda d, *_: edit_plist(os.path.join(d, infop)), ["Info slot differs"]))
    C.append(("code-resources", "coderesources-appended", lambda d, *_: append(os.path.join(d, res)), ["Resources slot differs"]))
    if sealed: C.append(("sealed-resource", "sealed-resource-changed", lambda d, *_: append(os.path.join(d, base + sealed[0])), ["sealed file changed"]))
    C.append(("unsealed-file", "file-added", lambda d, *_: open(os.path.join(d, base + "extra.bin"), "w").write("x"), ["not sealed"]))
    C.append(("entitlements-xml", "entitlements-xml-blob-flipped", lambda d, *_: poke(os.path.join(d, rel_exe), ENT, 40), ["Entitlements blob differs from the CodeDirectory slot digest"]))
    C.append(("entitlements-der", "entitlements-der-blob-flipped", lambda d, *_: poke(os.path.join(d, rel_exe), DER, 30), ["DER Entitlements blob differs from the CodeDirectory slot digest"]))
    C.append(("hardened-runtime-flag", "codedirectory-runtime-flag-toggled", lambda d, *_: poke(os.path.join(d, rel_exe), CD, 13), ["flag policy", "CodeDirectories differ in flags"] + (["CMS signature does not verify"] if idn else [])))
    if restricted:  # 3.INIX-298: each bit and each constraint slot has its own tamper, plus the generic policy above
        C.append(("restrict-flag", "codedirectory-restrict-flag-cleared", lambda d, *_: poke(os.path.join(d, rel_exe), CD, 14, 0x08), ["flag policy"]))
        C.append(("linker-signed-flag", "codedirectory-linker-signed-flag-cleared", lambda d, *_: poke(os.path.join(d, rel_exe), CD, 13, 0x02), ["flag policy"]))
        C.append(("launch-constraint-self", "launch-constraint-self-blob-flipped", lambda d, *_: poke(os.path.join(d, rel_exe), DERCON, 30), ["constraint slot 8 blob differs"]))
        C.append(("library-constraint", "library-constraint-blob-flipped", lambda d, *_: poke(os.path.join(d, rel_exe), DERCON, 30, nth=1), ["constraint slot 11 blob differs"]))
    if idn:
        C.append(("cms-signature", "cms-signature-flipped", lambda d, *_: poke(os.path.join(d, rel_exe), CMS, -10), ["CMS signature does not verify"]))
        C.append(("ad-hoc-downgrade", "root-resigned-ad-hoc", lambda d, rc, ident, w: subprocess.run(sign_args(rc, target, "adhoc", ".app", ident, w) + [d], check=True, capture_output=True), ["signature is ad hoc, an identity signature was expected"]))
    else:
        C.append(("identity-upgrade", "root-resigned-with-identity", lambda d, rc, ident, w: subprocess.run(sign_args(rc, target, "identity", ".app", ident, w) + [d], check=True, capture_output=True), ["signature is not ad hoc"]))
    if idn and target in PLATFORM:  # 8.INIX-255
        pf = lambda d: os.path.join(d, base + "embedded.mobileprovision")
        C.append(("profile-tamper", "profile-byte-flipped", lambda d, *_: flip_at(pf(d), 200), ["sealed file changed"]))
        C.append(("profile-removed", "profile-removed", lambda d, *_: os.remove(pf(d)), ["sealed file missing"]))
        C.append(("profile-swapped", "profile-swapped-for-another-valid-profile", lambda d, rc, ident, w: shutil.copy(make_profile(ident, target), pf(d)), ["sealed file changed"]))
        def resealed(**kw):  # a different profile, then the root re-signed, so the seal is consistent and only the profile rules can object
            def f(d, rc, ident, w):
                shutil.copy(make_profile(ident, target, **{k: v(ident) for k, v in kw.items()}), pf(d)); subprocess.run(sign_args(rc, target, "identity", ".app", ident, w, name="rp") + [d], check=True, capture_output=True)
            return f
        C.append(("profile-lacks-entitlement", "profile-without-app-group", resealed(ents=lambda i: {}), ["not granted by the profile"]))
        C.append(("profile-other-certificate", "profile-for-another-certificate", resealed(cert=lambda i: i["other"]["cert"]), ["not in the profile DeveloperCertificates"]))
        C.append(("profile-expired", "profile-expired", resealed(days=lambda i: -1), ["profile expired"]))
    for kind, rel in nested.items():
        k = kind.lstrip(".") if kind != "bare" else "helper"; p = (lambda d, rel=rel: os.path.join(d, rel))
        exe = lambda d, p=p, kind=kind: adhoc.layout(p(d))[1] if kind != "bare" else p(d)
        C.append((f"nested-{k}-executable", f"nested-{k}-exe-byte", lambda d, *_, exe=exe: flip_at(exe(d), slice0(exe(d))), ["executable pages differ", "sealed file changed"]))
        if kind != "bare": C.append((f"nested-{k}-info", f"nested-{k}-info-edited", lambda d, *_, p=p: edit_plist(adhoc.layout(p(d))[2]), ["Info slot differs", "sealed file changed"]))
        C.append((f"nested-{k}-removed", f"nested-{k}-removed", lambda d, *_, p=p: shutil.rmtree(p(d)) if os.path.isdir(p(d)) else os.remove(p(d)), ["sealed nested code missing", "sealed file missing"]))
        C.append((f"nested-{k}-resigned", f"nested-{k}-resigned-other-flags", lambda d, rc, ident, w, p=p, kind=kind: subprocess.run(sign_args(rc, target, signer, kind, ident, w, flags=["library"], name="rs") + [sign_path(p(d))], check=True, capture_output=True), ["nested code changed or re-signed", "sealed file changed"]))
    fwr = nested.get(".framework")
    if fwr and adhoc.versioned(os.path.join(app, fwr)):  # 8.INIX-254: the symlink skeleton and the sealed version directory
        fw = lambda d, *s: os.path.join(d, fwr, *s)
        def retarget(d, link, to): os.remove(fw(d, link)); os.symlink(to, fw(d, link))
        def second_version(d): shutil.copytree(fw(d, "Versions/A"), fw(d, "Versions/B"), symlinks=True)
        def current_b(d, *_): second_version(d); retarget(d, "Versions/Current", "B")
        def file_for_link(d, *_): os.remove(fw(d, "Lab")); shutil.copy(fw(d, "Versions/A/Lab"), fw(d, "Lab"))
        for name, fn, tokens in (
                ("framework-root-file-added", lambda d, *_: open(fw(d, "extra.bin"), "w").write("x"), ["unsealed contents in the framework root"]),
                ("framework-executable-symlink-replaced-by-file", file_for_link, ["unsealed contents in the framework root"]),
                ("framework-resources-symlink-retargeted", lambda d, *_: retarget(d, "Resources", "../../Info.plist"), ["does not point into Versions/Current"]),
                ("framework-resources-symlink-removed", lambda d, *_: os.remove(fw(d, "Resources")), ["root symlink Resources missing"]),
                ("framework-current-retargeted-to-copy", current_b, ["that Current does not select"]),
                ("framework-second-version-added", lambda d, *_: second_version(d), ["that Current does not select"]),
                ("framework-resource-changed", lambda d, *_: append(fw(d, "Versions/A/Resources/data.txt")), ["sealed file changed"]),
                ("framework-resource-added", lambda d, *_: open(fw(d, "Versions/A/Resources/extra.txt"), "w").write("x"), ["not sealed"]),
                ("framework-codesignature-removed", lambda d, *_: shutil.rmtree(fw(d, "Versions/A/_CodeSignature")), ["_CodeSignature/CodeResources"])):
            C.append(("versioned-" + name, name, fn, tokens))
    if idn and nested:
        kind, rel = next(iter(nested.items()))
        C.append(("nested-other-identity", "nested-resigned-other-identity", lambda d, rc, ident, w: subprocess.run(sign_args(rc, target, "identity", kind, ident["other"], w, name="oi") + [sign_path(os.path.join(d, rel))], check=True, capture_output=True), ["nested code changed or re-signed", "sealed file changed"]))
    return C


def stage_framework(app):
    """Flat-layout bundles carry no framework in the labs; add a synthetic one (a copy of an extension or the main executable) so nested framework seals are exercised."""
    src = adhoc.layout(app)[1]; d = os.path.join(app, "Frameworks/Lab.framework"); os.makedirs(d)
    shutil.copy(src, d + "/Lab"); plistlib.dump({"CFBundleExecutable": "Lab", "CFBundleIdentifier": "org.example.lab.framework", "CFBundlePackageType": "FMWK", "CFBundleVersion": "1"}, open(d + "/Info.plist", "wb"))


def stage_versioned_framework(app):
    """8.INIX-254: the macOS lab has no framework; add one in Apple's layout: Versions/A holds the executable and Resources, Versions/Current -> A, and the framework root holds only symlinks."""
    fw = os.path.join(app, "Contents/Frameworks/Lab.framework"); v = os.path.join(fw, "Versions/A"); os.makedirs(v + "/Resources")
    shutil.copy(adhoc.layout(app)[1], v + "/Lab")
    plistlib.dump({"CFBundleExecutable": "Lab", "CFBundleIdentifier": "org.example.lab.framework", "CFBundlePackageType": "FMWK", "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0"}, open(v + "/Resources/Info.plist", "wb"))
    open(v + "/Resources/data.txt", "w").write("lab resource\n")
    for link, target in (("Versions/Current", "A"), ("Lab", "Versions/Current/Lab"), ("Resources", "Versions/Current/Resources")): os.symlink(target, os.path.join(fw, link))


def export_bundle(app, out, name):
    """A gzip tar of `app` (symlinks kept) plus `name.items`: one `kind<TAB>relative path` line per item (kind first: `read` drops a leading empty field), deepest first, the root (empty path) last, for the macOS VM script."""
    with tarfile.open(os.path.join(out, name + ".tgz"), "w:gz") as t: t.add(app, arcname=os.path.basename(app))
    its = items(app); open(os.path.join(out, name + ".items"), "w").write("".join(f"{its[r]}\t{r}\n" for r in sorted(its, key=lambda r: (-r.count("/"), r))))


def make_identity(work, other=False):
    """A throwaway development identity from fake_apple.py. The p12 holds the leaf only: rcodesign 0.29.0 signs with the first certificate of a PKCS#12 file, which is the WWDR-style
    intermediate when fake_apple.export_p12 bundles the chain, and that produces a CMS signature that fails to verify; the chain goes in through --certificate-der-file."""
    import fake_apple
    f = fake_apple.FakeAppleService(os.path.join(work, "ca")); n, cert = f.new_identity("development"); pw = os.path.join(work, "pw"); open(pw, "w").write("throwaway")
    p12 = os.path.join(work, "dev.p12")
    subprocess.run(["openssl", "pkcs12", "-export", "-inkey", f.p(n + ".key"), "-in", cert, "-out", p12, "-passout", "pass:throwaway", "-certpbe", "PBE-SHA1-3DES", "-keypbe", "PBE-SHA1-3DES", "-macalg", "sha1"], check=True, capture_output=True)
    chain = os.path.join(work, "wwdr.der"); subprocess.run(["openssl", "x509", "-in", f.p("wwdr.pem"), "-outform", "DER", "-out", chain], check=True)
    ident = {"p12": p12, "pw": pw, "chain": chain, "root": f.p("root.pem"), "cert": cert, "wwdr": f.p("wwdr.pem"), "fake": f}
    if other: ident["other"] = make_identity(os.path.join(work, "other"), False)
    return ident


GAPS = [
    {"id": "device-install", "status": "gap", "owner": "8.INIX-041", "what": "installd/amfid acceptance of a signed bundle on a device or simulator"},
    {"id": "notarisation", "status": "gap", "owner": "8.INIX-042", "what": "notarisation, stapling and Gatekeeper assessment of the macOS app; the identity here is a throwaway, not a Developer ID"},
    {"id": "watch-vision-distribution", "status": "gap", "owner": "8.INIX-044", "what": "watchOS and visionOS profiles, companion installation and submission signing requirements"},
    {"id": "real-apple-chain", "status": "gap", "owner": "8.INIX-143", "what": "a certificate chained to Apple's real roots, a trusted timestamp and a real profile; the CMS check uses a throwaway root and no timestamp (--timestamp-url none)"},
]


def probe_xtool(xtool):
    """Cheap evaluation of xtool 1.22.2: does its CLI expose a signing or verification command? (It signs inside `xtool dev` with Apple Developer Services credentials.)"""
    h = subprocess.run([xtool, "--help"], capture_output=True, text=True).stdout
    cmds = re.findall(r"^  (\w+)\s{2,}", h, re.M)
    return {"version": subprocess.run([xtool, "--version"], capture_output=True, text=True).stdout.strip(), "subcommands": cmds, "has_sign_or_verify": any(c in ("sign", "codesign", "verify") for c in cmds)}


def run(a):
    os.makedirs(a.work, exist_ok=True)
    if a.export: os.makedirs(a.export, exist_ok=True)
    ident = make_identity(os.path.join(a.work, "id"), other=True); wrong_root = make_identity(os.path.join(a.work, "id-root2"))["root"]
    if a.export: shutil.copy(ident["root"], os.path.join(a.export, "root.pem"))
    res = {"rcodesign": subprocess.run([a.rcodesign, "--version"], capture_output=True, text=True).stdout.strip(), "openssl": subprocess.run(["openssl", "version"], capture_output=True, text=True).stdout.strip(), "gaps": GAPS, "targets": {}}
    if a.xtool: res["xtool"] = probe_xtool(a.xtool)
    for t in TARGETS:
        src = [os.path.join(a.labs, t, x) for x in os.listdir(os.path.join(a.labs, t)) if x.endswith(".app")][0]
        res["targets"][t] = {}
        for key in SIGNERS + (RESTRICTED,):
            signer, rs = ("adhoc", True) if key == RESTRICTED else (key, False)
            w = os.path.join(a.work, t, key); shutil.rmtree(w, ignore_errors=True); os.makedirs(w); app = os.path.join(w, "signed", os.path.basename(src))
            shutil.copytree(src, app, symlinks=True)
            if t in ("ios", "visionos"): stage_framework(app)
            if t == "macos": stage_versioned_framework(app)
            if a.export and signer == "adhoc" and not rs: export_bundle(app, a.export, t + "-unsigned")
            sign_tree(a.rcodesign, t, app, signer, ident, w, rs)
            root = ident["root"]; rep = verify_app(a.rcodesign, t, app, signer, root, w, ident, rs)
            if a.export: export_bundle(app, a.export, f"{t}-{key}")
            ent = {"control": rep, "cases": []}
            def tamper(cls, name, fn, tokens, vroot=root):
                d = os.path.join(w, "t-" + name); shutil.copytree(app, d, symlinks=True); fn(d, a.rcodesign, ident, w)
                try: verify_app(a.rcodesign, t, d, signer, vroot, w, ident, rs) if cls != "identity-upgrade" else adhoc.verify(d, None, a.rcodesign, True)
                except Reject as e:
                    if not any(tk in str(e) for tk in tokens): raise SystemExit(f"{t}/{signer}/{name}: rejected for another reason: {e}")
                    row = {"class": cls, "name": name, "result": "rejected", "reason": re.sub(r"\s+", " ", str(e))[:120]}
                    if cls == "cms-signature":  # second implementation: rcodesign's own CMS check must agree
                        try: rc_verify(a.rcodesign, os.path.join(d, os.path.relpath(adhoc.layout(app)[1], app))); row["rcodesign_verify_rejects"] = False
                        except Reject: row["rcodesign_verify_rejects"] = True
                    ent["cases"].append(row); shutil.rmtree(d); return
                raise SystemExit(f"{t}/{signer}/{name}: tampered bundle accepted")
            for cls, name, fn, tokens in cases(app, t, signer, rs): tamper(cls, name, fn, tokens)
            if signer == "identity": tamper("untrusted-root", "verified-against-another-root", lambda *_: None, ["CMS signature does not verify"], wrong_root)
            res["targets"][t][key] = ent; print(f"{t}/{key}: control ok ({rep['items']} items, {rep['slices']} slices), {len(ent['cases'])} tamper cases rejected", flush=True)
    json.dump(res, open(a.out, "w"), indent=1, sort_keys=True); open(a.out, "a").write("\n")


def self_test():
    # parse_info and check_slice on canned print-signature-info text
    ent_xml = ["<?xml version=\"1.0\" encoding=\"UTF-8\"?>", "<plist version=\"1.0\">", "<dict>", "  <key>com.apple.security.app-sandbox</key>", "  <true/>", "  <key>com.apple.security.network.client</key>", "  <true/>", "</dict>", "</plist>"]
    def text(flags="RUNTIME", ents=True, bad_digest=False, signed=True, adhoc_flag=False):
        if not signed: return "- path: x\n  entity:\n    mach_o:\n      signature: null\n"
        fl = " | ".join(([flags] if flags else []) + (["ADHOC"] if adhoc_flag else [])) or "0x0"
        blobs = "".join(f"        - slot: S ({n})\n          magic: fade\n          length: 9\n          sha1: aa\n          sha256: {h}\n" for n, h in ((0, "c" * 64), (2, "2" * 64), (5, "5" * 64), (7, "7" * 64)) if ents or n in (0, 2))
        dig = f"          - 'Info (1): {'0' * 64}'\n          - 'RequirementSet (2): {'2' * 64}'\n          - 'Entitlements (5): {('5' if ents else '0') * 64 if not bad_digest else 'e' * 64}'\n          - 'DER Entitlements (7): {('7' if ents else '0') * 64}'\n"
        q = lambda ls: "".join("        - " + (repr(l).replace('"', "'") if l.startswith(" ") else l) + "\n" for l in ls)
        sec = (f"        entitlements_plist:\n{q(ent_xml)}        entitlements_der_plist:\n{q(ent_xml)}") if ents else ""
        return f"- path: x\n  entity:\n    mach_o:\n      signature:\n        blobs:\n{blobs}        code_directory:\n          flags: CodeSignatureFlags({fl})\n          slot_digests:\n{dig}{sec}        code_requirements:\n        - x\n"
    d = parse_info(text())[0]; assert d["signed"] and d["flags"] == {"RUNTIME"} and d["ents"] == d["der"] == expected_ents("macos", ".app", "identity") and d["blobs"][5] == "5" * 64, d
    check_slice(d, "t", "macos", "identity", ".app")
    def rej(msg, *a, **k):
        try: check_slice(*a, **k); raise AssertionError("accepted: " + msg)
        except Reject as e: assert msg in str(e), (msg, str(e))
    rej("flag policy", parse_info(text(flags=""))[0], "t", "macos", "identity", ".app")  # runtime stripped
    rej("flag policy", parse_info(text())[0], "t", "ios", "identity", ".app")  # runtime where none is expected
    rej("flag policy", parse_info(text(adhoc_flag=True))[0], "t", "macos", "identity", ".app")  # ad hoc where an identity is expected
    rej("slot digest", parse_info(text(bad_digest=True))[0], "t", "macos", "identity", ".app")
    rej("no code signature", parse_info(text(signed=False))[0], "t", "macos", "identity", ".app")
    rej("present, none expected", parse_info(text())[0], "t", "macos", "identity", ".bundle")
    check_slice(parse_info(text(ents=False))[0], "t", "macos", "identity", ".bundle")
    rej("no Entitlements blob", parse_info(text(ents=False))[0], "t", "macos", "identity", ".app")
    check_slice(parse_info(text(flags="", ents=False, adhoc_flag=True))[0], "t", "ios", "adhoc", ".framework")
    # 3.INIX-298: restrict, linker-signed and constraint slots (canned text: the flag names and slot lines rcodesign 0.29.0 prints)
    rt = text(flags="RESTRICT | LINKER_SIGNED", ents=False, adhoc_flag=True).replace("        code_directory:", "".join(f"        - slot: DER C ({n})\n          magic: fade\n          length: 9\n          sha1: aa\n          sha256: {h * 64}\n" for n, h in ((8, "8"), (11, "b"))) + "        code_directory:").replace("          - 'RequirementSet", "".join(f"          - 'DER C ({n}): {h * 64}'\n" for n, h in ((8, "8"), (11, "b"))) + "          - 'RequirementSet")
    check_slice(parse_info(rt)[0], "t", "ios", "adhoc", ".framework", restricted=True, constraints=(8, 11))
    rej("flag policy", parse_info(rt.replace("RESTRICT | ", ""))[0], "t", "ios", "adhoc", ".framework", restricted=True, constraints=(8, 11))  # restrict dropped
    rej("flag policy", parse_info(rt)[0], "t", "ios", "adhoc", ".framework", constraints=(8, 11))  # restrict where none is expected
    rej("slot 9 missing", parse_info(rt)[0], "t", "ios", "adhoc", ".framework", restricted=True, constraints=(8, 9, 11))
    rej("slot 11 present, none expected", parse_info(rt)[0], "t", "ios", "adhoc", ".framework", restricted=True, constraints=(8,))
    rej("slot 8 blob differs", parse_info(rt.replace("'DER C (8): " + "8" * 64, "'DER C (8): " + "9" * 64))[0], "t", "ios", "adhoc", ".framework", restricted=True, constraints=(8, 11))
    # poke: flips exactly one byte, positive and end-relative offsets
    with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR") or None) as t:
        p = t + "/f"; open(p, "wb").write(b"abc" + CMS + struct.pack(">I", 40) + bytes(40)); before = open(p, "rb").read()
        poke(p, CMS, 13); a = open(p, "rb").read(); assert sum(x != y for x, y in zip(a, before)) == 1 and a[3 + 13] == 1
        poke(p, CMS, -10); b = open(p, "rb").read(); assert b[3 + 40 - 10] == 1
        try: poke(p, ENT, 0); raise AssertionError("missing blob accepted")
        except Reject: pass
        # items(), signing plan order and the case table on a synthetic macOS tree
        app = t + "/A.app"; mo = b"\xcf\xfa\xed\xfe" + bytes(64)
        for rel, nm in (("", "A"), ("Contents/XPCServices/S.xpc", "S"), ("Contents/PlugIns/P.bundle", "P"), ("Contents/Library/LoginItems/L.app", "L")):
            c = os.path.join(app, rel, "Contents") if rel else app + "/Contents"; os.makedirs(c + "/MacOS"); os.makedirs(c + "/_CodeSignature")
            plistlib.dump({"CFBundleExecutable": nm}, open(c + "/Info.plist", "wb")); open(f"{c}/MacOS/{nm}", "wb").write(mo)
            plistlib.dump({"files2": {"Resources/r": {"hash2": b"x" * 32}}, "rules2": {}}, open(c + "/_CodeSignature/CodeResources", "wb"))
        os.makedirs(app + "/Contents/Helpers"); open(app + "/Contents/Helpers/h", "wb").write(mo)
        its = items(app); assert its == {"": ".app", "Contents/XPCServices/S.xpc": ".xpc", "Contents/PlugIns/P.bundle": ".bundle", "Contents/Library/LoginItems/L.app": ".app", "Contents/Helpers/h": "bare"}, its
        order = sorted(its, key=lambda r: (-r.count("/"), r)); assert order[-1] == "" and order[0].startswith("Contents/Library"), order
        names = {s: [c[0] for c in cases(app, "macos", s)] for s in SIGNERS}
        for s in SIGNERS:
            for need in ("main-executable", "info-plist", "code-resources", "entitlements-xml", "entitlements-der", "hardened-runtime-flag", "unsealed-file", "nested-xpc-removed", "nested-helper-resigned", "nested-bundle-executable"): assert need in names[s], (s, need)
        assert {"restrict-flag", "linker-signed-flag", "launch-constraint-self", "library-constraint"} <= {c[0] for c in cases(app, "macos", "adhoc", True)} and "restrict-flag" not in names["adhoc"]
        p = t + "/c"; open(p, "wb").write(DERCON + bytes(8) + DERCON + bytes(8)); poke(p, DERCON, 5, nth=1); assert open(p, "rb").read() == DERCON + bytes(8) + DERCON + b"\0\1" + bytes(6)  # the second blob only
        assert "cms-signature" in names["identity"] and "nested-other-identity" in names["identity"] and "cms-signature" not in names["adhoc"] and "identity-upgrade" in names["adhoc"]
        a = sign_args("rc", "macos", "identity", ".app", {"p12": "p", "pw": "w", "chain": "c"}, t); assert ["--code-signature-flags", "runtime"] == a[a.index("--code-signature-flags"):a.index("--code-signature-flags") + 2] and "--exclude" in a and "none" in a
        a = sign_args("rc", "ios", "adhoc", "bare", None, t); assert "--code-signature-flags" not in a and "--exclude" not in a and "-e" in a
    # 8.INIX-254 and 255 case tables on synthetic trees: a versioned framework in a macOS app, and a flat iOS app with a profile
    with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR") or None) as t:
        mo = b"\xcf\xfa\xed\xfe" + bytes(64); app = t + "/A.app"
        for rel, nm in (("", "A"), ("Contents/Frameworks/F.framework/Versions/A", "F")):
            c = os.path.join(app, rel, "Contents") if not rel else os.path.join(app, rel); c = app + "/Contents" if not rel else c
            res = c if not rel else c + "/Resources"; os.makedirs(c + "/MacOS" if not rel else res); os.makedirs(c + "/_CodeSignature")
            plistlib.dump({"CFBundleExecutable": nm}, open(res + "/Info.plist", "wb")); open((c + "/MacOS/" + nm) if not rel else c + "/" + nm, "wb").write(mo)
            plistlib.dump({"files2": {}, "rules2": {}}, open(c + "/_CodeSignature/CodeResources", "wb"))
        fw = app + "/Contents/Frameworks/F.framework"; os.symlink("A", fw + "/Versions/Current"); os.symlink("Versions/Current/F", fw + "/F"); os.symlink("Versions/Current/Resources", fw + "/Resources")
        assert sign_path(fw) == fw + "/Versions/A" and sign_path(app) == app and items(app)[os.path.relpath(fw, app)] == ".framework" and set(items(app).values()) == {".app", ".framework"}, items(app)
        for sg in SIGNERS:
            names = [c[0] for c in cases(app, "macos", sg)]
            for need in ("versioned-framework-root-file-added", "versioned-framework-resources-symlink-retargeted", "versioned-framework-current-retargeted-to-copy", "versioned-framework-resource-changed", "nested-framework-executable"): assert need in names, (sg, need)
        flat = t + "/I.app"; os.makedirs(flat + "/_CodeSignature"); plistlib.dump({"CFBundleExecutable": "I"}, open(flat + "/Info.plist", "wb")); open(flat + "/I", "wb").write(mo)
        plistlib.dump({"files2": {}, "rules2": {}}, open(flat + "/_CodeSignature/CodeResources", "wb"))
        idn = [c[0] for c in cases(flat, "ios", "identity")]; assert {"profile-tamper", "profile-removed", "profile-swapped", "profile-lacks-entitlement", "profile-other-certificate", "profile-expired"} <= set(idn), idn
        assert not any(c[0].startswith("profile") for c in cases(flat, "ios", "adhoc")) and not any(c[0].startswith("profile") for c in cases(app, "macos", "identity"))
        open(t + "/p", "wb").write(b"p"); embed_profile(flat, items(flat), t + "/p"); assert open(flat + "/embedded.mobileprovision", "rb").read() == b"p"
    # committed results: every target and signer controlled, every class rejected, every gap owned by a TASKS.md row
    rp = os.path.join(REPO, "docs/research/inix-040-results.json")
    if os.path.exists(rp):
        r = json.load(open(rp)); rows = board_refs.load_optional(REPO)
        assert set(r["targets"]) == set(TARGETS), list(r["targets"])
        for t_, sg in r["targets"].items():
            assert set(sg) == set(SIGNERS) | {RESTRICTED}, t_
            for s_, e in sg.items():
                assert e["control"]["slices"] > 0 and e["cases"] and all(c["result"] == "rejected" for c in e["cases"]), (t_, s_)
                got = {c["class"] for c in e["cases"]}
                for need in ("main-executable", "info-plist", "code-resources", "unsealed-file", "entitlements-xml", "entitlements-der", "hardened-runtime-flag"): assert need in got, (t_, s_, need)
                if s_ == RESTRICTED: assert {"restrict-flag", "linker-signed-flag", "launch-constraint-self", "library-constraint"} <= got, (t_, s_)
                if s_ == "identity":
                    assert {"cms-signature", "untrusted-root", "ad-hoc-downgrade"} <= got, (t_, s_)
                    assert all(c.get("rcodesign_verify_rejects") for c in e["cases"] if c["class"] == "cms-signature"), (t_, "rcodesign verify disagrees with openssl")
        for g in r["gaps"]: assert g["status"] in ("gap", "not_applicable") and board_refs.exists(rows, g["owner"]), g
        assert not re.search(r"\u2014|/home/|dynacom\.dev", open(rp).read())
    rp = os.path.join(REPO, "docs/research/inix-253-255-results.json")
    if os.path.exists(rp):
        r = json.load(open(rp)); rows = board_refs.load_optional(REPO)
        assert set(r["targets"]) == set(TARGETS) and all(set(sg) == set(SIGNERS) for sg in r["targets"].values())
        for t_, sg in r["targets"].items():
            for s_, e in sg.items():
                assert e["control"]["slices"] > 0 and e["cases"] and all(c["result"] == "rejected" for c in e["cases"]), (t_, s_)
                got = {c["class"] for c in e["cases"]}
                if t_ == "macos": assert {"versioned-framework-root-file-added", "versioned-framework-current-retargeted-to-copy", "versioned-framework-codesignature-removed", "nested-framework-removed"} <= got, (t_, s_)
                if s_ == "identity" and t_ != "macos":
                    assert {"profile-tamper", "profile-removed", "profile-swapped", "profile-lacks-entitlement", "profile-other-certificate", "profile-expired"} <= got, (t_, s_)
                    assert "App Groups" in e["control"]["profile_capabilities"], (t_, e["control"])
        for g in r["gaps"]: assert g["status"] in ("gap", "not_applicable") and board_refs.exists(rows, g["owner"]), g
        assert not re.search(r"\u2014|/home/|dynacom\.dev", open(rp).read())
    rp = os.path.join(REPO, "docs/research/inix-253-codesign-verify.log")  # 8.INIX-253: Apple's codesign on the exported bundles
    if os.path.exists(rp):
        import codesign_compare
        r = codesign_compare.summarise(open(rp).read()); b = r["bundles"]
        assert set(b) == {f"{t_}-{s_}" for t_ in TARGETS for s_ in SIGNERS}, sorted(b)
        for k, v in b.items():
            if k.endswith("-adhoc"): assert v["verify_exit"] == 0 and v["entitlements_match"] == v["items"], (k, v)
            else: assert v["verify_exit"] != 0, (k, v)
        assert not r["mismatches"] and r["apple_seal_style"]["ios"][".appex"] == ["file"] and r["apple_seal_style"]["macos"][".framework"] == ["cdhash"], r
    rp = os.path.join(REPO, "docs/research/inix-298-codesign-restricted.log")  # 3.INIX-298: Apple's codesign on the adhoc-restricted bundles
    if os.path.exists(rp):
        t_ = open(rp).read(); steps = re.findall(r"^== (\S+) .*?\nexit: (\d+)", t_, re.M | re.S)
        assert steps and all(c == "0" for _, c in steps) and {n.split("-")[0] for n, _ in steps if n != "host"} == set(TARGETS), steps[:3]
        assert t_.count("Has Self Launch Constraints") == t_.count("Has Library Load Constraints") == len(TARGETS) and not re.search(r"flags=0x\w+\((?![^)]*restrict,)", t_), "restricted flags or constraints missing"
    assert "apple-codesign-verify" not in {g["id"] for g in GAPS}
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--self-test", action="store_true"); sub = ap.add_subparsers(dest="cmd"); r = sub.add_parser("run")
    for k in ("rcodesign", "labs", "work", "out"): r.add_argument("--" + k, required=True)
    r.add_argument("--xtool"); r.add_argument("--export", help="also write each signed bundle (and the unsigned lab) as DIR/<target>-<signer>.tgz for the macOS VM codesign check (8.INIX-253)")
    a = ap.parse_args()
    if a.self_test: self_test()
    elif a.cmd == "run":
        try: run(a)
        except Reject as e: sys.exit(f"REJECT: {e}")
    else: ap.error("need run or --self-test")
