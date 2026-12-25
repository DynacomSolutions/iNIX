#!/usr/bin/env python3 -I
"""3.INIX-404: ask Apple's codesign about `developer-mode` and the `$or-array` / `$and-array` operators (macOS VM), one plist per probe.

  vm_constraint_array.py        prints `PROBE <json plist> launch=<verdict> self=<verdict> library=<verdict>` per probe (bytes as {"$data": hex}), then the key-like strings next to `is-sip-protected` in the dyld cache
Launch: `codesign --validate-constraint`; self: signing with `--enforce-constraint-validity --launch-constraint-self`. Library: `codesign --enforce-constraint-validity --library-constraint` on a copy of /usr/bin/true (exit 1 when refused).
Apple's own use (3.INIX-393 log, rmdinspect and SSFileCopyReceiver): {"$or-array": [["$and", {...}], ["$and", {...}]]} is DER for an array of [key, dict] pairs; the probes test that shape and its neighbours.
"""
import glob, json, mmap, os, plistlib, re, shutil, subprocess, sys, tempfile

show = lambda v: json.dumps(v, default=lambda b: {"$data": b.hex()})
S, T = {"signing-identifier": "a"}, {"team-identifier": "T"}


def ROUND1():
    for k in ("$or-array", "$and-array"):
        for v in ([], [["signing-identifier", "a"]], [["$and", S]], [["$or", S]], [["$and", S], ["$and", T]], [["$or", S], ["$and", T]], [["signing-identifier", "a"], ["team-identifier", "T"]],
                  [{"$and": S}], [{"$or": S}], [S], [S, T], [{}], [[]], [["a"]], [["a", "b"]], [["$and"]], [["$and", S, T]], [["$and", {}]], [["$and", "a"]], [["$and", [S]]], [["$and", [["signing-identifier", "a"]]]],
                  ["a"], [1], [True], [b"x"], [[["$and", S]]], [["unknown-key", True]], [["$optional", S]], [["$not", S]], [["developer-mode", True]], [["validation-category", {"$in": [1]}]],
                  [["validation-category", 1]], [["launch-type", 2]], [["platform", 1]], [["is-init-proc", True]], [["entitlements", {"$query": []}]], [[1, "a"]], [["$and", {"$or": S}]], [["$and", {"$or-array": []}]],
                  [["$and", {"$or-array": [["$and", S]]}]], [["$or-array", []]], [["$and", {"$and-array": [["$or", S]]}]], [["signing-identifier", {"$in": ["a", "b"]}]], [["$in", ["a"]]]):
            yield {k: v}
        yield {k: [["$and", S]], "team-identifier": "T"}; yield {k: [["$and", S]], k.replace("or", "and") if "or" in k else k.replace("and", "or"): [["$and", T]]}
        yield {"$or": {k: [["$and", S]]}}; yield {"$and": {k: [["$and", S]]}}; yield {"$optional": {k: [["$and", S]]}}; yield {"$or": {k: [], "team-identifier": "T"}}; yield {"$optional": {k: []}}
        yield {"signing-identifier": {k: ["a"]}}; yield {k: "a"}; yield {k: 1}; yield {k: True}; yield {k: b"x"}; yield {k: {"$and": S}}
        d = [["$and", S]]
        for n in range(1, 8): d = [["$and", {k: d}]]; yield {k: d}  # nesting depth
        for n in range(1, 8):
            x = S
            for _ in range(n): x = {"$and": x}
            yield {k: [["$and", x]]}
    for dm in (True, False, 0, 1, 2, 1.5, -1, "yes", "true", "", b"x", [True], {}, {"$in": [True]}, {"$in": [1]}, {"$lt": 1}, {"$gt": 0}, {"$eq": True}):
        yield {"developer-mode": dm}
    for w in ({"$or": {"developer-mode": True, "apple-internal": True}}, {"$and": {"developer-mode": True, "signing-identifier": "a"}}, {"$optional": {"developer-mode": True}}, {"$optional": {"developer-mode": "x"}},
              {"developer-mode": True, "apple-internal": True}, {"developer-mode": True, "developer-mode-x": True}, {"$or-array": [["$and", {"developer-mode": True}]]}, {"$not": {"developer-mode": True}}):
        yield w


