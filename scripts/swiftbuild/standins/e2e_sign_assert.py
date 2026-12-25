#!/usr/bin/env python3 -I
"""Assert the 3.INIX-121 result for one cell: the CodeSign task of `swbuild build` ran through the stand-in and left a valid ad hoc signature.

  e2e_sign_assert.py --log BUILD.log --app ResApp.app --exe ResApp --dev DEVELOPER_DIR --rcodesign BIN --work DIR [--json OUT]
BUILD.log is the JSON message stream of `swbuild build`. Exits 1 on the first failed assertion.
"""
import argparse, json, os, plistlib, shutil, subprocess, sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "../../signing")); sys.path.insert(0, HERE)
import adhoc, dt_assert


def fail(msg):
    print("FAIL:", msg); sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    for n in ("log", "app", "exe", "dev", "rcodesign", "work"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--json"); a = ap.parse_args()
    msgs = []
    for line in open(a.log, errors="replace"):
        try: j = json.loads(line)
        except ValueError: continue
        if isinstance(j, dict): msgs.append(j)
    done = [m for m in msgs if m.get("kind") == "buildCompleted"]
    if not done or done[-1].get("result") != "ok": fail(f"build did not complete ok: {done}")
    cmds = [(m["executionDescription"], [l.strip() for l in m.get("commandLineDisplayString", "").splitlines() if l.strip()][-1]) for m in msgs if m.get("kind") == "taskStarted" and m.get("commandLineDisplayString")]
    sign = [c for d, c in cmds if d.startswith("Sign ")]
    want = f"{a.dev}/usr/bin/codesign --force --sign - "
    if len(sign) != 1 or not sign[0].startswith(want): fail(f"CodeSign task is not the stand-in ({want!r}): {sign}")
    if any(c.startswith("/usr/bin/codesign") for _, c in cmds): fail("a task ran /usr/bin/codesign")
    der = [c for d, c in cmds if d == "Generate DER entitlements"]
    if any(not c.startswith(f"{a.dev}/usr/bin/derq ") for c in der): fail(f"derq did not run through the stand-in: {der}")
    bad = dt_assert.check(plistlib.load(open(os.path.join(a.app, "Info.plist"), "rb")))  # 3.INIX-388
    if bad: fail("Info.plist DT keys differ from Xcode's: " + "; ".join(bad))
    cr = os.path.join(a.app, "_CodeSignature/CodeResources")
    if not os.path.isfile(cr): fail("no _CodeSignature/CodeResources")
    info = subprocess.run([a.rcodesign, "print-signature-info", os.path.join(a.app, a.exe)], capture_output=True, text=True).stdout
    if "CodeSignatureFlags(ADHOC)" not in info: fail("rcodesign print-signature-info does not show an ad hoc signature")
    try: rep = adhoc.verify(a.app, a.exe, a.rcodesign)
    except adhoc.Reject as e: fail(f"ad hoc check rejected the build output: {e}")
    # negatives on copies: each tamper must be rejected with its own reason
    negs = []
    def tamper(name, expect, fn):
        d = os.path.join(a.work, name); shutil.rmtree(d, ignore_errors=True); shutil.copytree(a.app, d, symlinks=True); fn(d)
        try: adhoc.verify(d, a.exe, a.rcodesign)
        except adhoc.Reject as e:
            if expect not in str(e): fail(f"{name}: rejected for another reason: {e}")
            negs.append({"name": name, "expect": expect, "result": "rejected"}); return
        fail(f"{name}: tampered bundle accepted")
    def edit(rel, fn):
        def go(d): p = os.path.join(d, rel); b = bytearray(open(p, "rb").read()); fn(b); open(p, "wb").write(b)
        return go
    tamper("tamper-resource", "sealed file changed: Assets.car", edit("Assets.car", lambda b: b.append(0)))
    tamper("tamper-strings", "sealed file changed: en.lproj/Localizable.strings", edit("en.lproj/Localizable.strings", lambda b: b.extend(b"\n")))
    tamper("tamper-executable", "executable pages differ", edit(a.exe, lambda b: b.__setitem__(100, b[100] ^ 1)))
    tamper("tamper-coderesources", "Resources slot differs", edit("_CodeSignature/CodeResources", lambda b: b.extend(b" ")))
    tamper("tamper-infoplist", "Info slot differs", edit("Info.plist", lambda b: b.extend(b" ")))
    tamper("added-file", "files not sealed", lambda d: open(os.path.join(d, "extra.bin"), "w").write("x"))
    tamper("removed-resource", "sealed file missing: Assets.car", lambda d: os.remove(os.path.join(d, "Assets.car")))
    out = {"sign_command": sign[0].replace(a.dev, "$DEV"), "derq_tasks": len(der), "code_resources_files": rep["sealed_files"], "pages": rep["pages"], "negatives": negs}
    print("ok", json.dumps(out)[:300])
    if a.json: json.dump(out, open(a.json, "w"), indent=1)


main()
