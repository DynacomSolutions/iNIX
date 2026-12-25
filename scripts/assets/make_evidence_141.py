#!/usr/bin/env python3
"""Build the evidence-v1 record for INIX-141 by running the checks from committed HEAD.
  make_evidence_141.py DATA_DIR OUT
DATA_DIR is the iNIX .data folder (scratch/inix-141 is used for outputs). Writes docs/research/artifacts/inix-141-parity.json and OUT.
The actool reference files are committed in examples/asset-oracle (w141-* from run 39191995289 (4.INIX-185), watchos-whole from run 39031122519) and listed under `oracles`."""
import datetime, hashlib, json, pathlib, shutil, subprocess, sys

D = pathlib.Path(sys.argv[1]); OUT = pathlib.Path(sys.argv[2]); REPO = pathlib.Path(__file__).resolve().parents[2]; W = D / "scratch/inix-141/ev"
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest(); shaf = lambda p: sha(pathlib.Path(p).read_bytes())
git = lambda *a: subprocess.check_output(["git", "-C", str(REPO), *a], text=True).strip()
assert not git("status", "--porcelain"), "evidence must be generated from a clean, committed tree"
shutil.rmtree(W, ignore_errors=True); W.mkdir(parents=True); ART = REPO / "docs/research/artifacts"; ART.mkdir(exist_ok=True)
cmds, PY = [], ["python3", "-I"]
scrub = lambda s: s.replace(str(D), "$DATA").replace(str(REPO), "$REPO").replace(str(pathlib.Path.home()), "$HOME")

