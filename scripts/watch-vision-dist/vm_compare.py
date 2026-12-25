#!/usr/bin/env python3
"""What Apple's tools make of watchOS and visionOS bundles, run only on a macOS host (8.INIX-268, workflow xcode-bundles-oracle.yml, scope compare-inix-268). Standard library, Python 3.9 compatible.

  vm_compare.py --repo DIR --linux DIR --out FILE

Three parts, printed as one JSON document between INIX-268-JSON markers, gzipped and base64 encoded in 200-character lines (the runner registers no artifacts and drops very long log lines):
 1. xcode: the Xcode projects of scripts/bundle/xcode_projects.py (watch-only, independent watch app, iPhone app with a companion watch app, visionOS app) built with xcodebuild for the
    device and simulator SDKs, Release, signed ad hoc by Xcode (CODE_SIGN_IDENTITY=-). Per product: Info.plist, and for every Mach-O the architectures, the build version and the code signature
    field by field (scripts/signing/sig_dump.py). This is the Xcode-built side of the comparison.
 2. apple_resign: the IPAs Linux built and signed (DIR/*.ipa) signed again by Apple's own `codesign --force --sign -`, nested code first, then the same dump. The executables are Linux's bytes, so
    a difference is codesign's alone (the CodeDirectory hash types of watchOS executables are the point).
 3. linux_signed: Apple's `codesign --verify --deep --strict` and the same dump of every bundle in DIR/*.ipa as Linux signed it.
Nothing is uploaded and no Apple account is used.
"""
import argparse, base64, glob, gzip, json, os, plistlib, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "signing")); sys.path.insert(0, os.path.join(HERE, "..", "bundle"))
import sig_dump, xcode_projects

# project -> [(destination, label)]: the device SDK and the simulator SDK of every platform in the project
PLAN = {"WatchOnly": ["generic/platform=watchOS", "generic/platform=watchOS Simulator"], "WatchIndependent": ["generic/platform=watchOS", "generic/platform=watchOS Simulator"],
        "WatchCompanion": ["generic/platform=iOS", "generic/platform=iOS Simulator"], "VisionProbe": ["generic/platform=visionOS", "generic/platform=visionOS Simulator"]}


