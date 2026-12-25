#!/usr/bin/env python3
"""10.INIX-717: the AIR library runtime717.c draws and dispatches: a vertex function (a half-screen triangle from vertex_id), a fragment function that
returns its [[barycentric_coord]], a fragment function with two colour outputs, a kernel that writes threadgroups_per_grid, a kernel that calls a linked [[visible]] function `lin`.
  python3 -I scripts/metal-linux/runtime717.py OUT.metallib     (--self-test: build it and check that air2spv.py translates every entry point)"""
import os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "appletools")); sys.path.insert(0, HERE)
import metal
T = 'target triple = "air64_v28-apple-macosx26.0.0"\n'
V = T + """define <{ <4 x float> }> @v(i32 %vid) {
  %a = icmp eq i32 %vid, 1
  %b = icmp eq i32 %vid, 2
  %x = select i1 %a, float 1.0, float -1.0
  %y = select i1 %b, float 1.0, float -1.0
  %p0 = insertelement <4 x float> <float 0.0, float 0.0, float 0.0, float 1.0>, float %x, i64 0
  %p1 = insertelement <4 x float> %p0, float %y, i64 1
  %r = insertvalue <{ <4 x float> }> undef, <4 x float> %p1, 0
  ret <{ <4 x float> }> %r
}
!air.vertex = !{!0}
!0 = !{ptr @v, !1, !3}
!1 = !{!2}
!2 = !{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"position"}
!3 = !{!4}
!4 = !{i32 0, !"air.vertex_id", !"air.arg_type_name", !"uint", !"air.arg_name", !"vid"}
"""
F = T + """define <4 x float> @f(<4 x float> %pos, <3 x float> %b) {
  %r = shufflevector <3 x float> %b, <3 x float> <float 1.0, float 1.0, float 1.0>, <4 x i32> <i32 0, i32 1, i32 2, i32 3>
  ret <4 x float> %r
}
!air.fragment = !{!0}
!0 = !{ptr @f, !1, !3}
!1 = !{!2}
!2 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!3 = !{!4, !5}
!4 = !{i32 0, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"float4"}
!5 = !{i32 1, !"air.barycentric_coord", !"air.center", !"air.perspective", !"air.arg_type_name", !"float3", !"air.arg_name", !"b"}
"""
# Cover the whole render area, including the last column and row of a partial workgroup.
V_RESOLVE = V.replace("@v(", "@v_resolve(").replace("ptr @v,", "ptr @v_resolve,").replace(
    "float 1.0, float -1.0", "float 3.0, float -1.0"
)
F_RESOLVE = T + """define <4 x float> @f_resolve(i32 %sample) {
  %stride = mul i32 %sample, 51
  %r = add i32 %stride, 26
  %g = lshr i32 %sample, 1
  %b = sub i32 255, %sample
  %is_two = icmp eq i32 %sample, 2
  %a = select i1 %is_two, i32 8, i32 7
  %v0 = insertelement <4 x i32> undef, i32 %r, i32 0
  %v1 = insertelement <4 x i32> %v0, i32 %g, i32 1
  %v2 = insertelement <4 x i32> %v1, i32 %b, i32 2
  %v3 = insertelement <4 x i32> %v2, i32 %a, i32 3
  %floats = uitofp <4 x i32> %v3 to <4 x float>
  %out = fdiv <4 x float> %floats, <float 255.0, float 255.0, float 255.0, float 255.0>
  ret <4 x float> %out
}
!air.fragment = !{!0}
!0 = !{ptr @f_resolve, !1, !2}
!1 = !{!3}
!2 = !{!4}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!4 = !{i32 0, !"air.sample_id", !"air.arg_type_name", !"uint"}
"""
# The first five columns use the clear and fragment colours from fx_msaa4_h.
# Column five has signed ties, a subnormal tie, and a sum that would overflow half.
# Column six has near-ties on both sides of a midpoint and four negative zeros in blue.
F_RESOLVE_HALF = T + """define <4 x float> @f_resolve_half(i32 %sample, <4 x float> %position) {
  %x = extractelement <4 x float> %position, i32 0
  %pixel = fptoui float %x to i32
  %column = urem i32 %pixel, 7
  %lane = and i32 %sample, 3
  %covered = icmp ult i32 %lane, %column
  %oracle = select i1 %covered, <4 x float> <float 0x3FC9980000000000, float 0x3FE3300000000000, float 0x3FECCC0000000000, float 0x3FD3300000000000>, <4 x float> <float 0x3FB9980000000000, float 0x3FD3340000000000, float 0x3FE6680000000000, float 0x3FF0000000000000>
  %high = icmp ult i32 %lane, 2
  %tie = select i1 %high, <4 x float> <float 0x3FF0040000000000, float 0xBFF0040000000000, float 0x3E70000000000000, float 0x40EFFC0000000000>, <4 x float> <float 0x3FF0000000000000, float 0xBFF0000000000000, float 0x0000000000000000, float 0x40EFFC0000000000>
  %edge = icmp eq i32 %column, 5
  %base = select i1 %edge, <4 x float> %tie, <4 x float> %oracle
  %lane0 = icmp eq i32 %lane, 0
  %lane1 = icmp eq i32 %lane, 1
  %lane2 = icmp eq i32 %lane, 2
  %tail = select i1 %lane2, <4 x float> <float 0xBE70000000000000, float 0x3E70000000000000, float 0.0, float 0x3E70000000000000>, <4 x float> zeroinitializer
  %later = select i1 %lane1, <4 x float> <float 0x3FF0040000000000, float 0x3FF0040000000000, float 0.0, float 0xBFF0040000000000>, <4 x float> %tail
  %near = select i1 %lane0, <4 x float> <float 1.0, float 1.0, float 0.0, float -1.0>, <4 x float> %later
  %negative_zero = bitcast i32 -2147483648 to float
  %near_with_zero = insertelement <4 x float> %near, float %negative_zero, i32 2
  %precision = icmp eq i32 %column, 6
  %out = select i1 %precision, <4 x float> %near_with_zero, <4 x float> %base
  ret <4 x float> %out
}
!air.fragment = !{!0}
!0 = !{ptr @f_resolve_half, !1, !2}
!1 = !{!3}
!2 = !{!4, !5}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!4 = !{i32 0, !"air.sample_id", !"air.arg_type_name", !"uint"}
!5 = !{i32 1, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"float4"}
"""
MRT = T + """define <{ <4 x float>, <4 x float> }> @mrt() {
  ret <{ <4 x float>, <4 x float> }> <{ <4 x float> <float 1.0, float 0.0, float 0.0, float 1.0>,
                                      <4 x float> <float 0.25, float 0.75, float 0.0, float 1.0> }>
}
!air.fragment = !{!0}
!0 = !{ptr @mrt, !1, !4}
!1 = !{!2, !3}
!2 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!3 = !{!"air.render_target", i32 1, i32 0, !"air.arg_type_name", !"float4"}
!4 = !{}
"""
K = T + """define void @k(ptr addrspace(1) %o, i32 %t, i32 %n) {
  %e = zext i32 %t to i64
  %p = getelementptr inbounds i32, ptr addrspace(1) %o, i64 %e
  store i32 %n, ptr addrspace(1) %p, align 4
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @k, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"o"}
!4 = !{i32 1, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"t"}
!5 = !{i32 2, !"air.threadgroups_per_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"n"}
"""
E = T + """define void @e(ptr addrspace(1) %o, i32 %t) {
  %r = tail call i32 @lin.MTL_VISIBLE_FN_REF(i32 %t)
  store i32 %r, ptr addrspace(1) %o, align 4
  ret void
}
declare i32 @lin.MTL_VISIBLE_FN_REF(i32) section "air.externally_defined"
!air.kernel = !{!0}
!air.visible_function_references = !{!6}
!0 = !{ptr @e, !1, !2}
!1 = !{}
!2 = !{!3, !4}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"o"}
!4 = !{i32 1, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"t"}
!6 = !{!"air.visible_function_reference", ptr @lin.MTL_VISIBLE_FN_REF, !"lin"}
"""
# mo-4zvmmv: three outputs for attachment 0 and one for attachment 1, each under a bool function constant, as in a function that clears attachments of any type
OPTIONS = T + "".join(f'@c{i} = internal addrspace(2) externally_initialized constant i8 undef, section "air.fc_initializer", align 1\n@on{i} = internal addrspace(2) global i8 0, align 1\n'
                      for i in range(4)) + """@llvm.global_ctors = appending global [1 x { i32, ptr, ptr }] [{ i32, ptr, ptr } { i32 65535, ptr @init, ptr null }]
declare i8 @air.normalize_function_constant_predicate.i8(i8)
define internal void @init() section "air.static_init" {
""" + "".join(f"""  %v{i} = load i8, ptr addrspace(2) @c{i}, align 1
  %n{i} = tail call i8 @air.normalize_function_constant_predicate.i8(i8 %v{i})
  store i8 %n{i}, ptr addrspace(2) @on{i}, align 1
""" for i in range(4)) + """  ret void
}
define <{ <4 x float>, <4 x i32>, <2 x float>, <4 x float> }> @options() {
  ret <{ <4 x float>, <4 x i32>, <2 x float>, <4 x float> }> <{ <4 x float> <float 1.0, float 0.0, float 0.0, float 1.0>, <4 x i32> <i32 10, i32 20, i32 30, i32 40>,
                                                              <2 x float> <float 0.0, float 1.0>, <4 x float> <float 0.0, float 0.0, float 1.0, float 1.0> }>
}
!air.fragment = !{!0}
!air.function_constants = !{!20, !21, !22, !23}
!0 = !{ptr @options, !1, !2}
!1 = !{!3, !4, !5, !6}
!2 = !{}
""" + "".join(f"""!{3 + i} = !{{!"air.function_constant", !{10 + i}, !"air.render_target", i32 {loc}, i32 0, !"air.arg_type_name", !"{ty}"}}
!{10 + i} = !{{ptr addrspace(2) @on{i}, !"bool", !"c{i}"}}
!{20 + i} = !{{ptr addrspace(2) @c{i}, !"bool", !"c{i}", i32 {i}, i1 false}}
""" for i, (loc, ty) in enumerate(((0, "float4"), (0, "uint4"), (0, "float2"), (1, "float4"))))
# mo-4zvmmv: ushort and ushort2 vertex outputs, as the vertex stage of RealityKit's unlit material has; the values have their high bits set
V_SHORT = V_RESOLVE.replace("v_resolve", "v_short").replace("<{ <4 x float> }>", "<{ <4 x float>, i16, <2 x i16> }>").replace(
    "  ret ", """  %first = icmp ult i32 %vid, 3
  %one = select i1 %first, i16 -23101, i16 0
  %two = select i1 %first, <2 x i16> <i16 -32767, i16 -2>, <2 x i16> zeroinitializer
  %r1 = insertvalue <{ <4 x float>, i16, <2 x i16> }> %r, i16 %one, 1
  %r2 = insertvalue <{ <4 x float>, i16, <2 x i16> }> %r1, <2 x i16> %two, 2
  ret """).replace("> }> %r\n}", "> }> %r2\n}").replace("!1 = !{!2}", "!1 = !{!2, !5, !6}") + """!5 = !{!"air.vertex_output", !"generated(3oneT)", !"air.arg_type_name", !"ushort", !"air.arg_name", !"one"}
!6 = !{!"air.vertex_output", !"generated(3twoDv2_T)", !"air.arg_type_name", !"ushort2", !"air.arg_name", !"two"}
"""
F_SHORT = T + """define <4 x float> @f_short(i16 %one, <2 x i16> %two) {
  %x = extractelement <2 x i16> %two, i64 0
  %y = extractelement <2 x i16> %two, i64 1
  %a = lshr i16 %one, 8
  %b = and i16 %one, 255
  %c = lshr i16 %x, 8
  %d = and i16 %y, 255
  %v0 = insertelement <4 x i16> undef, i16 %a, i32 0
  %v1 = insertelement <4 x i16> %v0, i16 %b, i32 1
  %v2 = insertelement <4 x i16> %v1, i16 %c, i32 2
  %v3 = insertelement <4 x i16> %v2, i16 %d, i32 3
  %floats = uitofp <4 x i16> %v3 to <4 x float>
  %out = fdiv <4 x float> %floats, <float 255.0, float 255.0, float 255.0, float 255.0>
  ret <4 x float> %out
}
!air.fragment = !{!0}
!0 = !{ptr @f_short, !1, !2}
!1 = !{!3}
!2 = !{!4, !5}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!4 = !{i32 0, !"air.fragment_input", !"generated(3oneT)", !"air.flat", !"air.arg_type_name", !"ushort", !"air.arg_name", !"one"}
!5 = !{i32 1, !"air.fragment_input", !"generated(3twoDv2_T)", !"air.flat", !"air.arg_type_name", !"ushort2", !"air.arg_name", !"two"}
"""
# mo-4zvmmv: programmable blending: half of what the attachment has at this pixel, plus 0.25 in one component
READ = lambda k: T + f"""define <4 x float> @f_read{k}(<4 x float> %c) {{
  %h = fmul <4 x float> %c, <float 0.5, float 0.5, float 0.5, float 0.5>
  %r = fadd <4 x float> %h, <float {"0.25" if k else "0.0"}, float 0.0, float {"0.0" if k else "0.25"}, float 0.0>
  ret <4 x float> %r
}}
!air.fragment = !{{!0}}
!0 = !{{ptr @f_read{k}, !1, !2}}
!1 = !{{!3}}
!2 = !{{!4}}
!3 = !{{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}}
!4 = !{{i32 0, !"air.render_target", i32 {k}, !"air.arg_type_name", !"float4", !"air.arg_name", !"c"}}
"""
fs = [dict(name=n, type=t, bitcode=metal.llvm("llvm-as", s.encode())) for n, t, s in (
    ("v", 0, V), ("f", 1, F), ("mrt", 1, MRT), ("k", 2, K), ("e", 2, E),
    ("v_resolve", 0, V_RESOLVE), ("f_resolve", 1, F_RESOLVE), ("f_resolve_half", 1, F_RESOLVE_HALF),
    ("options", 1, OPTIONS), ("v_short", 0, V_SHORT), ("f_short", 1, F_SHORT), ("f_read0", 1, READ(0)), ("f_read1", 1, READ(1)),
)]
lib = metal.pack_multi(fs)
if sys.argv[1] != "--self-test": open(sys.argv[1], "wb").write(lib); sys.exit(0)
import shutil
if not all(shutil.which(t) for t in ("spirv-as", "spirv-val")):
    print("runtime717 self-test: skipped (needs spirv-as and spirv-val)"); sys.exit(0)
import air2spv
with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
    lines = air2spv.translate_lib(lib, t)
stages = [l.split()[2] for l in lines if l.startswith("function ")]
assert stages == ["vertex", "fragment", "fragment", "kernel", "kernel", "vertex", "fragment", "fragment", "fragment", "vertex", "fragment", "fragment", "fragment"], lines
assert [" ".join(l.split()[2:]) for l in lines if l.startswith("  rtoption ")] == ["0 0 0", "0 1 0", "0 2 0"], lines
assert "  external lin" in lines, lines
assert "  barycentric" in lines, lines
print("runtime717 self-test: ok")
