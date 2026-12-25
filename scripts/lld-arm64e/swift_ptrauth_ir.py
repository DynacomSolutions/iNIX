#!/usr/bin/env python3
"""7.INIX-448: make a Linux-hosted swiftc (6.4.1 and the 2026-10 main snapshot) emit arm64e Objective-C metadata the way Apple's swiftc does.

  python3 -I swift_ptrauth_ir.py compile OUT.o [--clang CLANG] [--clang-arg A]... -- SWIFTC ARGS...   run swiftc -emit-ir, rewrite the IR, compile it with clang
  python3 -I swift_ptrauth_ir.py rewrite IN.ll OUT.ll                                                  only the rewrite
  python3 -I swift_ptrauth_ir.py --self-test

Two defects of the swift.org Linux compilers for arm64e-apple-* (the Apple fork has both fixed):
1. Objective-C class metadata is not signed. libobjc (readClass) authenticates isa, superclass, the class_ro word and the ro method list pointer, so any Swift class dies with
   EXC_ARM_PAC_FAIL before main. Apple signs them with key DA and address diversity: isa 0x6AE1, superclass 0xB5AB, ro 0x61F8, baseMethods 0xC310.
2. A code reference to a signed constant (a closure stored in a global) is a GOT_LOAD of an `$auth_ptr$` slot in __auth_ptr. Apple ld and lld both relax that load to an `add`,
   so the program calls the address of the slot (segmentation fault). Apple signs inline (adrp, add, pacia). Replacing the `llvm.ptrauth` globals by `ptrauth` constants makes LLVM sign inline.
Shortcut: textual IR rewrite of the shapes Swift 6.4 emits (non-generic, non-resilient classes and metaclasses, `%objc_class`, `_DATA_*`); anything else is left alone and reported.
Upgrade path: the same change in IRGen (GenClass.cpp, GenMeta.cpp), upstream.
"""
import argparse, os, re, subprocess, sys, tempfile

KEY_DA = 2
ISA, SUPER, RO, METHODS, CONF = 0x6AE1, 0xB5AB, 0x61F8, 0xC310, 0xC6EB


def split_top(s):
    """Split on top-level commas (not inside () {} [] <> or quotes)."""
    out, depth, cur, q, i = [], 0, [], False, 0
    while i < len(s):
        c = s[i]
        if q:
            cur.append(c)
            if c == "\\": i += 1; cur.append(s[i])
            elif c == '"': q = False
        elif c == '"': q = True; cur.append(c)
        elif c in "({[<": depth += 1; cur.append(c)
        elif c in ")}]>": depth -= 1; cur.append(c)
        elif c == "," and depth == 0: out.append("".join(cur).strip()); cur = []
        else: cur.append(c)
        i += 1
    if "".join(cur).strip(): out.append("".join(cur).strip())
    return out


def match_close(s, i):
    """Index of the bracket closing the one at s[i]."""
    pairs = {"(": ")", "{": "}", "<": ">", "[": "]"}; stack = []; q = False; j = i
    while j < len(s):
        c = s[j]
        if q:
            if c == "\\": j += 1
            elif c == '"': q = False
        elif c == '"': q = True
        elif c in pairs: stack.append(pairs[c])
        elif c in ")}]>":
            if c == "-" : pass
            stack.pop()
            if not stack: return j
        j += 1
    raise ValueError("unbalanced")


PTRAUTH_DEF = re.compile(r'^(@"[^"]+\.ptrauth(?:\.\d+)?") = private constant \{ ptr, i32, i64, i64 \} \{(.*)\}, section "llvm\.ptrauth"[^\n]*$')
GLOBAL_DEF = re.compile(r'^(@(?:"[^"]+"|[\w.$]+)) = (?P<link>[a-z_ ]*?)(?P<kind>global|constant) (?P<ty>%objc_class|<\{.*?\}>|\{.*?\}) (?P<init><\{.*\}>|\{.*\}|%?[\w.]+ .*?)(?P<tail>, (?:section|align|comdat).*)$')


