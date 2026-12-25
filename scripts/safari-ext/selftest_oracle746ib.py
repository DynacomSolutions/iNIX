#!/usr/bin/env python3
"""10.INIX-746 self-test for scripts/safari-ext/oracle746ib.sh (the Mac oracle for ibtool on the converter's Main.storyboard). Runs on Linux, no Mac.

Usage: python3 -I scripts/safari-ext/selftest_oracle746ib.py     (exit 0 and `oracle746ib selftest: ok` on success)

1. bash -n passes.
2. ORACLE746IB_PREPARE_ONLY=1: the storyboard that the script reads from the converter record is the record's TEXT section byte for byte, and equals
   what scripts/safari-ext/convert.py writes. Each variant differs from its source in the one planned way (restorable, wkWebView, webView outlet).
3. A full run with stand-in Mac tools (a fake ibtool, plutil, sw_vers, xcodebuild, xcrun) reaches `=== INIX-746IB END`, prints the command lines
   with the Xcode flags, and every BEGIN-B64 block that it prints unpacks with scripts/ib/extract_oracle.py to the bytes that the fake ibtool wrote.
"""
import hashlib, os, re, shutil, stat, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "scripts", "ib"))  # python3 -I leaves the script's directory off sys.path
import extract_oracle

SCRIPT = os.path.join(HERE, "oracle746ib.sh")
RECORD = os.path.join(REPO, "docs", "research", "artifacts", "inix-746", "converter-record.txt")
CONVERT = os.path.join(HERE, "convert.py")
SRC = os.path.join(REPO, "examples", "safari-web-extension", "web")
NAME = "Acorn Browser Connector"
SECTION = f"=== INIX-746 TEXT {NAME}/{NAME}/Base.lproj/Main.storyboard"

FAKE_IBTOOL = r'''#!/bin/bash
# stand-in: records its arguments, writes a storyboardc with an Info.plist and a nib that hold the input's sha256
args=("$@"); out=""; link=""; doc=""
while [ $# -gt 0 ]; do
  case "$1" in
    --compile) out=$2; shift 2 ;;
    --compilation-directory) out=$2; shift 2 ;;
    --link) link=$2; shift 2 ;;
    --module|--target-device|--minimum-deployment-target|--output-partial-info-plist|--output-format) [ "$1" = --output-partial-info-plist ] && echo plist > "$2"; shift 2 ;;
    --*) shift ;;
    *) if [ -z "$doc" ]; then doc=$1; fi; shift ;;
  esac
done
if [ -n "$link" ]; then mkdir -p "$link"; cp -R "$doc" "$link/"; echo "/* com.apple.ibtool.document.link */"; exit 0; fi
case "$out" in *.storyboardc) sbc=$out ;; *) sbc=$out/Base.lproj/$(basename "${doc%.storyboard}").storyboardc ;; esac
mkdir -p "$sbc"; h=$(shasum -a 256 "$doc" 2>/dev/null || sha256sum "$doc")
printf 'bplist00-fake %s\n' "${h%% *}" > "$sbc/Info.plist"; printf 'NIBArchive-fake %s\n' "${h%% *}" > "$sbc/NSWindowController-x.nib"
echo "/* com.apple.ibtool.document.compilation-results */"; echo "$sbc"; exit 0
'''
FAKES = {
    "ibtool": FAKE_IBTOOL,
    "plutil": '#!/bin/bash\necho "{ fake plist of $2 }"\n',
    "sw_vers": '#!/bin/bash\necho "ProductVersion: 26.5"\n',
    "xcodebuild": '#!/bin/bash\nif [ "${1:-}" = -version ]; then echo "Xcode 27.0"; else echo fake build; fi\n',
    "xcrun": '#!/bin/bash\nif [ "${1:-}" = --find ]; then echo "/fake/$2"; elif [ "${1:-}" = ibtool ]; then shift; exec ibtool "$@"; else echo 27.0; fi\n',
}


def must(cond, msg):
    if not cond:
        print("FAIL:", msg); sys.exit(1)


def record_section():
    lines = open(RECORD, encoding="utf-8").read().split("\n")
    i = lines.index(SECTION) + 1
    j = next(k for k in range(i, len(lines)) if lines[k].startswith("=== INIX-746 "))
    return "\n".join(lines[i:j - 1]) + "\n"  # the last line of a section is the blank line of the next marker's echo


def run(env, tmp, extra_path=None):
    e = dict(os.environ, TMPDIR=tmp, **env)
    e.pop("RUNNER_TEMP", None)
    if extra_path: e["PATH"] = extra_path + os.pathsep + e["PATH"]
    return subprocess.run(["bash", SCRIPT], capture_output=True, text=True, env=e, timeout=300)


