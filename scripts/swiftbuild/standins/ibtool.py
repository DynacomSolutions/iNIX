#!/usr/bin/env python3 -I
"""Linux `ibtool` stand-in for Swift Build (3.INIX-078), backed by the compilers in scripts/ib. It writes what ibtool 27.0 writes, the version that --version reports.

Invocation Swift Build 6.4.1 makes for a XIB (IBCompiler.xcspec):
  ibtool [--errors] [--warnings] [--notices] [--module M] [--auto-activate-custom-fonts] [--target-device D]... [--minimum-deployment-target V]
         [--platform P] --output-partial-info-plist PLIST --output-format human-readable-text --compile OUT.nib IN.xib
Documents and their compilers:
  iOS, tvOS and visionOS storyboards and XIBs: xib2nib.py. visionOS has no document type of its own: ibtool compiles iOS documents for it, to the same nibs (mo-hmukin).
  macOS storyboards and XIBs: aksb.py and appkit.py (`--platform macosx`, or the document's own type, since Swift Build may pass none; 4.INIX-618, mo-hmukin). The layout of the
    windows is solved again, as ibtool does. ibtool draws random UUIDs for controllers without an identifier and a random order for some connections, and so does this.
  WatchKit storyboards: watchsb.py.
A storyboard compiles directly (`--compile OUT.storyboardc IN.storyboard`, 3.INIX-134, scripts/capacitor/build.py) or in Swift Build's two steps (`--compilation-directory DIR IN.storyboard`,
then `--link DEST DIR/IN.storyboardc`, 3.INIX-537). A compiler rejects what was not measured against ibtool with `IN: error: ...`, and nothing is ever written for such an input, so a missing
.nib cannot hide behind a successful exit status. --flatten NO is rejected explicitly.
"""
import os, plistlib, struct, sys
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "../../ib")]
from common import die, parse_args, VERSION_XML
os.environ.setdefault("INIX_IB_XCODE", "27")  # before the compilers are imported: they know Xcode 26.0 and 27.0

UIKIT = ("iphoneos", "iphonesimulator", "appletvos", "appletvsimulator", "xros", "xrsimulator")
VISION_WARNING = "Compiling Interface Builder products for visionOS will not be supported in a future version of Xcode."

VALUED = {"--compile", "--link", "--output-format", "--output-partial-info-plist", "--module", "--target-device", "--minimum-deployment-target", "--platform",
          "--plugin", "--plugin-dir", "--companion-strings-file", "--cocoatouch-compiler-mode", "--compilation-directory", "--flatten"}
FLAGS = {"--auto-activate-custom-fonts", "--errors", "--warnings", "--notices", "--version", "--use-nibkeyedarchiver-for-macos"}


def document_type(path):
    """The document's type attribute: the platform a document is for, whatever the arguments say. Unreadable documents are left to the compilers' own errors."""
    import xml.etree.ElementTree as ET
    try: return ET.parse(path).getroot().get("type", "")
    except (ET.ParseError, OSError): return ""


def compile_watch(src, out, one):
    """Swift Build's first step for a WatchKit storyboard: DIR/Interface.storyboardc/Interface.plist (and Interface-notification.plist with a notification
    controller), the deprecation warning and an empty partial plist."""
    import watchsb
    try: data = watchsb.compile_storyboard(open(src, encoding="utf-8").read(), one("--module"))
    except watchsb.NotificationError as e:
        die(f"{src}:{e.element}" if e.element else src, e)
    except (ValueError, KeyError, SyntaxError, AttributeError, OSError, RecursionError, OverflowError, ZeroDivisionError, struct.error) as e:
        die(src, f"cannot compile this WatchKit storyboard with the Linux ibtool stand-in (scripts/ib/watchsb.py): {type(e).__name__}: {e}")
    os.makedirs(out, exist_ok=True)
    for name, b in data.items(): open(os.path.join(out, name), "wb").write(b)
    if one("--output-partial-info-plist"): open(one("--output-partial-info-plist"), "wb").write(watchsb.PARTIAL)
    print(f"/* com.apple.ibtool.document.warnings */\n{os.path.abspath(src)}:global: warning: {watchsb.WARNING} [7]")
    return 0


def link_watch(sc, dest):
    """A compiled WatchKit storyboard links to DEST[/X.lproj]/Interface.plist (and Interface-notification.plist), each read and written again; nothing is printed."""
    import watchsb
    parent = os.path.basename(os.path.dirname(os.path.abspath(sc)))
    d = os.path.join(dest, parent) if parent.endswith(".lproj") else dest
    os.makedirs(d, exist_ok=True)
    for name in ("Interface.plist", "Interface-notification.plist"):
        if name == "Interface.plist" or os.path.exists(os.path.join(sc, name)):
            open(os.path.join(d, name), "wb").write(watchsb.link(open(os.path.join(sc, name), "rb").read()))


def compile_uikit(make, src, one):
    """The files of an iOS, tvOS or visionOS document. visionOS counts its versions anew, so its target says nothing about the systems before iOS 14."""
    target = None if vision(one) else one("--minimum-deployment-target")
    return make(open(src, encoding="utf-8").read(), target, one("--module"), vision(one), in_base(src))


