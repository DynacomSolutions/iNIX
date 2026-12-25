"""Reusable binary, bundle and signature assertions for the runner (10.INIX-052). Wraps scripts/bundle/check.py, common.py and scripts/signing/adhoc.py; adds no reader of its own.

Every function returns {check name: bool}, like check.py, and never raises on a corrupted input: a corrupted input is a failed check.
"""
import os, plistlib, sys, tempfile, zipfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "../bundle")); sys.path.append(os.path.join(HERE, "../signing"))  # appended: signing/ has its own check.py
import adhoc, check as bundle_check
from common import PLATFORMS, layout, macho, slices, sp_to_platform


def binary(path, platform=None, arch=None, minos=None, sdk=None, filetype=None, deps=(), no_deps=()):
    """Mach-O load-command assertions: platform name (key of PLATFORMS), arch (cpu name, must be among the slices), minos, sdk, filetype (2 exe, 6 dylib), dependencies present or absent."""
    res = {}; tag = os.path.basename(path)
    def ok(n, c): res[f"{tag}: {n}"] = bool(c)
    try: mo, sl = macho(path), slices(path)
    except Exception as e: ok(f"is a readable Mach-O ({type(e).__name__})", False); return res  # truncated load commands
    ok("is a readable Mach-O", mo is not None and bool(sl))
    if mo is None or not sl: return res
    if platform: ok(f"LC_BUILD_VERSION platform {platform} ({PLATFORMS[platform][2]})", mo["platform"] == PLATFORMS[platform][2])
    if arch: ok(f"slice architecture {arch} present (have {[s[0] for s in sl]})", arch in [s[0] for s in sl])
    if minos: ok(f"minos {minos} (have {mo['minos']})", mo["minos"] == minos)
    if sdk: ok(f"sdk {sdk} (have {mo['sdk']})", mo["sdk"] == sdk)
    if filetype: ok(f"filetype {filetype} (have {mo['filetype']})", mo["filetype"] == filetype)
    for d in deps: ok(f"links {d}", d in mo["deps"])
    for d in no_deps: ok(f"does not link {d}", d not in mo["deps"])
    return res


def bundle(path, platform=None, privacy=False, extensions=None, **kw):
    """check.py on an .app, .appex, .framework or .ipa (dependency resolution and resources included), plus: `privacy` requires a parseable PrivacyInfo.xcprivacy in the
    bundle's resource folder; `extensions` is the set of NSExtensionPointIdentifier values the app must embed. A corrupted archive or plist is a failed check."""
    tag = os.path.basename(path.rstrip("/"))
    try:
        if path.endswith(".ipa"): res = bundle_check.check_ipa(path, platform=platform, **kw)
        else: res = bundle_check.check(path, platform=platform, **kw)
    except Exception as e: return {f"{tag}: readable ({type(e).__name__}: {e})": False}
    if path.endswith(".ipa") and (privacy or extensions is not None):
        with tempfile.TemporaryDirectory() as d:
            try: zipfile.ZipFile(path).extractall(d)
            except Exception: return res
            apps = [os.path.join(d, "Payload", x) for x in os.listdir(d + "/Payload")] if os.path.isdir(d + "/Payload") else []
            if len(apps) == 1: res.update(bundle(apps[0], platform=platform, privacy=privacy, extensions=extensions, strict_macho=False))
        return res
    try:
        info_rel = bundle_check.find_info(path)
        info = plistlib.load(open(os.path.join(path, info_rel), "rb"))
        p = platform or sp_to_platform((info.get("CFBundleSupportedPlatforms") or [None])[0])
        kind = bundle_check.KINDS[os.path.splitext(path.rstrip("/"))[1]]
        if privacy:
            f = os.path.join(path, layout(p, kind)["res"], "PrivacyInfo.xcprivacy")
            res[f"{tag}: PrivacyInfo.xcprivacy is a plist in the resource folder"] = os.path.isfile(f) and isinstance(plistlib.load(open(f, "rb")), dict)
        if extensions is not None:
            got = set()
            for sub, k in bundle_check.nested(path):
                if k == "appex":
                    si = bundle_check.find_info(sub); got.add(((plistlib.load(open(os.path.join(sub, si), "rb")).get("NSExtension") or {}).get("NSExtensionPointIdentifier")) if si else None)
            res[f"{tag}: embedded extension points are {sorted(extensions)} (have {sorted(map(str, got))})"] = got == set(extensions)
    except Exception as e: res[f"{tag}: privacy and extension assertions ran ({type(e).__name__})"] = False
    return res


def signature(app, rcodesign, executable=None):
    """adhoc.verify as one named check; its Reject text becomes the failing check's name. `rcodesign` is a binary path or the self-test's callable."""
    tag = os.path.basename(app.rstrip("/"))
    try: adhoc.verify(app, executable, rcodesign)
    except adhoc.Reject as e: return {f"{tag}: ad hoc signature verifies (REJECT: {e})": False}
    except Exception as e: return {f"{tag}: ad hoc signature verifies ({type(e).__name__}: {e})": False}
    return {f"{tag}: ad hoc signature verifies": True}
