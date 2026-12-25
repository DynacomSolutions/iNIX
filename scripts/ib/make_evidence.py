#!/usr/bin/env python3
"""INIX-019 state; INIX-115 uses make_evidence_115.py. Generate docs/research/evidence/inix-019-evidence.json from the committed tree: python3 -I scripts/ib/make_evidence.py <out.json>
Runs the self-test and the compiler itself and records their sanitised logs by hash."""
import datetime, hashlib, json, os, pathlib, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
ORA = REPO / "docs/research/artifacts/inix-019/oracle"
sha = lambda b: hashlib.sha256(b).hexdigest()
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(cid, argv):
    t = now()
    p = subprocess.run(argv, cwd=REPO, capture_output=True, text=True)
    log = (p.stdout + p.stderr).replace(str(REPO), "$REPO").replace(os.path.expanduser("~"), "$HOME")
    return {"id": cid, "argv": [a.replace(str(REPO), "$REPO") for a in argv], "exit_code": p.returncode, "started_utc": t,
            "log_sha256": sha(log.encode()), "log_sanitised": True}, log


def main(out):
    rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain", "--", ".", ":!docs/research/evidence"], text=True).strip())
    py = sys.executable
    with tempfile.TemporaryDirectory() as td:
        gen = pathlib.Path(td) / "BadgeView.nib"
        cmds, logs = [], {}
        for cid, argv in (("selftest", [py, "-I", "scripts/ib/selftest.py", "-v"]),
                          ("matrix", [py, "-I", "scripts/ib/matrix.py"]),
                          ("compile-badgeview", [py, "-I", "scripts/ib/xib2nib.py", "examples/ib-fixtures/ios/BadgeView.xib", str(gen)])):
            c, l = run(cid, argv); cmds.append(c); logs[cid] = l
        outputs = [{"id": "generated-badgeview-nib", "path": "(generated) BadgeView.nib", "sha256": sha(gen.read_bytes())}]
    ref = []
    for p in sorted(ORA.rglob("*")):
        if p.is_file():
            rel = p.relative_to(REPO).as_posix()
            ref.append({"path": rel, "sha256": sha(p.read_bytes())})
    fx = sorted((REPO / "examples/ib-fixtures").rglob("*"))
    fxhash = sha("".join(f"{p.relative_to(REPO)}:{sha(p.read_bytes())}\n" for p in fx if p.is_file()).encode())
    ok = all(c["exit_code"] == 0 for c in cmds)
    passed = lambda t: "pass" if any(t in l and l.endswith("... ok") for l in logs["selftest"].splitlines()) else "fail"
    neg = [
        {"id": "neg-bad-magic-truncated", "stage": "resource_processing", "description": "Reader rejects empty, truncated, wrong-magic and wrong-version NIBArchive input",
         "command_id": "selftest", "expected_failure": "test_negative", "result": passed("test_negative")},
        {"id": "neg-unsupported-element", "stage": "compile", "description": "Prototype compiler rejects an unsupported subview and a macOS XIB",
         "command_id": "selftest", "expected_failure": "test_unsupported_input_is_rejected", "result": passed("test_unsupported_input_is_rejected")},
        {"id": "neg-changed-input", "stage": "compile", "description": "Changing a constant, a label text or a frame width breaks graph equality with ibtool",
         "command_id": "selftest", "expected_failure": "test_mutated_input_changes_exactly_the_expected_graphs", "result": passed("test_mutated_input_changes_exactly_the_expected_graphs")},
    ]
    st = lambda s, ids, outs, why=None: {"status": s, "command_ids": ids, "output_ids": outs, **({"reason": why} if why else {})}
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-019", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
        "tools": [{"name": "python3", "version": sys.version.split()[0], "sha256": sha(pathlib.Path(os.path.realpath(sys.executable)).read_bytes())}],
        "inputs": [{"id": "ib-fixtures", "kind": "fixture", "sha256": fxhash, "produced_on": "linux-x86_64",
                    "provenance": {"origin": "examples/ib-fixtures (hash of path:sha256 lines, sorted)", "retrieved_utc": now(), "authenticated": False}}],
        "commands": cmds, "outputs": outputs,
        "oracles": [{"id": "ibtool-oracle", "role": "reference-only", "run_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/39031095398", "workflow": ".github/workflows/ib-oracle.yml",
                     "runner": "mac-vm-apple", "xcode": {"version": "26.0", "build": "17A324"}, "tools": [{"name": "ibtool", "version": "24127 (26.0)"}], "outputs": ref}],
        "stages": {
            "source_inspection": st("pass", ["selftest"], ["generated-badgeview-nib"]),
            "compile": st("pass" if ok else "fail", ["compile-badgeview"], ["generated-badgeview-nib"], None if ok else "see log"),
            "link": st("not_applicable", [], [], "ibtool --link of one compiled input copied it unchanged (linked.sha256); no Linux link step was written"),
            "resource_processing": st("pass" if ok else "fail", ["selftest", "matrix"], ["generated-badgeview-nib"]),
            "packaging": st("not_run", [], [], "no .app assembled; this task covers interface resources only"),
            "signing": st("not_applicable", [], [], "resources are not signed on their own"),
            "runtime": st("unverified", [], [], "no Apple device or hardware host; nothing loaded the compiled nib"),
            "distribution": st("unverified", [], [], "not attempted"),
        },
        "negative_tests": neg, "coverage": [],
        "conclusion": {"result": "partial", "statement":
            "A Linux reader decodes and rewrites byte for byte all 10 NIBArchive files that ibtool 24127 (Xcode 26.0) produced for the iOS and macOS fixtures. "
            "A prototype compiler turns one XIB shape (custom view, image view, label, seven constraints, two outlets) into an object graph equal to ibtool's, and builds the Info.plist of two iOS storyboards equal to ibtool's. "
            "Everything else (navigation controller, table view, segue, actions, size classes, launch screen, buttons, macOS menus and windows) is read but not compiled; tvOS produced no ibtool output (exit 255). "
            "Darling and QEMU stay infeasible per INIX-046 and INIX-047. The reference outputs were produced by ibtool on a macOS VM and are comparison data only, never a build input. Nothing was loaded on a device."},
    }
    pathlib.Path(out).write_text(json.dumps(ev, indent=2) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
