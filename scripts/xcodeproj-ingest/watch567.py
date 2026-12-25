#!/usr/bin/env python3
"""3.INIX-567: the watchOS follow-ups of 3.INIX-553, built on Linux and compared with the Xcode 26 and 27 oracles (oracle567.sh, suite watch567).

  watch567.py build --lane 26|27 --work WORK --sdks SDKS [--cells C,...] [--ro DIR ...]
  watch567.py compare --linux WORK --oracle 26=LOG --oracle 27=LOG --xcode-sdks 26=PLATFORMS --xcode-sdks 27=PLATFORMS --xcode-version 26=PLIST --xcode-version 27=PLIST --out JSON [--cells C,...]
  watch567.py --self-test

Cells (CELLS): devfam-<sdk>-<default|all> (examples/xcodeproj-devfam, unsigned, TARGETED_DEVICE_FAMILY as set or 1,2,3,4,6,7: the UIDeviceFamily
Swift Build writes); adhoc-* (CODE_SIGN_IDENTITY=- device builds: built or refused, and the refusal message); assets-<sdk> (examples/xcodeproj-watch-assets,
the corpus template catalogues) and ib-<sdk> (examples/xcodeproj-watch-ib, a WatchKit storyboard), unsigned. Builds run as in watch553.py: to_pif.py on the
host (parse only), then swbuild_sandboxed.sh (sandbox.sh: bubblewrap, no network). The lipo probes (probes567.py) need no build.
compare: per lane and cell, what Xcode wrote against what Linux wrote; every difference needs a reason in REASONS or INFO_KEYS, or the gate fails.
compare --cells: the gate covers only those cells, the Xcode version settings and the actool probes; the lipo probes are left out (4.INIX-627: the lane 26
bundle compare, built with the Xcode 26.0 SDK set; the lipo probes need Xcode's platform-dev dylib, which only the Xcode 27 download holds).
"""
import argparse, base64, gzip, hashlib, json, os, plistlib, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import watch553, probes567, to_pif  # noqa: E402

EX = os.path.join(REPO, "examples")
TRIPLE = {"iphoneos": "arm64-apple-ios", "iphonesimulator": "arm64-apple-ios-simulator", "appletvos": "arm64-apple-tvos", "appletvsimulator": "arm64-apple-tvos-simulator",
          "watchos": "arm64_32-apple-watchos", "watchsimulator": "arm64-apple-watchos-simulator", "xros": "arm64-apple-xros", "xrsimulator": "arm64-apple-xros-simulator",
          "macosx": "arm64-apple-macosx"}
UNSIGNED = ["--setting", "CODE_SIGNING_ALLOWED=NO", "--setting", "CODE_SIGNING_REQUIRED=NO", "--identity", ""]
DEVFAM = ("xcodeproj-devfam", "DevFam.xcodeproj", "DevFam")
WATCH = ("xcodeproj-watch", "Watch.xcodeproj", "WatchApp")


def cells():
    """name -> (fixture, sdk, config, to_pif extra arguments)"""
    c = {}
    for sdk in TRIPLE:
        c[f"devfam-{sdk}-default"] = (DEVFAM, sdk, "Debug", UNSIGNED)
        c[f"devfam-{sdk}-all"] = (DEVFAM, sdk, "Debug", UNSIGNED + ["--setting", "TARGETED_DEVICE_FAMILY=1,2,3,4,6,7"])
    for sdk in ("iphoneos", "appletvos", "watchos", "xros", "macosx"):
        for cfg in ("Debug", "Release"):
            c[f"adhoc-devfam-{sdk}-{cfg}"] = (DEVFAM, sdk, cfg, ["--identity", "-"])
            c[f"adhoc-devfam-{sdk}-{cfg}-noinject"] = (DEVFAM, sdk, cfg, ["--identity", "-", "--setting", "CODE_SIGN_INJECT_BASE_ENTITLEMENTS=NO"])
    for cfg in ("Debug", "Release"):
        c[f"adhoc-watch-watchos-{cfg}"] = (WATCH, "watchos", cfg, ["--identity", "-"])
        c[f"adhoc-watch-watchos-{cfg}-noinject"] = (WATCH, "watchos", cfg, ["--identity", "-", "--setting", "CODE_SIGN_INJECT_BASE_ENTITLEMENTS=NO"])
    c["dt-low-watchsimulator"] = (DEVFAM, "watchsimulator", "Debug", UNSIGNED + ["--setting", "WATCHOS_DEPLOYMENT_TARGET=3.0"])
    c["dt-xcode-watchsimulator"] = (DEVFAM, "watchsimulator", "Debug", UNSIGNED + ["--setting", "WATCHOS_DEPLOYMENT_TARGET=$(DT567_$(XCODE_VERSION_MAJOR))",
                                                                              "--setting", "DT567_2600=10.0", "--setting", "DT567_2700=11.0"])
    for sdk in ("watchsimulator", "watchos"):
        c[f"assets-{sdk}"] = (("xcodeproj-watch-assets", "WatchAssets.xcodeproj", "WatchApp"), sdk, "Debug", UNSIGNED)
        c[f"ib-{sdk}"] = (("xcodeproj-watch-ib", "WatchIB.xcodeproj", "WatchApp"), sdk, "Debug", UNSIGNED)
    return c


