#!/usr/bin/env python3
"""INIX-014 prototype: read an .xcodeproj or .xcworkspace on Linux and emit a JSON plan.

Stdlib only. Every build phase and scheme action in the input appears in the plan;
anything not directly expressible is also listed in "unsupported" (never dropped).
Usage: python3 -I ingest.py <path.xcodeproj|path.xcworkspace> [--out plan.json]
         [--sdk iphoneos=/path/iPhoneOS.sdk ...] [--sdk-version iphoneos=26.0 ...] [--sdk-data macosx=/path/MacOSX.sdk ...] [--builtins TARGET ...]
         [--xcode-version 26.0] [--platform-data iphoneos=/path/iPhoneOS.platform ...]
--sdk reads CanonicalName (and, for a base SDK, PropertyConditionFallbackNames) from the SDK's SDKSettings.json;
--sdk-version names the version directly. Both bind `[sdk=]` conditions the way swift-build does (INIX-099).
--sdk-data reads the SDK's SDKSettings.json for the data swift-build takes from it beyond the condition values (4.INIX-550: the Mac Catalyst
variant's deployment target range and the iOSMac_macOS version map); it does not change `[sdk=]` binding. --xcode-version gives the
XCODE_VERSION_* settings to the rules that evaluate settings (the deployment target and ARCHS passes, "builtins"); "settings" leaves them unexpanded.
--platform-data reads the platform's Info.plist for its DefaultProperties (Xcode's data, not swift-build's).
"""
import fnmatch, json, os, re, shlex, sys
import xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves the script's directory off sys.path
import swb_builtins

# ---------- OpenStep plist (pbxproj) ----------
_TOK = re.compile(r'\s+|/\*.*?\*/|//[^\n]*|("(?:\\.|[^"\\])*")|([{}()=;,])|([^\s{}()=;,"]+)', re.S)

def parse_plist(text):
    toks = []
    for m in _TOK.finditer(text):
        if m.group(1) is not None:
            toks.append(("s", re.sub(r'\\(.)', lambda x: {"n": "\n", "t": "\t"}.get(x.group(1), x.group(1)), m.group(1)[1:-1])))
        elif m.group(2):
            toks.append((m.group(2), m.group(2)))
        elif m.group(3):
            toks.append(("s", m.group(3)))
    pos = 0
    def val():
        nonlocal pos
        k, v = toks[pos]; pos += 1
        if k == "s":
            return v
        if k == "{":
            d = {}
            while toks[pos][0] != "}":
                key = toks[pos][1]; pos += 2  # key, '='
                d[key] = val(); pos += 1      # ';'
            pos += 1
            return d
        if k == "(":
            a = []
            while toks[pos][0] != ")":
                a.append(val())
                if toks[pos][0] == ",": pos += 1
            pos += 1
            return a
        raise ValueError("unexpected token %r" % v)
    return val()

# ---------- xcconfig ----------
class Xcconfig:
    def __init__(self, path, notes, seen=()):
        self.assigns = []  # (key, [(dim, glob)], value) in file order, includes inlined
        if path in seen:
            raise ValueError("xcconfig include cycle at " + path)
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        def chunk(raw):  # one physical line's value text: `//` starts a comment, one trailing `;` is dropped
            c = re.sub(r'//.*$', '', raw).strip()
            return c[:-1].rstrip() if c.endswith(";") else c
        it = iter(lines)
        for ln in it:
            ln = re.sub(r'//.*$', '', ln).strip()
            if not ln: continue
            m = re.match(r'#include(\?)?\s+"([^"]+)"$', ln)
            if m:
                inc = os.path.join(os.path.dirname(path), m.group(2))
                if not os.path.exists(inc) and not os.path.splitext(inc)[1]:
                    inc += ".xcconfig"  # swift-build: the file extension of an include is optional
                if os.path.exists(inc):
                    self.assigns += Xcconfig(inc, notes, seen + (path,)).assigns
                elif m.group(1):
                    notes.append({"kind": "optional_include_missing", "file": os.path.basename(path), "include": m.group(2)})
                else:
                    raise FileNotFoundError("required xcconfig include missing: %s from %s" % (m.group(2), path))
                continue
            m = re.match(r'([A-Za-z0-9_]+)((?:\[[^\]]+\])*)\s*=\s*(.*)$', ln)
            if not m:
                notes.append({"kind": "xcconfig_line_unparsed", "file": os.path.basename(path), "line": ln}); continue
            conds = [tuple(c.split("=", 1)) for c in re.findall(r'\[([^\]]+)\]', m.group(2))]
            # a trailing backslash continues the value on the next line; chunks are joined by one space
            chunks, c = [], chunk(m.group(3))
            while c.endswith("\\"):
                c = c[:-1].strip()
                if c: chunks.append(c)
                c = chunk(next(it, ""))
            chunks.append(c)
            self.assigns.append((m.group(1), conds, " ".join(chunks)))

# ---------- setting resolution ----------
# Oracle: swiftlang/swift-build SWBMacro (see docs/research/inix-082-xcodebuild-oracle.md). Every assignment of a
# macro, in every layer, is one chain in push order; the last assignment whose conditions all match wins, and
# $(inherited) means the next matching assignment further down the chain. Specificity plays no part.
def _cond_match(conds, ctx):
    """True/False, or None when a non-`*` condition names a parameter with no value in ctx (e.g. arch)."""
    res = True
    for dim, glob in conds:
        vals = ctx.get(dim)
        if not vals:
            if glob != "*":
                res = None if res is True else res
        elif not any(fnmatch.fnmatchcase(v, glob) for v in vals):
            return False
    return res

def flat(v):
    """A pbxproj list value as the space-separated string Xcode treats it as; items holding whitespace are double-quoted."""
    return " ".join('"%s"' % x.replace('"', '\\"') if not x or re.search(r'\s', x) else x for x in v)

def plain(v): return isinstance(v, str) or (isinstance(v, list) and all(isinstance(x, str) for x in v))

def settings_layer(build_settings):
    """One layer from a pbxproj buildSettings dictionary (keys may carry [dim=glob] suffixes). List values are kept, flattened."""
    return [(re.sub(r'\[.*$', '', k), [tuple(c.split("=", 1)) for c in re.findall(r'\[([^\]]+)\]', k)], flat(v) if isinstance(v, list) else v)
            for k, v in sorted(build_settings.items()) if plain(v)]

def bind_sdk(layer, values):
    """swift-build's SDK binding of one layer table (SWBMacro/MacroValueAssignmentTable.swift:161-250 at base
    495f7280b7d9a2eba9230d016c1b3d97bd10b2a6, called from SWBCore/Settings/Settings.swift:3022 with
    SDK.settingConditionValues = [canonical name] + fallback names, SWBCore/SDKRegistry.swift:193).
    Per setting in this layer, the first value (in order) that matches the first `sdk` condition of any
    assignment is chosen (:195-206; SWBMacro/MacroConditionSet.swift:25 takes the first condition of a parameter). Assignments
    whose sdk condition matches it lose all their sdk conditions, the others are dropped (:225-233). A setting no
    sdk condition matches keeps its assignments untouched (:209-212)."""
    first = lambda conds: next((g for d, g in conds if d == "sdk"), None)
    pats = {}
    for key, conds, _ in layer:
        if first(conds) is not None: pats.setdefault(key, []).append(first(conds))
    chosen = {k: next((v for v in values or [] if any(fnmatch.fnmatchcase(v, p) for p in ps)), None) for k, ps in pats.items()}
    out = []
    for key, conds, value in layer:
        g = first(conds)
        if g is None or chosen.get(key) is None:
            out.append((key, conds, value))
        elif fnmatch.fnmatchcase(chosen[key], g):
            out.append((key, [c for c in conds if c[0] != "sdk"], value))
    return out

class Env(dict):
    """A resolved environment. inherited: for a setting whose value names itself ($(X...) inside X, possibly composed), the value of the layers
    below it, which is what that reference means in swift-build (MacroEvaluationScope.swift:380-386, the same macro is an inheritance lookup)."""
    inherited = {}

def resolve_layers(layers, ctx):
    """layers: lowest first, each a list of (key, [(dim, glob)], value). Returns (env, deferred); env is an Env."""
    chains, deferred = {}, []
    for layer in layers:
        layer = bind_sdk(layer, ctx.get("sdk"))
        for key, conds, value in layer:
            chains.setdefault(key, []).append((conds, value))
    def ev(key, hi):
        for i in range(hi - 1, -1, -1):
            conds, value = chains[key][i]
            if _cond_match(conds, ctx):
                below = None
                def inh(_):
                    nonlocal below
                    if below is None: below = ev(key, i)
                    return below
                return re.sub(r'\$\(inherited\)|\$\{inherited\}', inh, value)
        return ""
    for key, chain in chains.items():
        for conds, value in chain:
            if _cond_match(conds, ctx) is None:
                deferred.append({"setting": key, "conditions": dict(conds), "value": value})
    env = Env((k, ev(k, len(c))) for k, c in chains.items() if any(_cond_match(cd, ctx) for cd, _ in c))
    env.inherited = {}
    for k, c in chains.items():
        if k in env and ("$(" + k in env[k] or "${" + k in env[k]):
            i = max(j for j, (cd, _) in enumerate(c) if _cond_match(cd, ctx))
            env.inherited[k] = ev(k, i) if i else None
    return env, deferred

_MOD = {"lower": str.lower, "upper": str.upper, "standardizepath": lambda s: os.path.normpath(s) if s else s,
        "identifier": lambda s: re.sub(r'[^A-Za-z0-9_]', '_', s),
        "c99extidentifier": lambda s: re.sub(r'[^A-Za-z0-9_]', '_', s),
        "rfc1034identifier": lambda s: re.sub(r'[^A-Za-z0-9-]', '-', s)}

def _refs(value):
    """(start, end, inner) of each top-level $(...) / ${...} reference; a reference may nest others ($(A_$(B)), $(X:default=$(Y)))."""
    out, i = [], 0
    while True:
        i = min([j for j in (value.find("$(", i), value.find("${", i)) if j >= 0], default=-1)
        if i < 0: return out
        close = ")" if value[i + 1] == "(" else "}"
        depth, j = 0, i + 1
        while j < len(value):
            if value[j] in "({": depth += 1
            elif value[j] in ")}":
                depth -= 1
                if depth == 0: break
            j += 1
        if j >= len(value) or value[j] != close: return out
        out.append((i, j + 1, value[i + 2:j])); i = j + 1

