#!/usr/bin/env python3
"""mo-hmukin: fixtures for macOS storyboards (examples/ib-fixtures/mac-story-hmukin). Every document is one of ours.
python3 -I scripts/ib/gen_fixtures_mac_story.py [--check]: writes the documents (--check: compares them with the committed ones and writes nothing).
a: one controller (identifiers, classes, window controllers, page and hosting controllers, storyboard references); p: segues of every kind and source; s: more segues, embeds and menus; t: tab and split view controllers, old toolsVersions, menus with actions, window delegates."""
import os, sys
M_HEAD = ('<?xml version="1.0" encoding="UTF-8"?>\n<document type="com.apple.InterfaceBuilder3.Cocoa.{kind}" version="3.0" toolsVersion="23504" targetRuntime="MacOSX.Cocoa" '
        'propertyAccessControl="none" useAutolayout="YES"{attrs}>\n    <dependencies>\n        <deployment identifier="macosx"/>\n        <plugIn identifier="com.apple.InterfaceBuilder.CocoaPlugin" version="23504"/>\n'
        '        <capability name="documents saved in the Xcode 8 format" minToolsVersion="8.0"/>\n    </dependencies>\n')
def m_fr(x, y, w, h, key="frame"): return f'<rect key="{key}" x="{x}" y="{y}" width="{w}" height="{h}"/>'
M_MASK = {"max": '<autoresizingMask key="autoresizingMask" flexibleMaxX="YES" flexibleMinY="YES"/>', "full": '<autoresizingMask key="autoresizingMask" widthSizable="YES" heightSizable="YES"/>', "none": '<autoresizingMask key="autoresizingMask"/>', "": ""}
def m_view(vid, inner="", key="view", frame=(0.0, 0.0, 450, 300), attrs="", tail=""):
    return f'<view key="{key}" {attrs} id="{vid}">{m_fr(*frame)}<autoresizingMask key="autoresizingMask"/>' + (f"<subviews>{inner}</subviews>" if inner else "") + tail + "</view>"
def m_scene(cid, body, tag="viewController", attrs="", extra="", others=""):
    return (f'<scene sceneID="{cid}-sc"><objects><{tag} storyboardIdentifier="{cid}" {attrs} id="{cid}" sceneMemberID="viewController">{body}{extra}</{tag}>'
            f'<customObject id="{cid}-fr" userLabel="First Responder" customClass="NSResponder" sceneMemberID="firstResponder"/>{others}</objects></scene>')
def m_storyboard(scenes, initial=None, attrs="", resources=""):
    return M_HEAD.format(kind="Storyboard.XIB", attrs=attrs + (f' initialViewController="{initial}"' if initial else "")) + "<scenes>" + "\n".join(scenes) + f"</scenes>{resources}\n</document>\n"
def m_xib(objects, owner="NSObject", attrs=' customObjectInstantitationMethod="direct"', owner_connections="", resources=""):
    con = f"<connections>{owner_connections}</connections>" if owner_connections else ""
    return (M_HEAD.format(kind="XIB", attrs=attrs) + f'<objects><customObject id="-2" userLabel="File\'s Owner"' + (f' customClass="{owner}"' if owner else "") + f">{con}</customObject>"
            f'<customObject id="-1" userLabel="First Responder" customClass="FirstResponder"/><customObject id="-3" userLabel="Application" customClass="NSObject"/>\n{objects}\n</objects>{resources}\n</document>\n')

fr = m_fr
def view(vid, inner="", key="view", frame=(0.0, 0.0, 450, 300), tail=""): return m_view(vid, inner, key, frame, tail=tail)
def fresp(i): return f'<customObject id="{i}-fr" userLabel="First Responder" customClass="NSResponder" sceneMemberID="firstResponder"/>'
def scene(i, body, others=""): return f'<scene sceneID="{i}-sc"><objects>{body}{others or fresp(i)}</objects></scene>'
def vc(i, ident=None, cls=None, inner="", conns="", tag="viewController", attrs="", v=True):
    a = (f' storyboardIdentifier="{ident}"' if ident else "") + (f' customClass="{cls}" customModule="IBFixtures" customModuleProvider="target"' if cls else "") + attrs
    return scene(i, f'<{tag}{a} id="{i}" sceneMemberID="viewController">' + (view(i + "-v", inner) if v else "") + (f"<connections>{conns}</connections>" if conns else "") + f"</{tag}>")
