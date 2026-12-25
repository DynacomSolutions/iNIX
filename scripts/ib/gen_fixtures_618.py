#!/usr/bin/env python3
"""4.INIX-618: write the WatchKit and macOS application scene fixtures (examples/ib-fixtures/{watch618,macos618}). Run once by hand; the output is committed.
watch618: each document is compiled and linked alone by ib-oracle.yml (variant watch618), since every WatchKit storyboard links to Interface.plist.
macos618: application scenes, show segues and buttons laid out by constraints; every title is one of ours."""
import os, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__)); FX = os.path.join(HERE, "../../examples/ib-fixtures")
W_HEAD = '''<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<document type="com.apple.InterfaceBuilder.WatchKit.Storyboard" version="3.0" toolsVersion="9531" systemVersion="15C50" targetRuntime="watchKit" propertyAccessControl="none" useAutolayout="YES" useTraitCollections="YES" initialViewController="{entry}">
    <dependencies>
        <plugIn identifier="com.apple.InterfaceBuilder.IBCocoaTouchPlugin" version="9529"/>
        <plugIn identifier="com.apple.InterfaceBuilder.IBWatchKitPlugin" version="9515"/>
    </dependencies>
    <scenes>
'''
W_TAIL = "    </scenes>\n</document>\n"


def scene(i, body):
    return f'        <scene sceneID="sc{i:02d}-aa-001">\n            <objects>\n{body}            </objects>\n        </scene>\n'


def page(i, ident, nxt=None, items="", conn="", cls="InterfaceController", tag="controller"):
    """A controller; `ident` None leaves the identifier out, nxt names the next page's index."""
    a = f' identifier="{ident}"' if ident is not None else ""
    c = conn + (f'<segue destination="cc{nxt:02d}-aa-001" kind="relationship" relationship="nextPage" id="sg{i:02d}-aa-001"/>' if nxt is not None else "")
    return scene(i, f'                <{tag}{a} id="cc{i:02d}-aa-001" customClass="{cls}" customModule="WatchExt">\n'
                 + (f'                    <items>\n                        {items}\n                    </items>\n' if items else "")
                 + (f'                    <connections>\n                        {c}\n                    </connections>\n' if c else "") + f'                </{tag}>\n')


IMG = '<imageView width="1" height="1" alignment="left" id="im{i:02d}-aa-001"/>'
OUT = '<outlet property="interfaceImage" destination="im{i:02d}-aa-001" id="ou{i:02d}-aa-001"/>'


def chain(idents, items=True):
    n = len(idents)
    return "".join(page(i, x, i + 1 if i + 1 < n else None, IMG.format(i=i) if items else "", OUT.format(i=i) if items else "") for i, x in enumerate(idents))


