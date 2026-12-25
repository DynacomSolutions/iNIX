#!/usr/bin/env python3
"""3.INIX-555: compare the bundles of `inix build` (build_project.py) with a reference: the 3.INIX-537 corpus_build.py product, or an Xcode oracle run.

  bundle_compare.py --linux RESULT.json (--bundle APP | --oracle-log LOG --name NAME) [--json OUT]
  bundle_compare.py --self-test

RESULT.json is a build_project.py result (xcodeproj-build-v1: `paths`, `info_plist`). --bundle is a built .app (the 3.INIX-537 product); --oracle-log
is the job log of an xcodebuild-oracle run (suite fixtures555 or multi537), whose files sit between `=====BEGIN NAME-files.txt=====` markers.
Equal means: the same sorted bundle paths, and the same Info.plist keys and values except EXPECTED, which only Xcode writes or which name the
Xcode and SDK of the build, the latter only when the Linux build's Xcode lane (3.INIX-568: 26 or 27, the result's `xcode.major`) is not the oracle's
Xcode. Every differing key is listed. Exit 0 equal, 1 not equal.
"""
import argparse, json, os, plistlib, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_project import bundle_paths, info_plist, jsonable  # noqa: E402

# key -> why it may differ from an Xcode build
EXPECTED = {"BuildMachineOSBuild": "written only by Xcode: the macOS build of the host"}
SDK_KEYS = ("DTPlatformBuild", "DTPlatformVersion", "DTSDKBuild", "DTSDKName", "DTXcode", "DTXcodeBuild", "DTCompiler")


def oracle_block(log, f):
    """The text between =====BEGIN F===== and =====END F===== of an oracle job log, or None; GitHub prefixes each line with a timestamp."""
    lines = [re.sub(r"^(?:[^\t]*\t[^\t]*\t)?\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ", "", l) for l in open(log, errors="replace").read().splitlines()]
    try: i = lines.index(f"=====BEGIN {f}=====")
    except ValueError: return None
    j = lines.index(f"=====END {f}=====", i)
    return "\n".join(lines[i + 1:j])


def oracle_files(log, name):
    """(paths, Info.plist dict or None, rc text) of NAME from an oracle job log."""
    block = lambda f: oracle_block(log, f)
    files, info, rc = block(f"{name}-files.txt"), block(f"{name}-Info.json"), block(f"{name}-rc.txt")
    return ([l for l in files.splitlines() if l.strip()] if files else []), (json.loads(info) if info and info.strip() else None), (rc or "").strip()


def compare(lin_paths, lin_info, ref_paths, ref_info, sdk_may_differ):
    allowed = dict(EXPECTED, **({k: "the Xcode and SDK version of the build" for k in SDK_KEYS} if sdk_may_differ else {}))
    lp, rp = set(lin_paths), set(ref_paths)
    diff = {k: {"linux": lin_info.get(k), "reference": ref_info.get(k)} for k in sorted(set(lin_info) | set(ref_info)) if lin_info.get(k) != ref_info.get(k)}
    unexpected = {k: v for k, v in diff.items() if k not in allowed}
    return {"paths_equal": lp == rp, "only_linux": sorted(lp - rp), "only_reference": sorted(rp - lp), "path_count": len(lp),
            "info_plist_equal": not unexpected, "info_plist_differences": diff, "unexpected_differences": sorted(unexpected),
            "allowed": {k: allowed[k] for k in diff if k in allowed}, "equal": lp == rp and not unexpected}


# 3.INIX-568: what a scheme action recorded (examples/xcodeproj-multi/Multi.xcworkspace, MultiAppActions): `name N` per variable, `value K=V`, `cwd D`,
# and after the build `product present|absent`. Paths differ in their roots (the Mac's checkout and derived data, the Linux ones), so a path value
# compares by its part below the source folder (examples/...) or below the derived data folder (Xcode's DD/Build/..., Linux's DD/...).
SRC_KEYS = ("SRCROOT", "PROJECT_DIR", "PROJECT_FILE_PATH", "WORKSPACE_PATH")
DD_KEYS = ("BUILT_PRODUCTS_DIR", "OBJROOT", "SYMROOT", "TARGET_BUILD_DIR")


