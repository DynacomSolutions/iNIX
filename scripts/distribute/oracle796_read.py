#!/usr/bin/env python3
"""10.INIX-796: read the log of oracle796.sh. Decodes the Finder-made reference .DS_Store (DSREF796) and our fixture's .DS_Store, prints every record of both
side by side (plists decoded, aliases parsed), and writes each screenshot block (SHOT796 full, window; PNG) to PREFIX-full.png and PREFIX-window.png. A short summary of the session, window, shot and finder lines comes first.

  python3 -I scripts/distribute/oracle796_read.py LOG PREFIX
"""
import base64, os, plistlib, re, sys

HERE = os.path.dirname(os.path.realpath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(os.path.dirname(HERE), "gatekeeper"))
import dsstore  # noqa: E402


def section(text, name, kind=""):
    m = re.search(r"=== %s BEGIN%s\n(.*?)\n=== %s END" % (name, (" " + kind) if kind else "", name), text, re.S)
    return base64.b64decode("".join(m[1].split())) if m else None


def show(v):
    if isinstance(v, bytes) and v[:6] == b"bplist":
        d = plistlib.loads(v); al = d.get("backgroundImageAlias") if isinstance(d, dict) else None
        if al: d = dict(d, backgroundImageAlias={k: x for k, x in dsstore.parse_alias(al).items() if k != "tags"})
        return d
    return v.hex() if isinstance(v, bytes) and len(v) > 4 else v


def rows(data):
    return {f"{n} {c.decode()}": show(v) for n, c, _t, v in dsstore.read(data)}


def ours():
    import dmg_read, tempfile, shutil
    w = tempfile.mkdtemp(prefix="inix796-o-")
    try:
        dmg_read.extract_volume(dmg_read.hfs_partition(os.path.join(HERE, "fixtures/layout796.dmg")), w); return open(os.path.join(w, ".DS_Store"), "rb").read()
    finally: shutil.rmtree(w, ignore_errors=True)


def main(argv):
    if len(argv) != 2: print(__doc__); return 2
    text = open(argv[0], encoding="utf-8", errors="replace").read(); ref = section(text, "DSREF796")
    for l in text.splitlines():
        if l.split(":", 1)[0] in ("os", "session", "window", "windows", "window pick", "shot full", "shot window", "open exit", "windows exit", "verify", "fsck exit", "finder", "control", "attach exit", "finder exit", "control exit"): print(l)
    mine = rows(ours()); theirs = rows(ref) if ref else {}
    for k in sorted(set(mine) | set(theirs)):
        print(f"--- {k}\n  ours:   {mine.get(k, '(none)')}\n  finder: {theirs.get(k, '(none)')}")
    for kind in ("full", "window"):
        shot = section(text, "SHOT796", kind)
        if shot: open(f"{argv[1]}-{kind}.png", "wb").write(shot); print(f"screenshot {kind}: {argv[1]}-{kind}.png ({len(shot)} bytes)")
        else: print(f"screenshot {kind}: none in the log")
    return 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
