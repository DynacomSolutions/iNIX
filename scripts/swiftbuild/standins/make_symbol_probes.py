#!/usr/bin/env python3 -I
"""Write the second round of symbol-name probe catalogues for 3.INIX-122 into examples/symbols-oracle/probe2 (python3 -I make_symbol_probes.py OUTDIR).
Every catalogue is compiled by the actool-oracle `symbols122b` scope and the symbol files that Xcode 26 writes are the oracle for scripts/swiftbuild/standins."""
import json, os, struct, sys, zlib
out = sys.argv[1]
INFO = {"author": "xcode", "version": 1}

def wj(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w", encoding="utf-8").write(json.dumps(o, indent=2, sort_keys=True, ensure_ascii=False) + "\n")

def png(path):
    raw = b"".join(b"\x00" + bytes((200, 30, 30)) * 2 for _ in range(2))
    def ch(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""))

def image(cat, name):
    d = f"{cat}/{name}.imageset"; png(f"{d}/p.png")
    wj(f"{d}/Contents.json", {"images": [{"filename": "p.png", "idiom": "universal"}], "info": INFO})

def colour(cat, name):
    wj(f"{cat}/{name}.colorset/Contents.json", {"colors": [{"color": {"color-space": "srgb", "components": {"red": "0.2", "green": "0.4", "blue": "0.8", "alpha": "1.0"}}, "idiom": "universal"}], "info": INFO})

def ns(cat, path, on=True): wj(f"{cat}/{path}/Contents.json", {"info": INFO, "properties": {"provides-namespace": on}})

def cat(name):
    c = os.path.join(out, name + ".xcassets"); wj(c + "/Contents.json", {"info": INFO}); return c

IMAGES = ["ABc", "aBC", "HTTPServer", "httpServer", "Image", "image", "IMAGE", "ImageImage", "FooImage", "foo image", "foo-Image", "fooImage", "FooIMAGE", "Foo Image Bar", "ImageFoo",
          "image2", "Image2", "Img3", "foo2bar", "foo-2bar", "a b c", "ABC Image", "123", "1", "I", "Ab Cd", "_under", "__x", "x_", "x y",
          "Foo.Bar.Baz", "iPhone", "iOSLogo", "MyURLLogo", "XMLHttp", "a1B2", "TitleCase", "Title Case", "title case", "TITLE CASE", "Mixed_UP_case", "My Photo Image", "Color",
          "FooColor", "photoimage", "photoIMAGE", "Photo_Image", "Photo Images", "Colour"]
COLOURS = ["Color", "color", "FooColor", "Foo Color", "fooColor", "FOOCOLOR", "Foo Colour", "Colour", "COLOR", "Image", "FooImage", "ColorFoo", "Color Foo", "Primary Color", "HTTPColor", "Tint Color2"]
KEYWORDS = ("associatedtype class deinit enum extension fileprivate func import init inout internal let open operator private precedencegroup protocol public rethrows static struct "
            "subscript typealias var break case catch continue default defer do else fallthrough for guard if in repeat return throw switch where while Any as await false is nil "
            "self Self super throws true try Type Protocol some any async actor get set willSet didSet convenience dynamic final indirect lazy mutating nonmutating optional "
            "override required unowned weak init2 each consume copy borrowing consuming discard package macro").split()
CONFLICT_COLOURS = ("label red blue green white black clear gray tintColor separator link systemBlue secondaryLabel accentColor primary secondary orange yellow pink purple cyan mint teal "
                    "indigo brown opaqueSeparator placeholderText systemBackground darkGray lightGray magenta controlColor windowBackgroundColor textColor selectedTextColor "
                    "quaternaryLabel tertiaryLabel").split()
CONFLICT_IMAGES = "image cgImage size scale init name add remove checkmark action actions strokedCheckmark folder info computer network user caution share home bookmarksTemplate".split()
EXOTIC = ["é", "Éa", "ñandú", "日本", "emoji😀", "ß", "Ünder", "e\u0301x", "Ê"]
SORT = ["B", "a", "Z", "z", "_u", "-d", "0", "9", "a b", "a-b", "a_b", "a.b", "aB", "ab", "Ab", "AB", "e", "f", "Under", "under", "a1", "a10", "a2", "A1"]