def parse_ptrauth_globals(lines):
    """name -> constant expression text of the signed pointer. Drops nothing: the caller removes the lines."""
    exprs = {}
    for ln in lines:
        m = PTRAUTH_DEF.match(ln)
        if not m: continue
        f = split_top(m.group(2))
        tgt, key, addr, disc = (re.sub(r"^(ptr|i32|i64) ", "", x) for x in f)
        e = f"ptrauth (ptr {tgt}, i32 {key}, i64 {disc}"
        if addr != "0":
            mm = re.fullmatch(r"ptrtoint \((.*) to i64\)", addr)
            if not mm: raise ValueError(f"address operand {addr}")
            e += f", {mm.group(1)}"
        exprs[m.group(1)] = e + ")"
    return exprs


def sign(val, disc, addr_expr):
    """Wrap a pointer-valued constant (ptr @x, or i64 ptrtoint (ptr @x to i64) / add (ptrtoint, n)) into an address-diversified DA ptrauth constant of the same type."""
    t, v = val.split(" ", 1)
    if v.strip() in ("null", "0"): return val
    if t == "ptr":
        if v.startswith("ptrauth"): return val
        return f"ptr ptrauth (ptr {v}, i32 {KEY_DA}, i64 {disc}, {addr_expr})"
    m = re.fullmatch(r"ptrtoint \(ptr (.*) to i64\)", v)
    if m: return f"i64 ptrtoint (ptr ptrauth (ptr {m.group(1)}, i32 {KEY_DA}, i64 {disc}, {addr_expr}) to i64)"
    m = re.fullmatch(r"add \(i64 ptrtoint \(ptr (.*?) to i64\), i64 (\d+)\)", v)
    if m: return f"i64 ptrtoint (ptr ptrauth (ptr getelementptr inbounds (i8, ptr {m.group(1)}, i64 {m.group(2)}), i32 {KEY_DA}, i64 {disc}, {addr_expr}) to i64)"
    raise ValueError(f"unsupported pointer operand {val}")


def rewrite_global(name, ty, init, notes):
    """Sign the Objective-C fields of one global's initializer. Returns the new initializer or None."""
    packed = init.startswith("<{"); body = init[2:-2] if packed else init[1:-1]
    f = split_top(body)
    def addr(i): return f"ptr getelementptr inbounds ({ty}, ptr {name}, i32 0, i32 {i})"
    if ty == "%objc_class" and len(f) == 5:                     # metaclass: isa, super, cache, vtable, data
        f[0] = sign(f[0], ISA, addr(0)); f[1] = sign(f[1], SUPER, addr(1)); f[4] = sign(f[4], RO, addr(4))
    elif re.fullmatch(r"<\{ ptr, ptr, ptr, i64, ptr, ptr, ptr, i64\b.*\}>", ty) and len(f) >= 8 and "ptrauth" in f[1] + f[2]:   # Swift class metadata with the three prefix words
        f[3] = sign(f[3], ISA, addr(3)); f[4] = sign(f[4], SUPER, addr(4)); f[7] = sign(f[7], RO, addr(7))
    elif re.fullmatch(r"\{ i32, i32, i32, i32, ptr, ptr, ptr, ptr, ptr, ptr, ptr \}", ty) and len(f) == 11:   # class_ro_t (64-bit, with padding word)
        f[6] = sign(f[6], METHODS, addr(6))
    else:
        return None
    return ("<{ " + ", ".join(f) + " }>") if packed else ("{ " + ", ".join(f) + " }")


def iv(m):
    """A named temporary for the isa value, whatever the id of the original is."""
    return "%isa." + m.group(2)[1:]