def ROUND2():
    """Second round: the shape of the tuples and the nesting rules found in round 1 (tuple names, $optional, category, depth, number values of bool keys)."""
    for name in ("$or", "$and", "$optional", "$in", "$lt", "$gt", "$query", "$not", "$eq", "$ne", "$or-array", "$and-array", "$bogus", "signing-identifier", "entitlements", "launch-type", "is-init-proc", "cdhash", "ccat", "vers"):
        yield {"$or-array": [[name, S]]}; yield {"$or-array": [[name]]}
    yield {"$or-array": [["$optional", {}]]}; yield {"$or-array": [["$and", {}]]}; yield {"$or-array": [["$optional", {"no-such-key": True}]]}; yield {"$or-array": [["$and", {"no-such-key": True}]]}
    yield {"$or-array": [["$optional", {"$or": S}]]}; yield {"$or-array": [["$optional", {"$and": S}]]}; yield {"$or-array": [["$optional", {"$optional": S}]]}; yield {"$or-array": [["$optional", {"$or-array": []}]]}
    yield {"$or-array": [["$optional", {"$or-array": [["$and", S]]}]]}; yield {"$or-array": [["$and", {"$optional": S}]]}; yield {"$or-array": [["$or", {"$optional": {"no-such-key": 1}}]]}
    yield {"$or-array": [["$and", {"launch-type": 2}]]}; yield {"$or-array": [["$and", {"is-init-proc": True}]]}; yield {"$or-array": [["$and", {"platform": 1}]]}; yield {"$or-array": [["$and", {"entitlements": {}}]]}
    yield {"$or-array": [["$and", {"entitlements": {"$query": [[1, "a"]]}}]]}; yield {"$or-array": [["$and", {"signing-identifier": {"$in": ["a"]}, "validation-category": {"$lt": 3}}]]}
    yield {"$or-array": [["$and", {"signing-identifier": 5}]]}; yield {"$or-array": [["$and", {"cdhash": b"x"}]]}; yield {"$or-array": [["$and", {"validation-category": 1.5}]]}
    yield {"$or-array": [["$and", S], ["$and", S]]}; yield {"$or-array": [["$and", S]] * 5}; yield {"$or-array": [["$and", S]] * 40}
    yield {"$or-array": [["$and", {"$or-array": [["$or", {"$and-array": [["$and", {"$or": S}]]}]]}]]}; yield {"$or": {"$or": {"$or": {"$or-array": [["$and", S]]}}}}; yield {"$or": {"$or": {"$or": {"$or": {"$or-array": [["$and", S]]}}}}}
    yield {"$or": {"$or": {"$or": {"$or": {"$or-array": []}}}}}; yield {"$or": {"$or": {"$or": {"$or": {"$or-array": [["$optional", {"no-such-key": 1}]]}}}}}
    yield {"$and": {"$and": {"$and": {"$or-array": [["$and", S]]}}}}; yield {"$and": {"$and": {"$and": {"$and": {"$or-array": [["$and", S]]}}}}}
    yield {"$or-array": [["$and", {"$or": {"$or": {"$or": S}}}]]}; yield {"$or-array": [["$and", {"$or": {"$or": {"$or": {"$or": S}}}}]]}
    yield {"$or-array": [["$optional", {"$or-array": [["$optional", {"$or-array": [["$optional", {"$or-array": [["$optional", {"no-such-key": 1}]]}]]}]]}]]}
    yield {"$or-array": [["$and", {"$or-array": [["$and", {"$or-array": [["$and", {"$or-array": [["$and", {"$or-array": [["$and", S]]}]]}]]}]]}]]} if False else {"x-skip": 1}
    for k in ("$or-array", "$and-array"):
        for leaf in ("signing-identifier", "validation-category", "developer-mode", "cdhash"): yield {leaf: {k: []}}
        yield {"signing-identifier": {"$or": {"signing-identifier": "a"}}}; yield {"signing-identifier": {"$and": {"signing-identifier": "a"}}}; yield {"signing-identifier": {"$optional": {}}}
    for key in ("developer-mode", "is-init-proc", "apple-internal"):
        for v in (0, 1, 2, 3, -1, 255, 2**31, 2**63, 0.0, 0.5, 1.0, 2.0, -0.5, float("nan"), float("inf")): yield {key: v}


