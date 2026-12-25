#!/usr/bin/env python3
"""mo-k8cor3: offline self-test for CI cache key stability and parallel dxinputs workflow graph.

Checks:
  1. Editing runtime/registry transport config in scripts/ci/common-transport.sh (or setting
     registry env vars) does NOT change any recipe's `key()` hash.
  2. Comment-only and blank-line edits in recipe scripts and scripts/ci/common.sh do NOT
     change `key()`.
  3. Actual build-logic edits in recipe scripts and scripts/ci/common.sh DO change `key()`.
  4. .github/workflows/ci.yml and .github/workflows/consumer-setup.yml are valid YAML,
     the consumer-setup.yml `needs:` dependency graph splits `dxinputs` into parallel jobs
     with narrow downstream dependencies, and ci.yml splits `inputs` into parallel per-recipe
     matrix jobs (stage 1 base + stage 2 dependent) with bounded per-recipe timeouts.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

try:
    import yaml  # optional: stdlib parser handles workflow checks under python3 -I
except ImportError:
    yaml = None

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
fails = []

# Representative recipes across every parallel dxinputs group (plus xcode-inputs).
RECIPES = (
    ("tauri-inputs.sh", {"INIX_TAURI_CLI": "2.12.4"}),
    ("tauri-inputs.sh", {"INIX_TAURI_CLI": "3.0.0-alpha.4"}),
    ("dxqemu-inputs.sh", {}),
    ("swiftpm-driver-inputs.sh", {}),
    ("swbuild-inputs.sh", {}),
    ("rust-inputs.sh", {}),
    ("ld64-inputs.sh", {}),
    ("xcodegen-inputs.sh", {}),
    ("cocoapods-inputs.sh", {}),
    ("protobuf-inputs.sh", {}),
    ("xcode-inputs.sh", {}),
)

DXINPUTS_JOBS = (
    "dxinputs-selftest",
    "dxinputs-toolchain",
    "dxinputs-qemu",
    "dxinputs-xcodeproj",
    "dxinputs-rust",
    "dxinputs-tauri",
    "dxinputs-xcodegen",
    "dxinputs-cocoapods",
    "dxinputs-protobuf",
)


def check(name, ok, detail=""):
    suffix = f" ({detail})" if detail else ""
    print(("ok   " if ok else "FAIL ") + name + suffix)
    if not ok:
        fails.append(name + suffix)


def copy_repo_subset(dest):
    """Copy scripts/ and .github/ into dest so recipes resolve relative repo paths locally."""
    for rel in ("scripts/ci", "scripts/sdk", "scripts/darwinuser", "scripts/swiftbuild",
                "scripts/swiftpm", "scripts/tauri-apple", "scripts/lld-arm64e",
                "scripts/xcodeproj-ingest", "scripts/cocoapods"):
        src = os.path.join(REPO, rel)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(dest, rel), symlinks=True)


def run_key(root, recipe, extra_env=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "CI_REGISTRY", "REGISTRY_"))}
    if extra_env:
        env.update(extra_env)
    p = subprocess.run(
        ["sh", os.path.join(root, "scripts/ci", recipe), "key"],
        capture_output=True,
        text=True,
        env=env,
        cwd=root,
        timeout=60,
    )
    k = p.stdout.strip()
    if p.returncode != 0 or not re.fullmatch(r"[0-9a-f]{32}", k):
        raise RuntimeError(f"{recipe} key failed: rc={p.returncode} out={k!r} err={p.stderr.strip()!r}")
    return k


def append_text(root, rel, text):
    with open(os.path.join(root, rel), "a", encoding="utf-8") as fh:
        fh.write(text)


def test_cache_keys():
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "base")
        copy_repo_subset(base)

        baseline = {}
        for recipe, extra in RECIPES:
            label = f"{recipe}:{extra.get('INIX_TAURI_CLI', '')}"
            baseline[label] = run_key(base, recipe, extra)

        # (a1) Transport env vars must not affect key().
        transport_env = {
            "INIX_CI_REGISTRY": "registry.alt.example/other",
            "INIX_CI_REGISTRY_READ": "replica.alt.example/other",
            "CI_REGISTRY_CACHE": "cache.alt.example/other",
            "REGISTRY_USER": "other-user",
            "REGISTRY_PASSWORD": "other-password",
        }
        for recipe, extra in RECIPES:
            label = f"{recipe}:{extra.get('INIX_TAURI_CLI', '')}"
            k = run_key(base, recipe, {**extra, **transport_env})
            check(f"transport env invariant: {label}", k == baseline[label])

        # (a2) Editing scripts/ci/common-transport.sh must not affect key().
        tr = os.path.join(tmp, "transport-edit")
        shutil.copytree(base, tr, symlinks=True)
        append_text(
            tr,
            "scripts/ci/common-transport.sh",
            "\nREG=registry.changed.example/inix\nORAS_EXTRA='--plain-http'\n",
        )
        for recipe, extra in RECIPES:
            label = f"{recipe}:{extra.get('INIX_TAURI_CLI', '')}"
            k = run_key(tr, recipe, extra)
            check(f"common-transport.sh edit invariant: {label}", k == baseline[label])

        # (b1) Comment-only and blank-line edits in common.sh must not affect key().
        c_only = os.path.join(tmp, "common-comment")
        shutil.copytree(base, c_only, symlinks=True)
        append_text(
            c_only,
            "scripts/ci/common.sh",
            "\n\n  # comment-only edit in common.sh\n# another comment\n   \n",
        )
        for recipe, extra in RECIPES:
            label = f"{recipe}:{extra.get('INIX_TAURI_CLI', '')}"
            k = run_key(c_only, recipe, extra)
            check(f"common.sh comment-only invariant: {label}", k == baseline[label])

        # (b2) Comment-only and blank-line edits in each recipe script must not affect key().
        r_only = os.path.join(tmp, "recipe-comment")
        shutil.copytree(base, r_only, symlinks=True)
        seen_recipes = set()
        for recipe, _ in RECIPES:
            if recipe in seen_recipes:
                continue
            seen_recipes.add(recipe)
            append_text(
                r_only,
                f"scripts/ci/{recipe}",
                "\n\n# comment-only edit in recipe\n   # indented comment\n#\n\n",
            )
        for recipe, extra in RECIPES:
            label = f"{recipe}:{extra.get('INIX_TAURI_CLI', '')}"
            k = run_key(r_only, recipe, extra)
            check(f"recipe comment-only invariant: {label}", k == baseline[label])

        # (b3) Shebang (#!) edits MUST change key() (e.g. heredoc shebang in cocoapods-inputs.sh).
        shebang_edit = os.path.join(tmp, "shebang-edit")
        shutil.copytree(base, shebang_edit, symlinks=True)
        cp_path = os.path.join(shebang_edit, "scripts/ci/cocoapods-inputs.sh")
        with open(cp_path, encoding="utf-8") as fh:
            cp_text = fh.read()
        # Replace the second #!/bin/sh (the embedded heredoc wrapper shebang) while keeping line 1 intact.
        parts = cp_text.split("#!/bin/sh")
        check("cocoapods-inputs.sh has heredoc shebang", len(parts) >= 3)
        if len(parts) >= 3:
            new_cp_text = "#!/bin/sh".join(parts[:2]) + "#!/bin/sh -e" + "#!/bin/sh".join(parts[2:])
            with open(cp_path, "w", encoding="utf-8") as fh:
                fh.write(new_cp_text)
            k_sb = run_key(shebang_edit, "cocoapods-inputs.sh", {})
            check("shebang (#!) edit invalidates: cocoapods-inputs.sh:", k_sb != baseline["cocoapods-inputs.sh:"])

        # (b4) hash_recipe_files fails non-zero when a file is missing; direct bash sourcing loads transport and unsets locals.
        p_miss = subprocess.run(
            ["sh", "-c", '. "$1" && hash_recipe_files "$2"', "_",
             os.path.join(base, "scripts/ci/common.sh"),
             os.path.join(base, "scripts/ci/does-not-exist.sh")],
            capture_output=True,
            text=True,
            timeout=30,
        )
        check("hash_recipe_files fails on missing file", p_miss.returncode != 0)

        p_bash = subprocess.run(
            ["bash", "-c",
             '. "$1" && type pack_push >/dev/null 2>&1 && [ -z "${_common_dir+x}" ] && [ -z "${_common_real+x}" ]',
             "_", os.path.join(base, "scripts/ci/common.sh")],
            capture_output=True,
            text=True,
            cwd=tmp,
            timeout=30,
        )
        check("direct bash sourcing of common.sh loads transport and unsets locals", p_bash.returncode == 0, p_bash.stderr.strip())

        # (c1) Real build-logic edit in common.sh MUST change key() for recipes that hash common.sh.
        # (protobuf-inputs.sh intentionally hashes only $SELF.)
        c_code = os.path.join(tmp, "common-code")
        shutil.copytree(base, c_code, symlinks=True)
        append_text(c_code, "scripts/ci/common.sh", "\n_selftest_common_build_change() { :; }\n")
        for recipe, extra in RECIPES:
            if recipe == "protobuf-inputs.sh":
                continue
            label = f"{recipe}:{extra.get('INIX_TAURI_CLI', '')}"
            k = run_key(c_code, recipe, extra)
            check(f"common.sh code edit invalidates: {label}", k != baseline[label])

        # (c2) Real build-logic edit in a recipe script MUST change key().
        r_code = os.path.join(tmp, "recipe-code")
        shutil.copytree(base, r_code, symlinks=True)
        for recipe in ("tauri-inputs.sh", "dxqemu-inputs.sh", "rust-inputs.sh",
                       "cocoapods-inputs.sh", "xcodegen-inputs.sh", "protobuf-inputs.sh"):
            append_text(r_code, f"scripts/ci/{recipe}", "\n: build-logic-edit\n")
            extra = {"INIX_TAURI_CLI": "2.12.4"} if recipe == "tauri-inputs.sh" else {}
            label = f"{recipe}:{extra.get('INIX_TAURI_CLI', '')}"
            k = run_key(r_code, recipe, extra)
            check(f"recipe code edit invalidates: {label}", k != baseline[label])


def _strip_yaml_comment(val):
    """Strip an unquoted trailing # comment from a YAML scalar/flow value."""
    in_s = False
    in_d = False
    for i, ch in enumerate(val):
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "#" and not in_s and not in_d and (i == 0 or val[i - 1].isspace()):
            return val[:i].strip()
    return val.strip()


