#!/usr/bin/env python3 -I
"""Build the evidence-v1 record for INIX-085 (default) or INIX-097 from the scratch logs written by run-all.sh.
usage: make_evidence.py <iNIX .data> <repo> <out.json> [inix-085|inix-097]"""
import datetime, hashlib, json, pathlib, re, shlex, subprocess, sys

D = pathlib.Path(sys.argv[1]); REPO = pathlib.Path(sys.argv[2]).resolve(); OUT = pathlib.Path(sys.argv[3])
TAG = sys.argv[4] if len(sys.argv) > 4 else "inix-085"
W = D / "scratch" / TAG; L = W / "logs"
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest()
HOME = str(pathlib.Path.home())


def sanitise(t):
    return t.replace(str(D), "$DATA").replace(str(REPO), "$REPO").replace(HOME, "$HOME")


rcs = {}
for line in (W / "rc-all.txt").read_text().split("\n"):
    m = re.match(r"(\S+) rc=(\d+)", line)
    if m:
        rcs[m.group(1)] = int(m.group(2))

commands = []
for cmd in sorted(L.glob("*.cmd")):
    n = cmd.stem
    if n not in rcs:
        continue
    log = sanitise((L / f"{n}.log").read_text(errors="replace"))
    argv = [sanitise(a) for a in shlex.split(cmd.read_text())]
    commands.append({"id": n, "argv": argv, "exit_code": rcs[n], "started_utc": now,
                     "log_sha256": sha(log.encode()), "log_sanitised": True})

files = {
    "exe-ios-debug": "b-ios-debug/arm64-apple-ios/debug/FixtureApp",
    "exe-ios-release": "b-ios-release/arm64-apple-ios/release/FixtureApp",
    "exe-mac-release": "b-mac-release/arm64-apple-macosx/release/FixtureApp",
    "exe-sim-debug": "b-sim-debug/arm64-apple-ios-simulator/debug/FixtureApp",
    "obj-ios-models": "b-ios-debug/arm64-apple-ios/debug/AppleMacrosFixture.build/Models.swift.o",
    "host-plugin-elf": "plugin-build/release/AppleMacrosPlugin",
}
outputs = [{"id": k, "path": v, "sha256": sha((W / v).read_bytes())} for k, v in files.items()]

neg = []
for cmd in sorted(L.glob("neg-*.cmd")):
    n = cmd.stem
    src = REPO / "scripts/apple-macros/negatives" / (n[4:] + ".swift")
    want = src.read_text().split("\n")[0].replace("// EXPECT: ", "")
    log = (L / f"{n}.log").read_text(errors="replace")
    seen = any(want in x for x in log.split("\n") if "error:" in x)
    neg.append({"id": n, "stage": "compile", "description": ("control, Foundation macro left to the stock toolchain: " if "control" in n else "") + n[4:].replace("-", " "),
                "command_id": n, "expected_failure": want, "result": "pass" if rcs.get(n, 0) != 0 and seen else "fail"})

rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain"], text=True).strip())
sw = D / "downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift"
bundle = pathlib.Path(HOME) / ".swiftpm/swift-sdks/darwin.artifactbundle"
sdk = bundle / "Developer/Platforms/iPhoneOS.platform/Developer/SDKs/iPhoneOS27.0.sdk/System/Library/Frameworks"
resolved = json.loads((REPO / "scripts/apple-macros/Package.resolved").read_text())
syn = [p for p in resolved["pins"] if p["identity"] == "swift-syntax"][0]["state"]["revision"]
vend = REPO / "scripts/apple-macros/Sources/FoundationMacros"
ok = lambda ids: [i for i in ids if rcs.get(i) == 0]
prov = lambda o: {"origin": o, "retrieved_utc": now, "authenticated": False}
ls = lambda p: sha(subprocess.check_output(["git", "-C", str(REPO), "ls-files", "-s", p]))
cells = ["ios-debug", "ios-release", "mac-release", "sim-debug"]
inputs = [{"id": "swift-sdk-bundle-xcode-27.0", "kind": "sdk", "sha256": sha((bundle / "swift-sdk.json").read_bytes()), "produced_on": "linux-x86_64",
           "provenance": prov("xtool Darwin Swift SDK bundle over the Xcode 27.0 SDKs (3.INIX-007); swift-sdk.json hash only, read-only use")}]
for fw, f in [("SwiftData", "SwiftData"), ("TipKit", "TipKit"), ("AppIntents", "AppIntents"), ("SwiftData_SwiftUI", "_SwiftData_SwiftUI")]:
    p = sdk / f"{f}.framework/Modules/{f}.swiftmodule/arm64e-apple-ios.swiftinterface"
    inputs.append({"id": f"interface-{fw}", "kind": "sdk", "sha256": sha(p.read_bytes()), "produced_on": "upstream-download",
                   "provenance": prov(f"{f}.swiftinterface from the Xcode 27.0 iPhoneOS SDK (public Cirrus tart image); source of every #externalMacro declaration implemented")})
