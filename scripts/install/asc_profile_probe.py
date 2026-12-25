#!/usr/bin/env python3
"""8.INIX-263/264: which provisioning profile types the Dynacom team can make with no registered device. Read-only plus profile POSTs that must fail without a device.

  asc_profile_probe.py --out FILE
Lists devices (count only) and profile names, then asks for a development and an ad hoc profile per platform on the existing `dev.inix.throwaway` ID with an EMPTY device list.
No device is registered and no ID or app record is created. Any profile Apple does accept is deleted before the script ends. Secret values are never printed.
"""
import argparse, json, os, sys, time
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "asc-upload"))
import ascup as A

CASES = [("IOS_APP_DEVELOPMENT", "DYNACOM_INIX_APPLE_DEVELOPMENT_CERT_ID"), ("IOS_APP_ADHOC", "DYNACOM_INIX_APPLE_DISTRIBUTION_CERT_ID"),
         ("TVOS_APP_DEVELOPMENT", "DYNACOM_INIX_APPLE_DEVELOPMENT_CERT_ID"), ("TVOS_APP_ADHOC", "DYNACOM_INIX_APPLE_DISTRIBUTION_CERT_ID")]


def probe(svc, S, post=A.post_profile):
    names = lambda: sorted((p["attributes"]["profileType"], p["attributes"]["name"]) for p in svc.list("profiles"))
    before = names(); out = {"devices_registered": len(svc.list("devices")), "profile_count": len(before), "profile_types": sorted({t for t, _ in before}), "attempts": []}
    created = []
    try:
        for kind, certkey in CASES:
            name = f"inix-263 probe {kind} {int(time.time())}"; r = {"profileType": kind, "devices": 0}
            try:
                p = post(svc, name, S["DYNACOM_INIX_THROWAWAY_BUNDLE_ID_RES"], [S[certkey]], kind); created.append(p["id"]); r["result"] = "created (deleted below)"
            except A.AscError as e: r["result"] = str(e)
            out["attempts"].append(r)
    finally:
        for rid in created: svc.delete("profiles", rid)
    out["deleted_probe_profiles"] = len(created)
    out["unchanged"] = before == names()  # other apps' profile names stay out of the evidence
    return out


def self_test():
    class Fake:
        def __init__(s): s.p = {}
        def list(s, k, q=""): return [] if k == "devices" else [{"id": i, "attributes": {"profileType": t, "name": n}} for i, (t, n) in s.p.items()]
        def delete(s, k, rid): s.p.pop(rid)
    def post(svc, name, b, certs, kind):
        if kind.endswith("DEVELOPMENT"): raise A.AscError(409, "ENTITY_ERROR.RELATIONSHIP.INVALID There are no devices")
        svc.p[len(svc.p) + 10 * len(name)] = (kind, name); return {"id": max(svc.p)}
    S = {k: "x" for k in ("DYNACOM_INIX_THROWAWAY_BUNDLE_ID_RES", "DYNACOM_INIX_APPLE_DEVELOPMENT_CERT_ID", "DYNACOM_INIX_APPLE_DISTRIBUTION_CERT_ID")}
    o = probe(Fake(), S, post); assert o["deleted_probe_profiles"] == 2 and o["unchanged"] and "no devices" in o["attempts"][0]["result"], o
    print("asc_profile_probe self-test ok")


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out"); ap.add_argument("--self-test", action="store_true"); a = ap.parse_args()
    if a.self_test: return self_test()
    S = A.read_secrets(A.SECRETS, ("DYNACOM_INIX_",)); svc = A.open_dynacom_client()
    try: o = probe(svc, S)
    finally: A.cleanup("asc-api-key.p8")
    print(json.dumps(o, indent=1))
    if a.out: json.dump(o, open(a.out, "w"), indent=1)
    return 0 if o["unchanged"] else 1


if __name__ == "__main__": sys.exit(main())
