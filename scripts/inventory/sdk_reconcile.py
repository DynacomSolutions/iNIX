#!/usr/bin/env python3
"""Reconcile inventory availability cells against the stable SDKs: the Xcode 27.1 image, iOS 27.1 and the rest 27.0 (5.INIX-146, 5.INIX-201, 5.INIX-518).
  python3 -I scripts/inventory/sdk_reconcile.py check                      offline: CSV cells must equal the committed snapshot
  python3 -I scripts/inventory/sdk_reconcile.py generate --sdks DIR [--also 27.1=DIR]   read the SDKs, rewrite the snapshot and the CSV cells
  python3 -I scripts/inventory/sdk_reconcile.py verify --sdks DIR [--also 27.1=DIR]     read the SDKs, fail if the snapshot or the CSV drifted
  python3 -I scripts/inventory/sdk_reconcile.py --self-test
DIR holds the <Platform>.platform/Developer/SDKs/<Platform>.sdk trees. The spec (inix-201-sdk-symbols.json) maps an inventory row to a framework
and symbols: "Name" is an Objective-C class or protocol, "fn:", "t:", "e:" and "m:" are a C function, a type or constant, an enumerator and an Objective-C member,
"swift:Name" or "swift:Type.member" is a Swift declaration, "tbd:ARCH" asks only whether the framework's .tbd lists ARCH for the platform ("tbd:" alone: any target).
A row with "sdk": "27.1" is judged against a secondary, inventory-only SDK pin (5.INIX-335, image xcode-27.1-cirrus in scripts/sdk/xcode_images.py), given as --also 27.1=DIR; the project toolchain pin stays 27.0. Its cells may name versions up to that SDK. Without --also, verify skips those rows.
An optional "judge" list limits the platforms the symbols decide; the others stay available and unversioned. Rows that have no SDK symbol sit in "unmapped" with the reason; check fails on a row in neither.
A platform is unavailable when the framework has no .tbd target for it, when no listed symbol is declared there, or when every declared symbol is
unavailable for it. Declarations come from the headers (API_AVAILABLE/API_DEPRECATED/NS_AVAILABLE macros, #if TARGET_OS_* evaluated per platform) and
from the platform's .swiftinterface (@available). The row version is the earliest introduction among the available symbols.
macCatalyst reads the MacOSX SDK: the -maccatalyst .tbd targets, the System/iOSSupport frameworks and the -ios-macabi interfaces; a missing
macCatalyst version is inferred from iOS (at least 13.1) and recorded as such.
Conditions are three-valued: a C #if naming a macro this script does not know, and a Swift #if on hasAttribute or a custom flag, are unknown.
A declaration under an unknown condition counts only when no definitely-active declaration exists, and the row's "why" then says so. Swift #if (os, arch,
targetEnvironment, compiler, swift, _pointerBitWidth, $Feature, hasFeature, canImport against the SDK's .swiftmodule directories) is evaluated per .swiftinterface; every architecture's interface is read and merged (earliest version,
unavailable only when every interface says so).
C macros are known from TARGET_OS_*, clang built-ins (__OBJC2__), in-file #define, include guards and integer #define in the headers reached by #include/#import
inside the SDK (5.INIX-307). A build-flag macro listed in BUILD_FLAG_DEFAULTS takes its default (0: a build with no -D, 5.INIX-360); the spec's "headers" key then points at the file the header's #else imports.
shortcut: any other macro set only by a build flag (-D) or by a non-integer #define stays unknown, so such blocks stay conditional."""
import argparse, csv, functools, glob, io, itertools, json, os, re, sys, tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "scripts/sdk"))
import xcode_images  # noqa: E402
CSV = os.path.join(REPO, "docs/research/inix-003-api-inventory.csv")
SNAP = os.path.join(REPO, "docs/research/inix-201-sdk-availability.json")
SPEC = os.path.join(REPO, "docs/research/inix-201-sdk-symbols.json")  # row id -> framework + symbols, plus "unmapped"
SDK = {"ios": "iPhoneOS", "macos": "MacOSX", "tvos": "AppleTVOS", "watchos": "WatchOS", "visionos": "XROS", "catalyst": "MacOSX"}
TBD = {"ios": "-ios", "macos": "-macos", "tvos": "-tvos", "watchos": "-watchos", "visionos": "-xros", "catalyst": "-maccatalyst"}
SWIFTSUF = {"ios": "-apple-ios", "macos": "-apple-macos", "tvos": "-apple-tvos", "watchos": "-apple-watchos", "visionos": "-apple-xros", "catalyst": "-apple-ios-macabi"}
COLS = {"iOS": "ios", "iPadOS": "ios", "macOS": "macos", "tvOS": "tvos", "watchOS": "watchos", "visionOS": "visionos", "macCatalyst": "catalyst"}
ALIAS = {"macosx": "macos", "xros": "visionos", "maccatalyst": "catalyst", "ipados": "ios"}
# C preprocessor values per platform; names not listed are treated as active (never hide a declaration on a guess).
PP = {p: {"TARGET_OS_MAC": 1, "TARGET_OS_SIMULATOR": 0, "TARGET_OS_DRIVERKIT": 0, "TARGET_OS_BRIDGE": 0, "TARGET_OS_WIN32": 0, "TARGET_OS_LINUX": 0, "TARGET_OS_UNIX": 0,
          "__cplusplus": 0, "__OBJC__": 1, "TARGET_OS_IOS": int(p in ("ios", "catalyst")), "TARGET_OS_IPHONE": int(p != "macos"), "TARGET_OS_OSX": int(p == "macos"),
          "TARGET_OS_TV": int(p == "tvos"), "TARGET_OS_WATCH": int(p == "watchos"), "TARGET_OS_VISION": int(p == "visionos"), "TARGET_OS_XR": int(p == "visionos"),
          "TARGET_OS_MACCATALYST": int(p == "catalyst"), "TARGET_OS_UIKITFORMAC": int(p == "catalyst"), "TARGET_OS_EMBEDDED": int(p not in ("macos", "catalyst")),
          "TARGET_OS_NANO": int(p == "watchos")} for p in SDK}
