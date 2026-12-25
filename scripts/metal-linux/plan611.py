#!/usr/bin/env python3
"""4.INIX-611: plan one run of every kernel and fragment function of a directory of metallibs, from the AIR argument metadata alone.

  python3 -I scripts/metal-linux/plan611.py LIBDIR [--only PROJECT,...] > plan.txt

The plan is the shared input of the Mac capture and the Linux run (examples/vm-runtime-fixtures/src/metalcorpus611.swift reads it), so both sides bind the same resources with
the same synthetic contents. A case is planned only when every argument has a meaning the plan can fill; anything else gets a `skip` line with the reason, so the coverage
count is honest. Format, one case per block:

  case ID kernel LIB FUNCTION grid X Y Z tg X Y Z
  case ID render VLIB VERTEX FLIB FRAGMENT target W H FORMAT    the vertex function comes from the same library when one fits, else from the same project
    buf STAGE SLOT BYTES OUT STRIDE SEGMENTS     STAGE k, v or f; OUT 1 when the run prints the buffer; SEGMENTS off:len:kind,... repeated every STRIDE bytes
    tex STAGE SLOT W H FORMAT OUT [TYPE D L]      FORMAT an MTLPixelFormat raw value; OUT 1 for a texture the function writes; TYPE an MTLTextureType raw
                                                  value (3 2D array of L slices, 7 3D of depth D) when not 2D
    smp STAGE SLOT                                a linear, clamp-to-edge, normalised sampler
    tgm SLOT BYTES                                threadgroup memory
    fc INDEX TYPE VALUE                           a function constant (bool 1, integers 1, float and half 0.5)
  end
  skip ID REASON

Segment kinds: f32 (floats in [0, 1)), f16 (halves in [0, 1)), i32/i16/i8 (small integers 0-3), u8 (any byte), qpos2/qpos4 (the corners of a full-screen quad in
clip space, by element index), quv (texture coordinates of those corners).
"""
import argparse, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "appletools"))
import metal, llparse, air2spv
from air2spv import md_kv, md_list, entry_info, Unsupported

SIDE = 32                     # textures, render targets and 2D grids are SIDE x SIDE
BUF = 16384                   # bytes of an unsized device buffer
RGBA8, RGBA8U, RGBA8S = 70, 73, 74
SCALAR = {"float": (4, "f32"), "half": (2, "f16"), "int": (4, "i32"), "uint": (4, "i32"), "short": (2, "i16"), "ushort": (2, "i16"), "char": (1, "i8"), "uchar": (1, "i8"),
          "bool": (1, "i8")}


class Skip(Exception): pass


def scalar_layout(tname):
    """(size, align, segments) of a scalar or vector type name such as float, half3 or packed_float2."""
    packed = tname.startswith("packed_")
    base = tname[len("packed_"):] if packed else tname
    m = re.fullmatch(r"([a-z]+?)([234]?)", base)
    if not m or m.group(1) not in SCALAR: return None
    sz, kind = SCALAR[m.group(1)]; n = int(m.group(2) or 1)
    total = sz * n if packed or n != 3 else sz * 4
    return total, (sz if packed else total), [(0, sz * n, kind)]


def struct_layout(m, d):
    """Segments of an argument whose type is a struct, from air.struct_type_info (offset, size, ?, type name, name per member)."""
    if "air.struct_type_info" not in d: return None
    size = d.get("air.arg_type_size", ("int", 0))[1]
    sti = md_list(m, d["air.struct_type_info"]); segs = []; j = 0
    while j + 4 < len(sti):
        off, sz, tname, fname = sti[j][1], sti[j + 1][1], sti[j + 3][1], sti[j + 4][1]; j += 5
        if j < len(sti) and sti[j][0] == "str" and sti[j][1] == "air.indirect_argument": raise Skip("argument buffer")
        lay = scalar_layout(tname)
        if lay is None:
            mm = re.fullmatch(r"(float|half)([234])x([234])", tname)   # matrices: columns of floats
            if mm: segs.append((off, sz, "f32" if mm.group(1) == "float" else "f16")); continue
            raise Skip(f"struct member {fname} of type {tname}")
        segs.append((off, sz, lay[2][0][2], fname, tname))
    return size, segs


