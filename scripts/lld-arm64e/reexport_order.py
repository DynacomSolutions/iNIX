#!/usr/bin/env python3
"""10.INIX-782: link one fixture with the stock and the patched ld64.lld and show which dylib each symbol binds to.

  python3 -I scripts/lld-arm64e/reexport_order.py --stock LD64 --patched LD64 --llvm-bin DIR --work DIR
  python3 -I scripts/lld-arm64e/reexport_order.py --self-test

The fixture is the one of lld/test/MachO/reexport-explicit-first.s in lld-reexport-order.patch. ApplicationServices re-exports CFNetwork.
Both export _NSHTTPCookieName. Apple ld64 binds it to Foundation (explicit dylib first). Stock lld binds it to CFNetwork and adds a load command.
Second case: AppKit re-exports ApplicationServices and then Foundation, and the link names -framework AppKit -framework Foundation. Foundation is
loaded as a re-export before its own flag is read. Same expectation.
Exit 0 only if the stock lld shows the bug, the patched lld does not, in both cases, and both bind _CFNetworkOnly to CFNetwork.
"""
import argparse, os, re, shutil, subprocess, sys

CFN = "/System/Library/Frameworks/CFNetwork.framework/CFNetwork"
TBD = '''--- !tapi-tbd
tbd-version: 4
targets: [ arm64-macos ]
install-name: '%s'
%s...
'''
EXPORT = "exports:\n  - targets: [ arm64-macos ]\n    symbols: [ %s ]\n"
REEXPORT = "reexported-libraries:\n  - targets: [ arm64-macos ]\n    libraries: [ '%s' ]\n"
APPSERV = "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
FOUNDATION = "/System/Library/Frameworks/Foundation.framework/Foundation"
FW = "System/Library/Frameworks/%s.framework/%s.tbd"
SDK = {
    "usr/lib/libSystem.tbd": TBD % ("/usr/lib/libSystem.B.dylib", EXPORT % "dyld_stub_binder"),
    FW % ("Foundation", "Foundation"): TBD % ("/System/Library/Frameworks/Foundation.framework/Foundation", EXPORT % "_NSHTTPCookieName"),
    FW % ("ApplicationServices", "ApplicationServices"): TBD % ("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices", REEXPORT % CFN),
    FW % ("AppKit", "AppKit"): TBD % ("/System/Library/Frameworks/AppKit.framework/AppKit", REEXPORT % (APPSERV + "', '" + FOUNDATION)),  # 10.INIX-782
    FW % ("CFNetwork", "CFNetwork"): TBD % (CFN, EXPORT % "_CFNetworkOnly, _NSHTTPCookieName"),
}
ASM = ".globl _main\n.p2align 2\n_main:\n  adrp x0, %s@GOTPAGE\n  ldr x0, [x0, %s@GOTPAGEOFF]\n  ret\n"
SYMS = ("_NSHTTPCookieName", "_CFNetworkOnly")
CASES = (("as", ("ApplicationServices", "Foundation")), ("appkit", ("AppKit", "Foundation")))  # 10.INIX-782: (name, -framework order)


def parse(text):
    """({symbol: bound dylib}, CFNetwork has a load command) from llvm-objdump --macho --bind --dylibs-used text."""
    bound = {}
    for m in re.finditer(r"\bpointer\s+\S+\s+(\S+)\s+(_\w+)\s*$", text, re.M): bound[m.group(2)] = m.group(1)
    return bound, any("CFNetwork.framework/CFNetwork" in l for l in text.splitlines() if "framework" in l and "pointer" not in l)


def verdict(stock, patched, case=""):
    """List of problems. Each argument is the (bound, load command) pair of parse(). case names the link in the messages."""
    bad = []
    if stock[0].get("_NSHTTPCookieName") == "Foundation": bad.append("stock lld binds _NSHTTPCookieName to Foundation: upstream lld now does this and the patch can go")
    elif stock[0].get("_NSHTTPCookieName") != "CFNetwork" or not stock[1]: bad.append("stock lld does not show the bug (want CFNetwork and a CFNetwork load command)")
    if patched[0].get("_NSHTTPCookieName") != "Foundation" or patched[1]: bad.append("patched lld must bind _NSHTTPCookieName to Foundation with no CFNetwork load command")
    for n, r in (("stock", stock), ("patched", patched)):
        if r[0].get("_CFNetworkOnly") != "CFNetwork": bad.append(f"{n} lld must bind _CFNetworkOnly to CFNetwork")
    return [f"{case}: {m}" if case else m for m in bad]


