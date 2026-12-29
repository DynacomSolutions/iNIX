#!/usr/bin/env python3
"""Large multi-modal & heavily modular Apple ARM app graph fixture and harness.

Generates and validates a realistic multi-module Apple ARM workspace covering:
- Mixed SwiftPM (Package.swift) + Xcode (.xcodeproj / .xcworkspace) graph
- Shared static library, dynamic framework, and XCFramework layout
- App extensions, widget extension, and watchOS companion bundle nesting with
  Info.plist and entitlements validation
- Mixed Swift, Objective-C, C++, Metal, CoreML, Asset Catalog (actool),
  Storyboard (ibtool), and Localization (.strings / .xcstrings) targets

Modes:
  --self-test   Deterministic offline fixture generation and graph validation
                (runs in seconds on Linux x86-64 / ARM64 without a Mac).
  --live        Execute live compilation checks when iNIX SDK/LLVM tools are
                present in the environment (falls back cleanly when absent).
  --json PATH   Write a structured JSON report to PATH.

Task: mo-ao6s0c
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple


SUPPORTED_TARGETS: Tuple[str, ...] = (
    "iphone-ios-arm64",
    "ipad-ipados-arm64",
    "tvos-arm64",
    "macos-arm64",
    "watchos-arm64",
)

DEFERRED_TARGETS: Tuple[str, ...] = (
    "macos-x86_64",
)


@dataclass(frozen=True)
class ModuleSpec:
    name: str
    kind: str  # static_lib | dynamic_framework | xcframework | app | extension | widget | watch_companion | resources
    languages: Tuple[str, ...]
    dependencies: Tuple[str, ...] = ()
    has_public_header: bool = False
    bundle_id: str = ""
    product_type: str = ""
    platform: str = "iphone-ios-arm64"
    resources: Tuple[str, ...] = ()


@dataclass
class CheckResult:
    name: str
    status: str  # pass | fail | skip
    detail: str
    duration_ms: float = 0.0
    artifacts: Dict[str, str] = field(default_factory=dict)


def build_module_graph() -> List[ModuleSpec]:
    """Return the canonical multi-modal modular Apple ARM module graph."""
    return [
        ModuleSpec(
            name="CoreMathCXX",
            kind="static_lib",
            languages=("cxx", "c"),
            dependencies=(),
            has_public_header=True,
            product_type="com.apple.product-type.library.static",
        ),
        ModuleSpec(
            name="CoreBridgeObjC",
            kind="static_lib",
            languages=("objc",),
            dependencies=("CoreMathCXX",),
            has_public_header=True,
            product_type="com.apple.product-type.library.static",
        ),
        ModuleSpec(
            name="DesignSystem",
            kind="dynamic_framework",
            languages=("swift",),
            dependencies=("CoreBridgeObjC",),
            has_public_header=True,
            bundle_id="solutions.dynacom.inix.modular.designsystem",
            product_type="com.apple.product-type.framework",
            resources=("Assets.xcassets", "Localizable.xcstrings", "en.lproj/Localizable.strings"),
        ),
        ModuleSpec(
            name="MediaShaders",
            kind="dynamic_framework",
            languages=("swift", "metal"),
            dependencies=("CoreMathCXX",),
            has_public_header=True,
            bundle_id="solutions.dynacom.inix.modular.mediashaders",
            product_type="com.apple.product-type.framework",
            resources=("Shaders.metal",),
        ),
        ModuleSpec(
            name="VisionML",
            kind="xcframework",
            languages=("swift", "coreml"),
            dependencies=("CoreMathCXX",),
            has_public_header=True,
            bundle_id="solutions.dynacom.inix.modular.visionml",
            product_type="com.apple.product-type.xcframework",
            resources=("Classifier.mlmodel",),
        ),
        ModuleSpec(
            name="SharedUI",
            kind="dynamic_framework",
            languages=("swift", "objc"),
            dependencies=("DesignSystem", "MediaShaders", "VisionML"),
            has_public_header=True,
            bundle_id="solutions.dynacom.inix.modular.sharedui",
            product_type="com.apple.product-type.framework",
            resources=("MainView.storyboard", "Assets.xcassets"),
        ),
        ModuleSpec(
            name="ShareExtension",
            kind="extension",
            languages=("swift",),
            dependencies=("SharedUI", "DesignSystem"),
            bundle_id="solutions.dynacom.inix.modular.app.share-ext",
            product_type="com.apple.product-type.app-extension",
        ),
        ModuleSpec(
            name="HomeWidgetExtension",
            kind="widget",
            languages=("swift",),
            dependencies=("DesignSystem",),
            bundle_id="solutions.dynacom.inix.modular.app.widget",
            product_type="com.apple.product-type.app-extension.widgetkit-extension",
        ),
        ModuleSpec(
            name="WatchCompanion",
            kind="watch_companion",
            languages=("swift",),
            dependencies=("CoreMathCXX",),
            bundle_id="solutions.dynacom.inix.modular.app.watchkitapp",
            product_type="com.apple.product-type.application.watchapp2",
            platform="watchos-arm64",
            resources=("WatchAssets.xcassets", "en.lproj/Localizable.strings"),
        ),
        ModuleSpec(
            name="ModularHostApp",
            kind="app",
            languages=("swift", "objc", "cxx", "metal", "coreml"),
            dependencies=(
                "CoreMathCXX",
                "CoreBridgeObjC",
                "DesignSystem",
                "MediaShaders",
                "VisionML",
                "SharedUI",
                "ShareExtension",
                "HomeWidgetExtension",
                "WatchCompanion",
            ),
            bundle_id="solutions.dynacom.inix.modular.app",
            product_type="com.apple.product-type.application",
            resources=(
                "LaunchScreen.storyboard",
                "Assets.xcassets",
                "Localizable.xcstrings",
                "en.lproj/Localizable.strings",
                "th.lproj/Localizable.strings",
            ),
        ),
    ]


def validate_dag(modules: Sequence[ModuleSpec]) -> List[str]:
    """Validate that the module dependency graph is a DAG and return topo order."""
    by_name = {m.name: m for m in modules}
    if len(by_name) != len(modules):
        raise ValueError("duplicate module name in graph")

    for mod in modules:
        for dep in mod.dependencies:
            if dep not in by_name:
                raise ValueError(f"module {mod.name} depends on unknown module {dep}")

    state: Dict[str, int] = {}
    order: List[str] = []

    def visit(name: str) -> None:
        s = state.get(name, 0)
        if s == 1:
            raise ValueError(f"dependency cycle detected involving {name}")
        if s == 2:
            return
        state[name] = 1
        for dep in by_name[name].dependencies:
            visit(dep)
        state[name] = 2
        order.append(name)

    for mod in modules:
        visit(mod.name)
    return order


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _write_plist(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        plistlib.dump(payload, fh, sort_keys=True)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _sha256_tree(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix().encode("utf-8")
            h.update(rel)
            h.update(b"\0")
            h.update(p.read_bytes())
            h.update(b"\0")
    return h.hexdigest()


def generate_workspace(root: Path, modules: Sequence[ModuleSpec]) -> Dict[str, Path]:
    """Generate the mixed SwiftPM + Xcode workspace fixture on disk."""
    paths: Dict[str, Path] = {}

    # 1. Mixed SwiftPM Package.swift covering core static + Swift/ObjC/C++ targets.
    pkg_dir = root / "Packages" / "CorePackages"
    package_swift = """// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "CorePackages",
    platforms: [
        .iOS(.v17),
        .tvOS(.v17),
        .macOS(.v14),
        .watchOS(.v10),
    ],
    products: [
        .library(name: "CoreMathCXX", type: .static, targets: ["CoreMathCXX"]),
        .library(name: "CoreBridgeObjC", type: .static, targets: ["CoreBridgeObjC"]),
        .library(name: "DesignSystem", type: .dynamic, targets: ["DesignSystem"]),
    ],
    targets: [
        .target(
            name: "CoreMathCXX",
            publicHeadersPath: "include",
            cxxSettings: [.define("INIX_MODULAR_GRAPH", to: "1")]
        ),
        .target(
            name: "CoreBridgeObjC",
            dependencies: ["CoreMathCXX"],
            publicHeadersPath: "include"
        ),
        .target(
            name: "DesignSystem",
            dependencies: ["CoreBridgeObjC"],
            resources: [
                .process("Resources/Assets.xcassets"),
                .process("Resources/Localizable.xcstrings"),
            ]
        ),
    ]
)
"""
    _write_text(pkg_dir / "Package.swift", package_swift)
    paths["package_swift"] = pkg_dir / "Package.swift"

    # CoreMathCXX (C++ + C static lib)
    _write_text(
        pkg_dir / "Sources/CoreMathCXX/include/CoreMathCXX.hpp",
        "#pragma once\nextern \"C\" int inix_core_math_add(int a, int b);\n",
    )
    _write_text(
        pkg_dir / "Sources/CoreMathCXX/CoreMathCXX.cpp",
        "#include \"CoreMathCXX.hpp\"\nextern \"C\" int inix_core_math_add(int a, int b) { return a + b; }\n",
    )
    _write_text(
        pkg_dir / "Sources/CoreMathCXX/include/module.modulemap",
        "module CoreMathCXX {\n  header \"CoreMathCXX.hpp\"\n  export *\n}\n",
    )

    # CoreBridgeObjC (Obj-C static lib)
    _write_text(
        pkg_dir / "Sources/CoreBridgeObjC/include/CoreBridgeObjC.h",
        "#import <Foundation/Foundation.h>\nint inix_bridge_compute(int x);\n",
    )
    _write_text(
        pkg_dir / "Sources/CoreBridgeObjC/CoreBridgeObjC.m",
        "#import \"CoreBridgeObjC.h\"\n#include \"CoreMathCXX.hpp\"\nint inix_bridge_compute(int x) { return inix_core_math_add(x, 7); }\n",
    )

    # DesignSystem (Swift dynamic framework + assets + xcstrings + .strings)
    _write_text(
        pkg_dir / "Sources/DesignSystem/Theme.swift",
        "import Foundation\npublic struct InixTheme { public static let accentHex = \"#2563EB\" }\n",
    )
    _write_json(
        pkg_dir / "Sources/DesignSystem/Resources/Assets.xcassets/Contents.json",
        {"info": {"author": "xcode", "version": 1}},
    )
    _write_json(
        pkg_dir / "Sources/DesignSystem/Resources/Assets.xcassets/AccentColor.colorset/Contents.json",
        {
            "colors": [
                {
                    "color": {
                        "color-space": "srgb",
                        "components": {"alpha": "1.000", "blue": "0.922", "green": "0.388", "red": "0.145"},
                    },
                    "idiom": "universal",
                }
            ],
            "info": {"author": "xcode", "version": 1},
        },
    )
    _write_json(
        pkg_dir / "Sources/DesignSystem/Resources/Localizable.xcstrings",
        {
            "sourceLanguage": "en",
            "version": "1.0",
            "strings": {
                "app.title": {
                    "localizations": {
                        "en": {"stringUnit": {"state": "translated", "value": "iNIX Modular"}},
                        "th": {"stringUnit": {"state": "translated", "value": "iNIX โมดูลาร์"}},
                    }
                }
            },
        },
    )
    _write_text(
        pkg_dir / "Sources/DesignSystem/Resources/en.lproj/Localizable.strings",
        "\"app.title\" = \"iNIX Modular\";\n",
    )

    # 2. Metal shader target + CoreML model target + XCFramework layout.
    metal_dir = root / "Frameworks" / "MediaShaders"
    _write_text(
        metal_dir / "Shaders.metal",
        """#include <metal_stdlib>