def _unquote_yaml_scalar(val):
    val = _strip_yaml_comment(val)
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        return val[1:-1]
    return val


def _parse_flow_list(val):
    val = _strip_yaml_comment(val)
    if not (val.startswith("[") and val.endswith("]")):
        return None
    inner = val[1:-1].strip()
    if not inner:
        return []
    return [_unquote_yaml_scalar(item) for item in inner.split(",")]


def _parse_workflow_jobs_stdlib(path):
    """Stdlib-only parser for GitHub Actions workflow `jobs:` (job IDs, `needs:`, `strategy.matrix`)."""
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    jobs = {}
    in_jobs = False
    cur_job = None
    in_needs_block = False
    needs_indent = 0
    in_strategy = False
    in_matrix = False
    cur_matrix_key = None
    matrix_key_indent = 0

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            in_jobs = stripped == "jobs:" or stripped.startswith("jobs: #")
            cur_job = None
            in_needs_block = False
            in_strategy = False
            in_matrix = False
            cur_matrix_key = None
            continue
        if not in_jobs:
            continue

        if indent == 2:
            m = re.match(r"^([A-Za-z0-9_-]+):\s*(?:#.*)?$", stripped)
            if m:
                cur_job = m.group(1)
                jobs[cur_job] = {"needs": [], "strategy": {"matrix": {}}}
            else:
                cur_job = None
            in_needs_block = False
            in_strategy = False
            in_matrix = False
            cur_matrix_key = None
            continue

        if cur_job is None:
            continue

        if in_needs_block:
            if indent > needs_indent and stripped.startswith("- "):
                jobs[cur_job]["needs"].append(_unquote_yaml_scalar(stripped[2:]))
                continue
            in_needs_block = False

        if cur_matrix_key is not None:
            if indent > matrix_key_indent and stripped.startswith("- "):
                jobs[cur_job]["strategy"]["matrix"][cur_matrix_key].append(
                    _unquote_yaml_scalar(stripped[2:])
                )
                continue
            cur_matrix_key = None

        if indent == 4:
            in_strategy = False
            in_matrix = False
            if stripped.startswith("needs:"):
                rest = _strip_yaml_comment(stripped[len("needs:"):])
                if not rest:
                    in_needs_block = True
                    needs_indent = indent
                elif rest.startswith("["):
                    jobs[cur_job]["needs"] = _parse_flow_list(rest) or []
                else:
                    jobs[cur_job]["needs"] = _unquote_yaml_scalar(rest)
            elif stripped == "strategy:" or stripped.startswith("strategy: #"):
                in_strategy = True
            continue

        if in_strategy and indent == 6:
            in_matrix = stripped == "matrix:" or stripped.startswith("matrix: #")
            continue

        if in_matrix and indent == 8:
            m = re.match(r"^([A-Za-z0-9_-]+):(.*)$", stripped)
            if m:
                mkey = m.group(1)
                rest = _strip_yaml_comment(m.group(2))
                if not rest:
                    jobs[cur_job]["strategy"]["matrix"][mkey] = []
                    cur_matrix_key = mkey
                    matrix_key_indent = indent
                elif rest.startswith("["):
                    jobs[cur_job]["strategy"]["matrix"][mkey] = _parse_flow_list(rest) or []
                else:
                    jobs[cur_job]["strategy"]["matrix"][mkey] = _unquote_yaml_scalar(rest)

    return jobs


