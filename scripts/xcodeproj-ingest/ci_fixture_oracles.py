#!/usr/bin/env python3
"""9.INIX-585: the three Mac oracles over our own iOS fixtures, compared with a Linux build of the same fixtures, no Mac.

  ci_fixture_oracles.py WORK DOWNLOADS [--oracles DIR]
  ci_fixture_oracles.py --self-test

The Apple side is committed in docs/research/artifacts/inix-585-oracles (extracts of xcodebuild-oracle job logs): fixtures555-xcode{26,27}.txt.gz, multi537-xcode27.txt.gz,
link557-xcode{26,27}.txt.gz. The Linux side is built once here with build_project.py (the `inix build` recipe, simulator, arm64, Debug), with the iOS SDK of the base Darwin bundle
and the Xcode 27.0 lane of scripts/ci/xcode-lanes-inputs.sh.
  fixtures555: bundle paths and Info.plist of MultiApp, MultiPkgApp, ResApp and UIProbe against each Xcode (bundle_compare.compare). The SDK and Xcode version keys are out of scope,
    as CI builds with the stable SDK: swiftbuild-dt-assert-selftest compares them per Xcode.
  fixture-ws: since 3.INIX-656 the fixture's Core.framework generates its Info.plist, so neither side refuses any more and the fixtures555 capture of the workspace (both refused: no
    Info.plist) is out of date. App.app and Core.framework (paths and Info.plist, and the embedded copy's Info.plist) are compared with the iphonesimulator-Debug cell of the 3.INIX-656
    oracles of runs 41517016143 (docs/research/evidence/inix-656/oracle-xcode{26,27}.json), built unsigned as they were (WS_SETTINGS).
  multi537: the same comparison against the Xcode 27 run of suite multi537, and `otool -L` of Xcode's binaries against the load commands of ours (macho_dylibs).
  link557: the ordered clang link command of every linked product, machine paths replaced. The Linux link is Xcode 27's, argument for argument, apart from LINK_ONLY_XCODE and LINK_ONLY_LINUX;
    against Xcode 26 the differences of lane26() are named too.
Exit 1 on any difference not named. The tools come from the environment of ci553.sh.
"""
import argparse, gzip, json, os, re, shlex, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import bundle_compare as BC  # noqa: E402
import cmp_link_drivers as CL  # noqa: E402
import build_project as BP  # noqa: E402

ORACLES = os.path.join(REPO, "docs", "research", "artifacts", "inix-585-oracles")
# name in the oracle log, container, selector flag, selected name
BUILDS = (("multiapp", "examples/xcodeproj-multi/Multi.xcodeproj", "--target", "MultiApp"), ("multipkgapp", "examples/xcodeproj-multi/Multi.xcodeproj", "--target", "MultiPkgApp"),
          ("resapp", "examples/xcodeproj-ios-app/App.xcodeproj", "--target", "ResApp"), ("uiprobe", "examples/xctest-runner-ref/Ref.xcodeproj", "--scheme", "UIProbe"))
WORKSPACE = ("fixture-ws", "examples/xcodeproj-fixtures/Fixture.xcworkspace", "--scheme", "App")
# 3.INIX-656: the settings of its Linux builds. The oracle build is unsigned (build_project.py then reports stage `sign` failed, after a complete build), and the Mach-O strip gap
# is 3.INIX-655 (Linux's /usr/bin/strip rejects `-no_atom_info`).
WS_SETTINGS = ("CODE_SIGNING_ALLOWED=NO", "PBXCP_STRIP_UNSIGNED_BINARIES=NO")
WS_ORACLE = os.path.join(REPO, "docs", "research", "evidence", "inix-656", "oracle-xcode{}.json")
# Info.plist keys one Xcode writes differently: (lane, key) -> (linux value, Xcode value, reason)
INFO_ALLOWED = {(26, "UILaunchScreen"): ({}, {"UILaunchScreen": {}}, "Xcode 26's Info.plist writer nests the generated key; Xcode 27 and swift-build 6.4.1 do not")}
# One-argument and two-argument link flags only one side has, each with why
LINK_ONLY_XCODE = {"-reproducible": "ld-prime option Swift Build adds for Apple's linker", "-no_warn_duplicate_libraries": "ld-prime option Swift Build adds for Apple's linker"}
LINK_ONLY_LINUX = ("-fuse-ld=lld", "--ld-path=", "-resource-dir")  # the toolset (3.INIX-079) and the clang runtime path (3.INIX-557)


