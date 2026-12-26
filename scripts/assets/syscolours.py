#!/usr/bin/env python3
"""The system colours that colour sets can name, as actool stores them for older systems (mo-u65lcr). Python 3 standard library only. unicar.py calls find().

The values were read from the cars that Apple's actool 25098 wrote for a catalogue with one colour set per name, on every platform, for the five appearances (any, dark, high contrast, dark high contrast, light); make_unified_digests.py repeats that and compares. A row holds
the name without "Color" and the appearances in that order, separated by |: the colour space number, then the components. A component with two hexadecimal digits is that byte over 255, d marks a decimal kept as a double, the
other decimals are rounded to float32. An empty value repeats the first one, ^ repeats the dark one. watchOS has one appearance."""
import struct

TABLES = {
    "ios": """
darkText 6:0 1
groupTableViewBackground 4:.949 .949 .969 1|6:0 1|4:.922 .922 .941 1|6:0 1|^
label 2:0 1|2:1 1||2:1 1|^
lightText 6:1 .6
link 4:0 .478 1 1|4:.035 .518 1 1||4:.035 .518 1 1|^
opaqueSeparator 4:.776 .776 .784 1|4:.22 .22 .227 1||4:.22 .22 .227 1|^
placeholderText 1:.235 .235 .263 .298|1:.922 .922 .961 .298|1:.235 .235 .263 .698|1:.922 .922 .961 .549|^
quaternaryLabel 1:.235 .235 .263 .176|1:.922 .922 .961 .157|1:.235 .235 .263 .549|1:.922 .922 .961 .4|^
quaternarySystemFill 4:.455 .455 .502 .08|4:.463 .463 .502 .18|4:.455 .455 .502 .16|4:.463 .463 .502 .26|^
secondaryLabel 1:.235 .235 .263 .6|1:.922 .922 .961 .6|1:.235 .235 .263 .8|1:.922 .922 .961 .698|^
secondarySystemBackground 4:.949 .949 .969 1|4:.11 .11 .118 1|4:.922 .922 .941 1|4:.141 .141 .149 1|^
secondarySystemFill 4:.471 .471 .502 .16|4:.471 .471 .502 .32|4:.471 .471 .502 .24|4:.471 .471 .502 .4|^
secondarySystemGroupedBackground 6:1 1|4:.11 .11 .118 1||4:.141 .141 .149 1|^
separator 4:.235 .235 .263 .12|4:.329 .329 .345 .5||4:.329 .329 .345 .5|^
systemBackground 6:1 1|6:0 1||6:0 1|^
systemBlue 1:0 .533 1 1|1:0 .569 1 1|1:.118 .431 .957 1|1:.361 .722 1 1|^
systemBrown 1:.675 .498 .369 1|1:.718 .541 .4 1|1:.584 .427 .318 1|1:.859 .651 .475 1|^
systemCyan 1:0 .753 .91 1|1:.235 .827 .996 1|1:0 .494 .682 1|1:.427 .851 1 1|^
systemFill 4:.471 .471 .502 .2|4:.471 .471 .502 .36|4:.471 .471 .502 .28|4:.471 .471 .502 .44|^
systemGray2 4:.682 .682 .698 1|4:.388 .388 .4 1|4:.557 .557 .576 1|4:.486 .486 .502 1|^
systemGray3 4:.78 .78 .8 1|4:.282 .282 .29 1|4:.682 .682 .698 1|4:.329 .329 .337 1|^
systemGray4 4:.82 .82 .839 1|4:.227 .227 .235 1|4:.737 .737 .753 1|4:.267 .267 .275 1|^
systemGray5 4:.898 .898 .918 1|4:.173 .173 .18 1|4:.847 .847 .863 1|4:.212 .212 .22 1|^
systemGray6 4:.949 .949 .969 1|4:.11 .11 .118 1|4:.922 .922 .941 1|4:.141 .141 .149 1|^
systemGray 1:.557 .557 .576 1||1:.424 .424 .439 1|1:.682 .682 .698 1
systemGreen 1:.204 .78 .349 1|1:.188 .82 .345 1|1:0 .537 .196 1|1:.29 .851 .408 1|^
systemGroupedBackground 4:.949 .949 .969 1|6:0 1|4:.922 .922 .941 1|6:0 1|^
systemIndigo 1:.38 .333 .961 1|1:.42 .365 1 1|1:.337 .29 .871 1|1:.655 .667 1 1|^
systemMint 1:0 .784 .702 1|1:0 .855 .765 1|1:0 .522 .459 1|1:.329 .875 .796 1|^
systemOrange 1:1 .553 .157 1|1:1 .573 .188 1|1:.773 .325 0 1|1:1 .627 .337 1|^
systemPink 1:1 .176 .333 1|1:1 .216 .373 1|1:.906 .071 .302 1|1:1 .541 .769 1|^
systemPurple 1:.796 .188 .878 1|1:.859 .204 .949 1|1:.69 .184 .761 1|1:.918 .553 1 1|^
systemRed 1:1 .22 .235 1|1:1 .259 .271 1|1:.914 .082 .176 1|1:1 .38 .396 1|^
systemTeal 1:0 .765 .816 1|1:0 .824 .878 1|1:0 .506 .596 1|1:.231 .867 .925 1|^
systemYellow 1:1 .8 0 1|1:1 .839 0 1|1:.631 .416 0 1|1:.996 .875 .263 1|^
tertiaryLabel 1:.235 .235 .263 .298|1:.922 .922 .961 .298|1:.235 .235 .263 .698|1:.922 .922 .961 .549|^
tertiarySystemBackground 6:1 1|4:.173 .173 .18 1||4:.212 .212 .22 1|^
tertiarySystemFill 4:.463 .463 .502 .12|4:.463 .463 .502 .24|4:.463 .463 .502 .2|4:.463 .463 .502 .32|^
tertiarySystemGroupedBackground 4:.949 .949 .969 1|4:.173 .173 .18 1|4:.922 .922 .941 1|4:.212 .212 .22 1|^
tint 1:0 .533 1 1|1:0 .569 1 1|1:.118 .431 .957 1|1:.361 .722 1 1|^
""",
    "mac": """
label 1:0 0 0 1|1:1 1 1 1||1:1 1 1 1
quaternaryLabel 1:3c 3c 43 d.18|1:eb eb f5 d.16||1:eb eb f5 d.16
secondaryLabel 1:3c 3c 43 99|1:eb eb f5 99||1:eb eb f5 99
systemBlue 1:0 7a 1 1|1:0a 84 1 1||1:0a 84 1 1
systemBrown 1:a2 84 5e 1|1:ac 8e 68 1||1:ac 8e 68 1
systemCyan 1:32 ad e6 1|1:64 d2 1 1||1:64 d2 1 1
systemGray 1:8e 8e 93 1
systemGreen 1:34 c7 59 1|1:30 d1 58 1||1:30 d1 58 1
systemIndigo 1:58 56 d6 1|1:5e 5c e6 1||1:5e 5c e6 1
systemMint 1:0 c7 be 1|1:63 e6 e2 1||1:63 e6 e2 1
systemOrange 1:1 95 0 1|1:1 9f 0a 1||1:1 9f 0a 1
systemPink 1:1 2d 55 1|1:1 37 5f 1||1:1 37 5f 1
systemPurple 1:af 52 de 1|1:bf 5a f2 1||1:bf 5a f2 1
systemRed 1:1 3b 30 1|1:1 45 3a 1||1:1 45 3a 1
systemTeal 1:30 b0 c7 1|1:40 c8 e0 1||1:40 c8 e0 1
systemYellow 1:1 cc 0 1|1:1 d6 0a 1||1:1 d6 0a 1
tertiaryLabel 1:3c 3c 43 d.3|1:eb eb f5 d.3||1:eb eb f5 d.3
""",
    "tv": """
placeholderText 2:0 .4|2:1 .298|2:0 .6|2:1 .749|^
quaternaryLabel 2:0 .2|2:1 .2|2:0 .498|2:1 .549|^
secondaryLabel 2:0 .6|2:1 .498|2:0 .8|2:1 .847|^
tertiaryLabel 2:0 .4|2:1 .298|2:0 .6|2:1 .749|^
tint 6:1 1
""",
    "watch": """
label 1:1 1 1 1
quaternaryLabel 1:eb eb f5 d.16
secondaryLabel 1:ae b4 bf 1
systemBlue 1:20 94 fa 1
systemBrown 1:ac 8e 68 1
systemCyan 1:5a c8 fa 1
systemGray 1:9b a0 aa 1
systemGreen 1:04 de 71 1
systemIndigo 1:78 7a 1 1
systemMint 1:66 d4 cf 1
systemOrange 1:1 95 0 1
systemPink 1:fa 11 4f 1
systemPurple 1:bf 5a f2 1
systemRed 1:1 3b 30 1
systemTeal 1:6a c4 dc 1
systemYellow 1:1 e6 20 1
tertiaryLabel 1:eb eb f5 d.3
""",
    "vision": """
label 6:0 1|6:1 1||6:1 1|^
placeholderText 4:.235 .235 .263 .3|4:.922 .922 .961 .3|4:.235 .235 .263 .7|4:.922 .922 .961 .55|^
quaternaryLabel 4:.235 .235 .263 .18|4:.922 .922 .961 .16|4:.235 .235 .263 .55|4:.922 .922 .961 .4|^
secondaryLabel 4:.235 .235 .263 .6|4:.922 .922 .961 .6|4:.235 .235 .263 .8|4:.922 .922 .961 .7|^
separator 4:.235 .235 .263 .29|4:.329 .329 .345 .6|4:.235 .235 .263 .37|4:.329 .329 .345 .68|^
systemBlue 4:0 .478 1 1|4:.039 .518 1 1|4:0 .251 .867 1|4:.251 .612 1 1|^
systemBrown 4:.635 .518 .369 1|4:.675 .557 .408 1|4:.498 .396 .271 1|4:.71 .58 .412 1|^
systemCyan 1:32 ad e6 1|1:64 d2 1 1||1:64 d2 1 1
systemGray 4:.557 .557 .576 1||4:.424 .424 .439 1|4:.682 .682 .698 1
systemGreen 4:.204 .78 .349 1|4:.188 .82 .345 1|4:.141 .541 .239 1|4:.188 .859 .357 1|^
systemIndigo 4:.345 .337 .839 1|4:.369 .361 .902 1|4:.212 .204 .639 1|4:.49 .478 1 1|^
systemMint 1:0 c7 be 1|1:63 e6 e2 1||1:63 e6 e2 1
systemOrange 4:1 .584 0 1|4:1 .624 .039 1|4:.788 .204 0 1|4:1 .702 .251 1|^
systemPink 4:1 .176 .333 1|4:1 .216 .373 1|4:.827 .059 .271 1|4:1 .392 .51 1|^
systemPurple 4:.686 .322 .871 1|4:.749 .353 .949 1|4:.537 .267 .671 1|4:.855 .561 1 1|^
systemRed 4:1 .231 .188 1|4:1 .271 .227 1|4:.843 0 .082 1|4:1 .412 .38 1|^
systemTeal 4:.188 .69 .78 1|4:.251 .784 .878 1|4:0 .51 .6 1|4:.365 .902 1 1|^
systemYellow 4:1 .8 0 1|4:1 .839 .039 1|4:.698 .314 0 1|4:1 .831 .149 1|^
tertiaryLabel 4:.235 .235 .263 .3|4:.922 .922 .961 .3|4:.235 .235 .263 .7|4:.922 .922 .961 .55|^
tint 4:0 .478 1 1|4:.039 .518 1 1|4:0 .251 .867 1|4:.251 .612 1 1|^
""",
}
MISSING = {  # names actool was asked for and does not know: it stores FALLBACK and gives a warning
    "": """alternateSelectedControlText alternatingContentBackground alternatingEvenContentBackground alternatingOddContentBackground black clear controlAccent controlBackground control controlText currentControlTint
disabledControlText findHighlight grid header headerText highlight keyboardFocusIndicator quinaryLabel quinarySystemFill scrollViewTexturedBackground scrubberTexturedBackground selectedContentBackground selectedControl
selectedControlText selectedMenuItemText selectedTextBackground selectedText shadow tableBackground tableCellGroupedBackground textBackground text textInsertionPoint underPageBackground
unemphasizedSelectedContentBackground unemphasizedSelectedTextBackground unemphasizedSelectedText viewFlipsideBackground white windowBackground window windowFrame windowFrameText""",
    "mac": """darkText groupTableViewBackground lightText link opaqueSeparator placeholderText quaternarySystemFill secondarySystemBackground secondarySystemFill secondarySystemGroupedBackground separator systemBackground systemFill
systemGray2 systemGray3 systemGray4 systemGray5 systemGray6 systemGroupedBackground tertiarySystemBackground tertiarySystemFill tertiarySystemGroupedBackground tint""",
    "tv": """darkText groupTableViewBackground lightText quaternarySystemFill secondarySystemBackground secondarySystemFill secondarySystemGroupedBackground systemBackground systemFill systemGray2 systemGray3 systemGray4 systemGray5
systemGray6 systemGroupedBackground tertiarySystemBackground tertiarySystemFill tertiarySystemGroupedBackground""",
    "watch": """darkText groupTableViewBackground lightText link opaqueSeparator placeholderText quaternarySystemFill secondarySystemBackground secondarySystemFill secondarySystemGroupedBackground separator systemBackground systemFill
systemGray2 systemGray3 systemGray4 systemGray5 systemGray6 systemGroupedBackground tertiarySystemBackground tertiarySystemFill tertiarySystemGroupedBackground tint""",
    "xros": "systemCyan systemMint",  # known by the platform word "universal" only
}
FALLBACK = (1, (0.567, 0.464, 1.0, 1.0))
UNIVERSAL = set("""label quaternaryLabel secondaryLabel systemBlue systemBrown systemCyan systemGray systemGreen systemIndigo systemMint systemOrange systemPink systemPurple systemRed systemTeal systemYellow
tertiaryLabel""".split())  # the names that every platform has: a reference to one fits every catalogue, whatever its platform word is
TITLES = {"ios": "iOS", "osx": "macOS", "tvos": "tvOS", "watchos": "watchOS", "universal": "Universal", "xros": "xros"}  # the platform word of a colour reference in the warnings
OWN = {"ios": ("ios", "iOS"), "mac": ("osx", "macOS"), "tv": ("tvos", "tvOS"), "watch": ("watchos", "watchOS"), "vision": (None, "visionOS")}  # platform -> (its own word, its name)
INHERITS = {"tv": "ios", "vision": "ios"}  # these tables hold the rows that differ from the iOS ones
APPEARANCES = {0: 0, 1: 1, 2: 2, 3: 3, 4: 4}, {0: 0, 1: 1, 3: 2, 6: 3, 8: 4}  # appearance values of the car -> column, for macOS in the second table

