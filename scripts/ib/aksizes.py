#!/usr/bin/env python3
"""Intrinsic sizes of AppKit views as ibtool 27.0 sees them (mo-hmukin): aklayout.py turns them into constraints.

natural(element) gives a Size: the width and height of the view's alignment rect, the insets of that rect in the frame, and the baselines. Every number was measured with ibtool 27.0: one probe per kind of
control, control size, font and image, pinned at one corner. None means that a view has no size of its own in that direction, "?" that the case was not measured.
"""
import functools, math, re
import xml.etree.ElementTree as ET
from fractions import Fraction
from xib2nib import need

SIZES = {None: 0, "regular": 0, "small": 1, "mini": 2, "large": 3, "extraLarge": 0}
EVEN = (0, 0, 0, 0)


def num(e, k, d=0.0): v = e.get(k); return d if v is None else float(v)


def guess(make):
    """A number that needs a measured text: "?" when it was not measured."""
    try: return make()
    except ValueError: return "?"


def plus(text, *extra):
    """The width of a control from the width of its text. Two extras: both fit the probes, so the width is known only where they agree."""
    if text == "?": return "?"
    got = {math.ceil(text + k) for k in extra}
    return got.pop() if len(got) == 1 else "?"


# ---- text --------------------------------------------------------------------------------------------------------------------------------
# height of a line, first baseline from its top, last baseline from its bottom, by the font (name, size)
_S, _B = ".AppleSystemUIFont", ".AppleSystemUIFontBold"
LINES = {(_S, 9.0): (11, 10, 2), (_S, 10.0): (13, 10, 3), (_S, 11.0): (14, 11, 3), (_S, 12.0): (15, 12, 3), (_S, 13.0): (16, 13, 3), (_S, 14.0): (17, 14, 3), (_S, 15.0): (19, 15, 4), (_S, 16.0): (19, 15, 4), (_S, 17.0): (20, 16, 4), (_S, 18.0): (21, 17, 4),
         (_S, 20.0): (24, 19, 4), (_S, 24.0): (28, 23, 5), (_S, 25.0): (29, 24, 5), (_S, 28.0): (33, 27, 6), (_S, 31.0): (37, 30, 7), (_S, 42.0): (50, 41, 9), (_B, 9.0): (11, 10, 2), (_B, 11.0): (14, 11, 3), (_B, 12.0): (15, 12, 3), (_B, 13.0): (16, 13, 3),
         (_B, 15.0): (19, 15, 4), (_B, 18.0): (21, 17, 4), (_B, 24.0): (28, 23, 5), (_S + "Demi", 13.0): (16, 13, 3), (_S + "Demi", 16.0): (19, 15, 4), (_S + "Light", 24.0): (28, 23, 5), (_S + "Thin", 28.0): (33, 27, 6), (_S + "UltraLight", 76.0): (89, 73, 16),
         ("Avenir-Book", 13.0): (18, 13, 5), ("GillSans", 13.0): (15, 12, 3)}
# named fonts at 9, 10, 11, 12, 13, 14, 15, 16, 18, 20, 24 and 36 points: height, first and last baseline of each size
for _names, _rows in {"Helvetica Helvetica-Bold Helvetica-Light": "11/9/2 12/10/2 13/10/3 14/11/3 16/13/3 17/14/3 18/15/3 19/15/4 22/18/4 24/19/5 29/23/6 43/35/8",
                      "HelveticaNeue": "11/9/2 12/10/2 12/10/2 14/11/3 15/12/3 16/13/3 17/14/3 18/15/3 21/17/4 23/19/4 28/23/5 42/34/8",
                      "HelveticaNeue-Bold HelveticaNeue-Medium": "11/9/2 12/10/2 13/11/2 15/12/3 16/13/3 17/14/3 18/15/3 19/16/3 22/18/4 24/20/4 28/23/5 43/35/8",
                      "HelveticaNeue-Light HelveticaNeue-Thin": "11/9/2 12/10/2 13/11/2 15/12/3 16/13/3 17/14/3 18/15/3 18/15/3 21/17/4 23/19/4 28/23/5 43/35/8",
                      "Times-Roman": "11/9/2 13/10/3 13/10/3 14/11/3 16/13/3 18/14/4 18/14/4 19/15/4 23/18/5 24/19/5 29/23/6 43/34/9",
                      "ArialMT": "10/8/2 11/9/2 12/10/2 14/11/3 15/12/3 16/13/3 17/14/3 17/14/3 20/16/4 22/18/4 27/22/5 41/33/8",
                      "Menlo-Regular Menlo-Bold": "10/8/2 11/9/2 13/10/3 14/11/3 15/12/3 16/13/3 18/14/4 19/15/4 21/17/4 24/19/5 28/22/6 41/33/8",
                      "LucidaGrande": "11/10/2 13/10/3 14/11/3 15/12/3 16/13/3 17/14/3 19/15/4 19/15/4 21/17/4 24/19/4 28/23/5 43/35/8",
                      "Courier": "11/9/2 12/10/2 13/10/3 14/11/3 16/13/3 17/14/3 18/14/4 19/15/4 22/18/4 24/19/5 29/23/6 43/34/9",
                      "Monaco": "11/9/2 13/10/3 14/11/3 15/12/3 16/13/3 18/14/4 19/15/4 20/16/4 23/18/5 25/20/5 30/24/6 45/36/9"}.items():
    for _n in _names.split(): LINES.update({(_n, float(z)): tuple(map(int, q.split("/"))) for z, q in zip((9, 10, 11, 12, 13, 14, 15, 16, 18, 20, 24, 36), _rows.split())})
