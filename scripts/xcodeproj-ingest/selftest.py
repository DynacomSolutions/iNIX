#!/usr/bin/env python3
"""Self-test for ingest.py against examples/xcodeproj-fixtures. Run: python3 -I selftest.py"""
import json, os, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ingest

FIX = os.path.join(HERE, "..", "..", "examples", "xcodeproj-fixtures")
plan = ingest.ingest(os.path.join(FIX, "Fixture.xcworkspace"))
proj = plan["projects"][0]
tg = {t["name"]: t for t in proj["targets"]}

assert proj["configurations"] == ["Debug", "Release"]
assert set(tg) == {"App", "Core"} and tg["App"]["dependencies"] == ["Core"]
assert tg["App"]["package_products"] == ["LocalKit"]
assert {p["path"] for p in plan["packages"]} == {"Packages/LocalKit"}
# no phase dropped: pbxproj has 6 phases on App, 2 on Core
assert [p["kind"] for p in tg["App"]["phases"]] == [
    "PBXShellScriptBuildPhase", "PBXSourcesBuildPhase", "PBXFrameworksBuildPhase",
    "PBXResourcesBuildPhase", "PBXCopyFilesBuildPhase", "PBXCopyFilesBuildPhase"]
assert len(tg["Core"]["phases"]) == 2
script = tg["App"]["phases"][0]
assert script["disposition"] == "needs_migration" and script["input_paths"] and script["output_paths"]
assert tg["App"]["phases"][4]["destination"] == "Resources" and tg["App"]["phases"][4]["dst_path"] == "cfg"
# every non-direct phase is also in the unsupported list
for t in tg.values():
    for p in t["phases"]:
        if p["disposition"] != "direct":
            assert any(u["kind"] == "phase" and u["where"].endswith(p["name"]) for u in plan["unsupported"]), p
