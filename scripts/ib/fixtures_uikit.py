#!/usr/bin/env python3
"""mo-hmukin: iNIX's own UIKit Interface Builder documents, made in memory: every control, container and controller of the object library, on iOS, tvOS and visionOS.

  python3 -I scripts/ib/fixtures_uikit.py DIR     write every document to DIR/<platform>/<name>.<storyboard|xib>

documents() -> {(platform, file name): XML text}. A scene per shape keeps the number of ibtool runs small: each scene's view is a nib of its own. visionOS has no document
type of its own, so its documents are iOS ones that are compiled for xros (ibcompare.ARGS). No Apple template file is in here: the shapes were written by hand."""
import os, sys

IOS = 'type="com.apple.InterfaceBuilder3.CocoaTouch.{kind}" version="3.0" toolsVersion="23504" targetRuntime="iOS.CocoaTouch" propertyAccessControl="none" useAutolayout="YES"'
TVOS = 'type="com.apple.InterfaceBuilder.AppleTV.{kind}" version="3.0" toolsVersion="23504" targetRuntime="AppleTV" propertyAccessControl="none" useAutolayout="YES"'
DEVICE = '    <device id="retina6_12" orientation="portrait" appearance="light"/>\n'
# Without the last capability ibtool reads a document with the defaults of Xcode 7 (a button title without a colour is black, its font is 17 points)
DEPS = '<dependencies>{0}<capability name="Safe area layout guides" minToolsVersion="9.0"/><capability name="documents saved in the Xcode 8 format" minToolsVersion="8.0"/></dependencies>\n'
PLUGIN = {"tvos": '<plugIn identifier="com.apple.InterfaceBuilder.IBCocoaTouchPlugin" version="23506"/>', "ios": '<deployment identifier="iOS"/><plugIn identifier="com.apple.InterfaceBuilder.IBCocoaTouchPlugin" version="23506"/>'}
SIZE = {"ios": (393, 852), "tvos": (1920, 1080), "xros": (393, 852)}


def head(plat, sb, attrs="", device=True):
    kind = ("Storyboard.XIB" if sb else "XIB") if plat != "tvos" else ("Storyboard" if sb else "XIB")
    t = (TVOS if plat == "tvos" else IOS).format(kind=kind)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<document {t} useTraitCollections="YES" useSafeAreas="YES" colorMatched="YES"{attrs}>\n' + (DEVICE if device and plat != "tvos" else "") + DEPS.format(PLUGIN["tvos" if plat == "tvos" else "ios"])


def fr(x, y, w, h, key="frame"):
    return f'<rect key="{key}" x="{x}" y="{y}" width="{w}" height="{h}"/>'


MASK = {"full": '<autoresizingMask key="autoresizingMask" widthSizable="YES" heightSizable="YES"/>',
        "max": '<autoresizingMask key="autoresizingMask" flexibleMaxX="YES" flexibleMaxY="YES"/>', "none": '<autoresizingMask key="autoresizingMask"/>', "": ""}
BG = '<color key="backgroundColor" systemColor="systemBackgroundColor"/>'
FONT17 = '<fontDescription key="fontDescription" type="system" pointSize="17"/>'


def label(i, text="Label", frame=(20, 100, 42, 21), attrs="", extra="", tail='<nil key="textColor"/><nil key="highlightedColor"/>', tr='translatesAutoresizingMaskIntoConstraints="NO"', m=""):
    return (f'<label opaque="NO" userInteractionEnabled="NO" contentMode="left" horizontalHuggingPriority="251" verticalHuggingPriority="251" text="{text}" textAlignment="natural" '
            f'lineBreakMode="tailTruncation" baselineAdjustment="alignBaselines" adjustsFontSizeToFit="NO" {tr} {attrs} id="{i}">{fr(*frame)}{m}{extra}{FONT17}{tail}</label>')


def view(plat, vid, inner="", tag="view", attrs="", frame=None, bg=BG, mask="full", safe=True, tail="", key=True):
    w, h = SIZE[plat]
    guide = f'<viewLayoutGuide key="safeArea" id="{vid}-sa"/>' if safe else ""
    k = 'key="view" ' if key else ""
    return (f'<{tag} {k}contentMode="scaleToFill" {attrs} id="{vid}">{fr(*(frame or (0.0, 0.0, w, h)))}{MASK[mask]}'
            + (f"<subviews>{inner}</subviews>" if inner else "") + guide + (bg if plat != "tvos" or bg is not BG else "") + tail + f"</{tag}>")


