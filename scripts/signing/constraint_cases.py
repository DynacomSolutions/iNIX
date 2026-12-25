"""3.INIX-300: candidate launch and library constraint plists. The macOS VM run (vm_codesign_constraints.sh) signs a file with each one through Apple's codesign and records
accept or reject plus the DER bytes; the Linux side compares those with the stand-in (docs/research/inix-300-constraint-schema.md). Values are python objects for plistlib."""
H = b"\x01" * 20  # a cdhash is 20 bytes
CASES = {
    "signing-identifier": {"signing-identifier": "com.example.x"},
    "team-identifier": {"team-identifier": "TESTTEAM01"},
    "cdhash": {"cdhash": H},
    "validation-category": {"validation-category": 1},
    "launch-type": {"launch-type": 3},
    "is-init-proc": {"is-init-proc": True},
    "on-system-volume": {"on-system-volume": True},
    "on-authorized-authapfs-volume": {"on-authorized-authapfs-volume": True},
    "is-sip-protected": {"is-sip-protected": True},
    "apple-encryption-supported": {"apple-encryption-supported": True},
    "is-init-proc-false": {"is-init-proc": False},
    "two-keys": {"signing-identifier": "org.example.lab", "is-init-proc": True},
    "or": {"$or": {"signing-identifier": "a", "team-identifier": "T"}},
    "and": {"$and": {"signing-identifier": "a", "team-identifier": "T"}},
    "in": {"signing-identifier": {"$in": ["a", "b"]}},
    "in-team": {"team-identifier": {"$in": ["TEAM000001", "TEAM000002"]}},
    "not": {"$not": {"signing-identifier": "a"}},
    "optional": {"$optional": {"signing-identifier": "a"}},
    "or-array": {"$or": [{"signing-identifier": "a"}, {"team-identifier": "T"}]},
    "entitlement-bool": {"com.apple.security.cs.allow-jit": True},
    "entitlement-string": {"com.apple.developer.team-identifier": "T"},
    "entitlement-ent": {"$ent:com.apple.security.cs.allow-jit": True},
    "unknown-key": {"no-such-key": True},
    "unknown-dollar": {"$bogus": {"signing-identifier": "a"}},
    "string-for-bool": {"is-init-proc": "yes"},
    "string-for-int": {"validation-category": "1"},
    "int-for-string": {"signing-identifier": 5},
    "string-for-data": {"cdhash": "abcd"},
    "short-cdhash": {"cdhash": b"\x01\x02"},
    "float": {"validation-category": 1.5},
    "negative-int": {"validation-category": -1},
    "empty": {},
    "nested-in-key": {"signing-identifier": {"team-identifier": "T"}},
    "wrapper-ccat": {"ccat": 1, "comp": 1, "reqs": {"signing-identifier": "a"}, "vers": 1},
    "wrapper-reqs": {"reqs": {"signing-identifier": "a"}},
    "array-root": [{"signing-identifier": "a"}],
    "string-root": "signing-identifier",
    "date": {"signing-identifier": __import__("datetime").datetime(2020, 1, 1)},
}

