#!/usr/bin/env python3
"""10.INIX-592: App Store Connect processing as the validate step, in place of `altool --validate-app` (scopes real-inix-220, accept-inix-263, nested-inix-286). Runs on Linux, no Mac.

  validate.py preflight [--out FILE]                                   read-only: list the app records and confirm "iNIX" (dev.inix.throwaway)
  validate.py run --artefacts DIR [DIR...] --evidence FILE [--timeout S] [--interval S]
                                                                       preflight, offline rules, then upload each artefact to processing and record Apple's verdict
  validate.py --self-test                                              fake client, no network, no ~/.secrets

DIR is the output of scripts/nested-store/build.py or scripts/asc-upload/build_artefacts.py (manifest.json). Each artefact needs a build number no earlier upload used for its platform, so
a variant per directory is the usual shape: two iOS artefacts in one build would collide.

Stop line: processing. The client refuses every write except the three of the build upload flow (Allowed), so no review submission, TestFlight group, version or release call can be sent.
Only the Dynacom admin key is used, and only for the one record: the run stops before any write unless exactly one record has the bundle ID dev.inix.throwaway and the name iNIX.

Why not a local tool. altool needs macOS. Apple's Linux Transporter cannot analyse app binaries ("Unable to perform software analysis on Linux", fastlane #14349), so it is no validate-only
substitute. The upload flow is Apple's own server-side check, and it is stricter than altool's local one. The cost: every verdict uses a build number of the real record.
"""
import argparse, json, os, plistlib, re, sys, time, zipfile, zlib
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import ascup as A, owner_upload as U

NAME = "iNIX"
PLATFORM = {"ios": "IOS", "appletvos": "TV_OS", "macos": "MAC_OS", "visionos": "VISION_OS", "watchos": "IOS"}  # altool's -t, and a watchOS-only app is an IOS build in App Store Connect
ALLOWED = (("POST", re.compile(r"^/buildUploads$")), ("POST", re.compile(r"^/buildUploadFiles$")), ("PATCH", re.compile(r"^/buildUploadFiles/[^/]+$")))
# Committed altool verdicts on the same artefact shapes (docs/research/inix-286-results.json, inix-263-264-results.json). None: altool could not judge it.
ALTOOL = {"ios-ext": "VALID", "tvos": "VALID", "macos": "VALID", "companion": "VALID", "visionos": "VALID", "watchonly-stub": "VALID", "watchonly": None, "watchonly-plain": None,
          "ios-ext-no-child-profiles": "REFUSED"}


class Guard:
    """Passes reads and the build upload flow to the client; anything else raises before it is sent."""
    def __init__(self, svc): self.svc = svc
    def list(self, kind, query=""): return self.svc.list(kind, query)
    def req(self, method, path, body=None):
        if method != "GET" and not any(m == method and p.match(path) for m, p in ALLOWED): raise PermissionError(f"{method} {path} is outside the validate step")
        return self.svc.req(method, path, body)


def preflight(svc):
    """(app id or None, [(name, bundle id)], reason). Reads the app list; never writes."""
    apps = svc.list("apps"); rows = sorted((a["attributes"].get("name", ""), a["attributes"].get("bundleId", "")) for a in apps)
    hits = [a for a in apps if a["attributes"].get("bundleId") == A.BUNDLE]
    if len(hits) != 1: return None, rows, f"{len(hits)} records with bundle ID {A.BUNDLE}"
    if hits[0]["attributes"].get("name") != NAME: return None, rows, f"the record for {A.BUNDLE} is named {hits[0]['attributes'].get('name')!r}, not {NAME!r}"
    return hits[0]["id"], rows, "confirmed"


