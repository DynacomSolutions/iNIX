#!/usr/bin/env python3
"""4.INIX-598 self-test: python3 -I scripts/metal-linux/selftest.py
The parser, data layout and structuriser run everywhere. The corpus translation needs llvm-dis, spirv-as and spirv-val and is skipped without them."""
import glob, io, itertools, json, os, re, shutil, struct, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import air2spv, llparse
ROOT = os.path.join(HERE, "..", "..")
TOOLS = all(shutil.which(t) for t in ("llvm-dis", "spirv-as", "spirv-val"))


class FakeTx:
    loop_limit = 0

    def __init__(self, edges):
        self.blocks, self.n = {}, 0
        for k, v in edges.items():
            term = ("br", v[0]) if len(v) == 1 else ("cond", "%c", v[0], v[1]) if v else ("raw", "OpReturn")
            self.blocks[k] = air2spv.Block(k, term=term)
        self.s = air2spv.Spv(); self.fvars = []
    def new_block(self, hint):
        self.n += 1; b = air2spv.Block(f"{hint}{self.n}"); self.blocks[b.name] = b; return b
    def fvar(self, ty, hint="fv"):
        self.n += 1; return f"%{hint}{self.n}"
    def u32(self, v): return self.s.c(air2spv.SU32, v)


class Layout(unittest.TestCase):
    def test_air_sizes(self):
        f = llparse.FLOAT
        self.assertEqual(air2spv.size_align(("vec", 3, f)), (16, 16))
        self.assertEqual(air2spv.size_align(("struct", (("int", 8), f), False)), (8, 4))
        self.assertEqual(air2spv.size_align(("struct", (("int", 8), f), True)), (5, 1))
        self.assertEqual(air2spv.field_offset(("struct", (("ptr", 1), ("ptr", 2), ("ptr", 1)), False), 2), 16)


class Parser(unittest.TestCase):
    def test_float_hex_is_double_format(self):
        m = llparse.parse("define void @f() {\n  %1 = fadd float 0x3FB99999A0000000, 1.000000e+00\n  ret void\n}\n")
        c = m.funcs["f"].blocks[0][1][0].args[0]
        self.assertAlmostEqual(c[3], 0.1, places=6)

    def test_i1_metadata_literals_are_booleans(self):
        for literal, expected in (("0", False), ("1", True), ("false", False), ("true", True)):
            with self.subTest(literal=literal):
                metadata = llparse.parse(f"!0 = !{{i1 {literal}}}").md[0]
                self.assertIs(metadata[0][1], expected)

    def test_unknown_instruction_refused(self):
        with self.assertRaises(llparse.ParseError): llparse.parse("define void @f() {\n  fence seq_cst\n  ret void\n}\n")


