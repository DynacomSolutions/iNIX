#!/usr/bin/env python3
"""10.INIX-747 self-test of dist.py: fake rcodesign, fake App Store Connect transport, throwaway certificates and keys. No network, no real secret.

  python3 -I scripts/distribute/selftest.py      (also: dist.py --self-test)
"""
import base64, contextlib, io, json, os, plistlib, shutil, stat, struct, subprocess, sys, tempfile, zipfile, zlib

HERE = os.path.dirname(os.path.realpath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import dist as D  # noqa: E402

FAKE_RC = r'''#!/usr/bin/env python3
import json, os, stat, sys
st = json.load(open(%(state)r)); a = sys.argv[1:]; st["calls"].append(a); json.dump(st, open(%(state)r, "w")); c = a[0]
if c == "notary-submit":
    k = json.load(open(a[a.index("--api-key-file") + 1])); assert stat.S_IMODE(os.stat(a[a.index("--api-key-file") + 1]).st_mode) == 0o600 and set(k) == {"issuer_id", "key_id", "private_key"}
    if k["key_id"] == "THROWAWAY1": print("error: network unreachable", file=sys.stderr); sys.exit(1)
    print("created submission ID: 11111111-2222-3333-4444-555555555555", file=sys.stderr); sys.exit(0 if st["status"] == "Accepted" else 1)
if c == "notary-log":
    print(json.dumps({"status": st["status"], "statusSummary": "ok 11111111-2222-3333-4444-555555555555", "issues": [] if st["status"] == "Accepted" else [{"severity": "error", "path": "A.zip/A.app", "message": "The binary is not signed with a valid Developer ID certificate."}]})); sys.exit(0)
if c == "print-signature-info": print("- path: x\n  code_signature:\n    flags: CodeSignatureFlags(RUNTIME)\n")
if c == "staple":
    if not st.get("ticket"): sys.exit(1)
    open(os.path.join(a[-1], "Contents", "CodeResources"), "w").write("ticket")
'''


def openssl(*a, inp=None): return subprocess.run(["openssl"] + list(a), input=inp, capture_output=True, check=True)


def p12(d, cn, pw):
    k, c, out = os.path.join(d, cn[:6] + ".key"), os.path.join(d, cn[:6] + ".pem"), os.path.join(d, cn[:6] + ".p12")
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", k, "-out", c, "-subj", f"/CN={cn}/OU=TEAM123456", "-days", "2")
    openssl("pkcs12", "-export", "-inkey", k, "-in", c, "-out", out, "-passout", "pass:" + pw)
    return base64.b64encode(open(out, "rb").read()).decode()


def png(w, h, pixel_fn):
    """RGB PNG of w x h pixels, pixel_fn(x, y) -> (r, g, b). Deterministic for one zlib; the self-test compares the decoded pixels, not the zlib bytes."""
    ck = lambda t, b: struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b))
    raw = b"".join(b"\x00" + bytes(c for x in range(w) for c in pixel_fn(x, y)) for y in range(h))
    return b"\x89PNG\r\n\x1a\n" + ck(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ck(b"IDAT", zlib.compress(raw, 9)) + ck(b"IEND", b"")


def png_raw(b):
    """(width, height, decompressed scanlines) of a PNG made by png()."""
    w, h = struct.unpack(">II", b[16:24]); n = struct.unpack(">I", b[33:37])[0]; assert b[37:41] == b"IDAT"
    return w, h, zlib.decompress(b[41:41 + n])


def bg_pixel(x, y):
    """LayoutDemo's dmg background: a ring (radius 72, 4 px wide) round each icon centre and an arrow between them."""
    c = (90, 110, 140)
    for cx in (180, 480):
        if abs(((x - cx) ** 2 + (y - 190) ** 2) ** 0.5 - 72) <= 2: return c
    if 270 <= x < 370 and abs(y - 190) < 3 or 370 <= x < 390 and abs(y - 190) <= 14 * (390 - x) // 20: return c
    return (222, 230, 240)


def make_app(dest):
    """The tiny LayoutDemo.app of the layout796 fixture under dest; returns its path."""
    app = os.path.join(dest, "LayoutDemo.app"); os.makedirs(app + "/Contents/MacOS")
    plistlib.dump({"CFBundleExecutable": "LayoutDemo", "CFBundleIdentifier": "dev.inix.layoutdemo796", "CFBundlePackageType": "APPL", "CFBundleName": "LayoutDemo"}, open(app + "/Contents/Info.plist", "wb"))
    open(app + "/Contents/MacOS/LayoutDemo", "w").write("#!/bin/sh\necho LayoutDemo fixture 796\n"); os.chmod(app + "/Contents/MacOS/LayoutDemo", 0o755); return app


def watch_app(dest, watch_id="dev.inix.throwaway.watchkitapp"):
    """mo-4zvmmv: a synthetic standalone watchOS app (load-command-only Mach-O, arm64 and arm64_32) with the committed watchos-lab icon."""
    import common, watchcar
    app = os.path.join(dest, "Solo.app"); os.makedirs(app)
    car, partial = watchcar.compile_catalogues([os.path.join(REPO, "examples/watchos-lab/Assets.xcassets")], "10.0", "AppIcon", None, False, "watchos")
    open(app + "/Assets.car", "wb").write(car)
    open(app + "/Solo", "wb").write(common.make_fat([common.make_macho("watchos"), common.make_macho("watchos", cpu=(0x200000c, 1))]))
    plistlib.dump({**partial, "CFBundleIdentifier": watch_id, "CFBundleExecutable": "Solo", "CFBundleName": "Solo", "CFBundlePackageType": "APPL",
                   "CFBundleShortVersionString": "2.3", "CFBundleVersion": "45", "CFBundleSupportedPlatforms": ["WatchOS"], "DTPlatformName": "watchos",
                   "DTPlatformVersion": "27.0", "DTSDKName": "watchos27.0", "MinimumOSVersion": "11.0", "UIDeviceFamily": [4], "WKApplication": True}, open(app + "/Info.plist", "wb"))
    return app


def watch_container_tests(d, go):
    """mo-4zvmmv: the builder, every rule of watch-check (the accepted shape passes, one mutation per rule fails with that rule) and the export."""
    import common, watch_container as W, export_archive as E, fake_apple
    P = lambda *n: os.path.join(d, "watch", *n); os.makedirs(P("in"))
    solo = watch_app(P("in")); stub = P("stub"); open(stub, "wb").write(common.make_macho("iphoneos", minos=(15, 0)))
    app, arc, ipa = P("out/Solo.app"), P("out/Solo.xcarchive"), P("out/Solo.ipa")
    build = ["watch-container", "--input", solo, "--stub", stub, "--out", app]
    r, out, calls = go(build + ["--xcarchive", arc, "--ipa", ipa]); assert r == 0 and calls == [] and "dev.inix.throwaway with Watch/ app dev.inix.throwaway.watchkitapp" in out, out
    root, inner = plistlib.load(open(app + "/Info.plist", "rb")), plistlib.load(open(app + "/Watch/Solo.app/Info.plist", "rb"))
    assert root["ITSWatchOnlyContainer"] is True and root["LSApplicationLaunchProhibited"] is True and root["UIDeviceFamily"] == [1] and root["MinimumOSVersion"] == "15.0", root
    assert (root["CFBundleShortVersionString"], root["CFBundleVersion"], root["DTPlatformName"], root["CFBundleSupportedPlatforms"]) == ("2.3", "45", "iphoneos", ["iPhoneOS"]) and root["DTXcodeBuild"], root
    assert inner["WKWatchOnly"] is True and inner["UIDeviceFamily"] == [4] and inner["MinimumOSVersion"] == "11.0" and inner["DTXcode"] == root["DTXcode"], inner
    assert "WKCompanionAppBundleIdentifier" not in inner and "WKRunsIndependentlyOfCompanionApp" not in inner, inner
    assert root["ITSWatchOnlyContainer"] is True and root["LSApplicationLaunchProhibited"] is True and root["UIDeviceFamily"] == [1], root
    assert root["UILaunchScreen"] == {} and root["UIRequiredDeviceCapabilities"] == ["arm64"], root
    assert open(app + "/PkgInfo", "rb").read() == b"APPL????" and open(app + "/Watch/Solo.app/PkgInfo", "rb").read() == b"APPL????"
    assert os.stat(app + "/Solo").st_mode & 0o111 and os.stat(app + "/Watch/Solo.app/Solo").st_mode & 0o111
    # The same local preflight that owner_upload and validate invoke must reject the historical bare Payload before any ASC call.
    W.write_ipa(solo, P("bare.ipa"))
    try: W.check_upload(P("bare.ipa"), {"platform": "IOS", "version": "2.3", "build": "45"}, "dev.inix.throwaway"); raise AssertionError("bare watch Payload accepted")
    except W.Refused as e: assert "90100" in str(e) and "watch-only iPhone container" in str(e), e
    names = zipfile.ZipFile(ipa).namelist()
    assert {"Payload/Solo.app/Info.plist", "Payload/Solo.app/Watch/Solo.app/Info.plist", "Payload/Solo.app/Assets.car"} <= set(names), names
    for art in (app, arc, ipa):
        r, out, _ = go(["watch-check", "--path", art]); assert r == 0 and "FAIL" not in out and out.count("PASS ") == 22 and out.count("SKIP ") == 2, out
    # an archive as input gives the same container
    open(P("one.txt"), "w").write(f"watch-container --input {P('in/Solo.xcarchive')} --stub {stub} --out {P('b/Solo.app')}\nwatch-check --path {P('b/Solo.app')}\n")
    W.write_archive(solo, P("in/Solo.xcarchive")); r, out, _ = go(["batch", "--file", P("one.txt"), "--mode", "validate"]); assert r == 0 and "2 step(s) passed" in out, out

    # the shape Apple refused: a Payload that holds only the watch app
    W.write_ipa(solo, P("refused.ipa")); r, out, _ = go(["watch-check", "--path", P("refused.ipa")])
    assert r == 1 and all(f"FAIL {x}" in out for x in ("root-platform [90508]", "root-device-family [90100]", "root-launch-screen [90870]", "container-its-watch-only", "watch-folder")), out

    def edit(rel, **kw):
        def f(a):
            p = os.path.join(a, rel, "Info.plist"); i = plistlib.load(open(p, "rb"))
            for k, v in kw.items(): i.pop(k, None) if v is None else i.__setitem__(k, v)
            plistlib.dump(i, open(p, "wb"))
        return f
    w = "Watch/Solo.app"
    F = fake_apple.FakeAppleService(P("ca")); team = F.TEAM; dist, dist_pem = F.new_identity("distribution", "Watch"); made = {}
    def profile(bid, kind="distribution", **kw):
        k = (bid, kind, tuple(sorted(kw.items())))
        if k not in made: made[k] = shutil.copy(F.download_profile(bid, kind, dist_pem, **kw), P(f"profile{len(made)}.mobileprovision"))
        return made[k]
    ids = {"": "dev.inix.throwaway", w: "dev.inix.throwaway.watchkitapp"}
    def signed(a, rels=("", w), profiles=None):
        for rel in rels:
            b = os.path.join(a, rel); os.makedirs(b + "/_CodeSignature", exist_ok=True)
            p = (profiles or {}).get(rel, profile(ids.get(rel, "none")))
            if p: shutil.copy(p, b + "/embedded.mobileprovision")
    mutations = {
        "root-platform": edit("", DTPlatformName="watchos"), "root-device-family": edit("", UIDeviceFamily=[4]), "root-launch-screen": edit("", UILaunchScreen=None),
        "container-its-watch-only": edit("", ITSWatchOnlyContainer=None), "container-launch-prohibited": edit("", LSApplicationLaunchProhibited=False),
        "watch-folder": lambda a: shutil.copytree(os.path.join(a, w), a + "/Watch/Second.app"), "watch-platform": edit(w, DTPlatformName="watchsimulator"),
        "watch-application": edit(w, WKApplication=None), "watch-only-key": edit(w, WKWatchOnly=None), "watch-no-companion": edit(w, WKCompanionAppBundleIdentifier="dev.inix.throwaway"),
        "watch-device-family": edit(w, UIDeviceFamily=[1]), "watch-arm64_32": lambda a: open(os.path.join(a, w, "Solo"), "wb").write(common.make_macho("watchos")),
        "bundle-id-prefix": edit(w, CFBundleIdentifier="dev.inix.other"), "versions-equal": edit(w, CFBundleVersion="46"), "minimum-os": edit(w, MinimumOSVersion=None),
        "root-icon": lambda a: os.remove(a + "/Assets.car"), "watch-icon": edit(w, CFBundleIcons=None),
        "display-name": edit(w, CFBundleDisplayName=None), "root-executable": lambda a: os.remove(a + "/Solo"),
        "root-device-capabilities": edit("", UIRequiredDeviceCapabilities=None), "root-sdk": edit("", DTSDKName="iphoneos11.0"),
        "provisioning-profile": lambda a: signed(a, profiles={w: None}),
        "signed-application-identifier": lambda a: signed(a, profiles={w: profile("dev.inix.throwaway")})}  # the recorded 90164 case: the parent's profile
    assert set(mutations) | {"payload-one-app"} == set(W.RULES)
    real = W.signed_entitlements
    ent = lambda bid: {"application-identifier": f"{team}.{bid}", "com.apple.developer.team-identifier": team}
    # Isolate the profile rules. Below, the exported IPA goes through the real per-slice and CMS checks.
    der = subprocess.check_output(["openssl", "x509", "-in", dist_pem, "-outform", "DER"])
    W.signed_entitlements = lambda exe, bid, team: (ent(bid), der)
    try:
        m = P("m/Solo.app"); shutil.copytree(app, m); signed(m); assert not [x for x in W.check(m) if x[1] != "PASS"], W.check(m)
        fails = lambda: {x[0]: x[2] for x in W.check(m) if x[1] == "FAIL"}
        def fresh(): shutil.rmtree(m); shutil.copytree(app, m)
        for rid, mutate in mutations.items():
            fresh(); mutate(m); assert list(fails()) == [rid], (rid, fails())
        # the other ways a profile is refused
        for rid, kw, say in (("provisioning-profile", {"days": -1}, "expired"), ("provisioning-profile", {"kind": "development"}, "not an App Store profile"),
                             ("signed-application-identifier", {"team": "OTHERTEAM1"}, "team")):
            fresh(); signed(m, profiles={w: profile(ids[w], **kw)}); got = fails(); assert say in got.get(rid, ""), (kw, got)
        fresh(); signed(m); open(os.path.join(m, w, "embedded.mobileprovision"), "w").write("p"); assert "decoded" in fails()["provisioning-profile"], fails()

        # an extension of the watch app is held to the same rules; --watch-bundle-id cannot rename an app that has one
        shutil.rmtree(P("ext"), ignore_errors=True); a = watch_app(P("ext")); x = a + "/PlugIns/W.appex"; os.makedirs(x); shutil.copy(a + "/Solo", x + "/W")
        base = plistlib.load(open(a + "/Info.plist", "rb")); ids[w + "/PlugIns/W.appex"] = xid = ids[w] + ".widget"
        good = dict(base, CFBundleIdentifier=xid, CFBundleExecutable="W", CFBundleDisplayName="W", WKApplication=False)
        def ext(**kw):
            plistlib.dump(dict(good, **kw), open(x + "/Info.plist", "wb"))
            r, out, _ = go(["watch-container", "--input", a, "--stub", stub, "--out", P("ext-out/Solo.app")]); assert r == 0, out
            signed(P("ext-out/Solo.app"), ("", w, w + "/PlugIns/W.appex"))
            return {r[0]: r[2] for r in W.check(P("ext-out/Solo.app")) if r[1] == "FAIL"}
        assert not ext(), ext()
        assert list(ext(CFBundleIdentifier="com.wrong.w")) == ["bundle-id-prefix", "signed-application-identifier"]
        assert list(ext(CFBundleVersion="9")) == ["versions-equal"] and list(ext(CFBundleDisplayName="")) == ["display-name"]
        ext(); os.remove(P("ext-out/Solo.app", w, "PlugIns/W.appex/embedded.mobileprovision"))
        assert [r[0] for r in W.check(P("ext-out/Solo.app")) if r[1] == "FAIL"] == ["provisioning-profile"]
        open(x + "/W", "wb").write(common.make_macho("watchos")); assert list(ext()) == ["watch-arm64_32"]
        r, out, _ = go(["watch-container", "--input", a, "--stub", stub, "--out", P("ext2/Solo.app"), "--bundle-id", "dev.inix.throwaway", "--watch-bundle-id", "dev.inix.throwaway.other"])
        assert r == 1 and "PlugIns" in out, out

        # a signed export of a watch-only archive by the exporter's own signer (apple_codesign.py), with the identity and the profiles of a throwaway CA
        W.signed_entitlements = real
        import apple_codesign as C
        image = lambda plat, **kw: C.linked_image(platform=common.PLATFORMS[plat][2], **kw); own = watch_app(P("own")); own_stub = P("own-stub")
        open(own + "/Solo", "wb").write(common.make_fat([image("watchos", minos=(11, 0)), image("watchos", minos=(11, 0), cpu=(0x200000c, 1))]))
        open(own_stub, "wb").write(image("iphoneos", minos=(15, 0)))
        profs = P("profiles"); os.makedirs(profs)
        for n, bid in enumerate((ids[""], ids[w])): shutil.copy(profile(bid), f"{profs}/{n}.mobileprovision"); os.chmod(f"{profs}/{n}.mobileprovision", 0o600)
        os.environ["INIX_TEST_PW"] = "test-only"; F.export_p12(dist, P("dist.p12"), "INIX_TEST_PW", legacy=True); open(P("pw"), "w").write("test-only"); del os.environ["INIX_TEST_PW"]
        W.write_archive(own, P("in/Sign.xcarchive")); open(P("s.plist"), "wb").write(plistlib.dumps({"method": "app-store-connect", "teamID": team, "uploadSymbols": False}))
        argv = ["-archivePath", P("in/Sign.xcarchive"), "-exportPath", P("signed"), "-exportOptionsPlist", P("s.plist"), "--identity", f"{P('dist.p12')}={P('pw')}",
                "--profiles", profs, "--apple-root", P("ca/root.pem"), "--watch-stub", own_stub]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): assert E.main(argv) == 0, buf.getvalue()
        modes = {i.filename: (i.external_attr >> 16) & 0o777 for i in zipfile.ZipFile(P("signed/Solo.ipa")).infolist() if i.filename.endswith("embedded.mobileprovision")}
        assert modes == {"Payload/Solo.app/embedded.mobileprovision": 0o644, "Payload/Solo.app/Watch/Solo.app/embedded.mobileprovision": 0o644}, modes
        said = open(P("signed/Packaging.log")).read(); assert said.count("signed Payload/Solo.app") == 2 and "rcodesign" not in said, said
        res = W.check(P("signed/Solo.ipa")); assert len(res) == len(W.RULES) and all(r[1] == "PASS" for r in res), res
    finally: W.signed_entitlements = real
    shutil.copytree(app, P("two/Payload/A.app")); shutil.copytree(app, P("two/Payload/B.app")); shutil.make_archive(P("two"), "zip", P("two")); os.rename(P("two.zip"), P("two.ipa"))
    assert [x[:2] for x in W.check(P("two.ipa"))] == [("payload-one-app", "FAIL")]

    # refusals name the key
    def refused(key, mutate=None, extra=(), watch_id="dev.inix.throwaway.watchkitapp"):
        shutil.rmtree(P("neg"), ignore_errors=True); a = watch_app(P("neg"), watch_id)
        if mutate: mutate(a)
        r, out, _ = go(["watch-container", "--input", a, "--stub", stub, "--out", P("neg-out/Solo.app"), *extra])
        assert r == 1 and f"watch-container: FAIL {key}:" in out and not os.path.exists(P("neg-out")), (key, out)
    refused("WKCompanionAppBundleIdentifier", edit("", WKCompanionAppBundleIdentifier="dev.inix.throwaway"))
    refused("WKApplication", edit("", WKApplication=None))
    refused("CFBundleSupportedPlatforms", edit("", CFBundleSupportedPlatforms=["iPhoneOS"]))
    refused("CFBundleIcons", edit("", CFBundleIcons=None))
    refused("CFBundleIcons", lambda a: os.remove(a + "/Assets.car"))
    refused("UIDeviceFamily", edit("", UIDeviceFamily=[1]))
    refused("CFBundleVersion", edit("", CFBundleVersion=None))
    refused("CFBundleIdentifier", watch_id="dev.inix.solo")
    refused("CFBundleIdentifier", extra=("--bundle-id", "other.app"))
    refused("MinimumOSVersion", extra=("--ios-min", "14.0"))  # below the minimum of the stub
    r, out, _ = go(["watch-container", "--input", watch_app(P("flat"), "dev.inix.solo"), "--stub", stub, "--out", P("flat-out/Solo.app"), "--bundle-id", "dev.inix.solo", "--watch-bundle-id", "dev.inix.solo.watchkitapp"])
    assert r == 0 and not [x for x in W.check(P("flat-out/Solo.app")) if x[1] == "FAIL"], out
    held = os.environ.pop("INIX_SDK_IPHONEOS", None)
    try: r, out, _ = go(["watch-container", "--input", solo, "--out", P("nostub/Solo.app")])
    finally:
        if held: os.environ["INIX_SDK_IPHONEOS"] = held
    assert r == 1 and "--stub" in out and not os.path.exists(P("nostub")), out
    watch_builder_tests(P, go, W, E, watch_app, solo, stub, edit)

    # export_archive: an App Store method exports the container; another method and the refusal order do not change
    W.write_archive(solo, P("in/Team.xcarchive")); log = []
    got = E.watch_only_archive(P("in/Team.xcarchive"), {"method": "app-store", "teamID": "T1"}, P("w"), stub, None, log)
    assert got == P("w/Container.xcarchive") and os.path.isfile(got + "/Products/Applications/Solo.app/Watch/Solo.app/Info.plist") and log, log
    order = [os.path.relpath(b, got) for b in E.bundles(got + "/Products/Applications/Solo.app")]
    assert order == ["Products/Applications/Solo.app/Watch/Solo.app", "Products/Applications/Solo.app"], order
    assert E.watch_only_archive(P("in/Team.xcarchive"), {"method": "debugging", "teamID": "T1"}, P("w2"), stub, None, []) == P("in/Team.xcarchive")
    assert E.watch_only_archive(arc, {"method": "app-store-connect", "teamID": "T1"}, P("w3"), stub, None, []) == arc  # already a container
    try: E.watch_only_archive(P("in/Team.xcarchive"), {"method": "app-store-connect"}, P("w4"), stub, None, []); raise AssertionError("no team accepted")
    except E.Refusal as e: assert e.line == "No Team Found in Archive"

    # through exportArchive itself: manual signing with profiles that are not installed is refused once per bundle of the container (watch app, container)
    open(P("o.plist"), "wb").write(plistlib.dumps({"method": "app-store-connect", "teamID": "T1", "signingStyle": "manual",
                                                  "provisioningProfiles": {"dev.inix.throwaway": "C", "dev.inix.throwaway.watchkitapp": "W"}}))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = E.main(["-archivePath", P("in/Team.xcarchive"), "-exportPath", P("ex"), "-exportOptionsPlist", P("o.plist"), "--watch-stub", stub, "--xcode", "26.0"])
    lines = [l for l in buf.getvalue().splitlines() if l.startswith("error:")]
    assert rc == E.RC_FAILED and len(lines) == 2 and "matching 'W'" in lines[0] and "matching 'C'" in lines[1], buf.getvalue()

    # the stub from our source needs clang, lld and an iPhoneOS SDK: optional
    sdk = os.environ.get("INIX_SDK_IPHONEOS")
    if sdk:
        r, out, _ = go(["watch-container", "--input", solo, "--ios-sdk", sdk, "--out", P("sdk/Solo.app")]); assert r == 0, out
        assert common.macho(P("sdk/Solo.app/Solo"))["platform"] == 2 and not [x for x in W.check(P("sdk/Solo.app")) if x[1] == "FAIL"]
        print("self-test dist.py: watch container stub compiled with INIX_SDK_IPHONEOS ok")
    else: print("self-test dist.py: SKIP watch container stub compile (INIX_SDK_IPHONEOS is not set)")


