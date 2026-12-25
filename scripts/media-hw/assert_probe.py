#!/usr/bin/env python3 -I
"""5.INIX-026: assert an assembled media, graphics or hardware probe bundle against its entry in examples/media-hw-probes/probes.json.

  python3 -I assert_probe.py APP API_ID PLATFORM [--probes FILE] [--entitlements FILE]
PLATFORM is ios, iossimulator, tvos or macos. Checks, on top of scripts/bundle/check.py (layout, Mach-O platform, minos): the API exists on
the platform, the framework is linked, every usage string is present and non-empty, the source scan of scripts/l10n finds no used API without
its key, background modes and device capabilities (iOS family), sandbox entitlements (macOS, from the entitlements file) and the compiled
resources (metallib container, mlmodelc). Nothing is executed. Exit 0 only if every check holds.
"""
import argparse, json, os, plistlib, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for d in ("bundle", "l10n"):
    sys.path.insert(0, os.path.join(REPO, "scripts", d))
sys.path.append(os.path.join(REPO, "scripts", "metal-wine"))  # last: it has its own run.py and verify.py
import check as bundle_check, common, l10n, pipeline_assert  # noqa: E402

PLAT = {"ios": "iphoneos", "iossimulator": "iphonesimulator", "tvos": "appletvos", "macos": "macosx"}
METAL_OS = {"ios": "ios", "iossimulator": "ios-simulator", "tvos": "tvos", "macos": "macosx"}


def run(app, api_id, platform, probes, entitlements=None, srcdir=None):
    res = {}
    ok = lambda n, c: res.__setitem__(n, bool(c))
    api = next((a for a in probes["apis"] if a["id"] == api_id), None)
    if api is None:
        return {f"API {api_id} is in probes.json": False}
    ok(f"{api['framework']} is available on {platform}", platform in api["platforms"])
    mac, family = platform == "macos", platform in ("ios", "iossimulator")
    root = os.path.join(app, "Contents") if mac else app
    rsrc = os.path.join(root, "Resources") if mac else root
    res.update({k.split(": ", 1)[1]: v for k, v in bundle_check.check(app, platform=PLAT[platform]).items()})
    info = plistlib.load(open(os.path.join(root, "Info.plist"), "rb"))
    exe = os.path.join(root, "MacOS" if mac else "", info["CFBundleExecutable"])
    mo = common.macho(exe)
    ok(f"links {api['framework']}.framework", mo is not None and any(f"/{api['framework']}.framework/" in d for d in mo["deps"]))
    for k in api["usage"]:
        ok(f"{k} is a non-empty string", isinstance(info.get(k), str) and info[k].strip() != "")
    if srcdir:
        errs = l10n.check_usage(info, [srcdir])
        ok("every used privacy-sensitive API has its usage key" + "".join(f" ({e})" for e in errs), not errs)
    bg = set(api["background_modes"]) if family else set()
    ok(f"UIBackgroundModes {sorted(bg) or 'absent'}", set(info.get("UIBackgroundModes", [])) == bg)
    caps = None if mac else {"arm64", *(api["device_caps"] if family else [])}  # tvOS keeps arm64 only: the iOS capability names do not apply
    ok(f"UIRequiredDeviceCapabilities {'include ' + str(sorted(caps)) if caps else 'absent'}",
       caps <= set(info.get("UIRequiredDeviceCapabilities", [])) if caps else "UIRequiredDeviceCapabilities" not in info)
    if mac and api["entitlements"]:
        ent = plistlib.load(open(entitlements, "rb")) if entitlements and os.path.isfile(entitlements) else {}
        for k, v in api["entitlements"].items():
            ok(f"entitlement {k} is {v}", ent.get(k) == v)
    for name, plats in api["resources"].items():
        p = os.path.join(rsrc, name)
        if platform not in plats:
            ok(f"{name} not shipped on {platform}", not os.path.exists(p))
        elif name.endswith(".metallib"):
            # 4.INIX-169: a library built from the probe's own shader; target OS and version come from the executable's LC_BUILD_VERSION, the function list from probes.json
            try:
                funcs = [tuple(x.split(":")) for x in api["metallib_functions"]]
                for k, v in pipeline_assert.check(open(p, "rb").read(), METAL_OS[platform], mo["minos"], funcs).items(): ok(f"{name}: {k}", v)
            except (OSError, KeyError, TypeError):
                ok(f"{name} is a valid MTLB container", False)
        else:
            ok(f"{name} holds coremldata.bin", os.path.isfile(os.path.join(p, "coremldata.bin")))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("app"); ap.add_argument("api"); ap.add_argument("platform", choices=sorted(PLAT))
    ap.add_argument("--probes", default=os.path.join(REPO, "examples/media-hw-probes/probes.json")); ap.add_argument("--entitlements")
    a = ap.parse_args()
    probes = json.load(open(a.probes))
    res = run(a.app, a.api, a.platform, probes, a.entitlements, os.path.join(os.path.dirname(a.probes), "probes", a.api))
    for k, v in res.items():
        print(("ok   " if v else "FAIL ") + k)
    sys.exit(0 if all(res.values()) else 1)


if __name__ == "__main__":
    main()
