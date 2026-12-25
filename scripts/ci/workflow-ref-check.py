#!/usr/bin/env python3
"""13.INIX-896: every workflow checks out the commit its own workflow file comes from (python3 -I workflow-ref-check.py [--root DIR] | --self-test).

Cause on record: a workflow_run event takes the workflow file from the newest main, but a job that checks out github.event.workflow_run.head_sha gets an
older tree, so a new script was missing (main run 45020300993). A called workflow has the same trap on a pull_request: its file comes from the merge
commit, but a checkout of github.event.pull_request.head.sha is another commit.

Default mode reads every .github/workflows/*.yml (*.yaml) under --root (default: this repository) and prints one `file:line: reason` per finding.
Exit 0 when clean, 1 on a finding, 2 on a usage error. Rules:
  a. a `workflow_run` trigger is a finding.
  b. an actions/checkout step with `ref:` is a finding, unless the ref is exactly `${{ inputs.NAME }}` and
       (i)  (workflow file, NAME) is in ALLOW and the file is workflow_dispatch only (a manual oracle, where the user picks the commit on purpose), or
       (ii) the workflow is workflow_call only: then every caller (`uses: ./.github/workflows/FILE` in any workflow) must pass `with: NAME: ${{ github.sha }}`,
            the commit of the caller's own file. Any other expression, or no value at all (the default would apply), is a finding.
  c. ALLOW holds exact pairs, no patterns. A new manual workflow with a free ref input fails until someone adds its pair on purpose.
--self-test builds small fake workflow trees under $TMPDIR, asserts each case, then also runs the default check on this repository and fails on a finding
(the runner cell ci-workflowref896-selftest therefore guards the real workflows too).

Standard library only. The YAML reader is a small block-style reader for the subset that GitHub workflows use (mappings, sequences, comments, block scalars,
inline flow lists for `on:`, and `key: &a` / `key: *a` anchors). A file it cannot read is a finding, never a pass.
"""
import os, re, shutil, sys, tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORKFLOWS = os.path.join(".github", "workflows")
# Manual parity workflow: the user picks the commit on purpose. Exact (workflow file, input name) pairs only.
ALLOW = {("mac-parity-regression.yml", "ref")}

INPUT_REF = re.compile(r"^\$\{\{\s*inputs\.([A-Za-z0-9_-]+)\s*\}\}$")
GITHUB_SHA = re.compile(r"^\$\{\{\s*github\.sha\s*\}\}$")
BLOCK_SCALAR = re.compile(r"^[|>][+-]?\d*[+-]?$")


class YamlError(Exception):
    pass


def strip_comment(s):
    """Cut a trailing ` # comment` that is outside quotes."""
    q = None
    for i, ch in enumerate(s):
        if q:
            if ch == q:
                q = None
        elif ch in "'\"" and (i == 0 or s[i - 1] in " \t:[{,-"):
            q = ch
        elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i]
    return s