def client_rules(path, art=None):
    """What altool decided from the file alone (8.INIX-263): refusals that need no upload. [] when none applies."""
    if path.endswith(".ipa"):
        try:
            U.watch_container.check_upload(path, art, A.BUNDLE)
            with zipfile.ZipFile(path) as z:
                names = z.namelist(); roots = sorted({n.split("/")[1] for n in names if n.startswith("Payload/") and n.count("/") >= 2})
                if len(roots) != 1 or not roots[0].endswith(".app"): return [f"Payload holds {roots}, expected one .app"]
                r = f"Payload/{roots[0]}/"; out = []
                if r + "embedded.mobileprovision" not in names: out.append("Missing Provisioning Profile - Apps must contain a provisioning profile in a file named embedded.mobileprovision.")
                ids = [plistlib.loads(z.read(n)).get("CFBundleIdentifier", "") for n in names if n.endswith("Info.plist") and n.startswith(r) and n.count("/") in (2, 4)]
                out += [f"bundle ID {i} is outside {A.BUNDLE}" for i in ids if i != A.BUNDLE and not i.startswith(A.BUNDLE + ".")]
                return out
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, zlib.error) as e: return [str(e)]
    if path.endswith(".pkg"):   # 90255, learnt from processing (build 436092): a payload file only root can read. altool did not check it (8.INIX-286 VALID with the same mode).
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "bundle")); import archive
        d = open(path, "rb").read()
        if d[:4] != b"xar!": return ["not a flat package (no xar header)"]
        out = []
        for k, v in archive.xar_read(d).items():
            if not k.endswith("/Payload"): continue
            for f in (lambda b: b, zlib.decompress, __import__("gzip").decompress):
                try: entries = archive.cpio_list(f(v)); break
                except Exception: entries = None
            if entries is None: return [f"{k}: payload not readable"]
            out += [f"90255 The installer package includes files that are only readable by the root user: {n.lstrip('./')} ({oct(m & 0o777)})" for n, m, _s, _b in entries if not m & 0o004]
        return out
    return [f"{os.path.basename(path)}: not an .ipa or .pkg"]


def parse_errors(items):
    """Apple's upload-state entries as {code, message}; the code is Apple's number when the text starts with one."""
    out = []
    for e in items or []:
        text = str(e.get("description") or e.get("detail") or ""); m = re.match(r"(\d{5})\b[ :.-]*(.*)", text, re.S)
        out.append({"code": str(e.get("code") or (m.group(1) if m else "")), "message": (m.group(2) if m and not e.get("code") else text).strip()[:600]})
    return out


def verdict(r):
    if r.get("processing_state") == "VALID": return "VALID"
    if r.get("processing_state") == "INVALID": return "INVALID"
    if r.get("upload_state") == "FAILED": return "FAILED"
    return "UNFINISHED"  # a timeout or a transport error: not a verdict


def agrees(name, v):
    """True or False against the committed altool verdict; None when altool has none or the run gave no verdict."""
    a = ALTOOL.get(name)
    if a is None or v == "UNFINISHED": return None
    return (v == "VALID") == (a == "VALID")


def run(svc, dirs, evidence, put, sleep, timeout, interval):
    g = Guard(svc); app_id, rows, why = preflight(g); A.say("app records", app_id is not None, f"{len(rows)} records; {NAME} ({A.BUNDLE}): {why}")
    if app_id is None: return 1
    doc = {"app_record": {"name": NAME, "bundle_id": A.BUNDLE, "records_listed": len(rows)}, "date": time.strftime("%Y-%m-%d"), "artefacts": []}; deadline = time.time() + timeout
    for d in dirs:
        for art in json.load(open(os.path.join(d, "manifest.json"))):
            path = os.path.join(d, art["file"]); name = art.get("label") or art["name"]; plat = art.get("platform") or PLATFORM[art["altool"]]
            row = {"name": name, "platform": plat, "build": art["build"], "sha256": art.get("sha256"), "size": os.path.getsize(path), "altool": ALTOOL.get(name)}
            bad = client_rules(path, dict(art, platform=plat))
            if bad:
                row.update(verdict="REFUSED_OFFLINE", errors=[{"code": "", "message": x} for x in bad], agrees_with_altool=agrees(name, "INVALID")); A.say(f"{name} offline rules", False, bad[0][:200]); doc["artefacts"].append(row); continue
            try: r = U.upload_one(g, app_id, {**art, "platform": plat}, d, put, sleep, deadline, interval)
            except Exception as e: r = {"errors": str(e)[:600]}; row["transport_error"] = f"{type(e).__name__}: {str(e)[:400]}"; A.say(f"{name} upload", False, row["transport_error"])
            v = verdict(r); row.update(verdict=v, upload_state=r.get("upload_state"), processing_state=r.get("processing_state"), errors=parse_errors(r.get("error_list")), warnings=parse_errors(r.get("warning_list")), agrees_with_altool=agrees(name, v))
            A.say(f"{name} {plat} build {art['build']}", v == "VALID", v + "".join(f"; {e['code']} {e['message'][:200]}" for e in row["errors"][:3]))
            doc["artefacts"].append(row); json.dump(doc, open(evidence, "w"), indent=1)
    json.dump(doc, open(evidence, "w"), indent=1)
    return 1 if any(x.get("agrees_with_altool") is False or x["verdict"] == "UNFINISHED" for x in doc["artefacts"]) else 0


