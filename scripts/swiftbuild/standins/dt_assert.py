#!/usr/bin/env python3 -I
"""3.INIX-388: assert the DT* keys of a swbuild-built Info.plist (iOS, tvOS, visionOS, watchOS, macOS) have the shape of an Xcode-built bundle.

  dt_assert.py --app X.app [--xcode-version-plist FILE]     (library: check(info, version_plist); the version.plist defaults to $XCODE_VERSION_PLIST)
The oracle is examples/xcode-dt-oracle (Xcode 26.0 output). Our SDK is 27.0, so values are compared by rule, not by literal: DTPlatformName, DTCompiler
and the DTSDKName = DTPlatformName + DTPlatformVersion relation are exact; DTSDKBuild equals DTPlatformBuild and has the build-number shape; DTXcode is
the four digit form of the Xcode version and, with a version.plist, equal to it. Swift Build's own fallbacks (a host path, 99T999, 10989) are refused.
9.INIX-585: where examples/xcode-dt-oracle has a file for the version.plist's Xcode (xcode-27.0-dt-keys.json: macosx), every key of that platform is compared literally.
"""
import argparse, json, os, plistlib, re, sys

ORACLE = os.path.join(os.path.dirname(os.path.realpath(__file__)), "../../../examples/xcode-dt-oracle/xcode-26.0-dt-keys.json")
LITERAL = os.path.join(os.path.dirname(ORACLE), "xcode-{}-dt-keys.json")
BUILD = re.compile(r"^\d{2}[A-Z]\d{3,4}[a-z]?$")


def check(info, version_plist=os.environ.get("XCODE_VERSION_PLIST")):
    """Return the list of problems (empty when the keys match the Xcode oracle)."""
    bad = []
    oracle = json.load(open(ORACLE))
    plat = info.get("DTPlatformName")
    o = oracle.get(plat)
    if o is None:
        return [f"DTPlatformName {plat!r} is not in the oracle ({[k for k in oracle if not k.endswith('source')]})"]
    missing = sorted(set(o) - set(info))
    if missing: bad.append(f"keys missing against Xcode: {missing}")
    if info.get("DTCompiler") != o["DTCompiler"]: bad.append(f"DTCompiler {info.get('DTCompiler')!r} != {o['DTCompiler']!r}")
    if not re.fullmatch(r"\d+\.\d+", str(info.get("DTPlatformVersion"))): bad.append(f"DTPlatformVersion {info.get('DTPlatformVersion')!r}")
    if info.get("DTSDKName") != f"{plat}{info.get('DTPlatformVersion')}": bad.append(f"DTSDKName {info.get('DTSDKName')!r} is not {plat}{info.get('DTPlatformVersion')} (Xcode: {o['DTSDKName']!r})")
    for k in ("DTSDKBuild", "DTPlatformBuild", "DTXcodeBuild"):
        if not BUILD.fullmatch(str(info.get(k))) or info.get(k) == "99T999": bad.append(f"{k} {info.get(k)!r} is not a build number (Xcode: {o[k]!r})")
    if info.get("DTSDKBuild") != info.get("DTPlatformBuild"): bad.append("DTSDKBuild != DTPlatformBuild (equal in Xcode)")
    if not re.fullmatch(r"\d{4}", str(info.get("DTXcode"))) or info.get("DTXcode") == "10989": bad.append(f"DTXcode {info.get('DTXcode')!r} (Xcode: {o['DTXcode']!r})")
    if version_plist:
        v = plistlib.load(open(version_plist, "rb"))
        maj, mnr, pat = (list(map(int, v["CFBundleShortVersionString"].split("."))) + [0, 0])[:3]
        if (info.get("DTXcode"), info.get("DTXcodeBuild")) != (f"{maj * 100 + mnr * 10 + pat:04d}", v["ProductBuildVersion"]):
            bad.append(f"DTXcode/DTXcodeBuild {info.get('DTXcode')}/{info.get('DTXcodeBuild')} != version.plist {v['CFBundleShortVersionString']}/{v['ProductBuildVersion']}")
        bad += literal(info, v["CFBundleShortVersionString"])
    return bad


def literal(info, xcode):
    """9.INIX-585: the keys against Xcode's own output for this Xcode version and platform, literally; [] when there is no such oracle."""
    f = LITERAL.format(xcode if xcode.count(".") else xcode + ".0")
    o = json.load(open(f)).get(info.get("DTPlatformName")) if os.path.exists(f) else None
    return [f"{k} {info.get(k)!r} != Xcode {xcode}'s {v!r}" for k, v in sorted((o or {}).items()) if info.get(k) != v]


def self_test():
    o = json.load(open(ORACLE))
    good = dict(o["iphoneos"], DTPlatformVersion="27.0", DTSDKName="iphoneos27.0")
    assert check(good) == [], check(good)
    assert check(o["iphonesimulator"]) == []
    for plat in o:  # every Xcode oracle platform passes against itself, with its SDK name
        if plat != "source" and not plat.endswith("_source"): assert check(o[plat]) == [], plat
    for k, v in (("DTSDKName", "/home/x/swift-sdk.json"), ("DTXcodeBuild", "99T999"), ("DTXcode", "10989"), ("DTSDKBuild", ""), ("DTPlatformBuild", "23A340"), ("DTCompiler", "x")):
        assert check(dict(good, **{k: v})), k
    assert check({k: v for k, v in good.items() if k != "DTXcode"}), "missing key"
    assert check(dict(good, DTPlatformName="xros")), "platform not in oracle"
    o27 = json.load(open(LITERAL.format("27.0")))["macosx"]  # 9.INIX-585: the Xcode 27.0 macOS oracle passes by rule and literally, a one-key change fails literally
    assert check(o27) == [] and literal(o27, "27.0") == [] and literal(o27, "27") == [] and literal(o27, "27.1") == []
    for k in o27: assert literal(dict(o27, **{k: "x"}), "27.0") or k == "DTPlatformName", k  # a changed platform name has no 27.0 oracle; check() refuses it
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--app"); ap.add_argument("--xcode-version-plist"); ap.add_argument("--self-test", action="store_true"); a = ap.parse_args()
    if a.self_test: self_test(); sys.exit(0)
    ip = os.path.join(a.app, "Info.plist")
    if not os.path.isfile(ip): ip = os.path.join(a.app, "Contents", "Info.plist")  # macOS bundle layout
    p = check(plistlib.load(open(ip, "rb")), a.xcode_version_plist or os.environ.get("XCODE_VERSION_PLIST"))
    print("\n".join(p) or "dt ok"); sys.exit(1 if p else 0)
