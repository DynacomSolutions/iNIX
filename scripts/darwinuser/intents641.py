#!/usr/bin/env python3
"""4.INIX-641: replay the Mac oracle of scripts/darwinuser/oracle641.sh under dxrun and compare, step by step.

  python3 -I scripts/darwinuser/intents641.py run ORACLE ROOT [STEP-PREFIX...]  # stage ORACLE's inputs at the Mac's paths inside the Darwin root
                                                                              # ROOT, run each replayable step there with scripts/darwinuser/run.sh
                                                                              # (DXRUN, DXROOT=ROOT), then compare as below
  python3 -I scripts/darwinuser/intents641.py compare OURS ORACLE              # compare two oracle641.sh trees
  python3 -I scripts/darwinuser/intents641.py selftest                         # offline checks of the comparison rules

ORACLE is the unpacked tarball of oracle641.sh (the directory holding cmds.txt). Replayed steps: ib-* (intentbuilderc generate and compile),
ai-meta-* (appintentsmetadataprocessor) and cs-* except cs-cc (codesign). The Mac-built inputs (the swiftc object and executable, the
unsigned C program) are taken from the oracle as they are; swiftc, ld and clang are not replayed here.

Per step: the exit code, the log and every file the step wrote must be byte-equal (EQ). EQ-ORDER: an extract.actionsdata that differs only
in the order of a resolvableInputTypes list, which Apple's processor writes in another order from run to run on the Mac too (5.INIX-252).
EQ-SYSVER: a compiled .intentdefinition that differs only in INIntentDefinitionSystemVersion, the ProductBuildVersion of the macOS that ran
intentbuilderc (the Mac pool's, or the Darwin root's SystemVersion.plist under dxrun). Logs are compared without NSLog time stamps and IDs.
Prints one line per step and a summary; exit 0 when every step is EQ or EQ-ORDER."""
import json, os, plistlib, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
MAC_REPO = os.environ.get("INIX_MAC_RUNNER_ROOT", "/Users/runner/work/iNIX/iNIX")


def steps(oracle):
    """cmds.txt: NAME, exit code, argv (tab separated)."""
    out = []
    for line in open(os.path.join(oracle, "cmds.txt"), encoding="utf-8"):
        f = line.rstrip("\n").split("\t")
        if len(f) >= 3: out.append((f[0], int(f[1]), f[2:]))
    return out


def replayable(name):
    return name.startswith(("ib-", "ai-meta-")) or (name.startswith("cs-") and name != "cs-cc")


def outputs(name, argv):
    """The files or directories a step writes, as absolute Mac paths."""
    if name.startswith("ib-") or name.startswith("ai-meta-"): return [argv[argv.index("-output" if name.startswith("ib-") else "--output") + 1]]
    if name.startswith("cs-") and not name.endswith(("-verify", "-show")): return [argv[-1]]
    return []


def files(p):
    if os.path.isfile(p): return {"": open(p, "rb").read()}
    out = {}
    for d, _, fs in os.walk(p):
        for f in fs: q = os.path.join(d, f); out[os.path.relpath(q, p)] = open(q, "rb").read()
    return out


def unordered(v):
    """resolvableInputTypes lists sorted, everywhere in a JSON value."""
    if isinstance(v, dict): return {k: sorted((unordered(x) for x in w), key=lambda x: json.dumps(x, sort_keys=True)) if k == "resolvableInputTypes" and isinstance(w, list) else unordered(w) for k, w in v.items()}
    if isinstance(v, list): return [unordered(x) for x in v]
    return v


def same_file(a, b, name):
    if a == b: return "EQ"
    if name.endswith(".intentdefinition"):
        try:
            pa, pb = plistlib.loads(a), plistlib.loads(b)
            for d in (pa, pb): d.pop("INIntentDefinitionSystemVersion", None)
            if pa == pb: return "EQ-SYSVER"
        except Exception: pass
    if name.endswith("extract.actionsdata"):
        try:
            if unordered(json.loads(a)) == unordered(json.loads(b)): return "EQ-ORDER"
        except ValueError: pass
    return "DIFF"


def compare_tree(a, b):
    """Verdict for one output: EQ, EQ-ORDER, or what differs."""
    fa, fb = files(a) if os.path.exists(a) else {}, files(b) if os.path.exists(b) else {}
    if sorted(fa) != sorted(fb): return "FILES " + " ".join(sorted(set(fa) ^ set(fb))[:6])
    v = {k: same_file(fa[k], fb[k], k) for k in fa}
    bad = sorted(k for k, x in v.items() if x == "DIFF")
    if bad: return "DIFF " + " ".join(bad[:6])
    return next((x for x in ("EQ-SYSVER", "EQ-ORDER") if x in v.values()), "EQ")


EQUAL = ("EQ", "EQ-ORDER", "EQ-SYSVER")
NSLOG = re.compile(rb"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+ ([^\[\n]+)\[\d+:\d+\] ", re.M)


