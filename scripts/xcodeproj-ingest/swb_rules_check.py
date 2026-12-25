#!/usr/bin/env python3
"""4.INIX-538, 4.INIX-550, 4.INIX-561: check that every swift-build line ingest.py's derived-settings rules cite still says what the rule reads.

  swb_rules_check.py SWIFT_BUILD_CHECKOUT [SPECS_DIR] [--swiftpm SWIFTPM_CHECKOUT]
  swb_rules_check.py --self-test
SWIFT_BUILD_CHECKOUT: swiftlang/swift-build at PIN (`git init`, `git fetch --depth 1 <url> <commit>`, `git checkout FETCH_HEAD`); its HEAD must be PIN.
SPECS_DIR: the installed spec bundles of the pinned toolchain (toolchains/swift-build-patched), whose .xcspec files must hold the same lines.
SWIFTPM_CHECKOUT (4.INIX-575): swiftlang/swift-package-manager at SWIFTPM_PIN, fetched the same way, for the SwiftPM lines ingest.py's run-path rule
reads (the package-client run paths SwiftPM's PIF imparts). Exit 1 on a wrong HEAD or a missing file or line. CI runs it (and swb_specs.py check) on a checkout fetched by hash. Stdlib only.
"""
import glob, os, shutil, sys, tempfile

PIN = "495f7280b7d9a2eba9230d016c1b3d97bd10b2a6"  # swift-6.4.1-RELEASE, the source of toolchains/swift-build-patched (also swb_specs.PIN)

SWIFTPM_PIN = "f0065c5a061542acce0f3aa6394cc77c726c6577"  # swift-package-manager swift-6.4.1-RELEASE, the SwiftPM of the pinned toolchain

