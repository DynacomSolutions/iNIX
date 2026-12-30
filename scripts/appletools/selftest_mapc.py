#!/usr/bin/env python3 -I
"""Offline Linux regression tests for CoreData mapping model compilation (mapc, mo-x1zftr).

Requires no Apple/Xcode binary oracles or Swift toolchain. Exercises:
- All committed XML mapping inputs in docs/research/artifacts/inix-127 and inix-392:
  determinism, NSKeyedArchiver layout, and expected refusals for XML-model property mappings.
- Multi-entity mapping model with attribute mappings, relationship mappings (default, custom,
  and empty-string fallback for sourceMappingName/sourceKeyPath), and custom migration policy.
- Entity mapping type inference (0=Undefined, 1=Custom, 2=Add, 3=Remove, 4=Copy, 5=Transform).
- Clean Unsupported errors for malformed/unsupported expressions and missing required attributes.
- Swift Build CLI stand-in (scripts/swiftbuild/standins/mapc.py) option parsing and refusals.
"""
import base64
import glob
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.realpath(os.path.join(HERE, "../.."))
sys.path.insert(0, HERE)
import coredata

ORA127 = os.path.join(REPO, "docs/research/artifacts/inix-127/oracle/wide/mapping")
ORA392 = os.path.join(REPO, "docs/research/artifacts/inix-392/oracle/mapping")
MAPC_CLI = os.path.join(REPO, "scripts/swiftbuild/standins/mapc.py")


def _decode_mapping_model(data):
    """Extract high-level entity mapping info from a compiled .cdm NSKeyedArchiver plist."""
    pl = plistlib.loads(data)
    if pl.get("$archiver") != "NSKeyedArchiver":
        raise AssertionError(f"unexpected archiver: {pl.get('$archiver')!r}")
    objs = pl["$objects"]

    def get(u):
        return objs[u.data] if isinstance(u, plistlib.UID) else u

    def resolve_expr(expr):
        if not isinstance(expr, dict):
            return expr
        sel = get(expr.get("NSSelectorName"))
        raw_args = expr.get("NSArguments")
        args = []
        if raw_args is not None:
            arg_objs = get(raw_args).get("NS.objects", [])
            for ao in arg_objs:
                a = get(ao)
                if isinstance(a, dict) and "NSConstantValue" in a:
                    args.append(get(a["NSConstantValue"]))
                elif isinstance(a, dict) and "NSArguments" in a:
                    args.append(resolve_expr(a))
                elif isinstance(a, dict) and "NSKeyPath" in a:
                    args.append(("kp", get(a["NSKeyPath"])))
                else:
                    args.append(a)
        return (sel, args)

    root = get(pl["$top"]["root"])
    out = []
    for em_u in get(root["NSEntityMappings"])["NS.objects"]:
        em = get(em_u)
        attrs = []
        for pm_u in get(em["NSAttributeMappings"])["NS.objects"]:
            pm = get(pm_u)
            attrs.append((get(pm["NSDestinationPropertyName"]), resolve_expr(get(pm["NSValueExpression"]))))
        rels = []
        for pm_u in get(em["NSRelationshipMappings"])["NS.objects"]:
            pm = get(pm_u)
            rels.append((get(pm["NSDestinationPropertyName"]), resolve_expr(get(pm["NSValueExpression"]))))
        src_hash = get(em["NSSourceEntityVersionHash"])
        dst_hash = get(em["NSDestinationEntityVersionHash"])
        out.append({
            "name": get(em["NSMappingName"]),
            "source": get(em["NSSourceEntityName"]),
            "destination": get(em["NSDestinationEntityName"]),
            "type": em["NSMappingType"],
            "policy": None if get(em["NSEntityMigrationPolicyClassName"]) == "$null" else get(em["NSEntityMigrationPolicyClassName"]),
            "has_source_hash": isinstance(src_hash, bytes),
            "has_destination_hash": isinstance(dst_hash, bytes),
            "attrs": attrs,
            "rels": rels,
        })
    return out


def _read_mapping_root(path):
    return ET.parse(path).getroot()


def _write_mapping_xml(root, path):
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=False)


