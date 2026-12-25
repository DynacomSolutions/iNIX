#!/usr/bin/env python3
"""10.INIX-761: copy one large plain file (a simulator runtime's Restore dmg) off a Cirrus image volume without holding it in memory.

  python3 -I scripts/darwinuser/sysvol_stream.py PATH OUTFILE      (SYSVOL_NAME, DXROOT_PIN, SYSVOL_KEEP, INIX_PYDEPS as for sysvol.py)

sysvol.py `get` builds the whole file in memory and then copies it (about twice its size), which is more than a 24 GiB CI pod can hold for a
10 GB dmg. This writes the file one extent at a time, in 64 MiB pieces, to OUTFILE.part, then renames it. Compressed (decmpfs) files go through
sysvol.py's own reader. sysvol.py itself is left alone: it is part of the Darwin root's key (scripts/ci/dxroot-inputs.sh)."""
import os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import sysvol as S  # noqa: E402
U = struct.unpack_from
STEP = 64 << 20


def size_and_stream(v, i):
    """(stream id, logical size) of a plain file's inode, read as sysvol.Vol.get does"""
    ino = v.fs(i, 3)[0][1]; sid, size = U("<Q", ino, 8)[0], None
    nx, _ = U("<HH", ino, 92); p = 96; types = [U("<BBH", ino, p + 4 * k) for k in range(nx)]
    p += 4 * nx
    for t, _, sz in types:
        if t == 8: size = U("<Q", ino, p)[0]
        p += (sz + 7) & ~7
    return sid, size or 0


def main(a):
    if len(a) != 2: sys.exit(__doc__)
    v, _ = S.open_vol()
    i = v.lookup(a[0]); part = a[1] + ".part"
    os.makedirs(os.path.dirname(os.path.abspath(a[1])), exist_ok=True)
    with open(part, "wb") as f:
        if "com.apple.decmpfs" in v.xattrs(i):
            f.write(v.get(a[0], i))
        else:
            sid, size = size_and_stream(v, i)
            for la, ln, pa in v.extents(sid):
                if la >= size: break
                ln = min(ln, size - la); f.seek(la); off = 0
                while off < ln:
                    n = min(STEP, ln - off); v.f.seek(pa * 4096 + off); d = v.f.read(n)
                    if len(d) != n: sys.exit(f"short read at {la + off}: {len(d)} of {n}")
                    f.write(d); off += n
            f.truncate(size)
    os.replace(part, a[1]); print(os.path.getsize(a[1]), "bytes", a[1], flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
