"""Validator for launch and library constraint plists, as Apple's `codesign --enforce-constraint-validity` judges them (3.INIX-300).

Rules measured on macOS 26.0 (25A354) by scripts/signing/vm_codesign_constraints.sh; scripts/swiftbuild/standins/constraint-oracle.json holds Apple's verdict for every case and
selftest300.py checks this module against all of them. rcodesign wraps whatever it gets as {ccat, comp, reqs, vers} without looking; Apple's validator knows these keys only:

  bool  (a number whose integer part is 0 or 1 is accepted too, 3.INIX-404): apple-internal, is-sip-protected, on-system-volume, on-authorized-authapfs-volume, is-main-binary, developer-mode,
        in-tc-with-constraint-category, sip-enabled, is-init-proc (launch only), is-kernel-proc (launch only), platform-identifier-for-current-process and team-identifier-for-current-process (library only)
  int   (a bool or real is accepted too): validation-category, platform-identifier, launch-type (launch only), platform (launch only)
  string: signing-identifier, team-identifier, os-environment       data: cdhash (any length), info-plist-hash (launch only)
  code-signing-flags: a dict that Apple's validator reads with its own keys; only {} and {"$optional": {}} are known (3.INIX-404), any key is refused as Unknown Key as Apple does for every name tried (46)
  entitlements (launch only): a dict, {} or {"$query": [TUPLE, ...]}; a TUPLE is [OPCODE, ARGUMENT] (3.INIX-393): OPCODE a number (any int, bool or real), ARGUMENT any plist value but a date
    (Apple's codesign refuses a date when it signs), nested at will. A tuple of 0 or 1 elements and a non-number opcode are refused ("Success" and "Unexpected Type" in Apple's words), as are 3 or more elements.
    An opcode is not checked against a list of known operations: Apple's validator took 0 to 39, -1, 1000 and true and false alike.
A key of a string, int or data type may hold {"$in": [values of that type]}; an int key may hold {"$lt": n} or {"$gt": n} (one operator). {"$or": {...}} and {"$and": {...}} hold a
non-empty dict of the same kind, at most 4 nested; {"$optional": {...}} (not nested, not holding $or or $and) lets keys this macOS does not know pass, but still checks the known ones.
{"$or-array": [TUPLE, ...]} and {"$and-array": [...]} (3.INIX-404; Apple's own launch constraints use $or-array): a TUPLE is [] or [NAME] or [NAME, DICT] with NAME "$and", "$or" or "$optional" and DICT read as the
value of that operator (non-empty, but for $optional); any other NAME is refused, as Unexpected key when Apple knows it as a key or operator and as Unknown Key otherwise. A tuple counts as one nesting level like $or and $and, the
array itself does not. The four-levels limit is Apple's validator; signing also fails (LWCRError Code=2) when the plist nests more than 11 containers (dicts and lists, the root counting 1), which four nested arrays do and
--validate-constraint does not notice. An array may stand wherever a
constraint key may, inside $or and $and as well, but not in $optional and not as the operator dict of a key (Apple: "Sub dictionary violated a precondition").
Launch (self, parent, responsible) and library constraints share the rules except the "launch only" and "library only" keys. Anything else is refused: unknown keys, $not, $eq, $ge, $le, $ne, wrong types,
an empty dict. Apple's default is to warn and sign anyway; the stand-in behaves as with --enforce-constraint-validity. Use $optional for a key a newer macOS defines.
DER (3.INIX-394): rcodesign 0.29.0 cannot write data or real values, so der() writes the {ccat, comp, reqs, vers} blob itself, as Apple does: data is an OCTET STRING, a real is cut towards zero to a 64-bit
integer (nan is 0, +-inf and out-of-range values saturate; Apple does that, measured), an integer of 2**63 or more wraps to 64 bits. codesign.py lets rcodesign sign a placeholder of the same length (data as a string of the same
length) and patch() puts the real bytes in its place and fixes the hashes of the special slots.
"""
import datetime, hashlib, struct
import cdflags, derq
BOOL = {"apple-internal", "is-sip-protected", "on-system-volume", "on-authorized-authapfs-volume", "is-main-binary", "is-init-proc", "developer-mode", "in-tc-with-constraint-category", "sip-enabled",
        "is-kernel-proc", "platform-identifier-for-current-process", "team-identifier-for-current-process"}
