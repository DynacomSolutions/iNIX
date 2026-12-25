#!/usr/bin/env python3
"""10.INIX-746 self-test for scripts/safari-ext/convert.py, the Linux stand-in for `xcrun safari-web-extension-converter`.

Usage: python3 -I scripts/safari-ext/selftest_convert.py     (exit 0 and `safari-ext convert selftest: ok` on success)

It runs convert.py on examples/safari-web-extension/web with the flags the consumer's build-safari.sh uses, then checks the project shape,
the copied resources, the extension plist, repeatability, --force and the refused flags. If the Mac record
docs/research/artifacts/inix-746/converter-record.txt exists (the log of scripts/safari-ext/oracle746.sh), it also compares with the record:
  - the exit code and the stdout (the project location is masked), and the `--help` text, byte for byte;
  - the file list and every text file, byte for byte. Masked: the pbxproj object IDs (random in Apple's tool too) and the user and date in the
    Swift file headers. The pbxproj lines compare in order, except the file lists of the PBXResourcesBuildPhase objects, which compare as sets
    because the real tool's order there follows no known rule (convert.py RESOURCE_PHASE_SORT);
  - the PNGs: Resources/Icon.png is a byte copy of the largest manifest icon (same sha256 as the record). The ten AppIcon files have the
    pixel sizes that their names say, and the same equal pairs as the record (16@2x = 32@1x, 128@2x = 256@1x, 256@2x = 512@1x).
    Apple's resampler is not reproduced, so the bytes of the AppIcon files are not compared.
"""
import getpass, hashlib, os, plistlib, re, shutil, struct, subprocess, sys, tempfile
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "scripts", "xcodeproj-ingest"))  # python3 -I leaves the script's directory off sys.path
import ingest  # the repo's own pbxproj reader

CONVERT = os.path.join(HERE, "convert.py")
SRC = os.path.join(REPO, "examples", "safari-web-extension", "web")
RECORD = os.path.join(REPO, "docs", "research", "artifacts", "inix-746", "converter-record.txt")
NAME = "Acorn Browser Connector"          # the app name a consumer passes
BID = "dev.acorn.Acorn-Browser-Connector"  # the bundle identifier a consumer passes
EXT = NAME + " Extension"
SAMPLE_FLAGS = ["--app-name", NAME, "--bundle-identifier", BID, "--macos-only", "--swift", "--no-open", "--no-prompt", "--copy-resources", "--force"]


def run(args, **kw):
    return subprocess.run([sys.executable, "-I", CONVERT] + args, capture_output=True, text=True, timeout=120, **kw)


def convert(out, flags=None, src=SRC):
    return run([src, "--project-location", out] + (SAMPLE_FLAGS if flags is None else flags))


def tree(root):
    """Relative path -> (is_executable, sha256 or None for a directory)."""
    r = {}
    for d, dirs, files in os.walk(root):
        for n in dirs:
            r[os.path.relpath(os.path.join(d, n), root)] = (False, None)
        for n in files:
            p = os.path.join(d, n)
            r[os.path.relpath(p, root)] = (os.access(p, os.X_OK), hashlib.sha256(open(p, "rb").read()).hexdigest())
    return r


ID_RE = re.compile(r"\b[0-9A-F]{24}\b")
CREATED_RE = re.compile(r"^//  Created by \S+ on \d\d/\d\d/\d{4}\.$", re.M)


def masked(rel, data):
    """File bytes with the parts masked that differ from run to run: the pbxproj IDs and the user and date of the Swift headers."""
    if rel.endswith("project.pbxproj"):
        return ID_RE.sub("ID", data.decode("utf-8")).encode()
    if rel.endswith(".swift"):
        return CREATED_RE.sub("//  Created by USER on DATE.", data.decode("utf-8")).encode()
    return data


def norm_tree(root):
    """tree(root) with the masks of masked() applied: two runs must agree on it."""
    r = {}
    for rel, (x, h) in tree(root).items():
        r[rel] = (x, h if h is None else hashlib.sha256(masked(rel, open(os.path.join(root, rel), "rb").read())).hexdigest())
    return r


def must(cond, msg):
    if not cond:
        raise AssertionError(msg)


def settings(objs, target, name):
    """Build settings of one configuration of a target, with the project's settings underneath."""
    def of(owner):
        lst = objs[owner["buildConfigurationList"]]
        return [objs[c] for c in lst["buildConfigurations"] if objs[c]["name"] == name][0]["buildSettings"]
    proj = [o for o in objs.values() if o["isa"] == "PBXProject"][0]
    return {**of(proj), **of(target)}


