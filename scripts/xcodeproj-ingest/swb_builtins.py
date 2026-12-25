"""4.INIX-550: swift-build's spec registry over the vendored swb_specs.json (swift-build PIN, see swb_specs.py), for ingest.py.

Domains and lookups follow SWBCore/SpecImplementations/SpecRegistry.swift (getDomainSearchListForDomain: the domain, its inclusions depth first, then the
default domain ""); the Apple platform domain inclusions are SWBApplePlatform/Plugin.swift:164-177 (specificationDomains). An option list is flattened
over BasedOn, the derived spec's option winning (effectiveFlattenedBuildOptions). File:line are of swift-build PIN.
"""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))

INCLUSIONS = {"macosx": ["darwin"], "driverkit": ["darwin"], "embedded-shared": ["darwin"], "embedded": ["embedded-shared"],
              "embedded-simulator": ["embedded-shared"]}
for _p in ("iphone", "appletv", "watch", "xr"):
    INCLUSIONS[_p + "os"] = [_p + "os-shared", "embedded"]
    INCLUSIONS[_p + "simulator"] = [_p + "os-shared", "embedded-simulator"]

def search_list(domain):
    out = []
    def visit(d):
        if d in out: return
        out.append(d)
        for i in INCLUSIONS.get(d, []): visit(i)
    if domain: visit(domain)
    visit("")
    return out

def version(v):
    """A deployment target or range bound as a comparable tuple ("10.4.4" -> (10, 4, 4)); swift-build's Version pads with zeros."""
    parts = [int(x) for x in re.findall(r"\d+", str(v))[:3]]
    return tuple(parts + [0] * (3 - len(parts)))

class Registry:
    def __init__(self, doc=None):
        if doc is None:
            with open(os.path.join(HERE, "swb_specs.json"), encoding="utf-8") as f: doc = json.load(f)
        self.pin = doc["swift_build"]
        self.by = {}
        for s in doc["specs"]:
            self.by[(s["domain"], s["id"])] = s  # a later spec with the same identifier in the same domain replaces the earlier one

    def lookup(self, ident, domain=""):
        if ":" in ident:  # "default:com.apple.product-type.bundle" names the domain ("default" is "")
            d, ident = ident.split(":", 1)
            return self.by.get(("" if d == "default" else d, ident))
        for d in search_list(domain):
            if (d, ident) in self.by: return self.by[(d, ident)]
        return None

    def visible(self, domain, types):
        """Every spec of the given types visible from the domain, the most specific domain's spec for each identifier."""
        seen, out = set(), []
        for d in search_list(domain):
            for (sd, ident), s in self.by.items():
                if sd == d and s["type"] in types and ident not in seen:
                    seen.add(ident); out.append(s)
        return out

    def base(self, spec):
        b = spec.get("BasedOn")
        if not b: return None
        if ":" in b: return self.lookup(b)
        # a spec based on its own identifier is based on the next domain down that defines it
        sl = search_list(spec["domain"])
        start = sl.index(spec["domain"]) + 1 if b == spec["id"] else 0
        for d in sl[start:]:
            if (d, b) in self.by: return self.by[(d, b)]
        return None

    def chain(self, spec):
        """The spec and its BasedOn ancestors, the spec first."""
        out = []
        while spec is not None and spec not in out:
            out.append(spec); spec = self.base(spec)
        return out

    def options(self, spec):
        """name -> (type, default) over the BasedOn chain, the derived spec winning."""
        out = {}
        for s in reversed(self.chain(spec)):
            for name, typ, default in s.get("options", []):
                out[name] = (typ, default)
        return out

    def property_layer(self, spec, key):
        """DefaultBuildProperties (product types) or DefaultBuildSettings (package types) over the BasedOn chain, base first."""
        out = {}
        for s in reversed(self.chain(spec)):
            out.update(s.get(key, {}) or {})
        return out

    # ---- architectures (SWBCore/SpecImplementations/Specs.swift:150-260 ArchitectureSpec; Settings.swift:2588-2602 addPlatformSettings) ----
    def arch_specs(self, domain):
        return sorted(self.visible(domain, ("Architecture",)), key=lambda s: s["id"])

    def arch_settings(self, domain):
        """ARCHS_STANDARD and the other ArchitectureSetting lists of the platform's virtual architectures (RealArchitectures), Settings.swift:2593-2598."""
        return {s["ArchitectureSetting"]: list(s["RealArchitectures"]) for s in self.arch_specs(domain) if s.get("ArchitectureSetting") and "RealArchitectures" in s}

    def archs_standard(self, domain, deployment_target, pointer_auth=False):
        """addStandardArchitecturesOverride (Settings.swift:4253-4274): ARCHS_STANDARD less each architecture whose DeploymentTargetRange (lower bound
        inclusive, upper bound exclusive, Specs.swift:226-243) does not hold the deployment target, plus arm64e when ENABLE_POINTER_AUTHENTICATION is on."""
        archs = self.arch_settings(domain).get("ARCHS_STANDARD", [])
        specs = {s["id"]: s for s in self.arch_specs(domain)}
        out = []
        for a in archs:
            r = specs.get(a, {}).get("DeploymentTargetRange")
            if r and deployment_target and not (version(r[0]) <= version(deployment_target) < version(r[1])): continue
            out.append(a)
        if pointer_auth and "arm64" in out and "arm64e" not in out: out.append("arm64e")
        return out

