#!/usr/bin/env python3
"""Offline self-test for the Linux Metal, Core Data and Core ML prototypes: python3 -I scripts/appletools/selftest.py [-v]
Compares against real tool output from the macOS VM runner (docs/research/artifacts/inix-021/oracle) and examples/appletools-fixtures.
Tests that need LLVM (llvm-as, llvm-dis) are skipped when it is absent."""
import contextlib, io, itertools, os, re, plistlib, shutil, struct, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import bitcode, coredata, coreml, metal
ROOT = os.path.join(HERE, "..", "..")
ORA = os.path.join(ROOT, "docs/research/artifacts/inix-021/oracle")
FX = os.path.join(ROOT, "examples/appletools-fixtures")
MODELD = os.path.join(FX, "Fixture.xcdatamodeld")
WIDE = os.path.join(ROOT, "examples/appletools-wide-fixtures")
WORA = os.path.join(ROOT, "docs/research/artifacts/inix-127/oracle/wide")
MAPC392 = os.path.join(ROOT, "docs/research/artifacts/inix-392/oracle")
MOMC_ORDER = os.path.join(ROOT, "docs/research/artifacts/inix-585-oracles/momc-order")  # other Apple captures of Structure 2.omo (9.INIX-585)
RUNNER = os.environ.get("INIX_MAC_RUNNER_ROOT", "/Users/runner/work/iNIX/iNIX")  # where the macOS runner checked the repository out; momc keys VersionInfo.plist by source paths
LONGDIR = RUNNER + "/vlab2/a_rather_long_directory_name_to_push_the_path_beyond_ninety_six_characters/second_level_directory"
HAVE_LLVM = bool(shutil.which("llvm-as") and shutil.which("llvm-dis"))
# 4.INIX-246: libraries written by Apple's metal-as (typed pointers) load on macOS, the host-LLVM ones do not. The Apple writer needs the Wine Metal tools; without them only "llvm" runs.
HAVE_WINE = bool(os.environ.get("INIX_WINE") and os.environ.get("INIX_METAL_CACHE") and os.environ.get("INIX_7Z"))
WRITERS = ["llvm"] + (["apple"] if HAVE_WINE else [])


def rd(p, mode="rb"):
    with open(p, mode) as f:
        return f.read()


def eq_vinfo(tc, got, want, msg=None):
    if os.environ.get("INIX_MAC_RUNNER_ROOT"):
        tc.assertEqual(got, want, msg)
    else:
        tc.assertEqual(plistlib.loads(got), plistlib.loads(want), msg)


def wr(p, s):
    with open(p, "w") as f: f.write(s)


def has_opaque_pointers(bc):
    """True if the bitcode's type table holds an opaque pointer type (record 25), which the Metal compiler service on macOS 26 cannot read."""
    mod = bitcode._find(bitcode.parse(bc), bitcode.MODULE)[0]
    return any(isinstance(r, bitcode.Rec) and r.vals[0] == 25 for t in bitcode._find(mod.items, bitcode.TYPE) for r in t.items)


def tmp(): return tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR"))


def model(v): return os.path.join(MODELD, f"{v}.xcdatamodel", "contents")


class CoreData(unittest.TestCase):
    def test_oracle_present(self):
        for f in ("Fixture.mom", "Fixture 2.mom", "Fixture 2.omo", "VersionInfo.plist"): self.assertTrue(os.path.exists(f"{ORA}/Fixture.momd/{f}"), f)
        self.assertEqual(rd(f"{ORA}/Fixture.momd/Fixture.mom"), rd(f"{ORA}/FixtureIOS.momd/Fixture.mom"))  # deployment target does not change the model

    def test_graph_equals_momc(self):
        for v in ("Fixture", "Fixture 2"):
            mine, _ = coredata.compile_model(model(v))
            self.assertEqual(coredata.graph(mine), coredata.graph(rd(f"{ORA}/Fixture.momd/{v}.mom")), v)
            self.assertEqual(plistlib.loads(mine)["$archiver"], "NSKeyedArchiver")

    def test_cli_writes_momd(self):
        with tmp() as t:
            out = os.path.join(t, "F.momd")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()): self.assertEqual(coredata.main(["x", "compile", MODELD, out]), 0)
            self.assertEqual(sorted(os.listdir(out)), ["Fixture 2.mom", "Fixture 2.omo", "Fixture.mom", "VersionInfo.plist"])
            self.assertEqual(rd(f"{out}/Fixture 2.omo"), rd(f"{ORA}/Fixture.momd/Fixture 2.omo"))  # 4.INIX-402: the optimised model, byte for byte
            self.assertEqual(rd(f"{out}/Fixture 2.omo"), rd(f"{ORA}/FixtureIOS.momd/Fixture 2.omo"))
            coredata.compile_xcdatamodeld(MODELD, out, RUNNER + "/fx/Fixture.xcdatamodeld")  # the path the runner compiled from
            self.assertEqual(rd(f"{out}/VersionInfo.plist"), rd(f"{ORA}/Fixture.momd/VersionInfo.plist"))
            self.assertEqual(coredata.graph(rd(f"{out}/Fixture 2.mom")), coredata.graph(rd(f"{ORA}/Fixture.momd/Fixture 2.mom")))

    def test_changed_input_changes_graph(self):
        base = coredata.graph(coredata.compile_model(model("Fixture"))[0])
        src = rd(model("Fixture"), "r")
        for old, new in (('name="title"', 'name="heading"'), ('deletionRule="Nullify"', 'deletionRule="Deny"'), ('attributeType="String"/>\n        <relationship name="author"', 'attributeType="String" optional="YES"/>\n        <relationship name="author"')):
            with tmp() as t:
                p = os.path.join(t, "contents"); wr(p, src.replace(old, new, 1))
                self.assertNotEqual(coredata.graph(coredata.compile_model(p)[0]), base, old)

    def test_unsupported_model_rejected(self):
        src = rd(model("Fixture"), "r")
        for old, new in (('attributeType="String"', 'attributeType="Integer 8"'), (' inverseName="author"', ""), ('representedClassName="Book" ', ""), ("<attribute", "<fetchIndex/><attribute")):
            with tmp() as t:
                p = os.path.join(t, "contents"); wr(p, src.replace(old, new, 1))
                with self.assertRaises(coredata.Unsupported, msg=old): coredata.compile_model(p)

    def test_inferred_mapping_equals_swift_api(self):
        mine = coredata.infer_mapping(model("Fixture"), model("Fixture 2"))
        ora = rd(f"{ORA}/inferred.cdm")
        self.assertEqual(coredata.graph(mine, False, True), coredata.graph(ora, False, True))  # including the entity version hashes (4.INIX-391)
        self.assertIn(b"IEM_Copy_Author", mine); self.assertIn("IEM_Transform_Book", str(plistlib.loads(mine)["$objects"]))

    def test_inference_supports_added_and_removed_entities(self):
        with tmp() as t:
            p = os.path.join(t, "contents"); wr(p, rd(model("Fixture"), "r").replace("</model>", '<entity name="Extra" representedClassName="Extra"/></model>'))
            added = coredata.infer_mapping(model("Fixture"), p)
            self.assertIn(b"IEM_Add_Extra", added)
            removed = coredata.infer_mapping(p, model("Fixture"))
            self.assertIn(b"IEM_Remove_Extra", removed)
            objs_add = plistlib.loads(added)["$objects"]
            self.assertTrue(any(isinstance(o, dict) and o.get("NSMappingType") == 2 for o in objs_add))
            objs_rem = plistlib.loads(removed)["$objects"]
            self.assertTrue(any(isinstance(o, dict) and o.get("NSMappingType") == 3 for o in objs_rem))


class CoreML(unittest.TestCase):
    SRC = rd(f"{FX}/Tiny.mlmodel")

    def test_byte_equal_to_coremlc(self):
        files = coreml.compile_model(self.SRC, "Tiny")
        self.assertEqual(len(files), 8)
        for rel, b in files.items(): self.assertEqual(b, rd(f"{ORA}/Tiny.mlmodelc/{rel}"), rel)

    def test_cli(self):
        with tmp() as t:
            self.assertEqual(coreml.main(["x", f"{FX}/Tiny.mlmodel", t]), 0)
            self.assertEqual(rd(f"{t}/Tiny.mlmodelc/model.espresso.weights"), rd(f"{ORA}/Tiny.mlmodelc/model.espresso.weights"))

    def test_changed_weights_change_blob_and_hashes(self):
        i = self.SRC.index(b"\x00\x00\x80\x3f")  # float 1.0 in the weight matrix
        other = self.SRC[:i] + b"\x00\x00\xa0\x40" + self.SRC[i + 4:]  # 5.0
        a, b = coreml.compile_model(self.SRC, "Tiny"), coreml.compile_model(other, "Tiny")
        self.assertNotEqual(a["model.espresso.weights"], b["model.espresso.weights"]); self.assertEqual(a["model.espresso.net"], b["model.espresso.net"])
        self.assertNotEqual(a["analytics/coremldata.bin"], b["analytics/coremldata.bin"])

    def test_unsupported_mlmodel_rejected(self):
        for bad in (b"", self.SRC[:40], self.SRC.replace(b"\x08\x01\x12", b"\x08\x05\x12", 1)):
            with self.assertRaises((coreml.Unsupported, IndexError, struct.error), msg=bad.hex()): coreml.compile_model(bad, "Tiny")

    def test_json_helpers_match_stdlib(self):
        import json
        for s in ("", "plain", 'a"b\\c', "line\n\r\t\b\f", "\x00\x01\x1f", "cafe\u00e9 \u0e44\u0e17\u0e22"):
            self.assertEqual(coreml._jstr(s), json.dumps(s, ensure_ascii=False), repr(s))
            self.assertEqual(coreml._jval(s), json.dumps(s, ensure_ascii=False), repr(s))
        for v in (True, False, None, 0, 1, -42, 3.5, -0.25, 1e-6):
            self.assertEqual(coreml._jval(v), json.dumps(v, ensure_ascii=False), repr(v))
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(coreml.Unsupported, msg=repr(bad)):
                coreml._jval(bad)


