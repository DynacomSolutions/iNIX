"""7.INIX-419: arm64e.x1 objects on Linux, as close to Xcode 27 as the open toolchain allows.

Xcode 27 clang/swiftc given arm64e.x1 write cpusubtype 0x8000000c (E.X1, versioned ptrauth ABI 0), target-cpu apple-a20 with +cpa and +pauth-lr, and emit
FEAT_CPA `addpt` for pointer arithmetic. LLVM 23.1.3 drops the .x1 and swiftc 6.4.1 rejects it, but both can emit `addpt` from arm64e with +cpa and
-aarch64-use-featcpa-codegen. This script compiles a C, an Objective-C and a Swift object, rewrites the object cpusubtype to 12 and asserts the result.
With --x1-clang (7.INIX-501: LLVM 23.1.3 plus scripts/llvm-x1/x1.patch, built by scripts/llvm-x1/build.sh) the objects also get the apple-a20 feature set and FEAT_PAuth_LR returns
(`pacibsppc`, `retabsppc`) like Xcode 27; Swift goes through `swiftc -emit-ir`, a rewrite of its `llvm.ptrauth` globals into `ptrauth` constants, and that clang.
Usage: python3 -I scripts/ios-lab/x1_objects.py --downloads DIR --out DIR   (selftest: --selftest, no toolchain needed)
"""
import argparse, os, struct, subprocess, sys

X1, FLAG = 12, 0x80000000


def retag(path):
    """Set the cpusubtype of a thin 64-bit Mach-O arm64e object to ARM64E_X1 with the ptrauth ABI flag (version 0)."""
    b = bytearray(open(path, "rb").read())
    magic, cpu, sub = struct.unpack_from("<III", b, 0)
    assert magic == 0xFEEDFACF and cpu == 0x0100000C and sub == (FLAG | 2), f"{path}: not an arm64e object ({magic:#x} {cpu:#x} {sub:#x})"
    struct.pack_into("<I", b, 8, FLAG | X1)
    open(path, "wb").write(b)


def header(path):
    return struct.unpack_from("<III", open(path, "rb").read(12), 0)


X1_CPU = ["-mcpu=apple-a20"]  # patched clang (scripts/llvm-x1): the Xcode 27 arm64e.x1 feature set, addpt by default, pacibsppc/retabsppc through ptrauth-returns + PAuthLR


def _close(t, i):
    """Index of the parenthesis that closes the one at t[i]."""
    d = 0
    for j in range(i, len(t)):
        d += (t[j] == "(") - (t[j] == ")")
        if d == 0:
            return j
    raise ValueError("unbalanced")


def rewrite_ptrauth_ir(t):
    """Swift 6.4's IR signs pointers with `@x.ptrauth = private constant { ptr, i32, i64, i64 } {...}, section "llvm.ptrauth"` globals that only Swift's LLVM fork lowers.
    Rewrite each use into the upstream constant `ptrauth (ptr T, i32 KEY, i64 DISC[, ptr ADDR])` and drop the globals. Also point the function attributes at apple-a20."""
    import re
    g = re.compile(r'^(@"[^"]+\.ptrauth(?:\.\d+)?"|@[\w$.]+\.ptrauth(?:\.\d+)?) = [^\n]*?constant \{ ptr, i32, i64, i64 \} \{ ptr (.*?), i32 (\d+), i64 (.*), i64 (\d+) \}, section "llvm\.ptrauth"[^\n]*\n', re.M)
    repl = {}
    for m in g.finditer(t):
        name, tgt, key, addr, disc = m.groups()
        a = addr.strip()
        if a != "0":
            assert a.startswith("ptrtoint (") and a.endswith(" to i64)"), f"ptrauth address discriminator not understood: {a}"
            a = a[len("ptrtoint ("):-len(" to i64)")]
            tail = f", {a}"
        else:
            tail = ""
        repl[name] = f"ptrauth (ptr {tgt}, i32 {key}, i64 {disc}{tail})"
    t = g.sub("", t)
    for name in sorted(repl, key=len, reverse=True):
        t = re.sub(re.escape(name) + r'(?![\w$."])' if not name.endswith('"') else re.escape(name), lambda _: repl[name], t)
    assert "llvm.ptrauth\"" not in t.replace("@llvm.ptrauth.", ""), "ptrauth global left"
    t = re.sub(r'"target-cpu"="[^"]*"', '"target-cpu"="apple-a20"', t)
    return re.sub(r'"target-features"="[^"]*"', '"target-features"="+cpa"', t)


def ir_to_object(ll, obj, clang, sdk, triple):
    """Compile the Swift IR written by `swiftc -emit-ir` with the patched clang (apple-a20, PAuthLR returns, addpt)."""
    open(ll + ".x1.ll", "w").write(rewrite_ptrauth_ir(open(ll).read()))
    subprocess.run([clang, "-target", triple, "-isysroot", sdk, "-O2", *X1_CPU, "-c", ll + ".x1.ll", "-o", obj], check=True)


