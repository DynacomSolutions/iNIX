"""Linux MSL front end for vertex, fragment, mesh, argument-buffer, function-constant and reduction shaders (4.INIX-532).

  python3 -I scripts/appletools/msl.py text <Source.metal> [platform]                      print the Apple-dialect AIR text (typed pointers) for the whole file
  python3 -I scripts/appletools/msl.py compile <Source.metal> <out.metallib> [platform] [--wine] [--driver NAME [--uuid HEX]]   write <out>.air and the library; no Apple tool (4.INIX-534), or with --wine Apple's metal-as and metallib

Apple's compiler (metal.exe) is never run. The source is parsed (mslparse.py) and every function is matched against the shapes below; the AIR text is what Xcode's front end and optimiser
leave for that shape (read from Xcode 26.0 and 27.0 output on the Mac, docs/research/artifacts/inix-532/oracle). A function that matches no shape raises Unsupported with the reason;
nothing is guessed. Since 4.INIX-534 the text is parsed (llir.py) and written as bitcode (bcw.py) with no Apple tool and no Wine; `--wine` keeps the 4.INIX-414 route (Apple's `metal-as` and `metallib`) for comparison.

  scalar kernel     `out[tid] = <expression of buf[tid], constant scalar references, + - * />` over float buffers
  reduction         the threadgroup tree reduction of corpus/compute.metal (`for (s = n / 2; s > 0; s >>= 1)` with two barriers)
  function constant a kernel combining a device buffer with `constant T name [[function_constant(N)]]` values (corpus/fconst.metal)
  argument buffer   a kernel using the buffer, constant and texture members of a `device Struct &` argument (corpus/argbuf.metal)
  vertex            `const float2 p[N] = {...}` indexed by vertex_id, returned as float4(p[vid], z, w) or as a struct with a `p[vid] * K + B` member; a float4 read from a constant buffer
  fragment          `return tex.sample(s, in.uv);`, or a `constant float4 &` returned
  mesh              the set_vertex / set_index / set_primitive_count function of corpus/mesh.metal, and `return float4(c)` fragments

platform: macosx, iphoneos (Xcode 26.0), macosx27, iphoneos27 (Xcode 27.0: air64_v29, AIR 2.9, Metal 4.1 on iOS), and appletvos, xros with the same two-digit suffixes.
"""
import os, re, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import mslparse, metal

Unsupported = metal.Unsupported
TAIL = ('"approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="{w}" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" '
        '"no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true"')
DATALAYOUT = ("e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-"
              "v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32")
LLT = {"float": "float", "int": "i32", "uint": "i32", "bool": "i8", "float2": "<2 x float>", "float4": "<4 x float>", "uint2": "<2 x i32>"}
SIZE = {"float": 4, "int": 4, "uint": 4, "bool": 1, "float2": 8, "float4": 16, "uint2": 8}
MANGLE = {"float": "f", "float2": "Dv2_f", "float3": "Dv3_f", "float4": "Dv4_f"}
ROLE_ATTR = {"thread_position_in_grid": "air.thread_position_in_grid", "thread_index_in_threadgroup": "air.thread_index_in_threadgroup",
             "threadgroup_position_in_grid": "air.threadgroup_position_in_grid", "threads_per_threadgroup": "air.threads_per_threadgroup", "vertex_id": "air.vertex_id"}
TEX_T, SAMP_T, MESH_T = "%struct._texture_2d_t", "%struct._sampler_t", "%struct._mesh_t"
GRID_T = "%struct._mesh_grid_properties_t"

def fl(x):
    v = float(str(x).rstrip("fFhH"))
    if struct.unpack("<f", struct.pack("<f", v))[0] != v or float("%.6e" % v) != v: raise Unsupported(f"float constant {x} is not printable as LLVM prints it")
    return "%.6e" % v


class Meta:
    """Numbered metadata. Uniqued nodes are shared by text; distinct ones never. The numbering does not reach the library: the bitcode writer renumbers."""
    def __init__(self): self.rows, self.seen = [], {}

    def node(self, text):
        if text not in self.seen: self.rows.append(text); self.seen[text] = len(self.rows) - 1
        return self.seen[text]

    def distinct(self, fmt):
        i = len(self.rows); self.rows.append("distinct " + fmt.replace("§", f"!{i}")); return i


def _norm_osver(osver):
    if osver is None: return None, None
    parts = [int(x) for x in str(osver).split(".") if x != ""]
    if not parts: return None, None
    while len(parts) < 3: parts.append(0)
    return parts[0], ".".join(str(x) for x in parts[:3])


class Ctx:
    def __init__(self, platform, src, osver=None):
        self.platform, self.src, self.pl = platform, src, dict(metal.PLATFORM[platform])
        ov_maj, ov_str = _norm_osver(osver)
        if ov_maj is not None:
            self.pl["osver"] = ov_maj
            self.pl["triple"] = re.sub(r"(apple-(?:macosx|ios|tvos|xros))\d+(?:\.\d+)*", rf"\g<1>{ov_str}", self.pl["triple"])
        self.v41, self.md = self.pl["lang"][1] >= 1, Meta()
        self.items, self.pending, self.deferred, self.entries = [], [], [], {}
        self.types, self.globals, self.fconsts, self.ctors, self.tcache, self.declared, self.fc_users = [], [], [], None, {}, set(), {}

    def tbaa(self, ty, struct=None):
        if ty in self.tcache: return self.tcache[ty]
        root = self.md.node('!{!"Simple C++ TBAA"}'); char = self.md.node(f'!{{!"omnipotent char", !{root}, i64 0}}')
        scalar = {"float2": "float", "float4": "float", "int": "int", "uint": "int"}.get(ty, ty)
        if scalar in ("float", "int", "bool") and (ty == scalar or self.v41): node = self.md.node(f'!{{!"{scalar}", !{char}, i64 0}}')
        else: node = char
        self.tcache[ty] = self.md.node(f"!{{!{node}, !{node}, i64 0}}"); return self.tcache[ty]

    def add_type(self, line):
        if line not in self.types: self.types.append(line)

    def func(self, text, flags, width):
        """A defined function; text contains `#FA` where the function attribute group goes and `#CA<flags>#` markers for call sites."""
        self.items.append(("define", text, flags, width))

    def decl(self, name, text, flags, call_flags, deferred=False):
        if name in self.declared: return
        self.declared.add(name)
        (self.deferred if deferred else self.pending).append(("declare", text, flags, call_flags))


def call_attr(flags): return "#CA(" + " ".join(sorted(flags.split())) + ")"


def decl_sample_texture(ctx):
    ctx.add_type(f"{TEX_T} = type opaque"); ctx.add_type(f"{SAMP_T} = type opaque")
    f = "argmemonly convergent mustprogress nofree nounwind readonly willreturn"
    ctx.decl("sample", f"declare {{ <4 x float>, i8 }} @air.sample_texture_2d.v4f32({TEX_T} addrspace(1)* nocapture readonly, {SAMP_T} addrspace(2)* nocapture readonly, <2 x float>, i1, <2 x i32>, i1, float, float, i32) local_unnamed_addr #FA", f, None)
    return "argmemonly convergent nounwind readonly willreturn"


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# parameters
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def classify(fn, usings):
    out = []
    for i, p in enumerate(fn["params"]):
        t = p["type"]; q = t["quals"]; at = {a[0]: a[1] for a in p["attrs"]}
        r = {"i": i, "name": p["name"], "base": t["base"], "targs": t["targs"], "quals": q, "attrs": at, "const": "const" in q}
        ptr, ref = "*" in q, "&" in q
        if "stage_in" in at: r["role"] = "stage_in"
        elif t["base"] == "texture2d": r["role"] = "texture"; r["loc"] = int(at["texture"][0])
        elif t["base"] == "sampler": r["role"] = "sampler"; r["loc"] = int(at["sampler"][0])
        elif any(a in at for a in ROLE_ATTR): r["role"] = [a for a in ROLE_ATTR if a in at][0]
        elif "buffer" in at and "device" in q: r["role"] = "dev_ptr" if ptr else "dev_ref" if ref else None; r["loc"] = int(at["buffer"][0])
        elif "buffer" in at and "constant" in q: r["role"] = "const_ptr" if ptr else "const_ref" if ref else None; r["loc"] = int(at["buffer"][0])
        elif "threadgroup" in at and "threadgroup" in q and ptr: r["role"] = "tg_ptr"; r["loc"] = int(at["threadgroup"][0])
        elif "payload" in at: r["role"] = "payload"
        elif not at and t["base"] == "mesh_grid_properties": r["role"] = "mesh_grid"
        elif not at and t["base"] in usings and usings[t["base"]]["base"] == "mesh": r["role"] = "mesh"
        else: r["role"] = None
        if r["role"] is None: raise Unsupported(f"parameter {p['name']}: no supported role (attributes {sorted(at)})")
        out.append(r)
    return out


def buffer_md(r):
    ty = r["base"]
    if ty not in SIZE: raise Unsupported(f"buffer element type {ty}")
    s, n, name = SIZE[ty], r["i"], r["name"]
    tail = f'!"air.arg_type_size", i32 {s}, !"air.arg_type_align_size", i32 {s}, !"air.arg_type_name", !"{ty}", !"air.arg_name", !"{name}"'
    if r["role"] == "dev_ptr": return f'!{{i32 {n}, !"air.buffer", !"air.location_index", i32 {r["loc"]}, i32 1, !"{"air.read" if r["const"] else "air.read_write"}", !"air.address_space", i32 1, {tail}}}'
    if r["role"] == "const_ref": return f'!{{i32 {n}, !"air.buffer", !"air.buffer_size", i32 {s}, !"air.location_index", i32 {r["loc"]}, i32 1, !"air.read", !"air.address_space", i32 2, {tail}}}'
    if r["role"] == "const_ptr": return f'!{{i32 {n}, !"air.buffer", !"air.location_index", i32 {r["loc"]}, i32 1, !"air.read", !"air.address_space", i32 2, {tail}}}'
    if r["role"] == "tg_ptr": return f'!{{i32 {n}, !"air.buffer", !"air.location_index", i32 {r["loc"]}, i32 1, !"air.read_write", !"air.address_space", i32 3, {tail}}}'
    raise Unsupported(f"buffer role {r['role']}")


