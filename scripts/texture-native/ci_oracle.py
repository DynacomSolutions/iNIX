#!/usr/bin/env python3
"""4.INIX-584: the Mac-free texture gate. Builds tc27 from the pinned sources (fetch.sh, build.sh) unless INIX_TC27 names a binary, then compares it with the committed Apple output:

  ci_oracle.py [--work DIR] [--xcode 27|26|27.1]     fixtures (selftest.py, 69 cases of examples/texture-fixtures against docs/research/artifacts/inix-528/oracle-xcode27) and every lab
                                (lab_compare.py gamma|mips|enc|hdr|curves against docs/research/artifacts/inix-545/oracle-xcode27/lab-*)
  ci_oracle.py --check-expect   offline: checks lab_expect.json against the case lists, committed lab outputs, and oracle606 SHA-256 digests (no binary)
  ci_oracle.py --self-test      offline: negative tests (80-byte KTX2 header + zeros fails; missing refs report 'not compared'; lab-a-BC1-Fastest handled)
  INIX_TC27_SRC=DIR             the pinned sources (scripts/ci/texture-inputs.sh pull; fetch.sh layout) instead of fetching them: with it the whole gate runs with the network off

Fails on any written-and-different case, on a lab whose equal count fell below lab_expect.json, and on a missing committed output. Nothing here talks to a Mac; the only network use is the
pinned source fetch of fetch.sh. Every subprocess has a timeout."""
import json, os, re, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
ORA = os.path.join(ROOT, "docs/research/artifacts/inix-545/oracle-xcode27")
ORA26 = os.path.join(ROOT, "docs/research/artifacts/inix-584/oracle-xcode26")
ORACLE_SHA256 = os.environ.get("TC27_ORACLE_SHA256") or os.path.join(ROOT, "docs/research/artifacts/inix-606/oracle606-41136181665.json")
LAB = os.path.join(ROOT, "examples/texture-lab")
EXPECT = os.path.join(HERE, "lab_expect.json")
COUNT = re.compile(r"(\d+) equal, (\d+) refused, (\d+) differ(?:, (\d+) not compared)?")


def load_sha_lists():
    if not os.path.exists(ORACLE_SHA256):
        return {}
    return json.load(open(ORACLE_SHA256, encoding="utf-8")).get("lists", {})


def cases(kind):
    return [l.split("|", 1)[0] for l in open(f"{LAB}/cases-{kind}.txt", encoding="utf-8") if l.strip() and not l.startswith("#")]


def check_expect():
    exp = json.load(open(EXPECT)); bad = []
    sha_lists = load_sha_lists()
    groups = [(k, e, ORA, False) for k, e in exp.items() if k != "xcode26"] + [("xcode26 " + k, e, ORA26, True) for k, e in exp.get("xcode26", {}).items()]
    for label, e, ora, is_x26 in groups:
        kind = label.split()[-1]
        names = cases(kind)
        lab_dir = f"{ora}/lab-{kind}"
        have = [n for n in names if os.path.exists(f"{lab_dir}/{n}.ktx2")]
        if have:
            if e["equal"] + e["refused"] != len(have): bad.append(f"{label}: expectation {e['equal']}+{e['refused']} does not match {len(have)} committed outputs")
        elif not is_x26 and kind in sha_lists:
            sha_map = sha_lists[kind].get("sha256", {})
            if e["equal"] + e["refused"] != len(sha_map): bad.append(f"{label}: expectation {e['equal']}+{e['refused']} does not match {len(sha_map)} sha256 oracle digests")
        elif e["equal"] + e["refused"] > len(names):
            bad.append(f"{label}: expectation {e['equal']}+{e['refused']} exceeds {len(names)} lab cases")
        if e["differ"] != 0: bad.append(f"{label}: differ must be 0")
    return bad


def run(cmd, env, timeout):
    return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout, cwd=ROOT)


