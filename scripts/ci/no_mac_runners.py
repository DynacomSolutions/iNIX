#!/usr/bin/env python3
"""9.INIX-595: reject Mac runners outside the manual Xcode benchmark.

  no_mac_runners.py              exit 1 when a file under .github/workflows/ names a Mac runner label outside RETAINED,
                                 when a RETAINED file is gone (shrink the list in the same change), or when .github/actionlint.yaml
                                 declares a Mac label that no RETAINED file uses
  no_mac_runners.py --self-test  the same rules on in-memory workflows, with negative cases

A Mac label is any runs-on or matrix value that names macOS, Darwin, OS X, an Apple pool, an Xcode pool or a Mac mini:
GitHub-hosted macOS images, `self-hosted` plus a macOS label, `mac-vm-apple`, `[apple-builder, apple-xcode27]`, `mac-mini`. Comments are ignored.
RETAINED lists the workflows whose lanes have no Linux run yet (docs/research/inix-595-mac-switch-off.md section 3). It may only shrink.
Standard library only."""
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WF_DIR = ".github/workflows"
ACTIONLINT = ".github/actionlint.yaml"

# Frozen at empty. No workflow gets a blanket exemption.
RETAINED = {}
BENCHMARK = "benchmark-xcode-vs-inix.yml"

# Built from parts so that no literal hosted-image name sits in this file.
_MAC = "mac" + "os"
MAC_LABEL = re.compile(r"(?i)^(?:" + _MAC + r"(?:-[a-z0-9._-]+)?|osx(?:-[a-z0-9._-]+)?|darwin(?:-[a-z0-9._-]+)?|mac(?:-[a-z0-9._-]+)?"
                       r"|[a-z0-9._-]*-" + _MAC + r"|[a-z0-9._-]*-mac|[a-z0-9._-]*mac-?mini[a-z0-9._-]*|(?:rw-)?apple-[a-z0-9._-]+|xcode[a-z0-9._-]*)$")
TOKEN = re.compile(r"[A-Za-z0-9_.-]+")


def strip_comment(line):
    """Drop a YAML comment: a # at line start or after whitespace, outside quotes."""
    q = None
    for i, ch in enumerate(line):
        if q:
            if ch == q: q = None
        elif ch in "'\"": q = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"): return line[:i]
    return line


def scalars(text):
    """Every value token of the YAML: the right side of `key:` and list items, comments removed. Over-approximates on purpose."""
    for n, raw in enumerate(text.splitlines(), 1):
        line = strip_comment(raw).rstrip()
        if not line.strip(): continue
        m = re.match(r"^\s*(?:-\s+)?(?:[A-Za-z0-9_.-]+\s*:)?\s*(.*)$", line)
        for tok in TOKEN.findall(m.group(1) if m else line):
            yield n, tok


def block_tokens(text, key):
    """Tokens of the values of every `key:` (inline, flow list, block list or nested mapping such as group/labels or matrix include)."""
    out, lines = [], text.splitlines()
    for i, raw in enumerate(lines):
        line = strip_comment(raw)
        m = re.match(r"^(\s*)(?:-\s+)?" + key + r":\s*(.*)$", line)
        if not m: continue
        ind, val = len(m.group(1)), m.group(2)
        out += [(i + 1, t) for t in TOKEN.findall(val)]
        for j in range(i + 1, len(lines)):
            nxt = strip_comment(lines[j])
            if not nxt.strip(): continue
            if len(nxt) - len(nxt.lstrip()) <= ind: break
            out += [(j + 1, t) for t in TOKEN.findall(nxt.split(":", 1)[-1] if re.match(r"^\s*(?:-\s+)?[A-Za-z0-9_.-]+:", nxt) else nxt)]
    return out


def runs_on_tokens(text):
    return block_tokens(text, "runs-on")


def mac_tokens(text):
    """Mac labels where a runner is chosen: runs-on values and matrix values."""
    return sorted({(n, t) for n, t in block_tokens(text, "runs-on") + block_tokens(text, "matrix") if MAC_LABEL.match(t)})


def benchmark_runner(name, text):
    """Allow just the native reference job of the manual public benchmark."""
    if name != BENCHMARK:
        return None
    lines = [(n, strip_comment(line).rstrip()) for n, line in enumerate(text.splitlines(), 1)]
    lines = [(n, line) for n, line in lines if line]
    # Require the simple block form so any extra trigger or indirection fails closed.
    top = [i for i, (_, line) in enumerate(lines) if not line.startswith(" ")]
    if [lines[i][1].split(":")[0] for i in top] != ["name", "on", "permissions", "concurrency", "jobs"]:
        return None
    if [line for _, line in lines[top[1]:top[2]]] != ["on:", "  workflow_dispatch:"]:
        return None
    job = None
    for n, line in lines[top[-1] + 1:]:
        if not line.startswith("    "):
            job = line
        if job == "  xcode:" and line == "    runs-on: " + _MAC + "-latest":
            return n, _MAC + "-latest"
    return None