def unquote(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return v[1:-1]
    return v


def split_key(text):
    """(key, value) of `key: value`, or None. The colon must be followed by a space or end the text."""
    q = None
    for i, ch in enumerate(text):
        if q:
            if ch == q:
                q = None
        elif ch in "'\"" and i == 0:
            q = ch
        elif ch == ":" and (i + 1 == len(text) or text[i + 1] in " \t"):
            return unquote(text[:i]), text[i + 1:].strip()
    return None


def logical_lines(text):
    """[(indent, text, lineno)] without comments and blank lines; the body of a block scalar becomes the value text of its key."""
    raw = text.split("\n")
    out, i = [], 0
    while i < len(raw):
        line = raw[i].rstrip("\r")
        lineno = i + 1
        i += 1
        if "\t" in line[: len(line) - len(line.lstrip())]:
            raise YamlError(f"{lineno}: tab indentation")
        body = strip_comment(line).rstrip()
        if not body.strip():
            continue
        indent = len(body) - len(body.lstrip())
        t = body.strip()
        col, rest = indent, t
        while rest.startswith("- "):
            col += len(rest) - len(rest[2:].lstrip())
            rest = rest[2:].lstrip()
        kv = split_key(rest)
        if kv and BLOCK_SCALAR.match(kv[1]):
            while i < len(raw):
                nxt = raw[i]
                if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= col:
                    break
                i += 1
            t = t[: len(t) - len(kv[1])] + "|"
        out.append((indent, t, lineno))
    return out


ANCHORS = {}  # anchor name -> node, for `key: &name` and `key: *name` (the codesign-verify files share a steps list)


def parse_yaml(text):
    ANCHORS.clear()
    lines = logical_lines(text)
    if not lines:
        return {}
    node, i = parse_block(lines, 0, lines[0][0])
    if i != len(lines):
        raise YamlError(f"{lines[i][2]}: unexpected indentation")
    return node


def parse_block(lines, i, indent):
    if lines[i][1].startswith("- ") or lines[i][1] == "-":
        return parse_seq(lines, i, indent)
    if split_key(lines[i][1]) is None:
        return lines[i][1], i + 1
    return parse_map(lines, i, indent)


def parse_map(lines, i, indent):
    """A mapping {key: (value, lineno)}."""
    out = {}
    while i < len(lines) and lines[i][0] == indent and not lines[i][1].startswith("- "):
        ind, text, lineno = lines[i]
        kv = split_key(text)
        if kv is None:
            raise YamlError(f"{lineno}: expected `key: value`")
        key, val = kv
        i += 1
        anchor = None
        am = re.match(r"^&([\w-]+)\s*(.*)$", val)
        if am:
            anchor, val = am.group(1), am.group(2)
        if val.startswith("*") and val[1:] in ANCHORS:
            out[key] = (ANCHORS[val[1:]], lineno)
        elif val == "":
            if i < len(lines) and (lines[i][0] > indent or (lines[i][0] == indent and lines[i][1].startswith("- "))):
                node, i = parse_block(lines, i, lines[i][0])
                out[key] = (node, lineno)
            else:
                out[key] = ("", lineno)
        else:
            out[key] = (unquote(val) if val != "|" else "|", lineno)
        if anchor:
            ANCHORS[anchor] = out[key][0]
    return out, i


def parse_seq(lines, i, indent):
    """A list [(value, lineno)]. An item `- key: v` opens a mapping at the column of its key."""
    out = []
    while i < len(lines) and lines[i][0] == indent and (lines[i][1].startswith("- ") or lines[i][1] == "-"):
        _, text, lineno = lines[i]
        rest = text[1:].lstrip()
        if not rest:
            i += 1
            if i < len(lines) and lines[i][0] > indent:
                node, i = parse_block(lines, i, lines[i][0])
                out.append((node, lineno))
            else:
                out.append(("", lineno))
            continue
        col = indent + (len(text) - len(rest))
        lines[i] = (col, rest, lineno)  # the item's first line now stands at the item's own column
        node, i = parse_block(lines, i, col)
        out.append((node, lineno))
    return out, i


def flow_items(v):
    v = v.strip()
    if v.startswith("[") and v.endswith("]"):
        return [unquote(x) for x in v[1:-1].split(",") if x.strip()]
    if v.startswith("{") and v.endswith("}"):
        return [unquote(x.split(":")[0]) for x in v[1:-1].split(",") if x.strip()]
    return [unquote(v)] if v else []


def triggers(doc):
    """(set of trigger names, line of `on:`), or (None, 0) when the file has no `on`."""
    for key in ("on", "true", "True"):
        if key in doc:
            val, line = doc[key]
            if isinstance(val, dict):
                return set(val), line
            if isinstance(val, list):
                return {unquote(v) for v, _ in val if isinstance(v, str)}, line
            return set(flow_items(val)), line
    return None, 0


def scalar(m, key):
    v = m.get(key)
    return (v[0], v[1]) if v and isinstance(v[0], str) else (None, 0)


def jobs_of(doc):
    j = doc.get("jobs")
    if not j or not isinstance(j[0], dict):
        return {}
    return {k: v[0] for k, v in j[0].items() if isinstance(v[0], dict)}


def check_tree(root):
    """[(file, line, reason)] for every workflow under root/.github/workflows."""
    wdir = os.path.join(root, WORKFLOWS)
    findings = []
    if not os.path.isdir(wdir):
        return [(WORKFLOWS, 0, "directory not found")]
    docs = {}
    for name in sorted(os.listdir(wdir)):
        if not name.endswith((".yml", ".yaml")):
            continue
        rel = f"{WORKFLOWS}/{name}"
        try:
            docs[name] = parse_yaml(open(os.path.join(wdir, name), encoding="utf-8").read())
        except (YamlError, OSError, UnicodeDecodeError) as e:
            findings.append((rel, 0, f"cannot read the workflow: {e}"))
    trig = {n: triggers(d)[0] or set() for n, d in docs.items()}
    called_inputs = {}  # called workflow file -> {input name: line of its checkout ref}
    for name, doc in docs.items():
        rel = f"{WORKFLOWS}/{name}"
        t, tline = triggers(doc)
        if "workflow_run" in trig[name]:
            findings.append((rel, tline, "trigger workflow_run: the file comes from the newest main, a checkout of the run's head_sha is an older commit"))
        for pair in sorted(p for p in ALLOW if p[0] == name):
            if trig[name] != {"workflow_dispatch"}:
                findings.append((rel, tline, f"allowed oracle {pair[0]} must be workflow_dispatch only, it has: {', '.join(sorted(trig[name])) or 'no trigger'}"))
        for job, jm in jobs_of(doc).items():
            steps = jm.get("steps")
            for step, sline in (steps[0] if steps and isinstance(steps[0], list) else []):
                if not isinstance(step, dict):
                    continue
                uses, _ = scalar(step, "uses")
                if not uses or uses.split("@")[0] != "actions/checkout":
                    continue
                w = step.get("with")
                if not w or not isinstance(w[0], dict) or "ref" not in w[0]:
                    continue
                ref, rline = scalar(w[0], "ref")
                m = INPUT_REF.match(ref or "")
                if not m:
                    findings.append((rel, rline, f"job {job}: checkout ref `{ref}` is not exactly ${{{{ inputs.NAME }}}}; drop the ref so the checkout is the workflow's own commit"))
                elif (name, m.group(1)) in ALLOW:
                    pass  # manual oracle, dispatch only (checked above)
                elif trig[name] == {"workflow_call"}:
                    called_inputs.setdefault(name, {}).setdefault(m.group(1), rline)
                else:
                    findings.append((rel, rline, f"job {job}: checkout ref inputs.{m.group(1)} in a workflow with triggers {', '.join(sorted(trig[name])) or 'none'}; "
                                     f"only a workflow_call workflow (callers pass github.sha) or an ALLOW pair (workflow_dispatch only) may take a ref"))
    for name, doc in docs.items():
        rel = f"{WORKFLOWS}/{name}"
        for job, jm in jobs_of(doc).items():
            uses, uline = scalar(jm, "uses")
            if not uses:
                continue
            target = re.match(r"^\./\.github/workflows/([^/@]+\.ya?ml)$", uses)
            if not target or target.group(1) not in called_inputs:
                continue
            w = jm.get("with")
            wm = w[0] if w and isinstance(w[0], dict) else {}
            for inp in sorted(called_inputs[target.group(1)]):
                val, vline = scalar(wm, inp)
                if val is None:
                    findings.append((rel, uline, f"job {job}: calls {target.group(1)} without `{inp}`; its checkout would use the input default, pass `{inp}: ${{{{ github.sha }}}}`"))
                elif not GITHUB_SHA.match(val):
                    findings.append((rel, vline, f"job {job}: `{inp}: {val}` for {target.group(1)} must be exactly ${{{{ github.sha }}}}, the commit of this file"))
    return sorted(set(findings), key=lambda f: (f[0], f[1], f[2]))


def run_check(root, out=sys.stdout):
    findings = check_tree(root)
    for f, line, why in findings:
        print(f"{f}:{line}: {why}", file=out)
    return 1 if findings else 0


# ---- self-test ----
ON_PR = "on:\n  pull_request:\n"
ON_DISPATCH = "on:\n  workflow_dispatch:\n    inputs:\n      ref:\n        type: string\n"
ON_CALL = "on:\n  workflow_call:\n    inputs:\n      inix-ref:\n        type: string\n        default: main\n"
CHECKOUT = "jobs:\n  a:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n        with:\n          ref: {ref}\n      - run: echo ok\n"
CHECKOUT_NOREF = "jobs:\n  a:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n      - run: echo ok\n"
CALLER = "jobs:\n  d:\n    uses: ./.github/workflows/called.yml\n    with:\n      mode: dry-run\n      inix-ref: {val}\n      steps: |\n        # not a comment of the workflow\n        verify\n"


def case(files):
    """Write {name: text} as a workflow tree under $TMPDIR and return its findings."""
    root = tempfile.mkdtemp(prefix="wfref896-", dir=os.environ.get("TMPDIR") or None)
    try:
        os.makedirs(os.path.join(root, WORKFLOWS))
        for n, t in files.items():
            open(os.path.join(root, WORKFLOWS, n), "w").write(t)
        return check_tree(root)
    finally:
        shutil.rmtree(root)


def self_test():
    ref_in = "${{ inputs.ref }}"
    cases = [
        ("workflow_run trigger fails", {"a.yml": "on:\n  workflow_run:\n    workflows: [ci]\n    types: [completed]\n" + CHECKOUT_NOREF}, "workflow_run"),
        ("workflow_run in a flow list fails", {"a.yml": "on: [push, workflow_run]\n" + CHECKOUT_NOREF}, "workflow_run"),
        ("checkout ref of workflow_run.head_sha fails", {"a.yml": ON_PR + CHECKOUT.format(ref="${{ github.event.workflow_run.head_sha }}")}, "not exactly"),
        ("checkout ref of pull_request.head.sha fails", {"a.yml": ON_PR + CHECKOUT.format(ref="${{ github.event.pull_request.head.sha }}")}, "not exactly"),
        ("literal checkout ref fails", {"a.yml": ON_PR + CHECKOUT.format(ref="main")}, "not exactly"),
        ("called workflow, caller passes pull_request.head.sha, fails",
         {"called.yml": ON_CALL + CHECKOUT.format(ref="${{ inputs.inix-ref }}"), "caller.yml": ON_PR + CALLER.format(val="${{ github.event.pull_request.head.sha || github.sha }}")}, "must be exactly"),
        ("called workflow, caller omits the input, fails",
         {"called.yml": ON_CALL + CHECKOUT.format(ref="${{ inputs.inix-ref }}"), "caller.yml": ON_PR + "jobs:\n  d:\n    uses: ./.github/workflows/called.yml\n"}, "without"),
        ("called workflow, caller passes github.sha, passes",
         {"called.yml": ON_CALL + CHECKOUT.format(ref="${{ inputs.inix-ref }}"), "caller.yml": ON_PR + CALLER.format(val="${{ github.sha }}")}, None),
        ("allowed oracle pair passes", {"mac-parity-regression.yml": ON_DISPATCH + CHECKOUT.format(ref=ref_in)}, None),
        ("allowed oracle with a pull_request trigger added fails", {"mac-parity-regression.yml": ON_DISPATCH + "  pull_request:\n" + CHECKOUT.format(ref=ref_in)}, "dispatch only"),
        ("allowed oracle with workflow_dispatch in a flow list passes", {"mac-parity-regression.yml": "on: [workflow_dispatch]\n" + CHECKOUT.format(ref=ref_in)}, None),
        ("unknown dispatch workflow with a ref input fails", {"new-oracle.yml": ON_DISPATCH + CHECKOUT.format(ref=ref_in)}, "only a workflow_call"),
        ("same input name under another allowed file name fails", {"mac-parity-regression2.yml": ON_DISPATCH + CHECKOUT.format(ref=ref_in)}, "only a workflow_call"),
        ("no ref passes", {"a.yml": ON_PR + CHECKOUT_NOREF}, None),
        ("pull_request and push without a ref pass", {"a.yml": "on:\n  pull_request:\n  push:\n    branches: [main]\n" + CHECKOUT_NOREF}, None),
        ("an unreadable file fails", {"a.yml": "on:\n\tpush:\n"}, "cannot read"),
    ]
    bad = 0
    for label, files, want in cases:
        got = case(files)
        ok = (not got) if want is None else any(want in why for _, _, why in got)
        print(("ok   " if ok else "FAIL ") + label + ("" if ok else f"  (findings: {got})"))
        bad += not ok
    # Parser sanity on a real-shaped file: line numbers and the block scalar body (its `#` and `ref:` text is not YAML).
    f = case({"called.yml": ON_CALL + CHECKOUT.format(ref="${{ inputs.inix-ref }}"),
              "caller.yml": ON_PR + CALLER.format(val="${{ github.event.pull_request.head.sha }}").replace("        verify\n", "        verify\n        ref: ${{ github.event.workflow_run.head_sha }}\n")})
    ok = len(f) == 1 and f[0][1] == 8
    print(("ok   " if ok else "FAIL ") + f"block scalar bodies are skipped and the finding has its line (got {f})")
    bad += not ok
    if bad:
        print(f"workflow-ref-check self-test: {bad} FAILED", file=sys.stderr)
        return 1
    print("workflow-ref-check self-test: fake cases pass; real workflows:")
    rc = run_check(REPO)
    print("workflow-ref-check: real workflows " + ("clean" if rc == 0 else "have findings (above)"))
    return rc


def main(argv):
    if argv == ["--self-test"]:
        return self_test()
    root = REPO
    if argv:
        if len(argv) == 2 and argv[0] == "--root":
            root = argv[1]
        else:
            print(__doc__.split("\n")[0], file=sys.stderr)
            return 2
    return run_check(root)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
