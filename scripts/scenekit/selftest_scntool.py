#!/usr/bin/env python3
"""Deterministic self-test for scripts/scenekit/scntool.py (mo-ehi8ag).

Standard library only (runs under ``python3 -I``).
"""
from __future__ import annotations

import hashlib
import os
import plistlib
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import scntool  # noqa: E402

SCNTOOL_PATH = HERE / "scntool.py"

SAMPLE_DAE = """\
<?xml version="1.0" encoding="utf-8"?>
<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
  <library_images>
    <image id="albedo-img" name="albedo">
      <init_from>textures/albedo.png</init_from>
    </image>
  </library_images>
  <library_effects>
    <effect id="mat-eff">
      <profile_COMMON>
        <newparam sid="albedo-surface">
          <surface type="2D"><init_from>albedo-img</init_from></surface>
        </newparam>
        <newparam sid="albedo-sampler">
          <sampler2D><source>albedo-surface</source></sampler2D>
        </newparam>
        <technique sid="common">
          <phong>
            <diffuse><texture texture="albedo-sampler" texcoord="UVMap"/></diffuse>
            <specular><color>0.5 0.5 0.5 1.0</color></specular>
          </phong>
        </technique>
      </profile_COMMON>
    </effect>
  </library_effects>
  <library_materials>
    <material id="mat-main" name="MainMaterial">
      <instance_effect url="#mat-eff"/>
    </material>
  </library_materials>
  <library_cameras>
    <camera id="cam-main" name="MainCamera">
      <optics>
        <technique_common>
          <perspective>
            <yfov>55.0</yfov>
            <znear>0.2</znear>
            <zfar>250.0</zfar>
          </perspective>
        </technique_common>
      </optics>
    </camera>
    <camera id="cam-ortho" name="OrthoCamera">
      <optics>
        <technique_common>
          <orthographic>
            <ymag>4.0</ymag>
            <znear>0.1</znear>
            <zfar>50.0</zfar>
          </orthographic>
        </technique_common>
      </optics>
    </camera>
  </library_cameras>
  <library_lights>
    <light id="light-sun" name="SunLight">
      <technique_common>
        <directional>
          <color>1.0 0.95 0.85</color>
        </directional>
      </technique_common>
    </light>
    <light id="light-spot" name="SpotLight">
      <technique_common>
        <spot>
          <color>0.8 0.9 1.0</color>
          <falloff_angle>32.5</falloff_angle>
        </spot>
      </technique_common>
    </light>
  </library_lights>
  <library_geometries>
    <geometry id="quad-mesh" name="Quad">
      <mesh>
        <source id="quad-pos">
          <float_array id="quad-pos-arr" count="12">
            -1 -1 0   1 -1 0   1 1 0   -1 1 0
          </float_array>
          <technique_common>
            <accessor source="#quad-pos-arr" count="4" stride="3">
              <param name="X" type="float"/>
              <param name="Y" type="float"/>
              <param name="Z" type="float"/>
            </accessor>
          </technique_common>
        </source>
        <source id="quad-norm">
          <float_array id="quad-norm-arr" count="3">0 0 1</float_array>
          <technique_common>
            <accessor source="#quad-norm-arr" count="1" stride="3">
              <param name="X" type="float"/>
              <param name="Y" type="float"/>
              <param name="Z" type="float"/>
            </accessor>
          </technique_common>
        </source>
        <source id="quad-uv">
          <float_array id="quad-uv-arr" count="8">
            0 0   1 0   1 1   0 1
          </float_array>
          <technique_common>
            <accessor source="#quad-uv-arr" count="4" stride="2">
              <param name="S" type="float"/>
              <param name="T" type="float"/>
            </accessor>
          </technique_common>
        </source>
        <vertices id="quad-verts">
          <input semantic="POSITION" source="#quad-pos"/>
        </vertices>
        <polylist material="MainMatSym" count="1">
          <input semantic="VERTEX" source="#quad-verts" offset="0"/>
          <input semantic="NORMAL" source="#quad-norm" offset="1"/>
          <input semantic="TEXCOORD" source="#quad-uv" offset="2"/>
          <vcount>4</vcount>
          <p>0 0 0  1 0 1  2 0 2  3 0 3</p>
        </polylist>
      </mesh>
    </geometry>
  </library_geometries>
  <library_visual_scenes>
    <visual_scene id="Scene" name="Scene">
      <node id="Hero" name="Hero">
        <translate>1 2 3</translate>
        <rotate>0 1 0 45</rotate>
        <scale>2 2 2</scale>
        <instance_geometry url="#quad-mesh">
          <bind_material>
            <technique_common>
              <instance_material symbol="MainMatSym" target="#mat-main"/>
            </technique_common>
          </bind_material>
        </instance_geometry>
        <node id="ChildCam" name="ChildCam">
          <instance_camera url="#cam-main"/>
        </node>
        <node id="ChildOrtho" name="ChildOrtho">
          <instance_camera url="#cam-ortho"/>
        </node>
      </node>
      <node id="KeyLight" name="KeyLight">
        <instance_light url="#light-sun"/>
      </node>
      <node id="RimLight" name="RimLight">
        <instance_light url="#light-spot"/>
      </node>
    </visual_scene>
  </library_visual_scenes>
  <scene>
    <instance_visual_scene url="#Scene"/>
  </scene>
</COLLADA>
"""


