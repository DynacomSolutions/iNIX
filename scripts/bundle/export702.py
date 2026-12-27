#!/usr/bin/env python3 -I
"""9.INIX-702: the Linux `xcodebuild -exportArchive` (export_archive.py) against the second set of Mac refusals.

  export702.py refusals [--fixtures DIR]   offline: the Xcode 26.0 and 27.0 archives of examples/export-702 (Throwaway, Throwaway without strip, and
                                           ExtensionHost with its widget appex; team TESTTEAM01 set in each archive) through the eight ExportOptions the
                                           Mac ran (runs 42104218344 and 42104224305); stdout and rc must equal the Mac transcripts line for line

The Mac held no usable identity or profile (its throwaway ones were not trusted or not loaded, docs/research/inix-702-export-refusals.md), so the
Linux side runs with none either. The archives are rebuilt from the facts recorded on the Mac (ARCHIVES), without Xcode's binaries. Prints `ok ...` per check and ends `N checks, 0 failed`; exit 1 on any failure. Standard library only.
"""
import argparse, datetime, glob, io, os, plistlib, re, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import export_archive as E
from export681 import write_bundle

# The Mac's archives, by the facts an export reads: name, bundle ID, (extension, its bundle ID). T-nostrip differs from T-unsigned in the executable only.
ARCHIVES = {"T-unsigned": ("Throwaway", "dev.inix.throwaway", None), "T-nostrip": ("Throwaway", "dev.inix.throwaway", None), "E-unsigned": ("ExtensionHost", "com.example.exthost", ("HostWidget", "com.example.exthost.widget"))}
FIX = os.path.join(REPO, "examples", "export-702")
FAILS = []; COUNT = [0]


def ok(name, cond, detail=""):
    COUNT[0] += 1
    print(("ok   " if cond else "FAIL ") + name + (f": {detail}" if detail and not cond else ""))
    if not cond: FAILS.append(name)


def transcripts(xcode, fixtures):
    """[(label, archive name, options plist bytes, expected stdout lines, rc)]."""
    txt = open(os.path.join(fixtures, f"xcode-{xcode}-refusals.txt")).read(); out = []
    for lab, arch, blk in re.findall(r"=====BEGIN export (\S+) archive=(\S+)=====\n(.*?)=====END export \1=====", txt, re.S):
        lines = blk.rstrip("\n").split("\n"); i = lines.index("</plist>")
        plist = ("\n".join(lines[:i + 1]) + "\n").encode(); body = lines[i + 1:]
        rc = int(body[-1][3:]); body = body[:-1]
        while body and body[-1] == "": body.pop()
        out.append((lab, arch, plist, body, rc))
    return out


def rebuild(xcode, work):
    d = os.path.join(work, xcode)
    for label, (name, bid, ext) in ARCHIVES.items():
        arc = os.path.join(d, label + ".xcarchive"); app = os.path.join(arc, "Products", "Applications", name + ".app"); write_bundle(app, name, bid, xcode)
        if ext: write_bundle(os.path.join(app, "PlugIns", ext[0] + ".appex"), *ext, xcode)
        props = {"ApplicationPath": f"Applications/{name}.app", "Architectures": ["arm64"], "CFBundleIdentifier": bid, "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1", "SigningIdentity": "", "Team": "TESTTEAM01"}
        with open(os.path.join(arc, "Info.plist"), "wb") as f: plistlib.dump({"ApplicationProperties": props, "ArchiveVersion": 2, "CreationDate": datetime.datetime(2026, 11, 5, 21, 11, 15), "Name": name, "SchemeName": name}, f)
    return d


def run_export(arc, plist, work, xcode):
    op = os.path.join(work, "opts.plist"); open(op, "wb").write(plist); ep = os.path.join(work, "export"); shutil.rmtree(ep, ignore_errors=True)
    buf = io.StringIO(); old = sys.stdout; sys.stdout = buf
    try: rc = E.main(["-exportArchive", "-archivePath", arc, "-exportPath", ep, "-exportOptionsPlist", op, "--xcode", xcode])
    finally: sys.stdout = old
    lines = buf.getvalue().split("\n")
    while lines and lines[-1] == "": lines.pop()
    return rc, lines, ep