BUILTIN = {"__OBJC2__": 1, "__APPLE__": 1, "__MACH__": 1}  # clang predefines, true for every platform here
# Macros that only a build command line (-D) sets. A stock build passes none, so an undefined name is 0 (C rule for #if; defined() is false). One reason per entry.
BUILD_FLAG_DEFAULTS = {
    "USE_ARKIT_PUBLIC_HEADERS": 0,  # ARKit/ARSession.h: Apple-internal flag that stock Xcode never sets, so the header takes its #else and imports ARKitCore/ARSession.h (5.INIX-360)
}
NOT_JUDGED = "not judged by the SDK for this row"
SWIFT_NAME = {"ios": "ios", "ipados": "ios", "macos": "macos", "tvos": "tvos", "watchos": "watchos", "visionos": "visionos", "xros": "visionos", "maccatalyst": "catalyst"}


def vt(v):
    """Version string -> tuple without trailing zeros, so 8 equals 8.0 and 10_7 equals 10.7."""
    t = [int(x) for x in re.split(r"[._]", v) if x.isdigit()]
    while len(t) > 1 and t[-1] == 0: t.pop()
    return tuple(t)


def vs(t):
    t = list(t)
    while len(t) < 2: t.append(0)
    return ".".join(map(str, t))


def lead(cell):
    """The leading version of an inventory cell ("27.2 beta" -> "27.2"), or None for unavailable/unverified."""
    m = re.match(r"\d+(?:\.\d+)*", cell.strip())
    return m.group(0) if m else None


@functools.lru_cache(maxsize=None)
def lines_of(path):
    return open(path, errors="replace").read().split("\n")


def has_include(root, arg):
    """__has_include(<Fw/Header.h>) against the SDK; True when the SDK root is unknown."""
    m = re.match(r'[<"]([^/>"]+)/([^>"]+)[>"]', arg.strip())
    if not root or not m: return True
    fw, h = m.groups()
    return any(os.path.exists(os.path.join(root, d, fw + ".framework/Headers", h)) for d in ("System/Library/Frameworks", "System/Library/SubFrameworks", "System/iOSSupport/System/Library/Frameworks")) or os.path.exists(os.path.join(root, "usr/include", fw, h))


def not3(a): return None if a is None else not a


def and3(a, b): return False if a is False or b is False else (None if a is None or b is None else True)


def or3(a, b): return True if a is True or b is True else (None if a is None or b is None else False)


def cond_mask(lines, ev, env=None, inc=None):
    """Per line: True when it is inside only active conditional branches, False when inside an inactive one, None when a condition is unknown.
    ev(expr) returns True, False or None. Handles #if/#ifdef/#ifndef/#elif/#elseif/#else/#endif; env (if given) collects `#define NAME [int]` made in definitely-active branches (a define under an unknown condition makes the name unknown); inc(arg) (if given) runs for each #include/#import outside an inactive branch."""
    out = []; st = []  # st entry: [parent_active, taken, active]; taken is True/False/None like active
    for n, ln in enumerate(lines):
        m = re.match(r"\s*#\s*(ifdef|ifndef|if|elif|elseif|else|endif|define|undef|include|import)\b(.*)", ln)
        if m:
            d, rest = m.groups(); par = st[-1][2] if st else True; w = rest.split()
            if d in ("include", "import"):
                if inc and par is not False: inc(rest.strip())
            elif d in ("define", "undef"):
                if env is not None and w and par is not False:
                    if d == "undef" or par is None: env.pop(w[0].split("(")[0], None)
                    elif "(" not in w[0]:
                        try: env[w[0]] = int(w[1], 0) if len(w) > 1 else 1
                        except ValueError: env.pop(w[0], None)  # a non-integer value: truthiness unknown
            elif d in ("if", "ifdef", "ifndef"):
                if d == "if": c = ev(rest)
                elif not w: c = None
                else:
                    c = ev("defined(%s)" % w[0])
                    nxt = next((x for x in lines[n + 1:n + 4] if x.strip()), "")
                    if d == "ifndef" and re.match(r"\s*#\s*define\s+%s\b" % re.escape(w[0]), nxt) and c is None: c = True  # an include guard
                    elif d == "ifndef": c = not3(c)
                st.append([par, c, and3(par, c)])
            elif d in ("elif", "elseif") and st:
                s_ = st[-1]; c = and3(not3(s_[1]), ev(rest)); s_[1] = or3(s_[1], c); s_[2] = and3(s_[0], c)
            elif d == "else" and st:
                s_ = st[-1]; s_[2] = and3(s_[0], not3(s_[1])); s_[1] = True
            elif d == "endif" and st: st.pop()
        out.append(st[-1][2] if st else True)
    return out


def resolve_include(root, arg, here=None):
    """Path of an #include/#import argument inside the SDK (<Fw/H.h> or "H.h" next to the including file), or None."""
    m = re.match(r'([<"])([^>"]+)[>"]', arg)
    if not root or not m: return None
    fw, _, h = m.group(2).partition("/")
    c = [os.path.join(root, d, fw + ".framework/Headers", h) for d in ("System/Library/Frameworks", "System/Library/SubFrameworks", "System/iOSSupport/System/Library/Frameworks")] + [os.path.join(root, "usr/include", m.group(2))]
    if m.group(1) == '"' and here: c.insert(0, os.path.join(os.path.dirname(here), m.group(2)))
    return next((x for x in c if os.path.isfile(x)), None)


_busy = set()


@functools.lru_cache(maxsize=None)
def header_defines(path, plat, root):
    """The integer macros a header (and what it includes) leaves defined on plat, as {name: value}; a cycle contributes nothing."""
    if (path, plat) in _busy: return {}
    _busy.add((path, plat))
    try:
        env = dict(PP[plat]); pp_active(lines_of(path), plat, root, path, env)
        return {k: v for k, v in env.items() if k not in PP[plat]}  # the pinned TARGET_OS_* values stay
    finally: _busy.discard((path, plat))