def log_text(p):
    """A step's log without the NSLog time stamp and process and thread IDs (appintentsmetadataprocessor writes them on every line)."""
    return NSLOG.sub(rb"\1: ", open(p, "rb").read())


def compare_step(ours, oracle, name, argv, mac_out, rc_ours=None, rc_oracle=None):
    if rc_ours is not None and rc_ours != rc_oracle: return "RC %s %s" % (rc_ours, rc_oracle)
    la, lb = (os.path.join(d, name + ".log") for d in (ours, oracle))
    if os.path.exists(lb) and (not os.path.exists(la) or log_text(la) != log_text(lb)): return "LOG"
    worst = "EQ"
    for o in outputs(name, argv):
        rel = os.path.relpath(o, mac_out); r = compare_tree(os.path.join(ours, rel), os.path.join(oracle, rel))
        if r not in EQUAL: return r
        if r != "EQ": worst = r
    return worst


def compare(ours, oracle, rcs=None):
    mac_out = mac_out_of(oracle); rows = []
    for name, rc, argv in steps(oracle):
        if not replayable(name): continue
        if rcs is not None and name not in rcs: continue
        rows.append((name, compare_step(ours, oracle, name, argv, mac_out, (rcs or {}).get(name, rc), rc)))
    return rows


def mac_out_of(oracle):
    for name, _, argv in steps(oracle):
        if name.startswith("ib-"): return os.path.dirname(os.path.dirname(os.path.dirname(argv[argv.index("-output") + 1])))
    raise SystemExit("no ib step in cmds.txt")


def run(oracle, root, only):
    """Stage the inputs, replay the steps under dxrun into ROOT+MAC_OUT, return {name: exit code} and the replay directory."""
    mac_out = mac_out_of(oracle); dst = root + mac_out
    shutil.rmtree(dst, ignore_errors=True); os.makedirs(dst)
    # Inputs at the Mac's paths: the fixtures, and every file of the oracle that no replayed step writes.
    fx = root + MAC_REPO + "/scripts/darwinuser/fixtures"; shutil.rmtree(fx, ignore_errors=True)
    shutil.copytree(os.path.join(HERE, "fixtures"), fx)
    os.makedirs(root + MAC_REPO + "/scripts/appintents/fixtures/min", exist_ok=True)
    written = {os.path.relpath(o, mac_out) for n, _, a in steps(oracle) if replayable(n) for o in outputs(n, a)}
    for d, _, fs in os.walk(oracle):
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), oracle)
            if rel.endswith(".log") or rel == "cmds.txt" or any(rel == w or rel.startswith(w + "/") for w in written): continue
            os.makedirs(os.path.dirname(os.path.join(dst, rel)), exist_ok=True); shutil.copy2(os.path.join(d, f), os.path.join(dst, rel))
    for name, _, argv in steps(oracle):  # empty output directories, as the Mac script creates them before the step
        if replayable(name) and name.startswith(("ib-", "ai-meta-")): os.makedirs(root + outputs(name, argv)[0], exist_ok=True)
    for _, _, argv in steps(oracle):  # the Mac's Xcode (/Volumes/Xcode/Xcode.app on the pool) under another name: link it to Xcode_27.app
        for x in argv:
            m = re.match(r"(/.*?/Xcode[^/]*\.app)/", x)
            if m and not os.path.lexists(root + m.group(1)):
                os.makedirs(os.path.dirname(root + m.group(1)), exist_ok=True)
                os.symlink(os.path.relpath(root + "/Applications/Xcode_27.app", os.path.dirname(root + m.group(1))), root + m.group(1))
    rcs = {}
    for name, _, argv in steps(oracle):
        if not replayable(name) or (only and not name.startswith(tuple(only))): continue
        if name.startswith("cs-") and not name.endswith(("-verify", "-show")):  # a fresh copy of the unsigned program, as on the Mac
            shutil.copy2(os.path.join(dst, "cs", "unsigned"), root + argv[-1])
        with open(os.path.join(dst, name + ".log"), "wb") as log:
            rcs[name] = subprocess.run(["sh", os.path.join(HERE, "run.sh"), os.environ.get("INIX641_TIMEOUT", "900"), *argv],
                                       stdout=log, stderr=subprocess.STDOUT, env=dict(os.environ, DXROOT=root)).returncode
        print(name, "rc=%d" % rcs[name], flush=True)
    return rcs, dst