def window(i, content="", conns=""):
    return (f'<window title="Window" allowsToolTipsWhenApplicationIsInactive="NO" autorecalculatesKeyViewLoop="NO" releasedWhenClosed="NO" visibleAtLaunch="NO" id="{i}" key="window">'
            '<windowStyleMask key="styleMask" titled="YES" closable="YES" miniaturizable="YES" resizable="YES"/><windowPositionMask key="initialPositionMask" leftStrut="YES" rightStrut="YES" topStrut="YES" bottomStrut="YES"/>'
            '<rect key="contentRect" x="400" y="300" width="480" height="270"/><rect key="screenRect" x="0.0" y="0.0" width="1680" height="1027"/>' + content + (f"<connections>{conns}</connections>" if conns else "") + "</window>")
def wc(i, content_vc, ident=None, cls=None, attrs="", wconns=""):
    a = (f' storyboardIdentifier="{ident}"' if ident else "") + (f' customClass="{cls}" customModule="IBFixtures" customModuleProvider="target"' if cls else "") + attrs
    return scene(i, f'<windowController{a} id="{i}" sceneMemberID="viewController">' + window(i + "-w", view(i + "-wv", key="contentView", frame=(0.0, 0.0, 480, 270)), wconns) +
                 f'<connections><segue destination="{content_vc}" kind="relationship" relationship="window.shadowedContentViewController" id="{i}-s"/></connections></windowController>')
def seg(i, dest, kind, extra=""): return f'<segue destination="{dest}" kind="{kind}"{extra} id="{i}"/>'
def sb(scenes, initial=None, **k): return m_storyboard(scenes, initial, **k)
BTN = lambda i, conns="", x=20: (f'<button verticalHuggingPriority="750" id="{i}"><rect key="frame" x="{x}" y="100" width="120" height="32"/><autoresizingMask key="autoresizingMask" flexibleMaxX="YES" flexibleMinY="YES"/>'
    '<buttonCell key="cell" type="push" title="Button" bezelStyle="rounded" alignment="center" borderStyle="border" imageScaling="proportionallyDown" inset="2" id="' + i + '-c"><behavior key="behavior" pushIn="YES" lightByBackground="YES" lightByGray="YES"/><font key="font" metaFont="system"/></buttonCell>'
    + (f"<connections>{conns}</connections>" if conns else "") + "</button>")