def expand(value, env, issues, depth=0):
    if depth > 20:
        issues.append({"kind": "expansion_depth", "value": value}); return value
    res, last = [], 0
    for s, e, inner in _refs(value):
        res.append(value[last:s]); last = e
        whole = value[s:e]
        if _refs(inner): inner = expand(inner, env, issues, depth + 1)  # a nested reference names the setting (SWBMacro evaluates it first)
        name, _, mod = inner.partition(":")
        # 4.INIX-538: swift-build rebinds SDKROOT to the SDK's absolute path above every layer (SWBCore/Settings/Settings.swift:2980-2983),
        # so a reference stays for swift-build to bind; the setting itself keeps the project's name (iphoneos, macosx, ...).
        if name == "SDKROOT" and not mod: res.append(whole); continue
        if mod.startswith("default="):  # SWBMacro: the default when the setting evaluates to an empty string
            v = expand(env[name], env, issues, depth + 1) if name in env else ""
            res.append(v if v else mod[len("default="):]); continue
        if name not in env:
            issues.append({"kind": "unresolved_variable", "variable": name}); res.append(whole if inner == value[s + 2:e - 1] else "$(%s)" % inner); continue
        out = expand(env[name], env, issues, depth + 1)
        if mod:
            if mod not in _MOD:
                issues.append({"kind": "unknown_modifier", "variable": name, "modifier": mod}); res.append(out); continue
            out = _MOD[mod](out)
        res.append(out)
    res.append(value[last:])
    return "".join(res)

# ---------- project model ----------
SUBFOLDER = {"0": "Absolute", "1": "Wrapper", "6": "Executables", "7": "Resources", "10": "Frameworks",
             "11": "SharedFrameworks", "12": "SharedSupport", "13": "PlugIns", "15": "Java", "16": "Products"}
# 10.INIX-746: Xcode 16 and later write `dstSubfolder = PlugIns` where older files have `dstSubfolderSpec = 13` (the converter's project, Xcode 27.0)
DST_SUBFOLDER = {"absolutepath": "0", "wrapper": "1", "executables": "6", "resources": "7", "frameworks": "10", "sharedframeworks": "11",
                 "sharedsupport": "12", "plugins": "13", "javaresources": "15", "products": "16"}

def copy_spec(ph):
    """The dstSubfolderSpec number of a PBXCopyFilesBuildPhase, from either spelling; a name this table lacks stays as `name:NAME`."""
    if "dstSubfolderSpec" in ph: return ph["dstSubfolderSpec"]
    return DST_SUBFOLDER.get(ph.get("dstSubfolder", "").lower(), "name:" + ph.get("dstSubfolder", ""))

COMPILED_RES = {".xcassets", ".storyboard", ".xib", ".xcstrings", ".strings", ".xcdatamodeld", ".metal",
                ".intentdefinition", ".mlmodel", ".mlpackage", ".stringsdict"}
TRIPLE = {"iphoneos": "arm64-apple-ios%s", "iphonesimulator": "arm64-apple-ios%s-simulator",
          "macosx": "arm64-apple-macosx%s", "appletvos": "arm64-apple-tvos%s", "appletvsimulator": "arm64-apple-tvos%s-simulator",
          "watchos": "arm64_32-apple-watchos%s", "watchsimulator": "arm64-apple-watchos%s-simulator",
          "xros": "arm64-apple-xros%s", "xrsimulator": "arm64-apple-xros%s-simulator"}
DEPLOY = {"iphoneos": "IPHONEOS_DEPLOYMENT_TARGET", "iphonesimulator": "IPHONEOS_DEPLOYMENT_TARGET",
          "macosx": "MACOSX_DEPLOYMENT_TARGET", "appletvos": "TVOS_DEPLOYMENT_TARGET", "appletvsimulator": "TVOS_DEPLOYMENT_TARGET",
          "watchos": "WATCHOS_DEPLOYMENT_TARGET", "watchsimulator": "WATCHOS_DEPLOYMENT_TARGET",
          "xros": "XROS_DEPLOYMENT_TARGET", "xrsimulator": "XROS_DEPLOYMENT_TARGET"}
# 3.INIX-520: device SDK -> the SDKs resolved for it. SDKROOT `auto` (Xcode 15 multi-platform) uses SUPPORTED_PLATFORMS; an empty SDKROOT is macosx (shown by the oracle).
PLATFORM_SDKS = {"iphoneos": ["iphoneos", "iphonesimulator"], "appletvos": ["appletvos", "appletvsimulator"],
                 "watchos": ["watchos", "watchsimulator"], "xros": ["xros", "xrsimulator"]}

APP = "com.apple.product-type.application"
TEST_BUNDLES = ("com.apple.product-type.bundle.unit-test", "com.apple.product-type.bundle.ui-testing")
EXEC = (APP, "com.apple.product-type.tool")

# ---------- settings swift-build derives (4.INIX-538) ----------
# Read from swiftlang/swift-build at 495f7280b7d9a2eba9230d016c1b3d97bd10b2a6 (swift-6.4.1-RELEASE, the source of toolchains/swift-build-patched);
# file:line are of that commit. scripts/xcodeproj-ingest/swb_rules_check.py checks every quoted spec value against the pinned specs and source.
# Device SDKs: IsDeploymentPlatform is YES when absent (SWBCore/PlatformRegistry.swift:556) and the simulator platforms' Info.plist set NO;
# the test-bundle dSYM rule also excludes HOST_PLATFORM (macosx) (SWBCore/SpecImplementations/ProductTypes.swift:703).
DEVICE_SDKS = {"iphoneos", "appletvos", "watchos", "xros", "driverkit"}

def yes(v): return v.strip().upper() in ("YES", "TRUE", "1")

def shallow(sdk):
    """SHALLOW_BUNDLE: NO by default (SWBCore/Specs/NativeBuildSystem.xcspec:81-83), which macOS keeps. YES on the other Apple platforms is set by
    Xcode's own platform specs, not swift-build's; the Xcode 26 oracle shows it for every bundle product of iOS, tvOS, watchOS and visionOS."""
    return sdk != "macosx"

def product_type_layer(ptype, sdk):
    """DefaultBuildProperties of the test bundle product types that ingest models (they sit below the project layers):
    LD_RUNPATH_SEARCH_PATHS = "$(inherited) $(LD_RUNPATH_SEARCH_PATHS_SHALLOW_BUNDLE_$(SHALLOW_BUNDLE))" with _YES = "@loader_path/Frameworks" and
    _NO = "@loader_path/../Frameworks" (SWBUniversalPlatform/Specs/ProductTypes.xcspec:359-361); ui-testing is BasedOn unit-test
    (SWBApplePlatform/Specs/DarwinProductTypes.xcspec:115)."""
    if ptype not in TEST_BUNDLES: return []
    return [("LD_RUNPATH_SEARCH_PATHS", [], "$(inherited) " + ("@loader_path/Frameworks" if shallow(sdk) else "@loader_path/../Frameworks"))]

def derived_layers(env, sdk, ptype):
    """The overriding tables swift-build pushes above the project and target layers, in its push order, for the settings ingest reports.
    Each is a layer of (key, [], value) like a pbxproj layer; $(inherited) reads the stack below."""
    ev = lambda k, d="": " ".join(expand(env.get(k, d), env, []).split())
    out = []
    # 1. Previews (SWBCore/Settings/Settings.swift:3423 addOverrides -> addPreviewsOverrides :3521-3545, shouldDisablePreviewsWithReason :3502-3519,
    # previewStyle :5807-5818): exactly one of ENABLE_PREVIEWS and ENABLE_XOJIT_PREVIEWS on, and SWIFT_VERSION empty or the optimisation level not -Onone
    # (default -O, SWBUniversalPlatform/Specs/Swift.xcspec:348), forces all three previews settings off. -showBuildSettings is a build action.
    if yes(ev("ENABLE_PREVIEWS")) != yes(ev("ENABLE_XOJIT_PREVIEWS")) and (not ev("SWIFT_VERSION") or ev("SWIFT_OPTIMIZATION_LEVEL", "-O") != "-Onone"):
        out.append([(k, [], "NO") for k in ("ENABLE_PREVIEWS", "ENABLE_XOJIT_PREVIEWS", "ENABLE_DEBUG_DYLIB")])
    # 2. Testing search paths (Settings.swift:4659-4680): ENABLE_TESTING_SEARCH_PATHS defaults to NO (SWBCore/Specs/CoreBuildSystem.xcspec:3675-3677) and to YES
    # for test bundles (ProductTypes.xcspec:353). The Swift Testing plugin flag is the built-in Xcode toolchain's (Settings.swift:4742-4749, -plugin-path
    # $(TOOLCHAIN_DIR)/usr/lib/swift/host/plugins/testing); TEST_BUILD_STYLE has no default.
    if yes(ev("ENABLE_TESTING_SEARCH_PATHS", "YES" if ptype in TEST_BUNDLES else "NO")):
        style = ev("TEST_BUILD_STYLE")
        out.append([("SYSTEM_FRAMEWORK_SEARCH_PATHS", [], "$(inherited) $(TEST_FRAMEWORK_SEARCH_PATHS%s)" % style),
                    ("LIBRARY_SEARCH_PATHS", [], "$(inherited) $(TEST_LIBRARY_SEARCH_PATHS%s)" % style),
                    ("SWIFT_SYSTEM_INCLUDE_PATHS", [], "$(inherited) $(TEST_LIBRARY_SEARCH_PATHS%s)" % style),
                    ("OTHER_SWIFT_FLAGS", [], "$(inherited) -plugin-path $(TOOLCHAIN_DIR)/usr/lib/swift/host/plugins/testing")])
    # 3. Product type overrides of test bundles (Settings.swift:4891-4896 -> PBXXCTestBundleProductType.overridingBuildSettings, ProductTypes.swift:700-716):
    # a device build always makes a dSYM; with TEST_HOST (and no XCTRunner, no DEPLOYMENT_LOCATION) the host application's Frameworks run path is appended
    # unless present (ProductTypes.swift:664-666, :776-782, frameworksRunpathSearchPath :67-73). USES_XCTRUNNER is YES for ui-testing (DarwinProductTypes.xcspec:120).
    if ptype in TEST_BUNDLES:
        t = [("DEBUG_INFORMATION_FORMAT", [], "dwarf-with-dsym")] if sdk in DEVICE_SDKS else []
        host = ev("TEST_HOST")
        if not yes(ev("USES_XCTRUNNER", "YES" if ptype.endswith("ui-testing") else "NO")) and host.startswith(("/", "$(", "${")) and not yes(ev("DEPLOYMENT_LOCATION")):
            rp = "@executable_path/Frameworks" if shallow(sdk) else "@executable_path/../Frameworks"
            if rp not in shlex.split(ev("LD_RUNPATH_SEARCH_PATHS")): t.append(("LD_RUNPATH_SEARCH_PATHS", [], "$(inherited) " + rp))
        out.append(t)
    # 4. $(BUILT_PRODUCTS_DIR) before the search paths (getProductSpecificTargetTaskOverrides, Settings.swift:4971-4995). ENABLE_DEFAULT_SEARCH_PATHS defaults to
    # $(ENABLE_DEFAULT_HEADER_SEARCH_PATHS), which defaults to YES (CoreBuildSystem.xcspec:147-154); an empty ENABLE_DEFAULT_SEARCH_PATHS_IN_<setting> counts as YES.
    # Standard targets only (`target is StandardTarget`, :4972): an aggregate target (ptype None, 4.INIX-561) keeps its search paths.
    if ptype and yes(ev("ENABLE_DEFAULT_SEARCH_PATHS", ev("ENABLE_DEFAULT_HEADER_SEARCH_PATHS", "YES"))):
        out.append([(k, [], first + " $(inherited)") for k, first in (
            ("HEADER_SEARCH_PATHS", "$(BUILT_PRODUCTS_DIR)/include"), ("FRAMEWORK_SEARCH_PATHS", "$(BUILT_PRODUCTS_DIR)"), ("LIBRARY_SEARCH_PATHS", "$(BUILT_PRODUCTS_DIR)"),
            ("REZ_SEARCH_PATHS", "$(BUILT_PRODUCTS_DIR)"), ("SWIFT_INCLUDE_PATHS", "$(BUILT_PRODUCTS_DIR)")) if not ev("ENABLE_DEFAULT_SEARCH_PATHS_IN_" + k) or yes(ev("ENABLE_DEFAULT_SEARCH_PATHS_IN_" + k))])
    # "derived" reports only the settings the project names; "builtins" has them all.
    return out