using namespace metal;
kernel void inix_tint(device float4 *out [[buffer(0)]], uint gid [[thread_position_in_grid]]) {
    out[gid] = float4(0.145, 0.388, 0.922, 1.0);
}
""",
    )
    _write_text(
        metal_dir / "MediaShaders.swift",
        "public enum MediaShadersInfo { public static let kernel = \"inix_tint\" }\n",
    )

    xcf_dir = root / "Vendor" / "VisionML.xcframework"
    _write_plist(
        xcf_dir / "Info.plist",
        {
            "AvailableLibraries": [
                {
                    "BinaryPath": "VisionML.framework/VisionML",
                    "LibraryIdentifier": "ios-arm64",
                    "LibraryPath": "VisionML.framework",
                    "SupportedArchitectures": ["arm64"],
                    "SupportedPlatform": "ios",
                },
                {
                    "BinaryPath": "VisionML.framework/VisionML",
                    "LibraryIdentifier": "ios-arm64-simulator",
                    "LibraryPath": "VisionML.framework",
                    "SupportedArchitectures": ["arm64"],
                    "SupportedPlatform": "ios",
                    "SupportedPlatformVariant": "simulator",
                },
                {
                    "BinaryPath": "VisionML.framework/VisionML",
                    "LibraryIdentifier": "macos-arm64",
                    "LibraryPath": "VisionML.framework",
                    "SupportedArchitectures": ["arm64"],
                    "SupportedPlatform": "macos",
                },
                {
                    "BinaryPath": "VisionML.framework/VisionML",
                    "LibraryIdentifier": "tvos-arm64",
                    "LibraryPath": "VisionML.framework",
                    "SupportedArchitectures": ["arm64"],
                    "SupportedPlatform": "tvos",
                },
                {
                    "BinaryPath": "VisionML.framework/VisionML",
                    "LibraryIdentifier": "watchos-arm64",
                    "LibraryPath": "VisionML.framework",
                    "SupportedArchitectures": ["arm64"],
                    "SupportedPlatform": "watchos",
                },
            ],
            "CFBundlePackageType": "XFWK",
            "XCFrameworkFormatVersion": "1.0",
        },
    )
    for slice_id in ("ios-arm64", "ios-arm64-simulator", "macos-arm64", "tvos-arm64", "watchos-arm64"):
        _write_plist(
            xcf_dir / slice_id / "VisionML.framework/Info.plist",
            {
                "CFBundleExecutable": "VisionML",
                "CFBundleIdentifier": "solutions.dynacom.inix.modular.visionml",
                "CFBundleName": "VisionML",
                "CFBundlePackageType": "FMWK",
                "CFBundleShortVersionString": "1.0.0",
                "CFBundleVersion": "1",
            },
        )
        _write_text(
            xcf_dir / slice_id / "VisionML.framework/Headers/VisionML.h",
            "#pragma once\nint inix_vision_ml_version(void);\n",
        )
        # Placeholder binary marker for offline structural checks.
        _write_text(xcf_dir / slice_id / "VisionML.framework/VisionML", f"XCF_SLICE:{slice_id}\n")
    paths["xcframework"] = xcf_dir

    # CoreML model source stub descriptor
    _write_json(
        root / "Models" / "Classifier.mlmodel.spec.json",
        {
            "specificationVersion": 8,
            "description": {"metadata": {"shortDescription": "iNIX offline modular fixture"}},
            "target": "VisionML",
        },
    )

    # 3. Storyboard + Localization + App / Extension / Widget / Watch companion bundle layout.
    app_dir = root / "App"
    _write_text(
        app_dir / "LaunchScreen.storyboard",
        """<?xml version="1.0" encoding="UTF-8"?>