# ---------- the built-in layers below the project (Settings.swift:1440-1500 createSettingsTable push order) ----------

TOOL_TYPES = ("Compiler", "Linker", "Tool")  # CommandLineToolSpec and its subclasses

def value(typ, v):
    """A spec DefaultValue as a setting string: a list is space-joined, like a pbxproj list value."""
    if isinstance(v, list): return " ".join('"%s"' % x if (not x or " " in x) else x for x in v)
    return v

def _layer(pairs):
    return [(k, [], v) for k, v in pairs]

def tool_defaults(reg, domain):
    """unionedToolDefaults (Settings.swift:73-106): every command line tool's flattened options in the domain; one assignment per setting (a conflict
    is an error there, so the first one is as good as any); OutputFormat and OutputPath are skipped."""
    out = {}
    for s in reg.visible(domain, TOOL_TYPES):
        for name, (typ, d) in reg.options(s).items():
            if d is None or name in ("OutputFormat", "OutputPath") or name in out: continue
            out[name] = value(typ, d)
    return out

# computeUniversalDefaults (Settings.swift:110-158): constants; the developer paths are pushed as literals of core.developerPath, written here
# relative to $(DEVELOPER_DIR), which is the Mac's own path (a host input).
UNIVERSAL = [("OS", "MACOS"), ("arch", "undefined_arch"), ("variant", "normal"),
             ("SYSTEM_APPS_DIR", "/Applications"), ("SYSTEM_ADMIN_APPS_DIR", "/Applications/Utilities"), ("SYSTEM_DEMOS_DIR", "/Applications/Extras"),
             ("SYSTEM_LIBRARY_DIR", "/System/Library"), ("SYSTEM_CORE_SERVICES_DIR", "/System/Library/CoreServices"),
             ("SYSTEM_DOCUMENTATION_DIR", "/Library/Documentation"), ("SYSTEM_LIBRARY_EXECUTABLES_DIR", ""), ("SYSTEM_DEVELOPER_EXECUTABLES_DIR", ""),
             ("LOCAL_ADMIN_APPS_DIR", "/Applications/Utilities"), ("LOCAL_APPS_DIR", "/Applications"), ("LOCAL_DEVELOPER_DIR", "/Library/Developer"),
             ("LOCAL_DEVELOPER_EXECUTABLES_DIR", ""), ("LOCAL_LIBRARY_DIR", "/Library"),
             ("USER_APPS_DIR", "$(HOME)/Applications"), ("USER_LIBRARY_DIR", "$(HOME)/Library"),
             ("VALIDATE_DEVELOPMENT_ASSET_PATHS", "YES_ERROR"), ("DIAGNOSE_MISSING_TARGET_DEPENDENCIES", "YES"),
             # addCalculatedUniversalDefaults (:160-226)
             ("LEGACY_DEVELOPER_DIR", "$(DEVELOPER_DIR)/../PlugIns/Xcode3Core.ideplugin/Contents/SharedSupport/Developer"),
             ("SYSTEM_DEVELOPER_DIR", "$(DEVELOPER_DIR)"), ("SYSTEM_DEVELOPER_APPS_DIR", "$(DEVELOPER_DIR)/Applications"),
             ("DEVELOPER_APPLICATIONS_DIR", "$(DEVELOPER_DIR)/Applications"), ("DEVELOPER_LIBRARY_DIR", "$(DEVELOPER_DIR)/Library"),
             ("DEVELOPER_FRAMEWORKS_DIR", "$(DEVELOPER_DIR)/Library/Frameworks"), ("DEVELOPER_FRAMEWORKS_DIR_QUOTED", "$(DEVELOPER_DIR)/Library/Frameworks"),
             ("SYSTEM_DEVELOPER_JAVA_TOOLS_DIR", "$(DEVELOPER_DIR)/Applications/Java Tools"),
             ("SYSTEM_DEVELOPER_PERFORMANCE_TOOLS_DIR", "$(DEVELOPER_DIR)/Applications/Performance Tools"),
             ("SYSTEM_DEVELOPER_GRAPHICS_TOOLS_DIR", "$(DEVELOPER_DIR)/Applications/Graphics Tools"),
             ("SYSTEM_DEVELOPER_UTILITIES_DIR", "$(DEVELOPER_DIR)/Applications/Utilities"),
             ("SYSTEM_DEVELOPER_DEMOS_DIR", "$(DEVELOPER_DIR)/Applications/Utilities/Built Examples"),
             ("SYSTEM_DEVELOPER_DOC_DIR", "$(DEVELOPER_DIR)/ADC Reference Library"),
             ("SYSTEM_DEVELOPER_TOOLS_DOC_DIR", "$(DEVELOPER_DIR)/ADC Reference Library/documentation/DeveloperTools"),
             ("SYSTEM_DEVELOPER_RELEASENOTES_DIR", "$(DEVELOPER_DIR)/ADC Reference Library/releasenotes"),
             ("SYSTEM_DEVELOPER_TOOLS_RELEASENOTES_DIR", "$(DEVELOPER_DIR)/ADC Reference Library/releasenotes/DeveloperTools"),
             ("SYSTEM_DEVELOPER_TOOLS", "$(DEVELOPER_DIR)/Tools"), ("DEVELOPER_TOOLS_DIR", "$(DEVELOPER_DIR)/Tools"),
             ("SYSTEM_DEVELOPER_USR_DIR", "$(DEVELOPER_DIR)/usr"), ("DEVELOPER_USR_DIR", "$(DEVELOPER_DIR)/usr"),
             ("SYSTEM_DEVELOPER_BIN_DIR", "$(DEVELOPER_DIR)/usr/bin"), ("DEVELOPER_BIN_DIR", "$(DEVELOPER_DIR)/usr/bin"),
             ("DEVELOPER_SDK_DIR", "$(DEVELOPER_DIR)/Platforms/MacOSX.platform/Developer/SDKs"),
             ("XCODE_APP_SUPPORT_DIR", "$(DEVELOPER_DIR)/Library/Xcode"),
             # :224-225: every platform the build service registered, sorted: the Apple platforms and the Android, QNX and WebAssembly plugins
             # (SWBAndroidPlatform, SWBQNXPlatform, SWBWebAssemblyPlatform load on a macOS host; Xcode 26 and 27 oracle)
             ("AVAILABLE_PLATFORMS", "android appletvos appletvsimulator driverkit iphoneos iphonesimulator macosx qnx watchos watchsimulator webassembly xros xrsimulator")]

