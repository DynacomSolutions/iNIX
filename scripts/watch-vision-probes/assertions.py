"""7.INIX-215 and 7.INIX-216: package assertions for one assembled probe bundle (reads the bundle only; nothing is executed).

assert_bundle(app, target, fw, usage, lproj, assets, files) -> {check name: bool}. The layout and Info.plist rules are scripts/bundle/check.py; on top
of them: Mach-O header (cputype of the slice), LC_BUILD_VERSION platform, minos and sdk, linked frameworks, non-empty usage strings, the localisation
set and privacy manifest of the resource-backed variants, and named resource files.
"""
import glob, os, plistlib, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for d in ("bundle", "l10n"):
    sys.path.insert(0, os.path.join(REPO, "scripts", d))
import check as bundle_check, common, l10n  # noqa: E402

LANGS = ["ar", "en", "fr", "ja"]


def assert_bundle(app, t, fw, usage=(), lproj=False, assets=False, files=(), sdkv="27.0"):
    res = {k.split(": ", 1)[1]: v for k, v in bundle_check.check(app, platform=t["plat"]).items()}
    ok = lambda n, c: res.__setitem__(n, bool(c))
    info = plistlib.load(open(f"{app}/Info.plist", "rb"))
    exe = f"{app}/{info['CFBundleExecutable']}"
    m = common.macho(exe)
    hdr = struct.unpack("<3I", open(exe, "rb").read(12))
    ok(f"Mach-O cputype {t['cpu'][0]:#x} subtype {t['cpu'][1]}", hdr[1] == t["cpu"][0] and hdr[2] & 0xFF == t["cpu"][1])
    ok(f"LC_BUILD_VERSION platform {t['pid']}", m is not None and m["platform"] == t["pid"])
    ok(f"LC_BUILD_VERSION minos {t['minos']}", m is not None and m["minos"] == t["minos"])
    ok(f"LC_BUILD_VERSION sdk {sdkv}", m is not None and m["sdk"] == sdkv)
    for f in fw:
        if f != "Foundation":
            ok(f"links {f}", m is not None and any(f"/{f}.framework/" in d or f"/lib{f.lower()}" in d for d in m["deps"]))
    for k in usage:
        ok(f"{k} is a non-empty string", isinstance(info.get(k), str) and info[k].strip() != "")
    if lproj:
        found = sorted(os.path.basename(p)[:-6] for p in glob.glob(f"{app}/*.lproj"))
        ok("lproj set is ar, en, fr, ja", found == LANGS)
        ok("CFBundleLocalizations equals the lproj set", sorted(info.get("CFBundleLocalizations", [])) == LANGS)
        for l in LANGS:
            try:
                s = l10n.load_strings(f"{app}/{l}.lproj/Localizable.strings")
                d = l10n.load_plist(f"{app}/{l}.lproj/Localizable.stringsdict")
                ok(f"{l}: strings and plural entry valid", {"probe.title", "probe.greeting"} <= set(s) and "probe.items %lld" in d and l10n.validate_stringsdict(d, l) == ([], []))
            except Exception as e:  # missing or malformed file
                ok(f"{l}: localisation files readable ({e.__class__.__name__})", False)
        ok("PrivacyInfo.xcprivacy validates", os.path.isfile(f"{app}/PrivacyInfo.xcprivacy") and bool(l10n.load_privacy(f"{app}/PrivacyInfo.xcprivacy")))
    if assets:
        ok("Assets.car present", os.path.isfile(f"{app}/Assets.car"))
    for f in files:
        ok(f"resource {f} present", os.path.exists(f"{app}/{f}"))
    return res
