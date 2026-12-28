#!/usr/bin/env python3
"""Offline self-test for public CI workflows, cutover script, and community docs.

Checks:
  1. Every .github/public-workflows/*.yml parses as valid YAML (PyYAML if
     available, with a structural fallback parser).
  2. Each public workflow uses GitHub-hosted Ubuntu, declares explicit `permissions:`,
     and has zero forbidden internal or unsafe tokens.
  3. scripts/ci/switch-to-public-ci.sh passes `sh -n`, `--dry-run`, and an
     isolated `--apply` test inside a temporary directory.
  4. Root SECURITY.md and CONTRIBUTING.md exist and contain no internal
     hostnames, private emails, or em dashes.
"""

import base64
import glob
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
PUBLIC_WF_DIR = os.path.join(REPO, ".github", "public-workflows")
SWITCH_SH = os.path.join(REPO, "scripts", "ci", "switch-to-public-ci.sh")
SECURITY_MD = os.path.join(REPO, "SECURITY.md")
CONTRIBUTING_MD = os.path.join(REPO, "CONTRIBUTING.md")
CUTOVER_MD = os.path.join(REPO, "docs", "oss-public-ci-cutover.md")

FORBIDDEN_WORKFLOW_TOKENS = (
    "k3s-runners",
    "registry.s.dynacom.dev",
    "artifacts.dynacom.dev",
    "10.43.",
    "gha-cache.dynacom.dev",
    "pull_request_target",
    "schedule:",
    "secrets.",
)

FORBIDDEN_DOC_PATTERNS = (
    (r"\u2014", "em dash"),
    (r"registry\.s\.dynacom\.dev", "internal registry hostname"),
    (r"gha-cache\.dynacom\.dev", "internal cache hostname"),
    (r"artifacts\.dynacom\.dev", "internal artefacts hostname"),
    (r"\b10\.43\.\d+\.\d+\b", "internal cluster IP"),
    (r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "email address"),
)

fails = []


def check(name, ok, why=""):
    if not ok:
        fails.append(name)
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else ": " + why))


def parse_yaml(text):
    """Parse YAML using PyYAML when installed, or a minimal fallback validator."""
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(text)
        if not isinstance(data, dict):
            return False, "YAML root must be a mapping", None
        return True, "", data
    except ImportError:
        pass
    except Exception as exc:
        return False, f"PyYAML parse error: {exc}", None

    # Fallback check when PyYAML is not installed: reject tabs and ensure
    # top-level keys (`name:`, `on:`, `permissions:`, `jobs:`) exist.
    for lineno, line in enumerate(text.splitlines(), 1):
        if "\t" in line:
            return False, f"tab indentation on line {lineno}", None
    top_keys = set(re.findall(r"^([A-Za-z0-9_-]+)\s*:", text, flags=re.MULTILINE))
    missing = {"on", "permissions", "jobs"} - top_keys
    if missing:
        return False, f"missing top-level YAML keys: {sorted(missing)}", None
    return True, "", None


PUBLIC_RUNNERS = {"ubuntu-latest", "ubuntu-24.04-arm"}


def check_public_runners(text, parsed):
    """Only allow the two literal GitHub-hosted Linux runner labels."""
    if parsed is not None:
        jobs = parsed.get("jobs")
        if not isinstance(jobs, dict) or not jobs:
            return False, "missing or empty jobs mapping"
        for job_id, job in jobs.items():
            if not isinstance(job, dict):
                return False, f"job {job_id!r} is not a mapping"
            if str(job.get("uses", "")).startswith("./.github/workflows/"):
                continue  # a public workflow of this repository, checked on its own
            runs_on = job.get("runs-on")
            if not isinstance(runs_on, str) or runs_on not in PUBLIC_RUNNERS:
                return False, f"job {job_id!r} uses an unsupported runner {runs_on!r}"
        return True, ""

    values = []
    for line in text.splitlines():
        m = re.match(r"^\s*runs-on:\s*(.*)$", line)
        if not m:
            continue
        val = re.sub(r"\s+#.*$", "", m.group(1)).strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        values.append(val)
    if not values:
        return False, "no runs-on: entries found"
    bad = [v for v in values if v not in PUBLIC_RUNNERS]
    if bad:
        return False, f"unsupported runs-on entries: {bad!r}"
    return True, ""


def list_workflow_files(directory):
    paths = []
    for ext in ("*.yml", "*.yaml"):
        paths.extend(glob.glob(os.path.join(directory, ext)))
    return sorted(paths)