# resolved settings: layering, sdk conditionals, includes, modifiers, optional include
r = lambda t, c, s: tg[t]["resolved"][c][s]["settings"]
assert r("App", "Debug", "iphoneos")["PRODUCT_BUNDLE_IDENTIFIER"] == "com.example.app"
assert r("App", "Debug", "iphoneos")["IPHONEOS_DEPLOYMENT_TARGET"] == "17.0"        # target xcconfig beats project 16.0
assert r("App", "Debug", "iphoneos")["SWIFT_VERSION"] == "6.0"                      # xcconfig beats project 5.0
assert r("Core", "Release", "iphoneos")["MARKETING_VERSION"] == "2.0"               # target pbxproj beats xcconfig 1.0
assert r("App", "Debug", "iphoneos")["CODE_SIGN_IDENTITY"] == "iPhone Developer"
assert r("App", "Debug", "iphonesimulator")["CODE_SIGN_IDENTITY"] == "-"
assert r("App", "Debug", "iphoneos")["OTHER_SWIFT_FLAGS"] == "-DCOMMON -DBASE -DDEBUG"
# INIX-082: a conditional never beats a later unconditional (swift-build SWBMacro); Debug.xcconfig adds -DDEBUG after Base's [sdk=] line
assert r("App", "Debug", "iphonesimulator")["OTHER_SWIFT_FLAGS"] == "-DCOMMON -DBASE -DSIMULATOR -DDEBUG"
assert r("App", "Release", "iphonesimulator")["OTHER_SWIFT_FLAGS"] == "-DCOMMON -DBASE -DSIMULATOR -DRELEASE"
assert tg["App"]["resolved"]["Debug"]["iphonesimulator"]["per_arch"] == {"x86_64": {"EXCLUDED_ARCHS": "x86_64"}}   # [arch=] bound per arch
assert tg["App"]["resolved"]["Debug"]["iphoneos"]["per_arch"] == {} and "EXCLUDED_ARCHS" not in r("App", "Debug", "iphonesimulator")
assert r("Core", "Debug", "iphoneos")["OTHER_LDFLAGS"] == "-ObjC" and "OTHER_LDFLAGS" not in r("Core", "Debug", "iphonesimulator")
assert tg["Core"]["resolved"]["Debug"]["iphoneos"]["swiftc"][-1] == "Core/Core.swift"
# INIX-135: list-valued pbxproj settings are kept (flattened, $(inherited) honoured); an app plan carries -parse-as-library and a link step
lay = ingest.settings_layer({"LD_RUNPATH_SEARCH_PATHS": ["$(inherited)", "@executable_path/Frameworks", "a b"], "GCC_PREPROCESSOR_DEFINITIONS": ["DEBUG=1"]})
assert dict((k, v) for k, _, v in lay) == {"LD_RUNPATH_SEARCH_PATHS": '$(inherited) @executable_path/Frameworks "a b"', "GCC_PREPROCESSOR_DEFINITIONS": "DEBUG=1"}
assert ingest.resolve_layers([[("LD_RUNPATH_SEARCH_PATHS", [], "/usr")], lay], {})[0]["LD_RUNPATH_SEARCH_PATHS"] == '/usr @executable_path/Frameworks "a b"'
assert not any(u["kind"] == "unsupported_setting_value" for u in plan["unsupported"])
lk = tg["App"]["resolved"]["Debug"]["iphoneos"]["link"]   # fixture App has main.swift only: no -parse-as-library, no LD_RUNPATH_SEARCH_PATHS: no run path (Xcode 26.0 oracle, 3.INIX-301)
assert "-parse-as-library" not in tg["App"]["resolved"]["Debug"]["iphoneos"]["swiftc"]
assert lk["run_paths"] == [] and lk["run_paths_source"] == "none" and lk["package_products"] == ["LocalKit"]
assert "$OBJECTS" in lk["argv"] and lk["argv"].count("-rpath") == 2  # 4.INIX-561: the package client run paths (no --xcode-version: Xcode 27)
assert lk["linked_run_paths"] == ["@loader_path", "$(BUILT_PRODUCTS_DIR)/PackageFrameworks"] and lk["linked_run_paths_rules"][0].startswith("swift_runtime_rpath_unknown")
assert tg["App"]["resolved"]["Release"]["iphoneos"]["link"]["linked_run_paths"] == []  # 4.INIX-575: SwiftPM .debugOnly (Xcode 27.0 Release oracle)
assert tg["Core"]["resolved"]["Debug"]["iphoneos"]["link"] is None
kinds = {(u["kind"], u["where"]) for u in plan["unsupported"]}
assert ("optional_include_missing", "App/App") in kinds and ("deferred_condition", "App/App") in kinds
# schemes
sch = proj["schemes"][0]
assert sch["name"] == "App" and sch["launch_target"] == "App" and len(sch["pre_actions"]) == 1 and len(sch["post_actions"]) == 1
assert sch["configurations"]["ArchiveAction"] == "Release" and sch["launch_environment"] == {"FIXTURE_MODE": "scheme"}
assert sum(u["kind"] == "scheme_action" for u in plan["unsupported"]) == 2
# 3.INIX-568: the shell and environment target of each action, and workspace-level schemes
assert [(a["shell"], a["environment_target"]) for a in sch["pre_actions"] + sch["post_actions"]] == [("/bin/sh", "App"), ("/bin/sh", None)]
assert plan["workspace_schemes"] == [] and "launch_container" not in sch
wplan = ingest.ingest(os.path.join(HERE, "..", "..", "examples", "xcodeproj-multi", "Multi.xcworkspace"))
ws = wplan["workspace_schemes"]
assert [(w["name"], w["level"], w["project"], w["launch_target"], w["shared"]) for w in ws] == [(n, "workspace", "Multi.xcodeproj", "MultiApp", True) for n in ("MultiAppActions", "MultiAppFailPost", "MultiAppFailPre")], ws
assert [(a["stage"], a["environment_target"]) for w in ws for a in w["pre_actions"] + w["post_actions"]] == [("pre", "MultiApp"), ("post", "MultiApp"), ("post", None), ("pre", None)]
assert sum(u["kind"] == "scheme_action" for u in wplan["unsupported"]) == 4