DESTINATION_ARCH = "arm64"  # the concrete run destination modelled: an Apple silicon Mac, simulator or device
DESTINATION_ARCHS = ["arm64"]  # its supportedArchitectures, priority order (10.INIX-941: arm64 only, iNIX models no Rosetta x86_64 run)

_REG = None
def registry():
    """swift-build's specs (swb_specs.json, vendored from swift-build 495f7280 by swb_specs.py)."""
    global _REG
    if _REG is None: _REG = swb_builtins.Registry()
    return _REG

def archs_layer(env, sdk, dest=None, xcode=None):
    """4.INIX-550: what swift-build makes of ARCHS once every layer is in (no `shortcut:` left). ARCHS_STANDARD is the platform's standard
    architectures less those whose DeploymentTargetRange misses the deployment target (addStandardArchitecturesOverride, Settings.swift:4253-4274;
    the lists come from the platform's Architecture specs, swb_builtins.Registry.archs_standard). Then getCommonTargetTaskOverrides
    (Settings.swift:4282-4545): ARCHS keeps the requested architectures that are in VALID_ARCHS (when ENFORCE_VALID_ARCHS) and not in EXCLUDED_ARCHS,
    and ONLY_ACTIVE_ARCH = YES cuts it to the preferred architecture (getPreferredArch :4349-4396): the run destination's target architecture, else
    (concrete destination) the first of its supported architectures, else the only one. dest: None (no -destination), "generic" or "concrete".
    env must hold the built-in layers (swb_builtins.builtin_layers). Returns [(key, [], value)] for the settings that change.
    4.INIX-575: then, with __DIAGNOSE_DEPRECATED_ARCHS (default YES, CoreBuildSystem.xcspec:1014-1016), an architecture whose spec has DeprecatedError,
    or ErrorOutsideDeploymentTargetRange with the deployment target outside its DeploymentTargetRange, is dropped (Settings.swift:4407-4441): armv7k
    on watchOS (watchOSDevice.xcspec:48-51) in the Xcode 27.0 corpus oracle. Xcode 26.0 keeps armv7k (its own watchOS spec, which is not public,
    has no DeprecatedError there: 60 watchos captures), so for --xcode-version 26 armv7k is kept. xcode: the Xcode major, None for the stable lane."""
    ev = lambda k, d="": " ".join(expand(env.get(k, d), env, []).split())
    out = []
    dts = ev("DEPLOYMENT_TARGET_SETTING_NAME") or DEPLOY.get(sdk, "")
    std = registry().archs_standard(sdk, ev(dts) if dts else "", yes(ev("ENABLE_POINTER_AUTHENTICATION", "NO")))
    if std and std != ev("ARCHS_STANDARD").split():
        out.append(("ARCHS_STANDARD", [], " ".join(std)))
    env2 = dict(env, **{k: v for k, _, v in out})
    ev2 = lambda k, d="": " ".join(expand(env2.get(k, d), env2, []).split())
    requested = ev2("ARCHS").split()
    if "$(" in " ".join(requested) or not requested: return out
    eff = requested
    if yes(ev2("ENFORCE_VALID_ARCHS", "YES")) and "VALID_ARCHS" in env2:
        valid = ev2("VALID_ARCHS").split()
        eff = [a for a in eff if a in valid]
    eff = [a for a in eff if a not in ev2("EXCLUDED_ARCHS").split()]
    if yes(ev2("ONLY_ACTIVE_ARCH")) and dest != "generic":
        if dest == "concrete" and DESTINATION_ARCH in eff: eff = [DESTINATION_ARCH]
        elif dest == "concrete" and any(a in eff for a in DESTINATION_ARCHS): eff = [next(a for a in DESTINATION_ARCHS if a in eff)]
        elif len(set(eff)) == 1: eff = eff[:1]
    if yes(ev2("__DIAGNOSE_DEPRECATED_ARCHS", "YES")):
        specs = {a["id"]: a for a in registry().arch_specs(sdk)}
        dt = ev2(dts) if dts else ""
        def gone(a):
            sp = specs.get(a, {})
            r = sp.get("DeploymentTargetRange")
            v = swb_builtins.version
            outside = bool(r and dt) and not (v(r[0]) <= v(dt) < v(r[1]))
            if xcode is not None and xcode < 27 and a == "armv7k": return False
            return yes(str(sp.get("DeprecatedError", "NO"))) or outside and yes(str(sp.get("ErrorOutsideDeploymentTargetRange", "NO")))
        eff = [a for a in eff if not gone(a)]
    eff = list(dict.fromkeys(eff))
    if eff != requested: out.append(("ARCHS", [], " ".join(eff)))
    return out

# Mac Catalyst (4.INIX-550): the macOS SDK with the iosmac variant (MacCatalystInfo.swift:19-25). The variant's own BuildSettings live in the
# SDK's SDKSettings.json and are not read here; what swift-build pushes itself:
CATALYST_SDK = [("SDK_VARIANT", [], "iosmac"),  # addSDKSettings for the variant, Settings.swift:2706-2711
                ("IS_MACCATALYST", [], "YES"),  # the iosmac variant's settings (SWBCore/SDKRegistry.swift:343-345)
                ("EFFECTIVE_PLATFORM_NAME_MAC_CATALYST_USE_DISTINCT_BUILD_DIR", [], "YES"),
                ("EFFECTIVE_PLATFORM_NAME_MAC_CATALYST_USE_DISTINCT_BUILD_DIR_YES", [], "-maccatalyst"),
                ("EFFECTIVE_PLATFORM_NAME", [], "$(EFFECTIVE_PLATFORM_NAME_MAC_CATALYST_USE_DISTINCT_BUILD_DIR_$(EFFECTIVE_PLATFORM_NAME_MAC_CATALYST_USE_DISTINCT_BUILD_DIR):default=$(inherited))")]
# a Mac Catalyst run destination on a target that supports it (Settings.swift:3761-3768 and :1520-1527)
CATALYST_OVERRIDES = [("SUPPORTED_PLATFORMS", [], "$(inherited) macosx"), ("SDK_VARIANT", [], "iosmac")]

def is_application(ptype, domain):
    """The product type is an application (its BasedOn chain has class PBXApplicationProductType, ProductTypes.swift:434-436)."""
    pt = registry().lookup(ptype, domain) if ptype else None
    return pt is not None and any(s.get("Class") == "PBXApplicationProductType" for s in registry().chain(pt))

def catalyst_family(ptype):
    """TARGETED_DEVICE_FAMILY above the product type settings, below the project (Settings.swift:1492-1496): "2" for an application product type
    (onlyPreferredAssets, ProductTypes.swift:434-436, class PBXApplicationProductType), else "2,6"."""
    return [("TARGETED_DEVICE_FAMILY", [], "2" if is_application(ptype, "macosx") else "2,6")]

def _ver(s):
    """swift-build's Version: numeric components, trailing zeros not significant (13.1 == 13.1.0); None if it does not parse."""
    try: t = [int(x) for x in s.strip().split(".")]
    except ValueError: return None
    while len(t) > 1 and t[-1] == 0: t.pop()
    return tuple(t)

def catalyst_deployment(env, data):
    """bindDeploymentTarget for Mac Catalyst (SWBCore/Settings/Settings.swift:5180-5240), pushed after the project and override layers (:1562-1563):
    IPHONEOS_DEPLOYMENT_TARGET is limited to the iosmac variant's MinimumDeploymentTarget and the last of its ValidDeploymentTargets (13.0 and no upper
    limit as backstops; an unparsable value takes the variant's DefaultDeploymentTarget), and unless IS_ZIPPERED (then only when it is empty)
    MACOSX_DEPLOYMENT_TARGET is the SDK's iOSMac_macOS map of that version (10.15 as backstop). data: the macOS SDK's SDKSettings.json."""
    ev = lambda k, d="": " ".join(expand(env.get(k, d), env, []).split())
    var = data.get("SupportedTargets", {}).get("iosmac", {})
    raw = ev("IPHONEOS_DEPLOYMENT_TARGET")
    assigned = _ver(raw)
    cand = raw if assigned else var.get("DefaultDeploymentTarget", "13.0")  # Version.description keeps the components as written (SWBUtil/Version.swift:102)
    lo = var.get("MinimumDeploymentTarget", "13.0")
    if _ver(cand) < _ver(lo): cand = lo
    valid = var.get("ValidDeploymentTargets") or []
    if valid and _ver(cand) > _ver(valid[-1]): cand = valid[-1]
    out = []
    if _ver(cand) != assigned: out.append(("IPHONEOS_DEPLOYMENT_TARGET", [], cand))
    if not yes(ev("IS_ZIPPERED", "NO")) or not ev("MACOSX_DEPLOYMENT_TARGET"):
        vm = {_ver(k): v for k, v in data.get("VersionMap", {}).get("iOSMac_macOS", {}).items()}
        out.append(("MACOSX_DEPLOYMENT_TARGET", [], vm.get(_ver(cand), "10.15")))
    return out

def task_overrides(env, ptype=None):
    """getCommonTargetTaskOverrides (Settings.swift:4282-4800) beyond ARCHS (archs_layer): the build action -showBuildSettings plans (build: ACTION and
    BUILD_COMPONENTS "headers build", :4283-4284 and SWBProtocol/BuildAction.swift:48-55), GCC_VERSION when empty (:4586-4589), and OBJECT_FILE_DIR_<variant>
    for each BUILD_VARIANTS entry, suffixed per enabled sanitizer (:4781-4805)."""
    ev = lambda k, d="": " ".join(expand(env.get(k, d), env, []).split())
    out = [("ACTION", [], "build"), ("BUILD_COMPONENTS", [], "headers build")]
    if not ev("GCC_VERSION"): out.append(("GCC_VERSION", [], "com.apple.compilers.llvm.clang.1_0"))
    suffix = "".join(sfx for k, sfx in (("ENABLE_ADDRESS_SANITIZER", "-asan"), ("ENABLE_THREAD_SANITIZER", "-tsan"),
                                         ("ENABLE_UNDEFINED_BEHAVIOR_SANITIZER", "-ubsan"), ("ENABLE_MEMORY_TAGGING_ADDRESS_SANITIZER", "-mtasan")) if yes(ev(k)))
    for v in ev("BUILD_VARIANTS", "normal").split():
        out.append(("OBJECT_FILE_DIR_" + v, [], "$(OBJECT_FILE_DIR)-%s%s" % (v, suffix)))
    # ENABLE_TESTABILITY overrides what the user cannot (:4643-4656); an object file product does not export its global symbols
    if yes(ev("ENABLE_TESTABILITY")):
        pt = registry().lookup(ptype, "") if ptype else None
        objfile = pt is not None and any(x["id"] == "com.apple.product-type.objfile" for x in registry().chain(pt))
        out += [("GCC_SYMBOLS_PRIVATE_EXTERN", [], "NO"), ("SWIFT_ENABLE_TESTABILITY", [], "YES"),
                ("LD_EXPORT_GLOBAL_SYMBOLS", [], "NO" if objfile else "YES"), ("STRIP_INSTALLED_PRODUCT", [], "NO")]
    return out

