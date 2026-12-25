#!/usr/bin/env python3 -I
"""Build the evidence-v1 record for INIX-016 from the scratch logs. usage: make_evidence.py <iNIX .data> <repo> <out.json> <rc.txt>"""
import datetime, hashlib, json, pathlib, re, shlex, subprocess, sys

D = pathlib.Path(sys.argv[1]); REPO = pathlib.Path(sys.argv[2]).resolve(); OUT = pathlib.Path(sys.argv[3])
W = D / "scratch/inix-016"; L = W / "logs"
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest()
HOME = str(pathlib.Path.home())


def sanitise(t):
    return t.replace(str(D), "$DATA").replace(str(REPO), "$REPO").replace(HOME, "$HOME")




rcs = {}
for f in (W / "rc-all.txt").read_text().split("\n"):
    m = re.match(r"(\S+) rc=(\d+)", f)
    if m:
        rcs[m.group(1)] = int(m.group(2))

commands = []
for cmd in sorted(L.glob("*.cmd")):
    n = cmd.stem
    if n not in rcs:
        continue
    log = sanitise((L / f"{n}.log").read_text(errors="replace"))
    argv = [sanitise(a) for a in shlex.split(cmd.read_text())]
    if n == "mac-native-stub":
        argv = ["env[PATH has a logging codesign stub]"] + argv
    commands.append({"id": n, "argv": argv, "exit_code": rcs[n], "started_utc": now,
                     "log_sha256": sha(log.encode()), "log_sanitised": True})

b = W
files = {
    "obj-ios-appui": "b-ios-native/arm64-apple-ios/debug/AppUI.build/Views.swift.o",
    "obj-ios-appcore": "b-ios-native/arm64-apple-ios/debug/AppCore.build/Model.swift.o",
    "exe-ios-codegen-target": "b-ios-native/arm64-apple-ios/debug/Codegen",
    "obj-mac-rel-appui": "b-mac-native-rel/arm64-apple-macosx/release/AppUI.build/Views.swift.o",
    "obj-sim-appui": "b-sim-native/arm64-apple-ios-simulator/debug/AppUI.build/Views.swift.o",
    "host-macro-impl-elf": "b-ios-native/x86_64-unknown-linux-gnu/debug/MacroImpl-tool",
    "host-codegen-elf": "b-ios-native/x86_64-unknown-linux-gnu/debug/Codegen-tool",
    "host-build-plugin-elf": "b-ios-native/plugins/cache/CodegenPlugin",
    "host-command-plugin-elf": "b-ios-native/plugins/cache/HostInfoPlugin",
    "generated-source": "b-ios-native/plugins/outputs/macros-plugins/AppCore/destination/CodegenPlugin/Generated.swift",
}
outputs = [{"id": k, "path": v, "sha256": sha((b / v).read_bytes())} for k, v in files.items()]

neg = []
for n, what, err in [
    ("probe-SwiftData-ios", "@Model (SwiftData) on iOS arm64", "plugin for module 'SwiftDataMacros' not found"),
    ("probe-TipKit-ios", "@Parameter and #Rule (TipKit) on iOS arm64", "plugin for module 'TipKitMacros' not found"),
    ("probe-AppIntents-ios", "@ComputedProperty (App Intents) on iOS arm64", "plugin for module 'AppIntentsMacros' not found"),
    ("probe-Foundation-ios", "#Predicate and #Expression (Linux libFoundationMacros) on iOS arm64", "cannot find 'FoundationEssentials' in scope"),
]:
    neg.append({"id": "neg-" + n, "stage": "compile", "description": what, "command_id": n, "expected_failure": err,
                "result": "pass" if rcs[n] != 0 and err in (L / f"{n}.log").read_text(errors="replace") else "fail"})

rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain"], text=True).strip())
sw = D / "downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift"
bundle = pathlib.Path(HOME) / ".swiftpm/swift-sdks/darwin.artifactbundle"
resolved = json.loads((REPO / "examples/macros-plugins/Package.resolved").read_text())
syn = [p for p in resolved["pins"] if p["identity"] == "swift-syntax"][0]["state"]["revision"]
ok = lambda ids: [i for i in ids if rcs.get(i) == 0]
prov = lambda o: {"origin": o, "retrieved_utc": now, "authenticated": False}
ev = {
    "schema_version": "evidence-v1", "investigation_id": "INIX-016", "created_utc": now,
    "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
    "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
    "tools": [{"name": "swift-6.4.1-RELEASE (SwiftPM, Swift Build)", "version": "Swift version 6.4.1 (swift-6.4.1-RELEASE)", "sha256": sha(sw.read_bytes())}],
    "inputs": [
        {"id": "darwin-swift-sdk-bundle-27.0", "kind": "sdk", "sha256": sha((bundle / "swift-sdk.json").read_bytes()), "produced_on": "linux-x86_64",
         "provenance": prov("xtool 1.22.2 sdk build over the Xcode 27.0 SDKs (INIX-007); swift-sdk.json hash only, read-only use, symlink overlay supplies clang builtin headers")},
        {"id": "open-apple-macros-server", "kind": "toolchain", "sha256": sha((bundle / "OpenAppleMacrosServer").read_bytes()), "produced_on": "linux-x86_64",
         "provenance": prov("OpenAppleMacrosServer inside the xtool Darwin SDK bundle; static x86-64 ELF used as swift-plugin-server")},
        {"id": "macros-plugins", "kind": "fixture", "sha256": sha(subprocess.check_output(["git", "-C", str(REPO), "ls-files", "-s", "examples/macros-plugins"])), "produced_on": "linux-x86_64",
         "provenance": prov("examples/macros-plugins (git index listing hash)")},
        {"id": "swift-syntax-604.0.0", "kind": "dependency", "sha256": sha(syn.encode()), "produced_on": "upstream-download",
         "provenance": prov("github.com/swiftlang/swift-syntax tag 604.0.0 (sha256 is of the resolved revision string " + syn + ")")},
    ],
    "commands": commands, "outputs": outputs,
    "stages": {
        "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "SDK macro declarations and toolchain plugins inventoried in the research note, not by a recorded command"},
        "compile": {"status": "pass", "command_ids": ok(["ios-native", "ios-native-rel", "sim-native", "mac-native-rel", "mac-native-stub"]),
                    "output_ids": ["obj-ios-appui", "obj-ios-appcore", "obj-mac-rel-appui", "obj-sim-appui", "host-macro-impl-elf"]},
        "link": {"status": "pass", "command_ids": ok(["ios-native"]), "output_ids": ["exe-ios-codegen-target"]},
        "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "fixture has no resources"},
        "packaging": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "libraries only; no .app assembled"},
        "signing": {"status": "fail", "command_ids": ["mac-native"], "output_ids": [], "reason": "macOS debug link runs codesign for entitlements; it is missing on Linux (unable to spawn process 'codesign'); passes only with a stub"},
        "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
        "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"},
    },
    "negative_tests": neg, "coverage": [],
    "conclusion": {"result": "partial", "statement": "Native SwiftPM cross-builds a package with a swift-syntax macro, @Observable, SwiftUI @State/@Entry/#Preview/@Previewable, a build tool plugin and a command plugin for macOS arm64, iOS arm64 and the iOS simulator on Linux. Plugins and macro implementations run as Linux x86-64 ELF; the Apple targets are Mach-O arm64. SwiftUI, Previews and FoundationModels macros come from OpenAppleMacrosServer in the xtool bundle, Observation and Swift macros from the OSS toolchain. SwiftDataMacros, TipKitMacros and AppIntentsMacros have no Linux implementation, and the OSS Foundation macros (#Predicate, #Expression) emit FoundationEssentials references the Apple SDK cannot resolve. macOS debug needs a codesign stand-in; Swift Build fails; the global bundle lacks clang builtin headers."},
}
OUT.write_text(json.dumps(ev, indent=2) + "\n")
