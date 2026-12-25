#!/usr/bin/env python3
"""6.INIX-051: x86-64 Linux scaffold runner and result collector.

  python3 -I scripts/runner/run.py run --mode offline --out results.json      # what a release run of CI runs: every offline cell (13.INIX-933: a push to main runs the cells its changed files reach)
  python3 -I scripts/runner/run.py run --mode offline --changed FILES --out results.json   # pull requests: only the cells the changed files reach (13.INIX-621)
  python3 -I scripts/runner/run.py run --mode offline --shard K/N --out results.json      # one of N balanced shards of the offline cells (10.INIX-878)
  python3 -I scripts/runner/run.py shards [--count N] [--check]                # print the shards, or check them against the manifest, the weights and ci.yml
  python3 -I scripts/runner/run.py run --mode all [--strict] [--only ID,ID] [--jobs N] --out results.json
  python3 -I scripts/runner/run.py run --mode all --strict --group "ios 1/3" --out results.json   # one CI leg: shard 1 of 3 of the group's toolchain cells (13.INIX-905); a bare group runs all its cells
  python3 -I scripts/runner/run.py select [--all|--report] < changed-files    # CI legs to run, as a JSON list of "group K/N" shard entries (10.INIX-431, 13.INIX-905)
  python3 -I scripts/runner/run.py plan [--base SHA|--all] [--bundles-all] < changed-files   # 13.INIX-933: the shards, legs and texture parts a run needs, as key=value lines
  python3 -I scripts/runner/run.py gate --shards J --legs J --bundle-legs J --xcodes J --result job=result ...   # 13.INIX-933: fail unless every selected job succeeded and no other ran
  python3 -I scripts/runner/run.py recipes LEGS                                # input recipes of the legs (a JSON list or a comma list of "group K/N" or bare groups)
  python3 -I scripts/runner/run.py check results.json                         # collector: reject tampered or inconsistent files
  python3 -I scripts/runner/run.py check results.json --attested-repo OWNER/REPO  # also require a CI build-provenance attestation (gh attestation verify)
  python3 -I scripts/runner/run.py evidence results.json --out evidence.json  # evidence-v1 record from a results file

Cells come from scripts/runner/manifest.json. Exit codes: 0 all cells pass (skips allowed unless --strict), 1 a cell failed (named on stderr)
or the collector rejected a file, 2 manifest or harness error (a missing harness is an error, never a skip).
13.INIX-621: cells run in parallel, --jobs of them at a time (default: the CPUs of the cgroup quota, cpu.max, so a runner pod never runs more
than its CPU limit), slowest first by the measured weight (else cost_s); each cell gets its own {tmp}. --changed runs only the cells whose footprint a
changed file touches (see footprints()); the results file then carries a `selection` block and says it is partial.
10.INIX-878: --shard K/N splits the cells (after the --mode filter) into N shards by longest-processing-time-first on the measured durations in
scripts/runner/shard-weights.json, and runs shard K. The split covers every cell, so it never depends on --changed; --changed then selects within
the shard. A shard run is partial: its results file carries a `shard` block and yields no passing evidence record. `shards --check` proves that
the shards cover every offline cell once, that the weights name no stale cell and that the `test` job in ci.yml runs shards 1..N.
10.INIX-881: a cell may run up to 3 times its measured weight, and never less than its timeout_s (default 600 s). This holds in every run mode.
13.INIX-905: an offline cell never runs longer than CELL_CAP_S, the step limit of ci.yml less STEP_MARGIN_S. `shards --check` reads that step limit and fails
when STEP_TIMEOUT_S differs, when a manifest timeout_s is above the cap, when a cell would get less than twice its weight, or when a shard needs more than the cap
in the worst case (3x weights, 4 CPUs). The cap covers offline cells only. A toolchain cell keeps its own timeout.
13.INIX-905: the toolchain cells of a group split into shards of about 10 minutes (restore plus cells), by their measured weight and the restore cost of
their input recipes (the toolchain_weights_ms and recipe_restore_s of shard-weights.json). A shard restores only the recipes of its own cells. `shards --check`
also proves the toolchain shards: every CI cell once, every weight present, one heavy cell at most per shard, and the ci.yml job names the legs it must.
Standard library only. Schema: schemas/runner-results-v1.schema.json (checked by a Go test in schemas/).
"""
import argparse, ast, concurrent.futures, fnmatch, hashlib, json, os, platform, re, shutil, subprocess, sys, tempfile, time, tokenize, io

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runtime as RT  # noqa: E402  (10.INIX-053 apple-runtime class)

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SHA = lambda b: hashlib.sha256(b).hexdigest()
EMPTY = SHA(b"")
UTC = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
# Negative cases proven by scripts/runner/selftest.py (cell runner-selftest); the evidence record cites them.
NEGATIVES = {
    "neg-failing-harness": ("a failing harness fails the run and names the cell", "FAIL cell"),
    "neg-missing-harness": ("a manifest cell whose harness file is absent is an error", "missing harness"),
    "neg-skip-is-explicit": ("a cell without its toolchain is skipped with a reason, and --strict fails it", "skipped"),
    "neg-tampered-result": ("a results file edited after writing is rejected by the collector", "digest mismatch"),
    "neg-inconsistent-result": ("an edited file with a recomputed digest but a pass cell with a non-zero exit is rejected", "exit code"),
    "neg-log-tamper": ("a cell log that no longer matches output_sha256 is rejected", "log hash"),
    "neg-forged-digest": ("a results file edited with a recomputed digest has no matching CI attestation and is rejected", "attestation"),
    "neg-unattested-result": ("a self-consistent results file that CI never attested is rejected", "attestation"),
    "neg-partial-not-evidence": ("a PR-scoped (partial) run is marked partial, cannot hide a cell it did not run, and yields no passing evidence record", "partial"),
    "neg-selection-unknown-path": ("a changed file that no cell footprint names runs every cell; a runner change runs every cell (not a manifest cell change or the shard weights)", "every cell"),
    "neg-parallel-fail": ("a failing or timed-out cell among parallel cells fails the run, and parallel cells do not share {tmp}", "FAIL cell"),
}


GROUPS = ("ios", "tvos", "macos", "watchos", "visionos", "shared")
# Shared inputs force every CI leg: the runner, the SDK scripts and pins, the shared CI scripts and this workflow (10.INIX-431).
# 13.INIX-905: toolchain-cache.sh and blob-fetch.sh restore xcode-inputs for every toolchain shard, so they force every leg too.
# 10.INIX-893: a scripts/ci/selftest_*.py file is an offline self-test that no toolchain leg reads, so it is not shared (it still reaches cells by footprint).
# Recipe scripts (scripts/ci/*-inputs.sh) and non-toolchain helpers in scripts/ci/ are handled by select_groups() below: a recipe only selects the groups whose cells list it,
# and consumer-only or standalone CI scripts select no toolchain leg. Unknown files under scripts/ci/ stay shared (fail-closed).
# The manifest and the shard weights are handled by manifest_delta() and weights_delta() below, not by this pattern alone.
CI_NON_SHARED = re.compile(
    r"^scripts/ci/("
    r"selftest_[^/]*\.py|"
    r"[^/]*-inputs\.sh|"
    r"toolchains\.lock|toolchain_tree\.py|pip-build\.txt|"
    r"check_oss_hygiene\.py|consumer-setup-scope\.py|cocoapods_lock\.py|dispatch_contract\.py|mac_parity_regression\.py|no_mac_runners\.py|workflow-ref-check\.py|xcode_newer\.py|"
    r"root-unpack\.sh|simroot-layout\.sh|swift-pod-prep\.sh|layerstream\.py|numpy-(requirements|wheels)\.txt"
    r")$"
)
RECIPE_EXTRA_FILES = {
    "scripts/ci/toolchains.lock": ("toolchains-inputs", "xcode-lanes-inputs"),
    "scripts/ci/toolchain_tree.py": ("toolchains-inputs", "xcode-lanes-inputs"),
    "scripts/ci/pip-build.txt": ("lld-inputs", "x1-inputs"),
}
RECIPE_DEPS = {
    "toolchains-inputs": ("toolchains-inputs", "xcode-lanes-inputs"),
    "xcode-inputs": ("xcode-inputs", "xcode-macros-inputs"),
}
# mo-np56d7: per-recipe timeout-minutes and build stage for the parallel `inputs` matrix in ci.yml.
# Stage 1 recipes have no build-time dependency on another recipe's OCI bundle.
# Stage 2 recipes read a stage-1 recipe's bundle during `build` (xcode-macros-inputs reads xcode-inputs' Swift toolchain).
RECIPE_TIMEOUT_MIN = {
    "dxqemu-inputs": 60,
    "lld-inputs": 120,
    "toolchains-inputs": 10,
    "x1-inputs": 120,
    "xcode-inputs": 360,
    "xcode-lanes-inputs": 90,
    "xcode-macros-inputs": 60,
}
RECIPE_STAGE = {
    "dxqemu-inputs": 1,
    "lld-inputs": 1,
    "toolchains-inputs": 1,
    "x1-inputs": 1,
    "xcode-inputs": 1,
    "xcode-lanes-inputs": 1,
    "xcode-macros-inputs": 2,
}
SHARED_INPUTS = re.compile(r"^(scripts/(runner|sdk)/|scripts/ci/|\.github/workflows/ci\.yml$|\.github/actions/setup/(toolchain-cache|blob-fetch)\.sh$)")
# 13.INIX-621: a change to the runner itself or to this workflow runs every offline cell; prose (*.md) that no cell names runs none.
RUNNER_INPUTS = re.compile(r"^(scripts/runner/|\.github/workflows/ci\.yml$)")
MANIFEST_REL = "scripts/runner/manifest.json"
WEIGHTS_REL = "scripts/runner/shard-weights.json"  # 10.INIX-893: it moves shard balance and cell timeouts only, so weights_delta() selects the cells whose timeout moves
PROSE = re.compile(r"(^|/)[^/]+\.md$")
# Repository paths in literal strings, joins and explicit script file globs.
REF_CHAR = r"[\w.@+-]"
REF_PART = rf"{REF_CHAR}+"
REF_MAGIC = r"""(?:[*?]|\[!?(?:\][^]/\s'"]*|[^]/\s'"]+)\])"""
REF_FILE_CHAR = rf"(?:{REF_CHAR}|{REF_MAGIC})"
REF_FILE_GLOB = rf"{REF_CHAR}*{REF_MAGIC}{REF_FILE_CHAR}*"
REF_ROOT = r"scripts|examples|schemas|docs|cmd|internal"
REF_LIT = re.compile(rf"(?<![\w.-])(scripts(?:/{REF_PART})*/{REF_FILE_GLOB}|(?:{REF_ROOT})(?:/{REF_PART})+)")
JOIN_PART = rf"""\s*,\s*["']{REF_PART}["']"""
JOIN_GLOB = rf"""\s*,\s*["']{REF_FILE_GLOB}["']"""
REF_JOIN = re.compile(rf"""["']((?:{REF_ROOT}|\.\.)["'](?:(?:{JOIN_PART})+(?:{JOIN_GLOB})?|{JOIN_GLOB}))""")
SCAN_EXT = (".py", ".sh", ".json", ".swift", ".c", ".m", ".txt", ".toml", ".plist")