def in_base(src):
    """Whether a document holds the texts of the development language: ibtool writes them as localisable strings then."""
    return os.path.basename(os.path.dirname(os.path.abspath(src))) == "Base.lproj"


def compile_mac(src, one):
    """The files of a macOS document. A document that the general compilers refuse stays refused: the measured
    shapes of macnib.py know nothing of the attributes that they were not measured with."""
    import aksb, appkit, xib2nib
    with open(src, encoding="utf-8") as fh: text = fh.read()
    opts = {"module": one("--module"), "target": one("--minimum-deployment-target"), "base": in_base(src)}
    return aksb.compile_storyboard(text, **opts) if src.endswith(".storyboard") else {"": appkit.compile_xib(xib2nib.parsed(text), **opts)}


def mac_warnings():
    import aksb
    return aksb.compile_storyboard.warnings


def vision(one): return one("--platform") in ("xros", "xrsimulator")


def report(src, out, one, warnings=()):
    """The partial Info.plist, which ibtool leaves empty, and the messages of a successful run. warnings: "ELEMENT: warning: TEXT [NUMBER]"."""
    if one("--output-partial-info-plist"):
        with open(one("--output-partial-info-plist"), "wb") as fh: plistlib.dump({}, fh)
    warnings = [f"global: warning: {VISION_WARNING} [9]"] if vision(one) else list(warnings)
    if warnings: print("/* com.apple.ibtool.document.warnings */"); [print(f"{os.path.abspath(src)}:{w}") for w in warnings]
    print("/* com.apple.ibtool.document.compilation-results */\n" + os.path.abspath(out)); return 0


def main(argv):
    o, pos = parse_args(argv, VALUED, FLAGS, "ibtool")
    one = lambda k: (o.get(k) or [None])[-1]
    if "--version" in o:
        sys.stdout.write(VERSION_XML.format(tool="ibtool", bundle="27000", short="27.0")); return 0
    if "--link" in o:  # 3.INIX-537: Swift Build's second storyboard step copies the compiled .storyboardc folders into the product
        import shutil
        for sc in pos:
            if not sc.endswith(".storyboardc") or not os.path.isdir(sc): die(sc, "--link expects compiled .storyboardc folders")
            if os.path.exists(os.path.join(sc, "Interface.plist")):
                link_watch(sc, one("--link")); continue
            # 10.INIX-746: a storyboard compiled from Base.lproj (or any NAME.lproj) lands in that folder of the product, as ibtool does (Mac record: Resources/Base.lproj/Main.storyboardc)
            lp = os.path.basename(os.path.dirname(os.path.abspath(sc)))
            dst = os.path.join(one("--link"), lp if lp.endswith(".lproj") else "", os.path.basename(sc)); shutil.rmtree(dst, ignore_errors=True); shutil.copytree(sc, dst)
        return 0
    src = pos[0] if len(pos) == 1 else None
    # 3.INIX-537: Swift Build's first storyboard step names a folder, the .storyboardc is written into it
    out = one("--compile") or (one("--compilation-directory") and src and os.path.join(one("--compilation-directory"), os.path.basename(src) + "c"))
    direct_sb = bool(src and src.endswith(".storyboard") and out and out.endswith(".storyboardc"))
    if src and src.endswith(".storyboard") and not direct_sb:
        die(src or "ibtool", "storyboards need --compile OUT.storyboardc or --compilation-directory DIR (INIX-078)")
    kind = document_type(src) if src else ""
    mac = kind.startswith("com.apple.InterfaceBuilder3.Cocoa.")  # not CocoaTouch
    if direct_sb and kind.endswith("WatchKit.Storyboard"):
        if one("--flatten") == "NO": die(src, "--flatten NO is not supported by the Linux stand-in")
        return compile_watch(src, out, one)
    if src and not mac and one("--platform") not in (None, *UIKIT): die(src, f"unsupported platform '{one('--platform')}' for a UIKit document")
    if not out or not src: die("ibtool", "expected --compile OUT.nib and exactly one input document")
    if one("--flatten") == "NO": die(src, "--flatten NO is not supported by the Linux stand-in")
    if direct_sb:
        import xib2nib
        try:
            files = compile_mac(src, one) if mac else compile_uikit(xib2nib.compile_storyboard, src, one)
            xib2nib.write_storyboardc(files, out)
        except (ValueError, KeyError, SyntaxError, AttributeError, OSError, RecursionError, OverflowError, ZeroDivisionError, struct.error) as e:
            die(src, f"cannot compile this storyboard with the Linux ibtool stand-in: {type(e).__name__}: {e}")
        return report(src, out, one, mac_warnings() if mac else ())
    if os.path.splitext(src)[1] != ".xib": die(src, f"unsupported document '{os.path.basename(src)}': only .xib and .storyboard files are compiled (INIX-078)")
    import xib2nib
    try:
        files = compile_mac(src, one) if mac else compile_uikit(xib2nib.xib_files, src, one)
        xib2nib.write_storyboardc(files, out)  # one nib, or a folder of two for a target below iOS 14
    except (ValueError, KeyError, SyntaxError, AttributeError, OSError, RecursionError, OverflowError, ZeroDivisionError, struct.error) as e:
        die(src, f"cannot compile this document with the Linux ibtool stand-in: {type(e).__name__}: {e}")
    return report(src, out, one)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
