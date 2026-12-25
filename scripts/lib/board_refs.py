"""Read rows of TASKS.md by a row reference, old or new. Import with sys.path pointing at scripts/lib.

The board renumbered its rows (PR 1144): the old id `INIX-nnn` became a numeric id, and the note of the new row says `Was INIX-nnn.`.
Evidence files, coverage manifests and docs still name the old reference `<epic>.INIX-nnn`. A reference resolves to a row in three forms:
  `E.INIX-nnn` and `INIX-nnn`  the old id: the row whose id cell is that id, or whose notes say `Was INIX-nnn.`; `E.` limits it to epic E
  `E.nnn` and `nnn`            the numeric id of a row
The old id alone can name two rows (INIX-922 and INIX-939 each exist in epics 10 and 14), so give the epic when it is known.
A reference that no row holds resolves to nothing. This file never guesses.
"""
import os
import re

EPIC = re.compile(r"^## (\d+)\. ")
ROW = re.compile(r"^\| (INIX-\d+|\d+) \|(.*)$")
WAS = re.compile(r"\bWas (INIX-\d+)\b")
STATUS = re.compile(r"^\| \S+ \| .*? \| (\w+) \|")
REF = re.compile(r"^(?:(\d+)\.)?(INIX-\d+|\d+)$")


def load(repo):
    return open(os.path.join(repo, "TASKS.md"), encoding="utf-8").read()


def load_optional(repo):
    """Read TASKS.md when present, or None after the root board was retired to Momento."""
    path = os.path.join(repo, "TASKS.md")
    if not os.path.isfile(path):
        return None
    return open(path, encoding="utf-8").read()


def valid_ref(ref):
    """True when `ref` has the syntax of a legacy board row (`E.INIX-nnn`, `INIX-nnn`, `E.nnn`, `nnn`) or Momento id (`mo-xxxxxx`)."""
    s = str(ref).strip()
    return bool(REF.match(s) or re.fullmatch(r"mo-[0-9a-z]+", s))


def rows(text):
    """Every table row of the board as a dict: epic, id, old (the old ids it answers to), status, line."""
    out, epic = [], None
    for line in text.splitlines():
        m = EPIC.match(line)
        if m:
            epic = m.group(1)
            continue
        m = ROW.match(line)
        if not m or epic is None:
            continue
        old = set(WAS.findall(line))
        if m.group(1).startswith("INIX-"):
            old.add(m.group(1))
        st = STATUS.match(line)
        out.append({"epic": epic, "id": m.group(1), "old": old, "status": st.group(1) if st else "", "line": line})
    return out


def find(text, ref):
    """The row a reference names, or None. `ref` is `E.INIX-nnn`, `INIX-nnn`, `E.nnn` or `nnn`."""
    m = REF.match(str(ref).strip())
    if not m:
        return None
    epic, ident = m.groups()
    for r in rows(text):
        if epic is not None and r["epic"] != epic:
            continue
        if ident.startswith("INIX-"):
            if ident in r["old"]:
                return r
        elif r["id"] == ident:
            return r
    return None


def exists(text, ref):
    if text is None:
        return valid_ref(ref)
    return find(text, ref) is not None


def statuses(text):
    """qualified reference -> status, for both forms of every row: `E.INIX-nnn` (when the row has an old id) and `E.nnn`."""
    out = {}
    for r in rows(text):
        out["%s.%s" % (r["epic"], r["id"])] = r["status"]
        for o in r["old"]:
            out["%s.%s" % (r["epic"], o)] = r["status"]
    return out
