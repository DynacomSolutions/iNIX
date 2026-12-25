#!/usr/bin/env python3
"""10.INIX-909: self-test of the sparse checkout of the consumer lane jobs (CONSUMER_SPARSE in .github/workflows/consumer-setup.yml).

python3 -I scripts/ci/selftest_consumer_sparse909.py [WORKFLOW]

The lane jobs (sample, tauri, darwin-only) check out a sparse tree: docs/research/artifacts holds 202 MB in 19k files, and the lanes read only some of
them. This test fails when the pattern list and the lanes drift apart:
  1. The patterns keep every docs/research/artifacts/NAME that a file in a lane root names. A file names it as a path, as "artifacts", "NAME", or as a quoted NAME.
  2. No lane root names a folder that the patterns leave out, including nested folders.
  3. Every lane job passes the patterns, with cone mode off (the patterns are not folder names).
  4. Git agrees. A scratch repository with probe files and these patterns keeps the files the lanes read and drops the rest.
A new reference in a lane root needs its name in CONSUMER_SPARSE. Offline: needs only git.
"""
import os, re, subprocess, sys, tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# the directories whose files a lane runs or reads (check.sh and what it calls, the setup action, the Tauri, Cargo and CocoaPods steps)
ROOTS = ["examples/consumer-ci", "scripts/darwinuser", "scripts/xcodeproj-ingest", "scripts/cargo-apple", "scripts/tauri-apple", "scripts/cocoapods",
         "scripts/ci", "scripts/signing", "examples/cargo-apple-probe", "examples/tauri-apple-probe", "examples/tauri-ios-probe",
         "examples/tauri-apple-probe-v3", "examples/cocoapods-probe", ".github/actions/setup"]
LANE_JOBS = ("sample", "tauri", "darwin-only")
ART = "docs/research/artifacts"
PATH_REF = re.compile(r"research/artifacts/([A-Za-z0-9_.-]+)")
JOIN_REF = re.compile(r"""["']artifacts["']\s*,\s*["']([A-Za-z0-9_.-]+)["']""")
QUOTED_REF = re.compile(r"""["']([A-Za-z0-9_.-]+)["']""")  # os.path.join(A, "inix-701"): A holds the artifacts folder. Only names of real folders count.


def patterns(workflow):
    out, inside = [], False
    for line in open(workflow):
        if re.match(r"^  CONSUMER_SPARSE: \|\s*$", line):
            inside = True; continue
        if inside:
            m = re.match(r"^    (\S.*?)\s*$", line)
            if m:
                out.append(m.group(1))
            elif re.match(r"^  \S", line) or re.match(r"^\S", line):
                break
    return out


def lane_checkouts(workflow):
    """{job: (sparse input, cone-mode input)} of the first checkout step of each lane job."""
    text = open(workflow).read()
    jobs = {}
    for job in LANE_JOBS:
        m = re.search(r"\n  %s:\n(.*?)(?=\n  [A-Za-z0-9_-]+:\n|\Z)" % re.escape(job), text, re.S)
        if not m:
            jobs[job] = None; continue
        c = re.search(r"uses: actions/checkout@\S+[^\n]*\n((?:          [^\n]*\n|        with:\n)*)", m.group(1))
        body = c.group(1) if c else ""
        sp = re.search(r"sparse-checkout: (.*?)\s*(?:#.*)?$", body, re.M); co = re.search(r"sparse-checkout-cone-mode: (\S+)", body)
        jobs[job] = (sp.group(1) if sp else None, co.group(1) if co else None)
    return jobs


def tracked(paths):
    out = subprocess.run(["git", "ls-files", "-z", "--"] + paths, cwd=REPO, capture_output=True, check=True).stdout
    return [f.decode() for f in out.split(b"\0") if f]


SELF = "scripts/ci/selftest_consumer_sparse909.py"   # its text names the folders it checks
EXAMPLE_PATH = re.compile(r"examples/([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*)")
EXAMPLE_JOIN = re.compile(r"""["']examples["']((?:\s*,\s*["'][A-Za-z0-9_./-]+["'])+)""")


def example_folders(source):
    """Return named paths under examples/ and their parents."""
    paths = EXAMPLE_PATH.findall(source)
    for match in EXAMPLE_JOIN.finditer(source):
        parts = re.findall(r"""["']([A-Za-z0-9_./-]+)["']""", match.group(1))
        paths.append("/".join(parts))
    folders = set()
    for path in paths:
        parts = path.rstrip(".").split("/")
        folders.update("examples/" + "/".join(parts[:end]) for end in range(1, len(parts) + 1))
    return folders


def excluded_references(left_out, references):
    return [
        f"{path} is left out but {references[path][0]} names it: remove its !/{path}/ line"
        for path in left_out
        if path in references
    ]