class Xcode27(unittest.TestCase):
    """4.INIX-519: with INIX_COREDATA_XCODE=27 and INIX_COREML_XCODE=27 the Core Data, mapc and Core ML writers are byte-equal to the Xcode 27.0 oracle
    (xcode27_compare.py: VersionInfo.plist, .omo, .mom, .cdm, .mlmodelc); the default stays Xcode 26.0 and any other value is refused."""
    def test_compare_script_all_groups_equal(self):
        import subprocess
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "xcode27_compare.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr[-300:])
        for g in ("vinfo: 356 of 356", "mapc: 14 of 14", "wide: 91 of 91", "omo3: 135 of 135", "mom4: 24 of 24", "mom5: 22 of 22", "mom6: 28 of 28"): self.assertIn(g, r.stdout)

    def test_default_is_xcode26_and_forward_versions_supported(self):
        import subprocess
        self.assertEqual(coredata.XCODE_VERSION, 260000)
        r = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {HERE!r}); import coredata; assert coredata.XCODE_VERSION == 280000 and coredata.TOOL_VERSION == 25249.0 and coredata.IS_XCODE_27 and coredata.IS_XCODE_27_1"], env={**os.environ, "INIX_COREDATA_XCODE": "28"}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r_bad = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {HERE!r}); import coredata"], env={**os.environ, "INIX_COREDATA_XCODE": "not-a-version"}, capture_output=True, text=True)
        self.assertNotEqual(r_bad.returncode, 0)
        r_ml = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {HERE!r}); import coreml"], env={**os.environ, "INIX_COREML_XCODE": "28"}, capture_output=True, text=True)
        self.assertNotEqual(r_ml.returncode, 0)

    def test_xcode27_1_version_and_fetch_index_behaviour(self):
        import subprocess
        xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<model type="com.apple.IDECoreDataModeler.DataModel" documentVersion="1.0" lastSavedToolsVersion="24000" '
            'systemVersion="25A" minimumToolsVersion="Automatic" sourceLanguage="Swift" userDefinedModelVersionIdentifier="">'
            '<entity name="Item" representedClassName="Item" syncable="YES">'
            '<attribute name="indexedAttr" optional="YES" attributeType="String" indexed="YES"/>'
            '<attribute name="fetchIdxAttr" optional="YES" attributeType="String"/>'
            '<fetchIndex name="byFetchIdx"><fetchIndexElement property="fetchIdxAttr" type="Binary" order="ascending"/></fetchIndex>'
            '</entity></model>'
        )
        code = (
            f"import os, plistlib, sys, tempfile\n"
            f"sys.path.insert(0, {HERE!r})\n"
            "import coredata\n"
            "assert coredata.TOOL_VERSION == 25249.0 and coredata.XCODE_VERSION == 270100 and coredata.IS_XCODE_27 and coredata.IS_XCODE_27_1\n"
            "with tempfile.TemporaryDirectory() as d:\n"
            "    p_in = os.path.join(d, 'contents')\n"
            f"    open(p_in, 'w', encoding='utf-8').write({xml!r})\n"
            "    b, _ = coredata.compile_model(p_in)\n"
            "p = plistlib.loads(b)\n"
            "objs = p['$objects']\n"
            "attrs = {objs[o['NSPropertyName']]: o for o in objs if isinstance(o, dict) and 'NSPropertyName' in o and objs[o['$class']].get('$classname') == 'NSAttributeDescription'}\n"
            "assert attrs['indexedAttr'].get('NSIsIndexed') is True, attrs['indexedAttr']\n"
            "assert 'NSIsIndexed' not in attrs['fetchIdxAttr'], attrs['fetchIdxAttr']\n"
        )
        r = subprocess.run([sys.executable, "-I", "-c", code], env={**os.environ, "INIX_COREDATA_XCODE": "27.1"}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_xcode27_3_version(self):
        import subprocess
        code = (
            f"import sys; sys.path.insert(0, {HERE!r}); import coredata\n"
            "assert coredata.TOOL_VERSION == 25533.0 and coredata.XCODE_VERSION == 270300 "
            "and coredata.IS_XCODE_27 and coredata.IS_XCODE_27_1\n"
        )
        r = subprocess.run([sys.executable, "-I", "-c", code], env={**os.environ, "INIX_COREDATA_XCODE": "27.3"}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Metal(unittest.TestCase):
    LIBS = {"macosx": "shader-macosx", "iphoneos": "shader-iphoneos"}

    def test_container_roundtrip_byte_exact(self):
        for n in self.LIBS.values():
            b = rd(f"{ORA}/{n}.metallib"); p = metal.parse(b)
            self.assertTrue(p["hash_ok"] and p["size_ok"]); self.assertEqual((p["name"], p["type"], p["air"], p["lang"]), ("add_arrays", 2, (2, 8), (4, 0)))
            self.assertEqual(metal.repack(b), b, n)

    def test_corruption_detected(self):
        b = bytearray(rd(f"{ORA}/shader-macosx.metallib")); b[-1] ^= 1
        self.assertFalse(metal.parse(bytes(b))["hash_ok"])
        with self.assertRaises(metal.Unsupported): metal.parse(b"MTLX" + bytes(100))

    def test_oracle_differs_per_sdk(self):
        self.assertNotEqual(rd(f"{ORA}/shader-macosx.metallib"), rd(f"{ORA}/shader-iphoneos.metallib"))
        self.assertEqual(rd(f"{ORA}/shader-macosx.air")[:4], b"\xde\xc0\x17\x0b")

    def test_unsupported_msl_rejected(self):
        src = rd(f"{FX}/Shader.metal", "r")
        for bad in (src.replace("a[i] + b[i]", "a[i] % b[i]"), src.replace("kernel", "vertex"), src.replace("float", "half", 1), "kernel void k() {}"):
            with self.assertRaises(metal.Unsupported): metal.msl_to_air_ll(bad)

    @unittest.skipUnless(HAVE_LLVM, "llvm-as/llvm-dis not installed")
    def test_prototype_matches_metal_after_canonicalisation(self):
        src = rd(f"{FX}/Shader.metal", "r")
        for w, (plat, n) in itertools.product(WRITERS, self.LIBS.items()):
            air, lib = metal.compile_msl(src, plat, writer=w)
            self.assertEqual(metal.canon_ll(metal.disasm(air)), metal.canon_ll(metal.disasm(rd(f"{ORA}/{n}.air"))), plat)
            mine, ora = metal.parse(lib), metal.parse(rd(f"{ORA}/{n}.metallib"))
            self.assertTrue(mine["hash_ok"])
            self.assertEqual(metal.canon_ll(metal.disasm(mine["bitcode"])), metal.canon_ll(metal.disasm(ora["bitcode"])), plat)
            for k in ("platform_word", "lib", "file_type", "os", "os_version", "name", "type", "air", "lang"): self.assertEqual(mine[k], ora[k], k)
            if w == "apple": self.assertTrue(lib == rd(f"{ORA}/{n}.metallib"), f"{plat}: not byte-equal to Xcode's library")  # 4.INIX-414
            else: self.assertNotEqual(mine["bitcode"], ora["bitcode"])  # the host writer's ident, metadata kinds and node order differ from Apple's
            self.assertEqual(has_opaque_pointers(mine["bitcode"]), w == "llvm", w)

    def test_apple_dialect_text_has_no_opaque_pointers(self):
        src = rd(f"{FX}/Shader.metal", "r")
        typed, opaque = metal.msl_to_air_ll(src, typed=True), metal.msl_to_air_ll(src)
        self.assertIsNone(re.search(r"\bptr\b", typed)); self.assertNotIn("captures(", typed); self.assertNotIn("memory(", typed)
        self.assertIn("float addrspace(1)*", typed); self.assertIn("void (float addrspace(1)*, float addrspace(1)*, float addrspace(1)*, i32)* @add_arrays", typed)
        self.assertIn("ptr addrspace(1)", opaque)
        tex = metal.msl_to_air_ll(rd(f"{WIDE}/metal/copy_texture.metal", "r"), typed=True)
        self.assertIsNone(re.search(r"\bptr\b", tex)); self.assertIn("%struct._texture_2d_t = type opaque", tex); self.assertIn("void (%struct._texture_2d_t addrspace(1)*", tex)

    def test_committed_linux_libraries_use_apple_bitcode_dialect(self):
        """The cause of 4.INIX-246: opaque pointer types in a library's bitcode. No committed Linux-built library may have them."""
        paths = [f"{ROOT}/examples/vm-runtime-fixtures/files/shader-macosx.metallib"] + sorted(f"{WIDE}/linux/metal/{n}" for n in os.listdir(f"{WIDE}/linux/metal"))
        for p in paths: self.assertFalse(has_opaque_pointers(metal.parse(rd(p))["bitcode"]), p)
        if HAVE_LLVM: self.assertTrue(has_opaque_pointers(metal.parse(metal.compile_msl(rd(f"{FX}/Shader.metal", "r"), writer="llvm")[1])["bitcode"]))  # the check can fail

    @unittest.skipUnless(HAVE_LLVM, "llvm-as/llvm-dis not installed")
    def test_changed_kernel_changes_module(self):
        src = rd(f"{FX}/Shader.metal", "r")
        _, a = metal.compile_msl(src, writer="llvm"); _, b = metal.compile_msl(src.replace("add_arrays", "sum_arrays"), writer="llvm")
        self.assertNotEqual(metal.canon_ll(metal.disasm(metal.parse(a)["bitcode"])), metal.canon_ll(metal.disasm(metal.parse(b)["bitcode"])))
        self.assertEqual(metal.parse(b)["name"], "sum_arrays")


def stems(d, ext): return sorted(f[:-len(ext)] for f in os.listdir(d) if f.endswith(ext))


class WideCoreML(unittest.TestCase):
    """4.INIX-127: every wide fixture has coremlc output from the Xcode 26.0 runner, and the Linux compiler must be byte-identical to it."""
    def test_networks_byte_equal(self):
        names = stems(f"{WIDE}/coreml", ".mlmodel"); self.assertGreaterEqual(len(names), 8)
        for n in names:
            if not os.path.isdir(f"{WORA}/coreml/{n}.mlmodelc"): self.fail(f"{n}: no coremlc oracle output; run apple-tools-oracle.yml")
            files = coreml.compile_network(rd(f"{WIDE}/coreml/{n}.mlmodel"), n)
            ref = [os.path.relpath(os.path.join(d, f), f"{WORA}/coreml/{n}.mlmodelc") for d, _, fs in os.walk(f"{WORA}/coreml/{n}.mlmodelc") for f in fs]
            self.assertEqual(sorted(files), sorted(ref), n)
            for rel, b in files.items(): self.assertEqual(b, rd(f"{WORA}/coreml/{n}.mlmodelc/{rel}"), f"{n}/{rel}")

    def test_ml_program_packages_byte_equal(self):
        for n in stems(f"{WIDE}/coreml", ".mlpackage"):
            files = coreml.compile_package(f"{WIDE}/coreml/{n}.mlpackage", n)
            for rel, b in files.items(): self.assertEqual(b, rd(f"{WORA}/coreml/{n}.mlmodelc/{rel}"), f"{n}/{rel}")
            self.assertEqual(sorted(files), sorted(os.path.relpath(os.path.join(d, f), f"{WORA}/coreml/{n}.mlmodelc") for d, _, fs in os.walk(f"{WORA}/coreml/{n}.mlmodelc") for f in fs))

    def test_cli_package(self):
        with tmp() as t:
            self.assertEqual(coreml.main(["x", f"{WIDE}/coreml/MLProg.mlpackage", t]), 0)
            self.assertEqual(rd(f"{t}/MLProg.mlmodelc/model.mil"), rd(f"{WORA}/coreml/MLProg.mlmodelc/model.mil"))

    def test_bias_changes_blob_layout(self):
        a, b = coreml.compile_model(rd(f"{WIDE}/coreml/Bias.mlmodel"), "Bias"), coreml.compile_model(rd(f"{WIDE}/coreml/NoBias.mlmodel"), "NoBias")
        self.assertNotEqual(len(a["model.espresso.weights"]), len(b["model.espresso.weights"])); self.assertIn(b"blob_biases", a["model.espresso.net"]); self.assertNotIn(b"blob_biases", b["model.espresso.net"])

    def test_unseen_shapes_rejected(self):
        src = rd(f"{WIDE}/coreml/Deep.mlmodel")
        for bad in (src.replace(b"\x08\x01\x12", b"\x08\x02\x12", 1), src.replace(b"\x82\x01\x02\x52\x00", b"\x82\x01\x02\x52\x00", 1)[:-6]):  # specification version 2; truncated
            with self.assertRaises((coreml.Unsupported, IndexError, struct.error)): coreml.compile_model(bad, "Deep")
        with tmp() as t:
            shutil.copytree(f"{WIDE}/coreml/MLProg.mlpackage", f"{t}/P.mlpackage")
            m = f"{t}/P.mlpackage/Data/com.apple.CoreML/model.mlmodel"; b = rd(m); wr_b(m, b.replace(b"CoreML6", b"CoreML7", 1))
            with self.assertRaises(coreml.Unsupported): coreml.compile_package(f"{t}/P.mlpackage", "P")


def wr_b(p, b):
    with open(p, "wb") as f: f.write(b)


class WideCoreData(unittest.TestCase):
    """The Linux compiler's object graph must equal momc's for every wide model version."""
    def test_graph_equals_momc(self):
        n = 0
        for m in stems(WIDE, ".xcdatamodeld"):
            for v in sorted(d[:-len(".xcdatamodel")] for d in os.listdir(f"{WIDE}/{m}.xcdatamodeld") if d.endswith(".xcdatamodel")):
                ref = f"{WORA}/momc/{m}.momd/{v}.mom"
                if not os.path.exists(ref): self.fail(f"{m}/{v}: no momc oracle output")
                mine, _ = coredata.compile_model(f"{WIDE}/{m}.xcdatamodeld/{v}.xcdatamodel/contents")
                self.assertEqual(coredata.graph(mine), coredata.graph(rd(ref)), f"{m}/{v}"); n += 1
        self.assertGreaterEqual(n, 3)

    def test_archive_class_chains_equal_momc(self):
        """Every class record ($classes chain) of our archive equals Apple's; the unarchiver trusts it (a wrong NSDecimalNumber chain crashes the load)."""
        def chains(data): return {o["$classname"]: o["$classes"] for o in plistlib.loads(data)["$objects"] if isinstance(o, dict) and "$classname" in o}
        for m in stems(WIDE, ".xcdatamodeld"):
            for v in sorted(d[:-len(".xcdatamodel")] for d in os.listdir(f"{WIDE}/{m}.xcdatamodeld") if d.endswith(".xcdatamodel")):
                if not os.path.exists(f"{WORA}/momc/{m}.momd/{v}.mom"): continue
                mine, theirs = chains(coredata.compile_model(f"{WIDE}/{m}.xcdatamodeld/{v}.xcdatamodel/contents")[0]), chains(rd(f"{WORA}/momc/{m}.momd/{v}.mom"))
                self.assertEqual(mine, theirs, f"{m}/{v}")

    def test_inline_values_like_momc(self):
        """NSDecimalNumber keeps its mantissa inline; Core Data's unarchiver crashes with "archived data is wrong size" if it is an object reference."""
        mine = [o for o in plistlib.loads(coredata.compile_model(f"{WIDE}/Types.xcdatamodeld/Types.xcdatamodel/contents")[0])["$objects"] if isinstance(o, dict) and "NS.mantissa" in o]
        theirs = [o for o in plistlib.loads(rd(f"{WORA}/momc/Types.momd/Types.mom"))["$objects"] if isinstance(o, dict) and "NS.mantissa" in o]
        self.assertEqual(len(mine), 1); self.assertEqual(mine[0]["NS.mantissa"], theirs[0]["NS.mantissa"])

    def test_entity_hash_matches_model_checksum(self):
        """The model checksum is the Base64 SHA-256 of the entity version hashes in entity-name order (found in 4.INIX-127; holds for every oracle model)."""
        import base64, hashlib
        for vi in [f"{ORA}/Fixture.momd/VersionInfo.plist"] + [f"{WORA}/momc/{m}.momd/VersionInfo.plist" for m in stems(WIDE, ".xcdatamodeld")]:
            p = plistlib.loads(rd(vi))
            for model, hashes in p["NSManagedObjectModel_VersionHashes"].items():
                self.assertEqual(base64.b64encode(hashlib.sha256(b"".join(hashes[k] for k in sorted(hashes))).digest()).decode(), p["NSManagedObjectModel_VersionChecksums"][model], vi)

    def test_mapc_equivalent_matches_mapc(self):
        """mapc output for entity mappings without property mappings (the only form the runner's mapc accepted); the type name in the file does not matter."""
        n = 0
        for d in sorted(os.listdir(f"{WORA}/mapping")):
            m = d[:-len(".xcmappingmodel")]
            if not os.path.exists(f"{WORA}/mapc/{m}.cdm"): continue
            self.assertEqual(coredata.graph(coredata.compile_mapping_model(f"{WORA}/mapping/{d}/xcmapping.xml")), coredata.graph(rd(f"{WORA}/mapc/{m}.cdm")), m); n += 1
        self.assertGreaterEqual(n, 4)
        self.assertIsInstance(coredata.compile_mapping_model(f"{WORA}/mapping/MapOneAttr.xcmappingmodel/xcmapping.xml"), bytes)

    def test_mapc_bytes_equal(self):
        """Byte equality with Apple's mapc for the five XML-model oracle files (4.INIX-127, no hashes, mapping type 0) and the XDPMModel-archive ones (4.INIX-392 and
        4.INIX-480, Xcode 26.0): attribute and relationship mappings, models as Xcode saves them (real types, inverses, parent entity, attribute options, compound
        index, uniqueness constraint, hash modifiers), the entity mapping types 0 to 5 (policy class, missing sides, rename), relationship mappings whose key path and
        mapping name differ, and several entity mappings in one file."""
        n = 0
        for base in (WORA, MAPC392):
            for f in sorted(os.listdir(f"{base}/mapc")):
                m = f[:-len(".cdm")]
                self.assertEqual(coredata.compile_mapping_model(f"{base}/mapping/{m}.xcmappingmodel/xcmapping.xml"), rd(f"{base}/mapc/{f}"), m); n += 1
        self.assertEqual(n, 5 + len(os.listdir(f"{MAPC392}/mapc")))
        self.assertGreaterEqual(n, 30)

    def test_mapc_refuses_what_it_cannot_reproduce(self):
        """Invalid forms remain rejected while extended options (XML property mappings, filters) compile deterministically."""
        x = rd(f"{MAPC392}/mapping/XrOneAttr.xcmappingmodel/xcmapping.xml").decode()
        for what, old, new in (("type name", '>Copy</attribute>', '>Bogus</attribute>'),
                               ("auto generate", 'name="autogenerateexpression" type="bool">1<', 'name="autogenerateexpression" type="bool">0<')):
            self.assertIn(old, x, what)
            with tmp() as t:
                with open(f"{t}/xcmapping.xml", "w") as f: f.write(x.replace(old, new, 1))
                with self.assertRaises(coredata.Unsupported, msg=what): coredata.compile_mapping_model(f"{t}/xcmapping.xml")
        with tmp() as t:
            with open(f"{t}/xcmapping.xml", "w") as f: f.write(x.replace('>TRUEPREDICATE</attribute>', '>x == 1</attribute>', 1))
            out = coredata.compile_mapping_model(f"{t}/xcmapping.xml")
            self.assertIn(b"x == 1", out)

    def test_mapc_refuses_xcode_model_forms_it_has_not_seen(self):
        """4.INIX-480: a duplicate entity mapping name, a destination entity missing from its model, and a destination name the model lacks."""
        x = rd(f"{MAPC392}/mapping/XrFull0.xcmappingmodel/xcmapping.xml").decode()
        for what, old, new in (("duplicate name", '>OtherToOther</attribute>', '>ThingToThing</attribute>'),
                               ("missing destination", '<attribute name="destinationname" type="string">Other<', '<attribute name="destinationname" type="string">Nope<')):
            self.assertIn(old, x, what)
            with tmp() as t:
                with open(f"{t}/xcmapping.xml", "w") as f: f.write(x.replace(old, new, 1))
                with self.assertRaises(coredata.Unsupported, msg=what): coredata.compile_mapping_model(f"{t}/xcmapping.xml")

    def test_mapc_cli(self):
        with tmp() as t:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()): self.assertEqual(coredata.main(["x", "mapc", f"{WORA}/mapping/MapBare.xcmappingmodel", f"{t}/o.cdm"]), 0)
            self.assertEqual(rd(f"{t}/o.cdm"), rd(f"{WORA}/mapc/MapBare.cdm"))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()): self.assertEqual(coredata.main(["x", "mapc", f"{MAPC392}/mapping/XrRel.xcmappingmodel", f"{t}/r.cdm"]), 0)
            self.assertEqual(rd(f"{t}/r.cdm"), rd(f"{MAPC392}/mapc/XrRel.cdm"))

    def test_entity_hash_formula_matches_xcode(self):
        """entity_hash reproduces Xcode's entity version hashes (hashlab.swift output) for every single-feature case the lab ran."""
        import re
        log = rd(f"{WORA}/../logs/hashlab.txt", "r"); ents, props = {}, {}
        for m in re.finditer(r"^HASH (entity|property) (\S+) ([0-9a-f]{64})$", log, re.M): (ents if m.group(1) == "entity" else props)[m.group(2)] = bytes.fromhex(m.group(3))
        def of(label): return {k.rsplit(".", 1)[1]: v for k, v in props.items() if k.rsplit(".", 1)[0] == label}
        cases = [("empty-A", "A", {}), ("A-xy", "A", {}), ("A-abstract", "A", dict(abstract=True)), ("A-modifier", "A", dict(modifier="mod")), ("A-unique", "A", dict(unique=[["x"]])),
                 ("A-x-external", "A", {}), ("E-empty", "E", {}), ("E-abstract-empty", "E", dict(abstract=True)), ("E-modifier-a", "E", dict(modifier="a")), ("E-unique-x-y", "E", dict(unique=[["x"], ["y"]])),
                 ("E-name-EE", "EE", {}), ("inh2-P", "P", dict(abstract=True)), ("inh-C", "C", dict(parent_hash=ents["inh-P"])), ("inh2-C", "C", dict(parent_hash=ents["inh2-P"])),
                 ("inh2-C2", "C2", dict(parent_hash=ents["inh2-P"]))]
        for label, name, kw in cases: self.assertEqual(coredata.entity_hash(name, of(label), **kw), ents[label], label)
        self.assertEqual(coredata.entity_hash("E", of("E-unique-xy"), unique=[["x", "y"]]), ents["E-unique-xy"])  # the names of one constraint are joined by `.` (4.INIX-391)

    def test_property_hash_matches_xcode(self):
        """property_hash reproduces all 111 property hashes Xcode printed for hashlab.swift (4.INIX-391, from the disassembly of CoreData)."""
        import re
        log = rd(f"{WORA}/../logs/hashlab.txt", "r"); props = {m.group(1): bytes.fromhex(m.group(2)) for m in re.finditer(r"^HASH property (\S+) ([0-9a-f]{64})$", log, re.M)}
        T = {"undefined": 0, "i16": 100, "i32": 200, "i64": 300, "dec": 400, "dbl": 500, "flt": 600, "str": 700, "bool": 800, "date": 900, "bin": 1000, "uuid": 1100, "uri": 1200, "trans": 1800}
        special = {"A-x-transient": dict(transient=True), "A-x-modifier": dict(modifier="mod"), "A-x-external": dict(attr_type=1000, external=True),
                   "P-req-transient": dict(optional=False, transient=True), "P-class-name": dict(attr_type=1800), "P-transformer": dict(attr_type=1800),
                   "P-modifier-empty": dict(modifier=""), "P-modifier-a": dict(modifier="a"), "P-modifier-ab": dict(modifier="ab"),
                   "P-external-binary-req": dict(attr_type=1000, optional=False, external=True), "E-modifier-a": dict(), "A-x-minmax": dict(attr_type=200), "P-history": dict(preserve=True)}
        rel = {"rel-RA": dict(dest="RB", inverse="toA"), "rel-RA-cascade": dict(dest="RB", inverse="toA"), "rel-RA-ordered": dict(dest="RB", inverse="toA", ordered=True),
               "rel-RB": dict(dest="RA", inverse="toB", max_count=0)}
        for r, kw in (("base", {}), ("required", dict(optional=False)), ("delete-deny", {}), ("delete-noaction", {}), ("max-5", dict(max_count=5)), ("min-1", dict(min_count=1)),
                      ("many-both", dict(max_count=0)), ("ordered", dict(ordered=True)), ("name-toBB", {}), ("transient", dict(transient=True)), ("modifier", dict(modifier="m"))):
            rel[f"R-{r}-RA"] = dict(dest="RB", inverse="toA", **kw)
            rel[f"R-{r}-RB"] = dict(dest="RA", inverse="toB", max_count=0)
        for label, h in props.items():
            ent, prop = label.rsplit(".", 1)
            if ent in rel: kw = dict(rel[ent])
            else:
                kw = dict(attr_type=700)
                m = re.fullmatch(r"(?:A-x|P-req)-(\w+)", ent)
                if m and m.group(1) in T: kw["attr_type"] = T[m.group(1)]
                if ent.startswith("P-req-") or ent.endswith("-req"): kw["optional"] = False
                if ent in special: kw.update(special[ent])
                if ent == "A-x-modifier": kw.pop("modifier", None); kw["modifier"] = "mod"
            if ent == "R-name-toBB-RA": prop = "toBB"
            if ent == "R-name-toBB-RB": kw["inverse"] = "toBB"  # the inverse relationship's name is part of the hash
            self.assertEqual(coredata.property_hash(prop, **kw), h, label)
        self.assertEqual(len(props), 111)

    def test_version_info_byte_equal_to_momc(self):
        """VersionInfo.plist (hashes, checksums, dictionary order and plist layout) equals Xcode 26.0's for every model set the oracle has."""
        n = 0
        for m in stems(WIDE, ".xcdatamodeld"):
            with tmp() as t:
                coredata.compile_xcdatamodeld(f"{WIDE}/{m}.xcdatamodeld", f"{t}/o.momd", f"{RUNNER}/examples/appletools-wide-fixtures/{m}.xcdatamodeld")
                eq_vinfo(self, rd(f"{t}/o.momd/VersionInfo.plist"), rd(f"{WORA}/momc/{m}.momd/VersionInfo.plist"), m); n += 1
        self.assertEqual(n, 3)

    def test_version_info_for_generated_model_sets(self):
        """Every generated model set the runner compiled (gen_vinfo_lab.py: 1 to 30 entities, 1 to 14 versions, version names of every alphabet and length, short and long
        source paths) gets the VersionInfo.plist of momc: 178 files. E10 and E24 were the misses of 4.INIX-391; 4.INIX-402 found the dictionaries that order their
        entities (coredata.entity_order)."""
        import gen_vinfo_lab
        done = 0
        with tmp() as t:
            gen_vinfo_lab.write(t)
            for f in sorted(os.listdir(f"{WIDE}/vinfo-oracle")):
                name, _, kind = f[:-len(".plist")].partition(".")
                src = f"{(LONGDIR if kind == 'long' else RUNNER + '/vlab')}/{name}.xcdatamodeld"
                coredata.compile_xcdatamodeld(f"{t}/{name}.xcdatamodeld", f"{t}/{name}.{kind}.momd", src)
                eq_vinfo(self, rd(f"{t}/{name}.{kind}.momd/VersionInfo.plist"), rd(f"{WIDE}/vinfo-oracle/{f}"), f); done += 1
        self.assertEqual(done, 2 * len(gen_vinfo_lab.SETS))

    def test_entity_order_of_the_two_sets_that_missed(self):
        """E10 and E24 collide on two entity names each (Thing and User, Leaf and Twig); the order of the four dictionaries decides who comes first. Every one of the 610
        hash dictionaries of the oracle (all model versions of the generated sets and of the wide models) comes out in the order momc wrote."""
        n = 0
        for d, _, fs in os.walk(ROOT):
            if "vinfo-oracle" in d or "momc" in d or d.endswith(".momd"):
                for f in fs:
                    if f.endswith(".plist") and "VersionInfo" in f or d.endswith("vinfo-oracle") and f.endswith(".plist"):
                        info = plistlib.loads(rd(os.path.join(d, f)))
                        for hashes in info["NSManagedObjectModel_VersionHashes"].values():
                            self.assertEqual(coredata.entity_order(hashes), list(hashes), os.path.join(d, f)); n += 1
        self.assertGreaterEqual(n, 610)

    def test_tagged_strings_match_foundation(self):
        """tagged() reproduces which strings Foundation hands out as tagged pointer strings: every character code at every length up to 12, and 2069 words."""
        n = 0
        for l in rd(f"{WIDE}/taglab-oracle.txt", "r").splitlines():
            p = l.split("\t")
            if p[0] == "TAGW": self.assertEqual(coredata.tagged(p[2]), p[1] == "1", p[2]); n += 1
            elif p[0] == "TAGCH" and 32 <= int(p[1]) < 127:
                for ln, flag in enumerate(p[2], 1): self.assertEqual(coredata.tagged(chr(int(p[1])) * ln), flag == "T", (p[1], ln)); n += 1
        self.assertGreater(n, 3000)

    def test_property_hash_depends_on_every_field(self):
        base = dict(name="x", optional=True, transient=False, modifier="", attr_type=700, external=False, preserve=False)
        h = coredata.property_hash(**base)
        for k, v in dict(name="y", optional=False, transient=True, modifier="m", attr_type=200, external=True, preserve=True).items():
            self.assertNotEqual(coredata.property_hash(**{**base, k: v}), h, k)
        rel = dict(name="r", dest="D", inverse="i")
        r = coredata.property_hash(**rel)
        for k, v in dict(dest="E", inverse="j", max_count=0, min_count=1, ordered=True, optional=False).items(): self.assertNotEqual(coredata.property_hash(**{**rel, k: v}), r, k)

    def test_version_info_rejects_missing_current_and_grows_dicts(self):
        keys = [f"k{i}" for i in range(5000)]
        ordered = coredata.dict_order(keys)
        self.assertEqual(len(ordered), 5000)
        self.assertEqual(set(ordered), set(keys))
        self.assertEqual(coredata.dict_order(keys), ordered)
        with tmp() as t:
            shutil.copytree(f"{WIDE}/Types.xcdatamodeld", f"{t}/Types.xcdatamodeld")
            wr(f"{t}/Types.xcdatamodeld/.xccurrentversion", rd(f"{t}/Types.xcdatamodeld/.xccurrentversion", "r").replace("Types 2.xcdatamodel", "Gone.xcdatamodel"))
            with self.assertRaises(coredata.Unsupported): coredata.compile_xcdatamodeld(f"{t}/Types.xcdatamodeld", f"{t}/o.momd")

    def test_dictionary_order_matches_foundation(self):
        """dict_order reproduces NSMutableDictionary's key order for the 864 key sets of dictorder.swift (1 to 40 keys)."""
        sets = [l.split("\t") for n in ("dictorder-keys.txt", "dictorder-keys2.txt") for l in rd(f"{WIDE}/{n}", "r").splitlines()]
        want = [l.split(" ", 2)[2].split("\t") for l in rd(f"{WIDE}/dictorder-oracle.txt", "r").splitlines() if l.startswith("ORDER mutable ")]
        self.assertEqual(len(sets), len(want))
        for ks, w in zip(sets, want): self.assertEqual(coredata.dict_order(ks), w)

    def test_string_hash_matches_foundation(self):
        n = 0
        for l in rd(f"{WIDE}/hashprint-oracle.txt", "r").splitlines():
            if l.startswith("HASH\t"):
                _, ln, h, text = l.split("\t", 3)
                self.assertEqual(coredata.cf_string_hash(text), int(h), text); n += 1
        self.assertGreaterEqual(n, 40)

    def test_string_hash_utf16_matches_foundation(self):
        """4.INIX-522: 79 non-ASCII strings (NFC and NFD, CJK, astral, 4 to 302 UTF-16 units) hash as Foundation does (dictlab run 40823901119)."""
        n = 0
        for l in rd(f"{WIDE}/hashprint-oracle2.txt", "r").splitlines():
            _, ln, h, text = l.split("\t", 3)
            self.assertEqual(coredata.cf_string_hash(text), int(h), text); self.assertEqual(len(coredata._units(text)), int(ln)); n += 1
        self.assertGreaterEqual(n, 79)
        self.assertNotEqual(coredata.cf_string_hash("Caf\u00e9"), coredata.cf_string_hash("Cafe\u0301"))

    def test_dictionary_order_beyond_390_keys(self):
        """4.INIX-522: 19 key sets (6 of non-ASCII keys, 3 to 391 keys; 13 of ASCII keys, 391 to 2796) give Foundation's order (dictorder-keys3.txt, dictlab run 40823901119)."""
        sets = [l.split("\t") for l in rd(f"{WIDE}/dictorder-keys3.txt", "r").splitlines()]
        want = [l.split(" ", 2)[2].split("\t") for l in rd(f"{WIDE}/dictorder-oracle3.txt", "r").splitlines()]
        self.assertEqual((len(sets), len(want)), (19, 19))
        for ks, w in zip(sets, want): self.assertEqual(coredata.dict_order(ks), w)
        want27 = [l.split(" ", 2)[2].split("\t") for l in rd(f"{WIDE}/dictorder-oracle3-xcode27.txt", "r").splitlines()]   # 4.INIX-541: Xcode 27, one helper run per set
        self.assertEqual(want27, want)


    def test_fetch_configuration_index_names_with_non_ascii(self):
        """4.INIX-541: non-ASCII fetch request, configuration and fetch index names (F01 to F07, F10 to F12) give momc's files on Xcode 26 and Xcode 27, byte for byte; a fetch request
        on a non-ASCII property (F09) and two properties with a uniqueness constraint (F08) make momc fail, and `check_momc_accepts` says so."""
        import gen_omo_lab
        old = coredata.TOOL_VERSION, coredata.XCODE_VERSION
        try:
            with tmp() as t:
                gen_omo_lab.write(t)
                src = f"{RUNNER}/olab"
                for ver, d in ((26, f"{WIDE}/utf16-oracle"), (27, f"{WIDE}/utf16-oracle/xcode27")):
                    coredata.TOOL_VERSION, coredata.XCODE_VERSION = (25249.0, 270000) if ver == 27 else old
                    fs = sorted(f[:-4] for f in os.listdir(d) if f.endswith(".mom") and f.startswith("F"))
                    self.assertEqual(len(fs), 10)
                    for z in fs:
                        with tmp() as o:
                            coredata.compile_xcdatamodeld(f"{t}/{z}.xcdatamodeld", o, source_dir=f"{src}/{z}.xcdatamodeld", strict_omo=True)
                            for f, e in (("Lab.mom", "mom"), ("Lab.omo", "omo"), ("VersionInfo.plist", "plist")): self.assertEqual(rd(f"{o}/{f}"), rd(f"{d}/{z}.{e}"), f"{ver}/{z}/{f}")
                with self.assertRaises(coredata.Unsupported): coredata.check_momc_accepts(coredata.parse_model(f"{t}/F08.xcdatamodeld/Lab.xcdatamodel/contents"))
                with self.assertRaises(coredata.Unsupported): coredata.check_momc_accepts(coredata.parse_model(f"{t}/F09.xcdatamodeld/Lab.xcdatamodel/contents"))
        finally: coredata.TOOL_VERSION, coredata.XCODE_VERSION = old

    def test_non_ascii_names_and_many_keys_match_momc(self):
        """4.INIX-522/536: 14 models with non-ASCII entity or attribute names (NFC, NFD, CJK, astral, 97 UTF-16 units) give momc's .mom, .omo and VersionInfo.plist byte for byte (the .omo
        strings are converted through a 4 KB buffer that keeps its old content, `_StaleBuffer`); names equal up to case or canonical equivalence are refused (Z27, Z37: the order is
        unknown); the Y01 to Y15 entities with 401 to 4001 attributes (1364 to 4009 SQL keys, on both sides of the bucket classes at 1365, 2208 and 3572) give momc's .mom, .omo and
        VersionInfo.plist (sha256 of run 40849908267)."""
        import gen_omo_lab, hashlib
        U, src = f"{WIDE}/utf16-oracle", f"{RUNNER}/olab"
        zs = sorted(f[:-4] for f in os.listdir(U) if f.endswith(".mom") and f[0] == "Z")
        self.assertEqual(len(zs), 14)
        with tmp() as t:
            gen_omo_lab.write(t)
            for z in zs:
                with tmp() as o:
                    coredata.compile_xcdatamodeld(f"{t}/{z}.xcdatamodeld", o, source_dir=f"{src}/{z}.xcdatamodeld", strict_omo=True)
                    for f, e in (("Lab.mom", "mom"), ("Lab.omo", "omo"), ("VersionInfo.plist", "plist")): self.assertEqual(rd(f"{o}/{f}"), rd(f"{U}/{z}.{e}"), f"{z}/{f}")
            for z in ("Z27", "Z37"):
                with self.assertRaises(coredata.Unsupported): coredata.compile_xcdatamodeld(f"{t}/{z}.xcdatamodeld", f"{t}/o_{z}")
            want = {tuple(l.split()[:2]): (int(l.split()[2]), l.split()[3]) for l in rd(f"{U}/y-sha256.txt", "r").splitlines() if l.startswith("Y")}
            self.assertEqual(len(want), 45)
            for y in sorted({k[0] for k in want}):
                with tmp() as o:
                    coredata.compile_xcdatamodeld(f"{t}/{y}.xcdatamodeld", o, source_dir=f"{src}/{y}.xcdatamodeld", strict_omo=True)
                    for f in ("Lab.mom", "Lab.omo", "VersionInfo.plist"):
                        d = rd(f"{o}/{f}"); self.assertEqual((len(d), hashlib.sha256(d).hexdigest()), want[(y, f)], f"{y}/{f}")

    def test_momc_failure_on_non_ascii_names(self):
        """4.INIX-536: `check_momc_accepts` agrees with the exit status of momc (Xcode 26) for the 93 X, Z, K, M and F models of gen_omo_lab.py that have non-ASCII names:
        49 of them fail in -[NSSQLEntity _generateInverseRelationshipsAndMore] (nil object in an array), 44 compile (4.INIX-541: exact, no guard for relationships)."""
        import gen_omo_lab
        ex = {l.split()[0]: int(l.split()[1]) for l in rd(f"{WIDE}/utf16-oracle/momc-exit.txt", "r").splitlines() if l[:1] in "XZKMF"}
        self.assertEqual((len(ex), sum(ex.values())), (93, 49))
        with tmp() as t:
            gen_omo_lab.write(t)
            for k, v in sorted(ex.items()):
                try: coredata.check_momc_accepts(coredata.parse_model(f"{t}/{k}.xcdatamodeld/Lab.xcdatamodel/contents")); got = 0
                except coredata.Unsupported: got = 1
                self.assertEqual(got, v, k)

    def test_momc_27_fails_on_the_same_models(self):
        """4.INIX-536: Xcode 27.0's momc exits with the same status as Xcode 26.0's on the Y, Z and K models (the .omo and VersionInfo.plist it writes equal the Linux writer's; the .mom
        with INIX_COREDATA_XCODE=27: 29 models, checked from the run logs)."""
        rd2 = lambda f: {l.split()[0]: int(l.split()[1]) for l in rd(f"{WIDE}/utf16-oracle/{f}", "r").splitlines() if l[:1] in "XYZKMF"}
        a, b = rd2("momc-exit.txt"), rd2("momc-exit-xcode27.txt")
        self.assertEqual(len(b), 98)
        for k, v in b.items(): self.assertEqual(a[k], v, k)

    def test_xcode_27_non_ascii_and_many_keys_byte_equal(self):
        """4.INIX-541: Xcode 27.0's momc output for the 16 compilable Z models (files) and Y01 to Y15 (sha256, runs 40874772154) equals the Linux writer's with the Xcode 27 version numbers."""
        import gen_omo_lab, hashlib
        U, src = f"{WIDE}/utf16-oracle/xcode27", f"{RUNNER}/olab"
        zs = sorted(f[:-4] for f in os.listdir(U) if f.endswith(".mom") and f[0] == "Z")
        self.assertEqual(len(zs), 16)
        old = coredata.TOOL_VERSION, coredata.XCODE_VERSION
        coredata.TOOL_VERSION, coredata.XCODE_VERSION = 25249.0, 270000
        try:
            with tmp() as t:
                gen_omo_lab.write(t)
                for z in zs:
                    with tmp() as o:
                        try: coredata.compile_xcdatamodeld(f"{t}/{z}.xcdatamodeld", o, source_dir=f"{src}/{z}.xcdatamodeld", strict_omo=True)
                        except coredata.Unsupported: self.assertIn(z, ("Z27", "Z37")); continue
                        for f, e in (("Lab.mom", "mom"), ("Lab.omo", "omo"), ("VersionInfo.plist", "plist")): self.assertEqual(rd(f"{o}/{f}"), rd(f"{U}/{z}.{e}"), f"{z}/{f}")
                want = {tuple(l.split()[:2]): (int(l.split()[2]), l.split()[3]) for l in rd(f"{U}/y-sha256.txt", "r").splitlines() if l.startswith("Y")}
                self.assertEqual(len(want), 45)
                for y in sorted({k[0] for k in want}):
                    with tmp() as o:
                        coredata.compile_xcdatamodeld(f"{t}/{y}.xcdatamodeld", o, source_dir=f"{src}/{y}.xcdatamodeld", strict_omo=True)
                        for f in ("Lab.mom", "Lab.omo", "VersionInfo.plist"):
                            d = rd(f"{o}/{f}"); self.assertEqual((len(d), hashlib.sha256(d).hexdigest()), want[(y, f)], f"{y}/{f}")
        finally: coredata.TOOL_VERSION, coredata.XCODE_VERSION = old

    def test_model_hashes_match_momc(self):
        for m in stems(WIDE, ".xcdatamodeld"):
            want = plistlib.loads(rd(f"{WORA}/momc/{m}.momd/VersionInfo.plist"))["NSManagedObjectModel_VersionHashes"]
            for v in want: self.assertEqual(coredata.model_hashes(coredata.parse_model(f"{WIDE}/{m}.xcdatamodeld/{v}.xcdatamodel/contents")), want[v], v)

    def test_options_translate(self):
        mom = plistlib.loads(coredata.compile_model(f"{WIDE}/Options.xcdatamodeld/Options.xcdatamodel/contents")[0])
        self.assertIn("NSValidationPredicates", str(mom["$objects"])); self.assertIn("byIndexedIndex", str(mom["$objects"]))

    def test_unverified_features_rejected(self):
        src = rd(f"{WIDE}/Structure.xcdatamodeld/Structure.xcdatamodel/contents", "r")
        for old, new in (('type="Binary" order="ascending"/>', 'type="RTree" order="ascending"/>'), ('attributeType="String"/>', 'attributeType="Integer 8"/>'), ("<uniquenessConstraints>", "<elementID/><uniquenessConstraints>"),
                         ('parentEntity="Base"', 'parentEntity="Nothing"'), ('predicateString="name == &quot;x&quot;"', 'predicateString="name BEGINSWITH &quot;x&quot;"')):
            with tmp() as t:
                p = os.path.join(t, "contents"); wr(p, src.replace(old, new, 1))
                with self.assertRaises(coredata.Unsupported, msg=old): coredata.compile_model(p)