def check_public_workflows():
    for label in ("ubuntu-24x04-arm", "ubuntu-arm", "self-hosted", "[self-hosted, arm64]"):
        test = f"jobs:\n  test:\n    runs-on: {label}\n"
        check(f"reject-runner:{label}", not check_public_runners(test, None)[0] and
              not check_public_runners(test, {"jobs": {"test": {"runs-on": label}}})[0])
    wf_paths = list_workflow_files(PUBLIC_WF_DIR)
    check("public-workflows-nonempty", len(wf_paths) > 0, f"no *.yml/*.yaml files in {PUBLIC_WF_DIR}")

    for path in wf_paths:
        rel = os.path.relpath(path, REPO)
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()

        ok, why, parsed = parse_yaml(text)
        check(f"yaml-valid:{rel}", ok, why)

        runs_ok, runs_why = check_public_runners(text, parsed)
        check(f"uses-public-linux-runners:{rel}", runs_ok, runs_why)
        has_permissions = bool(re.search(r"^permissions\s*:", text, flags=re.MULTILINE))
        if parsed is not None:
            has_permissions = has_permissions and ("permissions" in parsed)
        check(f"explicit-permissions:{rel}", has_permissions, "missing top-level permissions:")

        for token in FORBIDDEN_WORKFLOW_TOKENS:
            check(
                f"no-forbidden:{rel}:{token}",
                token not in text,
                f"found forbidden token {token!r}",
            )


def check_new_version():
    """scripts/release/new-version.sh: only the answer "no such tag" makes a version new."""
    script = os.path.join(REPO, "scripts", "release", "new-version.sh")
    with tempfile.TemporaryDirectory() as tmp:
        origin, work = os.path.join(tmp, "origin"), os.path.join(tmp, "work")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
        for cmd in (["init", "-q", origin], ["-C", origin, "commit", "-q", "--allow-empty", "-m", "x"], ["-C", origin, "tag", "v1.2.3"], ["-C", origin, "tag", "v2.0.0+b1"], ["-C", origin, "tag", "v3.0.0-rc.1"], ["clone", "-q", origin, work]):
            subprocess.run(git + cmd, check=True, capture_output=True, timeout=60)
        for version, want in (("1.2.4", 0), ("1.2.3", 1), ("1.2.4-rc.1+b5", 0), ("1.2.3+fix", 1), ("2.0.0", 1), ("2.0.0+b2", 1), ("3.0.0", 0), ("3.0.0-rc.1+b", 1), ("1.2.30", 0), ("1.2", 2), ("", 2), ("*", 2), ("[0-9]*", 2), ("../x", 2), ("1.2.4\n1.2.5", 2), ("01.2.3", 2)):
            r = subprocess.run(["sh", script, version], cwd=work, capture_output=True, text=True, timeout=60)
            check(f"new-version:{version}", r.returncode == want, f"rc={r.returncode} {r.stderr!r}")
        newest = os.path.join(REPO, "scripts", "release", "newest.py")
        for version, want in (("2.0.0+b1", "true"), ("2.0.1", "true"), ("10.0.0", "true"), ("1.2.4", "false"), ("1.10.0", "false"), ("2.1.0-rc.1", "false"), ("3.0.0", "true")):
            r = subprocess.run([sys.executable, "-I", newest, version], cwd=work, capture_output=True, text=True, timeout=60)
            check(f"newest:{version}", r.returncode == 0 and r.stdout == want + "\n", f"rc={r.returncode} {r.stdout!r} {r.stderr!r}")
        subprocess.run(["git", "-C", work, "remote", "set-url", "origin", os.path.join(tmp, "gone")], check=True, timeout=60)
        r = subprocess.run([sys.executable, "-I", newest, "2.0.1"], cwd=work, capture_output=True, text=True, timeout=60)
        check("newest:unreachable-remote", r.returncode != 0 and r.stdout == "", f"rc={r.returncode} {r.stdout!r}")
        r = subprocess.run(["sh", script, "1.2.4"], cwd=work, capture_output=True, text=True, timeout=60)
        check("new-version:unreachable-remote", r.returncode == 1 and "cannot read the tags" in r.stderr, f"rc={r.returncode} {r.stderr!r}")