def text(path):
    return (gzip.open(path, "rt", errors="replace") if path.endswith(".gz") else open(path, errors="replace")).read()


def blocks(raw):
    """{file name: lines} of an oracle log."""
    lines = [re.sub(r"^(?:[^\t]*\t[^\t]*\t)?﻿?\d{4}-\d\d-\d\dT[\d:.]+Z ", "", l) for l in raw.splitlines()]
    out = {}; name = None
    for l in lines:
        m = re.fullmatch(r"=====(BEGIN|END) (.+)=====", l)
        if m: name = m[2] if m[1] == "BEGIN" else None; out.setdefault(m[2], []) if m[1] == "BEGIN" else None
        elif name: out[name].append(l)
    return out


def xcode_links(b, target):
    """{product under the build folder: argv} of the Ld blocks of clang-TARGET-ld.txt."""
    links = {}; prod = None
    for l in b.get(f"clang-{target}-ld.txt", []):
        m = re.match(r"Ld (\S+) normal", l)
        if m: prod = m[1]; continue
        if prod and re.match(r"    /.*/clang(\+\+)? ", l): links[prod.split("/Debug-iphonesimulator/", 1)[-1]] = shlex.split(l.strip()); prod = None
    return links


def norm(argv, subs):
    """argv without the driver, with machine paths replaced and the SDK version gone. subs: (regex, replacement)."""
    out = []
    for a in argv[1:]:
        for rx, to in subs: a = re.sub(rx, to, a)
        out.append(re.sub(r"iPhoneSimulator\d+(\.\d+)*\.sdk", "iPhoneSimulator.sdk", a))
    return out


def lane26(a):
    """What Swift Build of Xcode 26 does differently from Xcode 27, removed from one side's argv: Xcode 26 moves the -add_ast_path list of a target into TARGET-linker-args.resp, and only
    Xcode 27 adds the rpath @loader_path for a target with package products, and Xcode 26 passes -dead_strip to clang itself where Xcode 27 writes -Xlinker -dead_strip. The Linux link follows Xcode 27 (3.INIX-557, 3.INIX-571)."""
    out = []; i = 0
    while i < len(a):
        if a[i].startswith("@") and a[i].endswith("-linker-args.resp"): i += 1; continue
        if a[i:i + 2] == ["-Xlinker", "-add_ast_path"]: i += 4; continue
        if a[i:i + 4] == ["-Xlinker", "-rpath", "-Xlinker", "@loader_path"]: i += 4; continue
        if a[i:i + 2] == ["-Xlinker", "-dead_strip"]: i += 1; continue
        out.append(a[i]); i += 1
    return out


def strip_flags(a, side):
    """Drop what only that side passes; returns (rest, dropped)."""
    rest, dropped = [], []; i = 0
    while i < len(a):
        if side == "xcode" and a[i] == "-Xlinker" and a[i + 1] in LINK_ONLY_XCODE: dropped.append(a[i + 1]); i += 2; continue
        if side == "xcode" and a[i].startswith("-Wl,") and a[i][4:] in LINK_ONLY_XCODE: dropped.append(a[i][4:]); i += 1; continue
        if side == "linux" and a[i] == "-resource-dir": dropped.append(a[i]); i += 2; continue
        if side == "linux" and a[i].startswith(LINK_ONLY_LINUX): dropped.append(a[i].split("=")[0]); i += 1; continue
        rest.append(a[i]); i += 1
    return rest, dropped