def selftest():
    t = tempfile.mkdtemp(prefix="inix641-st-"); ok = True
    try:
        mac = MAC_REPO + "/out641"
        def tree(top, logs, files_):
            os.makedirs(top, exist_ok=True)
            cmds = [("ib-Soup-comp", 0, ["/X/intentbuilderc", "compile", "-input", "/in", "-output", mac + "/ib/Soup/comp"]),
                    ("ai-meta-out", 0, ["/X/appintentsmetadataprocessor", "--output", mac + "/ai/out"]),
                    ("cs-cc", 0, ["clang", "-o", mac + "/cs/unsigned"]),
                    ("cs-plain", 0, ["/usr/bin/codesign", "-s", "-", mac + "/cs/plain"]),
                    ("cs-plain-verify", 0, ["/usr/bin/codesign", "-v", mac + "/cs/plain"])]
            with open(os.path.join(top, "cmds.txt"), "w") as f:
                for n, rc, a in cmds: f.write("\t".join([n, str(rc), *a]) + "\n")
            for n, v in logs.items(): open(os.path.join(top, n + ".log"), "w").write(v)
            for rel, data in files_.items():
                os.makedirs(os.path.dirname(os.path.join(top, rel)), exist_ok=True); open(os.path.join(top, rel), "wb").write(data)
        ad = json.dumps({"actions": {"A": {"resolvableInputTypes": [{"t": 1}, {"t": 2}]}}}).encode()
        ad2 = json.dumps({"actions": {"A": {"resolvableInputTypes": [{"t": 2}, {"t": 1}]}}}).encode()
        ad3 = json.dumps({"actions": {"A": {"resolvableInputTypes": [{"t": 2}, {"t": 3}]}}}).encode()
        SV1 = plistlib.dumps({"INIntentDefinitionSystemVersion": "25F71", "INIntents": []}); SV2 = plistlib.dumps({"INIntentDefinitionSystemVersion": "25G83", "INIntents": []})
        SV3 = plistlib.dumps({"INIntentDefinitionSystemVersion": "25G83", "INIntents": [1]})
        base = {"ib/Soup/comp/Soup.intentdefinition": SV1, "ai/out/Metadata.appintents/extract.actionsdata": ad, "cs/plain": b"signed"}
        logs = {"ib-Soup-comp": "", "ai-meta-out": "", "cs-plain": "", "cs-plain-verify": ""}
        tree(t + "/o", logs, base)
        cases = [("same", logs, base, ["EQ"] * 4),
                 ("order", logs, dict(base, **{"ai/out/Metadata.appintents/extract.actionsdata": ad2}), ["EQ", "EQ-ORDER", "EQ", "EQ"]),
                 ("value", logs, dict(base, **{"ai/out/Metadata.appintents/extract.actionsdata": ad3}), ["EQ", "DIFF", "EQ", "EQ"]),
                 ("bytes", logs, dict(base, **{"cs/plain": b"other"}), ["EQ", "EQ", "DIFF", "EQ"]),
                 ("log", dict(logs, **{"ib-Soup-comp": "error"}), base, ["LOG", "EQ", "EQ", "EQ"]),
                 ("sysver", logs, dict(base, **{"ib/Soup/comp/Soup.intentdefinition": SV2}), ["EQ-SYSVER", "EQ", "EQ", "EQ"]),
                 ("sysver+", logs, dict(base, **{"ib/Soup/comp/Soup.intentdefinition": SV3}), ["DIFF", "EQ", "EQ", "EQ"]),
                 ("extra", logs, dict(base, **{"ib/Soup/comp/more": b""}), ["FILES", "EQ", "EQ", "EQ"])]
        for label, lg, fs, want in cases:
            tree(t + "/" + label, lg, fs)
            got = [v.split()[0] for _, v in compare(t + "/" + label, t + "/o")]
            if got != want: ok = False; print("FAIL", label, got, want)
            else: print("ok", label, got)
        got = compare(t + "/same", t + "/o", rcs={"ib-Soup-comp": 1})
        if got != [("ib-Soup-comp", "RC 1 0")]: ok = False; print("FAIL rc", got)
        else: print("ok rc", got)
        open(t + "/l1", "w").write("2026-11-02 14:06:53.421 tool[1878:9982] Writing x\n"); open(t + "/l2", "w").write("2026-11-03 05:04:08.025 tool[2:3] Writing x\n")
        open(t + "/l3", "w").write("2026-11-03 05:04:08.025 tool[2:3] Writing y\n")
        if log_text(t + "/l1") != log_text(t + "/l2") or log_text(t + "/l1") == log_text(t + "/l3"): ok = False; print("FAIL nslog")
        else: print("ok nslog")
        if mac_out_of(t + "/o") != mac: ok = False; print("FAIL mac_out", mac_out_of(t + "/o"))
        if [n for n, _, _ in steps(t + "/o") if replayable(n)] != ["ib-Soup-comp", "ai-meta-out", "cs-plain", "cs-plain-verify"]: ok = False; print("FAIL replayable")
    finally:
        shutil.rmtree(t)
    print("selftest", "ok" if ok else "FAILED"); return 0 if ok else 1


def report(rows):
    for n, v in rows: print("%-22s %s" % (n, v))
    good = sum(v in EQUAL for _, v in rows); print("equal %d/%d" % (good, len(rows)))
    return 0 if good == len(rows) else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["selftest"]: sys.exit(selftest())
    if a[:1] == ["compare"] and len(a) == 3: sys.exit(report(compare(a[1], a[2])))
    if a[:1] == ["run"] and len(a) >= 3:
        rcs, ours = run(a[1], a[2], a[3:]); sys.exit(report(compare(ours, a[1], rcs)))
    sys.exit(__doc__)
