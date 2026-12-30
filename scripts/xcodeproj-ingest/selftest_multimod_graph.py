#!/usr/bin/env python3
"""Multi-module (12-target) DAG & layered xcconfig stress test for iNIX.

Generates a deterministic, self-contained 12-module Xcode project with diamond
and layered PBXTargetDependency edges plus multi-level xcconfig inheritance,
then exercises real iNIX and host build tools against it:

1. Parses the generated `.xcodeproj` with `scripts/xcodeproj-ingest/ingest.py`
   and checks all 12 targets and their resolved `PBXTargetDependency` edges.
2. Verifies layered `xcconfig` precedence (`project xcconfig < project pbxproj
   < target xcconfig < target pbxproj`), `$(inherited)` accumulation, and
   SDK-conditional bindings (`iphoneos` vs `iphonesimulator`).
3. Computes topological build layers from the ingested dependency graph and
   asserts strict dependency ordering and deterministic graph hashing across
   clean regenerations.
4. Verifies negative cases fail loudly:
   - dependency cycle injected into the pbxproj target graph,
   - unresolved target dependency reference,
   - `#include` cycle in xcconfig files.
5. Compiles and links the equivalent 12-module C DAG end-to-end with the host
   C compiler (`cc`) and deterministic archiver (`ar`) in parallel layer order,
   then runs the linked binary and checks its exact computed output.

Modes:
  --self-test   Run all deterministic checks.
  --json PATH   Write structured JSON report to PATH.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple


HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import ingest  # noqa: E402


@dataclass(frozen=True)
class ModuleNode:
    name: str
    product_type: str
    product_ext: str
    layer: int
    deps: Tuple[str, ...] = ()
    has_objc: bool = False
    value_offset: int = 1
    use_target_xcconfig: bool = False


@dataclass
class CheckResult:
    name: str
    status: str  # pass | fail | skip
    detail: str
    elapsed_ms: float = 0.0
    metrics: Dict[str, object] = field(default_factory=dict)


def build_12_module_dag() -> List[ModuleNode]:
    """Return a deterministic 12-module diamond + layered dependency DAG."""
    return [
        # Layer 0: Foundation
        ModuleNode(
            "CoreBase",
            "com.apple.product-type.library.static",
            "a",
            layer=0,
            deps=(),
            has_objc=True,
            value_offset=2,
        ),
        # Layer 1: Core types & crypto & metrics
        ModuleNode(
            "CoreTypes",
            "com.apple.product-type.library.static",
            "a",
            layer=1,
            deps=("CoreBase",),
            has_objc=True,
            value_offset=3,
        ),
        ModuleNode(
            "CoreCrypto",
            "com.apple.product-type.library.static",
            "a",
            layer=1,
            deps=("CoreBase",),
            value_offset=5,
        ),
        ModuleNode(
            "CoreMetrics",
            "com.apple.product-type.library.static",
            "a",
            layer=1,
            deps=("CoreBase",),
            value_offset=7,
        ),
        # Layer 2: Core services (diamond over CoreBase via CoreTypes & CoreCrypto)
        ModuleNode(
            "CoreNet",
            "com.apple.product-type.framework",
            "framework",
            layer=2,
            deps=("CoreTypes", "CoreCrypto"),
            value_offset=11,
        ),
        ModuleNode(
            "CoreStorage",
            "com.apple.product-type.framework",
            "framework",
            layer=2,
            deps=("CoreTypes", "CoreCrypto"),
            has_objc=True,
            value_offset=13,
        ),
        ModuleNode(
            "DesignTokens",
            "com.apple.product-type.framework",
            "framework",
            layer=2,
            deps=("CoreTypes",),
            value_offset=17,
        ),
        # Layer 3: Domain (diamond merge over CoreNet & CoreStorage)
        ModuleNode(
            "DomainAuth",
            "com.apple.product-type.framework",
            "framework",
            layer=3,
            deps=("CoreNet", "CoreStorage", "CoreMetrics"),
            value_offset=19,
            use_target_xcconfig=True,
        ),
        ModuleNode(
            "DomainSync",
            "com.apple.product-type.framework",
            "framework",
            layer=3,
            deps=("CoreNet", "CoreStorage"),
            value_offset=23,
        ),
        # Layer 4: Features
        ModuleNode(
            "FeatureFeed",
            "com.apple.product-type.framework",
            "framework",
            layer=4,
            deps=("DomainSync", "DesignTokens", "CoreMetrics"),
            value_offset=29,
        ),
        ModuleNode(
            "FeatureSettings",
            "com.apple.product-type.framework",
            "framework",
            layer=4,
            deps=("DomainAuth", "DesignTokens"),
            value_offset=31,
            use_target_xcconfig=True,
        ),
        # Layer 5: Host application
        ModuleNode(
            "ParityMultiApp",
            "com.apple.product-type.application",
            "app",
            layer=5,
            deps=("FeatureFeed", "FeatureSettings", "DomainAuth", "DomainSync"),
            value_offset=37,
            use_target_xcconfig=True,
        ),
    ]


def _oid(tag: str, index: int) -> str:
    digest = hashlib.sha256(f"{tag}:{index}".encode("utf-8")).hexdigest().upper()
    return digest[:24]


def _plist_list(items: Sequence[str]) -> str:
    return f"({', '.join(items)}, )" if items else "()"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def generate_xcode_workspace(root: Path, modules: Sequence[ModuleNode]) -> Path:
    """Create a 12-target `.xcodeproj` with layered `.xcconfig` files and sources."""
    cfg_dir = root / "Config"
    _write(
        cfg_dir / "Common.xcconfig",
        (
            "IPHONEOS_DEPLOYMENT_TARGET = 16.0\n"
            "SWIFT_VERSION = 5.0\n"
            "OTHER_SWIFT_FLAGS = -DCOMMON\n"
            "MARKETING_VERSION = 1.0\n"
        ),
    )
    _write(
        cfg_dir / "ProjectBase.xcconfig",
        (
            '#include "Common.xcconfig"\n'
            "OTHER_SWIFT_FLAGS = $(inherited) -DPROJ_BASE\n"
            "CODE_SIGN_IDENTITY[sdk=iphoneos*] = iPhone Developer\n"
            "CODE_SIGN_IDENTITY[sdk=iphonesimulator*] = -\n"
        ),
    )
    _write(
        cfg_dir / "Debug.xcconfig",
        (
            '#include "ProjectBase.xcconfig"\n'
            "OTHER_SWIFT_FLAGS = $(inherited) -DDEBUG\n"
        ),
    )
    _write(
        cfg_dir / "Release.xcconfig",
        (
            '#include "ProjectBase.xcconfig"\n'
            "OTHER_SWIFT_FLAGS = $(inherited) -DRELEASE\n"
        ),
    )
    _write(
        cfg_dir / "TargetOverlay.xcconfig",
        (
            "IPHONEOS_DEPLOYMENT_TARGET = 17.0\n"
            "SWIFT_VERSION = 6.0\n"
            "MARKETING_VERSION = 2.0\n"
            "OTHER_SWIFT_FLAGS = $(inherited) -DTARGET_OVERLAY\n"
        ),
    )

    # Write module source stubs (Swift + optional Obj-C header/impl)
    for mod in modules:
        mdir = root / "Modules" / mod.name
        imports = "\n".join(f"import {d}" for d in mod.deps)
        if mod.name == "ParityMultiApp":
            body = f"{imports}\n\n@main\nstruct {mod.name} {{\n    static func main() {{}}\n}}\n"
        else:
            dep_sum = " + ".join(f"{d.lower()}Value()" for d in mod.deps) or "0"
            body = (
                f"{imports}\n\n"
                f"public func {mod.name.lower()}Value() -> Int {{\n"
                f"    return ({dep_sum}) + {mod.value_offset}\n"
                "}\n"
            )
        _write(mdir / f"{mod.name}.swift", body)
        if mod.has_objc:
            _write(
                mdir / f"{mod.name}ObjC.h",
                f"#pragma once\nint {mod.name.lower()}_objc_tag(void);\n",
            )
            _write(
                mdir / f"{mod.name}ObjC.m",
                (
                    f'#include "{mod.name}ObjC.h"\n'
                    f"int {mod.name.lower()}_objc_tag(void) {{ return {mod.value_offset}; }}\n"
                ),
            )

    # Build pbxproj object sections
    file_refs: List[str] = []
    build_files: List[str] = []
    groups: List[str] = []
    phases: List[str] = []
    configs: List[str] = []
    config_lists: List[str] = []
    proxies: List[str] = []
    deps_objs: List[str] = []
    targets_objs: List[str] = []
    target_ids: Dict[str, str] = {}
    root_children: List[str] = []
    product_refs: List[str] = []

    for idx, mod in enumerate(modules):
        target_ids[mod.name] = _oid("target", idx)

    # Config file references
    cfg_refs: Dict[str, str] = {}
    cfg_group_children: List[str] = []
    for cidx, cname in enumerate(
        ("Common.xcconfig", "ProjectBase.xcconfig", "Debug.xcconfig", "Release.xcconfig", "TargetOverlay.xcconfig")
    ):
        ref = _oid("cfgref", cidx)
        cfg_refs[cname] = ref
        cfg_group_children.append(ref)
        file_refs.append(
            f'\t\t{ref} /* {cname} */ = {{isa = PBXFileReference; lastKnownFileType = text.xcconfig; '
            f'path = {cname}; sourceTree = "<group>"; }};'
        )
    cfg_grp = _oid("group_cfg", 0)
    root_children.append(cfg_grp)
    groups.append(
        f'\t\t{cfg_grp} /* Config */ = {{isa = PBXGroup; children = {_plist_list(cfg_group_children)}; '
        f'path = Config; sourceTree = "<group>"; }};'
    )

    for idx, mod in enumerate(modules):
        tid = target_ids[mod.name]
        swift_ref = _oid("src_swift", idx)
        swift_bf = _oid("bf_swift", idx)
        prod_ref = _oid("prod", idx)
        product_refs.append(prod_ref)
        grp_id = _oid("group_mod", idx)
        root_children.append(grp_id)

        mod_children = [swift_ref]
        src_bfs = [swift_bf]
        file_refs.append(
            f'\t\t{swift_ref} /* {mod.name}.swift */ = {{isa = PBXFileReference; '
            f'lastKnownFileType = sourcecode.swift; path = {mod.name}.swift; sourceTree = "<group>"; }};'
        )
        build_files.append(
            f"\t\t{swift_bf} /* {mod.name}.swift in Sources */ = {{isa = PBXBuildFile; fileRef = {swift_ref}; }};"
        )
        if mod.has_objc:
            m_ref = _oid("src_m", idx)
            m_bf = _oid("bf_m", idx)
            mod_children.append(m_ref)
            src_bfs.append(m_bf)
            file_refs.append(
                f'\t\t{m_ref} /* {mod.name}ObjC.m */ = {{isa = PBXFileReference; '
                f'lastKnownFileType = sourcecode.c.objc; path = {mod.name}ObjC.m; sourceTree = "<group>"; }};'
            )
            build_files.append(
                f"\t\t{m_bf} /* {mod.name}ObjC.m in Sources */ = {{isa = PBXBuildFile; fileRef = {m_ref}; }};"
            )

        file_refs.append(
            f'\t\t{prod_ref} /* {mod.name}.{mod.product_ext} */ = {{isa = PBXFileReference; '
            f'includeInIndex = 0; path = {mod.name}.{mod.product_ext}; sourceTree = BUILT_PRODUCTS_DIR; }};'
        )
        groups.append(
            f'\t\t{grp_id} /* {mod.name} */ = {{isa = PBXGroup; children = {_plist_list(mod_children)}; '
            f'path = Modules/{mod.name}; sourceTree = "<group>"; }};'
        )

        src_phase = _oid("phase_src", idx)
        fw_phase = _oid("phase_fw", idx)
        phases.append(
            f"\t\t{src_phase} /* Sources */ = {{isa = PBXSourcesBuildPhase; buildActionMask = 2147483647; "
            f"files = {_plist_list(src_bfs)}; runOnlyForDeploymentPostprocessing = 0; }};"
        )
        phases.append(
            f"\t\t{fw_phase} /* Frameworks */ = {{isa = PBXFrameworksBuildPhase; buildActionMask = 2147483647; "
            f"files = (); runOnlyForDeploymentPostprocessing = 0; }};"
        )

        t_cfg_ids: List[str] = []
        for cidx, cname in enumerate(("Debug", "Release")):
            cid = _oid(f"tcfg_{idx}", cidx)
            t_cfg_ids.append(cid)
            base_cfg_line = (
                f"\t\t\tbaseConfigurationReference = {cfg_refs['TargetOverlay.xcconfig']};\n"
                if mod.use_target_xcconfig
                else ""
            )
            marketing_override = "\t\t\t\tMARKETING_VERSION = 3.0;\n" if (mod.name == "ParityMultiApp" and cname == "Release") else ""
            configs.append(
                f"\t\t{cid} /* {cname} */ = {{\n"
                "\t\t\tisa = XCBuildConfiguration;\n"
                f"{base_cfg_line}"
                "\t\t\tbuildSettings = {\n"
                f'\t\t\t\tPRODUCT_BUNDLE_IDENTIFIER = "solutions.dynacom.inix.multimod.{mod.name.lower()}";\n'
                f'\t\t\t\tPRODUCT_NAME = "{mod.name}";\n'
                "\t\t\t\tSDKROOT = iphoneos;\n"
                f"{marketing_override}"
                "\t\t\t};\n"
                f"\t\t\tname = {cname};\n"
                "\t\t};"
            )
        t_cfg_list = _oid("tcfglist", idx)
        config_lists.append(
            f"\t\t{t_cfg_list} /* Build configuration list for {mod.name} */ = {{\n"
            "\t\t\tisa = XCConfigurationList;\n"
            f"\t\t\tbuildConfigurations = {_plist_list(t_cfg_ids)};\n"
            "\t\t\tdefaultConfigurationIsVisible = 0;\n"
            "\t\t\tdefaultConfigurationName = Release;\n"
            "\t\t};"
        )

        t_dep_ids: List[str] = []
        for didx, dep_name in enumerate(mod.deps):
            dep_tid = target_ids[dep_name]
            px_id = _oid(f"proxy_{idx}", didx)
            dp_id = _oid(f"dep_{idx}", didx)
            t_dep_ids.append(dp_id)
            proxies.append(
                f"\t\t{px_id} /* PBXContainerItemProxy */ = {{\n"
                "\t\t\tisa = PBXContainerItemProxy;\n"
                f"\t\t\tcontainerPortal = {_oid('proj', 0)};\n"
                "\t\t\tproxyType = 1;\n"
                f"\t\t\tremoteGlobalIDString = {dep_tid};\n"
                f'\t\t\tremoteInfo = "{dep_name}";\n'
                "\t\t};"
            )
            deps_objs.append(
                f"\t\t{dp_id} /* PBXTargetDependency */ = {{\n"
                "\t\t\tisa = PBXTargetDependency;\n"
                f"\t\t\ttarget = {dep_tid};\n"
                f"\t\t\ttargetProxy = {px_id};\n"
                "\t\t};"
            )

        targets_objs.append(
            f"\t\t{tid} /* {mod.name} */ = {{\n"
            "\t\t\tisa = PBXNativeTarget;\n"
            f"\t\t\tbuildConfigurationList = {t_cfg_list};\n"
            f"\t\t\tbuildPhases = ({src_phase}, {fw_phase}, );\n"
            "\t\t\tbuildRules = ();\n"
            f"\t\t\tdependencies = {_plist_list(t_dep_ids)};\n"
            f'\t\t\tname = "{mod.name}";\n'
            f'\t\t\tproductName = "{mod.name}";\n'
            f"\t\t\tproductReference = {prod_ref};\n"
            f'\t\t\tproductType = "{mod.product_type}";\n'
            "\t\t};"
        )

    prod_grp = _oid("group_products", 0)
    root_children.append(prod_grp)
    groups.append(
        f'\t\t{prod_grp} /* Products */ = {{isa = PBXGroup; children = {_plist_list(product_refs)}; '
        f'name = Products; sourceTree = "<group>"; }};'
    )
    main_grp = _oid("group_main", 0)
    groups.append(
        f'\t\t{main_grp} = {{isa = PBXGroup; children = {_plist_list(root_children)}; sourceTree = "<group>"; }};'
    )

    p_dbg = _oid("pcfg", 0)
    p_rel = _oid("pcfg", 1)
    configs.append(
        f"\t\t{p_dbg} /* Debug */ = {{\n"
        "\t\t\tisa = XCBuildConfiguration;\n"
        f"\t\t\tbaseConfigurationReference = {cfg_refs['Debug.xcconfig']};\n"
        "\t\t\tbuildSettings = {\n"
        "\t\t\t\tCLANG_ENABLE_MODULES = YES;\n"
        "\t\t\t\tSDKROOT = iphoneos;\n"
        "\t\t\t};\n"
        "\t\t\tname = Debug;\n"
        "\t\t};"
    )
    configs.append(
        f"\t\t{p_rel} /* Release */ = {{\n"
        "\t\t\tisa = XCBuildConfiguration;\n"
        f"\t\t\tbaseConfigurationReference = {cfg_refs['Release.xcconfig']};\n"
        "\t\t\tbuildSettings = {\n"
        "\t\t\t\tCLANG_ENABLE_MODULES = YES;\n"
        "\t\t\t\tSDKROOT = iphoneos;\n"
        "\t\t\t};\n"
        "\t\t\tname = Release;\n"
        "\t\t};"
    )
    p_cfg_list = _oid("pcfglist", 0)
    config_lists.append(
        f"\t\t{p_cfg_list} /* Build configuration list for PBXProject */ = {{\n"
        "\t\t\tisa = XCConfigurationList;\n"
        f"\t\t\tbuildConfigurations = ({p_dbg}, {p_rel}, );\n"
        "\t\t\tdefaultConfigurationIsVisible = 0;\n"
        "\t\t\tdefaultConfigurationName = Release;\n"
        "\t\t};"
    )

    proj_id = _oid("proj", 0)
    all_target_ids = ", ".join(target_ids[m.name] for m in modules)
    pbxproj = "\n".join(
        [
            "// !$*UTF8*$!",
            "{",
            "\tarchiveVersion = 1;",
            "\tclasses = {};",
            "\tobjectVersion = 56;",
            "\tobjects = {",
            "/* Begin PBXBuildFile section */",
            *build_files,
            "/* End PBXBuildFile section */",
            "/* Begin PBXContainerItemProxy section */",
            *proxies,
            "/* End PBXContainerItemProxy section */",
            "/* Begin PBXFileReference section */",
            *file_refs,
            "/* End PBXFileReference section */",
            "/* Begin PBXFrameworksBuildPhase section */",
            "/* End PBXFrameworksBuildPhase section */",
            "/* Begin PBXGroup section */",
            *groups,
            "/* End PBXGroup section */",
            "/* Begin PBXNativeTarget section */",
            *targets_objs,
            "/* End PBXNativeTarget section */",
            "/* Begin PBXProject section */",
            f"\t\t{proj_id} /* Project object */ = {{",
            "\t\t\tisa = PBXProject;",
            f"\t\t\tbuildConfigurationList = {p_cfg_list};",
            '\t\t\tcompatibilityVersion = "Xcode 14.0";',
            f"\t\t\tmainGroup = {main_grp};",
            f"\t\t\tproductRefGroup = {prod_grp};",
            '\t\t\tprojectDirPath = "";',
            '\t\t\tprojectRoot = "";',
            f"\t\t\ttargets = ({all_target_ids}, );",
            "\t\t};",
            "/* End PBXProject section */",
            "/* Begin PBXSourcesBuildPhase section */",
            *phases,
            "/* End PBXSourcesBuildPhase section */",
            "/* Begin PBXTargetDependency section */",
            *deps_objs,
            "/* End PBXTargetDependency section */",
            "/* Begin XCBuildConfiguration section */",
            *configs,
            "/* End XCBuildConfiguration section */",
            "/* Begin XCConfigurationList section */",
            *config_lists,
            "/* End XCConfigurationList section */",
            "\t};",
            f"\trootObject = {proj_id};",
            "}",
            "",
        ]
    )

    proj_dir = root / "ParityMulti.xcodeproj"
    _write(proj_dir / "project.pbxproj", pbxproj)
    return proj_dir


def topo_layers(dep_map: Dict[str, Sequence[str]]) -> List[List[str]]:
    """Compute deterministic Kahn topological layers from {target: deps}."""
    known = set(dep_map)
    for target, deps in dep_map.items():
        for dep in deps:
            if dep not in known:
                raise ValueError(f"unresolved dependency: {target} -> {dep}")

    remaining: Set[str] = set(dep_map)
    done: Set[str] = set()
    layers: List[List[str]] = []
    while remaining:
        ready = sorted(t for t in remaining if all(d in done for d in dep_map[t]))
        if not ready:
            raise ValueError(f"dependency cycle detected involving: {', '.join(sorted(remaining))}")
        layers.append(ready)
        for t in ready:
            done.add(t)
            remaining.remove(t)
    return layers


def _expected_c_value(modules: Sequence[ModuleNode], x: int) -> int:
    memo: Dict[str, int] = {}
    by_name = {m.name: m for m in modules}

    def eval_mod(name: str) -> int:
        if name in memo:
            return memo[name]
        mod = by_name[name]
        total = mod.value_offset + (x if not mod.deps else 0)
        for d in mod.deps:
            total += eval_mod(d)
        memo[name] = total
        return total

    return eval_mod("ParityMultiApp")


def _compile_and_link_c_dag(
    root: Path,
    modules: Sequence[ModuleNode],
    layers: Sequence[Sequence[str]],
    jobs: int = 4,
) -> Tuple[str, str, int]:
    """Compile all 12 modules in topological layer order with real host cc/ar."""
    cc = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    ar = shutil.which("ar") or shutil.which("llvm-ar")
    if not cc or not ar:
        raise RuntimeError("cc/ar not found in PATH")

    src_dir = root / "c_src"
    out_dir = root / "c_out"
    src_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    for mod in modules:
        sym = mod.name.lower()
        inc_lines = "\n".join(f'#include "{d}.h"' for d in mod.deps)
        _write(
            src_dir / f"{mod.name}.h",
            f"#pragma once\n{inc_lines}\nint {sym}_eval(int x);\n",
        )
        if not mod.deps:
            expr = f"x + {mod.value_offset}"
        else:
            expr = " + ".join([f"{d.lower()}_eval(x)" for d in mod.deps] + [str(mod.value_offset)])
        _write(
            src_dir / f"{mod.name}.c",
            f'#include "{mod.name}.h"\nint {sym}_eval(int x) {{ return {expr}; }}\n',
        )

    _write(
        src_dir / "driver.c",
        (
            "#include <stdio.h>\n"
            '#include "ParityMultiApp.h"\n'
            'int main(void) { printf("%d\\n", paritymultiapp_eval(3)); return 0; }\n'
        ),
    )

    flags = ["-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-fno-ident"]

    def compile_one(name: str) -> Path:
        obj = out_dir / f"{name}.o"
        proc = subprocess.run(
            [cc, *flags, "-I", str(src_dir), "-c", str(src_dir / f"{name}.c"), "-o", str(obj)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"cc failed for {name}: {proc.stderr.strip()}")
        return obj

    obj_paths: List[Path] = []
    for layer in layers:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            futs = [pool.submit(compile_one, name) for name in layer]
            for fut in concurrent.futures.as_completed(futs):
                obj_paths.append(fut.result())

    archive = out_dir / "libparity_multimod.a"
    sorted_objs = [str(p) for p in sorted(obj_paths, key=lambda p: p.name)]
    proc = subprocess.run([ar, "rcsD", str(archive), *sorted_objs], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        proc = subprocess.run([ar, "rcs", str(archive), *sorted_objs], capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"ar failed: {proc.stderr.strip()}")

    exe = out_dir / "parity_multimod_app"
    link = subprocess.run(
        [cc, *flags, "-I", str(src_dir), str(src_dir / "driver.c"), str(archive), "-o", str(exe)],
        capture_output=True,
        text=True,
        check=False,
    )
    if link.returncode != 0:
        raise RuntimeError(f"link failed: {link.stderr.strip()}")

    run = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
    if run.returncode != 0:
        raise RuntimeError(f"binary failed with rc={run.returncode}: {run.stderr.strip()}")

    archive_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    return run.stdout.strip(), archive_sha, len(obj_paths)


def run_suite() -> List[CheckResult]:
    results: List[CheckResult] = []
    modules = build_12_module_dag()
    expected_deps = {m.name: list(m.deps) for m in modules}

    with tempfile.TemporaryDirectory(prefix="inix-multimod12-") as tmp:
        root_a = Path(tmp) / "gen_a"
        root_b = Path(tmp) / "gen_b"

        # 1. Generate and ingest with real ingest.py
        t0 = time.monotonic()
        proj_a = generate_xcode_workspace(root_a, modules)
        plan_a = ingest.ingest(str(proj_a))
        proj_data = plan_a["projects"][0]
        targets_by_name = {t["name"]: t for t in proj_data["targets"]}
        actual_deps = {name: list(t["dependencies"]) for name, t in targets_by_name.items()}
        ingest_ok = (
            len(targets_by_name) == len(modules) >= 12
            and actual_deps == expected_deps
            and proj_data["configurations"] == ["Debug", "Release"]
        )
        results.append(
            CheckResult(
                name="ingest_12_module_graph",
                status="pass" if ingest_ok else "fail",
                detail=f"parsed {len(targets_by_name)} targets with exact PBXTargetDependency match={actual_deps == expected_deps}",
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
                metrics={"target_count": len(targets_by_name), "configurations": proj_data["configurations"]},
            )
        )

        # 2. Layered xcconfig resolution & SDK conditionals
        t0 = time.monotonic()
        dbg_app = targets_by_name["ParityMultiApp"]["resolved"]["Debug"]["iphoneos"]["settings"]
        dbg_app_sim = targets_by_name["ParityMultiApp"]["resolved"]["Debug"]["iphonesimulator"]["settings"]
        rel_app = targets_by_name["ParityMultiApp"]["resolved"]["Release"]["iphoneos"]["settings"]
        dbg_base = targets_by_name["CoreBase"]["resolved"]["Debug"]["iphoneos"]["settings"]
        xcconfig_ok = (
            dbg_base["IPHONEOS_DEPLOYMENT_TARGET"] == "16.0"
            and dbg_base["SWIFT_VERSION"] == "5.0"
            and dbg_base["OTHER_SWIFT_FLAGS"] == "-DCOMMON -DPROJ_BASE -DDEBUG"
            and dbg_app["IPHONEOS_DEPLOYMENT_TARGET"] == "17.0"
            and dbg_app["SWIFT_VERSION"] == "6.0"
            and dbg_app["MARKETING_VERSION"] == "2.0"
            and dbg_app["OTHER_SWIFT_FLAGS"] == "-DCOMMON -DPROJ_BASE -DDEBUG -DTARGET_OVERLAY"
            and dbg_app["CODE_SIGN_IDENTITY"] == "iPhone Developer"
            and dbg_app_sim["CODE_SIGN_IDENTITY"] == "-"
            and rel_app["MARKETING_VERSION"] == "3.0"
            and rel_app["OTHER_SWIFT_FLAGS"] == "-DCOMMON -DPROJ_BASE -DRELEASE -DTARGET_OVERLAY"
        )
        results.append(
            CheckResult(
                name="layered_xcconfig_resolution",
                status="pass" if xcconfig_ok else "fail",
                detail=(
                    f"CoreBase flags={dbg_base.get('OTHER_SWIFT_FLAGS')!r}, "
                    f"App Debug flags={dbg_app.get('OTHER_SWIFT_FLAGS')!r}, "
                    f"App Release MARKETING_VERSION={rel_app.get('MARKETING_VERSION')!r}, "
                    f"sim CODE_SIGN_IDENTITY={dbg_app_sim.get('CODE_SIGN_IDENTITY')!r}"
                ),
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 3. Deterministic topological ordering & regeneration stability
        t0 = time.monotonic()
        proj_b = generate_xcode_workspace(root_b, modules)
        plan_b = ingest.ingest(str(proj_b))
        layers_a = topo_layers(actual_deps)
        deps_b = {t["name"]: list(t["dependencies"]) for t in plan_b["projects"][0]["targets"]}
        layers_b = topo_layers(deps_b)
        rank = {name: li for li, layer in enumerate(layers_a) for name in layer}
        order_valid = all(
            rank[dep] < rank[name]
            for name, dlist in actual_deps.items()
            for dep in dlist
        )
        hash_a = hashlib.sha256(json.dumps(actual_deps, sort_keys=True).encode("utf-8")).hexdigest()
        hash_b = hashlib.sha256(json.dumps(deps_b, sort_keys=True).encode("utf-8")).hexdigest()
        topo_ok = order_valid and layers_a == layers_b and hash_a == hash_b and len(layers_a) == 6
        results.append(
            CheckResult(
                name="topological_order_deterministic",
                status="pass" if topo_ok else "fail",
                detail=f"{len(layers_a)} layers, order_valid={order_valid}, graph_sha256={hash_a[:12]}",
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
                metrics={"layers": layers_a, "graph_sha256": hash_a},
            )
        )

        # 4. Cycle detection on mutated pbxproj graph
        t0 = time.monotonic()
        cyc_root = Path(tmp) / "cycle"
        shutil.copytree(root_a, cyc_root)
        cyc_pbx = cyc_root / "ParityMulti.xcodeproj" / "project.pbxproj"
        text = cyc_pbx.read_text(encoding="utf-8")
        base_tid = _oid("target", 0)
        feed_tid = _oid("target", 9)
        cyc_px = _oid("cyc_proxy", 0)
        cyc_dp = _oid("cyc_dep", 0)
        text = text.replace(
            "/* Begin PBXContainerItemProxy section */\n",
            (
                "/* Begin PBXContainerItemProxy section */\n"
                f"\t\t{cyc_px} /* PBXContainerItemProxy */ = {{\n"
                "\t\t\tisa = PBXContainerItemProxy;\n"
                f"\t\t\tcontainerPortal = {_oid('proj', 0)};\n"
                "\t\t\tproxyType = 1;\n"
                f"\t\t\tremoteGlobalIDString = {feed_tid};\n"
                '\t\t\tremoteInfo = "FeatureFeed";\n'
                "\t\t};\n"
            ),
            1,
        )
        text = text.replace(
            "/* Begin PBXTargetDependency section */\n",
            (
                "/* Begin PBXTargetDependency section */\n"
                f"\t\t{cyc_dp} /* PBXTargetDependency */ = {{\n"
                "\t\t\tisa = PBXTargetDependency;\n"
                f"\t\t\ttarget = {feed_tid};\n"
                f"\t\t\ttargetProxy = {cyc_px};\n"
                "\t\t};\n"
            ),
            1,
        )
        target_marker = f'\t\t{base_tid} /* CoreBase */ = {{\n'
        idx_start = text.index(target_marker)
        dep_marker = "\t\t\tdependencies = ();\n"
        idx_dep = text.index(dep_marker, idx_start)
        text = text[:idx_dep] + f"\t\t\tdependencies = ({cyc_dp}, );\n" + text[idx_dep + len(dep_marker) :]
        cyc_pbx.write_text(text, encoding="utf-8")
        cyc_plan = ingest.ingest(str(cyc_root / "ParityMulti.xcodeproj"))
        cyc_deps = {t["name"]: list(t["dependencies"]) for t in cyc_plan["projects"][0]["targets"]}
        cycle_caught = False
        cycle_msg = ""
        try:
            topo_layers(cyc_deps)
        except ValueError as exc:
            cycle_caught = "cycle" in str(exc) and "CoreBase" in str(exc) and "FeatureFeed" in str(exc)
            cycle_msg = str(exc)
        results.append(
            CheckResult(
                name="cycle_detection",
                status="pass" if cycle_caught else "fail",
                detail=cycle_msg or "cycle was NOT detected",
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 5. Unresolved target dependency rejection (through real ingest.py)
        t0 = time.monotonic()
        unres_root = Path(tmp) / "unresolved"
        shutil.copytree(root_a, unres_root)
        unres_pbx = unres_root / "ParityMulti.xcodeproj" / "project.pbxproj"
        utext = unres_pbx.read_text(encoding="utf-8")
        ghost_tid = _oid("ghost_missing_target", 999)
        feed_tid = _oid("target", 9)
        unres_px = _oid("unres_proxy", 0)
        unres_dp = _oid("unres_dep", 0)
        utext = utext.replace(
            "/* Begin PBXContainerItemProxy section */\n",
            (
                "/* Begin PBXContainerItemProxy section */\n"
                f"\t\t{unres_px} /* PBXContainerItemProxy */ = {{\n"
                "\t\t\tisa = PBXContainerItemProxy;\n"
                f"\t\t\tcontainerPortal = {_oid('proj', 0)};\n"
                "\t\t\tproxyType = 1;\n"
                f"\t\t\tremoteGlobalIDString = {ghost_tid};\n"
                '\t\t\tremoteInfo = "MissingGhostModule";\n'
                "\t\t};\n"
            ),
            1,
        )
        utext = utext.replace(
            "/* Begin PBXTargetDependency section */\n",
            (
                "/* Begin PBXTargetDependency section */\n"
                f"\t\t{unres_dp} /* PBXTargetDependency */ = {{\n"
                "\t\t\tisa = PBXTargetDependency;\n"
                f"\t\t\ttarget = {ghost_tid};\n"
                f"\t\t\ttargetProxy = {unres_px};\n"
                "\t\t};\n"
            ),
            1,
        )
        feed_marker = f'\t\t{feed_tid} /* FeatureFeed */ = {{\n'
        f_start = utext.index(feed_marker)
        f_dep_start = utext.index("\t\t\tdependencies = (", f_start)
        f_dep_end = utext.index(");\n", f_dep_start)
        existing_deps = utext[f_dep_start + len("\t\t\tdependencies = (") : f_dep_end].strip()
        new_deps = f"{existing_deps} {unres_dp}, " if existing_deps else f"{unres_dp}, "
        utext = utext[: f_dep_start + len("\t\t\tdependencies = (")] + new_deps + utext[f_dep_end:]
        unres_pbx.write_text(utext, encoding="utf-8")

        unres_caught = False
        unres_msg = ""
        try:
            unres_plan = ingest.ingest(str(unres_root / "ParityMulti.xcodeproj"))
            unres_deps = {t["name"]: list(t["dependencies"]) for t in unres_plan["projects"][0]["targets"]}
            topo_layers(unres_deps)
        except (KeyError, ValueError) as exc:
            unres_caught = ghost_tid in str(exc) or "unresolved dependency" in str(exc)
            unres_msg = f"ingest.py rejected dangling target dependency ({type(exc).__name__}: {exc})"
        results.append(
            CheckResult(
                name="unresolved_dependency_detection",
                status="pass" if unres_caught else "fail",
                detail=unres_msg or "unresolved dependency was NOT detected",
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 6. xcconfig include cycle detection
        t0 = time.monotonic()
        inc_dir = Path(tmp) / "xcc_cycle"
        _write(inc_dir / "A.xcconfig", '#include "B.xcconfig"\nFOO = 1\n')
        _write(inc_dir / "B.xcconfig", '#include "A.xcconfig"\nBAR = 2\n')
        xcc_cycle_caught = False
        xcc_msg = ""
        try:
            ingest.Xcconfig(str(inc_dir / "A.xcconfig"), [])
        except ValueError as exc:
            xcc_cycle_caught = "xcconfig include cycle" in str(exc)
            xcc_msg = str(exc)
        results.append(
            CheckResult(
                name="xcconfig_include_cycle_detection",
                status="pass" if xcc_cycle_caught else "fail",
                detail=xcc_msg or "xcconfig include cycle was NOT detected",
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 7. End-to-end 12-module compilation, deterministic archiving, linking, and execution
        t0 = time.monotonic()
        out_val, arch_sha, compiled_count = _compile_and_link_c_dag(root_a, modules, layers_a, jobs=4)
        expected_val = str(_expected_c_value(modules, 3))
        e2e_ok = out_val == expected_val and compiled_count == len(modules)
        results.append(
            CheckResult(
                name="compile_link_execute_12_modules",
                status="pass" if e2e_ok else "fail",
                detail=f"compiled={compiled_count}/12, archive_sha256={arch_sha[:12]}, output={out_val} (expected {expected_val})",
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
                metrics={"compiled": compiled_count, "archive_sha256": arch_sha, "output": out_val},
            )
        )

    return results


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="12-module DAG and layered xcconfig stress test")
    p.add_argument("--self-test", action="store_true", help="Run all self-tests")
    p.add_argument("--json", type=Path, help="Write structured JSON report to this path")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    results = run_suite()
    passed = [r for r in results if r.status == "pass"]
    failed = [r for r in results if r.status == "fail"]
    report = {
        "schema": 1,
        "suite": "multimod_12_graph",
        "passed": len(passed),
        "failed": len(failed),
        "status": "fail" if failed else "pass",
        "checks": [asdict(r) for r in results],
    }
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    for r in results:
        print(f"{r.status.upper():4s} {r.name}: {r.detail}")
    if failed:
        print(f"multimod_12_graph: {len(failed)} check(s) failed ({len(passed)} passed)", file=sys.stderr)
        return 1
    print(f"multimod_12_graph: {len(passed)} check(s) passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
