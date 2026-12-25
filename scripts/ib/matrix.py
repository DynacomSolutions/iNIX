#!/usr/bin/env python3
"""Print the IB capability matrix as Markdown with counts: python3 -I scripts/ib/matrix.py
parsed = a nib that equals ibtool's file holds the feature's marker class, and the Linux reader decodes it.
compiled = the Linux compiler produced every case of the feature without rejecting it.
equal = every case equals the digest of ibtool's file (scripts/ib/ibcompare.py runs the comparison, nothing is claimed by hand).
unsupported = not compiled."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import nibarchive as nib, ibcompare as ic

M = "ios/Main.storyboardc/"
L = "ios/LaunchScreen.storyboardc/"
NAV, LST, DET = M + "UINavigationController-NAV-01-ab.nib", M + "LST-01-ab-view-LST-01-tv.nib", M + "DET-01-ab-view-DET-01-vw.nib"
LV = L + "01J-lp-oVM-view-Ze5-6b-2t3.nib"
W = "macos/Window.storyboardc/"
IOS_SB = [c for c in ic.reference_names() if c.startswith("ios/") and "storyboardc" in c]
MAC_SB = [c for c in ic.reference_names() if c.startswith("macos/Window")]
XIB = ["ios/BadgeView.nib"]
ALL = ic.reference_names()
sb = lambda name: [c for c in ALL if c.startswith(name + ".storyboardc/") or c.startswith(name + ".storyboardc")]  # every case of one storyboardc, e.g. "ios/Segues"
only = lambda name, *frag: [c for c in sb(name) if any(f in c for f in frag)]
# feature, platform, marker class in the reference, cases that must be equal (None = nothing compiles it)
ROWS = [
    ("XIB custom view root (UIClassSwapper, class name mangling)", "ios", "UIClassSwapper", XIB),
    ("UIImageView and UILabel subviews, frames, system colours and font", "ios", "UILabel", XIB),
    ("Auto Layout constraints (leading, trailing, centre, width, height, constants)", "ios", "NSLayoutConstraint", XIB),
    ("IBOutlet connection on the root view", "ios", "UIRuntimeOutletConnection", XIB),
    ("Storyboard Info.plist (entry point, controller to nib names)", "ios", "UIClassSwapper", [M + "Info.plist", L + "Info.plist"]),
    ("Navigation controller", "ios", "UINavigationBar", [NAV]),
    ("Table view with prototype cell", "ios", "UITableView", [LST]),
    ("Segue (show)", "ios", "UIStoryboardShowSegueTemplate", [NAV, LST]),
    ("IBAction (touch-up event connection, bar button action)", "ios", "UIRuntimeEventConnection", [DET, NAV]),
    ("Size-class variations and constraint trait storage", "ios", "_UITraitStorageList", [DET]),
    ("Safe-area layout guides (constraints to the guide)", "ios", "UILayoutGuide", [DET]),
    ("Launch screen storyboard (safe-area guide, label, constraints)", "ios", "UILayoutGuide", [c for c in IOS_SB if c.startswith(L)]),
    ("UIButton configuration", "ios", "UIButtonConfiguration", [DET]),
    ("Full iOS .storyboardc assembly (Info.plist, per-scene nibs, linked names)", "ios", "UIClassSwapper", IOS_SB),
    ("Main menu XIB", "macos", "NSMenu", ["macos/MainMenu.nib"]),
    ("Window storyboard view controller and AppKit controls", "macos", "NSButton", [W + "NSViewController-WIN-01-vc.nib", ic.WIN_VIEW]),
    ("Full macOS .storyboardc assembly (Info.plist with UUIDs, nibs, linked names)", "macos", "NSClassSwapper", MAC_SB),
    # 4.INIX-119: shapes added with their own fixture and oracle output
    ("Size classes: widthClass and heightClass=regular variations, stored constant follows the design device", "ios", "_UIAttributeTraitStorage", sb("ios/SizeClasses")),
    ("Presentation and embed segues, container view, embedded view sized by its container", "ios", "UIStoryboardPresentationSegueTemplate", sb("ios/Segues")),
    ("Unwind segue and exit placeholder", "ios", "UIStoryboardUnwindSegueTemplate", sb("ios/Unwind")),
    ("Several prototype cells, no cell accessory, navigation item without title", "ios", "UITableViewCell", sb("ios/Cells")),
    ("Button styles plain, tinted and gray, legacy buttons of five types", "ios", "UIButtonContent", only("ios/Buttons", "BTN-ab-view")),
    ("System symbol images on a button and an image view", "ios", "UIImageNibPlaceholder", sb("ios/SystemImages")),
    ("Text style fonts, weights, italic, named fonts, custom and system colours", "ios", "UIFontDescriptor", sb("ios/FontsColors")),
    ("Constraint kinds: relations, multipliers, priorities, margins, left/right, bottom, self owned", "ios", "NSLayoutConstraint", sb("ios/ConstraintKinds")),
    ("Constraint order inside an owner group, every kind of other item", "ios", "NSLayoutConstraint", sb("ios/ConstraintOrder")),
    ("Tab bar controller", "ios", "UITabBar", sb("ios/TabBar")),
    ("Split view controller", "ios", "UIClassSwapper", sb("ios/SplitView")),
    ("Page view controller", "ios", "UIClassSwapper", sb("ios/PageView")),
    ("Menu bar: File and Edit menus, key equivalents with modifiers, recent documents menu", "macos", "NSMenuItem", ["macos/MenuBar.nib"]),
    ("Xcode-solved frames (idempotent: ibtool keeps frames that already satisfy the constraints)", "macos", "NSTextField", sb("macos/Solved")),
    ("Window controller with identifier, check box, pop-up button, image view, secure text field", "macos", "NSPopUpButton", sb("macos/Controls")),
    ("Scroll view with a table view of one to four columns, laid out as ibtool does (4.INIX-476, 4.INIX-519)", "macos", "NSTableView", [c for c in ALL if c.startswith("macos/TableView")]),
    ("tvOS storyboard: button, top and bottom layout guides, no safe area", "tvos", "_UILayoutGuide", sb("tvos/Main")),
]
yn = lambda b: "yes" if b else "no"


def marks(data):
    """The classes of a nib, with those of the archives inside it (a prototype cell's nib)."""
    a = nib.parse(data)
    return set(a["classes"]).union(*(marks(v) for o in a["objects"] for _, t, v in o["values"] if t == "data" and bytes(v).startswith(nib.MAGIC)))


def rows(compiled=None):
    compiled = compiled or ic.compile_all(); res = ic.compare(compiled); classes = {}
    for c, data in compiled.items():
        if c.endswith(".nib") and not res[c]: classes.setdefault(c.split("/")[0], set()).update(marks(data))
    out = []
    for name, plat, marker, cases in ROWS:
        parsed = marker in classes.get(plat, ())
        comp = bool(cases) and all(c in res for c in cases)
        eq = comp and all(not res[c] for c in cases)
        out.append((name, plat, parsed, comp, eq, not comp))
    return out


def main():
    rs = rows()
    print("| Feature | Parsed (reader) | Compiled on Linux | Object graph equal to ibtool | Unsupported |")
    print("|---|---|---|---|---|")
    for name, plat, p, c, e, u in rs:
        print(f"| {name} ({plat}) | {yn(p)} | {yn(c)} | {yn(e)} | {yn(u)} |")
    t = [sum(r[i] for r in rs) for i in (2, 3, 4, 5)]
    print(f"\nCounts of {len(rs)} rows: parsed {t[0]}, compiled on Linux {t[1]}, object graph equal {t[2]}, unsupported {t[3]}")


if __name__ == "__main__":
    main()
