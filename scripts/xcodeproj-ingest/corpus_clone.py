#!/usr/bin/env python3
"""4.INIX-575: clone a corpus pin, and the submodules its pin entry lists, with git only.

  corpus_clone.py PINS.json SRCROOT [NAME ...]     clone each pin (or the ones named) into SRCROOT/<name>
  corpus_clone.py --record PINS.json SRCROOT NAME  print the "submodules" entry for a pin from its clone (path, https URL, the commit the parent records)
  corpus_clone.py --self-test

The owner's rules for submodules (4.INIX-575): a corpus pin may list submodules; each is fetched with git only, at the commit the parent records
(its gitlink), `--depth 1`, over https only, with no recursion into nested submodules and no hooks. The pin file records each submodule's path, URL
and commit; the clone fails unless the parent's gitlink and .gitmodules URL are exactly those. Nothing of the project runs: the files are only
parsed on the host (ingest.py, `python3 -I`, cwd /), and builds stay in the sandbox. corpus_oracle.py (the Mac oracle) clones the same way.
9.INIX-687: CI no longer fetches from GitHub. scripts/ci/corpus-inputs.sh keeps every pin's clone as a registry artefact keyed by pins.json and this
file, and ci_corpus.py reads it (INIX_CORPUS_SRC). A fetch that still has to reach the network (an artefact build, a local run) is retried: at most
FETCH_TRIES tries, FETCH_DELAY s doubling between them, each git call at most GIT_TIMEOUT s, so one fetch ends within about 5 x 600 s plus 75 s.
Stdlib only.
"""
import configparser, json, os, re, shutil, subprocess, sys, tempfile, time

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "advice.detachedHead=false", "-c", "protocol.allow=never", "-c", "protocol.https.allow=always"]


FETCH_TRIES, FETCH_DELAY, GIT_TIMEOUT = 5, 5, 600


def git(*a, cwd=None):
    return subprocess.run(GIT + list(a), cwd=cwd, capture_output=True, text=True, check=True, timeout=GIT_TIMEOUT).stdout


def retried(*a):
    """git(*a), retried on a failure or a timeout (a network error, an HTTP 5xx: exit 128): FETCH_TRIES tries, FETCH_DELAY s doubling in between."""
    for n in range(1, FETCH_TRIES + 1):
        try:
            return git(*a)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            err = (getattr(e, "stderr", "") or "").strip().splitlines()[-1:] or [type(e).__name__]
            if n == FETCH_TRIES: raise SystemExit("git %s failed %d times, last: %s" % (" ".join(a[:3]), n, err[0]))
            d = FETCH_DELAY * 2 ** (n - 1)
            print("git %s failed (try %d of %d: %s), again in %d s" % (" ".join(a[:3]), n, FETCH_TRIES, err[0], d), file=sys.stderr, flush=True)
            time.sleep(d)


def fetch(dst, url, commit):
    """One commit by hash, shallow, no submodules, https only."""
    if not url.startswith("https://"): raise SystemExit("refused: %s is not an https URL" % url)
    if not re.fullmatch(r"[0-9a-f]{40}", commit): raise SystemExit("refused: %r is not a full commit hash" % commit)
    os.makedirs(dst, exist_ok=True)
    git("init", "-q", dst)
    retried("-C", dst, "fetch", "-q", "--depth", "1", "--no-recurse-submodules", url, commit)
    git("-C", dst, "checkout", "-q", "FETCH_HEAD")
    head = git("-C", dst, "rev-parse", "HEAD").strip()
    if head != commit: raise SystemExit("refused: %s is at %s, not %s" % (dst, head, commit))


def gitmodules(src):
    """path -> url from .gitmodules (data; parsed, never run)."""
    p = os.path.join(src, ".gitmodules")
    if not os.path.exists(p): return {}
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(p, encoding="utf-8")
    return {cp[s]["path"]: cp[s].get("url", "") for s in cp.sections() if s.startswith("submodule ") and "path" in cp[s]}


def gitlinks(src):
    """path -> commit of every gitlink (mode 160000) the parent records at HEAD."""
    out = {}
    for line in git("-C", src, "ls-files", "-s").splitlines():
        mode, sha, _, path = line.split(None, 3)
        if mode == "160000": out[path] = sha
    return out


