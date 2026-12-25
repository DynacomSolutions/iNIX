#!/usr/bin/env python3
"""Offline self-test for the Linux-linked App Intents extension bundles (5.INIX-252): no SDK, no Swift, no network.

  python3 -I scripts/appintents/ext_selftest.py
For each platform in examples/appintents-ext/manifest.json: the zip matches its recorded sha256, the app and the Widget extension each carry a
Metadata.appintents that check.py accepts against the linked Mach-O, the stand-in rebuilt from the committed compiler const values equals the one in
the zip, and each differs from Xcode 26.0's own output (fixtures/ext/xcode-*.actionsdata, from the macOS VM run) only at the paths listed in fixtures/ext/known-diffs.json.
Each also equals Xcode 27.0's output (fixtures/ext/xcode27/xcode-*.actionsdata, run 41118840013) exactly; Xcode 27.0 is the Xcode the stand-in's generator names.
Mutants (extension metadata removed, a mangled name changed in the executable, a goldens diff nobody listed) must be rejected.
"""
import hashlib, json, os, shutil, subprocess, sys, tempfile, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); sys.path.insert(0, HERE)
from check import check
from mac_oracle import diff
import discovery
import struct
sys.path.insert(0, os.path.join(REPO, "scripts/lib"))

EXT = f"{REPO}/examples/appintents-ext"; FX = f"{HERE}/fixtures/ext"
T = tempfile.mkdtemp(prefix="inix252-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
BID = "uk.co.dynacom.inix.syscaps"


def unpack(tid, dest):
    zipfile.ZipFile(f"{EXT}/{tid}.zip").extractall(dest)
    return f"{dest}/SysCaps.app"


def layout(app, tid):
    base = app + ("/Contents" if tid == "macosx" else ""); appex = base + "/PlugIns/Widget.appex"
    exe = lambda root, n: next(p for p in (f"{root}/{n}", f"{root}/MacOS/{n}", f"{root}/Contents/MacOS/{n}") if os.path.isfile(p))
    return appex, exe(base, "SysCaps"), exe(appex, "Widget")


def stand_in(tid, mod, out):
    subprocess.run([sys.executable, "-I", f"{HERE}/appintentsmeta.py", "--module-name", mod, "--bundle-identifier", BID + (".widget" if mod == "Widget" else ""), "--platform-family", "none",
                    "--output", out, "--const-values", f"{EXT}/constvalues/{tid}/{mod}.swiftconstvalues"], check=True, capture_output=True)
    return json.load(open(f"{out}/Metadata.appintents/extract.actionsdata"))


try:
    man = json.load(open(f"{EXT}/manifest.json")); known = json.load(open(f"{FX}/known-diffs.json"))
    assert sorted(man) == ["iphoneos", "iphonesimulator", "macosx", "watchos", "watchsimulator", "xros", "xrsimulator"], sorted(man)
    for tid, m in man.items():
        assert hashlib.sha256(open(f"{EXT}/{tid}.zip", "rb").read()).hexdigest() == m["zip_sha256"], f"{tid}: zip differs from manifest.json"
        app = unpack(tid, f"{T}/{tid}"); appex, app_exe, wid_exe = layout(app, tid)
        assert hashlib.sha256(open(app_exe, "rb").read()).hexdigest() == m["app_executable_sha256"], tid
        assert hashlib.sha256(open(wid_exe, "rb").read()).hexdigest() == m["widget_executable_sha256"], tid
        assert check(app, app_exe) == [] and check(appex, wid_exe) == [], (tid, check(app, app_exe), check(appex, wid_exe))
        for k, bundle, mod in (("app", app, "SysCaps"), ("widget", appex, "Widget")):
            md = next(p for p in (f"{bundle}/Metadata.appintents", f"{bundle}/Contents/Resources/Metadata.appintents") if os.path.isdir(p))
            ours = json.load(open(f"{md}/extract.actionsdata"))
            assert ours == stand_in(tid, mod, f"{T}/si-{tid}-{k}"), f"{tid} {k}: stand-in output differs from the zip"
            xc = json.load(open(f"{FX}/xcode-{tid}-{k}.actionsdata"))
            d = diff(xc, ours)
            assert d == known.get(f"{tid}-{k}", []), f"{tid} {k}: differences from Xcode changed: {d}"
            d27 = diff(json.load(open(f"{FX}/xcode27/xcode-{tid}-{k}.actionsdata")), ours)
            assert d27 == [], f"{tid} {k}: differs from Xcode 27.0: {d27}"
    # the extension must have its own folder, with its own intent
    app = f"{T}/iphonesimulator/SysCaps.app"; appex, app_exe, wid_exe = layout(app, "iphonesimulator")
    assert "ProbeConfigIntent" in json.load(open(f"{appex}/Metadata.appintents/extract.actionsdata"))["actions"]
    assert "OpenNoteIntent" in json.load(open(f"{app}/Metadata.appintents/extract.actionsdata"))["actions"]

    def mutant(name, want, fn):
        d = f"{T}/m-{name}"; shutil.copytree(f"{T}/iphonesimulator", d); a = f"{d}/SysCaps.app"; ax, ae, we = layout(a, "iphonesimulator"); fn(a, ax, ae, we)
        e = check(a, ae) + check(ax, we); assert any(want in x for x in e), (name, e)
    mutant("no-ext-metadata", "no Metadata.appintents", lambda a, ax, ae, we: shutil.rmtree(f"{ax}/Metadata.appintents"))
    def flip(a, ax, ae, we):
        b = open(we, "rb").read(); n = b"ProbeConfigIntent"; assert n in b; open(we, "wb").write(b.replace(n, b"ProbeConfigIntenT"))
    mutant("mangled-name", "not in the executable", flip)
    mutant("empty-ext", "no actions", lambda a, ax, ae, we: [json.dump({**json.load(open(f"{ax}/Metadata.appintents/extract.actionsdata")), "actions": {}, "enums": [], "autoShortcuts": []},
                                                                      open(f"{ax}/Metadata.appintents/extract.actionsdata", "w"))])
    assert diff({"a": 1}, {"a": 2}) != [] and diff({"a": [1, 2]}, {"a": [1, 2]}) == []
    assert diff({"resolvableInputTypes": [{"x": 1}, {"y": 2}]}, {"resolvableInputTypes": [{"y": 2}, {"x": 1}]}) == [], "resolvableInputTypes is a set"
    assert diff({"types": [{"x": 1}, {"y": 2}]}, {"types": [{"y": 2}, {"x": 1}]}) != [], "other lists are ordered"

    # The macOS VM result (docs/research/inix-252-discovery.json): every platform must be judged discovered, and each mutant must not be.
    res = json.load(open(discovery.RESULT)); assert sorted(res["platforms"]) == sorted(man), "result and manifest list different platforms"
    for tid, r in res["platforms"].items():
        assert discovery.verdict(tid, r, known) == [], (tid, discovery.verdict(tid, r, known))
        assert hashlib.sha256(open(f"{EXT}/{tid}.zip", "rb").read()).hexdigest() == r["linux_zip_sha256"], f"{tid}: the Mac ran another zip than the committed one"
    def bad(name, tid, want, fn):
        r = json.loads(json.dumps(res["platforms"][tid])); fn(r); e = discovery.verdict(tid, r, known); assert any(want in x for x in e), (name, e)
    bad("no-hit", "iphonesimulator", "ProbeConfigIntent", lambda r: r["register"].update(toolkit_hits=[h for h in r["register"]["toolkit_hits"] if "ProbeConfigIntent" not in h]))
    bad("not-clean-before", "macosx", "already held", lambda r: r["register"].update(toolkit_hits_before=["Tools-active: OpenNoteIntent"]))
    bad("no-rows", "xrsimulator", "row for", lambda r: r["register"].update(toolkit_rows=[]))
    bad("watch-not-registered", "watchsimulator", "not registered with pluginkit", lambda r: r["register"]["pluginkit_match"].update(registered=False))
    bad("processor-failed", "xros", "did not accept", lambda r: r["replay"]["widget"].update(exit=255))
    bad("processor-differs", "watchos", "differs from Xcode", lambda r: r["replay"]["app"].update(apple_vs_xcode=["/x: 1 != 2"]))
    bad("unlisted-diff", "iphoneos", "stand-in differs from Xcode", lambda r: r["stand_in_vs_xcode"]["app"].append("/entities/NoteEntity/new: only in first"))
    bad("check-failed", "xrsimulator", "check.py", lambda r: r["linux_check"].update(widget=["Widget.appex: no Metadata.appintents"]))
    bad("no-xcode", "iphonesimulator", "no Metadata.appintents", lambda r: r["xcode_metadata"].update(widget=None))

    # 4.INIX-406: the prebuilt lld stores each arm64_32 lazy pointer with write64le, so the last slot overwrites the first word of the next section (__data), and parallel writers race for it.
    # 4.INIX-418: ext_run.py links arm64_32 with the lld of scripts/lld-arm64e (lazy pointers at wordSize), so that word must hold the Swift metadata offset (never the 0 the overflow leaves).

    def data_word(path):
        b = open(path, "rb").read(); magic, _, _, _, ncmds = struct.unpack("<5I", b[:20]); assert magic == 0xFEEDFACE, "arm64_32 is a 32-bit Mach-O"; off = 28
        for _ in range(ncmds):
            cmd, size = struct.unpack("<2I", b[off:off + 8])
            if cmd == 1:
                for i in range(struct.unpack("<I", b[off + 48:off + 52])[0]):
                    sec = off + 56 + 68 * i; name, fileoff = b[sec:sec + 16].rstrip(b"\0"), struct.unpack("<I", b[sec + 40:sec + 44])[0]
                    if name == b"__data": return struct.unpack("<I", b[fileoff:fileoff + 4])[0], fileoff
            off += size
        raise AssertionError("no __data section")
    exe = layout(f"{T}/watchos/SysCaps.app", "watchos")[2]; word, at = data_word(exe); assert word != 0, "first __data word is 0: the lazy pointer overflow won the race"
    b = open(exe, "rb").read(); open(f"{T}/m-datazero", "wb").write(b[:at] + b"\0\0\0\0" + b[at + 4:]); assert data_word(f"{T}/m-datazero")[0] == 0, "mutant: a zeroed first __data word is seen"
    print("appintents ext self-test: ok")
finally:
    shutil.rmtree(T, ignore_errors=True)
