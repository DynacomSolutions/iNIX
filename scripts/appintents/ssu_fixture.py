#!/usr/bin/env python3
"""9.INIX-585: Xcode's App Shortcuts training of the SSUProbe app (appshortcuts-ssu-oracle.yml, job "build and print", iOS) as a committed fixture.

  python3 -I scripts/appintents/ssu_fixture.py LOG OUT_APP_DIR      # make a fixture
  python3 -I scripts/appintents/ssu_fixture.py check RESOURCES       # CI: selftest.py with INIX_SSU_RESOURCES, then ssu_compare.py on every fixture

LOG is the full job log (`gh api repos/OWNER/REPO/actions/jobs/ID/logs`). Writes OUT_APP_DIR/Info.plist (the string and boolean keys of the `plutil -p` print),
OUT_APP_DIR/Metadata.appintents/{root.ssu.yaml, nlu/<md5>.version, nlu/nlu.lzfse} and nlu/nlu.lzfse.raw (Xcode's archive as compression_tool decoded it on the Mac),
so ssu_compare.py runs on Linux: it takes the archive timestamp from the .raw file and compares the compressed bytes. Stdlib only.
"""
import base64, glob, os, plistlib, re, subprocess, sys

PREFIX = re.compile(r"^[^\t]*\t[^\t]*\t\S+Z ")


def sections(log, plat="iOS"):
    out, cur, buf = {}, None, []
    for raw in open(log, errors="replace"):
        t = PREFIX.sub("", raw.rstrip("\n")).replace("﻿", "")
        m = re.fullmatch(r"=====BEGIN (\S+) (.+?)=====", t)
        if m and "%s" not in t: cur, buf = (m.group(1), m.group(2)), []; continue
        if cur and t.startswith("=====END"):
            if cur[0] == plat: out[cur[1]] = buf
            cur = None; continue
        if cur: buf.append(t)
    return out


def main(log, app):
    s = sections(log)
    need = ["root.ssu.yaml", "nlu/nlu.lzfse.b64", "nlu.raw.b64", "Info.plist"]
    miss = [n for n in need if n not in s]
    if miss: sys.exit(f"{log}: no iOS section {miss}")
    md = os.path.join(app, "Metadata.appintents"); os.makedirs(os.path.join(md, "nlu"), exist_ok=True)
    y = s["root.ssu.yaml"]
    while y and y[-1] == "": y.pop()  # the workflow prints a newline after the file
    open(os.path.join(md, "root.ssu.yaml"), "w").write("\n".join(y) + "\n")
    b64 = lambda k: base64.b64decode("".join(x.strip() for x in s[k]))
    open(os.path.join(md, "nlu", "nlu.lzfse"), "wb").write(b64("nlu/nlu.lzfse.b64"))
    open(os.path.join(md, "nlu", "nlu.lzfse.raw"), "wb").write(b64("nlu.raw.b64"))
    for k in s:
        if k.startswith("nlu/") and k.endswith(".version.b64"): open(os.path.join(md, k[:-4]), "wb").write(b64(k))
    info = {}
    for line in s["Info.plist"]:
        m = re.fullmatch(r'\s*"([^"]+)" => (?:"(.*)"|(true|false))', line)
        if m: info[m.group(1)] = m.group(2) if m.group(3) is None else m.group(3) == "true"
    with open(os.path.join(app, "Info.plist"), "wb") as f: plistlib.dump(info, f, sort_keys=True)
    print(app, sorted(os.path.relpath(os.path.join(d, n), app) for d, _, ns in os.walk(app) for n in ns))


HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(os.path.dirname(os.path.dirname(HERE)), "examples", "appintents-ssu-oracle")


def check(res):
    """RESOURCES: SiriSSUKitModel.framework/Versions/A/Resources of an Xcode (CI: the Cirrus image's, scripts/sdk/lazy_xcode.py extract). Exit 1 on any difference."""
    if not os.path.isdir(os.path.join(res, "prefix")): sys.exit(f"{res}: not a SiriSSUKitModel Resources directory")
    bad = subprocess.run([sys.executable, "-I", os.path.join(HERE, "selftest.py")], env=dict(os.environ, INIX_SSU_RESOURCES=res)).returncode != 0
    apps = sorted(glob.glob(os.path.join(FIXTURES, "*", "*.app")))
    for app in apps:
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "ssu_compare.py"), res, os.path.join(app, "Metadata.appintents"),
                            os.path.join(HERE, "fixtures", "ssu", "SSUProbe.swiftconstvalues"), os.path.join(app, "Info.plist")], capture_output=True, text=True)
        same = [l for l in r.stdout.splitlines() if l.startswith(("SAME", "DIFFERENT"))]
        print(os.path.relpath(app, FIXTURES), "rc", r.returncode, "|", "; ".join(same))
        bad |= r.returncode != 0 or not same
    print(f"ssu: {len(apps)} Xcode fixtures, {'all byte-identical' if not bad and apps else 'FAILED'}")
    return 1 if bad or not apps else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["check"] and len(a) == 2: sys.exit(check(a[1]))
    elif len(a) == 2: main(*a)
    else: sys.exit(__doc__)
