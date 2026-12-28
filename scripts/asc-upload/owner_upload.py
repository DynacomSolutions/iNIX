#!/usr/bin/env python3
"""Owner-approved, run outside the agent (8.INIX-273/274): upload the built artefacts to App Store Connect and poll processing.

  python3 -I owner_upload.py --out DIR [--bundle-id ID] [--timeout SECONDS] [--interval SECONDS]     DIR holds manifest.json
  python3 -I owner_upload.py --self-test                                            offline, fake client and fake storage, no network

Uses the App Store Connect API build upload flow (documented, Linux capable; field names from Apple's API reference, not yet exercised against Apple):
  POST /v1/buildUploads (version, build, platform; the app) -> POST /v1/buildUploadFiles (name, size, uti) -> PUT each upload operation to Apple's storage
  -> PATCH /v1/buildUploadFiles/{id} uploaded=true -> poll GET /v1/buildUploads/{id} and GET /v1/builds (filtered by app, build number, platform) until the build is VALID or INVALID.
Stops at processing: nothing is submitted for review, no TestFlight group or tester is touched, nothing is released.
Account writes: the four requests above, once per artefact; an existing upload for the same version, build and platform is reused, not repeated.
Prints per-platform state and Apple's error text (code, title, detail); never keys or profile data. Writes DIR/results.json.
"""
import argparse, json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import ascup as A
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "distribute"))
import watch_container

UTI = {"ipa": "com.apple.ipa", "pkg": "com.apple.pkg"}
TERMINAL_BUILD = ("VALID", "INVALID")

def http_put(url, headers, data):
    r = urllib.request.Request(url, data=data, method="PUT", headers=headers)
    with urllib.request.urlopen(r, timeout=300) as resp: return resp.status

def errs(state):
    return "; ".join(f"{e.get('code', '')} {e.get('description', e.get('detail', ''))}".strip() for e in (state or {}).get("errors", []))

def upload_one(svc, app_id, art, out, put, sleep, deadline, interval, bundle_id=A.BUNDLE):
    plat, ver, build, path = art["platform"], art["version"], art["build"], os.path.join(out, art["file"])
    watch_container.check_upload(path, art, bundle_id)
    r = {"platform": plat, "build": build, "file": art["file"]}
    ex = [u for u in svc.list(f"apps/{app_id}/buildUploads") if u["attributes"]["cfBundleVersion"] == build and u["attributes"]["cfBundleShortVersionString"] == ver and u["attributes"]["platform"] == plat]
    if ex: uid = ex[0]["id"]; A.say(f"{plat} upload", True, f"exists id={uid}")
    else:
        uid = svc.req("POST", "/buildUploads", {"data": {"type": "buildUploads", "attributes": {"cfBundleShortVersionString": ver, "cfBundleVersion": build, "platform": plat},
                                                         "relationships": {"app": {"data": {"type": "apps", "id": app_id}}}}})[1]["data"]["id"]
        data = open(path, "rb").read()
        f = svc.req("POST", "/buildUploadFiles", {"data": {"type": "buildUploadFiles", "attributes": {"assetType": "ASSET", "fileName": os.path.basename(path), "fileSize": len(data), "uti": UTI[path.rsplit(".", 1)[1]]},
                                                          "relationships": {"buildUpload": {"data": {"type": "buildUploads", "id": uid}}}}})[1]["data"]
        ops = f["attributes"]["uploadOperations"]
        for op in ops:
            code = put(op["url"], {h["name"]: h["value"] for h in op.get("requestHeaders", [])}, data[op["offset"]:op["offset"] + op["length"]])
            assert code in (200, 201, 204), f"upload operation returned HTTP {code}"
        svc.req("PATCH", f"/buildUploadFiles/{f['id']}", {"data": {"type": "buildUploadFiles", "id": f["id"], "attributes": {"uploaded": True}}})
        A.say(f"{plat} upload", True, f"id={uid} {len(ops)} chunk(s), {len(data)} bytes sent")
    last = None
    while True:
        bu = svc.req("GET", f"/buildUploads/{uid}")[1]["data"]["attributes"]; st = (bu.get("state") or {}).get("state")
        # The buildUploads "build" relationship is not readable (HTTP 403); find the build through /builds instead. An empty list means not available yet.
        bl = svc.req("GET", f"/builds?filter[app]={A.q(app_id)}&filter[version]={A.q(build)}&filter[preReleaseVersion.platform]={A.q(plat)}")[1].get("data", [])
        b = bl[0] if bl else None
        ps = b["attributes"].get("processingState") if b else None
        if (st, ps) != last: A.say(f"{plat} processing", True, f"upload={st} build={ps}"); last = (st, ps)
        r.update(upload_state=st, processing_state=ps, errors=errs(bu.get("state")), error_list=(bu.get("state") or {}).get("errors") or [], warning_list=(bu.get("state") or {}).get("warnings") or [])
        if ps in TERMINAL_BUILD or st == "FAILED": break
        if time.time() > deadline: r["errors"] = (r["errors"] + " timeout while still processing").strip(); break
        sleep(interval)
    A.say(f"{plat} result", r["processing_state"] == "VALID", f"{r['processing_state'] or r['upload_state']} {r['errors']}".strip())
    return r