def omo_tables(d):
    """(strings of table 3, data blobs of table 4, known keys strategies as (key names, rows)) read from an optimised model, for comparing with the writer (4.INIX-402)."""
    u32 = lambda o: struct.unpack(">I", d[o:o + 4])[0]
    u16 = lambda o: struct.unpack(">H", d[o:o + 2])[0]
    up = lambda o, n: (o + n - 1) // n * n
    h = [u32(64 + 4 * i) for i in range(23)]
    o = up(h[16], 4); n = u32(o); o += 4; names = []
    for _ in range(n):
        o = up(o, 8) + 12; l = u32(o); o += 12; names.append(d[o:o + l].decode()); o += l + 1
    o = up(h[12], 4); n = u32(o); o += 4; blobs = []
    for _ in range(n):
        o = up(o, 8) + 16; l = u32(o); o += 8; blobs.append(d[o:o + l]); o += l
    o = up(h[10], 4); n = u32(o); o += 4; maps = []
    for _ in range(n):
        o = up(o, 8) + 40; nk, nr = u32(o), u32(o + 4); o += 8 + 8 * nr; rows = []
        for _ in range(nr - 1):
            o = up(o, 8); lo, hi = u16(o + 8), u16(o + 12); cnt = hi - lo + 1 if hi >= lo else 0
            rows.append((u32(o), u32(o + 4), lo, u16(o + 10), hi, u16(o + 14), [u16(o + 16 + 2 * k) for k in range(cnt)])); o += 16 + 2 * cnt
        keys = []
        for _ in range(nk): o = up(o, 8); keys.append(names[struct.unpack(">Q", d[o:o + 8])[0]]); o += 8
        maps.append((keys, rows))
    return names, blobs, maps


