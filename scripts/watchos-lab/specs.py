"""Bundle specs for examples/watchos-lab (INIX-035), shared by build.py and selftest.py. Pure data; the assembler is scripts/bundle/assemble.py."""
IOS_ID = "uk.co.dynacom.inix.watchlab"
FAMILIES = {  # family -> (iOS platform, watch platform)
    "device": ("iphoneos", "watchos"), "sim": ("iphonesimulator", "watchsimulator"),
}
HEALTH = {"NSHealthShareUsageDescription": "Reads workout data for the lab.", "NSHealthUpdateUsageDescription": "Saves the lab workout.", "WKBackgroundModes": ["workout-processing"]}
WIDGET = {"NSExtension": {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}}


def appex_spec(watch_platform, watch_id, exe, sdk, min_os="10.0"):
    return dict(kind="appex", platform=watch_platform, name="Complication", bundle_id=watch_id + ".complication", min_os=min_os, sdk=sdk, executable=exe, info=WIDGET)


def watch_spec(watch_platform, bundle_id, exe, appex_exe, sdk, standalone, independent=False, min_os="10.0", assets=None):
    """The watch app. standalone: watch-only app (WKWatchOnly), no companion. Otherwise it is embedded and the assembler adds the companion identifier.
    assets: {"car": Assets.car, "plist": partial Info.plist} from the actool stand-in (INIX-141); the icon and complication keys then come from the partial plist."""
    info = dict(HEALTH, **({"WKWatchOnly": True} if standalone else {}))
    extra = {"assets_car": assets["car"], "partial_plists": [assets["plist"]]} if assets else {}
    return dict(kind="app", platform=watch_platform, name="WatchLab", bundle_id=bundle_id, min_os=min_os, sdk=sdk, executable=exe, info=info, independent=independent,
                plugins=[appex_spec(watch_platform, bundle_id, appex_exe, sdk, min_os)], **extra)


def bundle_specs(family, ios_exe, watch_exe, appex_exe, sdks, watch_min="10.0", assets=None):
    """Return {variant: spec} for one family. sdks maps platform to the sdk dict of the assembler. assets: see watch_spec."""
    ip, wp = FAMILIES[family]
    sw = lambda **kw: watch_spec(wp, kw.pop("bid"), watch_exe, appex_exe, sdks[wp], min_os=watch_min, assets=assets, **kw)
    comp = lambda independent: dict(kind="app", platform=ip, name="WatchLabCompanion", bundle_id=IOS_ID, min_os="17.0", sdk=sdks[ip], executable=ios_exe,
                                    watch=[sw(bid=IOS_ID + ".watchkitapp", standalone=False, independent=independent)])
    return {"standalone": sw(bid=IOS_ID + ".standalone", standalone=True), "companion": comp(False), "companion-independent": comp(True)}
