#!/usr/bin/env python3
"""10.INIX-723: the whole 7.INIX-448 Mac job (codesign-verify-inix-448.yml, scripts/signing/vm_arm64e_swift.sh) under dxrun, against the Mac.

The job links the nine Linux-built arm64e Swift objects (docs/research/artifacts/inix-448/objs) with Apple ld, prints Apple's
`dyld_info -fixups` of each output, signs it ad hoc with Apple's codesign and runs it; it signs and runs the lld-linked image of the
same object; it prints the crash reports of those images; and it builds four Swift sources with Apple swiftc as a control and runs them.
`run` does every one of those calls under dxrun on the PAC-kept, never-patched shared cache (DXRUN_NOPATCH through the dxtrap plugin,
10.INIX-686; arm64 tools with their PAC keys off through the pinned qemu, 10.INIX-703) and writes the transcript in the Mac job's format.

  python3 -I scripts/darwinuser/pac723.py extract RUNLOG OUT    # `gh run view --log` of codesign-verify-inix-448 -> OUT (normalised)
  python3 -I scripts/darwinuser/pac723.py run OUT               # the job under dxrun (DXTRAP, DXRUN, DXROOT, QEMU) -> OUT/dx-448.txt
  python3 -I scripts/darwinuser/pac723.py compare DX MAC        # offline: every call's rc and output lines; exit 1 on any difference
  python3 -I scripts/darwinuser/pac723.py selftest              # offline: the committed transcripts and broken copies

Normalised on both sides: the job's mktemp directory ($TMP), the runner's checkout prefix, the Xcode path ($XCODE.app); `xcrun TOOL`
is how the Mac job names a tool, and the dxrun side prints the same name. Nothing else is masked. The crash-report section is compared
as written: on the Mac it lists the .ips files of the images that crashed; dxrun writes none, so the section must be empty on both
sides (no image crashed), and a crash on either side is a difference.

Black-box: Apple's ld, dyld_info, codesign and swiftc run unchanged; their outputs are compared as text. Nothing is disassembled."""
import os, re, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
A448 = os.path.join(REPO, "docs", "research", "artifacts", "inix-448")
EVIDENCE = os.path.join(REPO, "docs", "research", "artifacts", "inix-723")
SWFIX = os.path.join(REPO, "scripts", "lld-arm64e", "swfix")
DEV = "/Applications/Xcode_27.app/Contents/Developer"
TC = DEV + "/Toolchains/XcodeDefault.xctoolchain/usr/bin"
SP = DEV + "/Platforms/MacOSX.platform/Developer/SDKs/MacOSX27.0.sdk"
SV = "27.0"
TOOL = {"ld": TC + "/ld", "dyld_info": TC + "/dyld_info", "swiftc": TC + "/swiftc", "codesign": "/usr/bin/codesign"}
XCODE = re.compile(r"/(?:Applications|Volumes/Xcode)/Xcode[^/]*\.app")
CHECKOUT = re.compile(r"/Users/[^/\s]+/(?:[^/\s]+/)*?_work/iNIX/iNIX/")
MACTMP = re.compile(r"(?:/private)?/var/folders/[^/\s]+/[^/\s]+/T/tmp\.\w+")
PREFIX = re.compile(r"^[^\t]*\t[^\t]*\t﻿?\d{4}-\d\d-\d\dT[\d:.]+Z ?(.*)$")


def norm(l):
    return XCODE.sub("$XCODE.app", MACTMP.sub("$TMP", CHECKOUT.sub("", l)).replace("/private$TMP", "$TMP"))


def extract(log, out):
    body = []
    for l in open(log, errors="replace").read().splitlines():
        m = PREFIX.match(l); body.append(m[1] if m else l)
    txt = "\n".join(body)
    i = txt.find("\n=====INIX-448-RESULTS-BEGIN=====\n"); j = txt.find("\n=====INIX-448-RESULTS-END=====")
    if i < 0 or j < i: sys.exit("no INIX-448 results in " + log)
    lines = [norm(l) for l in txt[i + 34:j].splitlines()]
    open(out, "w").write("\n".join(lines) + "\n"); print(out)


def names():
    return sorted(f[:-2] for f in os.listdir(os.path.join(A448, "objs")) if f.endswith(".o"))