CELLS = cells()


def build(a):
    env = os.environ
    for k in ("SWBUILD", "DEV", "HOSTBIN", "INIX_RCODESIGN", "INIX_BITCODE_STRIP", "INIX_VIRAPTOR_ACTOOL", "XCODE_VERSION_PLIST"):
        if not env.get(k): sys.exit(f"watch567: {k} is not set (see swbuild_sandboxed.sh)")
    names = a.cells.split(",") if a.cells else list(CELLS)
    out = os.path.join(a.work, a.lane); os.makedirs(out, exist_ok=True)
    bj = os.path.join(out, "build.json"); res = json.load(open(bj)) if os.path.isfile(bj) else {}
    for c in names:
        (fx, proj, target), sdk, cfg, extra = CELLS[c]
        fxd = os.path.join(EX, fx); w = os.path.join(out, c); os.makedirs(w, exist_ok=True)
        r = subprocess.run(["python3", "-I", os.path.join(HERE, "to_pif.py"), "--project", os.path.join(fxd, proj), "--target", target, "--config", cfg,
                            "--sdk-manifest", os.path.join(a.sdks, "darwin.artifactbundle", "swift-sdk.json"), "--triple", TRIPLE[sdk], "--host-swift-bin", env["HOSTBIN"],
                            "--out", os.path.join(w, "p"), *extra], cwd="/", capture_output=True, text=True)
        if r.returncode:
            res[c] = {"status": "refused", "stage": "to_pif", "reason": (r.stderr.strip().splitlines() or ["?"])[-1]}; print(a.lane, c, "refused", res[c]["reason"][:160], flush=True); continue
        log = os.path.join(w, "build.log")
        r = subprocess.run([os.path.join(HERE, "swbuild_sandboxed.sh"), os.path.join(w, "p"), target, os.path.join(w, "dd"), log, fxd, a.sdks, *a.ro], capture_output=True, text=True)
        pname = target + ".app"
        apps = [os.path.join(dp, pname) for dp, dns, _ in os.walk(os.path.join(w, "dd", "Products")) if pname in dns]
        row = {"status": "built" if r.returncode == 0 and apps else "failed", "rc": r.returncode}
        if apps:
            row["app"] = apps[0]; open(os.path.join(w, "files.txt"), "w").write("\n".join(watch553.tree(apps[0])) + "\n")
        if row["status"] != "built": row["errors"] = errors(log)
        res[c] = row
        print(a.lane, c, row["status"], (row.get("errors") or [""])[0][:160], flush=True)
        json.dump(res, open(bj, "w"), indent=1)
    json.dump(res, open(bj, "w"), indent=1)


def errors(log):
    out = []
    if not os.path.isfile(log): return out
    for l in open(log, errors="replace"):
        try: d = json.loads(l)
        except ValueError: continue
        if isinstance(d, dict) and d.get("kind") == "error" and d.get("message") not in out: out.append(d["message"])
    return out[:8]


def info_plist(app, ext=False):
    if ext: return os.path.join(app, "PlugIns", "WatchExt.appex", "Info.plist")
    return os.path.join(app, "Contents", "Info.plist") if os.path.isdir(os.path.join(app, "Contents")) else os.path.join(app, "Info.plist")


