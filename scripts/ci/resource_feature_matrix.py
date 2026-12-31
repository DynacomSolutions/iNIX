#!/usr/bin/env python3
"""Reproducible, data-driven per-feature matrix generator for iNIX resource compilers (mo-yagxxc).

Offline, Python 3 standard library only (runs under ``python3 -I``).

Usage:
  python3 -I scripts/ci/resource_feature_matrix.py --json
  python3 -I scripts/ci/resource_feature_matrix.py --check
  python3 -I scripts/ci/resource_feature_matrix.py --self-test

Covers four resource compiler categories:
  1. Interface files (.storyboard, .xib, ibtool, scripts/ib/)
  2. Asset catalogues (.xcassets, actool, Assets.car, scripts/assets/)
  3. Data models (.xcdatamodeld, .xcdatamodel, .xcmappingmodel, momc, mapc, scripts/appletools/)
  4. SceneKit (scntool, .scn, .dae, .scnassets, scripts/scenekit/)

Every count in each category's ``summary`` and key refusal/type tables are introspected
from the repository source files so that drift causes ``--check`` and ``--self-test`` to fail.
"""
from __future__ import annotations

import ast
import copy
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]

STATUS_LABELS = {
    "matched": "Byte-matched",
    "supported": "Supported",
    "partial": "Partial",
    "needs-hardware": "Needs Hardware",
    "refusal": "Invalid-input refusal",
    "unsupported": "Unsupported",
}

ALL_PLATFORMS = ["iOS", "macOS", "tvOS", "watchOS", "visionOS"]

# Explicit allowlists for non-gap terminal labels so no `partial` row can be
# silently relabelled without an explicit allowlist update (docs/PARITY-INVARIANT.md).
REFUSAL_ALLOWLIST: frozenset[str] = frozenset({
    "ib-refusal-uikit-macos-cross-compile",
    "assets-refusal-json-and-device-validation",
})
NEEDS_HARDWARE_ALLOWLIST: frozenset[str] = frozenset()