class Omo(unittest.TestCase):
    """The optimised model (<version>.omo, 4.INIX-402) must equal momc's byte for byte for the 89 generated sets and the four wide models of the oracle."""
    def generated(self):
        import gen_vinfo_lab
        return gen_vinfo_lab

    def test_generated_sets_byte_equal(self):
        """89 files: 1 to 30 entities with one or two attributes, names of every length and alphabet, versions of every count (the current one is written)."""
        gen = self.generated(); n = 0
        with tmp() as t:
            gen.write(t)
            for f in stems(f"{WIDE}/omo-oracle", ".omo"):
                out = f"{t}/{f}.momd"
                written = coredata.compile_xcdatamodeld(f"{t}/{f}.xcdatamodeld", out, "/x/" + f + ".xcdatamodeld", strict_omo=True)
                omo = [w for w in written if w.endswith(".omo")]
                self.assertEqual(len(omo), 1, f)
                self.assertEqual(rd(omo[0]), rd(f"{WIDE}/omo-oracle/{f}.omo"), f); n += 1
        self.assertEqual(n, 89)

    def test_wide_and_fixture_models_byte_equal(self):
        """Types (every attribute type and default), Options (validation, flags, an index, a transient attribute), Structure (inheritance, uniqueness, user info, ordered
        relationships, fetch indexes, a fetch request template and a configuration) and the Fixture of 4.INIX-021 (relationships), for both deployment targets."""
        for name, ver, ref in (("Types", "Types 2", f"{WORA}/momc/Types.momd/Types 2.omo"), ("Options", "Options 2", f"{WORA}/momc/Options.momd/Options 2.omo"),
                               ("Structure", "Structure 2", f"{WORA}/momc/Structure.momd/Structure 2.omo")):
            m = coredata.parse_model(f"{WIDE}/{name}.xcdatamodeld/{ver}.xcdatamodel/contents")
            got = coredata.omo_bytes(m, coredata.model_hashes(m), coredata.archive_string)
            if name == "Structure":
                # 9.INIX-585: Apple's momc does not write Structure 2.omo in one order. Runs 39693175501 and 41118867319 (both Xcode 26.0 17A324), the Xcode 27.0 capture
                # of 4.INIX-519 and run 41118872572 (Xcode 27.0) order the same object references differently (bytes 6455, 6463, 6471, 7855 and 7863), with the .mom files
                # byte-equal. Every capture is kept and Linux must equal one; the captures may differ only at those reference bytes.
                alts = [rd(ref)] + [rd(os.path.join(MOMC_ORDER, f)) for f in sorted(os.listdir(MOMC_ORDER))]
                refs = {6455, 6463, 6471, 7855, 7863}
                self.assertTrue(all(len(a) == len(alts[0]) and {i for i, (x, y) in enumerate(zip(a, alts[0])) if x != y} <= refs for a in alts), "the captures differ by more than the reference order")
                self.assertIn(got, alts, name)
                continue
            self.assertEqual(got, rd(ref), name)
        m = coredata.parse_model(model("Fixture 2"))
        for d in ("Fixture.momd", "FixtureIOS.momd"):
            self.assertEqual(coredata.omo_bytes(m, coredata.model_hashes(m), coredata.archive_string), rd(f"{ORA}/{d}/Fixture 2.omo"), d)

    def all_oracle_files(self):
        out = [f"{WIDE}/omo-oracle/{f}.omo" for f in stems(f"{WIDE}/omo-oracle", ".omo")]
        return out + [f"{WORA}/momc/{m}.momd/{v}.omo" for m, v in (("Types", "Types 2"), ("Options", "Options 2"), ("Structure", "Structure 2"))] + [f"{ORA}/Fixture.momd/Fixture 2.omo"]

    def test_known_keys_trie_equals_coredata(self):
        """kkd_rows rebuilds the NSKnownKeysMappingStrategy1 trie of every dictionary of the 93 oracle files: 969 key sets from 0 to 30 keys. (Keys are grouped by length,
        then split at the byte position that tells most of them apart, the elements taken in their order, not sorted.)"""
        n = 0
        for f in self.all_oracle_files():
            _, _, maps = omo_tables(rd(f))
            for keys, rows in maps:
                self.assertEqual([tuple(r) for r in coredata.kkd_rows(keys)], [tuple(r) for r in rows], (f, keys)); n += 1
        self.assertGreaterEqual(n, 900)

    def test_sql_property_order_equals_coredata(self):
        """The order of the SQL columns of Types (18 names) and of an entity with `name` and `extra`: the open addressing table of power-of-two size."""
        types = ["any", "blob", "dbl", "dec", "extra", "flag", "flt", "i16", "i32", "i64", "link", "plain", "str", "uid", "when"]
        want = ["blob", "flt", "i16", "_pk", "_opt", "str", "flag", "link", "extra", "plain", "_ent", "when", "any", "dec", "dbl", "i32", "i64", "uid"]
        self.assertEqual(coredata.sql_property_order(["_pk", "_ent", "_opt"] + coredata.sql_property_order(types)), want)
        self.assertEqual(coredata.sql_property_order(["_pk", "_ent", "_opt", "extra", "name"]), ["_ent", "name", "_pk", "_opt", "extra"])
        self.assertEqual(coredata._mix32(coredata.cf_string_hash("name") & 0xFFFFFFFF) & 7, 4)  # the slot of `name` in a table of 8

    def test_archives_equal_coredata(self):
        """The archives inside the optimised model, byte for byte: the version identifier, a validation code, a regular expression, user info and a fetch predicate."""
        _, blobs, _ = omo_tables(rd(f"{WORA}/momc/Options.momd/Options 2.omo"))
        self.assertIn(coredata.archive_string("v2"), blobs)
        self.assertIn(coredata.archive_number(coredata.REGEX), blobs)
        self.assertIn(coredata.archive_regex("[a-z]+"), blobs)
        _, blobs, _ = omo_tables(rd(f"{WORA}/momc/Structure.momd/Structure 2.omo"))
        self.assertIn(coredata.archive_dict({"note": "abstract base"}), blobs)
        self.assertIn(coredata.archive_fetch_predicate("name", "x"), blobs)
        self.assertEqual(coredata.archive_string(""), omo_tables(rd(f"{WIDE}/omo-oracle/E01.omo"))[1][1])

    def test_strings_are_shared_like_the_framework(self):
        """The binary plist shares class names and constant keys by value (not a class name with an equal key), and integers; booleans are the plist constants."""
        a = plistlib.loads(coredata.archive_regex("[a-z]+"))
        self.assertEqual(a["$objects"][-1]["$classes"], ["NSComparisonPredicate", "NSPredicate", "NSObject"])
        raw = coredata.bplist([(coredata.Sh("a"), (True, False, 7, 7))])
        self.assertEqual(plistlib.loads(raw), {"a": [True, False, 7, 7]})

    def test_feature_models_byte_equal(self):
        """4.INIX-468: 35 models of gen_omo_lab.py compiled by Xcode 26's momc: uniqueness constraints without inheritance, many-to-many and bounded relationships,
        user info with 0 to 13 entries, Float, Decimal and Date limits, transient attributes with relationships. 4.INIX-481 adds C01 and C02 (six and seven relationships,
        names shared by two entities, one relationship that is its own inverse): the SQL column order of many relationships. 4.INIX-496 (probe sets P, Q, S, V, 110 models in all; 4.INIX-505 adds W, 14 more) replaced
        4.INIX-481's table of relationship kinds: it found that the SQL columns follow the properties order. 4.INIX-505 read the order of two or more order columns
        (to-one relationships with an ordered inverse) in one entity from CoreData's code (`_fok_order`): all 124 are byte equal."""
        import gen_omo_lab
        n = 0
        with tmp() as t:
            gen_omo_lab.write(t)
            for f in stems(f"{WIDE}/omo-lab-oracle", ".omo"):
                m = coredata.parse_model(f"{t}/{f}.xcdatamodeld/Lab.xcdatamodel/contents")
                self.assertEqual(coredata.omo_bytes(m, coredata.model_hashes(m), coredata.archive_string), rd(f"{WIDE}/omo-lab-oracle/{f}.omo"), f); n += 1
        self.assertEqual(n, 124)

    def test_mom_equals_momc_byte_for_byte(self):
        """4.INIX-481: the .mom of all 20 momc files of the repo (L01 to L10 and C01, C02 of omo-lab-oracle, Options, Structure and Types in two versions, Fixture in two)
        equals momc's bytes: the conditional references, the key order per class (MOM_ORDER), the two integer types, the shared NSSelfExpression, the class names held twice."""
        import gen_omo_lab
        n = 0
        with tmp() as t:
            gen_omo_lab.write(t)
            for f in stems(f"{WIDE}/omo-lab-oracle/mom", ".mom"):
                self.assertEqual(coredata.compile_model(f"{t}/{f}.xcdatamodeld/Lab.xcdatamodel/contents")[0], rd(f"{WIDE}/omo-lab-oracle/mom/{f}.mom"), f); n += 1
        for m in stems(WIDE, ".xcdatamodeld"):
            for v in sorted(d[:-len(".xcdatamodel")] for d in os.listdir(f"{WIDE}/{m}.xcdatamodeld") if d.endswith(".xcdatamodel")):
                self.assertEqual(coredata.compile_model(f"{WIDE}/{m}.xcdatamodeld/{v}.xcdatamodel/contents")[0], rd(f"{WORA}/momc/{m}.momd/{v}.mom"), f"{m}/{v}"); n += 1
        for v in ("Fixture", "Fixture 2"):
            self.assertEqual(coredata.compile_model(model(v))[0], rd(f"{ORA}/Fixture.momd/{v}.mom"), v); n += 1
        self.assertEqual(n, 107)

    def test_version_hashes_of_relationship_kinds(self):
        """4.INIX-492: the version hashes of N01 to N11 (every relationship kind, relationships that are their own inverse, configurations) equal momc's VersionInfo.plist."""
        import gen_omo_lab
        with tmp() as t:
            gen_omo_lab.write(t)
            for f in [f"N{i:02d}" for i in range(1, 12)] + [f"P{i:02d}" for i in range(1, 10)] + [f"Q{i:02d}" for i in range(1, 17)] + [f"S{i:02d}" for i in range(1, 26)] + [f"V{i:02d}" for i in range(1, 13)]:
                m = coredata.parse_model(f"{t}/{f}.xcdatamodeld/Lab.xcdatamodel/contents")
                ref = plistlib.loads(rd(f"{WIDE}/omo-lab-oracle/vinfo/{f}.plist"))["NSManagedObjectModel_VersionHashes"]
                self.assertEqual(dict(next(iter(ref.values()))), coredata.model_hashes(m), f)

    def test_subentity_order_is_not_stable(self):
        """The CFSet order of the flattened subentities changes between momc runs (H01 to H10, T04: three runs each), so it cannot be written byte equal and stays refused."""
        import gen_omo_lab
        names = sorted(f.split(".")[0] for f in os.listdir(f"{WIDE}/omo-lab-oracle/unstable") if f.endswith(".run1.omo"))
        self.assertEqual(len(names), 11)
        varying = [n for n in names if len({rd(f"{WIDE}/omo-lab-oracle/unstable/{n}.run{r}.omo") for r in (1, 2, 3)}) > 1]
        self.assertEqual(len(varying), 10)   # only H03 happened to agree three times
        with tmp() as t:
            gen_omo_lab.write(t)
            for n in names:
                m = coredata.parse_model(f"{t}/{n}.xcdatamodeld/Lab.xcdatamodel/contents")
                with self.assertRaises(coredata.Unsupported, msg=n): coredata.omo_bytes(m, coredata.model_hashes(m), coredata.archive_string)

    def test_unverified_features_are_rejected(self):
        """Features the oracle does not show raise Unsupported instead of guessing: other hierarchies, a user info value equal to a key."""
        base = rd(f"{WIDE}/Structure.xcdatamodeld/Structure 2.xcdatamodel/contents", "r")
        def reject(old, new, what):
            with tmp() as t:
                p = os.path.join(t, "contents"); wr(p, base.replace(old, new, 1))
                m = coredata.parse_model(p)
                with self.assertRaises(coredata.Unsupported, msg=what): coredata.omo_bytes(m, coredata.model_hashes(m), coredata.archive_string)
        reject('<entity name="Twig" parentEntity="Leaf"', '<entity name="Twig" parentEntity="Base"', "other hierarchy")
        reject('<entry key="note" value="abstract base"/>', '<entry key="note" value="abstract base"/><entry key="b" value="b"/>', "user info")

    def test_compile_notes_a_model_without_omo(self):
        """compile writes no .omo for a model it cannot encode and says so on stderr; `strict_omo` raises instead."""
        with tmp() as t:
            src = os.path.join(t, "M.xcdatamodeld"); os.makedirs(src + "/M.xcdatamodel")
            wr(src + "/M.xcdatamodel/contents", rd(f"{WIDE}/Structure.xcdatamodeld/Structure 2.xcdatamodel/contents", "r").replace('<entity name="Twig" parentEntity="Leaf"', '<entity name="Twig" parentEntity="Base"', 1))
            wr(src + "/.xccurrentversion", plistlib.dumps({"_XCCurrentVersionName": "M.xcdatamodel"}).decode())  # 4.INIX-608: without it momc writes no .omo at all
            err = io.StringIO()
            with contextlib.redirect_stderr(err): written = coredata.compile_xcdatamodeld(src, f"{t}/o.momd")
            self.assertEqual(sorted(os.path.basename(w) for w in written), ["M.mom", "VersionInfo.plist"]); self.assertIn("no M.omo", err.getvalue())
            with self.assertRaises(coredata.Unsupported): coredata.compile_xcdatamodeld(src, f"{t}/s.momd", strict_omo=True)


