#!/usr/bin/env python3 -I
"""Swift symbol files of Xcode 26.0 (17A324) for the Linux `actool` and `xcstringstool` stand-ins (3.INIX-122).

Everything here is derived from, and tested byte for byte against, the files the `mac-vm-apple` oracle wrote (examples/symbols-oracle/oracle, actool-oracle.yml scopes
`symbols122` and `symbols122b`). What the oracle did not show raises Unsupported, so the stand-in fails instead of guessing:
assets: `--generate-swift-asset-symbol-extensions` NO and YES (4.INIX-569: YES leaves out the members that clash with UIColor/NSColor/Color/UIImage, enumerated over
1293 names in symbol_conflicts.py; Xcode 27.0 sorts each level in composed code point order; thinnable sets are written under YES only); the names of actool 25098, read from 248 assets in capitals, with numbers,
in other scripts, with marks and quotes (mo-u65lcr);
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


def _chars(s):
    """The characters of a text as Swift counts them: a letter and its marks are one."""
    out = []
    for c in s:
        if out and unicodedata.category(c)[0] == "M": out[-1] += c
        else: out.append(c)
    return out


def _words(name):
    """The words of an asset name: runs of letters or of numbers. A new word starts at a capital after a small letter or before one (HTTPServer: HTTP, Server)."""
    out, last, cs = [], None, _chars(name) + [""]
    for i, c in enumerate(cs[:-1]):
        kind = "letter" if c[0].isalpha() or not c[0].isnumeric() and (c[0].isupper() or c[0].islower()) else "number" if c[0].isnumeric() else None  # a circled letter is a letter
        if kind is None: pass
        elif kind != last or c.isupper() and (cs[i - 1].islower() or cs[i + 1].islower()): out.append(c)
        else: out[-1] += c
        last = kind
    return out


def _capitals(words): return all(c[0].isalpha() and c.isupper() or c.isdecimal() for w in words for c in _chars(w))
def _capital(w): return w[:1].upper() + w[1:]
def _quoted(name): return _lit(name).replace("'", "\\'")  # an asset name in a comment, a warning or a string of the symbol files (nl-quote, nl-esc)


def _swift_name(name, first):
    """Swift name of an asset or a namespace, None for a name without a letter or number; first: what becomes of the first word. The words `image` and `color` at the end are dropped as long as one word is left. The words of
    a name in capitals and digits are joined by _ (measured with 248 names, nl-*, mo-u65lcr, actool 25098)."""
    words = _words(name)
    while len(words) > 1 and words[-1].lower() in ("image", "color"): words.pop()
    if not words: return None
    sym = "_".join(words) if _capitals(words) else first(words[0]) + "".join(map(_capital, words[1:]))
    if sym[0] in "0123456789" or sym.lower() in UNDERSCORED: sym = "_" + sym  # 4.INIX-569, c569 y_colours / y_images: `infinity` is written `_infinity` (Xcode 26.0 and 27.0)
    return tick(sym)


def asset_symbol(name):
    """Swift name of an asset (leaf name, no namespace). Rules from probe2/images, colours, sort, keywords and names.xcassets and from the live runs of mo-u65lcr."""
    return _swift_name(name, str.lower)


def namespace_symbol(name): return _swift_name(name, _capital)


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


FRAMEWORKS = ("AppKit", "UIKit", "SwiftUI")
def frameworks(names):
    """The frameworks of the Swift file for the values of --generate-asset-symbol-framework-support: those that actool knows, all of them when there is none (fw-*)."""
    return tuple(f for f in FRAMEWORKS if f in names) or FRAMEWORKS
def _limited(text, libs):
    """The header or the last part of the file without the blocks of the other frameworks."""
    head, *blocks = re.split(r"(?m)^(?=#if canImport\()", text); out = head + "".join(b for b in blocks if not b.startswith(tuple(f"#if canImport({f})" for f in FRAMEWORKS if f not in libs)))
    return out.rstrip("\n") + text[len(text.rstrip("\n")):]

def asset_symbols_swift(resources, platform, mdt, thin=frozenset(), hide=True, libs=FRAMEWORKS):
    """resources: [(kind 'image'|'color', 'ns/leaf name')]. platform and mdt as passed to actool. Symbol extensions NO. hide: the thinnable sets have no member then, only the enums of their namespaces stay (sa-tvapp-ext)."""
    if platform not in MODERN_FROM: raise Unsupported(f"platform {platform}")
    try: major = int(mdt.split(".")[0])
    except (AttributeError, ValueError): raise Unsupported("--minimum-deployment-target is required")
    modern = major >= MODERN_FROM[platform]
    out = HEADER_MODERN if modern else _limited(HEADER_BD, libs)
    for kind, title, cls in (("color", "Color", "ColorResource"), ("image", "Image", "ImageResource")):
        ctype = ("DeveloperToolsSupport." if modern else "") + cls
        out += f"// MARK: - {title} Symbols -\n\n{AVAIL_MODERN if modern else AVAIL_BD[kind]}\nextension {ctype} {{\n\n"
        out += _body(_sorted(resources, kind), kind, ctype, thin, hide)
        out += "}\n\n"
    return out + ("" if modern else _limited(BD_TAIL, libs))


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
                s += f'{ind}/// The "{_quoted(v["path"])}" asset catalog resource namespace.\n{ind}enum {v["sym"]} {{\n\n{inner}{ind}}}\n\n'
                continue
            full, sym = v
            if not chain and sym.strip("`") in clash:  # a member of a namespace enum clashes with nothing (mo-u65lcr, g4-ios: Name/red)
                if cls != "ShapeStyle":
                    s += f'{ind}#warning("The \\"{_quoted(full)}\\" {kind} asset name resolves to a conflicting {cls} symbol \\"{sym.strip("`")}\\". Try renaming the asset.")\n\n'
                continue
            ref = f"{chain}.{sym}"
            if (kind, full) in thin:  # c569 y_thin: an optional, made from the thinnable resource
                if cls in ("Color", "ShapeStyle"): s += f'{ind}/// The "{_quoted(full)}" asset catalog {word}.\n{ind}@available(watchOS, unavailable)\n{ind}static var {sym}: {typ}? {{ .init(thinnableResource: {ref}) }}\n\n'
                else:
                    body = (_APPKIT_INIT if cls.startswith("NS") else _UIKIT_INIT).format(i=ind, ref=ref).replace(f".init(resource: {ref})", f".init(thinnableResource: {ref})")
                    s += f'{ind}/// The "{_quoted(full)}" asset catalog {word}.\n{ind}static var {sym}: {typ}? {{\n{body}{ind}}}\n\n'
            elif cls in ("Color", "ShapeStyle"): s += f'{ind}/// The "{_quoted(full)}" asset catalog {word}.\n{ind}static var {sym}: {typ} {{ .init({ref}) }}\n\n'
            else:
                body = (_APPKIT_INIT if cls.startswith("NS") else _UIKIT_INIT).format(i=ind, ref=ref)
                s += f'{ind}/// The "{_quoted(full)}" asset catalog {word}.\n{ind}static var {sym}: {typ} {{\n{body}{ind}}}\n\n'
        return s
    return render(root, "    ", "")


def _thin_res(form, res, kind, libs):
    av = EXT_AVAIL[form][res]; pre = "DeveloperToolsSupport." if form == "modern" else ""
    if kind == "color":
        appkit = "        if AppKit.NSColor(named: NSColor.Name(thinnableName), bundle: bundle) != nil {\n"
        uikit = "        if UIKit.UIColor(named: thinnableName, in: bundle, compatibleWith: nil) != nil {\n"
    else:
        appkit = "        if bundle.image(forResource: NSImage.Name(thinnableName)) != nil {\n"
        uikit = "        if UIKit.UIImage(named: thinnableName, in: bundle, compatibleWith: nil) != nil {\n"
    yes = "            self.init(name: thinnableName, bundle: bundle)\n        } else {\n            return nil\n        }\n"
    tests = [t for f, t in (("AppKit", f"if canImport(AppKit) && os(macOS)\n{appkit}{yes}"), ("UIKit", f"if canImport(UIKit) && !os(watchOS)\n{uikit}{yes}")) if f in libs]
    body = "#" + "#else".join(tests) + "#else\n        return nil\n#endif\n" if tests else "        return nil\n"
    return f"{av}\n@available(watchOS, unavailable)\nextension {pre}{res} {{\n\n    private init?(thinnableName: Swift.String, bundle: Foundation.Bundle) {{\n{body}    }}\n\n}}\n\n"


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


def asset_symbols_ext(resources, form, thin=frozenset(), libs=FRAMEWORKS):
    """The extension part of the YES file (from `// MARK: - Color Symbol Extensions -` to the end of the thinnable support)."""
    conflicts = _conflicts()
    av = EXT_AVAIL[form]
    colours, images = _tree(_sorted(resources, "color"), "color"), _tree(_sorted(resources, "image"), "image")
    ncol, nimg = any(r[0] == "color" for r in resources), any(r[0] == "image" for r in resources)
    m = lambda root, kind, cls, word: _ext_members(root, kind, cls, word, conflicts, thin)
    out = "// MARK: - Color Symbol Extensions -\n\n"
    if "AppKit" in libs: out += f"#if canImport(AppKit)\n{av['NSColor']}\n@available(macCatalyst, unavailable)\nextension AppKit.NSColor {{\n\n{m(colours, 'color', 'NSColor', 'color')}}}\n#endif\n\n"
    if "UIKit" in libs: out += f"#if canImport(UIKit)\n{av['UIColor']}\n@available(watchOS, unavailable)\nextension UIKit.UIColor {{\n\n{m(colours, 'color', 'UIColor', 'color')}}}\n#endif\n\n"
    if "SwiftUI" in libs: out += (f"#if canImport(SwiftUI)\n{av['SwiftUI']}\nextension SwiftUI.Color {{\n\n{m(colours, 'color', 'Color', 'color')}}}\n\n"
            f"{av['SwiftUI']}\nextension SwiftUI.ShapeStyle where Self == SwiftUI.Color {{\n\n{m(colours, 'color', 'ShapeStyle', 'color')}}}\n#endif\n\n")
    out += "// MARK: - Image Symbol Extensions -\n\n"
    if "AppKit" in libs: out += f"#if canImport(AppKit)\n{av['NSImage']}\n@available(macCatalyst, unavailable)\nextension AppKit.NSImage {{\n\n{m(images, 'image', 'NSImage', 'image')}}}\n#endif\n\n"
    if "UIKit" in libs: out += f"#if canImport(UIKit)\n{av['UIImage']}\n@available(watchOS, unavailable)\nextension UIKit.UIImage {{\n\n{m(images, 'image', 'UIImage', 'image')}}}\n#endif\n\n"
    out += "// MARK: - Thinnable Asset Support -\n\n" + _thin_res(form, "ColorResource", "color", libs)
    # the AppKit thinnable initialisers are written only when the catalogue holds a colour (an image) at all (c552 k_*: neither; probe2 colours and images: one each)
    if ncol and "AppKit" in libs: out += _thin_cls(form, "NSColor", "ColorResource")
    if "UIKit" in libs: out += _thin_cls(form, "UIColor", "ColorResource")
    if "SwiftUI" in libs: out += _thin_swiftui(form)
    out += _thin_res(form, "ImageResource", "image", libs)
    if nimg and "AppKit" in libs: out += _thin_cls(form, "NSImage", "ImageResource")
    if "UIKit" in libs: out += _thin_cls(form, "UIImage", "ImageResource")
    return out


def asset_symbols_swift_ext(resources, platform, mdt, thin=frozenset(), libs=FRAMEWORKS):
    """`--generate-swift-asset-symbol-extensions YES`. resources as for asset_symbols_swift, libs from frameworks()."""
    no = asset_symbols_swift(resources, platform, mdt, thin, hide=False, libs=libs); tail = _limited(BD_TAIL, libs)
    if no.endswith(tail): return no[:-len(tail)] + asset_symbols_ext(resources, "bd", thin, libs) + tail
    assert no.startswith("import Foundation\n")
    return "import Foundation\n" + "".join(f"#if canImport({f})\nimport {f}\n#endif\n" for f in libs) + no[len("import Foundation\n"):] + asset_symbols_ext(resources, "modern", thin, libs)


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
    """The part of an Objective-C asset symbol after ACColorName or ACImageName: the words of a name in capitals and digits joined by _, else each word with a capital and only the ASCII characters; it can be empty."""
    words = _words(name)
    return "_" * (len(words) > 1) + "_".join(words) if _capitals(words) else "".join(c for c in _chars("".join(map(_capital, words))) if c.isascii())


def objc_symbol(name, kind):
    """Objective-C constant name for an asset (ACColorName... / ACImageName...), None when nothing of its name is left."""
    if kind not in ("color", "image"): raise Unsupported(f"asset kind {kind!r}")
    ident = _objc_ident(name); return ("ACColorName" if kind == "color" else "ACImageName") + ident if ident else None


def _sorted_nfd(resources, kind):
    """Order used by Xcode 26.0 and 27.0 for GeneratedAssetSymbols.h and GeneratedAssetSymbols-Index.plist: that of the folders (tr-roless)."""
    return sorted((r for r in resources if r[0] == kind), key=lambda r: _leaf_order((kind, r[-1])))


def asset_symbols_objc(resources, bundle_id=None):
    """Native writer for `--generate-objc-asset-symbols`. resources: [(kind 'image'|'color'|'symbol', 'ns/leaf name')], with the name of the folder as a third member where it can be another one. A symbol set is an
    image resource, listed after the images (mo-u65lcr, actool 25098)."""
    out = OBJC_HEADER
    if bundle_id and any(k == "color" for k, *_ in resources):
        out += f'/// The resource bundle ID.\nstatic NSString * const ACBundleID AC_SWIFT_PRIVATE = @"{_lit(bundle_id)}";\n\n'
    for kind in ("color", "image"):
        seen = set()
        for _, full, *_ in _sorted_nfd(resources, kind) + (_sorted_nfd(resources, "symbol") if kind == "image" else []):
            sym = objc_symbol(full, kind); name = _quoted(full); said = f'#warning The "{name}" {kind} asset name '
            if sym is None: out += said + EMPTY + "\n\n"; continue
            if sym in seen: out += said + f'resolves to the symbol "{sym}" which already exists. Try renaming the asset.\n\n'
            elif _objc_ident(full) in map(_capital, DISALLOWED): out += said + f'resolves to a disallowed symbol "{sym}". Try renaming the asset.\n\n'
            else: out += f'/// The "{name}" asset catalog {kind} resource.\nstatic NSString * const {sym} AC_SWIFT_PRIVATE = @"{name}";\n\n'
            seen.add(sym)
    return out + "#undef AC_SWIFT_PRIVATE\n"


def asset_symbols_index(entries):
    """Native writer for `--generate-asset-symbol-index` (Apple XML plist).
    entries: [(kind 'image'|'color'|'symbol', full_name, catalog_path, relative_path)]."""
    by_kind = {"color": [], "image": [], "symbol": []}
    for kind in by_kind:
        items = [e for e in entries if e[0] == kind]
        items.sort(key=_leaf_order)
        for _, full, catalog_path, rel_path in items:
            leaf = full.rsplit("/", 1)[-1]; swift, objc = asset_symbol(leaf), objc_symbol(leaf, "color" if kind == "color" else "image")
            if swift: by_kind[kind].append({"catalogPath": catalog_path, **({"objcSymbol": objc} if objc else {}), "relativePath": rel_path, "swiftSymbol": swift})  # an asset without a Swift name is not in the list
    return plistlib.dumps({"colors": by_kind["color"], "images": by_kind["image"], "symbols": by_kind["symbol"]}, fmt=plistlib.FMT_XML)


EMPTY = "resolves to an empty symbol. Try renaming the asset."  # a name without an ASCII letter or digit in the header, without any letter or digit in Swift (mo-u65lcr, actool 25098)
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
                if sym is None:
                    node["kids"].append(("nswarn", f'The \\"{_quoted(seg)}\\" namespace {EMPTY[:-6]}namespace.')); node.setdefault("ns", {})[seg] = nxt = {"dead": True}
                elif sym in node["syms"]:
                    if i: raise Unsupported(f"duplicate nested namespace {full!r}")
                    node["kids"].append(("nswarn", f'The \\"{_quoted(seg)}\\" namespace resolves to the symbol \\"{sym}\\" which already exists. Try renaming the namespace.'))
                    node.setdefault("ns", {})[seg] = nxt = {"dead": True}
                else:
                    node["syms"].add(sym)
                    nxt = {"kids": [], "syms": set(), "path": "/".join(parts[:i + 1]), "sym": sym}
                    node.setdefault("ns", {})[seg] = nxt; node["kids"].append(("ns", nxt))
            if nxt.get("dead"): dead = True; break
            node = nxt
        if dead or not parts[-1]: continue
        sym = asset_symbol(parts[-1]); said = f'The \\"{_quoted(full)}\\" {kind} asset name '
        if sym is None: node["kids"].append(("warn", said + EMPTY)); continue
        if sym in node["syms"]: node["kids"].append(("warn", said + f'resolves to the symbol \\"{sym.strip("`")}\\" which already exists. Try renaming the asset.'))
        elif sym in DISALLOWED: node["kids"].append(("warn", said + f'resolves to a disallowed symbol \\"{sym}\\". Try renaming the asset.'))  # 4.INIX-569, c569 y_colours / y_images (Xcode 26.0 and 27.0): no member in the extensions
        else: node["kids"].append(("leaf", (full, sym)))
        node["syms"].add(sym)
    return root


def _body(items, kind, ctype, thin=frozenset(), hide=False):
    def render(node, ind):
        s = ""
        for typ, v in node["kids"]:
            if typ == "leaf" and (kind, v[0]) in thin:  # 4.INIX-569, c569 y_thin: a set that thinning can drop for one of the target devices
                if not hide: s += f'{ind}/// The "{_quoted(v[0])}" asset catalog {kind} resource.\n{ind}@available(watchOS, unavailable)\n{ind}static let {v[1]} = {ctype}(thinnableName: "{_quoted(v[0])}", bundle: resourceBundle)\n\n'
            elif typ == "leaf": s += f'{ind}/// The "{_quoted(v[0])}" asset catalog {kind} resource.\n{ind}static let {v[1]} = {ctype}(name: "{_quoted(v[0])}", bundle: resourceBundle)\n\n'
            elif typ in ("warn", "nswarn"): s += f'{ind}#warning("{v}")\n\n'
            else: s += f'{ind}/// The "{_quoted(v["path"])}" asset catalog resource namespace.\n{ind}enum {v["sym"]} {{\n\n{render(v, ind + "    ")}{ind}}}\n\n'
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
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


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