def fmt_tex(tname):
    """(pixel format, written, texture type, depth, layers) of a texture argument type."""
    m = re.fullmatch(r"texture(2d|2d_array|3d|cube|1d|2d_ms|depth2d)<(\w+), (\w+)>", tname)
    if not m or m.group(1) not in ("2d", "2d_array", "3d"): raise Skip(f"texture type {tname}")
    elem, access = m.group(2), m.group(3)
    f = {"float": RGBA8, "half": RGBA8, "uint": RGBA8U, "ushort": RGBA8U, "int": RGBA8S, "short": RGBA8S}.get(elem)
    if f is None: raise Skip(f"texture type {tname}")
    shape = {"2d": (2, 1, 1), "2d_array": (3, 1, 2), "3d": (7, 8, 1)}[m.group(1)]
    return (f, access in ("write", "read_write")) + shape


def seg_text(segs): return ",".join(f"{o}:{n}:{k}" for o, n, k, *_ in segs)


def bindings(m, stage, ins, lines, vertex=False):
    """Buffer, texture and sampler lines for one function's arguments; raises Skip for anything the plan cannot fill."""
    attrs = []
    for a in ins:
        if not a or a[0][0] != "int": continue
        d, tags = md_kv(a[1:]); tag = tags[0]
        tname = d.get("air.arg_type_name", ("str", ""))[1]; aname = d.get("air.arg_name", ("str", ""))[1]
        if tag == "air.buffer":
            slot = d["air.location_index"][1]; asp = d.get("air.address_space", ("int", 1))[1]
            if asp == 3: raise Skip("threadgroup buffer argument")
            fixed = d.get("air.buffer_size", (None, None))[1]
            out = int(asp == 1 and "air.read" not in tags)
            st = struct_layout(m, d)
            if st is not None:
                stride, segs = st
                if vertex: segs = [(x[0], x[1], quad_kind(x[3], x[4], x[2])) if len(x) > 3 else x for x in segs]
            else:
                lay = scalar_layout(tname)
                if lay is None: raise Skip(f"buffer {aname} of type {tname}")
                stride, _, segs = lay
                if vertex: segs = [(0, segs[0][1], quad_kind(aname, tname, segs[0][2]))]
            # unsized buffers hold one element per thread of the grid at least (kernels index them by thread position), so no planned access is out of bounds
            size = fixed if fixed else (4 * stride if vertex else max(BUF // stride, SIDE * SIDE) * stride)
            if not stride or size % stride: raise Skip(f"buffer {aname}: size {size} is not a multiple of {stride}")
            lines.append(f"  buf {stage} {slot} {size} {out} {stride} {seg_text(segs)}")
        elif tag == "air.texture":
            f, out, ttype, depth, layers = fmt_tex(tname)
            side = 8 if ttype == 7 else SIDE
            extra = f" {ttype} {depth} {layers}" if ttype != 2 else ""
            lines.append(f"  tex {stage} {d['air.location_index'][1]} {side} {side} {f} {int(out)}{extra}")
        elif tag == "air.sampler":
            lines.append(f"  smp {stage} {d['air.location_index'][1]}")
        elif tag == "air.threadgroup":
            raise Skip("threadgroup argument")
        elif tag in ("air.thread_position_in_grid", "air.thread_position_in_threadgroup", "air.threadgroup_position_in_grid", "air.thread_index_in_threadgroup",
                     "air.threads_per_threadgroup", "air.threadgroups_per_grid", "air.threads_per_grid", "air.thread_index_in_simdgroup", "air.simdgroup_index_in_threadgroup",
                     "air.threads_per_simdgroup", "air.simdgroups_per_threadgroup", "air.vertex_id", "air.instance_id", "air.fragment_input", "air.position", "air.front_facing"):
            continue
        elif tag == "air.render_target": lines.append("  clear 0.25 0.5 0.75 0.5")     # programmable blending reads what the pass cleared
        elif tag == "air.point_coord": lines.append("  prim 0")                         # MTLPrimitiveType.point
        elif tag == "air.vertex_input": attrs.append((d["air.location_index"][1], tname, aname))
        else: raise Skip(f"argument kind {tag}")
    if attrs:     # [[stage_in]]: one interleaved vertex buffer at slot 30, float attributes only, one line per attribute (`vattr LOCATION FORMAT OFFSET`, MTLVertexFormat raw values)
        off, segs = 0, []
        for loc, tname, aname in sorted(attrs):
            mm = re.fullmatch(r"float([234]?)", tname)
            if not mm: raise Skip(f"vertex attribute of type {tname}")
            n = int(mm.group(1) or 1); kind = quad_kind(aname, tname, "f32")
            lines.append(f"  vattr {loc} {27 + n} {off}"); segs.append((off, 4 * n, kind)); off += 4 * n
        lines.append(f"  buf v 30 {4 * off} 0 {off} {seg_text(segs)}")
        lines.append(f"  vlayout 30 {off}")


def quad_kind(name, tname, kind):
    n = name.lower()
    if tname in ("float2", "packed_float2") and ("pos" in n or n in ("vertices", "vertex", "vertexarray")): return "qpos2"
    if tname in ("float4", "packed_float4") and "pos" in n: return "qpos4"
    if tname in ("float2", "packed_float2") and ("tex" in n or "coord" in n or "uv" in n): return "quv"
    return kind


def vertex_outputs(outs):
    names = set()
    for o in outs:
        d, tags = md_kv(o)
        if tags and tags[0] == "air.vertex_output": names.add(d["air.vertex_output"][1])
    return names


def read_lib(path):
    lib = metal.parse(open(path, "rb").read())
    fns = []
    for f in lib.get("functions", [lib]):
        try:
            m = llparse.parse(air2spv.disasm(f["bitcode"]))
            stage, outs, ins = entry_info(m, f["name"])
        except (Unsupported, llparse.ParseError):
            stage, outs, ins, m = "unknown", [], [], None
        fns.append((f["name"], stage, outs, ins, m, os.path.basename(path)))
    return fns


def q(name): return name.replace("%", "%25").replace(" ", "%20")   # names in the plan have no spaces


def plan_lib(path, fns, project_vertices, out, counts):
    base = q(os.path.basename(path))
    for name, stage, outs, ins, m, _ in fns:
        cid = f"{base[:-len('.metallib')]}:{q(name)}"
        if stage not in ("kernel", "fragment"): continue
        lines = []
        try:
            if m is None: raise Skip("AIR not readable")
            for ref in m.named_md.get("air.function_constants", []):
                node = m.md[ref]; tname, ix = node[1][1], node[3][1]
                val = {"bool": "1", "int": "1", "uint": "1", "short": "1", "ushort": "1", "char": "1", "uchar": "1", "float": "0.5", "half": "0.5", "ushort2": "1"}.get(tname)
                if val is None: raise Skip(f"function constant of type {tname}")
                lines.append(f"  fc {ix} {tname} {val}")
            if stage == "kernel":
                gid = next((md_kv(a[1:])[0].get("air.arg_type_name", ("str", "uint"))[1] for a in ins if a and a[0][0] == "int" and md_kv(a[1:])[1][0] == "air.thread_position_in_grid"), "uint2")
                grid, tg = {"uint": ((SIDE * SIDE, 1, 1), (64, 1, 1)), "uint3": ((8, 8, 8), (4, 4, 4))}.get(gid.replace("ushort", "uint"), ((SIDE, SIDE, 1), (8, 8, 1)))
                bindings(m, "k", ins, lines)
                head = f"case {cid} kernel {base} {q(name)} grid {' '.join(map(str, grid))} tg {' '.join(map(str, tg))}"
            else:
                rts = [o for o in outs if md_kv(o)[1] and md_kv(o)[1][0] == "air.render_target"]
                if len(outs) != 1 or len(rts) != 1: raise Skip("fragment output other than one colour")
                need = set()
                for a in ins:
                    if a and a[0][0] == "int":
                        d, tags = md_kv(a[1:])
                        if tags[0] == "air.fragment_input": need.add(d["air.fragment_input"][1])
                pick = lambda pool: min((v for v in pool if v[1] == "vertex" and v[4] is not None and need <= vertex_outputs(v[2])),
                                        key=lambda x: (len(vertex_outputs(x[2])), x[5], x[0]), default=None)
                v = pick(fns) or pick(project_vertices)
                if v is None: raise Skip("no vertex function in the project writes the fragment inputs")
                bindings(v[4], "v", v[3], lines, vertex=True)
                bindings(m, "f", ins, lines)
                head = f"case {cid} render {q(v[5])} {q(v[0])} {base} {q(name)} target {SIDE} {SIDE} {RGBA8}"
            out.append(head); out += lines; out.append("end"); counts["planned"] += 1
        except Skip as e:
            out.append(f"skip {cid} {e}"); counts["skipped"] += 1


# Pipeline and pass state, on a few planned fragments (one texture, read through the harness's sampler): Metal factor and operation names as raw values,
# MTLCompareFunction for depth. Each is the same fragment drawn over a non-zero clear colour, so blending reads a destination.
STATE_SHADERS = ("GPUImage3__Sources__GPUImage__Operations__Passthrough.metal@macosx:passthroughFragment",
                 "GPUImage3__Sources__GPUImage__Operations__ColorInversion.metal@macosx:colorInversionFragment",
                 "MetalPetal__Frameworks__MetalPetal__Shaders__Shaders.metal@macosx:metalpetal::passthrough")
STATES = (("alpha", ["blend 4 5 0 1 5 0 15"]), ("additive", ["blend 1 1 0 1 1 0 15"]), ("subtract", ["blend 1 1 2 1 1 1 15"]),
          ("minmax", ["blend 1 1 3 1 1 4 15"]), ("constant", ["blend 11 12 0 13 14 0 15", "blendcolor 0.25 0.5 0.75 0.5"]),
          ("dstcolour", ["blend 6 9 0 8 7 0 15"]), ("saturate", ["blend 10 1 0 1 0 0 15"]), ("mask", ["blend 1 0 0 1 0 0 10"]),
          ("depthpass", ["depth 1 1 1.0"]), ("depthfail", ["depth 4 1 0.5"]), ("depthread", ["depth 3 0 0.0"]))


# The fixture kernels (examples/vm-runtime-fixtures/src/fx611.metal), built on the Mac by capture611.sh.
L = "fx611.metallib"
FIXTURE = f"""case fx@macosx:fx_simd kernel {L} fx_simd grid 32 32 1 tg 8 8 1
  buf k 0 4096 1 4 0:4:i32
end
case fx@macosx:fx_atomic kernel {L} fx_atomic grid 32 32 1 tg 8 8 1
  buf k 0 64 1 4 0:4:u8
  buf k 1 16 1 4 0:4:i32
  buf k 2 4096 1 4 0:4:i32
  tgm 0 400
end
case fx@macosx:fx_bfloat kernel {L} fx_bfloat grid 1024 1 1 tg 64 1 1
  buf k 0 8192 0 4 0:4:f32
  buf k 1 12288 1 2 0:2:i16
  buf k 2 8192 1 4 0:4:f32
end
case fx@macosx:fx_flow kernel {L} fx_flow grid 1024 1 1 tg 64 1 1
  buf k 0 4096 0 4 0:1:u8,1:1:u8
  buf k 1 4096 1 4 0:4:i32
  buf k 2 1536 1 12 0:4:f32,4:4:i32,8:2:i16,10:1:u8
end
case fx@macosx:fx_subword kernel {L} fx_subword grid 32 32 1 tg 8 8 1
  buf k 0 4096 1 4 0:4:i32
  tgm 0 64
  tgm 1 128
end"""


def state_cases(out, counts):
    plan = {}
    cur = None
    for line in out:
        w = line.split()
        if w and w[0] == "case" and w[1] in STATE_SHADERS and w[2] == "render": cur = w[1]; plan[cur] = [line]
        elif cur:
            plan[cur].append(line)
            if w and w[0] == "end": cur = None
    for sid in STATE_SHADERS:
        if sid not in plan: out.append(f"skip state__{sid}:* shader not planned"); counts["skipped"] += 1; continue
        head, body = plan[sid][0], plan[sid][1:-1]
        for name, lines in STATES:
            w = head.split(); w[1] = f"state__{name}__{sid}"
            out.append(" ".join(w)); out += body + ["clear 0.25 0.5 0.75 0.5"] + lines + ["end"]; counts["planned"] += 1
    for k in range(3):    # blit: buffer copy and fill, buffer to texture, texture to buffer, texture to texture
        out += [f"case state__blit@macosx:blit{k} blit", f"buf k 0 4096 0 4 0:4:u8", f"buf k 1 4096 1 4 0:4:u8", f"buf k 2 4096 1 4 0:4:u8", f"buf k 3 4096 1 4 0:4:u8",
                f"tex k 0 32 32 70 1", f"tex k 1 32 32 70 1", "end"]; counts["planned"] += 1


def main(argv):
    ap = argparse.ArgumentParser(); ap.add_argument("libdir"); ap.add_argument("--only", default="")
    a = ap.parse_args(argv)
    only = {x for x in a.only.split(",") if x}
    out, counts = [], {"planned": 0, "skipped": 0}
    libs = {}
    for f in sorted(os.listdir(a.libdir)):
        if f.endswith(".metallib") and (not only or f.split("__")[0] in only):
            try: libs[f] = read_lib(os.path.join(a.libdir, f))
            except (Unsupported, metal.Unsupported) as e: out.append(f"skip {q(f[:-9])}:* library: {e}"); counts["skipped"] += 1
    for f, fns in libs.items():
        proj = [v for g, vs in libs.items() if g.split("__")[0] == f.split("__")[0] for v in vs if v[1] == "vertex"]
        plan_lib(os.path.join(a.libdir, f), fns, proj, out, counts)
    if not only or "state" in only: state_cases(out, counts)
    if not only or "fx" in only:
        out += FIXTURE.splitlines(); counts["planned"] += FIXTURE.count("\ncase ") + 1
    print("\n".join(out))
    print(f"# plan611: {counts['planned']} planned, {counts['skipped']} skipped", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
