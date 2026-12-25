#!/usr/bin/env python3
"""4.INIX-589: check the HFS+ volumes built on Linux with fsck_hfs built from source, in place of the Mac's hdiutil and fsck_hfs step (workflow hfsdmg-hdiutil.yml).

  python3 -I fsck_check.py run [--checker 540.1|704] --downloads DIR --work DIR --repo DIR [--out FILE.json]
      540.1 (default): build fsck_hfs from DOWNLOADS/inix-136/hfsprogs.tar.gz (the tarball pinned in run.py)
      704 (INIX-605): build fsck_hfs from DOWNLOADS/inix-605/hfs-704.0.3.0.2.tar.gz (Apple's hfs sources, pinned below), with the shims in hfs704/;
      it also takes BlocksRunTime and bitstring.h from the hfsprogs tarball. Either way, check the committed images.
  python3 -I fsck_check.py --self-test      no toolchain: UDIF slice, verdict parser, the committed evidence (both checkers) against the committed images

Each image of docs/research/artifacts/inix-207 is cut down to its Apple_HFS or Apple_HFSX partition and read by `fsck_hfs -d -n`, which writes nothing. The Mac said `The volume INIX appears to be OK` for both
(docs/research/inix-207-results.json). Two damaged copies are the control: the check must fail on them, so a pass means the catalogue was read. This is Apple's checker of 540.1 (diskdev_cmds, APSL-2.0), not the
hfs-704 of macOS 26, so it speaks for volume consistency only. INIX-605 adds the checker macOS 26 runs (hfs-704.0.3.0.2, the version run 39639408468 reported), built from
Apple's sources with clang and the shims of hfs704/ (docs/research/inix-605-fsck-hfs704.md). The images are written by the writer of run.py; a newer writer's image goes through the same `check` function."""
import concurrent.futures, glob, hashlib, json, os, plistlib, re, shutil, struct, subprocess, sys, tarfile, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import udif_info
RES = os.path.join(HERE, "../../docs/research")
IMAGES = ("pure.dmg", "pure-hfsx-label.dmg")
EVIDENCE = os.path.join(RES, "artifacts/inix-589/fsck-linux.json")
TARBALL_SHA = "b01b203a97f9a3bf36a027c13ddfc59292730552e62722d690d33bd5c24f5497"
EVIDENCE704 = os.path.join(RES, "artifacts/inix-605/fsck704-linux.json")
# github.com/apple-oss-distributions/hfs, tag hfs-704.0.3.0.2 (tag object be47bf7d1a0f5891402674f6feeb53c90fc28214). There is no tag named plain hfs-704.
HFS704 = {"tag": "hfs-704.0.3.0.2", "file": "inix-605/hfs-704.0.3.0.2.tar.gz", "commit": "0290c341bb23d4a1d1810e75da6d457fd9011c83",
          "url": "https://github.com/apple-oss-distributions/hfs/archive/refs/tags/hfs-704.0.3.0.2.tar.gz", "sha256": "95e2508b9f38091f505111fd2154c97c8b1b13a8f01f0b61a1353b0fcfb80958"}
SHIM704 = os.path.join(HERE, "hfs704")
# Darwin headers that hfs-704 includes but takes nothing from on this path: created empty in the build's include directory.
EMPTY704 = ("MacTypes.h", "TargetConditionals.h", "util.h", "os/log.h", "os/variant_private.h", "sys/acl.h", "sys/appleapiopts.h", "sys/kauth.h", "sys/syslimits.h", "sys/ucred.h",
            "IOKit/storage/IOMediaBSDClient.h")
# Not built: dfalib/DecompMakeData.c is a table generator with its own main; dfalib/uuid.c looks up an external journal device through IOKit (inix_compat.c answers ENODEV).
SKIP704 = ("DecompMakeData.c", "uuid.c")
FSCK_ARGS = {"540.1": ["-d", "-n"], "704": ["-d", "-n", "-c", "64m"]}  # 704 sizes its cache at 1/8 of RAM (580 MB resident for an 8 MB volume); 64m is plenty
sha = lambda b: hashlib.sha256(b).hexdigest()


def hfs_partition(path):
    """The bytes of the HFS+ partition of a UDIF image."""
    with open(path, "rb") as f:
        f.seek(-512, 2); k = f.read(512)
        if k[:4] != b"koly": raise ValueError("no koly trailer")
        dfo, xo, xl = struct.unpack(">Q", k[24:32])[0], *struct.unpack(">QQ", k[216:232]); f.seek(xo); pl = plistlib.loads(f.read(xl))
        for b in pl["resource-fork"]["blkx"]:
            if "Apple_HFS" in b.get("Name", ""): return udif_info.decode(f, b["Data"], dfo)[1]
    raise ValueError("no Apple_HFS partition")


