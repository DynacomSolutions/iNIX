#!/usr/bin/env python3
"""Assert localisation and privacy contents of a built .app (INIX-020).

  python3 -I assert_bundle.py APP --src DIR [--src DIR] [--dev-region en] [--encoding binary] [--tables Localizable,Catalog] [--report FILE]
Prints one line per check; exit 0 only if every check holds.
"""
import argparse, glob, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import l10n

RTL = {"ar", "he", "fa", "ur"}

def check(app, srcs, dev="en", encoding="binary", tables=("Localizable", "Catalog"), report=None):
    res = {}
    def ok(name, cond): res[name] = bool(cond)
    def guard(name, fn):
        try: ok(name, fn())
        except Exception as e: res[name] = False; print(f"  {name}: {e.__class__.__name__}: {e}")
    info = l10n.load_plist(f"{app}/Info.plist")
    lprojs = sorted(os.path.basename(p)[:-6] for p in glob.glob(f"{app}/*.lproj"))
    ok("lproj dirs present", bool(lprojs))
    ok(f"CFBundleDevelopmentRegion {dev}", info.get("CFBundleDevelopmentRegion") == dev)
    ok("CFBundleLocalizations equals the lproj directories", sorted(info.get("CFBundleLocalizations", [])) == [l for l in lprojs if l != "Base"])
    ok("development region has an lproj", dev in lprojs)
    ok("no .xcstrings source copied into the bundle", not glob.glob(f"{app}/**/*.xcstrings", recursive=True))
    magic = lambda p: open(p, "rb").read(8) == b"bplist00"
    for t in tables + ("InfoPlist",):
        keysets = {}
        for l in lprojs:
            p = f"{app}/{l}.lproj/{t}.strings"
            guard(f"{l}.lproj/{t}.strings exists, parses and is {encoding}", lambda p=p, l=l, t=t: (keysets.__setitem__(l, set(l10n.load_strings(p))) or True)
                  and (magic(p) if encoding == "binary" else not magic(p)))
        ok(f"{t}.strings keys identical across locales", len({frozenset(v) for v in keysets.values()}) == 1)
    for l in lprojs:
        for p in glob.glob(f"{app}/{l}.lproj/*.stringsdict"):
            guard(f"{l}.lproj/{os.path.basename(p)} valid, no CLDR warnings", lambda p=p, l=l: l10n.validate_stringsdict(l10n.load_plist(p), l) == ([], []))
        if l in RTL:
            guard(f"{l}.lproj strings hold right-to-left script", lambda l=l: any(0x0590 <= ord(c) <= 0x08FF for v in l10n.load_strings(f"{app}/{l}.lproj/Localizable.strings").values() for c in v))
    guard("usage descriptions: every used API has its key", lambda: l10n.check_usage(info, srcs) == [])
    for l in lprojs:
        guard(f"{l}.lproj/InfoPlist.strings overrides only keys present in Info.plist", lambda l=l: set(l10n.load_strings(f"{app}/{l}.lproj/InfoPlist.strings")) <= set(info))
    ok("PrivacyInfo.xcprivacy at bundle root", os.path.isfile(f"{app}/PrivacyInfo.xcprivacy"))
    found = sorted(glob.glob(f"{app}/**/PrivacyInfo.xcprivacy", recursive=True))
    guard("every PrivacyInfo.xcprivacy in the bundle validates", lambda: bool(found) and all(l10n.load_privacy(p) for p in found))
    if report:
        guard("privacy report equals the aggregate of the bundle's manifests", lambda: l10n.load_plist(report) == l10n.aggregate_privacy([l10n.load_privacy(p)[0] for p in found]))
    return res

if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("app"); a.add_argument("--src", action="append", required=True)
    a.add_argument("--dev-region", default="en"); a.add_argument("--encoding", default="binary"); a.add_argument("--tables", default="Localizable,Catalog"); a.add_argument("--report")
    a = a.parse_args()
    r = check(a.app, a.src, a.dev_region, a.encoding, tuple(a.tables.split(",")), a.report)
    for k, v in r.items(): print(("ok   " if v else "FAIL ") + k)
    sys.exit(0 if all(r.values()) else 1)
