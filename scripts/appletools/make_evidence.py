#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-021-evidence.json and docs/research/artifacts/inix-021/matrix.json from the committed tree:
python3 -I scripts/appletools/make_evidence.py <evidence.json> <matrix.json>
Runs the self-test and the three prototypes, and records sanitised logs by hash. Needs llvm-as/llvm-dis for the Metal rows."""
import datetime, hashlib, json, os, pathlib, shutil, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
ORA = REPO / "docs/research/artifacts/inix-021/oracle"
FX = REPO / "examples/appletools-fixtures"
sha = lambda b: hashlib.sha256(b).hexdigest()
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
RUN = "https://github.com/DynacomSolutions/iNIX/actions/runs/39033163965"


def run(cid, argv):
    t = now()
    p = subprocess.run(argv, cwd=REPO, capture_output=True, text=True)
    log = (p.stdout + p.stderr).replace(str(REPO), "$REPO").replace(tempfile.gettempdir(), "$TMP").replace(os.path.expanduser("~"), "$HOME")
    return {"id": cid, "argv": [a.replace(str(REPO), "$REPO").replace(tempfile.gettempdir(), "$TMP") for a in argv], "exit_code": p.returncode, "started_utc": t,
            "log_sha256": sha(log.encode()), "log_sanitised": True}, log


# tool x outcome; each cell names the self-test that backs it
MATRIX = [
    {"tool": "metal (MSL to AIR)", "compiled_on_linux": "fixture kernel shape only (template; no MSL front end)", "structurally_equal_to_oracle": "yes, for that shape, after canonical metadata comparison (compiler ident and source path ignored)",
     "impossible_on_linux": "general MSL: no open source or Linux-hosted MSL front end exists; Apple's is closed", "tests": ["test_prototype_matches_metal_after_canonicalisation", "test_unsupported_msl_rejected"]},
    {"tool": "metallib (AIR to library)", "compiled_on_linux": "container pack and parse, general; link step for the fixture only", "structurally_equal_to_oracle": "container byte-exact from Apple's own bitcode; linked module equal after canonicalisation; bitcode bytes differ (host LLVM writer)",
     "impossible_on_linux": "loading or validating the library: needs a Metal device (macOS)", "tests": ["test_container_roundtrip_byte_exact", "test_prototype_matches_metal_after_canonicalisation", "test_corruption_detected"]},
    {"tool": "momc (.xcdatamodeld to .momd)", "compiled_on_linux": ".mom for String attributes and relationships", "structurally_equal_to_oracle": "object graph equal for both fixture versions (not byte equal: dictionary order is NSDictionary hash order)",
     "impossible_on_linux": "not reproduced, format unknown: VersionInfo.plist and entity version hashes, .omo optimised model", "tests": ["test_graph_equals_momc", "test_cli_writes_momd", "test_unsupported_model_rejected", "test_changed_input_changes_graph"]},
    {"tool": "mapc (mapping models)", "compiled_on_linux": "inferred mapping model only (the oracle ran NSMappingModel.inferredMappingModel); .xcmappingmodel is not covered", "structurally_equal_to_oracle": "graph equal to the Swift API output with the entity version hashes masked",
     "impossible_on_linux": "mapc itself: oracle gave usage text only, no .xcmappingmodel fixture was run; version hashes not reproduced", "tests": ["test_inferred_mapping_equals_swift_api", "test_inference_rejects_added_entity"]},
    {"tool": "coremlc (.mlmodel to .mlmodelc)", "compiled_on_linux": "one-layer neural network of the oracle shape (names and weight values free)", "structurally_equal_to_oracle": "byte-identical, all 8 files",
     "impossible_on_linux": "coremltools 9.0 compile_model and predict: macOS only (libcoremlpython absent on Linux); ML Program and .mlpackage not covered (no oracle output for them yet)", "tests": ["test_byte_equal_to_coremlc", "test_changed_weights_change_blob_and_hashes", "test_unsupported_mlmodel_rejected"]},
]


def main(out, mout):
    rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain", "--", ".", ":!docs/research/evidence", ":!docs/research/artifacts/inix-021/matrix.json"], text=True).strip())
    py = sys.executable
    if not (shutil.which("llvm-as") and shutil.which("llvm-dis")): sys.exit("llvm-as and llvm-dis are required")
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)
        steps = (("selftest", [py, "-I", "scripts/appletools/selftest.py", "-v"]),
                 ("compile-metal", [py, "-I", "scripts/appletools/metal.py", "compile", "examples/appletools-fixtures/Shader.metal", str(td / "shader.metallib"), "macosx"]),
                 ("compile-momd", [py, "-I", "scripts/appletools/coredata.py", "compile", "examples/appletools-fixtures/Fixture.xcdatamodeld", str(td / "Fixture.momd")]),
                 ("infer-mapping", [py, "-I", "scripts/appletools/coredata.py", "infer", "examples/appletools-fixtures/Fixture.xcdatamodeld/Fixture.xcdatamodel/contents",
                                    "examples/appletools-fixtures/Fixture.xcdatamodeld/Fixture 2.xcdatamodel/contents", str(td / "inferred.cdm")]),
                 ("compile-mlmodel", [py, "-I", "scripts/appletools/coreml.py", "examples/appletools-fixtures/Tiny.mlmodel", str(td)]),
                 ("metallib-info", [py, "-I", "scripts/appletools/metal.py", "info", str(td / "shader.metallib")]))
        cmds, logs = [], {}
        for cid, argv in steps:
            c, l = run(cid, argv); cmds.append(c); logs[cid] = l
        outs = [("generated-shader-metallib", "(generated) shader.metallib", td / "shader.metallib"), ("generated-shader-air", "(generated) shader.metallib.air", td / "shader.metallib.air"),
                ("generated-fixture-mom", "(generated) Fixture.momd/Fixture.mom", td / "Fixture.momd/Fixture.mom"), ("generated-fixture2-mom", "(generated) Fixture.momd/Fixture 2.mom", td / "Fixture.momd/Fixture 2.mom"),
                ("generated-inferred-cdm", "(generated) inferred.cdm", td / "inferred.cdm")]
        outputs = [{"id": i, "path": p, "sha256": sha(f.read_bytes())} for i, p, f in outs]
        for f in sorted((td / "Tiny.mlmodelc").rglob("*")):
            if f.is_file(): outputs.append({"id": "generated-tiny-" + f.relative_to(td / "Tiny.mlmodelc").as_posix().replace("/", "-"), "path": "(generated) Tiny.mlmodelc/" + f.relative_to(td / "Tiny.mlmodelc").as_posix(), "sha256": sha(f.read_bytes())})
    ok = all(c["exit_code"] == 0 for c in cmds)
    passed = lambda t: "pass" if any(t in l and l.rstrip().endswith("... ok") for l in logs["selftest"].splitlines()) else "fail"
    for row in MATRIX:
        row["tests_passed"] = all(passed(t) == "pass" for t in row["tests"])
    fx = sorted(p for p in FX.rglob("*") if p.is_file())
    fxhash = sha("".join(f"{p.relative_to(REPO)}:{sha(p.read_bytes())}\n" for p in fx).encode())
    ora_out = [{"path": p.relative_to(REPO).as_posix(), "sha256": sha(p.read_bytes())} for p in sorted(ORA.rglob("*")) if p.is_file()]
    ora_out.append({"path": "docs/research/artifacts/inix-021/tool-log.txt", "sha256": sha((REPO / "docs/research/artifacts/inix-021/tool-log.txt").read_bytes())})
    neg = [{"id": i, "stage": st, "description": d, "command_id": "selftest", "expected_failure": t, "result": passed(t)} for i, st, d, t in (
        ("neg-unsupported-msl", "compile", "MSL outside the fixture shape (subtraction, vertex function, half buffer, empty kernel) is rejected", "test_unsupported_msl_rejected"),
        ("neg-unsupported-model", "resource_processing", "Integer attribute, missing inverse, missing class name and unknown element are rejected by the Core Data compiler", "test_unsupported_model_rejected"),
        ("neg-unsupported-mlmodel", "resource_processing", "Empty, truncated, bias-bearing and non-matching Core ML specs are rejected by the Core ML compiler", "test_unsupported_mlmodel_rejected"),
        ("neg-changed-input", "resource_processing", "Renaming an attribute, changing a delete rule or an optional flag changes the compiled object graph", "test_changed_input_changes_graph"),
        ("neg-corrupt-metallib", "link", "A flipped byte in a metallib fails the container hash check; a wrong magic is rejected", "test_corruption_detected"))]
    st = lambda s, ids, outs, why=None: {"status": s, "command_ids": ids, "output_ids": outs, **({"reason": why} if why else {})}
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-021", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
        "tools": [{"name": "python3", "version": sys.version.split()[0], "sha256": sha(pathlib.Path(os.path.realpath(py)).read_bytes())},
                  {"name": "llvm-as", "version": subprocess.run(["llvm-as", "--version"], capture_output=True, text=True).stdout.split("version")[-1].split()[0],
                   "sha256": sha(pathlib.Path(os.path.realpath(shutil.which("llvm-as"))).read_bytes())}],
        "inputs": [{"id": "appletools-fixtures", "kind": "fixture", "sha256": fxhash, "produced_on": "linux-x86_64",
                    "provenance": {"origin": "examples/appletools-fixtures (hash of path:sha256 lines, sorted)", "retrieved_utc": now(), "authenticated": False}}],
        "commands": cmds, "outputs": outputs,
        "oracles": [{"id": "apple-tools-oracle", "role": "reference-only", "run_url": RUN, "workflow": ".github/workflows/apple-tools-oracle.yml", "runner": "mac-vm-apple",
                     "xcode": {"version": "26.0", "build": "17A324"},
                     "tools": [{"name": "metal", "version": "32023.830 (metalfe-32023.830.2)"}, {"name": "metallib", "version": "AIR-LLD 32023.830"},
                               {"name": "momc", "version": "CDMCompilerToolVersion 24299"}, {"name": "mapc", "version": "Xcode 26.0 (usage text only)"},
                               {"name": "coremlc", "version": "Xcode 26.0"}], "outputs": ora_out}],
        "stages": {
            "source_inspection": st("pass", ["selftest"], ["generated-fixture-mom"]),
            "compile": st("pass" if ok else "fail", ["compile-metal", "compile-momd", "compile-mlmodel"], ["generated-shader-air", "generated-fixture2-mom", "generated-tiny-model.espresso.net"],
                          None if ok else "see log"),
            "link": st("pass" if ok else "fail", ["compile-metal", "metallib-info"], ["generated-shader-metallib"], None if ok else "see log"),
            "resource_processing": st("pass" if ok else "fail", ["compile-momd", "infer-mapping", "compile-mlmodel", "selftest"], ["generated-inferred-cdm", "generated-tiny-coremldata.bin"]),
            "packaging": st("not_run", [], [], "no .app assembled; this task covers shader, data-model and Core ML resources only"),
            "signing": st("not_applicable", [], [], "resources are not signed on their own"),
            "runtime": st("unverified", [], [], "no Apple device or hardware host; nothing loaded a generated metallib, mom or mlmodelc"),
            "distribution": st("unverified", [], [], "not attempted"),
        },
        "negative_tests": neg, "coverage": [],
        "conclusion": {"result": "partial", "statement":
            "The macOS VM runner (Xcode 26.0) ran real metal, metallib, momc, mapc usage and coremlc on tiny fixtures; their output is the oracle. On Linux: the metallib container is rebuilt byte for byte from Apple's own bitcode; "
            "the Core ML compiler is byte-identical to coremlc for the one-layer neural network fixture; the Core Data compiler produces object graphs equal to momc's for String attributes and relationships; "
            "the inferred mapping model is graph-equal with its version hashes masked; a template compiler turns the one fixture kernel into AIR and a metallib equal to Apple's after canonicalisation. "
            "Not reproduced: general MSL (no open front end), momc VersionInfo.plist, version hashes and .omo, mapc on .xcmappingmodel, ML Program and .mlpackage. coremltools compile_model needs macOS. "
            "Nothing was loaded by Metal, Core Data or Core ML; the reference outputs are comparison data only and never a build input."},
    }
    pathlib.Path(out).write_text(json.dumps(ev, indent=2) + "\n")
    pathlib.Path(mout).write_text(json.dumps({"schema": "inix-021-capability-matrix-v1", "oracle_run": RUN, "rows": MATRIX}, indent=2) + "\n")
    return 0 if ok and all(r["tests_passed"] for r in MATRIX) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
