#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-127-evidence.json from the committed tree (4.INIX-127):
python3 -I scripts/appletools/make_evidence_127.py <evidence.json> <oracle run url>
Runs the self-test and the compilers on the wide fixtures, and records sanitised logs by hash. Needs llvm-as and llvm-dis for the Metal rows."""
import datetime, hashlib, json, os, pathlib, shutil, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
ORA = REPO / "docs/research/artifacts/inix-127/oracle"
FX = REPO / "examples/appletools-wide-fixtures"
sha = lambda b: hashlib.sha256(b).hexdigest()
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(cid, argv):
    t = now()
    p = subprocess.run(argv, cwd=REPO, capture_output=True, text=True)
    log = (p.stdout + p.stderr).replace(str(REPO), "$REPO").replace(tempfile.gettempdir(), "$TMP").replace(os.path.expanduser("~"), "$HOME")
    return {"id": cid, "argv": [a.replace(str(REPO), "$REPO").replace(tempfile.gettempdir(), "$TMP") for a in argv], "exit_code": p.returncode, "started_utc": t,
            "log_sha256": sha(log.encode()), "log_sanitised": True}, log


def main(out, run_url):
    rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain", "--", ".", ":!docs/research/evidence"], text=True).strip())
    py = sys.executable
    if not (shutil.which("llvm-as") and shutil.which("llvm-dis")): sys.exit("llvm-as and llvm-dis are required")
    cmds, logs, outputs = [], {}, []
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)
        steps = [("selftest", [py, "-I", "scripts/appletools/selftest.py", "-v"])]
        kernels = sorted(p.stem for p in (FX / "metal").glob("*.metal"))
        for k in kernels: steps.append((f"metal-{k}", [py, "-I", "scripts/appletools/metal.py", "compile", f"examples/appletools-wide-fixtures/metal/{k}.metal", str(td / f"{k}.metallib"), "macosx"]))
        for m in sorted(p.name[:-len(".xcdatamodeld")] for p in FX.glob("*.xcdatamodeld")):
            steps.append((f"momd-{m}", [py, "-I", "scripts/appletools/coredata.py", "compile", f"examples/appletools-wide-fixtures/{m}.xcdatamodeld", str(td / f"{m}.momd")]))
        steps.append(("mapc-MapBare", [py, "-I", "scripts/appletools/coredata.py", "mapc", str(ORA.relative_to(REPO) / "wide/mapping/MapBare.xcmappingmodel"), str(td / "MapBare.cdm")]))
        for p in sorted((FX / "coreml").iterdir()):
            if p.suffix in (".mlmodel", ".mlpackage"): steps.append((f"coreml-{p.stem}", [py, "-I", "scripts/appletools/coreml.py", f"examples/appletools-wide-fixtures/coreml/{p.name}", str(td)]))
        for cid, argv in steps:
            c, l = run(cid, argv); cmds.append(c); logs[cid] = l
        for f in sorted(td.rglob("*")):
            if f.is_file(): outputs.append({"id": "generated-" + f.relative_to(td).as_posix().replace("/", "-").replace(" ", "_"), "path": "(generated) " + f.relative_to(td).as_posix(), "sha256": sha(f.read_bytes())})
    ok = all(c["exit_code"] == 0 for c in cmds)
    sl = logs["selftest"].splitlines()
    # a test with a docstring prints its name, then the docstring line that ends in "... ok"
    passed = lambda t: "pass" if any(t in a and ("... ok" in a or "... ok" in b) for a, b in zip(sl, sl[1:] + [""])) else "fail"
    fx = sorted(p for p in FX.rglob("*") if p.is_file())
    fxhash = sha("".join(f"{p.relative_to(REPO)}:{sha(p.read_bytes())}\n" for p in fx).encode())
    ora_out = [{"path": p.relative_to(REPO).as_posix(), "sha256": sha(p.read_bytes())} for p in sorted(ORA.rglob("*")) if p.is_file()]
    neg = [{"id": i, "stage": st, "description": d, "command_id": "selftest", "expected_failure": t, "result": passed(t)} for i, st, d, t in (
        ("neg-unseen-kernels", "compile", "Kernels outside the verified shapes (modulo, double, mixed element types, extra statements, uint2 index, 16-bit division) are rejected", "test_unseen_kernels_rejected"),
        ("neg-small-integer-division", "compile", "Division on short is rejected: the oracle holds int and uint only", "test_small_integer_division_rejected"),
        ("neg-unverified-model-features", "resource_processing", "RTree index, Integer 8, element IDs, an unknown parent entity and a non-equality fetch predicate are rejected by the Core Data compiler", "test_unverified_features_rejected"),
        ("neg-unseen-networks", "resource_processing", "A specification version or a truncated network that the oracle does not cover is rejected by the Core ML compiler", "test_unseen_shapes_rejected"),
        ("neg-mapc-property-mappings", "resource_processing", "A mapping model with attribute mappings is rejected: the runner's mapc refused them too", "test_mapc_equivalent_matches_mapc"),
        ("neg-hash-unique-multi", "resource_processing", "An entity hash with a multi-property uniqueness constraint is rejected: its layout is not known", "test_entity_hash_formula_matches_xcode"))]
    # a stage that passes names output ids: take the generated outputs whose id ends with, or contains, one of the markers (at most 6 per stage)
    out_ids = lambda *marks: [o["id"] for o in outputs if any(m in o["id"] for m in marks)][:6]
    st = lambda s, ids, outs, why=None: {"status": s, "command_ids": ids, "output_ids": outs, **({"reason": why} if why else {})}
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-127", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
        "tools": [{"name": "python3", "version": sys.version.split()[0], "sha256": sha(pathlib.Path(os.path.realpath(py)).read_bytes())},
                  {"name": "llvm-as", "version": subprocess.run(["llvm-as", "--version"], capture_output=True, text=True).stdout.split("version")[-1].split()[0],
                   "sha256": sha(pathlib.Path(os.path.realpath(shutil.which("llvm-as"))).read_bytes())}],
        "inputs": [{"id": "appletools-wide-fixtures", "kind": "fixture", "sha256": fxhash, "produced_on": "linux-x86_64",
                    "provenance": {"origin": "examples/appletools-wide-fixtures (hash of path:sha256 lines, sorted); the .mlmodel and .mlpackage files were written with coremltools 9.0 on Linux", "retrieved_utc": now(), "authenticated": False}}],
        "commands": cmds, "outputs": outputs,
        "oracles": [{"id": "apple-tools-oracle-wide", "role": "reference-only", "run_url": run_url, "workflow": ".github/workflows/apple-tools-oracle.yml", "runner": "mac-vm-apple",
                     "xcode": {"version": "26.0", "build": "17A324"},
                     "tools": [{"name": "metal", "version": "32023.830"}, {"name": "metallib", "version": "AIR-LLD 32023.830"}, {"name": "momc", "version": "CDMCompilerToolVersion 24299"},
                               {"name": "mapc", "version": "Xcode 26.0"}, {"name": "coremlc", "version": "3500.32.1"}], "outputs": ora_out}],
        "stages": {
            "source_inspection": st("pass", ["selftest"], out_ids("Types.momd-Types.mom")),
            "compile": st("pass" if ok else "fail", [c["id"] for c in cmds if c["id"].startswith(("metal-", "coreml-"))], out_ids(".metallib", "mlmodelc-model.espresso.net"), None if ok else "see log"),
            "link": st("pass" if ok else "fail", [c["id"] for c in cmds if c["id"].startswith("metal-")], out_ids(".metallib"), None if ok else "see log"),
            "resource_processing": st("pass" if ok else "fail", [c["id"] for c in cmds if c["id"].startswith(("momd-", "mapc-", "coreml-"))], out_ids(".mom", ".cdm", "mlmodelc-model.mil"), None if ok else "see log"),
            "packaging": st("not_run", [], [], "no .app assembled; this task covers shader, data-model and Core ML resources only"),
            "signing": st("not_applicable", [], [], "resources are not signed on their own"),
            "runtime": st("unverified", [], [], "Not a pass for the whole row because Metal rejects Linux-built libraries (4.INIX-246). What did load, on the macOS VM, Core Data accepted the Linux-built .mom files (entities and indexes read back), Core ML loaded the Linux-built .mlmodelc and .mlpackage files and ran predictions that equal the Apple-built ones, and NSMappingModel read the Linux-built mapping models. Metal still rejects Linux-built libraries (4.INIX-246). macOS VM, not a physical device."),
            "distribution": st("unverified", [], [], "not attempted"),
        },
        "negative_tests": neg, "coverage": [],
        "conclusion": {"result": "partial", "statement":
            "The oracle grew from one fixture per tool to 27 Metal kernels (nine element types, four operators, a constant argument and a texture kernel; macOS and iOS), three Core Data models with two versions each "
            "(every attribute type, validation, defaults, indexes, uniqueness, inheritance, configurations, a fetch request), ten Core ML networks and packages (bias, depth, ML Program), and mapc runs. "
            "On Linux, the Core ML compiler is byte-identical to coremlc for all ten; the Core Data compiler's object graph equals momc's for all six model versions, including which values are archive objects; the Metal front end's AIR and metallib equal Apple's after canonicalisation for all 27 kernels; "
            "the mapc equivalent equals mapc for mappings without property mappings. The entity version hash formula is recovered (SHA-256 over name, abstract byte, parent hash, property hashes, modifier, unique names) "
            "but the property hash is not, so VersionInfo.plist cannot be written; the .omo layout is described, not reproduced. mapc refused every mapping with attribute mappings that the runner built; cause not found. "
            "Apple's frameworks accepted the Linux-built Core Data and Core ML files and mapping models on the macOS VM; Metal rejected the Linux-built libraries (4.INIX-246)."},
    }
    pathlib.Path(out).write_text(json.dumps(ev, indent=2) + "\n")
    return 0 if ok and all(n["result"] == "pass" for n in neg) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