def pp_active(lines, plat, root=None, path=None, env=None):
    """cond_mask for C headers on plat: TARGET_OS_* values from PP, compiler built-ins, __has_include against the SDK root, and integer macros defined by
    the headers it includes; names not known are unknown (None). env (if given) receives the definitions."""
    env = dict(PP[plat]) if env is None else env
    env.update(BUILTIN); env.update(BUILD_FLAG_DEFAULTS)

    def ev(expr):
        e = re.sub(r"/\*.*?\*/|//.*", "", expr); unk = []

        def var():
            unk.append(len(unk)); return "_u%d" % (len(unk) - 1)
        e = re.sub(r"\bdefined\s*\(?\s*(\w+)\s*\)?", lambda m: str(int(bool(env[m.group(1)]))) if m.group(1) in env else var(), e)
        e = re.sub(r"\b__has_include\s*\(\s*([^()]*?)\s*\)", lambda m: "1" if has_include(root, m.group(1)) else "0", e)
        e = re.sub(r"\b__\w+\s*\([^()]*\)", "1", e)
        e = re.sub(r"\b(?!_u\d+\b)[A-Za-z_]\w*\b", lambda m: str(env[m.group(0)]) if m.group(0) in env else var(), e)
        if not re.fullmatch(r"[\d\s()!&|=<>]+", re.sub(r"_u\d+", "0", e)) or len(unk) > 4: return None
        e = e.replace("&&", " and ").replace("||", " or ").replace("!=", "\0").replace("!", " not ").replace("\0", "!=")
        res = set()
        for vals in itertools.product((0, 1, 2, 1000), repeat=len(unk)):  # an unknown macro may hold any value
            try: res.add(bool(eval(e, {"__builtins__": {}}, {"_u%d" % i: v for i, v in enumerate(vals)})))
            except Exception: return None
        return res.pop() if len(res) == 1 else None
    def inc(arg):
        t = resolve_include(root, arg, path)
        if t and t != path: env.update(header_defines(t, plat, root))
    return cond_mask(lines, ev, env, inc)


SWIFT_OS = {"iOS": "ios", "macOS": "macos", "OSX": "macos", "tvOS": "tvos", "watchOS": "watchos", "visionOS": "xros", "xrOS": "xros"}
ARCHS = {"arm64e": {"arm64e", "arm64"}, "arm64": {"arm64"}, "arm64_32": {"arm64_32"}, "armv7k": {"armv7k", "arm"}, "x86_64": {"x86_64"}}
ALL_ARCHS = {"arm", "arm64", "arm64e", "arm64_32", "armv7k", "armv7", "armv7s", "i386", "x86_64", "wasm32", "powerpc64", "powerpc64le", "s390x"}


@functools.lru_cache(maxsize=None)
def swift_ctx(path):
    """(os, arch, environment, compiler version, language version) for one .swiftinterface, from its file name and header."""
    arch, _, rest = os.path.basename(path)[:-len(".swiftinterface")].partition("-apple-")
    osn, _, env = rest.partition("-")
    head = "\n".join(lines_of(path)[:3])
    m = re.search(r"Swift version (\d+(?:\.\d+)*)", head); e = re.search(r"effective-(\d+(?:\.\d+)*)", head)
    comp = vt(m.group(1)) if m else None
    m = re.match(r"(.*?)(?:/System/(?:Library|iOSSupport)/|/usr/lib/swift/)", path)
    return osn, arch.split(".")[0], env, comp, vt(e.group(1)) if e else comp, m.group(1) if m else None  # the SDK root, for canImport


# $Feature and hasFeature defaults (5.INIX-361). A swiftinterface guards newer syntax with `$Feature` and keeps an #else for older compilers, so the
# current compiler supports every $Feature: true, except $Embedded (Embedded Swift is not what the SDK targets). hasFeature(X) asks whether the
# build enables X, and a default build enables none of the experimental or upcoming ones: false. shortcut: a build with -enable-experimental-feature differs.
FEATURE_OFF = {"Embedded"}


def can_import(mod, ctx):
    osn, env, root = ctx[0], ctx[2], ctx[5] if len(ctx) > 5 else None
    if root is None: return None
    base = [root + "/usr/lib/swift", root + "/System/Library/Frameworks/%s.framework/Modules" % mod]
    if env == "macabi": base.append(root + "/System/iOSSupport/System/Library/Frameworks/%s.framework/Modules" % mod)
    return any(glob.glob("%s/%s.swiftmodule/*-apple-%s%s.*" % (b, mod, osn, "-" + env if env else "")) for b in base)


def swift_atom(tok, ctx):
    osn, arch, env, comp, lang = ctx[:5]
    if tok in ("true", "false"): return tok == "true"
    if tok.startswith("$"): return tok[1:] not in FEATURE_OFF
    m = re.fullmatch(r"(\w+)\s*\((.*)\)", tok)
    if not m: return None  # custom flags
    name, arg = m.group(1), m.group(2).strip()
    if name in ("compiler", "swift"):
        mm = re.fullmatch(r"(>=|<)\s*(\d+(?:\.\d+)*)", arg); ver = comp if name == "compiler" else lang
        if not mm or ver is None: return None
        want = vt(mm.group(2))
        return want <= ver if mm.group(1) == ">=" else ver < want
    if name == "os":
        if arg == "anyAppleOS": return True
        if arg in SWIFT_OS: return osn == SWIFT_OS[arg]
        return False if arg in ("Windows", "Android", "Linux", "FreeBSD", "OpenBSD", "WASI", "Cygwin", "Haiku") else None
    if name == "arch": return arg in ARCHS.get(arch, {arch}) if arg in ALL_ARCHS else None
    if name == "targetEnvironment":
        return {"simulator": env == "simulator", "macCatalyst": env == "macabi", "macabi": env == "macabi"}.get(arg)
    if name == "_pointerBitWidth": return (arch not in ("arm64_32", "armv7k")) == (arg == "_64") if arg in ("_32", "_64") else None
    if name == "_endian": return arg == "little" if arg in ("little", "big") else None
    if name == "_runtime": return arg == "_ObjC" if arg in ("_ObjC", "_Native") else None
    if name == "canImport": return can_import(arg, ctx) if re.fullmatch(r"\w+", arg) else None  # a _version: form stays unknown
    if name == "hasFeature": return False if re.fullmatch(r"\w+", arg) else None
    return None  # hasAttribute and the like


@functools.lru_cache(maxsize=None)
def swift_cond(expr, ctx):
    toks = re.findall(r"\w+\s*\((?:[^()]|\([^()]*\))*\)|\$\w+|\w+|&&|\|\||!|\(|\)", expr.split("//")[0]); pos = [0]

    def peek(): return toks[pos[0]] if pos[0] < len(toks) else None

    def take():
        pos[0] += 1; return toks[pos[0] - 1]

    def p_or():
        v = p_and()
        while peek() == "||": take(); v = or3(v, p_and())
        return v

    def p_and():
        v = p_not()
        while peek() == "&&": take(); v = and3(v, p_not())
        return v

    def p_not():
        t = take()
        if t == "!": return not3(p_not())
        if t == "(":
            v = p_or(); take(); return v
        return swift_atom(t, ctx)
    try:
        v = p_or()
        return v if pos[0] == len(toks) else None
    except IndexError: return None


