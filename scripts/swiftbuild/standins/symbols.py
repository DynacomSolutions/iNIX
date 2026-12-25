#!/usr/bin/env python3 -I
"""Swift symbol files of Xcode 26.0 (17A324) for the Linux `actool` and `xcstringstool` stand-ins (3.INIX-122).

Everything here is derived from, and tested byte for byte against, the files the `mac-vm-apple` oracle wrote (examples/symbols-oracle/oracle, actool-oracle.yml scopes
`symbols122` and `symbols122b`). What the oracle did not show raises Unsupported, so the stand-in fails instead of guessing:
assets: `--generate-swift-asset-symbol-extensions` NO and YES (4.INIX-569: YES leaves out the members that clash with UIColor/NSColor/Color/UIImage, enumerated over
1293 names in symbol_conflicts.py; Xcode 27.0 sorts each level in composed code point order; thinnable sets are written under YES only);
strings: only keys with extractionState `manual`, simple names, %@ %lld %f %.Nf arguments (see string_symbols).
"""
import os, plistlib, re, unicodedata


class Unsupported(Exception):
    pass


# Swift keywords that Xcode wraps in backticks (probe2/keywords.xcassets: contextual keywords such as `open`, `get`, `some`, `async`, `package` are not wrapped).
KEYWORDS = set("""associatedtype class deinit enum extension fileprivate func import init inout internal let operator precedencegroup protocol private public rethrows static struct
subscript typealias var break case catch continue default defer do else fallthrough for guard if in repeat return throw switch where while as false is nil self super throws true try""".split())
CAPITAL_KEYWORDS = {"Self", "Type", "Protocol", "Any"}
BAD_FIRST_WORDS = {"self", "type", "protocol", "any"}  # Xcode writes `Self` or drops the key; not reproduced


UNDERSCORED = {"infinity"}  # of the 1293 candidate names (scripts/assets/symbol_candidates_569.txt) only `infinity`


def tick(sym):
    return f"`{sym}`" if sym in KEYWORDS or sym in CAPITAL_KEYWORDS else sym


def _tokens(chunk):
    return re.findall(r"[^\W\d_]+|\d+", chunk)


def _chunks(name):
    return [c for c in re.split(r"[\W_]+", name) if c]


def asset_symbol(name):
    """Swift name of an asset (leaf name, no namespace). Rules from probe2/images, colours, sort, keywords and names.xcassets."""
    if unicodedata.normalize("NFC", name) != name or '"' in name or "\\" in name: raise Unsupported(f"asset name {name!r}")
    chunks = _chunks(name)
    if not chunks: raise Unsupported(f"asset name {name!r} has no letters or digits")
    if len(chunks) > 1 and chunks[-1].lower() in ("image", "color"): chunks.pop()
    else:
        m = re.fullmatch(r"(.+?)(Image|Color)", chunks[-1]) or re.fullmatch(r"(.*[a-z0-9])(IMAGE|COLOR)", chunks[-1])
        if m: chunks[-1] = m.group(1)
        elif len(chunks[-1]) > 5 and not chunks[-1].isupper() and chunks[-1].lower().endswith(("image", "color")): raise Unsupported(f"asset name {name!r}: suffix word not verified")
    toks = [t for c in chunks for t in _tokens(c)]
    if not toks: raise Unsupported(f"asset name {name!r} has no letters or digits")
    if not any(ch.islower() for t in toks for ch in t):  # no lower case letter at all: constant style, words joined by '_' (TITLE CASE, A1)
        sym = "_".join(toks)
    else:
        first = toks[0]
        if first.isdigit(): head = "_" + first
        elif first.isupper(): raise Unsupported(f"asset name {name!r}: capitalised first word not verified")
        else:
            n = 0
            while n < len(first) and first[n].isupper(): n += 1
            if n > 1: n -= 1  # the last capital starts the next word: HTTPServer -> httpServer, ABc -> aBc
            head = first[:n].lower() + first[n:]
        sym = head + "".join(t[:1].upper() + t[1:] for t in toks[1:])
    if sym[0].isdigit(): sym = "_" + sym
    if sym in UNDERSCORED: sym = "_" + sym  # 4.INIX-569, c569 y_colours / y_images: `infinity` is written `_infinity` (Xcode 26.0 and 27.0)
    return tick(sym)


def namespace_symbol(name):
    if unicodedata.normalize("NFC", name) != name: raise Unsupported(f"namespace {name!r}")
    chunks = _chunks(name)
    if not chunks or chunks[-1].lower().endswith(("image", "color")) or name == "Any": raise Unsupported(f"namespace {name!r}")
    sym = "".join(t[:1].upper() + t[1:] for c in chunks for t in _tokens(c))
    return tick("_" + sym if sym[0].isdigit() else sym)


def _nfd(s): return unicodedata.normalize("NFD", s)