def check_nested_references():
    """A lane reference to an excluded descendant must produce a failure."""
    excluded = "examples/asset-oracle-xcode27/t460"
    lane = "examples/consumer-ci/check.sh"
    want = [f"{excluded} is left out but {lane} names it: remove its !/{excluded}/ line"]
    for source in (
        'cat examples/asset-oracle-xcode27/t460/Assets.car',
        'os.path.join(repo, "examples", "asset-oracle-xcode27", "t460", "Assets.car")',
    ):
        refs = {path: [lane] for path in example_folders(source)}
        if excluded_references([excluded], refs) != want:
            return ["nested exclusion negative test missed a lane reference"]
    refs = {path: [lane] for path in example_folders("cat examples/asset-oracle-xcode27/t4600/Assets.car")}
    if excluded_references([excluded], refs):
        return ["nested exclusion matched a sibling folder"]
    return []


def referenced(files):
    """Map named artefacts and example folders to the files that name them."""
    arts, ex = {}, {}
    for f in files:
        try:
            t = open(os.path.join(REPO, f), errors="ignore").read()
        except OSError:
            continue
        for rx in (PATH_REF, JOIN_REF, QUOTED_REF):
            for m in rx.finditer(t):
                arts.setdefault(m.group(1).rstrip("."), []).append(f)
        for folder in example_folders(t):
            ex.setdefault(folder, []).append(f)
    return arts, ex


def git_view(pats, probes):
    """The probe paths that a real git keeps in a sparse working tree with these patterns (non-cone)."""
    with tempfile.TemporaryDirectory() as d:
        def git(*a):
            subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", d, *a], check=True, capture_output=True)
        git("init", "-q", ".")
        for p in probes:
            os.makedirs(os.path.dirname(os.path.join(d, p)), exist_ok=True); open(os.path.join(d, p), "w").write("x")
        git("add", "-A"); git("commit", "-q", "-m", "probe")
        git("config", "core.sparseCheckout", "true")
        os.makedirs(os.path.join(d, ".git", "info"), exist_ok=True)
        with open(os.path.join(d, ".git", "info", "sparse-checkout"), "w") as f:
            f.write("\n".join(pats) + "\n")
        git("read-tree", "-mu", "HEAD")
        return {p for p in probes if os.path.exists(os.path.join(d, p))}


def run(workflow):
    bad = check_nested_references()
    pats = patterns(workflow)
    if not pats or pats[0] != "/*":
        bad.append("CONSUMER_SPARSE is missing or does not start with /*")
    for job, v in lane_checkouts(workflow).items():
        if v is None:
            bad.append(f"job {job}: not found")
        elif v[0] != "${{ env.CONSUMER_SPARSE }}" or v[1] != "false":
            bad.append(f"job {job}: its checkout must pass sparse-checkout: ${{{{ env.CONSUMER_SPARSE }}}} and sparse-checkout-cone-mode: false, not {v}")
    kept = {p[len("/" + ART + "/"):] for p in pats if p.startswith("/" + ART + "/") and not p.startswith("!")}
    left_out = [p[2:].rstrip("/") for p in pats if p.startswith("!/examples/")]
    top = {f.split("/")[3] for f in tracked([ART])}
    arts, ex = referenced([f for f in tracked(ROOTS) if f != SELF])
    # 1. the artefacts the lanes read stay
    for n, fs in sorted(arts.items()):
        if n in top and n not in kept:
            bad.append(f"{ART}/{n} is read by {fs[0]} but CONSUMER_SPARSE leaves it out: add /{ART}/{n}")
    # a kept name that no lane names any more only costs bytes: report it, do not fail
    stale = sorted(n for n in kept if n not in arts)
    # 2. no left-out example folder is named by a lane root
    bad.extend(excluded_references(left_out, ex))
    # 3. git agrees
    probes = [f"{ART}/{n}/x" for n in sorted(kept)] + [f"{ART}/zz-not-read/x", f"{ART}/zz-not-read/d/y", f"{ART}/inix-top-file.txt",
              "docs/research/note.md", "docs/consumer-ci.md", "examples/consumer-ci/check.sh", "scripts/ci/common.sh", ".github/workflows/consumer-setup.yml",
              "examples/asset-oracle-xcode27/t/x", "TASKS.md"] + [f"{e}/t/x" for e in left_out]
    seen = git_view(pats, probes)
    for p in probes:
        want = not (p.startswith(f"{ART}/zz-not-read/") or p == f"{ART}/inix-top-file.txt" or any(p.startswith(e + "/") for e in left_out))
        if (p in seen) != want:
            bad.append(f"git {'drops' if want else 'keeps'} {p} with CONSUMER_SPARSE")
    print(f"consumer-sparse909 self-test: {len(pats)} patterns, {len(kept)} artefact names kept, {len(left_out)} example folders left out, "
          f"{len([n for n in arts if n in top])} names read by the lane roots" + (f" (kept but not read: {', '.join(stale)})" if stale else "") + ": " + ("PASS" if not bad else "FAIL"))
    for b in bad:
        print("  " + b)
    return 0 if not bad else 1


def main():
    wf = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO, ".github/workflows/consumer-setup.yml")
    return run(wf)


if __name__ == "__main__":
    sys.exit(main())