def self_test():
    cf = "Load command 1\n name /System/Library/Frameworks/CFNetwork.framework/CFNetwork (offset 24)\n/x:\n\t/System/Library/Frameworks/CFNetwork.framework/CFNetwork\nBind table:\nsegment section address type addend dylib symbol\n__DATA_CONST __got 0x100004000 pointer 0 CFNetwork _NSHTTPCookieName\n"
    fo = "/x:\n\t/System/Library/Frameworks/Foundation.framework/Foundation\nBind table:\n__DATA_CONST __got 0x100004000 pointer 0 Foundation _NSHTTPCookieName\n"
    only = "/x:\n\t/System/Library/Frameworks/CFNetwork.framework/CFNetwork\nBind table:\n__DATA_CONST __got 0x100004000 pointer 0 CFNetwork _CFNetworkOnly\n"
    a, b, c = parse(cf), parse(fo), parse(only)
    assert a == ({"_NSHTTPCookieName": "CFNetwork"}, True) and b == ({"_NSHTTPCookieName": "Foundation"}, False) and c[1], (a, b, c)
    s, p = (dict(a[0], _CFNetworkOnly="CFNetwork"), True), (dict(b[0], _CFNetworkOnly="CFNetwork"), False)
    assert verdict(s, p) == [], verdict(s, p)
    assert len(verdict(p, p)) == 1 and "upstream" in verdict(p, p)[0]
    assert verdict(s, s) and verdict(s, (b[0], False))
    assert verdict(p, p, "appkit")[0].startswith("appkit: stock lld binds") and verdict(s, s, "appkit")[0].startswith("appkit: patched")
    print("reexport-order self-test: ok")


def run(argv, **kw):
    r = subprocess.run(argv, capture_output=True, text=True, **kw)
    if r.returncode: raise SystemExit(f"{' '.join(argv)[:200]}: {r.stderr.strip()[-400:]}")
    return r.stdout


def main():
    ap = argparse.ArgumentParser()
    for n in ("stock", "patched", "llvm-bin", "work"): ap.add_argument("--" + n)
    ap.add_argument("--self-test", action="store_true"); a = ap.parse_args()
    if a.self_test: return self_test()
    if not (a.stock and a.patched and a.llvm_bin and a.work): ap.error("need --stock, --patched, --llvm-bin and --work")
    w = os.path.abspath(a.work); shutil.rmtree(w, ignore_errors=True); os.makedirs(w)
    for p, t in SDK.items():
        os.makedirs(os.path.dirname(os.path.join(w, "sdk", p)), exist_ok=True); open(os.path.join(w, "sdk", p), "w").write(t)
    for s in SYMS:
        open(os.path.join(w, s + ".s"), "w").write(ASM % (s, s))
        run([os.path.join(a.llvm_bin, "llvm-mc"), "-filetype=obj", "-triple=arm64-apple-macos14.0", os.path.join(w, s + ".s"), "-o", os.path.join(w, s + ".o")])
    bad = []
    for case, order in CASES:
        res = {}
        for name, lld in (("stock", a.stock), ("patched", a.patched)):
            bound, cf = {}, False
            d = os.path.join(w, name + "-bin"); os.makedirs(d, exist_ok=True)
            if not os.path.exists(os.path.join(d, "ld64.lld")): os.symlink(os.path.abspath(lld), os.path.join(d, "ld64.lld"))
            lld = os.path.join(d, "ld64.lld")  # lld picks its driver from argv[0]
            for s in SYMS:
                out = os.path.join(w, f"{name}-{case}-{s}")
                run([lld, "-arch", "arm64", "-platform_version", "macos", "14.0", "14.0", "-syslibroot", os.path.join(w, "sdk"), "-lSystem", "-no_fixup_chains"]
                    + [x for f in order for x in ("-framework", f)] + [os.path.join(w, s + ".o"), "-o", out])
                b, c = parse(run([os.path.join(a.llvm_bin, "llvm-objdump"), "--macho", "--bind", "--dylibs-used", out]))
                bound.update(b); cf = c if s == SYMS[0] else cf  # the load command of the _NSHTTPCookieName link decides
                print(f"{case:7} {name:8} {s:20} bound to {b.get(s, '-'):12} CFNetwork load command: {'yes' if c else 'no'}")
            res[name] = (bound, cf)
        bad += verdict(res["stock"], res["patched"], case)
    for m in bad: print("FAIL:", m, file=sys.stderr)
    print("reexport-order: " + ("ok" if not bad else "FAIL"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main() or 0)