def watch():
    d = os.path.join(FX, "watch618"); os.makedirs(d, exist_ok=True)
    docs = {"Five": chain(list("12345"))}
    # identifier order: sizes 1 to 16, short and long, mixed case, digits, underscores, a space, and a key over 96 characters
    sets = {"Id01": ["a"], "Id02": ["a", "b"], "Id03": ["one", "two", "three"], "Id04": ["main", "detail", "settings", "about"], "Id06": ["1", "2", "3", "4", "5", "6"],
            "Id07": ["red", "green", "blue", "cyan", "magenta", "yellow", "black"], "Id08": [f"page{i}" for i in range(8)], "Id09": ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel", "India"],
            "Id12": [f"Screen_{i}" for i in range(12)], "Id13": [f"s{i}" for i in range(13)], "Id16": [str(100 + i * 7) for i in range(16)], "Id20": [f"x{i * 13}" for i in range(20)], "Id32": [f"key{i}" for i in range(32)],
            "IdSpace": ["first page", "second page"], "IdLong": ["k" * 97, "k" * 96 + "z", "short"]}
    for k, v in sets.items(): docs[k] = chain(v)
    docs["NoId"] = chain([None, None])
    docs["FirstNoId"] = chain([None, "two", "three"])
    docs["NoItems"] = chain(["a", "b"], False)
    docs["Empty"] = page(0, None)
    docs["Hosting"] = scene(0, '                <hostingController id="cc00-aa-001" customClass="HostingController" customModule="WatchExt"/>\n')
    docs["HostingProvider"] = scene(0, '                <hostingController id="cc00-aa-001" customClass="HostingController" customModuleProvider="target"/>\n')
    docs["HostingNoClass"] = scene(0, '                <hostingController id="cc00-aa-001"/>\n')
    docs["Provider"] = scene(0, '                <controller id="cc00-aa-001" customClass="InterfaceController" customModuleProvider="target"/>\n')
    docs["NoModule"] = scene(0, '                <controller id="cc00-aa-001" customClass="InterfaceController"/>\n')
    docs["NoClass"] = scene(0, '                <controller id="cc00-aa-001"/>\n')
    docs["ImgFit"] = page(0, "a", None, '<imageView alignment="left" contentMode="scaleAspectFit" id="im00-aa-001"/>')
    docs["ImgHalf"] = page(0, "a", None, '<imageView width="0.5" height="0.25" alignment="right" verticalAlignment="bottom" id="im00-aa-001"/>')
    docs["Img60"] = page(0, "a", None, '<imageView width="60" height="40" alignment="center" id="im00-aa-001"/>')
    docs["ImgNoOutlet"] = page(0, "a", None, IMG.format(i=0))
    docs["ImgTwo"] = page(0, "a", None, IMG.format(i=0) + '<imageView width="1" height="1" alignment="left" id="im01-aa-001"/>', OUT.format(i=0))
    docs["Label"] = page(0, "a", None, '<label alignment="left" text="Hello" id="la00-aa-001"/>')
    docs["Button"] = page(0, "a", None, '<button width="1" alignment="left" title="Go" id="bu00-aa-001"><connections><action selector="tap" destination="cc00-aa-001" id="ac00-aa-001"/></connections></button>')
    docs["Group"] = page(0, "a", None, '<group width="1" alignment="left" id="gr00-aa-001"><items>' + '<imageView width="1" height="1" alignment="left" id="im00-aa-001"/>' + '</items></group>')
    docs["Notify"] = (scene(0, '                <controller id="cc00-aa-001" customClass="InterfaceController" customModule="WatchExt"/>\n')
                      + scene(1, '                <notificationController id="cc01-aa-001">\n                    <items>\n                        <label alignment="left" text="Alert Label" id="la01-aa-001"/>\n                    </items>\n'
                              '                    <notificationCategory key="notificationCategory" identifier="myCategory" id="nc01-aa-001"/>\n                    <connections>\n                        <outlet property="notificationAlertLabel" destination="la01-aa-001" id="ou01-aa-001"/>\n'
                              '                    </connections>\n                </notificationController>\n'))
    for k, v in docs.items():
        open(os.path.join(d, k + ".storyboard"), "w", encoding="utf-8").write(W_HEAD.format(entry="cc00-aa-001") + v + W_TAIL)


M_HEAD = '''<?xml version="1.0" encoding="UTF-8"?>
<document type="com.apple.InterfaceBuilder3.Cocoa.Storyboard.XIB" version="3.0" toolsVersion="23727" targetRuntime="MacOSX.Cocoa" propertyAccessControl="none" useAutolayout="YES" initialViewController="{entry}">
    <dependencies>
        <deployment identifier="macosx"/>
        <plugIn identifier="com.apple.InterfaceBuilder.CocoaPlugin" version="23727"/>
        <capability name="documents saved in the Xcode 8 format" minToolsVersion="8.0"/>
    </dependencies>
    <scenes>
'''
M_TAIL = W_TAIL


def item(i, title, extra="", mask='<modifierMask key="keyEquivalentModifierMask"/>', body=""):
    return f'<menuItem title="{title}" {extra}id="mi{i:03d}-aa-01">{mask}{body}</menuItem>'


def app(items, delegate=True, title="Main Menu", conn=None):
    """Application scene. items: inner XML of the main menu."""
    c = conn if conn is not None else '<connections><outlet property="delegate" destination="de00-aa-001" id="ou90-aa-001"/></connections>' if delegate else ""
    return (f'        <scene sceneID="sc90-aa-001">\n            <objects>\n                <application id="ap00-aa-001" sceneMemberID="viewController">\n'
            f'                    <menu key="mainMenu" title="{title}" systemMenu="main" id="me00-aa-001"><items>{items}</items></menu>\n{c}\n                </application>\n'
            + ('                <customObject id="de00-aa-001" customClass="AppDelegate" customModule="IBFixtures" customModuleProvider="target"/>\n' if delegate else "")
            + '                <customObject id="fr90-aa-001" userLabel="First Responder" customClass="NSResponder" sceneMemberID="firstResponder"/>\n            </objects>\n        </scene>\n')