def arg_md(r):
    if r["role"] in ROLE_ATTR: return f'!{{i32 {r["i"]}, !"{ROLE_ATTR[r["role"]]}", !"air.arg_type_name", !"{r["base"]}", !"air.arg_name", !"{r["name"]}"}}'
    return buffer_md(r)


def entry(ctx, kind, name, fty, outs, ins):
    empty = ctx.md.node("!{}")
    o = ctx.md.node("!{" + ", ".join(f"!{ctx.md.node(x)}" for x in outs) + "}") if outs else empty
    i = ctx.md.node("!{" + ", ".join(f"!{ctx.md.node(x)}" for x in ins) + "}") if ins else empty
    ctx.entries.setdefault(kind, []).append(ctx.md.node(f"!{{{fty} @{name}, !{o}, !{i}}}"))


class Scopes:
    """alias.scope / noalias per pointer argument: the scope is the argument, noalias the other pointer arguments."""
    def __init__(self, ctx, fname, idx):
        self.ctx = ctx; dom = ctx.md.distinct(f'!{{§, !"air-alias-scopes({fname})"}}')
        self.sc = {i: ctx.md.distinct(f'!{{§, !{dom}, !"air-alias-scope-arg({i})"}}') for i in idx}

    def tail(self, i, ty, align, tbaa=True):
        c = self.ctx; own = c.md.node(f"!{{!{self.sc[i]}}}"); others = [self.sc[j] for j in self.sc if j != i]
        s = f", align {align}" + (f", !tbaa !{c.tbaa(ty)}" if tbaa else "") + f", !alias.scope !{own}"
        return s + (", !noalias !" + str(c.md.node("!{" + ", ".join(f"!{x}" for x in others) + "}")) if others else "")


def param_ty(r):
    if r["role"] in ROLE_ATTR: return LLT[r["base"]]
    sp = {"dev_ptr": 1, "dev_ref": 1, "const_ptr": 2, "const_ref": 2, "tg_ptr": 3}[r["role"]]
    return f"{LLT[r['base']]} addrspace({sp})*"


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# patterns: MSL snippets; identifiers P_x bind to an AST, numbers N_x bind to a literal
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def pat(src):
    p = mslparse.P("kernel void f(){" + src + "}"); p.structs.update({"V": [], "P_V": []}); p.usings["P_M"] = {}
    for t in ("eat", ):
        pass
    p.eat("kernel"); p.eat("void"); p.eat("f"); p.eat("("); p.eat(")")
    return p.block()


def match(p, a, b):
    if isinstance(p, str) and p.startswith("P_"):
        if not isinstance(a, str): return False
        if p in b: return b[p] == ("id", a)
        b[p] = ("id", a); return True
    if isinstance(p, tuple) and len(p) == 2 and p[0] == "id" and p[1].startswith("P_"):
        if p[1] in b: return b[p[1]] == a
        b[p[1]] = a; return True
    if isinstance(p, tuple) and len(p) == 2 and p[0] in ("id", "num") and p[1].startswith("N_"):
        if isinstance(a, tuple) and len(a) == 3 and a[0] == "un" and a[1] == "-" and a[2][0] == "num": v = "-" + a[2][1]
        elif isinstance(a, tuple) and a[0] == "num": v = a[1]
        else: return False
        if p[1] in b: return b[p[1]] == v
        b[p[1]] = v; return True
    if isinstance(p, (tuple, list)):
        return isinstance(a, (tuple, list)) and len(p) == len(a) and all(match(x, y, b) for x, y in zip(p, a))
    if isinstance(p, dict):
        return isinstance(a, dict) and p.keys() == a.keys() and all(match(p[k], a[k], b) for k in p)
    return p == a


def name(b, k): return b[k] if isinstance(b[k], str) else b[k][1]


def num(b, k): return float(b[k].rstrip("fFuU"))


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# scalar kernel
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def lower_scalar_kernel(ctx, fn, ps):
    body = fn["body"]
    if len(body) != 1 or body[0][0] != "assign" or body[0][1] != "=": raise Unsupported("a scalar kernel body is one assignment `out[tid] = expr;`")
    tids = [r for r in ps if r["role"] == "thread_position_in_grid"]
    if len(tids) != 1 or ps[-1] is not tids[0] or tids[0]["base"] != "uint": raise Unsupported("expected one uint thread_position_in_grid parameter, last")
    tid = tids[0]["name"]; bufs = {r["name"]: r for r in ps if r["role"] in ("dev_ptr", "const_ref")}
    if len(bufs) + 1 != len(ps) or {r["base"] for r in bufs.values()} != {"float"}: raise Unsupported("only float device pointers and constant references besides the thread index")
    lhs, rhs = body[0][2], body[0][3]
    if lhs[0] != "idx" or lhs[1][0] != "id" or lhs[1][1] not in bufs or lhs[2] != ("id", tid) or bufs[lhs[1][1]]["role"] != "dev_ptr" or bufs[lhs[1][1]]["const"]:
        raise Unsupported("the result must be stored to a non-const device buffer at the thread index")
    n = len(ps) - 1; sc = Scopes(ctx, fn["name"], range(n))
    L, st = [], {"v": n + 2, "z": None, "loaded": set(), "dev_read": False}

    def new(): st["v"] += 1; return f"%{st['v'] - 1}"

    def zx():
        if st["z"] is None: st["z"] = new(); L.append(f"  {st['z']} = zext i32 %{n} to i64")
        return st["z"]

    def ev(e):
        if e[0] == "idx" and e[1][0] == "id" and e[1][1] in bufs and e[2] == ("id", tid):
            r = bufs[e[1][1]]; z = zx(); g = new(); v = new(); st["loaded"].add(r["i"]); st["dev_read"] = True
            L.append(f"  {g} = getelementptr inbounds float, float addrspace(1)* %{r['i']}, i64 {z}")
            L.append(f"  {v} = load float, float addrspace(1)* {g}{sc.tail(r['i'], 'float', 4)}"); return v, "load"
        if e[0] == "id" and e[1] in bufs and bufs[e[1]]["role"] == "const_ref":
            r = bufs[e[1]]; v = new(); L.append(f"  {v} = load float, float addrspace(2)* %{r['i']}{sc.tail(r['i'], 'float', 4)}"); return v, "load"
        if e[0] == "bin" and e[1] in "+-*/":
            (a, ca), (b, cb) = ev(e[2]), ev(e[3])
            if ca == cb == "op": raise Unsupported("two computed operands: operand order is not known")
            if e[1] in "+*" and (ca == cb == "load" or (ca == "load" and cb == "op")): a, b = b, a   # instcombine puts the more complex operand first, and the later load before the earlier one
            v = new(); L.append(f"  {v} = {dict(zip('+-*/', ('fadd', 'fsub', 'fmul', 'fdiv')))[e[1]]} fast float {a}, {b}"); return v, "op"
        raise Unsupported(f"expression form {e[0]}")
    val, _ = ev(rhs)
    r = bufs[lhs[1][1]]; z = zx(); g = new()
    L.append(f"  {g} = getelementptr inbounds float, float addrspace(1)* %{r['i']}, i64 {z}")
    L.append(f"  store float {val}, float addrspace(1)* {g}{sc.tail(r['i'], 'float', 4)}"); L.append("  ret void")
    params = []
    for r in ps:
        if r["role"] == "thread_position_in_grid": params.append(f"i32 noundef %{r['i']}")
        elif r["role"] == "const_ref": params.append(f'float addrspace(2)* nocapture noundef readonly align 4 dereferenceable(4) "air-buffer-no-alias" %{r["i"]}')
        else:
            acc = "readonly" if r["const"] else ("" if r["i"] in st["loaded"] else "writeonly")
            params.append(f'float addrspace(1)* nocapture noundef {acc + " " if acc else ""}"air-buffer-no-alias" %{r["i"]}')
    flags = "argmemonly mustprogress nofree norecurse nosync nounwind willreturn" + ("" if st["dev_read"] else " writeonly")
    ctx.func(f"{cmt(flags)}\ndefine void @{fn['name']}({', '.join(params)}) local_unnamed_addr #FA {{\n" + "\n".join(L) + "\n}\n", flags, 0)
    entry(ctx, "air.kernel", fn["name"], "void (" + ", ".join(param_ty(r) for r in ps) + ")*", None, [arg_md(r) for r in ps])


def cmt(flags): return "; Function Attrs: " + " ".join(sorted(flags.split()))


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# reduction
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
REDUCE = pat("P_scr[P_tid] = P_in[P_gid * P_n + P_tid]; threadgroup_barrier(mem_flags::mem_threadgroup);"
             "for (uint P_s = P_n / N_two; P_s > N_zero; P_s >>= N_one) { if (P_tid < P_s) P_scr[P_tid] += P_scr[P_tid + P_s]; threadgroup_barrier(mem_flags::mem_threadgroup); }"
             "if (P_tid == N_zero) P_out[P_gid] = P_scr[N_zero];")


def barrier_decl(ctx):
    if ctx.v41: ctx.decl("barrier", "declare void @air.wg.barrier(i32, i32, i32) local_unnamed_addr #FA", "convergent mustprogress nounwind willreturn", "convergent nounwind willreturn")
    else: ctx.decl("barrier", "declare void @air.wg.barrier(i32, i32) local_unnamed_addr #FA", "convergent mustprogress nounwind willreturn", "convergent nounwind willreturn")
    return "tail call void @air.wg.barrier(" + ("i32 2, i32 5, i32 1" if ctx.v41 else "i32 2, i32 1") + ") " + call_attr("convergent nounwind willreturn")


