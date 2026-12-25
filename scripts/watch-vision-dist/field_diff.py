#!/usr/bin/env python3
"""10.INIX-576: name every field in which a Linux-signed bundle differs from Apple's codesign result (the INIX-268 vm_compare JSON), and refuse a difference no rule explains.

  field_diff.py JSON [--against apple_resign|apple_matched]      counts per bundle and per class; exit 1 when a field is unexplained
  field_diff.py --self-test

Linux signs with the real Dynacom identity (rcodesign, 4 KiB pages, entitlements, CMS); the runner has no identity, so Apple signs ad hoc (16 KiB pages). Classes:
  path      the temporary directory in `codesign -dvv` and verify output
  identity  what an identity adds or an ad hoc signature lacks: the adhoc bit of the CodeDirectory flags, the team identifier, the CMS blob, and the requirements/entitlements blobs and slot
            numbers that are present on one side only (with apple_matched, entitlements are kept, so only the CMS and requirement blobs remain)
  digest    the SHA-256 of a blob and the special-slot digests (requirements, resources, entitlements): each follows from blob content that is already listed under identity or page, or from the
            nested code's signature (Apple re-seals CodeResources over the nested watch app's different signature)
  layout    with equal page sizes: blob offsets/lengths/hash offsets and the signature size, which follow from the identity blobs (team in the CodeDirectory, CMS, requirements)
  page      the page size (4 KiB against 16 KiB, 3.INIX-398 and 10.INIX-564) and every number that follows from it: code slot count, hash offset, blob offsets and lengths, SuperBlob size,
            padding, LC_CODE_SIGNATURE and __LINKEDIT sizes
Nothing else may differ. A field that falls in no class makes the script exit 1.
"""
import json, re, sys

CLASSES = (
    ("path", re.compile(r"/(verify/output|(.*/)?codesign_display)$")),
    ("page", re.compile(r"/signature\[\d+\]/(lc_code_signature/size|linkedit/(filesize|vmsize)|size|superblob/(length|padding_after)|superblob/blobs\[\d+\]/(pageSize_log2|nCodeSlots|nSpecialSlots|hashOffset|offset|length|codeLimit))$")),
    ("digest", re.compile(r"/signature\[\d+\]/superblob/blobs\[\d+\]/(sha256|special/\d+)$")),
    ("identity", re.compile(r"/signature\[\d+\]/superblob/(count|blobs\[\d+\]/(flags|team|hex|magic|slot|cms_len))$")),
)
NOISE = re.compile(r"/(?:private/)?var/folders/\S+|/Users/[^/]+/\S+|tmp\.\w+")


def flat(x, p=""):
    if isinstance(x, dict):
        for k, v in x.items(): yield from flat(v, p + "/" + k)
    elif isinstance(x, list):
        for i, v in enumerate(x): yield from flat(v, p + f"[{i}]")
    else: yield p, x


def classify(path): return next((n for n, rx in CLASSES if rx.search(path)), None)


PAGE_SIZE = re.compile(r"/pageSize_log2$")


def diff(doc, against="apple_resign"):
    """{bundle: {"fields": n, "classes": {class: n}, "unexplained": [paths]}}"""
    out = {}
    for b, lin in doc["linux_signed"].items():
        L, A = dict(flat(lin)), dict(flat(doc[against].get(b, {})))
        fields = [p for p in L if p in A and NOISE.sub("<x>", str(L[p])) != NOISE.sub("<x>", str(A[p]))]
        cl = {}
        paged = any(PAGE_SIZE.search(p) for p in fields)   # 10.INIX-578: when both sides hash the code in the same page size, the sizes and offsets that still differ come from the identity blobs, not from paging
        def cls(p):
            c = classify(p)
            return ("layout" if c == "page" and not paged and not PAGE_SIZE.search(p) else c)
        for p in fields: cl[cls(p) or "unexplained"] = cl.get(cls(p) or "unexplained", 0) + 1
        out[b] = {"fields": len(fields), "classes": cl, "unexplained": [p for p in fields if not classify(p)]}
    return out


def self_test():
    sig = lambda ps, flags, team: {"macho": {"X": {"signature": [{"size": ps * 10, "superblob": {"count": 3, "blobs": [{"pageSize_log2": ps, "flags": flags, "team": team, "nCodeSlots": 100 // ps}]}}]}}, "verify": {"output": "/var/folders/a/T/tmp.AB/x"}}
    doc = {"linux_signed": {"b": sig(12, "0x0", "T")}, "apple_resign": {"b": {**sig(14, "0x2", None), "verify": {"output": "/Users/runner/z"}}}}
    r = diff(doc)["b"]; assert r["fields"] == 5 and r["classes"] == {"page": 3, "identity": 2} and not r["unexplained"], r
    doc["apple_resign"]["b"]["macho"]["X"]["extra"] = 1; doc["linux_signed"]["b"]["macho"]["X"]["extra"] = 2
    assert diff(doc)["b"]["unexplained"] == ["/macho/X/extra"]
    print("field_diff self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test(); sys.exit(0)
    if not a: sys.exit(__doc__)
    doc = json.load(open(a[0])); ag = a[a.index("--against") + 1] if "--against" in a else "apple_resign"; r = diff(doc, ag)
    for b, v in r.items(): print(f"{b}: {v['fields']} differing fields {v['classes']}" + (f"  UNEXPLAINED {v['unexplained']}" if v["unexplained"] else ""))
    sys.exit(1 if any(v["unexplained"] for v in r.values()) else 0)
