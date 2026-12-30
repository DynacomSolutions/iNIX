#!/usr/bin/env python3 -I
"""Linux `embeddedBinaryValidationUtility` stand-in (3.INIX-190, macOS layout 3.INIX-189): `embeddedBinaryValidationUtility BUNDLE -signing-cert CERT -info-plist-path PARENT/Info.plist`.

Swift Build runs Apple's tool (ValidateEmbeddedBinary task) after it copies an app extension into a product. This stand-in checks the part a build host can
check, and fails with `error: ...` (Swift Build turns it into a build error) otherwise:
  - the bundle has an Info.plist (flat, or Contents/Info.plist for a macOS bundle) with CFBundleIdentifier, CFBundleExecutable (the file exists, at the root or in Contents/MacOS)
    and, for an .appex, an NSExtension or EXAppExtensionAttributes dictionary with a non-empty extension point identifier (a macOS login item .app has none);
  - CFBundleIdentifier starts with the parent's CFBundleIdentifier and a dot;
  - CFBundleVersion and CFBundleShortVersionString equal the parent's;
  - -signing-cert is the ad hoc identity `-` or a certificate's SHA-1 (40 hex digits), and the bundle carries _CodeSignature/CodeResources (or Contents/_CodeSignature/CodeResources); no key
    material is used, and any other value is refused;
  - a certificate SHA-1 (3.INIX-609, a device build with the real identity): with $INIX_RCODESIGN, the CMS of the bundle's executable must hold that certificate;
  - when $INIX_RCODESIGN names rcodesign (Swift Build's environment under swbuild), the signature is valid as well, as Apple's tool requires of an embedded binary: scripts/signing/adhoc.py
    checks the page hashes, special slots, sealed files and nested cdhashes of every slice (3.INIX-224). An ad hoc signature has no team, so the parent's and the child's team identifiers (none) agree.
  - unsigned (3.INIX-553): with CODE_SIGNING_ALLOWED=NO Swift Build passes no -signing-cert (`BUNDLE -info-plist-path PLIST`); the signature checks are skipped.
Not checked: Apple's profile, team identifier and entitlement consistency, extension point rules, minimum OS version.
"""
import os, plistlib, re, subprocess, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "signing"))
import adhoc

CHECKED = ("CFBundleVersion", "CFBundleShortVersionString")


def cms_certificates(exe, rcodesign):
    """SHA-1 fingerprints (upper case hex) of the certificates in the CMS signature of a Mach-O file; empty when it has none."""
    der = subprocess.run([rcodesign, "extract", "cms-raw", exe], capture_output=True).stdout
    if not der: return set()
    pem = subprocess.run(["openssl", "pkcs7", "-inform", "DER", "-print_certs"], input=der, capture_output=True).stdout.decode()
    out = set()
    for c in re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", pem, re.S):
        m = re.search(r"=([0-9A-F:]+)", subprocess.run(["openssl", "x509", "-noout", "-fingerprint", "-sha1"], input=c.encode(), capture_output=True).stdout.decode())
        if m: out.add(m.group(1).replace(":", ""))
    return out


def check(bundle, cert, parent_plist):
    """List of error strings; empty when the bundle passes."""
    errs = []
    root = os.path.join(bundle, "Contents") if os.path.isfile(os.path.join(bundle, "Contents/Info.plist")) else bundle
    try:
        info = plistlib.load(open(os.path.join(root, "Info.plist"), "rb")); parent = plistlib.load(open(parent_plist, "rb"))
    except (OSError, ValueError) as e:
        return [f"cannot read Info.plist: {e}"]
    if cert is None: pass  # unsigned build: nothing to verify
    elif cert != "-" and not re.fullmatch(r"[0-9A-Fa-f]{40}", cert): errs.append(f"unsupported signing identity {cert!r}: only the ad hoc identity '-' or a certificate SHA-1")
    elif not os.path.isfile(os.path.join(root, "_CodeSignature/CodeResources")): errs.append("the bundle is not signed (no _CodeSignature/CodeResources)")
    elif cert != "-":
        if os.environ.get("INIX_RCODESIGN"):
            exe = next((p for p in (os.path.join(root, d, info.get("CFBundleExecutable", "")) for d in ("", "MacOS")) if os.path.isfile(p)), None)
            if exe and cert.upper() not in cms_certificates(exe, os.environ["INIX_RCODESIGN"]): errs.append(f"the signature of {os.path.basename(exe)} does not hold certificate {cert}")
    elif os.environ.get("INIX_RCODESIGN"):
        try: adhoc.verify(bundle, None, os.environ["INIX_RCODESIGN"])
        except adhoc.Reject as e: errs.append(f"the code signature is not valid: {e}")
    exe = info.get("CFBundleExecutable")
    if not exe or not any(os.path.isfile(os.path.join(root, d, exe)) for d in ("", "MacOS")): errs.append(f"CFBundleExecutable {exe!r} is missing or not in the bundle")
    if bundle.rstrip("/").endswith(".appex"):
        ns_ext = info.get("NSExtension")
        ex_attr = info.get("EXAppExtensionAttributes")
        ns_pt = ns_ext.get("NSExtensionPointIdentifier") if isinstance(ns_ext, dict) else None
        ex_pt = ex_attr.get("EXExtensionPointIdentifier") if isinstance(ex_attr, dict) else None
        has_ns = isinstance(ns_pt, str) and bool(ns_pt.strip())
        has_ex = isinstance(ex_pt, str) and bool(ex_pt.strip())
        if not has_ns and not has_ex:
            errs.append("Info.plist has no NSExtension or EXAppExtensionAttributes dictionary with a non-empty extension point identifier")
    ident, pid = info.get("CFBundleIdentifier"), parent.get("CFBundleIdentifier")
    if not ident or not pid or not ident.startswith(pid + "."): errs.append(f"CFBundleIdentifier {ident!r} is not prefixed with the parent's {pid!r} and a dot")
    errs += [f"{k} {info.get(k)!r} differs from the parent's {parent.get(k)!r}" for k in CHECKED if info.get(k) != parent.get(k)]
    return errs


def main(argv):
    if len(argv) == 4 and argv[2] == "-info-plist-path":
        errs = check(argv[1], None, argv[3])
    elif len(argv) == 6 and argv[2] == "-signing-cert" and argv[4] == "-info-plist-path":
        errs = check(argv[1], argv[3], argv[5])
    else:
        print("embeddedBinaryValidationUtility stand-in: only `BUNDLE [-signing-cert CERT] -info-plist-path PLIST`", file=sys.stderr); return 1
    for e in errs: print(f"{argv[1]}: error: {e}", file=sys.stderr)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
