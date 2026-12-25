#!/usr/bin/env python3
"""3.INIX-555: build one scheme or target of any .xcodeproj or .xcworkspace on Linux (the generic recipe of `inix build`).

  build_project.py --project P.xcodeproj|P.xcworkspace (--scheme S | --target T) --platform PLATFORM [--configuration C] --work DIR [--action build|install]
                   --sdks SDKS --pkgs PKGDIR [--src-root DIR] [--ro DIR ...] [--ipa-dir DIR] [--out RESULT.json] [--setting KEY=VALUE ...]
                   [--swbuild BIN] [--developer-dir DIR] [--host-swift-bin DIR] [--swift-build BIN] [--rcodesign BIN]
                   [--bitcode-strip BIN] [--viraptor-actool BIN] [--xcode-version-plist FILE] [--launch-check warn|strict|off] [--launch-host-os V]
  build_project.py --self-test

Steps, as 3.INIX-537 corpus_build.py does them for one target (shared code in sandboxed_build.py):
  1. ingest: ingest.ingest() reads the container, WORK/plan.json (xcodeproj-plan-v1);
  2. plan: the scheme's launch target (or its one application build entry), the project that holds it, the configuration (default: the scheme's
     LaunchAction configuration, else Debug) and the triple of PLATFORM, WORK/build-plan.json; a target that does not support PLATFORM is refused;
  3. packages: SwiftPM's PIF of the packages, in the sandbox, when the target uses package products;
  4. to_pif.py: the multi-target JSON-PIF workspace, WORK/p; each --setting goes to it, an override of every target, as `xcodebuild KEY=VALUE`;
  5. swbuild in sandbox.sh (swbuild_sandboxed.sh): no network, unprivileged, IOWeight=10; WORK/dd, WORK/build.log;
  6. signing: Swift Build's CodeSign task signs ad hoc through the developer directory's rcodesign stand-in; adhoc.py checks that signature
     inside the sandbox;
  7. launch-static (INIX-607): scripts/launch-static/check.py verdict, in the sandbox, against the SDK of the triple in SDKS and its SDK version as the
     host OS (--launch-host-os V judges against host OS V instead, INIX-610), WORK/launch-static.json. A static result, never a runtime pass. warn (default) records it; strict fails the build on static-fail or when
     no SDK could be found; off skips it.
With --ipa-dir (device iOS or tvOS) the .app is also zipped to IPA_DIR/unsigned/NAME.ipa for the sign stage.
The result (xcodeproj-build-v1) is printed and written to --out: status built, refused or failed, the product, its sorted relative paths and
its Info.plist. Exit 0 built, 1 failed or refused. Tool paths default to the environment of swbuild_sandboxed.sh (SWBUILD, DEV, HOSTBIN,
SWIFT_BUILD_BIN, INIX_RCODESIGN, INIX_BITCODE_STRIP, INIX_VIRAPTOR_ACTOOL, XCODE_VERSION_PLIST). The project is untrusted: run from /, with -I.
"""
import argparse, json, os, plistlib, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "bundle"))
import ingest  # noqa: E402
from sandboxed_build import APPS, errors, find_products, package_pif, plugin_paths, product_name, product_names, run, target_sdks  # noqa: E402

# platform -> (triple, SDK of the platform, device SDK a target names in SUPPORTED_PLATFORMS or SDKROOT)
PLATFORMS = {"ios": ("arm64-apple-ios", "iphoneos", "iphoneos"), "ios-simulator": ("arm64-apple-ios-simulator", "iphonesimulator", "iphoneos"),
             "macos": ("arm64-apple-macosx", "macosx", "macosx"),
             "tvos": ("arm64-apple-tvos", "appletvos", "appletvos"), "tvos-simulator": ("arm64-apple-tvos-simulator", "appletvsimulator", "appletvos"),
             "watchos": ("arm64_32-apple-watchos", "watchos", "watchos"), "watchos-simulator": ("arm64-apple-watchos-simulator", "watchsimulator", "watchos"),
             "visionos": ("arm64-apple-xros", "xros", "xros"), "visionos-simulator": ("arm64-apple-xros-simulator", "xrsimulator", "xros")}