# Key names that may be known to Apple, each probed as {key: "x"} through `codesign --validate-constraint` only (Launch category). Apple answers Unknown Key (not known),
# Unexpected type for key (known, not a string) or accepts it (a string key)
PROBE_KEYS = """apple-internal is-apple-internal platform-binary is-os-binary is-sip-protected is-init-proc on-system-volume on-authorized-authapfs-volume on-ssv on-cryptex
on-data-volume on-boot-volume signing-identifier team-identifier cdhash validation-category launch-type entitlements entitlement is-main-binary is-library platform
executable-path is-apple-signed embedded-entitlements has-entitlement platform-identifier developer-id is-app-store legacy-platform
$or $and $in $optional $not $query $lt $gt $le $ge $eq $ne $nin $exists $ent""".split()
PROBES = {"probe:" + k: {k: "x"} for k in PROBE_KEYS}
CASES.update({
    "or-one": {"$or": {"signing-identifier": "a"}},
    "or-empty": {"$or": {}},
    "and-empty": {"$and": {}},
    "or-in-and": {"$and": {"team-identifier": "T", "$or": {"signing-identifier": "a", "cdhash": H}}},
    "or-in-or": {"$or": {"$or": {"signing-identifier": "a"}}},
    "depth-4": {"$and": {"$or": {"$and": {"$or": {"signing-identifier": "a"}}}}},
    "in-string": {"signing-identifier": {"$in": "a"}},
    "in-empty": {"signing-identifier": {"$in": []}},
    "in-ints": {"validation-category": {"$in": [1, 2]}},
    "in-mixed": {"signing-identifier": {"$in": ["a", 1]}},
    "in-in-dict": {"signing-identifier": {"$in": {"a": "b"}}},
    "in-with-other": {"signing-identifier": {"$in": ["a"], "team-identifier": "T"}},
    "optional-unknown": {"$optional": {"no-such-key": True}},
    "optional-valid": {"$optional": {"signing-identifier": "a"}},
    "optional-beside": {"signing-identifier": "a", "$optional": {"no-such-key": True}},
    "optional-only-launch-key-library": {"$optional": {"is-init-proc": True}},
    "optional-nested-or": {"$or": {"signing-identifier": "a", "$optional": {"no-such-key": True}}},
    "optional-scalar": {"$optional": "x"},
    "empty-string": {"signing-identifier": ""},
    "vc-0": {"validation-category": 0}, "vc-2": {"validation-category": 2}, "vc-3": {"validation-category": 3}, "vc-255": {"validation-category": 255}, "vc-65536": {"validation-category": 65536},
    "vc-huge": {"validation-category": 2 ** 40},
    "lt-0": {"launch-type": 0}, "lt-1": {"launch-type": 1}, "lt-2": {"launch-type": 2}, "lt-4": {"launch-type": 4}, "lt-99": {"launch-type": 99},
    "cdhash-32": {"cdhash": b"\x02" * 32}, "cdhash-empty": {"cdhash": b""},
    "bool-as-int": {"validation-category": True},
    "int-as-bool": {"is-init-proc": 1},
    "data-as-string": {"signing-identifier": b"abc"},
    "int-key-bool": {"is-sip-protected": 0},
    "init-in-or": {"$or": {"is-init-proc": True, "signing-identifier": "a"}},
    "apple-internal": {"apple-internal": True}, "is-main-binary": {"is-main-binary": True}, "is-main-binary-false": {"is-main-binary": False}, "platform-1": {"platform": 1},
    "platform-bool": {"platform": True}, "platform-string": {"platform": "1"},
    "ent-bool": {"entitlements": {"com.apple.security.cs.allow-jit": True}}, "ent-string": {"entitlements": {"com.apple.x": "s"}}, "ent-int": {"entitlements": {"com.apple.x": 1}},
    "ent-in": {"entitlements": {"com.apple.x": {"$in": ["a", "b"]}}}, "ent-or": {"entitlements": {"$or": {"a": True, "b": True}}}, "ent-two": {"entitlements": {"a": True, "b": "x"}},
    "ent-empty": {"entitlements": {}}, "ent-lt": {"entitlements": {"a": {"$lt": 1}}}, "ent-query-str": {"entitlements": {"$query": "x"}},
    "ent-query-dict": {"entitlements": {"$query": {"a": True}}}, "ent-query-array": {"entitlements": {"$query": ["a"]}}, "ent-array": {"entitlements": ["a"]}, "ent-string-value": {"entitlements": "a"},
    "lt-vc": {"validation-category": {"$lt": 5}}, "gt-vc": {"validation-category": {"$gt": 1}}, "lt-type": {"launch-type": {"$lt": 2}}, "lt-string": {"signing-identifier": {"$lt": 1}},
    "in-bool": {"is-init-proc": {"$in": [True]}}, "in-data": {"cdhash": {"$in": [H]}}, "in-dicts": {"signing-identifier": {"$in": [{"a": 1}]}},
    "optional-bad-type": {"$optional": {"is-init-proc": "x"}}, "optional-optional": {"$optional": {"$optional": {"no-such-key": True}}}, "optional-empty": {"$optional": {}},
    "or-unknown": {"$or": {"no-such-key": True}}, "or-and-same-level": {"$or": {"signing-identifier": "a"}, "$and": {"team-identifier": "T"}},
    "depth-9": {"$and": {"$or": {"$and": {"$or": {"$and": {"$or": {"$and": {"$or": {"signing-identifier": "a"}}}}}}}}},
    "true-only": {"on-system-volume": True, "is-sip-protected": True, "on-authorized-authapfs-volume": True},
    "in-team-and-id": {"team-identifier": "T", "signing-identifier": {"$in": ["a", "b"]}},
})

