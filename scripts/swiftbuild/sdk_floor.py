#!/usr/bin/env python3 -I
"""Make a Swift SDK bundle copy record the SDK's own version in LC_BUILD_VERSION `sdk` (INIX-079).

  sdk_floor.py --bundle SDKS/darwin.artifactbundle     (rewrites the copy in place; never point it at ~/.swiftpm)
  sdk_floor.py --self-test

Why: SwiftPM runs swiftc with `-sdk <sdkRootPath>`. swift-driver turns that into `--sysroot` for the clang link step
and clang only reads SDKSettings.json for `-isysroot`, so ld64.lld gets `-platform_version <os> <minos> <minos>`
(the sdk field equals minos). `-Xclang-linker -isysroot -Xclang-linker <SDK>` makes clang pass the real version.
SwiftPM applies a toolset's `swiftCompiler.extraCLIOptions` to every swiftc call, including the link; `linker.extraCLIOptions`
would only reach ld64.lld (as `-Xlinker`). The SDK differs per triple, so each triple gets its own toolset file with
the absolute SDK path of this copy (the copy is machine specific anyway).
"""
import json, os, sys, tempfile

FLAG = "-isysroot"


def apply(bundle):
    mp = os.path.join(bundle, "swift-sdk.json")
    m = json.load(open(mp))
    for triple, props in m["targetTriples"].items():
        sdk = os.path.abspath(os.path.join(bundle, props["sdkRootPath"]))
        if not os.path.isfile(os.path.join(sdk, "SDKSettings.json")):
            raise SystemExit(f"{sdk}/SDKSettings.json not found")
        paths = props.get("toolsetPaths", [])
        if not paths:
            raise SystemExit(f"{triple} has no toolset to extend")
        tp = os.path.join(bundle, paths[0])
        t = json.load(open(tp))
        opts = t.setdefault("swiftCompiler", {}).setdefault("extraCLIOptions", [])
        if FLAG in opts:  # made from an earlier copy: point the flag at this copy's SDK
            i = opts.index(FLAG); del opts[i - 1:i + 3]
        opts += ["-Xclang-linker", FLAG, "-Xclang-linker", sdk]
        # rootPath is relative to the toolset file; keep it resolvable from the bundle root
        name = f"toolset-sdkfloor-{triple}.json"
        json.dump(t, open(os.path.join(bundle, name), "w"), indent=1)
        props["toolsetPaths"] = [name]
    json.dump(m, open(mp + ".tmp", "w")); os.replace(mp + ".tmp", mp)


def self_test():
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(f"{t}/S/a.sdk"); open(f"{t}/S/a.sdk/SDKSettings.json", "w").write("{}")
        json.dump({"rootPath": "x", "swiftCompiler": {"extraCLIOptions": ["-use-ld=lld"]}}, open(f"{t}/toolset.json", "w"))
        json.dump({"targetTriples": {"arm64-apple-ios": {"sdkRootPath": "S/a.sdk", "toolsetPaths": ["toolset.json"]}}}, open(f"{t}/swift-sdk.json", "w"))
        apply(t); apply(t)  # second run must not duplicate the flag
        p = json.load(open(f"{t}/swift-sdk.json"))["targetTriples"]["arm64-apple-ios"]["toolsetPaths"]
        assert p == ["toolset-sdkfloor-arm64-apple-ios.json"], p
        o = json.load(open(f"{t}/{p[0]}"))["swiftCompiler"]["extraCLIOptions"]
        assert o == ["-use-ld=lld", "-Xclang-linker", "-isysroot", "-Xclang-linker", os.path.abspath(f"{t}/S/a.sdk")], o
        assert json.load(open(f"{t}/toolset.json"))["swiftCompiler"]["extraCLIOptions"] == ["-use-ld=lld"]
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif len(sys.argv) == 3 and sys.argv[1] == "--bundle":
        apply(sys.argv[2])
    else:
        sys.exit("usage: sdk_floor.py --bundle DIR | --self-test")
