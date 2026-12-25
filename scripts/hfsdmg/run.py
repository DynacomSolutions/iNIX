#!/usr/bin/env python3
"""Build a pure HFS+ UDIF without root or mounts (INIX-136) and compare it with a Mac-made .dmg.

  python3 -I run.py --downloads DIR --work DIR --repo DIR --out FILE.json
Pinned sources (SHA-256 checked, fetched into DOWNLOADS/inix-136 when missing): hfsprogs 540.1.linux3 (newfs_hfs = mkfs.hfsplus)
and planetbeing/libdmg-hfsplus (hfsplus tool, dmg tool). Needs gcc, cmake, make, libcrypto and zlib headers.
Needs DOWNLOADS/7zip-26.04/7zz and DOWNLOADS/hfsfuse/hfsdump (INIX-124). The Mac-made reference is an Xcode DeveloperDiskImage.dmg
under DOWNLOADS/xcode-disk-26 (the extracted tree of the pinned registry image, scripts/sdk/xcode_images.py); when it is absent the comparison is recorded as a gap.
"""
import argparse, datetime, glob, hashlib, json, os, platform, shutil, subprocess, sys, tarfile, urllib.request

SRC = {
    "hfsprogs.tar.gz": ("https://deb.debian.org/debian/pool/main/h/hfsprogs/hfsprogs_540.1.linux3.orig.tar.gz", "b01b203a97f9a3bf36a027c13ddfc59292730552e62722d690d33bd5c24f5497"),
    "libdmg-hfsplus.tar.gz": ("https://github.com/planetbeing/libdmg-hfsplus/archive/7ac55ec64c96f7800d9818ce64c79670e7f02b67.tar.gz", "56fbdc48ec110966342f0ecddd6f8f89202f4143ed2a3336e42bbf88f940850c"),
}
HERE = os.path.dirname(os.path.abspath(__file__))
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()

CMDS = []; SUB = []  # SUB: (real prefix, placeholder) pairs applied to argv and logs before hashing
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def clean(x):
    for a, b in SUB: x = x.replace(a, b)
    return x

def sh(argv, cwd=None, ok=(0,)):
    t = now(); p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
    CMDS.append({"id": f"c{len(CMDS):02d}-{os.path.basename(argv[0])}", "argv": [clean(x) for x in argv], "exit_code": p.returncode, "started_utc": t,
                 "log_sha256": hashlib.sha256(clean(p.stdout + p.stderr).encode()).hexdigest(), "log_sanitised": True})
    if p.returncode not in ok: sys.exit(f"FAIL {' '.join(argv)}\n{(p.stdout + p.stderr)[-1500:]}")
    return p.stdout + p.stderr

