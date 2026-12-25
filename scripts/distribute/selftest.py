#!/usr/bin/env python3
"""10.INIX-747 self-test of dist.py: fake rcodesign, fake App Store Connect transport, throwaway certificates and keys. No network, no real secret.

  python3 -I scripts/distribute/selftest.py      (also: dist.py --self-test)
"""
import base64, contextlib, io, json, os, plistlib, shutil, stat, struct, subprocess, sys, tempfile, zlib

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
        os.makedirs(P("up/ios")); open(P("up/ios/a.ipa"), "wb").write(b"i" * 10); json.dump([{"platform": "IOS", "file": "ios/a.ipa", "version": "1.0", "build": "7"}], open(P("up/manifest.json"), "w"))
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
        # 8b. real: the shipped zip holds the stapled app (re-zipped after the staple), not the pre-staple bytes sent to the notary service
        keep = owner_notarise.check_signed; owner_notarise.check_signed = lambda *a: None
        try: r, out, calls = go(["release-macos", "--mode", "real", "--app", app, "--name", "A", "--out", P("rel3")], ticket=True, mkdmg=mk, transport=tr)
        finally: owner_notarise.check_signed = keep
        import zipfile; names = [c[0] for c in calls]
        assert "staple" in names and "re-zipped the stapled app" in out and any(n.endswith(".app/Contents/CodeResources") for n in zipfile.ZipFile(P("rel3/A.zip")).namelist()), (out, names)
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

        # 9. no secret value, submission id or key directory path in any output
        text = "\n".join(logs) + open(P("rel/results.json")).read()
        for k, v in env.items():
            for piece in ([v] if len(v) < 64 else [v[20:60]]): assert piece not in text, k
        assert "11111111-2222" not in text and "inix747-" not in text.replace("inix747-selftest", "")
        print("self-test dist.py: 13 groups pass (secrets, sign, notarise, staple, upload read-only and real, export, hdiutil verify, release-macos, symlinks, Finder layout, volume icon + retina 2x, ditto bytes and pinned volumes, no secrets in output)")
    finally: shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__": main()