def ROUND3():
    """Third round: the dictionary value of `code-signing-flags` (Unknown Key for {"a": 1}), the depth rules once more with signing as launch constraint, and keys of other binaries."""
    for sub in ("$in", "$lt", "$gt", "$eq", "$or", "$and", "$optional", "hard", "kill", "runtime", "host", "adhoc", "library", "restrict", "debuggable", "get-task-allow", "platform-binary", "valid", "expires", "linker-signed", "force-hard", "force-kill", "force-library-validation",
                "library-validation", "require-lv", "installer", "flags", "mask", "value", "bits", "set", "clear", "all", "any", "none", "CS_HARD", "CS_KILL", "CS_RUNTIME", "cs-hard", "cs-kill", "cs-runtime", "signed", "adhoc-signed", "linker", "entitlements-validated", "dyld-platform"):
        for v in (True, 1, "x", [1], {}, [True]): yield {"code-signing-flags": {sub: v}}
    yield {"code-signing-flags": {}}; yield {"$optional": {"code-signing-flags": {"a": 1}}}; yield {"$or": {"code-signing-flags": {"a": 1}}}
    A = lambda inner: {"$or-array": [["$and", inner]]}
    d = S
    for n in range(1, 6):  # n nested $or-array / $and tuples, each also wrapped in one $or dict
        d = A(d); yield d; yield {"$or": d}; yield {"$or": {"$or": d}}
    d = S
    for n in range(1, 6): d = {"$or-array": [["$and", {"$and": d}]]}; yield d
    for n in range(1, 6):
        x = S
        for _ in range(n): x = {"$or-array": [["$optional", x]]}
        yield x
    yield {"$or-array": [["$and", S]], "$and-array": [["$and", S]], "$or": S}; yield {"$or-array": [["$or", S], ["$or", T], ["$or", {"team-identifier": "U"}]]}
    yield {"$or-array": [["$and"], ["$or"], ["$optional"], []]}; yield {"$or-array": [["$and", S], ["$and"]]}; yield {"$or-array": [[]] * 3}
    yield {"$and-array": [["$or", {"$or-array": [["$and", {"$or-array": [["$and", {"$or-array": [["$and", S]]}]]}]]}]]}


def ROUND4():
    """Fourth round: is the signing failure of four nested arrays a limit on DER depth or on the count of arrays? (entitlement query arguments nest freely; leaves with $in add depth without adding arrays)"""
    for n in (1, 2, 3, 4, 5, 6, 8, 12, 20, 40):
        a = "x"
        for _ in range(n): a = [a]
        yield {"entitlements": {"$query": [[1, a]]}}
        a = "x"
        for _ in range(n): a = {"k": a}
        yield {"entitlements": {"$query": [[1, a]]}}
    leaf = {"signing-identifier": {"$in": ["a"]}}
    for n in (1, 2, 3, 4):
        d = leaf
        for _ in range(n): d = {"$or-array": [["$and", d]]}
        yield d
        d = {"signing-identifier": {"$in": ["a"]}, "validation-category": {"$in": [1]}}
        for _ in range(n): d = {"$or-array": [["$and", d]]}
        yield d
    d = {"entitlements": {"$query": [[1, [[[["x"]]]]]]}}
    for n in (1, 2, 3, 4):
        yield d
        d = {"$or-array": [["$and", d]]}
    d = {"entitlements": {"$query": [[1, [[[[[[[["x"]]]]]]]]]]}}
    for n in (1, 2, 3): d = {"$or-array": [["$and", d]]}; yield d


def ROUND5():
    """Fifth round: what is left open in the earlier ones (sub-keys of code-signing-flags inside $optional, $optional as the operator of a key, data and string keys with $in)."""
    for v in ({"$optional": {"a": 1}}, {"$optional": {"$optional": {}}}, {"$optional": {"signing-identifier": "a"}}, {"$optional": {"$or": S}}, {"$optional": 1}, {"$optional": []}, {"$optional": {"a": {"b": 1}}}):
        yield {"code-signing-flags": v}; yield {"$or": {"code-signing-flags": v}}
    for k in ("signing-identifier", "validation-category", "cdhash", "developer-mode"):
        for v in ({"a": 1}, {"signing-identifier": "a"}, {"$or": S}, 1, []): yield {k: {"$optional": v}}
    yield {"info-plist-hash": {"$in": [b"x"]}}; yield {"info-plist-hash": {"$in": ["x"]}}; yield {"os-environment": {"$in": ["x", "y"]}}; yield {"os-environment": {"$in": [1]}}; yield {"info-plist-hash": b""}; yield {"cdhash": b""}
    yield {"platform-identifier": {"$in": [True]}}; yield {"$or-array": [["$and", {"code-signing-flags": {}}]]}; yield {"$or-array": [["$and", {"code-signing-flags": {"a": 1}}]]}
    yield {"$or-array": [["$and", {"info-plist-hash": b"x"}]]}; yield {"$or-array": [["$and", {"is-kernel-proc": True}]]}; yield {"$or-array": [["$and", {"team-identifier-for-current-process": True}]]}
    d = {"signing-identifier": "a"}
    for n in range(1, 7): d = {"$or" if n % 2 else "$and": d}; yield d  # depth 11 / 12 of the plist without arrays: {"$or": ...} chains are cut at 4 by the validator, so use query arguments
    q = "x"
    for n in range(0, 9):
        yield {"entitlements": {"$query": [[1, q]]}}; q = [q]
    q = {"a": "x"}
    for n in range(0, 7):
        yield {"$or-array": [["$and", {"entitlements": {"$query": [[1, q]]}}]]}; q = [q]


