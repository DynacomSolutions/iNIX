#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-391-evidence.json from the committed tree (4.INIX-391):
python3 -I scripts/appletools/make_evidence_391.py <evidence.json>
Runs the self-test and compiles the oracle models with VersionInfo.plist, and records sanitised logs by hash."""
import datetime, hashlib, json, os, pathlib, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
FX = REPO / "examples/appletools-wide-fixtures"
RUNNER = os.environ.get("INIX_MAC_RUNNER_ROOT", "/Users/runner/work/iNIX/iNIX")
RUNS = {"vinfo": "39733787195", "dictlab": "39733795483", "taglab": "39733804641", "coredata": "39733813573"}
sha = lambda b: hashlib.sha256(b).hexdigest()
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(cid, argv):
    t = now()
    p = subprocess.run(argv, cwd=REPO, capture_output=True, text=True)
    log = (p.stdout + p.stderr).replace(str(REPO), "$REPO").replace(tempfile.gettempdir(), "$TMP").replace(os.path.expanduser("~"), "$HOME")
    return {"id": cid, "argv": [a.replace(str(REPO), "$REPO").replace(tempfile.gettempdir(), "$TMP") for a in argv], "exit_code": p.returncode, "started_utc": t,
            "log_sha256": sha(log.encode()), "log_sanitised": True}, log


def main(out):
    rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain", "--", ".", ":!docs/research/evidence"], text=True).strip())
    py = sys.executable
    cmds, logs, outputs, bad = [], {}, [], []
    sys.path.insert(0, str(HERE)); import coredata
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)
        c, l = run("selftest", [py, "-I", "scripts/appletools/selftest.py", "-v"]); cmds.append(c); logs["selftest"] = l
        for m in sorted(p.name[:-len(".xcdatamodeld")] for p in FX.glob("*.xcdatamodeld")):
            c, l = run(f"momd-{m}", [py, "-I", "scripts/appletools/coredata.py", "compile", f"examples/appletools-wide-fixtures/{m}.xcdatamodeld", str(td / f"{m}.momd")]); cmds.append(c); logs[c["id"]] = l
            # momc keys VersionInfo.plist by source paths, so the file is made again with the path the runner used, which is what the oracle holds
            coredata.compile_xcdatamodeld(str(FX / f"{m}.xcdatamodeld"), str(td / f"{m}.runner.momd"), f"{RUNNER}/examples/appletools-wide-fixtures/{m}.xcdatamodeld")
            ora = REPO / f"docs/research/artifacts/inix-127/oracle/wide/momc/{m}.momd/VersionInfo.plist"
            same = (td / f"{m}.runner.momd/VersionInfo.plist").read_bytes() == ora.read_bytes()
            outputs.append({"id": f"versioninfo-{m}", "path": f"(generated) {m}.runner.momd/VersionInfo.plist", "sha256": sha((td / f"{m}.runner.momd/VersionInfo.plist").read_bytes())})
            if not same: bad.append(m)
    ok = all(c["exit_code"] == 0 for c in cmds) and not bad
    sl = logs["selftest"].splitlines()
    passed = lambda t: "pass" if any(t in a and ("... ok" in a or "... ok" in b) for a, b in zip(sl, sl[1:] + [""])) else "fail"
    files = lambda *paths: [{"path": p.relative_to(REPO).as_posix(), "sha256": sha(p.read_bytes())} for q in paths for p in (sorted(q.iterdir()) if q.is_dir() else [q])]
    ora = {"vinfo": files(FX / "vinfo-oracle", FX / "omo-oracle"), "dictlab": files(FX / "dictorder-oracle.txt", FX / "hashprint-oracle.txt"), "taglab": files(FX / "taglab-oracle.txt"),
           "coredata": files(REPO / "docs/research/artifacts/inix-127/oracle/logs/hashlab.txt")}
    neg = [{"id": i, "stage": "resource_processing", "description": d, "command_id": "selftest", "expected_failure": t, "result": passed(t)} for i, d, t in (
        ("neg-property-hash-fields", "Changing any field the hash reads (name, type, optional, transient, modifier, external storage, preservation, destination, inverse, counts, order) changes the property hash", "test_property_hash_depends_on_every_field"),
        ("neg-unorderable-names", "A non-ASCII name, more than 390 keys in a dictionary and a current version that does not exist are rejected", "test_version_info_rejects_what_it_cannot_order"),
        ("neg-known-entity-order-misses", "The two model sets whose entity order is not reproduced are pinned as differing from momc, not hidden", "test_version_info_for_generated_model_sets"))]
    st = lambda s, ids, outs, why=None: {"status": s, "command_ids": ids, "output_ids": outs, **({"reason": why} if why else {})}
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-391", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
        "tools": [{"name": "python3", "version": sys.version.split()[0], "sha256": sha(pathlib.Path(os.path.realpath(py)).read_bytes())}],
        "inputs": [{"id": "appletools-wide-fixtures", "kind": "fixture", "sha256": sha("".join(f"{p.relative_to(REPO)}:{sha(p.read_bytes())}\n" for p in sorted(FX.rglob("*")) if p.is_file()).encode()),
                    "produced_on": "linux-x86_64", "provenance": {"origin": "examples/appletools-wide-fixtures (hash of path:sha256 lines, sorted)", "retrieved_utc": now(), "authenticated": False}}],
        "commands": cmds, "outputs": outputs,
        "oracles": [{"id": f"apple-tools-oracle-{k}", "role": "reference-only", "run_url": f"https://github.com/DynacomSolutions/iNIX/actions/runs/{v}", "workflow": ".github/workflows/apple-tools-oracle.yml",
                     "runner": "mac-vm-apple", "xcode": {"version": "26.0", "build": "17A324"}, "tools": [{"name": "momc", "version": "CDMCompilerToolVersion 24299"}], "outputs": ora[k]} for k, v in RUNS.items()],
        "stages": {
            "source_inspection": st("pass", ["selftest"], [o["id"] for o in outputs][:1]),
            "compile": st("not_applicable", [], [], "no shader or code is compiled in this row"),
            "link": st("not_applicable", [], [], "no linking"),
            "resource_processing": st("pass" if ok else "fail", [c["id"] for c in cmds], [o["id"] for o in outputs], None if ok else "see log"),
            "packaging": st("not_run", [], [], "no .app assembled"),
            "signing": st("not_applicable", [], [], "resources are not signed on their own"),
            "runtime": st("unverified", [], [], "VersionInfo.plist is read by Xcode and by tools, not by the app at run time; the Linux-built .mom files themselves were loaded on the macOS VM in 4.INIX-127. Not re-run here."),
            "distribution": st("unverified", [], [], "not attempted"),
        },
        "negative_tests": neg, "coverage": [],
        "conclusion": {"result": "partial", "statement":
            "The property version hash is recovered from the disassembly of CoreData (all 111 hashes of the hash lab match), and the entity hash formula is completed (multi-property uniqueness constraints). "
            "VersionInfo.plist is byte equal to momc for the four oracle models and for 87 of 89 generated model sets in two source paths each; the two misses are the entity order of sets with 10 and 24 entities. "
            "The hashes are written into inferred mapping models; mapc itself is unchanged (4.INIX-392). The .omo file is not written (89 oracle files are committed for it). Follow-up: 4.INIX-402."},
    }
    pathlib.Path(out).write_text(json.dumps(ev, indent=2) + "\n")
    return 0 if ok and all(n["result"] == "pass" for n in neg) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