def script_environment(env):
    """What -showBuildSettings shows beyond the settings table: computeScriptEnvironment for a shell script phase (SWBCore/ShellScript.swift:84-168):
    PRODUCT_SETTINGS_PATH (infoPlistFilePath, :229-235), PKGINFO_FILE_PATH, TEMP_FILES_DIR, and BUILD_STYLE emptied (deprecated)."""
    ev = lambda k, d="": " ".join(expand(env.get(k, d), env, []).split())
    info = ev("INFOPLIST_FILE")
    return [("PRODUCT_SETTINGS_PATH", [], info if not info or info.startswith("/") else "$(SRCROOT)/" + info),
            ("PKGINFO_FILE_PATH", [], "$(TEMP_DIR)/PkgInfo"), ("TEMP_FILES_DIR", [], "$(TEMP_FILE_DIR)"), ("BUILD_STYLE", [], "")]

def target_derived(env):
    """getTargetDerivedSettings (Settings.swift:2174-2196): SKIP_INSTALL when INSTALL_PATH is empty, STRIP_INSTALLED_PRODUCT from UNSTRIPPED_PRODUCT when empty,
    IS_UNOPTIMIZED_BUILD from the C or Swift optimisation level."""
    ev = lambda k, d="": " ".join(expand(env.get(k, d), env, []).split())
    out = []
    if not ev("INSTALL_PATH"): out.append(("SKIP_INSTALL", [], "YES"))
    if not ev("STRIP_INSTALLED_PRODUCT"): out.append(("STRIP_INSTALLED_PRODUCT", [], "NO" if yes(ev("UNSTRIPPED_PRODUCT")) else "YES"))
    out.append(("IS_UNOPTIMIZED_BUILD", [], "YES" if ev("GCC_OPTIMIZATION_LEVEL") == "0" or ev("SWIFT_OPTIMIZATION_LEVEL") == "-Onone" else "NO"))
    return out

def destination_layers(env, generic):
    """A run destination (xcodebuild -destination). ONLY_ACTIVE_ARCH is NO for a generic destination or a target that does not support the
    destination's platform (Settings.swift:3861-3884, runDestination.disableOnlyActiveArch); the ARCHS that follow are archs_layer's."""
    return [[("ONLY_ACTIVE_ARCH", [], "NO")]] if generic else []

def fold(value, benv, memo, depth=0, composed=False, host=swb_builtins.HOST_INPUTS, top=None):
    """value with every reference to a built-in setting expanded through benv (the built-in layers under the project), or None when that needs a
    host input (swb_builtins.HOST_INPUTS: the Mac's paths, the SDK's and Xcode's versions) or a setting no layer assigns. A setting no layer assigns is
    the empty string (SWBMacro) where its name is composed ($(A_$(B))) or composes one, so the spec helpers ($(LD_RUNPATH_SEARCH_PATHS_$(IS_MACCATALYST)))
    fold; a plain reference to it stays, since Xcode's own specs may assign it. top: the setting whose value this is; a reference to it is the value
    of the layers below (Env.inherited; 4.INIX-561, $(__IS_NOT_SIMULATOR$(LLVM_TARGET_TRIPLE_SUFFIX:identifier):default=YES), DarwinProductTypes.xcspec:51)."""
    if depth > 20: return None
    res, last = [], 0
    for s, e, inner in _refs(value):
        res.append(value[last:s]); last = e
        nested = bool(_refs(inner))
        if nested:
            inner = fold(inner, benv, memo, depth + 1, True, host, top)
            if inner is None: return None
        name, _, mod = inner.partition(":")
        if name in host: return None
        if name == top:
            below = getattr(benv, "inherited", {}).get(name)
            if below is not None: v = fold(below, benv, {}, depth + 1, composed, host)
            elif nested or composed or mod.startswith("default="): v = ""
            else: return None
        elif name in memo: v = memo[name]
        elif name in benv:
            memo[name] = None  # a cycle does not fold
            v = memo[name] = fold(benv[name], benv, memo, depth + 1, False, host, name)
        elif nested or composed or mod.startswith("default="): v = ""
        else: return None
        if v is None: return None
        if mod.startswith("default="):
            if not v: v = fold(mod[len("default="):], benv, memo, depth + 1, composed, host, top)
            if v is None: return None
        elif mod:
            if mod not in _MOD: return None
            v = _MOD[mod](v)
        res.append(v)
    res.append(value[last:])
    return "".join(res)

def fold_refs(value, benv, memo, host=swb_builtins.HOST_INPUTS, top=None):
    """value with each top-level reference that fold() can expand replaced by its value; the others stay. top: the setting whose value it is."""
    res, last = [], 0
    for s, e, _ in _refs(value):
        f = fold(value[s:e], benv, memo, 0, False, host, top)
        res += [value[last:s], value[s:e] if f is None else f]; last = e
    return "".join(res + [value[last:]])

class FoldEnv(dict):
    """The project's settings, and the built-in settings fold() can expand without the host (4.INIX-550)."""
    def __init__(self, env, benv, host=swb_builtins.HOST_INPUTS):
        super().__init__(env); self.benv, self.memo, self.host = benv, {}, host
    def _folded(self, k):
        if k not in self.memo:
            self.memo[k] = None
            self.memo[k] = fold(self.benv[k], self.benv, self.memo, 0, False, self.host, k) if k in self.benv and k not in self.host else None
        return self.memo[k]
    def __contains__(self, k): return dict.__contains__(self, k) or self._folded(k) is not None
    def __getitem__(self, k): return dict.__getitem__(self, k) if dict.__contains__(self, k) else self._folded(k)

