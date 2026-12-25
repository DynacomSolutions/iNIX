#!/usr/bin/env python3 -I
"""Unpack the files `apple-tools-oracle.yml` (mode texture, 4.INIX-409) printed between markers from a `gh run view --log` dump.

  texture_oracle_extract.py LOG OUTDIR     writes OUTDIR/tex (the tex.tgz.b64 section unpacked: NAME.ktx2, NAME.log, results.txt), OUTDIR/actool/... (text files as printed, Assets.car.b64 decoded)
  texture_oracle_extract.py --self-test
The step output before the first marker (tool versions, `xcrun --find`, the case results) goes to OUTDIR/job.log.
"""
import base64, io, os, re, sys, tarfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "../appletools"))
from extract_oracle import strip


def extract(text, out):
    cur, buf, n, job = None, [], 0, []
    os.makedirs(out, exist_ok=True)
    for raw in text.splitlines():
        line = strip(raw)
        m = re.fullmatch(r"=====BEGIN (.+)=====", line)
        if m and cur is None: cur, buf = m.group(1), []; continue
        if cur and line == f"=====END {cur}=====":
            rel = os.path.normpath(cur)
            if rel.startswith("..") or os.path.isabs(rel): raise ValueError(cur)
            if rel.endswith(".b64"):
                data = base64.b64decode("".join(buf))
                if rel == "tex.tgz.b64":
                    with tarfile.open(fileobj=io.BytesIO(data)) as t:
                        for member in t.getmembers():
                            if not (member.isfile() or member.isdir()) or member.name.startswith(("/", "..")) or ".." in member.name.split("/"): raise ValueError(member.name)
                        t.extractall(out, filter="data")
                    n += 1; cur = None; continue
                rel = rel[:-4]
            else:
                data = ("\n".join(buf)).encode()
            path = os.path.join(out, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "wb").write(data)
            n, cur = n + 1, None
        elif cur: buf.append(line.strip() if cur.endswith(".b64") else line)
        else: job.append(line)
    open(os.path.join(out, "job.log"), "w").write("\n".join(job) + "\n")
    return n


def self_test():
    import tempfile
    tar = io.BytesIO()
    with tarfile.open(fileobj=tar, mode="w:gz") as t:
        d = tarfile.TarInfo("tex"); d.type = tarfile.DIRTYPE; t.addfile(d)  # tar -C out -czf out.tgz tex lists the directory first
        i = tarfile.TarInfo("tex/results.txt"); i.size = 8; t.addfile(i, io.BytesIO(b"a rc=0\n\n"))
    text = "step\t2026Z x\n" + "=====BEGIN tex.tgz.b64=====\n" + base64.b64encode(tar.getvalue()).decode() + "\n=====END tex.tgz.b64=====\n" + \
           "=====BEGIN actool/g1/log.txt=====\nline 1\nline 2\n=====END actool/g1/log.txt=====\n=====BEGIN actool/g1/Assets.car.b64=====\nAAEC\n=====END actool/g1/Assets.car.b64=====\n"
    with tempfile.TemporaryDirectory() as d:
        assert extract(text, d) == 3
        assert open(f"{d}/tex/results.txt").read().startswith("a rc=0")
        assert open(f"{d}/actool/g1/log.txt").read() == "line 1\nline 2"
        assert open(f"{d}/actool/g1/Assets.car", "rb").read() == b"\0\1\2"
        try: extract("=====BEGIN ../x=====\nq\n=====END ../x=====\n", d); raise AssertionError("expected refusal")
        except ValueError: pass
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif len(sys.argv) == 3: print(extract(open(sys.argv[1], encoding="utf-8", errors="replace").read(), sys.argv[2]), "files")
    else: sys.exit(__doc__)