# Validate-only probes of the entitlements query grammar and the nesting limit (second Apple run found "entitlements": {"$query": [...]} is the only non-empty form, and 5 nested operators too deep)
_q = lambda *a: {"entitlements": {"$query": list(a)}}
PROBES.update({
    "q:empty": _q(), "q:empty-array": _q([]), "q:empty-dict": _q({}), "q:int": _q(1), "q:bool": _q(True), "q:data": _q(b"x"), "q:string": _q("x"),
    "q:key": _q({"$key": "a"}), "q:select": _q({"$select": "a"}), "q:ent": _q({"$ent": "a"}), "q:plain": _q({"a": True}), "q:and": _q({"$and": []}), "q:match": _q({"$match": "a"}),
    "q:nested": _q(["a"]), "q:two-strings": _q("a", "b"), "q:string-bool": _q("a", True), "q:string-string": _q("a", "b"), "q:dict-bool": _q({"com.apple.x": True}),
    "q:op-key": _q({"op": "key", "value": "a"}), "q:op-int": _q({"op": 1}), "q:kv": _q({"key": "a"}), "q:value": _q({"value": True}),
    "q:ints": _q(1, 2), "q:any": _q({"$any": True}), "q:or": _q({"$or": []}), "q:in": _q({"$in": ["a"]}),
})
_d = {"signing-identifier": "a"}
for _n in range(1, 9): _d = {"$and" if _n % 2 else "$or": _d}; CASES[f"nest-{_n}"] = _d

# Third round: $in and comparison operators per key type, and the shape of a query tuple ($query takes an array of arrays; the third run showed a tuple of one string is "Unexpected Type")
CASES.update({
    "in-launch-type": {"launch-type": {"$in": [1, 2]}}, "in-platform": {"platform": {"$in": [1, 2]}}, "in-sip": {"is-sip-protected": {"$in": [True]}}, "in-internal": {"apple-internal": {"$in": [True]}},
    "ge-vc": {"validation-category": {"$ge": 1}}, "le-vc": {"validation-category": {"$le": 1}}, "eq-vc": {"validation-category": {"$eq": 1}}, "ne-vc": {"validation-category": {"$ne": 1}},
    "gt-lt-vc": {"validation-category": {"$gt": 0, "$lt": 5}}, "lt-str-vc": {"validation-category": {"$lt": "x"}}, "lt-float-vc": {"validation-category": {"$lt": 1.5}},
    "in-lt-vc": {"validation-category": {"$in": [1], "$lt": 2}}, "gt-platform": {"platform": {"$gt": 1}}, "lt-bool-key": {"is-init-proc": {"$lt": 1}}, "lt-team": {"team-identifier": {"$lt": 1}},
    "in-lt-cdhash": {"cdhash": {"$lt": 1}}, "in-team-ints": {"team-identifier": {"$in": [1]}}, "in-cdhash-strings": {"cdhash": {"$in": ["a"]}},
    "or-in-optional": {"$optional": {"$or": {"no-such-key": True}}}, "optional-in-or-in-optional": {"$or": {"$optional": {"signing-identifier": "a"}, "team-identifier": "T"}},
    "optional-lib-ok-key": {"$optional": {"team-identifier": "T"}}, "key-and-or": {"signing-identifier": "a", "$or": {"team-identifier": "T", "cdhash": H}},
})
_t = lambda *a: {"entitlements": {"$query": [list(a)]}}
PROBES.update({
    "t:empty": _t(), "t:dict": _t({}), "t:dict-key": _t({"a": True}), "t:str-bool": _t("a", True), "t:str-str": _t("a", "b"), "t:str-int": _t("a", 1), "t:bool": _t(True), "t:int": _t(1),
    "t:data": _t(b"x"), "t:list": _t([]), "t:list-str": _t(["a"]), "t:dollar-key": _t("$key", "a"), "t:str-op": _t("a", "$exists"), "t:str-eq": _t("a", "$eq", "b"), "t:dict-eq": _t("a", {"$eq": True}),
    "t:str-dict": _t("a", {}), "t:str-list": _t("a", []), "t:two-dicts": _t({"a": True}, {"b": True}), "t:key-value": _t({"key": "a", "value": True}), "t:str-in": _t("a", {"$in": ["x"]}),
})

