#!/usr/bin/env python3
"""8.INIX-286: register child bundle IDs under dev.inix.throwaway and their App Store profiles in the Dynacom team (owner rules 2026-10-22). Never creates an app record.

  python3 -I register.py create SUFFIX...     bundle ID dev.inix.throwaway.SUFFIX (UNIVERSAL) and an App Store profile with the existing Apple Distribution certificate
  python3 -I register.py parent-tvos          a TVOS_APP_STORE profile for dev.inix.throwaway itself (the existing profile carries another certificate)
  python3 -I register.py delete SUFFIX...     delete the profile and the bundle ID, and remove their keys from ~/.secrets
  python3 -I register.py list                 what exists under dev.inix.throwaway.* and which keys are stored (names only)
  python3 -I register.py --self-test

Keys written to ~/.secrets (backed up first, mode 0600, never printed): DYNACOM_INIX_NESTED_<SUFFIX>_BUNDLE_ID_RES, _PROFILE_ID, _PROFILE_BASE64 and, for parent-tvos, DYNACOM_INIX_THROWAWAY_TVOS_STORE_PROFILE_ID
and _BASE64. Validation only: no device is registered and nothing is submitted. Skips what ~/.secrets already holds. The profile type per suffix is SPECS[...]["ptype"] of build.py.
"""
import os, shutil, sys, tempfile, time
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(os.path.dirname(HERE), "signing"))
import mint_identity as M
import build as Bd

KEYDIR = os.environ.get("INIX_SECRETS_DIR", os.path.expanduser("~/.inix/secrets"))


def ptype_of(suffix):
    t = {sp["ptype"] for sp in Bd.SPECS.values() for s in sp["nested"].values() if s == suffix}
    if len(t) != 1: raise SystemExit(f"{suffix}: no unique profile type in build.py SPECS ({sorted(t)})")
    return t.pop()


def need(st, j, what):
    if st not in (200, 201, 204): sys.exit(f"{what}: HTTP {st} {j}")
    return j


def create(names, call=None, read=None, put=None, tmp=None):
    call = call or M.call; read = read or M.read; put = put or M.put; env = {**os.environ, **read()}; have = read()
    for s in names:
        if s != "tvos-parent":
            k = f"DYNACOM_INIX_NESTED_{s.upper()}_"; ident = Bd.child_id(s); ptype = ptype_of(s); res_key, pk, pid, name = k + "BUNDLE_ID_RES", k + "PROFILE_BASE64", k + "PROFILE_ID", "iNIX throwaway " + s
        else:
            ident = Bd.BID; ptype = "TVOS_APP_STORE"; res_key = "DYNACOM_INIX_THROWAWAY_BUNDLE_ID_RES"; pk = Bd.TVOS_STORE; pid = pk.replace("_BASE64", "_ID"); name = "iNIX throwaway tvOS App Store (Dynacom cert)"
        if res_key not in have:
            st, j = call(tmp, env, "POST", "/bundleIds", {"data": {"type": "bundleIds", "attributes": {"identifier": ident, "name": "iNIX throwaway " + s, "platform": "UNIVERSAL"}}})
            put(res_key, need(st, j, "bundle id " + ident)["data"]["id"]); have = read()
        if pk not in have:
            rels = {"bundleId": {"data": {"type": "bundleIds", "id": have[res_key]}}, "certificates": {"data": [{"type": "certificates", "id": have["DYNACOM_INIX_APPLE_DISTRIBUTION_CERT_ID"]}]}}
            st, j = call(tmp, env, "POST", "/profiles", {"data": {"type": "profiles", "attributes": {"name": name, "profileType": ptype}, "relationships": rels}})
            j = need(st, j, "profile for " + ident); put(pk, j["data"]["attributes"]["profileContent"]); put(pid, j["data"]["id"]); have = read()
        print("ready", ident, ptype)