DOCS = {}
def _a():
    D = {}
    D["a01"] = sb([vc("v1")], "v1")
    D["a02"] = sb([vc("v1", "A")], "v1")
    D["a03"] = sb([vc("v1", "A")])
    D["a04"] = sb([vc("v1"), vc("v2")], "v1")
    D["a05"] = sb([vc("v1", cls="MyVC")], "v1")
    D["a06"] = sb([wc("w1", "c1"), vc("c1")], "w1")
    D["a07"] = sb([wc("w1", "c1", "W"), vc("c1")], "w1")
    D["a08"] = sb([wc("w1", "c1"), vc("c1", "C")], "w1")
    D["a09"] = sb([wc("w1", "c1", cls="MyWC"), vc("c1", cls="MyVC")], "w1")
    D["a10"] = sb([wc("w1", "c1"), vc("c1", "C")], "c1")
    D["a11"] = sb([vc("v1"), wc("w1", "c1"), vc("c1")], "v1")
    D["a12"] = sb([vc("v1", "A"), vc("v2", "B")], "v1")
    def tab(i, kids, ident=None, cls=None, typ="noTabsNoBorder", extra=""):
        a = (f' storyboardIdentifier="{ident}"' if ident else "") + (f' customClass="{cls}" customModule="IBFixtures" customModuleProvider="target"' if cls else "")
        return scene(i, f'<tabViewController{a}{extra} id="{i}" sceneMemberID="viewController"><tabViewItems>' + "".join(f'<tabViewItem identifier="" id="{k}-t"/>' for k in kids) + f'</tabViewItems><tabView key="tabView" type="{typ}" id="{i}-tv">'
                     + fr(0.0, 0.0, 450, 300) + '<autoresizingMask key="autoresizingMask"/><font key="font" metaFont="message"/><tabViewItems/></tabView><connections>' + "".join(seg(f"{i}-s{n}", k, "relationship", ' relationship="tabItems"') for n, k in enumerate(kids)) + "</connections></tabViewController>")
    D["b01"] = sb([tab("t1", ["c1", "c2"]), vc("c1"), vc("c2")], "t1")
    D["b02"] = sb([tab("t1", ["c1", "c2"], "T"), vc("c1", "C1"), vc("c2")], "t1")
    D["b03"] = sb([tab("t1", ["c1"], typ="topTabsBezelBorder"), vc("c1")], "t1")
    D["b04"] = sb([tab("t1", ["c1"], cls="MyTab"), vc("c1")], "t1")
    def split(i, kids, ident=None, cls=None, extra=""):
        a = (f' storyboardIdentifier="{ident}"' if ident else "") + (f' customClass="{cls}" customModule="IBFixtures" customModuleProvider="target"' if cls else "")
        return scene(i, f'<splitViewController{a}{extra} id="{i}" sceneMemberID="viewController"><splitViewItems>' + "".join(f'<splitViewItem id="{k}-t"/>' for k in kids) + f'</splitViewItems><splitView key="splitView" dividerStyle="thin" vertical="YES" id="{i}-sv">'
                     + fr(0.0, 0.0, 450, 300) + '<autoresizingMask key="autoresizingMask"/></splitView><connections>' + "".join(seg(f"{i}-s{n}", k, "relationship", ' relationship="splitItems"') for n, k in enumerate(kids)) + "</connections></splitViewController>")
    D["c01"] = sb([split("s1", ["c1", "c2"]), vc("c1"), vc("c2")], "s1")
    D["c02"] = sb([split("s1", ["c1", "c2"], "S"), vc("c1", "C1"), vc("c2")], "s1")
    D["c03"] = sb([split("s1", ["c1"], cls="MySplit"), vc("c1")], "s1")
    D["d01"] = sb([vc("v1", tag="pagecontroller")], "v1")
    D["d02"] = sb([vc("v1", cls="MyPage", tag="pagecontroller")], "v1")
    D["d03"] = sb([scene("h1", '<hostingController id="h1" customClass="MyHost" customModule="IBFixtures" customModuleProvider="target" sceneMemberID="viewController"/>')], "h1")
    D["d04"] = sb([scene("h1", '<hostingController storyboardIdentifier="H" id="h1" customClass="MyHost" customModule="IBFixtures" customModuleProvider="target" sceneMemberID="viewController"/>')], "h1")
    D["e01"] = sb([vc("v1", conns='<segue destination="p1" kind="show" id="sg1"/>'), scene("p1", '<controllerPlaceholder storyboardName="Other" id="p1" sceneMemberID="viewController"/>')], "v1")
    D["e02"] = sb([wc("w1", "p1"), scene("p1", '<controllerPlaceholder storyboardName="Other" id="p1" sceneMemberID="viewController"/>')], "w1")
    D["e03"] = sb([scene("p1", '<controllerPlaceholder storyboardName="Other" storyboardIdentifier="Zed" id="p1" sceneMemberID="viewController"/>'), vc("v1")], "v1")
    D["e04"] = sb([scene("p1", '<controllerPlaceholder storyboardName="Other" bundleIdentifier="com.x.y" id="p1" sceneMemberID="viewController"/>'), vc("v1")], "v1")
    return D
