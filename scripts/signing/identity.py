#!/usr/bin/env python3
"""11.INIX-559: the Dynacom Apple Development identity for the scaffold harnesses and the Mac oracle (owner-approved scope: certificates, bundle IDs, profiles, validation only).

  identity.py --self-test
  with identity.materialise("DEVELOPMENT") as ident: ident["p12"], ident["pw"], ident["sha1"], ident["env"]

Reads DYNACOM_INIX_APPLE_<KIND>_{P12_BASE64,P12_PASSWORD,CERT_BASE64} from ~/.secrets (minted by mint_identity.py), decodes them into a mode-0700 directory outside the
repository and removes it on exit. `env` is what scripts/signing/stage.py and the codesign stand-in read (INIX_CODESIGN_P12, INIX_CODESIGN_P12_PASSWORD_FILE, INIX_SIGN_IDENTITY, and INIX_SIGN_TEAM when the team ID is stored).
Nothing is printed except the certificate's SHA-1; no key or password reaches a log, a record or the repository.
"""
import base64, contextlib, hashlib, os, shutil, sys, tempfile

SECRETS = os.path.expanduser("~/.secrets")


def read_secrets(path=SECRETS):
    d = {}
    for line in open(path, encoding="utf-8"):
        k, _, v = line.rstrip("\n").partition("=")
        if k.startswith("DYNACOM_INIX_APPLE_"): d[k] = v
    return d


@contextlib.contextmanager
def materialise(kind="DEVELOPMENT", secrets=None, base=None):
    d = secrets if secrets is not None else read_secrets()
    work = tempfile.mkdtemp(prefix="inix-id-", dir=base); os.chmod(work, 0o700)
    try:
        def w(n, b):
            p = os.path.join(work, n); fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f: f.write(b)
            return p
        p12 = w("id.p12", base64.b64decode(d[f"DYNACOM_INIX_APPLE_{kind}_P12_BASE64"])); pw = w("id.pw", d[f"DYNACOM_INIX_APPLE_{kind}_P12_PASSWORD"].encode())
        cert = base64.b64decode(d[f"DYNACOM_INIX_APPLE_{kind}_CERT_BASE64"]); sha1 = hashlib.sha1(cert).hexdigest().upper()
        yield {"dir": work, "p12": p12, "pw": pw, "sha1": sha1, "cert": w("id.cer", cert),
               "env": {"INIX_CODESIGN_P12": p12, "INIX_CODESIGN_P12_PASSWORD_FILE": pw, "INIX_SIGN_IDENTITY": sha1,
                       **({"INIX_SIGN_TEAM": d["DYNACOM_INIX_APPLE_TEAM_ID"]} if d.get("DYNACOM_INIX_APPLE_TEAM_ID") else {})}}  # 11.INIX-602: $(AppIdentifierPrefix) in stage.py
    finally:
        shutil.rmtree(work, ignore_errors=True)


def self_test():
    fake = {f"DYNACOM_INIX_APPLE_DEVELOPMENT_{k}": v for k, v in (("P12_BASE64", base64.b64encode(b"p12").decode()), ("P12_PASSWORD", "pw"), ("CERT_BASE64", base64.b64encode(b"cert").decode()))}
    with materialise("DEVELOPMENT", fake) as i:
        assert open(i["p12"], "rb").read() == b"p12" and open(i["pw"]).read() == "pw" and i["sha1"] == hashlib.sha1(b"cert").hexdigest().upper()
        assert "INIX_SIGN_TEAM" not in i["env"], "no team ID stored, none passed"
        assert oct(os.stat(i["p12"]).st_mode & 0o777) == "0o600" and oct(os.stat(i["dir"]).st_mode & 0o777) == "0o700", "key material must be private"
        d = i["dir"]
    assert not os.path.exists(d), "the decoded key material must be removed on exit"
    with materialise("DEVELOPMENT", {**fake, "DYNACOM_INIX_APPLE_TEAM_ID": "TEAM000001"}) as i: assert i["env"]["INIX_SIGN_TEAM"] == "TEAM000001"
    try:
        with materialise("DISTRIBUTION", fake): raise AssertionError("a missing kind must fail")
    except KeyError: pass
    print("identity self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    else: sys.exit(__doc__)