class Project:
    def __init__(self, xcodeproj, uns, sdk_values=None, builtin_targets=(), sdk_data=None, xcode_version=None, platform_data=None):
        self.sdk_values = sdk_values or {}  # base SDK name -> condition values, canonical (versioned) name first
        self.sdk_data = {b: d for b, (p, d) in (sdk_data or {}).items()}  # base SDK name -> its SDKSettings.json (--sdk-data)
        self.sdk_paths = {b: p for b, (p, d) in (sdk_data or {}).items()}
        self.platform_data = platform_data or {}  # platform name -> its Info.plist (--platform-data)
        self.xcode_version = xcode_version  # --xcode-version, e.g. 26.0
        # the host inputs fold() leaves for the Mac: Xcode's version settings are known when --xcode-version gives them
        self.host = swb_builtins.HOST_INPUTS - ({"XCODE_VERSION_MAJOR", "XCODE_VERSION_MINOR", "XCODE_VERSION_ACTUAL"} if xcode_version else set())
        self.builtin_targets, self._penv = set(builtin_targets), {}
        self.dir = os.path.dirname(os.path.abspath(xcodeproj))
        self.name = os.path.basename(xcodeproj)[:-len(".xcodeproj")]
        with open(os.path.join(xcodeproj, "project.pbxproj"), encoding="utf-8") as f:
            root = parse_plist(f.read())
        self.o = root["objects"]
        self.proj = self.o[root["rootObject"]]
        self.uns, self.xcodeproj = uns, xcodeproj
        self.parent = {}
        for oid, ob in self.o.items():
            for c in ob.get("children", []):
                self.parent[c] = oid

    def path_of(self, oid):
        ob, parts = self.o[oid], []
        while True:
            st = ob.get("sourceTree")
            if "path" in ob: parts.append(ob["path"])
            if st == "<group>" and oid in self.parent:
                oid = self.parent[oid]; ob = self.o[oid]; continue
            if st == "SOURCE_ROOT" or st == "<group>":
                return os.path.normpath(os.path.join(*reversed(parts))) if parts else "."
            return "${%s}/%s" % (st, os.path.join(*reversed(parts))) if parts else "${%s}" % st

    def configs(self, list_id):
        return {self.o[c]["name"]: self.o[c] for c in self.o[list_id]["buildConfigurations"]}

    def layers(self, cfg, ctx, notes):
        x = []
        if "baseConfigurationReference" in cfg:
            p = os.path.join(self.dir, self.path_of(cfg["baseConfigurationReference"]))
            x = Xcconfig(p, notes).assigns
        elif "baseConfigurationReferenceAnchor" in cfg:  # Xcode 16+: an xcconfig inside a synchronized folder, named relative to the folder
            p = os.path.join(self.dir, self.path_of(cfg["baseConfigurationReferenceAnchor"]), cfg["baseConfigurationReferenceRelativePath"])
            x = Xcconfig(p, notes).assigns
        # swift-build parses a pbxproj settings dictionary with keys sorted as strings (MacroNamespace.parseTable)
        pb = settings_layer(cfg["buildSettings"])
        for k, v in cfg["buildSettings"].items():  # only a list holding a non-string (nested dictionary) is still dropped
            if not plain(v):
                self.uns.append({"where": "setting " + k, "kind": "unsupported_setting_value", "action": "flatten manually"})
        return x, pb

    def resolve(self, pcfg, tcfg, sdk, tname="", arch=None, ptype=None, catalyst=False, want_builtins=False):
        notes = []
        ctx = {"sdk": self.sdk_values.get(sdk, [sdk]), "config": [tcfg["name"]], "target": [tname]}
        if arch: ctx["arch"] = [arch]
        layers, pbs = [], []
        for cfg in (pcfg, tcfg):  # project xcconfig < project settings < target xcconfig < target settings
            x, pb = self.layers(cfg, ctx, notes)
            layers += [x, pb]; pbs.append(pb)
        layers.insert(0, product_type_layer(ptype, sdk))
        # A legacy SWIFT_OPTIMIZATION_LEVEL = -Owholemodule means -O with whole-module compilation in swift-build (SWBUniversalPlatform/Specs/Swift.xcspec:350,
        # and SWIFT_COMPILATION_MODE is ignored beside it, :383). Xcode's project loader, which is not part of swift-build, also rewrites a pbxproj value to that
        # pair when no layer sets SWIFT_COMPILATION_MODE; an xcconfig value is not rewritten (Xcode 26 and 27 oracle, docs/research/inix-538-settings-rules.md).
        if not any(k == "SWIFT_COMPILATION_MODE" for layer in layers for k, _, _ in layer):
            for i, layer in enumerate(layers):
                if any(layer is q for q in pbs):
                    layers[i] = [a for k, c, v in layer for a in ([(k, c, "-O"), ("SWIFT_COMPILATION_MODE", c, "wholemodule")]
                                                                  if k == "SWIFT_OPTIMIZATION_LEVEL" and v == "-Owholemodule" else [(k, c, v)])]
        env, deferred = resolve_layers(layers, ctx)
        derived, dest, builtins, folds = {}, {}, {}, {}
        if sdk:
            if catalyst: layers.append(CATALYST_OVERRIDES)
            dl0 = derived_layers(env, sdk, ptype)
            # 4.INIX-550: the built-in layers sit below the project; they only feed the rules here (and "builtins" on request), "settings" stays the project's
            over = []
            bl = self.builtin_layers(sdk, ptype, catalyst, over)
            layers += over + dl0
            ul = layers[1:]  # the built-in product layers replace product_type_layer's stand-in under the project
            fullb = resolve_layers(bl + ul, ctx)[0]
            if catalyst:
                if "macosx" in self.sdk_data:
                    ul.append(catalyst_deployment(fullb, self.sdk_data["macosx"]))
                    fullb = resolve_layers(bl + ul, ctx)[0]
                else:
                    notes.append({"kind": "catalyst_deployment_target", "detail": "IPHONEOS_DEPLOYMENT_TARGET and MACOSX_DEPLOYMENT_TARGET for Mac Catalyst come from "
                                  "the macOS SDK's iosmac variant and iOSMac_macOS version map (Settings.swift:5180-5240); pass --sdk-data macosx=PATH; left as the project sets them"})
            xmajor = int(self.xcode_version.split(".")[0]) if self.xcode_version else None
            top = archs_layer(fullb, sdk, xcode=xmajor)
            ul.append(top)
            fullt = resolve_layers(bl + ul, ctx)[0]
            ul.append(task_overrides(fullt, ptype))
            ul.append(target_derived(resolve_layers(bl + ul, ctx)[0]))
            ul.append(script_environment(resolve_layers(bl + ul, ctx)[0]))
            full = resolve_layers(bl + ul, ctx)[0]
            derived = {k: v for k, v in full.items() if env.get(k) != v and k in env}
            folds[""] = full
            if want_builtins: builtins[""] = full
            for name, kind in (("generic", "generic"), ("concrete:" + DESTINATION_ARCH, "concrete")):
                dl = destination_layers(fullb, kind == "generic")
                fbd = resolve_layers(bl + ul + dl, ctx)[0]
                d = resolve_layers(bl + ul + dl + [archs_layer(fbd, sdk, kind, xmajor)], ctx)[0]  # ARCHS again, over the task overrides that do not touch it
                dest[name] = {k: v for k, v in d.items() if full.get(k) != v and k in env}
                folds[name] = d
                if want_builtins: builtins[name] = d
        return env, notes, deferred, ctx, (derived, dest, builtins, folds)

    def platform_env(self, pcfg, tcfg, sdk, tname, ptype):
        """The target's settings for one SDK with the built-in layers under the project's, expanded (4.INIX-550)."""
        key = (id(pcfg), id(tcfg), sdk, ptype)
        if key not in self._penv:
            ctx = {"sdk": self.sdk_values.get(sdk, [sdk]), "config": [tcfg["name"]], "target": [tname]}
            layers = []
            for cfg in (pcfg, tcfg):
                layers += list(self.layers(cfg, ctx, []))
            over = []
            bl = self.builtin_layers(sdk, ptype, False, over)
            env = resolve_layers(bl + layers + over, ctx)[0]
            self._penv[key] = {k: " ".join(expand(v, env, []).split()) for k, v in env.items()}
        return self._penv[key]

    def builtin_layers(self, sdk, ptype, catalyst=False, overrides=None):
        """swift-build's built-in layers for this SDK and product type (swb_builtins), lowest first, with the Xcode version settings first when
        --xcode-version gives them (XCODE_VERSION_MAJOR, _MINOR and _ACTUAL from core.xcodeVersion, SWBCore/Settings/Settings.swift:3179-3187, a host
        input) and the SDK's settings after the platform's (swb_builtins.sdk_layers, from --sdk-data). For Mac Catalyst the macOS SDK's iosmac variant
        and the TARGETED_DEVICE_FAMILY layer (catalyst_family). overrides, a list, receives the SDK's CustomProperties layer (above the project)."""
        if sdk not in swb_builtins.PLATFORMS: return []
        bl = swb_builtins.builtin_layers(registry(), sdk, ptype, self.platform_data.get(sdk))
        n = len(swb_builtins.product_layers(registry(), sdk, ptype))
        below, over = swb_builtins.sdk_layers(self.sdk_data.get(sdk), sdk, catalyst, self.sdk_paths.get(sdk))
        # CORRESPONDING_DEVICE_SDK_NAME / _SIMULATOR_SDK_NAME: the other SDK's canonical name (Settings.swift:2500-2518), when its data is given
        _, _, _, dev, sim = swb_builtins.PLATFORMS[sdk]
        for key, other in (("CORRESPONDING_DEVICE_SDK_NAME", dev), ("CORRESPONDING_SIMULATOR_SDK_NAME", sim)):
            if other and self.sdk_data.get(other, {}).get("CanonicalName"): below = [(key, self.sdk_data[other]["CanonicalName"])] + below
        sl = [settings_layer(dict(swb_builtins.deployment_target_defaults(self.sdk_data))), settings_layer(dict(below))]
        if catalyst and sdk not in self.sdk_data: sl.append(CATALYST_SDK)
        bl = bl[:len(bl) - n] + sl + bl[len(bl) - n:] + ([catalyst_family(ptype)] if catalyst else [])
        bl += [[(k, [], v) for k, v in swb_builtins.project_dynamic(self.proj.get("developmentRegion"))],
               [(k, [], v) for k, v in swb_builtins.target_dynamic(ptype)]]
        if overrides is not None and over: overrides.append(settings_layer(dict(over)))
        if self.xcode_version:
            v = ([int(x) for x in self.xcode_version.split(".")] + [0, 0])[:3]
            bl = [[("XCODE_VERSION_MAJOR", [], "%04d" % (v[0] * 100)), ("XCODE_VERSION_MINOR", [], "%04d" % (v[0] * 100 + v[1] * 10)),
                   ("XCODE_VERSION_ACTUAL", [], "%04d" % (v[0] * 100 + v[1] * 10 + v[2]))]] + bl
        return bl

    def builtins_for(self, tname):
        return "*" in self.builtin_targets or tname in self.builtin_targets

    def run_destinations(self, pcfg, tcfg, tname, ptype, renv, sdks, keys):
        """4.INIX-550: which planned cell (a key of "resolved") a run destination builds this target with, by addRunDestinationSettingsPlatformSDK
        (SWBCore/Settings/Settings.swift:3706-3858): a target with ALLOW_TARGET_PLATFORM_SPECIALIZATION keeps its SDK (:3710-3717); SDKROOT = auto takes the
        destination's SDK when SUPPORTED_PLATFORMS lists it (:1787-1808); a Mac Catalyst destination adds macosx to SUPPORTED_PLATFORMS and sets SDK_VARIANT =
        iosmac on a target with SUPPORTS_MACCATALYST (:3759-3768); a supported destination platform gives its SDK (:3804-3846); a device or simulator destination
        the target does not support gives the first supported platform with the same IsDeploymentPlatform (:3847-3854); otherwise the SDK stays.
        "supports" is targetSupportsDestinationPlatform: without it ONLY_ACTIVE_ARCH is NO (:3880-3884).
        "macos" lists what `-destination platform=macOS` can mean for this target, in the order xcodebuild offers them (Xcode 26 and 27 oracle,
        "Using the first of multiple matching destinations"; xcodebuild's destination matching is not part of swift-build): the target's own macOS platform,
        Mac Catalyst, then the iOS application on the Mac (Designed for iPad: the iphoneos SDK on an arm64 Mac, SUPPORTS_MAC_DESIGNED_FOR_IPHONE_IPAD,
        SWBApplePlatform/Specs/iOSDevice.xcspec:111-113)."""
        own = sdks[0]
        env = self.platform_env(pcfg, tcfg, own, tname, ptype)
        sp = env.get("SUPPORTED_PLATFORMS", "").split()
        auto = (renv.get("SDKROOT") or "") == "auto"
        special = yes(env.get("ALLOW_TARGET_PLATFORM_SPECIALIZATION", "")) and not auto
        ios = self.platform_env(pcfg, tcfg, "iphoneos", tname, ptype) if "iphoneos" in sdks else {}
        cat = "maccatalyst" in keys
        deploy = lambda p: not p.endswith("simulator")  # PlatformRegistry.swift:556: IsDeploymentPlatform, NO in the simulator platforms' Info.plist
        def pick(pd, catalyst=False):
            if special: return {"key": own, "supports": pd in sp}
            if catalyst and cat: return {"key": "maccatalyst", "supports": True}
            if auto: return {"key": pd, "supports": True} if pd in sp and pd in keys else {"none": "SDKROOT = auto and SUPPORTED_PLATFORMS does not list " + pd}
            if pd in sp: return {"key": pd, "supports": True} if pd in keys else {"none": "%s is not planned" % pd}
            if pd != "macosx" and pd in swb_builtins.PLATFORMS and pd != "driverkit":
                alt = next((p for p in sp if p in keys and deploy(p) == deploy(pd)), None)
                return {"key": alt, "supports": False} if alt else {"none": "no supported platform of the same kind as " + pd}
            return {"key": own, "supports": False}
        out = {p: pick(p) for p in TRIPLE}
        out["macosx:maccatalyst"] = pick("macosx", True)
        out["iphoneos:designed-for-ipad"] = pick("iphoneos")
        mac = (["macos"] if "macosx" in sp or (auto and "macosx" in sp) else []) + (["maccatalyst"] if cat else [])
        # Designed for iPad: only an application whose own SDK is iphoneos (Xcode 26 oracle: an iOS-only target with SDKROOT = macosx, and an app extension,
        # get no macOS destination)
        if own == "iphoneos" and is_application(ptype, "iphoneos") and yes(ios.get("SUPPORTS_MAC_DESIGNED_FOR_IPHONE_IPAD", "")): mac.append("designed-for-ipad")
        return {"by_destination": out, "macos": mac}

    def phase_info(self, pid, tname):
        ph = self.o[pid]; isa = ph["isa"]
        files = []
        for bf in ph.get("files", []):
            b = self.o[bf]
            if "fileRef" not in b and "productRef" not in b: continue  # 4.INIX-574: a build file with no reference (Xcode shows "(null)", wikipedia-ios) builds nothing, as in to_pif.py
            files.append(self.path_of(b["fileRef"]) if "fileRef" in b else "package:" + self.o[b["productRef"]]["productName"])
        d = {"id": pid, "kind": isa, "name": ph.get("name"), "files": files}
        where = "%s/%s/%s" % (self.name, tname, ph.get("name") or isa)
        if isa == "PBXSourcesBuildPhase":
            d.update(disposition="direct", maps_to="swiftc/clang compile step")
        elif isa == "PBXFrameworksBuildPhase":
            d.update(disposition="direct", maps_to="link inputs; package: entries go to SwiftPM")
        elif isa == "PBXResourcesBuildPhase":
            bad = [f for f in files if os.path.splitext(f)[1] in COMPILED_RES]
            if bad:
                d.update(disposition="needs_migration", reason="resource compilers required (actool/ibtool/...): " + ", ".join(bad))
            else:
                d.update(disposition="direct", maps_to="verbatim copy into bundle resources")
        elif isa == "PBXCopyFilesBuildPhase":
            d["destination"] = SUBFOLDER.get(copy_spec(ph), "unknown:" + copy_spec(ph))
            d["dst_path"] = ph.get("dstPath", "")
            attrs = [a for bf in ph["files"] for a in self.o[bf].get("settings", {}).get("ATTRIBUTES", [])]
            d["attributes"] = attrs
            if "CodeSignOnCopy" in attrs:
                d.update(disposition="needs_migration", reason="copy is direct, CodeSignOnCopy needs the signing stage (INIX-021 onward)")
            else:
                d.update(disposition="direct", maps_to="copy into " + d["destination"])
        elif isa == "PBXShellScriptBuildPhase":
            d.update(disposition="needs_migration", shell=ph.get("shellPath"), script=ph.get("shellScript"),
                     input_paths=ph.get("inputPaths", []), output_paths=ph.get("outputPaths", []),
                     input_file_lists=ph.get("inputFileListPaths", []), output_file_lists=ph.get("outputFileListPaths", []),
                     always_out_of_date=ph.get("alwaysOutOfDate") == "1",
                     reason="arbitrary shell relying on Xcode build-setting environment (SRCROOT, DERIVED_FILE_DIR, SCRIPT_INPUT_FILE_n); re-express as a manifest step with declared inputs/outputs")
        else:
            d.update(disposition="unsupported", reason="phase type not modelled: " + isa)
        if d["disposition"] != "direct":
            self.uns.append({"where": where, "kind": "phase", "disposition": d["disposition"], "reason": d["reason"]})
        return d

    def targets(self):
        out = []
        pcfgs = self.configs(self.proj["buildConfigurationList"])
        for tid in self.proj["targets"]:
            t = self.o[tid]; tn = t["name"]
            # 4.INIX-561: an aggregate target (PBXAggregateTarget) is planned too: swift-build gives it the same settings layers without a product
            # type (addTargetProductSettings returns for a target that is not a StandardTarget, SWBCore/Settings/Settings.swift:3211-3213), without
            # $(BUILT_PRODUCTS_DIR) on the search paths (:4972) and with EAGER_COMPILATION_ALLOW_SCRIPTS = NO (:2372-2375). It has no sources, so
            # no compile or link step; its phases are scripts and copies like a native target's.
            if t["isa"] not in ("PBXNativeTarget", "PBXAggregateTarget"):
                self.uns.append({"where": "%s/%s" % (self.name, tn), "kind": "target", "disposition": "unsupported", "reason": "target type " + t["isa"]})
                out.append({"name": tn, "isa": t["isa"], "disposition": "unsupported"}); continue
            if t.get("buildRules"):
                self.uns.append({"where": "%s/%s" % (self.name, tn), "kind": "build_rules", "disposition": "unsupported", "reason": "custom build rules not modelled"})
            if t.get("fileSystemSynchronizedGroups"):  # sources/resources are the folder's files minus exception sets, not listed in any phase
                self.uns.append({"where": "%s/%s" % (self.name, tn), "kind": "synchronized_group", "disposition": "unsupported",
                                 "reason": "target takes its files from synchronized folders; the file list is not enumerated"})
            deps = [self.o[self.o[d]["target"]]["name"] for d in t.get("dependencies", []) if "target" in self.o[d]]
            phases = [self.phase_info(p, tn) for p in t["buildPhases"]]
            tcfgs = self.configs(t["buildConfigurationList"])
            settings, rundest = {}, {}
            ptype = t.get("productType")
            for cname, tcfg in tcfgs.items():
                renv = self.resolve(pcfgs[cname], tcfg, "", tn)[0]
                sdkroot = renv.get("SDKROOT") or "macosx"
                if sdkroot == "auto": sdks = renv.get("SUPPORTED_PLATFORMS", "").split() or ["macosx"]
                else: sdks = PLATFORM_SDKS.get(sdkroot, [sdkroot])
                # 4.INIX-550: a run destination of another platform the target lists in SUPPORTED_PLATFORMS builds it with that platform's SDK
                # (Settings.swift:3804-3846), so each is planned; and Mac Catalyst when the target supports it (SUPPORTS_MACCATALYST, a YES default of
                # the iphoneos BuildSettings spec, SWBApplePlatform/Specs/iOSDevice.xcspec:137-139, and NO for applications, DarwinProductTypes.xcspec:38).
                base = self.platform_env(pcfgs[cname], tcfg, sdks[0], tn, ptype)
                for p in base.get("SUPPORTED_PLATFORMS", "").split():
                    if p in TRIPLE and p not in sdks: sdks.append(p)
                keys = [(s, s, False) for s in sdks]
                if "iphoneos" in sdks and yes(self.platform_env(pcfgs[cname], tcfg, "iphoneos", tn, ptype).get("SUPPORTS_MACCATALYST", "")):
                    keys.append(("maccatalyst", "macosx", True))
                rundest[cname] = self.run_destinations(pcfgs[cname], tcfg, tn, ptype, renv, sdks, [k for k, _, _ in keys])
                rundest[cname]["default"] = sdks[0]  # no -destination and no -sdk: the target's own SDKROOT
                for ckey, sdk, cat in keys:
                    def final(arch, issues):
                        env, notes, deferred, _, (derived, dest, builtins, folds) = self.resolve(pcfgs[cname], tcfg, sdk, tn, arch, ptype, cat, self.builtins_for(tn) and arch is None)
                        env.update({"TARGET_NAME": tn, "PROJECT_NAME": self.name, "CONFIGURATION": cname,
                                    "SDK_NAME": self.sdk_values.get(sdk, [sdk])[0], "SRCROOT": ".", "PLATFORM_NAME": sdk})
                        x = lambda v, iss: " ".join(expand(v, env, iss).split())
                        xs = lambda m, fe=env: {k: " ".join(expand(fold_refs(v, fe.benv, fe.memo, fe.host, k) if isinstance(fe, FoldEnv) else v, fe, []).split())
                                                for k, v in sorted(m.items())}
                        names = {k: env[k] for k in ("TARGET_NAME", "PROJECT_NAME", "CONFIGURATION")}
                        folds = {n: dict(m, **names) for n, m in folds.items()}
                        if builtins:  # every setting with what needs no host input expanded; the rest stays a reference (fold_refs)
                            def bx(m):
                                inh = getattr(m, "inherited", {})
                                m, memo = Env(m, **names), {}
                                m.inherited = inh
                                return {k: " ".join(fold_refs(v, m, memo, self.host, k).split()) for k, v in sorted(m.items())}
                            b0 = bx(builtins[""])
                            builtins = dict(b0, **{"@destination": {n: {k: v for k, v in bx(m).items() if b0.get(k) != v} for n, m in builtins.items() if n}})
                        # "derived" and "destination" values also take the built-in settings that need nothing from the host (FoldEnv)
                        fe = lambda n: FoldEnv(env, folds[n], self.host) if n in folds else env
                        return ({k: x(v, issues) for k, v in sorted(env.items())}, notes, deferred, xs(derived, fe("")),
                                {n: xs(m, fe(n)) for n, m in dest.items()}, builtins)
                    issues = []
                    res, notes, deferred, derived, dest, builtins = final(None, issues)
                    # [arch=] conditions bind per architecture (swift-build task construction); without an arch only `*` matches.
                    # Re-resolve for each ARCHS entry and each literal arch named by a condition; keep only the differences.
                    archs = res.get("ARCHS", "").split() + [d["conditions"]["arch"] for d in deferred
                                                            if "arch" in d["conditions"] and not re.search(r'[*?\[]', d["conditions"]["arch"])]
                    per_arch = {}
                    for arch in dict.fromkeys(archs):
                        ares = final(arch, [])[0]
                        diff = {k: v for k, v in ares.items() if res.get(k) != v}
                        if diff: per_arch[arch] = diff
                    for i in issues + [dict(kind="deferred_condition", **d) for d in deferred] + notes:
                        key = {"where": "%s/%s" % (self.name, tn), "kind": i["kind"], "detail": i}
                        if key not in self.uns: self.uns.append(key)
                    # "derived": what swift-build's overriding layers change on top of "settings" (what -showBuildSettings shows); a PIF carries "settings"
                    # only, since swift-build applies those layers itself. References to built-in paths ($(BUILT_PRODUCTS_DIR), $(TOOLCHAIN_DIR), ...) stay.
                    # "destination": what a generic or a concrete arm64 run destination changes on top of both.
                    cell = {"settings": res, "derived": derived, "destination": dest, "per_arch": per_arch, "deferred_conditions": deferred,
                            "issues": issues, "swiftc": self.swiftc(tn, t, phases, res, sdk) if not cat else None,
                            "link": self.link(tn, t, phases, res, sdk) if not cat else None}
                    if cat: cell["sdk"], cell["sdk_variant"] = sdk, "iosmac"
                    if builtins: cell["builtins"] = builtins
                    settings.setdefault(cname, {})[ckey] = cell
            out.append({"name": tn, "id": tid, "isa": t["isa"], "product_type": t.get("productType"), "dependencies": deps,
                        "package_products": [self.o[p]["productName"] for p in t.get("packageProductDependencies", [])],
                        "phases": phases, "configurations": list(tcfgs), "resolved": settings, "run_destinations": rundest, "disposition": "mapped"})
        return out

    def swiftc(self, tn, t, phases, s, sdk):
        srcs = [f for p in phases if p["kind"] == "PBXSourcesBuildPhase" for f in p["files"] if f.endswith(".swift")]
        if not srcs or sdk not in TRIPLE: return None
        ver = s.get(DEPLOY[sdk], "")
        argv = ["swiftc", "-target", TRIPLE[sdk] % ver, "-sdk", "$SDKROOT", "-module-name", s.get("PRODUCT_NAME", tn),
                "-swift-version", s.get("SWIFT_VERSION", "5").split(".")[0], s.get("SWIFT_OPTIMIZATION_LEVEL", "-Onone")]
        argv += shlex.split(s.get("OTHER_SWIFT_FLAGS", ""))
        if (t.get("productType") or "").endswith("framework"): argv += ["-parse-as-library", "-emit-module"]
        # swiftc treats a lone main.swift as top-level code; any other source set of an executable has an @main entry point
        elif t.get("productType") in EXEC and not any(os.path.basename(f) == "main.swift" for f in srcs): argv.append("-parse-as-library")
        return argv + ["-c"] + srcs

    def link(self, tn, t, phases, s, sdk):
        """Link step of an executable product: run paths, linker flags and the Frameworks phase inputs. Null for other products."""
        if t.get("productType") not in EXEC or not self.swiftc(tn, t, phases, s, sdk): return None
        runpaths, source = shlex.split(s.get("LD_RUNPATH_SEARCH_PATHS", "")), "LD_RUNPATH_SEARCH_PATHS"
        # Xcode 26.0 oracle (3.INIX-301): an iOS application without LD_RUNPATH_SEARCH_PATHS gets no @executable_path/Frameworks (that comes from the project template's setting).
        if not runpaths: source = "none"
        files = [f for p in phases if p["kind"] == "PBXFrameworksBuildPhase" for f in p["files"]]
        pkgs = [f[8:] for f in files if f.startswith("package:")]
        linked, rules = self.linked_run_paths(s, sdk, runpaths, pkgs)
        argv = ["swiftc", "-target", TRIPLE[sdk] % s.get(DEPLOY[sdk], ""), "-sdk", "$SDKROOT", "-o", s.get("PRODUCT_NAME", tn), "$OBJECTS"]
        for r in linked: argv += ["-Xlinker", "-rpath", "-Xlinker", r]
        argv += shlex.split(s.get("OTHER_LDFLAGS", "")) + [f for f in files if not f.startswith("package:")]
        return {"argv": argv, "run_paths": runpaths, "run_paths_source": source, "linked_run_paths": linked, "linked_run_paths_rules": rules, "package_products": pkgs}

    def linked_run_paths(self, s, sdk, runpaths, pkgs):
        """4.INIX-561: the LC_RPATH list of the linked executable, in order (Xcode 26.0 and 27.0 run-path oracles, runs 39635991919 and 40913990366).
        1. /usr/lib/swift first (computeRPaths, SWBCore/SpecImplementations/Tools/LinkerTools.swift:411-430) when the link uses Swift and the platform has
           Swift in the OS (SwiftOSRuntimeMinimumDeploymentTarget), and the deployment target is below it (10.15 for macOS, PlatformRegistry.swift:266-274),
           below SwiftConcurrencyMinimumDeploymentTarget (:308-328, the user default is on, SWBUtil/UserDefaults.swift:291-292), or below
           SwiftSpanMinimumDeploymentTarget (:331-351) unless DISABLE_SWIFT_SPAN_COMPATIBILITY_RPATH. swift-build writes /usr/lib/swift-<ABI> when swiftc
           reports a Swift ABI version; Xcode's swiftc reports none (both oracles show /usr/lib/swift). The values come from --sdk-data.
        2. LD_RUNPATH_SEARCH_PATHS.
        3. For a target that uses a package product, the run paths SwiftPM's PIF imparts to the package's clients (swift-package-manager 6.4.1,
           Sources/SwiftBuildSupport/PackagePIFProjectBuilder+Modules.swift:897-910): $(RPATH_ORIGIN) (@loader_path for Mach-O,
           SWBUtil/ProcessInfo.swift:409-413), then $(BUILT_PRODUCTS_DIR)/PackageFrameworks, both in Debug only. That is addLocalRpaths .debugOnly
           (PackagePIFBuilder.swift:191-198), not the .always default of the initialiser (:239), which would impart $(RPATH_ORIGIN) to Release too:
           4.INIX-575's Xcode 27.0 oracle (run 41034642827, Debug and Release, iphoneos and iphonesimulator) links Release with neither.
           Xcode 26's SwiftPM imparts no $(RPATH_ORIGIN) (Xcode 26.0 oracles: PackageFrameworks only, in Debug), so @loader_path is added for
           --xcode-version 27 and later, and when no version is given (the stable lane is Xcode 27).
        Returns (paths, the rules that gave them)."""
        out, rules = [], []
        data = self.sdk_data.get(sdk)
        st = swb_builtins.sdk_variant(data)[2] if data else {}
        dt = s.get(DEPLOY.get(sdk, "")) or st.get("DefaultDeploymentTarget", "")
        if not st or not dt:
            rules.append("swift_runtime_rpath_unknown: no --sdk-data for %s or no deployment target" % sdk)
        elif st.get("SwiftOSRuntimeMinimumDeploymentTarget"):
            v = lambda x: [int(p) for p in re.findall(r"\d+", str(x))] or [0]
            lt = lambda a, b: bool(b) and (v(a) + [0, 0, 0])[:3] < (v(b) + [0, 0, 0])[:3]
            os_min = "10.15" if DEPLOY.get(sdk) == "MACOSX_DEPLOYMENT_TARGET" else st["SwiftOSRuntimeMinimumDeploymentTarget"]
            why = [n for n, ok in (("swift_in_the_os", lt(dt, os_min)), ("swift_concurrency", lt(dt, st.get("SwiftConcurrencyMinimumDeploymentTarget"))),
                                   ("swift_span", lt(dt, st.get("SwiftSpanMinimumDeploymentTarget")) and not yes(s.get("DISABLE_SWIFT_SPAN_COMPATIBILITY_RPATH", "")))) if ok]
            if why: out.append("/usr/lib/swift"); rules.append("usr_lib_swift: " + ", ".join(why))
        out += runpaths
        if pkgs and s.get("CONFIGURATION") == "Debug":
            major = int(self.xcode_version.split(".")[0]) if self.xcode_version else None
            if major is None or major >= 27: out.append("@loader_path"); rules.append("package_rpath_origin_debug" + ("" if major else " (no --xcode-version: Xcode 27)"))
            out.append("$(BUILT_PRODUCTS_DIR)/PackageFrameworks"); rules.append("package_frameworks_debug")
        return out, rules

    def packages(self):
        out = []
        for r in self.proj.get("packageReferences", []):
            ob = self.o[r]
            if ob["isa"] == "XCLocalSwiftPackageReference":
                out.append({"kind": "local", "path": ob["relativePath"], "disposition": "direct", "maps_to": "SwiftPM local package"})
            else:
                out.append({"kind": "remote", "url": ob.get("repositoryURL"), "requirement": ob.get("requirement"), "disposition": "direct"})
                self.uns.append({"where": self.name, "kind": "remote_package", "disposition": "direct_needs_network",
                                 "reason": "resolves via SwiftPM; needs dependency acquisition (INIX-012)"})
        return out

    def schemes(self):
        out, base = [], self.xcodeproj
        for sub, shared in (("xcshareddata", True), ("xcuserdata", False)):
            for dp, _, fns in os.walk(os.path.join(base, sub)):
                for fn in sorted(fns):
                    if not fn.endswith(".xcscheme"): continue
                    s = parse_scheme(os.path.join(dp, fn)); s["shared"] = shared; s.pop("launch_container")
                    if s["launch_target"]:  # a BuildableReference names the target by its object id; BlueprintName may be missing
                        name, oid = s["launch_target"]
                        s["launch_target"] = self.o[oid].get("name", name) if oid in self.o else name
                    if not shared:
                        self.uns.append({"where": fn, "kind": "user_scheme", "disposition": "unsupported", "reason": "per-user scheme; not part of the checked-in build"})
                    for a in s["pre_actions"] + s["post_actions"]:
                        self.uns.append({"where": "scheme " + s["name"], "kind": "scheme_action", "disposition": "needs_migration",
                                         "reason": "%s action %r runs a shell script outside the target graph" % (a["stage"], a["title"])})
                    if s["code_coverage"]["on"] is None:
                        self.uns.append({"where": "scheme " + s["name"], "kind": "scheme_code_coverage", "disposition": "unsupported",
                                         "reason": s["code_coverage"]["why"] + "; CLANG_COVERAGE_MAPPING of a -scheme build is unknown"})
                    out.append(s)
        if not out:
            self.uns.append({"where": self.name, "kind": "no_shared_scheme", "disposition": "needs_migration", "reason": "Xcode would auto-create schemes; plan lists targets only"})
        return out

