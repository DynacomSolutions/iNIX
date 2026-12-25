#!/usr/bin/env python3
"""LZFSE and LZVN in pure Python, standard library only (4.INIX-234).

  lzfse.decode(z)        -> bytes   a whole LZFSE stream: blocks 'bvx-' (stored), 'bvxn' (LZVN), 'bvx2' (LZ matches coded with FSE) up to the end marker 'bvx$'
  lzfse.lzvn_decode(z, n)           the raw LZVN op stream (as deepmap2 stores small planes), n output bytes
  lzfse.encode(d)        -> bytes   a stream of 'bvx2' blocks and the end marker
  python3 -I scripts/assets/lzfse.py --self-test

The format is Apple's open-source LZFSE (BSD 3-clause, github.com/lzfse/lzfse): the block headers, the FSE tables (1024 literal, 256 distance, 64 length states) and
the interleaved bit streams are written from that source. Differences from Apple's encoder, none of them visible to a decoder: the match finder is one 4-byte hash candidate
(plus the previous distance) with greedy matching, not four candidates with lazy matching, so noisy data compresses a little less. 'bvx1' blocks (uncompressed tables,
which Apple's encoder no longer writes) are rejected by the decoder.
"""
import hashlib, struct, sys

class LzfseError(ValueError): pass

# ---- format constants (lzfse_internal.h) ----
L_BITS, L_BASE = (0,) * 16 + (2, 3, 5, 8), tuple(range(16)) + (16, 20, 28, 60)
M_BITS, M_BASE = (0,) * 16 + (3, 5, 8, 11), tuple(range(16)) + (16, 24, 56, 312)
D_BITS = tuple(b for b in range(16) for _ in range(4))
D_BASE = (0, 1, 2, 3, 4, 6, 8, 10, 12, 16, 20, 24, 28, 36, 44, 52, 60, 76, 92, 108, 124, 156, 188, 220, 252, 316, 380, 444, 508, 636, 764, 892, 1020, 1276, 1532, 1788, 2044, 2556, 3068, 3580, 4092, 5116,
          6140, 7164, 8188, 10236, 12284, 14332, 16380, 20476, 24572, 28668, 32764, 40956, 49148, 57340, 65532, 81916, 98300, 114684, 131068, 163836, 196604, 229372)
NSTATES = (64, 64, 256, 1024)  # L, M, D, literal
NSYMBOLS = (20, 20, 64, 256)
MAX_L, MAX_M, MAX_D = 315, 2359, 262139
MATCHES_PER_BLOCK, LITERALS_PER_BLOCK = 10000, 40000
WAYS = 4  # candidate positions kept per 4-byte hash key
FREQ_NBITS = (2, 3, 2, 5, 2, 3, 2, 8, 2, 3, 2, 5, 2, 3, 2, 14) * 2
FREQ_VALUE = (0, 2, 1, 4, 0, 3, 1, -1, 0, 2, 1, 5, 0, 3, 1, -1, 0, 2, 1, 6, 0, 3, 1, -1, 0, 2, 1, 7, 0, 3, 1, -1)

# ---- LZVN ----
def lzvn_decode(z, n):
    """Decode a raw LZVN op stream to exactly n bytes. Ops: small, medium, large distance (literal + match), previous distance, small and large match and literal, nop, end marker."""
    out, i, prev = bytearray(), 0, 0
    try:
        while True:
            op = z[i]
            if op == 0x06:
                if z[i + 1:i + 8] != bytes(7): raise LzfseError("LZVN end marker is damaged")
                break
            if op in (0x0E, 0x16): i += 1; continue
            if op >= 0xE0:  # literal only (0xE_) or match only with the previous distance (0xF_)
                big = (op & 15) == 0; k = (z[i + 1] + 16) if big else op & 15; i += 2 if big else 1
                if op < 0xF0: out += z[i:i + k]; i += k; continue
                m, d = k, prev
            else:
                lo = op & 7
                if (0x70 <= op < 0x80) or (0xD0 <= op < 0xE0) or (lo == 6 and op < 0x40): raise LzfseError(f"LZVN op {op:#x} is undefined")
                if 0xA0 <= op < 0xC0: l = op >> 3 & 3; w = z[i + 1] | z[i + 2] << 8; m = ((lo << 2) | (w & 3)) + 3; d = w >> 2; i += 3  # medium distance
                else:
                    l, m = op >> 6, (op >> 3 & 7) + 3
                    if lo == 7: d = z[i + 1] | z[i + 2] << 8; i += 3  # large distance
                    elif lo == 6: d = prev; i += 1  # previous distance
                    else: d = lo << 8 | z[i + 1]; i += 2  # small distance
                if len(z) < i + l: raise LzfseError("LZVN stream is truncated")
                out += z[i:i + l]; i += l
                if d: prev = d
            if not d or d > len(out): raise LzfseError("LZVN match distance is out of range")
            _copy(out, d, m)
    except IndexError: raise LzfseError("LZVN stream is truncated")
    if n >= 0 and len(out) != n: raise LzfseError(f"LZVN stream decodes to {len(out)} bytes, expected {n}")
    return bytes(out)