def _sorted(resources, kind):
    """The order of the symbols. Xcode 26.0: by the decomposed leaf name, a namespace where its first resource sorts (names.xcassets, probe2/sort, namespaces).
    Xcode 27.0 (4.INIX-569, examples/asset-oracle-xcode27/symbols/sym/names-*): each level by name, namespaces among the leaves, composed (NFC) code point order."""
    items = [r for r in resources if r[0] == kind]
    if os.environ.get("INIX_ACTOOL_XCODE") == "27": return sorted(items, key=lambda r: tuple(unicodedata.normalize("NFC", p) for p in r[1].split("/")))
    return sorted(items, key=_leaf_order)


def _leaf_order(r):
    """By leaf name. actool leaves the order of equal leaf names in different folders to chance: two runs of one command on one catalogue wrote two orders (mo-u65lcr, actool 25098). Here the shorter path goes first,
    as in the one capture of Xcode 26.0 (namespaces.xcassets: `same` before `dupns/same`)."""
    return _nfd(r[1].rsplit("/", 1)[-1]), r[1].count("/"), r[1]


AVAIL_MODERN = "@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)"
AVAIL_BD = {"color": "@available(iOS 11.0, macOS 10.13, tvOS 11.0, *)", "image": "@available(iOS 11.0, macOS 10.7, tvOS 11.0, *)"}
# first deployment target with the DeveloperToolsSupport resource types (below it actool writes its own ColorResource and ImageResource)
MODERN_FROM = {"iphoneos": 17, "iphonesimulator": 17, "appletvos": 17, "appletvsimulator": 17, "macosx": 14, "watchos": 10, "watchsimulator": 10, "xros": 0, "xrsimulator": 0}


def asset_symbols_swift(resources, platform, mdt, thin=frozenset()):
    """resources: [(kind 'image'|'color', 'ns/leaf name')]. platform and mdt as passed to actool. Symbol extensions NO."""
    if platform not in MODERN_FROM: raise Unsupported(f"platform {platform}")
    try: major = int(mdt.split(".")[0])
    except (AttributeError, ValueError): raise Unsupported("--minimum-deployment-target is required")
    modern = major >= MODERN_FROM[platform]
    out = HEADER_MODERN if modern else HEADER_BD
    for kind, title, cls in (("color", "Color", "ColorResource"), ("image", "Image", "ImageResource")):
        ctype = ("DeveloperToolsSupport." if modern else "") + cls
        out += f"// MARK: - {title} Symbols -\n\n{AVAIL_MODERN if modern else AVAIL_BD[kind]}\nextension {ctype} {{\n\n"
        out += _body(_sorted(resources, kind), kind, ctype, thin)
        out += "}\n\n"
    return out + ("" if modern else BD_TAIL)


# 4.INIX-569: the `--generate-swift-asset-symbol-extensions YES` file (actool's default when the option is absent). Measured on Xcode 26.0 and 27.0
# (examples/asset-oracle-xcode27/symbols/sym/*-ext, examples/symbols-oracle/oracle26-ext, examples/asset-oracle*/c569/y_*): the NO file, with AppKit, UIKit and
# SwiftUI imports in the modern form, followed by the colour and image extensions and the thinnable support. Nothing depends on the platform, only on the form.
# A member whose symbol is a static member of the extended type is replaced by a #warning (CONFLICTS); the ShapeStyle extension lists the root colours that
# do not clash with Color, without warnings and without namespaces.
EXT_AVAIL = {  # form -> extended type -> availability line
    "bd": {"NSColor": "@available(macOS 10.13, *)", "NSImage": "@available(macOS 10.7, *)", "UIColor": "@available(iOS 11.0, tvOS 11.0, *)", "UIImage": "@available(iOS 11.0, tvOS 11.0, *)",
           "SwiftUI": "@available(iOS 13.0, macOS 10.15, tvOS 13.0, watchOS 6.0, *)", "ColorResource": "@available(iOS 11.0, macOS 10.13, tvOS 11.0, *)",
           "ImageResource": "@available(iOS 11.0, macOS 10.7, tvOS 11.0, *)"},
    "modern": {"NSColor": "@available(macOS 14.0, *)", "NSImage": "@available(macOS 14.0, *)", "UIColor": "@available(iOS 17.0, tvOS 17.0, *)", "UIImage": "@available(iOS 17.0, tvOS 17.0, *)",
               "SwiftUI": AVAIL_MODERN, "ColorResource": AVAIL_MODERN, "ImageResource": AVAIL_MODERN}}
IMPORTS = "#if canImport(AppKit)\nimport AppKit\n#endif\n#if canImport(UIKit)\nimport UIKit\n#endif\n#if canImport(SwiftUI)\nimport SwiftUI\n#endif\n"
_APPKIT_INIT = "#if !targetEnvironment(macCatalyst)\n{i}    .init(resource: {ref})\n#else\n{i}    .init()\n#endif\n"
_UIKIT_INIT = "#if !os(watchOS)\n{i}    .init(resource: {ref})\n#else\n{i}    .init()\n#endif\n"