def _s():
    D = {}
    def seg_btn(kind, extra="", ident="", dest="v2", sid="sg1", more=""):
        return sb([vc("v1", inner=BTN("b1", f'<segue destination="{dest}" kind="{kind}"{extra}{ident} id="{sid}"/>{more}')), vc("v2")], "v1")
    D["s01"] = seg_btn("show")
    D["s02"] = seg_btn("show", ident=' identifier="go"')
    D["s03"] = seg_btn("modal")
    D["s04"] = seg_btn("sheet")
    D["s05"] = seg_btn("popover", ' popoverAnchorView="b1" popoverBehavior="t" preferredEdge="maxY"')
    D["s06"] = seg_btn("custom", ' customClass="MySegue" customModule="IBFixtures" customModuleProvider="target"')
    D["s07"] = sb([vc("v1", conns='<segue destination="v2" kind="show" identifier="go" id="sg1"/>'), vc("v2")], "v1")
    D["s08"] = sb([vc("v1", conns='<segue destination="v2" kind="modal" identifier="go" id="sg1"/>'), vc("v2")], "v1")
    D["s09"] = sb([vc("v1", conns='<segue destination="v2" kind="sheet" identifier="go" id="sg1"/>'), vc("v2")], "v1")
    D["s10"] = seg_btn("show", dest="w2") ; D["s10"] = sb([vc("v1", inner=BTN("b1", '<segue destination="w2" kind="show" id="sg1"/>')), wc("w2", "c2"), vc("c2")], "v1")
    D["s11"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v2" kind="show" id="sg1"/>') + BTN("b2", '<segue destination="v3" kind="modal" id="sg2"/>', 200)), vc("v2"), vc("v3")], "v1")
    D["s12"] = sb([vc("v1", inner=BTN("b1", '<action selector="doit:" target="v1" id="a1"/><segue destination="v2" kind="show" id="sg1"/>'), cls="MyVC"), vc("v2")], "v1")
    CV = lambda i, conns: f'<containerView translatesAutoresizingMaskIntoConstraints="NO" id="{i}">{fr(20, 20, 200, 100)}<connections>{conns}</connections></containerView>'
    D["s13"] = sb([vc("v1", inner=CV("cv1", '<segue destination="v2" kind="embed" id="sg1"/>')), vc("v2")], "v1")
    D["s14"] = sb([vc("v1", inner=CV("cv1", '<segue destination="v2" kind="embed" identifier="emb" id="sg1"/>')), vc("v2")], "v1")
    D["s15"] = sb([vc("v1", inner=CV("cv1", '<segue destination="v2" kind="embed" id="sg1"/>') + BTN("b1", '<segue destination="v3" kind="show" id="sg2"/>', 250)), vc("v2"), vc("v3")], "v1")
    MI = lambda i, c: f'<menuItem title="Item" id="{i}"><modifierMask key="keyEquivalentModifierMask"/><connections>{c}</connections></menuItem>'
    D["s16"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v2" kind="show" id="sg1"/>'), cls="MyVC"), vc("v2", "Two"), vc("v3")], "v1")
    D["s17"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v2" kind="show" id="sg1"/>') ), vc("v2", conns='<segue destination="v3" kind="show" id="sg2"/>'), vc("v3")], "v1")
    D["s18"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v1" kind="show" id="sg1"/>'))], "v1")
    D["s19"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v2" kind="show" id="sg1"/>')), vc("v2", "Two")], "v1")
    D["s20"] = sb([vc("v1", inner=BTN("b1", '<segue destination="p1" kind="show" id="sg1"/>')), scene("p1", '<controllerPlaceholder storyboardName="Other" id="p1" sceneMemberID="viewController"/>')], "v1")
    D["s21"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v2" kind="popover" popoverAnchorView="b1" popoverBehavior="s" preferredEdge="minX" id="sg1"/>')), vc("v2")], "v1")
    D["s22"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v2" kind="popover" popoverAnchorView="v1-v" popoverBehavior="a" preferredEdge="minY" id="sg1"/>')), vc("v2")], "v1")
    return D
def _p():
    D = {}
    def pop(extra): return sb([vc("v1", inner=BTN("b1", f'<segue destination="v2" kind="popover" popoverAnchorView="b1" {extra} id="sg1"/>')), vc("v2")], "v1")
    D["p01"] = pop("")
    D["p02"] = pop('popoverBehavior="a"')
    D["p03"] = pop('popoverBehavior="s"')
    D["p04"] = pop('popoverBehavior="t"')
    for i, e in enumerate(("minX", "maxX", "minY", "maxY")): D[f"p1{i}"] = pop(f'preferredEdge="{e}"')
    D["p20"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v2" kind="popover" id="sg1"/>')), vc("v2")], "v1")
    D["p21"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v2" kind="popover" popoverAnchorView="b2" id="sg1"/>') + BTN("b2", "", 200)), vc("v2")], "v1")
    # mixed controller own segue and button segue; order of templates
    D["m01"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v2" kind="show" id="sg1"/>'), conns='<segue destination="v3" kind="show" identifier="own" id="sg0"/>'), vc("v2"), vc("v3")], "v1")
    D["m02"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v2" kind="show" id="sg1"/>') + BTN("b2", '<segue destination="v3" kind="sheet" id="sg2"/>', 200) + BTN("b3", '<segue destination="v4" kind="modal" id="sg3"/>', 300), conns='<segue destination="v5" kind="show" identifier="own" id="sg0"/>'), vc("v2"), vc("v3"), vc("v4"), vc("v5")], "v1")
    D["m03"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v2" kind="show" id="sg1"/>') + BTN("b2", '<segue destination="v2" kind="show" id="sg2"/>', 200)), vc("v2")], "v1")
    # nested: segue source deeper in the tree (box, scroll)
    BOX = lambda i, inner: f'<box title="Box" id="{i}">{fr(20, 20, 300, 200)}<autoresizingMask key="autoresizingMask" flexibleMaxX="YES" flexibleMinY="YES"/><view key="contentView" id="{i}-cv">{fr(3, 3, 294, 182)}<autoresizingMask key="autoresizingMask" widthSizable="YES" heightSizable="YES"/><subviews>{inner}</subviews></view></box>'
    D["m04"] = sb([vc("v1", inner=BOX("bx", BTN("b1", '<segue destination="v2" kind="show" id="sg1"/>'))), vc("v2")], "v1")
    D["m05"] = sb([vc("v1", inner=BTN("b1", '<segue destination="v2" kind="show" id="sg1"/>') + CV("cv1", '<segue destination="v3" kind="embed" id="sg2"/>') if False else BTN("b1", '<segue destination="v2" kind="show" id="sg1"/>')), vc("v2"), vc("v3")], "v1")
    # segue kinds on non-button sources
    TF = lambda i, c, x=20: f'<textField verticalHuggingPriority="750" id="{i}">{fr(x, 200, 100, 21)}<autoresizingMask key="autoresizingMask" flexibleMaxX="YES" flexibleMinY="YES"/><textFieldCell key="cell" scrollable="YES" lineBreakMode="clipping" selectable="YES" editable="YES" borderStyle="bezel" drawsBackground="YES" id="{i}-c"><font key="font" metaFont="system"/><color key="textColor" name="controlTextColor" catalog="System" colorSpace="catalog"/><color key="backgroundColor" name="textBackgroundColor" catalog="System" colorSpace="catalog"/></textFieldCell><connections>{c}</connections></textField>'
    D["n01"] = sb([vc("v1", inner=TF("t1", '<segue destination="v2" kind="show" id="sg1"/>')), vc("v2")], "v1")
    D["n02"] = sb([vc("v1", inner=TF("t1", '<action selector="go:" target="v1" id="a1"/><segue destination="v2" kind="show" id="sg1"/>'), cls="MyVC"), vc("v2")], "v1")
    MI = lambda i, c, t="Item": f'<menuItem title="{t}" id="{i}"><modifierMask key="keyEquivalentModifierMask"/><connections>{c}</connections></menuItem>'
    APP = lambda items, extra="": ('<scene sceneID="app-sc"><objects><application id="app" sceneMemberID="viewController"><menu key="mainMenu" title="Main Menu" systemMenu="main" id="mm"><items><menuItem title="App" id="mi0"><modifierMask key="keyEquivalentModifierMask"/><menu key="submenu" title="App" systemMenu="apple" id="am"><items>'
        + items + '</items></menu></menuItem></items></menu>' + extra + '</application><customObject id="app-fr" userLabel="First Responder" customClass="NSResponder" sceneMemberID="firstResponder"/></objects></scene>')
    D["n03"] = sb([APP(MI("it1", '<segue destination="v2" kind="show" id="sg1"/>')), vc("v2", "V2")], "app")
    D["n04"] = sb([APP(MI("it1", '<action selector="doit:" target="app-fr" id="a1"/>')), vc("v2", "V2")], "app")
    return D
def _t():
    D = {}; K1 = ["c1"]
    def tab(i, kids):
        return scene(i, f'<tabViewController id="{i}" sceneMemberID="viewController"><tabViewItems>' + "".join(f'<tabViewItem id="{k}-t"/>' for k in kids) + f'</tabViewItems><tabView key="tabView" type="noTabsNoBorder" id="{i}-tv">'
                     + fr(0.0, 0.0, 450, 300) + '<autoresizingMask key="autoresizingMask"/><font key="font" metaFont="message"/><tabViewItems/></tabView><connections>'
                     + "".join(seg(f"{i}-s{n}", k, "relationship", ' relationship="tabItems"') for n, k in enumerate(kids)) + "</connections></tabViewController>")
    def split(i, kids):
        return scene(i, f'<splitViewController id="{i}" sceneMemberID="viewController"><splitViewItems>' + "".join(f'<splitViewItem id="{k}-t"/>' for k in kids) + f'</splitViewItems><splitView key="splitView" dividerStyle="thin" vertical="YES" id="{i}-sv">'
                     + fr(0.0, 0.0, 450, 300) + '<autoresizingMask key="autoresizingMask"/></splitView><connections>' + "".join(seg(f"{i}-s{n}", k, "relationship", ' relationship="splitItems"') for n, k in enumerate(kids)) + "</connections></splitViewController>")
    def old(x, t): return x.replace('toolsVersion="23504"', f'toolsVersion="{t}"').replace('CocoaPlugin" version="23504"', f'CocoaPlugin" version="{t}"')
    D["t01"] = sb([tab("t1", K1), vc("c1")], "t1")
    D["t02"] = sb([split("s1", K1), vc("c1")], "s1")
    D["t03"] = sb([vc("v1", inner=BTN("b1", '<segue destination="t1" kind="show" id="sg1"/>')), tab("t1", K1), vc("c1")], "v1")
    D["t04"] = sb([vc("v1", inner='<containerView translatesAutoresizingMaskIntoConstraints="NO" id="cv1">' + fr(20, 20, 200, 100) + '<connections><segue destination="t1" kind="embed" id="sg1"/></connections></containerView>'), tab("t1", K1), vc("c1")], "v1")
    D["t05"] = old(D["t01"], "13122.19"); D["t06"] = old(D["t02"], "13122.19"); D["t07"] = old(D["t01"], "14490.70")
    MI = lambda i, c, extra="", t="Item", mod="": f'<menuItem title="{t}" {extra} id="{i}"><modifierMask key="keyEquivalentModifierMask" {mod}/>{c}</menuItem>'
    KEY = lambda b64: f'<string key="keyEquivalent" base64-UTF8="YES">{b64}</string>'
    ACT = lambda i, sel="doit:": f'<connections><action selector="{sel}" target="app-fr" id="a{i}"/></connections>'
    APP = lambda items: ('<scene sceneID="app-sc"><objects><application id="app" sceneMemberID="viewController"><menu key="mainMenu" title="Main Menu" systemMenu="main" id="mm"><items><menuItem title="App" id="mi0"><modifierMask key="keyEquivalentModifierMask"/>'
        '<menu key="submenu" title="App" systemMenu="apple" id="am"><items>' + items + '</items></menu></menuItem></items></menu></application><customObject id="app-fr" userLabel="First Responder" customClass="NSResponder" sceneMemberID="firstResponder"/></objects></scene>')
    D["t08"] = sb([APP(MI("i1", ACT(1), t="Act") + MI("i2", KEY("DQ=="), t="Enter")), vc("v2", "V2")], "app")
    D["t09"] = sb([APP(MI("i1", ACT(1), t="Act") + MI("i2", KEY("CA"), t="Back")), vc("v2", "V2")], "app")
    D["t10"] = sb([APP(MI("i1", KEY("DQ=="), t="Enter") + MI("i2", ACT(1), t="Act")), vc("v2", "V2")], "app")
    D["t11"] = sb([APP(MI("i1", ACT(1, "toggleSourceList:"), 'keyEquivalent="s"', "Show Sidebar", 'control="YES" command="YES"')), vc("v2", "V2")], "app")
    D["t12"] = old(D["t11"], "14460.31")
    D["t13"] = sb([wc("w1", "c1"), vc("c1")], "w1").replace("</window>", '<connections><outlet property="delegate" destination="w1" id="dl1"/></connections></window>', 1)
    D["t14"] = old(D["t13"], "13122.19")
    WO = lambda o, inner="": sb([wc("w1", "c1"), vc("c1", inner=inner)], "w1").replace('<connections><segue destination="c1" kind="relationship"', f'<connections>{o}<segue destination="c1" kind="relationship"', 1)
    D["t15"] = WO('<outlet property="mainView" destination="w1-w" id="o1"/>')
    D["t16"] = WO('<outlet property="goButton" destination="b1" id="o1"/>', BTN("b1"))
    K2, K3 = ["c1", "c2"], ["c1", "c2", "c3"]  # ibtool writes the items in a random order: the check matches them by content
    D["t17"] = sb([tab("t1", K2), vc("c1"), vc("c2")], "t1"); D["t18"] = sb([tab("t1", K3), vc("c1"), vc("c2"), vc("c3")], "t1")
    D["t19"] = sb([split("s1", K2), vc("c1"), vc("c2")], "s1"); D["t20"] = sb([split("s1", K3), vc("c1"), vc("c2"), vc("c3")], "s1")
    POP = '<segue destination="v2" kind="popover" popoverAnchorView="b1" popoverBehavior="t" preferredEdge="maxY" id="sg1"/>'
    D["t21"] = sb([vc("v1", inner=BTN("b1", POP)), vc("v2")], "v1")
    def W(attrs="", after="", pos=True, sr=("0.0", "0.0", "1680", "1027"), cr=("400", "300", "480", "270")):
        x = wc("w1", "c1").replace('visibleAtLaunch="NO" id="w1-w"', f'visibleAtLaunch="NO"{attrs} id="w1-w"')
        x = x.replace('<rect key="contentRect" x="400" y="300" width="480" height="270"/>', after + '<rect key="contentRect" x="%s" y="%s" width="%s" height="%s"/>' % cr)
        x = x.replace('<rect key="screenRect" x="0.0" y="0.0" width="1680" height="1027"/>', '<rect key="screenRect" x="%s" y="%s" width="%s" height="%s"/>' % sr)
        return sb([x.replace('<windowPositionMask key="initialPositionMask" leftStrut="YES" rightStrut="YES" topStrut="YES" bottomStrut="YES"/>', "") if not pos else x, vc("c1")], "w1")
    D["t22"] = W(' animationBehavior="utilityWindow"', '<windowCollectionBehavior key="collectionBehavior" fullScreenNone="YES"/>')
    D["t23"] = W(' titleVisibility="hidden" toolbarStyle="expanded" titlebarAppearsTransparent="YES"')
    D["t24"] = W("", "", False, ("1440", "-180", "1920", "1080"), ("1734", "143", "480", "270"))
    return D
for _f in (_a, _s, _p, _t): DOCS.update({k: v for k, v in _f().items()})
HERE = os.path.dirname(os.path.abspath(__file__)); OUT = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "mac-story-hmukin")


def main(argv):
    check = "--check" in argv; bad = 0
    os.makedirs(OUT, exist_ok=True)
    for n, text in sorted(DOCS.items()):
        p = os.path.join(OUT, n + ".storyboard")
        if check:
            bad += not os.path.exists(p) or open(p, encoding="utf-8").read() != text
        else:
            with open(p, "w", encoding="utf-8") as fh: fh.write(text)
    return bad


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
