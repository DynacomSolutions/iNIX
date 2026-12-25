#!/usr/bin/env python3 -I
"""9.INIX-681: the Linux `xcodebuild -exportArchive` (export_archive.py) against the Mac oracle, and its signed export.

  export681.py refusals [--fixtures DIR]        offline: the Xcode 26.0 and 27.0 archives of dev.inix.throwaway (examples/export-681) through the three
                                                export options the Mac ran; stdout and rc must equal the Mac transcripts, line for line
  export681.py selftest [signed|nested|foreign] [--rcodesign BIN]   all parts or one; offline, a throwaway CA (fake_apple.py): signed exports, manual and automatic, nested code, the byte layout of the
                                                signatures and the .ipa, the refusals, and files of somebody else (hostile names and links); with rcodesign, its verifier
                                                reads each signature too
  export681.py replay FILE.ipa...               take .ipa files that Xcode exported apart, export them again with this code and compare every byte (replay() below)
  export681.py real --out DIR [--rcodesign BIN] local only, never in CI: the Dynacom distribution identity and the iOS App Store profile of dev.inix.throwaway
                                                (~/.secrets, minted by INIX-220) on the Xcode 27.0 archive; the result chains to Apple's real root

The archives are rebuilt from the facts recorded on the Mac (Info.plist, bundle layout). The executable is a small image made here: an export reads it only to
sign it, and Xcode's own binaries are not kept in the repository.
Each mode prints `ok ...` per check and ends `N checks, 0 failed`; exit 1 on any failure. Standard library plus openssl.
"""
import argparse, base64, datetime, glob, io, os, plistlib, re, shutil, stat, subprocess, sys, tempfile, types, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "..", "signing")); sys.path.insert(0, HERE); sys.path.append(os.path.join(HERE, "..", "lib"))
import apple_codesign as C, check as K, ditto_zip as Z, export_archive as E, safe_extract, xcode_plist as X  # check: this folder's, scripts/signing has one too

FIX = os.path.join(REPO, "examples", "export-681")
TEAM = "EXAMPLE001"  # the Dynacom team ID the Mac run set (public)
FAILS = []
# Lines of Packaging.log. The archived app of the Mac has a key that goes on from the end of the table of the keys to its start.
GAPS = ("gap: no public App Store export has an extension or a watch app: their Info.plist stays as archived",
        "gap: Xcode writes Info.plist again. Its content is right, the order of some keys is not compared with a Mac")


def ok(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f": {detail}" if detail and not cond else ""))
    if not cond: FAILS.append(name)


def plutil_p(v, ind=0):
    """plistlib value -> `plutil -p` text, for the subset an archive Info.plist uses."""
    sp = "  " * ind
    if isinstance(v, dict): return "{\n" + "".join(f'{sp}  "{k}" => {plutil_p(v[k], ind + 1)}\n' for k in sorted(v)) + sp + "}"
    if isinstance(v, list): return "[\n" + "".join(f"{sp}  {i} => {plutil_p(x, ind + 1)}\n" for i, x in enumerate(v)) + sp + "]"
    if isinstance(v, bool): return "true" if v else "false"
    if isinstance(v, int): return str(v)
    if isinstance(v, datetime.datetime): return v.strftime("%Y-%m-%d %H:%M:%S +0000")
    return f'"{v}"'


def write_bundle(d, name, bid, xcode="27.0", filetype=2, seed=None, **info):
    """A flat bundle with the Info.plist facts of the Mac's archives, PkgInfo and a small linked image."""
    os.makedirs(d); kind = {".app": "APPL", ".appex": "XPC!", ".framework": "FMWK"}[os.path.splitext(d)[1]]
    pl = {"CFBundleIdentifier": bid, "CFBundleName": name, "CFBundleExecutable": name, "CFBundlePackageType": kind, "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1",
          "CFBundleInfoDictionaryVersion": "6.0", "CFBundleSupportedPlatforms": ["iPhoneOS"], "MinimumOSVersion": "17.0", "UIDeviceFamily": [1, 2], "DTPlatformName": "iphoneos",
          "DTPlatformVersion": xcode, "DTSDKName": "iphoneos" + xcode, "DTXcode": xcode.replace(".", "") + "0", **({"NSExtension": {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}} if kind == "XPC!" else {}), **info}
    with open(os.path.join(d, "Info.plist"), "wb") as f: plistlib.dump(pl, f, fmt=plistlib.FMT_BINARY)
    with open(os.path.join(d, name), "wb") as f: f.write(C.linked_image(filetype=filetype, seed=(seed or bid).encode(), install_name=f"@rpath/{name}.framework/{name}" if kind == "FMWK" else None))
    os.chmod(os.path.join(d, name), 0o755)
    if kind == "APPL":
        with open(os.path.join(d, "PkgInfo"), "wb") as f: f.write(b"APPL????")
    return d


def archive_from_fixture(xcode, out, fixtures=FIX):
    """Rebuild the Mac's .xcarchive: Products/Applications/Throwaway.app from its recorded Info.plist facts and Info.plist from the committed `plutil -p` text.
    The rebuilt Info.plist must print back to that text exactly, so nothing is lost on the way."""
    txt = open(os.path.join(fixtures, f"xcode-{xcode}-archive-Info.txt")).read().rstrip("\n")
    created = datetime.datetime.strptime(re.search(r'"CreationDate" => (\S+ \S+) \+0000', txt).group(1), "%Y-%m-%d %H:%M:%S")
    props = {k: v for k, v in re.findall(r'^    "(\w+)" => "([^"]*)"$', txt, re.M)}
    props["Architectures"] = re.findall(r'^      \d+ => "(\w+)"$', txt, re.M)
    top = {"ApplicationProperties": props, "ArchiveVersion": int(re.search(r'"ArchiveVersion" => (\d+)', txt).group(1)), "CreationDate": created,
           "Name": re.search(r'^  "Name" => "([^"]*)"', txt, re.M).group(1), "SchemeName": re.search(r'^  "SchemeName" => "([^"]*)"', txt, re.M).group(1)}
    ok(f"xcode-{xcode}: rebuilt archive Info.plist prints back to the Mac's plutil -p text", plutil_p(top) == txt)
    arc = os.path.join(out, f"xcode-{xcode}", top["Name"] + ".xcarchive"); shutil.rmtree(arc, ignore_errors=True)
    write_bundle(os.path.join(arc, "Products", props["ApplicationPath"]), "Throwaway", props["CFBundleIdentifier"], xcode)
    with open(os.path.join(arc, "Info.plist"), "wb") as f: plistlib.dump(top, f, fmt=plistlib.FMT_XML)
    return arc


def transcripts(xcode, fixtures=FIX):
    """[(options plist bytes, expected stdout lines, rc)] from the Mac transcript; the IDEDistribution log line (a timestamped NSLog with a temp path) is dropped."""
    out = []
    for blk in re.findall(r"=====BEGIN export-\d+=====\n(.*?)=====END export-\d+=====", open(os.path.join(fixtures, f"xcode-{xcode}-refusals.txt")).read(), re.S):
        lines = blk.split("\n"); plist = "\n".join(lines[:2]).encode()
        rest = [l for l in lines[2:] if not re.match(r"^\d{4}-\d\d-\d\d [\d:.]+ xcodebuild\[\d+:\d+\] ", l)]
        rc = int(next(l for l in rest if l.startswith("rc="))[3:]); body = [l for l in rest if not l.startswith("rc=")]
        while body and body[-1] == "": body.pop()
        out.append((plist, body, rc))
    return out


