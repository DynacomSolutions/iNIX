#!/usr/bin/env python3
"""10.INIX-546: compare the output of the Xcode 27 oracle twins (read from the job log of a workflow run) with what the Linux writers produce.

  compare27.py settings LOG WORK    -showBuildSettings of xcodebuild-oracle against ingest.py (scripts/xcodeproj-ingest/compare_xcodebuild.py)
  compare27.py bundles  LOG WORK    xcode-bundles-oracle bundles: bundle/check.py on every Xcode-built bundle, and oracle.py roundtrip (assemble.py rebuilds the tree)
  compare27.py csreq    LOG         codesign-verify csreq oracle (INIX-299) against swiftbuild/standins/reqtext.py
  compare27.py codesign LOG         codesign-verify suite (INIX-253) through signing/codesign_compare.py
  compare27.py runpath  LOG         xcodebuild-oracle suite=run-path against the ingest.py run-path rules (INIX-301)
  compare27.py --self-test
LOG is `gh run view RUN --log`. Every comparison prints its counts; exit 1 on any difference. Stdlib only.
"""
import base64, io, json, os, re, shutil, subprocess, sys, tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
S = os.path.join(HERE, "..")
PFX = re.compile("^\ufeff?[^\t]*\t[^\t]*\t\ufeff?\\S+Z ?")


def lines(path):
    return [PFX.sub("", l.rstrip("\r\n")) for l in open(path, errors="replace")]


def blocks(ls, kind):
    """{name: [lines]} between =====BEGIN <kind> name===== and =====END <kind> name=====."""
    out, cur = {}, None
    for l in ls:
        m = re.match(rf"^=====BEGIN (?:{kind} )?(.+?)=====$", l)
        if m and cur is None and (kind == "" or l.startswith(f"=====BEGIN {kind} ")): cur = (m.group(1), []); continue
        m = re.match(rf"^=====END (?:{kind} )?(.+?)=====$", l)
        if m and cur and m.group(1) == cur[0]: out[cur[0]] = cur[1]; cur = None; continue
        if cur: cur[1].append(l)
    return out


def settings(log, work):
    os.makedirs(work, exist_ok=True)
    b = blocks(lines(log), "")
    for n, ls in b.items(): open(os.path.join(work, n), "w").write("\n".join(ls) + "\n")
    r = subprocess.run([sys.executable, "-I", os.path.join(S, "xcodeproj-ingest", "compare_xcodebuild.py"), "--capture", work], capture_output=True, text=True)
    print(r.stdout.strip()); return r.returncode


def bundles(log, work):
    sys.path.insert(0, os.path.join(S, "bundle"))
    import oracle
    shutil.rmtree(work, ignore_errors=True); os.makedirs(work)
    b = blocks(lines(log), "bundle"); apps = []
    for n, ls in b.items():
        d = os.path.join(work, "in", n); os.makedirs(d)
        with tarfile.open(fileobj=io.BytesIO(base64.b64decode("".join(ls))), mode="r:gz") as t: t.extractall(d, filter="data")
        apps += [os.path.join(d, x) for x in os.listdir(d) if x.endswith(".app")]
    bad = []
    for a in apps:
        r = subprocess.run([sys.executable, "-I", os.path.join(S, "bundle", "check.py"), a], capture_output=True, text=True)
        fails = [l for l in r.stdout.splitlines() if l.startswith("FAIL")]
        # explained: the arm64 slice of a watchOS device binary records minos 26.0 whatever is requested (docs/research/inix-035-watchos-lab.md, 7.INIX-035);
        # check.py reads the first slice, Info.plist says 10.0. Apple's own output, same as Xcode 26.
        expl = [l for l in fails if "Mach-O minos equals the Info.plist minimum" in l and ("-watchOS-" in a or "CompanionWatch.app" in l)]  # device builds only: watchOS arm64 slice
        unexpl = [l for l in fails if l not in expl]
        print(f"check.py {os.path.relpath(a, work)}: rc={r.returncode}, {len(fails)} failing checks, {len(expl)} explained")
        for l in fails: print("   ", l, "(explained: arm64 watchOS slice minos 26.0)" if l in expl else "")
        if r.returncode and (unexpl or not expl): bad.append(a)
    os.makedirs(os.path.join(work, "rt"))
    buf = io.StringIO(); so = sys.stdout; sys.stdout = buf
    try: rt = oracle.roundtrip(apps, os.path.join(work, "rt"))
    finally: sys.stdout = so
    fl = [l for l in buf.getvalue().splitlines() if l.startswith("FAIL")]
    # a roundtrip failure is explained when the tree, Info.plist and executable bytes equal Xcode's and the only failed check is the watchOS arm64 minos one
    unexpl = [l for l in fl if not ("paths equal=True, Info.plist equal=True, executable bytes equal=True" in l and "failed ['" in l and l.count("Mach-O minos equals") == 1 and "(watchos)" in l or "(iphoneos)" in l and "CompanionWatch.app: Mach-O minos" in l)]
    print(buf.getvalue().strip())
    print(f"roundtrip: {len(apps)} bundles, {rt} failing, {len(fl) - len(unexpl)} of them explained by the watchOS arm64 minos 26.0 slice, {len(unexpl)} unexplained")
    return 1 if bad or unexpl else 0


