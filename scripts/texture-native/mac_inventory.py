#!/usr/bin/env python3
"""4.INIX-584: checks docs/research/inix-584-texture-mac-inventory.json against the two oracle workflows, the committed fixtures and the runner manifest.
9.INIX-595 retired both workflows: a missing workflow skips the selector cross-check, and every entry must still be fixture-only with its fixtures and consumers.

  mac_inventory.py        exit 1 when a texture selector of apple-tools-oracle.yml or actool-oracle.yml is not listed, a fixture path is missing or empty, a consumer cell does not exist,
                          or a status is not fixture-only / capture-pending with a run id
Standard library only."""
import json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
INV = os.path.join(ROOT, "docs/research/inix-584-texture-mac-inventory.json")
WF = ["apple-tools-oracle.yml", "actool-oracle.yml"]
SEL = re.compile(r"(inputs\.mode == '(texture[a-z0-9-]*)'|startsWith\(inputs\.mode, '(texture[a-z0-9-]*)'\)|inputs\.scope == '(texture[0-9a-z]*)')")


def selectors(wf):
    """The texture selectors of a workflow, normalised to the text of the inventory."""
    out = set()
    path = os.path.join(ROOT, ".github/workflows", wf)
    if not os.path.exists(path): return None  # 9.INIX-595: workflow retired with the Mac runners
    for l in open(path, encoding="utf-8"):
        if not l.lstrip().startswith("if:"): continue
        for m in SEL.finditer(l):
            if m.group(2): out.add(f"inputs.mode == '{m.group(2)}'")
            elif m.group(3): out.add(f"startsWith(inputs.mode, '{m.group(3)}')")
            else: out.add(f"inputs.scope == '{m.group(4)}'")
    return out


def nonempty(p):
    p = os.path.join(ROOT, p)
    return os.path.isfile(p) and os.path.getsize(p) > 0 or os.path.isdir(p) and any(os.scandir(p))


def main():
    inv = json.load(open(INV)); cells = {c["id"] for c in json.load(open(os.path.join(ROOT, "scripts/runner/manifest.json")))["cells"]}; bad = []
    listed = {(e["workflow"], e["selector"]) for e in inv["entries"]}
    sel = {wf: selectors(wf) for wf in WF}
    for wf in WF:
        for s in sorted(sel[wf] or ()):
            if (wf, s) not in listed: bad.append(f"{wf}: texture selector `{s}` is not in the inventory")
    for e in inv["entries"]:
        if sel.get(e["workflow"]) is not None and (e["workflow"], e["selector"]) not in {(w, s) for w in WF for s in sel[w] or ()}: bad.append(f"{e['id']}: selector `{e['selector']}` is not in {e['workflow']}")
        if sel.get(e["workflow"]) is None and e["status"] != "fixture-only": bad.append(f"{e['id']}: {e['workflow']} is retired, so the status must be fixture-only")
        if e["status"] != "fixture-only" and not (e["status"].startswith("capture-pending:") and e["status"].split(":", 1)[1].strip()): bad.append(f"{e['id']}: status {e['status']!r}")
        for x in e["xcode"]:
            fx = e["fixtures"].get(x) or []
            if not fx: bad.append(f"{e['id']}: no fixture for Xcode {x}")
            for p in fx:
                if not nonempty(p): bad.append(f"{e['id']}: fixture {p} missing or empty")
        for c in e["consumers"]:
            if c not in cells: bad.append(f"{e['id']}: consumer cell {c} is not in the manifest")
    for b in bad: print("FAIL", b, file=sys.stderr)
    n = len(inv["entries"]); print(f"mac inventory: {n} texture scopes, all fixture-only, {len(inv['remaining_mac_dependencies'])} remaining dependencies listed" if not bad else "mac inventory inconsistent")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