def wc(entry_vc="vc00-aa-001", w=480, h=270, title="Window", vis=""):
    return (f'        <scene sceneID="sc91-aa-001">\n            <objects>\n                <windowController id="wc00-aa-001" sceneMemberID="viewController">\n'
            f'                    <window key="window" title="{title}" allowsToolTipsWhenApplicationIsInactive="NO" autorecalculatesKeyViewLoop="NO" releasedWhenClosed="NO" {vis}animationBehavior="default" id="wi00-aa-001">\n'
            '                        <windowStyleMask key="styleMask" titled="YES" closable="YES" miniaturizable="YES" resizable="YES"/>\n'
            f'                        <rect key="contentRect" x="196" y="240" width="{w}" height="{h}"/>\n                        <rect key="screenRect" x="0.0" y="0.0" width="1680" height="1027"/>\n'
            '                    </window>\n'
            f'                    <connections>\n                        <segue destination="{entry_vc}" kind="relationship" relationship="window.shadowedContentViewController" id="sg91-aa-001"/>\n                    </connections>\n'
            '                </windowController>\n                <customObject id="fr91-aa-001" userLabel="First Responder" customClass="NSResponder" sceneMemberID="firstResponder"/>\n            </objects>\n        </scene>\n')


def vc(i=0, w=480, h=270, sub="", cons="", cid=None):
    cid = cid or f"vc{i:02d}-aa-001"
    s = f'<subviews>{sub}</subviews>' if sub else ""
    k = f'<constraints>{cons}</constraints>' if cons else ""
    return (f'        <scene sceneID="sc{i:02d}-aa-001">\n            <objects>\n                <viewController id="{cid}" sceneMemberID="viewController">\n'
            f'                    <view key="view" id="vw{i:02d}-aa-001">\n                        <rect key="frame" x="0.0" y="0.0" width="{w}" height="{h}"/>\n                        <autoresizingMask key="autoresizingMask"/>\n{s}{k}\n                    </view>\n'
            f'                </viewController>\n                <customObject id="fr{i:02d}-aa-001" userLabel="First Responder" customClass="NSResponder" sceneMemberID="firstResponder"/>\n            </objects>\n        </scene>\n')


def button(i, title, x=20, y=20, w=100, h=32, seg=""):
    return (f'<button verticalHuggingPriority="750" translatesAutoresizingMaskIntoConstraints="NO" id="bu{i:03d}-aa-01"><rect key="frame" x="{x}" y="{y}" width="{w}" height="{h}"/>'
            f'<buttonCell key="cell" type="push" title="{title}" bezelStyle="rounded" alignment="center" borderStyle="border" imageScaling="proportionallyDown" inset="2" id="bc{i:03d}-aa-01">'
            f'<behavior key="behavior" pushIn="YES" lightByBackground="YES" lightByGray="YES"/><font key="font" metaFont="system"/></buttonCell>{seg}</button>')


def pin(i, a, attr, b, attr2, c=0, rel=None):
    r = f' relation="{rel}"' if rel else ""
    return f'<constraint firstItem="{a}" firstAttribute="{attr}"{r} secondItem="{b}" secondAttribute="{attr2}" constant="{c}" id="co{i:03d}-aa-01"/>'


TITLES = ["OK", "Cancel", "Reload", "SwiftUI", "Heavy GIFs", "Clear Cache", "a", "i", "W", "WWWWWWWWWW", "iiiiiiiiii", "AVAVAVAVAV", "Tomorrow", "Today", "1234567890", "To", "fi", "Ty", "Fixture text 125", "x y"]


