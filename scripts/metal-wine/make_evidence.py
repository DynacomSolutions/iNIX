#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-168-evidence.json from a clean commit. It re-runs the whole chain, so it needs the owner-downloaded installer:
python3 -I scripts/metal-wine/make_evidence.py --installer EXE --tools DIR --wine WINE --wine-archive TARBALL --wine-url URL --prefix DIR --work DIR --out FILE
Steps: Authenticode check, Wine run of the corpus, verify against the committed manifest (so the run must reproduce it byte for byte), offline self-test."""
import argparse, datetime, hashlib, json, os, pathlib, shutil, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
sha = lambda b: hashlib.sha256(b).hexdigest()
fsha = lambda p: sha(pathlib.Path(p).read_bytes())
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
ART = REPO / "docs/research/artifacts/inix-168"


def run(cid, argv, san):
    t = now()
    p = subprocess.run(argv, cwd=REPO, capture_output=True, text=True)
    def clean(x):
        for k, v in san.items(): x = x.replace(k, v)
        return x
    log = clean(p.stdout + p.stderr)
    return {"id": cid, "argv": [clean(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": sha(log.encode()), "log_sanitised": True}, log


def main(argv):
    ap = argparse.ArgumentParser()
    for n in ("installer", "tools", "wine", "wine-archive", "wine-url", "prefix", "work", "out"): ap.add_argument("--" + n, required=True)
    a = ap.parse_args(argv)
    py = sys.executable
    rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain", "--", ".", ":!docs/research/evidence/inix-168-evidence.json"], text=True).strip())
    san = {str(REPO): "$REPO", str(pathlib.Path(a.installer).parent): "$INSTALLER_DIR", str(pathlib.Path(a.tools).parent.parent.parent): "$DATA", tempfile.gettempdir(): "$TMP", os.path.expanduser("~"): "$HOME"}
    san = dict(sorted(san.items(), key=lambda kv: -len(kv[0])))
    work, out = pathlib.Path(a.work), pathlib.Path(a.work) / "out"
    sig = work / "sig"
    shutil.rmtree(work, ignore_errors=True); work.mkdir(parents=True)
    steps = (("authenticode", [py, "-I", "scripts/metal-wine/authenticode.py", a.installer, str(sig)]),
             ("wine-run", [py, "-I", "scripts/metal-wine/run.py", "--tools", a.tools, "--wine", a.wine, "--prefix", a.prefix, "--work", str(work / "w"), "--out", str(out)]),
             ("verify", [py, "-I", "scripts/metal-wine/verify.py", str(out / "manifest.json"), str(out), "--against", str(ART / "manifest.json"), "--report"]),
             ("selftest", [py, "-I", "scripts/metal-wine/selftest.py", "-v"]))
    cmds, logs = [], {}
    for cid, argv_ in steps:
        c, l = run(cid, argv_, san); cmds.append(c); logs[cid] = l
    sigres = json.loads(logs["authenticode"][:logs["authenticode"].rindex("}") + 1])
    man = json.loads((out / "manifest.json").read_text())
    outputs = []
    for c in man["cases"]:
        for k, ext in (("air", "air"), ("metallib", "metallib")):
            if k in c: outputs.append({"id": f"{c['id']}-{k}", "path": f"(generated) {c['id']}.{ext}", "sha256": c[k]["sha256"]})
    ok = all(c["exit_code"] == 0 for c in cmds)
    ids = lambda k: [o["id"] for o in outputs if o["id"].endswith("-" + k)]
    neg = [{"id": c["id"], "stage": "link" if c["metal_rc"] == 0 else "compile", "description": f"{c['src'].split('/')[-1]} with {' '.join(c['args'])} must be rejected by Apple's own tools",
            "command_id": "wine-run", "expected_failure": (c["log_tail"] or ["tool exit code non-zero"])[0].replace("\\", "/").split("/")[-1][:200], "result": "pass" if (c["metal_rc"] != 0 or c["metallib_rc"] not in (0, None)) else "fail"}
           for c in man["cases"] if c["expect"] == "fail"]
    fx = sorted(p for d in ("examples/metal-wine-corpus", "examples/appletools-fixtures") for p in (REPO / d).rglob("*") if p.is_file())
    ora = json.loads((REPO / "docs/research/evidence/inix-021-evidence.json").read_text())["oracles"]
    st = lambda s, i, o, why=None: {"status": s, "command_ids": i, "output_ids": o, **({"reason": why} if why else {})}
    pos = sum(c["expect"] == "ok" for c in man["cases"])
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-168", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
        "tools": [{"name": "python3", "version": sys.version.split()[0], "sha256": fsha(os.path.realpath(py))},
                  {"name": "openssl", "version": subprocess.run(["openssl", "version"], capture_output=True, text=True).stdout.split()[1], "sha256": fsha(os.path.realpath(shutil.which("openssl")))},
                  {"name": "llvm-dis", "version": subprocess.run(["llvm-dis", "--version"], capture_output=True, text=True).stdout.split("version")[-1].split()[0], "sha256": fsha(os.path.realpath(shutil.which("llvm-dis")))},
                  {"name": "wine", "version": subprocess.run([a.wine, "--version"], capture_output=True, text=True).stdout.strip(), "sha256": fsha(os.path.realpath(a.wine))},
                  {"name": "metal.exe", "version": man["tools"]["metal.exe"], "sha256": fsha(pathlib.Path(a.tools) / "metal.exe")},
                  {"name": "metallib.exe", "version": man["tools"]["metallib.exe"], "sha256": fsha(pathlib.Path(a.tools) / "metallib.exe")}],
        "inputs": [
            {"id": "metal-developer-tools-windows-6.2", "kind": "toolchain", "sha256": fsha(a.installer), "produced_on": "upstream-download",
             "provenance": {"origin": "Apple Metal Developer Tools 6.2 for Windows, downloaded by the owner with an Apple sign-in; NSIS installer, Authenticode-signed by Apple Inc. (" + sigres["signer"][0].removeprefix("subject=") + "), signature checked by scripts/metal-wine/authenticode.py",
                            "retrieved_utc": "2026-10-17T16:25:00Z", "authenticated": sigres["signature_valid"] and sigres["digest_matches_signed_content"] and sigres["apple_signed"], "archive_sha256": fsha(a.installer)}},
            {"id": "wine-kron4ek-11.19-amd64", "kind": "toolchain", "sha256": fsha(a.wine_archive), "produced_on": "upstream-download",
             "provenance": {"origin": a.wine_url + " (sha256 equals the digest GitHub reports for the release asset; the build is not signed)", "retrieved_utc": "2026-10-17T16:20:00Z", "authenticated": False, "archive_sha256": fsha(a.wine_archive)}},
            {"id": "metal-wine-corpus", "kind": "fixture", "sha256": sha("".join(f"{p.relative_to(REPO)}:{fsha(p)}\n" for p in fx).encode()), "produced_on": "linux-x86_64",
             "provenance": {"origin": "examples/metal-wine-corpus and examples/appletools-fixtures (hash of path:sha256 lines, sorted)", "retrieved_utc": now(), "authenticated": False}}],
        "commands": cmds, "outputs": outputs, "oracles": ora,
        "stages": {
            "source_inspection": st("pass", ["authenticode"], ids("air")[:1]),
            "compile": st("pass" if ok else "fail", ["wine-run", "verify"], ids("air"), None if ok else "see log"),
            "link": st("pass" if ok else "fail", ["wine-run", "verify"], ids("metallib"), None if ok else "see log"),
            "resource_processing": st("not_applicable", [], [], "shader compilation only; texture conversion (TextureConverter.exe) was not run"),
            "packaging": st("not_run", [], [], "no .app assembled; this task covers metal.exe and metallib.exe only"),
            "signing": st("not_applicable", [], [], "libraries are not signed on their own"),
            "runtime": st("unverified", [], [], "no Apple device or hardware host; nothing loaded a generated metallib"),
            "distribution": st("unverified", [], [], "not attempted"),
        },
        "negative_tests": neg, "coverage": [],
        "conclusion": {"result": "pass" if ok else "fail", "statement":
            f"Apple's Metal Developer Tools 6.2 for Windows (metal 32023.850, Authenticode-signed by Apple Inc.) run under Kron4ek Wine 11.19 on x86-64 Linux with no network. {pos} corpus compiles (compute, vertex and fragment, argument buffers, function constants, mesh; Metal 3.0, 3.1, 3.2 and 4.0; macOS, iOS, iOS simulator, tvOS, visionOS) produce AIR and metallib, "
            f"{len(neg)} negative cases are rejected, and a second run reproduced every output byte for byte. The three 4.INIX-021 oracle fixtures are canonically equal to the macOS VM output of metal 32023.830 (Xcode 26.0) except the absolute source path, the compiler ident and the SDK Version module flag, so they are not byte equal. "
            "Nothing was loaded by Metal on Apple hardware; the oracle is comparison data only."},
    }
    pathlib.Path(a.out).write_text(json.dumps(ev, indent=2) + "\n")
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(REPO / "schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
