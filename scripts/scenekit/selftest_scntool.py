#!/usr/bin/env python3
"""Deterministic self-test for scripts/scenekit/scntool.py (mo-ehi8ag).

Standard library only (runs under ``python3 -I``).
"""
from __future__ import annotations

import hashlib
import os
import plistlib
import stat
import struct
import subprocess
import sys
import tempfile
import time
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


def _bplist_encode_graph(objects: list[object], top_ref: int) -> bytes:
    """Encode a list of plist objects into a genuine bplist00 allowing shared refs.

    Compound entries use ``("array", [ref, ...])`` or ``("dict", [(k_ref, v_ref), ...])``.
    """
    num_objects = len(objects)
    ref_size = 1 if num_objects < 256 else (2 if num_objects < 65536 else 4)
    ref_fmt = {1: ">B", 2: ">H", 4: ">I"}[ref_size]

    def _enc_int_header(tag_high: int, n: int) -> bytes:
        if n < 15:
            return bytes([(tag_high << 4) | n])
        if n < 256:
            return bytes([(tag_high << 4) | 0x0F, 0x10, n])
        if n < 65536:
            return bytes([(tag_high << 4) | 0x0F, 0x11]) + struct.pack(">H", n)
        return bytes([(tag_high << 4) | 0x0F, 0x12]) + struct.pack(">I", n)

    chunks: list[bytes] = [b"bplist00"]
    offsets: list[int] = []
    pos = 8
    for obj in objects:
        offsets.append(pos)
        if isinstance(obj, tuple) and obj[0] == "array":
            refs = obj[1]
            blob = _enc_int_header(0x0A, len(refs)) + b"".join(struct.pack(ref_fmt, r) for r in refs)
        elif isinstance(obj, tuple) and obj[0] == "dict":
            pairs = obj[1]
            blob = (
                _enc_int_header(0x0D, len(pairs))
                + b"".join(struct.pack(ref_fmt, k) for k, _ in pairs)
                + b"".join(struct.pack(ref_fmt, v) for _, v in pairs)
            )
        elif isinstance(obj, plistlib.UID):
            u = obj.data
            if u < 256:
                blob = bytes([0x80, u])
            elif u < 65536:
                blob = bytes([0x81]) + struct.pack(">H", u)
            else:
                blob = bytes([0x83]) + struct.pack(">I", u)
        elif isinstance(obj, str):
            raw_s = obj.encode("ascii")
            blob = _enc_int_header(0x05, len(raw_s)) + raw_s
        elif isinstance(obj, int):
            if 0 <= obj < 256:
                blob = bytes([0x10, obj])
            elif 0 <= obj < 65536:
                blob = bytes([0x11]) + struct.pack(">H", obj)
            elif 0 <= obj < (1 << 32):
                blob = bytes([0x12]) + struct.pack(">I", obj)
            else:
                blob = bytes([0x13]) + struct.pack(">Q", obj)
        else:
            raise TypeError(f"unsupported bplist test object: {type(obj).__name__}")
        chunks.append(blob)
        pos += len(blob)

    offset_table_offset = pos
    off_size = 1 if pos < 256 else (2 if pos < 65536 else 4)
    off_fmt = {1: ">B", 2: ">H", 4: ">I"}[off_size]
    chunks.append(b"".join(struct.pack(off_fmt, o) for o in offsets))
    chunks.append(struct.pack(">6xBBQQQ", off_size, ref_size, num_objects, top_ref, offset_table_offset))
    return b"".join(chunks)


def _class_names(doc: dict) -> set[str]:
    names: set[str] = set()
    for obj in doc.get("$objects", []):
        if isinstance(obj, dict) and "$classname" in obj:
            names.add(obj["$classname"])
    return names