XCODE_SUBS = [(r"/var/folders/[^ ]*?/tmp\.[^/]+/build/Debug-iphonesimulator", "$PROD"), (r"/var/folders/[^ ]*?/tmp\.[^/]+/obj", "$OBJ"), (r"/[^ ]*?\.app/Contents/Developer", "$DEV")]


def linux_subs(work, dev):
    return [(re.escape(work) + r"/dd/Products/Debug-iphonesimulator", "$PROD"), (re.escape(work) + r"/dd/Intermediates\.noindex", "$OBJ"), (re.escape(dev), "$DEV")]


def compare_links(b, log, target, subs, res, lane):
    """Ordered argv of each product; one list of differences per product."""
    bad = []; x = xcode_links(b, target)
    if not x: return [f"{target}: no Ld block in the oracle"]
    for prod, ax in sorted(x.items()):
        if lane == 26 and prod == "Greeter.o":  # a -r link resolves no libraries; Linux writes Xcode 27's prelink of a package (3.INIX-571, the Greeter-t.build folder and its flags)
            res[prod] = "Xcode 26 package prelink: not compared, Linux follows Xcode 27"; continue
        found = CL.link_command(log, prod)
        if not found: bad.append(f"{target}: Linux has no link of {prod}"); continue
        ra, _ = strip_flags(norm(ax, XCODE_SUBS), "xcode"); rl, _ = strip_flags(norm(found[1], subs), "linux")
        if lane == 26: ra, rl = lane26(ra), lane26(rl)
        if ra == rl: res[prod] = "equal"; continue
        sx, sl = [a for a in ra if a not in rl], [a for a in rl if a not in ra]
        bad.append(f"{target} {prod}: only Xcode {sx}, only Linux {sl}" + ("; same flags, other order" if not sx and not sl else ""))
    return bad


def macho_dylibs(path):
    """LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB and LC_ID_DYLIB names of a thin arm64 Mach-O, in order."""
    d = open(path, "rb").read(); n = struct.unpack("<I", d[16:20])[0]; p = 32; out = []
    for _ in range(n):
        c, s = struct.unpack("<2I", d[p:p + 8])
        if (c & 0x7FFFFFFF) in (0xC, 0x18, 0xD): o = struct.unpack("<I", d[p + 8:p + 12])[0]; out.append(d[p + o:p + s].split(b"\0")[0].decode())
        p += s
    return out


def otool_names(lines):
    return [m[1] for m in (re.match(r"\s+(\S+) \(compatibility", l) for l in lines) if m]


def info_rest(r, lane):
    """Differences of Info.plist that INFO_ALLOWED does not name for that lane."""
    left = []
    for k in r["unexpected_differences"]:
        a = INFO_ALLOWED.get((lane, k)); d = r["info_plist_differences"][k]
        if not (a and d["linux"] == a[0] and d["reference"] == a[1]): left.append(k)
    return left