def check_no_release():
    """scripts/release/no-release.py: a draft of the same version stops the release, on every page, and no answer is not "none"."""
    script = os.path.join(REPO, "scripts", "release", "no-release.py")
    pages = {1: [{"id": i, "tag_name": f"v0.0.{i}", "draft": False} for i in range(100)], 2: [{"id": 200, "tag_name": "v1.2.3", "draft": True}, {"id": 201, "tag_name": "v1.2.4", "draft": False}]}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            ok = self.headers["Authorization"] == "Bearer t0k" and self.path.startswith("/repos/o/r/releases?")
            body = json.dumps(pages[int(self.path.rsplit("=", 1)[1])] if ok else {"message": "Bad credentials"}).encode()
            self.send_response(200 if ok else 401); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), H) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        env = {"PATH": os.environ["PATH"], "GITHUB_API_URL": f"http://127.0.0.1:{srv.server_port}", "GITHUB_REPOSITORY": "o/r", "GITHUB_TOKEN": "t0k"}
        for name, version, extra, want in (("new", "1.2.5", {}, "holds no release"), ("draft on page 2", "1.2.3", {}, "holds a draft of v1.2.3"), ("released", "1.2.4", {}, "holds a release v1.2.4"),
                                           ("bad token", "1.2.5", {"GITHUB_TOKEN": "x"}, "cannot read the releases")):
            r = subprocess.run([sys.executable, "-I", script, version], env={**env, **extra}, capture_output=True, text=True, timeout=60)
            check(f"no-release:{name}", (r.returncode == 0) == (name == "new") and want in r.stdout + r.stderr, f"rc={r.returncode} {r.stdout!r} {r.stderr!r}")
        srv.shutdown()


def check_image_release():
    """The release pushes the image tag that the CLI of that version runs, and the registry password is only in a private file."""
    text = open(os.path.join(PUBLIC_WF_DIR, "release.yml"), encoding="utf-8").read()
    go = open(os.path.join(REPO, "internal", "container", "runner.go"), encoding="utf-8").read()
    check("image-tag-rule", "tag=${VERSION%%+*}" in text and "IndexByte(tag, '+')" in go, "release.yml and DefaultImage cut the version differently")
    repo = re.search(r'DefaultImageRepo\s*=\s*"([^"]+)"', go).group(1)
    check("image-name", f"IMAGE: {repo}\n" in text and f"-t {repo}:latest " in text, f"release.yml does not push {repo}")
    script = os.path.join(REPO, "scripts", "release", "registry-login.sh")
    with tempfile.TemporaryDirectory() as tmp:
        d = os.path.join(tmp, "login"); env = {"PATH": os.environ["PATH"]}
        r = subprocess.run(["sh", script, "ghcr.io", "me", d], env=env, capture_output=True, text=True, timeout=30)
        check("registry-login:no-token", r.returncode == 2 and not os.path.exists(d), f"rc={r.returncode}")
        r = subprocess.run(["sh", script, "ghcr.io", "me", d], env={**env, "TOKEN": "t" * 200}, capture_output=True, text=True, timeout=30)
        f = os.path.join(d, "config.json"); auth = json.load(open(f))["auths"]["ghcr.io"]["auth"]
        check("registry-login:file", r.returncode == 0 and r.stdout + r.stderr == "" and base64.b64decode(auth).decode() == "me:" + "t" * 200, f"rc={r.returncode}")
        check("registry-login:mode", os.stat(f).st_mode & 0o077 == 0 and os.stat(d).st_mode & 0o077 == 0, "other users can read the login")


def check_gate_names():
    """A required status check matches by its name, so only ci.yml may report `ci-gate`. A skipped check counts as passed, so a run that skips the job uses another name."""
    wf = os.path.join(REPO, ".github", "workflows")
    private = os.path.exists(os.path.join(wf, "consumer-setup.yml"))
    names = lambda p: [line.split(" #")[0].strip() for line in open(p, encoding="utf-8") if re.match(r"\s+name:", line)]  # without the comment
    named = [(os.path.basename(p), n) for p in list_workflow_files(wf) for n in names(p) if re.search(r"(?<![\w-])ci-gate(?![\w-])", n)]
    check("one-ci-gate", [n for n, _ in named] == (["ci.yml"] if private else []), f"{named}")
    if not private:
        return
    scan = [n for n in names(os.path.join(wf, "secret-scan.yml")) if "gitleaks" in n]
    for what, lines, terms in (("ci-gate", [t for _, t in named], ("github.event.action == 'closed'", "github.event_name == 'workflow_dispatch' && !inputs.full")),
                               ("gitleaks", scan, ("github.event.action == 'closed'",))):
        check(f"skipped-{what}", len(lines) == 1 and all(t in lines[0] for t in terms) and lines[0].endswith(f"|| '{what}' }}}}"), f"{lines}")


