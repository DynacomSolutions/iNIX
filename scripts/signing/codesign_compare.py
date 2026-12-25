#!/usr/bin/env python3 -I
"""Read the log of scripts/signing/vm_codesign.sh (Apple's codesign on the macOS VM, 8.INIX-253) and compare it with what the Linux suite expects.

  codesign_compare.py LOG        print a JSON summary; exit 1 if signed entitlements differ from the suite's expectation or the log has no usable blocks
  codesign_compare.py --self-test
Per bundle: the exit code of `codesign --verify --deep --strict --verbose=4`, and for every item whether `codesign -d --entitlements :-` equals suite.expected_ents. Per Apple-signed control:
how Apple seals nested bundles in CodeResources (`cdhash` entry per nested bundle, or `hash2` per file inside it), which settles the iOS-family seal-style question.
A failing verify is a finding, not an error: an identity bundle chains to a throwaway root, which Apple's codesign cannot be expected to trust.
"""
import json, plistlib, re, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import suite

SUFFIXES = suite.SUFFIXES


def blocks(text):
    """{step name: (output, exit code)} from the `== name ==` blocks, between the INIX-253 markers when present."""
    m = re.search(r"=====INIX-253-RESULTS-BEGIN=====(.*?)=====INIX-253-RESULTS-END=====", text, re.S); text = m.group(1) if m else text
    out = {}
    for name, body in re.findall(r"(?m)^== (.+?) ==\n(.*?)(?=^== |^##### |\Z)", text, re.S):
        e = re.search(r"(?m)^exit: (\d+)\s*$", body)
        if e: out[name] = (body[:e.start()], int(e.group(1)))
    return out


def seal_style(crtext):
    """{suffix: {"cdhash" | "file"}} for the nested bundles in a `plutil -p` print of CodeResources: `cdhash` when the files2 entry of the bundle itself carries a cdhash, `file` when its contents are sealed one by one."""
    keys = {}; cur = None; inside = False
    for ln in crtext.splitlines():
        if re.match(r'^  "files2" => \{', ln): inside = True; continue
        if inside and re.match(r"^  \}", ln): break
        if not inside: continue
        m = re.match(r'^    "(.+)" => ', ln)
        if m: cur = m.group(1); keys[cur] = set(); continue
        m = re.match(r'^      "(\w+)" => ', ln)
        if m and cur: keys[cur].add(m.group(1))
    out = {}
    for k, fields in keys.items():
        parts = k.split("/")
        for i, c in enumerate(parts):
            if c.endswith(SUFFIXES):
                out.setdefault(os.path.splitext(c)[1], set()).add("cdhash" if i == len(parts) - 1 and "cdhash" in fields else "file"); break
    return out


def summarise(text):
    b = blocks(text)
    if not b: raise SystemExit("REJECT: no codesign blocks in the log")
    res = {"bundles": {}, "apple_seal_style": {}, "mismatches": []}
    for name, (body, code) in b.items():
        m = re.match(r"(\w+)-(adhoc|identity) verify deep strict$", name)
        if m:
            res["bundles"][f"{m[1]}-{m[2]}"] = {"verify_exit": code, "verify_last": (body.strip().splitlines() or [""])[-1][-160:], "items": 0, "entitlements_match": 0}
        m = re.match(r"(\w+)-(adhoc|identity) item \[(.*)\] (\S+) entitlements$", name)
        if m:
            t, sg, rel, kind = m.groups(); r = res["bundles"].setdefault(f"{t}-{sg}", {"items": 0, "entitlements_match": 0}); r["items"] += 1
            x = re.search(r"<\?xml.*?</plist>", body, re.S); got = plistlib.loads(x.group(0).encode()) if x else None; want = suite.expected_ents(t, kind, sg)
            if got == want: r["entitlements_match"] += 1
            elif sg == "identity" and r.get("verify_exit"): res.setdefault("untrusted_unreadable", []).append(f"{t}-{sg} [{rel}]: Apple reports {got}")  # untrusted throwaway chain: Apple's codesign does not report the entitlements, a finding and not a mismatch
            else: res["mismatches"].append(f"{t}-{sg} [{rel}]: Apple reports {got}, suite expects {want}")
        m = re.match(r"(\w+)-unsigned apple root CodeResources$", name)
        if m: res["apple_seal_style"][m[1]] = {k: sorted(v) for k, v in seal_style(body).items()}
    return res


def self_test():
    ent = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<plist version=\"1.0\"><dict><key>com.apple.security.application-groups</key><array><string>group.org.example.lab</string></array></dict></plist>\n"
    log = f"""noise
=====INIX-253-RESULTS-BEGIN=====
##### BUNDLE ios-adhoc

== ios-adhoc verify deep strict ==
/x/IOSExt.app: valid on disk
/x/IOSExt.app: satisfies its Designated Requirement
exit: 0

== ios-adhoc item [PlugIns/A.appex] .appex entitlements ==
Executable=/x/A
{ent}exit: 0

== ios-adhoc item [Frameworks/Lab.framework] .framework entitlements ==
exit: 0

== ios-identity verify deep strict ==
/x/IOSExt.app: CSSMERR_TP_NOT_TRUSTED
exit: 3

== ios-unsigned apple root CodeResources ==
{{
  "files" => {{
  }}
  "files2" => {{
    "Frameworks/Lab.framework/Info.plist" => {{
      "hash2" => {{length = 32, bytes = 0x00}}
    }}
    "PlugIns/A.appex" => {{
      "cdhash" => {{length = 20, bytes = 0x00}}
      "requirement" => "cdhash H"00""
    }}
  }}
  "rules" => {{
  }}
}}
exit: 0
=====INIX-253-RESULTS-END=====
"""
    r = summarise(log)
    assert r["bundles"]["ios-adhoc"] == {"verify_exit": 0, "verify_last": "/x/IOSExt.app: satisfies its Designated Requirement", "items": 2, "entitlements_match": 2}, r
    assert r["bundles"]["ios-identity"]["verify_exit"] == 3 and r["bundles"]["ios-identity"]["verify_last"].endswith("NOT_TRUSTED"), r
    assert r["apple_seal_style"] == {"ios": {".appex": ["cdhash"], ".framework": ["file"]}}, r
    assert not r["mismatches"], r
    bad = summarise(log.replace("group.org.example.lab", "group.org.example.other")); assert len(bad["mismatches"]) == 1 and bad["bundles"]["ios-adhoc"]["entitlements_match"] == 1, bad
    try: summarise("no blocks here"); raise AssertionError("empty log accepted")
    except SystemExit as e: assert "no codesign blocks" in str(e)
    rp = os.path.join(suite.REPO, "docs/research/inix-253-codesign-verify.log")
    if os.path.exists(rp):
        r = summarise(open(rp).read()); assert not r["mismatches"] and r["bundles"] and r["apple_seal_style"], r
        assert all(b["verify_exit"] == 0 and b["entitlements_match"] == b["items"] for k, b in r["bundles"].items() if k.endswith("-adhoc")) and all(b["verify_exit"] != 0 for k, b in r["bundles"].items() if k.endswith("-identity")), r
        assert not re.search(r"\u2014|/home/|/Users/|/var/folders|dynacom\.dev", open(rp).read())
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif len(sys.argv) == 2:
        r = summarise(open(sys.argv[1]).read()); print(json.dumps(r, indent=1, sort_keys=True)); sys.exit(1 if r["mismatches"] else 0)
    else: sys.exit(__doc__)
