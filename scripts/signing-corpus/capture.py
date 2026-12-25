#!/usr/bin/env python3
"""10.INIX-590: what Apple's tools say about every input of the signing-verdict corpus. Runs only on a macOS host (workflow codesign-verify-inix-590.yml). Python 3.9.

  capture.py --expect INPUTS.json --out FILE

Rebuilds the inputs (inputs.py), refuses to go on if one tree hash differs from INPUTS.json (the Linux side hashed the same bytes), then per input records
`codesign --verify --deep --strict -vvv`, `codesign -dvv` (the Signature, Authority, flags and Identifier lines) and `spctl --assess --type execute -vv`: exit code and the output lines.
The result is printed gzipped and base64 encoded between INIX-590-JSON markers (the runner registers no artefacts). Nothing is uploaded and no Apple account is used.
"""
import argparse, base64, gzip, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import inputs


def sh(*a, timeout=300):
    try: p = subprocess.run(a, capture_output=True, text=True, timeout=timeout); return p.returncode, (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired: return 124, "timed out"


def keep(out, tmp):
    return [l.replace(tmp, "<tmp>") for l in out.splitlines() if l.strip()][:12]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--expect", required=True); ap.add_argument("--out", required=True); ap.add_argument("--have", help="a verdict file of an earlier run: only inputs missing from it are captured, and its verdicts are kept"); a = ap.parse_args()
    expect = json.load(open(a.expect))["inputs"]; tmp = tempfile.mkdtemp(prefix="inix590-"); res = {}
    try:
        built = inputs.build(tmp)
        bad = sorted(k for k, v in built.items() if k not in expect or expect[k]["tree_sha256"] != v[1]) + sorted(set(expect) - set(built))
        if bad: sys.exit("input trees differ from the frozen ones: %s" % bad[:10])
        have = json.load(open(a.have))["verdicts"] if a.have and os.path.isfile(a.have) else {}
        res.update(have)
        for i, (app, h, note) in built.items():
            if i in have: continue
            r = res[i] = {}
            rc, out = sh("codesign", "--verify", "--deep", "--strict", "-vvv", app); r["verify"] = {"exit": rc, "lines": keep(out, tmp)}
            rc, out = sh("codesign", "-dvv", app)
            r["display"] = {"exit": rc, "lines": [l for l in keep(out, tmp) if l.split("=")[0] in ("Identifier", "Signature", "Authority", "TeamIdentifier", "CodeDirectory v", "Format", "Info.plist entries", "Sealed Resources") or l.startswith("CodeDirectory")]}
            rc, out = sh("spctl", "--assess", "--type", "execute", "-vv", app); r["spctl"] = {"exit": rc, "lines": keep(out, tmp)}
            print("captured", i, r["verify"]["exit"], r["spctl"]["exit"], flush=True)
    finally: shutil.rmtree(tmp, ignore_errors=True)
    doc = {"host": sh("sw_vers", "-productVersion")[1], "xcode": sh("xcodebuild", "-version")[1].replace("\n", " "), "verdicts": res}
    json.dump(doc, open(a.out, "w"), indent=1, sort_keys=True)
    blob = base64.b64encode(gzip.compress(json.dumps(doc, sort_keys=True).encode())).decode()
    print("=====INIX-590-JSON-BEGIN=====")
    for k in range(0, len(blob), 200): print(blob[k:k + 200])
    print("=====INIX-590-JSON-END=====")


if __name__ == "__main__": main()