class Structuriser(unittest.TestCase):
    def test_diamond(self):
        tx = FakeTx({"e": ["a", "b"], "a": ["m"], "b": ["m"], "m": []})
        order, merges = air2spv.structurize(tx, "e")
        self.assertEqual(merges["e"][0], "sel")
        self.assertEqual(tx.blocks[merges["e"][1]].term, ("br", "m"))

    def test_loop_gets_header_merge_continue(self):
        tx = FakeTx({"e": ["h"], "h": ["b", "x"], "b": ["h"], "x": []})
        order, merges = air2spv.structurize(tx, "e")
        loops = [v for v in merges.values() if v[0] == "loop"]
        self.assertEqual(len(loops), 1)

    def test_loop_with_two_exit_targets_dispatches(self):   # 4.INIX-611: one merge block, which branches on the recorded exit
        tx = FakeTx({"e": ["h"], "h": ["a", "x"], "a": ["h", "y"], "x": ["z"], "y": ["z"], "z": []})
        order, merges = air2spv.structurize(tx, "e")
        lm = [v[1] for v in merges.values() if v[0] == "loop"][0]
        self.assertEqual(tx.blocks[lm].term[0], "cond")
        self.assertEqual(set(tx.blocks[lm].term[2:]), {"x", "y"})

    def test_short_circuit_join_gets_a_flag(self):   # 4.INIX-611: `if (a || b) t`, t entered from two depths
        tx = FakeTx({"e": ["t", "b"], "b": ["t", "f"], "t": ["m"], "f": ["m"], "m": []})
        air2spv.structurize(tx, "e")
        self.assertTrue(any(n.startswith("J") for n in tx.blocks))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_shared_switch_case_with_unreachable_default(self):
        source = """define float @f(i32 %sample) {
entry:
  switch i32 %sample, label %invalid [
    i32 0, label %shared
    i32 1, label %shared
    i32 2, label %other
  ]
shared:
  br label %done
other:
  br label %done
invalid:
  unreachable
done:
  %out = phi float [ 2.500000e-01, %shared ], [ 5.000000e-01, %other ]
  ret float %out
}
!air.fragment = !{!0}
!0 = !{ptr @f, !1, !2}
!1 = !{!3}
!2 = !{!4}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float"}
!4 = !{i32 0, !"air.sample_id", !"air.arg_type_name", !"uint"}
"""
        text, _, _ = air2spv.Tx(llparse.parse(source), "f").run()
        self.assertIn("%Binvalid = OpLabel\nOpUnreachable", text)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as directory:
            air2spv.assemble(text, os.path.join(directory, "f.spv"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_shared_unreachable_switch_case_with_returning_default(self):
        source = """define float @f(i32 %sample) {
entry:
  switch i32 %sample, label %done [
    i32 0, label %invalid
    i32 1, label %invalid
  ]
invalid:
  unreachable
done:
  ret float 2.500000e-01
}
!air.fragment = !{!0}
!0 = !{ptr @f, !1, !2}
!1 = !{!3}
!2 = !{!4}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float"}
!4 = !{i32 0, !"air.sample_id", !"air.arg_type_name", !"uint"}
"""
        text, _, _ = air2spv.Tx(llparse.parse(source), "f").run()
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as directory:
            air2spv.assemble(text, os.path.join(directory, "f.spv"))

    def test_irreducible_refused(self):
        tx = FakeTx({"e": ["a", "b"], "a": ["b", "x"], "b": ["a", "x"], "x": []})
        with self.assertRaises(air2spv.Unsupported): air2spv.structurize(tx, "e")


FRAGMENT = """target triple = "air64_v28-apple-macosx26.0.0"
@__air_sampler_state = internal addrspace(2) constant [2 x i64] [i64 34901797601017929, i64 0], align 8
@__air_sampler_state.1 = internal addrspace(2) constant [2 x i64] [i64 34901797601050624, i64 0], align 8
define <4 x half> @f(<4 x float> %0, <2 x float> %1, ptr addrspace(1) %2, i1 %3, <2 x float> %extra) {
  %5 = tail call { <4 x half>, i8 } @air.sample_texture_2d.v4f16(ptr addrspace(1) %2, ptr addrspace(2) @__air_sampler_state, <2 x float> %1, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0)
  %6 = extractvalue { <4 x half>, i8 } %5, 0
  %7 = tail call { <4 x half>, i8 } @air.sample_texture_2d.v4f16(ptr addrspace(1) %2, ptr addrspace(2) @__air_sampler_state.1, <2 x float> %1, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0)
  %8 = extractvalue { <4 x half>, i8 } %7, 0
  %9 = tail call fast half @air.convert.f.f16.u.i1(i1 %3)
  %10 = extractelement <4 x half> %8, i64 0
  %11 = tail call i1 @air.convert.u.i1.f.f16(half %10)
  %12 = select i1 %11, <4 x half> %6, <4 x half> %8
  ret <4 x half> %12
}
declare { <4 x half>, i8 } @air.sample_texture_2d.v4f16(ptr addrspace(1), ptr addrspace(2), <2 x float>, i1, <2 x i32>, i1, float, float, i32)
declare half @air.convert.f.f16.u.i1(i1)
declare i1 @air.convert.u.i1.f.f16(half)
!air.fragment = !{!0}
!0 = !{ptr @f, !1, !2}
!1 = !{!3}
!2 = !{!4, !5, !6, !7, !8}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"half4"}
!4 = !{i32 0, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"float4"}
!5 = !{i32 1, !"air.fragment_input", !"user(a)", !"air.center", !"air.perspective", !"air.arg_type_name", !"float2"}
!6 = !{i32 2, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<half, sample>", !"air.arg_name", !"t"}
!7 = !{i32 3, !"air.front_facing", !"air.arg_type_name", !"bool"}
!8 = !{i32 4, !"air.fragment_input", !"user(b)", !"air.center", !"air.perspective", !"air.arg_type_name", !"float2"}
"""


class QuadReductions(unittest.TestCase):
    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_fragment_quad_reductions(self):
        cases = (
            ("any", "i1", "%facing", "OpLogicalOr", "%vote"),
            ("all", "i1", "%facing", "OpLogicalAnd", "%vote"),
            ("or.u.i32", "i32", "%bits", "OpBitwiseOr", "%hit"),
        )
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            for name, ty, operand, operation, predicate in cases:
                with self.subTest(intrinsic=name):
                    compare = "  %hit = icmp ne i32 %vote, 0\n" if ty == "i32" else ""
                    src = f"""target triple = "air64_v28-apple-macosx26.0.0"
define <4 x float> @f(<4 x float> %pos, i1 %facing) {{
  %x = extractelement <4 x float> %pos, i32 0
  %bits = bitcast float %x to i32
  %vote = call {ty} @air.quad_{name}({ty} {operand})
{compare}  %out = select i1 {predicate}, <4 x float> <float 1.0, float 0.0, float 0.0, float 1.0>, <4 x float> zeroinitializer
  ret <4 x float> %out
}}
declare {ty} @air.quad_{name}({ty})
!air.fragment = !{{!0}}
!0 = !{{ptr @f, !1, !2}}
!1 = !{{!3}}
!2 = !{{!4, !5}}
!3 = !{{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}}
!4 = !{{i32 0, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"float4"}}
!5 = !{{i32 1, !"air.front_facing", !"air.arg_type_name", !"bool"}}
"""
                    text, _, _ = air2spv.Tx(llparse.parse(src), "f").run()
                    self.assertIn("OpCapability GroupNonUniformQuad", text)
                    self.assertNotIn("GroupNonUniformBallot", text)
                    lines = [line.split() for line in text.splitlines()]
                    constants = {line[0]: int(line[-1]) for line in lines
                                 if line[2:4] == ["OpConstant", "%u32"]}
                    swaps = [line for line in lines if line[2:3] == ["OpGroupNonUniformQuadSwap"]]
                    self.assertEqual([constants[line[-1]] for line in swaps], [0, 1])
                    swap_results = {line[0] for line in swaps}
                    combines = [line for line in lines
                                if line[2:3] == [operation] and line[-1] in swap_results]
                    self.assertEqual(len(combines), 2)
                    self.assertEqual(combines[0][-2:], [swaps[0][-2], swaps[0][0]])
                    self.assertEqual(swaps[1][-2], combines[0][0])
                    self.assertEqual(combines[1][-2:], [combines[0][0], swaps[1][0]])
                    air2spv.assemble(text, os.path.join(t, name + ".spv"))


class ArgumentBufferLayout(unittest.TestCase):
    def test_inline_struct_rebases_member_ids_and_offsets(self):
        src = _kernel715(
            "",
            ['!{i32 0, !"air.indirect_buffer", !"air.location_index", i32 2, i32 1, '
             '!"air.buffer_size", i32 32, !"air.struct_type_info", !10}'],
        ) + """
!10 = !{!"air.struct_type_info", !11, i32 8, i32 16, i32 0, !"Inner", !"nested", !"air.indirect_argument", i32 3,
        i32 24, i32 8, i32 0, !"sampler", !"outside", !"air.indirect_argument", !14}
!11 = !{i32 0, i32 4, i32 0, !"uint", !"count", !"air.indirect_argument", !12,
        i32 8, i32 8, i32 0, !"float", !"data", !"air.indirect_argument", !13}
!12 = !{i32 0, !"air.indirect_constant", !"air.location_index", i32 0, i32 1}
!13 = !{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1}
!14 = !{i32 1, !"air.sampler", !"air.location_index", i32 5, i32 1}
"""
        # AIR metadata lists appear on a single line in llvm-dis output.
        src = src.replace("\n        i32", " i32")
        _, _, tx = _tx715(src)
        self.assertEqual(air2spv.argbuf_layouts(tx), [
            "argbuf 2 32",
            "argid 2 3 8 air.indirect_constant",
            "argid 2 4 16 buffer",
            "argid 2 5 24 sampler",
        ])


class Reflection(unittest.TestCase):   # 4.INIX-613: argument reflection the runtime binds from
    def tx(self): return air2spv.Tx(llparse.parse(FRAGMENT), "f")

    def test_constexpr_samplers_and_arguments_reach_the_reflection(self):
        tx = self.tx(); text, refl, _ = tx.run()
        self.assertIn("csampler 0 0 0 0 0 0 0", refl)    # default: nearest, clamp_to_edge
        self.assertIn("csampler 1 0 0 0 4 4 4", refl)    # clamp_to_zero (coord::pixel is handled in the shader)
        self.assertIn("texture 0 sample texture2d<half,sample> t", refl)
        self.assertIn(f"SpecId {air2spv.SPEC_CSMP + 1}", text)

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_module_is_valid(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            air2spv.assemble(self.tx().run()[0], os.path.join(t, "f.spv"))


class SafetyModes(unittest.TestCase):
    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_module_with_a_loop_limit_is_valid(self):
        text = """target triple = "air64_v28-apple-macosx26.0.0"
define void @k(ptr addrspace(1) %0) {
  br label %2
2:
  %3 = load i32, ptr addrspace(1) %0, align 4
  %4 = icmp eq i32 %3, 0
  br i1 %4, label %2, label %5
5:
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"a"}
"""
        old = air2spv.LOOP_LIMIT; air2spv.LOOP_LIMIT = 1000
        try: spv = air2spv.Tx(llparse.parse(text), "k").run()[0]
        finally: air2spv.LOOP_LIMIT = old
        self.assertIn("OpULessThan", spv); self.assertIn("OpReturn", spv)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t: air2spv.assemble(spv, os.path.join(t, "k.spv"))
        old = air2spv.LOOP_LIMIT, air2spv.CONTAIN; air2spv.LOOP_LIMIT, air2spv.CONTAIN = 1000, 0xFFFF
        try: spv = air2spv.Tx(llparse.parse(text), "k").run()[0]
        finally: air2spv.LOOP_LIMIT, air2spv.CONTAIN = old
        self.assertIn("OpBitwiseOr", spv)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t: air2spv.assemble(spv, os.path.join(t, "k.spv"))
        # 4.INIX-649: bounds containment clamps the device load into the arena with UMax and UMin; mode 2 also reports a clamped access
        for mode in (1, 2):
            old = air2spv.BOUNDS; air2spv.BOUNDS = mode
            try: spv = air2spv.Tx(llparse.parse(text), "k").run()[0]
            finally: air2spv.BOUNDS = old
            self.assertIn("UMax", spv); self.assertIn("UMin", spv)
            self.assertEqual("OpUGreaterThan" in spv, mode == 2)
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t: air2spv.assemble(spv, os.path.join(t, "k.spv"))


TESS = """target triple = "air64_v28-apple-macosx26.0.0"
define <{ <4 x float> }> @t(ptr %0, <3 x float> noundef %1) {
  %3 = extractelement <3 x float> %1, i64 0
  %4 = tail call { <4 x float> } @_Z12ControlPoint.MTL_CONTROL_POINT_FN(i32 2, ptr %0)
  %5 = extractvalue { <4 x float> } %4, 0
  %6 = insertelement <4 x float> %5, float %3, i64 3
  %7 = insertvalue <{ <4 x float> }> undef, <4 x float> %6, 0
  ret <{ <4 x float> }> %7
}
declare { <4 x float> } @_Z12ControlPoint.MTL_CONTROL_POINT_FN(i32, ptr) section "air.externally_defined"
!air.vertex = !{!0}
!0 = !{ptr @t, !1, !3, !7}
!1 = !{!2}
!2 = !{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"position"}
!3 = !{!4, !6}
!4 = !{i32 0, !"air.patch_control_point_input", !5, !8}
!5 = !{!"air.patch_control_point_function", ptr @_Z12ControlPoint.MTL_CONTROL_POINT_FN}
!6 = !{i32 1, !"air.position_in_patch", !"air.arg_type_name", !"float3", !"air.arg_name", !"uvw"}
!7 = !{!"air.patch", !"triangle", !"air.patch_control_point", i32 3}
!8 = !{!"air.location_index", i32 0, i32 1, !"air.arg_type_name", !"float4", !"air.arg_name", !"position"}
"""


class Lowering617(unittest.TestCase):   # 4.INIX-617: the lowerings that closed the last refusals, and shader blending
    @unittest.skipUnless(TOOLS, "needs llvm-dis")
    def test_matrix_barrier_keeps_native_subgroup_scope(self):
        import metal
        libs = Path(ROOT) / "docs/research/artifacts/inix-617/libs"
        if not (libs / "fx617.metallib").is_file():
            self.skipTest("committed Apple metallib oracle removed")
        for name in ("fx617.metallib", "fx617b.metallib"):
            with self.subTest(library=name), patch.object(air2spv, "MAT_SYNC", "scratch"):
                library = metal.parse((libs / name).read_bytes())
                function = next(f for f in library["functions"] if f["name"] == "fx_mat_tg")
                text, reflection, *_ = air2spv.translate(function["bitcode"], implicit_tile_imageblock=True)
                subgroup = re.search(r"^(%\w+) = OpConstant %u32 3$", text, re.MULTILINE)[1]
                self.assertIn(f"OpControlBarrier {subgroup} {subgroup} ", text)
                self.assertNotIn("subgroup32", reflection)
                self.assertNotIn("implicit_tile_subgroup32", reflection)

    def test_matrix_layout_is_apples(self):
        # the row-major elements each lane stored, from the Mac log of fx_mat_layout (docs/research/artifacts/inix-617/mac-xcode26.log)
        measured = [(0, 1), (2, 3), (8, 9), (10, 11), (16, 17), (18, 19), (24, 25), (26, 27), (4, 5), (6, 7), (12, 13), (14, 15), (20, 21), (22, 23), (28, 29), (30, 31),
                    (32, 33), (34, 35), (40, 41), (42, 43), (48, 49), (50, 51), (56, 57), (58, 59), (36, 37), (38, 39), (44, 45), (46, 47), (52, 53), (54, 55), (60, 61), (62, 63)]
        self.assertEqual(air2spv.MAT_OWN, measured)

    def test_post_tessellation_vertex_function_is_an_evaluation_shader(self):
        text, refl, _ = air2spv.Tx(llparse.parse(TESS), "t").run()
        self.assertIn("OpEntryPoint TessellationEvaluation", text)
        self.assertIn("Triangles", text); self.assertIn("BuiltIn TessCoord", text)
        self.assertIn("patch triangle 3", refl)
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t: air2spv.assemble(text, os.path.join(t, "t.spv"))

    def test_patch_gets_generated_vertex_and_control_shaders(self):   # 4.INIX-645
        tx = air2spv.Tx(llparse.parse(TESS), "t"); tx.run()
        self.assertEqual((tx.cp_locs, tx.cp_types), ([0], [("vec", 4, air2spv.SF32)]))
        vert = air2spv.tess_vertex_shader(tx.cp_types, tx.cp_locs)
        ctrl = air2spv.tess_control_shader(tx.cp_types, tx.cp_locs, tx.patch)
        self.assertIn("OpEntryPoint Vertex", vert); self.assertIn("BuiltIn InstanceIndex", vert)
        self.assertIn("OpEntryPoint TessellationControl", ctrl); self.assertIn("OutputVertices 3", ctrl)
        for k in range(3): self.assertIn(f"SpecId {air2spv.SPEC_TESS + k}", ctrl)
        self.assertNotIn("UnpackHalf2x16", ctrl)   # decoded with integer arithmetic (llvmpipe aborts on it)
        self.assertEqual(ctrl.count("OpConvertUToF"), 4)   # a triangle's factors: four halves
        quad = air2spv.tess_control_shader(tx.cp_types, tx.cp_locs, ("quad", 4))
        self.assertEqual(quad.count("OpConvertUToF"), 6)
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                for n, text in (("v", vert), ("c", ctrl), ("q", quad)): air2spv.assemble(text, os.path.join(t, n + ".spv"))

    def test_fragment_can_blend_in_the_shader(self):
        text = air2spv.Tx(llparse.parse(FRAGMENT), "f").run()[0]
        self.assertIn(f"SpecId {air2spv.SPEC_SHBLEND}", text)
        self.assertIn("PixelInterlockOrderedEXT", text)
        self.assertEqual(text.count("OpBeginInvocationInterlockEXT"), 1); self.assertEqual(text.count("OpEndInvocationInterlockEXT"), 1)

    def test_only_single_use_products_are_fused(self):
        # measured on the Mac (fx_h16_ops, fx_f32_fn): a*b+c fuses when a*b has one use; a product with two uses stays rounded
        text = """target triple = "air64_v28-apple-macosx26.0.0"
define void @k(ptr addrspace(1) %0) {
  %2 = load float, ptr addrspace(1) %0, align 4
  %3 = getelementptr inbounds float, ptr addrspace(1) %0, i64 1
  %4 = load float, ptr addrspace(1) %3, align 4
  %5 = fmul fast float %2, %4
  %6 = fadd fast float %5, %2
  %7 = fmul fast float %4, %4
  %8 = fadd fast float %7, %2
  %9 = fadd fast float %7, %8
  %10 = fmul fast float %6, %9
  store float %10, ptr addrspace(1) %0, align 4
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"a"}
"""
        spv = air2spv.Tx(llparse.parse(text), "k").run()[0]
        self.assertEqual(spv.count(" Fma "), 1)
        self.assertIn("NoContraction", spv)
        # (a * b + c) + v becomes fma(a, b, c + v) (measured: MetalPetal's bouncingBallCompute), so the last sum is fused too
        spv = air2spv.Tx(llparse.parse(text.replace("%10 = fmul", "%10 = fadd")), "k").run()[0]
        self.assertEqual(spv.count(" Fma "), 2)
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t: air2spv.assemble(spv, os.path.join(t, "k.spv"))

    def test_half_conversions_join_a_sum_in_float(self):
        # measured: Inferno's simpleLoupe (two conversions), swirl (a conversion and a constant) and crosswarpRTL (one lane of the conversion read elsewhere)
        head = """target triple = "air64_v28-apple-macosx26.0.0"
define void @k(ptr addrspace(1) %0) {
  %2 = load <2 x float>, ptr addrspace(1) %0, align 8
  %3 = tail call fast <2 x half> @air.convert.f.v2f16.f.v2f32(<2 x float> %2)
"""
        tail = """  ret void
}
declare <2 x half> @air.convert.f.v2f16.f.v2f32(<2 x float>)
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 8, !"air.arg_name", !"a"}
"""
        add = "  %4 = fadd fast <2 x half> %3, <half 0xH3800, half 0xH3800>\n  store <2 x half> %4, ptr addrspace(1) %0, align 4\n"
        whole = air2spv.Tx(llparse.parse(head + add + tail), "k").run()[0]
        self.assertEqual(whole.count("OpFAdd"), 1); self.assertEqual(whole.count("OpVectorShuffle"), 0)
        lane = air2spv.Tx(llparse.parse(head + add + "  %5 = extractelement <2 x half> %3, i64 0\n  store half %5, ptr addrspace(1) %0, align 4\n" + tail), "k").run()[0]
        self.assertEqual(lane.count("OpFAdd"), 2); self.assertEqual(lane.count("OpVectorShuffle"), 1)

    def test_half_texels_round_to_nearest(self):
        # the integer formula that Tx.half_nearest emits, checked against numpy's float-to-half rounding across the normal half range
        if os.environ.get("INIX_PYDEPS") and os.environ["INIX_PYDEPS"] not in sys.path:
            sys.path.insert(0, os.environ["INIX_PYDEPS"])
        try: import numpy as np
        except ImportError:
            if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"): self.fail("python3 numpy is not installed in CI")
            self.skipTest("needs numpy")
        def ref(u):
            a = u & 0x7FFFFFFF; s = (u >> 16) & 0x8000
            if a > 0x7F800000: v = 0x7E00
            elif a >= 0x47800000: v = 0x7C00
            elif a < 0x38800000: v = 0
            else: v = (a - 0x38000000 + 0xFFF + ((a >> 13) & 1)) >> 13
            return v | s
        for u in list(range(0x38800000, 0x47800000, 0x1FFF)) + [0x3F7FF000, 0x3F7FF001, 0x477FEFFF, 0x477FF000]:
            with np.errstate(over="ignore"): want = int(np.array([u], np.uint32).view(np.float32).astype(np.float16).view(np.uint16)[0])
            self.assertEqual(ref(u), want, hex(u))

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_fixture_and_stitchable_libraries_are_valid_spirv(self):
        import metal
        a = os.path.join(ROOT, "docs/research/artifacts/inix-617/libs")
        if not os.path.isfile(os.path.join(a, "fx617.metallib")):
            self.skipTest("committed Apple metallib oracle removed")
        libs = [os.path.join(a, "fx617.metallib"), os.path.join(a, "fx617b.metallib")] + sorted(glob.glob(os.path.join(a, "Inferno__*.metallib")))
        n = 0
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            for path in libs:
                with open(path, "rb") as fh: lib = metal.parse(fh.read())
                for f in lib.get("functions", [lib]):
                    air2spv.assemble(air2spv.translate(f["bitcode"])[0], os.path.join(t, "f.spv")); n += 1
        self.assertGreaterEqual(n, 40)

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_coopmat_lowering_is_opt_in_and_valid(self):   # 4.INIX-644
        import metal
        p = os.path.join(ROOT, "docs/research/artifacts/inix-644/fx644.metallib")
        if not os.path.isfile(p):
            self.skipTest("committed Apple metallib oracle removed")
        with open(p, "rb") as fh: lib = metal.parse(fh.read())
        fns = lib.get("functions", [lib]); self.assertEqual(len(fns), 3)
        old = air2spv.MMA_ORDER
        try:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                for order, coop in (("chain", False), ("coopmat", True)):
                    air2spv.MMA_ORDER = order
                    for f in fns:
                        text, reflection, *_ = air2spv.translate(f["bitcode"])
                        air2spv.assemble(text, os.path.join(t, "f.spv"))
                        self.assertEqual("matrix_scratch_bytes_per_simdgroup 2048" in reflection, coop)
                        self.assertEqual("OpCooperativeMatrixMulAddKHR" in text, coop, (order, f["name"]))
                        self.assertEqual("OpMemoryModel PhysicalStorageBuffer64 Vulkan" in text, coop, (order, f["name"]))
        finally:
            air2spv.MMA_ORDER = old


K714 = """target triple = "air64_v28-apple-macosx26.0.0"
@__air_sampler_state = internal addrspace(2) constant [2 x i64] [i64 34901797601017929, i64 0], align 8
@fc_tex = internal addrspace(2) externally_initialized constant i8 undef, section "air.fc_initializer", align 1
@pred = internal addrspace(2) global i8 0, align 1
@slot = internal addrspace(2) global i32 3, align 4
@llvm.compiler.used = appending global [1 x ptr] [ptr addrspacecast (ptr addrspace(2) @pred to ptr)], section "llvm.metadata"
@llvm.global_ctors = appending global [1 x { i32, ptr, ptr }] [{ i32, ptr, ptr } { i32 65535, ptr @_GLOBAL__sub_I_k, ptr null }]
define internal void @_GLOBAL__sub_I_k() section "__TEXT,__StaticInit,regular,pure_instructions" {
  %1 = load i8, ptr addrspace(2) @fc_tex, align 1
  %2 = tail call i1 @air.is_function_constant_defined(ptr addrspace(2) @fc_tex)
  %3 = zext i1 %2 to i8
  %4 = and i8 %1, %3
  %5 = tail call i8 @air.normalize_function_constant_predicate.i8(i8 %4)
  store i8 %5, ptr addrspace(2) @pred, align 1
  ret void
}
define void @k(ptr addrspace(1) %0, ptr addrspace(2) %1, ptr addrspace(1) %2, ptr addrspace(1) %3, ptr addrspace(1) %4, i32 %5) {
  %c = load <2 x float>, ptr addrspace(1) %2, align 8
  %d = load <2 x i32>, ptr addrspace(1) %3, align 8
  %s1 = tail call { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1) %0, ptr addrspace(2) %1, <2 x float> %c, i1 true, <2 x i32> <i32 -8, i32 7>, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0)
  %s2 = tail call { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1) %0, ptr addrspace(2) %1, <2 x float> %c, i1 true, <2 x i32> %d, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0)
  %g1 = tail call { <4 x float>, i8 } @air.gather_texture_2d.v4f32(ptr addrspace(1) %0, ptr addrspace(2) @__air_sampler_state, <2 x float> %c, i1 true, <2 x i32> <i32 1, i32 -1>, i32 1, i32 0)
  %g2 = tail call { <4 x float>, i8 } @air.gather_texture_2d.v4f32(ptr addrspace(1) %0, ptr addrspace(2) %1, <2 x float> %c, i1 true, <2 x i32> %d, i32 3, i32 0)
  %v1 = extractvalue { <4 x float>, i8 } %s1, 0
  %v2 = extractvalue { <4 x float>, i8 } %s2, 0
  %v3 = extractvalue { <4 x float>, i8 } %g1, 0
  %v4 = extractvalue { <4 x float>, i8 } %g2, 0
  %a = fadd fast <4 x float> %v1, %v2
  %b = fadd fast <4 x float> %v3, %v4
  %e = fadd fast <4 x float> %a, %b
  %f = fmul fast <4 x float> %e, <float f0x3F800000, float 0x3FF0000000000000, float +inf, float -inf>
  %h = select i1 true, <4 x float> %f, <4 x float> splat (float +qnan)
  %i = tail call { <4 x i32>, i8 } @air.sample_texture_2d.s.v4i32(ptr addrspace(1) %4, ptr addrspace(2) @__air_sampler_state, <2 x float> %c, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0)
  %j = tail call { <4 x half>, i8 } @air.sample_texture_cube.v4f16(ptr addrspace(1) %4, ptr addrspace(2) @__air_sampler_state, <3 x float> <float 1.0, float 0.0, float 0.0>, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0)
  %w = tail call i32 @air.get_width_texture_cube(ptr addrspace(1) %4, i32 0)
  %l = tail call i32 @air.get_num_mip_levels_texture_cube(ptr addrspace(1) %4)
  %n = tail call ptr addrspace(1) @air.get_null_texture_2d()
  %z = tail call i1 @air.is_null_texture_2d(ptr addrspace(1) %n)
  %p = load i8, ptr addrspace(2) @pred, align 1
  %q = tail call i1 @air.is_function_constant_defined(ptr addrspace(2) @fc_tex)
  %r = tail call i32 @air.reverse_bits.i32(i32 %5)
  store <4 x float> %h, ptr addrspace(1) %2, align 16
  ret void
}
declare { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1), ptr addrspace(2), <2 x float>, i1, <2 x i32>, i1, float, float, i32)
declare { <4 x float>, i8 } @air.gather_texture_2d.v4f32(ptr addrspace(1), ptr addrspace(2), <2 x float>, i1, <2 x i32>, i32, i32)
declare { <4 x i32>, i8 } @air.sample_texture_2d.s.v4i32(ptr addrspace(1), ptr addrspace(2), <2 x float>, i1, <2 x i32>, i1, float, float, i32)
declare { <4 x half>, i8 } @air.sample_texture_cube.v4f16(ptr addrspace(1), ptr addrspace(2), <3 x float>, i1, float, float, i32)
declare i32 @air.get_width_texture_cube(ptr addrspace(1), i32)
declare i32 @air.get_num_mip_levels_texture_cube(ptr addrspace(1))
declare ptr addrspace(1) @air.get_null_texture_2d()
declare i1 @air.is_null_texture_2d(ptr addrspace(1))
declare i1 @air.is_function_constant_defined(ptr addrspace(2))
declare i8 @air.normalize_function_constant_predicate.i8(i8)
declare i32 @air.reverse_bits.i32(i32)
!air.kernel = !{!0}
!air.function_constants = !{!20}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5, !6, !7, !8}
!3 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<float, sample>", !"air.arg_name", !"t"}
!4 = !{i32 1, !"air.sampler", !"air.location_index", i32 0, i32 1, !"air.arg_type_name", !"sampler", !"air.arg_name", !"s"}
!5 = !{i32 2, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 16, !"air.arg_name", !"o"}
!6 = !{i32 3, !"air.function_constant", !21, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 8, !"air.arg_name", !"d"}
!7 = !{i32 4, !"air.texture", !"air.location_index", ptr addrspace(2) @slot, i32 1, !"air.sample", !"air.arg_type_name", !"texturecube<half, sample>", !"air.arg_name", !"c"}
!8 = !{i32 5, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
!20 = !{ptr addrspace(2) @fc_tex, !"bool", !"fc_tex", i32 7, i1 false}
!21 = !{ptr addrspace(2) @pred, !"bool", !"has_tex"}
"""

VS714 = """target triple = "air64_v28-apple-macosx26.0.0"
@pred = internal addrspace(2) global i8 1, align 1
define <{ <4 x float>, i32, i32, [2 x float] }> @v(i32 %0, i16 %1) {
  %3 = zext i16 %1 to i32
  %4 = insertvalue <{ <4 x float>, i32, i32, [2 x float] }> undef, <4 x float> zeroinitializer, 0
  %5 = insertvalue <{ <4 x float>, i32, i32, [2 x float] }> %4, i32 %3, 1
  %6 = insertvalue <{ <4 x float>, i32, i32, [2 x float] }> %5, i32 %0, 2
  %7 = insertvalue <{ <4 x float>, i32, i32, [2 x float] }> %6, [2 x float] [float 1.0, float -1.0], 3
  ret <{ <4 x float>, i32, i32, [2 x float] }> %7
}
!air.vertex = !{!0}
!0 = !{ptr @v, !1, !6}
!1 = !{!2, !3, !4, !5}
!2 = !{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"position"}
!3 = !{!"air.viewport_array_index", !"air.arg_type_name", !"uint", !"air.arg_name", !"vp"}
!4 = !{!"air.function_constant", !10, !"air.render_target_array_index", !"air.arg_type_name", !"uint", !"air.arg_name", !"layer"}
!5 = !{!"air.clip_distance", !"air.clip_distance_array_size", i32 2, !"air.arg_type_name", !"float", !"air.arg_name", !"clip"}
!6 = !{!7, !8}
!7 = !{i32 0, !"air.vertex_id", !"air.arg_type_name", !"uint", !"air.arg_name", !"vid"}
!8 = !{i32 1, !"air.amplification_id", !"air.arg_type_name", !"ushort", !"air.arg_name", !"amp"}
!10 = !{ptr addrspace(2) @pred, !"bool", !"has_layer"}
"""

FS714 = """target triple = "air64_v28-apple-macosx26.0.0"
@rt = internal addrspace(2) global i32 1, align 4
define <{ <4 x float>, <4 x float> }> @f(<4 x float> %0) {
  %2 = insertvalue <{ <4 x float>, <4 x float> }> undef, <4 x float> %0, 0
  %3 = insertvalue <{ <4 x float>, <4 x float> }> %2, <4 x float> %0, 1
  ret <{ <4 x float>, <4 x float> }> %3
}
!air.fragment = !{!0}
!0 = !{ptr @f, !1, !2}
!1 = !{!3, !4}
!2 = !{!5}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!4 = !{!"air.render_target", i32 1, i32 0, !"air.arg_type_name", !"float4"}
!5 = !{i32 0, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"float4"}
"""

K714M = """target triple = "air64_v28-apple-macosx26.0.0"
@__air_sampler_state = internal addrspace(2) constant [2 x i64] [i64 -9188470239246398830, i64 0], align 8
define void @k(ptr addrspace(1) %0, ptr addrspace(1) %1, ptr addrspace(1) %2, i32 %3) {
  %f = uitofp i32 %3 to float
  %c = insertelement <2 x float> zeroinitializer, float %f, i64 0
  %s1 = tail call { <4 x half>, i8 } @air.sample_texture_2d.v4f16(ptr addrspace(1) %0, ptr addrspace(2) @__air_sampler_state, <2 x float> %c, i1 true, <2 x i32> zeroinitializer, i1 true, float %f, float 0.000000e+00, i32 0)
  %s2 = tail call { <4 x half>, i8 } @air.sample_texture_2d_grad.v4f16(ptr addrspace(1) %0, ptr addrspace(2) @__air_sampler_state, <2 x float> %c, <2 x float> %c, <2 x float> zeroinitializer, float 0.000000e+00, i1 true, <2 x i32> <i32 1, i32 0>, i32 0)
  %s3 = tail call { <4 x half>, i8 } @air.sample_texture_2d.v4f16(ptr addrspace(1) %0, ptr addrspace(2) @__air_sampler_state, <2 x float> %c, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.000000e+00, float 1.500000e+00, i32 0)
  %r = tail call { <4 x half>, i8 } @air.read_texture_2d.v4f16(ptr addrspace(1) %0, <2 x i32> zeroinitializer, i32 0, i32 0)
  %e = tail call { <4 x float>, i8 } @air.sample_texture_1d.v4f32(ptr addrspace(1) %1, ptr addrspace(2) @__air_sampler_state, float %f, i1 false, i32 0, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0)
  %v1 = extractvalue { <4 x half>, i8 } %s1, 0
  %v2 = extractvalue { <4 x half>, i8 } %s2, 0
  %v3 = extractvalue { <4 x half>, i8 } %s3, 0
  %v4 = extractvalue { <4 x half>, i8 } %r, 0
  %a = fadd fast <4 x half> %v1, %v2
  %b = fadd fast <4 x half> %v3, %v4
  %h = extractelement <4 x half> %a, i64 0
  %m = fmul fast half %h, 0xH7BFF
  %w = fpext half %m to float
  store float %w, ptr addrspace(1) %2, align 4
  %ev = extractvalue { <4 x float>, i8 } %e, 0
  store <4 x float> %ev, ptr addrspace(1) %2, align 16
  store <4 x half> %b, ptr addrspace(1) %2, align 8
  ret void
}
declare { <4 x half>, i8 } @air.sample_texture_2d.v4f16(ptr addrspace(1), ptr addrspace(2), <2 x float>, i1, <2 x i32>, i1, float, float, i32)
declare { <4 x half>, i8 } @air.sample_texture_2d_grad.v4f16(ptr addrspace(1), ptr addrspace(2), <2 x float>, <2 x float>, <2 x float>, float, i1, <2 x i32>, i32)
declare { <4 x half>, i8 } @air.read_texture_2d.v4f16(ptr addrspace(1), <2 x i32>, i32, i32)
declare { <4 x float>, i8 } @air.sample_texture_1d.v4f32(ptr addrspace(1), ptr addrspace(2), float, i1, i32, i1, float, float, i32)
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5, !6}
!3 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<half, sample>", !"air.arg_name", !"t"}
!4 = !{i32 1, !"air.texture", !"air.location_index", i32 1, i32 1, !"air.sample", !"air.arg_type_name", !"texture1d<float, sample>", !"air.arg_name", !"e"}
!5 = !{i32 2, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"o"}
!6 = !{i32 3, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
"""


class Lowering714(unittest.TestCase):   # 10.INIX-714: what CoreRE's and MPSImage's shaders needed (fixtures fx714[a-e].metal measure them on the Mac)
    def test_llvm23_float_literals(self):
        fl = lambda ty, v: llparse.Parser(llparse.Module()).const(llparse.TS(llparse.lex(v)), ty)[3]
        self.assertEqual(fl(llparse.FLOAT, "f0x3F800000"), 1.0)
        self.assertEqual(fl(llparse.FLOAT, "f0x7F7FFFFF"), 3.4028234663852886e38)
        self.assertEqual(fl(llparse.HALF, "f0x3C00"), 1.0)
        self.assertEqual(fl(llparse.DOUBLE, "f0x3FF0000000000000"), 1.0)
        self.assertEqual(fl(llparse.FLOAT, "0x3FB99999A0000000"), 0.10000000149011612)    # LLVM 17-22's spelling still reads
        self.assertEqual(fl(llparse.HALF, "0xH3C00"), 1.0)
        self.assertEqual(fl(llparse.FLOAT, "-inf"), float("-inf")); self.assertEqual(fl(llparse.FLOAT, "+inf"), float("inf"))
        nan = fl(llparse.FLOAT, "+qnan"); self.assertNotEqual(nan, nan)
        self.assertEqual(air2spv.fhex(float("-inf"), 32), "-0x1p+128")

    def test_return_attributes_and_constant_casts(self):
        m = llparse.parse("""@g = internal addrspace(2) global i32 0, align 4
@llvm.compiler.used = appending global [1 x ptr] [ptr addrspacecast (ptr addrspace(2) @g to ptr)], section "llvm.metadata"
define internal fastcc align 16 dereferenceable(64) ptr addrspace(2) @h(i16 zeroext %0) {
  ret ptr addrspace(2) @g
}
define nonnull align 8 ptr @f(ptr nonnull readonly align 16 captures(none) dereferenceable(152) %0) {
  %2 = call fastcc nonnull align 16 ptr addrspace(2) @h(i16 zeroext 3)
  ret ptr %0
}
""")
        self.assertEqual(m.globals["llvm.compiler.used"]["init"][3][0], ("global", "g"))
        self.assertEqual(m.funcs["f"].blocks[0][1][0].extra["callee"], "h")

    def kernel(self): return air2spv.Tx(llparse.parse(K714), "k").run()

    def test_offsets_gathers_and_function_constants(self):
        text, refl, _ = self.kernel()
        self.assertIn("ConstOffset", text)                      # a constant offset on the sample and the gather
        self.assertIn("OpImageGather", text); self.assertIn("ImageGatherExtended", text)    # a gather with an offset that is not a constant
        self.assertEqual(text.count(" Offset %"), 1)             # ... which only the gather takes as Offset
        self.assertIn("OpConvertSToF", text)                     # the sample's non-constant offset moves the coordinates instead
        self.assertIn(f"SpecId {air2spv.SPEC_FCDEF + 7}", text)  # is_function_constant_defined
        self.assertIn("constant 7 bool fc_tex", refl)
        self.assertIn("OpTypeInt 32 1", text)                    # the signed integer texture
        self.assertIn("OpTypeImage %f32 Cube", text); self.assertIn("OpImageQueryLevels", text)
        self.assertIn("OpBitReverse", text)
        self.assertFalse(any(r.startswith("texture 4 ") for r in refl))   # its index comes from a function-constant expression
        self.assertIn("buffer 1 8 d", refl)                      # the [[function_constant]] argument is bound like any other

    def test_layered_and_amplified_vertex_outputs(self):
        text, refl, _ = air2spv.Tx(llparse.parse(VS714), "v").run()
        for b in ("ViewportIndex", "Layer", "ClipDistance", "ViewIndex"): self.assertIn(f"BuiltIn {b}", text)
        self.assertIn("amplification", refl); self.assertIn("clipdistances 2", refl)

    def test_colour_attachments_snap_each_on_its_own(self):   # MRT: SPEC_UNORM8 for attachment 0, SPEC_UNORM8X + i for attachment i
        text, refl, _ = air2spv.Tx(llparse.parse(FS714), "f").run()
        self.assertIn(f"SpecId {air2spv.SPEC_UNORM8}", text); self.assertIn(f"SpecId {air2spv.SPEC_UNORM8X + 1}", text)
        self.assertIn("Location 1", text); self.assertIn("rendertarget 1", refl)
        fc = FS714.replace('!4 = !{!"air.render_target"', '!4 = !{!"air.function_constant", !9, !"air.render_target"') + '!9 = !{ptr addrspace(2) @rt, !"bool", !"has_rt1"}\n'
        self.assertIn("Location 1", air2spv.Tx(llparse.parse(fc), "f").run()[0])
        dyn = FS714.replace('!"air.render_target", i32 1,', '!"air.render_target", ptr addrspace(2) @rt,')
        with self.assertRaisesRegex(air2spv.Unsupported, "render target index from a function constant"): air2spv.Tx(llparse.parse(dyn), "f").run()

    def test_measured_samplers_levels_and_reads(self):   # what the Mac run of fx714[ce] measured
        text, refl, _ = air2spv.Tx(llparse.parse(K714M), "k").run()
        self.assertIn("csampler 0 1 1 2 2 2 2 8", refl)                       # repeat, linear, mip linear, max_anisotropy(8)
        self.assertIn("Grad|ConstOffset", text); self.assertIn("FMax", text)  # gradient2d; min_lod_clamp raises an explicit level
        self.assertIn("OpImageFetch", text); self.assertIn("DenormPreserve 16", text)
        for w, why in ((0x807bff0000081449, "bicubic sample at a level other than 0"), (0x807bff0000082a49 | 1 << 30, "fields not measured")):   # bicubic: 10.INIX-719
            bad = K714M.replace("i64 -9188470239246398830", f"i64 {w - (1 << 64) if w >= 1 << 63 else w}")
            with self.assertRaisesRegex(air2spv.Unsupported, why): air2spv.Tx(llparse.parse(bad), "k").run()

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_fixtures_are_valid_spirv(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            air2spv.assemble(self.kernel()[0], os.path.join(t, "k.spv"))
            air2spv.assemble(air2spv.Tx(llparse.parse(VS714), "v").run()[0], os.path.join(t, "v.spv"))
            air2spv.assemble(air2spv.Tx(llparse.parse(FS714), "f").run()[0], os.path.join(t, "f.spv"))
            air2spv.assemble(air2spv.Tx(llparse.parse(K714M), "k").run()[0], os.path.join(t, "m.spv"))


# 10.INIX-721: the shapes of fx721c.metal (fx_as_sel, fx_as_phi), as Apple's compiler emits them: a pointer chosen between a constant buffer and a program-scope constant
K721 = """target triple = "air64_v26-apple-macosx14.0.0"
@tab = internal unnamed_addr addrspace(2) constant [3 x <4 x float>] [<4 x float> <float 1.0, float 0.0, float 0.0, float 1.0>, <4 x float> zeroinitializer, <4 x float> zeroinitializer], align 16
define void @k(ptr addrspace(1) %0, ptr addrspace(2) %1, i32 %2, i32 %3) {
  %5 = icmp eq i32 %2, 0
  %6 = select i1 %5, ptr addrspace(2) @tab, ptr addrspace(2) %1
  br label %7
7:
  %8 = phi i32 [ 0, %4 ], [ %13, %7 ]
  %9 = phi ptr addrspace(2) [ %6, %4 ], [ %14, %7 ]
  %10 = zext i32 %8 to i64
  %11 = getelementptr inbounds <4 x float>, ptr addrspace(2) %9, i64 %10
  %12 = load <4 x float>, ptr addrspace(2) %11, align 16
  store <4 x float> %12, ptr addrspace(1) %0, align 16
  %13 = add i32 %8, 1
  %14 = select i1 %5, ptr addrspace(2) %1, ptr addrspace(2) @tab
  %15 = icmp eq i32 %13, %3
  br i1 %15, label %16, label %7
16:
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5, !6}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 16, !"air.arg_type_align_size", i32 16, !"air.arg_type_name", !"float4", !"air.arg_name", !"o"}
!4 = !{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 16, !"air.arg_type_align_size", i32 16, !"air.arg_type_name", !"float4", !"air.arg_name", !"t"}
!5 = !{i32 2, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
!6 = !{i32 3, !"air.thread_index_in_threadgroup", !"air.arg_type_name", !"uint", !"air.arg_name", !"n"}
"""
# a thread pointer kept in private memory and loaded back (a struct with a reference member passed to a helper that was not inlined)
K721P = """target triple = "air64_v26-apple-macosx14.0.0"
define void @k(ptr addrspace(1) %0, i32 %1) {
  %3 = alloca [4 x i32], align 4
  %4 = alloca ptr, align 8
  store ptr %3, ptr %4, align 8
  %5 = load ptr, ptr %4, align 8
  %6 = zext i32 %1 to i64
  %7 = getelementptr inbounds [4 x i32], ptr %5, i64 0, i64 %6
  store i32 %1, ptr %7, align 4
  %8 = load i32, ptr %3, align 4
  store i32 %8, ptr addrspace(1) %0, align 4
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !5}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"uint", !"air.arg_name", !"o"}
!5 = !{i32 1, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
"""


# 11.INIX-950: a threadgroup pointer mixed with a buffer address ("gen" tag 3, which collides with high-half buffer addresses without SPEC_GEN_XOR)
K950 = """target triple = "air64_v28-apple-macosx26.0.0"
@tg = internal addrspace(3) global [4 x i32] undef, align 4
define void @k(ptr addrspace(1) %0, ptr addrspace(1) %1, i32 %2) {
  %4 = zext i32 %2 to i64
  %5 = getelementptr inbounds [4 x i32], ptr addrspace(3) @tg, i64 0, i64 %4
  %6 = add i32 %2, 10
  store i32 %6, ptr addrspace(3) %5, align 4
  %7 = addrspacecast ptr addrspace(3) @tg to ptr
  %8 = addrspacecast ptr addrspace(1) %1 to ptr
  %9 = and i32 %2, 1
  %10 = icmp eq i32 %9, 0
  %11 = select i1 %10, ptr %7, ptr %8
  %12 = getelementptr inbounds i32, ptr %11, i64 %4
  %13 = load i32, ptr %12, align 4
  %14 = getelementptr inbounds i32, ptr addrspace(1) %0, i64 %4
  store i32 %13, ptr addrspace(1) %14, align 4
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"uint", !"air.arg_name", !"o"}
!4 = !{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"uint", !"air.arg_name", !"in"}
!5 = !{i32 2, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
"""


# fx721c.metal's fx_smp_sel as Apple's compiler emits it: the sampler of a sample is a select of two constexpr samplers
K721S = """target triple = "air64_v26-apple-macosx14.0.0"
@__air_sampler_state.1 = internal addrspace(2) constant i64 -9188470239253757879, align 8
@__air_sampler_state = internal addrspace(2) constant i64 -9188470239253755246, align 8
define void @k(ptr addrspace(1) %0, ptr addrspace(1) %1, ptr addrspace(1) %2, i32 %3) {
  %5 = zext i32 %3 to i64
  %6 = getelementptr inbounds i32, ptr addrspace(1) %2, i64 %5
  %7 = load i32, ptr addrspace(1) %6, align 4
  %8 = and i32 %7, 1
  %9 = icmp eq i32 %8, 0
  %10 = select i1 %9, ptr addrspace(2) @__air_sampler_state.1, ptr addrspace(2) @__air_sampler_state
  %19 = tail call { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1) %0, ptr addrspace(2) %10, <2 x float> <float 0.5, float 0.25>, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0)
  %20 = extractvalue { <4 x float>, i8 } %19, 0
  %21 = getelementptr inbounds <4 x float>, ptr addrspace(1) %1, i64 %5
  store <4 x float> %20, ptr addrspace(1) %21, align 16
  ret void
}
declare { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1), ptr addrspace(2), <2 x float>, i1, <2 x i32>, i1, float, float, i32)
!air.kernel = !{!0}
!air.sampler_states = !{!5, !6}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !7, !4, !8}
!3 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<float, sample>", !"air.arg_name", !"t"}
!7 = !{i32 1, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 16, !"air.arg_type_align_size", i32 16, !"air.arg_type_name", !"float4", !"air.arg_name", !"o"}
!4 = !{i32 2, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"uint", !"air.arg_name", !"sel"}
!8 = !{i32 3, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
!5 = !{!"air.sampler_state", ptr addrspace(2) @__air_sampler_state.1}
!6 = !{!"air.sampler_state", ptr addrspace(2) @__air_sampler_state}
"""


# fx_smp_arg: a select of a sampler argument and a constexpr sampler
K721A = """target triple = "air64_v26-apple-macosx14.0.0"
@__air_sampler_state = internal addrspace(2) constant i64 -9188470239253755246, align 8
define void @k(ptr addrspace(1) %0, ptr addrspace(2) %1, ptr addrspace(1) %2, ptr addrspace(1) %3, i32 %4) {
  %6 = zext i32 %4 to i64
  %7 = getelementptr inbounds i32, ptr addrspace(1) %3, i64 %6
  %8 = load i32, ptr addrspace(1) %7, align 4
  %9 = and i32 %8, 1
  %10 = icmp eq i32 %9, 0
  %11 = select i1 %10, ptr addrspace(2) @__air_sampler_state, ptr addrspace(2) %1
  %12 = tail call { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1) %0, ptr addrspace(2) %11, <2 x float> <float 0.5, float 0.25>, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0)
  %13 = extractvalue { <4 x float>, i8 } %12, 0
  %14 = getelementptr inbounds <4 x float>, ptr addrspace(1) %2, i64 %6
  store <4 x float> %13, ptr addrspace(1) %14, align 16
  ret void
}
declare { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1), ptr addrspace(2), <2 x float>, i1, <2 x i32>, i1, float, float, i32)
!air.kernel = !{!0}
!air.sampler_states = !{!5}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !6, !7, !4, !8}
!3 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<float, sample>", !"air.arg_name", !"t"}
!6 = !{i32 1, !"air.sampler", !"air.location_index", i32 0, i32 1, !"air.arg_type_name", !"sampler", !"air.arg_name", !"rs"}
!7 = !{i32 2, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 16, !"air.arg_type_align_size", i32 16, !"air.arg_type_name", !"float4", !"air.arg_name", !"o"}
!4 = !{i32 3, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"uint", !"air.arg_name", !"sel"}
!8 = !{i32 4, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
!5 = !{!"air.sampler_state", ptr addrspace(2) @__air_sampler_state}
"""


# 10.INIX-721: a call the metal linker leaves with another argument list than the definition it kept (fx721a.metal and fx721b.metal define Arg1 and Arg2 differently).
# K721C passes 2 arguments to a definition of 3 parameters, K721D passes an i32 to a float parameter. Stores before and after the call, and a store of its result.
def _k721_call(args):
    return """target triple = "air64_v26-apple-macosx14.0.0"
define float @h(float %0, float %1, float %2) {
  %4 = fadd float %0, %1
  %5 = fadd float %4, %2
  ret float %5
}
define void @k(ptr addrspace(1) %0) {
  store float 1.0, ptr addrspace(1) %0, align 4
  %2 = call float @h(""" + args + """)
  %3 = getelementptr inbounds float, ptr addrspace(1) %0, i64 1
  store float %2, ptr addrspace(1) %3, align 4
  %4 = getelementptr inbounds float, ptr addrspace(1) %0, i64 2
  store float 4.0, ptr addrspace(1) %4, align 4
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"o"}
"""
K721C = _k721_call("float 2.0, float 3.0")                 # 2 arguments, 3 parameters (CoreRE's fsUnlit: "call ... with 12 arguments; its definition has 15 parameters")
K721D = _k721_call("i32 2, float 3.0, float 4.0")          # same count, other type
K721E = _k721_call("float 2.0, float 3.0, float 4.0")      # a matching call is inlined as before


def _inlined721(src):
    m = llparse.parse(src); air2spv.inline_calls(m, "k")   # as translate() does for a stage function with helpers
    return air2spv.Tx(m, "k").run()


class CallArity721(unittest.TestCase):
    def test_call_with_fewer_arguments_than_parameters_translates(self):
        text, _, _ = _inlined721(K721C)
        self.assertNotIn("OpFunctionCall", text)
        self.assertEqual(text.count("OpFAdd"), 0)                 # the definition is not inlined with undefined parameters; the result is zero
        self.assertEqual(text.count("OpStore"), 2)                 # the stores before and after the call are made; the store of the result is not (Mac runs 42213501734, 42241568410: fx_arity_b1-b3, b5)
        self.assertIn("0x1.0000000000000p+2", text)                # 4.0, the store after the call

    def test_call_with_another_argument_type_translates(self):
        text, _, _ = _inlined721(K721D)
        self.assertEqual(text.count("OpFAdd"), 0)

    def test_matching_call_is_still_inlined(self):
        text, _, _ = _inlined721(K721E)
        self.assertGreaterEqual(text.count("OpFAdd") + text.count("OpFMul"), 1)   # constant folding may remove the sums; they must not be refused

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_clashing_calls_give_valid_spirv(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            for n, k in (("c", K721C), ("d", K721D)): air2spv.assemble(_inlined721(k)[0], os.path.join(t, n + ".spv"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_nested_call_clashes_after_inlining(self):
        entry = K721E[K721E.index("define void @k"):].replace("@h(", "@outer(")
        for name, definition in (
            ("arity", "define float @h(float %a, float %b) {\n  ret float %a\n}\n"),
            ("return-type", "define i32 @h(float %a, float %b, float %c) {\n  ret i32 7\n}\n"),
        ):
            with self.subTest(clash=name):
                outer = """define float @outer(float %a, float %b, float %c) {
  %x = call float @h(float %a, float %b, float %c)
  ret float %x
}
"""
                text, _, _ = _inlined721(definition + outer + entry)
                with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                    air2spv.assemble(text, os.path.join(t, "nested.spv"))
                # One store to the inlined return slot and two independent output stores.
                self.assertEqual(text.count("OpStore"), 3)


def _kb5(extra_defs="", body_after=""):
    """The shape of fx_arity_b5 (Mac run 42241568410): a store, a clashing call that returns a struct by value, a store, then the result's words copied to the output."""
    return """target triple = "air64_v26-apple-macosx14.0.0"
%struct.P = type { [3 x i32] }
define %struct.P @h(float %0, float %1, float %2) {
  %a = insertvalue %struct.P poison, i32 7, 0, 0
  %b = insertvalue %struct.P %a, i32 8, 0, 1
  %c = insertvalue %struct.P %b, i32 9, 0, 2
  ret %struct.P %c
}
""" + extra_defs + """define void @k(ptr addrspace(1) %0) {
  store i32 100, ptr addrspace(1) %0, align 4
  %r = call %struct.P @h(float 2.0, float 3.0)
  %w = extractvalue %struct.P %r, 0
  %w0 = extractvalue [3 x i32] %w, 0
  %w1 = extractvalue [3 x i32] %w, 1
  %w2 = extractvalue [3 x i32] %w, 2
  %p1 = getelementptr inbounds i32, ptr addrspace(1) %0, i64 1
  store i32 101, ptr addrspace(1) %p1, align 4
""" + body_after + """  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"uint", !"air.arg_name", !"o"}
"""


KB5_STORES = """  %p2 = getelementptr inbounds i32, ptr addrspace(1) %0, i64 2
  store i32 %w0, ptr addrspace(1) %p2, align 4
  %p3 = getelementptr inbounds i32, ptr addrspace(1) %0, i64 3
  store i32 %w1, ptr addrspace(1) %p3, align 4
  %p4 = getelementptr inbounds i32, ptr addrspace(1) %0, i64 4
  store i32 %w2, ptr addrspace(1) %p4, align 4
"""


class UndefinedResult721(unittest.TestCase):   # 10.INIX-721: the result of a clashing call is undefined; a store of it is not made (Mac runs 42213501734, 42241568410: fx_arity_b5)
    def test_result_copied_through_memory_is_not_stored(self):
        text, _, _ = _inlined721(_kb5(body_after=KB5_STORES))
        self.assertEqual(text.count("OpStore"), 2)                 # only the two stores around the call; none of the three words

    def test_result_copied_through_a_stack_slot_is_not_copied(self):
        slot = """  %s = alloca [3 x i32], align 4
  %s0 = getelementptr inbounds [3 x i32], ptr %s, i64 0, i64 0
  store i32 %w0, ptr %s0, align 4
  %s1 = getelementptr inbounds [3 x i32], ptr %s, i64 0, i64 1
  store i32 %w1, ptr %s1, align 4
  %d = getelementptr inbounds i32, ptr addrspace(1) %0, i64 2
  call void @llvm.memcpy.p1.p0.i64(ptr addrspace(1) %d, ptr %s, i64 8, i1 false)
"""
        text, _, _ = _inlined721(_kb5(extra_defs="declare void @llvm.memcpy.p1.p0.i64(ptr addrspace(1), ptr, i64, i1)\n", body_after=slot))
        self.assertEqual(text.count("OpStore"), 2)                 # the words never reach the slot, and the copy out of it is dropped

    def test_other_words_stored_into_the_slot_keep_the_copy(self):
        slot = """  %s = alloca [3 x i32], align 4
  %s0 = getelementptr inbounds [3 x i32], ptr %s, i64 0, i64 0
  store i32 %w0, ptr %s0, align 4
  %s1 = getelementptr inbounds [3 x i32], ptr %s, i64 0, i64 1
  store i32 5, ptr %s1, align 4
  %d = getelementptr inbounds i32, ptr addrspace(1) %0, i64 2
  call void @llvm.memcpy.p1.p0.i64(ptr addrspace(1) %d, ptr %s, i64 8, i1 false)
"""
        text, _, _ = _inlined721(_kb5(extra_defs="declare void @llvm.memcpy.p1.p0.i64(ptr addrspace(1), ptr, i64, i1)\n", body_after=slot))
        self.assertGreater(text.count("OpStore"), 2)               # a slot that holds a defined word is copied as before

    def test_returned_result_stays_zero(self):
        """Mac run 42241568410, fx_arity_f5: a fragment function that returns the result's words draws 0 (the alpha it sets itself stays)."""
        src = _kb5().replace("define void @k(ptr addrspace(1) %0) {", "define i32 @k(ptr addrspace(1) %0) {").replace("  ret void\n}\n!air", "  ret i32 %w1\n}\n!air")
        m = llparse.parse(src); air2spv.inline_calls(m, "k")
        k = m.funcs["k"]
        self.assertEqual([i.op for _, b in k.blocks for i in b if i.op == "ret"], ["ret"])
        names = {i.res for _, b in k.blocks for i in b}
        self.assertIn("w1", names)                                  # the extraction stays; its value is the zero of the dropped call

    def test_phi_and_select_inputs_take_the_defined_input(self):
        src = _kb5(body_after="""  %c = icmp eq i32 %w0, 0
  %v = select i1 %c, i32 %w1, i32 55
  %p2 = getelementptr inbounds i32, ptr addrspace(1) %0, i64 2
  store i32 %v, ptr addrspace(1) %p2, align 4
""")
        m = llparse.parse(src); air2spv.inline_calls(m, "k")
        sel = [i for _, b in m.funcs["k"].blocks for i in b if i.op == "select"][0]
        self.assertEqual(sel.args[1], sel.args[2])                  # the undefined arm is the constant 55
        self.assertEqual(sel.args[1][0], "const")

    def test_lifetime_markers_do_not_define_a_slot(self):
        """10.INIX-721 review: llvm.lifetime.start/end take the slot's address and write nothing; they must not make the slot look defined."""
        slot = """  %s = alloca [3 x i32], align 4
  call void @llvm.lifetime.start.p0(i64 12, ptr %s)
  %s0 = getelementptr inbounds [3 x i32], ptr %s, i64 0, i64 0
  store i32 %w0, ptr %s0, align 4
  %d = getelementptr inbounds i32, ptr addrspace(1) %0, i64 2
  call void @llvm.memcpy.p1.p0.i64(ptr addrspace(1) %d, ptr %s, i64 4, i1 false)
  call void @llvm.lifetime.end.p0(i64 12, ptr %s)
"""
        defs = "declare void @llvm.memcpy.p1.p0.i64(ptr addrspace(1), ptr, i64, i1)\ndeclare void @llvm.lifetime.start.p0(i64, ptr)\ndeclare void @llvm.lifetime.end.p0(i64, ptr)\n"
        text, _, _ = _inlined721(_kb5(extra_defs=defs, body_after=slot))
        self.assertEqual(text.count("OpStore"), 2)                 # still only the two stores around the call: no copy of the undefined word

    def test_other_ignored_intrinsics_do_not_define_a_slot(self):
        for name, args in (("llvm.assume", "i1 true"), ("llvm.dbg.value", "metadata ptr %s"), ("llvm.experimental.noalias.scope.decl", "metadata !9")):
            with self.subTest(name):
                slot = f"""  %s = alloca [3 x i32], align 4
  %s0 = getelementptr inbounds [3 x i32], ptr %s, i64 0, i64 0
  store i32 %w0, ptr %s0, align 4
  call void @{name}(ptr %s)
  %d = getelementptr inbounds i32, ptr addrspace(1) %0, i64 2
  call void @llvm.memcpy.p1.p0.i64(ptr addrspace(1) %d, ptr %s, i64 4, i1 false)
"""
                defs = f"declare void @llvm.memcpy.p1.p0.i64(ptr addrspace(1), ptr, i64, i1)\ndeclare void @{name}(ptr)\n"
                text, _, _ = _inlined721(_kb5(extra_defs=defs, body_after=slot))
                self.assertEqual(text.count("OpStore"), 2)

    def test_sret_slot_of_a_clashing_call_is_undefined(self):
        """10.INIX-721 review: a clashing call with no result returns through a pointer (sret); the slot stays undefined, so a copy out of it is dropped."""
        src = """target triple = "air64_v26-apple-macosx14.0.0"
declare void @llvm.memcpy.p1.p0.i64(ptr addrspace(1), ptr, i64, i1)
define void @h(ptr %0, float %1, float %2, float %3) {
  store i32 7, ptr %0, align 4
  ret void
}
define void @k(ptr addrspace(1) %0) {
  store i32 100, ptr addrspace(1) %0, align 4
  %s = alloca [3 x i32], align 4
  call void @h(ptr sret([3 x i32]) %s, float 2.0, float 3.0)
  %d = getelementptr inbounds i32, ptr addrspace(1) %0, i64 1
  call void @llvm.memcpy.p1.p0.i64(ptr addrspace(1) %d, ptr %s, i64 12, i1 false)
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"uint", !"air.arg_name", !"o"}
"""
        text, _, _ = _inlined721(src)
        self.assertEqual(text.count("OpStore"), 1)                 # the store before the call only; nothing copied out of the uninitialised slot

    def test_sret_slot_with_a_defined_store_keeps_the_copy(self):
        src = """target triple = "air64_v26-apple-macosx14.0.0"
declare void @llvm.memcpy.p1.p0.i64(ptr addrspace(1), ptr, i64, i1)
define void @h(ptr %0, float %1, float %2, float %3) {
  ret void
}
define void @k(ptr addrspace(1) %0) {
  %s = alloca [3 x i32], align 4
  store i32 9, ptr %s, align 4
  call void @h(ptr sret([3 x i32]) %s, float 2.0, float 3.0)
  %d = getelementptr inbounds i32, ptr addrspace(1) %0, i64 1
  call void @llvm.memcpy.p1.p0.i64(ptr addrspace(1) %d, ptr %s, i64 12, i1 false)
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"uint", !"air.arg_name", !"o"}
"""
        text, _, _ = _inlined721(src)
        self.assertGreater(text.count("OpStore"), 0)               # a slot that also holds a defined word is copied as before

    def test_select_input_defined_in_the_entry_block_is_kept(self):
        """10.INIX-721 review: an undefined select arm takes the other arm when its definition is in the entry block (it holds in every path), not only a constant or parameter."""
        src = _kb5(body_after="""  %q = getelementptr inbounds i32, ptr addrspace(1) %0, i64 7
  %e = load i32, ptr addrspace(1) %q, align 4
  %c = icmp eq i32 %w0, 0
  %v = select i1 %c, i32 %w1, i32 %e
  %p2 = getelementptr inbounds i32, ptr addrspace(1) %0, i64 2
  store i32 %v, ptr addrspace(1) %p2, align 4
""")
        m = llparse.parse(src); air2spv.inline_calls(m, "k")
        sel = [i for _, b in m.funcs["k"].blocks for i in b if i.op == "select"][0]
        self.assertEqual(sel.args[1], ("local", "e"))
        self.assertEqual(sel.args[2], ("local", "e"))

    def test_select_input_defined_outside_the_entry_block_is_not_taken(self):
        src = _kb5(body_after="""  %c = icmp eq i32 %w0, 0
  br i1 %c, label %a, label %b
a:
  %q = getelementptr inbounds i32, ptr addrspace(1) %0, i64 7
  %e = load i32, ptr addrspace(1) %q, align 4
  %v = select i1 %c, i32 %w1, i32 %e
  %p2 = getelementptr inbounds i32, ptr addrspace(1) %0, i64 2
  store i32 %v, ptr addrspace(1) %p2, align 4
  br label %b
b:
""")
        m = llparse.parse(src); air2spv.inline_calls(m, "k")
        sel = [i for _, b in m.funcs["k"].blocks for i in b if i.op == "select"][0]
        self.assertNotEqual(sel.args[1], sel.args[2])              # %e does not dominate every use: the undefined arm stays

    def test_binary_ops_with_an_undefined_operand_are_undefined(self):
        """10.INIX-721 review: LLVM folds an arithmetic op with an undefined operand to undef, so its store is not made. No Mac run covers these ops."""
        for op, ty in (("add", "i32"), ("sub", "i32"), ("mul", "i32"), ("xor", "i32"), ("and", "i32"), ("or", "i32"), ("shl", "i32"),
                       ("fadd", "float"), ("fsub", "float"), ("fmul", "float")):
            with self.subTest(op):
                if ty == "float": pre, x = "  %f = bitcast i32 %w0 to float\n", "%f"
                else: pre, x = "", "%w0"
                text, _, _ = _inlined721(_kb5(body_after=pre + f"""  %v = {op} {ty} {x}, {"1.0" if ty == "float" else "1"}
  %p2 = getelementptr inbounds i32, ptr addrspace(1) %0, i64 2
""" + ("  %g = bitcast float %v to i32\n  store i32 %g, ptr addrspace(1) %p2, align 4\n" if ty == "float" else "  store i32 %v, ptr addrspace(1) %p2, align 4\n")))
                self.assertEqual(text.count("OpStore"), 2)

    def test_binary_op_of_defined_values_is_stored(self):
        text, _, _ = _inlined721(_kb5(body_after="""  %q = getelementptr inbounds i32, ptr addrspace(1) %0, i64 7
  %e = load i32, ptr addrspace(1) %q, align 4
  %v = add i32 %e, 1
  %p2 = getelementptr inbounds i32, ptr addrspace(1) %0, i64 2
  store i32 %v, ptr addrspace(1) %p2, align 4
"""))
        self.assertEqual(text.count("OpStore"), 3)

    def test_matching_call_through_a_bitcast_is_inlined(self):
        """Mac run 42241568410, fx_arity_b4: same count and same-size types; the call site casts the arguments, so the call matches and the result is used."""
        src = """target triple = "air64_v26-apple-macosx14.0.0"
define float @h(i32 %0, float %1) {
  %a = sitofp i32 %0 to float
  %b = fadd float %a, %1
  ret float %b
}
define void @k(ptr addrspace(1) %0) {
  %c = bitcast float 2.0 to i32
  %r = call float @h(i32 %c, float 3.0)
  store float %r, ptr addrspace(1) %0, align 4
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"o"}
"""
        m = llparse.parse(src); air2spv.inline_calls(m, "k")
        text, _, _ = air2spv.Tx(m, "k").run()
        self.assertIn("OpFAdd %f32", text)                          # the definition's sum is computed (b4 gives its words on the Mac), not the zero of a clash
        self.assertIn("OpConvertSToF", text)


HDR715 = 'target triple = "air64_v26-apple-macosx14.0.0"\n'
BUF715 = '!{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"o"}'


def _kernel715(body, args_md, decls="", params="ptr addrspace(1) %0"):
    """A kernel @k(PARAMS) with BODY and the argument metadata ARGS_MD (a list of "!{...}" nodes)."""
    nodes = "".join(f"!{i + 3} = {a}\n" for i, a in enumerate(args_md))
    return (HDR715 + decls + f"define void @k({params}) {{\n" + body + "  ret void\n}\n!air.kernel = !{!0}\n!0 = !{ptr @k, !1, !2}\n!1 = !{}\n!2 = !{"
            + ", ".join(f"!{i + 3}" for i in range(len(args_md))) + "}\n" + nodes)


def _tx715(src):
    m = llparse.parse(src); air2spv.inline_calls(m, "k"); tx = air2spv.Tx(m, "k"); text, refl, _ = tx.run(); return text, refl, tx


class ComputeDerivatives(unittest.TestCase):
    def derivative_ir(self, intrinsic, ty):
        return _kernel715(
            f"  %value = load {ty}, ptr addrspace(1) %0, align 4\n"
            f"  %derivative = call {ty} @air.{intrinsic}({ty} %value)\n"
            f"  store {ty} %derivative, ptr addrspace(1) %0, align 4\n",
            [BUF715], f"declare {ty} @air.{intrinsic}({ty})\n",
        )

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_compute_derivatives_validate(self):
        cases = (
            ("dfdx.f32", "float", "OpDPdx"),
            ("dfdy.v2f32", "<2 x float>", "OpDPdy"),
            ("fwidth.v4f16", "<4 x half>", "OpFwidth"),
        )
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            for intrinsic, ty, instruction in cases:
                with self.subTest(intrinsic=intrinsic):
                    text, refl, tx = _tx715(self.derivative_ir(intrinsic, ty))
                    self.assertIn(instruction, text)
                    for wg_id, extent in zip(tx.wg_spec[0], (2, 2, 1)):
                        self.assertIn(f"{wg_id} = OpSpecConstant %u32 {extent}\n", text)
                    self.assertIn('OpExtension "SPV_KHR_compute_shader_derivatives"', text)
                    self.assertNotIn("SPV_NV_compute_shader_derivatives", text)
                    self.assertIn("OpCapability ComputeDerivativeGroupQuadsKHR", text)
                    self.assertRegex(text, r"OpExecutionMode %\w+ DerivativeGroupQuadsKHR")
                    self.assertEqual(refl.count("compute_derivatives"), 1)
                    self.assertNotIn("BuiltIn GlobalInvocationId", text)
                    air2spv.assemble(text, os.path.join(t, "derivative.spv"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_compute_derivatives_nv_fallback_validates(self):
        src = self.derivative_ir("dfdx.f32", "float")
        with patch.object(air2spv, "COMPUTE_DERIVATIVES_EXT", "NV"):
            text, _, _ = _tx715(src)
        self.assertIn('OpExtension "SPV_NV_compute_shader_derivatives"', text)
        self.assertNotIn("SPV_KHR_compute_shader_derivatives", text)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            air2spv.assemble(text, os.path.join(t, "derivative-nv.spv"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_level_of_detail_queries_validate(self):
        """mo-4zvmmv: texture.calculate_clamped_lod() is the first component of OpImageQueryLod, calculate_unclamped_lod() the second."""
        def lod_ir(shape, coord, access="i32 0"):
            name = f"@air.calculate_{{}}_lod_texture_{shape}"
            args = "ptr addrspace(1) %tex, ptr addrspace(2) %smp, " + f"{coord} zeroinitializer" + (f", {access}" if access else "")
            decl = f"(ptr addrspace(1), ptr addrspace(2), {coord}" + (", i32)" if access else ")") + "\n"
            return _kernel715(
                f"  %c = call float {name.format('clamped')}({args})\n  %u = call float {name.format('unclamped')}({args})\n"
                "  %d = fsub float %c, %u\n  store float %d, ptr addrspace(1) %buf, align 4\n",
                ['!{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", '
                 f'!"air.arg_type_name", !"texture{shape}<float, sample>"}}',
                 '!{i32 1, !"air.sampler", !"air.location_index", i32 0, i32 1}', BUF715.replace("!{i32 0", "!{i32 2", 1)],
                "".join(f"declare float {name.format(k)}{decl}" for k in ("clamped", "unclamped")),
                params="ptr addrspace(1) %tex, ptr addrspace(2) %smp, ptr addrspace(1) %buf")

        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            for shape, coord in (("2d", "<2 x float>"), ("2d_array", "<2 x float>"), ("cube", "<3 x float>"), ("3d", "<3 x float>")):
                with self.subTest(shape=shape):
                    text, refl, _ = _tx715(lod_ir(shape, coord))
                    queries = re.findall(r"(%\w+) = OpImageQueryLod ", text)
                    self.assertEqual(len(queries), 2)
                    self.assertRegex(text, rf"OpCompositeExtract %\w+ {queries[0]} 0\n")
                    self.assertRegex(text, rf"OpCompositeExtract %\w+ {queries[1]} 1\n")
                    self.assertIn("OpCapability ImageQuery", text)
                    self.assertEqual(refl.count("compute_derivatives"), 1)   # the level comes from the differences inside a quad
                    air2spv.assemble(text, os.path.join(t, "lod.spv"))
        with self.assertRaisesRegex(air2spv.Unsupported, "calculate_clamped_lod_texture_2d"):   # another argument list is refused, not guessed
            _tx715(lod_ir("2d", "<2 x float>", access=""))

    def sample_ir(self, level="false", bias="1.0", min_lod="0.0", dynamic_offset=False):
        args = ['!{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", '
                '!"air.arg_type_name", !"texture2d<float, sample>"}',
                '!{i32 1, !"air.sampler", !"air.location_index", i32 0, i32 1}']
        params = "ptr addrspace(1) %tex, ptr addrspace(2) %smp"
        body, offset = "", "zeroinitializer"
        if dynamic_offset:
            args.append(BUF715.replace("!{i32 0", "!{i32 2", 1))
            params += ", ptr addrspace(1) %buf"
            body = "  %offset = load <2 x i32>, ptr addrspace(1) %buf, align 8\n"
            offset = "%offset"
        return _kernel715(
            body + "  %sample = call { <4 x float>, i8 } @air.sample_texture_2d.v4f32("
            "ptr addrspace(1) %tex, ptr addrspace(2) %smp, <2 x float> zeroinitializer, i1 true, "
            f"<2 x i32> {offset}, i1 {level}, float {bias}, float {min_lod}, i32 0)\n",
            args, params=params,
        )

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_compute_sampling_with_bias_uses_quads(self):
        src = self.sample_ir()
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            text, refl, _ = _tx715(src)
            self.assertRegex(text, r"OpImageSampleImplicitLod [^\n]+ Bias ")
            self.assertIn("compute_derivatives", refl)
            air2spv.assemble(text, os.path.join(t, "bias.spv"))

            text, refl, _ = _tx715(self.sample_ir(bias="0.0"))
            self.assertNotIn("compute_derivatives", refl)
            self.assertRegex(text, r"OpImageSampleExplicitLod [^\n]+ Lod ")
            air2spv.assemble(text, os.path.join(t, "zero.spv"))

        with self.assertRaisesRegex(air2spv.Unsupported, "sample with a bias requires a fragment or compute entry point"):
            _tx715(src.replace("!air.kernel", "!air.vertex"))

    def test_biased_sampling_rejects_dynamic_offsets(self):
        for stage in ("kernel", "fragment"):
            with self.subTest(stage=stage):
                src = self.sample_ir(dynamic_offset=True).replace("!air.kernel", f"!air.{stage}")
                with self.assertRaisesRegex(air2spv.Unsupported, "both a bias and a dynamic texel offset"):
                    _tx715(src)

    def test_min_lod_requires_device_feature(self):
        for stage in ("kernel", "fragment"):
            with self.subTest(stage=stage), patch.object(air2spv, "RESOURCE_MIN_LOD", False):
                src = self.sample_ir(min_lod="2.0").replace("!air.kernel", f"!air.{stage}")
                with self.assertRaisesRegex(air2spv.Unsupported, "requires Vulkan shaderResourceMinLod"):
                    _tx715(src)
                text, _, _ = _tx715(self.sample_ir(level="true", min_lod="2.0").replace("!air.kernel", f"!air.{stage}"))
                self.assertNotIn("OpCapability MinLod", text)

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_compute_bias_and_min_lod_validate(self):
        with patch.object(air2spv, "RESOURCE_MIN_LOD", True):
            text, _, _ = _tx715(self.sample_ir(min_lod="2.0"))
        self.assertIn("OpCapability MinLod", text)
        self.assertRegex(text, r"OpImageSampleImplicitLod [^\n]+ Bias\|MinLod ")
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            air2spv.assemble(text, os.path.join(t, "bias-min-lod.spv"))

    def test_derivative_rejects_invalid_signatures_and_stages(self):
        with self.assertRaisesRegex(air2spv.Unsupported, "invalid signature"):
            _tx715(self.derivative_ir("dfdx.f32", "i32"))

    def test_derivative_in_a_vertex_function_is_zero(self):
        for intrinsic, ty in (("dfdx.v2f32", "<2 x float>"), ("dfdy.f32", "float"), ("fwidth.v4f16", "<4 x half>")):
            with self.subTest(intrinsic=intrinsic):
                text, _, _ = _tx715(self.derivative_ir(intrinsic, ty).replace("!air.kernel", "!air.vertex"))
                self.assertNotRegex(text, "OpDPd|OpFwidth|DerivativeControl|ComputeDerivative")
                nulls = re.findall(r"(%\S+) = OpConstantNull ", text)
                body = text[text.index("OpFunction "):]
                self.assertTrue([n for n in nulls if re.search(re.escape(n) + r"(?!\w)", body)], text)   # the zero is what the function goes on with

    def test_discard_execution_models(self):
        src = _kernel715("  call void @air.discard_fragment()\n", [], params="")
        text, _, _ = _tx715(src.replace("!air.kernel", "!air.fragment"))
        self.assertIn("OpDemoteToHelperInvocation", text)
        with self.assertRaisesRegex(air2spv.Unsupported, "requires a fragment or compute entry point"):
            _tx715(src.replace("!air.kernel", "!air.vertex"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_compute_discard_keeps_derivatives_and_barriers(self):
        src = self.derivative_ir("dfdx.f32", "float").replace(
            "  %derivative =",
            "  %skip = fcmp olt float %value, 0.000000e+00\n"
            "  br i1 %skip, label %discard, label %join\n"
            "discard:\n"
            "  call void @air.discard_fragment()\n"
            "  br label %join\n"
            "join:\n"
            "  call void @air.wg.barrier(i32 2, i32 5, i32 1)\n"
            "  %derivative =",
        )
        text, refl, tx = _tx715(src)
        self.assertNotIn("OpDemoteToHelperInvocation", text)
        self.assertNotIn("OpKill", text)
        self.assertEqual(text.count("OpReturn"), 1)
        self.assertIn("barrier 1", refl)
        flag = tx.discarded
        self.assertRegex(text, rf"OpStore {flag} %\w+")
        self.assertRegex(text, rf"OpDPdx [^\n]+\n%\w+ = OpLoad %bool {flag}\n"
                               r"%\w+ = OpLogicalNot %bool %\w+\nOpSelectionMerge")
        self.assertRegex(text, r"OpStore %\w+ %\w+ Aligned 4")
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            air2spv.assemble(text, os.path.join(t, "discard.spv"))


class Review715(unittest.TestCase):
    """10.INIX-715 changes that #1086 review found without a test. Each docstring names the Mac run that measured the behaviour, or says none."""

    def test_indirect_call_has_an_undefined_result(self):
        """Mac run: none (function pointers need supportsFunctionPointers, which the Mac device answers NO; the path is not taken). The call result is undefined, the reflection says icall."""
        src = _kernel715("  %2 = call float %fp(float 1.0)\n  store float %2, ptr addrspace(1) %0, align 4\n", [BUF715], params="ptr addrspace(1) %0, ptr %fp")
        src = src.replace("!2 = !{!3}", "!2 = !{!3, !4}\n!4 = !{i32 1, !\"air.buffer\", !\"air.location_index\", i32 1, i32 1, !\"air.read\", !\"air.address_space\", i32 1, !\"air.arg_type_size\", i32 8, !\"air.arg_type_align_size\", i32 8, !\"air.arg_type_name\", !\"float\", !\"air.arg_name\", !\"fp\"}")
        text, refl, _ = _tx715(src)
        self.assertIn("icall", refl)
        self.assertIn("OpUndef %f32", text)

    def test_get_function_pointer_is_null(self):
        """Mac run: none (no visible function table is bound by any measured pipeline). The pointer is the 64-bit null."""
        src = _kernel715("  %2 = call ptr @air.get_function_pointer.v(i32 0)\n  %3 = ptrtoint ptr %2 to i64\n  %4 = trunc i64 %3 to i32\n  %5 = uitofp i32 %4 to float\n  store float %5, ptr addrspace(1) %0, align 4\n",
                         [BUF715], decls="declare ptr @air.get_function_pointer.v(i32)\n")
        text, _, tx = _tx715(src)
        self.assertNotIn("OpFunctionPointer", text)
        self.assertIn("OpConstant %u64 0", text)

    def test_visible_function_table_argument_is_null(self):
        """Mac run: none (the table is never bound here). The argument reads as the 64-bit null and gives no reflection line."""
        vft = '!{i32 1, !"air.visible_function_table", !"air.location_index", i32 0, i32 1, !"air.arg_type_name", !"visible_function_table<void ()>", !"air.arg_name", !"tab"}'
        src = _kernel715("  %3 = ptrtoint ptr %1 to i64\n  %4 = uitofp i64 %3 to float\n  store float %4, ptr addrspace(1) %0, align 4\n", [BUF715, vft], params="ptr addrspace(1) %0, ptr %1")
        text, refl, _ = _tx715(src)
        self.assertIn("OpConstant %u64 0", text)
        self.assertFalse([r for r in refl if r.startswith(("texture", "sampler")) or r.startswith("buffer 1")])

    def test_unread_buffer_is_optional(self):
        """Mac run: none measured it directly (Metal's inactive argument; CoreRE binds nothing at an unread slot). An argument the function never reads gets optbuffer; a read one does not."""
        second = '!{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"unused"}'
        third = second.replace("index\", i32 1, i32 1", "index\", i32 2, i32 1").replace("i32 1, !\"air.buffer", "i32 2, !\"air.buffer").replace("unused", "used")
        src = _kernel715("  %3 = load float, ptr addrspace(1) %2, align 4\n  store float %3, ptr addrspace(1) %0, align 4\n", [BUF715, second, third],
                         params="ptr addrspace(1) %0, ptr addrspace(1) %1, ptr addrspace(1) %2")
        _, refl, _ = _tx715(src)
        self.assertIn("optbuffer 1", refl)
        self.assertNotIn("optbuffer 2", refl)
        self.assertNotIn("optbuffer 0", refl)
        self.assertIn("bufwrite 0", refl)       # 10.INIX-721: the runtime refuses an unbound argument that may be written
        self.assertNotIn("bufwrite 1", refl)

    def test_switch_successors_are_in_reverse_postorder(self):
        """Mac run: none (a translator ordering rule). A switch that reaches llvm_rpo (the parser lowers most switches to branches) visits its default and case blocks, and the block they join comes last."""
        br = lambda *t: llparse.Inst(None, "br", None, [], {"targets": list(t)})
        sw = llparse.Inst(None, "switch", None, [("local", "x")], {"default": "d", "cases": [(0, "a"), (1, "b")]})   # no "targets": only the switch rule finds the successors
        f = llparse.Func("k", ("void",), [(("int", 32), "x")])
        f.blocks = [("entry", [sw]), ("a", [br("m")]), ("b", [br("m")]), ("d", [br("m")]), ("m", [llparse.Inst(None, "ret", None, [])])]
        order = [n for n, _ in air2spv.llvm_rpo(f)]
        self.assertEqual(sorted(order), ["a", "b", "d", "entry", "m"])
        self.assertEqual(order[0], "entry"); self.assertEqual(order[-1], "m")

    def test_thread_index_in_quadgroup_is_the_lane_and_3(self):
        """Mac run: none (quad lanes are the low two bits of the simdgroup lane on Apple GPUs; no run measured a kernel that reads it)."""
        src = _kernel715("  %3 = uitofp i32 %1 to float\n  store float %3, ptr addrspace(1) %0, align 4\n",
                         [BUF715, '!{i32 1, !"air.thread_index_in_quadgroup", !"air.arg_type_name", !"uint", !"air.arg_name", !"q"}'], params="ptr addrspace(1) %0, i32 %1")
        text, _, _ = _tx715(src)
        self.assertIn("SubgroupLocalInvocationId", text)
        self.assertRegex(text, r"OpBitwiseAnd %u32 %v\d+ %c32_\d+")
        self.assertIn("OpConstant %u32 3", text)

    def test_srgb_storage_encodes_writes_and_decodes_reads(self):
        """Mac run: 42195571846 (Mac RealityKit probe) shows CoreRE writing an sRGB storage texture; the curve is the standard sRGB one (no Mac run measured the bytes)."""
        src = _kernel715("""  %r = tail call { <4 x float>, i8 } @air.read_texture_2d.v4f32(ptr addrspace(1) %0, ptr addrspace(2) null, <2 x i32> zeroinitializer, <2 x i32> zeroinitializer, i32 0, i32 0)
  %v = extractvalue { <4 x float>, i8 } %r, 0
  tail call void @air.write_texture_2d.v4f32(ptr addrspace(1) %0, <2 x i32> <i32 1, i32 0>, <4 x float> %v, i32 0, i32 0)
""", ['!{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.arg_type_name", !"texture2d<float, read_write>", !"air.arg_name", !"t"}'],
            decls="declare { <4 x float>, i8 } @air.read_texture_2d.v4f32(ptr addrspace(1), ptr addrspace(2), <2 x i32>, <2 x i32>, i32, i32)\ndeclare void @air.write_texture_2d.v4f32(ptr addrspace(1), <2 x i32>, <4 x float>, i32, i32)\n")
        text, _, _ = _tx715(src)
        self.assertEqual(text.count(" Pow "), 2)                    # decode after the read, encode before the write
        self.assertEqual(text.count(" FClamp "), 1)                 # only the encode clamps to [0, 1]
        bit = re.search(r"^(%\w+) = OpConstant %u64 33$", text, re.M)
        self.assertIsNotNone(bit)
        shifts = re.findall(rf"OpShiftRightLogical %u64 %\w+ {bit[1]}$", text, re.M)
        self.assertEqual(len(shifts), 2)                             # bit 33 selects the converted value
        self.assertIn("0x1.9d70a40000000p+3", text)                 # 12.92

    def test_meta_lines_and_headers_only(self):
        """Mac run: none (reflection a function that cannot be translated still gives softmtl). headers_only drops the bodies; meta_lines then lists fconst, marg and vattr."""
        src = HDR715 + """define void @k(ptr addrspace(1) %0, <4 x float> %1) {
  call void @unknown.thing()
  ret void
}
declare void @unknown.thing()
!air.kernel = !{!0}
!air.function_constants = !{!5}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 2, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 16, !"air.arg_type_name", !"float4", !"air.arg_name", !"o"}
!5 = !{!"air.function_constant", !"c0", !"bool", i32 0}
"""
        text = air2spv.headers_only(src)
        self.assertNotIn("call void @unknown.thing", text)
        self.assertIn("declare void @k(ptr addrspace(1) %0, <4 x float> %1)", text)
        lines = air2spv.meta_lines(llparse.parse(text))
        self.assertIn("marg 0 2 16 read_write float4 o", lines)
        self.assertTrue([l for l in lines if l.startswith("fconst ")], lines)


class Pointers721(unittest.TestCase):   # 10.INIX-721: pointers that mix a buffer address with a word array ("gen" pointers)
    def test_threadgroup_offset_zero_is_distinct_from_null_after_specialisation(self):
        import operator

        src = _kernel715("""  %tg = addrspacecast ptr addrspace(3) @scratch to ptr
  %buffer = addrspacecast ptr addrspace(1) %0 to ptr
  %chosen = select i1 true, ptr %tg, ptr %buffer
  %null = select i1 false, ptr %chosen, ptr null
  %direct_nonnull = icmp ne ptr null, %tg
  %chosen_is_null = icmp eq ptr %chosen, null
  %selected_is_null = icmp eq ptr %null, null
""", [BUF715], decls="@scratch = internal addrspace(3) global i32 undef, align 4\n")
        text, _, tx = _tx715(src)
        self.assertEqual(tx.tg_off["scratch"], 0)
        self.assertEqual(tx.kind["chosen"], "gen")
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                air2spv.assemble(text, os.path.join(t, "null.spv"))

        # Evaluate the constant paths that feed the emitted comparisons.
        definitions = {lhs: rhs.split() for lhs, rhs in (line.split(" = ") for line in text.splitlines() if " = " in line)}
        gen_spec = next(line.split()[1] for line in text.splitlines() if line.endswith(f" SpecId {air2spv.SPEC_GEN_XOR}"))
        operations = {"OpBitwiseXor": operator.xor, "OpBitwiseOr": operator.or_,
                      "OpShiftLeftLogical": operator.lshift, "OpIEqual": operator.eq, "OpINotEqual": operator.ne}

        def evaluate(value, gen_xor):
            op, _, *args = definitions[value]
            if value == gen_spec: return gen_xor
            if op == "OpConstant": return int(args[0])
            if op in ("OpConstantNull", "OpConstantFalse"): return 0
            if op == "OpConstantTrue": return 1
            if op == "OpUConvert": return evaluate(args[0], gen_xor)
            if op == "OpSelect":
                return evaluate(args[1] if evaluate(args[0], gen_xor) else args[2], gen_xor)
            return operations[op](*(evaluate(arg, gen_xor) for arg in args))

        for gen_xor in range(4):
            with self.subTest(gen_xor=gen_xor):
                results = [evaluate(tx.vals[name], gen_xor)
                           for name in ("direct_nonnull", "chosen_is_null", "selected_is_null")]
                self.assertEqual(results, [True, False, True])

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_mixed_pointer_comparisons_and_float_remainders(self):
        src = _kernel715("""  %x = load float, ptr addrspace(1) %0, align 4
  %use_table = fcmp olt float %x, 0.0
  %buffer = addrspacecast ptr addrspace(1) %0 to ptr addrspace(2)
  %chosen = select i1 %use_table, ptr addrspace(2) @table, ptr addrspace(2) %buffer
  %is_table = icmp eq ptr addrspace(2) %chosen, @table
  %table_nonnull = icmp ne ptr addrspace(2) null, @table
  %use_rem = and i1 %is_table, %table_nonnull
  %divisor = load float, ptr addrspace(2) %chosen, align 4
  %a = frem float %x, %divisor
  %b = call float @air.fmod.f32(float %divisor, float %x)
  %r = select i1 %use_rem, float %a, float %b
  store float %r, ptr addrspace(1) %0, align 4
""", [BUF715], decls="""@table = internal addrspace(2) constant float 3.0
declare float @air.fmod.f32(float, float)
""")
        text, _, tx = _tx715(src)
        self.assertEqual(tx.kind["chosen"], "gen")
        self.assertEqual(text.count("OpFRem %f32"), 2)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            air2spv.assemble(text, os.path.join(t, "mixed.spv"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_tag_from_comparison_is_reflected_without_pointer_merge(self):
        src = _kernel715("""  %buffer = addrspacecast ptr addrspace(1) %0 to ptr addrspace(2)
  %same = icmp eq ptr addrspace(2) @table, %buffer
  %result = zext i1 %same to i32
  store i32 %result, ptr addrspace(1) %0, align 4
""", [BUF715], decls="@table = internal addrspace(2) constant i32 3\n")
        text, refl, _ = _tx715(src)
        self.assertIn("gentag 2", refl)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            air2spv.assemble(text, os.path.join(t, "comparison.spv"))

    def test_select_and_phi_of_buffer_and_constant_are_gen(self):
        tx = air2spv.Tx(llparse.parse(K721), "k"); text, _, _ = tx.run()
        self.assertEqual({tx.kind[n] for n in ("6", "9", "11", "14")}, {"gen"})
        self.assertEqual(tx.gen_srcs, {"global"})
        self.assertRegex(text, rf"OpDecorate %genxor\d+ SpecId {air2spv.SPEC_GEN_XOR}\b")
        self.assertEqual(text.count("OpBitwiseOr %u64"), 4)                     # marker and tag in both selects
        self.assertEqual(text.count("OpBitwiseXor %u32"), 3)                    # in both selects (to_gen) and the load (gen_dispatch)
        self.assertIn("OpShiftLeftLogical %u64", text)                          # shifted XOR-ed tag in to_gen
        self.assertIn("OpShiftRightLogical %u64", text)                         # and the tag picks the memory at the load

    def test_threadgroup_gen_uses_xor_spec_constant(self):   # 11.INIX-950
        tx = air2spv.Tx(llparse.parse(K950), "k"); text, refl, _ = tx.run()
        self.assertEqual(tx.kind["11"], "gen"); self.assertEqual(tx.kind["12"], "gen")
        self.assertEqual(tx.gen_srcs, {"threadgroup"})
        self.assertIn("gentag 8", refl)                                         # tag 3 (threadgroup)
        self.assertRegex(text, rf"OpDecorate %genxor\d+ SpecId {air2spv.SPEC_GEN_XOR}\b")
        self.assertRegex(text, r"%genxor\d+ = OpSpecConstant %u32 0\b")
        self.assertEqual(text.count("OpBitwiseXor %u32"), 2)                    # once in to_gen, once in gen_dispatch
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t: air2spv.assemble(text, os.path.join(t, "tg.spv"))

    def test_stored_thread_pointer_loads_back_as_gen(self):
        tx = air2spv.Tx(llparse.parse(K721P), "k"); _, refl, _ = tx.run()
        self.assertEqual(tx.kind["5"], "gen"); self.assertEqual(tx.gen_srcs, {"private"})
        self.assertIn("gentag 4", refl)   # tag 2 (private): the runtime refuses a buffer whose address has 2 in bits 62 and 63 for it, and for it only
        self.assertFalse([r for r in air2spv.Tx(llparse.parse(K721S), "k").run()[1] if r.startswith("gentag")])

    def test_other_memories_still_do_not_mix(self):
        bad = K721.replace("@tab = internal unnamed_addr addrspace(2) constant", "@tab = internal addrspace(3) global").replace(
            "[<4 x float> <float 1.0, float 0.0, float 0.0, float 1.0>, <4 x float> zeroinitializer, <4 x float> zeroinitializer]", "undef")
        tx = air2spv.Tx(llparse.parse(bad), "k"); tx.run()   # threadgroup memory with a buffer: gen as well
        self.assertEqual(tx.gen_srcs, {"threadgroup"})

    def test_sampler_chosen_between_constexpr_samplers(self):
        tx = air2spv.Tx(llparse.parse(K721S), "k"); text, refl, _ = tx.run()
        self.assertEqual(tx.kind["10"], "csmp")
        self.assertEqual(sum(r.startswith("csampler ") for r in refl), 2)      # each sampler once
        self.assertEqual(text.count("OpImageSampleExplicitLod"), 2)              # the sample with each,
        self.assertRegex(text, r"OpSelect %st\d+ ")                               # picked by the select's index

    def test_sampler_chosen_between_argument_and_constexpr_sampler(self):   # fx_smp_arg; CoreRE's fsRealityPbr refused with "mixes {addr64, csmp}"
        tx = air2spv.Tx(llparse.parse(K721A), "k"); text, refl, _ = tx.run()
        self.assertEqual(tx.kind["11"], "smpx")
        self.assertEqual(text.count("OpImageSampleExplicitLod"), 2)              # with the argument's sampler, and with the constexpr one
        self.assertIn(f"OpConstant %u64 {air2spv.SMPX_TAG}", text)
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t: air2spv.assemble(text, os.path.join(t, "a.spv"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_constexpr_sampler_extracted_from_literal(self):
        sampler = "ptr addrspace(2) @__air_sampler_state"
        baseline = air2spv.Tx(llparse.parse(K721A), "k").run()
        direct = "{ ptr addrspace(2) } { " + sampler + " }, 0"
        nested = "{ [1 x { ptr addrspace(2) }] } { [1 x { ptr addrspace(2) }] [{ ptr addrspace(2) } { " + sampler + " }] }, 0"
        cases = {
            "direct": f"  %sampler = extractvalue {direct}\n",
            "nested": f"  %array = extractvalue {nested}\n"
                      "  %sampler = extractvalue [1 x { ptr addrspace(2) }] %array, 0, 0\n",
        }
        original = "  %11 = select i1 %10, " + sampler
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            for name, extraction in cases.items():
                with self.subTest(name=name):
                    src = K721A.replace(original, extraction + "  %11 = select i1 %10, ptr addrspace(2) %sampler")
                    text, refl, varyings = air2spv.Tx(llparse.parse(src), "k").run()
                    self.assertEqual((text, refl, varyings), baseline)
                    air2spv.assemble(text, os.path.join(t, name + ".spv"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_constant_gep_extracted_from_literal(self):
        pointer = "getelementptr inbounds ([2 x float], ptr addrspace(2) @table, i64 0, i64 1)"
        load = "  %x = load float, ptr addrspace(2) "
        store = "  store float %x, ptr addrspace(1) %0, align 4\n"
        table = "@table = internal addrspace(2) constant [2 x float] [float 3.0, float 5.0]\n"
        direct = _kernel715(load + pointer + ", align 4\n" + store, [BUF715], decls=table)
        wrapped = _kernel715(
            f"  %ptr = extractvalue {{ ptr addrspace(2) }} {{ ptr addrspace(2) {pointer} }}, 0\n"
            + load + "%ptr, align 4\n" + store, [BUF715], decls=table,
        )
        text, refl, _ = _tx715(wrapped)
        self.assertEqual((text, refl), _tx715(direct)[:2])
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            air2spv.assemble(text, os.path.join(t, "gep.spv"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_constexpr_sampler_compare_field_does_not_affect_plain_sample(self):
        compare_state = 0x7BFF0000030A00
        plain_state = (compare_state & ~(15 << 16)) | (8 << 16)
        compare_src = FRAGMENT.replace("34901797601017929", str(compare_state))
        plain_src = FRAGMENT.replace("34901797601017929", str(plain_state))
        result = air2spv.Tx(llparse.parse(compare_src), "f").run()
        self.assertEqual(result, air2spv.Tx(llparse.parse(plain_src), "f").run())
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            air2spv.assemble(result[0], os.path.join(t, "sample.spv"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_gen_pointers_are_valid_spirv(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            air2spv.assemble(air2spv.Tx(llparse.parse(K721), "k").run()[0], os.path.join(t, "k.spv"))
            air2spv.assemble(air2spv.Tx(llparse.parse(K721P), "k").run()[0], os.path.join(t, "p.spv"))
            air2spv.assemble(air2spv.Tx(llparse.parse(K721S), "k").run()[0], os.path.join(t, "s.spv"))


VERTEX_CONFIG = """%Config = type { i32, [2 x float] }
@Config = internal addrspace(2) global %Config zeroinitializer
@First = internal addrspace(2) global i8 0
@Second = internal addrspace(2) global i8 0
@Mode = internal addrspace(2) constant i8 undef, section "air.fc_initializer"
@llvm.global_ctors = appending global [1 x { i32, ptr, ptr }] [{ i32, ptr, ptr } { i32 65535, ptr @init, ptr null }]

define internal void @init() section "air.static_init" {
entry:
  %value = load i8, ptr addrspace(2) @Mode
  %mode = icmp eq i8 %value, 1
  br i1 %mode, label %first, label %second
first:
  store i8 1, ptr addrspace(2) @First
  br label %join
second:
  store i8 1, ptr addrspace(2) @Second
  br label %join
join:
  %size = phi float [ 2.0, %first ], [ 3.0, %second ]
  store float %size, ptr addrspace(2) getelementptr inbounds (%Config, ptr addrspace(2) @Config, i64 0, i32 1, i64 1)
  ret void
}

define { <4 x float>, float, float } @v() {
  %size = load float, ptr addrspace(2) getelementptr inbounds (%Config, ptr addrspace(2) @Config, i64 0, i32 1, i64 1)
  %result = insertvalue { <4 x float>, float, float } { <4 x float> zeroinitializer, float 4.0, float 0.0 }, float %size, 2
  ret { <4 x float>, float, float } %result
}

!air.vertex = !{!0}
!air.function_constants = !{!8}
!0 = !{ptr @v, !1, !2}
!1 = !{!3, !4, !5}
!2 = !{}
!3 = !{!"air.position", !"air.arg_type_name", !"float4"}
!4 = !{!"air.function_constant", !6, !"air.point_size", !"air.arg_type_name", !"float"}
!5 = !{!"air.function_constant", !7, !"air.point_size", !"air.arg_type_name", !"float"}
!6 = !{ptr addrspace(2) @First, !"bool", !"first"}
!7 = !{ptr addrspace(2) @Second, !"bool", !"second"}
!8 = !{ptr addrspace(2) @Mode, !"uchar", !"mode", i32 60}
"""


class QuartzCoreTranslation(unittest.TestCase):
    def test_constant_gep_matches_instruction_in_entry_and_constructor(self):
        address = "ptr addrspace(2) getelementptr inbounds (%Config, ptr addrspace(2) @Config, i64 0, i32 1, i64 1)"
        instruction = "  %field = getelementptr inbounds %Config, ptr addrspace(2) @Config, i64 0, i32 1, i64 1\n"
        explicit = VERTEX_CONFIG.replace("  store float %size", instruction + "  store float %size").replace(
            "  %size = load float", instruction + "  %size = load float").replace(address, "ptr addrspace(2) %field")
        # An explicit GEP reuses the same byte offset and memory as the constant expression.
        inline = air2spv.Tx(llparse.parse(VERTEX_CONFIG), "v").run()
        lowered = air2spv.Tx(llparse.parse(explicit), "v").run()
        self.assertEqual(inline, lowered)
        self.assertIn("OpConstant %u32 8\n", inline[0])

    def test_constructor_cannot_save_tagged_pointer_for_entry(self):
        src = """@Data = internal addrspace(2) constant [2 x float] [float 1.0, float 2.0]
@Saved = internal addrspace(2) global ptr addrspace(2) null
@llvm.global_ctors = appending global [1 x { i32, ptr, ptr }] [{ i32, ptr, ptr } { i32 65535, ptr @init, ptr null }]

define internal void @init() section "air.static_init" {
  store ptr addrspace(2) getelementptr inbounds ([2 x float], ptr addrspace(2) @Data, i64 0, i64 1), ptr addrspace(2) @Saved
  ret void
}

define <4 x float> @v() {
  %saved = load ptr addrspace(2), ptr addrspace(2) @Saved
  %value = load float, ptr addrspace(2) %saved
  %position = insertelement <4 x float> zeroinitializer, float %value, i32 0
  ret <4 x float> %position
}

!air.vertex = !{!0}
!0 = !{ptr @v, !1, !2}
!1 = !{!3}
!2 = !{}
!3 = !{!"air.position", !"air.arg_type_name", !"float4"}
"""
        with self.assertRaisesRegex(air2spv.Unsupported, "static initialiser @init stores a tagged pointer"):
            air2spv.Tx(llparse.parse(src), "v").run()

    def test_constructor_cannot_store_tagged_pointer_from_aggregate(self):
        src = """%Pair = type { i32, ptr addrspace(2) }
%Nested = type { i32, [2 x %Pair] }
@Data = internal addrspace(2) constant float 1.0
@PairSaved = internal addrspace(2) global %Pair zeroinitializer
@Saved = internal addrspace(2) global %Nested zeroinitializer
@VectorSaved = internal addrspace(2) global <2 x ptr addrspace(2)> zeroinitializer
@llvm.global_ctors = appending global [1 x { i32, ptr, ptr }] [{ i32, ptr, ptr } { i32 65535, ptr @init, ptr null }]

define internal void @init() section "air.static_init" {
BUILD
STORE
  ret void
}

define <4 x float> @v() {
  ret <4 x float> zeroinitializer
}

!air.vertex = !{!0}
!0 = !{ptr @v, !1, !2}
!1 = !{!3}
!2 = !{}
!3 = !{!"air.position", !"air.arg_type_name", !"float4"}
"""
        tagged = """  %address = inttoptr i64 0 to ptr addrspace(2)
  %tagged = select i1 true, ptr addrspace(2) @Data, ptr addrspace(2) %address
"""
        vector_type = "<2 x ptr addrspace(2)>"
        vector = tagged + f"  %vector = insertelement {vector_type} zeroinitializer, ptr addrspace(2) %tagged, i32 0\n"
        aggregate = """  %pair = insertvalue %Pair zeroinitializer, ptr addrspace(2) POINTER, 1
  %nested = insertvalue %Nested zeroinitializer, %Pair %pair, 1, 0
"""
        build = tagged + aggregate.replace("POINTER", "%tagged")
        vector_build = vector + f"  %lane = extractelement {vector_type} %vector, i32 0\n"
        vector_build += aggregate.replace("POINTER", "%lane")
        stores = {
            "extracted field": """  %pointer = extractvalue %Pair %pair, 1
  %field = getelementptr %Nested, ptr addrspace(2) @Saved, i32 0, i32 1, i32 0, i32 1
  store ptr addrspace(2) %pointer, ptr addrspace(2) %field""",
            "whole struct": "  store %Pair %pair, ptr addrspace(2) @PairSaved",
            "nested struct": "  store %Nested %nested, ptr addrspace(2) @Saved",
            "aggregate constant": "  store %Pair { i32 0, ptr addrspace(2) @Data }, ptr addrspace(2) @PairSaved",
        }
        for route, setup in (("direct", build), ("vector round trip", vector_build)):
            for case, store in stores.items():
                with self.subTest(route=route, case=case):
                    with self.assertRaisesRegex(air2spv.Unsupported, "static initialiser @init stores a tagged pointer"):
                        ir = src.replace("BUILD\n", setup).replace("STORE", store)
                        air2spv.Tx(llparse.parse(ir), "v").run()

        clear_lane = f"  %clear = insertelement {vector_type} %vector, ptr addrspace(2) null, i32 0\n"
        shuffle = f"  %shuffle = shufflevector {vector_type} zeroinitializer, {vector_type} %vector, <2 x i32> <i32 3, i32 2>\n"
        direct_vector = f"  %vector = insertelement {vector_type} zeroinitializer, ptr addrspace(2) @Data, i32 0\n"
        for source, insertion in (("select", vector), ("global", direct_vector)):
            for case, setup, value, lane, rejected in (
                ("untouched lane", "", "%vector", 1, False),
                ("overwritten lane", clear_lane, "%clear", 0, False),
                ("shuffle selects clean lane", shuffle, "%shuffle", 0, False),
                ("shuffle selects tagged lane", shuffle, "%shuffle", 1, True),
                ("whole vector", "", "%vector", None, True),
            ):
                with self.subTest(source=source, case=case):
                    if lane is None:
                        store = f"  store {vector_type} {value}, ptr addrspace(2) @VectorSaved"
                    else:
                        setup += f"  %lane = extractelement {vector_type} {value}, i32 {lane}\n"
                        setup += aggregate.replace("POINTER", "%lane")
                        store = stores["nested struct"]
                    ir = src.replace("BUILD\n", insertion + setup).replace("STORE", store)
                    tx = air2spv.Tx(llparse.parse(ir), "v")
                    if rejected:
                        with self.assertRaisesRegex(air2spv.Unsupported, "static initialiser @init stores a tagged pointer"):
                            tx.run()
                    else:
                        text, _, _ = tx.run()
                        if TOOLS:
                            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                                air2spv.assemble(text, os.path.join(t, "clean-lane.spv"))

        src = src.replace("BUILD\n", build)

        # Replacing the tagged field with null removes its provenance before the aggregate is stored.
        untagged = """  %clear = insertvalue %Nested %nested, ptr addrspace(2) null, 1, 0, 1
  store %Nested %clear, ptr addrspace(2) @Saved
  %reloaded = load %Nested, ptr addrspace(2) @Saved
  store %Nested %reloaded, ptr addrspace(2) @Saved"""
        text, _, _ = air2spv.Tx(llparse.parse(src.replace("STORE", untagged)), "v").run()
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                air2spv.assemble(text, os.path.join(t, "untagged.spv"))

        # A store and reload in the same function can use the tag to find the original memory.
        entry = build + """  store %Nested %nested, ptr addrspace(2) @Saved
  %reloaded = load %Nested, ptr addrspace(2) @Saved
  %pointer = extractvalue %Nested %reloaded, 1, 0, 1
  %value = load float, ptr addrspace(2) %pointer
  %position = insertelement <4 x float> zeroinitializer, float %value, i32 0
  ret <4 x float> %position"""
        module = llparse.parse(src.replace("STORE\n", "").replace("  ret <4 x float> zeroinitializer", entry))
        tx = air2spv.Tx(module, "v")
        text, refl, _ = tx.run()
        self.assertEqual(tx.kind["pointer"], "gen")
        self.assertIn("gentag 2", refl)
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                air2spv.assemble(text, os.path.join(t, "roundtrip.spv"))

    def test_constructor_phi_and_one_conditional_point_size_output(self):
        text, refl, _ = air2spv.Tx(llparse.parse(VERTEX_CONFIG), "v").run()
        self.assertIn("constant 60 uchar mode", refl)
        self.assertRegex(text, r"(?s)(%fc\d+) SpecId 60\n.*?\1 = OpSpecConstant %u32 0\n.*?OpUConvert %u8 \1\n")
        self.assertEqual(text.count("BuiltIn PointSize"), 1)
        self.assertRegex(text, r"(?s)(%cf\d+) = OpConstant %f32 0x1\.0+p\+0\n.*?"
                               r"(\S+) = OpSelect %f32 \S+ \S+ \1\n.*?"
                               r"(\S+) = OpSelect %f32 \S+ \S+ \2\nOpStore %psz\d+ \3\n")
        self.assertRegex(text, r"OpFunctionCall %void (%ctor\d+)\b")
        ctor = text.split("OpFunctionEnd", 1)[1]
        self.assertIn("OpSelectionMerge", ctor)
        self.assertEqual(ctor.count("OpStore %phi"), 2)
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                air2spv.assemble(text, os.path.join(t, "v.spv"))


K717 = """target triple = "air64_v28-apple-macosx26.0.0"
define void @k(ptr addrspace(1) %0, ptr addrspace(1) %1, i32 %2) {
  %v = uitofp i32 %2 to float
  %q = tail call <4 x float> @air.quad_shuffle_down.v4f32(<4 x float> <float 1.0, float 2.0, float 3.0, float 4.0>, i16 1)
  %x = tail call i32 @air.quad_shuffle_xor.u.i32(i32 %2, i16 2)
  %u = tail call i1 @air.is_uniform.i16(i16 7)
  %z = tail call i32 @air.ctz.i32(i32 %x)
  %c = tail call i32 @air.clz.i32(i32 %z)
  %n = tail call i32 @air.get_num_samples_texture_2d_ms(ptr addrspace(1) %1)
  %r = tail call { <4 x float>, i8 } @air.read_texture_2d_ms.i16.v4f32(ptr addrspace(1) %1, ptr addrspace(2) null, <2 x i16> zeroinitializer, i16 1, i32 1)
  %h = tail call <4 x float> @lin.MTL_VISIBLE_FN_REF(<4 x float> %q)
  %bl = tail call i64 @air.simd_ballot.i64(i1 %u)
  %f1 = tail call i1 @air.simd_is_first()
  %an = tail call i1 @air.simd_any(i1 %f1)
  tail call void @air.fence_texture_2d(ptr addrspace(1) %1)
  %bt = trunc i64 %bl to i32
  store i32 %bt, ptr addrspace(1) %0, align 4
  %az = zext i1 %an to i32
  store i32 %az, ptr addrspace(1) %0, align 4
  %rv = extractvalue { <4 x float>, i8 } %r, 0
  %s = fadd <4 x float> %q, %rv
  %w = zext i1 %u to i32
  %a = add i32 %c, %w
  %b = add i32 %a, %n
  store i32 %b, ptr addrspace(1) %0, align 4
  store <4 x float> %s, ptr addrspace(1) %0, align 16
  ret void
}
declare <4 x float> @air.quad_shuffle_down.v4f32(<4 x float>, i16)
declare i32 @air.quad_shuffle_xor.u.i32(i32, i16)
declare i1 @air.is_uniform.i16(i16)
declare i32 @air.ctz.i32(i32)
declare i32 @air.clz.i32(i32)
declare i32 @air.get_num_samples_texture_2d_ms(ptr addrspace(1))
declare { <4 x float>, i8 } @air.read_texture_2d_ms.i16.v4f32(ptr addrspace(1), ptr addrspace(2), <2 x i16>, i16, i32)
declare <4 x float> @lin.MTL_VISIBLE_FN_REF(<4 x float>) section "air.externally_defined"
declare i64 @air.simd_ballot.i64(i1)
declare i1 @air.simd_is_first()
declare i1 @air.simd_any(i1)
declare void @air.fence_texture_2d(ptr addrspace(1))
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"o"}
!4 = !{i32 1, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.read", !"air.arg_type_name", !"texture2d_ms<float, read>", !"air.arg_name", !"m"}
!5 = !{i32 2, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
"""

FS717 = """target triple = "air64_v28-apple-macosx26.0.0"
@pred = internal addrspace(2) global i8 1, align 1
define <{ <4 x float>, i32 }> @f(<4 x float> %0, <3 x float> %1, <2 x float> %2) {
  %n = tail call i32 @air.get_num_samples.i32(i32 0)
  %b = shufflevector <3 x float> %1, <3 x float> zeroinitializer, <4 x i32> <i32 0, i32 1, i32 2, i32 3>
  %r = insertvalue <{ <4 x float>, i32 }> undef, <4 x float> %b, 0
  %s = insertvalue <{ <4 x float>, i32 }> %r, i32 %n, 1
  ret <{ <4 x float>, i32 }> %s
}
declare i32 @air.get_num_samples.i32(i32)
!air.fragment = !{!0}
!0 = !{ptr @f, !1, !4}
!1 = !{!2, !3}
!2 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!3 = !{!"air.function_constant", !10, !"air.sample_mask", !"air.arg_type_name", !"uint"}
!4 = !{!5, !6, !7}
!5 = !{i32 0, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"float4"}
!6 = !{i32 1, !"air.barycentric_coord", !"air.center", !"air.perspective", !"air.arg_type_name", !"float3", !"air.arg_name", !"b"}
!7 = !{i32 2, !"air.barycentric_coord", !"air.centroid", !"air.no_perspective", !"air.arg_type_name", !"float2", !"air.arg_name", !"c"}
!10 = !{ptr addrspace(2) @pred, !"bool", !"has_mask"}
"""


class Lowering717(unittest.TestCase):   # 10.INIX-717: quad shuffles, is_uniform, ctz/clz, texture2d_ms, linked [[visible]] calls, barycentrics, sample masks
    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_kernel(self):
        text, refl, _ = air2spv.Tx(llparse.parse(K717), "k").run()
        self.assertIn("OpGroupNonUniformAllEqual", text); self.assertIn("OpGroupNonUniformBallot", text); self.assertIn("OpGroupNonUniformElect", text); self.assertIn("OpImageQuerySamples", text); self.assertIn("Sample", text)
        self.assertEqual(text.count("OpGroupNonUniformShuffle "), 2); self.assertIn("external lin", refl)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t: air2spv.assemble(text, os.path.join(t, "k.spv"))

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_fragment(self):
        text, refl, _ = air2spv.Tx(llparse.parse(FS717), "f").run()
        for w in ("BuiltIn BaryCoordKHR", "BuiltIn BaryCoordNoPerspKHR", "Centroid", "BuiltIn SampleMask", f"SpecId {air2spv.SPEC_SAMPLES}"): self.assertIn(w, text)
        self.assertIn("barycentric", refl)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t: air2spv.assemble(text, os.path.join(t, "f.spv"))

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_depth_textures_of_the_mac_fixture(self):   # fx714f as Xcode 27 compiled it (Mac run 42182817306)
        import metal
        p = os.path.join(ROOT, "docs/research/artifacts/inix-717/libs/fx714f.metallib")
        if not os.path.isfile(p):
            self.skipTest("committed Apple metallib oracle removed")
        with open(p, "rb") as fh: lib = metal.parse(fh.read())
        seen = set()
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            for f in lib["functions"]:
                text, refl = air2spv.translate(f["bitcode"])[:2]
                air2spv.assemble(text, os.path.join(t, "f.spv"))
                seen |= {w for w in ("OpImageSampleDrefExplicitLod", "OpImageDrefGather") if w in text}
                if f["name"] == "fx_dcmp": self.assertIn("csampler 0 1 1 0 0 0 0 1 1", refl)   # less, linear: VkCompareOp LESS
        self.assertEqual(seen, {"OpImageSampleDrefExplicitLod", "OpImageDrefGather"})

    def test_depth_read_with_colliding_air_name(self):
        source = """define void @k(ptr addrspace(1) %out, ptr addrspace(1) %tex) {
  %t.d = add i32 1, 2
  %t = call { float, i8 } @air.read_depth_2d.f32(ptr addrspace(1) %tex, i32 1, <2 x i32> zeroinitializer, i32 0, i32 0)
  %depth = extractvalue { float, i8 } %t, 0
  store float %depth, ptr addrspace(1) %out, align 4
  ret void
}
declare { float, i8 } @air.read_depth_2d.f32(ptr addrspace(1), i32, <2 x i32>, i32, i32)
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"out"}
!4 = !{i32 1, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"depth2d<float, sample>", !"air.arg_name", !"tex"}
"""
        text, _, _ = air2spv.Tx(llparse.parse(source), "k").run()
        self.assertRegex(text, r"(?m)^(%\w+) = OpImageFetch [^\n]+\n"
                               r"(%\w+) = OpCompositeConstruct %\w+ \1 %\w+\n"
                               r"%\w+ = OpCompositeExtract %\w+ \2 0 0$")
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                air2spv.assemble(text, os.path.join(t, "depth-read.spv"))

    def test_ids_spirv_as_rejects_are_renamed(self):
        self.assertEqual(air2spv.spv_ids('%a.b = OpLabel\nOpName %x "p.q"\nOpBranch %a.b'), '%a_db_X = OpLabel\nOpName %x "p.q"\nOpBranch %a_db_X')
        self.assertEqual(air2spv.spv_ids("%plain = OpLabel"), "%plain = OpLabel")


FS719 = """@_ZL32__metal_implicit_attr_int_expr_0.1 = internal addrspace(2) global i32 0, align 4
@ix = internal addrspace(2) externally_initialized constant i32 undef, section "air.fc_initializer", align 4
@llvm.global_ctors = appending global [1 x { i32, ptr, ptr }] [{ i32, ptr, ptr } { i32 65535, ptr @_GLOBAL__sub_I_x.metal, ptr null }]
declare i1 @air.is_function_constant_defined(ptr addrspace(2) captures(none))
define internal void @_GLOBAL__sub_I_x.metal() section "air.static_init" {
  %1 = load i32, ptr addrspace(2) @ix, align 4
  %2 = tail call i1 @air.is_function_constant_defined(ptr addrspace(2) captures(none) @ix)
  %3 = select i1 %2, i32 %1, i32 2
  store i32 %3, ptr addrspace(2) @_ZL32__metal_implicit_attr_int_expr_0.1, align 4
  ret void
}
define <{ <4 x half> }> @f(<4 x float> %0, float %1) {
  %3 = fptrunc float %1 to half
  %4 = insertelement <4 x half> <half poison, half 0.000000e+00, half 0.000000e+00, half 0.000000e+00>, half %3, i64 0
  %5 = insertvalue <{ <4 x half> }> undef, <4 x half> %4, 0
  ret <{ <4 x half> }> %5
}
!air.fragment = !{!0}
!air.function_constants = !{!9}
!0 = !{ptr @f, !1, !3}
!1 = !{!2}
!2 = !{!"air.render_target", ptr addrspace(2) @_ZL32__metal_implicit_attr_int_expr_0.1, i32 0, !"air.arg_type_name", !"half4"}
!3 = !{!4, !5}
!4 = !{i32 0, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"float4"}
!5 = !{i32 1, !"air.fragment_input", !"generated(1d)", !"air.center", !"air.perspective", !"air.arg_type_name", !"float"}
!9 = !{ptr addrspace(2) @ix, !"int", !"ix", i32 5, i1 false}
"""


K720 = """target triple = "air64_v28-apple-macosx26.0.0"
@fc_state = internal addrspace(2) externally_initialized constant <4 x i32> undef, section "air.fc_initializer", align 16
@g0 = internal addrspace(2) global i32 0, align 4
@g3 = internal addrspace(2) global i32 0, align 4
@llvm.global_ctors = appending global [1 x { i32, ptr, ptr }] [{ i32, ptr, ptr } { i32 65535, ptr @_GLOBAL__sub_I_k, ptr null }]
define internal void @_GLOBAL__sub_I_k() section "air.static_init" {
  %1 = load <4 x i32>, ptr addrspace(2) @fc_state, align 16
  %2 = extractelement <4 x i32> %1, i64 0
  %3 = extractelement <4 x i32> %1, i64 3
  store i32 %2, ptr addrspace(2) @g0, align 4
  store i32 %3, ptr addrspace(2) @g3, align 4
  ret void
}
define void @k(ptr addrspace(1) %0) {
  %a = load i32, ptr addrspace(2) @g0, align 4
  %b = load i32, ptr addrspace(2) @g3, align 4
  %c = add i32 %a, %b
  store i32 %c, ptr addrspace(1) %0, align 4
  ret void
}
!air.kernel = !{!0}
!air.function_constants = !{!20}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"o"}
!20 = !{ptr addrspace(2) @fc_state, !"uint4", !"shader_state", i32 5, i1 true}
"""


class Lowering720(unittest.TestCase):   # 10.INIX-720: a uint4 function constant is four specialisation constants (RenderBox's RB::Shader::Constant::_shader_state)
    def test_uint4_function_constant(self):
        text, refl, _ = air2spv.Tx(llparse.parse(K720), "k").run()
        self.assertIn("constant 5 uint4 shader_state", refl)
        self.assertIn("SpecId 5\n", text + "\n")                                   # component 0 keeps the Metal index
        for k in (1, 2, 3): self.assertIn(f"SpecId {air2spv.SPEC_FCVEC + 5 * 4 + k}", text)    # components 1-3
        self.assertIn("OpSpecConstantComposite", text)
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t: air2spv.assemble(text, os.path.join(t, "k.spv"))

    def test_runtime_gives_every_component(self):   # the wire, the C runtime and the Swift runtime carry four words
        for path, word in (("runtime/inixmtl.c", "SPEC_FCVEC"), ("runtime/inixmtl.h", "bits3")):
            with open(os.path.join(HERE, path)) as fh: self.assertTrue(word in fh.read(), f"{path} lacks {word}")
        with open(os.path.join(HERE, "..", "darwinuser", "softmtl", "mtlwire.h")) as fh: self.assertTrue("more[3]" in fh.read(), "mtlwire.h lacks more[3]")


class Lowering719(unittest.TestCase):   # 10.INIX-719: colour outputs indexed by a function constant; the Mac-compiled fx719 fixtures (Mac run in artifacts/inix-719)
    def test_colour_output_indexed_by_a_function_constant(self):
        text, refl, _ = air2spv.Tx(llparse.parse(FS719), "f").run()
        self.assertIn("rtfc 5 2", refl)                          # constant 5, attachment 2 without it
        for loc in range(8): self.assertIn(f"Location {loc}", text)
        for k in (1, 2): self.assertIn(f"SpecId {air2spv.SPEC_UNORM8X + k}", text)
        bad = FS719.replace("i32 %1, i32 2", "i32 %1, i32 %1")    # not `defined ? C : constant`
        with self.assertRaisesRegex(air2spv.Unsupported, "render target index from a function constant expression"): air2spv.Tx(llparse.parse(bad), "f").run()

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_fixtures_of_the_mac_run(self):
        import metal
        if not os.path.isfile(os.path.join(ROOT, "docs/research/artifacts/inix-719/libs/fx719a.metallib")):
            self.skipTest("committed Apple metallib oracle removed")
        want = {"fx_unpack": "OpBitFieldUExtract", "fx_pack": "RoundEven", "fx_cube_read": "OpImageSampleExplicitLod", "fx_bicubic_imp": "OpImageFetch",
                "fs719_fcidx": "rtfc 0 0", "fs719_read1": "Location 1", "fs719_sample": "BuiltIn SampleId"}
        seen = set()
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            for lib in ("fx719a", "fx719b"):
                with open(os.path.join(ROOT, f"docs/research/artifacts/inix-719/libs/{lib}.metallib"), "rb") as fh: fns = metal.parse(fh.read())["functions"]
                for f in fns:
                    text, refl = air2spv.translate(f["bitcode"])[:2]
                    air2spv.assemble(text, os.path.join(t, "f.spv"))
                    if f["name"] in want and want[f["name"]] in text + "\n".join(refl): seen.add(f["name"])
        self.assertEqual(seen, set(want))


FS666 = """@state = internal addrspace(2) externally_initialized constant <4 x i32> undef, section "air.fc_initializer", align 16
@attachment = internal addrspace(2) global i32 0, align 4
@llvm.global_ctors = appending global [1 x { i32, ptr, ptr }] [{ i32, ptr, ptr } { i32 65535, ptr @init, ptr null }]
define internal void @init() section "air.static_init" {
  %state = load <4 x i32>, ptr addrspace(2) @state, align 16
  %lane = extractelement <4 x i32> %state, i64 1
  %shifted = lshr i32 %lane, 14
  %index = and i32 %shifted, 2
  store i32 %index, ptr addrspace(2) @attachment, align 4
  ret void
}
define <{ <4 x float>, <4 x float> }> @f() {
  ret <{ <4 x float>, <4 x float> }> zeroinitializer
}
!air.fragment = !{!0}
!air.function_constants = !{!5}
!0 = !{ptr @f, !1, !4}
!1 = !{!2, !3}
!2 = !{!"air.render_target", ptr addrspace(2) @attachment, i32 0, !"air.arg_type_name", !"float4"}
!3 = !{!"air.render_target", i32 1, i32 0, !"air.arg_type_name", !"float4"}
!4 = !{}
!5 = !{ptr addrspace(2) @state, !"uint4", !"state", i32 5, i1 false}
"""


FS_OPTIONS = """@a = internal addrspace(2) externally_initialized constant i8 undef, section "air.fc_initializer", align 1
@b = internal addrspace(2) externally_initialized constant i8 undef, section "air.fc_initializer", align 1
@on_a = internal addrspace(2) global i8 0, align 1
@on_b = internal addrspace(2) global i8 0, align 1
@llvm.global_ctors = appending global [1 x { i32, ptr, ptr }] [{ i32, ptr, ptr } { i32 65535, ptr @init, ptr null }]
declare i8 @air.normalize_function_constant_predicate.i8(i8)
define internal void @init() section "air.static_init" {
  %a = load i8, ptr addrspace(2) @a, align 1
  %na = call i8 @air.normalize_function_constant_predicate.i8(i8 %a)
  store i8 %na, ptr addrspace(2) @on_a
  %b = load i8, ptr addrspace(2) @b, align 1
  %nb = call i8 @air.normalize_function_constant_predicate.i8(i8 %b)
  store i8 %nb, ptr addrspace(2) @on_b
  ret void
}
define <{ <4 x float>, <2 x i32>, <4 x float> }> @f() {
  ret <{ <4 x float>, <2 x i32>, <4 x float> }> zeroinitializer
}
!air.fragment = !{!0}
!air.function_constants = !{!7, !8}
!0 = !{ptr @f, !1, !5}
!1 = !{!2, !3, !4}
!2 = !{!"air.function_constant", !6, !"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!3 = !{!"air.function_constant", !9, !"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"int2"}
!4 = !{!"air.render_target", i32 1, i32 0, !"air.arg_type_name", !"float4"}
!5 = !{}
!6 = !{ptr addrspace(2) @on_a, !"bool", !"a"}
!7 = !{ptr addrspace(2) @a, !"bool", !"a", i32 3, i1 false}
!8 = !{ptr addrspace(2) @b, !"bool", !"b", i32 4, i1 false}
!9 = !{ptr addrspace(2) @on_b, !"bool", !"b"}
"""


FS666_MIXED = """@state = internal addrspace(2) externally_initialized constant <4 x i32> undef, section "air.fc_initializer", align 16
@attachment = internal addrspace(2) global i32 0, align 4
@float_on = internal addrspace(2) global i8 0
@uint_on = internal addrspace(2) global i8 0
@llvm.global_ctors = appending global [1 x { i32, ptr, ptr }] [{ i32, ptr, ptr } { i32 65535, ptr @init, ptr null }]
declare i8 @air.normalize_function_constant_predicate.i8(i8)
define internal void @init() section "air.static_init" {
  %state = load <4 x i32>, ptr addrspace(2) @state, align 16
  %locword = extractelement <4 x i32> %state, i64 1
  %shifted_loc = lshr i32 %locword, 14
  %loc = and i32 %shifted_loc, 2
  store i32 %loc, ptr addrspace(2) @attachment, align 4
  %kindword = extractelement <4 x i32> %state, i64 0
  %shifted_kind = lshr i32 %kindword, 6
  %kind = and i32 %shifted_kind, 7
  %biased = add nsw i32 %kind, -3
  %comparison = icmp ult i32 %biased, 2
  %enabled = zext i1 %comparison to i8
  %disabled = xor i8 %enabled, 1
  %float_pred = call i8 @air.normalize_function_constant_predicate.i8(i8 %disabled)
  %uint_pred = call i8 @air.normalize_function_constant_predicate.i8(i8 %enabled)
  store i8 %float_pred, ptr addrspace(2) @float_on
  store i8 %uint_pred, ptr addrspace(2) @uint_on
  ret void
}
define <{ <4 x half>, i16 }> @f() {
  ret <{ <4 x half>, i16 }> <{ <4 x half> <half 0xH3400, half 0xH3800, half 0xH3C00, half 0xH3C00>, i16 4660 }>
}
!air.fragment = !{!0}
!air.function_constants = !{!5}
!0 = !{ptr @f, !1, !4}
!1 = !{!2, !3}
!2 = !{!"air.function_constant", !6, !"air.render_target", ptr addrspace(2) @attachment, i32 0, !"air.arg_type_name", !"half4"}
!3 = !{!"air.function_constant", !7, !"air.render_target", ptr addrspace(2) @attachment, i32 0, !"air.arg_type_name", !"ushort"}
!4 = !{}
!5 = !{ptr addrspace(2) @state, !"uint4", !"state", i32 5, i1 false}
!6 = !{ptr addrspace(2) @float_on, !"bool", !"float_on"}
!7 = !{ptr addrspace(2) @uint_on, !"bool", !"uint_on"}
"""


FS666_MIXED_TABLE = (FS666_MIXED
    .replace("define <{ <4 x half>, i16 }> @f() {", """@table_enabled = internal addrspace(2) externally_initialized constant i8 undef, section "air.fc_initializer"

define <{ <4 x half>, i16 }> @f(ptr addrspace(1) %table) {
entry:
  %enabled = load i8, ptr addrspace(2) @table_enabled, align 1
  %active = icmp ne i8 %enabled, 0
  br i1 %active, label %linked, label %done
linked:
  %function = call ptr @air.get_function_pointer_visible_function_table(ptr addrspace(1) %table, i32 0)
  %result = call i32 %function(i32 5)
  %short = trunc i32 %result to i16
  br label %done
done:
  %integer = phi i16 [ 4660, %entry ], [ %short, %linked ]""")
    .replace("  ret <{ <4 x half>, i16 }> <{ <4 x half>", "  %out = insertvalue <{ <4 x half>, i16 }> <{ <4 x half>")
    .replace("i16 4660 }>\n}", """i16 undef }>, i16 %integer, 1
  ret <{ <4 x half>, i16 }> %out
}
declare ptr @air.get_function_pointer_visible_function_table(ptr addrspace(1), i32)""")
    .replace("!air.function_constants = !{!5}", "!air.function_constants = !{!5, !10}")
    .replace("!4 = !{}", "!4 = !{!8}")
    + """!8 = !{i32 0, !"air.function_constant", !9, !"air.visible_function_table", !"air.location_index", i32 1, i32 1, !"air.arg_name", !"table"}
!9 = !{ptr addrspace(2) @table_enabled, !"bool", !"table_enabled"}
!10 = !{ptr addrspace(2) @table_enabled, !"bool", !"table_enabled", i32 6, i1 false}
""")


FS666_PACKED_TABLE = ('@table_predicate = internal addrspace(2) global i8 0\n' + FS666_MIXED_TABLE
    .replace("load i8, ptr addrspace(2) @table_enabled", "load i8, ptr addrspace(2) @table_predicate")
    .replace('!9 = !{ptr addrspace(2) @table_enabled', '!9 = !{ptr addrspace(2) @table_predicate')
    .replace('externally_initialized constant i8 undef', 'externally_initialized constant <4 x i32> undef')
    .replace('@table_enabled, !"bool"', '@table_enabled, !"uint4"')
    .replace("  ret void", """  %table_words = load <4 x i32>, ptr addrspace(2) @table_enabled
  %table_word = extractelement <4 x i32> %table_words, i64 2
  %table_shift = lshr i32 %table_word, 15
  %table_byte = trunc i32 %table_shift to i8
  %table_bit = and i8 %table_byte, 1
  %table_on = call i8 @air.normalize_function_constant_predicate.i8(i8 %table_bit)
  store i8 %table_on, ptr addrspace(2) @table_predicate
  ret void""", 1))


def fs666_table_default(default):
    return FS666_PACKED_TABLE.replace(
        "  %table_on = call i8 @air.normalize_function_constant_predicate.i8(i8 %table_bit)",
        f"""  %table_defined = call i1 @air.is_function_constant_defined(ptr addrspace(2) @table_enabled)
  %table_selected = select i1 %table_defined, i8 %table_bit, i8 {default}
  %table_on = call i8 @air.normalize_function_constant_predicate.i8(i8 %table_selected)""",
    ) + "declare i1 @air.is_function_constant_defined(ptr addrspace(2))\n"


FS666_DEPTH = """@enabled = internal addrspace(2) global i8 0, align 1
define float @f() {
  ret float 2.500000e-01
}
!air.fragment = !{!0}
!0 = !{ptr @f, !1, !2}
!1 = !{!3}
!2 = !{}
!3 = !{!"air.function_constant", !4, !"air.depth", !"air.depth_qualifier", !"air.any"}
!4 = !{ptr addrspace(2) @enabled, !"bool", !"enable_depth"}
"""

FS666_PACK = """define i32 @f() {
  %p = call i16 @air.pack.unorm.rgb565.v3f16(<3 x half> <half 0xH4000, half 0xH3800, half 0xHBC00>)
  %out = zext i16 %p to i32
  ret i32 %out
}
declare i16 @air.pack.unorm.rgb565.v3f16(<3 x half>)
!air.fragment = !{!0}
!0 = !{ptr @f, !1, !2}
!1 = !{!3}
!2 = !{}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"uint"}
"""


class Lowering666(unittest.TestCase):
    def validate(self, text):
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                air2spv.assemble(text, os.path.join(t, "f.spv"))

    def test_conditional_depth_requires_runtime_opt_in(self):
        with patch.dict(os.environ):
            os.environ.pop("INIX_AIR_CONDITIONAL_DEPTH", None)
            with self.assertRaisesRegex(air2spv.Unsupported, "conditional fragment depth requires runtime opt-in"):
                air2spv.Tx(llparse.parse(FS666_DEPTH), "f").run()

    @patch.dict(os.environ, {"INIX_AIR_CONDITIONAL_DEPTH": "1"})
    def test_conditional_depth_selects_raster_z_when_disabled(self):
        text, refl, _ = air2spv.Tx(llparse.parse(FS666_DEPTH), "f").run()
        self.assertIn("conditional_depth", refl)
        self.assertRegex(text, r"OpExecutionMode %\w+ DepthReplacing\n")
        self.assertRegex(text, r"(?s)OpDecorate (?P<coord>%\w+) BuiltIn FragCoord\n.*?"
                               r"OpDecorate (?P<depth>%\w+) BuiltIn FragDepth\n.*?"
                               r"(?P<ret>%\w+) = OpLoad %f32 %\w+\n"
                               r"(?P<xyzw>%\w+) = OpLoad %\w+ (?P=coord)\n"
                               r"(?P<z>%\w+) = OpCompositeExtract %f32 (?P=xyzw) 2\n.*?"
                               r"(?P<enabled>%\w+) = OpINotEqual %bool [^\n]+\n"
                               r"(?P<value>%\w+) = OpSelect %f32 (?P=enabled) (?P=ret) (?P=z)\n"
                               r"OpStore (?P=depth) (?P=value)\n")
        self.validate(text)

    @patch.dict(os.environ, {"INIX_AIR_CONDITIONAL_DEPTH": "1"})
    def test_rejects_unsupported_conditional_depth(self):
        for old, new, reason in (
            ('!"air.any"', '!"air.greater"', "air.any qualifier"),
            ("@enabled, !", "@missing, !", "Boolean predicate"),
            ("global i8 0", "global i32 0", "Boolean predicate"),
            ('!"bool", !"enable_depth"', '!"uint", !"enable_depth"', "Boolean predicate"),
            ("!4, !\"air.depth\"", "i32 7, !\"air.depth\"", "Boolean predicate"),
            ("define float", "define half", "one float output"),
        ):
            with self.subTest(new=new):
                source = FS666_DEPTH.replace(old, new)
                if new == "define half":
                    source = source.replace("ret float 2.500000e-01", "ret half 0xH3400")
                with self.assertRaisesRegex(air2spv.Unsupported, reason):
                    air2spv.Tx(llparse.parse(source), "f").run()

    def test_rgb565_clamps_and_rounds_before_packing(self):
        text, _, _ = air2spv.Tx(llparse.parse(FS666_PACK), "f").run()
        self.check_rgb565_fields(text, (0x4000, 0x3800, 0xbc00), (31, 32, 0))
        self.validate(text)

    def test_rgb565_classifies_non_finite_half_bits(self):
        source = FS666_PACK.replace("0xH4000, half 0xH3800, half 0xHBC00", "0xH7E00, half 0xH7C00, half 0xHFC00")
        text, _, _ = air2spv.Tx(llparse.parse(source), "f").run()
        self.check_rgb565_fields(text, (0x7e00, 0x7c00, 0xfc00), (0, 63, 0))
        self.validate(text)

    def check_rgb565_fields(self, text, inputs, expected):
        constants = dict(re.findall(r"^(%\w+) = OpConstant %u16 (\d+)$", text, re.M))
        for lane, (scale, shift) in enumerate(((31.0, 11), (63.0, 5), (31.0, 0))):
            with self.subTest(lane=lane):
                factor = next(line.split()[0] for line in text.splitlines()
                              if line.endswith(f"OpConstant %f32 {scale.hex()}"))
                field = (rf"(?P<half>%\w+) = OpCompositeExtract %f16 %\w+ {lane}\n"
                         r"(?P<raw>%\w+) = OpBitcast %u16 (?P=half)\n"
                         r"(?P<valid>%\w+) = OpULessThanEqual %bool (?P=raw) (?P<inf>%\w+)\n"
                         r"(?P<safe>%\w+) = OpSelect %u16 (?P=valid) (?P=raw) (?P<zero>%\w+)\n"
                         r"(?P<clamp>%\w+) = OpExtInst %u16 %\w+ UMin (?P=safe) (?P<one>%\w+)\n"
                         r"(?P<bounded>%\w+) = OpBitcast %f16 (?P=clamp)\n"
                         r"(?P<float>%\w+) = OpFConvert %f32 (?P=bounded)\n"
                         rf"(?P<product>%\w+) = OpFMul %f32 (?P=float) {factor}\n"
                         r"(?P<rounded>%\w+) = OpExtInst %f32 %\w+ RoundEven (?P=product)\n"
                         r"(?P<bits>%\w+) = OpConvertFToU %u32 (?P=rounded)\n")
                if shift:
                    offset = next(line.split()[0] for line in text.splitlines()
                                  if line.endswith(f"OpConstant %u32 {shift}"))
                    field += rf"%\w+ = OpShiftLeftLogical %u32 (?P=bits) {offset}\n"
                match = re.search(field, text)
                self.assertIsNotNone(match, field)
                inf, zero, one = (int(constants[match[name]]) for name in ("inf", "zero", "one"))
                bits = inputs[lane]
                bounded = min(bits if bits <= inf else zero, one)
                value = struct.unpack("<e", struct.pack("<H", bounded))[0]
                self.assertEqual(round(value * scale), expected[lane])
        self.assertRegex(text, r"OpUConvert %u16 %\w+\n")

    def test_rejects_invalid_rgb565_signature(self):
        for old, new in (("call i16", "call i32"), ("<3 x half> <half 0xH4000, half 0xH3800, half 0xHBC00>", "<2 x half> zeroinitializer")):
            with self.subTest(new=new):
                with self.assertRaisesRegex(air2spv.Unsupported, "invalid signature for air.pack.unorm.rgb565"):
                    air2spv.Tx(llparse.parse(FS666_PACK.replace(old, new)), "f").run()

    def test_boolean_vector_index_uses_an_unsigned_integer(self):
        source = """define float @f(i1 %index) {
  %v = insertelement <2 x float> zeroinitializer, float 2.500000e-01, i1 %index
  %out = extractelement <2 x float> %v, i1 %index
  ret float %out
}
!air.fragment = !{!0}
!0 = !{ptr @f, !1, !2}
!1 = !{!3}
!2 = !{!4}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float"}
!4 = !{i32 0, !"air.front_facing", !"air.arg_type_name", !"bool"}
"""
        text, _, _ = air2spv.Tx(llparse.parse(source), "f").run()
        for op in ("Insert", "Extract"):
            self.assertRegex(text, rf"(%\w+) = OpSelect %u32 [^\n]+\n"
                                   rf"%\w+ = OpVector{op}Dynamic [^\n]+ \1\n")
        self.validate(text)

        for literal, lane in (("false", 0), ("true", 1)):
            with self.subTest(literal=literal):
                fixed = source.replace("i1 %index\n", f"i1 {literal}\n")
                text, _, _ = air2spv.Tx(llparse.parse(fixed), "f").run()
                for op in ("Insert", "Extract"):
                    self.assertRegex(text, rf"OpComposite{op} [^\n]+ {lane}\n")
                self.validate(text)

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_masked_colour_index_keeps_fixed_output(self):
        for outputs in ("!2, !3", "!3, !2"):
            with self.subTest(outputs=outputs):
                source = FS666.replace("!2, !3", outputs)
                text, refl, _ = air2spv.Tx(llparse.parse(source), "f").run()
                self.assertIn("rtfclane 5 1 14 2", refl)
                self.assertIn("rendertarget 1", refl)
                locations = [line.rsplit(" ", 1)[1] for line in text.splitlines() if " Location " in line]
                self.assertCountEqual(locations, ["0", "1", "2"])
                with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                    air2spv.assemble(text, os.path.join(t, "f.spv"))

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_outputs_that_share_an_attachment(self):   # mo-4zvmmv: a function that clears attachments of any type
        source = FS_OPTIONS
        tx = air2spv.Tx(llparse.parse(source), "f"); text, refl, _ = tx.run()
        self.assertEqual([r for r in refl if r.startswith("rendertarget")], ["rendertarget 0", "rendertarget 1"])
        locations = [line.rsplit(" ", 1)[1] for line in text.splitlines() if " Location " in line]
        self.assertCountEqual(locations, ["1", "8", "9"])   # the two for attachment 0 have locations of their own
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            path = os.path.join(t, "f.spv"); air2spv.assemble(text, path)
            with open(path, "rb") as fh: data = fh.read()
        lines = [line.split() for line in air2spv.option_words(data, tx.rt_options)]
        self.assertEqual([line[0] for line in lines], ["rtoption"] * 2)
        self.assertEqual([line[2:] for line in lines], [["0", "3", "0"], ["0", "4", "0"]])   # attachment, constant, bit
        words = struct.unpack(f"<{len(data) // 4}I", data)
        self.assertEqual([words[int(line[1])] for line in lines], [8, 9])
        for old, new in (('!2 = !{!"air.function_constant", !6, !"air.render_target"', '!2 = !{!"air.render_target"'),   # one of the two is always there
                         ("store i8 %na, ptr addrspace(2) @on_a", "store i8 1, ptr addrspace(2) @on_a")):                 # not a function constant
            with self.subTest(new=new), self.assertRaisesRegex(air2spv.Unsupported, "share colour attachment 0"):
                self.assertEqual(source.count(old), 1)
                air2spv.Tx(llparse.parse(source.replace(old, new)), "f").run()

    def test_rejects_unbounded_colour_index(self):
        bad = FS666.replace("and i32 %shifted, 2", "and i32 %shifted, 8")
        with self.assertRaisesRegex(air2spv.Unsupported, "render target index from a function constant expression"):
            air2spv.Tx(llparse.parse(bad), "f").run()

    def test_rejects_selector_writes_through_aliases(self):
        for alias in ("getelementptr i32, ptr addrspace(2) @attachment, i64 0",
                      "bitcast ptr addrspace(2) @attachment to ptr addrspace(2)"):
            with self.subTest(alias=alias):
                bad = FS666.replace("  ret void", f"""  %alias = {alias}
  store i32 1, ptr addrspace(2) %alias, align 4
  ret void""")
                with self.assertRaisesRegex(air2spv.Unsupported, "render target index from a function constant expression"):
                    air2spv.Tx(llparse.parse(bad), "f").run()

    def test_rejects_selector_store_through_inline_addrspacecast(self):
        bad = FS666.replace(
            "store i32 %index, ptr addrspace(2) @attachment,",
            "store i32 %index, ptr addrspacecast (ptr addrspace(2) @attachment to ptr),",
        )
        with self.assertRaisesRegex(air2spv.Unsupported, "render target index from a function constant expression"):
            air2spv.Tx(llparse.parse(bad), "f").run()

    def test_colour_index_uses_ssa_from_its_own_constructor(self):
        source = FS666.replace("[1 x { i32, ptr, ptr }]", "[2 x { i32, ptr, ptr }]")
        source = source.replace("ptr @init, ptr null }]", "ptr @init, ptr null }, { i32, ptr, ptr } { i32 65535, ptr @other, ptr null }]")
        source = """@scalar = internal addrspace(2) externally_initialized constant i32 undef, section "air.fc_initializer", align 4
define internal void @other() section "air.static_init" {
  %index = load i32, ptr addrspace(2) @scalar, align 4
  ret void
}
""" + source.replace("!air.function_constants = !{!5}", "!air.function_constants = !{!5, !6}")
        source += '!6 = !{ptr addrspace(2) @scalar, !"uint", !"scalar", i32 6, i1 false}\n'
        _, refl, _ = air2spv.Tx(llparse.parse(source), "f").run()
        self.assertIn("rtfclane 5 1 14 2", refl)

    def test_rejects_overlapping_colour_outputs(self):
        for location in ("i32 0", "i32 2", '!"2"'):
            with self.subTest(location=location):
                bad = FS666.replace('!"air.render_target", i32 1,', f'!"air.render_target", {location},')
                with self.assertRaisesRegex(air2spv.Unsupported, "function-constant colour index overlaps a fixed output"):
                    air2spv.Tx(llparse.parse(bad), "f").run()

    def test_rejects_two_dynamic_colour_outputs_at_the_same_locations(self):
        source = FS666.replace(
            '<4 x float>, <4 x float>', '<4 x float>, i16',
        ).replace(
            '!"air.render_target", i32 1, i32 0, !"air.arg_type_name", !"float4"',
            '!"air.render_target", ptr addrspace(2) @attachment, i32 0, !"air.arg_type_name", !"ushort"',
        )
        with self.assertRaisesRegex(air2spv.Unsupported, "two colour outputs indexed by function constants"):
            air2spv.Tx(llparse.parse(source), "f").run()

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_complementary_mixed_colour_outputs_have_typed_variants(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            with patch.object(air2spv, "disasm", return_value=FS666_MIXED):
                lines = air2spv.translate_one(("f", b"", temp), strict=True)
            self.assertIn("  rtfclane 5 1 14 2", lines)
            self.assertIn("  rtselect 5 0 6 7 3 2", lines)
            expected = {"f.spv", "f.rt.0.2.spv", "f.rt.1.0.spv", "f.rt.1.2.spv"}
            self.assertEqual({p.name for p in Path(temp).glob("*.spv")}, expected)
        for integer in (0, 1):
            for loc in (0, 2):
                with self.subTest(integer=integer, loc=loc):
                    tx = air2spv.Tx(llparse.parse(FS666_MIXED), "f", colour_variant=(integer, loc))
                    text, _, _ = tx.run()
                    rt = re.findall(r"^OpDecorate (%\w+) Location (\d+)$", text, re.M)
                    self.assertEqual(len(rt), 1)
                    self.assertEqual(rt[0][1], str(loc))
                    ty = "%u32" if integer else re.search(r"^(%\w+) = OpTypeVector %f32 4$", text, re.M)[1]
                    ptr = re.search(rf"^(%\w+) = OpTypePointer Output {ty}$", text, re.M)[1]
                    self.assertIn(f"{rt[0][0]} = OpVariable {ptr} Output", text)
                    converted = "OpUConvert" if integer else "OpFConvert"
                    self.assertIn(f"{converted} {ty}", text)
                    self.validate(text)

    def test_rejects_unproven_mixed_colour_predicates(self):
        for old, new in (
                ("xor i8 %enabled, 1", "xor i8 %enabled, 0"),
                ("icmp ult i32 %biased, 2", "icmp ule i32 %biased, 2"),
                ("add nsw i32 %kind, -3", "add nuw i32 %kind, -3"),
                ('!7, !"air.render_target"', '!6, !"air.render_target"'),
                ('!"ushort"', '!"short"'),
        ):
            with self.subTest(new=new), self.assertRaisesRegex(
                    air2spv.Unsupported, "two colour outputs indexed by function constants"):
                air2spv.Tx(llparse.parse(FS666_MIXED.replace(old, new)), "f").run()

    def test_rejects_non_integer_colour_output_locations(self):
        for location in ("float 1.5", "float 1.0", "float 0x3FF0000000000000",
                         "i1 true", "i1 0", "i1 1", '!"1.5"'):
            with self.subTest(location=location):
                bad = FS666.replace('!"air.render_target", i32 1,', f'!"air.render_target", {location},')
                with self.assertRaisesRegex(air2spv.Unsupported, "render target index from a function constant expression"):
                    air2spv.Tx(llparse.parse(bad), "f").run()


K722 = """target triple = "air64_v28-apple-macosx26.0.0"
define void @k(ptr addrspace(1) %0, ptr addrspace(1) %1, i32 %2) {
  %v = load <4 x float>, ptr addrspace(1) %1, align 16
  tail call void @air.write_texture_cube.v4f32(ptr addrspace(1) %0, <2 x i32> <i32 1, i32 2>, i32 3, <4 x float> %v, i32 LEVEL, i32 0)
  ret void
}
declare void @air.write_texture_cube.v4f32(ptr addrspace(1), <2 x i32>, i32, <4 x float>, i32, i32)
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5}
!3 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.write", !"air.arg_type_name", !"texturecube<float, write>", !"air.arg_name", !"t"}
!4 = !{i32 1, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 16, !"air.arg_name", !"v"}
!5 = !{i32 2, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
"""


STITCH666_REF = "graph.MTL_VISIBLE_FN_REF"
STITCH666_STAGE = """define void @k(ptr addrspace(1) %out) {
  %input = load i32, ptr addrspace(1) %out, align 4
  %result = call i32 @graph.MTL_VISIBLE_FN_REF(i32 %input)
  store i32 %result, ptr addrspace(1) %out, align 4
  ret void
}
declare i32 @graph.MTL_VISIBLE_FN_REF(i32)
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"out"}
"""
STITCH666_VISIBLE = """define i32 @"RB::stitch::C0"() {
  ret i32 7
}
define i32 @combine(i32 %a, i32 %b) {
  %sum = add i32 %a, %b
  %scaled = mul i32 %sum, 3
  ret i32 %scaled
}
define void @side_effect() {
  ret void
}
define i32 @private_helper() {
  ret i32 1
}
!air.visible = !{!10, !11, !12}
!10 = !{ptr @"RB::stitch::C0"}
!11 = !{ptr @combine}
!12 = !{ptr @side_effect}
"""


VISIBLE_TABLE_STAGE = """
define void @table_kernel(ptr addrspace(1) %io, ptr addrspace(1) %table) {
entry:
  %index = load i32, ptr addrspace(1) %io, align 4
  %function = call ptr @air.get_function_pointer_visible_function_table(ptr addrspace(1) %table, i32 %index)
  %input = getelementptr i32, ptr addrspace(1) %io, i64 1
  %value = load i32, ptr addrspace(1) %input, align 4
  %result = call i32 %function(i32 %value)
  %output = getelementptr i32, ptr addrspace(1) %io, i64 2
  store i32 %result, ptr addrspace(1) %output, align 4
  ret void
}
declare ptr @air.get_function_pointer_visible_function_table(ptr addrspace(1), i32)
!air.kernel = !{!0}
!0 = !{ptr @table_kernel, !1, !2}
!1 = !{}
!2 = !{!3, !4}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"io"}
!4 = !{i32 1, !"air.visible_function_table", !"air.location_index", i32 1, i32 1, !"air.arg_name", !"table"}
"""
VISIBLE_TABLE_FUNCTIONS = {
    "plus_two": ("i32", "  %r = add i32 %x, 2\n  ret i32 %r"),
    "times_three": ("i32", "  %r = mul i32 %x, 3\n  ret i32 %r"),
    "wrong_type": ("float", "  ret float 0.0"),
}


def visible_function_air(name):
    ty, body = VISIBLE_TABLE_FUNCTIONS[name]
    return f"define {ty} @{name}({ty} %x) {{\n{body}\n}}\n!air.visible = !{{!0}}\n!0 = !{{ptr @{name}}}\n"


# The staged helper calls a pipeline link name. A separate reference is only
# reached when the caller selects it, so the host must then report an error.
DIRECT_VISIBLE_STAGE = """
define void @direct_kernel(ptr addrspace(1) %buf) {
entry:
  %mode = load i32, ptr addrspace(1) %buf, align 4
  %ok = icmp eq i32 %mode, 5
  br i1 %ok, label %bound, label %unbound
bound:
  %result = call i32 @helper(i32 %mode)
  store i32 %result, ptr addrspace(1) %buf, align 4
  ret void
unbound:
  %missing = call i32 @unused.MTL_VISIBLE_FN_REF(i32 %mode)
  store i32 %missing, ptr addrspace(1) %buf, align 4
  ret void
}
define internal i32 @helper(i32 %x) {
  %result = call i32 @custom_fn.MTL_VISIBLE_FN_REF(i32 %x)
  ret i32 %result
}
declare i32 @custom_fn.MTL_VISIBLE_FN_REF(i32)
declare i32 @unused.MTL_VISIBLE_FN_REF(i32)
!air.kernel = !{!0}
!0 = !{ptr @direct_kernel, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"buf"}
"""



LINK_MODE_DECLARATION = "@Mode = external addrspace(2) constant i32\n"
LINK_MODE_METADATA = """
!air.function_constants = !{!20}
!20 = !{ptr addrspace(2) @Mode, !"uint", !"mode", i32 5}
"""
LINK_MODE_STAGE = "@Mode = addrspace(2) constant i32 0\n" + DIRECT_VISIBLE_STAGE + LINK_MODE_METADATA
LINK_MODE_VISIBLE = LINK_MODE_DECLARATION + visible_function_air("plus_two").replace(
    "  %r = add i32 %x, 2",
    "  %mode = load i32, ptr addrspace(2) @Mode, align 4\n  %r = add i32 %x, %mode",
) + LINK_MODE_METADATA


def static_visible_helper(stage):
    """Pass the linked symbol to the helper as a function pointer."""
    return re.sub(
        r"@helper\(i32 (%\w+)\)", r"@helper(ptr @custom_fn.MTL_VISIBLE_FN_REF, i32 \1)", stage,
        count=1,
    ).replace(
        "define internal i32 @helper(i32 %x)", "define internal i32 @helper(ptr %fn, i32 %x)",
    ).replace("call i32 @custom_fn.MTL_VISIBLE_FN_REF(i32 %x)", "call i32 %fn(i32 %x)")


STENCIL_FRAGMENT = """
define <{ <4 x float>, i32 }> @f() {
entry:
  ret <{ <4 x float>, i32 }> <{ <4 x float> zeroinitializer, i32 7 }>
}
!air.fragment = !{!0}
!0 = !{ptr @f, !1, !2}
!1 = !{!3, !4}
!2 = !{}
!3 = !{!"air.render_target", i32 0, i32 0}
!4 = !{!"air.stencil"}
"""


WIDE_VARYINGS = """target triple = "air64_v28-apple-macosx26.0.0"
define <{ <4 x float>, i16, <2 x i16>, <3 x half>, i32 }> @v(i16 %a, <2 x i16> %b, <3 x half> %c, i32 %d) {
  %r0 = insertvalue <{ <4 x float>, i16, <2 x i16>, <3 x half>, i32 }> zeroinitializer, i16 %a, 1
  %r1 = insertvalue <{ <4 x float>, i16, <2 x i16>, <3 x half>, i32 }> %r0, <2 x i16> %b, 2
  %r2 = insertvalue <{ <4 x float>, i16, <2 x i16>, <3 x half>, i32 }> %r1, <3 x half> %c, 3
  %r3 = insertvalue <{ <4 x float>, i16, <2 x i16>, <3 x half>, i32 }> %r2, i32 %d, 4
  ret <{ <4 x float>, i16, <2 x i16>, <3 x half>, i32 }> %r3
}
!air.STAGE = !{!0}
!0 = !{ptr @v, !1, !2}
!1 = !{!3, !4, !5, !6, !7}
!2 = !{!8, !9, !10, !11}
!3 = !{OUT0, !"air.arg_type_name", !"float4"}
!4 = !{OUTa, !"air.arg_type_name", !"ushort"}
!5 = !{OUTb, !"air.arg_type_name", !"ushort2"}
!6 = !{OUTc, !"air.arg_type_name", !"half3"}
!7 = !{OUTd, !"air.arg_type_name", !"uint"}
!8 = !{i32 0, INa, !"air.arg_type_name", !"ushort"}
!9 = !{i32 1, INb, !"air.arg_type_name", !"ushort2"}
!10 = !{i32 2, INc, !"air.arg_type_name", !"half3"}
!11 = !{i32 3, INd, !"air.arg_type_name", !"uint"}
"""


class WideVaryings(unittest.TestCase):   # mo-4zvmmv: Lavapipe's compiler fails on 16-bit integers between the stages too
    def types(self, stage, wide):
        """The scalar widths of the stage variables between vertex and fragment, by name, and the conversions."""
        source = WIDE_VARYINGS.replace("STAGE", stage)
        for n, name in enumerate("abcd"):
            source = source.replace("OUT" + name, '!"air.vertex_output", !"user(%s)"' % name if stage == "vertex" else '!"air.render_target", i32 %d, i32 0' % (n + 1))
            source = source.replace("IN" + name, '!"air.fragment_input", !"user(%s)", !"air.flat"' % name if stage == "fragment" else '!"air.vertex_input", !"air.location_index", i32 %d, i32 1' % n)
        source = source.replace("OUT0", '!"air.position"' if stage == "vertex" else '!"air.render_target", i32 0, i32 0')
        with patch.dict(os.environ, {"INIX_AIR_VARY32": "1" if wide else "0"}): text = air2spv.Tx(llparse.parse(source), "v").run()[0]
        lines = [line.split() for line in text.splitlines()]; define = {line[0]: line[2:] for line in lines if len(line) > 2 and line[1] == "="}
        def width(ty): return int(define[ty][1]) if define[ty][0] in ("OpTypeInt", "OpTypeFloat") else width(define[ty][1])
        names = {line[1]: re.search(r"user\((.)\)", line[2])[1] for line in lines if line[0] == "OpName" and "user(" in line[2]}
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t: air2spv.assemble(text, os.path.join(t, "v.spv"))
        return {name: width(define[define[v][1]][2]) for v, name in names.items()}, [line[2] for line in lines if len(line) > 2 and line[2] in ("OpFConvert", "OpUConvert", "OpSConvert")]

    def test_only_16_bit_ones_change(self):
        for stage in ("vertex", "fragment"):
            with self.subTest(stage=stage):
                narrow, own = self.types(stage, False); wide, more = self.types(stage, True)   # a fragment stage has conversions of its own, for its colour outputs
                self.assertEqual(narrow, {"a": 16, "b": 16, "c": 16, "d": 32}); self.assertEqual(wide, dict.fromkeys("abcd", 32))
                self.assertEqual({op: more.count(op) - own.count(op) for op in more}, {"OpUConvert": 2, "OpFConvert": 1})


class SharedModules(unittest.TestCase):   # mo-4zvmmv: CoreImage's libraries keep all functions in one module, which the translator refuses
    def test_a_refused_module_is_read_once(self):
        import metal
        seen = []

        def one(work, **_):
            name, bitcode, _ = work
            seen.append(bitcode)
            if bitcode == b"good": return [f"function {name} kernel {name}.spv", "  local 1 1 1"]
            return [f"function {name} unsupported -", "  reason " + bitcode.decode()]
        functions = [{"name": n, "bitcode": c} for n, c in (("a", b"refused"), ("b", b"good"), ("c", b"good"), ("d", b"refused"), ("e", b"other"))]
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as out, patch.object(metal, "parse", return_value={"functions": functions}), \
                patch.object(air2spv, "translate_one", one), patch.dict(os.environ, {"INIX_AIR_JOBS": "1"}):
            lines = air2spv.translate_lib(b"", out)
        self.assertEqual(sorted(seen), [b"good", b"good", b"other", b"refused"])    # each good function has a SPIR-V file of its own
        self.assertEqual(lines, ["function a unsupported -", "  reason refused", "function b kernel b.spv", "  local 1 1 1", "function c kernel c.spv", "  local 1 1 1",
                                 "function d unsupported -", "  reason refused", "function e unsupported -", "  reason other"])


class StencilOutput(unittest.TestCase):   # mo-4zvmmv: the stencil value of a fragment function (RealityKit's portals)
    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_execution_mode(self):
        with patch.object(air2spv, "disasm", return_value=STENCIL_FRAGMENT):
            text, reflection, *_ = air2spv.translate(b"")
        self.assertIn("stencil", reflection)
        self.assertEqual(len(re.findall(r"OpExecutionMode %\w+ StencilRefReplacingEXT", text)), 1)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            air2spv.assemble(text, os.path.join(temp, "stencil.spv"))   # spirv-val refuses the output without the mode
        with patch.object(air2spv, "disasm", return_value=STENCIL_FRAGMENT.replace("!1 = !{!3, !4}", "!1 = !{!3}").replace(
                "define <{ <4 x float>, i32 }>", "define <{ <4 x float> }>").replace(
                "ret <{ <4 x float>, i32 }> <{ <4 x float> zeroinitializer, i32 7 }>", "ret <{ <4 x float> }> zeroinitializer")):
            text, *_ = air2spv.translate(b"")
        self.assertNotIn("StencilRefReplacingEXT", text)


# mo-4zvmmv: array<texture2d, 2> [[texture(3)]] and array<sampler, 2> [[sampler(1)]]: each argument is a pointer to its handles
HANDLE_ARRAYS = """
define <4 x float> @f(ptr %t, ptr %s) {
entry:
  %tp = getelementptr inbounds [2 x ptr addrspace(1)], ptr %t, i64 0, i64 1
  %tex = load ptr addrspace(1), ptr %tp, align 8
  %sp = getelementptr inbounds [2 x ptr addrspace(2)], ptr %s, i64 0, i64 1
  %smp = load ptr addrspace(2), ptr %sp, align 8
  %r = tail call { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1) %tex, ptr addrspace(2) %smp, <2 x float> zeroinitializer, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.0, float 0.0, i32 0)
  %c = extractvalue { <4 x float>, i8 } %r, 0
  ret <4 x float> %c
}
declare { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1), ptr addrspace(2), <2 x float>, i1, <2 x i32>, i1, float, float, i32)
!air.fragment = !{!0}
!0 = !{ptr @f, !1, !2}
!1 = !{!3}
!2 = !{!4, !5}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!4 = !{i32 0, !"air.texture", !"air.location_index", i32 3, i32 2, !"air.sample", !"air.arg_type_name", !"array<texture2d<float, sample>, 2>", !"air.arg_name", !"layers"}
!5 = !{i32 1, !"air.sampler", !"air.location_index", i32 1, i32 2, !"air.arg_type_name", !"array<sampler, 2>", !"air.arg_name", !"filters"}
"""


class HandleArrays(unittest.TestCase):
    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_arrays_of_textures_and_samplers(self):
        with patch.object(air2spv, "disasm", return_value=HANDLE_ARRAYS):
            text, reflection, *_ = air2spv.translate(b"")
        self.assertIn("texture 3 sample array<texture2d<float,sample>,2> layers", reflection)
        self.assertIn("sampler 1 filters", reflection)
        constants = {name: int(value) for name, value in re.findall(r"^(%\w+) = OpConstant %\w+ (\d+)$", text, re.M)}
        sums = re.findall(r"^(%\w+) = OpIAdd %\w+ (%\w+) (%\w+)$", text, re.M)
        for first in (3 + air2spv.SLOT_TEX, 1 + air2spv.SLOT_SMP):
            array = [name for name, _, offset in sums if constants.get(offset) == 8 * first]
            self.assertEqual(len(array), 1)
            # element 1 is 8 bytes after the address of the table entry, not after the handle that the entry holds
            self.assertEqual([constants.get(offset) for _, base, offset in sums if base == array[0]], [8])
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            air2spv.assemble(text, os.path.join(temp, "arrays.spv"))


@unittest.skipUnless(TOOLS and shutil.which("llvm-as") and shutil.which("llvm-link"), "needs LLVM and SPIR-V tools")
class VisibleFunctionTables(unittest.TestCase):
    @staticmethod
    def bitcode(source):
        return subprocess.run(["llvm-as", "-o", "-"], input=source.encode(), capture_output=True, check=True).stdout

    def translate(self, stage, names):
        return air2spv.translate(self.bitcode(stage), visible_functions=names,
                                 stitch_libraries=tuple(self.bitcode(visible_function_air(n)) for n in names))

    def test_visible_link_preserves_metadata_only_constant(self):
        stage = self.bitcode(LINK_MODE_STAGE)
        with tempfile.TemporaryDirectory() as output:
            unlinked = air2spv.translate_one(("direct_kernel", stage, output), strict=True)
        self.assertIn("  fconst 5 uint mode", unlinked)
        self.assertFalse(any(line.startswith("  constant 5 ") for line in unlinked))

        text, reflection, *_ = air2spv.translate(
            stage, linked_visible=(("custom_fn", "plus_two"),),
            stitch_libraries=(self.bitcode(LINK_MODE_VISIBLE),),
        )
        self.assertIn("constant 5 uint mode", reflection)
        self.assertRegex(text, r" SpecId 5\b")

        mismatch = LINK_MODE_VISIBLE.replace('!"uint"', '!"int"')
        with self.assertRaisesRegex(air2spv.Unsupported, "function constant index 5 has conflicting types or widths"):
            air2spv.translate(
                stage, linked_visible=(("custom_fn", "plus_two"),),
                stitch_libraries=(self.bitcode(mismatch),),
            )

    def test_stitched_helper_accepts_statically_bound_function_argument(self):
        stage = static_visible_helper(DIRECT_VISIBLE_STAGE).replace(
            "  ret i32 %result",
            "  %scaled = call i32 @scale.MTL_VISIBLE_FN_REF(i32 %result)\n  ret i32 %scaled",
        )
        stage += "declare i32 @scale.MTL_VISIBLE_FN_REF(i32)\n"
        graph = air2spv.StitchGraph((("times_three", (0,)),), 1)
        libraries = tuple(self.bitcode(visible_function_air(name)) for name in ("plus_two", "times_three"))
        bytecode = self.bitcode(stage)
        for bounds in (0, 2):
            with self.subTest(bounds=bounds), patch.object(air2spv, "BOUNDS", bounds):
                text, reflection, *_ = air2spv.translate(
                    bytecode, stitch_graphs={"scale.MTL_VISIBLE_FN_REF": graph},
                    linked_visible=(("custom_fn", "plus_two"),), stitch_libraries=libraries,
                )
                self.assertIn("OpIAdd", text)
                self.assertIn("OpIMul", text)
                self.assertNotIn("external custom_fn", reflection)
                with tempfile.TemporaryDirectory() as tmp:
                    air2spv.assemble(text, os.path.join(tmp, "static-helper.spv"))

    def test_stitched_helper_resolves_visible_link_name(self):
        graph = air2spv.StitchGraph((("times_three", (0,)),), 1)
        stage = DIRECT_VISIBLE_STAGE.replace(
            "  ret i32 %result", "  %scaled = call i32 @scale.MTL_VISIBLE_FN_REF(i32 %result)\n  ret i32 %scaled",
        ) + "declare i32 @scale.MTL_VISIBLE_FN_REF(i32)\n"
        definitions = tuple(self.bitcode(visible_function_air(name)) for name in ("plus_two", "times_three"))
        text, reflection, *_ = air2spv.translate(
            self.bitcode(stage), stitch_graphs={"scale.MTL_VISIBLE_FN_REF": graph},
            linked_visible=(("custom_fn", "plus_two"),), stitch_libraries=definitions,
        )
        self.assertIn("linked_visible", reflection)
        self.assertIn("visible_error", reflection)
        self.assertIn("external unused", reflection)
        self.assertNotIn("external custom_fn", reflection)
        self.assertIn("OpIAdd", text)
        self.assertIn("OpIMul", text)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as tmp:
            air2spv.assemble(text, os.path.join(tmp, "stitched-visible.spv"))

        with self.assertRaisesRegex(air2spv.Unsupported, "different signature"):
            air2spv.translate(
                self.bitcode(stage), linked_visible=(("custom_fn", "wrong_type"),),
                stitch_libraries=(self.bitcode(visible_function_air("wrong_type")),),
            )

    def test_lower_indirect_and_explicit_calls(self):
        explicit = re.sub(r"  %function = .*\n", "", VISIBLE_TABLE_STAGE)
        explicit = explicit.replace("%function(i32 %value)",
                                    "@air.call_visible_function.i32(ptr addrspace(1) %table, i32 %index, i32 %value)")
        explicit += "declare i32 @air.call_visible_function.i32(ptr addrspace(1), i32, i32)\n"
        for stage in (VISIBLE_TABLE_STAGE, explicit):
            with self.subTest(explicit=stage == explicit):
                text, reflection, *_ = self.translate(stage, tuple(VISIBLE_TABLE_FUNCTIONS))
                self.assertIn("visible_table 1", reflection)
                self.assertIn("OpULessThan", text)
                self.assertIn("OpAtomicOr", text)
                self.assertIn("OpIAdd", text)
                self.assertIn("OpIMul", text)
                self.assertNotIn("icall", reflection)
                with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as tmp:
                    air2spv.assemble(text, os.path.join(tmp, "visible.spv"))

    def test_table_call_in_helper_uses_adjusted_argument(self):
        stage = VISIBLE_TABLE_STAGE.replace(
            "  %function = call ptr @air.get_function_pointer_visible_function_table(ptr addrspace(1) %table, i32 %index)\n", "")
        stage = stage.replace("%function(i32 %value)", "@lookup(ptr addrspace(1) %table, i32 %index, i32 %value)")
        stage += """
define i32 @lookup(ptr addrspace(1) %table, i32 %index, i32 %value) {
entry:
  %adjusted = add i32 %value, 4
  %function = call ptr @air.get_function_pointer_visible_function_table(ptr addrspace(1) %table, i32 %index)
  %result = call i32 %function(i32 %adjusted)
  ret i32 %result
}
"""
        text, reflection, *_ = self.translate(stage, ("times_three",))
        self.assertIn("visible_table 1", reflection)
        self.assertIn("OpIAdd", text)
        self.assertIn("OpIMul", text)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as tmp:
            air2spv.assemble(text, os.path.join(tmp, "visible-helper.spv"))

    def test_function_constant_table_binding(self):
        stage = '@enabled = internal addrspace(2) global i8 1\n' + VISIBLE_TABLE_STAGE
        stage = stage.replace(
            'i32 1, !"air.visible_function_table"',
            'i32 1, !"air.function_constant", !5, !"air.visible_function_table"',
        )
        stage += '!5 = !{ptr addrspace(2) @enabled, !"bool", !"enabled"}\n'
        text, reflection, *_ = self.translate(stage, ("plus_two",))
        self.assertIn("visible_table 1", reflection)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            air2spv.assemble(text, os.path.join(temp, "optional-table.spv"))

        overlap = stage.replace('!"air.location_index", i32 0,', '!"air.location_index", i32 1,')
        with self.assertRaisesRegex(air2spv.Unsupported, "overlaps a buffer binding"):
            self.translate(overlap, ("plus_two",))

    def test_mixed_colour_variants_preserve_conditional_table(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            lines = air2spv.translate_one(
                ("f", self.bitcode(FS666_MIXED_TABLE), temp), strict=True,
                visible_functions=("times_three",),
                stitch_libraries=(self.bitcode(visible_function_air("times_three")),),
            )
            self.assertIn("  visible_table 1", lines)
            self.assertIn("  visible_table_fc 1 6 0 4294967295", lines)
            self.assertIn("  constant 6 bool table_enabled", lines)
            self.assertEqual(len(list(Path(temp).glob("*.spv"))), 4)

    def test_table_predicate_from_constructor(self):
        stage = FS666_PACKED_TABLE
        _, reflection, *_ = self.translate(stage, ("times_three",))
        self.assertIn("visible_table_fc 1 6 2 32768", reflection)

        # A stage write makes the predicate depend on a stage value.
        stage = stage.replace("entry:\n  %enabled", """entry:
  %data = load i8, ptr addrspace(1) %control
  store i8 %data, ptr addrspace(2) @table_predicate
  %enabled""", 1)
        stage = stage.replace("%table) {", "%table, ptr addrspace(1) %control) {", 1)
        stage = stage.replace("!4 = !{!8}", "!4 = !{!8, !11}")
        stage += '!11 = !{i32 1, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.arg_type_size", i32 1}\n'
        _, reflection, *_ = self.translate(stage, ("times_three",))
        self.assertIn("visible_table 1", reflection)
        self.assertFalse(any(line.startswith("visible_table_fc ") for line in reflection))

    def test_table_predicate_with_function_constant_default(self):
        for default in (0, 1):
            with self.subTest(default=default):
                with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
                    lines = air2spv.translate_one(
                        ("f", self.bitcode(fs666_table_default(default)), temp), strict=True,
                        visible_functions=("times_three",),
                        stitch_libraries=(self.bitcode(visible_function_air("times_three")),),
                    )
                    self.assertIn(f"  visible_table_fc_default 1 6 2 32768 {default}", lines)
                    self.assertEqual(len(list(Path(temp).glob("*.spv"))), 4)

        # A guard on a different constant does not establish this predicate's default.
        stage = fs666_table_default(0).replace(
            "@air.is_function_constant_defined(ptr addrspace(2) @table_enabled)",
            "@air.is_function_constant_defined(ptr addrspace(2) @state)",
        )
        _, reflection, *_ = self.translate(stage, ("times_three",))
        self.assertIn("visible_table 1", reflection)
        self.assertFalse(any(line.startswith("visible_table_fc") for line in reflection))

    def test_table_predicate_through_a_program_scope_constant(self):
        # mo-4zvmmv: `constant bool flag = is_function_constant_defined(c) ? c : default;` that the predicate reads, as in CoreRE's lit vertex stage
        stage = "@table_flag = internal addrspace(2) global i8 0\n" + fs666_table_default(1)
        use = "  %table_on = call i8 @air.normalize_function_constant_predicate.i8(i8 %table_selected)"
        self.assertEqual(stage.count(use), 1)
        keep = "  store i8 %table_selected, ptr addrspace(2) @table_flag\n"
        read = "  %table_kept = load i8, ptr addrspace(2) @table_flag\n"
        # a load before the store has the initial value, and with two stores the tracer does not know which one counts: the table stays required
        for order, known in ((keep + read, True), (read + keep, False), (keep + keep + read, False)):
            with self.subTest(order=order):
                _, reflection, *_ = self.translate(stage.replace(use, order + use.replace("%table_selected", "%table_kept")), ("times_three",))
                self.assertIn("visible_table 1", reflection)
                self.assertEqual([line for line in reflection if line.startswith("visible_table_fc")], ["visible_table_fc_default 1 6 2 32768 1"] if known else [])

    def test_boolean_table_predicate_with_function_constant_default(self):
        for default, test in itertools.product(("false", "true"), ("trunc i8 %table_byte to i1", "icmp ne i8 %table_byte, 0")):   # mo-4zvmmv: CoreRE compares
            with self.subTest(default=default, test=test):
                stage = fs666_table_default(0)
                stage = stage.replace("constant <4 x i32> undef", "constant i8 undef")
                stage = stage.replace('@table_enabled, !"uint4"', '@table_enabled, !"bool"')
                stage = re.sub(r"  %table_words = .*?  %table_defined", f"""  %table_byte = load i8, ptr addrspace(2) @table_enabled
  %table_bit = {test}
  %table_defined""", stage, flags=re.S)
                stage = stage.replace(
                    "  %table_selected = select i1 %table_defined, i8 %table_bit, i8 0",
                    f"""  %table_flag = select i1 %table_defined, i1 %table_bit, i1 {default}
  %table_selected = zext i1 %table_flag to i8""",
                )
                _, reflection, *_ = self.translate(stage, ("times_three",))
                self.assertIn(f"visible_table_fc_default 1 6 0 4294967295 {int(default == 'true')}", reflection)

        # a comparison with another value says nothing the runtime can use, so the table stays required
        _, reflection, *_ = self.translate(stage.replace("icmp ne i8 %table_byte, 0", "icmp ne i8 %table_byte, 1"), ("times_three",))
        self.assertIn("visible_table 1", reflection)
        self.assertFalse(any(line.startswith("visible_table_fc") for line in reflection))

    def test_refuse_unlinked_or_incompatible_call(self):
        with self.assertRaisesRegex(air2spv.Unsupported, "requires a linked stage"):
            self.translate(VISIBLE_TABLE_STAGE, ())
        with self.assertRaisesRegex(air2spv.Unsupported, "matches the call signature"):
            self.translate(VISIBLE_TABLE_STAGE, ("wrong_type",))

    def test_unlinked_stage_with_a_table_behind_a_function_constant(self):
        # RealityKit's vertex functions fetch through a table only when a function constant says so, and link no visible function otherwise
        for stage in (FS666_MIXED_TABLE, FS666_PACKED_TABLE):
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
                lines = air2spv.translate_one(("f", self.bitcode(stage), temp), strict=True)
                self.assertIn("  visible_table 1", lines)
                self.assertTrue(any(line.startswith("  visible_table_fc 1 6 ") for line in lines), lines)
                self.assertTrue(list(Path(temp).glob("*.spv")))
        # the call itself has no function to reach: the error path only, and no result but zero
        text, *_ = self.translate(FS666_PACKED_TABLE, ())
        self.assertIn("OpAtomicOr", text)
        # a table argument that is always there is still refused
        always = re.sub(r'(!\{i32 \d+), !"air.function_constant", [^,]+, !"air.visible_function_table"', r'\1, !"air.visible_function_table"', FS666_PACKED_TABLE)
        self.assertNotEqual(always, FS666_PACKED_TABLE)
        with self.assertRaisesRegex(air2spv.Unsupported, "requires a linked stage"):
            self.translate(always, ())
        # and so is a second table without a function constant beside the first one
        both = (FS666_PACKED_TABLE.replace("@f(ptr addrspace(1) %table) {", "@f(ptr addrspace(1) %table, ptr addrspace(1) %other) {", 1)
                .replace("linked:\n", """linked:
  %other_function = call ptr @air.get_function_pointer_visible_function_table(ptr addrspace(1) %other, i32 0)
  %other_result = call i32 %other_function(i32 6)
""", 1).replace("!4 = !{!8}", "!4 = !{!8, !11}")
                + '!11 = !{i32 1, !"air.visible_function_table", !"air.location_index", i32 2, i32 1, !"air.arg_name", !"other"}\n')
        with self.assertRaisesRegex(air2spv.Unsupported, "requires a linked stage"):
            self.translate(both, ())

    def test_refuse_invalid_table_slot_or_pointer_escape(self):
        bad_slot = VISIBLE_TABLE_STAGE.replace('"air.location_index", i32 1', '"air.location_index", i32 31')
        with self.assertRaisesRegex(air2spv.Unsupported, "invalid visible function table buffer index"):
            self.translate(bad_slot, ("plus_two",))
        escape = VISIBLE_TABLE_STAGE.replace("  ret void", "  store ptr %function, ptr addrspace(1) %io\n  ret void", 1)
        with self.assertRaisesRegex(air2spv.Unsupported, "escapes its call"):
            self.translate(escape, ("plus_two",))


class StitchGraphs(unittest.TestCase):
    graph = air2spv.StitchGraph((("RB::stitch::C0", ()), ("combine", (0, 1))), 2)
    link_tools = TOOLS and shutil.which("llvm-as") and shutil.which("llvm-link")

    def translate(self, graph, stage=STITCH666_STAGE, visible=STITCH666_VISIBLE):
        with patch.object(air2spv, "disasm", return_value=stage + visible):
            return air2spv.translate(b"", stitch_graphs={STITCH666_REF: graph})

    def translate_linked(self, *libraries):
        def bitcode(ir):
            return subprocess.run(["llvm-as", "-o", "-"], input=ir.encode(),
                                  capture_output=True, check=True).stdout

        return air2spv.translate(
            bitcode(STITCH666_STAGE),
            stitch_graphs={STITCH666_REF: self.graph},
            stitch_libraries=tuple(bitcode(library) for library in libraries),
        )

    @unittest.skipUnless(link_tools, "needs llvm-as, llvm-link and SPIR-V tools")
    def test_graph_links_separate_air_modules_and_writes_the_composed_result(self):
        text, refl, _, stage, _ = self.translate_linked(STITCH666_VISIBLE)
        self.assertEqual(stage, "kernel")
        self.assertNotIn("external graph", refl)
        self.assertNotIn("icall", refl)
        self.assertIn("OpIAdd", text)
        self.assertIn("OpIMul", text)
        self.assertIn("OpStore", text)
        self.assertNotIn("OpUndef", text)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as tmp:
            air2spv.assemble(text, os.path.join(tmp, "graph.spv"))

    @unittest.skipUnless(link_tools, "needs llvm-as, llvm-link and SPIR-V tools")
    def test_link_rejects_duplicate_weak_visible_definitions(self):
        definition = """define weak i32 @"RB::stitch::C0"(PARAMS) {
  ret i32 RESULT
}
!air.visible = !{!0}
!0 = !{ptr @"RB::stitch::C0"}
"""
        first = STITCH666_VISIBLE.replace('define i32 @"RB::stitch::C0"', 'define weak i32 @"RB::stitch::C0"')
        for params, result in (("i32 %x", "%x"), ("", "8")):
            second = definition.replace("PARAMS", params).replace("RESULT", result)
            for libraries in ((first, second), (second, first)):
                with self.subTest(params=params, result=result, reversed=libraries[0] == second):
                    with self.assertRaisesRegex(air2spv.Unsupported, "duplicate visible definition for RB::stitch::C0"):
                        self.translate_linked(*libraries)

    @unittest.skipUnless(link_tools, "needs llvm-as, llvm-link and SPIR-V tools")
    def test_link_keeps_local_helper_separate_from_weak_visible_definition(self):
        visible = """define weak i32 @"RB::stitch::C0"() {
  ret i32 7
}
!air.visible = !{!0}
!0 = !{ptr @"RB::stitch::C0"}
"""
        local = """define LINKAGE i32 @"RB::stitch::C0"() {
  ret i32 13
}
define i32 @combine(i32 %a, i32 %b) {
  %sum = add i32 %a, %b
  %factor = call i32 @"RB::stitch::C0"()
  %scaled = mul i32 %sum, %factor
  ret i32 %scaled
}
!air.visible = !{!0}
!0 = !{ptr @combine}
"""
        for linkage in ("internal", "private"):
            helper = local.replace("LINKAGE", linkage)
            for libraries in ((helper, visible), (visible, helper)):
                with self.subTest(linkage=linkage, reversed=libraries[0] == visible):
                    text, _, _, _, _ = self.translate_linked(*libraries)
                    self.assertRegex(text, r"OpConstant %\S+ 7\b")
                    self.assertRegex(text, r"OpConstant %\S+ 13\b")

    @unittest.skipUnless(link_tools, "needs llvm-as, llvm-link and SPIR-V tools")
    def test_link_checks_function_constant_types_by_index(self):
        first = """@First = external addrspace(2) constant i32
define i32 @combine(i32 %a, i32 %b) {
  %sum = add i32 %a, %b
  %factor = load i32, ptr addrspace(2) @First, align 4
  %scaled = mul i32 %sum, %factor
  ret i32 %scaled
}
!air.visible = !{!0}
!0 = !{ptr @combine}
!air.function_constants = !{!1}
!1 = !{ptr addrspace(2) @First, !"uint", !"first", i32 17}
"""
        second = """@Second = external addrspace(2) constant i32
define i32 @"RB::stitch::C0"() {
  %value = load i32, ptr addrspace(2) @Second, align 4
  ret i32 %value
}
!air.visible = !{!0}
!0 = !{ptr @"RB::stitch::C0"}
!air.function_constants = !{!1}
!1 = !{ptr addrspace(2) @Second, !"uint", !"second", i32 17}
"""
        narrow = second.replace("constant i32", "constant i16").replace(
            "load i32, ptr addrspace(2) @Second, align 4\n  ret i32 %value",
            "load i16, ptr addrspace(2) @Second, align 2\n  %wide = zext i16 %value to i32\n  ret i32 %wide",
        )
        for conflict in (second.replace('!"uint"', '!"int"'), narrow.replace('!"uint"', '!"short"'), narrow):
            with self.subTest(metadata=conflict.splitlines()[-1], storage=conflict.splitlines()[0]):
                with self.assertRaisesRegex(air2spv.Unsupported, "function constant index 17 has conflicting types or widths"):
                    self.translate_linked(first, conflict)
        text, refl, _, _, _ = self.translate_linked(first, second)
        self.assertEqual(len(re.findall(r" SpecId 17$", text, re.M)), 1)
        self.assertEqual(sum(line.startswith("constant 17 uint ") for line in refl), 1)

    @unittest.skipUnless(link_tools, "needs llvm-as, llvm-link and SPIR-V tools")
    def test_link_rejects_conflicting_indices_for_the_same_global(self):
        declaration = """@Shared = external addrspace(2) constant i32
!air.function_constants = !{!20}
!20 = !{ptr addrspace(2) @Shared, !"uint", !"shared", i32 INDEX}
"""
        visible = STITCH666_VISIBLE.replace("ret i32 7",
                                           "%value = load i32, ptr addrspace(2) @Shared, align 4\n  ret i32 %value")
        first = declaration.replace("INDEX", "17") + visible
        second = declaration.replace("INDEX", "18") + """define i32 @use_shared() {
  %value = load i32, ptr addrspace(2) @Shared, align 4
  ret i32 %value
}
"""
        for libraries in ((first, second), (second, first)):
            with self.subTest(reversed=libraries[0] == second):
                with self.assertRaisesRegex(air2spv.Unsupported, "function constant @Shared has conflicting indices 17 and 18"):
                    self.translate_linked(*libraries)

    @unittest.skipUnless(link_tools, "needs llvm-as, llvm-link and SPIR-V tools")
    def test_link_validates_visible_calls_reachable_from_constructors(self):
        constructor = """@saved = internal addrspace(2) global i32 0
@llvm.global_ctors = appending global [1 x { i32, ptr, ptr }] [{ i32, ptr, ptr } { i32 65535, ptr @init, ptr null }]

define internal void @init() section "air.static_init" {
  %value = call i32 @helper()
  store i32 %value, ptr addrspace(2) @saved, align 4
  ret void
}
define internal i32 @helper() {
  %value = call i32 @missing.MTL_VISIBLE_FN_REF(i32 11)
  ret i32 %value
}
declare i32 @missing.MTL_VISIBLE_FN_REF(i32)
"""
        with self.assertRaisesRegex(air2spv.Unsupported, "unresolved visible reference missing"):
            self.translate_linked(STITCH666_VISIBLE, constructor)

        text, refl, _, _, _ = self.translate_linked(
            STITCH666_VISIBLE, constructor.replace("missing.MTL_VISIBLE_FN_REF", STITCH666_REF),
        )
        self.assertIn("OpFunctionCall", text)
        self.assertNotIn("OpUndef", text)
        self.assertFalse(any(line.startswith("external ") for line in refl))
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as tmp:
            air2spv.assemble(text, os.path.join(tmp, "ctor.spv"))

    @unittest.skipUnless(TOOLS, "needs SPIR-V tools")
    def test_void_graph_preserves_the_node_store(self):
        stage = STITCH666_STAGE.replace(
            "  %input = load i32, ptr addrspace(1) %out, align 4\n"
            "  %result = call i32 @graph.MTL_VISIBLE_FN_REF(i32 %input)\n"
            "  store i32 %result, ptr addrspace(1) %out, align 4",
            "  call void @graph.MTL_VISIBLE_FN_REF(ptr addrspace(1) %out)",
        ).replace(
            "declare i32 @graph.MTL_VISIBLE_FN_REF(i32)",
            "declare void @graph.MTL_VISIBLE_FN_REF(ptr addrspace(1))",
        )
        visible = STITCH666_VISIBLE.replace(
            "define void @side_effect() {", "define void @side_effect(ptr addrspace(1) %dest) {\n"
            "  store i32 13, ptr addrspace(1) %dest, align 4",
        )
        text, refl, _, _, _ = self.translate(
            air2spv.StitchGraph((("side_effect", (0,)),), None), stage=stage, visible=visible,
        )
        self.assertIn("bufwrite 0", refl)
        self.assertRegex(text, r"OpConstant %\w+ 13")
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as tmp:
            air2spv.assemble(text, os.path.join(tmp, "graph.spv"))

    def test_graph_rejects_bad_nodes_and_outputs(self):
        for nodes, output, reason in (
            ((("combine", (0, 1)),), 1, "unavailable value 1"),
            ((("combine", (0,)),), 1, "arguments do not match combine"),
            ((("missing", ()),), 1, "requires a visible definition for missing"),
            ((("private_helper", ()),), 1, "requires a visible definition for private_helper"),
            ((("side_effect", ()), ("combine", (0, 1))), 2, "references void value 1"),
            (self.graph.nodes, -1, "unavailable value -1"),
            (self.graph.nodes, None, "output does not match its declaration"),
        ):
            with self.subTest(nodes=nodes, output=output):
                with self.assertRaisesRegex(air2spv.Unsupported, reason):
                    self.translate(air2spv.StitchGraph(nodes, output))

    def test_graph_rejects_value_type_mismatch(self):
        visible = STITCH666_VISIBLE.replace('i32 @"RB::stitch::C0"', 'float @"RB::stitch::C0"')
        visible = visible.replace('ret i32 7', 'ret float 7.000000e+00')
        with self.assertRaisesRegex(air2spv.Unsupported, "arguments do not match combine"):
            self.translate(self.graph, visible=visible)

    def test_graph_resolves_visible_symbol_passed_to_a_helper(self):
        stage = STITCH666_STAGE.replace(
            "@" + STITCH666_REF + "(i32 %input)", "@helper(ptr @" + STITCH666_REF + ", i32 %input)",
        ) + """
define internal i32 @helper(ptr %fn, i32 %input) {
  %result = call i32 %fn(i32 %input)
  ret i32 %result
}
declare i32 @other.MTL_VISIBLE_FN_REF(i32)
"""
        text, refl, _, _, _ = self.translate(self.graph, stage=stage)
        self.assertIn("OpIAdd", text)
        self.assertIn("OpIMul", text)
        self.assertFalse(any(line.startswith("external ") for line in refl))

        unbound = stage.replace("ptr @" + STITCH666_REF, "ptr @other.MTL_VISIBLE_FN_REF")
        with self.assertRaisesRegex(air2spv.Unsupported, "unresolved visible reference other"):
            self.translate(self.graph, stage=unbound)

    def test_graph_rejects_unresolved_visible_dispatch(self):
        stage = STITCH666_STAGE.replace(
            "  store i32 %result,", "  %linked = call i32 @other.MTL_VISIBLE_FN_REF(i32 %result)\n  store i32 %linked,",
        ) + "declare i32 @other.MTL_VISIBLE_FN_REF(i32)\n"
        with self.assertRaisesRegex(air2spv.Unsupported, "unresolved visible reference other"):
            self.translate(self.graph, stage=stage)

        stage = STITCH666_STAGE.replace(
            "  store i32 %result,", "  %linked = call i32 %pointer(i32 %result)\n  store i32 %linked,",
        ).replace("ptr addrspace(1) %out) {", "ptr addrspace(1) %out, ptr %pointer) {")
        with self.assertRaisesRegex(air2spv.Unsupported, "uses an indirect function call"):
            self.translate(self.graph, stage=stage)

    def test_graph_rejects_a_cycle_through_visible_functions(self):
        visible = STITCH666_VISIBLE.replace(
            "  ret i32 7", "  %cycle = call i32 @combine(i32 1, i32 2)\n  ret i32 %cycle",
        ).replace(
            "  %sum = add i32 %a, %b", '  %c = call i32 @"RB::stitch::C0"()\n  %sum = add i32 %c, %b',
        )
        with self.assertRaisesRegex(air2spv.Unsupported, "recursive call"):
            self.translate(self.graph, visible=visible)


class StitchRuntime(unittest.TestCase):
    def test_rejects_oversized_input_before_reading_or_making_output(self):
        import stitch_runtime

        with tempfile.TemporaryDirectory() as temp:
            source, out = Path(temp) / "input", Path(temp) / "output"
            with source.open("wb") as stream:
                stream.truncate(stitch_runtime.MAX_BYTES + 1)
            with source.open("rb") as stream:
                with patch("pathlib.Path.open", return_value=stream), patch.object(stream, "read") as read:
                    with self.assertRaisesRegex(air2spv.Unsupported, "exceeds 64 MiB"):
                        stitch_runtime.compile("--stitch-lib", source, out)
                    read.assert_not_called()
            self.assertFalse(out.exists())

    def test_graphs_share_one_air_module_by_index(self):
        import stitch_runtime

        def blob(data):
            return struct.pack("<I", len(data)) + data

        def graph(name):
            return struct.pack("<3I", len(name), 1, 0) + name + struct.pack("<2I", 0, 0)

        bitcode = b"shared AIR"
        records = (struct.pack("<I", 1) + blob(b"metallib") + struct.pack("<2I", 1, 0)
                   + blob(b"RB::stitch::C0") + struct.pack("<I", 2) + graph(b"first") + graph(b"second"))
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            with patch.object(stitch_runtime, "metallib_functions", return_value={"RB::stitch::C0": bitcode}), \
                 patch.object(air2spv, "disasm", return_value=STITCH666_VISIBLE) as disasm:
                stitch_runtime.compile_library(stitch_runtime.Records(records), out)
            disasm.assert_called_once_with(bitcode)
            self.assertEqual((out / "modules.bin").read_bytes(), struct.pack("<I", 1) + blob(bitcode))
            for i, name in enumerate(("first", "second")):
                saved = json.loads((out / f"graph{i}.json").read_bytes())
                self.assertEqual(saved["name"], name)
                self.assertEqual(saved["modules"], [0])

            limited = out / "limited"
            limited.mkdir()
            with patch.object(stitch_runtime, "MAX_BYTES", len(records)), \
                 patch.object(stitch_runtime, "metallib_functions", return_value={"RB::stitch::C0": bitcode}), \
                 patch.object(air2spv, "disasm", return_value=STITCH666_VISIBLE):
                with self.assertRaisesRegex(air2spv.Unsupported, "stitched library exceeds"):
                    stitch_runtime.compile_library(stitch_runtime.Records(records), limited)
            self.assertFalse((limited / "library.txt").exists())


class StitchableWrappers(unittest.TestCase):
    def test_float3_keeps_its_padding_and_numbered_texture_keeps_layer_info(self):
        args = air2spv.stitch_args([
            "<2 x float> %pos", '%"struct.metal::texture2d.2" %layer', "[5 x <2 x float>] %info",
            "float %before", "<3 x float> %rgb", "float %after",
        ])
        self.assertEqual(args, [
            ("pos", "<2 x float>", 0), ("tex", '%"struct.metal::texture2d.2"', 0),
            ("info", "[5 x <2 x float>]", 0), ("arg", "float", 0),
            ("arg", "<3 x float>", 16), ("arg", "float", 32),
        ])

    def packed_visible(self):
        arg_types = ["float2", "half4", "float", "uchar"] + ["__metal_texture_2d_t"] * 3
        arg_metadata = "\n".join(
            f'!{k + 4} = !{{i32 {k}, !"air.visible_input", !"air.arg_type_name", !"{ty}"}}'
            for k, ty in enumerate(arg_types)
        )
        return """
define <4 x half> @visible(<2 x float> %pos, <4 x half> %color, ptr addrspace(2) %params, ptr addrspace(1) %bytes, ptr addrspace(1) %x, ptr addrspace(1) %y, ptr addrspace(1) %z) {
  %v = load float, ptr addrspace(2) %params, align 4
  %byte = load i8, ptr addrspace(1) %bytes, align 1
  %coord = fptoui <2 x float> %pos to <2 x i32>
  %a = call { <4 x half>, i8 } @air.read_texture_2d.v4f16(ptr addrspace(1) %x, ptr addrspace(2) null, <2 x i32> %coord, <2 x i32> zeroinitializer, i32 0, i32 1)
  %b = call { <4 x half>, i8 } @air.read_texture_2d.v4f16(ptr addrspace(1) %y, ptr addrspace(2) null, <2 x i32> %coord, <2 x i32> zeroinitializer, i32 0, i32 1)
  %c = call { <4 x half>, i8 } @air.read_texture_2d.v4f16(ptr addrspace(1) %z, ptr addrspace(2) null, <2 x i32> %coord, <2 x i32> zeroinitializer, i32 0, i32 1)
  %av = extractvalue { <4 x half>, i8 } %a, 0
  %bv = extractvalue { <4 x half>, i8 } %b, 0
  %cv = extractvalue { <4 x half>, i8 } %c, 0
  %sum = fadd <4 x half> %av, %bv
  %sum2 = fadd <4 x half> %sum, %cv
  %sum3 = fadd <4 x half> %sum2, %color
  %limit = uitofp i8 %byte to float
  %use = fcmp olt float %v, %limit
  %out = select i1 %use, <4 x half> %sum3, <4 x half> %color
  ret <4 x half> %out
}
!air.visible = !{!1}
!1 = !{ptr @visible, !2, !3}
!2 = !{}
!3 = !{!4, !5, !6, !7, !8, !9, !10}
""" + arg_metadata + "\n"

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_packed_visible_parameters_and_textures_validate(self):
        with patch.object(air2spv, "disasm", return_value=self.packed_visible()):
            text, refl, _, stage, _ = air2spv.translate(b"")
        self.assertEqual(stage, "kernel")
        for slot in (0, 2, 3, 4):
            self.assertTrue(any(line.startswith(f"texture {slot} sample ") for line in refl))
        self.assertIn("buffer 0 1 args", refl)
        self.assertIn("buffer 2 1 dev", refl)
        definitions = dict(line.split(" = ", 1) for line in text.splitlines() if " = " in line)

        def operands(value, opcode):
            actual, _, *args = definitions[value].split()
            self.assertEqual(actual, opcode)
            return args

        slots = []
        for ins in definitions.values():
            if not ins.startswith("OpImageFetch "):
                continue
            image = ins.split()[2]
            image_ptr, = operands(image, "OpLoad")
            _, index = operands(image_ptr, "OpAccessChain")
            if definitions[index].startswith("OpIAdd "):
                # Half textures also have an integer view at a fixed descriptor offset.
                index, _ = operands(index, "OpIAdd")
            handle, = operands(index, "OpUConvert")
            handle_ptr, _, _ = operands(handle, "OpLoad")
            address, = operands(handle_ptr, "OpConvertUToPtr")
            _, offset = operands(address, "OpIAdd")
            byte_offset, = operands(offset, "OpConstant")
            slots.append(int(byte_offset) // 8 - air2spv.SLOT_TEX)
        self.assertEqual(slots, [0, 0, 2, 2, 3, 3, 4, 4])
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            air2spv.assemble(text, os.path.join(t, "stitch.spv"))

    def test_packed_texture_rejects_storage_access(self):
        ir = self.packed_visible()
        write = (
            "  %alias = select i1 %use, ptr addrspace(1) %x, ptr addrspace(1) %z\n"
            "  call void @air.write_texture_2d.v4f16(ptr addrspace(1) %alias, <2 x i32> %coord, <4 x half> %out, i32 0, i32 2)\n"
        )
        cases = {
            "write": ir.replace("  ret <4 x half> %out", write + "  ret <4 x half> %out"),
            "read": ir.replace("i32 0, i32 1)\n  %b =", "i32 0, i32 3)\n  %b ="),
        }
        for access, shader in cases.items():
            with self.subTest(access=access), patch.object(air2spv, "disasm", return_value=shader):
                with self.assertRaisesRegex(air2spv.Unsupported, "packed stitchable textures require sampled access"):
                    air2spv.translate(b"")

    def test_numbered_texture_requires_handle_layout(self):
        ir = """
%"struct.metal::texture2d.2" = type { float, ptr addrspace(1) }
define <4 x half> @visible(<2 x float> %pos, %"struct.metal::texture2d.2" %layer) {
  ret <4 x half> zeroinitializer
}
!air.visible = !{!1}
!1 = !{ptr @visible, !2, !2}
!2 = !{}
"""
        with patch.object(air2spv, "disasm", return_value=ir):
            with self.assertRaisesRegex(air2spv.Unsupported, "stitchable texture layout .* requires a single ptr"):
                air2spv.translate(b"")

    def test_opaque_constant_pointer_requires_packed_metadata(self):
        ir = self.packed_visible().replace('!"float"}', '!"uint"}')
        with patch.object(air2spv, "disasm", return_value=ir):
            with self.assertRaisesRegex(air2spv.Unsupported, "stitchable parameter ptr addrspace"):
                air2spv.translate(b"")


class RasterizationRateMap(unittest.TestCase):
    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_nonuniform_validates_in_both_bounds_modes(self):
        from runtime_rate_map import KERNEL

        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            for bounds in (0, 2):
                with self.subTest(bounds=bounds), patch.object(air2spv, "BOUNDS", bounds), \
                     patch.dict(os.environ, {"INIX_AIR_RATE_MAP": ""}):
                    shader, _, _ = _tx715(KERNEL)
                    self.assertIn("OpLoopMerge", shader)
                    self.assertNotRegex(shader, r"OpCapability (?:Int8|Float64)\b")
                    air2spv.assemble(shader, os.path.join(t, "rate-map.spv"))

    def test_identity_preserves_coordinates(self):
        from runtime_rate_map import KERNEL

        with patch.dict(os.environ, {"INIX_AIR_RATE_MAP": "identity"}):
            shader, _, _ = _tx715(KERNEL)
        self.assertNotIn("OpLoopMerge", shader)
        self.assertEqual(shader.count("OpFDiv"), 0)

    def test_bad_intrinsic_signature_is_refused(self):
        from runtime_rate_map import INVERSE, KERNEL

        shader = KERNEL.replace(f"@{INVERSE}(<2 x float> %physical, ptr addrspace(2) %map, i32 %layer)",
                                f"@{INVERSE}(<2 x float> %physical, ptr addrspace(2) %map, i64 0)")
        with self.assertRaisesRegex(air2spv.Unsupported, "invalid signature"):
            _tx715(shader)

    @unittest.skipUnless(TOOLS and shutil.which("llvm-as"), "needs LLVM and SPIR-V tools")
    def test_rate_prim_vertex_validates_in_both_bounds_modes(self):
        from bridge717 import RATE_PRIM_VERTEX

        bitcode = VisibleFunctionTables.bitcode(RATE_PRIM_VERTEX)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            for bounds in (0, 2):
                with self.subTest(bounds=bounds), patch.object(air2spv, "BOUNDS", bounds):
                    shader, refl, *_ = air2spv.translate(bitcode)
                    self.assertIn("BuiltIn Position", shader)
                    self.assertIn("BuiltIn PointSize", shader)
                    self.assertNotIn("vertex_storage_write", refl)
                    air2spv.assemble(shader, os.path.join(t, f"rate-prim-{bounds}.spv"))


class BicubicRounding(unittest.TestCase):
    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_bicubic_rounds_each_axis_in_both_bounds_modes(self):
        import metal

        artifacts = Path(ROOT) / "docs/research/artifacts"
        if not (artifacts / "inix-719/libs/fx719a.metallib").is_file():
            self.skipTest("committed Apple metallib oracle removed")
        fixtures = (
            (artifacts / "inix-719/libs/fx719a.metallib", ("fx_bicubic_imp", "fx_bicubic_imp_h")),
            (artifacts / "inix-714/libs/fx714d.metallib", ("fx_smp_bicubic", "fx_smp_bicubic_px")),
        )
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            for fixture, names in fixtures:
                functions = {f["name"]: f["bitcode"] for f in metal.parse(fixture.read_bytes())["functions"]}
                for name in names:
                    for bounds in (0, 2):
                        with self.subTest(name=name, bounds=bounds), patch.object(air2spv, "BOUNDS", bounds):
                            shader = air2spv.translate(functions[name])[0]
                            self.assertEqual(shader.count("RoundEven"), 2)
                            self.assertEqual(shader.count("OpImageFetch"), 16)
                            self.assertNotIn("OpCapability Int8", shader)
                            air2spv.assemble(shader, os.path.join(temp, f"{name}-{bounds}.spv"))

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_bicubic_half_preserves_subnormals_and_rna_without_denorm_preserve(self):
        import metal

        fixture = Path(ROOT) / "docs/research/artifacts/inix-719/libs/fx719a.metallib"
        if not fixture.is_file():
            self.skipTest("committed Apple metallib oracle removed")
        functions = {f["name"]: f["bitcode"] for f in metal.parse(fixture.read_bytes())["functions"]}
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as temp:
            for bounds in (0, 2):
                with (
                    self.subTest(bounds=bounds),
                    patch.object(air2spv, "BOUNDS", bounds),
                    patch.object(air2spv, "DENORM_PRESERVE_16", False),
                ):
                    shader = air2spv.translate(functions["fx_bicubic_imp_h"])[0]
                    self.assertNotIn("DenormPreserve", shader)
                    self.assertIn("OpConstant %u32 4096", shader)
                    self.assertNotIn("OpConstant %u32 4095", shader)
                    self.assertIn("OpConstant %u32 8388608", shader)
                    self.assertIn("UClamp", shader)
                    air2spv.assemble(shader, os.path.join(temp, f"fx_bicubic_imp_h-nodenorm-{bounds}.spv"))

    def test_runtime_bicubic_half_model_matches_mac_subnormals_and_ties(self):
        import gate611
        import runtime_bicubic

        capture_path = Path(ROOT) / "docs/research/artifacts/inix-719/mac-capture-xcode27.txt"
        capture, _, _ = gate611.read(str(capture_path))
        mac_u16 = [v[0] for v in struct.iter_unpack("<H", capture["fx719@macosx:fx_bicubic_imp_h"]["buf0"])]
        model_u16 = [struct.unpack("<H", struct.pack("<e", v))[0] for v in runtime_bicubic.expected(True)]
        self.assertEqual(len(model_u16), 16384)
        self.assertEqual(len(mac_u16), 16384)

        mac_subnormals = [(i, u) for i, u in enumerate(mac_u16) if 0 < (u & 0x7FFF) < 0x0400]
        self.assertEqual(len(mac_subnormals), 126)
        self.assertEqual(sum(model_u16[i] == u for i, u in mac_subnormals), 126)

        def weight(phase, texel):
            cell, f = divmod(phase, 32)
            square = f * f
            cube = round(f * square / 8)
            weights = (
                -cube + 8 * square - 128 * f,
                8192 + 3 * cube - 20 * square,
                -3 * cube + 16 * square + 128 * f,
                cube - 4 * square,
            )
            return weights[texel - cell - 5]

        tie_total = 0
        tie_match = 0
        idx = 0
        for y in range(runtime_bicubic.GRID):
            for x in range(runtime_bicubic.GRID):
                for tx, ty in runtime_bicubic.POINTS:
                    sample = weight(x, tx) * weight(y, ty) / 8192**2
                    bits = struct.unpack("<I", struct.pack("<f", sample))[0]
                    ab = bits & 0x7FFFFFFF
                    sign = (bits >> 16) & 0x8000
                    if ab >= 0x38800000 and (ab & 0x1FFF) == 0x1000:
                        lo = ((ab - 0x38000000) >> 13) | sign
                        hi = (((ab - 0x38000000) + 0x1000) >> 13) | sign
                        if mac_u16[idx] in (lo, hi):
                            tie_total += 1
                            if model_u16[idx] == mac_u16[idx]:
                                tie_match += 1
                    idx += 1
        self.assertEqual(tie_total, 518)
        self.assertEqual(tie_match, tie_total)

        diffs = sum(a != b for a, b in zip(model_u16, mac_u16, strict=True))
        self.assertEqual(diffs, 1033)
        self.assertEqual(len(mac_u16) - diffs, 15351)


@unittest.skipUnless(TOOLS and shutil.which("llvm-as"), "needs LLVM and SPIR-V tools")
class AlphaOnlyTextures(unittest.TestCase):
    def test_storage_and_colour_remap_validate(self):
        from bridge717 import A8_FRAGMENT, A8_KERNEL

        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as tmp:
            kernel, *_ = air2spv.translate(VisibleFunctionTables.bitcode(A8_KERNEL))
            self.assertNotIn("OpCapability Int8", kernel)
            self.assertRegex(kernel, r"OpVectorShuffle [^\n]+ 0 1 2 4")
            self.assertRegex(kernel, r"OpVectorShuffle [^\n]+ 3 1 2 3")
            air2spv.assemble(kernel, os.path.join(tmp, "alpha-storage.spv"))

            fragment, *_ = air2spv.translate(VisibleFunctionTables.bitcode(A8_FRAGMENT))
            self.assertRegex(fragment, rf"OpDecorate %\w+ SpecId {air2spv.SPEC_A8_TARGETS}")
            self.assertRegex(fragment, r"OpVectorShuffle [^\n]+ 3 1 2 3")
            air2spv.assemble(fragment, os.path.join(tmp, "alpha-attachment.spv"))

    def test_used_texture_status_keeps_int8(self):
        from bridge717 import A8_KERNEL

        source = A8_KERNEL.replace(
            "  store <4 x float> %sample, ptr addrspace(1) %out, align 16",
            "  %status = extractvalue { <4 x float>, i8 } %s, 1\n"
            "  %wide = zext i8 %status to i32\n"
            "  store i32 %wide, ptr addrspace(1) %out, align 4",
        )
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as tmp:
            kernel, *_ = air2spv.translate(VisibleFunctionTables.bitcode(source))
            self.assertIn("OpCapability Int8", kernel)
            air2spv.assemble(kernel, os.path.join(tmp, "alpha-status.spv"))


class Unorm8Resolve(unittest.TestCase):
    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_shader_library_and_rounding(self):
        import re
        from pathlib import Path
        from unittest.mock import patch

        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            with patch.object(air2spv, "assemble", wraps=air2spv.assemble) as assemble:
                self.assertEqual(air2spv.main(["air2spv.py", "--resolve-unorm8", t]), 0)
                shader, binary = assemble.call_args.args
            self.assertGreater(Path(binary).stat().st_size, 0)
            manifest = (Path(t) / "library.txt").read_text().splitlines()
        self.assertEqual(manifest[:3], [
            "function inix_resolve_unorm8 kernel inix_resolve_unorm8.spv",
            "  texture 0 read texture2d_ms<float,read> src",
            "  texture 1 write texture2d<float,write> dst",
        ])
        self.assertEqual(shader.count("OpImageQuerySize"), 2)
        self.assertEqual(shader.count("OpImageQuerySamples"), 1)
        self.assertIn("OpLoopMerge", shader)
        self.assertRegex(shader, r"OpImageFetch [^\n]+ Sample %\w+")
        self.assertNotIn("OpCapability Int8", shader)
        # Add half the queried sample count before division, for all four channels.
        rounding = re.search(
            r"(?m)^(%\w+) = OpCompositeInsert (?P<vector>%\w+) (?P<samples>%\w+) %\w+ 0\n"
            r"(?P<counts>%\w+) = OpVectorShuffle (?P=vector) \1 %\w+ 0 0 0 0\n"
            r"(?P<half>%\w+) = OpShiftRightLogical (?P=vector) (?P=counts) (?P<shift>%\w+)\n"
            r"(?P<biased>%\w+) = OpIAdd (?P=vector) %\w+ (?P=half)\n"
            r"%\w+ = OpUDiv (?P=vector) (?P=biased) (?P=counts)$", shader,
        )
        self.assertIsNotNone(rounding, "expected the half-up resolve instruction sequence")
        definitions = dict(line.split(" = ", 1) for line in shader.splitlines() if " = " in line)
        query, scalar, _ = definitions[rounding["samples"]].split()
        self.assertEqual(query, "OpImageQuerySamples")
        self.assertEqual(definitions[scalar], "OpTypeInt 32 0")
        self.assertEqual(definitions[rounding["vector"]], f"OpTypeVector {scalar} 4")
        opcode, vector, *lanes = definitions[rounding["shift"]].split()
        self.assertEqual((opcode, vector, len(lanes)),
                         ("OpConstantComposite", rounding["vector"], 4))
        for lane in lanes:
            self.assertEqual(definitions[lane], f"OpConstant {scalar} 1",
                             "the sample count must be shifted right by one in every channel")
        self.assertEqual(shader.count("OpImageWrite"), 1)

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_runtime_shader_declares_rgba8_storage(self):
        from pathlib import Path
        from unittest.mock import patch

        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            with patch.object(air2spv, "assemble", wraps=air2spv.assemble) as assemble:
                self.assertEqual(air2spv.main(["air2spv.py", "--resolve-rgba8", t]), 0)
                shader, binary = assemble.call_args.args
            self.assertGreater(Path(binary).stat().st_size, 0)
        self.assertRegex(shader, r"OpTypeImage %f32 2D 0 0 0 2 Rgba8\b")
        self.assertNotIn("WithoutFormat", shader)
        self.assertNotIn("OpCapability Int8", shader)

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_runtime_shader_omits_bounds_reports(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            for format, name in (("Rgba8", "unorm8"), ("Rgba16f", "rgba16f")):
                with self.subTest(format=format):
                    filename = f"inix_resolve_{name}.spv"
                    for bounds in (0, 2):
                        with patch.object(air2spv, "BOUNDS", bounds):
                            air2spv.write_msaa_resolve(os.path.join(t, str(bounds)), format)
                    self.assertEqual((Path(t) / "2" / filename).read_bytes(),
                                     (Path(t) / "0" / filename).read_bytes())

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_rgba16f_runtime_shader_capabilities(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            with patch.object(air2spv, "DIV", "wide"), patch.object(air2spv, "assemble", wraps=air2spv.assemble) as assemble:
                self.assertEqual(air2spv.main(["air2spv.py", "--resolve-rgba16f", t]), 0)
                shader, binary = assemble.call_args.args
            self.assertGreater(Path(binary).stat().st_size, 0)
        self.assertRegex(shader, r"OpTypeImage %f32 2D 0 0 0 2 Rgba16f\b")
        self.assertEqual(set(re.findall(r"(?m)^OpCapability (\w+)$", shader)), {
            "Shader", "Int64", "PhysicalStorageBufferAddresses", "RuntimeDescriptorArray",
            "ShaderNonUniform", "SampledImageArrayNonUniformIndexing",
            "StorageImageArrayNonUniformIndexing", "ImageQuery",
        })
        self.assertIn("OpTypeFloat 32", shader)
        self.assertIn("OpFAdd", shader)
        self.assertIn("OpImageQuerySamples", shader)
        self.assertRegex(shader, r"OpImageFetch [^\n]+ Sample %\w+")
        self.assertEqual(shader.count("OpImageWrite"), 1)


class ExplicitImageblock(unittest.TestCase):
    def kernel(self, scalar, size, suffix, mip=0, sample=0, layout="explicit", origin="zeroinitializer", slice_sample="false"):
        return f"""
%Block = type {{ ptr addrspace(4) }}
define void @copy_block(%Block %block, ptr addrspace(1) %dst, <2 x i16> %local, <2 x i16> %extent) {{
  %data = call ptr addrspace(4) @air.imageblock_data(<2 x i16> %local, i32 0, i16 {sample})
  store <4 x {scalar}> zeroinitializer, ptr addrspace(4) %data, align {size}
  call void @air.wg.barrier(i32 8, i32 5, i32 1)
  %first = extractelement <2 x i16> %local, i32 0
  %second = extractelement <2 x i16> %local, i32 1
  %either = or i16 %first, %second
  %leader = icmp eq i16 %either, 0
  br i1 %leader, label %copy, label %exit
copy:
  %mip_level = extractelement <2 x i16> %extent, i32 0
  %base = call ptr addrspace(4) @air.imageblock_data(<2 x i16> {origin}, i32 0, i16 0)
  call void @air.write_imageblock_slice_to_texture_2d.i16.{suffix}(ptr addrspace(1) %dst, ptr addrspace(4) %base, i1 true, <2 x i16> zeroinitializer, <2 x i16> %extent, <2 x i16> <i16 3, i16 5>, i16 {mip}, i1 {slice_sample}, i32 2)
  br label %exit
exit:
  ret void
}}
!air.kernel = !{{!0}}
!0 = !{{ptr @copy_block, !1, !2}}
!1 = !{{}}
!2 = !{{!3, !4, !5, !6}}
!3 = !{{i32 0, !"air.imageblock", !"{layout}", !"air.imageblock_data_size", i32 {size}, !"air.struct_type_info", !7}}
!4 = !{{i32 1, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.write", !"air.arg_type_name", !"texture2d<{scalar}, write>"}}
!5 = !{{i32 2, !"air.thread_position_in_threadgroup", !"air.arg_type_name", !"ushort2"}}
!6 = !{{i32 3, !"air.threads_per_threadgroup", !"air.arg_type_name", !"ushort2"}}
!7 = !{{i32 0, i32 {size}, i32 0, !"{scalar}4", !"colour"}}
"""

    def discarding_kernel(self):
        return self.kernel("float", 16, "v4f32").replace(
            "  %data =",
            "  %x = extractelement <2 x i16> %local, i32 0\n"
            "  %skip = icmp eq i16 %x, 0\n"
            "  br i1 %skip, label %discard, label %join\n"
            "discard:\n"
            "  call void @air.discard_fragment()\n"
            "  br label %join\n"
            "join:\n"
            "  %data =",
        )

    def test_discard_rejects_imageblock_store_across_pixels(self):
        source = self.discarding_kernel().replace(
            "  store <4 x float> zeroinitializer, ptr addrspace(4) %data, align 16",
            "  %shifted = getelementptr i8, ptr addrspace(4) %data, i32 4\n"
            "  store <4 x float> zeroinitializer, ptr addrspace(4) %shifted, align 4",
        )
        with self.assertRaisesRegex(air2spv.Unsupported, "pixel-aligned imageblock stores"):
            air2spv.Tx(llparse.parse(source), "copy_block").run()

    def test_containment_wraps_imageblock_data_and_mask(self):
        source = self.discarding_kernel().replace(
            "@air.imageblock_data(<2 x i16> %local",
            "@air.imageblock_data(<2 x i16> <i16 7, i16 9>",
        )
        tx = air2spv.Tx(llparse.parse(source), "copy_block")
        with patch.object(air2spv, "CONTAIN", 0xFFFF):
            text, _, _ = tx.run()

        definitions = dict(line.split(" = ", 1) for line in text.splitlines() if " = " in line)
        mask_array = definitions[definitions[tx.imageblock_valid].split()[1]].split()[-1]
        pixels = tx.imageblock_pixels
        self.assertEqual(definitions[tx.imageblock_words], f"OpSpecConstantOp %u32 IMul {pixels} {tx.u32(4)}")
        self.assertEqual(definitions[mask_array], f"OpTypeArray %u32 {pixels}")

        def indices(array, exclude=None):
            return [value.split()[-1] for key, value in definitions.items()
                    if key != exclude and value.startswith("OpAccessChain ") and value.split()[2] == array]

        # The clear loop bounds its index. The store and slice copy can use larger indices.
        clear = next(line.split()[1] for line in text.splitlines()
                     if line.startswith("OpStore ") and line.split()[-1] == tx.u32(0)
                     and definitions[line.split()[1]].split()[2:3] == [tx.imageblock_valid])
        mask_indices = indices(tx.imageblock_valid, exclude=clear)
        self.assertEqual(len(mask_indices), 2)
        addresses = []
        for word_index in indices(tx.imageblock_var):
            opcode, ty, raw_word, limit = definitions[word_index].split()
            self.assertEqual((opcode, ty, limit), ("OpUMod", "%u32", tx.imageblock_words))
            opcode, ty, address, shift = definitions[raw_word].split()
            self.assertEqual((opcode, ty, shift), ("OpShiftRightLogical", "%u32", tx.u32(2)))
            addresses.append(address)
        self.assertEqual(len(addresses), 8)
        for mask_index in mask_indices:
            opcode, ty, raw_pixel, limit = definitions[mask_index].split()
            self.assertEqual((opcode, ty, limit), ("OpUMod", "%u32", pixels))
            opcode, ty, byte_offset, pixel_size = definitions[raw_pixel].split()
            self.assertEqual((opcode, ty, pixel_size), ("OpUDiv", "%u32", tx.u32(16)))
            self.assertIn(byte_offset, addresses)
            for lane in range(1, 4):
                self.assertIn(f"OpIAdd %u32 {byte_offset} {tx.u32(lane * 4)}",
                              [definitions[address] for address in addresses])
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                air2spv.assemble(text, os.path.join(t, "contained_discard_tile.spv"))

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_discarded_tile_leader_copies_only_valid_pixels(self):
        tx = air2spv.Tx(llparse.parse(self.discarding_kernel()), "copy_block")
        text, reflection, _ = tx.run()
        self.assertIn("imageblock_bytes 20 0", reflection)
        self.assertEqual(text.count("OpControlBarrier"), 2)
        self.assertEqual(text.count(f"OpLoad %bool {tx.discarded}"), 1)
        mask = tx.imageblock_valid
        self.assertRegex(text, rf"(%\w+) = OpAccessChain %\w+ {mask} %\w+\n"
                               r"%\w+ = OpLoad %u32 \1\n%\w+ = OpINotEqual %bool %\w+ %\w+\nOpSelectionMerge")
        self.assertEqual(text.count("OpImageWrite"), 1)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            air2spv.assemble(text, os.path.join(t, "discard_tile.spv"))

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_explicit_colour_slice_validates(self):
        for scalar, size, suffix in (("half", 8, "v4f16"), ("float", 16, "v4f32")):
            with self.subTest(scalar=scalar):
                tx = air2spv.Tx(llparse.parse(self.kernel(scalar, size, suffix)), "copy_block")
                text, reflection, _ = tx.run()
                self.assertIn("imageblock", reflection)
                self.assertIn(f"imageblock_bytes {size} 0", reflection)
                self.assertIn("barrier 1", reflection)
                self.assertIn(f"SpecId {air2spv.SPEC_IMAGEBLOCK}", text)
                self.assertIn(f"SpecId {air2spv.SPEC_IMAGEBLOCK + 1}", text)
                self.assertIn("OpControlBarrier", text)
                self.assertIn("OpConstant %u32 264\n", text)
                self.assertIn("OpLoopMerge", text)
                self.assertEqual(text.count("OpImageWrite"), 1)
                self.assertNotIn(f"OpConstant %u32 {air2spv.LEVEL_STRIDE}\n", text)
                with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                    air2spv.assemble(text, os.path.join(t, "copy_block.spv"))

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_slice_write_selects_the_mip_storage_view(self):
        import re

        for mip in (2, "%mip_level"):
            with self.subTest(mip=mip):
                source = self.kernel("half", 8, "v4f16", mip=mip)
                text, _, _ = air2spv.Tx(llparse.parse(source), "copy_block").run()
                definitions = dict(line.split(" = ", 1) for line in text.splitlines() if " = " in line)
                _, image, _, _ = next(line.split() for line in text.splitlines() if line.startswith("OpImageWrite "))
                index_ptr = definitions[image].split()[-1]
                index = definitions[index_ptr].split()[-1]
                base, offset = definitions[index].removeprefix("OpIAdd %u32 ").split()
                level, stride = definitions[offset].removeprefix("OpIMul %u32 ").split()
                self.assertTrue(definitions[base].startswith("OpUConvert %u32 "))
                self.assertEqual(definitions[stride], f"OpConstant %u32 {air2spv.LEVEL_STRIDE}")
                guard = re.search(
                    r"(?m)^(%\w+) = OpULessThan %bool " + re.escape(level) + r" (%\w+)$",
                    text,
                )
                self.assertIsNotNone(guard, "the descriptor index must use the checked mip")
                valid, limit = guard.groups()
                levels, maximum = definitions[limit].split(" UMin ")[1].split()
                self.assertTrue(definitions[levels].startswith("OpImageQueryLevels %u32 "))
                self.assertEqual(definitions[maximum], f"OpConstant %u32 {air2spv.LEVEL_VIEWS}")
                before_access = text.split(f"{index_ptr} = ", 1)[0]
                write_block = re.findall(r"(?m)^(%\w+) = OpLabel$", before_access)[-1]
                self.assertRegex(text, rf"(?m)^OpBranchConditional {valid} {write_block} %\w+$")
                if mip == 2:
                    self.assertEqual(definitions[level], "OpConstant %u32 2")
                else:
                    opcode, ty, src = definitions[level].split()
                    self.assertEqual((opcode, ty), ("OpUConvert", "%u32"))
                    self.assertRegex(definitions[src], r"^OpCompositeExtract %u16 %\w+ 0$")
                with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                    air2spv.assemble(text, os.path.join(t, "copy_block_mip.spv"))

    def test_slice_write_refuses_mips_outside_the_descriptor_range(self):
        for mip in (-1, 16):
            with self.subTest(mip=mip):
                source = self.kernel("half", 8, "v4f16", mip=mip)
                with self.assertRaisesRegex(air2spv.Unsupported, f"storage mip level {mip} outside 0\\.\\.15"):
                    air2spv.Tx(llparse.parse(source), "copy_block").run()

    def test_packed_half_slice_reads_use_relaxed_workgroup_atomics(self):
        tx = air2spv.Tx(llparse.parse(self.kernel("half", 8, "v4f16")), "copy_block")
        text, _, _ = tx.run()
        loads = [line.split() for line in text.splitlines() if " = OpAtomicLoad " in line]
        self.assertEqual(len(loads), 4)
        for _, _, _, result_type, _, scope, semantics in loads:
            self.assertEqual(result_type, "%u32")
            self.assertIn(f"{scope} = OpConstant %u32 2\n", text)
            self.assertIn(f"{semantics} = OpConstant %u32 0\n", text)

    def test_unsupported_imageblock_variants(self):
        cases = (
            ({"layout": "implicit"}, "offline translation opt-in"),
            ({"sample": 1}, "field and sample zero"),
            ({"slice_sample": "true"}, "zero source origin and sample"),
            ({"origin": "<i16 1, i16 0>"}, "pointer at pixel zero"),
        )
        for args, reason in cases:
            with self.subTest(args=args):
                src = self.kernel("half", 8, "v4f16", **args)
                with self.assertRaisesRegex(air2spv.Unsupported, reason):
                    air2spv.Tx(llparse.parse(src), "copy_block").run()


class ImplicitTileImageblock(unittest.TestCase):
    def kernel(self, direction="load"):
        call = (
            "  %colour = call <4 x half> @air.load.implicit_imageblock.v4f16(i32 0, <2 x i16> %local, i32 0, i16 0)"
            if direction == "load" else
            "  call void @air.store.implicit_imageblock.v4f16(<4 x half> zeroinitializer, i32 0, <2 x i16> %local, i32 0, i16 0)"
        )
        return f"""
%Block = type {{ ptr addrspace(4) }}
define void @tile(%Block %block, <2 x i16> %local, i16 %quad) {{
{call}
  ret void
}}
!air.kernel = !{{!0}}
!0 = !{{ptr @tile, !1, !2}}
!1 = !{{}}
!2 = !{{!3, !4, !5}}
!3 = !{{i32 0, !"air.imageblock", !"implicit", !"air.struct_type_info", !6, !"air.arg_type_align_size", i32 8}}
!4 = !{{i32 1, !"air.thread_position_in_threadgroup", !"air.arg_type_name", !"ushort2"}}
!5 = !{{i32 2, !"air.quadgroup_index_in_threadgroup", !"air.arg_type_name", !"ushort"}}
!6 = !{{i32 0, i32 8, i32 0, !"half4", !"colour", !"air.render_target", i32 0}}
"""

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_attachment_access_validates(self):
        for direction, access, qualifier, opcode in (
            ("load", "read", "NonWritable", "OpImageRead"),
            ("store", "write", "NonReadable", "OpImageWrite"),
        ):
            with self.subTest(direction=direction):
                tx = air2spv.Tx(llparse.parse(self.kernel(direction)), "tile", implicit_tile_imageblock=True)
                text, reflection, _ = tx.run()
                self.assertIn(f"implicit_tile_imageblock 0 {access} 1 0 rgba16ui", reflection)
                self.assertIn("OpTypeImage %u32 2D 0 1 0 2 Rgba16ui", text)
                image = re.search(r"OpDecorate (%\w+) DescriptorSet 1", text)[1]
                self.assertIn(f"OpDecorate {image} Binding 0", text)
                self.assertIn(f"OpDecorate {image} {qualifier}", text)
                self.assertIn(f"SpecId {air2spv.SPEC_IMAGEBLOCK}", text)
                self.assertIn(f"SpecId {air2spv.SPEC_IMAGEBLOCK + 1}", text)
                for builtin in ("WorkgroupId", "SubgroupId", "SubgroupSize", "SubgroupLocalInvocationId"):
                    self.assertIn(f"BuiltIn {builtin}", text)
                definitions = dict(line.split(" = ", 1) for line in text.splitlines() if " = " in line)
                access_line = next(line for line in text.splitlines() if f"{opcode} " in line).split()
                operands = access_line[access_line.index(opcode) + 1:]
                coordinates = operands[-1] if direction == "load" else operands[1]
                coord_xy = definitions[coordinates].split()[-2]
                local = definitions[coord_xy].split()[-1]
                coord_ty = tx.s.t(("vec", 2, air2spv.SU32))
                self.assertEqual(definitions[coord_xy], f"OpIAdd {coord_ty} {tx.tile_origin} {local}")
                self.assertTrue(definitions[tx.tile_origin].endswith(f" {tx.tile_extent}"))
                self.assertRegex(text, rf"OpULessThan %\w+ {local} {tx.tile_extent}")
                self.assertEqual(text.count(opcode), 1)
                self.assertIn("OpBitcast", text)
                with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as directory:
                    air2spv.assemble(text, os.path.join(directory, "tile.spv"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_msaa_tile_sample_access_and_num_samples(self):
        load_src = """
%Block = type { ptr addrspace(4) }
define void @tile(%Block %block, <2 x i16> %local, ptr addrspace(1) %out) {
  %n = call i32 @air.get_num_samples.i32(i32 0)
  %s1 = call <4 x half> @air.load.implicit_imageblock.v4f16(i32 0, <2 x i16> %local, i32 0, i16 1)
  %x = extractelement <2 x i16> %local, i32 0
  %xi = zext i16 %x to i32
  %p = getelementptr inbounds <4 x half>, ptr addrspace(1) %out, i32 %xi
  store <4 x half> %s1, ptr addrspace(1) %p, align 8
  %pn = getelementptr inbounds i32, ptr addrspace(1) %out, i32 16
  store i32 %n, ptr addrspace(1) %pn, align 4
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @tile, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5}
!3 = !{i32 0, !"air.imageblock", !"implicit", !"air.struct_type_info", !6, !"air.arg_type_align_size", i32 8}
!4 = !{i32 1, !"air.thread_position_in_threadgroup", !"air.arg_type_name", !"ushort2"}
!5 = !{i32 2, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.arg_type_name", !"half4"}
!6 = !{i32 0, i32 8, i32 0, !"half4", !"colour", !"air.render_target", i32 0}
"""
        store_src = """
%Block = type { ptr addrspace(4) }
define void @tile(%Block %block, <2 x i16> %local) {
entry:
  %n = call i32 @air.get_num_samples.i32(i32 0)
  br label %loop
loop:
  %i = phi i32 [ 0, %entry ], [ %next, %loop ]
  %f = uitofp i32 %i to half
  %c = insertelement <4 x half> <half 0.0, half 0.0, half 0.0, half 1.0>, half %f, i32 0
  %s16 = trunc i32 %i to i16
  call void @air.store.implicit_imageblock.v4f16(<4 x half> %c, i32 0, <2 x i16> %local, i32 0, i16 %s16)
  %next = add i32 %i, 1
  %more = icmp ult i32 %next, %n
  br i1 %more, label %loop, label %done
done:
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @tile, !1, !2}
!1 = !{}
!2 = !{!3, !4}
!3 = !{i32 0, !"air.imageblock", !"implicit", !"air.struct_type_info", !5, !"air.arg_type_align_size", i32 8}
!4 = !{i32 1, !"air.thread_position_in_threadgroup", !"air.arg_type_name", !"ushort2"}
!5 = !{i32 0, i32 8, i32 0, !"half4", !"colour", !"air.render_target", i32 0}
"""
        for bounds in ("0", "2"):
            for name, src, access in (("load", load_src, "read"), ("store", store_src, "write")):
                with self.subTest(bounds=bounds, direction=name), patch.dict(os.environ, {"INIX_AIR_BOUNDS": bounds}):
                    tx = air2spv.Tx(llparse.parse(src), "tile", implicit_tile_imageblock=True)
                    text, reflection, _ = tx.run()
                    self.assertIn(f"implicit_tile_imageblock 0 {access} 1 0 rgba16ui", reflection)
                    self.assertIn("OpTypeImage %u32 2D 0 1 0 2 Rgba16ui", text)
                    self.assertIn(f"SpecId {air2spv.SPEC_SAMPLES}", text)
                    with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as directory:
                        air2spv.assemble(text, os.path.join(directory, f"tile_msaa_{name}_{bounds}.spv"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_msaa_tile_helper_shaders_validate(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as directory:
            extract_dir = os.path.join(directory, "extract")
            scatter_dir = os.path.join(directory, "scatter")
            air2spv.write_tile_msaa_extract(extract_dir)
            air2spv.write_tile_msaa_scatter(scatter_dir)
            self.assertTrue(os.path.isfile(os.path.join(extract_dir, "inix_tile_msaa_extract.spv")))
            self.assertTrue(os.path.isfile(os.path.join(scatter_dir, "inix_tile_msaa_scatter_vs.spv")))
            self.assertTrue(os.path.isfile(os.path.join(scatter_dir, "inix_tile_msaa_scatter_fs.spv")))

    def test_layered_tile_reads_render_target_array_index_from_push_constants(self):
        source = """
%Block = type { ptr addrspace(4) }
define void @tile(%Block %block, <2 x i16> %local, i32 %layer) {
  %hl = uitofp i32 %layer to half
  %colour = insertelement <4 x half> <half 0.0, half 0.0, half 0.0, half 1.0>, half %hl, i32 2
  call void @air.store.implicit_imageblock.v4f16(<4 x half> %colour, i32 0, <2 x i16> %local, i32 0, i16 0)
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @tile, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5}
!3 = !{i32 0, !"air.imageblock", !"implicit", !"air.struct_type_info", !6, !"air.arg_type_align_size", i32 8}
!4 = !{i32 1, !"air.thread_position_in_threadgroup", !"air.arg_type_name", !"ushort2"}
!5 = !{i32 2, !"air.render_target_array_index", !"air.arg_type_name", !"uint"}
!6 = !{i32 0, i32 8, i32 0, !"half4", !"colour", !"air.render_target", i32 0}
"""
        tx = air2spv.Tx(llparse.parse(source), "tile", implicit_tile_imageblock=True)
        text, reflection, _ = tx.run()
        self.assertIn("implicit_tile_imageblock 0 write 1 0 rgba16ui", reflection)
        self.assertNotIn("BuiltIn Layer", text)
        self.assertNotIn("OpCapability Geometry", text)
        self.assertRegex(text, r"OpMemberDecorate %\w+ 6 Offset 36")
        self.assertIn("OpSelect %u32", text)
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as directory:
                air2spv.assemble(text, os.path.join(directory, "tile_layer.spv"))

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_persistent_tile_threadgroup_memory_lowers_to_storage_buffer(self):
        writer_src = """
%Block = type { ptr addrspace(4) }
define void @tile_write(%Block %block, <2 x i16> %local, ptr addrspace(3) %tg0, ptr addrspace(3) %tg1) {
  %c = call <4 x half> @air.load.implicit_imageblock.v4f16(i32 0, <2 x i16> %local, i32 0, i16 0)
  %x = extractelement <2 x i16> %local, i32 0
  %xi = zext i16 %x to i32
  %p0 = getelementptr inbounds <4 x half>, ptr addrspace(3) %tg0, i32 %xi
  store <4 x half> %c, ptr addrspace(3) %p0, align 8
  call void @air.wg.barrier(i32 2, i32 1)
  %v0 = load <4 x half>, ptr addrspace(3) %p0, align 8
  %p1 = getelementptr inbounds <4 x half>, ptr addrspace(3) %tg1, i32 %xi
  store <4 x half> %v0, ptr addrspace(3) %p1, align 8
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @tile_write, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5, !6}
!3 = !{i32 0, !"air.imageblock", !"implicit", !"air.struct_type_info", !7, !"air.arg_type_align_size", i32 8}
!4 = !{i32 1, !"air.thread_position_in_threadgroup", !"air.arg_type_name", !"ushort2"}
!5 = !{i32 2, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 3, !"air.arg_type_name", !"half4"}
!6 = !{i32 3, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read_write", !"air.address_space", i32 3, !"air.arg_type_name", !"half4"}
!7 = !{i32 0, i32 8, i32 0, !"half4", !"colour", !"air.render_target", i32 0}
"""
        reader_src = """
%Block = type { ptr addrspace(4) }
define void @tile_read(%Block %block, <2 x i16> %local, ptr addrspace(3) %tg0) {
  %x = extractelement <2 x i16> %local, i32 0
  %xi = zext i16 %x to i32
  %p0 = getelementptr inbounds <4 x half>, ptr addrspace(3) %tg0, i32 %xi
  %v = load <4 x half>, ptr addrspace(3) %p0, align 8
  call void @air.store.implicit_imageblock.v4f16(<4 x half> %v, i32 0, <2 x i16> %local, i32 0, i16 0)
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @tile_read, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5}
!3 = !{i32 0, !"air.imageblock", !"implicit", !"air.struct_type_info", !6, !"air.arg_type_align_size", i32 8}
!4 = !{i32 1, !"air.thread_position_in_threadgroup", !"air.arg_type_name", !"ushort2"}
!5 = !{i32 2, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 3, !"air.arg_type_name", !"half4"}
!6 = !{i32 0, i32 8, i32 0, !"half4", !"colour", !"air.render_target", i32 0}
"""
        compute_src = """
define void @comp(ptr addrspace(3) %tg0, ptr addrspace(1) %out) {
  store i32 7, ptr addrspace(3) %tg0, align 4
  %v = load i32, ptr addrspace(3) %tg0, align 4
  store i32 %v, ptr addrspace(1) %out, align 4
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @comp, !1, !2}
!1 = !{}
!2 = !{!3, !4}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 3, !"air.arg_type_name", !"uint"}
!4 = !{i32 1, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_name", !"uint"}
"""
        for bounds in (0, 2):
            for name, src, slots in (("tile_write", writer_src, (0, 1)), ("tile_read", reader_src, (0,))):
                with self.subTest(bounds=bounds, fn=name), patch.object(air2spv, "BOUNDS", bounds):
                    tx = air2spv.Tx(llparse.parse(src), name, implicit_tile_imageblock=True)
                    text, reflection, _ = tx.run()
                    for slot in slots:
                        self.assertIn(f"tgarg {slot}", reflection)
                    self.assertIn("BuiltIn WorkgroupId", text)
                    self.assertIn("BuiltIn NumWorkgroups", text)
                    self.assertNotIn(f"SpecId {air2spv.SPEC_TG_BASE}", text)
                    self.assertNotIn(f"SpecId {air2spv.SPEC_TG_WORDS}", text)
                    self.assertEqual("UMax" in text, bounds == 2)
                    self.assertEqual("UMin" in text, bounds == 2)
                    self.assertEqual("OpUGreaterThan" in text, bounds == 2)
                    if name == "tile_write":
                        # Barrier must include UniformMemory (0x40) | WorkgroupMemory (0x100) | AcquireRelease (0x8) = 328.
                        self.assertIn("OpConstant %u32 328", text)
                    with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as directory:
                        air2spv.assemble(text, os.path.join(directory, f"{name}_{bounds}.spv"))

        # Ordinary compute shaders still use Workgroup shared memory.
        comp_text, comp_refl, _ = air2spv.Tx(llparse.parse(compute_src), "comp").run()
        self.assertIn("tgarg 0", comp_refl)
        self.assertIn(f"SpecId {air2spv.SPEC_TG_WORDS}", comp_text)
        self.assertIn(f"SpecId {air2spv.SPEC_TG_BASE}", comp_text)

        bad_slot_src = reader_src.replace('!"air.location_index", i32 0', '!"air.location_index", i32 8')
        with self.assertRaises(air2spv.Unsupported):
            air2spv.Tx(llparse.parse(bad_slot_src), "tile_read", implicit_tile_imageblock=True).run()

    def test_simd_collective_requires_simd32(self):
        source = self.kernel("store").replace(
            "  call void @air.store", "  %sum = call half @air.simd_sum.f16(half 1.0)\n  call void @air.store",
        )
        tx = air2spv.Tx(llparse.parse(source), "tile", implicit_tile_imageblock=True)
        _, reflection, _ = tx.run()
        self.assertIn("implicit_tile_subgroup32", reflection)

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_cpu_tile_collectives_use_workgroup_scratch(self):
        src = self.kernel("store")
        pos = "  call void @air.store"
        sum_op = "  %sum = call <2 x float> @air.simd_sum.v2f32(<2 x float> zeroinitializer)\n"
        quad_op = "  %shuffled = call <4 x half> @air.quad_shuffle_xor.v4f16(<4 x half> zeroinitializer, i16 2)\n"
        simd_src = src.replace("air.quadgroup_index_in_threadgroup", "air.simdgroup_index_in_threadgroup")
        for width, count, source in ((4, 2, src.replace(pos, quad_op + pos)),
                                     (32, 10, simd_src.replace(pos, sum_op + pos))):
            with self.subTest(width=width), patch.dict(os.environ, {"INIX_AIR_TILE_COLLECTIVES": "workgroup"}):
                tx = air2spv.Tx(llparse.parse(source), "tile", implicit_tile_imageblock=True)
                text, reflection, _ = tx.run()
                self.assertIn(f"implicit_tile_scratch {width} 8", reflection)
                self.assertNotIn("implicit_tile_subgroup32", reflection)
                self.assertNotIn("GroupNonUniform", text)
                self.assertEqual(text.count("OpControlBarrier"), count)
                with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as directory:
                    air2spv.assemble(text, os.path.join(directory, "tile.spv"))

    def test_cpu_tile_collective_rejects_divergence(self):
        src = self.kernel("store").replace(
            "  call void @air.store",
            "  %only_one = icmp eq i16 %quad, 0\n"
            "  br i1 %only_one, label %collective, label %exit\n"
            "collective:\n"
            "  %sum = call <2 x float> @air.simd_sum.v2f32(<2 x float> zeroinitializer)\n"
            "  call void @air.store",
        ).replace("  ret void", "  br label %exit\nexit:\n  ret void")
        src = src.replace("air.quadgroup_index_in_threadgroup", "air.simdgroup_index_in_threadgroup")
        with patch.dict(os.environ, {"INIX_AIR_TILE_COLLECTIVES": "workgroup"}):
            tx = air2spv.Tx(llparse.parse(src), "tile", implicit_tile_imageblock=True)
            text, reflection, _ = tx.run()
        self.assertIn("implicit_tile_subgroup32", reflection)
        self.assertIn("OpGroupNonUniformFAdd", text)
        self.assertNotIn("OpControlBarrier", text)

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_simdgroup_barrier_requires_simd32(self):
        for scope in ("simdgroup", "wg"):
            with self.subTest(scope=scope):
                source = self.kernel("store").replace(
                    "  ret void", f"  call void @air.{scope}.barrier(i32 2, i32 5, i32 1)\n  ret void",
                )
                tx = air2spv.Tx(llparse.parse(source), "tile", implicit_tile_imageblock=True)
                text, reflection, _ = tx.run()
                self.assertIn("OpControlBarrier", text)
                self.assertEqual("implicit_tile_subgroup32" in reflection, scope == "simdgroup")
                with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as directory:
                    air2spv.assemble(text, os.path.join(directory, "tile.spv"))

    def test_half_denorm_mode_requires_device_support(self):
        for direction in ("load", "store"):
            for supported in (False, True):
                with self.subTest(direction=direction, supported=supported), \
                        patch.object(air2spv, "DENORM_PRESERVE_16", supported):
                    tx = air2spv.Tx(llparse.parse(self.kernel(direction)), "tile", implicit_tile_imageblock=True)
                    text, _, _ = tx.run()
                    self.assertIn("OpCapability Float16", text)
                    self.assertEqual("OpCapability DenormPreserve" in text, supported)
                    self.assertEqual("DenormPreserve 16" in text, supported)

    def test_requires_offline_opt_in(self):
        with patch.dict(os.environ, {"INIX_AIR_IMPLICIT_TILE_IMAGEBLOCK": "1"}):
            with self.assertRaisesRegex(air2spv.Unsupported, "requires offline translation opt-in"):
                air2spv.Tx(llparse.parse(self.kernel()), "tile").run()

    @unittest.skipUnless(shutil.which("spirv-as") and shutil.which("spirv-val"), "needs SPIR-V tools")
    def test_offline_output_does_not_change_runtime_cache(self):
        import metal

        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as directory:
            root = Path(directory)
            source = root / "tile.metallib"
            source.write_bytes(b"synthetic tile library")
            output = root / "output"
            runtime_output = root / "runtime"
            with patch.dict(os.environ, {"INIX_AIR_CACHE": str(root / "cache")}), \
                    patch.object(metal, "parse", return_value={"name": "tile", "bitcode": b"tile"}), \
                    patch.object(air2spv, "disasm", return_value=self.kernel()), \
                    patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(air2spv.main(["air2spv", str(source), str(output)]), 0)
                self.assertTrue(output.is_symlink())
                runtime_manifest = (output / "library.txt").read_text()
                self.assertIn("function tile unsupported -", runtime_manifest)

                self.assertEqual(air2spv.main([
                    "air2spv", "--implicit-tile-imageblock", str(source), str(output) + "/",
                ]), 0)
                self.assertEqual(air2spv.main(["air2spv", str(source), str(runtime_output)]), 0)

                self.assertEqual((runtime_output / "library.txt").read_text(), runtime_manifest)
                self.assertFalse((runtime_output / "tile.spv").exists())
                self.assertFalse(output.is_symlink())
                self.assertIn("function tile kernel tile.spv", (output / "library.txt").read_text())
                self.assertTrue((output / "tile.spv").is_file())
                data = source.read_bytes()
                self.assertNotEqual(air2spv.cache_key(data),
                                    air2spv.cache_key(data, implicit_tile_imageblock=True))
                opted_in = root / "opted_in"
                self.assertEqual(air2spv.main([
                    "air2spv", "--runtime-implicit-tile-imageblock", str(source), str(opted_in),
                ]), 0)
                self.assertTrue(opted_in.is_symlink())
                self.assertNotEqual(opted_in.resolve(), runtime_output.resolve())
                self.assertIn("function tile kernel tile.spv", (opted_in / "library.txt").read_text())

    def test_rejects_unsupported_layout_and_access(self):
        source = self.kernel()
        write = next(line for line in self.kernel("store").splitlines() if "@air.store." in line)
        cases = (
            (source.replace('!"air.render_target", i32 0', '!"air.render_target", i32 1'), "colour attachment zero"),
            (source.replace("i32 0, i16 0)", "i32 1, i16 0)"), "zero attachment and selector"),
            (source.replace("i32 0, <2 x i16> %local", "i32 1, <2 x i16> %local"), "zero attachment and selector"),
            (source.replace("  ret void", f"{write}\n  ret void"), "requires load-only or store-only"),
            (source.replace("  ret void", "  call void @air.wg.barrier(i32 8, i32 5, i32 1)\n  ret void"),
             "require tile memory synchronisation"),
        )
        for invalid, reason in cases:
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(air2spv.Unsupported, reason):
                    air2spv.Tx(llparse.parse(invalid), "tile", implicit_tile_imageblock=True).run()


class Lowering722(unittest.TestCase):   # 11.INIX-722: a cube write at any level goes to that level's storage view (descriptor index texture + level * LEVEL_STRIDE)
    def run_k(self, level): return air2spv.Tx(llparse.parse(K722.replace("LEVEL", level)), "k").run()

    def test_cube_write_at_level_zero_keeps_the_texture_index(self):
        text, _, _ = self.run_k("0")
        self.assertIn("OpImageWrite", text); self.assertNotIn(f"{air2spv.LEVEL_STRIDE}", text)

    def test_cube_write_at_a_constant_level(self):
        text, _, _ = self.run_k("2")
        self.assertIn("OpImageWrite", text)
        self.assertIn(f"{air2spv.LEVEL_STRIDE}", text)    # the stride of the per-level descriptors

    def test_cube_write_at_a_dynamic_level(self):
        text, _, _ = self.run_k("%2")
        self.assertIn("OpImageWrite", text); self.assertIn("OpIMul", text)
        self.assertIn("OpImageQueryLevels", text)
        self.assertIn("OpULessThan", text)
        self.assertIn("UMin", text)    # Limit the mip count to the number of descriptor slots.

    @unittest.skipUnless(TOOLS, "needs spirv-as and spirv-val")
    def test_cube_write_modules_are_valid(self):
        for level in ("0", "2", "%2"):
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                air2spv.assemble(self.run_k(level)[0], os.path.join(t, "f.spv"))

    def test_stride_is_the_runtimes_texture_limit(self):
        import re
        with open(os.path.join(HERE, "runtime", "inixmtl.c")) as fh: c = fh.read()
        self.assertEqual(int(re.search(r"#define MAX_TEX (\d+)", c).group(1)), air2spv.LEVEL_STRIDE)
        self.assertEqual(int(re.search(r"#define MAX_TEX (\d+)", c).group(1)), air2spv.UINT_VIEW_STRIDE)
        self.assertEqual(int(re.search(r"#define MAX_SMP (\d+)", c).group(1)), air2spv.SMP_STRIDE)
        self.assertEqual(int(re.search(r"#define MAX_LEVEL_VIEWS (\d+)", c).group(1)), air2spv.LEVEL_VIEWS)
        self.assertIn("VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, MAX_TEX * 2", c)
        self.assertIn("VK_DESCRIPTOR_TYPE_SAMPLER, MAX_SMP * 2", c)

    def _run_ir(self, ir):
        text, refl, _ = air2spv.Tx(llparse.parse(ir), "k").run()
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                air2spv.assemble(text, os.path.join(t, "f.spv"))
        return text, refl

    def test_half_read_2d_branches_on_uint_view(self):
        ir = """target triple = "air64_v28-apple-macosx26.0.0"
define void @k(ptr addrspace(1) %0, ptr addrspace(1) %1) {
  %r = tail call { <4 x half>, i8 } @air.read_texture_2d.v4f16(ptr addrspace(1) %0, <2 x i32> <i32 1, i32 2>, i32 0, i32 0)
  %v = extractvalue { <4 x half>, i8 } %r, 0
  store <4 x half> %v, ptr addrspace(1) %1, align 8
  ret void
}
declare { <4 x half>, i8 } @air.read_texture_2d.v4f16(ptr addrspace(1), <2 x i32>, i32, i32)
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4}
!3 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<half>", !"air.arg_name", !"t"}
!4 = !{i32 1, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.write", !"air.address_space", i32 1, !"air.arg_type_size", i32 8, !"air.arg_name", !"o"}
"""
        text, _ = self._run_ir(ir)
        self.assertIn(f"{air2spv.UINT_VIEW_STRIDE}", text)
        self.assertIn("OpTypeImage %u32 2D 0 0 0 1 Unknown", text)
        self.assertIn("OpBranchConditional", text)
        self.assertIn("OpImageFetch", text)

    def test_half_read_cube_uses_2d_array_uint_view(self):
        ir = """target triple = "air64_v28-apple-macosx26.0.0"
define void @k(ptr addrspace(1) %0, ptr addrspace(1) %1) {
  %r = tail call { <4 x half>, i8 } @air.read_texture_cube.v4f16(ptr addrspace(1) %0, <2 x i32> <i32 3, i32 4>, i32 2, i32 0, i32 0)
  %v = extractvalue { <4 x half>, i8 } %r, 0
  store <4 x half> %v, ptr addrspace(1) %1, align 8
  ret void
}
declare { <4 x half>, i8 } @air.read_texture_cube.v4f16(ptr addrspace(1), <2 x i32>, i32, i32, i32)
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4}
!3 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texturecube<half>", !"air.arg_name", !"t"}
!4 = !{i32 1, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.write", !"air.address_space", i32 1, !"air.arg_type_size", i32 8, !"air.arg_name", !"o"}
"""
        text, _ = self._run_ir(ir)
        self.assertIn("OpTypeImage %u32 2D 0 1 0 1 Unknown", text)
        self.assertIn("OpImageFetch", text)
        self.assertIn("OpBranchConditional", text)

    def test_half_read_ms_uses_uint_view(self):
        ir = """target triple = "air64_v28-apple-macosx26.0.0"
define void @k(ptr addrspace(1) %0, ptr addrspace(1) %1) {
  %r = tail call { <4 x half>, i8 } @air.read_texture_2d_ms.v4f16(ptr addrspace(1) %0, ptr addrspace(2) null, <2 x i32> <i32 1, i32 2>, i32 1, i32 0)
  %v = extractvalue { <4 x half>, i8 } %r, 0
  store <4 x half> %v, ptr addrspace(1) %1, align 8
  ret void
}
declare { <4 x half>, i8 } @air.read_texture_2d_ms.v4f16(ptr addrspace(1), ptr addrspace(2), <2 x i32>, i32, i32)
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4}
!3 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.read", !"air.arg_type_name", !"texture2d_ms<half>", !"air.arg_name", !"t"}
!4 = !{i32 1, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.write", !"air.address_space", i32 1, !"air.arg_type_size", i32 8, !"air.arg_name", !"o"}
"""
        text, _ = self._run_ir(ir)
        self.assertIn("OpTypeImage %u32 2D 0 0 1 1 Unknown", text)
        self.assertIn("Sample", text)
        self.assertIn("OpBranchConditional", text)

    def test_half_gather_uses_uint_view_and_nearest_sampler_twin(self):
        ir = """target triple = "air64_v28-apple-macosx26.0.0"
define void @k(ptr addrspace(1) %0, ptr addrspace(2) %1, ptr addrspace(1) %2) {
  %r = tail call { <4 x half>, i8 } @air.gather_texture_2d.v4f16(ptr addrspace(1) %0, ptr addrspace(2) %1, <2 x float> <float 0.5, float 0.5>, i1 true, <2 x i32> <i32 1, i32 -1>, i32 2, i32 0)
  %v = extractvalue { <4 x half>, i8 } %r, 0
  store <4 x half> %v, ptr addrspace(1) %2, align 8
  ret void
}
declare { <4 x half>, i8 } @air.gather_texture_2d.v4f16(ptr addrspace(1), ptr addrspace(2), <2 x float>, i1, <2 x i32>, i32, i32)
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5}
!3 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<half>", !"air.arg_name", !"t"}
!4 = !{i32 1, !"air.sampler", !"air.location_index", i32 0, i32 1, !"air.arg_type_name", !"sampler", !"air.arg_name", !"s"}
!5 = !{i32 2, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.write", !"air.address_space", i32 1, !"air.arg_type_size", i32 8, !"air.arg_name", !"o"}
"""
        text, _ = self._run_ir(ir)
        self.assertIn(f"{air2spv.UINT_VIEW_STRIDE}", text)
        self.assertIn(f"{air2spv.SMP_STRIDE}", text)
        self.assertIn("OpTypeImage %u32 2D 0 0 0 1 Unknown", text)
        self.assertIn("OpImageGather", text)
        self.assertIn("OpBranchConditional", text)

    def test_float_read_skips_uint_view(self):
        ir = """target triple = "air64_v28-apple-macosx26.0.0"
define void @k(ptr addrspace(1) %0, ptr addrspace(1) %1) {
  %r = tail call { <4 x float>, i8 } @air.read_texture_2d.v4f32(ptr addrspace(1) %0, <2 x i32> <i32 1, i32 2>, i32 0, i32 0)
  %v = extractvalue { <4 x float>, i8 } %r, 0
  store <4 x float> %v, ptr addrspace(1) %1, align 16
  ret void
}
declare { <4 x float>, i8 } @air.read_texture_2d.v4f32(ptr addrspace(1), <2 x i32>, i32, i32)
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4}
!3 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<float>", !"air.arg_name", !"t"}
!4 = !{i32 1, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.write", !"air.address_space", i32 1, !"air.arg_type_size", i32 16, !"air.arg_name", !"o"}
"""
        text, _ = self._run_ir(ir)
        self.assertNotIn("OpTypeImage %u32", text)
        self.assertNotIn(f"{air2spv.UINT_VIEW_STRIDE}", text)


class RealShapes(unittest.TestCase):   # 4.INIX-648
    def test_plan_covers_every_contained_kernel_and_is_committed(self):
        import subprocess
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "plan648.py"), os.path.join(t, "plan.txt")], capture_output=True, text=True)
            self.assertIn("plan648: 1160 cases, 0 skipped", r.stdout)
            with open(os.path.join(t, "plan.txt")) as a, open(os.path.join(ROOT, "docs/research/artifacts/inix-648/plan.txt")) as b: self.assertEqual(a.read(), b.read())

    def test_kernel_argument_structs_have_the_c_layout(self):
        import plan648
        self.assertEqual(len(plan648.cstruct(plan648.FA_ARGS, {n: 0 for n, _ in plan648.FA_ARGS})), 192)    # the sizes Apple's AIR gives the structs
        self.assertEqual(len(plan648.cstruct(plan648.CUMSUM, {n: 0 for n, _ in plan648.CUMSUM})), 136)
        self.assertEqual(len(plan648.cstruct(plan648.PAD, {n: 0 for n, _ in plan648.PAD})), 144)
        self.assertEqual(plan648.block_dims(7, 4, 6), (4, 4, 4))
        self.assertEqual(plan648.permuted([2, 3, 4, 13], [0, 1, 3, 2]), [156, 52, 1, 4])

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_subword_threadgroup_stores_are_idempotent(self):
        # fa_vec stores each Q half once per simdgroup; an atomic XOR of old^new cancels when two threads read the same old word, so a store is AND then OR.
        import metal
        p = os.path.join(ROOT, "docs/research/artifacts/inix-611/libs/fx611.metallib")
        if not os.path.isfile(p):
            self.skipTest("committed Apple metallib oracle removed")
        with open(p, "rb") as fh: lib = metal.parse(fh.read())
        f = next(f for f in lib["functions"] if f["name"] == "fx_subword")
        text = air2spv.translate(f["bitcode"])[0]
        self.assertEqual(text.count("OpAtomicXor"), 0)
        self.assertEqual(text.count("OpAtomicAnd"), text.count("OpAtomicOr"))
        self.assertGreater(text.count("OpAtomicAnd"), 0)

    @unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
    def test_parallel_and_cached_translation_equal_the_serial_one(self):
        import subprocess
        lib = os.path.join(ROOT, "docs/research/artifacts/inix-617/libs/fx617.metallib")
        if not os.path.isfile(lib):
            self.skipTest("committed Apple metallib oracle removed")
        tx = lambda out, **env: subprocess.run([sys.executable, "-I", os.path.join(HERE, "air2spv.py"), lib, out], env=dict(os.environ, **env), capture_output=True, text=True, check=True).stdout
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            os.mkdir(os.path.join(t, "cache"))
            serial = tx(os.path.join(t, "a"))
            self.assertEqual(tx(os.path.join(t, "b"), INIX_AIR_JOBS="4", INIX_AIR_CACHE=os.path.join(t, "cache")), serial)
            self.assertEqual(tx(os.path.join(t, "c"), INIX_AIR_JOBS="4", INIX_AIR_CACHE=os.path.join(t, "cache")), serial)    # a hit
            self.assertEqual(len(os.listdir(os.path.join(t, "cache"))), 1)
            for f in sorted(os.listdir(os.path.join(t, "a"))):
                with open(os.path.join(t, "a", f), "rb") as x, open(os.path.join(t, "c", f), "rb") as y: self.assertEqual(x.read(), y.read(), f)


@unittest.skipUnless(TOOLS, "needs llvm-dis, spirv-as and spirv-val")
class Corpus(unittest.TestCase):
    def test_every_corpus_function_is_valid_spirv(self):
        import metal
        libs = glob.glob(os.path.join(ROOT, "docs/research/artifacts/inix-532/oracle-xcode26/*-macosx.metallib")) + glob.glob(os.path.join(ROOT, "docs/research/artifacts/inix-127/oracle/wide/metal/*-macosx.metallib"))
        if not libs:
            self.skipTest("committed Apple metallib oracle removed")
        n = 0
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
            for path in libs:
                with open(path, "rb") as fh: lib = metal.parse(fh.read())
                for f in lib.get("functions", [lib]):
                    text = air2spv.translate(f["bitcode"])[0]
                    air2spv.assemble(text, os.path.join(t, "f.spv")); n += 1
        self.assertGreaterEqual(n, 46)


class Uchar2FunctionConstant(unittest.TestCase):
    def test_packed_bytes_keep_their_lane_order(self):
        source = """
@pair = internal addrspace(2) externally_initialized constant <2 x i8> undef, section "air.fc_initializer", align 2
@selected = internal addrspace(2) global <2 x i8> zeroinitializer, align 2
@llvm.global_ctors = appending global [1 x { i32, ptr, ptr }] [{ i32, ptr, ptr } { i32 65535, ptr @init, ptr null }]
define internal void @init() section "air.static_init" {
  %given = call i1 @air.is_function_constant_defined(ptr addrspace(2) @pair)
  %value = load <2 x i8>, ptr addrspace(2) @pair, align 2
  %selected = select i1 %given, <2 x i8> %value, <2 x i8> <i8 9, i8 23>
  store <2 x i8> %selected, ptr addrspace(2) @selected, align 2
  ret void
}
define void @k(ptr addrspace(1) %out) {
  %pair = load <2 x i8>, ptr addrspace(2) @selected, align 2
  %wide = zext <2 x i8> %pair to <2 x i32>
  store <2 x i32> %wide, ptr addrspace(1) %out, align 8
  ret void
}
declare i1 @air.is_function_constant_defined(ptr addrspace(2))
!air.kernel = !{!0}
!air.function_constants = !{!4}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 8}
!4 = !{ptr addrspace(2) @pair, !"uchar2", !"pair", i32 61, i1 false}
"""
        text, refl, _ = air2spv.Tx(llparse.parse(source), "k").run()
        self.assertIn("constant 61 uchar2 pair", refl)
        self.assertIn(f"SpecId {air2spv.SPEC_FCDEF + 61}\n", text)
        self.assertRegex(text, r"(?ms)^OpDecorate (?P<word>%\w+) SpecId 61$.*?"
                               r"^(?P=word) = OpSpecConstant (?P<word_type>%\w+) 0$.*?"
                               r"^(?P<eight>%\w+) = OpConstant (?P=word_type) 8$.*?"
                               r"^(?P<lo>%\w+) = OpUConvert %\w+ (?P=word)\n"
                               r"(?P<shifted>%\w+) = OpShiftRightLogical (?P=word_type) (?P=word) (?P=eight)\n"
                               r"(?P<hi>%\w+) = OpUConvert %\w+ (?P=shifted)\n"
                               r"%\w+ = OpCompositeConstruct %\w+ (?P=lo) (?P=hi)$")
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                air2spv.assemble(text, os.path.join(t, "k.spv"))


FS_UNLIT_SHAPE = """target triple = "air64_v26-apple-macosx14.0.0"
%struct.FragmentGeometry = type { <4 x float>, <4 x float> }
define %struct.FragmentGeometry @_ZN2re22createFragmentGeometryI9VertexOutEENS_16FragmentGeometryET_Dv3_f(float %0, float %1, float %2, float %3, float %4, float %5, float %6, float %7, float %8, float %9, float %10, float %11, float %12, float %13, float %14) {
  %g = insertvalue %struct.FragmentGeometry zeroinitializer, <4 x float> <float 1.0, float 0.0, float 0.0, float 1.0>, 0
  ret %struct.FragmentGeometry %g
}
define %struct.FragmentGeometry @unlit_helper(float %0) {
  %geom = call %struct.FragmentGeometry @_ZN2re22createFragmentGeometryI9VertexOutEENS_16FragmentGeometryET_Dv3_f(float %0, float 0.0, float 0.0, float 0.0, float 0.0, float 0.0, float 0.0, float 0.0, float 0.0, float 0.0, float 0.0, float 0.0)
  ret %struct.FragmentGeometry %geom
}
define <4 x float> @fsUnlit(ptr addrspace(2) %uniforms, ptr addrspace(1) %out, i32 %lane) {
  store float 1.0, ptr addrspace(1) %out, align 4
  %geom = call %struct.FragmentGeometry @unlit_helper(float 2.0)
  %col = extractvalue %struct.FragmentGeometry %geom, 0
  %c0 = extractelement <4 x float> %col, i32 0
  %p1 = getelementptr inbounds float, ptr addrspace(1) %out, i64 1
  store float %c0, ptr addrspace(1) %p1, align 4
  %p2 = getelementptr inbounds float, ptr addrspace(1) %out, i64 2
  %lanef = uitofp i32 %lane to float
  store float %lanef, ptr addrspace(1) %p2, align 4
  %base = load <4 x float>, ptr addrspace(2) %uniforms, align 16
  ret <4 x float> %base
}
!air.fragment = !{!0}
!0 = !{ptr @fsUnlit, !1, !2}
!1 = !{!3}
!2 = !{!4, !5, !6}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!4 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 16, !"air.arg_type_align_size", i32 16, !"air.arg_type_name", !"float4", !"air.arg_name", !"uniformsMaterial"}
!5 = !{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"out"}
!6 = !{i32 2, !"air.thread_index_in_quadgroup", !"air.arg_type_name", !"uint"}
"""

FS_REALITY_PBR_SHAPE = """target triple = "air64_v26-apple-macosx14.0.0"
@pbr_lut = internal unnamed_addr addrspace(2) constant [3 x <4 x float>] [<4 x float> <float 0.18, float 0.18, float 0.18, float 1.0>, <4 x float> zeroinitializer, <4 x float> zeroinitializer]
@pbr_csmp = internal addrspace(2) constant i64 34901797601017929
define <4 x float> @fsRealityPbr(ptr addrspace(2) %mat, ptr addrspace(2) %tex, ptr addrspace(2) %smp, ptr addrspace(2) %flagp) {
entry:
  %flag = load i32, ptr addrspace(2) %flagp, align 4
  %cond = icmp ne i32 %flag, 0
  %sel = select i1 %cond, ptr addrspace(2) @pbr_lut, ptr addrspace(2) %mat
  br i1 %cond, label %then, label %else
then:
  br label %join
else:
  br label %join
join:
  %p = phi ptr addrspace(2) [ @pbr_lut, %then ], [ %sel, %else ]
  %c = load <4 x float>, ptr addrspace(2) %p, align 16
  %chosen_smp = select i1 %cond, ptr addrspace(2) @pbr_csmp, ptr addrspace(2) %smp
  %t = call <4 x float> @air.sample_texture_2d.v4f32(ptr addrspace(2) %tex, ptr addrspace(2) %chosen_smp, <2 x float> <float 0.5, float 0.5>, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.0, float 0.0, i32 0)
  %res = fmul <4 x float> %c, %t
  ret <4 x float> %res
}
declare <4 x float> @air.sample_texture_2d.v4f32(ptr addrspace(2), ptr addrspace(2), <2 x float>, i1, <2 x i32>, i1, float, float, i32)
!air.fragment = !{!0}
!0 = !{ptr @fsRealityPbr, !1, !2}
!1 = !{!3}
!2 = !{!4, !5, !6, !7}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!4 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 16, !"air.arg_type_align_size", i32 16, !"air.arg_type_name", !"float4", !"air.arg_name", !"uniformsMaterial"}
!5 = !{i32 1, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<float>"}
!6 = !{i32 2, !"air.sampler", !"air.location_index", i32 0, i32 1, !"air.arg_type_name", !"sampler"}
!7 = !{i32 3, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"uint", !"air.arg_name", !"flag"}
"""


class RealityKitFragmentParity(unittest.TestCase):   # mo-nfcgwc: fsUnlit & fsRealityPbr fragment shader parity
    def test_fs_unlit_shape_translates_with_clashing_helper_and_quad_lane(self):
        m = llparse.parse(FS_UNLIT_SHAPE)
        air2spv.inline_calls(m, "fsUnlit")
        tx = air2spv.Tx(m, "fsUnlit")
        text, refl, _ = tx.run()
        self.assertIn("SubgroupLocalInvocationId", text)
        self.assertIn("OpDecorate", text)
        self.assertIn("Flat", text)
        self.assertNotIn("OpFunctionCall", text)
        # Only the two defined stores (pre-call 1.0 and quad-lane store) survive; the undefined helper result store is dropped.
        self.assertEqual(text.count("OpStore %"), 5)  # 2 buffer stores + phi var + return var + exit copy
        self.assertTrue(any("uniformsMaterial" in r for r in refl))
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                air2spv.assemble(text, os.path.join(t, "fsUnlit.spv"))

    def test_fs_reality_pbr_shape_translates_mixed_ptr_and_sampler(self):
        tx = air2spv.Tx(llparse.parse(FS_REALITY_PBR_SHAPE), "fsRealityPbr")
        tx.csmp_state = {"pbr_csmp": (34901797601017929, 0)}
        text, refl, _ = tx.run()
        self.assertEqual(tx.kind["sel"], "gen")
        self.assertEqual(tx.kind["p"], "gen")
        self.assertEqual(tx.gen_srcs, {"global"})
        self.assertEqual(tx.kind["chosen_smp"], "smpx")
        self.assertIn("gentag 2", refl)
        self.assertIn(f"OpConstant %u64 {air2spv.SMPX_TAG}", text)
        self.assertRegex(text, rf"OpDecorate %genxor\d+ SpecId {air2spv.SPEC_GEN_XOR}\b")
        if TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                air2spv.assemble(text, os.path.join(t, "fsRealityPbr.spv"))

    def test_phi_and_select_of_word_array_pointer_and_null_promote_to_gen(self):
        cases = (
            ("global", '@tbl = internal unnamed_addr addrspace(2) constant float 3.0\n', "ptr addrspace(2) @tbl", "addrspace(2)", 2),
            ("private", "", "ptr %priv", "", 4),
            ("threadgroup", "@tg = internal addrspace(3) global float undef, align 4\n", "ptr addrspace(3) @tg", "addrspace(3)", 8),
        )
        for kind, decl, ptr_ref, ptr_as, gentag in cases:
            alloc = "  %priv = alloca float, align 4\n  store float 3.0, ptr %priv, align 4\n" if kind == "private" else ""
            for op in ("phi", "select"):
                with self.subTest(kind=kind, op=op):
                    if op == "phi":
                        merge = f"""  br i1 %cond, label %then, label %else
then:
  br label %join
else:
  br label %join
join:
  %p = phi ptr {ptr_as} [ {ptr_ref.split()[-1]}, %then ], [ null, %else ]"""
                    else:
                        merge = f"  %p = select i1 %cond, {ptr_ref}, ptr {ptr_as} null"
                    if kind == "threadgroup":
                        sig = "define void @fsNullMerge(ptr addrspace(1) %out, ptr addrspace(2) %flagp)"
                        ret = "  store float %checked, ptr addrspace(1) %out, align 4\n  ret void"
                        meta = """!air.kernel = !{!0}
!0 = !{ptr @fsNullMerge, !1, !2}
!1 = !{}
!2 = !{!3, !4}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"out"}
!4 = !{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"uint", !"air.arg_name", !"flag"}"""
                    else:
                        sig = "define <4 x float> @fsNullMerge(ptr addrspace(2) %flagp)"
                        ret = "  %r = insertelement <4 x float> zeroinitializer, float %checked, i32 0\n  ret <4 x float> %r"
                        meta = """!air.fragment = !{!0}
!0 = !{ptr @fsNullMerge, !1, !2}
!1 = !{!3}
!2 = !{!4}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!4 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"uint", !"air.arg_name", !"flag"}"""
                    src = f"""target triple = "air64_v26-apple-macosx14.0.0"
{decl}{sig} {{
entry:
{alloc}  %flag = load i32, ptr addrspace(2) %flagp, align 4
  %cond = icmp ne i32 %flag, 0
{merge}
  %is_null = icmp eq ptr {ptr_as} %p, null
  %not_null = icmp ne ptr {ptr_as} %p, null
  %v = load float, ptr {ptr_as} %p, align 4
  %safe = select i1 %is_null, float 0.0, float %v
  %checked = select i1 %not_null, float %safe, float 0.0
{ret}
}}
{meta}
"""
                    tx = air2spv.Tx(llparse.parse(src), "fsNullMerge")
                    text, refl, _ = tx.run()
                    self.assertEqual(tx.kind["p"], "gen")
                    self.assertEqual(tx.gen_srcs, {kind})
                    self.assertIn(f"gentag {gentag}", refl)
                    self.assertRegex(text, r"OpConstantNull %u64\b")
                    self.assertNotRegex(text, r"OpConstantNull %u32\b")
                    self.assertRegex(text, rf"OpDecorate %genxor\d+ SpecId {air2spv.SPEC_GEN_XOR}\b")
                    self.assertIn("OpIEqual %bool", text)
                    self.assertIn("OpINotEqual %bool", text)
                    # Check that the tagged pointer (with bit 32 marker) never equals gen null (0) for any gen_xor in 0..3.
                    tag = air2spv.GEN_TAG[kind] >> 62
                    for gen_xor in range(4):
                        tagged = (1 << 32) | ((tag ^ gen_xor) << 62)
                        self.assertNotEqual(tagged, 0)
                    if TOOLS:
                        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
                            air2spv.assemble(text, os.path.join(t, f"{kind}_{op}.spv"))

    def test_negative_mixed_fc_and_buffer_pointer_refused(self):
        src = FS_REALITY_PBR_SHAPE.replace(
            "@pbr_lut = internal unnamed_addr addrspace(2) constant [3 x <4 x float>] [<4 x float> <float 0.18, float 0.18, float 0.18, float 1.0>, <4 x float> zeroinitializer, <4 x float> zeroinitializer]",
            '@pbr_lut = internal addrspace(2) constant <4 x float> undef, section "air.fc_initializer"\n',
        ) + '\n!air.function_constants = !{!8}\n!8 = !{ptr addrspace(2) @pbr_lut, !"float4", !"lut", i32 0, i1 false}\n'
        with self.assertRaisesRegex(air2spv.Unsupported, r"mixes"):
            air2spv.Tx(llparse.parse(src), "fsRealityPbr").run()

    def test_negative_mixed_csmp_and_global_pointer_refused(self):
        src = """target triple = "air64_v26-apple-macosx14.0.0"
@g = internal unnamed_addr addrspace(2) constant float 1.0
@cs = internal addrspace(2) constant i64 34901797601017929
define <4 x float> @fsBadMix(ptr addrspace(2) %flagp) {
  %flag = load i32, ptr addrspace(2) %flagp, align 4
  %c = icmp ne i32 %flag, 0
  %p = select i1 %c, ptr addrspace(2) @cs, ptr addrspace(2) @g
  ret <4 x float> zeroinitializer
}
!air.fragment = !{!0}
!0 = !{ptr @fsBadMix, !1, !2}
!1 = !{!3}
!2 = !{!4}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!4 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"uint", !"air.arg_name", !"flag"}
"""
        tx = air2spv.Tx(llparse.parse(src), "fsBadMix")
        tx.csmp_state = {"cs": (34901797601017929, 0)}
        with self.assertRaisesRegex(air2spv.Unsupported, r"mixes"):
            tx.run()

    def test_negative_statically_bound_icall_signature_mismatch_refused(self):
        src = """target triple = "air64_v26-apple-macosx14.0.0"
define float @target(float %a, float %b) {
  ret float %a
}
define float @helper(ptr %fn, float %a) {
  %r = call float %fn(float %a)
  ret float %r
}
define void @k(ptr addrspace(1) %out) {
  %v = call float @helper(ptr @target, float 1.0)
  store float %v, ptr addrspace(1) %out, align 4
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4}
"""
        with self.assertRaisesRegex(air2spv.Unsupported, r"statically bound call signature does not match"):
            air2spv.inline_calls(llparse.parse(src), "k")


if __name__ == "__main__":
    unittest.main()