def macos():
    d = os.path.join(FX, "macos618"); os.makedirs(d, exist_ok=True)
    file_menu = item(1, "File", body='<menu key="submenu" title="File" id="me01-aa-001"><items>' + item(2, "New", 'keyEquivalent="n" ', mask='', body='<connections><action selector="newDocument:" target="fr90-aa-001" id="ac02-aa-001"/></connections>') + '<menuItem isSeparatorItem="YES" id="mi003-aa-01"/>'
                     + item(4, "Close", 'keyEquivalent="w" ', mask='', body='<connections><action selector="performClose:" target="fr90-aa-001" id="ac04-aa-001"/></connections>') + '</items></menu>')
    docs = {"AppBare": app(file_menu, False) + wc() + vc(),
            "AppDelegate": app(file_menu) + wc() + vc(),
            "AppOnly": app(file_menu),
            "AppVisible": app(file_menu) + wc(vis='visibleAtLaunch="NO" ') + vc(),
            "AppVisibleYes": app(file_menu) + wc(vis='visibleAtLaunch="YES" ') + vc()}
    # show segues: from a button, two destinations, the destination is otherwise unreachable
    b1 = button(1, "Next", 20, 233, 58, 24, '<connections><segue destination="vc01-aa-001" kind="show" id="sg01-aa-001"/></connections>')
    c1 = pin(1, "bu001-aa-01", "leading", "vw00-aa-001", "leading", 20) + pin(2, "bu001-aa-01", "top", "vw00-aa-001", "top", 13)
    docs["ShowOne"] = wc() + vc(0, sub=b1, cons=c1) + vc(1, 300, 200)
    b2 = b1 + button(2, "Other", 120, 233, 60, 24, '<connections><segue destination="vc02-aa-001" kind="show" id="sg02-aa-001"/></connections>')
    c2 = c1 + pin(3, "bu002-aa-01", "leading", "vw00-aa-001", "leading", 120) + pin(4, "bu002-aa-01", "top", "vw00-aa-001", "top", 13)
    docs["ShowTwo"] = wc() + vc(0, sub=b2, cons=c2) + vc(1, 300, 200) + vc(2, 320, 220)
    docs["AppShow"] = app(file_menu) + wc() + vc(0, sub=b1, cons=c1) + vc(1, 300, 200)
    # button metrics: each title alone at a leading and top constraint, one document per kind of constraint
    n = len(TITLES)
    sub = "".join(button(i, t, 20, 800 - 30 * (i + 1), 100, 24) for i, t in enumerate(TITLES))
    con = "".join(pin(2 * i, f"bu{i:03d}-aa-01", "leading", "vw00-aa-001", "leading", 20) + pin(2 * i + 1, f"bu{i:03d}-aa-01", "top", "vw00-aa-001", "top", 30 * i + 6) for i in range(n))
    docs["Metrics"] = wc(w=800, h=800) + vc(0, 800, 800, sub, con)
    sub = "".join(button(i, t, 300, 800 - 30 * (i + 1), 100, 24) for i, t in enumerate(TITLES))
    con = "".join(pin(2 * i, f"bu{i:03d}-aa-01", "centerX", "vw00-aa-001", "centerX", 0) + pin(2 * i + 1, f"bu{i:03d}-aa-01", "top", "vw00-aa-001", "top", 30 * i + 6) for i in range(n))
    docs["MetricsCentre"] = wc(w=801, h=800) + vc(0, 801, 800, sub, con)
    sub = "".join(button(i, t, 300, 800 - 30 * (i + 1), 100, 24) for i, t in enumerate(TITLES))
    con = "".join(f'<constraint firstAttribute="trailing" secondItem="bu{i:03d}-aa-01" secondAttribute="trailing" constant="20" id="co{2 * i:03d}-aa-01"/>' + pin(2 * i + 1, f"bu{i:03d}-aa-01", "top", "vw00-aa-001", "top", 30 * i + 6) for i in range(n))
    docs["MetricsTrail"] = wc(w=800, h=800) + vc(0, 800, 800, sub, con)
    # round 2: a show destination that uses its controller, window position masks, and constraint groups of views whose frames overlap vertically
    def own(i, cid, cls=' customClass="ShownController" customModule="IBFixtures" customModuleProvider="target"'):
        return vc(i, 300, 200, button(i * 10, "Go", 20, 150, 46, 24), pin(i * 10, f"bu{i * 10:03d}-aa-01", "leading", f"vw{i:02d}-aa-001", "leading", 20) + pin(i * 10 + 1, f"bu{i * 10:03d}-aa-01", "top", f"vw{i:02d}-aa-001", "top", 26)).replace(
            f'<viewController id="{cid}" sceneMemberID="viewController">', f'<viewController id="{cid}"{cls} sceneMemberID="viewController">').replace(
            '</view>\n', f'</view>\n<connections><outlet property="goButton" destination="bu{i * 10:03d}-aa-01" id="ou{i:02d}-aa-001"/></connections>\n', 1)
    docs["ShowOutlet"] = wc() + vc(0, sub=b1, cons=c1) + own(1, "vc01-aa-001")
    docs["ShowOutletPlain"] = wc() + vc(0, sub=b1, cons=c1) + own(1, "vc01-aa-001", "")
    for name, m in (("PosPartial", 'leftStrut="YES" bottomStrut="YES"'), ("PosRight", 'rightStrut="YES" topStrut="YES"'), ("PosAll", 'leftStrut="YES" rightStrut="YES" topStrut="YES" bottomStrut="YES"')):
        docs[name] = wc().replace('<rect key="contentRect"', f'<windowPositionMask key="initialPositionMask" {m}/>\n                        <rect key="contentRect"') + vc()
    def stack(frames, w=480, h=300):
        sub = "".join(button(i, f"B{i}", x, y, bw, bh) for i, (x, y, bw, bh) in enumerate(frames))
        con = "".join(pin(2 * i, f"bu{i:03d}-aa-01", "leading", "vw00-aa-001", "leading", x) + pin(2 * i + 1, f"bu{i:03d}-aa-01", "top", "vw00-aa-001", "top", h - y - bh) for i, (x, y, bw, bh) in enumerate(frames))
        return wc(w=w, h=h) + vc(0, w, h, sub, con)
    docs["OrderScroll"] = stack([(0, 0, 480, 250), (300, 240, 40, 32), (20, 240, 40, 32), (200, 240, 40, 32), (10, 280, 40, 16)])
    docs["OrderChain"] = stack([(300, 0, 40, 100), (200, 90, 40, 110), (100, 190, 40, 100)])
    docs["OrderStagger"] = stack([(100, 100, 40, 30), (20, 110, 40, 30), (60, 120, 40, 30), (10, 200, 40, 30), (200, 10, 40, 30)])
    docs["OrderTieX"] = stack([(100, 100, 40, 30), (100, 110, 40, 30), (80, 120, 80, 30)])
    for k, v in docs.items():
        entry = "wc00-aa-001" if "wc00-aa-001" in v else "ap00-aa-001"
        open(os.path.join(d, k + ".storyboard"), "w", encoding="utf-8").write(M_HEAD.format(entry=entry) + v + M_TAIL)