def verdict(text, code):
    """ok, damaged or unknown from the output of fsck_hfs."""
    if code == 0 and re.search(r"The volume \S.* appears to be OK", text): return "ok"
    if code != 0 or "could not be verified" in text or "was found corrupt" in text or "appears to be OK" not in text: return "damaged"
    return "unknown"


def damage(vol, kind):
    """A copy of a volume with one thing broken. The catalogue B-tree starts at the extent in the volume header (block size at 40, catalogue fork at 272)."""
    b = bytearray(vol); bs = struct.unpack(">I", b[1064:1068])[0]; cat = struct.unpack(">I", b[1024 + 272 + 16:1024 + 272 + 20])[0] * bs
    if kind == "header-signature": b[1024:1026] = b"XX"
    elif kind == "catalog-node": b[cat + 14:cat + 16] = b"\xff\xff"  # the record count of the catalogue header node
    return bytes(b)


def check(fsck, vol, args=("-d", "-n")):
    with tempfile.NamedTemporaryFile(suffix=".hfs") as t:  # a private copy: fsck_hfs opens it read-write even with -n
        t.write(vol); t.flush()
        p = subprocess.run([fsck, *args, t.name], capture_output=True, text=True, timeout=120)
    out = (p.stdout + p.stderr).replace(t.name, "$IMG")
    lines = [l for l in out.splitlines() if l.strip()]
    return {"exit": p.returncode, "verdict": verdict(out, p.returncode), "last_lines": lines[-3:], "volume_lines": [l for l in lines if l.startswith("** The volume")]}


def build_tree(tar, work):
    assert sha(open(tar, "rb").read()) == TARBALL_SHA, "hfsprogs tarball differs from the pin of run.py"
    tarfile.open(tar).extractall(work, filter="data"); return os.path.join(work, "diskdev_cmds-540.1.linux3")


def build(tar, work):
    src = build_tree(tar, work)
    os.makedirs(src + "/shim/sys", exist_ok=True); open(src + "/shim/sys/sysctl.h", "w").close()  # as in run.py: included, nothing used from it on Linux
    cf = f"-O1 -w -fcommon -fblocks -I{src}/shim -I{src}/BlocksRunTime -I{src}/include -D_FILE_OFFSET_BITS=64 -DLINUX=1 -DBSD=1 -DDEBUG_BUILD=0 -DVERSION=\\\"540.1.linux3\\\""
    for d in ("BlocksRunTime", "fsck_hfs.tproj"):
        subprocess.run(["make", "-C", f"{src}/{d}", "-f", "Makefile.lnx", "CC=clang", f"CFLAGS={cf}", f"LDFLAGS=-L{src}/BlocksRunTime"], check=True, capture_output=True, timeout=600)
    return src + "/fsck_hfs.tproj/fsck_hfs"


def build704(tar, hfsprogs, work):
    """fsck_hfs of Apple's hfs-704.0.3.0.2 with clang. Apple's sources are not changed: every Darwin-only header or call is a shim (hfs704/, EMPTY704, SKIP704)."""
    assert sha(open(tar, "rb").read()) == HFS704["sha256"], "hfs-704 tarball differs from the pin"
    old = build_tree(hfsprogs, work)  # BlocksRunTime (blocks in fsck_messages.c) and BSD bitstring.h, from the pinned hfsprogs tarball
    tarfile.open(tar).extractall(work, filter="data"); src = os.path.join(work, "hfs-" + HFS704["tag"]); inc = os.path.join(work, "inc704"); obj = os.path.join(work, "obj704")
    shutil.rmtree(inc, ignore_errors=True); shutil.copytree(SHIM704, inc); os.makedirs(obj, exist_ok=True)
    for h in EMPTY704: os.makedirs(os.path.dirname(os.path.join(inc, h)), exist_ok=True); open(os.path.join(inc, h), "w").close()
    os.symlink(os.path.join(src, "core"), os.path.join(inc, "hfs"))  # <hfs/hfs_format.h>, <hfs/hfs_mount.h>: Apple's own copies in core/
    shutil.copy(os.path.join(old, "include/bitstring.h"), inc)
    br = os.path.join(old, "BlocksRunTime"); cf = ["clang", "-c", "-O1", "-w", "-std=gnu11", "-fcommon"]
    srcs = sorted(f for d in ("fsck_hfs", "lib_fsck_hfs", "lib_fsck_hfs/dfalib") for f in glob.glob(f"{src}/{d}/*.c") if os.path.basename(f) not in SKIP704)
    jobs = [cf + ["-fblocks", "-D_GNU_SOURCE", "-D_FILE_OFFSET_BITS=64", "-DBSD=1", "-DDEBUG_BUILD=0", "-include", f"{inc}/inix_compat.h", f"-I{inc}", f"-I{br}"]
            + [f"-I{src}/{d}" for d in ("lib_fsck_hfs", "lib_fsck_hfs/dfalib", "fsck_hfs", "core")] + [f, "-o", f"{obj}/{i:02d}.o"] for i, f in enumerate(srcs)]
    jobs += [cf + [f"-I{inc}", f'-DINIX_HFS_PROJECT="{HFS704["tag"]}"', f"{inc}/inix_compat.c", "-o", f"{obj}/compat.o"]]
    jobs += [cf + [f"-I{br}", f"{br}/{n}.c", "-o", f"{obj}/blocks-{n}.o"] for n in ("data", "runtime")]
    with concurrent.futures.ThreadPoolExecutor(4) as ex:
        for p in ex.map(lambda j: subprocess.run(j, capture_output=True, text=True, timeout=600), jobs):
            if p.returncode: raise RuntimeError(" ".join(p.args[-3:]) + "\n" + p.stderr[-2000:])
    out = os.path.join(work, "fsck_hfs-704")
    subprocess.run(["clang", "-o", out, *sorted(glob.glob(f"{obj}/*.o")), "-lpthread"], check=True, capture_output=True, timeout=600)
    return out, len(srcs)