def sh(*a, timeout=900):
    try: p = subprocess.run(a, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired: return subprocess.CompletedProcess(a, 124, "", "timed out after %ds" % timeout)
    return p


def macho(path):
    with open(path, "rb") as f: return f.read(4) in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf")


def describe(app):
    """Info.plist of the bundle and, for every Mach-O inside, architectures, build versions and the signature dump. Paths are relative to the bundle."""
    out = {"info": {}, "macho": {}}
    for ip in sorted(glob.glob(app + "/**/Info.plist", recursive=True)):
        if "_CodeSignature" in ip: continue
        try: out["info"][os.path.relpath(ip, app)] = json.loads(json.dumps(plistlib.load(open(ip, "rb")), default=lambda b: "<data %d>" % len(b)))
        except Exception as e: out["info"][os.path.relpath(ip, app)] = {"error": str(e)[:100]}
    for dp, _, fs in os.walk(app):
        for fn in sorted(fs):
            p = os.path.join(dp, fn)
            if os.path.islink(p) or not macho(p): continue
            rel = os.path.relpath(p, app); lipo = sh("lipo", "-archs", p); vt = sh("xcrun", "vtool", "-show-build", p)
            out["macho"][rel] = {"archs": lipo.stdout.strip(), "build": [l.strip() for l in vt.stdout.splitlines() if l.strip().startswith(("platform", "minos", "sdk"))],
                                 "signature": sig_dump.dump(p), "codesign_display": (sh("codesign", "-dvv", p).stderr).strip()[-700:]}
    return out


def xcode(work):
    res = {}
    os.makedirs(work, exist_ok=True)
    for name, targets in xcode_projects.PROJECTS.items():
        if name not in PLAN: continue
        d = os.path.join(work, name); os.makedirs(os.path.join(d, name + ".xcodeproj"), exist_ok=True)
        open(os.path.join(d, "Probe.swift"), "w").write(xcode_projects.SRC); open(os.path.join(d, "Widget.swift"), "w").write(xcode_projects.WIDGET); open(os.path.join(d, "Extension.plist"), "w").write(xcode_projects.EXT_PLIST)
        open(os.path.join(d, name + ".xcodeproj", "project.pbxproj"), "w").write(xcode_projects.project(targets))
        for dest in PLAN[name]:
            tag = (name + "-" + dest.split("=")[1]).replace(" ", "_"); dd = os.path.join(work, "dd", tag)
            base = ["xcodebuild", "-project", os.path.join(d, name + ".xcodeproj"), "-scheme", name, "-configuration", "Release", "-destination", dest, "-derivedDataPath", dd]
            p = sh(*base, "CODE_SIGNING_ALLOWED=YES", "CODE_SIGNING_REQUIRED=YES", "CODE_SIGN_IDENTITY=-", "CODE_SIGN_STYLE=Manual", "build")
            r = res[tag] = {"project": name, "destination": dest, "build_exit": p.returncode, "signed_by": "xcodebuild"}
            if p.returncode:   # a device SDK may refuse an ad hoc identity: keep the answer, then build unsigned and sign with Apple's codesign, nested code first (what Xcode would run)
                r["signed_build_tail"] = (p.stdout + p.stderr).strip()[-1200:]; print("xcode", tag, "signed build FAILED:", r["signed_build_tail"][-400:], flush=True)
                shutil.rmtree(dd, ignore_errors=True); p = sh(*base, "CODE_SIGNING_ALLOWED=NO", "build"); r["build_exit"] = p.returncode; r["signed_by"] = "codesign after an unsigned build"
                for app in glob.glob(dd + "/Build/Products/*/*.app") if p.returncode == 0 else []:
                    for q in sorted(glob.glob(app + "/**/*.app", recursive=True) + glob.glob(app + "/**/*.appex", recursive=True), key=lambda x: -x.count("/")) + [app]: sh("codesign", "--force", "--sign", "-", q)
            if p.returncode: r["build_tail"] = (p.stdout + p.stderr).strip()[-1500:]; print("xcode", tag, "FAILED:", r["build_tail"][-500:], flush=True); continue
            r["products"] = {os.path.basename(a): describe(a) for a in glob.glob(dd + "/Build/Products/*/*.app")}
            print("xcode", tag, "built, signed by", r["signed_by"], flush=True)
    return res


def unpack(linux, work):
    """The IPAs Linux built and signed (DIR/*.ipa) -> {name: app directory}. Each is unpacked once; the signature is as Linux wrote it."""
    apps = {}
    for ipa in sorted(glob.glob(os.path.join(linux, "*.ipa"))):
        d = os.path.join(work, "linux", os.path.basename(ipa)[:-4]); os.makedirs(d); sh("unzip", "-q", ipa, "-d", d)
        apps[os.path.basename(ipa)[:-4]] = glob.glob(d + "/Payload/*.app")[0]
    return apps


def resign(apps, work):
    """Apple's codesign on a copy of each Linux-signed bundle: `--force` drops the old signature, nested code is signed deepest first, then the bundle. The bytes are Linux's, so a difference
    in the CodeDirectory (hash types of watchOS executables) is codesign's choice alone. Ad hoc: a real identity is not on the runner."""
    res = {}
    for name, src in apps.items():
        dst = os.path.join(work, "apple", name + ".app"); shutil.copytree(src, dst, symlinks=True)
        nested = sorted(glob.glob(dst + "/**/*.app", recursive=True) + glob.glob(dst + "/**/*.appex", recursive=True), key=lambda p: -p.count("/"))
        r = res[name] = {"exits": {}}
        for p in nested + [dst]:
            c = sh("codesign", "--force", "--sign", "-", p); r["exits"][os.path.relpath(p, dst) if p != dst else "."] = {"exit": c.returncode, "output": (c.stderr + c.stdout).strip()[-200:]}
        v = sh("codesign", "--verify", "--deep", "--strict", "--verbose=2", dst); r["verify"] = {"exit": v.returncode, "output": (v.stderr + v.stdout).strip()[-200:]}
        r.update(describe(dst)); print("apple_resign", name, flush=True)
    return res


def resign_matched(apps, work):
    """10.INIX-576: Apple's codesign on a copy of each Linux-signed bundle with what Linux wrote kept (`--preserve-metadata=identifier,entitlements,flags`) and no `--force` drop of the entitlements,
    so the entitlement and DER blobs, the identifier and the flags of the Linux signature are in Apple's ad hoc result too. What still differs is then the identity itself (team, CMS, adhoc bit)
    and the page size, which is field_diff.py's job to name."""
    res = {}
    for name, src in apps.items():
        dst = os.path.join(work, "apple-matched", name + ".app"); shutil.copytree(src, dst, symlinks=True)
        nested = sorted(glob.glob(dst + "/**/*.app", recursive=True) + glob.glob(dst + "/**/*.appex", recursive=True), key=lambda p: -p.count("/"))
        r = res[name] = {"exits": {}}
        for p in nested + [dst]:
            c = sh("codesign", "--force", "--sign", "-", "--preserve-metadata=identifier,entitlements,flags", p); r["exits"][os.path.relpath(p, dst) if p != dst else "."] = {"exit": c.returncode, "output": (c.stderr + c.stdout).strip()[-200:]}
        v = sh("codesign", "--verify", "--deep", "--strict", "--verbose=2", dst); r["verify"] = {"exit": v.returncode, "output": (v.stderr + v.stdout).strip()[-200:]}
        r.update(describe(dst)); print("apple_matched", name, flush=True)
    return res


def linux_signed(apps):
    res = {}
    for name, app in apps.items():
        v = sh("codesign", "--verify", "--deep", "--strict", "--verbose=2", app); r = res[name] = {"verify": {"exit": v.returncode, "output": (v.stderr + v.stdout).strip()[-200:]}}
        r.update(describe(app)); print("linux_signed", name, flush=True)
    return res


def minos_probe(apps, work):
    """Which CodeDirectory hash types Apple's `codesign -s -` writes for a device executable of each platform and minimum OS: the watchOS executable of the watch-only IPA (each slice alone, via lipo -thin)
    and the iPhone executable of the companion IPA, with LC_BUILD_VERSION rewritten by `vtool -set-build-version`. Decides whether a SHA-1 primary on watchOS (what rcodesign writes) is Apple's own choice."""
    res = {}; d = os.path.join(work, "minos"); os.makedirs(d)
    plan = []
    if "watchonly" in apps:
        exe = os.path.join(apps["watchonly"], plistlib.load(open(apps["watchonly"] + "/Info.plist", "rb"))["CFBundleExecutable"])
        plan += [("watchos", arch, exe, mo) for arch in ("arm64_32", "arm64") for mo in ("7.0", "10.0", "11.0", "12.0", "13.0", "14.0", "16.0", "18.0", "20.0", "22.0", "24.0", "25.0", "26.0", "27.0")]
    if "companion" in apps:
        exe = os.path.join(apps["companion"], plistlib.load(open(apps["companion"] + "/Info.plist", "rb"))["CFBundleExecutable"])
        plan += [("ios", "arm64", exe, mo) for mo in ("10.0", "11.0", "12.0", "15.0", "26.0")]
    for plat, arch, exe, mo in plan:
        tag = "%s-%s-%s" % (plat, arch, mo); thin = os.path.join(d, tag + ".thin"); out = os.path.join(d, tag)
        r = res[tag] = {}
        steps = [("lipo", ["lipo", exe, "-thin", arch, "-output", thin] if sh("lipo", "-archs", exe).stdout.strip() != arch else ["cp", exe, thin]),
                 ("unsign", ["codesign", "--remove-signature", thin]), ("vtool", ["xcrun", "vtool", "-set-build-version", plat, mo, "27.0", "-replace", "-output", out, thin]), ("sign", ["codesign", "--force", "--sign", "-", out])]
        for name, argv in steps:
            c = sh(*argv); r[name] = c.returncode
            if c.returncode: r["error"] = (name + ": " + c.stderr + c.stdout).strip()[-300:]; break
        else: r["codedirectories"] = [[(b["slot"], b["hashType"], b["pageSize_log2"]) for b in sl["superblob"]["blobs"] if "hashType" in b] for sl in sig_dump.dump(out)]
    return res


def main():
    ap = argparse.ArgumentParser()
    for n in ("repo", "linux", "out"): ap.add_argument("--" + n, required=True)
    a = ap.parse_args(); work = os.path.join(os.path.dirname(os.path.abspath(a.out)), "inix-268-work"); shutil.rmtree(work, ignore_errors=True); os.makedirs(work)
    out = {"host": sh("sw_vers", "-productVersion").stdout.strip(), "xcode": sh("xcodebuild", "-version").stdout.replace("\n", " ").strip()}
    apps = unpack(a.linux, work)
    out["minos_probe"] = minos_probe(apps, work); out["xcode_built"] = xcode(os.path.join(work, "xcode")); out["apple_resign"] = resign(apps, work); out["apple_matched"] = resign_matched(apps, work); out["linux_signed"] = linux_signed(apps)
    json.dump(out, open(a.out, "w"), indent=1, sort_keys=True)
    # one huge log line is dropped by the runner's log service: gzip, base64, 200 characters per line (decode: sed the markers out, base64 -d | gunzip)
    blob = base64.b64encode(gzip.compress(json.dumps(out, sort_keys=True).encode())).decode()
    print("=====INIX-268-JSON-BEGIN=====")
    for i in range(0, len(blob), 200): print(blob[i:i + 200])
    print("=====INIX-268-JSON-END=====")
    # the job log service can refuse downloads for a while (HTTP 503, egress limit); an annotation is read through the check-runs API instead, so the small probe table goes there too
    print("::notice title=INIX-268 minos probe::" + json.dumps({k: v.get("codedirectories", v.get("error")) for k, v in out["minos_probe"].items()}, separators=(",", ":")))


if __name__ == "__main__": main()