S = "Sources/"
CITES = [  # (file, line, text the line holds)
    (S + "SWBCore/Settings/Settings.swift", 2982, "table.push(BuiltinMacros.SDKROOT, literal: sdk.path.str)"),
    # 4.INIX-575: deprecated architectures leave ARCHS (ingest.archs_layer)
    (S + "SWBCore/Settings/Settings.swift", 4412, "if sdk != nil, scope.evaluate(BuiltinMacros.__DIAGNOSE_DEPRECATED_ARCHS) {"),
    (S + "SWBCore/Settings/Settings.swift", 4424, "if spec.deprecatedError {"),
    (S + "SWBCore/Settings/Settings.swift", 4428, "else if !supportedArchDeploymentTarget && spec.errorOutsideDeploymentTargetRange {"),
    (S + "SWBCore/PlatformRegistry.swift", 556, 'items["IsDeploymentPlatform"]?.looselyTypedBoolValue ?? true'),
    (S + "SWBCore/SpecImplementations/ProductTypes.swift", 703, "platform?.isDeploymentPlatform == true && platform?.name != scope.evaluate(BuiltinMacros.HOST_PLATFORM)"),
    (S + "SWBCore/SpecImplementations/ProductTypes.swift", 706, 'table.push(BuiltinMacros.DEBUG_INFORMATION_FORMAT, literal: "dwarf-with-dsym")'),
    (S + "SWBCore/SpecImplementations/ProductTypes.swift", 665, "return !scope.evaluate(BuiltinMacros.TEST_HOST).isEmpty && !scope.evaluate(BuiltinMacros.DEPLOYMENT_LOCATION)"),
    (S + "SWBCore/SpecImplementations/ProductTypes.swift", 70, 'Path("@executable_path/Frameworks")'),
    (S + "SWBCore/SpecImplementations/ProductTypes.swift", 71, 'Path("@executable_path/../Frameworks")'),
    (S + "SWBCore/SpecImplementations/ProductTypes.swift", 779, "if !scope.evaluate(BuiltinMacros.LD_RUNPATH_SEARCH_PATHS).contains(frameworksRunpath) {"),
    (S + "SWBCore/SpecImplementations/ProductTypes.swift", 780, 'table.push(BuiltinMacros.LD_RUNPATH_SEARCH_PATHS, BuiltinMacros.namespace.parseStringList(["$(inherited)", frameworksRunpath]))'),
    (S + "SWBCore/Settings/Settings.swift", 3423, "addPreviewsOverrides(sdk: sdk)"),
    (S + "SWBCore/Settings/Settings.swift", 3505, "guard !scope.evaluate(BuiltinMacros.SWIFT_VERSION).isEmpty else {"),
    (S + "SWBCore/Settings/Settings.swift", 3511, 'guard optLevel == "-Onone" else {'),
    (S + "SWBCore/Settings/Settings.swift", 3542, "table.push(BuiltinMacros.ENABLE_PREVIEWS, literal: false)"),
    (S + "SWBCore/Settings/Settings.swift", 3543, "table.push(BuiltinMacros.ENABLE_XOJIT_PREVIEWS, literal: false)"),
    (S + "SWBCore/Settings/Settings.swift", 3544, "table.push(BuiltinMacros.ENABLE_DEBUG_DYLIB, literal: false)"),
    (S + "SWBCore/Settings/Settings.swift", 5808, "switch (evaluate(BuiltinMacros.ENABLE_PREVIEWS), evaluate(BuiltinMacros.ENABLE_XOJIT_PREVIEWS)) {"),
    (S + "SWBCore/Settings/Settings.swift", 4659, "if scope.evaluate(BuiltinMacros.ENABLE_TESTING_SEARCH_PATHS) {"),
    (S + "SWBCore/Settings/Settings.swift", 4660, '"$(TEST_FRAMEWORK_SEARCH_PATHS$(TEST_BUILD_STYLE))"'),
    (S + "SWBCore/Settings/Settings.swift", 4661, 'table.push(BuiltinMacros.LIBRARY_SEARCH_PATHS, BuiltinMacros.namespace.parseStringList(["$(inherited)", "$(TEST_LIBRARY_SEARCH_PATHS$(TEST_BUILD_STYLE))"]))'),
    (S + "SWBCore/Settings/Settings.swift", 4662, 'table.push(BuiltinMacros.SWIFT_SYSTEM_INCLUDE_PATHS, BuiltinMacros.namespace.parseStringList(["$(inherited)", "$(TEST_LIBRARY_SEARCH_PATHS$(TEST_BUILD_STYLE))"]))'),
    (S + "SWBCore/Settings/Settings.swift", 4679, 'table.push(BuiltinMacros.OTHER_SWIFT_FLAGS, BuiltinMacros.namespace.parseStringList(["$(inherited)"] + pluginFlags))'),
    (S + "SWBCore/Settings/Settings.swift", 4742, 'let testingPluginsPath = "/usr/lib/swift/host/plugins/testing"'),
    (S + "SWBCore/Settings/Settings.swift", 4748, 'let toolchainPathPrefix = isDefault ? "$(TOOLCHAIN_DIR)" : defaultToolchain.path.str'),
    (S + "SWBCore/Settings/Settings.swift", 4749, 'return ["-plugin-path", "\\(toolchainPathPrefix)\\(testingPluginsPath)"]'),
    (S + "SWBCore/Settings/Settings.swift", 4893, "let overrides = productType.overridingBuildSettings(createScope(sdkToUse: baseSDK), platform: specLookupContext.platform)"),
    (S + "SWBCore/Settings/Settings.swift", 4972, "if target is StandardTarget && scope.evaluate(BuiltinMacros.ENABLE_DEFAULT_SEARCH_PATHS) {"),
    (S + "SWBCore/Settings/Settings.swift", 4986, "if scope.evaluateAsString(macro).isEmpty || scope.evaluate(macro) {"),
    (S + "SWBCore/Settings/Settings.swift", 4989, '"$(BUILT_PRODUCTS_DIR)/include", "$(inherited)"'),
    (S + "SWBCore/Settings/Settings.swift", 4991, '"$(BUILT_PRODUCTS_DIR)", "$(inherited)"'),
    # 4.INIX-550: ARCHS, run destinations, Mac Catalyst, the SDK's and the code's built-in settings
    (S + "SWBCore/Settings/Settings.swift", 4253, "private func addStandardArchitecturesOverride(_ specLookupContext: any SpecLookupContext, _ deploymentTarget: Version?, _ sdk: SDK?) {"),
    (S + "SWBCore/Settings/Settings.swift", 4262, "return range.contains(deploymentTarget)"),
    (S + "SWBCore/Settings/Settings.swift", 3880, "let targetSupportsDestinationPlatform: Bool = targetSupportedPlatforms.contains { $0 === destinationPlatform }"),
    (S + "SWBCore/Settings/Settings.swift", 3883, "pushTable(.exported) { $0.push(BuiltinMacros.ONLY_ACTIVE_ARCH, literal: false) }"),
    (S + "SWBCore/Settings/Settings.swift", 3762, "let supportsMacCatalyst = Settings.supportsMacCatalyst(scope: scope, core: core)"),
    (S + "SWBCore/Settings/Settings.swift", 1492, "if boundProperties.sdkVariant?.isMacCatalyst == true {"),
    (S + "SWBCore/Settings/Settings.swift", 1522, "if parameters.activeRunDestination?.isMacCatalyst == true,"),
    (S + "SWBCore/Settings/Settings.swift", 1563, "let boundDeploymentTarget = bindDeploymentTarget(boundProperties.platform, boundProperties.sdk, boundProperties.sdkVariant)"),
    (S + "SWBCore/Settings/Settings.swift", 5203, "let minimumDeploymentTarget = sdkVariant.minimumDeploymentTarget ?? Version(13, 0)"),
    (S + "SWBCore/Settings/Settings.swift", 5235, "getMacOSDeploymentTargetFromIOSDeploymentTarget = true"),
    (S + "SWBCore/Settings/Settings.swift", 2528, "platformTable.pushContentsOf(platform.defaultSettingsTable)"),
    (S + "SWBCore/Settings/Settings.swift", 2684, "sdkTable.push(BuiltinMacros.SWIFT_PLATFORM_TARGET_PREFIX, literal: llvmTargetTripleSys)"),
    (S + "SWBCore/Settings/Settings.swift", 2688, 'sdkTable.push(BuiltinMacros.LLVM_TARGET_TRIPLE_SUFFIX, literal: "-\\(llvmTargetTripleEnvironment)")'),
    (S + "SWBCore/Settings/Settings.swift", 3142, 'table.push(BuiltinMacros.CONFIGURATION_BUILD_DIR, Static { BuiltinMacros.namespace.parseString("$(BUILD_DIR)/$(CONFIGURATION)$(EFFECTIVE_PLATFORM_NAME)") })'),
    (S + "SWBCore/Settings/Settings.swift", 3148, 'table.push(BuiltinMacros.TARGET_TEMP_DIR, Static { BuiltinMacros.namespace.parseString("$(CONFIGURATION_TEMP_DIR)/$(TARGET_NAME)$(TARGET_TEMP_DIR_SUFFIX).build") })'),
    (S + "SWBCore/Settings/Settings.swift", 3151, 'table.push(BuiltinMacros.DEVELOPMENT_LANGUAGE, literal: project.developmentRegion ?? "en")'),
    (S + "SWBCore/Settings/Settings.swift", 3184, "table.push(BuiltinMacros.XCODE_VERSION_MAJOR, literal: xcodeMajorStr)"),
    (S + "SWBCore/Settings/Settings.swift", 3192, 'table.push(BuiltinMacros.PROJECT, Static { BuiltinMacros.namespace.parseString("$(PROJECT_NAME)") })'),
    (S + "SWBCore/Settings/Settings.swift", 4283, "table.push(BuiltinMacros.ACTION, literal: parameters.action.actionName)"),
    (S + "SWBCore/Settings/Settings.swift", 4284, "table.push(BuiltinMacros.BUILD_COMPONENTS, literal: parameters.action.buildComponents)"),
    (S + "SWBCore/Settings/Settings.swift", 4588, 'table.push(BuiltinMacros.GCC_VERSION, literal: "com.apple.compilers.llvm.clang.1_0")'),
    (S + "SWBCore/Settings/Settings.swift", 4654, "table.push(BuiltinMacros.SWIFT_ENABLE_TESTABILITY, literal: true)"),
    (S + "SWBCore/Settings/Settings.swift", 4802, 'let macro = userNamespace.lookupOrDeclareMacro(UserDefinedMacroDeclaration.self, "OBJECT_FILE_DIR_\\(variant)")'),
    (S + "SWBCore/Settings/Settings.swift", 2188, "table.push(BuiltinMacros.STRIP_INSTALLED_PRODUCT, literal: !scope.evaluate(BuiltinMacros.UNSTRIPPED_PRODUCT))"),
    (S + "SWBCore/SDKRegistry.swift", 344, 'modifiedSettings["IS_MACCATALYST"] = .plString("YES")'),
    (S + "SWBCore/SDKRegistry.swift", 348, 'modifiedSettings["IS_MACCATALYST"] = .plString("NO")'),
    (S + "SWBCore/SDKRegistry.swift", 753, 'let variantName = (name == "macosx" ? "macos" : name)'),
    (S + "SWBApplePlatform/Plugin.swift", 257, 'case "macosx", "iphonesimulator", "appletvsimulator", "watchsimulator":'),
    (S + "SWBApplePlatform/Plugin.swift", 343, 'guard variant?.llvmTargetTripleVendor == "apple" else {'),
    # 4.INIX-561: aggregate targets, and a setting that names itself
    (S + "SWBCore/Settings/Settings.swift", 3213, "guard let target = genericTarget as? StandardTarget else { return }"),
    (S + "SWBCore/Settings/Settings.swift", 4972, "if target is StandardTarget && scope.evaluate(BuiltinMacros.ENABLE_DEFAULT_SEARCH_PATHS) {"),
    (S + "SWBCore/Settings/Settings.swift", 2369, "table.push(BuiltinMacros.PRODUCT_TYPE, literal: standardTarget.productTypeIdentifier)"),
    (S + "SWBCore/Settings/Settings.swift", 2372, "if target.type == .aggregate {"),
    (S + "SWBCore/Settings/Settings.swift", 2374, "table.push(BuiltinMacros.EAGER_COMPILATION_ALLOW_SCRIPTS, literal: false)"),
    (S + "SWBMacro/MacroEvaluationScope.swift", 385, "if macro === currentContext.macro {"),
    (S + "SWBMacro/MacroEvaluationScope.swift", 386, "return currentContext.nextInheritedValue()"),
    # 4.INIX-561: the linked run paths (ingest.Project.linked_run_paths)
    (S + "SWBCore/SpecImplementations/Tools/LinkerTools.swift", 414, "let shouldEmitRPathForSwiftConcurrency = UserDefaults.allowRuntimeSearchPathAdditionForSwiftConcurrency && !supportsSwiftConcurrencyNatively"),
    (S + "SWBCore/SpecImplementations/Tools/LinkerTools.swift", 415, "let shouldEmitRPathForSwiftSpan = !cbc.scope.evaluate(BuiltinMacros.DISABLE_SWIFT_SPAN_COMPATIBILITY_RPATH) && !supportsSwiftSpanNatively"),
    (S + "SWBCore/SpecImplementations/Tools/LinkerTools.swift", 424, "&& cbc.producer.platform?.minimumOSForSwiftInTheOS != nil {"),
    (S + "SWBCore/SpecImplementations/Tools/LinkerTools.swift", 427, 'runpathSearchPaths.insert( swiftABIVersion.flatMap { "/usr/lib/swift-\\($0)" } ?? "/usr/lib/swift", at: 0)'),
    (S + "SWBCore/PlatformRegistry.swift", 269, "return Version(10, 15)"),
    (S + "SWBCore/SDKRegistry.swift", 409, 'self.minimumOSForSwiftInTheOS = try (supportedTargetDict["SwiftOSRuntimeMinimumDeploymentTarget"]?.stringValue).map { try Version($0) }'),
    (S + "SWBCore/SDKRegistry.swift", 411, 'self.minimumOSForSwiftSpan = try (supportedTargetDict["SwiftSpanMinimumDeploymentTarget"]?.stringValue).map { try Version($0) }'),
    (S + "SWBUtil/UserDefaults.swift", 292, 'return hasValue(forKey: "AllowRuntimeSearchPathAdditionForSwiftConcurrency") ? bool(forKey: "AllowRuntimeSearchPathAdditionForSwiftConcurrency") : true'),
    (S + "SWBCore/Settings/Settings.swift", 150, 'if core.xcodeProductBuildVersion <= (try! ProductBuildVersion("17A1")) {'),
    (S + "SWBUtil/ProcessInfo.swift", 413, 'return "@loader_path"'),
]
SWIFTPM_CITES = [  # (file, line, text) in swift-package-manager at SWIFTPM_PIN: ingest.Project.linked_run_paths, package clients
    (S + "SwiftBuildSupport/PackagePIFProjectBuilder+Modules.swift", 897, "var rpaths: [String] = impartedSettings[.LD_RUNPATH_SEARCH_PATHS] ?? []"),
    (S + "SwiftBuildSupport/PackagePIFProjectBuilder+Modules.swift", 899, 'rpaths.append("$(RPATH_ORIGIN)")'),
    (S + "SwiftBuildSupport/PackagePIFProjectBuilder+Modules.swift", 900, "if pifBuilder.addLocalRpaths == .always {"),
    (S + "SwiftBuildSupport/PackagePIFProjectBuilder+Modules.swift", 901, 'impartedSettings[.LD_RUNPATH_SEARCH_PATHS] = rpaths + ["$(inherited)"]'),
    (S + "SwiftBuildSupport/PackagePIFProjectBuilder+Modules.swift", 908, 'rpaths.append("$(BUILT_PRODUCTS_DIR)/PackageFrameworks")'),
    (S + "SwiftBuildSupport/PackagePIFProjectBuilder+Modules.swift", 909, 'impartedDebugSettings[.LD_RUNPATH_SEARCH_PATHS] = rpaths + ["$(inherited)"]'),
    (S + "SwiftBuildSupport/PackagePIFBuilder.swift", 239, "addLocalRpaths: AddLocalRpaths = .always,"),
    # Xcode 27's Release links carry neither run path: its SwiftPM is .debugOnly (4.INIX-575 oracle, run 41034642827)
    (S + "SwiftBuildSupport/PackagePIFBuilder.swift", 194, "/// Add rpaths only in the Debug configuration."),
    (S + "SwiftBuildSupport/PackagePIFBuilder.swift", 195, "case debugOnly"),
]
SPECS = [  # (spec file, line, text): also checked in the installed bundle copy
    ("SWBCore/Specs/NativeBuildSystem.xcspec", 81, "Name = SHALLOW_BUNDLE;"),
    ("SWBCore/Specs/NativeBuildSystem.xcspec", 83, "DefaultValue = NO;"),
    ("SWBUniversalPlatform/Specs/ProductTypes.xcspec", 353, "ENABLE_TESTING_SEARCH_PATHS = YES;"),
    ("SWBUniversalPlatform/Specs/ProductTypes.xcspec", 359, 'LD_RUNPATH_SEARCH_PATHS = "$(inherited) $(LD_RUNPATH_SEARCH_PATHS_SHALLOW_BUNDLE_$(SHALLOW_BUNDLE))";'),
    ("SWBUniversalPlatform/Specs/ProductTypes.xcspec", 360, 'LD_RUNPATH_SEARCH_PATHS_SHALLOW_BUNDLE_YES = "@loader_path/Frameworks";'),
    ("SWBUniversalPlatform/Specs/ProductTypes.xcspec", 361, 'LD_RUNPATH_SEARCH_PATHS_SHALLOW_BUNDLE_NO = "@loader_path/../Frameworks";'),
    ("SWBApplePlatform/Specs/DarwinProductTypes.xcspec", 115, "BasedOn = com.apple.product-type.bundle.unit-test;"),
    ("SWBApplePlatform/Specs/DarwinProductTypes.xcspec", 120, 'USES_XCTRUNNER = "YES";'),
    ("SWBUniversalPlatform/Specs/Swift.xcspec", 348, 'DefaultValue = "-O";'),
    ("SWBUniversalPlatform/Specs/Swift.xcspec", 350, '"-Owholemodule" = ("-O", "-whole-module-optimization");'),
    ("SWBUniversalPlatform/Specs/Swift.xcspec", 383, "Condition = \"!$(SWIFT_WHOLE_MODULE_OPTIMIZATION) && $(SWIFT_OPTIMIZATION_LEVEL) != '-Owholemodule'\";"),
    ("SWBCore/Specs/CoreBuildSystem.xcspec", 149, 'DefaultValue = "$(ENABLE_DEFAULT_HEADER_SEARCH_PATHS)";'),
    ("SWBCore/Specs/CoreBuildSystem.xcspec", 154, "DefaultValue = YES;"),
    ("SWBCore/Specs/CoreBuildSystem.xcspec", 3675, "Name = ENABLE_TESTING_SEARCH_PATHS;"),
    ("SWBCore/Specs/CoreBuildSystem.xcspec", 3677, "DefaultValue = NO;"),
    ("SWBUniversalPlatform/Specs/PackageTypes.xcspec", 162, 'SHALLOW_BUNDLE_TRIPLE = "$(SWIFT_PLATFORM_TARGET_PREFIX)$(LLVM_TARGET_TRIPLE_SUFFIX)";'),
    ("SWBUniversalPlatform/Specs/PackageTypes.xcspec", 164, 'SHALLOW_BUNDLE = "$(SHALLOW_BUNDLE_PLATFORM:default=YES)";'),
    ("SWBApplePlatform/Specs/DarwinProductTypes.xcspec", 35, 'LD_RUNPATH_SEARCH_PATHS = "$(LD_RUNPATH_SEARCH_PATHS_$(IS_MACCATALYST))";'),
    ("SWBApplePlatform/Specs/DarwinProductTypes.xcspec", 36, 'LD_RUNPATH_SEARCH_PATHS_YES = ( "@loader_path/../Frameworks", );'),
    ("SWBApplePlatform/Specs/DarwinProductTypes.xcspec", 51, '__IS_NOT_SIMULATOR = "$(__IS_NOT_SIMULATOR$(LLVM_TARGET_TRIPLE_SUFFIX:identifier):default=YES)";'),
]