def self_test():
    import contextlib, io, shutil, tempfile
    d = tempfile.mkdtemp(prefix="validate-selftest-"); n = 0
    try:
        def ipa(name, profile=True, bid=A.BUNDLE, sub=None):
            os.makedirs(d + "/" + (sub or name), exist_ok=True); p = f"{d}/{sub or name}/{name}.ipa"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("Payload/A.app/Info.plist", plistlib.dumps({"CFBundleIdentifier": bid}))
                if profile: z.writestr("Payload/A.app/embedded.mobileprovision", b"x")
            return p
        def manifest(sub, *arts): json.dump(list(arts), open(f"{d}/{sub}/manifest.json", "w"))
        ipa("ios-ext"); manifest("ios-ext", {"name": "ios-ext", "file": "ios-ext.ipa", "altool": "ios", "version": "1.0", "build": "7"})
        ipa("noprof", profile=False); manifest("noprof", {"name": "real-adhoc", "file": "noprof.ipa", "altool": "ios", "version": "1.0", "build": "8"})
        ipa("other", bid="com.example.app"); manifest("other", {"name": "x", "file": "other.ipa", "altool": "ios", "version": "1.0", "build": "9"})
        class Fake:
            def __init__(s, outcome="VALID", apps=None): s.w = []; s.uploads = []; s.outcome = outcome; s.apps = apps if apps is not None else [{"id": "A1", "attributes": {"name": NAME, "bundleId": A.BUNDLE}}, {"id": "A2", "attributes": {"name": "Other", "bundleId": "com.other"}}]
            def list(s, kind, query=""): return s.apps if kind == "apps" else s.uploads
            def req(s, method, path, body=None):
                if method == "GET" and path.startswith("/builds?"): return 200, {"data": [{"attributes": {"processingState": s.outcome}}]}
                if method == "GET": return 200, {"data": {"attributes": {"state": {"state": "FAILED" if s.outcome == "FAILED" else "COMPLETE", "errors": [{"code": "STATE_ERROR.VALIDATION_ERROR", "description": "90161 Invalid Provisioning Profile."}] if s.outcome != "VALID" else []}}}}
                s.w.append((method, path))
                if path == "/buildUploads": return 201, {"data": {"id": "U1"}}
                if method == "POST": return 201, {"data": {"id": "F1", "attributes": {"uploadOperations": [{"url": "https://x", "offset": 0, "length": 3, "requestHeaders": []}]}}}
                return 200, {}
        put = lambda u, h, data: 200; ev = d + "/ev.json"
        def go(f, dirs):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf): rc = run(f, [f"{d}/{x}" for x in dirs], ev, put, lambda s: None, 60, 0)
            return rc, buf.getvalue()
        f = Fake(); rc, out = go(f, ["ios-ext"]); doc = json.load(open(ev)); row = doc["artefacts"][0]
        assert rc == 0 and row["verdict"] == "VALID" and row["agrees_with_altool"] is True and row["platform"] == "IOS" and len(f.w) == 3, (rc, out, row); n += 1
        for bad_apps, want in (([], "0 records"), ([{"id": "A", "attributes": {"name": "Renamed", "bundleId": A.BUNDLE}}], "named"), ([{"id": "A", "attributes": {"name": NAME, "bundleId": "com.other"}}], "0 records")):
            f = Fake(apps=bad_apps); rc, out = go(f, ["ios-ext"]); assert rc == 1 and want in out and f.w == [], (out, f.w); n += 1  # no write before the record is confirmed
        f = Fake(); rc, out = go(f, ["noprof"]); row = json.load(open(ev))["artefacts"][0]; assert row["verdict"] == "REFUSED_OFFLINE" and "Missing Provisioning Profile" in row["errors"][0]["message"] and f.w == [], row; n += 1
        f = Fake(); rc, out = go(f, ["other"]); row = json.load(open(ev))["artefacts"][0]; assert row["verdict"] == "REFUSED_OFFLINE" and "outside" in row["errors"][0]["message"] and f.w == [], row; n += 1
        f = Fake("INVALID"); rc, out = go(f, ["ios-ext"]); row = json.load(open(ev))["artefacts"][0]
        assert rc == 1 and row["verdict"] == "INVALID" and row["agrees_with_altool"] is False and row["errors"] == [{"code": "STATE_ERROR.VALIDATION_ERROR", "message": "90161 Invalid Provisioning Profile."}], row; n += 1
        assert verdict({"upload_state": "FAILED"}) == "FAILED" and verdict({}) == "UNFINISHED" and agrees("ios-ext-no-child-profiles", "FAILED") is True and agrees("watchonly", "VALID") is None and agrees("ios-ext", "UNFINISHED") is None; n += 1
        assert parse_errors([{"description": "90513 Missing Info.plist Key."}]) == [{"code": "90513", "message": "Missing Info.plist Key."}]; n += 1
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "bundle")); import archive, stat as st
        for mode, want in ((0o644, []), (0o600, ["90255"])):
            pay = archive.cpio_odc([(".", st.S_IFDIR | 0o755, 0, None), ("./A.app", st.S_IFDIR | 0o755, 0, None), ("./A.app/embedded.provisionprofile", st.S_IFREG | mode, 1, b"x")])
            pk = f"{d}/m{mode:o}.pkg"; open(pk, "wb").write(archive.xar_write({"x.pkg/Payload": pay, "Distribution": b"<installer-gui-script/>"}))
            got = [e[:5] for e in client_rules(pk)]; assert got == want, (oct(mode), client_rules(pk))
        n += 1
        g = Guard(Fake())
        for m, p in (("POST", "/reviewSubmissions"), ("POST", "/appStoreVersionSubmissions"), ("POST", "/betaAppReviewSubmissions"), ("POST", "/betaGroups"), ("PATCH", "/apps/A1"), ("DELETE", "/builds/1"), ("POST", "/appStoreVersionReleaseRequests")):
            try: g.req(m, p, {}); raise AssertionError(f"{m} {p} passed the guard")
            except PermissionError: pass
        n += 1
    finally: shutil.rmtree(d, ignore_errors=True)
    print(f"self-test validate: {n} scenarios pass (valid, no write before the record is confirmed, offline refusals (no profile, foreign bundle ID, root-only payload file), invalid with Apple's errors, verdict rules, writes outside the upload flow refused)")