# getInternalDefaults (Settings.swift:516-583), feature flags off.
INTERNAL = [("SWIFT_UNEXTENDED_MODULE_MAP_PATH", "$(TARGET_TEMP_DIR)/unextended-module.modulemap"),
            ("SWIFT_UNEXTENDED_VFS_OVERLAY_PATH", "$(TARGET_TEMP_DIR)/unextended-module-overlay.yaml"),
            ("SWIFT_UNEXTENDED_INTERFACE_HEADER_PATH", "$(TARGET_TEMP_DIR)/unextended-interface-header.h"),
            ("TAPI_OUTPUT_PATH", "$(TARGET_BUILD_DIR)/$(CONTENTS_FOLDER_PATH)/$(EXECUTABLE_PREFIX)$(PRODUCT_NAME)$(EXECUTABLE_VARIANT_SUFFIX).tbd"),
            ("EAGER_LINKING_INTERMEDIATE_TBD_DIR", "$(OBJROOT)/EagerLinkingTBDs/$(CONFIGURATION)$(EFFECTIVE_PLATFORM_NAME)"),
            ("EAGER_LINKING_INTERMEDIATE_TBD_PATH", "$(EAGER_LINKING_INTERMEDIATE_TBD_DIR)/$(CONTENTS_FOLDER_PATH)/$(EXECUTABLE_PREFIX)$(PRODUCT_NAME)$(EXECUTABLE_VARIANT_SUFFIX).tbd"),
            ("CLANG_EXPLICIT_MODULES_OUTPUT_PATH", "$(OBJROOT)/ExplicitPrecompiledModules"),
            ("SWIFT_EXPLICIT_MODULES_OUTPUT_PATH", "$(OBJROOT)/SwiftExplicitPrecompiledModules"),
            ("SDK_EXPLICIT_MODULES_OUTPUT_PATH", "$(DERIVED_DATA_DIR)/SDKExplicitPrecompiledModules"),
            ("COMPILATION_CACHE_PLUGIN_PATH", "$(DEVELOPER_USR_DIR)/lib/libToolchainCASPlugin.dylib"),
            ("SWIFT_USE_INTEGRATED_DRIVER", "YES"), ("USE_SWIFT_RESPONSE_FILE", "YES"), ("ENABLE_POINTER_AUTHENTICATION", "NO"),
            ("ENABLE_ADDITIONAL_CODESIGN_INPUT_TRACKING", "YES"), ("ENABLE_ADDITIONAL_CODESIGN_INPUT_TRACKING_FOR_SCRIPT_OUTPUTS", "YES")]