# 3.INIX-393/394: entitlement query tuples are [opcode, argument] (opcode an int or bool; argument of any plist type) and the encoding of reals and data
import datetime as _dt
_e = lambda *t: {"entitlements": {"$query": [list(x) for x in t]}}
CASES.update({
    "qt-str": _e((0, "a")), "qt-int": _e((1, 5)), "qt-bool": _e((2, True)), "qt-data": _e((3, b"\x01\x02")), "qt-array": _e((4, ["a", 1])), "qt-dict": _e((5, {"a": 1})),
    "qt-real": _e((6, 2.7)), "qt-date": _e((7, _dt.datetime(2020, 1, 1))), "qt-neg": _e((-1, "a")), "qt-big": _e((2 ** 40, "a")), "qt-bool-op": _e((True, "a")), "qt-real-op": _e((1.5, "a")),
    "qt-two": _e((0, "a"), (1, "b")), "qt-three": _e((0, "a"), (1, "b"), (2, "c")), "qt-dup": _e((0, "a"), (0, "a")), "qt-nested-arg": _e((0, [[1, 2], {"k": [b"x", 1.5, True]}])),
    "qt-one": _e((0,)), "qt-three-elems": _e((0, "a", "b")), "qt-empty-tuple": _e(()), "qt-str-op": _e(("a", "b")), "qt-none-mixed": {"entitlements": {"$query": [[0, "a"], "x"]}},
    "qt-in-or": {"$or": {"signing-identifier": "a", "entitlements": {"$query": [[0, "a"]]}}}, "qt-in-optional": {"$optional": {"entitlements": {"$query": [[0, "a"]]}}},
    "qt-with-key": {"signing-identifier": "a", "entitlements": {"$query": [[0, "a"]]}}, "qt-two-queries": {"entitlements": {"$query": [[0, "a"]], "$other": []}},
    "qt-empty-arg-str": _e((0, "")), "qt-empty-arg-data": _e((0, b"")), "qt-empty-arg-array": _e((0, [])), "qt-empty-arg-dict": _e((0, {})),
    "real-2.7": {"validation-category": 2.7}, "real-neg": {"validation-category": -1.5}, "real-0.5": {"validation-category": 0.5}, "real-big": {"validation-category": 1e30}, "real-in": {"validation-category": {"$in": [1.5, 2.5]}},
    "real-gt": {"validation-category": {"$gt": 2.5}}, "real-launch-type": {"launch-type": 3.9}, "real-bool-key": {"is-init-proc": 0.5}, "real-nan": {"validation-category": float("nan")}, "real-inf": {"validation-category": float("inf")},
    "cdhash-in-two": {"cdhash": {"$in": [H, b"\x03" * 20]}}, "cdhash-long": {"cdhash": b"\x04" * 300},
})
CASES.update({
    "qt-str-one": _e(("a",)), "qt-str-three": _e(("a", "b", "c")), "qt-list-one": _e((["a"],)), "qt-dict-one": _e(({"a": 1},)), "qt-data-op": _e((b"x", "a")),
    "qt-dict-order": _e((0, {"b": 1, "a": {"d": 1, "c": 2}})), "qt-date-nested": _e((0, [_dt.datetime(2020, 1, 1)])),
    "real-neginf": {"validation-category": float("-inf")}, "int-max": {"validation-category": 2 ** 63 - 1}, "int-min": {"validation-category": -2 ** 63}, "int-u64": {"validation-category": 2 ** 63},
    "real-negzero": {"validation-category": -0.0}, "real-in-query-op": _e((-2.5, "a")),
})