def watch_builder_tests(P, go, W, E, watch_app, solo, stub, edit):
    """mo-4zvmmv: what the builder copies, stamps and refuses."""
    import common, watchcar
    def make(a, name, *extra):
        r, out, _ = go(["watch-container", "--input", a, "--stub", stub, "--out", P(name, "Solo.app"), *extra]); return r, out
    info = lambda *n: plistlib.load(open(os.path.join(*n, "Info.plist"), "rb"))

    # a signed input: the old seal and profile go, a symlink stays a symlink, an executable resource stays executable
    a = watch_app(P("kept")); os.makedirs(a + "/_CodeSignature"); open(a + "/embedded.mobileprovision", "w").write("old")
    open(a + "/tool", "w").write("x"); os.chmod(a + "/tool", 0o755); os.symlink("tool", a + "/link")
    r, out = make(a, "kept-out", "--ios-min", "15"); assert r == 0, out  # 15 equals the stub's 15.0
    inner = P("kept-out/Solo.app/Watch/Solo.app")
    assert not os.path.exists(inner + "/_CodeSignature") and not os.path.exists(inner + "/embedded.mobileprovision")
    assert os.readlink(inner + "/link") == "tool" and os.stat(inner + "/tool").st_mode & 0o111
    root = info(P("kept-out/Solo.app"))
    assert root["UISupportedInterfaceOrientations"] and root["UISupportedInterfaceOrientations~ipad"] and info(inner)["CFBundleDisplayName"] == "Solo", root

    # iOS keys never take the watch SDK: the version is the stub's, the build only that of the same iPhoneOS SDK
    old = watch_app(P("old")); edit("", DTPlatformVersion="11.0", DTSDKName="watchos11.0", DTSDKBuild="22R349", DTPlatformBuild="22R349")(old)
    r, out = make(old, "old-out"); root = info(P("old-out/Solo.app"))
    assert r == 0 and (root["DTSDKName"], root["DTPlatformVersion"]) == ("iphoneos27.0", "27.0") and "DTSDKBuild" not in root and "DTPlatformBuild" not in root and "left out" in out, (out, root)
    def sdk(version):
        d = P("sdk-" + version); os.makedirs(d + "/System/Library/CoreServices", exist_ok=True)
        json.dump({"CanonicalName": "iphoneos" + version, "Version": version}, open(d + "/SDKSettings.json", "w"))
        plistlib.dump({"ProductBuildVersion": "24Z999"}, open(d + "/System/Library/CoreServices/SystemVersion.plist", "wb")); return d
    r, out = make(old, "same-sdk", "--ios-sdk", sdk("27.0")); assert r == 0 and info(P("same-sdk/Solo.app"))["DTSDKBuild"] == "24Z999" and "left out" not in out, out
    r, out = make(old, "other-sdk", "--ios-sdk", sdk("26.0")); assert r == 0 and "DTSDKBuild" not in info(P("other-sdk/Solo.app")), out

    # a container named like a folder of its own gets another executable name
    a = P("named/Watch.app"); shutil.copytree(solo, a)
    r, out, _ = go(["watch-container", "--input", a, "--stub", stub, "--out", P("named-out/Watch.app")])
    assert r == 0 and info(P("named-out/Watch.app"))["CFBundleExecutable"] == "Watch-container" and not [x for x in W.check(P("named-out/Watch.app")) if x[1] == "FAIL"], out

    # refusals: a stub of another platform, a nested app, an output over an input
    other = P("macstub"); open(other, "wb").write(common.make_macho("watchos"))
    r, out, _ = go(["watch-container", "--input", solo, "--stub", other, "--out", P("bad/Solo.app")]); assert r == 1 and "not an arm64 iOS" in out, out
    a = watch_app(P("nested")); os.makedirs(a + "/Watch/In.app"); r, out = make(a, "bad"); assert r == 1 and "Watch:" in out, out
    mine = W.write_archive(solo, P("mine/Mine.xcarchive")); os.makedirs(mine + "/dSYMs/Solo.app.dSYM"); os.makedirs(mine + "/SwiftSupport/watchos")
    open(mine + "/SwiftSupport/watchos/lib", "w").write("x"); inside = mine + "/Products/Applications/Solo.app"
    for flags in (["--out", inside + "/Out.app"], ["--out", P("bad/Solo.app"), "--xcarchive", mine], ["--out", P("bad/Solo.app"), "--ipa", inside + "/x.ipa"]):
        r, out, _ = go(["watch-container", "--input", inside, "--stub", stub, *flags]); assert r == 1 and "must not be, hold or lie in" in out, (flags, out)
    try: W.build(inside, inside + "/Out.app", stub=stub); raise AssertionError("out inside the input")  # the builder itself, without dist.py
    except W.Refused as e: assert "lie in --input" in str(e), e
    assert os.path.isdir(mine + "/dSYMs") and info(inside)["WKApplication"] is True and not os.path.exists(inside + "/Out.app") and not os.path.exists(P("bad"))
    r, out = make(mine, "copy", "--xcarchive", P("copy/C.xcarchive"), "--ipa", P("copy/C.ipa"))
    assert r == 0 and os.path.isdir(P("copy/C.xcarchive/dSYMs/Solo.app.dSYM")) and "SwiftSupport/watchos/lib" in zipfile.ZipFile(P("copy/C.ipa")).namelist(), out

    # the icon keeps its channels; a transparent one is refused
    def car(rgba):
        cat = P("cat", "A.xcassets"); s = cat + "/AppIcon.appiconset"; shutil.rmtree(cat, ignore_errors=True); os.makedirs(s)
        open(s + "/i.png", "wb").write(W.plain_png(1024, 1024, rgba))
        json.dump({"images": [{"filename": "i.png", "idiom": "universal", "platform": "watchos", "size": "1024x1024"}], "info": {"author": "inix", "version": 1}}, open(s + "/Contents.json", "w"))
        open(P("cat", "Assets.car"), "wb").write(watchcar.compile_catalogues([cat], "10.0", "AppIcon", None, False, "watchos")[0]); return P("cat", "Assets.car")
    colour = bytes((200, 100, 10, 255)) * (1024 * 1024)
    png_bytes = W.icon_png_from_car(car(colour), "AppIcon"); assert png_bytes == W.plain_png(1024, 1024, colour)
    try: W.icon_png_from_car(car(bytes((200, 100, 10, 128)) * (1024 * 1024)), "AppIcon"); raise AssertionError("transparent icon accepted")
    except (W.Refused, watchcar.CarError): pass

    # damaged input: a refusal that names the file, no traceback
    for n, data in enumerate((b'<?xml version="1.0"?><plist><dict>', plistlib.dumps(["a list"]))):
        a = watch_app(P(f"damaged{n}")); open(a + "/Info.plist", "wb").write(data)
        r, out, _ = go(["watch-check", "--path", a]); assert r == 1 and "watch-check: FAIL Info.plist" in out, out
        r, out = make(a, "bad"); assert r == 1 and "watch-container: FAIL Info.plist" in out and not W.is_standalone_watch_app(a), out
    with zipfile.ZipFile(P("hostile.ipa"), "w") as z: z.writestr("../escape", "x")
    r, out, _ = go(["watch-check", "--path", P("hostile.ipa")]); assert r == 1 and "unsafe or unreadable" in out and not os.path.exists(P("escape")), out

    # security hardening: hostile CFBundleIconName traversal and symlinked Info.plist / escaping symlinks
    for bad_icon in ("../../../ESCAPED_REL", "/tmp/ESCAPED_ABS", "..", "a/b"):
        try: W.ios_icon(P("badicon"), bad_icon, W.plain_png(1024, 1024, colour)); raise AssertionError(f"accepted {bad_icon!r}")
        except W.Refused as e: assert "invalid icon name" in str(e), e
    a = watch_app(P("sym-plist")); outside = P("outside.plist"); shutil.move(a + "/Info.plist", outside); os.symlink(outside, a + "/Info.plist")
    before = open(outside, "rb").read()
    r, out = make(a, "sym-plist-out"); assert r == 1 and "symbolic link" in out and open(outside, "rb").read() == before, out
    a = watch_app(P("sym-escape")); os.symlink("../../outside", a + "/escape")
    r, out = make(a, "sym-escape-out"); assert r == 1 and "symbolic link" in out, out
    secret_dir = P("secret-dir"); os.makedirs(secret_dir); open(secret_dir + "/id_key", "w").write("secret")
    for folder in ("SwiftSupport", "dSYMs"):
        arc_sym = W.write_archive(solo, P(f"sym-{folder}.xcarchive")); os.symlink(secret_dir, arc_sym + "/" + folder)
        r, out = make(arc_sym, f"sym-{folder}-out", "--xcarchive", P(f"sym-{folder}-res.xcarchive"), "--ipa", P(f"sym-{folder}-res.ipa"))
        assert r == 1 and "symbolic link" in out and not os.path.exists(P(f"sym-{folder}-res.xcarchive")) and not os.path.exists(P(f"sym-{folder}-res.ipa")), (folder, out)
    arc_app_sym = W.write_archive(solo, P("sym-app.xcarchive"))
    shutil.rmtree(arc_app_sym + "/Products/Applications/Solo.app"); os.symlink(solo, arc_app_sym + "/Products/Applications/Solo.app")
    r, out = make(arc_app_sym, "sym-app-out"); assert r == 1 and "symbolic link" in out, out

    # export_archive reports every failure of the container as exit 70, and takes --watch-icon
    W.write_archive(P("named/Watch.app"), P("in/Named.xcarchive")); W.write_archive(solo, P("in/Team.xcarchive"))
    open(P("t.plist"), "wb").write(plistlib.dumps({"method": "app-store-connect", "teamID": "T1"}))
    def export(arc, *extra):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): rc = E.main(["-archivePath", arc, "-exportPath", P("ex2"), "-exportOptionsPlist", P("t.plist"), "--xcode", "26.0", *extra])
        return rc, buf.getvalue()
    rc, out = export(P("in/Named.xcarchive"), "--watch-stub", stub); assert rc == E.RC_FAILED and "No profiles for" in out, out  # past the container
    held = os.environ.pop("INIX_CLANG", None); os.environ["INIX_CLANG"] = P("no-clang")
    try: rc, out = export(P("in/Team.xcarchive"), "--ios-sdk", sdk("27.0"), "--watch-stub", "")
    finally:
        os.environ.pop("INIX_CLANG")
        if held: os.environ["INIX_CLANG"] = held
    assert rc == E.RC_FAILED and "error: exportArchive Watch-only archive:" in out and "no-clang" in out, out
    real = W.icon_png_from_car
    def no_icon(*_): raise W.Refused("CFBundleIcons: give it with --icon PNG (export: --watch-icon)")
    W.icon_png_from_car = no_icon
    try:
        rc, out = export(P("in/Team.xcarchive"), "--watch-stub", stub); assert rc == E.RC_FAILED and "--watch-icon" in out, out
        open(P("icon.png"), "wb").write(png_bytes)
        rc, out = export(P("in/Team.xcarchive"), "--watch-stub", stub, "--watch-icon", P("icon.png")); assert rc == E.RC_FAILED and "No profiles for" in out, out
    finally: W.icon_png_from_car = real

    # the workflow runs batch only: export is a step there too
    open(P("export.txt"), "w").write(f"export -archivePath {P('in/Team.xcarchive')} -exportPath {P('ex3')} -exportOptionsPlist {P('t.plist')} --watch-stub {stub}\n")
    r, out, _ = go(["batch", "--file", P("export.txt")]); assert r == 0 and "export: OK dry-run" in out and "1 step(s) passed" in out, out