@functools.lru_cache(maxsize=None)
def swift_mask(path):
    ctx = swift_ctx(path)
    return cond_mask(lines_of(path), lambda e: swift_cond(e, ctx))


def macros(text):
    """Return (available {platform: version or None}, unavailable set) from the availability macros in text."""
    av, un = {}, set()
    for kind, body in re.findall(r"\bAPI_(AVAILABLE|UNAVAILABLE|DEPRECATED|DEPRECATED_WITH_REPLACEMENT)(?:_BEGIN)?\(((?:[^()]|\([^()]*\))*)\)", text):
        if kind == "UNAVAILABLE":
            for p in re.findall(r"\b([A-Za-z]+)\s*(?:,|$)", body): un.add(ALIAS.get(p.lower(), p.lower()))
            continue
        for p, v in re.findall(r"\b([A-Za-z]+)\s*\(\s*([A-Za-z0-9._]+)", body):
            p = ALIAS.get(p.lower(), p.lower())
            if p not in SDK: continue
            if v == "NA": un.add(p)
            elif v[0].isdigit(): av[p] = v
    for a, b in re.findall(r"\bNS_(?:CLASS_)?AVAILABLE\(\s*([0-9_]+|NA)\s*,\s*([0-9_]+|NA)\s*\)", text):
        for p, v in (("macos", a), ("ios", b)):
            if v == "NA": un.add(p)
            else: av[p] = v
    for kind, v in re.findall(r"\bNS_(?:CLASS_)?AVAILABLE_(IOS|IPHONE|MAC)\(\s*([0-9_]+)\s*\)", text):
        av["macos" if kind == "MAC" else "ios"] = v
    for v in re.findall(r"\b__IOS_AVAILABLE\(\s*([0-9_]+)\s*\)", text): av["ios"] = v
    return av, un


def merge(matches):
    """Combine several declarations of one symbol: earliest version per platform, unavailable only where every declaration says so."""
    if not matches: return None
    av, un = {}, set()
    for p in {p for a, u in matches for p in list(a) + list(u)}:
        if all(p in u for a, u in matches): un.add(p)
        else:
            vers = [vt(a[p]) for a, u in matches if p in a and p not in u]
            if vers: av[p] = vs(min(vers))
            elif any(p in a for a, u in matches): av[p] = None
    return av, un


def c_pattern(sym):
    kind, _, name = sym.rpartition(":") if ":" in sym else ("", "", sym)
    if kind == "fn": return re.compile(r"\b%s\s*\(" % name, re.M), True
    if kind == "m": return re.compile(r"^\s*(?:[-+]\s*\(|@property).*\b%s\b" % name, re.M), True
    if kind == "e": return re.compile(r"^\s*%s\b" % name, re.M), True
    if kind == "t": return re.compile(r"^\s*(?:typedef|extern|struct|enum|[A-Z_]*EXPORT|[A-Z]+_EXTERN)\b.*\b%s\b|\b(?:NS_ENUM|NS_OPTIONS|NS_TYPED_ENUM|NS_STRING_ENUM|CF_ENUM|CF_OPTIONS)\([^)]*\b%s\b" % (name, name), re.M), True
    return re.compile(r"@(?:interface|protocol)\s+%s\b(?!\s*\()" % name, re.M), False


def definite(found):
    """(merged (available, unavailable) or None, conditional). Declarations under a condition that cannot be evaluated count only when no definite one exists."""
    sure = [f for f, c in found if not c]
    return merge(sure or [f for f, c in found]), bool(found) and not sure


def declaration(path_list, sym, plat=None, root=None, cond=False):
    """Find the declarations of sym in the headers; return merged (available, unavailable) from the macros in force at each line, or None.
    With plat, lines in #if branches that are inactive for that platform are skipped; lines under an unknown condition are used only when no
    other declaration exists. cond=True returns (merged, conditional) instead."""
    pat, fwd_scan = c_pattern(sym); found = []
    for path in sorted(path_list):
        lines = lines_of(path)
        if not pat.search("\n".join(lines)): continue
        mask = pp_active(lines, plat, root, path) if plat else None; stack = []
        for i, ln in enumerate(lines):
            if mask and mask[i] is False: continue
            if ln.lstrip().startswith("#"): continue
            if re.search(r"\bAPI_(?:AVAILABLE|UNAVAILABLE)_BEGIN\b", ln): stack.append(macros(ln))
            elif re.search(r"\bAPPKIT_API_UNAVAILABLE_BEGIN_MACCATALYST\b", ln): stack.append(({}, {"catalyst"}))
            elif re.search(r"\bAPI_(?:AVAILABLE|UNAVAILABLE)_END\b", ln) and stack: stack.pop()
            if not pat.search(ln) or ln.lstrip().startswith(("*", "//")): continue
            back = []
            for j in range(i - 1, max(i - 6, -1), -1):  # macros sit on the lines directly above, up to a comment end or blank line
                if not lines[j].strip() or "*/" in lines[j] or lines[j].startswith("@end") or re.search(r"API_(?:AVAILABLE|UNAVAILABLE)_(?:END|BEGIN)", lines[j]) or lines[j].rstrip().endswith((";", "}")): break
                if not lines[j].lstrip().startswith("#"): back.append(lines[j])  # a preprocessor line between the macros and the declaration is skipped
            fwd = []
            if fwd_scan:
                for j in range(i, min(i + 6, len(lines))):
                    fwd.append(lines[j])
                    if ";" in lines[j]: break
            av, un = macros(" ".join(back[::-1] + [ln] + fwd))
            bav, bun = {}, set()
            for sa, su in stack: bav.update(sa); bun |= su
            bav.update(av)  # the declaration's own macros win over the block's
            found.append(((bav, un | bun), bool(mask) and mask[i] is None))
    r = definite(found)
    return r if cond else r[0]


SW_KW = r"(struct|class|enum|actor|protocol|typealias|macro|func|var|let|case)"