def parse_action_env(text):
    names, vals, other = set(), {}, {}
    for l in (text or "").splitlines():
        k, _, v = l.partition(" ")
        if k == "name": names.add(v)
        elif k == "value": vals.update([v.split("=", 1)])
        elif k in ("cwd", "product"): other[k] = v
    return names, vals, other


def action_norm(k, v, dd):
    if k in SRC_KEYS and "/examples/" in v: return v[v.index("/examples/") + 1:]
    if k in DD_KEYS:
        v = v[len(dd) + 1:] if dd and v.startswith(dd + "/") else v
        return re.sub(r"^.*?/Build/", "", v) if "/Build/" in v else v
    return v


def compare_actions(lin_text, ref_text, lin_dd, sdk_may_differ):
    """Linux action record against Xcode's: every recorded value (normalised), the working directory (both the temporary folder), whether the
    product was there, and whether every variable name the Linux action got is one Xcode gives too (Xcode gives about 1600: every build setting
    and the caller's environment; inix build passes a subset and nothing of the host)."""
    ln, lv, lo = parse_action_env(lin_text); rn, rv, ro = parse_action_env(ref_text)
    allowed = {"SDK_NAME"} if sdk_may_differ else set()
    tmp = lambda d: bool(d) and (d == "/tmp" or re.match(r"^(/private)?/var/folders/[^/]+/[^/]+/T/?$", d) is not None)
    # Xcode's derived data folder for a build folder value is the part before /Build/; Linux's is the dd the result names
    diffs = {k: {"linux": lv.get(k), "reference": rv.get(k)} for k in sorted(set(lv) | set(rv))
             if k not in allowed and action_norm(k, lv.get(k, "<unset>"), lin_dd) != action_norm(k, rv.get(k, "<unset>"), None)}
    only_linux = sorted(ln - rn - {"PWD", "SHLVL", "_"})
    cwd_ok, prod_ok = tmp(lo.get("cwd")) and tmp(ro.get("cwd")), lo.get("product") == ro.get("product")
    return {"value_differences": diffs, "values_compared": len(set(lv) | set(rv)), "cwd": {"linux": lo.get("cwd"), "reference": ro.get("cwd"), "both_temporary_folder": cwd_ok},
            "product": {"linux": lo.get("product"), "reference": ro.get("product")}, "names_linux": len(ln), "names_reference": len(rn),
            "names_only_linux": only_linux, "equal": not diffs and cwd_ok and prod_ok and not only_linux}