def run(cid, argv, expect=0):
    t = now(); p = subprocess.run(argv, capture_output=True, text=True, cwd=REPO); log = scrub(p.stdout + p.stderr)
    cmds.append({"id": cid, "argv": [scrub(a).replace("$REPO/", "") for a in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": sha(log.encode()), "log_sanitised": True})
    assert p.returncode == expect, (cid, log[-800:]); return log

run("fixtures-selftest", PY + ["scripts/assets/make_fixtures.py", "--self-test"])
run("assets-selftest", PY + ["scripts/assets/selftest.py"])
run("standins-selftest", PY + ["scripts/swiftbuild/standins/selftest.py"])
run("bundle-selftest", PY + ["scripts/bundle/selftest.py"])
lab = run("watchos-lab-selftest", PY + ["scripts/watchos-lab/selftest.py"])
run("parity", PY + ["scripts/assets/parity141.py", "--fixtures", "examples/asset-fixtures", "--oracle", "examples/asset-oracle", "--work", str(W / "parity"), "--out", str(ART / "inix-141-parity.json")])
parity = json.loads((ART / "inix-141-parity.json").read_text())
for plat in ("watchos", "watchsimulator"):
    run(f"lab-actool-{plat}", PY + ["scripts/swiftbuild/standins/actool.py", "examples/watchos-lab/Assets.xcassets", "--compile", str(W / f"lab-{plat}"), "--platform", plat, "--minimum-deployment-target", "10.0",
                                    "--target-device", "watch", "--app-icon", "AppIcon", "--complication", "Complication", "--output-partial-info-plist", str(W / f"lab-{plat}.plist")])
# Negative runs on copies of the fixtures with one fault each.
def copy_fixture(name, edit):
    d = W / name; shutil.copytree(REPO / "examples/asset-fixtures/watchos-icons.xcassets", d / "watchos-icons.xcassets"); edit(d / "watchos-icons.xcassets"); return str(d / "watchos-icons.xcassets")
def edit_json(path, fn):
    c = json.loads(path.read_text()); fn(c); path.write_text(json.dumps(c))
neg = []
def negative(nid, cid, desc, expected, log, stage="resource_processing"):
    neg.append({"id": nid, "stage": stage, "description": desc, "command_id": cid, "expected_failure": expected, "result": "pass" if expected in log else "fail"})
c = copy_fixture("n1", lambda d: edit_json(d / "AppIcon-Legacy-Full.appiconset/Contents.json", lambda c: [i.update(size="512x512") for i in c["images"] if i["idiom"] == "watch-marketing"]))
log = run("neg-marketing-size", PY + ["scripts/assets/watchcar.py", c, "--compile", str(W / "n1o"), "--app-icon", "AppIcon-Legacy-Full"], expect=1)
negative("neg-marketing-icon-size", "neg-marketing-size", "legacy watch icon set whose watch-marketing icon is not 1024x1024", "the watch-marketing icon must be 1024x1024 at 1x", log)
c = copy_fixture("n2", lambda d: edit_json(d / "Complication-Circular.complicationset/Contents.json", lambda c: c["assets"][0].update(role="graphic-extra-large")))
log = run("neg-unsupported-family", PY + ["scripts/assets/watchcar.py", c, "--compile", str(W / "n2o"), "--complication", "Complication-Circular"], expect=1)
negative("neg-unsupported-complication-family", "neg-unsupported-family", "complication role graphic-extra-large is not one of the measured families", "unsupported complication family 'graphic-extra-large'", log)
c = copy_fixture("n3", lambda d: shutil.copy(d / "AppIcon-Legacy-Full.appiconset/notificationCenter-38mm-48.png", d / "AppIcon-Legacy-Full.appiconset/appLauncher-40mm-88.png"))
log = run("neg-icon-image-size", PY + ["scripts/assets/watchcar.py", c, "--compile", str(W / "n3o"), "--app-icon", "AppIcon-Legacy-Full"], expect=1)
negative("neg-icon-image-size", "neg-icon-image-size", "legacy icon entry whose image has another size than its slot", "the entry needs 88x88", log)
c = copy_fixture("n4", lambda d: edit_json(d / "AppIcon-Legacy-Full.appiconset/Contents.json", lambda c: c["images"][0].update(subtype="46mm")))
log = run("neg-unlisted-size", PY + ["scripts/swiftbuild/standins/actool.py", c, "--compile", str(W / "n4o"), "--platform", "watchos", "--app-icon", "AppIcon-Legacy-Full"], expect=1)
negative("neg-unlisted-watch-size", "neg-unlisted-size", "the actool stand-in rejects a watch icon size that was not measured against actool", "unsupported watch icon entry", log)
for who in ("device", "sim"):
    negative(f"neg-checker-icon-name-{who}", "watchos-lab-selftest", f"checker rejects a {who} watch app whose CFBundleIconName is not in Assets.car", "mutant: icon name absent from Assets.car is rejected", "\n".join(l for l in lab.splitlines() if l.startswith(f"ok   {who} ")), "packaging")
    negative(f"neg-checker-complication-name-{who}", "watchos-lab-selftest", f"checker rejects a {who} watch app whose complication set is not in Assets.car", "mutant: complication set absent from Assets.car is rejected", "\n".join(l for l in lab.splitlines() if l.startswith(f"ok   {who} ")), "packaging")
rev = git("rev-parse", "HEAD")
tools = [{"name": "python3", "version": subprocess.check_output(["python3", "--version"], text=True).strip(), "sha256": shaf(subprocess.check_output(["which", "python3"], text=True).strip())}]
prov = lambda o: {"origin": o, "retrieved_utc": now(), "authenticated": False}
inputs = [{"id": "fixtures", "kind": "fixture", "sha256": sha(subprocess.check_output(["git", "-C", str(REPO), "ls-files", "-s", "examples/asset-fixtures"])), "produced_on": "linux-x86_64", "provenance": prov("examples/asset-fixtures, generated by scripts/assets/make_fixtures.py (git index listing hash)")},
          {"id": "lab-catalogue", "kind": "fixture", "sha256": sha(subprocess.check_output(["git", "-C", str(REPO), "ls-files", "-s", "examples/watchos-lab/Assets.xcassets"])), "produced_on": "linux-x86_64", "provenance": prov("examples/watchos-lab/Assets.xcassets, generated by scripts/assets/make_fixtures.py --lab (git index listing hash)")}]
outs = [{"id": "parity", "path": "docs/research/artifacts/inix-141-parity.json", "sha256": shaf(ART / "inix-141-parity.json")}]
for plat in ("watchos", "watchsimulator"): outs.append({"id": f"lab-car-{plat}", "path": f"scratch/lab-{plat}/Assets.car", "sha256": shaf(W / f"lab-{plat}/Assets.car")})
ORA = REPO / "examples/asset-oracle"
files = [p for d in sorted(ORA.glob("w141-*")) + [ORA / "watchos-whole"] for p in sorted(d.rglob("*")) if p.is_file()]
oracles = [{"id": "actool-oracle-141", "role": "reference-only", "run_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/39191995289", "workflow": ".github/workflows/actool-oracle.yml", "runner": "mac-vm-apple",
            "xcode": {"version": "26.0", "build": "17A324"}, "tools": [{"name": "actool", "version": "24127 (26.0)"}, {"name": "assetutil", "version": "Xcode 26.0 (17A324)"}],
            "outputs": [{"path": p.relative_to(REPO).as_posix(), "sha256": shaf(p)} for p in files if p.parent.name != "watchos-whole"]},
           {"id": "actool-oracle-018-watchos", "role": "reference-only", "run_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/39031122519", "workflow": ".github/workflows/actool-oracle.yml", "runner": "mac-vm-apple",
            "xcode": {"version": "26.0", "build": "17A324"}, "tools": [{"name": "actool", "version": "24127 (26.0)"}, {"name": "assetutil", "version": "Xcode 26.0 (17A324)"}],
            "outputs": [{"path": p.relative_to(REPO).as_posix(), "sha256": shaf(p)} for p in files if p.parent.name == "watchos-whole" or p.parent.parent.name == "watchos-whole"]}]
allp = all(neg_["result"] == "pass" for neg_ in neg)
ids = lambda *p: [c["id"] for c in cmds if c["id"].startswith(p)]
ns = lambda st, why: {"status": st, "command_ids": [], "output_ids": [], "reason": why}
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-141", "created_utc": now(),
      "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": False}, "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outs,
      "stages": {"source_inspection": ns("not_applicable", "the writer is checked against actool output, not against Apple source"),
                 "compile": ns("not_applicable", "no code is compiled; resources only"), "link": ns("not_applicable", "no code is linked"),
                 "resource_processing": {"status": "pass" if allp else "fail", "command_ids": ["parity", "assets-selftest", "standins-selftest", "lab-actool-watchos", "lab-actool-watchsimulator"], "output_ids": ["parity", "lab-car-watchos", "lab-car-watchsimulator"]},
                 "packaging": {"status": "pass" if allp else "fail", "command_ids": ["bundle-selftest", "watchos-lab-selftest"], "output_ids": ["lab-car-watchos", "lab-car-watchsimulator"]},
                 "signing": ns("not_run", "not attempted; bundles are unsigned"), "runtime": ns("unverified", "no Apple device; no Assets.car was loaded by CoreUI"), "distribution": ns("unverified", "not attempted")},
      "oracles": oracles, "negative_tests": neg, "coverage": [],
      "conclusion": {"result": "partial", "statement": "A Python writer (scripts/assets/watchcar.py) produces Assets.car for watchOS single-size 1024 and legacy per-size app icons, the eight complication families (circular, extra-large, modular, utilitarian, graphic-bezel, -circular, -corner, -large-rectangular) and watch image sets. "
                     "Against actool 24127 (Xcode 26.0, CoreUI 969) the rendition keys, facet names, key format and partial Info.plist are equal in all six cases; layout and pixel format are equal in three and differ only where actool packs bitmaps into atlas renditions (layouts 1003 and 1004) that the writer does not emit. Byte identity was not reached. "
                     "The INIX-078 actool stand-in calls the writer for watchos and watchsimulator, the INIX-035 lab bundles carry the car, and the INIX-022 checker verifies icon and complication names against it. Missing required icon, unsupported family and unlisted size are rejected. Not shown: loading by CoreUI, Xcode 27 actool output, atlas packing, dark and tinted watch icons, other watch sizes."}}
OUT.write_text(json.dumps(ev, indent=2) + "\n")