def check_project(out):
    app_dir = os.path.join(out, NAME)
    # consumer: find OUT -maxdepth 2 -name '*.xcodeproj'
    found = sorted(os.path.relpath(p, out) for p in
                   [os.path.join(out, n) for n in os.listdir(out) if n.endswith(".xcodeproj")] +
                   [os.path.join(out, d, n) for d in os.listdir(out) if os.path.isdir(os.path.join(out, d))
                    for n in os.listdir(os.path.join(out, d)) if n.endswith(".xcodeproj")])
    must(found == [os.path.join(NAME, NAME + ".xcodeproj")], f"xcodeproj at maxdepth 2: {found}")
    xp = os.path.join(app_dir, NAME + ".xcodeproj")
    must(os.path.isfile(os.path.join(xp, "project.xcworkspace", "contents.xcworkspacedata")), "workspace data missing")
    must(not os.path.exists(os.path.join(xp, "xcshareddata")), "the real tool writes no shared scheme")

    # the repo's reader parses the project
    d = ingest.parse_plist(open(os.path.join(xp, "project.pbxproj"), encoding="utf-8").read())
    objs = d["objects"]
    must(d["rootObject"] in objs and objs[d["rootObject"]]["isa"] == "PBXProject", "rootObject is not a PBXProject")
    proj = objs[d["rootObject"]]
    targets = [objs[t] for t in proj["targets"]]
    must(len(targets) == 2 and all(t["isa"] == "PBXNativeTarget" for t in targets), "two native targets expected")
    by = {t["name"]: t for t in targets}
    must(set(by) == {NAME, EXT}, f"target names {sorted(by)}")
    app, ext = by[NAME], by[EXT]
    must(app["productType"] == "com.apple.product-type.application", app["productType"])
    must(ext["productType"] == "com.apple.product-type.app-extension", ext["productType"])
    for t, bid in ((app, BID), (ext, BID + ".Extension")):
        for cfg in ("Debug", "Release"):
            s = settings(objs, t, cfg)
            must(s["PRODUCT_BUNDLE_IDENTIFIER"] == bid, f"{t['name']} {cfg} bundle id {s.get('PRODUCT_BUNDLE_IDENTIFIER')}")
            must(s["SDKROOT"] == "macosx", f"{t['name']} {cfg} SDKROOT {s.get('SDKROOT')}")
            must("MACOSX_DEPLOYMENT_TARGET" in s, f"{t['name']} {cfg} has no deployment target")
    must(objs[app["productReference"]]["path"] == NAME + ".app", "app product reference")
    must(objs[ext["productReference"]]["path"] == EXT + ".appex", "extension product reference")

    # the app embeds the extension: PBXCopyFilesBuildPhase to PlugIns
    copies = [objs[p] for p in app["buildPhases"] if objs[p]["isa"] == "PBXCopyFilesBuildPhase"]
    must(len(copies) == 1 and copies[0]["dstSubfolder"] == "PlugIns", f"embed phase {copies}")
    must([objs[f]["fileRef"] for f in copies[0]["files"]] == [ext["productReference"]], "embed phase does not hold the extension product")
    deps = [objs[x] for x in app["dependencies"]]
    must(len(deps) == 1 and deps[0]["target"] in objs and objs[deps[0]["target"]]["name"] == EXT, "app does not depend on the extension")

    # --copy-resources: each top-level entry of the source is a file reference in the extension's Resources phase; both targets compile Swift
    for t, swift in ((app, {"AppDelegate.swift", "ViewController.swift"}), (ext, {"SafariWebExtensionHandler.swift"})):
        srcs = [objs[p] for p in t["buildPhases"] if objs[p]["isa"] == "PBXSourcesBuildPhase"][0]
        must({os.path.basename(objs[objs[f]["fileRef"]]["path"]) for f in srcs["files"]} == swift, f"{t['name']} sources")
    res = [objs[p] for p in ext["buildPhases"] if objs[p]["isa"] == "PBXResourcesBuildPhase"][0]
    must(sorted(objs[objs[f]["fileRef"]]["path"] for f in res["files"]) == sorted("Resources/" + n for n in os.listdir(SRC)), "extension resources phase")

    # --copy-resources: every source file is copied byte for byte into the extension Resources
    res_dir = os.path.join(app_dir, EXT, "Resources")
    n = 0
    for dp, _, files in os.walk(SRC):
        for f in files:
            rel = os.path.relpath(os.path.join(dp, f), SRC)
            must(open(os.path.join(SRC, rel), "rb").read() == open(os.path.join(res_dir, rel), "rb").read(), f"resource {rel} differs")
            n += 1
    must(n >= 6, f"fixture too small ({n} files)")

    # the extension plist and handler
    ip = plistlib.load(open(os.path.join(app_dir, EXT, "Info.plist"), "rb"))
    must(ip["NSExtension"]["NSExtensionPointIdentifier"] == "com.apple.Safari.web-extension", ip)
    must(ip["NSExtension"]["NSExtensionPrincipalClass"] == "$(PRODUCT_MODULE_NAME).SafariWebExtensionHandler", ip)
    must(ip == {"NSExtension": ip["NSExtension"]}, f"the extension plist holds more than NSExtension: {sorted(ip)}")
    app_ip = plistlib.load(open(os.path.join(app_dir, NAME, "Info.plist"), "rb"))
    must(app_ip == {"SFSafariWebExtensionConverterVersion": "27.0"}, f"app Info.plist {app_ip}")
    h = open(os.path.join(app_dir, EXT, "SafariWebExtensionHandler.swift"), encoding="utf-8").read()
    for tok in ("NSExtensionRequestHandling", "SFExtensionMessageKey", "SFExtensionProfileKey", "os_log"):
        must(tok in h, f"handler lacks {tok}")
    for base in (NAME, EXT):
        must(not [f for f in os.listdir(os.path.join(app_dir, base)) if f.endswith(".entitlements")], f"{base} has an entitlements file: the real tool writes none")
    # the app side
    for rel in ("AppDelegate.swift", "ViewController.swift", "Base.lproj/Main.storyboard", "Assets.xcassets/Contents.json",
                "Assets.xcassets/AppIcon.appiconset/Contents.json", "Assets.xcassets/AccentColor.colorset/Contents.json",
                "Assets.xcassets/LargeIcon.imageset/Contents.json", "Resources/Base.lproj/Main.html", "Resources/Script.js",
                "Resources/Style.css", "Resources/Icon.png", "Info.plist"):
        must(os.path.isfile(os.path.join(app_dir, NAME, rel)), f"app file {rel} missing")
    ET.parse(os.path.join(app_dir, NAME, "Base.lproj", "Main.storyboard"))  # well-formed
    # the repo's full reader accepts the project
    plan = ingest.ingest(xp)
    must(len(plan["projects"][0]["targets"]) == 2, "ingest.py does not see two targets")