def head(root):
    """The commit the checkout is at: .git/HEAD, detached (a sha) or a ref."""
    try: h = open(os.path.join(root, ".git", "HEAD"), encoding="utf-8").read().strip()
    except OSError: return None
    if h.startswith("ref: "):
        try: return open(os.path.join(root, ".git", h[5:]), encoding="utf-8").read().strip()
        except OSError: return None
    return h

def check_lines(root, pin, cites, bad):
    h = head(root)
    if h != pin: bad.append("%s is at %s, not %s" % (root, h or "no git HEAD", pin))
    for f, n, text in cites:
        try: lines = open(os.path.join(root, f), encoding="utf-8").read().split("\n")
        except OSError: bad.append("%s: missing file" % f); continue
        if n > len(lines) or text not in lines[n - 1]: bad.append("%s:%d does not hold %r" % (f, n, text))

def main(root, specs=None, pin=PIN, swiftpm=None, swiftpm_pin=SWIFTPM_PIN):
    bad = []
    check_lines(root, pin, CITES + [(S + f, n, t) for f, n, t in SPECS], bad)
    if swiftpm: check_lines(swiftpm, swiftpm_pin, SWIFTPM_CITES, bad)
    if specs:  # the bundle copy carries the same spec text (line numbers are those of the source)
        for f, _, text in SPECS:
            copies = glob.glob(os.path.join(specs, "SwiftBuild_%s.bundle" % f.split("/")[0], os.path.basename(f)))
            if not copies or not any(text in open(c, encoding="utf-8").read() for c in copies): bad.append("%s: %r not in installed %s" % (specs, text, os.path.basename(f)))
    for b in bad: print("swb_rules_check: " + b)
    print("swb_rules_check: %d source lines, %d spec lines%s%s, %d missing" % (len(CITES), len(SPECS), " (also in the installed bundles)" if specs else "",
                                                                         ", %d SwiftPM lines" % len(SWIFTPM_CITES) if swiftpm else "", len(bad)))
    return 1 if bad else 0

