#!/usr/bin/env python3
"""5.INIX-024 offline self-test (no SDK, no Swift): requirement derivation from the probe sources, each mutation of the
committed Info.plist, entitlements and privacy manifest rejected, and the Core Data model compiled by scripts/appletools/coredata.py.

  python3 -I scripts/persist-net/selftest.py
"""
import copy, glob, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "appletools"))
import check, common  # noqa: E402
import coredata  # noqa: E402

PLATFORMS = ("ios", "iossimulator", "tvos", "macos")
fail = 0


def expect(label, ok):
    global fail
    print(("ok   " if ok else "FAIL ") + label)
    fail += 0 if ok else 1


def problems(api, plat, info=None, ents=None, priv=None):
    reqs = check.requirements(open(common.probe_source(api), encoding="utf-8").read(), plat)
    return check.check_requirements(reqs, info if info is not None else common.info_extra(), ents if ents is not None else common.entitlements(plat),
                                    priv if priv is not None else common.privacy(), plat)


for api in common.APIS:
    for plat in PLATFORMS:
        expect(f"{api} {plat}: committed Info.plist, entitlements and privacy manifest satisfy the sources", problems(api, plat) == [])


def rejects(label, api, plat, want, **kw):
    errs = problems(api, plat, **kw)
    expect(f"rejected: {label} ({want})", any(want in e for e in errs))


info = lambda drop: {k: v for k, v in common.info_extra().items() if k != drop}
rejects("no ATS dictionary", "urlsession", "ios", "NSAppTransportSecurity", info=info("NSAppTransportSecurity"))
rejects("ATS allows arbitrary loads", "urlsession", "ios", "NSAllowsArbitraryLoads is true",
        info={**common.info_extra(), "NSAppTransportSecurity": {"NSAllowsArbitraryLoads": True}})
rejects("no local network usage string", "network", "ios", "NSLocalNetworkUsageDescription", info=info("NSLocalNetworkUsageDescription"))
rejects("empty local network usage string", "network", "tvos", "NSLocalNetworkUsageDescription", info={**common.info_extra(), "NSLocalNetworkUsageDescription": "  "})
rejects("no Bonjour service list", "network", "macos", "NSBonjourServices", info=info("NSBonjourServices"))
rejects("no Face ID usage string", "keychain", "ios", "NSFaceIDUsageDescription", info=info("NSFaceIDUsageDescription"))
ents = lambda plat, drop: {k: v for k, v in common.entitlements(plat).items() if k != drop}
rejects("no keychain-access-groups", "keychain", "ios", "keychain-access-groups", ents=ents("ios", "keychain-access-groups"))
rejects("no app group entitlement", "filemanager", "tvos", "com.apple.security.application-groups", ents=ents("tvos", "com.apple.security.application-groups"))
rejects("macOS without network.client", "urlsession", "macos", "com.apple.security.network.client", ents=ents("macos", "com.apple.security.network.client"))
rejects("macOS listener without network.server", "network", "macos", "com.apple.security.network.server", ents=ents("macos", "com.apple.security.network.server"))
rejects("macOS bookmark without user-selected files", "filemanager", "macos", "user-selected", ents=ents("macos", "com.apple.security.files.user-selected.read-write"))
for cat in ("UserDefaults", "DiskSpace", "FileTimestamp"):
    p = copy.deepcopy(common.privacy())
    p["NSPrivacyAccessedAPITypes"] = [a for a in p["NSPrivacyAccessedAPITypes"] if not a["NSPrivacyAccessedAPIType"].endswith(cat)]
    rejects(f"privacy manifest without {cat}", "filemanager", "ios", cat, priv=p)
p = copy.deepcopy(common.privacy())
p["NSPrivacyAccessedAPITypes"][0]["NSPrivacyAccessedAPITypeReasons"] = []
rejects("privacy category with no reason", "filemanager", "ios", "UserDefaults", priv=p)
# Rules that must not fire where the platform has no such requirement.
expect("iOS needs no sandbox entitlement", not any("sandbox" in e or "network." in e for e in problems("network", "ios", ents=common.entitlements("ios"))))
expect("tvOS keychain probe needs no Face ID string", problems("keychain", "tvos", info=info("NSFaceIDUsageDescription")) == [])

with tempfile.TemporaryDirectory() as d:
    out = coredata.compile_xcdatamodeld(os.path.join(common.REPO, "examples/appletools-fixtures/Fixture.xcdatamodeld"), d + "/Fixture.momd")
    moms = sorted(os.path.basename(p) for p in glob.glob(d + "/Fixture.momd/*.mom"))
    expect(f"Core Data fixture compiles to two model versions {moms}", len(moms) == 2)

sys.exit(1 if fail else 0)