def parse_record(path):
    """The oracle log: `=== INIX-746 NAME [arg]` markers; returns {(NAME, arg): text}. The text is exactly the bytes of the section:
    the marker is preceded by one `echo` newline, which the join drops."""
    out, cur, buf = {}, None, []
    for ln in open(path, encoding="utf-8").read().split("\n"):
        m = re.match(r"^=== INIX-746 (\S+)(?: (.*))?$", ln)
        if m:
            if cur: out[cur] = "\n".join(buf)
            cur, buf = (m.group(1), m.group(2) or ""), []
        elif cur:
            buf.append(ln)
    if cur: out[cur] = "\n".join(buf)
    return out


def pbx_lines(text):
    """pbxproj lines with the IDs masked. The file lists of the PBXResourcesBuildPhase objects are sorted: the real tool's order there is unknown."""
    lines, out, i, in_res = ID_RE.sub("ID", text).split("\n"), [], 0, False
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("/* Begin "): in_res = ln == "/* Begin PBXResourcesBuildPhase section */"
        if in_res and ln.strip() == "files = (":
            j = i + 1
            while lines[j].strip() != ");": j += 1
            out += [ln] + sorted(lines[i + 1:j]) + [lines[j]]
            i = j + 1
            continue
        out.append(ln)
        i += 1
    return out


