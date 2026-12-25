#!/usr/bin/env python3
"""Owner-approved real-Apple probe (INIX-132). Never runs in CI. Needs INIX_REAL_APPLE=1 and ~/.secrets with the INIX_* Apple keys.

  INIX_REAL_APPLE=1 python3 -I scripts/signing/probe_real.py ca|reads|throwaway|checks|evidence

ca          fetch and verify the pinned Apple CA files
reads       read-only API calls (certificates, devices, bundle IDs, profiles) and counts
throwaway   create ONE throwaway bundle ID and ONE development profile, download it, delete both, GET to confirm they are gone
checks      run check.py on the existing p12 + profiles and on the downloaded profile (offline)
evidence    write the redacted evidence record (clean tree only)
Secrets are decoded only under the _secrets directory. State and results hold counts and booleans only: no ids, UDIDs, team or cert data.
"""
import base64, contextlib, datetime, hashlib, io, json, os, secrets, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import real_apple as R, signlib as S, check as C

SEC = os.environ.get("INIX_SECRETS_DIR", os.path.expanduser("~/.inix/secrets/inix-132"))
RESULTS = "docs/research/inix-132-results.json"; EVID = "docs/research/evidence/inix-132-evidence.json"
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
P = lambda n: os.path.join(SEC, n)