<document type="com.apple.InterfaceBuilder3.CocoaTouch.Storyboard.XIB" version="3.0" toolsVersion="23000" targetRuntime="iOS.CocoaTouch" propertyAccessControl="none" useAutolayout="YES" launchScreen="YES">
  <scenes>
    <scene sceneID="scene-1">
      <objects>
        <viewController id="vc-1" sceneMemberID="viewController">
          <view key="view" id="view-1" contentMode="scaleToFill"/>
        </viewController>
      </objects>
    </scene>
  </scenes>
</document>
""",
    )
    _write_text(app_dir / "en.lproj/Localizable.strings", "\"hello\" = \"Hello\";\n")
    _write_text(app_dir / "th.lproj/Localizable.strings", "\"hello\" = \"สวัสดี\";\n")

    bundle = root / "DerivedBundles" / "ModularHostApp.app"
    _write_plist(
        bundle / "Info.plist",
        {
            "CFBundleExecutable": "ModularHostApp",
            "CFBundleIdentifier": "solutions.dynacom.inix.modular.app",
            "CFBundleName": "ModularHostApp",
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": "1.0.0",
            "CFBundleVersion": "1",
            "MinimumOSVersion": "17.0",
            "UILaunchStoryboardName": "LaunchScreen",
        },
    )
    _write_plist(
        bundle / "ModularHostApp.entitlements",
        {
            "com.apple.security.application-groups": ["group.solutions.dynacom.inix.modular"],
            "keychain-access-groups": ["$(AppIdentifierPrefix)solutions.dynacom.inix.modular"],
        },
    )
    _write_text(bundle / "ModularHostApp", "HOST_APP_MARKER\n")

    # Embedded dynamic frameworks
    for fw in ("DesignSystem", "MediaShaders", "SharedUI"):
        fw_path = bundle / "Frameworks" / f"{fw}.framework"
        _write_plist(
            fw_path / "Info.plist",
            {
                "CFBundleExecutable": fw,
                "CFBundleIdentifier": f"solutions.dynacom.inix.modular.{fw.lower()}",
                "CFBundleName": fw,
                "CFBundlePackageType": "FMWK",
                "CFBundleShortVersionString": "1.0.0",
                "CFBundleVersion": "1",
            },
        )
        _write_text(fw_path / fw, f"FW_MARKER:{fw}\n")

    # Share extension (.appex)
    share_ext = bundle / "PlugIns" / "ShareExtension.appex"
    _write_plist(
        share_ext / "Info.plist",
        {
            "CFBundleExecutable": "ShareExtension",
            "CFBundleIdentifier": "solutions.dynacom.inix.modular.app.share-ext",
            "CFBundleName": "ShareExtension",
            "CFBundlePackageType": "XPC!",
            "CFBundleShortVersionString": "1.0.0",
            "CFBundleVersion": "1",
            "NSExtension": {
                "NSExtensionPointIdentifier": "com.apple.share-services",
                "NSExtensionPrincipalClass": "ShareViewController",
            },
        },
    )
    _write_plist(
        share_ext / "ShareExtension.entitlements",
        {"com.apple.security.application-groups": ["group.solutions.dynacom.inix.modular"]},
    )

    # WidgetKit extension (.appex)
    widget_ext = bundle / "PlugIns" / "HomeWidgetExtension.appex"
    _write_plist(
        widget_ext / "Info.plist",
        {
            "CFBundleExecutable": "HomeWidgetExtension",
            "CFBundleIdentifier": "solutions.dynacom.inix.modular.app.widget",
            "CFBundleName": "HomeWidgetExtension",
            "CFBundlePackageType": "XPC!",
            "CFBundleShortVersionString": "1.0.0",
            "CFBundleVersion": "1",
            "NSExtension": {
                "NSExtensionPointIdentifier": "com.apple.widgetkit-extension",
            },
        },
    )
    _write_plist(
        widget_ext / "HomeWidgetExtension.entitlements",
        {"com.apple.security.application-groups": ["group.solutions.dynacom.inix.modular"]},
    )

    # watchOS companion bundle (Watch/<name>.app)
    watch_app = bundle / "Watch" / "WatchCompanion.app"
    _write_plist(
        watch_app / "Info.plist",
        {
            "CFBundleExecutable": "WatchCompanion",
            "CFBundleIdentifier": "solutions.dynacom.inix.modular.app.watchkitapp",
            "CFBundleName": "WatchCompanion",
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": "1.0.0",
            "CFBundleVersion": "1",
            "WKApplication": True,
            "WKCompanionAppBundleIdentifier": "solutions.dynacom.inix.modular.app",
            "MinimumOSVersion": "10.0",
        },
    )
    paths["app_bundle"] = bundle

    # 4. Xcode workspace + project descriptor manifest
    ws_dir = root / "ModularHost.xcworkspace"
    _write_text(
        ws_dir / "contents.xcworkspacedata",
        """<?xml version="1.0" encoding="UTF-8"?>