inputs += [
    {"id": "apple-macros-plugin-source", "kind": "source", "sha256": ls("scripts/apple-macros"), "produced_on": "linux-x86_64",
     "provenance": prov("scripts/apple-macros (git index listing hash): the SwiftSyntax plugin written for this task")},
    {"id": "foundation-macros-vendored", "kind": "source", "sha256": sha(b"".join((vend / f).read_bytes() for f in ["PredicateMacro.swift", "BundleMacro.swift"])), "produced_on": "upstream-download",
     "provenance": prov("swift-foundation tag swift-6.4.1-RELEASE (3b9d8f42b7923a7c1ae9ce20f3b05d1facac334e), Sources/FoundationMacros/PredicateMacro.swift and BundleMacro.swift, unmodified, built with -DFOUNDATION_FRAMEWORK")},
    {"id": "fixture-apple-macros", "kind": "fixture", "sha256": ls("examples/apple-macros"), "produced_on": "linux-x86_64",
     "provenance": prov("examples/apple-macros (git index listing hash)")},
    *([{"id": "schema-requirements-docs", "kind": "source", "sha256": ls("scripts/apple-macros/Sources/AppIntentsMacros/SchemaRequirements.swift"), "produced_on": "upstream-download",
        "provenance": prov("developer.apple.com App Intents schema documentation (domains photos, files, mail, system, visual intelligence), fetched by gen_schema_requirements.py")}] if TAG == "inix-097" else []),
    {"id": "swift-syntax-604.0.0", "kind": "dependency", "sha256": sha(syn.encode()), "produced_on": "upstream-download",
     "provenance": prov("github.com/swiftlang/swift-syntax tag 604.0.0 (sha256 is of the resolved revision string " + syn + ")")},
]
C097 = ("Adds the App Intents schema macros to the Linux plugin: @AppIntent/@AppEntity/@AppEnum(schema:), the deprecated @AssistantIntent/@AssistantEntity/@AssistantEnum(schema:) and the internal @_ModelDelegationIntent. "
        "Each schema macro writes an extension with the missing base conformances and one static __appSchema*/__assistantSchema* member that repeats the key path, "
        "checks declaration kind and the required properties of the schema (table generated from Apple's public schema documentation for photos, files, mail, system and visual intelligence; other domains skip the property check), "
        "and, for intents and entities, adds @IntentParameter/@EntityProperty/@ComputedProperty to required members. A fixture with photos, mail, files and system schemas compiles and links against the Xcode 27 SDK for arm64 iOS (debug, release), the simulator and arm64 macOS (release); negative tests show the diagnostics. "
        "Apple's expansion text and the schema requirement types are not published, so those parts are GUESS and nothing ran on a device. Property types are not checked.")
ev = {
    "schema_version": "evidence-v1", "investigation_id": TAG.upper(), "created_utc": now,
    "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
    "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
    "tools": [{"name": "swift-6.4.1-RELEASE (SwiftPM native build system)", "version": "Swift version 6.4.1 (swift-6.4.1-RELEASE)", "sha256": sha(sw.read_bytes())}],
    "inputs": inputs, "commands": commands, "outputs": outputs,
    "stages": {
        "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "macro declarations read from the SDK .swiftinterface files listed in inputs; no recorded command"},
        "compile": {"status": "pass" if len(ok(cells)) == 4 else "fail", "command_ids": ok(cells), "output_ids": ["obj-ios-models", "host-plugin-elf"]},
        "link": {"status": "pass" if len(ok(cells)) == 4 else "fail", "command_ids": ok(cells), "output_ids": ["exe-ios-debug", "exe-ios-release", "exe-mac-release", "exe-sim-debug"]},
        "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "only a SwiftPM .copy resource so that #bundle resolves to Bundle.module; no Apple resource compilers"},
        "packaging": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "executables only; no .app assembled"},
        "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "macOS built in release (no entitlement codesign); iOS not signed"},
        "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host; the generated persistence, tip and intent code never ran"},
        "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"},
    },
    "negative_tests": neg, "coverage": [],
    "conclusion": {"result": "partial", "statement": C097 if TAG == "inix-097" else "A Linux x86-64 SwiftSyntax plugin (scripts/apple-macros) serves SwiftDataMacros (@Model, @ModelActor, @Attribute, @Relationship, @Transient, #Index, #Unique, @Query, _PersistedProperty), TipKitMacros (@Parameter, #Rule), AppIntentsMacros (@ComputedProperty, @DeferredProperty, @UnionValue) and FoundationMacros (#Predicate, #Expression, #bundle, built from unmodified swift-foundation 6.4.1 sources with Apple's FOUNDATION_FRAMEWORK condition so expansions use Foundation names). A fixture using them compiles and links against the Xcode 27 SDK for arm64 iOS (debug, release), the iOS simulator and arm64 macOS (release); negative tests show the intended diagnostics. Apple's own expansions are not published, so every expansion is a type-checked reimplementation (GUESS), not a byte comparison; nothing ran on a device. The App Intents schema macros (@AppEntity/@AppIntent/@AppEnum(schema:), Assistant*, _ModelDelegationIntent) are not implemented."},
}
OUT.write_text(json.dumps(ev, indent=2) + "\n")