def lower_reduce(ctx, fn, ps):
    b = {}
    if not match(REDUCE, fn["body"], b) or b["N_two"] != "2" or b["N_zero"] != "0" or b["N_one"] != "1": raise Unsupported("not the tree-reduction shape")
    by = {r["name"]: r for r in ps}; g = lambda k: by[name(b, k)]
    scr, inn, out, tid, gid, n = g("P_scr"), g("P_in"), g("P_out"), g("P_tid"), g("P_gid"), g("P_n")
    if (inn["role"], out["role"], scr["role"], tid["role"], gid["role"], n["role"]) != ("dev_ptr", "dev_ptr", "tg_ptr", "thread_index_in_threadgroup", "threadgroup_position_in_grid", "threads_per_threadgroup") \
            or not inn["const"] or out["const"] or {r["base"] for r in (inn, out, scr)} != {"float"} or len(ps) != 6: raise Unsupported("reduction parameter roles differ from the oracle")
    sc = Scopes(ctx, fn["name"], [inn["i"], out["i"], scr["i"]]); bar = barrier_decl(ctx)
    I, O, S, T, G, N = inn["i"], out["i"], scr["i"], tid["i"], gid["i"], n["i"]
    tg = lambda i: sc.tail(i, "float", 4)
    L = [f"  %7 = mul i32 %{N}, %{G}", f"  %8 = add i32 %7, %{T}", "  %9 = zext i32 %8 to i64", f"  %10 = getelementptr inbounds float, float addrspace(1)* %{I}, i64 %9",
         f"  %11 = load float, float addrspace(1)* %10{tg(I)}", f"  %12 = zext i32 %{T} to i64", f"  %13 = getelementptr inbounds float, float addrspace(3)* %{S}, i64 %12",
         f"  store float %11, float addrspace(3)* %13{tg(S)}", f"  {bar}", f"  %14 = icmp ult i32 %{N}, 2", "  br i1 %14, label %15, label %17", "",
         "15:                                               ; preds = %28, %6", f"  %16 = icmp eq i32 %{T}, 0", "  br i1 %16, label %30, label %34", "",
         "17:                                               ; preds = %28, %6", f"  %18 = phi i32 [ %19, %28 ], [ %{N}, %6 ]", "  %19 = lshr i32 %18, 1", f"  %20 = icmp ugt i32 %19, %{T}",
         "  br i1 %20, label %21, label %28", "", "21:                                               ; preds = %17", f"  %22 = add i32 %19, %{T}", "  %23 = zext i32 %22 to i64",
         f"  %24 = getelementptr inbounds float, float addrspace(3)* %{S}, i64 %23", f"  %25 = load float, float addrspace(3)* %24{tg(S)}", f"  %26 = load float, float addrspace(3)* %13{tg(S)}",
         "  %27 = fadd fast float %26, %25", f"  store float %27, float addrspace(3)* %13{tg(S)}", "  br label %28", "",
         "28:                                               ; preds = %21, %17", f"  {bar}", "  %29 = icmp ult i32 %18, 4", "  br i1 %29, label %15, label %17, !llvm.loop #LOOP", "",
         "30:                                               ; preds = %15", f"  %31 = zext i32 %{G} to i64", f"  %32 = getelementptr inbounds float, float addrspace(1)* %{O}, i64 %31",
         f"  %33 = load float, float addrspace(3)* %{S}{tg(S)}", f"  store float %33, float addrspace(1)* %32{sc.tail(O, 'float', 4)}", "  br label %34", "",
         "34:                                               ; preds = %30, %15", "  ret void"]
    # the first line of the entry block is numbered after the six parameters and the block itself
    loop = ctx.md.node('!{!"llvm.loop.mustprogress"}'); lp = ctx.md.distinct(f"!{{§, !{loop}}}")
    params = [f'float addrspace(1)* nocapture noundef readonly "air-buffer-no-alias" %{I}', f'float addrspace(1)* nocapture noundef writeonly "air-buffer-no-alias" %{O}',
              f'float addrspace(3)* nocapture noundef "air-buffer-no-alias" %{S}', f"i32 noundef %{T}", f"i32 noundef %{G}", f"i32 noundef %{N}"]
    params = [params[[I, O, S, T, G, N].index(i)] for i in range(6)]
    flags = "convergent mustprogress nounwind"
    ctx.func(f"{cmt(flags)}\ndefine void @{fn['name']}({', '.join(params)}) local_unnamed_addr #FA {{\n" + "\n".join(L).replace("#LOOP", f"!{lp}") + "\n}\n", flags, 0)
    entry(ctx, "air.kernel", fn["name"], "void (" + ", ".join(param_ty(r) for r in ps) + ")*", None, [arg_md(r) for r in ps])


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# function constants
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
FCONST = pat("float P_v = P_io[P_i] * P_gain; if (P_flag) P_v += N_one; P_io[P_i] = P_v;")


def lower_fconst(ctx, fn, ps, consts):
    b = {}
    if not match(FCONST, fn["body"], b) or float(b["N_one"].rstrip("f")) != 1.0: raise Unsupported("not the function-constant shape")
    by = {r["name"]: r for r in ps}; io, i = by[name(b, "P_io")], by[name(b, "P_i")]
    if len(ps) != 2 or io["role"] != "dev_ptr" or io["const"] or io["base"] != "float" or i["role"] != "thread_position_in_grid": raise Unsupported("function-constant kernel parameters differ from the oracle")
    cs = {c["name"]: c for c in consts}; gain, flag = cs[name(b, "P_gain")], cs[name(b, "P_flag")]
    if (gain["type"]["base"], flag["type"]["base"]) != ("float", "bool"): raise Unsupported("function constants must be float and bool")
    idx = lambda c: int(dict(c["attrs"])["function_constant"][0])
    base = os.path.basename(ctx.src); sc = Scopes(ctx, fn["name"], [io["i"]])
    def mangled(c): return f"_ZL{len(c['name'])}{c['name']}"
    def init(c): return f"_Z{len(c['name'])}{c['name']}.MTL_FC_INIT_{idx(c)}_{'b' if c['type']['base'] == 'bool' else 'f'}"
    order = sorted(consts, key=idx)
    for c in order:
        t = "i8" if c["type"]["base"] == "bool" else "float"; a = 1 if t == "i8" else 4
        ctx.globals.append(f"@{mangled(c)} = internal unnamed_addr addrspace(2) global {t} undef, align {a}")
        ctx.globals.append(f'@{init(c)} = linkonce_odr hidden local_unnamed_addr addrspace(2) externally_initialized constant {t} undef, section "air.fc_initializer", align {a}')
    ctor = f"_GLOBAL__sub_I_{base}"
    ctx.globals.append(f"@llvm.global_ctors = appending global [1 x {{ i32, void ()*, i8* }}] [{{ i32, void ()*, i8* }} {{ i32 65535, void ()* @{ctor}, i8* null }}]")
    fcm = []
    for c in order:
        t = "i8" if c["type"]["base"] == "bool" else "float"
        fcm.append(f'!{{{t} addrspace(2)* @{init(c)}, !"{c["type"]["base"]}", !"{c["name"]}", i32 {idx(c)}}}')
    ctx.fconsts = [ctx.md.node(x) for x in fcm]
    ctx.fc_users[fn["name"]] = [(c["name"], c["type"]["base"], idx(c)) for c in order]
    rng = ctx.md.node("!{i8 0, i8 2}")
    tb, tf = ctx.tbaa("bool"), ctx.tbaa("float")
    L = [f"  %3 = zext i32 %{i['i']} to i64", f"  %4 = getelementptr inbounds float, float addrspace(1)* %{io['i']}, i64 %3", f"  %5 = load float, float addrspace(1)* %4{sc.tail(io['i'], 'float', 4)}",
         f"  %6 = load float, float addrspace(2)* @{mangled(gain)}, align 4, !tbaa !{tf}", "  %7 = fmul fast float %6, %5", f"  %8 = load i8, i8 addrspace(2)* @{mangled(flag)}, align 1, !tbaa !{tb}, !range !{rng}",
         "  %9 = icmp eq i8 %8, 0", "  %10 = fadd fast float %7, 1.000000e+00", "  %11 = select i1 %9, float %7, float %10", f"  store float %11, float addrspace(1)* %4{sc.tail(io['i'], 'float', 4)}", "  ret void"]
    flags = "mustprogress nofree norecurse nosync nounwind willreturn"
    ctx.func(f'{cmt(flags)}\ndefine void @{fn["name"]}(float addrspace(1)* nocapture noundef "air-buffer-no-alias" %0, i32 noundef %1) local_unnamed_addr #FA {{\n' + "\n".join(L) + "\n}\n", flags, 0)
    flags2 = flags + " writeonly"
    init_l = []
    for k, c in enumerate(order, 1):
        t = "i8" if c["type"]["base"] == "bool" else "float"; a = 1 if t == "i8" else 4; tag = tb if t == "i8" else tf
        extra = f", !range !{rng}" if t == "i8" else ""
        init_l += [f"  %{k} = load {t}, {t} addrspace(2)* @{init(c)}, align {a}, !tbaa !{tag}{extra}", f"  store {t} %{k}, {t} addrspace(2)* @{mangled(c)}, align {a}, !tbaa !{tag}"]
    # the oracle numbers the loaded values 1 and 2 and prints each load before its store
    init_l = []
    for k, c in enumerate(order, 1):
        t = "i8" if c["type"]["base"] == "bool" else "float"; a = 1 if t == "i8" else 4; tag = tb if t == "i8" else tf
        init_l += [f"  %{k} = load {t}, {t} addrspace(2)* @{init(c)}, align {a}, !tbaa !{tag}" + (f", !range !{rng}" if t == "i8" else ""),
                   f"  store {t} %{k}, {t} addrspace(2)* @{mangled(c)}, align {a}, !tbaa !{tag}"]
    ctx.func(f'{cmt(flags2)}\ndefine internal void @{ctor}() #FA section "air.static_init" {{\n' + "\n".join(init_l) + "\n  ret void\n}\n", flags2, 0)
    entry(ctx, "air.kernel", fn["name"], "void (float addrspace(1)*, i32)*", None, [arg_md(io), arg_md(i)])


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# argument buffer
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
ARGBUF = pat("P_a.P_data[P_i] = P_a.P_tex.read(P_gid).x * P_a.P_scale;")


