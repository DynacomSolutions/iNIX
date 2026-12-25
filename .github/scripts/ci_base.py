#!/usr/bin/env python3
"""13.INIX-933: ci_base.py EVENT [--before SHA] [--head REV] [--repo OWNER/REPO] | --self-test   print the commit a CI run diffs against, or nothing for a full run.

pull_request: the base of the pull request (--before is its base sha), when the commit is in the checkout.
push to main: the newest commit of main whose CI run succeeded and that is an ancestor of --head. A CI run of main checks only what its commit changed against this base, so the
last green commit is the point up to which everything was checked. `github.event.before` is not that point: a run that waited behind another one is replaced by a newer
pending run (concurrency on main), so the commit before the newest push can be a commit whose run never happened. With no usable green run (the API fails, there is no
token, a rerun of an old run) the base is nothing: `before` is no green point (its run may be red or replaced), so a partial run from it could hide a gap for good. Nothing means a full run: the caller passes --all to `run.py plan`.
Any other event (workflow_dispatch, a call from a release run): nothing, a full run.

Needs git history (checkout with fetch-depth 0) and, for the green run, GITHUB_TOKEN with `actions: read`. Standard library only. Exit 0 always: the answer is on stdout.
"""
import json, os, subprocess, sys, tempfile, urllib.request

ZERO = "0" * 40
WORKFLOW = "ci.yml"


def git(repo, *a):
    return subprocess.run(["git", "-C", repo, "-c", "safe.directory=*", *a], capture_output=True, text=True)


def usable(repo, sha, head):
    """True when `sha` is a commit of this checkout and an ancestor of `head` (a force-pushed away or unfetched commit is not)."""
    if not sha or len(sha) != 40 or sha == ZERO or sha == head:
        return False
    return git(repo, "cat-file", "-e", sha + "^{commit}").returncode == 0 and git(repo, "merge-base", "--is-ancestor", sha, head).returncode == 0


def green_runs(repo_name, token, api="https://api.github.com"):
    """head_sha of the newest successful push runs of ci.yml on main, newest first; [] when the API cannot say."""
    url = f"{api}/repos/{repo_name}/actions/workflows/{WORKFLOW}/runs?branch=main&event=push&status=success&per_page=20"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return [x["head_sha"] for x in json.load(r).get("workflow_runs", []) if x.get("conclusion") == "success"]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def pick(repo, event, before, head, runs):
    head_sha = git(repo, "rev-parse", head).stdout.strip()
    if event == "pull_request":
        return before if usable(repo, before, head_sha) else ""
    if event != "push":
        return ""
    for sha in runs:
        if usable(repo, sha, head_sha):
            return sha
    return ""


def self_test():
    d = tempfile.mkdtemp(prefix="ci-base-st-", dir=os.environ.get("INIX_TEST_TMPDIR"))
    def g(*a):
        p = git(d, "-c", "user.name=t", "-c", "user.email=t@t", *a)
        assert p.returncode == 0, (a, p.stderr)
        return p.stdout.strip()
    g("init", "-q", "-b", "main")
    shas = []
    for i in range(4):
        open(os.path.join(d, "f"), "w").write(str(i))
        g("add", "-A"); g("commit", "-q", "-m", str(i)); shas.append(g("rev-parse", "HEAD"))
    c0, c1, c2, c3 = shas
    g("checkout", "-q", "-b", "side", c1)
    open(os.path.join(d, "s"), "w").write("x"); g("add", "-A"); g("commit", "-q", "-m", "side")
    side = g("rev-parse", "HEAD")
    assert pick(d, "push", c2, c3, [c1]) == c1, "the newest green run wins over the commit before the push (the run of c2 was replaced)"
    assert pick(d, "push", c2, c3, [c3, c1]) == c1, "the head itself is no base"
    assert pick(d, "push", c2, c3, [side, c0]) == c0, "a green commit outside the history of the head is skipped"
    assert pick(d, "push", c2, c3, []) == "", "no green run: full, the commit before the push is no green point"
    assert pick(d, "push", ZERO, c3, []) == "", "a new branch, no green run: full"
    assert pick(d, "push", "1" * 40, c3, []) == "", "a before that is not in the checkout: full"
    assert pick(d, "push", side, c3, []) == "", "a before that is not an ancestor (a force push): full"
    assert pick(d, "push", c3, c3, [c3]) == "", "nothing new: full, never an empty diff of the wrong commit"
    assert pick(d, "pull_request", c1, c3, []) == c1 and pick(d, "pull_request", "2" * 40, c3, []) == "", "a pull request uses its base when present"
    assert pick(d, "workflow_dispatch", c1, c3, [c1]) == "" and pick(d, "schedule", c1, c3, [c1]) == "", "other events: full"
    assert green_runs("o/r", "t", api="http://127.0.0.1:9") == [], "an API that cannot be reached gives no run, not an error"
    print("ci_base self-test: ok")
    return 0


def main(a):
    if a[:1] == ["--self-test"]:
        return self_test()
    if not a:
        print("usage: ci_base.py EVENT [--before SHA] [--head REV] [--repo OWNER/REPO] | --self-test", file=sys.stderr)
        return 2
    opt = lambda k, d="": a[a.index(k) + 1] if k in a else d
    event, repo = a[0], os.getcwd()
    runs = green_runs(opt("--repo"), os.environ["GITHUB_TOKEN"]) if event == "push" and opt("--repo") and os.environ.get("GITHUB_TOKEN") else []
    print(pick(repo, event, opt("--before"), opt("--head", "HEAD"), runs))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