# negative: unknown phase, aggregate target, and a missing required include must be reported or fail loudly
tmp = tempfile.mkdtemp(prefix="xcp-selftest-")
try:
    d = os.path.join(tmp, "f"); shutil.copytree(FIX, d)
    pb = os.path.join(d, "App.xcodeproj", "project.pbxproj")
    txt = open(pb).read()
    txt = txt.replace("E00000000000000000000013 /* Frameworks */,\n", "E00000000000000000000013 /* Frameworks */,\n\t\t\t\tE99 /* Headers */,\n", 1)
    txt = txt.replace("/* Begin PBXFrameworksBuildPhase section */", "/* x */\n\t\tE99 = {isa = PBXHeadersBuildPhase; files = (); };\n/* Begin PBXFrameworksBuildPhase section */", 1)
    open(pb, "w").write(txt)
    p2 = ingest.ingest(os.path.join(d, "App.xcodeproj"))
    core = [t for t in p2["projects"][0]["targets"] if t["name"] == "Core"][0]
    assert len(core["phases"]) == 3 and core["phases"][-1]["disposition"] == "unsupported"
    assert any("PBXHeadersBuildPhase" in u.get("reason", "") for u in p2["unsupported"])
    open(os.path.join(d, "Config", "Base.xcconfig"), "a").write('#include "Nope.xcconfig"\n')
    try:
        ingest.ingest(os.path.join(d, "App.xcodeproj")); raise SystemExit("missing include accepted")
    except FileNotFoundError:
        pass
finally:
    shutil.rmtree(tmp)
# differential: ingest.py against swift-build SWBMacro output recorded in examples/xcodeproj-fixtures/oracle/expected.json
import oracle_diff
n, diffs = oracle_diff.run()
assert n > 1000 and not diffs, diffs[:3]
# the corpus must keep exercising the cases that once disagreed
spec = {s["name"]: s for s in oracle_diff.load()["scenarios"]}
assert {"cond-then-plain", "arch", "inherited-levels", "include", "continuation", "sdk-wild-exact", "sdk-multi", "sdk-layers"} <= set(spec)
# INIX-099: SDK-version binding. Probe from the INIX-082 evidence: M[sdk=iphone*] then M[sdk=iphonesimulator]
# is `ios` for the versioned name (first value picks the setting's binding) and `exact-sim` for the bare name.
cond = ingest.Xcconfig(os.path.join(HERE, "..", "..", "examples", "xcodeproj-fixtures", "oracle", "cond-keys.xcconfig"), []).assigns
bound = lambda sdk: ingest.resolve_layers([cond], {"sdk": sdk, "config": ["Debug"], "target": ["App"]})[0]["M"]
assert bound(["iphonesimulator"]) == "exact-sim" and bound(["iphonesimulator26.0"]) == "ios"
assert bound(["iphonesimulator26.0", "iphonesimulator"]) == "ios"
# SDKSettings.json: canonical name plus fallbacks only for a base SDK (SWBCore/SDKRegistry.swift:193,647)
with tempfile.TemporaryDirectory(prefix="xcp-sdk-") as t:
    for flag, want in (("YES", ["iphonesimulator26.0", "embeddedsimulator"]), ("NO", ["iphonesimulator26.0"])):
        p = os.path.join(t, "SDKSettings.json")
        json.dump({"CanonicalName": "iphonesimulator26.0", "IsBaseSDK": flag, "PropertyConditionFallbackNames": ["embeddedsimulator"]}, open(p, "w"))
        assert ingest.sdk_condition_values(p) == ("iphonesimulator", want), flag
    out = os.path.join(t, "plan.json")
    subprocess.run([sys.executable, "-I", os.path.join(HERE, "ingest.py"), os.path.join(FIX, "Fixture.xcworkspace"), "--out", out,
                    "--sdk", "iphonesimulator=" + t, "--sdk-version", "iphoneos=26.0"], check=True)
    cli = json.load(open(out))["projects"][0]["targets"]
    app = [x for x in cli if x["name"] == "App"][0]["resolved"]["Debug"]
    assert app["iphonesimulator"]["settings"]["SDK_NAME"] == "iphonesimulator26.0" and app["iphoneos"]["settings"]["SDK_NAME"] == "iphoneos26.0"
    assert app["iphonesimulator"]["settings"]["CODE_SIGN_IDENTITY"] == "-"          # [sdk=iphonesimulator*] still matches the versioned name