def lower_argbuf(ctx, fn, ps, structs):
    b = {}
    if not match(ARGBUF, fn["body"], b): raise Unsupported("not the argument-buffer shape")
    by = {r["name"]: r for r in ps}; a = by[name(b, "P_a")]; gid, ti = by[name(b, "P_gid")], by[name(b, "P_i")]
    if len(ps) != 3 or a["role"] != "dev_ref" or a["base"] not in structs or gid["role"] != "thread_position_in_grid" or gid["base"] != "uint2" or ti["role"] != "thread_index_in_threadgroup":
        raise Unsupported("argument-buffer kernel parameters differ from the oracle")
    sn = a["base"]; fields = structs[sn]; fidx = {f["name"]: k for k, f in enumerate(fields)}
    for k in ("P_data", "P_tex", "P_scale"):
        if name(b, k) not in fidx: raise Unsupported("unknown struct member")
    kinds = []
    for f in fields:
        t, q = f["type"], f["type"]["quals"]; fid = int(dict(f["attrs"])["id"][0])
        if t["base"] == "float" and "device" in q and "*" in q: kinds.append(("data", fid, f))
        elif t["base"] == "float" and "constant" in q and "&" in q: kinds.append(("scale", fid, f))
        elif t["base"] == "texture2d" and t["targs"] == ["float", "access::read"]: kinds.append(("tex", fid, f))
        else: raise Unsupported(f"struct member {f['name']}: only device float *, constant float & and texture2d<float, access::read>")
    if [k[0] for k in kinds].count("data") != 1 or [k[0] for k in kinds].count("scale") != 1 or [k[0] for k in kinds].count("tex") != 1: raise Unsupported("expected one data, scale and tex member")
    kind_of = {k[2]["name"]: k[0] for k in kinds}
    if (kind_of[name(b, "P_data")], kind_of[name(b, "P_tex")], kind_of[name(b, "P_scale")]) != ("data", "tex", "scale"): raise Unsupported("member roles differ from the oracle")
    ctx.add_type(f"%struct.{sn} = type {{ " + ", ".join({"data": "float addrspace(1)*", "scale": "float addrspace(2)*", "tex": '%"struct.metal::texture2d"'}[k[0]] for k in kinds) + " }")
    ctx.add_type('%"struct.metal::texture2d" = type { %struct._texture_2d_t addrspace(1)* }'); ctx.add_type(f"{TEX_T} = type opaque"); ctx.add_type(f"{SAMP_T} = type opaque")
    size = 8 * len(kinds)
    sc = Scopes(ctx, fn["name"], [0]); own = ctx.md.node(f"!{{{sc.sc[0]and ''}!{sc.sc[0]}}}")
    root = ctx.md.node('!{!"Simple C++ TBAA"}'); char = ctx.md.node(f'!{{!"omnipotent char", !{root}, i64 0}}'); anyp = ctx.md.node(f'!{{!"any pointer", !{char}, i64 0}}')
    texn = ctx.md.node(f'!{{!"_ZTSN5metal9texture2dIfLNS_6accessE1ELNS_16memory_coherenceE0EvEE", !{ctx.md.node(f"!{{!\"__metal_texture_2d_t\", !{char}, i64 0}}")}, i64 0}}')
    texbase = ctx.md.rows[texn].split(",")[0]
    members = ", ".join(f"!{anyp}, i64 {8 * k}" if kinds[k][0] != "tex" else f"!{texn}, i64 {8 * k}" for k in range(len(kinds)))
    snode = ctx.md.node(f'!{{!"_ZTS{len(sn)}{sn}", {members}}}')
    tag_tex = ctx.md.node(f"!{{!{texn}, !{ctx.md.seen[ctx.md.rows[texn - 1]]}, i64 0}}")
    tag = lambda k: ctx.md.node(f"!{{!{snode}, !{anyp}, i64 {8 * k}}}")
    ftag = ctx.tbaa("float")
    pos = {k[0]: j for j, k in enumerate(kinds)}
    S = f"%struct.{sn}"
    L = [f"  %4 = getelementptr inbounds {S}, {S} addrspace(1)* %0, i64 0, i32 {pos['tex']}, i32 0",
         f"  %5 = load {TEX_T} addrspace(1)*, {TEX_T} addrspace(1)* addrspace(1)* %4, align 8, !tbaa !{tag_tex}, !alias.scope !{own}",
         f"  %6 = tail call {SAMP_T} addrspace(2)* @air.get_read_sampler() {call_attr('inaccessiblememonly nounwind readonly willreturn')}",
         f"  %7 = tail call {{ <4 x float>, i8 }} @air.read_texture_2d.v4f32({TEX_T} addrspace(1)* nocapture readonly %5, {SAMP_T} addrspace(2)* %6, <2 x i32> %1, <2 x i32> zeroinitializer, i32 0, i32 1) {call_attr('argmemonly nounwind readonly willreturn')}",
         "  %8 = extractvalue { <4 x float>, i8 } %7, 0", "  %9 = extractelement <4 x float> %8, i64 0",
         f"  %10 = getelementptr inbounds {S}, {S} addrspace(1)* %0, i64 0, i32 {pos['scale']}",
         f"  %11 = load float addrspace(2)*, float addrspace(2)* addrspace(1)* %10, align 8, !tbaa !{tag(pos['scale'])}, !alias.scope !{own}",
         f"  %12 = load float, float addrspace(2)* %11, align 4, !tbaa !{ftag}", "  %13 = fmul fast float %9, %12",
         f"  %14 = getelementptr inbounds {S}, {S} addrspace(1)* %0, i64 0, i32 {pos['data']}",
         f"  %15 = load float addrspace(1)*, float addrspace(1)* addrspace(1)* %14, align 8, !tbaa !{tag(pos['data'])}, !alias.scope !{own}",
         f"  %16 = zext i32 %{ti['i']} to i64", "  %17 = getelementptr inbounds float, float addrspace(1)* %15, i64 %16", f"  store float %13, float addrspace(1)* %17, align 4, !tbaa !{ftag}", "  ret void"]
    f_get = "inaccessiblememonly mustprogress nofree nounwind readonly willreturn"
    ctx.decl("get_sampler", f"declare {SAMP_T} addrspace(2)* @air.get_read_sampler() local_unnamed_addr #FA", f_get, "inaccessiblememonly nounwind readonly willreturn")
    f_rd = "argmemonly mustprogress nofree nounwind readonly willreturn"
    flags = "mustprogress nofree nounwind willreturn"
    ctx.func(f'{cmt(flags)}\ndefine void @{fn["name"]}({S} addrspace(1)* nocapture noundef readonly align 8 dereferenceable({size}) "air-buffer-no-alias" %0, <2 x i32> noundef %1, i32 noundef %2) local_unnamed_addr #FA {{\n' + "\n".join(L) + "\n}\n", flags, 128)
    ctx.decl("read_texture", f"declare {{ <4 x float>, i8 }} @air.read_texture_2d.v4f32({TEX_T} addrspace(1)* nocapture readonly, {SAMP_T} addrspace(2)*, <2 x i32>, <2 x i32>, i32, i32) local_unnamed_addr #FA", f_rd, "argmemonly nounwind readonly willreturn")
    # argument metadata
    texfmt = "texture2d<float, read>"
    sub = []
    for j, (k, fid, f) in enumerate(kinds):
        nme = f["name"]
        if k == "data": sub.append(f'!{{i32 {fid}, !"air.buffer", !"air.location_index", i32 {fid}, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"{nme}"}}')
        elif k == "scale": sub.append(f'!{{i32 {fid}, !"air.buffer", !"air.buffer_size", i32 4, !"air.location_index", i32 {fid}, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"{nme}"}}')
        else: sub.append(f'!{{i32 {fid}, !"air.texture", !"air.location_index", i32 {fid}, i32 1, !"air.read", !"air.arg_type_name", !"{texfmt}", !"air.arg_name", !"{nme}"}}')
    subn = [ctx.md.node(x) for x in sub]
    tname = {"data": "float", "scale": "float", "tex": texfmt}
    info = ", ".join(f'i32 {8 * j}, i32 8, i32 0, !"{tname[k]}", !"{f["name"]}", !"air.indirect_argument", !{subn[j]}' for j, (k, fid, f) in enumerate(kinds))
    infon = ctx.md.node(f"!{{{info}}}")
    a_md = f'!{{i32 0, !"air.indirect_buffer", !"air.buffer_size", i32 {size}, !"air.location_index", i32 {a["loc"]}, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.struct_type_info", !{infon}, !"air.arg_type_size", i32 {size}, !"air.arg_type_align_size", i32 8, !"air.arg_type_name", !"{sn}", !"air.arg_name", !"{a["name"]}"}}'
    entry(ctx, "air.kernel", fn["name"], f"void ({S} addrspace(1)*, <2 x i32>, i32)*", None, [a_md, arg_md(gid) .replace("i32 1,", "i32 1,", 1), arg_md(ti)])


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# vertex
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def const_f(e):
    """A float literal, possibly negated."""
    if e[0] == "num": return float(e[1].rstrip("fF"))
    if e[0] == "un" and e[1] == "-" and e[2][0] == "num": return -float(e[2][1].rstrip("fF"))
    raise Unsupported("a constant is expected here")


def lifetime_decls(ctx):
    f = "argmemonly nocallback nofree nosync nounwind willreturn"
    ctx.decl("ls", "declare void @llvm.lifetime.start.p0i8(i64 immarg, i8* nocapture) #FA", f, "nounwind")
    ctx.decl("le", "declare void @llvm.lifetime.end.p0i8(i64 immarg, i8* nocapture) #FA", f, "nounwind")