# Info.plist keys that may differ from Xcode's, and why
INFO_KEYS = {"BuildMachineOSBuild": "the macOS build of the build host; Xcode alone writes it (as in 3.INIX-537)"}
# bundle files whose bytes may differ, and why (keyed by the path in the bundle); compiled catalogues and storyboards are not here: they must be equal
REASONS = {
    "./PlugIns/WatchExt.appex/WatchExt": "the extension binary: Linux swiftc and ld64.lld, not Apple's swiftc and ld (as in 3.INIX-553)",
    "./DevFam": "the app binary: Linux swiftc and ld64.lld, not Apple's swiftc and ld (as in 3.INIX-553)",
    "./Info.plist": "BuildMachineOSBuild (compared key by key)", "./PlugIns/WatchExt.appex/Info.plist": "BuildMachineOSBuild (compared key by key)",
}


# ad hoc cells where Linux knowingly does not do what Xcode does, and why (anything else that differs fails the gate)
ADHOC_GAPS = {f"adhoc-devfam-{sdk}-": "Xcode refuses every ad hoc device build of an app outside macOS (requires a provisioning profile); Linux refuses only "
              "watchOS ones (3.INIX-567) and still signs iOS, tvOS and visionOS device builds ad hoc, which e2e_pif.sh and the corpus builds use: follow-up"
              for sdk in ("iphoneos", "appletvos", "xros")}


def linux_messages(row):
    """The refusal messages of a Linux cell: to_pif's reason split into its per-target messages, plus the build errors."""
    out = set(row.get("errors") or [])
    r = re.sub(r"^to_pif: refused: ", "", row.get("reason") or "")
    if r: out |= set(re.sub(r"^an ad hoc watchOS device build, as Xcode refuses it: ", "", r).split(" | "))
    return out


def norm_diag(text):
    """The error lines of an Xcode or Linux build, without paths and the trailing `(in target ...)`."""
    out = set()
    for l in text.splitlines():
        m = re.search(r"error: (.*?)(?: \(in target '[^']*' from project '[^']*'\))?$", l)
        if m: out.add(m.group(1).strip())
    return sorted(out)


def decode_files(text):
    """`== path sha` + base64 gzip blocks (oracle567.sh) -> {path: bytes}"""
    out, cur, buf = {}, None, []
    for l in text.splitlines() + ["== END"]:
        if l.startswith("== "):
            if cur: out[cur] = gzip.decompress(base64.b64decode("".join(buf)))
            cur, buf = (l[3:].rsplit(" ", 1)[0] if l != "== END" else None), []
        elif cur: buf.append(l.strip())
    return out


# Linux refusals of a bundle cell that Xcode builds, matched on the build errors, and why (the gate takes them as refused, not as equal)
REFUSED = {
    # 4.INIX-618, 4.INIX-624: scripts/ib/watchsb.py writes Interface.plist (and Interface-notification.plist) byte-equal or refuses; the refusals it can give (see docs/research/inix-618-appkit-watchkit-symbols.md)
    "cannot compile this WatchKit storyboard": "a WatchKit storyboard outside what scripts/ib/watchsb.py reproduces (a notification controller without a category or "
    "an alert label outlet, which ibtool fails on too; an item kind or connection no probe measured; 4.INIX-624)",
}


def dt_cell(c, b, bj):
    """dt-low: Xcode and Linux both stop on the deployment target below the SDK's range, with the same message; dt-xcode: both build, same MinimumOSVersion."""
    xr, row = b.get(f"{c}-rc.txt"), bj.get(c, {})
    if c.startswith("dt-low"):  # Xcode 26 warns and builds, Xcode 27 stops: the same outcome, and for a stop the same message
        xd, ld = norm_diag(b.get(f"{c}-diagnostics.txt", "")), set(row.get("errors") or [])
        if xr == "rc=0": return {"xcode": "built", "linux": row.get("status"), "equal": row.get("status") == "built"}
        return {"xcode": xd, "linux": sorted(ld), "equal": xr is not None and row.get("status") != "built" and bool(xd) and set(xd) <= ld}
    mj, app = b.get(f"{c}-Info.json"), row.get("app")
    x = json.loads(mj).get("MinimumOSVersion") if mj else None
    l = plistlib.load(open(info_plist(app), "rb")).get("MinimumOSVersion") if app and os.path.isfile(info_plist(app)) else None
    return {"xcode": x, "linux": l, "equal": x is not None and x == l}


