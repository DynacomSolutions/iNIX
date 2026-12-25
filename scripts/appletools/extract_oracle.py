#!/usr/bin/env python3
"""Extract the base64 files printed by apple-tools-oracle.yml from a `gh run view --log` dump: extract_oracle.py <log> <outdir>"""
import base64, os, re, sys


def strip(line):
    line = line.lstrip("﻿")
    line = re.sub(r"^[^\t]*\t[^\t]*\t", "", line)
    return re.sub(r"^\S+Z ", "", line)


def neutral(b):
    """AIR files embed the absolute source path of the runner; replace the directory with x characters of the same length (offsets and sizes stay valid)."""
    return re.sub(rb"/Users/[ -~]*?/(?=[\w.-]+\.metal)", lambda m: b"/" + b"x" * (len(m.group(0)) - 1), b)


def sections(text, outdir, names):
    """Write the lines between `=== BEGIN <name>` and `=== END <name>` (a log section of the workflow) to <outdir>/<name>.txt."""
    got, cur, buf = 0, None, []
    for raw in text.splitlines():
        line = strip(raw)
        if cur is None:
            m = re.fullmatch(r"=== BEGIN (\S+)", line)
            if m and m.group(1) in names: cur, buf = m.group(1), []
        elif line == f"=== END {cur}":
            os.makedirs(outdir, exist_ok=True)
            with open(os.path.join(outdir, cur + ".txt"), "w") as f: f.write("".join(l + "\n" for l in buf))
            got, cur = got + 1, None
        else:
            buf.append(line)
    return got


def extract(text, outdir):
    n, cur, buf = 0, None, []
    for raw in text.splitlines():
        line = strip(raw)
        m = re.fullmatch(r"=====BEGIN (.+)=====", line)
        if m and cur is None:
            cur, buf = m.group(1), []
            continue
        if cur and line == f"=====END {cur}=====":
            rel = os.path.normpath(cur)
            if rel.startswith("..") or os.path.isabs(rel):
                raise ValueError(cur)
            path = os.path.join(outdir, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(neutral(base64.b64decode("".join(buf))))
            n, cur = n + 1, None
        elif cur:
            buf.append(line.strip())
    return n


if __name__ == "__main__":
    text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
    print(extract(text, sys.argv[2]), "files,", sections(text, os.path.join(sys.argv[2], "logs"), {"load-apple-built", "load-linux-built", "hashlab"}), "log sections")
