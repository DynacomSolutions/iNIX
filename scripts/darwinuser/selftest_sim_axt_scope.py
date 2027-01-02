#!/usr/bin/env python3
"""Offline self-tests for external app accessibility translator capped-scope traversal (mo-9i927c).

Verification scope:
- Deterministic Linux offline tests covering external app (e.g. Settings / third-party)
  accessibility tree traversal, depth/node cap enforcement, explicit truncation reporting
  (no silent downgrades), strict completeness checks, CLI integration, and malformed-tree
  error handling.
- Does NOT claim live macOS/iOS simulator runtime verification (that requires a booted simulator).
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import sim_axt  # noqa: E402
import sim_ui  # noqa: E402


def _make_settings_tree() -> dict:
    """Build a realistic nested native iOS Settings-like external accessibility tree."""
    return {
        "label": "Settings",
        "frame": [0, 0, 402, 874],
        "children": [
            {
                "isAccessibleElement": False,
                "label": "NavigationContainer",
                "frame": [0, 0, 402, 96],
                "children": [
                    {
                        "isAccessibleElement": True,
                        "label": "Settings",
                        "identifier": "settings.title",
                        "traitsMask": 0x10000,  # Header
                        "frame": [16, 54, 140, 34],
                        "children": [],
                    },
                    {
                        "isAccessibleElement": True,
                        "label": "Search",
                        "identifier": "settings.search",
                        "traitsMask": 0x40000 | 0x400,  # TextEntry | SearchField
                        "frame": [16, 98, 370, 36],
                        "children": [],
                    },
                ],
            },
            {
                "isAccessibleElement": False,
                "label": "MainList",
                "frame": [0, 140, 402, 700],
                "children": [
                    {
                        "isAccessibleElement": True,
                        "label": "Wi-Fi",
                        "identifier": "settings.wifi",
                        "value": "OfficeNet",
                        "traitsMask": 0x1,  # Button
                        "frame": [16, 150, 370, 44],
                        "children": [
                            {
                                "isAccessibleElement": True,
                                "label": "Wi-Fi Details",
                                "identifier": "settings.wifi.details",
                                "traitsMask": 0x1,
                                "frame": [340, 156, 32, 32],
                                "children": [
                                    {
                                        "isAccessibleElement": True,
                                        "label": "IP Address",
                                        "identifier": "settings.wifi.ip",
                                        "value": "192.0.2.10",
                                        "traitsMask": 0x40,  # StaticText
                                        "frame": [16, 210, 370, 28],
                                        "children": [],
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "isAccessibleElement": True,
                        "label": "Bluetooth",
                        "identifier": "settings.bluetooth",
                        "value": "On",
                        "traitsMask": 0x1,
                        "frame": [16, 200, 370, 44],
                        "children": [],
                    },
                    {
                        "isAccessibleElement": True,
                        "label": "General",
                        "identifier": "settings.general",
                        "traitsMask": 0x1,
                        "frame": [16, 250, 370, 44],
                        "children": [
                            {
                                "isAccessibleElement": True,
                                "label": "About",
                                "identifier": "settings.general.about",
                                "traitsMask": 0x1,
                                "frame": [16, 300, 370, 44],
                                "children": [],
                            }
                        ],
                    },
                ],
            },
        ],
    }


def test_traverse_external_app_full_and_native_ios_mapping() -> None:
    tree = _make_settings_tree()
    reply = sim_axt.traverse_tree(tree, pid=4120, platform="ios", source="AXPTranslator")
    assert reply["version"] == 1 and reply["pid"] == 4120 and reply["platform"] == "ios", reply
    scope = reply["scope"]
    assert scope["truncated"] is False and scope["truncationReasons"] == [], scope
    # 2 non-accessible containers + 8 accessible elements = 10 visited nodes, 8 emitted elements
    assert scope["visitedNodes"] == 10 and scope["emittedElements"] == 8, scope
    assert scope["maxDepthSeen"] == 4, scope

    described = sim_axt.describe_all(reply, sim_ui.element)
    assert described[0]["type"] == "Application" and described[0]["AXLabel"] == "Settings", described[0]
    by_id = {e["AXUniqueId"]: e for e in described[1:]}
    assert by_id["settings.title"]["type"] == "Heading", by_id["settings.title"]
    assert by_id["settings.search"]["type"] == "TextField", by_id["settings.search"]
    assert by_id["settings.search"]["subrole"] == "AXSearchField", by_id["settings.search"]
    assert by_id["settings.wifi"]["type"] == "Button" and by_id["settings.wifi"]["AXValue"] == "OfficeNet"
    assert by_id["settings.wifi.ip"]["type"] == "StaticText" and by_id["settings.wifi.ip"]["AXValue"] == "192.0.2.10"

    # describe-point picks the smaller nested button over its enclosing Wi-Fi row
    hit = sim_axt.describe_point(reply, 350, 170, sim_ui.element)
    assert hit is not None and hit["AXUniqueId"] == "settings.wifi.details", hit


def test_traverse_depth_cap_and_truncation_metadata() -> None:
    tree = _make_settings_tree()
    reply = sim_axt.traverse_tree(tree, max_depth=2, max_nodes=100, pid=4120, platform="ios")
    scope = reply["scope"]
    assert scope["truncated"] is True, scope
    assert scope["truncationReasons"] == ["max_depth"], scope
    assert scope["maxDepth"] == 2 and scope["maxDepthSeen"] == 2, scope
    ids = [e.get("identifier") for e in reply["elements"]]
    assert ids == [
        "settings.title",
        "settings.search",
        "settings.wifi",
        "settings.bluetooth",
        "settings.general",
    ], ids

    # Depth 3 still omits depth-4 IP Address and reports max_depth
    reply3 = sim_axt.traverse_tree(tree, max_depth=3, max_nodes=100, pid=4120, platform="ios")
    assert reply3["scope"]["truncated"] is True and reply3["scope"]["truncationReasons"] == ["max_depth"]
    assert "settings.wifi.details" in [e.get("identifier") for e in reply3["elements"]]
    assert "settings.wifi.ip" not in [e.get("identifier") for e in reply3["elements"]]


def test_traverse_node_cap_and_cycle_handling() -> None:
    tree = _make_settings_tree()
    # Node cap = 4: NavigationContainer(1), Title(2), Search(3), MainList(4) -> stops with max_nodes
    reply = sim_axt.traverse_tree(tree, max_depth=10, max_nodes=4, pid=4120, platform="ios")
    scope = reply["scope"]
    assert scope["truncated"] is True, scope
    assert scope["truncationReasons"] == ["max_nodes"], scope
    assert scope["visitedNodes"] == 4 and scope["emittedElements"] == 2, scope
    assert [e.get("identifier") for e in reply["elements"]] == ["settings.title", "settings.search"]

    # Cyclic tree with null children: cycles and None children do not cause infinite recursion or false truncation
    root = {"label": "CyclicApp", "frame": [0, 0, 390, 844], "children": []}
    child_a = {
        "isAccessibleElement": True,
        "label": "Alpha",
        "identifier": "a",
        "traitsMask": 0x1,
        "frame": [10, 10, 100, 40],
        "children": [None, root],
    }
    child_b = {
        "isAccessibleElement": True,
        "label": "Beta",
        "identifier": "b",
        "traitsMask": 0x1,
        "frame": [10, 60, 100, 40],
        "children": [child_a],
    }
    child_a["children"].append(child_b)
    root["children"] = [None, child_a, child_a]

    cyclic_reply = sim_axt.traverse_tree(root, max_depth=5, max_nodes=50, pid=55, platform="ios")
    assert cyclic_reply["scope"]["truncated"] is False, cyclic_reply["scope"]
    assert cyclic_reply["scope"]["visitedNodes"] == 2, cyclic_reply["scope"]
    assert [e["identifier"] for e in cyclic_reply["elements"]] == ["a", "b"]


def test_apply_scope_and_strict_complete_no_silent_downgrade() -> None:
    tree = _make_settings_tree()
    full_reply = sim_axt.traverse_tree(tree, pid=4120, platform="ios")

    # Local depth cap drops depth 3 and 4 elements and reports exact counts
    scoped, meta = sim_axt.apply_scope(full_reply, max_depth=2)
    assert meta["truncated"] is True and meta["upstreamTruncated"] is False, meta
    assert meta["truncationReasons"] == ["max_depth"], meta
    assert meta["droppedByDepth"] == 3 and meta["droppedByNodes"] == 0, meta
    assert meta["emittedElements"] == 5 and meta["sourceElements"] == 8, meta
    assert len(scoped["elements"]) == 5

    # Combined depth + node cap reports both reasons deterministically
    scoped2, meta2 = sim_axt.apply_scope(full_reply, max_depth=2, max_nodes=3)
    assert meta2["truncated"] is True, meta2
    assert meta2["truncationReasons"] == ["max_depth", "max_nodes"], meta2
    assert meta2["droppedByDepth"] == 3 and meta2["droppedByNodes"] == 2, meta2
    assert len(scoped2["elements"]) == 3

    # strict_complete fails loudly when local cap truncates
    try:
        sim_axt.apply_scope(full_reply, max_nodes=2, strict_complete=True)
    except sim_axt.AxtError as exc:
        assert "truncated" in str(exc) and "max_nodes" in str(exc), exc
        assert exc.scope["truncated"] is True and exc.scope["droppedByNodes"] == 6, exc.scope
    else:
        raise AssertionError("apply_scope(strict_complete=True) silently accepted local truncation")

    # Upstream truncation from simbridge is preserved even when local caps are wider
    upstream_truncated = sim_axt.traverse_tree(tree, max_depth=2, pid=4120, platform="ios")
    _, meta_up = sim_axt.apply_scope(upstream_truncated, max_depth=10, max_nodes=100)
    assert meta_up["truncated"] is True and meta_up["upstreamTruncated"] is True, meta_up
    assert meta_up["truncationReasons"] == ["max_depth"], meta_up
    assert meta_up["maxDepth"] == 2, meta_up

    try:
        sim_axt.describe_all(upstream_truncated, sim_ui.element, strict_complete=True)
    except sim_axt.AxtError as exc:
        assert "truncated" in str(exc) and "max_depth" in str(exc), exc
    else:
        raise AssertionError("describe_all(strict_complete=True) silently accepted upstream truncation")

    # Missing scope metadata: completeness is unknown (truncated=None, upstream caps None)
    # and strict_complete=True fails CLOSED.
    no_scope_reply = {k: v for k, v in full_reply.items() if k != "scope"}
    scoped_unknown, meta_unknown = sim_axt.apply_scope(no_scope_reply)
    assert meta_unknown["truncated"] is None and meta_unknown["upstreamTruncated"] is None, meta_unknown
    assert meta_unknown["maxDepth"] is None and meta_unknown["maxNodes"] is None, meta_unknown
    assert "scope" not in scoped_unknown, scoped_unknown

    try:
        sim_axt.apply_scope(no_scope_reply, strict_complete=True)
    except sim_axt.AxtError as exc:
        assert "no scope metadata, completeness unknown" in str(exc), exc
        assert exc.scope["truncated"] is None, exc.scope
    else:
        raise AssertionError("apply_scope(strict_complete=True) did not fail closed on missing scope")

    # When max_depth is set, an element missing `depth` fails deterministically
    missing_depth_reply = dict(
        no_scope_reply,
        elements=[{k: v for k, v in full_reply["elements"][0].items() if k != "depth"}],
    )
    try:
        sim_axt.apply_scope(missing_depth_reply, max_depth=2)
    except sim_axt.AxtError as exc:
        assert "missing depth" in str(exc), exc
    else:
        raise AssertionError("apply_scope(max_depth=2) accepted element lacking depth")


def test_malformed_trees_and_caps_rejected() -> None:
    valid_app = {"label": "Settings", "frame": [0, 0, 402, 874], "role": "AXApplication"}
    valid_el = {"depth": 1, "role": "AXButton", "label": "OK", "frame": [10, 10, 80, 40]}
    base = {"version": 1, "pid": 100, "application": valid_app, "elements": [valid_el]}

    malformed_replies = [
        ("non-dict reply", [], "version"),
        ("wrong version", dict(base, version=2), "version"),
        ("error payload", {"version": 1, "error": "accessibilityd disconnected"}, "accessibilityd disconnected"),
        ("missing application", {"version": 1, "elements": []}, "no application"),
        ("non-list elements", dict(base, elements={}), "no elements"),
        ("negative pid", dict(base, pid=-1), "invalid pid"),
        ("bool pid", dict(base, pid=True), "invalid pid"),
        ("non-string platform", dict(base, platform=123), "invalid platform"),
        ("non-string source", dict(base, source=[]), "invalid source"),
        ("negative frame width", dict(base, elements=[dict(valid_el, frame=[0, 0, -1, 10])]), "invalid frame"),
        ("negative frame height", dict(base, elements=[dict(valid_el, frame=[0, 0, 10, -0.5])]), "invalid frame"),
        ("inf frame coord", dict(base, elements=[dict(valid_el, frame=[float("inf"), 0, 10, 10])]), "invalid frame"),
        ("bool frame coord", dict(base, elements=[dict(valid_el, frame=[True, 0, 10, 10])]), "invalid frame"),
        ("zero element depth", dict(base, elements=[dict(valid_el, depth=0)]), "invalid depth"),
        ("nonzero application depth", dict(base, application=dict(valid_app, depth=1)), "invalid depth"),
        ("excessive element depth", dict(base, elements=[dict(valid_el, depth=sim_axt.HARD_AX_MAX_DEPTH + 1)]), "invalid depth"),
        ("bool depth", dict(base, elements=[dict(valid_el, depth=True)]), "invalid depth"),
        ("non-string label", dict(base, elements=[dict(valid_el, label=42)]), "invalid label"),
        ("non-string identifier", dict(base, elements=[dict(valid_el, identifier=["x"])]), "invalid identifier"),
        ("invalid value dict", dict(base, elements=[dict(valid_el, value={"bad": 1})]), "invalid value"),
        ("bool value", dict(base, elements=[dict(valid_el, value=True)]), "invalid value"),
        ("non-bool enabled", dict(base, elements=[dict(valid_el, enabled="yes")]), "invalid enabled"),
        ("non-bool listed", dict(base, elements=[dict(valid_el, listed=1)]), "invalid listed"),
        ("negative traitsMask", dict(base, elements=[dict(valid_el, traitsMask=-1)]), "invalid traitsMask"),
        ("bool traitsMask", dict(base, elements=[dict(valid_el, traitsMask=True)]), "invalid traitsMask"),
        ("non-dict scope", dict(base, scope="capped"), "invalid scope"),
        ("bad scope maxDepth", dict(base, scope={"maxDepth": 0, "truncated": False, "truncationReasons": []}), "invalid maxDepth"),
        ("over-cap scope maxNodes", dict(base, scope={"maxNodes": sim_axt.HARD_AX_MAX_NODES + 1, "truncated": False, "truncationReasons": []}), "invalid maxNodes"),
        ("bad scope truncated", dict(base, scope={"truncated": "true", "truncationReasons": []}), "invalid truncated"),
        ("unknown truncation reason", dict(base, scope={"truncated": True, "truncationReasons": ["timeout"]}), "invalid truncationReasons"),
        ("scope missing truncated", dict(base, scope={"truncationReasons": []}), "invalid truncated"),
        ("scope missing truncationReasons", dict(base, scope={"truncated": False}), "invalid truncationReasons"),
        ("scope truncated=true with empty reasons", dict(base, scope={"truncated": True, "truncationReasons": []}), "disagrees with truncationReasons"),
        ("scope truncated=false with reasons", dict(base, scope={"truncated": False, "truncationReasons": ["max_depth"]}), "disagrees with truncationReasons"),
        ("scope upstreamTruncated=true with truncated=false", dict(base, scope={"truncated": False, "truncationReasons": [], "upstreamTruncated": True}), "upstreamTruncated=true with truncated=false"),
        ("scope droppedByDepth>0 with truncated=false", dict(base, scope={"truncated": False, "truncationReasons": [], "droppedByDepth": 2}), "non-zero dropped counts"),
        ("scope droppedByNodes>0 with truncated=false", dict(base, scope={"truncated": False, "truncationReasons": [], "droppedByNodes": 1}), "non-zero dropped counts"),
        ("scope emittedElements mismatch", dict(base, scope={"truncated": False, "truncationReasons": [], "emittedElements": 99}), "emittedElements (99) does not match elements count (1)"),
    ]
    for name, payload, expected in malformed_replies:
        try:
            sim_axt.check(payload)
        except sim_axt.AxtError as exc:
            assert expected in str(exc), (name, str(exc), expected)
        else:
            raise AssertionError(f"sim_axt.check accepted malformed reply ({name}): {payload!r}")

    # Elements count above HARD_AX_MAX_NODES is rejected
    oversized = dict(base, elements=[valid_el] * (sim_axt.HARD_AX_MAX_NODES + 1))
    try:
        sim_axt.check(oversized)
    except sim_axt.AxtError as exc:
        assert "exceeding hard cap" in str(exc), exc
    else:
        raise AssertionError("sim_axt.check accepted elements exceeding HARD_AX_MAX_NODES")

    # Invalid scope cap arguments rejected
    for kwargs in (
        {"max_depth": 0},
        {"max_depth": -3},
        {"max_depth": True},
        {"max_depth": sim_axt.HARD_AX_MAX_DEPTH + 1},
        {"max_nodes": 0},
        {"max_nodes": -1},
        {"max_nodes": False},
        {"max_nodes": sim_axt.HARD_AX_MAX_NODES + 1},
    ):
        try:
            sim_axt.apply_scope(base, **kwargs)
        except sim_axt.AxtError:
            pass
        else:
            raise AssertionError(f"apply_scope accepted invalid cap kwargs: {kwargs!r}")

    # traverse_tree rejects malformed roots and non-dict children
    for bad_root in (None, "root", {"label": "NoChildren", "frame": [0, 0, 10, 10]}):
        try:
            sim_axt.traverse_tree(bad_root)
        except sim_axt.AxtError:
            pass
        else:
            raise AssertionError(f"traverse_tree accepted malformed root: {bad_root!r}")

    try:
        sim_axt.traverse_tree({"label": "BadChild", "frame": [0, 0, 10, 10], "children": ["not-a-dict"]})
    except sim_axt.AxtError as exc:
        assert "is not an object" in str(exc), exc
    else:
        raise AssertionError("traverse_tree accepted non-dict child")

    # Oversized reply file is rejected before JSON parsing
    with tempfile.TemporaryDirectory() as tmp:
        big = os.path.join(tmp, "huge.json")
        with open(big, "wb") as fh:
            fh.seek(sim_axt.MAX_TRANSLATOR_FILE_BYTES)
            fh.write(b"}")
        try:
            sim_axt.load(big)
        except sim_axt.AxtError as exc:
            assert "exceeds cap" in str(exc), exc
        else:
            raise AssertionError("sim_axt.load accepted oversized translator file")


def test_sim_ui_cli_capped_scope_and_installed_bin() -> None:
    tree = _make_settings_tree()
    reply = sim_axt.traverse_tree(tree, pid=4120, platform="ios")

    with tempfile.TemporaryDirectory() as tmp:
        reply_path = os.path.join(tmp, "settings-reply.json")
        with open(reply_path, "w", encoding="utf-8") as fh:
            json.dump(reply, fh)

        # --max-depth + --max-nodes + --with-scope + --nested
        buf = io.StringIO()
        rc = sim_ui.run(
            [
                "ui",
                "describe-all",
                "--translator",
                reply_path,
                "--expect-pid",
                "4120",
                "--max-depth",
                "2",
                "--max-nodes",
                "3",
                "--with-scope",
                "--nested",
                "--json",
            ],
            buf,
        )
        assert rc == 0, rc
        scoped_out = json.loads(buf.getvalue())
        assert scoped_out["pid"] == 4120 and scoped_out["platform"] == "ios", scoped_out
        assert scoped_out["scope"]["truncated"] is True, scoped_out["scope"]
        assert scoped_out["scope"]["truncationReasons"] == ["max_depth", "max_nodes"], scoped_out["scope"]
        assert scoped_out["scope"]["emittedElements"] == 3, scoped_out["scope"]
        assert len(scoped_out["elements"]) == 1 and len(scoped_out["elements"][0]["children"]) == 3, scoped_out

        # --fail-on-truncated fails with exit 1 when capped
        err_buf = io.StringIO()
        old_stderr = sys.stderr
        sys.stderr = err_buf
        try:
            try:
                sim_ui.run(
                    [
                        "ui",
                        "describe-all",
                        "--translator",
                        reply_path,
                        "--max-depth",
                        "2",
                        "--fail-on-truncated",
                    ],
                    io.StringIO(),
                )
            except SystemExit as exc:
                assert exc.code == 1, exc.code
            else:
                raise AssertionError("describe-all --fail-on-truncated did not exit 1 on truncated tree")
        finally:
            sys.stderr = old_stderr
        assert "truncated" in err_buf.getvalue() and "max_depth" in err_buf.getvalue(), err_buf.getvalue()

        # Default describe-all keeps stdout in idb shape and emits a single-line truncation warning to stderr
        warn_out = io.StringIO()
        warn_err = io.StringIO()
        old_stderr = sys.stderr
        sys.stderr = warn_err
        try:
            rc_warn = sim_ui.run(
                ["ui", "describe-all", "--translator", reply_path, "--max-depth", "2", "--json"],
                warn_out,
            )
        finally:
            sys.stderr = old_stderr
        assert rc_warn == 0, rc_warn
        warn_list = json.loads(warn_out.getvalue())
        assert isinstance(warn_list, list) and warn_list[0]["type"] == "Application", warn_list
        warn_lines = [ln for ln in warn_err.getvalue().splitlines() if ln.strip()]
        assert len(warn_lines) == 1 and "warning: accessibility tree truncated (max_depth)" in warn_lines[0], warn_lines

        # Default describe-point (hit) keeps stdout in idb shape and warns on stderr when truncated
        pt_buf = io.StringIO()
        pt_err = io.StringIO()
        old_stderr = sys.stderr
        sys.stderr = pt_err
        try:
            rc_pt = sim_ui.run(
                ["ui", "describe-point", "350", "170", "--translator", reply_path, "--max-depth", "2", "--json"],
                pt_buf,
            )
        finally:
            sys.stderr = old_stderr
        assert rc_pt == 0, rc_pt
        assert json.loads(pt_buf.getvalue())["AXUniqueId"] == "settings.wifi"
        pt_warn_lines = [ln for ln in pt_err.getvalue().splitlines() if ln.strip()]
        assert len(pt_warn_lines) == 1 and "warning: accessibility tree truncated (max_depth)" in pt_warn_lines[0], pt_warn_lines

        # Default describe-point (miss) ALSO emits the truncation warning to stderr before failing
        miss_err = io.StringIO()
        old_stderr = sys.stderr
        sys.stderr = miss_err
        try:
            try:
                sim_ui.run(
                    ["ui", "describe-point", "395", "860", "--translator", reply_path, "--max-depth", "2", "--json"],
                    io.StringIO(),
                )
            except SystemExit as exc:
                assert exc.code == 1, exc.code
            else:
                raise AssertionError("describe-point miss did not exit 1")
        finally:
            sys.stderr = old_stderr
        miss_text = miss_err.getvalue()
        assert "warning: accessibility tree truncated (max_depth)" in miss_text, miss_text
        assert sim_ui.NO_TRANSLATION in miss_text, miss_text

        # --fail-on-truncated fails closed when reply lacks scope metadata
        no_scope_path = os.path.join(tmp, "no-scope-reply.json")
        with open(no_scope_path, "w", encoding="utf-8") as fh:
            json.dump({k: v for k, v in reply.items() if k != "scope"}, fh)
        ns_err = io.StringIO()
        old_stderr = sys.stderr
        sys.stderr = ns_err
        try:
            try:
                sim_ui.run(
                    ["ui", "describe-all", "--translator", no_scope_path, "--fail-on-truncated"],
                    io.StringIO(),
                )
            except SystemExit as exc:
                assert exc.code == 1, exc.code
            else:
                raise AssertionError("describe-all --fail-on-truncated did not fail closed on missing scope")
        finally:
            sys.stderr = old_stderr
        assert "no scope metadata, completeness unknown" in ns_err.getvalue(), ns_err.getvalue()

        # move_forward report includes scope metadata (both untruncated and upstream-truncated)
        trunc_reply = sim_axt.traverse_tree(tree, max_depth=2, pid=4120, platform="ios")
        trunc_path = os.path.join(tmp, "trunc-reply.json")
        with open(trunc_path, "w", encoding="utf-8") as fh:
            json.dump(trunc_reply, fh)
        mf_buf = io.StringIO()
        rc_mf = sim_ui.run(
            [
                "move-forward",
                "--translator",
                trunc_path,
                "--expect-pid",
                "4120",
                "--max-attempts",
                "2",
                "--initial-delay-ms",
                "1",
                "--max-delay-ms",
                "2",
                "--max-total-ms",
                "500",
                "--json",
            ],
            mf_buf,
        )
        assert rc_mf == 0, rc_mf
        mf_rep = json.loads(mf_buf.getvalue())
        assert "scope" in mf_rep and mf_rep["scope"]["truncated"] is True, mf_rep
        assert mf_rep["scope"]["upstreamTruncated"] is True and mf_rep["scope"]["truncationReasons"] == ["max_depth"], mf_rep["scope"]

        # Invalid cap options fail cleanly with exit 2 and no traceback
        for bad_args in (
            ["ui", "describe-all", "--translator", reply_path, "--max-depth", "0"],
            ["ui", "describe-all", "--translator", reply_path, "--max-depth", str(sim_axt.HARD_AX_MAX_DEPTH + 1)],
            ["ui", "describe-all", "--translator", reply_path, "--max-nodes", "0"],
            ["ui", "describe-all", "--translator", reply_path, "--max-nodes", str(sim_axt.HARD_AX_MAX_NODES + 1)],
            ["ui", "describe-point", "350", "170", "--translator", reply_path, "--with-scope"],
            ["move-forward", "--translator", reply_path, "--max-depth", "2"],
        ):
            eb = io.StringIO()
            old = sys.stderr
            sys.stderr = eb
            try:
                try:
                    sim_ui.run(bad_args, io.StringIO())
                except SystemExit as exc:
                    assert exc.code == 2, (bad_args, exc.code, eb.getvalue())
                else:
                    raise AssertionError(f"expected exit 2 for {bad_args}")
            finally:
                sys.stderr = old
            assert "Traceback" not in eb.getvalue(), (bad_args, eb.getvalue())

        # --ax-lines rejects translator-only scope flags with exit 2
        mac = HERE.parent.parent / "docs" / "research" / "artifacts" / "inix-809" / "mac-ax-44787733024.txt"
        for bad_ax_lines_args in (
            ["ui", "describe-all", "--ax-lines", str(mac), "--max-depth", "2"],
            ["ui", "describe-all", "--ax-lines", str(mac), "--max-nodes", "5"],
            ["ui", "describe-all", "--ax-lines", str(mac), "--with-scope"],
            ["ui", "describe-all", "--ax-lines", str(mac), "--fail-on-truncated"],
            ["ui", "describe-point", "30", "130", "--ax-lines", str(mac), "--max-depth", "2"],
        ):
            eb = io.StringIO()
            old = sys.stderr
            sys.stderr = eb
            try:
                try:
                    sim_ui.run(bad_ax_lines_args, io.StringIO())
                except SystemExit as exc:
                    assert exc.code == 2, (bad_ax_lines_args, exc.code, eb.getvalue())
                else:
                    raise AssertionError(f"expected exit 2 for {bad_ax_lines_args}")
            finally:
                sys.stderr = old
            assert "translator reply" in eb.getvalue(), (bad_ax_lines_args, eb.getvalue())

        # Installed bin/sim-ui (no sim_ui importable on sys.path) works with --max-depth/--with-scope
        bin_dir = os.path.join(tmp, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        installed_bin = os.path.join(bin_dir, "sim-ui")
        shutil.copy2(HERE / "sim_ui.py", installed_bin)
        shutil.copy2(HERE / "sim_axt.py", os.path.join(bin_dir, "sim_axt.py"))
        shutil.copy2(HERE / "sim_input.py", os.path.join(bin_dir, "sim_input.py"))
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                installed_bin,
                "ui",
                "describe-all",
                "--translator",
                reply_path,
                "--max-depth",
                "2",
                "--with-scope",
                "--json",
            ],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, (proc.returncode, proc.stderr)
        inst_out = json.loads(proc.stdout)
        assert inst_out["scope"]["truncated"] is True and inst_out["scope"]["emittedElements"] == 5, inst_out
        assert inst_out["elements"][1]["role"] == "AXHeading", inst_out["elements"][1]


def test_simbridge_and_python_caps_in_lockstep() -> None:
    """Verify simbridge.m hard/default caps match sim_axt.py constants."""
    src = (HERE / "simbridge" / "simbridge.m").read_text(encoding="utf-8")
    expected_tokens = (
        f"AX_DEFAULT_MAX_DEPTH = {sim_axt.DEFAULT_AX_MAX_DEPTH},",
        f"AX_HARD_MAX_DEPTH = {sim_axt.HARD_AX_MAX_DEPTH},",
        f"AX_DEFAULT_MAX_NODES = {sim_axt.DEFAULT_AX_MAX_NODES},",
        f"AX_HARD_MAX_NODES = {sim_axt.HARD_AX_MAX_NODES},",
        "INIX_BRIDGE_AX_MAX_DEPTH",
        "INIX_BRIDGE_AX_MAX_NODES",
        "truncationReasons",
        "if (w < 0.0)",
        "if (h < 0.0)",
        "stringValue",
    )
    for token in expected_tokens:
        assert token in src, f"simbridge.m missing expected token: {token}"
    assert "CGRectStandardize" not in src, "simbridge.m must not depend on CoreGraphics CGRectStandardize"


def main() -> int:
    test_traverse_external_app_full_and_native_ios_mapping()
    test_traverse_depth_cap_and_truncation_metadata()
    test_traverse_node_cap_and_cycle_handling()
    test_apply_scope_and_strict_complete_no_silent_downgrade()
    test_malformed_trees_and_caps_rejected()
    test_sim_ui_cli_capped_scope_and_installed_bin()
    test_simbridge_and_python_caps_in_lockstep()
    print(
        "selftest_sim_axt_scope: ok (external app traversal, depth/node caps, "
        "truncation metadata, strict completeness, malformed-tree rejection, CLI)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
