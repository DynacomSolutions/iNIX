#!/usr/bin/env python3
"""13.INIX-933: CI runs only the jobs the changed files need. Offline, stdlib only (python3 -I scripts/ci/selftest_select_changed933.py).

Checks, on the real repository and on small fixed cases:
  1. `run.py plan`: a change that reaches no cell starts no test shard; a runner or workflow change starts everything; a Go or texture file starts its own jobs; --all is a full run;
     the shards of a plan are exactly the shards that hold a cell `run.py run --changed` would run (so no shard is skipped that would have run a cell).
  2. `run.py gate`: a selected job that failed, was cancelled, was skipped or is missing fails the gate; a job that ran without being selected fails it; no selection passes.
  3. The path lists (Go, texture) cover the files the Go tests and the texture oracle read, found in the code, so a new input cannot be left out without this test failing.
  4. ci.yml wiring: dynamic matrices, a gate that calls `run.py gate` and needs every job, the release run calls CI with full: true.
  5. Every workflow that runs on a pull request cancels a superseded run of the same pull request and never cancels a run on main; no schedule trigger; push only on main.
  The self-tests of .github/scripts/ci_base.py and scripts/ci/consumer-setup-scope.py have their own cells (ci-base933-selftest, ci-consumer-setup-scope858-selftest).
"""
import json, os, re, subprocess, sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "scripts/runner"))
import run as R  # noqa: E402

cells = R.load_manifest(os.path.join(REPO, "scripts/runner/manifest.json"))
offline = [c for c in cells if c["kind"] == "offline"]
tw, rs = R.load_toolchain(R.WEIGHTS)
weights, preload = R.load_weights(R.WEIGHTS), R.load_preload(R.WEIGHTS)
N = R.workflow_shards(R.WORKFLOW)[1]
EVERY = list(range(1, N + 1))
plan = lambda changed, **kw: R.ci_plan(cells, changed, N, weights, preload, tw, rs, **kw)
NOTE = "docs" + "/zz-933-note.md"  # built, not spelled: a path in this file would join the footprint of every cell that reads this file
read = lambda p: open(os.path.join(REPO, p), encoding="utf-8").read()

# 1. plan ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
full = plan(None)
assert full["full"] and full["shards"] == EVERY and full["xcodes"] == list(R.TEXTURE_XCODES) and full["legs"] == full["bundle_legs"] and full["legs"], full
assert full["go"] and full["swb"] and full["shardcheck"]
assert not full["packed"]
docs = plan([NOTE, NOTE.replace(".md", "-b.md")], bundles_all=True)
assert docs["shards"] == [] and docs["legs"] == [] and docs["xcodes"] == [] and docs["bundle_legs"] == [] and not docs["go"], ("a notes-only change starts nothing, not even the bundles", docs)
board = plan(["TASKS.md", NOTE], bundles_all=True)
assert board["shards"] == [] and board["bundle_legs"] == [], board
for f in ("scripts/runner/run.py", ".github/workflows/ci.yml", "scripts/ci/xcode-inputs.sh", "scripts/sdk/sdkextract.py"):
    p = plan([f])
    assert p["shards"] == EVERY or f.startswith("scripts/ci/") or f.startswith("scripts/sdk/"), (f, p["shards"])
    assert p["legs"] == full["legs"], (f, "a shared input starts every toolchain leg")
r = plan(["scripts/runner/run.py"])
assert r["shards"] == EVERY and r["shardcheck"] and r["go"], "the runner: every shard, with the shard check and the Go step (the Go tests run the runner)"
one = plan(["scripts/ci/selftest_select_changed933.py"])
assert one["shards"] and one["shards"] != EVERY and one["legs"] == [] and one["xcodes"] == [] and not one["go"], ("a self-test of scripts/ci starts only the shards of the cells that name it, not every shard", one)
g = plan(["internal/stage.go"])
assert g["go"] and 1 in g["shards"] and g["xcodes"] == [], g
assert plan(["scripts/xcodeproj-ingest/swb_specs.json"])["swb"]
def oracle_sample(task, leg):
    """A sample changed file of an oracle folder. Only the name is used: the path is built in parts so the consumer sparse scan (selftest_consumer_sparse909) does not read it as a folder a consumer lane needs."""
    return "/".join(["docs", "research", "artifacts", "inix-" + task, leg, "lab-gamma", "a.ktx2"])
