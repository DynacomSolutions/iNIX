#!/usr/bin/env python3 -I
"""Linux `ibtool` stand-in for Swift Build (3.INIX-078), backed by scripts/ib/xib2nib.py (4.INIX-019 prototype).

Invocation Swift Build 6.4.1 makes for a XIB (IBCompiler.xcspec):
  ibtool [--errors] [--warnings] [--notices] [--module M] [--auto-activate-custom-fonts] [--target-device D]... [--minimum-deployment-target V]
         [--platform P] --output-partial-info-plist PLIST --output-format human-readable-text --compile OUT.nib IN.xib
Supported: the iOS XIB shapes xib2nib.py reproduces (custom-class view, image view, label, constraints, outlets; 4.INIX-608: a top-level table or collection
view cell, a reusable view, a view with one tap recogniser); anything else is rejected by the
compiler with `IN.xib: error: ...`. Direct `--compile OUT.storyboardc IN.storyboard` (3.INIX-134, scripts/capacitor/build.py) and Swift Build's two steps (`--compilation-directory DIR IN.storyboard`,
then `--link DEST DIR/IN.storyboardc`, 3.INIX-537) compile a UIKit storyboard through xib2nib.compile_storyboard (4.INIX-019 prototype). 4.INIX-618: macOS storyboards and XIBs go through
macnib.py (`--platform macosx`, or the document's own type, since Swift Build may pass none), WatchKit storyboards through watchsb.py; --flatten NO is rejected explicitly. Nothing is ever written for an
input that is not supported, so a missing .nib cannot hide behind a successful exit status.
"""
import os, plistlib, sys
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "../../ib")]
from common import die, parse_args, VERSION_XML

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
    except (ValueError, KeyError, SyntaxError, AttributeError, OSError) as e:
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
    if direct_sb and not mac and one("--platform") not in (None, "iphoneos", "iphonesimulator", "appletvos", "appletvsimulator"):
        die(src, f"unsupported platform '{one('--platform')}': only UIKit and AppKit storyboards are compiled")
    if not out or not src: die("ibtool", "expected --compile OUT.nib and exactly one input document")
    if one("--flatten") == "NO": die(src, "--flatten NO is not supported by the Linux stand-in")
    if direct_sb:
        import xib2nib
        try:
            if mac:
                import macnib
                # 10.INIX-746: a storyboard in Base.lproj keeps its menu and window titles localisable in the nibs, as ibtool writes them (macnib.py, one sample at 26.5).
                # Only the sample's shape takes that path: any other document in Base.lproj (another target, another element, another attribute) compiles as it does elsewhere.
                opts = {"minimum_target": one("--minimum-deployment-target"), "module": one("--module")}
                try:
                    files = macnib.compile_storyboard(open(src, encoding="utf-8").read(), {**opts, "localizable": os.path.basename(os.path.dirname(os.path.abspath(src))) == "Base.lproj"})
                except ValueError:
                    if not os.path.basename(os.path.dirname(os.path.abspath(src))) == "Base.lproj": raise
                    files = macnib.compile_storyboard(open(src, encoding="utf-8").read(), opts)
            else: files = xib2nib.compile_storyboard(open(src, encoding="utf-8").read())
        except (ValueError, KeyError, SyntaxError, AttributeError, OSError) as e:
            die(src, f"cannot compile this storyboard with the Linux ibtool stand-in (supported subset: 4.INIX-019 prototype): {type(e).__name__}: {e}")
        xib2nib.write_storyboardc(files, out)
        if one("--output-partial-info-plist"): plistlib.dump({}, open(one("--output-partial-info-plist"), "wb"))
        print("/* com.apple.ibtool.document.compilation-results */\n" + os.path.abspath(out)); return 0
    if os.path.splitext(src)[1] != ".xib": die(src, f"unsupported document '{os.path.basename(src)}': only .xib and .storyboard files are compiled (INIX-078)")
    if not mac and one("--platform") not in (None, "iphoneos", "iphonesimulator"): die(src, f"unsupported platform '{one('--platform')}': only iOS and macOS XIB documents are compiled")
    import xib2nib
    try:
        if mac:
            import macnib
            data, _ = macnib.compile_xib(open(src, encoding="utf-8").read())
        else: data, _ = xib2nib.compile_xib(open(src, encoding="utf-8").read())
    except (ValueError, KeyError, SyntaxError, AttributeError, OSError) as e:
        die(src, f"cannot compile this document with the Linux ibtool stand-in (supported subset: 4.INIX-019 prototype): {type(e).__name__}: {e}")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    open(out, "wb").write(data)
    if one("--output-partial-info-plist"):
        plistlib.dump({}, open(one("--output-partial-info-plist"), "wb"))
    print("/* com.apple.ibtool.document.compilation-results */\n" + os.path.abspath(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