# Compiler flags that make arm64e codegen emit FEAT_CPA `addpt` (clang, and swiftc through its clang importer); import these from run.py.
CLANG_CPA = ["-Xclang", "-target-feature", "-Xclang", "+cpa", "-mllvm", "-aarch64-use-featcpa-codegen"]
SWIFT_CPA = ["-Xcc", "-Xclang", "-Xcc", "-target-feature", "-Xcc", "-Xclang", "-Xcc", "+cpa", "-Xllvm", "-aarch64-use-featcpa-codegen"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--downloads"); ap.add_argument("--out"); ap.add_argument("--x1-clang", default=os.environ.get("INIX_X1_CLANG"), help="clang built by scripts/llvm-x1/build.sh"); ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        import tempfile
        d = tempfile.mkdtemp(); p = f"{d}/o"
        open(p, "wb").write(struct.pack("<IIII", 0xFEEDFACF, 0x0100000C, FLAG | 2, 1))
        retag(p); assert header(p) == (0xFEEDFACF, 0x0100000C, 0x8000000C)
        try:
            retag(p); sys.exit("FAIL x1 object retagged twice")
        except AssertionError:
            pass
        ir = ('@"a.ptrauth" = private constant { ptr, i32, i64, i64 } { ptr @"f", i32 0, i64 ptrtoint (ptr getelementptr inbounds ([2 x ptr], ptr @"w", i32 0, i32 1) to i64), i64 27569 }, section "llvm.ptrauth"\n'
              '@"b.ptrauth" = private constant { ptr, i32, i64, i64 } { ptr @"g", i32 2, i64 0, i64 5 }, section "llvm.ptrauth"\n'
              '@t = constant [2 x ptr] [ptr @"a.ptrauth", ptr @"b.ptrauth"]\nattributes #0 = { "target-cpu"="apple-a12" "target-features"="+aes" }\n')
        out = rewrite_ptrauth_ir(ir)
        assert 'ptr ptrauth (ptr @"f", i32 0, i64 27569, ptr getelementptr inbounds ([2 x ptr], ptr @"w", i32 0, i32 1))' in out and 'ptrauth (ptr @"g", i32 2, i64 5)' in out, out
        assert ".ptrauth" not in out and '"apple-a20"' in out
        print("PASS x1_objects selftest"); return
    DL, O = os.path.abspath(a.downloads), os.path.abspath(a.out); os.makedirs(O, exist_ok=True)
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    S = f"{DL}/xcode-27-cirrus/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk"; T = "arm64e-apple-ios27.0"
    R = f"{O}/res/lib/swift"; os.makedirs(R, exist_ok=True)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode") and not os.path.lexists(f"{R}/{e}"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{R}/{e}")
    open(f"{R}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    open(f"{O}/c.c", "w").write("char *advance(char *p, long n) { return p + n; }\nlong idx(long *a, long i) { return a[i + 3]; }\nextern void ext(void);\nvoid twice_ext(void) { ext(); ext(); }\n")
    open(f"{O}/o.m", "w").write('#import <Foundation/Foundation.h>\n@interface Thing : NSObject\n- (NSInteger)at:(NSInteger *)p index:(NSInteger)i;\n@end\n'
                                '@implementation Thing\n- (NSInteger)at:(NSInteger *)p index:(NSInteger)i { NSLog(@"%ld", (long)i); return *(p + i + 3); }\n@end\n')
    open(f"{O}/swift.swift", "w").write("public func at(_ p: UnsafeMutablePointer<UInt8>, _ i: Int) -> UInt8 { (p + i).pointee }\npublic func adv(_ p: UnsafeMutablePointer<UInt8>, _ i: Int) -> UnsafeMutablePointer<UInt8> { p + i }\n@inline(never) public func both(_ f: () -> Void) { f(); f() }\n")
    X1C = os.path.abspath(a.x1_clang) if a.x1_clang else None
    cpa = X1_CPU if X1C else CLANG_CPA
    CL = X1C or f"{LLVM}/clang"
    jobs = {"objc": [CL, "-target", T, "-isysroot", S, "-O2", "-fobjc-arc", *cpa, "-c", f"{O}/o.m", "-o", f"{O}/objc.o"],
            "c": [CL, "-target", T, "-isysroot", S, "-O2", *cpa, "-c", f"{O}/c.c", "-o", f"{O}/c.o"],
            "swift": [f"{SW}/bin/swiftc", "-target", T, "-sdk", S, "-resource-dir", R, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include", "-module-cache-path", f"{O}/mc",
                      "-O", "-parse-as-library", "-module-name", "swift", *SWIFT_CPA,
                      "-c", f"{O}/swift.swift", "-o", f"{O}/swift.o"]}
    for n, argv in jobs.items():
        obj = f"{O}/{n}.o"
        if X1C and n == "swift":
            subprocess.run([*argv[:argv.index("-c")], "-emit-ir", f"{O}/swift.swift", "-o", f"{O}/s.ll"], check=True)
            ir_to_object(f"{O}/s.ll", obj, X1C, S, T)
        else:
            subprocess.run(argv, check=True)
        retag(obj)
        dis = subprocess.run([f"{LLVM}/llvm-objdump", "-d", "--no-show-raw-insn", obj], capture_output=True, text=True, check=True).stdout
        assert header(obj)[2] == 0x8000000C and "addpt" in dis, f"FAIL {n}: no x1 subtype or no addpt"
        if X1C:
            assert "pacibsppc" in dis and ("retabsppc" in dis or "autibsppc" in dis), f"FAIL {n}: no PAuthLR return"
        print(f"PASS {n}: cpusubtype 0x8000000c, addpt present" + (", pauth-lr returns" if X1C else ""))


if __name__ == "__main__":
    main()
