#!/usr/bin/env python3
"""4.INIX-503: pack the Icon Composer probe runs of the actool oracle (scope icon503, make_icons_503.py) into one file per Xcode version.
  make_evidence_503.py EXTRACTED_DIR... OUT.json.gz     (EXTRACTED_DIR: extract_oracle.py output of the job log; per probe exit.txt, partial.plist, dump.jsonl, actool.log)
Writes {probe: {exit, partial (text), warnings (actool.log lines that name the icon), dump: [lines of make_icons_503.py dump]}}; the tests read it with load()."""
import gzip, json, os, re, sys

def pack(src):
    out = {}
    for p in sorted(os.listdir(src)):
        d = os.path.join(src, p)
        if not os.path.isdir(d) or not os.path.exists(os.path.join(d, "exit.txt")): continue
        rd = lambda n: open(os.path.join(d, n), errors="replace").read() if os.path.exists(os.path.join(d, n)) else ""
        warn = [re.sub(r"^\S*?/(out|work)/", r"\1/", l) for l in rd("actool.log").splitlines() if re.search(r"warning|error", l, re.I) and "objc[" not in l]
        if not os.path.exists(os.path.join(d, "dump.jsonl")) and not os.path.exists(os.path.join(d, "actool.log")): continue
        out[p] = {"exit": rd("exit.txt").strip(), "partial": rd("partial.plist"), "warnings": warn, "dump": [json.loads(l) for l in rd("dump.jsonl").splitlines() if l.strip()]}
    return out

def load(path): return json.load(gzip.open(path, "rt"))

if __name__ == "__main__":
    if len(sys.argv) < 3: sys.exit(__doc__)
    r = {}
    if os.path.exists(sys.argv[-1]): r = load(sys.argv[-1])  # 4.INIX-509: several runs merge into one file; a later directory replaces a probe of the same name
    for d in sys.argv[1:-1]: r.update(pack(d))
    gzip.open(sys.argv[-1], "wt", compresslevel=9).write(json.dumps(r, sort_keys=True)); print(len(r), "probes")
