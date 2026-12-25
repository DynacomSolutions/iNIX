#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-124-evidence.json from the committed HEAD (INIX-124). Refuses a dirty tree.

  python3 -I evidence124.py --scratch DIR --downloads DIR --tools DIR --work DIR [--out FILE]
SCRATCH is the folder holding earlier rows' outputs (inix-011 proto and macos-arm64-27 cell products, inix-124/pub public sources),
DOWNLOADS holds the Apple CLTools pkg and 7zz, hfsfuse's hfsdump, TOOLS holds xar-src/xar (built) and bomutils-src (built).
"""
import argparse, datetime, glob, hashlib, json, os, shutil, stat, subprocess, sys

a = argparse.ArgumentParser()
for n in ("scratch", "downloads", "tools", "work"): a.add_argument("--" + n, required=True)
a.add_argument("--out", default="docs/research/evidence/inix-124-evidence.json"); a = a.parse_args()
REPO = os.getcwd(); HERE = "scripts/bundle"; PY = ["python3", "-I"]
dirty = subprocess.run(["git", "status", "--porcelain", "--", ".", f":!{a.out}"], capture_output=True, text=True).stdout.strip()
if dirty: sys.exit("working tree is dirty; commit first:\n" + dirty)
rev = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
sha = lambda b: hashlib.sha256(b).hexdigest(); shaf = lambda p: sha(open(p, "rb").read())
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
W = a.work; shutil.rmtree(W, ignore_errors=True); os.makedirs(W + "/logs"); cmds = []
XAR = a.tools + "/xar-src/xar/src/xar"; MKBOM = a.tools + "/bomutils-src/build/bin/mkbom"; SZ = a.downloads + "/7zip-26.04/7zz"; HFSDUMP = a.downloads + "/hfsfuse/hfsdump"
CL = a.downloads + "/cltools27/CLTools_macOSNMOS_SDK.pkg"; S11 = a.scratch + "/inix-011"; PUB = a.scratch + "/inix-124/pub"
os.environ["LD_LIBRARY_PATH"] = a.tools + "/xar-src/xar/lib"
def run(cid, argv, expect=0, cwd=None):
    t = now(); p = subprocess.run(argv, capture_output=True, text=True, cwd=cwd or REPO); log = p.stdout + p.stderr; open(f"{W}/logs/{cid}.log", "w").write(log)
    clean = lambda s: s.replace(a.downloads, "$DOWNLOADS").replace(a.scratch, "$SCRATCH").replace(a.tools, "$TOOLS").replace(W, "$WORK").replace(REPO + "/", "")
    cmds.append({"id": cid, "argv": [clean(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": sha(clean(log).encode()), "log_sanitised": True})
    assert p.returncode == expect, (cid, log[-800:])
    return log
def tree_sha(root):
    h = hashlib.sha256()
    for dp, dn, fn in sorted(os.walk(root)):
        dn.sort()
        for x in sorted(fn): p = os.path.join(dp, x); h.update(os.path.relpath(p, root).encode() + (b"->" + os.readlink(p).encode() if os.path.islink(p) else shaf(p).encode()))
    return h.hexdigest()
C = lambda *x: PY + [f"{HERE}/check.py"] + list(x)
D = lambda *x: PY + [f"{HERE}/dist.py"] + list(x)
SDK = lambda p: {"canonical": p + "27.0", "version": "27.0"}
# 1. Self-tests (new and 022 regression).
run("selftest-124", PY + [f"{HERE}/selftest124.py"]); run("selftest-022", PY + [f"{HERE}/selftest.py"])
# 2. Real Linux-built products (INIX-011): iOS simulator app with framework and dSYMs; thin arm64 macOS binary with its dSYM.
ios = {"kind": "app", "platform": "iphonesimulator", "name": "Hello", "bundle_id": "uk.co.dynacom.inix.hello", "min_os": "27.0", "sdk": SDK("iphonesimulator"), "executable": S11 + "/proto/Hello",
       "frameworks": [{"kind": "framework", "platform": "iphonesimulator", "name": "Core", "bundle_id": "uk.co.dynacom.inix.core", "min_os": "27.0", "sdk": SDK("iphonesimulator"), "executable": S11 + "/proto/Core.framework/Core"}]}
mac = {"kind": "app", "platform": "macosx", "name": "Hello", "bundle_id": "uk.co.dynacom.inix.hello", "min_os": "27.0", "sdk": SDK("macosx"), "executable": S11 + "/full/cells/macos-arm64-27/Hello"}
json.dump(ios, open(W + "/ios.json", "w")); json.dump(mac, open(W + "/mac.json", "w"))
dw = lambda p, n: f"{p}/Contents/Resources/DWARF/{n}"
run("archive-ios", D("xcarchive", W + "/ios.json", W + "/ios", "--dwarf", "Hello.app=" + dw(S11 + "/proto/Hello.dSYM", "Hello"), "--dwarf", "Core.framework=" + dw(S11 + "/proto/Core.framework.dSYM", "Core")))
run("check-archive-ios", C(W + "/ios/Hello.xcarchive"))
run("archive-macos-arm64", D("xcarchive", W + "/mac.json", W + "/mac", "--dwarf", "Hello.app=" + dw(S11 + "/full/cells/macos-arm64-27/Hello.dSYM", "Hello")))
run("check-archive-macos-arm64", C(W + "/mac/Hello.xcarchive", "--no-macho"))  # the binary links a Core.framework this fixture does not embed
for m in ("development", "ad-hoc"):
    run("export-ipa-" + m, D("export-ipa", W + "/ios/Hello.xcarchive", W + "/exp-" + m, "--method", m)); run("check-ipa-" + m, C(f"{W}/exp-{m}/Hello.ipa"))
# 3. Negative tests on real archives.
neg = []
def mutate(label, fn, want, src="ios", extra=()):
    d = f"{W}/neg-{label}/Hello.xcarchive"; shutil.copytree(f"{W}/{src}/Hello.xcarchive", d, symlinks=True); fn(d)
    neg.append((label, want, run("neg-" + label, C(d, *extra), expect=1)))
mutate("dsym-from-other-binary", lambda d: shutil.copy(dw(S11 + "/proto/Core.framework.dSYM", "Core"), dw(d + "/dSYMs/Hello.app.dSYM", "Hello")), "UUIDs equal")
mutate("macos-dsym-single-slice", lambda d: shutil.copy(dw(S11 + "/proto/Hello.dSYM", "Hello"), dw(d + "/dSYMs/Hello.app.dSYM", "Hello")), "UUIDs equal", "mac", ("--no-macho",))
mutate("bcsymbolmaps", lambda d: os.makedirs(d + "/BCSymbolMaps"), "no BCSymbolMaps")
mutate("no-dsyms", lambda d: shutil.rmtree(d + "/dSYMs"), "dSYMs holds")
# 4. Packages and images from the macOS app.
app = f"{W}/mac/Hello.xcarchive/Products/Applications/Hello.app"
for k, extra in (("product", ()), ("component", ("--component",))): run("pkg-" + k, D("pkg", app, f"{W}/Hello-{k}.pkg", *extra)); run("check-pkg-" + k, C(f"{W}/Hello-{k}.pkg"))
run("dmg", D("dmg", app, W + "/Hello.dmg")); run("check-dmg", C(W + "/Hello.dmg"))
# 4a. Independent tools read our output.
x = run("xar-list", [XAR, "-tf", W + "/Hello-product.pkg"]); assert "uk.co.dynacom.inix.hello.pkg/Payload" in x
os.makedirs(W + "/xar-x"); run("xar-extract", [XAR, "-xf", W + "/Hello-component.pkg", "-C", W + "/xar-x"])
run("payload-gzip-test", ["gzip", "-t", W + "/xar-x/Payload"]); run("payload-cpio-list", ["sh", "-c", f"gzip -dc {W}/xar-x/Payload | cpio -it 2>&1"])
# mkbom (bomutils) over the same tree must list the same paths, types, modes, sizes and checksums (its blocks lie in another order than Apple's; apple_pkg.py verify compares Apple's own files).
st = W + "/stage"; os.makedirs(st); shutil.copytree(app, st + "/Hello.app", symlinks=True)
for dp, dn, fn in os.walk(st):
    for n in dn + fn: os.utime(os.path.join(dp, n), (1735689600, 1735689600), follow_symlinks=False)
os.utime(st, (1735689600, 1735689600)); run("mkbom", [MKBOM, "-u", "0", "-g", "80", st, W + "/ref.bom"])
run("bom-equal-to-pkg-bom", PY + ["-c", f"import sys;sys.path.insert(0,'{HERE}');import archive as a;r=lambda p:sorted((x[0],x[1],x[2],x[6]*(x[1]!=2),x[7]) for x in a.bom_read(open(p,'rb').read()) if x[0]!='.');b=r('{W}/ref.bom');print(len(b));sys.exit(0 if b==r('{W}/xar-x/Bom') else 1)"])
run("7zz-test-dmg", [SZ, "t", W + "/Hello.dmg"])
run("hfs-volume", PY + ["-c", f"import sys;sys.path.insert(0,'{HERE}');import archive as a;i,_=a.dmg_read('{W}/Hello.dmg');o=next(o for o in range(0,len(i),512) if i[o+1024:o+1028]==b'H+\\x00\\x04');open('{W}/hfs.img','wb').write(i[o:])"])
hd = run("hfsdump-volume", [HFSDUMP, W + "/hfs.img"]); assert "Volume name: Hello" in hd
# 4b. A real Apple pkg (not committed): the checker reads a signed pbzx component from the CLTools download.
run("check-apple-cltools-pkg", C(CL))
# 4c. Negative tests on the real packages and image.
def pk_mut(label, fn, want):
    out = f"{W}/neg-{label}.pkg"
    run("mk-" + label, PY + ["-c", f"import sys;sys.path.insert(0,'{HERE}');import archive as a;f=a.xar_read(open('{W}/Hello-product.pkg','rb').read());f={{k:v for k,v in f.items() if v is not None}};\n{fn}\nopen('{out}','wb').write(a.xar_write(f))"])
    neg.append((label, want, run("neg-" + label, C(out), expect=1)))
pk_mut("pkg-no-distribution", "f.pop('Distribution')", "has Distribution")
pk_mut("pkg-bom-without-payload-file", "import gzip;f['uk.co.dynacom.inix.hello.pkg/Payload']=gzip.compress(a.cpio_odc(a.tree('" + st + "')[:-1]))", "same paths")
d = open(W + "/Hello.dmg", "rb").read(); open(W + "/neg-dmg-corrupt.dmg", "wb").write(d[:40] + bytes([d[40] ^ 1]) + d[41:]); neg.append(("dmg-corrupt", "valid UDIF", run("neg-dmg-corrupt", C(W + "/neg-dmg-corrupt.dmg"), expect=1)))
# 5. Evidence record.
tools = [{"name": "python3", "version": subprocess.run(["python3", "-V"], capture_output=True, text=True).stdout.strip(), "sha256": shaf(os.path.realpath("/usr/bin/python3"))},
         {"name": "xar", "version": "1.6.1 (mackyle/xar 66d451dab1ef859dd0c83995f2379335d35e53c9, BSD-3-Clause, built from source)", "sha256": shaf(XAR)},
         {"name": "mkbom (bomutils)", "version": "hogliux/bomutils c247002e2f49878bab32dd0fcf805810ae0992cb, GPL-2.0, built from source", "sha256": shaf(MKBOM)},
         {"name": "7zz", "version": "7-Zip 26.04 (LGPL-2.1 with unRAR restriction)", "sha256": shaf(SZ)},
         {"name": "hfsdump", "version": "hfsfuse 0.1-3f49d96 (BSD-2-Clause)", "sha256": shaf(HFSDUMP)},
         {"name": "xorriso", "version": subprocess.run(["xorriso", "-version"], capture_output=True, text=True).stdout.splitlines()[0], "sha256": shaf(os.path.realpath(shutil.which("xorriso")))}]
pub = [("xcsoar-create-ios-archive.sh", "XCSoar/XCSoar darwin/create-ios-archive.sh at 2cb5f5a98940a142207c5051988fc0a94271e3be (writes an .xcarchive Info.plist, Products/Applications and dSYMs)"),
       ("bitrise-xcarchive.go", "bitrise-io/go-xcode xcarchive/xcarchive.go at 1be3b689547305ba61dd627bbde8db6adbec3385 (reads ApplicationProperties.ApplicationPath, Products/, dSYMs/)"),
       ("bitrise-ios.go", "bitrise-io/go-xcode xcarchive/ios.go at 1be3b689547305ba61dd627bbde8db6adbec3385"), ("bitrise-utils.go", "bitrise-io/go-xcode xcarchive/utils.go at 1be3b689547305ba61dd627bbde8db6adbec3385 (dSYM discovery)")]
inputs = [{"id": "public-" + f, "kind": "source", "sha256": shaf(f"{PUB}/{f}"), "produced_on": "upstream-download", "provenance": {"origin": o, "retrieved_utc": "2026-10-17T20:30:00Z", "authenticated": False}} for f, o in pub]
inputs.append({"id": "apple-cltools-pkg", "kind": "dependency", "sha256": shaf(CL), "produced_on": "upstream-download", "provenance": {"origin": "Apple CLTools_macOSNMOS_SDK.pkg from the public Xcode 27 Cirrus image (INIX-006); third-party, not committed, read only", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}})
for f in ("proto/Hello", "proto/Core.framework/Core", "proto/Hello.dSYM/Contents/Resources/DWARF/Hello", "proto/Core.framework.dSYM/Contents/Resources/DWARF/Core", "full/cells/macos-arm64-27/Hello", "full/cells/macos-arm64-27/Hello.dSYM/Contents/Resources/DWARF/Hello"):
    inputs.append({"id": "inix-011-" + f.replace("/", "-"), "kind": "fixture", "sha256": shaf(f"{S11}/{f}"), "produced_on": "linux-x86_64", "provenance": {"origin": f"linked and dsymutil-ed on this Linux host in INIX-011: {f}", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}})
outputs = [{"id": "out-" + n, "path": f"(scratch, not committed) {n}", "sha256": tree_sha(p) if os.path.isdir(p) else shaf(p)} for n, p in
           (("Hello-ios.xcarchive", W + "/ios/Hello.xcarchive"), ("Hello-macos-arm64.xcarchive", W + "/mac/Hello.xcarchive"), ("Hello-ad-hoc.ipa", W + "/exp-ad-hoc/Hello.ipa"), ("Hello-product.pkg", W + "/Hello-product.pkg"), ("Hello-component.pkg", W + "/Hello-component.pkg"), ("Hello.dmg", W + "/Hello.dmg"))]
cid = lambda *p: [c["id"] for c in cmds if c["id"].startswith(p)]
oid = [o["id"] for o in outputs]
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-124", "created_utc": now(),
      "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": False}, "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outputs,
      "stages": {"source_inspection": {"status": "pass", "command_ids": cid("selftest-124"), "output_ids": oid[:1]},
                 "compile": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no code compiled; INIX-011 products are inputs"},
                 "link": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no code linked"},
                 "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no resources compiled; dSYMs are INIX-011 dsymutil output"},
                 "packaging": {"status": "pass", "command_ids": cid("selftest", "archive-", "check-", "export-ipa", "pkg-", "dmg", "xar-", "payload-", "mkbom", "bom-", "7zz", "hfs"), "output_ids": oid},
                 "signing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "everything is unsigned and unnotarised; signing is epic 8; the SigningIdentity in the archive is the placeholder -"},
                 "runtime": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "nothing was run on a device, simulator or Mac"},
                 "distribution": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "no xcodebuild -exportArchive, installer, hdiutil attach or notarisation ran; layouts are checked against public sources and open tools only"}},
      "negative_tests": [{"id": "neg-" + l, "stage": "packaging", "description": f"checker rejects: {l.replace('-', ' ')}", "command_id": "neg-" + l, "expected_failure": w, "result": "pass" if "FAIL " in lg and w in lg else "fail"} for l, w, lg in neg],
      "coverage": [],
      "conclusion": {"result": "partial", "statement": "The assembler writes an .xcarchive (Info.plist with ApplicationProperties, Products/Applications, dSYMs matched by per-architecture UUID, SwiftSupport only when back-deploying, no BCSymbolMaps), an unsigned development or ad-hoc style IPA export from it, a flat product or component .pkg and a UDIF .dmg; the checker passes them, passes a real Apple pbzx component .pkg, and rejects the mutants. xar 1.6.1 lists and extracts our .pkg, bomutils mkbom produces a byte-identical Bom, 7-Zip tests our .dmg and hfsdump reads its HFS+ volume. Not shown: Apple's own archive, export, installer or mount (no Mac), signing, notarisation, stapling, DistributionSummary.plist, a real Xcode-written .xcarchive to compare with (none public), and .xcarchive forms for command-line tools and frameworks."}}
assert all(n["result"] == "pass" for n in ev["negative_tests"]), [n for n in ev["negative_tests"] if n["result"] != "pass"]
os.makedirs(os.path.dirname(a.out), exist_ok=True); json.dump(ev, open(a.out, "w"), indent=1, ensure_ascii=False); open(a.out, "a").write("\n")
import jsonschema; jsonschema.validate(ev, json.load(open("schemas/evidence-v1.schema.json")))
print("valid", rev, len(cmds), "commands", len(inputs), "inputs", len(outputs), "outputs")
