#!/usr/bin/env python3
"""Build (and, only with --send, post) an Apple TSS personalisation request for a VirtualMac2,1 identity (INIX-080).

  python3 -I tss_request.py --dry-run [BuildManifest.plist]          # offline self-test, no network
  python3 -I tss_request.py --manifest M.plist --out DIR --tag NAME [--development] [--no-apnonce] [--no-sepnonce] [--ecid N] [--send]

Request layout follows blacktop/ipsw pkg/tss (GetTSSResponse) and libauthinstall field names: top-level Ap* identity fields, then one
{Digest, Trusted, EPRO, ESEC, ...} dict per manifest entry with Personalize=true, flags derived from RestoreRequestRules.
--send is hard-capped at MAX_REQUESTS posts per --out directory (counted in DIR/requests.log); it only ever contacts TSS_URL.
"""
import ssl, plistlib, secrets, sys, time, urllib.request, urllib.error, uuid, argparse, os, re

TSS_URL = "https://gs.apple.com/TSS/controller?action=2"
MAX_REQUESTS = 5  # owner authorisation 2026-10-17
CLIENT = "libauthinstall-1049.100.21"
IDENT = "vma2macosap"
VARIANT = "Customer Erase Install (IPSW)"

def pick_identity(m):
    c = [b for b in m["BuildIdentities"] if b["Info"]["DeviceClass"] == IDENT and b["Info"]["Variant"] == VARIANT]
    assert len(c) == 1, len(c)
    return c[0]

def rules_flags(rules, production, secure=True):
    """Apply RestoreRequestRules: image4 always on; Demote/DFU conditions never match (no demotion)."""
    out = {}
    for r in rules:
        ok = True
        for k, v in r.get("Conditions", {}).items():
            have = {"ApRawProductionMode": production, "ApCurrentProductionMode": production, "ApRawSecurityMode": secure, "ApRequiresImage4": True}.get(k, object())
            ok &= have == v
        if ok:
            out.update({k: v for k, v in r["Actions"].items() if isinstance(v, bool)})
    return out

def build(manifest, ecid, production=True, apnonce=True, sepnonce=True, rng=secrets):
    b = pick_identity(manifest)
    req = {"@ApImg4Ticket": True, "@BBTicket": True, "@HostPlatformInfo": "mac", "@UUID": str(uuid.UUID(bytes=rng.token_bytes(16))).upper(), "@VersionInfo": CLIENT,
           "ApBoardID": int(b["ApBoardID"], 16), "ApChipID": int(b["ApChipID"], 16), "ApECID": ecid, "ApProductionMode": production,
           "ApSecurityDomain": int(b["ApSecurityDomain"], 16), "ApSecurityMode": True, "UID_MODE": False, "UniqueBuildID": b["UniqueBuildID"],
           "Ap,OSLongVersion": b["Ap,OSLongVersion"], "Ap,ProductMarketingVersion": b["Ap,ProductMarketingVersion"], "Ap,ProductType": b["Ap,ProductType"],
           "Ap,SDKPlatform": b["Ap,SDKPlatform"], "Ap,Target": b["Ap,Target"], "Ap,TargetType": b["Ap,TargetType"],
           "Ap,VM": int(b["Ap,VM"], 16), "Ap,Timestamp": b["Info"]["Ap,Timestamp"]}
    if apnonce: req["ApNonce"] = rng.token_bytes(32)
    if sepnonce: req["SepNonce"] = rng.token_bytes(20)
    for name, e in b["Manifest"].items():
        i = e["Info"]
        if not i.get("Personalize"): continue
        d = {"Digest": e["Digest"]}
        if "Trusted" in e: d["Trusted"] = e["Trusted"]
        if "BuildString" in e: d["BuildString"] = e["BuildString"]
        d.update(rules_flags(i.get("RestoreRequestRules", []), production))
        req[name] = d
    return req

