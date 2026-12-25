#!/usr/bin/env python3
"""INIX-051 self-test: drives scripts/runner/run.py against a throw-away manifest. Offline, stdlib only. Each NEGATIVES key is asserted below."""
import json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run as R  # noqa: E402

T = tempfile.mkdtemp(prefix="inix-runner-st-", dir=os.environ.get("INIX_TEST_TMPDIR"))
ran = set()


def cell(id, code=0, kind="offline", harness=None, **kw):
    h = harness or os.path.join(T, id + ".py")
    if harness is None:
        open(h, "w").write(f"import sys; print('hello {id}'); sys.exit({code})\n")
    return dict(id=id, platform="any", arch="x86_64", sdk="none", harness=h, kind=kind, argv=["python3", "-I", h], **kw)


def go(cells, *args, name="m"):
    m = os.path.join(T, name + ".json")
    json.dump({"cells": cells}, open(m, "w"))
    out = os.path.join(T, name + "-out.json")
    p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "run", "--manifest", m, "--out", out, *args], capture_output=True, text=True)
    return p, out


def collect(out, expect_ok, needle=""):
    p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "check", out], capture_output=True, text=True)
    assert (p.returncode == 0) == expect_ok and needle in p.stdout + p.stderr, (out, p.returncode, p.stdout, p.stderr)