# addBuiltins after the builtins table (Settings.swift:2094-2128) for a scheme build with a derived data path (xcodebuild -derivedDataPath), on a Mac host.
ADD_BUILTINS = [("STRINGS_FILE_INFOPLIST_RENAME", "YES"), ("KEEP_GLOBAL_MODULE_CACHE_DIRECTORY", "YES"),
                ("COMPILATION_CACHE_CAS_PATH", "$(DERIVED_DATA_DIR)/CompilationCache.noindex"),
                ("COMPILATION_CACHE_KEEP_CAS_DIRECTORY", "YES"), ("CLANG_CACHE_FINE_GRAINED_OUTPUTS", "YES"), ("HOST_PLATFORM", "macosx"),
                # AppleSettingsBuilderExtension.addBuiltinDefaults (SWBApplePlatform/Plugin.swift:352-357), pushed at :2147-2156
                ("SWIFT_EMIT_CONST_VALUE_PROTOCOLS", "AppIntent EntityQuery AppEntity TransientEntity AppEnum AppShortcutProviding AppShortcutsProvider "
                 "AnyResolverProviding AppIntentsPackage DynamicOptionsProvider _IntentValueRepresentable _AssistantIntentsProvider _GenerativeFunctionExtractable "
                 "IntentValueQuery Resolver AppExtension ExtensionPointDefining")]

def project_dynamic(development_region=None):
    """getProjectDynamicSettings (Settings.swift:3124-3194), below the project's xcconfig, for per-configuration build locations; the paths of the
    workspace, the project and the user are host inputs. development_region: the pbxproj developmentRegion."""
    return [("PROJECT_TEMP_DIR", "$(OBJROOT)/$(PROJECT_NAME).build"),
            ("CONFIGURATION_BUILD_DIR", "$(BUILD_DIR)/$(CONFIGURATION)$(EFFECTIVE_PLATFORM_NAME)"),
            ("CONFIGURATION_TEMP_DIR", "$(PROJECT_TEMP_DIR)/$(CONFIGURATION)$(EFFECTIVE_PLATFORM_NAME)"),
            ("TARGET_TEMP_DIR", "$(CONFIGURATION_TEMP_DIR)/$(TARGET_NAME)$(TARGET_TEMP_DIR_SUFFIX).build"),
            ("TARGET_BUILD_DIR", "$(CONFIGURATION_BUILD_DIR)$(TARGET_BUILD_SUBPATH)"), ("BUILT_PRODUCTS_DIR", "$(CONFIGURATION_BUILD_DIR)"),
            ("DEVELOPMENT_LANGUAGE", development_region or "en"),
            ("BUILD_STYLE", "$(CONFIGURATION)"), ("PROJECT", "$(PROJECT_NAME)"), ("TEMP_DIR", "$(TARGET_TEMP_DIR)")]

def target_dynamic(ptype):
    """getTargetDynamicSettings (Settings.swift:2343-2375): over the project's settings, under the target's. A standard target adds its PRODUCT_TYPE
    (:2364-2370); an aggregate target (ptype None, 4.INIX-561) turns EAGER_COMPILATION_ALLOW_SCRIPTS off (:2372-2375)."""
    return [("TARGETNAME", "$(TARGET_NAME)"), ("PER_ARCH_CFLAGS", "$(PER_ARCH_CFLAGS_$(CURRENT_ARCH))"), ("PER_ARCH_LD", "$(LD_$(CURRENT_ARCH))"),
            ("PER_ARCH_LDPLUSPLUS", "$(LDPLUSPLUS_$(CURRENT_ARCH))"), ("PER_ARCH_OBJECT_FILE_DIR", "$(OBJECT_FILE_DIR_$(CURRENT_VARIANT))/$(CURRENT_ARCH)"),
            ("PER_VARIANT_CFLAGS", "$(OTHER_CFLAGS_$(CURRENT_VARIANT))"), ("PER_VARIANT_OBJECT_FILE_DIR", "$(OBJECT_FILE_DIR_$(CURRENT_VARIANT))"),
            ("PER_VARIANT_OTHER_LIPOFLAGS", "$(OTHER_LIPOFLAGS_$(CURRENT_VARIANT))")] + ([("PRODUCT_TYPE", ptype)] if ptype else [("EAGER_COMPILATION_ALLOW_SCRIPTS", "NO")])

# AppleSettingsBuilderExtension... preferredArchValue (SWBApplePlatform/Plugin.swift:253-264): PLATFORM_PREFERRED_ARCH (Settings.swift:2557-2559)
PREFERRED_ARCH = {"macosx": "x86_64", "iphonesimulator": "x86_64", "appletvsimulator": "x86_64", "watchsimulator": "x86_64",
                  "iphoneos": "arm64", "appletvos": "arm64", "watchos": "arm64"}