def compare_bundle(lane, c, b, bj, linux):
    row = {"xcode_rc": b.get(f"{c}-rc.txt"), "linux": bj.get(c, {}).get("status")}
    errs = bj.get(c, {}).get("errors") or []
    why = next((v for k, v in REFUSED.items() if any(k in e for e in errs)), None)
    if row["linux"] != "built" and why:
        row.update(verdict="refused", reason=why, linux_errors=errs); return row, True
    mac = b.get(f"{c}-files.txt"); lf = os.path.join(linux, lane, c, "files.txt")
    if not mac or not os.path.isfile(lf):
        row.update(verdict="missing", xcode_diagnostics=norm_diag(b.get(f"{c}-diagnostics.txt", "")), linux_errors=bj.get(c, {}).get("errors")); return row, False
    lin, mf = watch553.parse_files(open(lf).read()), watch553.parse_files(mac)
    paths, bytes_, _ = watch553.compare_cell(lin, mf, False)
    for x in bytes_: x["reason"] = REASONS.get(x["path"])
    row.update(paths=paths, bytes_differ=bytes_, n_paths=len(lin))
    gaps = []
    app = bj[c].get("app")
    for k, ext in (("Info.json", False), ("ext-Info.json", True)):
        if f"{c}-{k}" in b and app and os.path.isfile(info_plist(app, ext)):
            l, m = plistlib.load(open(info_plist(app, ext), "rb")), json.loads(b[f"{c}-{k}"])
            gaps += [{"file": k, "key": x, "linux": l.get(x), "xcode": m.get(x), "reason": INFO_KEYS.get(x)} for x in sorted(set(l) | set(m)) if l.get(x) != m.get(x)]
    row["info_gaps"] = gaps
    ok = not any(paths.values()) and all(x["reason"] for x in bytes_) and all(g["reason"] for g in gaps)
    row["verdict"] = "equal" if ok else "differs"
    return row, ok


# actool with Alamofire's watchOS extension command lines (oracle567.sh section D, "alamo"): Preview Assets first, deployment target 6.0
ALAMO_ARGS = ["--output-format", "human-readable-text", "--notices", "--warnings", "--target-device", "watch", "--enable-on-demand-resources", "NO",
              "--development-region", "en", "--complication", "Complication", "--minimum-deployment-target", "6.0", "--platform", "watchsimulator"]
ALAMO_SYMBOLS = ["--bundle-identifier", "org.alamofire.watchOS-Example.watchkitapp.watchkitextension", "--generate-swift-asset-symbol-extensions", "NO"]
MAC_TMP = re.compile(rb"/var/folders/[^\0 ]*?/T/tmp\.[A-Za-z0-9]+")


def alamo(lane, b):
    """{form: {equal, files}}: the actool stand-in on the probes567 catalogues against actool's files, the runner's temporary folder replaced by ours."""
    out = {}
    with tempfile.TemporaryDirectory() as t:
        probes567.catalogues(os.path.join(t, "alamo"))
        for form in ("symbols", "thinned"):
            o = os.path.join(t, "alamo-" + form); os.makedirs(os.path.join(o, "out")); os.makedirs(os.path.join(o, "DerivedSources"))
            args = ["--compile", os.path.join(o, "out"), *ALAMO_ARGS[:4], "--export-dependency-info", os.path.join(o, "assetcatalog_dependencies"),
                    "--output-partial-info-plist", os.path.join(o, "assetcatalog_generated_info.plist"), *ALAMO_ARGS[4:]]
            if form == "symbols":
                args += ALAMO_SYMBOLS + [x for k, f in (("--generate-swift-asset-symbols", "GeneratedAssetSymbols.swift"), ("--generate-objc-asset-symbols", "GeneratedAssetSymbols.h"),
                                                        ("--generate-asset-symbol-index", "GeneratedAssetSymbols-Index.plist")) for x in (k, os.path.join(o, "DerivedSources", f))]
            r = subprocess.run(["python3", "-I", os.path.join(REPO, "scripts/swiftbuild/standins/actool.py"), "Preview Assets.xcassets", "Assets.xcassets", *args],
                               cwd=os.path.join(t, "alamo", "ext"), capture_output=True, env={**os.environ, "INIX_ACTOOL_XCODE": lane})
            mac = {k: MAC_TMP.sub(t.encode(), v) for k, v in decode_files(b.get(f"alamo-{form}-outputs.txt", "")).items() if k != "./stdout.txt"}
            lin = {"./" + os.path.relpath(os.path.join(dp, f), o): open(os.path.join(dp, f), "rb").read() for dp, _, fs in os.walk(o) for f in fs}
            files = {k: (k in lin and lin[k] == mac.get(k)) for k in sorted(set(lin) | set(mac))}
            out[form] = {"equal": r.returncode == 0 and bool(mac) and all(files.values()), "rc": r.returncode, "files": files,
                         **({"stderr": r.stderr.decode(errors="replace")[-300:]} if r.returncode else {})}
    return out


