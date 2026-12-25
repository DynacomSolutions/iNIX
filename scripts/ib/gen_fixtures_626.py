#!/usr/bin/env python3
"""4.INIX-626: fixtures for button and text field metrics beyond printable ASCII in the 13 pt system font (examples/ib-fixtures/macos626).
Run once by hand; the output is committed. ib-oracle.yml compiles them at 12.0 (row macos626), and variant metrics626 loads every compiled view
nib in AppKit and prints each control's font and intrinsic size, then the advances and pair kerns of every font found (scripts/ib/fontmetrics626.swift).

  G01..: push buttons in the system font, titles outside printable ASCII (one title per row, pinned leading and top).
  Fnn:   push buttons in one font each (meta fonts, sizes, weights, text styles and named fonts), ASCII and Latin titles.
  Tnn:   text fields in one font each, pinned leading and top, no buttons.
Every title is one of ours."""
import os, sys
from xml.sax.saxutils import quoteattr
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from gen_fixtures_618 import FX, M_HEAD, M_TAIL, wc, vc, pin

GLYPHS = [
    ["Café", "Größe", "Ångström", "Œuvre", "Łódź", "naïve", "¿Qué?", "Señor", "€100", "£5 ¥7", "© ® ™", "«Bonjour»", "“Quote”", "Don’t", "Wait…", "a–b—c",
     "ÀÉÎÕÜ", "àéîõü", "İstanbul", "Ğğ Şş"],
    ["Ελληνικά", "ΑΒΓΔΕ", "αβγδε", "Άλφα", "ώρα", "Русский", "Привет", "ЖЖЖЖ", "Ёлка", "Ћирилица", "ЯЮЭ", "щука", "Ŵŷ Ŷ", "ĳ Ĳ", "ſ", "Ćwierć", "Žluť", "Ŕŕ",
     "°±µ", "§¶·"],
    ["日本語", "中文", "한국어", "ひらがな", "カタカナ", "日本 Japan", "OK 中", "東京都", "设置", "취소", "。、", "「引用」", "漢字漢字漢字", "Ａ全角", "ｶﾀｶﾅ", "一", "囗", "가",
     "あ", "ー"],
    ["😀", "OK 👍", "é", "Å", "שלום", "مرحبا", "ไทย", "हिन्दी", "Ω≈∑", "→←↑", "★☆", "✓ Done", "Tab\tX", "  lead", "trail  ", "ﬁ", "ﬀ ﬂ", "Ǆ", "Ṁ", "ẞ"],
]
ASCII = ["OK", "Cancel", "Reload", "W", "iiiiiiiiii", "AVAVAVAVAV", "Tomorrow", "1234567890", "Fixture text 125", "x y"]
LATIN = ["Café", "Größe", "Ελληνικά", "Привет", "“Quote”", "Wait…"]
# (key, <font> attributes): meta fonts at their default and other sizes, weights, text styles and named fonts
FONTS = [("SysA", 'metaFont="system" size="9"'), ("SysB", 'metaFont="system" size="10"'), ("SysC", 'metaFont="system" size="11"'), ("SysD", 'metaFont="system" size="12"'),
         ("SysE", 'metaFont="system" size="14"'), ("SysF", 'metaFont="system" size="15"'), ("SysG", 'metaFont="system" size="17"'), ("SysH", 'metaFont="system" size="20"'),
         ("SysI", 'metaFont="system" size="24"'), ("Sys13", 'metaFont="system" size="13"'), ("Bold", 'metaFont="systemBold"'), ("Bold17", 'metaFont="systemBold" size="17"'),
         ("Small", 'metaFont="smallSystem"'), ("SmallBold", 'metaFont="smallSystemBold"'), ("Mini", 'metaFont="miniSystem"'), ("MiniBold", 'metaFont="miniSystemBold"'),
         ("Message", 'metaFont="message"'), ("Message11", 'metaFont="message" size="11"'), ("Label", 'metaFont="label"'), ("Label12", 'metaFont="label" size="12"'),
         ("ToolTip", 'metaFont="toolTip"'), ("Menu", 'metaFont="menu"'), ("MenuBar", 'metaFont="menuBar"'), ("TitleBar", 'metaFont="titleBar"'), ("Palette", 'metaFont="palette"'),
         ("Control", 'metaFont="controlContent" size="13"'), ("User", 'metaFont="user"'), ("FixedUser", 'metaFont="fixedUser"'), ("UserFixed", 'metaFont="userFixedPitch"'),
         ("Medium", 'metaFont="systemMedium" size="13"'), ("Semibold", 'metaFont="systemSemibold" size="13"'), ("Heavy", 'metaFont="systemHeavy" size="13"'),
         ("Light", 'metaFont="systemLight" size="13"'), ("Thin", 'metaFont="systemThin" size="13"'),
         ("Body", 'textStyle="body"'), ("BodyName", 'textStyle="body" name=".SFNS-Regular"'), ("Headline", 'textStyle="headline"'), ("Title1", 'textStyle="title1"'),
         ("Caption1", 'textStyle="caption1"'), ("Footnote", 'textStyle="footnote"'), ("LargeTitle", 'textStyle="largeTitle"'),
         ("Helvetica", 'size="13" name="Helvetica"'), ("HelveticaBold", 'size="13" name="Helvetica-Bold"'), ("HelveticaNeue", 'size="13" name="HelveticaNeue"'),
         ("Helvetica12", 'size="12" name="Helvetica"'), ("Menlo", 'size="13" name="Menlo-Regular"'), ("Monaco", 'size="12" name="Monaco"'), ("Courier", 'size="13" name="Courier"'),
         ("Times", 'size="13" name="Times-Roman"'), ("Georgia", 'size="13" name="Georgia"'), ("Avenir", 'size="13" name="Avenir-Book"'), ("Lucida", 'size="13" name="LucidaGrande"'),
         ("Arial", 'size="13" name="ArialMT"'), ("Verdana", 'size="13" name="Verdana"'), ("Futura", 'size="13" name="Futura-Medium"'), ("SFMono", 'size="13" name="SFMono-Regular"')]
