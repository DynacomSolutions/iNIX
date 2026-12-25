#!/usr/bin/env python3 -I
"""3.INIX-300: turn the log of scripts/signing/vm_codesign_constraints.sh (Apple's codesign on mac-vm-apple) into scripts/swiftbuild/standins/constraint-oracle.json.

  constraint_oracle.py LOG OUT      (LOG: the text between the INIX-300 result markers)
  constraint_oracle.py --probes LOG OUT   (3.INIX-404: LOG is the text between the INIX-404 result markers of vm_constraint_array.py; the `PROBE` and `KEY` lines are merged into OUT as cases `a404:N`
                                           that carry their plist, so no copy of the plists is kept in constraint_cases.py. The Launch verdict is that of signing with --launch-constraint-self.)
Per case name: for the Launch category (`--launch-constraint-self`, or `--validate-constraint` for a probe) and the Library category (`--library-constraint`), whether Apple's validator
accepted the plist (`--enforce-constraint-validity` exit 0), its first LWCR error code and context, and the DER blob it wrote for the self constraint (hex, absent when none).
"""
import json, re, sys

def verdict(msg):
    """One verdict field of a vm_constraint_array.py line: `ok`, `Error text, Context: path`, or the `rc=1 ...` text of a signing failure that has no LWCR error."""
    if msg == "ok": return {"ok": True}
    m = re.match(r"(.*?)(?:, Context: (.*))?$", msg, re.S)
    return {"ok": False, "error": m.group(1) if not msg.startswith("rc=") else "signing failed", "context": (m.group(2) or "").strip() if not msg.startswith("rc=") else msg}


def probes(log, out):
    """Merge the probes of the INIX-404 log into OUT (see the module doc)."""
    ev = json.load(open(out)); cases = {k: v for k, v in ev["cases"].items() if not k.startswith("a404:")}; seen = {}
    for l in open(log, errors="replace"):
        if not (m := re.match(r"(PROBE|KEY \S+) (.*?) launch='(.*?)' self='(.*?)' library='(.*)'$", l.rstrip("\n"))): continue
        plist, self_, lib = (m.group(2) if m.group(1) == "PROBE" else json.dumps({m.group(1)[4:]: json.loads(m.group(2))})), m.group(4), m.group(5)
        if plist in seen: continue
        seen[plist] = {"plist": plist, "launch": verdict(self_), "library": verdict(lib), "validate": verdict(m.group(3))}
    cases.update({f"a404:{i}": v for i, v in enumerate(seen.values())})
    ev["cases"] = cases; json.dump(ev, open(out, "w"), indent=1, sort_keys=True); print(f"{len(seen)} probes merged -> {out}")


def main(log, out):
    cases, build = {}, ""
    for l in open(log, errors="replace"):
        l = re.sub(r"\x1b\[[0-9;]*m", "", l.rstrip("\n"))
        if l.startswith("BuildVersion:"): build = l.split()[-1]
        if m := re.match(r"VALIDATE (\S+) rc=(\d+) msg='(.*)'$", l):
            e = re.search(r'Code=(\d+) \\?"Error: ([^,"]*)(?:, Context: ([^"\\]*))?', m.group(3))
            cases.setdefault(m.group(1), {})["launch"] = {"ok": not e, **({"code": int(e.group(1)), "error": e.group(2), "context": (e.group(3) or "").strip()} if e else {})}
        elif m := re.match(r"CASE (\S+) (self|library) enforce=(\d) rc=(\d+) err='(.*)' der=(\w*)$", l):
            n, kind, enf, rc, err, der = m.groups(); c = cases.setdefault(n, {}); k = "launch" if kind == "self" else "library"
            if enf == "1":
                e = re.match(r"(\d+):Error: ([^,]*)(?:, Context: (.*))?$", err)
                c[k] = {"ok": rc == "0", **({"code": int(e.group(1)), "error": e.group(2), "context": (e.group(3) or "").strip()} if e else {"error": err} if rc != "0" else {})}
            elif kind == "self" and rc == "0" and der: c["der"] = der
    for n, c in cases.items():  # a plist Apple cannot read at all has no verdict from the validator, only the read error
        for k in ("launch", "library"):
            if k in c and "error" in c[k] and "code" not in c[k]: c[k]["ok"] = False
    json.dump({"source": f"Apple codesign, macOS 26.0 build {build} / Xcode 26.0 on mac-vm-apple, workflow codesign-verify.yml scope constraints-inix-300 (3.INIX-300)", "cases": cases}, open(out, "w"), indent=1, sort_keys=True)
    print(f"{len(cases)} cases -> {out}")

if __name__ == "__main__": probes(*sys.argv[2:4]) if sys.argv[1] == "--probes" else main(*sys.argv[1:3])
