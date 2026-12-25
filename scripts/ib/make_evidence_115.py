#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-115-evidence.json from the committed tree: python3 -I scripts/ib/make_evidence_115.py <out.json>
Run it on a clean checkout of the commit to be recorded (source.dirty is computed). It runs the self-test, the matrix, the graph
comparison and the compiler CLI on every fixture, and records sanitised logs by hash. Output is valid against schemas/evidence-v1.schema.json."""
import json, os, pathlib, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_evidence import HERE, REPO, ORA, sha, now, run

FX = "examples/ib-fixtures"
# fixture, output name; the macOS storyboard embeds a random UUID, so its output is not hashed
COMPILE = [("ios/BadgeView.xib", "BadgeView.nib", True), ("ios/Main.storyboard", "Main.storyboardc", True),
           ("ios/LaunchScreen.storyboard", "LaunchScreen.storyboardc", True), ("macos/MainMenu.xib", "MainMenu.nib", True),
           ("macos/Window.storyboard", "Window.storyboardc", False)]


def tree_hash(p):
    if p.is_file():
        return sha(p.read_bytes())
    return sha("".join(f"{q.relative_to(p)}:{sha(q.read_bytes())}\n" for q in sorted(p.rglob("*")) if q.is_file()).encode())


def main(out):
    rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain", "--", ".", ":!docs/research/evidence"], text=True).strip())
    py = sys.executable
    cmds, logs, outputs = [], {}, []
    with tempfile.TemporaryDirectory() as td:
        steps = [("selftest", [py, "-I", "scripts/ib/selftest.py", "-v"]), ("matrix", [py, "-I", "scripts/ib/matrix.py"]),
                 ("compare", [py, "-I", "scripts/ib/ibcompare.py"])]
        for src, name, det in COMPILE:
            steps.append(("compile-" + name, [py, "-I", "scripts/ib/xib2nib.py", f"{FX}/{src}", str(pathlib.Path(td) / name)]))
        for cid, argv in steps:
            c, l = run(cid, argv); cmds.append(c); logs[cid] = l
        for src, name, det in COMPILE:
            if det:
                outputs.append({"id": "generated-" + name, "path": "(generated) " + name, "sha256": tree_hash(pathlib.Path(td) / name)})
    ref = [{"path": p.relative_to(REPO).as_posix(), "sha256": sha(p.read_bytes())} for p in sorted(ORA.rglob("*")) if p.is_file()]
    fxhash = sha("".join(f"{p.relative_to(REPO)}:{sha(p.read_bytes())}\n" for p in sorted((REPO / FX).rglob("*")) if p.is_file()).encode())
    ok = all(c["exit_code"] == 0 for c in cmds)
    passed = lambda t: "pass" if any(t in l and l.endswith("... ok") for l in logs["selftest"].splitlines()) else "fail"
    gen_ids = [o["id"] for o in outputs if o["id"].startswith("generated-")]
    neg = [
        {"id": "neg-reader-bad-input", "stage": "resource_processing", "description": "Reader rejects empty, truncated, wrong-magic and wrong-version NIBArchive input",
         "command_id": "selftest", "expected_failure": "test_negative", "result": passed("test_negative")},
        {"id": "neg-mutated-xib", "stage": "compile", "description": "A mutated XIB or storyboard (text, constant, frame, selector, size class, event, class name, menu key) changes exactly the expected object graphs and the comparison reports the difference",
         "command_id": "selftest", "expected_failure": "test_mutated_input_changes_exactly_the_expected_graphs", "result": passed("test_mutated_input_changes_exactly_the_expected_graphs")},
        {"id": "neg-unsupported-shape", "stage": "compile", "description": "Shapes outside the observed ones (presentation segue, other size class, other button style, unknown element, priority, tvOS, wrong platform) raise instead of being guessed",
         "command_id": "selftest", "expected_failure": "test_unsupported_input_is_rejected", "result": passed("test_unsupported_input_is_rejected")},
        {"id": "neg-comparison-sensitive", "stage": "compile", "description": "Swapping two objects, dropping a value or dropping an object in a reference graph makes the comparison fail",
         "command_id": "selftest", "expected_failure": "test_compare_is_order_and_value_sensitive", "result": passed("test_compare_is_order_and_value_sensitive")},
    ]
    st = lambda s, ids, outs, why=None: {"status": s, "command_ids": ids, "output_ids": outs, **({"reason": why} if why else {})}
    ev = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-115", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
        "tools": [{"name": "python3", "version": sys.version.split()[0], "sha256": sha(pathlib.Path(os.path.realpath(sys.executable)).read_bytes())}],
        "inputs": [{"id": "ib-fixtures", "kind": "fixture", "sha256": fxhash, "produced_on": "linux-x86_64",
                    "provenance": {"origin": "examples/ib-fixtures (hash of path:sha256 lines, sorted)", "retrieved_utc": now(), "authenticated": False}}],
        "commands": cmds, "outputs": outputs,
        "oracles": [{"id": "ibtool-oracle", "role": "reference-only", "run_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/39031095398",
                     "workflow": ".github/workflows/ib-oracle.yml", "runner": "mac-vm-apple", "xcode": {"version": "26.0", "build": "17A324"},
                     "tools": [{"name": "ibtool", "version": "24127 (26.0)"}], "outputs": ref}],
        "stages": {
            "source_inspection": st("pass" if ok else "fail", ["selftest"], gen_ids),
            "compile": st("pass" if ok else "fail", ["compare"] + [c["id"] for c in cmds if c["id"].startswith("compile-")], gen_ids, None if ok else "see log"),
            "link": st("not_applicable", [], [], "ibtool --link of one compiled input copied it unchanged (linked.sha256); the Linux compiler writes the linked layout directly"),
            "resource_processing": st("pass" if ok else "fail", ["selftest", "matrix"], gen_ids),
            "packaging": st("not_run", [], [], "no .app assembled; this task covers interface resources only"),
            "signing": st("not_applicable", [], [], "resources are not signed on their own"),
            "runtime": st("unverified", [], [], "no Apple device or hardware host; nothing loaded a Linux-written nib in UIKit or AppKit"),
            "distribution": st("unverified", [], [], "not attempted"),
        },
        "negative_tests": neg, "coverage": [],
        "conclusion": {"result": "partial", "statement":
            "The Linux compilers (scripts/ib/xib2nib.py, macnib.py) produce object graphs equal to ibtool 24127 (Xcode 26.0) for 12 of the 13 reference files: "
            "the iOS XIB, all iOS storyboard nibs (navigation controller with embedded table controller, table view with a nested prototype-cell archive, show segue, "
            "touch-up and bar button actions, height-class variations with trait storage, safe-area guides, button configuration, launch screen), the macOS main menu nib, "
            "the Window storyboard controller nib and the three Info.plist files. The Window storyboard view nib differs in exactly two NSFrame strings because ibtool "
            "solves Auto Layout for hand-written frames and Linux has no font metrics. tvOS has no reference output. The equality holds only for the fixture shapes; "
            "other shapes raise. Nothing was loaded on a device, so UIKit and AppKit acceptance of a Linux-written nib is unverified."},
    }
    pathlib.Path(out).write_text(json.dumps(ev, indent=2) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