def self_test():
    """Negative tests: ensure an 80-byte KTX2 header + zeros fails, missing refs report 'not compared', and lab-a-BC1-Fastest non-determinism is handled."""
    with tempfile.TemporaryDirectory(prefix="tc27-oracle-test-") as td:
        fake = os.path.join(td, "fake_tc27.py")
        open(fake, "w", encoding="utf-8").write(
            "#!/usr/bin/env python3\n"
            "import os, sys\n"
            "out = [a.split('=', 1)[1] for a in sys.argv[1:] if a.startswith('--output=')][0]\n"
            "if os.environ.get('FAKE_REFUSE_FASTEST') and 'noiseA64.png' in sys.argv[-1] and '--compression_quality=Fastest' in sys.argv:\n"
            "    sys.stderr.write('tc27: refused: lab-a-BC1-Fastest\\n')\n"
            "    sys.exit(3)\n"
            "open(out, 'wb').write(b'\\xabKTX 20\\xbb\\r\\n\\x1a\\n' + b'\\x00' * 68)\n"
        )
        os.chmod(fake, 0o755)
        env = dict(os.environ, INIX_TC27=fake)
        env.pop("TC27_XCODE", None)

        # 1. lab_compare.py gamma (Xcode 27 SHA-256): 80-byte KTX2 header + zeros MUST fail with DIFFERS, 0 equal
        r = run(["python3", "-I", f"{HERE}/lab_compare.py", "gamma", f"{ORA}/lab-gamma"], env, 60)
        assert r.returncode != 0, f"lab_compare gamma accepted fake KTX2: {r.stdout}"
        assert "0 equal, 0 refused, 14 differ" in r.stdout, f"unexpected gamma summary: {r.stdout}"
        assert "DIFFERS (sha256" in r.stdout, f"expected sha256 DIFFERS in gamma: {r.stdout}"

        # 2. selftest.py (Xcode 27 SHA-256): 80-byte KTX2 header + zeros MUST fail with DIFFERS
        r = run(["python3", "-I", f"{HERE}/selftest.py"], env, 60)
        assert r.returncode != 0, f"selftest.py accepted fake KTX2: {r.stdout}"
        assert "DIFFERS" in r.stdout, f"expected DIFFERS in selftest.py: {r.stdout}"
        assert "tc27 (sha256):" in r.stdout, f"expected sha256 mode in selftest.py: {r.stdout}"

        # 3. lab_compare.py gamma (Xcode 26, no .ktx2 and no SHA-256 manifest): MUST report 'not compared' and fail
        r = run(["python3", "-I", f"{HERE}/lab_compare.py", "gamma", f"{ORA26}/lab-gamma"], dict(env, TC27_XCODE="26"), 60)
        assert r.returncode != 0, f"lab_compare xcode26 accepted without reference: {r.stdout}"
        assert "0 equal" in r.stdout and "not compared" in r.stdout, f"expected not compared in xcode26 gamma: {r.stdout}"

        # 4. selftest.py (Xcode 26, no .ktx2 and no SHA-256 manifest): MUST report 'not-compared' and fail
        r = run(["python3", "-I", f"{HERE}/selftest.py"], dict(env, TC27_XCODE="26"), 60)
        assert r.returncode != 0, f"selftest.py xcode26 accepted without reference: {r.stdout}"
        assert "not-compared" in r.stdout, f"expected not-compared in xcode26 selftest: {r.stdout}"

        # 5. lab-a-BC1-Fastest non-determinism: written file reports 'not compared', never 'equal', and fails
        r = run(["python3", "-I", f"{HERE}/lab_compare.py", "curves", f"{ORA}/lab-curves", "lab-a-BC1-Fastest"], env, 60)
        assert r.returncode != 0, f"lab-a-BC1-Fastest written output passed: {r.stdout}"
        assert "not compared (non-deterministic oracle)" in r.stdout and "0 equal" in r.stdout, f"unexpected curves output: {r.stdout}"

        # 6. lab-a-BC1-Fastest refused: counted as refused (matches tc27 & lab_expect.json)
        r = run(["python3", "-I", f"{HERE}/lab_compare.py", "curves", f"{ORA}/lab-curves", "lab-a-BC1-Fastest"], dict(env, FAKE_REFUSE_FASTEST="1"), 60)
        assert r.returncode == 0 and "0 equal, 1 refused, 0 differ" in r.stdout, f"unexpected refused curves output: {r.stdout}"

    print("ok   texture oracle sha256 negative self-test (6 checks)")
    return 0


