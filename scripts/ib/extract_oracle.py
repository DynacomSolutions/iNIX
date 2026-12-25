#!/usr/bin/env python3
"""Extract the files printed by ib-oracle.yml (text and base64 marker blocks) from a `gh run view --log` dump."""
import base64, os, re, sys

def extract(log_text, outdir):
    n = 0
    cur = None
    buf = []
    for line in log_text.splitlines():
        line = re.sub(r"^[^\t]*\t[^\t]*\t\S*Z ", "", line.lstrip("﻿"))
        line = re.sub(r"^\S*Z ", "", line) if re.match(r"^\d{4}-\S*Z ", line) else line
        m = re.match(r"^=====(BEGIN|BEGIN-B64) (\S.*?)=====$", line)  # 3.INIX-570: a path may hold spaces (a storyboard identifier)
        if m and cur is None:
            cur = (m.group(1), m.group(2)); buf = []; continue
        if cur and line == f"=====END{'-B64' if cur[0] == 'BEGIN-B64' else ''} {cur[1]}=====":
            path = os.path.join(outdir, cur[1])
            if ".." in cur[1].split("/") or cur[1].startswith("/"):
                raise ValueError(cur[1])
            os.makedirs(os.path.dirname(path), exist_ok=True)
            data = base64.b64decode("".join(buf)) if cur[0] == "BEGIN-B64" else ("\n".join(buf).rstrip("\n") + "\n").encode()
            open(path, "wb").write(data); n += 1; cur = None; continue
        if cur:
            buf.append(line)
    return n

if __name__ == "__main__":
    print(extract(open(sys.argv[1], encoding="utf-8", errors="replace").read(), sys.argv[2]), "files")