def _needs_set(job_def):
    needs = job_def.get("needs", [])
    if isinstance(needs, str):
        return {needs}
    return set(needs)


def test_workflows():
    for wf_rel in (".github/workflows/ci.yml", ".github/workflows/consumer-setup.yml"):
        wf_path = os.path.join(REPO, wf_rel)
        stdlib_jobs = _parse_workflow_jobs_stdlib(wf_path)
        if yaml is not None:
            with open(wf_path, encoding="utf-8") as fh:
                data = yaml.safe_load(fh)
            ok = isinstance(data, dict) and isinstance(data.get("jobs"), dict) and set(stdlib_jobs) == set(data["jobs"])
        else:
            ok = bool(stdlib_jobs)
        check(f"valid YAML: {wf_rel}", ok)

    cs_path = os.path.join(REPO, ".github/workflows/consumer-setup.yml")
    jobs = _parse_workflow_jobs_stdlib(cs_path)
    if yaml is not None:
        with open(cs_path, encoding="utf-8") as fh:
            yaml_jobs = yaml.safe_load(fh)["jobs"]
        check(
            "stdlib parser matches PyYAML needs graph",
            {j: _needs_set(d) for j, d in jobs.items()} == {j: _needs_set(d) for j, d in yaml_jobs.items()},
        )

    check("monolithic dxinputs job removed", "dxinputs" not in jobs)
    for j in DXINPUTS_JOBS:
        check(f"parallel job exists: {j}", j in jobs)
        if j in jobs:
            check(f"{j} only needs scope", _needs_set(jobs[j]) == {"scope"})

    # Every needs reference must point to an existing job ID.
    bad_refs = []
    for jname, jdef in jobs.items():
        for dep in _needs_set(jdef):
            if dep not in jobs:
                bad_refs.append((jname, dep))
    check("all consumer-setup.yml needs refer to valid jobs", not bad_refs, str(bad_refs))

    # dxinputs-tauri matrix versions match `sh scripts/ci/tauri-inputs.sh versions`.
    p = subprocess.run(
        ["sh", os.path.join(REPO, "scripts/ci/tauri-inputs.sh"), "versions"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    script_versions = p.stdout.split()
    matrix_versions = jobs["dxinputs-tauri"]["strategy"]["matrix"]["version"]
    check(
        "dxinputs-tauri matrix matches tauri-inputs.sh versions",
        matrix_versions == script_versions,
        f"matrix={matrix_versions} script={script_versions}",
    )

    # Non-Tauri jobs must never wait on Tauri/Rust/Xcodeproj/XcodeGen/CocoaPods/Protobuf inputs.
    heavy_optional = {
        "dxinputs-xcodeproj",
        "dxinputs-rust",
        "dxinputs-tauri",
        "dxinputs-xcodegen",
        "dxinputs-cocoapods",
        "dxinputs-protobuf",
    }
    for j in ("vmrtsim", "sbseed", "simgpu793", "vo789", "xcuitest787-ios", "xcuitest787-tvos", "watchvision", "darwin-only"):
        overlap = _needs_set(jobs[j]) & heavy_optional
        check(f"non-Tauri job {j} excludes optional tool inputs", not overlap, str(sorted(overlap)))

    # Narrow dependencies for sample, sample-seed, tauri, darwin-only, timing.
    check("sample excludes dxinputs-cocoapods", "dxinputs-cocoapods" not in _needs_set(jobs["sample"]))
    check("sample-seed excludes dxinputs-cocoapods", "dxinputs-cocoapods" not in _needs_set(jobs["sample-seed"]))
    check("tauri excludes dxinputs-protobuf", "dxinputs-protobuf" not in _needs_set(jobs["tauri"]))
    check("tauri excludes simroot", "simroot" not in _needs_set(jobs["tauri"]))
    check("darwin-only excludes simroot", "simroot" not in _needs_set(jobs["darwin-only"]))
    check("timing excludes dxinputs-cocoapods", "dxinputs-cocoapods" not in _needs_set(jobs["timing"]))
    check("timing excludes dxinputs-protobuf", "dxinputs-protobuf" not in _needs_set(jobs["timing"]))

    # ci-gate must depend on every parallel dxinputs-* job.
    gate_needs = _needs_set(jobs["ci-gate"])
    missing_gate = [j for j in DXINPUTS_JOBS if j not in gate_needs]
    check("ci-gate needs all parallel dxinputs-* jobs", not missing_gate, str(missing_gate))


def _ci_job_block(text, name):
    m = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  \S[^\n]*:\s*(?:#.*)?$|\Z)", text, re.M | re.S)
    return m.group(1) if m else ""


def test_ci_parallel_inputs():
    """mo-np56d7: verify ci.yml splits `inputs` into per-recipe parallel matrix stages with bounded timeouts."""
    ci_path = os.path.join(REPO, ".github/workflows/ci.yml")
    with open(ci_path, encoding="utf-8") as fh:
        ci_text = fh.read()
    jobs = _parse_workflow_jobs_stdlib(ci_path)

    inputs_blk = _ci_job_block(ci_text, "inputs")
    deps_blk = _ci_job_block(ci_text, "inputs-deps")
    tc_blk = _ci_job_block(ci_text, "toolchain")

    check("ci.yml inputs job exists", bool(inputs_blk))
    check("ci.yml inputs-deps job exists", bool(deps_blk))
    check("ci.yml has no 480-minute timeout", "timeout-minutes: 480" not in ci_text)
    check("ci.yml inputs uses dynamic matrix.include",
          "fromJSON(needs.changes.outputs.inputs_stage1)" in inputs_blk and "fail-fast: false" in inputs_blk)
    check("ci.yml inputs-deps uses dynamic matrix.include",
          "fromJSON(needs.changes.outputs.inputs_stage2)" in deps_blk and "fail-fast: false" in deps_blk)
    check("ci.yml inputs uses per-recipe timeout-minutes",
          "timeout-minutes: ${{ matrix.timeout_minutes }}" in inputs_blk
          and "timeout-minutes: ${{ matrix.timeout_minutes }}" in deps_blk)
    check("ci.yml inputs has no serial recipe for-loop",
          "for r in $(python3 -I scripts/runner/run.py recipes" not in inputs_blk
          and "for r in $(python3 -I scripts/runner/run.py recipes" not in deps_blk)
    check("ci.yml inputs skips cleanly when bundle_legs or inputs_stage1 is empty",
          "needs.changes.outputs.bundle_legs != '[]'" in inputs_blk
          and "needs.changes.outputs.inputs_stage1 != '[]'" in inputs_blk)
    check("ci.yml inputs-deps skips cleanly when inputs_stage2 is empty",
          "needs.changes.outputs.inputs_stage2 != '[]'" in deps_blk)
    check("ci.yml inputs preserves oras-replica-install.sh and registry-release-login.sh",
          "oras-replica-install.sh" in inputs_blk and "registry-release-login.sh" in inputs_blk
          and "oras-replica-install.sh" in deps_blk and "registry-release-login.sh" in deps_blk)
    check("ci.yml inputs packs lld-inputs short artefact",
          "toolchain-restore.sh pack" in inputs_blk)
    check("ci.yml inputs-deps needs changes and inputs",
          _needs_set(jobs["inputs-deps"]) == {"changes", "inputs"})
    check("ci.yml toolchain needs changes, inputs and inputs-deps",
          _needs_set(jobs["toolchain"]) == {"changes", "inputs", "inputs-deps"})
    check("ci.yml toolchain tolerates skipped inputs/inputs-deps",
          "needs.inputs.result == 'skipped'" in tc_blk
          and "needs.inputs-deps.result == 'skipped'" in tc_blk)
    check("ci.yml ci-gate needs inputs and inputs-deps",
          {"inputs", "inputs-deps"} <= _needs_set(jobs["ci-gate"]))

    # Verify every CI recipe from manifest.json has a bounded timeout and valid stage via run.py recipes --matrix.
    manifest_cells = json.load(open(os.path.join(REPO, "scripts/runner/manifest.json"), encoding="utf-8"))["cells"]
    all_recipes = sorted({
        r for c in manifest_cells
        if c["kind"] == "toolchain" and c.get("class") != "apple-runtime" and c.get("ci")
        for r in c["ci"].split(",")
    })
    all_groups = sorted({
        c["group"] for c in manifest_cells
        if c["kind"] == "toolchain" and c.get("class") != "apple-runtime" and c.get("ci")
    })
    legs_json = json.dumps(all_groups, separators=(",", ":"))
    p1 = subprocess.run(
        ["python3", "-I", os.path.join(REPO, "scripts/runner/run.py"), "recipes", legs_json, "--matrix", "--stage", "1"],
        capture_output=True, text=True, check=True, timeout=30,
    )
    p2 = subprocess.run(
        ["python3", "-I", os.path.join(REPO, "scripts/runner/run.py"), "recipes", legs_json, "--matrix", "--stage", "2"],
        capture_output=True, text=True, check=True, timeout=30,
    )
    s1 = json.loads(p1.stdout)
    s2 = json.loads(p2.stdout)
    s1_names = [e["recipe"] for e in s1]
    s2_names = [e["recipe"] for e in s2]
    check("stage 1 and stage 2 partition all CI recipes",
          sorted(s1_names + s2_names) == all_recipes and not (set(s1_names) & set(s2_names)),
          f"s1={s1_names} s2={s2_names}")
    check("xcode-inputs is stage 1 and xcode-macros-inputs is stage 2",
          "xcode-inputs" in s1_names and "xcode-macros-inputs" in s2_names)
    for entry in s1 + s2:
        tm = entry.get("timeout_minutes")
        st = entry.get("stage")
        check(f"recipe {entry['recipe']} has bounded timeout and valid stage",
              isinstance(tm, int) and 1 <= tm <= 360 and st in (1, 2),
              f"timeout={tm} stage={st}")

    # Empty legs must produce empty matrices (no error).
    pe = subprocess.run(
        ["python3", "-I", os.path.join(REPO, "scripts/runner/run.py"), "recipes", "[]", "--matrix", "--stage", "1"],
        capture_output=True, text=True, check=True, timeout=30,
    )
    check("empty bundle_legs produces empty matrix", json.loads(pe.stdout) == [])

    # Verify gate_verdict checks inputs-deps when inputs_stage2 is present.
    sys.path.insert(0, os.path.join(REPO, "scripts/runner"))
    import run as R
    base_plan = {"shards": [1], "legs": ["shared 1/1"], "bundle_legs": ["shared 1/1"], "xcodes": [], "inputs_stage2": s2}
    ok_res = {"changes": "success", "test": "success", "inputs": "success", "inputs-deps": "success",
              "toolchain": "success", "texture-oracle": "skipped"}
    check("gate_verdict passes when inputs-deps succeeds", R.gate_verdict(base_plan, ok_res)[0])
    check("gate_verdict fails when inputs-deps fails",
          not R.gate_verdict(base_plan, dict(ok_res, **{"inputs-deps": "failure"}))[0])
    empty_s2_plan = dict(base_plan, inputs_stage2=[])
    check("gate_verdict passes when inputs_stage2 empty and inputs-deps skipped",
          R.gate_verdict(empty_s2_plan, dict(ok_res, **{"inputs-deps": "skipped"}))[0])


def main():
    test_cache_keys()
    test_workflows()
    test_ci_parallel_inputs()
    if fails:
        print(f"FAIL ({len(fails)}): {fails}", file=sys.stderr)
        return 1
    print("PASS: all cache key stability and parallel dxinputs workflow checks succeeded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
