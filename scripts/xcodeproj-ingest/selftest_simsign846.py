#!/usr/bin/env python3
"""3.INIX-846: CI's swbuild signs a simulator build as Xcode does (swift-build patches 0018 and 0019 of 3.INIX-609).

  python3 -I scripts/xcodeproj-ingest/selftest_simsign846.py --self-test     offline: the patch list and the checks below on made-up files
  python3 -I scripts/xcodeproj-ingest/selftest_simsign846.py [WORK]          build: needs inix-xcodebuild (setup components: swift xcodeproj)
                                                                              (exit 0 and `simsign846 selftest: ok` on success)
  WORK  a folder for the fixture copy, the derived data and build.log (default: a new folder under $TMPDIR, removed at the end; a given WORK is kept)
  INIX_XCODEBUILD  the inix-xcodebuild wrapper; else `inix-xcodebuild` on PATH

Patch list: scripts/ci/swbuild-inputs.sh builds the swbuild and build service that CI lays over the pinned swift-build-relocatable
(toolchains.lock 8d48bb7a: patches 0001, 0002, 0004 to 0017). Its PATCHES must be the default list of scripts/swiftbuild/build_swbuild.sh
(which has 0018 and 0019) plus 0021, so CI builds with every swbuild patch.

Build: examples/xcodeproj-multi, scheme MultiApp, generic/platform=iOS Simulator, Debug, with the settings of the `sim` case of
scripts/xcodeproj-ingest/oracle609.sh (CODE_SIGN_IDENTITY=- CODE_SIGN_STYLE=Manual PROVISIONING_PROFILE_SPECIFIER= AD_HOC_CODE_SIGNING_ALLOWED=YES,
no team). Xcode 26 and 27 (docs/research/inix-609-sim-device-signing.md, section 3) write MultiApp.app-Simulated.xcent and
MultiExt.appex-Simulated.xcent, each with application-identifier FAKETEAMID.<bundle id> and no get-task-allow, and no MultiApp.app.xcent or
MultiExt.appex.xcent (no --entitlements). Without patch 0018, Swift Build writes application-identifier <bundle id> and get-task-allow.
"""
import os, plistlib, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
INPUTS = os.path.join(REPO, "scripts", "ci", "swbuild-inputs.sh")
BUILD = os.path.join(REPO, "scripts", "swiftbuild", "build_swbuild.sh")
FIXTURE = os.path.join(REPO, "examples", "xcodeproj-multi")
SIM = ["CODE_SIGN_IDENTITY=-", "CODE_SIGN_STYLE=Manual", "PROVISIONING_PROFILE_SPECIFIER=", "AD_HOC_CODE_SIGNING_ALLOWED=YES", "DEVELOPMENT_TEAM="]
PRODUCTS = ("MultiApp.app", "MultiExt.appex")


def must(cond, msg):
    if not cond:
        raise AssertionError(msg)


def patch_lists(inputs_text, build_text):
    """(CI's PATCHES of swbuild-inputs.sh, the default SWB_PATCHES of build_swbuild.sh) as lists of patch numbers."""
    m = re.search(r'(?m)^PATCHES="([0-9 ]+)"', inputs_text)
    n = re.search(r'SWB_PATCHES=\$\{SWB_PATCHES:-"([0-9 ]+)"\}', build_text)
    must(m and n, "no PATCHES line in swbuild-inputs.sh or no SWB_PATCHES default in build_swbuild.sh")
    return m.group(1).split(), n.group(1).split()


def check_patches(inputs_text, build_text):
    ci, default = patch_lists(inputs_text, build_text)
    must(ci == default + ["0021"], f"swbuild-inputs.sh PATCHES {' '.join(ci)}: want build_swbuild.sh's default list plus 0021 ({' '.join(default + ['0021'])})")
    for n in ("0018", "0019"):
        must(n in ci, f"swbuild-inputs.sh PATCHES has no {n}")


def bundle_ids(pbxproj_text):
    """{product file name: PRODUCT_BUNDLE_IDENTIFIER} from a project.pbxproj (each target's build settings name its product by PRODUCT_NAME)."""
    out = {}
    for block in re.findall(r"buildSettings = \{(.*?)\n\t\t\t\};", pbxproj_text, re.S):
        bid = re.search(r"PRODUCT_BUNDLE_IDENTIFIER = \"?([^\";]+)\"?;", block)
        name = re.search(r"PRODUCT_NAME = \"?([^\";]+)\"?;", block)
        if bid and name:
            out[name.group(1)] = bid.group(1)
    return out


def check_xcent(dd, ids):
    """The .xcent files of the derived data folder dd against Xcode's `sim` case. ids: {product file name: bundle id}."""
    found = {}
    for d, _, fs in os.walk(dd):
        for f in fs:
            if f.endswith(".xcent"):
                found.setdefault(f, []).append(os.path.join(d, f))
    for p in PRODUCTS:
        must(p + ".xcent" not in found, f"{p}.xcent was written: Xcode writes no signed entitlements (no --entitlements) for a simulator build without CODE_SIGN_ENTITLEMENTS")
        sim = found.get(p + "-Simulated.xcent", [])
        must(len(sim) == 1, f"want one {p}-Simulated.xcent under {dd}, got {sim}")
        e = plistlib.load(open(sim[0], "rb"))
        want = "FAKETEAMID." + ids[p]
        must(e.get("application-identifier") == want, f"{p}-Simulated.xcent: application-identifier {e.get('application-identifier')!r}, Xcode writes {want!r}")
        must("get-task-allow" not in e, f"{p}-Simulated.xcent has get-task-allow: Xcode's has none")


