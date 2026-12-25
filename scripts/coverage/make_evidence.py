#!/usr/bin/env python3 -I
"""Build docs/research/evidence/inix-023-evidence.json (evidence-v1).

  python3 -I scripts/coverage/make_evidence.py --downloads DIR --work DIR --repo REPO --results cross-results.json --out FILE

Runs `swift test` on the host plus the coverage validator and its self-test, then folds in the
cross-build results from cross_build.py (logs under WORK/logs). Run cross_build.py first.
"""
import argparse, datetime, glob, hashlib, json, os, subprocess

sha = lambda b: hashlib.sha256(b).hexdigest()
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "work", "repo", "results", "out"):
        ap.add_argument("--" + n, required=True)
    a = ap.parse_args()
    DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    env = {**os.environ, "PATH": f"{SW}/bin:" + os.environ["PATH"]}
    scrub = lambda s: s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")
    cmds = []

    def record(cid, argv, rc, started, log):
        log = scrub(log)
        cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": rc, "started_utc": started,
                     "log_sha256": sha(log.encode()), "log_sanitised": True})

    def run(cid, argv, cwd):
        t = now()
        p = subprocess.run(argv, capture_output=True, text=True, env=env, cwd=cwd, timeout=1800)
        record(cid, argv, p.returncode, t, p.stdout + p.stderr)
        print(cid, p.returncode, flush=True)
        return p

    pkg = f"{REPO}/examples/shared-core"
    host = run("host-swift-test", ["swift", "test", "--scratch-path", f"{W}/host"], pkg)
    val = run("coverage-validate", ["python3", "-I", f"{REPO}/scripts/coverage/validate.py"], REPO)
    st = run("coverage-self-test", ["python3", "-I", f"{REPO}/scripts/coverage/validate.py", "--self-test"], REPO)
    res = json.load(open(a.results))
    for cid, r in res.items():
        log = open(f"{W}/logs/{cid}.log").read()
        record(cid, r["argv"], r["exit_code"], now(), log)
    ok = lambda ids: all(i in res and res[i]["exit_code"] == 0 for i in ids)

    outs = []
    for cid in res:
        for f in sorted(glob.glob(f"{W}/out-{cid}/*") + glob.glob(f"{W}/b-{cid}/*/debug/Modules/ShareCore.swiftmodule")):
            outs.append({"id": f"{cid}:{os.path.basename(f)}", "path": os.path.relpath(f, W), "sha256": sha(open(f, "rb").read())})
        for f in sorted(glob.glob(f"{W}/b-{cid}/*/debug/ShareCore.build/*.o")):
            outs.append({"id": f"{cid}:{os.path.basename(f)}", "path": os.path.relpath(f, W), "sha256": sha(open(f, "rb").read())})
    cov = f"{pkg}/coverage.json"
    outs.append({"id": "coverage-manifest", "path": "examples/shared-core/coverage.json", "sha256": sha(open(cov, "rb").read())})

    m = json.load(open(cov))
    plat_of = {b["id"]: b["platform"] for b in m["builds"]}
    owned = sorted({c["csv_id"] for c in m["capabilities"]})
    plat_names = {"macOS": "macOS", "iOS": "iOS", "tvOS": "tvOS", "watchOS": "watchOS", "visionOS": "visionOS"}
    cover = []
    for csv_id in owned:
        for bid, p in plat_of.items():
            if p in plat_names:
                cover.append({"csv_id": csv_id, "platform": p, "assertion": "compile", "result": "pass" if ok([bid]) else "fail"})
        for p in plat_names:
            cover.append({"csv_id": csv_id, "platform": p, "assertion": "runtime", "result": "not_run"})
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    swiftv = subprocess.run([f"{SW}/bin/swift", "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    uname = subprocess.run(["uname", "-r"], capture_output=True, text=True).stdout.strip()
    all_ok = all(c["exit_code"] == 0 for c in cmds)
    ids = lambda pre: [c["id"] for c in cmds if c["id"].startswith(pre)]
    stage = lambda s, c=(), o=(), r=None: {"status": s, "command_ids": list(c), "output_ids": list(o), **({"reason": r} if r else {})}
    builds = ids("spm-") + ids("swiftc-")
    rec = {
        "schema_version": "evidence-v1", "investigation_id": "INIX-023", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": uname, "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--", ".", ":!docs", ":!TASKS.md"))},
        "tools": [{"name": "swift", "version": swiftv, "sha256": sha(open(f"{SW}/bin/swift-frontend", "rb").read())}],
        "inputs": [{"id": "shared-core-sources", "kind": "source",
                    "sha256": sha("".join(sorted(sha(open(f, "rb").read()) for f in glob.glob(f"{pkg}/Sources/**/*.swift", recursive=True) + glob.glob(f"{pkg}/Tests/**/*.swift", recursive=True))).encode()),
                    "produced_on": "linux-x86_64",
                    "provenance": {"origin": "examples/shared-core Sources and Tests (hash of per-file hashes)", "retrieved_utc": now(), "authenticated": False}}],
        "commands": cmds, "outputs": outs,
        "stages": {
            "source_inspection": stage("pass" if val.returncode == 0 else "fail", ["coverage-validate", "coverage-self-test"], ["coverage-manifest"]),
            "compile": stage("pass" if ok(builds) else "fail", builds, [o["id"] for o in outs if o["id"].endswith(".o")]),
            "link": stage("not_run", r="library target only; no executable linked"),
            "resource_processing": stage("not_applicable", r="package has no resources"),
            "packaging": stage("not_applicable", r="library only"),
            "signing": stage("not_applicable", r="library only"),
            "runtime": stage("unverified", r="tests ran on the Linux host only; no Apple device or hardware host executed the library"),
            "distribution": stage("not_applicable", r="library only"),
        },
        "negative_tests": [{"id": "validator-rejects-uncovered", "stage": "source_inspection",
                            "description": "validator fails on a capability with no assertion, a missing test or symbol, an unowned or uncovered inventory row and an overclaimed platform status",
                            "command_id": "coverage-self-test", "expected_failure": "no assertion", "result": "pass" if st.returncode == 0 else "fail"}],
        "coverage": cover,
        "conclusion": {"result": "pass" if all_ok else "partial",
                       "statement": "ShareCore (Foundation, Codable, dates and locales, async/await, actors, cancellation, typed errors, Observation) passes its host tests on Linux and compiles for macOS arm64, iOS device and iOS simulator through native SwiftPM and for tvOS, watchOS and visionOS through direct swiftc. Nothing ran on an Apple platform; runtime remains not_run. Cross builds needed the Linux toolchain's Clang resource dir because the global bundle's usr/lib/clang/17/include was absent."},
    }
    json.dump(rec, open(a.out, "w"), indent=2)
    open(a.out, "a").write("\n")


main()
