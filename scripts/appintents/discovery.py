#!/usr/bin/env python3
"""5.INIX-252: judge the macOS VM result of mac_oracle.py (docs/research/inix-252-discovery.json). Standard library only.

  python3 -I scripts/appintents/discovery.py [RESULT.json]      print one line per platform and exit 1 if any is not discovered
A platform is `discovered` only when every rule holds; each failed rule is one line. The rules:
 - the Linux bundle passed check.py (app and Widget extension, mangled names found in the linked executables);
 - Xcode built the same sources, and the stand-in's Metadata.appintents differs from Xcode's only at the paths in fixtures/ext/known-diffs.json (tool version 26.0 against 27.0);
 - Apple's appintentsmetadataprocessor, replayed on the Linux-linked executable and the Linux compiler's const values, exits 0, writes the same actions, entities, queries, enums and
   App Shortcuts counts, and equals Xcode's own output (resolvableInputTypes compared as a set);
 - where an OS can index the bundle (macOS and the iOS and visionOS simulators): Apple's ToolKit database held no trace of the probe before, and holds the Linux app's and
   the Widget extension's intents, the entity and the bundle id afterwards (rows `<bundle id>.OpenNoteIntent` and `<bundle id>.ProbeConfigIntent`);
 - on the watchOS simulator, which has no Shortcuts app or ToolKit database: the Linux app installs and its Widget extension is registered with pluginkit.
The device slices (iphoneos, watchos, xros) cannot be installed anywhere here: their verdict is the processor replay only.
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
RESULT = f"{REPO}/docs/research/inix-252-discovery.json"
KNOWN = f"{HERE}/fixtures/ext/known-diffs.json"
BID = "uk.co.dynacom.inix.syscaps"
INDEXED = ("macosx", "iphonesimulator", "xrsimulator")  # an OS runs there and indexes installed apps in the Shortcuts ToolKit database
REGISTERED = ("watchsimulator",)  # the watchOS simulator has no Shortcuts app and no ToolKit database: the extension must be installed and registered with pluginkit


def verdict(tid, r, known):
    """Problems found in one platform's result; empty means discovered."""
    if "error" in r:
        return ["oracle error: " + r["error"]]
    e = []
    for k in ("app", "widget"):
        if r.get("linux_check", {}).get(k) != []:
            e.append(f"{k}: check.py on the Linux bundle: {r.get('linux_check', {}).get(k)}")
        if r.get("xcode_build", {}).get("exit") != 0 or not r.get("xcode_metadata", {}).get(k):
            e.append(f"{k}: Xcode produced no Metadata.appintents")
        elif r["xcode_metadata"][k] != r.get("linux_metadata", {}).get(k):
            e.append(f"{k}: counts differ, Xcode {r['xcode_metadata'][k]} Linux {r.get('linux_metadata', {}).get(k)}")
        if r.get("stand_in_vs_xcode", {}).get(k) != known.get(f"{tid}-{k}"):
            e.append(f"{k}: stand-in differs from Xcode at {r.get('stand_in_vs_xcode', {}).get(k)}, expected {known.get(f'{tid}-{k}')}")
        p = r.get("replay", {}).get(k)
        if not isinstance(p, dict) or p.get("exit") != 0 or not p.get("metadata"):
            e.append(f"{k}: Apple's processor did not accept the Linux-linked input: {p}")
        else:
            if p["metadata"] != r["linux_metadata"][k]: e.append(f"{k}: Apple's processor counts {p['metadata']}")
            if p.get("apple_vs_xcode") != []: e.append(f"{k}: Apple's processor on Linux input differs from Xcode: {p.get('apple_vs_xcode')}")
            if p.get("apple_vs_stand_in") != known.get(f"{tid}-{k}"): e.append(f"{k}: Apple's processor differs from the stand-in at {p.get('apple_vs_stand_in')}")
    if tid in INDEXED:
        g = r.get("register", {})
        if g.get("toolkit_hits_before") != []: e.append(f"ToolKit already held the probe before registration: {g.get('toolkit_hits_before')}")
        hits = " ".join(g.get("toolkit_hits") or [])
        rows = " ".join(g.get("toolkit_rows") or [])
        for n in ("OpenNoteIntent", "ShowNoteIntent", "NoteEntity", "ProbeConfigIntent"):  # prefixed: Apple's Notes app has a NoteEntity of its own
            if f"{BID}.{n}" not in hits: e.append(f"ToolKit database lacks {BID}.{n}")
        for n in (f"{BID}.OpenNoteIntent", f"{BID}.ProbeConfigIntent"):
            if n not in rows: e.append(f"ToolKit table row for {n} missing")
        if tid != "macosx" and not g.get("install", {}).get("exit") == 0: e.append("simulator install failed")
    if tid in REGISTERED:
        g = r.get("register", {})
        if g.get("install", {}).get("exit") != 0: e.append("simulator install failed")
        if g.get("pluginkit_match", {}).get("registered") is not True: e.append("the Widget extension is not registered with pluginkit")
    return e


def main(path=RESULT):
    d, known = json.load(open(path)), json.load(open(KNOWN))
    bad = 0
    for tid, r in sorted(d["platforms"].items()):
        e = verdict(tid, r, known); bad += bool(e)
        print(tid + ":", "discovered" if not e else "NOT discovered"); [print("  ", x) for x in e]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
