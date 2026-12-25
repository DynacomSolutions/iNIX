#!/usr/bin/env python3 -I
"""Assert what `rcodesign print-signature-info` shows for Mach-O files signed by the codesign stand-in (3.INIX-166).

  codesign_assert.py --rcodesign BIN [--no-runtime-ok] [--flags LIST] [--requirement TEXT] [--constraints LIST] MACHO=ENTITLEMENTS.plist|none ...
Per file: the CodeDirectory flags include RUNTIME (unless --no-runtime-ok) and ADHOC; with --flags (3.INIX-188) they are exactly ADHOC plus the listed option names (host, hard, kill,
expires, library, runtime; `none` for no option) and --no-runtime-ok is moot; with --requirement (3.INIX-187) the designated requirement prints as TEXT, e.g. `identifier "t.g";`; with an entitlements file the signature embeds an entitlements blob and a DER
entitlements blob (slot 7) whose keys equal the file's keys; with `none` neither blob is present. with --constraints (3.INIX-222) exactly the listed DER constraint slots (8 to 11) exist and carry the keys of the given plists, `none` for no slot, and with --flags restrict and linker-signed are valid names (3.INIX-221). Prints `ok PATH` or `REJECT PATH: reason`; exit 1 on any rejection.
"""
import argparse, plistlib, re, subprocess, sys

def keys_of(d):
    """Plist keys at every depth, as the XML text shows them."""
    return [k for k, v in d.items()] + [x for v in d.values() if isinstance(v, dict) for x in keys_of(v)]


keys = lambda t: sorted(re.findall(r"<key>([^<]+)</key>", t))


NAMES = {"RESTRICT": "restrict", "LINKER_SIGNED": "linker-signed", "HOST": "host", "FORCE_HARD": "hard", "FORCE_KILL": "kill", "FORCE_EXPIRATION": "expires", "LIBRARY_VALIDATION": "library", "RUNTIME": "runtime"}


SLOTS = {"self": ("Self (8)", "launch_constraints_self", "launch_constraints_parent"), "parent": ("Parent (9)", "launch_constraints_parent", "launch_constraints_responsible"),
         "responsible": ("Responsible Process (10)", "launch_constraints_responsible", "library_constraints"), "library": ("Loaded Libraries (11)", "library_constraints", "cms")}


def check(info, ents=None, runtime=True, flags=None, requirement=None, constraints=None):
    """info: print-signature-info text of one Mach-O. ents: expected entitlement dict or None. flags: exact option names expected (set) or None. requirement: expected designated requirement text or None. constraints: {self|parent|responsible|library: plist dict or None} (3.INIX-222), exactly those DER constraint slots, with the plist's keys when given. Returns the list of problems."""
    bad = []
    m = re.search(r"flags: CodeSignatureFlags\(([^)]*)\)", info)
    fl = [x.strip() for x in m.group(1).split("|")] if m else []
    if not m: bad.append("no CodeDirectory")
    if m and "ADHOC" not in fl: bad.append(f"CodeDirectory flags {fl} lack ADHOC")
    if flags is not None and m and {NAMES.get(x, x) for x in fl if x != "ADHOC"} != flags: bad.append(f"CodeDirectory flags {fl} != ADHOC + {sorted(flags)}")
    if flags is None and runtime and m and "RUNTIME" not in fl: bad.append(f"CodeDirectory flags {fl} lack RUNTIME")
    sec = lambda a, b: (re.search(a + r":\n(.*?)(?=\n\s*" + b + r":)", info, re.S) or [None, ""])[1]
    plain, der = sec("entitlements_plist", "entitlements_der_plist"), sec("entitlements_der_plist", "cms")
    has_slot = lambda n: re.search(rf"slot: {n}\b", info) is not None
    if ents is None:
        if has_slot("Entitlements") or has_slot("DER Entitlements"): bad.append("entitlements present, none expected")
    else:
        want = sorted(ents)
        if not has_slot("Entitlements"): bad.append("no entitlements blob")
        elif keys(plain) != want: bad.append(f"entitlements keys {keys(plain)} != {want}")
        if not has_slot("DER Entitlements"): bad.append("no DER entitlements blob")
        elif keys(der) != want: bad.append(f"DER entitlements keys {keys(der)} != {want}")
    if requirement is not None:
        dr = re.search(r"designated\(3\): \d+: (.*)", info)
        if not dr or dr.group(1).strip("' ") != requirement: bad.append(f"designated requirement {dr and dr.group(1)!r} != {requirement!r}")
    if constraints is not None:
        for name, (slot, a, _) in SLOTS.items():
            has = f"slot: DER Launch Constraints on {slot}" in info
            if has != (name in constraints): bad.append(f"{name} constraint slot {'present' if has else 'absent'}, expected the opposite")
            elif has and constraints[name] is not None:
                want = sorted(keys_of(constraints[name]) + ["ccat", "comp", "reqs", "vers"]); got = keys(sec(a, r"(?:launch_constraints_\w+|library_constraints|cms)"))
                if got != want: bad.append(f"{name} constraint keys {got} != {want}")
    return bad


def main(argv):
    ap = argparse.ArgumentParser(); ap.add_argument("--rcodesign", required=True); ap.add_argument("--no-runtime-ok", action="store_true"); ap.add_argument("--flags"); ap.add_argument("--requirement"); ap.add_argument("--constraints", help="comma list of self, parent, responsible, library, each optionally =PLIST; `none` for no constraint slot"); ap.add_argument("pairs", nargs="+")
    a = ap.parse_args(argv); rc = 0
    cons = None if a.constraints is None else {k: (plistlib.load(open(v, "rb")) if v else None) for k, _, v in (x.partition("=") for x in a.constraints.split(",") if x != "none")}
    for pair in a.pairs:
        path, _, ef = pair.rpartition("=")
        r = subprocess.run([a.rcodesign, "print-signature-info", path], capture_output=True, text=True)
        bad = [f"rcodesign: {r.stderr.strip().splitlines()[-1] if r.stderr.strip() else r.returncode}"] if r.returncode else check(r.stdout, None if ef == "none" else plistlib.load(open(ef, "rb")), not a.no_runtime_ok,
                                                                                                                      None if a.flags is None else set(a.flags.split(",")) - {"none"}, a.requirement, cons)
        print(("ok " + path) if not bad else f"REJECT {path}: " + "; ".join(bad)); rc |= bool(bad)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