def swift_attrs(lines, i):
    """(available {platform: version}, unavailable set) from the @available lines directly above line i, plus an inline @available on it."""
    txt = [lines[i]]
    j = i - 1
    while j >= 0 and lines[j].lstrip().startswith("@"): txt.append(lines[j]); j -= 1
    av, un = {}, set()
    for t in txt:
        for body in re.findall(r"@available\(((?:[^()\"]|\"[^\"]*\"|\([^()]*\))*)\)", t):
            parts = [x.strip() for x in re.split(r",(?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)", body)]
            plat0 = SWIFT_NAME.get(parts[0].split()[0].lower()) if parts and parts[0] else None
            if plat0 and len(parts) > 1 and parts[1].startswith("unavailable") and " " not in parts[0]: un.add(plat0); continue
            if plat0 and len(parts) > 1 and parts[1].startswith("introduced"): av[plat0] = parts[1].split(":")[1].strip(); continue
            for x in parts:
                m = re.fullmatch(r"(\w+)\s+([0-9][0-9.]*)", x)
                if m and SWIFT_NAME.get(m.group(1).lower()): av[SWIFT_NAME[m.group(1).lower()]] = m.group(2)
    return av, un


def swift_decl(files, sym, cond=False):
    """Find 'Name' or 'Type.member' in the interface files (one per architecture); return (available, unavailable) merged over the enclosing
    declarations, or None. #if blocks are evaluated per file (os, arch, compiler); an unknown condition counts only when no definite declaration exists.
    cond=True returns (merged, conditional) instead."""
    typ, _, name = sym.rpartition(".")
    pat = re.compile(r"^\s*(?:@[\w:]+(?:\([^)]*\))?\s+|(?:public|open|package|final|static|class|mutating|nonisolated|indirect|override|convenience|required|dynamic)\s+)*%s\s+(?:[\w.]*\.)?%s\b" % (SW_KW, re.escape(name)))
    found = []
    for path in sorted(files):
        lines = lines_of(path); mask = swift_mask(path)
        for i, ln in enumerate(lines):
            if mask[i] is False: continue
            m = pat.search(ln) if ln.strip() and not ln.lstrip().startswith(("//", "#", "@available")) else None
            if not m: continue
            if not re.search(r"\b(public|open|package)\b", ln) and not ln.startswith("  "): continue
            chain = []; ind = len(ln) - len(ln.lstrip())
            for k in range(i - 1, -1, -1):
                l2 = lines[k]
                if not l2.strip() or l2.lstrip().startswith(("@", "#", "//")): continue
                i2 = len(l2) - len(l2.lstrip())
                if i2 < ind and l2.rstrip().endswith("{"): chain.append(k); ind = i2
                if ind == 0: break
            if not typ and chain and m.group(1) in ("struct", "class", "enum", "actor", "protocol", "typealias", "macro"): continue  # a bare type name means the top-level one
            if typ and not any(re.search(r"\b(?:struct|class|enum|actor|protocol|extension)\s+(?:[\w.:]*[.:])?%s\b" % re.escape(typ.split(".")[-1]), lines[k]) for k in chain): continue
            av, un = {}, set()
            for k in [i] + chain:  # innermost first, so an outer declaration only fills what is missing
                a, u = swift_attrs(lines, k)
                for p, v in a.items(): av.setdefault(p, v)
                un |= {p for p in u if p not in av}
            found.append(((av, un), mask[i] is None))
    r = definite(found)
    return r if cond else r[0]


def frameworks(sdks, plat, name):
    root = os.path.join(sdks, SDK[plat] + ".platform/Developer/SDKs", SDK[plat] + ".sdk")
    out = [os.path.join(root, "System/Library/Frameworks", name + ".framework")]
    if plat == "catalyst": out.insert(0, os.path.join(root, "System/iOSSupport/System/Library/Frameworks", name + ".framework"))
    return root, [d for d in out if os.path.isdir(d)]


def interfaces(sdks, plat, root, modules):
    out = []
    for mod in modules:
        fws = frameworks(sdks, plat, mod)[1]
        for d in [f + "/Modules/%s.swiftmodule" % mod for f in fws] + [root + "/usr/lib/swift/%s.swiftmodule" % mod]:
            out += sorted(glob.glob(d + "/*" + SWIFTSUF[plat] + ".swiftinterface"))  # every architecture
    return out


def has_target(fws, name, plat):
    """True when one of the framework directories has a .tbd listing the platform's target."""
    return any(os.path.exists(f + "/" + name + ".tbd") and TBD[plat] in open(f + "/" + name + ".tbd").read(4096) for f in fws)


def symbol_state(sdks, plat, s, sym):
    """(declared-and-available, version or None, note) for one spec symbol on one platform. "Fw|sym" reads that framework instead of the row's."""
    fw, _, name = sym.rpartition("|"); fw = fw or s.get("framework", ""); modules = s.get("modules") or [fw] if not fw or fw == s.get("framework") else [fw]
    root, fws = frameworks(sdks, plat, fw) if fw else (None, [])
    if root is None: root = os.path.join(sdks, SDK[plat] + ".platform/Developer/SDKs", SDK[plat] + ".sdk")
    if fws and not has_target(fws, fw, plat): return False, None, "no .tbd target for " + plat  # a framework that exists but lacks the platform's target
    if name.startswith("tbd:"):  # presence of a framework or architecture slice, no declaration to read
        ok = any(os.path.exists(f + "/" + fw + ".tbd") and name[4:] + TBD[plat] in open(f + "/" + fw + ".tbd").read(4096) for f in fws)
        return ok, None, "ok" if ok else "no .tbd target " + name[4:] + TBD[plat]
    if name.startswith("swift:"):
        d, maybe = swift_decl(interfaces(sdks, plat, root, modules), name[6:], True); how = "interface"
    else:
        name, _, only = name.partition("@")  # "m:name@File.h" limits the search to that header
        heads = [h for f in fws for h in glob.glob(f + "/Headers/**/*.h", recursive=True)] + [os.path.join(root, h) for h in s.get("headers", [])]
        d, maybe = declaration([h for h in heads if os.path.exists(h) and (not only or os.path.basename(h) == only)], name, plat, root, True); how = "header"
    if d is None: return False, None, "not declared"
    av, un = d
    if plat in un or (plat == "catalyst" and plat not in av and "ios" in un): return False, None, "unavailable in " + how  # macCatalyst follows iOS unless it says otherwise
    v, note = av.get(plat), "ok" + (", only under a condition the parser cannot evaluate" if maybe else "")
    if v is None and plat == "catalyst" and av.get("ios"): v, note = vs(max(vt(av["ios"]), (13, 1))), "ok, catalyst version inferred from iOS"
    elif v is None and plat == "visionos" and av.get("ios") and how == "header": v, note = "1.0", "ok, visionOS version inferred from iOS"
    return True, v, note


