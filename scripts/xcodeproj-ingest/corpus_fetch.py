#!/usr/bin/env python3
"""4.INIX-538: fetch the corpus oracle captures of an xcodebuild-oracle run (suite corpus) into ORACLE_DIR for corpus_compare.py.

  corpus_fetch.py RUN_ID ORACLE_DIR [--repo OWNER/NAME]
Reads every successful job's full log with `gh api .../actions/jobs/<id>/logs` (`gh run view --log` cuts long logs) and decodes the
gzip+base64 files corpus_oracle.py prints between =====BEGIN/END markers.
"""
import base64, gzip, json, os, re, subprocess, sys

a = sys.argv[1:]
repo = a[a.index("--repo") + 1] if "--repo" in a else "DynacomSolutions/iNIX"
run, out = a[0], a[1]
os.makedirs(out, exist_ok=True)
lines = subprocess.run(["gh", "api", "--paginate", "repos/%s/actions/runs/%s/jobs?per_page=100" % (repo, run), "-q", ".jobs[]|[.id,.conclusion,.name]|@json"],
                       capture_output=True, text=True, check=True).stdout.splitlines()
jobs = [json.loads(x) for x in lines if x]
n = 0
for jid, concl, name in jobs:
    if concl != "success": print("skip", name, concl); continue
    log = subprocess.run(["gh", "api", "--allow-escape-sequences", "repos/%s/actions/jobs/%d/logs" % (repo, jid)], capture_output=True, text=True, check=True).stdout
    cur = None
    for raw in log.splitlines():
        line = re.sub(r"^\S+Z ", "", raw.lstrip("﻿"))
        m = re.fullmatch(r"=====BEGIN (.+)=====", line)
        if m: cur, buf = m.group(1), []; continue
        if cur and line == "=====END %s=====" % cur:
            open(os.path.join(out, cur), "wb").write(gzip.decompress(base64.b64decode("".join(buf)))); n += 1; cur = None
        elif cur: buf.append(line.strip())
print(n, "files from", len(jobs), "jobs")
