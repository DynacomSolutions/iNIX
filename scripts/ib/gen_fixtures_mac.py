#!/usr/bin/env python3
"""Writes the macOS XIB fixtures of examples/ib-fixtures/mac-hmukin: python3 -I scripts/ib/gen_fixtures_mac.py [OUT_DIR]
Every view has a frame that ibtool keeps (no constraints), so each document compiles to ibtool's bytes without the layout solver."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "mac-hmukin")
HEAD = ('<?xml version="1.0" encoding="UTF-8"?>\n<document type="com.apple.InterfaceBuilder3.Cocoa.XIB" version="3.0" toolsVersion="23504" targetRuntime="MacOSX.Cocoa" propertyAccessControl="none" useAutolayout="YES" '
        'customObjectInstantitationMethod="direct">\n    <dependencies>\n        <deployment identifier="macosx"/>\n        <plugIn identifier="com.apple.InterfaceBuilder.CocoaPlugin" version="23504"/>\n'
        '        <capability name="documents saved in the Xcode 8 format" minToolsVersion="8.0"/>\n    </dependencies>\n')
OWNER = '<objects><customObject id="-2" userLabel="File\'s Owner" customClass="NSObject"></customObject><customObject id="-1" userLabel="First Responder" customClass="FirstResponder"/><customObject id="-3" userLabel="Application" customClass="NSObject"/>\n'
SYS = lambda key, name: f'<color key="{key}" name="{name}" catalog="System" colorSpace="catalog"/>'
FIELD = 'scrollable="YES" lineBreakMode="clipping" selectable="YES" editable="YES" sendsActionOnEndEditing="YES" state="on" borderStyle="bezel" drawsBackground="YES"'
MASK = '<autoresizingMask key="autoresizingMask" flexibleMaxX="YES" flexibleMinY="YES"/>'


def doc(body, top=""):
    return HEAD + OWNER + top + body + "\n</objects>\n</document>\n"


def root(items):
    return '<customView id="root"><rect key="frame" x="0.0" y="0.0" width="900" height="900"/><autoresizingMask key="autoresizingMask"/><subviews>' + "".join(
        x.replace("{i}", f"e{k:04d}") for k, x in enumerate(items)) + "</subviews></customView>"


def field(k, formatter, title=""):
    t = f' title="{title}"' if title else ""
    return (f'<textField verticalHuggingPriority="750" id="{{i}}"><rect key="frame" x="20" y="{20 + 30 * k}" width="100" height="21"/>{MASK}<textFieldCell key="cell" {FIELD}{t} id="{{i}}-c">'
            f'<font key="font" metaFont="system"/>{SYS("textColor", "controlTextColor")}{SYS("backgroundColor", "textBackgroundColor")}{formatter}</textFieldCell></textField>')


def formatted(tag, variants):
    return root([field(k, f'<{tag} key="formatter" {a} id="{{i}}-f"/>') for k, a in enumerate(variants)])


STYLES = ("short", "medium", "long", "full")
BYTES = ("", 'countStyle="file"', 'countStyle="memory"', 'countStyle="decimal"', 'countStyle="binary"', 'allowsNonnumericFormatting="NO"', 'countStyle="binary" allowsNonnumericFormatting="NO"')
CTL = lambda tag, a="", k="": f'<{tag} {a} id="{{i}}">{k}</{tag}>'
KEYS = '<declaredKeys><string>b</string><string>a</string><string>b</string></declaredKeys>'
REF = '<classReference key="objectClass" className="MyObj"/>'
POS = ((-2, 22), (12, 22), (-2, 0), (12, 0))  # where ibtool puts four 12 by 16 labels of a grid: the frames are final


def grid(attrs="", rows=("", ""), cols=("", ""), cell=""):
    c = "".join(f'<gridCell row="{{i}}-r{r}" column="{{i}}-c{k}" {cell if (r, k) == (0, 0) else ""} id="{{i}}-g{r}{k}"><textField horizontalHuggingPriority="251" verticalHuggingPriority="750" translatesAutoresizingMaskIntoConstraints="NO" id="{{i}}-t{r}{k}" key="contentView">'
                f'<rect key="frame" x="{POS[2 * r + k][0]}" y="{POS[2 * r + k][1]}" width="12" height="16"/><textFieldCell key="cell" lineBreakMode="clipping" title="L" id="{{i}}-t{r}{k}c"><font key="font" metaFont="system"/>'
                f'{SYS("textColor", "labelColor")}{SYS("backgroundColor", "textBackgroundColor")}</textFieldCell></textField></gridCell>' for r in range(2) for k in range(2))
    return (f'<gridView {attrs} translatesAutoresizingMaskIntoConstraints="NO" id="{{i}}"><rect key="frame" x="20" y="38" width="22" height="38"/><rows><gridRow {rows[0]} id="{{i}}-r0"/><gridRow {rows[1]} id="{{i}}-r1"/></rows>'
            f'<columns><gridColumn {cols[0]} id="{{i}}-c0"/><gridColumn {cols[1]} id="{{i}}-c1"/></columns><gridCells>{c}</gridCells></gridView>')


FADE = """YnBsaXN0MDDUAQIDBAUGBwpYJHZlcnNpb25ZJGFyY2hpdmVyVCR0b3BYJG9iamVjdHMSAAGGoF8QD05T
S2V5ZWRBcmNoaXZlctEICVRyb290gAGnCwwTFA0ZH1UkbnVsbNMNDg8QERJUdHlwZVYkY2xhc3NfEBJf
X0NBQ29kaW5nQ29udGVudHOAAoAGgANUZmFkZdIVDhYYWk5TLm9iamVjdHOhF4AEgAXSGhscHVokY2xh
c3NuYW1lWCRjbGFzc2VzV05TQXJyYXmiHB5YTlNPYmplY3TSGhsgIVxDQVRyYW5zaXRpb26jIiMeXENB
VHJhbnNpdGlvbltDQUFuaW1hdGlvbgAIABEAGgAkACkAMgA3AEkATABRAFMAWwBhAGgAbQB0AIkAiwCN
AI8AlACZAKQApgCoAKoArwC6AMMAywDOANcA3ADpAO0A+gAAAAAAAAIBAAAAAAAAACQAAAAAAAAAAAAA
AAAAAAEGA"""
ANIM = "<animations>" + "".join(f'<caTransition key="{k}"><mutableData key="keyedArchiveRepresentation">\n{FADE}\n</mutableData></caTransition>' for k in ("subviews", "frameOrigin")) + "</animations>"


DOCS = {
    "GridView": lambda: doc(root([grid(), grid('xPlacement="trailing" yPlacement="center" rowAlignment="none"'), grid(cols=('xPlacement="fill"', ""), rows=('yPlacement="top" rowAlignment="firstBaseline"', "")),
                                  grid(cell='xPlacement="leading" yPlacement="bottom" rowAlignment="lastBaseline"')])),
    "DateFormatters": lambda: doc(formatted("dateFormatter", [f'dateStyle="{d}" timeStyle="{t}"' for d in STYLES for t in ("short", "full")] + ['dateStyle="short"', 'timeStyle="long"'])),
    "DateRelative": lambda: doc(formatted("dateFormatter", [f'dateStyle="{d}" doesRelativeDateFormatting="YES"' for d in STYLES])),
    "ByteCountFormatters": lambda: doc(formatted("byteCountFormatter", BYTES)),
    "CustomFormatter": lambda: doc(formatted("customFormatter", ['customClass="MyFormatter" customModule="Mod" customModuleProvider="target"'])),
    "Bare": lambda: doc(root([field(0, "")])),
    "InputLocales": lambda: doc(root([field(k, f"<allowedInputSourceLocales>{''.join(f'<string>{x}</string>' for x in v)}</allowedInputSourceLocales>", "Text") for k, v in enumerate((("NSAllRomanInputSourcesLocaleIdentifier",), ("NSAllRomanInputSourcesLocaleIdentifier", "en"), ("fr", "de", "ja")))])),
    "ArrayController": lambda: doc("", "".join(x.replace("{i}", f"c{k:04d}") for k, x in enumerate([
        CTL("arrayController"), CTL("arrayController", 'objectClassName="MyObj"'), CTL("arrayController", 'objectClassName="MyObj"', REF), CTL("arrayController", "", KEYS),
        CTL("arrayController", 'editable="NO"'), CTL("arrayController", 'preservesSelection="NO"')]))),
    "ObjectController": lambda: doc("", "".join(x.replace("{i}", f"c{k:04d}") for k, x in enumerate([
        CTL("objectController"), CTL("objectController", 'objectClassName="MyObj"', REF), CTL("objectController", 'editable="NO"'), CTL("objectController", "", KEYS)]))),
    "TreeController": lambda: doc("", "".join(x.replace("{i}", f"c{k:04d}") for k, x in enumerate([
        CTL("treeController"), CTL("treeController", 'objectClassName="MyObj"', REF), CTL("treeController", 'childrenKeyPath="kids"'), CTL("treeController", 'leafKeyPath="leaf"'),
        CTL("treeController", 'countKeyPath="n"'), CTL("treeController", 'editable="NO"')]))),
    "e4-Defaults": lambda: doc("", "".join(x.replace("{i}", f"c{k:04d}") for k, x in enumerate([CTL("userDefaultsController", "", KEYS), CTL("userDefaultsController", 'representsSharedInstance="YES"', KEYS), CTL("userDefaultsController", "", "<declaredKeys/>")]))),
    "e4-Animations": lambda: doc(root(['<customView id="{i}"><rect key="frame" x="20" y="20" width="80" height="20"/>' + MASK + ANIM + '</customView>'])),
    "ViewController": lambda: doc("", CTL("viewController").replace("{i}", "c0000")),
}


def main(out=OUT):
    os.makedirs(out, exist_ok=True)
    for n, make in DOCS.items():
        with open(os.path.join(out, n + ".xib"), "w", encoding="utf-8") as f: f.write(make())
    return sorted(DOCS)


if __name__ == "__main__":
    print(len(main(*sys.argv[1:])), "documents")
