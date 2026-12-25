#!/usr/bin/env python3
"""10.INIX-053 self-test: the portable / apple-runtime split. Offline, stdlib only. Each RT_NEGATIVES key is asserted below."""
import copy, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run as R  # noqa: E402
import runtime as RT  # noqa: E402

T = tempfile.mkdtemp(prefix="inix-rt-st-", dir=os.environ.get("INIX_TEST_TMPDIR"))
RT_NEGATIVES = {"neg-runtime-rebuild-rejected", "neg-artefact-hash-mismatch", "neg-runtime-record-incomplete", "neg-portable-with-runtime", "neg-runtime-offline-kind"}
ran = set()
ART = os.path.join(T, "synthetic-artefact.zip")
import zipfile as _zf
with _zf.ZipFile(ART, "w") as _z:
    _z.writestr("Synthetic.app/Info.plist", b"")
ART_SHA = R.SHA(open(ART, "rb").read())


def cell(**kw):
    c = {"id": "rt", "class": "apple-runtime", "platform": "iOS", "arch": "arm64", "sdk": "none", "harness": "scripts/runner/runtime.py", "kind": "toolchain",
         "argv": ["python3", "-I", "scripts/runner/runtime.py", "simctl"], "runtime": {"asserts": ["lifecycle", "api"], "target_os": "iOS", "target_model": "iPhone",
         "artefact": {"path": ART, "sha256": ART_SHA}}}
    c.update(kw)
    return c


def go(c, *args):
    m = os.path.join(T, "m.json")
    json.dump({"cells": [c]}, open(m, "w"))
    return subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "run", "--manifest", m, "--out", os.path.join(T, "o.json"), *args], capture_output=True, text=True)


try:
    assert RT.check_cell(cell()) is None
    # any build tool, build verb or build script in the command is refused at manifest load
    for argv in (["xcodebuild", "build"], ["python3", "-I", "scripts/runner/runtime.py", "--build"], ["python3", "scripts/ios-lab/build.py"], ["swiftc", "a.swift"], ["sh", "-c", "x"] + ["build"]):
        p = go(cell(argv=argv), "--mode", "all")
        assert p.returncode == 2 and "would rebuild the application" in p.stderr, (argv, p)
    ran.add("neg-runtime-rebuild-rejected")

    # a declared hash that does not match the committed artefact fails even though no Apple host is here
    bad = cell()
    bad["runtime"]["artefact"]["sha256"] = "0" * 64
    p = go(bad, "--mode", "all")
    assert p.returncode == 1 and "FAIL cell rt" in p.stderr, p
    assert "artefact sha256 mismatch" in json.load(open(os.path.join(T, "o.json")))["cells"][0]["reason"]
    ran.add("neg-artefact-hash-mismatch")

    # no Apple host: skipped with a reason, not a pass
    p = go(cell(needs=["tool:xcrun-absent"]), "--mode", "all")
    assert p.returncode == 0 and "SKIPPED rt" in p.stdout, p

    # the record must name OS, model and the declared hash and pass every declared assertion
    c = cell()
    good = {"os_version": "iOS 27.0", "device_model": "iPhone 17 (simulator)", "artefact_sha256": c["runtime"]["artefact"]["sha256"], "asserts": {"lifecycle": "pass", "api": "pass"}}
    line = lambda r: (RT.MARK + json.dumps(r)).encode()
    assert RT.parse_record(c, line(good))[1] is None
    for mut in ({"os_version": ""}, {"device_model": None}, {"artefact_sha256": "1" * 64}, {"asserts": {"lifecycle": "pass"}}, {"asserts": {"lifecycle": "pass", "api": "fail"}}):
        assert RT.parse_record(c, line(dict(good, **mut)))[1], mut
    assert RT.parse_record(c, b"no record\n")[1]
    ran.add("neg-runtime-record-incomplete")
    # the collector rejects an apple-runtime pass without the record
    doc = {"schema_version": "runner-results-v1", "mode": "all", "strict": False, "summary": {"pass": 1, "fail": 0, "skipped": 0},
           "cells": [{"id": "rt", "class": "apple-runtime", "kind": "toolchain", "status": "pass", "exit_code": 0, "output_sha256": R.EMPTY}]}
    doc["digest"] = R.SHA(R.canon(doc))
    try:
        R.check_doc(doc)
        raise SystemExit("collector accepted an apple-runtime pass without a record")
    except R.Error as e:
        assert "without OS version" in str(e)

    p = go(cell(runtime=None, **{"class": "portable"}) | {"runtime": {"asserts": ["api"]}}, "--mode", "all")
    assert p.returncode == 2 and "portable cell has a runtime block" in p.stderr, p
    ran.add("neg-portable-with-runtime")
    p = go(cell(kind="offline"), "--mode", "offline")
    assert p.returncode == 2 and "must be kind toolchain" in p.stderr, p
    ran.add("neg-runtime-offline-kind")

    assert ran == RT_NEGATIVES, ran ^ RT_NEGATIVES
    # the committed manifest: any apple-runtime cell loads and its artefact hash matches
    cells = R.load_manifest(os.path.join(HERE, "manifest.json"))
    rts = [c for c in cells if c.get("class") == "apple-runtime"]
    assert all(RT.preflight(c, R.REPO) is None for c in rts)
    # 10.INIX-259: a hung simctl call fails the cell after its timeout instead of stalling the shared runner
    try:
        RT.sh("sleep", "30", timeout=1)
        raise AssertionError("a hung command must time out")
    except RuntimeError as e:
        assert "no result after 1s" in str(e), e
    # pack_artefact is deterministic and keeps the mode bits
    import pack_artefact as PA, zipfile
    b = os.path.join(T, "P.app")
    os.makedirs(b)
    open(os.path.join(b, "P"), "wb").write(b"x")
    os.chmod(os.path.join(b, "P"), 0o755)
    z1, z2 = os.path.join(T, "1.zip"), os.path.join(T, "2.zip")
    PA.pack(b, z1)
    PA.pack(b, z2)
    assert open(z1, "rb").read() == open(z2, "rb").read() and (zipfile.ZipFile(z1).infolist()[0].external_attr >> 16) & 0o777 == 0o755
    print("runtime selftest: ok")
finally:
    shutil.rmtree(T, ignore_errors=True)