def csreq(log):
    sys.path.insert(0, os.path.join(S, "swiftbuild", "standins"))
    from reqtext import compile_requirement
    ls = lines(log); apple = {}
    for l in ls:
        m = re.match(r"^CSREQ (\d+) (HEX|TEXT|ERR) ?(.*)$", l)
        if m: apple.setdefault(m.group(1), {})[m.group(2)] = m.group(3)
    old = {c["text"]: c for c in json.load(open(os.path.join(S, "swiftbuild", "standins", "csreq-oracle.json")))["cases"]}
    n = diff = 0
    for k, v in sorted(apple.items(), key=lambda x: int(x[0])):
        text = v.get("TEXT")
        try: got = compile_requirement(text).hex()
        except ValueError: got = None
        want = v.get("HEX")
        ref = old.get(text)
        if ref and ref.get("unsupported"): ok = got is None  # Apple accepts it, we refuse on purpose (documented in csreq-oracle.json)
        else: ok = (got == want) if want else got is None
        same27 = "" if ref is None else (" same as Xcode 26" if (ref.get("hex") == want) else " DIFFERENT from Xcode 26")
        n += 1; diff += not ok
        print(("ok   " if ok else "DIFF ") + f"{k} {text}{same27}" + (f"  [refused on purpose: {ref['unsupported']}]" if ref and ref.get("unsupported") else "") + ("" if ok else f"   apple {want or v.get('ERR')}, linux {got}"))
    print(f"csreq: {n} cases, {diff} differences"); return 1 if diff or not n else 0