def scene(cid, body, tag="viewController", attrs="", extra="", others="", ident=True):
    sid = f' storyboardIdentifier="{cid}"' if ident else ""
    return (f'<scene sceneID="{cid}-sc"><objects><{tag} id="{cid}"{sid} {attrs} sceneMemberID="viewController">{body}{extra}</{tag}>'
            f'<placeholder placeholderIdentifier="IBFirstResponder" id="{cid}-fr" userLabel="First Responder" sceneMemberID="firstResponder"/>{others}</objects></scene>')


def storyboard(plat, scenes, initial=None, attrs="", device=True, resources=""):
    init = f' initialViewController="{initial}"' if initial else ""
    return head(plat, True, attrs + init, device) + "<scenes>" + "\n".join(scenes) + f"</scenes>{resources}\n</document>\n"


def xib(plat, body, owner="", owner_attrs="", attrs="", device=True):
    con = f"<connections>{owner}</connections>" if owner else ""
    return (head(plat, False, attrs, device) + f'<objects><placeholder placeholderIdentifier="IBFilesOwner" id="-1" userLabel="File\'s Owner" {owner_attrs}>{con}</placeholder>'
            f'<placeholder placeholderIdentifier="IBFirstResponder" id="-2" customClass="UIResponder"/>\n{body}\n</objects>\n</document>\n')


NT = 'translatesAutoresizingMaskIntoConstraints="NO"'
TRAITS = '<textInputTraits key="textInputTraits"/>'