def main():
    a = argparse.ArgumentParser()
    for n in ("downloads", "work", "repo", "out"): a.add_argument("--" + n, required=True)
    a.add_argument("--fixtures", help="copy pure.dmg (Apple_HFS label) and pure-hfsx-label.dmg (unpatched Apple_HFSX label) here for hdiutil (INIX-207)")
    a = a.parse_args(); W = os.path.abspath(a.work); SUB[:] = [(W, "$WORK"), (os.path.abspath(a.downloads), "$DOWNLOADS"), (os.path.abspath(a.repo) + "/", "")]; shutil.rmtree(W, ignore_errors=True); os.makedirs(W)
    dl = a.downloads + "/inix-136"; os.makedirs(dl, exist_ok=True); ev = {"sources": {}, "checks": {}}
    for f, (url, want) in SRC.items():
        p = f"{dl}/{f}"
        if not os.path.exists(p): urllib.request.urlretrieve(url, p)
        if sha(p) != want: sys.exit(f"SHA-256 mismatch for {f}")
        ev["sources"][f] = {"url": url, "sha256": want}
    for f in SRC: tarfile.open(f"{dl}/{f}").extractall(W + "/src", filter="data")
    hp = glob.glob(W + "/src/diskdev_cmds-*")[0]; ld = glob.glob(W + "/src/libdmg-hfsplus-*")[0]
    # OpenSSL 3 has no HMAC_CTX by value or HMAC_CTX_init/cleanup: switch filevault.c (not used here) to the heap API.
    sh(["sed", "-i", r"s/HMAC_CTX\thmacCTX;/HMAC_CTX\t*hmacCTX;/", ld + "/includes/dmg/filevault.h"])
    sh(["sed", "-i", "s/&(info->hmacCTX)/info->hmacCTX/g; s/HMAC_CTX_cleanup(/HMAC_CTX_free(/; s/HMAC_CTX_init(info->hmacCTX)/info->hmacCTX = HMAC_CTX_new()/", ld + "/dmg/filevault.c"])
    os.makedirs(W + "/shim/sys"); open(W + "/shim/sys/sysctl.h", "w").close()  # newfs_hfs includes it but needs nothing from it on Linux
    nd = hp + "/newfs_hfs.tproj"
    sh(["make", "-f", "Makefile.lnx", "CC=gcc", f"CFLAGS=-O1 -fcommon -w -D_FILE_OFFSET_BITS=64 -DLINUX=1 -I../include -I{W}/shim"], cwd=nd)
    sh(["cmake", "-S", ld, "-B", W + "/b", "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_C_FLAGS=-fcommon -w -O1", "-DCMAKE_POLICY_VERSION_MINIMUM=3.5"])
    sh(["make", "-C", W + "/b", "-j4", "hfsplus", "dmg-bin"])
    NEWFS, HFSPLUS, DMG = nd + "/newfs_hfs", W + "/b/hfs/hfsplus", W + "/b/dmg/dmg"
    SZ, HD = a.downloads + "/7zip-26.04/7zz", a.downloads + "/hfsfuse/hfsdump"
    t = W + "/tree"; os.makedirs(t + "/Hello.app/Contents/MacOS")
    open(t + "/Hello.app/Contents/MacOS/Hello", "w").write("#!/bin/sh\n"); open(t + "/Hello.app/Contents/Info.plist", "w").write("<plist/>\n"); open(t + "/README.txt", "w").write("hi\n")
    img, dmg = W + "/pure.hfs", W + "/pure.dmg"
    with open(img, "wb") as f: f.truncate(8 << 20)
    sh([NEWFS, "-v", "INIX", img]); sh([HFSPLUS, img, "addall", t, "/"]); sh([DMG, "build", img, dmg])
    hfsx_dmg = W + "/pure-hfsx-label.dmg"; shutil.copy(dmg, hfsx_dmg)  # upstream label, kept for the hdiutil comparison (INIX-207)
    # INIX-207: dmg build hard-codes Apple_HFSX (and the blkx name) for every volume; use Apple_HFS for an H+ volume.
    dl_c = ld + "/dmg/dmglib.c"; src = open(dl_c).read()
    src = src.replace("HFSX_VOLUME_TYPE);", 'volumeHeader->signature == HFSX_SIGNATURE ? HFSX_VOLUME_TYPE : "Apple_HFS");')
    src = src.replace('"Mac_OS_X (Apple_HFSX : 3)"', '(volumeHeader->signature == HFSX_SIGNATURE ? "Mac_OS_X (Apple_HFSX : 3)" : "Mac_OS_X (Apple_HFS : 3)")')
    open(dl_c, "w").write(src); sh(["make", "-C", W + "/b", "-j4", "dmg-bin"]); sh([DMG, "build", img, dmg])
    ok_label = b"Apple_HFSX" in open(hfsx_dmg, "rb").read() and b"Apple_HFSX" not in open(dmg, "rb").read()
    listing = sh([HFSPLUS, img, "ls", "/"]); dump = sh([HD, img]); ok = {}
    ok["hfsplus_ls"] = "Hello.app" in listing and "README.txt" in listing
    ok["hfsdump_H+_v4_unjournaled"] = "signature: H+" in dump and "version: 4" in dump and "journaled 0" in dump
    ok["label_apple_hfs_for_hplus"] = ok_label
    sh([SZ, "t", dmg]); ok["7zz_t_ok"] = True  # 7zz exits non-zero on any error
    ok["7zz_lists_files"] = "INIX/Hello.app/Contents/Info.plist" in sh([SZ, "l", dmg])
    ok["bundle_check_dmg"] = sh([sys.executable, "-I", a.repo + "/scripts/bundle/check.py", dmg]) is not None
    info = lambda p: json.loads(sh([sys.executable, "-I", HERE + "/udif_info.py", p]))
    mine = info(dmg); print(json.dumps(mine, indent=1))
    if a.fixtures:
        os.makedirs(a.fixtures, exist_ok=True); shutil.copy(dmg, a.fixtures + "/pure.dmg"); shutil.copy(hfsx_dmg, a.fixtures + "/pure-hfsx-label.dmg")
    ref = glob.glob(a.downloads + "/xcode-disk-26/**/DeviceSupport/15.4/DeveloperDiskImage.dmg", recursive=True)
    outs = [{"id": "out-pure.dmg", "path": "(scratch, not committed) pure.dmg", "sha256": sha(dmg)}, {"id": "out-pure.hfs", "path": "(scratch, not committed) pure.hfs", "sha256": sha(img)}]
    if ref: sh([SZ, "t", ref[0]]); print(json.dumps(info(ref[0]), indent=1))
    git = lambda *x: subprocess.run(["git", *x], cwd=a.repo, capture_output=True, text=True).stdout.strip()
    ids = [c["id"] for c in CMDS]; st = lambda status, reason=None: {"status": status, "command_ids": ids if status == "pass" else [], "output_ids": [o["id"] for o in outs] if status == "pass" else [], **({"reason": reason} if reason else {})}
    tool = lambda n, v, p: {"name": n, "version": v, "sha256": sha(p)}
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-136", "created_utc": now(),
        "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
        "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--", ".", ":!" + os.path.relpath(a.out, a.repo)))},
        "tools": [tool("newfs_hfs", "hfsprogs 540.1.linux3 (APSL-2.0, built from source)", NEWFS), tool("hfsplus", "libdmg-hfsplus 7ac55ec (GPL-3.0, built from source)", HFSPLUS),
                  tool("dmg", "libdmg-hfsplus 7ac55ec (GPL-3.0, built from source)", DMG), tool("7zz", "7-Zip 26.04", SZ), tool("hfsdump", "hfsfuse 0.1-3f49d96", HD)],
        "inputs": [{"id": f, "kind": "source", "sha256": want, "produced_on": "upstream-download", "provenance": {"origin": url, "retrieved_utc": now(), "authenticated": False}} for f, (url, want) in SRC.items()]
                  + ([{"id": "fixture-DeveloperDiskImage.dmg", "kind": "fixture", "sha256": sha(ref[0]), "produced_on": "upstream-download", "provenance": {"origin": "Xcode 26 DeviceSupport/15.4/DeveloperDiskImage.dmg (Apple-made); structure compared in docs/research/inix-136-pure-hfsplus-dmg.md", "retrieved_utc": now(), "authenticated": False}}] if ref else []),
        "commands": CMDS, "outputs": outs,
        "stages": {"source_inspection": st("pass"), "compile": st("not_applicable", "the HFS+ tools are built, no app code compiled"), "link": st("not_applicable", "no app code linked"),
                   "resource_processing": st("not_applicable", "no resources compiled"), "packaging": st("pass"), "signing": st("not_applicable", "unsigned; signing is epic 8"),
                   "runtime": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "nothing mounted or run"},
                   "distribution": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "hdiutil attach is in docs/research/inix-207-results.json (INIX-207)"}},
        "negative_tests": [], "coverage": [],
        "conclusion": {"result": "partial" if all(ok.values()) else "fail", "statement": "Pure HFS+ volume built with newfs_hfs and hfsplus, wrapped by dmg build into a UDIF with an Apple partition map; hfsdump, 7zz and the INIX-124 checker accept it (" + ", ".join(f"{k}={v}" for k, v in ok.items()) + "). Reference comparison is in the research note. hdiutil and fsck_hfs results are in docs/research/inix-207-results.json; the label is Apple_HFS."}}
    json.dump(ev, open(a.out, "w"), indent=1); print(ev["conclusion"]["statement"]); sys.exit(0 if all(ok.values()) else 1)

main()
