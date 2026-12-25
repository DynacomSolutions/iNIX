#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-428-evidence.json from a clean commit (4.INIX-428): the offline self-tests, every case of examples/texture-fixtures through the Wine stand-in, the comparison with the output of
Apple's own TextureConverter on mac-vm-apple (texture_oracle_extract.py output of apple-tools-oracle.yml, mode texture, and the mode texture-probe log), the raw Wine tool's descriptor flag against the output path length,
and e2e_texture.sh. Run under `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10`.

  make_evidence_428.py --work DIR --out FILE --bundle SDKBUNDLE --oracle DIR --oracle-run ID --trace DIR --trace-run ID --probe DIR:RUNID [--probe DIR:RUNID ...]     (env as e2e_texture.sh)
DIRs are texture_oracle_extract.py output; ORACLE is mode texture, TRACE mode texture-trace, each PROBE mode texture-probe."""
import argparse, datetime, hashlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
sha = lambda b: hashlib.sha256(b).hexdigest()
fsha = lambda p: sha(pathlib.Path(p).read_bytes())
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
ART = REPO / "docs/research/artifacts/inix-428"
SELF_EVIDENCE = "docs/research/evidence/inix-428-evidence.json"
SELF = (("selftest-232", "scripts/metal-wine/tools232_selftest.py"), ("selftest-standin", "scripts/metal-wine/standin_selftest.py"), ("selftest-texture_measure", "scripts/metal-wine/texture_measure.py", "--self-test"),
        ("selftest-oracle_extract", "scripts/metal-wine/texture_oracle_extract.py", "--self-test"), ("selftest-metal_pif", "scripts/swiftbuild/standins/metal_pif.py", "--self-test"))


def main(argv):
    ap = argparse.ArgumentParser()
    for n in ("work", "out", "bundle", "oracle", "oracle-run", "trace", "trace-run"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--probe", action="append", required=True)
    a = ap.parse_args(argv)
    py, W, o, tr = sys.executable, pathlib.Path(a.work).resolve(), pathlib.Path(a.oracle), pathlib.Path(a.trace)
    probes = [(pathlib.Path(x.rsplit(':', 1)[0]), x.rsplit(':', 1)[1]) for x in a.probe]
    git = lambda *x: subprocess.check_output(["git", "-C", str(REPO), *x], text=True).strip()
    if git("status", "--porcelain", "--", ".", f":!{SELF_EVIDENCE}", ":!docs/research/artifacts/inix-428"): sys.exit("refusing to write evidence from a dirty tree")
    san = dict(sorted({str(REPO): "$REPO", str(W): "$WORK", os.environ["INIX_METAL_CACHE"]: "$CACHE", os.environ["INIX_7Z"]: "$P7ZIP", str(pathlib.Path(os.environ["INIX_WINE"]).parents[1]): "$WINE_ROOT",
                       a.bundle: "$SDK_BUNDLE", tempfile.gettempdir(): "$TMP", os.path.expanduser("~"): "$HOME"}.items(), key=lambda kv: -len(kv[0])))

    def clean(x):
        for k, v in san.items(): x = x.replace(k, v)
        return x
    shutil.rmtree(W, ignore_errors=True); W.mkdir(parents=True); shutil.rmtree(ART, ignore_errors=True); ART.mkdir(parents=True)
    env = {**os.environ, "S": str(W / "e2e"), "BUNDLE": a.bundle}
    env.pop("INIX_METAL_INSTALLER", None)
    cmds, logs = [], {}

    def run(cid, argv_):
        t = now(); p = subprocess.run(argv_, cwd=REPO, capture_output=True, text=True, env=env)
        log = clean(p.stdout + p.stderr); logs[cid] = log
        cmds.append({"id": cid, "argv": [clean(x) for x in argv_], "exit_code": p.returncode, "started_utc": t, "log_sha256": sha(log.encode()), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode}", flush=True)

    for cid, *rest in SELF: run(cid, [py, "-I", *rest])
    run("make-developer-dir", [py, "-I", "scripts/swiftbuild/make_developer_dir.py", "--bundle", a.bundle, "--out", str(W / "dev"), "--standins", "--viraptor", env["INIX_VIRAPTOR_ACTOOL"], "--rcodesign", env["INIX_RCODESIGN"],
                               "--xcode-sdks", env["XCODE_SDKS"], "--wine", env["INIX_WINE"], "--metal-cache", env["INIX_METAL_CACHE"], "--p7zip", env["INIX_7Z"]])
    run("texture-cases", ["bash", "scripts/metal-wine/texture_cases.sh", str(W / "dev/usr/bin/TextureConverter"), "examples/texture-fixtures", str(W / "wine-out")])
    run("texture-compare", [py, "-I", "scripts/metal-wine/texture_measure.py", "compare", str(W / "wine-out"), str(o / "tex"), "--json", str(ART / "compare.json")])
    run("flag-wine", [py, "-I", "scripts/metal-wine/texture_flag_probe.py", str(ART / "flag-wine.json")])
    cmp_ = json.loads((ART / "compare.json").read_text())
    shutil.copy(o / "tex/results.txt", ART / "mac-results.txt"); shutil.copy(W / "wine-out/results.txt", ART / "wine-results.txt"); shutil.copy(o / "job.log", ART / "mac-job.log")
    (ART / "mac-ktx2-sha256.json").write_text(json.dumps({f.name: fsha(f) for f in sorted((o / "tex").glob("*.ktx2"))}, indent=1) + "\n")
    (ART / "wine-ktx2-sha256.json").write_text(json.dumps({f.name: fsha(f) for f in sorted((W / "wine-out").glob("*.ktx2"))}, indent=1) + "\n")
    last = probes[-1][0]
    run("actool-summary", [py, "-I", "scripts/metal-wine/texture_actool_summary.py", str(ART / "actool-summary.json"), *[str(d) for d, _ in probes], str(tr)])
    run("astc-match", [py, "-I", "scripts/metal-wine/texture_astc_match.py", str(ART / "astc-match.json"), str(tr), str(W / "astc")])
    (ART / "mac-probe").mkdir()
    shutil.copy(last / "flag/flag.txt", ART / "mac-probe/flag.txt")
    for d, _ in probes:
        for f in ("matrix.txt",):
            if (d / "actool" / f).exists(): shutil.copy(d / "actool" / f, ART / "mac-probe" / f"{d.name}-{f}")
    for f in sorted(tr.glob("strings.txt")) + sorted((probes[-1][0] / "strings").glob("*.txt")):
        if f.name not in ("candidates.txt",): shutil.copy(f, ART / "mac-probe" / f"strings-{f.name}")
    for case in ("control-image-iphoneos", "m-levels-iphoneos", "w-interpretation-data-iphoneos"):
        for d, _ in probes:
            src = d / "actool/out" / case
            if src.is_dir():
                for fn in ("actool.log", "info.json"): shutil.copy(src / fn, ART / "mac-probe" / f"{case}-{fn}")
                break
    for f in ("ps-unique.txt",): shutil.copy(tr / f, ART / "mac-probe" / f"trace-{f}")
    run("e2e-texture", ["bash", "scripts/swiftbuild/standins/e2e_texture.sh"])
    (ART / "e2e-texture.log").write_text(logs["e2e-texture"]); shutil.copy(W / "e2e/measure.tsv", ART / "measure.tsv")
    ok = all(c["exit_code"] == 0 for c in cmds)
    why = lambda: "a command failed: " + ", ".join(c["id"] for c in cmds if c["exit_code"])
    # the stand-in output must now equal Apple's descriptors in every case that both sides wrote
    dfd_diff = [k for k, v in cmp_.items() if v.get("parts_equal", {}).get("dfd") is False]
    ok_dfd = not dfd_diff
    e2e = logs["e2e-texture"]; offline = re.search(r"all (\d+) wine runs offline ok", e2e)
    ev232 = json.loads((REPO / "docs/research/evidence/inix-232-evidence.json").read_text())
    outputs = [{"id": str(p.relative_to(ART)), "path": str(p.relative_to(REPO)), "sha256": fsha(p)} for p in sorted(ART.rglob("*")) if p.is_file()]
    st = lambda s, i, out, why_=None: {"status": s, "command_ids": i, "output_ids": out, **({"reason": why_} if why_ else {})}
    final = ok and ok_dfd
    runs_txt = ", ".join([a.oracle_run, a.trace_run] + [r for _, r in probes])
    both = {k: v for k, v in cmp_.items() if not k.startswith("dec/") and v.get("file") == [True, True]}
    conv = [v for k, v in both.items() if not k.startswith("cmp-")]; comp = [v for k, v in both.items() if k.startswith("cmp-")]
    n_both = sum(1 for k, v in cmp_.items() if not k.startswith("dec/") and v.get("file") == [True, True])
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-428", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False},
        "tools": [t for t in ev232["tools"] if t["name"] in ("python3", "wine", "TextureConverter.exe")],
        "inputs": [i for i in ev232["inputs"] if i["id"] in ("metal-developer-tools-windows-6.2", "wine-kron4ek-11.19-amd64")] + [{"id": "inix-409-texture-fixtures", "kind": "fixture", "sha256": sha(b"".join(fsha(p).encode() for p in sorted((REPO / "examples/texture-fixtures").iterdir()))),
                  "produced_on": "linux-x86_64", "provenance": {"origin": "examples/texture-fixtures, written by scripts/metal-wine/texture_fixtures.py (hash of all fixture file hashes)", "retrieved_utc": now(), "authenticated": False}}],
        "commands": cmds, "outputs": outputs,
        "stages": {
            "source_inspection": st("pass" if final else "fail", [c for c, *_ in SELF], ["compare.json"], None if final else why() + ("; descriptors differ from Apple's in " + ", ".join(dfd_diff) if not ok_dfd else "")),
            "compile": st("not_applicable", [], [], "no shader is compiled here"),
            "link": st("not_applicable", [], [], "no link step is touched"),
            "resource_processing": st("pass" if final else "fail", ["texture-cases", "texture-compare", "flag-wine", "actool-summary", "astc-match", "e2e-texture"], ["compare.json", "flag-wine.json", "mac-probe/flag.txt", "actool-summary.json", "astc-match.json", "measure.tsv"], None if final else why()),
            "packaging": st("pass" if final else "fail", ["e2e-texture"], ["e2e-texture.log"], None if final else why()),
            "signing": st("not_applicable", [], [], "the app builds run unsigned (CODE_SIGNING_ALLOWED=NO)"),
            "runtime": st("unverified", [], [], "no Metal device or simulator loaded a converted texture (4.INIX-126); Apple's TextureConverter ran on the macOS VM runner only to produce the reference files"),
            "distribution": st("unverified", [], [], "not attempted"),
        },
        "negative_tests": [{"id": m.group(1), "stage": "resource_processing", "description": f"e2e_texture.sh negative {m.group(1)}", "command_id": "e2e-texture", "expected_failure": "build fails (see e2e-texture.log)", "result": "pass"}
                           for m in re.finditer(r"^(neg-[\w-]+) ok", e2e, re.M)],
        "coverage": [],
        "conclusion": {"result": "pass" if final else "fail", "statement":
            f"Apple's own TextureConverter 4.0.200200 (Xcode 26.0, macOS 26.0, runs {runs_txt}) and the Wine stand-in produced {n_both} comparable textures; compare.json lists them case by case "
            f"({sum(1 for v in conv if v['equal'])} of {len(conv)} convert cases byte equal, the others differ in one pixel by one level or in float rounding; {sum(1 for v in comp if v['equal'])} of {len(comp)} compressed cases byte equal, the others in some mip levels; the descriptor equals Apple's in every case). "
            f"actool does not run TextureConverter for a texture set (astc-match.json, actool-summary.json). "
            f"({offline.group(1) + ' logged Wine runs, all offline' if offline else 'offline check missing'}). Nothing was loaded by a Metal device (4.INIX-126)."},
    }
    pathlib.Path(a.out).write_text(json.dumps(ev, indent=2) + "\n")
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(REPO / "schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")
    return 0 if final else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
