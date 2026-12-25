#!/usr/bin/env python3
"""10.INIX-721: the AIR library runtime721.c dispatches: kernel `rd` (o[t] = in[t] + 5, `in` at buffer 1 is read only), kernel `wr` (o[t] = t, and u[0] = 1 through the
read-write buffer 2), kernel `ok` (o[t] = t, nothing else), kernel `gt` (keeps a pointer to a private array in memory: the translator tags it, `gentag`).
  python3 -I scripts/metal-linux/runtime721.py OUT.metallib     (--self-test: build it and check that air2spv.py translates the three, with bufwrite for `wr`)"""
import os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "appletools")); sys.path.insert(0, HERE)
import metal
T = 'target triple = "air64_v28-apple-macosx26.0.0"\n'
O = '!{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"o"}'
TID = '!{i32 3, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"t"}'
IN = '!{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"in"}'
U = '!{i32 2, !"air.buffer", !"air.location_index", i32 2, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"u"}'
def kernel(name, params, body, args):
    nodes = "".join(f"!{i + 3} = {a}\n" for i, a in enumerate(args))
    return (T + f"define void @{name}({params}) {{\n" + body + "  ret void\n}\n" + f"!air.kernel = !{{!0}}\n!0 = !{{ptr @{name}, !1, !2}}\n!1 = !{{}}\n!2 = !{{"
            + ", ".join(f"!{i + 3}" for i in range(len(args))) + "}\n" + nodes)
RD = kernel("rd", "ptr addrspace(1) %o, ptr addrspace(1) %in, i32 %t", """  %e = zext i32 %t to i64
  %p = getelementptr inbounds i32, ptr addrspace(1) %in, i64 %e
  %v = load i32, ptr addrspace(1) %p, align 4
  %s = add i32 %v, 5
  %q = getelementptr inbounds i32, ptr addrspace(1) %o, i64 %e
  store i32 %s, ptr addrspace(1) %q, align 4
""", [O, IN, TID.replace("i32 3", "i32 2")])
WR = kernel("wr", "ptr addrspace(1) %o, ptr addrspace(1) %u, i32 %t", """  store i32 1, ptr addrspace(1) %u, align 4
  %e = zext i32 %t to i64
  %q = getelementptr inbounds i32, ptr addrspace(1) %o, i64 %e
  store i32 %t, ptr addrspace(1) %q, align 4
""", [O, U.replace("i32 2, !\"air.buffer\", !\"air.location_index\", i32 2", "i32 1, !\"air.buffer\", !\"air.location_index\", i32 2"), TID.replace("i32 3", "i32 2")])
OK = kernel("ok", "ptr addrspace(1) %o, i32 %t", """  %e = zext i32 %t to i64
  %q = getelementptr inbounds i32, ptr addrspace(1) %o, i64 %e
  store i32 %t, ptr addrspace(1) %q, align 4
""", [O, TID.replace("i32 3", "i32 1")])
GT = kernel("gt", "ptr addrspace(1) %o, i32 %t", """  %a = alloca [4 x i32], align 4
  %s = alloca ptr, align 8
  store ptr %a, ptr %s, align 8
  %b = load ptr, ptr %s, align 8
  %e = zext i32 %t to i64
  %w = getelementptr inbounds [4 x i32], ptr %b, i64 0, i64 0
  store i32 %t, ptr %w, align 4
  %v = load i32, ptr %a, align 4
  %q = getelementptr inbounds i32, ptr addrspace(1) %o, i64 %e
  store i32 %v, ptr addrspace(1) %q, align 4
""", [O, TID.replace("i32 3", "i32 1")])
TG = (T + "@tgmem = internal addrspace(3) global [4 x i32] undef, align 4\n"
      + kernel("tg", "ptr addrspace(1) %o, ptr addrspace(1) %in, i32 %t", """  %e = zext i32 %t to i64
  %w = getelementptr inbounds [4 x i32], ptr addrspace(3) @tgmem, i64 0, i64 %e
  %a = add i32 %t, 10
  store i32 %a, ptr addrspace(3) %w, align 4
  %tp = addrspacecast ptr addrspace(3) @tgmem to ptr
  %ip = addrspacecast ptr addrspace(1) %in to ptr
  %m = and i32 %t, 1
  %c = icmp eq i32 %m, 0
  %p = select i1 %c, ptr %tp, ptr %ip
  %r = getelementptr inbounds i32, ptr %p, i64 %e
  %v = load i32, ptr %r, align 4
  %q = getelementptr inbounds i32, ptr addrspace(1) %o, i64 %e
  store i32 %v, ptr addrspace(1) %q, align 4
""", [O, IN, TID.replace("i32 3", "i32 2")]).removeprefix(T))
SRGB = kernel("srgb", "ptr addrspace(1) %o, ptr addrspace(1) %args", """  %t = load ptr addrspace(1), ptr addrspace(1) %args, align 8
  %r = call { <4 x float>, i8 } @air.read_texture_2d.v4f32(ptr addrspace(1) %t, ptr addrspace(2) null, <2 x i32> zeroinitializer, <2 x i32> zeroinitializer, i32 0, i32 0)
  %v = extractvalue { <4 x float>, i8 } %r, 0
  store <4 x float> %v, ptr addrspace(1) %o, align 16
  call void @air.write_texture_2d.v4f32(ptr addrspace(1) %t, <2 x i32> zeroinitializer, <4 x float> <float 0.25, float 0.5, float 0.75, float 0.25>, i32 0, i32 0)
""", [O.replace("i32 4", "i32 16"), '!{i32 1, !"air.indirect_buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.buffer_size", i32 8, !"air.struct_type_info", !5, !"air.arg_name", !"args"}']) + """
declare { <4 x float>, i8 } @air.read_texture_2d.v4f32(ptr addrspace(1), ptr addrspace(2), <2 x i32>, <2 x i32>, i32, i32)
declare void @air.write_texture_2d.v4f32(ptr addrspace(1), <2 x i32>, <4 x float>, i32, i32)
!5 = !{i32 0, i32 8, i32 0, !"texture2d<float, read_write>", !"t", !"air.indirect_argument", !6}
!6 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.arg_type_name", !"texture2d<float, read_write>", !"air.arg_name", !"t"}
"""
ARGBUF_KINDS = (("buffer", "float"), ("texture", "texture2d<float, sample>"), ("sampler", "sampler"))
def argbuf_kernel(name, ids):
    size = len(ids) * 8
    ir = kernel(name, "ptr addrspace(1) %args", "", [
        '!{i32 0, !"air.indirect_buffer", !"air.location_index", i32 16, i32 1, '
        f'!"air.buffer_size", i32 {size}, !"air.struct_type_info", !4, !"air.arg_name", !"args"}}',
    ])
    members, bindings = [], []
    for i, arg_id in enumerate(ids):
        kind, ty = ARGBUF_KINDS[i % len(ARGBUF_KINDS)]
        members.append(f'i32 {i * 8}, i32 8, i32 0, !"{ty}", !"m{i}", !"air.indirect_argument", !{i + 5}')
        bindings.append(f'!{i + 5} = !{{i32 {i}, !"air.{kind}", !"air.location_index", i32 {arg_id}, i32 1}}')
    return ir + "!4 = !{" + ", ".join(members) + "}\n" + "\n".join(bindings) + "\n"


