#!/usr/bin/env python3
"""Large multi-modal & heavily modular Apple ARM app graph fixture and harness.

Generates a realistic multi-module Apple ARM workspace on disk and drives REAL
iNIX parsers, compilers, and host toolchains against it:
- Genuine Xcode `.xcodeproj/project.pbxproj` parsed by `scripts/xcodeproj-ingest/ingest.py`
- Mixed SwiftPM `Package.swift` + `.xcworkspace/contents.xcworkspacedata`
- Real `Assets.xcassets`, `MainView.storyboard`, `LaunchScreen.storyboard`,
  `Shaders.metal`, `Classifier.mlmodel` spec, `Localizable.xcstrings` compiled
  by `scripts/l10n/l10n.py xcstrings` and `.strings` processed by `scripts/l10n/l10n.py strings`
- Real `CoreMathCXX.hpp` + `CoreMathCXX.cpp` compiled with host `c++ -I <include_dir>`
- Embedded frameworks, Share/Widget `.appex` extensions, watchOS companion app,
  and 5-slice ARM64 `VisionML.xcframework` with full `Info.plist`/entitlements checks

Modes:
  --self-test   Deterministic offline fixture generation, real iNIX parser/l10n
                invocations, and real host C++ header/source compilation.
  --live        Also run Apple-target cross-compile check when INIX_LLVM_BIN and
                INIX_MACOS_SDK are present (catches OSError cleanly on arch mismatch).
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


REPO_ROOT = Path(__file__).resolve().parents[2]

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
    kind: str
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
            h.update(p.relative_to(root).as_posix().encode("utf-8"))
            h.update(b"\0")
            h.update(p.read_bytes())
            h.update(b"\0")
    return h.hexdigest()


def _minimal_storyboard(scene_id: str, vc_id: str, view_id: str, launch: bool = False) -> str:
    launch_attr = ' launchScreen="YES"' if launch else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<document type="com.apple.InterfaceBuilder3.CocoaTouch.Storyboard.XIB" version="3.0" toolsVersion="23000" targetRuntime="iOS.CocoaTouch" propertyAccessControl="none" useAutolayout="YES"{launch_attr}>
  <scenes>
    <scene sceneID="{scene_id}">
      <objects>
        <viewController id="{vc_id}" sceneMemberID="viewController">
          <view key="view" id="{view_id}" contentMode="scaleToFill"/>
        </viewController>
      </objects>
    </scene>
  </scenes>
</document>
"""


