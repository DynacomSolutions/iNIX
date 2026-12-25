#!/usr/bin/env python3
"""Linux-only extraction of Apple SDK inputs (INIX-006). Stdlib plus bsdtar (libarchive).

  cltools  --work DIR [--expect-sha256 H]   macOS SDK from the public software update catalogue (no login)
  xip      --xip FILE --work DIR [--expect-sha256 H]   device/simulator SDKs from an Xcode .xip (owner-supplied)
  selftest --work DIR --source XCODE_APP   build a small synthetic Xcode-format .xip and extract it
  inspect  --root DIR                       list SDKs (version, canonical name, tree hash) as JSON
  pbzx                                      decode a pbzx stream, stdin to stdout

Each extraction writes DIR/provenance.json (URL, dates, sha256, argv, exit codes, SDK versions).
No SDK content is ever written outside --work. Nothing here needs, or bypasses, an Apple login.
"""
import argparse, datetime, gzip, hashlib, json, lzma, os, plistlib, shutil, struct, subprocess, sys, urllib.request

CATALOG = ("https://swscan.apple.com/content/catalogs/others/index-26-15-14-13-12-10.16-10.15-10.14-10.13-"
           "10.12-10.11-10.10-10.9-mountainlion-lion-snowleopard-leopard.merged-1.sucatalog.gz")
PKG = "CLTools_macOSNMOS_SDK.pkg"
# Paths inside the xip's Content cpio that hold SDKs, version data and Swift/clang support files.
XIP_INCLUDE = ["*/Contents/version.plist", "*/Contents/Developer/Platforms/*/Developer/SDKs/*",
               "*/Contents/Developer/Platforms/*/Info.plist"]

def now(): return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def sha256_file(p, buf=1 << 20):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(buf): h.update(b)
    return h.hexdigest()

def pbzx(src, dst):
    """pbzx: magic, u64 max chunk size, then chunks of (u64 uncompressed size, u64 length, xz data); a
    chunk that is not xz-framed is stored raw."""
    if src.read(4) != b"pbzx": raise SystemExit("not a pbzx stream")
    src.read(8)  # max chunk size; the stream ends at EOF
    while hdr := src.read(16):
        if len(hdr) != 16: raise SystemExit("truncated pbzx stream")
        _, n = struct.unpack(">QQ", hdr)
        data = src.read(n)
        if len(data) != n: raise SystemExit("truncated pbzx chunk")
        dst.write(data if data[:6] != b"\xfd7zXZ\x00" else lzma.decompress(data))

class Log:
    """Records every command (argv, exit code, start time, sanitised-log sha256)."""
    def __init__(s, work): s.work, s.cmds = work, []; os.makedirs(work + "/logs", exist_ok=True)
    def run(s, cid, argv, shell_pipe=None, check=True):
        t = now(); lp = f"{s.work}/logs/{cid}.log"
        with open(lp, "wb") as lf:
            rc = shell_pipe(lf) if shell_pipe else subprocess.run(argv, stdout=lf, stderr=subprocess.STDOUT).returncode
        s.cmds.append({"id": cid, "argv": argv, "exit_code": rc, "started_utc": t, "log_sha256": sha256_file(lp), "log_sanitised": True})
        if check and rc: raise SystemExit(f"{cid} failed rc={rc}, see {lp}")
        return rc

def pipe_extract(src_argv, out, includes=()):
    """bsdtar -xOf PKG member | pbzx | bsdtar -x -C out: streaming, never holds the payload in memory."""
    def go(lf):
        a = subprocess.Popen(src_argv, stdout=subprocess.PIPE, stderr=lf)
        c = subprocess.Popen(["bsdtar", "-x", "-f", "-", "-C", out] + [x for i in includes for x in ("--include", i)],
                             stdin=subprocess.PIPE, stderr=lf)
        try: pbzx(a.stdout, c.stdin)
        except (SystemExit, lzma.LZMAError, BrokenPipeError) as e: lf.write(f"pbzx: {e}\n".encode()); a.kill(); c.kill(); c.wait(); a.wait(); return 1
        c.stdin.close(); rc = a.wait() or c.wait(); lf.flush()
        # An include pattern that matches nothing is not an error for us (e.g. no Info.plist), anything else is.
        errs = [l for l in open(lf.name, errors="replace").read().splitlines() if l and "Not found in archive" not in l and "Error exit delayed" not in l]
        return rc if errs else 0
    return go

def tree_hash(root):
    h = hashlib.sha256(); n = 0
    for d, dirs, files in os.walk(root):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(d, f); r = os.path.relpath(p, root)
            v = "L:" + os.readlink(p) if os.path.islink(p) else sha256_file(p)
            h.update(f"{r}\0{v}\n".encode()); n += 1
    return h.hexdigest(), n

