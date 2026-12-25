#!/usr/bin/env python3
"""10.INIX-591: static_inputs.py against every Gatekeeper and notary verdict Apple gave on a committed artefact. Offline, no Mac.

  oracle.py [--json OUT]       compare; exit 1 on any disagreement
  oracle.py --self-test        mutations of the committed notarised apps that no Mac judged, each against the rule it breaks

Verdict sources:
  1. 10.INIX-526: `spctl --assess --type execute` and `xcrun stapler validate` on the five Catalyst zips of examples/runtime-artefacts, on Xcode 26.0 and 27.0 and a repeat run
     (docs/research/artifacts/inix-526-check-*.txt). The zip hash in each log must equal the committed zip.
  2. Apple's notary service (10.INIX-526 submission, 2026-10-29): the zip and the stapled dmg it Accepted, committed as docs/research/artifacts/inix-591/ with the log summary
     notarise-results.json. The dmg must pass on its stapled ticket alone (no log given). The zip holds an app with no ticket: without the log it must refuse (Gatekeeper asks Apple
     online), with the log it must pass.
  3. 10.INIX-590, when its corpus is on the branch: `spctl --assess --type execute` per input on each Xcode (docs/research/signing-corpus/verdicts/*.json), inputs rebuilt by
     scripts/signing-corpus/inputs.py with their tree hash checked against inputs.json.

Agreement. spctl accepted (exit 0): the verdict must be pass. spctl rejected: fail, with Apple's reason in the classes the check names (CSSMERR_TP_NOT_TRUSTED is 'chain', "a sealed
resource is missing or invalid" is 'sealed-resource', and so on: APPLE_CLASS), or refuse with a reason. stapler validate worked: the stapled-ticket check passes; no ticket: it is absent.
A refusal is counted and printed, never silently turned into agreement with an acceptance: a refused accept is a disagreement.
"""
import argparse, hashlib, json, os, re, shutil, struct, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import static_inputs as S

LOGS = [os.path.join(REPO, "docs/research/artifacts", n) for n in ("inix-526-check-xcode26.txt", "inix-526-check-xcode27.txt", "inix-526-check-xcode26-repeat.txt")]
ARTEFACTS = os.path.join(REPO, "examples/runtime-artefacts")
NOTARY = os.path.join(REPO, "docs/research/artifacts/inix-591")
CORPUS = os.path.join(REPO, "docs/research/signing-corpus"); CORPUS_INPUTS = os.path.join(REPO, "scripts/signing-corpus")
# spctl's first line -> the classes static_inputs.py may name for it
APPLE_CLASS = [("CSSMERR_TP_NOT_TRUSTED", {"chain"}), ("a sealed resource is missing or invalid", {"sealed-resource"}),
               ("invalid resource directory", {"resource-dir", "no-resources"}), ("code has no resources but signature indicates", {"no-resources", "resource-dir"}),
               ("invalid Info.plist", {"info-plist"}), ("invalid signature (code or signature have been modified)", {"code"}), ("An internal error has occurred", {"code"}),
               ("rejected", {"adhoc", "chain", "unsigned", "notary", "ticket"})]


def apple_class(line):
    for k, c in APPLE_CLASS:
        if k in line: return k, c
    return line, None


def agree(rep, accepted, line):
    """(ok, note) for one Apple spctl verdict."""
    v = rep.verdict
    if accepted: return (v == "pass", "accepted" if v == "pass" else f"Apple accepted, Linux says {v}: {rep.json()['reasons'][:2]}")
    if v == "pass": return False, f"Apple rejected ({line}), Linux says pass"
    if v == "refuse": return True, "refused: " + "; ".join(rep.json()["reasons"][:1])
    k, want = apple_class(line)
    if want is None: return False, f"no class known for Apple's reason {line!r}"
    return (bool(want & set(rep.classes)), f"{k} -> {sorted(set(rep.classes))}")


def parse_logs():
    """[(log, artefact, zip sha256, spctl first line, stapler worked)] from the INIX-526 vm_check logs."""
    out = []
    for log in LOGS:
        cur = None; lines = open(log).read().splitlines()
        for i, l in enumerate(lines):
            m = re.match(r"=== INIX-526 APP (\S+)", l)
            if m: cur = {"log": os.path.basename(log), "name": m.group(1), "sha": lines[i + 1].split()[0]}; out.append(cur)
            elif cur and l == "--- spctl --assess --type execute": cur["spctl"] = lines[i + 1].split(": ", 1)[-1]
            elif cur and l == "--- stapler validate": cur["stapled"] = any("The validate action worked" in x for x in lines[i + 1:i + 4])
    return out