def lower_vertex_array(ctx, fn, ps, structs):
    vid = [r for r in ps if r["role"] == "vertex_id"]
    if len(ps) != 1 or len(vid) != 1 or vid[0]["base"] != "uint": raise Unsupported("array vertex shaders take exactly `uint vid [[vertex_id]]`")
    body = fn["body"]
    d = body[0]
    if d[0] != "decl" or d[1]["base"] != "float2" or d[3] is None or d[4] is None or d[4][0] != "brace" or "const" not in d[1]["quals"]: raise Unsupported("expected `const float2 p[N] = {...};` first")
    pn, vname = d[2], vid[0]["name"]; elems = []
    for e in d[4][1]:
        if e[0] != "call" or e[1] != ("id", "float2") or len(e[2]) != 2: raise Unsupported("array elements must be float2(a, b)")
        elems.append((const_f(e[2][0]), const_f(e[2][1])))
    if d[3] != ("num", str(len(elems))): raise Unsupported("the array length must equal the initialiser count")
    N = len(elems); AT = f"[{N} x <2 x float>]"
    def pos_expr(e):   # float4(p[vid], z, w)
        if e[0] == "call" and e[1] == ("id", "float4") and len(e[2]) == 3 and e[2][0] == ("idx", ("id", pn), ("id", vname)): return const_f(e[2][1]), const_f(e[2][2])
        raise Unsupported("expected float4(p[vid], z, w)")
    rest = body[1:]
    extra = None
    if len(rest) == 1 and rest[0][0] == "return":
        zw = pos_expr(rest[0][1]); ret_t, width = "<4 x float>", 128
        outs = ['!{!"air.position", !"air.arg_type_name", !"float4"}']
    else:
        if not (len(rest) == 4 and rest[0][0] == "decl" and rest[0][1]["base"] in structs and rest[0][4] is None and rest[3] == ("return", ("id", rest[0][2]))): raise Unsupported("expected `Out o; o.position = ...; o.uv = ...; return o;`")
        sname, on = rest[0][1]["base"], rest[0][2]; fields = structs[sname]
        if [f["type"]["base"] for f in fields] != ["float4", "float2"] or ("position", []) not in fields[0]["attrs"]: raise Unsupported("the output struct must be {float4 position [[position]]; float2 member;}")
        a1, a2 = rest[1], rest[2]
        if not (a1[0] == "assign" and a1[1] == "=" and a1[2] == ("mem", ("id", on), fields[0]["name"])): raise Unsupported("position must be assigned first")
        zw = pos_expr(a1[3])
        k = a2[3]
        if not (a2[0] == "assign" and a2[1] == "=" and a2[2] == ("mem", ("id", on), fields[1]["name"]) and k[0] == "bin" and k[1] == "+" and k[3][0] == "num" and k[2][0] == "bin" and k[2][1] == "*"
                and k[2][2] == ("idx", ("id", pn), ("id", vname)) and k[2][3][0] == "num"): raise Unsupported("the second member must be `p[vid] * K + B`")
        K, B = const_f(k[2][3]), const_f(k[3]); ret_t, width = "<{ <4 x float>, <2 x float> }>", 0
        mem = fields[1]["name"]
        outs = [f'!{{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"{fields[0]["name"]}"}}',
                f'!{{!"air.vertex_output", !"generated({len(mem)}{mem}{MANGLE["float2"]})", !"air.arg_type_name", !"float2", !"air.arg_name", !"{mem}"}}']
        extra = (K, B)
    lifetime_decls(ctx); tb = ctx.tbaa("float2")
    f2 = lambda a, b: f"<float {fl(a)}, float {fl(b)}>"
    L = [f"  %2 = alloca {AT}, align 8", f"  %3 = bitcast {AT}* %2 to i8*", f"  call void @llvm.lifetime.start.p0i8(i64 {8 * N}, i8* nonnull %3) {call_attr('nounwind')}"]
    v = 4
    for k, (a, b) in enumerate(elems):
        L += [f"  %{v} = getelementptr inbounds {AT}, {AT}* %2, i64 0, i64 {k}", f"  store <2 x float> {f2(a, b)}, <2 x float>* %{v}, align 8"]; v += 1
    L += [f"  %{v} = zext i32 %0 to i64", f"  %{v + 1} = getelementptr inbounds {AT}, {AT}* %2, i64 0, i64 %{v}", f"  %{v + 2} = load <2 x float>, <2 x float>* %{v + 1}, align 8, !tbaa !{tb}"]
    ld = v + 2; v += 3
    L += [f"  %{v} = shufflevector <2 x float> %{ld}, <2 x float> poison, <4 x i32> <i32 0, i32 1, i32 undef, i32 undef>",
          f"  %{v + 1} = shufflevector <4 x float> %{v}, <4 x float> <float poison, float poison, float {fl(zw[0])}, float {fl(zw[1])}>, <4 x i32> <i32 0, i32 1, i32 6, i32 7>"]
    pos = v + 1; v += 2
    if extra:
        L += [f"  %{v} = fmul fast <2 x float> %{ld}, {f2(extra[0], extra[0])}", f"  %{v + 1} = fadd fast <2 x float> %{v}, {f2(extra[1], extra[1])}"]; uv = v + 1; v += 2
    L += [f"  call void @llvm.lifetime.end.p0i8(i64 {8 * N}, i8* nonnull %3) {call_attr('nounwind')}"]
    if extra:
        L += [f"  %{v} = insertvalue {ret_t} undef, <4 x float> %{pos}, 0", f"  %{v + 1} = insertvalue {ret_t} %{v}, <2 x float> %{uv}, 1", f"  ret {ret_t} %{v + 1}"]
    else: L += [f"  ret <4 x float> %{pos}"]
    flags = "mustprogress nofree nosync nounwind readnone willreturn"
    ctx.func(f"{cmt(flags)}\ndefine {ret_t} @{fn['name']}(i32 noundef %0) local_unnamed_addr #FA {{\n" + "\n".join(L) + "\n}\n", flags, width)
    entry(ctx, "air.vertex", fn["name"], f"{ret_t} (i32)*", outs, [arg_md(vid[0])])


def lower_vertex_buffer(ctx, fn, ps, structs):
    vid = [r for r in ps if r["role"] == "vertex_id"]; cp = [r for r in ps if r["role"] == "const_ptr"]
    if len(ps) != 2 or len(vid) != 1 or len(cp) != 1 or cp[0]["base"] != "float4" or ps[0] is not vid[0]: raise Unsupported("expected (uint vid [[vertex_id]], constant float4 *v [[buffer(n)]])")
    body = fn["body"]; v, vn = cp[0]["name"], vid[0]["name"]
    if not (len(body) == 4 and body[0][0] == "decl" and body[0][1]["base"] in structs and body[0][4] is None and body[3] == ("return", ("id", body[0][2]))): raise Unsupported("expected `Out o; ...; return o;`")
    sname, on = body[0][1]["base"], body[0][2]; fields = structs[sname]
    if [f["type"]["base"] for f in fields] != ["float4", "float2"]: raise Unsupported("the output struct must be {float4 position; float2 member;}")
    elem = ("idx", ("id", v), ("id", vn))
    a1, a2 = body[1], body[2]
    if not (a1[0] == "assign" and a1[1] == "=" and a1[2] == ("mem", ("id", on), fields[0]["name"]) and a1[3][0] == "call" and a1[3][1] == ("id", "float4") and len(a1[3][2]) == 3
            and a1[3][2][0] == ("mem", elem, "xy")): raise Unsupported("position must be float4(v[vid].xy, z, w)")
    z, w = const_f(a1[3][2][1]), const_f(a1[3][2][2])
    if not (a2[0] == "assign" and a2[1] == "=" and a2[2] == ("mem", ("id", on), fields[1]["name"]) and a2[3] == ("mem", elem, "zw")): raise Unsupported("the second member must be v[vid].zw")
    mem = fields[1]["name"]; sc = Scopes(ctx, fn["name"], [cp[0]["i"]]); own = ctx.md.node(f"!{{!{sc.sc[cp[0]['i']]}}}"); R = "<{ <4 x float>, <2 x float> }>"
    L = ["  %3 = zext i32 %0 to i64", f"  %4 = getelementptr inbounds <4 x float>, <4 x float> addrspace(2)* %{cp[0]['i']}, i64 %3", f"  %5 = load <4 x float>, <4 x float> addrspace(2)* %4, align 16, !alias.scope !{own}",
         f"  %6 = shufflevector <4 x float> %5, <4 x float> <float poison, float poison, float {fl(z)}, float {fl(w)}>, <4 x i32> <i32 0, i32 1, i32 6, i32 7>",
         "  %7 = shufflevector <4 x float> %5, <4 x float> poison, <2 x i32> <i32 2, i32 3>", f"  %8 = insertvalue {R} undef, <4 x float> %6, 0", f"  %9 = insertvalue {R} %8, <2 x float> %7, 1", f"  ret {R} %9"]
    flags = "mustprogress nofree norecurse nosync nounwind readnone willreturn"
    order = [f'i32 noundef %0', f'<4 x float> addrspace(2)* nocapture noundef readonly "air-buffer-no-alias" %1']
    ctx.func(f"{cmt(flags)}\ndefine {R} @{fn['name']}({', '.join(order)}) local_unnamed_addr #FA {{\n" + "\n".join(L) + "\n}\n", flags, 0)
    outs = [f'!{{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"{fields[0]["name"]}"}}',
            f'!{{!"air.vertex_output", !"generated({len(mem)}{mem}{MANGLE["float2"]})", !"air.arg_type_name", !"float2", !"air.arg_name", !"{mem}"}}']
    entry(ctx, "air.vertex", fn["name"], f"{R} (i32, <4 x float> addrspace(2)*)*", outs, [arg_md(vid[0]), arg_md(cp[0])])


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# fragment
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
SAMPLE = pat("return P_t.sample(P_s, P_in.P_uv);")
RET_BUF = pat("return P_c;")
RET_CONST = pat("return float4(N_c);")