def build_system_defaults(reg, domain):
    """The native build system spec's flattened options (looked up in the default domain, Settings.swift:56-69 and :449-453), then the
    BuildSettings specs of the domain (:458-464)."""
    out = {}
    nat = reg.lookup("com.apple.build-system.native", "")
    for name, (typ, d) in reg.options(nat).items():
        if d is not None: out[name] = value(typ, d)
    for s in reg.visible(domain, ("BuildSettings",)):
        for name, (typ, d) in reg.options(s).items():
            if d is not None: out[name] = value(typ, d)
    return out

def product_layers(reg, domain, ptype):
    """addTargetProductSettings (Settings.swift:3211-3248): the default package type's DefaultBuildSettings, then the product type's
    DefaultBuildProperties, each over its BasedOn chain."""
    pt = reg.lookup(ptype, domain) if ptype else None
    if pt is None: return []
    pkgs = next((s.get("PackageTypes") for s in reg.chain(pt) if s.get("PackageTypes")), None)
    pk = reg.lookup(pkgs[0], domain) if pkgs else None
    out = []
    if pk is not None: out.append(_layer((k, value("", v)) for k, v in reg.property_layer(pk, "DefaultBuildSettings").items()))
    out.append(_layer((k, value("", v)) for k, v in reg.property_layer(pt, "DefaultBuildProperties").items()))
    return out

# The Apple platforms swift-build loads from Xcode's Platforms/<P>.platform/Info.plist (SWBCore/PlatformRegistry.swift): Name, FamilyName, the
# simulator/device pairing (FamilyPlatforms) and the deployment target setting (DEPLOYMENT_TARGET_SETTING_NAME in DefaultProperties).
# name: (FamilyName, Description (PLATFORM_DISPLAY_NAME), deployment target setting, device platform of a simulator, simulator platform of a device)
PLATFORMS = {
    "macosx": ("macOS", "macOS", "MACOSX_DEPLOYMENT_TARGET", None, None),
    "iphoneos": ("iOS", "iOS", "IPHONEOS_DEPLOYMENT_TARGET", None, "iphonesimulator"),
    "iphonesimulator": ("iOS", "iOS Simulator", "IPHONEOS_DEPLOYMENT_TARGET", "iphoneos", None),
    "appletvos": ("tvOS", "tvOS", "TVOS_DEPLOYMENT_TARGET", None, "appletvsimulator"),
    "appletvsimulator": ("tvOS", "tvOS Simulator", "TVOS_DEPLOYMENT_TARGET", "appletvos", None),
    "watchos": ("watchOS", "watchOS", "WATCHOS_DEPLOYMENT_TARGET", None, "watchsimulator"),
    "watchsimulator": ("watchOS", "watchOS Simulator", "WATCHOS_DEPLOYMENT_TARGET", "watchos", None),
    "xros": ("xrOS", "visionOS", "XROS_DEPLOYMENT_TARGET", None, "xrsimulator"),  # FamilyName xrOS (Xcode 26 XROS.platform/Info.plist; oracle)
    "xrsimulator": ("xrOS", "visionOS Simulator", "XROS_DEPLOYMENT_TARGET", "xros", None),
    "driverkit": ("DriverKit", "DriverKit", "DRIVERKIT_DEPLOYMENT_TARGET", None, None),
}

def is_simulator(p): return p.endswith("simulator")

def platform_layer(reg, sdk, pdata=None):
    """addPlatformSettings (Settings.swift:2464-2612) less the paths of the Mac (PLATFORM_DIR and the NATIVE_ARCH settings are host inputs).
    pdata: the platform's Info.plist (--platform-data), whose DefaultProperties follow SUPPORTED_PLATFORMS (:2527-2528); without it they are left out."""
    fam, disp, dts, dev, sim = PLATFORMS[sdk]
    out = [("DEPLOYMENT_TARGET_SETTING_NAME", dts)]
    if dev: out.append(("CORRESPONDING_DEVICE_PLATFORM_NAME", dev))
    if sim: out.append(("CORRESPONDING_SIMULATOR_PLATFORM_NAME", sim))
    out.append(("SUPPORTED_PLATFORMS", " ".join(sorted(p for p, v in PLATFORMS.items() if v[0] == fam))))  # :2524-2526, registry order
    if pdata: out += [(k, _plist_value(v)) for k, v in sorted(pdata.get("DefaultProperties", {}).items())]
    out += [("PLATFORM_NAME", sdk), ("PLATFORM_FAMILY_NAME", fam), ("PLATFORM_DISPLAY_NAME", disp),
            ("EFFECTIVE_PLATFORM_NAME", "" if sdk == "macosx" else "-" + sdk),  # Core.swift:631-643
            ("EFFECTIVE_PLATFORM_SUFFIX", "simulator" if is_simulator(sdk) else "os")]
    if sdk == "macosx":
        out += [("PLATFORM_DEVELOPER_" + k + "_DIR", "$(DEVELOPER_" + v + "_DIR)") for k, v in
                (("APPLICATIONS", "APPLICATIONS"), ("TOOLS", "TOOLS"), ("LIBRARY", "LIBRARY"), ("USR", "USR"), ("BIN", "BIN"), ("SDK", "SDK"))]
        out += [("MACOS_UNZIPPERED_TWIN_PREFIX_PATH", ""), ("IOS_UNZIPPERED_TWIN_PREFIX_PATH", "/System/iOSSupport")]
        out.append(("IS_MACCATALYST", "NO"))  # the macOS SDK's default variant "macos" (SWBCore/SDKRegistry.swift:346-349)
    else:
        out += [("PLATFORM_DEVELOPER_" + k + "_DIR", "$(PLATFORM_DIR)/Developer/" + v) for k, v in
                (("APPLICATIONS", "Applications"), ("TOOLS", "Tools"), ("LIBRARY", "Library"), ("USR", "usr"), ("BIN", "usr/bin"), ("SDK", "SDKs"))]
    if sdk in PREFERRED_ARCH: out.append(("PLATFORM_PREFERRED_ARCH", PREFERRED_ARCH[sdk]))
    specs = reg.arch_specs(sdk)
    out.append(("VALID_ARCHS", " ".join(s["id"] for s in specs if "RealArchitectures" not in s)))  # :2588-2590, real archs sorted by identifier
    out += sorted(reg.arch_settings(sdk).items())
    return [_assign(k, " ".join(v) if isinstance(v, list) else v) for k, v in out]