def _conflicts():
    from symbol_conflicts import CONFLICTS
    return CONFLICTS


def _ext_members(root, kind, cls, word, conflicts, thin=frozenset()):
    """The members of one extension. cls: NSColor, UIColor, Color, ShapeStyle, NSImage or UIImage."""
    typ = {"NSColor": "AppKit.NSColor", "UIColor": "UIKit.UIColor", "Color": "SwiftUI.Color", "ShapeStyle": "SwiftUI.Color", "NSImage": "AppKit.NSImage", "UIImage": "UIKit.UIImage"}[cls]
    clash = conflicts["Color" if cls == "ShapeStyle" else cls]

    def render(node, ind, chain):
        s = ""
        for typ_, v in node["kids"]:
            if typ_ == "warn": continue
            if typ_ == "nswarn":  # a clash of two namespaces is told again in every extension (namespaces-ext, Xcode 26.0 and 27.0)
                if cls != "ShapeStyle": s += f'{ind}#warning("{v}")\n\n'
                continue
            if typ_ == "ns":
                if cls == "ShapeStyle": continue
                inner = render(v, ind + "    ", chain + "." + v["sym"])
                s += f'{ind}/// The "{v["path"]}" asset catalog resource namespace.\n{ind}enum {v["sym"]} {{\n\n{inner}{ind}}}\n\n'
                continue
            full, sym = v
            if not chain and sym.strip("`") in clash:  # a member of a namespace enum clashes with nothing (mo-u65lcr, g4-ios: Name/red)
                if cls != "ShapeStyle":
                    leaf = full.rsplit("/", 1)[-1]
                    s += f'{ind}#warning("The \\"{leaf}\\" {kind} asset name resolves to a conflicting {cls} symbol \\"{sym.strip("`")}\\". Try renaming the asset.")\n\n'
                continue
            ref = f"{chain}.{sym}"
            if (kind, full) in thin:  # c569 y_thin: an optional, made from the thinnable resource
                if cls in ("Color", "ShapeStyle"): s += f'{ind}/// The "{full}" asset catalog {word}.\n{ind}@available(watchOS, unavailable)\n{ind}static var {sym}: {typ}? {{ .init(thinnableResource: {ref}) }}\n\n'
                else:
                    body = (_APPKIT_INIT if cls.startswith("NS") else _UIKIT_INIT).format(i=ind, ref=ref).replace(f".init(resource: {ref})", f".init(thinnableResource: {ref})")
                    s += f'{ind}/// The "{full}" asset catalog {word}.\n{ind}static var {sym}: {typ}? {{\n{body}{ind}}}\n\n'
            elif cls in ("Color", "ShapeStyle"): s += f'{ind}/// The "{full}" asset catalog {word}.\n{ind}static var {sym}: {typ} {{ .init({ref}) }}\n\n'
            else:
                body = (_APPKIT_INIT if cls.startswith("NS") else _UIKIT_INIT).format(i=ind, ref=ref)
                s += f'{ind}/// The "{full}" asset catalog {word}.\n{ind}static var {sym}: {typ} {{\n{body}{ind}}}\n\n'
        return s
    return render(root, "    ", "")


def _thin_res(form, res, kind):
    av = EXT_AVAIL[form][res]; pre = "DeveloperToolsSupport." if form == "modern" else ""
    if kind == "color":
        appkit = "        if AppKit.NSColor(named: NSColor.Name(thinnableName), bundle: bundle) != nil {\n"
        uikit = "        if UIKit.UIColor(named: thinnableName, in: bundle, compatibleWith: nil) != nil {\n"
    else:
        appkit = "        if bundle.image(forResource: NSImage.Name(thinnableName)) != nil {\n"
        uikit = "        if UIKit.UIImage(named: thinnableName, in: bundle, compatibleWith: nil) != nil {\n"
    yes = "            self.init(name: thinnableName, bundle: bundle)\n        } else {\n            return nil\n        }\n"
    return (f"{av}\n@available(watchOS, unavailable)\nextension {pre}{res} {{\n\n    private init?(thinnableName: Swift.String, bundle: Foundation.Bundle) {{\n"
            f"#if canImport(AppKit) && os(macOS)\n{appkit}{yes}#elseif canImport(UIKit) && !os(watchOS)\n{uikit}{yes}#else\n        return nil\n#endif\n    }}\n\n}}\n\n")