def _resolve_str(objs: list, val: object) -> object:
    if isinstance(val, plistlib.UID):
        return objs[val.data]
    return val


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

        for obj in doc["$objects"]:
            if isinstance(obj, dict) and obj.get("$classname") == "SCNBox":
                self.assertEqual(obj["$classes"], ["SCNBox", "SCNGeometry", "NSObject"])
            if isinstance(obj, dict) and obj.get("$classname") == "SCNSphere":
                self.assertEqual(obj["$classes"], ["SCNSphere", "SCNGeometry", "NSObject"])

    def test_dae_to_scn_values_matrix_cameras_and_sources(self) -> None:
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
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o644)
            raw = out.read_bytes()
            self.assertTrue(raw.startswith(b"bplist00"))

            doc = scntool.validate_nskeyed_archive(raw, source=str(out))
            objs = doc["$objects"]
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

            # Confirm camera yfov=55.0 and ortho ymag=4.0 were actually parsed (not falsy Element)
            cams = {
                _resolve_str(objs, o["name"]): o
                for o in objs
                if isinstance(o, dict) and "fieldOfView" in o and "orthographicScale" in o
            }
            self.assertAlmostEqual(cams["MainCamera"]["fieldOfView"], 55.0)
            self.assertFalse(cams["MainCamera"]["usesOrthographicProjection"])
            self.assertAlmostEqual(cams["OrthoCamera"]["orthographicScale"], 4.0)
            self.assertTrue(cams["OrthoCamera"]["usesOrthographicProjection"])

            # Confirm Hero node SCNMatrix4 translation lands in column-major m41/m42/m43 (indices 12, 13, 14)
            hero = next(o for o in objs if isinstance(o, dict) and _resolve_str(objs, o.get("name")) == "Hero")
            mat = struct.unpack("<16f", _resolve_str(objs, hero["transform"]))
            self.assertAlmostEqual(mat[12], 1.0, places=5)
            self.assertAlmostEqual(mat[13], 2.0, places=5)
            self.assertAlmostEqual(mat[14], 3.0, places=5)
            self.assertAlmostEqual(mat[3], 0.0, places=5)
            self.assertAlmostEqual(mat[7], 0.0, places=5)
            self.assertAlmostEqual(mat[11], 0.0, places=5)

            # Confirm quad polylist was triangulated into 2 triangles (6 uint32 indices)
            elems = [o for o in objs if isinstance(o, dict) and o.get("primitiveCount") is not None]
            self.assertEqual(len(elems), 1)
            self.assertEqual(elems[0]["primitiveCount"], 2)
            idx_bytes = _resolve_str(objs, elems[0]["data"])
            self.assertEqual(struct.unpack("<6I", idx_bytes), (0, 1, 2, 0, 2, 3))

            # Confirm vertex, normal, and texcoord counts all match (4 each)
            srcs = {
                _resolve_str(objs, o["semantic"]): o["vectorCount"]
                for o in objs
                if isinstance(o, dict) and "semantic" in o
            }
            self.assertEqual(srcs["SCNGeometrySourceSemanticVertex"], 4)
            self.assertEqual(srcs["SCNGeometrySourceSemanticNormal"], 4)
            self.assertEqual(srcs["SCNGeometrySourceSemanticTexcoord"], 4)

            self.assertIn("textures/albedo.png", objs)

    def test_polygons_tristrips_and_multiple_instance_geometry(self) -> None:
        dae_text = """\
<?xml version="1.0" encoding="utf-8"?>
<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
  <library_geometries>
    <geometry id="poly-g" name="PolyG">
      <mesh>
        <source id="p1">
          <float_array id="p1a" count="12">0 0 0  1 0 0  1 1 0  0 1 0</float_array>
          <technique_common><accessor source="#p1a" count="4" stride="3"/></technique_common>
        </source>
        <vertices id="v1"><input semantic="POSITION" source="#p1"/></vertices>
        <polygons count="2">
          <input semantic="VERTEX" source="#v1" offset="0"/>
          <p>0 1 2</p>
          <p>0 2 3</p>
        </polygons>
      </mesh>
    </geometry>
    <geometry id="strip-g" name="StripG">
      <mesh>
        <source id="p2">
          <float_array id="p2a" count="12">0 0 0  1 0 0  0 1 0  1 1 0</float_array>
          <technique_common><accessor source="#p2a" count="4" stride="3"/></technique_common>
        </source>
        <vertices id="v2"><input semantic="POSITION" source="#p2"/></vertices>
        <tristrips count="1">
          <input semantic="VERTEX" source="#v2" offset="0"/>
          <p>0 1 2 3</p>
        </tristrips>
      </mesh>
    </geometry>
  </library_geometries>
  <library_visual_scenes>
    <visual_scene id="S">
      <node id="Multi" name="Multi">
        <instance_geometry url="#poly-g"/>
        <instance_geometry url="#strip-g"/>
      </node>
    </visual_scene>
  </library_visual_scenes>
  <scene><instance_visual_scene url="#S"/></scene>
</COLLADA>
"""
        raw = scntool.compile_dae(dae_text.encode("utf-8"))
        doc = scntool.validate_nskeyed_archive(raw)
        objs = doc["$objects"]
        geom_names = {
            _resolve_str(objs, o["name"])
            for o in objs
            if isinstance(o, dict) and "sources" in o and "elements" in o
        }
        self.assertEqual(geom_names, {"PolyG", "StripG"})
        elems = [o for o in objs if isinstance(o, dict) and o.get("primitiveCount") is not None]
        self.assertEqual(sorted(e["primitiveCount"] for e in elems), [2, 2])

    def test_compress_flag_and_scn_blob_integrity(self) -> None:
        vals = [float(i % 7) for i in range(600)]
        raw_src = scntool.make_geometry_source("SCNGeometrySourceSemanticVertex", vals, 3, compress=False)
        cmp_src = scntool.make_geometry_source("SCNGeometrySourceSemanticVertex", vals, 3, compress=True)
        raw_bytes = scntool.archive_nskeyed(raw_src)
        cmp_bytes = scntool.archive_nskeyed(cmp_src)
        self.assertLess(len(cmp_bytes), len(raw_bytes))

        # Re-serialising an existing .scn with --compress must NOT corrupt embedded binary blobs (e.g. PNG)
        fake_png = b"\x89PNG\r\n\x1a\n" + b"\xAB" * 200
        mat = scntool.make_material("Tex")
        mat.fields["diffuse"] = scntool.make_material_property("diffuse", fake_png)
        scene = scntool.make_scene(scntool.make_node("root", geometry=scntool.make_box(materials=[mat])))
        scn_in = scntool.archive_nskeyed(scene)
        scn_out = scntool.compile_scn_file(scn_in, compress=True)
        doc_out = scntool.validate_nskeyed_archive(scn_out)
        self.assertIn(fake_png, doc_out["$objects"])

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
            (src / ".env").write_text("SECRET=1\n", encoding="utf-8")
            (src / "._hero.dae").write_bytes(b"ignored")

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

            self.assertTrue((out1 / "hero.scn").is_file())
            self.assertTrue((out1 / "box.scn").is_file())
            self.assertTrue((out1 / "textures" / "albedo.png").is_file())
            self.assertTrue((out1 / "prop.usdz").is_file())
            self.assertTrue((out1 / "shaders" / "fx.metal").is_file())
            self.assertTrue((out1 / "SCNIndex.plist").is_file())
            self.assertFalse((out1 / ".DS_Store").exists())
            self.assertFalse((out1 / ".env").exists())
            self.assertFalse((out1 / "._hero.dae").exists())

            index = plistlib.loads((out1 / "SCNIndex.plist").read_bytes())
            self.assertEqual(index["sdk"], "iphoneos")
            self.assertEqual(index["targetVersion"], "26.0")
            self.assertTrue(index["compressed"])
            self.assertEqual([s["path"] for s in index["scenes"]], ["box.scn", "hero.scn"])
            self.assertEqual([x["path"] for x in index["textures"]], ["textures/albedo.png"])
            self.assertEqual([x["path"] for x in index["usdSidecars"]], ["prop.usdz"])
            self.assertEqual([x["path"] for x in index["metalSidecars"]], ["shaders/fx.metal"])

            for entry in index["scenes"]:
                actual = hashlib.sha256((out1 / entry["path"]).read_bytes()).hexdigest()
                self.assertEqual(entry["sha256"], actual)

            def tree_hashes(root: Path) -> dict[str, bytes]:
                result: dict[str, bytes] = {}
                for r, dirs, files in os.walk(root):
                    dirs.sort()
                    for fn in sorted(files):
                        p = Path(r) / fn
                        result[p.relative_to(root).as_posix()] = p.read_bytes()
                return result

            self.assertEqual(tree_hashes(out1), tree_hashes(out2))

    def test_security_symlinks_fifo_collisions_and_same_dir(self) -> None:
        with tempfile.TemporaryDirectory(prefix="inix-scntool-sec-") as tmp:
            t = Path(tmp)
            outside = t / "outside.png"
            outside.write_bytes(b"SECRET")

            # Symlink file inside .scnassets must fail
            cat_sym = t / "sym.scnassets"
            cat_sym.mkdir()
            os.symlink(outside, cat_sym / "escape.png")
            out_sym = t / "out_sym.scnassets"
            self.assertNotEqual(_run_cli(str(cat_sym), "--output", str(out_sym)).returncode, 0)

            # Symlink directory inside .scnassets must fail
            outside_dir = t / "outside_dir"
            outside_dir.mkdir()
            cat_dsym = t / "dsym.scnassets"
            cat_dsym.mkdir()
            os.symlink(outside_dir, cat_dsym / "sub")
            self.assertNotEqual(_run_cli(str(cat_dsym), "--output", str(t / "out_dsym.scnassets")).returncode, 0)

            # FIFO inside .scnassets must fail
            if hasattr(os, "mkfifo"):
                cat_fifo = t / "fifo.scnassets"
                cat_fifo.mkdir()
                os.mkfifo(cat_fifo / "pipe.png")
                self.assertNotEqual(_run_cli(str(cat_fifo), "--output", str(t / "out_fifo.scnassets")).returncode, 0)

            # Output symlink target must fail without modifying outside file
            valid_dae = t / "ok.dae"
            valid_dae.write_text(SAMPLE_DAE, encoding="utf-8")
            out_link = t / "link.scn"
            os.symlink(outside, out_link)
            self.assertNotEqual(_run_cli("--convert", str(valid_dae), "--output", str(out_link)).returncode, 0)
            self.assertEqual(outside.read_bytes(), b"SECRET")

            # Collision hero.dae + hero.scn must fail
            cat_col = t / "col.scnassets"
            cat_col.mkdir()
            (cat_col / "hero.dae").write_text(SAMPLE_DAE, encoding="utf-8")
            (cat_col / "hero.scn").write_bytes(
                scntool.archive_nskeyed(scntool.make_scene(scntool.make_node("root")))
            )
            self.assertNotEqual(_run_cli(str(cat_col), "--output", str(t / "out_col.scnassets")).returncode, 0)

            # Reserved SCNIndex.plist in input must fail
            cat_res = t / "res.scnassets"
            cat_res.mkdir()
            (cat_res / "SCNIndex.plist").write_bytes(b"fake")
            self.assertNotEqual(_run_cli(str(cat_res), "--output", str(t / "out_res.scnassets")).returncode, 0)

            # input_dir == output_dir and output_dir inside input_dir must fail
            self.assertNotEqual(_run_cli(str(cat_res), "--output", str(cat_res)).returncode, 0)
            self.assertNotEqual(_run_cli(str(cat_res), "--output", str(cat_res / "nested_out")).returncode, 0)

            # --resources-folder-path with empty / escaping input basename must fail
            self.assertNotEqual(
                _run_cli("/", "--resources-folder-path", str(t / "res_root")).returncode, 0
            )
            self.assertNotEqual(
                _run_cli(str(cat_res / ".."), "--resources-folder-path", str(t / "res_root")).returncode, 0
            )

            # Output files inside compiled .scnassets must have 0644 mode
            cat_mode = t / "mode.scnassets"
            cat_mode.mkdir()
            (cat_mode / "hero.dae").write_text(SAMPLE_DAE, encoding="utf-8")
            out_mode = t / "out_mode.scnassets"
            proc_mode = _run_cli(str(cat_mode), "--output", str(out_mode))
            self.assertEqual(proc_mode.returncode, 0, proc_mode.stderr)
            self.assertEqual(stat.S_IMODE((out_mode / "hero.scn").stat().st_mode), 0o644)
            self.assertEqual(stat.S_IMODE((out_mode / "SCNIndex.plist").stat().st_mode), 0o644)

            # Unreadable subdirectory inside .scnassets must fail (when not root)
            if hasattr(os, "geteuid") and os.geteuid() != 0:
                cat_unr = t / "unr.scnassets"
                sub_unr = cat_unr / "locked"
                sub_unr.mkdir(parents=True)
                (sub_unr / "a.png").write_bytes(b"png")
                os.chmod(sub_unr, 0o000)
                try:
                    proc_unr = _run_cli(str(cat_unr), "--output", str(t / "out_unr.scnassets"))
                    self.assertNotEqual(proc_unr.returncode, 0)
                finally:
                    os.chmod(sub_unr, 0o755)

    def test_malformed_inputs_and_archive_validator_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="inix-scntool-bad-") as tmp:
            t = Path(tmp)
            out = t / "out.scn"

            bad_xml = t / "bad.dae"
            bad_xml.write_text("<COLLADA><unclosed>", encoding="utf-8")
            self.assertNotEqual(_run_cli("--convert", str(bad_xml), "--format", "c3d", "--output", str(out)).returncode, 0)

            wrong_root = t / "wrong.dae"
            wrong_root.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
            self.assertNotEqual(_run_cli("--convert", str(wrong_root), "--format", "c3d", "--output", str(out)).returncode, 0)

            # Unresolved geometry URL must fail
            unres = t / "unres.dae"
            unres.write_text(
                """<COLLADA version="1.4.1">
                  <library_visual_scenes><visual_scene id="S">
                    <node id="n"><instance_geometry url="#missing"/></node>
                  </visual_scene></library_visual_scenes>
                  <scene><instance_visual_scene url="#S"/></scene>
                </COLLADA>""",
                encoding="utf-8",
            )
            self.assertNotEqual(_run_cli("--convert", str(unres), "--format", "c3d", "--output", str(out)).returncode, 0)

            # Malformed int attribute should return clean exit 1 (no traceback)
            bad_attr = t / "bad_attr.dae"
            bad_attr.write_text(
                """<COLLADA version="1.4.1">
                  <library_geometries><geometry id="g"><mesh>
                    <source id="p"><float_array id="pa" count="abc">0 0 0</float_array></source>
                  </mesh></geometry></library_geometries>
                </COLLADA>""",
                encoding="utf-8",
            )
            proc = _run_cli("--convert", str(bad_attr), "--format", "c3d", "--output", str(out))
            self.assertEqual(proc.returncode, 1)
            self.assertNotIn("Traceback", proc.stderr)

            # Out-of-bounds index must fail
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

            # Invalid .scn archives: non-plist, non-archiver, out-of-range UID, cyclic UID, non-SCNScene root
            bad_scn = t / "bad.scn"
            bad_scn.write_bytes(b"not a plist at all")
            self.assertNotEqual(_run_cli("--convert", str(bad_scn), "--format", "c3d", "--output", str(out)).returncode, 0)

            non_archiver = t / "non_archiver.scn"
            non_archiver.write_bytes(plistlib.dumps({"hello": "world"}, fmt=plistlib.FMT_BINARY))
            self.assertNotEqual(_run_cli("--convert", str(non_archiver), "--format", "c3d", "--output", str(out)).returncode, 0)

            bad_uid = plistlib.dumps({
                "$version": 100000,
                "$archiver": "NSKeyedArchiver",
                "$top": {"root": plistlib.UID(99)},
                "$objects": ["$null"],
            }, fmt=plistlib.FMT_BINARY)
            with self.assertRaises(scntool.ScnError):
                scntool.validate_nskeyed_archive(bad_uid)

            cycle_scn = plistlib.dumps({
                "$version": 100000,
                "$archiver": "NSKeyedArchiver",
                "$top": {"root": plistlib.UID(1)},
                "$objects": [
                    "$null",
                    {"$class": plistlib.UID(2), "self": plistlib.UID(1)},
                    {"$classname": "SCNScene", "$classes": ["SCNScene", "NSObject"]},
                ],
            }, fmt=plistlib.FMT_BINARY)
            with self.assertRaises(scntool.ScnError):
                scntool.validate_nskeyed_archive(cycle_scn)

            non_scene_scn = scntool.archive_nskeyed(scntool.make_node("notAScene"))
            with self.assertRaises(scntool.ScnError):
                scntool.validate_nskeyed_archive(non_scene_scn)

            valid_dae = t / "ok.dae"
            valid_dae.write_text(SAMPLE_DAE, encoding="utf-8")
            self.assertNotEqual(_run_cli("--convert", str(valid_dae), "--format", "bogus", "--output", str(out)).returncode, 0)
            self.assertNotEqual(_run_cli("--convert", str(t / "missing.dae"), "--format", "c3d", "--output", str(out)).returncode, 0)

    def test_validator_linear_time_dag_and_wide_children(self) -> None:
        # Build a REAL binary plist with a 40-level shared-array DAG (no plistlib.loads stub).
        # Object indices: 0=leaf UID(0), 1..40=shared arrays [prev, prev]
        dag_objs: list[object] = [plistlib.UID(0)]
        for lvl in range(1, 41):
            dag_objs.append(("array", [lvl - 1, lvl - 1]))
        dag_root = 40

        def _add(val: object) -> int:
            dag_objs.append(val)
            return len(dag_objs) - 1

        k_ver = _add("$version")
        v_ver = _add(100000)
        k_arch = _add("$archiver")
        v_arch = _add("NSKeyedArchiver")
        k_top = _add("$top")
        k_root = _add("root")
        v_root_uid = _add(plistlib.UID(1))
        d_top = _add(("dict", [(k_root, v_root_uid)]))
        k_objs = _add("$objects")
        s_null = _add("$null")
        k_class = _add("$class")
        v_cls_uid = _add(plistlib.UID(2))
        k_dag = _add("dag")
        d_scene = _add(("dict", [(k_class, v_cls_uid), (k_dag, dag_root)]))
        k_classname = _add("$classname")
        s_scnscene = _add("SCNScene")
        k_classes = _add("$classes")
        s_nsobject = _add("NSObject")
        a_classes = _add(("array", [s_scnscene, s_nsobject]))
        d_cls = _add(("dict", [(k_classname, s_scnscene), (k_classes, a_classes)]))
        a_objs = _add(("array", [s_null, d_scene, d_cls]))
        d_root = _add(("dict", [(k_ver, v_ver), (k_arch, v_arch), (k_top, d_top), (k_objs, a_objs)]))

        dag_bplist = _bplist_encode_graph(dag_objs, d_root)
        self.assertTrue(dag_bplist.startswith(b"bplist00"))
        t0 = time.monotonic()
        scntool.validate_nskeyed_archive(dag_bplist, source="dag.scn")
        elapsed_dag = time.monotonic() - t0
        self.assertLess(elapsed_dag, 0.5, f"real bplist DAG validation took too long: {elapsed_dag:.2f}s")

        # Shared nested array as $archiver must fail immediately without hanging in repr()
        bad_arch_objs = list(dag_objs)
        bad_arch_objs[d_root] = ("dict", [(k_ver, v_ver), (k_arch, dag_root), (k_top, d_top), (k_objs, a_objs)])
        bad_arch_bplist = _bplist_encode_graph(bad_arch_objs, d_root)
        t_err = time.monotonic()
        with self.assertRaises(scntool.ScnError) as ctx_arch:
            scntool.validate_nskeyed_archive(bad_arch_bplist, source="bad-arch.scn")
        self.assertLess(time.monotonic() - t_err, 0.5, "error formatting hung on shared nested array")
        self.assertIn("<list>", str(ctx_arch.exception))

        # Shared nested array as $version and $classname must also fail safely without repr()
        bad_ver_objs = list(dag_objs)
        bad_ver_objs[d_root] = ("dict", [(k_ver, dag_root), (k_arch, v_arch), (k_top, d_top), (k_objs, a_objs)])
        with self.assertRaises(scntool.ScnError) as ctx_ver:
            scntool.validate_nskeyed_archive(_bplist_encode_graph(bad_ver_objs, d_root), source="bad-ver.scn")
        self.assertIn("<list>", str(ctx_ver.exception))

        bad_cls_objs = list(dag_objs)
        s_notscene = len(bad_cls_objs)
        bad_cls_objs.append("NotScene")
        a_notscene_classes = len(bad_cls_objs)
        bad_cls_objs.append(("array", [s_notscene, s_nsobject]))
        bad_cls_objs[d_cls] = ("dict", [(k_classname, dag_root), (k_classes, a_notscene_classes)])
        with self.assertRaises(scntool.ScnError) as ctx_cls:
            scntool.validate_nskeyed_archive(_bplist_encode_graph(bad_cls_objs, d_root), source="bad-cls.scn")
        self.assertIn("<list>", str(ctx_cls.exception))

        # Large (~1.2 MB) archive where many $objects entries share the same container DAG
        big_objs: list[object] = [plistlib.UID(0)]
        for lvl in range(1, 25):
            big_objs.append(("array", [lvl - 1, lvl - 1]))
        shared_dag_ref = 24

        def _badd(val: object) -> int:
            big_objs.append(val)
            return len(big_objs) - 1

        # Create a 5,000-entry shared payload list referenced by many objects to hit ~1.2 MB
        bk_ver = _badd("$version")
        bv_ver = _badd(100000)
        bk_arch = _badd("$archiver")
        bv_arch = _badd("NSKeyedArchiver")
        bk_top = _badd("$top")
        bk_root = _badd("root")
        bv_root_uid = _badd(plistlib.UID(1))
        bd_top = _badd(("dict", [(bk_root, bv_root_uid)]))
        bk_objs = _badd("$objects")
        bs_null = _badd("$null")
        bk_class = _badd("$class")
        bv_cls_uid = _badd(plistlib.UID(2))
        bk_dag = _badd("dag")
        bk_pad = _badd("pad")
        bs_pad = _badd("x" * 16)
        bs_big_blob = _badd("b" * 600000)
        bd_scene = _badd(("dict", [(bk_class, bv_cls_uid), (bk_dag, shared_dag_ref)]))
        bk_classname = _badd("$classname")
        bs_scnscene = _badd("SCNScene")
        bk_classes = _badd("$classes")
        bs_nsobject = _badd("NSObject")
        ba_classes = _badd(("array", [bs_scnscene, bs_nsobject]))
        bd_cls = _badd(("dict", [(bk_classname, bs_scnscene), (bk_classes, ba_classes)]))
        shared_holder_refs = [_badd(("dict", [(bk_dag, shared_dag_ref), (bk_pad, bs_pad)])) for _ in range(40000)]
        ba_objs = _badd(("array", [bs_null, bd_scene, bd_cls, bs_big_blob, *shared_holder_refs]))
        bd_root = _badd(("dict", [(bk_ver, bv_ver), (bk_arch, bv_arch), (bk_top, bd_top), (bk_objs, ba_objs)]))
        big_bplist = _bplist_encode_graph(big_objs, bd_root)
        self.assertGreater(len(big_bplist), 1200000)
        t_big = time.monotonic()
        scntool.validate_nskeyed_archive(big_bplist, source="big-shared.scn")
        elapsed_big = time.monotonic() - t_big
        self.assertLess(elapsed_big, 0.5, f"large shared-container validation took too long: {elapsed_big:.2f}s")

        # Wide 16,000-child SCNScene archive
        n_children = 16000
        # objs: 0=$null, 1=scene, 2=scene_cls, 3=node_cls, 4..4+n-1=child nodes
        objs: list[object] = [
            "$null",
            {"$class": plistlib.UID(2), "children": [plistlib.UID(4 + i) for i in range(n_children)]},
            {"$classname": "SCNScene", "$classes": ["SCNScene", "NSObject"]},
            {"$classname": "SCNNode", "$classes": ["SCNNode", "NSObject"]},
        ]
        objs.extend({"$class": plistlib.UID(3)} for _ in range(n_children))
        wide_bytes = plistlib.dumps({
            "$version": 100000,
            "$archiver": "NSKeyedArchiver",
            "$top": {"root": plistlib.UID(1)},
            "$objects": objs,
        }, fmt=plistlib.FMT_BINARY)
        t1 = time.monotonic()
        scntool.validate_nskeyed_archive(wide_bytes, source="wide.scn")
        elapsed_wide = time.monotonic() - t1
        self.assertLess(elapsed_wide, 5.0, f"wide validation took too long: {elapsed_wide:.2f}s")

    def test_validator_rejects_malformed_classes_and_non_string_keys(self) -> None:
        base_cls_int = {
            "$version": 100000,
            "$archiver": "NSKeyedArchiver",
            "$top": {"root": plistlib.UID(1)},
            "$objects": [
                "$null",
                {"$class": plistlib.UID(2)},
                {"$classname": "NotScene", "$classes": 123},
            ],
        }
        with self.assertRaises(scntool.ScnError):
            scntool.validate_nskeyed_archive(plistlib.dumps(base_cls_int, fmt=plistlib.FMT_BINARY))

        base_cls_str = {
            "$version": 100000,
            "$archiver": "NSKeyedArchiver",
            "$top": {"root": plistlib.UID(1)},
            "$objects": [
                "$null",
                {"$class": plistlib.UID(2)},
                {"$classname": "NotScene", "$classes": "notSCNSceneX"},
            ],
        }
        with self.assertRaises(scntool.ScnError):
            scntool.validate_nskeyed_archive(plistlib.dumps(base_cls_str, fmt=plistlib.FMT_BINARY))

        base_cls_mixed = {
            "$version": 100000,
            "$archiver": "NSKeyedArchiver",
            "$top": {"root": plistlib.UID(1)},
            "$objects": [
                "$null",
                {"$class": plistlib.UID(2)},
                {"$classname": "NotScene", "$classes": ["SCNScene", 42]},
            ],
        }
        with self.assertRaises(scntool.ScnError):
            scntool.validate_nskeyed_archive(plistlib.dumps(base_cls_mixed, fmt=plistlib.FMT_BINARY))

        int_key_doc = {
            "$version": 100000,
            "$archiver": "NSKeyedArchiver",
            "$top": {"root": plistlib.UID(1)},
            "$objects": [
                "$null",
                {"$class": plistlib.UID(2), 7: "bad"},
                {"$classname": "SCNScene", "$classes": ["SCNScene", "NSObject"]},
            ],
        }
        orig_loads = scntool.plistlib.loads
        try:
            scntool.plistlib.loads = lambda _data: int_key_doc  # type: ignore[assignment]
            with self.assertRaises(scntool.ScnError):
                scntool.validate_nskeyed_archive(b"bplist00-intkey-stub")
        finally:
            scntool.plistlib.loads = orig_loads  # type: ignore[assignment]

    def test_geometry_trifans_holes_vertices_inputs_and_material_alignment(self) -> None:
        # <trifans> must raise ScnError
        trifans_dae = """<COLLADA version="1.4.1">
          <library_geometries><geometry id="tf"><mesh>
            <source id="p"><float_array id="pa" count="9">0 0 0 1 0 0 0 1 0</float_array>
              <technique_common><accessor source="#pa" count="3" stride="3"/></technique_common>
            </source>
            <vertices id="v"><input semantic="POSITION" source="#p"/></vertices>
            <trifans count="1"><input semantic="VERTEX" source="#v" offset="0"/><p>0 1 2</p></trifans>
          </mesh></geometry></library_geometries>
        </COLLADA>"""
        with self.assertRaises(scntool.ScnError):
            scntool.compile_dae(trifans_dae.encode("utf-8"))

        # <lines> and <linestrips> must also raise ScnError
        for tag in ("lines", "linestrips"):
            line_dae = f"""<COLLADA version="1.4.1">
              <library_geometries><geometry id="ln"><mesh>
                <source id="p"><float_array id="pa" count="6">0 0 0 1 0 0</float_array>
                  <technique_common><accessor source="#pa" count="2" stride="3"/></technique_common>
                </source>
                <vertices id="v"><input semantic="POSITION" source="#p"/></vertices>
                <{tag} count="1"><input semantic="VERTEX" source="#v" offset="0"/><p>0 1</p></{tag}>
              </mesh></geometry></library_geometries>
            </COLLADA>"""
            with self.assertRaises(scntool.ScnError):
                scntool.compile_dae(line_dae.encode("utf-8"))

        # <polygons> with <ph> (holes) must raise ScnError
        ph_dae = """<COLLADA version="1.4.1">
          <library_geometries><geometry id="phg"><mesh>
            <source id="p"><float_array id="pa" count="12">0 0 0 1 0 0 1 1 0 0 1 0</float_array>
              <technique_common><accessor source="#pa" count="4" stride="3"/></technique_common>
            </source>
            <vertices id="v"><input semantic="POSITION" source="#p"/></vertices>
            <polygons count="1"><input semantic="VERTEX" source="#v" offset="0"/>
              <ph><p>0 1 2 3</p><h>0 1 2</h></ph>
            </polygons>
          </mesh></geometry></library_geometries>
        </COLLADA>"""
        with self.assertRaises(scntool.ScnError):
            scntool.compile_dae(ph_dae.encode("utf-8"))

        # NORMAL and TEXCOORD declared inside <vertices> + 1:1 material alignment with unbound first primitive
        verts_and_align_dae = """<COLLADA version="1.4.1">
          <library_materials>
            <material id="mat-b" name="MatB"/>
          </library_materials>
          <library_geometries><geometry id="g" name="G"><mesh>
            <source id="p">
              <float_array id="pa" count="9">0 0 0  1 0 0  0 1 0</float_array>
              <technique_common><accessor source="#pa" count="3" stride="3"/></technique_common>
            </source>
            <source id="n">
              <float_array id="na" count="9">0 0 1  0 0 1  0 0 1</float_array>
              <technique_common><accessor source="#na" count="3" stride="3"/></technique_common>
            </source>
            <source id="uv">
              <float_array id="uva" count="6">0 0  1 0  0 1</float_array>
              <technique_common><accessor source="#uva" count="3" stride="2"/></technique_common>
            </source>
            <vertices id="v">
              <input semantic="POSITION" source="#p"/>
              <input semantic="NORMAL" source="#n"/>
              <input semantic="TEXCOORD" source="#uv"/>
            </vertices>
            <triangles count="1">
              <input semantic="VERTEX" source="#v" offset="0"/>
              <p>0 1 2</p>
            </triangles>
            <triangles material="SymB" count="1">
              <input semantic="VERTEX" source="#v" offset="0"/>
              <p>0 1 2</p>
            </triangles>
          </mesh></geometry></library_geometries>
          <library_visual_scenes><visual_scene id="S">
            <node id="N"><instance_geometry url="#g">
              <bind_material><technique_common>
                <instance_material symbol="SymB" target="#mat-b"/>
              </technique_common></bind_material>
            </instance_geometry></node>
          </visual_scene></library_visual_scenes>
          <scene><instance_visual_scene url="#S"/></scene>
        </COLLADA>"""
        raw = scntool.compile_dae(verts_and_align_dae.encode("utf-8"))
        doc = scntool.validate_nskeyed_archive(raw)
        objs = doc["$objects"]
        srcs = {
            _resolve_str(objs, o["semantic"]): o["vectorCount"]
            for o in objs
            if isinstance(o, dict) and "semantic" in o
        }
        self.assertEqual(srcs["SCNGeometrySourceSemanticVertex"], 6)
        self.assertEqual(srcs["SCNGeometrySourceSemanticNormal"], 6)
        self.assertEqual(srcs["SCNGeometrySourceSemanticTexcoord"], 6)

        geom = next(o for o in objs if isinstance(o, dict) and "sources" in o and "elements" in o)
        elem_uids = _resolve_str(objs, geom["elements"])["NS.objects"]
        mat_uids = _resolve_str(objs, geom["materials"])["NS.objects"]
        self.assertEqual(len(elem_uids), 2)
        self.assertEqual(len(mat_uids), 2)
        mat0 = _resolve_str(objs, mat_uids[0])
        mat1 = _resolve_str(objs, mat_uids[1])
        self.assertEqual(_resolve_str(objs, mat0["name"]), "default")
        self.assertEqual(_resolve_str(objs, mat1["name"]), "MatB")

    def test_primitive_inputs_override_vertices_and_shared_default_material(self) -> None:
        # Primitive's own NORMAL and TEXCOORD must take precedence over <vertices>
        # even when <input semantic="VERTEX" ...> is listed first.
        override_dae = """<COLLADA version="1.4.1">
          <library_materials>
            <material id="mat-b" name="MatB"/>
          </library_materials>
          <library_geometries><geometry id="g" name="G"><mesh>
            <source id="p">
              <float_array id="pa" count="9">0 0 0  1 0 0  0 1 0</float_array>
              <technique_common><accessor source="#pa" count="3" stride="3"/></technique_common>
            </source>
            <source id="vn">
              <float_array id="vna" count="9">0 0 1  0 0 1  0 0 1</float_array>
              <technique_common><accessor source="#vna" count="3" stride="3"/></technique_common>
            </source>
            <source id="vuv">
              <float_array id="vuva" count="6">0 0  0 0  0 0</float_array>
              <technique_common><accessor source="#vuva" count="3" stride="2"/></technique_common>
            </source>
            <source id="pn">
              <float_array id="pna" count="9">1 0 0  1 0 0  1 0 0</float_array>
              <technique_common><accessor source="#pna" count="3" stride="3"/></technique_common>
            </source>
            <source id="puv">
              <float_array id="puva" count="6">0.5 0.75  0.5 0.75  0.5 0.75</float_array>
              <technique_common><accessor source="#puva" count="3" stride="2"/></technique_common>
            </source>
            <vertices id="v">
              <input semantic="POSITION" source="#p"/>
              <input semantic="NORMAL" source="#vn"/>
              <input semantic="TEXCOORD" source="#vuv"/>
            </vertices>
            <triangles count="1">
              <input semantic="VERTEX" source="#v" offset="0"/>
              <input semantic="NORMAL" source="#pn" offset="1"/>
              <input semantic="TEXCOORD" source="#puv" offset="2"/>
              <p>0 0 0  1 1 1  2 2 2</p>
            </triangles>
            <triangles count="1">
              <input semantic="VERTEX" source="#v" offset="0"/>
              <input semantic="NORMAL" source="#pn" offset="1"/>
              <input semantic="TEXCOORD" source="#puv" offset="2"/>
              <p>0 0 0  1 1 1  2 2 2</p>
            </triangles>
            <triangles material="SymB" count="1">
              <input semantic="VERTEX" source="#v" offset="0"/>
              <input semantic="NORMAL" source="#pn" offset="1"/>
              <input semantic="TEXCOORD" source="#puv" offset="2"/>
              <p>0 0 0  1 1 1  2 2 2</p>
            </triangles>
          </mesh></geometry></library_geometries>
          <library_visual_scenes><visual_scene id="S">
            <node id="N1"><instance_geometry url="#g">
              <bind_material><technique_common>
                <instance_material symbol="SymB" target="#mat-b"/>
              </technique_common></bind_material>
            </instance_geometry></node>
            <node id="N2"><instance_geometry url="#g">
              <bind_material><technique_common>
                <instance_material symbol="SymB" target="#mat-b"/>
              </technique_common></bind_material>
            </instance_geometry></node>
          </visual_scene></library_visual_scenes>
          <scene><instance_visual_scene url="#S"/></scene>
        </COLLADA>"""
        raw = scntool.compile_dae(override_dae.encode("utf-8"))
        doc = scntool.validate_nskeyed_archive(raw)
        objs = doc["$objects"]

        norm_src = next(
            o for o in objs
            if isinstance(o, dict) and _resolve_str(objs, o.get("semantic")) == "SCNGeometrySourceSemanticNormal"
        )
        n_vals = struct.unpack("<27f", _resolve_str(objs, norm_src["data"]))
        self.assertEqual(n_vals[:3], (1.0, 0.0, 0.0))

        uv_src = next(
            o for o in objs
            if isinstance(o, dict) and _resolve_str(objs, o.get("semantic")) == "SCNGeometrySourceSemanticTexcoord"
        )
        uv_vals = struct.unpack("<18f", _resolve_str(objs, uv_src["data"]))
        self.assertEqual(uv_vals[:2], (0.5, 0.75))

        # All unbound material slots across all geometry instances must share ONE default SCNMaterial UID
        geoms = [o for o in objs if isinstance(o, dict) and "sources" in o and "elements" in o]
        self.assertEqual(len(geoms), 2)
        default_uids: set[int] = set()
        for g in geoms:
            mat_uids = _resolve_str(objs, g["materials"])["NS.objects"]
            self.assertEqual(len(mat_uids), 3)
            self.assertEqual(mat_uids[0].data, mat_uids[1].data)
            default_uids.add(mat_uids[0].data)
        self.assertEqual(len(default_uids), 1)
        default_mat_obj = objs[next(iter(default_uids))]
        self.assertEqual(_resolve_str(objs, default_mat_obj["name"]), "default")


    def test_apple_scn_27_3_and_fast_path(self) -> None:
        import hashlib, struct
        with tempfile.TemporaryDirectory(prefix="inix-scntool-apple-") as tmp:
            t = Path(tmp)
            minimal_dae = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">'
                '<asset><up_axis>Y_UP</up_axis></asset>'
                '<library_visual_scenes><visual_scene id="Scene" name="Scene"/></library_visual_scenes>'
                '<scene><instance_visual_scene url="#Scene"/></scene></COLLADA>\n'
            )
            inp = t / "fixture.dae"
            out = t / "fixture.scn"
            inp.write_text(minimal_dae, encoding="utf-8")
            rc = subprocess.run(
                [sys.executable, "-I", "-S", str(SCNTOOL_PATH), "--convert", str(inp), "--format", "scn", "--output", str(out), "--xcode", "27.3"],
                capture_output=True, text=True,
            )
            self.assertEqual(rc.returncode, 0, rc.stderr)
            doc = plistlib.loads(out.read_bytes())
            self.assertEqual(doc["$archiver"], "NSKeyedArchiver")
            self.assertEqual(doc["$objects"][12], "file:///fixture.dae")
            self.assertEqual(doc["$objects"][14]["$classname"], "SCNScene")
            self.assertEqual(doc["$objects"][5]["$classname"], "SCNNode")

            def enc(obj, buf):
                if isinstance(obj, bool):
                    buf.append(0x01); buf.append(1 if obj else 0)
                elif isinstance(obj, int):
                    buf.append(0x02); buf.extend(struct.pack(">q", obj))
                elif isinstance(obj, float):
                    buf.append(0x03); buf.extend(struct.pack(">d", obj))
                elif isinstance(obj, str):
                    b = obj.encode("utf-8")
                    buf.append(0x04); buf.extend(struct.pack(">I", len(b))); buf.extend(b)
                elif isinstance(obj, (bytes, bytearray)):
                    buf.append(0x05); buf.extend(struct.pack(">I", len(obj))); buf.extend(obj)
                elif isinstance(obj, plistlib.UID):
                    enc({"CF$UID": obj.data}, buf)
                elif isinstance(obj, list):
                    buf.append(0x06); buf.extend(struct.pack(">I", len(obj)))
                    for item in obj:
                        enc(item, buf)
                elif isinstance(obj, dict):
                    buf.append(0x07); keys = sorted(obj.keys())
                    buf.extend(struct.pack(">I", len(keys)))
                    for k in keys:
                        kb = k.encode("utf-8")
                        buf.extend(struct.pack(">I", len(kb))); buf.extend(kb)
                        enc(obj[k], buf)

            buf = bytearray()
            enc(doc, buf)
            self.assertEqual(
                hashlib.sha256(bytes(buf)).hexdigest(),
                "f51d8b42887770419fd8e312edad01681390bacf7af1e416c8f30669879e202d",
            )

if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestScntool)
    runner = unittest.TextTestRunner(verbosity=2)
    res = runner.run(suite)
    raise SystemExit(0 if res.wasSuccessful() else 1)
