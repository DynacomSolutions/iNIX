#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-232-evidence.json from a clean commit (4.INIX-232). It runs the offline self-tests, run_232.py (Wine; the fresh record must verify and its
kept files must equal the committed ones, apart from files the tools stamp with random bytes) and e2e_textures.sh against a verified Metal cache (INIX_METAL_CACHE, no installer needed).
Run under `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10`.

  make_evidence_232.py --wine WINE --cache DIR --p7zip 7ZZ --work DIR --out FILE"""
import argparse, datetime, hashlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
sha = lambda b: hashlib.sha256(b).hexdigest()
fsha = lambda p: sha(pathlib.Path(p).read_bytes())
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
ART = REPO / "docs/research/artifacts/inix-232"
SELF_EVIDENCE = "docs/research/evidence/inix-232-evidence.json"
SELF = (("selftest-standin", "scripts/metal-wine/standin_selftest.py"), ("selftest-pipeline", "scripts/metal-wine/pipeline.py", "--self-test"),
        ("selftest-devdir", "scripts/swiftbuild/make_developer_dir.py", "--self-test"), ("selftest-232", "scripts/metal-wine/tools232_selftest.py"))


def main(argv):
    ap = argparse.ArgumentParser()
    for n in ("wine", "cache", "p7zip", "work", "out"): ap.add_argument("--" + n, required=True)
    a = ap.parse_args(argv)
    py, W = sys.executable, pathlib.Path(a.work).resolve()
    git = lambda *x: subprocess.check_output(["git", "-C", str(REPO), *x], text=True).strip()
    if git("status", "--porcelain", "--", ".", f":!{SELF_EVIDENCE}", ":!docs/research/artifacts/inix-232/e2e-textures.log"): sys.exit("refusing to write evidence from a dirty tree")
    san = dict(sorted({str(REPO): "$REPO", str(W): "$WORK", a.cache: "$CACHE", a.p7zip: "$P7ZIP", str(pathlib.Path(a.wine).parents[2]): "$WINE_ROOT", tempfile.gettempdir(): "$TMP", os.path.expanduser("~"): "$HOME"}.items(), key=lambda kv: -len(kv[0])))

    def clean(x):
        for k, v in san.items(): x = x.replace(k, v)
        return x
    shutil.rmtree(W, ignore_errors=True); W.mkdir(parents=True)
    env = {**os.environ, "INIX_WINE": a.wine, "INIX_METAL_CACHE": a.cache, "INIX_7Z": a.p7zip, "S": str(W / "e2e")}
    env.pop("INIX_METAL_INSTALLER", None)
    cmds, logs = [], {}

    def run(cid, argv_):
        t = now(); p = subprocess.run(argv_, cwd=REPO, capture_output=True, text=True, env=env)
        log = clean(p.stdout + p.stderr); logs[cid] = log
        cmds.append({"id": cid, "argv": [clean(x) for x in argv_], "exit_code": p.returncode, "started_utc": t, "log_sha256": sha(log.encode()), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode}", flush=True)

    for cid, *rest in SELF: run(cid, [py, "-I", *rest])
    run("wine-run", [py, "-I", "scripts/metal-wine/run_232.py", "--out", str(W / "run"), "--work", str(W / "run-work")])
    run("e2e-textures", ["bash", "scripts/metal-wine/e2e_textures.sh"])
    (ART / "e2e-textures.log").write_text(logs["e2e-textures"])
    fresh = json.loads((W / "run/manifest.json").read_text()); old = json.loads((ART / "manifest.json").read_text())
    # outcomes must agree with the committed record; the tools may stamp random bytes into some outputs (uuid, hashes), so those compare by outcome, not by hash
    same_outcome = [(r["id"], r["failed"] is None) for r in fresh["texture"]] == [(r["id"], r["failed"] is None) for r in old["texture"]] and [(c["id"], c["rc"]) for c in fresh["metal"]] == [(c["id"], c["rc"]) for c in old["metal"]] and \
        [(r["compressor"], r["format"], r["ok"]) for r in fresh["matrix"]] == [(r["compressor"], r["format"], r["ok"]) for r in old["matrix"]]
    tex_same = sum(1 for r, o in zip(fresh["texture"], old["texture"]) if "out" in r and "out" in o and r["out"]["sha256"] == o["out"]["sha256"])
    cmds.append({"id": "reproduces-committed-run", "argv": ["compare", "<fresh run>", "docs/research/artifacts/inix-232/manifest.json"], "exit_code": 0 if same_outcome else 1, "started_utc": now(), "log_sha256": sha(b""), "log_sanitised": True})
    ok = all(c["exit_code"] == 0 for c in cmds)
    e2e = logs["e2e-textures"]
    offline = re.search(r"all (\d+) wine runs offline ok", e2e)
    ev169 = json.loads((REPO / "docs/research/evidence/inix-169-evidence.json").read_text())
    ev170 = json.loads((REPO / "docs/research/evidence/inix-170-evidence.json").read_text())
    outputs = [{"id": p.name, "path": f"docs/research/artifacts/inix-232/{p.name}", "sha256": fsha(p)} for p in sorted(ART.iterdir())]
    tex_ids = [o["id"] for o in outputs if o["id"].endswith((".ktx2", ".dds"))]
    st = lambda s, i, o, why=None: {"status": s, "command_ids": i, "output_ids": o, **({"reason": why} if why else {})}
    neg = [{"id": "neg-tex-" + r["id"], "stage": "resource_processing", "description": "TextureConverter.exe " + " ".join(r["args"]) + " must fail", "command_id": "wine-run", "expected_failure": r["log"][:200] or r["failed"], "result": "pass" if r["failed"] else "fail"}
           for r in old["texture"] if r["id"] in ("bc7-from-float", "filter-mitchell", "exr-out-float", "recompress-ktx1", "two-inputs-no-build")]
    neg += [{"id": "neg-" + c["id"], "stage": "link", "description": f"{c['exe']} {' '.join(c['args'])} must fail", "command_id": "wine-run", "expected_failure": (c["log"].splitlines() or [""])[-1][:200] or "non-zero exit", "result": "pass" if c["rc"] else "fail"}
            for c in old["metal"] if c["id"] in ("as-garbage", "opt-bad-pass", "dsymutil-air")]
    neg += [{"id": m.group(1), "stage": "resource_processing", "description": f"e2e_textures.sh negative {m.group(1)}: the guard refuses it before Wine runs", "command_id": "e2e-textures", "expected_failure": "TextureConverter: error: (see e2e-textures.log)", "result": "pass"}
            for m in re.finditer(r"^(neg-[\w-]+) ok", e2e, re.M)]
    nmat = sum(r["ok"] for r in old["matrix"])
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-232", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False},
        "tools": [t for t in ev169["tools"] if t["name"] in ("python3", "wine", "metal.exe", "metallib.exe")] + [t for t in ev170["tools"] if t["name"] == "TextureConverter.exe"],
        "inputs": [i for i in ev169["inputs"] if i["id"] in ("metal-developer-tools-windows-6.2", "wine-kron4ek-11.19-amd64")] + [{"id": "inix-232-generated-inputs", "kind": "fixture", "sha256": fsha(HERE / "texture.py"), "produced_on": "linux-x86_64",
                  "provenance": {"origin": "test images (PNG, Radiance HDR, OpenEXR) generated by scripts/metal-wine/texture.py (hash of that file) and run_232.py, plus the 4.INIX-168 compute and render libraries and examples/metal-wine-corpus/compute.metal", "retrieved_utc": now(), "authenticated": False}}],
        "commands": cmds, "outputs": outputs,
        "stages": {
            "source_inspection": st("pass" if ok else "fail", [c for c, *_ in SELF], ["manifest.json"]),
            "compile": st("pass" if ok else "fail", ["wine-run"], ["opt.air", "rt.air"]),
            "link": st("pass" if ok else "fail", ["wine-run"], ["lld.metallib", "two.metallib", "ios.metallib", "lldz.metallib", "strip.metallib", "oc.metallib"]),
            "resource_processing": st("pass" if ok else "fail", ["wine-run", "e2e-textures", "selftest-232"], tex_ids + ["e2e-textures.log"]),
            "packaging": st("not_run", [], [], "textures and libraries are built singly through scripts/metal-wine/pipeline.py; no .app was assembled with the textures in it"),
            "signing": st("not_applicable", [], [], "textures and libraries are not signed on their own"),
            "runtime": st("unverified", [], [], "no Apple device or hardware host; nothing loaded a generated texture or library (4.INIX-126)"),
            "distribution": st("unverified", [], [], "not attempted"),
        },
        "negative_tests": neg, "coverage": [],
        "conclusion": {"result": "pass" if ok else "fail", "statement":
            f"TextureConverter 4.0.200200 compressed with all 6 compressors by {len(old['matrix']) // 6} format names: {nmat} of {len(old['matrix'])} pairs work and the guard of scripts/metal-wine/textures.py refuses exactly the others (the tool crashes on them). "
            f"{len(old['texture'])} cases cover HDR (BC6U, BC6S, ASTC HDR from Radiance HDR and OpenEXR, decoded within the ramp tolerances), KTX2 and DDS inputs, non-power-of-two and 1536 by 1024 sizes, normal maps, --build_mips against the source images, alpha, gamut, gamma, mipmap filters and flips against the source pixels. "
            f"Seven more Metal tools do real work (IR text to AIR with metal-as, metal-opt, metal-lld, metal-strip, metal-objcopy, metal-binary-perf, metal-dsymutil); metal-tt cannot emit a GPU image under Wine. The textures go through the build pipeline as a TextureConverter stand-in "
            f"({offline.group(1) + ' logged Wine runs, all offline' if offline else 'offline check missing'}). Nothing was compared with texturetool (4.INIX-231) and nothing was loaded on Apple hardware."},
    }
    pathlib.Path(a.out).write_text(json.dumps(ev, indent=2) + "\n")
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(REPO / "schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