def self_test():
    """A checkout holding every cited line passes; a wrong HEAD, a changed line or a missing file fails."""
    d = tempfile.mkdtemp(prefix="swb_rules_check.")
    try:
        files = {}
        for f, n, text in CITES + [(S + f, n, t) for f, n, t in SPECS]:
            files.setdefault(f, {})[n] = text
        def write(skip_file=None, change=None):
            shutil.rmtree(d); os.makedirs(os.path.join(d, ".git"))
            open(os.path.join(d, ".git", "HEAD"), "w").write(PIN + "\n")
            for f, ls in files.items():
                if f == skip_file: continue
                body = ["" for _ in range(max(ls))]
                for n, t in ls.items(): body[n - 1] = "    " + (t[:-1] + "#" if (f, n) == change else t)
                os.makedirs(os.path.dirname(os.path.join(d, f)), exist_ok=True)
                open(os.path.join(d, f), "w", encoding="utf-8").write("\n".join(body) + "\n")
        out = []
        write(); out.append(main(d) == 0)
        # SwiftPM: the same checks on a second checkout
        p = d + "-swiftpm"
        def write_spm(change=False, pin=SWIFTPM_PIN):
            shutil.rmtree(p, ignore_errors=True); os.makedirs(os.path.join(p, ".git"))
            open(os.path.join(p, ".git", "HEAD"), "w").write(pin + "\n")
            for f, n, t in SWIFTPM_CITES:
                fp = os.path.join(p, f); os.makedirs(os.path.dirname(fp), exist_ok=True)
                body = open(fp, encoding="utf-8").read().split("\n") if os.path.exists(fp) else []
                body += [""] * (n - len(body))
                body[n - 1] = "    " + (t[:-1] + "#" if change and (f, n) == SWIFTPM_CITES[0][:2] else t)
                open(fp, "w", encoding="utf-8").write("\n".join(body))
        try:
            write_spm(); out.append(main(d, swiftpm=p) == 0)
            write_spm(pin="0" * 40); out.append(main(d, swiftpm=p) == 1)
            write_spm(change=True); out.append(main(d, swiftpm=p) == 1)
        finally:
            shutil.rmtree(p, ignore_errors=True)
        write(); out.append(main(d, pin="0" * 40) == 1)
        f0, n0, _ = CITES[0]; write(change=(f0, n0)); out.append(main(d) == 1)
        write(skip_file=S + SPECS[0][0]); out.append(main(d) == 1)
        ok = all(out)
        print("swb_rules_check self-test: %s (pass, SwiftPM pass, SwiftPM wrong HEAD, SwiftPM changed line, wrong HEAD, changed line, missing file: %s)" % ("ok" if ok else "FAILED", out))
        return 0 if ok else 1
    finally:
        shutil.rmtree(d, ignore_errors=True)

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: sys.exit(self_test())
    a = sys.argv[1:]
    spm = a[a.index("--swiftpm") + 1] if "--swiftpm" in a else None
    a = [x for i, x in enumerate(a) if x != "--swiftpm" and (i == 0 or a[i - 1] != "--swiftpm")]
    sys.exit(main(*a[:2], swiftpm=spm))