def _read_text(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _parse_module(rel: str) -> ast.Module:
    return ast.parse(_read_text(rel), filename=rel)


def _find_assign(tree: ast.Module, name: str) -> ast.expr | None:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return node.value
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == name and node.value is not None:
                return node.value
    return None


def _literal_value(tree: ast.Module, name: str) -> Any:
    node = _find_assign(tree, name)
    if node is None:
        raise ValueError(f"missing assignment {name!r}")
    return ast.literal_eval(node)


def _class_assign(tree: ast.Module, cls_name: str, attr_name: str) -> Any:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls_name:
            for item in node.body:
                if isinstance(item, ast.Assign):
                    for target in item.targets:
                        if isinstance(target, ast.Name) and target.id == attr_name:
                            return ast.literal_eval(item.value)
    raise ValueError(f"missing {cls_name}.{attr_name}")


def _extract_ib_summary() -> dict[str, Any]:
    selftest_text = _read_text("scripts/ib/selftest.py")
    selftest_tree = ast.parse(selftest_text, filename="scripts/ib/selftest.py")
    matrix_tree = _parse_module("scripts/ib/matrix.py")

    matrix_rows_node = _find_assign(matrix_tree, "ROWS")
    matrix_rows_count = len(matrix_rows_node.elts) if isinstance(matrix_rows_node, ast.List) else 0
    matrix_counts = _literal_value(selftest_tree, "MATRIX_COUNTS")

    # Parse oracle doc/file/watch counts directly from Reader.test_record_is_present
    m_26 = re.search(r'\("26",\s*(\d+),\s*(\d+)\)', selftest_text)
    m_27 = re.search(r'\("27",\s*(\d+),\s*(\d+)\)', selftest_text)
    m_watch = re.search(r'len\(r\["watch"\]\)\),\s*\(docs,\s*files,\s*(\d+)\)', selftest_text)
    if not (m_26 and m_27 and m_watch):
        raise ValueError("could not extract oracle record counts from scripts/ib/selftest.py")

    # Count watch equal-order and refused lists from test_watchkit_storyboards
    m_wo = re.search(r'if v == "equal-order"\),\s*(\[.*?\])', selftest_text, re.S)
    m_wr = re.search(r'if v\.startswith\("refused"\)\),\s*(\[.*?\])', selftest_text, re.S)
    m_weq = re.search(r'sum\(v == "equal" for v in res\.values\(\)\),\s*(\d+)', selftest_text)
    m_wruns = re.search(r'assertEqual\(len\(runs\),\s*(\d+)\)', selftest_text)
    if not (m_wo and m_wr and m_weq and m_wruns):
        raise ValueError("could not extract watch storyboard counts from scripts/ib/selftest.py")

    watch_equal_order = len(ast.literal_eval(m_wo.group(1)))
    watch_refused = len(ast.literal_eval(m_wr.group(1)))
    watch_equal = int(m_weq.group(1))
    watch_runs = int(m_wruns.group(1))

    # Count REJECT and MUTATIONS inside Compiler class
    reject_count = len(_class_assign(selftest_tree, "Compiler", "REJECT"))
    # MUTATIONS contains module-level expressions, so count list elements from AST
    mutations_count = 0
    for node in selftest_tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Compiler":
            for item in node.body:
                if isinstance(item, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "MUTATIONS" for t in item.targets
                ):
                    if isinstance(item.value, ast.List):
                        mutations_count = len(item.value.elts)

    m_font = re.search(r'got,\s*\{"equal":\s*(\d+),\s*"refused":\s*(\d+),\s*"WRONG":\s*(\d+)\}', selftest_text)
    if not m_font:
        raise ValueError("could not extract font metrics counts from scripts/ib/selftest.py")

    return {
        "matrix_rows": matrix_rows_count,
        "matrix_parsed": matrix_counts[1],
        "matrix_compiled": matrix_counts[2],
        "matrix_equal": matrix_counts[3],
        "matrix_unsupported": matrix_counts[4],
        "oracle_xcode26_documents": int(m_26.group(1)),
        "oracle_xcode26_files": int(m_26.group(2)),
        "oracle_xcode27_documents": int(m_27.group(1)),
        "oracle_xcode27_files": int(m_27.group(2)),
        "oracle_watch_runs": int(m_watch.group(1)),
        "watch_equal": watch_equal,
        "watch_equal_order": watch_equal_order,
        "watch_refused": watch_refused,
        "watch_runs_compared": watch_runs,
        "font_metrics_equal": int(m_font.group(1)),
        "font_metrics_refused": int(m_font.group(2)),
        "font_metrics_wrong": int(m_font.group(3)),
        "compiler_mutations": mutations_count,
        "compiler_reject_cases": reject_count,
    }


def _extract_assets_summary() -> dict[str, Any]:
    tree = _parse_module("scripts/assets/selftest_unified.py")
    expected_node = _find_assign(tree, "EXPECTED")
    if not isinstance(expected_node, ast.Dict):
        raise ValueError("missing EXPECTED dict in scripts/assets/selftest_unified.py")

    cars_by_platform: dict[str, int] = {}
    cases_by_platform: dict[str, int] = {}
    for k_node, v_node in zip(expected_node.keys, expected_node.values):
        key = ast.literal_eval(k_node)
        val = ast.literal_eval(v_node)
        plat = key.rsplit("-", 1)[1]
        cases_by_platform[plat] = cases_by_platform.get(plat, 0) + 1
        if val[0] is not None:
            cars_by_platform[plat] = cars_by_platform.get(plat, 0) + 1

    catalogues_node = _find_assign(tree, "CATALOGUES")
    refused_node = _find_assign(tree, "REFUSED")
    noted_node = _find_assign(tree, "NOTED")
    bundle_node = _find_assign(tree, "BUNDLE")
    modules_node = _find_assign(tree, "MODULES")

    for label, node in (
        ("CATALOGUES", catalogues_node),
        ("REFUSED", refused_node),
        ("NOTED", noted_node),
        ("BUNDLE", bundle_node),
        ("MODULES", modules_node),
    ):
        if node is None:
            raise ValueError(f"missing {label} in scripts/assets/selftest_unified.py")

    refused_keys = sorted(ast.literal_eval(k) for k in refused_node.keys) if isinstance(refused_node, ast.Dict) else []
    noted_keys = sorted(ast.literal_eval(k) for k in noted_node.keys) if isinstance(noted_node, ast.Dict) else []

    scaler_text = _read_text("scripts/assets/selftest_scaler_718.py")
    m_fetches = re.search(r"len\(recs\)\s*==\s*(\d+)\s*and\s*ties\s*==\s*(\d+)", scaler_text)
    m_sub = re.search(r"len\(subnormal_fetches\)\s*==\s*(\d+)", scaler_text)

    return {
        "catalogues": len(catalogues_node.keys) if isinstance(catalogues_node, ast.Dict) else 0,
        "expected_cases": sum(cases_by_platform.values()),
        "expected_cars": sum(cars_by_platform.values()),
        "cars_by_platform": dict(sorted(cars_by_platform.items())),
        "cases_by_platform": dict(sorted(cases_by_platform.items())),
        "modules": len(modules_node.elts) if isinstance(modules_node, ast.Tuple) else 0,
        "refused_cases": len(refused_keys),
        "refused_keys": refused_keys,
        "noted_cases": len(noted_keys),
        "noted_keys": noted_keys,
        "icon_composer_targets": len(bundle_node.keys) if isinstance(bundle_node, ast.Dict) else 0,
        "scaler_718_fetches": int(m_fetches.group(1)) if m_fetches else 0,
        "scaler_718_half_ties": int(m_fetches.group(2)) if m_fetches else 0,
        "scaler_718_subnormal_midpoints": int(m_sub.group(1)) if m_sub else 0,
    }


def _extract_coredata_summary() -> dict[str, Any]:
    cd_tree = _parse_module("scripts/appletools/coredata.py")
    selftest_text = _read_text("scripts/appletools/selftest.py")

    attr_types = _literal_value(cd_tree, "ATTR_TYPE")
    delete_rules = _literal_value(cd_tree, "DELETE_RULE")
    codegen = _literal_value(cd_tree, "CODEGEN")
    attr_keys = _literal_value(cd_tree, "ATTR_KEYS")
    entity_keys = _literal_value(cd_tree, "ENTITY_KEYS")
    rel_keys = _literal_value(cd_tree, "REL_KEYS")

    # Parse Xcode 27 compare group counts asserted in appletools/selftest.py
    groups: dict[str, dict[str, int]] = {}
    for m in re.finditer(r'"(\w+):\s*(\d+)\s*of\s*(\d+)"', selftest_text):
        groups[m.group(1)] = {"equal": int(m.group(2)), "total": int(m.group(3))}
    if not groups:
        raise ValueError("could not extract Xcode 27 compare group counts from scripts/appletools/selftest.py")

    cd_text = _read_text("scripts/appletools/coredata.py")
    unsupported_raises = len(re.findall(r"raise Unsupported\(", cd_text))

    return {
        "attribute_types": sorted(attr_types.keys()),
        "attribute_type_count": len(attr_types),
        "delete_rules": sorted(delete_rules.keys()),
        "codegen_types": [c for c in codegen if c is not None],
        "attribute_keys_count": len(attr_keys),
        "entity_keys_count": len(entity_keys),
        "relationship_keys_count": len(rel_keys),
        "unsupported_raise_sites": unsupported_raises,
        "xcode27_compare_groups": groups,
    }


def _extract_scenekit_summary() -> dict[str, Any]:
    scn_tree = _parse_module("scripts/scenekit/scntool.py")
    selftest_tree = _parse_module("scripts/scenekit/selftest_scntool.py")

    chains = _literal_value(scn_tree, "CLASS_CHAINS")
    formats = _literal_value(scn_tree, "SUPPORTED_FORMATS")
    tex_exts = _literal_value(scn_tree, "TEXTURE_EXTS")
    usd_exts = _literal_value(scn_tree, "USD_EXTS")
    metal_exts = _literal_value(scn_tree, "METAL_EXTS")

    test_count = 0
    for node in selftest_tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "TestScntool":
            test_count = sum(
                1 for item in node.body
                if isinstance(item, ast.FunctionDef) and item.name.startswith("test_")
            )
    scn_classes = sorted(k for k in chains if k.startswith("SCN"))
    return {
        "scn_class_count": len(scn_classes),
        "scn_classes": scn_classes,
        "supported_formats": list(formats),
        "texture_extensions": len(tex_exts),
        "usd_extensions": len(usd_exts),
        "metal_extensions": len(metal_exts),
        "selftest_cases": test_count,
    }


def _scenekit_features() -> list[dict[str, Any]]:
    return [
        _feature(
            "scn-nskeyed-archiver-writer",
            "NSKeyedArchiver binary plist (.scn) writer and validator",
            "partial",
            ALL_PLATFORMS,
            "Encodes deterministic bplist00 NSKeyedArchiver archives with version 100000, $top.root, UID bounds/cycle checks and SCNScene root validation. Pending Apple Xcode .scn oracle comparison.",
            "scripts/scenekit/scntool.py (archive_nskeyed, validate_nskeyed_archive)",
        ),
        _feature(
            "scn-scene-graph-classes",
            "SceneKit scene graph classes (SCNScene, SCNNode, SCNGeometry, SCNBox, SCNSphere)",
            "partial",
            ALL_PLATFORMS,
            "Archives SCNScene, SCNNode with column-major SCNMatrix4 float32 transforms, SCNGeometry, SCNBox and SCNSphere with Apple inheritance chains. Pending Apple Xcode .scn oracle comparison.",
            "scripts/scenekit/scntool.py (CLASS_CHAINS); scripts/scenekit/selftest_scntool.py",
        ),
        _feature(
            "scn-materials-cameras-lights",
            "SCNMaterial, SCNMaterialProperty, SCNCamera and SCNLight",
            "partial",
            ALL_PLATFORMS,
            "Encodes physically based material properties, perspective/ortho cameras (yfov/ymag) and ambient/directional/omni/spot lights. Pending Apple Xcode .scn oracle comparison.",
            "scripts/scenekit/scntool.py (make_material, make_camera, make_light)",
        ),
        _feature(
            "scn-collada-dae-conversion",
            "COLLADA (.dae) to .scn conversion via --convert --format c3d",
            "partial",
            ALL_PLATFORMS,
            "Parses COLLADA XML meshes (triangles, polylist, polygons, tristrips), normals, UVs, multi-geometry nodes, material bindings, cameras, lights and transforms. Pending Apple Xcode .scn oracle comparison.",
            "scripts/scenekit/scntool.py (compile_dae); scripts/scenekit/selftest_scntool.py",
        ),
        _feature(
            "scn-scnassets-catalog-compilation",
            ".scnassets catalog compilation and SCNIndex.plist",
            "partial",
            ALL_PLATFORMS,
            "Compiles .dae and validates .scn scenes, copies textures/USDZ/Metal sidecars, rejects symlink escapes, dotfiles and collisions, and writes deterministic SCNIndex.plist. Pending Apple Xcode .scn oracle comparison.",
            "scripts/scenekit/scntool.py (compile_scnassets); scripts/scenekit/selftest_scntool.py",
        ),
        _feature(
            "scn-cli-flags-and-compression",
            "scntool CLI flags (--sdk, --target-version, --resources-folder-path, --compress)",
            "partial",
            ALL_PLATFORMS,
            "Supports standard Xcode scntool conversion and catalog flags, compressing only explicit geometry buffers during .dae compilation without mutating opaque .scn blobs.",
            "scripts/scenekit/scntool.py (_build_parser); scripts/scenekit/selftest_scntool.py",
        ),
        _feature(
            "scn-malformed-input-rejection",
            "Malformed .dae, .scn, symlink/device and CLI option rejection",
            "partial",
            ALL_PLATFORMS,
            "Rejects broken XML, non-COLLADA roots, unresolved geometry refs, out-of-bounds indices, cyclic/invalid .scn archives, symlinks, FIFOs, oversized files and output symlink targets with clean ScnError exits.",
            "scripts/scenekit/selftest_scntool.py (test_malformed_inputs_and_archive_validator_rejected)",
        ),
    ]


def _feature(
    fid: str,
    name: str,
    status: str,
    platforms: list[str],
    details: str,
    evidence: str,
) -> dict[str, Any]:
    if status not in STATUS_LABELS:
        raise ValueError(f"invalid status {status!r} for feature {fid!r}")
    return {
        "id": fid,
        "name": name,
        "status": status,
        "status_label": STATUS_LABELS[status],
        "platforms": platforms,
        "details": details,
        "evidence": evidence,
    }


def _interface_features() -> list[dict[str, Any]]:
    return [
        _feature(
            "ib-nib-reader-roundtrip",
            "NIBArchive reader and byte-exact round-trip writer",
            "matched",
            ["iOS", "macOS", "tvOS", "visionOS"],
            "Parses and re-serialises every recorded compiled NIB archive byte-for-byte with key-order termination checks.",
            "scripts/ib/nibarchive.py; scripts/ib/selftest.py",
        ),
        _feature(
            "ib-xib-custom-view",
            "UIKit XIB custom view root and class mangling",
            "matched",
            ["iOS", "visionOS"],
            "Compiles custom-view XIB roots with UIClassSwapper and Swift class-name mangling equal to ibtool.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-uikit-subviews-labels-images",
            "UIImageView and UILabel subviews, frames, colours and fonts",
            "matched",
            ["iOS", "visionOS"],
            "Compiles UIImageView and UILabel hierarchies with frames, system colours and font descriptors byte-equal to ibtool.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-autolayout-constraints",
            "UIKit Auto Layout constraints (leading, trailing, centre, size)",
            "matched",
            ["iOS", "tvOS", "visionOS"],
            "Compiles Auto Layout constraints including relations, multipliers, priorities, margins and self-owned rules.",
            "scripts/ib/autolayout.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-constraint-owner-order",
            "Constraint owner grouping and deterministic ordering",
            "matched",
            ["iOS", "tvOS", "visionOS"],
            "Places constraints in ibtool's exact owner group order across all measured sibling item types.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-iboutlet-ibaction-connections",
            "IBOutlet and IBAction runtime connections",
            "matched",
            ["iOS", "macOS", "tvOS", "visionOS"],
            "Emits UIRuntimeOutletConnection, UIRuntimeEventConnection and AppKit target-action records matching ibtool.",
            "scripts/ib/xib2nib.py; scripts/ib/macnib.py",
        ),
        _feature(
            "ib-storyboard-info-plist",
            "UIKit storyboard Info.plist assembly",
            "matched",
            ["iOS", "tvOS", "visionOS"],
            "Writes storyboardc Info.plist with entry point and controller-to-NIB mappings byte-equal to ibtool.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-navigation-controller",
            "UINavigationController and navigation bar items",
            "matched",
            ["iOS", "visionOS"],
            "Compiles navigation controllers, navigation items with or without titles, and bar button actions.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-tableview-prototype-cells",
            "UITableView with prototype cells and accessories",
            "matched",
            ["iOS", "visionOS"],
            "Compiles table views with one or more nested prototype cell archives and supported accessory types.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-top-level-cell-tap-xibs",
            "Top-level table cells, reusable views and tap recognisers",
            "matched",
            ["iOS"],
            "Compiles measured top-level cell, reusable view and single-tap gesture recogniser XIBs or refuses unmeasured combinations.",
            "scripts/ib/selftest.py (test_top_level_cells_608)",
        ),
        _feature(
            "ib-segues-show-present-embed",
            "Show, presentation and embed segues with container views",
            "matched",
            ["iOS", "visionOS"],
            "Compiles show, modal presentation and embed segue templates and sizes embedded views to their container.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-unwind-segue-exit",
            "Unwind segues and exit placeholder",
            "matched",
            ["iOS", "visionOS"],
            "Compiles UIStoryboardUnwindSegueTemplate and exit placeholder connections equal to ibtool.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-size-class-trait-storage",
            "Size-class variations and trait storage",
            "matched",
            ["iOS", "visionOS"],
            "Compiles widthClass and heightClass variations into _UITraitStorageList and _UIAttributeTraitStorage.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-safe-area-layout-guides",
            "Safe-area and legacy top/bottom layout guides",
            "matched",
            ["iOS", "tvOS", "visionOS"],
            "Compiles UILayoutGuide safe-area constraints on iOS and _UILayoutGuide top/bottom guides on tvOS.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-launch-screen-storyboard",
            "Launch screen storyboard compilation",
            "matched",
            ["iOS"],
            "Compiles LaunchScreen.storyboardc with safe-area guide, label, constraints and Info.plist byte-equal to ibtool.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-uibutton-configurations-styles",
            "UIButton configurations, modern styles and legacy types",
            "matched",
            ["iOS", "tvOS", "visionOS"],
            "Compiles UIButtonConfiguration, plain/tinted/gray/filled styles and five measured legacy button types.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-system-symbol-images",
            "SF Symbol placeholder images on buttons and image views",
            "matched",
            ["iOS", "tvOS", "visionOS"],
            "Compiles UIImageNibPlaceholder entries for system symbol images on buttons and image views.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-text-styles-fonts-colours",
            "UIKit text styles, weights, italic, named fonts and colours",
            "matched",
            ["iOS", "tvOS", "visionOS"],
            "Compiles measured UIFontDescriptor text styles, weights, named fonts, custom colours and system colours.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-tab-bar-controller",
            "UITabBarController compilation",
            "matched",
            ["iOS", "visionOS"],
            "Compiles tab bar controllers and measured tab bar items equal to ibtool.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-split-view-controller",
            "UISplitViewController compilation",
            "matched",
            ["iOS", "visionOS"],
            "Compiles split view controller storyboards equal to ibtool.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-page-view-controller",
            "UIPageViewController compilation",
            "matched",
            ["iOS", "visionOS"],
            "Compiles page view controller storyboards equal to ibtool.",
            "scripts/ib/xib2nib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-unreachable-scene-pruning",
            "Unreachable scene pruning",
            "matched",
            ["iOS", "macOS", "tvOS", "visionOS"],
            "Skips scenes unreachable from the entry point and emits a warning on macOS window controllers, matching ibtool.",
            "scripts/ib/selftest.py (test_unreachable_scenes_are_not_compiled)",
        ),
        _feature(
            "ib-macos-mainmenu-xib",
            "AppKit MainMenu XIB and menu bar with key equivalents",
            "matched",
            ["macOS"],
            "Compiles NSMenu, NSMenuItem, File/Edit menus, modifier key equivalents and recent documents menu byte-equal to ibtool.",
            "scripts/ib/macnib.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-macos-window-storyboard-assembly",
            "AppKit storyboard assembly with UUIDs and controllers",
            "supported",
            ["macOS"],
            "Compiles macOS .storyboardc bundles with consistent random NSViewController UUIDs matching Info.plist and NIBs.",
            "scripts/ib/macnib.py; scripts/ib/selftest.py",
        ),
        _feature(
            "ib-macos-appkit-controls",
            "AppKit controls (button, check box, pop-up, image, secure field)",
            "matched",
            ["macOS"],
            "Compiles measured AppKit buttons, check boxes, pop-up buttons, image views and secure text fields byte-equal to ibtool.",
            "scripts/ib/appkit.py; scripts/ib/matrix.py",
        ),
        _feature(
            "ib-macos-table-view-tiling",
            "AppKit scroll view and NSTableView column tiling model",
            "matched",
            ["macOS"],
            "Lays out 1-to-4 column table views inside scroll views matching all 57 fitted ibtool geometry samples.",
            "scripts/ib/tiling.py; scripts/ib/aktile.py; scripts/ib/selftest_mac_tile.py",
        ),
        _feature(
            "ib-macos-constraint-frame-solving",
            "AppKit Auto Layout frame solving and solved-frame preservation",
            "matched",
            ["macOS"],
            "Solves AppKit window frames from constraints and preserves frames that already satisfy constraints.",
            "scripts/ib/aklayout.py; scripts/ib/selftest_mac_layout.py",
        ),
        _feature(
            "ib-macos-colour-conversion",
            "AppKit colour-space conversion to generic RGB",
            "partial",
            ["macOS"],
            "Matches ibtool's colour exposure where proven and refuses unmeasured or unproven colour inputs.",
            "scripts/ib/akcolor.py; scripts/ib/selftest_mac_color.py",
        ),
        _feature(
            "ib-macos-font-metrics-widths",
            "AppKit per-font text width metrics (Xcode 26 and 27)",
            "matched",
            ["macOS"],
            "Matches all 1,062 measured title widths across 56 font specs on both Xcode 26 and 27, refusing unmeasured characters.",
            "scripts/ib/font_metrics_626.json.gz; scripts/ib/selftest.py",
        ),
        _feature(
            "ib-macos-deployment-targets",
            "macOS deployment target range (10.13 to 27.0, forward >= 28.0 unmeasured)",
            "matched",
            ["macOS"],
            "Matches Xcode 26 and 27 outputs across measured macOS deployment targets (10.13 to 27.0), accepts unmeasured targets >= 28.0 using the macOS 15+ format, and refuses targets below 10.13.",
            "scripts/ib/selftest.py; scripts/ib/selftest_mac_story.py",
        ),
        _feature(
            "ib-watchkit-storyboards",
            "WatchKit storyboard compilation and linking",
            "partial",
            ["watchOS"],
            "Matches 36 WatchKit fixtures byte-for-byte and 11 up to hash-bucket order across 648 runs, and reproduces Apple ibtool failure diagnostics for the 3 unmeasured notification shapes.",
            "scripts/ib/watchsb.py; scripts/ib/selftest_watch.py",
        ),
        _feature(
            "ib-uikit-xcode27-parity",
            "Full Xcode 26 and Xcode 27 oracle corpus comparison",
            "matched",
            ["iOS", "macOS", "tvOS", "watchOS", "visionOS"],
            "Compares 3,598 Xcode 26 files and 3,601 Xcode 27 files via ibcompare.py with zero unexplained mismatches.",
            "scripts/ib/ibcompare.py; scripts/ib/selftest.py",
        ),
        _feature(
            "ib-refusal-unmeasured-shapes",
            "Refusal of invalid or unmeasured segue, button, font, colour and constraint shapes",
            "partial",
            ["iOS", "macOS", "tvOS", "visionOS"],
            "Compiles borderless buttons, checkbox state off, services/window system menus, animationBehavior, meta fonts with accurate typeface/flags, windowFrameColor, regularSquare bezelStyle and Xcode 27 UIKit shapes; still refuses invalid trait keys, cross-runtime mismatches, bogus enum values and unknown attributes. Newly enabled shapes are not yet byte-verified against Apple ibtool.",
            "scripts/ib/selftest.py (Compiler.ACCEPTED, Compiler.REJECT); scripts/ib/selftest_mac_story.py",
        ),
        _feature(
            "ib-refusal-window-struts-target-over-27",
            "Non-standard window struts and forward macOS deployment targets (>= 28.0)",
            "partial",
            ["macOS"],
            "Accepts window position mask strut and sizable flags with YES/NO values and forward deployment targets above 27.0 while still refusing unknown mask keys or non-boolean values. Not yet byte-verified against Apple ibtool for sizable flags or targets >= 28.0.",
            "scripts/ib/macnib.py; scripts/ib/selftest.py (test_corpus551_struts_and_forward_targets)",
        ),
        _feature(
            "ib-refusal-watch-notification-gaps",
            "WatchKit notification diagnostic parity (missing image/category/outlet)",
            "matched",
            ["watchOS"],
            "Reproduces Apple ibtool Xcode 26.0 and 27.0 failure diagnostics for watch624/NotifyImage, watch624/NotifyNoCategory and watch624/NotifyNoOutlet without writing partial storyboards.",
            "scripts/ib/watchsb.py; scripts/ib/selftest.py (test_notification_diagnostics)",
        ),
        _feature(
            "ib-refusal-uikit-macos-cross-compile",
            "Refusal of cross-toolkit XIB and storyboard inputs",
            "refusal",
            ["iOS", "macOS"],
            "Intentional invalid-input refusal (internal module split): xib2nib.py CLI dispatches Cocoa files to macnib, while inner UIKit/AppKit helpers refuse cross-toolkit inputs.",
            "scripts/ib/selftest.py (test_unsupported_input_is_rejected); scripts/ib/macnib.py",
        ),
        _feature(
            "ib-refusal-unmeasured-macos-elements",
            "macOS touchBar, web view without prefs, classed stack view, tab tool tip and generic greys",
            "partial",
            ["macOS"],
            "Serialises NSTouchBar controller content (validating children), defaults missing wkPreferences inside wkWebViewConfiguration (configuration remains required), compiles stack views with customClass, tabViewItem tool tips and genericGamma22GrayColorSpace greys in 0..1. Not yet byte-verified against Apple ibtool.",
            "scripts/ib/appkit.py; scripts/ib/aksb.py; scripts/ib/selftest_mac.py; scripts/ib/selftest_mac_story.py",
        ),
        _feature(
            "ib-refusal-broken-xml-duplicate-attrs",
            "Refusal of malformed XML and duplicate attributes",
            "supported",
            ["iOS", "macOS", "tvOS", "watchOS", "visionOS"],
            "Input-validation parity: refuses malformed XML and duplicate attributes, matching ibtool error cases such as accessibility-order-lguNone.storyboard.",
            "scripts/ib/selftest.py; scripts/ib/selftest_uikit.py",
        ),
    ]


def _asset_features() -> list[dict[str, Any]]:
    return [
        _feature(
            "assets-image-sets-png-scales",
            "Image sets with 1x, 2x, 3x PNG scales and idioms",
            "matched",
            ALL_PLATFORMS,
            "Compiles multi-scale and multi-idiom PNG image sets with template, lossless and dark-mode variants byte-equal to actool 25098.",
            "scripts/assets/unicar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-image-set-variants",
            "Size-class, direction, gamut, memory and screen-width variants",
            "matched",
            ALL_PLATFORMS,
            "Compiles display-P3/sRGB gamut, RTL/LTR direction, watch screen-width and size-class image variants byte-equal to actool.",
            "scripts/assets/unicar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-image-set-resizing-insets",
            "9-part slicing resizing caps and alignment insets",
            "matched",
            ALL_PLATFORMS,
            "Compiles 9-part stretch/tile resizing metadata and alignment insets; refuses slicing combined with alignment insets.",
            "scripts/assets/unicar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-image-set-jpeg-exif",
            "JPEG image sets with EXIF orientation",
            "matched",
            ALL_PLATFORMS,
            "Compiles JPEG image entries including EXIF orientation tags byte-equal to actool across all platforms.",
            "scripts/assets/jpegfile.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-image-set-16bit-grey-deep",
            "16-bit and greyscale PNG image sets (sheet and standalone)",
            "matched",
            ALL_PLATFORMS,
            "Compiles 8-bit and 16-bit grey, grey-alpha, RGB and RGBA PNG assets on sheets and standalone renditions.",
            "scripts/assets/unicar.py; scripts/assets/selftest_unified.py (deep)",
        ),
        _feature(
            "assets-colour-sets-spaces-appearances",
            "Colour sets (sRGB, Display P3, grey, extended linear, appearances)",
            "matched",
            ALL_PLATFORMS,
            "Compiles string and numeric colour components across sRGB, Display P3, gray-gamma-22, extended-gray and extended-linear-srgb.",
            "scripts/assets/unicar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-system-colour-references",
            "System colour references across platforms",
            "matched",
            ALL_PLATFORMS,
            "Resolves iOS, macOS, tvOS, watchOS and universal system colour references matching actool byte-for-byte.",
            "scripts/assets/syscolours.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-data-sets",
            "Data sets with explicit or extension-inferred UTIs",
            "matched",
            ALL_PLATFORMS,
            "Compiles binary and text data sets into Assets.car byte-equal to actool; notes UTIs inferred from file extensions.",
            "scripts/assets/unicar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-sprite-atlases",
            "Sprite atlases with namespaces, variants and lossless mode",
            "matched",
            ALL_PLATFORMS,
            "Packs sprite atlases including provides-namespace folders, dark/scale/idiom/direction variants, grey/SVG members and lossless mode.",
            "scripts/assets/unicar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-texture-sets-probe",
            "Texture sets and Metal texture slot packing (non-ASTC)",
            "matched",
            ALL_PLATFORMS,
            "Matches 60 of 60 texture probe cars across all 5 platforms in Xcode 26 and 27 using numpy-backed texturecar.py.",
            "scripts/assets/texturecar.py; scripts/assets/compare_texture_probe_528.py",
        ),
        _feature(
            "assets-texture-sets-astc",
            "ASTC-compressed texture sets",
            "partial",
            ALL_PLATFORMS,
            "Compiles ASTC textures using an alternate encoder with a diagnostic note; refused when INIX_ACTOOL_STRICT=1.",
            "scripts/assets/selftest_unified.py (NOTED: astc)",
        ),
        _feature(
            "assets-lossy-compression",
            "Lossy image and sprite atlas compression",
            "partial",
            ALL_PLATFORMS,
            "Compresses lossy-marked image sets with a diagnostic note; refused when INIX_ACTOOL_STRICT=1.",
            "scripts/assets/selftest_unified.py (NOTED: lossy)",
        ),
        _feature(
            "assets-svg-vector-basic",
            "SVG vector assets (shapes, transforms, opacity, clip paths, preserved vector)",
            "matched",
            ALL_PLATFORMS,
            "Rasterises and preserves straight-edged SVG drawings with paints, CSS classes, use/symbol elements and clip paths byte-equal to actool.",
            "scripts/assets/svgdraw.py; scripts/assets/vectorcar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-svg-curves-slanted-edges",
            "SVG curves, arcs and slanted anti-aliased strokes",
            "partial",
            ALL_PLATFORMS,
            "Renders curves and slanted edges within single-level pixel differences with a note; refused under INIX_ACTOOL_STRICT=1.",
            "scripts/assets/selftest_unified.py (NOTED: curves, group-edge, shape-edge)",
        ),
        _feature(
            "assets-pdf-vector-basic",
            "PDF single-page vector assets (paths, forms, clips, preserved vector)",
            "matched",
            ALL_PLATFORMS,
            "Parses and renders straight-edged PDF 1.4 pages with Form XObjects and clip paths byte-equal to actool.",
            "scripts/assets/pdfdraw.py; scripts/assets/vectorcar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-pdf-plain-grey-profile",
            "PDF assets with plain grey colour profile",
            "partial",
            ALL_PLATFORMS,
            "Compiles plain-grey PDF assets with a note that the embedded PDF copy can differ from actool; refused in strict mode.",
            "scripts/assets/selftest_unified.py (NOTED: pdf-grey)",
        ),
        _feature(
            "assets-sf-symbol-sets",
            "SF Symbol template sets (v1.0 to v7.0, variable weights, layers, sizes)",
            "matched",
            ALL_PLATFORMS,
            "Compiles SF Symbol templates with baseline/capline/margin guides, variable weights, layer trees and custom point sizes byte-equal to actool.",
            "scripts/assets/symbolcar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-sf-symbol-noted-cases",
            "SF Symbol templates with arcs, unguided glyphs, rx=0 or far coordinates",
            "partial",
            ALL_PLATFORMS,
            "Emits a note for symbol-arc, symbol-guess, symbol-round and symbol-far where single pixels can differ; refused in strict mode.",
            "scripts/assets/selftest_unified.py (NOTED)",
        ),
        _feature(
            "assets-symbol-code-generation",
            "Generated Swift, Objective-C and plist asset symbol files",
            "matched",
            ALL_PLATFORMS,
            "Writes Swift asset symbols, ObjC headers, framework-filtered output and symbol index plists matching actool digests.",
            "scripts/assets/selftest_unified.py (assetnames, resources, frameworks)",
        ),
        _feature(
            "assets-app-icons-ios-watch",
            "iOS and watchOS app icon sets (primary, alternate, every size)",
            "matched",
            ["iOS", "watchOS"],
            "Compiles primary and alternate iOS/watchOS app icons and partial Info.plist icon names byte-equal to actool.",
            "scripts/assets/unicar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-app-icons-macos-icns",
            "macOS app icons and .icns generation (palette, grey, RGB, sRGB, 16-bit)",
            "matched",
            ["macOS"],
            "Compiles full 10-slot macOS .icns sets including 16-bit ordered dither and gAMA 1.0 linear PNGs without requiring numpy for unscaled sets.",
            "scripts/assets/icnsmac.py; scripts/assets/maccar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-macos-icon-scaler-718",
            "macOS Core Image Lanczos-3 icon scaler (chained 2x stages up to 1024 px)",
            "partial",
            ["macOS"],
            "Models Core Image bilinear fetch truncation across 4,555 measured fetches (3,019 half ties, 50 subnormal midpoints) with uncertainty guard.",
            "scripts/assets/ciscale_669.py; scripts/assets/selftest_scaler_718.py",
        ),
        _feature(
            "assets-macos-icon-enlargement",
            "macOS app icon enlargement from 16/32 px sources",
            "partial",
            ["macOS"],
            "Writes a note when actool enlarges a small macOS icon set; refused under INIX_ACTOOL_STRICT=1.",
            "scripts/assets/selftest_unified.py (NOTED: small-icon)",
        ),
        _feature(
            "assets-tvos-brand-assets-launch",
            "tvOS brand assets, layered image stacks and launch images (tvOS 13+)",
            "matched",
            ["tvOS"],
            "Compiles tvOS Top Shelf images, 1-to-6 layer image stacks, alternate icons and tvOS 13+ launch images byte-equal to actool.",
            "scripts/assets/tvcar.py; scripts/assets/unicar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-visionos-image-stacks",
            "visionOS solid image stacks and multi-layer app icons",
            "matched",
            ["visionOS"],
            "Compiles 32 px and 1024 px visionOS solid image stacks and app icons with two or more layers byte-equal to actool.",
            "scripts/assets/visioncar.py; scripts/assets/unicar.py; scripts/assets/selftest_unified.py",
        ),
        _feature(
            "assets-watchos-complications",
            "watchOS complication sets",
            "matched",
            ["watchOS"],
            "Compiles watchOS complication sets into Assets.car byte-equal to actool and skips them safely on iOS.",
            "scripts/assets/unicar.py; scripts/assets/selftest_unified.py (complications)",
        ),
        _feature(
            "assets-icon-composer-bundles",
            "Icon Composer (.icon) bundles",
            "partial",
            ["iOS", "macOS", "tvOS", "visionOS"],
            "Renders flat Icon Composer layers without glass, specular or glow effects and notes the omission; refused in strict mode.",
            "scripts/assets/iconcar.py; scripts/assets/selftest_unified.py (BUNDLE)",
        ),
        _feature(
            "assets-direction-ordering-note",
            "Image sets mixing directed and undirected entries",
            "partial",
            ALL_PLATFORMS,
            "Compiles mixed direction entries with a note that actool output varies between runs; refused under INIX_ACTOOL_STRICT=1.",
            "scripts/assets/selftest_unified.py (NOTED: directions)",
        ),
        _feature(
            "assets-security-containment",
            "Path containment, symlink-loop and parser DoS/decompression guards",
            "supported",
            ALL_PLATFORMS,
            "Blocks path traversal, symlink escapes/DAGs, device files, ReDoS patterns, XML/use bombs and oversized PNG/PDF/SVG allocations.",
            "scripts/assets/selftest_unified.py (security)",
        ),
        _feature(
            "assets-refusal-pdf-text-cmyk-image",
            "PDF text, CMYK colours and inline images",
            "partial",
            ALL_PLATFORMS,
            "Renders PDF text operators with built-in glyph outlines, converts CMYK colours to sRGB, and decodes inline BI/ID/EI images as vector colour runs on Linux; noted and refused in strict mode.",
            "scripts/assets/pdfdraw.py; scripts/assets/selftest_unified.py (NOTED: pdf-text, pdf-cmyk, pdf-image)",
        ),
        _feature(
            "assets-refusal-svg-text-filter-oversized",
            "SVG text, filters and >65535 px dimensions",
            "partial",
            ALL_PLATFORMS,
            "Renders SVG text elements with built-in glyph outlines, executes blur/drop-shadow/offset/flood/color-matrix filters, and scales dimensions above 65,535 px proportionally to fit CoreUI 16-bit limits; still refuses broken XML, infinite numbers and micro-dashes.",
            "scripts/assets/svgdraw.py; scripts/assets/vectorcar.py; scripts/assets/selftest_unified.py (NOTED: svg-text, svg-filter, svg-wide)",
        ),
        _feature(
            "assets-refusal-heic-data-files",
            "HEIC/HEIF container parsing, decoder hook and data-set passthrough",
            "supported",
            ALL_PLATFORMS,
            "Parses ISOBMFF/HEIC/HEIF metadata (dimensions, alpha, rotation, bit depth, UTI), decodes via installed Linux decoder (pillow-heif/heif-convert/ImageMagick/ffmpeg), and passes HEIC files through data sets and sticker packs losslessly.",
            "scripts/assets/heicfile.py; scripts/assets/unicar.py",
        ),
        _feature(
            "assets-refusal-sticker-packs",
            "iMessage sticker packs (.xcstickers / .stickerpack / .sticker / .stickersequence / .stickersiconset)",
            "supported",
            ["iOS"],
            "Compiles .xcstickers catalogues into .stickerpack directories with Info.plist, validated media assets (including HEIC), animated .stickersequence frames, .stickersiconset PNGs, and partial Info.plist entries.",
            "scripts/assets/stickercar.py; scripts/assets/selftest_unified.py (REFUSED: stickers-bad-grid)",
        ),
        _feature(
            "assets-refusal-icon-composer-watchos",
            "Standalone Icon Composer bundles on watchOS",
            "partial",
            ["watchOS"],
            "Compiles standalone Icon Composer .icon bundles on watchOS using the Linux flat renderer and notes omitted glass effects; prefers a paired app icon set when both share a name.",
            "scripts/assets/unicar.py; scripts/assets/selftest_unified.py (BUNDLE: watch)",
        ),
        _feature(
            "assets-refusal-symbol-validation",
            "SF Symbol validation and unimplemented symbol features",
            "partial",
            ALL_PLATFORMS,
            "Refuses invalid symbol templates (missing Regular-M or guides, mismatched points) and still refuses Apple-supported stroked variable layers (see scripts/assets/symbolcar.py:317), v8.0+ format, non-group glyphs and transform styles pending Linux implementation.",
            "scripts/assets/symbolcar.py; scripts/assets/selftest_unified.py (REFUSED)",
        ),
        _feature(
            "assets-refusal-tvos-pre13-launch-and-nested-ios-icon",
            "Pre-tvOS 13 launch images, second launch sets and nested iOS app icons",
            "partial",
            ["iOS", "tvOS"],
            "Compiles pre-tvOS 13 launch images, additional tvOS launch sets and nested iOS app icon sets on Linux with explanatory notes instead of refusing.",
            "scripts/assets/unicar.py; scripts/assets/selftest_unified.py (launch-two, nestedicon)",
        ),
        _feature(
            "assets-refusal-visionos-one-layer-icon",
            "Single-layer visionOS app icons",
            "partial",
            ["visionOS"],
            "Compiles single-layer visionOS .solidimagestack app icons on Linux with a strict-mode refusal because Apple actool requires at least 2 layers; still refuses empty 0-layer stacks.",
            "scripts/assets/visioncar.py; scripts/assets/unicar.py",
        ),
        _feature(
            "assets-refusal-reality-assets",
            "Compilation of .rkassets to an iNIX USDZ-backed .reality container on Linux",
            "partial",
            ["visionOS"],
            "Compiles .rkassets bundles into deterministic, 64-byte-aligned iNIX USDZ-backed .reality containers (header.json, assetMap.json, assets/Scene.usdz) on Linux; Apple RealityKit load parity is not yet proven.",
            "scripts/reality/compile_reality.py; scripts/reality/usdz.py",
        ),
        _feature(
            "assets-refusal-json-and-device-validation",
            "Refusal of invalid JSON types, NaN and mismatched target devices",
            "refusal",
            ALL_PLATFORMS,
            "Intentional invalid-input refusal: refuses NaN values, wrong JSON field types (even in skipped platform sets) and unknown or mismatched target devices.",
            "scripts/assets/selftest_unified.py (REFUSED: json-*, device-*)",
        ),
    ]


def _data_model_features() -> list[dict[str, Any]]:
    return [
        _feature(
            "dm-mom-archive-compilation",
            "Compiled Core Data model (.mom) NSKeyedArchiver output",
            "matched",
            ALL_PLATFORMS,
            "Compiles .xcdatamodel contents into NSKeyedArchiver binary plist .mom files matching Xcode 26 and 27 (INIX_COREDATA_XCODE=27).",
            "scripts/appletools/coredata.py; scripts/appletools/selftest.py",
        ),
        _feature(
            "dm-xcdatamodeld-version-info",
            "Versioned .momd bundles and VersionInfo.plist hashes",
            "matched",
            ALL_PLATFORMS,
            "Writes VersionInfo.plist with NSManagedObjectModel_CurrentVersionName and version hashes (356 of 356 byte-equal on Xcode 27).",
            "scripts/appletools/coredata.py; scripts/appletools/xcode27_compare.py",
        ),
        _feature(
            "dm-omo-optimised-model",
            "Optimised Core Data model (.omo) writer",
            "matched",
            ALL_PLATFORMS,
            "Writes byte-equal .omo optimised models for covered feature sets (135 of 135 equal in omo3 across three momc runs).",
            "scripts/appletools/coredata.py; scripts/appletools/xcode27_compare.py",
        ),
        _feature(
            "dm-attribute-types-14",
            "Core Data attribute types (14 types incl. Decimal, UUID, URI, Transformable, Undefined)",
            "matched",
            ALL_PLATFORMS,
            "Supports Integer 16/32/64, Decimal, Double, Float, String, Boolean, Date, Binary, UUID, URI, Transformable and transient Undefined.",
            "scripts/appletools/coredata.py (ATTR_TYPE); scripts/appletools/selftest.py",
        ),
        _feature(
            "dm-attribute-validation-rules",
            "Attribute validation limits, regex predicates and defaults",
            "matched",
            ALL_PLATFORMS,
            "Emits min/max value predicates, string length limits, regex predicates and scalar/string/zero-Decimal defaults with Core Data error codes.",
            "scripts/appletools/coredata.py; scripts/appletools/selftest.py",
        ),
        _feature(
            "dm-attribute-flags-metadata",
            "Attribute flags (optional, transient, indexed, cloud encryption, external binary, customClassName)",
            "matched",
            ALL_PLATFORMS,
            "Encodes optional, transient, indexed, Spotlight, CloudKit encryption, external binary storage, preserveAfterDeletion and customClassName.",
            "scripts/appletools/coredata.py (ATTR_KEYS)",
        ),
        _feature(
            "dm-entities-inheritance-abstract-codegen",
            "Entities, parent inheritance, abstract flag and codeGenerationType",
            "matched",
            ALL_PLATFORMS,
            "Compiles entity hierarchies, isAbstract, syncable, .Name module prefixing and codeGenerationType (class/category).",
            "scripts/appletools/coredata.py (ENTITY_KEYS, CODEGEN)",
        ),
        _feature(
            "dm-relationships-delete-rules-ordered",
            "Relationships, inverse pairs, cardinality, ordered flag and 4 delete rules",
            "matched",
            ALL_PLATFORMS,
            "Compiles to-one, to-many, ordered, minCount/maxCount and No Action/Nullify/Cascade/Deny inverse relationships.",
            "scripts/appletools/coredata.py (DELETE_RULE, REL_KEYS)",
        ),
        _feature(
            "dm-fetch-indexes-binary",
            "Binary fetch indexes and legacy compoundIndexes",
            "matched",
            ALL_PLATFORMS,
            "Compiles automatic Binary fetch index elements with sort order and 1-to-2 compoundIndex entries for tools version 12141+.",
            "scripts/appletools/coredata.py; scripts/appletools/selftest.py",
        ),
        _feature(
            "dm-uniqueness-constraints",
            "Entity uniqueness constraints",
            "matched",
            ALL_PLATFORMS,
            "Compiles uniquenessConstraint property tuples into NSManagedObjectModel metadata equal to momc.",
            "scripts/appletools/coredata.py",
        ),
        _feature(
            "dm-configurations-user-info",
            "Named configurations and entity user info dictionaries",
            "matched",
            ALL_PLATFORMS,
            "Compiles configuration memberEntity sets and entity-level userInfo entry dictionaries.",
            "scripts/appletools/coredata.py",
        ),
        _feature(
            "dm-fetch-requests-string-equality",
            "Fetch request templates with string equality predicates",
            "matched",
            ALL_PLATFORMS,
            "Compiles fetchRequest elements with `key == \"text\"` predicates on known entities and ASCII property names.",
            "scripts/appletools/coredata.py",
        ),
        _feature(
            "dm-sql-key-growth-table",
            "Large SQL key dictionary growth (1,366 to 4,543 keys)",
            "matched",
            ALL_PLATFORMS,
            "Matches NSKnownKeysDictionary growth sizes up to 4,543 names in one dictionary.",
            "scripts/appletools/coredata.py (DICT_SIZES); docs/research/inix-038-capability-matrix.md",
        ),
        _feature(
            "dm-non-ascii-names-momc-failure-rule",
            "Non-ASCII entity/property names and momc failure reproduction",
            "matched",
            ALL_PLATFORMS,
            "Matches non-ASCII names byte-for-byte and reproduces momc's exit-1 failure on UTF-8/UTF-16 trie lookup mismatches.",
            "scripts/appletools/coredata.py; scripts/appletools/xcode27_compare.py",
        ),
        _feature(
            "dm-model-without-current-version",
            "Versioned models without a current version",
            "matched",
            ALL_PLATFORMS,
            "Omits CurrentVersionName and .omo when no current version is set, matching Xcode 26 and 27 momc.",
            "scripts/appletools/coredata.py",
        ),
        _feature(
            "dm-inferred-mapping-model",
            "Inferred Core Data mapping model (.cdm) generation",
            "matched",
            ALL_PLATFORMS,
            "Infers entity mappings and entity version hashes matching Apple's Swift API oracle (inferred.cdm).",
            "scripts/appletools/coredata.py (infer_mapping); scripts/appletools/selftest.py",
        ),
        _feature(
            "dm-mapc-xdpmmodel-archive",
            "Compiled mapping models (mapc) from XDPMModel archives",
            "matched",
            ALL_PLATFORMS,
            "Compiles entity, attribute and relationship mappings with FUNCTION value expressions (14 of 14 byte-equal on Xcode 27).",
            "scripts/appletools/coredata.py (mapc); scripts/appletools/xcode27_compare.py",
        ),
        _feature(
            "dm-refusal-address-ordered-omo-subentities",
            "Refusal of unmeasured .omo subentity hierarchies",
            "partial",
            ALL_PLATFORMS,
            "Refuses unmeasured .omo subentity hierarchies because their flattened order depends on CFSet object addresses; only measured oracle hierarchies in FLATTENED are emitted (135 of 135 byte-equal in omo3 across three momc runs). Pending additional Apple momc oracle capture.",
            "scripts/appletools/coredata.py (_flattened); scripts/appletools/selftest.py",
        ),
        _feature(
            "dm-refusal-case-nfc-collisions",
            "Refusal of NFC-equivalent duplicate names",
            "partial",
            ALL_PLATFORMS,
            "Refuses Core Data model names that differ only in Unicode canonical equivalence (NFC/NFD) because their sort order is not yet verified against Apple momc oracle.",
            "scripts/appletools/coredata.py (nsort)",
        ),
        _feature(
            "dm-refusal-legacy-tools-indexes",
            "Indexes from tools older than 12141 or non-Automatic minimumToolsVersion",
            "partial",
            ALL_PLATFORMS,
            "Refuses indexed attributes and compound indexes in models saved with lastSavedToolsVersion below 12141 or non-Automatic minimumToolsVersion because Apple's legacy index encoding is unmeasured (IndexB, IndexC, IndexE, IndexI, Older). Pending Apple momc oracle capture.",
            "scripts/appletools/coredata.py (parse_model); scripts/swiftbuild/standins/selftest608.py",
        ),
        _feature(
            "dm-refusal-attribute-userinfo-and-defaults",
            "Attribute userInfo and Date/Binary/UUID/URI/Decimal defaults",
            "partial",
            ALL_PLATFORMS,
            "Parses attribute <userInfo> entries (encoded as NSUserInfo in .mom; omitted from .omo attribute records as no userInfo slot is measured there) and encodes validated non-zero Decimal (38-digit mantissa, exponent -128..127), finite Date, strict Base64 Binary, UUID, URI, and Transformable defaults.",
            "scripts/appletools/coredata.py (parse_attribute, _decimal_fields, default_value, _put_default)",
        ),
        _feature(
            "dm-refusal-non-ascii-fetch-predicate",
            "Fetch request predicates on non-ASCII properties",
            "matched",
            ALL_PLATFORMS,
            "Exact Xcode parity: refuses fetch request predicates targeting non-ASCII property names (F09), matching Apple's momc failure.",
            "scripts/appletools/coredata.py (check_momc_accepts); scripts/appletools/selftest.py",
        ),
        _feature(
            "dm-refusal-inferred-added-removed-entities",
            "Added or removed entities in mapping inference",
            "partial",
            ALL_PLATFORMS,
            "Infers Add (type 2) and Remove (type 3) NSEntityMapping entries when the destination model adds or removes entities.",
            "scripts/appletools/coredata.py (infer_mapping, entity_mapping); scripts/appletools/selftest.py",
        ),
        _feature(
            "dm-refusal-mapc-unverified-options",
            "Extended mapc options (XML property mappings, Spotlight, policy classes, expressions)",
            "partial",
            ALL_PLATFORMS,
            "Supports property mappings on XML/mixed models (parsing embedded XML only when needed), Spotlight flags, `.Name` migration policy classes with required --module, non-TRUEPREDICATE filters, and custom NSExpression archives (bounded cycle/depth/node limits, $null to None, dict keys preserved); truth file storage remains refused as unverified.",
            "scripts/appletools/coredata.py (compile_mapping_model, xpm_model, _decode_expression); scripts/swiftbuild/standins/mapc.py",
        ),
        _feature(
            "dm-refusal-oversized-dict-over-4543",
            "Dictionaries with more than 4,543 names",
            "partial",
            ALL_PLATFORMS,
            "Extends DICT_SIZES with Apple's published CFBasicHash.c capacity pairs from (11959, 7391) through (214519, 132580) instead of capping at 4,543 names.",
            "scripts/appletools/coredata.py (dict_order, dict_order_sized)",
        ),
        _feature(
            "dm-refusal-xcode-version-outside-26-27",
            "Forward INIX_COREDATA_XCODE versions outside 26, 27 or 27.1",
            "partial",
            ALL_PLATFORMS,
            "Accepts numeric forward Xcode versions in INIX_COREDATA_XCODE with deterministic version numbers and defaults (coreml.py unchanged).",
            "scripts/appletools/coredata.py (XCODE_RELEASE); scripts/appletools/selftest.py",
        ),
    ]


def _status_counts(features: list[dict[str, Any]]) -> dict[str, int]:
    counts = {k: 0 for k in STATUS_LABELS}
    for feat in features:
        counts[feat["status"]] += 1
    counts["total"] = len(features)
    return counts


def build_matrix() -> dict[str, Any]:
    ib_summary = _extract_ib_summary()
    ib_features = _interface_features()
    ib_summary["feature_counts"] = _status_counts(ib_features)

    assets_summary = _extract_assets_summary()
    assets_features = _asset_features()
    assets_summary["feature_counts"] = _status_counts(assets_features)

    dm_summary = _extract_coredata_summary()
    dm_features = _data_model_features()
    dm_summary["feature_counts"] = _status_counts(dm_features)

    scn_summary = _extract_scenekit_summary()
    scn_features = _scenekit_features()
    scn_summary["feature_counts"] = _status_counts(scn_features)

    categories = [
        {
            "id": "interface-files",
            "name": "Interface files",
            "tools": ["ibtool"],
            "extensions": [".storyboard", ".xib", ".storyboardc", ".nib"],
            "summary": ib_summary,
            "features": ib_features,
        },
        {
            "id": "asset-catalogues",
            "name": "Asset catalogues",
            "tools": ["actool"],
            "extensions": [".xcassets", ".car", ".icon", ".icns"],
            "summary": assets_summary,
            "features": assets_features,
        },
        {
            "id": "data-models",
            "name": "Data models",
            "tools": ["momc", "mapc"],
            "extensions": [".xcdatamodeld", ".xcdatamodel", ".xcmappingmodel", ".momd", ".mom", ".omo", ".cdm"],
            "summary": dm_summary,
            "features": dm_features,
        },
        {
            "id": "scenekit",
            "name": "SceneKit (scntool)",
            "tools": ["scntool"],
            "extensions": [".scn", ".dae", ".scnassets"],
            "summary": scn_summary,
            "features": scn_features,
        },
    ]

    return {
        "schema_version": 1,
        "categories": categories,
    }


def validate_matrix(doc: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if doc.get("schema_version") != 1:
        errors.append(f"unexpected schema_version: {doc.get('schema_version')!r}")
    cats = doc.get("categories")
    if not isinstance(cats, list) or [c.get("id") for c in cats] != [
        "interface-files",
        "asset-catalogues",
        "data-models",
        "scenekit",
    ]:
        errors.append("categories must be [interface-files, asset-catalogues, data-models, scenekit]")
        return errors

    seen_ids: set[str] = set()
    valid_platforms = set(ALL_PLATFORMS)
    for cat in cats:
        for req in ("id", "name", "tools", "extensions", "summary", "features"):
            if req not in cat:
                errors.append(f"category {cat.get('id')} missing {req!r}")
        feats = cat.get("features") or []
        if not feats:
            errors.append(f"category {cat.get('id')} has no features")
        for f in feats:
            fid = f.get("id")
            if not fid or fid in seen_ids:
                errors.append(f"duplicate or empty feature id: {fid!r}")
            seen_ids.add(str(fid))
            status = f.get("status")
            if status not in STATUS_LABELS:
                errors.append(f"{fid}: invalid status {status!r}")
            elif f.get("status_label") != STATUS_LABELS[status]:
                errors.append(f"{fid}: status_label {f.get('status_label')!r} != {STATUS_LABELS[status]!r}")
            elif status == "unsupported":
                errors.append(f"{fid}: banned status 'unsupported' for non-x86_64 capability (see docs/PARITY-INVARIANT.md)")
            elif status == "refusal" and fid not in REFUSAL_ALLOWLIST:
                errors.append(f"{fid}: unlisted 'refusal' status; add to REFUSAL_ALLOWLIST only for intentional invalid-input refusal")
            elif status == "needs-hardware" and fid not in NEEDS_HARDWARE_ALLOWLIST:
                errors.append(f"{fid}: unlisted 'needs-hardware' status; add to NEEDS_HARDWARE_ALLOWLIST only when awaiting physical Apple hardware")
            plats = f.get("platforms")
            if not isinstance(plats, list) or not plats or not set(plats) <= valid_platforms:
                errors.append(f"{fid}: invalid platforms {plats!r}")
            name = str(f.get("name", ""))
            if re.search(r"\b(misc|other)\b", name, re.I):
                errors.append(f"{fid}: vague bucket name {name!r}")
            for field in ("details", "evidence"):
                if not str(f.get(field, "")).strip():
                    errors.append(f"{fid}: empty {field!r}")
            for part in str(f.get("evidence", "")).split(";"):
                path_str = part.strip().split(" ", 1)[0]
                if path_str and not (REPO_ROOT / path_str).exists():
                    errors.append(f"{fid}: evidence path does not exist: {path_str}")

    # Cross-check expected anchored counts against repo reality
    by_id = {c["id"]: c for c in cats}
    ib_s = by_id["interface-files"]["summary"]
    if ib_s["matrix_rows"] != ib_s["matrix_equal"]:
        errors.append(f"ib matrix drift: {ib_s['matrix_equal']} equal != {ib_s['matrix_rows']} rows")
    if ib_s["oracle_xcode26_documents"] <= 0 or ib_s["oracle_xcode27_documents"] <= 0:
        errors.append("ib oracle document counts must be positive")

    as_s = by_id["asset-catalogues"]["summary"]
    if as_s["expected_cars"] <= 0 or as_s["refused_cases"] <= 0 or as_s["noted_cases"] <= 0:
        errors.append("assets summary counts must be positive")
    if sum(as_s["cars_by_platform"].values()) != as_s["expected_cars"]:
        errors.append("assets cars_by_platform sum mismatch")

    dm_s = by_id["data-models"]["summary"]
    if dm_s["attribute_type_count"] != 14:
        errors.append(f"expected 14 Core Data attribute types, got {dm_s['attribute_type_count']}")
    for gname, gdata in dm_s["xcode27_compare_groups"].items():
        if gdata["equal"] != gdata["total"]:
            errors.append(f"coredata xcode27 group {gname}: {gdata['equal']} != {gdata['total']}")

    scn_s = by_id["scenekit"]["summary"]
    if scn_s["scn_class_count"] < 12 or scn_s["selftest_cases"] < 5:
        errors.append(
            f"scenekit summary counts too low: classes={scn_s['scn_class_count']}, tests={scn_s['selftest_cases']}"
        )

    return errors


def self_test() -> int:
    doc = build_matrix()
    errors = validate_matrix(doc)
    if errors:
        for e in errors:
            print(f"FAIL: {e}", file=sys.stderr)
        return 1
    # Verify deterministic output across two calls
    again = build_matrix()
    if json.dumps(doc, sort_keys=True) != json.dumps(again, sort_keys=True):
        print("FAIL: non-deterministic output", file=sys.stderr)
        return 1
    # Verify unlisted refusal, needs-hardware, and unsupported relabellings are rejected
    for forbidden_status in ("refusal", "needs-hardware", "unsupported"):
        mutated = copy.deepcopy(doc)
        target = next(
            f for c in mutated["categories"] for f in c["features"] if f["status"] == "partial"
        )
        target["status"] = forbidden_status
        target["status_label"] = STATUS_LABELS[forbidden_status]
        mut_errors = validate_matrix(mutated)
        if not mut_errors:
            print(f"FAIL: unlisted {forbidden_status!r} relabelling was accepted", file=sys.stderr)
            return 1
    # Print compact summary
    for cat in doc["categories"]:
        fc = cat["summary"]["feature_counts"]
        print(
            f"{cat['id']}: {fc['total']} features "
            f"(matched={fc['matched']}, supported={fc['supported']}, "
            f"partial={fc['partial']}, needs_hardware={fc['needs-hardware']}, "
            f"refusal={fc['refusal']}, unsupported={fc['unsupported']})"
        )
    print("resource_feature_matrix: ok")
    return 0


def main(argv: list[str]) -> int:
    if argv == ["--json"]:
        doc = build_matrix()
        errors = validate_matrix(doc)
        if errors:
            for e in errors:
                print(f"FAIL: {e}", file=sys.stderr)
            return 1
        print(json.dumps(doc, indent=2))
        return 0
    if argv == ["--check"]:
        doc = build_matrix()
        errors = validate_matrix(doc)
        if errors:
            for e in errors:
                print(f"FAIL: {e}", file=sys.stderr)
            return 1
        print("resource_feature_matrix: check ok")
        return 0
    if argv == ["--self-test"]:
        return self_test()
    print("usage: resource_feature_matrix.py [--json | --check | --self-test]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
