#!/usr/bin/env python3
"""Function by function comparison of CoreData between two omodump logs of apple-tools-oracle.yml (mode omo2), 4.INIX-528.

  disas_compare.py OLD.log[.gz] NEW.log[.gz] [--list]   needs llvm-objdump and llvm-objcopy (LLVM_BIN or PATH)

omodump prints the method table (`M CoreData -Class selector 0xoffset`) and the zlib+base64 sections of CoreData. The __text section is disassembled (arm64e) and cut at the method
offsets; each function is reduced to its instruction shape: mnemonics and registers, with branch targets, page addresses and pc-relative offsets masked (a shifted binary moves them all),
and with the C string that an adrp+add pair loads (from __cstring) and the selector a selref load names, written out. Two functions are the same when the reduced text is equal.
  disas_compare.py momcdis OLD.log[.gz] NEW.log[.gz]    the three XDPersistenceCompiler methods that mode momcdis disassembles: the sequence of calls other than retain/release/autorelease
                                                         and the symbols they load, so codegen differences (retainAutoreleased against claimAutoreleased, moved page offsets) do not count
Output: counts (same / changed / only old / only new) and, per changed function, its name; functions that reach the writers (hash, omo, plist, archiver) are marked."""
import base64, gzip, os, re, shutil, subprocess, sys, tempfile, zlib

BIN = os.environ.get("LLVM_BIN") or os.path.dirname(shutil.which("llvm-objdump") or "/usr/bin/llvm-objdump")
KEY = re.compile(r"(?i)hash|omo|optimi|plist|archiv|encode|coder|checksum|version|flatten|subentit|propertyRange|mapping")


def strip(l):
    return re.sub(r"^[^\t]*\t[^\t]*\t\S+ ", "", l) if "\t" in l else l


def load(path):
    op = gzip.open if path.endswith(".gz") else open
    lines = op(path, "rt", errors="replace").read().splitlines()
    start = max(k for k, l in enumerate(lines) if "=== BEGIN omodump" in l and not l.lstrip().startswith(("\x1b", "echo")) and strip(l).lstrip("﻿").startswith("=== BEGIN"))
    meths, secs, cur, buf = {}, {}, None, []
    for l in lines[start:]:
        l = strip(l).lstrip("﻿")
        m = re.match(r"=====BEGIN (\S+) (\S+) off=(0x[0-9a-f]+) size=(0x[0-9a-f]+)", l)
        if m: cur, buf = (m.group(2), int(m.group(3), 16)), []; continue
        if l.startswith("=====END"):
            if cur: secs[cur[0]] = (cur[1], zlib.decompress(base64.b64decode("".join(buf))))
            cur = None; continue
        if cur: buf.append(l.strip()); continue
        m = re.match(r"M CoreData (\S+) (\S+) 0x([0-9a-f]+)$", l)
        if m: meths[(m.group(1), m.group(2))] = int(m.group(3), 16)
    return meths, secs


def cstr(data, base, addr):
    o = addr - base
    if 0 <= o < len(data):
        e = data.find(b"\0", o)
        return data[o:e].decode("latin1")
    return None