INT = {"validation-category", "launch-type", "platform", "platform-identifier"}
STR = {"signing-identifier", "team-identifier", "os-environment"}
DATA = {"cdhash", "info-plist-hash"}
LAUNCH_ONLY = {"is-init-proc", "launch-type", "platform", "entitlements", "is-kernel-proc", "info-plist-hash"}
LIBRARY_ONLY = {"platform-identifier-for-current-process", "team-identifier-for-current-process"}
ARRAYS = ("$or-array", "$and-array")
MAX_DEPTH = 4  # nested $or and $and, and tuples of $or-array and $and-array
MAX_PLIST_DEPTH = 11  # signing fails (LWCRError Code=2, while --validate-constraint says nothing) when the plist nests more containers than this: 11 signs, 12 fails (3.INIX-404, 757 probes, no exception)


class Invalid(ValueError):
    """Apple's LWCR error text and the key path, e.g. `Unknown Key, Context: $or -> foo`."""


def _num(v): return isinstance(v, (bool, int, float))


def _scalar(key, v):
    if key in BOOL: return _num(v) and _int(v) in (0, 1)  # Apple reads a number as an integer (a real is cut towards zero), and only 0 and 1 are flags
    return _num(v) if key in INT else isinstance(v, str) if key in STR else isinstance(v, bytes)


def _leaf(key, v, path):
    if isinstance(v, dict):
        if key in BOOL: raise Invalid(f"Unexpected type for key, Context: {path}")
        if len(v) > 1: raise Invalid(f"Too many keys for dictionary, Context: {path} -> {sorted(v)[1]}")
        for op, arg in v.items():
            if op == "$in":
                if not isinstance(arg, list): raise Invalid(f"Unexpected type for key, Context: {path} -> $in")
                if not all(_scalar(key, x) for x in arg): raise Invalid(f"Unexpected type for array, Context: {path} -> $in -> Array")
            elif op == "$optional" and arg == {}: continue  # shortcut: only the empty dict was probed (Apple accepts it); a key's $optional with content is refused like $or
            elif op in ("$or", "$and", "$optional", *ARRAYS): raise Invalid(f"Sub dictionary violated a precondition set by the parent dictionary, Context: {path} -> {op}")
            elif op in ("$lt", "$gt"):
                if key not in INT: raise Invalid(f"Sub dictionary violated a precondition set by the parent dictionary, Context: {path} -> {op}")
                if not _num(arg): raise Invalid(f"Unexpected type for key, Context: {path} -> {op}")
            else: raise Invalid(f"Unknown Key, Context: {path} -> {op}")
    elif not _scalar(key, v): raise Invalid(f"Unexpected type for key, Context: {path}")


def _check(d, library, path, depth, optional):
    if not isinstance(d, dict): raise Invalid(f"Unexpected type for key, Context: {path.rpartition(' -> ')[2]}")
    if not d and not optional: raise Invalid(f"Dictionary does not specify any constraints, Context: {path}")
    for k, v in d.items():
        here = f"{path} -> {k}" if path else k
        if k in ("$or", "$and"):
            if optional: raise Invalid(f"Sub dictionary violated a precondition set by the parent dictionary, Context: {here}")
            if depth >= MAX_DEPTH: raise Invalid(f"Constraint is too deeply nested, Context: {here}")
            _check(v, library, here, depth + 1, False)
        elif k in ARRAYS:
            if optional: raise Invalid(f"Sub dictionary violated a precondition set by the parent dictionary, Context: {here}")
            _array(v, library, here, depth)
        elif k == "$optional":
            if optional: raise Invalid(f"Sub dictionary violated a precondition set by the parent dictionary, Context: {here}")
            _check(v, library, here, depth, True)
        elif k in BOOL | INT | STR | DATA:
            if library and k in LAUNCH_ONLY or not library and k in LIBRARY_ONLY: raise Invalid(f"Key not supported for the specified category, Context: {here}")
            _leaf(k, v, here)
        elif k == "entitlements":
            if library: raise Invalid(f"Key not supported for the specified category, Context: {here}")
            if not isinstance(v, dict): raise Invalid(f"Unexpected type for key, Context: {here}")
            if len(v) > 1 and "$query" in v: raise Invalid(f"Too many keys for dictionary, Context: {here} -> {min(x for x in v if x != '$query')}")
            for q in v:
                if q != "$query": raise Invalid(f"Unexpected key, Context: {here} -> {q}")
                _query(v[q], f"{here} -> $query -> Query Array")
        elif k == "code-signing-flags":
            if not isinstance(v, dict): raise Invalid(f"Unexpected type for key, Context: {here}")
            for q, x in v.items():
                if optional: break  # a key this macOS may not know, so neither do its sub-keys (Apple accepts {"$optional": {"code-signing-flags": {"a": 1}}})
                if q == "$optional" and isinstance(x, dict) and not x: continue  # shortcut: its non-empty content (keys Apple knows inside) was not probed
                if q in ("$in", "$lt", "$gt"): raise Invalid(f"Sub dictionary violated a precondition set by the parent dictionary, Context: {here} -> {q}")
                raise Invalid(f"Unknown Key, Context: {here} -> {q}")
        elif optional: continue  # a key this macOS may not know
        elif k in ("$in", "$query", "$lt", "$gt"): raise Invalid(f"Unexpected key, Context: {here}")
        else: raise Invalid(f"Unknown Key, Context: {here}")