def scheme_coverage(r, path):
    """4.INIX-575: whether `xcodebuild -scheme` builds with CLANG_COVERAGE_MAPPING=YES. Xcode (IDEFoundation, closed; swift-build 495f7280 names the
    setting only in its tests) passes it as an override for every target of a -scheme build when the scheme's tests gather code coverage: with a
    test plan, the default TestPlanReference's defaultOptions.codeCoverage, on unless false; without one, the TestAction's codeCoverageEnabled.
    Checked on every -scheme -destination capture of the corpus (Xcode 26.0: 520, Xcode 27.0: 520; docs/research/inix-575-runpaths-submodules.md).
    Returns (on, why); on is None when the test plan is not in the checkout."""
    ta = r.find("./TestAction")
    if ta is None: return False, "no TestAction"
    plans = ta.findall("./TestPlans/TestPlanReference")
    if plans:
        ref = next((x for x in plans if x.get("default") == "YES"), plans[0]).get("reference", "")
        d = os.path.dirname(path)  # the container: the directory that holds the .xcodeproj or .xcworkspace
        while d != os.path.dirname(d) and not d.endswith((".xcodeproj", ".xcworkspace")): d = os.path.dirname(d)
        tp = os.path.join(os.path.dirname(d), ref.split(":", 1)[-1])
        if not os.path.isfile(tp): return None, "test plan %s is not in the checkout" % ref
        cc = json.load(open(tp, encoding="utf-8")).get("defaultOptions", {}).get("codeCoverage", True)
        return cc is not False, "test plan %s codeCoverage %s" % (ref, json.dumps(cc))
    return ta.get("codeCoverageEnabled") == "YES", "TestAction codeCoverageEnabled %s" % ta.get("codeCoverageEnabled", "(absent)")

