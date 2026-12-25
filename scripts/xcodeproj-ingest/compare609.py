#!/usr/bin/env python3
"""3.INIX-609: compare the signatures of a Linux build of examples/xcodeproj-multi with Xcode's (oracle609.sh `<tag>-signatures.txt`).

  compare609.py --xcode SIGNATURES.txt --linux PRODUCTS_DIR --rcodesign BIN --llvm-bin DIR [--xcent XCENT.txt --derived DD] [--out FILE.json]
  compare609.py --self-test

For every Mach-O file that both sides have (by path under the products folder) it compares what Apple's `codesign -dvvv` shows and what
rcodesign reads from the Linux file: the identifier, the CodeDirectory version, flags and size, the number of code and special slots, the
team, the number of internal requirements, the signature entitlements, and the `__TEXT,__entitlements` section (as a property list) and the
size of `__TEXT,__ents_der`. Paths only one side has are listed; a path of a product the Linux build did not make at all (another target of
the oracle's build) is marked not_built and does not count. With --xcent, every .xcent file Xcode wrote (oracle609.sh TAG-xcent.txt) must have
the same name and contents in the Linux derived-data folder --derived, and Linux must write no other. Exit 0 when every compared field is equal, 1 otherwise. The products are
ours (the fixture); nothing is run from them.
"""
import argparse, json, os, plistlib, re, subprocess, sys, tempfile

FIELDS = ("identifier", "cd_version", "flags", "cd_size", "code_slots", "special_slots", "team", "requirements", "entitlements", "section", "der_size")


def parse_xcode(text):
    """oracle609.sh capture: '## ./path' blocks with '# __entitlements', '# __ents_der', '# codesign -dvvv', '# signature entitlements'."""
    out = {}
    for block in re.split(r"(?m)^## ", text)[1:]:
        path, _, body = block.partition("\n"); parts = dict(re.findall(r"(?ms)^# ([^\n]+)\n(.*?)(?=^# |\Z)", body))
        d = {}
        cs = parts.get("codesign -dvvv", "")
        m = re.search(r"(?m)^Identifier=(.*)$", cs); d["identifier"] = m and m.group(1)
        m = re.search(r"CodeDirectory v=(\d+) size=(\d+) flags=(0x[0-9a-f]+)\(([^)]*)\) hashes=(\d+)\+(\d+)", cs)
        if m: d.update(cd_version=hex(int(m.group(1), 16)), cd_size=int(m.group(2)), flags=m.group(4).split(","), code_slots=int(m.group(5)), special_slots=int(m.group(6)))
        m = re.search(r"(?m)^TeamIdentifier=(.*)$", cs); d["team"] = None if not m or m.group(1) == "not set" else m.group(1)
        m = re.search(r"Internal requirements count=(\d+)", cs); d["requirements"] = m and int(m.group(1))
        ents = parts.get("signature entitlements", "").strip()
        d["entitlements"] = plistlib.loads(("<plist version=\"1.0\">" + ents + "</plist>").encode()) if ents else None
        sec = parts.get("__entitlements", "").strip()
        d["section"] = None if sec in ("", "none") else plistlib.loads(sec.encode())
        der = parts.get("__ents_der", "").strip(); m = re.match(r"(\d+) bytes", der); d["der_size"] = int(m.group(1)) if m else None
        out[path.strip().lstrip("./")] = d
    return out


def dump_section(llvm, f, name, tmp):
    o = os.path.join(tmp, "s");
    if os.path.exists(o): os.remove(o)
    r = subprocess.run([os.path.join(llvm, "llvm-objcopy"), "--dump-section", f"__TEXT,{name}={o}", f, os.path.join(tmp, "copy")], capture_output=True)
    return open(o, "rb").read() if r.returncode == 0 and os.path.exists(o) else None


def read_linux(rcodesign, llvm, f, tmp):
    info = subprocess.run([rcodesign, "print-signature-info", f], capture_output=True, text=True).stdout
    d = {}
    m = re.search(r"(?m)^\s+identifier: (.*)$", info); d["identifier"] = m and m.group(1).strip("'")
    m = re.search(r"(?m)^\s+version: '0x([0-9a-f]+)'", info); d["cd_version"] = m and hex(int(m.group(1), 16))
    m = re.search(r"(?m)^\s+flags: CodeSignatureFlags\(([^)]*)\)", info); d["flags"] = [x.strip().lower() for x in m.group(1).split("|")] if m else []
    m = re.search(r"(?ms)- slot: CodeDirectory \(0\)\n\s+magic: \S+\n\s+length: (\d+)", info); d["cd_size"] = m and int(m.group(1))
    m = re.search(r"(?m)^\s+code_digests_count: (\d+)", info); d["code_slots"] = m and int(m.group(1))
    d["special_slots"] = max([int(n) for n in re.findall(r"- '[^(]+\((\d+)\): ", info)] or [0])
    m = re.search(r"(?m)^\s+team_name: (.*)$", info); d["team"] = m.group(1).strip("'") if m else None
    m = re.search(r"(?ms)- slot: RequirementSet \(2\)\n\s+magic: \S+\n\s+length: (\d+)", info); d["requirements"] = 0 if m and int(m.group(1)) == 12 else (m and "non-empty")
    # rcodesign prints the plist as a YAML list of lines: "- <dict>", "- '  <key>k</key>'"
    ents, lines, on = None, [], False
    for l in info.splitlines():
        t = l.strip()
        if t == "entitlements_plist:": on = True; continue
        if on and t.startswith("- "): v = t[2:]; lines.append(v[1:-1].replace("''", "'") if v.startswith("'") and v.endswith("'") else v); continue
        if on: break
    if lines:
        try: ents = plistlib.loads("\n".join(lines).encode())
        except Exception: ents = "\n".join(lines)
    d["entitlements"] = ents if lines else None   # an empty <dict/> blob is not "none"
    s = dump_section(llvm, f, "__entitlements", tmp); d["section"] = plistlib.loads(s) if s else None
    s = dump_section(llvm, f, "__ents_der", tmp); d["der_size"] = len(s) if s else None
    return d