class MapcRegressionTests(unittest.TestCase):
    def test_all_committed_xml_mapping_inputs(self):
        xml_files = sorted(
            glob.glob(os.path.join(ORA127, "*.xcmappingmodel", "xcmapping.xml"))
            + glob.glob(os.path.join(ORA392, "*.xcmappingmodel", "xcmapping.xml"))
        )
        self.assertGreaterEqual(len(xml_files), 38)
        refused_xml_props = {"MapCopy.xcmappingmodel", "MapOneAttr.xcmappingmodel", "MapTransform.xcmappingmodel"}
        compiled = 0
        for p in xml_files:
            bundle = os.path.basename(os.path.dirname(p))
            with self.subTest(bundle=bundle):
                if bundle in refused_xml_props:
                    with self.assertRaises(coredata.Unsupported):
                        coredata.compile_mapping_model(p)
                    continue
                first = coredata.compile_mapping_model(p)
                second = coredata.compile_mapping_model(p)
                self.assertEqual(first, second, "output must be deterministic")
                ems = _decode_mapping_model(first)
                self.assertIsInstance(ems, list)
                compiled += 1
        self.assertGreaterEqual(compiled, 35)

    def test_known_oracle_byte_sizes(self):
        expected = {
            os.path.join(ORA127, "MapEmpty.xcmappingmodel", "xcmapping.xml"): 442,
            os.path.join(ORA127, "MapBare.xcmappingmodel", "xcmapping.xml"): 1783,
            os.path.join(ORA392, "XrCopy.xcmappingmodel", "xcmapping.xml"): 4757,
            os.path.join(ORA392, "XrFull0.xcmappingmodel", "xcmapping.xml"): 5514,
            os.path.join(ORA392, "XrFull1.xcmappingmodel", "xcmapping.xml"): 7203,
            os.path.join(ORA392, "XrFull2.xcmappingmodel", "xcmapping.xml"): 7203,
            os.path.join(ORA392, "XrFull3.xcmappingmodel", "xcmapping.xml"): 7203,
        }
        for path, size in expected.items():
            with self.subTest(path=os.path.basename(os.path.dirname(path))):
                self.assertEqual(len(coredata.compile_mapping_model(path)), size)

    def test_mapping_type_inference(self):
        cases = [
            ("XrTypeBothEmpty.xcmappingmodel", 0, False, False, None),
            ("XrTypePolicy.xcmappingmodel", 1, True, True, "App.Policy"),
            ("XrTypeAddNoSource.xcmappingmodel", 2, False, True, None),
            ("XrTypeMissingSource.xcmappingmodel", 2, False, True, None),
            ("XrTypeRemoveNoDest.xcmappingmodel", 3, True, False, None),
            ("XrCopy.xcmappingmodel", 4, True, True, None),
            # mappingTypeName alone does not determine NSMappingType when both entities exist:
            ("XrTypeUndefined.xcmappingmodel", 4, True, True, None),
            ("XrTypeAdd.xcmappingmodel", 4, True, True, None),
            ("XrTypeRemove.xcmappingmodel", 4, True, True, None),
            ("XrTypeRenameCopy.xcmappingmodel", 5, True, True, None),
            ("XrTypeRenameTransform.xcmappingmodel", 5, True, True, None),
        ]
        for bundle, mtype, has_src, has_dst, policy in cases:
            p = os.path.join(ORA392, bundle, "xcmapping.xml")
            if not os.path.exists(p):
                # XrTypeCopy is named XrCopy in the oracle corpus
                if bundle == "XrTypeCopy.xcmappingmodel":
                    p = os.path.join(ORA392, "XrCopy.xcmappingmodel", "xcmapping.xml")
                else:
                    self.fail(f"missing fixture {p}")
            with self.subTest(bundle=bundle):
                ems = _decode_mapping_model(coredata.compile_mapping_model(p))
                self.assertEqual(len(ems), 1)
                em = ems[0]
                self.assertEqual(em["type"], mtype)
                self.assertEqual(em["has_source_hash"], has_src)
                self.assertEqual(em["has_destination_hash"], has_dst)
                if policy is not None:
                    self.assertIsNotNone(em["policy"])
                else:
                    self.assertIsNone(em["policy"])

    def test_multi_entity_attrs_rels_and_empty_fallback(self):
        src = os.path.join(ORA392, "XrFull1.xcmappingmodel", "xcmapping.xml")
        root = _read_mapping_root(src)
        # Verify base multi-entity model decodes cleanly with sorted attribute/relationship mappings.
        ems = _decode_mapping_model(coredata.compile_mapping_model(src))
        self.assertGreaterEqual(len(ems), 2)
        for em in ems:
            attr_names = [n for n, _ in em["attrs"]]
            rel_names = [n for n, _ in em["rels"]]
            self.assertEqual(attr_names, sorted(attr_names))
            self.assertEqual(rel_names, sorted(rel_names))

        # Now inject empty sourcemappingname and sourcekeypath on a relationship mapping
        # and verify compile_mapping_model falls back to entity mapping name / property name.
        rel_src = os.path.join(ORA392, "XrRel.xcmappingmodel", "xcmapping.xml")
        rel_root = _read_mapping_root(rel_src)
        em_name = None
        rel_name = None
        for obj in rel_root.iter("object"):
            if obj.get("type") == "XDDEVENTITYMAPPING":
                for a in obj.findall("attribute"):
                    if a.get("name") == "name":
                        em_name = a.text
            if obj.get("type") == "XDDEVRELATIONSHIPMAPPING":
                for a in obj.findall("attribute"):
                    if a.get("name") == "name":
                        rel_name = a.text
                for attr_name in ("sourcemappingname", "sourcekeypath"):
                    existing = [a for a in obj.findall("attribute") if a.get("name") == attr_name]
                    if existing:
                        existing[0].text = ""
                    else:
                        el = ET.SubElement(obj, "attribute", name=attr_name, type="string")
                        el.text = ""
        self.assertTrue(em_name and rel_name)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            xml_path = os.path.join(td, "xcmapping.xml")
            _write_mapping_xml(rel_root, xml_path)
            ems = _decode_mapping_model(coredata.compile_mapping_model(xml_path))
            self.assertEqual(len(ems), 1)
            self.assertEqual(len(ems[0]["rels"]), 1)
            rname, (sel, args) = ems[0]["rels"][0]
            self.assertEqual(rname, rel_name)
            self.assertEqual(sel, "destinationInstancesForEntityMappingNamed:sourceInstances:")
            self.assertEqual(args[0], em_name)
            self.assertEqual(args[1], ("valueForKey:", [("kp", rel_name)]))

    def test_malformed_expression_and_missing_attrs_raise_unsupported(self):
        src = os.path.join(ORA392, "XrOneAttr.xcmappingmodel", "xcmapping.xml")
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            # Malformed binary plist in valueexpressiondata
            root = _read_mapping_root(src)
            for obj in root.iter("object"):
                if obj.get("type") == "XDDEVATTRIBUTEMAPPING":
                    for a in obj.findall("attribute"):
                        if a.get("name") == "valueexpressiondata":
                            a.text = base64.b64encode(b"not a plist").decode("ascii")
            p = os.path.join(td, "bad_expr.xml")
            _write_mapping_xml(root, p)
            with self.assertRaises(coredata.Unsupported):
                coredata.compile_mapping_model(p)

            # Valid plist with missing expression keys
            root = _read_mapping_root(src)
            bad_plist = plistlib.dumps({"$archiver": "NSKeyedArchiver", "$top": {}, "$objects": ["$null"]}, fmt=plistlib.FMT_BINARY)
            for obj in root.iter("object"):
                if obj.get("type") == "XDDEVATTRIBUTEMAPPING":
                    for a in obj.findall("attribute"):
                        if a.get("name") == "valueexpressiondata":
                            a.text = base64.b64encode(bad_plist).decode("ascii")
            p = os.path.join(td, "empty_expr.xml")
            _write_mapping_xml(root, p)
            with self.assertRaises(coredata.Unsupported):
                coredata.compile_mapping_model(p)

            # Missing required entity mapping attribute (destinationname)
            root = _read_mapping_root(src)
            for obj in root.iter("object"):
                if obj.get("type") == "XDDEVENTITYMAPPING":
                    for a in list(obj.findall("attribute")):
                        if a.get("name") == "destinationname":
                            obj.remove(a)
            p = os.path.join(td, "missing_dest.xml")
            _write_mapping_xml(root, p)
            with self.assertRaises(coredata.Unsupported):
                coredata.compile_mapping_model(p)

    def test_mapc_cli_standin(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            out = os.path.join(td, "nested", "XrCopy.cdm")
            env = dict(os.environ, INIX_COREDATA_XCODE="26")
            r = subprocess.run(
                [sys.executable, "-I", MAPC_CLI, "--sdkroot", "/x", "--module", "App", "--iphoneos-deployment-target", "18.0", "--mapc-no-warnings",
                 os.path.join(ORA392, "XrCopy.xcmappingmodel"), out],
                capture_output=True, text=True, env=env,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(os.path.isfile(out))
            with open(out, "rb") as f:
                self.assertEqual(len(f.read()), 4757)

            # Current-module policy class (`.Policy`) must be refused with `: error: `
            bad_bundle = os.path.join(td, "LocalPolicy.xcmappingmodel")
            os.makedirs(bad_bundle)
            root = _read_mapping_root(os.path.join(ORA392, "XrTypePolicy.xcmappingmodel", "xcmapping.xml"))
            for obj in root.iter("object"):
                if obj.get("type") == "XDDEVENTITYMAPPING":
                    for a in obj.findall("attribute"):
                        if a.get("name") == "migrationpolicyclassname":
                            a.text = ".LocalPolicy"
            _write_mapping_xml(root, os.path.join(bad_bundle, "xcmapping.xml"))
            bad_out = os.path.join(td, "bad.cdm")
            r2 = subprocess.run([sys.executable, "-I", MAPC_CLI, "--module", "App", bad_bundle, bad_out], capture_output=True, text=True, env=env)
            self.assertEqual(r2.returncode, 1)
            self.assertIn(": error: ", r2.stderr)
            self.assertFalse(os.path.exists(bad_out))


if __name__ == "__main__":
    unittest.main(verbosity=1)