def derive(sdks, spec, also=None):
    also = also or {}
    out = {}
    for rid, s in sorted(spec.items()):
        if rid == "unmapped": continue
        sdks_ = also.get(s["sdk"]) if s.get("sdk") else sdks
        if sdks_ is None: continue  # secondary pin not supplied
        cells = {}
        for p in SDK:
            if p not in s.get("judge", SDK):
                cells[p] = {"state": "available", "why": NOT_JUDGED}; continue
            res = [(sym,) + symbol_state(sdks_, p, s, sym) for sym in s["symbols"]]
            ok = [r for r in res if r[1]]; vers = [vt(r[2]) for r in ok if r[2]]
            cell = {"state": "available" if ok else "unavailable", "why": "; ".join(f"{a}: {d}" for a, b, c, d in res)}
            if vers and len(vers) == len(ok): cell["version"] = vs(min(vers))  # an unversioned symbol would make the minimum a guess
            cells[p] = cell
        out[rid] = {"framework": s.get("framework", ""), "symbols": s["symbols"], "cells": cells}
        if s.get("sdk"): out[rid]["sdk"] = s["sdk"]
    return out


def read_csv():
    return list(csv.reader(open(CSV, newline="")))


def cell_state(v):
    return "unavailable" if v == "unavailable" else "available"


META = ("_sdk", "_pin")  # snapshot keys that are not inventory rows


def sdk_ver(snap):
    return snap.get("_sdk", "27.0")


def newer(row_hdr, r, lv, cell, top):
    """A cell the SDK cannot judge: the version is newer than the SDK, or the row records a 27.0 change to a symbol that is older."""
    if lv and vt(lv) > top: return True
    return bool(lv and cell.get("version") and r[row_hdr.index("new_in_27")] == "yes" and vt(lv) > vt(cell["version"]))


def drift(snap, rows, spec=None):
    hdr = rows[0]; idx = {c: hdr.index(c) for c in COLS}; bad = []; ids = {r[0] for r in rows}
    for r in rows[1:]:
        if r[0] not in snap or r[0] in META: continue
        top = vt(snap[r[0]].get("sdk") or sdk_ver(snap))
        for c, p in COLS.items():
            cell = snap[r[0]]["cells"][p]; cur = r[idx[c]]; lv = lead(cur)
            if cell.get("why") == NOT_JUDGED and snap[r[0]].get("sdk"): continue  # the secondary SDK subset does not judge this cell
            if lv and vt(lv) > top: continue  # newer than the SDK: cannot be checked
            if cell_state(cur) != cell["state"]: bad.append((r[0], c, cur, cell["state"])); continue
            if lv and cell.get("version") and vt(lv) != vt(cell["version"]) and not newer(hdr, r, lv, cell, top): bad.append((r[0], c, cur, cell["version"]))
    missing = [k for k in snap if k not in META and k not in ids]
    if spec is not None:  # every inventory row is either mapped to SDK symbols or listed with a reason
        known = set(snap) | set(spec.get("unmapped", {}))
        missing += [r[0] for r in rows[1:] if r[0] not in known]
        missing += [k for k in spec.get("unmapped", {}) if k not in ids]
    return bad, missing


def apply(snap, rows):
    hdr = rows[0]
    for r in rows[1:]:
        if r[0] not in snap or r[0] in META: continue
        top = vt(snap[r[0]].get("sdk") or sdk_ver(snap))
        for c, p in COLS.items():
            cell = snap[r[0]]["cells"][p]; i = hdr.index(c); lv = lead(r[i])
            if cell.get("why") == NOT_JUDGED and snap[r[0]].get("sdk"): continue  # a secondary-pin row keeps the cells its SDK subset cannot judge (5.INIX-335)
            if lv and vt(lv) > top: continue
            if cell["state"] == "unavailable":
                r[i] = "unavailable"
            elif r[i] == "unavailable": r[i] = cell.get("version", "unverified")
            elif cell.get("version") and not newer(hdr, r, lv, cell, top):
                # a row that records a 27.0 change keeps "unverified" when the symbol itself is older
                if lv or r[hdr.index("new_in_27")] != "yes" or vt(cell["version"]) >= (27,): r[i] = cell["version"]
    return rows


def dump(rows):
    b = io.StringIO(); csv.writer(b, lineterminator="\n").writerows(rows); return b.getvalue()


def report(bad, missing):
    for b in bad: print("DRIFT %s %s: csv=%s sdk=%s" % b)
    for m in missing: print("MISSING row", m)
    return 1 if bad or missing else 0


