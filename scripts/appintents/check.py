#!/usr/bin/env python3
"""Check a Metadata.appintents folder in an app or appex bundle (INIX-139). Used beside scripts/bundle/check.py, which it does not change.

  python3 -I scripts/appintents/check.py BUNDLE.app [--executable BIN]
Rules come from the Xcode 27.0 oracle output (golden fixtures and public IPAs): placement, version.json, extract.actionsdata keys, every action and
App Shortcut cross-reference, and, with --executable, that each mangled type name occurs in the Mach-O (what Shortcuts resolves at run time).
Exit 1 and one line per problem on failure.
"""
import glob, json, os, sys

TOP = ["actions", "assistantEntities", "assistantIntentNegativePhrases", "assistantIntents", "autoShortcuts", "entities",
       "enums", "generator", "negativePhrases", "queries", "shortcutTileColor", "version"]
ACTION = ["identifier", "fullyQualifiedTypeName", "mangledTypeName", "title", "parameters", "availabilityAnnotations", "openAppWhenRun"]


def locate(bundle):
    """iOS-style flat bundle, or macOS Contents/Resources."""
    for rel in ("Metadata.appintents", "Contents/Resources/Metadata.appintents"):
        if os.path.isdir(os.path.join(bundle, rel)):
            return os.path.join(bundle, rel)


def walk(x, key):
    """Every value stored under `key` anywhere in x."""
    if isinstance(x, dict):
        for k, v in x.items():
            if k == key:
                yield v
            yield from walk(v, key)
    elif isinstance(x, list):
        for v in x:
            yield from walk(v, key)


def dependencies(bundle):
    """Entity and enum names of the frameworks embedded in the bundle (INIX-251): an app's actions may use an entity or enum that its framework declares."""
    ents, enums = set(), set()
    for f in glob.glob(os.path.join(bundle, "Frameworks", "*", "Metadata.appintents", "extract.actionsdata")):
        try:
            j = json.load(open(f, "rb"))
        except (OSError, ValueError):
            continue
        ents |= set(j.get("entities") or {}); enums |= {e.get("identifier") for e in j.get("enums") or []}
    return ents, enums


def refs(d, blob, deps=(set(), set())):
    """Entities, queries and enums (INIX-204): keys, cross references, mangled names. Rules from Xcode 27.0 beta and 26.x public-app output."""
    errs = []; ents, qs, enums = d.get("entities") or {}, d.get("queries") or {}, d.get("enums") or []
    for k, e in ents.items():
        if e.get("typeName") != k or not str(e.get("fullyQualifiedTypeName", "")).endswith("." + k):
            errs.append(f"entity {k}: typeName {e.get('typeName')} / {e.get('fullyQualifiedTypeName')} do not match its key")
        if e.get("defaultQueryIdentifier") not in {q.get("fullyQualifiedIdentifier") for q in qs.values()}:
            errs.append(f"entity {k}: defaultQueryIdentifier {e.get('defaultQueryIdentifier')} is no query")
    for k, q in qs.items():
        if q.get("identifier") != k:
            errs.append(f"query {k}: identifier {q.get('identifier')} differs from its key")
        if q.get("entityType") not in ents:
            errs.append(f"query {k}: entityType {q.get('entityType')} is no entity")
        if q.get("capabilities", 0) & 66 != 66:
            errs.append(f"query {k}: capabilities {q.get('capabilities')} lack the base bits 66")
    names = {e.get("identifier") for e in enums} | deps[1]
    for e in enums:
        if not str(e.get("fullyQualifiedTypeName", "")).endswith("." + str(e.get("identifier"))):
            errs.append(f"enum {e.get('identifier')}: fullyQualifiedTypeName {e.get('fullyQualifiedTypeName')} does not end in the identifier")
    for w in walk(d.get("actions"), "linkEnumeration"):
        if w["wrapper"]["identifier"] not in names:
            errs.append(f"enum {w['wrapper']['identifier']}: used by an action, absent from enums")
    for sec in (list(ents.values()), list(qs.values()), enums):
        for x in sec:
            if blob is not None and x.get("mangledTypeName") and x["mangledTypeName"].encode() not in blob:
                errs.append(f"{x.get('typeName') or x.get('identifier')}: mangled name {x['mangledTypeName']} not in the executable")
    for w in list(walk(d.get("actions"), "entity")) + list(walk(qs, "entity")):
        if w["wrapper"]["typeName"] not in ents and w["wrapper"]["typeName"] not in deps[0]:
            errs.append(f"entity {w['wrapper']['typeName']}: used by an action or query, absent from entities")
    return errs