c = cat("images")
for n in IMAGES: image(c, n)
c = cat("colours")
for n in COLOURS: colour(c, n)
c = cat("keywords")
for n in KEYWORDS: image(c, n)
c = cat("conflict-colours")
for n in CONFLICT_COLOURS: colour(c, n)
c = cat("conflict-images")
for n in CONFLICT_IMAGES: image(c, n)
c = cat("sort")
for n in SORT: image(c, n)
for n in SORT: colour(c, n)
# namespaces: enum placement, naming, nesting, collisions
c = cat("namespaces")
ns(c, "zz"); image(c + "/zz", "aa1"); image(c + "/zz", "zleaf")
ns(c, "AA"); image(c + "/AA", "zleaf2")
ns(c, "mm"); image(c + "/mm", "m1"); ns(c, "mm/Inner"); image(c + "/mm/Inner", "b0"); colour(c + "/mm", "tone")
ns(c, "Foo-Bar"); image(c + "/Foo-Bar", "x1")
ns(c, "foo bar"); image(c + "/foo bar", "x2")
ns(c, "icons2"); image(c + "/icons2", "x3")
ns(c, "123"); image(c + "/123", "x4")
ns(c, "class"); image(c + "/class", "x5")
ns(c, "Type"); image(c + "/Type", "x6")
ns(c, "Self"); image(c + "/Self", "x7")
ns(c, "Plain"); image(c + "/Plain", "Plain"); image(c + "/Plain", "init")
image(c, "Icons2"); ns(c, "Icons2"); image(c + "/Icons2", "inside")
ns(c, "Imagey"); image(c + "/Imagey", "ImageImage")
wj(c + "/plainfolder/Contents.json", {"info": INFO}); image(c + "/plainfolder", "inplain"); ns(c, "plainfolder/nsinplain"); image(c + "/plainfolder/nsinplain", "deep")
ns(c, "dupns"); image(c + "/dupns", "same"); colour(c + "/dupns", "same")
image(c, "same"); colour(c, "same")
c = cat("mdt")
image(c, "Pic"); colour(c, "Tone")
c = cat("exotic")
for n in EXOTIC: image(c, n)
for i, n in enumerate(EXOTIC):
    image(cat(f"exotic-{i}"), n)
# strings: manual keys, so that every key gets a symbol
def unit(v, state="translated"): return {"stringUnit": {"state": state, "value": v}}
def loc(en, **o): return {"extractionState": "manual", "localizations": dict({"en": unit(en)}, **{k: unit(v) for k, v in o.items()})}
S = {}
for k in ["simple", "a.b.c", "with space", "2fast", "Mixed_Case-key", "class", "café", "UPPER", "URLString", "x", "init", "self", "Type", "a-b", "a_b", "aB", "_lead", "trail_", "-dash", "Hello World", "hello world", "HELLO",
          "ABc", "aBC", "A", "a", "日本", "emoji😀", "Foo.Bar", "foo bar baz", "123", "1a", "default", "Self", "Protocol", "associatedtype", "String", "Image", "init2", "description", "hashValue", "key", "table", "bundle",
          "Dear user, this is a long sentence used as a key.", "with \"quote\" and \\ slash", "tab\there", "multi\nline", "é", "É", "ñ", "x y", "x  y", "x--y", "x..y", "Mixed 3D", "3D", "OK", "ok", "Ok!"]:
    S[k] = loc("v " + k.replace("%", "%%"))
for k in ["%@", "Hello, %@!", "%lld items", "%d%%", "%1$@ and %2$@", "%@ has %lld %f", "%lf", "%u", "%c", "%ld", "%x", "%s", "%p", "%e", "%g", "%i", "%hd", "%qd", "%lu", "%zd", "%a", "%%", "%5.2f", "%-5d", "%.3@", "%2$@ %1$@",
          "100%", "%", "%ll", "%#x", "%+d", "%08.3f", "%1$lld of %2$lld", "%@%@", "a%@b", "%S", "%C", "%U", "%hhd", "%lli", "%jd", "%td", "%Lf", "%1$@ %1$@"]:
    S[k] = loc(k)