def order_probes():
    """Round 3 (variant macos618e): a tall view under a row of push buttons, the CollectionMenu shape. Only the order of the constraint groups in the view nib is read."""
    d = os.path.join(FX, "macos618e"); os.makedirs(d, exist_ok=True)

    def doc(row, bx=0, bw=620, bh=450, first=True, tops=None):
        """row: the x of each button, all at y 448; a custom view at bx, 0, bw, bh, pinned on its four sides."""
        big = (f'<customView translatesAutoresizingMaskIntoConstraints="NO" id="cv000-aa-01"><rect key="frame" x="{bx}" y="0.0" width="{bw}" height="{bh}"/></customView>')
        btn = "".join(button(i + 1, f"B{i + 1}", x, (tops or {}).get(i, 448), 100, 32) for i, x in enumerate(row))
        con = pin(0, "cv000-aa-01", "leading", "vw00-aa-001", "leading", bx) + pin(1, "cv000-aa-01", "top", "vw00-aa-001", "top", 480 - bh)
        con += pin(2, "vw00-aa-001", "trailing", "cv000-aa-01", "trailing", 620 - bx - bw) + pin(3, "vw00-aa-001", "bottom", "cv000-aa-01", "bottom", 0)
        for i, x in enumerate(row):
            y = (tops or {}).get(i, 448)
            con += pin(10 + 2 * i, f"bu{i + 1:03d}-aa-01", "leading", "vw00-aa-001", "leading", x) + pin(11 + 2 * i, f"bu{i + 1:03d}-aa-01", "top", "vw00-aa-001", "top", 480 - y - 32 + 3)
        return wc(w=620, h=480) + vc(0, 620, 480, big + btn if first else btn + big, con)
    docs = {"R01": doc([13, 259, 417, 531]), "R02": doc([13, 200, 417, 531]), "R03": doc([13, 340, 417, 531]), "R04": doc([13, 259, 417, 531], 300, 320), "R05": doc([13, 259, 417, 531], 0, 200),
            "R06": doc([13, 259, 417, 531], bh=448), "R07": doc([13, 259, 417, 531], bh=468), "R08": doc([13, 417]), "R09": doc([13, 259, 417, 531], first=False), "R10": doc([13, 259, 417, 531], bh=440),
            "R11": doc([100, 150, 200, 450]), "R12": doc([13, 259, 417, 531], 100, 100), "R13": doc([13, 259, 417, 531], 500, 120), "R14": doc([13, 259, 417, 531], tops={1: 440}), "R15": doc([13, 259, 417, 531], bh=449),
            "R16": doc([13, 259, 417, 531], 0, 618)}
    for k, v in docs.items():
        open(os.path.join(d, k + ".storyboard"), "w", encoding="utf-8").write(M_HEAD.format(entry="wc00-aa-001") + v + M_TAIL)


def targets():
    """The same application scenes at other deployment targets (variants macos618b, c, d): ib-oracle.yml compiles macos618 at 12.0."""
    src = os.path.join(FX, "macos618")
    for row in "bcd":
        d = os.path.join(FX, "macos618" + row); os.makedirs(d, exist_ok=True)
        for n in ("AppDelegate", "AppShow", "ShowOne"): shutil.copy(os.path.join(src, n + ".storyboard"), d)
        shutil.copy(os.path.join(FX, "macos551", "CollectionMenu.storyboard"), d)


if __name__ == "__main__":
    watch(); macos(); targets(); order_probes()