t = plan(["scripts/texture-native/tc27.cpp"])
assert t["xcodes"] == ["27", "26", "27.1"]
assert plan([oracle_sample("584", "oracle-xcode26")])["xcodes"] == ["26"], "the Xcode 26 oracle starts the Xcode 26 part only"
assert plan([oracle_sample("545", "oracle-xcode27")])["xcodes"] == ["27", "27.1"], "the Xcode 27 oracle starts 27 and 27.1"
assert plan(["scripts/texture-native/cases26.json"])["xcodes"] == ["26"]
assert plan([NOTE])["shards"] == [], "a note no cell cites starts no test shard"
b = plan(["scripts/darwinuser/imgcmp.py"], bundles_all=True)
assert b["bundle_legs"] == full["legs"] and set(b["legs"]) < set(full["legs"]), "on main the bundles of every leg are made sure of, the legs run only the selected ones"
assert plan(["scripts/darwinuser/imgcmp.py"])["bundle_legs"] == plan(["scripts/darwinuser/imgcmp.py"])["legs"], "a pull request builds the bundles of its legs only"
# the shards of a plan are the shards that hold a selected cell: compare with what a shard job (`run --shard K/N --changed`) would run
mine = R.shard_cells([c["id"] for c in offline], N, weights, preload)
for files in (["scripts/darwinuser/imgcmp.py"], ["scripts/ci/selftest_retry911.py"], ["scripts/assets/watchcar.py"], ["docs/research/no-such-note.md"], [NOTE], ["examples/texture-lab/cases-gamma.txt"], ["scripts/ci/oras-replica.sh", "TASKS.md"]):
    picked, _ = R.select_cells(offline, files, always=False)
    hit = {c["id"] for c in picked}
    checks = R.test_checks(files)
    want = [k for k, ids in enumerate(mine, 1) if hit.intersection(ids) or (k == 1 and any(checks))]
    p = plan(files)
    if p["packed"]:
        expected = {c["id"] for c in R.select_cells(offline, files)[0]}
        expected.intersection_update(i for k in want for i in mine[k - 1])
        assert R.test_shard_plan(offline, picked, N, weights, preload, checks) == ([1], expected), files
    assert p["shards"] == ([1] if p["packed"] else want), (files, p, want)

parity = "ci-mac-parity-regression-selftest"
parity_shard = next(k + 1 for k, ids in enumerate(mine) if parity in ids)
for path in ("evidence/mac-parity/xcode26.json", "evidence/mac-parity/xcode27.sha256",
             "examples/consumer-ci/c/selftest.c"):
    selected, _ = R.select_cells(offline, [path], always=False)
    assert len(selected) < len(offline) and parity in {c["id"] for c in selected}, path
    p = plan([path])
    assert (1 if p["packed"] else parity_shard) in p["shards"], path

# Packing preserves exactly the cells of the original jobs, including the runner self-test when its shard ran.
sample = [{"id": name} for name in ("a", "b", "runner-selftest", "z")]
sample_weights = {"a": 3000, "b": 2000, "runner-selftest": 1000, "z": 9000}
sparse = sample[:2]
assert R.test_shard_plan(sample, sparse, 2, sample_weights, {}, (False, False, False)) == ([2], set())
assert R.test_shard_plan(sample, sparse, 2, sample_weights, {}, (True, False, False)) == ([1], {"a", "b", "runner-selftest"})
assert R.test_shard_plan(sample, sparse, 2, sample_weights, {1: 2400000}, (True, False, False)) == ([1, 2], set())
assert R.test_shard_plan(sample, sample, 2, sample_weights, {}, (False, False, False)) == ([1, 2], set())