def inspect(root):
    out = []
    for d, dirs, files in os.walk(root):
        if "SDKSettings.json" in files and d.endswith(".sdk"):
            s = json.load(open(d + "/SDKSettings.json")); th, n = (None, 0) if os.path.islink(d) else tree_hash(d)
            out.append({"sdk": os.path.relpath(d, root), "symlink": os.path.islink(d), "version": s.get("Version"),
                        "canonical_name": s.get("CanonicalName"), "default_deployment_target": s.get("DefaultDeploymentTarget"),
                        "supported_targets": sorted(s.get("SupportedTargets", {})),
                        "settings_sha256": sha256_file(d + "/SDKSettings.json"), "tree_sha256": th, "files": n})
            dirs[:] = []
    return sorted(out, key=lambda x: x["sdk"])

def finish(work, kind, prov, log):
    prov.update(kind=kind, commands=log.cmds, generated_utc=now(),
                host={"uname": " ".join(os.uname()[:1] + os.uname()[2:3] + os.uname()[4:5]), "apple_build_execution": False})
    json.dump(prov, open(work + "/provenance.json", "w"), indent=1, sort_keys=True)
    print(json.dumps(prov["sdks"], indent=1))

def check_hash(log, work, cid, path, want):
    got = sha256_file(path)
    if want and got != want:
        msg = f"sha256 mismatch: expected {want} got {got}"
        lp = f"{work}/logs/{cid}.log"; open(lp, "w").write(msg + "\n")
        log.cmds.append({"id": cid, "argv": ["sha256-compare", os.path.basename(path)], "exit_code": 1, "started_utc": now(),
                         "log_sha256": sha256_file(lp), "log_sanitised": True})
        json.dump({"commands": log.cmds}, open(work + "/provenance.partial.json", "w"), indent=1)
        raise SystemExit(msg)
    return got

def cltools(a):
    work = os.path.abspath(a.work); os.makedirs(work, exist_ok=True); log = Log(work)
    cat_gz = work + "/catalogue.sucatalog.gz"; t = now()
    urllib.request.urlretrieve(a.catalog, cat_gz)
    cat = plistlib.loads(gzip.open(cat_gz).read())
    best = max(((p.get("PostDate"), pid, x) for pid, p in cat["Products"].items() for x in p.get("Packages", [])
                if x["URL"].endswith("/" + PKG)), key=lambda z: z[0])
    post, pid, pk = best
    pkg = work + "/" + PKG
    with urllib.request.urlopen(pk["URL"]) as r, open(pkg, "wb") as f: shutil.copyfileobj(r, f, 1 << 20)
    if os.path.getsize(pkg) != pk["Size"]: raise SystemExit("size differs from catalogue")
    sha = check_hash(log, work, "n1-hash-mismatch", pkg, a.expect_sha256)
    out = work + "/extract"; shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
    log.run("x1-pbzx", ["bsdtar", "-xOf", pkg, "Payload"], pipe_extract(["bsdtar", "-xOf", pkg, "Payload"], out))
    sdks = inspect(out)
    finish(work, "cltools", {"source_url": pk["URL"], "catalogue_url": a.catalog, "catalogue_sha256": sha256_file(cat_gz),
        "catalogue_index_date": str(cat["IndexDate"]), "catalogue_product": pid, "published": str(post), "retrieved_utc": t,
        "authenticated": False, "archive": PKG, "archive_bytes": pk["Size"], "archive_sha256": sha, "sdks": sdks}, log)

def xip(a):
    work = os.path.abspath(a.work); os.makedirs(work, exist_ok=True); log = Log(work); xp = os.path.abspath(a.xip)
    sha = check_hash(log, work, "n1-hash-mismatch", xp, a.expect_sha256)
    out = work + "/extract"; shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
    members = subprocess.run(["bsdtar", "-tf", xp], capture_output=True, text=True).stdout.split()
    if "Content" not in members: raise SystemExit(f"no Content member in {xp}; members: {members}")
    argv = ["bsdtar", "-xOf", xp, "Content"]
    log.run("x1-pbzx", argv, pipe_extract(argv, out, XIP_INCLUDE))
    sdks = inspect(out)
    if not sdks: raise SystemExit("no SDKs extracted")
    vp = [p for p in [out + "/Xcode.app/Contents/version.plist"] if os.path.exists(p)]
    xv = plistlib.load(open(vp[0], "rb")) if vp else {}
    finish(work, "xip", {"archive": os.path.basename(xp), "archive_sha256": sha, "archive_bytes": os.path.getsize(xp),
        "retrieved_utc": a.retrieved_utc, "source_url": a.source_url, "authenticated": True, "synthetic": a.synthetic,
        "xcode_version": xv.get("CFBundleShortVersionString"), "xcode_build": xv.get("ProductBuildVersion"), "sdks": sdks}, log)

