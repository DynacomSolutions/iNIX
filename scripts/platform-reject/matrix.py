"""6.INIX-034: the platform-rejection matrix. Standard library only.

Five kinds of wrong input (wrong SDK, wrong target triple, unavailable symbol, extension-unsafe API, missing resource) times five lab families
(iOS app, iOS extensions, tvOS, macOS, Mac Catalyst). A cell is covered by a passing negative of a lab (the committed evidence of 6.INIX-029 to 033,
reused here, never repeated) or by a probe in PROBES below. Every negative asserts a specific diagnostic substring, not just a non-zero exit.
"""
import json, os, re

KINDS = ("wrong_sdk", "wrong_triple", "unavailable_symbol", "extension_unsafe", "missing_resource")
PLATFORMS = ("ios", "ios-extensions", "tvos", "macos", "catalyst")
LAB_EVIDENCE = {"ios": "inix-029", "ios-extensions": "inix-030", "tvos": "inix-031", "macos": "inix-032", "catalyst": "inix-033"}
# Cells that cannot exist, with the reason; every other cell must be covered.
NOT_APPLICABLE = {
    ("ios", "extension_unsafe"): "the iOS app has no extension; extension-unsafe API is exercised by the iOS extensions lab (6.INIX-030)",
    ("macos", "extension_unsafe"): "the Xcode 27.0 MacOSX SDK declares no AppKit API unavailable in extensions (NS_EXTENSION_UNAVAILABLE_MAC appears only in Foundation, CoreFoundation and unrelated frameworks); checked by the run",
}
RULES = (  # first match on the lab negative id without its -device/-simulator suffix (-simulator-x86_64 only in the committed evidence of runs before 10.INIX-942)
    ("wrong_sdk", r"^neg-wrong-sdk|^neg-device-triple-simulator-sdk"),
    ("wrong_triple", r"^neg-wrong-(platform|arch|minos)|^neg-macos-object-into-ios-link|^neg-cli-wrong-platform|^neg-catalyst-as-macos"),
    ("unavailable_symbol", r"^neg-(unavailable-api|ios-only-api|ios-only-import|coremotion|appkit|no-cross-import|catalyst-unavailable-api)"),
    ("extension_unsafe", r"^neg-extension-unsafe-api"),
    ("missing_resource", r"^neg-(no-assets-car|no-nib|no-arabic-strings|actool-brand-assets|catalyst-no-iossupport|missing-extension|no-privacy-userdefaults)"),
)


def classify(nid):
    base = re.sub(r"-(device|simulator|simulator-x86_64)$", "", nid)
    return next((k for k, rx in RULES if re.search(rx, base)), None), base


def ledger(evidence_dir):
    """{platform: {kind: sorted base ids}} of the passing lab negatives that assert a diagnostic."""
    out = {p: {k: set() for k in KINDS} for p in PLATFORMS}
    for plat, ev in LAB_EVIDENCE.items():
        for n in json.load(open(os.path.join(evidence_dir, f"{ev}-evidence.json")))["negative_tests"]:
            kind, base = classify(n["id"])
            if kind and n["result"] == "pass" and n["expected_failure"].strip() and not n["expected_failure"].startswith("none"):
                out[plat][kind].add(base)
    return {p: {k: sorted(v) for k, v in d.items()} for p, d in out.items()}


# tool: swiftc | clang-cc | clang-link | standin. sdk is the SDK directory name (27.0), objs are the setup objects linked (tv, ios, mac).
# expect: every string must appear in the output and the exit status must be non-zero (control: exit 0).
SRC = {
    "ok.swift": "import Foundation\npublic func f() -> Int { 1 }\n",
    "tv99.swift": "import Foundation\n@available(tvOS 99, *) func newer() {}\npublic func h() { newer() }\n",
    "mac99.swift": "import Foundation\n@available(macOS 99, *) func newer() {}\npublic func h() { newer() }\n",
    "nosym.swift": "import Foundation\npublic func h() { _ = ProcessInfo.processInfo.thisSymbolDoesNotExist }\n",
    "uiapp.swift": "import UIKit\n@MainActor public func g() { UIApplication.shared.open(URL(string: \"https://example.com\")!) }\n",
    "cm.m": "#import <CoreMotion/CoreMotion.h>\n",
}
BADGE = "{repo}/examples/ib-fixtures/ios/BadgeView.xib"
STANDIN = "{repo}/scripts/swiftbuild/standins/"
IBT = lambda plat: ["python3", "-I", STANDIN + "ibtool.py", "--compile", "{w}/o/x.nib", "--platform", plat, "--output-format", "human-readable-text", BADGE]
ACT = lambda plat: ["python3", "-I", STANDIN + "actool.py", "{w}/Missing.xcassets", "--compile", "{w}/o", "--platform", plat, "--minimum-deployment-target", "27.0",
                    "--output-format", "human-readable-text", "--output-partial-info-plist", "{w}/o/p.plist"]