def run(svc, out, put, sleep, timeout, interval, bundle_id=A.BUNDLE):
    arts = json.load(open(os.path.join(out, "manifest.json")))
    apps = A.find_exact(svc, "apps", "bundleId", bundle_id)
    if len(apps) != 1: A.say("app record", False, ("no app record" if not apps else "more than one app record") + " for " + bundle_id); return 1
    app_id = apps[0]["id"]; A.say("app record", True, f"id={app_id}"); res = []; deadline = time.time() + timeout
    for art in arts:
        try: res.append(upload_one(svc, app_id, art, out, put, sleep, deadline, interval, bundle_id))
        except Exception as e: A.say(f"{art['platform']} upload", False, f"{type(e).__name__}: {str(e)[:300]}"); res.append({"platform": art["platform"], "build": art["build"], "error": str(e)[:300]})
    json.dump(res, open(os.path.join(out, "results.json"), "w"), indent=1)
    return 0 if all(x.get("processing_state") == "VALID" for x in res) else 1

def self_test():
    import contextlib, io, shutil, tempfile
    d = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(__file__)), prefix="selftest-")
    try:
        import plistlib, zipfile
        os.makedirs(d + "/ios"); os.makedirs(d + "/macos"); open(d + "/macos/a.pkg", "wb").write(b"p" * 7)
        with zipfile.ZipFile(d + "/ios/a.ipa", "w") as z: z.writestr("Payload/A.app/Info.plist", plistlib.dumps({"CFBundleIdentifier": A.BUNDLE}))
        json.dump([{"platform": "IOS", "file": "ios/a.ipa", "version": "1.0", "build": "9"}, {"platform": "MAC_OS", "file": "macos/a.pkg", "version": "1.0", "build": "9"}], open(d + "/manifest.json", "w"))
        class Fake:
            def __init__(s, outcome): s.w = []; s.uploads = []; s.polls = 0; s.outcome = outcome; s.apps = [{"id": "A1", "attributes": {"bundleId": A.BUNDLE}}]
            def list(s, kind, query=""):
                assert " " not in query
                return s.apps if kind == "apps" else s.uploads
            def req(s, method, path, body=None):
                if method == "POST" and path == "/buildUploads":
                    a = body["data"]["attributes"]; s.w.append(path); u = {"id": "U%d" % len(s.uploads), "attributes": {**a, "state": {"state": "AWAITING_UPLOAD"}}}; s.uploads.append(u); return 201, {"data": u}
                if method == "POST":
                    s.w.append(path); assert body["data"]["attributes"]["uti"] in UTI.values()
                    n = body["data"]["attributes"]["fileSize"]; return 201, {"data": {"id": "F1", "attributes": {"uploadOperations": [{"method": "PUT", "url": "https://x/1", "offset": 0, "length": n - 3, "requestHeaders": [{"name": "H", "value": "v"}]},
                                                                                                                             {"method": "PUT", "url": "https://x/2", "offset": n - 3, "length": 3, "requestHeaders": []}]}}}
                if method == "PATCH": s.w.append(path); return 200, {}
                if path.startswith("/builds?"):
                    assert " " not in path and "filter[app]=A1" in path and "filter[version]=9" in path and "filter[preReleaseVersion.platform]=" in path, path
                    if s.polls < 2: return 200, {"data": []}  # not available yet
                    return 200, {"data": [{"attributes": {"processingState": s.outcome if s.polls > 2 else "PROCESSING"}}]}
                assert not path.endswith("/build"), "the buildUploads build relationship must not be called"
                s.polls += 1; return 200, {"data": {"attributes": {"state": {"state": "COMPLETE", "errors": [{"code": "E1", "description": "bad icon"}] if s.outcome == "INVALID" else []}}}}
        sent = []; put = lambda url, h, data: (sent.append((url, h, len(data))), 200)[1]
        def go(f):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf): rc = run(f, d, put, lambda s: None, 60, 0)
            return rc, buf.getvalue()
        f = Fake("VALID"); rc, out = go(f); res = json.load(open(d + "/results.json"))
        assert rc == 0 and all(x["processing_state"] == "VALID" for x in res) and len(sent) == 4 and sent[0][1] == {"H": "v"}, (rc, out)
        assert f.w.count("/buildUploads") == 2 and f.w.count("/buildUploadFiles") == 2
        f.w.clear(); sent.clear(); rc, out = go(f); assert f.w == [] and sent == [], "rerun must not upload again"  # idempotent: existing uploads reused
        f = Fake("INVALID"); rc, out = go(f); assert rc == 1 and "INVALID" in out and "E1 bad icon" in out
        f = Fake("VALID"); f.apps = []; rc, out = go(f); assert rc == 1 and "no app record" in out
        bad = lambda url, h, data: 403
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): rc = run(Fake("VALID"), d, bad, lambda s: None, 60, 0)
        assert rc == 1 and "HTTP 403" in buf.getvalue()
        print("self-test owner_upload: 5 scenarios pass (valid, rerun without re-upload, invalid with Apple errors, missing app record, failed chunk)")
    finally: shutil.rmtree(d, ignore_errors=True)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--timeout", type=int, default=2700); ap.add_argument("--interval", type=int, default=30)
    ap.add_argument("--bundle-id", default=A.BUNDLE, help="App Store Connect record (the iPhone container for watch-only apps)")
    a = ap.parse_args()
    try:
        # Reject a bad IPA before reading credentials or reserving any build in the batch.
        for art in json.load(open(os.path.join(a.out, "manifest.json"))):
            watch_container.check_upload(os.path.join(a.out, art["file"]), art, a.bundle_id)
        return run(A.open_client(), a.out, http_put, time.sleep, a.timeout, a.interval, a.bundle_id)
    except Exception as e: A.say("run", False, type(e).__name__ + ": " + str(e).splitlines()[0][:200]); return 1
    finally: A.cleanup("asc-api-key.p8")

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    else: sys.exit(main())