def validate(req):
    for k in ("ApBoardID", "ApChipID", "ApECID", "ApSecurityDomain", "UniqueBuildID", "Ap,ProductType"): assert k in req, k
    assert (req["ApChipID"], req["ApBoardID"], req["ApSecurityDomain"], req["Ap,ProductType"]) == (0xFE00, 0x20, 1, "VirtualMac2,1")
    assert 0 < req["ApECID"] < 1 << 64
    comps = {k: v for k, v in req.items() if isinstance(v, dict)}
    assert len(comps) >= 10 and all(len(c["Digest"]) == 48 for c in comps.values()), len(comps)
    assert all(("EPRO" in c) and ("ESEC" in c) for c in comps.values())
    assert {"LLB", "iBoot", "KernelCache", "DeviceTree"} <= set(comps)
    assert all(len(v) == 32 for k, v in req.items() if k == "ApNonce") and all(len(v) == 20 for k, v in req.items() if k == "SepNonce")
    assert plistlib.loads(plistlib.dumps(req)) == req
    return len(comps)

def post(data, cafile=None):
    r = urllib.request.Request(TSS_URL, data=data, method="POST", headers={"Cache-Control": "no-cache", "Content-Type": "text/xml; charset=\"utf-8\"", "User-Agent": "InetURL/1.0"})
    try:
        with urllib.request.urlopen(r, timeout=60, context=ssl.create_default_context(cafile=cafile)) as f: return f.status, f.read()
    except urllib.error.HTTPError as e: return e.code, e.read()

def parse_response(body):
    f = dict(p.partition("=")[::2] for p in body.decode("utf-8", "replace").split("&"))
    ticket = False
    if f.get("REQUEST_STRING"):
        try: ticket = "ApImg4Ticket" in plistlib.loads(f["REQUEST_STRING"].encode())
        except Exception: pass
    return {"STATUS": f.get("STATUS"), "MESSAGE": f.get("MESSAGE"), "ApImg4Ticket": ticket}

def selftest(path):
    m = plistlib.load(open(path, "rb"))
    r = build(m, secrets.randbits(64))
    n = validate(r)
    for kw in ({"apnonce": False}, {"sepnonce": False}, {"production": False}): validate(build(m, 7, **kw))
    assert "ApNonce" not in build(m, 5, apnonce=False) and build(m, 5, production=False)["LLB"]["EPRO"] is False and r["LLB"]["EPRO"] is True
    print(f"dry-run ok: {n} components, {len(plistlib.dumps(r))} bytes, no network used")

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("manifest", nargs="?"); ap.add_argument("--manifest", dest="m2"); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out"); ap.add_argument("--tag"); ap.add_argument("--ecid", type=lambda s: int(s, 0))
    ap.add_argument("--development", action="store_true"); ap.add_argument("--no-apnonce", action="store_true"); ap.add_argument("--no-sepnonce", action="store_true")
    ap.add_argument("--send", action="store_true"); ap.add_argument("--cafile", help="PEM bundle with the Apple Root CA (gs.apple.com chains to it; not in the Mozilla bundle)")
    a = ap.parse_args(); path = a.m2 or a.manifest
    if a.dry_run: selftest(path); sys.exit()
    assert path and a.out and a.tag and re.fullmatch(r"[\w.-]+", a.tag)
    os.makedirs(a.out, exist_ok=True); log = os.path.join(a.out, "requests.log")
    sent = len(open(log).read().splitlines()) if os.path.exists(log) else 0
    req = build(plistlib.load(open(path, "rb")), a.ecid or secrets.randbits(64) or 1, not a.development, not a.no_apnonce, not a.no_sepnonce)
    validate(req); data = plistlib.dumps(req)
    open(os.path.join(a.out, f"{a.tag}.request.plist"), "xb").write(data)  # "x": never overwrite a request already sent
    if not a.send: print("built only; not sent"); sys.exit()
    if sent >= MAX_REQUESTS: raise SystemExit(f"refusing: {sent} requests already sent (cap {MAX_REQUESTS})")
    with open(log, "a") as f: f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {a.tag}\n")  # counted before sending
    code, body = post(data, a.cafile)
    open(os.path.join(a.out, f"{a.tag}.response.raw"), "wb").write(body)
    print(f"HTTP {code}", parse_response(body))