# 4.INIX-538: swift-build's overriding layers, on a synthetic project stack
UT = "com.apple.product-type.bundle.unit-test"
def drv(env, sdk, ptype=UT):
    layers = [ingest.product_type_layer(ptype, sdk), [(k, [], v) for k, v in env.items()]]
    base = ingest.resolve_layers(layers, {"sdk": [sdk]})[0]
    full = ingest.resolve_layers(layers + ingest.derived_layers(base, sdk, ptype), {"sdk": [sdk]})[0]
    return {k: " ".join(v.split()) for k, v in full.items() if base.get(k) != v and k in base}  # "derived" keeps the settings the project names
t = {"DEBUG_INFORMATION_FORMAT": "dwarf", "OTHER_SWIFT_FLAGS": "-DX", "LIBRARY_SEARCH_PATHS": "$(inherited) lib", "TEST_HOST": "$(BUILT_PRODUCTS_DIR)/A.app/A",
     "LD_RUNPATH_SEARCH_PATHS": "$(inherited) @loader_path/../Frameworks"}
d = drv(t, "iphoneos")
assert d["DEBUG_INFORMATION_FORMAT"] == "dwarf-with-dsym" and "DEBUG_INFORMATION_FORMAT" not in drv(t, "iphonesimulator") and "DEBUG_INFORMATION_FORMAT" not in drv(t, "macosx")
assert d["LD_RUNPATH_SEARCH_PATHS"] == "@loader_path/Frameworks @loader_path/../Frameworks @executable_path/Frameworks"
assert drv(t, "macosx")["LD_RUNPATH_SEARCH_PATHS"] == "@loader_path/../Frameworks @loader_path/../Frameworks @executable_path/../Frameworks"
assert "LD_RUNPATH_SEARCH_PATHS" not in drv(dict(t, LD_RUNPATH_SEARCH_PATHS="@executable_path/Frameworks"), "iphoneos")       # already present
assert "LD_RUNPATH_SEARCH_PATHS" not in drv(t, "iphoneos", "com.apple.product-type.bundle.ui-testing")                        # XCTRunner, no TEST_HOST rule
assert d["OTHER_SWIFT_FLAGS"] == "-DX -plugin-path $(TOOLCHAIN_DIR)/usr/lib/swift/host/plugins/testing"
assert d["LIBRARY_SEARCH_PATHS"] == "$(BUILT_PRODUCTS_DIR) lib $(TEST_LIBRARY_SEARCH_PATHS)"
assert drv(dict(t, ENABLE_DEFAULT_SEARCH_PATHS="NO"), "iphoneos")["LIBRARY_SEARCH_PATHS"] == "lib $(TEST_LIBRARY_SEARCH_PATHS)"
assert "OTHER_SWIFT_FLAGS" not in drv(t, "iphoneos", APPT := "com.apple.product-type.application") and "ENABLE_PREVIEWS" not in d
p = {"ENABLE_PREVIEWS": "YES", "ENABLE_DEBUG_DYLIB": "YES", "SWIFT_VERSION": "5.0"}
assert drv(dict(p, SWIFT_OPTIMIZATION_LEVEL="-O"), "iphoneos", APPT) == {"ENABLE_PREVIEWS": "NO", "ENABLE_DEBUG_DYLIB": "NO"}
assert drv(p, "iphoneos", APPT)["ENABLE_PREVIEWS"] == "NO"                                                                    # default level is -O
assert drv(dict(p, SWIFT_OPTIMIZATION_LEVEL="-Onone"), "iphoneos", APPT) == {}
assert drv(dict(p, SWIFT_OPTIMIZATION_LEVEL="-Onone", SWIFT_VERSION=""), "iphoneos", APPT)["ENABLE_PREVIEWS"] == "NO"           # no Swift
# 4.INIX-550: ARCHS from the platform's Architecture specs (swb_specs.json), no shortcut
import swb_builtins
FW = "com.apple.product-type.framework"
def arch(sdk, proj, dest=None, ptype=FW, xcode=None):
    layers = swb_builtins.builtin_layers(ingest.registry(), sdk, ptype) + [[(k, [], v) for k, v in proj.items()]]
    env = ingest.resolve_layers(layers + ingest.destination_layers({}, dest == "generic"), {"sdk": [sdk]})[0]
    return dict((k, v) for k, _, v in ingest.archs_layer(env, sdk, dest, xcode))