IPA_PLATFORMS = {"ios", "tvos"}
ENV = {"swbuild": "SWBUILD", "developer_dir": "DEV", "host_swift_bin": "HOSTBIN", "swift_build": "SWIFT_BUILD_BIN", "rcodesign": "INIX_RCODESIGN",
       "bitcode_strip": "INIX_BITCODE_STRIP", "viraptor_actool": "INIX_VIRAPTOR_ACTOOL", "xcode_version_plist": "XCODE_VERSION_PLIST"}


class Refuse(Exception): pass


def select(plan, container, scheme, target, platform, configuration):
    """Step 2: (xcodeproj path, target, configuration, triple, notes, scheme or None) for the request, or Refuse with the reason."""
    if platform not in PLATFORMS: raise Refuse(f"unknown platform {platform!r} (known: {', '.join(PLATFORMS)})")
    if bool(scheme) == bool(target): raise Refuse("give exactly one of scheme and target")
    triple, sdk, device = PLATFORMS[platform]
    base = os.path.dirname(container)  # ingest's project paths are relative to the container's directory
    projs = plan["projects"]
    notes = []
    s = None
    if scheme:
        # 3.INIX-568: a project's shared schemes and the workspace's own (workspace_schemes); the same name in both is refused
        hits = [(p, s) for p in projs for s in p["schemes"] if s["name"] == scheme and s["shared"]]
        hits += [(next((p for p in projs if s["project"] and os.path.normpath(p["path"]) == os.path.normpath(s["project"])), None), s)
                 for s in plan.get("workspace_schemes", []) if s["name"] == scheme and s["shared"]]
        if not hits and (auto := ingest.autocreated_scheme(plan, scheme)):  # 10.INIX-746: Xcode's per-target scheme, as a project with no .xcscheme file gets
            hits = [auto]; notes.append("scheme %r is the one Xcode creates for the target of that name (the project has no shared scheme of it)" % scheme)
        if not hits:
            known = sorted({s["name"] for p in projs for s in p["schemes"] if s["shared"]} | {s["name"] for s in plan.get("workspace_schemes", []) if s["shared"]})
            raise Refuse(f"no shared scheme {scheme!r} (shared schemes: {', '.join(known) or 'none'})")
        if len(hits) > 1: raise Refuse(f"scheme {scheme!r} is defined {len(hits)} times (projects and workspace); Xcode would show one of them")
        p, s = hits[0]
        if p is None: raise Refuse(f"workspace scheme {scheme!r} names a launch target in {s['project']!r}, which is not a project of the workspace")
        apps = {t["name"] for t in p["targets"] if t.get("product_type") in APPS}
        runs = [e["target"] for e in s["build_entries"] if "running" in e["for"]]
        target = s.get("launch_target") or (lambda a: a[0] if len(a) == 1 else None)([e for e in runs if e in apps])
        if not target: raise Refuse(f"scheme {scheme!r} has no launch target and not exactly one application build entry")
        configuration = configuration or s["configurations"].get("LaunchAction") or "Debug"
        other = [e for e in runs if e != target]
        if other: notes.append("scheme build entries built only as dependencies of %s: %s" % (target, ", ".join(other)))
        if s["pre_actions"] or s["post_actions"]: notes.append("scheme build pre-actions run before the build and post-actions after it, in the sandbox (3.INIX-568)")
    hits = [(p, t) for p in projs for t in p["targets"] if t["name"] == target]
    if not hits: raise Refuse(f"no target {target!r} in {os.path.basename(container)}")
    p, t = hits[0]
    configuration = configuration or "Debug"
    if configuration not in p["configurations"]: raise Refuse(f"no configuration {configuration!r} in {p['name']} (has {', '.join(p['configurations'])})")
    sdks = target_sdks(t)
    if not ({sdk, device} & sdks): raise Refuse(f"target {target!r} does not build for {platform} (its SDKs: {', '.join(sorted(sdks)) or 'none'})")
    return os.path.normpath(os.path.join(base, p["path"])), t, configuration, triple, notes, s