def main():
    must(subprocess.run(["bash", "-n", SCRIPT]).returncode == 0, "bash -n failed")
    must(os.path.isfile(RECORD), f"no record at {RECORD}")
    tmp = tempfile.mkdtemp(prefix="oracle746ib-selftest-", dir=os.environ.get("TMPDIR") or None)
    try:
        # 2. the extraction step alone
        want = record_section()
        p = run({"ORACLE746IB_PREPARE_ONLY": "1"}, tmp)
        must(p.returncode == 0, f"prepare-only exit {p.returncode}\n{p.stdout}{p.stderr}")
        ind = os.path.join(tmp, "oracle746ib", "in")
        rd = lambda v: open(os.path.join(ind, v, "Base.lproj", "Main.storyboard"), encoding="utf-8").read()
        must(rd("BASE") == want, "BASE is not the record's TEXT section")
        must(rd("BASE_PLAIN") == want, "BASE_PLAIN differs from BASE")
        out1 = os.path.join(tmp, "conv")
        c = subprocess.run([sys.executable, "-I", CONVERT, SRC, "--project-location", out1, "--app-name", NAME, "--bundle-identifier", "dev.acorn.Acorn-Browser-Connector",
                            "--macos-only", "--swift", "--no-open", "--no-prompt", "--copy-resources", "--force"], capture_output=True, text=True, timeout=120)
        must(c.returncode == 0, f"convert.py failed: {c.stderr}")
        must(open(os.path.join(out1, NAME, NAME, "Base.lproj", "Main.storyboard"), encoding="utf-8").read() == want, "convert.py output differs from the record")
        sha = hashlib.sha256(want.encode()).hexdigest()
        must(f"BASE 8471 bytes 124 lines sha256 {sha}" in p.stdout, "the printed BASE sha256 is not the sha256 of the record section")
        base = want
        norest = base.replace(' restorable="NO"', "")
        must(norest != base and rd("NOREST") == norest and 'restorable' not in norest, "NOREST is not BASE without restorable")
        noweb = re.sub(r" *<wkWebView .*?</wkWebView>\n", "", base, flags=re.S)
        must(rd("NOWEB") == noweb and "wkWebView" in base and "<wkWebView" not in noweb and "wkWebViewConfiguration" not in noweb, "NOWEB is not BASE without the subtree")
        nooutlet = re.sub(r"\n *<connections>\n *<outlet property=\"webView\"[^\n]*\n *</connections>", "", noweb)
        must(rd("NOWEB_NOOUTLET") == nooutlet and "webView" not in nooutlet.replace("com.apple.WebKit2IBPlugin", ""), "NOWEB_NOOUTLET is not NOWEB without the outlet")
        must(rd("NOREST_NOWEB_NOOUTLET") == nooutlet.replace(' restorable="NO"', ""), "NOREST_NOWEB_NOOUTLET is wrong")
        must("INIX-746IB END" not in p.stdout and "INIX-746IB ENV" not in p.stdout, "prepare-only ran the Mac steps")

        # 3. a whole run with stand-in tools
        bind = os.path.join(tmp, "bin"); os.makedirs(bind)
        for n, body in FAKES.items():
            f = os.path.join(bind, n); open(f, "w").write(body); os.chmod(f, os.stat(f).st_mode | stat.S_IXUSR)
        p = run({"ORACLE746IB_XCODE": "0"}, tmp, bind)
        must(p.returncode == 0, f"full run exit {p.returncode}\n{p.stdout[-2000:]}{p.stderr}")
        out = p.stdout
        must(out.rstrip().endswith("=== INIX-746IB END"), "the run does not end with the END marker")
        for v in ("BASE", "BASE_PLAIN", "NOREST", "NOWEB", "NOWEB_NOOUTLET", "NOREST_NOWEB_NOOUTLET"):
            must(f"=== INIX-746IB VARIANT {v}\n" in out, f"no VARIANT marker for {v}")
            must(f"=== INIX-746IB COMPILE {v}\n" in out and f"=== INIX-746IB LINK {v}\n" in out, f"no COMPILE or LINK marker for {v}")
        must(re.search(r"^\+ ibtool --errors --warnings --notices --module Acorn_Browser_Connector --auto-activate-custom-fonts --target-device mac "
                       r"--minimum-deployment-target 26\.5 --output-partial-info-plist \S+ --output-format human-readable-text --compilation-directory \S+ \S+$", out, re.M),
             "the Xcode-form compile command line is missing")
        must(re.search(r"^\+ ibtool --errors --warnings --output-format human-readable-text --compile \S+ \S+ --module Acorn_Browser_Connector "
                       r"--minimum-deployment-target 26\.5$", out, re.M), "the plain-form compile command line is missing")
        must(out.count("\nexit 0\n") >= 12, "not every ibtool exit code is printed")
        # every B64 block unpacks to what the fake ibtool wrote
        dst = os.path.join(tmp, "unpacked")
        n = extract_oracle.extract(out, dst)
        must(n >= 24, f"only {n} files unpacked")
        info = os.path.join(dst, "746ib", "BASE", "compiled", "Info.plist")
        must(open(info).read().strip() == "bplist00-fake " + sha, "the unpacked compiled Info.plist is not what ibtool wrote")
        for v, doc in (("NOWEB", noweb), ("NOREST", norest)):
            f = os.path.join(dst, "746ib", v, "compiled", "Info.plist")
            must(open(f).read().strip() == "bplist00-fake " + hashlib.sha256(doc.encode()).hexdigest(), f"{v}: the compiler did not get the variant's document")
        sz = os.path.getsize(info)
        must(f"size {sz} sha256 {hashlib.sha256(open(info, 'rb').read()).hexdigest()}" in out, "the printed size and sha256 of a file are wrong")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("oracle746ib selftest: ok")


if __name__ == "__main__":
    main()