def shapes(meths, secs):
    tbase, text = secs["__TEXT,__text"]
    cbase, cs = secs.get("__TEXT,__cstring", (0, b""))
    mbase, mn = secs.get("__TEXT,__objc_methname", (0, b""))
    sbase, sel = secs.get("__DATA_CONST,__objc_selrefs", (0, b""))
    with tempfile.TemporaryDirectory() as t:
        open(f"{t}/t.bin", "wb").write(text)
        subprocess.run([f"{BIN}/llvm-objcopy", "-I", "binary", "-O", "elf64-littleaarch64", "--rename-section", ".data=.text,alloc,load,readonly,code", f"{t}/t.bin", f"{t}/t.elf"], check=True)
        p = subprocess.Popen([f"{BIN}/llvm-objdump", "-d", "--no-show-raw-insn", "--triple=arm64e", f"--adjust-vma={tbase}", f"{t}/t.elf"], stdout=subprocess.PIPE, text=True)
        starts = sorted(set(meths.values()))
        names = {}
        for (c, s), a in meths.items(): names.setdefault(a, f"{c} {s}")
        out, cur, regs, idx = {}, None, {}, 0
        for line in p.stdout:
            m = re.match(r"\s*([0-9a-f]+):\s+(\S+)\s*(.*)", line)
            if not m: continue
            a, mnem, ops = int(m.group(1), 16), m.group(2), m.group(3).split("//")[0].split("<")[0].strip()
            if a in names:
                cur = names[a]; out[cur] = []; regs = {}
            if cur is None: continue
            note = ""
            if mnem == "adrp":
                r, tgt = ops.split(", "); regs[r] = int(tgt, 16); ops = r + ", P"
            elif mnem == "add" and re.match(r"(x\d+), \1, #0x[0-9a-f]+$", ops) and ops.split(",")[0] in regs:
                r = ops.split(",")[0]; v = regs[r] + int(ops.split("#")[1], 16); s = cstr(cs, cbase, v)
                note = f" ;{s!r}" if s is not None else ""; ops = re.sub(r"#0x[0-9a-f]+", "#I", ops)
            elif mnem == "ldr" and re.match(r"x\d+, \[(x\d+), #0x[0-9a-f]+\]$", ops):
                r = re.search(r"\[(x\d+)", ops).group(1)
                if r in regs:
                    v = regs[r] + int(ops.split("#")[1].rstrip("]"), 16); o = v - sbase
                    if 0 <= o < len(sel) - 7:
                        ptr = int.from_bytes(sel[o:o + 8], "little") & 0xffffffffff
                        s = cstr(mn, mbase, ptr)
                        if s is not None: note = f" ;@{s}"
                ops = re.sub(r"#0x[0-9a-f]+", "#I", ops)
            elif mnem in ("bl", "b", "cbz", "cbnz", "tbz", "tbnz") or mnem.startswith("b."):
                ops = re.sub(r"0x[0-9a-f]+", "T", ops)
            else:
                ops = re.sub(r"0x[0-9a-f]+", lambda mm: mm.group(0) if int(mm.group(0), 16) < 0x1000 else "A", ops)
            out[cur].append(f"{mnem} {ops}{note}")
    return {k: "\n".join(v) for k, v in out.items()}


SKIP = re.compile(r"_objc_(retain|release|autorelease|claim|storeStrong)|retainAutoreleased|swift_|_objc_opt")


def momcdis(path):
    op = gzip.open if path.endswith(".gz") else open
    out, cur = {}, None
    for raw in op(path, "rt", errors="replace").read().splitlines():
        l = re.sub(r"\x1b\[[0-9;]*m", "", re.sub(r"^[^\t]+\t[^\t]+\t\ufeff?\d{4}-\S+Z ", "", raw))
        m = re.match(r"==== (.*) \((\d+) instructions\)", l)
        if m: cur = m.group(1); out[cur] = []; continue
        if l.startswith("=== END momcdis"): cur = None
        p = l.split("\t")
        if cur and len(p) >= 2 and re.fullmatch(r"[0-9a-f]{16}", p[0]):
            ins = " ".join(p[1:])
            m = re.match(r'bl\s+(?:A\s*;\s*symbol stub for:\s*(\S+)|"([^"]+)"|0x[0-9a-f]+ ; symbol stub for: (\S+))', ins) or re.match(r'bl\s+(?:\S+\s*;\s*symbol stub for:\s*(\S+))', ins)
            n = m and next((g for g in m.groups() if g), None)
            if n and not SKIP.search(n): out[cur].append(n)
            m = re.search(r"; (?:literal pool symbol address|Objc (?:class|selector) ref): (\S+)", ins)
            if m and "bad" not in m.group(1): out[cur].append("@" + m.group(1))
    return out


def main_momcdis(argv):
    import difflib
    a, b = momcdis(argv[0]), momcdis(argv[1]); bad = 0
    for k in a:
        d = [x for x in difflib.unified_diff(a[k], b.get(k, []), lineterm="", n=0) if x[0] in "+-" and not x.startswith(("+++", "---"))]
        print(f"{k}: {len(a[k])} calls old, {len(b.get(k, []))} new, {len(d)} differ"); [print("   ", x) for x in d]; bad += bool(d)
    return 0


def main(argv):
    if argv and argv[0] == "momcdis": return main_momcdis(argv[1:])
    a, b = shapes(*load(argv[0])), shapes(*load(argv[1]))
    same = sum(1 for k in a if k in b and a[k] == b[k])
    changed = sorted(k for k in a if k in b and a[k] != b[k])
    print(f"functions: {len(a)} old, {len(b)} new, {same} same, {len(changed)} changed, {len([k for k in a if k not in b])} only old, {len([k for k in b if k not in a])} only new")
    keyed = [k for k in changed if KEY.search(k)]
    print(f"changed functions with a writer related name: {len(keyed)}")
    for k in keyed: print("  CHANGED", k)
    if "--list" in argv:
        for k in changed:
            if k not in keyed: print("  changed", k)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