KNOWN = BOOL | INT | STR | DATA | {"entitlements", "code-signing-flags", "$in", "$query", "$lt", "$gt", *ARRAYS}


def _array(v, library, path, depth):
    """Value of $or-array or $and-array: a list of tuples [], [NAME] or [NAME, DICT] (3.INIX-404)."""
    if not isinstance(v, list): raise Invalid(f"Unexpected type for key, Context: {path}")
    for t in v:
        if not isinstance(t, list): raise Invalid(f"Unexpected type for key, Context: {path}")
        if t and not isinstance(t[0], str): raise Invalid(f"Unexpected Type, Context: {path}")
        if len(t) > 2: raise Invalid(f"Too many elements in array, Context: {path}")
        if not t: continue
        name = t[0]
        if name not in ("$and", "$or", "$optional"):
            known = name in KNOWN and not (library and name in LAUNCH_ONLY) and not (not library and name in LIBRARY_ONLY)
            raise Invalid(f"{'Unexpected key' if known else 'Unknown Key'}, Context: {path}")
        if len(t) == 1: continue
        here = f"{path} -> {name}"
        if not isinstance(t[1], dict): raise Invalid(f"Unexpected Type, Context: {here}")
        if depth >= MAX_DEPTH: raise Invalid(f"Constraint is too deeply nested, Context: {here}")  # a tuple of $optional counts as a level too (measured)
        _check(t[1], library, here, depth + 1, name == "$optional")


def _depth(v):
    """Nesting of the containers (dicts and lists) of a plist; the root dict counts as 1."""
    return 1 + max(map(_depth, v.values() if isinstance(v, dict) else v), default=0) if isinstance(v, (dict, list)) else 0


def _query(q, path):
    if not isinstance(q, list): raise Invalid(f"Unexpected type for key, Context: {path}")
    for t in q:
        if not isinstance(t, list): raise Invalid(f"Unexpected Type, Context: {path}")
        if t and not _num(t[0]): raise Invalid(f"Unexpected Type, Context: {path} -> Query Tuple")
        if len(t) > 2: raise Invalid(f"Too many elements in array, Context: {path} -> Query Tuple")
        if len(t) < 2: raise Invalid(f"Success, Context: {path} -> Query Tuple")  # Apple's own words for a tuple without an argument
        _nodate(t[1], path)


def _nodate(v, path):
    if isinstance(v, datetime.datetime): raise Invalid(f"Unexpected Type, Context: {path} -> Query Tuple (a date value: Apple's codesign cannot sign it)")
    for x in (v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()): _nodate(x, path)


def _int(v):
    """What Apple's encoder makes of a number: a bool stays a bool, a real is cut towards zero and saturates, nan is 0, an integer wraps to 64 bits signed."""
    if isinstance(v, bool): return v
    if isinstance(v, float): return 0 if v != v else max(-2**63, min(2**63 - 1, int(v))) if abs(v) != float("inf") else (2**63 - 1 if v > 0 else -2**63)
    return (v + 2**63) % 2**64 - 2**63