def run_export(arc, opts_bytes, work, extra=(), xcode="27.0"):
    op = os.path.join(work, "opts.plist"); open(op, "wb").write(opts_bytes); ep = os.path.join(work, "export"); shutil.rmtree(ep, ignore_errors=True)
    buf = io.StringIO(); old = sys.stdout; sys.stdout = buf
    try: rc = E.main(["-exportArchive", "-archivePath", arc, "-exportPath", ep, "-exportOptionsPlist", op, "--xcode", xcode, *extra])
    finally: sys.stdout = old
    lines = buf.getvalue().split("\n")
    while lines and lines[-1] == "": lines.pop()
    return rc, lines, ep


def refusals(fixtures):
    work = tempfile.mkdtemp(prefix="inix-681-r-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    try:
        for xcode in ("26.0", "27.0"):
            arc = archive_from_fixture(xcode, work, fixtures); t = transcripts(xcode, fixtures)
            ok(f"xcode-{xcode}: the Mac transcript holds three export attempts", len(t) == 3, str(len(t)))
            for i, (plist, want, wrc) in enumerate(t, 1):
                rc, got, ep = run_export(arc, plist, work, xcode=xcode)
                ok(f"xcode-{xcode} export-{i}: rc {rc} equals the Mac's rc {wrc}", rc == wrc)
                ok(f"xcode-{xcode} export-{i}: output equals the Mac's line for line ({want[0] if want else ''})", got == want, f"\n  got  {got}\n  want {want}")
                ok(f"xcode-{xcode} export-{i}: no .ipa is written", not glob.glob(os.path.join(ep, "*.ipa")))
        # The refusals stay ORACLE-tagged in the code: a change of wording there must break this check, not drift silently.
        ok("ORACLE refusals in export_archive.py are the three the Mac gave",
           {E.no_team().origin, E.no_cert("x", "y").origin, E.no_profiles("a", "iOS", "App Store").origin} == {"ORACLE"})
    finally: shutil.rmtree(work, ignore_errors=True)


# ---------- signed exports (throwaway CA) ----------
def unzip(ipa, d):
    with safe_extract.open_zip(ipa) as z: safe_extract.extract_zip(z, d)
    return d


def signature_of(exe):
    import sig_dump
    s = sig_dump.dump(exe)[0]; blobs = (s.get("superblob") or {}).get("blobs", [])
    cd = next((b for b in blobs if b["slot"] == "CodeDirectory"), {}); ent = next((b.get("xml") for b in blobs if b["slot"] == "Entitlements"), None)
    return cd, ent, any(b["slot"] == "CMS" and b.get("cms_len", 0) > 8 for b in blobs)


def check_signed(tag, ipa, ep, want_bundles, team, root, rcodesign, now, method="app-store-connect", want_gaps=GAPS[1:]):
    import signlib as S
    res = K.check_ipa(ipa); bad = [k for k, v in res.items() if not v]
    ok(f"{tag}: check.py check_ipa holds ({len(res)} checks)", not bad, str(bad))
    names = zipfile.ZipFile(ipa).namelist()
    ok(f"{tag}: IPA top level is Payload/ only", {n.split("/")[0] for n in names} == {"Payload"}, str(sorted({n.split('/')[0] for n in names})))
    same, note = Z.verify(ipa); ok(f"{tag}: the .ipa has the byte layout of Apple's ditto", same, note)
    seen = C.verify(ipa); ok(f"{tag}: every signature and resource seal has the byte layout of Apple's codesign, and its RSA signature verifies ({len(seen)})", len(seen) >= 2 * len(want_bundles) and all(x[1] for x in seen), str(seen))
    with open(os.path.join(ep, "Packaging.log")) as f: gaps = [l for l in f.read().split("\n") if l.startswith("gap")]
    ok(f"{tag}: Packaging.log names the gap of the Info.plist and no other", gaps == list(want_gaps), str(gaps))
    for f in ("ExportOptions.plist", "DistributionSummary.plist", "Packaging.log"): ok(f"{tag}: {f} written", os.path.isfile(os.path.join(ep, f)))
    eo = plistlib.load(open(os.path.join(ep, "ExportOptions.plist"), "rb"))
    ok(f"{tag}: ExportOptions.plist records method {method} and team {team}", eo.get("method") == method and eo.get("teamID") == team, str(eo))
    d = unzip(ipa, tempfile.mkdtemp(prefix="inix-681-u-", dir=os.environ.get("INIX_TEST_TMPDIR") or None))
    try:
        app = glob.glob(os.path.join(d, "Payload", "*.app"))[0]
        for rel, bid in want_bundles:
            b = os.path.join(app, rel); info = plistlib.load(open(os.path.join(b, "Info.plist"), "rb")); exe = os.path.join(b, info["CFBundleExecutable"])
            cd, ent, cms = signature_of(exe)
            ok(f"{tag} {rel}: CodeDirectory identifier {bid}, team {team}, CMS present", cd.get("identifier") == bid and cd.get("team") == team and cms, f"{cd.get('identifier')} {cd.get('team')} {cms}")
            ok(f"{tag} {rel}: entitlements carry application-identifier {team}.{bid} and get-task-allow false",
               isinstance(ent, dict) and ent.get("application-identifier") == f"{team}.{bid}" and ent.get("com.apple.developer.team-identifier") == team and ent.get("get-task-allow") is False, str(ent))
            ok(f"{tag} {rel}: _CodeSignature/CodeResources and embedded.mobileprovision present",
               os.path.isfile(os.path.join(b, "_CodeSignature", "CodeResources")) and os.path.isfile(os.path.join(b, "embedded.mobileprovision")))
            prof = S.decode_profile(os.path.join(b, "embedded.mobileprovision"), root)
            ok(f"{tag} {rel}: embedded profile verifies against the root and covers {bid}",
               S.match_app_id(prof["Entitlements"]["application-identifier"], f"{team}.{bid}") is None and team in prof["TeamIdentifier"])
        for rel, _ in want_bundles if rcodesign else ():
            b = os.path.join(app, rel); exe = os.path.join(b, plistlib.load(open(os.path.join(b, "Info.plist"), "rb"))["CFBundleExecutable"])
            r = subprocess.run([rcodesign, "verify", exe], capture_output=True, text=True)
            ok(f"{tag} {rel}: rcodesign verify of the executable passes", r.returncode == 0, (r.stdout + r.stderr).strip()[-300:])
    finally: shutil.rmtree(d, ignore_errors=True)


def selftest(rcodesign, part=None):
    import fake_apple, assemble as A
    work = tempfile.mkdtemp(prefix="inix-681-s-", dir=os.environ.get("INIX_TEST_TMPDIR") or None); now = datetime.datetime.now(datetime.timezone.utc)
    try:
        F = fake_apple.FakeAppleService(os.path.join(work, "ca")); team = F.TEAM
        dist, dist_pem = F.new_identity("distribution", "iNIX Export"); dev, dev_pem = F.new_identity("development", "iNIX Export")
        os.environ["INIX_681_PW"] = "inix-681-test"; pw = os.path.join(work, "pw"); open(pw, "w").write("inix-681-test")
        p12d, p12v = os.path.join(work, "dist.p12"), os.path.join(work, "dev.p12")
        F.export_p12(dist, p12d, "INIX_681_PW", legacy=True); F.export_p12(dev, p12v, "INIX_681_PW", legacy=True)  # the chain inside, as a Keychain export has it
        wwdr = os.path.join(work, "wwdr"); os.makedirs(wwdr)
        subprocess.run(["openssl", "x509", "-in", F.p("wwdr.pem"), "-outform", "DER", "-out", os.path.join(wwdr, "AppleWWDRCA-throwaway.cer")], check=True)
        profs = os.path.join(work, "profiles"); os.makedirs(profs)
        def prof(bid, kind, cert, name, **kw):
            p = F.download_profile(bid, kind, cert, name=name, **kw); shutil.copy(p, os.path.join(profs, name.replace(" ", "_") + ".mobileprovision")); return name
        prof("dev.inix.throwaway", "distribution", dist_pem, "iNIX Throwaway Store")
        prof("dev.inix.throwaway.widget", "distribution", dist_pem, "iNIX Widget Store")
        root = F.root; ids = ["--identity", f"{p12d}={pw}", "--identity", f"{p12v}={pw}"]; base = ids + ["--profiles", profs, "--apple-root", root, "--wwdr", wwdr]
        opts = lambda **kw: plistlib.dumps({"method": "app-store-connect", "teamID": team, "uploadSymbols": False, "manageAppVersionAndBuildNumber": False, **kw})

        more = {"nested": lambda: nested(work, base, opts, team, root, F, prof, dev_pem), "foreign": lambda: (foreign_ipa(work), foreign_archive(work, base, opts, team, F, prof, pw))}
        if part in more: more[part](); return

        # 1. The Xcode 27.0 archive itself (unsigned, Team ""), team from the options, both signing styles.
        arc = archive_from_fixture("27.0", work)
        for style, extra in (("manual", {"signingCertificate": "", "provisioningProfiles": {"dev.inix.throwaway": "iNIX Throwaway Store"}}), ("automatic", {})):
            rc, out, ep = run_export(arc, opts(signingStyle=style, **extra), work, base)
            ok(f"xcode-27.0 archive, {style}: EXPORT SUCCEEDED", rc == 0 and out[-1] == "** EXPORT SUCCEEDED **", "\n".join(out))
            if rc == 0: check_signed(f"xcode-27.0 {style}", os.path.join(ep, "Throwaway.ipa"), ep, [(".", "dev.inix.throwaway")], team, root, rcodesign, now)

        # 2. A Linux-assembled archive with a widget extension: both bundles signed, each with its own profile, deepest first.
        def exe(n):
            with open(os.path.join(work, n), "wb") as f: f.write(C.linked_image(seed=n.encode()))
            return os.path.join(work, n)
        sdk = {"canonical": "iphoneos27.0", "version": "27.0"}
        spec = {"kind": "app", "platform": "iphoneos", "name": "Throwaway", "bundle_id": "dev.inix.throwaway", "min_os": "17.0", "sdk": sdk, "executable": exe("app-exe"),
                "plugins": [{"kind": "appex", "platform": "iphoneos", "name": "Widget", "bundle_id": "dev.inix.throwaway.widget", "min_os": "17.0", "sdk": sdk, "executable": exe("appex-exe"),
                             "info": {"NSExtension": {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}}}]}
        try: arc2 = A.make_xcarchive(spec, os.path.join(work, "linux"), team=team)
        except Exception as e: arc2 = None; ok("Linux-assembled archive with an appex builds", False, repr(e))
        if arc2:
            rc, out, ep = run_export(arc2, opts(signingStyle="automatic"), work, base)
            ok("linux archive + appex, automatic: EXPORT SUCCEEDED", rc == 0, "\n".join(out))
            if rc == 0:
                check_signed("linux+appex", os.path.join(ep, "Throwaway.ipa"), ep, [(".", "dev.inix.throwaway"), ("PlugIns/Widget.appex", "dev.inix.throwaway.widget")], team, root, rcodesign, now, want_gaps=GAPS)
                ds = plistlib.load(open(os.path.join(ep, "DistributionSummary.plist"), "rb"))["Throwaway.ipa"]
                ok("linux+appex: DistributionSummary has the app, and the appex in its embeddedBinaries, with the distribution certificate", [x["name"] for x in ds] == ["Throwaway.app"] and
                   [x["name"] for x in ds[0]["embeddedBinaries"]] == ["Widget.appex"] and all(x["certificate"]["type"] == "Apple Distribution" and x["architectures"] == ["arm64"] and x["profile"]["UUID"] for x in (ds[0], ds[0]["embeddedBinaries"][0])), str(ds))
            rc, out, _ = run_export(arc2, opts(signingStyle="manual", provisioningProfiles={"dev.inix.throwaway": "iNIX Throwaway Store"}), work, base)
            ok("linux archive + appex, manual without the appex profile: refused naming Widget.appex", rc == 70 and out[0] == 'error: exportArchive "Widget.appex" requires a provisioning profile.', "\n".join(out))

        # 3. The three Mac refusals again, now with identities and profiles present but not matching.
        neg = [("no team (archive Team empty, no teamID)", plistlib.dumps({"method": "app-store-connect", "signingStyle": "manual", "signingCertificate": "", "uploadSymbols": False}), base,
                "error: exportArchive No Team Found in Archive"),
               ("only a development identity for app-store-connect", opts(signingStyle="manual", signingCertificate=""), ["--identity", f"{p12v}={pw}", "--profiles", profs, "--apple-root", root],
                'error: exportArchive No signing certificate "iOS Distribution" found'),
               ("identity of another team", opts(signingStyle="manual", teamID="OTHERTEAM1"), base, 'error: exportArchive No signing certificate "iOS Distribution" found'),
               ("release-testing with only App Store profiles", opts(method="release-testing", signingStyle="automatic"), base, "error: exportArchive No profiles for 'dev.inix.throwaway' were found"),
               ("no profiles directory", opts(signingStyle="automatic"), ids, "error: exportArchive No profiles for 'dev.inix.throwaway' were found"),
               ("manual profile name unknown", opts(signingStyle="manual", provisioningProfiles={"dev.inix.throwaway": "Nope"}), base, f"error: exportArchive No \"iOS App Store\" profiles for team '{team}' matching 'Nope' are installed."),
               ("-allowProvisioningUpdates", opts(signingStyle="automatic"), base + ["-allowProvisioningUpdates"], "error: exportArchive -allowProvisioningUpdates needs Apple's servers; install the profiles and run without it")]
        for name, o, extra, want in neg:
            rc, out, ep = run_export(arc, o, work, extra)
            ok(f"refused: {name}", rc == 70 and out[:1] == [want] and out[-1] == "** EXPORT FAILED **" and not glob.glob(os.path.join(ep, "*.ipa")), "\n".join(out))
        ok("release-testing refusal names the iOS Ad Hoc kind",
           run_export(arc, opts(method="release-testing", signingStyle="automatic"), work, base)[1][1].startswith("  Xcode couldn't find any iOS Ad Hoc provisioning profiles"))

        for run in more.values() if part is None else (): run()

        # 4. A profile that does not list the chosen certificate; an expired profile.
        other, other_pem = F.new_identity("distribution", "Someone Else")
        for d in glob.glob(os.path.join(profs, "*")): os.remove(d)
        prof("dev.inix.throwaway", "distribution", other_pem, "Wrong Cert Store")
        rc, out, _ = run_export(arc, opts(signingStyle="manual", provisioningProfiles={"dev.inix.throwaway": "Wrong Cert Store"}), work, base)
        ok("refused: manual profile without the signing certificate", rc == 70 and out[0].startswith('error: exportArchive Provisioning profile "Wrong Cert Store" doesn\'t include signing certificate'), "\n".join(out))
        rc, out, _ = run_export(arc, opts(signingStyle="automatic"), work, base)
        ok("refused: automatic, profile lists no identity we hold", rc == 70 and out[0] == 'error: exportArchive No signing certificate "iOS Distribution" found', "\n".join(out))
        for d in glob.glob(os.path.join(profs, "*")): os.remove(d)
        prof("dev.inix.throwaway", "distribution", dist_pem, "Expired Store", days=-1)
        rc, out, _ = run_export(arc, opts(signingStyle="automatic"), work, base)
        ok("refused: automatic, the only profile has expired", rc == 70 and out[0] == "error: exportArchive No profiles for 'dev.inix.throwaway' were found", "\n".join(out))
    finally:
        os.environ.pop("INIX_681_PW", None); shutil.rmtree(work, ignore_errors=True)


def nested(work, base, opts, team, root, F, prof, dev_pem):
    """An app with a framework, a Swift library and an extension, named as a Flutter app is: Runner.app with the bundle name demo_reader."""
    arc = os.path.join(work, "nested", "Runner.xcarchive"); app = os.path.join(arc, "Products/Applications/Runner.app"); bid = "dev.inix.throwaway"
    write_bundle(app, "Runner", bid, CFBundleName="demo_reader"); write_bundle(app + "/Frameworks/App.framework", "App", "dev.inix.app", filetype=6); write_bundle(app + "/PlugIns/Widget.appex", "Widget", bid + ".widget")
    lib = C.linked_image((10, 0), filetype=6, seed=b"swift")
    for d in (app + "/Frameworks", arc + "/SwiftSupport/iphoneos"):
        os.makedirs(d, exist_ok=True); open(d + "/libswiftCore.dylib", "wb").write(lib); os.chmod(d + "/libswiftCore.dylib", 0o755)
    os.makedirs(arc + "/dSYMs/Runner.app.dSYM"); T = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
    with open(os.path.join(arc, "Info.plist"), "wb") as f: plistlib.dump({"ApplicationProperties": {"ApplicationPath": "Applications/Runner.app", "CFBundleIdentifier": bid, "Team": team}, "ArchiveVersion": 2, "Name": "Runner", "SchemeName": "Runner"}, f)
    ex = lambda o, *a: run_export(arc, o, work, base + ["--signing-time", T, *a]); read = lambda ep, n: open(os.path.join(ep, n), "rb").read()
    rc, out, ep = ex(opts(signingStyle="automatic", uploadSymbols=True, manageAppVersionAndBuildNumber=True)); ok("nested app, App Store Connect: exported, named after CFBundleName, with the archive's name in the last lines", rc == 0 and os.path.isfile(ep + "/demo_reader.ipa") and out[0].startswith("Exported Runner to: "), "\n".join(out))
    if rc: return
    one = read(ep, "demo_reader.ipa"); names = zipfile.ZipFile(io.BytesIO(one)).namelist(); lines = read(ep, "Packaging.log").decode().split("\n"); seen = {n: s for n, s, _ in C.verify(ep + "/demo_reader.ipa")}; pre = "Payload/Runner.app/"
    ok("nested app: check.py check_ipa holds", all(K.check_ipa(ep + "/demo_reader.ipa").values()), str([k for k, v in K.check_ipa(ep + "/demo_reader.ipa").items() if not v]))
    ok("nested app: framework, Swift library, extension and app are signed, in Apple's byte layout", all(seen.get(pre + n) for n in ("Runner", "Frameworks/App.framework/App", "Frameworks/libswiftCore.dylib", "PlugIns/Widget.appex/Widget", "_CodeSignature/CodeResources")), str(seen))
    ok("nested app: App Store Connect gets SwiftSupport/, the toolchain's own copy", "SwiftSupport/iphoneos/libswiftCore.dylib" in names and zipfile.ZipFile(io.BytesIO(one)).read("SwiftSupport/iphoneos/libswiftCore.dylib") == lib, str(names))
    ok("nested app: the gaps named are the build number, the Info.plist of the extension and Symbols/", [l for l in lines if l.startswith("gap")] == [
        f"gap: manageAppVersionAndBuildNumber is on: Xcode can get a new build number from App Store Connect, this .ipa keeps {E.info_of(app)['CFBundleVersion']}", GAPS[0], GAPS[1],
        "gap: uploadSymbols is on and the archive has dSYMs, but Symbols/ is not produced (Apple's symbols tool has no Linux build)"], str(lines))
    beside = {n: read(ep, n) for n in ("ExportOptions.plist", "DistributionSummary.plist")}
    ok("nested app: the same archive, identity and --signing-time give the same .ipa, byte for byte", read(ex(opts(signingStyle="automatic", uploadSymbols=True, manageAppVersionAndBuildNumber=True))[2], "demo_reader.ipa") == one)
    of = lambda ipa, n: zipfile.ZipFile(io.BytesIO(ipa)).read(pre + n); old = read(app, "Info.plist")
    ok("nested app: the Info.plist of the app is written again as Xcode does, the ones inside stay", of(one, "Info.plist") == X.store(old)[0] != old and all(of(one, n) == read(app, n) for n in ("Frameworks/App.framework/Info.plist", "PlugIns/Widget.appex/Info.plist")))
    rc, out, ep = ex(opts(testFlightInternalTestingOnly=True, signingStyle="automatic")); ok("internal testing only: the key is in the Info.plist, and the option in ExportOptions.plist", rc == 0 and of(read(ep, "demo_reader.ipa"), "Info.plist") == X.store(old, True)[0] and
        plistlib.loads(X.store(old, True)[0]) == {**plistlib.loads(old), X.INTERNAL: True} and plistlib.loads(read(ep, "ExportOptions.plist"))["testFlightInternalTestingOnly"] is True and "manageApp" not in read(ep, "Packaging.log").decode(), "\n".join(out))
    seal = app + "/_CodeSignature"; os.makedirs(seal); open(seal + "/Old", "w").close(); [os.utime(p, (1600000000, 1600000000)) for p in (seal, app + "/PkgInfo")]; rc, out, ep = ex(opts(signingStyle="automatic")); shutil.rmtree(seal)
    got = {m.path: m for m in Z.read(read(ep, "demo_reader.ipa"))[0]} if rc == 0 else {}; when = int(datetime.datetime.fromisoformat(T).timestamp())
    ok("a signed archive: the folder _CodeSignature keeps its time and nothing else, a new one has the time of the export", rc == 0 and got["Payload/Runner.app/_CodeSignature"].mtime == 1600000000 and pre + "_CodeSignature/Old" not in got and
        {got[pre + n].mtime for n in ("Runner", "Info.plist", "embedded.mobileprovision", "_CodeSignature/CodeResources", "PlugIns/Widget.appex/_CodeSignature")} == {when}, str({k: v.mtime for k, v in got.items()}))
    text = plistlib.dumps(plistlib.loads(old)); open(app + "/Info.plist", "wb").write(text); rc, out, ep = ex(opts(signingStyle="automatic")); open(app + "/Info.plist", "wb").write(old)
    ok("an XML Info.plist: it stays XML, and the log says that no Mac has shown the result", rc == 0 and of(read(ep, "demo_reader.ipa"), "Info.plist") == text and GAPS[1] in read(ep, "Packaging.log").decode().split("\n"), "\n".join(out))
    x = C.parse(zipfile.ZipFile(io.BytesIO(one)).read(pre + "Frameworks/App.framework/App"))[1]; ok("nested app: a framework has no entitlements and keeps its own identifier", x["entitlements"] is None and x["identifier"] == "dev.inix.app" and x["team"] == team, str(x))
    eo = plistlib.loads(beside["ExportOptions.plist"]); ok("nested app: ExportOptions.plist has the keys Xcode writes for App Store Connect with automatic signing", sorted(eo) ==
        ["destination", "generateAppStoreInformation", "manageAppVersionAndBuildNumber", "method", "signingStyle", "stripSwiftSymbols", "teamID", "testFlightInternalTestingOnly", "uploadSymbols"], str(eo))
    ds = plistlib.loads(beside["DistributionSummary.plist"])["demo_reader.ipa"]; inner = ds[0]["embeddedBinaries"]
    ok("nested app: DistributionSummary nests framework then extension, no dylib; the framework has no profile", len(ds) == 1 and [i["name"] for i in inner] == ["App.framework", "Widget.appex"] and "profile" not in inner[0] and "entitlements" not in inner[0] and "profile" in inner[1], str(ds))
    F.register_device("00008110-000000000000001E", "test")
    for b, n in ((bid, "Dev"), (bid + ".widget", "Dev Widget")): prof(b, "development", dev_pem, n, udids=["00008110-000000000000001E"])
    rc, out, ep = ex(opts(method="debugging", signingStyle="automatic")); ok("nested app, development: exported", rc == 0, "\n".join(out))
    if rc: return
    with zipfile.ZipFile(ep + "/demo_reader.ipa") as z: names = z.namelist(); app_sig = C.parse(z.read(pre + "Runner"))[1]
    eo = plistlib.loads(read(ep, "ExportOptions.plist")); ok("nested app, development: no SwiftSupport/, get-task-allow true, thinning in ExportOptions.plist", not any(n.startswith("SwiftSupport") for n in names) and plistlib.loads(app_sig["entitlements"])["get-task-allow"] is True
        and sorted(eo) == ["destination", "method", "signingStyle", "stripSwiftSymbols", "teamID", "thinning"], f"{names} {eo}")
    urls = {k: f"https://example.com/{k}?a=1&b=<2>" for _, k in E.MANIFEST}; dev = {"method": "debugging", "signingStyle": "automatic"}
    for name, more, want in (("app thinning", {"thinning": "<thin-for-all-variants>"}, "App thinning '<thin-for-all-variants>' is not available on Linux"), ("the destination upload", {"destination": "upload"}, "The destination 'upload' needs App Store Connect"),
                             ("the App Clip alone", {"distributionBundleIdentifier": bid}, "The option 'distributionBundleIdentifier' is not available on Linux"), ("internal testing only", {"testFlightInternalTestingOnly": True}, "The option 'testFlightInternalTestingOnly' is not available on Linux"),
                             ("a manifest without its images", {"manifest": {"appURL": "https://example.com/a.ipa"}}, "The manifest has no displayImageURL, fullSizeImageURL")):
        rc, out, no = ex(opts(**dev, **more)); ok(f"refused: {name}, once profiles and certificate are found", rc == 70 and out[0] == "error: exportArchive " + want and not glob.glob(no + "/*.ipa"), "\n".join(out))
    rc, out, ep = ex(opts(**dev, manifest=urls)); info = E.info_of(app)
    ok("manifest: manifest.plist beside the .ipa in the form of Xcode's, and the option in ExportOptions.plist", rc == 0 and plistlib.loads(read(ep, "ExportOptions.plist"))["manifest"] == urls and read(ep, "manifest.plist") == plistlib.dumps({"items": [
        {"assets": [{"kind": "software-package", "url": urls["appURL"]}, {"kind": "display-image", "url": urls["displayImageURL"]}, {"kind": "full-size-image", "url": urls["fullSizeImageURL"]}],
         "metadata": {"bundle-identifier": bid, "bundle-version": info["CFBundleShortVersionString"], "kind": "software", "platform-identifier": "com.apple.platform.iphoneos", "title": "demo_reader"}}]}), "\n".join(out))
    ok("manifest: the title is the display name when the app has one", E.web_manifest(urls, dict(info, CFBundleDisplayName="Reader"))["items"][0]["metadata"]["title"] == "Reader")
    push = types.SimpleNamespace(pl={}, teams=[team], name="P", ent={"aps-environment": "production", "com.apple.developer.team-identifier": team, "application-identifier": f"{team}.{bid}"})
    ok("push notifications: the export has the environment of the profile, an app without them gets none", [E.signed_entitlements(b, push, bid, team, "app-store-connect").get("aps-environment") for b in ({"aps-environment": "development"}, {})] == ["production", None])
    cloud = {"com.apple.developer.icloud-services": ["CloudKit"]}; grant = types.SimpleNamespace(pl={}, teams=[team], name="P", ent={**cloud, E.ICLOUD: ["Production", "Development"], "com.apple.developer.team-identifier": team, "application-identifier": f"{team}.{bid}"})
    got = [E.signed_entitlements(b, grant, bid, team, m, o).get(E.ICLOUD) for b, m, o in ((cloud, "release-testing", None), (cloud, "release-testing", "Development"), (cloud, "app-store-connect", None), (cloud, "debugging", None), ({}, "release-testing", None))]
    try: E.signed_entitlements(cloud, grant, bid, team, "release-testing", "Staging"); got.append("accepted")
    except E.Refusal: pass
    ok("iCloud: a distribution names the container environment, a development export and an app without iCloud do not; one that the profile lacks is refused", got == ["Production", "Development", "Production", None, None], str(got))


def odd_ipa(more):
    """The bytes of an .ipa with a small app and the members MORE, [(name, mode, data)], which may have names that ditto never writes: each is packed under a plain name of
    the same length, and the name is changed in the bytes."""
    T = 1700000000; info = plistlib.dumps({"CFBundleExecutable": "A", "CFBundleIdentifier": "dev.inix.a"}, fmt=plistlib.FMT_BINARY); names = []
    plain = [Z.Member("Payload", 0o40755, T, T), Z.Member("Payload/A.app", 0o40755, T, T), Z.Member("Payload/A.app/PkgInfo", 0o100644, T, T, b"APPL????"), Z.Member("Payload/A.app/Info.plist", 0o100644, T, T, info)]
    for i, (name, mode, data) in enumerate(more): names.append((name.encode(), b"%02d" % i + b"_" * (len(name.encode()) - 2))); plain.append(Z.Member(names[-1][1].decode(), mode, T, T, data))
    raw = Z.pack(plain)
    for name, stand_in in names: assert raw.count(stand_in) == 2; raw = raw.replace(stand_in, name)
    return raw


def foreign_ipa(work):
    """An .ipa of somebody else: no name and no link in it may lead replay() to a file outside its own folder. That folder is in `jail` here, five levels above the app."""
    jail = os.path.join(work, "jail"); out = os.path.join(jail, "outside"); keep = os.environ.get("INIX_TEST_TMPDIR"); app = "Payload/A.app"; F_, L, D = 0o100644, 0o120755, 0o40755; path = os.path.join(work, "foreign.ipa")
    os.environ["INIX_TEST_TMPDIR"] = jail
    try:
        for what, more, why in (("a name with ..", [(app + "/../../../../../outside/pwned", F_, b"x")], "unsafe path"), ("a name with .. in SwiftSupport", [("SwiftSupport", D, None), ("SwiftSupport/../../../outside/pwned", F_, b"x")], "unsafe path"),
                                ("an absolute name", [(out + "/pwned", F_, b"x")], "unsafe path"), ("a name with an empty part", [(app + "//pwned", F_, b"x")], "unsafe path"), ("a name with a . part", [(app + "/./pwned", F_, b"x")], "unsafe path"),
                                ("a file below a link", [(app + "/in", L, os.fsencode(out)), (app + "/in/pwned", F_, b"x")], "both a symlink and another entry"), ("a folder below a link", [(app + "/in", L, os.fsencode(out)), (app + "/in/pwned", D, None)], "both a symlink and another entry"),
                                ("a link below a link", [(app + "/in", L, os.fsencode(out)), (app + "/in/pwned", L, b"A")], "lies below a symlink"), ("a link that leaves the .ipa", [(app + "/in", L, os.fsencode(out))], "leaves the archive"),
                                ("a link that leaves it by ..", [(app + "/in", L, b"../../../outside")], "leaves the archive"), ("a link for the profile", [(app + "/embedded.mobileprovision", L, os.fsencode(out) + b"/pwned")], "leaves the archive"),
                                ("a second member with one name", [(app + "/x", F_, b"1"), (app + "/x", F_, b"2")], "occurs twice")):
            shutil.rmtree(jail, ignore_errors=True); os.makedirs(out)
            with open(path, "wb") as f: f.write(odd_ipa(more))
            try: note = replay(path)
            except Exception as e: note = f"{type(e).__name__}: {e}"
            left = os.listdir(out), os.listdir(jail); ok(f"replay refuses {what}, writes nothing outside its folder and removes that", note.startswith("Unsafe: ") and why in note and left == ([], ["outside"]), f"{note}; outside: {left}")
    finally: os.environ.pop("INIX_TEST_TMPDIR"); os.environ.update({"INIX_TEST_TMPDIR": keep} if keep else {})


def foreign_archive(work, base, opts, team, F, prof, pw):
    """An .xcarchive of somebody else: a signed export writes into its own copy of the app only. And an identity whose key is not RSA."""
    good = archive_from_fixture("27.0", os.path.join(work, "foreign")); app = "Products/Applications/Throwaway.app"; out = os.path.join(work, "victims"); called = os.path.join(work, "rcodesign-called")
    def victims():
        shutil.rmtree(out, ignore_errors=True); shutil.copytree(os.path.join(good, app), out + "/Throwaway.app"); os.mkdir(out + "/seal")
        for n, data in (("V", C.linked_image()), ("Info.plist", plistlib.dumps({"CFBundleExecutable": "V", "CFBundleIdentifier": "dev.inix.throwaway"})), ("seal/CodeResources", b"old"), ("text", b"old")):
            with open(os.path.join(out, n), "wb") as f: f.write(data)
        return C.bundle_files(out)
    before = victims(); stand_in = os.path.join(work, "rcodesign")  # it signs nothing: it writes down that it was called, and leaves a seal
    with open(stand_in, "w") as f: f.write(f'#!/bin/sh\nfor a in "$@"; do last="$a"; done\necho "$last" >> "{called}"\nmkdir -p "$last/_CodeSignature" && : > "$last/_CodeSignature/CodeResources"\n')
    os.chmod(stand_in, 0o755)
    def info(d, name=app, **new):
        p = os.path.join(d, name, "Info.plist")
        with open(p, "rb") as f: pl = plistlib.load(f)
        with open(p, "wb") as f: plistlib.dump({**pl, **new}, f)
    def props(d, **new):
        with open(d + "/Info.plist", "rb") as f: top = plistlib.load(f)
        top["ApplicationProperties"].update(new)
        with open(d + "/Info.plist", "wb") as f: plistlib.dump(top, f)
    def link(d, name, target):
        p = os.path.join(d, name); os.makedirs(os.path.dirname(p), exist_ok=True); os.path.lexists(p) and os.unlink(p); os.symlink(target, p)
    leaves = "leaves Throwaway.app"; root = "../" * 40 + out.lstrip("/")  # from any folder up to the root of the disk, and down again
    for what, change, why in (("an executable with an absolute name", lambda d: info(d, CFBundleExecutable=out + "/V"), "is not the name of a file"), ("an executable named with ..", lambda d: info(d, CFBundleExecutable=root + "/V"), "is not the name of a file"),
                              ("no executable", lambda d: info(d, CFBundleExecutable=""), "is not the name of a file"), ("a link for the executable", lambda d: link(d, app + "/Throwaway", out + "/V"), leaves), ("a link for the executable inside the app", lambda d: (os.rename(f"{d}/{app}/Throwaway", f"{d}/{app}/X"), link(d, app + "/Throwaway", "X")), "is a link"),
                              ("a link with the name of an old temporary file", lambda d: link(d, app + "/Throwaway.signing", out + "/text"), leaves), ("a link for the profile", lambda d: link(d, app + "/embedded.mobileprovision", out + "/text"), leaves),
                              ("a link for the profile inside the app", lambda d: link(d, app + "/embedded.mobileprovision", "PkgInfo"), "embedded.mobileprovision of Throwaway.app is a symbolic link"), ("a link for Info.plist", lambda d: link(d, app + "/Info.plist", out + "/Info.plist"), leaves),
                              ("a link for _CodeSignature", lambda d: link(d, app + "/_CodeSignature", out + "/seal"), leaves), ("a link in a folder of the app", lambda d: link(d, app + "/en.lproj/a", out + "/text"), "The symbolic link 'en.lproj/a' leaves"),
                              ("a link for an extension", lambda d: link(d, app + "/PlugIns/Widget.appex", out + "/Throwaway.app"), leaves),
                              ("a framework with an executable outside", lambda d: (write_bundle(f"{d}/{app}/Frameworks/F.framework", "F", "dev.inix.f"), info(d, app + "/Frameworks/F.framework", CFBundleExecutable=out + "/V")), "The executable of F.framework cannot be signed"),
                              ("an application outside the archive", lambda d: props(d, ApplicationPath=out + "/Throwaway.app"), "not an app in its Products folder"), ("an application named with ..", lambda d: props(d, ApplicationPath=root + "/Throwaway.app"), "not an app in its Products folder"),
                              ("a link for the application", lambda d: (shutil.rmtree(os.path.join(d, app)), link(d, app, out + "/Throwaway.app")), "not an app in its Products folder"), ("a link for SwiftSupport", lambda d: link(d, "SwiftSupport", out), "SwiftSupport of the archive is a symbolic link"),
                              ("a link in SwiftSupport", lambda d: link(d, "SwiftSupport/iphoneos/libswiftCore.dylib", out + "/V"), "leaves SwiftSupport")):
        d = os.path.join(work, "foreign", "A.xcarchive"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(good, d, symlinks=True); change(d)
        try: rc, lines, ep = run_export(d, opts(signingStyle="automatic"), work, base + ["--rcodesign", stand_in])
        except Exception as e: rc, lines, ep = None, [f"{type(e).__name__}: {e}"], os.path.join(work, "export")
        now = C.bundle_files(out); made = [os.path.basename(p) for p in glob.glob(ep + "/*.ipa")] + ["rcodesign was called"] * os.path.exists(called); changed = sorted(k for k in {**before, **now} if before.get(k) != now.get(k))
        ok(f"refused: {what}; no .ipa, no file outside is changed, and rcodesign does not get the app either", rc == 70 and why in lines[0] and not made and not changed, f"{lines[0]}; made: {made}; changed outside: {changed}")
        if changed: victims()
        if os.path.exists(called): os.remove(called)
    # what is no way out stays possible: links inside the app, also one to a bundle, which its parent seals as a link
    d = os.path.join(work, "foreign", "A.xcarchive"); shutil.rmtree(d); shutil.copytree(good, d, symlinks=True); write_bundle(f"{d}/{app}/PlugIns/Widget.appex", "Widget", "dev.inix.throwaway.widget"); link(d, app + "/Again.appex", "PlugIns/Widget.appex"); link(d, app + "/en.lproj/Pkg", "../PkgInfo")
    rc, lines, ep = run_export(d, opts(signingStyle="automatic"), work, base); seen = C.verify(ep + "/Throwaway.ipa") if rc == 0 else []
    ok("links inside the app: exported, every signature and seal verifies, and a linked extension is signed once", rc == 0 and len(seen) == 4 and all(x[1] for x in seen), "\n".join(lines) + str(seen))
    ok("replay unpacks an .ipa with such links and gives the same bytes", rc == 0 and replay(ep + "/Throwaway.ipa").endswith("the whole file"))
    # an EC key: openssl signs with it, so the signature came out with the name RSA on a value that is not RSA
    subprocess.run(["openssl", "req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", F.p("ec.key"), "-out", F.p("ec.csr"), "-subj", f"/UID=TESTUIDEC/CN=Apple Distribution: iNIX EC ({team})/OU={team}/O=iNIX/C=US"], check=True, capture_output=True)
    prof("dev.inix.throwaway", "distribution", F.issue_certificate("distribution", "ec"), "iNIX EC Store"); F.export_p12("ec", os.path.join(work, "ec.p12"), "INIX_681_PW", legacy=True); ec = ["--identity", os.path.join(work, "ec.p12") + "=" + pw] + base[4:]
    given = os.environ.pop("INIX_RCODESIGN", None)
    try: rc, lines, ep = run_export(good, opts(signingStyle="automatic"), work, ec)
    finally: os.environ.update({"INIX_RCODESIGN": given} if given else {})
    ok("refused: an identity with an EC key, without rcodesign", rc == 70 and "the key is not an RSA key, and no rcodesign is given" in lines[0] and not glob.glob(ep + "/*.ipa"), "\n".join(lines))
    rc, lines, ep = run_export(good, opts(signingStyle="automatic"), work, ec + ["--rcodesign", stand_in])
    with open(ep + "/Packaging.log") as f: log = f.read()
    ok("an identity with an EC key: rcodesign signs, and Packaging.log says why", rc == 0 and os.path.exists(called) and "is signed by rcodesign, not in the byte layout of Apple's codesign: the key is not an RSA key" in log, "\n".join(lines) + log)


def unpack(members, into):
    """Write the members of an .ipa below the folder INTO, as they are. The file can come from somebody else: safe_extract refuses a name or a link that leads out of the
    folder, a member below a link and two members with one name, and it makes the links last."""
    os.mkdir(into); tree = safe_extract.Tree(into)
    for m in members:
        if stat.S_ISDIR(m.mode): tree.folder(m.path)
        elif stat.S_ISLNK(m.mode): tree.link(m.path, os.fsdecode(m.data))
        else: tree.file(m.path, m.data, m.mode & 0o777)
    tree.finish()


def replay(path, options=None, beside=None):
    """Export the app of an Xcode-made .ipa again: signatures, seals and profiles come off, export_archive.export() signs and packs, and each byte must equal Xcode's.
    From the file: the app, the profiles, the entitlements, the certificates, the signing times, and the access times and owners of the members. An App Store export
    writes the Info.plist of the app again, so the replay starts from the one before that (xcode_plist.before_store). The private key is not in an .ipa, so each RSA value is Xcode's own; it counts only if it verifies over the attributes that this code made (the value is a function of those and the key).
    options: the ExportOptions.plist that Xcode got, as a dict. beside: a dict that gets {name: content} of the property lists that this export writes beside the .ipa.
    Returns a note; raises ValueError when a byte differs or a member would leave the folder, apple_codesign.Refuse when Xcode's signature is of a form that sign() does not make."""
    with open(path, "rb") as f: orig = f.read()
    members, zones = Z.read(orig); by = {m.path: m for m in members}; app = next(p for p, m in by.items() if re.fullmatch(r"Payload/[^/]+\.app", p) and stat.S_ISDIR(m.mode)); work = tempfile.mkdtemp(prefix="inix-681-p-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    arc = os.path.join(work, "A.xcarchive"); base = os.path.join(arc, "Products", "Applications", os.path.basename(app)); signed = {}; profiles = []; good = []; old = {}
    try:
        whole = os.path.join(work, "ipa"); unpack(members, whole); os.makedirs(os.path.dirname(base)); os.rename(os.path.join(whole, app), base)
        if os.path.isdir(os.path.join(whole, "SwiftSupport")): os.rename(os.path.join(whole, "SwiftSupport"), os.path.join(arc, "SwiftSupport"))
        for m in members:
            here = base + m.path[len(app):]
            if not m.path.startswith(app + "/") or stat.S_ISLNK(m.mode): continue
            if stat.S_ISDIR(m.mode):
                if m.path.endswith("/_CodeSignature"): shutil.rmtree(here)
            elif m.path.endswith("/embedded.mobileprovision"): p = os.path.join(work, f"{len(profiles)}.mobileprovision"); os.rename(here, p); profiles.append((os.path.dirname(m.path), p))
            elif m.data[:4] in (*C.THIN, b"\xca\xfe\xba\xbe"): signed[m.path] = [C.parse(x[3]) for x in C.slices(m.data) or [(0, 0, 0, m.data)]]
        if any(x[1]["entitlements"] is not None for v in signed.values() for x in v if x[0].filetype == 6): raise C.Refuse("Xcode 14 or older: it signs libraries with an empty entitlements list, Xcode 16 and later with none")
        first = signed[app + "/" + E.info_of(base)["CFBundleExecutable"]][0]; certs = first[2]; ents = plistlib.loads(first[1]["entitlements"]); when = max(x[1]["when"] for v in signed.values() for x in v).replace(tzinfo=datetime.timezone.utc)
        pem = lambda c: b"-----BEGIN CERTIFICATE-----\n" + base64.encodebytes(c) + b"-----END CERTIFICATE-----\n"; import signlib as S
        I = E.Identity.__new__(E.Identity); I.pem = pem(certs[-1]); I.chain = b"".join(map(pem, certs[:-1])); I._key = b""; I.info = S.cert_info(I.pem); I.sha1, I.cn, I.team = I.info["sha1"], I.info["cn"], I.info["team"]
        method = E.METHOD_ALIAS.get(options["method"], options["method"]) if options else "debugging" if ents.get("get-task-allow") else "app-store-connect" if ents.get("beta-reports-active") else "release-testing"
        for b in E.bundles(base) if method in E.STORE else ():
            p = C.own_file(b, "Info.plist")
            with open(p, "rb") as f: plist, internal = X.before_store(f.read())
            C.put(p, plist)
            if b == base: options = dict(options or {"method": method}, testFlightInternalTestingOnly=internal)
        plan = {base + d[len(app):]: E.Profile(f, None) for d, f in profiles}; ids = {b: E.info_of(b)["CFBundleIdentifier"] for b in E.bundles(base)}
        def sign_path(p, signer, _when, team, entitlements=None):
            rel = "Payload/" + p.split("/Payload/", 1)[1]; todo = list(signed[rel + "/" + E.info_of(p)["CFBundleExecutable"] if os.path.isdir(p) else rel])
            def rsa(attributes): value = todo.pop(0)[3]; good.append(C.check_rsa(certs[-1], attributes, value)); return value
            return old["sign"](p, C.Signer(certs, rsa), signed_when(rel, p), team, entitlements, page=first[1]["page"])
        def signed_when(rel, p): return signed[rel + "/" + E.info_of(p)["CFBundleExecutable"] if os.path.isdir(p) else rel][0][1]["when"]
        old.update(sign=C.sign_path, signer=C.key_signer, resolve=E.resolve, key=E.key_file, check=S.check_entitlements)
        C.sign_path = sign_path; C.key_signer = lambda _: None; E.resolve = lambda *_: ({"Name": "A"}, base, method, I.team, I, plan, ids); E.key_file = lambda *_: os.devnull; S.check_entitlements = lambda *_: []
        ipa, _ = E.export(arc, os.path.join(work, "out"), options or {"method": method}, [I], [], None, when, when=when)
        for p in glob.glob(os.path.join(work, "out", "*.plist")) if beside is not None else ():
            with open(p, "rb") as f: beside[os.path.basename(p)] = f.read()
        with open(ipa, "rb") as f: mine = {m.path: m for m in Z.read(f.read())[0]}
    finally:
        if old: C.sign_path, C.key_signer, E.resolve, E.key_file, S.check_entitlements = old["sign"], old["signer"], old["resolve"], old["key"], old["check"]
        shutil.rmtree(work, ignore_errors=True)
    want = {p: m for p, m in by.items() if p.split("/")[0] in ("Payload", "SwiftSupport")}; rest = sorted({p.split("/")[0] for p in by} - {"Payload", "SwiftSupport"})
    bad = [p for p in sorted(set(want) | set(mine)) if p not in want or p not in mine or (want[p].data, want[p].mode) != (mine[p].data, mine[p].mode)]
    if bad or not all(good): raise ValueError(f"{len(bad)} of {len(want)} members differ, first {bad[:3]}; {good.count(False)} RSA signatures do not verify")
    packed = Z.pack([Z.Member(p, m.mode, want[p].atime, want[p].mtime, m.data, want[p].uid, want[p].gid) for p, m in mine.items()] + [m for p, m in by.items() if p not in want], lambda t: zones[t])
    if packed != orig: raise ValueError("the members are the same, the container is not")
    return f"{len(want)} members, {len(good)} signatures" + (f" (taken from Xcode's file, not made here: {', '.join(rest)}/)" if rest else ", the whole file")


def real(rcodesign, out):
    """Dynacom identity: local, never CI. Prints no secret; the .ipa (it embeds the real profile) stays under --out, outside the repository."""
    import identity as I
    sec = {}
    for line in open(I.SECRETS, encoding="utf-8"):
        k, _, v = line.rstrip("\n").partition("=")
        if k.startswith("DYNACOM_INIX_"): sec[k] = v
    os.makedirs(out, exist_ok=True); os.chmod(out, 0o700); now = datetime.datetime.now(datetime.timezone.utc)
    pub = os.path.join(os.path.dirname(I.SECRETS) if False else os.environ.get("INIX_SECRETS_DIR", os.path.expanduser("~/.inix/secrets/inix-273/pub")))
    root_pem = os.path.join(out, "apple-root.pem")
    with open(root_pem, "wb") as f:
        for n in ("AppleIncRootCertificate.cer", "AppleRootCA-G3.cer"):
            f.write(subprocess.run(["openssl", "x509", "-inform", "DER", "-in", os.path.join(pub, n)], capture_output=True, check=True).stdout)
    with I.materialise("DISTRIBUTION", base=out) as ident:
        profs = os.path.join(ident["dir"], "profiles"); os.makedirs(profs)
        open(os.path.join(profs, "store.mobileprovision"), "wb").write(base64.b64decode(sec["DYNACOM_INIX_THROWAWAY_STORE_PROFILE_BASE64"]))
        team = sec.get("DYNACOM_INIX_APPLE_TEAM_ID", TEAM)
        arc = archive_from_fixture("27.0", out)
        base = ["--identity", f"{ident['p12']}={ident['pw']}", "--profiles", profs, "--apple-root", root_pem, "--wwdr", pub]
        for i, style in enumerate(("automatic", "manual")):
            o = {"method": "app-store-connect", "teamID": team, "signingStyle": style, "uploadSymbols": False}
            if style == "manual": o.update(signingCertificate="", provisioningProfiles={"dev.inix.throwaway": E.Profile(os.path.join(profs, "store.mobileprovision"), root_pem).name})
            w = os.path.join(out, style); os.makedirs(w, exist_ok=True)
            rc, lines, ep = run_export(arc, plistlib.dumps(o), w, base)
            ok(f"real Dynacom identity, {style}: EXPORT SUCCEEDED", rc == 0, "\n".join(lines))
            if rc == 0:
                check_signed(f"real {style}", os.path.join(ep, "Throwaway.ipa"), ep, [(".", "dev.inix.throwaway")], team, root_pem, rcodesign, now)
                import signlib as S
                cert = open(ident["cert"], "rb").read(); cpem = subprocess.run(["openssl", "x509", "-inform", "DER"], input=cert, capture_output=True, check=True).stdout
                wwdr = E.pick_wwdr(type("I", (), {"pem": cpem})(), pub)
                inter = subprocess.run(["openssl", "x509", "-inform", "DER", "-in", wwdr], capture_output=True, check=True).stdout
                ci = S.verify_chain(cpem, inter, open(root_pem, "rb").read(), now)
                ok(f"real {style}: signing certificate chains to Apple's root through {os.path.basename(wwdr)}", ci["cn"].startswith("Apple Distribution"), ci["cn"])
                print(f"     ipa sha256 {__import__('hashlib').sha256(open(os.path.join(ep, 'Throwaway.ipa'), 'rb').read()).hexdigest()} certificate sha1 {ident['sha1']}")
        # The Mac refusals with the real identity and profile on hand: the no-team case still refuses first.
        rc, lines, _ = run_export(arc, plistlib.dumps({"method": "app-store-connect", "signingStyle": "manual", "signingCertificate": "", "uploadSymbols": False}), out, base)
        ok("real identity present, no teamID: still No Team Found in Archive", rc == 70 and lines[0] == "error: exportArchive No Team Found in Archive", "\n".join(lines))


def main():
    a = argparse.ArgumentParser(); s = a.add_subparsers(dest="cmd", required=True)
    r = s.add_parser("refusals"); r.add_argument("--fixtures", default=FIX)
    t = s.add_parser("selftest"); t.add_argument("part", nargs="?", choices=("signed", "nested", "foreign")); t.add_argument("--rcodesign", default=os.environ.get("INIX_RCODESIGN"))
    y = s.add_parser("replay"); y.add_argument("ipa", nargs="+")
    x = s.add_parser("real"); x.add_argument("--rcodesign", default=os.environ.get("INIX_RCODESIGN")); x.add_argument("--out", required=True)
    a = a.parse_args()
    if a.cmd == "refusals": refusals(a.fixtures)
    elif a.cmd == "selftest": selftest(a.rcodesign, a.part)
    elif a.cmd == "replay":
        for p in a.ipa:
            try: ok(f"{p}: the Linux export has the same bytes: {replay(p)}", True)
            except C.Refuse as e: print(f"skip {p}: {e}")
            except (ValueError, StopIteration, E.Refusal) as e: ok(f"{p}: the Linux export has the same bytes", False, str(e))
    else: real(a.rcodesign, a.out)
    print(f"{a.cmd}: {len(FAILS)} failed"); return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