def xcode_lane(version_plist, sdk_manifest, triple):
    """3.INIX-568: the Xcode the build reproduces is the one of the developer directory's version.plist (Xcode 26 or 27 lane); the SDK of TRIPLE in
    the Swift SDK bundle must be of the same Xcode major, else Refuse (26 SDKs with the 27 Info.plist rules, or the reverse, would match neither)."""
    with open(version_plist, "rb") as f: v = plistlib.load(f)
    ver = v["CFBundleShortVersionString"]; major = int(ver.split(".")[0])
    root = json.load(open(sdk_manifest))["targetTriples"][triple]["sdkRootPath"]
    sdk = os.path.join(os.path.dirname(sdk_manifest), root)
    st = json.load(open(os.path.join(sdk, "SDKSettings.json")))
    if int(st["Version"].split(".")[0]) != major:
        raise Refuse(f"the SDK for {triple} is {st['Version']} and the Xcode version plist is {ver}: give the SDK bundle and developer directory of one Xcode")
    if major not in (26, 27): raise Refuse(f"Xcode {ver}: no lane (lanes: 26, 27)")
    return {"major": major, "version": ver, "build": v.get("ProductBuildVersion"), "sdk_version": st["Version"], "sdk_name": st.get("CanonicalName"), "sdk_path": sdk}


# 3.INIX-568: scheme pre- and post-actions. Xcode 26.0 and 27.0 (oracle runs in docs/research/inix-568-xcode-lanes-scheme-actions.md) run each as
# `/bin/sh -c SCRIPT_FILE` in $TMPDIR, with SCHEME_NAME, SCHEME_ACTION_NAME, WORKSPACE_PATH and RUN_DESTINATION_* set, plus every build setting
# of the EnvironmentBuildable target if there is one, plus the caller's whole environment. A pre-action that exits non-zero fails the build before
# anything is built; a post-action that exits non-zero fails it after the product was built (xcodebuild rc 65 both times).
# Here: in sandbox.sh (no network, unprivileged) with `env -i`, in the sandbox's /tmp, the derived data folder the only writable folder and the
# sources read only. The environment is the scheme variables, and for an EnvironmentBuildable the target's settings as ingest resolves them (those
# without a $ reference) plus the build locations below; nothing of the host (Xcode passes the host's environment on; inix build does not).
SHELLS = ("/bin/sh", "/bin/bash", "/bin/zsh", "/usr/bin/env")
WRAPPERS = {"app": ".app", "com.apple.product-type.framework": ".framework", "com.apple.product-type.app-extension": ".appex", "com.apple.product-type.bundle": ".bundle"}


def action_env(plan, xp, target, cfg, platform, dd, lane, container):
    sdk, device = PLATFORMS[platform][1], PLATFORMS[platform][2]
    base = os.path.dirname(container)
    hit = [(p, t) for p in plan["projects"] for t in p["targets"] if t["name"] == target]
    hit = [h for h in hit if os.path.normpath(os.path.join(base, h[0]["path"])) == xp] or hit
    if not hit: raise Refuse(f"scheme action environment target {target!r} is not a target of {os.path.basename(container)}")
    p, t = hit[0]
    r = t["resolved"].get(cfg, {}); st = (r.get(sdk) or r.get(device) or next(iter(r.values()), {"settings": {}}))["settings"]
    env = {k: v for k, v in st.items() if isinstance(v, str) and "$" not in v}
    pdir = os.path.dirname(os.path.normpath(os.path.join(base, p["path"])))
    eff = "" if sdk == "macosx" else "-" + sdk
    prod = env.get("PRODUCT_NAME", t["name"]); ext = WRAPPERS.get(APPS.get(t.get("product_type"), t.get("product_type")), "")
    products = os.path.join(dd, "Products"); bpd = os.path.join(products, cfg + eff)
    env.update(ACTION="build", CONFIGURATION=cfg, TARGET_NAME=t["name"], PROJECT_NAME=p["name"], PRODUCT_NAME=prod, PLATFORM_NAME=sdk, EFFECTIVE_PLATFORM_NAME=eff,
               SDK_NAME=lane["sdk_name"], SDKROOT=lane["sdk_path"], SRCROOT=pdir, PROJECT_DIR=pdir, PROJECT_FILE_PATH=os.path.normpath(os.path.join(base, p["path"])),
               SYMROOT=products, BUILD_DIR=products, BUILD_ROOT=products, BUILT_PRODUCTS_DIR=bpd, TARGET_BUILD_DIR=bpd, OBJROOT=os.path.join(dd, "Intermediates.noindex"),
               FULL_PRODUCT_NAME=prod + ext, EXECUTABLE_NAME=prod, ARCHS=PLATFORMS[platform][0].split("-")[0], XCODE_VERSION_MAJOR=f"{lane['major']}00",
               XCODE_PRODUCT_BUILD_VERSION=lane["build"] or "")
    if ext: env["WRAPPER_NAME"] = prod + ext
    return env