def ROUND6():
    """Sixth round: bool or int? Every key the validator knows beyond 3.INIX-300, with the values that tell the two types apart (2, -1, $lt, $gt, $in of a bool, of an int)."""
    for k in ("developer-mode", "platform-identifier", "in-tc-with-constraint-category", "sip-enabled", "is-kernel-proc", "platform-identifier-for-current-process", "team-identifier-for-current-process",
              "is-init-proc", "apple-internal", "validation-category", "launch-type", "platform"):
        for v in (2, -1, 0, {"$lt": 5}, {"$gt": 0}, {"$in": [True]}, {"$in": [1]}, {"$in": [2]}, {"$in": []}): yield {k: v}


with tempfile.TemporaryDirectory() as t:
    shutil.copy("/usr/bin/true", f"{t}/true"); p = f"{t}/c.plist"

    def ask(v):
        try: plistlib.dump(v, open(p, "wb"), fmt=plistlib.FMT_XML)
        except Exception as e: return [f"unwritable {e}"] * 3
        r = subprocess.run(["codesign", "--validate-constraint", p], capture_output=True, text=True); a = (r.stdout + r.stderr).strip()
        a = (re.search(r'Error: ([^"]*?)(?: UserInfo|")', a) or [None, a])[1] if a else "ok"
        out = [a]
        for opt in ("--launch-constraint-self", "--library-constraint"):
            r = subprocess.run(["codesign", "--force", "--sign", "-", "--enforce-constraint-validity", opt, p, f"{t}/true"], capture_output=True, text=True)
            out.append("ok" if r.returncode == 0 else (re.search(r'Error: ([^"]*?)(?: UserInfo|")', r.stderr) or [None, f"rc={r.returncode} " + r.stderr.strip()[:150]])[1])
        return out

    n = 0
    for v in [*ROUND1(), *ROUND2(), *ROUND3(), *ROUND4(), *ROUND5(), *ROUND6()]:
        l, sl, b = ask(v); n += 1; print(f"PROBE {show(v)} launch={l!r} self={sl!r} library={b!r}")
    # key names: strings near known keys in the dyld cache, where the validator's key table lives
    cands = set(); ANCHORS = (b"is-sip-protected\0", b"validation-category\0", b"launch-type\0")
    for f in glob.glob("/System/Volumes/Preboot/Cryptexes/OS/System/Library/dyld/dyld_shared_cache_arm64e*") + glob.glob("/System/Library/dyld/dyld_shared_cache_arm64e*"):
        if f.endswith((".map", ".atlas")): continue
        with open(f, "rb") as h, mmap.mmap(h.fileno(), 0, access=mmap.ACCESS_READ) as m:
            for a in ANCHORS:
                i, hits = m.find(a), 0
                while i >= 0 and hits < 8:
                    cands |= {x.decode() for x in m[max(0, i - 12000):i + 12000].split(b"\0") if 4 < len(x) < 60 and re.fullmatch(rb"[a-z][a-z0-9]*(-[a-z0-9]+)+", x)}; hits += 1; i = m.find(a, i + 1)
    print(f"CANDIDATES {len(cands)} {' '.join(sorted(cands))[:6000]}")
    for c in sorted(cands):
        l, sl, b = ask({c: True})
        if l.startswith("Unknown Key") and b.startswith("Unknown Key"): continue
        for v in (True, "x", 1, b"x", 1.5, [1], {"a": 1}):
            l, sl, b = ask({c: v}); print(f"KEY {c} {show(v)} launch={l!r} self={sl!r} library={b!r}")
