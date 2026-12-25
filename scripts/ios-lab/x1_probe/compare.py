#!/usr/bin/env python3
"""7.INIX-510: compare the patched clang's arm64e.x1 code for x1_probe/addpt.c with Xcode 27's `otool -tv` (read here through llvm-objdump -d) (docs/research/artifacts/inix-510/xcode27-addpt-*.txt), function by function.
  python3 -I scripts/ios-lab/x1_probe/compare.py --clang CLANG --downloads DIR --objdump llvm-objdump [--levels O0 O1 O2 Os] [--out DIR]
Branch targets, addresses and vector register spelling are normalised; prints one line per function and exits 1 when a function in --must-match differs."""
import argparse, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ART = os.path.join(HERE, "..", "..", "..", "docs", "research", "artifacts", "inix-510")


def norm_line(l):
    l = re.sub(r"^[0-9a-f]{16}\s+", "", l.strip())
    l = re.sub(r"^[0-9a-f]+:\s+", "", l)  # llvm-objdump "  1c:  insn"
    l = re.sub(r"\s*;.*$", "", l)
    l = re.sub(r"\s*<[^>]*>$", "", l)
    l = re.sub(r"@PAGE(OFF)?|lCPI\d+_\d+", "", l)
    l = re.sub(r"#?-?0x[0-9a-f]+", "N", l)
    l = re.sub(r"\s+", " ", l)
    # vector syntax: Apple `add.2d v0, v4, v0`, LLVM `add v0.2d, v4.2d, v0.2d`: both reduced to the mnemonic plus the register numbers
    m = re.match(r"([a-z0-9]+)(?:\.(\w+))? (.*)$", l)
    if m and ("v" in m.group(3)) and re.search(r"\bv\d", m.group(3)):
        return m.group(1) + " " + re.sub(r"\.\w+", "", m.group(3))
    return l.replace(", ", ",")


def functions(text):
    out, cur = {}, None
    for l in text.splitlines():
        m = re.match(r"^(?:[0-9a-f]+ <)?(_\w+|ltmp\d+)>?:$", l.strip())
        if m:
            cur = m.group(1); out[cur] = []
            if cur.startswith("ltmp"):  # the first function shares its address with the local label
                cur = "_FIRST"; out[cur] = []
        elif cur and l.strip() and not l.startswith(("(", "/", "Disassembly")) and not l.strip().endswith(":") and not l.strip().startswith("/"):
            out[cur].append(norm_line(l))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clang", required=True); ap.add_argument("--downloads", required=True); ap.add_argument("--objdump", required=True)
    ap.add_argument("--levels", nargs="*", default=["O0", "O1", "O2", "Os"]); ap.add_argument("--out", default="/tmp/x1-probe")
    ap.add_argument("--must-match", nargs="*", default=[])
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True)
    sdk = f"{a.downloads}/xcode-27-cirrus/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk"
    bad = 0; tot = same = 0
    for lv in a.levels:
        obj = f"{a.out}/addpt-{lv}.o"
        subprocess.run([a.clang, "-target", "arm64e-apple-ios27.0", "-isysroot", sdk, f"-{lv}", "-mcpu=apple-a20", "-c", f"{HERE}/addpt.c", "-o", obj], check=True)
        ours = functions(subprocess.run([a.objdump, "-d", "--no-show-raw-insn", obj], capture_output=True, text=True, check=True).stdout)
        ref = functions(open(f"{ART}/xcode27-addpt-{lv}.txt").read())
        first = next(iter(ref)); ours = {(first if k == "_FIRST" else k): v for k, v in ours.items()}
        for fn in ref:
            tot += 1
            eq = ours.get(fn) == ref[fn]; same += eq
            print(f"{lv} {fn[1:]:14s} {'same' if eq else 'DIFF'}")
            if not eq and fn[1:] in a.must_match: bad = 1
            if not eq and os.environ.get("X1_VERBOSE"):
                print("   xcode:", " | ".join(ref[fn])[:300]); print("   ours: ", " | ".join(ours.get(fn, ["<missing>"]))[:300])
    print(f"{same} of {tot} functions equal")
    return bad


sys.exit(main())