def _assign(key, v):
    """(name, [(dim, glob)], value) of a settings-table key that may carry [dim=glob] conditions."""
    return (re.sub(r'\[.*$', '', key), [tuple(c.split("=", 1)) for c in re.findall(r'\[([^\]]+)\]', key)], v)

def _plist_value(v):
    return " ".join(v) if isinstance(v, list) else ("YES" if v is True else "NO" if v is False else str(v))

# The settings a build takes from the host or the build request rather than from the specs: the Mac's paths, the user, the SDK's and the
# toolchain's locations and versions, Xcode's version, and the build directories xcodebuild chooses (-derivedDataPath). Anything that needs one
# of them stays a reference for the Mac to bind (ingest.fold) and is not compared as a built-in (builtins_compare.py).
HOST_INPUTS = frozenset("""DEVELOPER_DIR HOME USER UID GID GROUP PATH SDKROOT SDK_DIR
SDK_PRODUCT_BUILD_VERSION PROJECT_GUID PLATFORM_DIR PLATFORM_PRODUCT_BUILD_VERSION PLATFORM_DEVELOPER_SDK_DIR TOOLCHAIN_DIR TOOLCHAINS
DT_TOOLCHAIN_DIR CORRESPONDING_DEVICE_PLATFORM_DIR CORRESPONDING_DEVICE_SDK_DIR CORRESPONDING_SIMULATOR_PLATFORM_DIR CORRESPONDING_SIMULATOR_SDK_DIR
COMPOSITE_SDK_DIRS SDK_STAT_CACHE_DIR SDK_STAT_CACHE_PATH XCODE_VERSION_MAJOR XCODE_VERSION_MINOR XCODE_VERSION_ACTUAL XCODE_PRODUCT_BUILD_VERSION
MAC_OS_X_VERSION_MAJOR MAC_OS_X_VERSION_MINOR MAC_OS_X_VERSION_ACTUAL MAC_OS_X_PRODUCT_BUILD_VERSION NATIVE_ARCH NATIVE_ARCH_32_BIT NATIVE_ARCH_64_BIT
NATIVE_ARCH_ACTUAL SRCROOT SOURCE_ROOT PROJECT_DIR PROJECT_FILE_PATH WORKSPACE_DIR SYMROOT OBJROOT DSTROOT DERIVED_DATA_DIR BUILD_DIR BUILD_ROOT
CACHE_ROOT TEMP_ROOT PROJECT_TEMP_ROOT SHARED_PRECOMPS_DIR CCHROOT MODULE_CACHE_DIR LOCROOT LOCSYMROOT CLANG_MODULES_BUILD_SESSION_FILE""".split())

# ---------- the SDK's own data (its SDKSettings.json), when ingest is given it (--sdk-data) ----------
SDK_DATA_MISSING = "$(__INGEST_SDK_DATA_NOT_GIVEN__)"  # a value that needs a host input: fold() leaves the reference to the Mac
HOST_INPUTS = HOST_INPUTS | {"__INGEST_SDK_DATA_NOT_GIVEN__"}
# what addSDKSettings takes from the SDK variant, standing in when the SDK's data is not given
SDK_VARIANT_KEYS = ("SWIFT_PLATFORM_TARGET_PREFIX", "__ORIGINAL_SDK_DEFINED_LLVM_TARGET_TRIPLE_SYS", "LLVM_TARGET_TRIPLE_VENDOR", "LLVM_TARGET_TRIPLE_SUFFIX")