def controls(plat):
    """{name: XML of one view} with the attributes that Interface Builder writes when the object is dragged in. {i} is the element's id."""
    c = {
        "label": label("{i}"),
        "button": f'<button opaque="NO" contentMode="scaleToFill" contentHorizontalAlignment="center" contentVerticalAlignment="center" buttonType="system" lineBreakMode="middleTruncation" {NT} id="{{i}}">{fr(20, 100, 46, 30)}<state key="normal" title="Button"/></button>',
        "textField": f'<textField opaque="NO" contentMode="scaleToFill" contentHorizontalAlignment="left" contentVerticalAlignment="center" borderStyle="roundedRect" textAlignment="natural" minimumFontSize="17" {NT} id="{{i}}">{fr(20, 100, 97, 34)}<fontDescription key="fontDescription" type="system" pointSize="14"/>{TRAITS}</textField>',
        "segmentedControl": f'<segmentedControl opaque="NO" contentMode="scaleToFill" contentHorizontalAlignment="left" contentVerticalAlignment="top" segmentControlStyle="plain" selectedSegmentIndex="0" {NT} id="{{i}}">{fr(20, 100, 131, 32)}<segments><segment title="First"/><segment title="Second"/></segments></segmentedControl>',
        "progressView": f'<progressView opaque="NO" contentMode="scaleToFill" verticalHuggingPriority="750" progress="0.5" {NT} id="{{i}}">{fr(20, 100, 150, 4)}</progressView>',
        "activityIndicatorView": f'<activityIndicatorView opaque="NO" contentMode="scaleToFill" horizontalHuggingPriority="750" verticalHuggingPriority="750" style="medium" {NT} id="{{i}}">{fr(20, 100, 20, 20)}</activityIndicatorView>',
        "imageView": f'<imageView clipsSubviews="YES" userInteractionEnabled="NO" contentMode="scaleAspectFit" horizontalHuggingPriority="251" verticalHuggingPriority="251" {NT} id="{{i}}">{fr(20, 100, 240, 128)}</imageView>',
        "textView": f'<textView clipsSubviews="YES" multipleTouchEnabled="YES" contentMode="scaleToFill" textAlignment="natural" {NT} id="{{i}}">{fr(20, 100, 240, 128)}{BG if plat != "tvos" else ""}<string key="text">Plain text of our own.</string>'
                    f'<color key="textColor" systemColor="labelColor"/><fontDescription key="fontDescription" type="system" pointSize="14"/><textInputTraits key="textInputTraits" autocapitalizationType="sentences"/></textView>',
        "scrollView": f'<scrollView clipsSubviews="YES" multipleTouchEnabled="YES" contentMode="scaleToFill" {NT} id="{{i}}">{fr(20, 100, 240, 128)}</scrollView>',
        "pageControl": f'<pageControl opaque="NO" contentMode="scaleToFill" horizontalHuggingPriority="750" verticalHuggingPriority="750" contentHorizontalAlignment="center" contentVerticalAlignment="center" numberOfPages="3" {NT} id="{{i}}">{fr(20, 100, 115, 26)}</pageControl>',
        "stackView": f'<stackView opaque="NO" contentMode="scaleToFill" axis="vertical" {NT} id="{{i}}">{fr(20, 100, 200, 200)}</stackView>',
        "view": f'<view contentMode="scaleToFill" {NT} id="{{i}}">{fr(20, 100, 240, 128)}{BG if plat != "tvos" else ""}</view>',
        "visualEffectView": f'<visualEffectView opaque="NO" contentMode="scaleToFill" {NT} id="{{i}}">{fr(20, 100, 240, 128)}<view key="contentView" opaque="NO" clipsSubviews="YES" multipleTouchEnabled="YES" contentMode="center" insetsLayoutMarginsFromSafeArea="NO" id="{{i}}-cv">{fr(0.0, 0.0, 240, 128)}{MASK["full"]}</view><blurEffect style="regular"/></visualEffectView>',
        "navigationBar": f'<navigationBar contentMode="scaleToFill" {NT} id="{{i}}">{fr(0.0, 100, 320, 44)}<items><navigationItem title="Title" id="{{i}}-ni"/></items></navigationBar>',
        "tabBar": f'<tabBar contentMode="scaleToFill" {NT} id="{{i}}">{fr(0.0, 100, 320, 49)}<items><tabBarItem systemItem="favorites" id="{{i}}-t1"/><tabBarItem title="Item" id="{{i}}-t2"/></items></tabBar>',
        "tableView": f'<tableView clipsSubviews="YES" contentMode="scaleToFill" alwaysBounceVertical="YES" dataMode="prototypes" style="plain" separatorStyle="default" rowHeight="-1" estimatedRowHeight="-1" sectionHeaderHeight="-1" estimatedSectionHeaderHeight="-1" sectionFooterHeight="-1" estimatedSectionFooterHeight="-1" {NT} id="{{i}}">{fr(20, 100, 240, 128)}{BG if plat != "tvos" else ""}</tableView>',
        "collectionView": f'<collectionView clipsSubviews="YES" multipleTouchEnabled="YES" contentMode="scaleToFill" dataMode="prototypes" {NT} id="{{i}}">{fr(20, 100, 240, 128)}{BG if plat != "tvos" else ""}<collectionViewFlowLayout key="collectionViewLayout" automaticEstimatedItemSize="YES" minimumLineSpacing="10" minimumInteritemSpacing="10" id="{{i}}-fl"><size key="itemSize" width="128" height="128"/><size key="headerReferenceSize" width="0.0" height="0.0"/><size key="footerReferenceSize" width="0.0" height="0.0"/><inset key="sectionInset" minX="0.0" minY="0.0" maxX="0.0" maxY="0.0"/></collectionViewFlowLayout></collectionView>',
        "sceneKitView": f'<sceneKitView clipsSubviews="YES" multipleTouchEnabled="YES" contentMode="scaleToFill" {NT} id="{{i}}">{fr(20, 100, 240, 128)}</sceneKitView>',
        "skView": f'<skView multipleTouchEnabled="YES" contentMode="scaleToFill" {NT} id="{{i}}">{fr(20, 100, 240, 128)}</skView>',
        "mtkView": f'<mtkView contentMode="scaleToFill" {NT} id="{{i}}">{fr(20, 100, 240, 128)}</mtkView>',
        "mapView": f'<mapView clipsSubviews="YES" multipleTouchEnabled="YES" contentMode="scaleToFill" mapType="standard" {NT} id="{{i}}">{fr(20, 100, 240, 128)}</mapView>',
    }
    if plat != "tvos":
        c.update({
            "switch": f'<switch opaque="NO" contentMode="scaleToFill" horizontalHuggingPriority="750" verticalHuggingPriority="750" contentHorizontalAlignment="center" contentVerticalAlignment="center" on="YES" {NT} id="{{i}}">{fr(20, 100, 51, 31)}</switch>',
            "slider": f'<slider opaque="NO" contentMode="scaleToFill" contentHorizontalAlignment="center" contentVerticalAlignment="center" value="0.5" minValue="0.0" maxValue="1" {NT} id="{{i}}">{fr(18, 100, 122, 31)}</slider>',
            "stepper": f'<stepper opaque="NO" contentMode="scaleToFill" horizontalHuggingPriority="750" verticalHuggingPriority="750" contentHorizontalAlignment="center" contentVerticalAlignment="center" maximumValue="100" {NT} id="{{i}}">{fr(20, 100, 94, 32)}</stepper>',
            "pickerView": f'<pickerView contentMode="scaleToFill" {NT} id="{{i}}">{fr(20, 100, 320, 216)}</pickerView>',
            "datePicker": f'<datePicker contentMode="scaleToFill" contentHorizontalAlignment="center" contentVerticalAlignment="center" datePickerMode="dateAndTime" minuteInterval="1" {NT} id="{{i}}">{fr(20, 100, 320, 216)}</datePicker>',
            "searchBar": f'<searchBar contentMode="redraw" {NT} id="{{i}}">{fr(0.0, 100, 320, 56)}{TRAITS}</searchBar>',
            "toolbar": f'<toolbar opaque="NO" clearsContextBeforeDrawing="NO" contentMode="scaleToFill" {NT} id="{{i}}">{fr(0.0, 100, 320, 44)}<items><barButtonItem title="Item" id="{{i}}-b1"/><barButtonItem systemItem="flexibleSpace" id="{{i}}-b2"/><barButtonItem systemItem="done" id="{{i}}-b3"/></items></toolbar>',
            "wkWebView": f'<wkWebView contentMode="scaleToFill" {NT} id="{{i}}">{fr(20, 100, 240, 128)}<wkWebViewConfiguration key="configuration"><audiovisualMediaTypes key="mediaTypesRequiringUserActionForPlayback" none="YES"/><wkPreferences key="preferences"/></wkWebViewConfiguration></wkWebView>',
            "arscnView": f'<arscnView clipsSubviews="YES" multipleTouchEnabled="YES" contentMode="scaleToFill" {NT} id="{{i}}">{fr(20, 100, 240, 128)}</arscnView>',
            "arskView": f'<arskView clipsSubviews="YES" multipleTouchEnabled="YES" contentMode="scaleToFill" {NT} id="{{i}}">{fr(20, 100, 240, 128)}</arskView>',
        })
    return c