reg = ingest.registry()
assert reg.archs_standard("macosx", "26.0") == ["arm64", "x86_64"] and reg.archs_standard("macosx", "27.0") == ["arm64"]          # x86_64 range 10.4.4..<27
assert reg.archs_standard("watchos", "4.0") == ["arm64", "armv7k", "arm64_32"] and reg.archs_standard("watchos", "9.0") == ["arm64", "arm64_32"]
assert reg.archs_standard("watchos", "27.0") == ["arm64"] and reg.archs_standard("iphonesimulator", "17.0") == ["arm64", "x86_64"]
assert reg.archs_standard("iphoneos", "17.0", pointer_auth=True) == ["arm64", "arm64e"]
d = {"ONLY_ACTIVE_ARCH": "YES", "MACOSX_DEPLOYMENT_TARGET": "13.0", "WATCHOS_DEPLOYMENT_TARGET": "4.0", "IPHONEOS_DEPLOYMENT_TARGET": "15.0"}
assert arch("macosx", d) == {} and arch("macosx", d, "concrete") == {"ARCHS": "arm64"} and arch("macosx", d, "generic") == {}
assert arch("macosx", dict(d, MACOSX_DEPLOYMENT_TARGET="27.0")) == {"ARCHS_STANDARD": "arm64"}
assert arch("macosx", dict(d, EXCLUDED_ARCHS="arm64"), "concrete") == {"ARCHS": "x86_64"}                                    # next supported arch
assert arch("iphonesimulator", dict(d, EXCLUDED_ARCHS="x86_64")) == {"ARCHS": "arm64"}                                      # EXCLUDED_ARCHS, then the only arch
assert arch("watchos", d, "concrete") == {"ARCHS": "arm64"} and arch("watchos", dict(d, ONLY_ACTIVE_ARCH="NO"), "concrete", xcode=26) == {}
assert arch("iphoneos", dict(d, ARCHS="arm64 i386"), None) == {"ARCHS": "arm64"}  # VALID_ARCHS
# 4.INIX-575: DeprecatedError architectures are dropped (armv7k from Xcode 27 on, as the Xcode 27.0 corpus oracle shows; armv7 on both)
assert arch("watchos", dict(d, ONLY_ACTIVE_ARCH="NO"), "concrete") == {"ARCHS": "arm64 arm64_32"}
assert arch("iphoneos", dict(d, ARCHS="arm64 armv7"), None) == {"ARCHS": "arm64"} == arch("iphoneos", dict(d, ARCHS="arm64 armv7"), None, xcode=26)
assert arch("watchos", dict(d, ONLY_ACTIVE_ARCH="NO", __DIAGNOSE_DEPRECATED_ARCHS="NO"), "concrete") == {}
assert ingest.destination_layers({}, True) == [[("ONLY_ACTIVE_ARCH", [], "NO")]] and ingest.destination_layers({}, False) == []
# nested references and :default= (SWBMacro)
assert ingest.expand("$(A_$(B))", {"A_YES": "x", "B": "YES"}, []) == "x" and ingest.expand("$(C:default=-z)", {"C": ""}, []) == "-z"
assert ingest.expand("$(C:default=$(B))", {"B": "y"}, []) == "y"
# Mac Catalyst deployment targets (bindDeploymentTarget): clamp to the iosmac minimum, then the iOSMac_macOS map
SD = {"SupportedTargets": {"iosmac": {"MinimumDeploymentTarget": "13.1", "ValidDeploymentTargets": ["13.1", "15.0", "26.0"], "DefaultDeploymentTarget": "26.0"}},
      "VersionMap": {"iOSMac_macOS": {"13.1": "10.15", "15.0": "12.0"}}}
