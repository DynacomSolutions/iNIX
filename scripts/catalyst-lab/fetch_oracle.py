#!/usr/bin/env python3 -I
"""10.INIX-544: unpack the files that vm_probe.sh and vm_icns.sh print between markers (base64) from the log of a workflow run.

  fetch_oracle.py RUN_ID OUTDIR [--repo OWNER/NAME]
Writes every file (checked against the sha256 and size in its marker) into OUTDIR and the sanitised log (base64 and runner paths removed) as OUTDIR/log.txt. Needs `gh`.
"""
import base64, hashlib, os, re, subprocess, sys

def main(a):
    run, out = a[:2]; repo = a[a.index("--repo") + 1] if "--repo" in a else "DynacomSolutions/iNIX"
    t = subprocess.run(["gh", "run", "view", run, "--repo", repo, "--log"], capture_output=True, text=True, check=True).stdout
    t = "\n".join(re.sub(r"^[^\t]*\t[^\t]*\t\ufeff?[0-9T:.\-]+Z ", "", l) for l in t.splitlines()); os.makedirs(out, exist_ok=True); n = 0
    for m in re.finditer(r"=====BEGIN-FILE (\S+) (\w+) (\d+)=====\n(.*?)=====END-FILE", t, re.S):
        name, sha, size, body = m.groups(); b = base64.b64decode("".join(body.split()))
        if len(b) != int(size) or hashlib.sha256(b).hexdigest() != sha: raise SystemExit(f"{name}: size or sha256 does not match its marker")
        open(os.path.join(out, name), "wb").write(b); n += 1
    t = re.sub(r"/Users/[^/\s]+/[^/\s]+/_work/_temp", "$TMP", re.sub(r"(=====BEGIN-FILE [^\n]*=====\n).*?(=====END-FILE)", r"\1(base64 omitted)\n\2", t, flags=re.S))
    i = t.find("=== INIX-544 HOST"); open(os.path.join(out, "log.txt"), "w").write((t[i:] if i >= 0 else t).rstrip() + "\n"); print(out, n, "files")

if __name__ == "__main__": main(sys.argv[1:])
