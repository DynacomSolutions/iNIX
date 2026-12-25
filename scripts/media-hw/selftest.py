#!/usr/bin/env python3
"""Offline self-test for the media, graphics and hardware probe assertions (5.INIX-026): python3 -I scripts/media-hw/selftest.py
Assembles a synthetic bundle (load commands only, no code) for every API on every platform it supports, using the committed metallibs built from Probe.metal by
Apple's metal.exe (4.INIX-169) and the mlmodelc from 4.INIX-021, and checks assert_probe accepts it. Then mutates: missing usage string, missing background mode, missing
capability, missing entitlement, missing or invalid resource, API not available on the platform. Every mutant must be rejected.
Scratch goes under $INIX_TEST_TMPDIR (default: the system temporary directory)."""
import copy, json, os, plistlib, re, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import assert_probe, builder
from common import make_macho
sys.path.insert(0, os.path.join(builder.REPO, "scripts/appletools"))
import coreml as apple_coreml, metal as apple_metal, msl as apple_msl

REPO = builder.REPO
EX = os.path.join(REPO, "examples/media-hw-probes")
P = json.load(open(f"{EX}/probes.json"))
T = tempfile.mkdtemp(prefix="inix026-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
MAC = {"macos": "macosx", "ios": "iphoneos", "iossimulator": "iphonesimulator", "tvos": "appletvos"}

_SYNTH_DIR = os.path.join(T, "synth-resources")
os.makedirs(_SYNTH_DIR, exist_ok=True)
_PROBE_SRC = open(f"{EX}/probes/metal/Probe.metal").read()
_SHADER_SRC = open(os.path.join(REPO, "examples/appletools-fixtures/Shader.metal")).read()


def _compile_mlib(src_text, platform, minos=None, src_name="Probe.metal"):
    if minos is None:
        return apple_msl.compile_library_native(src_text, platform=platform, src=src_name)[1]
    orig = apple_metal.PLATFORM[platform]
    maj, mn = minos
    triple = re.sub(r"\d+\.\d+\.\d+", f"{maj}.{mn}.0", orig["triple"], count=1)
    apple_metal.PLATFORM[platform] = dict(orig, osver=maj, triple=triple)
    try:
        return apple_msl.compile_library_native(src_text, platform=platform, src=src_name)[1]
    finally:
        apple_metal.PLATFORM[platform] = orig


_PROBE_MLIB = {}
for _pl, _mp, _ver in (("macos", "macosx", (14, 0)), ("ios", "iphoneos", (17, 0)), ("iossimulator", "iphonesimulator", (17, 0))):
    _p = os.path.join(_SYNTH_DIR, f"probe-{_pl}.metallib")
    open(_p, "wb").write(_compile_mlib(_PROBE_SRC, _mp, _ver, "Probe.metal"))
    _PROBE_MLIB[_pl] = _p
_TEMPLATE_MLIB = os.path.join(_SYNTH_DIR, "shader-iphoneos.metallib")
open(_TEMPLATE_MLIB, "wb").write(_compile_mlib(_SHADER_SRC, "iphoneos", (17, 0), "Shader.metal"))
_OTHER_VER_MLIB = os.path.join(_SYNTH_DIR, "compute-ios.metallib")
open(_OTHER_VER_MLIB, "wb").write(_compile_mlib(_PROBE_SRC, "iphoneos", (16, 0), "Probe.metal"))
_TINY_MLMODELC = os.path.join(_SYNTH_DIR, "Tiny.mlmodelc")
for _rel, _data in apple_coreml.compile_model(open(os.path.join(REPO, "examples/appletools-fixtures/Tiny.mlmodel"), "rb").read(), "Tiny").items():
    _dst = os.path.join(_TINY_MLMODELC, _rel)
    os.makedirs(os.path.dirname(_dst), exist_ok=True)
    open(_dst, "wb").write(_data)


def res_for(platform):
    return {"default.metallib": _PROBE_MLIB.get(platform, _PROBE_MLIB["ios"]), "Tiny.mlmodelc": _TINY_MLMODELC}


def bundle(api, platform, tag="ok"):
    exe = os.path.join(T, "exe"); minos = (14, 0) if platform == "macos" else (17, 0)
    dep = f"/System/Library/Frameworks/{api['framework']}.framework/{api['framework']}"
    open(exe, "wb").write(make_macho(MAC[platform], [dep, "/usr/lib/libSystem.B.dylib"], minos=minos))
    out = os.path.join(T, f"{api['id']}-{platform}-{tag}"); os.makedirs(out)
    return builder.build(api, platform, exe, out, res_for(platform))


def ents(api, drop=None):
    p = os.path.join(T, f"{api['id']}.entitlements"); e = {k: v for k, v in api["entitlements"].items() if k != drop}
    plistlib.dump(e, open(p, "wb")); return p


def verdict(app, api, platform, probes=P, e=None):
    return assert_probe.run(app, api["id"], platform, probes, e or ents(api), os.path.join(EX, "probes", api["id"]))


def plist_path(app, platform): return os.path.join(app, "Contents/Info.plist" if platform == "macos" else "Info.plist")


def edit(app, platform, fn):
    p = plist_path(app, platform); d = plistlib.load(open(p, "rb")); fn(d); plistlib.dump(d, open(p, "wb"), fmt=plistlib.FMT_XML if platform == "macos" else plistlib.FMT_BINARY)


def main():
    n = 0
    # Source and manifest consistency.
    for a in P["apis"]:
        src = open(f"{EX}/probes/{a['id']}/main.swift").read()
        assert re.search(r"\b" + a["symbol"] + r"\b", src) and f"import {a['framework']}" in src, a["id"]
        assert set(a["platforms"]) <= set(MAC) and all(set(v) <= set(a["platforms"]) for v in a["resources"].values()), a["id"]
    # Good bundles are accepted.
    for a in P["apis"]:
        for pl in a["platforms"]:
            r = verdict(bundle(a, pl), a, pl); bad = [k for k, v in r.items() if not v]
            assert not bad, (a["id"], pl, bad); n += 1
    print(f"ok: {n} good bundles accepted")

    def reject(label, api_id, pl, mutate, want, probes=P, usage_only=False):
        a = next(x for x in probes["apis"] if x["id"] == api_id); app = bundle(a, pl, tag=re.sub(r"\W", "", label)); e = None
        mutate(app, a) if mutate else None
        r = verdict(app, a, pl, probes, e)
        failed = [k for k, v in r.items() if not v]
        assert any(want in k for k in failed), f"{label}: wanted a failure containing '{want}', got {failed}"
        print(f"rejected: {label}"); return 1

    for a in P["apis"]:
        for k in a["usage"]:
            reject(f"{a['id']} without {k}", a["id"], "ios", lambda app, a, k=k: edit(app, "ios", lambda d: d.pop(k)), k)
            reject(f"{a['id']} with blank {k}", a["id"], "macos" if "macos" in a["platforms"] else "ios", lambda app, a, k=k: edit(app, "macos" if "macos" in a["platforms"] else "ios", lambda d: d.update({k: " "})), k)
    reject("corelocation without UIBackgroundModes location", "corelocation", "ios", lambda app, a: edit(app, "ios", lambda d: d.pop("UIBackgroundModes")), "UIBackgroundModes")
    reject("avfoundation with a stray background mode", "avfoundation", "ios", lambda app, a: edit(app, "ios", lambda d: d.update(UIBackgroundModes=["audio", "voip"])), "UIBackgroundModes")
    reject("corebluetooth without bluetooth-le", "corebluetooth", "iossimulator", lambda app, a: edit(app, "iossimulator", lambda d: d.update(UIRequiredDeviceCapabilities=["arm64"])), "UIRequiredDeviceCapabilities")
    a = next(x for x in P["apis"] if x["id"] == "corebluetooth")
    r = verdict(bundle(a, "macos", "noent"), a, "macos", e=ents(a, drop="com.apple.security.device.bluetooth"))
    assert not r["entitlement com.apple.security.device.bluetooth is True"]; print("rejected: macOS corebluetooth without the bluetooth entitlement")
    reject("metal without default.metallib", "metal", "ios", lambda app, a: os.remove(os.path.join(app, "default.metallib")), "default.metallib")
    reject("metal with a truncated metallib", "metal", "macos", lambda app, a: open(os.path.join(app, "Contents/Resources/default.metallib"), "ab").write(b"x") or None, "valid MTLB")
    reject("metal with the iOS metallib on macOS", "metal", "macos", lambda app, a: shutil.copy(_PROBE_MLIB["ios"], os.path.join(app, "Contents/Resources/default.metallib")), "OS byte")
    reject("metal with the device metallib on the simulator", "metal", "iossimulator", lambda app, a: shutil.copy(_PROBE_MLIB["ios"], os.path.join(app, "default.metallib")), "OS byte")
    reject("metal with the template library (one kernel, no fragment)", "metal", "ios", lambda app, a: shutil.copy(_TEMPLATE_MLIB, os.path.join(app, "default.metallib")), "function list")
    reject("metal with a library for another deployment target", "metal", "ios", lambda app, a: shutil.copy(_OTHER_VER_MLIB, os.path.join(app, "default.metallib")), "OS version")
    reject("coreml without Tiny.mlmodelc", "coreml", "tvos", lambda app, a: shutil.rmtree(os.path.join(app, "Tiny.mlmodelc")), "Tiny.mlmodelc")
    reject("metal on tvOS shipping a metallib", "metal", "tvos", lambda app, a: shutil.copy(_PROBE_MLIB["ios"], os.path.join(app, "default.metallib")), "not shipped")
    # API not available on the platform: the matrix says no, so a bundle for it is rejected.
    a = next(x for x in P["apis"] if x["id"] == "coremotion"); app = bundle(dict(a, platforms=a["platforms"] + ["tvos"]), "tvos", "unavail")
    assert not verdict(app, a, "tvos")["CoreMotion is available on tvos"]; print("rejected: CoreMotion on tvOS")
    # Source scan: dropping the manifest's usage key must not hide a used API.
    q = copy.deepcopy(P); next(x for x in q["apis"] if x["id"] == "corelocation")["usage"] = {}
    reject("corelocation source scan finds the unmapped key", "corelocation", "ios", lambda app, a: edit(app, "ios", lambda d: d.pop("NSLocationWhenInUseUsageDescription", None)), "usage key", probes=q)
    shutil.rmtree(T); print("media-hw self-test passed")


main()