assert ingest.catalyst_deployment({"IPHONEOS_DEPLOYMENT_TARGET": "11.0"}, SD) == [("IPHONEOS_DEPLOYMENT_TARGET", [], "13.1"), ("MACOSX_DEPLOYMENT_TARGET", [], "10.15")]
assert ingest.catalyst_deployment({"IPHONEOS_DEPLOYMENT_TARGET": "15.0"}, SD) == [("MACOSX_DEPLOYMENT_TARGET", [], "12.0")]
assert ingest.catalyst_deployment({"IPHONEOS_DEPLOYMENT_TARGET": "30.0"}, SD)[0] == ("IPHONEOS_DEPLOYMENT_TARGET", [], "26.0")       # last valid target
assert ingest.catalyst_deployment({"IPHONEOS_DEPLOYMENT_TARGET": "11.0", "IS_ZIPPERED": "YES", "MACOSX_DEPLOYMENT_TARGET": "10.9"}, SD) == [("IPHONEOS_DEPLOYMENT_TARGET", [], "13.1")]
# fold: built-in settings expand unless they need a host input; a composed name no layer assigns is empty
b = {"LD_RUNPATH_SEARCH_PATHS_YES": "@loader_path/../Frameworks", "IS_MACCATALYST": "YES", "SDKP": "$(SDKROOT)/usr", "G": "$(M:default=NO)"}
assert ingest.fold("$(LD_RUNPATH_SEARCH_PATHS_$(IS_MACCATALYST))", b, {}) == "@loader_path/../Frameworks"
assert ingest.fold("$(LD_RUNPATH_SEARCH_PATHS_$(UNSET))", b, {}) == "" and ingest.fold("$(UNSET)", b, {}) is None and ingest.fold("$(SDKP)", b, {}) is None
assert ingest.fold("$(G)", b, {}) == "NO" and ingest.fold_refs("$(SDKP) $(IS_MACCATALYST)", b, {}) == "$(SDKP) YES"
# the SDK's settings (SDKSettings.json): the macOS SupportedTargets entry is the "macos" variant
MD = {"DefaultVariant": "macos", "Variants": [{"Name": "macos", "BuildSettings": {"X": "1"}}], "CanonicalName": "macosx26.0", "Version": "26.0",
      "SupportedTargets": {"macosx": {"LLVMTargetTripleSys": "macos", "LLVMTargetTripleVendor": "apple", "BuildVersionPlatformID": "1",
                                      "DeploymentTargetSettingName": "MACOSX_DEPLOYMENT_TARGET", "RecommendedDeploymentTarget": "11.0"}}}