def sha_file(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()


def run_526(rows):
    res = []
    for e in parse_logs():
        z = os.path.join(ARTEFACTS, e["name"] + ".zip")
        if sha_file(z) != e["sha"]: res.append({"source": e["log"], "input": e["name"], "ok": False, "note": "committed zip differs from the one the Mac judged"}); continue
        r = S.check(z); acc = e["spctl"] == "accepted"; ok, note = agree(r, acc, e["spctl"])
        st = [c for c in r.checks if c["check"] == "stapled-ticket"]
        if e["stapled"] != bool(st and all(c["status"] == "pass" for c in st)): ok, note = False, note + f"; stapler validate {'worked' if e['stapled'] else 'found no ticket'}, Linux ticket check {st}"
        res.append({"source": e["log"], "input": e["name"], "apple": e["spctl"] + (", stapled" if e["stapled"] else ""), "linux": r.verdict, "ok": ok, "note": note})
    rows += res


def run_notary(rows):
    res = os.path.join(NOTARY, "notarise-results.json"); logs = {a["file"]: a for a in json.load(open(res))["artifacts"]}
    for name, sub in (("CatalystLab-notarised.dmg", "CatalystLab.dmg"), ("CatalystLab-notarised-unstapled.zip", "CatalystLab.zip")):
        p = os.path.join(NOTARY, name); a = logs[sub]; apple = f"notary {a['status']}"
        if sha_file(p) != a["sha256"]: rows.append({"source": "notary", "input": name, "ok": False, "note": "committed file differs from the notarised one"}); continue
        r = S.check(p); want = "pass" if name.endswith(".dmg") else "refuse"
        rows.append({"source": "notary (no log given)", "input": name, "apple": apple, "linux": r.verdict, "ok": a["status"] == "Accepted" and r.verdict == want, "note": f"expected {want}: " + ("; ".join(r.json()["reasons"][:1]) or "stapled ticket")})
        r = S.check(p, res)
        rows.append({"source": "notary (log given)", "input": name, "apple": apple, "linux": r.verdict, "ok": a["status"] == "Accepted" and r.verdict == "pass", "note": "; ".join(r.json()["reasons"][:1]) or "accepted"})


def run_590(rows):
    """Corpus verdicts, when the 10.INIX-590 corpus is present. Returns False when it is not."""
    vd = os.path.join(CORPUS, "verdicts")
    if not (os.path.isdir(vd) and os.path.isfile(os.path.join(CORPUS_INPUTS, "inputs.py"))): return False
    sys.path.insert(0, CORPUS_INPUTS); import inputs
    want = json.load(open(os.path.join(CORPUS, "inputs.json")))["inputs"]; frozen = {f: json.load(open(os.path.join(vd, f)))["verdicts"] for f in sorted(os.listdir(vd)) if f.endswith(".json")}
    t = tempfile.mkdtemp(prefix="inix591-corpus-")
    try:
        built = inputs.build(t)
        for i, (app, h, _note) in sorted(built.items()):
            if want.get(i, {}).get("tree_sha256") != h: rows.append({"source": "590", "input": i, "ok": False, "note": "tree hash differs from inputs.json"}); continue
            r = S.check(app)
            for f, v in frozen.items():
                if i not in v: continue
                sp = v[i]["spctl"]; line = (sp["lines"] or ["?"])[0].split(": ", 1)[-1]; ok, note = agree(r, sp["exit"] == 0, line)
                rows.append({"source": f, "input": i, "apple": f"exit {sp['exit']}: {line}", "linux": r.verdict, "ok": ok, "note": note})
    finally: shutil.rmtree(t, ignore_errors=True)
    return True


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--json"); ap.add_argument("--self-test", action="store_true"); a = ap.parse_args()
    if a.self_test: return self_test()
    rows = []; run_526(rows); run_notary(rows); corpus = run_590(rows)
    for r in rows: print(f"{'ok  ' if r['ok'] else 'DIFF'} {r['source']:<38} {r['input']:<58} apple={r.get('apple', '?')[:60]:<60} linux={r.get('linux', '?'):<7} {r['note'][:140]}")
    n = {"agree": sum(r["ok"] and r.get("linux") != "refuse" for r in rows), "refused": sum(r["ok"] and r.get("linux") == "refuse" for r in rows), "disagree": sum(not r["ok"] for r in rows)}
    print(f"gatekeeper static inputs: {n['agree']} agree, {n['refused']} refused with a reason, {n['disagree']} disagree, over {len(rows)} Apple verdicts" + ("" if corpus else " (10.INIX-590 corpus not on this branch)"))
    if a.json: json.dump({"summary": n, "corpus_590": corpus, "rows": rows}, open(a.json, "w"), indent=1)
    sys.exit(1 if n["disagree"] else 0)


# ---- self-test: one rule per mutation, on the committed notarised app

def unzip(z, d):
    S.extract_zip(z, d); return os.path.join(d, "IOSLab.app")


def flip(path, at):
    b = bytearray(open(path, "rb").read()); b[at] ^= 1; open(path, "wb").write(bytes(b))


def cms_range(exe):
    """(start, end) in the file of slice 0's CMS blob, and the offset of its timestamp token."""
    d = open(exe, "rb").read(); off = S.adhoc.slices(exe)[0][0]; sl = d[off:]
    sb = S.adhoc.macho_signature(sl)[1]; so = sl.index(sb) + off
    for i in range(struct.unpack_from(">I", sb, 8)[0]):
        t, o = struct.unpack_from(">2I", sb, 12 + 8 * i)
        if t == 0x10000: n = struct.unpack_from(">I", sb, o + 4)[0]; c = d[so + o + 8:so + o + n]; return so + o + 8, so + o + n, so + o + 8 + c.index(S.parse_cms(c)["token"])
    raise AssertionError("no CMS")


def self_test():
    base = os.path.join(ARTEFACTS, "CatalystLab-maccatalyst-devid-notarised.zip"); other = os.path.join(ARTEFACTS, "CatalystLab-maccatalyst-devid-notarised-min26.zip")
    t = tempfile.mkdtemp(prefix="inix591-self-"); n = 0
    def expect(name, app, verdict, cls=None, check=None, results=None):
        nonlocal n
        r = S.check(app, results) if results is None or not app.endswith(".app") else S.check(app, results)
        assert r.verdict == verdict, (name, r.verdict, r.json()["reasons"])
        if cls: assert cls in r.classes, (name, r.classes)
        if check: assert any(c["check"] == check and c["status"] == verdict for c in r.checks), (name, r.checks)
        n += 1; print(f"  {name}: {verdict}" + (f" ({cls})" if cls else ""))
    try:
        expect("committed notarised app", base, "pass")
        a = unzip(base, t + "/a"); os.remove(a + "/Contents/CodeResources"); expect("ticket removed, no notary log", a, "refuse", check="notarisation")
        a = unzip(base, t + "/b"); flip(a + "/Contents/CodeResources", 1600); expect("ticket body bit flipped", a, "fail", "ticket")
        a = unzip(base, t + "/c"); b = unzip(other, t + "/c2"); shutil.copy(b + "/Contents/CodeResources", a + "/Contents/CodeResources"); expect("ticket of another notarisation", a, "fail", "ticket")
        a = unzip(base, t + "/d"); s, e, tok = cms_range(a + "/Contents/MacOS/IOSLab"); flip(a + "/Contents/MacOS/IOSLab", e - 3)
        expect("CMS bit flipped (timestamp token signature)", a, "fail", check="secure-timestamp")
        a = unzip(base, t + "/e"); s, e, tok = cms_range(a + "/Contents/MacOS/IOSLab"); flip(a + "/Contents/MacOS/IOSLab", tok - 40)
        expect("CMS bit flipped (signer's signature)", a, "fail")
        a = unzip(base, t + "/f"); os.symlink("/etc/hosts", a + "/Contents/Resources/hosts"); expect("symlink out of the bundle", a, "fail", "structure")
        a = unzip(base, t + "/g"); exe = a + "/Contents/MacOS/IOSLab"; d = open(exe, "rb").read(); off = S.adhoc.slices(exe)[0][0]
        sb = S.adhoc.macho_signature(d[off:])[1]; cdo = off + d[off:].index(sb) + struct.unpack_from(">I", sb, 16)[0]
        b2 = bytearray(d); struct.pack_into(">I", b2, cdo + 12, struct.unpack_from(">I", b2, cdo + 12)[0] & ~S.RUNTIME); open(exe, "wb").write(bytes(b2))
        expect("hardened runtime flag cleared", a, "fail", "hardened-runtime")
        a = unzip(base, t + "/p"); flip(a + "/Contents/MacOS/IOSLab", 0x80); expect("fat header padding bit flipped (Apple: internal error, 10.INIX-590)", a, "fail", "code", "fat-file")
        a = unzip(base, t + "/h"); os.chmod(a + "/Contents/MacOS/IOSLab", 0o644); expect("executable bit dropped", a, "fail", "structure")
        a = unzip(base, t + "/i"); os.remove(a + "/Contents/CodeResources")
        z = t + "/i.zip"; shutil.make_archive(t + "/i", "zip", t + "/i"); res = t + "/res.json"
        json.dump({"artifacts": [{"sha256": sha_file(z), "status": "Accepted", "issues": [], "summary": "Ready for distribution"}]}, open(res, "w")); expect("no ticket, notary log Accepted for these bytes", z, "pass", results=res)
        json.dump({"artifacts": [{"sha256": sha_file(z), "status": "Invalid", "issues": [{"severity": "error"}]}]}, open(res, "w")); expect("no ticket, notary log Invalid for these bytes", z, "fail", "notary", results=res)
        expect("ad hoc Catalyst app", os.path.join(ARTEFACTS, "CatalystLab-maccatalyst-adhoc.zip"), "fail", "adhoc")
        expect("linker-signed macOS app", os.path.join(ARTEFACTS, "MacLab-macos-universal.zip"), "fail", "adhoc")
        rows = []; run_526(rows); assert len(rows) == 15 and all(r["ok"] for r in rows), [r for r in rows if not r["ok"]]; n += 1; print("  INIX-526 logs: 15 of 15 agree")
        rows = []; run_notary(rows); assert len(rows) == 4 and all(r["ok"] for r in rows), rows; n += 1; print("  notary: dmg passes on its ticket, unstapled zip refuses without the log and passes with it")
        dm = os.path.join(NOTARY, "CatalystLab-notarised.dmg"); d = open(dm, "rb").read(); off, size = struct.unpack_from(">QQ", d[-512:], 0x128)
        x = t + "/x.dmg"; open(x, "wb").write(d); flip(x, 4096); expect("dmg data bit flipped", x, "fail", "code")
        x = t + "/y.dmg"; open(x, "wb").write(d); flip(x, off + size - 30); expect("dmg ticket signature bit flipped", x, "fail", "ticket")
        x = t + "/z.dmg"; open(x, "wb").write(d); flip(x, len(d) - 512 + 0x30); expect("dmg koly trailer bit flipped", x, "fail", "code")
        expect("unsigned dmg (8.INIX-207 pure HFS+)", os.path.join(REPO, "docs/research/artifacts/inix-207/pure.dmg"), "fail", "unsigned")
        apps = S.dmg_read.extract_apps(os.path.join(REPO, "docs/research/artifacts/inix-207/pure.dmg"), t + "/hello")
        assert [os.path.basename(p) for p in apps] == ["Hello.app"] and os.path.getsize(apps[0] + "/Contents/MacOS/Hello") > 0 and not os.access(apps[0] + "/Contents/MacOS/Hello", os.X_OK), apps; n += 1  # 8.INIX-207 wrote it with hfsplus addall, which stores 0644: the mode is read, not assumed
        assert apple_class("x: CSSMERR_TP_NOT_TRUSTED")[1] == {"chain"} and apple_class("weird")[1] is None; n += 1
        for bad in (b"", b"s8ch" + bytes(12), b"s8ch" + struct.pack("<3I", 2, 1, 1) + bytes(8)):
            try: S.read_ticket(bad); raise AssertionError("read_ticket accepted garbage")
            except ValueError: pass
        n += 1
    finally: shutil.rmtree(t, ignore_errors=True)
    print(f"self-test gatekeeper static inputs: {n} cases pass")


if __name__ == "__main__": main()