def cpu_limit():
    """CPUs this process may use: the cgroup v2 quota (cpu.max, the runner pod's CPU limit) capped by the affinity mask."""
    n = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    try:
        q, p = open("/sys/fs/cgroup/cpu.max").read().split()[:2]
        if q != "max":
            n = min(n, int(q) // int(p))
    except (OSError, ValueError):
        pass
    return max(1, n)


def top2(path):
    """scripts/<dir> of a path under scripts/, else None."""
    p = path.split("/")
    return "/".join(p[:2]) if len(p) > 2 and p[0] == "scripts" else None


TOKEN = re.compile(r"[\w.@+-]+")
CODE_EXT = (".py", ".sh")
# Code that loads a module by a computed path: the file may reach any file of the directories it names, so it reaches them all.
# Exclude `from importlib.util import find_spec`, which only probes whether a package is installed.
DYNAMIC = re.compile(r"importlib(?!\.util\s+import\s+find_spec\b)|runpy|import_module|__import__\((?![\"'])")
# Standalone CI self-tests require a specific reference. Broad directory scans skip them.
CI_SELFTEST = re.compile(r"^scripts/ci/selftest_[^/]*\.py$")


class Tree:
    """13.INIX-657: the files under scripts/ (except scripts/runner) and what each one names, so that a footprint is a set of files, not directories.
    A file names another when its text holds that file's name (`foo.py`), the stem of a .py/.sh file (`import foo`, `foo.main()`), a
    subdirectory of its own or of a scripts directory it names (the whole subtree), or a "scripts/x/y" path (a file, a subtree, or every file
    that starts with it). Only a directory in the file's search set counts: its own, and each scripts/<dir> whose name the file holds as a word.
    This over-approximates on purpose (a word in a comment is an edge); a computed import (importlib, runpy) reaches every file of the search set."""
    def __init__(self, repo):
        self.repo = repo
        self.files, self.kids, self.memo = set(), {}, {}
        for root, subs, fs in os.walk(os.path.join(repo, "scripts")):
            subs[:] = [x for x in subs if x not in ("__pycache__", ".build") and not (root == os.path.join(repo, "scripts") and x == "runner")]
            for f in fs:
                self.files.add(os.path.relpath(os.path.join(root, f), repo))
        self.under = {}  # directory -> every file below it
        for f in self.files:
            p = f.split("/")
            for i in range(1, len(p)):
                self.under.setdefault("/".join(p[:i]), set()).add(f)
        for d, fs in self.under.items():  # directory -> {word: files}: each child by name, a code file also by stem, a subdirectory by name with its subtree
            k = self.kids.setdefault(d, {})
            for f in fs:
                rest = f[len(d) + 1:].split("/")
                if len(rest) > 1:
                    k.setdefault(rest[0], set()).add(f)
                else:
                    k.setdefault(rest[0], set()).add(f)
                    if rest[0].endswith(CODE_EXT):
                        k.setdefault(rest[0].rsplit(".", 1)[0], set()).add(f)

    def resolve(self, r):
        """Files a repository path names: itself, the subtree below it, or (for a prefix of a longer name) every file that starts with it."""
        r = r.rstrip("/")
        if r in self.files:
            return {r}
        if r in self.under:
            return set(self.under[r])
        return {f for f in self.files if f.startswith(r)} if r.count("/") >= 2 else set()

    def resolve_reference(self, r):
        """Resolve an explicit script path or file glob. Broad references skip standalone CI self-tests."""
        directory, name = os.path.split(r)
        if re.fullmatch(REF_FILE_GLOB, name):
            return {p for p in self.under.get(directory, ())
                    if os.path.dirname(p) == directory and fnmatch.fnmatchcase(os.path.basename(p), name)}
        return {p for p in self.resolve(r) | self.resolve(r.rstrip("."))
                if not CI_SELFTEST.match(p) or p == r.rstrip(".")}

    @staticmethod
    def code(f, text):
        """(text with comments and docstrings blanked, imported module words, string-literal strings, whether the text parsed). Prose is not a reference."""
        if not f.endswith(".py"):
            keep = "\n".join(l for l in text.split("\n") if not l.lstrip().startswith("#"))
            return keep, set(), [], False
        try:
            tree = ast.parse(text)
            lines = text.split("\n")
            for t in tokenize.generate_tokens(io.StringIO(text).readline):
                if t.type == tokenize.COMMENT:
                    lines[t.start[0] - 1] = lines[t.start[0] - 1][:t.start[1]]
        except (SyntaxError, ValueError, tokenize.TokenError):
            return text, set(), [], False
        imps, strs, docs = set(), [], set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                imps |= {w for a in n.names for w in a.name.split(".")}
            elif isinstance(n, ast.ImportFrom):
                imps |= {w for w in (n.module or "").split(".") if w} | {a.name for a in n.names}
            elif isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
                docs.add(id(n.value))
                if n.lineno != n.end_lineno:
                    for i in range(n.lineno - 1, n.end_lineno):
                        lines[i] = ""
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
                strs.append(n.value)
        return "\n".join(lines), imps, strs, True

    def edges(self, f):
        """(files f names, other repository path prefixes f names)."""
        if f in self.memo:
            return self.memo[f]
        out, lits = set(), set()
        try:
            text = open(os.path.join(self.repo, f), errors="replace").read() if f.endswith(SCAN_EXT) else ""
        except OSError:
            text = ""
        text, imps, strs, parsed = self.code(f, text)
        d = top2(f) or "scripts"
        words, stems = set(), set(imps)  # words match a file or subdirectory by its name; stems also a .py/.sh file without its extension
        if parsed:
            # A bare string ("evidence") is a stem only where the file builds module file names (t + ".py", f"{t}.sh", "%s.py"); a path ("bundle/check") always is.
            computed = any(re.search(r"^\.(py|sh)$|^[^/\s]*[{%][^/\s]*\.(py|sh)$", v) for v in strs)
            for v in strs:
                comps = {c for c in re.split(r"[\s/\\,:=;]+", v) if c}
                words |= comps
                if len(comps) == len(re.split(r"[/\\]+", v.strip("/\\"))) and (computed or "/" in v.strip("/\\")):
                    stems |= comps
        else:
            words = set(TOKEN.findall(text))
            stems = words if f.endswith(".py") else set()
        search = {os.path.dirname(f), d} | {x for x in ("scripts/" + t for t in words | imps if t != "runner") if x in self.under}
        refs = []
        for m in REF_LIT.finditer(text):
            refs.append((m.group(1), "sys.path" in text[text.rfind("\n", 0, m.start()) + 1:text.find("\n", m.end())]))
        for m in REF_JOIN.finditer(text):
            parts = [x for x in re.findall(rf"""["']({REF_FILE_CHAR}+)["']""", m.group()) if x != ".."]
            if m.group(1).startswith("..") and parts and "scripts/" + parts[0] in self.under:
                parts = ["scripts"] + parts  # join(HERE, "..", "bundle"); join(HERE, "..", "..", "examples", "x") stays examples/x
            if len(parts) > 1 and parts[0] != "scripts" and re.fullmatch(REF_FILE_GLOB, parts[-1]):
                if len(parts) == 2 and not m.group(1).startswith(".."):
                    continue
                parts.pop()
            if parts:
                refs.append(("/".join(parts), "sys.path" in text[text.rfind("\n", 0, m.start()) + 1:text.find("\n", m.end())]))
        for r, on_path in refs:
            if r.startswith("scripts"):
                if on_path and r.rstrip("/") in self.under:
                    search.add(r.rstrip("/"))  # sys.path.insert(0, join(HERE, "..", "bundle")): a directory to import from, not a dependency of its own
                else:
                    out |= self.resolve_reference(r)
            elif os.path.exists(os.path.join(self.repo, r.split("/")[0])):
                lits.add(r)
        for x in sorted(search):
            k = self.kids.get(x, {})
            for t in words | stems:
                directory = x + "/" + t
                if t in k and (t in stems or "." in t or directory in self.under):
                    out |= {p for p in k[t] if not (p.startswith(directory + "/") and CI_SELFTEST.match(p))}
                elif t in words and x == os.path.dirname(f) and re.fullmatch(r"[*?\w.-]*\*[*?\w.-]*\.(py|sh|patch)", t):
                    for n in fnmatch.filter(k, t):
                        out |= k[n]
            if DYNAMIC.search(text):
                out |= {p for p in self.under.get(x, set()) if not CI_SELFTEST.match(p)}
        self.memo[f] = (out - {f}, lits)
        return self.memo[f]


_TREE = {}


def tree(repo=None):
    repo = repo or REPO
    if repo not in _TREE:
        _TREE[repo] = Tree(repo)
    return _TREE[repo]


def footprints(cells, repo=None):
    """{cell id: path prefixes}. A cell's footprint is its harness file, every file that one names (transitively, see Tree), the other
    repository paths all of them and the cell's argv name, and the cell's `inputs` list. scripts/runner is never expanded: it names every
    file, and a change to it runs every cell anyway.
    13.INIX-631: prose (*.md) counts only when it is cited by a reached file in the harness's own directory; a note cited in the docstring of
    a file elsewhere is not an input. An `inputs` entry under a scanned path narrows it: inputs ["docs/research/evidence"] drops a bare
    "docs/research" that a join(HERE, "../../docs/research") gave.
    13.INIX-657: reach is by file, not by scripts directory: a change to scripts/assets/watchcar.py reaches the cells that run it or something
    that names it, not every cell whose harness merely names scripts/assets."""
    T = tree(repo)
    out = {}
    for c in cells:
        harness = c["harness"]
        inputs = set(c.get("inputs", []))
        own = top2(harness) or "scripts"
        roots = ({harness} if harness in T.files else T.resolve(harness) if harness in T.under else set())  # a harness may be a directory (unittest discover)
        argv_lits = set()
        for a in c["argv"]:
            for r in REF_LIT.findall(a):
                if r.startswith("scripts"):
                    roots |= T.resolve_reference(r)
                else:
                    argv_lits.add(r)
        seen, todo, lits = set(), sorted(roots), set(argv_lits)
        while todo:
            f = todo.pop()
            if f in seen:
                continue
            seen.add(f)
            imp, ls = T.edges(f)
            todo += imp - seen
            lits |= ls if top2(f) == own else {r for r in ls if not PROSE.search(r)}
        lits = {r for r in lits if not any(i.startswith(r.rstrip("/") + "/") for i in inputs)} | inputs
        out[c["id"]] = sorted(seen | lits | ({harness} if harness not in T.files and harness not in T.under else set()))
    return out


def delta_from(base_text, head_text):
    """10.INIX-893: ids of the cells that two manifest texts differ in (added or changed; a removed cell selects nothing), or None when
    the old behaviour must stand: a text that does not parse, or any difference outside `cells`."""
    try:
        old, new = json.loads(base_text), json.loads(head_text)
        if {k: v for k, v in old.items() if k != "cells"} != {k: v for k, v in new.items() if k != "cells"}:
            return None
        before = {c["id"]: c for c in old["cells"]}
        return {c["id"] for c in new["cells"] if before.get(c["id"]) != c}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def manifest_delta(base, path=None):
    """Cell ids the head manifest (`path`) changed against the manifest at git revision `base`, or None (no base, unreadable base or head,
    a change outside `cells`): then a manifest change selects everything."""
    if not base:
        return None
    try:
        old = subprocess.run(["git", "show", f"{base}:{MANIFEST_REL}"], cwd=REPO, capture_output=True, text=True, check=True).stdout
        return delta_from(old, open(path or os.path.join(REPO, MANIFEST_REL)).read())
    except (OSError, subprocess.SubprocessError):
        return None


def weights_delta(base, cells, path=None):
    """Ids of the cells whose timeout (cell_timeout) differs between the weights at git revision `base` and the head weights file, or
    None (no base, unreadable file): then a weights change selects everything. A weights change alters nothing else a cell does,
    except the toolchain shard plan (plan_delta)."""
    if not base:
        return None
    try:
        old = subprocess.run(["git", "show", f"{base}:{WEIGHTS_REL}"], cwd=REPO, capture_output=True, text=True, check=True).stdout
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        try:
            tmp.write(old)
            tmp.close()
            before = load_weights(tmp.name)
        finally:
            os.unlink(tmp.name)
        after = load_weights(path or WEIGHTS)
    except (OSError, subprocess.SubprocessError, Error):
        return None
    return {c["id"] for c in cells if cell_timeout(c, before) != cell_timeout(c, after)}


def plan_delta(base, cells, path=None):
    """13.INIX-905: the groups whose toolchain shard plan differs between the toolchain_weights_ms and recipe_restore_s at git revision `base` and the head weights
    file (same cells), or None (no base, unreadable file): then a weights change selects everything. weights_delta() sees only the cell timeouts, not these."""
    if not base:
        return None
    try:
        old = subprocess.run(["git", "show", f"{base}:{WEIGHTS_REL}"], cwd=REPO, capture_output=True, text=True, check=True).stdout
        tw0, rs0 = toolchain_from(json.loads(old), f"{base}:{WEIGHTS_REL}")
        tw1, rs1 = load_toolchain(path or WEIGHTS)
    except (OSError, subprocess.SubprocessError, ValueError, Error):
        return None
    ids = lambda sh: [[c["id"] for c in s] for s in sh]
    return {g for g in GROUPS if ids(tc_shards(cells, g, tw0, rs0)) != ids(tc_shards(cells, g, tw1, rs1))}


def apply_delta(changed, delta, wdelta=None):
    """(changed files that force every cell or leg, cell ids the manifest and weights changes hit). The manifest drops out of the forcing
    files when `delta` is known and the weights file when `wdelta` is known (10.INIX-893)."""
    rest = [f for f in changed if not (delta is not None and f == MANIFEST_REL) and not (wdelta is not None and f == WEIGHTS_REL)]
    hit = (delta or set()) if MANIFEST_REL in changed else set()
    return rest, hit | ((wdelta or set()) if WEIGHTS_REL in changed else set())


def select_cells(cells, changed, repo=None, delta=None, wdelta=None, always=True):
    """(cells to run, why). A runner or workflow change, or a changed file that no footprint names (other than prose and a file under
    scripts/ that exists and that no cell reaches), runs every cell; runner-selftest always runs, so the negatives behind the evidence record
    are proven in every run. 10.INIX-893: a manifest change with a known `delta` selects the cells in it and the cells that name the manifest
    in their `inputs` (the ones that read it whole); a weights change with a known `wdelta` selects the cells whose timeout it moves.
    Without a delta, each runs every cell. 13.INIX-933: always=False drops that always-in cell (the `plan` command: a change that reaches no cell starts no shard)."""
    forcing, added = apply_delta(changed, delta, wdelta)
    if any(RUNNER_INPUTS.match(f) for f in forcing):
        return cells, "the runner or the CI workflow changed: every cell"
    fp = footprints(cells, repo)
    T = tree(repo)
    hit, unknown = set(added), []
    for f in changed:
        if f == WEIGHTS_REL and wdelta is not None:
            continue
        by = {i for i, ps in fp.items() if any(f.startswith(p) for p in ps)}
        if not by and not PROSE.search(f) and f not in T.files and not (f == MANIFEST_REL and delta is not None):  # a manifest change with a delta needs no reader
            unknown.append(f)
        hit |= by
    if unknown:
        return cells, f"{unknown[0]} is in no cell footprint: every cell"
    return [c for c in cells if c["id"] in hit or (always and c["id"] == "runner-selftest")], f"{len(changed)} changed files"


class Error(Exception):
    pass


DEFAULT_WEIGHT_MS = 30000  # a cell with no measured weight counts as this many ms when shards are balanced
WEIGHTS = os.path.join(REPO, "scripts/runner/shard-weights.json")
WORKFLOW = os.path.join(REPO, ".github/workflows/ci.yml")


TIMEOUT_FLOOR_S = 600  # a cell without timeout_s in the manifest may run this long (13.INIX-905: lowered from 1200, the cap below now binds)
STEP_TIMEOUT_S = 1200  # 13.INIX-905: the `timeout-minutes` of the "Python self-tests" step in ci.yml, in seconds. `shards --check` fails when they differ
STEP_MARGIN_S = 100  # the runner needs this long after the last cell to write its results and for `run.py check`, so no cell may reach the step limit
CELL_CAP_S = STEP_TIMEOUT_S - STEP_MARGIN_S  # no offline cell runs longer: a hung cell fails by name before the step dies
TIMEOUT_WEIGHT_FACTOR = 3  # a cell may run this many times its measured median before it times out (10.INIX-881)
CI_CPUS = 4  # the CPU limit of the CI test pod: the cells of a shard share these CPUs


def cell_timeout(cell, weights, cap=CELL_CAP_S):
    """Seconds a cell may run: its manifest timeout_s (or TIMEOUT_FLOOR_S), raised to TIMEOUT_WEIGHT_FACTOR times its measured weight, and for an
    offline cell never above `cap` (CELL_CAP_S), so the cell times out before the CI step does (13.INIX-905)."""
    base = cell.get("timeout_s", TIMEOUT_FLOOR_S)
    w = (weights or {}).get(cell["id"])
    t = base if w is None else max(base, -(-TIMEOUT_WEIGHT_FACTOR * w // 1000))
    return min(t, cap) if cell.get("kind") == "offline" else t


def cell_cost_ms(cell, weights):
    """Run-order weight in ms: the measured weight, else the manifest cost_s."""
    w = (weights or {}).get(cell["id"])
    return w if w is not None else cell.get("cost_s", 0) * 1000


def shard_worst_s(shard, weights, cap=CELL_CAP_S):
    """Worst case in seconds for one shard: the longest cell at its timeout weight (never above `cap`), or all cells at that weight shared over CI_CPUS."""
    t = [min(TIMEOUT_WEIGHT_FACTOR * weights.get(i, DEFAULT_WEIGHT_MS) / 1000, cap) for i in shard]
    return max(max(t, default=0), sum(t) / CI_CPUS)


def shard_cells(cells, n, weights, preload=None):
    """n lists of cell ids. Longest processing time first: heaviest cell (then lowest id) goes to the shard with the least load (then lowest index).
    preload: {shard number: ms of work that shard does before its cells}. Deterministic, and it depends only on the ids, the weights, the preload and n."""
    w = lambda i: weights.get(i, DEFAULT_WEIGHT_MS)
    out, load = [[] for _ in range(n)], [(preload or {}).get(k + 1, 0) for k in range(n)]
    for i in sorted(cells, key=lambda i: (-w(i), i)):
        k = min(range(n), key=lambda j: (load[j], j))
        out[k].append(i)
        load[k] += w(i)
    return out


# 13.INIX-905: toolchain shards. A `toolchain` job restores the input recipes of its cells, then runs the cells in parallel. The weights (toolchain_weights_ms) are
# the median PASS time of a cell in a leg of four parallel cells; recipe_restore_s is the time a recipe takes to restore on a CI pod. A shard takes
# restore(all recipes of its cells, summed: the pulls share the registry) + max(heaviest cell, sum of cells / TC_PAR).
TC_TARGET_S = 600  # a shard that can fit stays under this: the 10 minutes of the row
TC_HEAVY_S = 240  # a cell above this is heavy: it never shares a shard with another heavy cell
TC_PAR = 2  # the pod has 4 CPUs and the weights were taken with up to 4 cells running, so cells of a shard count as 2 in parallel
TC_SLACK_S = 30  # a light cell may join a shard that it makes this much slower than its heaviest cell alone (a recipe it adds, a few cells)
TC_TIMEOUT_MIN = 45  # the `toolchain` job of ci.yml times out at this many minutes (13.INIX-905: last 40 runs, a whole watchos leg took up to 33 minutes, shared 29)
TC_MARGIN = 1.3  # the estimates use medians: `shards --check` fails when a shard estimate times this margin is above the timeout, so the slow tail fits
DEFAULT_RESTORE_S = 120  # a recipe with no measured restore time (`shards --check` fails on it)
LEG = re.compile(r"([a-z]+)(?:[ :](\d+)/(\d+))?")


def leg_name(group, k, n):
    return f"{group} {k}/{n}"


def parse_leg(spec):
    """(group, K, N) of a CI leg entry: "ios 2/3" (also "ios:2/3"), or (group, None, None) for a bare group (every cell of the group)."""
    m = LEG.fullmatch((spec or "").strip())
    if not m or m.group(1) not in GROUPS:
        raise Error(f"leg {spec!r}: expected GROUP or GROUP K/N, GROUP one of {', '.join(GROUPS)}")
    if m.group(2) is None:
        return m.group(1), None, None
    k, n = int(m.group(2)), int(m.group(3))
    if n < 1 or not 1 <= k <= n:
        raise Error(f"leg {spec!r}: expected K/N with integers and 1 <= K <= N")
    return m.group(1), k, n


def load_toolchain(path):
    """(toolchain_weights_ms, recipe_restore_s) of the weights file. Both are empty when the file has none (a throw-away file of a test)."""
    try:
        doc = json.load(open(path))
    except (OSError, ValueError) as e:
        raise Error(f"weights {path}: {e}")
    return toolchain_from(doc, path)


def toolchain_from(doc, label):
    """(toolchain_weights_ms, recipe_restore_s) of a parsed weights document."""
    tw, rs = doc.get("toolchain_weights_ms", {}), doc.get("recipe_restore_s", {})
    for name, d in (("toolchain_weights_ms", tw), ("recipe_restore_s", rs)):
        if not isinstance(d, dict) or not all(isinstance(v, int) and v > 0 for v in d.values()):
            raise Error(f"weights {label}: {name} must map names to positive integers")
    return tw, rs


def tc_time_s(cells, tw, rs):
    """Estimated seconds of a toolchain job that runs these cells: the summed restore of their recipes, then the cells (see TC_PAR)."""
    if not cells:
        return 0.0
    w = [tw.get(c["id"], DEFAULT_WEIGHT_MS) / 1000 for c in cells]
    recipes = {r for c in cells for r in c["ci"].split(",")}
    return sum(rs.get(r, DEFAULT_RESTORE_S) for r in recipes) + max(max(w), sum(w) / TC_PAR)


def tc_shards(cells, group, tw, rs):
    """Shards of the CI cells of one group: lists of cell dicts, the slowest estimate first. Heaviest cell first; a cell goes to the shard where the job
    ends soonest, if that stays under TC_TARGET_S, or under the shard's heaviest cell alone plus TC_SLACK_S (so a shard of one big cell may take light
    riders); a heavy cell opens its own shard. Deterministic: it depends only on the cell ids, recipes, weights and restore times."""
    weight = lambda c: tw.get(c["id"], DEFAULT_WEIGHT_MS) / 1000
    heavy = lambda c: weight(c) > TC_HEAVY_S
    out = []
    for c in sorted((c for c in ci_cells(cells) if c["group"] == group), key=lambda c: (-weight(c), c["id"])):
        best = None
        for i, s in enumerate(out):
            if heavy(c) and any(heavy(x) for x in s):
                continue
            t1 = tc_time_s(s + [c], tw, rs)
            if t1 <= max(TC_TARGET_S, tc_time_s(s[:1], tw, rs) + TC_SLACK_S) and (best is None or (t1, i) < best[0]):
                best = ((t1, i), i)
        if best is None:
            out.append([c])
        else:
            out[best[1]].append(c)
    return sorted(out, key=lambda s: (-tc_time_s(s, tw, rs), min(c["id"] for c in s)))


def tc_legs(cells, groups, tw, rs):
    """Shard entries ("ios 1/3") of these groups, in group order. A group that has no CI cell has no entry."""
    out = []
    for g in groups:
        sh = tc_shards(cells, g, tw, rs)
        out += [leg_name(g, k, len(sh)) for k in range(1, len(sh) + 1)]
    return out


def leg_cells(cells, leg, tw, rs):
    """The CI cells of one leg entry. A bare group is every CI cell of the group."""
    g, k, n = parse_leg(leg)
    if k is None:
        return [c for c in ci_cells(cells) if c["group"] == g]
    sh = tc_shards(cells, g, tw, rs)
    if len(sh) != n:
        raise Error(f"leg {leg!r}: group {g} has {len(sh)} shards now, not {n}")
    return sorted(sh[k - 1], key=lambda c: [x["id"] for x in cells].index(c["id"]))  # manifest order


def parse_shard(spec):
    m = re.fullmatch(r"(\d+)/(\d+)", spec or "")
    if not m or int(m.group(2)) < 1 or not 1 <= int(m.group(1)) <= int(m.group(2)):
        raise Error(f"--shard {spec!r}: expected K/N with integers and 1 <= K <= N")
    return int(m.group(1)), int(m.group(2))


def load_preload(path):
    """13.INIX-905: {shard number: ms} from the optional `shard_preload_ms` of the weights file: work a shard does before its cells (shard 1 first builds, vets and
    tests the Go code, one process: its p90 times CI_CPUS). A weights file without the key has no preload."""
    try:
        p = json.load(open(path)).get("shard_preload_ms", {})
        p = {int(k): v for k, v in p.items()}
    except (OSError, ValueError, AttributeError) as e:
        raise Error(f"weights {path}: shard_preload_ms: {e}")
    if not all(k >= 1 and isinstance(v, int) and v > 0 for k, v in p.items()):
        raise Error(f"weights {path}: shard_preload_ms must map shard numbers to positive integers (ms)")
    return p


def load_weights(path):
    try:
        w = json.load(open(path))["weights_ms"]
    except (OSError, ValueError, KeyError) as e:
        raise Error(f"weights {path}: {e}")
    if not isinstance(w, dict) or not all(isinstance(v, int) and v > 0 for v in w.values()):
        raise Error(f"weights {path}: weights_ms must map cell ids to positive integers (ms)")
    return w


DYNAMIC_SHARDS = r"^\s*shard:\s*\$\{\{\s*fromJSON\(needs\.changes\.outputs\.shards\)\s*\}\}"


def workflow_shards(path):
    """(matrix shard list, the N of --shard "$SHARD/N") of the `test` job in ci.yml, read as text (no YAML parser in the standard library)."""
    try:
        text = open(path).read()
    except OSError as e:
        raise Error(f"workflow {path}: {e}")
    m = re.search(r"^  test:\n(.*?)(?=^  \S[^\n]*:\s*(?:#.*)?$|\Z)", text, re.M | re.S)
    if not m:
        raise Error(f"workflow {path}: no `test` job")
    job = m.group(1)
    ns = re.findall(r'--shard\s+"\$SHARD/(\d+)"', job)
    if len(ns) != 1:
        raise Error(f"workflow {path}: the `test` job must pass --shard \"$SHARD/N\" exactly once (found {len(ns)})")
    if re.search(DYNAMIC_SHARDS, job, re.M):  # 13.INIX-933: the `changes` job picks the shards that hold a selected cell, out of 1..N
        return list(range(1, int(ns[0]) + 1)), int(ns[0])
    ml = re.search(r"^\s*shard:\s*\[([^\]]*)\]", job, re.M)
    if not ml:
        raise Error(f"workflow {path}: the `test` job has no matrix shard list")
    try:
        lst = [int(x) for x in ml.group(1).split(",") if x.strip()]
    except ValueError:
        raise Error(f"workflow {path}: the matrix shard list is not integers")
    return lst, int(ns[0])


def workflow_job(path, name):
    """Text of one job of ci.yml (no YAML parser in the standard library), or an Error."""
    try:
        text = open(path).read()
    except OSError as e:
        raise Error(f"workflow {path}: {e}")
    m = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  \S[^\n]*:\s*(?:#.*)?$|\Z)", text, re.M | re.S)
    if not m:
        raise Error(f"workflow {path}: no `{name}` job")
    return m.group(1)


# 13.INIX-905: the env a leg evals. The workflow evals `scripts/ci/<recipe>.sh env` of each restored recipe in sorted order, so the last recipe that sets a variable wins
# (a PATH-like value that holds its own `$PATH` adds to the earlier value). A shard restores fewer recipes than its whole group did, so a variable can get another value. The model
# below reads the `env)` branch of each recipe script (and the recipes it calls with `sh "$HERE/x.sh" env`). A value is its recipe and its text, because `$ROOT` differs per recipe.
ENV_VALUE = r"(?:'[^']*'|\\.|[^\s'\"\\])+"
ENV_ASSIGN = rf"[A-Z][A-Z0-9_]*={ENV_VALUE}"
ENV_TOKEN = re.compile(rf'(?P<nest>sh\s+"\$HERE/(?P<name>[a-z0-9-]+)\.sh"\s+env)|(?P<exp>export\s+(?:{ENV_ASSIGN}\s*)+)')
ENV_ALWAYS = ("INIX_DOWNLOADS", "INIX_WORK")  # every leg reads these: the cells' {downloads} and {work}, and the workflow step that makes $INIX_WORK


def recipe_env(ci_dir, name, _seen=()):
    """[(var, raw value, owner recipe, adds)] that `<ci_dir>/<name>.sh env` can set, in order; None when the script is missing. `adds` is true for a value that holds its own variable."""
    try:
        text = open(os.path.join(ci_dir, name + ".sh")).read()
    except OSError:
        return None
    m = re.search(r"^env\)(.*?);;", text, re.M | re.S)
    out = []
    for t in ENV_TOKEN.finditer(m.group(1) if m else ""):
        if t.group("nest"):
            if t.group("name") not in _seen + (name,):
                out += recipe_env(ci_dir, t.group("name"), _seen + (name,)) or []
            continue
        for var, raw in re.findall(rf"({ENV_ASSIGN.split('=')[0]})=({ENV_VALUE})", t.group("exp")):
            out.append((var, raw, name, bool(re.search(rf"\\?\$\{{?{var}\b", raw))))
    return out


def env_model(ci_dir, recipes):
    """{var: value} of the env after the sorted recipes are eval'd. A value is a tuple of (recipe, text) links: one link, or a chain for a PATH-like value."""
    state = {}
    for r in sorted(recipes):
        for var, raw, owner, adds in recipe_env(ci_dir, r) or []:
            state[var] = ((owner, raw),) + (state.get(var, ()) if adds else ())
    return state


def cell_env_reads(cell):
    """Variables a cell reads: `env:` needs, {name} placeholders of its argv and needs (INIX_NAME), every INIX_ name its harness file spells, and ENV_ALWAYS."""
    out = set(ENV_ALWAYS)
    try:
        out |= set(re.findall(r"\bINIX_[A-Z0-9_]+\b", open(os.path.join(REPO, cell["harness"])).read()))
    except (OSError, KeyError, UnicodeDecodeError):
        pass  # a harness in a folder (or a throw-away test cell) has no one file to read
    for n in cell.get("needs", []):
        kind, _, val = n.partition(":")
        if kind == "env":
            out.add(val)
    for text in list(cell.get("needs", [])) + list(cell.get("argv", [])):
        out |= {"INIX_" + k.upper() for k in re.findall(r"\{(\w+)\}", text) if k not in ("repo", "tmp")}
    return out


def env_diff(ci_dir, cells, group, tw, rs):
    """[(leg, [variables whose value differs from the whole-group restore of before], [of those, the ones a cell of the shard reads])] for each shard of the group."""
    sh = tc_shards(cells, group, tw, rs)
    whole = env_model(ci_dir, {r for s in sh for c in s for r in c["ci"].split(",")})
    out = []
    for k, s in enumerate(sh, 1):
        mine = env_model(ci_dir, {r for c in s for r in c["ci"].split(",")})
        diff = sorted(v for v in set(whole) | set(mine) if whole.get(v) != mine.get(v))
        reads = set().union(*(cell_env_reads(c) for c in s))
        out.append((leg_name(group, k, len(sh)), diff, sorted(set(diff) & reads)))
    return out


def check_toolchain(a, cells):
    """13.INIX-905: the problems of the toolchain sharding (a list of messages). Prints the plan. Nothing to check when the manifest has no CI cell."""
    tw, rs = load_toolchain(a.weights)
    ci = ci_cells(cells)
    if not ci and not tw and not rs:
        return []
    bad, ids = [], [c["id"] for c in ci]
    missing = sorted(i for i in ids if i not in tw)
    if missing:
        bad.append(f"{len(missing)} CI toolchain cell(s) have no toolchain weight (toolchain_weights_ms): {', '.join(missing)}")
    stale = sorted(set(tw) - set(ids))
    if stale:
        bad.append(f"{len(stale)} toolchain weight id(s) are not CI toolchain cells in the manifest: {', '.join(stale)}")
    used = {r for c in ci for r in c["ci"].split(",")}
    if sorted(used - set(rs)):
        bad.append(f"no recipe_restore_s for: {', '.join(sorted(used - set(rs)))}")
    if sorted(set(rs) - used):
        bad.append(f"recipe_restore_s names recipes that no CI cell uses: {', '.join(sorted(set(rs) - used))}")
    total = 0
    for g in GROUPS:
        sh = tc_shards(cells, g, tw, rs)
        if not sh:
            continue
        total += len(sh)
        flat = [c["id"] for s in sh for c in s]
        if sorted(flat) != sorted(c["id"] for c in ci if c["group"] == g):
            bad.append(f"the {g} shards do not hold every CI cell of the group exactly once")
        if [[c["id"] for c in s] for s in sh] != [[c["id"] for c in s] for s in tc_shards(list(reversed(cells)), g, tw, rs)]:
            bad.append(f"the {g} shard assignment depends on the manifest order")
        for k, s in enumerate(sh, 1):
            t, name = tc_time_s(s, tw, rs), leg_name(g, k, len(sh))
            rec = sorted({r for c in s for r in c["ci"].split(",")})
            print(f"{name}: {len(s)} cells, weights {sum(tw.get(c['id'], DEFAULT_WEIGHT_MS) for c in s) / 1000:.0f} s, restore {sum(rs.get(r, DEFAULT_RESTORE_S) for r in rec)} s ({', '.join(rec)}), "
                  f"estimate {t / 60:.1f} min{' (over ' + str(TC_TARGET_S // 60) + ' min: one heavy cell)' if t > TC_TARGET_S else ''}: {', '.join(c['id'] for c in s)}")
            if sorted(c["id"] for c in leg_cells(cells, name, tw, rs)) != sorted(c["id"] for c in s):
                bad.append(f"{name}: the leg entry does not give back its cells")
            if sorted(recipes_for(cells, [name], tw, rs)) != rec:
                bad.append(f"{name}: the recipes of the leg are not those of its cells")
            if sum(tw.get(c["id"], DEFAULT_WEIGHT_MS) / 1000 > TC_HEAVY_S for c in s) > 1:
                bad.append(f"{name}: more than one heavy cell (above {TC_HEAVY_S} s)")
            top = tc_time_s(sorted(s, key=lambda c: (-tw.get(c["id"], DEFAULT_WEIGHT_MS), c["id"]))[:1], tw, rs)
            if len(s) > 1 and t > max(TC_TARGET_S, top + TC_SLACK_S):
                bad.append(f"{name}: {len(s)} cells need {t:.0f} s, more than the {TC_TARGET_S} s target and more than its heaviest cell alone ({top:.0f} s) plus {TC_SLACK_S} s")
            if t * TC_MARGIN > TC_TIMEOUT_MIN * 60:
                bad.append(f"{name} needs {t:.0f} s ({t * TC_MARGIN:.0f} s with the {TC_MARGIN} margin for the slow tail), above the {TC_TIMEOUT_MIN * 60} s timeout of the `toolchain` job")
    print(f"toolchain: {len(ci)} CI cells in {total} shards")
    ci_dir = getattr(a, "ci_dir", None) or os.path.join(REPO, "scripts/ci")
    gone = sorted(r for r in used if recipe_env(ci_dir, r) is None)
    if gone:
        bad.append(f"no recipe script in {ci_dir} for: {', '.join(gone)}")
    else:
        for g in GROUPS:
            for name, diff, reads in env_diff(ci_dir, cells, g, tw, rs):
                if diff:
                    print(f"{name}: env differs from a whole-group restore in {', '.join(diff)}" + (f" (read by its cells: {', '.join(reads)})" if reads else " (no cell of the shard reads it)"))
                if reads:
                    bad.append(f"{name}: a cell reads {', '.join(reads)}, which has another value than after a whole-group restore: add the recipe that set it to the `ci` list of the shard's cells in the manifest")
    job = workflow_job(a.workflow, "toolchain")
    if not re.search(r"^\s*group:\s*\$\{\{\s*fromJSON\(needs\.changes\.outputs\.legs\)\s*\}\}", job, re.M):
        bad.append("the `toolchain` job matrix is not group: ${{ fromJSON(needs.changes.outputs.legs) }}")
    tm = re.search(r"^\s*timeout-minutes:\s*(\d+)", job, re.M)
    if not tm or int(tm.group(1)) < TC_TIMEOUT_MIN:
        bad.append(f"the `toolchain` job needs timeout-minutes of at least {TC_TIMEOUT_MIN} (found {tm.group(1) if tm else 'none'})")
    for what in (r'run\.py recipes "\$GROUP"', r'run\.py run --mode all --strict --group "\$GROUP"'):
        if not re.search(what, job):
            bad.append(f"the `toolchain` job does not call {what.replace(chr(92), '')}")
    return bad


def workflow_step_limit(path):
    """13.INIX-905: the `timeout-minutes` of the step in the `test` job of ci.yml that runs `--shard "$SHARD/N"`, in seconds."""
    steps = re.split(r"^      - ", workflow_job(path, "test"), flags=re.M)
    hit = [s for s in steps if re.search(r'--shard\s+"\$SHARD/\d+"', s)]
    if len(hit) != 1:
        raise Error(f"workflow {path}: exactly one step of the `test` job must pass --shard (found {len(hit)})")
    t = re.search(r"^\s+timeout-minutes:\s*(\d+)\b", hit[0], re.M)
    if not t:
        raise Error(f"workflow {path}: the step that passes --shard has no timeout-minutes")
    return int(t.group(1)) * 60


def cmd_shards(a):
    mcells = [c for c in load_manifest(a.manifest) if c["kind"] == "offline"]
    cells = [c["id"] for c in mcells]
    weights = load_weights(a.weights)
    lst = None
    if a.count is None:
        lst, n = workflow_shards(a.workflow)
        if not lst:
            raise Error("the workflow's matrix shard list is empty")
        n = len(lst)
    else:
        n = a.count
    if n < 1:
        raise Error("--count must be at least 1")
    preload = load_preload(a.weights)
    shards = shard_cells(cells, n, weights, preload)
    for k, sh in enumerate(shards, 1):
        print(f"shard {k}/{n}: {len(sh)} cells, {sum(weights.get(i, DEFAULT_WEIGHT_MS) for i in sh) / 1000:.0f} s, worst case {shard_worst_s(sh, weights):.0f} s")
    raised = [(c["id"], c.get("timeout_s", TIMEOUT_FLOOR_S), cell_timeout(c, weights)) for c in mcells if cell_timeout(c, weights) > c.get("timeout_s", TIMEOUT_FLOOR_S)]
    if raised:
        print("timeouts raised by weight: " + ", ".join(f"{i} {o} -> {t} s" for i, o, t in raised))
    unweighted = sorted(i for i in cells if i not in weights)
    if unweighted:
        print(f"WARNING: {len(unweighted)} offline cells have no weight (counted as {DEFAULT_WEIGHT_MS} ms): {', '.join(unweighted)}")
    if not a.check:
        return 0
    bad = []
    flat = [i for sh in shards for i in sh]
    if sorted(flat) != sorted(cells) or len(set(flat)) != len(flat):
        bad.append("the shards do not hold every offline cell exactly once")
    if shards != shard_cells(cells, n, weights, preload):
        bad.append("the shard assignment is not deterministic")
    stale = sorted(set(weights) - set(cells))
    if stale:
        bad.append(f"{len(stale)} weight id(s) are not offline cells in the manifest: {', '.join(stale)}")  # toolchain cells weigh in toolchain_weights_ms
    step = workflow_step_limit(a.workflow)
    if step != STEP_TIMEOUT_S:
        bad.append(f"the step that passes --shard has timeout-minutes {step // 60} ({step} s), but STEP_TIMEOUT_S is {STEP_TIMEOUT_S} s")
    limit = step - STEP_MARGIN_S  # derived from the workflow, so a longer step moves the cap and the shard limit with it
    for c in mcells:
        base, eff, w = c.get("timeout_s", TIMEOUT_FLOOR_S), cell_timeout(c, weights, limit), weights.get(c["id"])
        if base > limit:
            bad.append(f"cell {c['id']}: timeout_s {base} is above the {limit} s cap (step limit {step} s less {STEP_MARGIN_S} s): the cap would cut it silently")
        if eff >= step:
            bad.append(f"cell {c['id']}: timeout {eff} s is not below the step limit {step} s")
        if w is not None and eff < 2 * w / 1000:
            bad.append(f"cell {c['id']}: timeout {eff} s under the {limit} s cap is below twice its weight ({2 * w / 1000:.0f} s)")
    for k, sh in enumerate(shards, 1):
        if shard_worst_s(sh, weights, limit) > limit:
            bad.append(f"shard {k}/{n} needs {shard_worst_s(sh, weights, limit):.0f} s in the worst case, above the {limit} s limit")
    bad += check_toolchain(a, load_manifest(a.manifest))
    wl, wn = workflow_shards(a.workflow)
    if wl != list(range(1, wn + 1)):
        bad.append(f"the `test` job matrix shard list {wl} is not [1..{wn}] (its --shard passes /{wn})")
    if a.count is not None and wn != a.count:
        bad.append(f"--count {a.count} differs from the workflow's /{wn}")
    for b in bad:
        print(f"ERROR: {b}", file=sys.stderr)
    if not bad:
        print(f"shards check: ok ({len(cells)} offline cells in {n} shards, workflow matches)")
    return 1 if bad else 0


def canon(doc):
    return json.dumps({k: v for k, v in doc.items() if k != "digest"}, sort_keys=True, separators=(",", ":")).encode()


def load_manifest(path):
    try:
        cells = json.load(open(path))["cells"]
    except (OSError, ValueError, KeyError) as e:
        raise Error(f"manifest {path}: {e}")
    seen = set()
    for c in cells:
        for k in ("id", "platform", "arch", "sdk", "harness", "kind", "argv"):
            if not c.get(k):
                raise Error(f"manifest cell {c.get('id')}: missing {k}")
        if c["kind"] not in ("offline", "toolchain") or c["id"] in seen:
            raise Error(f"manifest cell {c['id']}: bad kind or duplicate id")
        seen.add(c["id"])
        if "cost_s" in c and not (isinstance(c["cost_s"], int) and c["cost_s"] > 0):
            raise Error(f"manifest cell {c['id']}: cost_s must be a positive integer (seconds)")
        if "inputs" in c and not (isinstance(c["inputs"], list) and all(isinstance(x, str) and x and not x.startswith("/") for x in c["inputs"])):
            raise Error(f"manifest cell {c['id']}: inputs must be a list of repository path prefixes")
        bad = RT.check_cell(c)
        if bad:
            raise Error(f"manifest cell {c['id']}: {bad}")
    return cells


def ci_cells(cells):
    """The cells a CI leg may run: toolchain cells with a `ci` input recipe (scripts/ci/<recipe>-inputs.sh), never apple-runtime (those stay on workflow_dispatch)."""
    return [c for c in cells if c["kind"] == "toolchain" and c.get("class") != "apple-runtime" and c.get("ci")]


def recipes_for(cells, legs, tw=None, rs=None):
    """Distinct input recipes (a cell's `ci` is one name or a comma list) of the CI cells of these legs (10.INIX-433). A leg is a bare group
    (all its cells) or a shard entry "ios 2/3" (13.INIX-905: only the cells of that shard, so a shard restores only what its cells read)."""
    out = set()
    for leg in legs:
        out |= {r for c in leg_cells(cells, leg, tw or {}, rs or {}) for r in c["ci"].split(",")}
    return sorted(out)


def recipe_matrix(recipes, stage=None):
    """Matrix entries ({'recipe': r, 'timeout_minutes': t, 'stage': s}) for the given recipes, optionally filtered by build stage."""
    out = []
    for r in recipes:
        if r not in RECIPE_TIMEOUT_MIN or r not in RECIPE_STAGE:
            raise Error(f"recipe {r!r}: missing timeout or stage in RECIPE_TIMEOUT_MIN/RECIPE_STAGE")
        s = RECIPE_STAGE[r]
        if stage is not None and s != stage:
            continue
        out.append({"recipe": r, "timeout_minutes": RECIPE_TIMEOUT_MIN[r], "stage": s})
    return out


def select_groups(cells, changed, every=False, delta=None, wdelta=None, tdelta=None):
    """Legs to run. A cell's footprint is the top two path components of its harness (scripts/<dir>); a shared input or `every` selects all.
    A recipe script (scripts/ci/<name>-inputs.sh) or its helper selects only the groups whose cells list that recipe in `ci`.
    10.INIX-893: a manifest change with a known `delta` selects the groups of the cells in it, and a weights change with a
    known `wdelta` the groups of the cells whose timeout it moves. 13.INIX-905: a weights change also selects the groups in `tdelta`, the groups whose
    toolchain shard plan it changes (toolchain_weights_ms, recipe_restore_s). The caller passes no `wdelta` when it cannot tell `tdelta`."""
    cells = ci_cells(cells)
    weights_changed = WEIGHTS_REL in changed
    changed, added = apply_delta(changed, delta, wdelta)
    if every or any(SHARED_INPUTS.match(f) and not CI_NON_SHARED.match(f) for f in changed):
        return sorted({c["group"] for c in cells}, key=GROUPS.index)
    hit_recipes = set()
    for f in changed:
        if f in RECIPE_EXTRA_FILES:
            hit_recipes.update(RECIPE_EXTRA_FILES[f])
        elif f.startswith("scripts/ci/") and f.endswith("-inputs.sh") and "/" not in f[len("scripts/ci/"):]:
            r = f[len("scripts/ci/"):-len(".sh")]
            hit_recipes.update(RECIPE_DEPS.get(r, (r,)))
    hit = {
        c["group"] for c in cells
        if c["id"] in added
        or any(f.startswith("/".join(c["harness"].split("/")[:2]) + "/") for f in changed)
        or bool(hit_recipes & set((c.get("ci") or "").split(",")))
    }
    if weights_changed and wdelta is not None:
        hit |= (tdelta or set()) & {c["group"] for c in cells}
    return sorted(hit, key=GROUPS.index)


# 13.INIX-933: what a run needs, from the changed files. The `changes` job of ci.yml calls `plan` once per pull request and per push to main, and every other job
# starts only when its part of the plan is not empty. `gate` (the ci-gate job) holds the same plan, so a leg that was not selected may be skipped and a selected one may not.
# Paths the `go build, vet and test` step of shard 1 reads: the Go code, the Go tests' fixtures (their "../x" and "examples/x" literals) and the runner.
GO_INPUTS = re.compile(r"^(.*\.go$|go\.(mod|sum)$|inix\.json$|(cmd|internal|schemas|evidence)/|examples/(ios-ipados-lab|xcodeproj-fixtures|xcodeproj-multi|asset-oracle|shared-core|visionos-lab|tvos-lab|watch-companion|ios-extensions|macos-lab)/|"
                       r"docs/research/(evidence/|artifacts/inix-(051|182|408)-)|scripts/(runner|coverage|asc-upload|bundle|ios-lab|launch-static|sdk|signing|xcodeproj-ingest)/|scripts/darwinuser/simdevice\.sh$|\.github/workflows/ci\.yml$)")
# The swift-build and SwiftPM line check of shard 1 (swb_rules_check.py, swb_specs.py) reads the ingest rules.
SWB_INPUTS = re.compile(r"^(scripts/xcodeproj-ingest/|\.github/workflows/ci\.yml$)")
# `run.py shards --check` (shard 1) reads the manifest, the weights, the runner and the workflow.
SHARDCHECK_INPUTS = re.compile(r"^(scripts/runner/|\.github/workflows/ci\.yml$)")
# The texture oracle: every version reads the pinned sources, the recipe and the fixtures; a version also reads its own committed Apple output.
TEXTURE_XCODES = ("27", "26", "27.1")
TEXTURE_COMMON = re.compile(r"^(scripts/texture-native/(?!cases2[67]\.json$)|scripts/ci/(texture-inputs|common|common-transport|oras-replica|oras-replica-install|registry-credential|registry-rate)\.sh$|"
                            r"\.github/(actions/setup/blob-fetch\.sh|scripts/registry-release-login\.sh|workflows/ci\.yml)$|examples/texture-(fixtures|lab)/|docs/research/artifacts/inix-(528|545|584)/(?!oracle))")
TEXTURE_BY_XCODE = {"26": re.compile(r"^(scripts/texture-native/cases26\.json$|docs/research/artifacts/inix-(528/oracle/|584/oracle-xcode26/))"),
                    "27": re.compile(r"^(scripts/texture-native/cases27\.json$|docs/research/artifacts/inix-(528|545)/oracle-xcode27/)")}
TEXTURE_BY_XCODE["27.1"] = TEXTURE_BY_XCODE["27"]  # 4.INIX-606: 27.1 is the 27.0 tool rebuilt, with the oracle of 27
BOARD_OR_DOCS = re.compile(r"^(TASKS\.md|docs/.*)$")


def texture_xcodes(changed):
    """Texture oracle parts (Xcode versions, in the job order) that these changed files reach."""
    if any(TEXTURE_COMMON.match(f) for f in changed):
        return list(TEXTURE_XCODES)
    return [v for v in TEXTURE_XCODES if any(TEXTURE_BY_XCODE[v].match(f) for f in changed)]


PACKED_TEST_LIMIT_S = 600  # Runwarden's 10-minute target, using the existing slow-tail estimate.


def test_checks(changed):
    return tuple(any(r.match(f) for f in changed) for r in (GO_INPUTS, SWB_INPUTS, SHARDCHECK_INPUTS))


def test_shard_plan(offline, picked, shards, weights, preload, checks):
    """Return the test shards and, when consolidation fits, the exact cells to run on shard 1."""
    partitions = shard_cells([c["id"] for c in offline], shards, weights, preload)
    selected = {c["id"] for c in picked}
    chosen = [k for k, ids in enumerate(partitions, 1) if selected.intersection(ids) or (k == 1 and any(checks))]
    if len(chosen) < 2:
        return chosen, set()
    # Each selected fixed shard also runs the runner self-test if it owns that cell.
    if any("runner-selftest" in partitions[k - 1] for k in chosen):
        selected.add("runner-selftest")
    setup_s = preload.get(1, 0) / (1000 * CI_CPUS) if checks[0] else 0
    if len(selected) < len(offline) and setup_s + shard_worst_s(sorted(selected), weights) <= PACKED_TEST_LIMIT_S:
        return [1], selected
    return chosen, set()


def ci_plan(cells, changed, shards, weights, preload, tw, rs, delta=None, wdelta=None, tdelta=None, odelta=None, bundles_all=False):
    """The plan of one run, a dict. changed=None means a full run (a release, or a base that cannot be used): everything. Otherwise only what the changed files reach:
    `legs` the toolchain shards, `bundle_legs` the legs whose input bundles the `inputs` job makes sure of (on main: every leg unless only the board or docs changed, because
    the bundle key of a recipe hashes files that no cell footprint names, and a consumer pinned to a main commit needs that commit's bundle), `shards` the test shards that hold
    a selected cell (shard 1 also when its Go, swift-build or shard checks apply), `packed` when shard 1 can run the exact same cells alone, and `xcodes` the texture oracle parts."""
    offline = [c for c in cells if c["kind"] == "offline"]
    all_legs = tc_legs(cells, select_groups(cells, [], True), tw, rs)
    if changed is None:
        return {"full": True, "legs": all_legs, "bundle_legs": all_legs, "shards": list(range(1, shards + 1)), "xcodes": list(TEXTURE_XCODES),
                "go": True, "swb": True, "shardcheck": True, "packed": False}
    legs = tc_legs(cells, select_groups(cells, changed, False, delta, wdelta, tdelta), tw, rs)
    picked, _ = select_cells(offline, changed, delta=delta, wdelta=odelta, always=False)
    checks = go, swb, chk = test_checks(changed)
    chosen, packed = test_shard_plan(offline, picked, shards, weights, preload, checks)
    docs_only = bool(changed) and all(BOARD_OR_DOCS.match(f) or PROSE.search(f) for f in changed)
    return {"full": False, "legs": legs, "bundle_legs": all_legs if bundles_all and not docs_only else legs, "shards": chosen, "xcodes": texture_xcodes(changed),
            "go": go, "swb": swb, "shardcheck": chk, "packed": bool(packed)}


def gate_verdict(plan, results):
    """(ok, lines). `plan` holds the lists the `changes` job published, `results` the `needs.<job>.result` of each job. A job whose part of the plan is empty must be skipped,
    any other must have succeeded: a failed, cancelled or skipped selected job, and a job that ran when nothing selected it, fail the gate. A missing result counts as failed.
    A plan part that is missing or is not a list (the `changes` job failed) fails every job it covers. A toolchain leg without its bundle leg is a broken plan and fails `inputs`."""
    want = {"changes": "success"}
    for job, key in (("test", "shards"), ("inputs", "bundle_legs"), ("toolchain", "legs"), ("texture-oracle", "xcodes")):
        part = plan.get(key)
        want[job] = "no plan" if not isinstance(part, list) else "skipped" if part == [] else "success"
    legs, bundles = plan.get("legs"), plan.get("bundle_legs")
    if isinstance(legs, list) and isinstance(bundles, list) and not set(legs) <= set(bundles):
        want["inputs"] = "bundles for every leg"
    if "inputs_stage2" in plan:
        part = plan["inputs_stage2"]
        want["inputs-deps"] = "no plan" if not isinstance(part, list) else "skipped" if part == [] else "success"
    lines, ok = [], True
    for job, w in want.items():
        got = results.get(job, "missing")
        good = got == w
        ok = ok and good
        lines.append(f"{'ok  ' if good else 'FAIL'} {job}: {got} (wanted {w})")
    return ok, lines


def cmd_plan(a):
    cells = load_manifest(a.manifest)
    tw, rs = load_toolchain(a.weights)
    weights, preload = load_weights(a.weights), load_preload(a.weights)
    if a.shards:
        n = a.shards
    else:
        n = workflow_shards(a.workflow)[1]
    offline = [c for c in cells if c["kind"] == "offline"]
    changed = None
    if not a.all:
        changed = [l.strip() for l in sys.stdin if l.strip()]
    wd = td = od = md = None
    if changed is not None:
        md, wd, td, od = manifest_delta(a.base, a.manifest), weights_delta(a.base, cells, a.weights), plan_delta(a.base, cells, a.weights), weights_delta(a.base, offline, a.weights)
    plan = ci_plan(cells, changed, n, weights, preload, tw, rs, md, wd if td is not None else None, td, od, a.bundles_all)
    for k, v in plan.items():
        print(f"{k}={json.dumps(v, separators=(',', ':')) if not isinstance(v, bool) else str(v).lower()}")
    why = "full run" if plan["full"] else f"{len(changed)} changed files"
    print(f"summary={why}: {len(plan['shards'])} of {n} test shards, {len(plan['legs'])} toolchain legs, {len(plan['xcodes'])} texture parts, go {plan['go']}", file=sys.stderr)
    return 0


def cmd_gate(a):
    plan = {k: json.loads(v) for k, v in (("shards", a.shards), ("legs", a.legs), ("bundle_legs", a.bundle_legs), ("xcodes", a.xcodes), ("inputs_stage2", a.inputs_stage2)) if v not in (None, "")}
    results = dict(r.split("=", 1) for r in a.result)
    ok, lines = gate_verdict(plan, results)
    print("\n".join(lines))
    return 0 if ok else 1


def subst(s, ctx):
    def one(m):
        k = m.group(1)
        if k in ctx:
            return ctx[k]
        v = os.environ.get("INIX_" + k.upper())
        if not v:
            raise KeyError(k)
        return v
    return re.sub(r"\{(\w+)\}", one, s)


def missing(cell, ctx):
    """Reason the cell cannot run here, or None."""
    needs = list(cell.get("needs", []))
    if cell["argv"][0] == "systemd-run":
        needs.append("tool:systemd-run")
    for n in needs:
        kind, _, val = n.partition(":")
        try:
            if kind == "env" and not os.environ.get(val):
                return f"environment variable {val} is not set"
            if kind == "tool" and not shutil.which(val):
                return f"tool {val} not found on PATH"
            if kind == "path" and not os.path.exists(subst(val, ctx)):
                return f"path {val} does not exist"
        except KeyError as e:
            return f"environment variable INIX_{str(e.args[0]).upper()} is not set"
    return None


def run_cell(cell, ctx, logdir, weights=None):
    base = {k: cell[k] for k in ("id", "platform", "arch", "sdk", "harness", "kind")}
    t0 = time.time()
    base.update(started_utc=UTC(t0), **{"class": cell.get("class", "portable")})
    rt = base["class"] == "apple-runtime"
    bad = RT.preflight(cell, REPO) if rt else None  # a wrong artefact is rejected even where no Apple host exists
    if bad:
        return dict(base, command=cell["argv"], status="fail", exit_code=-1, duration_ms=0, output_sha256=EMPTY, reason=bad)
    why = missing(cell, ctx)
    if why is None:
        try:
            argv = [subst(a, ctx) for a in cell["argv"]]
        except KeyError as e:
            why = f"environment variable INIX_{str(e.args[0]).upper()} is not set"
    if why:
        return dict(base, command=cell["argv"], status="skipped", exit_code=-1, duration_ms=0, output_sha256=EMPTY, reason=why)
    cwd = os.path.join(REPO, cell.get("cwd", "."))
    os.makedirs(ctx["tmp"], exist_ok=True)
    env = dict(os.environ, INIX_TEST_TMPDIR=ctx["tmp"])
    run = [sys.executable if a == "python3" and i == 0 else a for i, a in enumerate(argv)]
    reason, code = None, -1
    limit = cell_timeout(cell, weights)
    try:
        p = subprocess.run(run, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit)
        out, code = p.stdout, p.returncode
        if code:
            reason = f"exit code {code}"
    except subprocess.TimeoutExpired as e:
        out, reason = e.stdout or b"", f"timed out after {limit} s"
    except OSError as e:
        out, reason = b"", f"cannot execute: {e}"
    open(os.path.join(logdir, cell["id"] + ".log"), "wb").write(out)
    record = None
    if rt and not reason:
        record, reason = RT.parse_record(cell, out)
    r = dict(base, command=cell["argv"], status="fail" if reason else "pass", exit_code=code,
             duration_ms=int((time.time() - t0) * 1000), output_sha256=SHA(out))
    if reason:
        r["reason"] = reason
    if record:
        r["runtime"] = dict(record, target_os=cell["runtime"]["target_os"], target_model=cell["runtime"]["target_model"])
    return r


def git(*a):
    return subprocess.run(["git", "-c", "safe.directory=*", "-C", REPO, *a], capture_output=True, text=True, check=True).stdout.strip()


def build(cells, mode, strict, selection=None, shard=None):
    doc = {"schema_version": "runner-results-v1", "created_utc": UTC(time.time()),
           "host": {"os": platform.system(), "arch": platform.machine(), "kernel": platform.release()},
           "source": {"revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
           "mode": mode, "strict": strict, "cells": cells}
    if selection:
        doc["selection"] = selection
    if shard:
        doc["shard"] = shard
    doc["summary"] = {s: sum(c["status"] == s for c in cells) for s in ("pass", "fail", "skipped")}
    doc["digest"] = SHA(canon(doc))
    return doc


def cmd_run(a):
    cells = load_manifest(a.manifest)
    if a.mode == "offline":
        cells = [c for c in cells if c["kind"] == "offline"]
    shard = None
    weights = load_weights(a.weights)
    scope = cells  # 13.INIX-933: --changed judges a changed file against every cell of the mode, not only the cells of this shard or leg, so all shards agree with `plan`
    if a.packed and (a.mode != "offline" or a.changed is None or not a.shard or a.group or a.only):
        raise Error("--packed requires --mode offline, --changed and --shard, without --group or --only")
    if a.shard and not a.packed:
        if a.group:
            raise Error("--shard cannot be combined with --group")
        k, n = parse_shard(a.shard)
        total = len(cells)
        mine = set(shard_cells([c["id"] for c in cells], n, weights, load_preload(a.weights))[k - 1])  # over every cell, so --changed never moves a cell
        cells = [c for c in cells if c["id"] in mine]
        shard = {"index": k, "count": n, "cells": len(cells)}
        print(f"shard {k}/{n}: {len(cells)} of {total} cells", flush=True)
    if a.group:
        tw, rs = load_toolchain(a.weights)
        cells = leg_cells(cells, a.group, tw, rs)  # 13.INIX-905: a bare group is every CI cell, "ios 2/3" the cells of that shard
        if not cells:
            raise Error(f"no CI cells in leg {a.group}")
        print(f"leg {a.group}: {len(cells)} cells: {', '.join(c['id'] for c in cells)}", flush=True)
    if a.only:
        want = a.only.split(",")
        unknown = [w for w in want if w not in {c["id"] for c in cells}]
        if unknown:
            raise Error(f"{'not in shard ' + a.shard if shard else 'unknown cell(s) in this mode'}: {', '.join(unknown)}")
        cells = [c for c in cells if c["id"] in want]
    selection = None
    if a.changed is not None:
        changed = [l.strip() for l in (sys.stdin if a.changed == "-" else open(a.changed)) if l.strip()]
        picked, why = select_cells(scope, changed, delta=manifest_delta(a.base, a.manifest), wdelta=weights_delta(a.base, scope, a.weights), always=not a.packed)
        if a.packed:
            k, n = parse_shard(a.shard)
            chosen, packed = test_shard_plan(scope, picked, n, weights, load_preload(a.weights), test_checks(changed))
            if not packed or chosen != [k]:
                raise Error("this selection does not match the packed test shard")
            picked = [c for c in scope if c["id"] in packed]
            print(f"packed shard {k}: {len(picked)} offline cells", flush=True)
        picked = [c for c in cells if c in picked]
        if len(picked) < len(cells):
            selection = {"partial": True, "reason": why, "changed_files": len(changed), "selected": len(picked),
                         "not_run": sorted(c["id"] for c in cells if c not in picked)}
            print(f"PARTIAL run: {len(picked)} of {len(cells)} cells ({why}); a release run runs every cell", flush=True)
        else:
            print(f"full run: {why}", flush=True)
        cells = picked
    for c in cells:  # fail before running anything
        if not os.path.exists(os.path.join(REPO, c["harness"])):
            raise Error(f"missing harness for cell {c['id']}: {c['harness']}")
    jobs = max(1, min(a.jobs or int(os.environ.get("INIX_RUNNER_JOBS") or 0) or cpu_limit(), len(cells)))
    logdir = a.logs or a.out + ".logs"
    os.makedirs(logdir, exist_ok=True)
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="inix-runner-") as tmp:
        work = os.environ.get("INIX_WORK") or os.path.join(tmp, "work")
        order_w = dict(load_toolchain(a.weights)[0], **weights)  # 13.INIX-905: the toolchain weights order a leg's cells, they set no timeout
        order = sorted(cells, key=lambda c: (-cell_cost_ms(c, order_w), c["id"]))  # slowest first, so the last cell to start is a short one
        def one(c):  # each cell its own {tmp}: two cells writing {tmp}/x would race (assets-parity141 and its -xcode27 twin)
            r = run_cell(c, {"repo": REPO, "tmp": os.path.join(tmp, c["id"]), "work": work}, logdir, weights)
            print(f"{r['status'].upper():7} {r['id']} ({r['duration_ms']} ms){' - ' + r['reason'] if 'reason' in r else ''}", flush=True)
            return r
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            done = dict(zip([c["id"] for c in order], pool.map(one, order)))
        res = [done[c["id"]] for c in cells]  # results in manifest order, whatever order they finished in
    print(f"{len(res)} cells, {jobs} at a time, {time.time() - t0:.0f} s wall clock", flush=True)
    doc = build(res, a.mode, a.strict, selection, shard)
    json.dump(doc, open(a.out, "w"), indent=1, sort_keys=True)
    open(a.out, "a").write("\n")
    bad = [c["id"] for c in res if c["status"] == "fail" or (a.strict and c["status"] == "skipped")]
    for i in bad:
        print(f"FAIL cell {i}", file=sys.stderr)
        lp = os.path.join(logdir, i + ".log")  # CI shows only the console, so the tail of a failing cell's log goes there
        if os.path.isfile(lp):
            print(f"--- {i}: last lines of {os.path.basename(lp)}\n" + "\n".join(open(lp, errors="replace").read().splitlines()[-30:]) + "\n---", flush=True)
    s = doc["summary"]
    print(f"{s['pass']} pass, {s['fail']} fail, {s['skipped']} skipped{' (PARTIAL: ' + str(len(selection['not_run'])) + ' cells not run)' if selection else ''}; {a.out}")
    return 1 if bad else 0


def cmd_select(a):
    cells = load_manifest(a.manifest)
    tw, rs = load_toolchain(a.weights)
    if a.report:
        tc = [c for c in cells if c["kind"] == "toolchain"]
        for g in GROUPS:
            gc = [c for c in tc if c["group"] == g and c.get("class") != "apple-runtime"]
            print(f"{g}: {sum(bool(c.get('ci')) for c in gc)} of {len(gc)} toolchain cells have a CI input recipe")
            for k, sh in enumerate(tc_shards(cells, g, tw, rs), 1):  # 13.INIX-905: the legs a run of this group has
                print(f"  {g} {k}/{len(tc_shards(cells, g, tw, rs))}: {len(sh)} cells, about {tc_time_s(sh, tw, rs) / 60:.1f} min")
        print(f"runtime unverified: {sum(c.get('class') == 'apple-runtime' for c in tc)} apple-runtime cells run only on workflow_dispatch, never in this gate")
        return 0
    wd, td = weights_delta(a.base, cells, a.weights), plan_delta(a.base, cells, a.weights)
    groups = select_groups(cells, [l.strip() for l in sys.stdin if l.strip()], a.all, manifest_delta(a.base, a.manifest), wd if td is not None else None, td)
    print(json.dumps(tc_legs(cells, groups, tw, rs)))  # 13.INIX-905: every shard of each affected group, as "group K/N"
    return 0


def cmd_recipes(a):
    legs = json.loads(a.legs) if a.legs.startswith("[") else a.legs.split(",")
    tw, rs = load_toolchain(a.weights)
    recipes = recipes_for(load_manifest(a.manifest), legs, tw, rs)
    if a.matrix:
        print(json.dumps(recipe_matrix(recipes, a.stage), separators=(",", ":")))
    else:
        print("\n".join(recipes))
    return 0


def check_doc(doc, logdir=None):
    """Collector. Raises Error on any inconsistency."""
    try:
        if doc["schema_version"] != "runner-results-v1" or doc["digest"] != SHA(canon(doc)):
            raise Error("digest mismatch")
        cells = doc["cells"]
        if len({c["id"] for c in cells}) != len(cells):
            raise Error("duplicate cell ids")
        if not cells and not (doc.get("selection") or {}).get("not_run") and (not isinstance(doc.get("shard"), dict) or doc["shard"].get("cells") != 0):
            raise Error("no cells or duplicate cell ids")  # 10.INIX-893: no cells is valid only for a partial run that names the cells it left out, or an empty preloaded shard
        for c in cells:
            i, st = c["id"], c["status"]
            if not re.fullmatch(r"[0-9a-f]{64}", c["output_sha256"]):
                raise Error(f"cell {i}: bad output_sha256")
            if st == "pass" and (c["exit_code"] != 0 or "reason" in c):
                raise Error(f"cell {i}: pass with exit code {c['exit_code']}")
            if st == "fail" and not c.get("reason"):
                raise Error(f"cell {i}: fail without reason")
            if st == "skipped" and not (c.get("reason") and c["exit_code"] == -1 and c["output_sha256"] == EMPTY):
                raise Error(f"cell {i}: skipped without reason")
            if c.get("class") == "apple-runtime" and st == "pass" and not all(c.get("runtime", {}).get(k) for k in ("os_version", "device_model", "artefact_sha256")):
                raise Error(f"cell {i}: apple-runtime pass without OS version, device model and artefact hash")
            if st not in ("pass", "fail", "skipped"):
                raise Error(f"cell {i}: bad status")
            if logdir and st != "skipped":
                p = os.path.join(logdir, i + ".log")
                if not os.path.exists(p) or SHA(open(p, "rb").read()) != c["output_sha256"]:
                    raise Error(f"cell {i}: log hash mismatch")
        if doc["summary"] != {s: sum(c["status"] == s for c in cells) for s in ("pass", "fail", "skipped")}:
            raise Error("summary does not match cells")
        if doc["mode"] == "offline" and any(c["kind"] != "offline" for c in cells):
            raise Error("offline run contains toolchain cells")
        sel = doc.get("selection")
        if sel is not None:  # 13.INIX-621: a PR-scoped run names what it left out, and none of that may also appear as run
            if sel.get("partial") is not True or not sel.get("not_run") or not sel.get("reason"):
                raise Error("selection block is not a partial run with its reason and the cells not run")
            if set(sel["not_run"]) & {c["id"] for c in cells} or sel.get("selected") != len(cells):
                raise Error("selection block does not match cells (a partial run lists a cell it ran as not run)")
        sh = doc.get("shard")
        if sh is not None:  # 10.INIX-878: a shard run names its place in the split
            ok = isinstance(sh, dict) and set(sh) == {"index", "count", "cells"} and all(type(sh[k]) is int for k in sh)
            if not ok or not 1 <= sh["index"] <= sh["count"] or sh["cells"] < len(cells):
                raise Error("shard block is malformed or does not match cells")
    except (KeyError, TypeError) as e:
        raise Error(f"malformed results: {e!r}")


def verify_attestation(path, repo):
    """The digest only detects edits; a forger can recompute it. CI attests the file's sha256 (actions/attest-build-provenance),
    so a forged or foreign file has no matching signed statement. Needs gh and a token (GH_TOKEN) for the attestation API."""
    if not shutil.which("gh"):
        raise Error("attestation: gh not found on PATH")
    p = subprocess.run(["gh", "attestation", "verify", path, "--repo", repo, "--signer-workflow", repo + "/.github/workflows/ci.yml"],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if p.returncode:
        raise Error(f"attestation verification failed for {path}: {(p.stderr or p.stdout).strip()[-300:]}")


def merge_docs(docs):
    """10.INIX-408: one result per host. A cell skipped in the first file may be run by a later file (another host); each file keeps its own
    digest and logs, and is checked on its own first. A cell that ran in two files, or that no file ran, is not hidden. Returns the cells and who ran them."""
    by, src = {}, {}
    for n, d in enumerate(docs):
        for c in d["cells"]:
            old = by.get(c["id"])
            if old and old["status"] != "skipped" and c["status"] != "skipped":
                raise Error(f"cell {c['id']} ran in more than one results file")
            if not old or old["status"] == "skipped":
                by[c["id"]], src[c["id"]] = c, n
    return list(by.values()), src


def cmd_check(a):
    paths = [a.results, *a.merge]
    if a.attested_repo:  # first: nothing is parsed from a file that fails to verify
        for p in paths:
            verify_attestation(p, a.attested_repo)
    docs, dirs = [], []
    for p in paths:
        d = json.load(open(p))
        lg = a.logs if p == a.results and a.logs else p + ".logs"
        check_doc(d, lg if os.path.isdir(lg) else None)
        docs.append(d)
        dirs.append(lg)
    doc, logs = docs[0], dirs[0]
    cells, src = merge_docs(docs)
    bad = [c["id"] for c in cells if c["status"] == "fail" or (doc["strict"] and c["status"] == "skipped")]
    for i in bad:
        print(f"FAIL cell {i}", file=sys.stderr)
        lp = os.path.join(dirs[src[i]], i + ".log")  # CI shows only the console, so the tail of a failing cell's log goes there
        if os.path.isfile(lp):
            print(f"--- {i}: last lines of {os.path.basename(lp)}\n" + "\n".join(open(lp, errors="replace").read().splitlines()[-30:]) + "\n---", flush=True)
    if a.merge:
        for p, d in zip(paths, docs):
            print(f"{p}: {d['host']['os']} {d['host']['arch']}, revision {d['source']['revision'][:12]}, {d['summary']}")
        print(f"merged: {len(cells)} cells, " + ", ".join(f"{k} {sum(c['status'] == k for c in cells)}" for k in ("pass", "fail", "skipped")))
        return 1 if bad else 0
    part = doc.get("selection")
    print(f"{a.results}: consistent ({doc['summary']}){', PARTIAL run, ' + str(len(part['not_run'])) + ' cells not run' if part else ''}, logs {'verified' if os.path.isdir(logs) else 'not checked'}")
    return 1 if bad else 0


def cmd_evidence(a):
    raw = open(a.results, "rb").read()
    doc = json.loads(raw)
    check_doc(doc)
    ran = [c for c in doc["cells"] if c["status"] != "skipped"]
    tc = {k: sum(c["kind"] == "toolchain" and c["status"] == k for c in doc["cells"]) for k in ("pass", "fail", "skipped")}
    selftest_ok = any(c["id"] == "runner-selftest" and c["status"] == "pass" for c in doc["cells"])
    ids = [c["id"] for c in ran]
    part = doc.get("selection")
    ok = doc["summary"]["fail"] == 0 and not doc["source"]["dirty"] and selftest_ok and not part and not doc.get("shard")  # a partial (PR-scoped) run never yields a passing record
    na = {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "The runner executes existing harnesses and builds nothing itself."}
    ev = {"schema_version": "evidence-v1", "investigation_id": a.investigation, "created_utc": doc["created_utc"],
          "host": {"os": "Linux", "arch": "x86_64", "kernel": doc["host"]["kernel"], "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", **doc["source"]},
          "tools": [{"name": n, "version": v, "sha256": SHA(open(p, "rb").read())} for n, v, p in
                    (("python3", sys.version.split()[0], os.path.realpath(sys.executable)), ("git", git("--version"), shutil.which("git")))],
          "inputs": [],
          "commands": [{"id": c["id"], "argv": c["command"], "exit_code": c["exit_code"], "started_utc": c["started_utc"],
                        "log_sha256": c["output_sha256"], "log_sanitised": True} for c in ran],
          "outputs": [{"id": "results", "path": a.results_path, "sha256": SHA(raw)}],
          "stages": {"source_inspection": {"status": "pass" if ok else "fail", "command_ids": ids, "output_ids": ["results"], **({} if ok else {"reason": "A cell failed, the tree was dirty, the runner self-test did not pass or the run was partial or one shard."})},
                     "compile": na, "link": na, "resource_processing": na, "packaging": na, "signing": na,
                     "runtime": {**na, "reason": "Nothing is executed on an Apple platform."}, "distribution": na},
          "negative_tests": [{"id": k, "stage": "source_inspection", "description": d, "command_id": "runner-selftest", "expected_failure": f, "result": "pass" if selftest_ok else "fail"}
                             for k, (d, f) in NEGATIVES.items()],
          "coverage": [],
          "conclusion": {"result": "pass" if ok else "fail",
                         "statement": (f"PARTIAL run ({part['reason']}): {len(part['not_run'])} cells not run. " if part else "") + f"{doc['summary']['pass']} cells pass, {doc['summary']['fail']} fail, {doc['summary']['skipped']} skipped (mode {doc['mode']}{', strict' if doc.get('strict') else ''}); "
                                      f"{tc['pass']} of {sum(tc.values())} toolchain cells ran and passed on this host, {tc['skipped']} skipped with a reason. Negatives as expected: {len(NEGATIVES)}/{len(NEGATIVES)}."}}
    json.dump(ev, open(a.out, "w"), indent=1)
    open(a.out, "a").write("\n")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--mode", choices=("offline", "all"), required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--manifest", default=os.path.join(REPO, "scripts/runner/manifest.json"))
    r.add_argument("--only", default="")
    r.add_argument("--group", metavar="GROUP[ K/N]", help="only the CI cells of this group, or of shard K of N of it (apple-runtime cells excluded)")
    r.add_argument("--logs")
    r.add_argument("--strict", action="store_true", help="a skipped cell fails the run")
    r.add_argument("--jobs", type=int, default=0, help="cells at a time (default: $INIX_RUNNER_JOBS, else the CPUs of the cgroup quota)")
    r.add_argument("--shard", metavar="K/N", help="run shard K of N balanced shards of the cells (10.INIX-878)")
    r.add_argument("--packed", action="store_true", help="run the packed offline shard scheduled by plan")
    r.add_argument("--weights", default=WEIGHTS)
    r.add_argument("--changed", metavar="FILE", help="changed files, one per line ('-' for stdin): run only the cells they reach (a partial run)")
    r.add_argument("--base", metavar="SHA", help="base revision: with --changed, a manifest change selects only the cells it adds or changes (10.INIX-893)")
    sh = sub.add_parser("shards", help="print the shards, or --check them (10.INIX-878)")
    sh.add_argument("--count", type=int, help="number of shards (default: the `test` job matrix in the workflow)")
    sh.add_argument("--check", action="store_true")
    sh.add_argument("--manifest", default=os.path.join(REPO, "scripts/runner/manifest.json"))
    sh.add_argument("--weights", default=WEIGHTS)
    sh.add_argument("--workflow", default=WORKFLOW)
    sh.add_argument("--ci-dir", default=os.path.join(REPO, "scripts/ci"), help="the recipe scripts (<recipe>.sh) whose env the toolchain shards are compared on")
    sl = sub.add_parser("select")
    sl.add_argument("--manifest", default=os.path.join(REPO, "scripts/runner/manifest.json"))
    sl.add_argument("--report", action="store_true", help="print per-group CI coverage and the shards instead of the legs")
    sl.add_argument("--base", metavar="SHA", help="base revision: a manifest change selects only the groups of the cells it adds or changes (10.INIX-893)")
    sl.add_argument("--all", action="store_true", help="every group (pushes to main)")
    sl.add_argument("--weights", default=WEIGHTS)
    pl = sub.add_parser("plan", help="what a run needs, from the changed files on stdin: key=value lines for GITHUB_OUTPUT (13.INIX-933)")
    pl.add_argument("--manifest", default=os.path.join(REPO, "scripts/runner/manifest.json"))
    pl.add_argument("--weights", default=WEIGHTS)
    pl.add_argument("--workflow", default=WORKFLOW)
    pl.add_argument("--base", metavar="SHA", help="base revision of the diff: a manifest or weights change selects only the cells it moves")
    pl.add_argument("--all", action="store_true", help="a full run (a release, or no usable base): every shard, leg and texture part")
    pl.add_argument("--shards", type=int, help="number of test shards (default: the N of --shard in the `test` job of the workflow)")
    pl.add_argument("--bundles-all", action="store_true", help="push to main: make sure the input bundles of every leg exist unless only the board or docs changed")
    gt = sub.add_parser("gate", help="check the results of the jobs against the plan: a selected job must succeed, an unselected one must be skipped (13.INIX-933)")
    for k in ("shards", "legs", "bundle-legs", "xcodes", "inputs-stage2"):
        gt.add_argument("--" + k, default=None, help=f"the {k} list of the plan, JSON")
    gt.add_argument("--result", action="append", default=[], metavar="JOB=RESULT", help="the result of a job: success, failure, cancelled or skipped")
    rc = sub.add_parser("recipes", help="input recipes (scripts/ci/<name>.sh) the given legs need, one per line")
    rc.add_argument("legs", help="a JSON list of legs (groups or \"group K/N\" entries), or a comma list")
    rc.add_argument("--matrix", action="store_true", help="emit JSON list of {recipe, timeout_minutes, stage} for GitHub Actions matrix.include")
    rc.add_argument("--stage", type=int, choices=(1, 2), default=None, help="filter to recipes in the given build stage")
    rc.add_argument("--weights", default=WEIGHTS)
    rc.add_argument("--manifest", default=os.path.join(REPO, "scripts/runner/manifest.json"))
    c = sub.add_parser("check")
    c.add_argument("results")
    c.add_argument("--logs")
    c.add_argument("--merge", action="append", default=[], metavar="RESULTS", help="results of another host; its cells fill the skipped cells of the first file (10.INIX-408)")
    c.add_argument("--attested-repo", metavar="OWNER/REPO", help="require a CI attestation for the file from this repository")
    e = sub.add_parser("evidence")
    e.add_argument("results")
    e.add_argument("--out", required=True)
    e.add_argument("--results-path", default="docs/research/artifacts/inix-051-results.json")
    e.add_argument("--investigation", default="INIX-051")
    a = ap.parse_args()
    try:
        return {"run": cmd_run, "select": cmd_select, "plan": cmd_plan, "gate": cmd_gate, "shards": cmd_shards, "recipes": cmd_recipes, "check": cmd_check, "evidence": cmd_evidence}[a.cmd](a)
    except Error as ex:
        print(f"ERROR: {ex}", file=sys.stderr)
        return 2 if a.cmd == "run" else 1  # shards: 1, like check


if __name__ == "__main__":
    sys.exit(main())