def _thin_cls(form, cls, res):
    av = EXT_AVAIL[form][cls]; pre = "DeveloperToolsSupport." if form == "modern" else ""
    ns = cls.startswith("NS")
    guard, lib = ("#if !targetEnvironment(macCatalyst)\n", "AppKit") if ns else ("#if !os(watchOS)\n", "UIKit")
    second = "@available(macCatalyst, unavailable)\n" if ns else "@available(watchOS, unavailable)\n"
    return (f"#if canImport({lib})\n{av}\n{second}extension {lib}.{cls} {{\n\n    private convenience init?(thinnableResource: {pre}{res}?) {{\n{guard}"
            f"        if let resource = thinnableResource {{\n            self.init(resource: resource)\n        }} else {{\n            return nil\n        }}\n#else\n        return nil\n#endif\n    }}\n\n}}\n#endif\n\n")


def _thin_swiftui(form):
    av = EXT_AVAIL[form]["SwiftUI"]; pre = "DeveloperToolsSupport." if form == "modern" else ""
    one = lambda ext: (f"{av}\nextension {ext} {{\n\n    private init?(thinnableResource: {pre}ColorResource?) {{\n        if let resource = thinnableResource {{\n"
                       f"            self.init(resource)\n        }} else {{\n            return nil\n        }}\n    }}\n\n}}\n")
    return "#if canImport(SwiftUI)\n" + one("SwiftUI.Color") + "\n" + one("SwiftUI.ShapeStyle where Self == SwiftUI.Color") + "#endif\n\n"


def asset_symbols_ext(resources, form, thin=frozenset()):
    """The extension part of the YES file (from `// MARK: - Color Symbol Extensions -` to the end of the thinnable support)."""
    conflicts = _conflicts()
    av = EXT_AVAIL[form]
    colours, images = _tree(_sorted(resources, "color"), "color"), _tree(_sorted(resources, "image"), "image")
    ncol, nimg = any(r[0] == "color" for r in resources), any(r[0] == "image" for r in resources)
    m = lambda root, kind, cls, word: _ext_members(root, kind, cls, word, conflicts, thin)
    out = "// MARK: - Color Symbol Extensions -\n\n"
    out += f"#if canImport(AppKit)\n{av['NSColor']}\n@available(macCatalyst, unavailable)\nextension AppKit.NSColor {{\n\n{m(colours, 'color', 'NSColor', 'color')}}}\n#endif\n\n"
    out += f"#if canImport(UIKit)\n{av['UIColor']}\n@available(watchOS, unavailable)\nextension UIKit.UIColor {{\n\n{m(colours, 'color', 'UIColor', 'color')}}}\n#endif\n\n"
    out += (f"#if canImport(SwiftUI)\n{av['SwiftUI']}\nextension SwiftUI.Color {{\n\n{m(colours, 'color', 'Color', 'color')}}}\n\n"
            f"{av['SwiftUI']}\nextension SwiftUI.ShapeStyle where Self == SwiftUI.Color {{\n\n{m(colours, 'color', 'ShapeStyle', 'color')}}}\n#endif\n\n")
    out += "// MARK: - Image Symbol Extensions -\n\n"
    out += f"#if canImport(AppKit)\n{av['NSImage']}\n@available(macCatalyst, unavailable)\nextension AppKit.NSImage {{\n\n{m(images, 'image', 'NSImage', 'image')}}}\n#endif\n\n"
    out += f"#if canImport(UIKit)\n{av['UIImage']}\n@available(watchOS, unavailable)\nextension UIKit.UIImage {{\n\n{m(images, 'image', 'UIImage', 'image')}}}\n#endif\n\n"
    out += "// MARK: - Thinnable Asset Support -\n\n" + _thin_res(form, "ColorResource", "color")
    # the AppKit thinnable initialisers are written only when the catalogue holds a colour (an image) at all (c552 k_*: neither; probe2 colours and images: one each)
    if ncol: out += _thin_cls(form, "NSColor", "ColorResource")
    out += _thin_cls(form, "UIColor", "ColorResource") + _thin_swiftui(form) + _thin_res(form, "ImageResource", "image")
    if nimg: out += _thin_cls(form, "NSImage", "ImageResource")
    out += _thin_cls(form, "UIImage", "ImageResource")
    return out


def asset_symbols_swift_ext(resources, platform, mdt, thin=frozenset()):
    """`--generate-swift-asset-symbol-extensions YES`. resources as for asset_symbols_swift."""
    no = asset_symbols_swift(resources, platform, mdt, thin)
    if no.endswith(BD_TAIL): return no[:-len(BD_TAIL)] + asset_symbols_ext(resources, "bd", thin) + BD_TAIL
    assert no.startswith("import Foundation\n")
    return "import Foundation\n" + IMPORTS + no[len("import Foundation\n"):] + asset_symbols_ext(resources, "modern", thin)


# ---- Objective-C asset symbols (.h) and asset symbol index (-Index.plist)
OBJC_HEADER = (
    "#import <Foundation/Foundation.h>\n\n"
    "#if __has_attribute(swift_private)\n"
    "#define AC_SWIFT_PRIVATE __attribute__((swift_private))\n"
    "#else\n"
    "#define AC_SWIFT_PRIVATE\n"
    "#endif\n\n"
)


