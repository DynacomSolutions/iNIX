#!/usr/bin/env python3
"""Read the record of vm_compare.py (8.INIX-268) and say where Linux-signed watchOS and visionOS bundles differ from Xcode-built ones. Offline, standard library, Python 3.9 compatible.

  compare.py VM.json [--out FILE]
  compare.py --self-test

For three pairs (watch-only app, iPhone app with a companion watch app, visionOS app) the Linux IPA and the Xcode product are compared on:
 - Info.plist keys: keys only one side has, and the value of the keys that decide where an app installs (KEYS below);
 - per Mach-O file, the CodeDirectory list of each slice: version, hash types, page size, flags, special slots, execSeg flags (`cd_summary`), for the Linux signature, Apple's `codesign` over the
   same bytes (apple_resign) and Xcode's own signature. Differences that follow from the identity (identifier, team, sizes, digests) are not reported, only structure.
"""
import argparse, json, sys

# Info.plist keys that decide the platform, the install path or the device family; compared by value
KEYS = ("WKApplication", "WKWatchOnly", "WKCompanionAppBundleIdentifier", "WKRunsIndependentlyOfCompanionApp", "UIDeviceFamily", "UIRequiredDeviceCapabilities", "MinimumOSVersion",
        "DTPlatformName", "CFBundleSupportedPlatforms", "LSApplicationLaunchProhibited", "ITSWatchOnlyContainer", "UISupportedInterfaceOrientations", "UILaunchScreen")
# which Linux IPA, which Xcode product (tag, product), and the nested watch app path inside each
PAIRS = {"watch-only": ("watchonly", "WatchOnly-watchOS", "WatchOnly.app"), "companion": ("companion", "WatchCompanion-iOS", "WatchCompanion.app"), "visionos": ("visionos", "VisionProbe-visionOS", "VisionProbe.app")}


def cd_summary(sig):
    """[(slot, version, hashType, pageSize_log2, flag names, execSeg flags, special slot numbers)] of one slice's CodeDirectories, in slot order. Pure structure."""
    return [(b["slot"], b["version"], b["hashType"], b["pageSize_log2"], tuple(b["flag_names"]), (b.get("execSeg") or {}).get("flags"), tuple(sorted(b["special"], key=int)))
            for b in sig.get("superblob", {}).get("blobs", []) if "hashType" in b]


def key_diff(a, b, keys=KEYS):
    """Info.plist dictionaries -> {only_a, only_b, differ} where differ lists KEYS whose values differ."""
    return {"only_linux": sorted(set(a) - set(b)), "only_xcode": sorted(set(b) - set(a)), "differ": {k: [a[k], b[k]] for k in keys if k in a and k in b and a[k] != b[k]}}


def main_info(rec, app_name=None):
    """The Info.plist of the bundle itself (the shortest path) and of any nested Watch app, from a describe() record."""
    infos = rec["info"]; top = min(infos, key=lambda p: p.count("/")); watch = next((p for p in infos if "/Watch/" in "/" + p and p.count("/") == 2), None)
    return infos[top], (infos[watch] if watch else None)


def sigs(rec):
    """{relative Mach-O path: [cd_summary per slice]}"""
    return {p: [cd_summary(s) for s in m["signature"]] for p, m in rec["macho"].items()}


def pick_xcode(vm, tag, product):
    r = vm["xcode_built"].get(tag, {})
    return (r.get("products") or {}).get(product), r


def compare(vm):
    out = {}
    for name, (lin, tag, prod) in PAIRS.items():
        lrec = vm["linux_signed"].get(lin); arec = vm["apple_resign"].get(lin); xrec, xmeta = pick_xcode(vm, tag, prod)
        o = out[name] = {"linux": bool(lrec), "xcode": bool(xrec), "xcode_build_exit": xmeta.get("build_exit")}
        if not (lrec and xrec): continue
        li, lw = main_info(lrec); xi, xw = main_info(xrec)
        o["info_plist"] = key_diff(li, xi)
        if lw and xw: o["info_plist_watch_app"] = key_diff(lw, xw)
        ls, xs = sigs(lrec), sigs(xrec); as_ = sigs(arec) if arec else {}
        o["codedirectory"] = {"linux": {p: v for p, v in ls.items()}, "apple_codesign_over_linux_bytes": as_, "xcode": xs}
    return out


def self_test():
    sig = {"superblob": {"blobs": [{"slot": "CodeDirectory", "version": "0x20400", "hashType": 1, "pageSize_log2": 14, "flag_names": ["adhoc"], "special": {"2": "aa", "1": "bb"}, "execSeg": {"flags": "0x1"}},
                                   {"slot": "Requirements"}, {"slot": "0x1000", "version": "0x20400", "hashType": 2, "pageSize_log2": 14, "flag_names": [], "special": {}}]}}
    assert cd_summary(sig) == [("CodeDirectory", "0x20400", 1, 14, ("adhoc",), "0x1", ("1", "2")), ("0x1000", "0x20400", 2, 14, (), None, ())]
    d = key_diff({"WKWatchOnly": True, "A": 1, "UIDeviceFamily": [4]}, {"WKWatchOnly": True, "B": 2, "UIDeviceFamily": [4, 1]})
    assert d == {"only_linux": ["A"], "only_xcode": ["B"], "differ": {"UIDeviceFamily": [[4], [4, 1]]}}, d
    rec = lambda fam: {"info": {"Info.plist": {"UIDeviceFamily": fam}}, "macho": {"X": {"signature": [sig]}}}
    vm = {"linux_signed": {"watchonly": rec([4])}, "apple_resign": {"watchonly": rec([4])}, "xcode_built": {"WatchOnly-watchOS": {"build_exit": 0, "products": {"WatchOnly.app": rec([4, 1])}}}}
    c = compare(vm)["watch-only"]
    assert c["info_plist"]["differ"] == {"UIDeviceFamily": [[4], [4, 1]]} and c["codedirectory"]["xcode"]["X"][0][0][2] == 1, c
    assert compare(vm)["visionos"] == {"linux": False, "xcode": False, "xcode_build_exit": None}
    print("self-test compare: structure of CodeDirectories, Info.plist key diff and pairing pass")


def main():
    if sys.argv[1:] == ["--self-test"]: return self_test()
    ap = argparse.ArgumentParser(); ap.add_argument("vm"); ap.add_argument("--out"); a = ap.parse_args()
    out = compare(json.load(open(a.vm))); print(json.dumps(out, indent=1, sort_keys=True))
    if a.out: json.dump(out, open(a.out, "w"), indent=1, sort_keys=True)


if __name__ == "__main__": main()