def watch_signed_real_test(d):
    """mo-4zvmmv: with INIX_RCODESIGN and a clang with lld (INIX_CLANG), a real signed export; watch-check reads the real signatures."""
    import common, watch_container as W, export_archive as E, fake_apple
    rc, clang = os.environ.get("INIX_RCODESIGN"), os.environ.get("INIX_CLANG")
    if not rc or not clang: print("self-test dist.py: SKIP real signed watch export (INIX_RCODESIGN and INIX_CLANG are not both set)"); return
    P = lambda *n: os.path.join(d, "real", *n); os.makedirs(P("profiles")); open(P("m.c"), "w").write(W.STUB_SOURCE)
    def link(target, out):
        subprocess.run([clang, "-target", target, "-nostdlib", "-fuse-ld=lld", "-Wl,-e,_main", "-o", out, P("m.c")], check=True, capture_output=True, timeout=60); return out
    a = watch_app(P("in")); slices = [open(link(t, P(t)), "rb").read() for t in ("arm64-apple-watchos11.0", "arm64_32-apple-watchos11.0")]
    open(a + "/Solo", "wb").write(common.make_fat(slices))
    F = fake_apple.FakeAppleService(P("ca")); dist, pem = F.new_identity("distribution", "Watch")
    for n, bid in enumerate(("dev.inix.throwaway", "dev.inix.throwaway.watchkitapp")): shutil.copy(F.download_profile(bid, "distribution", pem), P("profiles", f"{n}.mobileprovision"))
    os.environ["INIX_TEST_PW"] = "test-only"; F.export_p12(dist, P("dist.p12"), "INIX_TEST_PW", legacy=True); open(P("pw"), "w").write("test-only"); del os.environ["INIX_TEST_PW"]
    W.write_archive(a, P("in/A.xcarchive")); open(P("o.plist"), "wb").write(plistlib.dumps({"method": "app-store-connect", "teamID": F.TEAM, "uploadSymbols": False}))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        r = E.main(["-archivePath", P("in/A.xcarchive"), "-exportPath", P("out"), "-exportOptionsPlist", P("o.plist"), "--identity", f"{P('dist.p12')}={P('pw')}",
                    "--profiles", P("profiles"), "--rcodesign", rc, "--watch-stub", link("arm64-apple-ios15.0", P("stub"))])
    assert r == 0, buf.getvalue()
    res = W.check(P("out/Solo.ipa")); assert len(res) == len(W.RULES) and all(x[1] == "PASS" for x in res), res
    print("self-test dist.py: real signed watch export with INIX_RCODESIGN ok")