def macos_dylib(platforms):
    """The fat macOS dylib (arm64, arm64e, x86_64) the oracle's section G thins: Xcode's MacOSX.platform/Developer/usr/lib/libXCTestSwiftSupport.dylib,
    which the Xcode 27 download keeps in platform-dev rather than beside the SDKs."""
    rel = "MacOSX.platform/Developer/usr/lib/libXCTestSwiftSupport.dylib"
    for d in (platforms, os.path.join(os.path.dirname(platforms.rstrip("/")), "platform-dev", "Platforms")):
        if os.path.isfile(os.path.join(d, rel)): return os.path.join(d, rel)
    raise SystemExit(f"no {rel} under {platforms}")


def lipo_create_thin(lane, b, wk, dylib, t):
    """Section G: `lipo -create` and `lipo -thin` (probes567.py) through the stand-in, by sha against Apple lipo; a probe Apple lipo refuses must be
    refused too. The inputs are rebuilt from the same SDK files and must hash as the oracle's did."""
    out, lt, lipo = {}, os.path.join(t, "lt"), os.path.join(REPO, "scripts/swiftbuild/standins/lipo.py")
    probes567.lipo_thin_inputs(wk, dylib, lt)
    have = {l.split()[1]: l.split()[0] for l in b.get("lipo567c-inputs.txt", "").splitlines() if l.strip()}
    out["inputs"] = {"xcode": have, "linux": {n: watch553.sha(os.path.join(lt, n)) for n in sorted(os.listdir(lt))}}
    out["inputs"]["equal"] = bool(have) and have == out["inputs"]["linux"]
    env = {**os.environ, "INIX_XCODE_VERSION": f"{lane}.0"}
    def one(key, argv, o):
        text = b.get(f"lipo567c-{key}.txt", ""); want = re.search(r"^([0-9a-f]{64}) ", text, re.M); xrc = (re.search(r"^rc=(\d+)", text, re.M) or [None, None])[1]
        r = subprocess.run(["python3", "-I", lipo, *argv], capture_output=True, text=True, env=env)
        got = watch553.sha(o) if r.returncode == 0 and os.path.exists(o) else None
        if os.path.exists(o): os.remove(o)
        eq = (bool(want) and got == want.group(1)) or (xrc not in (None, "0") and r.returncode != 0)
        out[key] = {"xcode": want.group(1) if want else f"rc={xrc} {text.strip()[:200]}", "linux": got or f"refused: {r.stderr.strip()[-200:]}", "equal": eq}
    o = os.path.join(t, "lc-out")
    for pn, ins in probes567.LIPO_CREATE: one(f"create-{pn}", ["-create", *[os.path.join(lt, x) for x in ins.split(",")], "-output", o], o)
    with tempfile.TemporaryDirectory() as t2:
        probes567.lipo_inputs(wk, t2)
        for inp, arch in probes567.LIPO_THIN:
            one(f"thin-{inp}-{arch}", [os.path.join(lt, "dylib") if inp == "dylib" else os.path.join(t2, inp), "-thin", arch, "-output", o], o)
    return out