# 2. gate ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
P = {"shards": [1, 3], "legs": ["ios 1/3"], "bundle_legs": ["ios 1/3", "tvos 1/2"], "xcodes": ["26"]}
OK = {"changes": "success", "test": "success", "inputs": "success", "toolchain": "success", "texture-oracle": "success"}
none = {"shards": [], "legs": [], "bundle_legs": [], "xcodes": []}
NONE = {"changes": "success", "test": "skipped", "inputs": "skipped", "toolchain": "skipped", "texture-oracle": "skipped"}
gate = lambda plan_, **res: R.gate_verdict(plan_, dict(OK if plan_ is P else NONE, **res))[0]
assert gate(P) and gate(none), "everything selected succeeded; nothing selected passes"
for job in OK:
    for bad in ("failure", "cancelled", "skipped"):
        assert not gate(P, **{job: bad}), (job, bad, "a selected job that did not succeed fails the gate")
    assert not R.gate_verdict(P, {k: v for k, v in OK.items() if k != job})[0], (job, "a missing result fails the gate")
for job in ("test", "inputs", "toolchain", "texture-oracle"):
    for bad in ("failure", "cancelled", "success"):
        assert not gate(none, **{job: bad}), (job, bad, "a job that ran when nothing selected it fails the gate")
assert not gate(none, changes="failure") and not gate(none, changes="skipped") and not gate(none, changes="cancelled"), "a failed or skipped plan job fails the gate"
assert not R.gate_verdict({"shards": [1]}, OK)[0] and not R.gate_verdict({}, NONE)[0], "a plan that did not parse selects nothing and so passes nothing"
assert not R.gate_verdict(dict(P, legs=["ios 1/3"], bundle_legs=[]), dict(OK, inputs="skipped"))[0], "a leg without its bundle job fails"
cli = subprocess.run([sys.executable, "-I", os.path.join(REPO, "scripts/runner/run.py"), "gate", "--shards", "[1]", "--legs", "[]", "--bundle-legs", "[]", "--xcodes", "[]",
                      "--result", "changes=success", "--result", "test=failure", "--result", "inputs=skipped", "--result", "toolchain=skipped", "--result", "texture-oracle=skipped"], capture_output=True, text=True)
assert cli.returncode == 1 and "FAIL test: failure" in cli.stdout, cli
cli = subprocess.run([sys.executable, "-I", os.path.join(REPO, "scripts/runner/run.py"), "gate", "--shards", "[]", "--legs", "[]", "--bundle-legs", "[]", "--xcodes", "[]",
                      "--result", "changes=success", "--result", "test=skipped", "--result", "inputs=skipped", "--result", "toolchain=skipped", "--result", "texture-oracle=skipped"], capture_output=True, text=True)
assert cli.returncode == 0, cli

