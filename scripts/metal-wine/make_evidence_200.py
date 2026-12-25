#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-200-evidence.json from a clean commit (4.INIX-200). It re-runs the offline self-tests, bench_200.py and scripts/swiftbuild/standins/e2e_metal.sh
against a verified Metal cache (INIX_METAL_CACHE; no installer needed). The "before" timings (docs/research/artifacts/inix-200/bench-before.json) were measured with the same
bench on the code of 4.INIX-169 and are committed, since that code no longer exists. Run it under `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M`.

  make_evidence_200.py --wine WINE --cache DIR --p7zip 7ZZ --work DIR --swbuild BIN --bundle DIR --rcodesign BIN --viraptor BIN --out FILE
The bench must use a cache you own, because it stops the Wine server of the cache's prefix: pass a directory whose <sha>/prefix is a private copy (see the research note)."""
import argparse, datetime, hashlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
sha = lambda b: hashlib.sha256(b).hexdigest()
fsha = lambda p: sha(pathlib.Path(p).read_bytes())
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
ART = REPO / "docs/research/artifacts/inix-200"
SELF = (("selftest-standin", "scripts/metal-wine/standin_selftest.py"), ("selftest-pipeline", "scripts/metal-wine/pipeline.py", "--self-test"),
        ("selftest-devdir", "scripts/swiftbuild/make_developer_dir.py", "--self-test"), ("selftest-assert", "scripts/metal-wine/pipeline_assert.py", "--self-test"))


