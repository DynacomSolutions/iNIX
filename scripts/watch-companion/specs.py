"""Bundle specs for examples/watch-companion (INIX-036), shared by build.py and selftest.py. Pure data; the assembler is scripts/bundle/assemble.py."""
IOS_ID = "uk.co.dynacom.inix.companion"
WATCH_ID = IOS_ID + ".watchkitapp"
FAMILIES = {"device": ("iphoneos", "watchos"), "sim": ("iphonesimulator", "watchsimulator")}  # family -> (iOS platform, watch platform)
MODES = ("companion", "independent")  # independent adds WKRunsIndependentlyOfCompanionApp; both carry WKCompanionAppBundleIdentifier


def bundle_spec(family, mode, ios_exe, watch_exe, sdks, watch_min="10.0"):
    """The iPhone app CompanionPhone with the watch app CompanionWatch in Watch/. sdks maps a platform to the sdk dict of the assembler."""
    ip, wp = FAMILIES[family]
    watch = dict(kind="app", platform=wp, name="CompanionWatch", bundle_id=WATCH_ID, min_os=watch_min, sdk=sdks[wp], executable=watch_exe, info={}, independent=mode == "independent")
    return dict(kind="app", platform=ip, name="CompanionPhone", bundle_id=IOS_ID, min_os="17.0", sdk=sdks[ip], executable=ios_exe, watch=[watch])