S["val.args.string"] = loc("%@ is %lld")
S["val.args.positional"] = loc("%2$@ before %1$lld")
S["val.args.float"] = loc("%.2f%% of %f")
S["val.args.char"] = loc("%c %C %s %S")
S["val.args.none"] = loc("100%% sure")
S["val.args.u"] = loc("%u %lu %llu %x %X %o")
S["val.args.p"] = loc("%p %@")
S["val.args.dup"] = loc("%1$@ %1$@ %2$lld")
S["val.args.mixed"] = loc("%@ %2$lld")
S["val.args.hh"] = loc("%hhd %hd %qd")
S["val.args.d"] = loc("%d %i %ld %zd")
S["val.args.long"] = loc("%e %g %a %Lf")
S["val.fr.only"] = {"extractionState": "manual", "localizations": {"fr": unit("%@ fr")}}
S["val.empty"] = {"extractionState": "manual"}
S["val.translations.differ"] = loc("%@ x", fr="%lld y")
S["val.sourcemissing"] = {"extractionState": "manual", "localizations": {"de": unit("%@ de")}}
S["plural.key"] = {"extractionState": "manual", "localizations": {"en": {"variations": {"plural": {"one": unit("%lld file"), "other": unit("%lld files")}}}}}
S["plural.noargs"] = {"extractionState": "manual", "localizations": {"en": {"variations": {"plural": {"one": unit("one file"), "other": unit("many files")}}}}}
S["plural.two"] = {"extractionState": "manual", "localizations": {"en": {"variations": {"plural": {"one": unit("%1$@ has %2$lld file"), "other": unit("%1$@ has %2$lld files")}}}}}
S["device.key"] = {"extractionState": "manual", "localizations": {"en": {"variations": {"device": {"iphone": unit("Tap"), "mac": unit("Click"), "other": unit("Select")}}}}}
S["device.args"] = {"extractionState": "manual", "localizations": {"en": {"variations": {"device": {"iphone": unit("Tap %@"), "mac": unit("Click %@"), "other": unit("Select %@")}}}}}
S["device.plural"] = {"extractionState": "manual", "localizations": {"en": {"variations": {"device": {"iphone": {"variations": {"plural": {"one": unit("%lld tap"), "other": unit("%lld taps")}}}, "other": unit("none")}}}}}
S["subst.key"] = {"extractionState": "manual", "localizations": {"en": {"stringUnit": {"state": "translated", "value": "Copy %#@files@ now"}, "substitutions": {"files": {"argNum": 1, "formatSpecifier": "lld", "variations": {"plural": {"one": unit("%arg file"), "other": unit("%arg files")}}}}}}}
S["comment.simple"] = dict(loc("c1"), comment="A comment.")
S["comment.multi"] = dict(loc("c2"), comment="Line one.\nLine two.\n\nLine four after blank.")
S["comment.star"] = dict(loc("c3"), comment="Has */ close and /* open and a `tick` and <b>html</b> & amp and “quotes”.")
S["comment.empty"] = dict(loc("c4"), comment="")
S["comment.unicode"] = dict(loc("c5"), comment="Café 日本 \U0001F600 end")
S["comment.trailing"] = dict(loc("c6"), comment="Trailing space ")
S["comment.args"] = dict(loc("%@ c7"), comment="Comment with args.")
S["comment.long"] = dict(loc("c8"), comment="L" * 200)
S["state.new"] = {"extractionState": "manual", "localizations": {"en": unit("s new", "new")}}
S["state.review"] = {"extractionState": "manual", "localizations": {"en": unit("s review", "needs_review")}}
S["state.stale"] = {"extractionState": "stale", "localizations": {"en": unit("s stale")}}
S["state.extracted"] = {"extractionState": "extracted_with_value", "localizations": {"en": unit("s extracted")}}
S["state.migrated"] = {"extractionState": "migrated", "localizations": {"en": unit("s migrated")}}
S["state.none"] = {"localizations": {"en": unit("s none")}}
S["state.notranslate"] = {"extractionState": "manual", "shouldTranslate": False, "localizations": {"en": unit("s notranslate")}}
wj(out + "/Names2.xcstrings", {"sourceLanguage": "en", "strings": S, "version": "1.0"})
# the same keys sorted differently are not needed: the order of the keys in the file is probed by the three catalogues below
O1 = {k: loc(k) for k in ["zeta", "alpha", "Beta", "gamma", "Delta", "_a", "a1", "a10", "a2", "é", "e", "f"]}
wj(out + "/Order.xcstrings", {"sourceLanguage": "en", "strings": O1, "version": "1.0"})
for t, key in [("Localizable", "k"), ("My-Table", "k"), ("lower table", "k"), ("2Table", "k"), ("Table.With.Dots", "k"), ("table_under", "k"), ("class", "k"), ("Self", "k"), ("ÉTable", "k"), ("T", "k"), ("TABLE", "k"), ("Foo Bar", "k"), ("a--b", "k"), ("InfoPlist", "CFBundleName"), ("日本", "k")]:
    wj(f"{out}/tables/{t}.xcstrings", {"sourceLanguage": "en", "strings": {key: loc("t " + t)}, "version": "1.0"})
wj(out + "/SourceFr.xcstrings", {"sourceLanguage": "fr", "strings": {"bonjour": {"extractionState": "manual", "localizations": {"fr": unit("Bonjour %@"), "en": unit("Hello %@")}}}, "version": "1.0"})
wj(out + "/DupAfterSplit.xcstrings", {"sourceLanguage": "en", "strings": {"a-b": loc("1"), "a_b": loc("2"), "a b": loc("3"), "aB": loc("4"), "AB": loc("5"), "A-B": loc("6")}, "version": "1.0"})
