"""Compile a small subset of the code requirement language to a binary requirement blob (3.INIX-222). rcodesign 0.29.0 only reads compiled requirements; Apple's `csreq -b` is not on Linux.

Grammar (Security framework requirement language, expression form only):
  req   := ["=" ] ["designated" "=>"] or
  or    := and ("or" and)*      and := not ("and" not)*      not := "!" not | atom
  atom  := "(" or ")" | "true" | "false" | "identifier" STRING | "anchor" "apple" ["generic"] | "cdhash" H"HEX"
         | "anchor" ["="] H"SHA1" | "certificate" SLOT "=" H"SHA1"
         | ("certificate" SLOT | "anchor") "[" ("subject." NAME | "field." OID) "]" [MATCH]
         | "info" "[" KEY "]" [MATCH] | "entitlement" "[" KEY "]" [MATCH]
  SLOT  := "leaf" | "root" | INTEGER (leaf 0, root -1)      KEY := STRING | word without "-"
  MATCH := "exists" | "absent" | OP VALUE (OP in = ~ < > <= >=; VALUE a STRING or a word without "-", not a keyword)
Anything else (platform, named requirements, host/guest/library forms, timestamp comparisons, escapes inside strings) raises ValueError: fail loudly rather than guess an encoding.
Opcodes are those of Security's requirement.h (opFalse 0, opTrue 1, opIdent 2, opAppleAnchor 3, opAnchorHash 4, opAnd 6, opOr 7, opCDHash 8, opNot 9, opInfoKeyField 10, opCertField 11, opCertGeneric 14, opAppleGenericAnchor 15, opEntitlementField 16). Match codes: exists 0, = 1, ~ 2, < 5, > 6, <= 7, >= 8, absent 14. All of it was checked byte for byte against Apple's `csreq -b` (scripts/swiftbuild/standins/csreq-oracle.json). `*` in a value is kept in the string, csreq does not turn it into a begins-with or ends-with code.
"""
import re, struct

TOKEN = re.compile(r'\s*(?:(=>)|([()!])|"((?:[^"\\]|\\.)*)"|H"([0-9a-fA-F]+)"|([A-Za-z_][\w.\-]*)|(<=|>=|[\[\]<>=~])|(-?\d+))')
COMMENT = re.compile(r'("(?:[^"\\]|\\.)*")|/\*.*?\*/', re.S)
MATCH_OPS = {"=": 1, "~": 2, "<": 5, ">": 6, "<=": 7, ">=": 8}
KEYWORDS = {"true", "false", "and", "or", "exists", "absent", "anchor", "apple", "generic", "certificate", "identifier", "info", "entitlement", "cdhash", "leaf", "root", "designated", "timestamp"}


def _str(b): return struct.pack(">I", len(b)) + b + b"\0" * (-len(b) % 4)


def _oid(dotted):
    """Dotted OID -> DER content octets (no tag or length)."""
    a = dotted.split(".")
    if len(a) < 2 or not all(x.isdigit() for x in a) or int(a[0]) > 2: raise ValueError(f"requirement: bad OID {dotted!r}")
    out = bytearray()
    for n in [40 * int(a[0]) + int(a[1])] + [int(x) for x in a[2:]]:
        chunk = [n & 0x7f]
        while n >> 7: n >>= 7; chunk.append(0x80 | n & 0x7f)
        out += bytes(reversed(chunk))
    return bytes(out)