STYLE_LINES = {"largeTitle": (31, 25, 6), "title1": (26, 21, 5), "title2": (21, 16, 4), "title3": (19, 15, 4), "headline": (16, 13, 3), "subheadline": (14, 11, 3), "body": (16, 13, 3), "callout": (15, 12, 3), "footnote": (13, 10, 3), "caption1": (13, 10, 3), "caption2": (13, 10, 3)}
LEADING = {"largeTitle": 1, "title2": 1, "title3": 1}  # the space above each line after the first one
METRIC = {"Title0": (".SFNS-Regular", 26.0), "Title1": (".SFNS-Regular", 22.0), "Body": (".SFNS-Regular", 13.0), "Headline": (".SFNS-Bold", 13.0), "Footnote": (".SFNS-Regular", 10.0), "Caption1": (".SFNS-Regular", 10.0), "titleBar": (".AppleSystemUIFaceHeadline", 13.0)}


SMALL = ET.Element("font", {"metaFont": "smallSystem"})


class Font:
    """The font of a <font> element as the nib names it, with its lines and the width of a text in it."""

    def __init__(self, e, env=None):
        import appkit
        got = []; n = appkit.Nib.__new__(appkit.Nib); n.story = getattr(env, "story", False); n.plain = lambda name, z, *a, **k: got.append((name, z, None)); n.styled = lambda usage, name, z, *a: got.append((name, z, usage)); appkit.Nib.font(n, e)
        self.name, self.size, self.usage = got[0]; self.usage = "titleBar" if e is not None and e.get("metaFont") == "titleBar" else self.usage; self.leading = LEADING.get(e.get("textStyle"), 0) if e is not None else 0; self.lines = STYLE_LINES.get(e.get("textStyle")) if e is not None and e.get("textStyle") else LINES.get((self.name, self.size))

    def width(self, text):
        from macnib import metrics, text_width
        name, size = METRIC.get(self.usage, (self.name, self.size)); key = f"{name}@{size}"
        need(key in metrics()["fonts"], f"the font {self.name} {self.size:g} was not measured")
        return text_width(text, key) if text else 0

    def ceil(self, text): return math.ceil(self.width(text)) if text else 0


def broken(font, text, room):
    """The lines of a text in a label that is room points wide: as many words in a line as fit, a hard break where the text has one."""
    out = []
    for part in text.split("\n"):
        if not part.strip(" "): out.append(part); continue
        cur = ""
        for w in part.split(" "):
            new = f"{cur} {w}" if cur else w
            if cur and font.width(new) > room: out.append(cur); cur = w
            else: cur = new
        need(not cur or font.width(cur) <= room or " " in cur or len(cur) < 2, "a word that is wider than its label is not supported yet"); out.append(cur)
    return out


def text_of(c, name="title"):
    from appkit import text_of as raw
    s = c.find(f"string[@key='{name}']")
    return raw(s) if s is not None else c.get(name) or ""


class Size:
    """w, h: the alignment rect; ins: its insets in the frame (left, top, right, bottom); first, last: the baselines from its top and its bottom; wrap(room for the frame) -> Size: for a label that breaks its lines."""

    def __init__(self, w=None, h=None, ins=EVEN, first=0, last=0, wrap=None): self.w, self.h, self.ins, self.first, self.last, self.wrap = w, h, ins, math.ceil(first), math.ceil(abs(last)), wrap  # baselines are whole points