def parse_scheme(path):
    r = ET.parse(path).getroot()
    cov, why = scheme_coverage(r, path)
    def acts(tag, stage):
        # 3.INIX-568: the shell Xcode runs the script with (shellToInvoke, default /bin/sh) and the target whose build settings it gets (EnvironmentBuildable)
        return [{"stage": stage, "title": a.get("title"), "script": a.get("scriptText"), "shell": a.get("shellToInvoke") or "/bin/sh",
                 "environment_target": next((b.get("BlueprintName") for b in a.findall("./EnvironmentBuildable/BuildableReference")), None)}
                for a in r.findall("./BuildAction/%s/ExecutionAction/ActionContent" % tag)]
    testables_elem = r.find("./TestAction/Testables")
    refs = r.findall("./TestAction/Testables/TestableReference")
    has_test_plans = r.find("./TestAction/TestPlans") is not None
    return {"name": os.path.basename(path)[:-len(".xcscheme")],
            # A test target can be absent from BuildAction (Xcode infers the dependency).
            # Preserve an explicit empty selection, including one with only skipped targets,
            # unless the scheme uses TestPlans alongside an empty Testables element.
            "testables": [b.get("BlueprintName") for ref in refs
                          if ref.get("skipped") != "YES" for b in ref.findall("./BuildableReference")]
                         if testables_elem is not None and not (has_test_plans and not refs) else None,
            "build_entries": [{"target": e.find("BuildableReference").get("BlueprintName"),
                               "for": [k[8:].lower() for k, v in e.attrib.items() if v == "YES"]}
                              for e in r.findall("./BuildAction/BuildActionEntries/BuildActionEntry") if e.find("BuildableReference") is not None],  # 4.INIX-574: an entry with no BuildableReference (wikipedia-ios) builds nothing
            # the target the scheme runs (LaunchAction's runnable), which decides the destinations xcodebuild offers for it (4.INIX-550)
            "launch_target": next(((b.get("BlueprintName"), b.get("BlueprintIdentifier")) for b in r.findall("./LaunchAction/BuildableProductRunnable/BuildableReference")), None),
            # the project that holds the launch target, as the scheme names it (container:REL, relative to the workspace for a workspace-level scheme)
            "launch_container": next((b.get("ReferencedContainer") for b in r.findall("./LaunchAction/BuildableProductRunnable/BuildableReference")), None),
            "pre_actions": acts("PreActions", "pre"), "post_actions": acts("PostActions", "post"),
            "configurations": {a: r.find("./" + a).get("buildConfiguration") for a in
                               ("TestAction", "LaunchAction", "ProfileAction", "AnalyzeAction", "ArchiveAction") if r.find("./" + a) is not None},
            "launch_arguments": [a.get("argument") for a in r.findall(".//CommandLineArgument") if a.get("isEnabled") == "YES"],
            "launch_environment": {e.get("key"): e.get("value") for e in r.findall(".//EnvironmentVariable") if e.get("isEnabled") == "YES"},
            # the overrides `xcodebuild -scheme` adds for every target it builds (4.INIX-575)
            "build_overrides": {"CLANG_COVERAGE_MAPPING": "YES"} if cov else {}, "code_coverage": {"on": cov, "why": why}}