# 3. the path lists cover what the code reads ------------------------------------------------------------------------------------------------------------------------------------------
tracked = subprocess.run(["git", "-C", REPO, "ls-files"], capture_output=True, text=True).stdout.split("\n")
if tracked and tracked[0]:
    for f in tracked:
        if f.endswith("_test.go"):
            for lit in re.findall(r'"\.\./((?:examples|docs|schemas|scripts|evidence)/[^"*]*)', read(f)):
                probe = lit if not lit.endswith("/") else lit + "x"
                assert R.GO_INPUTS.match(probe), f"{f} reads {lit}, which GO_INPUTS does not cover: a change to it would skip the Go tests"
            for lit in re.findall(r'"((?:examples|scripts)/[A-Za-z0-9_./-]+)', read(f)):
                if not any(t == lit or t.startswith(lit.rstrip("/") + "/") for t in tracked):
                    continue  # a path a test invents (a missing project), not a file of the repository
                assert R.GO_INPUTS.match(lit if "." in lit.rsplit("/", 1)[-1] else lit + "/x"), f"{f} names {lit}, which GO_INPUTS does not cover"
    for f in tracked:
        if f.endswith(".go") and not f.startswith("scripts/"):
            for lit in re.findall(r'"(scripts/[A-Za-z0-9_-]+/[A-Za-z0-9_./-]*)"', read(f)):
                assert R.GO_INPUTS.match(lit), f"{f} runs {lit}, which GO_INPUTS does not cover"
    texture_files = ("scripts/texture-native/ci_oracle.py", "scripts/texture-native/selftest.py", "scripts/texture-native/lab_compare.py", "scripts/texture-native/build.sh", "scripts/texture-native/fetch.sh",
                     "scripts/ci/texture-inputs.sh", "scripts/ci/oras-replica-install.sh", "scripts/ci/oras-replica.sh", "scripts/ci/common.sh", "scripts/ci/registry-credential.sh")
    for f in texture_files:
        for lit in re.findall(r"(docs/research/artifacts/inix-\d+/[A-Za-z0-9_./-]+|examples/texture-[a-z]+/[A-Za-z0-9_./-]*)", read(f)):
            probe = lit if "." in lit.rsplit("/", 1)[-1] else lit.rstrip("/") + "/x"  # a directory: a file below it
            hits = [R.TEXTURE_COMMON.match(probe)] + [r.match(probe) for r in R.TEXTURE_BY_XCODE.values()]
            assert any(hits), f"{f} reads {lit}, which no texture path list covers"
    # the recipe scripts the texture job calls, one level deep: each .sh of scripts/ci they name is a texture input
    names = set()
    for f in ("scripts/ci/texture-inputs.sh", "scripts/ci/oras-replica-install.sh", "scripts/ci/oras-replica.sh", "scripts/ci/common.sh", "scripts/ci/registry-credential.sh"):
        names |= set(re.findall(r"\b([a-z][a-z0-9-]*\.sh)\b", read(f)))
    for n in sorted(names):
        if f"scripts/ci/{n}" in tracked and n.endswith("-inputs.sh") and n not in ("texture-inputs.sh",):
            continue  # another recipe's script is named in a comment or a list, not run by the texture job
        if f"scripts/ci/{n}" in tracked:
            assert R.TEXTURE_COMMON.match(f"scripts/ci/{n}"), f"the texture job runs or sources scripts/ci/{n}, which TEXTURE_COMMON does not cover"
    for n in ("blob-fetch.sh",):
        if f".github/actions/setup/{n}" in tracked and n in read("scripts/ci/oras-replica-install.sh"):
            assert R.TEXTURE_COMMON.match(f".github/actions/setup/{n}")

# 4. ci.yml wiring ------------------------------------------------------------------------------------------------------------------------------------------------------------------
ci, rel = read(".github/workflows/ci.yml"), read(".github/workflows/release.yml")
job = lambda name: R.workflow_job(os.path.join(REPO, ".github/workflows/ci.yml"), name)
assert re.search(R.DYNAMIC_SHARDS, job("test"), re.M) and "needs: changes" in job("test"), "the test matrix comes from the plan"
assert "packed: ${{ steps.sel.outputs.packed }}" in job("changes") and "PACKED: ${{ needs.changes.outputs.packed }}" in job("test")
assert 'true) set -- "$@" --packed' in job("test") and 'invalid packed test plan"; exit 1' in job("test")
assert "fromJSON(needs.changes.outputs.xcodes)" in job("texture-oracle") and "needs: changes" in job("texture-oracle"), "the texture matrix comes from the plan"
assert "fromJSON(needs.changes.outputs.legs)" in job("toolchain") and "bundle_legs" in job("inputs")
gj = job("ci-gate")
assert "always()" in gj and "run.py gate" in gj and all(j in re.search(r"needs: \[([^\]]*)\]", gj).group(1) for j in ("test", "changes", "inputs", "toolchain", "texture-oracle")), "the gate always runs and needs every selected job"
assert "--bundle-legs" in gj and "needs.changes.outputs.shards" in gj and "needs.texture-oracle.result" in gj and "needs.test.result" in gj
for j in ("test", "inputs", "toolchain", "texture-oracle"):
    assert "needs.changes.outputs." in re.search(r"^    if: .*$", job(j), re.M).group(0) or j == "toolchain", j