# ---- images ------------------------------------------------------------------------------------------------------------------------------
# The images that ibtool finds by name, without the prefix NS; ~ stands for Template. width height [top bottom [left right]]: the size and the insets of the alignment rect, in an image view / in a button with
# a font of 13 points / 11 points / 9 points. One size: a bitmap, that does not follow the font.
IMAGES = {"NS" + n.replace("~", "Template"): [(*q[:2], *(q[2:4] or (0, 0)), *(q[4:6] or (0, 0))) for q in (tuple(map(int, r.split())) for r in sizes.split("/"))] for sizes, _, names in (g.partition(":") for g in """
5 5 : MenuRadio; 7 30 : TouchBarPlayhead~; 11 17 : Script~; 12 16 4 3/10 14 3 2/9 12 2 2/8 10 2 2 : GoBack~ GoForward~ GoLeft~ GoRight~ LeftFacingTriangle~ RightFacingTriangle~ TouchBarGoBack~ TouchBarGoForward~; 13 14 3 2/11
12 2 1/8 10 1 1/7 9 2 1 : TouchBarTextItalic~; 13 30 : TouchBarColorPickerFont; 14 14 : SmartBadge~; 14 14 3 2/12 12 2 1/9 10 1 1/8 9 2 1 : TouchBarTextBold~; 14 16 4 3/12 13 2 2/9 11 1 2/8 10 3 1 : TouchBarPause~; 14 16 4
3/12 13 2 2/10 12 2 2/8 10 2 2 : TouchBarPlay~; 14 17 3 5/12 14 2 3/9 12 1 3/8 10 2 2 : TouchBarTextUnderline~; 15 13 : IChatTheater~; 15 15 : Switch; 16 15 : RadioButton; 16 16 : NavEjectButton.normal StatusAvailable
StatusAvailableFlat StatusNone StatusNoneFlat StatusPartiallyAvailable StatusPartiallyAvailableFlat StatusUnavailable StatusUnavailableFlat; 16 17 4 4/13 14 3 2/12 12 2 2/9 10 2 2 : TouchBarAudioOutputVolumeOff~; 16 18 5 4/13
15 4 2/12 13 3 2/8 11 3 2 : LockLocked~; 16 20 6 5/13 16 4 3/11 14 3 3/10 12 4 2 : Bluetooth~; 16 20 7 4/14 16 4 3/12 14 4 2/9 12 4 2 : TouchBarAudioInput~; 17 15 3 3/15 13 2 2/11 11 2 1/10 10 3 1 : StopProgress~; 17 19 4
6/14 16 3 4/12 14 3 3/10 12 3 3 : TouchBarAudioOutputMute~; 17 20 7 4/13 16 4 3/11 14 4 2/9 12 4 2 : TouchBarAudioInputMute~; 17 20 7 4/14 16 5 2/12 14 4 2/10 12 4 2 : Refresh~ TouchBarRefresh~; 18 4 -2 -3/15 4 -2 -3/11 3 -3
-2/10 3 -1 -2 : MenuMixedState MenuMixedState~ Remove~ TouchBarRemove~; 18 10 : FlowView~; 18 10 0 1/16 9/12 8/10 7 1 0 : TouchBarGoDown~; 18 10 1 0/16 9 1 -1/12 8/10 7 1 0 : TouchBarGoUp~; 18 15 4 2/15 12 2 1/11 10 1 1/10 9
2 1 : TouchBarTextStrikethrough~; 18 16 3 4/15 13 2 2/12 12 2 2/10 10 2 2 : MenuCheckmark MenuOnState~; 18 16 4 3/15 13 2 2/11 11 1 2/10 10 3 1 : Add~ TouchBarAdd~; 18 16 4 3/15 13 2 2/11 11 2 1/10 10 3 1 :
TouchBarRecordStop~; 18 17 4 4/15 14 3 2/12 12 2 2/10 10 2 2 : TouchBarUser~; 18 19 6 4/15 16 5 2/13 14 4 2/11 12 4 2 : TouchBarAlarm~; 18 21 7 5/15 17 5 3/13 14 3 3/11 12 4 2 : TouchBarDelete~; 18 30 :
TouchBarColorPickerFill TouchBarColorPickerStroke; 19 15 3 3/16 12 2 1/12 11 2 1/11 9 2 1 : TouchBarSkipToEnd~ TouchBarSkipToStart~; 19 17 4 4/16 14 3 2/12 12 2 2/11 11 3 2 : IconView~ TouchBarIconView~; 19 17 4 4/16 14 3
2/14 12 2 2/10 10 2 2 : TouchBarAudioOutputVolumeLow~ TouchBarVolumeDown~; 19 19 5 5/15 15 3 3/13 13 2 3/11 11 3 2 : Action~ FollowLinkFreestanding~ InvalidDataFreestanding~ RefreshFreestanding~ RevealFreestanding~
StopProgressFreestanding~ TouchBarAddDetail~ TouchBarDownload~ TouchBarGetInfo~ TouchBarHistory~ TouchBarOpenInBrowser~ TouchBarRecordStart~; 19 20 7 4 0 2/15 17 6 2 0 2/12 14 4 2 0 1/10 12 4 2 0 1 : TouchBarRotateLeft~; 19
20 7 4 2 0/15 17 6 2 2 0/12 14 4 2 1 0/10 12 4 2 1 0 : TouchBarRotateRight~; 19 21 7 5/15 17 5 3/13 15 4 3/11 12 4 2 : TouchBarSkipAhead15Seconds~ TouchBarSkipAhead30Seconds~ TouchBarSkipBack15Seconds~
TouchBarSkipBack30Seconds~; 19 22 8 5/16 18 6 3/12 15 4 3/10 13 5 2 : Share~ TouchBarShare~; 20 16 4 3/16 14 3 2/13 12 2 2/11 10 2 2 : ToolbarMore~; 20 18 5 4/15 15 3 3/13 13 3 2/11 11 3 2 : TouchBarCommunicationAudio~; 20 18
5 4/17 15 4 2/13 13 3 2/11 11 3 2 : EnterFullScreen~ TouchBarEnterFullScreen~; 20 19 5 5/17 15 3 3/13 13 2 3/11 11 3 2 : ExitFullScreen~ TouchBarExitFullScreen~; 20 19 6 4/15 15 3 3/13 13 3 2/11 11 3 2 : TouchBarSearch~; 21
14 3 2/17 12 2 1/13 10 1 1/11 9 2 1 : ListView~ TouchBarListView~ TouchBarTextList~; 21 16 4 3/17 13 2 2/13 12 2 2/11 10 2 2 : TouchBarTextCenterAlign~ TouchBarTextJustifiedAlign~ TouchBarTextLeftAlign~
TouchBarTextRightAlign~; 21 18 5 4/17 15 4 2/15 13 3 2/13 11 3 2 : TouchBarNewMessage~; 21 18 5 4/18 15 4 2/14 13 3 2/12 11 3 2 : LockUnlocked~; 21 20 7 4/16 16 5 2/14 14 4 2/12 12 4 2 : TouchBarCompose~; 22 17 4 4/19 14 3
2/14 12 2 2/12 11 3 2 : Bookmarks~ TouchBarBookmarks~; 22 20 5 6 3 0/18 16 3 4 2 0/15 14 3 3 2 0/13 12 3 3 1 0 : TouchBarUserAdd~; 23 17 4 4/19 14 3 2/15 12 2 2/12 11 3 2 : TouchBarFolderMoveTo~ TouchBarFolder~; 23 17 4 4/19
14 3 2/16 12 2 2/12 10 2 2 : TouchBarAudioOutputVolumeMedium~; 23 21 6 6/17 17 4 4/15 15 3 4/12 12 3 3 : TouchBarTagIcon~; 24 15 : FastForward~ Rewind~; 24 15 3 3/20 12 2 1/16 11 2 1/13 9 2 1 : TouchBarFastForward~
TouchBarRewind~; 24 16 4 3/19 13 2 2/17 11 1 2/13 10 3 1 : TouchBarCommunicationVideo~; 24 16 4 3/20 13 2 2/15 12 2 2/13 10 2 2 : TouchBarMail~; 24 17 4 4/19 14 3 2/15 12 2 2/13 11 3 2 : ColumnView~ Slideshow~
TouchBarSidebar~ TouchBarSlideshow~; 24 20 6 5/20 16 4 3/15 14 3 3/13 12 4 2 : Home~; 25 14 3 2/20 12 2 1/16 10 1 1/14 9 2 1 : Path~; 25 17 4 4/20 14 3 2/16 12 2 2/13 11 3 2 : TouchBarTextBox~; 25 18 5 4 0 1/20 15 4 2 0 1/16
13 3 2 0 1/13 11 3 2 0 1 : TouchBarFolderCopyTo~; 25 19 6 4 0 2/20 15 4 2 0 2/17 13 3 2 0 2/14 11 3 2 0 1 : TouchBarNewFolder~; 26 18 5 4/22 15 3 3/19 13 3 2/14 11 3 2 : TouchBarAudioOutputVolumeHigh~ TouchBarVolumeUp~; 27 16
4 3/20 13 2 2/17 12 2 2/15 10 2 2 : QuickLook~ TouchBarQuickLook~; 27 18 4 5/22 15 3 3/18 13 2 3/15 11 3 2 : TouchBarUserGroup~; 28 15 3 3/23 12 2 1/18 11 2 1/15 9 2 1 : TouchBarPlayPause~; 30 15 3 3/25 12 2 1/20 11 2 1/17 9
2 1 : TouchBarSkipAhead~ TouchBarSkipBack~; 32 32 : Advanced ApplicationIcon Bonjour Caution ColorPanel Computer DotMac Everyone Folder FolderBurnable FolderSmart FontPanel GenericDocument Info MobileMe MultipleDocuments
Network PreferencesGeneral ToolbarCustomizeToolbarItemImage ToolbarPrintItemImage TrashEmpty TrashFull User UserAccounts UserGroup UserGuest; 128 128 : Database Descriptor~ RecentAliasBadge~""".split(";")) for n in names.split()}