def compare(a):
    lanes = dict(o.split("=", 1) for o in a.oracle); xsdks = dict(o.split("=", 1) for o in a.xcode_sdks); xvers = dict(o.split("=", 1) for o in a.xcode_version)
    only = a.cells.split(",") if a.cells else None
    if only and set(only) - set(CELLS): sys.exit(f"watch567: unknown cells {sorted(set(only) - set(CELLS))}")
    rep = {"schema": "inix-567-watch-followups-v1", "lanes": {}, **({"cells": only} if only else {})}; ok_all = True
    for lane, log in sorted(lanes.items()):
        b = watch553.blocks(log); bj = json.load(open(os.path.join(a.linux, lane, "build.json")))
        L = rep["lanes"][lane] = {"xcode": b.get("xcodebuild-version.txt", "").split("\n")[0], "devfam": {}, "adhoc": {}, "bundles": {}, "lipo": {}}
        for c in (only or CELLS):
            if c.startswith("devfam-"):
                mj = b.get(f"{c}-Info.json"); app = bj.get(c, {}).get("app")
                lf = plistlib.load(open(info_plist(app), "rb")).get("UIDeviceFamily") if app and os.path.isfile(info_plist(app)) else "no bundle"
                xf = json.loads(mj).get("UIDeviceFamily") if mj else "no bundle"
                eq = lf == xf; ok_all &= eq
                L["devfam"][c] = {"xcode": xf, "linux": lf, "equal": eq, "xcode_rc": b.get(f"{c}-rc.txt"), "linux_status": bj.get(c, {}).get("status")}
            elif c.startswith("dt-"):
                L.setdefault("deployment", {})[c] = r = dt_cell(c, b, bj); ok_all &= r["equal"]
            elif c.startswith("adhoc-"):
                xr = b.get(f"{c}-rc.txt"); xd = norm_diag(b.get(f"{c}-diagnostics.txt", ""))
                lr = bj.get(c, {}); ld = sorted(linux_messages(lr))
                xbuilt, lbuilt = xr == "rc=0", lr.get("status") == "built"
                eq = xbuilt == lbuilt and (xbuilt or set(xd) <= set(ld))
                gap = None if eq else next((v for k, v in ADHOC_GAPS.items() if c.startswith(k)), None)
                ok_all &= eq or gap is not None
                L["adhoc"][c] = {"xcode": "built" if xbuilt else xd, "linux": "built" if lbuilt else ld, "equal": eq, **({"gap": gap} if gap else {})}
            else:
                row, ok = compare_bundle(lane, c, b, bj, a.linux); L["bundles"][c] = row; ok_all &= ok
        want = dict(re.findall(r"^\s*(\w+) = (.*)$", b.get("xcode-version-settings.txt", ""), re.M))
        got = {k: v for k, v in to_pif.xcode_version(xvers[lane]).items() if k.startswith("XCODE_")} if lane in xvers else {}
        L["xcode_version_settings"] = {"xcode": want, "linux": got, "equal": bool(want) and want == got}; ok_all &= L["xcode_version_settings"]["equal"]
        L["actool_alamo"] = alamo(lane, b); ok_all &= all(v["equal"] for v in L["actool_alamo"].values())
        if only: continue
        wk = os.path.join(xsdks[lane], "WatchSimulator.platform/Developer/SDKs/WatchSimulator.sdk/Library/Application Support/WatchKit/WK")
        with tempfile.TemporaryDirectory() as t:
            probes567.lipo_inputs(wk, os.path.join(t, "in"))
            have = {l.split()[1]: l.split()[0] for l in b.get("lipo567-inputs.txt", "").splitlines() if l.strip()}
            L["lipo_inputs_equal"] = all(have.get(n) == watch553.sha(os.path.join(t, "in", n)) for n in probes567.LIPO_INPUTS)
            ok_all &= L["lipo_inputs_equal"]
            for inp, s in probes567.LIPO_PROBES:
                text = b.get(f"lipo567-{inp}-{s}.txt", ""); want = re.search(r"^([0-9a-f]{64}) ", text, re.M); xrc = (re.search(r"^rc=(\d+)", text, re.M) or [None, None])[1]
                o = os.path.join(t, "o")
                r = subprocess.run(["python3", "-I", os.path.join(REPO, "scripts/swiftbuild/standins/lipo.py"), os.path.join(t, "in", inp), "-output", o,
                                    *[y for x in s.split(",") for y in ("-extract", x)]], capture_output=True, text=True, env={**os.environ, "INIX_XCODE_VERSION": f"{lane}.0"})
                got = watch553.sha(o) if r.returncode == 0 else None
                if os.path.exists(o): os.remove(o)
                eq = (bool(want) and got == want.group(1)) or (xrc not in (None, "0") and r.returncode != 0)
                L["lipo"][f"{inp}:{s}"] = {"xcode": want.group(1) if want else f"rc={xrc}", "linux": got or f"refused: {r.stderr.strip()[-200:]}", "equal": eq}
                ok_all &= eq
            L["lipo_create_thin"] = lipo_create_thin(lane, b, wk, macos_dylib(xsdks[lane]), t); ok_all &= all(v["equal"] for v in L["lipo_create_thin"].values())
    rep["gate"] = "pass" if ok_all else "fail"
    json.dump(rep, open(a.out, "w"), indent=1)
    for lane, L in rep["lanes"].items():
        n = lambda d: f"{sum(v['equal'] for v in d.values())}/{len(d)}"
        print(f"Xcode {lane}: XCODE_VERSION_* {'equal' if L['xcode_version_settings']['equal'] else 'DIFFER ' + json.dumps(L['xcode_version_settings'])}; "
              + ", ".join(f"{k} {'equal' if v['equal'] else 'DIFFERS ' + json.dumps(v)[:300]}" for k, v in L.get("deployment", {}).items()))
        print(f"Xcode {lane}: devfam {n(L['devfam'])} equal, adhoc {n(L['adhoc'])} equal, lipo "
              + (f"{n(L['lipo'])} equal (inputs {'equal' if L['lipo_inputs_equal'] else 'DIFFER'})" if 'lipo_inputs_equal' in L else "not run (--cells)"))
        for k, v in list(L["devfam"].items()) + list(L["adhoc"].items()) + list(L["lipo"].items()):
            if not v["equal"]: print(f"  {k}: xcode {v['xcode']} linux {v['linux']}")
        for k, v in L.get("lipo_create_thin", {}).items(): print(f"  lipo {k}: {'equal' if v['equal'] else 'DIFFERS ' + json.dumps(v)[:400]}")
        for k, v in L["actool_alamo"].items(): print(f"  actool alamo {k}: {'byte-equal' if v['equal'] else 'DIFFERS ' + json.dumps(v)[:400]}")
        vs = [v["verdict"] for v in L["bundles"].values()]
        print(f"Xcode {lane}: bundles {vs.count('equal')} equal, {vs.count('refused')} refused, {len(vs) - vs.count('equal') - vs.count('refused')} WRONG or missing")
        for k, v in L["bundles"].items(): print(f"  {k}: {v['verdict']}" + ("" if v["verdict"] == "equal" else f" {json.dumps({x: v.get(x) for x in ('paths', 'bytes_differ', 'info_gaps', 'xcode_diagnostics', 'linux_errors') if v.get(x)})[:600]}"))
    print("gate:", rep["gate"])
    return 0 if ok_all else 1


