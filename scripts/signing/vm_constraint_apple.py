#!/usr/bin/env python3 -I
"""3.INIX-393: collect the launch and library constraint DER blobs (code-signature slots 8 to 11) that Apple ships on macOS, as real examples of the constraint grammar.

  vm_constraint_apple.py DIR...     walks DIR for Mach-O files, prints one `BLOB slot hex count path` line per distinct blob (the first path that has it).
"""
import os, struct, sys

def sigblobs(d, off=0):
    if d[off:off + 4] != b"\xcf\xfa\xed\xfe": return {}
    n, p = struct.unpack_from("<I", d, off + 16)[0], off + 32
    for _ in range(n):
        c, s = struct.unpack_from("<2I", d, p)
        if c == 0x1d:
            o, sz = struct.unpack_from("<2I", d, p + 8); sb = d[off + o:off + o + sz]
            if sb[:4] != b"\xfa\xde\x0c\xc0": return {}
            return {t: sb[o2:o2 + struct.unpack_from(">I", sb, o2 + 4)[0]] for t, o2 in (struct.unpack_from(">2I", sb, 12 + 8 * i) for i in range(struct.unpack_from(">I", sb, 8)[0])) if 8 <= t <= 11}
        p += s
    return {}

seen = {}
for top in sys.argv[1:]:
    for r, ds, fs in os.walk(top):
        for f in fs:
            p = os.path.join(r, f)
            try:
                if os.path.islink(p) or not os.path.isfile(p) or not 4096 <= os.path.getsize(p) < 3 * 2**26: continue
                with open(p, "rb") as h: d = h.read(); head = d[:4]
                offs = [0] if head == b"\xcf\xfa\xed\xfe" else [struct.unpack_from(">I", d, 16 + 20 * i)[0] for i in range(struct.unpack_from(">I", d, 4)[0])] if head == b"\xca\xfe\xba\xbe" else []
                for o in offs:
                    for t, b in sigblobs(d, o).items():
                        k = (t, b.hex()); seen.setdefault(k, [0, p]); seen[k][0] += 1
            except Exception: pass
for (t, h), (n, p) in sorted(seen.items(), key=lambda kv: (kv[0][0], len(kv[0][1]))): print(f"BLOB {t} {h} {n} {p}")
print(f"{len(seen)} distinct blobs")