def self_test():
    d = tempfile.mkdtemp(prefix="inix201-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    h = os.path.join(d, "a.h")
    open(h, "w").write("API_AVAILABLE_BEGIN(macos(10.13), ios(8))\n/* c */\nOS_EXPORT API_UNAVAILABLE(macos)\n@interface Foo : NSObject\n@end\n"
                       "API_AVAILABLE_END\n@interface Bar : NSObject\n@end\nvoid X(void) API_AVAILABLE(ios(2.0)) API_UNAVAILABLE(tvos);\n"
                       "#if TARGET_OS_IPHONE && !TARGET_OS_TV\nAPI_AVAILABLE(ios(9.0), maccatalyst(13.1))\n@interface Pho : NSObject\n@end\n#else\n@interface Pho2 : NSObject\n@end\n#endif\n"
                       "NS_CLASS_AVAILABLE(10_7, 4_0)\n@interface Old : NSObject\n@end\n- (void)go API_AVAILABLE(ios(11.0), macos(NA));\n")
    assert declaration([h], "Foo") == ({"ios": "8.0"}, {"macos"}), declaration([h], "Foo")
    assert declaration([h], "Bar") == ({}, set()), declaration([h], "Bar")
    assert declaration([h], "Nope") is None
    ar = os.path.join(d, "ar.h")  # build-flag default (5.INIX-360): the flagged block is inactive, an unlisted macro stays unknown
    open(ar, "w").write("#if (defined(USE_ARKIT_PUBLIC_HEADERS) && USE_ARKIT_PUBLIC_HEADERS) || !__has_include(<ARKitCore/ARSession.h>)\nA\n#else\nB\n#endif\n#if NOT_LISTED_FLAG\nC\n#endif\n")
    kc = os.path.join(d, "kit/System/Library/SubFrameworks/ARKitCore.framework/Headers"); os.makedirs(kc); open(kc + "/ARSession.h", "w").close()
    m = pp_active(open(ar).read().splitlines(), "ios", d + "/kit")
    assert BUILD_FLAG_DEFAULTS["USE_ARKIT_PUBLIC_HEADERS"] == 0 and m[1] is False and m[3] is True and m[6] is None, m  # A off, #else on, unlisted unknown
    assert has_include(d + "/kit", "<ARKitCore/ARSession.h>") and not has_include(d + "/kit", "<ARKitCore/Nope.h>")  # the ARKitCore header is found
    assert declaration([h], "fn:X") == ({"ios": "2.0"}, {"tvos"})
    assert declaration([h], "Pho", "ios") == ({"ios": "9.0", "catalyst": "13.1"}, set())
    assert declaration([h], "Pho", "tvos") is None and declaration([h], "Pho", "macos") is None
    assert declaration([h], "Pho2", "tvos") is not None and declaration([h], "Pho2", "ios") is None
    assert declaration([h], "Old")[0] == {"macos": "10.7", "ios": "4.0"} and vt("10_7") == (10, 7) and vt("8") == vt("8.0")
    assert declaration([h], "m:go") == ({"ios": "11.0"}, {"macos"}), declaration([h], "m:go")
    i = os.path.join(d, "x-apple-ios.swiftinterface")
    open(i, "w").write("@available(iOS 13.0, macOS 10.15, *)\n@available(watchOS, unavailable)\npublic struct Top {\n  @available(iOS 17.0, *)\n  public func member()\n}\n"
                       "@available(iOS 16.0, macCatalyst 16.1, *)\nextension Other.Top {\n  public var prop: Int { get }\n}\n#if compiler(>=5.3)\npublic protocol P {}\n#endif\n")
    assert swift_decl([i], "Top") == ({"ios": "13.0", "macos": "10.15"}, {"watchos"}), swift_decl([i], "Top")
    assert swift_decl([i], "Top.member") == ({"ios": "17.0", "macos": "10.15"}, {"watchos"}), swift_decl([i], "Top.member")
    assert swift_decl([i], "Top.prop")[0]["catalyst"] == "16.1" and swift_decl([i], "P") is not None and swift_decl([i], "Nope") is None
    snap = {"_sdk": "27.0", "r": {"cells": {p: {"state": "available", "version": "2.0"} for p in ("ios", "macos", "tvos", "watchos", "visionos", "catalyst")}}}
    snap["r"]["cells"]["tvos"] = {"state": "unavailable"}; snap["r"]["cells"]["macos"]["version"] = "10.7"
    rows = [["id"] + list(COLS) + ["new_in_27"], ["r", "2.0", "2.0", "10.7", "9.0", "2.0", "unverified", "27.2 beta", "no"]]
    bad, _ = drift(snap, rows); assert [b[1] for b in bad] == ["tvOS"], bad
    rows[1][3] = "10.8"; assert ("r", "macOS", "10.8", "10.7") in drift(snap, rows)[0]
    rows[1][3] = "10.7"
    assert drift(snap, apply(snap, rows)) == ([], []) and rows[1][4] == "unavailable" and rows[1][6] == "2.0" and rows[1][7] == "27.2 beta", rows
    rows[1][4] = "unavailable"; rows[1][8] = "yes"; rows[1][1] = "27.0"  # a 27.0 change to an older symbol is not drift, and unverified is not filled with the old version
    assert drift(snap, rows)[0] == [], drift(snap, rows); rows[1][6] = "unverified"; assert apply(snap, rows)[1][6] == "unverified" and rows[1][1] == "27.0"
    td = os.path.join(d, "Fw.framework"); os.makedirs(td); open(td + "/Fw.tbd", "w").write("targets: [ arm64_32-watchos, arm64-ios ]\n")
    sdks = os.path.join(d, "sdks"); r = os.path.join(sdks, "WatchOS.platform/Developer/SDKs/WatchOS.sdk/System/Library/Frameworks"); os.makedirs(os.path.dirname(r), exist_ok=True); os.symlink(os.path.dirname(td), r)
    spec = {"framework": "Fw", "symbols": ["tbd:arm64_32"]}
    assert symbol_state(sdks, "watchos", spec, "tbd:arm64_32")[0] and not symbol_state(sdks, "watchos", spec, "tbd:armv7k")[0] and not symbol_state(sdks, "visionos", spec, "tbd:arm64_32")[0]
    assert pp_active(["#if TARGET_OS_TV && !defined(__cplusplus)", "b", "#elif TARGET_OS_OSX", "c", "#else", "d", "#endif", "e"], "ios") == [False, False, False, False, True, True, True, True]
    assert pp_active(["#ifndef G_H", "#define G_H", "a", "#if UNKNOWN_MACRO", "b", "#endif", "#endif"], "tvos") == [True] * 3 + [None] * 2 + [True] * 2  # guard is active, unknown is None
    assert pp_active(["#if UNKNOWN || TARGET_OS_TV", "a", "#else", "b", "#endif"], "tvos")[1:4] == [True, False, False]  # decided despite the unknown
    assert pp_active(["#if UNKNOWN", "a", "#elif TARGET_OS_TV", "b", "#else", "c", "#endif"], "ios") == [None, None, False, False, None, None, True]
    assert pp_active(["#ifdef NOPE", "a", "#endif"], "ios")[1] is None and pp_active(["#define K 1", "#if K", "a", "#endif"], "ios")[2] is True
    hd = d + "/System/Library/Frameworks/Fw.framework/Headers"; os.makedirs(hd)  # a macro defined in an included header, one level down, behind a guard
    open(hd + "/K.h", "w").write("#ifndef K_H\n#define K_H\n#define FROM_K 1\n#define NOT_INT foo\n#endif\n"); open(hd + "/J.h", "w").write("#import <Fw/K.h>\n")
    assert pp_active(["#import <Fw/J.h>", "#if FROM_K", "a", "#endif", "#if NOT_INT", "b", "#endif", "#if __OBJC2__", "c", "#endif"], "ios", d)[1:] == [True, True, True, None, None, True, True, True, True]
    u = os.path.join(d, "u.h")  # a declaration under an unknown condition is kept but flagged; a definite one wins
    open(u, "w").write("#if SOME_UNKNOWN\nAPI_AVAILABLE(ios(5.0))\n@interface Maybe : NSObject\n@end\n#endif\n@interface Sure : NSObject\n@end\n#if SOME_UNKNOWN\nAPI_AVAILABLE(ios(5.0))\n@interface Sure : NSObject\n@end\n#endif\n")
    assert declaration([u], "Maybe", "ios", None, True) == (({"ios": "5.0"}, set()), True) and declaration([u], "Sure", "ios", None, True) == (({}, set()), False)
    assert swift_cond("os(iOS) && !targetEnvironment(simulator) && arch(arm64)", ("ios", "arm64e", "", (6, 4), (5, 10))) is True
    assert swift_cond("os(macOS) || arch(x86_64)", ("ios", "arm64e", "", (6, 4), (5, 10))) is False and swift_cond("compiler(>=5.3) && $Feature", ("ios", "arm64", "", (6, 4), (5, 10))) is True
    assert swift_cond("os(Windows) || ($Embedded && !os(Linux))", ("ios", "arm64", "", (6, 4), (5, 10))) is False and swift_cond("swift(>=6.0)", ("ios", "arm64", "", (6, 4), (5, 10))) is False
    os.makedirs(d + "/sdk/usr/lib/swift/Foo.swiftmodule"); open(d + "/sdk/usr/lib/swift/Foo.swiftmodule/arm64-apple-ios.swiftinterface", "w").close()
    cx = ("ios", "arm64", "", (6, 4), (5, 10), d + "/sdk")
    assert swift_cond("canImport(Foo)", cx) is True and swift_cond("canImport(Bar)", cx) is False and swift_cond("canImport(Foo, _version: 1.0)", cx) is None
    assert swift_cond("canImport(Foo)", ("ios", "arm64", "macabi", (6, 4), (5, 10), d + "/sdk")) is False and swift_cond("hasFeature(X) || $Embedded", cx) is False
    assert swift_cond("canImport(Foo)", ("ios", "arm64", "", (6, 4), (5, 10))) is None and swift_cond("hasAttribute(c)", cx) is None
    ia, ib = os.path.join(d, "arm64-apple-ios.swiftinterface"), os.path.join(d, "x86_64-apple-ios.swiftinterface")
    open(ia, "w").write("// swift-compiler-version: Apple Swift version 6.4 effective-5.10\n#if arch(arm64)\n@available(iOS 15.0, *)\npublic struct OnlyArm {}\n#else\n@available(iOS 99.0, *)\npublic struct OnlyArm {}\n#endif\n"
                       "#if canImport(Foo)\npublic struct Opt {}\n#endif\npublic struct Both {}\n")
    open(ib, "w").write("// swift-compiler-version: Apple Swift version 6.4 effective-5.10\n@available(iOS 14.0, *)\npublic struct Both {}\n#if arch(arm64)\npublic struct OnlyArm {}\n#endif\n")
    assert swift_decl([ia, ib], "OnlyArm", True) == (({"ios": "15.0"}, set()), False), swift_decl([ia, ib], "OnlyArm", True)  # inactive #else and inactive arch are skipped
    assert swift_decl([ia, ib], "Both", True) == (({"ios": "14.0"}, set()), False) and swift_decl([ia, ib], "Opt", True) == (({}, set()), True)
    assert drift(snap, rows, {"unmapped": {"gone": "x"}})[1] == ["gone"] and report([], ["x"]) == 1 and report([], []) == 0
    s2 = {"_sdk": "27.0", "n": {"sdk": "27.1", "cells": {p: {"state": "available", "version": "27.1"} for p in COLS.values()}}}  # secondary pin: a 27.1 cell is judged, not skipped
    r2 = [["id"] + list(COLS) + ["new_in_27"], ["n"] + ["27.1"] * 7 + ["yes"]]
    assert drift(s2, r2) == ([], []); r2[1][1] = "27.2"; assert drift(s2, r2)[0] == []  # 27.2 stays newer than the 27.1 pin
    r2[1][1] = "27.0"; assert drift(s2, r2)[0], "a 27.0 cell against a 27.1 SDK version is drift"
    print("sdk_reconcile self-test ok")


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("cmd", nargs="?", choices=["check", "generate", "verify"]); ap.add_argument("--sdks"); ap.add_argument("--also", action="append", default=[], help="VERSION=DIR of a secondary SDK pin"); ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test: return self_test()
    if not a.cmd: ap.error("command required")
    rows = read_csv(); spec = json.load(open(SPEC))
    if a.cmd == "check":
        return report(*drift(json.load(open(SNAP)), rows, spec))
    if not a.sdks: ap.error("--sdks required")
    also = dict(x.split("=", 1) for x in a.also)
    snap = derive(a.sdks, spec, also); snap["_sdk"] = "27.0"
    snap["_pin"] = {"image": xcode_images.STABLE["pin"], "xcode_build": xcode_images.STABLE["build"], "platform_sdk": xcode_images.STABLE["sdk"]}  # 5.INIX-518: the stable pin the cells were judged against
    if a.cmd == "generate":
        need = {v["sdk"] for v in spec.values() if isinstance(v, dict) and v.get("sdk")} - set(also)
        if need: ap.error("generate needs --also VERSION=DIR for " + ", ".join(sorted(need)))
        json.dump(snap, open(SNAP, "w"), indent=1, sort_keys=True); open(SNAP, "a").write("\n")
        open(CSV, "w", newline="").write(dump(apply(snap, rows))); return 0
    old = json.load(open(SNAP)); snap.update({k: v for k, v in old.items() if k not in snap and v.get("sdk")})  # secondary rows not re-read without --also
    if old != json.loads(json.dumps(snap)): print("DRIFT snapshot differs from the SDKs; run generate"); return 1
    return report(*drift(snap, rows, spec))


if __name__ == "__main__":
    sys.exit(main())
