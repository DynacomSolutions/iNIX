#!/usr/bin/env python3 -I
"""Cell (c) of INIX-098: build a macro-using target of an ingested .xcodeproj with the plan's swiftc vector, no plugin flag.

  ingest_cell.py --sdkroot <copied-bundle iPhoneOS27.0.sdk> --resource-dir <bundle swift resources> --work DIR [--swiftc swiftc]
Copies examples/xcodeproj-fixtures into DIR, replaces Core/Core.swift with a SwiftData + #Predicate source, runs
scripts/xcodeproj-ingest/ingest.py, asserts the `Core` Debug/iphoneos swiftc vector has no plugin option, then runs that
vector verbatim ($SDKROOT substituted; the driver adds the SDK's own `-resource-dir`, as SwiftPM does from swift-sdk.json) and prints one JSON line: {"argv": [...], "rc": N, "plugin_flags": 0}.
"""
import argparse, json, os, shutil, subprocess, sys
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, os.path.join(R, "scripts/xcodeproj-ingest"))
import ingest

SRC = """import Foundation
import SwiftData
@Model public final class Item {
    public var name: String = ""
    public init(name: String) { self.name = name }
}
public func atLeastTwo() -> Predicate<Int> { #Predicate<Int> { $0 >= 2 } }
"""

ap = argparse.ArgumentParser(); ap.add_argument("--sdkroot", required=True); ap.add_argument("--work", required=True); ap.add_argument("--swiftc", default="swiftc"); ap.add_argument("--resource-dir", required=True)
a = ap.parse_args()
d = os.path.join(a.work, "fixture")
shutil.rmtree(d, ignore_errors=True)
shutil.copytree(os.path.join(R, "examples/xcodeproj-fixtures"), d)
open(os.path.join(d, "Core/Core.swift"), "w").write(SRC)
plan = ingest.ingest(os.path.join(d, "Fixture.xcworkspace"))
core = [t for t in plan["projects"][0]["targets"] if t["name"] == "Core"][0]
argv = core["resolved"]["Debug"]["iphoneos"]["swiftc"]
flags = [x for x in argv if "plugin" in x]
assert not flags, flags
run = [a.swiftc] + [a.sdkroot if x == "$SDKROOT" else x for x in argv[1:]] + ["-resource-dir", a.resource_dir]
rc = subprocess.run(run, cwd=d, env={**os.environ, "SDKROOT": a.sdkroot}).returncode
print(json.dumps({"argv": argv, "rc": rc, "plugin_flags": len(flags)}))
sys.exit(rc)