def main(a):
    W, DL = os.path.abspath(a.work), os.path.abspath(a.downloads); bad = []; report = {"bundles": {}, "links": {}}
    ls = os.environ.get("INIX_XCODE_LANES", DL); X = os.path.join(os.path.realpath(ls), "xcode-27.0-cirrus")
    D = os.path.dirname(DL); SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"; base = os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle")
    first = lambda p: subprocess.run(f"ls {p} | head -n 1", shell=True, capture_output=True, text=True).stdout.strip()
    swb = os.path.realpath(os.environ.get("INIX_SWBUILD") or f"{D}/toolchains/swift-build-relocatable/swbuild"); actool = os.path.realpath(os.environ.get("INIX_VIRAPTOR_ACTOOL") or f"{D}/toolchains/viraptor-actool/actool")
    rc = os.path.realpath(os.environ.get("INIX_RCODESIGN") or first(f"{DL}/rcodesign-0.29.0/*/rcodesign")); strip = first(f"{DL}/llvm-23.1.3/*/bin/llvm-bitcode-strip")
    sdks, dev, pkgs = f"{W}/sdks", f"{W}/dev", f"{W}/pkgs"
    subprocess.run(["rm", "-rf", W], check=True); os.makedirs(pkgs)
    subprocess.run([sys.executable, "-I", f"{REPO}/scripts/swiftbuild/make_swift_sdk.py", "--bundle", base, "--host-clang-resource-dir", f"{SW}/lib/clang/21", "--xcode-sdks", f"{X}/sdks", "--out", f"{sdks}/darwin.artifactbundle"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run([sys.executable, "-I", f"{REPO}/scripts/swiftbuild/make_developer_dir.py", "--bundle", f"{sdks}/darwin.artifactbundle", "--out", dev, "--standins", "--viraptor", actool, "--rcodesign", rc, "--xcode-sdks", f"{X}/sdks", "--xcode-version-plist", f"{X}/meta/version.plist"], check=True, stdout=subprocess.DEVNULL)
    # a Debug build runs `dsymutil`, which Swift Build looks up on DEVELOPER_DIR/usr/bin, then PATH; a CI pod has no /usr/bin/dsymutil ("unable to spawn process
    # 'dsymutil'" in run 41523604963), so link LLVM 23.1.3's, the one the darwin toolset carries (scripts/ci/darwin_bundle.py)
    if not os.path.exists(f"{dev}/usr/bin/dsymutil"): os.symlink(first(f"{DL}/llvm-23.1.3/*/bin/dsymutil"), f"{dev}/usr/bin/dsymutil")
    # the probe uses the overlay options sandbox.sh passes (bubblewrap 0.10 or later); an older bwrap that starts fails every build with "Unknown option --overlay-src"
    if subprocess.run(["bwrap", "--unshare-all", "--die-with-parent", "--ro-bind", "/", "/", "--overlay-src", "/usr/libexec", "--tmp-overlay", "/usr/libexec", "true"],
                      capture_output=True).returncode if shutil_which("bwrap") else 1:
        os.environ["INIX_SANDBOX_NONE"] = "own-fixture"; print("ci_fixture_oracles: bubblewrap cannot start here; building our own fixtures without it")

    def build(name, container, flag, sel, settings=()):
        out = f"{W}/{name}.json"
        cmd = [sys.executable, "-I", f"{HERE}/build_project.py", "--project", f"{REPO}/{container}", flag, sel, "--platform", "ios-simulator", "--work", f"{W}/{name}", "--sdks", sdks, "--pkgs", pkgs, "--out", out,
               "--swbuild", swb, "--swift-build", os.path.join(os.path.dirname(swb), "swift-build"), "--developer-dir", dev, "--host-swift-bin", f"{SW}/bin", "--rcodesign", rc, "--bitcode-strip", strip,
               "--viraptor-actool", actool, "--xcode-version-plist", f"{X}/meta/version.plist"] + [x for v in settings for x in ("--setting", v)]
        for r in (DL, X, os.path.dirname(swb), os.path.dirname(actool), os.path.dirname(rc), os.path.expanduser("~/.swiftpm/swift-sdks")): cmd += ["--ro", r]
        p = subprocess.run(cmd, cwd="/", capture_output=True, text=True); print(p.stdout.strip().splitlines()[-1] if p.stdout.strip() else p.stderr[-400:])
        return json.load(open(out)) if os.path.exists(out) else {"status": "failed", "errors": [p.stderr[-400:]]}

    logs = {lane: blocks(text(f"{a.oracles}/fixtures555-xcode{lane}.txt.gz")) for lane in (26, 27)}
    multi = blocks(text(f"{a.oracles}/multi537-xcode27.txt.gz")); links = {lane: blocks(text(f"{a.oracles}/link557-xcode{lane}.txt.gz")) for lane in (26, 27)}
    built = {}
    for name, c, f, s in BUILDS:
        r = built[name] = build(name, c, f, s)
        if r["status"] != "built": bad.append(f"{name}: Linux build {r['status']}: {r.get('reason') or r.get('errors')}"); continue
        for lane in (26, 27):
            b = logs[lane]; info = json.loads("\n".join(b[f"{name}-Info.json"]))
            c2 = BC.compare(r["paths"], r["info_plist"], [l for l in b[f"{name}-files.txt"] if l.strip()], info, True)
            rest = info_rest(c2, lane); ok = c2["paths_equal"] and not rest
            print(f"fixtures555 Xcode {lane} {name}: {c2['path_count']} paths {'equal' if c2['paths_equal'] else 'DIFFER'}, Info.plist {'equal' if not rest else 'DIFFERS ' + str(rest)}")
            report["bundles"][f"{name}-{lane}"] = c2
            if not ok: bad.append(f"fixtures555 Xcode {lane} {name}: only linux {c2['only_linux']}, only Xcode {c2['only_reference']}, Info.plist {rest}")
    r = build(*WORKSPACE, settings=WS_SETTINGS)
    for lane in (26, 27):
        bad += workspace_check(r, json.load(open(WS_ORACLE.format(lane)))["cells"]["iphonesimulator-Debug"], lane, report)
    for name, t in (("multiapp", "MultiApp"), ("multipkgapp", "MultiPkgApp")):
        if built[name]["status"] != "built": continue
        info = json.loads("\n".join(multi[f"{t}-Info.json"]))
        c2 = BC.compare(built[name]["paths"], built[name]["info_plist"], [l for l in multi[f"{t}-files.txt"] if l.strip()], info, True)
        ours = macho_dylibs(os.path.join(built[name]["product"], t)); theirs = otool_names(multi[f"{t}-otool-L.txt"])
        dy = set(theirs) - {"@rpath/MultiKit.framework/MultiKit"} == set(ours) - {"@rpath/MultiKit.framework/MultiKit"} and ("@rpath/MultiKit.framework/MultiKit" in ours) == ("@rpath/MultiKit.framework/MultiKit" in theirs)
        print(f"multi537 Xcode 27 {t}: {c2['path_count']} paths {'equal' if c2['paths_equal'] else 'DIFFER'}, Info.plist {'equal' if c2['info_plist_equal'] else 'DIFFERS'}, otool -L {len(theirs)} names {'equal' if dy else 'DIFFER'}")
        if not (c2["equal"] and dy): bad.append(f"multi537 {t}: {c2['only_linux']} {c2['only_reference']} {c2['unexpected_differences']}, ours {ours}, Xcode {theirs}")
    for lane in (26, 27):
        for name, t in (("multiapp", "MultiApp"), ("multipkgapp", "MultiPkgApp")):
            if built[name]["status"] != "built": continue
            res = report["links"].setdefault(f"{lane}-{t}", {})
            bb = compare_links(links[lane], f"{W}/{name}/build.log", t, linux_subs(f"{W}/{name}", dev), res, lane)
            print(f"link557 Xcode {lane} {t}: {sum(v == 'equal' for v in res.values())} clang links equal, {len(res) - sum(v == 'equal' for v in res.values())} named, {len(bb)} differ"); bad += bb
    json.dump(report, open(f"{W}/report.json", "w"), indent=1, sort_keys=True)
    print("\n".join(bad) or "fixture oracles: every Linux build equals Xcode 26 and Xcode 27, apart from the differences named in ci_fixture_oracles.py")
    return 1 if bad else 0


def workspace_check(r, oc, lane, report):
    """Differences of the Linux workspace build R (build_project.py result) from the 3.INIX-656 oracle cell OC: the build must be complete (built, or only the ad hoc
    signature check of the unsigned product failed), App.app and Core.framework must equal Xcode's, and each side's embedded Core.framework Info.plist must be the framework's."""
    bad = []; tag = f"fixture-ws Xcode {lane}"
    if not (r["status"] == "built" or r.get("stage") == "sign") or not r.get("product"):
        return [f"{tag}: Linux build {r['status']} at {r.get('stage')}: {(json.dumps(r.get('errors')) + str(r.get('reason')))[:300]}"]
    prod = r["product"]; fw, emb = os.path.join(os.path.dirname(prod), "Core.framework"), os.path.join(prod, "Frameworks", "Core.framework")
    core = BC.compare(BP.bundle_paths(fw), BP.jsonable(BP.info_plist(fw)), oc["core"]["files"], oc["core"]["info_plist"], True) if os.path.isdir(fw) else None
    app = BC.compare(r["paths"], r["info_plist"], oc["files"], oc["info_plist"], True)
    for n, c in (("App.app", app), ("Core.framework", core)):
        if c is None: bad.append(f"{tag}: Linux built no {n}"); continue
        rest = info_rest(c, lane) if n == "App.app" else c["unexpected_differences"]
        print(f"{tag} {n}: {c['path_count']} paths {'equal' if c['paths_equal'] else 'DIFFER'}, Info.plist {'equal' if not rest else 'DIFFERS ' + str(rest)}")
        report["bundles"][f"fixture-ws-{n}-{lane}"] = c
        if not c["paths_equal"] or rest: bad.append(f"{tag} {n}: only linux {c['only_linux']}, only Xcode {c['only_reference']}, Info.plist {rest}")
    if oc["core"]["embedded_info_plist"] != oc["core"]["info_plist"]: bad.append(f"{tag}: Xcode's embedded Core.framework Info.plist is not the framework's")
    if not os.path.isdir(emb) or BP.jsonable(BP.info_plist(emb)) != BP.jsonable(BP.info_plist(fw)): bad.append(f"{tag}: the Linux embedded Core.framework Info.plist is not the framework's")
    return bad


def shutil_which(n):
    import shutil
    return shutil.which(n)


def self_test():
    b = blocks("j\ts\t2026-10-30T01:02:03.4Z =====BEGIN clang-T-ld.txt=====\nj\ts\t2026-10-30T01:02:03.4Z Ld /var/folders/a/T/tmp.X/build/Debug-iphonesimulator/T.app/T normal (in target)\n"
               "j\ts\t2026-10-30T01:02:03.4Z     cd /src\nj\ts\t2026-10-30T01:02:03.4Z     /Volumes/Xcode/Xcode.app/Contents/Developer/usr/bin/clang -Xlinker -reproducible -o /var/folders/a/T/tmp.X/build/Debug-iphonesimulator/T.app/T\n"
               "j\ts\t2026-10-30T01:02:03.4Z =====END clang-T-ld.txt=====\n")
    x = xcode_links(b, "T"); assert list(x) == ["T.app/T"], x
    ra, dropped = strip_flags(norm(x["T.app/T"], XCODE_SUBS), "xcode"); assert ra == ["-o", "$PROD/T.app/T"] and dropped == ["-reproducible"], ra
    rl, dropped = strip_flags(norm(["clang", "-resource-dir", "/x", "-fuse-ld=lld", "--ld-path=/y", "-o", "/w/dd/Products/Debug-iphonesimulator/T.app/T"], linux_subs("/w", "/d")), "linux"); assert rl == ra and len(dropped) == 3, rl
    r = {"unexpected_differences": ["UILaunchScreen"], "info_plist_differences": {"UILaunchScreen": {"linux": {}, "reference": {"UILaunchScreen": {}}}}}
    assert info_rest(r, 26) == [] and info_rest(r, 27) == ["UILaunchScreen"]
    r["info_plist_differences"]["UILaunchScreen"]["linux"] = {"x": 1}; assert info_rest(r, 26) == ["UILaunchScreen"]
    assert lane26(["-a", "-Xlinker", "-add_ast_path", "-Xlinker", "m", "-Xlinker", "-rpath", "-Xlinker", "@loader_path", "@x-linker-args.resp", "-Xlinker", "-dead_strip", "-b"]) == ["-a", "-dead_strip", "-b"]
    assert otool_names(["/x/T:", "\t@rpath/K.framework/K (compatibility version 1.0.0, current version 1.0.0)"]) == ["@rpath/K.framework/K"]
    print("ci_fixture_oracles self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test(); sys.exit(0)
    ap = argparse.ArgumentParser(); ap.add_argument("work"); ap.add_argument("downloads"); ap.add_argument("--oracles", default=ORACLES)
    sys.exit(main(ap.parse_args()))
