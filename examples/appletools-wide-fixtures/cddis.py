# lldb script (4.INIX-391): disassembles the Core Data hash methods listed by cdmethods, following bl targets inside CoreData.
# Usage: lldb -b -o 'b main' -o run -o 'script import os; exec(open("cddis.py").read())'  (env CDMETHODS = file with the METHOD/BASE lines, CDPAT = selector regex)
import lldb, os, re, struct
t = lldb.debugger.GetSelectedTarget()
m = next(x for x in t.module_iter() if x.file.basename == os.environ.get('CDMODULE', 'CoreData'))
base = m.GetObjectFileHeaderAddress().GetLoadAddress(t)
pat = re.compile(os.environ.get('CDPAT', 'ersionHash'))
maxdepth = int(os.environ.get('CDDEPTH', '3'))
proc = t.GetProcess()
err = lldb.SBError()

def cstr(a):
    b = proc.ReadMemory(a, 96, err)
    if not err.Success() or not b: return None
    b = bytes(b).split(b'\0')[0]
    return b.decode('ascii') if len(b) > 1 and all(32 <= c < 127 for c in b) else None

def off(a): return a - base

def disas(addr, label, depth, seen):
    if addr in seen: return
    seen.add(addr)
    sy = lldb.SBAddress(addr, t).GetSymbol().GetName()
    print('\n==== %s  CoreData+0x%x  %s' % (label, off(addr), sy))
    insns = t.ReadInstructions(lldb.SBAddress(addr, t), 8000)
    regs = {}
    out = []
    n = len(insns)
    for i in range(n):
        ins = insns[i]
        a = ins.GetAddress().GetLoadAddress(t)
        mn, ops = ins.GetMnemonic(t), ins.GetOperands(t)
        w = ins.GetData(t).GetUnsignedInt32(err, 0)
        note = ''
        if (w & 0x9f000000) == 0x90000000:  # adrp
            rd = w & 31; imm = ((w >> 5) & 0x7ffff) << 2 | ((w >> 29) & 3)
            if imm & (1 << 20): imm -= 1 << 21
            regs[rd] = (a & ~0xfff) + (imm << 12)
        elif (w & 0xff800000) == 0x91000000:  # add imm
            rd, rn = w & 31, (w >> 5) & 31; imm = (w >> 10) & 0xfff
            if (w >> 22) & 1: imm <<= 12
            if rn in regs:
                regs[rd] = regs[rn] + imm
                s = cstr(regs[rd]); note = ' ; "%s"' % s if s else ''
        elif (w & 0xffc00000) == 0xf9400000:  # ldr x, [x, #imm]
            rt, rn = w & 31, (w >> 5) & 31; imm = ((w >> 10) & 0xfff) << 3
            if rn in regs:
                p = proc.ReadPointerFromMemory(regs[rn] + imm, err)
                if err.Success():
                    s = cstr(p); note = ' ; -> "%s"' % s if s else ' ; -> 0x%x' % p
                    regs[rt] = p
        if mn in ('bl', 'b') and ops.startswith('0x'):
            ta = t.ResolveLoadAddress(int(ops, 16)); nm = ta.GetSymbol().GetName()
            if nm: note = ' ; %s' % nm
        out.append('  +0x%x: %s %s%s' % (off(a), mn, ops, note))
        if mn in ('ret', 'retab') and i + 1 < n and insns[i + 1].GetMnemonic(t) == 'pacibsp': break  # the next function starts here
    print('\n'.join(out))
    if depth >= maxdepth: return
    for line in out:
        mt = re.match(r'  \+0x[0-9a-f]+: bl\s+0x([0-9a-f]+)', line)
        if mt:
            tg = int(mt.group(1), 16)
            sa = t.ResolveLoadAddress(tg)
            if sa.GetModule() == m and 'stubs' not in sa.GetSection().GetName():
                disas(tg, 'callee', depth + 1, seen)

seen = set()
for spec in filter(None, os.environ.get('CDDUMP', '').split(',')):  # module offset:length, printed as 8-byte words with the symbol a (pointer-authentication stripped) word points to
    o, n = spec.split(':'); print('\n==== dump +%s' % o)
    for k in range(0, int(n), 8):
        w = proc.ReadUnsignedFromMemory(base + int(o, 16) + k, 8, err)
        sy = t.ResolveLoadAddress(w & ((1 << 40) - 1)).GetSymbol().GetName() if err.Success() else None
        print('  +%x: 0x%016x %s' % (int(o, 16) + k, w, sy or ''))
if os.environ.get('CDSYMS'):  # start from symbols (regular expression on the name) instead of the METHOD list
    sp = re.compile(os.environ['CDSYMS'])
    for i in range(m.GetNumSymbols()):
        sy = m.GetSymbolAtIndex(i)
        if sy.GetType() == lldb.eSymbolTypeCode and sp.search(sy.GetName()):
            disas(sy.GetStartAddress().GetLoadAddress(t), sy.GetName(), 0, seen)
    raise SystemExit
for line in open(os.environ['CDMETHODS']):
    p = line.split()
    if p and p[0] == 'METHOD' and p[1] in os.environ.get('CDCLASSES', 'NSPropertyDescription NSAttributeDescription NSRelationshipDescription').split() and pat.search(p[2]):
        disas(base + int(p[3], 16), '%s %s' % (p[1], p[2]), 0, seen)