def compile_requirement(text):
    """Requirement text -> single-requirement blob (magic 0xfade0c00, kind 1)."""
    s = COMMENT.sub(lambda m: m.group(1) or " ", text).strip()
    s = s[1:] if s.startswith("=") else s
    toks, pos = [], 0
    while pos < len(s.rstrip()):
        m = TOKEN.match(s, pos)
        if not m: raise ValueError(f"cannot parse requirement at {s[pos:pos + 20]!r}")
        pos = m.end(); toks.append(next((k, v) for k, v in zip("=PSHWON", m.groups()) if v is not None))
    if toks[:2] == [("W", "designated"), ("=", "=>")]: toks = toks[2:]
    i = [0]
    peek = lambda: toks[i[0]] if i[0] < len(toks) else (None, None)
    def take(kind=None, val=None):
        t = peek()
        if t[0] is None or (kind and t[0] != kind) or (val and t[1] != val): raise ValueError(f"requirement: expected {val or kind}, got {t[1] or 'end'!r}")
        i[0] += 1; return t[1]
    def bin_(sub, word, op):
        out = sub()
        while peek() == ("W", word): take(); out = struct.pack(">I", op) + out + sub()
        return out
    def text_(what):
        """String or plain word (no hyphen, not a keyword) -> bytes; csreq has no escapes in strings."""
        k, v = peek()
        if k == "S":
            if "\\" in v: raise ValueError(f"requirement: escape in {what} is not supported")
        elif k != "W" or "-" in v or v in KEYWORDS: raise ValueError(f"requirement: bad {what} {v or 'end'!r}")
        take(); return v.encode()
    def match():
        k, v = peek()
        if (k, v) == ("W", "exists"): take(); return struct.pack(">I", 0)
        if (k, v) == ("W", "absent"): take(); return struct.pack(">I", 14)
        if k == "O" and v in MATCH_OPS: take(); return struct.pack(">I", MATCH_OPS[v]) + _str(text_("match value"))
        if (k, v) == ("W", "timestamp"): raise ValueError("requirement: timestamp comparisons are not supported")
        return struct.pack(">I", 0)  # csreq: no operator means exists
    def hash_(slot):
        h = bytes.fromhex(take("H"))
        if len(h) != 20: raise ValueError("requirement: certificate hash must be 20 bytes (SHA-1)")
        return struct.pack(">Ii", 4, slot) + _str(h)
    def cert(slot):
        if peek() == ("O", "="): take(); return hash_(slot)
        take("O", "["); k, v = take("W"), None
        if k.startswith("subject.") and len(k) > 8 and "-" not in k: out = struct.pack(">Ii", 11, slot) + _str(k.encode())
        elif k.startswith("field."): out = struct.pack(">Ii", 14, slot) + _str(_oid(k[6:]))
        else: raise ValueError(f"requirement: certificate field {k!r} is not supported (subject.NAME, field.OID)")
        take("O", "]"); return out + match()
    def atom():
        k, v = peek()
        if (k, v) == ("P", "("): take(); out = orx(); take("P", ")"); return out
        if (k, v) == ("P", "!"): take(); return struct.pack(">I", 9) + atom()
        if k != "W": raise ValueError(f"requirement: unexpected {v or 'end'!r}")
        take()
        if v in ("true", "false"): return struct.pack(">I", int(v == "true"))
        if v == "identifier": return struct.pack(">I", 2) + _str((take("S") if peek()[0] == "S" else take("W")).encode())
        if v == "cdhash": return struct.pack(">I", 8) + _str(bytes.fromhex(take("H")))
        if v == "certificate":
            k, w = peek()
            if k == "N": slot = int(take("N"))
            elif (k, w) in (("W", "leaf"), ("W", "root")): slot = 0 if take() == "leaf" else -1
            else: raise ValueError(f"requirement: bad certificate position {w or 'end'!r}")
            return cert(slot)
        if v in ("info", "entitlement"):
            take("O", "["); key = text_(f"{v} key"); take("O", "]")
            return struct.pack(">I", 10 if v == "info" else 16) + _str(key) + match()
        if v == "anchor":
            if peek()[0] in ("H", "O"):
                if peek() == ("O", "["): return cert(-1)
                if peek() == ("O", "="): take()
                return hash_(-1)
            take("W", "apple")
            if peek() == ("W", "generic"): take(); return struct.pack(">I", 15)
            return struct.pack(">I", 3)
        raise ValueError(f"requirement: {v!r} is not in the supported subset (identifier, anchor, certificate, info, entitlement, cdhash, true, false, and, or, !)")
    andx = lambda: bin_(atom, "and", 6)
    orx = lambda: bin_(andx, "or", 7)
    if not toks: raise ValueError("empty requirement")
    body = orx()
    if i[0] != len(toks): raise ValueError(f"requirement: trailing {peek()[1]!r}")
    return struct.pack(">3I", 0xfade0c00, 12 + len(body), 1) + body