def check(bundle, executable=None):
    errs = []; root = locate(bundle)
    if not root:
        return ["no Metadata.appintents (looked at the bundle root and Contents/Resources)"]
    def load(name):
        p = os.path.join(root, name)
        try:
            return json.load(open(p, "rb"))
        except (OSError, ValueError) as e:
            errs.append(f"{name}: unreadable ({e})")
    v, d = load("version.json"), load("extract.actionsdata")
    if v is not None and not (v.get("version") == "3.0" and isinstance(v.get("toolsVersion"), str) and v["toolsVersion"]):
        errs.append(f"version.json: want version 3.0 and a toolsVersion, got {v}")
    if not isinstance(d, dict):
        return errs
    errs += [f"extract.actionsdata: missing key {k}" for k in TOP if k not in d]
    if d.get("version") != 1:
        errs.append(f"extract.actionsdata: version {d.get('version')} (want 1)")
    acts = d.get("actions") or {}
    if not acts and not d.get("entities") and not d.get("autoShortcuts"):
        errs.append("extract.actionsdata: no actions, entities or App Shortcuts (Xcode writes no folder then)")
    blob = open(executable, "rb").read() if executable else None
    for k, a in acts.items():
        errs += [f"action {k}: missing {f}" for f in ACTION if f not in a]
        if a.get("identifier") != k:
            errs.append(f"action {k}: identifier {a.get('identifier')} differs from its key")
        if not str(a.get("fullyQualifiedTypeName", "")).endswith("." + k):
            errs.append(f"action {k}: fullyQualifiedTypeName {a.get('fullyQualifiedTypeName')} does not end in the key")
        if blob is not None and a.get("mangledTypeName") and a["mangledTypeName"].encode() not in blob:
            errs.append(f"action {k}: mangled name {a['mangledTypeName']} not in the executable")
    errs += refs(d, blob, dependencies(bundle))
    pk = os.path.join(root, "extract.packagedata")
    if os.path.exists(pk):
        try:
            j = json.load(open(pk, "rb"))
            if not (j.get("version") == 1 and isinstance(j.get("includes"), list) and all(isinstance(x, str) for x in j["includes"])):
                errs.append(f"extract.packagedata: want version 1 and a list of mangled names in includes, got {j}")
        except (OSError, ValueError) as e:
            errs.append(f"extract.packagedata: unreadable ({e})")
    for s in d.get("autoShortcuts") or []:
        if s.get("actionIdentifier") not in acts:
            errs.append(f"App Shortcut {s.get('actionIdentifier')}: no such action")
        if not s.get("phraseTemplates"):
            errs.append(f"App Shortcut {s.get('actionIdentifier')}: no phrases")
    if d.get("autoShortcuts") and not d.get("autoShortcutProviderMangledName"):
        errs.append("App Shortcuts without autoShortcutProviderMangledName")
    if blob is not None and d.get("autoShortcutProviderMangledName") and d["autoShortcutProviderMangledName"].encode() not in blob:
        errs.append("provider mangled name not in the executable")
    return errs


if __name__ == "__main__":
    a = sys.argv[1:]; exe = a[a.index("--executable") + 1] if "--executable" in a else None
    e = check(a[0], exe)
    print("\n".join(e) or f"ok {a[0]}"); sys.exit(1 if e else 0)