cj = job("changes")
assert "ci_base.py" in cj and "run.py plan" in cj and "--all" in cj and "fetch-depth: 0" in cj and "FULL" in cj, "the plan job diffs against the base and falls back to a full run"
assert "workflow_call:" in ci and re.search(r"workflow_call:\s*\n\s+inputs:\s*\n\s+full:\s*\n(?:\s+\S.*\n)*?\s+default: true", ci), "a call to CI is a full run unless it says otherwise"
assert not re.search(r"^  schedule:|^\s+- cron:", ci + rel, re.M), "no schedule trigger"
assert re.search(r"ci-full:\s*\n(?:.*\n)*?\s+uses: \./\.github/workflows/ci\.yml\s*\n\s+with:\s*\n\s+full: true", rel), "the release run calls CI with full: true"
assert "with:\n      base: ${{ needs.changes.outputs.base }}" in ci and "inputs.base" in read(".github/workflows/consumer-setup.yml"), "consumer-setup judges the files since the CI base"
assert ci.count("git diff --name-only HEAD^ HEAD") == 0 and "HEAD^ HEAD" not in read(".github/workflows/consumer-setup.yml"), "the scope job does not judge the last commit alone"
consumer = job("consumer-setup")
consumer_if = re.search(r"^    if: (.*)$", consumer, re.M).group(1)
assert consumer_if.startswith("${{ !cancelled() && "), "consumer-setup must override implicit success()"
assert all(term in consumer_if for term in ("github.event_name == 'push'", "github.ref == 'refs/heads/main'", "needs.changes.result == 'success'", "needs.ci-gate.result == 'success'")), consumer_if
assert "github.event_name == 'push' && needs.ci-gate.result == 'success'" not in ci, "the old consumer condition permits implicit success() to skip inherited work"
consumer_wf = read(".github/workflows/consumer-setup.yml")
assert "workflow_call:" in consumer_wf and "workflow_run:" not in consumer_wf, "the called workflow inherits the caller event"
assert "github.event_name == 'push'" in consumer_wf[consumer_wf.index("  protect:"):], "protect must enforce the inherited push event"
assert "needs.scope.outputs.setup" not in consumer_if and "needs.scope.outputs.sample_lanes" in consumer_wf and "needs.scope.outputs.tauri_lanes" in consumer_wf, "file scope stays inside the reusable workflow"
assert "ci-gate:" in consumer_wf and "consumer-setup-scope.py --gate" in consumer_wf, "consumer-setup has an always-running aggregate gate"
dxspctl_job = R.workflow_job(os.path.join(REPO, ".github/workflows/consumer-setup.yml"), "dxspctl")
assert "github.event.action != 'closed'" in dxspctl_job and "needs.scope.outputs.dxspctl == 'true'" in dxspctl_job, "dxspctl skips closed PRs and unselected runs"
for f in ("scripts/ci/dxroot-inputs.sh", "scripts/ci/check_oss_hygiene.py", "scripts/ci/consumer-setup-scope.py", "scripts/ci/tauri-inputs.sh", "scripts/ci/texture-inputs.sh", "scripts/ci/dispatch_contract.py"):
    assert plan([f])["legs"] == [], (f, "non-toolchain scripts/ci files must not start toolchain legs")
oss_plan = plan(["scripts/ci/check_oss_hygiene.py"])
assert oss_plan["shards"] and oss_plan["legs"] == [] and oss_plan["xcodes"] == [] and not oss_plan["go"], ("check_oss_hygiene.py selects only offline tests, 0 toolchain legs", oss_plan)
assert all(l.startswith("ios ") for l in plan(["scripts/ci/x1-inputs.sh"])["legs"]) and plan(["scripts/ci/x1-inputs.sh"])["legs"], "x1-inputs.sh selects only ios legs"
assert plan(["scripts/ci/corpus-inputs.sh"])["legs"] == [], "corpus-inputs.sh has no active toolchain legs after Apple-oracle corpus cell removal"
assert all(l.startswith("shared ") for l in plan(["scripts/ci/xcode-macros-inputs.sh"])["legs"]) and plan(["scripts/ci/xcode-macros-inputs.sh"])["legs"], "xcode-macros-inputs.sh selects only shared legs"
assert all(l.startswith(("shared ", "watchos ")) for l in plan(["scripts/ci/lld-inputs.sh"])["legs"]) and plan(["scripts/ci/lld-inputs.sh"])["legs"], "lld-inputs.sh selects only shared and watchos legs"
assert all(l.startswith(("ios ", "macos ", "shared ")) for l in plan(["scripts/ci/toolchains-inputs.sh"])["legs"]) and plan(["scripts/ci/toolchains-inputs.sh"])["legs"], "toolchains-inputs.sh selects only ios, macos and shared legs"
assert plan(["scripts/ci/common.sh"])["legs"] == full["legs"], "common.sh still selects every toolchain leg"
for k in ("shard == 1 && needs.changes.outputs.go == 'true'", "needs.changes.outputs.swb == 'true'", "needs.changes.outputs.shardcheck == 'true'"):
    assert k in ci, k

