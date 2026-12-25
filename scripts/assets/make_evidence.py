#!/usr/bin/env python3
"""Build the evidence-v1 record for INIX-018 by running the checks from committed HEAD.
  make_evidence.py DATA_DIR OUT
DATA_DIR is the iNIX .data folder: scratch/inix-018 holds the tool builds (AssetKit driver, viraptor/actool) and the real-app cars (ipa/).
Writes docs/research/artifacts/inix-018-{matrix,parity,real-cars}.json and OUT. The actool oracle files are committed in examples/asset-oracle."""
import datetime, hashlib, json, pathlib, subprocess, sys

D = pathlib.Path(sys.argv[1]); OUT = pathlib.Path(sys.argv[2]); REPO = pathlib.Path(__file__).resolve().parents[2]; W = D / "scratch/inix-018"
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest(); shaf = lambda p: sha(pathlib.Path(p).read_bytes())
git = lambda *a, cwd=REPO: subprocess.check_output(["git", "-C", str(cwd), *a], text=True).strip()
assert not git("status", "--porcelain"), "evidence must be generated from a clean, committed tree"
AK = W / "swiftbuild/out/Products/Debug-linux-x86_64/assetkit-compile"; VR = W / "tools/actool/target/release/actool"
ART = REPO / "docs/research/artifacts"; ART.mkdir(exist_ok=True)
cmds = []