def run(a):
    kw = dict(zip(a[1::2], a[2::2])); os.makedirs(kw["--work"], exist_ok=True); which = kw.get("--checker", "540.1"); hp = os.path.join(kw["--downloads"], "inix-136/hfsprogs.tar.gz")
    if which == "704":
        fsck, nsrc = build704(os.path.join(kw["--downloads"], HFS704["file"]), hp, kw["--work"])
        ev = {"tool": f"fsck_hfs of Apple {HFS704['tag']} ({nsrc} sources, shims scripts/hfsdmg/hfs704), built by scripts/hfsdmg/fsck_check.py", "source": HFS704, "tarball_sha256": TARBALL_SHA,
              "args": FSCK_ARGS["704"], "images": {}}
    elif which == "540.1":
        fsck = build(hp, kw["--work"]); ev = {"tool": "fsck_hfs of hfsprogs 540.1.linux3, built by scripts/hfsdmg/fsck_check.py", "tarball_sha256": TARBALL_SHA, "images": {}}
    else: sys.exit(f"unknown checker {which}")
    bad = 0; args = FSCK_ARGS[which]
    for n in IMAGES:
        p = os.path.join(kw["--repo"], "docs/research/artifacts/inix-207", n); vol = hfs_partition(p); r = check(fsck, vol, args)
        r.update(image_sha256=sha(open(p, "rb").read()), volume_sha256=sha(vol)); r["controls"] = {k: check(fsck, damage(vol, k), args) for k in ("header-signature", "catalog-node")}
        ev["images"][n] = r; bad += r["verdict"] != "ok" or any(c["verdict"] != "damaged" for c in r["controls"].values())
        print(n, r["verdict"], {k: c["verdict"] for k, c in r["controls"].items()}, r["volume_lines"])
    if "--out" in kw: json.dump(ev, open(kw["--out"], "w"), indent=1, sort_keys=True)
    return 1 if bad else 0


def self_test():
    assert verdict("** The volume INIX appears to be OK.\n", 0) == "ok" and verdict("** The volume INIX could not be verified completely.\n", 8) == "damaged" and verdict("", 1) == "damaged"
    mac = json.load(open(RES + "/inix-207-results.json")); ev704 = json.load(open(EVIDENCE704))
    assert mac["host"]["fsck_hfs"] == HFS704["tag"] == ev704["source"]["tag"] and ev704["source"]["sha256"] == HFS704["sha256"] and ev704["args"] == FSCK_ARGS["704"]
    for h in ("inix_compat.h", "inix_compat.c", "sys/disk.h", "sys/mount.h", "sys/sysctl.h", "libkern/OSByteOrder.h"): assert os.path.isfile(os.path.join(SHIM704, h)), h
    for ev, tool in ((json.load(open(EVIDENCE)), "540.1"), (ev704, "704")):
        for n in IMAGES:
            p = os.path.join(RES, "artifacts/inix-207", n); e = ev["images"][n]
            if tool == "704": assert e["volume_lines"] == ["** The volume INIX appears to be OK."] and all("was found corrupt" in c["volume_lines"][-1] for c in e["controls"].values()), n
            assert sha(open(p, "rb").read()) == e["image_sha256"] == mac["images"][n]["sha256"], n
            vol = hfs_partition(p); assert sha(vol) == e["volume_sha256"] and vol[1024:1026] == b"H+", n
            assert e["verdict"] == "ok" and e["exit"] == 0 and "appears to be OK" in mac["results"]["fsck_hfs -n"], n
            assert all(c["verdict"] == "damaged" and c["exit"] != 0 for c in e["controls"].values()) and damage(vol, "header-signature")[1024:1026] == b"XX", n
    print("fsck_check self-test: ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["run"]: sys.exit(run(a))
    elif a == ["--self-test"]: self_test()
    else: sys.exit(__doc__)