def main(argv):
    ap = argparse.ArgumentParser()
    for n in ("wine", "cache", "p7zip", "work", "swbuild", "bundle", "rcodesign", "viraptor", "out"): ap.add_argument("--" + n, required=True)
    a = ap.parse_args(argv)
    py, W = sys.executable, pathlib.Path(a.work).resolve()
    git = lambda *x: subprocess.check_output(["git", "-C", str(REPO), *x], text=True).strip()
    if git("status", "--porcelain", "--", ".", ":!docs/research/evidence/inix-200-evidence.json", ":!docs/research/artifacts/inix-200"): sys.exit("refusing to write evidence from a dirty tree")
    san = dict(sorted({str(REPO): "$REPO", str(W): "$WORK", a.cache: "$CACHE", a.p7zip: "$P7ZIP", a.viraptor: "$VIRAPTOR_ACTOOL", a.rcodesign: "$RCODESIGN", str(pathlib.Path(a.wine).parents[2]): "$WINE_ROOT",
                       str(pathlib.Path(a.swbuild).parents[2]): "$SWB", tempfile.gettempdir(): "$TMP", os.path.expanduser("~"): "$HOME"}.items(), key=lambda kv: -len(kv[0])))

    def clean(x):
        for k, v in san.items(): x = x.replace(k, v)
        return x
    shutil.rmtree(W, ignore_errors=True); W.mkdir(parents=True)
    env = {**os.environ, "INIX_WINE": a.wine, "INIX_METAL_CACHE": a.cache, "INIX_7Z": a.p7zip, "SWBUILD": a.swbuild, "BUNDLE": a.bundle, "INIX_RCODESIGN": a.rcodesign,
           "INIX_VIRAPTOR_ACTOOL": a.viraptor, "S": str(W / "e2e")}
    env.pop("INIX_METAL_INSTALLER", None)
    cmds, logs = [], {}

    def run(cid, argv_):
        t = now(); p = subprocess.run(argv_, cwd=REPO, capture_output=True, text=True, env=env)
        log = clean(p.stdout + p.stderr); logs[cid] = log
        cmds.append({"id": cid, "argv": [clean(x) for x in argv_], "exit_code": p.returncode, "started_utc": t, "log_sha256": sha(log.encode()), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode}", flush=True)

    for cid, *rest in SELF: run(cid, [py, "-I", *rest])
    run("bench", [py, "-I", "scripts/metal-wine/bench_200.py", "--wine", a.wine, "--metal-cache", a.cache, "--p7zip", a.p7zip, "--work", str(W / "bench"), "--out", str(W / "bench-after.json")])
    run("e2e-metal", ["bash", "scripts/swiftbuild/standins/e2e_metal.sh"])
    ART.mkdir(parents=True, exist_ok=True)
    (ART / "e2e-metal.log").write_text(logs["e2e-metal"])
    bench = json.loads((W / "bench-after.json").read_text()); before = json.loads((ART / "bench-before.json").read_text())
    (ART / "bench-after.json").write_text(json.dumps(bench, indent=2) + "\n")
    ok = all(c["exit_code"] == 0 for c in cmds)
    e2e = logs["e2e-metal"]
    offline = re.search(r"all (\d+) wine runs offline ok", e2e)
    many = re.search(r"many build rc=0 in ([\d.]+) s", e2e)
    ev169 = json.loads((REPO / "docs/research/evidence/inix-169-evidence.json").read_text())
    k = bench["keepalive_20"]; kb = before["keepalive_0"]
    outputs = [{"id": n, "path": f"docs/research/artifacts/inix-200/{n}", "sha256": fsha(ART / n)} for n in ("bench-before.json", "bench-after.json", "e2e-metal.log")]
    st = lambda s, i, o, why=None: {"status": s, "command_ids": i, "output_ids": o, **({"reason": why} if why else {})}
    neg = [{"id": m.group(1), "stage": "compile", "description": f"e2e_metal.sh negative {m.group(1)} still fails as required after the 4.INIX-200 change", "command_id": "e2e-metal",
            "expected_failure": "see e2e-metal.log", "result": "pass"} for m in re.finditer(r"^(neg-[\w-]+|direct-neg|spm-neg|spm-nostandin) ok$", e2e, re.M)]
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-200", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False},
        "tools": [t for t in ev169["tools"] if t["name"] in ("python3", "wine", "metal.exe", "metallib.exe", "swbuild")],
        "inputs": [i for i in ev169["inputs"] if i["id"] in ("metal-developer-tools-windows-6.2", "wine-kron4ek-11.19-amd64")],
        "commands": cmds, "outputs": outputs,
        "stages": {
            "source_inspection": st("pass" if ok else "fail", [c for c in ("selftest-standin", "selftest-pipeline", "selftest-devdir", "selftest-assert")], ["e2e-metal.log"]),
            "compile": st("pass" if ok else "fail", ["bench", "e2e-metal"], ["bench-before.json", "bench-after.json", "e2e-metal.log"]),
            "link": st("pass" if ok else "fail", ["e2e-metal"], ["e2e-metal.log"]),
            "resource_processing": st("not_applicable", [], [], "no resources besides the Metal library"),
            "packaging": st("pass" if ok else "fail", ["e2e-metal"], ["e2e-metal.log"]),
            "signing": st("not_applicable", [], [], "the Metal route does not sign"),
            "runtime": st("unverified", [], [], "no Apple hardware host; no library was loaded by Metal (4.INIX-126)"),
            "distribution": st("unverified", [], [], "not attempted"),
        },
        "negative_tests": neg, "coverage": [],
        "conclusion": {"result": "pass" if ok else "fail", "statement":
            f"A `metal -c` through the stand-in took {kb['warm_call_s']} s before (measured at load {before['load_start'][0]}) and {k['warm_call_s']} s after (load {bench['load_start'][0]}); eight compiles took {kb['serial_s']} s and {k['parallel_s']} s; "
            f"a call after 6 s idle took {kb['after_6s_idle_s']} s and {k['after_6s_idle_s']} s. The cause was the stand-in's output pipes, which Wine's session processes keep open until the Wine server exits, not Wine start-up. "
            f"Tool runs now share the prefix in parallel, and every Wine run is still in `unshare -U -n` ({offline.group(1) + ' logged runs' if offline else 'offline check missing'}). An iOS app target with eight shaders built in {many.group(1) if many else '?'} s through Swift Build (60 s before, measured once). Timings depend on the load of the shared host."},
    }
    pathlib.Path(a.out).write_text(json.dumps(ev, indent=2) + "\n")
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(REPO / "schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