def control_scene(plat, name, xml, k):
    """One scene with the control pinned by two constraints, as Interface Builder's own defaults do it."""
    i = f"c{k:02d}"; vid = f"{i}-vw"
    cons = (f'<constraints><constraint firstItem="{i}-el" firstAttribute="top" secondItem="{vid}-sa" secondAttribute="top" constant="41" id="{i}-k1"/>'
            f'<constraint firstItem="{i}-el" firstAttribute="leading" secondItem="{vid}-sa" secondAttribute="leading" constant="20" id="{i}-k2"/></constraints>')
    return scene(f"{name}Scene", view(plat, vid, xml.replace("{i}", f"{i}-el"), tail=cons))


def bare_scene(plat, name, xml, k):
    """The same control without a constraint: autoresizing mask and frame only."""
    i = f"b{k:02d}"
    return scene(f"{name}Bare", view(plat, f"{i}-vw", xml.replace("{i}", f"{i}-el").replace(" " + NT, "")))


def documents():
    out = {}
    for plat in ("ios", "tvos", "xros"):
        c = controls(plat); names = list(c)
        half = (len(names) + 1) // 2
        for part, ns in enumerate((names[:half], names[half:])):
            out[plat, f"Controls{part + 1}.storyboard"] = storyboard(plat, [control_scene(plat, n, c[n], names.index(n)) for n in ns], f"{ns[0]}Scene")
            out[plat, f"Bare{part + 1}.storyboard"] = storyboard(plat, [bare_scene(plat, n, c[n], names.index(n)) for n in ns], f"{ns[0]}Bare")
    return out


if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit(__doc__)
    import xml.etree.ElementTree as ET
    for (plat, name), text in documents().items():
        ET.fromstring(text); os.makedirs(os.path.join(sys.argv[1], plat), exist_ok=True)
        with open(os.path.join(sys.argv[1], plat, name), "w", encoding="utf-8") as fh: fh.write(text)
        print(plat, name, len(text))