def component(t):
    if len(t) == 2 and t[0] != ".": return int(t, 16) / 255
    return float(t[1:]) if t[0] == "d" else struct.unpack("<f", struct.pack("<f", float(t)))[0]

def rows(platform):
    out = dict(rows(INHERITS[platform])) if platform in INHERITS else {}
    for line in TABLES[platform].strip().splitlines(): name, _, row = line.partition(" "); out[name] = row
    for name in missing(platform): out.pop(name, None)
    return out

def missing(platform): return set(MISSING[""].split()) | set(MISSING.get(platform, "").split())

def find(platform, word, reference, appearance, warn=None):
    """(colour space, components) of the colour `reference` ("systemRedColor") that a reference with the platform word `word` names in a catalogue for `platform`, or None for a name that was not measured.
    warn(text) gets the warnings of actool."""
    name = reference[:-5] if reference.endswith("Color") else None; own, title = OWN[platform]
    if word not in TITLES or name is None: return None
    table = "ios" if platform == "mac" and word == "ios" and name not in rows("mac") else platform  # a macOS catalogue knows the iOS names under the word ios
    row = rows(table).get(name)
    if platform == "vision" and word == "xros" and name in MISSING["xros"].split(): row = None
    if row is None and name not in missing(table) | (set(MISSING["xros"].split()) if platform == "vision" and word == "xros" else set()): return None
    if warn and word != own and name not in UNIVERSAL: warn(f"references a system color named {reference} for platform {TITLES[word]}, but the catalog is building for {title}. The color may appear differently at runtime.")
    if row is None:
        if warn: warn(f"Unable to find {TITLES[word]} system color named: {reference}, older systems will not see the expected value")
        return FALLBACK
    cells = row.split("|"); at = APPEARANCES[platform == "mac"][appearance]; cell = cells[at] if at < len(cells) else ""
    if cell == "^": cell = cells[1]
    space, _, comps = (cell or cells[0]).partition(":"); return int(space), tuple(component(t) for t in comps.split())

def self_test():
    f = lambda v: struct.unpack("<f", struct.pack("<f", v))[0]
    assert find("ios", "ios", "systemBlueColor", 0) == (1, (0.0, f(.533), 1.0, 1.0)) == find("tv", "tvos", "systemBlueColor", 0)  # the blue of the captures of Xcode 26.0 and 27.0
    assert find("mac", "osx", "systemRedColor", 0) == (1, (1.0, 59 / 255, 48 / 255, 1.0)) == find("mac", "osx", "systemRedColor", 8) and find("mac", "osx", "systemRedColor", 6) == (1, (1.0, 69 / 255, 58 / 255, 1.0))
    got = []; assert find("mac", "osx", "textColor", 0, got.append) == FALLBACK and len(got) == 1 and find("ios", "universal", "labelColor", 0, got.append) and len(got) == 1 and find("ios", "ios", "noSuchColor", 0) is None and find("watch", "watchos", "tertiaryLabelColor", 0)[1][3] == .3
    print("syscolours ok")

if __name__ == "__main__": self_test()