def _norm(v, data):
    """Plist value -> value rcodesign can write; data(bytes) decides what bytes become."""
    if isinstance(v, (int, float)): return _int(v)
    if isinstance(v, bytes): return data(v)
    if isinstance(v, dict): return {k: _norm(x, data) for k, x in v.items()}
    if isinstance(v, list): return [_norm(x, data) for x in v]
    return v


def placeholder(plist):
    """The plist for rcodesign: reals as integers, data as a string of as many X as it has bytes, so rcodesign writes a blob of the length der() has."""
    return _norm(plist, lambda b: "X" * len(b))


def _der(v):
    if isinstance(v, bool): return derq.tlv(0x01, b"\xff" if v else b"\x00")
    if isinstance(v, int): return derq.tlv(0x02, v.to_bytes(((v if v >= 0 else ~v).bit_length() + 8) // 8, "big", signed=True))
    if isinstance(v, bytes): return derq.tlv(0x04, v)
    if isinstance(v, str): return derq.tlv(0x0C, v.encode())
    if isinstance(v, list): return derq.tlv(0x30, b"".join(map(_der, v)))
    return derq.tlv(0xB0, b"".join(derq.tlv(0x30, derq.tlv(0x0C, k.encode()) + _der(v[k])) for k in sorted(v, key=lambda k: k.encode())))


def der(plist, ccat=0):
    """The constraint blob (magic 0xfade8181, length, DER of {ccat, comp: 1, reqs: plist, vers: 1}) Apple's codesign writes into code-signature slots 8 to 11."""
    body = derq.tlv(0x70, derq.tlv(0x02, b"\x01") + _der({"ccat": ccat, "comp": 1, "reqs": _norm(plist, bytes), "vers": 1}))
    return struct.pack(">II", 0xfade8181, 8 + len(body)) + body


def patch(path, blobs):
    """Put the blobs ({slot 8..11: bytes}) into the signature of a signed Mach-O in place of those rcodesign wrote (same length, see placeholder) and update the special-slot hash of
    every CodeDirectory. Thin or universal files; ValueError when a slice lacks the slot or the length differs."""
    d = bytearray(open(path, "rb").read())
    for off, _ in cdflags._slices(d):
        ncmds, p, sig = struct.unpack_from("<I", d, off + 16)[0], off + 32, None
        for _ in range(ncmds):
            cmd, size = struct.unpack_from("<2I", d, p)
            if cmd == 0x1d: sig = off + struct.unpack_from("<I", d, p + 8)[0]
            p += size
        if sig is None or struct.unpack_from(">I", d, sig)[0] != 0xfade0cc0: raise ValueError("no embedded signature")
        ents = {t: o for t, o in (struct.unpack_from(">2I", d, sig + 12 + 8 * i) for i in range(struct.unpack_from(">I", d, sig + 8)[0]))}
        for slot, new in blobs.items():
            o = sig + ents.get(slot, -sig)
            if o < sig or struct.unpack_from(">I", d, o + 4)[0] != len(new): raise ValueError(f"slot {slot}: the signature has no blob of {len(new)} bytes there")
            d[o:o + len(new)] = new
        for t, c in ents.items():
            if t != 0 and not 0x1000 <= t <= 0x1004: continue
            cd = sig + c; hoff, nspecial, size, kind = struct.unpack_from(">I", d, cd + 16)[0], struct.unpack_from(">I", d, cd + 24)[0], d[cd + 36], d[cd + 37]
            algo = {1: "sha1", 2: "sha256", 3: "sha256", 4: "sha384"}[kind]
            for slot, new in blobs.items():
                if slot > nspecial: raise ValueError(f"CodeDirectory has no special slot {slot}")
                d[cd + hoff - slot * size:cd + hoff - (slot - 1) * size] = hashlib.new(algo, new).digest()[:size]
    open(path, "wb").write(d)


def validate(plist, category):
    """category: "launch" or "library". Raises Invalid with Apple's wording when its validator refuses the plist, or when rcodesign could not write it."""
    if category not in ("launch", "library"): raise ValueError(category)
    if not isinstance(plist, dict): raise Invalid("Error reading constraint: the root must be a dictionary")
    _check(plist, category == "library", "", 0, False)
    if _depth(plist) > MAX_PLIST_DEPTH: raise Invalid(f"signing fails: Error parsing light weight code requirement data (LWCRError Code=2), the plist nests more than {MAX_PLIST_DEPTH} containers")