def main():
    if sys.argv[1:] == ["--self-test"]: return self_test()
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("preflight"); p.add_argument("--out")
    r = sp.add_parser("run"); r.add_argument("--artefacts", nargs="+", required=True); r.add_argument("--evidence", required=True); r.add_argument("--timeout", type=int, default=2700); r.add_argument("--interval", type=int, default=30)
    a = ap.parse_args()
    try:
        svc = A.open_dynacom_client(); svc.MAX_CALLS = 3000  # one run polls many artefacts in turn
        if a.cmd == "preflight":
            app_id, rows, why = preflight(svc); A.say("app records", app_id is not None, f"{NAME} ({A.BUNDLE}): {why}")
            for n, b in rows: print(f"  {n} ({b})")
            if a.out: json.dump({"records": [{"name": n, "bundle_id": b} for n, b in rows], "confirmed": app_id is not None}, open(a.out, "w"), indent=1)
            return 0 if app_id else 1
        return run(svc, a.artefacts, a.evidence, U.http_put, time.sleep, a.timeout, a.interval)
    except Exception as e: A.say("run", False, type(e).__name__ + ": " + str(e).splitlines()[0][:200]); return 1
    finally: A.cleanup("asc-api-key.p8")


if __name__ == "__main__": sys.exit(main())