def _objc_ident(name):
    """PascalCase ASCII identifier portion for Objective-C asset symbol names (ACColorName<ident> / ACImageName<ident>)."""
    if '"' in name or "\\" in name: raise Unsupported(f"asset name {name!r}")
    toks = [t[:1].upper() + t[1:] for c in _chunks(name) for t in _tokens(c)]
    ident = re.sub(r"[^A-Za-z0-9]", "", "".join(toks))
    if not ident: raise Unsupported(f"objc symbol for asset name {name!r} has no ASCII letters or digits")
    return ident


def objc_symbol(name, kind):
    """Objective-C constant name for an asset (ACColorName... / ACImageName...)."""
    if kind not in ("color", "image"): raise Unsupported(f"asset kind {kind!r}")
    prefix = "ACColorName" if kind == "color" else "ACImageName"
    return prefix + _objc_ident(name)


def _sorted_nfd(resources, kind):
    """Order used by Xcode 26.0 and 27.0 for GeneratedAssetSymbols.h and GeneratedAssetSymbols-Index.plist."""
    return sorted((r for r in resources if r[0] == kind), key=_leaf_order)


def asset_symbols_objc(resources, bundle_id=None):
    """Native writer for `--generate-objc-asset-symbols`. resources: [(kind 'image'|'color'|'symbol', 'ns/leaf name')]. A symbol set is an image resource, listed after the images (mo-u65lcr, actool 25098)."""
    out = OBJC_HEADER
    if bundle_id and any(k == "color" for k, _ in resources):
        out += f'/// The resource bundle ID.\nstatic NSString * const ACBundleID AC_SWIFT_PRIVATE = @"{_lit(bundle_id)}";\n\n'
    for kind in ("color", "image"):
        seen = set()
        for _, full in _sorted_nfd(resources, kind) + (_sorted_nfd(resources, "symbol") if kind == "image" else []):
            leaf = full.rsplit("/", 1)[-1]
            sym = objc_symbol(full, kind)
            if "/" not in full and leaf in DISALLOWED:
                out += f'#warning The "{leaf}" {kind} asset name resolves to a disallowed symbol "{sym}". Try renaming the asset.\n\n'
            elif sym in seen:
                out += f'#warning The "{full}" {kind} asset name resolves to the symbol "{sym}" which already exists. Try renaming the asset.\n\n'
            else:
                seen.add(sym)
                out += f'/// The "{full}" asset catalog {kind} resource.\nstatic NSString * const {sym} AC_SWIFT_PRIVATE = @"{_lit(full)}";\n\n'
    return out + "#undef AC_SWIFT_PRIVATE\n"


def asset_symbols_index(entries):
    """Native writer for `--generate-asset-symbol-index` (Apple XML plist).
    entries: [(kind 'image'|'color'|'symbol', full_name, catalog_path, relative_path)]."""
    by_kind = {"color": [], "image": [], "symbol": []}
    for kind in by_kind:
        items = [e for e in entries if e[0] == kind]
        items.sort(key=_leaf_order)
        for _, full, catalog_path, rel_path in items:
            leaf = full.rsplit("/", 1)[-1]
            by_kind[kind].append({
                "catalogPath": catalog_path,
                "objcSymbol": objc_symbol(leaf, "color" if kind == "color" else "image"),
                "relativePath": rel_path,
                "swiftSymbol": asset_symbol(leaf),
            })
    return plistlib.dumps({"colors": by_kind["color"], "images": by_kind["image"], "symbols": by_kind["symbol"]}, fmt=plistlib.FMT_XML)


DISALLOWED = {"all"}  # of the 1293 candidate names (scripts/assets/symbol_candidates_569.txt) only `all`