def self_test():
    assert len([c for c in CELLS if c.startswith("devfam-")]) == 18 and all(TRIPLE[s] for _, s, _, _ in CELLS.values())
    assert norm_diag("/x/W.xcodeproj: error: \"WatchApp\" has entitlements that require signing with a development certificate. Enable development signing in the "
                     "Signing & Capabilities editor. (in target 'WatchApp' from project 'Watch')") == ['"WatchApp" has entitlements that require signing with a development '
                                                                                                      'certificate. Enable development signing in the Signing & Capabilities editor.']
    blob = base64.b64encode(gzip.compress(b"abc")).decode()
    assert decode_files(f"== ./a/b x\n{blob}\n== ./c y\n{blob}\n") == {"./a/b": b"abc", "./c": b"abc"}
    two = ('to_pif: refused: an ad hoc watchOS device build, as Xcode refuses it: "A" requires a provisioning profile. x | "B" has entitlements y')
    assert linux_messages({"reason": two}) == {'"A" requires a provisioning profile. x', '"B" has entitlements y'}
    print("watch567 self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test(); sys.exit(0)
    ap = argparse.ArgumentParser(); ap.add_argument("cmd", choices=["build", "compare"]); ap.add_argument("--lane"); ap.add_argument("--work"); ap.add_argument("--sdks")
    ap.add_argument("--cells"); ap.add_argument("--ro", action="append", default=[]); ap.add_argument("--linux"); ap.add_argument("--oracle", action="append", default=[])
    ap.add_argument("--xcode-sdks", action="append", default=[]); ap.add_argument("--xcode-version", action="append", default=[]); ap.add_argument("--out")
    a = ap.parse_args()
    sys.exit(build(a) if a.cmd == "build" else compare(a))