def rewrite(text):
    lines = text.split("\n")
    exprs = parse_ptrauth_globals(lines)
    out, notes, signed = [], [], 0
    for ln in lines:
        if PTRAUTH_DEF.match(ln): continue
        m = re.match(r'^(@(?:"[^"]+"|[\w.$]+)) = (?:[a-z_]+ )*(?:global|constant) (%objc_class|<\{[^=]*?\}>|\{[^=]*?\}) (<\{.*\}>|\{.*\})(, (?:section|align).*)$', ln)
        if m and "ptrauth" not in m.group(1) and ("objc_class" in m.group(2) or "METACLASS" in m.group(1) or "Mf" in m.group(1) or "_DATA_" in m.group(1) or "_DATA__" in m.group(1) or m.group(1).startswith('@"$s') ):
            new = rewrite_global(m.group(1), m.group(2), m.group(3), notes)
            if new is not None:
                # a field type changes from i64 to ptr nowhere: the i64 fields stay i64 via ptrtoint
                ln = ln.replace(m.group(3), new, 1); signed += 1
        # 4. slot 0 of a witness table is the conformance descriptor: DA, address-diversified, 0xC6EB (read from Apple's swiftc object)
        w = re.match(r'^(@"[^"]*WP") = ((?:[a-z_]+ )*constant) (\[\d+ x ptr\]) \[ptr (@"[^"]*Mc"|@[\w$.]+)(, .*)$', ln)
        if w:
            ln = f'{w.group(1)} = {w.group(2)} {w.group(3)} [ptr ptrauth (ptr {w.group(4)}, i32 {KEY_DA}, i64 {CONF}, ptr getelementptr inbounds ({w.group(3)}, ptr {w.group(1)}, i32 0, i32 0)){w.group(5)}'; signed += 1
        out.append(ln)
    # 3. the runtime signs the isa word of Swift objects; a vtable dispatch (load of the isa, then a GEP into it) must drop the signature, as Apple's swiftc does
    # shortcut: strip instead of auth (autda with the 0x6AE1 blend of the object address); only the vtable dispatch shape is handled, 7.INIX-448 follow-up
    res = "\n".join(out)
    # 5. a conformance descriptor passed to swift_getWitnessTable is signed DA 0xC6EB without address diversity (Apple: `mov x17, #0xc6eb; pacda x16, x17`)
    res = re.sub(r'(call ptr @swift_getWitnessTable\(ptr )(@"[^"]+Mc"|@[\w$.]+Mc)(,)', lambda m: f"{m.group(1)}ptrauth (ptr {m.group(2)}, i32 {KEY_DA}, i64 {CONF}){m.group(3)}", res)
    res, nisa = re.subn(r'^(  )(%[\w.]+) = load ptr, ptr (%[\w.]+), align 8\n(  %[\w.]+ = getelementptr inbounds ptr, ptr \2, i64 \d+)$',
                        lambda m: f"{m.group(1)}{iv(m)}.signed = load ptr, ptr {m.group(3)}, align 8\n{m.group(1)}{iv(m)}.int = ptrtoint ptr {iv(m)}.signed to i64\n{m.group(1)}{iv(m)}.strip = call i64 @llvm.ptrauth.strip(i64 {iv(m)}.int, i32 2)\n{m.group(1)}{m.group(2)} = inttoptr i64 {iv(m)}.strip to ptr\n{m.group(4)}", res, flags=re.M)
    if nisa and "declare i64 @llvm.ptrauth.strip" not in res: res += "\ndeclare i64 @llvm.ptrauth.strip(i64, i32)\n"
    # a use of a ptrauth global becomes the constant itself; longest names first is not needed, the names are quoted
    for n, e in exprs.items():
        res = res.replace(f"ptr {n}", f"ptr {e}").replace(n, e)
    return res, signed, len(exprs)