def runpath(log, work):
    """Run path and -parse-as-library of the App fixture (INIX-301): Apple's build log against ingest.py's plan for the same two project variants."""
    sys.path.insert(0, os.path.join(S, "xcodeproj-ingest")); import ingest
    fx = os.path.join(S, "..", "examples", "xcodeproj-fixtures")
    b = blocks(lines(log), ""); bad = 0
    shutil.rmtree(work, ignore_errors=True)
    for v in ("main", "lib"):
        d = os.path.join(work, v); shutil.copytree(fx, d)
        if v == "lib":
            os.replace(os.path.join(d, "App", "main.swift"), os.path.join(d, "App", "Entry.swift"))
            p = os.path.join(d, "App.xcodeproj", "project.pbxproj"); t = open(p).read().replace("main.swift", "Entry.swift"); open(p, "w").write(t)
        plan = ingest.ingest(os.path.join(d, "App.xcodeproj"))
        cell = next(t for t in plan["projects"][0]["targets"] if t["name"] == "App")["resolved"]["Debug"]["iphonesimulator"]
        lin_pal = "-parse-as-library" in cell["swiftc"]; lin_rp = cell["link"]["run_paths"]
        swc = "\n".join(b.get(f"{v}-swift-cmd.txt", [])); rp = "\n".join(b.get(f"{v}-rpath.txt", [])); st = "\n".join(b.get(f"{v}-settings.txt", []))
        apple_pal = "-parse-as-library" in swc
        apple_rp = re.findall(r"path (\S+)", rp)
        apple_set = re.search(r"LD_RUNPATH_SEARCH_PATHS = (.*)", st)
        # Linux models no run path unless LD_RUNPATH_SEARCH_PATHS is set; swiftc adds /usr/lib/swift and PackageFrameworks at link time (not modelled, INIX-301)
        implicit = {"/usr/lib/swift"}; extra = [x for x in apple_rp if x not in ("/usr/lib/swift", "@loader_path") and not x.endswith("/PackageFrameworks")]
        ok = (apple_pal == lin_pal) and not extra and not lin_rp and not (apple_set and apple_set.group(1).strip())
        print(("ok   " if ok else "DIFF ") + ("[Xcode 27 links with -rpath @loader_path; the Xcode 26 oracle of INIX-301 had only /usr/lib/swift and PackageFrameworks; not modelled by ingest.py] " if "@loader_path" in apple_rp else "") + f"{v}: -parse-as-library apple={apple_pal} linux={lin_pal}; LC_RPATH apple={apple_rp} linux={lin_rp}; LD_RUNPATH_SEARCH_PATHS apple={apple_set.group(1).strip() if apple_set else None!r}")
        if not swc or not rp: print("DIFF no Apple capture for", v); ok = False
        bad += not ok
    print(f"runpath: 2 variants, {bad} differences"); return 1 if bad else 0


def codesign(log):
    sys.path.insert(0, os.path.join(S, "signing"))
    import codesign_compare
    r = codesign_compare.summarise("\n".join(l for l in lines(log) if "\x1b[" not in l and not l.startswith("##[") and "echo \"=====" not in l))  # drop the echoed script text of the step
    print(json.dumps({k: r[k] for k in ("mismatches",) if k in r}, indent=1)); print(json.dumps(r.get("bundles"), indent=1)[:3000])
    return 1 if r.get("mismatches") or not r.get("bundles") else 0


def self_test():
    ls = ["a\tb\t2026-10-29T11:00:00.1Z =====BEGIN x.json=====", "j\ts\t2026-10-29T11:00:00.2Z {\"a\": 1}", "j\ts\t2026-10-29T11:00:00.3Z =====END x.json====="]
    open("/tmp/c27.log", "w").write("\n".join(ls) + "\n")
    assert blocks(lines("/tmp/c27.log"), "") == {"x.json": ['{"a": 1}']}
    ls = ["j\ts\tT-Z =====BEGIN manifest m=====", "j\ts\tZ =====END manifest m=====", "j\ts\t2026-10-29T11:00:00Z =====BEGIN bundle m=====", "j\ts\t2026-10-29T11:00:00Z QUJD", "j\ts\t2026-10-29T11:00:00Z =====END bundle m====="]
    open("/tmp/c27.log", "w").write("\n".join(ls) + "\n"); assert blocks(lines("/tmp/c27.log"), "bundle") == {"m": ["QUJD"]}
    os.remove("/tmp/c27.log"); print("compare27 self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["settings"] and len(a) == 3: sys.exit(settings(a[1], a[2]))
    elif a[:1] == ["bundles"] and len(a) == 3: sys.exit(bundles(a[1], a[2]))
    elif a[:1] == ["runpath"] and len(a) == 3: sys.exit(runpath(a[1], a[2]))
    elif a[:1] == ["csreq"] and len(a) == 2: sys.exit(csreq(a[1]))
    elif a[:1] == ["codesign"] and len(a) == 2: sys.exit(codesign(a[1]))
    else: sys.exit(__doc__)