def check_switch_script():
    check("switch-script-exists", os.path.isfile(SWITCH_SH), f"missing {SWITCH_SH}")
    if not os.path.isfile(SWITCH_SH):
        return

    r_syn = subprocess.run(["sh", "-n", SWITCH_SH], capture_output=True, text=True, timeout=30)
    check("switch-script-syntax", r_syn.returncode == 0, r_syn.stderr.strip())

    r_dry = subprocess.run(
        ["sh", SWITCH_SH, "--dry-run"],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=30,
    )
    check(
        "switch-script-dry-run",
        r_dry.returncode == 0 and "Dry run complete" in r_dry.stdout,
        f"rc={r_dry.returncode} stdout={r_dry.stdout!r} stderr={r_dry.stderr!r}",
    )

    with tempfile.TemporaryDirectory() as tmp:
        pub_dst = os.path.join(tmp, ".github", "public-workflows")
        wf_dst = os.path.join(tmp, ".github", "workflows")
        shutil.copytree(PUBLIC_WF_DIR, pub_dst)
        os.makedirs(wf_dst, exist_ok=True)
        sentinel = os.path.join(wf_dst, "private-only.yml")
        with open(sentinel, "w", encoding="utf-8") as fh:
            fh.write("name: private\n")

        r_apply = subprocess.run(
            ["sh", SWITCH_SH, "--apply", "--repo-root", tmp],
            capture_output=True,
            text=True,
            timeout=30,
        )
        applied_files = sorted(os.listdir(wf_dst))
        expected_files = sorted(os.path.basename(p) for p in list_workflow_files(pub_dst))
        check(
            "switch-script-apply-isolated",
            r_apply.returncode == 0 and not os.path.exists(sentinel) and applied_files == expected_files,
            f"rc={r_apply.returncode} applied={applied_files} expected={expected_files} stderr={r_apply.stderr!r}",
        )

    # After the cutover, no file of .github/ and no private-only file may fail the hygiene check that public CI runs.
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copytree(os.path.join(REPO, ".github"), os.path.join(tmp, ".github"))
        for name in (".gitleaks.toml", ".gitleaks-baseline.json"):
            if os.path.isfile(os.path.join(REPO, name)):
                shutil.copy(os.path.join(REPO, name), tmp)
        steps = (
            ["sh", SWITCH_SH, "--apply", "--repo-root", tmp],
            ["git", "-C", tmp, "init", "-q"],
            ["git", "-C", tmp, "add", "-A", "-f"],
            [sys.executable, "-I", os.path.join(HERE, "check_oss_hygiene.py"), "--tree", "--public-ci", "--repo-root", tmp],
        )
        runs = [subprocess.run(s, capture_output=True, text=True, timeout=60) for s in steps]
        check("hygiene-after-cutover", all(r.returncode == 0 for r in runs), "\n".join(r.stderr[-1500:] for r in runs))

    negative_cases = (
        (
            "block-self-hosted",
            "name: bad\non: push\npermissions:\n  contents: read\njobs:\n  build:\n    runs-on:\n      - self-hosted\n",
        ),
        (
            "macos-latest",
            "name: bad\non: push\npermissions:\n  contents: read\njobs:\n  build:\n    runs-on: macos-latest\n",
        ),
    )
    for label, content in negative_cases:
        with tempfile.TemporaryDirectory() as tmp:
            pub_dst = os.path.join(tmp, ".github", "public-workflows")
            os.makedirs(pub_dst, exist_ok=True)
            with open(os.path.join(pub_dst, "bad.yml"), "w", encoding="utf-8") as fh:
                fh.write(content)
            r_neg = subprocess.run(
                ["sh", SWITCH_SH, "--dry-run", "--repo-root", tmp],
                capture_output=True,
                text=True,
                timeout=30,
            )
            check(
                f"switch-script-rejects:{label}",
                r_neg.returncode != 0,
                f"expected non-zero exit, got rc={r_neg.returncode} stdout={r_neg.stdout!r} stderr={r_neg.stderr!r}",
            )


def check_community_docs():
    for path in (SECURITY_MD, CONTRIBUTING_MD, CUTOVER_MD):
        rel = os.path.relpath(path, REPO)
        exists = os.path.isfile(path)
        check(f"doc-exists:{rel}", exists, f"missing {rel}")
        if not exists:
            continue
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
        check(f"doc-nonempty:{rel}", len(text.strip()) > 0, f"{rel} is empty")
        for pattern, label in FORBIDDEN_DOC_PATTERNS:
            m = re.search(pattern, text)
            check(
                f"doc-clean:{rel}:{label}",
                m is None,
                f"found {label}: {m.group(0)!r}" if m else "",
            )


def main():
    check_public_workflows()
    check_new_version()
    check_no_release()
    check_image_release()
    check_gate_names()
    check_switch_script()
    check_community_docs()
    if fails:
        print(f"\n{len(fails)} check(s) failed: {', '.join(fails)}", file=sys.stderr)
        return 1
    print("\nall public CI self-tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