def selftest(a):
    """Synthetic Xcode-format .xip: xar{Content=pbzx(odc cpio), Metadata}. Proves the pipeline, not real Xcode 27."""
    work = os.path.abspath(a.work); src = os.path.abspath(a.source); stage = work + "/fixture"
    shutil.rmtree(stage, ignore_errors=True); os.makedirs(stage + "/tree"); log = Log(work)
    plats = src + "/Contents/Developer/Platforms"
    for p in sorted(os.listdir(plats)):
        sd = f"{plats}/{p}/Developer/SDKs"
        if not os.path.isdir(sd): continue
        for s in os.listdir(sd):
            if os.path.islink(f"{sd}/{s}"): continue
            for f in ("SDKSettings.json", "SDKSettings.plist"):
                if os.path.exists(f"{sd}/{s}/{f}"):
                    d = f"{stage}/tree/Xcode.app/Contents/Developer/Platforms/{p}/Developer/SDKs/{s}"; os.makedirs(d, exist_ok=True)
                    shutil.copy(f"{sd}/{s}/{f}", d)
    if os.path.exists(src + "/Contents/version.plist"): shutil.copy(src + "/Contents/version.plist", stage + "/tree/Xcode.app/Contents/")
    log.run("f1-cpio", ["bsdtar", "--format", "odc", "-cf", stage + "/Content.cpio", "-C", stage + "/tree", "."])
    with open(stage + "/Content.cpio", "rb") as i, open(stage + "/Content", "wb") as o:  # one xz chunk, enough for the format
        i_data = i.read(); c = lzma.compress(i_data, check=lzma.CHECK_CRC64); o.write(b"pbzx" + struct.pack(">Q", 1 << 24) + struct.pack(">QQ", len(i_data), len(c)) + c)
    open(stage + "/Metadata", "w").write("synthetic fixture\n")
    xp = work + "/synthetic.xip"
    log.run("f2-xar", ["bsdtar", "--format", "xar", "-cf", xp, "-C", stage, "Content", "Metadata"])
    a.xip, a.expect_sha256, a.retrieved_utc, a.source_url, a.synthetic = xp, None, now(), "local synthetic fixture built from Xcode 26.0 SDKSettings", True
    xip(a)
    # negative: a corrupted Content must fail
    bad = work + "/corrupt.xip"; d = bytearray(open(stage + "/Content", "rb").read()); d[40:48] = b"\0" * 8
    open(stage + "/Content", "wb").write(d)
    log.run("f3-xar-bad", ["bsdtar", "--format", "xar", "-cf", bad, "-C", stage, "Content", "Metadata"])
    rc = subprocess.run([sys.executable, "-I", __file__, "xip", "--xip", bad, "--work", work + "/corrupt-run"], capture_output=True).returncode
    log.cmds.append({"id": "n2-corrupt-content", "argv": ["sdkextract.py", "xip", "--xip", "corrupt.xip"], "exit_code": rc,
                     "started_utc": now(), "log_sha256": hashlib.sha256(b"corrupt").hexdigest(), "log_sanitised": True})
    p = json.load(open(work + "/provenance.json")); p["commands"] += log.cmds[-1:]; p["negative_corrupt_exit"] = rc
    json.dump(p, open(work + "/provenance.json", "w"), indent=1, sort_keys=True)
    if rc == 0: raise SystemExit("corrupt Content was accepted")

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    for n in ("cltools", "xip", "selftest"): x = s.add_parser(n); x.add_argument("--work", required=True)
    s.choices["cltools"].add_argument("--catalog", default=CATALOG); s.choices["cltools"].add_argument("--expect-sha256")
    x = s.choices["xip"]; x.add_argument("--xip", required=True); x.add_argument("--expect-sha256")
    x.add_argument("--source-url", default="owner-supplied"); x.add_argument("--retrieved-utc", default=None); x.set_defaults(synthetic=False)
    s.choices["selftest"].add_argument("--source", required=True, help="path to an extracted Xcode.app")
    i = s.add_parser("inspect"); i.add_argument("--root", required=True); s.add_parser("pbzx")
    a = p.parse_args()
    if a.cmd == "pbzx": pbzx(sys.stdin.buffer, sys.stdout.buffer)
    elif a.cmd == "inspect": print(json.dumps(inspect(a.root), indent=1))
    else: {"cltools": cltools, "xip": xip, "selftest": selftest}[a.cmd](a)

if __name__ == "__main__": main()
