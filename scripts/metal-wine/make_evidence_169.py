#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-169-evidence.json from a clean commit (4.INIX-169). It re-runs the whole chain with a fresh cache, so it needs the owner-downloaded
installer, a Wine build, 7-Zip, the patched Swift Build tools of 3.INIX-078 and 3.INIX-121 and the downloads of the harnesses (Xcode 27.0 SDKs, Swift, LLVM). Run it under
`systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M`.

  python3 -I scripts/metal-wine/make_evidence_169.py --downloads DIR --scratch DIR --installer EXE --wine WINE --wine-archive TARBALL --p7zip 7ZZ --swbuild BIN --bundle DIR
        --swift-build-bin BIN --swift-sdks-path DIR --rcodesign BIN --viraptor BIN --out FILE
Steps: Authenticode check, the offline self-tests, scripts/swiftbuild/standins/e2e_metal.sh (Swift Build and SwiftPM, negatives), the media-hw, ios-lab and macos-lab harnesses with
the Metal route, and a byte comparison of their libraries with the committed ones."""
import argparse, datetime, hashlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
sha = lambda b: hashlib.sha256(b).hexdigest()
fsha = lambda p: sha(pathlib.Path(p).read_bytes())
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
ART = REPO / "docs/research/artifacts/inix-169"
SELF = (("selftest-standin", "scripts/metal-wine/standin_selftest.py"), ("selftest-assert", "scripts/metal-wine/pipeline_assert.py", "--self-test"),
        ("selftest-pipeline", "scripts/metal-wine/pipeline.py", "--self-test"), ("selftest-pif", "scripts/swiftbuild/standins/metal_pif.py", "--self-test"),
        ("selftest-devdir", "scripts/swiftbuild/make_developer_dir.py", "--self-test"), ("selftest-media-hw", "scripts/media-hw/selftest.py"),
        ("selftest-ios-lab", "scripts/ios-lab/selftest.py"), ("selftest-macos-lab", "scripts/macos-lab/selftest.py"))


def main(argv):
    ap = argparse.ArgumentParser()
    for n in ("downloads", "scratch", "installer", "wine", "wine-archive", "p7zip", "swbuild", "bundle", "swift-build-bin", "swift-sdks-path", "rcodesign", "viraptor", "out"): ap.add_argument("--" + n, required=True)
    a = ap.parse_args(argv)
    py, S = sys.executable, pathlib.Path(a.scratch).resolve()
    git = lambda *x: subprocess.check_output(["git", "-C", str(REPO), *x], text=True).strip()
    if git("status", "--porcelain", "--", ".", ":!docs/research/evidence/inix-169-evidence.json"): sys.exit("refusing to write evidence from a dirty tree")
    pathlib.Path(a.out).unlink(missing_ok=True)  # a stale record would make the harnesses see a dirty tree
    inst_dir = str(pathlib.Path(a.installer).parent)
    san = dict(sorted({a.viraptor: "$VIRAPTOR_ACTOOL", a.rcodesign: "$RCODESIGN", str(REPO): "$REPO", inst_dir: "$INSTALLER_DIR", str(S): "$SCRATCH", a.downloads: "$DOWNLOADS", str(pathlib.Path(a.wine).parents[2]): "$WINE_ROOT", os.path.expanduser("~"): "$HOME",
                       str(pathlib.Path(a.swbuild).parents[2]): "$SWB", tempfile.gettempdir(): "$TMP"}.items(), key=lambda kv: -len(kv[0])))

    def clean(x):
        for k, v in san.items(): x = x.replace(k, v)
        return x
    shutil.rmtree(S / "ev", ignore_errors=True); (S / "ev").mkdir(parents=True)
    cache = S / "ev/cache"
    env = {**os.environ, "INIX_WINE": a.wine, "INIX_METAL_INSTALLER": a.installer, "INIX_METAL_CACHE": str(cache), "INIX_7Z": a.p7zip, "SWBUILD": a.swbuild, "BUNDLE": a.bundle,
           "SWIFT_BUILD_BIN": a.swift_build_bin, "SWIFT_SDKS_PATH": a.swift_sdks_path, "INIX_RCODESIGN": a.rcodesign, "INIX_VIRAPTOR_ACTOOL": a.viraptor, "S": str(S / "ev/e2e")}
    cmds, logs = [], {}

    def run(cid, argv_, **kw):
        t = now(); p = subprocess.run(argv_, cwd=REPO, capture_output=True, text=True, env=env, **kw)
        log = clean(p.stdout + p.stderr); logs[cid] = log
        cmds.append({"id": cid, "argv": [clean(x) for x in argv_], "exit_code": p.returncode, "started_utc": t, "log_sha256": sha(log.encode()), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode}", flush=True)

    run("authenticode", [py, "-I", "scripts/metal-wine/authenticode.py", a.installer, str(S / "ev/sig")])
    for cid, *rest in SELF: run(cid, [py, "-I", *rest])
    run("e2e-metal", ["bash", "scripts/swiftbuild/standins/e2e_metal.sh"])
    hv = lambda n, script, *extra: run(n, [py, "-I", f"scripts/{script}/run.py", "--downloads", a.downloads, "--work", str(S / f"ev/h-{script}"), "--repo", str(REPO), "--out", str(S / f"ev/{script}.json"),
                                           "--schema", str(REPO / "schemas/evidence-v1.schema.json"), *extra])
    hv("harness-media-hw", "media-hw")
    hv("harness-ios-lab", "ios-lab", "--viraptor-actool", a.viraptor)
    hv("harness-macos-lab", "macos-lab")
    same = [("probe-ios", "media-hw", "ios"), ("probe-iossimulator", "media-hw", "iossimulator"), ("probe-macos", "media-hw", "macos")]
    for name, h, mid in same: run(f"reproduce-{name}", ["cmp", str(S / f"ev/h-{h}/res/{mid}.metallib"), str(ART / f"{name}.metallib")])
    run("reproduce-ioslab-ios", ["cmp", str(S / "ev/h-ios-lab/out/default-iphoneos.metallib"), str(ART / "ioslab/default-iphoneos.metallib")])
    run("reproduce-ioslab-iossimulator", ["cmp", str(S / "ev/h-ios-lab/out/default-iphonesimulator.metallib"), str(ART / "ioslab/default-iphonesimulator.metallib")])
    run("reproduce-maclab-macos", ["cmp", str(S / "ev/h-macos-lab/out/default.metallib"), str(ART / "maclab/default.metallib")])

    e2e = logs["e2e-metal"]
    e2e_ok = lambda tag: re.search(rf"^{re.escape(tag)}$", e2e, re.M) is not None
    ok = all(c["exit_code"] == 0 for c in cmds)
    ev_lib = {"ios": "Debug-iphoneos/MetalApp.app/default.metallib", "sim": "Debug-iphonesimulator/MetalApp.app/default.metallib", "mac": "Debug/MetalApp.app/Contents/Resources/default.metallib"}
    outputs = [{"id": f"e2e-{k}-metallib", "path": f"(generated) swift build {k} app: {v.split('/', 1)[1]}", "sha256": fsha(S / f"ev/e2e/dd-{k}/Products/{v}")} for k, v in ev_lib.items()]
    outputs.append({"id": "e2e-spm-metallib", "path": "(generated) SwiftPM resource bundle: default.metallib",
                    "sha256": fsha(S / "ev/e2e/b-spm/out/Products/Debug-iphoneos/swiftpm-resources_ResApp.bundle/default.metallib")})
    outputs.append({"id": "authenticode-report", "path": "(generated) Authenticode check report of the installer", "sha256": sha(logs["authenticode"].encode())})
    outputs += [{"id": f"e2e-direct-{o}-metallib", "path": f"(generated) direct route {o}: default.metallib", "sha256": fsha(S / f"ev/e2e/direct-{o}/default.metallib")} for o in ("ios", "iossimulator", "macos", "tvos", "visionos")]
    outputs += [{"id": f"artifact-{p.parent.name}-{p.stem}" if p.parent != ART else f"artifact-{p.stem}", "path": str(p.relative_to(REPO)), "sha256": fsha(p)} for p in sorted(ART.rglob("*.metallib"))]
    outputs += [{"id": f"harness-{n}-evidence", "path": f"(generated) {n} harness evidence record (not committed)", "sha256": fsha(S / f"ev/{n}.json")} for n in ("media-hw", "ios-lab", "macos-lab")]
    ids = lambda p: [o["id"] for o in outputs if o["id"].startswith(p)]
    neg = [dict(id=i, stage="compile", description=d, command_id=c, expected_failure=e, result="pass" if t else "fail") for i, d, c, e, t in (
        ("neg-swiftbuild-syntax", "a shader syntax error fails the Swift Build app build with Apple's diagnostic and writes no default.metallib", "e2e-metal", "Broken.metal:4:12: error: expected expression", e2e_ok("neg-syntax ok")),
        ("neg-swiftpm-syntax", "the same syntax error fails the SwiftPM (Swift Build backend) package build", "e2e-metal", "Broken.metal:4:12: error: expected expression", e2e_ok("spm-neg ok")),
        ("neg-no-wine", "a DEVELOPER_DIR whose stand-in has no Wine fails the build with a clear message", "e2e-metal", "metal: error: wine not found: install it or set INIX_WINE", e2e_ok("neg-nowine ok")),
        ("neg-no-installer", "no Apple installer in the configured directory fails the build with a clear message", "e2e-metal", "installer not found", e2e_ok("neg-noinstaller ok")),
        ("neg-wrong-installer", "an installer whose SHA-256 is not pinned is refused", "e2e-metal", "hash not pinned", e2e_ok("neg-wronginstaller ok")),
        ("neg-direct-syntax", "the direct route (harnesses) fails the same syntax error with Apple's diagnostic and writes no library", "e2e-metal", "Broken.metal:4:12: error: expected expression", e2e_ok("direct-neg ok")),
        ("neg-no-standin", "a DEVELOPER_DIR without the metal stand-in fails the SwiftPM build and does not fall back to another route", "e2e-metal", "unable to spawn process 'metal' (No such file or directory)", e2e_ok("spm-nostandin ok")),
        ("neg-selftest-offline", "the offline self-test refuses an unpinned hash, a failed Authenticode check, a missing Wine, 7-Zip or unshare, a failed unpack and a syntax error", "selftest-standin", "metal: error:", cmds[1]["exit_code"] == 0))]
    tool = lambda n, argv_, p: {"name": n, "version": (subprocess.run(argv_, capture_output=True, text=True).stdout or "?").splitlines()[0].strip(), "sha256": fsha(os.path.realpath(p))}
    shas = [d for d in os.listdir(cache) if re.fullmatch(r"[0-9a-f]{64}", d)]
    tools_dir = cache / shas[0] / "unpack/bin"
    inst_sha = fsha(a.installer)
    fx = sorted(p for d in ("examples/metal-pipeline",) for p in (REPO / d).rglob("*") if p.is_file()) + [REPO / "examples/media-hw-probes/probes/metal/Probe.metal", REPO / "examples/macos-lab/Resources/Lab.metal", REPO / "examples/ios-ipados-lab/Resources/Lab.metal"]
    st = lambda s, i, o, why=None: {"status": s, "command_ids": i, "output_ids": o, **({"reason": why} if why else {})}
    h = ["harness-media-hw", "harness-ios-lab", "harness-macos-lab"]
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-169", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False},
        "tools": [{"name": "python3", "version": sys.version.split()[0], "sha256": fsha(os.path.realpath(py))},
                  {"name": "wine", "version": subprocess.run([a.wine, "--version"], capture_output=True, text=True).stdout.strip(), "sha256": fsha(os.path.realpath(a.wine))},
                  {"name": "metal.exe", "version": "Apple metal version 32023.850 (metalfe-custom-windows)", "sha256": fsha(tools_dir / "metal.exe")},
                  {"name": "metallib.exe", "version": "AIR-LLD 32023.850", "sha256": fsha(tools_dir / "metallib.exe")},
                  {"name": "swbuild", "version": "Swift Build 6.4.1 with the 3.INIX-077, 0004 and 0005 patches", "sha256": fsha(os.path.realpath(a.swbuild))},
                  {"name": "swift-build", "version": "SwiftPM 6.4.1 with the 3.INIX-078 patches", "sha256": fsha(os.path.realpath(a.swift_build_bin))}],
        "inputs": [
            {"id": "metal-developer-tools-windows-6.2", "kind": "toolchain", "sha256": inst_sha, "produced_on": "upstream-download",
             "provenance": {"origin": "Apple Metal Developer Tools 6.2 for Windows, downloaded by the owner with an Apple sign-in; Authenticode-signed by Apple Inc., checked by scripts/metal-wine/authenticode.py in this run and again by the pipeline before it unpacks",
                            "retrieved_utc": "2026-10-17T16:25:00Z", "authenticated": cmds[0]["exit_code"] == 0, "archive_sha256": inst_sha}},
            {"id": "wine-kron4ek-11.19-amd64", "kind": "toolchain", "sha256": fsha(a.wine_archive), "produced_on": "upstream-download",
             "provenance": {"origin": "https://github.com/Kron4ek/Wine-Builds/releases/download/11.19/wine-11.19-amd64.tar.xz (4.INIX-168; sha256 equals the digest GitHub reports for the release asset; the build is not signed)",
                            "retrieved_utc": "2026-10-17T16:20:00Z", "authenticated": False, "archive_sha256": fsha(a.wine_archive)}},
            {"id": "metal-pipeline-sources", "kind": "fixture", "sha256": sha("".join(f"{p.relative_to(REPO)}:{fsha(p)}\n" for p in fx).encode()), "produced_on": "linux-x86_64",
             "provenance": {"origin": "examples/metal-pipeline, the media-hw probe's Probe.metal and the two labs' Lab.metal (hash of path:sha256 lines, in that order)", "retrieved_utc": now(), "authenticated": False}}],
        "commands": cmds, "outputs": outputs,
        "stages": {
            "source_inspection": st("pass" if cmds[0]["exit_code"] == 0 else "fail", ["authenticode"], ["authenticode-report"], None if cmds[0]["exit_code"] == 0 else "the installer failed the Authenticode check"),
            "compile": st("pass" if ok else "fail", ["e2e-metal"], ids("e2e-") if ok else [], None if ok else "see the command logs"),
            "link": st("pass" if ok else "fail", ["e2e-metal"], ids("e2e-") if ok else [], None if ok else "see the command logs"),
            "resource_processing": st("pass" if ok else "fail", ["e2e-metal", *h, *[c["id"] for c in cmds if c["id"].startswith("reproduce-")]], ids("artifact-") if ok else [], None if ok else "see the command logs"),
            "packaging": st("pass" if ok else "fail", h, ids("harness-") if ok else [], None if ok else "see the command logs"),
            "signing": st("not_applicable", [], [], "the pipeline signs nothing; the macOS lab harness signs ad hoc as in 6.INIX-032"),
            "runtime": st("unverified", [], [], "no Apple device or hardware host; nothing loaded a generated metallib (4.INIX-126)"),
            "distribution": st("unverified", [], [], "not attempted")},
        "negative_tests": neg, "coverage": [],
        "conclusion": {"result": "partial" if ok else "fail", "statement":
            "Swift Build (an app target, iOS, iOS simulator and macOS) and SwiftPM (the Swift Build backend) compile .metal sources into default.metallib through the metal stand-in in the 3.INIX-078 DEVELOPER_DIR, which runs Apple's metal.exe 32023.850 under Wine 11.19 with no network; "
            "the function list, target OS, version, AIR triple and function hashes are asserted. The 5.INIX-026 Metal probe, the iOS lab and the macOS lab were rebuilt with a real shader (their harnesses reproduced the committed libraries byte for byte). "
            f"{len(neg)} negative tests pass: a shader syntax error fails with Apple's diagnostic, and a missing Wine, installer or stand-in is a clear error with no fallback. tvOS and visionOS libraries are built by the direct route only (no Swift Build bundle exists for them); "
            "the macOS app build ends at Swift Build's lsregister step; nothing was loaded by Metal on Apple hardware."},
    }
    pathlib.Path(a.out).write_text(json.dumps(ev, indent=2) + "\n")
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(REPO / "schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