def run_actions(stage, acts, ctx, work, dd, ro, scheme_env):
    """Run one stage's scheme actions in order; a record per action (rc, log). An action whose shell is not one of SHELLS is refused, not run.
    A pre-action that exits non-zero stops the stage, as it fails the build in Xcode; the caller then does not build."""
    out = []
    os.makedirs(os.path.join(work, "scheme-actions"), exist_ok=True)
    for i, a in enumerate(acts):
        rec = {"stage": stage, "title": a["title"], "shell": a["shell"], "environment_target": a["environment_target"]}
        if a["shell"] not in SHELLS:
            out.append(dict(rec, status="refused", reason=f"shell {a['shell']!r} is not one of {', '.join(SHELLS)}")); continue
        try: env = dict(ctx(a["environment_target"]) if a["environment_target"] else {}, **scheme_env, SCHEME_ACTION_NAME=a["title"] or "")
        except Refuse as e: out.append(dict(rec, status="refused", reason=str(e))); continue
        f = os.path.join(work, "scheme-actions", f"{stage}-{i}.sh"); open(f, "w").write(a["script"] or "")
        os.makedirs(dd, exist_ok=True)
        argv = [os.path.join(HERE, "sandbox.sh"), dd, *ro, os.path.dirname(f), "--", "env", "-i", "PATH=/usr/bin:/bin", "HOME=" + os.path.expanduser("~"), "TMPDIR=/tmp",
                *[f"{k}={v}" for k, v in sorted(env.items())], "/bin/sh", "-c", 'cd "$TMPDIR" && unset OLDPWD && exec "$0" "$@"', a["shell"], f]
        try: r = run(argv, timeout=600); rc, txt = r.returncode, r.stdout + r.stderr
        except Exception as e: rc, txt = 124, f"timed out: {e}"
        log = f[:-3] + ".log"; open(log, "w").write(txt)
        out.append(dict(rec, status="ran", rc=rc, log=log, env_names=len(env)))
        if rc and stage == "pre": break
    return out


def bundle_paths(app):
    """Sorted relative paths of every file, directory and symlink under APP, as `cd APP && find . | sort` lists them (oracle537.sh)."""
    out = ["."]
    for dp, dns, fns in os.walk(app):
        for n in dns + fns: out.append("./" + os.path.relpath(os.path.join(dp, n), app))
    return sorted(out)


def info_plist(app):
    for rel in ("Info.plist", "Contents/Info.plist"):
        f = os.path.join(app, rel)
        if os.path.isfile(f):
            with open(f, "rb") as fh: return plistlib.load(fh)


def jsonable(v):
    if isinstance(v, dict): return {k: jsonable(x) for k, x in v.items()}
    if isinstance(v, list): return [jsonable(x) for x in v]
    if isinstance(v, bytes): return {"data_hex": v.hex()}
    if hasattr(v, "isoformat"): return v.isoformat()
    return v


def workspace_args(container):
    """10.INIX-794: to_pif.py --workspace for an .xcworkspace container: the workspace's other projects join the PIF (a CocoaPods Pods.xcodeproj),
    with Xcode's implicit dependencies between them (3.INIX-567/570); none for an .xcodeproj."""
    return ["--workspace", container] if container.endswith(".xcworkspace") else []