def lower_fragment(ctx, fn, ps, structs):
    out_md = ['!{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}']
    b = {}
    if match(SAMPLE, fn["body"], b):
        by = {r["name"]: r for r in ps}; si = by[name(b, "P_in")]; t, smp = by[name(b, "P_t")], by[name(b, "P_s")]
        if len(ps) != 3 or ps[0] is not si or si["role"] != "stage_in" or t["role"] != "texture" or t["targs"] != ["float"] or smp["role"] != "sampler": raise Unsupported("fragment parameters differ from the oracle")
        fields = structs[si["base"]]
        if [f["type"]["base"] for f in fields] != ["float4", "float2"] or fields[1]["name"] != name(b, "P_uv"): raise Unsupported("stage_in struct must be {float4 position; float2 uv;} sampled at the second member")
        mem = fields[1]["name"]; gen = f"generated({len(mem)}{mem}{MANGLE['float2']})"
        cattr = decl_sample_texture(ctx)
        dom = ctx.md.distinct(f'!{{§, !"air-alias-scopes({fn["name"]})"}}'); st = ctx.md.distinct(f'!{{§, !{dom}, !"air-alias-scope-textures"}}'); ss = ctx.md.distinct(f'!{{§, !{dom}, !"air-alias-scope-samplers"}}')
        both = ctx.md.node(f"!{{!{st}, !{ss}}}")
        L = [f"  %5 = tail call {{ <4 x float>, i8 }} @air.sample_texture_2d.v4f32({TEX_T} addrspace(1)* nocapture readonly %2, {SAMP_T} addrspace(2)* nocapture readonly %3, <2 x float> %1, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0) {call_attr(cattr)}, !alias.scope !{both}",
             "  %6 = extractvalue { <4 x float>, i8 } %5, 0", "  ret <4 x float> %6"]
        flags = "argmemonly convergent mustprogress nofree nounwind readonly willreturn"
        ctx.func(f"{cmt(flags)}\ndefine <4 x float> @{fn['name']}(<4 x float> %0, <2 x float> %1, {TEX_T} addrspace(1)* nocapture readonly %2, {SAMP_T} addrspace(2)* nocapture readonly %3) local_unnamed_addr #FA {{\n" + "\n".join(L) + "\n}\n", flags, 128)
        ins = [f'!{{i32 0, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"float4", !"air.arg_name", !"{fields[0]["name"]}", !"air.arg_unused"}}',
               f'!{{i32 1, !"air.fragment_input", !"{gen}", !"air.center", !"air.perspective", !"air.arg_type_name", !"float2", !"air.arg_name", !"{mem}"}}',
               f'!{{i32 2, !"air.texture", !"air.location_index", i32 {t["loc"]}, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<float, sample>", !"air.arg_name", !"{t["name"]}"}}',
               f'!{{i32 3, !"air.sampler", !"air.location_index", i32 {smp["loc"]}, i32 1, !"air.arg_type_name", !"sampler", !"air.arg_name", !"{smp["name"]}"}}']
        entry(ctx, "air.fragment", fn["name"], f"<4 x float> (<4 x float>, <2 x float>, {TEX_T} addrspace(1)*, {SAMP_T} addrspace(2)*)*", out_md, ins); return
    if match(RET_BUF, fn["body"], b) and b["P_c"][0] == "id":
        c = {r["name"]: r for r in ps}.get(name(b, "P_c"))
        if len(ps) != 1 or c is None or c["role"] != "const_ref" or c["base"] != "float4": raise Unsupported("expected `constant float4 &c [[buffer(n)]]`")
        sc = Scopes(ctx, fn["name"], [0]); tail = sc.tail(0, "float4", 16)
        L = [f"  %2 = load <4 x float>, <4 x float> addrspace(2)* %0{tail}", "  ret <4 x float> %2"]
        flags = "mustprogress nofree norecurse nosync nounwind readnone willreturn"
        ctx.func(f'{cmt(flags)}\ndefine <4 x float> @{fn["name"]}(<4 x float> addrspace(2)* nocapture noundef readonly align 16 dereferenceable(16) "air-buffer-no-alias" %0) local_unnamed_addr #FA {{\n' + "\n".join(L) + "\n}\n", flags, 128)
        entry(ctx, "air.fragment", fn["name"], "<4 x float> (<4 x float> addrspace(2)*)*", out_md, [arg_md(c)]); return
    if match(RET_CONST, fn["body"], b) and not ps:
        c = fl(b["N_c"]); flags = "mustprogress nofree norecurse nosync nounwind readnone willreturn"
        ctx.func(f"{cmt(flags)}\ndefine <4 x float> @{fn['name']}() local_unnamed_addr #FA {{\n  ret <4 x float> <float {c}, float {c}, float {c}, float {c}>\n}}\n", flags, 128)
        entry(ctx, "air.fragment", fn["name"], "<4 x float> ()*", out_md, []); return
    raise Unsupported("fragment body is none of: `return t.sample(s, in.uv);`, `return constant_float4_ref;`, `return float4(c);`")


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# mesh
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
MESH = pat("if (P_tid < N_cnt) { P_V P_v; P_v.P_pos = float4(float(P_tid) - N_off, float(P_tid & N_mask), N_z, N_w); P_m.set_vertex(P_tid, P_v); P_m.set_index(P_tid, P_tid); }"
           "if (P_tid == N_zero) P_m.set_primitive_count(N_prim);")


def lower_mesh(ctx, fn, ps, structs, usings):
    b = {}
    body = fn["body"]
    if not match(MESH, body, b): raise Unsupported("not the mesh shape")
    by = {r["name"]: r for r in ps}; m, tid = by[name(b, "P_m")], by[name(b, "P_tid")]
    if len(ps) != 2 or ps[0] is not m or m["role"] != "mesh" or tid["role"] != "thread_index_in_threadgroup" or num(b, "N_zero") != 0: raise Unsupported("mesh parameters differ from the oracle")
    ta = usings[m["base"]]["targs"]
    if ta[0] != name(b, "P_V") or ta[1] != "void" or ta[4] != "topology::triangle": raise Unsupported("expected mesh<V, void, nv, np, topology::triangle>")
    fields = structs[ta[0]]
    if [f["type"]["base"] for f in fields] != ["float4"] or fields[0]["name"] != name(b, "P_pos"): raise Unsupported("the vertex type must be {float4 position [[position]];}")
    nv, np_ = int(ta[2]), int(ta[3])
    conv = "tail call fast float @air.convert.f.f32.u.i32(i32 %{}) " + call_attr("nounwind readnone willreturn")
    off = -num(b, "N_off") if True else 0
    cmp_ = int(num(b, "N_cnt")); mask = int(num(b, "N_mask")); z, w = num(b, "N_z"), num(b, "N_w"); prim = int(num(b, "N_prim"))
    M = f"{MESH_T} addrspace(7)*"; ctx.add_type(f"{MESH_T} = type opaque"); T = "%1"
    L = [f"  %3 = icmp ult i32 {T}, {cmp_}", "  br i1 %3, label %4, label %12", "", "4:                                                ; preds = %2",
         f"  %5 = {conv.format(1)}", f"  %6 = fadd fast float %5, {fl(off)}", f"  %7 = and i32 {T}, {mask}", f"  %8 = {conv.format(7)}",
         f"  %9 = insertelement <4 x float> <float poison, float poison, float {fl(z)}, float {fl(w)}>, float %6, i64 0", "  %10 = insertelement <4 x float> %9, float %8, i64 1",
         f"  tail call void @air.set_position_mesh({M} nocapture %0, i32 {T}, <4 x float> %10) {call_attr('argmemonly nounwind willreturn')}",
         f"  %11 = trunc i32 {T} to i8", f"  tail call void @air.set_index_mesh({M} nocapture %0, i32 {T}, i8 %11) {call_attr('argmemonly nounwind willreturn')}", "  br label %12", "",
         "12:                                               ; preds = %4, %2", f"  %13 = icmp eq i32 {T}, 0", "  br i1 %13, label %14, label %15", "", "14:                                               ; preds = %12",
         f"  tail call void @air.set_primitive_count_mesh({M} nocapture %0, i32 {prim}) {call_attr('argmemonly nounwind willreturn')}", "  br label %15", "",
         "15:                                               ; preds = %14, %12", "  ret void"]
    flags = "mustprogress nounwind willreturn"
    ctx.func(f"{cmt(flags)}\ndefine void @{fn['name']}({M} %0, i32 noundef %1) local_unnamed_addr #FA {{\n" + "\n".join(L) + "\n}\n", flags, 128)
    ctx.decl("convert", "declare float @air.convert.f.f32.u.i32(i32) local_unnamed_addr #FA", "mustprogress nofree nosync nounwind readnone willreturn", "nounwind readnone willreturn")
    fm = "argmemonly mustprogress nounwind willreturn"
    for nme, sig in (("set_position_mesh", f"{M} nocapture, i32, <4 x float>"), ("set_index_mesh", f"{M} nocapture, i32, i8"), ("set_primitive_count_mesh", f"{M} nocapture, i32")):
        ctx.decl(nme, f"declare void @air.{nme}({sig}) local_unnamed_addr #FA", fm, "argmemonly nounwind willreturn", deferred=True)
    tname = "mesh<" + ", ".join(x.replace("topology::", "") for x in ta) + ">"
    pos_md = ctx.md.node(f'!{{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"{fields[0]["name"]}"}}')
    empty = ctx.md.node("!{}"); verts = ctx.md.node(f"!{{!{pos_md}}}")
    info = ctx.md.node(f'!{{!"air.mesh_type_info", !{verts}, !{empty}, i32 {nv}, i32 {np_}, !"air.triangle"}}')
    entry(ctx, "air.mesh", fn["name"], f"void ({M}, i32)*", None, [f'!{{i32 0, !"air.mesh", !{info}, !"air.arg_type_name", !"{tname}", !"air.arg_name", !"{m["name"]}"}}', arg_md(tid)])


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# module
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# object shaders (4.INIX-535) and mesh shaders that read a payload
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
OBJECT = pat("if (P_tid == N_zero) { P_pl.P_count = N_cnt; P_grid.set_threadgroups_per_grid(uint3(N_x, N_y, N_z)); }")
MESH_PL = pat("if (P_tid < P_pl.P_count) { P_V P_v; P_v.P_pos = float4(float(P_tid) - N_off, float(P_tid & N_mask), N_z, N_w); P_m.set_vertex(P_tid, P_v); P_m.set_index(P_tid, P_tid); }"
              "if (P_tid == N_zero) P_m.set_primitive_count(N_prim);")


def payload_types(ctx, structs, sname):
    """(struct type line, size, member name, member type) of a payload struct of one uint member."""
    f = structs[sname]
    if len(f) != 1 or f[0]["type"]["base"] != "uint" or f[0]["attrs"] or f[0]["type"]["quals"]: raise Unsupported("a payload must be a struct with one uint member")
    ctx.add_type(f"%struct.{sname} = type {{ i32 }}")
    return f[0]["name"]


def payload_tag(ctx, sname):
    root = ctx.md.node('!{!"Simple C++ TBAA"}'); char = ctx.md.node(f'!{{!"omnipotent char", !{root}, i64 0}}'); i = ctx.md.node(f'!{{!"int", !{char}, i64 0}}')
    st = ctx.md.node(f'!{{!"_ZTS{len(sname)}{sname}", !{i}, i64 0}}')
    return ctx.md.node(f"!{{!{st}, !{i}, i64 0}}")


def payload_md(r, sname, member):
    return (f'!{{i32 {r["i"]}, !"air.payload", !"air.struct_type_info", !{{STI}}, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, '
            f'!"air.arg_type_name", !"{sname}", !"air.arg_name", !"{r["name"]}"}}')


def payload_entry_md(ctx, r, sname, member):
    sti = ctx.md.node(f'!{{i32 0, i32 4, i32 0, !"uint", !"{member}"}}')
    return payload_md(r, sname, member).replace("{STI}", str(sti))


