#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-409-evidence.json from a clean commit (4.INIX-409): the offline self-tests, the texture cases under Wine (option effects, written to
docs/research/artifacts/inix-409/), the comparison with Apple's own TextureConverter output when --oracle DIR (texture_oracle_extract.py output of the macOS run) is given, and
e2e_texture.sh (app builds with `swbuild`). Run under `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10`.

  make_evidence_409.py --work DIR --out FILE [--oracle DIR --oracle-run ID] --bundle SDKBUNDLE   (env as e2e_texture.sh: SWBUILD, INIX_WINE, INIX_METAL_CACHE, INIX_7Z, INIX_RCODESIGN, INIX_VIRAPTOR_ACTOOL)"""
import argparse, datetime, hashlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
sha = lambda b: hashlib.sha256(b).hexdigest()
fsha = lambda p: sha(pathlib.Path(p).read_bytes())
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
ART = REPO / "docs/research/artifacts/inix-409"
SELF_EVIDENCE = "docs/research/evidence/inix-409-evidence.json"
SELF = (("selftest-metal_pif", "scripts/swiftbuild/standins/metal_pif.py", "--self-test"), ("selftest-pipeline", "scripts/metal-wine/pipeline.py", "--self-test"),
        ("selftest-texture_measure", "scripts/metal-wine/texture_measure.py", "--self-test"), ("selftest-oracle_extract", "scripts/metal-wine/texture_oracle_extract.py", "--self-test"),
        ("selftest-devdir", "scripts/swiftbuild/make_developer_dir.py", "--self-test"))


def main(argv):
    ap = argparse.ArgumentParser()
    for n in ("work", "out", "bundle"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--oracle"); ap.add_argument("--oracle-run")
    a = ap.parse_args(argv)
    py, W = sys.executable, pathlib.Path(a.work).resolve()
    git = lambda *x: subprocess.check_output(["git", "-C", str(REPO), *x], text=True).strip()
    if git("status", "--porcelain", "--", ".", f":!{SELF_EVIDENCE}", ":!docs/research/artifacts/inix-409"): sys.exit("refusing to write evidence from a dirty tree")
    san = dict(sorted({str(REPO): "$REPO", str(W): "$WORK", os.environ["INIX_METAL_CACHE"]: "$CACHE", os.environ["INIX_7Z"]: "$P7ZIP", str(pathlib.Path(os.environ["INIX_WINE"]).parents[1]): "$WINE_ROOT",
                       a.bundle: "$SDK_BUNDLE", tempfile.gettempdir(): "$TMP", os.path.expanduser("~"): "$HOME"}.items(), key=lambda kv: -len(kv[0])))

    def clean(x):
        for k, v in san.items(): x = x.replace(k, v)
        return x
    shutil.rmtree(W, ignore_errors=True); W.mkdir(parents=True); ART.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "S": str(W / "e2e"), "BUNDLE": a.bundle}
    env.pop("INIX_METAL_INSTALLER", None)
    cmds, logs = [], {}

    def run(cid, argv_, **kw):
        t = now(); p = subprocess.run(argv_, cwd=REPO, capture_output=True, text=True, env=env, **kw)
        log = clean(p.stdout + p.stderr); logs[cid] = log
        cmds.append({"id": cid, "argv": [clean(x) for x in argv_], "exit_code": p.returncode, "started_utc": t, "log_sha256": sha(log.encode()), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode}", flush=True)

    for cid, *rest in SELF: run(cid, [py, "-I", *rest])
    # developer directory with the stand-ins, then every case of examples/texture-fixtures/cases.txt through the TextureConverter stand-in
    run("make-developer-dir", [py, "-I", "scripts/swiftbuild/make_developer_dir.py", "--bundle", a.bundle, "--out", str(W / "dev"), "--standins", "--viraptor", env["INIX_VIRAPTOR_ACTOOL"], "--rcodesign", env["INIX_RCODESIGN"],
                               "--xcode-sdks", env.get("XCODE_SDKS", str(pathlib.Path(env["INIX_METAL_CACHE"]).parents[1] / "downloads/xcode-27-cirrus/sdks")), "--wine", env["INIX_WINE"], "--metal-cache", env["INIX_METAL_CACHE"], "--p7zip", env["INIX_7Z"]])
    run("texture-cases", ["bash", "scripts/metal-wine/texture_cases.sh", str(W / "dev/usr/bin/TextureConverter"), "examples/texture-fixtures", str(W / "wine-out")])
    run("texture-effects", [py, "-I", "scripts/metal-wine/texture_measure.py", "effects", str(W / "wine-out"), "--json", str(ART / "effects.json")])
    run("texture-quality", [py, "-I", "scripts/metal-wine/texture_measure.py", "quality", str(W / "wine-out"), "--json", str(ART / "quality.json")])
    shutil.copy(W / "wine-out/results.txt", ART / "wine-results.txt")
    hashes = {f.name: fsha(f) for f in sorted((W / "wine-out").glob("*.ktx2"))}
    (ART / "wine-ktx2-sha256.json").write_text(json.dumps(hashes, indent=1) + "\n")
    oracle_ok = None
    if a.oracle:
        o = pathlib.Path(a.oracle)
        run("texture-compare", [py, "-I", "scripts/metal-wine/texture_measure.py", "compare", str(W / "wine-out"), str(o / "tex"), "--json", str(ART / "compare.json")])
        shutil.copy(o / "tex/results.txt", ART / "mac-results.txt"); shutil.copy(o / "job.log", ART / "mac-job.log")
        (ART / "mac-ktx2-sha256.json").write_text(json.dumps({f.name: fsha(f) for f in sorted((o / "tex").glob("*.ktx2"))}, indent=1) + "\n")
        for f in sorted((o / "actool").rglob("*")) if (o / "actool").is_dir() else []:
            if f.is_file() and f.suffix in (".txt", ".log", ".json", ".plist"): (ART / "mac-actool").mkdir(exist_ok=True); shutil.copy(f, ART / "mac-actool" / "-".join(f.relative_to(o / "actool").parts))
        oracle_ok = True
    run("metal-tt-probe", [py, "-I", "scripts/metal-wine/metal_tt_probe.py", str(ART / "metal-tt-probe.json"), str(W / "tt-work")])
    run("e2e-texture", ["bash", "scripts/swiftbuild/standins/e2e_texture.sh"])
    (ART / "e2e-texture.log").write_text(logs["e2e-texture"])
    shutil.copy(W / "e2e/measure.tsv", ART / "measure.tsv")
    ok = all(c["exit_code"] == 0 for c in cmds)
    why = lambda: "a command failed: " + ", ".join(c["id"] for c in cmds if c["exit_code"])
    e2e = logs["e2e-texture"]
    offline = re.search(r"all (\d+) wine runs offline ok", e2e)
    ev232 = json.loads((REPO / "docs/research/evidence/inix-232-evidence.json").read_text())
    outputs = [{"id": str(p.relative_to(ART)), "path": str(p.relative_to(REPO)), "sha256": fsha(p)} for p in sorted(ART.rglob("*")) if p.is_file()]
    st = lambda s, i, o, why=None: {"status": s, "command_ids": i, "output_ids": o, **({"reason": why} if why else {})}
    neg = [{"id": m.group(1), "stage": "resource_processing", "description": f"e2e_texture.sh negative {m.group(1)}: the app build must fail and leave no texture in the bundle", "command_id": "e2e-texture",
            "expected_failure": "build fails with the stand-in's message (see e2e-texture.log)", "result": "pass"} for m in re.finditer(r"^(neg-[\w-]+) ok", e2e, re.M)]
    tt = json.loads((ART / "metal-tt-probe.json").read_text())
    neg += [{"id": "neg-" + r["id"], "stage": "link", "description": f"{r['exe']} {r['id']}: a GPU back end must write no binary under Wine (4.INIX-232 gap, still open)", "command_id": "metal-tt-probe",
             "expected_failure": r["log"].splitlines()[-1][:200] or "non-zero exit", "result": "pass" if r["rc"] and r["as_recorded"] else "fail"} for r in tt["runs"] if r["id"].startswith(("tt-", "nt-asm-"))]
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-409", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False},
        "tools": [t for t in ev232["tools"] if t["name"] in ("python3", "wine", "metal.exe", "TextureConverter.exe")],
        "inputs": [i for i in ev232["inputs"] if i["id"] in ("metal-developer-tools-windows-6.2", "wine-kron4ek-11.19-amd64")] + [{"id": "inix-409-texture-fixtures", "kind": "fixture", "sha256": sha(b"".join(fsha(p).encode() for p in sorted((REPO / "examples/texture-fixtures").iterdir()))),
                  "produced_on": "linux-x86_64", "provenance": {"origin": "examples/texture-fixtures, written by scripts/metal-wine/texture_fixtures.py (hash of all fixture file hashes)", "retrieved_utc": now(), "authenticated": False}}],
        "commands": cmds, "outputs": outputs,
        "stages": {
            "source_inspection": st("pass" if ok else "fail", [c for c, *_ in SELF], ["measure.tsv"], None if ok else why()),
            "compile": st("not_applicable", [], [], "no shader is compiled here; the app target only carries the Metal files of examples/metal-pipeline"),
            "link": st("not_applicable", [], [], "no link step is touched; metal-tt (AIR to GPU binary) was probed and still cannot emit one, see the neg-tt-* and neg-nt-asm-* entries"),
            "resource_processing": st("pass" if ok else "fail", ["texture-cases", "texture-effects", "texture-quality", "e2e-texture"] + (["texture-compare"] if oracle_ok else []), ["effects.json", "quality.json", "measure.tsv", "e2e-texture.log"], None if ok else why()),
            "packaging": st("pass" if ok else "fail", ["e2e-texture"], ["e2e-texture.log"], None if ok else why()),
            "signing": st("not_applicable", [], [], "the app builds run unsigned (CODE_SIGNING_ALLOWED=NO), as in the 4.INIX-169 pipeline"),
            "runtime": st("unverified", [], [], "no Apple device or simulator loaded a converted texture; the KTX2 files are only read back and checked structurally"),
            "distribution": st("unverified", [], [], "not attempted"),
        },
        "negative_tests": neg, "coverage": [],
        "conclusion": {"result": "pass" if ok else "fail", "statement":
            "A \"Run Script\" build phase (metal_pif.py --texture, TEXTURE_PHASE_SCRIPT) runs the DEVELOPER_DIR TextureConverter stand-in under swbuild and the converted KTX2 files land in the app bundle for iOS, iOS simulator, macOS, tvOS and visionOS; "
            "the files equal a direct stand-in run, an unchanged rebuild runs no tool, a changed source or format runs it again, and a refused pair, a failing compressor and a missing stand-in fail the build with the tool's message. "
            "The option effects on pixel values are in effects.json (RGBA8 and RGBA32 convert cases)." + (f" The same cases ran on Apple's own TextureConverter on mac-vm-apple (run {a.oracle_run}); compare.json lists them case by case." if oracle_ok else " No macOS comparison is part of this record.") +
            f" ({offline.group(1) + ' logged Wine runs, all offline' if offline else 'offline check missing'}). Nothing was loaded by a Metal device (4.INIX-126); metal-tt stays unusable under Wine."},
    }
    pathlib.Path(a.out).write_text(json.dumps(ev, indent=2) + "\n")
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(REPO / "schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