def main(a):
    if a[:1] == ["--self-test"]:
        return self_test()
    if a[:1] == ["--check-expect"]:
        bad = check_expect()
        for b in bad: print("FAIL", b, file=sys.stderr)
        print("lab_expect.json consistent" if not bad else "inconsistent"); return 1 if bad else 0
    t_start = time.monotonic()
    work = a[a.index("--work") + 1] if "--work" in a else None
    # 13.INIX-905: --xcode V checks one version (27, 26 or 27.1), so the CI job can run one part per version; without it every version runs
    versions = [a[a.index("--xcode") + 1]] if "--xcode" in a else ["27", "26", "27.1"]
    if any(v not in ("27", "26", "27.1") for v in versions): print("usage: ci_oracle.py [--work DIR] [--xcode 27|26|27.1] [--check-expect] [--self-test]", file=sys.stderr); return 2
    exe = os.environ.get("INIX_TC27")
    if not exe or not os.path.exists(exe):
        work = work or tempfile.mkdtemp(prefix="tc27-ci-"); exe = os.path.join(work, "tc27")
        env = dict(os.environ, JOBS=os.environ.get("JOBS", "8")); src = os.environ.get("INIX_TC27_SRC") or f"{work}/src"
        steps = ([] if os.environ.get("INIX_TC27_SRC") else [(["bash", f"{HERE}/fetch.sh", src], 900)]) + [(["bash", f"{HERE}/build.sh", src, f"{work}/b", exe], 3000)]
        for cmd, to in steps:
            r = run(cmd, env, to)
            if r.returncode: print(r.stdout[-1500:], r.stderr[-1500:], file=sys.stderr); print(f"FAIL {cmd[1]} exited {r.returncode}", file=sys.stderr); return 1
    env = dict(os.environ, INIX_TC27=exe); exp = json.load(open(EXPECT)); sha_lists = load_sha_lists(); bad = []
    t0 = time.monotonic(); print(f"build: {t0 - t_start:.0f} s", flush=True)  # 13.INIX-905: the build and the comparison of each version in the log, for the CI split
    for v in versions:
        venv = env if v == "27" else dict(env, TC27_XCODE=v); tag = "" if v == "27" else f"xcode{v} "
        # 4.INIX-606: 27.1 is the 27.0 tool rebuilt, same oracle and expectation as 27
        r = run(["python3", "-I", f"{HERE}/selftest.py"], venv, 900); print(tag + r.stdout.strip())
        if r.returncode: bad.append(f"{tag}selftest.py failed:\n" + r.stdout[-1500:] + r.stderr[-500:])
        labs = [(k, e, ORA26) for k, e in exp.get("xcode26", {}).items()] if v == "26" else [(k, e, ORA) for k, e in exp.items() if k != "xcode26"]
        for kind, e, ora in labs:
            label = tag + kind
            r = run(["python3", "-I", f"{HERE}/lab_compare.py", kind, f"{ora}/lab-{kind}"], venv, 3000)
            m = COUNT.search(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else None
            print(f"{label}: {m.group(0) if m else r.stderr[-300:]}")
            if not m or r.returncode: bad.append(f"{label}: lab_compare failed" + "".join("\n  " + l for l in r.stdout.splitlines() if "DIFFERS" in l or "not compared" in l))  # the case names, for the CI log
            else:
                eq, rf, df = int(m.group(1)), int(m.group(2)), int(m.group(3))
                uc = int(m.group(4) or 0)
                ora_dir = f"{ora}/lab-{kind}"
                has_ora = os.path.isdir(ora_dir) and any(f.endswith(".ktx2") for f in os.listdir(ora_dir))
                has_sha = v != "26" and kind in sha_lists
                if df: bad.append(f"{label}: {df} written and different")
                if uc: bad.append(f"{label}: {uc} not compared")
                if not has_ora and not has_sha: bad.append(f"{label}: no reference file or sha256 digest")
                if rf != e["refused"]: bad.append(f"{label}: {rf} refused, expected {e['refused']}")
                if eq < e["equal"]: bad.append(f"{label}: {eq} equal, expected at least {e['equal']}")
        t1 = time.monotonic(); print(f"xcode {v}: {t1 - t0:.0f} s", flush=True); t0 = t1
    for b in bad: print("FAIL", b, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