class LinuxOutputs(unittest.TestCase):
    @unittest.skipUnless(HAVE_LLVM, "llvm-as/llvm-dis not installed")
    def test_committed_linux_outputs_are_current(self):
        """examples/appletools-wide-fixtures/linux is what the workflow loads with Apple's frameworks; it must be what the compilers write today."""
        import make_linux_outputs
        with tmp() as t:
            make_linux_outputs.main(t, WRITERS[-1])
            now = sorted(os.path.relpath(os.path.join(d, f), t) for d, _, fs in os.walk(t) for f in fs)
            self.assertEqual(now, sorted(os.path.relpath(os.path.join(d, f), f"{WIDE}/linux") for d, _, fs in os.walk(f"{WIDE}/linux") for f in fs))
            for rel in now:
                if rel.endswith(".metallib") and not HAVE_WINE: continue  # committed libraries come from Apple's metal-as; test_committed_linux_libraries_use_apple_bitcode_dialect covers them offline
                if os.path.basename(rel) == "VersionInfo.plist":
                    eq_vinfo(self, rd(f"{t}/{rel}"), rd(f"{WIDE}/linux/{rel}"), rel)
                else:
                    self.assertEqual(rd(f"{t}/{rel}"), rd(f"{WIDE}/linux/{rel}"), rel)