def _tree(items, kind):
    """Resources sorted by leaf name; a namespace enum sits where its first resource sorts (names.xcassets, probe2/namespaces). A resource that shares its whole name with a namespace that holds others of its kind has no
    symbol, but its place counts for the enum (Icons2.imageset beside the folder Icons2, Xcode 26.0 and 27.0, mo-u65lcr)."""
    root = {"kids": [], "syms": set()}; spaces = {full[:i] for _, full in items for i, c in enumerate(full) if c == "/"}
    for _, full in items:
        if full in spaces: full += "/"
        parts = full.split("/")
        node, dead = root, False
        for i, seg in enumerate(parts[:-1]):
            nxt = node.get("ns", {}).get(seg)
            if nxt is None:
                sym = namespace_symbol(seg)
                if sym in node["syms"]:
                    if i: raise Unsupported(f"duplicate nested namespace {full!r}")
                    node["kids"].append(("nswarn", f'The \\"{seg}\\" namespace resolves to the symbol \\"{sym}\\" which already exists. Try renaming the namespace.'))
                    node.setdefault("ns", {})[seg] = nxt = {"dead": True}
                else:
                    node["syms"].add(sym)
                    nxt = {"kids": [], "syms": set(), "path": "/".join(parts[:i + 1]), "sym": sym}
                    node.setdefault("ns", {})[seg] = nxt; node["kids"].append(("ns", nxt))
            if nxt.get("dead"): dead = True; break
            node = nxt
        if dead or not parts[-1]: continue
        leaf = parts[-1]; sym = asset_symbol(leaf)
        if sym in DISALLOWED:  # 4.INIX-569, c569 y_colours / y_images (Xcode 26.0 and 27.0): a warning in the resource block, no member in the extensions
            node["kids"].append(("warn", f'The \\"{full}\\" {kind} asset name resolves to a disallowed symbol \\"{sym}\\". Try renaming the asset.')); continue
        if sym in node["syms"]:
            node["kids"].append(("warn", f'The \\"{full}\\" {kind} asset name resolves to the symbol \\"{sym.strip("`")}\\" which already exists. Try renaming the asset.'))
        else:
            node["syms"].add(sym); node["kids"].append(("leaf", (full, sym)))
    return root


def _body(items, kind, ctype, thin=frozenset()):
    def render(node, ind):
        s = ""
        for typ, v in node["kids"]:
            if typ == "leaf" and (kind, v[0]) in thin:  # 4.INIX-569, c569 y_thin: a set that thinning can drop for one of the target devices
                s += f'{ind}/// The "{v[0]}" asset catalog {kind} resource.\n{ind}@available(watchOS, unavailable)\n{ind}static let {v[1]} = {ctype}(thinnableName: "{v[0]}", bundle: resourceBundle)\n\n'
            elif typ == "leaf": s += f'{ind}/// The "{v[0]}" asset catalog {kind} resource.\n{ind}static let {v[1]} = {ctype}(name: "{v[0]}", bundle: resourceBundle)\n\n'
            elif typ in ("warn", "nswarn"): s += f'{ind}#warning("{v}")\n\n'
            else: s += f'{ind}/// The "{v["path"]}" asset catalog resource namespace.\n{ind}enum {v["sym"]} {{\n\n{render(v, ind + "    ")}{ind}}}\n\n'
        return s
    return render(_tree(items, kind), "    ")


# ---- string catalogues (xcstringstool generate-symbols --language swift)
_SPEC = re.compile(r"%(?:(\d+)\$)?(@|lld|\.\d+f|f)|%%")


def _units(loc):
    """Every string a localization can produce: stringUnit, plural and device variations (any depth)."""
    if "substitutions" in loc: raise Unsupported("substitutions")
    if "stringUnit" in loc: yield loc["stringUnit"]["value"]
    for kind, vs in (loc.get("variations") or {}).items():
        if kind not in ("plural", "device"): raise Unsupported(f"variation {kind}")
        for v in vs.values(): yield from _units(v)


def _signature(value):
    """[(Swift type, specifier written in the default value or None)] by argument position."""
    if "%" in _SPEC.sub("", value): raise Unsupported(f"format specifier in {value!r}")
    args, seq = {}, 0
    for m in _SPEC.finditer(value):
        if m.group(0) == "%%": continue
        spec = m.group(2)
        if m.group(1): pos = int(m.group(1))
        else: seq += 1; pos = seq
        if pos in args: raise Unsupported(f"repeated argument in {value!r}")
        args[pos] = {"@": ("String", None), "lld": ("Int", "%lld")}.get(spec) or ("Float", "%" + spec)
    if sorted(args) != list(range(1, len(args) + 1)): raise Unsupported(f"argument positions in {value!r}")
    return [args[i] for i in sorted(args)]


def key_name(key):
    if not key.isascii() or key.startswith("_") or "*/" in key or "/*" in key or any(ord(c) < 32 and c not in "\t\n" for c in key): raise Unsupported(f"key {key!r}")
    toks = []
    for c in _chunks(_SPEC.sub(" ", key)):
        for t in _tokens(c): toks += [w for w in re.split(r"(?<=[a-z])(?=[A-Z])", t) if w] if t.isalpha() else [t]
    if not toks: return None  # Xcode writes no symbol for a key without a word (%@, %d%%)
    if toks[0].lower() in BAD_FIRST_WORDS: raise Unsupported(f"key {key!r}")
    for t in toks[1:]:
        if len(t) > 1 and t[1:] != t[1:].lower(): raise Unsupported(f"key {key!r}: upper case inside a later word")
    sym = (toks[0] if toks[0].isdigit() else toks[0].lower()) + "".join(t[:1].upper() + t[1:] for t in toks[1:])
    return tick("_" + sym if sym[0].isdigit() else sym)


def _lit(s):
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t").replace("\n", "\\n")