def delete(names, call=None, read=None, tmp=None, sec=None):
    call = call or M.call; read = read or M.read; env = {**os.environ, **read()}; have = read(); sec = sec or M.SEC; gone = []
    for s in names:
        k = f"DYNACOM_INIX_NESTED_{s.upper()}_"
        for key, path in (("PROFILE_ID", "/profiles/"), ("BUNDLE_ID_RES", "/bundleIds/")):   # the profile first: a bundle ID with a profile cannot be deleted
            if k + key in have:
                st, j = call(tmp, env, "DELETE", path + have[k + key], expect=(204, 404))
                if st not in (204, 404): sys.exit(f"delete {path}{s}: HTTP {st} {j}")
        gone += [x for x in have if x.startswith(k)]; print("deleted", Bd.child_id(s))
    lines = [l for l in open(sec, encoding="utf-8").read().splitlines() if l.partition("=")[0] not in gone]
    fd = os.open(sec, os.O_WRONLY | os.O_TRUNC, 0o600); os.write(fd, ("\n".join(lines) + "\n").encode()); os.close(fd); os.chmod(sec, 0o600)


def self_test():
    d = tempfile.mkdtemp(dir=HERE, prefix="selftest-"); sec = os.path.join(d, "secrets"); calls = []
    try:
        open(sec, "w").write("DYNACOM_INIX_APPLE_DISTRIBUTION_CERT_ID=C1\nDYNACOM_INIX_THROWAWAY_BUNDLE_ID_RES=PARENT\nOTHER=keep\n"); os.chmod(sec, 0o600)
        read = lambda: dict(l.split("=", 1) for l in open(sec).read().splitlines() if l.startswith("DYNACOM_INIX_"))
        def put(k, v):
            lines = [l for l in open(sec).read().splitlines() if not l.startswith(k + "=")]; open(sec, "w").write("\n".join(lines + [f"{k}={v}"]) + "\n")
        def call(tmp, env, method, path, body=None, expect=(200, 201)):
            calls.append((method, path, body)); n = len(calls)
            if path == "/bundleIds": return 201, {"data": {"id": f"B{n}"}}
            if path == "/profiles": return 201, {"data": {"id": f"P{n}", "attributes": {"profileContent": "QUJD"}}}
            return 204, {}
        create(["share", "topshelf", "tvos-parent"], call, read, put)
        assert [c[1] for c in calls] == ["/bundleIds", "/profiles", "/bundleIds", "/profiles", "/profiles"], calls
        assert calls[0][2]["data"]["attributes"]["identifier"] == "dev.inix.throwaway.share" and calls[0][2]["data"]["attributes"]["platform"] == "UNIVERSAL"
        assert calls[1][2]["data"]["attributes"]["profileType"] == "IOS_APP_STORE" and calls[3][2]["data"]["attributes"]["profileType"] == "TVOS_APP_STORE" and calls[4][2]["data"]["attributes"]["profileType"] == "TVOS_APP_STORE"
        assert all(c[2]["data"]["attributes"]["identifier"].startswith("dev.inix.throwaway") for c in calls if c[1] == "/bundleIds")
        n = len(calls); create(["share"], call, read, put); assert len(calls) == n   # idempotent
        delete(["share"], call, read, sec=sec)
        assert ("DELETE", "/profiles/P2", None) in calls and ("DELETE", "/bundleIds/B1", None) in calls
        left = open(sec).read(); assert "NESTED_SHARE" not in left and "NESTED_TOPSHELF" in left and "OTHER=keep" in left
        print("self-test nested-store register: ids under dev.inix.throwaway, profile types, idempotence, deletion pass")
    finally: shutil.rmtree(d, ignore_errors=True)


def main():
    if sys.argv[1:] == ["--self-test"]: return self_test()
    cmd, names = sys.argv[1], sys.argv[2:]
    if cmd == "list":
        have = M.read(); print(sorted(k for k in have if k.startswith("DYNACOM_INIX_NESTED_") or "TVOS_STORE" in k)); return
    os.makedirs(KEYDIR, exist_ok=True); shutil.copy2(M.SEC, f"{M.SEC}.bak.{int(time.time())}")
    old = os.umask(0o077); tmp = tempfile.mkdtemp(prefix="inix-286-", dir=KEYDIR)
    try:
        if cmd == "create": create(names, tmp=tmp)
        elif cmd == "parent-tvos": create(["tvos-parent"], tmp=tmp)
        elif cmd == "delete": delete(names, tmp=tmp)
        else: sys.exit(__doc__)
    finally: os.umask(old); shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__": main()