class ByteEqual414(unittest.TestCase):
    """4.INIX-414: Linux-written libraries are Xcode 26's bytes, and the pointer / attribute bisect variants each change one thing."""
    PAIRS = [("examples/vm-runtime-fixtures/files/shader-macosx.metallib", f"{ORA}/shader-macosx.metallib"),
             ("examples/appletools-wide-fixtures/linux/metal/sub_arrays.metallib", f"{WORA}/metal/sub_arrays-macosx.metallib"),
             ("examples/appletools-wide-fixtures/linux/metal/scale_floats.metallib", f"{WORA}/metal/scale_floats-macosx.metallib")]

    def test_committed_linux_libraries_are_xcodes_bytes(self):
        for mine, theirs in self.PAIRS: self.assertTrue(rd(os.path.join(ROOT, mine)) == rd(theirs), mine)

    def test_bisect_variants_change_one_thing(self):
        import bisect_414
        libs, src = bisect_414.variants()
        bisect_414.check(libs, src, HAVE_LLVM)
        for n, lib in libs.items():  # the committed variants are what the script builds
            self.assertTrue(rd(os.path.join(ROOT, "examples/vm-runtime-fixtures/bisect414", n + ".metallib")) == lib, n)

    def test_attribute_rule_rejects_unknown_encoding(self):
        import bisect_414
        with self.assertRaises(ValueError): bisect_414.attrs([3, 1, 0, 2])

    @unittest.skipUnless(HAVE_WINE, "needs the Wine Metal tools")
    def test_every_oracle_kernel_is_byte_equal(self):
        import bytes_414
        res = bytes_414.compare()
        self.assertGreaterEqual(len(res), 50)
        self.assertEqual([k for k, v in res.items() if not v[".metallib"]], [])


class Xcode27Metal(unittest.TestCase):
    """4.INIX-530: air64_v29 / AIR 2.9 / Metal 4.1 for iOS 27, multi-function library headers, and the byte-equality to Xcode 27.0's wide-kernel libraries."""
    O27 = os.path.join(ROOT, "docs/research/artifacts/inix-519/oracle-xcode27/appletools/wide/metal")
    L27 = os.path.join(ROOT, "docs/research/artifacts/inix-530/oracle-xcode27")

    def test_multi_function_header(self):
        for n, names, types in (("compute-macos-m40", "add_arrays,reduce_sum", [2, 2]), ("render-macos", "vtx,frag", [0, 1]), ("lab-macos", "lab_fill,lab_vertex", [2, 0])):
            p = metal.parse(rd(f"{self.L27}/{n}.metallib"))
            self.assertEqual((p["name"], [f["name"] for f in p["functions"]], [f["type"] for f in p["functions"]]), (names, names.split(","), types))
            self.assertTrue(p["hash_ok"] and p["size_ok"])
            self.assertEqual(sum(f["mdsz"] for f in p["functions"]), len(p["section"]))
            if HAVE_LLVM:
                for f in p["functions"]: metal.disasm(f["bitcode"])  # every function's slice is a module
        one = metal.parse(rd(f"{self.O27}/add_chars-macosx.metallib")); self.assertNotIn("functions", one)

    def test_platform_tables(self):
        x = metal.PLATFORM
        self.assertEqual((x["iphoneos27"]["triple"], x["iphoneos27"]["air"], x["iphoneos27"]["lang"], x["iphoneos27"]["osver"]), ("air64_v29-apple-ios27.0.0", (2, 9), (4, 1), 27))
        self.assertEqual((x["macosx27"]["triple"], x["macosx27"]["air"], x["macosx27"]["sdk"]), ("air64_v28-apple-macosx26.0.0", (2, 8), 27))
        self.assertEqual((x["iphoneos"]["air"], x["iphoneos"]["sdk"]), ((2, 8), 26))  # Xcode 26.0 is unchanged
        src = rd(f"{WIDE}/metal/add_float4s.metal", "r")
        ll = metal.msl_to_air_ll(src, "iphoneos27", "add_float4s.metal", typed=True)
        for want in ('target triple = "air64_v29-apple-ios27.0.0"', "[2 x i32] [i32 27, i32 0]", "metalfe-32023.921.6", "!{i32 2, i32 9, i32 0}", '!{!"Metal", i32 4, i32 1, i32 0}', '!{!"float", '):
            self.assertIn(want, ll)
        old = metal.msl_to_air_ll(src, "iphoneos", "add_float4s.metal", typed=True)
        self.assertNotIn('!{!"float", ', old)  # a float4 access under "omnipotent char" in Metal 4.0

    def test_air_minor_bump_keeps_a_valid_module(self):
        import airv29
        for n in ("add_float4s", "copy_texture", "add_chars"):
            bc = metal.parse(rd(f"{WORA}/metal/{n}-iphoneos.metallib"))["bitcode"]
            out = airv29.bump(bc)
            self.assertEqual(bitcode.write(bitcode.parse(out))[0], out)
            if HAVE_LLVM:
                ll = metal.disasm(out)
                self.assertRegex(ll, r"!\{i32 2, i32 9, i32 0\}")
                self.assertRegex(metal.disasm(bc), r"!\{i32 2, i32 8, i32 0\}")
                self.assertEqual(metal.canon_ll(ll)[0], metal.canon_ll(metal.disasm(bc))[0])  # the body (instructions with resolved metadata) is unchanged

    @unittest.skipUnless(HAVE_WINE, "needs the Wine Metal tools")
    def test_every_wide_kernel_is_byte_equal_to_xcode27(self):
        import bytes_530
        res = bytes_530.compare()
        self.assertEqual(len(res), 54)
        self.assertEqual([k for k, v in res.items() if not v[".metallib"]], [])


class LinuxFrontEnd532(unittest.TestCase):
    """4.INIX-532: the MSL front end for vertex, fragment, mesh, argument-buffer, function-constant and reduction shaders. The oracle is Xcode 26.0 and 27.0 output (the Mac)."""
    A = os.path.join(ROOT, "docs/research/artifacts/inix-532")

    def test_text_is_canonically_equal_to_xcode_text(self):
        import cmp532
        for lldir, xv, n in (("text-xcode26", "26", 41), ("text-xcode27", "27", 11)):
            res = cmp532.compare(os.path.join(self.A, lldir), xv)
            self.assertEqual(len(res), n); self.assertEqual({k: v for k, v in res.items() if v != "equal"}, {})

    @unittest.skipUnless(HAVE_WINE, "needs the Wine Metal tools")
    def test_libraries_are_byte_equal_to_xcode(self):
        import bytes_532
        for d, xv, n in (("oracle-xcode26", "26", 77), ("oracle-xcode27", "27", 77)):
            res = bytes_532.compare(os.path.join(self.A, d), xv)
            self.assertEqual(len(res), n); self.assertEqual([k for k, v in res.items() if not v], [], d)

    def test_unseen_shapes_are_refused(self):
        import msl
        rd_ = lambda p: rd(os.path.join(ROOT, p), "r")
        pipe, lab, render = rd_("examples/metal-pipeline/Shaders.metal"), rd_("examples/macos-lab/Resources/Lab.metal"), rd_("examples/metal-wine-corpus/render.metal")
        comp, mesh, fc = rd_("examples/metal-wine-corpus/compute.metal"), rd_("examples/metal-wine-corpus/mesh.metal"), rd_("examples/metal-wine-corpus/fconst.metal")
        bad = [("scale_add with %", pipe.replace("a[i] * k + b[i]", "a[i] % k + b[i]")), ("two computed operands", pipe.replace("a[i] * k + b[i]", "(a[i] * k) + (b[i] * k)")),
               ("fragment with arithmetic", pipe.replace("return tex.sample(s, in.uv);", "return tex.sample(s, in.uv) * 2.0;")),
               ("array vertex with a float3 array", lab.replace("float2 p[3]", "float3 p[3]")), ("vertex id as int", lab.replace("uint vid", "int vid")),
               ("buffer vertex reading .xz", render.replace("verts[vid].zw", "verts[vid].xz")), ("reduction without the second barrier", comp.replace("threadgroup_barrier(mem_flags::mem_threadgroup);\n    }", "}")),
               ("function constant used twice", fc.replace("if (useBias) v += 1.0;", "if (useBias) v += 2.0;")), ("mesh with a line topology", mesh.replace("topology::triangle", "topology::line")),
               ("unknown attribute", lab.replace("[[thread_position_in_grid]]", "[[thread_position_in_threadgroup]]")), ("a while loop", comp.replace("for (uint s = n / 2; s > 0; s >>= 1)", "while (n > 0)"))]
        for why, src in bad:
            with self.assertRaises((msl.Unsupported, msl.mslparse.ParseError), msg=why): msl.to_text(src, "macosx", "x.metal")
        with self.assertRaises(msl.mslparse.ParseError): msl.to_text("#define X 1\n" + lab, "macosx", "x.metal")

    def test_object_shaders(self):
        import msl
        obj = rd(os.path.join(ROOT, "examples/metal-wine-corpus/object.metal"), "r")
        for why, src in (("a payload with two members", obj.replace("struct Payload { uint count; };", "struct Payload { uint count; uint other; };")),
                         ("a float payload", obj.replace("struct Payload { uint count; };", "struct Payload { float count; };")),
                         ("a thread count loop", obj.replace("if (tid == 0) {", "for (uint i = 0; i < 2; i++) {")),
                         ("a mutable payload in the mesh function", obj.replace("const object_data Payload &payload [[payload]], uint tid [[thread_index_in_threadgroup]]) {\n    if (tid < payload.count)", "object_data Payload &payload [[payload]], uint tid [[thread_index_in_threadgroup]]) {\n    if (tid < payload.count)")),
                         ("an object function without its grid", obj.replace("mesh_grid_properties grid, ", ""))):
            with self.assertRaises((msl.Unsupported, msl.mslparse.ParseError), msg=why): msl.to_text(src, "macosx", "o.metal")
        t26, t27 = msl.to_text(obj, "iphoneos", "o.metal"), msl.to_text(obj, "iphoneos27", "o.metal")
        self.assertIn("!air.object = ", t26); self.assertIn("addrspace(6)", t26); self.assertIn("<3 x i32> <i32 1, i32 1, i32 1>", t26)
        self.assertTrue(t26.index("!air.object") < t26.index("!air.mesh") < t26.index("!air.fragment"))
        self.assertIn("air64_v29-apple-ios27.0.0", t27)

    def test_platform_differences(self):
        import msl
        comp = rd(os.path.join(ROOT, "examples/metal-wine-corpus/compute.metal"), "r"); lab = rd(os.path.join(ROOT, "examples/macos-lab/Resources/Lab.metal"), "r")
        m27, i27 = msl.to_text(comp, "macosx27", "c.metal"), msl.to_text(comp, "iphoneos27", "c.metal")
        self.assertIn("@air.wg.barrier(i32 2, i32 1)", m27); self.assertIn("@air.wg.barrier(i32 2, i32 5, i32 1)", i27)
        self.assertIn("air64_v29-apple-ios27.0.0", i27); self.assertIn("air64_v29-apple-tvos27.0.0", msl.to_text(comp, "appletvos27", "c.metal"))
        self.assertIn('!"float", ', msl.to_text(lab, "iphoneos27", "l.metal")); self.assertNotIn('!"float", ', msl.to_text(lab, "iphoneos", "l.metal").split("!llvm.module.flags")[1].split("lab_fill")[0] + "")

    def test_pack_multi_reproduces_apple_containers(self):
        for d in ("oracle-xcode26", "oracle-xcode27"):
            for f in sorted(os.listdir(os.path.join(self.A, d))):
                if not f.endswith(".metallib") or f.startswith("fconst"): continue
                b = rd(os.path.join(self.A, d, f)); p = metal.parse(b); fs = p.get("functions") or [p]
                plat = {0x81: "macosx", 0x82: "iphoneos", 0x83: "appletvos", 0x8b: "xros", 0x87: "iphonesimulator", 0x88: "appletvsimulator", 0x8c: "xrsimulator"}[p["os"]] + ("27" if p["os_version"] == 27 else "")
                self.assertEqual(metal.pack_multi([dict(name=x["name"], type=x["type"], bitcode=x["bitcode"], air=x["air"], lang=x["lang"]) for x in fs], plat), b, f"{d}/{f}")