def build(a):
    container = os.path.abspath(a.project.rstrip("/"))
    res = {"schema": "xcodeproj-build-v1", "project": container, "scheme": a.scheme, "target": a.target, "platform": a.platform}
    os.makedirs(a.work, exist_ok=True)
    tools = {k: getattr(a, k) or os.environ.get(e, "") for k, e in ENV.items()}
    missing = [k for k, v in tools.items() if not v and k != "viraptor_actool"]
    if missing: return dict(res, status="refused", stage="inputs", reason="missing tool paths: " + ", ".join(missing))
    # 1. ingest
    try: plan = ingest.ingest(container)
    except OSError as e: return dict(res, status="refused", stage="ingest", reason=f"ingest: a file the project needs is not there: {e.filename}")
    json.dump(plan, open(os.path.join(a.work, "plan.json"), "w"), indent=1, sort_keys=True)
    # 2. plan
    try: xp, t, cfg, triple, notes, sch = select(plan, container, a.scheme, a.target, a.platform, a.configuration)
    except Refuse as e: return dict(res, status="refused", stage="plan", reason=str(e))
    try: lane = xcode_lane(tools["xcode_version_plist"], os.path.join(a.sdks, "darwin.artifactbundle", "swift-sdk.json"), triple)
    except Refuse as e: return dict(res, status="refused", stage="inputs", reason=str(e))
    res["xcode"] = {k: lane[k] for k in ("major", "version", "build", "sdk_version")}
    srcroot = os.path.abspath(a.src_root or os.path.dirname(container))
    res.update(target=t["name"], xcodeproj=xp, configuration=cfg, triple=triple, notes=notes, kind=APPS.get(t.get("product_type"), t.get("product_type")))
    json.dump({k: res[k] for k in ("project", "xcodeproj", "scheme", "target", "configuration", "platform", "triple", "notes")},
              open(os.path.join(a.work, "build-plan.json"), "w"), indent=1)
    env = dict(os.environ, SWBUILD=tools["swbuild"], DEV=tools["developer_dir"], HOSTBIN=tools["host_swift_bin"], SWIFT_BUILD_BIN=tools["swift_build"],
               INIX_RCODESIGN=tools["rcodesign"], INIX_BITCODE_STRIP=tools["bitcode_strip"], INIX_VIRAPTOR_ACTOOL=tools["viraptor_actool"],
               XCODE_VERSION_PLIST=tools["xcode_version_plist"])
    os.environ.update(env)  # sandboxed_build.package_pif reads HOSTBIN and SWIFT_BUILD_BIN
    repo = os.path.normpath(os.path.join(HERE, "..", ".."))
    ro = [*a.ro, tools["developer_dir"], a.sdks, repo]
    os.makedirs(a.pkgs, exist_ok=True)   # INIX-607: swbuild_sandboxed.sh binds it read only even without packages; bwrap fails on a missing path
    # 3. packages
    extra, plugin_ro = [], []
    os.makedirs(a.pkgs, exist_ok=True)  # bound read only in the sandbox even when no package is used
    if t["package_products"]:
        pif, err = package_pif(a.work, srcroot, xp, triple, a.sdks, a.pkgs, ro, srcroot)
        if err: return dict(res, status="failed", stage="packages", reason=err)
        pif, plugin_ro = plugin_paths(pif, a.work, os.path.join(a.work, "dd"), [srcroot, *ro, a.pkgs])
        extra = ["--packages", pif]
    # 4. to_pif
    pdir = os.path.join(a.work, "p")
    r = run([sys.executable, "-I", os.path.join(HERE, "to_pif.py"), "--project", xp, "--target", t["name"], "--config", cfg,
             "--sdk-manifest", os.path.join(a.sdks, "darwin.artifactbundle", "swift-sdk.json"), "--triple", triple,
             "--host-swift-bin", tools["host_swift_bin"], "--out", pdir, "--action", a.action or "build", "--xcode-major", str(lane["major"]), *workspace_args(container), *extra, *[x for kv in a.setting for x in ("--setting", kv)]], cwd="/", timeout=600)
    if r.returncode: return dict(res, status="refused", stage="to_pif", reason=(r.stderr.strip().splitlines() or ["?"])[-1])
    res["to_pif"] = r.stdout.strip()
    # 5. swbuild in the sandbox, between the scheme's pre- and post-actions (3.INIX-568)
    dd, log = os.path.join(a.work, "dd"), os.path.join(a.work, "build.log")
    if os.environ.get("INIX_REUSE_DD") != "1":
        shutil.rmtree(dd, ignore_errors=True)
    pkg_ro = [os.path.join(a.work, "pkg")] if os.path.isdir(os.path.join(a.work, "pkg")) else []  # 4.INIX-554: SwiftPM's scratch, with the binary artefacts package_pif extracted
    ctx = lambda tn: action_env(plan, xp, tn, cfg, a.platform, dd, lane, container)
    acts_ro = [srcroot, *a.ro]
    if sch:
        senv = {"SCHEME_NAME": sch["name"], "RUN_DESTINATION_DEVICE_PLATFORM_NAME": PLATFORMS[a.platform][1], **({"WORKSPACE_PATH": container} if container.endswith(".xcworkspace") else {})}
    if sch and sch["pre_actions"]:
        res["scheme_actions"] = run_actions("pre", sch["pre_actions"], ctx, a.work, dd, acts_ro, senv)
        bad = next((x for x in res["scheme_actions"] if x.get("rc")), None)
        if bad: return dict(res, status="failed", stage="scheme_action", reason=f"pre-action {bad['title']!r} exited {bad['rc']} (Xcode fails the build too)", product=None)
    r = run([os.path.join(HERE, "swbuild_sandboxed.sh"), pdir, t["name"], dd, log, srcroot, *ro, a.pkgs, *pkg_ro, *plugin_ro], env=dict(env, INIX_KEEP_DD="1"), timeout=5500)
    # 10.INIX-743: the install action (xcodebuild archive) puts the product under DSTROOT (a --setting of the caller)
    dst = next((kv.split("=", 1)[1] for kv in a.setting if kv.startswith("DSTROOT=")), None) if a.action == "install" else None
    # 10.INIX-797: Xcode's $(FULL_PRODUCT_NAME) first, the pbxproj file reference as the fallback; the same names for build and archive
    r_ = t["resolved"].get(cfg, {}); sdk_ = PLATFORMS[a.platform][1]
    tset = (r_.get(sdk_) or r_.get(PLATFORMS[a.platform][2]) or next(iter(r_.values()), {"settings": {}}))["settings"]
    names = product_names(tset, dict(kv.split("=", 1) for kv in a.setting if "=" in kv), t["name"], t.get("product_type"), pdir)
    res["product_names"] = names
    apps = find_products(dd, names, root=dst)
    res["product"] = apps[0] if apps else None
    if sch and sch["post_actions"] and not r.returncode and apps:
        res["scheme_actions"] = res.get("scheme_actions", []) + run_actions("post", sch["post_actions"], ctx, a.work, dd, acts_ro, senv)
    if r.returncode or not apps:
        return dict(res, status="failed", stage="build", rc=r.returncode,
                    errors=(["timed out after 5400 s"] if r.returncode == 124 else []) + ((errors(log)[:12] if os.path.exists(log) else [])
                            # 9.INIX-585: a log with no error lines (a CI pod failed this way with errors []) gives its last lines and stderr instead
                            or ([l for l in open(log, errors="replace").read().splitlines() if l.strip()][-6:] if os.path.exists(log) else []) + [f"rc {r.returncode}: " + r.stderr[-400:]]))
    app = apps[0]
    res["paths"], res["info_plist"] = bundle_paths(app), jsonable(info_plist(app))
    bad = next((x for x in res.get("scheme_actions", []) if x["stage"] == "post" and x.get("rc")), None)
    if bad:  # Xcode 26.0 and 27.0: the product is there and the build fails ("Run custom shell script 'TITLE'", rc 65)
        return dict(res, status="failed", stage="scheme_action", reason=f"post-action {bad['title']!r} exited {bad['rc']} (Xcode fails the build too; the product was built)")
    # 6. signing: check Swift Build's ad hoc signature in the sandbox (the bundle came from untrusted sources); with CODE_SIGNING_ALLOWED=NO (10.INIX-743,
    # as `xcodebuild CODE_SIGNING_ALLOWED=NO archive`) Xcode leaves the product unsigned, so there is nothing to check
    unsigned = "CODE_SIGNING_ALLOWED=NO" in a.setting
    chk = os.path.join(a.work, "signature.json")
    if unsigned: res["signature"] = {"check": "skipped", "reason": "CODE_SIGNING_ALLOWED=NO: unsigned, as Xcode leaves it"}
    else:
        r = run([os.path.join(HERE, "sandbox.sh"), a.work, repo, os.path.dirname(tools["rcodesign"]), "--", "python3", "-I",
                 os.path.join(repo, "scripts", "signing", "adhoc.py"), "--rcodesign", tools["rcodesign"], app], timeout=600)
        res["signature"] = {"check": "adhoc.py", "rc": r.returncode, "result": (r.stdout.strip() or r.stderr.strip())[-600:]}
        if r.returncode: return dict(res, status="failed", stage="sign", reason="ad hoc signature check failed: " + res["signature"]["result"][-300:])
        open(chk, "w").write(r.stdout)
    # 7. INIX-607: static launch readiness (scripts/launch-static/check.py verdict) against the SDK of the build; warn by default, fail with --launch-check strict
    if (a.launch_check or "warn") != "off":
        ls_out = os.path.join(a.work, "launch-static.json")
        r = run([os.path.join(HERE, "sandbox.sh"), a.work, *ro, "--", "python3", "-I", os.path.join(repo, "scripts", "launch-static", "check.py"), "verdict", app,
                 "--swift-sdks", a.sdks, "--out", ls_out, *(["--strict"] if a.launch_check == "strict" else []),
                 *(["--os", a.launch_host_os] if a.launch_host_os else [])], timeout=600)
        res["launch_static"] = {"mode": a.launch_check or "warn", "rc": r.returncode, "result": (r.stdout.strip() or r.stderr.strip())[-600:]}
        if r.returncode: return dict(res, status="failed", stage="launch-static", reason=res["launch_static"]["result"][-300:])
    if a.ipa_dir:
        if a.platform not in IPA_PLATFORMS: return dict(res, status="refused", stage="package", reason=f"ipa_dir is for device builds ({', '.join(sorted(IPA_PLATFORMS))}), not {a.platform}")
        from assemble import make_ipa
        os.makedirs(os.path.join(a.ipa_dir, "unsigned"), exist_ok=True)
        ipa = os.path.join(a.ipa_dir, "unsigned", os.path.basename(app)[:-4] + ".ipa")
        make_ipa(app, ipa); res["unsigned_ipa"] = ipa
    return dict(res, status="built")