def is_macho(f):
    try: return open(f, "rb").read(4) in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
    except OSError: return False


def compare(xcode, linux_root, rcodesign, llvm):
    lin = {}
    with tempfile.TemporaryDirectory() as tmp:
        for dp, _, fs in os.walk(linux_root):
            if ".dSYM" in dp: continue
            for n in fs:
                f = os.path.join(dp, n); rel = os.path.relpath(f, linux_root)
                if rel in xcode and is_macho(f): lin[rel] = read_linux(rcodesign, llvm, f, tmp)
    rows = {}
    for rel in sorted(xcode):
        if rel not in lin: rows[rel] = {"only": "xcode", "not_built": not os.path.exists(os.path.join(linux_root, rel.split("/")[0]))}; continue
        diff = {k: {"xcode": xcode[rel].get(k), "linux": lin[rel].get(k)} for k in FIELDS if xcode[rel].get(k) != lin[rel].get(k)}
        rows[rel] = {"equal": not diff, "diff": diff}
    return rows


def compare_xcent(text, derived, linux_root):
    """oracle609.sh TAG-xcent.txt against the .xcent files of a Linux derived-data folder, by file name, for the products Linux built."""
    x = {}
    for b in re.split(r"(?m)^## ", text)[1:]:
        name = b.partition("\n")[0].strip().split("/")[-1]; body = b.partition("\n")[2].strip()
        x[name] = plistlib.loads(('<plist version="1.0">' + body + "</plist>").encode())
    lin = {}
    for dp, _, fs in os.walk(derived):
        for n in fs:
            if n.endswith(".xcent"): lin[n] = plistlib.load(open(os.path.join(dp, n), "rb"))
    built = set(os.listdir(linux_root))
    prod = lambda n: n[:-len("-Simulated.xcent")] if n.endswith("-Simulated.xcent") else n[:-len(".xcent")]
    x = {n: v for n, v in x.items() if prod(n) in built}
    diff = {n: {"xcode": x.get(n), "linux": lin.get(n)} for n in sorted(set(x) | set(lin)) if x.get(n) != lin.get(n)}
    return {"equal": not diff, "files": sorted(x), "diff": diff}


def self_test():
    t = """## ./A.app/A
# __entitlements
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict><key>application-identifier</key><string>FAKETEAMID.a</string></dict></plist>
# __ents_der
64 bytes sha256 00
# codesign -dvvv
Identifier=a
CodeDirectory v=20400 size=363 flags=0x2(adhoc) hashes=5+3 location=embedded
TeamIdentifier=not set
Internal requirements count=0 size=12
# signature entitlements
# designated requirement
# designated => cdhash H"00"

"""
    x = parse_xcode(t)["A.app/A"]
    assert x == {"identifier": "a", "cd_version": "0x20400", "cd_size": 363, "flags": ["adhoc"], "code_slots": 5, "special_slots": 3, "team": None,
                 "requirements": 0, "entitlements": None, "section": {"application-identifier": "FAKETEAMID.a"}, "der_size": 64}, x
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(f"{d}/P/A.app"); os.makedirs(f"{d}/D/x")
        plistlib.dump({"application-identifier": "FAKETEAMID.a"}, open(f"{d}/D/x/A.app-Simulated.xcent", "wb"))
        xt = "## ./x/A.app-Simulated.xcent\n<dict><key>application-identifier</key><string>FAKETEAMID.a</string></dict>\n\n## ./y/B.app-Simulated.xcent\n<dict/>\n"
        assert compare_xcent(xt, f"{d}/D", f"{d}/P")["equal"]          # B.app was not built here
        plistlib.dump({}, open(f"{d}/D/x/A.app.xcent", "wb"))
        assert not compare_xcent(xt, f"{d}/D", f"{d}/P")["equal"]      # an .xcent Xcode does not write
    print("compare609 self-test: Xcode capture parse and .xcent comparison ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test(); sys.exit(0)
    ap = argparse.ArgumentParser(); ap.add_argument("--xcode", required=True); ap.add_argument("--linux", required=True)
    ap.add_argument("--rcodesign", required=True); ap.add_argument("--llvm-bin", required=True); ap.add_argument("--out")
    ap.add_argument("--xcent", help="oracle609.sh TAG-xcent.txt"); ap.add_argument("--derived", help="the Linux derived-data folder that holds the .xcent files")
    a = ap.parse_args()
    rows = compare(parse_xcode(open(a.xcode).read()), a.linux, a.rcodesign, a.llvm_bin)
    res = {"equal": all(r.get("equal") or r.get("not_built") for r in rows.values()), "files": rows}
    if a.xcent:
        res["xcent"] = compare_xcent(open(a.xcent).read(), a.derived, a.linux); res["equal"] = res["equal"] and res["xcent"]["equal"]
    s = json.dumps(res, indent=1, sort_keys=True, default=str); print(s)
    if a.out: open(a.out, "w").write(s + "\n")
    sys.exit(0 if res["equal"] else 1)
