#!/usr/bin/env python3
"""9.INIX-585: Xcode-built bundles of xcode-bundles-oracle.yml (scope bundles) as a committed fixture, checked offline with no Mac.

  python3 -I scripts/bundle/xcode_fixture.py pack RUN.log OUT.tar.xz     # the `=====BEGIN bundle NAME=====` blocks (tar.gz, base64) of the job log
  python3 -I scripts/bundle/xcode_fixture.py check FIXTURE.tar.xz [...]  # every bundle: check.py's rules, then oracle.py roundtrip (assembler against Xcode)

pack writes one deterministic tar (sorted, mtime 0, owner 0) of NAME/<App>.app for every bundle, so a re-run of the same Xcode gives the same file.
check exits 0 only when every bundle of every fixture passes check.py and the roundtrip finds 0 mismatches (paths, and every byte of every file but the signature).
selftest124.py runs it on the bundles in examples/debug-dylib-oracle.
Stdlib only.
"""
import base64, io, os, re, shutil, subprocess, sys, tarfile, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PREFIX = re.compile(r"^[^\t]*\t[^\t]*\t\S+ ")


def pack(log, out):
    members, cur, buf = {}, None, []
    for line in open(log, errors="replace"):
        t = PREFIX.sub("", line.rstrip("\n")).replace("﻿", "")
        m = re.match(r"=====BEGIN bundle (.+?)=====$", t)
        if m and "%s" not in t: cur, buf = m.group(1), []; continue
        if cur and t.startswith("=====END bundle"):
            with tarfile.open(fileobj=io.BytesIO(base64.b64decode("".join(buf)))) as src:
                for ti in src.getmembers():
                    if ti.isdev() or ti.name.startswith("/") or ".." in ti.name.split("/"): raise SystemExit(f"{cur}: refused member {ti.name}")
                    members[f"{cur}/{ti.name}"] = (ti, src.extractfile(ti).read() if ti.isfile() else None)
            cur = None; continue
        # 9.INIX-585: stderr of the job can land inside a block (run 41118827174: `grep: stdout: Broken pipe`); only base64 lines belong to the tar
        if cur and re.fullmatch(r"[A-Za-z0-9+/=]+", t.strip()): buf.append(t.strip())
    if not members: raise SystemExit("no bundle blocks in the log")
    with open(out, "wb") as f, tarfile.open(fileobj=f, mode="w:xz", format=tarfile.PAX_FORMAT) as t:
        for name in sorted(members):
            ti, data = members[name]; n = tarfile.TarInfo(name)
            n.type, n.mode, n.linkname, n.mtime, n.uid, n.gid, n.uname, n.gname = ti.type, ti.mode, ti.linkname, 0, 0, 0, "", ""
            n.size = len(data) if data is not None else 0
            t.addfile(n, io.BytesIO(data) if data is not None else None)
    print(f"{out}: {len({k.split('/')[0] for k in members})} bundles, {len(members)} members")


def check(fixtures):
    total = 0
    for fx in fixtures:
        tmp = tempfile.mkdtemp(); bad = 0
        try:
            with tarfile.open(fx) as t: t.extractall(tmp, filter="tar")
            apps = sorted(os.path.join(tmp, d, a) for d in os.listdir(tmp) for a in os.listdir(os.path.join(tmp, d)) if a.endswith(".app"))
            for a in apps:
                r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "check.py"), a], capture_output=True, text=True)
                if r.returncode: bad += 1; print("check.py FAIL", os.path.relpath(a, tmp)); print(r.stdout[-2000:])
            r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "oracle.py"), "roundtrip", *apps], capture_output=True, text=True)
            last = (r.stdout.strip().splitlines() or ["(no output)"])[-1]
            if r.returncode: bad += 1; print(r.stdout[-3000:])
            bad += not apps; total += bad; print(f"{'FAIL' if bad else 'ok  '} {os.path.basename(fx)}: {len(apps)} Xcode bundles, roundtrip: {last}")
        finally: shutil.rmtree(tmp)
    return 1 if total else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["pack"] and len(a) == 3: pack(a[1], a[2])
    elif a[:1] == ["check"] and len(a) > 1: sys.exit(check(a[1:]))
    else: sys.exit(__doc__)