def _class_names(doc: dict) -> set[str]:
    names: set[str] = set()
    for obj in doc.get("$objects", []):
        if isinstance(obj, dict) and "$classname" in obj:
            names.add(obj["$classname"])
    return names


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(SCNTOOL_PATH), *args],
        text=True,
        capture_output=True,
        check=False,
    )


class TestScntool(unittest.TestCase):
    def test_nskeyed_archive_primitives_graph(self) -> None:
        mat = scntool.make_material("Steel", diffuse=[0.7, 0.7, 0.75, 1.0], metalness=0.9, roughness=0.2)
        box = scntool.make_box(2.0, 3.0, 4.0, chamfer_radius=0.1, name="Crate", materials=[mat])
        sphere = scntool.make_sphere(1.25, segment_count=32, name="Orb", materials=[mat])
        cam = scntool.make_camera("MainCam", fov_deg=50.0, z_near=0.1, z_far=500.0)
        light = scntool.make_light("Sun", light_type="directional", intensity=1200.0)

        root = scntool.make_node("root", children=[
            scntool.make_node("crateNode", geometry=box),
            scntool.make_node("orbNode", geometry=sphere),
            scntool.make_node("camNode", camera=cam),
            scntool.make_node("lightNode", light=light),
        ])
        scene = scntool.make_scene(root, sdk="iphoneos", target_version="26.0", source_format="scn")
        raw = scntool.archive_nskeyed(scene)
        self.assertTrue(raw.startswith(b"bplist00"), "output must be binary plist")

        doc = scntool.validate_nskeyed_archive(raw)
        classes = _class_names(doc)
        expected = {
            "SCNScene",
            "SCNNode",
            "SCNBox",
            "SCNSphere",
            "SCNMaterial",
            "SCNMaterialProperty",
            "SCNCamera",
            "SCNLight",
        }
        self.assertTrue(expected.issubset(classes), f"missing classes: {expected - classes}")

        # Verify inheritance chains for geometry primitives
        for obj in doc["$objects"]:
            if isinstance(obj, dict) and obj.get("$classname") == "SCNBox":
                self.assertEqual(obj["$classes"], ["SCNBox", "SCNGeometry", "NSObject"])
            if isinstance(obj, dict) and obj.get("$classname") == "SCNSphere":
                self.assertEqual(obj["$classes"], ["SCNSphere", "SCNGeometry", "NSObject"])

    def test_dae_to_scn_cli_conversion(self) -> None:
        with tempfile.TemporaryDirectory(prefix="inix-scntool-") as tmp:
            t = Path(tmp)
            dae = t / "hero.dae"
            out = t / "hero.scn"
            dae.write_text(SAMPLE_DAE, encoding="utf-8")

            proc = _run_cli(
                "--convert", str(dae),
                "--format", "c3d",
                "--output", str(out),
                "--sdk", "iphoneos",
                "--target-version", "26.0",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            raw = out.read_bytes()
            self.assertTrue(raw.startswith(b"bplist00"))

            doc = scntool.validate_nskeyed_archive(raw, source=str(out))
            classes = _class_names(doc)
            for cls in (
                "SCNScene",
                "SCNNode",
                "SCNGeometry",
                "SCNGeometrySource",
                "SCNGeometryElement",
                "SCNMaterial",
                "SCNMaterialProperty",
                "SCNCamera",
                "SCNLight",
            ):
                self.assertIn(cls, classes)

            # Confirm quad polylist was triangulated into 2 triangles (6 uint32 indices)
            objs = doc["$objects"]
            elems = [o for o in objs if isinstance(o, dict) and o.get("primitiveCount") is not None]
            self.assertEqual(len(elems), 1)
            self.assertEqual(elems[0]["primitiveCount"], 2)
            idx_bytes = objs[elems[0]["data"].data]
            self.assertEqual(struct.unpack("<6I", idx_bytes), (0, 1, 2, 0, 2, 3))

            # Confirm texture path reference survived in string table
            self.assertIn("textures/albedo.png", objs)

    def test_compress_flag_shrinks_large_geometry(self) -> None:
        # Build a large repetitive vertex array so zlib shrinks it substantially
        vals = [float(i % 7) for i in range(600)]
        raw_src = scntool.make_geometry_source("SCNGeometrySourceSemanticVertex", vals, 3, compress=False)
        cmp_src = scntool.make_geometry_source("SCNGeometrySourceSemanticVertex", vals, 3, compress=True)
        raw_bytes = scntool.archive_nskeyed(raw_src)
        cmp_bytes = scntool.archive_nskeyed(cmp_src)
        self.assertLess(len(cmp_bytes), len(raw_bytes))
        doc = scntool.validate_nskeyed_archive(cmp_bytes)
        self.assertEqual(doc["$objects"][1]["scnCompressed"], True)

    def test_scnassets_bundle_compilation_and_determinism(self) -> None:
        with tempfile.TemporaryDirectory(prefix="inix-scnassets-") as tmp:
            t = Path(tmp)
            src = t / "Game.scnassets"
            (src / "textures").mkdir(parents=True)
            (src / "shaders").mkdir(parents=True)
            (src / "hero.dae").write_text(SAMPLE_DAE, encoding="utf-8")
            (src / "textures" / "albedo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
            (src / "prop.usdz").write_bytes(b"PK\x03\x04fake-usdz-sidecar")
            (src / "shaders" / "fx.metal").write_text("// metal sidecar\n", encoding="utf-8")
            (src / ".DS_Store").write_bytes(b"ignored")
            (src / "._hero.dae").write_bytes(b"ignored")

            # Also include an existing .scn scene
            box_scn = scntool.archive_nskeyed(
                scntool.make_scene(scntool.make_node("root", geometry=scntool.make_box()))
            )
            (src / "box.scn").write_bytes(box_scn)

            res1 = t / "res1"
            res2 = t / "res2"
            for res_dir in (res1, res2):
                proc = _run_cli(
                    str(src),
                    "--sdk", "iphoneos",
                    "--target-version", "26.0",
                    "--resources-folder-path", str(res_dir),
                    "--compress",
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)

            out1 = res1 / "Game.scnassets"
            out2 = res2 / "Game.scnassets"

            # Verify expected outputs and ignored hidden files
            self.assertTrue((out1 / "hero.scn").is_file())
            self.assertTrue((out1 / "box.scn").is_file())
            self.assertTrue((out1 / "textures" / "albedo.png").is_file())
            self.assertTrue((out1 / "prop.usdz").is_file())
            self.assertTrue((out1 / "shaders" / "fx.metal").is_file())
            self.assertTrue((out1 / "SCNIndex.plist").is_file())
            self.assertFalse((out1 / ".DS_Store").exists())
            self.assertFalse((out1 / "._hero.dae").exists())

            index = plistlib.loads((out1 / "SCNIndex.plist").read_bytes())
            self.assertEqual(index["sdk"], "iphoneos")
            self.assertEqual(index["targetVersion"], "26.0")
            self.assertTrue(index["compressed"])
            self.assertEqual([s["path"] for s in index["scenes"]], ["box.scn", "hero.scn"])
            self.assertEqual([x["path"] for x in index["textures"]], ["textures/albedo.png"])
            self.assertEqual([x["path"] for x in index["usdSidecars"]], ["prop.usdz"])
            self.assertEqual([x["path"] for x in index["metalSidecars"]], ["shaders/fx.metal"])

            # Verify SHA-256 recorded in index matches compiled output
            for entry in index["scenes"]:
                actual = hashlib.sha256((out1 / entry["path"]).read_bytes()).hexdigest()
                self.assertEqual(entry["sha256"], actual)

            # Verify byte-level determinism across runs
            def tree_hashes(root: Path) -> dict[str, bytes]:
                result: dict[str, bytes] = {}
                for r, dirs, files in os.walk(root):
                    dirs.sort()
                    for fn in sorted(files):
                        p = Path(r) / fn
                        result[p.relative_to(root).as_posix()] = p.read_bytes()
                return result

            self.assertEqual(tree_hashes(out1), tree_hashes(out2))

    def test_malformed_inputs_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="inix-scntool-bad-") as tmp:
            t = Path(tmp)
            out = t / "out.scn"

            bad_xml = t / "bad.dae"
            bad_xml.write_text("<COLLADA><unclosed>", encoding="utf-8")
            self.assertNotEqual(_run_cli("--convert", str(bad_xml), "--format", "c3d", "--output", str(out)).returncode, 0)

            wrong_root = t / "wrong.dae"
            wrong_root.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
            self.assertNotEqual(_run_cli("--convert", str(wrong_root), "--format", "c3d", "--output", str(out)).returncode, 0)

            oob_dae = t / "oob.dae"
            oob_dae.write_text(
                """<COLLADA version="1.4.1">
                  <library_geometries><geometry id="g"><mesh>
                    <source id="p"><float_array id="pa" count="3">0 0 0</float_array>
                      <technique_common><accessor source="#pa" count="1" stride="3"/></technique_common>
                    </source>
                    <vertices id="v"><input semantic="POSITION" source="#p"/></vertices>
                    <triangles count="1"><input semantic="VERTEX" source="#v" offset="0"/><p>0 1 99</p></triangles>
                  </mesh></geometry></library_geometries>
                </COLLADA>""",
                encoding="utf-8",
            )
            self.assertNotEqual(_run_cli("--convert", str(oob_dae), "--format", "c3d", "--output", str(out)).returncode, 0)

            bad_scn = t / "bad.scn"
            bad_scn.write_bytes(b"not a plist at all")
            self.assertNotEqual(_run_cli("--convert", str(bad_scn), "--format", "c3d", "--output", str(out)).returncode, 0)

            non_archiver = t / "non_archiver.scn"
            non_archiver.write_bytes(plistlib.dumps({"hello": "world"}, fmt=plistlib.FMT_BINARY))
            self.assertNotEqual(_run_cli("--convert", str(non_archiver), "--format", "c3d", "--output", str(out)).returncode, 0)

            valid_dae = t / "ok.dae"
            valid_dae.write_text(SAMPLE_DAE, encoding="utf-8")
            self.assertNotEqual(_run_cli("--convert", str(valid_dae), "--format", "bogus", "--output", str(out)).returncode, 0)
            self.assertNotEqual(_run_cli("--convert", str(t / "missing.dae"), "--format", "c3d", "--output", str(out)).returncode, 0)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestScntool)
    runner = unittest.TextTestRunner(verbosity=2)
    res = runner.run(suite)
    raise SystemExit(0 if res.wasSuccessful() else 1)