def string_symbols(table, cat):
    """Xcode 26.0 form; INIX_ACTOOL_XCODE=27 gives the Xcode 27.0 form (4.INIX-513): `nonisolated` on the two private lets and on the extension (21 of 27 oracle files differ from 26.0 by exactly that)."""
    out = _string_symbols(table, cat)
    if os.environ.get("INIX_ACTOOL_XCODE") == "27" and out:
        out = out.replace("\nprivate let resource", "\nprivate nonisolated let resource").replace("\nextension LocalizedStringResource {", "\nnonisolated extension LocalizedStringResource {")
    return out


def _string_symbols(table, cat):
    """Contents of GeneratedStringSymbols_<table>.swift ('' when no key is manual: Xcode writes an empty file then)."""
    if unicodedata.normalize("NFD", table) != table: raise Unsupported(f"table {table!r}")  # the oracle wrote the decomposed name the macOS file system gave it (ÉTable); what Xcode does with a composed name was not measured
    src = cat.get("sourceLanguage", "en")
    entries = []
    for key in sorted(cat.get("strings", {}), key=lambda k: k.encode()):
        e = cat["strings"][key]
        if e.get("extractionState") != "manual": continue
        name = key_name(key)
        if name is None: continue
        if len(key) == 1 and key.isalpha() and any(o != key and re.sub(r"[\W\d_]+", "", o) == key for o in cat["strings"]):  # 4.INIX-513: a one-letter key is dropped when a key with the same letters and specifiers around them exists (x with %x, a with %a and A); the rule is read from Names2 and Order only
            raise Unsupported(f"key {key!r}: another key has the same letters")
        locs = e.get("localizations") or {}
        loc = locs.get(src) or (locs[sorted(locs)[0]] if locs else None)
        sigs = [_signature(v) for v in _units(loc)] if loc else [[]]
        if any(s != sigs[0] for s in sigs): raise Unsupported(f"key {key!r}: variants differ in their arguments")
        entries.append((key, name, sigs[0], e.get("comment")))
    # keys whose symbol (same name and argument types) is taken by another key get no symbol at all (probe2/DupAfterSplit)
    sigs_of = lambda e: (e[1], bool(e[2]), tuple(a[0] for a in e[2]))
    count = {}
    for e in entries: count[sigs_of(e)] = count.get(sigs_of(e), 0) + 1
    entries = [e for e in entries if count[sigs_of(e)] == 1]
    if not entries: return ""
    chunks = _chunks(table)
    if not chunks: raise Unsupported(f"table {table!r}")
    default = table == "Localizable"
    ind = "    " if default else "        "
    out = (f"// \n// GeneratedStringSymbols_{table}.swift\n// Auto-Generated symbols for localized strings defined in \u201c{table}.xcstrings\u201d.\n// \n\n" + STRINGS_PRELUDE
           + "extension LocalizedStringResource {\n")
    if not default:
        ename = chunks[0] if len(chunks) == 1 else "".join(c[:1].upper() + c[1:] for c in chunks)
        ename = tick("_" + ename if ename[0].isdigit() else ename)
        out += f"    /// Namespace for strings in file \u201c{table}.xcstrings\u201d.\n    enum {ename} {{\n"
    blocks = []
    for key, name, args, comment in entries:
        b = f"{ind}/**\n"
        if comment is not None:
            lines = comment.replace("*/", "* /").replace("/*", "/ *").split("\n")
            b += f"{ind} {lines[0]}\n" + "".join(l + "\n" for l in lines[1:]) + f"{ind} \n"
        b += f"{ind} Localized string for key \u201c{key}\u201d in table \u201c{table}.xcstrings\u201d.\n{ind} */\n"
        call = f'LocalizedStringResource("{_lit(key)}"'
        if args:
            params = ", ".join(f"_ arg{i}: {a[0]}" for i, a in enumerate(args, 1))
            dv = "".join(f"\\(arg{i})" if a[1] is None else f'\\(arg{i}, specifier: "{a[1]}")' for i, a in enumerate(args, 1))
            b += f'{ind}static func {name}({params}) -> LocalizedStringResource {{\n{ind}    {call}, defaultValue: "{dv}", table: "{table}", bundle: resourceBundleDescription)\n{ind}}}\n'
        else:
            b += f'{ind}static var {name}: LocalizedStringResource {{\n{ind}    {call}, table: "{table}", bundle: resourceBundleDescription)\n{ind}}}\n'
        blocks.append(b)
    return out + "\n".join(blocks) + ("}" if default else "    }\n}")


STRINGS_PRELUDE = """import Foundation

#if SWIFT_PACKAGE
private let resourceBundle = Foundation.Bundle.module
@available(macOS 13, iOS 16, tvOS 16, watchOS 9, *)
private let resourceBundleDescription = LocalizedStringResource.BundleDescription.atURL(resourceBundle.bundleURL)
#else

private class ResourceBundleClass {}
@available(macOS 13, iOS 16, tvOS 16, watchOS 9, *)
private let resourceBundleDescription = LocalizedStringResource.BundleDescription.forClass(ResourceBundleClass.self)
#endif

@available(macOS 13, iOS 16, tvOS 16, watchOS 9, *)
"""