def refusals(fixtures):
    work = tempfile.mkdtemp(prefix="inix-702-r-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        for xcode in ("26.0", "27.0"):
            d = rebuild(xcode, work); t = transcripts(xcode, fixtures)
            ok(f"xcode-{xcode}: the Mac transcript holds eight export attempts", len(t) == 8, str(len(t)))
            for lab, arch, plist, want, wrc in t:
                rc, got, ep = run_export(os.path.join(d, arch + ".xcarchive"), plist, work, xcode)
                ok(f"xcode-{xcode} {lab}: rc {rc} equals the Mac's rc {wrc}", rc == wrc)
                ok(f"xcode-{xcode} {lab}: output equals the Mac's line for line ({want[0] if want else ''})", got == want, f"\n  got  {got}\n  want {want}")
                ok(f"xcode-{xcode} {lab}: no .ipa is written", not glob.glob(os.path.join(ep, "*.ipa")))
        ok("the not-installed refusal in export_archive.py is ORACLE-tagged", E.not_installed("iOS", "App Store", "T", "N").origin == "ORACLE")
        extras_arc = os.path.join(work, "extras", "Throwaway.xcarchive")
        extras_app = os.path.join(extras_arc, "Products", "Applications", "Throwaway.app")
        write_bundle(extras_app, "Throwaway", "dev.inix.throwaway", "26.0")
        fw = os.path.join(extras_app, "Frameworks")
        write_bundle(os.path.join(fw, "Inner.framework"), "Inner", "dev.inix.throwaway.inner", "26.0", filetype=6)
        for lib in ("libboth.dylib", "libswiftCoreFoundation.dylib"):
            open(os.path.join(fw, lib), "wb").close()
        props = {"ApplicationPath": "Applications/Throwaway.app", "Architectures": ["arm64"], "CFBundleIdentifier": "dev.inix.throwaway", "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1", "SigningIdentity": "", "Team": "TESTTEAM01"}
        with open(os.path.join(extras_arc, "Info.plist"), "wb") as f: plistlib.dump({"ApplicationProperties": props, "ArchiveVersion": 2, "CreationDate": datetime.datetime(2026, 12, 27, 7, 47, 39), "Name": "Throwaway", "SchemeName": "Throwaway"}, f)
        extras_opts = plistlib.dumps({"destination": "export", "manageAppVersionAndBuildNumber": False, "method": "app-store-connect", "provisioningProfiles": {"dev.inix.throwaway": "iNIX AppStore Unsigned"}, "signingStyle": "manual", "stripSwiftSymbols": False, "teamID": "TESTTEAM01", "testFlightInternalTestingOnly": True, "uploadSymbols": False})
        want_extras = [
            "error: exportArchive No \"iOS App Store\" profiles for team 'TESTTEAM01' matching 'iNIX AppStore Unsigned' are installed.",
            "",
            'error: exportArchive No signing certificate "iOS Distribution" found',
            "",
            'error: exportArchive No signing certificate "iOS Distribution" found',
            "",
            'error: exportArchive No signing certificate "iOS Distribution" found',
            "",
            "** EXPORT FAILED **",
        ]
        rc, got, ep = run_export(extras_arc, extras_opts, work, "26.0")
        ok("xcode-26.6 store-extras-nostrip: rc 70 equals the Mac's rc 70", rc == 70)
        ok("xcode-26.6 store-extras-nostrip: output reports missing profile plus one missing certificate per embedded framework/dylib", got == want_extras, f"\n  got  {got}\n  want {want_extras}")
        ok("xcode-26.6 store-extras-nostrip: no .ipa is written", not glob.glob(os.path.join(ep, "*.ipa")))
    finally: shutil.rmtree(work, ignore_errors=True)


def main():
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0]); s = a.add_subparsers(dest="cmd", required=True)
    r = s.add_parser("refusals"); r.add_argument("--fixtures", default=FIX)
    a = a.parse_args()
    refusals(a.fixtures)
    print(f"{a.cmd}: {COUNT[0]} checks, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