def self_test():
    import tempfile
    repo = os.path.normpath(os.path.join(HERE, "..", ".."))
    ws = os.path.join(repo, "examples", "xcodeproj-fixtures", "Fixture.xcworkspace")
    plan = ingest.ingest(ws)
    xp, t, cfg, triple, notes, sch = select(plan, ws, "App", None, "ios-simulator", None)
    assert (os.path.basename(xp), t["name"], cfg, triple) == ("App.xcodeproj", "App", "Debug", "arm64-apple-ios-simulator"), (xp, t["name"], cfg)
    assert any("Core" in n for n in notes) and any("pre-actions run" in n for n in notes), notes
    assert select(plan, ws, "App", None, "ios", "Release")[2] == "Release"
    mx = os.path.join(repo, "examples", "xcodeproj-multi", "Multi.xcodeproj")
    mplan = ingest.ingest(mx)
    assert select(mplan, mx, None, "MultiApp", "ios-simulator", None)[1]["name"] == "MultiApp"
    # 3.INIX-568: a workspace-level scheme (examples/xcodeproj-multi/Multi.xcworkspace) and its actions
    mw = os.path.join(repo, "examples", "xcodeproj-multi", "Multi.xcworkspace")
    wplan = ingest.ingest(mw)
    xp, t, cfg, triple, notes, sch = select(wplan, mw, "MultiAppActions", None, "ios-simulator", None)
    assert (os.path.basename(xp), t["name"], cfg, sch["level"]) == ("Multi.xcodeproj", "MultiApp", "Debug", "workspace") and len(sch["pre_actions"]) == 1
    lane = {"major": 27, "build": "27A266a", "sdk_name": "iphonesimulator27.0", "sdk_path": "/sdk"}
    e = action_env(wplan, xp, "MultiApp", "Debug", "ios-simulator", "/dd", lane, mw)
    assert (e["BUILT_PRODUCTS_DIR"], e["FULL_PRODUCT_NAME"], e["EFFECTIVE_PLATFORM_NAME"], e["SRCROOT"], e["OBJROOT"]) == \
        ("/dd/Products/Debug-iphonesimulator", "MultiApp.app", "-iphonesimulator", os.path.dirname(xp), "/dd/Intermediates.noindex"), e
    assert not any("$" in v for v in e.values())
    # 10.INIX-794: a workspace container goes to to_pif.py as --workspace, so its other projects (a CocoaPods Pods.xcodeproj) join the PIF and the
    # app's link of Pods_App.framework becomes Xcode's implicit dependency on that target; a project container adds nothing
    assert workspace_args(mw) == ["--workspace", mw] and workspace_args(mx) == [], (workspace_args(mw), workspace_args(mx))
    with tempfile.TemporaryDirectory() as d:
        assert run_actions("pre", [{"title": "x", "script": "true", "shell": "/usr/bin/python3", "environment_target": None}], None, d, d, [], {})[0]["status"] == "refused"
    for args, want in (((plan, ws, "Nope", None, "ios", None), "no shared scheme 'Nope'"), ((mplan, mx, None, "MultiApp", "macos", None), "does not build for macos"),
                       ((mplan, mx, None, "Nope", "ios", None), "no target 'Nope'"), ((mplan, mx, None, "MultiApp", "ios", "Beta"), "no configuration 'Beta'"),
                       ((mplan, mx, "S", "MultiApp", "ios", None), "exactly one"), ((mplan, mx, None, "MultiApp", "android", None), "unknown platform")):
        try: select(*args); raise AssertionError("expected refusal: " + want)
        except Refuse as e: assert want in str(e), (want, e)
    with tempfile.TemporaryDirectory() as d:
        app = os.path.join(d, "X.app"); os.makedirs(os.path.join(app, "Frameworks"))
        with open(os.path.join(app, "Info.plist"), "wb") as f: plistlib.dump({"CFBundleExecutable": "X", "B": b"\x01"}, f)
        assert bundle_paths(app) == [".", "./Frameworks", "./Info.plist"] and jsonable(info_plist(app))["B"] == {"data_hex": "01"}
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    for n in ("action", "project", "scheme", "target", "platform", "configuration", "work", "sdks", "pkgs", "src-root", "ipa-dir", "out", "launch-check", "launch-host-os", *[k.replace("_", "-") for k in ENV]):
        ap.add_argument("--" + n)
    ap.add_argument("--ro", action="append", default=[]); ap.add_argument("--setting", action="append", default=[])
    a = ap.parse_args()
    if a.self_test: self_test(); sys.exit(0)
    for n in ("project", "platform", "work", "sdks", "pkgs"):
        if not getattr(a, n): ap.error(f"--{n} is required")
    if a.launch_check not in (None, "warn", "strict", "off"): ap.error("--launch-check must be warn, strict or off")
    a.work, a.sdks, a.pkgs = (os.path.abspath(x) for x in (a.work, a.sdks, a.pkgs))
    if a.ipa_dir: a.ipa_dir = os.path.abspath(a.ipa_dir)
    res = build(a)
    text = json.dumps(res, indent=1, sort_keys=True) + "\n"
    if a.out: open(a.out, "w").write(text)
    print(json.dumps({k: res.get(k) for k in ("status", "stage", "target", "configuration", "triple", "product", "reason", "errors") if res.get(k) is not None}))
    sys.exit(0 if res["status"] == "built" else 1)
