#!/usr/bin/env python3
"""Fixtures of 4.INIX-623 (examples/ib-fixtures/macos623): shapes that only the macOS 15.0 rules decide. ib-oracle.yml variant targets623 compiles
them at every probed deployment target, with the macos618 and macos documents listed there."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from gen_fixtures_618 import FX, M_HEAD, M_TAIL, app, wc, vc, button, pin, item


def segues(n):
    """n show segues from n buttons in a row: the order of the templates in the window controller nib."""
    sub = "".join(button(i + 1, f"Go{i + 1}", 20 + 80 * i, 233, 60, 24, f'<connections><segue destination="vc{i + 1:02d}-aa-001" kind="show" id="sg{i + 1:02d}-aa-001"/></connections>') for i in range(n))
    con = "".join(pin(2 * i + 1, f"bu{i + 1:03d}-aa-01", "leading", "vw00-aa-001", "leading", 20 + 80 * i) + pin(2 * i + 2, f"bu{i + 1:03d}-aa-01", "top", "vw00-aa-001", "top", 13) for i in range(n))
    return wc() + vc(0, sub=sub, cons=con) + "".join(vc(i + 1, 300 + 10 * i, 200) for i in range(n))


def menus():
    """Three top-level menus, one with a nested submenu: the order of menu items in MainMenu.nib's object table."""
    act = lambda i, sel: f'<connections><action selector="{sel}" target="fr90-aa-001" id="ac{i:02d}-aa-001"/></connections>'
    sub = lambda i, title, body: item(i, title, body=f'<menu key="submenu" title="{title}" id="me{i:02d}-aa-001"><items>{body}</items></menu>')
    recent = sub(5, "Open Recent", item(6, "Clear Menu", mask="", body=act(6, "clearRecentDocuments:")))
    file_ = sub(1, "File", item(2, "New", 'keyEquivalent="n" ', mask="", body=act(2, "newDocument:")) + item(3, "Open", 'keyEquivalent="o" ', mask="", body=act(3, "openDocument:"))
                + recent + '<menuItem isSeparatorItem="YES" id="mi007-aa-01"/>' + item(8, "Close", 'keyEquivalent="w" ', mask="", body=act(8, "performClose:")))
    edit = sub(10, "Edit", item(11, "Undo", 'keyEquivalent="z" ', mask="", body=act(11, "undo:")) + item(12, "Copy", 'keyEquivalent="c" ', mask="", body=act(12, "copy:")))
    view = sub(20, "View", item(21, "Enter Full Screen", 'keyEquivalent="f" ', body=act(21, "toggleFullScreen:")))
    return app(file_ + edit + view) + wc() + vc()


if __name__ == "__main__":
    d = os.path.join(FX, "macos623"); os.makedirs(d, exist_ok=True)
    docs = {"ShowThree": segues(3), "ShowFour": segues(4), "Menus": menus()}
    for k, v in docs.items():
        open(os.path.join(d, k + ".storyboard"), "w", encoding="utf-8").write(M_HEAD.format(entry="wc00-aa-001") + v + M_TAIL)