def run(out):
    for v in ("DXTRAP", "DXRUN", "DXROOT", "QEMU"):
        if not os.environ.get(v): sys.exit("run needs DXTRAP, DXRUN, DXROOT and QEMU (the pinned qemu-aarch64 with patch 0001)")
    root = os.environ["DXROOT"]; rs = os.path.join(HERE, "run.sh")
    if not os.path.lexists(os.path.join(root, TOOL["swiftc"].lstrip("/"))): sys.exit("the root has no swiftc: apply root/data.txt (swiftc, swift-driver, lib/clang, lib/swift)")
    os.makedirs(out, exist_ok=True)
    w = tempfile.mkdtemp(prefix="inix723-", dir=out)   # a host path: dxrun passes paths outside the root through, as for pac701's codesign
    env = dict(os.environ); env["DXTRAP"] = env["DXTRAP"].split(",")[0]
    for k in ("DXRUN_NOPATCH", "DXRUN_PAC", "DXRUN_TRACE"): env.pop(k, None)
    lines = ["Xcode 27.0", "Build version 27A266a"]   # the root's Xcode (pin xcode-27-cirrus); the Mac job prints xcodebuild -version and sw_vers here
    diags = []

    def call(shown, argv, secs=300, cwd=None):
        p = subprocess.run(["sh", rs, str(secs), *argv], env=env, cwd=cwd or w, capture_output=True, text=True, errors="replace")
        rc = p.returncode if p.returncode >= 0 else 128 - p.returncode
        keep = [l for l in (p.stdout + p.stderr).splitlines() if not l.startswith(("dxrun:", "["))]
        diags.extend(["--- %s rc=%d" % (shown, rc)] + [l for l in p.stderr.splitlines() if l.startswith("dxrun:")][:6])
        lines.append("--- " + norm(shown.replace(w, "$TMP")))
        lines.extend(norm(l.replace(w, "$TMP")) for l in keep)
        lines.append("rc=%d" % rc)
        return rc

    obj = "docs/research/artifacts/inix-448/objs"
    for n in names():
        lines.append("=== " + n)
        os.makedirs(os.path.join(w, obj), exist_ok=True); shutil.copy(os.path.join(A448, "objs", n + ".o"), os.path.join(w, obj))
        o = os.path.join(w, obj, n + ".o"); ap = os.path.join(w, "apple-" + n)
        largs = ["-arch", "arm64e", "-platform_version", "macos", "26.0", SV, "-syslibroot", SP, "-lSystem", "-framework", "Foundation", "-L" + SP + "/usr/lib/swift"]
        call("xcrun ld %s %s -o %s" % (" ".join(largs), o.replace(w + "/", ""), ap), [TOOL["ld"], *largs, o, "-o", ap])
        call("xcrun dyld_info -fixups " + ap, [TOOL["dyld_info"], "-fixups", ap])
        call("codesign -s - -f " + ap, [TOOL["codesign"], "-s", "-", "-f", ap])
        lines.append("RUN apple-ld " + n); call(ap, [ap], 120)
        lld = os.path.join(A448, "lld", n)
        if os.path.exists(lld):
            lp = os.path.join(w, "lld-" + n); shutil.copy(lld, lp); os.chmod(lp, 0o755)
            call("codesign -s - -f " + lp, [TOOL["codesign"], "-s", "-", "-f", lp])
            lines.append("RUN lld " + n); call(lp, [lp], 120)
    lines.append("##### crash reports of the images above")
    crashed = [l for l in diags if re.search(r"dxrun: .*(?:EXC_|signal|fault)", l)]
    lines.extend("== dxrun fault " + l for l in crashed)   # the Mac lists .ips files here; dxrun's own fault reports stand in, so a crash shows on both sides
    for src in sorted(f for f in os.listdir(SWFIX) if f.endswith(".swift")):
        b = src[:-6]; s = os.path.join(w, "scripts/lld-arm64e/swfix", src); os.makedirs(os.path.dirname(s), exist_ok=True); shutil.copy(os.path.join(SWFIX, src), s)
        lines.append("=== Apple swiftc control " + b)
        c = os.path.join(w, "control-" + b)
        call("xcrun swiftc -target arm64e-apple-macos26.0 %s -o %s" % (s.replace(w + "/", ""), c),
             [TOOL["swiftc"], "-target", "arm64e-apple-macos26.0", "-sdk", SP, s, "-o", c], 1800)   # -sdk: what xcrun puts in SDKROOT on the Mac
        lines.append("RUN apple-swiftc control " + b); call(c, [c], 120)
    shutil.rmtree(w, ignore_errors=True)
    f = os.path.join(out, "dx-448.txt"); open(f, "w").write("\n".join(lines) + "\n")
    open(os.path.join(out, "dxrun-diag.txt"), "w").write("\n".join(diags) + "\n"); print(f)