def lower_object(ctx, fn, ps, structs):
    b = {}
    if not match(OBJECT, fn["body"], b) or num(b, "N_zero") != 0: raise Unsupported("not the object shape")
    by = {r["name"]: r for r in ps}; pl, grid, tid = by[name(b, "P_pl")], by[name(b, "P_grid")], by[name(b, "P_tid")]
    if len(ps) != 3 or ps[0] is not pl or ps[1] is not grid or ps[2] is not tid or pl["role"] != "payload" or pl["const"] or "&" not in pl["quals"] or grid["role"] != "mesh_grid" or tid["role"] != "thread_index_in_threadgroup":
        raise Unsupported("object parameters differ from the oracle")
    sn = pl["base"]; member = payload_types(ctx, structs, sn)
    if member != name(b, "P_count"): raise Unsupported("the payload member must be the one written")
    cnt = int(num(b, "N_cnt")); dims = [int(num(b, k)) for k in ("N_x", "N_y", "N_z")]
    ctx.add_type(f"{GRID_T} = type opaque")
    tag = payload_tag(ctx, sn); G = f"{GRID_T} addrspace(3)*"
    L = [f"  %4 = icmp eq i32 %{tid['i']}, 0", "  br i1 %4, label %5, label %7", "", "5:                                                ; preds = %3",
         f"  %6 = getelementptr inbounds %struct.{sn}, %struct.{sn} addrspace(6)* %0, i64 0, i32 0", f"  store i32 {cnt}, i32 addrspace(6)* %6, align 4, !tbaa !{tag}",
         f"  tail call void @air.set_threadgroups_per_grid_mesh_properties({G} nocapture %1, <3 x i32> <i32 {dims[0]}, i32 {dims[1]}, i32 {dims[2]}>) {call_attr('argmemonly nounwind willreturn')}",
         "  br label %7", "", "7:                                                ; preds = %5, %3", "  ret void"]
    flags = "mustprogress nounwind willreturn"
    ctx.func(f"{cmt(flags)}\ndefine void @{fn['name']}(%struct.{sn} addrspace(6)* nocapture noundef writeonly align 4 dereferenceable(4) %0, {G} %1, i32 noundef %2) local_unnamed_addr #FA {{\n" + "\n".join(L) + "\n}\n", flags, 96)
    ctx.decl("set_threadgroups", f"declare void @air.set_threadgroups_per_grid_mesh_properties({G} nocapture, <3 x i32>) local_unnamed_addr #FA", "argmemonly mustprogress nounwind willreturn", "argmemonly nounwind willreturn", deferred=True)
    gmd = f'!{{i32 1, !"air.mesh_grid_properties", !"air.arg_type_name", !"mesh_grid_properties", !"air.arg_name", !"{grid["name"]}"}}'
    entry(ctx, "air.object", fn["name"], f"void (%struct.{sn} addrspace(6)*, {G}, i32)*", None, [payload_entry_md(ctx, pl, sn, member), gmd, arg_md(tid)])


def lower_mesh_payload(ctx, fn, ps, structs, usings):
    b = {}
    if not match(MESH_PL, fn["body"], b) or num(b, "N_zero") != 0: raise Unsupported("not the payload mesh shape")
    by = {r["name"]: r for r in ps}; m, pl, tid = by[name(b, "P_m")], by[name(b, "P_pl")], by[name(b, "P_tid")]
    if len(ps) != 3 or ps[0] is not m or ps[1] is not pl or m["role"] != "mesh" or pl["role"] != "payload" or not pl["const"] or tid["role"] != "thread_index_in_threadgroup": raise Unsupported("mesh parameters differ from the oracle")
    ta = usings[m["base"]]["targs"]; fields = structs[ta[0]]
    if ta[0] != name(b, "P_V") or ta[1] != "void" or ta[4] != "topology::triangle" or [f["type"]["base"] for f in fields] != ["float4"] or fields[0]["name"] != name(b, "P_pos"): raise Unsupported("expected the mesh of the oracle")
    sn = pl["base"]; member = payload_types(ctx, structs, sn)
    if member != name(b, "P_count"): raise Unsupported("the payload member must be the one read")
    nv, np_ = int(ta[2]), int(ta[3]); off = -num(b, "N_off"); mask = int(num(b, "N_mask")); z, w = num(b, "N_z"), num(b, "N_w"); prim = int(num(b, "N_prim"))
    ctx.add_type(f"{MESH_T} = type opaque"); tag = payload_tag(ctx, sn); M = f"{MESH_T} addrspace(7)*"
    conv = "tail call fast float @air.convert.f.f32.u.i32(i32 %{}) " + call_attr("nounwind readnone willreturn"); T = f"%{tid['i']}"; S = f"%struct.{sn}"
    L = [f"  %4 = getelementptr inbounds {S}, {S} addrspace(6)* %1, i64 0, i32 0", f"  %5 = load i32, i32 addrspace(6)* %4, align 4, !tbaa !{tag}", f"  %6 = icmp ugt i32 %5, {T}", "  br i1 %6, label %7, label %15", "",
         "7:                                                ; preds = %3", f"  %8 = {conv.format(2)}", f"  %9 = fadd fast float %8, {fl(off)}", f"  %10 = and i32 {T}, {mask}", f"  %11 = {conv.format(10)}",
         f"  %12 = insertelement <4 x float> <float poison, float poison, float {fl(z)}, float {fl(w)}>, float %9, i64 0", "  %13 = insertelement <4 x float> %12, float %11, i64 1",
         f"  tail call void @air.set_position_mesh({M} nocapture %0, i32 {T}, <4 x float> %13) {call_attr('argmemonly nounwind willreturn')}", f"  %14 = trunc i32 {T} to i8",
         f"  tail call void @air.set_index_mesh({M} nocapture %0, i32 {T}, i8 %14) {call_attr('argmemonly nounwind willreturn')}", "  br label %15", "",
         "15:                                               ; preds = %7, %3", f"  %16 = icmp eq i32 {T}, 0", "  br i1 %16, label %17, label %18", "", "17:                                               ; preds = %15",
         f"  tail call void @air.set_primitive_count_mesh({M} nocapture %0, i32 {prim}) {call_attr('argmemonly nounwind willreturn')}", "  br label %18", "",
         "18:                                               ; preds = %17, %15", "  ret void"]
    flags = "mustprogress nounwind willreturn"
    ctx.func(f"{cmt(flags)}\ndefine void @{fn['name']}({M} %0, {S} addrspace(6)* nocapture noundef readonly align 4 dereferenceable(4) %1, i32 noundef %2) local_unnamed_addr #FA {{\n" + "\n".join(L) + "\n}\n", flags, 128)
    ctx.decl("convert", "declare float @air.convert.f.f32.u.i32(i32) local_unnamed_addr #FA", "mustprogress nofree nosync nounwind readnone willreturn", "nounwind readnone willreturn")
    fm = "argmemonly mustprogress nounwind willreturn"
    for nme, sig in (("set_position_mesh", f"{M} nocapture, i32, <4 x float>"), ("set_index_mesh", f"{M} nocapture, i32, i8"), ("set_primitive_count_mesh", f"{M} nocapture, i32")):
        ctx.decl(nme, f"declare void @air.{nme}({sig}) local_unnamed_addr #FA", fm, "argmemonly nounwind willreturn", deferred=True)
    tname = "mesh<" + ", ".join(x.replace("topology::", "") for x in ta) + ">"
    pos_md = ctx.md.node(f'!{{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"{fields[0]["name"]}"}}')
    empty = ctx.md.node("!{}"); verts = ctx.md.node(f"!{{!{pos_md}}}")
    info = ctx.md.node(f'!{{!"air.mesh_type_info", !{verts}, !{empty}, i32 {nv}, i32 {np_}, !"air.triangle"}}')
    entry(ctx, "air.mesh", fn["name"], f"void ({M}, {S} addrspace(6)*, i32)*", None, [f'!{{i32 0, !"air.mesh", !{info}, !"air.arg_type_name", !"{tname}", !"air.arg_name", !"{m["name"]}"}}',
                                                                                         payload_entry_md(ctx, pl, sn, member), arg_md(tid)])


def lower_function(ctx, fn, mod):
    ctx.pending = []
    r = lower_function_(ctx, fn, mod)
    ctx.items += ctx.pending; ctx.pending = []
    return r


def lower_function_(ctx, fn, mod):
    ps = classify(fn, mod["usings"]); roles = {r["role"] for r in ps}; structs = mod["structs"]
    if fn["kind"] == "kernel":
        if fn["ret"]["base"] != "void": raise Unsupported("kernel functions return void")
        errs = []
        for f, a in ((lower_scalar_kernel, ()), (lower_reduce, ()), (lower_fconst, (mod["consts"],)), (lower_argbuf, (structs,))):
            snap = (len(ctx.items), len(ctx.globals), len(ctx.types), len(ctx.md.rows), dict(ctx.md.seen), {k: len(v) for k, v in ctx.entries.items()}, set(ctx.declared), len(ctx.deferred), dict(ctx.tcache))
            try: return f(ctx, fn, ps, *a)
            except Unsupported as e:
                errs.append(f"{f.__name__}: {e}")
                del ctx.items[snap[0]:]; del ctx.globals[snap[1]:]; del ctx.types[snap[2]:]; del ctx.md.rows[snap[3]:]; ctx.md.seen.clear(); ctx.md.seen.update(snap[4])
                for k, v in snap[5].items(): del ctx.entries[k][v:]
                ctx.declared.clear(); ctx.declared.update(snap[6]); del ctx.deferred[snap[7]:]; ctx.tcache.clear(); ctx.tcache.update(snap[8]); ctx.pending[:] = []
        raise Unsupported(f"kernel {fn['name']}: " + "; ".join(errs))
    if fn["kind"] == "vertex":
        errs = []
        for f in (lower_vertex_array, lower_vertex_buffer):
            snap = (len(ctx.items), len(ctx.types), len(ctx.md.rows), dict(ctx.md.seen), {k: len(v) for k, v in ctx.entries.items()}, set(ctx.declared), dict(ctx.tcache))
            try: return f(ctx, fn, ps, mod["structs"])
            except Unsupported as e:
                errs.append(f"{f.__name__}: {e}")
                del ctx.items[snap[0]:]; del ctx.types[snap[1]:]; del ctx.md.rows[snap[2]:]; ctx.md.seen.clear(); ctx.md.seen.update(snap[3])
                for k, v in snap[4].items(): del ctx.entries[k][v:]
                ctx.declared.clear(); ctx.declared.update(snap[5]); ctx.tcache.clear(); ctx.tcache.update(snap[6]); ctx.pending[:] = []
        raise Unsupported(f"vertex {fn['name']}: " + "; ".join(errs))
    if fn["kind"] == "fragment":
        if fn["ret"]["base"] != "float4": raise Unsupported("fragment functions return float4")
        return lower_fragment(ctx, fn, ps, structs)
    if fn["kind"] == "object": return lower_object(ctx, fn, ps, structs)
    if fn["kind"] == "mesh":
        if "payload" in roles: return lower_mesh_payload(ctx, fn, ps, structs, mod["usings"])
        return lower_mesh(ctx, fn, ps, structs, mod["usings"])
    raise Unsupported(f"function kind {fn['kind']}")