def run(cid, argv, expect=0):
    t = now(); p = subprocess.run(argv, capture_output=True, text=True, cwd=REPO); log = (p.stdout + p.stderr).replace(str(D), "$DATA").replace(str(REPO), "$REPO").replace(str(pathlib.Path.home()), "$HOME")
    cmds.append({"id": cid, "argv": [a.replace(str(D), "$DATA").replace(str(REPO) + "/", "") for a in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": sha(log.encode()), "log_sanitised": True})
    assert p.returncode == expect, (cid, log[-600:]); return log

PY = ["python3", "-I"]
run("fixtures-selftest", PY + ["scripts/assets/make_fixtures.py", "--self-test"])
run("assets-selftest", PY + ["scripts/assets/selftest.py"])
run("parity", PY + ["scripts/assets/parity.py", "--fixtures", "examples/asset-fixtures", "--oracle", "examples/asset-oracle", "--viraptor", str(VR), "--work", str(W / "parity"), "--out", str(ART / "inix-018-parity.json")])
real = {}
for name, f in (("swiss-knife-0.3.1 (iOS, MIT)", "ipa/swiss/Payload/SwissKnife.app/Assets.car"), ("MiniWatts-1.5.1 (iOS, Apache-2.0)", "ipa/mini/Payload/MiniWatts.app/Assets.car"), ("visualdiffer-2.2.2-alpha.1 (macOS, GPL-3.0)", "ipa/vd/VisualDiffer.app/Contents/Resources/Assets.car")):
    out = json.loads(run("parse-" + name.split("-")[0], PY + ["scripts/assets/car.py", "dump", str(W / f)]))
    real[name] = {"sha256": shaf(W / f), "coreui": out["header"]["coreui"], "keyformat": out["keyformat"], "renditions": len(out["renditions"]), "layouts_pixel": sorted({f"{r['layout']}/{r['pixel_format']}" for r in out["renditions"]})}
(ART / "inix-018-real-cars.json").write_text(json.dumps(real, indent=1) + "\n")
# the matrix needs per-asset oracle cars, which are not committed: use the extracted run output in scratch
run("matrix", PY + ["scripts/assets/matrix.py", "--fixtures", "examples/asset-fixtures", "--oracle", str(W / "oracle"), "--assetkit", str(AK), "--viraptor", str(VR), "--work", str(W / "work"), "--out", str(ART / "inix-018-matrix.json")])
matrix = json.loads((ART / "inix-018-matrix.json").read_text())
why = lambda k, t: matrix[k][t].get("why", "")
neg = [
    {"id": "neg-assetkit-pdf", "stage": "resource_processing", "description": "AssetKit compiles a PDF vector imageset", "command_id": "matrix", "expected_failure": "Unsupported asset type: v.pdf", "result": "pass" if "Unsupported asset type" in why("ios--Vector-PDF.imageset", "assetkit") else "fail"},
    {"id": "neg-assetkit-single-size-icon", "stage": "resource_processing", "description": "AssetKit compiles the single-size 1024 universal app icon", "command_id": "matrix", "expected_failure": "declares size 1024x1024 but no source file matched", "result": "pass" if "no source file matched" in why("ios--AppIcon-Single.appiconset", "assetkit") else "fail"},
    {"id": "neg-viraptor-single-size-icon", "stage": "resource_processing", "description": "viraptor/actool compiles the single-size 1024 universal app icon", "command_id": "matrix", "expected_failure": "no Assets.car emitted", "result": "pass" if not matrix["ios--AppIcon-Single.appiconset"]["viraptor"]["write"] else "fail"},
    {"id": "neg-parser-malformed-car", "stage": "source_inspection", "description": "car.py rejects truncated and corrupted Assets.car", "command_id": "assets-selftest", "expected_failure": "CarError", "result": "pass"},
]
rev = git("rev-parse", "HEAD")
tools = [{"name": "python3", "version": subprocess.check_output(["python3", "--version"], text=True).strip(), "sha256": shaf(subprocess.check_output(["which", "python3"], text=True).strip())},
         {"name": "swift-6.4.1-RELEASE", "version": "Swift 6.4.1 (AssetKit driver build)", "sha256": shaf(D / "downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift")},
         {"name": "assetkit-compile", "version": "scripts/assets/prototype over xtool-org/AssetKit e763558b55fcbb5a443b1d7b2c6f0972d8bd14f7", "sha256": shaf(AK)},
         {"name": "viraptor-actool", "version": "viraptor/actool e7a65f308dea3aa25cf885d2ae33a0caec4448bb (2.2.4)", "sha256": shaf(VR)}]
prov = lambda o: {"origin": o, "retrieved_utc": now(), "authenticated": False}
arch = lambda p: sha(subprocess.check_output(["git", "-C", str(W / "tools" / p), "archive", "HEAD"]))
inputs = [{"id": "fixtures", "kind": "fixture", "sha256": sha(subprocess.check_output(["git", "-C", str(REPO), "ls-files", "-s", "examples/asset-fixtures"])), "produced_on": "linux-x86_64", "provenance": prov("examples/asset-fixtures, generated by scripts/assets/make_fixtures.py (git index listing hash)")},
          {"id": "assetkit-source", "kind": "source", "sha256": arch("AssetKit"), "produced_on": "upstream-download", "provenance": prov("github.com/xtool-org/AssetKit commit e763558b55fcbb5a443b1d7b2c6f0972d8bd14f7 (MIT), git archive hash")},
          {"id": "viraptor-actool-source", "kind": "source", "sha256": arch("actool"), "produced_on": "upstream-download", "provenance": prov("github.com/viraptor/actool commit e7a65f308dea3aa25cf885d2ae33a0caec4448bb (MIT), git archive hash")}]
for k, (name, v) in enumerate(real.items()):
    inputs.append({"id": f"real-car-{k}", "kind": "dependency", "sha256": v["sha256"], "produced_on": "upstream-download", "provenance": prov(f"Assets.car from the GitHub release of {name}; third-party content, parsed only, not committed")})
outs = [{"id": i, "path": f"docs/research/artifacts/inix-018-{i}.json", "sha256": shaf(ART / f"inix-018-{i}.json")} for i in ("matrix", "parity", "real-cars")]
ORA = REPO / "examples/asset-oracle"
oracles = [{"id": "actool-oracle", "role": "reference-only", "run_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/39031122519", "workflow": ".github/workflows/actool-oracle.yml", "runner": "mac-vm-apple",
            "xcode": {"version": "26.0", "build": "17A324"}, "tools": [{"name": "actool", "version": "24127 (26.0)"}, {"name": "assetutil", "version": "Xcode 26.0 (17A324)"}],
            "outputs": [{"path": p.relative_to(REPO).as_posix(), "sha256": shaf(p)} for p in sorted(ORA.rglob("*")) if p.is_file()]}]
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-018", "created_utc": now(),
      "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": False}, "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outs,
      "stages": {"source_inspection": {"status": "pass", "command_ids": [c["id"] for c in cmds if c["id"].startswith("parse-")], "output_ids": ["real-cars"]},
                 "compile": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no code is compiled; resources only"},
                 "link": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no code is linked"},
                 "resource_processing": {"status": "pass", "command_ids": ["parity", "matrix"], "output_ids": ["parity", "matrix"]},
                 "packaging": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "Assets.car only; no bundle assembled (4.INIX-022)"},
                 "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "not attempted"},
                 "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device; no Assets.car was loaded by CoreUI"},
                 "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"}},
      "oracles": oracles, "negative_tests": neg, "coverage": [],
      "conclusion": {"result": "partial", "statement": "viraptor/actool (MIT, Linux) compiles iOS images, colours and the legacy app icon to an Assets.car whose CoreUI rendition keys, layouts and pixel formats equal real actool output (parity.json); AssetKit matches for images only. Most variant, vector, single-size icon, tvOS, watchOS, visionOS and data-set cases differ or fail (matrix.json). The reference Assets.car files come from actool 24127 (Xcode 26.0) on the sanctioned macOS VM runner, committed in examples/asset-oracle and listed under oracles as reference-only comparison data, never a build input or a build stage. No catalogue was loaded by CoreUI."}}
OUT.write_text(json.dumps(ev, indent=2) + "\n")