def calls(txt):
    """[(section, command, rc, lines)] in order. A command's own path arguments are compared after normalisation."""
    out = []; sec = None; cur = None
    for l in txt.splitlines():
        if l.startswith(("=====INIX-448", "Xcode ", "Build version", "ProductName:", "ProductVersion:", "BuildVersion:")): continue
        if l.startswith(("=== ", "##### ")) and cur is None: sec = l; out.append((sec, None, None, [])); continue
        if l.startswith("RUN ") and cur is None: continue
        m = re.match(r"--- (.*)$", l)
        if m and cur is None: cur = [sec, m[1], None, []]; continue
        m = re.match(r"rc=(-?\d+)$", l)
        if m and cur is not None: cur[2] = int(m[1]); out.append(tuple(cur)); cur = None; continue
        if cur is not None: cur[3].append(l)
        elif sec and sec.startswith("##### crash"): out[-1][3].append(l)
    return out


def canon(cmd):
    # the Mac prints the object as $CHECKOUT/docs/...; the dxrun side runs it from $TMP (both forms name the same committed file)
    return re.sub(r"\$TMP/(docs/research/artifacts/inix-448/objs/|scripts/lld-arm64e/swfix/)", r"\1", cmd)


def compare_text(dx, mac):
    a, b = calls(dx), calls(mac); bad = []; eq = 0
    if len(a) != len(b): bad.append("call count: dxrun %d, Mac %d" % (len(a), len(b)))
    for x, y in zip(a, b):
        if (x[0], canon(x[1] or "")) != (y[0], canon(y[1] or "")): bad.append("order: dxrun %r, Mac %r" % (x[:2], y[:2])); continue
        if x[1] is None:
            if x[3] != y[3]: bad.append("%s: dxrun %r, Mac %r" % (x[0], x[3][:3], y[3][:3]))
            continue
        if x[2] != y[2] or x[3] != y[3]:
            d = next((i for i, (p, q) in enumerate(zip(x[3], y[3])) if p != q), min(len(x[3]), len(y[3])))
            bad.append("%s / %s: rc %s vs %s; line %d: dxrun %r, Mac %r" % (x[0], x[1][:60], x[2], y[2], d,
                       x[3][d] if d < len(x[3]) else None, y[3][d] if d < len(y[3]) else None))
        else: eq += 1
    return eq, bad


def compare(dx, mac):
    eq, bad = compare_text(open(dx).read(), open(mac).read())
    for l in bad: print("DIFF " + l)
    print("pac723 compare: %d calls EQ, %d DIFF (%s against %s)" % (eq, len(bad), os.path.relpath(dx, REPO), os.path.relpath(mac, REPO)))
    return 0 if not bad and eq else 1


def selftest():
    dx = open(os.path.join(EVIDENCE, "dx-448.txt")).read(); mac = open(os.path.join(EVIDENCE, "mac-448-x27.txt")).read()
    eq, bad = compare_text(dx, mac); assert not bad and eq == len([c for c in calls(mac) if c[1]]), bad
    n = names(); assert len(n) == 9, n
    kinds = [c[1].split()[0:2] for c in calls(mac) if c[1]]
    assert sum(k == ["xcrun", "ld"] for k in kinds) == 9 and sum(k == ["xcrun", "swiftc"] for k in kinds) == 4, kinds
    broken = [("\n3\nrc=0\n", "\n4\nrc=0\n"), ("replacing existing signature\nrc=0", "replacing existing signature\nrc=1"),
              ("auth-bind  libobjc/_objc_opt_self (div=0x0000 ad=1 key=IA)", "auth-bind  libobjc/_objc_opt_self (div=0x0001 ad=1 key=IA)"),
              ("##### crash reports of the images above\n", "##### crash reports of the images above\n== dxrun fault x\n")]
    for old, new in broken:
        assert old in dx, old
        assert compare_text(dx.replace(old, new, 1), mac)[1], new
    assert compare_text(dx.rsplit("=== Apple swiftc control", 1)[0], mac)[1]
    print("pac723 selftest: %d calls EQ in the committed transcripts; %d broken copies and a cut transcript caught" % (eq, len(broken)))


def main(a):
    if a[:1] == ["extract"] and len(a) == 3: return extract(a[1], a[2])
    if a[:1] == ["run"] and len(a) == 2: return run(a[1])
    if a[:1] == ["compare"] and len(a) == 3: return compare(a[1], a[2])
    if a == ["selftest"]: return selftest()
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