def lower_module(source, platform="macosx", src="Shader.metal", osver=None):
    mod = mslparse.parse(source)
    ctx = Ctx(platform, src, osver=osver)
    for fn in mod["funcs"]:
        try: lower_function(ctx, fn, mod)
        except (KeyError, IndexError, TypeError, ValueError) as e:   # a name the shape snippet bound but the source does not declare, and the like
            raise Unsupported(f"{fn['name']}: the source does not have the structure of a supported shape ({type(e).__name__} {e})")
    return assemble(ctx), ctx


def to_text(source, platform="macosx", src="Shader.metal", osver=None): return lower_module(source, platform, src, osver=osver)[0]


def assemble(ctx):
    pl = ctx.pl; md = ctx.md
    ctx.items += ctx.deferred
    # attribute groups: function attributes in module order, then call-site attributes in order of appearance
    groups, order = {}, []
    def grp(text):
        if text not in groups: groups[text] = len(groups); order.append(text)
        return groups[text]
    out_items = []
    for it in ctx.items:
        kind, text, flags, extra = it
        key = " ".join(sorted(flags.split())) + (" " + TAIL.format(w=extra) if kind == "define" else "")
        n = grp(key)
        if kind == "declare": text = f"{cmt(flags)}\n" + text
        out_items.append(text.replace("#FA", f"#{n}"))
    body = []
    for t in out_items:
        t = re.sub(r"#CA\(([^)]*)\)", lambda m: f"#{grp(m.group(1))}", t)
        body.append(t)
    flags9 = [md.node(f"!{{i32 2, !\"SDK Version\", [2 x i32] [i32 {pl['sdk']}, i32 {pl.get('sdk_minor', 0)}]}}")] + [md.node(x) for x in (
        '!{i32 1, !"wchar_size", i32 4}', '!{i32 7, !"frame-pointer", i32 2}', '!{i32 7, !"air.max_device_buffers", i32 31}', '!{i32 7, !"air.max_constant_buffers", i32 31}',
        '!{i32 7, !"air.max_threadgroup_buffers", i32 31}', '!{i32 7, !"air.max_textures", i32 128}', '!{i32 7, !"air.max_read_write_textures", i32 8}', '!{i32 7, !"air.max_samplers", i32 16}')]
    copts = [md.node(f'!{{!"air.compile.{x}"}}') for x in ("denorms_disable", "fast_math_enable", "framebuffer_fetch_enable")]
    ident = md.node(f'!{{!"{pl["ident"]}"}}'); av = md.node(f"!{{i32 2, i32 {pl['air'][1]}, i32 0}}"); lv = md.node(f'!{{!"Metal", i32 {pl["lang"][0]}, i32 {pl["lang"][1]}, i32 0}}')
    srcn = md.node(f'!{{!"{ctx.src}"}}')
    named = ["!llvm.module.flags = !{" + ", ".join(f"!{x}" for x in flags9) + "}"]
    for k in ctx.entries:   # in the order the first function of each kind appears in the source, as clang creates the lists
        if ctx.entries[k]: named.append(f"!{k} = !{{" + ", ".join(f"!{x}" for x in ctx.entries[k]) + "}")
    named.append("!air.compile_options = !{" + ", ".join(f"!{x}" for x in copts) + "}")
    if getattr(ctx, "sampler_md", None): named.append("!air.sampler_states = !{" + ", ".join(f"!{x}" for x in ctx.sampler_md) + "}")
    if ctx.fconsts: named.append("!air.function_constants = !{" + ", ".join(f"!{x}" for x in ctx.fconsts) + "}")
    named += [f"!llvm.ident = !{{!{ident}}}", f"!air.version = !{{!{av}}}", f"!air.language_version = !{{!{lv}}}", f"!air.source_file_name = !{{!{srcn}}}"]
    head = [f"; ModuleID = '{ctx.src}'", f'source_filename = "{ctx.src}"', f'target datalayout = "{DATALAYOUT}"', f'target triple = "{pl["triple"]}"', ""]
    if ctx.types: head += ctx.types + [""]
    if ctx.globals: head += ctx.globals + [""]
    attrs = [f"attributes #{i} = {{ {t} }}" for i, t in enumerate(order)]
    return "\n".join(head) + "\n".join(body) + "\n" + "\n".join(attrs) + "\n\n" + "\n".join(named) + "\n\n" + "\n".join(f"!{i} = {t}" for i, t in enumerate(md.rows)) + "\n"


def compile_unit_native(source, platform="macosx", src="Shader.metal", driver=False, osver=None, include_reflection=False):
    """Compile one .metal source into (air, funcs, reflections, ov_maj) without packing a library."""
    import bcw, llir, reflect
    text, ctx = lower_module(source, platform, src, osver=osver); pl = ctx.pl
    producer = pl["xver"].decode()
    mod = llir.parse(text)
    entries = list(bcw.entries(mod))
    drop = set()
    if driver and reflect.driver_drops_heapallocsite(text, entries): drop = {"heapallocsite"}
    bcw.DROP_KINDS = drop
    try:
        funcs = []
        for name, ftype in entries:
            top, w = bcw.compile_entry(llir.parse(text), name, producer)
            funcs.append({
                "name": name,
                "type": ftype,
                "bitcode": bcw.fix_and_write(top, w),
                "consts": ctx.fc_users.get(name),
                "stage_in": reflect.stage_in(text, name),
                "layer": reflect.layer_type(text, name),
            })
        air = metal.wrap(bcw.air_bitcode(text, producer))
    finally: bcw.DROP_KINDS = set()
    if driver:
        refl = [reflect.reflect_function(text, f["name"]) for f in funcs]
    elif include_reflection:
        refl = []
        for f in funcs:
            try:
                refl.append(reflect.reflect_function(text, f["name"]))
            except reflect.Unsupported:
                refl.append(None)
    else:
        refl = None
    return air, funcs, refl, pl["osver"]


def compile_library_native(source, platform="macosx", src="Shader.metal", driver=None, osver=None):
    """(air, metallib) with no Apple tool: the text is parsed (llir.py), written as bitcode (bcw.py) and packed (metal.pack_multi). 4.INIX-534.
    driver=("default.metallib", uuid): the library `metal -o` writes (Swift Build's default.metallib), named after its output file, with the reflection section of every function
    (reflect.py) and the library UUID (None: metal.library_uuid computes it). 4.INIX-547."""
    air, funcs, refl, ov_maj = compile_unit_native(source, platform, src, driver=bool(driver), osver=osver)
    if not driver: return air, metal.pack_multi(funcs, platform, osver=ov_maj)
    name, uuid = driver
    return air, metal.pack_multi(funcs, platform, driver=(name, refl, uuid), osver=ov_maj)


def compile_library(source, platform="macosx", src="Shader.metal", env=os.environ):
    """(air, metallib): the whole file assembled by Apple's metal-as and split and linked by metallib.exe (Wine), then packed. See metal.compile_msl for the single-kernel route."""
    import tempfile
    text, ctx = lower_module(source, platform, src); pl = metal.PLATFORM[platform]; want = pl["air"][1]
    air = metal.apple_as(text, env)
    link_in = air if want == metal.LINKER_AIR_MINOR else metal.apple_as(text.replace(f"!{{i32 2, i32 {want}, i32 0}}", f"!{{i32 2, i32 {metal.LINKER_AIR_MINOR}, i32 0}}"), env)
    with tempfile.TemporaryDirectory(dir=env.get("INIX_TEST_TMPDIR") or None) as d:
        a, o = os.path.join(d, "in.air"), os.path.join(d, "out.metallib")
        open(a, "wb").write(link_in)
        rc, out = metal.apple_tool("metallib.exe", ["--split-module", a, "-o", o], env)
        if rc != 0 or not os.path.exists(o): raise RuntimeError(f"metallib failed (exit {rc}): {out.strip()}")
        parsed = metal.parse(open(o, "rb").read())
    funcs = []
    for f in parsed.get("functions") or [parsed]:
        bc = f["bitcode"]
        if bc.count(metal.TOOL_VERSION) != 1: raise RuntimeError(f"expected the tool version {metal.TOOL_VERSION.decode()} once in the bitcode of {f['name']}, found {bc.count(metal.TOOL_VERSION)}")
        bc = bc.replace(metal.TOOL_VERSION, pl["xver"])
        if want != metal.LINKER_AIR_MINOR:
            import airv29
            bc = airv29.bump(bc, metal.LINKER_AIR_MINOR, want)
        funcs.append({"name": f["name"], "type": f["type"], "bitcode": bc, "consts": ctx.fc_users.get(f["name"])})
    return air, metal.pack_multi(funcs, platform)


if __name__ == "__main__":
    a = sys.argv[1:]
    try:
        if a[:1] == ["text"]: sys.stdout.write(to_text(open(a[1]).read(), a[2] if len(a) > 2 else "macosx", os.path.basename(a[1])))
        elif a[:1] == ["compile"]:
            wine = "--wine" in a; a = [x for x in a if x != "--wine"]
            osver = None
            if "--os-version" in a:
                i = a.index("--os-version"); osver = a[i + 1]; del a[i:i + 2]
            drv = None  # --driver NAME [--uuid HEX]: the library `metal -o` writes (4.INIX-547)
            if "--driver" in a:
                i = a.index("--driver"); oname = a[i + 1]; del a[i:i + 2]; uuid = None
                if "--uuid" in a: i = a.index("--uuid"); uuid = bytes.fromhex(a[i + 1]); del a[i:i + 2]
                drv = (oname, uuid)
            if wine: air, lib = compile_library(open(a[1]).read(), a[3] if len(a) > 3 else "macosx", os.path.basename(a[1]))
            else: air, lib = compile_library_native(open(a[1]).read(), a[3] if len(a) > 3 else "macosx", os.path.basename(a[1]), driver=drv, osver=osver)
            open(a[2] + ".air", "wb").write(air); open(a[2], "wb").write(lib)
        else: sys.exit(__doc__)
    except (Unsupported, mslparse.ParseError) as e:
        print(f"msl: {e}", file=sys.stderr); sys.exit(2)