<Workspace version="1.0">
   <FileRef location="group:ModularHost.xcodeproj"></FileRef>
   <FileRef location="group:Packages/CorePackages"></FileRef>
</Workspace>
""",
    )
    paths["workspace"] = ws_dir

    proj_manifest = {
        "schema": 1,
        "workspace": "ModularHost.xcworkspace",
        "swiftpm_packages": ["Packages/CorePackages"],
        "targets": [asdict(m) for m in modules],
        "supported_arm_targets": list(SUPPORTED_TARGETS),
        "deferred_targets": list(DEFERRED_TARGETS),
    }
    _write_json(root / "ModularHost.xcodeproj" / "graph.json", proj_manifest)
    paths["project_graph"] = root / "ModularHost.xcodeproj" / "graph.json"

    return paths


def validate_workspace(root: Path, modules: Sequence[ModuleSpec]) -> List[CheckResult]:
    """Run deterministic structural and contract validations on the fixture."""
    results: List[CheckResult] = []

    def run_check(name: str, fn) -> None:
        t0 = time.monotonic()
        try:
            detail, artifacts = fn()
            results.append(CheckResult(name=name, status="pass", detail=detail, duration_ms=(time.monotonic() - t0) * 1000, artifacts=artifacts or {}))
        except Exception as exc:
            results.append(CheckResult(name=name, status="fail", detail=str(exc), duration_ms=(time.monotonic() - t0) * 1000))

    def check_dag() -> Tuple[str, Dict[str, str]]:
        order = validate_dag(modules)
        assert order[-1] == "ModularHostApp", f"expected host app last, got {order[-1]}"
        return f"acyclic DAG with {len(order)} modules: {', '.join(order)}", {}

    def check_xcframework() -> Tuple[str, Dict[str, str]]:
        xcf = root / "Vendor" / "VisionML.xcframework"
        info = plistlib.loads((xcf / "Info.plist").read_bytes())
        assert info["CFBundlePackageType"] == "XFWK"
        libs = info["AvailableLibraries"]
        platforms = {lib["SupportedPlatform"] for lib in libs}
        assert {"ios", "macos", "tvos", "watchos"}.issubset(platforms), f"missing platforms: {platforms}"
        for lib in libs:
            assert lib["SupportedArchitectures"] == ["arm64"], f"non-arm64 slice: {lib}"
            bin_path = xcf / lib["LibraryIdentifier"] / lib["BinaryPath"]
            assert bin_path.is_file(), f"missing slice binary: {bin_path}"
        return f"verified {len(libs)} arm64 XCFramework slices across {sorted(platforms)}", {}

    def check_bundle_nesting() -> Tuple[str, Dict[str, str]]:
        app = root / "DerivedBundles" / "ModularHostApp.app"
        host_info = plistlib.loads((app / "Info.plist").read_bytes())
        host_id = host_info["CFBundleIdentifier"]
        host_ent = plistlib.loads((app / "ModularHostApp.entitlements").read_bytes())
        host_groups = set(host_ent["com.apple.security.application-groups"])

        # Extensions must use host prefix and share app group
        for ext_name, expected_point in (
            ("ShareExtension.appex", "com.apple.share-services"),
            ("HomeWidgetExtension.appex", "com.apple.widgetkit-extension"),
        ):
            ext_dir = app / "PlugIns" / ext_name
            ext_info = plistlib.loads((ext_dir / "Info.plist").read_bytes())
            assert ext_info["CFBundlePackageType"] == "XPC!"
            assert ext_info["CFBundleIdentifier"].startswith(host_id + "."), ext_info["CFBundleIdentifier"]
            assert ext_info["NSExtension"]["NSExtensionPointIdentifier"] == expected_point
            ent_name = ext_name.replace(".appex", ".entitlements")
            ext_ent = plistlib.loads((ext_dir / ent_name).read_bytes())
            assert host_groups.issubset(set(ext_ent["com.apple.security.application-groups"]))

        # Watch companion must live in Watch/ and reference host bundle ID
        watch_dir = app / "Watch" / "WatchCompanion.app"
        watch_info = plistlib.loads((watch_dir / "Info.plist").read_bytes())
        assert watch_info["WKApplication"] is True
        assert watch_info["WKCompanionAppBundleIdentifier"] == host_id
        assert watch_info["CFBundleIdentifier"].startswith(host_id + ".")

        # Nested frameworks must exist under Frameworks/
        for fw in ("DesignSystem", "MediaShaders", "SharedUI"):
            fw_info = plistlib.loads((app / "Frameworks" / f"{fw}.framework" / "Info.plist").read_bytes())
            assert fw_info["CFBundlePackageType"] == "FMWK"

        return "host app, 3 frameworks, 2 appex extensions, and watchOS companion validated", {}

    def check_multimodal_sources() -> Tuple[str, Dict[str, str]]:
        pkg = root / "Packages" / "CorePackages"
        assert (pkg / "Package.swift").is_file()
        assert (pkg / "Sources/CoreMathCXX/CoreMathCXX.cpp").is_file()
        assert (pkg / "Sources/CoreBridgeObjC/CoreBridgeObjC.m").is_file()
        assert (pkg / "Sources/DesignSystem/Theme.swift").is_file()
        assert (pkg / "Sources/DesignSystem/Resources/Assets.xcassets/AccentColor.colorset/Contents.json").is_file()
        xcstrings = json.loads((pkg / "Sources/DesignSystem/Resources/Localizable.xcstrings").read_text(encoding="utf-8"))
        assert "th" in xcstrings["strings"]["app.title"]["localizations"]
        assert (root / "Frameworks/MediaShaders/Shaders.metal").is_file()
        assert (root / "Models/Classifier.mlmodel.spec.json").is_file()
        assert (root / "App/LaunchScreen.storyboard").is_file()
        assert (root / "App/th.lproj/Localizable.strings").is_file()
        assert (root / "ModularHost.xcworkspace/contents.xcworkspacedata").is_file()
        return "all Swift/ObjC/C++/Metal/CoreML/actool/ibtool/xcstrings/strings sources present", {}

    def check_determinism() -> Tuple[str, Dict[str, str]]:
        with tempfile.TemporaryDirectory(prefix="inix-mod-det-") as tmp2:
            root2 = Path(tmp2)
            generate_workspace(root2, modules)
            h1 = _sha256_tree(root)
            h2 = _sha256_tree(root2)
            assert h1 == h2, f"non-deterministic workspace generation: {h1} != {h2}"
        return f"workspace tree sha256 identical across clean generations ({h1[:12]})", {"tree_sha256": h1}

    run_check("module_dag_acyclic", check_dag)
    run_check("xcframework_arm64_slices", check_xcframework)
    run_check("bundle_nesting_and_entitlements", check_bundle_nesting)
    run_check("multimodal_sources_complete", check_multimodal_sources)
    run_check("workspace_generation_deterministic", check_determinism)
    return results


def run_live_checks(root: Path) -> List[CheckResult]:
    """Run live toolchain probes when LLVM/iNIX tools are available."""
    results: List[CheckResult] = []
    clang = os.environ.get("INIX_LLVM_BIN")
    clang_bin = str(Path(clang) / "clang") if clang else shutil.which("clang")
    macos_sdk = os.environ.get("INIX_MACOS_SDK", "")

    if not clang_bin or not macos_sdk or not Path(macos_sdk).is_dir():
        results.append(
            CheckResult(
                name="live_objc_cxx_compile",
                status="skip",
                detail="INIX_LLVM_BIN/clang or INIX_MACOS_SDK not available; ran offline graph checks only",
            )
        )
        return results

    t0 = time.monotonic()
    out_obj = root / "live_core_math.o"
    cmd = [
        clang_bin,
        "-target",
        "arm64-apple-macosx14.0",
        "-isysroot",
        macos_sdk,
        "-c",
        str(root / "Packages/CorePackages/Sources/CoreMathCXX/CoreMathCXX.cpp"),
        "-o",
        str(out_obj),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode == 0 and out_obj.is_file():
        results.append(
            CheckResult(
                name="live_cxx_arm64_compile",
                status="pass",
                detail=f"compiled CoreMathCXX.cpp for arm64-apple-macosx14.0 ({out_obj.stat().st_size} bytes)",
                duration_ms=(time.monotonic() - t0) * 1000,
            )
        )
    else:
        results.append(
            CheckResult(
                name="live_cxx_arm64_compile",
                status="fail",
                detail=f"rc={proc.returncode}: {proc.stderr.strip()[:400]}",
                duration_ms=(time.monotonic() - t0) * 1000,
            )
        )
    return results


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Multi-modal modular Apple ARM graph fixture & harness")
    p.add_argument("--self-test", action="store_true", help="Run deterministic offline checks")
    p.add_argument("--live", action="store_true", help="Also run live compiler probes if SDK/LLVM present")
    p.add_argument("--json", type=Path, help="Write structured JSON report to this path")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if not args.self_test and not args.live:
        args.self_test = True

    modules = build_module_graph()
    with tempfile.TemporaryDirectory(prefix="inix-arm-modular-") as tmp:
        root = Path(tmp)
        generate_workspace(root, modules)
        checks = validate_workspace(root, modules)
        if args.live:
            checks.extend(run_live_checks(root))

    failed = [c for c in checks if c.status == "fail"]
    report = {
        "schema": 1,
        "suite": "arm_modular_graph",
        "task": "mo-ao6s0c",
        "module_count": len(modules),
        "supported_targets": list(SUPPORTED_TARGETS),
        "deferred_targets": list(DEFERRED_TARGETS),
        "status": "fail" if failed else "pass",
        "checks": [asdict(c) for c in checks],
    }

    if args.json:
        _write_json(args.json, report)

    for c in checks:
        print(f"{c.status.upper():4s} {c.name}: {c.detail}")

    if failed:
        print(f"arm_modular_graph: {len(failed)} check(s) failed", file=sys.stderr)
        return 1
    print(f"arm_modular_graph: {len(checks)} check(s) ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
