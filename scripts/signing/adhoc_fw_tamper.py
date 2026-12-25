#!/usr/bin/env python3 -I
"""Tamper negatives for adhoc.py on a really signed macOS app that embeds a versioned (symlinked) framework (3.INIX-194): the app must pass, then each copy below must be rejected for its own reason.

  adhoc_fw_tamper.py --rcodesign BIN --work DIR (MACHO | LABS)   exit 0 and a JSON list of results, or exit 1 on the first surprise
MACHO is any thin or fat Mach-O (a dylib is enough); a directory is a signing-suite labs dir (macos/*.app) whose main executable is used. It becomes the app executable and the framework executable. `--work` must not exist or be empty.
"""
import argparse, json, os, plistlib, re, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adhoc

ap = argparse.ArgumentParser(); ap.add_argument("--rcodesign", required=True); ap.add_argument("--work", required=True); ap.add_argument("macho")
a = ap.parse_args()
if os.path.isdir(a.macho): a.macho = next(os.path.join(r, f) for r, _, fs in os.walk(os.path.join(a.macho, "macos")) if r.endswith("Contents/MacOS") for f in fs)
rc = a.rcodesign; os.makedirs(a.work, exist_ok=True); assert not os.listdir(a.work), "--work must be empty"
sh = lambda *args: subprocess.run([rc, *args], check=True, capture_output=True) and None
plist = lambda name: plistlib.dumps({"CFBundleExecutable": name, "CFBundleIdentifier": "x." + name, "CFBundlePackageType": "FMWK" if name == "F" else "APPL"})
ent = os.path.join(a.work, "ent.plist"); open(ent, "wb").write(plistlib.dumps({"com.apple.security.app-sandbox": True}))
app = os.path.join(a.work, "good", "A.app"); fw = app + "/Contents/Frameworks/F.framework"; V = fw + "/Versions/A"
for d in (app + "/Contents/MacOS", V + "/Resources"): os.makedirs(d)
shutil.copy(a.macho, app + "/Contents/MacOS/A"); shutil.copy(a.macho, V + "/F")
open(app + "/Contents/Info.plist", "wb").write(plist("A")); open(V + "/Resources/Info.plist", "wb").write(plist("F"))
for l, to in (("Versions/Current", "A"), ("F", "Versions/Current/F"), ("Resources", "Versions/Current/Resources")): os.symlink(to, f"{fw}/{l}")
sh("sign", "--entitlements-xml-file", ent, app)
rep = adhoc.verify(app, None, rc)
assert "Entitlements" in rep["special"] and rep["nested"]["Frameworks/F.framework"]["cdhashes"], rep
results = []


def blob_flip(rel, slot_name):  # flip a byte inside the named blob of slice 0 of the Mach-O at `rel` (blob offsets are per slice)
    def go(d):
        p = os.path.join(d, rel); t = subprocess.run([rc, "extract", "superblob", p], capture_output=True, text=True, check=True).stdout
        start = int(re.search(r"file start offset: (\d+)", t).group(1)); off = int(re.search(rf"offsets: 0x[0-9a-f]+-0x[0-9a-f]+ \((\d+)-\d+\)\n\s+length: \d+\n\s+slot: {slot_name} ", t).group(1))
        b = bytearray(open(p, "rb").read()); b[adhoc.slices(p)[0][0] + start + off + 10] ^= 1; open(p, "wb").write(b)
    return go


def resign_fw(*args):  # re-sign the framework executable keeping its Info and Resources slots, so only the digest type is wrong
    v = "Contents/Frameworks/F.framework/Versions/A"
    return lambda d: sh("sign", *args, "--info-plist-file", f"{d}/{v}/Resources/Info.plist", "--code-resources-file", f"{d}/{v}/_CodeSignature/CodeResources", f"{d}/{v}/F")


def files_table(d):  # a wrong SHA-1 for a sealed file, re-signed so that the Resources slot still matches
    cr = d + "/Contents/Frameworks/F.framework/Versions/A/_CodeSignature/CodeResources"; c = plistlib.load(open(cr, "rb")); k = next(iter(c["files"])); c["files"][k] = bytes(20); plistlib.dump(c, open(cr, "wb"))
    v = d + "/Contents/Frameworks/F.framework/Versions/A"; sh("sign", "--info-plist-file", v + "/Resources/Info.plist", "--code-resources-file", cr, v + "/F")
    # the framework is now valid on its own; the app seals its old cdhash, so judge the framework alone
    return d + "/Contents/Frameworks/F.framework"


def case(name, expect, fn):
    d = os.path.join(a.work, name, "A.app"); shutil.copytree(app, d, symlinks=True); r = fn(d); target = r if isinstance(r, str) else d  # fn may return the path to judge instead (files_table)
    try: adhoc.verify(target, None, rc)
    except adhoc.Reject as e:
        assert expect in str(e), f"{name}: rejected for another reason: {e}"; results.append({"name": name, "expect": expect, "result": "rejected"}); return
    raise AssertionError(f"{name}: tampered bundle accepted")


F = "Contents/Frameworks/F.framework/Versions/A/F"
case("entitlements-blob-flipped", "Entitlements blob differs from the CodeDirectory slot digest", blob_flip("Contents/MacOS/A", "Entitlements"))
case("entitlements-der-blob-flipped", "DER Entitlements blob differs from the CodeDirectory slot digest", blob_flip("Contents/MacOS/A", "DER Entitlements"))
case("requirements-blob-flipped", "RequirementSet blob differs from the CodeDirectory slot digest", blob_flip(F, "RequirementSet"))
case("framework-sha1-codedirectory", "SHA-1 CodeDirectory", resign_fw("--digest", "sha1"))
case("framework-sha1-alternate", "alternate CodeDirectory", resign_fw("--digest", "sha256", "--digest", "sha1"))
case("framework-files-table", "legacy files (SHA-1) entry changed", files_table)
case("framework-extra-version", "a version that Current does not select", lambda d: [shutil.copytree(d + "/Contents/Frameworks/F.framework/Versions/A", d + "/Contents/Frameworks/F.framework/Versions/B", symlinks=True)][:0])
case("framework-symlink-retargeted", "does not point into Versions/Current", lambda d: (os.remove(d + "/Contents/Frameworks/F.framework/Resources"), os.symlink("../../x", d + "/Contents/Frameworks/F.framework/Resources")))
print(json.dumps(results, indent=1))