FIELD_FONTS = ("Sys13", "SysC", "SysD", "SysE", "SysG", "SysI", "Bold", "Small", "Mini", "Message11", "Label", "Body", "Headline", "Helvetica", "Menlo", "Times", "Lucida")
FIELD_TITLES = ["Status", "Label", "Größe", "Hg", "1234567890", "Привет"]


def button(i, title, font, x, y, w=100, h=24):
    return (f'<button verticalHuggingPriority="750" translatesAutoresizingMaskIntoConstraints="NO" id="bu{i:03d}-aa-01"><rect key="frame" x="{x}" y="{y}" width="{w}" height="{h}"/>'
            f'<buttonCell key="cell" type="push" title={quoteattr(title)} bezelStyle="rounded" alignment="center" borderStyle="border" imageScaling="proportionallyDown" inset="2" id="bc{i:03d}-aa-01">'
            f'<behavior key="behavior" pushIn="YES" lightByBackground="YES" lightByGray="YES"/><font key="font" {font}/></buttonCell></button>')


def field(i, title, font, x, y, w=200, h=16):
    return (f'<textField horizontalHuggingPriority="251" verticalHuggingPriority="750" translatesAutoresizingMaskIntoConstraints="NO" id="tf{i:03d}-aa-01">'
            f'<rect key="frame" x="{x}" y="{y}" width="{w}" height="{h}"/><textFieldCell key="cell" lineBreakMode="clipping" title={quoteattr(title)} id="tc{i:03d}-aa-01">'
            f'<font key="font" {font}/><color key="textColor" name="labelColor" catalog="System" colorSpace="catalog"/>'
            f'<color key="backgroundColor" name="textBackgroundColor" catalog="System" colorSpace="catalog"/></textFieldCell></textField>')


def column(make, titles, font, prefix, step):
    sub = "".join(make(i, t, font, 20, 800 - step * (i + 1)) for i, t in enumerate(titles))
    con = "".join(pin(2 * i, f"{prefix}{i:03d}-aa-01", "leading", "vw00-aa-001", "leading", 20) + pin(2 * i + 1, f"{prefix}{i:03d}-aa-01", "top", "vw00-aa-001", "top", step * i + 6)
                  for i in range(len(titles)))
    return wc(w=800, h=800) + vc(0, 800, 800, sub, con)


if __name__ == "__main__":
    d = os.path.join(FX, "macos626"); os.makedirs(d, exist_ok=True)
    docs = {f"G{i + 1:02d}": column(button, t, 'metaFont="system"', "bu", 30) for i, t in enumerate(GLYPHS)}
    spec = dict(FONTS)
    for k, a in FONTS:
        docs["F" + k] = column(button, ASCII + LATIN, a, "bu", 46)
    for k in FIELD_FONTS:
        docs["T" + k] = column(field, FIELD_TITLES, spec[k], "tf", 46)
    for k, v in docs.items():
        open(os.path.join(d, k + ".storyboard"), "w", encoding="utf-8").write(M_HEAD.format(entry="wc00-aa-001") + v + M_TAIL)
    print(len(docs), "documents")