def _vstr(v, n=2):
    """Version.zeroTrimmed.zeroPadded(toMinimumNumberOfComponents: n).description (SWBUtil/Version.swift:78-128)."""
    t = [int(x) for x in str(v).split(".")]
    while len(t) > 1 and t[-1] == 0: t.pop()
    t += [0] * (n - len(t))
    return ".".join(map(str, t))

def sdk_variant(data, name=None):
    """(name, Variants[name].BuildSettings, SupportedTargets[name]) of the variant: the one named, else DefaultVariant, else the only one
    (SWBCore/SDKRegistry.swift:703-801)."""
    vn = lambda n: "macos" if n == "macosx" else n  # the macOS SupportedTargets entry "macosx" is the variant "macos" (:752-754)
    targets = {vn(n): d for n, d in data.get("SupportedTargets", {}).items()}
    names = [v["Name"] for v in data.get("Variants", []) if "Name" in v]
    names += [n for n in targets if n not in names]
    name = name or data.get("DefaultVariant") or (names[0] if len(names) == 1 else None)
    if name is None: return None, {}, {}
    bs = next((v.get("BuildSettings", {}) for v in data.get("Variants", []) if v.get("Name") == name), None)
    bs = dict(bs, SDK_VARIANT=name) if bs is not None else {}  # a Variants entry also sets SDK_VARIANT (:740-741)
    return name, bs, targets.get(name, {})

def deployment_target_defaults(sdk_data):
    """4.INIX-561: the platform deployment target defaults swift-build pushes on a target's platform table (Settings.swift:2486-2492), every
    platform's, not only the one built for: PlatformRegistry.defaultDeploymentTargets (SWBCore/PlatformRegistry.swift:375-384) groups the platforms by
    their default SDK variant's DeploymentTargetSettingName and keeps a name whose platforms agree on DefaultDeploymentTarget, in its canonical form
    (SWBUtil/Version.swift:127-128). sdk_data: base SDK name -> SDKSettings.json (--sdk-data); the platforms are the SDKs given."""
    seen = {}
    for data in sdk_data.values():
        st = sdk_variant(data)[2]
        name, v = st.get("DeploymentTargetSettingName"), st.get("DefaultDeploymentTarget")
        if name and v: seen.setdefault(name, set()).add(_vstr(v))
    return [(k, next(iter(v))) for k, v in sorted(seen.items()) if len(v) == 1]