class Native534(unittest.TestCase):
    """4.INIX-534: the bitcode writer (llir.py parses the text, bcw.py writes the module) with no Apple tool and no Wine."""
    def test_every_library_is_byte_equal_to_xcode(self):
        import bytes_534
        res = {**bytes_534.compare_532(), **bytes_534.compare_wide()}
        self.assertEqual(len(res), 208)
        self.assertEqual([k for k, v in res.items() if not v], [])

    def test_air_files_are_canonically_equal_to_xcodes(self):
        import cmp532
        for xv in ("26", "27"):
            for name, path in cmp532.SOURCES.items():
                src = rd(os.path.join(ROOT, path), "r")
                for p in ("macosx", "iphoneos"):
                    import msl
                    air, lib = msl.compile_library_native(src, p + ("27" if xv == "27" else ""), os.path.basename(path))
                    ora = rd(os.path.join(ROOT, f"docs/research/artifacts/inix-532/oracle-xcode{xv}/{name}-{p}.air"))
                    if HAVE_LLVM: self.assertEqual(cmp532.norm(metal.disasm(air)), cmp532.norm(metal.disasm(ora)), f"{xv} {name} {p}")

    def test_everything_else_is_refused(self):
        import bcw, llir, msl
        t = msl.to_text(rd(os.path.join(ROOT, "examples/macos-lab/Resources/Lab.metal"), "r"), "macosx", "l.metal")
        bad = {"switch": t.replace("  ret void\n}", "  switch i32 %2, label %1 [ ]\n}", 1), "an unknown attribute": t.replace("attributes #0 = { argmemonly", "attributes #0 = { bogusattr argmemonly", 1),
               "a type outside the subset": t.replace("float addrspace(1)*", "x86_fp80 addrspace(1)*", 1), "atomics": t.replace("  ret void\n}", "  %9 = atomicrmw add i32* null, i32 1 seq_cst\n  ret void\n}", 1),
               "an unknown metadata kind": t.replace("!tbaa !", "!bogus !", 1), "inline assembly": t.replace("  ret void\n}", '  call void asm "nop", ""()\n  ret void\n}', 1)}
        for why, text in bad.items():
            with self.assertRaises(metal.Unsupported, msg=why): bcw.module_bitcode(text, "lab_fill", "1")

    def test_no_apple_tool_is_started(self):
        import msl, subprocess
        old = subprocess.run
        subprocess.run = lambda *a, **k: self.fail("a subprocess was started")
        try: msl.compile_library_native(rd(os.path.join(ROOT, "examples/metal-wine-corpus/render.metal"), "r"), "iphoneos27", "r.metal")
        finally: subprocess.run = old


class Native547(unittest.TestCase):
    """4.INIX-547: the reflection section of a driver library (`metal -o`, Swift Build's default.metallib) written with no Apple tool."""
    def test_corpus_driver_libraries_are_byte_equal(self):
        import bytes_547
        for xv in ("26", "27"):
            res = bytes_547.corpus(xv)
            self.assertEqual(len(res), 70, xv)
            self.assertEqual([k for k, v in res.items() if v is not True], [], f"Xcode {xv}")

    @unittest.skipUnless(HAVE_LLVM, "llvm-as/llvm-dis not installed")
    def test_reflection_of_every_oracle_function(self):
        import bytes_547
        n = 0
        for xv in ("26", "27"):
            for k, v in bytes_547.reflection(xv).items():
                for i, r in enumerate(v["functions"]):
                    n += 1
                    self.assertIs(r, True, f"Xcode {xv} {k} function {i}")
                if v["file"] is False: self.assertIn("vattrs", k, "the layer tag of a vertex function is the one file not reproduced")
        self.assertGreaterEqual(n, 554)

    def test_everything_else_is_refused(self):
        import reflect
        t = "!air.kernel = !{!1}\n!1 = !{ptr @f, !2, !3}\n!2 = !{}\n!3 = !{!4}\n!4 = !{i32 0, !\"air.bogus_kind\", !\"air.arg_name\", !\"x\"}\n"
        with self.assertRaises(reflect.Unsupported): reflect.reflect_function(t, "f")
        with self.assertRaises(reflect.Unsupported): reflect.reflect_function(t, "g")


class WideMetal(unittest.TestCase):
    """4.INIX-127: the Linux front end must reproduce Apple's AIR (canonical form) and metallib for every kernel that has oracle output."""
    @unittest.skipUnless(HAVE_LLVM, "llvm-as/llvm-dis not installed")
    def test_kernels_match_metal(self):
        names = stems(f"{WIDE}/metal", ".metal"); self.assertGreaterEqual(len(names), 9)
        for n in names:
            src = rd(f"{WIDE}/metal/{n}.metal", "r")
            for plat in ("macosx", "iphoneos"):
                if not os.path.exists(f"{WORA}/metal/{n}-{plat}.air"): self.fail(f"{n}: no metal oracle output")
                air, lib = metal.compile_msl(src, plat, n + ".metal", writer=WRITERS[-1])  # Apple's writer when Wine is there, else the host one
                self.assertEqual(metal.canon_ll(metal.disasm(air)), metal.canon_ll(metal.disasm(rd(f"{WORA}/metal/{n}-{plat}.air"))), f"{n} {plat} air")
                mine, ora = metal.parse(lib), metal.parse(rd(f"{WORA}/metal/{n}-{plat}.metallib"))
                self.assertTrue(mine["hash_ok"] and mine["size_ok"])
                if WRITERS[-1] == "apple": self.assertTrue(lib == rd(f"{WORA}/metal/{n}-{plat}.metallib"), f"{n} {plat}: not byte-equal to Xcode's library")  # 4.INIX-414
                self.assertEqual(metal.canon_ll(metal.disasm(mine["bitcode"])), metal.canon_ll(metal.disasm(ora["bitcode"])), f"{n} {plat} lib")
                for k in ("platform_word", "lib", "file_type", "os", "os_version", "name", "type", "air", "lang"): self.assertEqual(mine[k], ora[k], f"{n} {k}")

    def test_unseen_kernels_rejected(self):
        src = rd(f"{WIDE}/metal/sub_arrays.metal", "r")
        for bad in (src.replace("a[i] - b[i]", "a[i] % b[i]"), src.replace("float", "double"), src.replace("device const float *b [[buffer(1)]],", "device const half *b [[buffer(1)]],"),
                    src.replace("out[i] = a[i] - b[i];", "out[i] = a[i] - b[i]; out[i] = 0;"), src.replace("uint i", "uint2 i")):
            with self.assertRaises(metal.Unsupported, msg=bad): metal.msl_to_air_ll(bad)

    def test_small_integer_division_rejected(self):
        with self.assertRaises(metal.Unsupported): metal.msl_to_air_ll(rd(f"{WIDE}/metal/sub_arrays.metal", "r").replace("float", "short").replace("-", "/"))


class General540(unittest.TestCase):
    """4.INIX-540: the general MSL lowering (mslpp, mslast, mslsema, gen, girb) on the pinned real-project corpus: every file it compiles is byte-equal to Xcode 26.0 and 27.0, the rest are refused."""
    def oracle(self):
        d = {}
        for l in rd(os.path.join(ROOT, "docs/research/artifacts/inix-540/oracle-sha256.txt"), "r").splitlines():
            xv, path, plat, sha = l.split(); d[(xv, path, plat)] = sha
        return d

    def test_compiled_files_are_byte_equal_to_xcode_26_and_27(self):
        import gen, corpus540, hashlib
        ora = self.oracle(); n = 0
        for proj, rel, path in corpus540.files():
            try: gen.compile_native(path, "macosx", [os.path.dirname(path)] + corpus540.include_dirs(proj))
            except metal.Unsupported: continue
            n += 1
            for xv in ("26", "27"):
                for plat in ("macosx", "iphoneos"):
                    _, lib = gen.compile_native(path, plat + (xv if xv == "27" else ""), [os.path.dirname(path)] + corpus540.include_dirs(proj))
                    self.assertEqual(hashlib.sha256(lib).hexdigest(), ora[(xv, f"{proj}/{rel}", plat)], f"{proj}/{rel} {plat} xcode {xv}")
        self.assertGreaterEqual(n, 23)

    def test_coverage_is_recorded(self):
        import json
        after = json.load(open(os.path.join(ROOT, "docs/research/artifacts/inix-540/after.json")))["summary"]
        before = json.load(open(os.path.join(ROOT, "docs/research/artifacts/inix-540/before.json")))["summary"]
        self.assertEqual(before.get("compiled", 0), 0)
        self.assertGreaterEqual(after["compiled"], 23)

    def test_unverified_sources_and_features_are_refused(self):
        import gen, tempfile
        src = rd(os.path.join(ROOT, "examples/metal-real-corpus/GPUImage3/Sources/GPUImage/Operations/ColorInversion.metal"), "r")
        with tempfile.TemporaryDirectory() as d:
            for why, text in (("changed source", src.replace("1.0", "0.5")), ("matrices", src.replace("half4 textureColor", "float4x4 m; half4 textureColor")), ("a template", "template <typename T> T f(T x) { return x; }\n" + src)):
                p = os.path.join(d, "x.metal"); open(p, "w").write(text)
                with self.assertRaises(Exception, msg=why) as cm: gen.compile_native(p)
                self.assertTrue(isinstance(cm.exception, metal.Unsupported) or type(cm.exception).__name__ == "ParseError", why)


