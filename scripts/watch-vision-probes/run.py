#!/usr/bin/env python3
"""7.INIX-215 (watchOS) and 7.INIX-216 (visionOS): cross-build the shared 5.INIX-024, 025 and 026 probes (plus the 7.INIX-290 app-groups, universal-links and storekit probes on both platforms and healthkit, system-stat and uikit-nstexttable on visionOS, the 7.INIX-337 system-stat and uikit-nstexttable probes on watchOS and the 7.INIX-338 watchconnectivity and storyboard probes on visionOS) for watchOS (arm64_32, arm64, simulator) and
visionOS (device, simulator) against the stable (Xcode 27.1 image) SDKs on x86-64 Linux, assemble unsigned bundles, assert them and write two evidence-v1 records.
Nothing is executed on Apple.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
    python3 -I scripts/watch-vision-probes/run.py --downloads DIR --work DIR --repo REPO --plugin AppleMacrosPlugin --viraptor-actool BIN --out-dir DIR [--schema FILE]

Per probe and target: swiftc, ld64.lld link, scripts/bundle/assemble.py, assertions.py. Where the 5.INIX-201 SDK availability file says the API is unavailable on the
platform, the compile must fail with the compiler's own "unavailable" or "no such module" diagnostic; that is an expected-unavailability negative test, not a pass.
The record must come from a clean committed tree (--allow-dirty for trial runs).
"""
import argparse, glob, hashlib, json, os, platform as host, plistlib, shutil, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
from lld_path import ld64_lld  # noqa: E402
import assertions, probes as P  # noqa: E402
import importlib.util  # noqa: E402

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
FLAGS = ["-swift-version", "6", "-parse-as-library", "-Xfrontend", "-enable-cross-import-overlays"]  # swift-driver on Linux omits the overlays flag (6.INIX-160)