# 5. concurrency and triggers of every workflow -------------------------------------------------------------------------------------------------------------------------------------------
wfdir = os.path.join(REPO, ".github/workflows")
for name in sorted(os.listdir(wfdir)):
    t = read(f".github/workflows/{name}")
    on = re.search(r"^on:\n((?:(?:  |\n).*\n)*)", t + "\n", re.M)
    trig = on.group(1) if on else ""
    assert not re.search(r"^  schedule:", trig, re.M), f"{name}: no schedule trigger"
    pushes = re.search(r"^  push:\n((?:    .*\n)*)", trig, re.M)
    if pushes:
        assert re.search(r"branches:\s*\[main\]", pushes.group(1)), f"{name}: a push trigger runs on main only"
    if re.search(r"^  pull_request(_target)?:", trig, re.M):
        cc = re.search(r"^concurrency:\n((?:  .*\n)*)", t, re.M)
        assert cc, f"{name}: a workflow that runs on pull requests needs a concurrency group"
        group, cancel = re.search(r"group: (.*)", cc.group(1)), re.search(r"cancel-in-progress: (.*)", cc.group(1))
        assert group and "github.event.pull_request.number" in group.group(1) and "github.run_id" in group.group(1), f"{name}: the group names the pull request, a manual or called run its run id"
        assert cancel and (cancel.group(1).strip() == "true" or "github.event_name == 'pull_request'" in cancel.group(1)), f"{name}: a newer push cancels the older pull request run"
        assert "github.ref" not in cancel.group(1) and "main" not in cancel.group(1), f"{name}: a run on main is never cancelled"

# 6. review fixes: renames, pipefail, consumer-setup inputs that the pull_request paths once missed
for name in ("ci.yml", "consumer-setup.yml"):
    for line in read(f".github/workflows/{name}").splitlines():
        if "git diff" in line and "--name-only" in line:
            assert "--no-renames" in line, f"{name}: a rename hides its old path unless git diff has --no-renames: {line.strip()}"
assert "shell: bash" in job("changes"), "the plan step runs with pipefail, so a failed git diff fails the step"
scope = subprocess.run([sys.executable, "-I", os.path.join(REPO, "scripts/ci/consumer-setup-scope.py"), ".github/workflows/consumer-setup.yml"], cwd=REPO, capture_output=True, text=True, input="\n".join(
    ["scripts/darwinuser/session.sh", "scripts/darwinuser/fixtures/iosurf.c", "scripts/darwinuser/cadisplay_eq.py", "docs/research/artifacts/inix-807/oracle-43573033566.txt",
     "scripts/ci/pip-build.txt", "scripts/darwinuser/sysvol_stream.py"]))
assert scope.stdout.split() == ["setup=true", "vmrtsim=true"], scope  # 10.INIX-918: the script prints a vmrtsim line after the setup line; sysvol_stream.py is a vmrtsim input
for f in ("scripts/darwinuser/session.sh", "scripts/ci/pip-build.txt"):
    one_scope = subprocess.run([sys.executable, "-I", os.path.join(REPO, "scripts/ci/consumer-setup-scope.py"), ".github/workflows/consumer-setup.yml", f], cwd=REPO, capture_output=True, text=True)
    assert one_scope.stdout.split()[0] == "setup=true", (f, one_scope)  # the setup line comes first

print("select-changed933 selftest: ok")
