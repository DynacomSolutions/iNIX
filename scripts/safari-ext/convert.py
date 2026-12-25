#!/usr/bin/env python3
"""10.INIX-746: a Linux stand-in for `xcrun safari-web-extension-converter`.

Usage (the flags the consumer's apps/browser-extension/scripts/build-safari.sh passes):
  python3 -I scripts/safari-ext/convert.py SRC --project-location OUT --app-name NAME --bundle-identifier ID \
      --macos-only --swift --no-open --no-prompt --copy-resources --force

It writes OUT/NAME/NAME.xcodeproj and the app and extension folders that Apple's converter writes for a macOS-only Swift project
with --copy-resources. Slice 2 builds that project. Only the macOS Swift form exists: --ios-only, --objc, --rebuild-project and a run
without --macos-only are refused (exit 3). A bad command line exits 2, any other failure exits 1. `--help` prints Apple's help text.
Stdlib only.

The output follows the Mac record docs/research/artifacts/inix-746/converter-record.txt (Xcode 27.0, 27A266a), the log of
scripts/safari-ext/oracle746.sh: the same files, the same text, the same stdout. Four things differ on purpose:
  - The pbxproj object IDs are random, as in Apple's tool (same 24 hex digit style). Two runs differ only there.
  - The Swift file headers say `Created by USER on DD/MM/YYYY.` with the login name and today's date, as Apple's tool does.
  - The app icon PNGs have the pixel sizes of Apple's files, not its resampled bytes. Resources/Icon.png is a byte copy of the
    largest manifest icon, as in the record.
  - The order of the files inside the extension's Resources build phase is not known (see the comment on RESOURCE_PHASE_SORT).
Rules that the record proves for one input only are marked `one sample` in a comment.
"""
import argparse, getpass, html, json, os, plistlib, re, secrets, shutil, struct, sys, time, unicodedata, zlib

CONVERTER_VERSION = "27.0"  # SFSafariWebExtensionConverterVersion and CreatedOnToolsVersion
TOOLS_VERSION = "2700"  # LastUpgradeCheck and LastSwiftUpdateCheck
OBJECT_VERSION = "110"
PREFERRED_OBJECT_VERSION = "77"
# The project's MACOSX_DEPLOYMENT_TARGET in the record is 26.5, the macOS version of the Mac that ran the tool (sw_vers). A Linux host has
# no such version, so this is the value of that one Mac.
PROJECT_DEPLOYMENT_TARGET = "26.5"
EXTENSION_DEPLOYMENT_TARGET = "12.0"  # the extension target's own MACOSX_DEPLOYMENT_TARGET; one sample
# The manifest keys that the record proves the real tool reports as not supported by Safari. Only `persistent` (inside `background`) is
# proven. Apple's list is longer, so a manifest with other keys can print a shorter warning here than the real tool does.
UNSUPPORTED_KEYS = ("persistent",)
APP_ICON_SIZES = [(16, 1), (16, 2), (32, 1), (32, 2), (128, 1), (128, 2), (256, 1), (256, 2), (512, 1), (512, 2)]  # the record's AppIcon set
# RESOURCE_PHASE_SORT: the order of the extension's Resources build phase lists the entries in an order that is neither alphabetical nor the order of the
# file references (record: _locales, background.js, icons, manifest.json, popup.html, content.js, popup.js). No rule is known for it, so
# this tool lists them in a case-insensitive alphabetical order. The app's own phase is fixed by the template and matches the record.
def RESOURCE_PHASE_SORT(n): return (n.casefold(), n)


# File types by extension for the extension's top-level entries: .js, .html, .json and folders are in the record; .css and .png are
# the types of the app's own files. Any other extension gets `file`, which is a guess.
FILE_TYPES = {".js": "sourcecode.javascript", ".html": "text.html", ".json": "text.json", ".css": "text.css", ".png": "image.png"}


class Refused(Exception):
    """A request that is valid for Apple's converter but not built here yet."""


class Failed(Exception):
    pass


# ---------- PNG (stdlib) ----------

def _chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def png_write(w, h, rows):
    """rows: one bytes object of RGBA pixels per line."""
    raw = b"".join(b"\0" + r for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(raw, 6)) + _chunk(b"IEND", b""))