below = dict(swb_builtins.sdk_layers(MD, "macosx")[0])
assert below["SWIFT_PLATFORM_TARGET_PREFIX"] == "macos" and below["SDK_VARIANT"] == "macos" and below["IS_MACCATALYST"] == "NO" and below["X"] == "1"
assert below["RECOMMENDED_MACOSX_DEPLOYMENT_TARGET"] == "11.0" and below["SDK_VERSION_ACTUAL"] == "260000" and below["SDK_NAME"] == "macosx26.0"
assert dict(swb_builtins.sdk_layers(None, "macosx")[0])["SWIFT_PLATFORM_TARGET_PREFIX"] == swb_builtins.SDK_DATA_MISSING
# getCommonTargetTaskOverrides beyond ARCHS, getTargetDerivedSettings
t = dict((k, v) for k, _, v in ingest.task_overrides({"ENABLE_TESTABILITY": "YES", "BUILD_VARIANTS": "normal debug", "ENABLE_ADDRESS_SANITIZER": "YES"}, FW))
assert t["ACTION"] == "build" and t["BUILD_COMPONENTS"] == "headers build" and t["OBJECT_FILE_DIR_debug"] == "$(OBJECT_FILE_DIR)-debug-asan"
assert t["SWIFT_ENABLE_TESTABILITY"] == "YES" and t["LD_EXPORT_GLOBAL_SYMBOLS"] == "YES" and t["STRIP_INSTALLED_PRODUCT"] == "NO"
g = dict((k, v) for k, _, v in ingest.target_derived({"SWIFT_OPTIMIZATION_LEVEL": "-Onone"}))
assert g == {"SKIP_INSTALL": "YES", "STRIP_INSTALLED_PRODUCT": "YES", "IS_UNOPTIMIZED_BUILD": "YES"}
assert ingest.is_application("com.apple.product-type.application", "iphoneos") and not ingest.is_application("com.apple.product-type.app-extension", "iphoneos")
# 4.INIX-561: a setting that names itself reads the layers below it (MacroEvaluationScope.swift:385-386)
env, _ = ingest.resolve_layers([[("SFX", [], "")], [("NS", [], "$(NS$(SFX:identifier):default=YES)"), ("NS_simulator", [], "NO")]], {})
assert ingest.fold_refs(env["NS"], env, {}, set(), "NS") == "YES" and env.inherited == {"NS": None}
env, _ = ingest.resolve_layers([[("NS", [], "LOW")], [("NS", [], "$(NS)-x")]], {})
assert env["NS"] == "$(NS)-x" and ingest.fold_refs(env["NS"], env, {}, set(), "NS") == "LOW-x"
env, _ = ingest.resolve_layers([[("SFX", [], "-simulator")], [("NS", [], "$(NS$(SFX:identifier):default=YES)"), ("NS_simulator", [], "NO")]], {})
assert ingest.fold_refs(env["NS"], env, {}, set(), "NS") == "NO"
# every platform's deployment target default (PlatformRegistry.swift:375-384), only where the platforms of one setting name agree
TV = lambda v: {"SupportedTargets": {"appletvos": {"DeploymentTargetSettingName": "TVOS_DEPLOYMENT_TARGET", "DefaultDeploymentTarget": v}}}
assert swb_builtins.deployment_target_defaults({"appletvos": TV("26.0"), "appletvsimulator": TV("26"), "macosx": MD}) == [("TVOS_DEPLOYMENT_TARGET", "26.0")]
assert swb_builtins.deployment_target_defaults({"appletvos": TV("26.0"), "appletvsimulator": TV("26.1")}) == []
# an aggregate target is planned (no product type: no $(BUILT_PRODUCTS_DIR) search paths, EAGER_COMPILATION_ALLOW_SCRIPTS = NO)
assert not [l for l in ingest.derived_layers({}, "macosx", None) if any(k == "FRAMEWORK_SEARCH_PATHS" for k, _, _ in l)]
assert ("EAGER_COMPILATION_ALLOW_SCRIPTS", "NO") in swb_builtins.target_dynamic(None) and ("PRODUCT_TYPE", FW) in swb_builtins.target_dynamic(FW)
# linked run paths against the Xcode 26.0 and 27.0 run-path oracles (runpath_check.py; docs/research/evidence/inix-561/runpath-xcode*.json)
SIM = {"SupportedTargets": {"iphonesimulator": {"SwiftOSRuntimeMinimumDeploymentTarget": "12.2", "SwiftConcurrencyMinimumDeploymentTarget": "15.0",
                                                "SwiftSpanMinimumDeploymentTarget": "26.0", "DefaultDeploymentTarget": "26.0"}}}
for xv, want in (("26.0", ["/usr/lib/swift", "$(BUILT_PRODUCTS_DIR)/PackageFrameworks"]), ("27.0", ["/usr/lib/swift", "@loader_path", "$(BUILT_PRODUCTS_DIR)/PackageFrameworks"])):
    pr = ingest.ingest(os.path.join(FIX, "App.xcodeproj"), sdk_data={"iphonesimulator": ("/x", SIM)}, xcode_version=xv)
    app = next(t for t in pr["projects"][0]["targets"] if t["name"] == "App")
    assert app["resolved"]["Debug"]["iphonesimulator"]["link"]["linked_run_paths"] == want, (xv, app["resolved"]["Debug"]["iphonesimulator"]["link"])