def autocreated_scheme(plan, name):
    """10.INIX-746: (project, scheme) for `-scheme NAME` when no shared scheme has that name and one native target does: Xcode creates a scheme per target
    on the fly (the converter's project has no .xcscheme file, oracle record docs/research/artifacts/inix-746). The scheme builds that target for every action,
    runs it when it is an application, and uses Debug to run, test and analyse and Release to profile and archive; no actions, arguments or coverage
    (an autocreated scheme has no TestAction, so no coverage override, scheme_coverage). None when the name is no target or is ambiguous."""
    if any(s["name"] == name and s["shared"] for p in plan["projects"] for s in p["schemes"]) or any(s["name"] == name and s["shared"] for s in plan.get("workspace_schemes", [])):
        return None
    hits = [(p, t) for p in plan["projects"] for t in p["targets"] if t["name"] == name and t.get("isa") == "PBXNativeTarget"]
    if len(hits) != 1: return None
    p, t = hits[0]
    return p, {"name": name, "shared": True, "autocreated": True, "level": "project", "project": p["path"],
               "build_entries": [{"target": name, "for": ["testing", "running", "profiling", "archiving", "analyzing"]}],
               "launch_target": name if t.get("product_type") == "com.apple.product-type.application" else None,
               "pre_actions": [], "post_actions": [],
               "configurations": {"TestAction": "Debug", "LaunchAction": "Debug", "ProfileAction": "Release", "AnalyzeAction": "Debug", "ArchiveAction": "Release"},
               "launch_arguments": [], "launch_environment": {}, "build_overrides": {}, "code_coverage": {"on": False, "why": "autocreated scheme: no TestAction"}}

def ingest(path, sdk_values=None, builtin_targets=(), sdk_data=None, xcode_version=None, platform_data=None):
    path = os.path.abspath(path.rstrip("/"))
    uns, projects, packages = [], [], []
    plan = {"schema": "xcodeproj-plan-v1", "container": os.path.basename(path), "projects": projects, "packages": packages, "unsupported": uns,
            "semantics_unverified": [
                "setting resolution follows swiftlang/swift-build SWBMacro (INIX-082): layers project xcconfig < project pbxproj < target xcconfig < target pbxproj, the last matching assignment wins, a conditional never beats a later unconditional, $(inherited) reads the next matching assignment below; no real xcodebuild output was available",
                "[sdk=] conditions bind the SDK condition values given with --sdk or --sdk-version (versioned name first, then fallback names), one value per setting per layer as in swift-build (INIX-099); without them only the bare base SDK name is used; [arch=] is resolved per ARCHS entry or literal arch in per_arch",
                "the link step's run_paths are those of LD_RUNPATH_SEARCH_PATHS (oracle, Xcode 26.0, 3.INIX-301: no @executable_path/Frameworks default); linked_run_paths adds swift-build's /usr/lib/swift and the run paths SwiftPM imparts to package clients (@loader_path from Xcode 27, PackageFrameworks in Debug), checked against the Xcode 26.0 and 27.0 run-path oracles (4.INIX-561, Debug iphonesimulator only); -parse-as-library for an executable without main.swift matches the Xcode 26.0 swiftc command line",
                "built-in settings (DERIVED_FILE_DIR, BUILT_PRODUCTS_DIR, platform defaults) are not modelled; they stay unresolved"]}
    xp = []
    if path.endswith(".xcworkspace"):
        root = ET.parse(os.path.join(path, "contents.xcworkspacedata")).getroot()
        wdir = os.path.dirname(path)
        for ref in root.iter("FileRef"):
            kind, _, rel = ref.get("location").partition(":")
            p = os.path.normpath(os.path.join(wdir, rel))
            if kind not in ("group", "container", "self") or rel == "":
                uns.append({"where": ref.get("location"), "kind": "workspace_ref", "disposition": "unsupported", "reason": "reference kind " + kind})
            elif p.endswith(".xcodeproj"): xp.append(p)
            elif os.path.exists(os.path.join(p, "Package.swift")):
                packages.append({"kind": "local", "path": os.path.relpath(p, wdir), "disposition": "direct", "maps_to": "SwiftPM local package"})
            else:
                uns.append({"where": ref.get("location"), "kind": "workspace_ref", "disposition": "unsupported", "reason": "not a project or package"})
        for g in root.iter("Group"):
            uns.append({"where": g.get("name"), "kind": "workspace_group", "disposition": "unsupported", "reason": "nested group not walked"})
    else:
        xp = [path]
    prs = {}
    for x in xp:
        pr = prs[x] = Project(x, uns, sdk_values, builtin_targets, sdk_data, xcode_version, platform_data)
        projects.append({"name": pr.name, "path": os.path.relpath(x, os.path.dirname(path)),
                         "configurations": list(pr.configs(pr.proj["buildConfigurationList"])),
                         "packages": pr.packages(), "targets": pr.targets(), "schemes": pr.schemes()})
    if path.endswith(".xcworkspace"):
        plan["workspace_schemes"] = workspace_schemes(path, prs, uns)
    return plan

def workspace_schemes(ws, prs, uns):
    """3.INIX-568: the schemes of the workspace itself (WS/xcshareddata/xcschemes, WS/xcuserdata/*/xcschemes). Each names its launch target's
    project ("project", relative to the workspace's directory, as the projects list does); the target name comes from that project's objects."""
    out, wdir = [], os.path.dirname(ws)
    for sub, shared in (("xcshareddata", True), ("xcuserdata", False)):
        for dp, _, fns in sorted(os.walk(os.path.join(ws, sub))):
            for fn in sorted(fns):
                if not fn.endswith(".xcscheme"): continue
                s = parse_scheme(os.path.join(dp, fn)); s["shared"] = shared; s["level"] = "workspace"
                kind, _, rel = (s.pop("launch_container") or "").partition(":")
                proj = os.path.normpath(os.path.join(wdir, rel)) if kind == "container" and rel else None
                s["project"] = os.path.relpath(proj, wdir) if proj else None
                if s["launch_target"]:
                    name, oid = s["launch_target"]; pr = prs.get(proj)
                    s["launch_target"] = pr.o[oid].get("name", name) if pr and oid in pr.o else name
                    if proj not in prs:
                        uns.append({"where": "scheme " + s["name"], "kind": "workspace_scheme_container", "disposition": "unsupported",
                                    "reason": "launch target's container %r is not a project of the workspace" % rel})
                if not shared:
                    uns.append({"where": fn, "kind": "user_scheme", "disposition": "unsupported", "reason": "per-user scheme; not part of the checked-in build"})
                for a in s["pre_actions"] + s["post_actions"]:
                    uns.append({"where": "scheme " + s["name"], "kind": "scheme_action", "disposition": "needs_migration",
                                "reason": "%s action %r runs a shell script outside the target graph" % (a["stage"], a["title"])})
                out.append(s)
    return out

def sdk_condition_values(settings_json):
    """(base name, [CanonicalName] + PropertyConditionFallbackNames if IsBaseSDK), as SWBCore/SDKRegistry.swift:193 builds them."""
    with open(settings_json, encoding="utf-8") as f:
        d = json.load(f)
    name = d.get("CanonicalName") or d["Name"]
    base = re.match(r'[^0-9]+', name).group(0)
    is_base = str(d.get("IsBaseSDK", d.get("isBaseSDK", False))).lower() in ("yes", "true", "1")  # SDKRegistry.swift:647
    return base, [name] + (list(d.get("PropertyConditionFallbackNames", [])) if is_base else [])

if __name__ == "__main__":
    a = sys.argv[1:]
    out = a[a.index("--out") + 1] if "--out" in a else None
    sdk_values = {}
    for i, x in enumerate(a):
        if x == "--sdk":  # base=path of the .sdk directory
            base, p = a[i + 1].split("=", 1)
            sdk_values[base] = sdk_condition_values(os.path.join(p, "SDKSettings.json"))[1]
        elif x == "--sdk-version":  # base=version
            base, ver = a[i + 1].split("=", 1)
            sdk_values[base] = [base + ver]
    sdk_data, platform_data = {}, {}
    for i, x in enumerate(a):
        if x == "--platform-data":  # name=path of the .platform directory (its Info.plist)
            name, p = a[i + 1].split("=", 1)
            import plistlib
            with open(os.path.join(p, "Info.plist"), "rb") as f: platform_data[name] = plistlib.load(f)
        if x == "--sdk-data":  # base=path of the .sdk directory
            base, p = a[i + 1].split("=", 1)
            with open(os.path.join(p, "SDKSettings.json"), encoding="utf-8") as f: sdk_data[base] = (p, json.load(f))
    # --builtins TARGET (repeatable, * for every target): also write each cell's "builtins", every setting ingest models with the built-in layers (4.INIX-550)
    builtin_targets = [a[i + 1] for i, x in enumerate(a) if x == "--builtins"]
    try: text = json.dumps(ingest(a[0], sdk_values, builtin_targets, sdk_data, a[a.index("--xcode-version") + 1] if "--xcode-version" in a else None,
                                     platform_data), indent=1, sort_keys=True) + "\n"
    except OSError as e: raise SystemExit("ingest: refused: a file the project needs is not there: %s (%s)" % (e.filename, e.strerror))
    open(out, "w").write(text) if out else sys.stdout.write(text)