def check(files, actionlint=None, retained=RETAINED):
    """files: {name: text}. Returns a list of failures."""
    bad = []
    for name in sorted(files):
        if name in retained: continue
        allowed = benchmark_runner(name, files[name])
        for n, t in mac_tokens(files[name]):
            if (n, t) == allowed: continue
            bad.append(f"{WF_DIR}/{name}:{n}: Mac runner label `{t}` (9.INIX-595: the Mac runners are off; use k3s-runners)")
    for name in sorted(set(retained) - set(files)):
        bad.append(f"{name} is in RETAINED but gone: remove it from RETAINED in scripts/ci/no_mac_runners.py")
    if actionlint is not None:
        used = {t for name in retained if name in files for _, t in runs_on_tokens(files[name])}
        for n, t in sorted({(n, t) for n, t in scalars(actionlint) if MAC_LABEL.match(t)}):
            if t not in used: bad.append(f"{ACTIONLINT}:{n}: Mac label `{t}` declared but no retained workflow uses it")
    return bad


def load():
    d = os.path.join(ROOT, WF_DIR)
    files = {f: open(os.path.join(d, f), encoding="utf-8").read() for f in os.listdir(d) if f.endswith((".yml", ".yaml"))}
    p = os.path.join(ROOT, ACTIONLINT)
    return files, (open(p, encoding="utf-8").read() if os.path.exists(p) else None)


def self_test():
    ok = "jobs:\n  a:\n    runs-on: k3s-runners\n    steps:\n      - run: echo hi # mac-vm-apple in a comment is fine\n"
    expr = "jobs:\n  a:\n    runs-on: ${{ github.ref == 'refs/heads/main' && 'k3s-org-main' || 'k3s-runners' }}\n"
    neg = {
        "hosted": "jobs:\n  a:\n    runs-on: " + _MAC + "-14\n",
        "hosted-latest": "jobs:\n  a:\n    runs-on: " + _MAC + "-latest\n",
        "self-hosted": "jobs:\n  a:\n    runs-on: [self-hosted, " + _MAC.replace("os", "OS") + ", ARM64]\n",
        "vm": "jobs:\n  a:\n    runs-on: mac-vm-apple\n",
        "rw": "jobs:\n  a:\n    runs-on: rw-apple-xcode27\n",
        "x27": "jobs:\n  a:\n    runs-on: [apple-builder, apple-xcode27]\n",
        "block": "jobs:\n  a:\n    runs-on:\n      - self-hosted\n      - mac-mini\n",
        "group": "jobs:\n  a:\n    runs-on:\n      group: org\n      labels: [self-hosted, " + _MAC + "]\n",
        "matrix": "jobs:\n  a:\n    strategy:\n      matrix:\n        os: [k3s-runners, " + _MAC + "-15]\n    runs-on: ${{ matrix.os }}\n",
        "expr": "jobs:\n  a:\n    runs-on: ${{ inputs.x && 'mac-vm-apple' || 'k3s-runners' }}\n",
    }
    fails = []
    if check({"ok.yml": ok, "expr.yml": expr}, retained={}): fails.append("clean workflows flagged: %s" % check({"ok.yml": ok, "expr.yml": expr}, retained={}))
    for k, v in neg.items():
        if not check({k + ".yml": v}, retained={}): fails.append(f"negative case {k} passed")
    if check({"r.yml": neg["vm"]}, retained={"r.yml": "x"}): fails.append("retained file flagged")
    if not check({}, retained={"gone.yml": "x"}): fails.append("missing retained file not flagged")
    al = "self-hosted-runner:\n  labels:\n    - k3s-runners\n    - mac-vm-apple\n"
    if check({"r.yml": neg["vm"]}, al, retained={"r.yml": "x"}): fails.append("used actionlint label flagged")
    if not check({"ok.yml": ok}, al, retained={}): fails.append("unused actionlint Mac label not flagged")
    real = load()[0]
    if BENCHMARK in real:
        reference = real[BENCHMARK]
        if not benchmark_runner(BENCHMARK, reference) or check({BENCHMARK: reference}):
            fails.append("expected one manual Xcode reference job")
        for filename, changed in (
            ("copy.yml", reference),
            (BENCHMARK, reference.replace("workflow_dispatch:", "workflow_dispatch:\n  push:")),
            (BENCHMARK, reference.replace("  xcode:", "  build:")),
            (BENCHMARK, reference + "\n  extra:\n    runs-on: " + _MAC + "-latest\n"),
        ):
            if not check({filename: changed}): fails.append("accepted an unintended Mac runner")
    for name in ("ci.yml", "secret-scan.yml", "release.yml", "metal-linux.yml", "xcode-intake.yml"):
        if name in real and check({name: real[name]}, retained={}): fails.append(f"Linux workflow {name} flagged: {check({name: real[name]}, retained={})}")
    for f in fails: print("FAIL", f, file=sys.stderr)
    print("no-mac-runners self-test: %s (%d negative cases)" % ("ok" if not fails else "FAILED", len(neg)))
    return 1 if fails else 0


def main(argv):
    if argv[1:] == ["--self-test"]: return self_test()
    if argv[1:]: print(__doc__, file=sys.stderr); return 2
    files, al = load()
    bad = check(files, al)
    for b in bad: print("FAIL", b, file=sys.stderr)
    kept = sorted(n for n in RETAINED if n in files)
    print("no Mac runner labels outside %d retained workflows (%s)" % (len(kept), ", ".join(kept)) if not bad else "Mac runner labels found")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