def picture(c, font, env, view=False):
    """The image of a cell: (width, height, top, bottom, left, right, it is a symbol), or None when it was not measured."""
    name, cat = c.get("image"), c.get("catalog")
    if cat is None and name in IMAGES:
        row = IMAGES[name]
        if len(row) == 1: return (*row[0], False)
        at = 0 if view else {13.0: 1, 11.0: 2, 9.0: 3}.get(font.size) if "Bold" not in font.name else None
        return None if at is None else (*row[min(at, len(row) - 1)], True)
    w, h = (32, 32) if cat == "system" else (env or {}).get((cat, name), (32, 32))
    return Fraction(w), Fraction(h), 0, 0, 0, 0, False


# ---- buttons -----------------------------------------------------------------------------------------------------------------------------
BOX = {"r": ((24, 17, 7), (20, 14, 6), (16, 12, 4), (28, 19, 9))}["r"]  # height and baselines of the round controls by control size


def button_size(e, c, env=None):
    need(c is not None, "a button without a cell is not supported yet")
    z = SIZES.get(c.get("controlSize"), 0); bz, kind, title = c.get("bezelStyle") or "rounded", c.get("type"), text_of(c); border = c.get("borderStyle", "") in ("border", "borderAndBezel"); font = Font(c.find("font"), env); pos = c.get("imagePosition") or "none"
    img = c.get("image") if pos != "none" else None; scale = c.get("imageScaling")
    plain = border and bz in ("rounded", "roundedRect", "recessed") and kind not in ("check", "radio") and img is None  # its height does not depend on the font
    if c.find("attributedString") is not None or font.lines is None and not plain or c.find("symbolConfiguration") is not None: return Size("?", "?")
    line, _, low = font.lines or (0, 0, 0); base = line - low
    if kind in ("check", "radio"):
        if img is not None or border or z and pos in ("none", "above", "below") and c.get("imagePosition"): return Size("?", "?")
        least, first, last = ((16, 13, 3), (14, 11, 3), (12, 10, 3), (18, 14, 4))[z]; h = max(line, least); text = guess(lambda: font.width(text_of(c, "alternateTitle") if c.get("state") == "on" and c.get("alternateTitle") else title))
        if pos in ("above", "below"): return Size(plus(text, 0), 34, EVEN, 13, 3) if line == 16 and title else Size("?", "?")
        return Size((16, 14, 12, 18)[z] if pos in ("only", "overlaps") or not title else plus(text, 0 if c.get("imagePosition") == "none" else (22, 18, 16, 24)[z]), h, EVEN, *((first, last) if line <= least else (base, low)))
    if border and bz == "helpButton": h, a, b = ((24, 17, 8), (20, 15, 6), (16, 13, 4), (28, 19, 10))[z]; return Size(h, h, EVEN, a, b)
    if border and bz == "roundedDisclosure": h, a, b = ((24, 17, 8), (20, 15, 6), (16, 12, 4), (28, 19, 10))[z]; return Size(h, h, EVEN, a, b)
    if border and bz == "disclosure": return Size(13, 13, EVEN, 12, 2) if title else Size(13, 13, EVEN, 0, 13)
    if bz in ("helpButton", "disclosure", "roundedDisclosure") or border and bz == "inline" and title: return Size("?", 18 if bz == "inline" and img is None else "?", EVEN, 13, 5)
    if pos == "only" and img is not None: title = ""
    elif not title and img is None: title = None
    text = 0 if not title else guess(lambda: font.width(title)); pic = picture(c, font, env) if img is not None else None
    if img is not None and (pic is None or pos in ("above", "below") or c.get("inset") not in ("2", None) or not title and pos not in ("only", "overlaps")): return Size("?", "?")
    # extra width; extra height or a fixed height with its baselines; insets; space between image and title; the highest image that fits
    round_ = bz in ("rounded", "roundedRect", "recessed"); fixed = None; ins = EVEN; gap = 2; room = None
    if not border: k, more = 4, 0
    elif round_: k = (24, 20, 16, 28)[z]; fixed = BOX[z]; more = None; room = fixed[0]
    elif bz == "texturedRounded": k = (14, 12, 10, 14)[z]; fixed = ((20, 14, 6), (16, 11, 5), (13, 9, 4), (20, 14, 6))[z]; more = None; ins = (1, 1, 1, 2); room = (18, 14, 11, 18)[z]
    elif bz == "texturedSquare":
        k = (10, 8, 8, 10)[z]; h = (22, 16, {16: 17, 14: 15, 11: 13}.get(line), 22)[z]; ins = (1, 1, 1, 2); gap = 6; more = None
        if h is None or img is not None and (not title or pic[1] > 14): return Size("?", "?")
        first = Fraction(h - line + 1, 2) + base; fixed = (h, first, h - first)
    elif bz in ("shadowlessSquare", "square"): k, more, gap = 10, 6, 6
    elif bz == "smallSquare": k, more, gap, ins = 6, 4, 6, (0, 1, 0, 1)
    elif bz == "circular": k, more = 8, 8
    elif bz == "regularSquare": k, more = (24, 20, 16, 28)[z], (8, 6, 2, 12)[z]
    else: return Size("?", "?")
    if pic is None:
        if title is None: return Size(10 + k, fixed[0]) if round_ and border else Size("?", "?")
        w = plus(text, k)
        return Size(w, *(fixed[0], ins, *fixed[1:]) if fixed else (line + more, ins, base + more // 2, low + more // 2))
    iw, ih, t, b, l, r, symbol = pic; aw, ah = iw - l - r, ih - t - b
    if room is not None and ih > room and scale == "proportionallyDown": aw = aw * room / ih
    elif room is not None and scale in ("proportionallyUpOrDown", "axesIndependently"): return Size("?", "?")
    beside = title and pos in ("left", "right", "leading", "trailing"); need(text != "?" or not title, "")
    own = 0 if not border else 2 if bz == "smallSquare" else more if bz in ("shadowlessSquare", "square") else k - 4 if bz == "texturedRounded" else k  # what an image without a title adds
    if beside: w = math.ceil(text + aw + gap + k)
    elif title: w = math.ceil(max(text + k, aw + own)); need(w == math.ceil(max(text, aw) + k) or not border, "a button whose image is wider than its title was not measured")
    else: w = math.ceil(aw + own)
    if fixed: return Size(w, fixed[0], ins, *(fixed[1:] if title or symbol or not round_ else (0, 0)))
    if border and not title and bz in ("circular", "regularSquare"): return Size("?", "?")
    if not border and not title: ins = (l, t, r, b)
    h = (max(line, ah) if title else ah) + more
    if title or pos == "overlaps" and not symbol: first = Fraction(h - line, 2) + base  # the text sits in the middle
    else: first = ah + Fraction(more, 2)
    if not border and title and symbol: ins = (0, max(0, ah + t - math.floor(first)), 0, max(0, b - math.floor(h - first)))
    return Size(w, h, ins, first, h - first)


def pop_size(e, c, env=None):
    z = SIZES.get(c.get("controlSize"), 0); bz = c.get("bezelStyle") or "rounded"; bare = c.get("borderStyle", "") in ("", "bezel"); font = Font(c.find("font"), env); its = c.findall("menu/items/menuItem"); down = c.get("pullsDown") == "YES"
    if font.lines is None or c.get("image") or any(i.get("image") or i.find("attributedString") is not None for i in its): text = "?"
    else: text = guess(lambda: max((font.width(text_of(i)) for i in (its[:1] if down else its)), default=0))  # a pull-down button shows its title only
    empty = text == 0 or c.get("imagePosition") == "only"
    square = {"smallSquare": (0, 1, 0, 1), "texturedSquare": (1, 1, 1, 2)}.get(bz, EVEN)
    if empty and (bare or bz not in ("rounded", "roundedRect", "recessed", "texturedRounded", "regularSquare")): return Size("?", "?", (5, 0, 0, 0) if bare else square)
    if bare: return Size(plus(text, *((19,) if down else (9, 9.5))), 16, (5, 0, 0, 0), 13, 3) if z == 0 and font.lines == (16, 13, 3) else Size("?", "?")
    if bz in ("rounded", "roundedRect", "recessed", "texturedRounded", "regularSquare"):
        low = {16: 0, 15: 0, 14: 1, 11: 1}.get(font.lines and font.lines[0]); up = {16: 0, 15: 1, 14: 1, 11: 2}.get(font.lines and font.lines[0]); h = (24, 20, 16, 28)[z]
        if empty and not c.get("image") and c.get("arrowPosition") != "noArrow" and not any(i.get("image") for i in its): return Size((58, 50, 42, 66)[z], h)
        if c.get("arrowPosition") == "noArrow": return Size(plus(text, 24) if z == 0 else "?", h, EVEN, *((17, 7) if low == up == 0 else (0, 0)))
        return Size(plus(text, (48, 40, 32, 56)[z]), h if low is not None else "?", EVEN, (17, 15, 13, 19)[z] - (low or 0), (7, 5, 3, 9)[z] + (up or 0))
    if z == 0 and font.lines == (16, 13, 3) and c.get("arrowPosition") != "noArrow":
        if bz == "smallSquare": return Size(plus(text, *((17.5,) if down else (18, 18.5))), 20, (0, 1, 0, 1), 15, 5)
        if bz == "shadowlessSquare": return Size(plus(text, *((18.5,) if down else (19, 19.5))), 22, EVEN, 16, 6)
        if bz == "texturedSquare": return Size(plus(text, *((20.5,) if down else (21, 21.5))), 22, (1, 1, 1, 2), 16, 6)
        if bz == "inline": return Size("?", 18, EVEN, 13, 5)
    return Size("?", "?", square)


# ---- text fields -------------------------------------------------------------------------------------------------------------------------
def field_size(e, c, env=None):
    font = Font(c.find("font"), env); title = text_of(c) or text_of(c, "placeholderString"); bezel, line = c.get("borderStyle") == "bezel", c.get("borderStyle") == "border"; edit = c.get("editable") == "YES"; lines = font.lines
    rich = c.find("attributedString") is not None
    if lines is None or rich: return Size(None if edit else "?", "?", EVEN if bezel or line or c.get("drawsBackground") == "YES" else (2, 0, 2, 0))
    h, first, last = lines if title or (font.name, font.size) != (_B, 9.0) else (12, 10, 2); wrap = c.get("lineBreakMode") in (None, "wordWrapping", "charWrapping") and c.get("usesSingleLineMode") != "YES" and not edit
    parts = title.split("\n"); limit = num(e, "preferredMaxLayoutWidth"); centre = 4 if c.get("alignment") == "center" else 0
    k, more, ins, up, down = (12, 8, EVEN, 4, 4) if bezel else (8, 4, EVEN, 3, 1) if line else (4, 0, EVEN, 0, 0) if c.get("drawsBackground") == "YES" else (0, 0, (2, 0, 2, 0), 0, 0)
    if bezel: first = h - last  # a line of 9 points has its baseline between two whole points
    if e.tag == "tokenField" and bezel: k = 50 if title else 16; h, first, last = (12, 9, 3) if h == 11 else lines
    if e.tag == "secureTextField" and title and not edit: return Size("?", h + more, ins, first + up, last + down)

    def made(rows):
        text = guess(lambda: max(font.ceil(p) for p in rows))
        return Size(None if edit else "?" if text == "?" else text + k + centre, len(rows) * h + (len(rows) - 1) * font.leading + more, ins, first + up, last + down)
    if wrap and limit > 0: rows = guess(lambda: broken(font, title, limit)); return made(rows) if rows != "?" else Size("?", "?", ins, first + up, last + down)
    z = made(parts); z.wrap = (lambda room: made(broken(font, title, room - k - sum(ins[::2])))) if wrap and title else None
    return z


def search_size(e, c, env=None):
    z = SIZES.get(c.get("controlSize"), 0); font = Font(c.find("font"), env); edit = c.get("editable") == "YES"; at = {16: 0, 14: 1, 11: 2}.get(font.lines and font.lines[0]); title = text_of(c)
    if c.get("borderStyle") != "bezel" or at is None: return Size(None if edit else "?", "?")
    w = None if edit else plus(guess(lambda: font.width(title)), *((51,), (41.1, 41.5), (36.1, 36.5), (57,))[z]) if title else 94 if z == at == 0 else "?"
    return Size(w, (24, 20, 16, 28)[z], EVEN, (17, 14, 11, 19)[z], ((7, 5, 2), (6, 6, 5), (5, 5, 4), (5, 3, 0))[z][at])


def combo_size(e, c, env=None):
    z = SIZES.get(c.get("controlSize"), 0); font = Font(c.find("font"), env); edit = c.get("editable") == "YES"; title = text_of(c)
    if c.get("borderStyle") != "bezel" or c.get("buttonBordered") == "NO" or font.lines is None: return Size(None if edit else "?", "?")
    line, _, low = font.lines
    return Size(None if edit else plus(guess(lambda: font.width(title)), (42, 32, 28, 41)[z]) if title else "?", (24, 20, 16, 28)[z], EVEN, min(line - low, (13, 12, 10, 13)[z]), low)


# ---- other controls ----------------------------------------------------------------------------------------------------------------------
def slider_size(e, c, env=None):
    z = SIZES.get(c.get("controlSize"), 0); ticks = num(c, "numberOfTickMarks") > 0; f = e.find("rect[@key='frame']")
    if c.get("sliderType") == "circular": return Size("?", "?") if ticks or z > 1 else Size((24, 20)[z], (24, 20)[z], EVEN, (24, 20)[z], 0)
    h, base = (((16, 14), (18, 13), (16, 12), (20, 16)) if ticks else ((16, 14), (14, 11), (12, 10), (20, 16)))[z]; last = num(f, "height") - base  # the baseline is a fixed place in the document's frame
    return Size(h, None) if num(f, "height") > num(f, "width") else Size(None, h, EVEN, h - last, last)


def stepper_size(e, c, env=None): w, h, a, b = ((20, 26, 18, 8), (17, 22, 15, 7), (13, 20, 13, 7), (23, 30, 20, 10))[SIZES.get(c.get("controlSize"), 0)]; return Size(w, h, EVEN, a, b)


def segment_size(e, c, env=None):
    """Each segment is rounded up by itself, and a line of one point is between two segments."""
    z = SIZES.get(c.get("controlSize"), 0); font = Font(c.find("font"), env); its = c.findall("segments/segment"); wide = []; border = c.get("borderStyle") in ("border", "borderAndBezel"); need(its, "a segmented control without segments is not supported yet")
    for s in its:
        t = text_of(s, "label")
        if s.get("width"): wide.append(num(s, "width"))
        elif s.get("image"): wide.append("?")
        elif not t: wide.append(24 if z == 0 else "?")
        else: wide.append(plus(guess(lambda: font.width(t)), (20, 18, 14, 24)[z]))
    known = "?" not in wide and c.get("segmentDistribution") in (None, "fit", "fill", "fillProportionally", "fillEqually"); even = known and c.get("segmentDistribution") == "fillEqually"  # a segment with a width keeps it, the others get the greatest one
    if even: top = max(wide); need(all(s.get("width") for s in its) or top in [num(s, "width") for s in its if s.get("width")] or not any(s.get("width") for s in its), "equal segments of which only some have a width were not measured"); wide = [q if s.get("width") else top for q, s in zip(wide, its)]
    w = math.ceil(sum(wide) + len(wide) - 1) if known else "?"; h, a, b = BOX[z]
    if border: return Size(w, h, EVEN, a, b)
    return Size("?" if w == "?" else w - 4, 22, (2, 1, 2, 1), 15, 7) if z == 0 else Size("?", "?")


def level_size(e, c, env=None):
    style = c.get("levelIndicatorStyle", "rating")
    if num(c, "numberOfTickMarks") > 0: return Size("?", "?")
    if style == "rating": return Size(12 * math.ceil(num(c, "maxValue") - num(c, "minValue")) if not c.get("image") else "?", 12, EVEN, 12, 0)
    return Size(None, 12, EVEN, 12, 0) if style == "relevancy" else Size(None, 16, (0, 0, 0, 2), 16, 0)


def date_size(e, c, env=None):
    z = SIZES.get(c.get("controlSize"), 0); style = c.get("datePickerStyle", "textFieldAndStepper"); q = c.find("datePickerElements"); parts = {k for k, v in (q.attrib if q is not None else {}).items() if v == "YES"}
    if style == "clockAndCalendar": return Size(276, 148, (0, 0, 1, 0)) if parts == {"year", "month", "day", "hour", "minute"} and z == 0 else Size("?", "?")
    if Font(c.find("font"), env).lines != (16, 13, 3): return Size("?", "?")
    full = parts == {"year", "month", "day", "hour", "minute"}
    if style == "textField": return Size(143 if full and z == 0 else "?", 21 if z == 0 else "?", EVEN, 14, 7)
    w, h, ins, a = ((160, 22, (0, 4, 3, 0), 15), (158, 20, (0, 2, 2, 0), 13), (154, 21, (0, 0, 2, 0), 14), (163, 26, (0, 4, 3, 0), 19))[z]
    return Size(w if full else {("day", "month", "year"): 95, ("hour", "minute"): 80}.get(tuple(sorted(parts)), "?") if z == 0 else "?", h, ins, a, 7)


def progress_size(e, c, env=None):
    small = e.get("controlSize") in ("small", "mini"); s = 16 if small else 32; h = 12 if small else 20
    return Size(s, s, EVEN, s, 0) if e.get("style") == "spinning" else Size(None, h, EVEN, h, 0)


def image_size(e, c, env=None):
    if c is None or c.get("imageFrameStyle", "none") != "none" or c.find("*") is not None and c.find("font") is None: return Size("?", "?")
    if c.get("image") is None: return Size(0, 0)
    w, h, t, b, l, r, _ = picture(c, None, env, view=True); return Size(math.ceil(w) - l - r, math.ceil(h) - t - b, (l, t, r, b), math.ceil(h) - t - b, 0)


def switch_size(e, c, env=None):
    w, h, a, b = ((54, 24, 17, 7), (44, 20, 14, 6), (36, 16, 11, 5), ("?", "?", 0, 0))[SIZES.get(e.get("controlSize"), 0)]; return Size(w, h, EVEN, a, b)


def box_size(e, c, env=None):
    if e.get("boxType") != "separator":
        if e.get("boxType") == "custom" or e.get("titlePosition") == "noTitle": return Size()
        font = e.find("font[@key='titleFont']"); font = Font(font if font is not None else SMALL); title = text_of(e); least = 16 if e.get("boxType") == "oldStyle" else 15
        return Size(plus(guess(lambda: font.width(title)), least) if title else least, font.lines[0] if font.lines else "?")
    f = e.find("rect[@key='frame']")
    return Size(1, None, (2, 0, 2, 0)) if num(f, "height") > num(f, "width") else Size(None, 1, (0, 2, 0, 2))


# Alignment insets of a tab view by the place of its tabs (left, top, right, bottom); three numbers: by control size (regular, small, mini). A large one and one without a bezel have none.
TABINS = {"topTabsBezelBorder": (7, (6, 3, 2), 7, 10), "leftTabsBezelBorder": ((5, 3, 2), 4, 7, 10), "bottomTabsBezelBorder": (7, 4, 7, (6, 5, 2)), "rightTabsBezelBorder": (7, 4, (6, 5, 2), 10), "noTabsBezelBorder": ((4, 3, 3), 2, (4, 3, 3), 4)}


def tab_size(e, c, env=None):
    z = SIZES.get(e.get("controlSize"), 0); q = TABINS.get(e.get("type", "topTabsBezelBorder"))
    return Size(None, None, EVEN if q is None or z == 3 else tuple(v[z] if isinstance(v, tuple) else v for v in q))


def matrix_size(e, c, env=None):
    q, g = e.find("size[@key='cellSize']"), e.find("size[@key='intercellSpacing']"); cols = [len(k) for k in e.findall("cells/column")]; need(q is not None and cols, "a matrix without cells is not supported yet")
    dx, dy = (num(g, "width"), num(g, "height")) if g is not None else (0, 0); n, m = len(cols), max(cols)
    return Size(math.ceil(n * num(q, "width") + (n - 1) * dx), math.ceil(m * num(q, "height") + (m - 1) * dy))


def path_size(e, c, env=None):
    if c.find("url") is not None or c.get("pathStyle") == "navigationBar": return Size("?", "?")
    return Size("?", 19 if c.get("controlSize") in (None, "regular") else "?", (3, 2, 3, 4), 14, 5) if c.get("pathStyle") == "popUp" else Size(0, 0, EVEN, *((4, 4) if c.get("controlSize") in (None, "regular") else (3, 3)))


def unknown(e, c, env=None): return Size("?", "?")


NATURAL = {"button": button_size, "popUpButton": pop_size, "textField": field_size, "secureTextField": field_size, "searchField": search_size, "tokenField": field_size, "comboBox": combo_size, "slider": slider_size, "stepper": stepper_size, "segmentedControl": segment_size, "levelIndicator": level_size,
           "datePicker": date_size, "progressIndicator": progress_size, "imageView": image_size, "switch": switch_size, "box": box_size, "colorWell": lambda e, c, env=None: Size(48, 24), "pathControl": path_size, "tabView": tab_size, "matrix": matrix_size, "predicateEditor": unknown, "collectionView": unknown}


def natural(e, env=None):
    """The intrinsic size of an element. env: the images that the document lists, {(catalogue, name): (width, height)}, as an aklayout.Env."""
    build = NATURAL.get(e.tag)
    return build(e, e.find("*[@key='cell']"), env) if build else Size()
