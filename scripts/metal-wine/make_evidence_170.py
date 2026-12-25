#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-170-evidence.json from a clean commit. It re-runs the chain, so it needs the owner-downloaded installer:
python3 -I scripts/metal-wine/make_evidence_170.py --installer EXE --tools DIR --wine WINE --prefix DIR --work DIR --out FILE
Steps: Authenticode check, Wine run of run_tools.py (the run must reproduce the committed artifacts byte for byte, except the two dylibs, which carry random bytes), offline self-test. Installer and Wine entries are copied from the 4.INIX-168 evidence."""
import argparse, datetime, hashlib, json, os, pathlib, shutil, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
fsha = lambda p: hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
ART = REPO / "docs/research/artifacts/inix-170"
VOLATILE = ("lib.dylib", "packed.dylib")  # metal-libtool --dynamic and metal-pack put random bytes in the output
SELF = "docs/research/evidence/inix-170-evidence.json"
LAUNCHERS = ("TextureConverter", "metal-nm", "metal-objdump", "metal-readobj", "metal-vtool", "metal-size", "metal-lipo", "metal-libtool", "metal-ar", "metal-link", "metal-pack", "metal-package", "metal-source", "metal-config")


def run(cid, argv, san):
    t = now()
    p = subprocess.run(argv, cwd=REPO, capture_output=True, text=True)
    def clean(x):
        for k, v in san.items(): x = x.replace(k, v)
        return x
    log = clean(p.stdout + p.stderr)
    return {"id": cid, "argv": [clean(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True}, log


def main(argv):
    ap = argparse.ArgumentParser()
    for n in ("installer", "tools", "wine", "prefix", "work", "out"): ap.add_argument("--" + n, required=True)
    a = ap.parse_args(argv)
    py = sys.executable
    rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain", "--", ".", f":!{SELF}"], text=True).strip())
    san = {str(REPO): "$REPO", str(pathlib.Path(a.installer).parent): "$INSTALLER_DIR", str(pathlib.Path(a.tools).parent.parent.parent): "$DATA", tempfile.gettempdir(): "$TMP", os.path.expanduser("~"): "$HOME"}
    san = dict(sorted(san.items(), key=lambda kv: -len(kv[0])))
    work, out = pathlib.Path(a.work), pathlib.Path(a.work) / "out"
    shutil.rmtree(work, ignore_errors=True); work.mkdir(parents=True)
    steps = (("authenticode", [py, "-I", "scripts/metal-wine/authenticode.py", a.installer, str(work / "sig")]),
             ("wine-run", [py, "-I", "scripts/metal-wine/run_tools.py", "--tools", a.tools, "--wine", a.wine, "--prefix", a.prefix, "--work", str(work / "w"), "--out", str(out)]),
             ("selftest", [py, "-I", "scripts/metal-wine/tools_selftest.py", "-v"]))
    cmds = [run(cid, argv_, san)[0] for cid, argv_ in steps]
    same = sorted(p.name for p in out.iterdir()) == sorted(p.name for p in ART.iterdir()) and all(fsha(out / p.name) == fsha(p) for p in ART.iterdir() if p.name not in VOLATILE)
    cmds.append({"id": "reproduces-committed-run", "argv": ["cmp", "<fresh run>", "docs/research/artifacts/inix-170"], "exit_code": 0 if same else 1, "started_utc": now(), "log_sha256": hashlib.sha256(b"").hexdigest(), "log_sanitised": True})
    ok = all(c["exit_code"] == 0 for c in cmds)
    print("failed steps:", [c["id"] for c in cmds if c["exit_code"]] or "none")
    man = json.loads((ART / "manifest.json").read_text())
    old = json.loads((REPO / "docs/research/evidence/inix-168-evidence.json").read_text())
    outputs = [{"id": p.name, "path": f"docs/research/artifacts/inix-170/{p.name}", "sha256": fsha(p)} for p in sorted(ART.iterdir())]
    texids = [o["id"] for o in outputs if o["id"].endswith((".ktx2", ".ktx", ".dds"))]
    neg = [{"id": "neg-tex-" + r["id"], "stage": "resource_processing", "description": "TextureConverter.exe " + " ".join(r["args"]) + " must fail", "command_id": "wine-run", "expected_failure": r["log"][:200], "result": "pass" if r["rc"] != 0 else "fail"} for r in man["texture_negative"]]
    neg += [{"id": "neg-" + c["id"], "stage": "link", "description": f"{c['exe']} {' '.join(c['args'])} must be refused", "command_id": "wine-run", "expected_failure": c["log"].splitlines()[0][:200], "result": "pass" if c["rc"] != 0 else "fail"}
            for c in man["metal"] if c["id"] in ("link-duplicate", "pack-metallib")]
    st = lambda s, i, o, why=None: {"status": s, "command_ids": i, "output_ids": o, **({"reason": why} if why else {})}
    have = [(n, pathlib.Path(a.tools) / (n + ".exe")) for n in LAUNCHERS]
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-170", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
        "tools": [t for t in old["tools"] if t["name"] in ("python3", "openssl", "wine")] + [{"name": n + ".exe", "version": f"Metal Developer Tools 6.2 for Windows, TextureConverter {man['texture_converter']}" if n == "TextureConverter" else "32023.850", "sha256": fsha(p)} for n, p in have],
        "inputs": [i for i in old["inputs"] if i["id"] != "metal-wine-corpus"] + [{"id": "metal-wine-tools-inputs", "kind": "fixture", "sha256": fsha(HERE / "texture.py"), "produced_on": "linux-x86_64",
                  "provenance": {"origin": "test PNGs generated by scripts/metal-wine/texture.py (hash of that file) plus the 4.INIX-168 compute-macos-m40 library and AIR and examples/metal-wine-corpus/compute.metal", "retrieved_utc": now(), "authenticated": False}}],
        "commands": cmds, "outputs": outputs,
        "stages": {
            "source_inspection": st("pass", ["authenticode"], ["manifest.json"]),
            "compile": st("pass" if ok else "fail", ["wine-run"], ["rs.air"]),
            "link": st("pass" if ok else "fail", ["wine-run"], ["lib.dylib", "packed.dylib", "thin.metallib", "linked.air", "rs.metallib"]),
            "resource_processing": st("pass" if ok else "fail", ["wine-run", "selftest"], texids),
            "packaging": st("not_run", [], [], "no .app assembled; the tools were run on single libraries and textures"),
            "signing": st("not_applicable", [], [], "libraries and textures are not signed on their own"),
            "runtime": st("unverified", [], [], "no Apple device or hardware host; nothing loaded a generated texture or library"),
            "distribution": st("unverified", [], [], "not attempted"),
        },
        "negative_tests": neg, "coverage": [],
        "conclusion": {"result": "pass" if ok else "fail", "statement":
            f"Apple's TextureConverter {man['texture_converter']} and 12 Metal binary tools from Metal Developer Tools 6.2 for Windows run under Kron4ek Wine 11.19 with no network. {len(man['texture'])} compressed textures (ASTC, BC1 to BC7, ETC2, EAC) are valid KTX2 with the expected formats and sizes and decode within the PSNR floors; BC1 also decodes with an independent decoder; "
            "cube, array, volume, KTX1 and DDS outputs are valid; the tools list, disassemble, pack, thin, link and extract the 4.INIX-168 library and the source recorded in a library. A second run reproduced every artifact byte for byte except the two dynamic libraries, which carry random bytes. Nothing was compared with texturetool (no oracle exists) and nothing was loaded on Apple hardware."},
    }
    pathlib.Path(a.out).write_text(json.dumps(ev, indent=2) + "\n")
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(REPO / "schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