def main():
    d = tempfile.mkdtemp(prefix="inix747-selftest-"); P = lambda *n: os.path.join(d, *n); state = P("state.json"); rc_bin = P("rcodesign")
    try:
        open(rc_bin, "w").write(FAKE_RC % {"state": state}); os.chmod(rc_bin, 0o755)
        pk8 = openssl("pkcs8", "-topk8", "-nocrypt", inp=openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout").stdout).stdout
        prof = b'<?xml version="1.0"?><plist version="1.0"><dict><key>Name</key><string>p</string></dict></plist>'
        env = {"APPLE_DEVID_P12_BASE64": p12(d, "Developer ID Application: Test (TEAM123456)", "pw-devid-SECRET"), "APPLE_DEVID_P12_PASSWORD": "pw-devid-SECRET",
               "APPLE_DIST_P12_BASE64": p12(d, "Apple Distribution: Test (TEAM123456)", "pw-dist-SECRET"), "APPLE_DIST_P12_PASSWORD": "pw-dist-SECRET",
               "APPLE_PROFILES_BASE64": base64.b64encode(prof).decode() + "," + base64.b64encode(prof).decode(),
               "ASC_KEY_P8_BASE64": base64.b64encode(pk8).decode(), "ASC_KEY_ID": "KEYID12345", "ASC_ISSUER_ID": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"}
        D.ENV = dict(env); kd = P("keys"); logs = []
        def go(argv, status="Accepted", ticket=False, **hooks):
            json.dump({"status": status, "calls": [], "ticket": ticket}, open(state, "w")); buf = io.StringIO()
            with contextlib.redirect_stdout(buf): r = D.main(argv + ["--keydir", kd, "--rcodesign", rc_bin], **hooks)
            logs.append(buf.getvalue()); assert not os.listdir(kd), ("secret files left behind", os.listdir(kd))
            return r, buf.getvalue(), json.load(open(state))["calls"]

        # 1. secrets: all four kinds; wrong password; wrong certificate type; missing
        r, out, _ = go(["secrets", "--mode", "validate", "--need", "devid,dist,asc,profiles"]); assert r == 0 and out.count(": OK") == 4 and "2 provisioning profile(s)" in out, out
        D.ENV["APPLE_DEVID_P12_PASSWORD"] = "wrong"; r, out, _ = go(["secrets", "--need", "devid"]); assert r == 1 and "does not open" in out, out
        D.ENV = dict(env, APPLE_DIST_P12_BASE64=env["APPLE_DEVID_P12_BASE64"], APPLE_DIST_P12_PASSWORD=env["APPLE_DEVID_P12_PASSWORD"])
        r, out, _ = go(["secrets", "--need", "dist"]); assert r == 1 and "not a Apple Distribution certificate" in out, out
        D.ENV = {}; r, out, _ = go(["secrets", "--need", "asc"]); assert r == 2 and "ASC_KEY_P8_BASE64" in out, out
        D.ENV = dict(env, ASC_KEY_ID="bad id"); r, out, _ = go(["secrets", "--need", "asc"]); assert r == 1 and "key id" in out, out
        D.ENV = dict(env)

        app = P("A.app"); os.makedirs(app + "/Contents/MacOS"); open(app + "/Contents/MacOS/A", "w").write("x"); os.chmod(app + "/Contents/MacOS/A", 0o755)
        import plistlib; plistlib.dump({"CFBundleExecutable": "A", "CFBundleIdentifier": "x.y", "CFBundlePackageType": "APPL"}, open(app + "/Contents/Info.plist", "wb"))

        # 2. sign: dry-run uses the throwaway identity and no timestamp; real uses the env identity and Apple's timestamp server
        r, out, calls = go(["sign", "--path", app]); sg = [c for c in calls if c[0] == "sign"]
        assert r == 0 and len(sg) == 1 and "--timestamp-url" in sg[0] and "runtime" in sg[0] and "--for-notarization" not in sg[0] and "--certificate-der-file" in sg[0], (out, calls)
        import owner_notarise; keep = owner_notarise.check_signed; owner_notarise.check_signed = lambda *a: None
        try: r, out, calls = go(["sign", "--mode", "real", "--path", app, "--entitlements", "=" + P("e.plist")])
        finally: owner_notarise.check_signed = keep
        sg = [c for c in calls if c[0] == "sign"]; assert r == 0 and "--timestamp-url" not in sg[0] and "--for-notarization" in sg[0] and sg[0][sg[0].index("-e") + 1] == P("e.plist") and "--exclude" not in sg[0], calls
        r, out, calls = go(["sign", "--mode", "validate", "--path", app]); assert r == 0 and not [c for c in calls if c[0] == "sign"], calls

        # 3. notarise real: accepted (log read, ids redacted), invalid (issues shown, exit 1); validate: one read-only GET; dry-run: fails offline
        z = P("A.zip"); D.make_zip(app, z)
        r, out, calls = go(["notarise", "--mode", "real", "--path", z]); assert r == 0 and [c[0] for c in calls] == ["notary-submit", "notary-log"] and "Accepted" in out and "11111111" not in out, (out, calls)
        r, out, calls = go(["notarise", "--mode", "real", "--path", z, "--staple"], status="Invalid"); assert r == 1 and "--staple" in calls[0] and "not signed with a valid Developer ID" in out, out
        seen = []
        def tr(method, url, h, body):
            seen.append((method, url.split("?")[0])); assert h["Authorization"].startswith("Bearer ")
            if url.startswith(D.NOTARY): return 200, json.dumps({"data": [{"id": "s1"}]}).encode()
            if "/apps?" in url: return 200, json.dumps({"data": [{"id": "A1", "attributes": {"bundleId": "dev.inix.throwaway"}}]}).encode()
            return 500, b"{}"
        r, out, calls = go(["notarise", "--mode", "validate", "--path", z], transport=tr); assert r == 0 and calls == [] and seen == [("GET", D.NOTARY + "/submissions")] and "1 listed" in out, out
        r, out, calls = go(["notarise", "--path", z])
        assert r == 0 and "not submitted" in out and (calls == [] or calls[0][0] == "notary-submit"), (out, calls)

        # 4. staple: real ok with a ticket, fails without; dry-run never succeeds online
        r, out, _ = go(["staple", "--mode", "real", "--path", app], ticket=True); assert r == 0 and "ticket stapled" in out
        r, out, _ = go(["staple", "--mode", "real", "--path", app]); assert r == 1

        # 5. upload: validate is GET only and needs exactly one record; real goes through owner_upload's flow to VALID
        os.makedirs(P("up/ios"))
        with zipfile.ZipFile(P("up/ios/a.ipa"), "w") as z: z.writestr("Payload/A.app/Info.plist", plistlib.dumps({"CFBundleIdentifier": "dev.inix.throwaway"}))
        json.dump([{"platform": "IOS", "file": "ios/a.ipa", "version": "1.0", "build": "7"}], open(P("up/manifest.json"), "w"))
        seen.clear(); r, out, _ = go(["upload", "--mode", "validate", "--manifest", P("up"), "--bundle-id", "dev.inix.throwaway"], transport=tr)
        assert r == 0 and all(m == "GET" for m, _ in seen) and "nothing sent" in out, (out, seen)
        r, out, _ = go(["upload", "--mode", "validate", "--manifest", P("up"), "--bundle-id", "other.id"], transport=tr); assert r == 1 and "0 app records" in out, out
        c = D.EnvClient(D.Keys(kd).__enter__(), True, tr)
        try: c.req("POST", "/buildUploads", {}); raise AssertionError("read-only client sent a POST")
        except D.Fail as e: assert "refused POST" in str(e)
        finally: shutil.rmtree(c.keyfile.rsplit("/", 1)[0], ignore_errors=True)
        ups = []
        def tr2(method, url, h, body):
            path = url.split("/v1", 1)[1]
            if path.startswith("/apps?"): return tr(method, url, h, body)
            if path.startswith("/apps/A1/buildUploads"): return 200, json.dumps({"data": ups}).encode()
            if method == "POST" and path == "/buildUploads": ups.append({"id": "U1", "attributes": {"cfBundleVersion": "7", "cfBundleShortVersionString": "1.0", "platform": "IOS"}}); return 201, json.dumps({"data": ups[-1]}).encode()
            if method == "POST": return 201, json.dumps({"data": {"id": "F1", "attributes": {"uploadOperations": [{"url": "https://x/1", "offset": 0, "length": 10, "requestHeaders": []}]}}}).encode()
            if method == "PATCH": return 200, b"{}"
            if path.startswith("/buildUploads/"): return 200, json.dumps({"data": {"attributes": {"state": {"state": "COMPLETE"}}}}).encode()
            if path.startswith("/builds?"): return 200, json.dumps({"data": [{"attributes": {"processingState": "VALID"}}]}).encode()
            return 500, b"{}"
        sent = []
        r, out, _ = go(["upload", "--mode", "real", "--manifest", P("up"), "--bundle-id", "dev.inix.throwaway", "--interval", "0"], transport=tr2, put=lambda u, h, b: (sent.append(len(b)), 200)[1], sleep=lambda s: None)
        assert r == 0 and sent == [10] and json.load(open(P("up/results.json")))[0]["processing_state"] == "VALID", out
        r, out, _ = go(["upload", "--mode", "dry-run", "--manifest", P("up"), "--bundle-id", "x"]); assert r == 0 and "nothing sent" in out

        # 6. export: dry-run reads no secret; validate decodes the distribution identity and the profiles
        D.ENV = {}; r, out, _ = go(["export", "-archivePath", "A.xcarchive", "-exportPath", "o", "-exportOptionsPlist", "x.plist"]); assert r == 0 and "--identity <p12>=<pw>" in out, out
        D.ENV = dict(env); r, out, _ = go(["export", "--mode", "validate", "-archivePath", "A.xcarchive", "-exportPath", "o", "-exportOptionsPlist", "x.plist"]); assert r == 0 and "2 profile(s)" in out, out

        # 7. hdiutil verify: the committed synthetic HFS+ dmg passes; one flipped byte in its data fork fails
        dm = os.path.join(REPO, "scripts/distribute/fixtures/applink756.dmg"); assert D.udif_verify(dm).startswith("pass"), D.udif_verify(dm)
        bad = P("bad.dmg"); b = bytearray(open(dm, "rb").read()); b[100] ^= 0xFF; open(bad, "wb").write(b)
        try: D.udif_verify(bad); raise AssertionError("a corrupted dmg verified")
        except (D.Fail, Exception) as e: assert not isinstance(e, AssertionError), e

        # 8. release-macos dry-run end to end (fake dmg builder copies the committed dmg); validate checks the identity and the notary credentials only
        mk = lambda a, out, tools, vol, link=False, layout=None: shutil.copy(dm, out)
        r, out, calls = go(["release-macos", "--app", app, "--name", "A", "--out", P("rel")], mkdmg=mk); res = json.load(open(P("rel/results.json")))
        names = [c[0] for c in calls]; assert names.count("sign") == 2 and "staple" not in names and os.path.exists(P("rel/A.zip")) and os.path.exists(P("rel/A.dmg")), (out, names)
        assert [s.get("artefact") for s in res["steps"] if "artefact" in s] == ["A.app", "A.zip", "A.dmg"] and "hdiutil=pass" in out, out
        # 8b. real: staple the app strictly before building the dmg (so the dragged .app carries its ticket) and re-zip the stapled app
        dmg_seen = []
        def mk_rec(a, out, tools, vol, link=False, layout=None):
            seen_calls = [c[0] for c in json.load(open(state))["calls"]]
            ticket_p = os.path.join(a, "Contents", "CodeResources")
            dmg_seen.append((list(seen_calls), os.path.isfile(ticket_p), open(ticket_p).read() if os.path.isfile(ticket_p) else None))
            shutil.copy(dm, out)
        keep = owner_notarise.check_signed; owner_notarise.check_signed = lambda *a: None
        try:
            r, out, calls = go(["release-macos", "--mode", "real", "--app", app, "--name", "A", "--out", P("rel3")], ticket=True, mkdmg=mk_rec, transport=tr)
            names = [c[0] for c in calls]
            assert "staple" in names and "re-zipped the stapled app" in out and any(n.endswith(".app/Contents/CodeResources") for n in zipfile.ZipFile(P("rel3/A.zip")).namelist()), (out, names)
            assert len(dmg_seen) == 1 and "staple" in dmg_seen[0][0] and dmg_seen[0][1] and dmg_seen[0][2] == "ticket", ("dmg built before app was stapled", dmg_seen)
            # 8c. fail-closed: if stapling the app fails, release-macos returns 1 and never builds the dmg
            dmg_seen.clear()
            r, out, calls = go(["release-macos", "--mode", "real", "--app", app, "--name", "A", "--out", P("rel3_fail_staple")], ticket=False, mkdmg=mk_rec, transport=tr)
            assert r == 1 and "staple" in [c[0] for c in calls] and dmg_seen == [] and not os.path.exists(P("rel3_fail_staple/A.dmg")), (r, out, calls, dmg_seen)
            # 8d. fail-closed: if zip notarisation fails, release-macos returns 1 before stapling or building the dmg
            dmg_seen.clear()
            r, out, calls = go(["release-macos", "--mode", "real", "--app", app, "--name", "A", "--out", P("rel3_fail_zip")], status="Invalid", ticket=True, mkdmg=mk_rec, transport=tr)
            assert r == 1 and "staple" not in [c[0] for c in calls] and dmg_seen == [] and not os.path.exists(P("rel3_fail_zip/A.dmg")), (r, out, calls, dmg_seen)
        finally: owner_notarise.check_signed = keep
        seen.clear(); r, out, calls = go(["release-macos", "--mode", "validate", "--app", app, "--name", "A", "--out", P("rel2")], transport=tr); assert r == 0 and calls == [] and seen == [("GET", D.NOTARY + "/submissions")], out

        src = open(os.path.join(REPO, "scripts/hfsdmg/run.py")).read(); assert all(u in src and h in src for u, h in D.HFS_SRC.values()), "HFS_SRC differs from hfsdmg/run.py"
        # 9b. batch: lines run in order with the batch mode unless a line names its own; a failing line stops the rest; unknown steps refused
        bf = P("steps.txt"); open(bf, "w").write(f"# comment\nzip --app {app} --out {P('b.zip')}\nunzip --path {P('b.zip')} --out {P('bx')}\nstaple --mode real --path {P('bx/A.app')}\nzip --app {app} --out {P('never.zip')}\n")
        r, out, calls = go(["batch", "--file", bf, "--mode", "validate"]); assert r == 1 and os.path.isdir(P("bx/A.app")) and not os.path.exists(P("never.zip")) and "stopped at step 3" in out and calls == [["staple", P("bx/A.app")]], (out, calls)
        open(bf, "w").write("zip --app x --out y; rm -rf /\n"); r, out, _ = go(["batch", "--file", bf]); assert r != 0 and not os.path.exists("y;"), out
        open(bf, "w").write("sh -c true\n"); r, out, _ = go(["batch", "--file", bf]); assert r == 2 and "unknown step" in out, out
        # 9c. fixture-app: clean-room arm64 macOS .app bundle with minimal Mach-O, usable by release-macos dry-run in batch
        fapp = P("fx/CatalystLab.app")
        r, out, _ = go(["fixture-app", "--out", fapp, "--name", "CatalystLab", "--bundle-id", "dev.inix.catalystlab"])
        assert r == 0 and os.path.isfile(fapp + "/Contents/Info.plist") and open(fapp + "/Contents/MacOS/CatalystLab", "rb").read(4) == struct.pack("<I", 0xfeedfacf), out
        assert plistlib.load(open(fapp + "/Contents/Info.plist", "rb"))["CFBundleIdentifier"] == "dev.inix.catalystlab"
        r, out, _ = go(["fixture-app", "--out", P("bad_no_ext")]); assert r == 2, out
        for bad_out in (P(".app"), ".app", P("..app"), P("...app")):
            r, out, _ = go(["fixture-app", "--out", bad_out]); assert r == 2, (bad_out, r, out)
        for bad_name in ("../../../escaped_bin", "/abs", "a/b", "a\\b", ".", "..", "", "   ", "bad\nname", "bad\x00name"):
            r, out, _ = go(["fixture-app", "--out", P("fx_bad/Good.app"), "--name", bad_name]); assert r == 2, (bad_name, r, out)
        assert not os.path.exists(P("escaped_bin"))
        for bad_bid in ("", "bad id", "dev/inix", "dev..inix", "dev.inix.", ".dev.inix", "-dev.inix", "dev.inix\n", "dev.inix\x00app", "dev.inix\tapp"):
            r, out, _ = go(["fixture-app", "--out", P("fx_bad/Good.app"), "--bundle-id=" + bad_bid]); assert r == 2, (bad_bid, r, out)
        open(bf, "w").write(f"fixture-app --out {P('fx2/CatalystLab.app')} --name CatalystLab --bundle-id dev.inix.catalystlab\nrelease-macos --app {P('fx2/CatalystLab.app')} --name CatalystLab --out {P('rel_fx')}\n")
        r, out, calls = go(["batch", "--file", bf, "--mode", "dry-run"], mkdmg=mk)
        assert r == 0 and os.path.exists(P("rel_fx/CatalystLab.dmg")) and "2 step(s) passed" in out, (r, out)
        # 10. symlinks (10.INIX-756): links leave the staging tree for `hfsplus symlink`; the committed fixture (made by `dist.py dmg --applications-link`
        # from A.app below) holds /Applications -> /Applications and the framework links, read back as attach726.py attaches it
        t = P("links"); fw = os.path.join(t, "A.app/Contents/Frameworks/F.framework"); os.makedirs(fw + "/Versions/A"); os.makedirs(P("links/A.app/Contents/MacOS"))
        open(fw + "/Versions/A/F", "w").write("lib\n"); open(P("links/A.app/Contents/MacOS/A"), "w").write("hi\n"); os.chmod(P("links/A.app/Contents/MacOS/A"), 0o755)
        os.symlink("A", fw + "/Versions/Current"); os.symlink("Versions/Current/F", fw + "/F"); os.symlink("nowhere", P("links/A.app/Contents/dangling"))
        want = [("/A.app/Contents/Frameworks/F.framework/F", "Versions/Current/F"), ("/A.app/Contents/Frameworks/F.framework/Versions/Current", "A"), ("/A.app/Contents/dangling", "nowhere")]
        src = P("links-src"); shutil.copytree(t, src, symlinks=True)
        assert D.dmg_links(t) == want and not any(os.path.islink(os.path.join(r, n)) for r, ds, fs in os.walk(t) for n in ds + fs), D.dmg_links(t)
        os.symlink("/Applicatiøns", P("links/bad"))
        try: D.dmg_links(t); raise AssertionError("a non-ASCII link target was accepted")
        except D.Fail: os.unlink(P("links/bad"))
        fx = os.path.join(HERE, "fixtures/applink756.dmg"); assert D.dmg_root_links(fx) == {"Applications": "/Applications"}, D.dmg_root_links(fx)
        r, out, _ = go(["verify", "--path", fx, "--link", "Applications=/Applications"]); assert r == 0 and "link Applications->/Applications" in out, out
        r, out, _ = go(["verify", "--path", dm, "--link", "MissingLink=/Applications"]); assert r == 1 and "link MissingLink->missing" in out, out
        r, out, _ = go(["verify", "--path", fx, "--link", "Applications"]); assert r == 2, out
        import dmg_read
        def read(img, dest):
            dmg_read.extract_apps(img, dest)
            return sorted(("/" + os.path.relpath(os.path.join(r, n), dest), os.readlink(os.path.join(r, n))) for r, ds, fs in os.walk(dest) for n in ds + fs if os.path.islink(os.path.join(r, n)))
        got = read(fx, P("fx")); assert got == sorted(want + [("/Applications", "/Applications")]), got
        assert open(P("fx/A.app/Contents/Frameworks/F.framework/F")).read() == "lib\n" and os.access(P("fx/A.app/Contents/MacOS/A"), os.X_OK)
        if os.environ.get("INIX_HFS_TOOLS"):  # the writer itself, with libdmg-hfsplus built by `dist.py hfs-tools`
            D.build_dmg(os.path.join(src, "A.app"), P("new.dmg"), os.environ["INIX_HFS_TOOLS"], "A", True); assert read(P("new.dmg"), P("new")) == got
            shutil.copytree(os.path.join(src, "A.app"), P("Applications"), symlinks=True)
            try: D.build_dmg(P("Applications"), P("dup.dmg"), os.environ["INIX_HFS_TOOLS"], "A", True); raise AssertionError("two /Applications entries")
            except D.Fail as e: assert "already" in str(e), e
            print("self-test dist.py: writer round trip with INIX_HFS_TOOLS ok")

        # 11. Finder layout (10.INIX-796): dsstore writer and reader, alias record, layout options, the committed fixture, the writer with INIX_HFS_TOOLS
        import dsstore, plistlib
        fxd = os.path.join(HERE, "fixtures/layout796"); conf = os.path.join(fxd, "tauri.conf.json"); l796 = os.path.join(HERE, "fixtures/layout796.dmg")
        bgp = open(os.path.join(fxd, "dmg-background.png"), "rb").read(); assert png(660, 400, bg_pixel) == png(660, 400, bg_pixel) and png_raw(png(660, 400, bg_pixel)) == png_raw(bgp), "dmg-background.png differs"
        assert bgp[:8] == b"\x89PNG\r\n\x1a\n" and png_raw(bgp)[:2] == (660, 400)
        ls = {"window": (660, 400), "window_pos": (10, 60), "app": (180, 190), "applications": (480, 190), "icon_size": 128, "text_size": 16}
        bgd = {"name": "dmg-background.png", "cnid": 20, "date": 3000000000, "folder_cnid": 19}; recs = dsstore.layout_records("LayoutDemo", 3000000001, "LayoutDemo.app", ls, bgd)
        blob = dsstore.write(recs); assert dsstore.read(blob) == dsstore.order(recs) and len(blob) == 4 + 8192 and dsstore.read(dsstore.write(recs[::-1])) == dsstore.order(recs)
        bd = dsstore.buddy(blob); assert dsstore.tiles(bd) and bd["blocks"] == [(2048, 2048), (32, 32), (4096, 4096)] and bd["toc"] == {"DSDB": 1} and len(bd["free"]) == 32
        assert blob[:36] == struct.pack(">I4sIII", 1, b"Bud1", 2048, 2048, 2048) + b"\x00\x00\x10\x0c\x00\x00\x00\x87\x00\x00\x20\x0b\x00\x00\x00\x00" and blob[4 + 4096 + 8:4 + 4096 + 12] == struct.pack(">I", 1)
        assert struct.unpack_from(">5I", blob, 4 + 32) == (2, 0, len(recs), 1, 4096)
        bad = dict(bd, free=[list(f) for f in bd["free"]]); bad["free"][13] = []
        try: dsstore.tiles(bad); raise AssertionError("a gap in the tiling passed")
        except ValueError: pass
        try: dsstore.write([("f%d" % i, b"Iloc", b"blob", b"x" * 16) for i in range(200)]); raise AssertionError("an oversize record list was written")
        except ValueError: pass
        for badf in (blob[:100], blob[:4 + 4096 + 20], b"\0\0\0\1Bud2" + blob[8:], b""):
            try: dsstore.read(badf); raise AssertionError("a damaged .DS_Store was read")
            except ValueError: pass
        al = dsstore.alias("Disp:lay", 3000000001, "dmg-background.png", 20, 3000000000, ".background", 19); pa = dsstore.parse_alias(al)
        assert (pa["version"], pa["kind"], pa["volname"], pa["vol_date"], pa["fs"], pa["folder_cnid"], pa["name"], pa["cnid"], pa["date"], pa["folder"], pa["carbon_path"], pa["posix_path"], pa["mount"]) == (
            2, 0, "Disp/lay", 3000000001, b"H+", 19, "dmg-background.png", 20, 3000000000, ".background", "Disp/lay:.background:dmg-background.png", "/.background/dmg-background.png", "/Volumes/Disp/lay"), pa
        assert struct.unpack(">Q", pa["tags"][16])[0] >> 16 == 3000000001 and struct.unpack(">I", pa["tags"][1])[0] == 19 and pa["tags"][15] == b"\x00\x08" + "Disp:lay".encode("utf-16-be")
        assert struct.calcsize(dsstore.FIXED) + 8 == 150 and struct.unpack_from(">H", al, 4)[0] == len(al) and al[-4:] == b"\xff\xff\x00\x00"
        try: dsstore.parse_alias(al + b"\0"); raise AssertionError("a wrong alias length was read")
        except ValueError: pass
        P_ = lambda *x: D.parser().parse_args(["verify", "--path", "x"] + list(x))
        lay = D.layout_from(P_("--tauri-conf", conf)); assert (lay["window"], lay["window_pos"], lay["app"], lay["applications"], lay["icon_size"], lay["background"]) == ((660, 400), (10, 60), (180, 190), (480, 190), 128, os.path.join(fxd, "dmg-background.png")), lay
        lay = D.layout_from(P_("--tauri-conf", conf, "--app-position", "1,2")); assert lay["app"] == (1, 2) and lay["applications"] == (480, 190)
        lay = D.layout_from(P_("--window-size", "700x500")); assert lay == {"background": None, "window": (700, 500), "window_pos": (10, 60), "app": (180, 170), "applications": (480, 170), "icon_size": 128, "text_size": 16}, lay
        assert D.layout_from(P_()) is None
        json.dump({"bundle": {"macOS": {}}}, open(P("nodmg.json"), "w")); json.dump({"bundle": {"macOS": {"dmg": {"background": "none.png"}}}}, open(P("nobg.json"), "w"))
        for opts in (["--window-size", "7x"], ["--app-position", "1;2"], ["--icon-size", "0"], ["--background", P("none.png")], ["--tauri-conf", P("nodmg.json")], ["--tauri-conf", P("nobg.json")], ["--tauri-conf", P("absent.json")]):
            r, out, _ = go(["verify", "--path", fx] + opts); assert r == 2 and "verify: FAIL" in out, (opts, r, out)
        r, out, _ = go(["verify", "--path", l796, "--tauri-conf", conf]); assert r == 0 and "layout=pass" in out, out
        r, out, _ = go(["verify", "--path", l796, "--tauri-conf", conf, "--app-position", "181,190"]); assert r == 1 and "layout=fail(icons)" in out, out
        r, out, _ = go(["verify", "--path", l796, "--tauri-conf", conf, "--window-size", "661x400"]); assert r == 1 and "layout=fail(window)" in out, out
        r, out, _ = go(["verify", "--path", fx, "--tauri-conf", conf]); assert r == 1 and "layout=fail(ds_store" in out, out
        r, out, _ = go(["verify", "--path", app, "--tauri-conf", conf]); assert r == 2, out
        wd = P("l796x"); vol = dmg_read.hfs_partition(l796); dmg_read.extract_volume(vol, wd); cat = dmg_read.catalog(vol)[1]; ds = {(n, c): (t, v) for n, c, t, v in dsstore.read(open(wd + "/.DS_Store", "rb").read())}
        assert plistlib.loads(ds[(".", b"bwsp")][1])["WindowBounds"] == "{{10, 60}, {660, 400}}" and ds[(".", b"vstl")] == (b"type", b"icnv")
        assert struct.unpack(">IIII", ds[("LayoutDemo.app", b"Iloc")][1]) == (180, 190, 0xFFFFFFFF, 0xFFFF0000) and struct.unpack(">IIII", ds[("Applications", b"Iloc")][1]) == (480, 190, 0xFFFFFFFF, 0xFFFF0000)
        pa = dsstore.parse_alias(plistlib.loads(ds[(".", b"icvp")][1])["backgroundImageAlias"]); ids = {(p, n): struct.unpack_from(">I", r, 8)[0] for p, n, r in cat if struct.unpack_from(">h", r, 0)[0] in (1, 2)}
        assert pa["folder_cnid"] == ids[(2, ".background")] and pa["cnid"] == ids[(pa["folder_cnid"], "dmg-background.png")] and pa["volname"] == "LayoutDemo" == next(n for p, n, r in cat if p == 1 and struct.unpack_from(">h", r, 0)[0] == 1), pa
        assert open(wd + "/.background/dmg-background.png", "rb").read() == bgp
        if os.environ.get("INIX_HFS_TOOLS"):
            tools = os.environ["INIX_HFS_TOOLS"]; a796 = make_app(P("mk796")); lay = D.layout_from(P_("--tauri-conf", conf))
            D.build_dmg(a796, P("l796.dmg"), tools, "LayoutDemo", False, lay); r, out, _ = go(["verify", "--path", P("l796.dmg"), "--tauri-conf", conf]); assert r == 0 and "layout=pass" in out, out
            D.build_dmg(a796, P("nolayout.dmg"), tools, "LayoutDemo"); dmg_read.extract_volume(dmg_read.hfs_partition(P("nolayout.dmg")), P("nolayout")); assert os.listdir(P("nolayout")) == ["LayoutDemo.app"], os.listdir(P("nolayout"))
            r, out, _ = go(["release-macos", "--app", a796, "--name", "LayoutDemo", "--out", P("rel796"), "--hfs-tools", tools, "--tauri-conf", conf]); assert r == 0 and "layout=pass" in out and "link Applications->/Applications" in out, out
            shutil.copytree(a796, P(".background"), symlinks=True)
            try: D.build_dmg(P(".background"), P("bgdup.dmg"), tools, "A", False, lay); raise AssertionError("an app tree named .background was accepted with a layout")
            except D.Fail as e: assert ".background" in str(e), e
            print("self-test dist.py: Finder layout writer, verify and release-macos with INIX_HFS_TOOLS ok")

        # 12. Custom volume icon (--volume-icon) and Retina 2x background (--background-2x)
        import retina_tiff
        def png_rgba(w, h, pixel_fn, flt=0):
            ck = lambda t, b: struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b))
            rows = []
            prev = bytes(w * 4)
            for y in range(h):
                cur = bytes(c for x in range(w) for c in pixel_fn(x, y))
                if flt == 0: enc = cur
                elif flt == 1: enc = bytes((cur[i] - (cur[i - 4] if i >= 4 else 0)) & 255 for i in range(len(cur)))
                elif flt == 2: enc = bytes((cur[i] - prev[i]) & 255 for i in range(len(cur)))
                elif flt == 3: enc = bytes((cur[i] - (((cur[i - 4] if i >= 4 else 0) + prev[i]) >> 1)) & 255 for i in range(len(cur)))
                elif flt == 4:
                    def paeth(a, b, c):
                        pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                        return a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                    enc = bytes((cur[i] - paeth(cur[i - 4] if i >= 4 else 0, prev[i], prev[i - 4] if i >= 4 else 0)) & 255 for i in range(len(cur)))
                rows.append(bytes((flt,)) + enc); prev = cur
            return b"\x89PNG\r\n\x1a\n" + ck(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + ck(b"IDAT", zlib.compress(b"".join(rows), 6)) + ck(b"IEND", b"")

        # 12a. PNG decoder across all 5 filters + RGB/RGBA + Retina multi-page TIFF round trip
        for flt in range(5):
            raw_rgba = png_rgba(12, 8, lambda x, y: ((x * 19) & 255, (y * 31) & 255, (x + y * 7) & 255, 200), flt=flt)
            w0, h0, spp0, px0 = retina_tiff.decode_png(raw_rgba)
            assert (w0, h0, spp0) == (12, 8, 4) and len(px0) == 12 * 8 * 4
            assert px0[:4] == bytes((0, 0, 0, 200)) and px0[4:8] == bytes((19, 0, 1, 200))
        bg1x_path, bg2x_path = P("bg.png"), P("bg@2x.png")
        bg1x_bytes = png(32, 20, lambda x, y: ((x * 7) & 255, (y * 11) & 255, 90))
        bg2x_bytes = png_rgba(64, 40, lambda x, y: ((x * 3) & 255, (y * 5) & 255, 180, 240), flt=4)
        open(bg1x_path, "wb").write(bg1x_bytes); open(bg2x_path, "wb").write(bg2x_bytes)
        tiff_bytes = retina_tiff.combine_pngs(bg1x_path, bg2x_path)
        pages = retina_tiff.parse_tiff(tiff_bytes)
        assert len(pages) == 2
        assert (pages[0][256], pages[0][257], pages[0][277], pages[0][282], pages[0][283], pages[0][296]) == (32, 20, 3, (72, 1), (72, 1), 2), pages[0]
        assert (pages[1][256], pages[1][257], pages[1][277], pages[1][282], pages[1][283], pages[1][296], pages[1][338]) == (64, 40, 4, (144, 1), (144, 1), 2, 2), pages[1]
        assert retina_tiff.read_page_pixels(tiff_bytes, pages[0]) == retina_tiff.decode_png(bg1x_bytes)[3]
        assert retina_tiff.read_page_pixels(tiff_bytes, pages[1]) == retina_tiff.decode_png(bg2x_bytes)[3]
        bad2x_path = P("bad2x.png"); open(bad2x_path, "wb").write(png(50, 40, lambda x, y: (1, 2, 3)))
        try: retina_tiff.combine_pngs(bg1x_path, bad2x_path); raise AssertionError("mismatched 2x dimensions accepted")
        except ValueError as e: assert "must be 2x" in str(e), e

        # 12b. CLI option validation for --background-2x and --volume-icon
        icns_path = P("VolumeIcon.icns")
        icns_payload = b"icns" + struct.pack(">I", 24) + b"ic07" + struct.pack(">I", 16) + b"\x89PNG\r\n\x1a\n"
        open(icns_path, "wb").write(icns_payload)
        lay2x = D.layout_from(P_("--background", bg1x_path, "--background-2x", bg2x_path))
        assert lay2x["background"] == bg1x_path and lay2x["background_2x"] == bg2x_path, lay2x
        for opts in (["--background-2x", bg2x_path], ["--background", bg1x_path, "--background-2x", P("none.png")], ["--volume-icon", P("none.icns")]):
            r, out, _ = go(["verify", "--path", l796] + opts); assert r == 2 and "verify: FAIL" in out, (opts, r, out)
        r, out, _ = go(["verify", "--path", app, "--volume-icon", icns_path]); assert r == 2, out
        r, out, _ = go(["verify", "--path", l796, "--volume-icon", icns_path]); assert r == 1 and "volume_icon=fail" in out, out

        # 12c. Full HFS+ writer round trip for --volume-icon and --background-2x with INIX_HFS_TOOLS
        if os.environ.get("INIX_HFS_TOOLS"):
            tools = os.environ["INIX_HFS_TOOLS"]; a_ret = make_app(P("mkret"))
            dmg_ret = P("retina_icon.dmg")
            r, out, _ = go(["dmg", "--app", a_ret, "--out", dmg_ret, "--hfs-tools", tools, "--volname", "RetinaVol",
                            "--background", bg1x_path, "--background-2x", bg2x_path, "--volume-icon", icns_path])
            assert r == 0 and "volume icon" in out, out
            r, out, _ = go(["verify", "--path", dmg_ret, "--background", bg1x_path, "--background-2x", bg2x_path, "--volume-icon", icns_path])
            assert r == 0 and "layout=pass" in out and "volume_icon=pass" in out, out
            # Inspect raw HFS+ catalog and extracted files directly
            vol_ret = dmg_read.hfs_partition(dmg_ret); ex_ret = P("ex_ret"); dmg_read.extract_volume(vol_ret, ex_ret)
            cat_ret = dmg_read.catalog(vol_ret)[1]
            root_rec = [rec for p_id, _nm, rec in cat_ret if p_id == 1 and struct.unpack_from(">h", rec, 0)[0] == 1 and struct.unpack_from(">I", rec, 8)[0] == 2]
            assert len(root_rec) == 1 and (struct.unpack_from(">H", root_rec[0], 56)[0] & 0x0400) == 0x0400, "kHasCustomIcon flag not set on root folder"
            assert open(os.path.join(ex_ret, ".VolumeIcon.icns"), "rb").read() == icns_payload
            embedded_tiff = open(os.path.join(ex_ret, ".background", "bg.tiff"), "rb").read()
            epages = retina_tiff.parse_tiff(embedded_tiff)
            assert len(epages) == 2 and epages[0][282] == (72, 1) and epages[1][282] == (144, 1) and embedded_tiff == tiff_bytes
            ds_ret = {(n, c): v for n, c, _t, v in dsstore.read(open(os.path.join(ex_ret, ".DS_Store"), "rb").read())}
            al_ret = dsstore.parse_alias(plistlib.loads(ds_ret[(".", b"icvp")])["backgroundImageAlias"])
            assert al_ret["name"] == "bg.tiff" and al_ret["posix_path"] == "/.background/bg.tiff", al_ret
            # Wrong icon or wrong 2x image must fail verify
            other_icns = P("other.icns"); open(other_icns, "wb").write(icns_payload + b"\x00")
            r, out, _ = go(["verify", "--path", dmg_ret, "--volume-icon", other_icns]); assert r == 1 and "volume_icon=fail" in out, out
            r, out, _ = go(["release-macos", "--app", a_ret, "--name", "RetinaApp", "--out", P("rel_ret"), "--hfs-tools", tools,
                            "--background", bg1x_path, "--background-2x", bg2x_path, "--volume-icon", icns_path])
            assert r == 0 and "layout=pass" in out and "volume_icon=pass" in out, out
            print("self-test dist.py: volume-icon and retina 2x background writer round trip with INIX_HFS_TOOLS ok")

        # 13. one app gives one file (mo-hoxru0): the zip has the bytes of ditto; pin_volume removes the clock and the build host from an HFS+ volume
        import ditto_zip, time
        fw_app = os.path.join(src, "A.app"); z1, z2 = P("d1.zip"), P("d2.zip"); r, out, _ = go(["zip", "--app", fw_app, "--out", z1]); assert r == 0 and "ditto -c -k --keepParent" in out, out
        same, note = ditto_zip.verify(z1); assert same and "3 symlinks" in note, note
        for r_, ds, fs in os.walk(fw_app):
            for n in ds + fs: os.utime(os.path.join(r_, n), (1, 1), follow_symlinks=False)
        r, out, _ = go(["zip", "--app", fw_app, "--out", z2]); assert r == 0 and open(z1, "rb").read() == open(z2, "rb").read(), "the times on disk changed the zip"
        r, out, _ = go(["unzip", "--path", z1, "--out", P("d1")]); assert r == 0 and os.readlink(P("d1/A.app/Contents/Frameworks/F.framework/F")) == "Versions/Current/F" and os.access(P("d1/A.app/Contents/MacOS/A"), os.X_OK), out
        raw = dmg_read.hfs_partition(fx); raw = raw[0:len(raw)]; hfs_date = lambda t: struct.pack(">I", t + 2082844800)
        def pinned(b, *times):
            p = P("pin.hfs"); open(p, "wb").write(b)
            for t in times: D.pin_volume(p, t)
            return open(p, "rb").read()
        one = pinned(raw, 1700000000); assert one == pinned(raw, 1600000000, 1700000000) != pinned(raw, 1600000000), "another clock changed the pinned volume"
        cat = dmg_read.catalog(one)[1]; recs = [rec for _, _, rec in cat]; assert len(recs) > 8 and all(rec[o:o + 4] in (bytes(4), hfs_date(1700000000)) for rec in recs for o in range(12, 32, 4)) and all(rec[12:16] != bytes(4) for rec in recs)
        assert one[1024:1536] == one[-1024:-512] and one[1024 + 16:1024 + 20] == hfs_date(1700000000) and one[1128:1136] not in (bytes(8), raw[1128:1136]), "volume header, its copy or the volume ID"
        nd = cat.read(cat.first * cat.node, cat.node); free = struct.unpack_from(">H", nd, cat.node - 2 * (struct.unpack_from(">H", nd, 10)[0] + 1))[0]; at = one.index(nd) + free
        dirty = bytearray(raw); dirty[at:at + 4] = b"old!"; assert one[at:at + 4] == bytes(4) and pinned(dirty, 1700000000) == one, "an old record in the free space of a node changed the pinned volume"
        dmg_read.extract_volume(one, P("pin")); assert open(P("pin/A.app/Contents/Frameworks/F.framework/F")).read() == "lib\n" and os.readlink(P("pin/Applications")) == "/Applications"
        keep_epoch = os.environ.get("SOURCE_DATE_EPOCH")
        try:
            os.environ["SOURCE_DATE_EPOCH"] = "1700000000"; r, out, _ = go(["zip", "--app", fw_app, "--out", z2]); m = ditto_zip.read(open(z2, "rb").read())[0]; assert r == 0 and {x.mtime for x in m} == {1700000000}, out
            if os.environ.get("INIX_HFS_TOOLS"):  # the same app, its files made in another order, another second
                two = P("again/A.app"); names = [os.path.relpath(os.path.join(r_, n), fw_app) for r_, ds, fs in os.walk(fw_app) for n in ds + fs]; dirs = [n for n in names if os.path.isdir(os.path.join(fw_app, n)) and not os.path.islink(os.path.join(fw_app, n))]
                for n in [""] + sorted(dirs): os.makedirs(os.path.join(two, n), exist_ok=True)
                for n in sorted(set(names) - set(dirs), reverse=True): shutil.copy(os.path.join(fw_app, n), os.path.join(two, n), follow_symlinks=False)
                lay = D.layout_from(P_("--tauri-conf", conf))
                for i, a13 in enumerate((fw_app, two)): D.build_dmg(a13, P(f"same{i}.dmg"), os.environ["INIX_HFS_TOOLS"], "Same", True, lay); time.sleep(1.1)
                assert open(P("same0.dmg"), "rb").read() == open(P("same1.dmg"), "rb").read(), "one app gave two images"
                r, out, _ = go(["verify", "--path", P("same0.dmg"), "--tauri-conf", conf]); assert r == 0 and "layout=pass" in out, out
                ids = {n: struct.unpack_from(">I", rec, 8)[0] for p, n, rec in dmg_read.catalog(dmg_read.hfs_partition(P("same0.dmg")))[1] if n in ("Frameworks", "MacOS", "dangling")}
                assert ids["Frameworks"] < ids["MacOS"], ids
                print("self-test dist.py: reproducible image with INIX_HFS_TOOLS ok")
            for bad_t in ("now", "-1", "99999999999", "5"):
                os.environ["SOURCE_DATE_EPOCH"] = bad_t; r, out, _ = go(["zip", "--app", fw_app, "--out", z2]); assert r == 2 and "SOURCE_DATE_EPOCH" in out, (bad_t, r, out)
        finally:
            os.environ.pop("SOURCE_DATE_EPOCH", None)
            if keep_epoch is not None: os.environ["SOURCE_DATE_EPOCH"] = keep_epoch

        # 14. the iPhone container of a standalone watch app (mo-4zvmmv)
        watch_container_tests(d, go)  # mo-4zvmmv
        watch_signed_real_test(d)

        # 15. Wave 4E .pkg packaging, devid_installer leaf validation, corrupt XAR & unsigned .pkg rejection (mo-jtlhfd)
        pkg_tests(d, go, D, env, app, rc_bin)

        # 9. no secret value, submission id or key directory path in any output
        text = "\n".join(logs) + open(P("rel/results.json")).read()
        for k, v in env.items():
            for piece in ([v] if len(v) < 64 else [v[20:60]]): assert piece not in text, k
        assert "11111111-2222" not in text and "inix747-" not in text.replace("inix747-selftest", "")
        print("self-test dist.py: 15 groups pass (secrets, sign, notarise, staple, upload read-only and real, export, hdiutil verify, release-macos, symlinks, Finder layout, volume icon + retina 2x, ditto bytes and pinned volumes, watch container and watch-check, pkg/devid_installer, no secrets in output)")
    finally: shutil.rmtree(d, ignore_errors=True)


def pkg_tests(d, go, D, env, app, fake):
    """Wave 4E (mo-jtlhfd): offline tests for .pkg build, devid_installer leaf check, corrupt XAR, and unsigned .pkg rejection."""
    import fake_apple
    P = lambda *n: os.path.join(d, *n)
    # 1. devid_installer secret shape check & wrong-type cert rejection (Developer ID Application rejected as Installer)
    ca = fake_apple.FakeAppleService(P("pkg-ca"))
    os.makedirs(P("pkg-ca-app"), exist_ok=True)
    os.makedirs(P("pkg-ca-inst"), exist_ok=True)
    app_id = D.MD.dev_id(ca, P("pkg-ca-app"), "application")
    inst_id = D.MD.dev_id(ca, P("pkg-ca-inst"), "installer")
    old_env = dict(D.ENV)
    try:
        bad_env = {**env,
                   "APPLE_DEVID_INSTALLER_P12_BASE64": base64.b64encode(open(app_id["p12"], "rb").read()).decode(),
                   "APPLE_DEVID_INSTALLER_P12_PASSWORD": open(app_id["pw"]).read().strip()}
        D.ENV = bad_env
        r, out, _ = go(["secrets", "--need", "devid_installer", "--mode", "validate"])
        assert r == 1 and "Developer ID Installer" in out, (r, out)

        good_env = {**env,
                    "APPLE_DEVID_INSTALLER_P12_BASE64": base64.b64encode(open(inst_id["p12"], "rb").read()).decode(),
                    "APPLE_DEVID_INSTALLER_P12_PASSWORD": open(inst_id["pw"]).read().strip()}
        D.ENV = good_env
        r, out, _ = go(["secrets", "--need", "devid_installer", "--mode", "validate"])
        assert r == 0, (r, out)

        # 2. Build unsigned .pkg in dry-run mode and verify XAR ok, pkg_signed=False
        pkg_app = make_app(P("pkg-src"))
        info_path = os.path.join(pkg_app, "Contents", "Info.plist")
        info = plistlib.load(open(info_path, "rb"))
        info["CFBundleShortVersionString"] = "1.2.3"
        info["CFBundleVersion"] = "1"
        plistlib.dump(info, open(info_path, "wb"))
        pkg_unsigned = P("unsigned.pkg")
        r, out, _ = go(["pkg", "--mode", "dry-run", "--app", pkg_app, "--out", pkg_unsigned, "--version", "1.2.3"])
        assert r == 0 and os.path.isfile(pkg_unsigned), (r, out)
        r, out, _ = go(["verify", "--path", pkg_unsigned])
        assert r == 0, (r, out)
        # verify --expect pass must reject unsigned .pkg
        r, out, _ = go(["verify", "--path", pkg_unsigned, "--expect", "pass"])
        assert r == 1, (r, out)

        # 3. Refuse unsigned .pkg in real mode
        r, out, _ = go(["pkg", "--mode", "real", "--app", pkg_app, "--out", P("real-unsigned.pkg")])
        assert r == 2 and "unsigned" in out, (r, out)

        # 4. Reject corrupt/non-XAR .pkg in verify and do_sign_pkg
        corrupt = P("corrupt.pkg")
        open(corrupt, "wb").write(b"not-a-xar-archive")
        r, out, _ = go(["verify", "--path", corrupt])
        assert r == 1, (r, out)
        with D.Keys(P("pkg-keys")) as keys:
            class _Args:
                mode = "dry-run"
                rcodesign = fake
            try:
                D.do_sign_pkg(_Args(), keys, corrupt)
                raise AssertionError("corrupt XAR was accepted by do_sign_pkg")
            except D.Fail as e:
                assert "non-XAR" in str(e) or "corrupt" in str(e), str(e)
    finally:
        D.ENV = old_env


if __name__ == "__main__": main()