def sdk_layers(data, sdk, catalyst=False, sdk_path=None):
    """(below, override): addSDKSettings (SWBCore/Settings/Settings.swift:2646-2786) with addPlatformSDKSettings (:2790-2828), pushed after the platform
    settings (:1468-1470), as (name, value) pairs; and addSDKOverridingSettings, the SDK's CustomProperties above the project (:2951-2955, :1529). data: SDKSettings.json;
    None gives SDK_DATA_MISSING for what the variant would set. A base SDK's settings are not filtered (SDKRegistry.swift:653-656)."""
    if data is None:
        return [(k, SDK_DATA_MISSING) for k in SDK_VARIANT_KEYS], []
    out = [(k, _plist_value(v)) for k, v in sorted(data.get("DefaultProperties", {}).items())]
    vname, vbs, st = sdk_variant(data, "iosmac" if catalyst else None)
    if vname is not None:
        vset = dict(vbs)
        if vname == "iosmac": vset["IS_MACCATALYST"] = "YES"  # SDKRegistry.swift:343-349
        elif vname == "macos": vset["IS_MACCATALYST"] = "NO"
        out += [(k, _plist_value(v)) for k, v in sorted(vset.items())]
        out.append(("SYSTEM_PREFIX", st.get("SystemPrefix", "")))
        objc = True if vname == "iosmac" else bool(sdk_path and os.path.exists(os.path.join(sdk_path, st.get("SystemPrefix", "").lstrip("/"), "usr/lib/libobjc.tbd")))
        out.append(("LINK_OBJC_RUNTIME", "YES" if objc else "NO"))
        if st.get("LLVMTargetTripleVendor") == "apple":
            out += [("SYSROOT", "$(SDKROOT)"), ("SWIFTC_PASS_SYSROOT", "NO")]
        if st.get("LLVMTargetTripleVendor"): out.append(("LLVM_TARGET_TRIPLE_VENDOR", st["LLVMTargetTripleVendor"]))
        if st.get("LLVMTargetTripleSys"):
            out += [("__ORIGINAL_SDK_DEFINED_LLVM_TARGET_TRIPLE_SYS", st["LLVMTargetTripleSys"]), ("SWIFT_PLATFORM_TARGET_PREFIX", st["LLVMTargetTripleSys"])]
        if st.get("LLVMTargetTripleEnvironment"): out.append(("LLVM_TARGET_TRIPLE_SUFFIX", "-" + st["LLVMTargetTripleEnvironment"]))
        rec = st.get("RecommendedDeploymentTarget") or data.get("DefaultDeploymentTarget")
        if rec:
            if vname == "iosmac":
                out.append(("RECOMMENDED_IPHONEOS_DEPLOYMENT_TARGET", _vstr(rec)))
                vm = {_vstr(k, 3): v for k, v in data.get("VersionMap", {}).get("iOSMac_macOS", {}).items()}
                if _vstr(rec, 3) in vm: out.append(("RECOMMENDED_MACOSX_DEPLOYMENT_TARGET", _vstr(vm[_vstr(rec, 3)])))
            elif st.get("DeploymentTargetSettingName"):
                out.append(("RECOMMENDED_" + st["DeploymentTargetSettingName"], _vstr(rec)))
        if vname == "iosmac":
            out += [("EFFECTIVE_PLATFORM_NAME_MAC_CATALYST_USE_DISTINCT_BUILD_DIR", "YES"), ("EFFECTIVE_PLATFORM_NAME_MAC_CATALYST_USE_DISTINCT_BUILD_DIR_YES", "-maccatalyst"),
                    ("EFFECTIVE_PLATFORM_NAME", "$(EFFECTIVE_PLATFORM_NAME_MAC_CATALYST_USE_DISTINCT_BUILD_DIR_$(EFFECTIVE_PLATFORM_NAME_MAC_CATALYST_USE_DISTINCT_BUILD_DIR):default=$(inherited))")]
        if st.get("BuildVersionPlatformID"):  # Mach-O (SWBUtil/ProcessInfo.swift:366-427)
            out += [("DYNAMIC_LIBRARY_EXTENSION", "dylib"), ("PLATFORM_REQUIRES_SWIFT_AUTOLINK_EXTRACT", "NO"), ("PLATFORM_REQUIRES_SWIFT_MODULEWRAP", "NO"),
                    ("RPATH_ORIGIN", "@loader_path"), ("PLATFORM_USES_DSYMS", "YES")]
    if data.get("CanonicalName"):  # :2735-2736 (no sparse SDKs)
        out += [("SDK_NAME", data["CanonicalName"]), ("SDK_NAMES", data["CanonicalName"])]
    ver = data.get("Version")
    if ver:
        t = ([int(x) for x in ver.split(".")] + [0, 0])[:3]
        out += [("SDK_VERSION", "%d.%d" % (t[0], t[1])), ("SDK_VERSION_ACTUAL", "%d%02d%02d" % tuple(t))]
        if sdk == "macosx" and t[0] <= 10: out += [("SDK_VERSION_MAJOR", "%d%02d00" % (t[0], t[1])), ("SDK_VERSION_MINOR", "%d%02d" % (t[1], t[2]))]
        else: out += [("SDK_VERSION_MAJOR", "%d0000" % t[0]), ("SDK_VERSION_MINOR", "%d%02d00" % (t[0], t[1]))]
    if st.get("LLVMTargetTripleVendor") == "apple":  # AppleSettingsBuilderExtension.addSDKSettings (SWBApplePlatform/Plugin.swift:341-350)
        out.append(("PER_ARCH_MODULE_FILE_DIR", "$(PER_ARCH_OBJECT_FILE_DIR)"))
    # addPlatformSDKSettings: bitcode stripping on a device platform with a simulator; VALID_ARCHS from the variant's Archs off the five main platforms
    out.append(("STRIP_BITCODE_FROM_COPIED_FILES", "YES")) if sdk in PLATFORMS and PLATFORMS[sdk][4] else None
    if st.get("Archs") and sdk not in ("macosx", "iphoneos", "appletvos", "watchos", "xros"):
        out.append(("VALID_ARCHS", " ".join(st["Archs"])))
    over = [(k, _plist_value(v)) for k, v in sorted(data.get("CustomProperties", {}).items())]
    return out, over  # (name, value) pairs in push order; a name may carry a [cond=...] suffix

_CACHE = {}
def builtin_layers(reg, sdk, ptype, pdata=None):
    """The layers below the project (lowest first) that ingest models, for a target of product type ptype built with the SDK sdk."""
    key = (id(reg), sdk, ptype, id(pdata))
    if key not in _CACHE: _CACHE[key] = _builtin_layers(reg, sdk, ptype, pdata)
    return list(_CACHE[key])

def _builtin_layers(reg, sdk, ptype, pdata=None):
    b = dict(tool_defaults(reg, sdk))
    b.update(UNIVERSAL); b.update(INTERNAL)
    b.update(build_system_defaults(reg, sdk))
    layers = [_layer(b.items()), _layer(ADD_BUILTINS), platform_layer(reg, sdk, pdata)]
    return layers + product_layers(reg, sdk, ptype)