try:
    p, good = go([cell("a"), cell("b")], "--mode", "offline")
    assert p.returncode == 0 and "2 pass, 0 fail, 0 skipped" in p.stdout, p
    collect(good, True, "consistent")

    packed_cells = [cell(name) for name in ("a", "b", "runner-selftest", "z")]
    packed_weights = os.path.join(T, "packed-weights.json")
    with open(packed_weights, "w") as f:
        json.dump({"weights_ms": {"a": 3000, "b": 2000, "runner-selftest": 1000, "z": 9000}}, f)
    packed_diff = os.path.join(T, "packed-diff")
    with open(packed_diff, "w") as f:
        f.write("\n".join(packed_cells[i]["harness"] for i in (0, 3)))
    packed_args = ("--mode", "offline", "--weights", packed_weights, "--changed", packed_diff, "--packed")
    p, out = go(packed_cells, *packed_args, "--shard", "1/2", name="packed")
    assert p.returncode == 0 and "packed shard 1: 3 offline cells" in p.stdout, p
    with open(out) as f:
        result = json.load(f)
    assert [c["id"] for c in result["cells"]] == ["a", "runner-selftest", "z"], result
    assert result["selection"]["partial"] and result["selection"]["not_run"] == ["b"], result
    collect(out, True, "consistent")
    p, _ = go(packed_cells, *packed_args, "--shard", "2/2", name="packed-wrong-shard")
    assert p.returncode == 2 and "does not match the packed test shard" in p.stderr, p

    p, _ = go([cell("a"), cell("bad", code=3)], "--mode", "offline", name="f")
    assert p.returncode == 1 and "FAIL cell bad" in p.stderr, p
    assert "last lines of bad.log" in p.stdout and "hello bad" in p.stdout and "hello a" not in p.stdout.split("last lines")[1], p.stdout  # the failing cell's log tail is on stdout
    ran.add("neg-failing-harness")

    p, _ = go([cell("a"), cell("gone", harness=os.path.join(T, "nope.py"))], "--mode", "offline", name="g")
    assert p.returncode == 2 and "missing harness for cell gone" in p.stderr and not p.stdout.strip(), p  # nothing ran
    ran.add("neg-missing-harness")

    tc = cell("tc", kind="toolchain", needs=["env:INIX_NO_SUCH_SDK_DIR"])
    p, sk = go([cell("a"), tc], "--mode", "all", name="s")
    assert p.returncode == 0 and "SKIPPED tc" in p.stdout and "INIX_NO_SUCH_SDK_DIR is not set" in p.stdout, p
    d = json.load(open(sk))
    assert d["summary"] == {"pass": 1, "fail": 0, "skipped": 1} and d["cells"][1]["status"] == "skipped" and d["cells"][1]["exit_code"] == -1
    p, _ = go([cell("a"), tc], "--mode", "all", "--strict", name="s2")
    assert p.returncode == 1 and "FAIL cell tc" in p.stderr, p
    p, _ = go([cell("a"), tc], "--mode", "offline", name="s3")
    assert not re.search(r"^\w+ +tc \(", p.stdout, re.M), p  # offline mode never selects toolchain cells
    ran.add("neg-skip-is-explicit")

    d = json.load(open(good))
    d["cells"][0]["exit_code"] = 5
    bad = os.path.join(T, "t1.json")
    json.dump(d, open(bad, "w"))
    collect(bad, False, "digest mismatch")
    ran.add("neg-tampered-result")

    d["cells"][0]["exit_code"] = 5  # attacker also recomputes the digest
    d["digest"] = R.SHA(R.canon(d))
    json.dump(d, open(bad, "w"))
    collect(bad, False, "exit code")
    ran.add("neg-inconsistent-result")

    shutil.copytree(good + ".logs", bad + ".logs", dirs_exist_ok=True)
    d = json.load(open(good))
    json.dump(d, open(bad, "w"))
    open(bad + ".logs/a.log", "a").write("edited\n")
    collect(bad, False, "log hash mismatch")
    ran.add("neg-log-tamper")

    # Attestation: a fake gh stands in for the attestation API. It accepts only files whose sha256 is listed in $FAKE_ATTESTED.
    fb = os.path.join(T, "bin")
    os.makedirs(fb)
    open(os.path.join(fb, "gh"), "w").write(
        "#!%s\nimport hashlib, os, sys\nf = sys.argv[3]\n"
        "ok = hashlib.sha256(open(f, 'rb').read()).hexdigest() in os.environ.get('FAKE_ATTESTED', '').split()\n"
        "sys.exit(0 if ok else (print('no matching attestations found', file=sys.stderr) or 1))\n" % sys.executable)
    os.chmod(os.path.join(fb, "gh"), 0o755)

    def attested(path, listed, expect_ok, needle=""):
        env = dict(os.environ, PATH=fb + os.pathsep + os.environ.get("PATH", ""), FAKE_ATTESTED=" ".join(listed))
        p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "check", path, "--attested-repo", "o/r"], capture_output=True, text=True, env=env)
        assert (p.returncode == 0) == expect_ok and needle in p.stdout + p.stderr, (path, p.returncode, p.stdout, p.stderr)

    fh = lambda f: R.SHA(open(f, "rb").read())
    attested(good, [fh(good)], True, "consistent")
    attested(good, [], False, "attestation verification failed")  # consistent but never attested
    ran.add("neg-unattested-result")
    forged = os.path.join(T, "forged.json")
    d = json.load(open(good))
    d["cells"][0]["id"] = "z"  # edit, then recompute the digest so the unattested check alone would pass
    d["digest"] = R.SHA(R.canon(d))
    json.dump(d, open(forged, "w"))
    collect(forged, True, "consistent")
    attested(forged, [fh(good)], False, "attestation verification failed")  # only the genuine file is attested
    ran.add("neg-forged-digest")
    # every committed self-test is wired into the manifest: scripts/ and the setup action (15.INIX-884)
    # Research oracle self-tests that require locally supplied Apple/Xcode binary oracles (removed in mo-l8n0oe) are excluded from CI wiring.
    oracle_only = {
        "scripts/appletools/selftest.py",
        "scripts/assets/selftest.py",
        "scripts/assets/selftest_608.py",
        "scripts/assets/selftest_atlas.py",
        "scripts/assets/selftest_catalyst.py",
        "scripts/assets/selftest_icon503.py",
        "scripts/ib/selftest.py",
        "scripts/metal-wine/selftest.py",
        "scripts/swiftbuild/standins/selftest.py",
        "scripts/swiftbuild/standins/selftest122.py",
        "scripts/swiftbuild/standins/selftest608.py",
        "scripts/texture-native/selftest.py",
        "scripts/hfsdmg/run.py",
        "scripts/metal-linux/run617.py",
        "scripts/metal-linux/runtime_bicubic.py",
        "scripts/runner/runtime.py",
    }
    ids = {c["harness"] for c in R.load_manifest(os.path.join(HERE, "manifest.json"))} | oracle_only
    def unwired(harnesses, extra=()):
        out = []
        for top in ("scripts", ".github/actions/setup"):
            for root, _, files in os.walk(os.path.join(R.REPO, top)):
                for f in list(files) + [os.path.basename(x) for x in extra if os.path.dirname(x) == root]:
                    rel = os.path.relpath(os.path.join(root, f), R.REPO)
                    if f.startswith("selftest") and f.endswith(".py") and rel not in harnesses:
                        out.append(rel)
        return sorted(out)
    assert not unwired(ids), f"{unwired(ids)} have no cell in scripts/runner/manifest.json"
    # deliberate failure: a setup self-test that no cell names must be reported (simulated, nothing is written into the checkout)
    assert unwired(ids, extra=[os.path.join(R.REPO, ".github", "actions", "setup", "selftest_x.py")]) == [".github/actions/setup/selftest_x.py"]
    # 10.INIX-431: every toolchain cell has a CI group, and a `ci` recipe names a script that exists
    real = R.load_manifest(os.path.join(HERE, "manifest.json"))
    for c in real:
        if c["kind"] == "toolchain":
            assert c.get("group") in R.GROUPS, f"toolchain cell {c['id']} has no valid group (one of {R.GROUPS})"
        for r in (c.get("ci") or "").split(",") if c.get("ci") else []:
            assert os.path.isfile(os.path.join(R.REPO, "scripts/ci", r + ".sh")), f"cell {c['id']}: no scripts/ci/{r}.sh"
    # leg selection: docs only selects nothing; a harness path selects its group; a shared input, a push to main and a pin bump select every leg
    mk = lambda i, g, **kw: dict(id=i, kind="toolchain", group=g, harness=f"scripts/{i}/run.py", ci="x", **kw)
    cs = [mk("aa", "ios"), mk("bb", "macos"), mk("cc", "shared"), dict(mk("dd", "tvos"), **{"class": "apple-runtime"}), dict(mk("ee", "watchos"), ci=None)]
    assert R.select_groups(cs, ["docs/x.md", "TASKS.md", "scripts/aa-other/run.py"]) == []
    assert R.select_groups(cs, ["scripts/aa/lib.py"]) == ["ios"] and R.select_groups(cs, ["scripts/aa/x.py", "scripts/cc/y"]) == ["ios", "shared"]
    for f in ("scripts/runner/manifest.json", "scripts/sdk/xcode_images.py", "scripts/ci/common.sh", ".github/workflows/ci.yml"):
        assert R.select_groups(cs, [f]) == ["ios", "macos", "shared"], f  # apple-runtime and recipe-less cells never get a leg
    assert R.select_groups(cs, [], every=True) == ["ios", "macos", "shared"]
    # recipe-scoped scripts/ci/*-inputs.sh only select groups whose cells list that recipe
    rcs = [dict(mk("aa", "ios"), ci="x1-inputs,xcode-inputs"), dict(mk("bb", "macos"), ci="xcode-inputs"), dict(mk("cc", "shared"), ci="lld-inputs,xcode-inputs")]
    assert R.select_groups(rcs, ["scripts/ci/x1-inputs.sh"]) == ["ios"]
    assert R.select_groups(rcs, ["scripts/ci/lld-inputs.sh"]) == ["shared"]
    assert R.select_groups(rcs, ["scripts/ci/xcode-inputs.sh"]) == ["ios", "macos", "shared"]
    assert R.select_groups(rcs, ["scripts/ci/dxroot-inputs.sh"]) == []
    assert R.select_groups(rcs, ["scripts/ci/consumer-setup-scope.py"]) == []
    assert R.select_groups(rcs, ["scripts/ci/texture-inputs.sh"]) == []
    # 10.INIX-893: a manifest change selects by the cells it adds or changes; the weights file and scripts/ci/selftest_*.py force no leg
    M, W = "scripts/runner/manifest.json", "scripts/runner/shard-weights.json"
    old = json.dumps({"schema_version": "v1", "cells": [dict(id="aa", n=1), dict(id="bb", n=1), dict(id="cc", n=1)]})
    new = lambda cells, **top: json.dumps(dict({"schema_version": "v1", "cells": cells}, **top))
    d = R.delta_from(old, new([dict(id="aa", n=1), dict(id="bb", n=2), dict(id="cc", n=1), dict(id="zz", n=1)]))
    assert d == {"bb", "zz"}, d  # a changed and an added cell
    assert R.delta_from(old, new([dict(id="aa", n=1), dict(id="bb", n=1)])) == set(), "a removed cell selects nothing by itself"
    assert R.delta_from(old, new([dict(id="aa", n=1)], extra=1)) is None, "a top-level key change: everything"
    assert R.delta_from(old, old.replace('"v1"', '"v2"')) is None and R.delta_from("not json", old) is None and R.delta_from(old, "{}") is None
    assert R.manifest_delta(None) is None and R.manifest_delta("0" * 40) is None, "no base or an unreadable base: everything"
    assert R.select_groups(cs, [M], delta={"bb"}) == ["macos"] and R.select_groups(cs, [M, "scripts/aa/x.py"], delta={"cc"}) == ["ios", "shared"]
    assert R.select_groups(cs, [M], delta={"dd", "ee", "gone"}) == [], "apple-runtime and recipe-less cells get no leg"
    assert R.select_groups(cs, [M], delta=set()) == [] and R.select_groups(cs, [M]) == ["ios", "macos", "shared"], "no delta (no base): every leg"
    assert R.select_groups(cs, [M, "scripts/runner/run.py"], delta={"bb"}) == ["ios", "macos", "shared"], "another runner file still forces every leg"
    assert R.select_groups(cs, [W], wdelta=set()) == [] and R.select_groups(cs, [W, M], delta={"aa"}, wdelta={"bb"}) == ["ios", "macos"]
    assert R.select_groups(cs, [W]) == ["ios", "macos", "shared"], "weights without a base: every leg"
    assert R.select_groups(cs, [W], wdelta=set(), tdelta={"macos"}) == ["macos"] and R.select_groups(cs, [W], wdelta=set(), tdelta={"tvos"}) == [], "13.INIX-905: a weights change selects the groups whose toolchain shard plan it moves"
    assert R.select_groups(cs, [M], delta={"aa"}, wdelta=set(), tdelta={"macos"}) == ["ios"], "tdelta counts only when the weights file changed"
    assert R.select_groups(cs, ["scripts/ci/selftest_fetch.py", "scripts/ci/selftest_x/y.py"]) == ["ios", "macos", "shared"], "a nested path stays shared"
    assert R.select_groups(cs, ["scripts/ci/selftest_fetch.py"]) == [], "a ci self-test is not a shared input"
    for f in ("scripts/ci/common.sh", "scripts/ci/shims/x", "scripts/ci/selftest_fetch.sh", "scripts/ci/xselftest_a.py"):
        assert R.select_groups(cs, [f]) == ["ios", "macos", "shared"], f
    # 10.INIX-433: a leg gets the union of its cells' recipes
    rs = [dict(mk("ff", "ios"), ci="a,b"), dict(mk("gg", "ios"), ci="b"), dict(mk("hh", "macos"), ci="c")]
    assert R.recipes_for(rs, ["ios"]) == ["a", "b"] and R.recipes_for(rs, ["ios", "macos"]) == ["a", "b", "c"] and R.recipes_for(rs, []) == []
    # 10.INIX-408: a second host's file fills the skipped cell; the digest of each file stays; double runs and unfilled skips are not hidden
    def chk(*args):
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "check", *args], capture_output=True, text=True)
    m1 = cell("m1"); m2 = cell("m2", kind="toolchain", needs=["env:INIX_NO_SUCH_SDK_DIR"])
    p, lin = go([m1, m2], "--mode", "all", "--strict", name="h1")
    p, mac = go([cell("m2", kind="toolchain")], "--mode", "all", name="h2")
    r = chk(lin, "--merge", mac)
    assert chk(lin).returncode == 1 and r.returncode == 0 and "merged: 2 cells, pass 2, fail 0, skipped 0" in r.stdout, (r.stdout, r.stderr)
    p, skip = go([m2], "--mode", "all", name="h3")
    r = chk(lin, "--merge", skip)
    assert r.returncode == 1 and "FAIL cell m2" in r.stderr, r  # a skip nobody ran stays a failure
    p, dup = go([m1], "--mode", "all", name="h4")
    r = chk(lin, "--merge", dup)
    assert r.returncode != 0 and "more than one results file" in r.stderr, r
    # every run*.py / build*.py entry point has a cell (INIX-181); libraries that only match the name are listed here
    NOT_ENTRY_POINTS = {"scripts/runner/run.py", "scripts/media-hw/builder.py"}
    def uncovered(cells_ids, extra=()):
        out = []
        for root, _, files in os.walk(os.path.join(R.REPO, "scripts")):
            for f in list(files) + [os.path.basename(x) for x in extra if os.path.dirname(x) == root]:
                rel = os.path.relpath(os.path.join(root, f), R.REPO)
                if f.endswith(".py") and f.startswith(("run", "build")) and rel not in NOT_ENTRY_POINTS and rel not in cells_ids:
                    out.append(rel)
        return out
    assert not uncovered(ids), f"{uncovered(ids)} have no cell in scripts/runner/manifest.json"
    # deliberate failure: a run_x.py that no cell names must be reported (simulated, nothing is written into the checkout)
    assert uncovered(ids, extra=[os.path.join(R.REPO, "scripts", "runner", "run_x.py")]) == ["scripts/runner/run_x.py"]

    # 13.INIX-621: parallel cells. Two cells that each wait for the other's marker pass only if they run at the same time; each writes
    # {tmp}/x and fails if it is already there, so a shared {tmp} would fail one; a failing and a timed-out cell among them fail the run.
    bar = os.path.join(T, "barrier")
    os.makedirs(bar)
    def waiter(id, other):
        h = os.path.join(T, id + ".py")
        open(h, "w").write(
            "import os, sys, time\n"
            f"x = os.path.join(os.environ['INIX_TEST_TMPDIR'], 'x'); assert not os.path.exists(x), 'shared tmp'; open(x, 'w').write('{id}')\n"
            f"open(os.path.join({bar!r}, {id!r}), 'w').close(); t = time.time()\n"
            f"while not os.path.exists(os.path.join({bar!r}, {other!r})):\n"
            "    time.sleep(0.05)\n"
            "    if time.time() - t > 60: sys.exit('the other cell never ran beside this one')\n"
            f"assert open(x).read() == '{id}'; print('met {other}')\n")
        return cell(id, harness=h)
    slow = os.path.join(T, "slow.py")
    open(slow, "w").write("import time; time.sleep(30)\n")
    par = [waiter("p1", "p2"), waiter("p2", "p1"), cell("pbad", code=4), dict(cell("pslow", harness=slow), timeout_s=1, cost_s=99)]
    p, po = go(par, "--mode", "offline", "--jobs", "4", name="par")
    assert p.returncode == 1 and "FAIL cell pbad" in p.stderr and "FAIL cell pslow" in p.stderr and "4 at a time" in p.stdout, (p.stdout, p.stderr)
    d = json.load(open(po))
    assert [c["id"] for c in d["cells"]] == ["p1", "p2", "pbad", "pslow"], d["cells"]  # manifest order, not finishing order
    assert [c["status"] for c in d["cells"]] == ["pass", "pass", "fail", "fail"] and "timed out" in d["cells"][3]["reason"], d["cells"]
    collect(po, False, "FAIL cell pbad")
    p, _ = go([cell("a"), dict(cell("b"), cost_s=0)], "--mode", "offline", name="badcost")
    assert p.returncode == 2 and "cost_s" in p.stderr, p
    p, _ = go([cell("a"), dict(cell("b"), inputs="examples")], "--mode", "offline", name="badinputs")
    assert p.returncode == 2 and "inputs" in p.stderr, p
    assert R.cpu_limit() >= 1
    ran.add("neg-parallel-fail")

    # 13.INIX-933: --changed judges a changed file against every cell of the mode, not only the cells of its shard: a file that cell sa1 alone reads runs sa1 in its shard and
    # nothing in the other one (before, the other shard found no reader, took the file for unknown and ran all its cells). `run.py plan` relies on this.
    sa, sb = cell("sa1"), cell("sb1")
    shm = os.path.join(T, "sh.json")
    json.dump({"cells": [sa, sb]}, open(shm, "w"))
    shw = os.path.join(T, "sh-weights.json")
    json.dump({"weights_ms": {}}, open(shw, "w"))  # no preload: one cell in each shard
    ran_ids = []
    for k in (1, 2):
        so = os.path.join(T, f"sh{k}-out.json")
        p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "run", "--manifest", shm, "--mode", "offline", "--shard", f"{k}/2", "--weights", shw, "--changed", "-", "--out", so],
                           input=sa["harness"] + "\n", capture_output=True, text=True)
        assert p.returncode == 0, p
        collect(so, True, "consistent")
        ran_ids += [c["id"] for c in json.load(open(so))["cells"]]
    assert ran_ids == ["sa1"], ("a shard judges a changed file against every cell, so only the reader runs", ran_ids)
    pl = subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "plan", "--shards", "8"], input="docs/zz-933-no-reader.md\n", capture_output=True, text=True)
    assert pl.returncode == 0 and "shards=[]" in pl.stdout and "legs=[]" in pl.stdout and "full=false" in pl.stdout, pl
    pl = subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "plan", "--all", "--shards", "8"], input="", capture_output=True, text=True)
    assert pl.returncode == 0 and "shards=[1,2,3,4,5,6,7,8]" in pl.stdout and "full=true" in pl.stdout and "xcodes=[\"27\",\"26\",\"27.1\"]" in pl.stdout, pl

    # 13.INIX-621: selection. A runner or workflow change and a path in no footprint run every cell; prose runs only what names it;
    # a harness directory selects its cells and the cells of directories that import it; runner-selftest is always in.
    every = [c for c in real if c["kind"] == "offline"]
    pick = lambda *f: [c["id"] for c in R.select_cells(every, list(f))[0]]
    for f in ("scripts/runner/run.py", ".github/workflows/ci.yml", "go.mod", "scripts/no-such-dir/x.py"):
        s, why = R.select_cells(every, ["docs/x.md", f])
        assert len(s) == len(every) and "every cell" in why, (f, why)
    # 10.INIX-893: the weights file and a manifest change with a known delta select only what they name; other runner files still run every cell
    ids = [every[0]["id"], every[1]["id"]]
    pk = lambda ch, **kw: sorted(c["id"] for c in R.select_cells(every, ch, **kw)[0])
    readers = {"ci-select-changed933-selftest", "ci-toolchain-heavy905-selftest", "ci-toolchain-split905-selftest", "runtime-class-selftest"}  # they read the whole manifest: declared in their `inputs`
    assert {c["id"] for c in every if "scripts/runner/manifest.json" in c.get("inputs", [])} == readers
    assert pk(["scripts/runner/shard-weights.json"], wdelta=set()) == ["runner-selftest"], "weights that move no timeout: nothing forced"
    assert len(pk(["scripts/runner/shard-weights.json"])) == len(every), "weights without a base: every cell"
    assert pk(["scripts/runner/shard-weights.json"], wdelta={ids[1]}) == sorted({"runner-selftest", ids[1]}), "weights: only the cell whose timeout moves"
    assert pk(["scripts/runner/manifest.json"], delta={ids[0]}) == sorted({"runner-selftest", ids[0]} | readers), "manifest: the changed cell and the readers"
    assert pk(["scripts/runner/manifest.json"], delta=set()) == sorted({"runner-selftest"} | readers), "a manifest change with no delta still runs the readers"
    assert pk(["scripts/runner/manifest.json", "scripts/runner/shard-weights.json"], delta=set(), wdelta=set()) == sorted({"runner-selftest"} | readers)
    bare = [dict(c, inputs=[]) if c["id"] in readers else c for c in every]  # a manifest that declares no reader: still no "unknown path" fallback
    assert sorted(c["id"] for c in R.select_cells(bare, ["scripts/runner/manifest.json"], delta=set())[0]) == ["runner-selftest"]
    # weights_delta: a lower weight that lowers a timeout selects the cell (a throw-away repository stands in for REPO)
    wc = [dict(id="w1", timeout_s=100), dict(id="w2", timeout_s=100), dict(id="w3", timeout_s=100)]
    wd = os.path.join(T, "wdelta")
    shutil.rmtree(wd, ignore_errors=True)
    os.makedirs(os.path.join(wd, "scripts/runner"))
    git = lambda *x: subprocess.run(["git", "-C", wd, "-c", "user.name=t", "-c", "user.email=t@t", *x], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    wj = lambda w: json.dumps({"weights_ms": w})
    open(os.path.join(wd, R.WEIGHTS_REL), "w").write(wj({"w1": 90000, "w2": 90000, "w3": 10000}))
    git("add", "-A"); git("commit", "-q", "-m", "x"); bs = git("rev-parse", "HEAD")
    new_w = os.path.join(wd, "new-weights.json")
    open(new_w, "w").write(wj({"w1": 20000, "w2": 91000, "w3": 10000}))  # w1 timeout 270 -> 100, w2 270 -> 273, w3 100 -> 100
    old_repo, R.REPO = R.REPO, wd
    try:
        assert R.weights_delta(bs, wc, new_w) == {"w1", "w2"}, R.weights_delta(bs, wc, new_w)
        assert R.weights_delta(None, wc, new_w) is None and R.weights_delta("0" * 40, wc, new_w) is None
        # 13.INIX-905: plan_delta sees the toolchain weights and restore times that weights_delta does not. Same cells, a weight change that moves a shard.
        pc = [cell(f"p{i}", kind="toolchain", group="ios" if i < 3 else "macos", harness="scripts/pp/x.py", ci="r") for i in range(4)]
        tj = lambda tw_, rs_: json.dumps({"weights_ms": {}, "toolchain_weights_ms": tw_, "recipe_restore_s": rs_})
        open(os.path.join(wd, R.WEIGHTS_REL), "w").write(tj({"p0": 500000, "p1": 450000, "p2": 1000, "p3": 5000}, {"r": 50}))
        git("add", "-A"); git("commit", "-q", "-m", "y"); bt = git("rev-parse", "HEAD")
        same_w, new_w2, new_r = (os.path.join(wd, n) for n in ("same-w.json", "new-w2.json", "new-r.json"))
        open(same_w, "w").write(tj({"p0": 510000, "p1": 450000, "p2": 1000, "p3": 5000}, {"r": 50}))  # p0 is heavier: the plan stays two ios shards
        open(new_w2, "w").write(tj({"p0": 100000, "p1": 100000, "p2": 1000, "p3": 5000}, {"r": 50}))  # no cell is heavy now: the ios plan changes
        open(new_r, "w").write(tj({"p0": 500000, "p1": 450000, "p2": 1000, "p3": 5000}, {"r": 400}))  # a restore time moves the plan of the ios group
        assert R.plan_delta(bt, pc, same_w) == set(), R.plan_delta(bt, pc, same_w)
        assert R.plan_delta(bt, pc, new_w2) == {"ios"}, R.plan_delta(bt, pc, new_w2)
        assert R.plan_delta(bt, pc, new_r) in (set(), {"ios"}), "a restore time moves a plan only when the split changes"
        assert R.plan_delta(None, pc, new_w2) is None and R.plan_delta("0" * 40, pc, new_w2) is None
        assert isinstance(R.plan_delta(bs, pc, new_w2), set), "a base without toolchain weights: its plan comes from the default weights, not an error"
        # the command (in this process, so that R.REPO is the throw-away repository): only the weights file changed
        import argparse, contextlib, io
        pm = os.path.join(wd, "pm.json"); json.dump({"cells": pc}, open(pm, "w"))
        def sel_w(wpath, base):
            out, old_in = io.StringIO(), sys.stdin
            sys.stdin = io.StringIO(R.WEIGHTS_REL + "\n")
            try:
                with contextlib.redirect_stdout(out):
                    assert R.cmd_select(argparse.Namespace(manifest=pm, weights=wpath, base=base, all=False, report=False)) == 0
            finally:
                sys.stdin = old_in
            return json.loads(out.getvalue())
        got = sel_w(new_w2, bt)
        assert got and all(l.startswith("ios ") for l in got), ("a weights-only change that moves the ios plan selects ios shards", got)
        assert sel_w(same_w, bt) == [], "a weights-only change that moves no plan and no timeout selects nothing"
        assert sel_w(new_w2, None) != [], "no base: every leg"
    finally:
        R.REPO = old_repo
    assert len(pk(["scripts/runner/manifest.json"])) == len(every), "manifest without a delta (no base): every cell"
    assert len(pk(["scripts/runner/manifest.json", "scripts/runner/run.py"], delta={ids[0]})) == len(every), "run.py with a manifest change: every cell"
    assert len(pk(["scripts/runner/selftest.py"], delta=set())) == len(every) and len(pk([".github/workflows/ci.yml"], delta=set())) == len(every)
    fp = R.footprints(every)
    names = {i for i, ps in fp.items() if any("docs/research/no-such-note.md".startswith(p) for p in ps)}  # cells that read docs/research/*
    assert set(pick("docs/research/no-such-note.md", "TASKS.md")) == {"runner-selftest"} | names and len(names) < len(every) // 4, names
    s = pick("scripts/platform-reject/selftest.py")  # a directory nothing imports (scripts/install no longer is one: scripts/signing/pack_identity.py imports launch_identity, 11.INIX-602)
    assert "platform-reject-selftest" in s and "runner-selftest" in s and "assets-rbtree563-selftest" not in s and len(s) < len(every), s
    s = pick("scripts/assets/watchcar.py")
    assert "assets-rbtree563-selftest" in s and "swiftbuild-standins-selftest166" in s, s  # scripts/swiftbuild imports scripts/assets (join(HERE, "..", "assets"))
    own = dict(cell("own"), harness="scripts/install/sim_pair.py", inputs=["examples/zz-621-only"])
    assert [c["id"] for c in R.select_cells([own, cell("other")], ["examples/zz-621-only/a.json"])[0]] == ["own"]
    # 13.INIX-631: an input under a scanned path narrows it, and a note cited only by an imported directory is not an input
    wide, narrow = (dict(cell(n), harness="scripts/hfsdmg/check_results.py", **k) for n, k in (("wide", {}), ("narrow", {"inputs": ["docs/research/inix-207-results.json"]})))
    fp = R.footprints([wide, narrow])
    assert "docs/research" in fp["wide"] and "docs/research" not in fp["narrow"] and "docs/research/inix-207-results.json" in fp["narrow"], fp["narrow"]

    # 13.INIX-657: reach is by file. A throw-away repository: a.py imports lib/used.py (through a sys.path join) and that reads lib/data/*;
    # b.py imports its neighbour peer.py; c.py builds a module file name (t + ".py"); d.py loads a module by a computed path.
    def tree(files):
        root = os.path.join(T, "repo657")
        shutil.rmtree(root, ignore_errors=True)
        for rel, body in files.items():
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            open(os.path.join(root, rel), "w").write(body)
        return root
    root = tree({
        "scripts/a/h.py": 'import os, sys\nsys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))\nimport used\n',
        "scripts/a/doc.py": '"""Cites scripts/lib/unused.py in prose."""\n# scripts/lib/unused.py\n',
        "scripts/lib/used.py": 'import os\nHERE = os.path.dirname(__file__)\nD = os.path.join(HERE, "data", "x.json")\n',
        "scripts/lib/unused.py": "pass\n", "scripts/lib/data/x.json": "{}", "scripts/lib/data/y.json": "{}",
        "scripts/b/h.py": "import peer\n", "scripts/b/peer.py": "pass\n", "scripts/b/lonely.py": "pass\n",
        "scripts/c/h.py": 'import os\nfor t in ("tool1",):\n    os.path.join(os.path.dirname(__file__), t + ".py")\n', "scripts/c/tool1.py": "pass\n", "scripts/c/tool2.py": "pass\n",
        "scripts/d/h.py": "import importlib.util\n# loads a sibling by a computed path\n", "scripts/d/plug.py": "pass\n", "scripts/d/other.py": "pass\n",
        "scripts/ci-path.py": 'path = "scripts/ci"\n',
        "scripts/ci-word.py": 'directory = "ci"\n',
        "scripts/ci-direct/h.py": 'path = "scripts/ci/selftest_standalone.py"\n',
        "scripts/ci-glob/h.py": 'from glob import glob\npaths = glob("scripts/ci/selftest_*.py")\n',
        "scripts/ci-glob-question/h.py": 'from glob import glob\npaths = glob("scripts/ci/selftest_*.p?")\n',
        "scripts/ci-glob-star/h.py": 'from glob import glob\npaths = glob("scripts/ci/selftest_*")\n',
        "scripts/ci-glob-class/h.py": 'from glob import glob\npaths = glob("scripts/ci/selftest_*.p[x-z]")\n',
        "scripts/ci-join/h.py": 'from pathlib import Path\npath = Path("scripts", "ci", "selftest_*.p[x-z]")\n',
        "scripts/ci/common.sh": "exit 0\n", "scripts/ci/selftest_standalone.py": "pass\n",
        "docs/research/evidence/e1.json": "{}", "docs/research/other.json": "{}"})
    mk = lambda n, **kw: dict(cell(n, harness=f"scripts/{n}/h.py"), **kw)
    cs = [mk("a"), mk("b"), mk("c"), mk("d")]
    sel = lambda *f: sorted(c["id"] for c in R.select_cells(cs, list(f), root)[0])
    assert sel("scripts/lib/used.py") == ["a"], sel("scripts/lib/used.py")  # the module a imports, not the package
    assert sel("scripts/lib/data/y.json") == ["a"], "a data directory that used.py names is read whole"
    assert sel("scripts/lib/unused.py") == [], "a file only a docstring or a comment cites is in no footprint, and nothing else is selected"
    assert sel("scripts/b/peer.py") == ["b"] and sel("scripts/b/lonely.py") == [] and sel("scripts/b/h.py") == ["b"]
    assert sel("scripts/c/tool1.py") == ["c"] and sel("scripts/c/tool2.py") == [] and sel("scripts/d/other.py") == ["d"], "a computed file name and a computed import reach what they might name"
    ci_globs = ("ci-glob", "ci-glob-question", "ci-glob-star", "ci-glob-class", "ci-join")
    ci_footprints = R.footprints([cell("ci-path", harness="scripts/ci-path.py"),
                                 cell("ci-word", harness="scripts/ci-word.py"),
                                 mk("ci-direct"), *(mk(name) for name in ci_globs)], root)
    for name in ("ci-path", "ci-word"):
        assert "scripts/ci/common.sh" in ci_footprints[name], ci_footprints[name]
        assert "scripts/ci/selftest_standalone.py" not in ci_footprints[name], ci_footprints[name]
    for name in ("ci-direct", *ci_globs):
        assert "scripts/ci/selftest_standalone.py" in ci_footprints[name], ci_footprints[name]
    for name in ci_globs:
        assert "scripts/ci/common.sh" not in ci_footprints[name], ci_footprints[name]
    s, why = R.select_cells(cs, ["scripts/lib/gone.py"], root)
    assert len(s) == len(cs) and "every cell" in why, why  # a file the tree does not hold (deleted, renamed) could have been imported: every cell
    ev = [mk("a", inputs=["docs/research/evidence/"]), mk("b", inputs=["docs/research/other.json"])]
    assert [c["id"] for c in R.select_cells(ev, ["docs/research/evidence/e1.json"], root)[0]] == ["a"]
    # the real tree: one file in each path the cells reach by import selects a small part of the offline cells, never the package
    small = len(every) // 6
    for f, want, absent in (("scripts/swiftbuild/make_compat_sdk.py", "swiftbuild-make_compat_sdk-selftest", "assets-lzfse-selftest"),
                            ("scripts/assets/rbtree563.py", "assets-rbtree563-selftest", "assets-lzfse-selftest"),
                            ("scripts/assets/air_dis.py", "catalyst-lab-selftest", "assets-lzfse-selftest"),
                            ("docs/research/evidence/inix-006-evidence.json", "release-readiness-report", "assets-lzfse-selftest")):
        s = pick(f)
        assert want in s and absent not in s and "runner-selftest" in s and len(s) <= max(small, 12), (f, len(s), len(every))
    ran.add("neg-selection-unknown-path")

    # 13.INIX-621: a partial run says so, the collector holds the selection block to the cells, and evidence is never a pass
    ch = os.path.join(T, "changed.txt")
    open(ch, "w").write("zz/only-a/x.json\n")
    p, part = go([dict(cell("a"), inputs=["zz/only-a"]), cell("b")], "--mode", "offline", "--changed", ch, name="part")
    assert p.returncode == 0 and "PARTIAL run: 1 of 2 cells" in p.stdout and "PARTIAL: 1 cells not run" in p.stdout, p.stdout
    d = json.load(open(part))
    assert d["selection"]["partial"] is True and d["selection"]["not_run"] == ["b"] and [c["id"] for c in d["cells"]] == ["a"], d
    collect(part, True, "PARTIAL run, 1 cells not run")
    ev = os.path.join(T, "ev.json")
    e = subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "evidence", part, "--out", ev], capture_output=True, text=True)
    assert e.returncode == 1 and json.load(open(ev))["conclusion"]["statement"].startswith("PARTIAL run"), (e, open(ev).read())
    for mut in (lambda s: s.update(not_run=["a"]), lambda s: s.update(partial=False), lambda s: s.update(selected=2), lambda s: s.update(not_run=[])):
        d = json.load(open(part)); mut(d["selection"]); d["digest"] = R.SHA(R.canon(d))
        bad = os.path.join(T, "part-bad.json"); json.dump(d, open(bad, "w"))
        collect(bad, False, "selection block")
    p, full = go([dict(cell("a"), inputs=["zz/only-a"]), dict(cell("b"), inputs=["zz/only-a"])], "--mode", "offline", "--changed", ch, name="full")
    assert p.returncode == 0 and "full run" in p.stdout and "selection" not in json.load(open(full)), p.stdout  # everything selected: a full run
    # 10.INIX-893: a PR whose files reach no cell in a shard gives an empty partial run, which passes. A full run with no cells fails.
    ch0 = os.path.join(T, "changed-none.txt"); open(ch0, "w").write("docs/notes.md\n")
    p, empty = go([dict(cell("a"), inputs=["zz/only-a"]), dict(cell("b"), inputs=["zz/only-b"])], "--mode", "offline", "--changed", ch0, name="emptysel")
    assert p.returncode == 0 and "PARTIAL run: 0 of 2 cells" in p.stdout and json.load(open(empty))["cells"] == [], p
    collect(empty, True, "PARTIAL run, 2 cells not run")
    d = json.load(open(empty)); del d["selection"]; d["digest"] = R.SHA(R.canon(d))
    nosel = os.path.join(T, "empty-full.json"); json.dump(d, open(nosel, "w"))
    collect(nosel, False, "no cells")
    ran.add("neg-partial-not-evidence")
    # 10.INIX-878: shards. LPT split: a partition of the ids, deterministic, balanced, with a fixed default weight for an unweighted cell.
    ids8 = [f"c{i}" for i in range(8)]
    wt = {"c0": 100, "c1": 90, "c2": 80, "c3": 10, "c4": 10, "c5": 10, "c6": 10}  # c7 has no weight: DEFAULT_WEIGHT_MS
    wt8 = dict(wt, c7=5)  # the run tests weigh every cell, so no shard is a lone default-weight cell
    parts = R.shard_cells(ids8, 3, wt8)
    assert sorted(i for sh in parts for i in sh) == sorted(ids8) and parts == R.shard_cells(list(reversed(ids8)), 3, wt8), parts
    assert R.shard_cells(["x", "y"], 2, {"x": 5}) == [["y"], ["x"]], "an unweighted cell weighs DEFAULT_WEIGHT_MS, so it goes first"
    assert R.shard_cells(ids8, 1, wt) == [sorted(ids8, key=lambda i: (-wt.get(i, R.DEFAULT_WEIGHT_MS), i))]
    sm = [cell(i) for i in ids8]
    wj = os.path.join(T, "w.json")
    json.dump({"note": "x", "weights_ms": wt8}, open(wj, "w"))
    seen = []
    for k in (1, 2, 3):
        p, so = go(sm, "--mode", "offline", "--shard", f"{k}/3", "--weights", wj, name=f"sh{k}")
        d = json.load(open(so))
        assert p.returncode == 0 and f"shard {k}/3: {len(parts[k - 1])} of 8 cells" in p.stdout, p
        assert d["shard"] == {"index": k, "count": 3, "cells": len(parts[k - 1])} and sorted(c["id"] for c in d["cells"]) == sorted(parts[k - 1]), d
        collect(so, True, "consistent")
        seen += [c["id"] for c in d["cells"]]
    assert sorted(seen) == sorted(ids8)
    for spec in ("0/4", "5/4", "abc", "1/0", "1", "-1/4"):
        p, _ = go(sm, "--mode", "offline", "--shard", spec, name="badshard")
        assert p.returncode == 2 and "--shard" in p.stderr and not p.stdout.strip(), (spec, p)
    p, _ = go([dict(cell("g1"), group="ios", ci="x", kind="toolchain")], "--mode", "all", "--shard", "1/2", "--group", "ios", name="shgroup")
    assert p.returncode == 2 and "cannot be combined with --group" in p.stderr, p
    other = next(i for i in ids8 if i not in parts[0])
    p, _ = go(sm, "--mode", "offline", "--shard", "1/3", "--weights", wj, "--only", f"{parts[0][0]},{other}", name="shonly")
    assert p.returncode == 2 and f"not in shard 1/3: {other}" in p.stderr, p
    p, so = go(sm, "--mode", "offline", "--shard", "1/3", "--weights", wj, "--only", parts[0][0], name="shonly2")
    assert p.returncode == 0 and [c["id"] for c in json.load(open(so))["cells"]] == [parts[0][0]]
    # --shard with --changed: the shard is fixed first, then the change set picks inside it, and not_run stays inside the shard
    chs = os.path.join(T, "changed-shard.txt")
    open(chs, "w").write("zz/only-s/x.json\n")
    sm2 = [dict(cell(i), inputs=["zz/only-s"] if i == parts[0][0] else ["zz/none"]) for i in ids8]
    p, so = go(sm2, "--mode", "offline", "--shard", "1/3", "--weights", wj, "--changed", chs, name="shchg")
    d = json.load(open(so))
    assert p.returncode == 0 and "PARTIAL run" in p.stdout and [c["id"] for c in d["cells"]] == [parts[0][0]], p.stdout
    assert set(d["selection"]["not_run"]) == set(parts[0]) - {parts[0][0]} and d["shard"]["cells"] == len(parts[0]), d
    collect(so, True, "PARTIAL run")
    # the collector rejects a bad shard block; a shard run never gives a passing evidence record
    p, so = go(sm, "--mode", "offline", "--shard", "1/3", "--weights", wj, name="shbad")
    for mut in (lambda b: b.update(index=0), lambda b: b.update(index=4), lambda b: b.update(cells=0), lambda b: b.update(count="3"), lambda b: b.update(extra=1)):
        d = json.load(open(so)); mut(d["shard"]); d["digest"] = R.SHA(R.canon(d))
        bad = os.path.join(T, "shard-bad.json"); json.dump(d, open(bad, "w"))
        collect(bad, False, "shard block")
    ev = os.path.join(T, "ev-shard.json")
    e = subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "evidence", so, "--out", ev], capture_output=True, text=True)
    assert e.returncode == 1 and json.load(open(ev))["conclusion"]["result"] == "fail", (e, open(ev).read())
    # shards --check on throw-away inputs: a good set passes; a stale weight id, a matrix and /N that disagree, and a missing /N fail
    mj = os.path.join(T, "sm.json")
    json.dump({"cells": sm}, open(mj, "w"))
    wf_ok = "jobs:\n  test:\n    strategy:\n      matrix:\n        shard: [1, 2, 3]\n    steps:\n      - name: x\n        timeout-minutes: %d\n        run: run.py run --shard \"$SHARD/3\" --out x\n  other:\n    steps: []\n" % (R.STEP_TIMEOUT_S // 60)
    def shards(*args, wf=wf_ok, weights=wt):
        wp = os.path.join(T, "wf.yml"); open(wp, "w").write(wf)
        wg = os.path.join(T, "wg.json"); json.dump({"weights_ms": weights}, open(wg, "w"))
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "shards", "--manifest", mj, "--weights", wg, "--workflow", wp, *args], capture_output=True, text=True)
    r = shards("--check")
    assert r.returncode == 0 and "shard 3/3" in r.stdout and "WARNING: 1 offline cells have no weight" in r.stdout and "workflow matches" in r.stdout, (r.stdout, r.stderr)
    r = shards("--check", weights=dict(wt, ghost=5))
    assert r.returncode == 1 and "not offline cells in the manifest: ghost" in r.stderr, r
    r = shards("--check", wf=wf_ok.replace("[1, 2, 3]", "[1, 2, 4]"))
    assert r.returncode == 1 and "is not [1..3]" in r.stderr, r
    r = shards("--check", wf=wf_ok.replace("$SHARD/3", "$SHARD/4"))
    assert r.returncode == 1 and "is not [1..4]" in r.stderr, r
    r = shards("--check", wf=wf_ok.replace(' --shard "$SHARD/3"', ""))
    assert r.returncode == 1 and "exactly once" in r.stderr, r
    # a shard whose cells all run to the cap at once needs more than the limit: 20 cells of 400 s weight in 3 shards
    mj0 = mj
    mj = os.path.join(T, "sm-many.json")
    json.dump({"cells": [cell(f"m{i}") for i in range(20)]}, open(mj, "w"))
    r = shards("--check", weights={f"m{i}": 400000 for i in range(20)})
    assert r.returncode == 1 and f"worst case, above the {R.CELL_CAP_S} s limit" in r.stderr and "worst case 1925 s" in r.stdout, (r.stdout, r.stderr)
    mj = mj0
    # 13.INIX-905: the cell cap and the shard limit come from the step timeout-minutes of ci.yml, read by `shards --check`
    r = shards("--check", wf=wf_ok.replace("timeout-minutes: %d" % (R.STEP_TIMEOUT_S // 60), "timeout-minutes: 40"))
    assert r.returncode == 1 and "has timeout-minutes 40" in r.stderr, r
    r = shards("--check", wf=wf_ok.replace("        timeout-minutes: %d\n" % (R.STEP_TIMEOUT_S // 60), ""))
    assert r.returncode == 1 and "has no timeout-minutes" in r.stderr, r
    mj0 = mj
    for tv, msg in ((R.CELL_CAP_S + 1, "above the %d s cap" % R.CELL_CAP_S), (R.STEP_TIMEOUT_S, "above the %d s cap" % R.CELL_CAP_S)):
        mj = os.path.join(T, "sm-long.json")
        json.dump({"cells": [dict(cell("c0"), timeout_s=tv)] + sm[1:]}, open(mj, "w"))
        r = shards("--check")
        assert r.returncode == 1 and f"cell c0: timeout_s {tv} is {msg}" in r.stderr, (tv, r.stderr)
    mj = mj0
    r = shards("--check", weights=dict(wt, c0=R.CELL_CAP_S * 500 + 1))  # 2x the weight no longer fits under the cap
    assert r.returncode == 1 and "below twice its weight" in r.stderr, r.stderr
    r = shards("--count", "2")
    assert r.returncode == 0 and "shard 2/2" in r.stdout and "shard 3" not in r.stdout, r
    # 10.INIX-881: the cell timeout comes from the measured weight, never below the manifest value
    ct = lambda c, w: R.cell_timeout(dict(cell("t"), **c), {"t": w} if w else {})
    cap = R.CELL_CAP_S
    assert ct({}, 300000) == 900 and ct({}, 100000) == R.TIMEOUT_FLOOR_S and ct({"timeout_s": 3600}, 100000) == cap, "weight timeout"
    assert ct({"timeout_s": 500}, 300000) == 900 and ct({}, None) == R.TIMEOUT_FLOOR_S and ct({"timeout_s": 500}, None) == 500, "unweighted timeout"
    assert ct({}, 200001) == R.TIMEOUT_FLOOR_S + 1, "rounds up"
    # 13.INIX-905: an offline cell never gets more than the cap, so it times out before the CI step; a toolchain cell keeps its own limit
    assert ct({}, 567000) == cap and ct({"timeout_s": 3000}, None) == cap and R.cell_timeout(dict(cell("t"), kind="toolchain", timeout_s=3000), {}) == 3000, "cap"
    assert R.CELL_CAP_S < R.STEP_TIMEOUT_S and R.STEP_TIMEOUT_S - R.CELL_CAP_S == R.STEP_MARGIN_S, "cap below the step limit"
    # run_cell uses it: a sleeping cell times out after the weight-derived limit, and the message names that limit
    R_floor, R_fac = R.TIMEOUT_FLOOR_S, R.TIMEOUT_WEIGHT_FACTOR
    sl = dict(cell("slow"), argv=["python3", "-c", "import time; time.sleep(30)"], timeout_s=1)
    ld = os.path.join(T, "tlogs"); os.makedirs(ld, exist_ok=True)
    r1 = R.run_cell(sl, {"repo": R.REPO, "tmp": os.path.join(T, "t1"), "work": T}, ld, {"slow": 1000})
    assert r1["status"] == "fail" and r1["reason"] == "timed out after 3 s" and r1["duration_ms"] < 10000, r1
    r2 = R.run_cell(sl, {"repo": R.REPO, "tmp": os.path.join(T, "t2"), "work": T}, ld)
    assert r2["reason"] == "timed out after 1 s", r2
    # run order: heaviest first by weight (else cost_s * 1000), ties by id
    oc = [dict(cell("b"), cost_s=1), dict(cell("a"), cost_s=1), dict(cell("w"), cost_s=100), dict(cell("z"), cost_s=1)]
    ordw = sorted(oc, key=lambda c: (-R.cell_cost_ms(c, {"w": 500, "z": 5000}), c["id"]))
    assert [c["id"] for c in ordw] == ["z", "a", "b", "w"], ordw  # w: 500 ms < 1000 ms of a, b
    # shard worst case
    assert R.shard_worst_s(["t"], {"t": 1000000}) == R.CELL_CAP_S and R.shard_worst_s(["a", "b", "c", "d", "e", "f", "g", "h"], {i: 100000 for i in "abcdefgh"}) == 600
    # 13.INIX-905: toolchain shards. A leg entry is "group K/N" (or a bare group); a shard restores only the recipes of its own cells.
    assert R.parse_leg("ios 2/3") == ("ios", 2, 3) and R.parse_leg("ios:2/3") == ("ios", 2, 3) and R.parse_leg("shared") == ("shared", None, None)
    assert R.leg_name("ios", 2, 3) == "ios 2/3" and R.parse_leg(R.leg_name("watchos", 1, 1)) == ("watchos", 1, 1)
    for badleg in ("ios 0/3", "ios 4/3", "ios 1/0", "nope 1/2", "ios 1", "ios 1/2/3", "", "ios  1/2", "IOS 1/2"):
        try:
            R.parse_leg(badleg)
        except R.Error:
            continue
        raise AssertionError(f"leg {badleg!r} must be refused")
    tcm = lambda i, g, ci, **kw: dict(id=i, kind="toolchain", group=g, harness=f"scripts/zz-{g}/run.py", ci=ci, **kw)
    tcs = [tcm("big1", "ios", "x,l"), tcm("big2", "ios", "x"), tcm("big3", "ios", "x"), tcm("lite1", "ios", "x"), tcm("lite2", "ios", "z"), tcm("tiny", "ios", "l"),
           tcm("solo", "macos", "z"), dict(tcm("rt", "ios", "x"), **{"class": "apple-runtime"}), tcm("noci", "ios", None)]
    tw = {"big1": 600000, "big2": 500000, "big3": 400000, "lite1": 20000, "lite2": 20000, "tiny": 100, "solo": 5000}
    rs = {"x": 200, "l": 500, "z": 10}
    sh = R.tc_shards(tcs, "ios", tw, rs)
    ids = lambda shs: [[c["id"] for c in s] for s in shs]
    assert sorted(i for s in ids(sh) for i in s) == ["big1", "big2", "big3", "lite1", "lite2", "tiny"], "every ios CI cell once; apple-runtime and recipe-less cells never"
    assert ids(sh) == ids(R.tc_shards(list(reversed(tcs)), "ios", tw, rs)), "the manifest order moves nothing"
    assert len(sh) == 3 and all(sum(tw[c["id"]] > R.TC_HEAVY_S * 1000 for c in s) == 1 for s in sh), "three heavy cells, three shards, one each"
    assert next(s for s in ids(sh) if "tiny" in s)[0] == "big1", "a cell that shares the recipes of the big one rides with it"
    assert ids(R.tc_shards(tcs, "macos", tw, rs)) == [["solo"]] and R.tc_shards(tcs, "tvos", tw, rs) == [], "a group with one cell is one shard; a group with none has none"
    assert R.tc_time_s([], tw, rs) == 0 and R.tc_time_s([tcs[0]], tw, rs) == 700 + 600, "restore of x and l, then the 600 s cell"
    assert R.tc_time_s([tcs[1], tcs[3]], tw, rs) == 200 + 500 and R.tc_time_s([tcs[3], tcs[4]], tw, rs) == 210 + 20, "cells count max(heaviest, sum / 2)"
    legs = R.tc_legs(tcs, ["ios", "macos", "tvos"], tw, rs)
    assert legs == ["ios 1/3", "ios 2/3", "ios 3/3", "macos 1/1"], legs
    for k, s_ in enumerate(sh, 1):
        mine = R.leg_cells(tcs, f"ios {k}/3", tw, rs)
        assert sorted(c["id"] for c in mine) == sorted(ids(sh)[k - 1]) and [c["id"] for c in mine] == [c["id"] for c in tcs if c in mine], "manifest order"
        assert R.recipes_for(tcs, [f"ios {k}/3"], tw, rs) == sorted({r for c in s_ for r in c["ci"].split(",")}), "a shard restores only the recipes of its own cells"
    assert R.recipes_for(tcs, ["ios"], tw, rs) == ["l", "x", "z"] and R.recipes_for(tcs, ["ios", "macos"], tw, rs) == ["l", "x", "z"], "a bare group is every cell"
    assert R.recipes_for(tcs, ["ios 1/3", "macos 1/1"], tw, rs) == sorted({r for c in sh[0] + [tcs[6]] for r in c["ci"].split(",")}), "legs are united"
    assert "x" not in R.recipes_for(tcs, ["macos 1/1"], tw, rs), "a shard of another group restores nothing else"
    try:
        R.leg_cells(tcs, "ios 1/4", tw, rs)
    except R.Error as e:
        assert "has 3 shards now, not 4" in str(e), e
    else:
        raise AssertionError("a leg entry from an older split must be refused")
    # the commands: select prints shard entries (only of the groups a change reaches), recipes and run --group take them
    tcc = [cell(i, kind="toolchain", group="ios", ci="x" if i != "c1" else "y", harness=None) for i in ("c0", "c1", "c2")] + [dict(cell("m0", kind="toolchain", group="macos", ci="z", harness="scripts/zz-macos/run.py"))]
    tcc = [dict(c, harness=("scripts/zz-ios/" + c["id"] + ".py") if c["group"] == "ios" else c["harness"]) for c in tcc]
    tcc = [dict(c, argv=["python3", "-I", os.path.join(T, c["id"] + ".py")]) for c in tcc]
    for c in tcc:
        open(os.path.join(T, c["id"] + ".py"), "w").write(f"print('ran {c['id']}')\n")
    tcm_json = os.path.join(T, "tc.json"); json.dump({"cells": tcc}, open(tcm_json, "w"))
    tcw = os.path.join(T, "tcw.json"); json.dump({"weights_ms": {}, "toolchain_weights_ms": {"c0": 500000, "c1": 450000, "c2": 1000, "m0": 5000}, "recipe_restore_s": {"x": 100, "y": 100, "z": 10}}, open(tcw, "w"))
    sel_tc = lambda *a_, stdin="": subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "select", "--manifest", tcm_json, "--weights", tcw, *a_], input=stdin, capture_output=True, text=True)
    r = sel_tc("--all")
    assert r.returncode == 0 and json.loads(r.stdout) == ["ios 1/2", "ios 2/2", "macos 1/1"], r
    r = sel_tc(stdin="scripts/zz-macos/run.py\n")
    assert r.returncode == 0 and json.loads(r.stdout) == ["macos 1/1"], "a change in one group selects only the shards of that group"
    r = sel_tc(stdin="docs/x.md\n")
    assert r.returncode == 0 and json.loads(r.stdout) == [], r
    r = sel_tc(stdin="scripts/zz-ios/c2.py\n")
    assert r.returncode == 0 and json.loads(r.stdout) == ["ios 1/2", "ios 2/2"], "a PR selects every shard of an affected group"
    r = sel_tc("--report")
    assert r.returncode == 0 and "ios 1/2: " in r.stdout and "ios 2/2: " in r.stdout and "macos 1/1: 1 cells" in r.stdout, r.stdout
    rc_ = lambda legs: subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "recipes", legs, "--manifest", tcm_json, "--weights", tcw], capture_output=True, text=True)
    r1, r2, rall = rc_("ios 1/2"), rc_(json.dumps(["ios 2/2", "macos 1/1"])), rc_("ios")
    assert r1.stdout.split() == ["x"] and r2.stdout.split() == ["y", "z"], (r1, r2)  # c0 and its light rider c2 read x; c1 alone reads y; the macos shard reads z
    assert rall.stdout.split() == ["x", "y"], rall
    assert rc_("ios 3/2").returncode == 1 and "ERROR" in rc_("ios 3/2").stderr, "a bad entry is an error"
    tcr = [dict(c, harness=os.path.join(T, c["id"] + ".py")) for c in tcc]  # the same cells with a harness that exists
    seen_tc = []
    for k in (1, 2):
        p, so = go(tcr, "--mode", "all", "--group", f"ios {k}/2", "--weights", tcw, name=f"tcg{k}")
        assert p.returncode == 0 and f"leg ios {k}/2: " in p.stdout, p
        seen_tc.append(sorted(c["id"] for c in json.load(open(so))["cells"]))
    assert seen_tc == [["c0", "c2"], ["c1"]], seen_tc  # each cell runs in exactly one shard
    p, _ = go(tcr, "--mode", "all", "--group", "ios", "--weights", tcw, name="tcg2")
    assert p.returncode == 0 and "3 cells" in p.stdout, "a bare group runs every cell of the group"
    p, _ = go(tcr, "--mode", "all", "--group", "ios 1/3", "--weights", tcw, name="tcg3")
    assert p.returncode == 2 and "has 2 shards now, not 3" in p.stderr and not p.stdout.strip(), p
    p, _ = go(tcr, "--mode", "all", "--group", "bogus", "--weights", tcw, name="tcg4")
    assert p.returncode == 2 and "expected GROUP" in p.stderr, p
    # shards --check proves the toolchain sharding: weights, restore times, the plan and the workflow job
    tc_job = "  toolchain:\n    timeout-minutes: 45\n    strategy:\n      matrix:\n        group: ${{ fromJSON(needs.changes.outputs.legs) }}\n    steps:\n      - run: |\n" \
             "          recipes=$(python3 -I scripts/runner/run.py recipes \"$GROUP\")\n          python3 -I scripts/runner/run.py run --mode all --strict --group \"$GROUP\" --out x\n  after:\n    steps: []\n"
    wf_tc = wf_ok + tc_job
    def recipe_dir(name, scripts):  # fake scripts/ci: the `env)` branch is all the env model reads
        d = os.path.join(T, name); shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
        for r_, body in scripts.items():
            open(os.path.join(d, r_ + ".sh"), "w").write("set -eu\ncase \"${1:-}\" in\nkey) echo k ;;\n" + body + "\n*) exit 2 ;;\nesac\n")
        return d
    ci_ok = recipe_dir("ci-ok", {"x": "env) echo \"export INIX_X_ONLY='$ROOT/x' PATH='$ROOT/bin':\\\"\\$PATH\\\"\" ;;", "y": "env) echo \"export INIX_Y_ONLY='$ROOT/y'\" ;;", "z": "env)\n  echo \"export INIX_Z_ONLY='$ROOT/z'\"\n  sh \"$HERE/y.sh\" env ;;"})
    assert R.recipe_env(ci_ok, "x") == [("INIX_X_ONLY", "'$ROOT/x'", "x", False), ("PATH", "'$ROOT/bin':\\\"\\$PATH\\\"", "x", True)], R.recipe_env(ci_ok, "x")
    assert [v[0] for v in R.recipe_env(ci_ok, "z")] == ["INIX_Z_ONLY", "INIX_Y_ONLY"] and R.recipe_env(ci_ok, "z")[1][2] == "y", "a nested env call keeps its own recipe"
    assert R.recipe_env(ci_ok, "nope") is None and R.env_model(ci_ok, ["y", "x"]) == R.env_model(ci_ok, ["x", "y"]), "the order of the list moves nothing: recipes are sorted"
    def tcheck(extra=None, wf=wf_tc, cells=tcc, w=None, ci=None):
        wp = os.path.join(T, "wf-tc.yml"); open(wp, "w").write(wf)
        mp = os.path.join(T, "m-tc.json"); json.dump({"cells": [dict(cell("off0"))] + cells}, open(mp, "w"))
        doc = {"weights_ms": {"off0": 5}, "toolchain_weights_ms": {"c0": 500000, "c1": 450000, "c2": 1000, "m0": 5000}, "recipe_restore_s": {"x": 100, "y": 100, "z": 10}}
        doc.update(extra or {})
        wg = os.path.join(T, "wg-tc.json"); json.dump(doc, open(wg, "w"))
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "shards", "--check", "--manifest", mp, "--weights", wg, "--workflow", wp, "--ci-dir", ci or ci_ok], capture_output=True, text=True)
    r = tcheck()
    assert r.returncode == 0 and "ios 1/2: 2 cells" in r.stdout and "toolchain: 4 CI cells in 3 shards" in r.stdout and "workflow matches" in r.stdout, (r.stdout, r.stderr)
    assert "ios 1/2: env differs from a whole-group restore in INIX_Y_ONLY (no cell of the shard reads it)" in r.stdout, r.stdout  # shown, not an error
    # 13.INIX-905: a shard that restores fewer recipes must not change the env a cell reads (the lld cells that lost xcode-inputs' INIX_DOWNLOADS)
    ci_clash = recipe_dir("ci-clash", {"x": "env) echo \"export INIX_DOWNLOADS='$ROOT/downloads'\" ;;", "y": "env) echo \"export INIX_DOWNLOADS='$ROOT/downloads'\" ;;", "z": "env) true ;;"})
    r = tcheck(ci=ci_clash)
    assert r.returncode == 1 and "ios 1/2: a cell reads INIX_DOWNLOADS" in r.stderr and "ios 2/2: a cell reads INIX_DOWNLOADS" not in r.stderr, "only the shard that lost y's value: " + r.stderr
    r = tcheck(ci=ci_clash, cells=[dict(c, ci="x,y") if c["group"] == "ios" else c for c in tcc])
    assert r.returncode == 0, ("the cells name both recipes: every shard restores both", r.stderr)
    ci_same = recipe_dir("ci-same", {"x": "env) echo \"export INIX_DOWNLOADS='$ROOT/downloads'\" ;;", "y": "env) true ;;", "z": "env) true ;;"})
    r = tcheck(ci=ci_same)
    assert r.returncode == 1 and "ios 2/2: a cell reads INIX_DOWNLOADS" in r.stderr, "a shard with no recipe that sets a variable its cells read is refused too"
    r = tcheck(cells=[dict(c, needs=["env:INIX_Y_ONLY"]) if c["id"] == "c0" else c for c in tcc])
    assert r.returncode == 1 and "ios 1/2: a cell reads INIX_Y_ONLY" in r.stderr, "a variable a cell names in `needs` counts as read"
    r = tcheck(ci=recipe_dir("ci-empty", {}))
    assert r.returncode == 1 and "no recipe script in" in r.stderr and "x, y, z" in r.stderr, "a recipe with no script is an error"
    r = tcheck({"toolchain_weights_ms": {"c0": 500000, "c1": 450000, "m0": 5000}})
    assert r.returncode == 1 and "have no toolchain weight (toolchain_weights_ms): c2" in r.stderr, r
    r = tcheck({"toolchain_weights_ms": {"c0": 500000, "c1": 450000, "c2": 1000, "m0": 5000, "ghost": 1}})
    assert r.returncode == 1 and "are not CI toolchain cells in the manifest: ghost" in r.stderr, r
    r = tcheck({"recipe_restore_s": {"x": 100, "y": 100}})
    assert r.returncode == 1 and "no recipe_restore_s for: z" in r.stderr, r
    r = tcheck({"recipe_restore_s": {"x": 100, "y": 100, "z": 10, "q": 5}})
    assert r.returncode == 1 and "no CI cell uses: q" in r.stderr, r
    r = tcheck({"recipe_restore_s": {"x": 100, "y": 100, "z": 2000}})
    assert r.returncode == 0, "2005 s alone fits 45 minutes (2700 s) ..."
    r = tcheck({"recipe_restore_s": {"x": 100, "y": 100, "z": 2100}})
    assert r.returncode == 1 and "macos 1/1 needs 2105 s (2736 s with the 1.3 margin for the slow tail), above the 2700 s timeout" in r.stderr, "... but not with the margin for the slow tail"
    r = tcheck(wf=wf_tc.replace("timeout-minutes: 45", "timeout-minutes: 30"))
    assert r.returncode == 1 and "needs timeout-minutes of at least 45 (found 30)" in r.stderr, r
    r = tcheck(wf=wf_tc.replace("fromJSON(needs.changes.outputs.legs)", "fromJSON(needs.changes.outputs.groups)"))
    assert r.returncode == 1 and "matrix is not group:" in r.stderr, r
    r = tcheck(wf=wf_tc.replace('--group "$GROUP"', '--group ios'))
    assert r.returncode == 1 and "does not call" in r.stderr, r
    r = tcheck(wf=wf_ok)
    assert r.returncode == 1 and "no `toolchain` job" in r.stderr, r
    r = tcheck(cells=[])
    assert r.returncode == 1 and "are not CI toolchain cells in the manifest" in r.stderr, "weights without cells are stale"
    # the real repository: the weights and the workflow agree with the manifest
    # (only when the private sharded workflow with a `test` job is active)
    with open(os.path.join(R.REPO, ".github", "workflows", "ci.yml"), encoding="utf-8") as _wf_f:
        _wf_real = _wf_f.read()
    if "\n  test:\n" in _wf_real:
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "run.py"), "shards", "--check"], capture_output=True, text=True)
        assert r.returncode == 0 and "workflow matches" in r.stdout, (r.stdout, r.stderr)
    # INIX-654: no tracked path may start with an unexpanded runner placeholder (a cell argv run by hand wrote 26 files under "{tmp}/")
    g = subprocess.run(["git", "-C", R.REPO, "ls-files", "-z"], capture_output=True)
    if g.returncode == 0:
        stray = [f for f in g.stdout.decode(errors="replace").split("\0") if re.match(r"\{\w+\}", f)]
        assert not stray, f"{len(stray)} tracked path(s) start with an unexpanded placeholder, e.g. {stray[:3]}"
    assert ran == set(R.NEGATIVES), ran ^ set(R.NEGATIVES)
    print("runner selftest: ok")
finally:
    shutil.rmtree(T, ignore_errors=True)