def self_test():
    check_patches(open(INPUTS).read(), open(BUILD).read())
    b = 'SWB_PATCHES=${SWB_PATCHES:-"0001 0018 0019"}'
    check_patches('PATCHES="0001 0018 0019 0021"\n', b)
    for bad in ('PATCHES="0001 0021"\n', 'PATCHES="0001 0018 0019"\n', 'PATCHES="0001 0018 0021"\n'):
        try:
            check_patches(bad, b)
        except AssertionError:
            continue
        raise AssertionError(f"check_patches accepted {bad.strip()}")
    ids = bundle_ids(open(os.path.join(FIXTURE, "Multi.xcodeproj", "project.pbxproj")).read())
    must(ids.get("MultiApp") == "org.inix.multi.app", f"fixture bundle IDs {ids}")
    ids = {p: ids[p.rsplit(".", 1)[0]] for p in PRODUCTS}
    with tempfile.TemporaryDirectory() as t:
        x = os.path.join(t, "dd", "Build", "Intermediates.noindex", "Multi.build", "Debug-iphonesimulator")
        for p in PRODUCTS:
            os.makedirs(os.path.join(x, p.split(".")[0] + ".build"), exist_ok=True)

        def put(p, e):
            plistlib.dump(e, open(os.path.join(x, p.split(".")[0] + ".build", p + "-Simulated.xcent"), "wb"))
        for p in PRODUCTS:
            put(p, {"application-identifier": "FAKETEAMID." + ids[p]})
        check_xcent(os.path.join(t, "dd"), ids)
        cases = [  # (product, what to change, the swbuild without 0018 or another fault)
            ("MultiApp.app", lambda: put("MultiApp.app", {"application-identifier": ids["MultiApp.app"], "get-task-allow": True}), "no FAKETEAMID prefix"),
            ("MultiApp.app", lambda: put("MultiApp.app", {"application-identifier": "FAKETEAMID." + ids["MultiApp.app"], "get-task-allow": True}), "get-task-allow"),
            ("MultiExt.appex", lambda: plistlib.dump({}, open(os.path.join(x, "MultiExt.build", "MultiExt.appex.xcent"), "wb")), "a signed .xcent"),
        ]
        for p, change, what in cases:
            for q in PRODUCTS:
                put(q, {"application-identifier": "FAKETEAMID." + ids[q]})
            for f in ("MultiExt.appex.xcent",):
                g = os.path.join(x, "MultiExt.build", f)
                if os.path.exists(g): os.remove(g)
            change()
            try:
                check_xcent(os.path.join(t, "dd"), ids)
            except AssertionError:
                continue
            raise AssertionError(f"check_xcent accepted {what} for {p}")
    print("simsign846 selftest: ok (offline)")
    return 0


def build(argv):
    keep = bool(argv)
    work = os.path.abspath(argv[0]) if keep else tempfile.mkdtemp(prefix="simsign846-", dir=os.environ.get("TMPDIR") or None)
    xb = os.environ.get("INIX_XCODEBUILD") or shutil.which("inix-xcodebuild")
    if not xb:
        print("simsign846 selftest: inix-xcodebuild not found (INIX_XCODEBUILD or PATH; components: swift xcodeproj)", file=sys.stderr)
        return 2
    try:
        if keep:
            shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work, exist_ok=True)
        fx, dd = os.path.join(work, "fx"), os.path.join(work, "dd")
        shutil.copytree(FIXTURE, fx, symlinks=True)
        ids = bundle_ids(open(os.path.join(fx, "Multi.xcodeproj", "project.pbxproj")).read())
        ids = {p: ids[p.rsplit(".", 1)[0]] for p in PRODUCTS}
        argv = [xb, "-project", os.path.join(fx, "Multi.xcodeproj"), "-scheme", "MultiApp", "-configuration", "Debug",
                "-destination", "generic/platform=iOS Simulator", "-derivedDataPath", dd] + SIM + ["build"]
        p = subprocess.run(argv, capture_output=True, text=True, timeout=3300)
        log = os.path.join(work, "build.log")
        open(log, "w").write(p.stdout + p.stderr)
        must(p.returncode == 0, f"inix-xcodebuild exit {p.returncode} (log {log}):\n{(p.stdout + p.stderr)[-3000:]}")
        must("** BUILD SUCCEEDED **" in p.stdout.splitlines(), f"no `** BUILD SUCCEEDED **` line (log {log})")
        check_xcent(dd, ids)  # the behaviour first, so a run on an swbuild without 0018 shows what it writes
        check_patches(open(INPUTS).read(), open(BUILD).read())
        print("simsign846 selftest: ok")
        return 0
    except AssertionError as e:
        print("simsign846 selftest: FAIL: %s" % e, file=sys.stderr)
        return 1
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        try:
            sys.exit(self_test())
        except AssertionError as e:
            print("simsign846 selftest: FAIL: %s" % e, file=sys.stderr)
            sys.exit(1)
    sys.exit(build(sys.argv[1:]))
