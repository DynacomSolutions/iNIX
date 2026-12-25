#!/usr/bin/env python3
"""Offline self-test for oracle.py roundtrip on an iOS app with a nested Watch app and an appex (INIX-247).

  python3 -I selftest247.py
Scratch goes under $INIX_TEST_TMPDIR (default: the system temporary directory) and is removed afterwards.
"""
import os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import make_macho
from assemble import assemble
from oracle import roundtrip

T = tempfile.mkdtemp(prefix="inix247-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
try:
    n = [0]
    def spec(kind, p, name, suffix, **kw):
        n[0] += 1; f = os.path.join(T, f"bin{n[0]}"); open(f, "wb").write(make_macho(p, ["/usr/lib/libSystem.B.dylib"], (), (10, 0) if p == "watchos" else (17, 0)))
        return dict(kind=kind, platform=p, name=name, bundle_id="com.example.demo" + suffix, min_os="10.0" if p == "watchos" else "17.0", executable=f,
                    sdk={"canonical": p + "27.0", "version": "27.0"}, **kw)
    app = spec("app", "iphoneos", "Demo", "", plugins=[spec("appex", "iphoneos", "Share", ".share", info={"NSExtension": {"NSExtensionPointIdentifier": "com.apple.share-services"}})],
               watch=[spec("app", "watchos", "DemoWatch", ".watchkitapp", plugins=[spec("appex", "watchos", "Tile", ".watchkitapp.tile", info={"NSExtension": {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}})])])
    os.makedirs(T + "/in"); os.makedirs(T + "/work"); built = assemble(app, T + "/in")
    assert os.path.isdir(built + "/Watch/DemoWatch.app/PlugIns/Tile.appex"), "fixture lacks the nested Watch app"
    bad = roundtrip([built], T + "/work")
    print(("ok   " if not bad else "FAIL ") + "roundtrip rebuilds the nested Watch folder and the extensions")
    sys.exit(1 if bad else 0)
finally: shutil.rmtree(T, ignore_errors=True)