# 3.INIX-404: developer-mode, the other bool, string and data keys of the validator, and $or-array / $and-array (Apple's own shapes: rmdinspect, SSFileCopyReceiver). The many probes of this row live in the oracle as `a404:N`.
S = {"signing-identifier": "com.apple.sysdiagnosed"}
CASES.update({
    "a404-developer-mode": {"developer-mode": True}, "a404-developer-mode-false": {"developer-mode": False}, "a404-developer-mode-one": {"developer-mode": 1}, "a404-developer-mode-two": {"developer-mode": 2},
    "a404-developer-mode-real": {"developer-mode": 1.5}, "a404-developer-mode-string": {"developer-mode": "yes"},
    "a404-sip-enabled": {"sip-enabled": True}, "a404-platform-identifier": {"platform-identifier": True}, "a404-in-tc": {"in-tc-with-constraint-category": True}, "a404-is-kernel-proc": {"is-kernel-proc": True},
    "a404-os-environment": {"os-environment": "x"}, "a404-info-plist-hash": {"info-plist-hash": H}, "a404-info-plist-hash-string": {"info-plist-hash": "x"},
    "a404-team-current": {"team-identifier-for-current-process": True}, "a404-platform-current": {"platform-identifier-for-current-process": True},
    "a404-code-signing-flags": {"code-signing-flags": {}}, "a404-code-signing-flags-key": {"code-signing-flags": {"a": 1}}, "a404-code-signing-flags-bool": {"code-signing-flags": True},
    "a404-or-array-empty": {"$or-array": []}, "a404-and-array-empty": {"$and-array": []},
    "a404-or-array-one": {"$or-array": [["$and", S]]}, "a404-or-array-two": {"$or-array": [["$and", {"apple-internal": True}], ["$and", {"validation-category": 1, **S}]]},
    "a404-and-array-or": {"$and-array": [["$or", {"on-system-volume": True, "on-authorized-authapfs-volume": True}], ["$and", S]]},
    "a404-rmdinspect": {"$or-array": [["$and", {"apple-internal": True}], ["$and", {"$or": {"on-authorized-authapfs-volume": True, "on-system-volume": True}, "launch-type": 2, **S, "validation-category": 1}]]},
    "a404-ssfilecopy": {"$or-array": [["$and", {"on-system-volume": True, "signing-identifier": {"$in": ["com.apple.screensharing.daemon", "com.apple.ScreenSharing"]}, "validation-category": 1}],
                                      ["$and", {"signing-identifier": "com.apple.RemoteDesktop", "team-identifier": "K36BKF7T3D", "validation-category": {"$in": [1, 4]}}]]},
    "a404-gputools": {"developer-mode": True, "validation-category": 1}, "a404-array-short": {"$or-array": [[], ["$and"], ["$or"], ["$optional"]]}, "a404-array-optional": {"$or-array": [["$optional", {"no-such-key": True}]]},
    "a404-array-nested": {"$or-array": [["$and", {"$and-array": [["$or", S]]}]]}, "a404-array-nested-three": {"$or-array": [["$and", {"$or-array": [["$and", {"$or-array": [["$and", S]]}]]}]]},
    "a404-array-nested-four": {"$or-array": [["$and", {"$or-array": [["$and", {"$or-array": [["$and", {"$or-array": [["$and", S]]}]]}]]}]]},
    "a404-array-with-key": {"$or-array": [["$and", S]], "team-identifier": "T"}, "a404-array-in-or": {"$or": {"$or-array": [["$and", S]], "apple-internal": True}},
    "a404-array-unknown-name": {"$or-array": [["$not", S]]}, "a404-array-key-name": {"$or-array": [["signing-identifier", "a"]]}, "a404-array-dict-element": {"$or-array": [{"$and": S}]}, "a404-array-too-long": {"$or-array": [["$and", S, S]]},
    "a404-array-empty-dict": {"$or-array": [["$and", {}]]}, "a404-array-launch-key": {"$or-array": [["$and", {"launch-type": 2}]]}, "a404-array-in-optional": {"$optional": {"$or-array": []}}, "a404-array-string": {"$or-array": "a"},
})
