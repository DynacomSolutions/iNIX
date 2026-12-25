"""7.INIX-215, 7.INIX-216, 7.INIX-337, 7.INIX-338 and 7.INIX-290: the target and probe tables for the shared 5.INIX-024, 025 and 026 probes on watchOS and visionOS (stdlib only, no SDK needed)."""
import glob, json, os

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SDKV = "27.0"
DEPLOY = os.environ.get("INIX_DEPLOYMENT_TARGET", SDKV)  # 10.INIX-396: the visionOS simulator probes built for the 26.0 runtime of the VM, as Xcode builds an older target against the 27.0 SDK
# id -> label (inventory platform), evidence family, SDK dir, triple, assembler platform, LC_BUILD_VERSION platform id, minos, Mach-O (cputype, cpusubtype)
TARGETS = {
    "watch-arm64_32": dict(label="watchOS", family="215", sdk="WatchOS", triple="arm64_32-apple-watchos10.0", plat="watchos", pid=4, minos="10.0", cpu=(0x0200000C, 1)),
    "watch-arm64": dict(label="watchOS", family="215", sdk="WatchOS", triple="arm64-apple-watchos26.0", plat="watchos", pid=4, minos="26.0", cpu=(0x0100000C, 0)),  # the compiler clamps arm64 watchOS to 26.0 (7.INIX-035)
    "watch-sim": dict(label="watchOS", family="215", sdk="WatchSimulator", triple="arm64-apple-watchos10.0-simulator", plat="watchsimulator", pid=9, minos="10.0", cpu=(0x0100000C, 0)),
    "vision-dev": dict(label="visionOS", family="216", sdk="XROS", triple="arm64-apple-xros27.0", plat="xros", pid=11, minos="27.0", cpu=(0x0100000C, 0)),
    "vision-sim": dict(label="visionOS", family="216", sdk="XRSimulator", triple=f"arm64-apple-xros{DEPLOY}-simulator", plat="xrsimulator", pid=12, minos=DEPLOY, cpu=(0x0100000C, 0)),
}
PN = {"urlsession": ("urlsession", ["Security"], []), "network": ("network", ["Network"], []), "filemanager": ("filemanager", [], []), "sqlite": ("sqlite3", [], ["-lsqlite3"]),
      "coredata": ("coredata", ["CoreData"], []), "swiftdata": ("swiftdata", ["SwiftData", "CoreData"], []), "keychain": ("keychain", ["Security"], []), "cryptokit": ("cryptokit", ["CryptoKit"], [])}
# Tokens in a compiler diagnostic that mark an API the SDK removes from a platform.
UNAVAILABLE = ("is unavailable in", "no such module")