def _copy(out, d, m):
    """Append m bytes copied from distance d; the source may overlap what is being written."""
    if d >= m: out += out[len(out) - d:len(out) - d + m]
    else: out += (bytes(out[len(out) - d:]) * (m // d + 1))[:m]

# ---- FSE tables ----
def _dec_table(nstates, freq, vbits=None, vbase=None):
    """Decoder table per state: (state bits + value bits to read, value bits, state base, value base or symbol). Same layout as fse_init_value_decoder_table / fse_init_decoder_table."""
    if sum(freq) > nstates: raise LzfseError("FSE frequencies exceed the state count")
    t = []
    for s, f in enumerate(freq):
        if not f: continue
        k = nstates.bit_length() - f.bit_length(); j0 = ((2 * nstates) >> k) - f; vb = vbits[s] if vbits else 0
        for j in range(f):
            kk, delta = (k, ((f + j) << k) - nstates) if j < j0 else (k - 1, (j - j0) << (k - 1))
            t.append((kk + vb, vb, delta, vbase[s] if vbase else s))
    return t

def _enc_table(nstates, freq):
    """Encoder entries per symbol: (s0, k, delta0, delta1), as fse_init_encoder_table. k = 0 happens when one symbol owns every state; delta1 is never used then."""
    t, off = [None] * len(freq), 0
    for s, f in enumerate(freq):
        if not f: continue
        k = nstates.bit_length() - f.bit_length()
        t[s] = ((f << k) - nstates, k, off - f + (nstates >> k), off - f + (nstates >> (k - 1) if k else 0)); off += f
    return t

def _normalize(nstates, counts):
    """Occurrence counts -> frequencies that sum to nstates (fse_normalize_freq)."""
    total, remaining, shift = sum(counts), nstates, 32 - nstates.bit_length() - 1
    step = (1 << 31) // total if total else 0; freq, best, best_sym = [], 0, 0
    for i, c in enumerate(counts):
        f = ((((c * step) & 0xFFFFFFFF) >> shift) + 1) >> 1
        if f == 0 and c: f = 1
        freq.append(f); remaining -= f
        if f > best: best, best_sym = f, i
    if -remaining < (best >> 2): freq[best_sym] += remaining
    else:  # remove states from the symbols until the sum fits (fse_adjust_freqs)
        over, shift = -remaining, 3
        while over:
            for s in range(len(freq)):
                if freq[s] > 1:
                    n = min((freq[s] - 1) >> shift, over); freq[s] -= n; over -= n
                    if not over: break
            shift -= 1
    return freq

def _freq_bits(v):
    """The fixed code for one frequency value of a bvx2 header: (bits, number of bits), read from the least significant end."""
    if v < 8: return ((0, 2), (2, 2), (1, 3), (5, 3), (3, 5), (11, 5), (19, 5), (27, 5))[v]
    return (7 + ((v - 8) << 4), 8) if v < 24 else (((v - 24) << 4) + 15, 14)

# ---- decoder ----
class _Rev:
    """Bits read from the end of a byte range backwards (the FSE streams are written forwards and read in reverse)."""
    def __init__(s, buf, start, end, nbits):
        k = min(end - start, 8)
        if nbits > 0 or nbits < -7 or 8 * k + nbits < 0: raise LzfseError("FSE stream is damaged")
        s.buf, s.start, s.pos = buf, start, end - k
        s.acc, s.nb = int.from_bytes(buf[end - k:end], "little") & ((1 << (8 * k + nbits)) - 1), 8 * k + nbits
    def fill(s):
        m = min((96 - s.nb) >> 3, s.pos - s.start)
        if m > 0: s.acc = ((s.acc & ((1 << s.nb) - 1)) << (8 * m)) | int.from_bytes(s.buf[s.pos - m:s.pos], "little"); s.nb += 8 * m; s.pos -= m

def _block(z, p, out):
    """Decode the bvx2 block at z[p:]; append to out; return the position after it."""
    if len(z) < p + 32: raise LzfseError("bvx2 header is truncated")
    n_raw, v0, v1, v2 = struct.unpack("<IQQQ", z[p + 4:p + 32]); hsize = v2 & 0xFFFFFFFF
    if hsize < 32 or len(z) < p + hsize: raise LzfseError("bvx2 header is truncated")
    n_lit, n_litb, n_match, lbits = v0 & 0xFFFFF, v0 >> 20 & 0xFFFFF, v0 >> 40 & 0xFFFFF, (v0 >> 60 & 7) - 7
    ls = [v1 >> (10 * i) & 1023 for i in range(4)]; n_lmdb, mbits = v1 >> 40 & 0xFFFFF, (v1 >> 60 & 7) - 7
    st = (v2 >> 32 & 1023, v2 >> 42 & 1023, v2 >> 52 & 1023)
    if n_lit % 4 or n_lit > LITERALS_PER_BLOCK or n_match > MATCHES_PER_BLOCK or len(z) < p + hsize + n_litb + n_lmdb: raise LzfseError("bvx2 block is damaged or truncated")
    x, pos, freq = int.from_bytes(z[p + 32:p + hsize], "little"), 0, []
    for _ in range(sum(NSYMBOLS)):
        b = x >> pos & 31; n = FREQ_NBITS[b]
        freq.append(8 + (x >> (pos + 4) & 15) if n == 8 else 24 + (x >> (pos + 4) & 1023) if n == 14 else FREQ_VALUE[b]); pos += n
    if pos > 8 * (hsize - 32) or 8 * (hsize - 32) - pos >= 8: raise LzfseError("bvx2 frequency table is damaged")
    fl, fm, fd, fn = freq[:20], freq[20:40], freq[40:104], freq[104:]
    TL, TM, TD, TN = _dec_table(64, fl, L_BITS, L_BASE), _dec_table(64, fm, M_BITS, M_BASE), _dec_table(256, fd, D_BITS, D_BASE), _dec_table(1024, fn)
    p += hsize; lit = bytearray(n_lit); r = _Rev(z, p, p + n_litb, lbits); s0, s1, s2, s3 = ls
    try:
        for i in range(0, n_lit, 4):
            if r.nb < 40: r.fill()
            for j in range(4):
                if j == 0: t = TN[s0]
                elif j == 1: t = TN[s1]
                elif j == 2: t = TN[s2]
                else: t = TN[s3]
                k = t[0]; r.nb -= k
                if r.nb < 0: raise LzfseError("literal stream is truncated")
                nxt = t[2] + (r.acc >> r.nb & ((1 << k) - 1)); lit[i + j] = t[3]
                if j == 0: s0 = nxt
                elif j == 1: s1 = nxt
                elif j == 2: s2 = nxt
                else: s3 = nxt
        r = _Rev(z, p + n_litb, p + n_litb + n_lmdb, mbits); sl, sm, sd = st; lp, d, base = 0, -1, len(out)
        for _ in range(n_match):
            if r.nb < 56: r.fill()
            tb, vb, dl, vbase = TL[sl]; r.nb -= tb
            if r.nb < 0: raise LzfseError("match stream is truncated")
            v = r.acc >> r.nb & ((1 << tb) - 1); sl, L = dl + (v >> vb), vbase + (v & ((1 << vb) - 1))
            tb, vb, dl, vbase = TM[sm]; r.nb -= tb
            if r.nb < 0: raise LzfseError("match stream is truncated")
            v = r.acc >> r.nb & ((1 << tb) - 1); sm, M = dl + (v >> vb), vbase + (v & ((1 << vb) - 1))
            tb, vb, dl, vbase = TD[sd]; r.nb -= tb
            if r.nb < 0: raise LzfseError("match stream is truncated")
            v = r.acc >> r.nb & ((1 << tb) - 1); sd, nd = dl + (v >> vb), vbase + (v & ((1 << vb) - 1))
            if nd: d = nd
            if lp + L > n_lit: raise LzfseError("literal count exceeds the literal stream")
            out += lit[lp:lp + L]; lp += L
            if d < 1 or d > len(out): raise LzfseError("match distance is out of range")
            if M: _copy(out, d, M)
    except IndexError: raise LzfseError("FSE state is out of range")
    if len(out) - base != n_raw: raise LzfseError("bvx2 block decodes to the wrong length")
    return p + n_litb + n_lmdb

def decode(z):
    """Decode an LZFSE stream. Raises LzfseError for damaged, truncated or unsupported input (bvx1 blocks)."""
    out, p = bytearray(), 0
    while True:
        if len(z) < p + 4: raise LzfseError("stream ends without an end marker")
        m = z[p:p + 4]
        if m == b"bvx$": return bytes(out)
        if m == b"bvx-":
            if len(z) < p + 8: raise LzfseError("bvx- header is truncated")
            n, = struct.unpack("<I", z[p + 4:p + 8]); out += z[p + 8:p + 8 + n]; p += 8 + n
            if len(out) < n: raise LzfseError("bvx- block is truncated")
        elif m == b"bvxn":
            if len(z) < p + 12: raise LzfseError("bvxn header is truncated")
            n, nz = struct.unpack("<II", z[p + 4:p + 12])
            if len(z) < p + 12 + nz: raise LzfseError("bvxn block is truncated")
            out += lzvn_decode(z[p + 12:p + 12 + nz], n); p += 12 + nz
        elif m == b"bvx2": p = _block(z, p, out)
        else: raise LzfseError(f"unsupported block {bytes(m)!r}")

# ---- LZVN encoder: a port of Apple's open-source lzvn_encode_base.c (github.com/lzfse/lzfse, BSD 3-clause) with libcompression's hash key (11.INIX-667); actool's index planes under 4096 bytes equal it byte for byte (7.INIX-445, 18 of 18) ----
_LZVN_MAX_D, _LZVN_BACKLOG = 0xFFFF, 400

def _lzvn_literal(out, lit):
    """Literal-only ops (emit_literal)."""
    p, L = 0, len(lit)
    while L > 15: x = min(L, 271); out += bytes((0xE0, x - 16)) + lit[p:p + x]; p += x; L -= x
    if L: out.append(0xE0 + L); out += lit[p:p + L]

def _lzvn_emit(out, lit, M, D, Dp):
    """One (L, M, D) instruction group (emit): literals, then the first match op (at most 10 - 2 L bytes of match), then match-only ops for the rest."""
    p, L = 0, len(lit)
    while L > 15: x = min(L, 271); out += bytes((0xE0, x - 16)) + lit[p:p + x]; p += x; L -= x
    if L > 3: out.append(0xE0 + L); out += lit[p:p + L]; p += L; L = 0
    x = min(M, 10 - 2 * L); M -= x; x -= 3; rest = lit[p:p + L]
    if D == Dp: out.append(0xF0 + x + 3 if L == 0 else (L << 6) + (x << 3) + 6); out += rest
    elif D < 2048 - 2 * 256: out += bytes(((D >> 8) + (L << 6) + (x << 3), D & 255)) + rest
    elif D >= 1 << 14 or M == 0 or x + 3 + M > 34: out.append((L << 6) + (x << 3) + 7); out += struct.pack("<H", D) + rest
    else: x += M; M = 0; out.append(0xA0 + (x >> 2) + (L << 3)); out += struct.pack("<H", D << 2 | x & 3) + rest
    while M > 15: x = min(M, 271); out += bytes((0xF0, x - 16)); M -= x
    if M: out.append(0xF0 + M)

def lzvn_encode(d):
    """The raw LZVN op stream of d with the 8 byte end marker, as Apple's lzvn_encode_buffer writes it (hash table of 4 candidates per 3 byte hash, one pending match, the previous distance as
    a candidate). Fewer than 8 bytes become one literal. The last match found is dropped (the encoder never flushes its pending match), so a stream ends with a few literals.
    Hash key (11.INIX-667): the low 3 bytes times 2654435761, the top 14 bits, i.e. ((x & 0xFFFFFF) * 2654435761 mod 2^32) >> 18. The open-source hash3i ((x & 0xFFFFFF) * 4161 >> 12,
    14 bits) puts other positions into one bucket, so when more than 4 positions share a bucket the two keep different candidates: actool's macOS icon chunks m_noise, m_noise14 and
    m_gama (c569), the texture probes t460 and t471 and the tvOS m-levels car differ under hash3i and are equal under this key, as are the AppIntents archives of 3.INIX-341, where the
    key was first found. Inferred from Apple's output only (110 of 110 actool LZVN streams in the committed cars and the c569 oracle cars, docs/research/inix-667-lzvn-hash.md)."""
    d = bytes(d); n = len(d); out = bytearray()
    src = d + bytes(16); ld = lambda i: int.from_bytes(src[i:i + 4], "little")
    def tz(x): return 4 if x == 0 else ((x & -x).bit_length() - 1) >> 3
    def find(l_begin, m0, m, nk):
        if nk < 3: return None
        D = m - m0
        if D <= 0 or D > _LZVN_MAX_D: return None
        m_end = m + nk
        while nk == 4 and m_end + 4 < n: nk = tz(ld(m_end) ^ ld(m_end - D)); m_end += nk
        while m0 > 0 and m > l_begin and src[m - 1] == src[m0 - 1]: m0 -= 1; m -= 1
        M = m_end - m
        return [m, m_end, M, D, M - (2 if D < 0x600 else 3)]  # m_begin, m_end, M, D, K
    lit_pos, dprev, pending = 0, 0, None
    if n >= 8:
        table, first = {}, [(0, ld(0))] * 4
        def better(c, b): return c[4] > b[4] or (c[4] == b[4] and c[1] > b[1] + 1)
        for cur in range(n - 8):
            vi = ld(cur); h = ((vi & 0xFFFFFF) * 2654435761 & 0xFFFFFFFF) >> 18  # 11.INIX-667: libcompression's key, not the open-source hash3i (module note)
            e = table.get(h, first); table[h] = [(cur, vi)] + list(e[:3])
            if cur < lit_pos: continue
            inc = [0, 0, 0, 0, 0]
            for ik, val in e:
                c = find(lit_pos, ik, cur, tz(val ^ vi))
                if c and better(c, inc): inc = c
            if dprev:
                c = find(lit_pos, cur - dprev, cur, tz(ld(cur - dprev) ^ vi))
                if c:
                    c[4] = c[2] - 1
                    if better(c, inc): inc = c
            if inc[2] == 0:
                if cur - lit_pos >= _LZVN_BACKLOG:
                    if pending: _lzvn_emit(out, src[lit_pos:pending[0]], pending[2], pending[3], dprev); dprev = pending[3]; lit_pos = pending[1]; pending = None
                    else: _lzvn_literal(out, src[lit_pos:lit_pos + 271]); lit_pos += 271
                continue
            if pending is None: pending = inc
            elif pending[1] <= inc[0]: _lzvn_emit(out, src[lit_pos:pending[0]], pending[2], pending[3], dprev); dprev = pending[3]; lit_pos = pending[1]; pending = inc
            else:
                if inc[4] > pending[4]: pending = inc
                _lzvn_emit(out, src[lit_pos:pending[0]], pending[2], pending[3], dprev); dprev = pending[3]; lit_pos = pending[1]; pending = None
    _lzvn_literal(out, src[lit_pos:n])
    return bytes(out) + b"\x06" + bytes(7)

# ---- encoder ----
from array import array
from bisect import bisect_right

def _words(src, count):
    """[int.from_bytes(src[p:p + 4], "little") for p in range(count)], read as four arrays of aligned words (src holds at least count + 3 bytes)."""
    if array("I").itemsize != 4: return [int.from_bytes(src[p:p + 4], "little") for p in range(count)]
    out = [0] * count
    for off in range(4):
        k = len(range(off, count, 4)); a = array("I"); a.frombytes(src[off:off + 4 * k])
        if sys.byteorder == "big": a.byteswap()
        out[off::4] = a
    return out

def _words_keys(src, count):
    """(xs, hs): the little-endian 4 byte word at every position below count and its hash key ((x * 2654435761 mod 2^32) >> 18). 10.INIX-893: on a little-endian host the words go into 64 bit lanes of one big
    integer, so one multiplication, one mask and one shift make every key. A word times the 32 bit constant fits its lane, so no carry reaches the next lane."""
    if sys.byteorder != "little" or count < 64:
        xs = _words(src, count); return xs, [(x * 2654435761 & 0xFFFFFFFF) >> 18 for x in xs]
    lanes = bytearray(8 * count)
    for k in range(4): lanes[k::8] = src[k:k + count]
    xs = memoryview(lanes).cast("Q").tolist()
    keys = (int.from_bytes(lanes, "little") * 2654435761 & int.from_bytes(b"\xff\xff\xff\xff\0\0\0\0" * count, "little")) >> 18 & int.from_bytes(b"\xff\x3f\0\0\0\0\0\0" * count, "little")
    return xs, memoryview(keys.to_bytes(8 * count, "little")).cast("Q").tolist()

def common(d, i, j, cap, n=0):
    """Length of the common prefix of d[i:] and d[j:] (j < i), at most cap, knowing that the first n bytes are equal; compares the first bytes at once, then in growing slices."""
    step, short = 16, min(cap, 12)  # 10.INIX-893: the first slice is 16 bytes, so a match of 12 to 255 bytes needs fewer halvings
    if n < short:  # short matches are the common case: one exclusive or of the first bytes finds the first difference (10.INIX-893)
        x = int.from_bytes(d[i + n:i + short], "little") ^ int.from_bytes(d[j + n:j + short], "little")
        if x: return n + ((x & -x).bit_length() - 1 >> 3)
        n = short
    while n < cap:
        s = min(step, cap - n)
        a, b = d[i + n:i + n + s], d[j + n:j + n + s]
        if a == b: n += s; step = min(step * 2, 1 << 16); continue
        x = int.from_bytes(a, "little") ^ int.from_bytes(b, "little")  # 10.INIX-893: the first differing byte of the slice, without halving it
        return n + ((x & -x).bit_length() - 1 >> 3)
    return n

def _sym(base, v):
    """Symbol of value v: the last base that does not exceed it (bases ascend from 0)."""
    return bisect_right(base, v) - 1

def _emit(lits, ls, ms, ds):
    """One bvx2 block for the literal bytes and the (L, M, D) triples."""
    lits = bytes(lits) + bytes(-len(lits) % 4); prev, dd = 0, []
    for d in ds: dd.append(0 if d == prev else d); prev = d  # distance zero: same as the previous one
    ls_, ms_, ds_ = [_sym(L_BASE, v) for v in ls], [_sym(M_BASE, v) for v in ms], [_sym(D_BASE, v) for v in dd]
    counts = [[0] * n for n in NSYMBOLS]
    for tab, syms in zip(counts, (ls_, ms_, ds_, lits)):
        for v in syms: tab[v] += 1
    freq = [_normalize(n, c) for n, c in zip(NSTATES, counts)]; enc = [_enc_table(n, f) for n, f in zip(NSTATES, freq)]
    # 10.INIX-893: the bit writer (bits are pushed in order and the decoder reads them back in reverse) and the state step of the tANS coder run inline in the two loops. The bytes that leave the writer do not depend on when whole bytes move out of acc.
    buf, acc, nb, st, ent = bytearray(), 0, 0, [0, 0, 0, 0], enc[3]
    for i in range(len(lits) - 4, -1, -4):
        for j in (3, 2, 1, 0):
            sj = st[j]; s0, k, d0, d1 = ent[lits[i + j]]
            if sj >= s0: nbits = k; st[j] = d0 + (sj >> k)
            else: nbits = k - 1; st[j] = d1 + (sj >> nbits)
            acc |= (sj & ((1 << nbits) - 1)) << nb; nb += nbits
        if nb >= 512: m = nb >> 3; buf += (acc & ((1 << (8 * m)) - 1)).to_bytes(m, "little"); acc >>= 8 * m; nb -= 8 * m
    m = (nb + 7) >> 3; buf += acc.to_bytes(m, "little"); litpay, lbits = bytes(buf), nb - 8 * m
    buf, acc, nb, sl, sm, sd, ent_l, ent_m, ent_d = bytearray(), 0, 0, 0, 0, 0, enc[0], enc[1], enc[2]
    for i in range(len(ls) - 1, -1, -1):
        ds_i = ds_[i]; acc |= (dd[i] - D_BASE[ds_i]) << nb; nb += D_BITS[ds_i]
        s0, k, d0, d1 = ent_d[ds_i]
        if sd >= s0: nbits = k; nxt = d0 + (sd >> k)
        else: nbits = k - 1; nxt = d1 + (sd >> nbits)
        acc |= (sd & ((1 << nbits) - 1)) << nb; nb += nbits; sd = nxt
        mi = ms_[i]; acc |= (ms[i] - M_BASE[mi]) << nb; nb += M_BITS[mi]
        s0, k, d0, d1 = ent_m[mi]
        if sm >= s0: nbits = k; nxt = d0 + (sm >> k)
        else: nbits = k - 1; nxt = d1 + (sm >> nbits)
        acc |= (sm & ((1 << nbits) - 1)) << nb; nb += nbits; sm = nxt
        li = ls_[i]; acc |= (ls[i] - L_BASE[li]) << nb; nb += L_BITS[li]
        s0, k, d0, d1 = ent_l[li]
        if sl >= s0: nbits = k; nxt = d0 + (sl >> k)
        else: nbits = k - 1; nxt = d1 + (sl >> nbits)
        acc |= (sl & ((1 << nbits) - 1)) << nb; nb += nbits; sl = nxt
        if nb >= 512: m = nb >> 3; buf += (acc & ((1 << (8 * m)) - 1)).to_bytes(m, "little"); acc >>= 8 * m; nb -= 8 * m
    m = (nb + 7) >> 3; buf += acc.to_bytes(m, "little"); lmdpay, mbits = bytes(buf), nb - 8 * m
    lmdpay = bytes(8) + lmdpay  # 8 zero bytes in front: the decoder may read that far back
    fo, acc, nb = bytearray(), 0, 0
    for v in (x for f in freq for x in f):
        b, n = _freq_bits(v); acc |= b << nb; nb += n
        while nb >= 8: fo.append(acc & 255); acc >>= 8; nb -= 8
    if nb: fo.append(acc)
    p0 = len(lits) | len(litpay) << 20 | len(ls) << 40 | (7 + lbits) << 60
    p1 = st[0] | st[1] << 10 | st[2] << 20 | st[3] << 30 | len(lmdpay) << 40 | (7 + mbits) << 60
    p2 = 32 + len(fo) | sl << 32 | sm << 42 | sd << 52
    return b"bvx2" + struct.pack("<IQQQ", sum(ls) + sum(ms), p0, p1, p2) + bytes(fo) + litpay + lmdpay

MAX_MATCH = 100 * MAX_M  # lzfse_encode_base.c: forward match length limit (a match may still grow backwards)
GOOD_MATCH = 40
WAYS_RANGE = range(WAYS)

_MEMO, _MEMO_BYTES, MEMO_LIMIT = {}, [0], 256 << 20

def encode(d, stream=False):
    """encode_uncached, remembered per process (13.INIX-621). The encoder is a pure function of (d, stream) and the asset writers ask for the same input
    again and again (tvcar.py --self-test: 434 of 737 calls repeat an earlier input), so a repeat returns the stored stream. At most MEMO_LIMIT bytes of output are kept."""
    d = bytes(d); k = (hashlib.sha256(d).digest(), bool(stream))
    z = _MEMO.get(k)
    if z is None:
        z = encode_uncached(d, stream)
        if _MEMO_BYTES[0] + len(z) <= MEMO_LIMIT:
            _MEMO[k] = z; _MEMO_BYTES[0] += len(z)
    return z

def encode_uncached(d, stream=False):
    """LZFSE stream of 'bvx2' blocks for d (any length; empty data gives only the end marker): a port of Apple's lzfse_encode_base.c (4 history entries per hash, one pending match, matches of
    40 bytes or more go out at once). The bytes equal actool's payloads (7.INIX-445: 73 of 75 streams of 4096 bytes and more in the committed cars, among them 44 of 44 bands of the 1024 px colour layers) and liblzfse's lzfse_encode_buffer.
    Block cut (7.INIX-465): the last 945 literals of a run (a literal-only L above 3 * 315 is split into pieces of 315) go into one block as a whole, so a block ends early when they do not fit. The plain piece by piece check explained none of the 14 early ends in two 1 MiB noise planes, this explains 14 of 14, and all three planes of the car noise-low are byte for byte equal. Why 945 is not known (934 cuts, 949 does not).
    Match length cap (7.INIX-483, selector 7.INIX-488): `stream=True` is libcompression's stream encoder (compression_stream_process with FINALIZE over the whole buffer): its input buffer holds 786432 bytes, a pass
    encodes up to held - 400 and the buffer then slides by 523888, so passes end at 786432 + k * 523888 and the public encoder's `maxLength = src_end - pos - 8` cuts a match there that starts before the last 400 bytes of the pass (the last pass
    ends at n - 8 as usual; mo-u65lcr: a match that starts in those 400 bytes is found by the next pass and is not cut, as in the flattened Icon Composer pictures of three live cars). `stream=False` is compression_encode_buffer: one pass over all of d. CoreUI uses the stream for the plain LZFSE bitmap forms (MLEC type 4: lzfse_pack, `compression type 4` of its stream
    writer) and the buffer call for the deepmap2 bands (MLEC type 11, `dmp2`). In the oracle cars the 180 type 4 streams over 786432 bytes that the cap changes (1310720, 1396736, 1489600 and 2097152 bytes) equal actool's only with it, and the 289 type 11 bands that it changes (864080 to 2096640 bytes) only without it. Decided by the caller, not by the size.
    A match that straddles the end of a block is split here (actool's cars show this), liblzfse 1.0 moves it to the next block."""
    d = bytes(d); n = len(d); src = d + bytes(32); out = bytearray(); ends = list(range(786432, n, 523888)) if stream else []; ends.append(n); cur = ends.pop(0); ls, ms, ds, lits = [], [], [], bytearray(); lit_pos = 0
    def push_lmd(L, M, D):
        nonlocal lit_pos
        if len(ls) + 9 > MATCHES_PER_BLOCK or len(lits) + L + 16 > LITERALS_PER_BLOCK: return False
        ls.append(L); ms.append(M); ds.append(D); lits.extend(src[lit_pos:lit_pos + L]); lit_pos += L + M; return True
    def flush():
        nonlocal ls, ms, ds, lits
        if ls or lits: out.extend(_emit(lits, ls, ms, ds)); ls, ms, ds, lits = [], [], [], bytearray()
    def piece(L, M, D):  # a full block is written first and the match goes on in the next one: actool's cars show this, the C code of lzfse 1.0 reverts the whole match instead
        if not push_lmd(L, M, D): flush(); assert push_lmd(L, M, D)
    def backend_match(pos, length, dist):
        L, M = pos - lit_pos, length
        while L > 3 * MAX_L: piece(MAX_L, 0, 1); L -= MAX_L
        if ls and len(lits) + L + 16 > LITERALS_PER_BLOCK: flush()  # 7.INIX-465: the last 945 literals of a run go into one block as a whole (14 of 14 early block ends in two noise planes; 945 lies between 934 and 949)
        while L > MAX_L: piece(MAX_L, 0, 1); L -= MAX_L
        while M > MAX_M: piece(L, MAX_M, dist); L = 0; M -= MAX_M
        if L > 0 or M > 0: piece(L, M, dist)
    def backend_literals(L): backend_match(lit_pos + L, 0, 1)
    pending = None  # pending: (pos, length, distance)
    xs, hs = _words_keys(src, max(n - 8, 0))  # 13.INIX-630: the little-endian 4 byte word at every position and its hash key, computed before the loop
    end, pos = max(n - 8, 0), -1
    # 10.INIX-893: the hash table of the C code keeps the WAYS newest positions of a key. Every position below pos is in it, so these are the first WAYS links of the chain
    # c = prev[pos], prev[c], ... where prev[q] is the position of the same key before q. One pass over all positions builds prev, and a match then costs no table update.
    last, prev = [-1] * 16384, array("i", bytes(4 * end))
    for q, hh in enumerate(hs): prev[q] = last[hh]; last[hh] = q
    while True:
        pos += 1
        if pos >= end: break
        if pos < lit_pos:  # 13.INIX-630: the positions inside a match that has gone out need no work (cur is only read below and only grows)
            pos = min(lit_pos, end) - 1; continue
        while pos >= cur - 400 and ends: cur = ends.pop(0)  # mo-u65lcr: the last 400 bytes of a pass belong to the next one
        x = xs[pos]; c = prev[pos]
        ilen = iref = 0; ipos = pos; cap = None
        for _ in WAYS_RANGE:
            if c < 0: break
            p = c; c = prev[p]
            if p + MAX_D < pos or xs[p] != x: continue
            if cap is None: maxl = n - pos - 8; cap = 4 if maxl <= 4 else 4 + 8 * -(-(maxl - 4) // 8)  # the C loop adds 8 while length < maxl: it ends at the first such length at or above maxl
            length = 4 if cap > 4 and src[pos + 4] != src[p + 4] else common(src, pos, p, cap, 4)  # 13.INIX-630: what common returns when the fifth bytes differ, without the call
            if cur < n and length > 392: length = min(length, 4 + 8 * -(-(cur - pos - 12) // 8))  # only a match of over 392 bytes reaches the end of its pass
            if length > ilen: ilen, iref = length, p
        if ilen == 0:
            if pos - lit_pos > 8 * MAX_L:
                if pending: backend_match(*pending); pending = None
                else: backend_literals(MAX_L)
            continue
        ilen = min(ilen, MAX_MATCH)
        while ipos > lit_pos and iref > 0 and src[iref - 1] == src[ipos - 1]: ipos -= 1; iref -= 1
        ilen += pos - ipos; inc = (ipos, ilen, ipos - iref)
        if ilen >= GOOD_MATCH:
            if pending and pending[0] + pending[1] <= ipos and ipos - lit_pos > 3 * MAX_L and pending[0] - lit_pos <= 3 * MAX_L: backend_match(*pending)  # 4.INIX-504: a good match after more than 945 literal bytes sends the pending match out first when it starts within the first 945 of them, else the pending match is dropped. Fitted on the committed streams (291 of 292 equal, the limits 905 to 1006 and 804 to 945 fit equally; v149 layer: 6 literals + 4 bytes at distance 8, then 1105 bytes; the same layer: a 5 byte match at distance 65504 after 1089 literals is dropped)  # 4.INIX-504: a pending match more than 945 literal bytes before a good one goes out first, a nearer one is dropped (v149-two layer: 1105 bytes gap, emitted; 7 bytes gap, dropped; the limit is fitted: 290 of 292 committed streams equal for any limit from 900 to 1000)
            backend_match(*inc); pending = None
        elif pending is None: pending = inc
        elif pending[0] + pending[1] <= ipos: backend_match(*pending); pending = inc
        else: backend_match(*(inc if ilen > pending[1] else pending)); pending = None
    if pending: backend_match(*pending)
    if n - lit_pos > 0: backend_literals(n - lit_pos)
    flush()
    return bytes(out) + b"bvx$"

# ---- self-test ----
def _self_test():
    import random
    r = random.Random(234); flat = bytes(100000); text = b"".join(bytes((r.randrange(4) * 60,)) * r.randrange(1, 40) for _ in range(6000)); noise = bytes(r.randrange(256) for _ in range(20000))
    mixed = text[:30000] + noise[:5000] + text[:30000] + bytes(r.randrange(256) for _ in range(3000)) + b"abc" * 5000
    many = bytes(r.choice(b"abcdefgh") for _ in range(100000))  # more literals and matches than one block holds
    for data in (mixed[:1000], noise[:100], text[:77], noise[:30]):  # 10.INIX-893: the lane arithmetic of _words_keys gives the word and the key of the definition, below and above its 64 position cut
        c = max(len(data) - 8, 0); xs, hs = _words_keys(data + bytes(32), c); assert xs == [int.from_bytes((data + bytes(32))[p:p + 4], "little") for p in range(c)] and hs == [(x * 2654435761 & 0xFFFFFFFF) >> 18 for x in xs]
    for data in (b"", b"a", b"abcd", b"abcabcabcabc", flat, text, noise, mixed, many, bytes(range(256)) * 300, bytes(700000)):
        z = encode(data); assert decode(z) == data, len(data)
    m = bytes(range(256)) * 300  # 13.INIX-621: the memo returns what the encoder writes, per (data, stream), and a repeat is not encoded again
    assert encode(m) == encode_uncached(m) and encode(m, True) == encode_uncached(m, True) and (hashlib.sha256(m).digest(), True) in _MEMO and encode(bytearray(m)) is encode(m)
    assert len(encode(flat)) < 260 and len(encode(bytes(700000))) < 700 and len(encode(mixed)) < len(mixed) // 4  # flat data costs the frequency tables (about 200 bytes) and a few tokens
    z = bytes(1310720); assert decode(encode(z, True)) == z and encode(z, True) != encode(z) and encode(z[:700000], True) == encode(z[:700000])  # 7.INIX-488: the stream pass cap cuts a long match at 786432 and 1310320, a buffer under 786432 bytes is one pass
    try: decode(b"bvx2" + bytes(28) + b"bvx$")
    except LzfseError: pass
    else: raise AssertionError("damaged header accepted")
    for bad in (encode(text)[:-6], encode(text)[:40] + b"\xff" * 30, b"bvxX0000", b"bvx1" + bytes(800)):
        try: decode(bad)
        except LzfseError: continue
        raise AssertionError("damaged stream accepted")
    import glob, os  # 11.INIX-667: Apple's LZVN streams of the AppIntents archives (3.INIX-341) need libcompression's hash key; hash3i misses all five
    fx = sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../appintents/fixtures/ssu/lzvn", "*.lzfse")))
    assert len(fx) == 5, fx
    for f in fx:
        z = open(f, "rb").read(); n, nz = struct.unpack("<II", z[4:12]); assert z[:4] == b"bvxn" and z[12 + nz:] == b"bvx$", f
        raw = open(f[:-len(".lzfse")] + ".raw", "rb").read(); assert lzvn_decode(z[12:12 + nz], n) == raw and lzvn_encode(raw) == z[12:12 + nz], f
    print("lzfse self-test ok")

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: _self_test()
    else: sys.exit(__doc__)
