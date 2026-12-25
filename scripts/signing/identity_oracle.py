#!/usr/bin/env python3
"""11.INIX-559: sign the Linux-built install artefacts (examples/install-artefacts/*.ipa) with the Dynacom Apple Development identity and write the IPAs the Mac oracle verifies.

  python3 -I scripts/signing/identity_oracle.py --rcodesign BIN --lipo llvm-lipo --out DIR [--only NAME,...]
  python3 -I scripts/signing/identity_oracle.py --self-test

Per IPA: extract, drop every _CodeSignature and embedded.mobileprovision, strip the embedded signature from each Mach-O (unsign.py), sign nested code first and then the app with the
stand-in codesign and the p12 (stage.identity_sign), check on Linux that rcodesign reads an Apple Development CMS signature, and repack. No entitlements and no profile: the verdict wanted is
Apple's `codesign --verify --deep --strict` (workflow codesign-verify-inix-559.yml, both Xcodes). The IPAs carry a public certificate only and stay out of the repository
(they travel in a draft release that is deleted afterwards). Nothing is submitted, uploaded or released.
"""
import glob, json, os, shutil, subprocess, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(REPO, "scripts", "bundle"))
import identity, stage  # noqa: E402
from assemble import make_ipa  # noqa: E402

MACHO = (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca")


def machos(root):
    for dp, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(dp, f)
            if os.path.isfile(p) and not os.path.islink(p) and open(p, "rb").read(4) in MACHO: yield p


def prepare(app, lipo):
    for dp, dn, _ in list(os.walk(app)):
        for d in dn:
            if d == "_CodeSignature": shutil.rmtree(os.path.join(dp, d))
    mp = os.path.join(app, "embedded.mobileprovision")
    if os.path.exists(mp): os.remove(mp)
    files = list(machos(app))
    if files: subprocess.run([sys.executable, "-I", os.path.join(HERE, "unsign.py"), "--lipo", lipo, *files], check=True, capture_output=True)


def sign_ipa(src, out, rcodesign, lipo):
    d = tempfile.mkdtemp(prefix="inix-idor-")
    try:
        zipfile.ZipFile(src).extractall(d)
        apps = glob.glob(d + "/Payload/*.app"); assert len(apps) == 1, src
        app = apps[0]; prepare(app, lipo)
        nested = sorted(os.path.relpath(p, app) for p in glob.glob(app + "/PlugIns/*.appex") + glob.glob(app + "/Watch/*.app") + glob.glob(app + "/Frameworks/*.framework"))
        log = []
        def run(cid, argv):
            p = subprocess.run(argv, capture_output=True, text=True); log.append((cid, p.returncode)); return p, p.stdout + p.stderr
        os.makedirs(d + "/signed")
        ok = stage.identity_sign(run, REPO, rcodesign, os.path.basename(src), app, d + "/signed/" + os.path.basename(app), nested)
        if not ok: raise SystemExit(f"{src}: identity signing failed: {[c for c in log if c[1]]}")
        make_ipa(d + "/signed/" + os.path.basename(app), out)
        return [c[0] for c in log]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main(a):
    kw = dict(zip(a[::2], a[1::2]))
    os.makedirs(kw["--out"], exist_ok=True)
    only = set(kw["--only"].split(",")) if "--only" in kw else None
    with identity.materialise("DEVELOPMENT") as i:
        os.environ.update(i["env"]); os.environ["INIX_RCODESIGN"] = os.path.abspath(kw["--rcodesign"])
        res = {}
        for src in sorted(glob.glob(f"{REPO}/examples/install-artefacts/*.ipa")):
            n = os.path.basename(src)
            if only and n[:-4] not in only: continue
            out = os.path.join(kw["--out"], n[:-4] + "-id.ipa")
            res[n] = {"commands": len(sign_ipa(src, out, os.path.abspath(kw["--rcodesign"]), os.path.abspath(kw["--lipo"]))), "out": os.path.basename(out)}
            print(n, "->", out, flush=True)
    json.dump({"identity": "Apple Development (Dynacom)", "ipas": res}, open(os.path.join(kw["--out"], "identity-ipas.json"), "w"), indent=1)


def self_test():
    # machos() finds thin and fat Mach-O files and nothing else; prepare() needs a tool run, covered by the Linux run of this script in the PR
    d = tempfile.mkdtemp()
    try:
        open(d + "/a", "wb").write(MACHO[0] + b"x"); open(d + "/b", "wb").write(b"text"); open(d + "/c", "wb").write(MACHO[1] + b"x"); os.symlink("a", d + "/l")
        assert sorted(os.path.basename(p) for p in machos(d)) == ["a", "c"]
        os.makedirs(d + "/X.app/_CodeSignature"); open(d + "/X.app/embedded.mobileprovision", "w").write("p")
        prepare(d + "/X.app", "/nonexistent")
        assert not os.path.exists(d + "/X.app/_CodeSignature") and not os.path.exists(d + "/X.app/embedded.mobileprovision")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("identity_oracle self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif len(sys.argv) > 1: main(sys.argv[1:])
    else: sys.exit(__doc__)