SIM["SupportedTargets"]["iphonesimulator"]["SwiftSpanMinimumDeploymentTarget"] = "17.0"  # deployment target 17.0: Swift, concurrency and Span in the OS
pr = ingest.ingest(os.path.join(FIX, "App.xcodeproj"), sdk_data={"iphonesimulator": ("/x", SIM)}, xcode_version="27.0")
assert next(t for t in pr["projects"][0]["targets"] if t["name"] == "App")["resolved"]["Debug"]["iphonesimulator"]["link"]["linked_run_paths"][0] == "@loader_path"
# -scheme builds take CLANG_COVERAGE_MAPPING=YES when the scheme's tests gather coverage: the default test plan's codeCoverage (on unless false),
# else the TestAction's codeCoverageEnabled (4.INIX-575, ingest.scheme_coverage)
_d = tempfile.mkdtemp(prefix="cov-")
try:
    sd = os.path.join(_d, "P.xcodeproj", "xcshareddata", "xcschemes"); os.makedirs(sd)
    def _cov(test_action, plan=None):
        if plan is not None: open(os.path.join(_d, "T.xctestplan"), "w").write(json.dumps(plan))
        f = os.path.join(sd, "S.xcscheme"); open(f, "w").write('<Scheme><BuildAction/>%s</Scheme>' % test_action)
        return ingest.parse_scheme(f)["build_overrides"]
    TP = '<TestAction codeCoverageEnabled = "YES"><TestPlans><TestPlanReference reference = "container:T.xctestplan" default = "YES"/></TestPlans></TestAction>'
    assert _cov('<TestAction codeCoverageEnabled = "YES"/>') == {"CLANG_COVERAGE_MAPPING": "YES"} and _cov('<TestAction/>') == {} and _cov('') == {}
    assert _cov(TP, {"defaultOptions": {"codeCoverage": False}}) == {} and _cov(TP, {"defaultOptions": {}}) == {"CLANG_COVERAGE_MAPPING": "YES"}
    assert _cov(TP, {"defaultOptions": {"codeCoverage": {"targets": []}}}) == {"CLANG_COVERAGE_MAPPING": "YES"}
finally:
    shutil.rmtree(_d)
# 10.INIX-746: Xcode 16 and later write `dstSubfolder = PlugIns` where older files have dstSubfolderSpec = 13
assert ingest.copy_spec({"dstSubfolderSpec": "13"}) == "13" and ingest.copy_spec({"dstSubfolder": "PlugIns"}) == "13" and ingest.copy_spec({"dstSubfolder": "Frameworks"}) == "10"
assert ingest.copy_spec({"dstSubfolder": "Nowhere"}) == "name:Nowhere"
# 10.INIX-746: the scheme Xcode creates for a native target when no shared scheme has its name
_t = lambda n, pt: {"name": n, "isa": "PBXNativeTarget", "product_type": pt}
_plan = {"projects": [{"path": "P.xcodeproj", "schemes": [{"name": "Shared", "shared": True}], "targets": [
    _t("App", "com.apple.product-type.application"), _t("Ext", "com.apple.product-type.app-extension"), _t("Shared", "com.apple.product-type.application"), {"name": "Agg", "isa": "PBXAggregateTarget"}]}]}
_a = ingest.autocreated_scheme(_plan, "App")
assert _a and _a[0] is _plan["projects"][0] and _a[1]["launch_target"] == "App" and _a[1]["shared"] and _a[1]["autocreated"] and _a[1]["configurations"]["LaunchAction"] == "Debug", _a
assert ingest.autocreated_scheme(_plan, "Ext")[1]["launch_target"] is None
assert ingest.autocreated_scheme(_plan, "Shared") is None and ingest.autocreated_scheme(_plan, "Agg") is None and ingest.autocreated_scheme(_plan, "Nope") is None
print("xcodeproj-ingest selftest: ok")