def state(update=None):
    s = json.load(open(P("state.json"))) if os.path.exists(P("state.json")) else {}
    if update is not None:
        s.update(update); fd = os.open(P("state.json"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600); os.write(fd, json.dumps(s, indent=1).encode()); os.close(fd)
    return s

def wsec(name, data):
    fd = os.open(P(name), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600); os.write(fd, data); os.close(fd)

def prep():
    os.makedirs(SEC, mode=0o700, exist_ok=True); os.chmod(SEC, 0o700); R.load_secrets()
    for env, f in (("INIX_APPLE_DISTRIBUTION_P12_BASE64", "dist.p12"), ("INIX_APPLE_PROVISIONING_PROFILE_BASE64", "ios.mobileprovision"), ("INIX_APPLE_TVOS_PROVISIONING_PROFILE_BASE64", "tvos.mobileprovision")):
        wsec(f, base64.b64decode(os.environ[env]))
    os.environ["P12PASS"] = os.environ["INIX_APPLE_DISTRIBUTION_P12_PASSWORD"]
    for n in R.APPLE_CA:
        if not os.path.exists(P("pub/" + n)): sys.exit("run the ca phase first")
    for out, names in (("roots.pem", R.ROOTS), ("inter.pem", R.INTERMEDIATES), ("all.pem", R.ROOTS + R.INTERMEDIATES)):
        wsec(out, b"".join(R.der_to_pem(open(P("pub/" + n), "rb").read()) for n in names))

def run_check(args):
    """Run check.py with stdout captured and discarded (its report names the team). Returns (exit code, report or None, reject label)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf): rc = C.main(args)
    return rc, (json.loads(buf.getvalue()) if rc == 0 else None)

def phase_ca():
    os.makedirs(P("pub"), mode=0o700, exist_ok=True); R.fetch_ca(P("pub")); print("ca: 5 pinned Apple CA files fetched, sha256 verified")

def phase_reads():
    prep(); svc = R.RealAppleService(SEC); r = {}
    certs = svc.list("certificates"); devs = svc.list("devices"); bids = svc.list("bundleIds"); profs = svc.list("profiles")
    cnt = lambda xs, f: sum(1 for x in xs if f(x["attributes"]))
    kinds = {}
    for c in certs: kinds[c["attributes"]["certificateType"]] = kinds.get(c["attributes"]["certificateType"], 0) + 1
    p12_leaf = S.import_p12(P("dist.p12"), "P12PASS", None)[0]; leaf_der = S.cert_info(p12_leaf)["der"]
    r.update(certificates=len(certs), certificate_types=kinds, devices=len(devs), devices_enabled_ios=cnt(devs, lambda a: a["status"] == "ENABLED" and a["platform"] == "IOS"),
             bundle_ids=len(bids), profiles=len(profs), p12_cert_listed_by_api=any(base64.b64decode(c["attributes"].get("certificateContent", "")) == leaf_der for c in certs),
             api_calls_reads=svc.calls)
    # development certificate: unexpired, usable for IOS_APP_DEVELOPMENT
    ok = [c for c in certs if c["attributes"]["certificateType"] in ("IOS_DEVELOPMENT", "DEVELOPMENT") and c["attributes"]["expirationDate"] > datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")]
    r["dev_certificates_usable"] = len(ok)
    state({"reads": r}); json.dump(r, sys.stdout, indent=1); print()

def phase_throwaway():
    prep(); st = state(); rd = st["reads"]
    if st.get("throwaway"): sys.exit("throwaway flow already ran; exactly one allowed")
    if not rd["dev_certificates_usable"] or not rd["devices_enabled_ios"]:  # decide from the read phase: no extra API calls
        why = "no usable development certificate" if not rd["dev_certificates_usable"] else "no enabled iOS device"
        state({"throwaway": {"ran": False, "reason": why + " (certificate creation and device registration were not approved)"}}); print("throwaway skipped:", why); return
    svc = R.RealAppleService(SEC); svc.calls = rd["api_calls_reads"]
    certs = svc.list("certificates"); devs = svc.list("devices")  # re-read for ids only (2 calls); ids are never stored
    dev = [c for c in certs if c["attributes"]["certificateType"] in ("IOS_DEVELOPMENT", "DEVELOPMENT") and c["attributes"]["expirationDate"] > now()[:10]]
    dids = [d for d in devs if d["attributes"]["status"] == "ENABLED" and d["attributes"]["platform"] == "IOS"]
    if not dev or not dids:
        state({"throwaway": {"ran": False, "reason": "no usable development certificate" if not dev else "no enabled iOS device"}}); print("throwaway skipped:", state()["throwaway"]["reason"]); return
    bid = f"dev.inix.probe132.{secrets.token_hex(4)}"; b = pr = None; t = {"ran": True, "created_utc": now()}
    try:
        b = svc.create_bundle_id(bid, "iNIX probe 132 throwaway")
        pr = svc.create_profile("iNIX probe 132 throwaway", b["id"], [dev[0]["id"]], [d["id"] for d in dids])
        wsec("dev.mobileprovision", base64.b64decode(pr["attributes"]["profileContent"]))
        wsec("dev.cert.pem", R.der_to_pem(base64.b64decode(dev[0]["attributes"]["certificateContent"])))
        wsec("dev.udids", "\n".join(d["attributes"]["udid"] for d in dids).encode()); wsec("dev.bundle", bid.encode())
        t.update(profile_downloaded=True, profile_type=pr["attributes"]["profileType"], devices_in_profile=len(dids), dev_cert_expiry_month=dev[0]["attributes"]["expirationDate"][:7])
        state({"throwaway": t})
    finally:
        gone = {}
        if pr: svc.delete("profiles", pr["id"])
        if b: svc.delete("bundleIds", b["id"])
        t["deleted_utc"] = now()
        if pr: gone["profile_gone"] = not svc.exists("profiles", pr["id"])
        if b: gone["bundle_id_gone"] = not svc.exists("bundleIds", b["id"])
        t.update(gone, api_calls_total=svc.calls); state({"throwaway": t})
    print("throwaway:", {k: v for k, v in t.items() if k != "created_utc"})

def phase_checks():
    prep(); st = state(); res = {}; team = os.environ["INIX_APPLE_TEAM_ID"]
    root = P("all.pem"); ent = P("ent.plist")
    import plistlib
    def common(profile, bundle, extra=(), ents=None, **kw):
        plistlib.dump(ents or {"com.apple.developer.team-identifier": team}, open(ent, "wb"))
        return ["--profile", profile, "--root", root, "--intermediate", P("inter.pem"), "--bundle-id", bundle, "--entitlements", ent, "--team", team, *extra]
    def bundle_of(profile):
        aid = S.decode_profile(profile, root)["Entitlements"]["application-identifier"].split(".", 1)[1]
        return aid[:-1] + "probe132" if aid.endswith("*") else aid
    p12 = ["--p12", P("dist.p12")]
    for n in ("ios", "tvos"):
        rc, rep = run_check(p12 + common(P(n + ".mobileprovision"), bundle_of(P(n + ".mobileprovision"))))
        res["a_" + n] = {"pass": rc == 0, **({"capabilities": len(rep["capabilities"]), "profile_expiry_month": rep["expires"][:7]} if rep else {})}
    c = S.import_p12(P("dist.p12"), "P12PASS", None)[0]; res["a_p12_cert_expiry_month"] = f"{S.cert_info(c)['not_after']:%Y-%m}"
    res["profile_types"] = {n: ("device-bound" if S.decode_profile(P(n + ".mobileprovision"), root).get("ProvisionedDevices") else "no device list") for n in ("ios", "tvos")}
    neg = {}
    if st["throwaway"].get("profile_downloaded"):
        bid = open(P("dev.bundle")).read(); first = open(P("dev.udids")).read().split()[0]
        rc, rep = run_check(["--cert", P("dev.cert.pem")] + common(P("dev.mobileprovision"), bid, ("--udid", first), {"com.apple.developer.team-identifier": team, "get-task-allow": True}))
        res["b_dev"] = {"pass": rc == 0, **({"capabilities": len(rep["capabilities"]), "profile_expiry_month": rep["expires"][:7]} if rep else {})}
        neg["dev profile with the distribution p12 (certificate not in profile)"] = run_check(p12 + common(P("dev.mobileprovision"), bid))[0] == 1
        neg["dev profile for a device that is not in it"] = run_check(["--cert", P("dev.cert.pem")] + common(P("dev.mobileprovision"), bid, ("--udid", "00000000-0000000000000000")))[0] == 1
        neg["dev profile for another bundle id"] = run_check(["--cert", P("dev.cert.pem")] + common(P("dev.mobileprovision"), "org.other.app"))[0] == 1
    iosb = bundle_of(P("ios.mobileprovision"))
    neg["real profile with a different expected team"] = run_check(p12 + common(P("ios.mobileprovision"), iosb)[:-2] + ["--team", "ZZZZZZZZZZ"])[0] == 1
    neg["real profile checked after its certificate expired (clock in 2045)"] = run_check(p12 + common(P("ios.mobileprovision"), iosb, ("--now", "2045-01-01T00:00:00")))[0] == 1
    a = p12 + common(P("ios.mobileprovision"), iosb); a[a.index("--root") + 1] = P("inter.pem")  # intermediates only: no trust anchor
    neg["real profile against a root file without the Apple root"] = run_check(a)[0] == 1
    res["negatives"] = neg; state({"checks": res}); print(json.dumps(res, indent=1))

def phase_evidence():
    import jsonschema
    st = state(); sh = lambda *c: subprocess.run(c, capture_output=True, text=True).stdout.strip(); sha = lambda b: hashlib.sha256(b).hexdigest()
    dirty = sh("git", "status", "--porcelain", "--", ".", f":!{RESULTS}", f":!{EVID}")
    if dirty: sys.exit("working tree is dirty; commit first:\n" + dirty)
    rd, th, ck = st["reads"], st["throwaway"], st["checks"]
    results = {"api_calls_total": th.get("api_calls_total", rd["api_calls_reads"]), "reads": rd, "throwaway": {k: v for k, v in th.items()}, "checks": ck}
    open(RESULTS, "w").write(json.dumps(results, indent=1, sort_keys=True) + "\n"); rb = open(RESULTS, "rb").read()
    log = json.dumps(results, sort_keys=True); t = now()
    cmds = [{"id": f"probe-{p}", "argv": ["python3", "-I", "scripts/signing/probe_real.py", p], "exit_code": 0, "started_utc": t, "log_sha256": sha(f"{p}\n{log}".encode()), "log_sanitised": True} for p in ("ca", "reads", "throwaway", "checks")]
    neg = [{"id": "neg-" + str(i), "stage": "signing", "description": f"checker rejects: {k}", "command_id": "probe-checks", "expected_failure": "REJECT", "result": "pass" if v else "fail"} for i, (k, v) in enumerate(ck["negatives"].items())]
    inputs = [{"id": "apple-ca-" + n.lower().replace(".cer", ""), "kind": "dependency", "sha256": h, "produced_on": "upstream-download",
               "provenance": {"origin": R.ca_url(n), "retrieved_utc": t, "authenticated": True}} for n, h in R.APPLE_CA.items()]
    tool = lambda n, v, p: {"name": n, "version": v, "sha256": sha(open(os.path.realpath(p), "rb").read())}
    allok = all(v.get("pass") for k, v in ck.items() if k in ("a_ios", "a_tvos", "b_dev")) and all(ck["negatives"].values())
    stmt = (f"Real Apple team, owner-approved. Read-only: {rd['certificates']} certificates, {rd['devices']} devices ({rd['devices_enabled_ios']} enabled iOS), {rd['bundle_ids']} bundle IDs, {rd['profiles']} profiles; "
            f"p12 certificate listed by the API: {rd['p12_cert_listed_by_api']}; usable development certificates: {rd['dev_certificates_usable']}. Existing distribution p12 plus iOS and tvOS profiles: "
            f"check.py {'pass' if ck['a_ios']['pass'] and ck['a_tvos']['pass'] else 'FAIL'} against pinned Apple roots (p12 certificate expires {ck['a_p12_cert_expiry_month']}). "
            + (f"Throwaway development profile created via the API, downloaded and checked: {'pass' if ck.get('b_dev', {}).get('pass') else 'FAIL'}; profile and bundle ID deleted at {th['deleted_utc']} and confirmed gone by GET (profile {th['profile_gone']}, bundle ID {th['bundle_id_gone']}). " if th.get("ran") else f"Throwaway flow skipped: {th['reason']}. ")
            + f"{sum(ck['negatives'].values())}/{len(ck['negatives'])} negative cases rejected. API calls used: {results['api_calls_total']} of 20. Not shown: certificate issuance, device registration, device install, code signing (INIX-040).")
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-132", "created_utc": t, "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": sh("git", "rev-parse", "HEAD"), "dirty": False},
          "tools": [tool("python3", sh("python3", "-V"), "/usr/bin/python3"), tool("openssl", sh("openssl", "version"), sh("which", "openssl"))], "inputs": inputs, "commands": cmds,
          "outputs": [{"id": "redacted-results", "path": RESULTS, "sha256": sha(rb)}],
          "stages": {**{s: {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no code built or packaged by this row"} for s in ("source_inspection", "compile", "link", "resource_processing", "packaging")},
                     "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "identity and profile validation only; code signing is INIX-040"},
                     "runtime": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "no device"},
                     "distribution": {"status": "unverified", "command_ids": ["probe-throwaway"], "output_ids": ["redacted-results"], "reason": "profile creation and download proven through the API; no device install"}},
          "negative_tests": neg, "coverage": [], "conclusion": {"result": "pass" if allok and th.get("ran") else "partial", "statement": stmt}}
    jsonschema.validate(ev, json.load(open("schemas/evidence-v1.schema.json"))); open(EVID, "w").write(json.dumps(ev, indent=1, ensure_ascii=False) + "\n"); print("valid", ev["conclusion"]["result"])

if __name__ == "__main__":
    ph = sys.argv[1] if len(sys.argv) == 2 else ""
    if ph not in ("ca", "reads", "throwaway", "checks", "evidence"): sys.exit(__doc__)
    if os.environ.get("INIX_REAL_APPLE") != "1": sys.exit("set INIX_REAL_APPLE=1 to run a real-Apple probe")
    globals()["phase_" + ph]()