PROBES = (
    # wrong SDK: the platform of the SDK and of the triple must match, and nothing falls back to the iOS SDK
    dict(id="ws-tvos-triple-ios-sdk", platform="tvos", kind="wrong_sdk", tool="swiftc", triple="arm64-apple-tvos27.0", sdk="iPhoneOS", src="ok.swift",
         expect=["using sysroot for 'iOS 27.0' but targeting 'arm64-apple-tvos27.0.0'", "unable to load standard library for target 'arm64-apple-tvos27.0'"]),
    dict(id="ws-ios-triple-tvos-sdk", platform="ios", kind="wrong_sdk", tool="swiftc", triple="arm64-apple-ios27.0", sdk="AppleTVOS", src="ok.swift",
         expect=["using sysroot for 'tvOS 27.0' but targeting 'arm64-apple-ios27.0.0'", "unable to load standard library for target 'arm64-apple-ios27.0'"]),
    dict(id="ws-macos-triple-ios-sdk", platform="macos", kind="wrong_sdk", tool="swiftc", triple="arm64-apple-macos27.0", sdk="iPhoneOS", src="ok.swift",
         expect=["using sysroot for 'iOS 27.0' but targeting 'arm64-apple-macosx27.0.0'", "unable to load standard library for target 'arm64-apple-macos27.0'"]),
    dict(id="ws-catalyst-triple-ios-sdk", platform="catalyst", kind="wrong_sdk", tool="swiftc", triple="arm64-apple-ios27.0-macabi", sdk="iPhoneOS", src="ok.swift",
         expect=["using sysroot for 'iOS 27.0' but targeting 'arm64-apple-ios27.0.0-macabi'", "unable to load standard library for target 'arm64-apple-ios27.0-macabi'"]),
    dict(id="ws-tvos-link-ios-sdk", platform="tvos", kind="wrong_sdk", tool="clang-link", triple="arm64-apple-tvos27.0", sdk="iPhoneOS", objs=["tv"],
         expect=["using sysroot for 'iOS 27.0' but targeting 'arm64-apple-tvos27.0.0'", "is incompatible with arm64 (tvOS27.0.0)"]),
    dict(id="ws-tvos-sdk-absent", platform="tvos", kind="wrong_sdk", tool="swiftc", triple="arm64-apple-tvos27.0", sdk="/nonexistent/AppleTVOS26.0.sdk", src="ok.swift", real_resource_dir=True,
         expect=["no such SDK: /nonexistent/AppleTVOS26.0.sdk", "unable to load standard library for target 'arm64-apple-tvos27.0'"]),
    # wrong triple: an object of one platform never links as another
    dict(id="wt-tvos-object-ios-link", platform="tvos", kind="wrong_triple", tool="clang-link", triple="arm64-apple-ios27.0", sdk="iPhoneOS", objs=["tv"],
         expect=["tv.o has platform tvOS, which is different from target platform iOS"]),
    dict(id="wt-ios-object-tvos-link", platform="ios", kind="wrong_triple", tool="clang-link", triple="arm64-apple-tvos27.0", sdk="AppleTVOS", objs=["ios"],
         expect=["ios.o has platform iOS, which is different from target platform tvOS"]),
    dict(id="wt-macos-object-tvos-link", platform="macos", kind="wrong_triple", tool="clang-link", triple="arm64-apple-tvos27.0", sdk="AppleTVOS", objs=["mac"],
         expect=["mac.o has platform macOS, which is different from target platform tvOS"]),
    dict(id="wt-tvos-link-control", platform="tvos", kind="wrong_triple", tool="clang-link", triple="arm64-apple-tvos27.0", sdk="AppleTVOS", objs=["tv"], control=True),
    dict(id="wt-tvos-object-macos-link", platform="tvos", kind="wrong_triple", tool="clang-link", triple="arm64-apple-macos27.0", sdk="MacOSX", objs=["tv"],
         expect=["tv.o has platform tvOS, which is different from target platform macOS"]),
    dict(id="wt-unknown-os", platform="tvos", kind="wrong_triple", tool="swiftc", triple="arm64-apple-tvosx27.0", sdk="AppleTVOS", src="ok.swift",
         expect=["unable to load standard library for target 'arm64-apple-tvosx27.0'"]),
    # unavailable symbol
    dict(id="us-tvos-future-api", platform="tvos", kind="unavailable_symbol", tool="swiftc", triple="arm64-apple-tvos27.0", sdk="AppleTVOS", src="tv99.swift",
         expect=["'newer()' is only available in tvOS 99 or newer"]),
    dict(id="us-macos-future-api", platform="macos", kind="unavailable_symbol", tool="swiftc", triple="arm64-apple-macos27.0", sdk="MacOSX", src="mac99.swift",
         expect=["'newer()' is only available in macOS 99 or newer"]),
    dict(id="us-tvos-missing-member", platform="tvos", kind="unavailable_symbol", tool="swiftc", triple="arm64-apple-tvos27.0", sdk="AppleTVOS", src="nosym.swift",
         expect=["value of type 'ProcessInfo' has no member 'thisSymbolDoesNotExist'"]),
    dict(id="us-tvos-ios-only-header", platform="tvos", kind="unavailable_symbol", tool="clang-cc", triple="arm64-apple-tvos27.0", sdk="AppleTVOS", src="cm.m",
         expect=["'CoreMotion/CoreMotion.h' file not found"]),
    # extension-unsafe API: the same source builds as an app and is rejected with -application-extension
    dict(id="eu-tvos-extension", platform="tvos", kind="extension_unsafe", tool="swiftc", triple="arm64-apple-tvos27.0", sdk="AppleTVOS", src="uiapp.swift", flags=["-application-extension"],
         expect=["'shared' is unavailable in application extensions for tvOS"]),
    dict(id="eu-catalyst-extension", platform="catalyst", kind="extension_unsafe", tool="swiftc", triple="arm64-apple-ios27.0-macabi", sdk="MacOSX", src="uiapp.swift",
         flags=["-Fsystem", "{sdk}/System/iOSSupport/System/Library/Frameworks", "-application-extension"], expect=["'shared' is unavailable in application extensions for Mac Catalyst"]),
    dict(id="eu-catalyst-app-control", platform="catalyst", kind="extension_unsafe", tool="swiftc", triple="arm64-apple-ios27.0-macabi", sdk="MacOSX", src="uiapp.swift", control=True,
         flags=["-Fsystem", "{sdk}/System/iOSSupport/System/Library/Frameworks"]),
    dict(id="eu-tvos-app-control", platform="tvos", kind="extension_unsafe", tool="swiftc", triple="arm64-apple-tvos27.0", sdk="AppleTVOS", src="uiapp.swift", control=True),
    # missing resource: platform-specific resource compilers and frameworks that do not exist for the platform
    dict(id="mr-tvos-ibtool", platform="tvos", kind="missing_resource", tool="standin", argv=IBT("appletvos"), expect=["unsupported platform 'appletvos'"]),
    dict(id="mr-ios-ibtool-control", platform="ios", kind="missing_resource", tool="standin", argv=IBT("iphoneos"), control=True),
    dict(id="mr-macos-ibtool", platform="macos", kind="missing_resource", tool="standin", argv=IBT("macosx"), expect=["unsupported platform 'macosx'"]),
    dict(id="mr-tvos-actool-missing-catalogue", platform="tvos", kind="missing_resource", tool="standin", argv=ACT("appletvos"), expect=["Missing.xcassets: error: asset catalogue not found"]),
    dict(id="mr-macos-actool-missing-catalogue", platform="macos", kind="missing_resource", tool="standin", argv=ACT("macosx"), expect=["Missing.xcassets: error: asset catalogue not found"]),
    dict(id="mr-tvos-ios-only-framework", platform="tvos", kind="missing_resource", tool="clang-link", triple="arm64-apple-tvos27.0", sdk="AppleTVOS", objs=["tv"], frameworks=["CoreMotion"],
         expect=["framework not found for -framework CoreMotion"]),
    dict(id="mr-macos-uikit-framework", platform="macos", kind="missing_resource", tool="clang-link", triple="arm64-apple-macos27.0", sdk="MacOSX", objs=["mac"], frameworks=["UIKit"],
         expect=["framework not found for -framework UIKit"]),
)


def gaps(covered):
    """Required (platform, kind) cells with no coverage. covered: {platform: {kind: [ids]}}."""
    return [(p, k) for p in PLATFORMS for k in KINDS if (p, k) not in NOT_APPLICABLE and not covered[p][k]]


def merged(led):
    out = {p: {k: list(led[p][k]) for k in KINDS} for p in PLATFORMS}
    for pr in PROBES:
        if not pr.get("control"):
            out[pr["platform"]][pr["kind"]].append(pr["id"])
    return out