def probes(repo=REPO):
    """Every shared probe as a dict: id, group, rows (inventory ids it evidences, first = primary), srcs, fw (linked frameworks), link (extra linker args), macros, usage, res."""
    out = []
    pn = f"{repo}/examples/persist-net/probes"
    for api, (row, fw, extra) in PN.items():
        out.append(dict(id=f"pn-{api}", group="persist-net", rows=[row], srcs=[f"{pn}/{api}.swift", f"{pn}/Main.swift"], fw=["Foundation", *fw], link=extra,
                        macros="swiftdata" if api == "swiftdata" else None, usage=[], res=["Fixture.momd", "Fixture-1to2.cdm"] if api == "coredata" else []))
    mh = json.load(open(f"{repo}/examples/media-hw-probes/probes.json"))
    for a in mh["apis"]:
        out.append(dict(id=f"mh-{a['id']}", group="media-hw", rows=[a["csv_id"]], srcs=[f"{repo}/examples/media-hw-probes/probes/{a['id']}/main.swift"], fw=["Foundation", a["framework"]], link=[],
                        macros=None, usage=sorted(a["usage"]), usage_map=a["usage"], res=sorted(a["resources"])))
    ui = f"{repo}/examples/ui-probes"
    core = sorted(glob.glob(f"{ui}/Sources/UIProbesCore/*.swift"))
    for kind, d, fw in (("swiftui", "swiftui", ["SwiftUI"]), ("uikit", "uikit", ["UIKit"])):
        for var in ("prog", "res"):
            app = f"{ui}/probes/{d}/{'ProgrammaticApp' if var == 'prog' else 'ResourceApp'}.swift"
            more = f"{ui}/probes/{d}/{'ProbeViews' if kind == 'swiftui' else 'UIKitProbes'}.swift"
            rows = ["swiftui", "swiftui-navstack", "accessibility"] if kind == "swiftui" else ["uikit", "accessibility"]
            out.append(dict(id=f"ui-{kind}-{var}", group="ui-probes", rows=rows + (["l10n-xcstrings", "l10n-stringsdict", "privacy-manifest", "asset-catalog"] if var == "res" else []),
                            srcs=[*core, app, more], fw=["Foundation", *fw], link=[], macros="swiftui", usage=[], res=["lproj", "PrivacyInfo.xcprivacy", "Assets.car"] if var == "res" else []))
    # 7.INIX-337: rows no 024 to 026 probe covers, built for watchOS only (visionOS is 7.INIX-290).
    wv = f"{repo}/scripts/watch-vision-probes/sources"
    for pid, row, src, fw in (("ws-system-stat", "system-stat", "SystemStat", []), ("ws-uikit-nstexttable", "uikit-nstexttable", "NSTextTable", ["UIKit"])):
        out.append(dict(id=pid, group="watch-extra", labels=["watchOS"], rows=[row], srcs=[f"{wv}/{src}.swift", f"{repo}/examples/persist-net/probes/Main.swift"], fw=["Foundation", *fw], link=[], macros=None, usage=[], res=[]))
    # 7.INIX-338: WatchConnectivity and storyboard, built for visionOS only (the watchOS cells have other owners).
    for pid, row, src, fw, res in (("vs-watchconnectivity", "watchconnectivity", "WatchConnectivity", ["WatchConnectivity"], []), ("vs-storyboard", "storyboard", "Storyboard", ["UIKit"], ["Main.storyboardc"])):
        out.append(dict(id=pid, group="vision-extra", labels=["visionOS"], rows=[row], srcs=[f"{wv}/{src}.swift", f"{repo}/examples/persist-net/probes/Main.swift"], fw=["Foundation", *fw], link=[], macros=None, usage=[], res=res))
    # 7.INIX-290: cells no 024 to 026 probe covers. app-groups, universal-links and storekit on both platforms; healthkit and the 337 sources on visionOS.
    for pid, row, src, fw in (("xs-app-groups", "app-groups", "AppGroups", []), ("xs-universal-links", "universal-links", "UniversalLinks", []), ("xs-storekit", "storekit", "StoreKit", ["StoreKit"])):
        out.append(dict(id=pid, group="both-extra", labels=["watchOS", "visionOS"], rows=[row], srcs=[f"{wv}/{src}.swift", f"{repo}/examples/persist-net/probes/Main.swift"], fw=["Foundation", *fw], link=[], macros=None, usage=[], res=[]))
    # 10.INIX-396: HealthKit throws NSInvalidArgumentException at the first authorisation request when the purpose string is missing (found on the visionOS 26.0 simulator), so the probe bundle carries it.
    hk = {"NSHealthShareUsageDescription": "The probe reads the step count to prove the HealthKit authorisation request runs."}
    for pid, row, src, fw in (("vs-healthkit", "healthkit", "HealthKit", ["HealthKit"]), ("vs-system-stat", "system-stat", "SystemStat", []), ("vs-uikit-nstexttable", "uikit-nstexttable", "NSTextTable", ["UIKit"])):
        out.append(dict(id=pid, group="vision-extra", labels=["visionOS"], rows=[row], srcs=[f"{wv}/{src}.swift", f"{repo}/examples/persist-net/probes/Main.swift"], fw=["Foundation", *fw], link=[], macros=None,
                        usage=sorted(hk) if row == "healthkit" else [], info=hk if row == "healthkit" else {}, res=[]))
    return out
