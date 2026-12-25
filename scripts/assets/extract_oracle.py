#!/usr/bin/env python3
"""Split an actool-oracle job log (gh run view RUN --log > FILE) into files: extract_oracle.py LOG OUTDIR. Assets.car.b64 blocks are decoded."""
import base64, os, re, sys
log, out = sys.argv[1:3]; cur = None; buf = []; n = 0
for line in open(log, errors="replace"):
    line = re.sub(r"^[^\t]*\t[^\t]*\t\ufeff?\d{4}-\S+Z ", "", line.rstrip("\n"))
    if (m := re.fullmatch(r"=====BEGIN (.*)=====", line)): cur, buf = m.group(1), []; continue
    if cur and re.fullmatch(r"=====END .*=====", line):
        p = os.path.join(out, cur[:-4] if cur.endswith(".b64") else cur); os.makedirs(os.path.dirname(p), exist_ok=True)
        data = base64.b64decode("".join(buf)) if cur.endswith(".b64") else ("\n".join(buf) + "\n").encode()
        if cur.endswith(".b64"): p = p.replace("Assets.car", "car/Assets.car")
        os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "wb").write(data); n += 1; cur = None; continue
    if cur is not None: buf.append(line)
print(n, "files")