def submodules(src, pin):
    """Fetch the pin's submodules into the parent clone src, each checked against the parent's gitlink and .gitmodules URL."""
    links, urls = gitlinks(src), gitmodules(src)
    for s in pin.get("submodules", []):
        path, url, commit = s["path"], s["url"], s["commit"]
        if os.path.isabs(path) or ".." in path.split("/"): raise SystemExit("refused: submodule path %r" % path)
        if links.get(path) != commit: raise SystemExit("refused: %s records %s at %s, the pin says %s" % (pin["name"], links.get(path), path, commit))
        if urls.get(path) != url: raise SystemExit("refused: %s/.gitmodules has %r for %s, the pin says %r" % (pin["name"], urls.get(path), path, url))
        dst = os.path.join(src, path)
        if os.path.isdir(dst) and os.listdir(dst): raise SystemExit("refused: %s is not empty" % dst)
        fetch(dst, url, commit)


def clone(pin, srcroot):
    dst = os.path.join(srcroot, pin["name"])
    shutil.rmtree(dst, ignore_errors=True)
    fetch(dst, pin["url"], pin["commit"])
    submodules(dst, pin)
    return dst


def record(src):
    """The pin file entry for every gitlink of a clone: the URL must be https."""
    urls = gitmodules(src)
    out = []
    for path, commit in sorted(gitlinks(src).items()):
        url = urls.get(path, "")
        if not url.startswith("https://"): raise SystemExit("refused: submodule %s has a non-https URL %r" % (path, url))
        out.append({"path": path, "url": url, "commit": commit})
    return out


def self_test():
    """A local parent with one gitlink: the recorded entry matches; a wrong commit, a non-https URL and a path outside the clone are refused."""
    global git, FETCH_DELAY
    d = tempfile.mkdtemp(prefix="corpus_clone.")
    try:
        p = os.path.join(d, "parent"); os.makedirs(p)
        git("init", "-q", p)
        open(os.path.join(p, ".gitmodules"), "w").write('[submodule "sub"]\n\tpath = sub\n\turl = https://example.invalid/sub.git\n')
        git("-C", p, "update-index", "--add", "--cacheinfo", "160000,%s,sub" % ("1" * 40))
        git("-C", p, "add", ".gitmodules")
        ok = [record(p) == [{"path": "sub", "url": "https://example.invalid/sub.git", "commit": "1" * 40}]]
        def refused(f):
            try: f()
            except SystemExit as e: return str(e).startswith("refused")
            return False
        ok.append(refused(lambda: submodules(p, {"name": "x", "submodules": [{"path": "sub", "url": "https://example.invalid/sub.git", "commit": "2" * 40}]})))
        ok.append(refused(lambda: submodules(p, {"name": "x", "submodules": [{"path": "sub", "url": "git://example.invalid/sub.git", "commit": "1" * 40}]})))
        ok.append(refused(lambda: submodules(p, {"name": "x", "submodules": [{"path": "../sub", "url": "https://example.invalid/sub.git", "commit": "1" * 40}]})))
        ok.append(refused(lambda: fetch(os.path.join(d, "y"), "http://example.invalid/y.git", "1" * 40)))
        # 9.INIX-687: a failing git call is retried with a bound: two failures then success is one result after three calls; always failing stops after FETCH_TRIES
        real, calls, plan = git, [], []
        def fake(*a, cwd=None):
            calls.append(a)
            if plan.pop(0): return "ok"
            raise subprocess.CalledProcessError(128, "git", stderr="fatal: unable to access: The requested URL returned error: 502")
        git, FETCH_DELAY = fake, 0
        try:
            plan[:] = [False, False, True]; ok.append(retried("fetch") == "ok" and len(calls) == 3)
            calls.clear(); plan[:] = [False] * FETCH_TRIES
            try: retried("fetch"); ok.append(False)
            except SystemExit as e: ok.append(len(calls) == FETCH_TRIES and "failed %d times" % FETCH_TRIES in str(e))
        finally:
            git, FETCH_DELAY = real, 5
        print("corpus_clone self-test: %s (record, wrong commit, non-https URL, path outside, http fetch, retry then success, retry bound: %s)" % ("ok" if all(ok) else "FAILED", ok))
        return 0 if all(ok) else 1
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: sys.exit(self_test())
    if a[:1] == ["--record"]:
        print(json.dumps(record(os.path.join(a[2], a[3])), indent=1)); sys.exit(0)
    pins = json.load(open(a[0]))["projects"]
    for pin in pins:
        if a[2:] and pin["name"] not in a[2:]: continue
        clone(pin, a[1]); print("%s %s%s" % (pin["name"], pin["commit"], "".join(" + %s@%s" % (s["path"], s["commit"][:8]) for s in pin.get("submodules", []))))