def _write_pbxproj(path: Path) -> None:
    """Write a valid Xcode project.pbxproj that scripts/xcodeproj-ingest/ingest.py parses."""
    content = """// !$*UTF8*$!
{
	archiveVersion = 1;
	classes = {
	};
	objectVersion = 56;
	objects = {

/* Begin PBXBuildFile section */
		AA0000000000000000000020 /* main.swift in Sources */ = {isa = PBXBuildFile; fileRef = AA0000000000000000000012 /* main.swift */; };
		AA0000000000000000000021 /* LaunchScreen.storyboard in Resources */ = {isa = PBXBuildFile; fileRef = AA0000000000000000000013 /* LaunchScreen.storyboard */; };
		AA0000000000000000000022 /* Assets.xcassets in Resources */ = {isa = PBXBuildFile; fileRef = AA0000000000000000000014 /* Assets.xcassets */; };
		AA0000000000000000000023 /* Localizable.xcstrings in Resources */ = {isa = PBXBuildFile; fileRef = AA0000000000000000000015 /* Localizable.xcstrings */; };
/* End PBXBuildFile section */

/* Begin PBXFileReference section */
		AA0000000000000000000010 /* ModularHostApp.app */ = {isa = PBXFileReference; explicitFileType = wrapper.application; includeInIndex = 0; path = ModularHostApp.app; sourceTree = BUILT_PRODUCTS_DIR; };
		AA0000000000000000000012 /* main.swift */ = {isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = main.swift; sourceTree = "<group>"; };
		AA0000000000000000000013 /* LaunchScreen.storyboard */ = {isa = PBXFileReference; lastKnownFileType = file.storyboard; path = LaunchScreen.storyboard; sourceTree = "<group>"; };
		AA0000000000000000000014 /* Assets.xcassets */ = {isa = PBXFileReference; lastKnownFileType = folder.assetcatalog; path = Assets.xcassets; sourceTree = "<group>"; };
		AA0000000000000000000015 /* Localizable.xcstrings */ = {isa = PBXFileReference; lastKnownFileType = text.json.xcstrings; path = Localizable.xcstrings; sourceTree = "<group>"; };
/* End PBXFileReference section */

/* Begin PBXFrameworksBuildPhase section */
		AA0000000000000000000043 /* Frameworks */ = {
			isa = PBXFrameworksBuildPhase;
			buildActionMask = 2147483647;
			files = (
			);
			runOnlyForDeploymentPostprocessing = 0;
		};
/* End PBXFrameworksBuildPhase section */

/* Begin PBXGroup section */
		AA0000000000000000000002 = {
			isa = PBXGroup;
			children = (
				AA0000000000000000000004 /* App */,
				AA0000000000000000000003 /* Products */,
			);
			sourceTree = "<group>";
		};
		AA0000000000000000000003 /* Products */ = {
			isa = PBXGroup;
			children = (
				AA0000000000000000000010 /* ModularHostApp.app */,
			);
			name = Products;
			sourceTree = "<group>";
		};
		AA0000000000000000000004 /* App */ = {
			isa = PBXGroup;
			children = (
				AA0000000000000000000012 /* main.swift */,
				AA0000000000000000000013 /* LaunchScreen.storyboard */,
				AA0000000000000000000014 /* Assets.xcassets */,
				AA0000000000000000000015 /* Localizable.xcstrings */,
			);
			path = App;
			sourceTree = "<group>";
		};
/* End PBXGroup section */

/* Begin PBXNativeTarget section */
		AA0000000000000000000030 /* ModularHostApp */ = {
			isa = PBXNativeTarget;
			buildConfigurationList = AA0000000000000000000063 /* Build configuration list for PBXNativeTarget "ModularHostApp" */;
			buildPhases = (
				AA0000000000000000000042 /* Sources */,
				AA0000000000000000000043 /* Frameworks */,
				AA0000000000000000000044 /* Resources */,
			);
			buildRules = (
			);
			dependencies = (
			);
			name = ModularHostApp;
			productName = ModularHostApp;
			productReference = AA0000000000000000000010 /* ModularHostApp.app */;
			productType = "com.apple.product-type.application";
		};
/* End PBXNativeTarget section */

/* Begin PBXProject section */
		AA0000000000000000000001 /* Project object */ = {
			isa = PBXProject;
			attributes = {
				BuildIndependentTargetsInParallel = YES;
				LastSwiftUpdateCheck = 2600;
				LastUpgradeCheck = 2600;
			};
			buildConfigurationList = AA0000000000000000000060 /* Build configuration list for PBXProject "ModularHost" */;
			compatibilityVersion = "Xcode 14.0";
			developmentRegion = en;
			hasScannedForEncodings = 0;
			knownRegions = (
				en,
				th,
				Base,
			);
			mainGroup = AA0000000000000000000002;
			productRefGroup = AA0000000000000000000003 /* Products */;
			projectDirPath = "";
			projectRoot = "";
			targets = (
				AA0000000000000000000030 /* ModularHostApp */,
			);
		};
/* End PBXProject section */

/* Begin PBXResourcesBuildPhase section */
		AA0000000000000000000044 /* Resources */ = {
			isa = PBXResourcesBuildPhase;
			buildActionMask = 2147483647;
			files = (
				AA0000000000000000000021 /* LaunchScreen.storyboard in Resources */,
				AA0000000000000000000022 /* Assets.xcassets in Resources */,
				AA0000000000000000000023 /* Localizable.xcstrings in Resources */,
			);
			runOnlyForDeploymentPostprocessing = 0;
		};
/* End PBXResourcesBuildPhase section */

/* Begin PBXSourcesBuildPhase section */
		AA0000000000000000000042 /* Sources */ = {
			isa = PBXSourcesBuildPhase;
			buildActionMask = 2147483647;
			files = (
				AA0000000000000000000020 /* main.swift in Sources */,
			);
			runOnlyForDeploymentPostprocessing = 0;
		};
/* End PBXSourcesBuildPhase section */

/* Begin XCBuildConfiguration section */
		AA0000000000000000000061 /* Debug */ = {
			isa = XCBuildConfiguration;
			buildSettings = {
				ALWAYS_SEARCH_USER_PATHS = NO;
				CODE_SIGN_STYLE = Manual;
				DEBUG_INFORMATION_FORMAT = dwarf;
				GENERATE_INFOPLIST_FILE = YES;
				IPHONEOS_DEPLOYMENT_TARGET = 17.0;
				MACOSX_DEPLOYMENT_TARGET = 14.0;
				ONLY_ACTIVE_ARCH = YES;
				PRODUCT_BUNDLE_IDENTIFIER = solutions.dynacom.inix.modular.app;
				PRODUCT_NAME = "$(TARGET_NAME)";
				SDKROOT = iphoneos;
				SUPPORTED_PLATFORMS = "iphoneos iphonesimulator appletvos appletvsimulator watchos watchsimulator macosx";
				SWIFT_VERSION = 6.0;
				TVOS_DEPLOYMENT_TARGET = 17.0;
				WATCHOS_DEPLOYMENT_TARGET = 10.0;
			};
			name = Debug;
		};
		AA0000000000000000000062 /* Release */ = {
			isa = XCBuildConfiguration;
			buildSettings = {
				ALWAYS_SEARCH_USER_PATHS = NO;
				CODE_SIGN_STYLE = Manual;
				DEBUG_INFORMATION_FORMAT = dwarf;
				GENERATE_INFOPLIST_FILE = YES;
				IPHONEOS_DEPLOYMENT_TARGET = 17.0;
				MACOSX_DEPLOYMENT_TARGET = 14.0;
				PRODUCT_BUNDLE_IDENTIFIER = solutions.dynacom.inix.modular.app;
				PRODUCT_NAME = "$(TARGET_NAME)";
				SDKROOT = iphoneos;
				SUPPORTED_PLATFORMS = "iphoneos iphonesimulator appletvos appletvsimulator watchos watchsimulator macosx";
				SWIFT_COMPILATION_MODE = wholemodule;
				SWIFT_OPTIMIZATION_LEVEL = "-O";
				SWIFT_VERSION = 6.0;
				TVOS_DEPLOYMENT_TARGET = 17.0;
				WATCHOS_DEPLOYMENT_TARGET = 10.0;
			};
			name = Release;
		};
		AA0000000000000000000064 /* Debug */ = {
			isa = XCBuildConfiguration;
			buildSettings = {
			};
			name = Debug;
		};
		AA0000000000000000000065 /* Release */ = {
			isa = XCBuildConfiguration;
			buildSettings = {
			};
			name = Release;
		};
/* End XCBuildConfiguration section */

/* Begin XCConfigurationList section */
		AA0000000000000000000060 /* Build configuration list for PBXProject "ModularHost" */ = {
			isa = XCConfigurationList;
			buildConfigurations = (
				AA0000000000000000000061 /* Debug */,
				AA0000000000000000000062 /* Release */,
			);
			defaultConfigurationIsVisible = 0;
			defaultConfigurationName = Release;
		};
		AA0000000000000000000063 /* Build configuration list for PBXNativeTarget "ModularHostApp" */ = {
			isa = XCConfigurationList;
			buildConfigurations = (
				AA0000000000000000000064 /* Debug */,
				AA0000000000000000000065 /* Release */,
			);
			defaultConfigurationIsVisible = 0;
			defaultConfigurationName = Release;
		};
/* End XCConfigurationList section */
	};
	rootObject = AA0000000000000000000001 /* Project object */;
}
"""
    _write_text(path, content)


