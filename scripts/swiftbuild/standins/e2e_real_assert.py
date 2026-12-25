#!/usr/bin/env python3 -I
"""Assert the 8.INIX-220 result: Swift Build's CodeSign task signed the iOS `.app` with a real identity through the stand-in, embedded the provisioning profile, and the
signature checks out (no Apple tool needed; Apple's own verdict comes from scripts/signing/vm_codesign_real.sh on the macOS runner).

  e2e_real_assert.py --log BUILD.log --app X.app --exe NAME --dev DEVELOPER_DIR --rcodesign BIN --inputs inputs.json --profile P.mobileprovision --bundle-id ID --ipa OUT.ipa [--json OUT]
Prints only counts, names and booleans (the team, bundle and profile names are not secrets); exits 1 at the first failed assertion.
"""
import argparse, json, os, plistlib, re, shutil, subprocess, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "../../signing")); sys.path.insert(0, HERE)
import adhoc, dt_assert, signlib  # noqa: E401


def fail(msg): print("FAIL:", msg); sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    for n in ("log", "app", "exe", "dev", "rcodesign", "inputs", "profile", "bundle-id", "ipa"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--json"); a = ap.parse_args()
    inp = json.load(open(a.inputs)); msgs = []
    for line in open(a.log, errors="replace"):
        try: j = json.loads(line)
        except ValueError: continue
        if isinstance(j, dict): msgs.append(j)
    done = [m for m in msgs if m.get("kind") == "buildCompleted"]
    if not done or done[-1].get("result") != "ok": fail(f"build did not complete ok: {done}")
    cmds = [(m["executionDescription"], [l.strip() for l in m.get("commandLineDisplayString", "").splitlines() if l.strip()][-1]) for m in msgs if m.get("kind") == "taskStarted" and m.get("commandLineDisplayString")]
    sign = [c for d, c in cmds if d.startswith("Sign ")]
    want = f"{a.dev}/usr/bin/codesign --force --sign {inp['identityHash']} "
    if len(sign) != 1 or not sign[0].startswith(want): fail(f"CodeSign task is not the stand-in with the certificate hash: {sign}")
    if not any(d == "Process product packaging" or "ProcessProductPackaging" in d or "provisioning" in d.lower() for d, _ in cmds): fail("no provisioning profile task ran")
    bad = dt_assert.check(plistlib.load(open(os.path.join(a.app, "Info.plist"), "rb")))
    if bad: fail("Info.plist DT keys differ from Xcode's: " + "; ".join(bad))
    emb = os.path.join(a.app, "embedded.mobileprovision")
    if not os.path.isfile(emb) or open(emb, "rb").read() != open(a.profile, "rb").read(): fail("embedded.mobileprovision is not the profile")
    info = plistlib.load(open(os.path.join(a.app, "Info.plist"), "rb"))
    if info["CFBundleIdentifier"] != a.bundle_id: fail("CFBundleIdentifier differs")
    try: rep = adhoc.verify(a.app, a.exe, a.rcodesign, want_adhoc=False)
    except adhoc.Reject as e: fail(f"seal check rejected the build output: {e}")
    exe = os.path.join(a.app, a.exe)
    raw = subprocess.run([a.rcodesign, "extract", "signature-raw", exe], capture_output=True, check=True).stdout
    sl = {}
    import struct
    for i in range(struct.unpack(">I", raw[8:12])[0]):
        t, o = struct.unpack(">II", raw[12 + 8 * i:20 + 8 * i]); sl[t] = raw[o:o + struct.unpack(">I", raw[o + 4:o + 8])[0]]
    if 0x10000 not in sl or sl[0x10000][8:] == b"": fail("no CMS signature: still ad hoc")
    with tempfile.TemporaryDirectory() as t:  # the CMS must verify over the CodeDirectory and name our certificate
        open(f"{t}/cd", "wb").write(sl[0]); open(f"{t}/cms", "wb").write(sl[0x10000][8:])
        r = subprocess.run(["openssl", "cms", "-verify", "-noverify", "-inform", "DER", "-in", f"{t}/cms", "-content", f"{t}/cd", "-binary", "-out", os.devnull, "-certsout", f"{t}/certs"], capture_output=True)
        if r.returncode: fail("CMS signature over the CodeDirectory is invalid: " + r.stderr.decode()[:200])
        certs = open(f"{t}/certs").read()
        sub = subprocess.run(["openssl", "crl2pkcs7", "-nocrl", "-certfile", f"{t}/certs"], capture_output=True).stdout
        names = re.findall(r"subject=.*", subprocess.run(["openssl", "pkcs7", "-print_certs", "-noout"], input=sub, capture_output=True).stdout.decode())
        if not any(inp["identityName"] in n for n in names): fail("CMS does not carry the signing certificate " + inp["identityName"])
    # the DER entitlements blob and the XML one must agree with the profile
    ent = plistlib.loads(sl[5][8:]) if 5 in sl else fail("no entitlements slot")
    if ent.get("application-identifier") != f"{inp['teamID']}.{a.bundle_id}": fail("application-identifier is not TEAM.bundle-id")
    if ent.get("com.apple.developer.team-identifier") != inp["teamID"]: fail("team identifier differs")
    for k, v in inp["entitlements"].items():
        if k != "application-identifier" and ent.get(k) != v: fail(f"entitlement {k} differs from the profile")
    if 7 not in sl: fail("no DER entitlements slot")
    # IPA: Payload/NAME.app, as `xcodebuild -exportArchive` would zip it; a tampered copy must fail the seal check
    if os.path.exists(a.ipa): os.remove(a.ipa)
    name = os.path.basename(a.app)
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(f"{t}/Payload"); shutil.copytree(a.app, f"{t}/Payload/{name}", symlinks=True)
        subprocess.run(["zip", "-qry", os.path.abspath(a.ipa), "Payload"], cwd=t, check=True)
        bad_app = f"{t}/Payload/{name}"; open(f"{bad_app}/Assets.car", "ab").write(b"\0")
        try: adhoc.verify(bad_app, a.exe, a.rcodesign, want_adhoc=False); fail("tampered resource accepted")
        except adhoc.Reject as e: assert "sealed file changed" in str(e), e
        shutil.copyfile(a.profile, f"{bad_app}/embedded.mobileprovision"); open(f"{bad_app}/embedded.mobileprovision", "ab").write(b"\0")
        try: adhoc.verify(bad_app, a.exe, a.rcodesign, want_adhoc=False); fail("tampered profile accepted")
        except adhoc.Reject as e: assert "sealed file changed" in str(e) or "Assets" in str(e), e
    with zipfile.ZipFile(a.ipa) as z: members = z.namelist()
    out = {"sign_command": sign[0].replace(a.dev, "$DEV").replace(inp["identityHash"], "<CERT SHA-1>"), "identity": inp["identityName"], "team": inp["teamID"], "profile": inp["profileName"],
           "bundle_id": a.bundle_id, "entitlement_keys": sorted(ent), "sealed_files": rep["sealed_files"], "ipa_members": len(members), "profile_embedded": True, "cms": "verified over the CodeDirectory"}
    print("ok", json.dumps(out)[:600])
    if a.json: json.dump(out, open(a.json, "w"), indent=1)


main()