fs = [dict(name=n, type=2, bitcode=metal.llvm("llvm-as", s.encode()))
      for n, s in (("rd", RD), ("wr", WR), ("ok", OK), ("gt", GT), ("tg", TG), ("srgb", SRGB),
                   ("argbuf43", argbuf_kernel("argbuf43", range(43))),
                   ("argbuf_sparse", argbuf_kernel("argbuf_sparse", (0, 4096))))]
lib = metal.pack_multi(fs)
if sys.argv[1] != "--self-test": open(sys.argv[1], "wb").write(lib); sys.exit(0)
import shutil
if not all(shutil.which(t) for t in ("llvm-as", "spirv-as", "spirv-val")):
    print("runtime721 self-test: skipped (needs llvm-as, spirv-as and spirv-val)"); sys.exit(0)
import air2spv
with tempfile.TemporaryDirectory() as t:
    lines = air2spv.translate_lib(lib, t)
fn = {}
for l in lines:
    if l.startswith("function "): cur = l.split()[1]; fn[cur] = []
    else: fn[cur].append(l.strip())
assert "bufwrite 2" in fn["wr"] and "bufwrite 0" in fn["wr"], fn["wr"]
assert "bufwrite 1" not in fn["rd"] and "bufwrite 0" in fn["rd"], fn["rd"]
assert "gentag 4" in fn["gt"] and "gentag 8" in fn["tg"] and not any(l.startswith("gentag") for l in fn["ok"] + fn["rd"]), fn   # tag 2 (private) for gt, tag 3 (threadgroup) for tg
assert "argid 1 0 0 texture" in fn["srgb"], fn["srgb"]
print("runtime721 self-test: ok")