def png_read(data):
    """(w, h, rows of RGBA bytes) for an 8-bit RGB or RGBA PNG that is not interlaced, else None."""
    try:
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        pos, idat, hdr = 8, b"", None
        while pos < len(data):
            n, tag = struct.unpack(">I4s", data[pos:pos + 8])
            body = data[pos + 8:pos + 8 + n]
            pos += 12 + n
            if tag == b"IHDR": hdr = struct.unpack(">IIBBBBB", body)
            elif tag == b"IDAT": idat += body
            elif tag == b"IEND": break
        w, h, depth, ctype, _, _, interlace = hdr
        if depth != 8 or ctype not in (2, 6) or interlace or w < 1 or h < 1:
            return None
        bpp = 3 if ctype == 2 else 4
        raw, stride, p, prev, rows = zlib.decompress(idat), w * bpp, 0, bytearray(w * bpp), []
        for _ in range(h):
            f, cur = raw[p], bytearray(raw[p + 1:p + 1 + stride])
            p += 1 + stride
            for i in range(stride):
                a = cur[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                if f == 1: cur[i] = (cur[i] + a) & 255
                elif f == 2: cur[i] = (cur[i] + b) & 255
                elif f == 3: cur[i] = (cur[i] + ((a + b) >> 1)) & 255
                elif f == 4:
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    cur[i] = (cur[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            prev = cur
            if bpp == 3:
                rows.append(b"".join(bytes(cur[i:i + 3]) + b"\xff" for i in range(0, stride, 3)))
            else:
                rows.append(bytes(cur))
        return w, h, rows
    except Exception:
        return None


def png_scaled(img, size):
    """Nearest-neighbour copy of a decoded image as a square PNG of size x size; a solid placeholder when there is no image."""
    if img is None:
        return png_write(size, size, [bytes((24, 90, 200, 255)) * size] * size)  # a blue square when the source has no usable PNG icon: the record has no such case
    w, h, rows = img
    xs = [min(w - 1, x * w // size) for x in range(size)]
    cache, out = {}, []
    for y in range(size):
        sy = min(h - 1, y * h // size)
        if sy not in cache:
            cache[sy] = b"".join(rows[sy][i * 4:i * 4 + 4] for i in xs)
        out.append(cache[sy])
    return png_write(size, size, out)


# ---------- directory order ----------

def _crc32c(data):
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82F63B78 if crc & 1 else 0)
    return crc


def apfs_key(name):
    """The sort key of a name in an APFS folder listing: a 22-bit CRC-32C of the case-folded, decomposed name in UTF-32, then its length."""
    s = unicodedata.normalize("NFD", name.casefold())
    return ((~_crc32c(s.encode("utf-32-le")) & 0x3FFFFF) << 10) | (len(name.encode("utf-8")) + 1)


def resource_order(names):
    """The order in which the real tool lists the extension's top-level entries (file references and build files).
    One sample: the seven entries of the fixture sit in descending APFS key order in the record; a wrong rule would match by chance 1 in 5040."""
    return sorted(names, key=lambda n: (apfs_key(n), n), reverse=True)


# ---------- pbxproj writer ----------

class R:
    """A reference to an object: written as `ID /* comment */`, or as `ID` when the object has no comment."""
    def __init__(self, pbx, oid):
        self.pbx, self.id = pbx, oid

    def set(self, **fields):
        self.pbx.objs[self.id][2].update(fields)
        return self


def quote(s):
    s = str(s)
    if s and re.fullmatch(r"[A-Za-z0-9_$./]+", s):
        return s
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


class Pbx:
    """Objects are numbered in creation order. Each section lists its objects by ID, so the creation order is the line order."""
    def __init__(self):
        self.objs = {}  # id -> (isa, comment, fields)
        self.n = 0
        self.first = 0x80000000 + secrets.randbelow(0x7E000000)  # the first 8 digits count up from a random start; the sum never wraps
        self.mid = secrets.token_hex(3).upper()  # 6 digits shared by the object IDs, then 2 digits from the clock, as in the record
        self.last = "00" + secrets.token_hex(3).upper()

    def add(self, isa, comment, **fields):
        oid = f"{self.first + self.n:08X}{self.mid}{int(time.time()) & 0xFF:02X}{self.last}"
        self.n += 1
        self.objs[oid] = (isa, comment, fields)
        return R(self, oid)

    def val(self, v, ind, inline):
        t = "\t" * ind
        if isinstance(v, R):
            c = self.objs[v.id][1]
            return v.id if c is None else f"{v.id} /* {c} */"
        if isinstance(v, (list, tuple)):
            if inline: return "(" + "".join(self.val(x, ind, True) + ", " for x in v) + ")"
            return "(\n" + "".join(f"{t}\t{self.val(x, ind + 1, False)},\n" for x in v) + t + ")"
        if isinstance(v, dict):
            keys = sorted(v, key=lambda k: (k != "isa", k))
            if inline: return "{" + "".join(f"{quote(k)} = {self.val(v[k], ind, True)}; " for k in keys) + "}"
            return "{\n" + "".join(f"{t}\t{quote(k)} = {self.val(v[k], ind + 1, False)};\n" for k in keys) + t + "}"
        return quote(v)

    def text(self, root):
        o = ["// !$*UTF8*$!", "{", "\tarchiveVersion = 1;", "\tclasses = {", "\t};", f"\tobjectVersion = {OBJECT_VERSION};", "\tobjects = {"]
        for isa in sorted({x[0] for x in self.objs.values()}):
            o += ["", f"/* Begin {isa} section */"]
            for oid in sorted(i for i, x in self.objs.items() if x[0] == isa):
                _, comment, fields = self.objs[oid]
                d = {"isa": isa, **fields}
                head = oid if comment is None else f"{oid} /* {comment} */"
                inline = isa in ("PBXBuildFile", "PBXFileReference")
                o.append(f"\t\t{head} = {self.val(d, 2, inline)};")
            o.append(f"/* End {isa} section */")
        o += ["\t};", f"\trootObject = {root.id} /* Project object */;", "\tvalidationLevel = 1;", "}", ""]
        return "\n".join(o)


# ---------- templates ----------
# Swift, storyboard, HTML, JS and CSS are the record's files with the app name, the bundle ID, the user and the date replaced by @NAME@ tokens.
# They are checked against the record by selftest_convert.py.

APP_DELEGATE = r"""//
//  AppDelegate.swift
//  @APP@
//
//  Created by @USER@ on @DATE@.
//

import Cocoa

@main
class AppDelegate: NSObject, NSApplicationDelegate {

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Override point for customization after application launch.
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

}
"""

VIEW_CONTROLLER = r"""//
//  ViewController.swift
//  @APP@
//
//  Created by @USER@ on @DATE@.
//

import Cocoa
import SafariServices
import WebKit

let extensionBundleIdentifier = "@EXTID@"

class ViewController: NSViewController, WKNavigationDelegate, WKScriptMessageHandler {

    @IBOutlet var webView: WKWebView!

    override func viewDidLoad() {
        super.viewDidLoad()

        self.webView.navigationDelegate = self

        self.webView.configuration.userContentController.add(self, name: "controller")

        self.webView.loadFileURL(Bundle.main.url(forResource: "Main", withExtension: "html")!, allowingReadAccessTo: Bundle.main.resourceURL!)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        SFSafariExtensionManager.getStateOfSafariExtension(withIdentifier: extensionBundleIdentifier) { (state, error) in
            guard let state = state, error == nil else {
                // Insert code to inform the user that something went wrong.
                return
            }

            DispatchQueue.main.async {
                if #available(macOS 13, *) {
                    webView.evaluateJavaScript("show(\(state.isEnabled), true)")
                } else {
                    webView.evaluateJavaScript("show(\(state.isEnabled), false)")
                }
            }
        }
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        if (message.body as! String != "open-preferences") {
            return;
        }

        SFSafariApplication.showPreferencesForExtension(withIdentifier: extensionBundleIdentifier) { error in
            DispatchQueue.main.async {
                NSApplication.shared.terminate(nil)
            }
        }
    }

}
"""

HANDLER = r"""//
//  SafariWebExtensionHandler.swift
//  @APP@ Extension
//
//  Created by @USER@ on @DATE@.
//

import SafariServices
import os.log

class SafariWebExtensionHandler: NSObject, NSExtensionRequestHandling {

    func beginRequest(with context: NSExtensionContext) {
        let request = context.inputItems.first as? NSExtensionItem

        let profile: UUID?
        if #available(iOS 17.0, macOS 14.0, *) {
            profile = request?.userInfo?[SFExtensionProfileKey] as? UUID
        } else {
            profile = request?.userInfo?["profile"] as? UUID
        }

        let message: Any?
        if #available(iOS 15.0, macOS 11.0, *) {
            message = request?.userInfo?[SFExtensionMessageKey]
        } else {
            message = request?.userInfo?["message"]
        }

        os_log(.default, "Received message from browser.runtime.sendNativeMessage: %@ (profile: %@)", String(describing: message), profile?.uuidString ?? "none")

        let response = NSExtensionItem()
        if #available(iOS 15.0, macOS 11.0, *) {
            response.userInfo = [ SFExtensionMessageKey: [ "echo": message ] ]
        } else {
            response.userInfo = [ "message": [ "echo": message ] ]
        }

        context.completeRequest(returningItems: [ response ], completionHandler: nil)
    }

}
"""

MAIN_HTML = r"""<!DOCTYPE html>
<html>
<head>
    <meta http-equiv="Content-Type" content="text/html; charset=utf-8">
    <meta http-equiv="Content-Security-Policy" content="default-src 'self'">

    <meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no">

    <link rel="stylesheet" href="../Style.css">
    <script src="../Script.js" defer></script>
</head>
<body>
    <img src="../Icon.png" width="128" height="128" alt="@APPH@ Icon">
    <p class="state-unknown">You can turn on @APPH@’s extension in Safari Extensions preferences.</p>
    <p class="state-on">@APPH@’s extension is currently on. You can turn it off in Safari Extensions preferences.</p>
    <p class="state-off">@APPH@’s extension is currently off. You can turn it on in Safari Extensions preferences.</p>
    <button class="open-preferences">Quit and Open Safari Extensions Preferences…</button>
</body>
</html>
"""

SCRIPT_JS = r"""function show(enabled, useSettingsInsteadOfPreferences) {
    if (useSettingsInsteadOfPreferences) {
        document.getElementsByClassName('state-on')[0].innerText = "@APPJ@’s extension is currently on. You can turn it off in the Extensions section of Safari Settings.";
        document.getElementsByClassName('state-off')[0].innerText = "@APPJ@’s extension is currently off. You can turn it on in the Extensions section of Safari Settings.";
        document.getElementsByClassName('state-unknown')[0].innerText = "You can turn on @APPJ@’s extension in the Extensions section of Safari Settings.";
        document.getElementsByClassName('open-preferences')[0].innerText = "Quit and Open Safari Settings…";
    }

    if (typeof enabled === "boolean") {
        document.body.classList.toggle(`state-on`, enabled);
        document.body.classList.toggle(`state-off`, !enabled);
    } else {
        document.body.classList.remove(`state-on`);
        document.body.classList.remove(`state-off`);
    }
}

function openPreferences() {
    webkit.messageHandlers.controller.postMessage("open-preferences");
}

document.querySelector("button.open-preferences").addEventListener("click", openPreferences);
"""

STYLE_CSS = r"""* {
    -webkit-user-select: none;
    -webkit-user-drag: none;
    cursor: default;
}

:root {
    color-scheme: light dark;

    --spacing: 20px;
}

html {
    height: 100%;
}

body {
    display: flex;
    align-items: center;
    justify-content: center;
    flex-direction: column;

    gap: var(--spacing);
    margin: 0 calc(var(--spacing) * 2);
    height: 100%;

    font: -apple-system-short-body;
    text-align: center;
}

body:not(.state-on, .state-off) :is(.state-on, .state-off) {
    display: none;
}

body.state-on :is(.state-off, .state-unknown) {
    display: none;
}

body.state-off :is(.state-on, .state-unknown) {
    display: none;
}

button {
    font-size: 1em;
}
"""

STORYBOARD = r"""<?xml version="1.0" encoding="UTF-8"?>
<document type="com.apple.InterfaceBuilder3.Cocoa.Storyboard.XIB" version="3.0" toolsVersion="19085" targetRuntime="MacOSX.Cocoa" propertyAccessControl="none" useAutolayout="YES" initialViewController="B8D-0N-5wS">
    <dependencies>
        <plugIn identifier="com.apple.InterfaceBuilder.CocoaPlugin" version="19085"/>
        <plugIn identifier="com.apple.WebKit2IBPlugin" version="19085"/>
        <capability name="documents saved in the Xcode 8 format" minToolsVersion="8.0"/>
    </dependencies>
    <scenes>
        <!--Application-->
        <scene sceneID="JPo-4y-FX3">
            <objects>
                <application id="hnw-xV-0zn" sceneMemberID="viewController">
                    <menu key="mainMenu" title="Main Menu" systemMenu="main" id="AYu-sK-qS6">
                        <items>
                            <menuItem title="@APPX@" id="1Xt-HY-uBw">
                                <modifierMask key="keyEquivalentModifierMask"/>
                                <menu key="submenu" title="@APPX@" systemMenu="apple" id="uQy-DD-JDr">
                                    <items>
                                        <menuItem title="About @APPX@" id="5kV-Vb-QxS">
                                            <modifierMask key="keyEquivalentModifierMask"/>
                                            <connections>
                                                <action selector="orderFrontStandardAboutPanel:" target="Ady-hI-5gd" id="Exp-CZ-Vem"/>
                                            </connections>
                                        </menuItem>
                                        <menuItem isSeparatorItem="YES" id="VOq-y0-SEH"/>
                                        <menuItem title="Hide @APPX@" keyEquivalent="h" id="Olw-nP-bQN">
                                            <connections>
                                                <action selector="hide:" target="Ady-hI-5gd" id="PnN-Uc-m68"/>
                                            </connections>
                                        </menuItem>
                                        <menuItem title="Hide Others" keyEquivalent="h" id="Vdr-fp-XzO">
                                            <modifierMask key="keyEquivalentModifierMask" option="YES" command="YES"/>
                                            <connections>
                                                <action selector="hideOtherApplications:" target="Ady-hI-5gd" id="VT4-aY-XCT"/>
                                            </connections>
                                        </menuItem>
                                        <menuItem title="Show All" id="Kd2-mp-pUS">
                                            <modifierMask key="keyEquivalentModifierMask"/>
                                            <connections>
                                                <action selector="unhideAllApplications:" target="Ady-hI-5gd" id="Dhg-Le-xox"/>
                                            </connections>
                                        </menuItem>
                                        <menuItem isSeparatorItem="YES" id="kCx-OE-vgT"/>
                                        <menuItem title="Quit @APPX@" keyEquivalent="q" id="4sb-4s-VLi">
                                            <connections>
                                                <action selector="terminate:" target="Ady-hI-5gd" id="Te7-pn-YzF"/>
                                            </connections>
                                        </menuItem>
                                    </items>
                                </menu>
                            </menuItem>
                            <menuItem title="Help" id="wpr-3q-Mcd">
                                <modifierMask key="keyEquivalentModifierMask"/>
                                <menu key="submenu" title="Help" systemMenu="help" id="F2S-fz-NVQ">
                                    <items>
                                        <menuItem title="@APPX@ Help" keyEquivalent="?" id="FKE-Sm-Kum">
                                            <connections>
                                                <action selector="showHelp:" target="Ady-hI-5gd" id="y7X-2Q-9no"/>
                                            </connections>
                                        </menuItem>
                                    </items>
                                </menu>
                            </menuItem>
                        </items>
                    </menu>
                    <connections>
                        <outlet property="delegate" destination="Voe-Tx-rLC" id="PrD-fu-P6m"/>
                    </connections>
                </application>
                <customObject id="Voe-Tx-rLC" customClass="AppDelegate" customModuleProvider="target"/>
                <customObject id="YLy-65-1bz" customClass="NSFontManager"/>
                <customObject id="Ady-hI-5gd" userLabel="First Responder" customClass="NSResponder" sceneMemberID="firstResponder"/>
            </objects>
            <point key="canvasLocation" x="76" y="-134"/>
        </scene>
        <!--Window Controller-->
        <scene sceneID="R2V-B0-nI4">
            <objects>
                <windowController showSeguePresentationStyle="single" id="B8D-0N-5wS" sceneMemberID="viewController">
                    <window key="window" title="@APPX@" allowsToolTipsWhenApplicationIsInactive="NO" autorecalculatesKeyViewLoop="NO" restorable="NO" releasedWhenClosed="NO" animationBehavior="default" id="IQv-IB-iLA">
                        <windowStyleMask key="styleMask" titled="YES" closable="YES"/>
                        <windowCollectionBehavior key="collectionBehavior" fullScreenNone="YES"/>
                        <rect key="contentRect" x="196" y="240" width="425" height="325"/>
                        <rect key="screenRect" x="0.0" y="0.0" width="1680" height="1027"/>
                        <connections>
                            <outlet property="delegate" destination="B8D-0N-5wS" id="98r-iN-zZc"/>
                        </connections>
                    </window>
                    <connections>
                        <segue destination="XfG-lQ-9wD" kind="relationship" relationship="window.shadowedContentViewController" id="cq2-FE-JQM"/>
                    </connections>
                </windowController>
                <customObject id="Oky-zY-oP4" userLabel="First Responder" customClass="NSResponder" sceneMemberID="firstResponder"/>
            </objects>
            <point key="canvasLocation" x="75" y="250"/>
        </scene>
        <!--View Controller-->
        <scene sceneID="hIz-AP-VOD">
            <objects>
                <viewController id="XfG-lQ-9wD" customClass="ViewController" customModuleProvider="target" sceneMemberID="viewController">
                    <view key="view" id="m2S-Jp-Qdl">
                        <rect key="frame" x="0.0" y="0.0" width="425" height="325"/>
                        <autoresizingMask key="autoresizingMask"/>
                        <subviews>
                            <wkWebView wantsLayer="YES" fixedFrame="YES" translatesAutoresizingMaskIntoConstraints="NO" id="eOr-cG-IQY">
                                <rect key="frame" x="0.0" y="0.0" width="425" height="325"/>
                                <autoresizingMask key="autoresizingMask" widthSizable="YES" heightSizable="YES"/>
                                <wkWebViewConfiguration key="configuration">
                                    <audiovisualMediaTypes key="mediaTypesRequiringUserActionForPlayback" none="YES"/>
                                    <wkPreferences key="preferences"/>
                                </wkWebViewConfiguration>
                            </wkWebView>
                        </subviews>
                    </view>
                    <connections>
                        <outlet property="webView" destination="eOr-cG-IQY" id="GFe-mU-dBY"/>
                    </connections>
                </viewController>
                <customObject id="rPt-NT-nkU" userLabel="First Responder" customClass="NSResponder" sceneMemberID="firstResponder"/>
            </objects>
            <point key="canvasLocation" x="75" y="655"/>
        </scene>
    </scenes>
</document>
"""

HELP_TEXT = r'''This tool will package your Web Extension into an app that can be built and run in Safari and distributed through the App Store. It will generate a default Xcode project based on the manifest.json file.

Usage: safari-web-extension-packager [options] [path/to/web-extension]

Options:
    --project-location    The location to put the created Xcode project.
    --rebuild-project     The location of an existing Safari Web Extension Xcode project to rebuild with different options or platforms.
    --app-name            The name of the generated app.
    --bundle-identifier   The bundle identifier for the generated app.
    --swift               Use Swift in the generated app.
    --objc                Use Objective-C in the generated app.
    --ios-only            Create an iOS only project.
    --macos-only          Create a macOS only project.

Additional flags:
    --copy-resources   Copy the extension files to the generated project. If not specified, the project will reference the original extension files.
    --no-open          Do not open the generated Xcode project when complete.
    --no-prompt        Do not show the confirmation prompt.
    --force            Force overwriting the output directory if it exists.
    --help             Print this help text.

'''


WORKSPACE = """<?xml version="1.0" encoding="UTF-8"?>
<Workspace
   version = "1.0">
   <FileRef
      location = "self:">
   </FileRef>
</Workspace>
"""


def fill(t, **kw):
    for k, v in kw.items():
        t = t.replace("@" + k + "@", v)
    return t


def apple_json(d, newline=True):
    """Asset catalogue style: `"key" : value`, two spaces, keys in the given order."""
    return json.dumps(d, indent=2, separators=(",", " : "), ensure_ascii=False) + ("\n" if newline else "")


# ---------- the project ----------

def project_settings(debug):
    s = {
        "ALWAYS_SEARCH_USER_PATHS": "NO",
        "ASSETCATALOG_COMPILER_GENERATE_SWIFT_ASSET_SYMBOL_EXTENSIONS": "YES",
        "CLANG_ANALYZER_NONNULL": "YES",
        "CLANG_ANALYZER_NUMBER_OBJECT_CONVERSION": "YES_AGGRESSIVE",
        "CLANG_CXX_LANGUAGE_STANDARD": "gnu++20",
        "CLANG_ENABLE_MODULES": "YES",
        "CLANG_ENABLE_OBJC_ARC": "YES",
        "CLANG_ENABLE_OBJC_WEAK": "YES",
        "CLANG_WARN_BLOCK_CAPTURE_AUTORELEASING": "YES",
        "CLANG_WARN_BOOL_CONVERSION": "YES",
        "CLANG_WARN_COMMA": "YES",
        "CLANG_WARN_CONSTANT_CONVERSION": "YES",
        "CLANG_WARN_DEPRECATED_OBJC_IMPLEMENTATIONS": "YES",
        "CLANG_WARN_DIRECT_OBJC_ISA_USAGE": "YES_ERROR",
        "CLANG_WARN_DOCUMENTATION_COMMENTS": "YES",
        "CLANG_WARN_EMPTY_BODY": "YES",
        "CLANG_WARN_ENUM_CONVERSION": "YES",
        "CLANG_WARN_INFINITE_RECURSION": "YES",
        "CLANG_WARN_INT_CONVERSION": "YES",
        "CLANG_WARN_NON_LITERAL_NULL_CONVERSION": "YES",
        "CLANG_WARN_OBJC_IMPLICIT_RETAIN_SELF": "YES",
        "CLANG_WARN_OBJC_LITERAL_CONVERSION": "YES",
        "CLANG_WARN_OBJC_ROOT_CLASS": "YES_ERROR",
        "CLANG_WARN_QUOTED_INCLUDE_IN_FRAMEWORK_HEADER": "YES",
        "CLANG_WARN_RANGE_LOOP_ANALYSIS": "YES",
        "CLANG_WARN_STRICT_PROTOTYPES": "YES",
        "CLANG_WARN_SUSPICIOUS_MOVE": "YES",
        "CLANG_WARN_UNGUARDED_AVAILABILITY": "YES_AGGRESSIVE",
        "CLANG_WARN_UNREACHABLE_CODE": "YES",
        "CLANG_WARN__DUPLICATE_METHOD_MATCH": "YES",
        "COPY_PHASE_STRIP": "NO",
        "DEBUG_INFORMATION_FORMAT": "dwarf" if debug else "dwarf-with-dsym",
        "ENABLE_STRICT_OBJC_MSGSEND": "YES",
        "ENABLE_USER_SCRIPT_SANDBOXING": "YES",
        "GCC_C_LANGUAGE_STANDARD": "gnu17",
        "GCC_NO_COMMON_BLOCKS": "YES",
        "GCC_WARN_64_TO_32_BIT_CONVERSION": "YES",
        "GCC_WARN_ABOUT_RETURN_TYPE": "YES_ERROR",
        "GCC_WARN_UNDECLARED_SELECTOR": "YES",
        "GCC_WARN_UNINITIALIZED_AUTOS": "YES_AGGRESSIVE",
        "GCC_WARN_UNUSED_FUNCTION": "YES",
        "GCC_WARN_UNUSED_VARIABLE": "YES",
        "LOCALIZATION_PREFERS_STRING_CATALOGS": "YES",
        "MACOSX_DEPLOYMENT_TARGET": PROJECT_DEPLOYMENT_TARGET,
        "MTL_FAST_MATH": "YES",
        "SDKROOT": "macosx",
    }
    if debug:
        s.update({"ENABLE_TESTABILITY": "YES", "GCC_DYNAMIC_NO_PIC": "NO", "GCC_OPTIMIZATION_LEVEL": "0",
                  "GCC_PREPROCESSOR_DEFINITIONS": ["DEBUG=1", "$(inherited)"], "MTL_ENABLE_DEBUG_INFO": "INCLUDE_SOURCE",
                  "ONLY_ACTIVE_ARCH": "YES", "SWIFT_ACTIVE_COMPILATION_CONDITIONS": "DEBUG $(inherited)", "SWIFT_OPTIMIZATION_LEVEL": "-Onone"})
    else:
        s.update({"ENABLE_NS_ASSERTIONS": "NO", "MTL_ENABLE_DEBUG_INFO": "NO", "SWIFT_COMPILATION_MODE": "wholemodule"})
    return s


def target_settings(name, ext, bundle_id):
    """The target-level settings of the record. The same for Debug and Release."""
    s = {
        "CODE_SIGN_STYLE": "Automatic",
        "CURRENT_PROJECT_VERSION": "1",
        "ENABLE_APP_SANDBOX": "YES",
        "ENABLE_HARDENED_RUNTIME": "YES",
        "ENABLE_USER_SELECTED_FILES": "readonly",
        "GENERATE_INFOPLIST_FILE": "YES",
        "INFOPLIST_KEY_NSHumanReadableCopyright": "",
        "MARKETING_VERSION": "1.0",
        "PRODUCT_BUNDLE_IDENTIFIER": bundle_id,
        "PRODUCT_NAME": "$(TARGET_NAME)",
        "STRING_CATALOG_GENERATE_SYMBOLS": "YES",
        "SWIFT_APPROACHABLE_CONCURRENCY": "YES",
        "SWIFT_EMIT_LOC_STRINGS": "YES",
        "SWIFT_UPCOMING_FEATURE_MEMBER_IMPORT_VISIBILITY": "YES",
        "SWIFT_VERSION": "5.0",
    }
    if ext:
        s.update({"INFOPLIST_FILE": f"{name} Extension/Info.plist", "INFOPLIST_KEY_CFBundleDisplayName": f"{name} Extension",
                  "LD_RUNPATH_SEARCH_PATHS": ["$(inherited)", "@executable_path/../Frameworks", "@executable_path/../../../../Frameworks"],
                  "MACOSX_DEPLOYMENT_TARGET": EXTENSION_DEPLOYMENT_TARGET, "OTHER_LDFLAGS": ["-framework", "SafariServices"], "SKIP_INSTALL": "YES"})
    else:
        s.update({"ASSETCATALOG_COMPILER_APPICON_NAME": "AppIcon", "ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME": "AccentColor",
                  "COMBINE_HIDPI_IMAGES": "YES", "ENABLE_OUTGOING_NETWORK_CONNECTIONS": "YES",
                  "INFOPLIST_FILE": f"{name}/Info.plist", "INFOPLIST_KEY_CFBundleDisplayName": name,
                  "INFOPLIST_KEY_NSMainStoryboardFile": "Main", "INFOPLIST_KEY_NSPrincipalClass": "NSApplication",
                  "INFOPLIST_KEY_NSViewGestureRecognizerIsExclusive": "NO",
                  "LD_RUNPATH_SEARCH_PATHS": ["$(inherited)", "@executable_path/../Frameworks"],
                  "OTHER_LDFLAGS": ["-framework", "SafariServices", "-framework", "WebKit"], "REGISTER_APP_GROUPS": "YES",
                  "SWIFT_DEFAULT_ACTOR_ISOLATION": "MainActor"})
    return s


def file_type(entry, is_dir):
    return "folder" if is_dir else FILE_TYPES.get(os.path.splitext(entry)[1].lower(), "file")


def build_pbxproj(name, bundle_id, entries):
    """entries: [(name, is_dir)] of the extension folder's top level, in the real tool's order. Returns pbxproj text.
    The objects are created in the order of the record, because every section lists its objects by ID."""
    ext_name = name + " Extension"
    p = Pbx()
    g_main = p.add("PBXGroup", None)
    proj = p.add("PBXProject", "Project object")
    cl_proj = p.add("XCConfigurationList", 'Build configuration list for PBXProject "%s"' % name)
    app_src = p.add("PBXSourcesBuildPhase", "Sources")
    app_fw = p.add("PBXFrameworksBuildPhase", "Frameworks")
    app_res = p.add("PBXResourcesBuildPhase", "Resources")
    t_app = p.add("PBXNativeTarget", name)
    prod_app = p.add("PBXFileReference", name + ".app", explicitFileType="wrapper.application", includeInIndex=0, path=name + ".app", sourceTree="BUILT_PRODUCTS_DIR")
    g_prod = p.add("PBXGroup", "Products")
    g_app = p.add("PBXGroup", name)

    def ref(fname, ftype):
        return p.add("PBXFileReference", fname, lastKnownFileType=ftype, path=fname, sourceTree="<group>")

    def bf(r, phase):
        return p.add("PBXBuildFile", f"{p.objs[r.id][1]} in {phase}", fileRef=r)

    def base_ref(fname, ftype):
        return p.add("PBXFileReference", "Base", lastKnownFileType=ftype, name="Base", path="Base.lproj/" + fname, sourceTree="<group>")

    f_delegate = ref("AppDelegate.swift", "sourcecode.swift")
    b_delegate = bf(f_delegate, "Sources")
    g_app_res = p.add("PBXGroup", "Resources")
    v_html = p.add("PBXVariantGroup", "Main.html")
    f_html = base_ref("Main.html", "text.html")
    b_html = bf(v_html, "Resources")
    f_icon = ref("Icon.png", "image.png")
    b_icon = bf(f_icon, "Resources")
    f_css = ref("Style.css", "text.css")
    b_css = bf(f_css, "Resources")
    f_js = ref("Script.js", "sourcecode.javascript")
    b_js = bf(f_js, "Resources")
    f_vc = ref("ViewController.swift", "sourcecode.swift")
    b_vc = bf(f_vc, "Sources")
    v_sb = p.add("PBXVariantGroup", "Main.storyboard")
    f_sb = base_ref("Main.storyboard", "file.storyboard")
    b_sb = bf(v_sb, "Resources")
    f_assets = ref("Assets.xcassets", "folder.assetcatalog")
    b_assets = bf(f_assets, "Resources")
    f_info = ref("Info.plist", "text.plist.xml")
    ext_src = p.add("PBXSourcesBuildPhase", "Sources")
    ext_fw = p.add("PBXFrameworksBuildPhase", "Frameworks")
    ext_res = p.add("PBXResourcesBuildPhase", "Resources")
    t_ext = p.add("PBXNativeTarget", ext_name)
    prod_ext = p.add("PBXFileReference", ext_name + ".appex", explicitFileType="wrapper.app-extension", includeInIndex=0, path=ext_name + ".appex", sourceTree="BUILT_PRODUCTS_DIR")
    embed_file = p.add("PBXBuildFile", f"{ext_name}.appex in Embed Foundation Extensions", fileRef=prod_ext, settings={"ATTRIBUTES": ["RemoveHeadersOnCopy"]})
    proxy = p.add("PBXContainerItemProxy", "PBXContainerItemProxy")
    dep = p.add("PBXTargetDependency", "PBXTargetDependency")
    g_ext = p.add("PBXGroup", ext_name)
    f_handler = ref("SafariWebExtensionHandler.swift", "sourcecode.swift")
    b_handler = bf(f_handler, "Sources")
    f_ext_info = ref("Info.plist", "text.plist.xml")

    def configs(desc):
        return [p.add("XCBuildConfiguration", f"{c} configuration for {desc}", name=c) for c in ("Debug", "Release")]

    proj_desc, ext_desc, app_desc = (f'PBXProject "{name}"', f'PBXNativeTarget "{ext_name}"', f'PBXNativeTarget "{name}"')
    proj_cfgs = configs(proj_desc)
    cl_ext = p.add("XCConfigurationList", "Build configuration list for " + ext_desc)
    ext_cfgs = configs(ext_desc)
    embed = p.add("PBXCopyFilesBuildPhase", "Embed Foundation Extensions")
    cl_app = p.add("XCConfigurationList", "Build configuration list for " + app_desc)
    app_cfgs = configs(app_desc)
    g_ext_res = p.add("PBXGroup", "Resources")
    refs = [p.add("PBXFileReference", n, lastKnownFileType=file_type(n, d), name=n, path="Resources/" + n, sourceTree="<group>") for n, d in entries]
    files = [p.add("PBXBuildFile", f"{n} in Resources", fileRef=r) for (n, _), r in zip(entries, refs)]

    # now the fields
    g_main.set(children=[g_app, g_ext, g_prod], sourceTree="<group>")
    g_prod.set(children=[prod_app, prod_ext], name="Products", sourceTree="<group>")
    g_app.set(children=[f_delegate, f_vc, v_sb, f_assets, f_info, g_app_res], path=name, sourceTree="<group>")
    g_app_res.set(children=[v_html, f_icon, f_css, f_js], path="Resources", sourceTree="<group>")
    v_html.set(children=[f_html], name="Main.html", sourceTree="<group>")
    v_sb.set(children=[f_sb], name="Main.storyboard", sourceTree="<group>")
    g_ext.set(children=[g_ext_res, f_handler, f_ext_info], path=ext_name, sourceTree="<group>")
    g_ext_res.set(children=refs, name="Resources", path=ext_name, sourceTree="SOURCE_ROOT")
    app_src.set(files=[b_vc, b_delegate])
    app_fw.set(files=[])
    app_res.set(files=[b_icon, b_sb, b_js, b_html, b_assets, b_css])  # the record's order
    ext_src.set(files=[b_handler])
    ext_fw.set(files=[])
    ext_res.set(files=sorted(files, key=lambda b: RESOURCE_PHASE_SORT(p.objs[b.id][1][:-len(" in Resources")])))
    embed.set(dstPath="", dstSubfolder="PlugIns", files=[embed_file], name="Embed Foundation Extensions")
    proxy.set(containerPortal=proj, proxyType=1, remoteGlobalIDString=t_ext.id, remoteInfo=ext_name)
    dep.set(target=t_ext, targetProxy=proxy)
    for cfgs, fn in ((proj_cfgs, lambda d: project_settings(d)), (ext_cfgs, lambda d: target_settings(name, True, bundle_id + ".Extension")),
                     (app_cfgs, lambda d: target_settings(name, False, bundle_id))):
        for c, dbg in zip(cfgs, (True, False)):
            c.set(buildSettings=fn(dbg))
    for cl, cfgs in ((cl_proj, proj_cfgs), (cl_ext, ext_cfgs), (cl_app, app_cfgs)):
        cl.set(buildConfigurations=cfgs, defaultConfigurationName="Release")
    t_app.set(buildConfigurationList=cl_app, buildPhases=[app_src, app_fw, app_res, embed], buildRules=[], dependencies=[dep],
              name=name, productName=name, productReference=prod_app, productType="com.apple.product-type.application")
    t_ext.set(buildConfigurationList=cl_ext, buildPhases=[ext_src, ext_fw, ext_res], buildRules=[],
              name=ext_name, productName=ext_name, productReference=prod_ext, productType="com.apple.product-type.app-extension")
    attrs = {"BuildIndependentTargetsInParallel": 1, "LastSwiftUpdateCheck": TOOLS_VERSION, "LastUpgradeCheck": TOOLS_VERSION,
             "TargetAttributes": {t_app.id: {"CreatedOnToolsVersion": CONVERTER_VERSION}, t_ext.id: {"CreatedOnToolsVersion": CONVERTER_VERSION}}}
    proj.set(attributes=attrs, buildConfigurationList=cl_proj, developmentRegion="en", hasScannedForEncodings=0, knownRegions=["en", "Base"],
             mainGroup=g_main, minimizedProjectReferenceProxies=1, preferredProjectObjectVersion=PREFERRED_OBJECT_VERSION, productRefGroup=g_prod,
             projectDirPath="", projectRoot="", targets=[t_app, t_ext])
    return p.text(proj)


def icon_assets(src, manifest):
    """The source's largest manifest icon, when it is a PNG. Returns (the icon file's bytes or None, the decoded image or None)."""
    icons = manifest.get("icons") or {}
    best = None
    for k, v in icons.items():
        if isinstance(v, str) and str(k).isdigit() and (best is None or int(k) > best[0]):
            best = (int(k), v)
    if best:
        path = os.path.join(src, *best[1].split("/"))
        if os.path.isfile(path):
            data = open(path, "rb").read()
            if data[:8] == b"\x89PNG\r\n\x1a\n":
                return data, png_read(data)
    return None, None


def unsupported_keys(manifest):
    """The keys of UNSUPPORTED_KEYS found anywhere in the manifest, in the order of first sight."""
    found = []

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k in UNSUPPORTED_KEYS and k not in found:
                    found.append(k)
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(manifest)
    return found


def generate(src, name, bundle_id, manifest):
    """Returns {relative path: bytes} for the whole OUT/NAME folder."""
    ext_name = name + " Extension"
    files = {}
    resources = {}
    for d, dirs, fs in os.walk(src):
        dirs.sort()
        for f in sorted(fs):
            full = os.path.join(d, f)
            resources[os.path.relpath(full, src).replace(os.sep, "/")] = open(full, "rb").read()
    top = resource_order(os.listdir(src))
    pbx = build_pbxproj(name, bundle_id, [(n, os.path.isdir(os.path.join(src, n))) for n in top])
    xp = f"{name}.xcodeproj"
    files[f"{xp}/project.pbxproj"] = pbx.encode("utf-8")
    files[f"{xp}/project.xcworkspace/contents.xcworkspacedata"] = WORKSPACE.encode("utf-8")
    sub = dict(APP=name, APPH=html.escape(name), APPX=html.escape(name, quote=True), APPJ=json.dumps(name, ensure_ascii=False)[1:-1],
               EXTID=bundle_id + ".Extension", USER=getpass.getuser(), DATE=time.strftime("%d/%m/%Y"))
    a = name + "/"
    files[a + "AppDelegate.swift"] = fill(APP_DELEGATE, **sub).encode()
    files[a + "ViewController.swift"] = fill(VIEW_CONTROLLER, **sub).encode()
    files[a + "Base.lproj/Main.storyboard"] = fill(STORYBOARD, **sub).encode()
    files[a + "Info.plist"] = plistlib.dumps({"SFSafariWebExtensionConverterVersion": CONVERTER_VERSION}, sort_keys=False)
    files[a + "Resources/Base.lproj/Main.html"] = fill(MAIN_HTML, **sub).encode()
    files[a + "Resources/Script.js"] = fill(SCRIPT_JS, **sub).encode()
    files[a + "Resources/Style.css"] = fill(STYLE_CSS, **sub).encode()
    icon_bytes, icon_img = icon_assets(src, manifest)
    files[a + "Resources/Icon.png"] = icon_bytes or png_scaled(None, 128)  # a byte copy of the largest icon, as in the record
    ax = a + "Assets.xcassets/"
    info = {"author": "xcode", "version": 1}
    files[ax + "Contents.json"] = apple_json({"info": info}).encode()
    files[ax + "AccentColor.colorset/Contents.json"] = apple_json({"colors": [{"idiom": "universal"}], "info": info}).encode()
    imgs, scaled = [], {}
    for size, scale in APP_ICON_SIZES:
        px = size * scale
        fn = f"mac-icon-{size}@{scale}x.png"
        if px not in scaled: scaled[px] = png_scaled(icon_img, px)  # the same pixel size gives the same bytes: 16@2x = 32@1x and so on
        files[ax + "AppIcon.appiconset/" + fn] = scaled[px]
        imgs.append({"size": f"{size}x{size}", "idiom": "mac", "filename": fn, "scale": f"{scale}x"})
    files[ax + "AppIcon.appiconset/Contents.json"] = apple_json({"images": imgs, "info": {"version": 1, "author": "xcode"}}, newline=False).encode()  # no final newline in the record
    files[ax + "LargeIcon.imageset/Contents.json"] = apple_json({"images": [{"idiom": "universal", "scale": f"{n}x"} for n in (1, 2, 3)], "info": info}).encode()
    # the extension
    e = ext_name + "/"
    files[e + "SafariWebExtensionHandler.swift"] = fill(HANDLER, **sub).encode()
    files[e + "Info.plist"] = plistlib.dumps({"NSExtension": {"NSExtensionPointIdentifier": "com.apple.Safari.web-extension",
                                                               "NSExtensionPrincipalClass": "$(PRODUCT_MODULE_NAME).SafariWebExtensionHandler"}}, sort_keys=False)
    for rel, data in resources.items():  # --copy-resources
        files[e + "Resources/" + rel] = data
    return files


def write_tree(root, files):
    for rel in sorted(files):
        p = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(files[rel])
        os.chmod(p, 0o644)


# ---------- command line ----------

class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write(f"convert.py: error: {message}\n")
        sys.exit(2)


def parse(argv):
    ap = Parser(prog="convert.py", allow_abbrev=False, add_help=False,
                description="A Linux stand-in for xcrun safari-web-extension-converter (macOS, Swift, --copy-resources).")
    ap.add_argument("src", metavar="SRC", nargs="?", help="the web extension folder")
    ap.add_argument("--project-location", metavar="DIR", default=None, help="where the project folder goes (default: the current directory)")
    ap.add_argument("--rebuild-project", metavar="DIR", default=None, help="refused: not supported yet")
    ap.add_argument("--app-name", metavar="NAME", default=None)
    ap.add_argument("--bundle-identifier", metavar="ID", default=None)
    ap.add_argument("--macos-only", action="store_true")
    ap.add_argument("--ios-only", action="store_true", help="refused: not supported yet")
    ap.add_argument("--swift", action="store_true")
    ap.add_argument("--objc", action="store_true", help="refused: not supported yet")
    ap.add_argument("--no-open", action="store_true", help="accepted; this tool never opens Xcode")
    ap.add_argument("--no-prompt", action="store_true", help="accepted; this tool never asks")
    ap.add_argument("--copy-resources", action="store_true")
    ap.add_argument("--force", action="store_true", help="replace OUT/NAME when it exists")
    ap.add_argument("--help", action="store_true", help="print Apple's help text")
    return ap.parse_args(argv)


def inside(child, parent):
    c, p = os.path.realpath(child), os.path.realpath(parent)
    return c == p or c.startswith(p + os.sep)


def convert(a):
    """Writes the project. Returns the lines for stdout."""
    if a.rebuild_project:
        raise Refused("--rebuild-project is not supported yet")
    if a.ios_only:
        raise Refused("--ios-only is not supported yet: only the macOS Swift project is written")
    if a.objc:
        raise Refused("--objc is not supported yet: only the Swift project is written")
    if not a.macos_only:
        raise Refused("a run without --macos-only is not supported yet: pass --macos-only (an iOS target is not written)")
    if not a.copy_resources:
        raise Refused("a run without --copy-resources is not supported yet: pass --copy-resources")
    src = a.src
    if not src:
        raise Failed("no web extension folder given")
    if not os.path.isdir(src):
        raise Failed(f"'{src}' is not a folder")
    mpath = os.path.join(src, "manifest.json")
    if not os.path.isfile(mpath):
        raise Failed(f"no manifest.json in '{src}'")
    try:
        manifest = json.load(open(mpath, encoding="utf-8"))
    except ValueError as e:
        raise Failed(f"manifest.json is not valid JSON: {e}")
    if not isinstance(manifest, dict):
        raise Failed("manifest.json is not a JSON object")
    name = a.app_name
    if not name:
        n = manifest.get("name")
        name = n if isinstance(n, str) and n and not n.startswith("__MSG_") else os.path.basename(os.path.abspath(src))
    if not name.strip() or name in (".", "..") or re.search(r"[/\\\x00-\x1f]", name) or name != name.strip():
        raise Failed(f"'{name}' is not a usable app name")
    bid = a.bundle_identifier or "com.yourcompany." + re.sub(r"[^A-Za-z0-9-]", "-", name)  # inferred: the default is not in the record
    if not re.fullmatch(r"[A-Za-z0-9.-]+", bid):
        raise Failed(f"'{bid}' is not a usable bundle identifier (letters, digits, '.' and '-')")
    out = os.path.abspath(a.project_location or os.getcwd())
    target = os.path.join(out, name)
    if inside(out, src):
        raise Failed("the project location is inside the extension folder")
    if inside(src, target):
        raise Failed("the extension folder is inside the project folder that --force would replace")
    if os.path.lexists(target):
        if not a.force:
            raise Failed(f"'{target}' already exists: pass --force to replace it")
        if os.path.isdir(target) and not os.path.islink(target):
            shutil.rmtree(target)
        else:
            os.remove(target)
    files = generate(src, name, bid, manifest)
    write_tree(target, files)
    lines = [f"Xcode Project Location: {out}", f"App Name: {name}", f"App Bundle Identifier: {bid}", "Platform: macOS", "Language: Swift"]
    keys = unsupported_keys(manifest)
    if keys:
        lines.append("Warning: The following keys in your manifest.json are not supported by your current version of Safari. "
                     "If these are critical to your extension, you should review your code to see if you need to make changes to support Safari:")
        lines += ["\t" + k for k in keys]
    return lines


def main(argv):
    a = parse(argv)
    if a.help:
        sys.stdout.write(HELP_TEXT)
        return 0
    try:
        lines = convert(a)
    except Refused as e:
        sys.stderr.write(f"convert.py: {e}\n")
        return 3
    except Failed as e:
        sys.stderr.write(f"convert.py: error: {e}\n")
        return 1
    except OSError as e:
        sys.stderr.write(f"convert.py: error: {e}\n")
        return 1
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