def generate_workspace(root: Path, modules: Sequence[ModuleSpec]) -> Dict[str, Path]:
    paths: Dict[str, Path] = {}

    pkg_dir = root / "Packages" / "CorePackages"
    _write_text(
        pkg_dir / "Package.swift",
        """// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "CorePackages",
    platforms: [.iOS(.v17), .tvOS(.v17), .macOS(.v14), .watchOS(.v10)],
    products: [
        .library(name: "CoreMathCXX", type: .static, targets: ["CoreMathCXX"]),
        .library(name: "CoreBridgeObjC", type: .static, targets: ["CoreBridgeObjC"]),
        .library(name: "DesignSystem", type: .dynamic, targets: ["DesignSystem"]),
    ],
    targets: [
        .target(name: "CoreMathCXX", publicHeadersPath: "include"),
        .target(name: "CoreBridgeObjC", dependencies: ["CoreMathCXX"], publicHeadersPath: "include"),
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
""",
    )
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
    _write_text(
        pkg_dir / "Sources/CoreBridgeObjC/include/CoreBridgeObjC.h",
        "#import <Foundation/Foundation.h>\nint inix_bridge_compute(int x);\n",
    )
    _write_text(
        pkg_dir / "Sources/CoreBridgeObjC/CoreBridgeObjC.m",
        "#import \"CoreBridgeObjC.h\"\n#include \"CoreMathCXX.hpp\"\nint inix_bridge_compute(int x) { return inix_core_math_add(x, 7); }\n",
    )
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

    # MediaShaders + SharedUI (including MainView.storyboard and WatchAssets.xcassets)
    _write_text(
        root / "Frameworks/MediaShaders/Shaders.metal",
        "#include <metal_stdlib>\nusing namespace metal;\nkernel void inix_tint(device float4 *out [[buffer(0)]], uint gid [[thread_position_in_grid]]) { out[gid] = float4(0.145, 0.388, 0.922, 1.0); }\n",
    )
    _write_text(
        root / "Frameworks/MediaShaders/MediaShaders.swift",
        "public enum MediaShadersInfo { public static let kernel = \"inix_tint\" }\n",
    )
    _write_text(
        root / "Frameworks/SharedUI/MainView.storyboard",
        _minimal_storyboard("scene-main", "vc-main", "view-main", launch=False),
    )
    _write_json(
        root / "Frameworks/SharedUI/Assets.xcassets/Contents.json",
        {"info": {"author": "xcode", "version": 1}},
    )
    _write_json(
        root / "Watch/WatchAssets.xcassets/Contents.json",
        {"info": {"author": "xcode", "version": 1}},
    )

    # VisionML XCFramework (5 arm64 slices)
    xcf_dir = root / "Vendor/VisionML.xcframework"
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
        _write_text(xcf_dir / slice_id / "VisionML.framework/VisionML", f"XCF_SLICE:{slice_id}\n")

    _write_json(
        root / "Models/Classifier.mlmodel.spec.json",
        {
            "specificationVersion": 8,
            "description": {"metadata": {"shortDescription": "iNIX modular fixture"}},
            "target": "VisionML",
        },
    )

    # App sources referenced by ModularHost.xcodeproj
    app_dir = root / "App"
    _write_text(app_dir / "main.swift", "import Foundation\nprint(\"inix-modular\")\n")
    _write_text(app_dir / "LaunchScreen.storyboard", _minimal_storyboard("scene-1", "vc-1", "view-1", launch=True))
    _write_json(app_dir / "Assets.xcassets/Contents.json", {"info": {"author": "xcode", "version": 1}})
    _write_json(
        app_dir / "Assets.xcassets/AccentColor.colorset/Contents.json",
        {
            "colors": [
                {
                    "color": {
                        "color-space": "srgb",
                        "components": {"alpha": "1.000", "blue": "0.800", "green": "0.400", "red": "0.200"},
                    },
                    "idiom": "universal",
                }
            ],
            "info": {"author": "xcode", "version": 1},
        },
    )
    _write_json(
        app_dir / "Localizable.xcstrings",
        {
            "sourceLanguage": "en",
            "version": "1.0",
            "strings": {
                "greeting": {
                    "localizations": {
                        "en": {"stringUnit": {"state": "translated", "value": "Hello"}},
                        "th": {"stringUnit": {"state": "translated", "value": "สวัสดี"}},
                    }
                }
            },
        },
    )
    _write_text(app_dir / "en.lproj/Localizable.strings", "\"greeting\" = \"Hello\";\n")
    _write_text(app_dir / "th.lproj/Localizable.strings", "\"greeting\" = \"สวัสดี\";\n")

    # Derived bundle nesting
    bundle = root / "DerivedBundles/ModularHostApp.app"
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
        {"com.apple.security.application-groups": ["group.solutions.dynacom.inix.modular"]},
    )
    for fw in ("DesignSystem", "MediaShaders", "SharedUI"):
        _write_plist(
            bundle / "Frameworks" / f"{fw}.framework/Info.plist",
            {
                "CFBundleExecutable": fw,
                "CFBundleIdentifier": f"solutions.dynacom.inix.modular.{fw.lower()}",
                "CFBundleName": fw,
                "CFBundlePackageType": "FMWK",
                "CFBundleShortVersionString": "1.0.0",
                "CFBundleVersion": "1",
            },
        )
    for ext_name, pt in (
        ("ShareExtension.appex", "com.apple.share-services"),
        ("HomeWidgetExtension.appex", "com.apple.widgetkit-extension"),
    ):
        _write_plist(
            bundle / "PlugIns" / ext_name / "Info.plist",
            {
                "CFBundleExecutable": ext_name.replace(".appex", ""),
                "CFBundleIdentifier": f"solutions.dynacom.inix.modular.app.{'share-ext' if 'Share' in ext_name else 'widget'}",
                "CFBundleName": ext_name.replace(".appex", ""),
                "CFBundlePackageType": "XPC!",
                "CFBundleShortVersionString": "1.0.0",
                "CFBundleVersion": "1",
                "NSExtension": {"NSExtensionPointIdentifier": pt},
            },
        )
        _write_plist(
            bundle / "PlugIns" / ext_name / ext_name.replace(".appex", ".entitlements"),
            {"com.apple.security.application-groups": ["group.solutions.dynacom.inix.modular"]},
        )
    _write_plist(
        bundle / "Watch/WatchCompanion.app/Info.plist",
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

    # Real Xcode project + workspace
    proj_dir = root / "ModularHost.xcodeproj"
    _write_pbxproj(proj_dir / "project.pbxproj")
    _write_json(
        proj_dir / "graph.json",
        {
            "schema": 1,
            "workspace": "ModularHost.xcworkspace",
            "swiftpm_packages": ["Packages/CorePackages"],
            "targets": [asdict(m) for m in modules],
            "supported_arm_targets": list(SUPPORTED_TARGETS),
            "deferred_targets": list(DEFERRED_TARGETS),
        },
    )
    _write_text(
        root / "ModularHost.xcworkspace/contents.xcworkspacedata",
        """<?xml version="1.0" encoding="UTF-8"?>
<Workspace version="1.0">
   <FileRef location="group:ModularHost.xcodeproj"></FileRef>
   <FileRef location="group:Packages/CorePackages"></FileRef>
</Workspace>
""",
    )
    paths["xcodeproj"] = proj_dir
    paths["app_bundle"] = bundle
    return paths


def validate_workspace(root: Path, modules: Sequence[ModuleSpec]) -> List[CheckResult]:
    results: List[CheckResult] = []

    def run_check(name: str, fn) -> None:
        t0 = time.monotonic()
        try:
            detail, artifacts = fn()
            results.append(CheckResult(name=name, status="pass", detail=detail, duration_ms=round((time.monotonic() - t0) * 1000, 2), artifacts=artifacts or {}))
        except Exception as exc:
            results.append(CheckResult(name=name, status="fail", detail=str(exc), duration_ms=round((time.monotonic() - t0) * 1000, 2)))

    def check_dag() -> Tuple[str, Dict[str, str]]:
        order = validate_dag(modules)
        assert order[-1] == "ModularHostApp"
        return f"acyclic DAG with {len(order)} modules", {}

    def check_xcodeproj_ingest() -> Tuple[str, Dict[str, str]]:
        proj = root / "ModularHost.xcodeproj"
        proc = subprocess.run(
            ["python3", "-I", str(REPO_ROOT / "scripts/xcodeproj-ingest/ingest.py"), str(proj)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"ingest.py failed rc={proc.returncode}: {(proc.stderr or proc.stdout).strip()[:400]}"
        return f"real scripts/xcodeproj-ingest/ingest.py parsed ModularHost.xcodeproj ({len(proc.stdout)} bytes output)", {}

    def check_l10n_compiler() -> Tuple[str, Dict[str, str]]:
        out_dir = root / "compiled-l10n"
        xc_src = root / "App/Localizable.xcstrings"
        proc = subprocess.run(
            ["python3", "-I", str(REPO_ROOT / "scripts/l10n/l10n.py"), "xcstrings", str(xc_src), str(out_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"l10n.py xcstrings failed: {proc.stderr.strip()}"
        assert (out_dir / "en.lproj/Localizable.strings").is_file()
        assert (out_dir / "th.lproj/Localizable.strings").is_file()
        str_out = out_dir / "copied-th.strings"
        proc2 = subprocess.run(
            ["python3", "-I", str(REPO_ROOT / "scripts/l10n/l10n.py"), "strings", str(root / "App/th.lproj/Localizable.strings"), str(str_out)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc2.returncode == 0, f"l10n.py strings failed: {proc2.stderr.strip()}"
        assert str_out.is_file()
        return "real scripts/l10n/l10n.py compiled Localizable.xcstrings (en, th) and .strings", {}

    def check_host_cxx_compile() -> Tuple[str, Dict[str, str]]:
        cxx = shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
        if not cxx:
            raise RuntimeError("no host C++ compiler (c++/clang++/g++) found")
        inc = root / "Packages/CorePackages/Sources/CoreMathCXX/include"
        src = root / "Packages/CorePackages/Sources/CoreMathCXX/CoreMathCXX.cpp"
        out_obj = root / "CoreMathCXX.host.o"
        proc = subprocess.run(
            [cxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(inc), "-c", str(src), "-o", str(out_obj)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0 and out_obj.is_file(), f"host c++ failed: {proc.stderr.strip()}"
        return f"compiled CoreMathCXX.cpp with host C++ ({out_obj.stat().st_size} bytes)", {}

    def check_xcframework_and_nesting() -> Tuple[str, Dict[str, str]]:
        xcf = root / "Vendor/VisionML.xcframework"
        info = plistlib.loads((xcf / "Info.plist").read_bytes())
        assert info["CFBundlePackageType"] == "XFWK"
        libs = info["AvailableLibraries"]
        assert len(libs) == 5
        for lib in libs:
            assert lib["SupportedArchitectures"] == ["arm64"]
            assert (xcf / lib["LibraryIdentifier"] / lib["BinaryPath"]).is_file()

        app = root / "DerivedBundles/ModularHostApp.app"
        host_info = plistlib.loads((app / "Info.plist").read_bytes())
        host_id = host_info["CFBundleIdentifier"]
        host_groups = set(plistlib.loads((app / "ModularHostApp.entitlements").read_bytes())["com.apple.security.application-groups"])
        for ext_name, pt in (
            ("ShareExtension.appex", "com.apple.share-services"),
            ("HomeWidgetExtension.appex", "com.apple.widgetkit-extension"),
        ):
            ext_info = plistlib.loads((app / "PlugIns" / ext_name / "Info.plist").read_bytes())
            assert ext_info["CFBundlePackageType"] == "XPC!"
            assert ext_info["CFBundleIdentifier"].startswith(host_id + ".")
            assert ext_info["NSExtension"]["NSExtensionPointIdentifier"] == pt
            ent_name = ext_name.replace(".appex", ".entitlements")
            ext_groups = set(plistlib.loads((app / "PlugIns" / ext_name / ent_name).read_bytes())["com.apple.security.application-groups"])
            assert host_groups.issubset(ext_groups)
        watch_info = plistlib.loads((app / "Watch/WatchCompanion.app/Info.plist").read_bytes())
        assert watch_info["WKApplication"] is True and watch_info["WKCompanionAppBundleIdentifier"] == host_id
        for fw in ("DesignSystem", "MediaShaders", "SharedUI"):
            assert plistlib.loads((app / "Frameworks" / f"{fw}.framework/Info.plist").read_bytes())["CFBundlePackageType"] == "FMWK"
        return "5-slice arm64 XCFramework, 3 frameworks, 2 appex extensions, and watchOS companion verified", {}

    def check_resources_on_disk() -> Tuple[str, Dict[str, str]]:
        expected = [
            "Packages/CorePackages/Package.swift",
            "Packages/CorePackages/Sources/CoreMathCXX/include/CoreMathCXX.hpp",
            "Packages/CorePackages/Sources/CoreMathCXX/CoreMathCXX.cpp",
            "Packages/CorePackages/Sources/CoreBridgeObjC/CoreBridgeObjC.m",
            "Packages/CorePackages/Sources/DesignSystem/Theme.swift",
            "Packages/CorePackages/Sources/DesignSystem/Resources/Assets.xcassets/Contents.json",
            "Packages/CorePackages/Sources/DesignSystem/Resources/Localizable.xcstrings",
            "Frameworks/MediaShaders/Shaders.metal",
            "Frameworks/SharedUI/MainView.storyboard",
            "Frameworks/SharedUI/Assets.xcassets/Contents.json",
            "Watch/WatchAssets.xcassets/Contents.json",
            "Models/Classifier.mlmodel.spec.json",
            "App/LaunchScreen.storyboard",
            "App/Assets.xcassets/AccentColor.colorset/Contents.json",
            "App/Localizable.xcstrings",
            "App/en.lproj/Localizable.strings",
            "App/th.lproj/Localizable.strings",
            "ModularHost.xcodeproj/project.pbxproj",
            "ModularHost.xcworkspace/contents.xcworkspacedata",
        ]
        missing = [p for p in expected if not (root / p).is_file()]
        assert not missing, f"missing declared resources: {missing}"
        return f"all {len(expected)} declared workspace resources present on disk", {}

    def check_determinism() -> Tuple[str, Dict[str, str]]:
        with tempfile.TemporaryDirectory(prefix="inix-mod-det-") as tmp2:
            r2 = Path(tmp2)
            generate_workspace(r2, modules)
            # Re-hash only generated fixture before compiled outputs
            h1 = _sha256_tree(root)
            h2 = _sha256_tree(r2)
            assert h1 == h2, f"non-deterministic workspace generation: {h1} != {h2}"
        return f"workspace tree sha256 identical across clean generations ({h1[:12]})", {"tree_sha256": h1}

    run_check("module_dag_acyclic", check_dag)
    run_check("resources_present_on_disk", check_resources_on_disk)
    run_check("workspace_generation_deterministic", check_determinism)
    run_check("xcodeproj_ingest_real_parser", check_xcodeproj_ingest)
    run_check("l10n_real_xcstrings_and_strings", check_l10n_compiler)
    run_check("host_cxx_compile_coremath", check_host_cxx_compile)
    run_check("xcframework_and_bundle_nesting", check_xcframework_and_nesting)
    return results


def run_live_checks(root: Path) -> List[CheckResult]:
    results: List[CheckResult] = []
    llvm_dir = os.environ.get("INIX_LLVM_BIN", "")
    clang_bin = str(Path(llvm_dir) / "clang") if llvm_dir else ""
    macos_sdk = os.environ.get("INIX_MACOS_SDK", "")

    if not clang_bin or not Path(clang_bin).is_file() or not macos_sdk or not Path(macos_sdk).is_dir():
        results.append(
            CheckResult(
                name="live_cxx_arm64_macos_cross_compile",
                status="skip",
                detail="INIX_LLVM_BIN/clang or INIX_MACOS_SDK not present; skipped live Apple cross-compile",
            )
        )
        return results

    t0 = time.monotonic()
    inc = root / "Packages/CorePackages/Sources/CoreMathCXX/include"
    src = root / "Packages/CorePackages/Sources/CoreMathCXX/CoreMathCXX.cpp"
    out_obj = root / "CoreMathCXX.macos-arm64.o"
    cmd = [clang_bin, "-target", "arm64-apple-macosx14.0", "-isysroot", macos_sdk, "-I", str(inc), "-c", str(src), "-o", str(out_obj)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError as exc:
        results.append(
            CheckResult(
                name="live_cxx_arm64_macos_cross_compile",
                status="skip",
                detail=f"could not execute {clang_bin} on this runner architecture: {exc}",
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )
        return results

    if proc.returncode == 0 and out_obj.is_file():
        results.append(
            CheckResult(
                name="live_cxx_arm64_macos_cross_compile",
                status="pass",
                detail=f"cross-compiled CoreMathCXX.cpp for arm64-apple-macosx14.0 ({out_obj.stat().st_size} bytes)",
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )
    else:
        results.append(
            CheckResult(
                name="live_cxx_arm64_macos_cross_compile",
                status="fail",
                detail=f"rc={proc.returncode}: {proc.stderr.strip()[:400]}",
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )
    return results


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Multi-modal modular Apple ARM graph fixture & harness")
    p.add_argument("--self-test", action="store_true", help="Run deterministic offline + real parser/host compiler checks")
    p.add_argument("--live", action="store_true", help="Also run live Apple cross-compile probe if SDK/LLVM present")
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
    passed = [c for c in checks if c.status == "pass"]
    skipped = [c for c in checks if c.status == "skip"]
    report = {
        "schema": 1,
        "suite": "arm_modular_graph",
        "task": "mo-ao6s0c",
        "module_count": len(modules),
        "supported_targets": list(SUPPORTED_TARGETS),
        "deferred_targets": list(DEFERRED_TARGETS),
        "passed": len(passed),
        "failed": len(failed),
        "skipped": len(skipped),
        "status": "fail" if failed else "pass",
        "checks": [asdict(c) for c in checks],
    }

    if args.json:
        _write_json(args.json, report)

    for c in checks:
        print(f"{c.status.upper():4s} {c.name}: {c.detail}")

    if failed:
        print(f"arm_modular_graph: {len(failed)} check(s) failed ({len(passed)} passed, {len(skipped)} skipped)", file=sys.stderr)
        return 1
    print(f"arm_modular_graph: {len(passed)} check(s) passed ({len(skipped)} skipped)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