def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        app = os.path.join(d, "A.app"); os.makedirs(os.path.join(app, "_CodeSignature"))
        with open(os.path.join(app, "Info.plist"), "wb") as f: plistlib.dump({"CFBundleIdentifier": "x", "DTXcode": "2700"}, f)
        r = compare(bundle_paths(app), jsonable(info_plist(app)), [".", "./Info.plist", "./_CodeSignature"], {"CFBundleIdentifier": "x", "DTXcode": "2600", "BuildMachineOSBuild": "25A"}, True)
        assert r["equal"] and sorted(r["allowed"]) == ["BuildMachineOSBuild", "DTXcode"], r
        r = compare(bundle_paths(app), jsonable(info_plist(app)), [".", "./Info.plist"], {"CFBundleIdentifier": "y", "DTXcode": "2600"}, False)
        assert not r["equal"] and r["only_linux"] == ["./_CodeSignature"] and r["unexpected_differences"] == ["CFBundleIdentifier", "DTXcode"], r
        log = os.path.join(d, "log")
        open(log, "w").write("fixture builds (Xcode 26)\tBuild and capture\t2026-10-30T01:02:03.4Z =====BEGIN m-files.txt=====\njob\tstep\t2026-10-30T01:02:03.4Z .\njob\tstep\t2026-10-30T01:02:03.4Z ./Info.plist\n"
                             "job\tstep\t2026-10-30T01:02:03.4Z \njob\tstep\t2026-10-30T01:02:03.4Z =====END m-files.txt=====\n=====BEGIN m-Info.json=====\n{\"a\": 1}\n=====END m-Info.json=====\n")
        assert oracle_files(log, "m") == ([".", "./Info.plist"], {"a": 1}, "")
    lin = "name A\nname OBJROOT\nvalue OBJROOT=/w/dd/Intermediates.noindex\nvalue SRCROOT=/r/examples/x\nvalue SDK_NAME=iphonesimulator27.0\ncwd /tmp\nproduct present\n"
    ref = "name A\nname B\nname OBJROOT\nvalue OBJROOT=/var/folders/q/T/t/m/Build/Intermediates.noindex\nvalue SRCROOT=/Users/a/iNIX/examples/x\nvalue SDK_NAME=iphonesimulator26.0\ncwd /private/var/folders/q/r/T\nproduct present\n"
    r = compare_actions(lin, ref, "/w/dd", True); assert r["equal"] and r["names_only_linux"] == [], r
    r = compare_actions(lin.replace("name A", "name HOSTONLY"), ref, "/w/dd", False)
    assert not r["equal"] and list(r["value_differences"]) == ["SDK_NAME"] and r["names_only_linux"] == ["HOSTONLY"], r
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for n in ("linux", "bundle", "oracle-log", "name", "json", "action-env"): ap.add_argument("--" + n)  # --action-env FILE: compare_actions, with --oracle-log and --name NAME-scheme-STAGE-env.txt
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test: self_test(); sys.exit(0)
    lin = json.load(open(a.linux))
    if a.action_env:
        ver = re.search(r"Xcode (\d+)", open(a.oracle_log, errors="replace").read()); lane = str((lin.get("xcode") or {}).get("major", 27))
        r = dict(compare_actions(open(a.action_env).read(), oracle_block(a.oracle_log, a.name), os.path.join(lin["work"], "dd") if lin.get("work") else os.path.dirname(os.path.dirname(os.path.dirname(lin["product"]))),
                                 not (ver and ver.group(1) == lane)), linux=os.path.abspath(a.action_env), reference={"oracle_log": os.path.abspath(a.oracle_log), "name": a.name, "xcode": ver and ver.group(1)})
        if a.json: json.dump(r, open(a.json, "w"), indent=1, sort_keys=True)
        print(json.dumps({k: r[k] for k in ("equal", "values_compared", "value_differences", "cwd", "product", "names_linux", "names_reference", "names_only_linux")}))
        sys.exit(0 if r["equal"] else 1)
    if a.bundle:
        ref_paths, ref_info, src, sdk_diff = bundle_paths(a.bundle), jsonable(info_plist(a.bundle)), {"bundle": os.path.abspath(a.bundle)}, False
    else:
        ref_paths, ref_info, rc = oracle_files(a.oracle_log, a.name)
        if not ref_paths or ref_info is None: sys.exit(f"no {a.name} bundle in {a.oracle_log} ({rc or 'no rc'})")
        ver = re.search(r"Xcode (\d+)", open(a.oracle_log, errors="replace").read())
        # 3.INIX-568: the DT* keys must match when the Linux build ran on the oracle's Xcode lane (result `xcode.major`; a result without it is from the 27 lane)
        lane = str((lin.get("xcode") or {}).get("major", 27))
        src, sdk_diff = {"oracle_log": os.path.abspath(a.oracle_log), "name": a.name, "rc": rc, "xcode": ver and ver.group(1), "linux_lane": lane}, not (ver and ver.group(1) == lane)
    r = dict(compare(lin["paths"], lin["info_plist"], ref_paths, ref_info, sdk_diff), linux=os.path.abspath(a.linux), reference=src, target=lin.get("target"))
    if a.json: json.dump(r, open(a.json, "w"), indent=1, sort_keys=True)
    print(json.dumps({k: r[k] for k in ("target", "equal", "paths_equal", "path_count", "info_plist_equal", "unexpected_differences", "only_linux", "only_reference")}))
    print("allowed differences:", json.dumps(r["allowed"]))
    sys.exit(0 if r["equal"] else 1)