def png_size(data):
    must(data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR", "not a PNG")
    return struct.unpack(">II", data[16:24])


def check_pngs(out, rec):
    """Icon.png and the AppIcon set against the record. See the module docstring for what is and is not compared."""
    shas = {}
    for ln in rec[("BINARY", "")].split("\n"):
        m = re.match(r"^([0-9a-f]{64})  (.+)$", ln)
        if m: shas[m.group(2)] = m.group(1)
    base = os.path.join(out, NAME, NAME)
    icon = open(os.path.join(base, "Resources", "Icon.png"), "rb").read()
    want = shas[f"{NAME}/{NAME}/Resources/Icon.png"]
    must(hashlib.sha256(icon).hexdigest() == want, "Resources/Icon.png differs from the record's sha256")
    big = open(os.path.join(SRC, "icons", "icon-128.png"), "rb").read()
    must(icon == big and hashlib.sha256(big).hexdigest() == shas[f"{NAME}/{EXT}/Resources/icons/icon-128.png"], "Icon.png is not a copy of icons/icon-128.png")
    mine, theirs = {}, {}
    for d, _, fs in os.walk(os.path.join(base, "Assets.xcassets", "AppIcon.appiconset")):
        for f in fs:
            if not f.endswith(".png"): continue
            m = re.fullmatch(r"mac-icon-(\d+)@(\d)x\.png", f)
            must(m, f"unexpected AppIcon file {f}")
            px = int(m.group(1)) * int(m.group(2))
            data = open(os.path.join(d, f), "rb").read()
            must(png_size(data) == (px, px), f"{f} is {png_size(data)}, not {px}x{px}")
            mine[f] = hashlib.sha256(data).hexdigest()
            theirs[f] = shas[f"{NAME}/{NAME}/Assets.xcassets/AppIcon.appiconset/{f}"]
    must(len(mine) == 10, f"{len(mine)} AppIcon files")

    def pairs(h):
        by = {}
        for f, s in h.items(): by.setdefault(s, []).append(f)
        return sorted(sorted(v) for v in by.values() if len(v) > 1), len(by)
    must(pairs(mine) == pairs(theirs), f"AppIcon equal pairs differ: {pairs(mine)} against the record's {pairs(theirs)}")
    must(pairs(theirs) == ([["mac-icon-128@2x.png", "mac-icon-256@1x.png"], ["mac-icon-16@2x.png", "mac-icon-32@1x.png"],
                            ["mac-icon-256@2x.png", "mac-icon-512@1x.png"]], 7), "the record's equal pairs changed")


def compare_record(out, run_out, out_arg):
    rec = parse_record(RECORD)
    # the exit code and the stdout of the converter
    conv = rec[("CONVERT", "")].rstrip("\n").split("\n")
    m = re.fullmatch(r"exit (\d+)", conv[-1])
    must(m, "the record's CONVERT section has no exit line")
    must(run_out.returncode == int(m.group(1)), f"exit code {run_out.returncode}, the record has {m.group(1)}")
    want = conv[:-1]
    must(want[0].startswith("Xcode Project Location: "), "the record's first stdout line")
    want[0] = "Xcode Project Location: <OUT>"
    have = run_out.stdout.split("\n")
    must(have and have[-1] == "", "stdout does not end with a newline")
    have = have[:-1]
    loc = "Xcode Project Location: " + os.path.abspath(out_arg)
    must(have[0] == loc, f"first stdout line {have[0]!r}, expected {loc!r}")
    have[0] = "Xcode Project Location: <OUT>"
    must(have == want, "stdout differs from the record:\n  record: %r\n  here:   %r" % (want, have))
    # --help
    h = run(["--help"])
    must(h.returncode == 0 and h.stdout == rec[("HELP", "")], f"--help differs from the record (exit {h.returncode}): {h.stdout!r}")
    # the file list
    must(("FILES", "") in rec, "record has no FILES section")
    want = sorted(x[2:] if x.startswith("./") else x for x in rec[("FILES", "")].split("\n") if x.strip())
    have = sorted(os.path.relpath(os.path.join(d, f), out) for d, _, fs in os.walk(out) for f in fs)
    must(want == have, "file list differs from the Mac record:\n  only in record: %s\n  only here: %s" % (sorted(set(want) - set(have)), sorted(set(have) - set(want))))
    # the text files, byte for byte (plists by value: the record shows plutil's XML)
    n = 0
    for (kind, rel), text in sorted(rec.items()):
        if kind != "TEXT": continue
        n += 1
        mine = open(os.path.join(out, rel), "rb").read().decode("utf-8")
        if rel.endswith((".plist", ".entitlements")):
            must(plistlib.loads(mine.encode()) == plistlib.loads(text.encode()), f"{rel}: plist differs from the Mac record")
        elif rel.endswith("project.pbxproj"):
            a, b = pbx_lines(mine), pbx_lines(text)
            for i, (x, y) in enumerate(zip(a, b)):
                must(x == y, f"{rel}: line {i + 1} differs from the Mac record (IDs masked):\n  record: {y}\n  here:   {x}")
            must(len(a) == len(b), f"{rel}: {len(a)} lines, the record has {len(b)}")
        elif rel.endswith(".swift"):
            must(CREATED_RE.search(mine) and CREATED_RE.search(mine).group(0).startswith("//  Created by " + getpass.getuser() + " on "), f"{rel}: header user")
            must(masked(rel, mine.encode()) == masked(rel, text.encode()), f"{rel}: differs from the Mac record")
        else:
            must(mine == text, f"{rel}: differs from the Mac record")
    must(n >= 20, f"only {n} text files in the record")
    check_pngs(out, rec)
    # a pbxproj ID is 24 upper-case hex digits, unique, and every ID that is used is defined
    pb = open(os.path.join(out, NAME, NAME + ".xcodeproj", "project.pbxproj"), encoding="utf-8").read()
    defined = re.findall(r"^\t\t([0-9A-F]{24}) (?:/\*.*?\*/ )?= ", pb, re.M)
    must(len(defined) == len(set(defined)), "duplicate pbxproj IDs")
    must(set(ID_RE.findall(pb)) == set(defined), "a pbxproj ID is used but not defined, or defined but not used")


def main():
    tmp = tempfile.mkdtemp(prefix="safari-ext-selftest-", dir=os.environ.get("TMPDIR") or None)
    try:
        out1, out2 = os.path.join(tmp, "o1"), os.path.join(tmp, "o2")
        run1 = convert(out1)
        must(run1.returncode == 0, f"convert failed: {run1.returncode}\n{run1.stdout}{run1.stderr}")
        check_project(out1)

        # twice gives the same tree but for the random pbxproj IDs (and the user and date in the Swift headers, which do not change within a run)
        p = convert(out2)
        must(p.returncode == 0, p.stderr)
        pbx = os.path.join(NAME, NAME + ".xcodeproj", "project.pbxproj")
        id1, id2 = (set(ID_RE.findall(open(os.path.join(o, pbx), encoding="utf-8").read())) for o in (out1, out2))
        must(id1 and not (id1 & id2), "the pbxproj IDs of two runs are not random")
        must(norm_tree(out1) == norm_tree(out2), "two runs differ by more than the pbxproj IDs")

        # --force: without it an existing folder is an error and nothing changes; with it the folder is replaced
        before = tree(out1)
        flags = [f for f in SAMPLE_FLAGS if f != "--force"]
        p = convert(out1, flags)
        must(p.returncode == 1 and "exists" in p.stderr, f"existing folder without --force: {p.returncode} {p.stderr}")
        must(tree(out1) == before, "a refused run changed the output")
        stray = os.path.join(out1, NAME, "stray.txt"); open(stray, "w").write("x")
        os.makedirs(os.path.join(out1, "Other App")); open(os.path.join(out1, "Other App", "keep.txt"), "w").write("x")
        p = convert(out1)
        must(p.returncode == 0 and not os.path.exists(stray), "--force did not replace the folder")
        must(os.path.isfile(os.path.join(out1, "Other App", "keep.txt")), "--force removed a sibling folder")
        os.remove(os.path.join(out1, "Other App", "keep.txt")); os.rmdir(os.path.join(out1, "Other App"))
        must(norm_tree(out1) == norm_tree(out2), "output after --force differs")

        # refused and unknown flags
        p = convert(os.path.join(tmp, "o3"), SAMPLE_FLAGS + ["--no-such-flag"])
        must(p.returncode == 2, f"unknown flag exit {p.returncode}")
        for bad, flags in (("--ios-only", [f for f in SAMPLE_FLAGS if f != "--macos-only"] + ["--ios-only"]),
                           ("--objc", [f for f in SAMPLE_FLAGS if f != "--swift"] + ["--objc"]),
                           ("--rebuild-project", SAMPLE_FLAGS + ["--rebuild-project", os.path.join(tmp, "o1")])):
            p = convert(os.path.join(tmp, "o3"), flags)
            must(p.returncode == 3 and "not supported" in p.stderr, f"{bad}: exit {p.returncode}, {p.stderr!r}")
        p = convert(os.path.join(tmp, "o3"), [f for f in SAMPLE_FLAGS if f != "--macos-only"])
        must(p.returncode == 3 and "not supported" in p.stderr, f"a run without --macos-only must be refused with exit 3: {p.returncode}")
        must(not os.path.exists(os.path.join(tmp, "o3")), "a refused run wrote output")
        empty = os.path.join(tmp, "empty"); os.makedirs(empty)
        p = convert(os.path.join(tmp, "o3"), src=empty)
        must(p.returncode == 1 and "manifest.json" in p.stderr, f"a source without manifest.json: {p.returncode} {p.stderr!r}")

        # the Mac record, when it exists
        if os.path.exists(RECORD):
            compare_record(out1, run1, out1)  # run1 is the stdout of the first run, which wrote out1
            print("Mac record compared: ok")
        else:
            print("Mac record docs/research/artifacts/inix-746/converter-record.txt missing: skipped the comparison")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("safari-ext convert selftest: ok")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print(f"safari-ext convert selftest: FAIL: {e}", file=sys.stderr)
        sys.exit(1)