def load(name, path):
    s = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def tree_sha(path):
    if os.path.isfile(path):
        return sha(path)
    h = hashlib.sha256()
    for dp, dn, fn in sorted(os.walk(path)):
        dn.sort()
        for x in sorted(fn):
            p = os.path.join(dp, x)
            h.update(os.path.relpath(p, path).encode() + sha(p).encode())
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "work", "repo", "plugin", "out-dir"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--schema")
    ap.add_argument("--allow-dirty", action="store_true")
    ap.add_argument("--only", default="", help="comma-separated target ids or probe ids (trial runs)")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--macro-server", default=os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer"), help="open reimplementation of Apple's macro plugins (3.INIX-016/085); read only")
    ap.add_argument("--viraptor-actool", default=os.environ.get("INIX_VIRAPTOR_ACTOOL"), help="viraptor/actool binary for the actool stand-in (4.INIX-078)")
    a = ap.parse_args()
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    if git("status", "--porcelain") and not a.allow_dirty:
        sys.exit("refusing to write evidence from a dirty tree")
    SW, LLVM = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr", f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    sdk = lambda n: f"{DL}/xcode-27-cirrus/sdks/{n}.platform/Developer/SDKs/{n}.sdk"
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/out"); os.makedirs(a.out_dir, exist_ok=True)
    named = [(os.path.abspath(v), "$" + k.upper()) for k, v in (("plugin", a.plugin), ("macro_server", a.macro_server), ("viraptor_actool", a.viraptor_actool)) if v]

    def scrub(s):
        for v, n in named:
            s = s.replace(v, n)
        return s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")
    lock = threading.Lock()
    cmds, outs, neg = [], [], []
    pcheck = load("persist_net_check", f"{REPO}/scripts/persist-net/check.py")
    pcommon = load("persist_net_common", f"{REPO}/scripts/persist-net/common.py")
    avail = json.load(open(f"{REPO}/docs/research/inix-201-sdk-availability.json"))
    state = lambda row, label: avail[row]["cells"][label.lower()]["state"] if row in avail else "available"  # shortcut: storyboard has no 201 row, the CSV says visionOS 1.0; upgrade when 201 covers it

    def run(cid, argv, cwd=None):
        t = now()
        p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=2400, cwd=cwd)
        log = scrub(p.stdout + p.stderr)
        open(f"{W}/logs/{cid}.log", "w").write(log)
        with lock:
            cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
            print(f"{cid}: exit {p.returncode}", flush=True)
        return p, log

    def output(oid, path):
        with lock:
            outs.append({"id": oid, "path": os.path.relpath(path, W), "sha256": tree_sha(path)})

    # Minimal Swift resource dir (as scripts/ui-probes/run.py).
    RES = f"{W}/swift-res/lib/swift"
    os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))

    def swiftc(tid, macros):
        t = P.TARGETS[tid]
        plug = {"swiftui": f"{a.macro_server}#SwiftUIMacros", "swiftdata": f"{a.plugin}#SwiftDataMacros,FoundationMacros", None: None}[macros]
        return [f"{SW}/bin/swiftc", "-target", t["triple"], "-sdk", sdk(t["sdk"]), "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                "-module-cache-path", f"{W}/mc-{t['sdk']}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{t['sdk']}", *FLAGS, *(["-load-plugin-executable", plug] if plug else [])]

    # ------------------------------------------------------------ shared resources (res-*)
    ex = f"{REPO}/examples"
    model = f"{ex}/appletools-fixtures/Fixture.xcdatamodeld"
    run("res-momd", ["python3", "-I", f"{REPO}/scripts/appletools/coredata.py", "compile", model, f"{W}/res/Fixture.momd"])
    run("res-cdm", ["python3", "-I", f"{REPO}/scripts/appletools/coredata.py", "infer", f"{model}/Fixture.xcdatamodel/contents", f"{model}/Fixture 2.xcdatamodel/contents", f"{W}/res/Fixture-1to2.cdm"])
    run("res-coreml", ["python3", "-I", f"{REPO}/scripts/appletools/coreml.py", f"{ex}/appletools-fixtures/Tiny.mlmodel", f"{W}/res"])
    L10N = f"{REPO}/scripts/l10n/l10n.py"
    run("res-xcstrings", ["python3", "-I", L10N, "xcstrings", f"{ex}/ui-probes/resources/Localizable.xcstrings", f"{W}/res/lproj"])
    run("res-privacy", ["python3", "-I", L10N, "privacy", f"{W}/res/privacy-report.plist", f"{ex}/ui-probes/resources/PrivacyInfo.xcprivacy"])
    run("res-storyboard", ["python3", "-I", f"{REPO}/scripts/swiftbuild/standins/ibtool.py", "--compile", f"{W}/res/Main.storyboardc", f"{ex}/ib-fixtures/ios/Main.storyboard"])  # 4.INIX-019 iOS shape, not an xros document
    run("res-keys", ["python3", "-I", f"{REPO}/scripts/ui-probes/validate_keys.py"])
    metal_ok = False
    if any(p["id"] == "mh-metal" for p in P.probes(REPO)) and (not a.only or "mh-metal" in a.only.split(",") or "vision" in a.only):
        metal_ok = run("res-metal-visionos", ["python3", "-I", f"{REPO}/scripts/appletools/msl.py", "compile", f"{ex}/media-hw-probes/probes/metal/Probe.metal",
                                              f"{W}/res/visionos.metallib", "xros27"])[0].returncode == 0
    # Asset catalogues through the 4.INIX-078 stand-in. watchOS goes through scripts/assets/watchcar.py (4.INIX-141), visionOS through scripts/assets/visioncar.py (7.INIX-289, 7.INIX-312).
    # visionOS catalogue: the examples/visionos-lab app icon plus the image set and colour set of examples/asset-fixtures/visionos.xcassets.
    cat = f"{W}/res/Assets.xcassets"
    shutil.copytree(f"{ex}/visionos-lab/Assets.xcassets", cat)
    for s in ("Image-Vision.imageset", "Colour-Vision.colorset"):
        shutil.copytree(f"{ex}/asset-fixtures/visionos.xcassets/{s}", f"{cat}/{s}")
    assets = {}
    for tid, t in P.TARGETS.items():
        od = f"{W}/res/assets-{tid}"
        os.makedirs(od)
        watch = t["label"] == "watchOS"  # the watch lab catalogue holds the app icon and complication set the watch writer supports
        dev = ["--target-device", "watch", "--app-icon", "AppIcon", "--complication", "Complication"] if watch else ["--target-device", "reality", "--app-icon", "AppIcon"]
        p, _ = run(f"res-assets-{tid}", ["python3", "-I", f"{REPO}/scripts/swiftbuild/standins/actool.py", f"{ex}/watchos-lab/Assets.xcassets" if watch else cat, "--compile", od, "--platform", t["plat"],
                                         "--minimum-deployment-target", t["minos"], *dev, "--output-partial-info-plist", f"{od}/partial.plist"])
        assets[tid] = f"{od}/Assets.car" if p.returncode == 0 and os.path.isfile(f"{od}/Assets.car") else None

    sc = {}  # per-target compiler-rt shim (the Linux toolchain has no Darwin compiler-rt: 3.INIX-028)
    for tid, t in P.TARGETS.items():
        sc[tid] = f"{W}/out/shim-{tid}.o"
        extra = ["-fno-objc-msgsend-selector-stubs", "-fno-objc-msgsend-class-selector-stubs"] if t["triple"].startswith("arm64_32") else []  # ld64.lld has no arm64_32 stubs (INIX-140)
        run(f"shim-{tid}-compile", [f"{LLVM}/clang", "-target", t["triple"], "-isysroot", sdk(t["sdk"]), *extra, "-c", f"{ex}/api-canaries/src/compiler_rt_shim.c", "-o", sc[tid]])

    # ------------------------------------------------------------ one build = compile, link, assemble, assert
    def build(pr, tid):
        t = P.TARGETS[tid]
        bid = f"{pr['id']}-{tid}"
        s = sdk(t["sdk"])
        want = state(pr["rows"][0], t["label"])
        obj, exe = f"{W}/out/{bid}.o", f"{W}/out/{bid}"
        r = dict(id=bid, probe=pr["id"], target=tid, label=t["label"], rows=pr["rows"], expect=want, compile="fail", link="not_run", package="not_run", status="fail", note="")
        c, log = run(f"{bid}-compile", [*swiftc(tid, pr["macros"]), "-module-name", "Probe", "-wmo", "-c", *pr["srcs"], "-o", obj])
        if want == "unavailable":
            good = c.returncode != 0 and any(x in log for x in P.UNAVAILABLE)
            r.update(status="unavailable" if good else "fail", compile="unavailable" if good else "fail", note=next((l for l in log.splitlines() if "error:" in l), "")[:200] if good else "compiled although the SDK marks the API unavailable" if c.returncode == 0 else "failed without an unavailability diagnostic")
            with lock:
                neg.append({"id": f"neg-unavailable-{bid}", "stage": "compile", "description": f"{t['label']}: {pr['id']} must not compile ({pr['rows'][0]} is unavailable in the 27.0 SDK)", "command_id": f"{bid}-compile",
                            "expected_failure": "unavailable", "result": "pass" if good else "fail"})
            return r
        if c.returncode != 0:
            r["note"] = next((l for l in log.splitlines() if "error:" in l), "")[:200]
            return r
        r["compile"] = "pass"; output(f"{bid}-obj", obj)
        fw = pr["fw"]
        l, log = run(f"{bid}-link", [f"{LLVM}/clang", "-target", t["triple"], "-isysroot", s, f"--ld-path={ld64_lld(LLVM, t['triple'])}", "-mlinker-version=1000", obj, sc[tid], f"-L{s}/usr/lib/swift",
                                     *[x for f in fw for x in ("-framework", f)], *pr["link"], "-o", exe])
        if l.returncode != 0:
            r.update(link="fail", note=next((x for x in log.splitlines() if "error" in x), "")[:200])
            return r
        r["link"] = "pass"; output(bid, exe)
        # bundle
        bdir = f"{W}/out/bundles/{bid}"
        os.makedirs(bdir)
        info, res, privacy = {}, [], None
        if pr["group"] == "persist-net":
            info = pcommon.info_extra(); privacy = f"{ex}/persist-net/resources/PrivacyInfo.xcprivacy"
            res = [f"{W}/res/{x}" for x in pr["res"]]
        elif pr["group"] == "media-hw":
            info = dict(json.load(open(f"{ex}/media-hw-probes/probes.json"))["apis"][[a_["id"] for a_ in json.load(open(f"{ex}/media-hw-probes/probes.json"))["apis"]].index(pr["id"][3:])]["usage"])
            stage = f"{bdir}/_stage"
            for n in pr["res"]:
                src = f"{W}/res/{n}" if n != "default.metallib" else f"{W}/res/visionos.metallib"
                os.makedirs(stage, exist_ok=True)
                shutil.copytree(src, f"{stage}/{n}") if os.path.isdir(src) else shutil.copy(src, f"{stage}/{n}")
                res.append(f"{stage}/{n}")
        elif pr["group"] == "vision-extra":
            info = dict(pr.get("info", {}))
            res = [f"{W}/res/{n}" for n in pr["res"]]
        else:
            if "lproj" in pr["res"]:
                info["CFBundleLocalizations"] = assertions.LANGS
                stage = f"{bdir}/_stage"
                shutil.copytree(f"{W}/res/lproj", stage)
                res = sorted(glob.glob(f"{stage}/*.lproj"))
                privacy = f"{ex}/ui-probes/resources/PrivacyInfo.xcprivacy"
        spec = {"kind": "app", "platform": t["plat"], "name": "Probe", "bundle_id": "uk.co.dynacom.inix.sharedprobe", "executable": exe, "min_os": t["minos"],
                "sdk": {"canonical": t["plat"] + P.SDKV, "version": P.SDKV}, "info": info, "resources": res, **({"privacy": privacy} if privacy else {}),
                **({"assets_car": assets[tid]} if "Assets.car" in pr["res"] and assets[tid] else {})}
        if t["label"] == "watchOS":
            spec["info"] = {**spec["info"], "WKWatchOnly": True}  # a standalone watch app, as scripts/watchos-lab: with WKRunsIndependentlyOfCompanionApp instead the watchOS 26.0 simulator refuses to install it (10.INIX-396: "Missing WKCompanionAppBundleIdentifier")
        json.dump(spec, open(f"{bdir}/spec.json", "w"))
        asm, log = run(f"{bid}-assemble", ["python3", "-I", f"{REPO}/scripts/bundle/assemble.py", f"{bdir}/spec.json", bdir])
        if asm.returncode != 0:
            r.update(package="fail", note=next((x for x in log.splitlines() if x.strip()), "")[-200:])
            return r
        app = f"{bdir}/Probe.app"
        output(f"{bid}-app", app)
        checks = assertions.assert_bundle(app, t, fw, usage=pr.get("usage", []), lproj="lproj" in pr["res"], assets=bool(assets[tid]) and "Assets.car" in pr["res"],
                                          files=[x for x in pr["res"] if x not in ("lproj", "Assets.car", "PrivacyInfo.xcprivacy")])
        if pr["group"] == "persist-net":
            reqs = pcheck.requirements("".join(open(x, encoding="utf-8").read() for x in pr["srcs"]), "ios")
            ents = pcommon.entitlements("ios")
            for e in pcheck.check_requirements(reqs, plistlib.load(open(f"{app}/Info.plist", "rb")), ents, plistlib.load(open(f"{app}/PrivacyInfo.xcprivacy", "rb")), "ios"):
                checks[e] = False
            for kind, key, _ in reqs:
                checks.setdefault(f"{kind} {key}", True)
        bad = [k for k, v in checks.items() if not v]
        with lock:
            open(f"{W}/logs/{bid}-assert.log", "w").write("\n".join(("ok   " if v else "FAIL ") + k for k, v in checks.items()))
            cmds.append({"id": f"{bid}-assert", "argv": ["python3", "-I", "scripts/watch-vision-probes/assertions.py", f"$WORK/out/bundles/{bid}/Probe.app"], "exit_code": 1 if bad else 0, "started_utc": now(),
                         "log_sha256": hashlib.sha256(open(f"{W}/logs/{bid}-assert.log", "rb").read()).hexdigest(), "log_sanitised": True})
        r.update(package="fail" if bad else "pass", status="fail" if bad else "pass", note="; ".join(bad)[:200])
        return r

    jobs = [(pr, tid) for pr in P.probes(REPO) for tid in P.TARGETS if P.TARGETS[tid]["label"] in pr.get("labels", [P.TARGETS[tid]["label"]]) and (not a.only or tid in a.only.split(",") or pr["id"] in a.only.split(",") or pr["group"] in a.only.split(","))]
    with ThreadPoolExecutor(a.jobs) as ex_:
        results = sorted(ex_.map(lambda j: build(*j), jobs), key=lambda r: r["id"])
    cmds.sort(key=lambda c: c["id"]); outs.sort(key=lambda o: o["id"]); neg.sort(key=lambda n: n["id"])
    json.dump(results, open(f"{a.out_dir}/shared-probes-results.json", "w"), indent=1)
    return finish(a, W, DL, REPO, SW, LLVM, env, results, cmds, outs, neg, assets, git, sha_tree=tree_sha)


def finish(a, W, DL, REPO, SW, LLVM, env, results, cmds, outs, neg, assets, git, sha_tree):
    ns = lambda why, st="not_run": {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    insp = {e["sdk"].split("/")[0].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    ver = plistlib.load(open(f"{DL}/xcode-27-cirrus/meta/version.plist", "rb"))
    assert ver["ProductBuildVersion"] == "27A9275", ver
    tool = lambda name, argv, path: {"name": name, "version": next(iter((subprocess.run(argv, capture_output=True, text=True, env=env).stdout or "?").splitlines()), "?").strip(), "sha256": sha(path)}
    h = hashlib.sha256()
    for d in ("persist-net", "media-hw-probes", "ui-probes", "../scripts/watch-vision-probes/sources"):
        for root, _, fs in sorted(os.walk(f"{REPO}/examples/{d}")):
            if ".build" in root:
                continue
            for f in sorted(fs):
                h.update(open(os.path.join(root, f), "rb").read())
    code = 0
    for fam, inv_id, labels in (("215", "INIX-215", "watchOS"), ("216", "INIX-216", "visionOS")):
        tids = [t for t, v in P.TARGETS.items() if v["family"] == fam]
        rs = [r for r in results if r["target"] in tids]
        if not rs:
            continue
        ids = {r["id"] for r in rs}
        of = lambda cid: any(cid.endswith("-" + t) or f"-{t}-" in cid for t in tids)
        fcmds = [c for c in cmds if c["id"].startswith("res-") or of(c["id"])]
        fouts = [o for o in outs if of(o["id"])]
        fneg = [n for n in neg if n["id"].removeprefix("neg-unavailable-") in ids]
        # Unavailability negatives for an API the SDK file calls available are not possible; mutated-bundle negatives follow.
        fneg += mutation_negatives(a, W, REPO, LLVM, rs, tids, fcmds)
        allok = all(r["status"] in ("pass", "unavailable") for r in rs) and all(n["result"] == "pass" for n in fneg) and all(c["exit_code"] == 0 for c in fcmds if c["id"].startswith("res-"))
        okc = lambda suffix: [c["id"] for c in fcmds if c["id"].endswith(suffix) and c["exit_code"] == 0]
        S = lambda cids, oids, why: {"status": "pass" if allok else "fail", "command_ids": cids if allok else [], "output_ids": oids if allok else [], **({} if allok else {"reason": why})}
        cover = {}
        for r in rs:
            if r["status"] == "unavailable":
                continue
            for row in r["rows"]:
                for ass in ("compile", "link", "package"):
                    res_ = r[ass] if r[ass] != "not_run" else "fail"
                    k = (row, r["label"], ass)
                    prev = cover.get(k)
                    cover[k] = "fail" if res_ == "fail" or prev == "fail" else "pass"
        # asset-catalog: only a built Assets.car counts as a pass
        for tid in tids:
            if not assets.get(tid):
                for ass in ("compile", "link", "package"):
                    cover[("asset-catalog", P.TARGETS[tid]["label"], ass)] = "not_run"
        cov = [{"csv_id": k[0], "platform": k[1], "assertion": k[2], "result": v} for k, v in sorted(cover.items())]
        stages = {"source_inspection": ns("builds only; no source-only claim"),
                  "compile": S(okc("-compile"), [o["id"] for o in fouts if o["id"].endswith("-obj")], "a probe failed to compile"),
                  "link": S(okc("-link"), [o["id"] for o in fouts if not o["id"].endswith(("-obj", "-app"))], "a probe failed to link"),
                  "resource_processing": S([c["id"] for c in fcmds if c["id"].startswith("res-") and c["exit_code"] == 0] + okc("-assemble"), [o["id"] for o in fouts if o["id"].endswith("-app")], "a resource or assembly step failed"),
                  "packaging": S(okc("-assert"), [o["id"] for o in fouts if o["id"].endswith("-app")], "a bundle assertion failed"),
                  "signing": ns("bundles are unsigned; no entitlement is embedded or matched to a profile"),
                  "runtime": ns(f"no Apple device, simulator or hardware host: no probe was executed on {labels}, so no request, store, keychain, crypto, UI, accessibility, capture, location, Bluetooth or motion behaviour is verified", "unverified"),
                  "distribution": ns("no distribution identity or service used", "unverified")}
        built = sum(r["status"] == "pass" for r in rs); un = sum(r["status"] == "unavailable" for r in rs)
        ev = {"schema_version": "evidence-v1", "investigation_id": inv_id, "created_utc": now(),
              "host": {"os": "Linux", "arch": "x86_64", "kernel": host.release(), "apple_build_execution": False},
              "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
              "tools": [tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"),
                        tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc")],
              "inputs": [*[{"id": f"{n.lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[n], "produced_on": "linux-x86_64",
                            "provenance": {"origin": "Xcode 27.1 (27A9275) SDK extracted from the public third-party Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json",
                                           "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}} for n in sorted({P.TARGETS[t]["sdk"] for t in tids})],
                         {"id": "shared-probe-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                          "provenance": {"origin": "examples/persist-net, examples/media-hw-probes, examples/ui-probes and scripts/watch-vision-probes/sources (concatenated file contents in path order)", "retrieved_utc": now(), "authenticated": False}}],
              "commands": fcmds, "outputs": fouts, "stages": stages, "negative_tests": fneg, "coverage": cov,
              "conclusion": {"result": "partial" if allok else "fail",
                             "statement": f"{built} of {len(rs)} probe builds for {labels} ({', '.join(tids)}) compiled, linked, were assembled unsigned and passed the Mach-O, Info.plist, usage-string and resource assertions; {un} more failed to compile with the compiler's own unavailability diagnostic where the 27.0 SDK marks the API unavailable. Nothing was executed."}}
        out = f"{a.out_dir}/inix-{fam}-evidence.json"
        json.dump(ev, open(out, "w"), indent=1); open(out, "a").write("\n")
        if a.schema:
            import jsonschema
            jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev)
            print("schema ok", out)
        print(f"== {labels}: built {built}, expected-unavailable {un}, failed {[r['id'] for r in rs if r['status'] == 'fail']}")
        print("negatives:", [(n["id"], n["result"]) for n in fneg if n["result"] != "pass"] or "all pass")
        code |= 0 if allok else 1
    return code


def mutation_negatives(a, W, REPO, LLVM, rs, tids, fcmds):
    """Mutated copies of good bundles must be rejected by assertions.py (one case per kind of check)."""
    out = []
    for tid in tids:
        t = P.TARGETS[tid]
        pr_by = {p["id"]: p for p in P.probes(REPO)}
        cases = [("mh-corelocation", "missing-usage-string", lambda app: _edit(f"{app}/Info.plist", lambda d: d.pop("NSLocationWhenInUseUsageDescription")), "NSLocationWhenInUseUsageDescription is a non-empty string"),
                 ("pn-coredata", "missing-model", lambda app: shutil.rmtree(f"{app}/Fixture.momd"), "resource Fixture.momd present"),
                 ("ui-swiftui-res", "missing-lproj", lambda app: shutil.rmtree(f"{app}/fr.lproj"), "lproj set is ar, en, fr, ja")]
        for pid, mid, fn, want in cases:
            good = next((r for r in rs if r["id"] == f"{pid}-{tid}" and r["status"] == "pass"), None)
            if not good:
                continue
            dst = f"{W}/out/mut/{mid}-{tid}"
            shutil.copytree(f"{W}/out/bundles/{pid}-{tid}", dst)
            fn(f"{dst}/Probe.app")
            pr = pr_by[pid]
            checks = assertions.assert_bundle(f"{dst}/Probe.app", t, pr["fw"], usage=pr.get("usage", []), lproj="lproj" in pr["res"], files=[x for x in pr["res"] if x not in ("lproj", "Assets.car", "PrivacyInfo.xcprivacy")])
            failed = [k for k, v in checks.items() if not v]
            cid = f"neg-{mid}-{tid}"
            open(f"{W}/logs/{cid}.log", "w").write("\n".join("FAIL " + k for k in failed))
            fcmds.append({"id": cid, "argv": ["python3", "-I", "scripts/watch-vision-probes/assertions.py", f"$WORK/out/mut/{mid}-{tid}/Probe.app"], "exit_code": 1 if failed else 0, "started_utc": now(),
                          "log_sha256": hashlib.sha256("\n".join("FAIL " + k for k in failed).encode()).hexdigest(), "log_sanitised": True})
            out.append({"id": cid, "stage": "packaging", "description": f"{t['label']} {tid}: {pid} bundle with {mid.replace('-', ' ')} must be rejected", "command_id": cid, "expected_failure": want, "result": "pass" if want in failed else "fail"})
    return out


def _edit(path, fn):
    d = plistlib.load(open(path, "rb")); fn(d); plistlib.dump(d, open(path, "wb"), fmt=plistlib.FMT_BINARY)


if __name__ == "__main__":
    sys.exit(main())