class CoreDataExtendedSupport(unittest.TestCase):
    """Offline deterministic Linux regression tests for the 8 CoreData features enabled for mo-joavlk."""

    def _compile_xml(self, body, attrs='minimumToolsVersion="Automatic" lastSavedToolsVersion="24000"'):
        xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<model type="com.apple.IDECoreDataModeler.DataModel" documentVersion="1.0" {attrs} '
            'systemVersion="25A" sourceLanguage="Swift" userDefinedModelVersionIdentifier="v1">'
            f'{body}</model>'
        )
        with tmp() as t:
            src = os.path.join(t, "M.xcdatamodeld")
            os.makedirs(os.path.join(src, "M.xcdatamodel"))
            wr(os.path.join(src, "M.xcdatamodel", "contents"), xml)
            wr(os.path.join(src, ".xccurrentversion"), plistlib.dumps({"_XCCurrentVersionName": "M.xcdatamodel"}).decode())
            out = os.path.join(t, "M.momd")
            coredata.compile_xcdatamodeld(src, out, source_dir="/offline/M.xcdatamodeld", strict_omo=True)
            return rd(f"{out}/M.mom"), rd(f"{out}/M.omo"), rd(f"{out}/VersionInfo.plist")

    def test_1_unmeasured_subentity_order_refused(self):
        body = (
            '<entity name="Root" representedClassName="Root"/>'
            '<entity name="Zebra" representedClassName="Zebra" parentEntity="Root"/>'
            '<entity name="Alpha" representedClassName="Alpha" parentEntity="Root"/>'
            '<entity name="Mid" representedClassName="Mid" parentEntity="Alpha"/>'
        )
        with self.assertRaises(coredata.Unsupported):
            self._compile_xml(body)

    def test_2_legacy_tools_indexes(self):
        body = (
            '<entity name="Item" representedClassName="Item">'
            '<attribute name="code" optional="YES" attributeType="String" indexed="YES"/>'
            '<attribute name="name" optional="YES" attributeType="String"/>'
            '<compoundIndexes><compoundIndex><index value="code"/><index value="name"/></compoundIndex></compoundIndexes>'
            '</entity>'
        )
        with self.assertRaises(coredata.Unsupported):
            self._compile_xml(body, attrs='minimumToolsVersion="Xcode 7.0" lastSavedToolsVersion="10117"')
        mom, omo, _ = self._compile_xml(body)
        self.assertIn(b"byCodeIndex", mom)
        self.assertIn(b"compoundIndex", omo)

    def test_3_attribute_userinfo_and_defaults(self):
        import base64
        b64 = base64.b64encode(b"hello").decode()
        body = (
            '<entity name="Rich" representedClassName="Rich">'
            '<attribute name="dec" optional="YES" attributeType="Decimal" defaultValueString="12.34">'
            '<userInfo><entry key="note" value="price"/></userInfo>'
            '</attribute>'
            '<attribute name="dt" optional="YES" attributeType="Date" defaultDateTimeInterval="123456.5"/>'
            f'<attribute name="bin" optional="YES" attributeType="Binary" defaultValueString="{b64}"/>'
            '<attribute name="uid" optional="YES" attributeType="UUID" defaultValueString="00000000-0000-0000-0000-000000000001"/>'
            '<attribute name="uri" optional="YES" attributeType="URI" defaultValueString="https://example.com"/>'
            '</entity>'
        )
        mom, omo, _ = self._compile_xml(body)
        objs = plistlib.loads(mom)["$objects"]
        self.assertIn("note", objs)
        self.assertIn("https://example.com", objs)
        self.assertTrue(any(isinstance(o, dict) and "NS.uuidbytes" in o for o in objs))
        self.assertTrue(any(isinstance(o, dict) and "NS.time" in o for o in objs))
        self.assertGreater(len(omo), 64)

    def test_3_default_validation_edge_cases(self):
        digits38 = "12345678901234567890123456789012345678"
        fields = coredata._decimal_fields(digits38)
        self.assertEqual(int.from_bytes(fields["NS.mantissa"].v, "little"), int(digits38))
        self.assertEqual(fields["NS.exponent"], 0)
        with self.assertRaises(coredata.Unsupported):
            coredata._decimal_fields("1E400000")
        with self.assertRaises(coredata.Unsupported):
            coredata._decimal_fields("NaN")
        with self.assertRaises(coredata.Unsupported):
            coredata.default_value({"type": "Binary", "default": "not base64!", "date_default": None})
        for bad_date in ("nan", "inf", "-inf"):
            with self.assertRaises(coredata.Unsupported):
                coredata.default_value({"type": "Date", "default": bad_date, "date_default": None})
            with self.assertRaises(coredata.Unsupported):
                coredata.default_value({"type": "Date", "default": None, "date_default": bad_date})

    def test_4_non_ascii_fetch_predicate_matches_momc_refusal(self):
        body = (
            '<entity name="Book" representedClassName="Book">'
            '<attribute name="caf\u00e9" optional="YES" attributeType="String"/>'
            '</entity>'
            '<fetchRequest name="FindCafe" entity="Book" predicateString="caf\u00e9 == &quot;latte&quot;"/>'
        )
        with tmp() as t:
            p = os.path.join(t, "contents")
            wr(p, f'<model type="com.apple.IDECoreDataModeler.DataModel">{body}</model>')
            m = coredata.parse_model(p)
            with self.assertRaises(coredata.Unsupported):
                coredata.check_momc_accepts(m)

    def test_5_inferred_mapping_add_and_remove_entities(self):
        with tmp() as t:
            s_xml = os.path.join(t, "s.xml")
            d_xml = os.path.join(t, "d.xml")
            wr(s_xml, '<model type="com.apple.IDECoreDataModeler.DataModel"><entity name="Keep" representedClassName="Keep"/><entity name="Gone" representedClassName="Gone"/></model>')
            wr(d_xml, '<model type="com.apple.IDECoreDataModeler.DataModel"><entity name="Keep" representedClassName="Keep"/><entity name="NewEnt" representedClassName="NewEnt"/></model>')
            cdm = coredata.infer_mapping(s_xml, d_xml)
            self.assertIn(b"IEM_Copy_Keep", cdm)
            self.assertIn(b"IEM_Add_NewEnt", cdm)
            self.assertIn(b"IEM_Remove_Gone", cdm)

    def test_6_mapc_xml_policy_filter_and_custom_expression(self):
        import base64
        expr = base64.b64encode(coredata.archive(coredata.Obj("NSConstantValueExpression", {"NSConstantValue": "fallback", "NSExpressionType": 0}))).decode()
        xml = f'''<database name="test">
            <object type="XDDEVMAPPINGMODEL" id="z101"/>
            <object type="XDDEVENTITYMAPPING" id="z102">
                <attribute name="name" type="string">ItemToItem</attribute>
                <attribute name="sourcename" type="string">Item</attribute>
                <attribute name="destinationname" type="string">Item</attribute>
                <attribute name="migrationpolicyclassname" type="string">.CustomPolicy</attribute>
                <attribute name="sourcefilterpredicatestring" type="string">active == 1</attribute>
                <relationship name="attributemappings" type="0/0" destination="XDDEVATTRIBUTEMAPPING" idrefs="z103"/>
            </object>
            <object type="XDDEVATTRIBUTEMAPPING" id="z103">
                <attribute name="name" type="string">title</attribute>
                <attribute name="valueexpressiondata" type="binary">{expr}</attribute>
            </object>
        </database>'''
        with tmp() as t:
            p = os.path.join(t, "xcmapping.xml")
            wr(p, xml)
            with self.assertRaises(coredata.Unsupported):
                coredata.compile_mapping_model(p)
            cdm = coredata.compile_mapping_model(p, module="MyApp")
            self.assertIn(b"MyApp.CustomPolicy", cdm)
            self.assertIn(b"active == 1", cdm)
            self.assertIn(b"fallback", cdm)

    def test_decode_expression_null_dict_cycle_and_dag(self):
        UID = plistlib.UID
        def dump_arch(objs, root=1):
            return plistlib.dumps({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": UID(root)}, "$objects": objs}, fmt=plistlib.FMT_BINARY)
        # "$null" maps to None
        self.assertIsNone(coredata._decode_expression(dump_arch(["$null"], root=0)))
        # NS.keys checked before NS.objects preserves dictionary keys
        d_arch = dump_arch(["$null", {"NS.keys": [UID(2)], "NS.objects": [UID(3)], "$class": UID(4)}, "k1", "v1", {"$classname": "NSDictionary"}])
        decoded = coredata._decode_expression(d_arch)
        self.assertIsInstance(decoded, coredata.Obj)
        self.assertEqual(decoded.kind, "dict")
        self.assertEqual(decoded.fields, [("k1", "v1")])
        # Self-referencing cycle raises Unsupported
        cyc_arch = dump_arch(["$null", {"NS.objects": [UID(1)], "$class": UID(2)}, {"$classname": "NSArray"}])
        with self.assertRaises(coredata.Unsupported):
            coredata._decode_expression(cyc_arch)
        # Deep shared-UID DAG (2^24 leaf paths without memoization) decodes fast via memoization
        objs = ["$null"]
        cls_uid = UID(26)
        for i in range(1, 25):
            objs.append({"NS.objects": [UID(i + 1), UID(i + 1)], "$class": cls_uid})
        objs.append("leaf")
        objs.append({"$classname": "NSArray"})
        dag_decoded = coredata._decode_expression(dump_arch(objs))
        self.assertIsInstance(dag_decoded, coredata.Obj)
        self.assertEqual(dag_decoded.kind, "list")
        self.assertEqual(len(dag_decoded.fields), 2)

    def test_mapc_embedded_model_and_userinfo_validation(self):
        import base64
        # Undecodable embedded model raises Unsupported
        with self.assertRaises(coredata.Unsupported):
            coredata._decode_embedded_model(b"not a model archive")
        # Legacy XML pair without property mappings/policy/filter does not fail on entity lacking representedClassName
        bad_ent_xml = base64.b64encode(b'<model type="com.apple.IDECoreDataModeler.DataModel"><entity name="NoClass"/></model>').decode()
        xml = f'''<database name="test">
            <object type="XDDEVMAPPINGMODEL" id="z101">
                <attribute name="sourcemodeldata" type="binary">{bad_ent_xml}</attribute>
                <attribute name="destinationmodeldata" type="binary">{bad_ent_xml}</attribute>
            </object>
            <object type="XDDEVENTITYMAPPING" id="z102">
                <attribute name="name" type="string">E</attribute>
                <attribute name="sourcename" type="string">NoClass</attribute>
                <attribute name="destinationname" type="string">NoClass</attribute>
            </object>
        </database>'''
        with tmp() as t:
            p = os.path.join(t, "xcmapping.xml")
            wr(p, xml)
            self.assertIsInstance(coredata.compile_mapping_model(p), bytes)
            # Attribute userInfo <entry> missing key attribute raises Unsupported
            bad_ui = os.path.join(t, "contents")
            wr(bad_ui, '<model type="com.apple.IDECoreDataModeler.DataModel"><entity name="A" representedClassName="A"><attribute name="x" attributeType="String"><userInfo><entry value="v"/></userInfo></attribute></entity></model>')
            with self.assertRaises(coredata.Unsupported):
                coredata.parse_model(bad_ui)

    def test_decimal_38_digit_parity_and_refusals(self):
        digits35 = "12345678901234567890123456789012345"
        mom_fields = coredata._decimal_fields(digits35)
        self.assertEqual(int.from_bytes(mom_fields["NS.mantissa"].v, "little"), int(digits35))
        self.assertEqual(coredata._decimal_string(digits35), digits35)
        # .mom and .omo agree on a 35-digit decimal without rounding to 28 digits
        xml = f'<model type="com.apple.IDECoreDataModeler.DataModel"><entity name="Item" representedClassName="Item"><attribute name="amt" attributeType="Decimal" defaultValueString="{digits35}"/></entity></model>'
        with tmp() as t:
            p = os.path.join(t, "contents")
            wr(p, xml)
            m = coredata.parse_model(p)
            omo = coredata.omo_bytes(m, coredata.model_hashes(m), coredata.archive_string)
            self.assertIn(digits35.encode("utf-8"), omo)
        # >38 significant digits, huge overflow and underflow raise Unsupported cleanly
        for bad in ("123456789012345678901234567890123456789", "1E9999999", "1E-9999999"):
            with self.assertRaises(coredata.Unsupported, msg=bad):
                coredata._decimal_fields(bad)
            with self.assertRaises(coredata.Unsupported, msg=bad):
                coredata._decimal_string(bad)

    def test_malformed_uuid_and_inline_list_expression_raise_unsupported(self):
        with self.assertRaises(coredata.Unsupported):
            coredata.default_value({"type": "UUID", "default": "not-a-uuid", "date_default": None})
        with self.assertRaises(coredata.Unsupported):
            coredata._parse_uuid_default("not-a-uuid")
        xml = '<model type="com.apple.IDECoreDataModeler.DataModel"><entity name="Item" representedClassName="Item"><attribute name="uid" attributeType="UUID" defaultValueString="not-a-uuid"/></entity></model>'
        with tmp() as t:
            p = os.path.join(t, "contents")
            wr(p, xml)
            m = coredata.parse_model(p)
            with self.assertRaises(coredata.Unsupported):
                coredata.omo_bytes(m, coredata.model_hashes(m), coredata.archive_string)
        UID = plistlib.UID
        inline_list_arch = plistlib.dumps({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": UID(1)}, "$objects": ["$null", ["a", "b"]]}, fmt=plistlib.FMT_BINARY)
        with self.assertRaises(coredata.Unsupported):
            coredata._decode_expression(inline_list_arch)
        # mapc.py stand-in exits non-zero and writes no output file for inline list NSExpression
        import base64, subprocess
        expr = base64.b64encode(inline_list_arch).decode()
        map_xml = f'''<database name="test">
            <object type="XDDEVMAPPINGMODEL" id="z101"/>
            <object type="XDDEVENTITYMAPPING" id="z102">
                <attribute name="name" type="string">E</attribute>
                <attribute name="sourcename" type="string">Item</attribute>
                <attribute name="destinationname" type="string">Item</attribute>
                <relationship name="attributemappings" type="0/0" destination="XDDEVATTRIBUTEMAPPING" idrefs="z103"/>
            </object>
            <object type="XDDEVATTRIBUTEMAPPING" id="z103">
                <attribute name="name" type="string">title</attribute>
                <attribute name="valueexpressiondata" type="binary">{expr}</attribute>
            </object>
        </database>'''
        with tmp() as t:
            pkg = os.path.join(t, "M.xcmappingmodel")
            os.makedirs(pkg)
            wr(os.path.join(pkg, "xcmapping.xml"), map_xml)
            out = os.path.join(t, "out.cdm")
            mapc_py = os.path.join(HERE, "../swiftbuild/standins/mapc.py")
            r = subprocess.run([sys.executable, "-I", mapc_py, pkg, out], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertNotIn("AttributeError", r.stderr)
            self.assertFalse(os.path.exists(out))

    def test_7_oversized_dict_over_4543(self):
        for pair in ((11959, 7391), (19447, 12019), (31231, 19302), (50683, 31324), (81919, 50629), (132607, 81956), (214519, 132580)):
            self.assertIn(pair, coredata.DICT_SIZES)
        keys = [f"key_{i}" for i in range(5200)]
        out1 = coredata.dict_order(keys)
        out2 = coredata.dict_order_sized(keys, 0)
        self.assertEqual(len(out1), 5200)
        self.assertEqual(set(out1), set(keys))
        self.assertEqual(out1, out2)

    def test_8_forward_xcode_version_env(self):
        import subprocess
        for ver, want_xv, want_tv in (("28", 280000, 25249.0), ("28.3", 280300, 25249.0), ("29.1.2", 290102, 25249.0)):
            r = subprocess.run(
                [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {HERE!r}); import coredata; assert coredata.XCODE_VERSION == {want_xv} and coredata.TOOL_VERSION == {want_tv}"],
                env={**os.environ, "INIX_COREDATA_XCODE": ver}, capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, f"{ver}: {r.stdout}{r.stderr}")

    def test_duplicate_nfc_names_still_refused(self):
        with self.assertRaises(coredata.Unsupported):
            coredata.nsort(["Caf\u00e9", "Cafe\u0301"])


class Xcode273Metal(unittest.TestCase):
    def test_metal_macosx_27_3_parity(self):
        import hashlib
        import subprocess
        p = metal.PLATFORM["macosx27.3"]
        self.assertEqual(p["word"], 0x8001)
        self.assertEqual(p["os"], 0x81)
        self.assertEqual(p["triple"], "air64_v29-apple-macosx27.3.0")
        self.assertEqual(p["air"], (2, 9))
        self.assertEqual(p["lang"], (4, 1))
        self.assertEqual(p["osver"], 27 | (3 << 16))
        self.assertEqual(p["sdk"], 27)
        self.assertEqual(p["sdk_minor"], 3)
        self.assertEqual(p["ident"], "Apple metal version 32023.928 (metalfe-32023.928.1)")
        self.assertEqual(p["xver"], b"32023.928.1")
        shader = os.path.join(ROOT, "apps/inix-parity-runner/Resources/fixtures/Shader.metal")
        with tmp() as t:
            out = os.path.join(t, "Shader.metallib")
            r = subprocess.run(
                [sys.executable, "-I", os.path.join(HERE, "msl.py"), "compile", shader, out, "macosx27.3"],
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(
                hashlib.sha256(rd(out)).hexdigest(),
                "1bb0ba674398e73ab7020c77963b7b61d5dacd1d7db2ea4090224a3ea39066cf",
            )


def _tests(suite):
    for t in suite:
        yield from _tests(t) if isinstance(t, unittest.TestSuite) else [t]


if __name__ == "__main__":
    # 13.INIX-905: `--skip=Class.test_name` (repeatable) runs every test except the named ones, so CI can run the slowest tests as their own cells and
    # every other test as one more cell. A name that matches no test is an error, so a renamed test cannot drop out unseen. Other arguments are unittest's.
    skip = [a[7:] for a in sys.argv[1:] if a.startswith("--skip=")]
    if skip:
        if any(not a.startswith("--skip=") and a != "-v" for a in sys.argv[1:]):
            sys.exit("--skip=NAME cannot be combined with test names")
        ts = list(_tests(unittest.defaultTestLoader.loadTestsFromModule(sys.modules["__main__"])))
        gone = [s for s in skip if not any(x.id().endswith("." + s) for x in ts)]
        if gone:
            sys.exit(f"--skip: no such test: {', '.join(gone)}")
        suite = unittest.TestSuite(x for x in ts if not any(x.id().endswith("." + s) for s in skip))
        sys.exit(0 if unittest.TextTestRunner(verbosity=2 if "-v" in sys.argv else 1).run(suite).wasSuccessful() else 1)
    unittest.main(argv=[sys.argv[0]] + [a for a in sys.argv[1:] if a != "-v"], verbosity=2 if "-v" in sys.argv else 1)