HEADER_MODERN = 'import Foundation\n#if canImport(DeveloperToolsSupport)\nimport DeveloperToolsSupport\n#endif\n\n#if SWIFT_PACKAGE\nprivate let resourceBundle = Foundation.Bundle.module\n#else\nprivate class ResourceBundleClass {}\nprivate let resourceBundle = Foundation.Bundle(for: ResourceBundleClass.self)\n#endif\n\n'
HEADER_BD = 'import Foundation\n#if canImport(AppKit)\nimport AppKit\n#endif\n#if canImport(UIKit)\nimport UIKit\n#endif\n#if canImport(SwiftUI)\nimport SwiftUI\n#endif\n#if canImport(DeveloperToolsSupport)\nimport DeveloperToolsSupport\n#endif\n\n#if SWIFT_PACKAGE\nprivate let resourceBundle = Foundation.Bundle.module\n#else\nprivate class ResourceBundleClass {}\nprivate let resourceBundle = Foundation.Bundle(for: ResourceBundleClass.self)\n#endif\n\n'
BD_TAIL = '// MARK: - Backwards Deployment Support -\n\n/// A color resource.\nstruct ColorResource: Swift.Hashable, Swift.Sendable {\n\n    /// An asset catalog color resource name.\n    fileprivate let name: Swift.String\n\n    /// An asset catalog color resource bundle.\n    fileprivate let bundle: Foundation.Bundle\n\n    /// Initialize a `ColorResource` with `name` and `bundle`.\n    init(name: Swift.String, bundle: Foundation.Bundle) {\n        self.name = name\n        self.bundle = bundle\n    }\n\n}\n\n/// An image resource.\nstruct ImageResource: Swift.Hashable, Swift.Sendable {\n\n    /// An asset catalog image resource name.\n    fileprivate let name: Swift.String\n\n    /// An asset catalog image resource bundle.\n    fileprivate let bundle: Foundation.Bundle\n\n    /// Initialize an `ImageResource` with `name` and `bundle`.\n    init(name: Swift.String, bundle: Foundation.Bundle) {\n        self.name = name\n        self.bundle = bundle\n    }\n\n}\n\n#if canImport(AppKit)\n@available(macOS 10.13, *)\n@available(macCatalyst, unavailable)\nextension AppKit.NSColor {\n\n    /// Initialize a `NSColor` with a color resource.\n    convenience init(resource: ColorResource) {\n        self.init(named: NSColor.Name(resource.name), bundle: resource.bundle)!\n    }\n\n}\n\nprotocol _ACResourceInitProtocol {}\nextension AppKit.NSImage: _ACResourceInitProtocol {}\n\n@available(macOS 10.7, *)\n@available(macCatalyst, unavailable)\nextension _ACResourceInitProtocol {\n\n    /// Initialize a `NSImage` with an image resource.\n    init(resource: ImageResource) {\n        self = resource.bundle.image(forResource: NSImage.Name(resource.name))! as! Self\n    }\n\n}\n#endif\n\n#if canImport(UIKit)\n@available(iOS 11.0, tvOS 11.0, *)\n@available(watchOS, unavailable)\nextension UIKit.UIColor {\n\n    /// Initialize a `UIColor` with a color resource.\n    convenience init(resource: ColorResource) {\n#if !os(watchOS)\n        self.init(named: resource.name, in: resource.bundle, compatibleWith: nil)!\n#else\n        self.init()\n#endif\n    }\n\n}\n\n@available(iOS 11.0, tvOS 11.0, *)\n@available(watchOS, unavailable)\nextension UIKit.UIImage {\n\n    /// Initialize a `UIImage` with an image resource.\n    convenience init(resource: ImageResource) {\n#if !os(watchOS)\n        self.init(named: resource.name, in: resource.bundle, compatibleWith: nil)!\n#else\n        self.init()\n#endif\n    }\n\n}\n#endif\n\n#if canImport(SwiftUI)\n@available(iOS 13.0, macOS 10.15, tvOS 13.0, watchOS 6.0, *)\nextension SwiftUI.Color {\n\n    /// Initialize a `Color` with a color resource.\n    init(_ resource: ColorResource) {\n        self.init(resource.name, bundle: resource.bundle)\n    }\n\n}\n\n@available(iOS 13.0, macOS 10.15, tvOS 13.0, watchOS 6.0, *)\nextension SwiftUI.Image {\n\n    /// Initialize an `Image` with an image resource.\n    init(_ resource: ImageResource) {\n        self.init(resource.name, bundle: resource.bundle)\n    }\n\n}\n#endif'