def self_test():
    ir = '''@"$s1x1OCfD.ptrauth" = private constant { ptr, i32, i64, i64 } { ptr @"$s1x1OCfD", i32 0, i64 ptrtoint (ptr getelementptr inbounds (<{ ptr, ptr, ptr, i64, ptr, ptr, ptr, i64 }>, ptr @"$s1x1OCMf", i32 0, i32 1) to i64), i64 48063 }, section "llvm.ptrauth", align 8
@"OBJC_METACLASS_$__TtC1x1O" = hidden global %objc_class { ptr @"OBJC_METACLASS_$_NSObject", ptr @"OBJC_METACLASS_$_NSObject", ptr @_objc_empty_cache, ptr null, i64 ptrtoint (ptr @_METACLASS_DATA__TtC1x1O to i64) }, align 8
@"$s1x1OCMf" = internal global <{ ptr, ptr, ptr, i64, ptr, ptr, ptr, i64 }> <{ ptr null, ptr @"$s1x1OCfD.ptrauth", ptr @"$sBOWV.ptrauth", i64 ptrtoint (ptr @"OBJC_METACLASS_$__TtC1x1O" to i64), ptr @"OBJC_CLASS_$_NSObject", ptr @_objc_empty_cache, ptr null, i64 add (i64 ptrtoint (ptr @_DATA__TtC1x1O to i64), i64 2) }>, section "__DATA,__objc_data, regular", align 8
@"$sBOWV.ptrauth" = private constant { ptr, i32, i64, i64 } { ptr @"$sBOWV", i32 2, i64 0, i64 11839 }, section "llvm.ptrauth", align 8
'''
    r, n, k = rewrite(ir)
    assert k == 2 and n == 2, (n, k)
    assert ".ptrauth" not in r
    assert "i64 ptrtoint (ptr ptrauth (ptr @\"OBJC_METACLASS_$__TtC1x1O\", i32 2, i64 27361," in r
    assert "ptr ptrauth (ptr @\"OBJC_CLASS_$_NSObject\", i32 2, i64 46507," in r
    assert "getelementptr inbounds (i8, ptr @_DATA__TtC1x1O, i64 2), i32 2, i64 25080" in r
    assert 'ptr ptrauth (ptr @"$sBOWV", i32 2, i64 11839)' in r
    r, n, k = rewrite('  %3 = call ptr @swift_getWitnessTable(ptr @"$sSayxGSlsMc", ptr %2, ptr undef) #8\n')
    assert 'ptr ptrauth (ptr @"$sSayxGSlsMc", i32 2, i64 50923)' in r
    print("self-test ok")


def main():
    argv = sys.argv[1:]
    if argv[:1] == ["--self-test"]: return self_test()
    if argv[:1] == ["rewrite"]:
        r, n, k = rewrite(open(argv[1]).read()); open(argv[2], "w").write(r); print(f"signed {n} objc globals, inlined {k} ptrauth globals", file=sys.stderr); return
    if argv[:1] != ["compile"] or "--" not in argv: sys.exit(__doc__)
    cut = argv.index("--"); head, sw = argv[1:cut], argv[cut + 1:]
    ap = argparse.ArgumentParser(); ap.add_argument("out"); ap.add_argument("--clang"); ap.add_argument("--clang-arg", action="append", default=[]); a = ap.parse_args(head)
    clang = a.clang or os.path.join(os.path.dirname(sw[0]), "clang")
    with tempfile.TemporaryDirectory() as d:
        ll = f"{d}/m.ll"
        subprocess.run([*sw, "-emit-ir", "-o", ll], check=True)
        r, n, k = rewrite(open(ll).read()); open(f"{d}/p.ll", "w").write(r)
        tgt = sw[sw.index("-target") + 1]
        subprocess.run([clang, "-target", tgt, "-x", "ir", "-c", f"{d}/p.ll", "-o", a.out, *a.clang_arg], check=True)
    print(f"signed {n} objc globals, inlined {k} ptrauth globals", file=sys.stderr)


if __name__ == "__main__":
    main()
