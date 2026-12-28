#!/usr/bin/env python3
"""Command line for the distribution layouts (INIX-124). Unsigned; signing and notarisation are epic 8.

  python3 -I dist.py xcarchive SPEC.json OUT_DIR [--dwarf Demo.app=FILE ...] [--scheme S]
  python3 -I dist.py export-ipa ARCHIVE OUT_DIR [--method development|ad-hoc|...]
  python3 -I dist.py pkg APP.app OUT.pkg [--component]
  python3 -I dist.py dmg APP.app OUT.dmg        (needs xorriso)
SPEC.json is an app spec as for assemble.py.
"""
import argparse, json, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from assemble import export_ipa, make_macos_dmg, make_macos_pkg, make_xcarchive
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "distribute"))
from watch_container import add_export_options

a = argparse.ArgumentParser(); sub = a.add_subparsers(dest="cmd", required=True)
x = sub.add_parser("xcarchive"); x.add_argument("spec"); x.add_argument("out"); x.add_argument("--dwarf", action="append", default=[]); x.add_argument("--scheme")
e = sub.add_parser("export-ipa"); e.add_argument("archive"); e.add_argument("out"); e.add_argument("--method", default="development")
add_export_options(e)
p = sub.add_parser("pkg"); p.add_argument("app"); p.add_argument("out"); p.add_argument("--component", action="store_true")
d = sub.add_parser("dmg"); d.add_argument("app"); d.add_argument("out")
a = a.parse_args()
if a.cmd == "xcarchive":
    print(make_xcarchive(json.load(open(a.spec)), a.out, scheme=a.scheme, dwarf={k: os.path.abspath(v) for k, v in (s.split("=", 1) for s in a.dwarf)}, base=os.path.dirname(os.path.abspath(a.spec))))
elif a.cmd == "export-ipa":
    try:
        print(export_ipa(a.archive, a.out, a.method, stub=a.watch_stub, ios_sdk=a.ios_sdk, icon=a.watch_icon,
                         bundle_id=a.watch_container_id, watch_bundle_id=a.watch_bundle_id))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc: e.error(f"export-ipa: {exc}")
elif a.cmd == "pkg": print(make_macos_pkg(a.app, a.out, product=not a.component))
else: print(make_macos_dmg(a.app, a.out))
